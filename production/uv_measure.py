"""How good a uv layout is: islands, used share of the 0-1 square, overlap, stretch and seam length, in plain Python.

Everything works on lists, so the worker (Python 2.7) and the parent (Python 3) measure alike and no Houdini is needed.
faces: point numbers of every polygon; rings: the uv corners of every polygon, in the same order; points: positions.
"""
import math

GRID = 512          # texels per side of the square the use and the overlap are counted on
WELD = 5            # digits after the point at which two uv corners are the same corner
STRETCH = 2.        # a triangle is stretched when its texels are this much longer one way, or this far from the mean size
TINY = 1e-12


def _r(value):
    return round(float(value), 6)


def fan(faces):
    """(face, corner, corner, corner) of the triangles of every polygon."""
    return [(f, 0, k, k + 1) for f, face in enumerate(faces) for k in range(1, len(face) - 1)]


def _key(corner):
    return round(corner[0], WELD) + 0., round(corner[1], WELD) + 0.


def edges(faces, rings):
    """{(low point, high point): [(face, uv at low, uv at high)]} of the mesh."""
    out = {}
    for f, (face, ring) in enumerate(zip(faces, rings)):
        for k, a in enumerate(face):
            n = (k + 1) % len(face)
            b = face[n]
            if a != b:
                one, two = _key(ring[k]), _key(ring[n])
                out.setdefault((min(a, b), max(a, b)), []).append((f, one, two) if a < b else (f, two, one))
    return out


def islands(faces, rings):
    """Island number of every face, largest uv area first: faces are together when they share an edge and its uv."""
    root = list(range(len(faces)))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i
    for uses in edges(faces, rings).values():
        first = {}
        for f, one, two in uses:
            other = first.setdefault((one, two), f)
            root[find(f)] = find(other)
    area = {}
    for f, ring in enumerate(rings):
        area[find(f)] = area.get(find(f), 0.) + abs(ring_area(ring))
    order = dict((k, i) for i, k in enumerate(sorted(area, key=lambda k: (-area[k], k))))
    return [order[find(f)] for f in range(len(faces))]


def ring_area(ring):
    return sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(ring, ring[1:] + ring[:1])) / 2.


def seams(faces, rings):
    """Point pairs of the edges that are cut: two faces meet there but not in the uv.  Open borders are no seams."""
    return [pair for pair, uses in sorted(edges(faces, rings).items()) if len(set(u[1:] for u in uses)) > 1]


def _distance(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _crossing(a, b, y):
    """x of the line a-b at height y, the same number whichever way round the edge is given."""
    if a > b:
        a, b = b, a
    return a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])


def raster(faces, rings, size=GRID):
    """(share of the square with a face on it, share of the used texels that carry more than one face).

    A texel counts when its middle lies in a triangle; edges belong to one side only, so neighbours do not overlap."""
    rows = [bytearray(size) for _ in range(size)]
    used = doubled = 0
    for f, i, j, k in fan(faces):
        t = [(rings[f][c][0] * size - .5, rings[f][c][1] * size - .5) for c in (i, j, k)]
        low, high = min(p[1] for p in t), max(p[1] for p in t)
        for y in range(max(0, int(math.ceil(low))), min(size, int(math.ceil(high)))):
            cut = [_crossing(a, b, y) for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])) if min(a[1], b[1]) <= y < max(a[1], b[1])]
            if len(cut) != 2:
                continue
            left, right = max(0, int(math.ceil(min(cut)))), min(size, int(math.ceil(max(cut))))
            if right > left:
                span = rows[y][left:right]
                free = span.count(b'\x00')
                used += free
                doubled += span.count(b'\x01')
                rows[y][left:right] = bytearray(b'\x01' * len(span)) if free == len(span) else bytearray(2 if v else 1 for v in span)
    return used / float(size * size), doubled / float(max(1, used))


def stretch(faces, rings, points):
    """[stretch of every face]: 1 none; how many times longer one way than the other, or away from the mean texel size."""
    rows, area, space = [], 0., 0.
    for f, i, j, k in fan(faces):
        p, q, r = [points[faces[f][c]] for c in (i, j, k)]
        a, b, c = [rings[f][n] for n in (i, j, k)]
        e, g = [q[n] - p[n] for n in range(3)], [r[n] - p[n] for n in range(3)]
        size = math.sqrt(sum(v * v for v in e))
        if size < TINY:
            continue
        x = sum(u * v for u, v in zip(e, g)) / size
        y = math.sqrt(max(0., sum(v * v for v in g) - x * x))
        if y < TINY:
            continue
        # the uv as a linear map of the flat triangle (0,0) (size,0) (x,y)
        ua, va = (b[0] - a[0]) / size, (b[1] - a[1]) / size
        ub, vb = (c[0] - a[0] - ua * x) / y, (c[1] - a[1] - va * x) / y
        det, total = abs(ua * vb - ub * va), ua * ua + va * va + ub * ub + vb * vb
        root = math.sqrt(max(0., total * total / 4. - det * det))
        big, small = math.sqrt(total / 2. + root), math.sqrt(max(0., total / 2. - root))
        rows.append((f, size * y / 2., det, big, small))
        area += size * y / 2.
        space += det * size * y / 2.
    mean = space / area if area > 0 else 0.
    out = [1.] * len(faces)
    for f, _, det, big, small in rows:
        if small < TINY or mean < TINY:
            out[f] = 1000.
            continue
        off = math.sqrt(det / mean)
        out[f] = min(1000., max(out[f], big / small, off, 1. / off))
    return out


def face_areas(faces, points):
    out = [0.] * len(faces)
    for f, i, j, k in fan(faces):
        p, q, r = [points[faces[f][c]] for c in (i, j, k)]
        e, g = [q[n] - p[n] for n in range(3)], [r[n] - p[n] for n in range(3)]
        out[f] += .5 * math.sqrt((e[1] * g[2] - e[2] * g[1]) ** 2 + (e[2] * g[0] - e[0] * g[2]) ** 2 + (e[0] * g[1] - e[1] * g[0]) ** 2)
    return out


def measure(faces, rings, points):
    """The numbers of one layout.

    usage      share of the 0-1 square that carries a face
    overlap    share of the used texels that carry more than one face
    stretched  share of the surface whose texels are more than STRETCH times too long, too large or too small
    seam_length  metres of cut edges
    empty_faces  faces without area in the uv
    outside    True when a corner leaves the square
    score      usage less what spoils it; only for ranking patterns of the same mesh"""
    usage, overlap = raster(faces, rings)
    areas, factors = face_areas(faces, points), stretch(faces, rings, points)
    whole = sum(areas) or 1.
    cut = sum(_distance(points[a], points[b]) for a, b in seams(faces, rings))
    stretched = sum(a for a, s in zip(areas, factors) if s > STRETCH) / whole
    corners = [c for ring in rings for c in ring]
    outside = min(min(c) for c in corners) < -1e-4 or max(max(c) for c in corners) > 1.0001
    empty = sum(1 for ring in rings if abs(ring_area(ring)) < TINY)
    score = usage - .5 * stretched - 5. * overlap - .01 * cut / math.sqrt(whole) - (1. if empty or outside else 0.)
    return {'islands': max(islands(faces, rings)) + 1, 'usage': _r(usage), 'overlap': _r(overlap), 'stretched': _r(stretched),
            'seam_length': _r(cut), 'empty_faces': empty, 'outside': outside, 'score': _r(score)}
