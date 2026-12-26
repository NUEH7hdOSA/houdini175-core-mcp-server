"""A head drawn alone: front and back surface from the outlines of the front and the side view, with the drawn normals for detail.

The normals of a head that an image AI paints are too tilted and too full of lines (lashes, brows) to be added up over the whole
face, while its outlines are clean.  So the outlines give the form: every row is a rounded cross section as wide as the front view and
as deep as the side view.  Nose, lips and chin come from the profile of the side view, and the normals only add what is smaller
than an eye.  Python 2.7 and 3 with numpy (worker).
"""
import copy

import numpy as np

from turnaround_solve import Rows, blurred, fill_from_inside, grow, largest, outline, shrink

FACE, SKULL = 2.4, 2.       # how square the cross section is in front and behind (2: an ellipse)
NOSE = .04                 # half width of what stands out of the profile, as a share of the width of the head
DETAIL = .9                 # how much of the drawn detail is kept
EAR = .16                   # an ear is this thick for its height
JAW = .6                    # how much of the wider forms of the side view (cheek, jaw, neck) is kept
TURN = .45                  # radians from the side: here the side view hands over to the front view
RELIEF = .9                 # how much of the folds drawn inside the ear is kept
NAPE = .62                  # below the row where the head is this share of its largest width, the back runs in to the chin


def smooth(line, width):
    """A 1D line blurred over about width samples, its ends held."""
    reach = int(3 * width) + 1
    kernel = np.exp(-.5 * (np.arange(-reach, reach + 1) / float(width)) ** 2)
    held = np.concatenate([np.full(reach, line[0]), line, np.full(reach, line[-1])])
    return np.convolve(held, kernel / kernel.sum(), 'valid')


def without_bumps(line, width):
    """What is left of a line when bumps narrower than width are taken off."""
    half = max(1, int(width / 2))
    held = np.concatenate([np.full(half, line[0]), line, np.full(half, line[-1])])
    low = np.min([held[k:k + len(line)] for k in range(2 * half + 1)], axis=0)
    held = np.concatenate([np.full(half, low[0]), low, np.full(half, low[-1])])
    return np.max([held[k:k + len(line)] for k in range(2 * half + 1)], axis=0)


def skull_columns(inside):
    """First and last column of each row without the ears: the widest run, narrowed where the outline steps out."""
    ys = np.nonzero(inside.any(axis=1))[0]
    first = np.array([np.nonzero(inside[y])[0][0] for y in ys], float)
    last = np.array([np.nonzero(inside[y])[0][-1] + 1 for y in ys], float)
    tall, rows, out = len(ys), np.arange(len(ys)), []
    for whole in (-first, last):
        bare = without_bumps(whole, .36 * tall)                              # an ear is about a quarter of the head high
        off = (whole - bare > .02 * tall) & (rows > .3 * tall) & (rows < .88 * tall)     # the dome and the chin are no bumps
        for _ in range(int(.05 * tall)):
            off[1:-1] = off[1:-1] | off[2:] | off[:-2]
        line = np.interp(rows, rows[~off], whole[~off])
        near = off.astype(float)
        near = np.clip(3 * smooth(near, .04 * tall), 0, 1)
        out.append(line * (1 - near) + smooth(line, .05 * tall) * near)
    calm = np.interp(rows / float(tall), (.12, .3, .85, .95), (0, 1, 1, 0))          # the blends leave no creases between dome and chin
    out = [smooth(line, .008 * tall) * (1 - calm) + smooth(line, .03 * tall) * calm for line in out]
    return ys, -out[0], out[1]


def drawn_ear(side, top, bottom):
    """Mask of the ear in the side view, which faces right: the largest place full of drawn edges at the height of the ears in the front
    view (top, bottom), behind the eyes; None when there is none."""
    height = bottom - top
    cover = np.maximum(blurred(side.inside.astype(float), 10), 1e-6)
    calm = np.stack([blurred(side.n[:, :, k], 10) / cover for k in range(3)], 2)
    calm /= np.maximum(np.sqrt((calm ** 2).sum(axis=2)), 1e-9)[:, :, None]
    edges = (np.sqrt(((side.n - calm) ** 2).sum(axis=2)) > .15) & shrink(side.inside, 4)
    columns = np.nonzero(side.inside.any(axis=0))[0]
    back, nose = columns[0], columns[-1]
    edges[:max(0, int(top - .15 * height))] = False
    edges[int(bottom + .15 * height):] = False
    edges[:, :int(back + .15 * (nose - back))] = False
    edges[:, int(back + .65 * (nose - back)):] = False
    if not edges.any():
        return None
    ear = largest(grow(edges, 2)) & edges
    rows, columns = np.nonzero(ear.any(axis=1))[0], np.nonzero(ear.any(axis=0))[0]
    if not .6 * height < len(rows) < 1.4 * height or not .3 * len(rows) < len(columns) < 1.3 * len(rows):
        return None
    return hull(shrink(grow(ear, 2), 2)) & side.inside


def hull(mask):
    """The convex outline of a mask, filled."""
    ys, xs = np.nonzero(mask)
    spots = sorted(set(zip(xs.tolist(), ys.tolist())))
    ring = []
    for line in (spots, spots[::-1]):
        half = []
        for p in line:
            while len(half) > 1 and (half[-1][0] - half[-2][0]) * (p[1] - half[-2][1]) <= (half[-1][1] - half[-2][1]) * (p[0] - half[-2][0]):
                half.pop()
            half.append(p)
        ring += half[:-1]
    y, x = np.mgrid[:mask.shape[0], :mask.shape[1]]
    out = np.ones(mask.shape, bool)
    for (ax, ay), (bx, by) in zip(ring, ring[1:] + ring[:1]):
        out &= (bx - ax) * (y - ay) - (by - ay) * (x - ax) >= -1e-9
    return out


def inner_distance(mask):
    """About how far (pixels) every place lies inside the border of mask, negative outside."""
    out = np.where(mask, .5, -.5)
    inside, outside = mask, mask
    for _ in range(int(max(mask.shape) / 4)):
        inside, outside = shrink(inside), grow(outside)
        out += inside.astype(float) - (~outside).astype(float)
        if not inside.any() and outside.all():
            break
    return blurred(out, 2)


class Ears(object):
    """Both ears as bodies of their own: outline and folds from the side view, how far they stand off from the front view."""

    def __init__(self, side, mask, stand, first, last, ys, middle, deep, centre):
        tall = float(len(ys))
        rows = np.nonzero(mask.any(axis=1))[0]
        self.thick = EAR * len(rows)
        self.mask, self.off = mask, side.inside.shape[1] / 2.
        self.inner = inner_distance(mask)
        folds = small_forms(side, .3 * len(rows), mask, 1. / len(rows) ** 2)
        folds = blurred(folds, 3)                       # the quads cannot hold finer folds
        self.folds = np.where(mask, np.clip(RELIEF * folds, -.7 * self.thick, .7 * self.thick), 0)
        z = np.arange(mask.shape[1]) + .5 - self.off
        self.skins = []                        # per side: how far from the middle plane the middle of the ear lies
        for k, (edge, reach) in enumerate(((centre - first, stand[0]), (last - centre, stand[1]))):
            there = np.nonzero(reach > .01 * tall)[0]
            out = np.zeros(mask.shape)
            for y in range(rows[0], rows[-1] + 1):
                r = int(np.clip(y - ys[0], 0, len(ys) - 1))
                off = float(np.interp(r, there, reach[there]))
                off = max(off, .12 * len(rows))
                t = np.clip(np.abs(z - middle[r]) / max(deep[r], 1e-6), 0, 1)
                skull = edge[r] * (1 - t ** SKULL) ** (1 / SKULL)
                columns = np.nonzero(mask[y])[0]
                front, back = columns[-1] + 1, columns[0]
                far = max(front - back, .4 * mask.any(axis=0).sum())
                share = np.clip((front - np.arange(mask.shape[1]) - .5) / far, 0, 1.2)
                bend = np.interp(share, (0, .75, 1, 1.2), (0, .95, 1, 1))
                # the rim ends where the front view shows it; the skull runs away behind the ear
                start = skull[min(front, len(skull) - 1)] - .6 * self.thick
                out[y] = start * (1 - bend) + (edge[r] + off - self.thick / 2) * bend
            self.skins.append(blurred(np.where(mask, out, 0), 6) / np.maximum(blurred(mask.astype(float), 6), 1e-6))
        self.centre = float(np.median(centre))

    def join(self, field, corner, cell, shape):
        """The larger of the field and the ears; field and corner as field_of gives them."""
        height, width = shape
        xs = np.arange(field.shape[0]) * cell + .5 - self.centre
        rows = np.clip(corner[1] - np.arange(field.shape[1]) * cell, 0, height - 1.001)
        columns = corner[2] + np.arange(field.shape[2]) * cell + self.off - .5
        good = (columns >= 0) & (columns < self.mask.shape[1] - 1)
        columns = np.clip(columns, 0, self.mask.shape[1] - 1.001)
        inner, folds = np.where(good[None], between(self.inner, rows, columns), -99.), between(self.folds, rows, columns)
        half = self.thick / 2
        round_ = half * np.sqrt(np.clip(1 - (1 - np.clip(inner / half, 0, 1)) ** 2, 0, 1))
        for sign, skin in zip((-1, 1), self.skins):
            away = sign * xs[:, None, None] - between(skin, rows, columns)[None]
            above = round_ + folds * np.clip(inner / half, 0, 1) - away
            below = round_ + away
            ear = np.where(inner > 0, np.minimum(np.minimum(above, below), inner + .5), -np.sqrt(np.minimum(inner, 0) ** 2 + np.maximum(np.abs(away) - half, 0) ** 2))
            field = np.maximum(field, np.clip(ear, -4 * cell, 4 * cell) / cell)
        return field


def solve_head(front, side):
    """Depth maps (front, back) over the front picture, as solve_depth gives them, and what is still to be done to
    the field (field, corner, cell) made of them; the side view faces right.  Fills the notch between ear lobe and jaw in the front view, and takes the ears out of it when the side view shows them."""
    drawn = side
    height, width = front.inside.shape
    ys, first, last = skull_columns(front.inside)
    whole = [np.nonzero(front.inside[y])[0][[0, -1]] for y in ys]
    stand = np.maximum([first - [w[0] for w in whole], [w[1] + 1 for w in whole] - last], 0)
    rows = np.nonzero(stand.max(axis=0) > .02 * len(ys))[0]
    ear_mask = drawn_ear(side, ys[rows[0]], ys[rows[-1]] + 1) if len(rows) > .05 * len(ys) else None
    columns = np.arange(width) + .5
    share = np.zeros(front.cover.shape)
    share[ys] = np.clip(np.minimum(columns[None] - first[:, None], last[:, None] - columns[None]) + .5, 0, 1)
    front.cover = np.maximum(front.cover, share)
    if ear_mask is not None:
        front.cover = share
    inside = front.inside = share >= .5 if ear_mask is not None else front.inside | (share >= .5)
    front.n = np.where(((np.abs(front.n).sum(axis=2) > 0) | ~inside)[:, :, None], front.n, np.array([0., 0., 1.]))
    tall, wide = len(ys), float((last - first).max())
    any_, lo, hi = outline(side)
    there = np.nonzero(any_[ys])[0]
    hi, lo = np.interp(np.arange(tall), there, hi[ys][there]), np.interp(np.arange(tall), there, lo[ys][there])
    hi, lo = smooth(hi, .004 * tall), smooth(lo, .02 * tall)
    # below the nape the side view shows the neck: run in to the chin instead
    broad = np.nonzero(last - first >= NAPE * wide)[0]
    nape = min(broad[-1], tall - 3)
    t = np.clip((np.arange(tall) - nape) / float(tall - 1 - nape), 0, 1)
    end = hi[-1] - .25 * wide
    lo = np.where(np.arange(tall) > nape, lo[nape] + (end - lo[nape]) * t ** 1.3, lo)
    lo = smooth(lo, .04 * tall)
    calm = without_bumps(np.concatenate([np.full(tall, hi.max()), hi]), .3 * tall)[tall:]     # and the forehead is no bump
    calm = np.where(np.arange(tall) > .9 * tall, hi, np.minimum(calm, hi))
    calm = np.minimum(smooth(calm, .04 * tall), hi + .01 * wide)
    dip = int(.25 * tall) + int(np.argmin(hi[int(.25 * tall):int(.65 * tall)]))       # between the brow and the nose
    fade = np.clip((np.arange(tall) - dip) / (.03 * tall), 0, 1)
    calm = calm * fade + hi * (1 - fade)
    middle = (lo + calm) / 2
    tip = dip + int(np.argmax((hi - calm)[dip:]))
    centre = (first + last) / 2
    zf, zb = np.zeros((height, width)), np.zeros((height, width))
    for k, y in enumerate(ys):
        s = np.clip(np.abs(columns - centre[k]) / max((last[k] - first[k]) / 2, 1e-6), 0, 1)
        half = max((calm[k] - lo[k]) / 2, 1.)
        zf[y] = middle[k] + half * (1 - s ** FACE) ** (1 / FACE)
        zb[y] = middle[k] - half * (1 - s ** SKULL) ** (1 / SKULL)
        flank = NOSE * wide * (1 if k < tip + .06 * tall else 1.6)            # the lips are wider than the nose
        zf[y] += (hi[k] - calm[k]) * np.exp(-.5 * ((columns - centre[k]) / flank) ** 2)
        outside = (columns < first[k]) | (columns > last[k])                # ears
        ear = inside[y] & outside
        zf[y, ear], zb[y, ear] = middle[k] + EAR * .12 * tall, middle[k] - EAR * .12 * tall
    ahead = np.clip(DETAIL * small_forms(front, .05 * tall, inside), -.03 * wide, .03 * wide)
    if ear_mask is not None:                         # under the ear the cheek runs on
        side = copy.copy(side)
        side.n = fill_from_inside(side.n, side.inside & ~grow(ear_mask, 3), side.inside)
    flank = DETAIL * small_forms(side, .05 * tall, side.inside) + JAW * small_forms(side, .16 * tall, side.inside, 1e-3)
    flank = .05 * wide * np.tanh(flank / (.05 * wide)) * fading(side.inside, .06 * tall)
    z = np.arange(side.inside.shape[1]) + .5 - side.inside.shape[1] / 2.
    over = np.zeros(tall)                           # the front view says how wide every row is: the side view must not change that
    for k, y in enumerate(ys):
        t = np.clip(np.abs(z - middle[k]) / max((calm[k] - lo[k]) / 2, 1.), 0, 1)
        over[k] = ((last[k] - first[k]) / 2 * ((1 - t ** SKULL) ** (1 / SKULL) - 1) + flank[y]).max()
    flank[ys] -= smooth(over, .01 * tall)[:, None]
    y, x = np.mgrid[:height, :width]                 # the nose already stands out as the profile shows it
    nose = np.exp(-.5 * ((x + .5 - np.interp(y, ys, centre)) / (1.5 * NOSE * wide)) ** 2 - .5 * ((y - ys[tip]) / (.05 * tall)) ** 2)
    ahead = ahead * fading(inside, .06 * tall) * (1 - nose)
    ears = ear_mask is not None and Ears(drawn, ear_mask, stand, first, last, ys, middle, (calm - lo) / 2, centre) or None

    def finish(field, corner, cell):
        field = calm_flanks(field, corner, cell, ys, centre, (last - first) / 2)
        field = add_forms(field, corner, cell, ahead, flank, ys, centre, (last - first) / 2, middle, (calm - lo) / 2)
        return without_threads(ears.join(field, corner, cell, (height, width))) if ears else field
    return np.where(inside, zf, 0), np.where(inside, zb, 0), finish


def without_threads(field, rounds=5):
    """Takes off what is only one grid cell thick, solid or hollow: such threads where an ear meets the skull end as loose parts."""
    for solid in (True, False):
        for _ in range(rounds):
            full = (field > 0) == solid
            beside = sum(np.roll(full, step, axis).astype(int) for axis in range(3) for step in (-1, 1))
            field = np.where(full & (beside < 3), -.05 if solid else .05, field)
    return field


def add_forms(field, corner, cell, ahead, flank, ys, centre, half, middle, deep):
    """The field with its surface moved by the forms drawn in the two views (pixels, towards the viewer): the front of the face takes
    them from the front view, everything that turns to the side from the side view."""
    from quad_mesh import sample
    rows = corner[1] - np.arange(field.shape[1]) * cell
    off, wide, z0, thick = [np.interp(rows, ys, line)[None] for line in (centre, half, middle, deep)]
    xs = np.arange(field.shape[0]) * cell
    zs = corner[2] + np.arange(field.shape[2]) * cell
    across = (xs[:, None] + .5 - off) / wide                                   # -1 to 1 from ear to ear
    along = (zs[None, None] - z0[:, :, None]) / thick[:, :, None]                # -1 at the back, 1 at the forehead
    turned = np.arctan2(np.maximum(along, 0), np.abs(across)[:, :, None])        # 0 at the side, pi / 2 in front
    share = np.clip((TURN + .2 - turned) / .4, 0, 1)
    share = share * share * (3 - 2 * share)
    behind = np.clip(1 + 2 * along, 0, 1)                                       # the back of the head stays plain
    aside = share * behind * between(flank, rows, zs + flank.shape[1] / 2. - .5)[None] * np.clip(across / .3, -1, 1)[:, :, None]
    ahead = (1 - share) * between(ahead, rows, xs).T[:, :, None]
    index = np.mgrid[:field.shape[0], :field.shape[1], :field.shape[2]].astype(float)
    at = np.stack([index[0] - aside / cell, index[1], index[2] - ahead / cell], 3).reshape(-1, 3)
    return sample(field, at).reshape(field.shape)


def fading(mask, width):
    """1 inside a mask, falling to 0 over width towards its border, where a picture says little about the depth."""
    share = np.clip(inner_distance(mask) / width, 0, 1)
    return share * share * (3 - 2 * share)


def between(picture, rows, columns):
    """The values of a picture at rows x columns, linear between its pixels."""
    rows, columns = np.clip(rows, 0, picture.shape[0] - 1.001), np.clip(columns, 0, picture.shape[1] - 1.001)
    r, c = rows.astype(int), columns.astype(int)
    down, right = (rows - r)[:, None], (columns - c)[None]
    return (picture[np.ix_(r, c)] * (1 - right) + picture[np.ix_(r, c + 1)] * right) * (1 - down) + (
        picture[np.ix_(r + 1, c)] * (1 - right) + picture[np.ix_(r + 1, c + 1)] * right) * down


def calm_flanks(field, corner, cell, ys, centre, half):
    """Takes the steps out that the rows and columns of the picture leave where the surface turns away from the front view."""
    rows = corner[1] - np.arange(field.shape[1]) * cell
    away = np.abs(np.arange(field.shape[0])[:, None] * cell + .5 - np.interp(rows, ys, centre)[None]) / np.interp(rows, ys, half)[None]
    share = np.clip((away - .82) / .12, 0, 1)[:, :, None]
    calm = field
    for _ in range(int(round(18 / cell ** 2))):
        for axis in range(3):
            calm = (np.roll(calm, 1, axis) + 2 * calm + np.roll(calm, -1, axis)) / 4.
    return field * (1 - share) + calm * share


def small_forms(view, size, inside, hold=1.):
    """Heights of what is smaller than size in the drawn normals; hold draws them to zero towards the outline."""
    n = view.n
    slope = [np.where(inside, -np.clip(n[:, :, k] / np.maximum(n[:, :, 2], .25), -2, 2), 0) for k in (0, 1)]
    times = max(1, int(round(size * size / 1.0)))
    cover = np.maximum(blurred(inside.astype(float), times), 1e-6)
    slope = [np.where(inside, s - blurred(s, times) / cover, 0) for s in slope]
    index = -np.ones(inside.shape, int)
    count = int(inside.sum())
    index[inside] = np.arange(count)
    rows = Rows(count)
    for axis, s, step in ((1, slope[0], 1.), (0, slope[1], -1.)):
        one = (slice(None), slice(None, -1)) if axis else (slice(None, -1), slice(None))
        two = (slice(None), slice(1, None)) if axis else (slice(1, None), slice(None))
        both = inside[one] & inside[two]
        rows.add(index[two][both], index[one][both], step * (s[one][both] + s[two][both]) / 2, np.ones(int(both.sum())))
    calm = np.where(shrink(inside, max(3, int(size))), 1. / (size * size), hold)
    rows.add(np.arange(count), None, np.zeros(count), calm[inside])
    out = np.zeros(inside.shape)
    out[inside] = rows.solve(np.zeros(count))
    return out
