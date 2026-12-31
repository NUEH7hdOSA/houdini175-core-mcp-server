"""A triangle surface that moves: the nearest point on it, and on which side of it a point lies.  No Houdini.

Surface keeps what does not change with a pose (faces, which faces meet at an edge or corner, welded by rest position,
because files store a vertex once per uv or normal).  place() takes the positions of one pose; nearest() then answers
from a grid.  The side comes from the normal of the nearest feature (face, edge or corner, the last by angles), which is
right for sharp edges too; when that feature is a border of an open surface there is no side and 0 is returned.
Python 3 (parent).
"""
import math

WELD = 6  # decimals (metres) that make two rest positions one


def closest(p, a, b, c):
    """(squared distance, (u, v, w), feature) of the nearest point of a triangle; feature 0 face, 1-3 edge ab bc ca, 4-6 corner a b c."""
    px, py, pz = p
    ax, ay, az = a
    abx, aby, abz = b[0] - ax, b[1] - ay, b[2] - az
    acx, acy, acz = c[0] - ax, c[1] - ay, c[2] - az
    apx, apy, apz = px - ax, py - ay, pz - az
    d1, d2 = abx * apx + aby * apy + abz * apz, acx * apx + acy * apy + acz * apz
    if d1 <= 0. and d2 <= 0.:
        return apx * apx + apy * apy + apz * apz, (1., 0., 0.), 4
    bpx, bpy, bpz = px - b[0], py - b[1], pz - b[2]
    d3, d4 = abx * bpx + aby * bpy + abz * bpz, acx * bpx + acy * bpy + acz * bpz
    if d3 >= 0. and d4 <= d3:
        return bpx * bpx + bpy * bpy + bpz * bpz, (0., 1., 0.), 5
    vc = d1 * d4 - d3 * d2
    if vc <= 0. and d1 >= 0. and d3 <= 0.:
        v, w, feature = d1 / ((d1 - d3) or 1.), 0., 1
    else:
        cpx, cpy, cpz = px - c[0], py - c[1], pz - c[2]
        d5, d6 = abx * cpx + aby * cpy + abz * cpz, acx * cpx + acy * cpy + acz * cpz
        if d6 >= 0. and d5 <= d6:
            return cpx * cpx + cpy * cpy + cpz * cpz, (0., 0., 1.), 6
        vb = d5 * d2 - d1 * d6
        va = d3 * d6 - d5 * d4
        if vb <= 0. and d2 >= 0. and d6 <= 0.:
            v, w, feature = 0., d2 / ((d2 - d6) or 1.), 3
        elif va <= 0. and d4 - d3 >= 0. and d5 - d6 >= 0.:
            w = (d4 - d3) / (((d4 - d3) + (d5 - d6)) or 1.)
            v, feature = 1. - w, 2
        else:
            total = va + vb + vc
            v, w, feature = vb / total, vc / total, 0
    x, y, z = apx - v * abx - w * acx, apy - v * aby - w * acy, apz - v * abz - w * acz
    return x * x + y * y + z * z, (1. - v - w, v, w), feature


class Surface:
    def __init__(self, rest, triangles):
        """rest: [(x, y, z)]; triangles: [(a, b, c)] by index into it.  Faces without area at rest are left out (kept: their numbers)."""
        ids, self.weld = {}, []
        for p in rest:
            self.weld.append(ids.setdefault(tuple(round(c, WELD) for c in p), len(ids)))
        self.triangles, self.kept, self.around, edges, length = [], [], {}, {}, 0.
        for k, (a, b, c) in enumerate(triangles):
            n = _normal(rest[a], rest[b], rest[c])
            keys = self.weld[a], self.weld[b], self.weld[c]
            if n is None or len(set(keys)) < 3:
                continue
            t = len(self.triangles)
            self.triangles.append((a, b, c))
            self.kept.append(k)
            for i in range(3):
                self.around.setdefault(keys[i], []).append(t)
                edges.setdefault((min(keys[i], keys[(i + 1) % 3]), max(keys[i], keys[(i + 1) % 3])), []).append(t)
            length += math.dist(rest[a], rest[b])
        self.edge = length / len(self.triangles) if self.triangles else 0.
        self.across, self.border = [], set()
        for t, (a, b, c) in enumerate(self.triangles):
            keys, row = (self.weld[a], self.weld[b], self.weld[c]), []
            for i in range(3):
                pair = min(keys[i], keys[(i + 1) % 3]), max(keys[i], keys[(i + 1) % 3])
                other = [o for o in edges[pair] if o != t]
                row.append(other[0] if other else -1)
                if not other:
                    self.border.update(pair)
            self.across.append(row)
        self.edges = sorted(edges)
        self.lone_edges = [pair for pair, faces in edges.items() if len(faces) == 1]

    def place(self, positions, cell=None, faces=None):
        """Take one pose; with cell also build the grid nearest() needs, of some faces only (numbers) when those are all that will be asked for."""
        self.P, self.normals, self.corners, self.grid, self.cell = positions, {}, {}, None, cell
        if cell is None:
            return
        self.grid = grid = {}
        floor = math.floor
        for t, (a, b, c) in enumerate(self.triangles) if faces is None else ((t, self.triangles[t]) for t in faces):
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = positions[a], positions[b], positions[c]
            for x in range(floor(min(ax, bx, cx) / cell), floor(max(ax, bx, cx) / cell) + 1):
                for y in range(floor(min(ay, by, cy) / cell), floor(max(ay, by, cy) / cell) + 1):
                    for z in range(floor(min(az, bz, cz) / cell), floor(max(az, bz, cz) / cell) + 1):
                        key = (x, y, z)
                        if key in grid:
                            grid[key].append(t)
                        else:
                            grid[key] = [t]

    def normal(self, t):
        if t not in self.normals:
            a, b, c = self.triangles[t]
            self.normals[t] = _normal(self.P[a], self.P[b], self.P[c]) or (0., 0., 0.)
        return self.normals[t]

    def distance(self, p, t):
        a, b, c = self.triangles[t]
        return math.sqrt(closest(p, self.P[a], self.P[b], self.P[c])[0])

    def among(self, p, faces, reach=math.inf):
        """The nearest of some faces: (distance, face, (u, v, w), side) or None beyond reach."""
        best, found = reach * reach, None
        P, triangles = self.P, self.triangles
        for t in faces:
            a, b, c = triangles[t]
            got = closest(p, P[a], P[b], P[c])
            if got[0] < best:
                best, found = got[0], (t, got[1], got[2])
        return self._answer(p, best, found)

    def nearest(self, p, reach, hint=None):
        """As among(), over all faces; hint: a face that is probably near."""
        best, found = reach * reach, None
        P, triangles, grid, cell = self.P, self.triangles, self.grid, self.cell
        seen = set()
        if hint is not None:
            a, b, c = triangles[hint]
            got = closest(p, P[a], P[b], P[c])
            seen.add(hint)
            if got[0] < best:
                best, found = got[0], (hint, got[1], got[2])
        i, j, k = math.floor(p[0] / cell), math.floor(p[1] / cell), math.floor(p[2] / cell)
        inner = min(min(p[n] - m * cell, (m + 1) * cell - p[n]) for n, m in enumerate((i, j, k)))
        ring = 0
        while ring == 0 or ((ring - 1) * cell + inner) ** 2 < best:
            for x, y, z in _ring(ring):
                faces = grid.get((i + x, j + y, k + z))
                if not faces:
                    continue
                if ring:  # the cell itself may be farther than what is found
                    ox = p[0] - (i + x + 1) * cell if x < 0 else (i + x) * cell - p[0] if x else 0.
                    oy = p[1] - (j + y + 1) * cell if y < 0 else (j + y) * cell - p[1] if y else 0.
                    oz = p[2] - (k + z + 1) * cell if z < 0 else (k + z) * cell - p[2] if z else 0.
                    if ox * ox + oy * oy + oz * oz >= best:
                        continue
                for t in faces:
                    if t in seen:
                        continue
                    seen.add(t)
                    a, b, c = triangles[t]
                    got = closest(p, P[a], P[b], P[c])
                    if got[0] < best:
                        best, found = got[0], (t, got[1], got[2])
            ring += 1
        return self._answer(p, best, found)

    def _answer(self, p, best, found):
        if found is None:
            return None
        t, bary, feature = found
        return math.sqrt(best), t, bary, self._side(p, t, bary, feature)

    def point(self, t, bary, positions=None):
        P = positions or self.P
        corners = [P[v] for v in self.triangles[t]]
        return tuple(sum(w * q[n] for w, q in zip(bary, corners)) for n in range(3))

    def _side(self, p, t, bary, feature):
        if feature == 0:
            n = self.normal(t)
        elif feature < 4:
            other = self.across[t][feature - 1]
            if other < 0:
                return 0
            n = tuple(a + b for a, b in zip(self.normal(t), self.normal(other)))
        else:
            corner = self.weld[self.triangles[t][feature - 4]]
            if corner in self.border:
                return 0
            n = self.corners.get(corner)
            if n is None:
                n = (0., 0., 0.)
                for o in self.around[corner]:
                    angle, m = self._angle(o, corner), self.normal(o)
                    n = (n[0] + angle * m[0], n[1] + angle * m[1], n[2] + angle * m[2])
                self.corners[corner] = n
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = (self.P[v] for v in self.triangles[t])
        u, v, w = bary
        dot = ((p[0] - u * ax - v * bx - w * cx) * n[0] + (p[1] - u * ay - v * by - w * cy) * n[1]
               + (p[2] - u * az - v * bz - w * cz) * n[2])
        return 1 if dot >= 0. else -1

    def _angle(self, t, corner):
        verts = self.triangles[t]
        k = [self.weld[v] for v in verts].index(corner)
        o, a, b = (self.P[verts[(k + n) % 3]] for n in range(3))
        u, v = [x - y for x, y in zip(a, o)], [x - y for x, y in zip(b, o)]
        size = math.sqrt(sum(c * c for c in u) * sum(c * c for c in v))
        return math.acos(max(-1., min(1., sum(x * y for x, y in zip(u, v)) / size))) if size > 0. else 0.


def crossings(a, b):
    """Where edges of one posed surface go through faces of the other, both ways: [(x, y, z)].  Both need their grid.
    Two surfaces that began apart can only have got past each other, or into each other, where something crosses."""
    out = []
    for one, other in ((a, b), (b, a)):
        ends, grid, cell, floor = {}, other.grid, other.cell, math.floor
        for t in one.triangles:
            for v in t:
                ends.setdefault(one.weld[v], v)
        faces, P = other.triangles, other.P
        for i, j in one.edges:
            p, q = one.P[ends[i]], one.P[ends[j]]
            near = set()
            for x in range(floor(min(p[0], q[0]) / cell), floor(max(p[0], q[0]) / cell) + 1):
                for y in range(floor(min(p[1], q[1]) / cell), floor(max(p[1], q[1]) / cell) + 1):
                    for z in range(floor(min(p[2], q[2]) / cell), floor(max(p[2], q[2]) / cell) + 1):
                        near.update(grid.get((x, y, z), ()))
            for t in near:
                where = _pierced(p, q, *[P[v] for v in faces[t]])
                if where:
                    out.append(where)
                    break
    return out


def _pierced(p, q, a, b, c):
    """The place where the line from p to q goes through the triangle, or None."""
    ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    before = nx * (p[0] - a[0]) + ny * (p[1] - a[1]) + nz * (p[2] - a[2])
    after = nx * (q[0] - a[0]) + ny * (q[1] - a[1]) + nz * (q[2] - a[2])
    if (before > 0.) == (after > 0.):
        return None
    s = before / (before - after)
    x, y, z = (p[k] + s * (q[k] - p[k]) for k in range(3))
    wx, wy, wz, size = x - a[0], y - a[1], z - a[2], nx * nx + ny * ny + nz * nz
    v = (nx * (wy * vz - wz * vy) + ny * (wz * vx - wx * vz) + nz * (wx * vy - wy * vx)) / size
    w = (nx * (uy * wz - uz * wy) + ny * (uz * wx - ux * wz) + nz * (ux * wy - uy * wx)) / size
    return (x, y, z) if v >= -1e-9 and w >= -1e-9 and v + w <= 1. + 1e-9 else None


_RINGS = {}


def _ring(r):
    """Cell offsets whose largest coordinate is exactly r."""
    if r not in _RINGS:
        span = range(-r, r + 1)
        _RINGS[r] = [(x, y, z) for x in span for y in span for z in span if max(abs(x), abs(y), abs(z)) == r]
    return _RINGS[r]


def _normal(a, b, c):
    ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
    x, y, z = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    size = math.sqrt(x * x + y * y + z * z)
    return (x / size, y / size, z / size) if size > 1e-14 else None
