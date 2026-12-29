"""What to look at after hair_locks: locks that sink into others or into the head, locks that pass through each other, and how much
of the eyes or brows the hair covers; and locks laid apart where they pass through each other.

A lock is taken as its rings (hair_locks.rings): a place, the directions across and outward, half its width and its thickness there.
No Houdini, no numpy.  Python 3 (parent).
"""
import math

import look_mesh as lm
import picture_marks as marks
import picture_views as pv
from compare_skinned import CompareRefused

LISTED = 8
SAMPLES = 14
FROM = .25               # nearer to the root locks may lie in each other
SUNK = .34               # share of a lock below others from which it is named
VIEWS = ('front', 'turn45', 'left', 'right', 'turn315')
ROUNDS = 6
NEAR = 4.                # thicknesses: locks farther apart have nothing to do with each other


def validate(value, headed):
    """The covers argument: [{'name', 'meshes', 'box', 'views'}]."""
    if not headed:
        raise CompareRefused('covers', 'needs head: the eyes and brows are places on it')
    if not isinstance(value, list) or not 1 <= len(value) <= marks.MAX_PARTS:
        raise CompareRefused('covers', 'needs 1 to %d places' % marks.MAX_PARTS)
    out = []
    for n, item in enumerate(value):
        views = item.get('views', list(VIEWS)) if isinstance(item, dict) else None
        if not isinstance(views, list) or not 1 <= len(views) <= pv.MAX_VIEWS or any(not isinstance(v, str) or v == 'side' or not pv.VIEWS.match(v) or '_' in v for v in views):
            raise CompareRefused('covers[%d]' % n, 'takes name, box or meshes of head, and views such as front, turn30, left')
        part = marks.parts_request([dict((k, v) for k, v in item.items() if k != 'views')], (), 'covers')[0]
        out.append(dict(part, views=views))
    return out


def schema():
    part = marks.schemas()['parts']['items']['properties']
    return {'type': 'array', 'minItems': 1, 'maxItems': marks.MAX_PARTS, 'description': 'places of head that must stay free, such as eyes and brows: the reply says which share of each the hair covers in each view',
            'items': {'type': 'object', 'required': ['name'], 'additionalProperties': False, 'properties': {
                'name': part['name'], 'box': dict(part['box'], description='the faces of head inside this box (metres); keep it thin, so that only the front of the face lies in it'), 'meshes': part['meshes'],
                'views': {'type': 'array', 'items': {'type': 'string', 'maxLength': 24}, 'maxItems': pv.MAX_VIEWS, 'description': 'default ' + ', '.join(VIEWS)}}}}


# ---- one lock against another ---------------------------------------------------------------------------------------

class Ringed(object):
    """A lock as rings, with a box around it."""

    def __init__(self, name, rings):
        self.name, self.rings, self.thick = name, rings, max(max(r[4] for r in rings), 1e-6)
        most = max(max(r[3], r[4]) for r in rings)
        self.low = [min(r[0][k] for r in rings) - most for k in range(3)]
        self.high = [max(r[0][k] for r in rings) + most for k in range(3)]

    def holds(self, p):
        return all(a <= v <= b for a, v, b in zip(self.low, p, self.high))

    def local(self, p):
        """(across, outward) of a place as shares of the half width and of the thickness there, the outward room left in metres, and how far
        outward it lies as a share of the largest thickness (ends run to nothing); None beyond the ends."""
        best = None
        for one, two in zip(self.rings, self.rings[1:]):
            a, b = one[0], two[0]
            way = [q - r for q, r in zip(b, a)]
            size = sum(v * v for v in way) or 1e-18
            t = sum((v - r) * w for v, r, w in zip(p, a, way)) / size
            if -.05 <= t <= 1.05:
                t = min(1., max(0., t))
                off = [v - r - t * w for v, r, w in zip(p, a, way)]
                far = sum(v * v for v in off)
                if best is None or far < best[0]:
                    best = far, t, off, one, two
        if best is None:
            return None
        _, t, off, one, two = best
        across, outward = ([(1 - t) * a + t * b for a, b in zip(one[k], two[k])] for k in (1, 2))
        half, thick = ((1 - t) * one[k] + t * two[k] for k in (3, 4))
        x = sum(a * b for a, b in zip(off, across)) / max(half, 1e-9)
        up = sum(a * b for a, b in zip(off, outward))
        y = up / max(thick if up > 0 else thick / 2, 1e-9)
        return x, y, thick * math.sqrt(max(0., 1 - x * x)) - up, up / self.thick


def _samples(lock):
    """[(share along the lock, place, outward, thickness)] of the part that should show."""
    count = len(lock.rings) - 1
    out = []
    for n in range(SAMPLES):
        t = FROM + (1 - FROM) * n / (SAMPLES - 1.) * .97
        k = min(int(t * count), count - 1)
        f, one, two = t * count - k, lock.rings[k], lock.rings[k + 1]
        out.append((t,) + tuple(tuple((1 - f) * a + f * b for a, b in zip(one[i], two[i])) for i in (0, 2)) + ((1 - f) * one[4] + f * two[4],))
    return out


def off_head(locks, head, reach):
    """How far the hair lies off the head (metres, 0 where it is inside): at the roots, and at its farthest in the upper half of a lock."""
    out = {}
    for key, shares in (('roots', (.03,)), ('upper_half', (.15, .25, .35, .5))):
        far = []
        for lock in locks:
            most, faces = 0., None
            for t in shares:
                ring = lock.rings[int(round(t * (len(lock.rings) - 1)))]
                inner = tuple(a - ring[4] / 2 * b for a, b in zip(ring[0], ring[2]))
                found = head.surface.nearest(inner, reach, faces)
                faces = found[1] if found else None
                most = max(most, reach if not found else found[0] if found[3] > 0 else 0.)
            far.append((round(most, 4), lock.name))
        far.sort()
        out[key] = {'middle': far[len(far) // 2][0], 'most': far[-1][0], 'lock': far[-1][1]}
    return out


def look(locks, head, reach):
    """{'sunk': [...], 'through': [...]} of [Ringed]."""
    sunk, through = [], []
    for i, lock in enumerate(locks):
        below, by, sides, faces = 0, {}, {}, None
        for t, p, outward, thick in _samples(lock):
            top = tuple(a + .9 * thick * b for a, b in zip(p, outward))
            inside = False
            for j, other in enumerate(locks):
                if j == i or not other.holds(p):
                    continue
                at = other.local(p)
                if at is None or abs(at[0]) >= 1:
                    sides.pop(j, None)
                    continue
                before = sides.get(j)
                # beside the edge or grazing it is no crossing: the middle of the lock must change sides clearly
                if before and (before[0] > 0) != (at[3] > 0) and .1 < min(abs(before[0]), abs(at[3])) and max(abs(before[0]), abs(at[3])) < NEAR:
                    through.append((min(1 - abs(at[0]), 1 - before[1]), lock.name, other.name, tuple((a + b) / 2 for a, b in zip(p, before[2]))))
                if abs(at[3]) > .1 or j not in sides:      # right on it says nothing yet
                    sides[j] = at[3], abs(at[0]), p
                over = other.local(top)
                if over and over[0] ** 2 + over[1] ** 2 < 1:
                    by[other.name], inside = by.get(other.name, 0) + 1, True
            if head and not inside:
                found = head.surface.nearest(top, reach, faces)
                if found:
                    faces = found[1]
                    if found[3] < 0:
                        by['head'], inside = by.get('head', 0) + 1, True
            below += inside
        if below >= SUNK * SAMPLES:
            sunk.append({'name': lock.name, 'share': round(below / float(SAMPLES), 2), 'in': sorted(by, key=lambda k: -by[k])[:3]})
    seen, listed = set(), []
    for deep, one, two, at in sorted(through, reverse=True):
        if (min(one, two), max(one, two)) not in seen:
            seen.add((min(one, two), max(one, two)))
            listed.append({'locks': [one, two], 'at': [round(v, 4) for v in at]})
    sunk.sort(key=lambda s: -s['share'])
    out = {'sunk': sunk[:LISTED], 'sunk_in_all': len(sunk), 'through': listed[:LISTED], 'through_in_all': len(listed)}
    if head and locks:
        out['off_head'] = off_head(locks, head, reach)
    return out


# ---- laid apart -----------------------------------------------------------------------------------------------------

def separated(locks, rings_of, keep, center):
    """Locks whose paths no longer pass through each other: of two, the one that lies farther out on the whole is lifted over the
    other.  rings_of(lock) -> rings along the path of the lock, one per place of it."""
    locks = [dict(lock) for lock in locks]
    for _ in range(ROUNDS):
        ringed = [Ringed(lock['name'], rings_of(lock)) for lock in locks]
        wanted, moved = [], False
        for i, lock in enumerate(ringed):
            wanted.append([0.] * len(lock.rings))
            if lock.name in keep:
                continue
            count = len(lock.rings) - 1
            meets = {}
            for k, (p, _, outward, _, thick) in enumerate(lock.rings):
                if k < FROM * count:
                    continue
                for j, other in enumerate(ringed):
                    if j == i or not other.holds(p):
                        continue
                    at = other.local(p)
                    if at and abs(at[0]) < 1 and abs(at[3]) < NEAR:
                        meets.setdefault(j, []).append((k, at[3], at[2] + .5 * thick))
            for j, places in meets.items():
                above = sum(1 if y > 0 else -1 for _, y, _ in places)
                if all((y > 0) == (above > 0) for _, y, _ in places):
                    continue                       # one lies over the other all along
                if above < 0 or above == 0 and i < j:
                    continue                       # the other one is lifted
                for k, _, lift in places:
                    wanted[i][k] = max(wanted[i][k], min(lift, .5 * (math.dist(lock.rings[k][0], center) or 1.)))
        for lock, ringed_, lifts in zip(locks, ringed, wanted):
            if max(lifts) < 1e-4:
                continue
            moved = True
            count = len(lifts) - 1
            calm = lifts
            for _ in range(3):                      # no steps along the lock; never less than what is needed there
                calm = [max(lifts[k], (calm[max(k - 1, 0)] + 2 * calm[k] + calm[min(k + 1, count)]) / 4) for k in range(count + 1)]
            lock['path'] = [tuple(a + min(1., k / (FROM * count)) * lift * b for a, b in zip(r[0], r[2])) for k, (r, lift) in enumerate(zip(ringed_.rings, calm))]
        if not moved:
            break
    return locks


# ---- what the hair covers -------------------------------------------------------------------------------------------

def covered(places, model, hair):
    """[{'name', 'covered': {view: share}}]; model: the head (look_mesh.Model), hair: {'points', 'triangles'} of the locks."""
    start = len(model.points)
    whole = lm.Model(model.points + hair['points'], list(model.triangles) + [tuple(start + v for v in t) for t in hair['triangles']],
                     mesh_of=list(model.mesh_of) + [len(model.names)] * len(hair['triangles']), names=model.names + ['hair of this call'])
    out, own = [], len(model.triangles)
    for n, place in enumerate(places):
        chosen = [t for t in marks.chosen(model, place, 'covers[%d]' % n) if t < own]
        shares = {}
        for name in place['views']:
            view = lm.View(*pv.direction(name))
            flat = view.flat_all(whole.points)
            spots = [flat[v] for t in chosen for v in whole.triangles[t]]
            left, right, bottom, top = min(p[0] for p in spots), max(p[0] for p in spots), min(p[1] for p in spots), max(p[1] for p in spots)
            step = max(right - left, top - bottom, 1e-9) / 120
            frame = left, top, step, int((right - left) / step) + 1, int((top - bottom) / step) + 1
            bare = lm.Drawing(whole, view, *frame, flat=flat, chosen=range(own))
            full, mine = lm.Drawing(whole, view, *frame, flat=flat), set(chosen)
            seen = [i for i, t in enumerate(bare.face) if t in mine]
            if len(seen) >= marks.SMALL:
                shares[name] = round(sum(full.face[i] >= own for i in seen) / float(len(seen)), 3)
        out.append({'name': place['name'], 'covered': shares})
    return out
