"""assembly_job GLB export (worker, Python 2.7): the reopened scene written by glb_io and read back against Houdini.

Same meshes as the FBX export (part_<id>, or part_<id>__<Name> with split_names): polygons fanned into triangles,
one glTF vertex per distinct point and corner value (uv, N), uv v flipped to the glTF top-left origin. Skinned parts
carry JOINTS_0/WEIGHTS_0 (the 4 largest weights renormalised; the dropped share is reported) and share one skin over
every bone; morphs become POSITION morph targets named in mesh.extras.targetNames; other parts are static meshes
placed by their object transform. The written file is parsed again (glb_io.read_glb checks the glTF structure) and
compared with the scene: vertex positions per polygon corner, normals, uv, weights, morph offsets, bone positions
and inverse bind matrices.
"""
import math
import os

from glb_io import four_influences, multiply, read_glb, triangulate, write_glb

FILE = 'assembly.glb'
POSITION_TOLERANCE = 1e-5
WEIGHT_TOLERANCE = 1e-5
MATRIX_TOLERANCE = 1e-4


def _hou():
    import hou
    return hou


def _attribute(geo, name, size):
    for owner, values in (('vertex', geo.findVertexAttrib), ('point', geo.findPointAttrib)):
        attrib = values(name)
        if attrib is not None and attrib.size() >= size and attrib.dataType() == _hou().attribData.Float:
            flat = (geo.vertexFloatAttribValues if owner == 'vertex' else geo.pointFloatAttribValues)(name)
            return owner, attrib.size(), flat
    return None, 0, None


def _polygons(geo, label):
    polygons, corners = [], []
    import hou
    for prim in geo.prims():
        if prim.type() != hou.primType.Polygon or not prim.isClosed():
            raise ValueError('%s holds a %s primitive: only closed polygons can be written to GLB' % (label, prim.type()))
        vertices = prim.vertices()
        polygons.append([v.point().number() for v in vertices])
        corners.append([v.linearNumber() for v in vertices])
    return polygons, corners


def _value(owner, size, flat, width, point, corner):
    if owner is None:
        return None
    index = corner if owner == 'vertex' else point
    return tuple(flat[index * size:index * size + width])


def _material_paths(geo):
    for name in ('shop_materialpath', 'material'):
        attrib = geo.findPrimAttrib(name)
        if attrib is not None and attrib.dataType() == _hou().attribData.String:
            return list(geo.primStringAttribValues(name))
    return None


def mesh_data(geo, label, skin, offsets, world, table=None, colors=False):
    """(writer mesh, check info) for one mesh. skin: (per-point {bone: weight}, joint index) or None;
    offsets: [(morph name, flat per-point offsets)]; world: object matrix (static meshes) or None; table: a
    MaterialTable giving each primitive's material (one primitive per material, polygons kept in order within it);
    colors: write Cd and Alpha as COLOR_0."""
    polygons, corners = _polygons(geo, label)
    groups = [None] * len(polygons)
    if table is not None:
        paths = _material_paths(geo) or [''] * len(polygons)
        groups = [table.index(path) for path in paths]
        order = sorted(range(len(polygons)), key=lambda k: groups[k])
        polygons, corners, groups = [polygons[k] for k in order], [corners[k] for k in order], [groups[k] for k in order]
    uv = _attribute(geo, 'uv', 2)
    uv2 = _attribute(geo, 'uv2', 2)
    normal = _attribute(geo, 'N', 3)
    cd = _attribute(geo, 'Cd', 3) if colors else (None, 0, None)
    alpha = _attribute(geo, 'Alpha', 1) if colors else (None, 0, None)
    keyed = [a for a in (uv, uv2, normal, cd, alpha) if a[0] == 'vertex']
    keys = None
    if keyed:
        keys = [tuple(_value(a[0], a[1], a[2], w, None, c) if a[0] == 'vertex' else None for a, w in ((uv, 2), (uv2, 2), (normal, 3), (cd, 3), (alpha, 1)))
                for polygon in corners for c in polygon]
    points, kept, indices = triangulate(polygons, keys)
    P = geo.pointFloatAttribValues('P')
    positions, normals = [], [] if normal[0] else None
    tints = [] if cd[0] or alpha[0] else None
    uvs, uvs2 = [] if uv[0] else None, [] if uv2[0] else None
    for point, key in zip(points, kept if keys is not None else [(None,) * 5] * len(points)):
        positions.extend(P[3 * point:3 * point + 3])
        for values, attrib, slot in ((uvs, uv, 0), (uvs2, uv2, 1)):
            if values is not None:
                u, v = key[slot] if attrib[0] == 'vertex' else _value(attrib[0], attrib[1], attrib[2], 2, point, None)
                values.extend((u, 1. - v))
        if tints is not None:
            for attrib, slot, width in ((cd, 3, 3), (alpha, 4, 1)):
                got = (1.,) * width if attrib[0] is None else key[slot] if attrib[0] == 'vertex' else _value(attrib[0], attrib[1], attrib[2], width, point, None)
                tints.extend(min(1., max(0., x)) for x in got)
        if normals is not None:
            n = key[2] if normal[0] == 'vertex' else _value(normal[0], normal[1], normal[2], 3, point, None)
            length = math.sqrt(sum(x * x for x in n))
            if length < 1e-12:
                normals = None
            else:
                normals.extend(x / length for x in n)
    primitives, start = [], 0
    for polygon, group in zip(polygons, groups):
        end = start + 3 * (len(polygon) - 2)
        if primitives and primitives[-1]['material'] == group:
            primitives[-1]['indices'].extend(indices[start:end])
        else:
            primitives.append({'material': group, 'indices': list(indices[start:end])})
        start = end
    mesh = {'name': label, 'world': world, 'skinned': skin is not None, 'positions': positions, 'normals': normals,
            'uvs': uvs, 'uvs2': uvs2, 'colors': tints, 'indices': indices, 'primitives': primitives,
            'targets': [(name, [o for p in points for o in values[3 * p:3 * p + 3]]) for name, values in offsets]}
    trimmed, most = [], 0
    if skin is not None:
        per_point, joint_index = skin
        joints, weights = [], []
        for point in points:
            j, w, cut = four_influences(per_point[point], joint_index)
            joints.extend(j)
            weights.extend(w)
            trimmed.append(cut)
            most = max(most, len(per_point[point]))
        mesh.update(joints=joints, weights=weights)
    info = {'polygons': polygons, 'P': P, 'points': points, 'skin': skin, 'offsets': offsets, 'world': world,
            'corners': corners, 'keys': keys,
            'trimmed_points': sum(1 for t in trimmed if t > 0), 'largest_trimmed_share': max(trimmed or [0.]),
            'most_influences': most, 'normals': normals is not None, 'uvs': uvs is not None,
            'colors_left_out': not colors and any(find('Cd') is not None for find in (geo.findVertexAttrib, geo.findPointAttrib))}
    return mesh, info


def compare(read, mesh, info):
    """Check one read-back mesh against the scene; returns its report numbers."""
    pos, tri = read['POSITION'], read['indices']
    P, worst, k = info['P'], 0., 0
    for polygon in info['polygons']:
        order = list(reversed(polygon))
        for i in range(1, len(order) - 1):
            for corner, point in zip(tri[k:k + 3], (order[0], order[i], order[i + 1])):
                worst = max(worst, max(abs(pos[3 * corner + a] - P[3 * point + a]) for a in range(3)))
            k += 3
    if k != len(tri):
        raise ValueError('holds %d triangle corners, the polygons give %d' % (len(tri), k))
    if worst > POSITION_TOLERANCE:
        raise ValueError('positions differ by %.6g' % worst)
    result = {'vertices': len(pos) // 3, 'triangles': len(tri) // 3, 'position_max_error': worst,
              'normals': 'NORMAL' in read, 'uvs': 'TEXCOORD_0' in read, 'uvs2': 'TEXCOORD_1' in read,
              'vertex_colors': 'COLOR_0' in read}
    if info.get('colors_left_out'):
        result['vertex_colors_left_out'] = 'Cd is there; export.vertex_colors true writes it'
    if [(p['material'], len(p['indices'])) for p in read['primitives']] != [(p.get('material'), len(p['indices'])) for p in mesh.get('primitives') or [mesh]]:
        raise ValueError('primitives or their materials differ from the scene')
    result['primitives'] = [{'material': p['material'], 'triangles': len(p['indices']) // 3} for p in read['primitives']]
    for name, key in (('NORMAL', 'normals'), ('TEXCOORD_0', 'uvs'), ('TEXCOORD_1', 'uvs2'), ('COLOR_0', 'colors')):
        if (name in read) != (mesh.get(key) is not None):
            raise ValueError('%s differs from the scene' % name)
        if name in read:
            error = max([abs(a - b) for a, b in zip(read[name], mesh[key])] or [0.])
            if error > POSITION_TOLERANCE:
                raise ValueError('%s differs by %.6g' % (name, error))
    if info['skin'] is not None:
        per_point, joint_index = info['skin']
        names = dict((i, b) for b, i in joint_index.items())
        error = 0.
        for v, point in enumerate(info['points']):
            got = {}
            for j, w in zip(read['JOINTS_0'][4 * v:4 * v + 4], read['WEIGHTS_0'][4 * v:4 * v + 4]):
                if w:
                    got[names[j]] = got.get(names[j], 0.) + w
            want = per_point[point]
            total = sum(want.values())
            for bone in set(got) | set(want):
                error = max(error, abs(got.get(bone, 0.) - want.get(bone, 0.) / total))
        allowed = info['largest_trimmed_share'] + WEIGHT_TOLERANCE
        if error > allowed:
            raise ValueError('weights differ by %.6g' % error)
        result.update(weight_max_error=error, trimmed_points=info['trimmed_points'],
                      largest_trimmed_share=info['largest_trimmed_share'], most_influences=info['most_influences'])
    elif 'JOINTS_0' in read:
        raise ValueError('is skinned in the GLB but not in the scene')
    if [n for n, _ in read['targets']] != [n for n, _ in info['offsets']]:
        raise ValueError('morph targets %s differ from the morphs' % ', '.join(n for n, _ in read['targets'][:8]))
    morphs = []
    for (name, got), (_, want) in zip(read['targets'], info['offsets']):
        error = max([max(abs(got[3 * v + a] - want[3 * p + a]) for a in range(3)) for v, p in enumerate(info['points'])] or [0.])
        if error > POSITION_TOLERANCE:
            raise ValueError('morph %s differs by %.6g' % (name, error))
        morphs.append({'name': name, 'max_error': error})
    if morphs:
        result['morphs'] = morphs
    if info.get('normal_offsets') is not None:
        got = read.get('target_normals')
        if got is None or len(got) != len(info['normal_offsets']):
            raise ValueError('morph targets have no NORMAL deltas')
        for item, (name, want) in zip(got, info['normal_offsets']):
            if len(item) != len(want):
                raise ValueError('morph %s NORMAL deltas do not match its vertices' % name)
            error = max([abs(a - b) for a, b in zip(item, want)] or [0.])
            if error > POSITION_TOLERANCE:
                raise ValueError('morph %s NORMAL deltas differ by %.6g' % (name, error))
            for entry in morphs:
                if entry['name'] == name:
                    entry['normal_max_error'] = error
    elif 'target_normals' in read:
        raise ValueError('morph targets have NORMAL deltas that were not written')
    if info['world'] is not None:
        error = max(abs(a - b) for a, b in zip(read['world'], info['world']))
        if error > MATRIX_TOLERANCE:
            raise ValueError('object transform differs by %.6g' % error)
    return result


def _joints(bones, axes, frames=None, wrappers=(), first=()):
    """Joints with parents before children, otherwise in the rig's node order; bones: {name: Houdini bone object}.
    axes 'bone': each joint keeps its bone's frame (Houdini bones point along -Z); 'world': joints only move to the bone
    heads and keep the world axes (no rest rotation), the layout many game skeletons use; 'skeleton' or 'reference':
    frames {name: 3x3 rows} give the rest rotations (bones without one keep their bone frame). wrappers: [(name, world)]
    from the top down, nodes put above the skeleton roots (not skin joints). first: bones that come first, in this order
    whatever their parents (the order of a skeleton file)."""
    rank = {}
    for name, node in bones.items():
        rank[name] = [c.name() for c in node.parent().children()].index(name)
    names = sorted(bones, key=lambda n: rank[n])
    parent = {}
    for name in names:
        inputs = [n for n in bones[name].inputs() if n is not None]
        parent[name] = inputs[0].name() if inputs and inputs[0].name() in bones else None
    order, placed = [], set()
    while len(order) < len(names):
        before = len(order)
        for name in names:
            if name not in placed and (parent[name] is None or parent[name] in placed):
                order.append(name)
                placed.add(name)
        if len(order) == before:
            raise ValueError('the bones do not form a tree')
    if first:
        order = list(first) + [n for n in order if n not in set(first)]
    index = dict((n, i) for i, n in enumerate(order))
    top = len(order) + len(wrappers) - 1 if wrappers else None

    def world(name):
        matrix = tuple(bones[name].worldTransform().asTuple())
        if axes == 'world':
            return (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.) + matrix[12:16]
        if frames and name in frames:
            rows = frames[name]
            return tuple(v for c in range(3) for v in (rows[0][c], rows[1][c], rows[2][c], 0.)) + tuple(matrix[12:15]) + (1.,)
        return matrix
    joints = [{'name': n, 'parent': top if parent[n] is None else index[parent[n]], 'world': world(n)} for n in order]
    for k, (name, matrix) in enumerate(wrappers):
        joints.append({'name': name, 'parent': None if k == 0 else len(order) + k - 1, 'world': tuple(matrix), 'skin': False})
    return joints, index


def joint_frames(hou, bones, axes, skeleton=None, import_folder=None, declared=None):
    """(frames, wrappers, report) for the joint_axes value: 'bone' and 'world' need none."""
    if axes == 'skeleton':
        from assembly_joints import skeleton_frames
        try:
            frames, report = skeleton_frames([b for b in skeleton if b['id'] in bones and 'chain' not in b], declared)
        except ValueError as error:
            raise ValueError('export.joint_axes "skeleton": %s' % error)
        return frames, (), dict(report, source='skeleton file')
    if not isinstance(axes, dict):
        return None, (), {}
    import hashlib
    from assembly_joints import glb_document, reference_frames
    from assembly_fbx import import_input
    name, digest = axes['reference']['file'], axes['reference']['sha256']
    path = import_input(import_folder, name)
    if path is None:
        raise ValueError('export.joint_axes.reference: %s is not in the import folder' % name)
    with open(path, 'rb') as handle:
        data = handle.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('export.joint_axes.reference: %s does not have the given SHA-256' % name)
    heads = dict((n, list(node.worldTransform().extractTranslates())) for n, node in bones.items())
    frames, wrappers, report = reference_frames(glb_document(data), heads)
    if not frames:
        raise ValueError('export.joint_axes.reference: no joint of %s has the name of a bone' % name)
    return frames, wrappers, dict(report, source=name)


def _pose_check(hou, plan, bones, joints, read, meshes, infos, pose):
    """Rotate pose['bone'] in Houdini and only that joint's local rotation in the GLB; skin the read-back vertices
    with the GLB joints and inverse binds and compare with the Houdini skin. Returns the report numbers."""
    from assembly_rig import POSE_TOLERANCE
    from assembly_spec import node_name
    from glb_io import inverse
    name = node_name(pose['bone'])
    rest = dict((n, tuple(b.worldTransform().asTuple())) for n, b in bones.items())
    bone = bones[name]
    before = bone.parmTuple('r').eval()
    bone.parmTuple('r').set([a + b for a, b in zip(before, pose['rotate'])])
    try:
        posed = dict((n, tuple(b.worldTransform().asTuple())) for n, b in bones.items())
        shapes = {}
        for mesh_name_, part, source, obj, pairs, kind in plan:
            if part['skin']:
                node = obj.displayNode()
                node.cook(force=True)
                shapes[mesh_name_] = node.geometry().pointFloatAttribValues('P')
    finally:
        bone.parmTuple('r').set(before)
    k = [j['name'] for j in joints].index(name)
    locals_ = []
    for j in joints:
        parent = IDENTITY if j['parent'] is None else joints[j['parent']]['world']
        locals_.append(multiply(inverse(parent), j['world']))
    delta = multiply(posed[name], inverse(rest[name]))
    parent = IDENTITY if joints[k]['parent'] is None else joints[joints[k]['parent']]['world']
    locals_[k] = multiply(inverse(parent), multiply(delta, joints[k]['world']))
    worlds = [None] * len(joints)

    def world_of(i):
        # parent nodes above the skeleton come after the skin joints, so walk up rather than in list order
        if worlds[i] is None:
            parent = joints[i]['parent']
            worlds[i] = locals_[i] if parent is None else multiply(world_of(parent), locals_[i])
        return worlds[i]
    for i in range(len(joints)):
        world_of(i)
    joint_error = 0.
    for j, w in zip(joints, worlds):
        if j.get('skin', True):
            want = multiply(multiply(posed[j['name']], inverse(rest[j['name']])), j['world'])
            joint_error = max(joint_error, max(abs(a - b) for a, b in zip(w, want)))
    skin_order = [j['name'] for j in joints if j.get('skin', True)]
    skinning = [multiply(worlds[[x['name'] for x in joints].index(n)], read['inverse_bind'][n]) for n in skin_order]
    moving = set([k])
    for _ in joints:
        moving |= set(i for i, j in enumerate(joints) if j['parent'] in moving)
    moving = set(skin_order.index(joints[i]['name']) for i in moving if joints[i].get('skin', True))
    still, still_motion = 0, 0.
    result, worst, trimmed = [], 0., 0
    for mesh, info in zip(meshes, infos):
        if not mesh['skinned']:
            continue
        got = read['meshes'][mesh['name']]
        P, J, W, target = got['POSITION'], got['JOINTS_0'], got['WEIGHTS_0'], shapes[mesh['name']]
        error = 0.
        for v, point in enumerate(info['points']):
            x, y, z = P[3 * v:3 * v + 3]
            out = [0., 0., 0.]
            for j, w in zip(J[4 * v:4 * v + 4], W[4 * v:4 * v + 4]):
                if w:
                    m = skinning[j]
                    for a in range(3):
                        out[a] += w * (m[a] * x + m[4 + a] * y + m[8 + a] * z + m[12 + a])
            error = max(error, max(abs(out[a] - target[3 * point + a]) for a in range(3)))
            if not any(w and j in moving for j, w in zip(J[4 * v:4 * v + 4], W[4 * v:4 * v + 4])):
                # weighted to no bone that the test pose moves: must stay put, in the GLB and in Houdini
                still += 1
                still_motion = max(still_motion, max(abs(out[a] - P[3 * v + a]) for a in range(3)),
                                   max(abs(target[3 * point + a] - P[3 * v + a]) for a in range(3)))
        trimmed += info['trimmed_points']
        worst = max(worst, error)
        result.append({'name': mesh['name'], 'max_error': error})
    if joint_error > MATRIX_TOLERANCE or (worst > POSE_TOLERANCE and not trimmed):
        raise ValueError('GLB test pose differs from Houdini: joints %.6g, vertices %.6g' % (joint_error, worst))
    if still_motion > STILL_TOLERANCE:
        raise ValueError('GLB test pose moves vertices weighted to no moved bone by %.6g' % still_motion)
    return {'bone': pose['bone'], 'rotate': pose['rotate'], 'joint_max_error': joint_error, 'vertex_max_error': worst,
            'trimmed_points': trimmed, 'meshes': result, 'unmoved_vertices': still, 'unmoved_max_motion': still_motion}


def skeleton_match(document, bones):
    """The GLB skin's joint names and parents against the Houdini bones (ValueError when they differ)."""
    nodes = document.get('nodes', [])
    skins = document.get('skins', [])
    ids = skins[0]['joints'] if skins else []
    parent = {}
    for index, node in enumerate(nodes):
        for kid in node.get('children', []):
            parent[kid] = index
    read = dict((nodes[i].get('name'), nodes[parent[i]].get('name') if parent.get(i) in ids else None) for i in ids)
    return _same_tree('GLB', read, bones)


def _same_tree(label, read, bones):
    want = {}
    for name, node in bones.items():
        up = [n for n in node.inputs() if n is not None]
        want[name] = up[0].name() if up and up[0].name() in bones else None
    if read != want:
        wrong = sorted(n for n in set(read) | set(want) if read.get(n, '?') != want.get(n, '?'))
        raise ValueError('%s joints or their parents differ from the rig: %s' % (label, ', '.join(wrong[:8])))
    return {'bones': len(read), 'names_parents_match': True}


STILL_TOLERANCE = 1e-4  # as the rest check (assembly_rig.REST_TOLERANCE): float32 skinning of large meshes rounds near 1e-5
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


REST_DELTAS_FILE = 'joint_axes.json'


def write_rest_deltas(folder, bones, joints, read):
    """Write export/joint_axes.json: per joint the Houdini bone frame, the exported joint frame (as read back from the
    GLB), the rest delta between them and the parent-local rest rotation; returns its summary."""
    import json
    from assembly_joints import rest_deltas
    worlds = dict((n, tuple(node.worldTransform().asTuple())) for n, node in bones.items())
    back = [dict(j, world=tuple(read['joints'].get(j['name'], j['world']))) if j.get('skin', True) else j for j in joints]
    entries, summary = rest_deltas(worlds, back)
    with open(os.path.join(folder, REST_DELTAS_FILE), 'w') as handle:
        handle.write(json.dumps({'convention': summary['convention'], 'joints': entries}, sort_keys=True, indent=1))
    largest = sorted(entries, key=lambda n: -entries[n]['rest_delta_angle_deg'])[:8]
    return dict(summary, file='export/' + REST_DELTAS_FILE,
                largest=dict((n, entries[n]['rest_delta_angle_deg']) for n in largest))


def _pose_bone(pose):
    from assembly_spec import node_name
    return node_name(pose['bone'])


def _export_accessory(hou, accessory, plan, bones, regions, cook, folder, export, frames, pose, chains):
    """Write and check one accessory file (assembly_accessory): its parts and chains in the attachment bone's frame."""
    import assembly_accessory as aa
    from assembly_materials import MaterialTable
    ident = accessory['id']
    attach, own = aa.bones_of(accessory, chains)
    plan = [m for m in plan if m[1]['id'] in accessory['parts']]
    bones = dict((n, b) for n, b in bones.items() if n == attach or n in own)
    joints, joint_index = _joints(bones, export['joint_axes'], frames, (), [attach] + own)
    table = MaterialTable(hou, folder, export.get('materials'), export.get('textures', 'embed'))
    for name, part, source, _, _, _ in plan:
        aa.check_weights(_scene_weights(cook(source, 'mesh ' + name), regions), set(bones), 'mesh %s of accessory %s' % (name, ident))
    meshes, infos, normal_settings = _meshes(hou, plan, regions, joint_index, cook, export, table)
    frame = joints[0]['world']
    scenes = [aa.to_bone(mesh, info, frame) for mesh, info in zip(meshes, infos)]
    placed_joints = aa.local_joints(joints, attach, ident)
    path = os.path.join(folder, aa.file_name(ident))
    with open(path, 'wb') as handle:
        handle.write(write_glb({'joints': placed_joints, 'meshes': meshes, 'materials': table.materials, 'images': table.images}))
    with open(path, 'rb') as handle:
        read = read_glb(handle.read())
    if sorted(read['meshes']) != sorted(m['name'] for m in meshes):
        raise ValueError('accessory %s: its meshes differ from the parts' % ident)
    checks = []
    for mesh, info in zip(meshes, infos):
        try:
            checks.append(dict(compare(read['meshes'][mesh['name']], mesh, info), name=mesh['name']))
        except ValueError as error:
            raise ValueError('accessory %s mesh %s %s' % (ident, mesh['name'], error))
    placed = aa.in_scene(read, frame, ident, attach)
    vertex, joint = aa.scene_error(placed, meshes, infos, scenes, joints)
    bind = max(abs(a - b) for j in placed_joints
               for a, b in zip(multiply(read['inverse_bind'][j['name']], read['joints'][j['name']]), IDENTITY))
    if vertex > aa.SCENE_TOLERANCE or joint > MATRIX_TOLERANCE or bind > MATRIX_TOLERANCE:
        raise ValueError('accessory %s put under %s misses the scene: vertices %.6g, joints %.6g, inverse bind %.6g'
                         % (ident, attach, vertex, joint, bind))
    result = {'id': ident, 'file': 'export/' + aa.file_name(ident), 'bone': attach, 'root_joint': aa.root_name(ident),
              'joints': [j['name'] for j in placed_joints], 'meshes': [m['name'] for m in meshes], 'mesh_checks': checks,
              'scene_position_max_error': vertex, 'scene_joint_max_error': joint, 'inverse_bind_max_error': bind, 'test_pose': None}
    if normal_settings:
        result['morph_normals'] = normal_settings
    if pose and _pose_bone(pose) in bones:
        result['test_pose'] = _pose_check(hou, plan, bones, joints, placed, meshes, infos, pose)
    return result


def _scene_weights(geo, regions):
    from assembly_rig import weights
    return [dict((regions[r][0], w) for r, w in entry) for entry in weights(geo, len(regions))[0]]


def _meshes(hou, plan, regions, joint_index, cook, export, table):
    """(writer meshes, their check infos, {mesh: morph normal settings}) of the plan's meshes."""
    from assembly_fbx import _offsets
    from assembly_rig import weights
    meshes, infos, normal_settings = [], [], {}
    for name, part, source, obj, pairs, kind in plan:
        geo = cook(source, 'mesh ' + name)
        skin = None
        if part['skin']:
            points, _ = weights(geo, len(regions))
            skin = ([dict((regions[r][0], w) for r, w in entry) for entry in points], joint_index)
        offsets = [(morph, _offsets(geo, attribute, kind)) for morph, attribute in pairs]
        mesh, info = mesh_data(geo, name, skin, offsets, None if part['skin'] else tuple(obj.worldTransform().asTuple()), table, bool(export.get('vertex_colors')))
        if export.get('morph_normals') and pairs:
            from assembly_morph_normals import add_morph_normals
            try:
                normal_settings[name] = add_morph_normals(hou, geo, source, obj, name, pairs, mesh, info, cook,
                                                export['morph_normals'] if export['morph_normals'] is not True else None)
            except ValueError as error:
                raise ValueError('GLB mesh %s %s' % (name, error))
        meshes.append(mesh)
        infos.append(info)
    return meshes, infos, normal_settings


def export_glb(hou, plan, bones, regions, cook, folder, export, skeleton=None, import_folder=None, pose=None, declared=None,
               chains=None, original=None):
    """Write and check artifacts/export/assembly.glb. plan: [(mesh name, part, source node, object, morph pairs, kind)];
    export: the validated export block (joint_axes, materials, textures). With export.accessories, their parts and chain
    bones go to files of their own (chains: rig.add_chains; original: the skeleton file's joints, whose order is kept)."""
    from assembly_materials import MaterialTable
    axes = export['joint_axes']
    frames, wrappers, axes_report = joint_frames(hou, bones, axes, skeleton, import_folder, declared) if bones else (None, (), {})
    accessories, whole_plan, all_bones, full_pose = export.get('accessories') or [], plan, bones, pose
    if accessories:
        from assembly_accessory import bones_of
        moved = set(p for a in accessories for p in a['parts'])
        gone = set(b for a in accessories for b in bones_of(a, chains)[1])
        plan = [m for m in plan if m[1]['id'] not in moved]
        bones = dict((n, b) for n, b in bones.items() if n not in gone)
        if pose and _pose_bone(pose) in gone:
            pose = None  # turned in its accessory file instead
    joints, joint_index = _joints(bones, axes, frames, wrappers, [b['id'] for b in original or []]) if bones else ([], {})
    table = MaterialTable(hou, folder, export.get('materials'), export.get('textures', 'embed'))
    if accessories:
        from assembly_accessory import check_weights
        for name, part, source, _, _, _ in plan:
            if part['skin']:
                check_weights(_scene_weights(cook(source, 'mesh ' + name), regions), set(bones), 'mesh %s of assembly.glb' % name)
    meshes, infos, normal_settings = _meshes(hou, plan, regions, joint_index, cook, export, table)
    nodes = None
    if export.get('hierarchy'):
        import assembly_hierarchy
        selectors = [part['id'] + (':' + part['piece'] if part.get('piece') else '') for _, part, _, _, _, _ in plan]
        nodes = assembly_hierarchy.apply(export['hierarchy'], selectors, meshes, infos, joints)
    shapes = None
    if export.get('colliders'):
        from assembly_colliders import local_shapes
        shapes = local_shapes(export['colliders'], dict((j['name'], j['world']) for j in joints if j.get('skin', True)))
        for joint in joints:
            if joint['name'] in shapes:
                joint['extras'] = {'colliders': shapes[joint['name']]}
    scene = {'joints': joints, 'meshes': meshes, 'materials': table.materials, 'images': table.images}
    if wrappers:
        scene['mesh_parent'] = len(joints) - len(wrappers)  # the top parent node, as the reference holds its meshes
    data = write_glb(scene)
    path = os.path.join(folder, FILE)
    with open(path, 'wb') as handle:
        handle.write(data)
    with open(path, 'rb') as handle:
        read = read_glb(handle.read())
    if sorted(read['meshes']) != sorted(m['name'] for m in meshes):
        raise ValueError('GLB meshes differ from the parts')
    if len(read['document'].get('materials', [])) != len(table.materials) or len(read['images']) != len(table.images):
        raise ValueError('GLB materials or images differ from the scene')
    report = []
    for mesh, info in zip(meshes, infos):
        try:
            item = compare(read['meshes'][mesh['name']], mesh, info)
        except ValueError as error:
            raise ValueError('GLB mesh %s %s' % (mesh['name'], error))
        report.append(dict(item, name=mesh['name']))
    worst = bind = 0.
    for joint in joints:
        if not joint.get('skin', True):
            got = read['node_worlds'].get(joint['name'])
            if got is None:
                raise ValueError('GLB parent node %s is missing' % joint['name'])
            worst = max(worst, max(abs(a - b) for a, b in zip(got, joint['world'])))
            continue
        got = read['joints'][joint['name']]
        worst = max(worst, max(abs(a - b) for a, b in zip(got, joint['world'])))
        product = multiply(read['inverse_bind'][joint['name']], got)
        bind = max(bind, max(abs(a - b) for a, b in zip(product, IDENTITY)))
    if worst > MATRIX_TOLERANCE or bind > MATRIX_TOLERANCE:
        raise ValueError('GLB joint transforms differ by %.6g (inverse bind %.6g)' % (worst, bind))
    result = {'bones': len([j for j in joints if j.get('skin', True)]),
              'joint_axes': 'reference' if isinstance(axes, dict) else axes, 'joint_matrix_max_error': worst,
              'inverse_bind_max_error': bind, 'meshes': report,
              'materials': [dict(r, index=k) for k, r in enumerate(table.report)],
              'textures': None if not table.images else export.get('textures', 'embed'),
              'texture_files': sorted(set(i['file'] for i in table.images)),
              'primitives': sum(len(m['primitives']) for m in report)}
    if nodes is not None:
        holder = joints[scene['mesh_parent']]['name'] if wrappers else None
        result['hierarchy'] = {'nodes': assembly_hierarchy.check(nodes, read, joints, holder),
                               'convention': assembly_hierarchy.CONVENTION}
    if axes_report:
        result['joint_axes_detail'] = axes_report
    if export.get('morph_normals'):
        result['morph_normals'] = {'enabled': True, 'meshes': normal_settings}
    if accessories:
        from assembly_accessory import check_body
        result['body_skeleton'] = check_body(read['document'], read['joints'], original, axes == 'skeleton' or isinstance(axes, dict))
        result['accessories'] = [_export_accessory(hou, a, whole_plan, all_bones, regions, cook, folder, export, frames, full_pose, chains)
                                 for a in accessories]
    if wrappers:
        result['parent_nodes'] = [n for n, _ in wrappers]
    if bones:
        result['rest_deltas'] = write_rest_deltas(folder, bones, joints, read)
        result['skeleton'] = skeleton_match(read['document'], bones)
    if shapes is not None:
        from assembly_colliders import check_readback
        result['collider_max_error'] = check_readback(export['colliders'], read['document'], read['joints'])
        result['collider_shapes'] = shapes
    if pose and bones:
        result['test_pose'] = _pose_check(hou, plan, bones, joints, read, meshes, infos, pose)
    return result
