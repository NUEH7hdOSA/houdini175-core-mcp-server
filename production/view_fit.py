"""Pictures of a body from any direction: where the viewer stands, how a picture lies on a mesh, and a mesh moved to fit them.

Plain numpy, no Houdini (Python 2.7 worker and 3).  A viewer stands turn degrees around the body (0 in front, 90 at its left
hand, 180 behind, 270 at its right hand) and up degrees above the ground plane (90: seen from the top).  Parallel projection.

  1. fit(): size, place and, for slanted views, the true direction near the named one, from the overlap of the outlines
  2. improve(): every view that fits gives normals where it sees the surface squarely and its outline where the surface
     turns away; the points move along their normals until both agree best (least squares), the faces stay as they are
"""
import numpy as np

from quad_mesh import dot, edges_of, point_normals, triangles_of, unit
from turnaround_solve import Rows, grow, unit as _unit

TURN_SLACK, UP_SLACK = 12., 10.  # degrees a slanted picture may differ from its name
POOR_OVERLAP = .8                # below this a view does not show the same body
POOR_NORMALS = 35.               # degrees
SAMPLES = 60000
RIM, SMOOTH, LOOSE, STAY = .5, .1, 20., .0004   # weights of the outline, of even movement (more by LOOSE where nothing is seen) and of staying, against 1 for the normals


def axes(turn, up, roll=0):
    """Rows: right, up and towards the viewer, in the world of the body (+y up, facing +z, left hand at +x)."""
    a, e = np.radians(turn), np.radians(up)
    view = np.array([np.sin(a) * np.cos(e), np.sin(e), np.cos(a) * np.cos(e)])
    right = np.array([np.cos(a), 0, -np.sin(a)])
    above = np.cross(view, right)
    c, s = np.cos(np.radians(roll)), np.sin(np.radians(roll))
    return np.array([c * right + s * above, c * above - s * right, view])


def cloud(points, quads, count=SAMPLES):
    """Even samples of the faces: more on the larger ones."""
    p = points[quads]
    area = np.sqrt((np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 1]) ** 2).sum(axis=1))
    each = np.maximum(1, np.ceil(np.sqrt(count * area / max(area.sum(), 1e-30)))).astype(int)
    out = [points]
    for k in np.unique(each):
        s, some = (np.arange(k) + .5) / k, p[each == k]
        a, b = [v.reshape(-1) for v in np.meshgrid(s, s)]
        weights = np.stack([(1 - a) * (1 - b), a * (1 - b), a * b, (1 - a) * b], 1)
        out += [(some * w[None, :, None]).sum(axis=1) for w in weights]
    return np.concatenate(out)


class Shot(object):
    """How one picture lies on the body: pixel = middle + world / size, row 0 at the top."""

    def __init__(self, name, mask, turn, up=0., roll=0, tilted=False, slack=TURN_SLACK):
        self.name, self.mask, self.turn, self.up, self.roll, self.tilted = name, mask, float(turn), float(up), roll, tilted
        self.slack, self.free = slack, False
        ys, xs = np.nonzero(mask)
        self.box = (ys.min(), ys.max() + 1, xs.min(), xs.max() + 1)
        self.overlap = 0.

    def place(self, points):
        """Column, row (pixel centres at whole numbers) and depth towards the viewer."""
        flat = points.dot(self.axes.T)
        return self.middle[0] + flat[:, 0] / self.size, self.middle[1] - flat[:, 1] / self.size, flat[:, 2]

    def lay(self, samples, turn, up, roll):
        """Direction, size and middle from the bounding boxes."""
        self.turn, self.up, self.roll, self.axes = turn, up, roll, axes(turn, up, roll)
        flat = samples.dot(self.axes[:2].T)
        low, high = flat.min(axis=0), flat.max(axis=0)
        top, bottom, left, right = self.box
        tall = high[1] - low[1] > .5 * (high[0] - low[0])
        self.size = (high[1] - low[1]) / float(bottom - top) if tall else (high[0] - low[0]) / float(right - left)
        self.middle = np.array([(left + right - 1) / 2. - (low[0] + high[0]) / 2 / self.size, (top + bottom - 1) / 2. + (low[1] + high[1]) / 2 / self.size])

    def match(self, samples, cells=170):
        """Overlap of the outlines of the picture and of the mesh, on cells of a common size."""
        x, y, _ = self.place(samples)
        height, width = self.mask.shape
        pad = 8
        step = max(1., max(self.box[1] - self.box[0], self.box[3] - self.box[2]) / float(cells))
        rows, columns = int((height + 2 * pad) / step) + 1, int((width + 2 * pad) / step) + 1
        i = ((y + pad + .5) / step).astype(int)
        j = ((x + pad + .5) / step).astype(int)
        out = (i < 0) | (j < 0) | (i >= rows) | (j >= columns)
        mesh = np.zeros((rows, columns), bool)
        mesh[i[~out], j[~out]] = True
        yy, xx = np.round((np.arange(rows) + .5) * step - pad - .5).astype(int), np.round((np.arange(columns) + .5) * step - pad - .5).astype(int)
        seen = self.mask[np.clip(yy, 0, height - 1)][:, np.clip(xx, 0, width - 1)] & ((yy >= 0) & (yy < height))[:, None] & ((xx >= 0) & (xx < width))[None]
        away = float(out.mean()) * seen.sum()
        return float((mesh & seen).sum()) / max(1., (mesh | seen).sum() + away)

    def state(self):
        return self.turn, self.up, self.roll, self.size, self.middle, self.axes

    def back_to(self, state):
        self.turn, self.up, self.roll, self.size, self.middle, self.axes = state

    def fit(self, samples):
        """Best overlap near the named direction; upright views of a flank or the front keep their direction."""
        rolls = (0, 90, 180, 270) if abs(self.up) > 80 else (0,)
        named = self.turn, self.up
        turns = np.arange(-self.slack, self.slack + 1, 4. if self.slack <= TURN_SLACK else 5.) if self.tilted and not len(rolls) > 1 else (0.,)
        ups = (-8., -4., 0., 4., 8.) if self.tilted and len(rolls) == 1 and (named[1] or self.free) else (0.,)
        best = None
        for roll in rolls:
            for t in turns:
                for u in ups:
                    self.lay(samples, named[0] + t, named[1] + u, roll)
                    # what is drawn as named wins when nothing speaks against it
                    score = self.match(samples) - .0004 * (abs(t) * TURN_SLACK / self.slack + abs(u)) - (.01 if roll else 0)
                    if best is None or score > best[0]:
                        best = score, self.state()
        self.back_to(best[1])
        self.overlap = self.match(samples)
        steps = [1.5, 1.5, .01] + ([2.] if len(turns) > 1 else []) + ([2.] if len(ups) > 1 else [])
        for _ in range(4):
            for k, step in enumerate(steps):
                for sign in (1, -1):
                    while True:
                        before = self.state()
                        if k < 2:
                            self.middle = self.middle + sign * step * np.eye(2)[k]
                        elif k == 2:
                            anchor = np.array([(self.box[2] + self.box[3]) / 2., (self.box[0] + self.box[1]) / 2.])
                            ratio = 1 + sign * step
                            self.size, self.middle = self.size * ratio, anchor + (self.middle - anchor) / ratio
                        else:
                            of_turn = k == 3 and len(turns) > 1
                            t, u = self.turn + (sign * step if of_turn else 0), self.up + (0 if of_turn else sign * step)
                            if abs(t - named[0]) > self.slack or abs(u - named[1]) > (UP_SLACK if not self.free else 16.):
                                break
                            self.lay(samples, t, u, self.roll)
                        now = self.match(samples)
                        if now <= self.overlap + 1e-5:
                            self.back_to(before)
                            break
                        self.overlap = now
            steps = [s / 2 for s in steps]
        return self

    def likely(self, samples, keep=8):
        """The directions, of all, whose outlines look most like the picture: [(turn, up)], best first.  A body that is alike
        left and right has the same outline from the opposite side, so the caller must compare normals or colours too."""
        found, thin = [], samples[::max(1, len(samples) // 20000)]
        for up in (0, 25, 50, -25, -50, 90, -90):
            for turn in ((0,) if abs(up) == 90 else range(0, 360, 15)):
                for roll in ((0, 180) if abs(up) == 90 else (0,)):
                    self.lay(thin, turn, up, roll)
                    found.append((self.match(thin, 90) - .0002 * abs(up), turn, up))
        found.sort(reverse=True)
        out = []
        for _, turn, up in found:
            if all(axes(turn, up)[2].dot(axes(t, u)[2]) < .94 for t, u in out):
                out.append((turn, up))
        return out[:keep]

    def mirrored(self, normals):
        """The picture the other half of a symmetric body would give."""
        other = Shot.__new__(Shot)
        other.__dict__.update(self.__dict__)
        width = self.mask.shape[1]
        other.mask, other.turn = self.mask[:, ::-1], -self.turn
        other.axes = self.axes * np.array([-1, 1, 1]) * np.array([[-1], [1], [1]])
        other.middle = np.array([width - 1 - self.middle[0], self.middle[1]])
        return other, normals[:, ::-1] * np.array([-1., 1., 1.])


class DepthMap(object):
    """What a viewer sees first, and how far each place is from where one part crosses in front of another."""

    def __init__(self, shot, samples, step=2.):
        x, y, depth = shot.place(samples)
        self.shot, self.step, self.corner = shot, step, np.array([x.min(), y.min()]) - 2 * step
        self.shape = int((y.max() - self.corner[1]) / step) + 4, int((x.max() - self.corner[0]) / step) + 4
        self.depth = np.full(self.shape, -np.inf)
        np.maximum.at(self.depth, self.cell(x, y), depth)
        self.unit = shot.size
        rim = np.zeros(self.shape, bool)
        for one, two in (((slice(1, None),), (slice(None, -1),)), ((slice(None), slice(1, None)), (slice(None), slice(None, -1)))):
            a, b = self.depth[one], self.depth[two]
            there = np.isfinite(a) & np.isfinite(b)
            jump = np.zeros(a.shape, bool)
            jump[there] = np.abs(a[there] - b[there]) > 8 * shot.size
            rim[one] |= jump
            rim[two] |= jump
        self.rim = grow(rim, 1)

    def cell(self, x, y):
        return (np.clip(((y - self.corner[1]) / self.step).astype(int), 0, self.shape[0] - 1),
                np.clip(((x - self.corner[0]) / self.step).astype(int), 0, self.shape[1] - 1))

    def seen(self, x, y, depth, slack=5.):
        cell = self.cell(x, y)
        return depth > self.depth[cell] - slack * self.unit, self.rim[cell]


def outline_points(cover):
    """Places where the coverage passes one half (column, row) and the direction out of the figure there."""
    soft = cover.copy()
    for _ in range(2):
        for axis in (0, 1):
            soft = (np.roll(soft, 1, axis) + 2 * soft + np.roll(soft, -1, axis)) / 4.
    gy, gx = np.gradient(soft)
    places, ways = [], []
    for axis in (0, 1):
        one = (slice(None), slice(None, -1)) if axis else (slice(None, -1), slice(None))
        two = (slice(None), slice(1, None)) if axis else (slice(1, None), slice(None))
        a, b = cover[one] - .5, cover[two] - .5
        ys, xs = np.nonzero((a > 0) != (b > 0))
        t = a[ys, xs] / (a[ys, xs] - b[ys, xs])
        places.append(np.stack([xs + (t if axis else 0), ys + (0 if axis else t)], 1))
        near = (ys + (0 if axis else (t > .5).astype(int)), xs + ((t > .5).astype(int) if axis else 0))
        ways.append(np.stack([-gx[near], -gy[near]], 1))
    places, ways = np.concatenate(places), np.concatenate(ways)
    return places, ways / np.maximum(np.sqrt((ways * ways).sum(axis=1)), 1e-9)[:, None]


def rim_pull(shot, cover, mesh, points, normals, edges, most):
    """Points on the outline of the mesh, the 2D direction they may move in and how far (pixels) the drawn outline lies."""
    x, y, depth = shot.place(points)
    flat = normals.dot(shot.axes.T)
    turned = np.abs(flat[:, 2]) < .3
    # a point that is not quite turned away lies inside the outline by about its lean squared / (2 * bend along the view)
    i, j = edges.T
    step, change = points[i] - points[j], normals[i] - normals[j]
    long_ = np.maximum(dot(step, step), 1e-18)
    along_view = (step.dot(shot.axes[2])) ** 2 / long_
    bend = along_view * dot(step, change) / long_
    bend = (np.bincount(i, bend, len(points)) + np.bincount(j, bend, len(points))) / \
        np.maximum(np.bincount(i, along_view, len(points)) + np.bincount(j, along_view, len(points)), 1e-9) * shot.size
    inset = flat[:, 2] ** 2 / (2 * np.maximum(bend, .012))
    turned &= inset < 1.5
    way = np.stack([flat[:, 0], -flat[:, 1]], 1)
    size = np.sqrt((way * way).sum(axis=1))
    way /= np.maximum(size, 1e-9)[:, None]
    # nothing of the mesh just outside
    out_x, out_y = x + 3.5 * way[:, 0], y + 3.5 * way[:, 1]
    free = turned & ~np.isfinite(mesh.depth[mesh.cell(out_x, out_y)])
    who = np.nonzero(free)[0]
    places, ways = outline_points(cover)
    if not len(who) or not len(places):
        return who[:0], np.zeros(0), np.zeros(0), np.zeros((0, 2))
    at = np.stack([x, y], 1)[who]
    gap, nearest = np.full(len(who), np.inf), np.zeros(len(who), int)
    for start in range(0, len(who), 400):
        rows = slice(start, start + 400)
        far = ((at[rows, None] - places[None]) ** 2).sum(axis=2) + 1e6 * (way[who][rows].dot(ways.T) < .6)
        nearest[rows], gap[rows] = far.argmin(axis=1), far.min(axis=1)
    ok = gap < most * most
    who, nearest = who[ok], nearest[ok]
    along = ((places[nearest] - np.stack([x, y], 1)[who]) * way[who]).sum(axis=1) - inset[who]
    return who, along, size[who], way[who]


def settle(shot, cover, points, quads, rounds=4):
    """Size and place to a fraction of a pixel: the outlines agree on the whole."""
    triangles = triangles_of(points, quads)
    normals, edges, samples = point_normals(points, triangles), edges_of(triangles), cloud(points, quads)
    for _ in range(rounds):
        who, along, _, way = rim_pull(shot, cover, DepthMap(shot, samples), points, normals, edges, 7.)
        if len(who) < 30:
            break
        x, y, _ = shot.place(points[who])
        anchor = np.array([x.mean(), y.mean()])
        reach = max(float(x.std() + y.std()), 1.)
        design = np.stack([way[:, 0], way[:, 1], (way[:, 0] * (x - anchor[0]) + way[:, 1] * (y - anchor[1])) / reach], 1)
        weight = 1 / (1 + (along / max(1.5 * float(np.median(np.abs(along))), .2)) ** 2)
        found = np.linalg.solve(design.T.dot(design * weight[:, None]) + 1e-3 * np.eye(3), design.T.dot(along * weight))
        ratio = 1 + found[2] / reach
        shot.middle = anchor + (shot.middle - anchor) * ratio + found[:2]
        shot.size /= ratio
    return shot


def sampled(values, x, y):
    height, width = values.shape[:2]
    x, y = np.clip(x, 0, width - 1.001), np.clip(y, 0, height - 1.001)
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    return (values[y0, x0] * (1 - fx) + values[y0, x0 + 1] * fx) * (1 - fy) + (values[y0 + 1, x0] * (1 - fx) + values[y0 + 1, x0 + 1] * fx) * fy


def look(shot, picture, mesh, points, normals):
    """World normals the picture shows at the points, and how far they can be trusted (0-1)."""
    x, y, depth = shot.place(points)
    first, rim = mesh.seen(x, y, depth)
    height, width = shot.mask.shape
    col, row = np.clip(np.round(x).astype(int), 0, width - 1), np.clip(np.round(y).astype(int), 0, height - 1)
    facing = np.maximum(normals.dot(shot.axes[2]), 0)
    shown = _unit(sampled(picture, x, y))
    trust = facing ** 2 * first * ~rim * shot.mask[row, col]
    return shown.dot(shot.axes), trust


def miss_of(shot, picture, mesh, points, normals):
    """Mean angle between drawn and real normals, degrees."""
    shown, trust = look(shot, picture, mesh, points, normals)
    used = trust > .09
    if not used.any():
        return 180.
    return float(np.degrees(np.arccos(np.clip(dot(shown[used], normals[used]), -1, 1))).mean())


def improve(points, quads, shots, rounds=7, room=None):
    """shots: [(Shot, normals (h, w, 3) as the viewer sees them, coverage, weight)].  Returns the moved points.

    room: 0 to 1 for each point, how much air or wall it has before the next surface: where it is narrow, as deep in an ear, the
    points stay, since a picture sees too little there and the walls would go through each other."""
    points, triangles = points.copy(), triangles_of(points, quads)
    edges = edges_of(triangles)
    i, j = edges[:, 0], edges[:, 1]
    count = len(points)
    unit_length = shots[0][0].size
    stay = np.full(count, STAY) if room is None else STAY + 2 * (1 - room) ** 2
    for turn in range(rounds):
        normals, samples = point_normals(points, triangles), cloud(points, quads)
        wish, trust = np.zeros((count, 3)), np.zeros(count)
        rows = Rows(count)
        for shot, picture, cover, weight in shots:
            mesh = DepthMap(shot, samples)
            shown, t = look(shot, picture, mesh, points, normals)
            angle = np.arccos(np.clip(dot(shown, normals), -1, 1))
            t = t * weight / (1 + (angle / .6) ** 4)       # another surface than the one meant
            wish += shown * t[:, None]
            trust += t
            who, along, share, _ = rim_pull(shot, cover, mesh, points, normals, edges, max(7. - turn, 2.))
            scale = shot.size / unit_length
            rows.add(who, None, along * scale / np.maximum(share, .5), RIM * weight * share)
        goal = unit(wish + .02 * normals)
        sure = np.clip(trust / .3, 0, 1)
        between = goal[i] + goal[j]
        between /= np.maximum(np.sqrt(dot(between, between)), 1e-9)[:, None]
        rise = -dot(between, points[i] - points[j]) / unit_length
        # both ends move along their own normals; near alike for neighbours, so one factor serves both
        lean = np.clip(dot(between, unit(normals[i] + normals[j])), .3, 1)
        rows.add(i, j, rise / lean, np.minimum(sure[i], sure[j]) * lean ** 2)
        rows.add(i, j, np.zeros(len(i)), SMOOTH * (1 + LOOSE * (1 - np.minimum(sure[i], sure[j]))))
        rows.add(np.arange(count), None, np.zeros(count), stay)
        move = np.clip(rows.solve(np.zeros(count), 400, 1e-5), -4, 4)
        points += normals * move[:, None] * unit_length
    return points
