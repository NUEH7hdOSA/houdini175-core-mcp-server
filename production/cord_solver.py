"""Cords, ribbons and braids that swing: thin elastic rods against a moving body and against each other.  No Houdini, no numpy.

A cord is solved at the places of its bones, so what is solved is exactly what the skinned model shows.  In every short step
  - the bends of a cord are pulled towards those at rest, all together (one system with five diagonals),
  - all lengths of a cord are restored together (one tridiagonal system, so a cord does not get longer however few steps are made),
  - the places of the cord and the middles between them stay outside the body, with friction,
  - segments of different cords stay apart.
The turn of a cord about its own line is carried from the root without twisting, which is where a rod with a free end rests; a cord
held at both ends spreads what is left evenly.  Python 3 (parent).
"""
import math

GRAVITY = 9.81
FASTEST = 25.       # m/s: nothing on a figure swings faster, so more than this is a fault of the input
ROOM = .03          # m beyond the clearance in which the body is looked for


def turn_between(a, b):
    """The shortest turn (x, y, z, w) that takes unit vector a to b."""
    w = 1. + a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    if w < 1e-6:                                                    # opposite: any axis across a
        x, y, z = (0., -a[2], a[1]) if abs(a[0]) < .7 else (-a[2], 0., a[0])
        w = 0.
    else:
        x, y, z = a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]
    size = math.sqrt(x * x + y * y + z * z + w * w)
    return x / size, y / size, z / size, w / size


def times(p, q):
    """The turn q followed by p."""
    a, b, c, d = p
    x, y, z, w = q
    return d * x + a * w + b * z - c * y, d * y - a * z + b * w + c * x, d * z + a * y - b * x + c * w, d * w - a * x - b * y - c * z


def turned(q, v):
    x, y, z, w = q
    a, b, c = v
    k, m, n = 2. * (y * c - z * b), 2. * (z * a - x * c), 2. * (x * b - y * a)
    return a + w * k + y * n - z * m, b + w * m + z * k - x * n, c + w * n + x * m - y * k


def between(p, q, t):
    """From turn p to q, the short way."""
    s = 1. if p[0] * q[0] + p[1] * q[1] + p[2] * q[2] + p[3] * q[3] >= 0. else -1.
    mixed = [(1. - t) * a + t * s * b for a, b in zip(p, q)]
    size = math.sqrt(sum(v * v for v in mixed)) or 1.
    return tuple(v / size for v in mixed)


class Cord(object):
    """points: places at rest from the root on; radius: one per place; stiffness (m): a level piece this long sags by an eighth of
    its length at its free end, whatever the cord weighs; both: the last place is held as well; sides: of a flat ribbon, the way from the middle to its edge at every place;
        extra: things that hang on it, (segment, share along it, which may be over 1, radius)."""

    def __init__(self, points, radius, stiffness=.06, both=False, sides=None, extra=()):
        self.count = n = len(points)
        self.rest = [tuple(map(float, p)) for p in points]
        self.X, self.Y, self.Z = ([p[k] for p in self.rest] for k in range(3))
        self.U, self.V, self.W = [0.] * n, [0.] * n, [0.] * n
        self.length = [math.dist(a, b) for a, b in zip(self.rest, self.rest[1:])]
        if min(self.length) < 1e-6:
            raise ValueError('two places of a cord are the same')
        self.along = [tuple((q - p) / l for p, q in zip(a, b)) for a, b, l in zip(self.rest, self.rest[1:], self.length)]
        near = [0.] + self.length + [0.]
        self.inverse = [2. / (near[k] + near[k + 1]) for k in range(n)]      # 1 / mass, for 1 kg/m: the weight itself does not matter
        self.inverse[0] = 0.
        self.both = both
        if both:
            self.inverse[-1] = 0.
        self.radius = list(radius)
        self.soft = [l ** 3 / (GRAVITY * max(stiffness, 1e-4) ** 3) for l in self.length]
        self.soft[0] /= 2                                            # between the held root and the middle of the first segment is half a length
        # bending: the change of direction from one segment to the next, as a sum of places, against that at rest
        self.springs, self.bends = [(0, (-1., 1.))], [tuple(self.length[0] * v for v in self.along[0])]
        for k in range(1, n - 1):
            s = self.length[k] / self.length[k - 1]
            self.springs.append((k - 1, (s, -1. - s, 1.)))
            self.bends.append(tuple(self.length[k] * (a - b) for a, b in zip(self.along[k], self.along[k - 1])))
        self.curved = any(max(map(abs, b)) > 1e-6 for b in self.bends[1:])
        self.factors = None
        # looked up against the body: (first place, second place, share of the second, clearance)
        self.samples = []
        for k in range(1, n):
            self.samples.append((k - 1, k, .5, (self.radius[k - 1] + self.radius[k]) / 2))
            if self.inverse[k]:
                self.samples.append((k - 1, k, 1., self.radius[k]))
        self.samples += [(k, k + 1, float(s), r) for k, s, r in extra]
        self.planes = [None] * len(self.samples)
        self.sides, self.edges = sides, [0.] * len(self.samples)        # edges: how much farther than the middle an edge reaches towards the body

    def frames(self, root):
        """The turn of every segment against its rest, carried from the root (a turn too)."""
        out, q = [], root
        for k, d in enumerate(self.along):
            x, y, z = self.X[k + 1] - self.X[k], self.Y[k + 1] - self.Y[k], self.Z[k + 1] - self.Z[k]
            size = math.sqrt(x * x + y * y + z * z) or 1.
            q = times(turn_between(turned(q, d), (x / size, y / size, z / size)), q)
            out.append(q)
        return out

    def _factor(self, h2):
        """The bending of a whole cord in one step: (mass + h2 * bending) is a matrix with five diagonals that only the step changes."""
        n, inverse = self.count, self.inverse
        rows = [{} for _ in range(n)]
        for k in range(n):
            rows[k][k] = 1. / inverse[k] if inverse[k] else 1e12
        for k, (first, shares) in enumerate(self.springs):
            for i, a in enumerate(shares):
                for j, b in enumerate(shares[:i + 1]):
                    rows[first + i][first + j] = rows[first + i].get(first + j, 0.) + h2 / self.soft[k] * a * b
        one, two, size = [0.] * n, [0.] * n, [0.] * n            # L D L^T with two diagonals below
        for k in range(n):
            two[k] = rows[k].get(k - 2, 0.) / size[k - 2] if k > 1 else 0.
            one[k] = (rows[k].get(k - 1, 0.) - (two[k] * size[k - 2] * one[k - 1] if k > 1 else 0.)) / size[k - 1] if k else 0.
            size[k] = rows[k][k] - (one[k] ** 2 * size[k - 1] if k else 0.) - (two[k] ** 2 * size[k - 2] if k > 1 else 0.)
        return h2, one, two, size

    def bend(self, root, h2):
        if self.factors is None or self.factors[0] != h2:
            self.factors = self._factor(h2)
        _, one, two, size = self.factors
        turns = self.frames(root) if self.curved else ()
        wanted = [turned(root, self.bends[0])] + [turned(turns[k - 1], b) if self.curved else b for k, b in enumerate(self.bends) if k]
        n = self.count
        for axis, P in enumerate((self.X, self.Y, self.Z)):
            pull = [0.] * n                                       # solved for the change: held places stay to the last digit
            for k, (first, shares) in enumerate(self.springs):
                f = wanted[k][axis]
                for i, a in enumerate(shares):
                    f -= a * P[first + i]
                f *= h2 / self.soft[k]
                for i, a in enumerate(shares):
                    pull[first + i] += a * f
            a = b = 0.
            for k in range(n):
                c = pull[k] - one[k] * b - two[k] * a
                pull[k] = c
                a, b = b, c
            a = b = 0.
            for k in range(n - 1, -1, -1):
                c = pull[k] / size[k]
                if k + 1 < n:
                    c -= one[k + 1] * a
                    if k + 2 < n:
                        c -= two[k + 2] * b
                pull[k] = c
                a, b = c, a
                P[k] += c

    def stretch(self):
        """All lengths at once: (J W J^T) s = excess, which is tridiagonal along a cord."""
        X, Y, Z, inverse, length = self.X, self.Y, self.Z, self.inverse, self.length
        ways, upper, right = [], [], []
        px = py = pz = above = given = 0.
        for k, l in enumerate(length):
            x, y, z = X[k + 1] - X[k], Y[k + 1] - Y[k], Z[k + 1] - Z[k]
            size = math.sqrt(x * x + y * y + z * z) or 1.
            x, y, z = x / size, y / size, z / size
            bent = x * px + y * py + z * pz
            beside = -inverse[k] * bent                                       # shared with the segment before
            pivot = inverse[k] + inverse[k + 1] + 1e-9 - beside * above * bent
            given = (size - l - beside * given) / pivot
            right.append(given)
            above = -inverse[k + 1] / pivot
            ways.append((x, y, z))
            upper.append(above)
            px, py, pz = x, y, z
        s = 0.
        for k in range(len(length) - 1, -1, -1):
            x, y, z = ways[k]
            if k + 1 < len(ways):
                a, b, c = ways[k + 1]
                s = right[k] - upper[k] * (x * a + y * b + z * c) * s
            else:
                s = right[k]
            a, b = inverse[k] * s, inverse[k + 1] * s
            X[k] += a * x
            Y[k] += a * y
            Z[k] += a * z
            X[k + 1] -= b * x
            Y[k + 1] -= b * y
            Z[k + 1] -= b * z


def _push(cord, k, m, s, x, y, z):
    """Move the point at share s from place k to place m by this much."""
    X, Y, Z = cord.X, cord.Y, cord.Z
    a, b = cord.inverse[k] * (1. - s), cord.inverse[m] * s
    f = a * (1. - s) + b * s
    if f:
        for n, w in ((k, a / f), (m, b / f)):
            X[n] += w * x
            Y[n] += w * y
            Z[n] += w * z


def _nearest(p, q, r, s):
    """The shares along p-q and r-s at which the two segments are nearest."""
    ux, uy, uz, vx, vy, vz = q[0] - p[0], q[1] - p[1], q[2] - p[2], s[0] - r[0], s[1] - r[1], s[2] - r[2]
    wx, wy, wz = p[0] - r[0], p[1] - r[1], p[2] - r[2]
    a, b, c = ux * ux + uy * uy + uz * uz, ux * vx + uy * vy + uz * vz, vx * vx + vy * vy + vz * vz
    d, e = ux * wx + uy * wy + uz * wz, vx * wx + vy * wy + vz * wz
    size = a * c - b * b
    t = min(1., max(0., (b * e - c * d) / size)) if size > 1e-9 * a * c else .5
    f = (b * t + e) / c
    if f < 0.:
        return min(1., max(0., -d / a)), 0.
    if f > 1.:
        return min(1., max(0., (b - d) / a)), 1.
    return t, f


def gap(one, k, other, m):
    """(distance of the lines of two segments, shares, way from other to one)"""
    p, q = (one.X[k], one.Y[k], one.Z[k]), (one.X[k + 1], one.Y[k + 1], one.Z[k + 1])
    r, s = (other.X[m], other.Y[m], other.Z[m]), (other.X[m + 1], other.Y[m + 1], other.Z[m + 1])
    t, f = _nearest(p, q, r, s)
    way = [p[n] + t * (q[n] - p[n]) - r[n] - f * (s[n] - r[n]) for n in range(3)]
    return math.sqrt(way[0] * way[0] + way[1] * way[1] + way[2] * way[2]), t, f, way


class World(object):
    """Cords, the body they must stay outside of, and time.  body is None or an object with
    place(t, boxes) (the body at a time, wanted only in these boxes; t None: at rest, boxes None: all of it), speed(t) (m/s its fastest skin moves) and nearest(p, reach) -> (place on the skin, way out, how far out; negative inside, face, ...) or None and
        held(what nearest gave, t, dt) -> (place at t, its way until t + dt, way out)."""

    def __init__(self, cords, roots, body=None, gravity=GRAVITY, damping=1.5, friction=.3, clearance=.001, together=True):
        """roots(t) -> [(place, turn, end place or None)] for every cord"""
        self.cords, self.roots, self.body = cords, roots, body
        self.gravity, self.damping, self.friction, self.clearance = gravity, damping, friction, clearance
        self.rest_gap, self.pairs = {}, {}
        if together:
            for i, one in enumerate(cords):
                for j in range(i + 1, len(cords)):
                    other = cords[j]
                    self.pairs[i, j] = []
                    for k in range(len(one.length)):
                        for m in range(len(other.length)):
                            self.pairs[i, j].append((k, m))
                            wide = max(one.radius[k:k + 2]) + max(other.radius[m:m + 2])
                            self.rest_gap[i, k, j, m] = min(wide, gap(one, k, other, m)[0])    # what is modelled touching may go on touching
        self.near, self.skipped = [], set()
        if body:                                       # a middle line inside the body at rest (a hair root) is not pushed out
            body.place(None, None)
            for i, cord in enumerate(cords):
                for n, (k, m, s, _) in enumerate(cord.samples):
                    got = body.nearest(self._at(cord, k, m, s), max(cord.radius) + ROOM)
                    if got and got[2] < 0.:
                        self.skipped.add((i, n))
        self.touched = [0] * len(cords)

    @staticmethod
    def _at(cord, k, m, s):
        return tuple(row[k] + s * (row[m] - row[k]) for row in (cord.X, cord.Y, cord.Z))

    def look(self, t, dt):
        """Find what each cord may touch until t + dt: a plane that moves with the skin, and the segments of other cords."""
        if self.body:
            fastest, boxes, skin = [], [], self.body.speed(t) * dt         # the skin may come this much nearer
            for cord in self.cords:
                fast = max(abs(v) for row in (cord.U, cord.V, cord.W) for v in row)
                wide = max(r for _, _, _, r in cord.samples) + max(cord.length) + ROOM + 2 * fast * dt + skin
                fastest.append(fast)
                boxes.append(([min(row) - wide for row in (cord.X, cord.Y, cord.Z)], [max(row) + wide for row in (cord.X, cord.Y, cord.Z)]))
            self.body.place(t, boxes)               # now, while each place is still on its own side of a limb that comes along
            turns = self.roots(t)
            for i, (cord, fast) in enumerate(zip(self.cords, fastest)):
                flat = cord.sides and cord.frames(turns[i][1])
                for n, (k, m, s, radius) in enumerate(cord.samples):
                    if (i, n) in self.skipped:
                        continue
                    p = self._at(cord, k, m, s)
                    got = self.body.nearest(p, radius + ROOM + 2 * fast * dt + skin)
                    cord.planes[n] = None if got is None else self.body.held(got, t, dt)
                    if flat and got:
                        side = turned(flat[k], cord.sides[m])
                        cord.edges[n] = abs(sum(a * b for a, b in zip(side, got[1])))
        self.near = []
        room = [([min(row) - max(c.radius) - ROOM / 2 for row in (c.X, c.Y, c.Z)], [max(row) + max(c.radius) + ROOM / 2 for row in (c.X, c.Y, c.Z)]) for c in self.cords]
        for (i, j), pairs in self.pairs.items():
            (a, b), (c, d) = room[i], room[j]
            if a[0] > d[0] or c[0] > b[0] or a[1] > d[1] or c[1] > b[1] or a[2] > d[2] or c[2] > b[2]:
                continue
            one, other = self.cords[i], self.cords[j]
            ends = [(other.X[m] + other.X[m + 1], other.Y[m] + other.Y[m + 1], other.Z[m] + other.Z[m + 1], other.length[m]) for m in range(len(other.length))]
            for k, m in pairs:
                u, v, w, l = ends[m]
                wide = self.rest_gap[i, k, j, m]
                x, y, z = one.X[k] + one.X[k + 1] - u, one.Y[k] + one.Y[k + 1] - v, one.Z[k] + one.Z[k + 1] - w
                reach = 2 * (wide + ROOM) + one.length[k] + l
                if x * x + y * y + z * z < reach * reach:
                    self.near.append((one, k, other, m, wide))

    def run(self, start, end, looks, steps):
        """From one time to another, with so many looks around and so many short steps in each."""
        dt = self.span = (end - start) / looks
        for n in range(looks):
            t = start + n * dt
            self.look(t, dt)
            for k in range(steps):
                self.step(t + dt * (k + 1) / steps, dt / steps, (k + 1.) / steps)

    def step(self, t, h, share):
        keep, fall, most = max(0., 1. - self.damping * h), self.gravity * h, FASTEST
        old = []
        for cord, (place, turn, end) in zip(self.cords, self.roots(t)):
            X, Y, Z, U, V, W = cord.X, cord.Y, cord.Z, cord.U, cord.V, cord.W
            old.append((X[:], Y[:], Z[:]))
            for k in range(1, cord.count):
                X[k] += h * U[k] * keep
                Y[k] += h * (V[k] * keep - fall)
                Z[k] += h * W[k] * keep
            X[0], Y[0], Z[0] = place
            if cord.both:
                X[-1], Y[-1], Z[-1] = end
            cord.bend(turn, h * h)
            cord.stretch()
        for one, k, other, m, wide in self.near:
            far, a, b, way = gap(one, k, other, m)
            if far >= wide or far < 1e-9:
                continue
            shares = ((one, k, 1. - a), (one, k + 1, a), (other, m, b - 1.), (other, m + 1, -b))
            total = sum(c.inverse[n] * s * s for c, n, s in shares)
            if total:
                f = (wide - far) / far / total
                for c, n, s in shares:
                    g = f * c.inverse[n] * s
                    c.X[n] += g * way[0]
                    c.Y[n] += g * way[1]
                    c.Z[n] += g * way[2]
        for i, cord in enumerate(self.cords):
            X, Y, Z = cord.X, cord.Y, cord.Z
            before, hit = old[i], False
            if self.body:
                for (k, m, s, radius), plane, edge in zip(cord.samples, cord.planes, cord.edges):
                    if plane is None:
                        continue
                    (qx, qy, qz), (ux, uy, uz), (nx, ny, nz) = plane          # skin at the start, its way during this look, the way out
                    r = 1. - s
                    x, y, z = r * X[k] + s * X[m], r * Y[k] + s * Y[m], r * Z[k] + s * Z[m]
                    deep = radius + edge + self.clearance - ((x - qx - share * ux) * nx + (y - qy - share * uy) * ny + (z - qz - share * uz) * nz)
                    if deep <= 0.:
                        continue
                    hit = True
                    A, B, C = before
                    a, b, c = x - r * A[k] - s * A[m], y - r * B[k] - s * B[m], z - r * C[k] - s * C[m]
                    f = h / self.span
                    a, b, c = a - f * ux, b - f * uy, c - f * uz               # against the skin, which moves too
                    d = a * nx + b * ny + c * nz
                    a, b, c = a - d * nx, b - d * ny, c - d * nz
                    slid = math.sqrt(a * a + b * b + c * c)
                    held = min(1., self.friction * deep / slid) if slid > 1e-12 else 0.
                    _push(cord, k, m, s, deep * nx - held * a, deep * ny - held * b, deep * nz - held * c)
            self.touched[i] += hit
            U, V, W = cord.U, cord.V, cord.W
            A, B, C = before
            for k in range(cord.count):
                u, v, w = (X[k] - A[k]) / h, (Y[k] - B[k]) / h, (Z[k] - C[k]) / h
                size = u * u + v * v + w * w
                if size > most * most:
                    f = most / math.sqrt(size)
                    u, v, w = u * f, v * f, w * f
                U[k], V[k], W[k] = u, v, w

    def tidy(self, t):
        """Places that were moved by hand once more out of the body as it is at time t, and the lengths restored."""
        for cord in self.cords:
            cord.U, cord.V, cord.W = ([0.] * cord.count for _ in range(3))
        self.span = 1e-6
        self.look(t, 1e-6)
        for _ in range(3):
            for cord in self.cords:
                for (k, m, s, radius), plane, edge in zip(cord.samples, cord.planes, cord.edges):
                    if plane:
                        q, _, n = plane
                        deep = radius + edge + self.clearance / 2 - sum((a - b) * c for a, b, c in zip(self._at(cord, k, m, s), q, n))
                        if deep > 0.:
                            _push(cord, k, m, s, *[deep * c for c in n])
                cord.stretch()
