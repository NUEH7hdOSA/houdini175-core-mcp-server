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


def mesh_data(geo, label, skin, offsets, world):
    """(writer mesh, check info) for one mesh. skin: (per-point {bone: weight}, joint index) or None;
    offsets: [(morph name, flat per-point offsets)]; world: object matrix (static meshes) or None."""
    polygons, corners = _polygons(geo, label)
    uv = _attribute(geo, 'uv', 2)
    normal = _attribute(geo, 'N', 3)
    keyed = [a for a in (uv, normal) if a[0] == 'vertex']
    keys = None
    if keyed:
        keys = [(_value(uv[0], uv[1], uv[2], 2, None, c) if uv[0] == 'vertex' else None,
                 _value(normal[0], normal[1], normal[2], 3, None, c) if normal[0] == 'vertex' else None)
                for polygon in corners for c in polygon]
    points, kept, indices = triangulate(polygons, keys)
    P = geo.pointFloatAttribValues('P')
    positions, normals, uvs = [], [] if normal[0] else None, [] if uv[0] else None
    for point, key in zip(points, kept if keys is not None else [None] * len(points)):
        positions.extend(P[3 * point:3 * point + 3])
        if uvs is not None:
            u, v = key[0] if uv[0] == 'vertex' else _value(uv[0], uv[1], uv[2], 2, point, None)
            uvs.extend((u, 1. - v))
        if normals is not None:
            n = key[1] if normal[0] == 'vertex' else _value(normal[0], normal[1], normal[2], 3, point, None)
            length = math.sqrt(sum(x * x for x in n))
            if length < 1e-12:
                normals = None
            else:
                normals.extend(x / length for x in n)
    mesh = {'name': label, 'world': world, 'skinned': skin is not None, 'positions': positions, 'normals': normals,
            'uvs': uvs, 'indices': indices, 'targets': [(name, [o for p in points for o in values[3 * p:3 * p + 3]])
                                                         for name, values in offsets]}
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
            'trimmed_points': sum(1 for t in trimmed if t > 0), 'largest_trimmed_share': max(trimmed or [0.]),
            'most_influences': most, 'normals': normals is not None, 'uvs': uvs is not None}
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
              'normals': 'NORMAL' in read, 'uvs': 'TEXCOORD_0' in read}
    for name, key in (('NORMAL', 'normals'), ('TEXCOORD_0', 'uvs')):
        if (name in read) != (mesh[key] is not None):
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
    if info['world'] is not None:
        error = max(abs(a - b) for a, b in zip(read['world'], info['world']))
        if error > MATRIX_TOLERANCE:
            raise ValueError('object transform differs by %.6g' % error)
    return result


def _joints(bones, axes):
    """Joints with parents before children, otherwise in the rig's node order; bones: {name: Houdini bone object}.
    axes 'bone': each joint keeps its bone's frame (Houdini bones point along -Z); 'world': joints only move to the bone
    heads and keep the world axes (no rest rotation), the layout many game skeletons use."""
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
    index = dict((n, i) for i, n in enumerate(order))
    def world(node):
        matrix = tuple(node.worldTransform().asTuple())
        return matrix if axes == 'bone' else (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.) + matrix[12:16]
    return [{'name': n, 'parent': None if parent[n] is None else index[parent[n]], 'world': world(bones[n])} for n in order], index


def export_glb(hou, plan, bones, regions, cook, folder, axes='bone'):
    """Write and check artifacts/export/assembly.glb. plan: [(mesh name, part, source node, object, morph pairs, kind)]."""
    from assembly_fbx import _offsets
    from assembly_rig import weights
    joints, joint_index = _joints(bones, axes) if bones else ([], {})
    meshes, infos = [], []
    for name, part, source, obj, pairs, kind in plan:
        geo = cook(source, 'mesh ' + name)
        skin = None
        if part['skin']:
            points, _ = weights(geo, len(regions))
            skin = ([dict((regions[r][0], w) for r, w in entry) for entry in points], joint_index)
        offsets = [(morph, _offsets(geo, attribute, kind)) for morph, attribute in pairs]
        mesh, info = mesh_data(geo, name, skin, offsets, None if part['skin'] else tuple(obj.worldTransform().asTuple()))
        meshes.append(mesh)
        infos.append(info)
    data = write_glb({'joints': joints, 'meshes': meshes})
    path = os.path.join(folder, FILE)
    with open(path, 'wb') as handle:
        handle.write(data)
    with open(path, 'rb') as handle:
        read = read_glb(handle.read())
    if sorted(read['meshes']) != sorted(m['name'] for m in meshes):
        raise ValueError('GLB meshes differ from the parts')
    report = []
    for mesh, info in zip(meshes, infos):
        try:
            item = compare(read['meshes'][mesh['name']], mesh, info)
        except ValueError as error:
            raise ValueError('GLB mesh %s %s' % (mesh['name'], error))
        report.append(dict(item, name=mesh['name']))
    worst = bind = 0.
    for joint in joints:
        got = read['joints'][joint['name']]
        worst = max(worst, max(abs(a - b) for a, b in zip(got, joint['world'])))
        product = multiply(read['inverse_bind'][joint['name']], got)
        bind = max(bind, max(abs(a - b) for a, b in zip(product, (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.))))
    if worst > MATRIX_TOLERANCE or bind > MATRIX_TOLERANCE:
        raise ValueError('GLB joint transforms differ by %.6g (inverse bind %.6g)' % (worst, bind))
    return {'bones': len(joints), 'joint_axes': axes, 'joint_matrix_max_error': worst, 'inverse_bind_max_error': bind, 'meshes': report}
