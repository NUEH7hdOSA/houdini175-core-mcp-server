"""A head drawn alone: front and back surface from the outlines of the front and the side view, with the drawn normals for detail.

The normals of a head that an image AI paints are too tilted and too full of lines (lashes, brows) to be added up over the whole
face, while its outlines are clean.  So the outlines give the form: every row is a rounded cross section as wide as the front view and
as deep as the side view.  Nose, lips and chin come from the profile of the side view, and the normals only add what is smaller
than an eye.  Python 2.7 and 3 with numpy (worker).
"""
import copy

import numpy as np

from head_views import Lines, Slanted, at, drawn_edges, lay
from turnaround_solve import Rows, blurred, fill_from_inside, grow, largest, outline, shrink

FACE, SKULL = 2.4, 2.       # how square the cross section is in front and behind (2: an ellipse)
NOSE = .04                 # half width of what stands out of the profile, as a share of the width of the head
EAR = .16                   # an ear is this thick for its height
SIDE_TURN, FRONT_TURN = .4, 1.2   # the same where a slanted view lies between them
FRONT, SIDE, BETWEEN = 'front', 'side', 'between'
SIZES = (.16, .1, .05)      # the forms the views correct one after the other, as shares of the height of the head
TURN = .6                   # radians from the side: here the side view hands over to the front view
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


def solve_head(front, side, slanted=()):
    """Depth maps (front, back) over the front picture, as solve_depth gives them, what is still to be done to
    the field (field, corner, cell) made of them, and the turns found for the slanted views; the side view faces right.  Fills the notch between ear lobe and jaw in the front view, and takes the ears out of it when the side view shows them.
    slanted: views from half way to the left (called ..left) and right of the character; they show how round the cheeks are, how
    deep the eyes lie, and the corners of eyes and mouth from ahead."""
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
    half, deep = (last - first) / 2, np.maximum((calm - lo) / 2, 1.)
    face, dent, moved, laid = np.full(tall, FACE), None, np.zeros((2, tall)), []
    if slanted:
        laid, face_, dent, moved_ = lay_slanted(front, drawn, slanted, ys, centre, half, middle, deep)
        face, moved = (face_, moved_) if laid else (face, moved)
    zf, zb = np.zeros((height, width)), np.zeros((height, width))
    if dent is not None:
        aside = np.abs(columns[None] - np.interp(np.arange(height), ys, centre)[:, None]) / np.interp(np.arange(height), ys, half)[:, None]
        dents = dent(np.arange(height, dtype=float) - ys[0], aside)
    for k, y in enumerate(ys):
        s = np.abs(columns - centre[k]) / max(half[k], 1e-6)
        ridge = np.exp(-.5 * ((columns - centre[k]) / (NOSE * wide * (1 + .6 * np.clip((k - tip) / (.1 * tall), 0, 1)))) ** 2)      # the lips are wider than the nose
        zf[y] = middle[k] + deep[k] * (1 - np.clip(s, 0, 1) ** face[k]) ** (1 / face[k]) + (hi[k] - calm[k]) * ridge
        zb[y] = middle[k] - deep[k] * (1 - np.clip(s, 0, 1) ** SKULL) ** (1 / SKULL)
        if dent is not None:                     # the profile already says how deep the middle lies
            known = NOSE * wide * (1 + 4 * np.clip((dip - k) / (.12 * tall), 0, 1))                 # narrow at the nose, wide on the forehead
            known = 1 - np.exp(-.5 * ((columns - centre[k]) / known) ** 2)
            zf[y] = np.maximum(zf[y] + np.minimum(dents[y], .01 * tall) * known * np.clip((1 - s) / .1, 0, 1), zb[y])
        outside = (columns < first[k]) | (columns > last[k])                # ears
        ear = inside[y] & outside
        zf[y, ear], zb[y, ear] = middle[k] + EAR * .12 * tall, middle[k] - EAR * .12 * tall
    if ear_mask is not None:                         # under the ear the cheek runs on
        side = copy.copy(side)
        side.n = fill_from_inside(side.n, side.inside & ~grow(ear_mask, 3), side.inside)
    head = Form(ys, centre, half, middle, deep)
    aspects = [Aspect(slopes_of(front.n, inside), inside, 0., float(np.median(centre)) - .5, FRONT)]
    places = np.mgrid[:height, :side.inside.shape[1]].astype(float)
    flank = [at(a, places[0] + np.interp(places[0], ys, moved[1]), places[1] + np.interp(places[0], ys, moved[0])) for a in slopes_of(side.n, side.inside)]
    for turn in (-np.pi / 2, np.pi / 2):                 # the side view faces right: seen from the right of the character, and mirrored
        slopes, there = (flank, side.inside) if turn < 0 else ((-flank[0][:, ::-1], flank[1][:, ::-1]), side.inside[:, ::-1])
        aspects.append(Aspect(slopes, there, turn, side.inside.shape[1] / 2. - .5, SIDE))
    for view in laid:
        there = view.straight(view.view.inside.astype(float)) > .99
        aspects.append(Aspect([view.straight(a) for a in slopes_of(view.view.n, view.view.inside)], there, view.sign * np.radians(view.turn), view.view.inside.shape[1] / 2. - .5, BETWEEN))
    ears = ear_mask is not None and Ears(drawn, ear_mask, stand, first, last, ys, middle, deep, centre) or None

    def finish(field, corner, cell):
        field = calm_flanks(field, corner, cell, ys, centre, half)
        for size in SIZES:
            field = nearer(field, corner, cell, head, aspects, size * tall)
        return without_threads(ears.join(field, corner, cell, (height, width))) if ears else field
    return np.where(inside, zf, 0), np.where(inside, zb, 0), finish, dict((view.view.name, view.turn if view.sign > 0 else 360 - view.turn) for view in laid)


def without_threads(field, rounds=5):
    """Takes off what is only one grid cell thick, solid or hollow: such threads where an ear meets the skull end as loose parts."""
    for solid in (True, False):
        for _ in range(rounds):
            full = (field > 0) == solid
            beside = sum(np.roll(full, step, axis).astype(int) for axis in range(3) for step in (-1, 1))
            field = np.where(full & (beside < 3), -.05 if solid else .05, field)
    return field


class Form(object):
    """The plain form of the head, row by row: x of its middle, half width, z of its middle, half depth."""

    def __init__(self, ys, centre, half, middle, deep):
        self.ys, self.lines = ys, (centre, half, middle, deep)

    def at(self, rows):
        return [np.interp(rows, self.ys, line) for line in self.lines]


class Aspect(object):
    """What one view says about the surface: slopes (to the right, up) at picture places; column = x cos(turn) - z sin(turn) + middle."""

    def __init__(self, slopes, inside, turn, middle, kind):
        self.slopes, self.inside, self.turn, self.middle, self.kind = slopes, inside, turn, middle, kind

    def seen(self, field, corner, cell, centre):
        """Depth towards the viewer of the field at every place of the picture, and where there is any."""
        cos, sin = np.cos(self.turn), np.sin(self.turn)
        height, width = self.inside.shape
        across = np.arange(0, width, cell) - self.middle
        reach = np.arange(-1., 1., cell / float(max(self.inside.shape))) * max(self.inside.shape)       # from behind to the viewer
        x = across[:, None] * cos + reach[None] * sin + centre - .5
        z = -across[:, None] * sin + reach[None] * cos
        i, k = x / cell, (z - corner[2]) / cell
        good = (i >= 0) & (i < field.shape[0] - 1) & (k >= 0) & (k < field.shape[2] - 1)
        i, k = np.where(good, i, 0), np.where(good, k, 0)
        i0, k0 = i.astype(int), k.astype(int)
        depth = np.zeros((height, len(across)))
        there = np.zeros((height, len(across)))
        found = np.zeros((field.shape[1], len(across)))
        any_ = np.zeros((field.shape[1], len(across)), bool)
        flat = np.moveaxis(field, 1, 0).reshape(field.shape[1], -1)
        index, wide = i0 * field.shape[2] + k0, field.shape[2]
        fi, fk = i - i0, k - k0
        parts = ((index, (1 - fi) * (1 - fk)), (index + 1, (1 - fi) * fk), (index + wide, fi * (1 - fk)), (index + wide + 1, fi * fk))
        for row in range(field.shape[1]):
            line = flat[row]
            values = np.where(good, sum(line[at_] * share for at_, share in parts), -4.)
            solid = values > 0
            any_[row] = solid.any(axis=1)
            last = np.minimum(solid.shape[1] - 1 - solid[:, ::-1].argmax(axis=1), solid.shape[1] - 2)
            one, two = values[np.arange(len(last)), last], values[np.arange(len(last)), last + 1]
            found[row] = np.where(any_[row], reach[last] + (reach[1] - reach[0]) * np.clip(one / np.maximum(one - two, 1e-6), 0, 1), 0)
        rows = (corner[1] - np.arange(height)) / cell
        columns = np.arange(width) / cell
        there = between(any_.astype(float), rows, columns)
        depth = between(found, rows, columns) / np.maximum(there, 1e-6)
        return depth, (there > .999)


def nearer(field, corner, cell, head, aspects, size):
    """The field with its surface moved so that its slopes come nearer to those drawn in every view, for forms up to size pixels.
    The front of the face follows the front view, everything that turns to the side the side view, what lies between the slanted ones.
    How far every row reaches in front and at the sides stays: that is what the outlines say."""
    from quad_mesh import sample
    middle = float(np.median(head.lines[0]))
    rows = corner[1] - np.arange(field.shape[1]) * cell
    off, wide, z0, thick = [line[None] for line in head.at(rows)]
    xs, zs = np.arange(field.shape[0]) * cell, corner[2] + np.arange(field.shape[2]) * cell
    across = ((xs[:, None] + .5 - off) / wide)[:, :, None]                       # -1 to 1 from ear to ear
    along = (zs[None, None] - z0[:, :, None]) / thick[:, :, None]                 # -1 at the back, 1 at the forehead
    turned = np.arctan2(np.maximum(along, 0), np.abs(across))                     # 0 at the side, pi / 2 in front

    def before(turn, over):
        share = np.clip((turn + over - turned) / (2 * over), 0, 1)
        return share * share * (3 - 2 * share)
    halves = sum(aspect.kind == BETWEEN for aspect in aspects) == 2
    side, front = (before(SIDE_TURN, .3), 1 - before(FRONT_TURN, .15)) if halves else (before(TURN, .4), 1 - before(TURN, .4))
    share = {FRONT: front, SIDE: side, BETWEEN: 1 - side - front}
    dx, dz = np.zeros(field.shape), np.zeros(field.shape)
    plain = np.clip(1 + 2 * along, 0, 1)                                         # the back of the head stays plain
    for aspect in aspects:
        depth, there = aspect.seen(field, corner, cell, middle)
        there = shrink(there & aspect.inside, 2)
        up, right = np.gradient(depth)
        steep = np.maximum(np.abs(up), np.abs(right)) > 3
        good = there & ~grow(steep)
        wrong = [np.where(good, np.clip(drawn - np.clip(mine, -2, 2), -1.5, 1.5), 0) for drawn, mine in zip(aspect.slopes, (right, -up))]
        most = size if halves or aspect.kind != FRONT else min(size, SIZES[-1] * len(head.ys))       # alone, the front view says little about how the cheeks run
        more = heights(wrong, most, there, 1e-3) * fading(there, .04 * len(head.ys))
        if aspect.kind != BETWEEN:
            low = np.where(there, depth, -1e6)
            here = np.nonzero(there.any(axis=1))[0]
            over = (low + more)[here].max(axis=1) - low[here].max(axis=1)
            level = np.interp(np.arange(len(more)), here, smooth(over, .03 * len(head.ys)))[:, None]
            # only where the row reaches out furthest: the profile is the middle of the face, the widest place lies near the ears
            reach = .3 * head.lines[1].max() if aspect.kind == FRONT else .35 * head.lines[3].max()
            level = level * np.exp(-.5 * ((np.arange(more.shape[1]) - aspect.middle) / reach) ** 2)
            more -= level
        cos, sin = np.cos(aspect.turn), np.sin(aspect.turn)
        columns = (xs + .5 - middle)[:, None] * cos - zs[None] * sin + aspect.middle
        here = np.empty(field.shape)
        for k, row in enumerate(rows):
            here[:, k] = at(more, np.full(columns.shape, row), columns)
        if aspect.kind != FRONT:                      # each half of the head has its own side and slanted view
            here = here * np.clip(np.sign(sin) * across / .1 + .5, 0, 1)
        here = here * share[aspect.kind] * plain
        dx += sin * here
        dz += cos * here
    index = np.mgrid[:field.shape[0], :field.shape[1], :field.shape[2]].astype(float)
    places = np.stack([index[0] - dx / cell, index[1], index[2] - dz / cell], 3).reshape(-1, 3)
    return sample(field, places).reshape(field.shape)


def lay_slanted(front, side, slanted, ys, centre, half, middle, deep):
    """head_views.lay for a head whose front view has lost its ears."""
    edges, side_edges = drawn_edges(front, front.inside), drawn_edges(side, side.inside)
    rows, columns = np.mgrid[:front.inside.shape[0], :front.inside.shape[1]].astype(float)
    side_rows, side_columns = np.mgrid[:side.inside.shape[0], :side.inside.shape[1]].astype(float)
    z = side_columns + .5 - side.inside.shape[1] / 2.

    def of(line, places=rows):
        return np.interp(places[:, 0], ys, line)[:, None]
    x = columns + .5 - of(centre)
    aside = np.abs(x) / of(half)

    def front_lines(face, dent=None):
        ahead = of(middle) + of(deep) * (1 - np.clip(aside, 0, 1) ** of(face)) ** (1 / of(face))
        if dent:
            ahead = ahead + dent(rows[:, 0] - ys[0], aside)
        return Lines(edges, x, ahead, front.inside * (aside < .93) * 1.)

    def side_lines(face, sign, dent):
        lower, square = 0, of(face, side_rows)
        for _ in range(3):
            along = (z - lower - of(middle, side_rows)) / of(deep, side_rows)
            out = (1 - np.clip(np.abs(along), 0, 1) ** square) ** (1 / square)
            lower = dent(side_rows[:, 0] - ys[0], out)
        return Lines(side_edges, sign * out * of(half, side_rows), z, side.inside * (along > .4) * (along < .93) * 1.)
    views = [Slanted(view, 1 if view.name.endswith('left') else -1, ys) for view in slanted]
    return lay(front_lines, side_lines, views, half, middle, deep)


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


def slopes_of(n, inside):
    """How the surface rises to the right and upwards, from drawn normals."""
    return [np.where(inside, -np.clip(n[:, :, k] / np.maximum(n[:, :, 2], .25), -2, 2), 0) for k in (0, 1)]


def small_forms(view, size, inside, hold=1.):
    """Heights of what is smaller than size in the drawn normals; hold draws them to zero towards the outline."""
    return heights(slopes_of(view.n, inside), size, inside, hold)


def softened(picture, times):
    """What blurred gives after many times, at once."""
    for axis in (0, 1):
        steps = np.arange(picture.shape[axis])
        spread = np.exp(-(steps[:, None] - steps[None]) ** 2 / float(times))
        spread /= np.exp(-np.arange(-4 * int(times ** .5) - 4, 4 * int(times ** .5) + 5) ** 2 / float(times)).sum()
        picture = spread.dot(picture) if axis == 0 else picture.dot(spread)
    return picture


def heights(slope, size, inside, hold):
    """Heights of forms smaller than size from slopes to the right and upwards."""
    times = max(1, int(round(size * size / 1.0)))
    cover = np.maximum(softened(inside.astype(float), times), 1e-6)
    slope = [np.where(inside, s - softened(s, times) / cover, 0) for s in slope]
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
