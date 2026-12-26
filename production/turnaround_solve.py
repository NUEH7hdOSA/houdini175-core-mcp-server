"""Base body from a turnaround: front, side and back pictures of one body with its normal map drawn on it.

Plain numpy, no Houdini (Python 2.7 worker and 3).  Pictures are float arrays 0-1, row 0 at the top, as stored in the
file (no colour conversion).

  1. cut the body out of the background and, on a sheet, find the panels
  2. bring every view to the same height; find out which way green and red point from the silhouette
  3. integrate the front and the back normals into two depth maps that close at the silhouette (least squares); the
     outline of the side view fixes how far each row reaches forward and backward
  4. half thickness squared minus distance to the middle squared is a smooth field; quad_mesh.py makes the mesh

World: +y up, the body faces +z, its left hand is at +x.  Front picture: right is +x.  Back picture: right is -x.
"""
import math

import numpy as np

ROWS = 320            # the body is this many pixels high while depths are solved
MIN_ROWS = 48
LINE_SHARE, LINE_ROWS = .6, .012         # a floor line: runs over this share of the width, at most this share of the height thick
BLOWN_UP = .9, .6     # how strongly a true normal picture leans as its blown up outline does (red, green)
LEAN = .2             # red and green leaning into each other this much are a tint, not a shape
SHORT, ON_EDGE, MOST_LINES = .8, .2, .06   # drawn lines: colours this much too short or this near to edge-on, at most this share of the figure
SHEET_GAP = .004      # of the sheet width: narrower gaps do not separate panels
ANGLE = .7            # radians between two pixels at which their surfaces count as half connected
FLOOR = .002          # weight that is left between pixels of different surfaces
PROFILE = 3.          # weight of the side outline
ROUNDS = 5


class Refused(ValueError):
    """The pictures cannot be used; the text is for the client."""


# ---- cutting out --------------------------------------------------------------------------------------------------

def label(mask):
    """Connected regions (4 neighbours): labels (0 outside) and their sizes, found from runs of each row."""
    height, width = mask.shape
    padded = np.zeros((height, width + 2), np.int8)
    padded[:, 1:-1] = mask
    step = np.diff(padded, axis=1)
    rows, starts = np.nonzero(step == 1)
    ends = np.nonzero(step == -1)[1]
    parent = list(range(len(rows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    first = np.searchsorted(rows, np.arange(height + 1)).tolist()
    s, e = starts.tolist(), ends.tolist()
    for y in range(1, height):
        a, b = first[y - 1], first[y]
        while a < first[y] and b < first[y + 1]:
            if s[a] < e[b] and s[b] < e[a]:
                i, j = root(a), root(b)
                if i != j:
                    parent[max(i, j)] = min(i, j)
            if e[a] < e[b]:
                a += 1
            else:
                b += 1
    roots = np.array([root(i) for i in range(len(parent))], int)
    names, index = np.unique(roots, return_inverse=True)
    sizes = np.zeros(len(names) + 1, int)
    np.add.at(sizes, index + 1, ends - starts)
    marks = np.zeros(height * (width + 1) + 1, int)
    np.add.at(marks, rows * (width + 1) + starts, index + 1)
    np.add.at(marks, rows * (width + 1) + ends, -(index + 1))
    return np.cumsum(marks[:-1]).reshape(height, width + 1)[:, :-1], sizes


def grow(mask, times=1):
    for _ in range(times):
        out = mask.copy()
        out[1:] |= mask[:-1]
        out[:-1] |= mask[1:]
        out[:, 1:] |= mask[:, :-1]
        out[:, :-1] |= mask[:, 1:]
        mask = out
    return mask


def shrink(mask, times=1):
    wide = np.zeros((mask.shape[0] + 2 * times, mask.shape[1] + 2 * times), bool)
    wide[times:-times, times:-times] = mask
    return ~grow(~wide, times)[times:-times, times:-times]


def ground_lines(empty):
    """[(first row, row after the last)] of thin lines drawn across most of the picture, such as the floor the figures stand on."""
    height, width = empty.shape
    out = []
    for y in range(height):
        if (~empty[y]).sum() < LINE_SHARE * width:
            continue
        edges = np.concatenate([[-1], np.nonzero(empty[y])[0], [width]])
        if np.diff(edges).max() - 1 >= LINE_SHARE * width:
            if out and out[-1][1] == y:
                out[-1][1] = y + 1
            else:
                out.append([y, y + 1])
    return [(a, b) for a, b in out if b - a <= max(3, LINE_ROWS * height)]


def without_lines(empty, lines):
    """The lines are empty too, but for what stands on them."""
    out = empty.copy()
    for a, b in lines:
        a, b = max(a - 1, 0), min(b + 1, len(empty))      # the soft edge of the line as well
        out[a:b] |= empty[max(a - 1, 0)]
    return out


def cut_out(rgb, alpha=None, tolerance=.06):
    """True where the picture shows the body."""
    if alpha is not None and (alpha < .5).mean() > .02:
        return alpha >= .5
    height, width = rgb.shape[:2]
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    ground = np.median(border, axis=0)
    if (np.abs(border - ground).max(axis=1) < tolerance).mean() < .6:
        raise Refused('the background is not one flat colour: use a plain background or a transparent PNG')
    far = np.abs(rgb - ground).max(axis=2)
    empty = far < tolerance
    lines = ground_lines(empty)
    empty = without_lines(empty, lines)
    padded = np.ones((height + 2, width + 2), bool)
    padded[1:-1, 1:-1] = empty
    names, sizes = label(padded)
    outside = names == names[0, 0]
    # gaps the body closes off, such as between an arm and the waist: flat patches of exactly the background colour
    strict = np.zeros_like(padded)
    strict[1:-1, 1:-1] = without_lines(far < min(tolerance, .02), lines)
    names, sizes = label(strict & ~outside)
    for i in np.nonzero(sizes >= max(30, 2e-5 * height * width))[0]:
        patch = names == i
        ring = grow(patch, 4) & ~grow(patch, 2)
        around = np.zeros_like(rgb[:, :, 0])
        around = far[ring[1:-1, 1:-1]]
        if i and len(around) and np.percentile(around, 25) > .2:
            outside |= grow(patch, 1) & padded
    return ~outside[1:-1, 1:-1]


def largest(mask, share=.02):
    """Drops specks: regions smaller than a share of the largest one."""
    names, sizes = label(mask)
    keep = sizes >= max(1, share * sizes.max())
    keep[0] = False
    return keep[names]


def panels(mask, count):
    """[(top, bottom, left, right)] of the figures on a sheet: next to each other, or in rows from the top."""
    names, sizes = label(mask)
    if len(sizes) < 2:
        raise Refused('no figure was found on the background')
    big = sizes >= .05 * sizes.max()
    big[0] = False
    figures = big[names]

    def spans_of(used):
        edges = np.diff(np.concatenate([[0], used.astype(int), [0]]))
        joined = []
        for start, end in zip(np.nonzero(edges == 1)[0].tolist(), np.nonzero(edges == -1)[0].tolist()):
            if joined and start - joined[-1][1] < SHEET_GAP * max(mask.shape):
                joined[-1][1] = end
            else:
                joined.append([start, end])
        return joined
    joined = [(0, mask.shape[0], left, right) for left, right in spans_of(figures.any(axis=0))]
    if len(joined) != count:
        rows = [(top, bottom, left, right) for top, bottom in spans_of(figures.any(axis=1))
                for left, right in spans_of(figures[top:bottom].any(axis=0))]
        joined = rows if len(rows) == count else joined
    if len(joined) != count:
        raise Refused('the sheet shows %d separate figures but order names %d views: leave empty background between the '
                      'figures, set order to what the sheet shows, or give one picture per view' % (len(joined), count))
    return joined


# ---- one view -----------------------------------------------------------------------------------------------------

def shrink_picture(values, mask, box, rows):
    """Area average over the body pixels of box (top, bottom, left, right); returns values, coverage."""
    top, bottom, left, right = box
    scale = (bottom - top) / float(rows)
    middle, half = (left + right) / 2., int(math.ceil((right - left) / 2. / scale)) + 3
    pad = 2

    def spread(start, count, size):
        """Matrix that averages source pixels into target pixels."""
        lo = start + np.arange(count)[:, None] * scale
        cells = np.arange(size)[None]
        if scale >= 1:
            return np.clip(np.minimum(lo + scale, cells + 1) - np.maximum(lo, cells), 0, 1) / scale
        at = lo + scale / 2. - .5
        return np.clip(1 - np.abs(at - cells), 0, 1)
    down = spread(top - pad * scale, rows + 2 * pad, mask.shape[0])
    across = spread(middle - half * scale, 2 * half, mask.shape[1])
    cover = down.dot(mask.astype(float)).dot(across.T)
    total = np.stack([down.dot(np.where(mask > 0, values[:, :, k], 0)).dot(across.T) for k in range(values.shape[2])], 2)
    return total / np.maximum(cover, 1e-9)[:, :, None], cover


def fill_from_inside(normals, good, wanted):
    """Gives unreliable pixels the mean of their good neighbours, ring by ring."""
    normals, good = np.where(good[:, :, None], normals, 0), good.copy()
    for _ in range(64):
        todo = wanted & ~good & grow(good)
        if not todo.any():
            break
        total = np.zeros_like(normals)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            total += np.roll(normals * good[:, :, None], step, axis)
        normals[todo] = unit(total[todo])
        good |= todo
    return normals


def soft_edge(rgb, mask):
    """How much of each pixel the body covers: smoothly drawn edges mix body and background, and the mask takes in every pixel
    that shows a trace of the body, which would make thin parts thicker."""
    core = shrink(mask, 3)
    if mask.all() or not core.any():
        return mask.astype(float)
    ground = np.median(rgb[~mask], axis=0)
    inner, known = np.where(core[:, :, None], rgb, 0), core
    for _ in range(4):                       # the colour a little further inside
        new = grow(known) & mask & ~known
        total, number = np.zeros_like(inner), np.zeros(mask.shape)
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            there = np.roll(known, step, axis)
            total += np.where(there[:, :, None], np.roll(inner, step, axis), 0)
            number += there
        inner[new] = (total / np.maximum(number, 1)[:, :, None])[new]
        known = known | new
    full = inner - ground
    size = (full * full).sum(axis=2)
    share = ((rgb - ground) * full).sum(axis=2) / np.maximum(size, 1e-9)
    edge = known & ~core & (size > .04)
    return np.where(edge, np.clip(share, 0, 1), mask.astype(float))


def unit(v):
    return v / np.maximum(np.sqrt((v * v).sum(axis=-1)), 1e-9)[..., None]


def outward(cover):
    """2D direction (right, up) out of the silhouette, and the pixels along it."""
    soft = cover.copy()
    for _ in range(2):
        for axis in (0, 1):
            soft = (np.roll(soft, 1, axis) + 2 * soft + np.roll(soft, -1, axis)) / 4.
    gy, gx = np.gradient(soft)
    out = np.stack([-gx, gy], 2)
    size = np.sqrt((out * out).sum(axis=2))
    inside = cover > .5
    rim = inside & ~shrink(inside, 3) & (size > .05)
    return out / np.maximum(size, 1e-9)[:, :, None], rim


def drawn_lines(raw, core):
    """Pixels of lines drawn over the normals (lashes, eyebrows, folds): too dark for a normal, or on edge away from the outline.
    They would open slits in the surface."""
    lengths = np.sqrt((raw * raw).sum(axis=2))
    if not core.any():
        return np.zeros(core.shape, bool)
    height = float(np.ptp(np.nonzero(core.any(axis=1))[0]) + 1)
    facing = 1. if raw[core][:, 2].mean() >= 0 else -1.
    deep = shrink(core, max(3, int(round(height / 40.))))
    line = core & (lengths < SHORT * np.median(lengths[core])) | deep & (raw[:, :, 2] * facing < ON_EDGE * lengths)
    if line.sum() > MOST_LINES * core.sum():      # not lines on normals but another kind of picture
        return np.zeros(core.shape, bool)
    return grow(line, max(1, int(round(height / 250.)))) & core


class View(object):
    """One figure: normals (right, up, towards the viewer) and coverage on a common pixel size."""

    def __init__(self, name, rgb, mask, rows=ROWS, flips=None, lines=False):
        ys, xs = np.nonzero(mask)
        if len(ys) < 200:
            raise Refused('%s: the figure is too small or missing' % name)
        self.name = name
        self.box = (int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
        if self.box[1] - self.box[0] < MIN_ROWS * 2:
            raise Refused('%s: the figure is only %d pixels high; use at least %d' % (name, self.box[1] - self.box[0], 2 * MIN_ROWS))
        raw = rgb * 2 - 1
        core = shrink(mask, max(1, int(round((self.box[1] - self.box[0]) / 700.))))
        lengths = np.sqrt((raw[core] ** 2).sum(axis=1)) if core.any() else np.zeros(1)
        self.unit_share = float((np.abs(lengths - 1) < .2).mean())
        lines = drawn_lines(raw, core) if lines else np.zeros(core.shape, bool)
        mean, cover = shrink_picture(raw, core & ~lines, self.box, rows)
        _, self.cover = shrink_picture(raw[:, :, :1], soft_edge(rgb, mask), self.box, rows)
        self.inside = largest(self.cover >= .5)
        self.n = unit(fill_from_inside(unit(mean), (cover > .25) & self.inside, self.inside))
        self.flips, self.rim_match = self.orient(flips)

    def orient(self, flips):
        """Signs of red, green and blue that make the normals lean outwards along the silhouette and face the viewer."""
        out, rim = outward(self.cover)
        n = self.n[rim]
        lean = [float((n[:, k] * out[rim][:, k]).sum() / max(np.abs(out[rim][:, k]).sum(), 1e-9)) for k in (0, 1)]
        facing = float(self.n[self.inside][:, 2].mean())
        if flips is None:
            flips = tuple(1 if v >= 0 else -1 for v in lean + [facing])
        self.n = self.n * np.array(flips, float)
        self.n[:, :, 2] = np.maximum(self.n[:, :, 2], 0.02)
        self.n = unit(self.n) * self.inside[:, :, None]
        return flips, min(lean[0] * flips[0], lean[1] * flips[1])

    def lean(self):
        out, rim = outward(self.cover)
        return min(float((self.n[rim][:, k] * out[rim][:, k]).sum() / max(np.abs(out[rim][:, k]).sum(), 1e-9)) for k in (0, 1))

    def mirrored(self):
        """The same view seen through the body: the columns of the back view run like those of the front view."""
        other = View.__new__(View)
        other.__dict__.update(self.__dict__)
        other.cover, other.inside = self.cover[:, ::-1], self.inside[:, ::-1]
        other.n = self.n[:, ::-1] * np.array([-1., 1., 1.])
        return other

    def widened(self, half):
        """Adds or cuts empty columns so that the picture is 2 * half wide around its middle."""
        now = self.cover.shape[1] // 2

        def fit(a):
            if half <= now:
                return a[:, now - half:now + half]
            pad = [(0, 0), (half - now, half - now)] + [(0, 0)] * (a.ndim - 2)
            return np.pad(a, pad, 'constant')
        self.cover, self.inside, self.n = fit(self.cover), fit(self.inside), fit(self.n)
        return self


def blown_up(inside):
    """Normals of the outline blown up like a balloon, round across an arm or a leg."""
    height, width = inside.shape
    ys, xs = np.nonzero(inside)
    index = np.full((height + 2, width + 2), len(ys))
    index[ys + 1, xs + 1] = np.arange(len(ys))
    beside = [index[ys + 1 + a, xs + 1 + b] for a, b in ((0, 1), (0, -1), (1, 0), (-1, 0))]
    x, rest = np.zeros(len(ys)), np.full(len(ys), 2.)      # the squared height falls off evenly: conjugate gradients
    way, size = rest.copy(), 4. * len(ys)
    for _ in range(600):
        wide = np.append(way, 0.)
        push = 4 * way - sum(wide[k] for k in beside)
        step = size / way.dot(push)
        x, rest = x + step * way, rest - step * push
        now = rest.dot(rest)
        if now < 1e-8 * len(ys):
            break
        way, size = rest + now / size * way, now
    square = np.zeros((height, width))
    square[inside] = x
    down, across = np.gradient(square)
    twice = 2 * np.sqrt(np.maximum(square, 1e-6))
    return unit(np.stack([-across / twice, down / twice, np.ones_like(twice)], 2))


def straighten(views, all_views):
    """Normal pictures painted by an AI or by hand often carry the same tint everywhere, as if lit from a corner: red and green
    lean into each other.  Compares views with their blown up outlines and takes that out of all_views; true normals stay as they are.
    Returns how far the colours leaned (0: not at all), and whether they were changed."""
    found = []
    for view in views:
        there = shrink(view.inside, 2)
        drawn = np.column_stack([view.n[there][:, :2], np.ones(int(there.sum()))])
        found.append(np.linalg.lstsq(drawn, blown_up(view.inside)[there][:, :2], rcond=-1)[0].T)
    turn = np.mean(found, axis=0) / np.array(BLOWN_UP)[:, None]
    lean = float(max(abs(turn[0, 1]), abs(turn[1, 0]), abs(turn[0, 2]), abs(turn[1, 2])))
    if lean < LEAN:
        return lean, False
    for view in all_views:
        flat = view.n[:, :, :2].dot(turn[:, :2].T) + turn[:, 2]
        size = np.sqrt((flat * flat).sum(axis=2))
        flat = flat * (np.minimum(size, .995) / np.maximum(size, 1e-9))[:, :, None]
        view.n = np.dstack([flat, np.sqrt(1 - (flat * flat).sum(axis=2))]) * view.inside[:, :, None]
        view.rim_match = view.lean()
    return lean, True


def shifted(view, step):
    out = View.__new__(View)
    out.__dict__.update(view.__dict__)
    out.cover, out.inside, out.n = [np.roll(a, step, 1) for a in (view.cover, view.inside, view.n)]
    return out


def overlap(a, b):
    return float((a & b).sum()) / max(1, (a | b).sum())


def symmetric(view):
    """Both halves made alike (front and back views)."""
    other = view.mirrored()
    best = max(range(-12, 13), key=lambda s: (overlap(view.inside, np.roll(other.inside, s, 1)), -abs(s)))
    out = shifted(view, -(best // 2))
    other = out.mirrored()
    out.cover = (out.cover + other.cover) / 2
    out.inside = largest(out.cover >= .5)
    n = np.where(out.inside[:, :, None], unit(out.n + other.n + 1e-9 * np.array([0, 0, 1.])), 0)
    lonely = out.inside & (np.abs(n).sum(axis=2) < 1e-6)
    out.n = fill_from_inside(n, out.inside & ~lonely, out.inside)
    return out


def register(front, back):
    """Slides the back view sideways onto the front view."""
    best = max(range(-12, 13), key=lambda s: (overlap(front.inside, np.roll(back.inside, s, 1)), -abs(s)))
    return shifted(back, best)


# ---- depth --------------------------------------------------------------------------------------------------------

class Rows(object):
    """Least squares equations weight * (sum of coefficient * unknown - value) = 0, solved by conjugate gradients."""

    def __init__(self, count):
        self.count, self.parts = count, []

    def add(self, a, b, value, weight):
        """x[a] - x[b] = value; b None: x[a] = value."""
        self.parts.append((a, b, value, weight))

    def solve(self, start, steps=600, goal=1e-6):
        n = self.count
        pairs = [p for p in self.parts if p[1] is not None and len(p[0])]
        single = [p for p in self.parts if p[1] is None and len(p[0])]
        a, b, v, w = [np.concatenate([p[k] for p in pairs]) for k in range(4)]
        diagonal = np.bincount(a, w, n) + np.bincount(b, w, n) + 1e-9
        right = np.bincount(a, w * v, n) - np.bincount(b, w * v, n)
        extra = np.zeros(n)
        for i, _, value, weight in single:
            extra += np.bincount(i, weight, n)
            right += np.bincount(i, weight * value, n)
        diagonal += extra
        extra += 1e-9

        def apply(x):
            flow = w * (x[a] - x[b])
            return np.bincount(a, flow, n) - np.bincount(b, flow, n) + extra * x
        x = start.copy()
        r = right - apply(x)
        z = r / diagonal
        p, rz = z.copy(), float(r.dot(z))
        first = max(float((right * right / diagonal).sum()), 1e-30)
        for _ in range(steps):
            if rz < goal * goal * first:
                break
            q = apply(p)
            step = rz / float(p.dot(q))
            x += step * p
            r -= step * q
            z = r / diagonal
            before, rz = rz, float(r.dot(z))
            p = z + rz / before * p
        return x


def slope(n1, n2, k, distance):
    """Depth change from pixel 1 to pixel 2; exact on circles, which matters where the surface turns away."""
    return -distance * (n1[:, k] + n2[:, k]) / np.maximum(n1[:, 2] + n2[:, 2], .04)


def closeness(n1, n2):
    angle = np.arccos(np.clip((n1 * n2).sum(axis=1), -1, 1))
    return np.maximum(np.exp(-(angle / ANGLE) ** 2), FLOOR)


def surface_equations(rows, n, inside, index, offset, sign):
    """Neighbouring pixels of one view; sign -1 for the back, whose depth runs the other way."""
    for axis, k, step in ((1, 0, 1.), (0, 1, -1.)):
        one = (slice(None), slice(None, -1)) if axis else (slice(None, -1), slice(None))
        two = (slice(None), slice(1, None)) if axis else (slice(1, None), slice(None))
        both = inside[one] & inside[two]
        n1, n2 = n[one][both], n[two][both]
        rows.add(index[two][both] + offset, index[one][both] + offset, sign * slope(n1, n2, k, step), closeness(n1, n2))


def rim_height(n, cover, inside):
    """The outermost pixels, their height above the silhouette (where front and back meet) and distance from it."""
    out, _ = outward(cover)
    rim = inside & ~shrink(inside, 1)
    lean = np.clip((n * np.concatenate([out, np.zeros_like(out[:, :, :1])], 2)).sum(axis=2), 0, 1)
    # distance from the pixel centre to the edge, from the coverage of the pixel and the empty one beyond it
    beyond = np.zeros_like(cover)
    for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
        there = np.roll(inside, step, axis)
        beyond = np.maximum(beyond, np.where(there, 0, np.roll(cover, step, axis)))
    distance = np.clip(cover + beyond - .5, .1, 1.5)
    return rim, distance * (lean + 1) / np.maximum(n[:, :, 2], .15), distance


def outline(side):
    """For every row the backmost and frontmost position of the side view (column units, the body facing right)."""
    height, width = side.inside.shape
    any_ = side.inside.any(axis=1)
    lo, hi = np.zeros(height), np.zeros(height)
    for y in np.nonzero(any_)[0]:
        xs = np.nonzero(side.inside[y])[0]
        first, last = xs[0], xs[-1]
        lo[y] = first + 1 - min(1., side.cover[y, first] + (side.cover[y, first - 1] if first else 0)) - width / 2.
        hi[y] = last + min(1., side.cover[y, last] + (side.cover[y, last + 1] if last + 1 < width else 0)) - width / 2.
    return any_, lo, hi


def row_extreme(values, inside, top):
    """Column of the largest (top) or smallest value of each row."""
    filled = np.where(inside, values if top else -values, -np.inf)
    return filled.argmax(axis=1)


def partners(zf, zb, inside, deep):
    """A body that stands on both feet has two legs alike, but the outline of the side view reaches only one of them.
    Returns (row, column) of the frontmost and of the backmost pixels of the parts that mirror the one that sets the outline;
    nothing when most of them are much thinner than the side view, as in a stride."""
    ahead, behind, depth = [], [], []
    middle = inside.shape[1] / 2.
    for y in np.nonzero(deep > 0)[0]:
        edges = np.diff(np.concatenate([[0], inside[y].astype(int), [0]]))
        runs = list(zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]))
        for values, found, sign in ((zf, ahead, 1), (zb, behind, -1)):
            tops = [a + (sign * values[y, a:b]).argmax() for a, b in runs]
            if len(runs) < 2:
                continue
            first = int(np.argmax([sign * values[y, t] for t in tops]))
            a, b = runs[first]
            for (c, d), top in zip(runs, tops):
                if c != a and abs((a + b + c + d) / 2. - 2 * middle) < .35 * (b - a) + 3 and .7 < (d - c) / float(b - a) < 1.43:
                    found.append((y, top))
                    depth.append((zf[y, c:d].max() - zb[y, c:d].min()) / deep[y])
    if not depth or np.median(depth) < .6:
        ahead = behind = []
    return [np.array(v, int).reshape(-1, 2).T for v in (ahead, behind)]


def solve_depth(front, back, side, first=None, rounds=ROUNDS):
    """Depth maps of the front and the back surface over the front picture; the side view must face right."""
    inside = front.inside
    index = -np.ones(inside.shape, int)
    count = int(inside.sum())
    index[inside] = np.arange(count)
    base = Rows(2 * count)
    surface_equations(base, front.n, inside, index, 0, 1.)
    surface_equations(base, back.n, inside, index, count, -1.)
    rim, high, _ = rim_height(front.n, front.cover, inside)
    _, low, _ = rim_height(back.n, front.cover, inside)
    base.add(index[rim], index[rim] + count, (high + low)[rim], np.ones(int(rim.sum())))
    x = np.zeros(2 * count) if first is None else np.concatenate([first[0][inside], first[1][inside]])
    any_, lo, hi = outline(side) if side is not None else (np.zeros(inside.shape[0], bool), None, None)
    usable = np.nonzero(any_ & inside.any(axis=1))[0]
    zf, zb = np.zeros(inside.shape), np.zeros(inside.shape)
    for turn in range(rounds if side is not None else 1):
        rows = Rows(2 * count)
        rows.parts = list(base.parts)
        if side is not None:
            if turn == 0 and first is None:      # nothing is known yet: the middle of each row lies between the outlines
                weight = np.full(len(usable), .02)
                columns = [np.nonzero(inside[y])[0] for y in usable]
                columns = np.array([c[np.abs(c - inside.shape[1] / 2.).argmin()] for c in columns])
                rows.add(index[usable, columns], None, hi[usable], weight)
                rows.add(index[usable, columns] + count, None, lo[usable], weight)
            else:
                for values, offset, target, top in ((zf, 0, hi, True), (zb, count, lo, False)):
                    column = row_extreme(values, inside, top)[usable]
                    rows.add(index[usable, column] + offset, None, target[usable], np.full(len(usable), PROFILE))
                front_pair, back_pair = partners(zf, zb, inside, np.where(any_, hi - lo, 0))
                for (ys, column), offset, target in ((front_pair, 0, hi), (back_pair, count, lo)):
                    rows.add(index[ys, column] + offset, None, target[ys], np.full(len(ys), PROFILE / 2))
        else:
            rows.add(np.arange(2 * count), None, np.zeros(2 * count), np.full(2 * count, 1e-6))
        x = rows.solve(x)
        zf[inside], zb[inside] = x[:count], x[count:]
    return zf, zb


def faces_right(front, back, side):
    """True when the body in the side picture looks to the right, judged from the depths of the other two views alone."""
    zf, zb = solve_depth(front, back, None)
    inside = front.inside
    any_, lo, hi = outline(side)
    ys = np.nonzero(any_ & inside.any(axis=1))[0]
    ahead = np.where(inside, zf, -np.inf).max(axis=1)[ys]
    behind = np.where(inside, zb, np.inf).min(axis=1)[ys]

    def miss(front_line, back_line):
        a, b = front_line - ahead, back_line - behind
        both = np.concatenate([a, b])
        return float(np.abs(both - np.median(both)).mean())
    right, left = miss(hi[ys], lo[ys]), miss(-lo[ys], -hi[ys])
    return right <= left, abs(right - left) / max(right, left, 1e-9)


# ---- field --------------------------------------------------------------------------------------------------------

def sheets(front, zf, zb, reach=4):
    """Middle depth and squared half thickness, run on beyond the silhouette, where the square turns negative."""
    inside = front.inside
    half = np.where(inside, np.maximum(zf - zb, 0) / 2., 0)
    middle, square = np.where(inside, (zf + zb) / 2., 0), half * half
    rim, _, distance = rim_height(front.n, front.cover, inside)
    square = np.where(rim, np.maximum(square, .25), square)
    drop = np.where(rim, square / distance, 0)       # change of the square per pixel, about twice the radius
    known = inside.copy()
    for ring in range(reach):
        source = rim if ring == 0 else known
        new = grow(known) & ~known
        total, m, s, d = [np.zeros(inside.shape) for _ in range(4)]
        for axis, step in ((0, 1), (0, -1), (1, 1), (1, -1)):
            there = np.roll(source, step, axis) & new
            total += there
            m += np.where(there, np.roll(middle, step, axis), 0)
            s += np.where(there, np.roll(square, step, axis), 0)
            d += np.where(there, np.roll(drop, step, axis), 0)
        ok = total > 0
        new &= ok
        middle[new], drop[new] = (m / np.maximum(total, 1))[new], (d / np.maximum(total, 1))[new]
        square[new] = np.minimum((s / np.maximum(total, 1) - d / np.maximum(total, 1))[new], -.25 * (ring + 1))
        known |= new
    square[~known] = -100.
    return middle, square, known


def blurred(a, times):
    for _ in range(times):
        for axis in (0, 1):
            a = (np.roll(a, 1, axis) + 2 * a + np.roll(a, -1, axis)) / 4.
    return a


def field_of(middle, square, known, cell):
    """Grid (x, y up, z) of about signed distances in cells, and the pixel position of its corner."""
    height, width = square.shape
    solid = square > 0
    low = (middle - np.sqrt(np.maximum(square, 0)))[solid].min() - 3 * cell
    high = (middle + np.sqrt(np.maximum(square, 0)))[solid].max() + 3 * cell
    xs = np.arange(0, width - 1.001, cell)
    ys = np.arange(height - 1.001, 0, -cell)
    zs = np.arange(low, high, cell)
    x0, y0 = xs.astype(int), ys.astype(int)
    fx, fy = (xs - x0)[None], (ys - y0)[:, None]

    def pick(a):
        return ((a[y0][:, x0] * (1 - fx) + a[y0][:, x0 + 1] * fx) * (1 - fy) + (a[y0 + 1][:, x0] * (1 - fx) + a[y0 + 1][:, x0 + 1] * fx) * fy).T
    if cell > 1:
        times = int(round(cell))
        weight = np.maximum(blurred(known.astype(float), times), 1e-6)
        middle = np.where(known, blurred(np.where(known, middle, 0), times) / weight, 0)
        square = np.where(known, blurred(np.where(known, square, 0), times) / weight, square)
    m, s = pick(middle)[:, :, None], pick(square)[:, :, None]
    far = np.abs(zs[None, None] - m)
    f = (s - far ** 2) / (np.sqrt(np.abs(s)) + far + .5)
    return np.clip(f, -4 * cell, 4 * cell) / cell, np.array([0., height - 1.001, low])
