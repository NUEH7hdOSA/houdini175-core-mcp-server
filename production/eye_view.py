"""What of an eye can be seen from the front of a face: does it close, do the lids stay in their depth, does the iris keep its shape?

variation_check asks this for every expression and combination.  The eye, the iris and the skin are drawn as depths into one small
picture, so it does not matter whether the lids are borders of a hole, a closed skin or a painted eye that folds away.  Python 3 (parent).
"""
import math

ACROSS = 160            # pixels over the larger side of the eye
SHORT = .2              # of the median edge: shorter edges of an iris say nothing about its shape


def axes(front):
    """(right, up, front) unit vectors of a viewer who looks against front."""
    size = math.hypot(*front)
    f = tuple(c / size for c in front)
    up = (0., 1., 0.) if abs(f[1]) < .9 else (0., 0., -1.)
    r = up[1] * f[2] - up[2] * f[1], up[2] * f[0] - up[0] * f[2], up[0] * f[1] - up[1] * f[0]
    size = math.hypot(*r)
    r = tuple(c / size for c in r)
    return r, (f[1] * r[2] - f[2] * r[1], f[2] * r[0] - f[0] * r[2], f[0] * r[1] - f[1] * r[0]), f


def draw(P, triangles, faces, view, pixel, box):
    """{(column, row): depth towards the viewer} of the nearest face; box: (low, high) columns and rows that are looked at."""
    (rx, ry, rz), (ux, uy, uz), (fx, fy, fz) = view
    (c0, r0), (c1, r1) = box
    out, flat = {}, {}
    for t in faces:
        corners = []
        for v in triangles[t]:
            if v not in flat:
                x, y, z = P[v]
                flat[v] = (rx * x + ry * y + rz * z) / pixel, (ux * x + uy * y + uz * z) / pixel, fx * x + fy * y + fz * z
            corners.append(flat[v])
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = corners
        left, right = max(c0, math.ceil(min(ax, bx, cx) - 1e-9)), min(c1, math.floor(max(ax, bx, cx) + 1e-9))
        low, high = max(r0, math.ceil(min(ay, by, cy) - 1e-9)), min(r1, math.floor(max(ay, by, cy) + 1e-9))
        whole = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if left > right or low > high or abs(whole) < 1e-12:
            continue
        for y in range(low, high + 1):
            for x in range(left, right + 1):
                v = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / whole
                w = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / whole
                if v < -1e-6 or w < -1e-6 or v + w > 1. + 1e-6:
                    continue
                depth = az + v * (bz - az) + w * (cz - az)
                if depth > out.get((x, y), -math.inf):
                    out[x, y] = depth
    return out


class Eye(object):
    """spec: name, closed_by, front, open, depth, stretch; eye, skin, iris: triangle numbers (iris may be empty)."""

    def __init__(self, triangles, P, spec, eye, skin, iris):
        self.triangles, self.spec, self.iris = triangles, spec, iris
        self.eye = sorted(set(eye) | set(iris))
        own = set(self.eye)
        self.skin = [t for t in skin if t not in own]
        self.view = axes(spec['front'])
        points = [P[v] for t in self.eye for v in triangles[t]]
        spans = [(min(c), max(c)) for c in ([sum(a * b for a, b in zip(axis, p)) for p in points] for axis in self.view[:2])]
        self.pixel = max(b - a for a, b in spans) / ACROSS or 1e-9
        margin = ACROSS // 8
        self.box = tuple(math.floor(a / self.pixel) - margin for a, _ in spans), tuple(math.ceil(b / self.pixel) + margin for _, b in spans)
        edges = set()
        for t in iris:
            a, b, c = triangles[t]
            edges |= set((min(p, q), max(p, q)) for p, q in ((a, b), (b, c), (c, a)))
        sizes = dict((e, math.dist(P[e[0]], P[e[1]])) for e in edges)
        middle = sorted(sizes.values())[len(sizes) // 2] if sizes else 0.
        self.edges = dict((e, s) for e, s in sizes.items() if s > SHORT * middle)
        seen, irises, _ = self._look(P)
        self.seen, self.iris_seen, self.alone = len(seen), len(irises), {}
        eye = draw(P, triangles, self.eye, self.view, self.pixel, self.box)
        self.opening = dict((at, eye[at] - .5 * ACROSS * self.pixel) for at in seen)       # what lies farther back is no lid

    def _look(self, P):
        """(pixels where the eye is seen, pixels where the iris is, depths of the skin)"""
        skin = draw(P, self.triangles, self.skin, self.view, self.pixel, self.box)
        eye = draw(P, self.triangles, self.eye, self.view, self.pixel, self.box)
        iris = draw(P, self.triangles, self.iris, self.view, self.pixel, self.box) if self.iris else {}
        free = lambda pixels: set(at for at, depth in pixels.items() if depth >= skin.get(at, -math.inf))
        return free(eye), free(iris), skin

    def closing(self, morphs):
        """(how far closed_by closes this eye, all morphs of it together; the one that does most)"""
        rows = [(morphs.get(m, 0.), m) for m in self.spec['closed_by']]
        return sum(s for s, _ in rows), max(rows, key=lambda r: r[0])[1]

    def _place(self, at, depth):
        r, u, f = self.view
        return [round(at[0] * self.pixel * a + at[1] * self.pixel * b + depth * c, 5) for a, b, c in zip(r, u, f)]

    def check(self, P, morphs, alone):
        """alone(morph name): (key, points) of the same shape with only that morph, at 1; None when this is that shape already."""
        spec, (seen, irises, skin) = self.spec, self._look(P)
        out, problems = {'name': spec['name'], 'visible': round(len(seen) / self.seen, 4)}, []
        strength, main = self.closing(morphs)
        if strength > .999:
            out['closed'] = True
            if strength > 1.001:
                out['closed_more_than_once'] = round(strength, 3)
            if len(seen) > spec['open'] * self.seen:
                rows = sorted(seen, key=lambda p: p[1])
                columns = {}
                for x, y in seen:
                    columns.setdefault(x, []).append(y)
                middle = rows[len(rows) // 2]
                eye = draw(P, self.triangles, self.eye, self.view, self.pixel, (middle, middle))
                out.update(height=round(max(len(c) for c in columns.values()) * self.pixel, 6), at=self._place(middle, eye[middle]))
                problems.append('still_open')
            other = alone(main)
            if other:
                key, Q = other
                if key not in self.alone:
                    self.alone[key] = draw(Q, self.triangles, self.skin, self.view, self.pixel, self.box)
                worst = 0., None
                before = self.alone[key]
                for at, back in self.opening.items():
                    if skin.get(at, -math.inf) < back or at in seen:
                        continue
                    near = [before[x, y] for x in (at[0] - 1, at[0], at[0] + 1) for y in (at[1] - 1, at[1], at[1] + 1) if before.get((x, y), -math.inf) >= back]
                    if near:            # beside a crease the depth jumps: a neighbour with the same depth is enough
                        way = skin[at] - min(max(skin[at], min(near)), max(near))
                        if abs(way) > abs(worst[0]):
                            worst = way, at
                out['lid_depth_change'] = round(worst[0], 6)
                if abs(worst[0]) > spec['depth']:
                    out.update(lid_against=main + ' alone', lid_at=self._place(worst[1], skin[worst[1]]))
                    problems.append('lid_too_far_forward' if worst[0] > 0 else 'lid_too_far_back')
        if self.edges:
            if len(irises) <= spec['open'] * max(self.iris_seen, 1):
                out['iris'] = 'hidden'
            else:
                ratios = [math.dist(P[a], P[b]) / size for (a, b), size in self.edges.items()]
                out['iris'] = {'longest': round(max(ratios), 4), 'shortest': round(min(ratios), 4)}
                if max(ratios) > 1. + spec['stretch'] or min(ratios) < 1. / (1. + spec['stretch']):
                    problems.append('iris_deformed')
        out['ok'] = not problems
        if problems:
            out['problems'] = problems
        return out
