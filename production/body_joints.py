"""Where the joints of a standing two-legged body are, found from its shape alone.  No Houdini, no numpy.

The body stands on the ground (+y up), faces +z and holds its arms away from the trunk (A or T pose).  Distances along
the surface from a hand, a foot or the top of the head run through a limb like rings; the middle of each ring gives the
line inside the limb, and the place where the rings suddenly widen is where the limb joins the trunk.  Wrist, elbow, knee
and spine have no such sign on a smooth body: there a visible bend or waist decides, else usual proportions do, and
`sure` says which.  Python 3 (parent).
"""
import heapq
import math

WELD = 1e-5
SIDES = (('l', 1.), ('r', -1.))
# id: parent; every joint has a place, a bone runs from its joint to that of `ends` or to a tip
PARENTS = (('hips', None), ('spine', 'hips'), ('chest', 'spine'), ('neck', 'chest'), ('head', 'neck'),
           ('shoulder_l', 'chest'), ('upper_arm_l', 'shoulder_l'), ('forearm_l', 'upper_arm_l'), ('hand_l', 'forearm_l'),
           ('shoulder_r', 'chest'), ('upper_arm_r', 'shoulder_r'), ('forearm_r', 'upper_arm_r'), ('hand_r', 'forearm_r'),
           ('thigh_l', 'hips'), ('shin_l', 'thigh_l'), ('foot_l', 'shin_l'), ('toe_l', 'foot_l'),
           ('thigh_r', 'hips'), ('shin_r', 'thigh_r'), ('foot_r', 'shin_r'), ('toe_r', 'foot_r'))
JOINTS = tuple(name for name, _ in PARENTS)
TIPS = {'head': 'head_top', 'hand_l': 'hand_tip_l', 'hand_r': 'hand_tip_r', 'toe_l': 'toe_tip_l', 'toe_r': 'toe_tip_r'}
NEXT = {'hips': 'spine', 'spine': 'chest', 'chest': 'neck', 'neck': 'head', 'shoulder_l': 'upper_arm_l', 'upper_arm_l': 'forearm_l',
        'forearm_l': 'hand_l', 'shoulder_r': 'upper_arm_r', 'upper_arm_r': 'forearm_r', 'forearm_r': 'hand_r', 'thigh_l': 'shin_l',
        'shin_l': 'foot_l', 'foot_l': 'toe_l', 'thigh_r': 'shin_r', 'shin_r': 'foot_r', 'foot_r': 'toe_r'}


class BodyError(ValueError):
    pass


def mix(a, b, t):
    return tuple(p + t * (q - p) for p, q in zip(a, b))


class Body(object):
    """points, welded; around: for each point {neighbour: length}."""

    def __init__(self, points, triangles, least=200):
        ids, self.points, self.of = {}, [], []
        low = [min(p[k] for p in points) for k in range(3)]
        high = [max(p[k] for p in points) for k in range(3)]
        self.low, self.high, self.height = low, high, high[1] - low[1]
        if self.height <= 0:
            raise BodyError('the body has no height')
        grain = self.height * WELD
        for p in points:
            key = tuple(int(round(v / grain)) for v in p)
            if key not in ids:
                ids[key] = len(self.points)
                self.points.append(p)
            self.of.append(ids[key])
        self.triangles = [t for t in (tuple(self.of[v] for v in t) for t in triangles) if len(set(t)) == 3]
        self.around = [{} for _ in self.points]
        for a, b, c in self.triangles:
            for p, q in ((a, b), (b, c), (c, a)):
                self.around[p][q] = self.around[q][p] = math.dist(self.points[p], self.points[q])
        self.used = [v for v, near in enumerate(self.around) if near]
        if len(self.used) < least:
            raise BodyError('the body has only %d points; at least %d are needed' % (len(self.used), least))
        self.edge = sum(sum(n.values()) for n in self.around) / max(1, sum(len(n) for n in self.around))
        self.pieces = self._join()

    def _join(self):
        """Ties loose pieces (a head of its own, eyes) to the largest one where they come closest; the number of pieces."""
        seen, pieces = set(), []
        for start in self.used:
            if start in seen:
                continue
            piece, todo = [], [start]
            seen.add(start)
            while todo:
                v = todo.pop()
                piece.append(v)
                for n in self.around[v]:
                    if n not in seen:
                        seen.add(n)
                        todo.append(n)
            pieces.append(piece)
        pieces.sort(key=len, reverse=True)
        cell = max(3 * self.edge, self.height / 100.)
        key = lambda p: tuple(int(v // cell) for v in p)
        grid = {}
        for v in pieces[0]:
            grid.setdefault(key(self.points[v]), []).append(v)
        for piece in pieces[1:]:
            found = []
            for v in piece:
                x, y, z = key(self.points[v])
                near = [(math.dist(self.points[v], self.points[o]), v, o) for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)
                        for o in grid.get((x + i, y + j, z + k), ())]
                if near:
                    found.append(min(near))
            if not found:
                pick = piece[::max(1, len(piece) // 40)]
                found = [min((math.dist(self.points[v], self.points[o]), v, o) for v in pick for o in pieces[0][::max(1, len(pieces[0]) // 2000)])]
            found.sort()
            for far, v, o in found[:max(1, len(found) // 2)]:
                self.around[v][o] = self.around[o][v] = max(far, 1e-9)
        return len(pieces)

    def reach(self, starts):
        """Distance along the surface of every point from the nearest of some points."""
        far, queue = [math.inf] * len(self.points), [(0., v) for v in starts]
        for _, v in queue:
            far[v] = 0.
        heapq.heapify(queue)
        while queue:
            d, v = heapq.heappop(queue)
            if d > far[v]:
                continue
            for n, length in self.around[v].items():
                if d + length < far[n]:
                    far[n] = d + length
                    heapq.heappush(queue, (d + length, n))
        return far


def rings(body, far, limit, allowed=None):
    """[(distance, middle, radius)] of the bands of points at growing distance."""
    width = max(1.6 * body.edge, body.height / 150.)
    bands = {}
    for v in body.used:
        if far[v] <= limit and (allowed is None or allowed(v)):
            bands.setdefault(int(far[v] / width), []).append(body.points[v])
    out = []
    for k in sorted(bands):
        band = bands[k]
        middle = tuple((min(p[n] for p in band) + max(p[n] for p in band)) / 2. for n in range(3))   # even where points are uneven
        out.append(((k + .5) * width, middle, sum(math.dist(p, middle) for p in band) / len(band)))
    return out


def _median(values):
    values = sorted(values)
    return values[len(values) // 2]


def _along(line, share):
    """The place at a share of the length of a line of places."""
    lengths = [math.dist(a, b) for a, b in zip(line, line[1:])]
    goal = share * sum(lengths)
    for a, b, d in zip(line, line[1:], lengths):
        if goal <= d or b is line[-1]:
            return mix(a, b, goal / d if d else 0.)
        goal -= d
    return line[0]


def _bend(line, low, high, needed):
    """The place of a line farthest from its chord, between two shares of its length, when that is a clear bend."""
    a, b = line[0], line[-1]
    chord = math.dist(a, b)
    best = None
    for k in range(int(100 * low), int(100 * high) + 1):
        p = _along(line, k / 100.)
        t = sum((x - y) * (z - y) for x, y, z in zip(p, a, b)) / max(chord * chord, 1e-12)
        off = math.dist(p, mix(a, b, t))
        if best is None or off > best[0]:
            best = off, p, k
    return best[1] if best[0] > needed * chord and int(100 * low) < best[2] < int(100 * high) else None


def _narrow(found, low, high):
    """The ring with the smallest radius between two distances when it is a waist (wider on both sides), else None."""
    inside = [k for k, r in enumerate(found) if low <= r[0] <= high]
    if len(inside) < 3:
        return None
    k = min(inside, key=lambda n: found[n][2])
    return found[k] if k not in (inside[0], inside[-1]) else None


def find(body):
    """({joint or tip: (x, y, z)}, {joint: how it was found}, [warnings])"""
    places, sure, warnings = {}, {}, []
    P, H, floor = body.points, body.height, body.low[1]
    top = max(body.used, key=lambda v: P[v][1])
    middle = _middle(body)
    span = body.high[0] - body.low[0]
    if span < .3 * H:
        raise BodyError('the arms are not held away from the trunk (the body is only %.2f of its height wide): an A or T pose is needed, facing +z' % (span / H))

    # ---- legs
    soles = {}
    for side, sign in SIDES:
        soles[side] = [v for v in body.used if P[v][1] < floor + .02 * H and (P[v][0] - middle) * sign > 0]
        if not soles[side]:
            raise BodyError('no foot was found on the %s side: the body stands on both feet, upright along +y' % ('left' if side == 'l' else 'right'))
    from_foot = dict((side, body.reach(soles[side])) for side, _ in SIDES)
    level = [v for v in body.used if abs(from_foot['l'][v] - from_foot['r'][v]) < 1.5 * body.edge and P[v][1] > floor + .1 * H]
    if not level:
        raise BodyError('the legs are not joined to one trunk')
    crotch = P[min(level, key=lambda v: from_foot['l'][v] + from_foot['r'][v])]
    if not .15 * H < crotch[1] - floor < .65 * H:
        warnings.append('the legs part at %.2f of the height, which is unusual: check hips, thighs and knees' % ((crotch[1] - floor) / H))
    places['crotch'] = crotch
    # ---- arms
    tips, from_hand = {}, {}
    for side, sign in SIDES:
        tips[side] = max(body.used, key=lambda v: sign * P[v][0])
        if P[tips[side]][1] < crotch[1] - .25 * H:
            raise BodyError('the outermost point on one side is a foot, not a hand: an A or T pose is needed')
        from_hand[side] = body.reach([tips[side]])
    for side, sign in SIDES:
        found = rings(body, from_hand[side], .75 * H, lambda v: (P[v][0] - middle) * sign > 0)
        joined = _joins(found, H)
        end, radius = found[joined], _median([r[2] for r in found[joined // 3:joined + 1]])
        line = [r[1] for r in found[:joined + 1]]
        inward = tuple(a - b for a, b in zip(line[-1], line[max(0, len(line) - 4)]))
        size = math.sqrt(sum(v * v for v in inward)) or 1.
        shoulder = tuple(a + .5 * radius * v / size for a, v in zip(line[-1], inward))
        # a hanging arm meets the trunk lower inside (armpit) than outside, so its last ring lies below the joint
        shoulder = (shoulder[0], shoulder[1] + .025 * H * max(0., inward[1] / size), shoulder[2])
        places['hand_tip_' + side], places['upper_arm_' + side] = P[tips[side]], shoulder
        sure['upper_arm_' + side] = 'where the arm joins the trunk'
        waist = _narrow(found[:joined + 1], .14 * end[0], .36 * end[0])
        share = waist[0] / end[0] if waist else .235
        wrist = places['hand_' + side] = waist[1] if waist else _along(line, share)
        sure['hand_' + side] = 'narrowest place' if waist else 'usual proportions'
        rest = [wrist] + [r[1] for r in found[:joined + 1] if r[0] > share * end[0] + body.edge] + [shoulder]
        bent = _bend(rest, .3, .6, .035)
        places['forearm_' + side], sure['forearm_' + side] = (bent, 'bend') if bent else (_along(rest, .45), 'usual proportions')
        places['reach_' + side] = end[0]
    # ---- legs, once the hands are known not to be feet
    for side, sign in SIDES:
        ground = [v for v in soles[side]]
        toe = max(ground, key=lambda v: P[v][2])
        found = rings(body, from_foot[side], from_foot[side][min(level, key=lambda v: math.dist(P[v], crotch))], lambda v: (P[v][0] - middle) * sign > 0)
        if len(found) < 6:
            raise BodyError('a leg is too coarse to find its joints')
        leg = [r[1] for r in found]
        lower = _narrow([(r[1][1] - floor, r[1], r[2]) for r in found], .03 * H, .14 * H)
        ankle = lower[1] if lower else min(leg, key=lambda p: abs(p[1] - floor - .05 * H))
        sure['foot_' + side] = 'narrowest place' if lower else 'usual proportions'
        ankle = (ankle[0], min(ankle[1], floor + .06 * H), ankle[2])
        high = [p[0] for p in leg if .7 * (crotch[1] - floor) < p[1] - floor < .95 * (crotch[1] - floor)] or [p[0] for p in leg[-4:]]
        hip = (sum(high) / len(high), crotch[1] + .05 * H, _trunk(body, crotch[1] + .05 * H, middle)[2])
        line = [ankle] + [p for p in leg if p[1] > ankle[1] + .04 * H] + [hip]
        bent = _bend(line, .4, .6, .03)
        places['shin_' + side], sure['shin_' + side] = (bent, 'bend') if bent else (_along(line, .5), 'usual proportions')
        places['foot_' + side], places['thigh_' + side], sure['thigh_' + side] = ankle, hip, 'above the place where the legs part'
        ends = P[toe]
        places['toe_tip_' + side] = (ends[0], floor + .015 * H, ends[2])
        ball = mix(ankle, places['toe_tip_' + side], .68)
        places['toe_' + side], sure['toe_' + side] = (ball[0], floor + .02 * H, ball[2]), 'usual proportions'
    # ---- head and trunk
    from_top = body.reach([top])
    shoulders = (places['upper_arm_l'][1] + places['upper_arm_r'][1]) / 2.
    found = [r for r in rings(body, from_top, .6 * H) if r[1][1] > shoulders - .02 * H]
    widest = max(range(len(found)), key=lambda k: found[k][2] if found[k][1][1] > shoulders + .25 * (P[top][1] - shoulders) else -1)
    below = found[widest:]
    neck = min(range(len(below)), key=lambda k: below[k][2])
    if 0 < neck < len(below) - 1:
        base = next((r for r in below[neck:] if r[2] > 1.35 * below[neck][2]), below[-1])
        high, sure['head'], sure['neck'] = below[neck][1], 'narrowest place of the neck', 'where the neck widens'
        under = min(base[1][1], high[1] - .015 * H)
    else:
        high, under = mix((middle, shoulders, 0.), P[top], .25), shoulders + .01 * H
        sure['head'] = sure['neck'] = 'usual proportions'
        warnings.append('no neck was found below the head (long hair, a collar?): check head and neck')
    places['head_top'] = (middle, P[top][1], high[2])
    places['head'] = (middle, high[1] + .1 * (P[top][1] - high[1]), high[2])
    places['neck'] = (middle, under, _trunk(body, under, middle, .06 * H)[2])
    hips = (places['thigh_l'][1] + places['thigh_r'][1]) / 2. + .015 * H
    for name, share in (('hips', 0.), ('spine', .22), ('chest', .55)):
        y = hips + share * (places['neck'][1] - hips)
        x, _, z = _trunk(body, y, middle)
        places[name] = (middle, y, z - (.02 * H if name == 'chest' else 0.))
        sure[name] = 'usual proportions'
    for side, sign in SIDES:
        arm = places['upper_arm_' + side]
        places['shoulder_' + side] = (middle + sign * .2 * abs(arm[0] - middle), mix(arm, places['neck'], .5)[1], mix(arm, places['neck'], .5)[2])
        sure['shoulder_' + side] = 'usual proportions'
    for one in ('shoulder_l', 'upper_arm_l', 'forearm_l', 'hand_l', 'hand_tip_l', 'thigh_l', 'shin_l', 'foot_l', 'toe_l', 'toe_tip_l'):
        other = one[:-1] + 'r'
        a, b = places[one], places[other]
        flipped = (2 * middle - b[0], b[1], b[2])
        if math.dist(a, flipped) > .05 * H:
            warnings.append('%s and %s do not mirror each other: check both' % (one, other))
        else:                                   # small differences come from the mesh, not from the body
            a = places[one] = mix(a, flipped, .5)
            places[other] = (2 * middle - a[0], a[1], a[2])
    places['middle'], places['from_hand'], places['from_foot'] = middle, from_hand, from_foot
    return places, sure, warnings


def _joins(found, height):
    """The ring at which an arm joins the trunk: where the radius jumps past that of the rings before it."""
    for k in range(4, len(found)):
        if found[k][0] < .2 * height:
            continue
        usual = _median([r[2] for r in found[k // 3:k]])
        if found[k][2] > 1.45 * usual and (k + 1 == len(found) or found[k + 1][2] > 1.45 * usual):
            return max(1, k - 1)
    raise BodyError('an arm does not end at a trunk: it may touch the body along its length (raise the arms), or the mesh is open')


def _middle(body):
    """x of the plane between left and right."""
    high = [body.points[v][0] for v in body.used if body.points[v][1] > body.low[1] + .85 * body.height]
    return (min(high) + max(high)) / 2.


def _trunk(body, y, middle, reach=None):
    """The middle of the trunk at a height, from the points near the plane between left and right."""
    H = body.height
    for band in (.012, .03, .08):
        near = [body.points[v] for v in body.used if abs(body.points[v][1] - y) < band * H and abs(body.points[v][0] - middle) < (reach or .1 * H)]
        if len(near) >= 6:
            return middle, y, (min(p[2] for p in near) + max(p[2] for p in near)) / 2.
    raise BodyError('the trunk has a hole at height %.3f' % y)


def bones(places):
    """[(name, parent, head, tail)] in the order of PARENTS."""
    return [(name, parent, places[name], places[NEXT.get(name) or TIPS[name]]) for name, parent in PARENTS]
