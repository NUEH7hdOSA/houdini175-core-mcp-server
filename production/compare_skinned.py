"""compare_skinned: compare two skinned glTF binaries (.glb) without Houdini and report where they differ.

Each side is a .glb of the user import folder ({"file", "sha256"}) or an export of an earlier verified assembly_job
of this server ({"job", "sha256"}: the export file with that SHA-256 listed in the job's result). The reader is
lenient: any exporter's GLB with triangle primitives, separate vertex arrays per primitive, several skins and
morph targets named by mesh.extras.targetNames (else target_<n>).

Meshes are paired by name (or by the given pairs); vertices by index (same order) or by rest position (match
"position": the nearest unused vertex within match_tolerance, ties broken by normal and uv). For every pair the
report gives the largest difference and the vertex that has it (base and target indices, with mesh, primitive and
vertex of the primitive) for: the rest positions as stored (bind space for skinned meshes), the rest skinned
positions (each vertex by sum of weight x joint world x inverse bind, so the inverse binds and the joint rests are
both in it), each morph target alone (its offsets), each joint's weight; and per joint the world rest matrix and the
inverse bind matrix. An optional pose (joints rotated about world X, Y, Z at their head, carried to the joints below
them, the same world rotation in both files whatever their joint axes) compares the posed skinned positions too.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import re
import struct

from glb_io import BIN_CHUNK, JSON_CHUNK, MAGIC, _accessor, compose, inverse, multiply, rgba

MAX_BYTES = 256 * 1024 * 1024
MAX_VERTICES = 400000
MAX_POSE = 16
MAX_PAIRS = 64
MAX_LISTED = 256
FILE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,91}\.glb\Z', re.IGNORECASE)
HEX = re.compile(r'^[0-9a-f]{64}\Z')
JOB = re.compile(r'^[0-9a-f]{32}\Z')
MESH_NAME = re.compile(r'^[^\x00-\x1f]{1,128}\Z')
IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


class CompareRefused(ValueError):
    def __init__(self, path, message):
        ValueError.__init__(self, message)
        self.path = path


# ---- request ---------------------------------------------------------------------------------------------------

def _source(value, where):
    if isinstance(value, dict) and set(value) == {'file', 'sha256'} and isinstance(value['file'], str) \
            and FILE_RE.match(value['file']) and isinstance(value['sha256'], str) and HEX.match(value['sha256']):
        return {'file': value['file'], 'sha256': value['sha256']}
    if isinstance(value, dict) and set(value) == {'job', 'sha256'} and isinstance(value['job'], str) \
            and JOB.match(value['job']) and isinstance(value['sha256'], str) and HEX.match(value['sha256']):
        return {'job': value['job'], 'sha256': value['sha256']}
    raise CompareRefused(where, 'needs {"file": a .glb name from list_import_files, "sha256"} or {"job": the 32-hex '
                                'ID of an assembly_job or of a file clothes_check or character_rig wrote, "sha256": the SHA-256 of a .glb its reply listed}')


def _number(value, low, high, default, where):
    if value is None:
        return default
    if type(value) not in (int, float) or value != value or not low <= value <= high:
        raise CompareRefused(where, 'needs a number from %g to %g' % (low, high))
    return float(value)


def validate(args):
    if type(args) is not dict or set(args) - {'base', 'target', 'tolerance', 'match', 'match_tolerance', 'meshes', 'pose'} \
            or 'base' not in args or 'target' not in args:
        raise CompareRefused('', 'compare_skinned takes base, target and optional tolerance, match, match_tolerance, '
                                 'meshes, pose')
    spec = {'base': _source(args['base'], 'base'), 'target': _source(args['target'], 'target'),
            'tolerance': _number(args.get('tolerance'), 1e-9, 1., 1e-5, 'tolerance'),
            'match_tolerance': _number(args.get('match_tolerance'), 1e-9, .01, 1e-5, 'match_tolerance')}
    match = args.get('match', 'index')
    if match not in ('index', 'position'):
        raise CompareRefused('match', 'needs "index" (same vertex order) or "position" (nearest rest position)')
    spec['match'] = match
    pairs = args.get('meshes')
    if pairs is not None:
        if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_PAIRS:
            raise CompareRefused('meshes', 'needs 1 to %d pairs {"base": mesh name, "target": mesh name}' % MAX_PAIRS)
        for k, pair in enumerate(pairs):
            if not isinstance(pair, dict) or set(pair) != {'base', 'target'} or not all(
                    isinstance(pair[s], str) and MESH_NAME.match(pair[s]) for s in ('base', 'target')):
                raise CompareRefused('meshes[%d]' % k, 'needs {"base": mesh name, "target": mesh name}')
        spec['meshes'] = [dict(p) for p in pairs]
    pose = args.get('pose')
    if pose is not None:
        if not isinstance(pose, list) or not 1 <= len(pose) <= MAX_POSE:
            raise CompareRefused('pose', 'needs 1 to %d entries {"bone": joint name, "rotate": [x, y, z] degrees}' % MAX_POSE)
        spec['pose'] = []
        for k, item in enumerate(pose):
            rotate = item.get('rotate') if isinstance(item, dict) else None
            if not isinstance(item, dict) or set(item) != {'bone', 'rotate'} or not isinstance(item['bone'], str) \
                    or not MESH_NAME.match(item['bone']) or not isinstance(rotate, list) or len(rotate) != 3 \
                    or any(type(v) not in (int, float) or v != v or not -180 <= v <= 180 for v in rotate):
                raise CompareRefused('pose[%d]' % k, 'needs {"bone": joint name, "rotate": [x, y, z] degrees from -180 to 180}')
            spec['pose'].append({'bone': item['bone'], 'rotate': [float(v) for v in rotate]})
    return spec


def tool_schema():
    source = {'type': 'object', 'additionalProperties': False,
              'description': '{"file", "sha256"} of a .glb in the import folder, or {"job", "sha256"} of a .glb an '
                             'earlier assembly_job listed under export.files, or clothes_check (fix.job, fix.sha256), character_rig, cloth_motion_job or cord_motion wrote',
              'properties': {'file': {'type': 'string', 'maxLength': 96}, 'job': {'type': 'string', 'pattern': JOB.pattern},
                             'sha256': {'type': 'string', 'pattern': HEX.pattern}}}
    name = {'type': 'string', 'maxLength': 128}
    return {'type': 'object', 'required': ['base', 'target'], 'additionalProperties': False, 'properties': {
        'base': source, 'target': source,
        'tolerance': {'type': 'number', 'minimum': 1e-9, 'maximum': 1, 'default': 1e-5,
                      'description': 'a difference above this counts (metres for positions and offsets)'},
        'match': {'type': 'string', 'enum': ['index', 'position'], 'default': 'index',
                  'description': 'pair vertices by index (same order) or by nearest rest position'},
        'match_tolerance': {'type': 'number', 'minimum': 1e-9, 'maximum': 0.01, 'default': 1e-5},
        'meshes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PAIRS,
                   'items': {'type': 'object', 'required': ['base', 'target'], 'additionalProperties': False,
                             'properties': {'base': name, 'target': name}},
                   'description': 'mesh pairs to compare; default: the meshes with the same name'},
        'pose': {'type': 'array', 'minItems': 1, 'maxItems': MAX_POSE,
                 'description': 'also compare a pose: each joint rotated about world X, Y, Z (degrees, in that order) '
                                'at its head, carried to the joints below it',
                 'items': {'type': 'object', 'required': ['bone', 'rotate'], 'additionalProperties': False,
                           'properties': {'bone': name, 'rotate': {'type': 'array', 'items': {'type': 'number'},
                                                                   'minItems': 3, 'maxItems': 3}}}}}}


# ---- sources ---------------------------------------------------------------------------------------------------

def _read_json(path):
    with open(path, 'rb') as handle:
        return json.loads(handle.read(16 * 1024 * 1024).decode('utf-8'))


def source_bytes(source, where, runs, import_folder=None):
    """(bytes, label) of one side, checked against its SHA-256; CompareRefused says which check failed."""
    if 'file' in source:
        from file_io import import_dir
        folder = import_folder or import_dir()
        path = os.path.join(folder, source['file'])
        if source['file'] not in os.listdir(folder) or not os.path.isfile(path) or os.path.islink(path):
            raise CompareRefused(where + '.file', '%s is not in the import folder' % source['file'])
        label = source['file']
    else:
        run = os.path.join(runs, source['job'])
        written = written_record(run)
        if written:
            record = _read_json(written)
            # a tool may have written several files; the record itself names the first
            record = next((f for f in record.get('files') or [] if isinstance(f, dict) and f.get('sha256') == source['sha256']), record)
            if record.get('sha256') != source['sha256'] or not FILE_RE.match(re.sub(r'\.(?:obj|png)\Z', '.glb', str(record.get('file')))):
                raise CompareRefused(where + '.sha256', 'job %s lists no .glb with that SHA-256' % source['job'])
            return _checked_bytes(os.path.join(run, 'artifacts', 'export', record['file']),
                                  'job %s %s' % (source['job'], record['file']), source['sha256'], where)
        try:
            process = _read_json(os.path.join(run, 'PROCESS.json'))
            result = _read_json(os.path.join(run, 'artifacts', 'ASSEMBLY.json'))
        except (IOError, OSError, ValueError):
            raise CompareRefused(where + '.job', 'no finished job %s in this server folder' % source['job'])
        if process.get('assembly_verified') is not True:
            raise CompareRefused(where + '.job', 'job %s is not a verified assembly_job' % source['job'])
        files = ((result.get('export') or {}).get('files') or {})
        names = [n for n, f in files.items() if isinstance(f, dict) and f.get('sha256') == source['sha256']
                 and n.lower().endswith('.glb') and '/' not in n and '\\' not in n]
        if not names:
            raise CompareRefused(where + '.sha256', 'job %s lists no .glb export with that SHA-256' % source['job'])
        path = os.path.join(run, 'artifacts', 'export', names[0])
        label = 'job %s %s' % (source['job'], names[0])
    return _checked_bytes(path, label, source['sha256'], where)


def written_record(run):
    """The record of a .glb a tool of this server wrote itself (clothes_check, weights_check, character_rig, character_swap, hair_locks, cloth_motion_job, cord_motion, section_loft, clothes_fit, expression_morphs, or an .obj or .glb of mesh_deform, mesh_untangle and picture_fit, or anything of picture_generate), or None."""
    return next((path for path in (os.path.join(run, name) for name in ('CLOTHES.json', 'RIGGED.json', 'SWAPPED.json', 'HAIR.json', 'CLOTH_MOTION.json', 'CORDS.json', 'WEIGHTS.json', 'LOFT.json', 'FITTED.json', 'EXPRESSIONS.json', 'EDITED.json', 'GENERATED.json')) if os.path.isfile(path)), None)


def _checked_bytes(path, label, sha256, where):
    if os.path.getsize(path) > MAX_BYTES:
        raise CompareRefused(where, '%s is larger than %d bytes' % (label, MAX_BYTES))
    with open(path, 'rb') as handle:
        data = handle.read()
    if hashlib.sha256(data).hexdigest() != sha256:
        raise CompareRefused(where + '.sha256', '%s does not have that SHA-256 (it changed or the hash is wrong)' % label)
    return data, label


# ---- lenient reader --------------------------------------------------------------------------------------------

def read_skinned(data, triangles=False, most=None):
    """{'joints': {name: {'world', 'inverse_bind', 'parent'}}, 'meshes': {name: mesh}} from any triangle GLB.

    mesh: {'skinned', 'world', 'P' [xyz...], 'N', 'UV', 'influences' [[(joint name, weight)]], 'targets'
    {name: [dxyz...]}, 'ids' [(primitive, vertex)]}; with triangles also 'triangles' [a, b, c, ...] by vertex index.
    The parsed document and its binary chunk come back too, for readers of other parts (animations)."""
    if len(data) < 20 or struct.unpack_from('<I', data, 0)[0] != MAGIC or struct.unpack_from('<I', data, 4)[0] != 2:
        raise ValueError('not a glTF 2.0 binary')
    length, kind = struct.unpack_from('<II', data, 12)
    if kind != JSON_CHUNK or 20 + length > len(data):
        raise ValueError('the JSON chunk is missing')
    document = json.loads(bytes(data[20:20 + length]).decode('utf-8'))
    rest, blob = 20 + length, b''
    if rest + 8 <= len(data):
        size, kind = struct.unpack_from('<II', data, rest)
        if kind == BIN_CHUNK:
            blob = bytes(data[rest + 8:rest + 8 + size])
    nodes = document.get('nodes', [])
    parent = {}
    for index, node in enumerate(nodes):
        for child in node.get('children', []):
            if child in parent or not 0 <= child < len(nodes):
                raise ValueError('node %d is not a tree' % child)
            parent[child] = index
    worlds = {}

    def world_of(i, depth=0):
        if depth > len(nodes):
            raise ValueError('the node tree has a loop')
        if i not in worlds:
            local = compose(nodes[i])
            worlds[i] = local if i not in parent else multiply(world_of(parent[i], depth + 1), local)
        return worlds[i]
    cache, joints, skins = {}, {}, []
    for skin in document.get('skins', []):
        ids = skin['joints']
        if 'inverseBindMatrices' in skin:
            values = _accessor(document, blob, skin['inverseBindMatrices'], cache)[0]
            binds = [tuple(values[16 * k:16 * k + 16]) for k in range(len(ids))]
        else:
            binds = [IDENTITY] * len(ids)
        names = [nodes[i].get('name', 'node_%d' % i) for i in ids]
        for i, name, bind in zip(ids, names, binds):
            up = parent.get(i)
            joints.setdefault(name, {'world': world_of(i), 'inverse_bind': bind, 'node': i,
                                     'parent': nodes[up].get('name', 'node_%d' % up) if up is not None else None})
        skins.append(names)
    meshes, total = {}, 0
    for index, node in enumerate(nodes):
        if 'mesh' not in node:
            continue
        mesh = document['meshes'][node['mesh']]
        name = mesh.get('name') or node.get('name') or 'mesh_%d' % node['mesh']
        if name in meshes:
            name = '%s#%d' % (name, index)
        target_names = (mesh.get('extras') or {}).get('targetNames')
        skin_names = skins[node['skin']] if 'skin' in node and node['skin'] < len(skins) else None
        out = {'skinned': skin_names is not None, 'world': world_of(index), 'P': [], 'N': [], 'UV': [],
               'influences': [], 'targets': {}, 'ids': []}
        seen = {}
        for p, primitive in enumerate(mesh.get('primitives', [])):
            if primitive.get('mode', 4) != 4:
                continue
            attributes = primitive['attributes']
            key = attributes.get('POSITION')
            fresh = key not in seen
            if fresh:
                seen[key] = len(out['P']) // 3
            if triangles:
                own = _accessor(document, blob, primitive['indices'], cache)[0] if 'indices' in primitive \
                    else range(document['accessors'][key]['count'])
                out.setdefault('triangles', []).extend(seen[key] + i for i in own)
            if not fresh:  # primitives that share one vertex array add no vertices
                continue
            P = _accessor(document, blob, key, cache)[0]
            count = len(P) // 3
            out['P'] += P
            out['N'] += _accessor(document, blob, attributes['NORMAL'], cache)[0] if 'NORMAL' in attributes else [0.] * (3 * count)
            out['UV'] += _accessor(document, blob, attributes['TEXCOORD_0'], cache)[0] if 'TEXCOORD_0' in attributes else [0.] * (2 * count)
            if 'COLOR_0' in attributes:           # r, g, b, a; white where another primitive has none
                tint = out.setdefault('colours', [])
                tint += [1.] * (4 * (len(out['P']) // 3 - count) - len(tint)) + rgba(_accessor(document, blob, attributes['COLOR_0'], cache)[0], count)
            out['ids'] += [(p, v) for v in range(count)]
            if skin_names is not None:
                J = _accessor(document, blob, attributes['JOINTS_0'], cache)[0] if 'JOINTS_0' in attributes else [0] * (4 * count)
                W = _accessor(document, blob, attributes['WEIGHTS_0'], cache)[0] if 'WEIGHTS_0' in attributes else [0.] * (4 * count)
                if 'JOINTS_1' in attributes and 'WEIGHTS_1' in attributes:
                    J2 = _accessor(document, blob, attributes['JOINTS_1'], cache)[0]
                    W2 = _accessor(document, blob, attributes['WEIGHTS_1'], cache)[0]
                    J = [x for v in range(count) for x in J[4 * v:4 * v + 4] + J2[4 * v:4 * v + 4]]
                    W = [x for v in range(count) for x in W[4 * v:4 * v + 4] + W2[4 * v:4 * v + 4]]
                width = len(J) // count if count else 4
                for v in range(count):
                    pairs = {}
                    for j, w in zip(J[width * v:width * v + width], W[width * v:width * v + width]):
                        if w > 0:
                            if not 0 <= j < len(skin_names):
                                raise ValueError('mesh %s uses a joint that does not exist' % name)
                            pairs[skin_names[j]] = pairs.get(skin_names[j], 0.) + w
                    out['influences'].append(pairs)
            names = target_names or (primitive.get('extras') or {}).get('targetNames')
            start = len(out['P']) - 3 * count
            for t, target in enumerate(primitive.get('targets', [])):
                label = names[t] if names and t < len(names) else 'target_%d' % t
                offsets = _accessor(document, blob, target['POSITION'], cache)[0] if 'POSITION' in target else [0.] * (3 * count)
                values = out['targets'].setdefault(label, [])
                values += [0.] * (start - len(values)) + offsets
        for values in out['targets'].values():
            values += [0.] * (len(out['P']) - len(values))
        if 'colours' in out:
            out['colours'] += [1.] * (4 * (len(out['P']) // 3) - len(out['colours']))
        total += len(out['P']) // 3
        if total > (most or MAX_VERTICES):
            raise ValueError('more than %d vertices' % (most or MAX_VERTICES))
        meshes[name] = out
    return {'joints': joints, 'meshes': meshes, 'parents': parent, 'nodes': nodes, 'worlds': worlds,
            'document': document, 'blob': blob, 'cache': cache}


# ---- comparison ------------------------------------------------------------------------------------------------

def _apply(m, p):
    x, y, z = p
    return (m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13],
            m[2] * x + m[6] * y + m[10] * z + m[14])


def _skinned(mesh, joints, worlds=None):
    """Rest (or posed) skinned positions: each vertex by sum of weight x joint world x inverse bind; static meshes by
    their node world."""
    P = mesh['P']
    count = len(P) // 3
    if not mesh['skinned']:
        return [c for v in range(count) for c in _apply(mesh['world'], P[3 * v:3 * v + 3])]
    skin = {}
    out = []
    for v in range(count):
        pairs = mesh['influences'][v]
        total = sum(pairs.values()) or 1.
        acc = [0., 0., 0.]
        point = P[3 * v:3 * v + 3]
        for joint, weight in pairs.items():
            if joint not in skin:
                world = (worlds or {}).get(joint, joints[joint]['world'])
                skin[joint] = multiply(world, joints[joint]['inverse_bind'])
            q = _apply(skin[joint], point)
            acc = [a + weight / total * b for a, b in zip(acc, q)]
        out += acc
    return out


def _pairing(base, target, how, tolerance):
    """[(base vertex, target vertex)] and the number of target vertices that found no partner."""
    nb, nt = len(base['P']) // 3, len(target['P']) // 3
    if how == 'index':
        return [(v, v) for v in range(min(nb, nt))], abs(nb - nt)
    cell = tolerance * 2.
    grid = {}
    for v in range(nb):
        key = tuple(int(math.floor(c / cell)) for c in base['P'][3 * v:3 * v + 3])
        grid.setdefault(key, []).append(v)
    used, pairs, missing = set(), [], 0
    for t in range(nt):
        p = target['P'][3 * t:3 * t + 3]
        key = tuple(int(math.floor(c / cell)) for c in p)
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for b in grid.get((key[0] + dx, key[1] + dy, key[2] + dz), ()):
                        if b in used:
                            continue
                        d = math.sqrt(sum((x - y) ** 2 for x, y in zip(base['P'][3 * b:3 * b + 3], p)))
                        if d > tolerance:
                            continue
                        n = sum(abs(x - y) for x, y in zip(base['N'][3 * b:3 * b + 3], target['N'][3 * t:3 * t + 3]))
                        u = sum(abs(x - y) for x, y in zip(base['UV'][2 * b:2 * b + 2], target['UV'][2 * t:2 * t + 2]))
                        rank = (n + u, d, b)
                        if best is None or rank < best:
                            best = rank
        if best is None:
            missing += 1
        else:
            used.add(best[2])
            pairs.append((best[2], t))
    return pairs, missing


class Worst:
    """The largest difference of one quantity, where it is, and how many pairs exceed the tolerance."""

    def __init__(self, tolerance):
        self.tolerance, self.value, self.where, self.over = tolerance, 0., None, 0

    def add(self, value, where):
        if value > self.tolerance:
            self.over += 1
        if value > self.value or self.where is None:
            self.value, self.where = value, where

    def report(self):
        return {'max': round(self.value, 12), 'at': self.where, 'over_tolerance': self.over}


def _vertex(mesh_name, mesh, v, side):
    p, k = mesh['ids'][v]
    return {side: v, side + '_primitive': p, side + '_primitive_vertex': k}


def _distance(a, b, i, j, width=3):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a[width * i:width * i + width], b[width * j:width * j + width])))


def _posed(read, pose):
    """World matrices of the joints after the pose (world rotations at the heads, carried down the node tree)."""
    worlds = dict((i, m) for i, m in read['worlds'].items())
    children = {}
    for child, up in read['parents'].items():
        children.setdefault(up, []).append(child)
    by_name = dict((name, j['node']) for name, j in read['joints'].items())
    for item in pose:
        if item['bone'] not in by_name:
            raise ValueError('no joint %s' % item['bone'])
        node = by_name[item['bone']]
        head = worlds[node][12:15]
        rx, ry, rz = [math.radians(a) for a in item['rotate']]
        rot = IDENTITY
        for axis, angle in ((0, rx), (1, ry), (2, rz)):
            c, s = math.cos(angle), math.sin(angle)
            r = [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]
            a, b = [k for k in range(3) if k != axis]
            r[a][a], r[a][b], r[b][a], r[b][b] = c, -s, s, c
            if axis == 1:
                r[a][b], r[b][a] = s, -s
            step = tuple(v for col in range(3) for v in (r[0][col], r[1][col], r[2][col], 0.)) + (0., 0., 0., 1.)
            rot = multiply(step, rot)
        move = multiply(multiply((1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., head[0], head[1], head[2], 1.), rot),
                        (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., -head[0], -head[1], -head[2], 1.))
        stack = [node]
        while stack:
            i = stack.pop()
            if i in worlds:
                worlds[i] = multiply(move, worlds[i])
            stack += children.get(i, [])
    return dict((name, worlds[j['node']]) for name, j in read['joints'].items())


def compare(base, target, spec):
    """The comparison report of two read_skinned results."""
    tol = spec['tolerance']
    report = {'tolerance': tol, 'match': spec['match']}
    joints = {}
    for name in sorted(set(base['joints']) & set(target['joints']))[:MAX_LISTED]:
        a, b = base['joints'][name], target['joints'][name]
        joints[name] = {'world_max': round(max(abs(x - y) for x, y in zip(a['world'], b['world'])), 12),
                        'inverse_bind_max': round(max(abs(x - y) for x, y in zip(a['inverse_bind'], b['inverse_bind'])), 12),
                        'parent_same': a['parent'] == b['parent']}
    report['joints'] = {'compared': len(joints), 'only_in_base': sorted(set(base['joints']) - set(target['joints']))[:64],
                        'only_in_target': sorted(set(target['joints']) - set(base['joints']))[:64],
                        'parents_differ': sorted(n for n, j in joints.items() if not j['parent_same'])[:64],
                        'world_max': max([j['world_max'] for j in joints.values()] or [0.]),
                        'inverse_bind_max': max([j['inverse_bind_max'] for j in joints.values()] or [0.]),
                        'per_joint': joints}
    pairs = spec.get('meshes') or [{'base': n, 'target': n} for n in sorted(set(base['meshes']) & set(target['meshes']))]
    report['meshes_only_in_base'] = sorted(set(base['meshes']) - set(p['base'] for p in pairs))[:64]
    report['meshes_only_in_target'] = sorted(set(target['meshes']) - set(p['target'] for p in pairs))[:64]
    posed = None
    if spec.get('pose'):
        posed = (_posed(base, spec['pose']), _posed(target, spec['pose']))
    meshes, failing = [], []
    for pair in pairs:
        if pair['base'] not in base['meshes'] or pair['target'] not in target['meshes']:
            raise CompareRefused('meshes', 'mesh %s or %s is missing' % (pair['base'], pair['target']))
        a, b = base['meshes'][pair['base']], target['meshes'][pair['target']]
        matched, unmatched = _pairing(a, b, spec['match'], spec['match_tolerance'])
        where = lambda i, j: dict(_vertex(pair['base'], a, i, 'base'), **_vertex(pair['target'], b, j, 'target'))
        rest, skinned = Worst(tol), Worst(tol)
        sa, sb = _skinned(a, base['joints']), _skinned(b, target['joints'])
        for i, j in matched:
            rest.add(_distance(a['P'], b['P'], i, j), where(i, j))
            skinned.add(_distance(sa, sb, i, j), where(i, j))
        entry = {'base': pair['base'], 'target': pair['target'], 'vertices': [len(a['P']) // 3, len(b['P']) // 3],
                 'paired': len(matched), 'unpaired': unmatched, 'skinned': [a['skinned'], b['skinned']],
                 'rest_position': rest.report(), 'rest_skinned': skinned.report()}
        morphs = {}
        for name in sorted(set(a['targets']) & set(b['targets']))[:MAX_LISTED]:
            worst = Worst(tol)
            for i, j in matched:
                worst.add(_distance(a['targets'][name], b['targets'][name], i, j), where(i, j))
            morphs[name] = worst.report()
        entry['morphs'] = morphs
        entry['morphs_only_in_base'] = sorted(set(a['targets']) - set(b['targets']))[:64]
        entry['morphs_only_in_target'] = sorted(set(b['targets']) - set(a['targets']))[:64]
        if a['skinned'] and b['skinned']:
            bones = {}
            for i, j in matched:
                wa, wb = a['influences'][i], b['influences'][j]
                ta, tb = sum(wa.values()) or 1., sum(wb.values()) or 1.
                for joint in set(wa) | set(wb):
                    if joint not in bones:
                        if len(bones) >= MAX_LISTED:
                            continue
                        bones[joint] = Worst(tol)
                    bones[joint].add(abs(wa.get(joint, 0.) / ta - wb.get(joint, 0.) / tb), where(i, j))
            entry['weights'] = dict((k, v.report()) for k, v in sorted(bones.items()))
            entry['weights_max'] = max([v.value for v in bones.values()] or [0.])
        if posed is not None:
            pa, pb = _skinned(a, base['joints'], posed[0]), _skinned(b, target['joints'], posed[1])
            worst = Worst(tol)
            for i, j in matched:
                worst.add(_distance(pa, pb, i, j), where(i, j))
            entry['posed_skinned'] = worst.report()
        values = [entry['rest_position']['over_tolerance'], entry['rest_skinned']['over_tolerance']] + \
            [m['over_tolerance'] for m in morphs.values()] + [w['over_tolerance'] for w in (entry.get('weights') or {}).values()] + \
            [entry.get('posed_skinned', {}).get('over_tolerance', 0)]
        entry['within_tolerance'] = not any(values) and not unmatched and not entry['morphs_only_in_base'] \
            and not entry['morphs_only_in_target']
        if not entry['within_tolerance']:
            failing.append(pair['base'])
        meshes.append(entry)
    report['meshes'] = meshes
    report['within_tolerance'] = not failing and report['joints']['world_max'] <= tol \
        and report['joints']['inverse_bind_max'] <= tol and not report['meshes_only_in_base'] \
        and not report['meshes_only_in_target'] and not report['joints']['only_in_base'] \
        and not report['joints']['only_in_target']
    report['meshes_over_tolerance'] = failing
    if spec.get('pose'):
        report['pose'] = spec['pose']
    report['note'] = ('Weights are compared as shares of each vertex total by joint name; rest_skinned applies the '
                      'joint worlds and inverse binds, so a file with other joint axes but the same skinning reads the '
                      'same. at gives the vertex index in each file and its primitive and vertex in that primitive.')
    return report


def run(args, runs, import_folder=None):
    """The compare_skinned reply (CompareRefused for a request or source refusal)."""
    spec = validate(args)
    reads = []
    for side in ('base', 'target'):
        data, label = source_bytes(spec[side], side, runs, import_folder)
        try:
            reads.append((read_skinned(data), label, hashlib.sha256(data).hexdigest()))
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise CompareRefused(side, '%s cannot be read as a GLB: %s' % (label, error))
    try:
        report = compare(reads[0][0], reads[1][0], spec)
    except CompareRefused:
        raise
    except ValueError as error:
        raise CompareRefused('pose', str(error))
    report.update(base={'source': reads[0][1], 'sha256': reads[0][2]}, target={'source': reads[1][1], 'sha256': reads[1][2]},
                  started_houdini=False)
    return report
