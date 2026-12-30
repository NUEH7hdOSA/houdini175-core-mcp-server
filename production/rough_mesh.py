"""A finished mesh, such as the rough one of picture_generate, as the start of turnaround_body: read, made one closed
skin, and covered with quads, which then move until they agree with the pictures.  numpy only; Python 2.7 and 3."""
import numpy as np

import quad_mesh

REACH = 1.5             # cells up to which distances are told apart
SKIN = .9               # the surface of the cells lies this far outside the mesh, so that walls thinner than a cell stay whole
CELLS = 60, 130         # along the longest side


def read_obj(path):
    """(points, triangles) of an .obj with polygons; faces turn counter-clockwise seen from outside."""
    points, triangles = [], []
    with open(path) as stream:
        for line in stream:
            words = line.split()
            if not words:
                continue
            if words[0] == 'v':
                points.append([float(w) for w in words[1:4]])
            elif words[0] == 'f':
                corners = [int(w.split('/')[0]) for w in words[1:]]
                corners = [c - 1 if c > 0 else len(points) + c for c in corners]
                triangles += [(corners[0], a, b) for a, b in zip(corners[1:], corners[2:])]
    points, triangles = np.array(points, float).reshape(-1, 3), np.array(triangles, int).reshape(-1, 3)
    if not len(triangles) or triangles.min() < 0 or triangles.max() >= len(points) or not np.isfinite(points).all():
        raise ValueError('start: the .obj holds no usable polygons')
    return points, triangles


def spread_samples(points, triangles, apart):
    """Points all over the surface, about apart from each other."""
    a, b, c = (points[triangles[:, k]] for k in range(3))
    longest = np.sqrt(np.maximum(np.maximum(((b - a) ** 2).sum(axis=1), ((c - b) ** 2).sum(axis=1)), ((a - c) ** 2).sum(axis=1)))
    parts = np.maximum(1, np.ceil(longest / apart)).astype(int)
    out = [points[np.unique(triangles)]]
    for n in np.unique(parts):
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        inside = i + j <= n
        u, v = (k[inside] / float(n) for k in (i, j))
        chosen = np.nonzero(parts == n)[0]
        for first in range(0, len(chosen), max(1, 2000000 // len(u))):
            some = chosen[first:first + max(1, 2000000 // len(u))]
            every = a[some][:, None] + (b - a)[some][:, None] * u[None, :, None] + (c - a)[some][:, None] * v[None, :, None]
            every = every.reshape(-1, 3)
            _, one = np.unique(np.floor(every / apart).astype(np.int64).dot([1, 1 << 20, 1 << 40]), return_index=True)      # one in each small cube is enough
            out.append(every[one])
    return np.concatenate(out)


def reached(free, seed):
    """The free cells that seed can walk to."""
    seed = seed & free
    count = 0
    while seed.sum() != count:
        count = seed.sum()
        for axis in range(3):
            shape = [1, 1, 1]
            shape[axis] = -1
            for way in (slice(None), slice(None, None, -1)):
                cut = [slice(None)] * 3
                cut[axis] = way
                cut = tuple(cut)
                place = np.arange(free.shape[axis]).reshape(shape)
                last = np.maximum.accumulate(np.where(seed[cut], place, -1), axis=axis)
                wall = np.maximum.accumulate(np.where(free[cut], -1, place), axis=axis)
                seed[cut] |= last > wall
    return seed


def shifts(a, value):
    """a moved by one cell each way along each axis; value comes in from outside."""
    wide = np.pad(a, 1, 'constant', constant_values=value)
    for axis in range(3):
        for way in (0, 2):
            cut = [slice(1, -1)] * 3
            cut[axis] = slice(way, wide.shape[axis] - 2 + way)
            yield wide[tuple(cut)]


def closed_field(points, triangles, cell):
    """(field in cells, positive inside, corner): everything that the air around cannot get to is solid; gaps under about two cells count as shut."""
    low = points.min(axis=0) - 5 * cell
    count = np.ceil((points.max(axis=0) + 5 * cell - low) / cell).astype(int) + 1
    samples = (spread_samples(points, triangles, .45 * cell) - low) / cell
    near = np.full(int(count.prod()), REACH)
    middle = np.floor(samples + .5).astype(int)
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            for k in (-1, 0, 1):
                at = middle + [i, j, k]
                far = np.sqrt(((samples - at) ** 2).sum(axis=1))
                close = far < REACH
                np.minimum.at(near, at[close].dot([count[1] * count[2], count[2], 1]), far[close])
    near = near.reshape(count)
    shell = near < SKIN
    shut = near < REACH - 1e-9
    seed = np.zeros(near.shape, bool)
    seed[0, 0, 0] = True
    outside = reached(~shut, seed)
    for _ in range(2):                                  # back to the skin
        outside = np.logical_or.reduce([outside] + list(shifts(outside, True))) & ~shell
    field = np.where(outside, SKIN - near, np.where(shell, SKIN - near, 2.))
    for _ in range(2):                                  # rounds the steps of the cells
        field = (2 * field + sum(shifts(field, -REACH)) / 3.) / 4.
    return field, low


def started(points, triangles, target, adaptivity):
    """(points, quads, facts) of about target quads over the mesh, at its own size and place."""
    a, b, c = (points[triangles[:, k]] for k in range(3))
    area = np.sqrt((np.cross(b - a, c - a) ** 2).sum(axis=1)).sum() / 2
    long_side = (points.max(axis=0) - points.min(axis=0)).max()
    if not long_side > 0:
        raise ValueError('start: the mesh has no size')
    cell = long_side / float(np.clip(long_side / (np.sqrt(area / (target / 4.)) / 3.2), *CELLS))
    field, low = closed_field(points, triangles, cell)
    out, quads, facts = quad_mesh.remesh(field, target, adaptivity)
    faces = quad_mesh.triangles_of(out, quads)
    deep, normals, going = np.zeros(len(out)), quad_mesh.point_normals(out, faces), np.ones(len(out), bool)
    for step in range(2, 9):                            # how thick it is under each point, up to four cells
        at = np.clip(np.floor(out - normals * step / 2. + .5).astype(int), 0, np.array(field.shape) - 1)
        going &= field[at[:, 0], at[:, 1], at[:, 2]] > 0
        deep[going] = step / 2.
    back = np.minimum(SKIN, .35 * deep)                 # from the skin back to the mesh, but never through a thin wall
    a, b = np.sort(faces, axis=1)[:, [0, 1]], np.sort(faces, axis=1)[:, [1, 2]]
    pairs = np.concatenate([a, b])
    for _ in range(4):                                  # neighbours go about as far
        least = back.copy()
        np.minimum.at(least, pairs[:, 0], back[pairs[:, 1]])
        np.minimum.at(least, pairs[:, 1], back[pairs[:, 0]])
        back = np.minimum(back, least + .15)
    for _ in range(3):
        out = out - quad_mesh.point_normals(out, faces) * back[:, None] / 3.
    return out * cell + low, quads, facts
