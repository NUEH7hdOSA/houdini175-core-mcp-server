"""How much of a mesh is quads, and how far a light copy is from the shape it came from.

The functions take plain lists and a nearest() function, so they work with hou.Geometry in the worker and with a small
search in the tests: nearest(point) -> (face number, distance, value at that place or None).  Python 2.7 and 3, no Houdini
imports.
"""
from rigid_fit import dot, length
from sculpt_build import normals

FLIPPED = -.2     # cosine: a face that looks this far away from the surface under it has turned over
DEVIATION = ('max', 'mean', 'max_percent')
SHIFT = ('p95', 'max')


def _r(value):
    return round(float(value), 9)


def sides(faces):
    """{'quads', 'triangles', 'others', 'quad_share'}."""
    quads, triangles = sum(1 for f in faces if len(f) == 4), sum(1 for f in faces if len(f) == 3)
    return {'quads': quads, 'triangles': triangles, 'others': len(faces) - quads - triangles,
            'quad_share': _r(float(quads) / max(1, len(faces)))}


def centres(faces, points):
    return [tuple(sum(points[i][k] for i in f) / float(len(f)) for k in range(3)) for f in faces]


def spread(count, most):
    """At most about `most` numbers below count, evenly spread."""
    return range(0, count, max(1, -(-count // most)))


def size_of(points):
    return max(max(p[k] for p in points) - min(p[k] for p in points) for k in range(3))


def share_value(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def compare(old, new, near_old, near_new, uvs=None, most=4000):
    """old, new: (faces, points). near_old also gives the uv of the old surface when uvs, the mean uv of every new face, is
    given.  Distances go both ways: from the new points and face centres to the old surface, and from the old points to the
    new surface, so a lost horn counts as much as a new bump."""
    faces, points = new
    old_normals, new_normals, middle = normals(*old), normals(faces, points), centres(faces, points)
    away, flipped, shifts, under = [], 0, [], {}
    for i in spread(len(points), most):
        away.append(near_old(points[i])[1])
    for i in spread(len(faces), most):
        face, far, value = near_old(middle[i])
        away.append(far)
        under[i] = face
        a, b = old_normals[face], new_normals[i]
        flipped += dot(a, b) < FLIPPED * length(a) * length(b)
        if uvs is not None and value is not None:
            shifts.append(((value[0] - uvs[i][0]) ** 2 + (value[1] - uvs[i][1]) ** 2) ** .5)
    for i in spread(len(old[1]), most):
        away.append(near_new(old[1][i])[1])
    size = size_of(old[1])
    return {'deviation': {'max': _r(max(away)), 'mean': _r(sum(away) / len(away)),
                          'max_percent': _r(100. * max(away) / size) if size else 0.},
            'flipped_faces': int(flipped),
            'uv_shift': {'p95': _r(share_value(shifts, .95)), 'max': _r(max(shifts))} if shifts else None}, under
