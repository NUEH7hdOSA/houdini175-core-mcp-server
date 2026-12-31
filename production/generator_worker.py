"""The separate process behind picture_generate: runs the image and 3D models on the GPU, in a Python of their own.

    <generator folder>/venv python -I -B generator_worker.py <generator folder> <job folder>

It reads <job>/REQUEST.json, writes <job>/STATUS.json as it goes, and leaves its files in <job>/artifacts/export; the
server checks them afterwards (picture_generate.py).  Nothing is downloaded here: generator_setup.py did that.

  make views   MV-Adapter (Apache 2.0) on Stable Diffusion XL: one picture -> the same subject from several directions;
               with a mesh, the pictures follow that mesh
  make model   TripoSG (MIT): one picture -> a closed triangle mesh, without colours
  make normals Lotus (Apache 2.0): a colour picture -> its normal map
  make layers  See-through (Apache 2.0; weights CreativeML Open RAIL++-M): a drawn character -> hair, face parts, clothes ...
               each alone, with what was hidden filled in

Python 3 with torch.  The numpy parts import without torch, so that they can be tested alone.
"""
import json
import math
import os
import sys
import threading
import time

import numpy as np

PICTURE = 768             # side of the pictures MV-Adapter was trained for
FRAME = 1.1               # width of a picture, where the longest side of the mesh is 1
SAME_SURFACE = .06        # share of the size of a mesh within which a place belongs to the surface that a better picture shows
UNKNOWN = .15             # a drawn picture from below is believed only this far from all that the others show: it is the least certain
TURN_AS_FAR = .05         # a normal turned by a radian counts as this far away
TURN_DRAWN = .15          # and for a drawn picture: the back of a thin body is not near its front
FILL = .9                 # share of the picture the subject takes
NEGATIVE = 'watermark, ugly, deformed, noisy, blurry, low contrast'


# The layers in the words of See-through, with the names of the files.  Each group is drawn in one go; the second from the head alone, enlarged.
BODY = (('front hair', 'fronthair'), ('back hair', 'backhair'), ('head', 'head'), ('neck', 'neck'), ('neckwear', 'neckwear'), ('topwear', 'topwear'), ('handwear', 'arms'),
        ('bottomwear', 'bottomwear'), ('legwear', 'legs'), ('footwear', 'footwear'), ('tail', 'tail'), ('wings', 'wings'), ('objects', 'objects'))
HEAD = (('headwear', 'headwear'), ('face', 'face'), ('irides', 'irides'), ('eyebrow', 'eyebrows'), ('eyewhite', 'eyewhites'), ('eyelash', 'eyelashes'), ('eyewear', 'eyewear'),
        ('ears', 'ears'), ('earwear', 'earwear'), ('nose', 'nose'), ('mouth', 'mouth'))


EXTRAS = {'neckwear', 'tail', 'wings', 'objects', 'headwear', 'eyewear', 'earwear'}      # many figures have none, and the model may draw a ghost of one


class Refused(Exception):
    """A reason the person can act on; it reaches the reply as it is."""


# ---- status ---------------------------------------------------------------------------------------------------------

class Status(object):
    def __init__(self, job):
        self.path, self.start = os.path.join(job, 'STATUS.json'), time.time()

    def put(self, state, stage, **more):
        data = dict(more, state=state, stage=stage, seconds=round(time.time() - self.start, 1))
        with open(self.path + '.new', 'w', encoding='utf-8') as out:
            json.dump(data, out)
        for wait in range(20):              # on Windows the server may be reading the old one just now
            try:
                os.replace(self.path + '.new', self.path)
                return
            except PermissionError:
                time.sleep(.05)


# ---- the picture ----------------------------------------------------------------------------------------------------

def subject(pixels, tolerance):
    """(0-1 mask of the subject of an RGBA picture, its colours 0-1 without the background): by its own transparency, or
    everything a flat background does not reach, less small gaps near the outline, as between strands of hair."""
    from scipy import ndimage
    alpha, colour = pixels[..., 3].astype(np.float32) / 255., pixels[..., :3].astype(np.float32) / 255.
    if (alpha < .5).mean() > .02:
        return alpha, colour
    rim = np.concatenate([colour[0], colour[-1], colour[:, 0], colour[:, -1]])
    ground = np.median(rim, axis=0)
    away = np.abs(colour - ground).max(axis=2)
    free, count = ndimage.label(away < tolerance)
    edge = np.unique(np.concatenate([free[0], free[-1], free[:, 0], free[:, -1]]))
    outside = np.isin(free, edge[edge > 0])
    if outside.all():
        raise Refused('no subject was found on the background')
    far, area = ndimage.distance_transform_edt(~outside), (~outside).sum()
    reach = .02 * np.ptp(np.flatnonzero((~outside).any(axis=1)))
    if count:
        index = np.arange(1, count + 1)
        sizes, near = ndimage.sum(free > 0, free, index), ndimage.minimum(far, free, index)
        like = ndimage.median(away, free, index)
        # only small ones: a white shirt with a drawn outline is no gap; larger ones, as in a loop of hair, only in the very colour of the background
        gap = (sizes < .003 * area) & (near < max(3, reach)) & (like < .7 * tolerance) | (sizes < .01 * area) & (near < 1.5 * reach) & (like < .1 * tolerance)
        outside |= np.isin(free, index[gap & (sizes > .0002 * area)])
    parts, count = ndimage.label(~outside)
    sizes = ndimage.sum(~outside, parts, np.arange(1, count + 1))
    solid = np.isin(parts, 1 + np.flatnonzero(sizes >= .002 * sizes.max()))
    # the pixels of an anti-aliased edge are part background: their share of the colour just inside
    share = np.clip(away / np.maximum(ndimage.maximum_filter(np.where(solid, away, 0), 5), 1e-6), 0, 1)
    mask = np.where(solid, np.where(ndimage.distance_transform_edt(solid) <= 1, share, 1), 0).astype(np.float32)
    whole = mask[..., None]
    return mask, np.where(whole > .1, (colour - ground * (1 - whole)) / np.maximum(whole, .1), colour).clip(0, 1).astype(np.float32)


def bounds(mask):
    """(left, top, right, bottom) of the subject in pixels."""
    rows, columns = np.flatnonzero((mask > .5).any(axis=1)), np.flatnonzero((mask > .5).any(axis=0))
    if not len(rows) or not len(columns):
        raise Refused('no subject was found on the background')
    return int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1


def within(mask, region):
    """The mask with everything outside region ([left, top, right, bottom] as shares of the picture) left out."""
    if not region:
        return mask
    height, width = mask.shape
    left, top, right, bottom = (round(share * size) for share, size in zip(region, (width, height, width, height)))
    out = np.zeros_like(mask)
    out[top:bottom, left:right] = mask[top:bottom, left:right]
    if not (out > .5).any():
        raise Refused('region holds nothing of the subject')
    return out


def framed(mask, colours, side, ground, fill=FILL):
    """The subject in the middle of a square picture on an even ground (0-1): RGB floats."""
    from PIL import Image
    left, top, right, bottom = bounds(mask)
    cut = colours[top:bottom, left:right]
    share = mask[top:bottom, left:right, None]
    scale = side * fill / max(cut.shape[:2])
    size = max(1, round(cut.shape[1] * scale)), max(1, round(cut.shape[0] * scale))
    layers = np.concatenate([cut * share, share], axis=2)      # weighted, so that no background bleeds into the edge
    small = np.stack([np.asarray(Image.fromarray(layers[..., k], 'F').resize(size, Image.LANCZOS)) for k in range(4)], axis=2).clip(0, 1)
    out = np.full((side, side, 3), ground, np.float32)
    y, x = (side - size[1]) // 2, (side - size[0]) // 2
    out[y:y + size[1], x:x + size[0]] = small[..., :3] + ground * (1 - small[..., 3:])
    return out.clip(0, 1)


# ---- directions and mesh ----------------------------------------------------------------------------------------------

def towards(turn, up):
    """From the subject to the viewer in the axes of MV-Adapter (z up, front along -y)."""
    t, u = math.radians(turn), math.radians(up)
    return np.array([math.sin(t) * math.cos(u), -math.cos(t) * math.cos(u), math.sin(u)], np.float32)


def direction_maps(directions, side):
    """The six channels per view that tell MV-Adapter where the viewer stands, 0-1."""
    out = np.empty((len(directions), 6, side, side), np.float32)
    for k, (turn, up) in enumerate(directions):
        d = towards(turn, up)
        out[k] = (np.concatenate([-d, d])[:, None, None] + 1) / 2
    return out


def smooth_normals(points, triangles):
    """Per point; points at one place share theirs, so that uv seams do not show."""
    _, same = np.unique(np.round(points / max(np.ptp(points, axis=0).max(), 1e-9), 6), axis=0, return_inverse=True)
    same = same.reshape(-1)
    a, b, c = (points[triangles[:, k]] for k in range(3))
    face, total = np.cross(b - a, c - a), np.zeros((same.max() + 1, 3))
    for k in range(3):
        np.add.at(total, same[triangles[:, k]], face)
    normal = total[same]
    return normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)


def surface_maps(points, triangles, faces, views, side):
    """(place and normal of each pixel as MV-Adapter wants them, 0-1; which pixels show the mesh).

    faces: per view the triangle seen at each pixel, drawn by the server; views: per view its frame there."""
    low, high = points.min(axis=0), points.max(axis=0)
    middle, size = (low + high) / 2, (high - low).max()
    normals = smooth_normals(points, triangles)
    out, shown = np.full((len(views), 6, side, side), .5, np.float32), np.zeros((len(views), side, side), bool)
    y, x = np.mgrid[:side, :side]
    for k, view in enumerate(views):
        face = faces[k].reshape(side, side)
        hit = face >= 0
        right, up = np.array(view['right']), np.array(view['up'])
        corner = triangles[face[hit]]
        flat = [np.stack([points[corner[:, n]] @ right, points[corner[:, n]] @ up], axis=1) for n in range(3)]
        at = np.stack([view['left'] + (x[hit] + .5) * view['step'], view['top'] - (y[hit] + .5) * view['step']], axis=1)
        (ax, ay), (bx, by), (cx, cy) = (f.T for f in flat)
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        area = np.where(area == 0, 1e-30, area)
        v = ((at[:, 0] - ax) * (cy - ay) - (cx - ax) * (at[:, 1] - ay)) / area
        w = ((bx - ax) * (at[:, 1] - ay) - (at[:, 0] - ax) * (by - ay)) / area
        share = np.stack([1 - v - w, v, w], axis=1).clip(0, 1)
        share /= share.sum(axis=1, keepdims=True)
        place = sum(points[corner[:, n]] * share[:, n:n + 1] for n in range(3))
        normal = sum(normals[corner[:, n]] * share[:, n:n + 1] for n in range(3))
        normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        place = (place - middle) / size
        turned = lambda q: np.stack([q[:, 0], -q[:, 2], q[:, 1]], axis=1)
        layers = np.concatenate([turned(place) + .5, turned(normal) / 2 + .5], axis=1).clip(0, 1)
        out[k][:, hit] = layers.T
        shown[k] = hit
    return out, shown


def sampled(picture, column, row):
    """Values of a picture (height, width, channels) between its pixels; pixel k spans k to k + 1."""
    height, width = picture.shape[:2]
    x, y = (column - .5).clip(0, width - 1.001), (row - .5).clip(0, height - 1.001)
    i, j = x.astype(int), y.astype(int)
    u, v = (x - i)[:, None], (y - j)[:, None]
    return (picture[j, i] * (1 - u) + picture[j, i + 1] * u) * (1 - v) + (picture[j + 1, i] * (1 - u) + picture[j + 1, i + 1] * u) * v


def from_ours(flat, scale):
    """Places or normals (3, ...) in the axes of MV-Adapter, in ours."""
    return np.stack([flat[0], flat[2], -flat[1]], axis=1) * scale


def solid_places(maps, shown, frame):
    """The pixels of a view that show the mesh, and no step from one part to another: there a picture shows its outline, or what lies behind."""
    from scipy import ndimage
    side = shown.shape[0]
    depth = np.where(shown, np.einsum('i,ijk->jk', np.cross(frame['right'], frame['up']) * [1, -1, 1], maps[[0, 2, 1]]), -9.)
    reach = 2 * max(2, side // 150) + 1
    return shown & (ndimage.maximum_filter(depth, reach) - ndimage.minimum_filter(depth, reach) < .02 + 3 * reach / side)       # steeper than 3:1 is a step


def agreed(maps, shown, frames, colours, weights, good_colours=None):
    """({view index: which of its pixels to believe}, a tree of the places they show, their colours).

    Pictures drawn apart do not lie on a mesh alike: the profile of one puts its eye on a lock of hair.  The picture with the
    most weight is believed; each following one only where it shows no other colour than the surface that is known around there,
    and one without a weight, drawn by the image model, is asked the same; from below it counts only where the others know nothing.
    good_colours: {view index: pixels that may count at all}."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    believed, tree, places, known = {}, None, np.zeros((0, 6)), np.zeros((0, 3), np.float32)
    for k in sorted(colours, key=lambda k: -weights.get(k, 1.)):
        picture, frame = colours[k], frames[k]
        good = solid_places(maps[k], shown[k], frame)
        normals = from_ours(maps[k][3:][:, good] * 2 - 1, 1.)
        here = np.concatenate([from_ours(maps[k][:3][:, good] - .5, 1.), normals * TURN_AS_FAR], axis=1)
        fits = normals @ np.cross(frame['right'], frame['up']) > .25
        if good_colours and k in good_colours:
            fits &= good_colours[k][good]
        if tree is not None:
            soft = np.stack([ndimage.median_filter(picture[..., c], max(3, picture.shape[0] // 100)) for c in range(3)], axis=2)[good]
            made_up = bool(weights) and k not in weights
            level = np.cross(frame['right'], frame['up'])[1] > -.7
            stiff = np.array([1.] * 3 + [TURN_DRAWN / TURN_AS_FAR] * 3) if made_up and level else 1.
            far, near = (cKDTree(places * stiff) if made_up and level else tree).query(here * stiff, k=min(9, len(places)))
            far, near = far.reshape(len(here), -1), near.reshape(len(here), -1)
            if made_up and not level:
                fits &= far[:, 0] > UNKNOWN
            wrong = np.zeros_like(good)
            wrong[good] = (far[:, 0] <= SAME_SURFACE) & (np.abs(np.median(known[near], axis=1) - soft).max(axis=1) >= .2)
            fits &= ~ndimage.binary_dilation(wrong, iterations=max(2, picture.shape[0] // 200))[good]        # with its soft edge
        believed[k] = np.zeros_like(good)
        believed[k][good] = fits
        places, known = np.concatenate([places, here[fits]]), np.concatenate([known, picture[good][fits]])
        tree = cKDTree(places) if len(places) else None
    return believed, tree, known


def carried(maps, shown, frames, colours, target, box, weights=None, trust=None):
    """(the mesh seen from view target in the colours that other views show, 0-1; which pixels one of them saw).

    maps, shown: of surface_maps for all views; colours: {view index: picture}, fitted to the mesh; box: low and high corner of the mesh.
    Each place takes the views that look at it most squarely; what none sees takes the colour of the nearest surface.
    trust: of agreed(); found here when it is not given."""
    believed, tree, known_colours = trust or agreed(maps, shown, frames, colours, weights or {})
    low, high = box
    middle, size = (low + high) / 2, (high - low).max()
    back = from_ours
    hit = shown[target]
    places = back(maps[target][:3][:, hit] - .5, size) + middle
    normals = back(maps[target][3:][:, hit] * 2 - 1, 1.)
    total, share, looked = np.zeros((len(places), 3)), np.zeros(len(places)), np.zeros(len(places), bool)
    for k, picture in colours.items():
        frame, side = frames[k], picture.shape[0]
        right, up = np.array(frame['right']), np.array(frame['up'])
        square = (normals @ np.cross(right, up)).clip(0, 1)
        column, row = (places @ right - frame['left']) / frame['step'], (frame['top'] - places @ up) / frame['step']
        inside = (column >= 1) & (column < side - 1) & (row >= 1) & (row < side - 1) & (square > .1)
        i, j = column.clip(0, side - 1).astype(int), row.clip(0, side - 1).astype(int)
        seen = inside & solid_places(maps[k], shown[k], frame)[j, i]           # and not something in front of it:
        there = back(maps[k][:3][:, j, i] - .5, size) + middle
        seen &= np.abs(((there - places) * np.cross(right, up)).sum(axis=1)) < .02 * size
        looked |= seen
        weight = np.where(seen & believed[k][j, i], square ** 6 * (weights or {}).get(k, 1.), 0)
        total += sampled(picture, column, row) * weight[:, None]
        share += weight
    out, known = np.ones(shown[target].shape + (3,), np.float32), np.zeros(shown[target].shape, bool)
    known[hit] = looked
    out[hit] = total / np.maximum(share, 1e-9)[:, None]
    lost = share <= 1e-4
    if lost.any() and tree is not None:
        here = np.concatenate([(places - middle) / size, normals * TURN_AS_FAR], axis=1)[lost]
        some = known_colours[tree.query(here, k=min(25, len(known_colours)))[1].reshape(len(here), -1)]
        nearest = np.abs(some - np.median(some, axis=1, keepdims=True)).sum(axis=2).argmin(axis=1)      # a colour that is there, not a grey mixed of several
        filled = out[hit]
        filled[lost] = some[np.arange(len(some)), nearest]
        out[hit] = filled
    return out.clip(0, 1), known


def in_colours_of(layer, picture):
    """Which pixels of a picture have a colour that the drawing of a part (RGBA, 0-1) has too, away from others."""
    from scipy import ndimage
    from scipy.spatial import cKDTree
    solid = layer[..., :3][layer[..., 3] > .95]
    if not len(solid):
        return np.zeros(picture.shape[:2], bool)
    steps, counts = np.unique((solid * 24).round(), axis=0, return_counts=True)
    far = cKDTree(steps[counts > .002 * counts.sum()] / 24).query(picture.reshape(-1, 3))[0].reshape(picture.shape[:2])
    return ~ndimage.binary_dilation(ndimage.binary_opening(far >= .07), iterations=max(2, picture.shape[0] // 170))


def carried_by_part(job, request, points, triangles, faces, shown, fitted, weights, targets):
    """{view index: the mesh in colours, 0-1}: each piece takes them from its own layer in front, and from the other pictures only where they show its colours."""
    from PIL import Image
    side, frames = request['size'], request['frames']
    apart = np.fromfile(os.path.join(job, 'piece_faces.bin'), '<i4').reshape(len(request['pieces']), len(frames), -1)
    front, start = next(k for k, view in enumerate(request['views']) if view['name'] == 'front'), 0
    out = dict((k, np.ones((side, side, 3), np.float32)) for k in targets)
    for n, piece in enumerate(request['pieces']):
        stop = start + piece['triangles']
        used, index = np.unique(triangles[start:stop], return_inverse=True)
        own, corners = points[used], index.reshape(-1, 3)
        maps, there = surface_maps(own, corners, apart[n], frames, side)
        layer = np.asarray(Image.open(os.path.join(job, 'piece_%d.png' % n)).convert('RGBA'), np.float32) / 255
        box, whole = piece['box'], piece['whole']
        across, down = layer.shape[1] / (box[2] - box[0]), layer.shape[0] / (box[3] - box[1])
        left, top, right, bottom = (round((whole[i] - box[i % 2]) * (down if i % 2 else across)) for i in range(4))
        padding = [(max(0, -top), max(0, bottom - layer.shape[0])), (max(0, -left), max(0, right - layer.shape[1])), (0, 0)]
        source = left + padding[1][0], top + padding[0][0], right + padding[1][0], bottom + padding[0][0]
        colours = np.pad(without_ground(layer[..., 3], layer[..., :3], 3), padding, mode='edge')
        pictures = dict((k, stretched(colours, source, bounds(shown[front].astype(np.float32)), (side, side)).clip(0, 1) if k == front else picture) for k, picture in fitted.items())
        good = dict((k, in_colours_of(layer, picture)) for k, picture in pictures.items() if k != front)
        trust = agreed(maps, there, frames, pictures, weights, good)
        for k in targets:
            mine = (faces[k].reshape(side, side) >= start) & (faces[k].reshape(side, side) < stop)
            if mine.any():
                out[k][mine] = carried(maps, there, frames, pictures, k, (own.min(axis=0), own.max(axis=0)), weights, trust)[0][mine]
        start = stop
    return out


def stretched(picture, source, target, shape):
    """The part source (bounds) of a picture, resized to fill target in a canvas of shape; its edge colours go on around it."""
    from PIL import Image
    left, top, right, bottom = target
    cut = picture[source[1]:source[3], source[0]:source[2]].astype(np.float32)
    small = np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(cut[..., k]), 'F').resize((right - left, bottom - top), Image.BICUBIC)) for k in range(cut.shape[2])], axis=2)
    return np.pad(small, ((top, shape[0] - bottom), (left, shape[1] - right), (0, 0)), mode='edge')


def without_ground(mask, colours, rim=0):
    """The colours, with those of the nearest solid pixels where there is no subject, and in a rim of so many pixels (a drawn outline is no colour of the thing)."""
    from scipy import ndimage
    solid = mask > .9
    inner = ndimage.binary_erosion(solid, iterations=rim) if rim else solid
    wide = ndimage.binary_dilation(inner, iterations=2 * rim + 1) if rim else solid            # thin parts, such as a strand, keep their own
    thin = solid & ~wide
    out = colours[tuple(ndimage.distance_transform_edt(~(inner if inner.any() else solid), return_distances=False, return_indices=True))]
    if thin.any():                      # but do not spread it: the mesh may lack the strand, and its tip would colour all around
        far, near = ndimage.distance_transform_edt(~thin, return_indices=True)
        close = (far <= rim) & ~inner
        out[close] = colours[tuple(near)][close]
    return out


def formed(read, mesh, mask):
    """Normals with the large forms of a mesh and the small ones read off a picture of it.

    Where the mesh is torn into ridges and holes, as generated ones often are in a face, only its largest forms count."""
    from scipy import ndimage
    solid = (mask > .5).astype(np.float32)

    def soft(values, reach):
        share = np.maximum(ndimage.gaussian_filter(solid, reach), 1e-4)[..., None]
        return np.stack([ndimage.gaussian_filter(values[..., k] * solid, reach) for k in range(3)], axis=2) / share
    side = max(mask.shape)
    fine, wide = soft(mesh, .004 * side), soft(mesh, .025 * side)
    even = fine / np.maximum(np.linalg.norm(fine, axis=2, keepdims=True), 1e-6)
    torn = soft(np.repeat((np.abs(mesh - even).sum(axis=2) + np.abs(even - soft(even, .008 * side)).sum(axis=2))[..., None], 3, axis=2), .025 * side)[..., :1]
    share = ((torn - .4) / .3).clip(0, 1)
    out = fine * (1 - share) + wide * share + read - soft(read, .04 * side)
    return out / np.maximum(np.linalg.norm(out, axis=2, keepdims=True), 1e-6)


# ---- the surface of a field -------------------------------------------------------------------------------------------

def field_surface(values_at, depth, start=7, bound=1.005):
    """(points, triangles) where a field is 0, inside positive: a coarse grid first, then only cells near the surface."""
    from scipy import ndimage
    from skimage import measure

    def ask(cells, count):
        return values_at((cells.astype(np.float32) / count * 2 - 1) * bound)
    box = np.ones((3, 3, 3), bool)

    def around_surface(grid):
        inside = grid > 0
        return ndimage.binary_dilation(inside, box) & ~ndimage.binary_erosion(inside, box, border_value=1)
    count = 2 ** start
    cells = np.stack(np.meshgrid(*[np.arange(count + 1)] * 3, indexing='ij'), axis=-1).reshape(-1, 3)
    grid = ask(cells, count).reshape((count + 1,) * 3)
    known = np.ones(grid.shape, bool)
    for level in range(start + 1, depth + 1):
        count = 2 ** level
        fine = np.empty((count + 1,) * 3, np.float32)
        fine[::2, ::2, ::2] = grid
        fine[1::2, ::2, ::2] = (grid[1:] + grid[:-1]) / 2
        fine[:, 1::2, ::2] = (fine[:, 2::2, ::2] + fine[:, :-2:2, ::2]) / 2
        fine[:, :, 1::2] = (fine[:, :, 2::2] + fine[:, :, :-2:2]) / 2
        old, known = known, np.zeros(fine.shape, bool)
        known[::2, ::2, ::2] = old
        # Between known places the values are only guessed.  Where asking moves the surface, its new surroundings are asked too:
        # a guess next to an answer would leave ridges that are not there.
        wide = np.zeros(fine.shape, bool)
        i, j, k = (2 * n for n in np.nonzero(ndimage.binary_dilation(around_surface(grid), box)))
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for c in (-1, 0, 1):
                    wide[(i + a).clip(0, count), (j + b).clip(0, count), (k + c).clip(0, count)] = True
        for _ in range(12):
            wanted = wide & ~known
            if not wanted.any():
                break
            fine[wanted] = ask(np.argwhere(wanted), count)
            known |= wanted
            wide = around_surface(fine)
        grid = fine
    grid = firm(grid, max(1, 2 ** (depth - 7)))
    # closed also where the shape touches the edge of the space
    grid = np.pad(grid, 1, constant_values=-1.)
    rim = np.concatenate([grid.take(n, axis).ravel() for axis in range(3) for n in (1, -2)])
    if (rim > 0).mean() > .5:
        raise Refused('the model filled the whole space instead of drawing a shape: try another seed')
    if not (grid > 0).any():
        raise Refused('the model saw no solid shape in this picture: try another seed or a clearer picture')
    points, triangles, _, _ = measure.marching_cubes(grid, 0.)
    return ((points - 1) / count * 2 - 1) * bound, triangles[:, ::-1]


def firm(grid, reach):
    """A field whose thin walls hold: slits of a cell or two are closed, and walls grow by reach cells into the hollow behind them.

    The model often makes a face as a shell no thicker than a cell, open at the neck.  Marching cubes leaves slits in it and
    fewer faces tear it.  Hollow is what nothing but a look straight up from below can see; all that shows stays as it is."""
    from scipy import ndimage

    def spread(mask, cells):
        out = mask.astype(np.uint8)
        for axis in range(3):
            out = ndimage.maximum_filter1d(out, 2 * cells + 1, axis=axis, mode='constant')
        return out > 0
    solid = grid > 0
    if not solid.any():
        return grid
    wide = np.pad(solid, 2)
    shut = solid | ~spread(~spread(wide, 1), 1)[2:-2, 2:-2, 2:-2]
    seen = np.zeros(grid.shape, bool)
    for axis, way in ((0, 1), (0, -1), (1, -1), (2, 1), (2, -1)):           # all but from below (y is up)
        cut = [slice(None)] * 3
        cut[axis] = slice(None, None, way)
        cut = tuple(cut)
        seen[cut] |= ~np.logical_or.accumulate(shut[cut], axis=axis)
    fill = (shut | spread(shut, reach) & ~seen) & ~solid
    rim = np.abs(grid[solid & spread(~solid, 1)])
    return np.where(fill, np.float32(np.median(rim)) if len(rim) else 1, grid)


def outward(points, triangles):
    """The triangles turned so that the whole encloses a positive volume."""
    a, b, c = (points[triangles[:, k]] for k in range(3))
    volume = np.einsum('ij,ij->', a, np.cross(b, c))
    return triangles if volume > 0 else triangles[:, ::-1]


def without_crumbs(points, triangles, share=.002):
    """(points, triangles, number of pieces left out): loose pieces with hardly any faces go."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    a, b = triangles[:, [0, 1, 2]].reshape(-1), triangles[:, [1, 2, 0]].reshape(-1)
    count, piece = connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(len(points),) * 2), directed=False)
    sizes = np.bincount(piece[triangles[:, 0]], minlength=count)
    keep = sizes >= share * len(triangles)
    triangles = triangles[keep[piece[triangles[:, 0]]]]
    used, fresh = np.unique(triangles, return_inverse=True)
    return points[used], fresh.reshape(-1, 3), int(((sizes > 0) & ~keep).sum())


def neighbours(points, triangles):
    """(pairs of sides that bound the same solid where two faces meet, the same where more meet).  Side 3 * f + k runs from corner k of face f."""
    start, end = triangles.reshape(-1), triangles[:, [1, 2, 0]].reshape(-1)
    low, high = np.minimum(start, end), np.maximum(start, end)
    order = np.lexsort((high, low))
    first = np.flatnonzero(np.r_[True, (np.diff(low[order]) != 0) | (np.diff(high[order]) != 0)])
    size, crowded = np.diff(np.r_[first, len(order)]), []
    plain = first[size == 2]
    for begin, many in zip(first[size > 2], size[size > 2]):
        sides = order[begin:begin + many]
        a, b = points[low[sides[0]]], points[high[sides[0]]]
        axis = (b - a) / max(np.linalg.norm(b - a), 1e-30)
        across = np.cross(axis, np.eye(3)[np.abs(axis).argmin()])
        across /= max(np.linalg.norm(across), 1e-30)
        apex = points[triangles[sides // 3, (sides + 2) % 3]] - a
        around = sides[np.argsort(np.arctan2(apex @ np.cross(axis, across), apex @ across))]
        behind = [n for n in range(many) if start[around[n]] == low[around[n]]]      # their solid lies behind them in this turn, that of the others ahead
        for n in sorted(set(range(many)) - set(behind)):
            if behind:
                other = min(behind, key=lambda m: (m - n) % many)
                behind.remove(other)
                crowded.append((around[n], around[other]))
    return np.stack([order[plain], order[plain + 1]], axis=1), np.array(crowded, np.int64).reshape(-1, 2)


def parted(points, triangles):
    """(points, triangles) with every edge between two faces: where walls touch along an edge or in a point, each gets
    points of its own.  Fewer faces make thin parts, such as the folds of a skirt, touch; the shape stays as it is."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    after = lambda side: side // 3 * 3 + (side + 1) % 3
    for _ in range(20):
        plain, crowded = neighbours(points, triangles)
        pairs, start = np.concatenate([plain, crowded]), triangles.reshape(-1)
        one, two = pairs[:, 0], pairs[:, 1]
        same = start[one] == start[two]                 # only where the faces are not turned alike
        left = np.concatenate([one, after(one)])
        right = np.concatenate([np.where(same, two, after(two)), np.where(same, after(two), two)])
        _, group = connected_components(coo_matrix((np.ones(len(left), np.int8), (left, right)), shape=(len(start),) * 2), directed=False)
        _, corner, fresh = np.unique(group, return_index=True, return_inverse=True)
        points, triangles = points[start[corner]], fresh.reshape(-1, 3)
        # walls that also hang together around both ends of such an edge: a point of its own in the middle of each
        _, crowded = neighbours(points, triangles)
        if not len(crowded):
            break
        busy, middle, more = set(), [], []
        triangles = triangles.copy()
        for pair in crowded:
            faces = pair // 3
            if faces[0] == faces[1] or busy & set(faces.tolist()):
                continue
            busy |= set(faces.tolist())
            a, b = triangles[faces[0], pair[0] % 3], triangles[faces[0], (pair[0] + 1) % 3]
            fresh_point = len(points) + len(middle)
            middle.append((points[a] + points[b]) / 2)
            for face, k in zip(faces, pair % 3):
                half = triangles[face].copy()
                half[k] = fresh_point
                more.append(half)
                triangles[face, (k + 1) % 3] = fresh_point
        points, triangles = np.concatenate([points, middle]), np.concatenate([triangles, more])
    return points, triangles


def stood_up(points, height):
    """Feet at y = 0, in the middle of x and z, height metres tall."""
    low, high = points.min(axis=0), points.max(axis=0)
    scale = height / max(high[1] - low[1], 1e-9)
    return (points - np.array([(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2])) * scale


def in_box(part, shape, box):
    """Bounds in the pixels of a cut-out as bounds in the picture it was cut from, where it fills box."""
    wide, tall = (box[2] - box[0]) / shape[1], (box[3] - box[1]) / shape[0]
    return [box[0] + part[0] * wide, box[1] + part[1] * tall, box[0] + part[2] * wide, box[1] + part[3] * tall]


def cut_out(mask, colours, box):
    left, top, right, bottom = box
    return mask[top:bottom, left:right], colours[top:bottom, left:right]


def around(found, box, share, shape):
    """The pixel box around bounds found in a picture that shows box, with share of its size added on each side."""
    wide, tall = (found[2] - found[0]) * share, (found[3] - found[1]) * share
    return [max(0, math.floor(found[0] - wide)), max(0, math.floor(found[1] - tall)), min(shape[1], math.ceil(found[2] + wide)), min(shape[0], math.ceil(found[3] + tall))]


def in_place(points, part, whole, height):
    """A piece at its size and place in the whole figure, whose feet are at y = 0 and which is height metres tall.

    part, whole: bounds of both in the picture.  The depth is not known from the front: z is centred on 0."""
    low, high = points.min(axis=0), points.max(axis=0)
    metre = height / (whole[3] - whole[1])                                      # per pixel
    wide, tall = part[2] - part[0], part[3] - part[1]
    scale = metre * (wide / max(high[0] - low[0], 1e-9) if wide > tall else tall / max(high[1] - low[1], 1e-9))
    place = np.array([(part[0] + part[2] - whole[0] - whole[2]) / 2 * metre, (whole[3] - (part[1] + part[3]) / 2) * metre, 0])
    return (points - (low + high) / 2) * scale + place


def front_depth(points, triangles, low, cell, shape):
    """The largest z of a mesh over each cell of a grid in x and y, -inf where it is not."""
    a, b, c = (points[triangles[:, k]] for k in range(3))
    out = np.full(shape, -np.inf)
    longest = np.sqrt(np.max([((u - v)[:, :2] ** 2).sum(axis=1) for u, v in ((a, b), (b, c), (c, a))], axis=0))
    parts = np.minimum(np.ceil(longest / (.7 * cell)).astype(int) + 1, 400)
    for n in np.unique(parts):
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        u, v = (k[i + j <= n] / n for k in (i, j))
        some = np.flatnonzero(parts == n)
        for first in range(0, len(some), max(1, 1000000 // len(u))):
            one = some[first:first + max(1, 1000000 // len(u))]
            at = (a[one][:, None] + (b - a)[one][:, None] * u[None, :, None] + (c - a)[one][:, None] * v[None, :, None]).reshape(-1, 3)
            column, row = np.floor((at[:, :2] - low) / cell).astype(int).T
            good = (column >= 0) & (row >= 0) & (column < shape[1]) & (row < shape[0])
            np.maximum.at(out, (row[good], column[good]), at[good, 2])
    return out


def depth_beside(piece, whole, across=160):
    """(scale, shift) along z that lay a piece where the mesh of the whole figure shows it from the front, or None.

    Both are (points, triangles) at the same size and place in x and y.  Where something hides the piece the figure lies
    further in front by any amount; where it shows, all places ask for nearly the same: the closest third of them wins.
    A piece made alone may also be too deep or too flat.  Its depth is scaled only when that makes far more of it lie on the figure."""
    low, high = piece[0][:, :2].min(axis=0), piece[0][:, :2].max(axis=0)
    cell = (high - low).max() / across
    shape = tuple(np.ceil((high - low) / cell).astype(int)[::-1] + 1)
    own, other = (front_depth(points, triangles, low, cell, shape) for points, triangles in (piece, whole))
    both = np.isfinite(own) & np.isfinite(other)
    if both.sum() < max(30, .5 * np.isfinite(own).sum()):
        return None
    own, other = own[both], other[both]
    apart = np.sort(other - own)
    count = max(2, len(apart) // 3)
    first = np.argmin(apart[count - 1:] - apart[:len(apart) - count + 1])
    shift, near = float(np.median(apart[first:first + count])), .02 * (high - low).max()
    line, weight = np.stack([own, np.ones_like(own)], axis=1), np.ones_like(own)
    for _ in range(40):                 # the line that most places agree on
        found = np.linalg.lstsq(line * weight[:, None], other * weight, rcond=None)[0]
        weight = 1 / np.sqrt(np.maximum(np.abs(line @ found - other), near / 2))
    lie, lay = (np.abs(own * a + b - other) < near for a, b in (found, (1., shift)))
    if .4 <= found[0] <= 1.6 and lie.mean() >= .45 and lie.sum() > 1.5 * lay.sum():
        return float(found[0]), float(found[1])
    return 1., shift


def laid_back(square, mask):
    """The square of framed(mask, ...) back at its place in the canvas of the mask again: height, width, channels."""
    from PIL import Image
    left, top, right, bottom = bounds(mask)
    side, long = square.shape[0], max(right - left, bottom - top)
    size = max(1, round(side * FILL * (right - left) / long)), max(1, round(side * FILL * (bottom - top) / long))
    y, x = (side - size[1]) // 2, (side - size[0]) // 2
    cut = square[y:y + size[1], x:x + size[0]]
    out = np.zeros(mask.shape + square.shape[2:], np.float32)
    out[top:bottom, left:right] = np.stack([np.asarray(Image.fromarray(cut[..., k], 'F').resize((right - left, bottom - top), Image.BICUBIC)) for k in range(square.shape[2])], axis=2)
    return out


def as_picture(normals, alpha):
    """RGBA bytes: right is red, up is green (OpenGL), towards the viewer is blue; no normal looks away from the viewer."""
    n = normals.astype(np.float32).copy()
    n[..., 2] = np.maximum(n[..., 2], .02)
    n /= np.maximum(np.linalg.norm(n, axis=2, keepdims=True), 1e-6)
    n[alpha <= 0] = 0, 0, 1
    return (np.concatenate([(n + 1) / 2, alpha[..., None]], axis=2).clip(0, 1) * 255 + .5).astype(np.uint8)


# ---- models -----------------------------------------------------------------------------------------------------------

def device():
    import torch
    return ('cuda', torch.float16) if torch.cuda.is_available() else ('cpu', torch.float32)


def make_model(home, job, request, status):
    import torch
    from PIL import Image
    sys.path.insert(0, os.path.join(home, 'source', 'TripoSG'))
    from triposg.pipelines.pipeline_triposg import TripoSGPipeline
    where, kind = device()
    picture = np.asarray(Image.open(os.path.join(job, 'picture.png')).convert('RGBA'))
    mask, colours = subject(picture, request['background_tolerance'])
    whole, path, place = mask, os.path.join(job, 'whole.png'), request.get('place')
    if os.path.isfile(path):
        whole = subject(np.asarray(Image.open(path).convert('RGBA')), request['background_tolerance'])[0]
    piece = within(mask, request['region'])
    square = framed(piece, colours, 1024, 1., 1 / 1.2)
    Image.fromarray((square * 255 + .5).astype(np.uint8)).save(os.path.join(job, 'artifacts', 'seen.png'))
    status.put('running', 'loading')
    pipe = TripoSGPipeline.from_pretrained(os.path.join(home, 'models', 'triposg'), torch_dtype=kind)
    pipe.vae.to(kind)               # a table it makes itself stays at 32 bits otherwise, and the surface search on a GPU fails
    pipe.set_progress_bar_config(disable=True)
    if where == 'cuda':
        pipe.model_cpu_offload_seq = 'image_encoder_dinov2->transformer->vae'
        pipe.enable_model_cpu_offload()
    steps = request['steps']

    def tell(_pipe, step, _time, _values):
        status.put('running', 'drawing', step=step + 1, steps=steps)
        return {}

    # The own surface search asks for fewer places than the pipeline's and does not need CUDA.
    def surface(field, *_args, **_more):
        status.put('running', 'surface')

        def values(places):
            out = np.empty(len(places), np.float32)
            asked = -(-len(places) // 200000)
            for first in range(0, len(places), 200000):
                status.put('running', 'surface', step=first // 200000 + 1, steps=asked)
                part = torch.from_numpy(places[first:first + 200000])[None].to(where, kind)
                out[first:first + 200000] = -field(part).float().cpu().numpy().reshape(-1)     # a distance: negative inside
            return out
        return [field_surface(values, request['detail'])]
    from triposg.pipelines import pipeline_triposg
    pipeline_triposg.hierarchical_extract_geometry = surface
    with torch.no_grad():
        points, triangles = pipe(image=Image.fromarray((square * 255 + .5).astype(np.uint8)), num_inference_steps=steps, guidance_scale=request['guidance'],
                                 generator=torch.Generator('cpu').manual_seed(request['seed']), callback_on_step_end=tell).samples[0]
    status.put('running', 'faces')
    points, triangles, crumbs = without_crumbs(np.asarray(points, np.float64), np.asarray(triangles))
    full = len(triangles)
    if full > request['faces']:
        import fast_simplification
        points, triangles = fast_simplification.simplify(points.astype(np.float32), triangles.astype(np.int32), target_count=request['faces'], agg=5)       # gentler than its default of 7, which tears thin walls
        points, triangles, more = without_crumbs(points.astype(np.float64), triangles)
        crumbs += more
    if place:                           # a layer of make layers: it knows where it lies in the first picture
        points = in_place(points, in_box(bounds(piece), mask.shape, place['box']), place['whole'], request['height'])
    elif request['region'] or whole is not mask:
        points = in_place(points, bounds(piece), bounds(whole), request['height'])
    else:
        points = stood_up(points, request['height'])
    depth = None
    if request.get('beside'):
        whole_mesh = np.fromfile(os.path.join(job, 'points.bin'), '<f4').reshape(-1, 3).astype(float), np.fromfile(os.path.join(job, 'triangles.bin'), '<u4').reshape(-1, 3).astype(int)
        depth = depth_beside((points, triangles), whole_mesh)
        points = points * [1, 1, depth[0]] + [0, 0, depth[1]] if depth else points
    points, triangles = parted(points, outward(points, triangles))
    np.asarray(points, '<f4').tofile(os.path.join(job, 'points.bin'))
    np.asarray(triangles, '<u4').tofile(os.path.join(job, 'triangles.bin'))
    return {'faces_before': full, 'crumbs_removed': crumbs, 'device': where, 'depth': depth and depth[1], 'depth_scale': depth and depth[0]}


def normals_of(home, squares, status):
    """The normals (x right, y up, z to the viewer) of square colour pictures (0-1).  One step, without chance."""
    import torch
    from diffusers import AutoencoderKL, UNet2DConditionModel
    from transformers import CLIPTextModel, CLIPTokenizer
    where, _ = device()
    kind = torch.bfloat16 if where == 'cpu' else torch.float32          # this model is small; as 16-bit floats it can overflow
    folder = os.path.join(home, 'models', 'lotus')
    status.put('running', 'loading')
    unet, vae = (kind_of.from_pretrained(folder, subfolder=name, torch_dtype=kind).to(where) for kind_of, name in ((UNet2DConditionModel, 'unet'), (AutoencoderKL, 'vae')))
    words, text = CLIPTokenizer.from_pretrained(folder, subfolder='tokenizer'), CLIPTextModel.from_pretrained(folder, subfolder='text_encoder', torch_dtype=kind)
    out = []
    with torch.no_grad():
        nothing = text(words('', padding='max_length', max_length=words.model_max_length, return_tensors='pt').input_ids)[0].to(where, kind)
        task = torch.tensor([[1., 0.]])                                 # which of its two tasks: the annotation, not the picture again
        task = torch.cat([task.sin(), task.cos()], dim=-1).to(where, kind)
        for k, square in enumerate(squares):
            status.put('running', 'normals', step=k + 1, steps=len(squares))
            picture = torch.from_numpy(square * 2 - 1).movedim(-1, 0)[None].to(where, kind)
            seen = vae.encode(picture).latent_dist.mean * vae.config.scaling_factor
            found = vae.decode(unet(seen, 999, encoder_hidden_states=nothing, class_labels=task).sample / vae.config.scaling_factor).sample[0]
            found = found.float().movedim(0, -1).cpu().numpy() * np.array([-1, 1, 1], np.float32)       # its x runs to the left
            if not np.isfinite(found).all():
                if len(squares) == 1:
                    raise Refused('the normal model returned no numbers for this picture: try another size')
                found = np.zeros_like(found) + np.array([0, 0, 1], np.float32)          # flat, rather than losing the work of all others
            out.append(found / np.maximum(np.linalg.norm(found, axis=2, keepdims=True), 1e-6))
    return out


def make_normals(home, job, request, status):
    from PIL import Image
    picture = np.asarray(Image.open(os.path.join(job, 'picture.png')).convert('RGBA'))
    mask, colours = subject(picture, request['background_tolerance'])
    if request['region']:               # this part alone, as large as the model draws it
        mask = within(mask, request['region'])
        left, top, right, bottom = bounds(mask)
        mask, colours = mask[top:bottom, left:right], colours[top:bottom, left:right]
        more = max(1., request['size'] * FILL / max(mask.shape))
        size = round(mask.shape[1] * more), round(mask.shape[0] * more)
        grown = [np.asarray(Image.fromarray(layer.astype(np.float32), 'F').resize(size, Image.LANCZOS)).clip(0, 1) for layer in (mask, colours[..., 0], colours[..., 1], colours[..., 2])]
        mask, colours = grown[0], np.stack(grown[1:], axis=2)
    square = framed(mask, colours, request['size'], 1.)
    Image.fromarray((square * 255 + .5).astype(np.uint8)).save(os.path.join(job, 'artifacts', 'seen.png'))
    normals = laid_back(normals_of(home, [square], status)[0], mask)
    Image.fromarray(as_picture(normals, mask)).save(os.path.join(job, 'artifacts', 'export', 'normals.png'))
    return {'device': device()[0]}


def make_layers(home, job, request, status):
    import torch
    from PIL import Image
    from diffusers import AutoencoderKL, DPMSolverMultistepScheduler
    from transformers import CLIPTextModel, CLIPTextModelWithProjection, CLIPTokenizer
    sys.path.insert(0, os.path.join(home, 'source', 'See-through', 'common'))
    from modules.layerdiffuse.layerdiff3d import UNetFrameConditionModel
    from modules.layerdiffuse.vae import TransparentVAE
    where, kind = device()
    if where == 'cpu' or torch.cuda.is_bf16_supported(including_emulation=False):
        kind = torch.bfloat16
    exact = torch.bfloat16 if where == 'cpu' else torch.float32
    folder, side, steps = os.path.join(home, 'models', 'see-through'), request['size'], request['steps']
    picture = np.asarray(Image.open(os.path.join(job, 'picture.png')).convert('RGBA'))
    mask, colours = subject(picture, request['background_tolerance'])
    whole = bounds(mask)
    status.put('running', 'loading')

    def words(tags):
        found = []
        for more, kind_of in (('', CLIPTextModel), ('_2', CLIPTextModelWithProjection)):
            split = CLIPTokenizer.from_pretrained(folder, subfolder='tokenizer' + more)
            text = kind_of.from_pretrained(folder, subfolder='text_encoder' + more, torch_dtype=exact)
            found.append(text(split(tags, padding='max_length', max_length=77, truncation=True, return_tensors='pt').input_ids, output_hidden_states=True))
        return torch.cat([f.hidden_states[-2] for f in found], dim=-1).to(where, kind), found[1].text_embeds.to(where, kind)
    with torch.no_grad():
        known = [words([tag for tag, _ in group]) for group in (BODY, HEAD)]
    unet = UNetFrameConditionModel.from_pretrained(folder, subfolder='unet', torch_dtype=kind).eval()
    if where == 'cuda' and torch.cuda.get_device_properties(0).total_memory < 15 * 2 ** 30:
        unet.enable_group_offload(torch.device('cuda'), offload_type='block_level', num_blocks_per_group=1)
    else:
        unet.to(where)
    vae = AutoencoderKL.from_pretrained(folder, subfolder='vae', torch_dtype=exact).to(where).eval()
    clear = TransparentVAE.from_pretrained(folder, subfolder='trans_vae', torch_dtype=torch.float32).to(where).eval()
    clock = DPMSolverMultistepScheduler.from_pretrained(folder, subfolder='scheduler')

    def drawn(box, group, name):
        """The layers of one group for this part of the picture: RGBA 0-1, each as large as the model drew box."""
        part, inside = cut_out(mask, colours, box)
        seen = bounds(part)
        square, alpha = framed(part, inside, side, 0.), framed(part, np.ones_like(inside), side, 0.)[..., :1]
        Image.fromarray((square * 255 + .5).astype(np.uint8)).save(os.path.join(job, 'artifacts', name + '.png'))
        (prompt, pooled), tags = known[group], (BODY, HEAD)[group]
        chance, count = torch.Generator('cpu').manual_seed(request['seed']), len(tags)
        with torch.no_grad():
            latent = vae.encode(torch.from_numpy(square * 2 - 1).movedim(-1, 0)[None].to(where, exact)).latent_dist.mean * vae.config.scaling_factor
            latent = latent.to(kind)[:, None].expand(-1, count, -1, -1, -1)
            clock.set_timesteps(steps)
            noisy = torch.randn((1, 1, 4, side // 8, side // 8), generator=chance).expand(-1, count, -1, -1, -1) * clock.init_noise_sigma
            sizes = torch.tensor([[side, side, 0, 0, side, side]]).to(where, kind).expand(count, -1)
            for k, moment in enumerate(clock.timesteps):
                status.put('running', name, step=k + 1, steps=steps)
                guess = unet(torch.cat([clock.scale_model_input(noisy, moment).to(where, kind), latent], dim=-3), moment.to(where), encoder_hidden_states=prompt,
                             added_cond_kwargs={'text_embeds': pooled, 'time_ids': sizes}, return_dict=False, group_index=group)[0]
                noisy = clock.step(guess.float().cpu(), moment, noisy, generator=chance, return_dict=False)[0]
            out = []
            for one in noisy[0] / vae.config.scaling_factor:
                one = one[None].to(where, exact)
                found = clear.decoder.model((vae.decode(one).sample * .5 + .5).float(), one.float())[0].nan_to_num(0.).clamp(0, 1).movedim(0, -1).cpu().numpy()
                out.append(np.concatenate([found[..., 1:], found[..., :1] * alpha], axis=2))
        return [unsquared(layer, part.shape, seen) for layer in out]
    everything = [0, 0, mask.shape[1], mask.shape[0]]
    layers = dict((name, (layer, everything)) for (_, name), layer in zip(BODY, drawn(everything, 0, 'figure')))
    head = layers['head'][0][..., 3]
    if not empty(layers['head'][0]):
        box = around(in_box(bounds(head), head.shape, everything), everything, .15, mask.shape)
        layers.update((name, (layer, box)) for (_, name), layer in zip(HEAD, drawn(box, 1, 'face')))
    del unet, vae, clear
    for name, (layer, box) in layers.items():
        if name in EXTRAS and not shown_in(layer, *cut_out(mask, colours, box)):
            layers[name] = np.zeros_like(layer), box
    return dict(write_layers(home, job, request, status, layers), device=where, whole=list(whole))


def unsquared(layer, shape, seen, fill=FILL):
    """A square drawing as a picture of shape again, where seen were the bounds of its subject: as fine as it was drawn, or as the picture is if that is finer."""
    fine = max(1., layer.shape[0] * fill / max(seen[2] - seen[0], seen[3] - seen[1]))
    canvas = np.zeros((round(shape[0] * fine), round(shape[1] * fine)), np.float32)
    canvas[round(seen[1] * fine):round(seen[3] * fine), round(seen[0] * fine):round(seen[2] * fine)] = 1
    return laid_back(layer, canvas).clip(0, 1)


def shown_in(layer, mask, colours, share=.35):
    """Whether the picture shows this layer: share of its pixels have its colour there.  What a figure does not wear comes out as a grey cloud."""
    from PIL import Image
    size = mask.shape[1], mask.shape[0]
    small = [np.asarray(Image.fromarray(np.ascontiguousarray(layer[..., k]).astype(np.float32), 'F').resize(size, Image.BILINEAR)) for k in range(4)]
    solid = small[3] > .5
    alike = (np.abs(np.stack(small[:3], axis=2) - colours).max(axis=2) < .15) & (mask > .5)
    return solid.any() and alike[solid].mean() >= share


def empty(layer):
    return (layer[..., 3] > .5).sum() < 30


def clean_edges(layer, enlarged):
    """The half transparent pixels in the colour of the nearest solid ones, so that no dark or light seam shows around a layer; crumbs go.

    enlarged: drawn finer than the picture; else a drawn outline is one pixel wide, nearly solid, and stays."""
    from scipy import ndimage
    parts, count = ndimage.label(layer[..., 3] > .1)
    if count > 1:
        sizes = ndimage.sum(layer[..., 3], parts, np.arange(1, count + 1))
        layer = np.where(np.isin(parts, 1 + np.flatnonzero(sizes >= .003 * sizes.max()))[..., None], layer, 0)
    solid = layer[..., 3] > .97
    if solid.sum() < 30:
        return layer
    near = ndimage.distance_transform_edt(~solid, return_distances=False, return_indices=True)
    own = solid[..., None] if enlarged else ((layer[..., 3:] - .5) / .4).clip(0, 1)
    return np.concatenate([layer[..., :3] * own + layer[..., :3][tuple(near)] * (1 - own), layer[..., 3:]], axis=2)


def write_layers(home, job, request, status, layers):
    """The files of the layers {name: (RGBA 0-1, box)}, their normal maps if wanted, and a sheet of all."""
    from PIL import Image
    kept, missing = {}, []
    for name, (layer, box) in layers.items():
        if empty(layer):
            missing.append(name)
        else:
            kept[name] = clean_edges(layer, layer.shape[1] > 1.5 * (box[2] - box[0])), box
    export, listed = os.path.join(job, 'artifacts', 'export'), []
    for name, (layer, box) in kept.items():
        Image.fromarray((layer * 255 + .5).astype(np.uint8)).save(os.path.join(export, name + '.png'))
        listed.append({'name': name, 'box': box, 'size': [layer.shape[1], layer.shape[0]]})
    if request['normals']:
        cuts = [(layer[..., 3], layer[..., :3]) for layer, _ in kept.values()]
        squares = [framed(alpha, colour, 768, 1.) for alpha, colour in cuts]
        for name, found, (alpha, _) in zip(kept, normals_of(home, squares, status), cuts):
            tight = np.where(alpha > .5, alpha, 0)          # framed() looks at these pixels alone
            Image.fromarray(as_picture(laid_back(found, tight), alpha)).save(os.path.join(export, 'normal' + name + '.png'))
    status.put('running', 'saving')
    tile = 300
    sheet = Image.new('RGB', (tile * min(6, len(kept)), tile * -(-len(kept) // 6)), (200, 205, 215))
    for k, (layer, _) in enumerate(kept.values()):
        left, top, right, bottom = bounds(layer[..., 3])
        image = Image.fromarray((layer[top:bottom, left:right] * 255 + .5).astype(np.uint8))
        image.thumbnail((tile - 20, tile - 20))
        sheet.paste(image, (k % 6 * tile + (tile - image.width) // 2, k // 6 * tile + (tile - image.height) // 2), image)
    sheet.save(os.path.join(export, 'sheet.png'))
    return {'layers': listed, 'missing': missing}


class Into(object):
    """Writes into a dictionary without being one: moving models to the GPU in turn copies the dictionaries they are given, and what is written into a copy is lost."""

    def __init__(self, kept):
        self.kept = kept

    def __setitem__(self, key, value):
        self.kept[key] = value


def halved(forward):
    """unet.forward in two halves, without and with the prompt, so that the larger models fit into 11 GB."""
    import torch

    def run(sample, timestep, encoder_hidden_states=None, cross_attention_kwargs=None, down_intrablock_additional_residuals=None,
            added_cond_kwargs=None, return_dict=True, **more):
        if (cross_attention_kwargs or {}).get('cache_hidden_states') is not None:
            cross_attention_kwargs = dict(cross_attention_kwargs, cache_hidden_states=Into(cross_attention_kwargs['cache_hidden_states']))
        if (cross_attention_kwargs or {}).get('ref_hidden_states') is None or sample.shape[0] != 2 * cross_attention_kwargs['num_views']:
            return forward(sample, timestep, encoder_hidden_states=encoder_hidden_states, cross_attention_kwargs=cross_attention_kwargs,
                           down_intrablock_additional_residuals=down_intrablock_additional_residuals, added_cond_kwargs=added_cond_kwargs, return_dict=return_dict, **more)
        out = []
        for k in range(2):
            part = lambda t: t.chunk(2)[k]
            out.append(forward(
                part(sample), timestep, encoder_hidden_states=part(encoder_hidden_states),
                cross_attention_kwargs=dict(cross_attention_kwargs, ref_hidden_states=dict((n, part(t)) for n, t in cross_attention_kwargs['ref_hidden_states'].items())),
                down_intrablock_additional_residuals=None if down_intrablock_additional_residuals is None else [part(t) for t in down_intrablock_additional_residuals],
                added_cond_kwargs=dict((n, part(t)) for n, t in added_cond_kwargs.items()), return_dict=False, **more)[0])
        return (torch.cat(out),)
    return run


def add_adapter(pipe, path, kind, **more):
    """The layers of MV-Adapter with their weights, as 16-bit numbers from the start: its own way takes some 10 GB more for a while."""
    import torch
    from safetensors import safe_open
    usual = torch.get_default_dtype()
    torch.set_default_dtype(kind)
    try:
        pipe.init_custom_adapter(copy_attn_weights=False, **more)
    finally:
        torch.set_default_dtype(usual)
    with safe_open(path, framework='pt', device='cpu') as source:
        weights = dict((key, source.get_tensor(key).to(kind)) for key in source.keys())
    # nothing that was added may stay without its weights
    fresh = [key for key in pipe.unet.state_dict() if '.processor.' in key] + list(pipe.cond_encoder.state_dict())
    if set(fresh) - set(weights):
        raise Refused('the weights of MV-Adapter do not fit its program: the user runs generator_setup.py again')
    pipe.load_custom_adapter(weights, weight_name='')


def draw_views(home, request, control, seen, status):
    """The pictures (RGB) of the image model for these control maps, one per direction."""
    import torch
    from diffusers import AutoencoderKL
    sys.path.insert(0, os.path.join(home, 'source', 'MV-Adapter'))
    from mvadapter.models.attention_processor import DecoupledMVRowColSelfAttnProcessor2_0
    from mvadapter.pipelines.pipeline_mvadapter_i2mv_sdxl import MVAdapterI2MVSDXLPipeline
    from mvadapter.schedulers.scheduling_shift_snr import ShiftSNRScheduler
    where, kind = device()
    if where == 'cpu':
        kind = torch.bfloat16               # as 32-bit numbers the models alone would take some 20 GB
    side = request['size']
    status.put('running', 'loading')
    vae = AutoencoderKL.from_pretrained(os.path.join(home, 'models', 'sdxl-vae'), torch_dtype=kind)
    pipe = MVAdapterI2MVSDXLPipeline.from_pretrained(os.path.join(home, 'models', 'sdxl'), vae=vae, torch_dtype=kind, variant='fp16', use_safetensors=True)
    pipe.scheduler = ShiftSNRScheduler.from_scheduler(pipe.scheduler, shift_mode='interpolated', shift_scale=8.)
    add_adapter(pipe, os.path.join(home, 'models', 'mv-adapter', 'mvadapter_%s_sdxl.safetensors' % ('ig2mv' if request['mesh'] else 'i2mv')), kind,
                num_views=len(control), **({'self_attn_processor': DecoupledMVRowColSelfAttnProcessor2_0} if request['mesh'] else {}))
    pipe.cond_encoder.to(device=where, dtype=kind)
    pipe.set_progress_bar_config(disable=True)
    pipe.enable_vae_slicing()
    if where == 'cuda' and torch.cuda.get_device_properties(0).total_memory < 15 * 2 ** 30:
        # The whole image model fills 11 GB to the brim, and a step takes nine times as long: it goes to the GPU block by block.
        pipe.unet.enable_group_offload(torch.device(where), offload_type='block_level', num_blocks_per_group=1)
        torch.cuda.set_per_process_memory_fraction(.9)          # what PyTorch keeps for later also counts as memory of the PC
        for part in (pipe.vae, pipe.text_encoder, pipe.text_encoder_2):
            part.to(where)
        decode = pipe.vae.decode

        def after_drawing(*args, **more):
            torch.cuda.empty_cache()
            return decode(*args, **more)
        pipe.vae.decode = after_drawing
    elif where == 'cuda':
        pipe.enable_model_cpu_offload()
    pipe.unet.forward = halved(pipe.unet.forward)
    steps = request['steps']

    def tell(_pipe, step, _time, _values):
        status.put('running', 'drawing', step=step + 1, steps=steps)
        return {}
    with torch.no_grad():
        images = pipe(request['about'] or 'high quality', height=side, width=side, num_inference_steps=steps, guidance_scale=request['guidance'],
                      num_images_per_prompt=len(control), control_image=torch.from_numpy(control).to(where, kind), control_conditioning_scale=1.,
                      reference_image=seen, reference_conditioning_scale=1., negative_prompt=NEGATIVE,
                      generator=torch.Generator('cpu').manual_seed(request['seed']), callback_on_step_end=tell).images
    return [image.convert('RGB') for image in images]


ENOUGH = .7            # this share of a view seen by pictures of the user: the nearest colours do for the rest (the rim is never counted as seen), and nothing is drawn


def make_views(home, job, request, status):
    from PIL import Image
    side, every, shown = request['size'], request['views'], None
    views = every[:request.get('wanted', len(every))]           # the others only lend their colours
    tolerance, folder = request['background_tolerance'], os.path.join(job, 'artifacts', 'export')
    picture = np.asarray(Image.open(os.path.join(job, 'picture.png')).convert('RGBA'))
    mask, colours = subject(picture, tolerance)
    square = framed(within(mask, request['region']), colours, side, .5)
    seen = Image.fromarray((square * 255 + .5).astype(np.uint8))
    seen.save(os.path.join(job, 'artifacts', 'seen.png'))
    own, fitted, images, found, drawn = {}, {}, {}, {}, True
    if request['mesh']:
        points = np.fromfile(os.path.join(job, 'points.bin'), '<f4').reshape(-1, 3).astype(np.float64)
        triangles = np.fromfile(os.path.join(job, 'triangles.bin'), '<u4').reshape(-1, 3).astype(np.int64)
        faces = np.fromfile(os.path.join(job, 'faces.bin'), '<i4').reshape(len(every), -1)
        maps, shown = surface_maps(points, triangles, faces, request['frames'], side)
        box, alphas = (points.min(axis=0), points.max(axis=0)), [np.asarray(s, np.float32) for s in shown]
        for k, view in enumerate(every):
            path = os.path.join(job, 'own_%s.png' % view['name'])
            if os.path.isfile(path):                            # a picture of the user wins over a drawn one
                mask, colours = subject(np.asarray(Image.open(path).convert('RGBA')), tolerance)
                if view['name'] == 'front' and request.get('front_is_picture'):
                    mask = within(mask, request['region'])
                colours = without_ground(mask, colours)
                own[k] = framed(mask, colours, side, 0., 1 / FRAME), framed(mask, np.ones_like(colours), side, 0., 1 / FRAME)[..., 0]
                left, top, right, bottom = bounds(mask)
                fitted[k] = stretched(without_ground(mask, colours, max(1, round(.008 * max(right - left, bottom - top)))), bounds(mask), bounds(shown[k].astype(np.float32)), (side, side))

        weights = dict((n, 12. if every[n]['name'] == 'front' else 4.) for n in own)          # where two differ, the front is what people look at

        def carry(some):
            trust = agreed(maps, shown, request['frames'], fitted, weights)
            return dict((k, carried(maps, shown, request['frames'], fitted, k, box, weights, trust)) for k in some)
        if request.get('pieces'):
            status.put('running', 'carrying')
            found, drawn = carried_by_part(job, request, points, triangles, faces, shown, fitted, weights, [k for k in range(len(views)) if k not in own]), False
        elif own:
            status.put('running', 'carrying')
            found = carry([k for k in range(len(views)) if k not in own])
            found = dict((k, image) for k, (image, known) in found.items() if known[shown[k]].mean() >= ENOUGH)
            drawn = len(found) + sum(k in own for k in range(len(views))) < len(views)
        if drawn and not request.get('pieces'):
            for k, image in zip(request['draw'], draw_views(home, request, maps[request['draw']], seen, status)):
                images[k] = image
                fitted.setdefault(k, np.asarray(image, np.float32) / 255)
            status.put('running', 'carrying')
            found.update((k, image) for k, (image, _) in carry([k for k in range(len(views)) if k not in own and k not in images and k not in found]).items())
        for k, image in found.items():              # rather from the user's pictures than from the image model
            images[k] = Image.fromarray((image * 255 + .5).astype(np.uint8))
        for k, (image, alpha) in own.items():
            images[k], alphas[k] = Image.fromarray(((image / np.maximum(alpha, 1e-3)[..., None]).clip(0, 1) * 255 + .5).astype(np.uint8)), alpha
    else:
        images = dict(enumerate(draw_views(home, request, direction_maps([v['direction'] for v in views], side), seen, status)))
    status.put('running', 'saving')
    upright = [images[k] for k in range(len(views))]
    sheet = Image.new('RGBA' if shown is not None else 'RGB', (side * len(views), side))
    for k, (view, image) in enumerate(zip(views, upright)):
        if shown is not None:
            image = image.copy()
            image.putalpha(Image.fromarray((alphas[k] * 255 + .5).astype(np.uint8)))
            if view['name'] in ('top', 'bottom'):       # drawn with the front the other way round
                image = image.rotate(180)
        image.save(os.path.join(folder, view['name'] + '.png'))
        sheet.paste(image, (side * k, 0))
    sheet.save(os.path.join(folder, 'sheet.png'))
    if request.get('normals'):
        import gc
        import torch
        gc.collect()                            # the image model is no longer needed
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        cuts = []
        for k, image in enumerate(upright):
            pixels = np.asarray(image.convert('RGBA'))
            if shown is None:
                cuts.append(subject(pixels, request['background_tolerance']))
            else:
                cuts.append((alphas[k], pixels[..., :3] / np.float32(255)))
        squares = [colour * mask[..., None] + 1 - mask[..., None] for mask, colour in cuts]
        sheet = Image.new('RGBA', (side * len(views), side))
        for k, (view, found, (mask, _)) in enumerate(zip(views, normals_of(home, squares, status), cuts)):
            if shown is not None:
                frame = request['frames'][k]
                turned = np.array([frame['right'], frame['up'], np.cross(frame['right'], frame['up'])])
                flat = maps[k][3:] * 2 - 1
                mesh = np.einsum('ij,jyx->yxi', turned, np.stack([flat[0], flat[2], -flat[1]]))
                if k in own:
                    mesh = stretched(without_ground(shown[k].astype(np.float32), mesh), bounds(shown[k].astype(np.float32)), bounds(mask), mask.shape)
                found = formed(found, mesh, mask)
            image = as_picture(found, mask)
            if shown is not None and view['name'] in ('top', 'bottom'):
                image[..., :2] = np.where(mask[..., None] > 0, 255 - image[..., :2], image[..., :2])        # half a turn: right and up change sides
                image = image[::-1, ::-1]
            image = Image.fromarray(np.ascontiguousarray(image))
            image.save(os.path.join(folder, 'normal' + view['name'] + '.png'))
            sheet.paste(image, (side * k, 0))
        sheet.save(os.path.join(folder, 'sheetnormals.png'))
    return {'device': device()[0], 'drawn': drawn}


def pipe_is_open():
    """Windows: whether the server still holds the other end of stdin.  Only a look, no read: while a read waits there,
    loading the libraries of numpy and torch looks at stdin too, and waits for ever."""
    import ctypes
    import msvcrt
    look = ctypes.WinDLL('kernel32', use_last_error=True).PeekNamedPipe
    look.argtypes, look.restype = [ctypes.c_void_p] * 2 + [ctypes.c_uint32] + [ctypes.c_void_p] * 3, ctypes.c_int
    return bool(look(msvcrt.get_osfhandle(0), None, 0, None, None, None))


def end_with_server():
    """The server holds the other end of stdin; when it is gone, nobody waits for this work."""
    try:
        if os.name == 'nt':
            while pipe_is_open():
                time.sleep(.5)
        else:
            while os.read(0, 1):            # not through sys.stdin, whose lock would break the end of the program
                pass
    finally:
        os._exit(3)


def main(home, job):
    status = Status(job)
    threading.Thread(target=end_with_server, daemon=True).start()
    try:
        status.put('running', 'starting')
        with open(os.path.join(job, 'REQUEST.json'), encoding='utf-8') as source:
            request = json.load(source)
        info = {'model': make_model, 'views': make_views, 'normals': make_normals, 'layers': make_layers}[request['make']](home, job, request, status)
        import torch
        if torch.cuda.is_available():
            info.update(gpu=torch.cuda.get_device_name(0), most_gpu_memory_gb=round(torch.cuda.max_memory_allocated() / 2 ** 30, 2))
        status.put('made', 'done', info=info)
        return 0
    except Refused as refused:
        status.put('failed', 'refused', reason=str(refused))
    except Exception as error:
        import traceback
        traceback.print_exc()
        text = '%s: %s' % (type(error).__name__, error)
        if 'out of memory' in text.lower():
            text = 'the GPU ran out of memory: close other programs that use it, or ask for a smaller size or fewer views'
        elif isinstance(error, (ImportError, FileNotFoundError, OSError)):
            text = 'the generator is not complete (%s): the user runs generator_setup.py again' % type(error).__name__
        status.put('failed', 'error', reason=text[:400])
    return 1


if __name__ == '__main__':
    sys.exit(main(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])))
