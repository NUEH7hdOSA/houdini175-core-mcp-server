"""An all-quad mesh with a chosen face count whose edges follow the shape, from a smooth field on a grid.

  dense_mesh    surface nets on the grid: closed, two faces at every edge
  sizes         edge length wanted at every point: shorter where the surface bends more (adaptivity)
  directions    a cross at every point, smooth over the surface and along the limbs where they are round
  lattices      a square grid in the plane of every point that fits those of its neighbours
  extract       joins points on the same grid corner and drops the edges between other corners.  Both steps work on a
                closed net of half edges and keep it closed, so no holes can appear
  refine        cuts every polygon into quads, spreads them evenly and lays them on the surface

The way of the first four steps is that of "Instant Field-Aligned Meshes" (Jakob, Tarini, Panozzo, Sorkine-Hornung 2015),
written anew.  Plain numpy, no Houdini, Python 2.7 and 3.  Every random choice has a fixed seed.
"""
import math

import numpy as np

CORNERS = np.array([[0, 0], [1, 0], [0, 1], [1, 1]], float)
MAX_POLYGON = 6


def dot(a, b):
    return (a * b).sum(axis=-1)


def unit(v):
    return v / np.maximum(np.sqrt(dot(v, v)), 1e-12)[..., None]


def gather(index, values, count):
    if values.ndim == 1:
        return np.bincount(index, values, count)
    return np.stack([np.bincount(index, values[:, k], count) for k in range(values.shape[1])], 1)


def pair_keys(a, b, count):
    """One number for each pair of point numbers below count.  In 64 bits: numpy on Windows counts in 32, which overflow when
    a mesh has more than 46,340 points."""
    return np.asarray(a, np.int64) * int(count) + b


# ---- dense mesh ---------------------------------------------------------------------------------------------------

def without_pinches(field):
    """Fills corners where two parts only touch along an edge or at a point, so that the mesh has two faces at every edge."""
    f = field.copy()
    for _ in range(40):
        solid, change = f > 0, np.zeros(f.shape, bool)
        for a, b in ((0, 1), (0, 2), (1, 2)):
            def cut(i, j):
                s = [slice(None)] * 3
                s[a], s[b] = slice(i, f.shape[a] - 1 + i), slice(j, f.shape[b] - 1 + j)
                return tuple(s)
            p, q, r, t = [solid[cut(i, j)] for i, j in ((0, 0), (1, 1), (1, 0), (0, 1))]
            change[cut(1, 0)] |= p & q & ~r & ~t
            change[cut(0, 0)] |= ~p & ~q & r & t
        for k in range(4):
            o = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)][k]
            cell = lambda c: solid[tuple(slice(v, n - 1 + v) for v, n in zip(c, f.shape))]
            far = tuple(1 - v for v in o)
            others = [c for c in np.ndindex(2, 2, 2) if c not in (o, far)]
            for wanted in (True, False):
                lone = (cell(o) == wanted) & (cell(far) == wanted)
                for c in others:
                    lone &= cell(c) != wanted
                pick = others[0] if wanted else o
                change[tuple(slice(v, n - 1 + v) for v, n in zip(pick, f.shape))] |= lone
        if not change.any():
            return f
        f[change] = np.maximum(np.abs(f[change]), 1e-3) * .05
    return f


def dense_mesh(field):
    """Points (grid units) and outward quads of the zero surface of field (positive inside)."""
    f = np.pad(field, 1, 'constant', constant_values=min(-1., float(field.min())))
    f = without_pinches(f)
    f = np.where(np.abs(f) < 1e-6, -1e-6, f)
    solid = f > 0
    shape = tuple(n - 1 for n in f.shape)
    total, hits = np.zeros(shape + (3,)), np.zeros(shape)
    crossings = []
    for axis in range(3):
        u, v = (axis + 1) % 3, (axis + 2) % 3
        lo, hi = [slice(None)] * 3, [slice(None)] * 3
        lo[axis], hi[axis] = slice(None, -1), slice(1, None)
        a, b = f[tuple(lo)], f[tuple(hi)]
        cross = np.nonzero((a > 0) != (b > 0))
        t = a[cross] / (a[cross] - b[cross])
        at = np.stack(cross, 1).astype(float)
        at[:, axis] += t
        cells = []
        for du, dv in ((0, 0), (1, 0), (1, 1), (0, 1)):
            c = [x.copy() for x in cross]
            c[u] = c[u] - du
            c[v] = c[v] - dv
            cells.append(c)
            np.add.at(hits, tuple(c), 1)
            np.add.at(total, tuple(c), at)
        crossings.append((cells, a[cross] > 0))
    used = hits > 0
    number = -np.ones(shape, int)
    number[used] = np.arange(int(used.sum()))
    points = total[used] / hits[used][:, None] - 1
    quads = []
    for cells, leaving in crossings:
        q = np.stack([number[tuple(c)] for c in cells], 1)
        quads.append(np.where(leaving[:, None], q, q[:, ::-1]))
    return largest_part(points, np.concatenate(quads))


def largest_part(points, faces):
    names = np.arange(len(points))
    while True:
        low = names[faces].min(axis=1)
        new = names.copy()
        np.minimum.at(new, faces.ravel(), np.repeat(low, faces.shape[1]))
        new = new[new]
        if (new == names).all():
            break
        names = new
    counts = np.bincount(names, minlength=len(points))
    keep = names == counts.argmax()
    index = np.cumsum(keep) - 1
    return points[keep], index[faces[keep[faces[:, 0]]]], len(np.unique(names))


def triangles_of(points, quads):
    a, b, c, d = [points[quads[:, k]] for k in range(4)]
    first = (dot(a - c, a - c) <= dot(b - d, b - d))[:, None]
    one = np.where(first, quads[:, [0, 1, 2]], quads[:, [0, 1, 3]])
    two = np.where(first, quads[:, [0, 2, 3]], quads[:, [1, 2, 3]])
    return np.concatenate([one, two])


def point_normals(points, faces):
    a = points[faces[:, 0]]
    if faces.shape[1] == 4:
        n = np.cross(points[faces[:, 2]] - a, points[faces[:, 3]] - points[faces[:, 1]])
    else:
        n = np.cross(points[faces[:, 1]] - a, points[faces[:, 2]] - a)
    return unit(gather(faces.ravel(), np.repeat(n, faces.shape[1], axis=0), len(points)))


def surface_area(points, triangles):
    a, b, c = [points[triangles[:, k]] for k in range(3)]
    n = np.cross(b - a, c - a)
    return .5 * np.sqrt(dot(n, n))


# ---- fields -------------------------------------------------------------------------------------------------------

def edges_of(triangles):
    e = np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]])
    e = e[e[:, 0] < e[:, 1]]
    return np.concatenate([e, e[:, ::-1]])


def frame(n):
    helper = np.where(np.abs(n[:, :1]) < .7, np.array([[1., 0, 0]]), np.array([[0., 1, 0]]))
    a = unit(np.cross(n, helper))
    return a, np.cross(n, a)


def curvature(points, normals, edges, rounds=3):
    """Principal directions and values from how the normals turn towards the neighbours."""
    n = normals
    for _ in range(rounds):
        n = unit(n + gather(edges[:, 0], n[edges[:, 1]], len(n)) / 4.)
    i, j = edges.T
    a, b = frame(n)
    d, turn = points[j] - points[i], n[j] - n[i]
    x, y = dot(d, a[i]), dot(d, b[i])
    p, q = dot(turn, a[i]), dot(turn, b[i])
    # least squares: [p q] = S [x y] with S symmetric (s11, s12, s22)
    size = len(points)
    xx, xy, yy = [np.bincount(i, v, size) for v in (x * x, x * y, y * y)]
    px, mid, qy = [np.bincount(i, v, size) for v in (p * x, p * y + q * x, q * y)]
    m = np.zeros((size, 3, 3))
    m[:, 0, 0], m[:, 0, 1], m[:, 1, 0], m[:, 1, 1] = xx, xy, xy, xx + yy
    m[:, 1, 2], m[:, 2, 1], m[:, 2, 2] = xy, xy, yy
    m += np.eye(3) * 1e-6 * (xx + yy + 1e-12)[:, None, None]
    s = np.linalg.solve(m, np.stack([px, mid, qy], 1)[:, :, None])[:, :, 0]
    angle = .5 * np.arctan2(2 * s[:, 1], s[:, 0] - s[:, 2])
    half = np.sqrt((s[:, 0] - s[:, 2]) ** 2 / 4 + s[:, 1] ** 2)
    middle = (s[:, 0] + s[:, 2]) / 2
    return unit(a * np.cos(angle)[:, None] + b * np.sin(angle)[:, None]), middle + half, middle - half


def sizes(points, edges, k1, k2, adaptivity):
    """Wanted edge length at every point, up to a common factor."""
    bend = np.maximum(np.abs(k1), np.abs(k2))
    for _ in range(4):
        bend = (bend + gather(edges[:, 0], bend[edges[:, 1]], len(bend)) / np.maximum(np.bincount(edges[:, 0], minlength=len(bend)), 1)) / 2
    middle = np.median(bend) + 1e-12
    size = np.clip((bend / middle) ** -.7, .4, 1.8) ** adaptivity
    far = np.sqrt(dot(points[edges[:, 0]] - points[edges[:, 1]], points[edges[:, 0]] - points[edges[:, 1]]))
    return size, far


def graded(size, edges, far, slope=.25):
    """No faster change along the surface than slope: neighbouring faces stay alike."""
    size = size.copy()
    for _ in range(60):
        new = size.copy()
        np.minimum.at(new, edges[:, 0], size[edges[:, 1]] + slope * far)
        if np.abs(new - size).max() < 1e-4:
            break
        size = new
    for _ in range(6):
        size = (size + gather(edges[:, 0], size[edges[:, 1]], len(size)) / np.maximum(np.bincount(edges[:, 0], minlength=len(size)), 1)) / 2
    return size


class Level(object):
    pass


def levels(points, normals, edges, area, size, guide, pull, smallest=60):
    """The mesh and ever coarser versions of it, each made by joining pairs of neighbours."""
    random = np.random.RandomState(1)
    first = Level()
    first.p, first.n, first.e, first.w, first.area = points, normals, edges, np.ones(len(edges)), area
    first.size, first.guide, first.pull, first.up = size, guide, pull, None
    out = [first]
    while len(out[-1].p) > smallest and len(out) < 20:
        here = out[-1]
        count = len(here.p)
        i, j = here.e.T
        score = dot(here.n[i], here.n[j]) * np.minimum(here.area[i], here.area[j]) / np.maximum(here.area[i], here.area[j])
        partner = -np.ones(count, int)
        rank = score + 1e-3 * random.rand(len(i))
        rank = np.where(i < j, rank, 0)
        both = i < j
        i, j, rank = i[both], j[both], rank[both]
        for _ in range(6):               # an edge is taken when it is the best one at both of its ends
            free = (partner[i] < 0) & (partner[j] < 0) & (dot(here.n[i], here.n[j]) > 0)
            i, j, rank = i[free], j[free], rank[free]
            if not len(i):
                break
            best = np.full(count, -np.inf)
            np.maximum.at(best, i, rank)
            np.maximum.at(best, j, rank)
            take = (rank == best[i]) & (rank == best[j])
            partner[i[take]], partner[j[take]] = j[take], i[take]
        alone = partner < 0
        leader = np.where(alone, np.arange(count), np.minimum(np.arange(count), partner))
        names = np.cumsum(leader == np.arange(count)) - 1
        up = names[leader]
        size_up = int(names[-1]) + 1
        if size_up > .95 * count:
            break
        new = Level()
        weight = here.area
        new.area = np.bincount(up, weight, size_up)
        mean = lambda v: gather(up, v * weight[:, None], size_up) / new.area[:, None]
        new.p, new.n = mean(here.p), unit(gather(up, here.n * weight[:, None], size_up))
        new.size, new.pull = np.bincount(up, here.size * weight, size_up) / new.area, np.bincount(up, here.pull * weight, size_up) / new.area
        strong = np.full(size_up, -np.inf)
        np.maximum.at(strong, up, here.pull)
        new.guide = np.zeros((size_up, 3))
        at = here.pull == strong[up]
        new.guide[up[at]] = here.guide[at]
        new.guide = unit(new.guide - new.n * dot(new.guide, new.n)[:, None])
        a, b = up[here.e[:, 0]], up[here.e[:, 1]]
        keys = pair_keys(a, b, size_up)
        found, back = np.unique(keys[a != b], return_inverse=True)
        new.e = np.stack([found // size_up, found % size_up], 1)
        new.w = np.bincount(back, here.w[a != b], len(found))
        new.up = None
        here.up = up
        out.append(new)
    return out


def matched(o, n, other, m):
    """The turn of the cross (other, normal m) that fits the cross (o, normal n) best: direction of its first arm."""
    second = np.cross(m, other)
    a, b = dot(o, other), dot(o, second)
    first = np.abs(a) >= np.abs(b)
    return np.where(first[:, None], other * np.sign(a + 1e-30)[:, None], second * np.sign(b + 1e-30)[:, None])


def directions(chain, sweeps=12):
    random = np.random.RandomState(2)
    o = None
    for level in reversed(chain):
        if o is None:
            o = np.where((level.pull > 0)[:, None], level.guide, frame(level.n)[0])
        else:
            o = o[level.up]
        flat = lambda v: unit(v - level.n * dot(v, level.n)[:, None])
        o = flat(o)
        i, j = level.e.T
        pull = level.pull * np.bincount(i, level.w, len(o))
        for turn in range(sweeps):
            total = gather(i, matched(o[i], level.n[i], o[j], level.n[j]) * level.w[:, None], len(o))
            total += matched(o, level.n, level.guide, level.n) * pull[:, None]
            new = flat(total + 1e-9 * o)
            some = random.rand(len(o)) < .6
            o = np.where(some[:, None], new, o)
    return o


def lattice_round(p, o, t, size, target):
    """The lattice point of (p, o, t, size) nearest to target."""
    d = target - p
    return p + o * (np.round(dot(d, o) / size) * size)[:, None] + t * (np.round(dot(d, t) / size) * size)[:, None]


def lattices(chain, crosses, sweeps=12):
    """crosses: one array of directions per level."""
    random = np.random.RandomState(3)
    q = None
    for level, o in reversed(list(zip(chain, crosses))):
        t = np.cross(level.n, o)
        q = level.p.copy() if q is None else q[level.up]
        i, j = level.e.T
        for turn in range(sweeps):
            q = q - level.n * dot(q - level.p, level.n)[:, None]
            middle = (level.p[i] + level.p[j]) / 2
            theirs = lattice_round(q[j], o[j], t[j], level.size[j], middle)
            mine = lattice_round(q[i], o[i], t[i], level.size[i], middle)
            d = theirs - mine
            size = level.size[i]
            x, y = dot(d, o[i]) / size, dot(d, t[i]) / size
            x, y = (x - np.round(x)) * size, (y - np.round(y)) * size
            total = np.bincount(i, level.w, len(q))
            step = np.stack([np.bincount(i, level.w * v, len(q)) for v in (x, y)], 1) / np.maximum(total, 1e-12)[:, None]
            some = (random.rand(len(q)) < .6)[:, None]
            q = np.where(some, q + o * step[:, :1] + t * step[:, 1:], q)
            q = lattice_round(q, o, t, level.size, level.p)
    return q


def crosses_per_level(chain, o):
    """Directions of the finest level carried up to the coarser ones."""
    out = [o]
    for level, above in zip(chain, chain[1:]):
        lead = np.zeros((len(above.p), 3))
        lead[level.up] = out[-1]
        total = lead.copy()
        total += gather(level.up, matched(lead[level.up], above.n[level.up], out[-1], level.n), len(above.p))
        out.append(unit(total - above.n * dot(total, above.n)[:, None]))
    return out


def offsets(points, normals, o, q, size, edges):
    """How many grid steps apart the lattice points of both ends of an edge lie: absolute (steps, steps)."""
    t = np.cross(normals, o)
    i, j = edges.T
    middle = (points[i] + points[j]) / 2
    base, corner = [], []
    for k in (i, j):
        d = middle - q[k]
        cell = np.stack([np.floor(dot(d, o[k]) / size[k]), np.floor(dot(d, t[k]) / size[k])], 1)
        base.append(cell)
        corner.append([q[k] + o[k] * ((cell[:, 0] + c[0]) * size[k])[:, None] + t[k] * ((cell[:, 1] + c[1]) * size[k])[:, None] for c in CORNERS])
    best, steps = np.full(len(i), np.inf), np.zeros((len(i), 2))
    # the second frame counted in the first one's directions
    oj = matched(o[i], normals[i], o[j], normals[j])
    tj = np.cross(normals[j], oj)
    for a, ca in enumerate(CORNERS):
        for b, cb in enumerate(CORNERS):
            d = corner[0][a] - corner[1][b]
            gap = dot(d, d)
            better = gap < best
            cj = base[1] + cb
            v = o[j] * cj[:, :1] + t[j] * cj[:, 1:]
            there = np.stack([dot(v, oj), dot(v, tj)], 1)
            found = np.round(base[0] + ca - there)
            steps = np.where(better[:, None], found, steps)
            best = np.where(better, gap, best)
    return np.abs(steps).astype(int)


# ---- extraction ---------------------------------------------------------------------------------------------------

class Net(object):
    """A closed net of half edges.  Joining the ends of an edge and dropping an edge between two different faces both keep
    it closed and keep its number of handles."""

    def __init__(self, triangles, count):
        n = len(triangles)
        self.start = [int(v) for v in triangles.ravel()]
        half = np.arange(3 * n)
        self.after = (half - half % 3 + (half + 1) % 3).tolist()
        self.before = (half - half % 3 + (half + 2) % 3).tolist()
        self.face_of = (half // 3).tolist()
        a, b = triangles.ravel(), triangles[:, [1, 2, 0]].ravel()
        ahead, back = pair_keys(a, b, count), pair_keys(b, a, count)
        one, two = np.argsort(ahead), np.argsort(back)
        if (ahead[one] != back[two]).any() or len(np.unique(ahead)) != len(a):
            raise ValueError('the dense mesh is not closed')
        twin = np.empty(3 * n, int)
        twin[one] = two
        self.twin = twin.tolist()
        self.alive = [True] * (3 * n)
        self.point_up, self.face_up = list(range(count)), list(range(n))

    @staticmethod
    def root(up, i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    def point(self, h):
        return self.root(self.point_up, self.start[h])

    def face(self, h):
        return self.root(self.face_up, self.face_of[h])

    def link(self, a, b):
        self.after[a], self.before[b] = b, a

    def join(self, h):
        """Shrinks the edge of h to one point; its ends must differ."""
        t = self.twin[h]
        for e in (h, t):
            a, b = self.before[e], self.after[e]
            self.link(a, b)
        # an edge that led to a dead end
        a, b = self.point(h), self.point(t)
        self.point_up[max(a, b)] = min(a, b)
        self.alive[h] = self.alive[t] = False

    def drop(self, h):
        """Takes the edge of h away; the faces on its sides must differ."""
        t = self.twin[h]
        ha, hb, ta, tb = self.before[h], self.after[h], self.before[t], self.after[t]
        a, b = self.face(h), self.face(t)
        if ha == h:                      # a face of this edge alone
            self.link(ta, tb)
        elif ta == t:
            self.link(ha, hb)
        else:
            self.link(ha, tb)
            self.link(ta, hb)
        self.face_up[max(a, b)] = min(a, b)
        self.alive[h] = self.alive[t] = False

    def ring(self, h):
        out, at = [h], self.after[h]
        while at != h:
            out.append(at)
            at = self.after[at]
        return out

    def around(self, h):
        """Half edges that start at the point of h."""
        out, at = [h], self.after[self.twin[h]]
        while at != h:
            out.append(at)
            at = self.after[self.twin[at]]
        return out


def extract(triangles, count, steps_of):
    """Polygons (lists of (cluster, number of the edge that follows)), cluster of every point.  steps_of: {(low, high): grid steps}."""
    net = Net(triangles, count)
    halves = [h for h in range(len(net.start)) if h < net.twin[h]]
    kind = {}
    for h in halves:
        a, b = net.start[h], net.start[net.twin[h]]
        kind[h] = steps_of[(a, b) if a < b else (b, a)]
    for h in halves:
        if kind[h] == (0, 0) and net.point(h) != net.point(net.twin[h]):
            net.join(h)

    def sides(h):
        return net.face(h) != net.face(net.twin[h])

    def drop_doubles():
        """Loops, and edges that lie side by side."""
        changed = True
        while changed:
            changed = False
            for h in halves:
                if not net.alive[h]:
                    continue
                t = net.twin[h]
                loop = net.point(h) == net.point(t)
                pair = net.after[net.after[h]] == h or net.after[net.after[t]] == t
                if (loop or pair) and sides(h):
                    net.drop(h)
                    changed = True
    drop_doubles()
    # diagonals: first those that make a quad of two triangles, then the others
    long_ones = [h for h in halves if net.alive[h] and sum(kind[h]) != 1]
    for limit in (4, 5, MAX_POLYGON):
        for h in sorted(long_ones, key=lambda x: -sum(kind[x])):
            if net.alive[h] and sides(h) and len(net.ring(h)) + len(net.ring(net.twin[h])) - 2 <= limit:
                net.drop(h)
    # points in the middle of an edge or at a dead end
    for _ in range(4):
        changed = False
        for h in halves:
            for e in (h, net.twin[h]):
                # also an edge with the same face on both sides: cutting that face would use the edge twice
                if net.alive[e] and net.point(e) != net.point(net.twin[e]) and (len(net.around(e)) <= 2 or not sides(e)):
                    net.join(e)
                    changed = True
        drop_doubles()
        # two triangles side by side
        for h in halves:
            if net.alive[h] and sides(h) and len(net.ring(h)) == 3 and len(net.ring(net.twin[h])) == 3 and \
                    len(net.around(h)) > 3 and len(net.around(net.twin[h])) > 3:
                net.drop(h)
                changed = True
        if not changed:
            break
    done, polygons = set(), []
    for h in range(len(net.start)):
        if net.alive[h] and h not in done:
            ring = net.ring(h)
            done.update(ring)
            polygons.append([(net.point(e), min(e, net.twin[e])) for e in ring])
    return polygons, [net.root(net.point_up, i) for i in range(count)]


# ---- quads --------------------------------------------------------------------------------------------------------

def quads_of(polygons, places):
    """Cuts every polygon at its middle and the middles of its edges.  Two points may be joined by more than one edge, so an
    edge goes by its number."""
    points, middles, quads = [p for p in places], {}, []
    for ring in polygons:
        ids = []
        for (a, key), (b, _) in zip(ring, ring[1:] + ring[:1]):
            if key not in middles:
                middles[key] = len(points)
                points.append((places[a] + places[b]) / 2)
            ids.append(middles[key])
        center = len(points)
        points.append(sum(places[a] for a, _ in ring) / float(len(ring)))
        for k, (a, _) in enumerate(ring):
            quads.append((a, ids[k], center, ids[k - 1]))
    return np.array(points), np.array(quads, int)


def sample(field, at):
    """Value of the grid at points (grid units), linear between the corners."""
    limit = np.array(field.shape) - 1.001
    at = np.clip(at, 0, limit)
    low = at.astype(int)
    part = at - low
    out = np.zeros(len(at))
    for corner in np.ndindex(2, 2, 2):
        weight = np.prod(np.where(np.array(corner) == 1, part, 1 - part), axis=1)
        out += weight * field[tuple((low + np.array(corner)).T)]
    return out


def gradient(field, at, step=.5):
    return np.stack([sample(field, at + np.eye(3)[k] * step) - sample(field, at - np.eye(3)[k] * step) for k in range(3)], 1) / (2 * step)


def on_surface(field, points, rounds=3, most=1.):
    for _ in range(rounds):
        g = gradient(field, points)
        move = -(sample(field, points) / np.maximum(dot(g, g), .05))[:, None] * g
        size = np.sqrt(dot(move, move))
        points = points + move * np.minimum(1, most / np.maximum(size, 1e-9))[:, None]
    return points


def refine(field, points, quads, rounds=20):
    e = np.concatenate([quads[:, [k, (k + 1) % 4]] for k in range(4)])
    e = np.concatenate([e, e[:, ::-1]])
    number = np.maximum(np.bincount(e[:, 0], minlength=len(points)), 1)[:, None]
    for turn in range(rounds):
        n = point_normals(points, quads)
        pull = gather(e[:, 0], points[e[:, 1]], len(points)) / number - points
        points = points + .5 * (pull - n * dot(pull, n)[:, None])
        points = on_surface(field, points, 1)
    return on_surface(field, points, 3)


def remesh(field, target, adaptivity=.5, finer=None):
    """All-quad mesh of the zero surface of field with about target faces; returns points (grid units), quads, facts.

    finer(points, normals): a factor below 1 for the edges where more faces are wanted than the form asks for."""
    points, faces, parts = dense_mesh(field)
    triangles = triangles_of(points, faces)
    normals = point_normals(points, triangles)
    edges = edges_of(triangles)
    guide, k1, k2 = curvature(points, normals, edges)
    # pull towards the principal directions where the surface is round one way and flat the other, as on a limb
    split = np.abs(k1 - k2) / (np.abs(k1) + np.abs(k2) + 1e-6)
    pull = np.where(split > .4, split, 0) * .25
    area = surface_area(points, triangles)
    share = gather(triangles.ravel(), np.repeat(area / 3, 3), len(points))
    wish, far = sizes(points, edges, k1, k2, adaptivity)
    if finer:
        wish = wish * finer(points, normals)
    shape = levels(points, normals, edges, share, wish, guide, pull)
    o = directions(shape)
    crosses = crosses_per_level(shape, o)
    factor, result = math.sqrt((share / wish ** 2).sum() / (target / 4.)), None
    for attempt in range(3):
        size = graded(wish * factor, edges, far)
        size *= math.sqrt((share / size ** 2).sum() / (share / (wish * factor) ** 2).sum()) if attempt == 0 else 1
        for level, above in zip([None] + shape, shape):
            above.size = size if level is None else np.bincount(level.up, level.size * level.area, len(above.p)) / above.area
        q = lattices(shape, crosses)
        single = edges[edges[:, 0] < edges[:, 1]]
        steps = offsets(points, normals, o, q, size, single)
        polygons, cluster = extract(triangles, len(points), dict(zip(map(tuple, single.tolist()), map(tuple, steps.tolist()))))
        names, back = np.unique(np.array(cluster), return_inverse=True)
        count = np.bincount(back).astype(float)
        places = gather(back, q, len(names)) / count[:, None]
        index = dict(zip(names.tolist(), range(len(names))))
        rings = [[(index[v], e) for v, e in ring] for ring in polygons]
        found = sum(len(r) for r in rings)
        if result is None or abs(found - target) < abs(result[0] - target):
            result = (found, rings, places)
        if abs(found - target) < .06 * target:
            break
        factor *= math.sqrt(found / float(target))
    found, rings, places = result
    used = np.unique([v for r in rings for v, _ in r])
    renumber = -np.ones(len(places), int)
    renumber[used] = np.arange(len(used))
    out, quads = quads_of([[(int(renumber[v]), e) for v, e in r] for r in rings], places[used])
    out = refine(field, out, quads)
    facts = {'dense_points': len(points), 'parts_dropped': parts - 1, 'polygons': np.bincount([len(r) for r in rings]).tolist()}
    return out, quads, facts


def quality(points, quads):
    """Checks for the report: closed, handles, shape of the faces, share of regular points."""
    a, b = quads.ravel(), quads[:, [1, 2, 3, 0]].ravel()
    n = len(points)
    keys, back = np.sort(pair_keys(a, b, n)), np.sort(pair_keys(b, a, n))
    closed = bool((keys == back).all() and len(np.unique(keys)) == len(keys))
    corners = points[quads]
    ahead = unit(np.roll(corners, -1, 1) - corners)
    behind = unit(np.roll(corners, 1, 1) - corners)
    angle = np.degrees(np.arccos(np.clip(dot(ahead, behind), -1, 1)))
    normals = point_normals(points, quads)
    face = np.cross(corners[:, 2] - corners[:, 0], corners[:, 3] - corners[:, 1])
    turned = int((dot(face, normals[quads].mean(axis=1)) <= 0).sum())
    edge = np.sqrt(dot(np.roll(corners, -1, 1) - corners, np.roll(corners, -1, 1) - corners))
    valence = np.bincount(quads.ravel(), minlength=n)
    return {'closed': closed, 'handles': int(1 - (n - len(a) // 2 + len(quads)) // 2), 'turned_faces': turned,
            'regular_points': float((valence == 4).mean()), 'corner_angle_p5': float(np.percentile(angle, 5)),
            'corner_angle_p95': float(np.percentile(angle, 95)), 'edge_min': float(np.percentile(edge, 2)),
            'edge_max': float(np.percentile(edge, 98))}
