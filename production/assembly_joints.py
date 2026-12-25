"""Joint rest frames for the GLB export (plain Python 2.7 and 3): from the skeleton file or from a reference GLB.

A rotation R is kept as 3 rows of 3 numbers in the column-vector convention, so its columns are the joint's local
X, Y, Z axes in world space.

skeleton_frames: each bone's basis (3x3 as "basis", "rotation" or "matrix", or the upper 3x3 of a 4x4) or
"quaternion" [x, y, z, w]. A 3x3 written in a file may be the rotation or its transpose, so the convention is fitted
over the whole skeleton: read as rows or as columns, which signed axis follows the bones (head to tail). The best
combination must follow every bone within 60 degrees and lead the other reading by 0.2 in its worst cosine (unless the
bases are symmetric, when both read the same), or the file is refused.

reference_frames: the world rotation of each joint of a reference GLB with the same name (the reference's own
positions are only compared), and the nodes above its skeleton root, so the export keeps that hierarchy.
"""
import json
import math
import struct

from glb_io import compose, multiply

FIT_MIN = .5
MARGIN = .2
ORTHO_TOLERANCE = 1e-3
AXES = ('X', 'Y', 'Z')


def _unit(v):
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v] if n > 1e-9 else None


def quaternion_rows(q):
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w)
    if n < 1e-9:
        raise ValueError('quaternion has no length')
    x, y, z, w = x / n, y / n, z / n, w / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]]


def orthonormal(rows, label):
    """rows as a proper rotation (Gram-Schmidt on the columns); ValueError when it is not one within 1e-3."""
    cols = [[rows[i][j] for i in range(3)] for j in range(3)]
    for a in range(3):
        for b in range(3):
            dot = sum(cols[a][k] * cols[b][k] for k in range(3))
            if abs(dot - (1. if a == b else 0.)) > ORTHO_TOLERANCE:
                raise ValueError('%s is not a rotation' % label)
    x = _unit(cols[0])
    y = _unit([c - sum(p * q for p, q in zip(cols[1], x)) * xi for c, xi in zip(cols[1], x)])
    z = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    if sum(a * b for a, b in zip(z, cols[2])) < 0:
        raise ValueError('%s is a reflection, not a rotation' % label)
    return [[x[i], y[i], z[i]] for i in range(3)]


CONVENTION = ('Matrices are 3 rows of 3 numbers in the column-vector convention: the columns are the local X, Y, Z '
              'axes in world space (right-handed, Y up, metres). A Houdini bone points down -Z of its own frame. '
              'rest_delta D turns the Houdini bone frame H into the exported joint frame J: J = H D; the joint rest '
              'world matrix is J at the bone head, and its inverse bind matrix is the inverse of that.')


def validate_declared(value):
    """rig.basis: {"read_as": "rows" or "columns", "along": "+X".."-Z"} (InputError otherwise)."""
    from input_errors import InputError
    if not isinstance(value, dict) or set(value) != set(('read_as', 'along')) or value['read_as'] not in ('rows', 'columns') \
            or value['along'] not in [s + a for a in AXES for s in '+-']:
        raise InputError('rig.basis', 'needs {"read_as": "rows" or "columns", "along": "+X", "-X", "+Y", "-Y", "+Z" or '
                                      '"-Z"}: how each bone basis reads and which local axis points to the tail')
    return {'read_as': str(value['read_as']), 'along': str(value['along'])}


def declared_axis(declared):
    """(axis index, sign) of a validated rig.basis along value."""
    return AXES.index(declared['along'][1]), 1 if declared['along'][0] == '+' else -1


def _alignment(skeleton, how, axis, sign):
    """{bone id: cosine between the chosen axis and the bone direction} for bones with a basis and a length."""
    found = {}
    for bone in skeleton:
        if bone.get('basis') is None or bone.get('tail') is None:
            continue
        direction = _unit([t - h for t, h in zip(bone['tail'], bone['head'])])
        if direction is None:
            continue
        b = bone['basis']
        column = [b[i][axis] if how == 'rows' else b[axis][i] for i in range(3)]
        found[bone['id']] = sign * sum(c * d for c, d in zip(column, direction))
    return found


def skeleton_frames(skeleton, declared=None):
    """({bone id: rows}, summary) from skeleton bones ({'id', 'head', 'tail', 'basis' or 'quaternion'}).

    declared (rig.basis) names the reading and the along axis instead of fitting them; then no bone is refused for
    an axis that does not follow it, and the summary lists the angle of those bones."""
    skeleton = [dict(b, basis=b['basis'] if b.get('basis') is not None else b.get('rotation')) for b in skeleton]
    missing = [b['id'] for b in skeleton if b.get('basis') is None and b.get('quaternion') is None]
    if missing:
        raise ValueError('bones %s have no basis, rotation, matrix or quaternion in the skeleton file' % ', '.join(missing[:8]))
    if declared is not None:
        axis, sign = declared_axis(declared)
        # rig.basis "rows": each row of the file is one local axis, so the column-convention matrix is its transpose
        # (the fitted reading below names the layouts the other way round: "rows" there keeps the file as it is).
        how = 'columns' if declared['read_as'] == 'rows' else 'rows'
        cosines = _alignment(skeleton, how, axis, sign)
        frames = {}
        for bone in skeleton:
            if bone.get('quaternion') is not None:
                rows = quaternion_rows(bone['quaternion'])
            else:
                b = bone['basis']
                rows = [list(r) for r in b] if how == 'rows' else [[b[j][i] for j in range(3)] for i in range(3)]
            frames[bone['id']] = orthonormal(rows, 'the rotation of bone %s' % bone['id'])
        angles = dict((k, round(math.degrees(math.acos(max(-1., min(1., c)))), 4)) for k, c in cosines.items())
        off = sorted((k for k, a in angles.items() if a > 1.), key=lambda k: -angles[k])
        summary = {'read_as': declared['read_as'], 'along_bone': declared['along'], 'declared': True, 'bones': len(frames),
                   'worst_alignment': round(min(cosines.values()), 6) if cosines else None,
                   'off_axis_bones': len(off), 'off_axis_examples': dict((k, angles[k]) for k in off[:8])}
        return frames, summary
    if all(b.get('joint_matrix') for b in skeleton):
        # The joints of a .fbx/.glb: nothing to fit, and their axes need not follow the bones.
        frames = dict((b['id'], orthonormal(b['basis'], 'the rotation of bone %s' % b['id'])) for b in skeleton)
        return frames, {'read_as': 'joint matrices', 'along_bone': None, 'worst_alignment': None, 'bones': len(frames)}
    fits = {}
    for how in ('rows', 'columns'):
        for axis in range(3):
            for sign in (1, -1):
                worst = None
                for bone in skeleton:
                    if bone.get('basis') is None or bone.get('tail') is None:
                        continue
                    direction = _unit([t - h for t, h in zip(bone['tail'], bone['head'])])
                    if direction is None:
                        continue
                    b = bone['basis']
                    column = [b[i][axis] if how == 'rows' else b[axis][i] for i in range(3)]
                    dot = sign * sum(c * d for c, d in zip(column, direction))
                    worst = dot if worst is None else min(worst, dot)
                if worst is not None:
                    fits[(how, axis, sign)] = worst
    if any(b.get('basis') is not None for b in skeleton) and fits:
        ranked = sorted(fits.items(), key=lambda kv: (-kv[1], kv[0]))
        (how, axis, sign), best = ranked[0]
        rivals = [k for k, v in ranked[1:] if k[0] != how and v > max(FIT_MIN, best - MARGIN)]
        if best <= FIT_MIN or rivals and not _same_reading(skeleton, rivals):
            raise ValueError('the skeleton basis convention is unclear: no single reading (rows or columns) has one axis '
                             'along every bone within 60 degrees, clearly ahead of the other reading (best: %s)'
                             % ', '.join('%s %s%s %.3f' % (k[0], '+' if k[2] > 0 else '-', AXES[k[1]], v) for k, v in ranked[:3]))
    else:
        how, axis, sign = 'quaternion', None, None
    frames = {}
    for bone in skeleton:
        if bone.get('quaternion') is not None:
            rows = quaternion_rows(bone['quaternion'])
        else:
            b = bone['basis']
            rows = [list(r) for r in b] if how in ('rows', 'quaternion') else [[b[j][i] for j in range(3)] for i in range(3)]
        frames[bone['id']] = orthonormal(rows, 'the rotation of bone %s' % bone['id'])
    summary = {'read_as': how, 'along_bone': None if axis is None else ('+' if sign > 0 else '-') + AXES[axis],
               'worst_alignment': None if axis is None else round(fits[(how, axis, sign)], 6), 'bones': len(frames)}
    if axis is not None:
        # read_as above names the fitted layout the internal way; as_rig_basis is the same reading written as rig.basis
        # takes it ("rows" there means each file row is one local axis), ready to copy into the request.
        summary['as_rig_basis'] = {'read_as': 'columns' if how == 'rows' else 'rows', 'along': summary['along_bone']}
    return frames, summary


def _same_reading(skeleton, good):
    """Several (rows/columns) readings fit: allowed only when they give the same rotations (symmetric bases)."""
    for bone in skeleton:
        b = bone.get('basis')
        if b is not None and any(abs(b[i][j] - b[j][i]) > ORTHO_TOLERANCE for i in range(3) for j in range(3)):
            return False
    return True


def glb_document(data):
    """The JSON of a GLB (only the header is checked: the reference may come from any exporter)."""
    if len(data) < 20 or struct.unpack_from('<I', data, 0)[0] != 0x46546C67 or struct.unpack_from('<I', data, 16)[0] != 0x4E4F534A:
        raise ValueError('the reference is not a glTF binary (.glb)')
    length = struct.unpack_from('<I', data, 12)[0]
    return json.loads(bytes(data[20:20 + length]).decode('utf-8'))


def _worlds(document):
    nodes = document.get('nodes', [])
    parent = {}
    for index, node in enumerate(nodes):
        for child in node.get('children', []):
            parent[child] = index
    worlds = {}
    for start in range(len(nodes)):
        chain, i = [], start
        while i not in worlds:
            chain.append(i)
            if i not in parent:
                break
            i = parent[i]
            if len(chain) > len(nodes):
                raise ValueError('the reference node tree has a loop')
        for i in reversed(chain):
            local = compose(nodes[i])
            worlds[i] = local if i not in parent else multiply(worlds[parent[i]], local)
    return worlds, parent


def _rotation_rows(m):
    cols = [_unit(m[c * 4:c * 4 + 3]) for c in range(3)]
    return [[cols[c][r] for c in range(3)] for r in range(3)]


def reference_frames(document, heads, tolerance=1e-4):
    """({bone: rows}, wrappers, report) for the bones whose name is a joint of the reference.

    heads: {bone: [x, y, z]} of the export's bones. wrappers: [(name, world matrix)] from the top down, the nodes above
    the reference's skeleton root (not joints), to put above the exported skeleton."""
    nodes = document.get('nodes', [])
    worlds, parent = _worlds(document)
    skins = document.get('skins', [])
    joint_ids = skins[0]['joints'] if skins else [i for i, n in enumerate(nodes) if 'name' in n and 'mesh' not in n]
    by_name = {}
    for i in joint_ids:
        if 'name' in nodes[i]:
            by_name[nodes[i]['name']] = i
    frames, offsets = {}, {}
    for bone, head in heads.items():
        if bone in by_name:
            m = worlds[by_name[bone]]
            frames[bone] = orthonormal(_rotation_rows(m), 'the reference rotation of joint %s' % bone)
            offsets[bone] = max(abs(a - b) for a, b in zip(m[12:15], head))
    joints = set(joint_ids)
    wrappers = []
    roots = [by_name[b] for b in frames if by_name[b] not in joints or parent.get(by_name[b]) not in joints]
    if roots:
        i = parent.get(roots[0])
        while i is not None and i not in joints:
            wrappers.insert(0, (nodes[i].get('name', 'node_%d' % i), worlds[i]))
            i = parent.get(i)
    over = sorted(b for b, d in offsets.items() if d > tolerance)
    report = {'matched_bones': len(frames), 'unmatched_bones': sorted(set(heads) - set(frames)),
              'reference_only_joints': sorted(set(by_name) - set(heads))[:64],
              'position_max_difference': max(offsets.values() or [0.]), 'position_tolerance': tolerance,
              'bones_over_tolerance': over[:64], 'parent_nodes': [n for n, _ in wrappers]}
    return frames, wrappers, report


def _columns(matrix):
    """The 3 rotation columns (unit) of a 16-number column-major (glTF / Houdini asTuple) matrix."""
    return [_unit(list(matrix[c * 4:c * 4 + 3])) for c in range(3)]


def _rows_from_columns(cols):
    return [[cols[c][r] for c in range(3)] for r in range(3)]


def _times(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]


def _transposed(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _angle(rows):
    trace = rows[0][0] + rows[1][1] + rows[2][2]
    return math.degrees(math.acos(max(-1., min(1., (trace - 1.) / 2.))))


def rest_deltas(bone_worlds, joints):
    """({joint: entry}, summary): for each skin joint, the Houdini bone frame H, the exported joint frame J (both
    world), the rest delta D = H^T J (J = H D), its angle, and the joint's rest rotation relative to its parent joint.

    bone_worlds: {bone: 16-number world matrix of the Houdini bone}; joints: the GLB joints ({name, parent, world})."""
    entries, by_index = {}, dict((k, j) for k, j in enumerate(joints))
    for joint in joints:
        if not joint.get('skin', True) or joint['name'] not in bone_worlds:
            continue
        h = _rows_from_columns(_columns(bone_worlds[joint['name']]))
        j = _rows_from_columns(_columns(joint['world']))
        delta = _times(_transposed(h), j)
        parent = by_index.get(joint['parent']) if joint.get('parent') is not None else None
        local = j if parent is None else _times(_transposed(_rows_from_columns(_columns(parent['world']))), j)
        r6 = lambda m: [[round(v, 9) for v in row] for row in m]
        entries[joint['name']] = {'houdini_bone': r6(h), 'joint': r6(j), 'rest_delta': r6(delta),
                                  'rest_delta_angle_deg': round(_angle(delta), 6),
                                  'parent': None if parent is None else parent['name'], 'joint_local_rest': r6(local),
                                  'head': [round(v, 9) for v in joint['world'][12:15]]}
    angles = [e['rest_delta_angle_deg'] for e in entries.values()]
    same = [n for n, e in entries.items() if e['rest_delta_angle_deg'] <= 1e-4]
    summary = {'bones': len(entries), 'identity_bones': len(same), 'max_rest_delta_angle_deg': max(angles or [0.]),
               'convention': CONVENTION}
    return entries, summary
