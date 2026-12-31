"""Colour texture of a mesh from coloured front, side and back pictures of it.

Plain numpy, no Houdini (Python 2.7 worker and 3).  The mesh stands upright, faces +z and has one uv square.

  1. every texel gets its place and normal on the mesh
  2. each picture is laid over the outline of the mesh seen from its side; a single side picture serves both flanks
  3. remove_lighting: brightness that follows the direction of the surface is light, not colour, and is divided out
  4. pictures are joined in two bands: soft colours blend over a wide range, detail comes from the picture that sees the
     place best, so that no border shows
  5. what no picture shows takes the colour of its surroundings on the mesh, and colours run on past the uv islands
"""
import numpy as np

from quad_mesh import dot, gather, point_normals, unit
from turnaround_solve import grow, largest, shrink
from view_fit import POOR_OVERLAP, SAMPLES, Shot, axes

BUFFER_ROWS = 480     # height of the depth pictures that tell what is hidden
CLUSTERS = 8
OTHER_HUE, MOST_OTHER = .08, .35    # a slanted picture is left out when this share of what the first views show too has another hue
SEEN = .02            # weight from which on a picture counts fully
TRACE = .05            # differences from the colour of the skin up to this are no line
JOINING = .6          # how far joining may darken (or, by its inverse, brighten) what the pictures show
NEAR_RIM = .004       # share of the height: this close to where one part crosses in front of another a picture is not
CLEAR_RIM = .014      # trusted, since drawing and mesh never agree to the pixel; it counts fully from here on
SURE_VOLUME = .01     # an open part encloses at least this much for its area ** 1.5, or which side is outside cannot be told
EDGES = [(1, 0, -1, 0), (0, 0, 1, 0), (0, 1, 0, -1), (0, 0, 0, 1), (1, 0, 0, 0), (0, 1, 0, 0)]
EDGES += [tuple(-v for v in way) for way in EDGES]      # how the top, the left edge, the height and the width of a figure are tried
MOST_SHIFT, LEAST_GAIN = .08, .02   # an outline changes its size by less than this share, and only for this much more overlap
STEP_IN_DEPTH = .025  # share of the height between two parts that are apart


def to_linear(c):
    return np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)


def to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= .0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - .055)


# ---- texels -------------------------------------------------------------------------------------------------------

def raster(uv, triangles, resolution, chunk=2000000):
    """uv: corners (triangles, 3, 2).  For every texel its triangle (-1: none) and weights; row 0 is v = 0."""
    at = uv * resolution - .5
    low = np.maximum(np.ceil(at.min(axis=1) - 1e-6), 0).astype(int)
    high = np.minimum(np.floor(at.max(axis=1) + 1e-6), resolution - 1).astype(int)
    wide, tall = np.maximum(high[:, 0] - low[:, 0] + 1, 0), np.maximum(high[:, 1] - low[:, 1] + 1, 0)
    count = wide * tall
    owner = -np.ones(resolution * resolution, int)
    weights = np.zeros((resolution * resolution, 3))
    a, b, c = at[:, 0], at[:, 1], at[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    ends = np.cumsum(count)
    begin = 0
    while begin < len(count):
        end = max(begin + 1, int(np.searchsorted(ends, (ends[begin - 1] if begin else 0) + chunk)))
        t = np.repeat(np.arange(begin, end), count[begin:end])
        if len(t):
            offset = np.arange(len(t)) - np.repeat(ends[begin:end] - count[begin:end] - (ends[begin - 1] if begin else 0), count[begin:end])
            x, y = low[t, 0] + offset % wide[t], low[t, 1] + offset // wide[t]
            size = np.where(np.abs(area[t]) < 1e-12, np.inf, area[t])
            wb = ((x - a[t, 0]) * (c[t, 1] - a[t, 1]) - (y - a[t, 1]) * (c[t, 0] - a[t, 0])) / size
            wc = ((b[t, 0] - a[t, 0]) * (y - a[t, 1]) - (b[t, 1] - a[t, 1]) * (x - a[t, 0])) / size
            wa = 1 - wb - wc
            ok = np.isfinite(size) & (np.minimum(np.minimum(wa, wb), wc) >= -1e-6)
            where = (y * resolution + x)[ok]
            owner[where] = t[ok]
            weights[where] = np.stack([wa, wb, wc], 1)[ok]
        begin = end
    return owner, weights


# ---- pictures -----------------------------------------------------------------------------------------------------

def outward_faces(points, triangles):
    """The triangles with every connected part turned to face outwards, and how many faces were turned: parts made by a loft or
    a mirror often lie inside out, and would count as hidden everywhere.  Parts too flat to tell go with the rest."""
    names = np.arange(len(points))
    while True:                         # the smallest point number of each part
        least = names[triangles].min(axis=1)
        new = names.copy()
        for k in range(3):
            np.minimum.at(new, triangles[:, k], least)
        new = new[new]
        if (new == names).all():
            break
        names = new
    part = names[triangles[:, 0]]
    a, b, c = [points[triangles[:, k]] for k in range(3)]
    count = len(points)
    area = np.sqrt((np.cross(b - a, c - a) ** 2).sum(axis=1)) / 2
    size = np.bincount(part, area, count)
    middle = np.stack([np.bincount(part, area * (a + b + c)[:, k] / 3, count) for k in range(3)], 1) / np.maximum(size, 1e-30)[:, None]
    m = middle[part]
    volume = np.bincount(part, dot(a - m, np.cross(b - m, c - m)) / 6, count)
    whole = volume.sum() < 0
    open_ = np.sqrt(sum(np.bincount(part, np.cross(b - a, c - a)[:, k], count) ** 2 for k in range(3))) > 1e-4 * size
    sure = np.abs(volume) > np.where(open_, SURE_VOLUME, 1e-6) * size ** 1.5
    turned = np.where(sure, volume < 0, whole)[part]
    out = triangles.copy()
    out[turned] = triangles[turned][:, ::-1]
    return out, turned


def without_uv(uv, points, triangles):
    """The share of the faces that have a size on the model but none on the uv."""
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    p, q, r = [points[triangles[:, k]] for k in range(3)]
    real = (np.cross(q - p, r - p) ** 2).sum(axis=1) > 1e-20
    return float((real & (np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) < 1e-14)).sum()) / max(1, real.sum())


def uv_overlap(uv, owner, resolution):
    """How many times the faces would cover the texels they take: 1 when no two faces share a place."""
    a, b = uv[:, 1] - uv[:, 0], uv[:, 2] - uv[:, 0]
    return float(np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / 2 * resolution ** 2 / max(1, (owner >= 0).sum()))


class Picture(object):
    """One coloured figure; at() reads it at places given as shares of the height above the feet and beside the middle."""

    def __init__(self, name, rgb, mask):
        mask = largest(mask)
        ys, xs = np.nonzero(mask)
        if len(ys) < 200:
            raise ValueError('%s: the coloured figure is too small or missing' % name)
        top, bottom, left, right = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        self.name, self.width, self.height = name, float(right - left), float(bottom - top)
        pad = 4
        box = (slice(max(top - pad, 0), bottom + pad), slice(max(left - pad, 0), right + pad))
        self.top, self.left = float(top - box[0].start), float(left - box[1].start)
        self.corner = box[1].start, box[0].start
        self.mask = mask[box]
        rgb, core = to_linear(rgb[box]), shrink(self.mask, max(1, int(round(self.height / 500.))))
        values = np.where(core[:, :, None], rgb, 0)
        for _ in range(16):                 # the rim is mixed with the background: run the inner colours on over it
            new = grow(core) & ~core
            total, number = np.zeros_like(values), np.zeros(core.shape)
            for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
                there = np.roll(core, step, axis)
                total += np.where(there[:, :, None], np.roll(values, step, axis), 0)
                number += there
            values[new] = total[new] / np.maximum(number[new], 1)[:, None]
            core = core | new
        self.values = values

    def laid_over(self, places, low, high, axis, right):
        """Moves the edges of the figure a little where that covers the mesh better: one tuft of hair higher than the mesh, or a
        hand held wider, would shift the colours of the whole body.  Returns the overlap."""
        def match():
            return outline_match(self, places, low, high, axis, right)
        best = first = match()
        start = self.top, self.left, self.height, self.width
        for step in (.03, .015, .0075, .004):
            for _ in range(4):
                before = best
                for up, side, tall, wide in EDGES:
                    held = self.top, self.left, self.height, self.width
                    self.top, self.height = held[0] + up * step * start[2], held[2] + tall * step * start[2]
                    self.left, self.width = held[1] + side * step * start[3], held[3] + wide * step * start[3]
                    now = match() if abs(self.height / start[2] - 1) < MOST_SHIFT and abs(self.width / start[3] - 1) < MOST_SHIFT else 0
                    if now > best + 1e-4:
                        best = now
                    else:
                        self.top, self.left, self.height, self.width = held
                if best == before:
                    break
        if best < first + LEAST_GAIN:         # as good as it was
            self.top, self.left, self.height, self.width = start
            return first
        return best

    def flipped(self):
        other = Picture.__new__(Picture)
        other.__dict__.update(self.__dict__)
        other.values, other.mask = self.values[:, ::-1], self.mask[:, ::-1]
        other.left = self.mask.shape[1] - self.left - self.width
        return other

    def pixels(self, across, up):
        """across, up: 0-1 over the outline."""
        return self.left + across * self.width - .5, self.top + (1 - up) * self.height - .5

    def at(self, x, y):
        x, y = np.clip(x, 0, self.mask.shape[1] - 1.001), np.clip(y, 0, self.mask.shape[0] - 1.001)
        x0, y0 = x.astype(int), y.astype(int)
        fx, fy = (x - x0)[:, None], (y - y0)[:, None]
        v = self.values
        return (v[y0, x0] * (1 - fx) + v[y0, x0 + 1] * fx) * (1 - fy) + (v[y0 + 1, x0] * (1 - fx) + v[y0 + 1, x0 + 1] * fx) * fy


def nearest(values, x, y):
    return values[np.clip(np.floor(y + .5).astype(int), 0, values.shape[0] - 1), np.clip(np.floor(x + .5).astype(int), 0, values.shape[1] - 1)]


def widest(a):
    """The largest value of each cell and its four neighbours."""
    padded = np.pad(a, 1, 'edge')
    return np.max([a, padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:]], axis=0)


class Look(object):
    """One direction the mesh is seen from (rows of axes: right, up, towards the viewer), and what is hidden from there.  The
    picture is laid over the outline of the mesh; a slanted view brings a shot (view_fit.py) that knows its place."""

    def __init__(self, picture, axes, height, everything, shot=None):
        self.picture, self.axes, self.shot, self.size = picture, axes, shot, height
        self.lines = self.clear = self.skin = self.other_half = None        # see paint_lines.py
        flat = everything.dot(axes[:2].T)
        self.low, self.high = flat.min(axis=0), flat.max(axis=0)
        self.tall, self.wide = [int(round(BUFFER_ROWS * (self.high[k] - self.low[k]) / height)) + 1 for k in (1, 0)]
        self.hidden_by(everything)

    def hidden_by(self, places):
        places = places.dot(self.axes.T)
        self.depth = np.full((self.tall + 1) * (self.wide + 1), -np.inf)
        np.maximum.at(self.depth, self.cell(places), places[:, 2])
        # steep places leave gaps between the samples, through which what lies behind would look seen
        depth = self.depth.reshape(self.tall + 1, self.wide + 1)
        self.depth = -widest(-widest(depth)).reshape(-1)
        self.trust = self.away_from_rims()

    def away_from_rims(self):
        """0 beside a place where one part of the body crosses in front of another, 1 further off.  The outline against the
        empty background is no such place: the picture runs its own colours on there."""
        depth, step = self.depth.reshape(self.tall + 1, self.wide + 1), STEP_IN_DEPTH * self.size
        rim = np.zeros(depth.shape, bool)
        for one, other in ((depth[1:], depth[:-1]), (depth[:, 1:], depth[:, :-1])):
            there = np.isfinite(one) & np.isfinite(other)
            jump = np.zeros(one.shape, bool)
            jump[there] = np.abs(one[there] - other[there]) > step
            if one.shape[0] < depth.shape[0]:
                rim[1:] |= jump
                rim[:-1] |= jump
            else:
                rim[:, 1:] |= jump
                rim[:, :-1] |= jump
        distance, inside = np.zeros(depth.shape), rim
        for _ in range(int(np.ceil(CLEAR_RIM * BUFFER_ROWS))):
            distance += ~inside
            inside = grow(inside)
        distance[~inside] = CLEAR_RIM * BUFFER_ROWS
        return np.clip((distance / BUFFER_ROWS - NEAR_RIM) / (CLEAR_RIM - NEAR_RIM), 0, 1).reshape(-1)

    def cell(self, flat):
        up, across = [np.clip((flat[:, k] - self.low[k]) / self.size * BUFFER_ROWS, 0, most).astype(int) for k, most in ((1, self.tall), (0, self.wide))]
        return up * (self.wide + 1) + across

    def halved(self, middle, weight):
        """The same look, but every place takes the colour of its counterpart on the other side of x = middle."""
        other = Look.__new__(Look)
        other.__dict__.update(self.__dict__)
        other.other_half = middle, weight
        return other

    def seen(self, places, normals):
        flat = places.dot(self.axes.T)
        facing, cell = np.maximum(normals.dot(self.axes[2]), 0), self.cell(flat)
        return np.where(self.depth[cell] > flat[:, 2] + .015 * self.size, 0, facing * self.trust[cell])

    def read(self, places, normals):
        """Colours, and how squarely each place is seen (0: hidden or turned away)."""
        flat, facing = places.dot(self.axes.T), self.seen(places, normals)
        if self.other_half is not None:
            flat = flat * np.array([-1., 1., 1.]) + np.array([2 * self.other_half[0], 0, 0])
            facing = facing * self.other_half[1]
        if self.lines is not None:
            x, y = self.lines.pixels(*self.lines.places(flat))
        elif self.shot is None:
            across, up = [(flat[:, k] - self.low[k]) / max(self.high[k] - self.low[k], 1e-9) for k in (0, 1)]
            x, y = self.picture.pixels(across, up)
        else:
            x, y, _ = self.shot.place(places)
            x, y = x - self.picture.corner[0], y - self.picture.corner[1]
        if self.clear is not None:
            from paint_lines import drawn_instead, shown
            rgb = self.picture.at(x, y)
            part = nearest(self.clear, x, y) * shown(self, rgb, flat)
            if self.lines is not None:
                rgb, part = drawn_instead(self, rgb, part, flat)
            return rgb, facing * part
        return self.picture.at(x, y), facing


def outline_match(picture, places, low, high, axis, right):
    """Overlap of the outlines of the picture and of the mesh, 0-1, on equal terms: laid_over() would stretch the picture otherwise.
    A cell belongs to either as soon as any of it does, or one looks half a cell larger all around; and what the picture shows
    beyond the ends of the mesh counts as well, or feet could be cut off at no cost."""
    across = (places[:, axis] - low[axis]) / max(high[axis] - low[axis], 1e-9)
    up = (places[:, 1] - low[1]) / (high[1] - low[1])
    rows, wide, rim, part = 120, max(4, int(round(120 * (high[axis] - low[axis]) / (high[1] - low[1])))), 15, 5
    mesh = np.zeros((rows + 2 * rim, wide + 2 * rim), bool)
    mesh[rim + np.clip((up * rows).astype(int), 0, rows - 1), rim + np.clip(((across if right > 0 else 1 - across) * wide).astype(int), 0, wide - 1)] = True
    span = lambda count: ((np.arange((count + 2 * rim) * part) + .5) / part - rim) / count           # part places along each side of a cell
    x, y = picture.pixels(span(wide), span(rows))
    x, y = np.round(x).astype(int), np.round(y).astype(int)
    seen = picture.mask[np.clip(y, 0, picture.mask.shape[0] - 1)][:, np.clip(x, 0, picture.mask.shape[1] - 1)]
    seen[(y < 0) | (y >= picture.mask.shape[0])] = False
    seen[:, (x < 0) | (x >= picture.mask.shape[1])] = False
    seen = seen.reshape(rows + 2 * rim, part, wide + 2 * rim, part).any(axis=3).any(axis=1)
    return float((mesh & seen).sum()) / max(1, (mesh | seen).sum())


# ---- light --------------------------------------------------------------------------------------------------------

def shape_terms(n):
    """Smooth brightness patterns of a round body under any soft light (spherical harmonics without the constant)."""
    x, y, z = n.T
    return np.stack([x, y, z, x * y, y * z, x * z, x * x - y * y, 3 * z * z - 1], 1)


def color_groups(rgb, weight):
    """A group of similar hue and saturation for every sample."""
    hue = rgb / np.maximum(rgb.sum(axis=1), 1e-4)[:, None]
    centers = [np.average(hue, axis=0, weights=weight)]
    for _ in range(CLUSTERS - 1):
        far = np.min([dot(hue - c, hue - c) for c in centers], axis=0) * (weight > 0)
        if far.max() < .03 ** 2:
            break
        centers.append(hue[np.argsort(far)[-max(1, len(far) // 100)]])
    for _ in range(8):
        names = np.argmin([dot(hue - c, hue - c) for c in centers], axis=0)
        centers = [np.average(hue[names == k], axis=0, weights=weight[names == k] + 1e-9) if (names == k).any() else c
                   for k, c in enumerate(centers)]
    # two centres can end on one hue; its light and its dark places must stay one group
    same = np.array([[dot(c - d, c - d) < .03 ** 2 for d in centers] for c in centers])
    for _ in centers:
        same = same.dot(same)
    return np.unique(same.argmax(axis=1)[names], return_inverse=True)[1].reshape(-1)


LAMP = .3             # light from everywhere, against 1 from the lamp
TERMS = 13
PAIRS = 1.            # weight of places that two pictures show, against 1 for places of one hue


def light_terms(n, way):
    """shape_terms, a lamp from one side with some light from everywhere, how that changes when the lamp moves a little, and
    the brightness of the whole picture."""
    lit = np.maximum(n.dot(way), 0)
    return np.concatenate([shape_terms(n), np.log(LAMP + lit)[:, None], n * ((lit > 0) / (LAMP + lit))[:, None], np.ones((len(n), 1))], 1)


def lights_of(pictures):
    """pictures: [(rgb, normals as the viewer sees them, weight)] of the same places in the same order.  Returns for each the
    direction of its lamp and the coefficients of light_terms for the logarithm of its light, and the usual light.  All
    pictures are solved together: a surface has the same colour in every picture that shows it, and places of the same hue are
    taken to be equally bright, so a picture taken from the dark side comes out as bright as the others."""
    used = [weight > .15 for _, _, weight in pictures]
    count = len(pictures)
    if sum(int(u.sum()) for u in used) < 100:
        return [(np.array([0, 0, 1.]), np.zeros(TERMS))] * count, 0.
    bright = [np.log(np.maximum(dot(rgb, np.array([.2126, .7152, .0722])), .003)) for rgb, _, _ in pictures]
    names = color_groups(np.concatenate([p[0][u] for p, u in zip(pictures, used)]), np.concatenate([p[2][u] for p, u in zip(pictures, used)]))
    groups, ends = names.max() + 1, np.cumsum([0] + [int(u.sum()) for u in used])
    names = [names[ends[k]:ends[k + 1]] for k in range(count)]
    size, ways = TERMS * count + groups, [np.array([0, 0, 1.])] * count
    span = [slice(TERMS * k, TERMS * (k + 1)) for k in range(count)]
    pairs = [(k, other, np.nonzero(used[k] & used[other])[0]) for k in range(count) for other in range(k)]
    pairs = [p for p in pairs if len(p[2])]
    total = sum(float(pictures[k][2][used[k]].sum()) for k in range(count))
    found = np.zeros(size)
    for turn in range(4):
        lamp = turn > 0             # its direction is known roughly after the first round
        terms = [light_terms(p[1], way) for p, way in zip(pictures, ways)]
        own = [t[u] for t, u in zip(terms, used)]
        keep = np.concatenate([np.tile([1e-3] * 8 + [1e-3 if lamp else 1e3] + [3e-3 if lamp else 1e3] * 3 + [1e-5], count), np.full(groups, 1e-6)]) * total
        middle = None
        for _ in range(4 if turn < 3 else 6):
            miss_own = [bright[k][used[k]] - own[k].dot(found[span[k]]) - found[TERMS * count + names[k]] for k in range(count)]
            miss_two = [bright[k][at] - bright[o][at] - terms[k][at].dot(found[span[k]]) + terms[o][at].dot(found[span[o]]) for k, o, at in pairs]
            matrix, right = np.diag(keep), np.zeros(size)
            if middle is not None:
                middle = max(1.5 * float(np.median(np.abs(np.concatenate(miss_own + miss_two)))), .01)
            trust = lambda miss, weight: weight if middle is None else weight / np.maximum(np.abs(miss) / middle, 1) ** 2
            for k in range(count):
                w = trust(miss_own[k], pictures[k][2][used[k]])
                heavy = own[k] * w[:, None]
                matrix[span[k], span[k]] += own[k].T.dot(heavy)
                cross = np.stack([np.bincount(names[k], heavy[:, c], groups) for c in range(TERMS)])
                matrix[span[k], TERMS * count:] += cross
                matrix[TERMS * count:, span[k]] += cross.T
                at = np.arange(TERMS * count, size)
                matrix[at, at] += np.bincount(names[k], w, groups)
                right[span[k]] += heavy.T.dot(bright[k][used[k]])
                right[TERMS * count:] += np.bincount(names[k], w * bright[k][used[k]], groups)
            for (k, o, at), miss in zip(pairs, miss_two):
                w = trust(miss, PAIRS / (count - 1) * np.minimum(pictures[k][2][at], pictures[o][2][at]))
                a, b, value = terms[k][at], terms[o][at], w * (bright[k][at] - bright[o][at])
                matrix[span[k], span[k]] += a.T.dot(a * w[:, None])
                matrix[span[o], span[o]] += b.T.dot(b * w[:, None])
                cross = a.T.dot(b * w[:, None])
                matrix[span[k], span[o]] -= cross
                matrix[span[o], span[k]] -= cross.T
                right[span[k]] += a.T.dot(value)
                right[span[o]] -= b.T.dot(value)
            found = np.linalg.solve(matrix, right)
            middle = 0.
        parts = [found[s] for s in span]
        if turn < 3:
            for k, part in enumerate(parts):
                if not lamp:
                    ways[k] = unit(part[None, :3] + np.array([[0, 0, 1e-6]]))[0]
                elif part[8] > .2:
                    step = part[9:12] / part[8]
                    ways[k] = unit((ways[k] + step * min(1, .4 / max(np.sqrt(step.dot(step)), 1e-9)))[None])[0]
    light = np.concatenate([own[k].dot(parts[k]) for k in range(count)])
    return list(zip(ways, parts)), float(np.percentile(light, 70))


def without_light(rgb, normals, light, level, strength):
    way, part = light
    return rgb * np.exp(-strength * np.clip(light_terms(normals, way).dot(part) - level, -2.5, 1.5))[:, None]


# ---- joining ------------------------------------------------------------------------------------------------------

def spread(values, weight, edges, count, rounds):
    """Weighted mean over a neighbourhood on the mesh."""
    total, mass = values * weight[:, None], weight.copy()
    number = np.bincount(edges[:, 0], minlength=count) + 1.
    for _ in range(rounds):
        total = (total + gather(edges[:, 0], total[edges[:, 1]], count)) / number[:, None]
        mass = (mass + np.bincount(edges[:, 0], mass[edges[:, 1]], count)) / number
    return total / np.maximum(mass, 1e-12)[:, None], mass


def fill_unseen(values, known, edges, count):
    """Places no picture shows: the smoothest colours between their surroundings."""
    values, reached = np.where(known[:, None], values, 0), known.copy()
    i, j = edges.T
    for _ in range(400):
        weight = reached[j].astype(float)
        number = np.bincount(i, weight, count)
        mean = gather(i, values[j] * weight[:, None], count) / np.maximum(number, 1e-9)[:, None]
        change = ~known & (number > 0)
        values[change] = mean[change]
        if reached.all() and _ > 200:
            break
        reached |= change
    if not reached.all():
        values[~reached] = values[known].mean(axis=0) if known.any() else .5
    return values


def corners_of(quads):
    """Triangles of the faces; faces: list of point lists.  Returns point numbers and corner numbers."""
    points, corners, at = [], [], 0
    for ring in quads:
        for k in range(1, len(ring) - 1):
            points.append((ring[0], ring[k], ring[k + 1]))
            corners.append((at, at + k, at + k + 1))
        at += len(ring)
    return np.array(points), np.array(corners)


def other_hue(look, looks, places, normals):
    """Share of the places a picture and the first pictures both see squarely where their hues differ.  The outline alone
    cannot tell a picture of the front from one of the back."""
    hue = lambda rgb: rgb / np.maximum(rgb.sum(axis=1), 1e-4)[:, None]
    colors, facing = look.read(places, normals)
    differs, both = 0, 0
    for other in looks:
        shown, squarely = other.read(places, normals)
        used = (facing > .5) & (squarely > .5)
        differs += int((np.abs(hue(colors[used]) - hue(shown[used])).max(axis=1) > OTHER_HUE).sum()) if used.any() else 0
        both += int(used.sum())
    return differs / float(both) if both > 200 else 0.


OWN_BINS = 16           # steps per colour channel
OWN_NEAR = .03          # what lies within this share of the height around the part counts as its neighbours


def own_colors(points, triangles, normals, mine, looks, height):
    """A function (sRGB colours) -> 0-1: how much a colour belongs to the chosen faces (mine: their numbers) and not to what lies around
    them.  Told by how large a share of either the colour makes up, over all pictures: hair colour is most of the hair and little
    of the face beside it."""
    owner = np.zeros(len(triangles), bool)
    owner[mine] = True
    here = points[triangles[mine]].reshape(-1, 3)
    low, high = here.min(axis=0) - OWN_NEAR * height, here.max(axis=0) + OWN_NEAR * height
    middle = points[triangles].mean(axis=1)
    beside = ~owner & ((middle > low) & (middle < high)).all(axis=1)
    counts = []
    for part in (owner, beside):
        total = np.zeros((OWN_BINS,) * 3)
        if part.any():
            places, slants = over_all(points, triangles[part], normals)
            for look in looks:
                rgb, facing = look.read(places, slants)
                cells = np.clip((to_srgb(np.clip(rgb, 0, 1)) * OWN_BINS).astype(int), 0, OWN_BINS - 1)
                np.add.at(total, tuple(cells.T), facing ** 2)
        for axis in range(3):
            padded = np.pad(total, [(1, 1) if k == axis else (0, 0) for k in range(3)], 'edge')
            cut = lambda a, b: tuple(slice(a, b) if k == axis else slice(None) for k in range(3))
            total = (padded[cut(0, -2)] + 2 * padded[cut(1, -1)] + padded[cut(2, None)]) / 4.
        counts.append(total / max(total.sum(), 1e-9))
    share = np.clip((counts[0] / (counts[0] + counts[1] + 1e-6) - .35) / .3, 0, 1)

    def own(rgb):
        cells = np.clip((to_srgb(np.clip(rgb, 0, 1)) * OWN_BINS).astype(int), 0, OWN_BINS - 1)
        return share[tuple(cells.T)]
    return own


def flank_axes(turn, view):
    """A side picture whose body looks to the right (turn) or left, laid on the flank at view * x; on the flank it does not
    show it is seen through the body, which makes these axes left-handed."""
    return np.array([[0, 0, 1. if turn == 'right' else -1.], [0, 1., 0], [view, 0, 0]])


PER_CELL, MOST_PLACES = 4, 3000000


def over_all(points, triangles, normals):
    """(places, normals) spread evenly over the whole surface, about PER_CELL for each cell in which Look finds out what is
    hidden: with fewer, what lies in plain sight would look hidden."""
    a, b, c = [points[triangles[:, k]] for k in range(3)]
    area = np.sqrt((np.cross(b - a, c - a) ** 2).sum(axis=1))
    cell = float(points[:, 1].max() - points[:, 1].min()) / BUFFER_ROWS
    count = int(min(max(PER_CELL * area.sum() / 2 / cell ** 2, 60000), MOST_PLACES))
    dice = np.random.RandomState(0)
    owner = np.minimum(np.searchsorted(np.cumsum(area), (np.arange(count) + .5) / count * area.sum()), len(area) - 1)
    s, t = np.sqrt(dice.uniform(size=count)), dice.uniform(size=count)
    share = np.stack([1 - s, s * (1 - t), s * t], 1)
    blend = lambda values: sum(values[triangles[owner, k]] * share[:, k:k + 1] for k in range(3))
    return blend(points), unit(blend(normals))


def paint(points, faces, corner_uv, pictures, resolution, remove_lighting=1., padding=8, side_faces='auto', slanted=None,
          keep_misfits=False, chosen=None, own=False, forms=None):
    """points (n, 3), faces: lists of point numbers (any winding, outward normals follow from the volume), corner_uv: one
    uv per face corner in order, pictures {'front', 'back', 'side' or 'left' and 'right': (rgb, mask)}; further views
    are named in slanted {view: ((turn, up) degrees or None: search it, degrees it may differ)}.
    chosen: one bool per face, only these get texels; the pictures are still laid over the whole body and its light is found on all of it.
    forms: {view: (rgb, mask)}, the drawn normals the chosen faces were made from: the coloured pictures are laid on them line by line.
    own: leave out the colours that the pictures show rather on the parts beside the chosen faces.
    Returns sRGB (resolution, resolution, 3) 0-1 with row 0 at v = 0, and facts for the report."""
    points = np.asarray(points, float)
    triangles, corners = corners_of(faces)
    uv = np.asarray(corner_uv, float)[corners][:, :, :2]
    facing_out, turned = outward_faces(points, triangles)
    normals = point_normals(points, facing_out)
    if chosen is None:
        owner, weights = raster(uv, triangles, resolution)
        on = np.nonzero(owner >= 0)[0]
        overlap, bare = uv_overlap(uv, owner, resolution), without_uv(uv, points, triangles)
    else:
        mine = np.nonzero(np.asarray(chosen, bool)[np.repeat(np.arange(len(faces)), [len(f) - 2 for f in faces])])[0]
        owner, weights = raster(uv[mine], triangles[mine], resolution)
        on = np.nonzero(owner >= 0)[0]
        overlap, bare = uv_overlap(uv[mine], owner, resolution), without_uv(uv[mine], points, triangles[mine])
        owner[on] = mine[owner[on]]
    if not len(on):
        raise ValueError('no texel lies on the uv')
    rings, w = triangles[owner[on]], weights[on]
    blend = lambda values: sum(values[rings[:, k]] * w[:, k:k + 1] for k in range(3))
    places, slants = blend(points), unit(blend(normals))
    cover, cover_slants = (places, slants) if chosen is None else over_all(points, triangles, normals)
    low, high = points.min(axis=0), points.max(axis=0)
    shown = dict((name, Picture(name, *pictures[name])) for name in pictures)
    everything = np.concatenate([cover, points])
    height = float(high[1] - low[1])
    looks, matches, side_turn, left_out = [], {}, None, []
    for name, right, view in (('front', 1, 1), ('back', -1, -1)):
        if name in shown:
            matches[name] = shown[name].laid_over(cover, low, high, 0, right)
            looks.append(Look(shown[name], axes(0 if view > 0 else 180, 0), height, everything))
    turns = {}
    for name in ('side', 'left', 'right'):
        if name in shown:
            found = dict((turn, outline_match(shown[name], cover, low, high, 2, right)) for turn, right in (('right', 1), ('left', -1)))
            turns[name] = side_faces if name == 'side' and side_faces != 'auto' else 'right' if found['right'] >= found['left'] else 'left'
            matches[name] = shown[name].laid_over(cover, low, high, 2, 1 if turns[name] == 'right' else -1)
    if 'side' in turns:
        side_turn = turns['side']
        looks += [Look(shown['side'], flank_axes(side_turn, view), height, everything) for view in (-1, 1)]
    elif turns:
        # A body that looks to the right shows its right flank, whatever the picture is called.  Two pictures that look the
        # same way (one drawn mirrored), or one alone, go by their names.
        side_turn = '_'.join(turns[k] for k in ('left', 'right') if k in turns)
        by_turn = len(set(turns.values())) == len(turns)
        for name, turn in turns.items():
            flank = turn if by_turn and len(turns) == 2 else name
            views = (-1, 1) if len(turns) == 1 else (-1,) if flank == 'right' else (1,)
            looks += [Look(shown[name], flank_axes(turn, view), height, everything) for view in views]
    first, directions = list(looks), {}
    for name in sorted(slanted or {}):
        where, slack = slanted[name]
        samples, inside = everything[::max(1, len(everything) // SAMPLES)], largest(pictures[name][1])
        shots = [Shot(name, inside, turn, up, tilted=True, slack=slack)
                 for turn, up in ([where] if where else Shot(name, inside, 0, 0).likely(samples))]
        for shot in shots:
            shot.free = where is None
            shot.fit(samples)
        if where is None:           # of the outlines that fit the one whose hues agree with the first pictures
            thin = max(1, len(cover) // 10000)
            shot = min(shots, key=lambda s: other_hue(Look(shown[name], s.axes, height, everything, s), first, cover[::thin], cover_slants[::thin])
                       + 5 * max(0, max(t.overlap for t in shots) - .03 - s.overlap))
        directions[name] = [round(float(shot.turn) % 360, 1), round(float(shot.up), 1)]
        matches[name] = shot.overlap
        look = Look(shown[name], shot.axes, height, everything, shot)
        step = max(1, len(cover) // 40000)
        if not keep_misfits and (shot.overlap < POOR_OVERLAP or other_hue(look, first, cover[::step], cover_slants[::step]) > MOST_OTHER):
            left_out.append(name)
        else:
            looks.append(look)
    edges = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    edges = np.concatenate([edges, edges[:, ::-1]])
    count = len(points)
    fine, soft, detail, sharp, base, mass = [], np.zeros((count, 3)), np.zeros((len(on), 3)), np.zeros(len(on)), [], np.zeros(count)
    rounds = max(8, int(round(.05 * np.sqrt(count) * 2)))
    darkest, brightest = np.full((len(on), 3), np.inf), np.full((len(on), 3), -np.inf)
    line_match = {}
    if forms:
        from paint_lines import FRONT_FIRST, OTHER_HALF, line_up
        part, part_slants = over_all(points, triangles if chosen is None else triangles[mine], normals)
        least, most = part.min(axis=0), part.max(axis=0)

        def turned_to(rgb, mask):
            figure = Picture('form', rgb, mask)
            return max((1, -1), key=lambda right: outline_match(figure, part, least, most, 2, right))
        belongs = own_colors(points, triangles, normals, mine, looks, height) if chosen is not None else lambda rgb: np.ones(len(rgb))
        line_match = line_up(looks, forms, part, part_slants, turned_to, belongs)
        looks += [look.halved((least[0] + most[0]) / 2, OTHER_HALF) for look in looks if look.picture.name == 'front' and look.lines is not None]
    read = [(look.read(points, normals), look.read(places, slants)) for look in looks]
    if forms and looks[-1].other_half is not None:          # lines drawn in front and side view: once, from the front
        for k, look in enumerate(looks):
            if look.picture.name in turns:
                read[k] = tuple((rgb, facing * (1 - np.clip(np.maximum(own_half[1], other[1] / OTHER_HALF) / FRONT_FIRST, 0, 1)))
                                for (rgb, facing), own_half, other in zip(read[k], read[0], read[-1]))
    foreign = 0.
    if own and not forms and chosen is not None:
        from paint_lines import regions
        belongs, own_places = own_colors(points, triangles, normals, mine, looks, height), {}
        seen_before = sum(facing.sum() for _, (_, facing) in read)
        for look in looks:
            name = look.picture.name
            if name not in own_places:
                own_places[name] = regions(look.picture, belongs, True).astype(float)
            look.clear = own_places[name]
        dropped = [(look.read(points, normals), look.read(places, slants)) for look in looks]
        for look in looks:
            look.clear = None           # the light is found on the whole figure
        foreign = 1 - sum(facing.sum() for _, (_, facing) in dropped) / max(seen_before, 1e-9)
    else:
        dropped = read
    if remove_lighting > 0:
        # one picture drawn on both flanks has one light
        named = sorted(set(look.picture.name for look in looks))
        step = max(1, len(cover) // 9000)
        whole = [seen for _, seen in read] if chosen is None else [look.read(cover, cover_slants) for look in looks]
        parts = []
        for name in named:
            mine = [(look, seen) for look, seen in zip(looks, whole) if look.picture.name == name]
            best = np.argmax([facing[::step] for _, (_, facing) in mine], axis=0)
            pick = lambda values: np.stack(values)[best, np.arange(len(best))]
            parts.append((pick([rgb[::step] for _, (rgb, _) in mine]), pick([cover_slants[::step].dot(look.axes.T) for look, _ in mine]),
                          pick([facing[::step] for _, (_, facing) in mine])))
        found, level = lights_of(parts)
        lights = dict(zip(named, found))
    for look, ((at_points, facing_points), (at_texels, facing)) in zip(looks, dropped):
        if remove_lighting > 0:
            light = lights[look.picture.name]           # normals as the viewer of this picture sees them
            at_points = without_light(at_points, normals.dot(look.axes.T), light, level, remove_lighting)
            at_texels = without_light(at_texels, slants.dot(look.axes.T), light, level, remove_lighting)
        if forms and look.skin is not None:         # a face has one plain colour, under the hair too
            wide = np.repeat((look.skin ** 2)[None], count, axis=0)
            off = at_texels - look.skin ** 2            # traces of lines that were taken out
            size = np.clip((np.sqrt(dot(off, off)) - TRACE) / TRACE, 0, 1)
            at_texels = look.skin ** 2 + off * (size * size * (3 - 2 * size))[:, None]
        else:
            wide, _ = spread(at_points, facing_points ** 2 + 1e-9, edges, count, rounds)
        share = facing_points ** 1.5
        soft += wide * share[:, None]
        mass += share
        clear = facing > SEEN
        darkest[clear], brightest[clear] = np.minimum(darkest[clear], at_texels[clear]), np.maximum(brightest[clear], at_texels[clear])
        best = facing ** 8
        detail += (at_texels - blend(wide)) * best[:, None]
        sharp += best
        base.append(facing)
    known = mass > SEEN
    if forms and looks[0].skin is not None:
        soft, known, mass = np.repeat((looks[0].skin ** 2)[None], count, axis=0), np.ones(count, bool), np.ones(count)
    soft = fill_unseen(soft / np.maximum(mass, 1e-9)[:, None], known, edges, count)
    detail /= np.maximum(sharp, 1e-12)[:, None]
    seen = np.clip(np.max(base, axis=0) / .25, 0, 1)
    seen = seen * seen * (3 - 2 * seen)
    calm = blend(soft)
    # joining moves the brightness of a picture; it must not turn a dark line on light skin into a colour no picture has
    colors = np.clip(calm + detail * seen[:, None], np.minimum(darkest, calm) * JOINING, np.maximum(brightest, calm) / JOINING)
    colors = np.clip(colors, 0, 1)
    image, filled = np.zeros((resolution, resolution, 3)), np.zeros((resolution, resolution), bool)
    image.reshape(-1, 3)[on] = to_srgb(colors)
    filled.reshape(-1)[on] = True
    blank = image[filled].mean(axis=0)
    for _ in range(padding):
        new = grow(filled) & ~filled
        total, number = np.zeros_like(image), np.zeros(filled.shape)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            there = np.roll(filled, step, axis)
            there[(0 if step > 0 else -1,) if axis == 0 else (slice(None), 0 if step > 0 else -1)] = False
            total += np.where(there[:, :, None], np.roll(image, step, axis), 0)
            number += there
        new &= number > 0
        image[new] = total[new] / number[new][:, None]
        filled |= new
    image[~filled] = blank
    facts = {'covered': len(on) / float(resolution ** 2), 'unseen': float((np.max(base, axis=0) < .05).mean()),
             'outline_match': matches, 'side_faces': side_turn, 'left_out': left_out, 'directions': directions,
             'foreign_colors': float(foreign), 'line_match': line_match, 'uv_overlap': overlap, 'without_uv': bare, 'turned_faces': int(turned.sum()), 'kept_faces': int((~turned).sum())}
    return image, facts
