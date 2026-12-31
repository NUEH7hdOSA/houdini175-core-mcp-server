"""soft_shapes: how a soft place of a body can swing, as a few shapes with a spring each.  No Houdini.  Needs numpy.

A soft place is a line (from, to) with a reach around it and a depth of soft tissue under the skin.  The tissue is a lattice of
small elastic tetrahedra held by the firm inside and by the edge of the place; under a layer of fat it may be muscle.  Its shapes are what the tissue does when it is
pushed evenly along x, y and z, and then what those shapes push in turn (load-dependent Ritz vectors): with three of them the
slow sagging and the first waves are right.  With five or six, those that swing most out of twelve follow quick motions better.  A shape is a displacement in the rest pose, which is what a morph target holds,
so skinning carries it along.  Every shape is one damped spring, driven by how the joint under it speeds up and leans.
Python 3 (parent).
"""
import copy
import itertools
import math

import numpy as np

GRAVITY = 9.81
DENSITY, POISSON = 1000., .45      # of water; nearly incompressible
FIRM_EDGE = .12                    # the edge of a place is up to 1 / this times firmer than its middle
MOST_NODES = 650                   # free lattice nodes of one place: dense algebra, a second or so
TRIED, OWN_SWINGS = 12, 5          # from so many shapes on, the best of so many: then each is a swing of its own
CORNERS = np.array(list(itertools.product((0, 1), repeat=3)))


def softness(points, place):
    """1 in the middle of the place, 0 from its reach on."""
    a, b = np.array(place['from'], float), np.array(place['to'], float)
    way = b - a
    t = np.clip((points - a) @ way / max(way @ way, 1e-18), 0, 1)
    x = np.linalg.norm(points - a - t[:, None] * way, axis=1) / place['reach']
    return np.where(x < 1, (1 - np.minimum(x, 1) ** 2) ** 1.5, 0.)


def winding(points, a, b, c):
    """How often the triangles go around each point: about 1 inside a closed skin, and still above .5 when it has small holes."""
    out = np.zeros(len(points))
    for first in range(0, len(points), 64):
        p = points[first:first + 64, None]
        x, y, z = a - p, b - p, c - p
        lx, ly, lz = (np.linalg.norm(v, axis=2) for v in (x, y, z))
        det = np.einsum('ijk,ijk->ij', x, np.cross(y, z))
        low = lx * ly * lz + np.einsum('ijk,ijk->ij', x, y) * lz + np.einsum('ijk,ijk->ij', y, z) * lx + np.einsum('ijk,ijk->ij', z, x) * ly
        out[first:first + 64] = np.arctan2(det, low).sum(1) / (2 * math.pi)
    return out


def _far(points, a, b, c, size):
    """The same for triangles that are far away: those in a box of this size count as one small patch."""
    area, middle = np.cross(b - a, c - a) / 2, (a + b + c) / 3
    _, box = np.unique(np.floor(middle / size).astype(int), axis=0, return_inverse=True)
    box = box.ravel()
    weight = np.linalg.norm(area, axis=1) + 1e-18
    total = np.bincount(box, weight)
    patch = np.stack([np.bincount(box, area[:, k]) for k in range(3)], 1)
    centre = np.stack([np.bincount(box, weight * middle[:, k]) / total for k in range(3)], 1)
    r = centre - points[:, None]
    return (np.einsum('ijk,jk->ij', r, patch) / np.maximum((r ** 2).sum(2), 1e-18) ** 1.5).sum(1) / (4 * math.pi)


def distance(points, a, b, c):
    """Distance of each point to the nearest triangle."""
    out = np.empty(len(points))
    ab, ac, bc = b - a, c - a, c - b
    n = np.cross(ab, ac)
    nn = np.maximum(np.einsum('ij,ij->i', n, n), 1e-24)

    def edge(p, start, way):
        t = np.clip(np.einsum('ijk,jk->ij', p - start, way) / np.maximum(np.einsum('ij,ij->i', way, way), 1e-24), 0, 1)
        return ((p - start - t[..., None] * way) ** 2).sum(2)
    for first in range(0, len(points), 64):
        p = points[first:first + 64, None]
        best = np.minimum(np.minimum(edge(p, a, ab), edge(p, a, ac)), edge(p, b, bc))
        q = p - a
        v = np.einsum('ijk,jk->ij', np.cross(ab, q), n) / nn
        u = np.einsum('ijk,jk->ij', np.cross(q, ac), n) / nn
        flat = np.einsum('ijk,jk->ij', q, n) ** 2 / nn
        best = np.where((u >= 0) & (v >= 0) & (u + v <= 1), flat, best)
        out[first:first + 64] = np.sqrt(best.min(1))
    return out


def _tetrahedra(cells):
    """Six tetrahedra of each cell, all around the same diagonal, so that neighbours fit."""
    out = []
    for order in itertools.permutations(range(3)):
        at, path = np.zeros(3, int), [0]
        for k in order:
            at[k] = 1
            path.append(int(at @ [4, 2, 1]))
        corners = cells[:, path]
        out.append(corners if np.linalg.det(np.eye(3)[list(order)]) > 0 else corners[:, [0, 2, 1, 3]])
    return np.concatenate(out)


class Tissue(object):
    """The lattice of one place and its shapes at the vertices of the skin.

    place: from, to, reach, depth (metres), firm (Young's modulus, pascal); with muscle also layer (metres of fat over it) and muscle
    (its modulus).  points, triangles: the whole skin at rest.  Raises ValueError with words for the user when there is nothing soft."""

    def __init__(self, points, triangles, place, count):
        self.place, reach = place, place['reach']
        soft = softness(points, place)
        self.vertices = np.nonzero(soft > 0)[0]
        if len(self.vertices) < 8:
            raise ValueError('reaches only %d points of the skin' % len(self.vertices))
        a, b, c = (points[triangles[:, k]] for k in range(3))
        step = reach / 6.
        while True:
            free = self._lattice(points[self.vertices], (a, b, c), step)
            if free <= MOST_NODES:
                break
            step *= max(1.05, (free / float(MOST_NODES)) ** (1 / 3.))
        if free < 8:
            raise ValueError('has no soft tissue between the skin and the firm inside: give a larger depth, or move the line nearer to the skin')
        self._solve(count)

    def other(self, **layers):
        """The same place on the same lattice with other layers."""
        out = copy.copy(self)
        out.place = dict(dict((k, v) for k, v in self.place.items() if k not in ('layer', 'muscle')), **layers)
        if out._lattice(None, None, self.step) < 8:
            raise ValueError('has no soft tissue left')
        out._solve(3)
        return out

    def _lattice(self, skin, faces, step):
        place, line = self.place, np.array([self.place['from'], self.place['to']], float)
        low = line.min(0) - place['reach'] - step
        size = np.ceil((line.max(0) + place['reach'] + step - low) / step).astype(int) + 1
        index = np.stack(np.meshgrid(*[np.arange(n) for n in size], indexing='ij'), -1).reshape(-1, 3)
        X = low + index * step
        soft = softness(X, place)
        near = soft > 0
        if faces is None:
            skin, inside, away = self.seen
        else:
            self.seen = skin, inside, away = (skin,) + self._inside(X, near, faces, line)
        free = near & ((inside == 0) | (away < place['depth'] * np.sqrt(soft)))
        strides = np.array([size[1] * size[2], size[2], 1])
        origin = np.nonzero((index < size - 1).all(1))[0]
        cells = origin[:, None] + CORNERS @ strides
        filled = inside[cells].mean(1)
        held = np.zeros(len(X), bool)               # cells that hold a point of the skin belong to the body too
        at = np.clip(np.floor((skin - low) / step).astype(int), 0, size - 2) @ strides
        held[at] = True
        use = ((filled > 0) | held[origin]) & free[cells].any(1)
        cells, filled, origin = cells[use], filled[use], origin[use]
        nodes = np.unique(cells)
        number = np.full(len(X), -1)
        number[nodes] = np.arange(len(nodes))
        self.X, self.soft, self.free = X[nodes], soft[nodes], free[nodes]
        self.lean = np.zeros(len(nodes))            # 1 where a node is muscle, with a soft step of one cell from the fat
        if 'layer' in place:
            thick = place['layer'] * np.sqrt(self.soft)
            self.lean = np.where(inside[nodes] > 0, np.clip((away[nodes] - thick) / step + .5, 0, 1), 0.)
        self.cells, self.filled = number[cells], np.clip(filled, .15, 1)
        self.of_cell = dict((int(o), k) for k, o in enumerate(origin))
        self.at, self.part = at, (skin - low) / step - np.floor((skin - low) / step)
        self.step = step
        return int(self.free.sum())

    def _inside(self, X, near, faces, line):
        """(whether a node is in the body, how far it is from the skin) for the nodes that matter."""
        place = self.place
        a, b, c = faces
        inside, away = np.zeros(len(X)), np.zeros(len(X))
        middle, half = line.mean(0), np.linalg.norm(line[1] - line[0]) / 2
        off = np.minimum(np.minimum(np.linalg.norm(a - middle, axis=1), np.linalg.norm(b - middle, axis=1)), np.linalg.norm(c - middle, axis=1))
        close = off < half + 1.6 * place['reach']
        around = winding(X[near], a[close], b[close], c[close])
        if not close.all():
            around += _far(X[near], a[~close], b[~close], c[~close], place['reach'] / 3)
        inside[near] = np.abs(around) > .5
        away[near] = distance(X[near], a[close], b[close], c[close])
        return inside, away

    def _solve(self, count):
        X, T = self.X, _tetrahedra(self.cells)
        fill = np.tile(self.filled, 6)
        D = X[T[:, 1:]] - X[T[:, :1]]
        volume = np.linalg.det(D) / 6
        lean = self.lean[T].mean(1)
        firm = fill / np.clip(self.soft[T].mean(1), FIRM_EDGE, 1)            # Young's modulus: firmer towards the edge
        muscle = firm * lean * self.place.get('muscle', 0.)
        firm = firm * (1 - lean) * self.place.get('firm', 1.) + muscle
        mu, la = firm / (2 * (1 + POISSON)), firm * POISSON / ((1 + POISSON) * (1 - 2 * POISSON))
        mass = np.zeros(len(X))
        np.add.at(mass, T, (DENSITY * volume * fill / 4)[:, None].repeat(4, 1))
        g = np.linalg.inv(D).transpose(0, 2, 1)
        g = np.concatenate([-g.sum(1, keepdims=True), g], 1)
        both = np.einsum('eic,ejc->eij', g, g)
        K = (np.einsum('e,eia,ejb->eiajb', la * volume, g, g) + np.einsum('e,eib,eja->eiajb', mu * volume, g, g)
             + np.einsum('e,eij,ab->eiajb', mu * volume, both, np.eye(3)))
        place = np.full(len(X), -1)
        place[self.free] = np.arange(self.free.sum())
        n = 3 * int(self.free.sum())
        dof = np.where(place[T] < 0, -1, 1)[:, :, None] * (3 * place[T][:, :, None] + np.arange(3))
        dof = np.where(place[T][:, :, None] < 0, -1, dof).reshape(len(T), 12)
        rows, cols, values = np.repeat(dof, 12, 1).ravel(), np.tile(dof, (1, 12)).ravel(), K.reshape(-1)
        good = (rows >= 0) & (cols >= 0)
        full = np.bincount(rows[good] * n + cols[good], values[good], n * n).reshape(n, n)
        M = np.repeat(mass[self.free], 3)
        push = np.tile(np.eye(3), (n // 3, 1))                                # evenly along x, y, z
        lower = np.linalg.cholesky(full)
        solve = lambda f: np.linalg.solve(lower.T, np.linalg.solve(lower, f))
        basis, load = np.zeros((n, 0)), M[:, None] * push
        tried = TRIED if count >= OWN_SWINGS else count
        while basis.shape[1] < tried:
            new = solve(load)
            for _ in range(2):
                new -= basis @ (basis.T @ (M[:, None] * new))
            u, s, _ = np.linalg.svd(np.sqrt(M)[:, None] * new, full_matrices=False)
            new = (u / np.sqrt(M)[:, None])[:, :tried - basis.shape[1]]
            basis = np.concatenate([basis, new], 1)
            load = M[:, None] * new
        w, turn = np.linalg.eigh(basis.T @ full @ basis)
        shapes = basis @ turn                                                 # M-orthonormal
        if tried > count:           # the swings that a push moves most
            pick = np.sort(np.argsort(-np.linalg.norm((M[:, None] * push).T @ shapes, axis=0) / w)[:count])
            shapes, w = shapes[:, pick], w[pick]
        slow = float(np.sqrt(w[0]))
        first = np.linalg.norm((M[:, None] * push).T @ shapes, axis=0) ** 2   # which of them a push moves
        self.push = (M[:, None] * push).T @ shapes                            # (3, count)
        lead = math.sqrt(float(w[int(np.argmax(first / w))]))              # the swing one sees
        if count > 3:               # the same number however many shapes there are
            w3, turn = np.linalg.eigh(basis[:, :3].T @ full @ basis[:, :3])
            lead = math.sqrt(float(w3[int(np.argmax(np.linalg.norm((M[:, None] * push).T @ (basis[:, :3] @ turn), axis=0) ** 2 / w3))]))
        self.lead, self.slow, self.omega = lead, slow, np.sqrt(w)
        self.hertz = lead / (2 * math.pi)
        whole = np.zeros((len(X), 3, count))        # the share of the muscle in the stiffness of each shape: what tension changes
        whole[self.free] = shapes.reshape(-1, 3, count)
        bent = np.einsum('eia,eibs->eabs', g, whole[T])
        strain, part = (bent + bent.transpose(0, 2, 1, 3)) / 2, muscle / np.maximum(firm, 1e-12) * volume
        energy = 2 * mu[:, None] * (strain ** 2).sum((1, 2)) + la[:, None] * np.einsum('eaas->es', strain) ** 2
        self.lean_share = np.clip((part[:, None] * energy).sum(0) / w, 0, 1)
        self.mass = float(mass[self.free].sum())
        self.anchor = (mass[self.free, None] * X[self.free]).sum(0) / self.mass
        whole = np.zeros((len(X), 3, shapes.shape[1]))
        whole[self.free] = shapes.reshape(-1, 3, shapes.shape[1])
        self.nodes_shape = whole
        out = np.zeros((len(self.at), 3, shapes.shape[1]))
        for v, (o, p) in enumerate(zip(self.at, self.part)):
            k = self.of_cell.get(int(o))
            if k is not None:
                out[v] = np.tensordot(np.prod(np.where(CORNERS, p, 1 - p), 1), whole[self.cells[k]], 1)
        self.shapes = out                                                     # (vertices, 3, count) per unit of the spring
        self.size = np.linalg.norm(out, axis=1).max(0)

    def tuned(self, hertz):
        """Angular frequencies when the place swings at hertz."""
        return self.omega * (2 * math.pi * hertz / self.lead)


def spring(x, v, omega, decay, dt):
    """A damped spring after dt, exactly (any dt is safe): x'' = -omega^2 x - 2 decay x'."""
    inner = np.maximum(np.asarray(omega) ** 2 - decay ** 2, 1e-9)       # just short of creeping at the least
    w, e = np.sqrt(inner), math.exp(-decay * dt)
    c, s = np.cos(w * dt), np.sin(w * dt) / w
    return e * (x * (c + decay * s) + v * s), e * (v * (c - decay * s) - (omega ** 2) * x * s)


def drive(matrices, times, anchor, push, omega, settle, down):
    """(times, count) spring values.  matrices: (times, 4, 4) of the joint, column vectors; anchor, push (3, count) and down (the way
    gravity pulls at rest) in the space they start from.  settle: seconds until a twentieth of a swing is left.  The change of
    speed of the anchor in a step goes into the springs as a blow, and so does what gravity turned by."""
    decay = min(3. / settle, .999 * float(np.min(omega)))
    place = matrices[:, :3, :3] @ anchor + matrices[:, :3, 3]
    turn = matrices[:, :3, :3] / np.maximum(np.linalg.norm(matrices[:, :3, :3], axis=1, keepdims=True), 1e-12)
    world = np.array([0., -GRAVITY, 0.])
    lean = turn.transpose(0, 2, 1) @ world - GRAVITY * np.asarray(down, float)
    x, v = push.T @ lean[0] / omega ** 2, np.zeros(len(omega))
    speed, out = None, [x]
    for n in range(1, len(matrices)):
        dt = times[n] - times[n - 1]
        now = (place[n] - place[n - 1]) / dt
        blow = lean[n] * dt - (now - (now if speed is None else speed)) @ turn[n]
        speed = now
        x, v = spring(x, v + push.T @ blow, omega, decay, dt)
        out.append(x)
    return np.array(out)


def pushes(matrices, times, anchor, down):
    """(times, 3) what drives the springs, as an acceleration in the axes of the joint."""
    place = matrices[:, :3, :3] @ anchor + matrices[:, :3, 3]
    turn = matrices[:, :3, :3] / np.maximum(np.linalg.norm(matrices[:, :3, :3], axis=1, keepdims=True), 1e-12)
    out = turn.transpose(0, 2, 1) @ np.array([0., -GRAVITY, 0.]) - GRAVITY * np.asarray(down, float)
    if len(times) > 2:
        speed = np.diff(place, axis=0) / np.diff(times)[:, None]
        faster = np.diff(speed, axis=0) / np.diff(times)[1:, None]
        out[2:] -= np.einsum('nba,nb->na', turn[2:], faster)
    return out


def shares(x, size, limit):
    """Morph values of spring values: 1 is limit metres at the point of a shape that moves most; together they never pass 1."""
    a = np.asarray(x) * size / limit
    r = np.sqrt((a ** 2).sum(-1, keepdims=True))
    return a * np.where(r > 1e-9, np.tanh(r) / np.maximum(r, 1e-9), 1.)
