"""glTF 2.0 binary (GLB) writer and checking reader for assembly_job, plain Python 2.7 and 3 (struct, array, json).

Scene in (write_glb):
  joints: [{'name', 'parent': index or None, 'world': 16 floats}]   parents before children
  meshes: [{'name', 'world': 16 floats or None, 'skinned': bool, 'positions', 'normals' or None, 'uvs' or None,
            'joints' and 'weights' (4 per vertex) when skinned, 'indices', 'targets': [(name, offsets)]}]
Matrices are column-major (the glTF layout), which is what hou.Matrix4.asTuple() gives for Houdini's row-vector
transforms. Units and axes are left as given (Houdini: metres, Y up, like glTF).
"""
import array
import json
import math
import struct
import sys

FLOAT, UBYTE, USHORT, UINT = 5126, 5121, 5123, 5125
SIZE = {5121: 1, 5123: 2, 5125: 4, 5126: 4}
CODE = {5121: 'B', 5123: 'H', 5125: 'I', 5126: 'f'}
WIDTH = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}
ARRAY_BUFFER, ELEMENT_ARRAY_BUFFER = 34962, 34963
MAGIC, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942
MAX_INFLUENCES = 4
GENERATOR = 'houdini175-core-mcp-server assembly_job'
WEIGHT_SUM_TOLERANCE = 1e-6
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def _pack(component, values):
    data = array.array(CODE[component], values)
    if data.itemsize != SIZE[component]:
        return struct.pack('<%d%s' % (len(values), CODE[component]), *values)
    if sys.byteorder != 'little':
        data.byteswap()
    return data.tobytes() if hasattr(data, 'tobytes') else data.tostring()


def _unpack(component, raw):
    data = array.array(CODE[component])
    if data.itemsize != SIZE[component]:
        return list(struct.unpack('<%d%s' % (len(raw) // SIZE[component], CODE[component]), raw))
    if hasattr(data, 'frombytes'):
        data.frombytes(raw)
    else:
        data.fromstring(raw)
    if sys.byteorder != 'little':
        data.byteswap()
    return data.tolist()


def multiply(a, b):
    """Column-major 4x4 product a*b (column vectors: b applies first)."""
    return tuple(sum(a[k * 4 + i] * b[c * 4 + k] for k in range(4)) for c in range(4) for i in range(4))


def inverse(m):
    """Column-major 4x4 inverse (Gauss-Jordan); ValueError when singular."""
    rows = [[m[c * 4 + r] for c in range(4)] + [1. if r == k else 0. for k in range(4)] for r in range(4)]
    for col in range(4):
        pivot = max(range(col, 4), key=lambda r: abs(rows[r][col]))
        if abs(rows[pivot][col]) < 1e-12:
            raise ValueError('a transform cannot be inverted')
        rows[col], rows[pivot] = rows[pivot], rows[col]
        lead = rows[col][col]
        rows[col] = [v / lead for v in rows[col]]
        for r in range(4):
            if r != col and rows[r][col]:
                factor = rows[r][col]
                rows[r] = [v - factor * p for v, p in zip(rows[r], rows[col])]
    return tuple(rows[r][4 + c] for c in range(4) for r in range(4))


def decompose(m, tolerance=1e-5):
    """{'translation','rotation','scale'} of a column-major matrix with uniform positive scale and no shear, else None."""
    cols = [m[0:3], m[4:7], m[8:11]]
    lengths = [math.sqrt(sum(v * v for v in c)) for c in cols]
    scale = lengths[0]
    if scale < 1e-9 or any(abs(l - scale) > tolerance * scale for l in lengths) or abs(m[3]) + abs(m[7]) + abs(m[11]) > tolerance \
            or abs(m[15] - 1.) > tolerance:
        return None
    r = [[cols[c][i] / scale for c in range(3)] for i in range(3)]
    for a in range(3):
        for b in range(a + 1, 3):
            if abs(sum(r[i][a] * r[i][b] for i in range(3))) > tolerance:
                return None
    det = r[0][0] * (r[1][1] * r[2][2] - r[1][2] * r[2][1]) - r[0][1] * (r[1][0] * r[2][2] - r[1][2] * r[2][0]) \
        + r[0][2] * (r[1][0] * r[2][1] - r[1][1] * r[2][0])
    if det < 0:
        return None
    trace = r[0][0] + r[1][1] + r[2][2]
    if trace > 0:
        s = math.sqrt(trace + 1.) * 2
        q = ((r[2][1] - r[1][2]) / s, (r[0][2] - r[2][0]) / s, (r[1][0] - r[0][1]) / s, s / 4)
    elif r[0][0] > r[1][1] and r[0][0] > r[2][2]:
        s = math.sqrt(1. + r[0][0] - r[1][1] - r[2][2]) * 2
        q = (s / 4, (r[0][1] + r[1][0]) / s, (r[0][2] + r[2][0]) / s, (r[2][1] - r[1][2]) / s)
    elif r[1][1] > r[2][2]:
        s = math.sqrt(1. + r[1][1] - r[0][0] - r[2][2]) * 2
        q = ((r[0][1] + r[1][0]) / s, s / 4, (r[1][2] + r[2][1]) / s, (r[0][2] - r[2][0]) / s)
    else:
        s = math.sqrt(1. + r[2][2] - r[0][0] - r[1][1]) * 2
        q = ((r[0][2] + r[2][0]) / s, (r[1][2] + r[2][1]) / s, s / 4, (r[1][0] - r[0][1]) / s)
    norm = math.sqrt(sum(v * v for v in q))
    return {'translation': list(m[12:15]), 'rotation': [v / norm for v in q], 'scale': [scale] * 3}


def compose(node):
    """Column-major matrix of a glTF node (matrix, or translation/rotation/scale)."""
    if 'matrix' in node:
        return tuple(node['matrix'])
    x, y, z, w = node.get('rotation', (0., 0., 0., 1.))
    sx, sy, sz = node.get('scale', (1., 1., 1.))
    t = node.get('translation', (0., 0., 0.))
    return (sx * (1 - 2 * (y * y + z * z)), sx * 2 * (x * y + z * w), sx * 2 * (x * z - y * w), 0.,
            sy * 2 * (x * y - z * w), sy * (1 - 2 * (x * x + z * z)), sy * 2 * (y * z + x * w), 0.,
            sz * 2 * (x * z + y * w), sz * 2 * (y * z - x * w), sz * (1 - 2 * (x * x + y * y)), 0.,
            t[0], t[1], t[2], 1.)


def _transform(m):
    parts = decompose(m)
    if parts is None:
        return {'matrix': [float(v) for v in m]}
    if abs(parts['scale'][0] - 1.) < 1e-9:
        del parts['scale']
    return parts


def triangulate(polygons, keys=None):
    """(vertex points, vertex keys, indices) for Houdini polygons given as point-number lists.

    One glTF vertex per distinct (point, key) pair, where keys holds one hashable value per polygon corner in order
    (for example its uv and normal), or None. Each polygon is fanned from its last corner over the reversed order,
    because Houdini winds front faces clockwise and glTF counter-clockwise."""
    seen, points, kept, indices = {}, [], [], []
    corner = 0
    for polygon in polygons:
        if len(polygon) < 3:
            raise ValueError('a polygon has fewer than 3 corners')
        ids = []
        for point in polygon:
            key = (point, None if keys is None else keys[corner])
            corner += 1
            if key not in seen:
                seen[key] = len(points)
                points.append(point)
                kept.append(key[1])
            ids.append(seen[key])
        ids.reverse()
        for i in range(1, len(ids) - 1):
            indices.extend((ids[0], ids[i], ids[i + 1]))
    if keys is not None and corner != len(keys):
        raise ValueError('corner values do not match the polygons')
    return points, kept, indices


def four_influences(entry, joint_index):
    """(joints, weights, trimmed) of one point: the 4 largest weights renormalised; trimmed = weight share dropped."""
    pairs = sorted(((w, joint_index[b]) for b, w in entry.items() if w > 0), key=lambda p: (-p[0], p[1]))
    total = sum(w for w, _ in pairs)
    if total <= 0:
        raise ValueError('a skinned point has no weight')
    kept = pairs[:MAX_INFLUENCES]
    share = sum(w for w, _ in kept)
    pad = [(0., 0)] * (MAX_INFLUENCES - len(kept))
    return [j for _, j in kept + pad], [w / share for w, _ in kept] + [0.] * len(pad), 1. - share / total


class _Builder(object):
    def __init__(self):
        self.blob, self.views, self.accessors = bytearray(), [], []

    def add(self, component, kind, values, target=None, bounds=False, normalized=False):
        if len(self.blob) % 4:
            self.blob.extend(b'\0' * (4 - len(self.blob) % 4))
        raw = _pack(component, values)
        view = {'buffer': 0, 'byteOffset': len(self.blob), 'byteLength': len(raw)}
        if target:
            view['target'] = target
        self.blob.extend(raw)
        self.views.append(view)
        accessor = {'bufferView': len(self.views) - 1, 'componentType': component, 'count': len(values) // WIDTH[kind], 'type': kind}
        if normalized:
            accessor['normalized'] = True
        if bounds:
            width = WIDTH[kind]
            stored = _unpack(component, raw)
            accessor['min'] = [min(stored[i::width]) for i in range(width)]
            accessor['max'] = [max(stored[i::width]) for i in range(width)]
        self.accessors.append(accessor)
        return len(self.accessors) - 1


def write_glb(scene):
    """GLB bytes of the scene (see the module notes)."""
    b = _Builder()
    joints, nodes, meshes = scene['joints'], [], []
    for joint in joints:
        parent = IDENTITY if joint['parent'] is None else joints[joint['parent']]['world']
        node = _transform(multiply(inverse(parent), joint['world']))
        node['name'] = joint['name']
        nodes.append(node)
    for index, joint in enumerate(joints):
        if joint['parent'] is not None:
            nodes[joint['parent']].setdefault('children', []).append(index)
    roots = [i for i, j in enumerate(joints) if j['parent'] is None]
    skinned = any(m['skinned'] for m in scene['meshes'])
    if skinned and not joints:
        raise ValueError('a skinned mesh needs joints')
    for mesh in scene['meshes']:
        count = len(mesh['positions']) // 3
        attributes = {'POSITION': b.add(FLOAT, 'VEC3', mesh['positions'], ARRAY_BUFFER, bounds=True)}
        if mesh.get('normals'):
            attributes['NORMAL'] = b.add(FLOAT, 'VEC3', mesh['normals'], ARRAY_BUFFER)
        if mesh.get('uvs'):
            attributes['TEXCOORD_0'] = b.add(FLOAT, 'VEC2', mesh['uvs'], ARRAY_BUFFER)
        if mesh['skinned']:
            attributes['JOINTS_0'] = b.add(UBYTE if len(joints) < 256 else USHORT, 'VEC4', mesh['joints'], ARRAY_BUFFER)
            attributes['WEIGHTS_0'] = b.add(FLOAT, 'VEC4', mesh['weights'], ARRAY_BUFFER)
        primitive = {'attributes': attributes, 'mode': 4,
                     'indices': b.add(USHORT if count <= 65535 else UINT, 'SCALAR', mesh['indices'], ELEMENT_ARRAY_BUFFER)}
        item = {'name': mesh['name'], 'primitives': [primitive]}
        if mesh['targets']:
            primitive['targets'] = [{'POSITION': b.add(FLOAT, 'VEC3', offsets, ARRAY_BUFFER, bounds=True)} for _, offsets in mesh['targets']]
            item['weights'] = [0.] * len(mesh['targets'])
            item['extras'] = {'targetNames': [name for name, _ in mesh['targets']]}
        meshes.append(item)
        node = {'name': mesh['name'], 'mesh': len(meshes) - 1}
        if mesh['skinned']:
            node['skin'] = 0
        elif mesh.get('world') is not None:
            node.update(_transform(mesh['world']))
        roots.append(len(nodes))
        nodes.append(node)
    document = {'asset': {'version': '2.0', 'generator': GENERATOR}, 'scene': 0, 'scenes': [{'nodes': roots}], 'nodes': nodes}
    if meshes:
        document['meshes'] = meshes
    if skinned:
        bind = []
        for joint in joints:
            bind.extend(inverse(joint['world']))
        document['skins'] = [{'joints': list(range(len(joints))), 'inverseBindMatrices': b.add(FLOAT, 'MAT4', bind)}]
        tops = [i for i, j in enumerate(joints) if j['parent'] is None]
        if len(tops) == 1:
            document['skins'][0]['skeleton'] = tops[0]
    if len(b.blob) % 4:
        b.blob.extend(b'\0' * (4 - len(b.blob) % 4))
    document.update(accessors=b.accessors, bufferViews=b.views, buffers=[{'byteLength': len(b.blob)}])
    text = json.dumps(document, separators=(',', ':'), sort_keys=True).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    total = 12 + 8 + len(text) + 8 + len(b.blob)
    return struct.pack('<III', MAGIC, 2, total) + struct.pack('<II', len(text), JSON_CHUNK) + text \
        + struct.pack('<II', len(b.blob), BIN_CHUNK) + bytes(b.blob)


def _accessor(document, blob, index, cache):
    if index in cache:
        return cache[index]
    accessors, views = document.get('accessors', []), document.get('bufferViews', [])
    if not isinstance(index, int) or not 0 <= index < len(accessors):
        raise ValueError('accessor %r does not exist' % (index,))
    acc = accessors[index]
    component, kind = acc.get('componentType'), acc.get('type')
    if component not in SIZE or kind not in WIDTH:
        raise ValueError('accessor %d has an unknown type' % index)
    view = views[acc['bufferView']]
    width, size = WIDTH[kind], SIZE[component]
    start = view.get('byteOffset', 0) + acc.get('byteOffset', 0)
    length = acc['count'] * width * size
    if view.get('byteStride') not in (None, width * size):
        raise ValueError('accessor %d uses an interleaved buffer view' % index)
    if start % size or acc.get('byteOffset', 0) + length > view['byteLength'] or view.get('byteOffset', 0) + view['byteLength'] > len(blob):
        raise ValueError('accessor %d lies outside its buffer view or is misaligned' % index)
    values = _unpack(component, bytes(blob[start:start + length]))
    if 'min' in acc or 'max' in acc:
        for i in range(width):
            column = values[i::width]
            if column and (abs(min(column) - acc['min'][i]) > 1e-6 * max(1., abs(min(column)))
                           or abs(max(column) - acc['max'][i]) > 1e-6 * max(1., abs(max(column)))):
                raise ValueError('accessor %d min/max do not match its values' % index)
    if acc.get('normalized'):
        scale = float((1 << (8 * size)) - 1)
        values = [v / scale for v in values]
    cache[index] = (values, acc)
    return cache[index]


def read_glb(data, weight_tolerance=WEIGHT_SUM_TOLERANCE):
    """Parse and check a GLB: header, chunks and 4-byte alignment, buffer views and accessors in range, POSITION
    min/max, indices and joints in range, weight sums of 1, morph target names. Returns {'document', 'joints':
    {name: world matrix}, 'inverse_bind': {name: matrix}, 'meshes': {name: {'POSITION', ..., 'indices', 'targets',
    'world'}}}; ValueError with the reason."""
    if len(data) < 28 or struct.unpack_from('<III', data, 0)[:2] != (MAGIC, 2) or struct.unpack_from('<I', data, 8)[0] != len(data):
        raise ValueError('not a glTF 2.0 binary of this length')
    json_length, kind = struct.unpack_from('<II', data, 12)
    if kind != JSON_CHUNK or json_length % 4 or 20 + json_length > len(data):
        raise ValueError('the JSON chunk is missing or not 4-byte aligned')
    document = json.loads(bytes(data[20:20 + json_length]).decode('utf-8'))
    blob = b''
    rest = 20 + json_length
    if rest < len(data):
        bin_length, kind = struct.unpack_from('<II', data, rest)
        if kind != BIN_CHUNK or bin_length % 4 or rest + 8 + bin_length != len(data):
            raise ValueError('the binary chunk is missing or not 4-byte aligned')
        blob = data[rest + 8:]
    if document.get('asset', {}).get('version') != '2.0':
        raise ValueError('asset.version is not 2.0')
    buffers = document.get('buffers', [])
    if buffers and (len(buffers) != 1 or 'uri' in buffers[0] or buffers[0]['byteLength'] > len(blob)):
        raise ValueError('the buffer must be the binary chunk')
    for index, view in enumerate(document.get('bufferViews', [])):
        if view.get('byteOffset', 0) % 4 or view.get('byteOffset', 0) + view['byteLength'] > len(blob):
            raise ValueError('buffer view %d lies outside the buffer or is misaligned' % index)
    nodes, cache = document.get('nodes', []), {}
    parent = {}
    for index, node in enumerate(nodes):
        for child in node.get('children', []):
            if child in parent or not 0 <= child < len(nodes):
                raise ValueError('node %d is not a tree' % child)
            parent[child] = index
    world = {}

    def world_of(i, depth=0):
        if depth > len(nodes):
            raise ValueError('the node hierarchy has a loop')
        if i not in world:
            local = compose(nodes[i])
            world[i] = local if i not in parent else multiply(world_of(parent[i], depth + 1), local)
        return world[i]
    skins = document.get('skins', [])
    joints, bind = {}, {}
    if skins:
        skin = skins[0]
        matrices, _ = _accessor(document, blob, skin['inverseBindMatrices'], cache)
        if len(matrices) != 16 * len(skin['joints']):
            raise ValueError('inverseBindMatrices do not match the joints')
        for k, j in enumerate(skin['joints']):
            joints[nodes[j]['name']] = world_of(j)
            bind[nodes[j]['name']] = tuple(matrices[16 * k:16 * k + 16])
    meshes = {}
    for index, node in enumerate(nodes):
        if 'mesh' not in node:
            continue
        mesh = document['meshes'][node['mesh']]
        if mesh['name'] in meshes or len(mesh['primitives']) != 1:
            raise ValueError('mesh %s is listed twice or has more than one primitive' % mesh['name'])
        primitive = mesh['primitives'][0]
        if primitive.get('mode', 4) != 4:
            raise ValueError('mesh %s is not triangles' % mesh['name'])
        out = {'world': world_of(index), 'skinned': 'skin' in node}
        for name, acc in primitive['attributes'].items():
            out[name] = _accessor(document, blob, acc, cache)[0]
        count = len(out['POSITION']) // 3
        if _accessor(document, blob, primitive['attributes']['POSITION'], cache)[1].get('min') is None:
            raise ValueError('mesh %s POSITION has no min/max' % mesh['name'])
        for name in out:
            if name in ('NORMAL', 'TEXCOORD_0', 'JOINTS_0', 'WEIGHTS_0') and len(out[name]) != count * {'NORMAL': 3, 'TEXCOORD_0': 2}.get(name, 4):
                raise ValueError('mesh %s %s does not match its vertex count' % (mesh['name'], name))
        out['indices'] = _accessor(document, blob, primitive['indices'], cache)[0]
        if len(out['indices']) % 3 or (out['indices'] and max(out['indices']) >= count):
            raise ValueError('mesh %s indices are not whole triangles inside its vertices' % mesh['name'])
        if out['skinned']:
            if 'JOINTS_0' not in out or 'WEIGHTS_0' not in out or not skins:
                raise ValueError('skinned mesh %s lacks JOINTS_0/WEIGHTS_0 or a skin' % mesh['name'])
            if out['JOINTS_0'] and max(out['JOINTS_0']) >= len(skins[0]['joints']):
                raise ValueError('mesh %s points to a joint outside the skin' % mesh['name'])
            w = out['WEIGHTS_0']
            worst = max([abs(sum(w[i:i + 4]) - 1.) for i in range(0, len(w), 4)] or [0.])
            if worst > weight_tolerance:
                raise ValueError('mesh %s weights add up to 1 only within %.3g' % (mesh['name'], worst))
        targets = primitive.get('targets', [])
        names = mesh.get('extras', {}).get('targetNames', [])
        if len(names) != len(targets) or len(mesh.get('weights', [])) != len(targets):
            raise ValueError('mesh %s morph targets, targetNames and weights differ in number' % mesh['name'])
        out['targets'] = []
        for name, target in zip(names, targets):
            offsets, acc = _accessor(document, blob, target['POSITION'], cache)
            if len(offsets) != 3 * count or 'min' not in acc:
                raise ValueError('mesh %s morph %s does not match its vertices or has no min/max' % (mesh['name'], name))
            out['targets'].append((name, offsets))
        meshes[mesh['name']] = out
    return {'document': document, 'joints': joints, 'inverse_bind': bind, 'meshes': meshes}
