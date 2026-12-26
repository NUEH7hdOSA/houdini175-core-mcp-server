"""Skin weights of a body from its joints (body_joints.py), and of clothes from the body under them.  No Houdini, no numpy.

A limb is told from the trunk by the distance along the surface, so an arm near the waist or one thigh next to the other
never pulls the wrong side.  Inside a limb or the trunk the bones follow each other, with a soft change at every joint;
where a limb leaves the trunk the weights are evened out over the surface.  Python 3 (parent).
"""
import math

from body_joints import SIDES, bones

TRUNK = ('hips', 'spine', 'chest', 'neck', 'head')
KEPT = 4          # influences of a vertex
LEAST = .01       # smaller shares are dropped


def _unit(v):
    size = math.sqrt(sum(c * c for c in v)) or 1.
    return tuple(c / size for c in v)


def _soft(value, width):
    """0 to 1 while value goes from -width to width."""
    t = min(1., max(0., .5 + .5 * value / max(width, 1e-9)))
    return t * t * (3 - 2 * t)


def _chain(p, names, heads, ends, widths):
    """Weights of a row of bones: each joint is a soft border across the bend."""
    out, left = {}, 1.
    for k in range(len(names) - 1, 0, -1):
        before = _unit([b - a for a, b in zip(heads[names[k - 1]], heads[names[k]])])
        after = _unit([b - a for a, b in zip(heads[names[k]], ends[names[k]])])
        across = _unit([a + b for a, b in zip(before, after)])
        t = _soft(sum((a - b) * c for a, b, c in zip(p, heads[names[k]], across)), widths[k])
        out[names[k]] = left * t
        left *= 1. - t
    out[names[0]] = left
    return out


def body_weights(body, places):
    """[{joint: share}] for each point of the body."""
    rows = bones(places)
    heads, ends = dict((r[0], r[2]) for r in rows), dict((r[0], r[3]) for r in rows)
    H, P, middle = body.height, body.points, places['middle']
    crotch, hip = places['crotch'][1], (places['thigh_l'][1] + places['thigh_r'][1]) / 2.
    limb = {}
    for side, sign in SIDES:
        reach, far = places['reach_' + side], places['from_hand'][side]
        leg, other = places['from_foot'][side], places['from_foot']['r' if side == 'l' else 'l']
        wide = max(abs(places['thigh_' + side][0] - middle), .02 * H)
        for v in body.used:
            aside = (P[v][0] - middle) * sign
            if far[v] < reach:
                limb[v] = 'arm', side
            elif v not in limb and aside > 0 and leg[v] <= other[v] and P[v][1] < crotch + 1.1 * (hip - crotch) * min(1.6, aside / wide):
                limb[v] = 'leg', side
    bone = lambda name: math.dist(heads[name], ends[name])
    out = [None] * len(P)
    for v in body.used:
        kind, side = limb.get(v, ('trunk', None))
        p = P[v]
        if kind == 'arm':
            names = ['upper_arm_' + side, 'forearm_' + side, 'hand_' + side]
            out[v] = _chain(p, names, heads, ends, [0, .2 * bone(names[0]), .16 * bone(names[1])])
        elif kind == 'leg':
            names = ['thigh_' + side, 'shin_' + side, 'foot_' + side, 'toe_' + side]
            row = _chain(p, names[:2], heads, ends, [0, .16 * bone(names[0])])
            # ankle: by height and forward, since the foot turns away from the leg
            t = _soft(heads[names[2]][1] - p[1], .025 * H)
            foot = row.pop(names[1]) * t
            row[names[1]] = 1. - row[names[0]] - foot
            u = _soft(p[2] - heads[names[3]][2], .015 * H)
            row[names[2]], row[names[3]] = foot * (1. - u), foot * u
            out[v] = row
        else:
            row = _chain(p, list(TRUNK), heads, ends, [0, .5 * bone('hips'), .4 * bone('spine'), .3 * bone('chest'), .35 * bone('neck')])
            for s, sign in SIDES:              # the collar bone takes part of the chest towards the arm
                if (p[0] - middle) * sign > 0:
                    start, stop = heads['shoulder_' + s], ends['shoulder_' + s]
                    t = _soft(((p[0] - start[0]) * sign) / max(abs(stop[0] - start[0]), 1e-9) * 2. - 1., 1.) * _soft(p[1] - stop[1] + .05 * H, .05 * H)
                    taken = row['chest'] * t * .85
                    row['chest'] -= taken
                    row['shoulder_' + s] = taken
            out[v] = row
    _even(body, out, limb)
    return [trimmed(row) if row else {} for row in out]


def _even(body, rows, limb):
    """Evens out the borders between limbs and trunk over about the thickness of the limb."""
    border = [v for v in body.used if any(limb.get(n) != limb.get(v) for n in body.around[v])]
    if not border:
        return
    width = .045 * body.height
    far = body.reach(border)
    # a round of averaging spreads by about one edge; n rounds by its square root
    rounds = min(60, max(4, int((width / max(body.edge, 1e-9)) ** 2)))
    near = [v for v in body.used if far[v] < 1.6 * width]
    share = dict((v, max(0., 1. - far[v] / (1.6 * width))) for v in near)
    for _ in range(rounds):
        new = {}
        for v in near:
            total, around = {}, body.around[v]
            for n in around:
                for joint, w in rows[n].items():
                    total[joint] = total.get(joint, 0.) + w
            part = .6 * share[v] / len(around)
            mixed = dict((joint, w * (1. - .6 * share[v])) for joint, w in rows[v].items())
            for joint, w in total.items():
                mixed[joint] = mixed.get(joint, 0.) + part * w
            new[v] = mixed
        for v, row in new.items():
            rows[v] = row


def trimmed(row):
    """The largest KEPT influences, adding up to 1."""
    best = sorted(((w, j) for j, w in row.items() if w > 0), key=lambda item: (-item[0], item[1]))[:KEPT]
    total = sum(w for w, _ in best)
    best = [(w, j) for w, j in best if w >= LEAST * total]
    total = sum(w for w, _ in best)
    return dict((j, w / total) for w, j in best)


class Cover(object):
    """Takes weights for places near a body from the nearest place on it."""

    def __init__(self, body, rows):
        from surface_query import Surface
        self.body, self.rows = body, rows
        self.surface = Surface(body.points, body.triangles)
        self.surface.place(body.points, max(1.5 * self.surface.edge, body.height / 60.))

    def at(self, place):
        """(weights, distance)"""
        far, face, shares, _ = self.surface.nearest(place, 10. * self.body.height)
        row = {}
        for v, w in zip(self.surface.triangles[face], shares):
            for joint, part in self.rows[v].items():
                row[joint] = row.get(joint, 0.) + w * part
        return row, far

    def garment(self, points, triangles):
        """([{joint: share}], [distance]): the weights fade more softly the farther the cloth hangs from the body."""
        from body_joints import Body
        cloth = Body(points, triangles, least=0) if len(points) >= 200 else None
        found = [self.at(p) for p in points]
        rows, far = [r for r, _ in found], [d for _, d in found]
        if cloth is None:
            return [trimmed(r) for r in rows], far
        welded, gap = [None] * len(cloth.points), [0.] * len(cloth.points)
        for v, own in enumerate(cloth.of):
            welded[own], gap[own] = rows[v], far[v]
        loose = .02 * self.body.height
        for _ in range(12):
            new = {}
            for v in cloth.used:
                part = .5 * min(1., gap[v] / loose)
                if part < .05:
                    continue
                mixed = dict((j, w * (1. - part)) for j, w in welded[v].items())
                for n in cloth.around[v]:
                    for j, w in welded[n].items():
                        mixed[j] = mixed.get(j, 0.) + part * w / len(cloth.around[v])
                new[v] = mixed
            for v, row in new.items():
                welded[v] = row
        done = [trimmed(r) for r in welded]
        return [done[own] for own in cloth.of], far
