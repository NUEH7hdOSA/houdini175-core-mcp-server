"""mesh_untangle: find where a mesh goes through itself, and push the two sides apart there.  No Houdini.

Every edge is tried against the faces near it that do not share a point with it.  Cutting the surface along the edges that go
through a face leaves pieces: a region is buried when a line outward from it says so (closed surfaces), or when it is
the smaller side of such a cut (open ones, such as cloth).  Each buried point goes half of the way to the side it went through, the
other side comes the other half, and the points around follow softly, until nothing crosses.  Uv, bones, weights, materials
and morphs stay.  Python 3 (parent).
"""
import math

import look_mesh
import mesh_edit
import picture_views as pv
from compare_skinned import CompareRefused, _number
from mesh_edit import unit
from surface_query import closest

MAX_TRIANGLES = 600000
MAX_ROUNDS = 60
LISTED = 8
SOFT = 4, 16              # rings of points around a buried one that follow it, by how far it moves
AWAY = unit((.8191, .4731, .3247))     # no edge of a usual model runs this way
RIGHT = unit((0., -AWAY[2], AWAY[1]))
UP = mesh_edit.cross(AWAY, RIGHT)
LID = .3                  # holes that take more than this share of a piece make it a sheet without an inside
LEAST = 1e-7              # a crossing shallower than this share of the edge only touches


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    model = pv.request_schema()['model']
    return {'type': 'object', 'required': ['model'], 'additionalProperties': False, 'properties': {
        'model': dict(model, description='an upright .glb or .obj of the import folder or an earlier job; meshes and box say where to look and what may move'),
        'fix': {'type': 'boolean', 'default': False, 'description': 'push the sides apart and write a new file'},
        'separate_pieces': {'type': 'boolean', 'default': False, 'description': 'true: also where unconnected pieces of one mesh go into each other, such as buttons in cloth; often meant so'},
        'gap': {'type': 'number', 'minimum': 0, 'maximum': 1, 'description': 'metres left between the sides; default 5 % of the usual edge'},
        'most': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 10, 'description': 'no point moves farther than this (metres); default 5 % of the size of the model'},
        'rounds': {'type': 'integer', 'minimum': 1, 'maximum': MAX_ROUNDS, 'default': 30}}}


def validate(args):
    if not isinstance(args, dict) or 'model' not in args or set(args) - set(tool_schema()['properties']):
        raise CompareRefused('', 'takes model, fix, separate_pieces, gap, most, rounds')
    for key in ('fix', 'separate_pieces'):
        if not isinstance(args.get(key, False), bool):
            raise CompareRefused(key, 'must be true or false')
    rounds = args.get('rounds', 30)
    if type(rounds) is not int or not 1 <= rounds <= MAX_ROUNDS:
        raise CompareRefused('rounds', 'must be a whole number from 1 to %d' % MAX_ROUNDS)
    return {'model': pv.model_request(args['model']), 'fix': args.get('fix', False), 'separate_pieces': args.get('separate_pieces', False), 'rounds': rounds,
            'gap': _number(args['gap'], 0, 1, None, 'gap') if 'gap' in args else None, 'most': _number(args['most'], 1e-6, 10, None, 'most') if 'most' in args else None}


def _area(faces):
    return sum(math.hypot(*mesh_edit.cross([q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)])) for a, b, c in faces) / 2


# ---- the surface ----------------------------------------------------------------------------------------------------

class Net(object):
    """The chosen faces of a model by places (points welded within their mesh): what does not change while points move."""

    def __init__(self, model, triangles):
        ids, self.place_of, self.P, self.mesh_of = {}, {}, [], []
        self.F, self.owner, self.source = [], [], []
        for t in triangles:
            mesh, keys = model.mesh_of[t], []
            for v in model.triangles[t]:
                k = self.place_of.get((mesh, v))
                if k is None:
                    p = model.points[v]
                    key = (mesh, round(p[0], 6), round(p[1], 6), round(p[2], 6))
                    k = ids.get(key)
                    if k is None:
                        k = ids[key] = len(self.P)
                        self.P.append(tuple(p))
                        self.mesh_of.append(mesh)
                    self.place_of[mesh, v] = k
                keys.append(k)
            if keys[0] != keys[1] and keys[1] != keys[2] and keys[2] != keys[0]:
                self.F.append(tuple(keys))
        self.start = list(self.P)
        self.faces_at, edges = [[] for _ in self.P], {}
        for t, f in enumerate(self.F):
            for i in range(3):
                self.faces_at[f[i]].append(t)
                a, b = f[i], f[(i + 1) % 3]
                edges[(a, b) if a < b else (b, a)] = edges.get((a, b) if a < b else (b, a), 0) + 1
        self.edges = list(edges)
        self.near = [set() for _ in self.P]
        for a, b in self.edges:
            self.near[a].add(b)
            self.near[b].add(a)
        self.piece = self.parts(range(len(self.P)), ())
        self._close(edges)
        sample = self.edges[::max(1, len(self.edges) // 2000)]
        self.edge = sorted(math.dist(self.P[a], self.P[b]) for a, b in sample)[len(sample) // 2] if sample else 1.
        self.cell = max(2 * self.edge, 1e-6)

    def _close(self, edges):
        """caps: lids over small holes such as the neck of a body or the end of a sleeve, so that inside and outside are known;
        open: pieces whose holes are as large as they are, such as a sheet of cloth."""
        border = {}
        for f in self.F:
            for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
                if edges[(a, b) if a < b else (b, a)] == 1:
                    border.setdefault(a, []).append(b)
                    border.setdefault(b, [])
        self.caps, self.open, seen, lids = {}, set(), set(), {}
        both = {}
        for a, row in border.items():
            for b in row:
                both.setdefault(a, []).append(b)
                both.setdefault(b, []).append(a)
        for first in both:
            if first in seen:
                continue
            seen.add(first)
            loop, stack = [first], [first]
            while stack:
                for b in both[stack.pop()]:
                    if b not in seen:
                        seen.add(b)
                        loop.append(b)
                        stack.append(b)
            lid = [(b, a) for a in loop for b in border[a]]
            self.caps.setdefault(self.piece[first], []).append((loop, lid))
        for t, f in enumerate(self.F):
            if self.piece[f[0]] in self.caps:
                lids.setdefault(self.piece[f[0]], []).append(tuple(self.P[v] for v in f))
        for piece, faces in lids.items():
            if _area(self.lids(piece)) > LID * _area(faces):
                self.open.add(piece)

    def lids(self, piece):
        """The corners of the lid faces of a piece, where its points are now."""
        out = []
        for loop, lid in self.caps.get(piece, ()):
            middle = tuple(sum(self.P[v][k] for v in loop) / len(loop) for k in range(3))
            out += [(self.P[a], self.P[b], middle) for a, b in lid]
        return out

    def parts(self, places, cut):
        """{place: number of its connected part} without the cut edges."""
        places, out, count = set(places), {}, 0
        for first in places:
            if first in out:
                continue
            out[first], stack = count, [first]
            while stack:
                a = stack.pop()
                for b in self.near[a]:
                    if b not in out and b in places and not (cut and ((a, b) if a < b else (b, a)) in cut):
                        out[b] = count
                        stack.append(b)
            count += 1
        return out

    def ring(self, places, count):
        """[places, the places next to them, ...]"""
        known, rows = set(places), [set(places)]
        for _ in range(count):
            row = set(b for a in rows[-1] for b in self.near[a]) - known
            known |= row
            rows.append(row)
        return rows

    def grid(self, faces):
        out, P, cell, floor = {}, self.P, self.cell, math.floor
        for t in faces:
            a, b, c = self.F[t]
            (ax, ay, az), (bx, by, bz), (cx, cy, cz) = P[a], P[b], P[c]
            xs, ys, zs = (floor(min(ax, bx, cx) / cell), floor(max(ax, bx, cx) / cell)), (floor(min(ay, by, cy) / cell), floor(max(ay, by, cy) / cell)), (floor(min(az, bz, cz) / cell), floor(max(az, bz, cz) / cell))
            if xs[0] == xs[1] and ys[0] == ys[1] and zs[0] == zs[1]:
                out.setdefault((xs[0], ys[0], zs[0]), []).append(t)
                continue
            for x in range(xs[0], xs[1] + 1):
                for y in range(ys[0], ys[1] + 1):
                    for z in range(zs[0], zs[1] + 1):
                        out.setdefault((x, y, z), []).append(t)
        return out

    def crossings(self, own, near=None):
        """[(edge, face, place)] where edges go through faces; own: only within one connected piece; near: only edges that touch these places."""
        P, F, cell, floor, piece, found = self.P, self.F, self.cell, math.floor, self.piece, []
        faces, edges = range(len(F)), self.edges
        if near is not None:
            edges = [(a, b) for a in near for b in self.near[a] if a < b or b not in near]
        grid = self.grid(faces)
        meshes = self.mesh_of
        for a, b in edges:
            (px, py, pz), (qx, qy, qz) = P[a], P[b]
            x0, x1, y0, y1, z0, z1 = floor((px if px < qx else qx) / cell), floor((qx if px < qx else px) / cell), floor((py if py < qy else qy) / cell), floor((qy if py < qy else py) / cell), \
                floor((pz if pz < qz else qz) / cell), floor((qz if pz < qz else pz) / cell)
            if x0 == x1 and y0 == y1 and z0 == z1:
                tried = grid.get((x0, y0, z0), ())
            else:
                tried = set(t for x in range(x0, x1 + 1) for y in range(y0, y1 + 1) for z in range(z0, z1 + 1) for t in grid.get((x, y, z), ()))
            for t in tried:
                i, j, k = F[t]
                if a == i or a == j or a == k or b == i or b == j or b == k:
                    continue
                ax, ay, az = P[i]
                bx, by, bz = P[j]
                cx, cy, cz = P[k]
                ux, uy, uz, vx, vy, vz = bx - ax, by - ay, bz - az, cx - ax, cy - ay, cz - az
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                one = nx * (px - ax) + ny * (py - ay) + nz * (pz - az)
                two = nx * (qx - ax) + ny * (qy - ay) + nz * (qz - az)
                if (one > 0.) == (two > 0.):
                    continue
                size = nx * nx + ny * ny + nz * nz
                if min(abs(one), abs(two)) <= LEAST * self.edge * math.sqrt(size) or size < 1e-30:
                    continue
                s = one / (one - two)
                x, y, z = px + s * (qx - px), py + s * (qy - py), pz + s * (qz - pz)
                wx, wy, wz = x - ax, y - ay, z - az
                v = (nx * (wy * vz - wz * vy) + ny * (wz * vx - wx * vz) + nz * (wx * vy - wy * vx)) / size
                w = (nx * (uy * wz - uz * wy) + ny * (uz * wx - ux * wz) + nz * (ux * wy - uy * wx)) / size
                if v >= 0. and w >= 0. and v + w <= 1. and meshes[a] == meshes[i] and (not own or piece[a] == piece[i]):
                    found.append(((a, b), t, (x, y, z)))
        return found

    def normals(self, places):
        out = {}
        for v in places:
            total = (0., 0., 0.)
            for t in self.faces_at[v]:
                a, b, c = (self.P[k] for k in self.F[t])
                n = mesh_edit.cross([q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)])
                total = total[0] + n[0], total[1] + n[1], total[2] + n[2]
            out[v] = unit(total)
        return out

    def rays(self, pieces):
        """The faces of closed pieces by where they lie seen along AWAY, for around()."""
        cell, floor, out, P = 1.5 * self.edge, math.floor, {}, self.P
        faces = [(P[f[0]], P[f[1]], P[f[2]]) for f in self.F if self.piece[f[0]] in pieces] + [f for piece in pieces for f in self.lids(piece)]
        rx, ry, rz, sx, sy, sz = [v / cell for v in RIGHT + UP]
        for t, corners in enumerate(faces):
            (ax, ay), (bx, by), (cx, cy) = [(x * rx + y * ry + z * rz, x * sx + y * sy + z * sz) for x, y, z in corners]
            for x in range(floor(min(ax, bx, cx)), floor(max(ax, bx, cx)) + 1):
                for y in range(floor(min(ay, by, cy)), floor(max(ay, by, cy)) + 1):
                    out.setdefault((x, y), []).append(t)
        return cell, out, faces

    def around(self, p, rays):
        """How many times the closed surface goes around a place: 0 outside of it."""
        cell, grid, faces = rays
        count = 0
        dx, dy, dz = AWAY
        for t in grid.get((math.floor(sum(a * b for a, b in zip(p, RIGHT)) / cell), math.floor(sum(a * b for a, b in zip(p, UP)) / cell)), ()):
            a, b, c = faces[t]
            ux, uy, uz, vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2], c[0] - a[0], c[1] - a[1], c[2] - a[2]
            hx, hy, hz = dy * vz - dz * vy, dz * vx - dx * vz, dx * vy - dy * vx
            det = ux * hx + uy * hy + uz * hz
            if -1e-30 < det < 1e-30:
                continue
            sx, sy, sz = p[0] - a[0], p[1] - a[1], p[2] - a[2]
            s = (sx * hx + sy * hy + sz * hz) / det
            if s < 0. or s > 1.:
                continue
            gx, gy, gz = sy * uz - sz * uy, sz * ux - sx * uz, sx * uy - sy * ux
            r = (dx * gx + dy * gy + dz * gz) / det
            if r < 0. or s + r > 1. or (vx * gx + vy * gy + vz * gz) / det <= 0.:
                continue
            count += 1 if det < 0. else -1
        return count


# ---- regions --------------------------------------------------------------------------------------------------------

class Region(object):
    """Connected places that lie behind another side; faces: those they went through, to be found on the way out."""

    def __init__(self, places):
        self.places, self.faces, self.at = places, set(), []


def regions(net, found):
    """[Region] of the crossings: what is buried."""
    if not found:
        return []
    cut = set(edge for edge, _, _ in found)
    with_open = set(p for (a, _), t, _ in found for p in (net.piece[a], net.piece[net.F[t][0]]) if net.piece[a] in net.open or net.piece[net.F[t][0]] in net.open)
    buried = _enclosed(net, found, with_open) | _cut_off(net, cut, with_open)
    part, out = net.parts(buried, cut), {}
    for v, number in part.items():
        out.setdefault(number, Region([])).places.append(v)
    for edge, t, at in found:
        for v in edge:
            if v in part:
                out[part[v]].faces.add(t)
                out[part[v]].at.append(at)
    for region in out.values():        # the other side: the faces gone through, and the buried ones that hang on them
        sides = set(part[v] for t in region.faces for v in net.F[t] if v in part)
        region.faces |= set(t for side in sides for v in out[side].places for t in net.faces_at[v])
    return [region for region in out.values() if region.at]


def _enclosed(net, found, with_open):
    """Places of closed pieces that lie inside, reached from the crossings."""
    ends = [v for (a, b), t, _ in found if net.piece[a] not in with_open for v in (a, b) + net.F[t]]
    if not ends:
        return set()
    rays, known, stack = net.rays(set(net.piece[v] for v in ends)), {}, list(ends)
    while stack:
        v = stack.pop()
        if v in known:
            continue
        n = net.normals((v,))[v]
        known[v] = net.around([p + 1e-3 * net.edge * m for p, m in zip(net.P[v], n)], rays) not in (0, -1)
        if known[v]:
            stack += [u for u in net.near[v] if u not in known]
    return set(v for v, inside in known.items() if inside)


def _cut_off(net, cut, with_open):
    """Places of open pieces on the smaller side of a closed cut."""
    if not with_open:
        return set()
    members = [v for v, piece in net.piece.items() if piece in with_open]
    part, size, whole = net.parts(members, cut), {}, {}
    for v in members:
        size[part[v]] = size.get(part[v], 0) + 1
        whole[net.piece[v]] = whole.get(net.piece[v], 0) + 1
    ends = set(part[v] for edge in cut for v in edge if v in part)
    return set(v for v in members if part[v] in ends and size[part[v]] * 2 <= whole[net.piece[v]])


# ---- pushing --------------------------------------------------------------------------------------------------------

def ways(net, region, reach):
    """{place: (the way out to the nearest place of the other side)} of a region."""
    own, out = net.normals(region.places), {}
    cell, grid, floor = net.cell, net.grid(region.faces), math.floor
    slopes = {}
    for v in region.places:
        p, best, found, ring = net.P[v], reach * reach, None, 0
        x, y, z = (floor(c / cell) for c in p)
        n = own[v]
        while ring * cell <= math.sqrt(best) + cell:
            from surface_query import _ring
            for i, j, k in _ring(ring):
                for t in grid.get((x + i, y + j, z + k), ()):
                    f = net.F[t]
                    if v in f:
                        continue
                    if t not in slopes:
                        a, b, c = (net.P[q] for q in f)
                        slopes[t] = unit(mesh_edit.cross([s - r for r, s in zip(a, b)], [s - r for r, s in zip(a, c)]))
                    m = slopes[t]
                    if n[0] * m[0] + n[1] * m[1] + n[2] * m[2] > -.1:        # a side that looks the same way is its own
                        continue
                    a, b, c = (net.P[q] for q in f)
                    got = closest(p, a, b, c)
                    if got[0] < best:
                        best, found = got[0], (t, tuple(sum(w * q[h] for w, q in zip(got[1], (a, b, c))) for h in range(3)))
            ring += 1
            if ring > 60:
                break
        if found:
            out[v] = tuple(b - a for a, b in zip(p, found[1])) + (slopes[found[0]],)
    return out


def push(net, found, gap, most, step=1.):
    """One round: moves the buried places and what is around them; the places that moved."""
    want, buried = {}, set()
    for region in regions(net, found):
        buried.update(region.places)
        for v, (x, y, z, n) in ways(net, region, 2 * most).items():
            size = math.sqrt(x * x + y * y + z * z)
            back = (x / size, y / size, z / size) if size > 1e-12 else n
            half = .5 * size + .5 * gap + .02 * net.edge
            old = want.get(v)
            if old is None or half > math.hypot(*old):
                want[v] = tuple(half * b * step for b in back)
    for (a, b), t, at in found:     # no point lies behind the other side, only an edge cuts through a face: its nearer end goes back, the face the other way
        if a in buried or b in buried or any(v in buried for v in net.F[t]):
            continue
        v = a if math.dist(net.P[a], at) < math.dist(net.P[b], at) else b
        way = [q - p for p, q in zip(net.P[v], at)]
        size = math.hypot(*way)
        back = [w / size * (.5 * size + .5 * gap + .02 * net.edge) * step for w in way] if size > 1e-12 else [0.] * 3
        for u, m in [(v, back)] + [(u, [-m for m in back]) for u in net.F[t]]:
            if u not in want or math.hypot(*want[u]) < math.hypot(*m):
                want[u] = tuple(m)
    if not want:
        return set()
    rings = min(SOFT[1], max(SOFT[0], int(2.5 * max(math.hypot(*m) for m in want.values()) / net.edge)))
    rows = net.ring(want, rings)
    move = dict(want)
    for row in rows[1:]:
        for v in row:
            move[v] = (0., 0., 0.)
    soft = [v for row in rows[1:] for v in row]
    for _ in range(3 * rings):       # a soft membrane between the pushed places and the still ones
        new = {}
        for v in soft:
            ring = net.near[v]
            x = y = z = 0.
            for u in ring:
                m = move.get(u)
                if m:
                    x, y, z = x + m[0], y + m[1], z + m[2]
            new[v] = .92 * x / len(ring), .92 * y / len(ring), .92 * z / len(ring)
        move.update(new)
    for v in want:                  # pushed places agree with their neighbours, and never go less far than halfway
        ring = [move[u] for u in net.near[v] if u in move]
        if ring:
            mean = [sum(m[k] for m in ring) / len(ring) for k in range(3)]
            move[v] = tuple(.7 * a + .3 * b for a, b in zip(want[v], mean))
    for v, m in move.items():
        q = [a + b for a, b in zip(net.P[v], m)]
        way = math.dist(q, net.start[v])
        if way > most:
            q = [s + (a - s) * most / way for a, s in zip(q, net.start[v])]
        net.P[v] = tuple(q)
    return set(move)


def relax(net, found, most, times):
    """Evens the surface out where a push alone goes back and forth: tight folds that are turned inside out."""
    places = set(v for edge, t, _ in found for v in edge + net.F[t])
    for row in net.ring(places, min(2 * times, 12))[1:]:
        places |= row
    for _ in range(4 * times):
        new = dict((v, tuple(.5 * p + .5 * sum(net.P[u][k] for u in net.near[v]) / len(net.near[v]) for k, p in enumerate(net.P[v]))) for v in places)
        for v, p in new.items():
            if math.dist(p, net.start[v]) <= most:
                net.P[v] = p
    return places


def untangle(net, own, gap, most, rounds):
    """Pushes until nothing crosses; (crossings left, rounds used).  Keeps the best state.  Where pushing leaves something, evening
    out alone is tried too: thin walls on a coarse mesh have no room to be pushed."""
    begin, total = net.crossings(own), 0
    best, kept = len(begin), list(net.P)
    for pushing in (True, False):
        net.P, found, stuck = list(net.start), begin, 0
        for n in range(rounds if pushing else min(rounds, 10)):
            total += 1
            moved = push(net, found, gap, most) if pushing and stuck < 3 else set()
            if stuck or not pushing:
                moved |= relax(net, found, most, stuck if pushing else 1)
            near = net.ring(moved, 1)
            found = net.crossings(own, near[0] | near[1]) if len(moved) < len(net.P) // 3 else net.crossings(own)
            if not found:
                found = net.crossings(own)
            stuck += 1
            if len(found) < best:
                best, kept, stuck = len(found), list(net.P), 0
            if not found or stuck > 7:
                break
        if not best:
            break
    net.P = kept
    return net.crossings(own), total


def compact(reply):
    """What an AI needs first of a reply."""
    out = dict((k, reply[k]) for k in ('job', 'file', 'sha256', 'crossings', 'regions', 'crossings_left', 'largest_move', 'moved_points', 'delivered_to_export_folder', 'warnings') if k in reply)
    out['places'] = reply.get('left', reply['places'])[:4]
    return out


# ---- report ---------------------------------------------------------------------------------------------------------

def places(net, found, names, reach):
    """The crossings gathered into places, the deepest first."""
    out, inside = [], set()
    for region in regions(net, found):
        deep = [math.sqrt(w[0] * w[0] + w[1] * w[1] + w[2] * w[2]) for w in ways(net, region, reach).values()]
        middle = [sum(p[k] for p in region.at) / len(region.at) for k in range(3)]
        inside |= set(region.places)
        out.append({'mesh': names[net.mesh_of[region.places[0]]], 'at': [round(v, 4) for v in min(region.at, key=lambda p: math.dist(p, middle))], 'depth': round(max(deep), 5) if deep else None,
                    'points': len(region.places)})
    alone = [at for (a, b), _, at in found if a not in inside and b not in inside]
    if alone and not out:
        out.append({'mesh': names[net.mesh_of[found[0][0][0]]], 'at': [round(v, 4) for v in alone[0]], 'depth': None, 'points': 0})
    return sorted(out, key=lambda r: -(r['depth'] or 0))


def run(args, runs, import_folder=None):
    """The mesh_untangle reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    spec = validate(args)
    data, label = _file_bytes(spec['model']['source'], 'model', runs, import_folder)
    whole, _ = pv.load_model(dict(spec['model'], meshes=None, box=None), runs, import_folder)
    if spec['model']['meshes'] and spec['model']['meshes'] - set(whole.names):
        pv.load_model(spec['model'], runs, import_folder)       # says what is missing
    try:
        chosen = whole.chosen(spec['model']['meshes'], *(spec['model']['box'] or (None, None)))
    except look_mesh.LookError as refused:
        raise CompareRefused('model', str(refused))
    if len(chosen) > MAX_TRIANGLES:
        raise CompareRefused('model', 'has %d triangles there, more than %d: name some meshes or a box' % (len(chosen), MAX_TRIANGLES))
    net, own = Net(whole, chosen), not spec['separate_pieces']
    low, high = whole.limits()
    most = spec['most'] or .05 * math.dist(low, high)
    gap = spec['gap'] if spec['gap'] is not None else .05 * net.edge
    found, warnings = net.crossings(own), []
    listed = places(net, found, whole.names, 2 * most)
    reply = {'model': label, 'triangles': len(chosen), 'crossings': len(found), 'regions': len(listed), 'places': listed[:LISTED]}
    if spec['fix'] and found:
        left, used = untangle(net, own, gap, most, spec['rounds'])
        points = list(whole.points)
        for (_, v), k in net.place_of.items():
            if net.P[k] != net.start[k]:
                points[v] = net.P[k]
        way = [math.dist(p, q) for p, q in zip(net.P, net.start)]
        written, notes = mesh_edit.write(data, whole, points)
        warnings += notes
        after = places(net, left, whole.names, 2 * most)
        reply.update(mesh_edit.save(written, mesh_edit.stem(label), args, runs), crossings_left=len(left), left=after[:LISTED], rounds_used=used, moved_points=sum(w > 1e-9 for w in way), largest_move=round(max(way), 5))
        if left:
            warnings.append('crossings are left: %s' % ('raise most or rounds' if max(way) > .98 * most or used == spec['rounds'] else 'there is no room for a push, as in a thin wall folded on a coarse mesh; change the shape there first, or cut more faces'))
        if spec['model']['box']:
            warnings.append('only the faces inside the box moved: look at its border')
    elif spec['fix']:
        warnings.append('nothing crosses, so no file was written')
    reply.update(warnings=warnings, started_houdini=False)
    return reply
