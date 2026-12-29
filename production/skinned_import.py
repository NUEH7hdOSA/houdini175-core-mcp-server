"""assembly_job worker (Python 2.7, hython 17.5): a skinned .fbx or .glb of the import folder made into a part
geometry and a skeleton, so the rest of the assembly treats it like a .bgeo part and a skeleton file.

FBX: File > Import > Filmbox FBX (hou.hipFile.importFBX, no animation, cameras, lights or materials; blend shapes as
Blend Shapes SOPs). Each skinned mesh's captured rest geometry (its Capture Override output: boneCapture regions
"<joint>/cregion 0" beside the joints, as Houdini writes them) is kept with its point order, named by its mesh, and
merged; blend shape targets become point attributes morph_<target> holding the offsets from the rest. The joints are
the imported nulls; their world transforms must equal the file's bind matrices (Cluster TransformLink).
GLB: the server's reader; each skinned mesh's vertices become points (positions skinned to the rest pose, normals,
uv, vertex colours as Cd and Alpha), triangles keep the file's order (wound back to Houdini's clockwise), weights go into an unpacked capture that
Capture Attribute Pack packs; morph targets become morph_<name>. Joints come from the skin.
Parts with skin false take every mesh as static geometry (object transform applied, no capture).
The converted geometry's weights are compared with the file's per point and the result is reported.
"""
import math
import os

from assembly_spec import node_name

MORPH_PREFIX = 'morph_'
BIND_TOLERANCE = 1e-3
WEIGHT_TOLERANCE = 1e-5
TAIL = .05


def _rows(m):
    cols = []
    for c in range(3):
        v = [m[c * 4 + r] for r in range(3)]
        n = math.sqrt(sum(x * x for x in v)) or 1.
        cols.append([x / n for x in v])
    return [[cols[c][r] for c in range(3)] for r in range(3)]


def skeleton_list(joints, originals=None):
    """[{id, name, parent, head, tail, basis, rotation, joint_matrix}] in parent-first order from [(name, parent, world
    16)]; joint_matrix: the rotation comes from a joint's matrix, so its layout is known (assembly_joints). A
    leaf's tail continues its parent's direction by TAIL m. originals maps a Houdini node name back to the file's
    joint name (FBX import renames joints whose names are not node names)."""
    by = dict((name, (parent, world)) for name, parent, world in joints)
    order, placed = [], set()
    while len(order) < len(joints):
        before = len(order)
        for name, parent, _ in joints:
            if name not in placed and (parent is None or parent in placed):
                order.append(name)
                placed.add(name)
        if len(order) == before:
            raise ValueError('the joints of the file do not form a tree')
    out = []
    for name in order:
        parent, world = by[name]
        head = list(world[12:15])
        kids = [list(by[n][1][12:15]) for n, p, _ in joints if p == name]
        kids = [k for k in kids if max(abs(a - b) for a, b in zip(k, head)) > 1e-6]
        if kids:
            tail = kids[0]
        else:
            up = [a - b for a, b in zip(head, by[parent][1][12:15])] if parent else None
            length = math.sqrt(sum(x * x for x in up)) if up else 0.
            tail = [h + TAIL * u / length for h, u in zip(head, up)] if length > 1e-6 else [head[0], head[1] + TAIL, head[2]]
        rows = _rows(world)
        out.append({'id': node_name(name), 'name': (originals or {}).get(name, name), 'parent': None if parent is None else node_name(parent),
                    'head': head, 'tail': tail, 'basis': rows, 'rotation': rows,
                    'joint_matrix': True})
    return out


def _weights_of(geo):
    """Per point {joint node name: weight} of a geometry's boneCapture."""
    from assembly_rig import capture_regions, weights
    regions = capture_regions(geo)
    pairs, _ = weights(geo, len(regions))
    return [dict((regions[r][0], w) for r, w in point) for point in pairs]


def _weight_error(got, want):
    worst = 0.
    for a, b in zip(got, want):
        for k in set(a) | set(b):
            worst = max(worst, abs(a.get(k, 0.) - b.get(k, 0.)))
    return worst


def _named(hou, geo, name):
    attrib = geo.findPrimAttrib('name') or geo.addAttrib(hou.attribType.Prim, 'name', '')
    for prim in geo.prims():
        prim.setAttribValue(attrib, name)


def _add_offsets(hou, geo, morphs):
    for target, offsets in morphs:
        attrib = geo.addAttrib(hou.attribType.Point, MORPH_PREFIX + node_name(target), (0., 0., 0.))
        for point in geo.points():
            i = point.number()
            point.setAttribValue(attrib, tuple(offsets[3 * i:3 * i + 3]))


def _merge(hou, pieces, path):
    """Merge saved pieces with a Merge SOP (capture tables are combined by region path) and save to path."""
    obj = hou.node('/obj').createNode('geo', 'skinned_merge', run_init_scripts=False)
    merge = obj.createNode('merge')
    for k, piece in enumerate(pieces):
        load = obj.createNode('file', 'piece%d' % k)
        load.parm('file').set(piece.replace('\\', '/'))
        merge.setInput(k, load)
    merge.cook(force=True)
    if merge.errors():
        raise ValueError('the meshes could not be merged: %s' % ' '.join(merge.errors())[:300])
    merge.geometry().saveToFile(path.replace('\\', '/'))
    obj.destroy()


def convert_fbx(hou, path, target, skin, info):
    import fbx_ascii
    from skinned_files import _fbx_tree
    with open(path, 'rb') as handle:
        data = handle.read()
    tree = _fbx_tree(data)
    clusters = fbx_ascii.meshes(tree)
    bind = {}
    for mesh in clusters.values():
        for cluster in mesh['clusters']:
            bind.setdefault(node_name(cluster['bone']), (cluster['bone'], cluster['link']))
    net, _ = hou.hipFile.importFBX(path.replace('\\', '/'), suppress_save_prompt=True, merge_into_scene=True,
                                   import_cameras=False, import_lights=False, import_animation=False,
                                   import_materials=False, import_blend_deformers_as_blend_sops=True,
                                   import_into_object_subnet=True)
    if net is None:
        raise ValueError('Houdini could not import the FBX')
    try:
        joints = []
        for node in net.children():
            if node.type().name() in ('null', 'bone') and node.node('cregion') is not None and not node.name().endswith('_bone'):
                up = [n for n in node.inputs() if n is not None]
                parent = up[0].name() if up and up[0].node('cregion') is not None and not up[0].name().endswith('_bone') else None
                joints.append((node.name(), parent, tuple(node.worldTransform().asTuple())))
        if skin and not joints:
            raise ValueError('the FBX has no joints with skin')
        gap, worst_joint = 0., None
        for name, _, world in joints:
            if name in bind and len(bind[name][1]) == 16:
                d = max(abs(a - b) for a, b in zip(world, bind[name][1]))
                if d > gap:
                    gap, worst_joint = d, name
        if gap > BIND_TOLERANCE:
            raise ValueError('joint %s is not in its bind pose in the file (%.6g): save the file in its bind pose' % (worst_joint, gap))
        pieces, meshes, folder = [], [], os.path.dirname(target)
        for obj in net.children():
            if obj.type().name() != 'geo':
                continue
            override = [n for n in obj.children() if n.type().name() == 'captureoverride']
            files = [n for n in obj.children() if n.type().name() == 'file']
            if skin and not override:
                info.setdefault('static_meshes_left_out', []).append(obj.name())
                continue
            if not override and not files:
                continue
            source = override[0] if skin else (files[0] if files else override[0])
            source.cook(force=True)
            geo = source.geometry().freeze()
            label = obj.name()
            if skin and obj.worldTransform() != hou.hmath.identityTransform():
                raise ValueError('skinned mesh %s has an object transform: apply it in the file' % label)
            if not skin:
                if geo.findPointAttrib('boneCapture') is not None:
                    geo.findPointAttrib('boneCapture').destroy()
                geo.transform(obj.worldTransform())
            blend = [n for n in obj.children() if n.type().name().startswith('blendshapes')]
            morphs = []
            if blend and skin:
                rest = geo.pointFloatAttribValues('P')
                for shape in blend[0].inputs()[1:]:
                    if shape is None:
                        continue
                    shape.cook(force=True)
                    values = shape.geometry().pointFloatAttribValues('P')
                    if len(values) != len(rest):
                        raise ValueError('blend shape %s of mesh %s has another point count: it cannot be kept' % (shape.name(), label))
                    morphs.append((shape.name(), [a - b for a, b in zip(values, rest)]))
                _add_offsets(hou, geo, morphs)
            _named(hou, geo, label)
            if skin:
                found = _weights_of(geo)
                want = [m for n, m in clusters.items() if node_name(n) == label]
                if len(want) != 1 or len(want[0]['vertices']) // 3 != len(found):
                    raise ValueError('mesh %s could not be matched to one mesh of the file with the same point count, so its '
                                     'weights cannot be compared' % label)
                expected = [dict() for _ in found]
                for cluster in want[0]['clusters']:
                    bone = node_name(cluster['bone'])
                    for i, w in zip(cluster['indexes'], cluster['weights']):
                        if not 0 <= int(i) < len(found):
                            raise ValueError('a cluster of mesh %s names a point outside the mesh' % label)
                        expected[int(i)][bone] = expected[int(i)].get(bone, 0.) + w
                error = _weight_error(found, expected)
                if error > WEIGHT_TOLERANCE:
                    raise ValueError('mesh %s weights differ from the file by %.6g after import' % (label, error))
                meshes.append({'name': label, 'points': len(found), 'morphs': [MORPH_PREFIX + node_name(n) for n, _ in morphs],
                               'weight_max_error': error})
            else:
                meshes.append({'name': label, 'points': len(geo.points())})
            piece = os.path.join(folder, '_piece%d.bgeo.sc' % len(pieces))
            geo.saveToFile(piece.replace('\\', '/'))
            pieces.append(piece)
        if not pieces:
            raise ValueError('the FBX has no %s mesh' % ('skinned' if skin else 'polygon'))
        _merge(hou, pieces, target)
        for piece in pieces:
            os.remove(piece)
        info.update(meshes=meshes, bind_max_difference=gap)
        return skeleton_list(joints, dict((k, v[0]) for k, v in bind.items())) if joints else None
    finally:
        net.destroy()


GLB_ORIGIN = ('glb_mesh', 'glb_primitive', 'glb_vertex')


def _glb_origin(hou, geo, mesh):
    """Point attributes naming the GLB vertex each point came from: mesh index, primitive index (0 when the mesh's
    primitives share one vertex array) and vertex index within that primitive's (or the shared) array."""
    count = len(mesh['POSITION']) // 3
    starts = mesh.get('vertex_starts') or [0]
    ends = starts[1:] + [count]
    primitive, vertex = [], []
    for k, (a, b) in enumerate(zip(starts, ends)):
        primitive.extend([k] * (b - a))
        vertex.extend(range(b - a))
    for name, values in zip(GLB_ORIGIN, ([mesh.get('mesh_index', 0)] * count, primitive, vertex)):
        geo.addAttrib(hou.attribType.Point, name, 0)
        geo.setPointIntAttribValues(name, values)


def convert_glb(hou, path, target, skin, info):
    import glb_io
    from skinned_files import GLB_WEIGHT_TOLERANCE
    with open(path, 'rb') as handle:
        read = glb_io.read_glb(handle.read(), weight_tolerance=GLB_WEIGHT_TOLERANCE)
    document = read['document']
    nodes = document.get('nodes', [])
    skins = document.get('skins', [])
    ids = skins[0]['joints'] if skins else []
    names = [nodes[i].get('name', 'joint_%d' % i) for i in ids]
    parent = {}
    for index, node in enumerate(nodes):
        for kid in node.get('children', []):
            parent[kid] = index
    joints = [(n, nodes[parent[i]].get('name') if parent.get(i) in ids else None, read['joints'][n]) for i, n in zip(ids, names)]
    skinning = [glb_io.multiply(read['joints'][n], read['inverse_bind'][n]) for n in names]
    gap = max([max(abs(a - b) for a, b in zip(m, glb_io.IDENTITY)) for m in skinning] or [0.])
    if gap > BIND_TOLERANCE:
        raise ValueError('joint rest poses differ from their bind poses by %.6g: save the file in its bind pose' % gap)
    skeleton = skeleton_list(joints) if joints else None
    if skeleton and skin:
        order = dict((b['name'], k) for k, b in enumerate(skeleton))
        probed = capture_data(hou, skeleton)
        data = [x for n in names for x in probed[20 * order[n]:20 * order[n] + 20]]
    pieces, meshes, folder = [], [], os.path.dirname(target)
    for name, mesh in sorted(read['meshes'].items()):
        if skin and not mesh['skinned']:
            info.setdefault('static_meshes_left_out', []).append(name)
            continue
        geo = hou.Geometry()
        P = mesh['POSITION']
        count = len(P) // 3
        if not skin:
            m = mesh['world']
            P = [v for i in range(count) for v in _apply(m, P[3 * i:3 * i + 3])]
        geo.createPoints([tuple(P[3 * i:3 * i + 3]) for i in range(count)])
        tri = mesh['indices']
        geo.createPolygons([(tri[k + 2], tri[k + 1], tri[k]) for k in range(0, len(tri), 3)])
        if 'NORMAL' in mesh:
            geo.addAttrib(hou.attribType.Point, 'N', (0., 0., 1.))
            geo.setPointFloatAttribValues('N', mesh['NORMAL'])
        if 'TEXCOORD_0' in mesh:
            uv = mesh['TEXCOORD_0']
            geo.addAttrib(hou.attribType.Point, 'uv', (0., 0., 0.))
            geo.setPointFloatAttribValues('uv', [x for i in range(count) for x in (uv[2 * i], 1. - uv[2 * i + 1], 0.)])
        if 'COLOR_0' in mesh:
            tint = mesh['COLOR_0']
            geo.addAttrib(hou.attribType.Point, 'Cd', (1., 1., 1.))
            geo.setPointFloatAttribValues('Cd', [x for i in range(count) for x in tint[4 * i:4 * i + 3]])
            if min(tint[3::4]) < 1.:
                geo.addAttrib(hou.attribType.Point, 'Alpha', 1.)
                geo.setPointFloatAttribValues('Alpha', tint[3::4])
        _named(hou, geo, name)
        _glb_origin(hou, geo, mesh)
        morphs = [(t, offsets) for t, offsets in mesh['targets']] if skin else []
        _add_offsets(hou, geo, morphs)
        if skin:
            _unpacked_capture(hou, geo, names, mesh, data)
        piece = os.path.join(folder, '_piece%d.bgeo.sc' % len(pieces))
        geo.saveToFile(piece.replace('\\', '/'))
        pieces.append(piece)
        meshes.append({'name': name, 'points': count, 'morphs': [MORPH_PREFIX + node_name(n) for n, _ in morphs]})
    if not pieces:
        raise ValueError('the GLB has no %s mesh' % ('skinned' if skin else 'triangle'))
    if skin:
        packed = []
        for piece in pieces:
            packed.append(_pack(hou, piece))
        pieces = packed
    _merge(hou, pieces, target)
    for piece in pieces:
        os.remove(piece)
    if skin:
        check = hou.Geometry()
        check.loadFromFile(target.replace('\\', '/'))
        found, start = _weights_of(check), 0
        error = 0.
        for item in meshes:
            mesh = read['meshes'][item['name']]
            want = []
            for v in range(item['points']):
                entry = {}
                for j, w in zip(mesh['JOINTS_0'][4 * v:4 * v + 4], mesh['WEIGHTS_0'][4 * v:4 * v + 4]):
                    if w > 0:
                        entry[node_name(names[j])] = entry.get(node_name(names[j]), 0.) + w
                total = sum(entry.values()) or 1.
                want.append(dict((k, w / total) for k, w in entry.items()))
            item['weight_max_error'] = _weight_error(found[start:start + item['points']], want)
            error = max(error, item['weight_max_error'])
            start += item['points']
        if error > WEIGHT_TOLERANCE:
            raise ValueError('the converted weights differ from the GLB by %.6g' % error)
    info.update(meshes=meshes, bind_max_difference=gap)
    return skeleton


def _apply(m, p):
    return [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
            m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14]]


def capture_data(hou, skeleton):
    """20 floats per bone (skeleton order): the capture data Houdini's capture tools write for a default region of
    that bone (probed once per length with Capture Proximity on a bone at the origin, then moved to the bone)."""
    from assembly_rig import _bone_world, skeleton_rolls
    rolls, _ = skeleton_rolls(skeleton)
    net = hou.node('/obj').createNode('subnet', 'skinned_probe', run_init_scripts=False)
    try:
        out = []
        for bone in skeleton:
            if bone['id'] in rolls:
                bone = dict(bone, axes=rolls[bone['id']])
            length = max(sum((t - h) ** 2 for t, h in zip(bone['tail'], bone['head'])) ** .5, 1e-4)
            probe = net.createNode('bone')
            probe.parm('length').set(length)
            geo = net.createNode('geo', run_init_scripts=False)
            capture = geo.createNode('captureproximity')
            capture.setFirstInput(geo.createNode('sphere'))
            capture.parm('rootpath').set('')
            capture.parm('extraregions').set(probe.path() + '/cregion')
            capture.cook(force=True)
            table = capture.geometry().findPointAttrib('boneCapture').indexPairPropertyTables()[0]
            data = table.floatListPropertyValueAtIndex('pCaptData', 0)
            moved = _bone_world(hou, bone).inverted() * hou.Matrix4(tuple(data[:16]))
            out.extend(list(moved.asTuple()) + list(data[16:20]))
            geo.destroy()
            probe.destroy()
        return out
    finally:
        net.destroy()


def _unpacked_capture(hou, geo, names, mesh, data):
    """The layout Capture Attribute Unpack gives: per point region indices and weights, per detail region paths
    "<joint>/cregion 0" and 20 floats of capture data each."""
    index = geo.addArrayAttrib(hou.attribType.Point, 'boneCapture_index', hou.attribData.Int)
    weight = geo.addArrayAttrib(hou.attribType.Point, 'boneCapture_data', hou.attribData.Float)
    J, W = mesh['JOINTS_0'], mesh['WEIGHTS_0']
    for point in geo.points():
        v = point.number()
        pairs = {}
        for j, w in zip(J[4 * v:4 * v + 4], W[4 * v:4 * v + 4]):
            if w > 0:
                pairs[int(j)] = pairs.get(int(j), 0.) + w
        total = sum(pairs.values()) or 1.
        point.setAttribValue(index, [j for j in sorted(pairs)])
        point.setAttribValue(weight, [pairs[j] / total for j in sorted(pairs)])
    paths = geo.addArrayAttrib(hou.attribType.Global, 'boneCapture_pCaptPath', hou.attribData.String)
    values = geo.addArrayAttrib(hou.attribType.Global, 'boneCapture_pCaptData', hou.attribData.Float, 20)
    geo.setGlobalAttribValue(paths, ['%s/cregion 0' % node_name(n) for n in names])
    geo.setGlobalAttribValue(values, data)
    geo.addAttrib(hou.attribType.Global, 'pCaptSkelRoot', '../..')
    geo.addAttrib(hou.attribType.Global, 'pCaptFrame', 0.)


def _pack(hou, piece):
    obj = hou.node('/obj').createNode('geo', 'skinned_pack', run_init_scripts=False)
    load = obj.createNode('file')
    load.parm('file').set(piece.replace('\\', '/'))
    pack = obj.createNode('captureattribpack')
    pack.setFirstInput(load)
    pack.cook(force=True)
    if pack.errors():
        raise ValueError('the capture could not be packed: %s' % ' '.join(pack.errors())[:300])
    out = piece.replace('.bgeo.sc', '_packed.bgeo.sc')
    pack.geometry().saveToFile(out.replace('\\', '/'))
    obj.destroy()
    os.remove(piece)
    return out


def convert(hou, path, target, skin):
    """(skeleton list or None, report) for a .fbx or .glb, its part geometry written to target."""
    info = {}
    lower = path.lower()
    skeleton = (convert_fbx if lower.endswith('.fbx') else convert_glb)(hou, path, target, skin, info)
    return skeleton, info
