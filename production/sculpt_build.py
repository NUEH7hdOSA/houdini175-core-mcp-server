"""Worker check of the cooked sculpting nodes, the report the client reads, and the parent's check of that report.

The measuring functions take plain lists of points and faces.  Python 2.7 and 3; hou is only touched through objects
passed in.
"""
import json
import math
import re

import cloth_report
from body_report import is_closed
from rigid_fit import cross, dot, length, sub
from sculpt_spec import KINDS, PARAMS, VOXEL_KINDS, stroke_names, uv_names, uv_seeds
from sculpt_vex import MASK
from sop_catalog import VOXEL_LIMIT
import uv_measure

FEW = 6             # points a stroke must at least touch to have a shape
COMMON = ('id', 'type', 'points', 'faces', 'bounds_min', 'bounds_max', 'warnings')
CHANGE = ('edge_length', 'max_move', 'moved_points', 'folded_faces')
KEYS = {'sculpt': CHANGE + ('strokes', 'mask'), 'sculpt_mirror': CHANGE + ('max_miss',), 'sculpt_detail': CHANGE,
        'voxel_build': ('closed', 'parts', 'volume', 'inputs_closed', 'voxels_across'),
        'voxel_remesh': ('closed', 'parts', 'volume', 'inputs_closed', 'voxels_across'),
        'uv_auto': ('seed', 'usage', 'islands', 'overlap', 'stretched', 'seam_length', 'uv_min', 'uv_max', 'uv_area', 'faces_without_uv_area', 'patterns')}
PATTERN_KEYS = ('seed', 'usage', 'islands', 'overlap', 'stretched', 'seam_length', 'empty_faces', 'outside', 'score', 'same_as')
STROKE_KEYS = ('brush', 'touched', 'max_move', 'snap_distance', 'edge_length')


def _r(value):
    return round(float(value), 6)


def normals(faces, points):
    out = []
    for f in faces:
        n = (0., 0., 0.)
        for k in range(1, len(f) - 1):
            c = cross(sub(points[f[k + 1]], points[f[0]]), sub(points[f[k]], points[f[0]]))
            n = (n[0] + c[0], n[1] + c[1], n[2] + c[2])
        out.append(n)
    return out


def folded(faces, before, after):
    """Faces that now look the other way than their neighbours do: they turned over by more than 120 degrees."""
    count = 0
    for a, b in zip(normals(faces, before), normals(faces, after)):
        size = length(a) * length(b)
        count += size > 1e-24 and dot(a, b) < -.5 * size
    return count


def point_edges(count, faces, points):
    """Mean length of the edges at each point."""
    total, number = [0.] * count, [0] * count
    for a, b in cloth_report.edge_pairs(faces):
        far = length(sub(points[a], points[b]))
        for i in (a, b):
            total[i] += far
            number[i] += 1
    return [t / n if n else 0. for t, n in zip(total, number)]


def mean(values):
    return sum(values) / len(values) if values else 0.


def change(faces, before, after):
    moves = [length(sub(a, b)) for a, b in zip(before, after)]
    return {'edge_length': _r(mean([e for e in point_edges(len(before), faces, before) if e])), 'max_move': _r(max(moves)),
            'moved_points': sum(1 for m in moves if m > 1e-7), 'folded_faces': folded(faces, before, after)}


def volume(faces, points):
    return sum(dot(points[f[0]], cross(points[f[k + 1]], points[f[k]])) for f in faces for k in range(1, len(f) - 1)) / 6.


ALIKE = .02         # of the square: islands whose boxes differ less than this lie in the same place


def _boxes(faces, rings):
    out = {}
    for isle, ring in zip(uv_measure.islands(faces, rings), rings):
        low, high = [min(c[k] for c in ring) for k in (0, 1)], [max(c[k] for c in ring) for k in (0, 1)]
        old = out.get(isle)
        out[isle] = low + high if old is None else [min(old[0], low[0]), min(old[1], low[1]), max(old[2], high[0]), max(old[3], high[1])]
    return list(out.values())


def _alike(one, two):
    """The same boxes in the same places, whichever island lies in which: a user sees no other layout."""
    left = list(two)
    for box in one:
        match = next((k for k, other in enumerate(left) if all(abs(a - b) <= ALIKE for a, b in zip(box, other))), None)
        if match is None:
            return False
        del left[match]
    return not left


def uv_patterns(faces, points, seeds, layouts):
    """[numbers of every layout] of one mesh; one that looks like an earlier layout names its seed in same_as."""
    out, known = [], []
    for seed, rings in zip(seeds, layouts):
        boxes = _boxes(faces, rings)
        same = next((other for other, theirs in known if len(theirs) == len(boxes) and _alike(boxes, theirs)), None)
        if same is None:
            known.append((seed, boxes))
        out.append(dict(uv_measure.measure(faces, rings, points), seed=seed, same_as=same))
    return out


def best_pattern(patterns):
    """Index of the highest score among the layouts that differ; the earlier one of equals."""
    return max((i for i, q in enumerate(patterns) if q['same_as'] is None), key=lambda i: (patterns[i]['score'], -i))


def uv_report(patterns, pick, rings):
    flat = [c for ring in rings for c in ring]
    out = dict((k, patterns[pick][k]) for k in ('seed', 'usage', 'islands', 'overlap', 'stretched', 'seam_length'))
    return dict(out, uv_min=[_r(min(c[k] for c in flat)) for k in (0, 1)], uv_max=[_r(max(c[k] for c in flat)) for k in (0, 1)],
                uv_area=_r(sum(abs(uv_measure.ring_area(r)) for r in rings)), faces_without_uv_area=patterns[pick]['empty_faces'], patterns=patterns)


def baked_nodes(graph):
    """The sculpt_detail nodes the bake block draws per texel: the mesh under them may be as coarse as it likes."""
    nodes = dict((n['id'], n) for n in graph['nodes'])
    source = dict((l['dst'], l['src']) for l in graph['connections'] if l['input'] == 0)
    found, at = [], graph['bake']['high'] if 'bake' in graph else None
    while at is not None and nodes[at]['type'] == 'sculpt_detail':
        found.append(at)
        at = source[at]
    return found


def warnings(node, info, baked=False):
    kind, p, out = node['type'], node['params'], []
    if kind == 'sculpt':
        for i, (stroke, said) in enumerate(zip(p['strokes'], info['strokes'])):
            name = 'strokes[%d]_' % i
            if said['touched'] == 0:
                out.append(name + 'touched_nothing')
            elif said['touched'] < FEW or stroke['radius'] < 1.5 * said['edge_length']:
                out.append(name + 'finer_than_the_mesh')
            if stroke['snap'] and said['snap_distance'] > max(stroke['radius'], 4 * said['edge_length']):
                out.append(name + 'path_far_from_surface')
    if kind in ('sculpt', 'sculpt_mirror', 'sculpt_detail'):
        if info['folded_faces']:
            out.append('folded_faces')
        if info['max_move'] == 0 and (kind != 'sculpt' or any(s['brush'] not in ('mask', 'unmask') for s in p['strokes'])):
            out.append('nothing_moved')
    if kind == 'sculpt_mirror' and info['max_miss'] > 2 * info['edge_length']:
        out.append('shape_before_is_not_symmetric')
    if kind == 'sculpt_detail' and not baked and p['size'] < 3 * info['edge_length']:
        out.append('finer_than_the_mesh')
    if kind in VOXEL_KINDS:
        if not info['closed']:
            out.append('not_closed')
        if not all(info['inputs_closed']):
            out.append('input_not_closed')
        if info['parts'] > 1:
            out.append('several_parts')
    if kind == 'uv_auto':
        if info['faces_without_uv_area']:
            out.append('faces_without_uv_area')
        if min(info['uv_min']) < -1e-4 or max(info['uv_max']) > 1.0001:
            out.append('uv_outside_0_1')
        if info['overlap'] > .001:
            out.append('uv_overlap')
        if info['stretched'] > .1:
            out.append('uv_stretched')
    return out


# ---- worker -------------------------------------------------------------------------------------------------------

def _faces(hou, geo, label):
    faces = []
    for prim in geo.prims():
        if prim.type() != hou.primType.Polygon or not prim.isClosed():
            raise ValueError('%s must hold closed polygons only' % label)
        faces.append([v.point().number() for v in prim.vertices()])
    if not faces:
        raise ValueError('%s holds no faces' % label)
    return faces


def _positions(geo):
    return cloth_report.triples(geo.pointFloatAttribValues('P'))


def _rings(geo):
    """The uv corners of every face, by vertex number: after polyextrude with a back the values do not lie in the order of the faces."""
    values, size = geo.vertexFloatAttribValues('uv'), geo.findVertexAttrib('uv').size()
    return [[(values[size * k], values[size * k + 1]) for k in (v.linearNumber() for v in prim.vertices())] for prim in geo.prims()]


def _strokes(item, subnet, faces, start):
    out, before = [], start
    edges = point_edges(len(start), faces, start)
    for i, stroke in enumerate(item['params']['strokes']):
        path, name, even = stroke_names(i)
        geo = subnet.node(name).geometry()
        after = _positions(subnet.node(even).geometry() if stroke['brush'] == 'smooth' else geo)
        touched = [k for k, w in enumerate(geo.pointFloatAttribValues('sc_weight')) if w > .001]
        near = touched or range(len(edges))
        out.append({'brush': stroke['brush'], 'touched': len(touched), 'edge_length': _r(mean([edges[k] for k in near])),
                    'max_move': _r(max(length(sub(a, b)) for a, b in zip(before, after))),
                    'snap_distance': _r(subnet.node(path).geometry().floatAttribValue('sc_snap'))})
        before = after
    return out


def _mask(geo):
    if geo.findPointAttrib(MASK) is None:
        return None
    values = geo.pointFloatAttribValues(MASK)
    return {'painted_points': sum(1 for v in values if v > .001), 'max': _r(max(values)), 'mean': _r(mean(values))}


def _check_voxels(p, feeds):
    size = max(max(g.boundingBox().sizevec()) for g in feeds) + 2 * abs(p['grow'])
    if size / p['voxel_size'] > VOXEL_LIMIT:
        raise ValueError('is %.1f voxels across, at most %d: raise voxel_size to at least %.4g'
                         % (size / p['voxel_size'], VOXEL_LIMIT, size / VOXEL_LIMIT))
    return _r(size / p['voxel_size'])


def check_sculpt_cook(hou, item, subnet, baked=False):
    """Check the inputs, cook the subnet, compare topology and measure."""
    kind, p = item['type'], item['params']
    feeds = [n.geometry() for n in subnet.inputs()]
    if any(g is None for g in feeds):
        raise ValueError('an input did not cook')
    shapes = [(_faces(hou, g, 'input %d' % i), _positions(g)) for i, g in enumerate(feeds)]
    across = _check_voxels(p, feeds) if kind in VOXEL_KINDS else None
    if kind == 'sculpt_mirror' and (shapes[0][0] != shapes[1][0] or len(shapes[0][1]) != len(shapes[1][1])):
        raise ValueError('inputs 0 and 1 need the same points and faces: the shape after and before the change')
    if kind == 'sculpt_detail' and p['coords'] == 'uv' and feeds[0].findVertexAttrib('uv') is None and feeds[0].findPointAttrib('uv') is None:
        raise ValueError('coords uv needs a uv on input 0 (uv_auto makes one)')
    if kind == 'sculpt_detail' and p['mask'] != 'off' and feeds[0].findPointAttrib(MASK) is None:
        raise ValueError('mask %s needs a painted mask: a sculpt node with brush mask or mask_group before it' % p['mask'])
    try:
        subnet.cook(force=True)
    except hou.Error:
        pass  # the failing inner node is named below
    for node in subnet.children():
        if node.errors():
            raise ValueError('%s failed: %s' % (node.name(), ' | '.join(' '.join(e.split()) for e in node.errors())[:500]))
    out = subnet.geometry()
    if not out.prims():
        raise ValueError('made no surface: the shape is thinner than a voxel, open, or taken away completely')
    faces, after = _faces(hou, out, 'result'), _positions(out)
    if any(math.isnan(v) or math.isinf(v) for q in after for v in q):
        raise ValueError('gave points without a place')
    box = out.boundingBox()
    info = {'id': item['id'], 'type': kind, 'points': len(after), 'faces': len(faces),
            'bounds_min': [_r(v) for v in box.minvec()], 'bounds_max': [_r(v) for v in box.maxvec()]}
    if kind in VOXEL_KINDS:
        if len(after) > p['max_points']:
            raise ValueError('made %d points (declared max_points %d): raise voxel_size' % (len(after), p['max_points']))
        info.update(closed=is_closed(faces), parts=len(set(cloth_report.part_of_points(len(after), faces))),
                    volume=_r(volume(faces, after)), inputs_closed=[is_closed(f) for f, _ in shapes], voxels_across=across)
    else:
        if faces != shapes[0][0] or len(after) != len(shapes[0][1]):
            raise ValueError('changed the points or faces')
    if kind == 'uv_auto':
        attrib = out.findVertexAttrib('uv')
        if attrib is None or after != shapes[0][1]:
            raise ValueError('gave no vertex uv or moved points')
        layouts = [_rings(subnet.node(name).geometry()) for name in uv_names(p)]
        patterns = uv_patterns(faces, after, uv_seeds(p), layouts)
        pick = best_pattern(patterns)
        if pick:
            item['pick'] = pick  # inner_nodes() then describes the subnet as it is saved
            subnet.node('pick').parm('input').set(pick)
            subnet.cook(force=True)
            out = subnet.geometry()
        if _rings(out) != layouts[pick] or _faces(hou, out, 'result') != faces or _positions(out) != after:
            raise ValueError('the picked pattern did not reach the output')
        info.update(uv_report(patterns, pick, layouts[pick]))
        item['layouts'] = (faces, after, pick, [(q['seed'], rings) for q, rings in zip(patterns, layouts) if q['same_as'] is None])
    elif kind not in VOXEL_KINDS:
        info.update(change(faces, shapes[1 if kind == 'sculpt_mirror' else 0][1], after))
    if kind == 'sculpt':
        info.update(strokes=_strokes(item, subnet, faces, shapes[0][1]), mask=_mask(out))
    if kind == 'sculpt_mirror':
        info['max_miss'] = _r(max(subnet.node('copy').geometry().pointFloatAttribValues('sc_miss')))
    info['warnings'] = warnings(item, info, baked)
    return info


def checked_sculpt(hou, item, subnet, baked=False):
    """check_sculpt_cook, with every refusal in the one-line form worker_sculpt_error() hands to the reply."""
    try:
        return check_sculpt_cook(hou, item, subnet, baked)
    except ValueError as refused:
        raise ValueError('sculpting node %s: %s' % (item['id'], ' '.join(str(refused).split())))


# ---- parent -------------------------------------------------------------------------------------------------------

def worker_sculpt_error(stderr):
    """The worker's own refusal of a sculpting node or a bake (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: ((?:sculpting node [a-z][a-z0-9_]{0,23}|bake|surface|cop_image|Texture node [a-z][a-z0-9_]{0,23} failed to compile or cook): .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def _valid(node, info, baked):
    kind = node['type']
    if not isinstance(info, dict) or set(info) != set(COMMON + KEYS[kind]) or info['id'] != node['id'] or info['type'] != kind:
        return False
    if any(type(info[k]) is not int or info[k] < 1 for k in ('points', 'faces')):
        return False
    if any(type(info[k]) not in (int, float) or not 0 <= info[k] <= 1e6 for k in CHANGE if k in KEYS[kind]):
        return False
    if kind == 'sculpt' and (len(info['strokes']) != len(node['params']['strokes'])
                             or any(set(s) != set(STROKE_KEYS) for s in info['strokes'])
                             or [s['brush'] for s in info['strokes']] != [s['brush'] for s in node['params']['strokes']]):
        return False
    if kind in VOXEL_KINDS and info['points'] > node['params']['max_points']:
        return False
    if kind == 'uv_auto':
        said = info['patterns']
        if (not isinstance(said, list) or not said or said[0].get('same_as') is not None or any(not isinstance(q, dict) or set(q) != set(PATTERN_KEYS) for q in said)
                or [q['seed'] for q in said] != list(uv_seeds(node['params']))
                or any(type(q[k]) not in (int, float) or not 0 <= q[k] <= 1 for q in said for k in ('usage', 'overlap', 'stretched'))
                or any(said[best_pattern(said)][k] != info[k] for k in ('seed', 'usage', 'islands', 'overlap', 'stretched', 'seam_length'))):
            return False
    return info['warnings'] == warnings(node, info, baked)


def verified_sculpts(request, report):
    """The worker's summaries name exactly the requested sculpting nodes and are consistent."""
    from schema import validate_sop_request
    wanted, claimed = [], report.get('sculpts')
    if any(isinstance(n, dict) and n.get('type') in KINDS for n in json.loads(request).get('nodes', [])):
        graph = validate_sop_request(json.loads(request))[0]
        wanted, baked = [n for n in graph['nodes'] if n['type'] in KINDS], baked_nodes(graph)
    if not wanted:
        if claimed is not None:
            raise ValueError('Sculpting summary without a sculpting node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing sculpting summary')
    for node, info in zip(wanted, claimed):
        if not _valid(node, info, node['id'] in baked):
            raise ValueError('Sculpting summary differs from the request: ' + node['id'])
    return claimed
