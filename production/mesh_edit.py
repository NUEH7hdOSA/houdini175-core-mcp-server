"""Points of a finished .glb or .obj moved in place: everything else of the file (uv, materials, bones, weights, morphs,
animations, comments) stays as it was.  Shared by mesh_deform, mesh_untangle and picture_fit.  No Houdini, no numpy.  Python 3 (parent).

Normals follow the surface: each stored normal is turned as the faces that share it turned, so hard edges stay hard; those away
from the change stay as they were.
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
SAME = .9998             # stored normals closer than this (about 1 degree) count as one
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


def swung(n, a, b):
    """n turned by the shortest turn that takes the unit direction a to b."""
    c = a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
    if c < -.9999:
        return b
    v = cross(a, b)
    w, s = cross(v, n), (v[0] * n[0] + v[1] * n[1] + v[2] * n[2]) / (1. + c)
    return unit((n[0] * c + w[0] + v[0] * s, n[1] * c + w[1] + v[1] * s, n[2] * c + w[2] + v[2] * s))


class Normals(object):
    """Stored normals that follow the surface.  Corners at one place with the same stored normal belong together (a uv seam does not
    show); those with another one, across a hard edge, are turned by their own faces only."""

    def __init__(self):
        self.at, self.sums = {}, []

    def group(self, place, n):
        """The number of the group of a corner, None without a normal."""
        n = unit(n)
        if not any(n):
            return None
        row = self.at.setdefault(place, [])
        for known, number in row:
            if known[0] * n[0] + known[1] * n[1] + known[2] * n[2] > SAME:
                return number
        row.append((n, len(self.sums)))
        self.sums.append([0.] * 6)
        return len(self.sums) - 1

    def face(self, groups, before, after):
        """Counts one triangle (its corners before and after) for the groups of its corners."""
        found = []
        for a, b, c in (before, after):
            found += cross((b[0] - a[0], b[1] - a[1], b[2] - a[2]), (c[0] - a[0], c[1] - a[1], c[2] - a[2]))
        for g in groups:
            if g is not None:
                self.sums[g] = [x + y for x, y in zip(self.sums[g], found)]

    def turned(self, group, n):
        if group is None:
            return n
        one, two = unit(self.sums[group][:3]), unit(self.sums[group][3:])
        return swung(unit(n), one, two) if any(one) and any(two) else n


def write(data, model, points):
    """(bytes of the file with the points of its look_mesh.Model at new places, warnings)."""
    moved = [v for v, (p, q) in enumerate(zip(model.points, points)) if abs(p[0] - q[0]) + abs(p[1] - q[1]) + abs(p[2] - q[2]) > STILL]
    if not moved:
        return data, []
    return _glb(data, model, points, moved) if data[:4] == b'glTF' else _obj(data, model, points, moved)


# ---- obj ------------------------------------------------------------------------------------------------------------

def _numbers(corner, counts):
    """[v, vt, vn] of a corner of a face counted from 0; None where one is left out."""
    out = [int(k) if k else None for k in corner.split(b'/')]
    return [None if k is None else k - 1 if k > 0 else counts[i] + k for i, k in enumerate(out + [None] * (3 - len(out)))]


def _obj(data, model, points, moved):
    lines, weld, counts, normals, faces = data.splitlines(), welded(model.points), [0, 0, 0], [], []
    changed, moved, kinds = set(weld[v] for v in moved), set(moved), {b'v': 0, b'vt': 1, b'vn': 2}
    first = None                     # the vn lines before the first face: new ones go in there
    for n, line in enumerate(lines):
        fields = line.split(b'#')[0].split()
        if not fields:
            continue
        if fields[0] in kinds:
            if fields[0] == b'v' and counts[0] in moved:
                lines[n] = b'v ' + b' '.join([('%.9g' % v).encode() for v in points[counts[0]]] + fields[4:])
            elif fields[0] == b'vn':
                normals.append(tuple(float(v) for v in fields[1:4]))
            counts[kinds[fields[0]]] += 1
        elif fields[0] == b'f':
            first = (n, len(normals)) if first is None else first
            faces.append((n, [_numbers(c, counts) for c in fields[1:]]))
    faces = [(n, ring) for n, ring in faces if any(c[2] is not None for c in ring)]
    if any(c[2] is not None and not 0 <= c[2] < len(normals) for _, ring in faces for c in ring):
        raise CompareRefused('model', 'has a face with a normal that does not exist')
    around = set(weld[c[0]] for _, ring in faces if any(weld[c[0]] in changed for c in ring) for c in ring)
    new, turning = {}, Normals()
    for _, ring in faces:
        groups = [turning.group(weld[v], normals[k]) if k is not None and weld[v] in around else None for v, _, k in ring]
        if any(g is not None for g in groups):
            for i in range(1, len(ring) - 1):
                turning.face(set(groups), *([p[ring[k][0]] for k in (0, i, i + 1)] for p in (model.points, points)))
    added = []
    for n, ring in faces:
        for corner in ring:
            v, _, k = corner
            if k is None:
                continue
            if weld[v] in around:
                key = weld[v], k
                if key not in new:
                    turned = turning.turned(turning.group(weld[v], normals[k]), normals[k])
                    new[key] = k if math.dist(turned, unit(normals[k])) < 1e-6 else None
                    if new[key] is None:
                        new[key] = -len(added) - 1
                        added.append(turned)
                corner[2] = new[key]
    for n, ring in faces:
        k = [c[2] for c in ring if c[2] is not None]
        if min(k) < 0 or added and max(k) >= first[1] or b'-' in lines[n]:      # the others keep their line
            corners = []
            for v, t, k in ring:
                k = None if k is None else first[1] - k - 1 if k < 0 else k + len(added) if k >= first[1] else k
                corners.append(b'/'.join(b'' if i is None else b'%d' % (i + 1) for i in (v, t, k)).rstrip(b'/'))
            lines[n] = b'f ' + b' '.join(corners)
    if added:
        lines[first[0]:first[0]] = [('vn %.6g %.6g %.6g' % n).encode() for n in added]
    return b'\n'.join(lines) + b'\n', []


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
    builder, start, skin, first, views = _Builder(), 0, {}, len(document.get('accessors', [])), len(document.get('bufferViews', []))
    back, holders, turning, todo, group_of = {}, [n['mesh'] for n in document['nodes'] if 'mesh' in n], Normals(), [], {}
    for (name, mesh), number in zip(read['meshes'].items(), holders):
        count = len(mesh['P']) // 3
        P, N = list(mesh['P']), list(mesh['N'])
        touched = [v for v in range(count) if weld[start + v] in around]
        shared = holders.count(number) > 1
        if touched and (not shared or any(weld[start + v] in changed for v in touched)):
            if shared:
                raise CompareRefused('model', 'mesh %s is used by several nodes, so one of them cannot change alone: export it with its own mesh for each' % name)
            rows = []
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
                n = tuple(N[3 * v:3 * v + 3])
                if key is not None and any(n):
                    m = back[key]
                    n = unit(tuple(m[4 * k] * n[0] + m[4 * k + 1] * n[1] + m[4 * k + 2] * n[2] for k in range(3)))
                group_of[start + v] = turning.group(weld[start + v], n)
                p, q, way = model.points[start + v], points[start + v], None
                if p != q:
                    way = q[0] - p[0], q[1] - p[1], q[2] - p[2]
                    if key is not None:
                        m = back[key]
                        way = tuple(m[k] * way[0] + m[4 + k] * way[1] + m[8 + k] * way[2] for k in range(3))
                    P[3 * v:3 * v + 3] = [a + b for a, b in zip(P[3 * v:3 * v + 3], way)]
                rows.append((v, key, n))
            todo.append((number, start, P, N, rows))
        start += count
    for t in model.triangles:
        groups = set(group_of.get(v) for v in t)
        if groups != {None}:
            turning.face(groups, [model.points[v] for v in t], [points[v] for v in t])
    for number, start, P, N, rows in todo:
        for v, matrix, n in rows:
            new = turning.turned(group_of[start + v], n)
            if any(n) and math.dist(new, unit(n)) > 1e-6:
                if matrix is not None:
                    new = unit(tuple(matrix[4 * k] * new[0] + matrix[4 * k + 1] * new[1] + matrix[4 * k + 2] * new[2] for k in range(3)))
                N[3 * v:3 * v + 3] = new
        _attributes(document, number, builder, first, P, N)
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


def save(data, name, args, runs, record=None):
    """Write a finished file as a job of its own; the entries a reply starts with.  record: more entries for the record of the job."""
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
        json.dump(dict(record or {}, file=name, sha256=digest, bytes=len(data), request=args), out, indent=2)
    reply = {'job': job, 'file': name, 'sha256': digest, 'bytes': len(data)}
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
