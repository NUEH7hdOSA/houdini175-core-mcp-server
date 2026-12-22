"""assembly_job export.accessories: accessories written as GLB files with a skeleton of their own.

export.accessories: [{"id", "bone": the body bone it is attached to, "parts": [skinned part ids], optional "chains":
[rig.add_chains indexes]}] (default: every chain that hangs from bone). The chains and parts leave assembly.glb, which
keeps the body skeleton only, and go to accessory_<id>.glb: its root joint stands for the attachment bone, sits at the
origin without rotation and carries the chains. The file's space is the exported frame of that bone, so a game puts the
file under the bone with no offset and the accessory lies where it did in the scene.

Checked: the accessory parts have weights on the attachment bone and their own chains only, and no other part on those
chains; the accessory file read back, carried through the bone's exported frame, gives the scene positions, joints and
(when test_pose turns one of its bones) the posed shape; and the body skeleton of assembly.glb has the joints of the
rig.skeleton file in the same order, with the same parents and rest. The parent process repeats the skeleton comparison
from the two files on disk. Python 2.7 and 3; the Houdini side is reached through assembly_glb.
"""
import os
import re

from glb_io import inverse, multiply

KEYS = set(('id', 'bone', 'parts', 'chains'))
MAX_ACCESSORIES = 16
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
TEXT = (str, type(u''))
POSITION_TOLERANCE = 1e-4
ROTATION_TOLERANCE = 1e-4
SCENE_TOLERANCE = 1e-4
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def file_name(ident):
    return 'accessory_%s.glb' % ident


def root_name(ident):
    return 'accessory_%s_root' % ident


def validate_accessories(value, skinned, rig, part_ids):
    from input_errors import InputError
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ACCESSORIES:
        raise InputError('export.accessories', 'needs 1 to %d accessories' % MAX_ACCESSORIES, limit=MAX_ACCESSORIES)
    chains = (rig or {}).get('add_chains')
    if not chains:
        raise InputError('export.accessories', 'needs rig.add_chains: the chains are the skeletons of the accessories')
    out, ids, used_parts, used_chains = [], set(), set(), set()
    for i, item in enumerate(value):
        here = 'export.accessories[%d]' % i
        if not isinstance(item, dict) or set(item) - KEYS or not set(('id', 'bone', 'parts')) <= set(item):
            raise InputError(here, 'takes id, bone (the body bone it is attached to), parts and optional chains')
        if not isinstance(item['id'], TEXT) or not IDENT.match(item['id']) or item['id'] in ids:
            raise InputError(here + '.id', 'needs its own lowercase id of 1-24 letters, digits or _ starting with a letter')
        ids.add(item['id'])
        hanging = [c for c, chain in enumerate(chains) if chain['parent'] == item['bone']]
        if not isinstance(item['bone'], TEXT) or not hanging:
            raise InputError(here + '.bone', 'needs the parent bone of one of the rig.add_chains')
        picked = item.get('chains', hanging)
        if not isinstance(picked, list) or not picked or any(type(c) is not int for c in picked) or len(set(picked)) != len(picked) \
                or not set(picked) <= set(hanging):
            raise InputError(here + '.chains', 'needs different rig.add_chains numbers whose parent is this bone (%s)'
                             % ', '.join(str(c) for c in hanging))
        if set(picked) & used_chains:
            raise InputError(here + ('.chains' if 'chains' in item else '.bone'),
                             'chain %d belongs to an earlier accessory' % min(set(picked) & used_chains))
        used_chains |= set(picked)
        parts = item['parts']
        if not isinstance(parts, list) or not parts or any(not isinstance(p, TEXT) for p in parts) or len(set(parts)) != len(parts):
            raise InputError(here + '.parts', 'needs different ids of skinned parts of this job')
        for p in parts:
            if p not in skinned:
                raise InputError(here + '.parts', 'needs ids of skinned parts of this job')
            if p in used_parts:
                raise InputError(here + '.parts', 'part %s belongs to an earlier accessory' % p)
            used_parts.add(p)
        out.append({'id': str(item['id']), 'bone': item['bone'], 'parts': [str(p) for p in parts], 'chains': sorted(picked)})
    if not set(part_ids) - used_parts:
        raise InputError('export.accessories', 'leave at least one part for assembly.glb (the body)')
    return out


def check_bone_uses(export, chains):
    """The other export blocks place things in assembly.glb, which has no accessory bones: refuse a bone it lacks."""
    from input_errors import InputError
    from assembly_spec import node_name
    gone = set(node_name(b['name']) for a in export['accessories'] for c in a['chains'] for b in chains[c]['bones'])
    uses = [('export.colliders[%d].bone' % i, c['bone']) for i, c in enumerate(export.get('colliders') or [])]
    uses += [('export.attachments[%d].bone' % i, a['bone']) for i, a in enumerate(export.get('attachments') or [])]
    uses += [('export.hierarchy[%d].parent_bone' % i, h['parent_bone']) for i, h in enumerate(export.get('hierarchy') or [])
             if h['parent_bone'] is not None]
    for where, bone in uses:
        if node_name(bone) in gone:
            raise InputError(where, 'bone %s goes to an accessory file and is not in assembly.glb' % bone)


def bones_of(accessory, chains):
    """(attachment bone node name, [chain bone node names])."""
    from assembly_spec import node_name
    return node_name(accessory['bone']), [node_name(b['name']) for c in accessory['chains'] for b in chains[c]['bones']]


def check_weights(points, allowed, label):
    """points: per point {bone: weight}; every positive weight must be on an allowed bone."""
    other = {}
    for entry in points:
        for bone, weight in entry.items():
            if weight > 0 and bone not in allowed:
                other[bone] = other.get(bone, 0) + 1
    if other:
        raise ValueError('export.accessories: %s has weights on bones its file does not have: %s' % (
            label, ', '.join('%s (%d points)' % (b, n) for b, n in sorted(other.items())[:8])))


# ---- the body skeleton ----------------------------------------------------------------------------------------------

def original_skeleton(path, unit=None):
    """[{'id', 'parent', 'head' or None, 'world' or None}] of a rig.skeleton file, in the file's joint order. A .glb
    gives whole rest matrices, a .json heads (parents placed before children); an .fbx only the order and parents."""
    from assembly_spec import node_name, parse_skeleton
    from skinned_files import kind, summary
    with open(path, 'rb') as handle:
        data = handle.read()
    if kind(path) is None:
        return [{'id': b['id'], 'parent': b['parent'], 'head': b['head'], 'world': None} for b in parse_skeleton(data, unit)]
    worlds = {}
    if kind(path) == '.glb':
        from glb_io import read_glb
        from skinned_files import GLB_WEIGHT_TOLERANCE
        worlds = read_glb(data, weight_tolerance=GLB_WEIGHT_TOLERANCE)['joints']
    return [{'id': node_name(j['name']), 'parent': None if j['parent'] is None else node_name(j['parent']),
             'head': list(worlds[j['name']][12:15]) if j['name'] in worlds else None, 'world': worlds.get(j['name'])}
            for j in summary(path, data)['joints']]


def _unit_axes(m):
    out = []
    for c in range(3):
        length = sum(v * v for v in m[4 * c:4 * c + 3]) ** .5
        out.extend(v / length for v in m[4 * c:4 * c + 3])
    return out


def check_body(document, worlds, original, keeps_rotation):
    """assembly.glb's skeleton against the skeleton file: the same joints first and in order, parents, rest.

    worlds: {joint name: world matrix} read back; keeps_rotation: joint_axes asked for the file's rotations."""
    nodes = document.get('nodes', [])
    ids = document['skins'][0]['joints'] if document.get('skins') else []
    names = [nodes[i].get('name') for i in ids]
    wanted = [b['id'] for b in original]
    if names[:len(wanted)] != wanted:
        k = [a == b for a, b in zip(names + [None] * len(wanted), wanted)].index(False)
        raise ValueError('body joint %d of assembly.glb is %s, the skeleton file has %s there' % (
            k, names[k] if k < len(names) else 'missing', wanted[k]))
    up = dict((kid, i) for i, node in enumerate(nodes) for kid in node.get('children', []))
    move = turn = 0.
    compared = {'positions': 0, 'rotations': 0}
    for i, bone in zip(ids, original):
        parent = nodes[up[i]].get('name') if up.get(i) in ids else None
        if parent != bone['parent']:
            raise ValueError('body joint %s of assembly.glb hangs from %s, in the skeleton file from %s' % (bone['id'], parent, bone['parent']))
        got = worlds[bone['id']]
        if bone['head'] is not None:
            compared['positions'] += 1
            move = max(move, max(abs(a - b) for a, b in zip(got[12:15], bone['head'])))
        if keeps_rotation and bone['world'] is not None:
            compared['rotations'] += 1
            turn = max(turn, max(abs(a - b) for a, b in zip(_unit_axes(got), _unit_axes(bone['world']))))
    if move > POSITION_TOLERANCE or turn > ROTATION_TOLERANCE:
        raise ValueError('the body skeleton of assembly.glb differs at rest from the skeleton file: positions %.6g m, axes %.6g' % (move, turn))
    result = {'joints': len(wanted), 'order_unchanged': True, 'parents_unchanged': True, 'added_joints': names[len(wanted):],
              'positions_compared': compared['positions'], 'position_max_difference': move,
              'rotations_compared': compared['rotations'], 'rotation_max_difference': turn if compared['rotations'] else None}
    if not compared['rotations']:
        result['note'] = ('rest rotations were not compared: they are for a .glb rig.skeleton with export.joint_axes '
                          '"skeleton" or a reference GLB (other joint_axes give the joints other rotations)')
    return result


# ---- the accessory file ---------------------------------------------------------------------------------------------

def _turned(m, flat, w):
    out = []
    for i in range(0, len(flat), 3):
        x, y, z = flat[i:i + 3]
        out.extend(m[a] * x + m[4 + a] * y + m[8 + a] * z + w * m[12 + a] for a in range(3))
    return out


def to_bone(mesh, info, frame):
    """The writer mesh and its check info moved from the scene into the attachment bone's frame (a rigid matrix)."""
    back = inverse(frame)
    mesh['positions'] = _turned(back, mesh['positions'], 1.)
    if mesh['normals'] is not None:
        mesh['normals'] = _turned(back, mesh['normals'], 0.)
    mesh['targets'] = [(name, _turned(back, values, 0.)) for name, values in mesh['targets']]
    if mesh.get('target_normals') is not None:
        mesh['target_normals'] = [_turned(back, values, 0.) for values in mesh['target_normals']]
    scene = info['P']
    info['P'] = _turned(back, scene, 1.)
    info['offsets'] = [(name, _turned(back, values, 0.)) for name, values in info['offsets']]
    if info.get('normal_offsets') is not None:
        info['normal_offsets'] = [(name, _turned(back, values, 0.)) for name, values in info['normal_offsets']]
    return scene


def local_joints(joints, attach, ident):
    """The scene joints of an accessory (attachment bone first) in the bone's frame, with the root renamed."""
    if not joints or joints[0]['name'] != attach or joints[0]['parent'] is not None or \
            any(j['parent'] is None for j in joints[1:]):
        raise ValueError('accessory %s: its chains do not hang from %s' % (ident, attach))
    back = inverse(joints[0]['world'])
    return [dict(j, name=root_name(ident) if k == 0 else j['name'], world=IDENTITY if k == 0 else multiply(back, j['world']))
            for k, j in enumerate(joints)]


def in_scene(read, frame, ident, attach):
    """The read-back accessory put under the bone: what a game shows when it attaches the file there."""
    back, name_of = inverse(frame), lambda n: attach if n == root_name(ident) else n
    meshes = dict((n, dict(m, POSITION=_turned(frame, m['POSITION'], 1.))) for n, m in read['meshes'].items())
    return {'meshes': meshes, 'joints': dict((name_of(n), multiply(frame, w)) for n, w in read['joints'].items()),
            'inverse_bind': dict((name_of(n), multiply(m, back)) for n, m in read['inverse_bind'].items())}


def scene_error(placed, meshes, infos, scenes, joints):
    """(largest vertex difference, largest joint matrix difference) of the attached file against the scene."""
    vertex = 0.
    for mesh, info, P in zip(meshes, infos, scenes):
        got = placed['meshes'][mesh['name']]['POSITION']
        for v, point in enumerate(info['points']):
            vertex = max(vertex, max(abs(got[3 * v + a] - P[3 * point + a]) for a in range(3)))
    joint = max(max(abs(a - b) for a, b in zip(placed['joints'][j['name']], j['world'])) for j in joints)
    return vertex, joint


# ---- parent process -------------------------------------------------------------------------------------------------

def check_parent(spec, export, folder, skeleton):
    """The files on disk again: each accessory has its own joints, and the body skeleton is that of the file."""
    from glb_io import read_glb
    reports = export.get('accessories') or []
    if [r.get('id') for r in reports] != [a['id'] for a in spec['export']['accessories']]:
        raise ValueError('the accessory files differ from the request')
    chains = spec['rig']['add_chains']
    for accessory, report in zip(spec['export']['accessories'], reports):
        _, own = bones_of(accessory, chains)
        with open(os.path.join(folder, file_name(accessory['id'])), 'rb') as handle:
            read = read_glb(handle.read())
        document = read['document']
        names = [document['nodes'][i]['name'] for i in document['skins'][0]['joints']]
        if names[0] != root_name(accessory['id']) or sorted(names[1:]) != sorted(own) or sorted(read['meshes']) != sorted(report['meshes']) \
                or not report.get('scene_position_max_error', 1.) <= SCENE_TOLERANCE:
            raise ValueError('accessory %s differs from the report' % accessory['id'])
    with open(os.path.join(folder, 'assembly.glb'), 'rb') as handle:
        body = read_glb(handle.read())
    axes = spec['export']['joint_axes']
    found = check_body(body['document'], body['joints'], original_skeleton(skeleton, spec['rig'].get('unit')),
                       axes == 'skeleton' or isinstance(axes, dict))
    if any((export.get('body_skeleton') or {}).get(k) != found[k] for k in ('joints', 'added_joints', 'rotations_compared')):
        raise ValueError('the body skeleton check differs from the report')


def accessories_schema():
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_ACCESSORIES,
            'description': 'GLB only, needs rig.add_chains: write accessories that swing on their own chains to accessory_<id>.glb '
                           'with a skeleton of their own (a root joint in place of the attachment bone, then the chains), in the '
                           'space of that bone: a game puts the file under the bone with no offset. assembly.glb keeps the other '
                           'parts and the body skeleton, whose joint order, parents and rest are compared with rig.skeleton '
                           '(reply export.body_skeleton). An accessory part may have weights only on the bone and its chains '
                           '(chain_weights from "parent"). An FBX, if asked for too, still holds everything',
            'items': {'type': 'object', 'required': ['id', 'bone', 'parts'], 'additionalProperties': False, 'properties': {
                'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'},
                'bone': {'type': 'string', 'maxLength': 64, 'description': 'body bone it is attached to: the parent of its chains'},
                'parts': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': {'type': 'string', 'maxLength': 24},
                          'description': 'skinned parts that move to the file'},
                'chains': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': {'type': 'integer', 'minimum': 0},
                           'description': 'rig.add_chains numbers (default: every chain whose parent is bone)'}}}}
