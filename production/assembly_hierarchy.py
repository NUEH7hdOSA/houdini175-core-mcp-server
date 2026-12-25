"""assembly_job export.hierarchy: an origin (pivot) and a parent for each static mesh of the GLB.

export.hierarchy: [{"mesh": "part" or "part:Name" (split_names), optional "origin": [x, y, z] world metres or "center"
                   (centre of the mesh's world bounds), optional "rotate": [x, y, z] world degrees (x first),
                   optional "parent": another static mesh, or "parent_bone": a bone of the rig}]
The mesh does not move: its vertices are rewritten relative to a node placed at the origin, and any scale of the part is
baked into them, so a listed node has a translation and a rotation only. Left out, origin and rotate stay those of the
part's own transform. Without a parent the mesh stays at the top of the scene. The written file is read back: every
listed node's parent and parent-local matrix are compared with the request, and its vertices, carried through the read
node chain, with the Houdini scene. Meshes that are not listed keep their transform and place.
Python 2.7 and 3, no Houdini imports.
"""
import math

from glb_io import compose, inverse, multiply

TEXT = (str, type(u''))
MAX_ENTRIES = 64
KEYS = set(('mesh', 'origin', 'rotate', 'parent', 'parent_bone'))
LIMIT = 1000.
LOCAL_TOLERANCE = 1e-5
WORLD_TOLERANCE = 1e-4
CONVENTION = ('Column-vector matrices, right-handed, Y up, metres; quaternions [x, y, z, w]. local = inverse(parent '
              'world) x node world, as read back from the GLB.')


def _selector(value, where, part_ids, skinned, split):
    """(part id, name or None) of a mesh selector that names a static mesh."""
    from input_errors import InputError
    from assembly_spec import NAME
    if not isinstance(value, TEXT):
        raise InputError(where, 'needs "part" or, with split_names, "part:Name"')
    part, colon, name = value.partition(':')
    if part not in part_ids:
        raise InputError(where, 'needs the id of a part of this job ("part" or, with split_names, "part:Name")')
    if part in skinned:
        raise InputError(where, 'part %s is skinned: its bones place it, so it takes no origin, parent or child mesh '
                                '(use parent_bone to hang a static part from a bone)' % part)
    if colon and (not split or not NAME.match(name)):
        raise InputError(where, '"part:Name" selects one name value and needs export.split_names true')
    return str(value)


def _vector(value, limit, where):
    from input_errors import InputError
    if not isinstance(value, list) or len(value) != 3 or any(type(v) not in (int, float) or not abs(v) <= limit for v in value):
        raise InputError(where, 'needs 3 numbers from -%g to %g' % (limit, limit))
    return [float(v) for v in value]


def validate_hierarchy(value, part_ids, skinned=(), morphed=(), split=False, rig=None):
    from input_errors import InputError
    from assembly_spec import BONE_NAME
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_ENTRIES:
        raise InputError('export.hierarchy', 'needs 1 to %d entries' % MAX_ENTRIES, limit=MAX_ENTRIES)
    out, seen = [], {}
    for i, item in enumerate(value):
        here = 'export.hierarchy[%d]' % i
        if not isinstance(item, dict) or 'mesh' not in item or set(item) - KEYS:
            raise InputError(here, 'takes mesh and optional origin, rotate, and parent or parent_bone')
        if 'parent' in item and 'parent_bone' in item:
            raise InputError(here, 'give parent (a mesh) or parent_bone, not both')
        mesh = _selector(item['mesh'], here + '.mesh', part_ids, skinned, split)
        if mesh in seen:
            raise InputError(here + '.mesh', '%s is listed twice' % mesh)
        if mesh.partition(':')[0] in morphed:
            raise InputError(here + '.mesh', 'a part with morphs keeps its own transform: leave it out')
        entry = {'mesh': mesh, 'origin': None, 'rotate': None, 'parent': None, 'parent_bone': None}
        if 'origin' in item:
            entry['origin'] = 'center' if item['origin'] == 'center' else _vector(item['origin'], LIMIT, here + '.origin')
        if 'rotate' in item:
            entry['rotate'] = _vector(item['rotate'], 360., here + '.rotate')
        if 'parent' in item:
            entry['parent'] = _selector(item['parent'], here + '.parent', part_ids, skinned, split)
        if 'parent_bone' in item:
            if not rig:
                raise InputError(here + '.parent_bone', 'needs a rig')
            if not isinstance(item['parent_bone'], TEXT) or not BONE_NAME.match(item['parent_bone']):
                raise InputError(here + '.parent_bone', 'needs a bone of the rig')
            entry['parent_bone'] = item['parent_bone']
        seen[mesh] = entry
        out.append(entry)
    for i, entry in enumerate(out):
        chain, at = set(), entry['mesh']
        while at is not None:
            if at in chain:
                raise InputError('export.hierarchy[%d].parent' % i, 'the parents form a loop through %s' % at)
            chain.add(at)
            at = seen[at]['parent'] if at in seen else None
    return out


def rotation(degrees):
    """Column-major 4x4 of Houdini's default rotate order (x first, then y, then z) about the world axes."""
    (sx, cx), (sy, cy), (sz, cz) = [(math.sin(math.radians(d)), math.cos(math.radians(d))) for d in degrees]
    return (cy * cz, cy * sz, -sy, 0., sx * sy * cz - cx * sz, sx * sy * sz + cx * cz, sx * cy, 0.,
            cx * sy * cz + sx * sz, cx * sy * sz - sx * cz, cx * cy, 0., 0., 0., 0., 1.)


def _unscaled(world):
    """The rotation of a uniformly scaled object matrix."""
    out = list(world[:12]) + [0., 0., 0., 1.]
    for c in range(3):
        length = math.sqrt(sum(v * v for v in world[4 * c:4 * c + 3]))
        if length < 1e-9:
            raise ValueError('export.hierarchy: a part transform has no size')
        out[4 * c:4 * c + 3] = [v / length for v in world[4 * c:4 * c + 3]]
    return tuple(out)


def _points(m, flat, w=1.):
    out = []
    for i in range(0, len(flat), 3):
        x, y, z = flat[i:i + 3]
        out.extend(m[a] * x + m[4 + a] * y + m[8 + a] * z + w * m[12 + a] for a in range(3))
    return out


def node_world(entry, world, P):
    """World matrix of the node: a rotation at the origin; world and P: the object's matrix and its local positions."""
    turn = _unscaled(world) if entry['rotate'] is None else rotation(entry['rotate'])
    origin = entry['origin']
    if origin is None:
        origin = world[12:15]
    elif origin == 'center':
        placed = _points(world, P)
        origin = [(min(placed[a::3]) + max(placed[a::3])) / 2. for a in range(3)]
    return tuple(turn[:12]) + tuple(float(v) for v in origin) + (1.,)


def apply(entries, selectors, meshes, infos, joints):
    """Rewrite the listed writer meshes (and their check infos) in place; selectors: the selector of each mesh.

    Returns {mesh name: plan} for check()."""
    from assembly_spec import node_name
    index = dict((s, i) for i, s in enumerate(selectors))
    bones = set(j['name'] for j in joints if j.get('skin', True))
    plans = {}
    for i, entry in enumerate(entries):
        here = 'export.hierarchy[%d]' % i
        for key in ('mesh', 'parent'):
            if entry[key] is not None and entry[key] not in index:
                raise ValueError('%s.%s: no mesh %s is exported; static meshes: %s' % (
                    here, key, entry[key], ', '.join(s for s, m in zip(selectors, meshes) if not m['skinned'])[:300]))
        bone = None if entry['parent_bone'] is None else node_name(entry['parent_bone'])
        if bone is not None and bone not in bones:
            raise ValueError('%s.parent_bone: %s is not a bone of the rig' % (here, entry['parent_bone']))
        mesh, info = meshes[index[entry['mesh']]], infos[index[entry['mesh']]]
        old, P = mesh['world'], info['P']
        world = node_world(entry, old, P)
        change = multiply(inverse(world), old)
        turn = _unscaled(change)
        plans[mesh['name']] = {'scene_world': old, 'scene_P': P, 'points': info['points'], 'world': world,
                               'parent': bone if bone is not None else
                               None if entry['parent'] is None else meshes[index[entry['parent']]]['name'],
                               'parent_kind': 'bone' if bone is not None else 'mesh' if entry['parent'] else 'scene'}
        mesh['positions'] = _points(change, mesh['positions'])
        if mesh['normals'] is not None:
            mesh['normals'] = _points(turn, mesh['normals'], 0.)
        info['P'] = _points(change, P)
        mesh['world'] = info['world'] = world
        if entry['parent'] is not None:
            mesh['parent_mesh'] = plans[mesh['name']]['parent']
        elif bone is not None:
            mesh['parent_joint'] = bone
    return plans


def parents(document):
    """{mesh node name: its parent node's name or None} of the read GLB."""
    nodes, up = document.get('nodes', []), {}
    for node in nodes:
        for kid in node.get('children', []):
            up[kid] = node.get('name')
    return dict((n.get('name'), up.get(i)) for i, n in enumerate(nodes) if 'mesh' in n)


def check(plans, read, joints, holder=None):
    """{mesh name: record} after comparing the read GLB with the plans; holder: the node unparented meshes hang from."""
    found = parents(read['document'])
    local = dict((n.get('name'), compose(n)) for n in read['document']['nodes'] if 'mesh' in n)
    worlds = dict((j['name'], j['world']) for j in joints)
    records = {}
    for name, plan in sorted(plans.items()):
        want = plan['parent'] if plan['parent'] is not None else holder
        if found.get(name, '?') != want:
            raise ValueError('GLB mesh %s hangs from %s, not from %s' % (name, found.get(name), want))
        above = None
        if want is not None:
            above = worlds[want] if plan['parent_kind'] != 'mesh' else \
                plans[want]['world'] if want in plans else read['meshes'][want]['world']
        expected = plan['world'] if above is None else multiply(inverse(above), plan['world'])
        error = max(abs(a - b) for a, b in zip(local[name], expected))
        # The unrounded comparison is relative to the size of the numbers: node values are JSON doubles.
        if error > LOCAL_TOLERANCE * max(1., max(abs(v) for v in expected)):
            raise ValueError('GLB mesh %s local transform differs by %.6g' % (name, error))
        got = _points(read['meshes'][name]['world'], read['meshes'][name]['POSITION'])
        scene = _points(plan['scene_world'], [v for p in plan['points'] for v in plan['scene_P'][3 * p:3 * p + 3]])
        moved = max([abs(a - b) for a, b in zip(got, scene)] or [0.])
        if len(got) != len(scene) or moved > WORLD_TOLERANCE:
            raise ValueError('GLB mesh %s moved by %.6g when its origin changed' % (name, moved))
        node = [n for n in read['document']['nodes'] if n.get('name') == name and 'mesh' in n][0]
        records[name] = {'parent': want, 'parent_kind': plan['parent_kind'],
                         'origin_world': [round(v, 9) for v in read['meshes'][name]['world'][12:15]],
                         'local': {'position': [round(v, 9) for v in local[name][12:15]],
                                   'quaternion': [round(v, 9) for v in node.get('rotation', (0., 0., 0., 1.))]},
                         'local_max_error': error, 'world_position_max_error': moved}
    return records


def check_parent(entries, report, document):
    """Parent process: the GLB on disk has every reported node under the reported parent, one per request entry."""
    found = parents(document)
    records = (report or {}).get('nodes') or {}
    if len(records) != len(entries):
        raise ValueError('the export hierarchy was not checked')
    for name, item in records.items():
        if name not in found or found[name] != item.get('parent') or not item.get('local_max_error', 1.) <= LOCAL_TOLERANCE * LIMIT \
                or not item.get('world_position_max_error', 1.) <= WORLD_TOLERANCE:
            raise ValueError('the export hierarchy differs from the report at %s' % name)


def hierarchy_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    mesh = {'type': 'string', 'maxLength': 80}
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_ENTRIES,
            'description': 'GLB only: origin (pivot) and parent of static meshes, for pieces a game moves on their own. The '
                           'mesh stays where it is; its vertices are rewritten relative to the node, part scale baked in. '
                           'After writing, each node\'s parent and parent-local transform are read back and compared '
                           '(reply export.glb.hierarchy). Hiding or moving a parent in a game carries its children',
            'items': {'type': 'object', 'required': ['mesh'], 'additionalProperties': False, 'properties': {
                'mesh': dict(mesh, description='"part" (a part without skin or morphs) or, with split_names, "part:Name"'),
                'origin': {'description': 'world metres, or "center" (middle of the mesh bounds); default the part translate',
                           'oneOf': [vec, {'type': 'string', 'enum': ['center']}]},
                'rotate': dict(vec, description='world axes of the node, degrees, x then y then z; default the part rotate'),
                'parent': dict(mesh, description='another static mesh, same form as mesh (default: top of the scene)'),
                'parent_bone': {'type': 'string', 'maxLength': 64, 'description': 'or a bone of the rig: the mesh follows it rigidly'}}}}
