"""Verify the standard driver's embedded triangle mesh against the reopened native corners."""
from collections import defaultdict
import hashlib
import json
import math
import os
import struct

from written_obj import read_private


def require(condition, reason):
    if not condition:
        raise ValueError('GLB: ' + reason)


def item(table, index):
    require(type(index) is int and 0 <= index < len(table), 'invalid table index')
    return table[index]


def verify_bounds(accessor, rows, required, index_stream):
    """Check the declared component extrema against the stored numeric representation."""
    dimensions = len(rows[0])
    for key, extreme in (('min', min), ('max', max)):
        if key not in accessor:
            require(not required, 'missing POSITION ' + key)
            continue
        declared = accessor[key]
        require(isinstance(declared, list) and len(declared) == dimensions, 'bound dimensions')
        for axis, value in enumerate(declared):
            require(type(value) in (int, float), 'nonnumeric bound')
            if not index_stream:
                try:
                    value = struct.unpack('<f', struct.pack('<f', value))[0]
                except (OverflowError, struct.error):
                    raise ValueError('GLB: bound outside float32 range')
            require(value == extreme(row[axis] for row in rows), 'incorrect accessor ' + key)


PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'


def verify_materials(doc, blob, materials):
    """Each embedded material is a requested job noise_material with one embedded PNG base-colour texture."""
    names = []
    for material in doc['materials']:
        name = material.get('name')
        require(name in materials and name not in names, 'unrequested or duplicate material')
        names.append(name)
        texture = item(doc['textures'], material['pbrMetallicRoughness']['baseColorTexture']['index'])
        image = item(doc['images'], texture['source'])
        require(image.get('mimeType') == 'image/png' and 'uri' not in image, 'embedded PNG texture')
        view = item(doc['bufferViews'], image['bufferView'])
        start = view.get('byteOffset', 0)
        require(view['buffer'] == 0 and 0 <= start and start + view['byteLength'] <= len(blob)
                and bytes(blob[start:start+8]) == PNG_SIGNATURE, 'embedded PNG texture')
    return names


def decode(raw, materials=None):
    require(len(raw) >= 28 and struct.unpack_from('<4sII', raw) == (b'glTF', 2, len(raw)), 'header')
    size, tag = struct.unpack_from('<I4s', raw, 12)
    require(tag == b'JSON' and size % 4 == 0 and 28 + size <= len(raw), 'JSON chunk')
    doc = json.loads(raw[20:20+size].decode('utf8'))
    length, tag = struct.unpack_from('<I4s', raw, 20+size)
    blob = memoryview(raw)[28+size:]
    require(tag == b'BIN\0' and len(blob) == length and length % 4 == 0, 'binary chunk')
    require(doc['asset']['version'] == '2.0' and len(doc['buffers']) == 1, 'asset')
    buffer = doc['buffers'][0]
    require('uri' not in buffer and 0 <= length-buffer['byteLength'] <= 3, 'embedded buffer')
    forbidden = ('extensionsRequired','extensionsUsed','animations','skins','cameras')
    if not materials:
        forbidden += ('images','textures','materials')
    require(not any(doc.get(k) for k in forbidden), 'unexpected scene resources')
    material_names = verify_materials(doc, blob, materials) if materials and doc.get('materials') else []
    require(doc.get('scene', 0) == 0 and doc['scenes'] == [{'nodes': [0]}] and len(doc['nodes']) == len(doc['meshes']) == 1, 'single SOP scene')
    node = doc['nodes'][0]
    require(node.get('mesh') == 0 and set(node) <= {'name','mesh'}, 'single identity node')

    view_usage = {}

    def values(index, components, index_stream=False, positions=False):
        a = item(doc['accessors'], index)
        v = item(doc['bufferViews'], a['bufferView'])
        first_use = view_usage.setdefault(a['bufferView'], (index, index_stream))
        require(first_use[1] == index_stream, 'mixed index and vertex view')
        if not index_stream and first_use[0] != index:
            require('byteStride' in v, 'shared vertex view requires stride')
        fmts = {5121:'B',5123:'H',5125:'I'} if index_stream else {5126:'f'}
        require(a['componentType'] in fmts and a['type'] == {1:'SCALAR',2:'VEC2',3:'VEC3'}[components] and
                not a.get('normalized') and 'sparse' not in a, 'accessor format')
        fmt = struct.Struct('<' + str(components) + fmts[a['componentType']])
        count, first = a['count'], a.get('byteOffset',0)
        offset, size = v.get('byteOffset',0), v['byteLength']
        stride = v.get('byteStride',fmt.size)
        require(all(type(value) is int for value in (count, first, offset, size, stride))
                and v['buffer'] == 0 and 0 < count <= 240000 and first >= 0 and offset >= 0
                and stride >= fmt.size and offset+size <= buffer['byteLength']
                and first+(count-1)*stride+fmt.size <= size, 'accessor extent')
        component_size = fmt.size // components
        require(first % component_size == 0 and (offset+first) % component_size == 0,
                'accessor alignment')
        if 'byteStride' in v:
            require(not index_stream, 'unexpected index stride')
            require(4 <= stride <= 252 and stride % 4 == 0, 'invalid vertex stride')
        rows = [fmt.unpack_from(blob,offset+first+i*stride) for i in range(count)]
        require(index_stream or all(math.isfinite(x) for row in rows for x in row), 'nonfinite attribute')
        verify_bounds(a, rows, positions, index_stream)
        return rows

    bins = defaultdict(list)
    count = 0
    for primitive in doc['meshes'][0]['primitives']:
        require(primitive.get('mode',4) == 4 and 'targets' not in primitive, 'triangle mode')
        require('material' not in primitive or material_names, 'unexpected primitive material')
        material = item(material_names, primitive['material']) if 'material' in primitive else None
        attr = primitive['attributes']
        require(set(attr) <= {'POSITION','NORMAL','TEXCOORD_0','COLOR_0'}, 'unexpected SOP attributes')
        pos = values(attr['POSITION'],3,positions=True)
        uv = values(attr['TEXCOORD_0'],2) if 'TEXCOORD_0' in attr else [None]*len(pos)
        if 'NORMAL' in attr:
            normals = values(attr['NORMAL'],3)
            require(all(abs(math.hypot(*normal) - 1.0) <= 1e-5 for normal in normals),
                    'non-unit NORMAL')
        else:
            normals = [None]*len(pos)
        colors = values(attr['COLOR_0'],3) if 'COLOR_0' in attr else [None]*len(pos)
        require(len(pos) == len(uv) == len(normals) == len(colors), 'vertex attributes')
        ids = [x[0] for x in values(primitive['indices'],1,True)] if 'indices' in primitive else list(range(len(pos)))
        require(len(ids)%3 == 0 and all(0 <= i < len(pos) for i in ids), 'triangle indices')
        for i in range(0,len(ids),3):
            tri = [(pos[k],uv[k],normals[k],colors[k],material) for k in ids[i:i+3]]
            bins[triangle_key(tri)].append(tri)
        count += len(ids)//3
    return bins, count


def triangle_key(tri):
    xyz = tuple(tuple(c[0]) for c in tri)
    return min(xyz[i:]+xyz[:i] for i in range(3))


def same_layer(x, y):
    if x is None:
        return True
    if isinstance(x, str):
        return x == y
    return (y is not None and not isinstance(y, str) and len(x) == len(y)
            and all(abs(i-j) <= 1e-5 for i,j in zip(x,y)))


def agrees(source, actual):
    for offset in range(3):
        row = actual[offset:] + actual[:offset]
        if all(tuple(a[0]) == b[0] and all(same_layer(x, y) for x,y in zip(a[1:],b[1:]))
               for a,b in zip(source,row)):
            return True
    return False


def _area(a, b, c):
    u = [b[i]-a[i] for i in range(3)]
    v = [c[i]-a[i] for i in range(3)]
    return math.sqrt(sum(x*x for x in (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0]))) / 2


def ngon_layout(face, bins):
    """Recover an exporter's non-fan triangulation of an n-gon and require it to tile the polygon."""
    n = len(face)
    found = []
    for a in range(n):
        for b in range(a+1, n):
            for c in range(b+1, n):
                tri = [face[a], face[c], face[b]]
                if any(agrees(tri, other) for other in bins.get(triangle_key(tri), [])):
                    found.append((a, c, b))
    if len(found) != n-2:
        return None
    points = [c[0] for c in face]
    normal = [0., 0., 0.]
    for i in range(n):
        p, q = points[i], points[(i+1) % n]
        normal = [normal[0]+(p[1]-q[1])*(p[2]+q[2]), normal[1]+(p[2]-q[2])*(p[0]+q[0]),
                  normal[2]+(p[0]-q[0])*(p[1]+q[1])]
    polygon = math.sqrt(sum(x*x for x in normal)) / 2
    tiles = sum(_area(points[a], points[b], points[c]) for a, b, c in found)
    return tuple(found) if abs(tiles - polygon) <= 1e-5 * max(1., polygon) else None


def compare(faces, bins, count):
    require(isinstance(faces,list) and 0 < len(faces) <= 40000, 'reference size')
    require(all(3 <= len(f) <= 64 for f in faces) and sum(len(f)-2 for f in faces) == count, 'triangle count')
    for face in faces:
        # Change clockwise Houdini rings to glTF front faces. Any fan root is legal (both quad diagonals,
        # convex n-gon caps).
        n = len(face)
        layouts = [tuple((root, (root+i+1) % n, (root+i) % n) for i in range(1, n-1)) for root in range(n)]
        if n >= 5:
            recovered = ngon_layout(face, bins)
            if recovered is not None:
                layouts.insert(0, recovered)
        for layout in layouts:
            taken = []
            for indices in layout:
                tri = [face[k] for k in indices]
                key = triangle_key(tri)
                choices = bins.get(key, [])
                entry = next((i for i in range(len(choices)-1,-1,-1) if agrees(tri,choices[i])),None)
                if entry is None:
                    break
                taken.append((key,choices.pop(entry)))
            if len(taken) == len(layout):
                break
            for key,tri in taken:
                bins[key].append(tri)
        else:
            raise ValueError('GLB: triangle corners, winding, UVs or normals differ')
    require(not any(bins.values()), 'extra triangle geometry')
    return {'triangles':count,'source_faces':len(faces),'verified':True,
            'source_uv_corners':sum(c[1] is not None for f in faces for c in f),
            'source_normal_corners':sum(c[2] is not None for f in faces for c in f),
            'source_color_corners':sum(len(c) > 3 and c[3] is not None for f in faces for c in f),
            'source_material_corners':sum(len(c) > 4 and c[4] is not None for f in faces for c in f)}


def verify(job, pid, report):
    try:
        raw = read_private(job,os.path.join('artifacts','geometry.glb'),8000000)
        ref = read_private(job,'glb-source.json',32*1024*1024)
        require(hashlib.sha256(ref).hexdigest() == report['glb_source_sha256'], 'reference digest')
        require(report['files']['geometry.glb'] == {'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}, 'file digest')
        source = json.loads(ref.decode('ascii'))
        require(source['schema']==1 and source['job']==os.path.basename(job) and type(source['pid']) is int and source['pid']==pid, 'source identity')
        require(len(source['faces'])==report['primitives'] and sum(map(len,source['faces']))==report['corners'], 'source counts')
        return compare(source['faces'], *decode(raw, materials=set(report.get('noise_materials', {}))))
    except (KeyError,IndexError,TypeError,OverflowError,struct.error) as exc:
        raise ValueError('Invalid GLB mesh evidence') from exc
