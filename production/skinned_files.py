"""Skinned FBX and GLB files of the import folder, read without Houdini (Python 2.7 and 3).

summary(name, data) gives what a skinned file holds before any worker starts: meshes with their point and polygon
counts, whether each is skinned, its morph (blend shape) names, the joints as a tree (name, parent), the joints that
carry weight, the most influences on one point, and each joint's bind matrix (FBX Cluster TransformLink; GLB the
inverse of the inverse bind matrix) next to its rest matrix where the file gives one (GLB nodes). FBX files may be
binary (fbx_binary) or ASCII (fbx_ascii).
"""
FORMATS = ('.fbx', '.glb')
JOINT_TYPES = ('LimbNode', 'Root', 'Null')
GLB_WEIGHT_TOLERANCE = 2e-3


def kind(name):
    lower = name.lower()
    return next((f for f in FORMATS if lower.endswith(f)), None)


def _fbx_tree(data):
    import fbx_ascii
    import fbx_binary
    if fbx_binary.is_binary(data):
        return fbx_binary.parse(data)
    return fbx_ascii.parse(bytes(data).decode('utf-8', 'replace'))


def fbx_summary(data):
    import fbx_ascii
    tree = _fbx_tree(data)
    objects, children = tree['objects'], tree['children']
    parent = {}
    for up, kids in children.items():
        for kid in kids:
            if kid in objects and objects[kid][0] == 'Model' and up in objects and objects[up][0] == 'Model':
                parent[kid] = up
    meshes, bind, weighted, most = [], {}, set(), 0
    read = fbx_ascii.meshes(tree)
    for model, (k, name, kind_type, _) in sorted(objects.items(), key=lambda kv: kv[1][1]):
        if k != 'Model' or kind_type != 'Mesh':
            continue
        mesh = read[name]
        geometry = fbx_ascii._kids(tree, model, 'Geometry', 'Mesh')[0]
        index = fbx_ascii.array(objects[geometry][3], 'PolygonVertexIndex')
        count = len(mesh['vertices']) // 3
        influences = [0] * count
        for cluster in mesh['clusters']:
            if any(w > 0 for w in cluster['weights']):
                weighted.add(cluster['bone'])
            for i, w in zip(cluster['indexes'], cluster['weights']):
                if w > 0 and 0 <= i < count:
                    influences[i] += 1
            if len(cluster['link']) == 16:
                bind.setdefault(cluster['bone'], tuple(cluster['link']))
        most = max([most] + influences)
        meshes.append({'name': name, 'points': count, 'polygons': sum(1 for v in index if v < 0),
                       'skinned': bool(mesh['clusters']), 'morphs': [c['name'] for c in mesh['channels']],
                       'unweighted_points': sum(1 for n in influences if n == 0) if mesh['clusters'] else None})
    joints = []
    for model, (k, name, kind_type, _) in objects.items():
        if k == 'Model' and (kind_type in ('LimbNode', 'Root') or (kind_type == 'Null' and name in bind)):
            up = parent.get(model)
            joints.append({'name': name, 'parent': objects[up][1] if up in objects and objects[up][2] in JOINT_TYPES
                           and (objects[up][2] != 'Null' or objects[up][1] in bind) else None})
    return _finish('fbx', meshes, joints, weighted, most, bind, {})


def glb_summary(data):
    import glb_io
    read = glb_io.read_glb(data, weight_tolerance=GLB_WEIGHT_TOLERANCE)
    document = read['document']
    nodes = document.get('nodes', [])
    parent = {}
    for index, node in enumerate(nodes):
        for kid in node.get('children', []):
            parent[kid] = index
    skins = document.get('skins', [])
    skin_ids = skins[0]['joints'] if skins else []
    names = [nodes[i].get('name', 'joint_%d' % i) for i in skin_ids]
    joints = []
    for i, name in zip(skin_ids, names):
        up = parent.get(i)
        joints.append({'name': name, 'parent': nodes[up].get('name') if up in skin_ids else None})
    meshes, weighted, most = [], set(), 0
    for name, mesh in sorted(read['meshes'].items()):
        count = len(mesh['POSITION']) // 3
        if mesh['skinned']:
            for v in range(count):
                pairs = [(j, w) for j, w in zip(mesh['JOINTS_0'][4 * v:4 * v + 4], mesh['WEIGHTS_0'][4 * v:4 * v + 4]) if w > 0]
                most = max(most, len(pairs))
                weighted.update(names[j] for j, _ in pairs)
        P = mesh['POSITION']
        bounds = [[round(min(P[a::3]), 6) for a in range(3)], [round(max(P[a::3]), 6) for a in range(3)]] if P else None
        meshes.append({'name': name, 'points': count, 'polygons': len(mesh['indices']) // 3, 'skinned': mesh['skinned'],
                       'morphs': [n for n, _ in mesh['targets']], 'unweighted_points': 0 if mesh['skinned'] else None,
                       'bounds': bounds if mesh['skinned'] else None})
    bind = dict((n, glb_io.inverse(read['inverse_bind'][n])) for n in names)
    rest = dict((n, read['joints'][n]) for n in names)
    value = _finish('glb', meshes, joints, weighted, most, bind, rest)
    for joint in value['joints']:  # glTF is in metres; a skinned mesh lies in the bind (world) space of its joints
        joint['head'] = [round(v, 6) for v in rest[joint['name']][12:15]] if joint['name'] in rest else None
    value['positions_note'] = 'joint heads and skinned mesh bounds in metres, rest pose, world space'
    return value


def _finish(fmt, meshes, joints, weighted, most, bind, rest):
    names = [j['name'] for j in joints]
    if len(set(names)) != len(names):
        raise ValueError('two joints share a name')
    known = set(names)
    for j in joints:
        if j['parent'] is not None and j['parent'] not in known:
            j['parent'] = None
    gap = None
    if rest:
        gap = max([max(abs(a - b) for a, b in zip(rest[n], bind[n])) for n in names] or [0.])
    return {'format': fmt, 'points': sum(m['points'] for m in meshes),
            'skinned_points': sum(m['points'] for m in meshes if m['skinned']),
            'polygons': sum(m['polygons'] for m in meshes), 'meshes': meshes, 'joints': joints,
            'roots': [j['name'] for j in joints if j['parent'] is None],
            'weighted_joints': sorted(weighted), 'max_influences': most,
            'morphs': dict((m['name'], m['morphs']) for m in meshes if m['morphs']),
            'bind': bind, 'rest_bind_max_difference': gap}


def summary(name, data):
    """The summary of a .fbx or .glb (ValueError with the reason when it cannot be read)."""
    fmt = kind(name)
    if fmt == '.fbx':
        return fbx_summary(data)
    if fmt == '.glb':
        return glb_summary(data)
    raise ValueError('%s is not a .fbx or .glb file' % name)


def public(summary_value, skin=True):
    """The summary as a reply shows it (no matrices); points counts only what the part loads."""
    out = dict((k, v) for k, v in summary_value.items() if k != 'bind')
    out['loaded_points'] = summary_value['skinned_points'] if skin else summary_value['points']
    out['joint_count'] = len(summary_value['joints'])
    return out
