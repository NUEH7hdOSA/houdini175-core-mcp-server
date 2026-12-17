"""assembly_job export.attachments: points fixed on a part's surface, given in a bone's local frame for a game.

export.attachments: [{"name", "part", "primitive", "barycentric": [a, b, c], "bone", optional "corners": [i, j, k]
                      (vertices of that polygon, default [0, 1, 2]), optional "offset" (metres along the face normal)}]
primitive is the primitive number of the part's geometry after its names/groups filter (as hip_inspect or a
sop_graph_job readback numbers it), at the rest pose and with the part's own transform. The attachment's position is
a*v_i + b*v_j + c*v_k (+ offset along the normal) and its frame is right-handed: Y the face normal (Houdini's own
polygon normal), X the edge from corner i to corner j made perpendicular to Y, Z = X x Y. The bone frame is the GLB
joint as read back from the written file (so the export.joint_axes choice applies), or the Houdini bone with FBX
only. Each attachment is given world (position, quaternion, matrix) and parent-local (position, quaternion) =
inverse(bone world) x attachment world, written to export/attachments.json and checked: inside the triangle,
distance from the face plane equals the offset, a right-handed rotation (determinant +1), the bone world times the
local transform gives the world one back, and the GLB read back still has exactly the rig's joints (attachments add
no bones). Python 2.7 and 3.
"""
import json
import math

from glb_io import inverse, multiply

TEXT = (str, type(u''))
MAX_ATTACHMENTS = 64
FILE = 'attachments.json'
TOLERANCE = 1e-6
KEYS = ('name', 'part', 'primitive', 'barycentric', 'bone')
OPTIONAL = ('corners', 'offset')
CONVENTION = ('Column-vector matrices (columns = local X, Y, Z in world), right-handed, Y up, metres; quaternions '
              '[x, y, z, w]. Attachment frame: Y = face normal, X = edge corner 0 -> corner 1 made perpendicular to '
              'Y, Z = X x Y. local = inverse(bone rest world) x attachment world.')


def validate_attachments(value, part_ids):
    from input_errors import InputError
    from assembly_spec import NAME
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ATTACHMENTS:
        raise InputError('export.attachments', 'needs 1 to %d attachments' % MAX_ATTACHMENTS, limit=MAX_ATTACHMENTS)
    out, names = [], set()
    for i, item in enumerate(value):
        here = 'export.attachments[%d]' % i
        if not isinstance(item, dict) or set(KEYS) - set(item) or set(item) - set(KEYS + OPTIONAL):
            raise InputError(here, 'takes name, part, primitive, barycentric, bone and optional corners, offset')
        if not isinstance(item['name'], TEXT) or not NAME.match(item['name']) or item['name'] in names:
            raise InputError(here + '.name', 'needs a unique name (letters, digits, _)')
        names.add(item['name'])
        if item['part'] not in part_ids:
            raise InputError(here + '.part', 'needs the id of a part of this job')
        if type(item['primitive']) is not int or not 0 <= item['primitive'] < 10 ** 7:
            raise InputError(here + '.primitive', 'needs a primitive number of the part (0 or more)')
        if not isinstance(item['bone'], TEXT) or not NAME.match(item['bone']):
            raise InputError(here + '.bone', 'needs a bone of the rig (an added bone too)')
        bary = item['barycentric']
        if not isinstance(bary, list) or len(bary) != 3 or any(type(v) not in (int, float) or v != v or v < -1e-9 for v in bary) \
                or abs(sum(bary) - 1.) > 1e-6:
            raise InputError(here + '.barycentric', 'needs 3 numbers of 0 or more that add up to 1 (a point inside '
                                                    'the triangle)')
        corners = item.get('corners', [0, 1, 2])
        if not isinstance(corners, list) or len(corners) != 3 or any(type(c) is not int or not 0 <= c < 4096 for c in corners) \
                or len(set(corners)) != 3:
            raise InputError(here + '.corners', 'needs 3 different vertex numbers of the polygon (default [0, 1, 2])')
        offset = item.get('offset', 0.)
        if type(offset) not in (int, float) or offset != offset or abs(offset) > 1.:
            raise InputError(here + '.offset', 'needs metres along the face normal, within 1')
        out.append({'name': str(item['name']), 'part': str(item['part']), 'primitive': item['primitive'],
                    'barycentric': [float(v) for v in bary], 'bone': str(item['bone']), 'corners': list(corners),
                    'offset': float(offset)})
    return out


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _unit(a):
    n = math.sqrt(_dot(a, a))
    if n < 1e-12:
        raise ValueError('has no length')
    return [x / n for x in a]


def quaternion(cols):
    """[x, y, z, w] of a rotation given by its columns."""
    m = [[cols[c][r] for c in range(3)] for r in range(3)]
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.) * 2
        q = [(m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s, .25 * s]
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1. + m[0][0] - m[1][1] - m[2][2]) * 2
        q = [.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s, (m[2][1] - m[1][2]) / s]
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1. + m[1][1] - m[0][0] - m[2][2]) * 2
        q = [(m[0][1] + m[1][0]) / s, .25 * s, (m[1][2] + m[2][1]) / s, (m[0][2] - m[2][0]) / s]
    else:
        s = math.sqrt(1. + m[2][2] - m[0][0] - m[1][1]) * 2
        q = [(m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, .25 * s, (m[1][0] - m[0][1]) / s]
    if q[3] < 0:
        q = [-v for v in q]
    return q


def frame(corners, bary, normal, offset):
    """(world 16-number matrix, report) of one attachment from its 3 corner positions (world), barycentric weights,
    Houdini's polygon normal (world; only its side is used) and the offset along it."""
    v0, v1, v2 = corners
    face = _cross(_sub(v1, v0), _sub(v2, v0))
    n = _unit(face)
    if _dot(n, normal) < 0:
        n = [-x for x in n]
    p = [sum(b * v[a] for b, v in zip(bary, corners)) + offset * n[a] for a in range(3)]
    edge = _sub(v1, v0)
    x = _unit([e - _dot(edge, n) * k for e, k in zip(edge, n)])
    z = _cross(x, n)
    cols = [x, n, z]
    matrix = tuple(x + [0.]) + tuple(n + [0.]) + tuple(z + [0.]) + tuple(p) + (1.,)
    det = _dot(cols[0], _cross(cols[1], cols[2]))
    plane = _dot(_sub(p, v0), n)
    return matrix, {'determinant': det, 'plane_distance': plane, 'cols': cols, 'position': p}


def attach(entries, corner_lookup, joint_worlds, joints_read=None, bone_count=None):
    """({name: record}, report). corner_lookup(entry) -> (3 world corner positions, world polygon normal);
    joint_worlds: {bone id: world 16 of the frame the game parents to}; joints_read: joint names of the GLB read back."""
    from assembly_spec import node_name
    records, worst = {}, {'plane': 0., 'recompose': 0., 'determinant': 0.}
    for entry in entries:
        bone = node_name(entry['bone'])
        if bone not in joint_worlds:
            raise ValueError('export.attachments: bone %s is not a bone of the rig' % entry['bone'])
        corners, normal = corner_lookup(entry)
        try:
            world, info = frame(corners, entry['barycentric'], normal, entry['offset'])
        except ValueError:
            raise ValueError('export.attachments: the triangle of %s has no area' % entry['name'])
        local = multiply(inverse(joint_worlds[bone]), world)
        back = multiply(joint_worlds[bone], local)
        worst['recompose'] = max(worst['recompose'], max(abs(a - b) for a, b in zip(back, world)))
        worst['plane'] = max(worst['plane'], abs(info['plane_distance'] - entry['offset']))
        worst['determinant'] = max(worst['determinant'], abs(info['determinant'] - 1.))
        local_cols = [_unit(list(local[c * 4:c * 4 + 3])) for c in range(3)]
        r = lambda v: [round(x, 9) for x in v]
        records[entry['name']] = {
            'part': entry['part'], 'primitive': entry['primitive'], 'corners': entry['corners'],
            'barycentric': entry['barycentric'], 'offset': entry['offset'], 'bone': bone,
            'world': {'position': r(info['position']), 'quaternion': r(quaternion(info['cols'])), 'matrix': r(world)},
            'local': {'position': r(local[12:15]), 'quaternion': r(quaternion(local_cols)), 'matrix': r(local)},
            'corner_positions': [r(c) for c in corners]}
    report = {'count': len(records), 'plane_max_error': worst['plane'], 'recompose_max_error': worst['recompose'],
              'determinant_max_error': worst['determinant'], 'convention': CONVENTION, 'file': 'export/' + FILE}
    if joints_read is not None:
        report['glb_joints_after'] = len(joints_read)
        if bone_count is not None and len(joints_read) != bone_count:
            raise ValueError('export.attachments: the GLB has %d joints, the rig %d' % (len(joints_read), bone_count))
    if max(worst.values()) > TOLERANCE:
        raise ValueError('export.attachments: a check failed (%s)' % ', '.join('%s %.3g' % kv for kv in sorted(worst.items())))
    return records, report


def write_listing(path, records, report):
    with open(path, 'w') as handle:
        json.dump({'convention': report['convention'], 'attachments': records}, handle, indent=1, sort_keys=True)


def houdini_lookup(hou, nodes, cook):
    """corner_lookup for attach(): the polygon of the part's filtered source geometry, in world space (skinned parts
    lie in world space already; others go through their object's world transform)."""
    cache = {}

    def lookup(entry):
        part = entry['part']
        if part not in cache:
            obj, source = nodes[part][0], nodes[part][1]
            geo = cook(source, 'attachments part ' + part)
            skinned = obj.parent().path() == '/obj/Rig'
            cache[part] = (geo, None if skinned else obj.worldTransform())
        geo, world = cache[part]
        prims = geo.prims()
        if entry['primitive'] >= len(prims):
            raise ValueError('export.attachments: part %s has %d primitives, no number %d'
                             % (part, len(prims), entry['primitive']))
        prim = prims[entry['primitive']]
        vertices = prim.vertices()
        if prim.type() != hou.primType.Polygon or max(entry['corners']) >= len(vertices):
            raise ValueError('export.attachments: primitive %d of part %s is not a polygon with vertices %s'
                             % (entry['primitive'], part, entry['corners']))
        points = []
        for c in entry['corners']:
            p = vertices[c].point().position()
            if world is not None:
                p = p * world
            points.append([p[0], p[1], p[2]])
        normal = prim.normal()
        if world is not None:
            n = world.inverted().transposed()
            normal = hou.Vector4((normal[0], normal[1], normal[2], 0.)) * n
        # Houdini polygons wind clockwise seen from their normal side; only the side of this normal is used.
        return points, [normal[0], normal[1], normal[2]]
    return lookup
