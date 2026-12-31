"""Bones that carry a simulated garment: columns of bones from the held edge to the hem, their weights, and per frame the rigid
moves with which the skinned garment comes nearest to the simulated one while staying outside the body.

All places are in the rest frame of the joint the garment hangs from.  Python 2.7 and 3 with numpy (worker).
"""
import numpy as np

ROUNDS, PUSHES = 24, 12     # rounds of fitting; in the last PUSHES of them points inside the body pull outwards
STEADY = .3                 # how much a bone would rather keep its turn of the frame before: a narrow piece of cloth fits two turns equally well
NEAR = .08                  # m: a point deeper than this behind the nearest body place lies on another side of it


def layout(points, held, columns, links):
    """(heads (columns, links + 1, 3), weights (points, columns * links + 1)); the last weight is the joint the garment hangs from."""
    top = points[held]
    middle = (top.min(axis=0) + top.max(axis=0)) / 2
    angle = np.arctan2(points[:, 0] - middle[0], points[:, 2] - middle[2])
    start, end = float(top[:, 1].min()), float(points[:, 1].min())
    levels = np.linspace(start, end, links + 1)
    reach = float(np.sqrt(((points[:, [0, 2]] - middle[[0, 2]]) ** 2).sum(axis=1)).max())
    heads = np.zeros((columns, links + 1, 3))
    for c in range(columns):
        way = 2 * np.pi * c / columns
        turn = np.abs(np.angle(np.exp(1j * (angle - way))))
        for k, level in enumerate(levels):
            near = np.exp(-.5 * (turn / (np.pi / columns)) ** 2 - .5 * ((points[:, 1] - level) / (.35 * (start - end) / links)) ** 2) + 1e-30
            out = float((near * np.sqrt(((points[:, [0, 2]] - middle[[0, 2]]) ** 2).sum(axis=1))).sum() / near.sum())
            out = min(out, reach)
            heads[c, k] = middle[0] + out * np.sin(way), level, middle[2] + out * np.cos(way)
    beside = (angle / (2 * np.pi) * columns) % columns
    first = np.floor(beside).astype(int) % columns
    share = beside - np.floor(beside)
    share = share * share * (3 - 2 * share)
    along = np.clip((start - points[:, 1]) / (start - end) * links, 0, links - 1e-6)
    weights = np.zeros((len(points), columns * links + 1))
    rows = np.arange(len(points))
    k, t = along.astype(int), along - along.astype(int)
    for link, part in ((np.where(t < .5, k - 1, k), np.where(t < .5, .5 - t, 1.5 - t)),
                       (np.where(t < .5, k, np.minimum(k + 1, links - 1)), np.where(t < .5, .5 + t, t - .5))):
        for column, side in ((first, 1 - share), ((first + 1) % columns, share)):
            np.add.at(weights, (rows, np.where(link < 0, columns * links, column * links + link)), part * side)
    weights[held] = 0
    weights[held, -1] = 1
    return heads, weights


def best_rigid(w, rest, goal, before=None, steady=0.):
    """Rotation and shift with w * (R rest + s) nearest to goal; steady (a share of the spread of the points) pulls R towards before."""
    square = w * w
    total = square.sum()
    a = (square[:, None] * rest).sum(axis=0) / total
    b = (w[:, None] * goal).sum(axis=0) / total
    spread = (w[:, None] * goal - square[:, None] * b).T.dot(rest - a)
    if before is not None:
        spread = spread + steady * (square * ((rest - a) ** 2).sum(axis=1)).sum() * before
    u, _, v = np.linalg.svd(spread)
    turn = u.dot(np.diag([1., 1., np.linalg.det(u.dot(v))])).dot(v)
    return turn, b - turn.dot(a)


def point_normals(points, faces):
    face = np.cross(points[faces[:, 1]] - points[faces[:, 0]], points[faces[:, 2]] - points[faces[:, 0]])
    out = np.zeros_like(points)
    for k in range(3):
        np.add.at(out, faces[:, k], face)
    return out / np.maximum(np.sqrt((out * out).sum(axis=1)), 1e-12)[:, None]


def depths(points, body, normals):
    """How deep each point lies under the nearest place of the body (0: outside or far away), and the direction out."""
    deep, out = np.zeros(len(points)), np.zeros_like(points)
    for a in range(0, len(points), 512):
        some = points[a:a + 512]
        far = (some * some).sum(axis=1)[:, None] - 2 * some.dot(body.T) + (body * body).sum(axis=1)[None]
        near = far.argmin(axis=1)
        height = ((some - body[near]) * normals[near]).sum(axis=1)
        close = np.sqrt(np.maximum(far[np.arange(len(some)), near], 0)) < NEAR
        deep[a:a + 512] = np.where(close, height, NEAR)
        out[a:a + 512] = normals[near]
    return -deep, out


def fit(rest, weights, shapes, bodies, faces, gap, rounds=ROUNDS, pushes=PUSHES, late=lambda: False):
    """(moves (frames, bones, 4, 4), facts): for each simulated shape a rigid move of every bone."""
    bones, frames = weights.shape[1] - 1, len(shapes)
    chosen = [np.nonzero(weights[:, b] > 1e-3)[0] for b in range(bones)]
    moves = np.tile(np.eye(4), (frames, bones, 1, 1))
    error, inside, deepest = [], set(), 0.
    for f in range(frames):
        goal, body = shapes[f].copy(), bodies[f]
        normals = point_normals(body, faces)
        if f:                                          # start from the frame before, so that the bones move evenly
            moves[f] = moves[f - 1]
        before = moves[f, :, :3, :3].copy()            # without it a bone may turn right over between two frames, and an animation plays the way between
        placed = np.einsum('bij,nj->bni', moves[f, :, :3, :3], rest) + moves[f][:, None, :3, 3]
        now = weights[:, -1:] * rest + np.einsum('nb,bni->ni', weights[:, :-1], placed)
        for turn in range(rounds):
            for b in range(bones):
                who = chosen[b]
                if len(who) < 4:
                    continue
                w = weights[who, b]
                others = now[who] - w[:, None] * placed[b, who]
                r, s = best_rigid(w, rest[who], goal[who] - others, before[b], STEADY)
                fresh = rest.dot(r.T) + s
                now += weights[:, b:b + 1] * (fresh - placed[b])
                placed[b] = fresh
                moves[f, b, :3, :3], moves[f, b, :3, 3] = r, s
            if rounds - pushes <= turn < rounds - 1:
                deep, out = depths(now, body, normals)
                hit = (deep > -gap) & (weights[:, -1] < 1)
                goal[hit] += (deep[hit] + 1.5 * gap)[:, None] * out[hit]
            if late():
                raise ValueError('the time for fitting the bones ran out: use fewer motions, columns or links')
        away = np.sqrt(((now - shapes[f]) ** 2).sum(axis=1))
        deep, _ = depths(now, body, normals)
        inside |= set(np.nonzero(deep > .002)[0].tolist())
        deepest = max(deepest, float(deep.max()))
        error.append((float(away.mean()), float(away.max())))
    return moves, {'mean_error': float(np.mean([e[0] for e in error])), 'max_error': max(e[1] for e in error),
                   'points_inside': len(inside), 'deepest': max(deepest, 0.)}
