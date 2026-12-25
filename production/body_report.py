"""What sim_softbody reports about the end shape besides the contact pairs: pins, struts, volume, folded faces, crossings.

Plain Python on lists of positions and faces (2.7 and 3, no Houdini imports); sim_build reads them from the cooked nodes and
the parent checks the finished report with valid_body().  Faces have Houdini's winding (clockwise seen from outside).
"""
import math

import cloth_report
from cloth_report import _amount, _count, _keys, _r
from rigid_fit import cross, dot, fit, length, rotate, sub

KEYS = ('pins', 'edges', 'motion', 'contacts', 'struts', 'volume', 'faces', 'self_intersections', 'warnings')
VOLUME_KEYS = ('start', 'end', 'ratio', 'parts', 'smallest_part_ratio')
FACE_KEYS = ('count', 'turned', 'folded_edges')
CROSSING_KEYS = ('start', 'end', 'faces')
FOLDED = -.5         # neighbours whose normals are more than 120 degrees apart lie on each other
LOST_VOLUME = .8     # below this share of the start volume the body has caved in
MOVED = .0001        # m: a fixed point that moved further was not held
INSIDE = 1e-6        # shares of an edge and of a triangle: closer to their ends counts as touching, not crossing


def triangles(faces):
    """[(point, point, point, face number)]"""
    return [(f[0], f[k], f[k + 1], i) for i, f in enumerate(faces) for k in range(1, len(f) - 1)]


def is_closed(faces):
    """Every edge belongs to exactly two faces that run along it in opposite directions."""
    seen = {}
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            seen[(a, b)] = seen.get((a, b), 0) + 1
    return bool(seen) and all(n == 1 and seen.get((b, a)) == 1 for (a, b), n in seen.items())


def _volumes(tris, points, parts):
    out = [0.] * (max(parts) + 1)
    for a, b, c, _ in tris:
        out[parts[a]] += dot(points[a], cross(points[c], points[b])) / 6.
    return out


def volume(faces, start, end, parts):
    """Signed volumes (outward normals: positive) of the closed surface, None when it is open or has none at the start."""
    if not is_closed(faces):
        return None
    tris = triangles(faces)
    before, after = _volumes(tris, start, parts), _volumes(tris, end, parts)
    ratios = [b / a for a, b in zip(before, after) if abs(a) > 1e-15]
    if abs(sum(before)) < 1e-15 or not ratios:
        return None
    return {'start': round(sum(before), 9), 'end': round(sum(after), 9), 'ratio': _r(sum(after) / sum(before)),
            'parts': len(before), 'smallest_part_ratio': _r(min(ratios))}


def _normals(faces, points):
    out = []
    for f in faces:
        n = (0., 0., 0.)
        for k in range(1, len(f) - 1):
            c = cross(sub(points[f[k + 1]], points[f[0]]), sub(points[f[k]], points[f[0]]))
            n = (n[0] + c[0], n[1] + c[1], n[2] + c[2])
        size = length(n)
        out.append(tuple(v / size for v in n) if size > 1e-20 else None)
    return out


def face_changes(faces, start, end, parts):
    """turned: faces that point against their starting direction once the rotation of their whole part is taken out.
    folded_edges: edges whose two faces were at most 90 degrees apart and now lie folded onto each other."""
    members = {}
    for i, part in enumerate(parts):
        if part >= 0:
            members.setdefault(part, []).append(i)
    turn = dict((part, fit([start[i] for i in m], [end[i] for i in m])[0]) for part, m in members.items())
    before, after = _normals(faces, start), _normals(faces, end)
    turned = sum(1 for f, a, b in zip(faces, before, after) if a and b and dot(rotate(turn[parts[f[0]]], a), b) < 0)
    sides = {}
    for i, f in enumerate(faces):
        for a, b in zip(f, f[1:] + f[:1]):
            sides.setdefault((min(a, b), max(a, b)), []).append(i)
    folded = 0
    for pair in sides.values():
        if len(pair) == 2:
            a, b = pair
            if before[a] and before[b] and after[a] and after[b] and dot(before[a], before[b]) >= 0 and dot(after[a], after[b]) < FOLDED:
                folded += 1
    return {'count': len(faces), 'turned': turned, 'folded_edges': folded}


def _pierces(p, d, a, e1, e2):
    """The segment p + t d goes through the inside of the triangle a, a + e1, a + e2."""
    h = cross(d, e2)
    det = dot(e1, h)
    if abs(det) < 1e-20:
        return False
    s = sub(p, a)
    u = dot(s, h) / det
    if u <= INSIDE or u >= 1 - INSIDE:
        return False
    q = cross(s, e1)
    v = dot(d, q) / det
    if v <= INSIDE or u + v >= 1 - INSIDE:
        return False
    return INSIDE < dot(e2, q) / det < 1 - INSIDE


def crossings(faces, points):
    """(edge and face pairs that cut through each other without sharing a point, the numbers of the faces cut)."""
    tris, pairs = triangles(faces), sorted(cloth_report.edge_pairs(faces))
    if not tris or not pairs:
        return 0, set()
    low = [min(p[k] for p in points) for k in range(3)]
    span = max(max(p[k] for p in points) - low[k] for k in range(3))
    mean = sum(length(sub(points[a], points[b])) for a, b in pairs) / len(pairs)
    cell = max(mean, span / 128., 1e-9)

    def cells(corners):
        spans = [range(int((min(c[k] for c in corners) - low[k]) / cell), int((max(c[k] for c in corners) - low[k]) / cell) + 1)
                 for k in range(3)]
        return [(x, y, z) for x in spans[0] for y in spans[1] for z in spans[2]]
    grid, shapes = {}, []
    for index, (a, b, c, _) in enumerate(tris):
        pa = points[a]
        shapes.append((pa, sub(points[b], pa), sub(points[c], pa)))
        for key in cells((pa, points[b], points[c])):
            grid.setdefault(key, []).append(index)
    found, cut = set(), set()
    for number, (a, b) in enumerate(pairs):
        p, tested = points[a], set()
        d = sub(points[b], p)
        for key in cells((p, points[b])):
            for index in grid.get(key, ()):
                if index in tested:
                    continue
                tested.add(index)
                i, j, k, face = tris[index]
                if a in faces[face] or b in faces[face] or not _pierces(p, d, *shapes[index]):
                    continue
                found.add((number, face))
                cut.add(face)
    return len(found), cut


def self_intersections(faces, start, end):
    before, _ = crossings(faces, start)
    after, cut = crossings(faces, end)
    return {'start': before, 'end': after, 'faces': len(cut)}


def warnings(report):
    """What a reader should look at before using the shape, as fixed words."""
    contacts, volumes, crossed = report['contacts'], report['volume'], report['self_intersections']
    return [word for word, found in (
        ('fixed_points_moved', report['pins']['fixed_max_move'] > MOVED),
        ('turned_inside_out', bool(volumes) and volumes['smallest_part_ratio'] <= 0),
        ('volume_lost_over_20_percent', bool(volumes) and volumes['smallest_part_ratio'] < LOST_VOLUME),
        ('faces_folded', report['faces']['folded_edges'] > 0),
        ('self_intersections', crossed['end'] > crossed['start']),
        ('edge_stretched_over_50_percent', report['edges']['max_stretch'] > cloth_report.TORN),
        ('cuts_into_collider', bool(contacts['crossings'] or contacts['points_inside'])),
        ('still_moving', not report['motion']['settled'])) if found]


def _number(value):
    return type(value) in (int, float) and not math.isnan(value) and abs(value) <= 1e18


def valid_body(value, frame, struts):
    """The shape and the sanity of one sim_softbody report; struts: the node asked for interior struts."""
    if not _keys(value, KEYS) or not cloth_report.valid_shared(value, frame):
        return False
    volumes, faces, crossed = value['volume'], value['faces'], value['self_intersections']
    if not (_count(value['struts']) and value['struts'] > 0 if struts else value['struts'] is None):
        return False
    if volumes is not None and not (_keys(volumes, VOLUME_KEYS) and _count(volumes['parts']) and volumes['parts'] > 0
                                    and all(_number(volumes[k]) for k in VOLUME_KEYS)):
        return False
    if not (_keys(faces, FACE_KEYS) and all(_count(v) for v in faces.values()) and 0 < faces['count'] >= faces['turned']):
        return False
    if not (_keys(crossed, CROSSING_KEYS) and all(_count(v) for v in crossed.values())
            and (crossed['end'] > 0) == (crossed['faces'] > 0) and crossed['faces'] <= faces['count']):
        return False
    return _amount(value['pins']['fixed_max_move']) and value['warnings'] == warnings(value)
