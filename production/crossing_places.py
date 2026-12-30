"""Where one group of faces goes through another in one pose of a model, and what became of such places in another pose.  No Houdini.

  Region    some faces of a model with what does not change while its points move
  crossed   {(face of a, face of b): (place, how far they reach through each other at least)} of one pose, and the edges cut there
  places    these pairs gathered into connected places, with their depth
  changes   the places of two poses set against each other: new, continued, resolved

Two faces cross when an edge of one goes through the other and each reaches to both sides of the other by more than touch, so parts
that only touch, share a border or lie on each other do not count.  Both poses need the same points and faces.  Python 3 (parent).
"""
import math

from surface_query import Surface

NOISE = .05             # share of touch below which an end of an edge lies on a face
RINGS = 2               # rings of faces a line of crossings may wander and still be the same place
MAX_ASKED = 800         # points behind a surface whose depth is measured; from the deepest one the search goes on
MAX_CELLS = 64          # a box over more cells than this is divided first


def median_edge(points, triangles, faces):
    sample = faces[::max(1, len(faces) // 2000)]
    sizes = sorted(math.dist(points[triangles[t][0]], points[triangles[t][1]]) for t in sample)
    return sizes[len(sizes) // 2] if sizes else 0.


class Region(object):
    """faces: triangle numbers of the model; points: its places at rest."""

    def __init__(self, points, triangles, faces):
        self.faces, self.triangles = faces, triangles
        self.points = sorted(set(v for t in faces for v in triangles[t]))
        self.edges = {}
        for t in faces:
            a, b, c = triangles[t]
            for p, q in ((a, b), (b, c), (c, a)):
                self.edges.setdefault((p, q) if p < q else (q, p), []).append(t)
        self.edge = median_edge(points, triangles, faces)
        self._rest, self._surface, self._shells, self._members = points, None, None, None

    @property
    def surface(self):
        """Surface over the points of this region only; number: from a point of the model to its place there."""
        if self._surface is None:
            self.number = dict((v, k) for k, v in enumerate(self.points))
            self._surface = Surface([self._rest[v] for v in self.points], [tuple(self.number[v] for v in self.triangles[t]) for t in self.faces])
            self.near, self.members = {}, {}
            for p, q in self._surface.edges:
                self.near.setdefault(p, []).append(q)
                self.near.setdefault(q, []).append(p)
            for k, place in enumerate(self._surface.weld):
                self.members.setdefault(place, self.points[k])
            volume, o = 0., self._rest[self.points[0]]
            for t in self.faces:
                (ax, ay, az), (bx, by, bz), (cx, cy, cz) = ([p - q for p, q in zip(self._rest[v], o)] for v in self.triangles[t])
                volume += ax * (by * cz - bz * cy) + ay * (bz * cx - bx * cz) + az * (bx * cy - by * cx)
            self.inner = 1 if volume < 0. else -1       # a part whose faces look inwards has its inside in front of them
        return self._surface

    def shell(self, t):
        """The Region of the faces that hang together with a face."""
        if self._shells is None:
            joined, rows = _Joined(), {}
            for face in self.faces:
                a, b, c = (self.welded(v) for v in self.triangles[face])
                joined.join(a, b)
                joined.join(b, c)
            for face in self.faces:
                rows.setdefault(joined.top(self.welded(self.triangles[face][0])), []).append(face)
            self._shells = {}
            for faces in rows.values():
                box = [faces]                       # its Region is made when it is asked for
                for face in faces:
                    self._shells[face] = box
        box = self._shells[t]
        if type(box[0]) is list:
            box[0] = Region(self._rest, self.triangles, box[0])
        return box[0]

    def numbers(self):
        self.surface
        return self.number

    def face_set(self):
        if self._members is None:
            self._members = frozenset(self.faces)
        return self._members

    def welded(self, v):
        """The number of the place of a point: files store a point once per uv or normal."""
        surface = self.surface
        return surface.weld[self.number[v]]


# ---- the search -----------------------------------------------------------------------------------------------------

def _cells(corners, cell, out):
    """Adds the cells near a triangle or line; large ones are divided, so that a slanted one does not fill its whole box."""
    floor, spans, count = math.floor, [], 1
    for k in range(3):
        values = [p[k] for p in corners]
        spans.append((floor(min(values) / cell), floor(max(values) / cell)))
        count *= spans[-1][1] - spans[-1][0] + 1
    if count > MAX_CELLS:
        middle = lambda p, q: tuple((a + b) / 2. for a, b in zip(p, q))
        if len(corners) == 2:
            m = middle(*corners)
            parts = ((corners[0], m), (m, corners[1]))
        else:
            a, b, c = corners
            d, e, f = middle(a, b), middle(b, c), middle(c, a)
            parts = ((a, d, f), (d, b, e), (f, e, c), (d, e, f))
        for part in parts:
            _cells(part, cell, out)
        return
    for x in range(spans[0][0], spans[0][1] + 1):
        for y in range(spans[1][0], spans[1][1] + 1):
            for z in range(spans[2][0], spans[2][1] + 1):
                out.add((x, y, z))


def _box(P, points):
    axes = list(zip(*[P[v] for v in points]))
    return [min(a) for a in axes], [max(a) for a in axes]


def _across(P, one, two):
    """How far a triangle reaches to both sides of the plane of another: the smaller side."""
    a, b, c = (P[v] for v in two)
    ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    size = math.sqrt(nx * nx + ny * ny + nz * nz)
    if size < 1e-20:
        return 0.
    sides = [(nx * (p[0] - a[0]) + ny * (p[1] - a[1]) + nz * (p[2] - a[2])) / size for p in (P[v] for v in one)]
    return min(max(sides), -min(sides))


def _through(P, triangles, edges, faces, low, high, cell, touch, found, cuts, turned):
    """Edges {edge: faces} against faces, both only inside the box low..high."""
    grid = {}
    for t in faces:
        corners = [P[v] for v in triangles[t]]
        if any(max(p[k] for p in corners) < low[k] or min(p[k] for p in corners) > high[k] for k in range(3)):
            continue
        cells = set()
        _cells(corners, cell, cells)
        for key in cells:
            grid.setdefault(key, []).append(t)
    if not grid:
        return
    planes = {}
    for (a, b), owners in edges.items():
        p, q = P[a], P[b]
        if any((p[k] < low[k] and q[k] < low[k]) or (p[k] > high[k] and q[k] > high[k]) for k in range(3)):
            continue
        cells = set()
        _cells((p, q), cell, cells)
        tried = set()
        for key in cells:
            tried.update(grid.get(key, ()))
        for t in tried:
            i, j, k = triangles[t]
            if a == i or a == j or a == k or b == i or b == j or b == k:
                continue
            plane = planes.get(t)
            if plane is None:
                A, B, C = P[i], P[j], P[k]
                ux, uy, uz, vx, vy, vz = B[0] - A[0], B[1] - A[1], B[2] - A[2], C[0] - A[0], C[1] - A[1], C[2] - A[2]
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                size = math.sqrt(nx * nx + ny * ny + nz * nz)
                plane = planes[t] = (A, ux, uy, uz, vx, vy, vz, nx, ny, nz, size)
            A, ux, uy, uz, vx, vy, vz, nx, ny, nz, size = plane
            if size < 1e-20:
                continue
            one = (nx * (p[0] - A[0]) + ny * (p[1] - A[1]) + nz * (p[2] - A[2])) / size
            two = (nx * (q[0] - A[0]) + ny * (q[1] - A[1]) + nz * (q[2] - A[2])) / size
            if (one > 0.) == (two > 0.):
                continue
            if min(abs(one), abs(two)) <= NOISE * touch:        # an end on the face, such as a shared corner
                continue
            s = one / (one - two)
            at = p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1]), p[2] + s * (q[2] - p[2])
            wx, wy, wz = at[0] - A[0], at[1] - A[1], at[2] - A[2]
            v = (nx * (wy * vz - wz * vy) + ny * (wz * vx - wx * vz) + nz * (wx * vy - wy * vx)) / (size * size)
            w = (nx * (uy * wz - uz * wy) + ny * (uz * wx - ux * wz) + nz * (ux * wy - uy * wx)) / (size * size)
            if v < -1e-9 or w < -1e-9 or v + w > 1. + 1e-9:
                continue
            cuts.setdefault('b' if turned else 'a', []).append((a, b, t) if one < 0. else (b, a, t))
            for u in owners:
                if turned is None:
                    pair = (u, t) if u < t else (t, u)
                else:
                    pair = (t, u) if turned else (u, t)
                if pair not in found:
                    out = min(_across(P, triangles[u], triangles[t]), _across(P, triangles[t], triangles[u]))
                    if out > touch:
                        found[pair] = (at, out)


def crossed(P, a, b, touch):
    """({(face of a, face of b): (place, how far they reach through each other at least)}, the edges cut: {'a' or 'b': [(end behind
    the face, end in front of it, face)]}); b None: a against itself."""
    found, cuts, other = {}, {}, b or a
    (l1, h1), (l2, h2) = _box(P, a.points), _box(P, other.points)
    low, high = [max(p, q) for p, q in zip(l1, l2)], [min(p, q) for p, q in zip(h1, h2)]
    if any(p > q for p, q in zip(low, high)):
        return found, cuts
    most = max(q - p for p, q in zip(low, high))
    cell = max(2. * min(a.edge, other.edge), most / 200., 1e-9)
    _through(P, a.triangles, a.edges, other.faces, low, high, cell, touch, found, cuts, None if b is None else False)
    if b is not None:
        _through(P, a.triangles, b.edges, a.faces, low, high, cell, touch, found, cuts, True)
    return found, cuts


# ---- places ---------------------------------------------------------------------------------------------------------

class Place(object):
    """pairs [(face a, face b)] that hang together; depth in metres (exact False: at least that deep); behind: the points on the wrong side."""

    def __init__(self, pairs):
        self.pairs, self.depth, self.exact, self.behind, self.at = pairs, 0., False, set(), None


class _Joined(dict):
    def top(self, x):
        while self.setdefault(x, x) != x:
            self[x] = self[self[x]]
            x = self[x]
        return x

    def join(self, x, y):
        self[self.top(x)] = self.top(y)


def _corners(region, side, t):
    return [(side, region.welded(v)) for v in region.triangles[t]]


def places(P, a, b, found, cuts):
    """[Place] of crossed(): pairs hang together when their faces share a point on both sides."""
    joined, other, side = _Joined(), b or a, 'a' if b is None else 'b'
    for pair in found:
        for p in _corners(a, 'a', pair[0]):
            for q in _corners(other, side, pair[1]):
                joined.join(pair, ('at', min(p, q), max(p, q)))
    groups = {}
    for pair in found:
        groups.setdefault(joined.top(pair), []).append(pair)
    out, posed = [], set()
    for pairs in groups.values():
        place = Place(sorted(pairs))
        middle = [sum(found[p][0][k] for p in pairs) / len(pairs) for k in range(3)]
        place.at = min((found[p][0] for p in pairs), key=lambda q: math.dist(q, middle))
        place.depth = max(found[p][1] for p in pairs)
        one, two = (a, b) if b else (a.shell(pairs[0][0]), a.shell(pairs[0][1]))
        if one is not two:                  # within one connected surface there is no other side to measure against
            for region in (one, two):
                if id(region) not in posed:
                    posed.add(id(region))
                    region.surface.place([P[v] for v in region.points], max(2. * region.surface.edge, math.dist(*_box(P, region.points)) / 60., 1e-9))
            faces = [set(p[k] for p in pairs) for k in (0, 1)]
            if b is None:                   # pairs of a against itself are in the order of their numbers, not of their shells
                every = faces[0] | faces[1]
                faces = [set(t for t in every if a.shell(t) is region) for region in (one, two)]
            for own, against, mine, theirs, name in ((one, two, faces[0], faces[1], 'a'), (two, one, faces[1], faces[0], side)):
                got = _behind(P, own, against, mine, theirs, cuts.get(name, ()))
                if got:
                    place.behind |= set((name, a.welded(own.members[v]) if b is None else v) for v in got[0])
                    if got[1] >= place.depth:
                        place.depth, place.exact = got[1], got[2]
        out.append(place)
    return out


def _behind(P, one, two, mine, theirs, cuts):
    """(points of one that lie behind the surface two, reached from the edges cut between these faces, the largest depth, whether it
    is exact) or None.  When two is open, such as a sheet, neither side is the inside: the smaller part counts as what went through."""
    own, others = one.numbers(), two.face_set()
    corners = set(v for t in mine for v in one.triangles[t])
    cut, ends = set(), []
    for back, front, t in cuts:
        if t in others and back in own and front in own:
            p, q = one.welded(back), one.welded(front)
            cut.add((min(p, q), max(p, q)))
            if t in theirs and back in corners and front in corners:
                ends.append((p, q))
    surface, best = two.surface, None
    if not ends:
        return None
    for side in (-1, 1) if surface.lone_edges else (two.inner,):
        stack = [e[0] if side < 0 else e[1] for e in ends]
        known = set(stack)
        while stack:
            v = stack.pop()
            for u in one.near.get(v, ()):
                if u not in known and ((v, u) if v < u else (u, v)) not in cut:
                    known.add(u)
                    stack.append(u)
        if best is None or len(known) < len(best[0]):
            best = known, side
    behind, side = best
    reach, asked, whole, box = 12. * surface.cell, {}, True, _box(P, two.points)

    def deep(v):
        if v not in asked:
            p = P[one.members[v]]
            got = surface.nearest(p, reach)
            if got is None and all(l < c < h for l, c, h in zip(box[0], p, box[1])):
                got = surface.nearest(p, 5. * reach)
            asked[v] = got[0] if got and got[3] == side else -1.
        return asked[v]
    rows = sorted(behind)
    rows = rows[::-(-len(rows) // MAX_ASKED)]
    inside = [v for v in rows if deep(v) >= 0.]
    if not inside:
        return None
    if len(inside) < .9 * len(rows):        # the cut has a gap, so the walk got out: only what is surely behind counts
        behind, whole = set(inside), False
    top = max(inside, key=deep)
    while True:
        higher = max(one.near.get(top) or (top,), key=deep)
        if deep(higher) <= deep(top):
            break
        top = higher
    return behind, deep(top), whole


# ---- two poses ------------------------------------------------------------------------------------------------------

def _around(region, points):
    known = row = set(points)
    for _ in range(RINGS):
        row = set(u for v in row for u in region.near.get(v, ())) - known
        known = known | row
    return known


def _apart(a, b, old, new):
    """How far the lines of two places lie from each other on both surfaces at rest, or None when that is more than half of their size."""
    spots = [[[r._rest[r.triangles[p[k]][0]] for p in place.pairs[::max(1, len(place.pairs) // 100)]] for k, r in enumerate((a, b))] for place in (old, new)]
    size = max(math.dist([min(c) for c in zip(*rows)], [max(c) for c in zip(*rows)]) for sides in spots for rows in sides)
    if any(math.dist(one[0], two[0]) > 3. * size for one, two in zip(*spots)):
        return None
    way = max(min(math.dist(p, q) for p in one for q in two) for one, two in zip(*spots))
    return way if way <= .5 * size else None


def changes(a, b, before, after):
    """[(places before, places after)]: rows that are the same place in both poses.  One side empty: new or resolved.
    Same: they share points behind the surface, or lie within RINGS rings of faces on both sides, or one is gone and one
    has come within half of their size."""
    joined, other = _Joined(), b or a
    def spots(place, near):
        sides = [set(r.welded(v) for p in place.pairs for v in r.triangles[p[k]]) for k, r in enumerate((a, other))]
        return [_around(r, s) for r, s in zip((a, other), sides)] if near else sides
    wide, narrow = [spots(p, True) for p in before], [spots(p, False) for p in after]
    for i, old in enumerate(before):
        joined.top((0, i))
        for k, new in enumerate(after):
            touching = all(p & q for p, q in zip(wide[i], narrow[k])) or b is None and wide[i][0] & narrow[k][1] and wide[i][1] & narrow[k][0]
            if touching or old.behind & new.behind:
                joined.join((0, i), (1, k))
    met = set(joined.top((0, i)) for i in range(len(before))) & set(joined.top((1, k)) for k in range(len(after)))
    gone = [i for i in range(len(before)) if joined.top((0, i)) not in met]
    come = [k for k in range(len(after)) if joined.top((1, k)) not in met]
    near = [(_apart(a, other, before[i], after[k]), i, k) for i in gone for k in come]
    for way, i, k in sorted(row for row in near if row[0] is not None):         # one place gone and one come close to it: it moved
        if i in gone and k in come:
            gone.remove(i)
            come.remove(k)
            joined.join((0, i), (1, k))
    rows = {}
    for side, given in enumerate((before, after)):
        for i, place in enumerate(given):
            rows.setdefault(joined.top((side, i)), ([], []))[side].append(place)
    return list(rows.values())
