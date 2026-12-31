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
import re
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


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
JPEG_SIGNATURE = b'\xff\xd8\xff'
URI = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.png\Z')


def _material(material, textures):
    pbr = {'baseColorFactor': [float(v) for v in material.get('base_color', (1., 1., 1., 1.))],
           'metallicFactor': float(material.get('metallic', 1.)), 'roughnessFactor': float(material.get('roughness', 1.))}
    item = {'name': material['name'], 'pbrMetallicRoughness': pbr}
    if material.get('base_color_image') is not None:
        pbr['baseColorTexture'] = {'index': textures[material['base_color_image']]}
    if any(material.get('emissive', (0., 0., 0.))):
        item['emissiveFactor'] = [float(v) for v in material['emissive']]
    if material.get('normal_image') is not None:
        item['normalTexture'] = {'index': textures[material['normal_image']]}
    if material.get('orm_image') is not None:
        pbr['metallicRoughnessTexture'] = {'index': textures[material['orm_image']]}
        if material.get('occlusion', True):
            item['occlusionTexture'] = {'index': textures[material['orm_image']]}
    if material.get('emissive_image') is not None:
        item['emissiveTexture'] = {'index': textures[material['emissive_image']]}
        item.setdefault('emissiveFactor', [1., 1., 1.])
    if material.get('double_sided'):
        item['doubleSided'] = True
    if material.get('alpha_mode', 'OPAQUE') != 'OPAQUE':
        item['alphaMode'] = material['alpha_mode']
    return item


def _mesh_places(scene, joints):
    """{mesh name: (index of its parent node or None, that node's world matrix or None)}; mesh nodes follow the joints."""
    index = dict((m['name'], len(joints) + i) for i, m in enumerate(scene['meshes']))
    by_name = dict((m['name'], m) for m in scene['meshes'])
    joint = dict((j['name'], i) for i, j in enumerate(joints))
    places = {}
    for mesh in scene['meshes']:
        above = mesh.get('parent_mesh')
        if above is not None:
            if mesh['skinned'] or above not in index or by_name[above]['skinned']:
                raise ValueError('mesh %s cannot hang from mesh %s' % (mesh['name'], above))
            places[mesh['name']] = (index[above], by_name[above].get('world') or IDENTITY)
        elif mesh.get('parent_joint') is not None:
            if mesh['skinned'] or mesh['parent_joint'] not in joint:
                raise ValueError('mesh %s cannot hang from joint %s' % (mesh['name'], mesh['parent_joint']))
            i = joint[mesh['parent_joint']]
            places[mesh['name']] = (i, joints[i]['world'])
        else:
            holder = scene.get('mesh_parent')
            places[mesh['name']] = (holder, None if holder is None else joints[holder]['world'])
    return places


def write_glb(scene):
    """GLB bytes of the scene (see the module notes). Joints with skin False (parent nodes above the skeleton) come
    after the skin joints; JOINTS_0 counts skin joints only. A mesh gives 'indices' (one primitive) or 'primitives':
    [{'indices', 'material'}] sharing its vertices; materials index scene['materials'], whose images index
    scene['images'] ([{'name', 'data': PNG bytes}] embedded in the binary chunk, or [{'name', 'uri'}] for a PNG next
    to the GLB). scene['mesh_parent'], a joint index (a parent node above the skeleton), holds the mesh nodes. A static
    mesh may name its own parent instead: 'parent_mesh' (another static mesh) or 'parent_joint' (a joint name)."""
    b = _Builder()
    joints, nodes, meshes, children = scene['joints'], [], [], {}
    skin_joints = [i for i, j in enumerate(joints) if j.get('skin', True)]
    if skin_joints != list(range(len(skin_joints))):
        raise ValueError('parent nodes above the skeleton must come after the skin joints')
    for joint in joints:
        parent = IDENTITY if joint['parent'] is None else joints[joint['parent']]['world']
        node = _transform(multiply(inverse(parent), joint['world']))
        node['name'] = joint['name']
        if joint.get('extras'):
            node['extras'] = joint['extras']
        nodes.append(node)
    for index, joint in enumerate(joints):
        if joint['parent'] is not None:
            nodes[joint['parent']].setdefault('children', []).append(index)
    roots = [i for i, j in enumerate(joints) if j['parent'] is None]
    skinned = any(m['skinned'] for m in scene['meshes'])
    if skinned and not skin_joints:
        raise ValueError('a skinned mesh needs joints')
    images, textures = [], {}
    for index, image in enumerate(scene.get('images', [])):
        textures[index] = index
        if 'uri' in image:
            if not URI.match(image['uri']):
                raise ValueError('image %s needs a plain .png file name as its uri' % image['name'])
            images.append({'name': image['name'], 'mimeType': 'image/png', 'uri': image['uri']})
            continue
        jpeg = bytes(image['data'][:3]) == JPEG_SIGNATURE
        if not jpeg and not bytes(image['data'][:8]) == PNG_SIGNATURE:
            raise ValueError('image %s is not a PNG' % image['name'])
        view = len(b.views)
        if len(b.blob) % 4:
            b.blob.extend(b'\0' * (4 - len(b.blob) % 4))
        b.views.append({'buffer': 0, 'byteOffset': len(b.blob), 'byteLength': len(image['data'])})
        b.blob.extend(image['data'])
        images.append({'name': image['name'], 'mimeType': 'image/jpeg' if jpeg else 'image/png', 'bufferView': view})
    materials = [_material(m, textures) for m in scene.get('materials', [])]
    places = _mesh_places(scene, joints)
    for mesh in scene['meshes']:
        count = len(mesh['positions']) // 3
        attributes = {'POSITION': b.add(FLOAT, 'VEC3', mesh['positions'], ARRAY_BUFFER, bounds=True)}
        if mesh.get('normals'):
            attributes['NORMAL'] = b.add(FLOAT, 'VEC3', mesh['normals'], ARRAY_BUFFER)
        if mesh.get('uvs'):
            attributes['TEXCOORD_0'] = b.add(FLOAT, 'VEC2', mesh['uvs'], ARRAY_BUFFER)
        if mesh.get('uvs2'):
            attributes['TEXCOORD_1'] = b.add(FLOAT, 'VEC2', mesh['uvs2'], ARRAY_BUFFER)
        if mesh.get('colors'):                  # linear r, g, b, a of every vertex; a viewer multiplies the material with them
            if len(mesh['colors']) != 4 * count:
                raise ValueError('mesh %s needs 4 colour values per vertex' % mesh['name'])
            attributes['COLOR_0'] = b.add(FLOAT, 'VEC4', mesh['colors'], ARRAY_BUFFER)
        if mesh['skinned']:
            attributes['JOINTS_0'] = b.add(UBYTE if len(skin_joints) < 256 else USHORT, 'VEC4', mesh['joints'], ARRAY_BUFFER)
            attributes['WEIGHTS_0'] = b.add(FLOAT, 'VEC4', mesh['weights'], ARRAY_BUFFER)
        target_normals = mesh.get('target_normals')
        if target_normals is not None and (len(target_normals) != len(mesh['targets']) or not mesh.get('normals')):
            raise ValueError('mesh %s morph NORMAL deltas need one per morph target and a base NORMAL' % mesh['name'])
        targets = []
        for index, (_, offsets) in enumerate(mesh['targets']):
            target = {'POSITION': b.add(FLOAT, 'VEC3', offsets, ARRAY_BUFFER, bounds=True)}
            if target_normals is not None:
                if len(target_normals[index]) != len(offsets):
                    raise ValueError('mesh %s morph NORMAL deltas do not match its vertices' % mesh['name'])
                target['NORMAL'] = b.add(FLOAT, 'VEC3', target_normals[index], ARRAY_BUFFER)
            targets.append(target)
        groups = mesh.get('primitives') or [{'indices': mesh['indices'], 'material': None}]
        primitives = []
        for group in groups:
            primitive = {'attributes': attributes, 'mode': 4,
                         'indices': b.add(USHORT if count <= 65535 else UINT, 'SCALAR', group['indices'], ELEMENT_ARRAY_BUFFER)}
            if group.get('material') is not None:
                if not 0 <= group['material'] < len(materials):
                    raise ValueError('mesh %s uses a material that does not exist' % mesh['name'])
                primitive['material'] = group['material']
            if targets:
                primitive['targets'] = targets
            primitives.append(primitive)
        item = {'name': mesh['name'], 'primitives': primitives}
        if targets:
            item['weights'] = [0.] * len(targets)
            item['extras'] = {'targetNames': [name for name, _ in mesh['targets']]}
        meshes.append(item)
        node = {'name': mesh['name'], 'mesh': len(meshes) - 1}
        holder, above = places[mesh['name']]
        if mesh['skinned']:
            node['skin'] = 0
        elif mesh.get('world') is not None:
            node.update(_transform(mesh['world'] if above is None else multiply(inverse(above), mesh['world'])))
        if holder is None:
            roots.append(len(nodes))
        else:
            children.setdefault(holder, []).append(len(nodes))
        nodes.append(node)
    for holder, kids in children.items():
        nodes[holder].setdefault('children', []).extend(kids)
    document = {'asset': {'version': '2.0', 'generator': GENERATOR}, 'scene': 0, 'scenes': [{'nodes': roots}], 'nodes': nodes}
    if meshes:
        document['meshes'] = meshes
    if materials:
        document['materials'] = materials
    if images:
        document.update(images=images, textures=[{'source': i} for i in range(len(images))])
    if skinned:
        bind = []
        for index in skin_joints:
            bind.extend(inverse(joints[index]['world']))
        document['skins'] = [{'joints': skin_joints, 'inverseBindMatrices': b.add(FLOAT, 'MAT4', bind)}]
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
    width, size = WIDTH[kind], SIZE[component]

    def held(view, offset, component, count):
        """count numbers of a buffer view"""
        view, size = views[view], SIZE[component]
        start, length = view.get('byteOffset', 0) + offset, count * size
        if start % size or offset + length > view['byteLength'] or view.get('byteOffset', 0) + view['byteLength'] > len(blob):
            raise ValueError('accessor %d lies outside its buffer view or is misaligned' % index)
        return _unpack(component, bytes(blob[start:start + length]))
    if 'bufferView' in acc or 'sparse' not in acc:
        if views[acc['bufferView']].get('byteStride') not in (None, width * size):
            raise ValueError('accessor %d uses an interleaved buffer view' % index)
        values = held(acc['bufferView'], acc.get('byteOffset', 0), component, acc['count'] * width)
    else:
        values = [0. if component == FLOAT else 0] * (acc['count'] * width)
    if 'sparse' in acc:                             # only some rows are written down
        sparse = acc['sparse']
        rows = held(sparse['indices']['bufferView'], sparse['indices'].get('byteOffset', 0), sparse['indices']['componentType'], sparse['count'])
        given = held(sparse['values']['bufferView'], sparse['values'].get('byteOffset', 0), component, sparse['count'] * width)
        if any(b <= a for a, b in zip(rows, rows[1:])) or rows and rows[-1] >= acc['count']:
            raise ValueError('accessor %d has sparse rows that do not rise or do not exist' % index)
        for n, row in enumerate(rows):
            values[width * row:width * row + width] = given[width * n:width * n + width]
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


def rgba(values, count):
    """COLOR_0 values of count vertices as r, g, b, a."""
    if len(values) == 4 * count:
        return list(values)
    if len(values) != 3 * count:
        raise ValueError('COLOR_0 does not match its vertex count')
    return [x for i in range(count) for x in list(values[3 * i:3 * i + 3]) + [1.]]


def read_glb(data, weight_tolerance=WEIGHT_SUM_TOLERANCE):
    """Parse and check a GLB: header, chunks and 4-byte alignment, buffer views and accessors in range, POSITION
    min/max, indices and joints in range, weight sums of 1, morph target names. Returns {'document', 'joints':
    {name: world matrix}, 'inverse_bind': {name: matrix}, 'meshes': {name: {'POSITION', ..., 'indices', 'primitives':
    [{'indices', 'material'}], 'targets', 'world'}}, 'images': [PNG bytes, or the uri of a file next to the GLB],
    'node_worlds': {name: world matrix} of the named nodes without a mesh}; ValueError with the reason."""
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
        if mesh['name'] in meshes or not mesh['primitives']:
            raise ValueError('mesh %s is listed twice or has no primitive' % mesh['name'])
        primitive = mesh['primitives'][0]
        shared = all(o['attributes'] == primitive['attributes'] and o.get('targets') == primitive.get('targets')
                     for o in mesh['primitives'])
        for other in mesh['primitives']:
            if other.get('mode', 4) != 4:
                raise ValueError('mesh %s is not triangles' % mesh['name'])
            if not shared and (sorted(other['attributes']) != sorted(primitive['attributes'])
                               or len(other.get('targets', [])) != len(primitive.get('targets', []))
                               or any(sorted(a) != sorted(b) for a, b in zip(other.get('targets', []), primitive.get('targets', [])))):
                raise ValueError('mesh %s primitives have their own vertices with different attributes or morph targets'
                                 % mesh['name'])
            if 'material' in other and not 0 <= other['material'] < len(document.get('materials', [])):
                raise ValueError('mesh %s uses a material that does not exist' % mesh['name'])
        # Primitives with their own vertex arrays are joined in order: vertex_starts gives where each one begins.
        groups = [primitive] if shared else mesh['primitives']
        out = {'world': world_of(index), 'skinned': 'skin' in node, 'mesh_index': node['mesh'], 'shared_vertices': shared}
        for name in primitive['attributes']:
            out[name] = [v for g in groups for v in _accessor(document, blob, g['attributes'][name], cache)[0]]
            if name == 'COLOR_0':
                out[name] = [v for g in groups for v in rgba(_accessor(document, blob, g['attributes'][name], cache)[0],
                                                             _accessor(document, blob, g['attributes']['POSITION'], cache)[1]['count'])]
        starts, start = [], 0
        for g in groups:
            if _accessor(document, blob, g['attributes']['POSITION'], cache)[1].get('min') is None:
                raise ValueError('mesh %s POSITION has no min/max' % mesh['name'])
            starts.append(start)
            start += len(_accessor(document, blob, g['attributes']['POSITION'], cache)[0]) // 3
        out['vertex_starts'] = starts
        count = len(out['POSITION']) // 3
        widths = {'NORMAL': 3, 'TEXCOORD_0': 2, 'TEXCOORD_1': 2}
        for name in out:
            if name in ('NORMAL', 'TEXCOORD_0', 'TEXCOORD_1', 'JOINTS_0', 'WEIGHTS_0') and len(out[name]) != count * widths.get(name, 4):
                raise ValueError('mesh %s %s does not match its vertex count' % (mesh['name'], name))
        out['primitives'] = []
        for k, other in enumerate(mesh['primitives']):
            indices = _accessor(document, blob, other['indices'], cache)[0]
            own = count if shared else ((starts + [count])[k + 1] - starts[k])
            if len(indices) % 3 or (indices and max(indices) >= own):
                raise ValueError('mesh %s indices are not whole triangles inside its vertices' % mesh['name'])
            shift = 0 if shared else starts[k]
            out['primitives'].append({'indices': [i + shift for i in indices], 'material': other.get('material')})
        out['indices'] = [i for p in out['primitives'] for i in p['indices']]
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
        for k, name in enumerate(names):
            offsets = []
            for g in groups:
                values, acc = _accessor(document, blob, g['targets'][k]['POSITION'], cache)
                if 'min' not in acc:
                    raise ValueError('mesh %s morph %s has no min/max' % (mesh['name'], name))
                offsets.extend(values)
            if len(offsets) != 3 * count:
                raise ValueError('mesh %s morph %s does not match its vertices' % (mesh['name'], name))
            out['targets'].append((name, offsets))
            target = groups[0]['targets'][k]
            if 'NORMAL' in target:
                if 'NORMAL' not in out:
                    raise ValueError('mesh %s morph %s has NORMAL deltas but the mesh has no NORMAL' % (mesh['name'], name))
                if any('NORMAL' not in g['targets'][k] for g in groups):
                    raise ValueError('mesh %s morph %s has NORMAL deltas in only some primitives' % (mesh['name'], name))
                deltas = [v for g in groups for v in _accessor(document, blob, g['targets'][k]['NORMAL'], cache)[0]]
                if len(deltas) != 3 * count:
                    raise ValueError('mesh %s morph %s NORMAL deltas do not match its vertices' % (mesh['name'], name))
                out.setdefault('target_normals', []).append(deltas)
            elif 'target_normals' in out or any('NORMAL' in other for other in targets):
                raise ValueError('mesh %s morph %s has no NORMAL deltas while another morph target has them' % (mesh['name'], name))
        meshes[mesh['name']] = out
    images = []
    for index, image in enumerate(document.get('images', [])):
        if 'uri' in image:
            if not URI.match(image['uri']) or 'bufferView' in image:
                raise ValueError('image %d uri is not a plain .png file name' % index)
            images.append(image['uri'])
            continue
        view = document['bufferViews'][image['bufferView']]
        data = bytes(blob[view.get('byteOffset', 0):view.get('byteOffset', 0) + view['byteLength']])
        if image.get('mimeType') != 'image/png' or data[:8] != PNG_SIGNATURE:
            raise ValueError('image %d is not an embedded PNG' % index)
        images.append(data)
    textures = document.get('textures', [])
    if any(not 0 <= t.get('source', -1) < len(images) for t in textures):
        raise ValueError('a texture points to no image')
    for material in document.get('materials', []):
        refs = [material.get('pbrMetallicRoughness', {}).get('baseColorTexture'), material.get('emissiveTexture')]
        if any(r is not None and not 0 <= r.get('index', -1) < len(textures) for r in refs):
            raise ValueError('material %s points to no texture' % material.get('name'))
    named = dict((n['name'], world_of(i)) for i, n in enumerate(nodes) if 'name' in n and 'mesh' not in n)
    return {'document': document, 'joints': joints, 'inverse_bind': bind, 'meshes': meshes, 'images': images,
            'node_worlds': named}
