"""Points of a finished .glb or .obj moved in place: everything else of the file (uv, materials, bones, weights, morphs,
animations, comments) stays as it was.  Shared by mesh_untangle and picture_fit.  No Houdini, no numpy.  Python 3 (parent).

Normals of a .glb follow the surface: each stored normal is turned by what the smooth normal at its place changed, so hard edges
stay hard.  Normals of an .obj cannot follow in place, so they are left out and the reader makes new ones.
"""
import hashlib
import json
import math
import os
import re
import uuid

import compare_skinned as cs
from compare_skinned import CompareRefused
from glb_io import ARRAY_BUFFER, FLOAT, IDENTITY, _Builder, inverse, multiply
from surface_query import WELD

RECORD = 'EDITED.json'
STILL = 1e-9
PACKED = ('KHR_draco_mesh_compression', 'EXT_meshopt_compression', 'KHR_mesh_quantization')


def cross(u, v):
    return u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]


def unit(v):
    size = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / size, v[1] / size, v[2] / size) if size > 1e-30 else (0., 0., 0.)


def welded(points):
    """For each point the number of its place: files store a point once per uv or normal."""
    ids = {}
    return [ids.setdefault((round(x, WELD), round(y, WELD), round(z, WELD)), len(ids)) for x, y, z in points]


def smooth_normals(points, triangles, weld, places=None):
    """{place: unit normal}, faces counted by their area; places: only these."""
    out = {}
    for a, b, c in triangles:
        keys = weld[a], weld[b], weld[c]
        if places is not None and not (keys[0] in places or keys[1] in places or keys[2] in places):
            continue
        p, q, r = points[a], points[b], points[c]
        n = cross((q[0] - p[0], q[1] - p[1], q[2] - p[2]), (r[0] - p[0], r[1] - p[1], r[2] - p[2]))
        for k in keys:
            o = out.get(k, (0., 0., 0.))
            out[k] = o[0] + n[0], o[1] + n[1], o[2] + n[2]
    return dict((k, unit(n)) for k, n in out.items() if places is None or k in places)


def write(data, model, points):
    """(bytes of the file with the points of its look_mesh.Model at new places, warnings)."""
    moved = [v for v, (p, q) in enumerate(zip(model.points, points)) if abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > STILL]
    if not moved:
        return data, []
    return _glb(data, model, points, moved) if data[:4] == b'glTF' else _obj(data, points, moved)


# ---- obj ------------------------------------------------------------------------------------------------------------

def _obj(data, points, moved):
    moved, out, count, dropped = set(moved), [], 0, False
    for line in data.splitlines():
        fields = line.split(b'#')[0].split()
        if fields and fields[0] == b'v':
            if count in moved:
                line = b'v ' + b' '.join([('%.9g' % v).encode() for v in points[count]] + fields[4:])
            count += 1
        elif fields and fields[0] == b'vn':
            dropped = True
            continue
        elif fields and fields[0] in (b'f', b'l') and line.count(b'/') > 1:
            line = b' '.join([fields[0]] + [b'/'.join(corner.split(b'/')[:2]).rstrip(b'/') for corner in fields[1:]])
        out.append(line)
    return b'\n'.join(out) + b'\n', ['the normals of the .obj were left out: they no longer fit, and its reader makes new ones'] if dropped else []


# ---- glb ------------------------------------------------------------------------------------------------------------

def _blend(mesh, joints, v, skin):
    """The matrix that takes the stored vertex to its place at rest."""
    if not mesh['skinned']:
        return mesh['world']
    pairs = mesh['influences'][v]
    total = sum(pairs.values())
    if not total:
        return None
    out = [0.] * 16
    for joint, weight in pairs.items():
        if joint not in skin:
            skin[joint] = multiply(joints[joint]['world'], joints[joint]['inverse_bind'])
        out = [a + weight / total * b for a, b in zip(out, skin[joint])]
    return tuple(out)


def _glb(data, model, points, moved):
    from character_swap import packed
    read = cs.read_skinned(data, triangles=True, most=len(points))
    document, blob, cache = read['document'], read['blob'], read['cache']
    if set(PACKED) & set(document.get('extensionsUsed', [])) or len(document.get('buffers', [])) != 1:
        raise CompareRefused('model', 'is compressed or has more than one buffer: export it as a plain .glb')
    weld = welded(model.points)
    changed = set(weld[v] for v in moved)
    around = set(weld[v] for t in model.triangles if weld[t[0]] in changed or weld[t[1]] in changed or weld[t[2]] in changed for v in t)
    before, after = (smooth_normals(p, model.triangles, weld, around) for p in (model.points, points))
    builder, start, skin, first, views = _Builder(), 0, {}, len(document.get('accessors', [])), len(document.get('bufferViews', []))
    back, holders = {}, [n['mesh'] for n in document['nodes'] if 'mesh' in n]
    for (name, mesh), number in zip(read['meshes'].items(), holders):
        count = len(mesh['P']) // 3
        P, N = list(mesh['P']), list(mesh['N'])
        touched = [v for v in range(count) if weld[start + v] in around]
        if any(weld[start + v] in changed for v in touched):
            if holders.count(number) > 1:
                raise CompareRefused('model', 'mesh %s is used by several nodes, so one of them cannot change alone: export it with its own mesh for each' % name)
            for v in touched:
                matrix = _blend(mesh, read['joints'], v, skin)
                if matrix is None:
                    continue
                key = matrix if max(abs(a - b) for a, b in zip(matrix, IDENTITY)) > 1e-6 else None
                if key is not None and key not in back:
                    if len(back) > 5000:
                        back.clear()
                    try:
                        back[key] = inverse(matrix)
                    except (ValueError, ZeroDivisionError):
                        raise CompareRefused('model', 'mesh %s is scaled to nothing along an axis' % name)
                p, q = model.points[start + v], points[start + v]
                way = q[0] - p[0], q[1] - p[1], q[2] - p[2]
                n = tuple(N[3 * v:3 * v + 3])
                one, two = before.get(weld[start + v]), after.get(weld[start + v])
                if key is not None:
                    m = back[key]
                    way = tuple(m[k] * way[0] + m[4 + k] * way[1] + m[8 + k] * way[2] for k in range(3))
                    n = unit(tuple(m[4 * k] * n[0] + m[4 * k + 1] * n[1] + m[4 * k + 2] * n[2] for k in range(3)))
                P[3 * v:3 * v + 3] = [a + b for a, b in zip(P[3 * v:3 * v + 3], way)]
                if one and two and any(n):
                    n = unit(tuple(a + c - b for a, b, c in zip(n, one, two)))
                    if key is not None:
                        n = unit(tuple(matrix[4 * k] * n[0] + matrix[4 * k + 1] * n[1] + matrix[4 * k + 2] * n[2] for k in range(3)))
                    if any(n):
                        N[3 * v:3 * v + 3] = n
            _attributes(document, number, builder, first, P, N)
        start += count
    document.setdefault('accessors', []).extend(dict(a, bufferView=a['bufferView'] + views) for a in builder.accessors)
    return packed(document, blob, builder), []


def _attributes(document, number, builder, first, P, N):
    """New POSITION and NORMAL accessors for every vertex array of a mesh."""
    made, at = {}, 0
    for primitive in document['meshes'][number]['primitives']:
        if primitive.get('mode', 4) != 4:
            continue
        attributes = primitive['attributes']
        key = attributes['POSITION']
        if key not in made:
            count = document['accessors'][key]['count']
            made[key] = [first + builder.add(FLOAT, 'VEC3', values[3 * at:3 * (at + count)], ARRAY_BUFFER, bounds) for values, bounds in ((P, True), (N, False))]
            at += count
        attributes['POSITION'] = made[key][0]
        if 'NORMAL' in attributes:
            attributes['NORMAL'] = made[key][1]


# ---- the new job ----------------------------------------------------------------------------------------------------

def stem(label):
    """A file name to write, from the label of the file that was read."""
    return re.sub(r'[^A-Za-z0-9_-]', '_', os.path.splitext(os.path.basename(label.replace('\\', '/').split(' ')[-1]))[0])[:48] or 'model'


def save(data, name, args, runs):
    """Write a finished file as a job of its own; the entries a reply starts with."""
    from file_export import deliver_exports
    if len(data) > cs.MAX_BYTES:
        raise CompareRefused('model', 'the new file would be larger than %d bytes' % cs.MAX_BYTES)
    job, digest = uuid.uuid4().hex, hashlib.sha256(data).hexdigest()
    name += '.glb' if data[:4] == b'glTF' else '.obj'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(data)
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(data), 'request': args}, out, indent=2)
    reply = {'job': job, 'file': name, 'sha256': digest, 'bytes': len(data)}
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
