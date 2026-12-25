"""assembly_job rig.parametric: re-proportion skinned parts from a joint table, keeping their topology and weights.

rig.parametric (needs rig.skeleton):
  joints:   [{"bone", "head": [x, y, z], "tail": [x, y, z]}] new rest positions in metres (head or tail may be left out),
            or head_offset / tail_offset: metres added to the position the bone would get otherwise (carried or own)
  sections: [{"bone", "scale"}] radial scale of the cross-section around a bone (0.1 to 10, default 1)
  mirror:   {"axis": "x"|"y"|"z", "pairs": [[a, b], ...]} or {"axis", "replace": [from, to]} (pairs found by name):
            a side given in joints/sections and the other not gets the mirrored head, tail and section
The table is anonymous: any skeleton, any bone names. A bone not in joints is carried by its parent: its head moves by
the parent's map and it keeps its length, turning with the parent, so a longer upper arm carries the hand along.

Each bone b gets an affine map M_b = T(head_new) R (s I + (k - s) d d^T) T(-head_old), where d is the old bone
direction, k = new length / old length, s its section scale and R the smallest rotation from the old direction to the
new one. Every point moves by the weighted sum of its bones' maps (its boneCapture weights, unchanged); delta morphs
by the maps' linear parts and position morphs by the maps; capture transforms follow their bone's map. The new table
then is the rig skeleton (rest), the capture transforms are renewed from it, and every later check (rest moves
nothing, weights hash unchanged, test_pose, GLB inverse binds) runs on the new proportions.
Plain Python 2.7 and 3 (the plan); the rewrite runs in the worker.
"""
import math
import os

FOLDER = 'parametric'
KEYS = ('joints', 'sections', 'mirror')
POSITION_KEYS = ('head', 'tail', 'head_offset', 'tail_offset')
MAX_ENTRIES = 256
NEUTRAL_TOLERANCE = 1e-9
TEXT = (str, type(u''))


def _vec(value, where):
    from input_errors import InputError
    if not isinstance(value, list) or len(value) != 3 or any(type(v) not in (int, float) or v != v or abs(v) > 1000 for v in value):
        raise InputError(where, 'needs [x, y, z] in metres, each within 1000')
    return [float(v) for v in value]


def validate_parametric(value):
    from input_errors import InputError
    from assembly_spec import BONE_NAME
    if not isinstance(value, dict) or not value or set(value) - set(KEYS):
        raise InputError('rig.parametric', 'takes joints, sections and mirror (at least one of joints or sections)')
    out = {'joints': [], 'sections': [], 'mirror': None}
    seen = set()
    for i, item in enumerate(value.get('joints') or []):
        here = 'rig.parametric.joints[%d]' % i
        if not isinstance(item, dict) or 'bone' not in item or set(item) - set(('bone',) + POSITION_KEYS) or len(item) < 2 \
                or ('head' in item and 'head_offset' in item) or ('tail' in item and 'tail_offset' in item):
            raise InputError(here, 'takes bone and head or head_offset, tail or tail_offset')
        if not isinstance(item['bone'], TEXT) or not BONE_NAME.match(item['bone']) or item['bone'] in seen:
            raise InputError(here + '.bone', 'needs a bone name of rig.skeleton, once')
        seen.add(item['bone'])
        entry = {'bone': item['bone']}
        for key in POSITION_KEYS:
            if key in item:
                entry[key] = _vec(item[key], here + '.' + key)
        out['joints'].append(entry)
    seen = set()
    for i, item in enumerate(value.get('sections') or []):
        here = 'rig.parametric.sections[%d]' % i
        if not isinstance(item, dict) or set(item) != set(('bone', 'scale')) or not isinstance(item['bone'], TEXT) \
                or not BONE_NAME.match(item['bone']) or item['bone'] in seen:
            raise InputError(here, 'takes bone (once) and scale')
        if type(item['scale']) not in (int, float) or not .1 <= item['scale'] <= 10:
            raise InputError(here + '.scale', 'needs a radial scale from 0.1 to 10')
        seen.add(item['bone'])
        out['sections'].append({'bone': item['bone'], 'scale': float(item['scale'])})
    if len(out['joints']) > MAX_ENTRIES or len(out['sections']) > MAX_ENTRIES:
        raise InputError('rig.parametric', 'at most %d joints and %d sections' % (MAX_ENTRIES, MAX_ENTRIES))
    if not out['joints'] and not out['sections']:
        raise InputError('rig.parametric', 'needs joints or sections')
    mirror = value.get('mirror')
    if mirror is not None:
        here = 'rig.parametric.mirror'
        if not isinstance(mirror, dict) or mirror.get('axis') not in ('x', 'y', 'z') or \
                len(set(mirror) & set(('pairs', 'replace'))) != 1 or set(mirror) - set(('axis', 'pairs', 'replace')):
            raise InputError(here, 'needs {"axis": "x", "y" or "z", "pairs": [[a, b], ...]} or {"axis", "replace": '
                                   '[from, to]}')
        if 'pairs' in mirror:
            pairs = mirror['pairs']
            if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_ENTRIES or any(
                    not isinstance(p, list) or len(p) != 2 or not all(isinstance(n, TEXT) and BONE_NAME.match(n) for n in p)
                    or p[0] == p[1] for p in pairs):
                raise InputError(here + '.pairs', 'needs 1 to %d pairs of two different bone names' % MAX_ENTRIES)
            out['mirror'] = {'axis': str(mirror['axis']), 'pairs': [[str(a), str(b)] for a, b in pairs]}
        else:
            rule = mirror['replace']
            if not isinstance(rule, list) or len(rule) != 2 or not all(isinstance(t, TEXT) and 1 <= len(t) <= 16 for t in rule) \
                    or rule[0] == rule[1]:
                raise InputError(here + '.replace', 'needs [from, to]: two different texts of 1-16 characters, such '
                                                    'as ["_L", "_R"]')
            out['mirror'] = {'axis': str(mirror['axis']), 'replace': [str(rule[0]), str(rule[1])]}
    return out


# ---- the plan (plain Python) -----------------------------------------------------------------------------------

def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _norm(a):
    return math.sqrt(_dot(a, a))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _rotation(a, b):
    """3x3 rows: the smallest rotation taking unit a to unit b."""
    c = max(-1., min(1., _dot(a, b)))
    axis = _cross(a, b)
    s = _norm(axis)
    if s < 1e-12:
        if c > 0:
            return [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]
        helper = [1., 0., 0.] if abs(a[0]) < .9 else [0., 1., 0.]
        axis = _cross(a, helper)
        s = _norm(axis)
        c = -1.
        k = [v / s for v in axis]
        return [[2 * k[i] * k[j] - (1. if i == j else 0.) for j in range(3)] for i in range(3)]
    k = [v / s for v in axis]
    t = 1. - c
    x, y, z = k
    return [[c + x * x * t, x * y * t - z * s, x * z * t + y * s],
            [y * x * t + z * s, c + y * y * t, y * z * t - x * s],
            [z * x * t - y * s, z * y * t + x * s, c + z * z * t]]


def bone_map(old_head, old_tail, new_head, new_tail, section=1.):
    """(3x3 linear rows A, translation t, rotation rows R) with M(p) = A p + t for one bone."""
    d_old = _sub(old_tail, old_head)
    d_new = _sub(new_tail, new_head)
    l_old, l_new = _norm(d_old), _norm(d_new)
    if l_old < 1e-9 or l_new < 1e-6:
        raise ValueError('has no length')
    u, v = [x / l_old for x in d_old], [x / l_new for x in d_new]
    k = l_new / l_old
    stretch = [[section * (1. if i == j else 0.) + (k - section) * u[i] * u[j] for j in range(3)] for i in range(3)]
    rot = _rotation(u, v)
    A = [[sum(rot[i][m] * stretch[m][j] for m in range(3)) for j in range(3)] for i in range(3)]
    t = [new_head[i] - sum(A[i][j] * old_head[j] for j in range(3)) for i in range(3)]
    return A, t, rot


def apply_map(m, p):
    A, t = m[0], m[1]
    return [A[i][0] * p[0] + A[i][1] * p[1] + A[i][2] * p[2] + t[i] for i in range(3)]


def apply_linear(m, d):
    A = m[0]
    return [A[i][0] * d[0] + A[i][1] * d[1] + A[i][2] * d[2] for i in range(3)]


def _mirror(p, axis):
    k = 'xyz'.index(axis)
    return [-v if i == k else v for i, v in enumerate(p)]


def mirror_pairs(mirror, names):
    """[[a, b]] of the mirror rule over the skeleton names (by original name)."""
    if mirror is None:
        return []
    if 'pairs' in mirror:
        return mirror['pairs']
    source, target = mirror['replace']
    return [[n, n.replace(source, target)] for n in names if source in n and n.replace(source, target) in names]


def plan(skeleton, parametric):
    """(new skeleton, {bone id: map}, report): the table applied to the skeleton bones ({'id', 'name', 'parent',
    'head', 'tail', ...} parent first). ValueError names an unknown bone or a degenerate one."""
    by_name = dict((b['name'], b) for b in skeleton)
    joints = dict((j['bone'], dict(j)) for j in parametric['joints'])
    sections = dict((s['bone'], s['scale']) for s in parametric['sections'])
    for name in list(joints) + list(sections):
        if name not in by_name:
            raise ValueError('no bone %s in rig.skeleton' % name)
    pairs = mirror_pairs(parametric['mirror'], [b['name'] for b in skeleton])
    mirrored = []
    for a, b in pairs:
        for n in (a, b):
            if n not in by_name:
                raise ValueError('mirror names bone %s, which is not in rig.skeleton' % n)
        for src, dst in ((a, b), (b, a)):
            if src in joints and dst not in joints:
                entry = {'bone': dst}
                for key in POSITION_KEYS:
                    if key in joints[src]:
                        entry[key] = _mirror(joints[src][key], parametric['mirror']['axis'])
                joints[dst] = entry
                mirrored.append(dst)
            if src in sections and dst not in sections:
                sections[dst] = sections[src]
    maps, out, ids = {}, [], dict((b['id'], b) for b in skeleton)
    for bone in skeleton:
        parent_map = maps.get(bone['parent']) if bone['parent'] is not None else None
        given = joints.get(bone['name'], {})
        if 'head' in given:
            head = list(given['head'])
        elif parent_map is not None:
            head = apply_map(parent_map, bone['head'])
        else:
            head = list(bone['head'])
        if 'head_offset' in given:
            head = [a + b for a, b in zip(head, given['head_offset'])]
        if 'tail' in given:
            tail = list(given['tail'])
        elif 'head' in given or 'head_offset' in given:
            tail = [h + (t - o) for h, t, o in zip(head, bone['tail'], bone['head'])]
        elif parent_map is not None:
            # carried: the head follows the parent's map, the bone keeps its length and turns with the parent
            offset = _sub(bone['tail'], bone['head'])
            tail = [h + sum(parent_map[2][i][j] * offset[j] for j in range(3)) for i, h in enumerate(head)]
        else:
            tail = list(bone['tail'])
        if 'tail_offset' in given:
            tail = [a + b for a, b in zip(tail, given['tail_offset'])]
        try:
            maps[bone['id']] = bone_map(bone['head'], bone['tail'], head, tail, sections.get(bone['name'], 1.))
        except ValueError:
            raise ValueError('bone %s has no length in rig.skeleton or in rig.parametric' % bone['name'])
        moved = dict(bone, head=head, tail=tail)
        turned = _dot([x / _norm(_sub(bone['tail'], bone['head'])) for x in _sub(bone['tail'], bone['head'])],
                      [x / _norm(_sub(tail, head)) for x in _sub(tail, head)]) < 1. - 1e-9
        if turned:
            # A basis was written for the old direction; its reading (rows or columns) is unknown here.
            for key in ('basis', 'rotation', 'quaternion'):
                moved.pop(key, None)
            moved['basis'] = None
        out.append(moved)
    mirror_error = 0.
    new = dict((b['name'], b) for b in out)
    for a, b in pairs:
        for key in ('head', 'tail'):
            mirror_error = max(mirror_error, _norm(_sub(_mirror(new[a][key], parametric['mirror']['axis']), new[b][key])))
    lengths = dict((b['name'], round(_norm(_sub(b['tail'], b['head'])) / _norm(_sub(ids[b['id']]['tail'], ids[b['id']]['head'])), 9))
                   for b in out)
    report = {'bones': len(out), 'given_joints': len(parametric['joints']), 'mirrored_joints': sorted(mirrored),
              'mirror_pairs': len(pairs), 'mirror_max_error': mirror_error,
              'sections': dict(sorted(sections.items())),
              'length_ratio': dict(sorted((k, v) for k, v in lengths.items() if abs(v - 1.) > 1e-9)),
              'moved_bones': sorted(b['name'] for b, o in zip(out, skeleton)
                                    if _norm(_sub(b['head'], o['head'])) > 1e-9 or _norm(_sub(b['tail'], o['tail'])) > 1e-9),
              'turned_bones_without_basis': sorted(b['name'] for b in out if b.get('basis', 0) is None
                                                   and (ids[b['id']].get('basis') is not None))}
    return out, maps, report


def identity_maps(skeleton):
    return dict((b['id'], bone_map(b['head'], b['tail'], b['head'], b['tail'], 1.)) for b in skeleton)


def refit_points(points, pairs, region_maps):
    """New positions: each point by the weighted sum of its regions' maps (weights normalised)."""
    out = []
    for p, weights in zip(points, pairs):
        total = sum(w for _, w in weights)
        if total <= 0:
            out.append(list(p))
            continue
        acc = [0., 0., 0.]
        for region, weight in weights:
            q = apply_map(region_maps[region], p)
            acc = [a + weight / total * b for a, b in zip(acc, q)]
        out.append(acc)
    return out


def refit_vectors(vectors, pairs, region_maps):
    out = []
    for d, weights in zip(vectors, pairs):
        total = sum(w for _, w in weights)
        if total <= 0:
            out.append(list(d))
            continue
        acc = [0., 0., 0.]
        for region, weight in weights:
            q = apply_linear(region_maps[region], d)
            acc = [a + weight / total * b for a, b in zip(acc, q)]
        out.append(acc)
    return out


def capture_after(capture, m):
    """The 16 floats of a Houdini (row-vector) capture transform C after its bone's map: C' = M_row^-1 C, so that
    p' C' = p C for p' = M(p)."""
    A, t = m[0], m[1]
    # row-vector form of M: p' = p Mr, Mr = [[A^T, 0], [t, 1]]; its inverse is [[A^-T, 0], [-t A^-T, 1]].
    det = (A[0][0] * (A[1][1] * A[2][2] - A[1][2] * A[2][1]) - A[0][1] * (A[1][0] * A[2][2] - A[1][2] * A[2][0])
           + A[0][2] * (A[1][0] * A[2][1] - A[1][1] * A[2][0]))
    inv = [[(A[(j + 1) % 3][(i + 1) % 3] * A[(j + 2) % 3][(i + 2) % 3] - A[(j + 1) % 3][(i + 2) % 3] * A[(j + 2) % 3][(i + 1) % 3]) / det
            for j in range(3)] for i in range(3)]  # inverse of A, rows
    inv_t = [[inv[j][i] for j in range(3)] for i in range(3)]  # A^-T rows = rows of the row-vector inverse block
    trans = [-sum(t[k] * inv_t[k][j] for k in range(3)) for j in range(3)]
    mr_inv = [inv_t[0] + [0.], inv_t[1] + [0.], inv_t[2] + [0.], trans + [1.]]
    c = [list(capture[r * 4:r * 4 + 4]) for r in range(4)]
    return [sum(mr_inv[r][k] * c[k][col] for k in range(4)) for r in range(4) for col in range(4)]


# ---- worker ----------------------------------------------------------------------------------------------------

def refit_parts(hou, spec, out, parts_folder, maps, skeleton):
    """Worker: rewrite every skinned part into artifacts/parametric/<id>.bgeo.sc by the bone maps (P, delta or
    position morph attributes of the part, capture transforms), point part['folder'] at it; returns the report."""
    from assembly_regions import _unpacked
    from assembly_rig import capture_regions, weights
    from assembly_morphs import morph_names
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    report = {}
    for part in spec['parts']:
        if not part['skin']:
            continue
        source = os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc')
        packed = hou.Geometry()
        packed.loadFromFile(source.replace('\\', '/'))
        regions = capture_regions(packed)
        missing = sorted(set(r[0] for r in regions) - set(maps))
        if missing:
            raise ValueError('part %s captures bones that rig.skeleton lacks: %s' % (part['id'], ', '.join(missing[:8])))
        region_maps = [maps[r[0]] for r in regions]
        pairs, _ = weights(packed, len(regions))
        geo = _unpacked(hou, source)
        flat = geo.pointFloatAttribValues('P')
        points = [flat[3 * i:3 * i + 3] for i in range(len(flat) // 3)]
        same = identity_maps(skeleton)
        neutral = refit_points(points, pairs, [same[r[0]] for r in regions])
        neutral_error = max([max(abs(a - b) for a, b in zip(p, q)) for p, q in zip(points, neutral)] or [0.])
        if neutral_error > NEUTRAL_TOLERANCE:
            raise ValueError('rig.parametric: the neutral table moved part %s by %.3g' % (part['id'], neutral_error))
        moved = refit_points(points, pairs, region_maps)
        geo.setPointFloatAttribValues('P', [v for p in moved for v in p])
        morphs = []
        if part.get('morphs'):
            attributes = [(a.name(), a.size(), a.dataType() == hou.attribData.Float) for a in geo.pointAttribs()]
            kind = part['morphs'].get('kind', 'delta')
            for _, attribute in morph_names(part['morphs'], attributes):
                values = geo.pointFloatAttribValues(attribute)
                vectors = [values[3 * i:3 * i + 3] for i in range(len(values) // 3)]
                fitted = refit_vectors(vectors, pairs, region_maps) if kind == 'delta' else refit_points(vectors, pairs, region_maps)
                geo.setPointFloatAttribValues(attribute, [v for p in fitted for v in p])
                morphs.append(attribute)
        data = list(geo.floatListAttribValue('boneCapture_pCaptData'))
        stride = len(data) // len(regions)
        for k, m in enumerate(region_maps):
            data[k * stride:k * stride + 16] = capture_after(data[k * stride:k * stride + 16], m)
        geo.setGlobalAttribValue('boneCapture_pCaptData', data)
        temp = os.path.join(folder, part['id'] + '_unpacked.bgeo.sc')
        target = os.path.join(folder, part['id'] + '.bgeo.sc')
        geo.saveToFile(temp.replace('\\', '/'))
        obj = hou.node('/obj').createNode('geo', 'parametric_' + part['id'], run_init_scripts=False)
        try:
            load = obj.createNode('file')
            load.parm('file').set(temp.replace('\\', '/'))
            pack = load.createOutputNode('captureattribpack')
            pack.cook(force=True)
            if pack.errors():
                raise ValueError('part %s capture could not be packed: %s' % (part['id'], ' '.join(pack.errors())[:200]))
            pack.geometry().saveToFile(target.replace('\\', '/'))
        finally:
            obj.destroy()
        os.remove(temp)
        check = hou.Geometry()
        check.loadFromFile(target.replace('\\', '/'))
        after, _ = weights(check, len(regions))
        for x, y in zip(after, pairs):
            x, y = sorted(x), sorted(y)
            if [r for r, _ in x] != [r for r, _ in y] or any(abs(a[1] - b[1]) > 1e-6 for a, b in zip(x, y)):
                raise ValueError('rig.parametric: part %s weights changed in the rewrite' % part['id'])
        if check.intrinsicValue('pointcount') != len(points) or check.intrinsicValue('primitivecount') != packed.intrinsicValue('primitivecount'):
            raise ValueError('rig.parametric: part %s topology changed in the rewrite' % part['id'])
        shift = max([math.sqrt(sum((a - b) ** 2 for a, b in zip(p, q))) for p, q in zip(points, moved)] or [0.])
        part['folder'] = FOLDER
        report[part['id']] = {'points': len(points), 'max_point_shift': shift, 'neutral_max_error': neutral_error,
                              'morph_attributes': morphs, 'weights_unchanged': True, 'topology_unchanged': True}
    return report


def frame_checks(hou, skeleton, bones):
    """Built bones: parents as in the table, -Z towards the new tail, right-handed frames."""
    worst_dir, worst_det = 0., 0.
    for bone in skeleton:
        node = bones[bone['id']]
        inputs = [n for n in node.inputs() if n is not None]
        if (inputs[0].name() if inputs else None) != bone['parent']:
            raise ValueError('rig.parametric: bone %s has another parent than the table' % bone['name'])
        m = node.worldTransform()
        rows = [[m.at(r, c) for c in range(3)] for r in range(3)]
        det = (rows[0][0] * (rows[1][1] * rows[2][2] - rows[1][2] * rows[2][1]) - rows[0][1] * (rows[1][0] * rows[2][2] - rows[1][2] * rows[2][0])
               + rows[0][2] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0]))
        d = _sub(bone['tail'], bone['head'])
        n = _norm(d)
        worst_dir = max(worst_dir, 1. - _dot([-v for v in rows[2]], [x / n for x in d]))
        worst_det = max(worst_det, abs(det - 1.))
    if worst_dir > 1e-6 or worst_det > 1e-6:
        raise ValueError('rig.parametric: bone frames do not follow the table (%.3g, %.3g)' % (worst_dir, worst_det))
    return {'parents_match_table': True, 'direction_max_error': worst_dir, 'determinant_max_error': worst_det}


def check_names(skeleton, parametric):
    """Parent, where only names are known (a .fbx/.glb skeleton): every bone the table names exists."""
    names = set(b['name'] for b in skeleton)
    named = [j['bone'] for j in parametric['joints']] + [x['bone'] for x in parametric['sections']]
    named += [n for pair in mirror_pairs(parametric['mirror'], sorted(names)) for n in pair]
    missing = sorted(set(named) - names)
    if missing:
        raise ValueError('no bone %s in rig.skeleton' % ', '.join(missing[:8]))
