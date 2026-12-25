"""assembly_job GLB export, optional morph target NORMAL deltas (worker, Python 2.7).

With export.morph_normals true, every morph target also gets NORMAL deltas, one per output vertex, so that the base
NORMAL plus the delta is the unit normal of the morphed shape. Blend Shapes only move P, so the morphed normals are
computed again with a temporary Normal SOP after the morph's shape node.

The assembly scene is loaded from geometry files, so the Normal SOP that made the base normals is not in it, and its
settings are not stored. They are recovered instead: temporary Normal SOPs with candidate settings (Add Normals to:
points or vertices; cusp angle; weighting method) recompute the base normals, and every candidate whose result matches
the stored base normals within NORMAL_MATCH is kept. Each kept candidate then computes the morphed normals. When they
all agree within NORMAL_MATCH, that result is used; when they disagree, the settings cannot be told apart from the
base normals and the export is refused instead of guessing. A mesh without base normals is refused as well.

Output vertices are split by the same (point, uv, uv2, normal) key as the base mesh, and each takes the morphed normal
of the base corner that created it, so vertex normals can differ between the copies of one point. The settings kept
and the agreement are reported.

"turn" needs no Normal SOP, so it also fits normals of other tools, custom ones included: each base normal is turned by
the smallest rotation that takes the area weighted direction of the faces around its point, on the base shape, to the
one on the morphed shape. Points in one place that face the same way (the vertices a GLB splits at uv seams) count
together, so no seam appears.
"""
import math

from assembly_glb import _attribute, _polygons, _value

NORMAL_MATCH = 1e-4
ADD_NORMALS_TO = {'vertices': 'typevertex', 'points': 'typepoint'}
WEIGHTING = {'uniform': 0, 'angle': 1, 'area': 2}
SETTING_KEYS = set(('add_normals_to', 'cusp_angle', 'weighting'))


def validate_settings(value):
    """Explicit Normal SOP settings of the base normals; InputError says where. Defaults are the Normal SOP defaults."""
    from input_errors import InputError
    where = 'export.morph_normals'
    if set(value) - SETTING_KEYS:
        raise InputError(where, 'takes add_normals_to, cusp_angle and weighting')
    kind = value.get('add_normals_to', 'vertices')
    if kind not in ADD_NORMALS_TO:
        raise InputError(where + '.add_normals_to', 'needs "vertices" or "points"')
    cusp = value.get('cusp_angle', 60.)
    if isinstance(cusp, bool) or not isinstance(cusp, (int, float)) or not 0 <= cusp <= 180:
        raise InputError(where + '.cusp_angle', 'needs a number from 0 to 180')
    weighting = value.get('weighting', 'angle')
    if weighting not in WEIGHTING:
        raise InputError(where + '.weighting', 'needs "angle", "uniform" or "area"')
    return {'add_normals_to': str(kind), 'cusp_angle': float(cusp), 'weighting': str(weighting)}


TURN = 'turn'
SAME_PLACE = 6  # decimals (m)


def turned_normals(polygons, base, moved, points, normals):
    """Unit normals (flat, one per output vertex of points) turned with the surface from base to moved."""
    from rigid_fit import cross, dot, length, rotate, sub

    def facings(places):
        out = [(0., 0., 0.)] * len(places)
        for f in polygons:
            total = (0., 0., 0.)
            for k in range(1, len(f) - 1):
                c = cross(sub(places[f[k]], places[f[0]]), sub(places[f[k + 1]], places[f[0]]))
                total = tuple(a + b for a, b in zip(total, c))
            for p in f:
                out[p] = tuple(a + b for a, b in zip(out[p], total))
        return out

    before, after = facings(base), facings(moved)
    places = {}
    for p in set(points):
        places.setdefault(tuple(round(v, SAME_PLACE) + 0. for v in base[p]), []).append(p)
    turns = {}
    for together in places.values():
        for p in together:
            alike = [q for q in together if q == p or dot(before[p], before[q]) > 0]
            old, new = [tuple(sum(side[q][k] for q in alike) for k in range(3)) for side in (before, after)]
            a, b = length(old), length(new)
            if old == new or not a or not b:
                continue
            old, new = tuple(v / a for v in old), tuple(v / b for v in new)
            real = 1 + dot(old, new)
            if real < 1e-9:  # straight over: no axis is the smallest turn
                continue
            q = tuple(cross(old, new)) + (real,)
            size = math.sqrt(sum(v * v for v in q))
            turns[p] = tuple(v / size for v in q)
    out = []
    for i, p in enumerate(points):
        n = tuple(normals[3 * i:3 * i + 3])
        out.extend(rotate(turns[p], n) if p in turns else n)
    return out


def _turned(hou, obj, name, pairs, mesh, info, cook, geo, base_topology):
    from assembly_spec import node_name
    from cloth_report import triples
    base, deltas = triples(geo.pointFloatAttribValues('P')), []
    for morph, _ in pairs:
        shape = obj.node(node_name(morph))
        if shape is None:
            raise ValueError('morph_normals: shape node of morph %s is missing' % morph)
        shaped = cook(shape, 'morph %s of %s' % (morph, name))
        if _topology(shaped) != base_topology:
            raise ValueError('morph_normals: morph %s changes the topology' % morph)
        moved = triples(shaped.pointFloatAttribValues('P'))
        normals = turned_normals(base_topology[1], base, moved, info['points'], mesh['normals'])
        deltas.append([m - b for m, b in zip(normals, mesh['normals'])])
    mesh['target_normals'] = deltas
    info['normal_offsets'] = list(zip([m for m, _ in pairs], deltas))
    return {'settings_from': TURN, 'morphs': [m for m, _ in pairs]}


def _explicit(settings):
    return {'normal_sop': 'normal', 'type': ADD_NORMALS_TO[settings.get('add_normals_to', 'vertices')],
            'cusp_angle': settings.get('cusp_angle', 60.), 'method': WEIGHTING[settings.get('weighting', 'angle')], 'normalize': True}
TYPES = ('typevertex', 'typepoint')
METHODS = (1, 0, 2)
CUSPS = (60.,) + tuple(float(a) for a in range(0, 181, 5) if a != 60) + (22.5, 25., 35.)


def output_corners(info):
    """For each output vertex, the (point, linear corner) of the base corner that created it (triangulate order)."""
    corners, keys = info['corners'], info['keys']
    polygons = info['polygons']
    seen, reps = set(), []
    corner = 0
    for polygon, cs in zip(polygons, corners):
        for point, c in zip(polygon, cs):
            key = (point, None if keys is None else keys[corner])
            corner += 1
            if key not in seen:
                seen.add(key)
                reps.append((point, c))
    if len(reps) != len(info['points']) or [p for p, _ in reps] != list(info['points']):
        raise ValueError('output vertices could not be matched to polygon corners')
    return reps


def unit_normals(geo, reps, label):
    """Unit normals of the given corners, flat; ValueError when the geometry has none or a zero normal."""
    owner, size, flat = _attribute(geo, 'N', 3)
    if owner is None:
        raise ValueError('%s has no N attribute' % label)
    out = []
    for point, corner in reps:
        n = _value(owner, size, flat, 3, point, corner)
        length = math.sqrt(sum(x * x for x in n))
        if not length >= 1e-12:
            raise ValueError('%s has a zero or invalid normal' % label)
        out.extend(x / length for x in n)
    return out


def _topology(geo):
    polygons, _ = _polygons(geo, 'morph shape')
    return len(geo.points()), polygons


def _normal_sop(hou, obj, upstream, settings):
    node = obj.createNode('normal', run_init_scripts=False)
    node.setFirstInput(upstream)
    node.parm('type').set(settings['type'])
    node.parm('cuspangle').set(settings['cusp_angle'])
    node.parm('method').set(settings['method'])
    node.parm('normalize').set(1)
    node.parm('reverse').set(0)
    return node


def _candidates():
    for kind in TYPES:
        for method in METHODS:
            for cusp in CUSPS:
                yield {'normal_sop': 'normal', 'type': kind, 'cusp_angle': cusp, 'method': method, 'normalize': True}


def _difference(a, b):
    return max([abs(x - y) for x, y in zip(a, b)] or [0.])


def _normals_with(hou, obj, upstream, settings, reps, cook, label):
    node = _normal_sop(hou, obj, upstream, settings)
    try:
        return unit_normals(cook(node, label), reps, label), node
    except Exception:
        node.destroy()
        raise


def add_morph_normals(hou, geo, source, obj, name, pairs, mesh, info, cook, explicit=None):
    """Add mesh['target_normals'] and info['normal_offsets']; returns the normal settings used or kept.

    explicit: validated settings given in export.morph_normals, 'turn', or None to recover them from the base normals."""
    if mesh.get('normals') is None:
        raise ValueError('morph_normals needs base normals (N) on the mesh')
    base_topology = _topology(geo)
    if explicit == TURN:
        return _turned(hou, obj, name, pairs, mesh, info, cook, geo, base_topology)
    reps = output_corners(info)
    if isinstance(explicit, dict):
        settings = _explicit(explicit)
        got, node = _normals_with(hou, obj, source, settings, reps, cook, 'morph normals of ' + name)
        node.destroy()
        error = _difference(got, mesh['normals'])
        if error > NORMAL_MATCH:
            raise ValueError('morph_normals: the given Normal SOP settings do not reproduce the base normals '
                             '(differ by %.6g)' % error)
        kept = [(settings, error)]
    else:
        kept = _matching(hou, obj, source, reps, mesh, cook, name)
    return _deltas(hou, obj, name, pairs, mesh, info, cook, reps, base_topology, kept, isinstance(explicit, dict))


def _matching(hou, obj, source, reps, mesh, cook, name):
    kept = []
    for settings in _candidates():
        try:
            got, node = _normals_with(hou, obj, source, settings, reps, cook, 'morph normals of ' + name)
        except ValueError:
            continue
        node.destroy()
        error = _difference(got, mesh['normals'])
        if error <= NORMAL_MATCH:
            kept.append((settings, error))
    if not kept:
        raise ValueError('morph_normals: no Normal SOP settings reproduce the base normals; use '
                         '"morph_normals": "turn" when they were not made by a Normal SOP')
    return kept


def _deltas(hou, obj, name, pairs, mesh, info, cook, reps, base_topology, kept, explicit):
    from assembly_spec import node_name
    shapes = []
    for morph, _ in pairs:
        shape = obj.node(node_name(morph))
        if shape is None:
            raise ValueError('morph_normals: shape node of morph %s is missing' % morph)
        shapes.append((morph, shape))
    results = []  # per kept candidate: [morphed normals per morph]
    for settings, _ in kept:
        per_morph = []
        for morph, shape in shapes:
            node = _normal_sop(hou, obj, shape, settings)
            try:
                shaped = cook(node, 'morph %s normals of %s' % (morph, name))
                if _topology(shaped) != base_topology:
                    raise ValueError('morph_normals: morph %s changes the topology' % morph)
                per_morph.append(unit_normals(shaped, reps, 'morph %s' % morph))
            finally:
                node.destroy()
        results.append(per_morph)
    spread = 0.
    for other in results[1:]:
        for a, b in zip(results[0], other):
            spread = max(spread, _difference(a, b))
    if spread > NORMAL_MATCH and not explicit:
        kinds = sorted(set(settings['type'] for settings, _ in kept))
        raise ValueError('morph_normals: the base normals fit %d Normal SOP settings (%s) that give different morphed '
                         'normals (differ by %.6g); the settings cannot be recovered, give them in export.morph_normals'
                         % (len(kept), ', '.join(kinds), spread))
    deltas = [[m - b for m, b in zip(morphed, mesh['normals'])] for morphed in results[0]]
    mesh['target_normals'] = deltas
    info['normal_offsets'] = list(zip([m for m, _ in pairs], deltas))
    return {'settings_from': 'request' if explicit else 'base normals', 'settings': kept[0][0],
            'base_match_max_error': kept[0][1], 'settings_kept_count': len(kept),
            'morphed_normals_spread': spread, 'morphs': [m for m, _ in pairs]}
