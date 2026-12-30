"""The separate process behind picture_generate: runs the image and 3D models on the GPU, in a Python of their own.

    <generator folder>/venv python -I -B generator_worker.py <generator folder> <job folder>

It reads <job>/REQUEST.json, writes <job>/STATUS.json as it goes, and leaves its files in <job>/artifacts/export; the
server checks them afterwards (picture_generate.py).  Nothing is downloaded here: generator_setup.py did that.

  make views   MV-Adapter (Apache 2.0) on Stable Diffusion XL: one picture -> the same subject from several directions;
               with a mesh, the pictures follow that mesh
  make model   TripoSG (MIT): one picture -> a closed triangle mesh, without colours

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
FILL = .9                 # share of the picture the subject takes
NEGATIVE = 'watermark, ugly, deformed, noisy, blurry, low contrast'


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
        # only small ones: a white shirt with a drawn outline is no gap
        outside |= np.isin(free, index[(sizes < .003 * area) & (sizes > .0002 * area) & (near < max(3, reach)) & (like < .7 * tolerance)])
    parts, count = ndimage.label(~outside)
    sizes = ndimage.sum(~outside, parts, np.arange(1, count + 1))
    solid = np.isin(parts, 1 + np.flatnonzero(sizes >= .002 * sizes.max()))
    # the pixels of an anti-aliased edge are part background: their share of the colour just inside
    share = np.clip(away / np.maximum(ndimage.maximum_filter(np.where(solid, away, 0), 5), 1e-6), 0, 1)
    mask = np.where(solid, np.where(ndimage.distance_transform_edt(solid) <= 1, share, 1), 0).astype(np.float32)
    whole = mask[..., None]
    return mask, np.where(whole > .1, (colour - ground * (1 - whole)) / np.maximum(whole, .1), colour).clip(0, 1).astype(np.float32)


def framed(mask, colours, side, ground, fill=FILL):
    """The subject in the middle of a square picture on an even ground (0-1): RGB floats."""
    from PIL import Image
    rows, columns = np.flatnonzero((mask > .5).any(axis=1)), np.flatnonzero((mask > .5).any(axis=0))
    if not len(rows) or not len(columns):
        raise Refused('no subject was found on the background')
    top, bottom, left, right = rows[0], rows[-1] + 1, columns[0], columns[-1] + 1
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


# ---- the surface of a field -------------------------------------------------------------------------------------------

def field_surface(values_at, depth, start=7, bound=1.005):
    """(points, triangles) where a field is 0, inside positive: a coarse grid first, then only cells near the surface."""
    from scipy import ndimage
    from skimage import measure

    def ask(cells, count):
        return values_at((cells.astype(np.float32) / count * 2 - 1) * bound)
    count = 2 ** start
    cells = np.stack(np.meshgrid(*[np.arange(count + 1)] * 3, indexing='ij'), axis=-1).reshape(-1, 3)
    grid = ask(cells, count).reshape((count + 1,) * 3)
    for level in range(start + 1, depth + 1):
        count = 2 ** level
        fine = np.empty((count + 1,) * 3, np.float32)
        fine[::2, ::2, ::2] = grid
        fine[1::2, ::2, ::2] = (grid[1:] + grid[:-1]) / 2
        fine[:, 1::2, ::2] = (fine[:, 2::2, ::2] + fine[:, :-2:2, ::2]) / 2
        fine[:, :, 1::2] = (fine[:, :, 2::2] + fine[:, :, :-2:2]) / 2
        inside = grid > 0
        box = np.ones((3, 3, 3), bool)
        near = ndimage.binary_dilation(inside, box) & ~ndimage.binary_erosion(inside, box, border_value=1)
        near = ndimage.binary_dilation(near, box)
        wanted = np.zeros(fine.shape, bool)
        i, j, k = (2 * n for n in np.nonzero(near))
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for c in (-1, 0, 1):
                    wanted[(i + a).clip(0, count), (j + b).clip(0, count), (k + c).clip(0, count)] = True
        wanted[::2, ::2, ::2] = False       # known already
        cells = np.argwhere(wanted)
        fine[wanted] = ask(cells, count)
        grid = fine
    # closed also where the shape touches the edge of the space
    grid = np.pad(grid, 1, constant_values=-1.)
    rim = np.concatenate([grid.take(n, axis).ravel() for axis in range(3) for n in (1, -2)])
    if (rim > 0).mean() > .5:
        raise Refused('the model filled the whole space instead of drawing a shape: try another seed')
    if not (grid > 0).any():
        raise Refused('the model saw no solid shape in this picture: try another seed or a clearer picture')
    points, triangles, _, _ = measure.marching_cubes(grid, 0.)
    return ((points - 1) / count * 2 - 1) * bound, triangles[:, ::-1]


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
    square = framed(*subject(picture, request['background_tolerance']), 1024, 1., 1 / 1.2)
    Image.fromarray((square * 255 + .5).astype(np.uint8)).save(os.path.join(job, 'artifacts', 'seen.png'))
    status.put('running', 'loading')
    pipe = TripoSGPipeline.from_pretrained(os.path.join(home, 'models', 'triposg'), torch_dtype=kind)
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
        points, triangles = fast_simplification.simplify(points.astype(np.float32), triangles.astype(np.int32), target_count=request['faces'])
        points, triangles, more = without_crumbs(points.astype(np.float64), triangles)
        crumbs += more
    points = stood_up(points, request['height'])
    points, triangles = parted(points, outward(points, triangles))
    np.asarray(points, '<f4').tofile(os.path.join(job, 'points.bin'))
    np.asarray(triangles, '<u4').tofile(os.path.join(job, 'triangles.bin'))
    return {'faces_before': full, 'crumbs_removed': crumbs, 'device': where}


def halved(forward):
    """unet.forward in two halves, without and with the prompt, so that the larger models fit into 11 GB."""
    import torch

    def run(sample, timestep, encoder_hidden_states=None, cross_attention_kwargs=None, down_intrablock_additional_residuals=None,
            added_cond_kwargs=None, return_dict=True, **more):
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


def make_views(home, job, request, status):
    import torch
    from PIL import Image
    from diffusers import AutoencoderKL
    sys.path.insert(0, os.path.join(home, 'source', 'MV-Adapter'))
    from mvadapter.models.attention_processor import DecoupledMVRowColSelfAttnProcessor2_0
    from mvadapter.pipelines.pipeline_mvadapter_i2mv_sdxl import MVAdapterI2MVSDXLPipeline
    from mvadapter.schedulers.scheduling_shift_snr import ShiftSNRScheduler
    where, kind = device()
    if where == 'cpu':
        kind = torch.bfloat16               # as 32-bit numbers the models alone would take some 20 GB
    side, views, shown = request['size'], request['views'], None
    picture = np.asarray(Image.open(os.path.join(job, 'picture.png')).convert('RGBA'))
    square = framed(*subject(picture, request['background_tolerance']), side, .5)
    seen = Image.fromarray((square * 255 + .5).astype(np.uint8))
    seen.save(os.path.join(job, 'artifacts', 'seen.png'))
    if request['mesh']:
        points = np.fromfile(os.path.join(job, 'points.bin'), '<f4').reshape(-1, 3).astype(np.float64)
        triangles = np.fromfile(os.path.join(job, 'triangles.bin'), '<u4').reshape(-1, 3).astype(np.int64)
        faces = np.fromfile(os.path.join(job, 'faces.bin'), '<i4').reshape(len(views), -1)
        control, shown = surface_maps(points, triangles, faces, request['frames'], side)
    else:
        control = direction_maps([v['direction'] for v in views], side)
    status.put('running', 'loading')
    vae = AutoencoderKL.from_pretrained(os.path.join(home, 'models', 'sdxl-vae'), torch_dtype=kind)
    pipe = MVAdapterI2MVSDXLPipeline.from_pretrained(os.path.join(home, 'models', 'sdxl'), vae=vae, torch_dtype=kind, variant='fp16', use_safetensors=True)
    pipe.scheduler = ShiftSNRScheduler.from_scheduler(pipe.scheduler, shift_mode='interpolated', shift_scale=8.)
    add_adapter(pipe, os.path.join(home, 'models', 'mv-adapter', 'mvadapter_%s_sdxl.safetensors' % ('ig2mv' if request['mesh'] else 'i2mv')), kind,
                num_views=len(views), **({'self_attn_processor': DecoupledMVRowColSelfAttnProcessor2_0} if request['mesh'] else {}))
    pipe.cond_encoder.to(device=where, dtype=kind)
    pipe.set_progress_bar_config(disable=True)
    pipe.enable_vae_slicing()
    if where == 'cuda':
        pipe.enable_model_cpu_offload()
    pipe.unet.forward = halved(pipe.unet.forward)
    steps = request['steps']

    def tell(_pipe, step, _time, _values):
        status.put('running', 'drawing', step=step + 1, steps=steps)
        return {}
    with torch.no_grad():
        images = pipe(request['about'] or 'high quality', height=side, width=side, num_inference_steps=steps, guidance_scale=request['guidance'],
                      num_images_per_prompt=len(views), control_image=torch.from_numpy(control).to(where, kind), control_conditioning_scale=1.,
                      reference_image=seen, reference_conditioning_scale=1., negative_prompt=NEGATIVE,
                      generator=torch.Generator('cpu').manual_seed(request['seed']), callback_on_step_end=tell).images
    status.put('running', 'saving')
    folder = os.path.join(job, 'artifacts', 'export')
    sheet = Image.new('RGBA' if shown is not None else 'RGB', (side * len(views), side))
    for k, (view, image) in enumerate(zip(views, images)):
        image = image.convert('RGB')
        if shown is not None:
            image.putalpha(Image.fromarray(shown[k].astype(np.uint8) * 255))
            if view['name'] in ('top', 'bottom'):       # drawn with the front the other way round
                image = image.rotate(180)
        image.save(os.path.join(folder, view['name'] + '.png'))
        sheet.paste(image, (side * k, 0))
    sheet.save(os.path.join(folder, 'sheet.png'))
    return {'device': where}


def end_with_server():
    """The server holds the other end of stdin; when it is gone, nobody waits for this work."""
    try:
        while os.read(0, 1):                # not through sys.stdin, whose lock would break the end of the program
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
        info = (make_model if request['make'] == 'model' else make_views)(home, job, request, status)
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
