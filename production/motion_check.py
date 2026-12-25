"""motion_check: does a moving skin stay on the ground and keep its faces the right way round?  No Houdini.

A skinned .glb is posed at each time of a motion (an animation of a .glb, or joint matrices sampled elsewhere,
from a .json of the import folder or inline) and measured:
  - ground: for each named vertex set, the height of its lowest vertex above the ground (negative: below it),
  - faces: for each named face set, the faces that turned over against the way their joints carry them, edges that
    folded past 90 degrees, and faces without area,
  - rotations: the determinant of each joint's 3x3 (1 for a rotation, below 0 when mirrored) and how far its axes are
    from unit length and right angles.
Every time gets a row, and the summary names the worst time with the vertex, face or joint.  Skinning is linear blend
(weights as shares x joint world x inverse bind); morph targets are not applied.
Python 3 (parent).
"""
import bisect
import hashlib
import json
import math
import re
import struct

import compare_skinned as cs
from compare_skinned import CompareRefused, multiply
from glb_io import _accessor, compose

MAX_FRAMES = 240
MAX_SETS = 8
MAX_RANGES = 64
MAX_JOINTS = 1024
MAX_WORK = 2000000  # (vertices + faces) x times
MAX_MOTION_BYTES = 64 * 1024 * 1024
MOTION_FILE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,90}\.json\Z', re.IGNORECASE)
LABEL = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9 _.-]{0,47}\Z')
SET_KEYS = {'name', 'mesh', 'joints', 'min_weight', 'vertices', 'box'}


# ---- request ---------------------------------------------------------------------------------------------------

def _set(item, where, extra=()):
    allowed = SET_KEYS | set(extra)
    if not isinstance(item, dict) or set(item) - allowed or not {'name', 'mesh'} <= set(item):
        raise CompareRefused(where, 'needs name and mesh, and optional ' + ', '.join(sorted(allowed - {'name', 'mesh'})))
    if not isinstance(item['name'], str) or not LABEL.match(item['name']):
        raise CompareRefused(where + '.name', 'needs 1 to 48 letters, digits, spaces or _.-')
    if not isinstance(item['mesh'], str) or not cs.MESH_NAME.match(item['mesh']):
        raise CompareRefused(where + '.mesh', 'needs the name of a skinned mesh of the file')
    out = {'name': item['name'], 'mesh': item['mesh'],
           'min_weight': cs._number(item.get('min_weight'), 1e-6, 1., .5, where + '.min_weight')}
    if 'joints' in item:
        joints = item['joints']
        if not isinstance(joints, list) or not 1 <= len(joints) <= 64 or not all(isinstance(j, str) and cs.MESH_NAME.match(j) for j in joints):
            raise CompareRefused(where + '.joints', 'needs 1 to 64 joint names')
        out['joints'] = list(joints)
    if 'vertices' in item:
        ranges = item['vertices']
        if not isinstance(ranges, list) or not 1 <= len(ranges) <= MAX_RANGES or not all(
                isinstance(r, list) and len(r) == 2 and all(type(v) is int for v in r) and 0 <= r[0] <= r[1] for r in ranges):
            raise CompareRefused(where + '.vertices', 'needs 1 to %d ranges [first, last] of vertex indices' % MAX_RANGES)
        out['vertices'] = [list(r) for r in ranges]
    if 'box' in item:
        box = item['box']
        if not isinstance(box, dict) or set(box) != {'min', 'max'} or not all(_vector(box[k]) for k in box) \
                or not all(a <= b for a, b in zip(box['min'], box['max'])):
            raise CompareRefused(where + '.box', 'needs {"min": [x, y, z], "max": [x, y, z]} around the rest positions')
        out['box'] = box
    if 'height' in extra:
        out['height'] = cs._number(item.get('height'), -1e4, 1e4, 0., where + '.height')
    return out


def _vector(value):
    return isinstance(value, list) and len(value) == 3 and all(type(v) in (int, float) and math.isfinite(v) for v in value)


def _motion(value):
    if value is None:
        return {'kind': 'glb', 'animation': None}
    if not isinstance(value, dict):
        raise CompareRefused('motion', 'needs an object')
    if set(value) <= {'animation', 'from'}:
        name = value.get('animation')
        if name is not None and (not isinstance(name, str) or not cs.MESH_NAME.match(name)):
            raise CompareRefused('motion.animation', 'needs the name of an animation of the .glb')
        out = {'kind': 'glb', 'animation': name}
        if 'from' in value:
            out['from'] = cs._source(value['from'], 'motion.from')
        return out
    out = {'space': value.get('space', 'world'), 'order': value.get('matrix_order', 'column_major')}
    if out['space'] not in ('world', 'local'):
        raise CompareRefused('motion.space', 'needs "world" (joint to scene) or "local" (joint to its parent node)')
    if out['order'] not in ('column_major', 'row_major'):
        raise CompareRefused('motion.matrix_order', 'needs "column_major" (glTF: translation in values 12 to 14) or '
                                                    '"row_major" (translation in values 3, 7, 11)')
    rest = set(value) - {'space', 'matrix_order'}
    if rest == {'file', 'sha256'}:
        if not isinstance(value['file'], str) or not MOTION_FILE.match(value['file']) or '..' in value['file']:
            raise CompareRefused('motion.file', 'needs the name of a .json in the import folder')
        if not isinstance(value['sha256'], str) or not cs.HEX.match(value['sha256']):
            raise CompareRefused('motion.sha256', 'needs 64 lowercase hex digits (list_import_files)')
        out.update(kind='file', source={'file': value['file'], 'sha256': value['sha256']})
        return out
    if rest == {'joints', 'times', 'matrices'}:
        out.update(kind='inline', data=dict((k, value[k]) for k in rest))
        return out
    raise CompareRefused('motion', 'takes {"animation", "from"} (an animation of a .glb), {"file", "sha256"} (a .json with joints, '
                                   'times and matrices) or {"joints", "times", "matrices"}; the last two also space and matrix_order')


def validate(args):
    keys = {'skin', 'motion', 'fps', 'range', 'ground', 'faces', 'ground_tolerance', 'area_tolerance', 'rotation_tolerance'}
    if type(args) is not dict or set(args) - keys or 'skin' not in args:
        raise CompareRefused('', 'motion_check takes skin and optional ' + ', '.join(sorted(keys - {'skin'})))
    spec = {'skin': cs._source(args['skin'], 'skin'), 'motion': _motion(args.get('motion')),
            'fps': cs._number(args.get('fps'), .1, 240., 24., 'fps'),
            'ground_tolerance': cs._number(args.get('ground_tolerance'), 0., 1., .002, 'ground_tolerance'),
            'area_tolerance': cs._number(args.get('area_tolerance'), 0., 1., 1e-12, 'area_tolerance'),
            'rotation_tolerance': cs._number(args.get('rotation_tolerance'), 1e-9, 1., 1e-3, 'rotation_tolerance')}
    span = args.get('range')
    if span is not None:
        if not isinstance(span, list) or len(span) != 2 or not all(type(v) in (int, float) and math.isfinite(v) for v in span) \
                or span[0] > span[1]:
            raise CompareRefused('range', 'needs [first, last] seconds')
        spec['range'] = [float(v) for v in span]
    for key, extra in (('ground', ('height',)), ('faces', ())):
        items = args.get(key, [])
        if not isinstance(items, list) or len(items) > MAX_SETS:
            raise CompareRefused(key, 'needs at most %d entries' % MAX_SETS)
        spec[key] = [_set(item, '%s[%d]' % (key, k), extra) for k, item in enumerate(items)]
        names = [item['name'] for item in spec[key]]
        if len(set(names)) != len(names):
            raise CompareRefused(key, 'each entry needs its own name')
    return spec


def tool_schema():
    source = cs.tool_schema()['properties']['base']
    name = {'type': 'string', 'maxLength': 128}
    number = {'type': 'number'}
    vector = {'type': 'array', 'items': number, 'minItems': 3, 'maxItems': 3}
    vertices = {
        'name': {'type': 'string', 'pattern': LABEL.pattern}, 'mesh': name,
        'joints': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 64,
                   'description': 'only vertices whose weights on these joints add up to min_weight or more'},
        'min_weight': {'type': 'number', 'minimum': 1e-6, 'maximum': 1, 'default': .5},
        'vertices': {'type': 'array', 'minItems': 1, 'maxItems': MAX_RANGES,
                     'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2},
                     'description': 'only these vertex index ranges [first, last]'},
        'box': {'type': 'object', 'additionalProperties': False, 'required': ['min', 'max'], 'properties': {'min': vector, 'max': vector},
                'description': 'only vertices whose rest position lies in this box (metres)'}}
    item = lambda props: {'type': 'object', 'additionalProperties': False, 'required': ['name', 'mesh'], 'properties': props}
    return {'type': 'object', 'required': ['skin'], 'additionalProperties': False, 'properties': {
        'skin': source,
        'motion': {'type': 'object', 'additionalProperties': False, 'properties': {
            'animation': dict(name, description='animation name; default: the first one'), 'from': source,
            'file': {'type': 'string', 'maxLength': 96}, 'sha256': {'type': 'string', 'pattern': cs.HEX.pattern},
            'joints': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': MAX_JOINTS},
            'times': {'type': 'array', 'items': number, 'minItems': 1, 'maxItems': MAX_FRAMES},
            'matrices': {'type': 'array', 'description': 'per time, per joint, 16 numbers (nested or flat)'},
            'space': {'type': 'string', 'enum': ['world', 'local'], 'default': 'world'},
            'matrix_order': {'type': 'string', 'enum': ['column_major', 'row_major'], 'default': 'column_major'}},
            'description': 'left out: the first animation of skin. {"animation", "from"}: an animation of skin or of another '
                           '.glb with the same joint names. {"file", "sha256"}: a .json of the import folder holding '
                           '{"joints": names, "times": seconds, "matrices": [time][joint][16]}. Or those three keys inline'},
        'fps': {'type': 'number', 'minimum': .1, 'maximum': 240, 'default': 24, 'description': 'sampling of a .glb animation'},
        'range': {'type': 'array', 'items': number, 'minItems': 2, 'maxItems': 2, 'description': 'only these seconds [first, last]'},
        'ground': {'type': 'array', 'maxItems': MAX_SETS, 'items': item(dict(vertices, height=dict(number, default=0))),
                   'description': 'vertex sets that should meet the ground, e.g. one per foot; height is the ground height (Y)'},
        'faces': {'type': 'array', 'maxItems': MAX_SETS, 'items': item(vertices),
                  'description': 'face sets to watch, e.g. a shoulder: triangles whose three vertices are in the set'},
        'ground_tolerance': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': .002},
        'area_tolerance': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 1e-12, 'description': 'square metres'},
        'rotation_tolerance': {'type': 'number', 'minimum': 1e-9, 'maximum': 1, 'default': .001}}}


# ---- motion ----------------------------------------------------------------------------------------------------

def _flat(value, out, depth=0):
    if depth > 4:
        raise ValueError
    for v in value:
        if isinstance(v, list):
            _flat(v, out, depth + 1)
        elif type(v) in (int, float) and math.isfinite(v):
            out.append(float(v))
        else:
            raise ValueError
    return out


def _sampled(data, spec, read):
    """(times, [{joint: world}]) from given matrices."""
    motion = spec['motion']
    if not isinstance(data, dict) or not {'joints', 'times', 'matrices'} <= set(data):
        raise CompareRefused('motion', 'the motion needs joints, times and matrices')
    joints, times, matrices = data['joints'], data['times'], data['matrices']
    if not isinstance(joints, list) or not 1 <= len(joints) <= MAX_JOINTS or not all(isinstance(j, str) for j in joints) \
            or len(set(joints)) != len(joints):
        raise CompareRefused('motion.joints', 'needs 1 to %d different joint names' % MAX_JOINTS)
    if not isinstance(times, list) or not times or not all(type(t) in (int, float) and math.isfinite(t) for t in times) \
            or any(b <= a for a, b in zip(times, times[1:])):
        raise CompareRefused('motion.times', 'needs rising seconds')
    if not isinstance(matrices, list) or len(matrices) != len(times):
        raise CompareRefused('motion.matrices', 'needs one entry per time (%d)' % len(times))
    known = [j for j in joints if j in read['joints']]
    if not known:
        raise CompareRefused('motion.joints', 'none of these joints is in the skin')
    keep = [k for k, t in enumerate(times) if 'range' not in spec or spec['range'][0] <= t <= spec['range'][1]]
    _frames_fit(len(keep))
    frames = []
    for k in keep:
        where = 'motion.matrices[%d]' % k
        try:
            flat = _flat(matrices[k], [])
        except (ValueError, TypeError):
            raise CompareRefused(where, 'needs finite numbers')
        if len(flat) != 16 * len(joints):
            raise CompareRefused(where, 'has %d numbers, not 16 for each of %d joints' % (len(flat), len(joints)))
        given = {}
        for n, joint in enumerate(joints):
            m = flat[16 * n:16 * n + 16]
            if motion['order'] == 'row_major':
                m = [m[4 * r + c] for c in range(4) for r in range(4)]
            if max(abs(m[3]), abs(m[7]), abs(m[11]), abs(m[15] - 1.)) > 1e-5:
                other = 'row_major' if motion['order'] == 'column_major' else 'column_major'
                raise CompareRefused('motion.matrix_order', 'joint %s at time %g is not an affine matrix read as %s; try %s'
                                     % (joint, times[k], motion['order'], other))
            given[joint] = tuple(m)
        frames.append(given if motion['space'] == 'world' else
                      _worlds(read, dict((read['joints'][j]['node'], m) for j, m in given.items() if j in read['joints'])))
    return [float(times[k]) for k in keep], frames


def _worlds(read, local):
    """{joint: world} with some nodes at another local matrix, the others at rest."""
    worlds = {}

    def world(i):
        if i not in worlds:
            own = local[i] if i in local else compose(read['nodes'][i])
            up = read['parents'].get(i)
            worlds[i] = own if up is None else multiply(world(up), own)
        return worlds[i]
    return dict((name, world(joint['node'])) for name, joint in read['joints'].items())


def _frames_fit(count):
    if not 1 <= count <= MAX_FRAMES:
        raise CompareRefused('range', '%d times are asked for; 1 to %d fit one call (use range, a lower fps or fewer times)'
                             % (count, MAX_FRAMES))


def _key(times, values, width, how, t, turn):
    """The animated value at t (LINEAR, STEP or CUBICSPLINE), clamped to the first and last key."""
    cubic = how == 'CUBICSPLINE'
    at = lambda k, part=0: values[width * (3 * k + part) if cubic else width * k:][:width]
    value = 1 if cubic else 0
    if t <= times[0]:
        return at(0, value)
    if t >= times[-1]:
        return at(len(times) - 1, value)
    k = bisect.bisect_right(times, t) - 1
    span = times[k + 1] - times[k]
    s = (t - times[k]) / span
    if how == 'STEP':
        return at(k)
    a, b = at(k, value), at(k + 1, value)
    if cubic:
        out, into = at(k, 2), at(k + 1, 0)
        result = [(2 * s ** 3 - 3 * s ** 2 + 1) * p + span * (s ** 3 - 2 * s ** 2 + s) * m + (3 * s ** 2 - 2 * s ** 3) * q
                  + span * (s ** 3 - s ** 2) * n for p, m, q, n in zip(a, out, b, into)]
    elif not turn:
        return [p + s * (q - p) for p, q in zip(a, b)]
    else:
        dot = sum(p * q for p, q in zip(a, b))
        if dot < 0:
            b, dot = [-q for q in b], -dot
        angle = math.acos(min(1., dot))
        u, v = (1. - s, s) if angle < 1e-4 else (math.sin((1. - s) * angle) / math.sin(angle), math.sin(s * angle) / math.sin(angle))
        result = [u * p + v * q for p, q in zip(a, b)]
    if turn:
        size = math.sqrt(sum(v * v for v in result)) or 1.
        result = [v / size for v in result]
    return result


def _animated(source, spec, read):
    """(times, [{joint: world}], name) from an animation of source, a read_skinned result."""
    animations = source['document'].get('animations') or []
    names = [a.get('name', 'animation_%d' % k) for k, a in enumerate(animations)]
    wanted = spec['motion']['animation']
    if not animations or (wanted is not None and wanted not in names):
        raise CompareRefused('motion.animation', 'the .glb has no animation%s; it has: %s'
                             % (' ' + wanted if wanted else '', ', '.join(names[:16]) or 'none'))
    index = names.index(wanted) if wanted is not None else 0
    animation = animations[index]
    node_name = dict((joint['node'], name) for name, joint in source['joints'].items())
    channels, first, last = [], math.inf, -math.inf
    for channel in animation.get('channels', []):
        path, node = channel['target'].get('path'), channel['target'].get('node')
        if path not in ('translation', 'rotation', 'scale') or node is None:
            continue
        if source is not read:  # carried over by joint name
            if node_name.get(node) not in read['joints']:
                continue
            node = read['joints'][node_name[node]]['node']
        sampler = animation['samplers'][channel['sampler']]
        times = _accessor(source['document'], source['blob'], sampler['input'], source['cache'])[0]
        values = _accessor(source['document'], source['blob'], sampler['output'], source['cache'])[0]
        width, how = 4 if path == 'rotation' else 3, sampler.get('interpolation', 'LINEAR')
        if how not in ('LINEAR', 'STEP', 'CUBICSPLINE') or not times or len(values) != len(times) * width * (3 if how == 'CUBICSPLINE' else 1):
            raise CompareRefused('motion.animation', 'animation %s has a sampler that cannot be read' % names[index])
        first, last = min(first, times[0]), max(last, times[-1])
        channels.append((node, path, times, values, width, how))
    if not channels:
        raise CompareRefused('motion.animation', 'animation %s moves no joint of the skin' % names[index])
    lo, hi = spec.get('range', [first, last])
    lo, hi = max(lo, first), min(hi, last)
    count = int(math.floor((hi - lo) * spec['fps'] + 1e-6)) + 1 if hi >= lo else 0
    _frames_fit(count)
    times, frames = [lo + k / spec['fps'] for k in range(count)], []
    for t in times:
        moved = {}
        for node, path, keys, values, width, how in channels:
            if node not in moved:
                moved[node] = dict(read['nodes'][node])
                if 'matrix' in moved[node]:
                    raise CompareRefused('motion.animation', 'an animated joint of the skin is stored as a matrix, not as '
                                                             'translation, rotation and scale')
            moved[node][path] = _key(keys, values, width, how, t, path == 'rotation')
        frames.append(_worlds(read, dict((node, compose(value)) for node, value in moved.items())))
    return times, frames, names[index]


# ---- measuring -------------------------------------------------------------------------------------------------

def _chosen(item, where, read):
    """Sorted vertex indices of a set."""
    mesh = read['meshes'].get(item['mesh'])
    if mesh is None or not mesh['skinned']:
        raise CompareRefused(where + '.mesh', 'the skin has no skinned mesh %s; it has: %s' % (
            item['mesh'], ', '.join(sorted(n for n, m in read['meshes'].items() if m['skinned'])[:16]) or 'none'))
    count = len(mesh['P']) // 3
    for joint in item.get('joints', []):
        if joint not in read['joints']:
            raise CompareRefused(where + '.joints', 'the skin has no joint %s' % joint)
    chosen = range(count)
    if 'vertices' in item:
        if max(r[1] for r in item['vertices']) >= count:
            raise CompareRefused(where + '.vertices', 'mesh %s has %d vertices' % (item['mesh'], count))
        chosen = sorted(set(v for r in item['vertices'] for v in range(r[0], r[1] + 1)))
    if 'joints' in item:
        joints = set(item['joints'])

        def share(v):
            pairs = mesh['influences'][v]
            return sum(w for j, w in pairs.items() if j in joints) / (sum(pairs.values()) or 1.)
        chosen = [v for v in chosen if share(v) >= item['min_weight'] - 1e-9]
    if 'box' in item:
        lo, hi = item['box']['min'], item['box']['max']
        chosen = [v for v in chosen if all(a <= p <= b for a, p, b in zip(lo, mesh['P'][3 * v:3 * v + 3], hi))]
    if not chosen:
        raise CompareRefused(where, 'no vertex of mesh %s is in this set' % item['mesh'])
    return list(chosen)


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(v):
    size = math.sqrt(_dot(v, v))
    return (v[0] / size, v[1] / size, v[2] / size) if size > 0 else None


class _Faces:
    """One face set: its triangles, the edges two of them share, and what they were at rest."""

    def __init__(self, item, where, read, area_tolerance):
        self.name, self.mesh = item['name'], item['mesh']
        mesh = read['meshes'][item['mesh']]
        inside = set(_chosen(item, where, read))
        flat = mesh.get('triangles', [])
        rest = cs._skinned(mesh, read['joints'])
        point = lambda v: tuple(rest[3 * v:3 * v + 3])
        self.triangles, self.empty_at_rest, edges, self.index = [], 0, {}, []
        for f in range(len(flat) // 3):
            a, b, c = flat[3 * f:3 * f + 3]
            if not (a in inside and b in inside and c in inside):
                continue
            u, v = _sub(point(b), point(a)), _sub(point(c), point(a))
            normal = _cross(u, v)
            if math.sqrt(_dot(normal, normal)) / 2. <= area_tolerance:
                self.empty_at_rest += 1
                continue
            k = len(self.triangles)
            self.triangles.append((a, b, c, u, v))
            self.index.append(f)
            keys = [tuple(round(x, 6) for x in point(n)) for n in (a, b, c)]
            for p, q in ((0, 1), (1, 2), (2, 0)):
                edges.setdefault(tuple(sorted((keys[p], keys[q]))), []).append((k, _unit(normal)))
        if not self.triangles:
            raise CompareRefused(where, 'no face of mesh %s with area at rest has its three vertices in this set' % item['mesh'])
        self.edges = [(two[0][0], two[1][0]) for two in edges.values() if len(two) == 2 and _dot(two[0][1], two[1][1]) >= 0.]
        self.vertices = sorted(set(v for t in self.triangles for v in t[:3]))
        self.worst = {'turned': (2., None), 'edge': (2., None), 'area': (math.inf, None)}
        self.totals = [0, 0, 0]

    def measure(self, time, posed, turns, area_tolerance):
        normals, turned, lowest, empty, smallest = [], 0, (2., None), 0, (math.inf, None)
        for k, (a, b, c, u, v) in enumerate(self.triangles):
            normal = _cross(_sub(posed[b], posed[a]), _sub(posed[c], posed[a]))
            area = math.sqrt(_dot(normal, normal)) / 2.
            if area < smallest[0]:
                smallest = (area, self.index[k])
            if area <= area_tolerance:
                empty += 1
                normals.append(None)
                continue
            unit = _unit(normal)
            normals.append(unit)
            m = [x + y + z for x, y, z in zip(turns[a], turns[b], turns[c])]
            carry = lambda e: (m[0] * e[0] + m[3] * e[1] + m[6] * e[2], m[1] * e[0] + m[4] * e[1] + m[7] * e[2],
                               m[2] * e[0] + m[5] * e[1] + m[8] * e[2])
            expected = _unit(_cross(carry(u), carry(v)))
            dot = _dot(unit, expected) if expected else 1.
            turned += dot < 0.
            if dot < lowest[0]:
                lowest = (dot, self.index[k])
        folded, sharpest = 0, (2., None)
        for p, q in self.edges:
            if normals[p] is not None and normals[q] is not None:
                dot = _dot(normals[p], normals[q])
                folded += dot < 0.
                if dot < sharpest[0]:
                    sharpest = (dot, [self.index[p], self.index[q]])
        for key, (value, at) in (('turned', lowest), ('edge', sharpest), ('area', smallest)):
            if value < self.worst[key][0]:
                self.worst[key] = (value, {'time': round(time, 6), 'face' if key != 'edge' else 'faces': at})
        for n, count in enumerate((turned, folded, empty)):
            self.totals[n] += count > 0
        shown = lambda pair: round(pair[0], 6) if pair[1] is not None else None
        return {'turned_over': turned, 'lowest_dot': shown(lowest), 'folded_edges': folded, 'lowest_edge_dot': shown(sharpest),
                'zero_area': empty}

    def summary(self):
        shown = lambda key, digits=6: dict(self.worst[key][1], value=round(self.worst[key][0], digits)) if self.worst[key][1] else None
        return {'name': self.name, 'mesh': self.mesh, 'faces': len(self.triangles), 'shared_edges': len(self.edges),
                'zero_area_at_rest': self.empty_at_rest, 'times_with_turned_over_faces': self.totals[0],
                'times_with_folded_edges': self.totals[1], 'times_with_zero_area': self.totals[2],
                'lowest_dot': shown('turned'), 'lowest_edge_dot': shown('edge'), 'smallest_area': shown('area', 15)}


def _rotation(m):
    """(determinant, largest departure of the axes from unit length and right angles)."""
    axes = (m[0:3], m[4:7], m[8:11])
    off = max(abs(_dot(axes[i], axes[j]) - (i == j)) for i in range(3) for j in range(i, 3))
    return _dot(axes[0], _cross(axes[1], axes[2])), off


def measure(read, times, frames, spec):
    ground = []
    for k, item in enumerate(spec['ground']):
        ground.append((item, _chosen(item, 'ground[%d]' % k, read)))
    faces = [_Faces(item, 'faces[%d]' % k, read, spec['area_tolerance']) for k, item in enumerate(spec['faces'])]
    use = {}  # mesh -> {vertex: needs its blended 3x3}
    for item, chosen in ground:
        for v in chosen:
            use.setdefault(item['mesh'], {}).setdefault(v, False)
    for group in faces:
        for v in group.vertices:
            use.setdefault(group.mesh, {})[v] = True
    work = (sum(len(v) for v in use.values()) + sum(len(f.triangles) for f in faces)) * len(times)
    if work > MAX_WORK:
        raise CompareRefused('', '%d vertices and faces x times are more than %d: choose smaller sets (joints, vertices, box), '
                                 'a shorter range or a lower fps' % (work, MAX_WORK))
    bindings, needed = {}, set()
    for mesh, chosen in use.items():
        data = read['meshes'][mesh]
        rows = []
        for v, turn in sorted(chosen.items()):
            pairs = data['influences'][v]
            total = sum(pairs.values())
            if not total:
                raise CompareRefused('skin', 'vertex %d of mesh %s has no weights' % (v, mesh))
            needed.update(pairs)
            rows.append((v, turn, tuple(data['P'][3 * v:3 * v + 3]), [(j, w / total) for j, w in pairs.items()]))
        bindings[mesh] = rows
    missing = sorted(needed - set(frames[0]))
    if missing:
        raise CompareRefused('motion.joints', 'the motion lacks joints these sets follow: ' + ', '.join(missing[:16]))
    judged = sorted(needed or set(frames[0]) & set(read['joints']))
    rows, deepest, highest = [], {}, {}
    determinant, skewed = {'lowest': (math.inf, None), 'highest': (-math.inf, None)}, (-1., None)
    mirrored, uneven = set(), set()
    for time, worlds in zip(times, frames):
        skin = dict((j, multiply(worlds[j], read['joints'][j]['inverse_bind'])) for j in needed)
        posed, turns = {}, {}
        for mesh, bound in bindings.items():
            spots, carried = posed.setdefault(mesh, {}), turns.setdefault(mesh, {})
            for v, turn, (x, y, z), pairs in bound:
                m = skin[pairs[0][0]]
                if len(pairs) > 1:
                    m = [sum(w * skin[j][c] for j, w in pairs) for c in range(15)]
                spots[v] = (m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13],
                            m[2] * x + m[6] * y + m[10] * z + m[14])
                if turn:
                    carried[v] = (m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10])
        row = {'time': round(time, 6)}
        if ground:
            row['ground'] = {}
            for item, chosen in ground:
                spots = posed[item['mesh']]
                low = min(chosen, key=lambda v: spots[v][1])
                residual = spots[low][1] - item['height']
                row['ground'][item['name']] = round(residual, 6)
                at = {'value': round(residual, 9), 'time': round(time, 6), 'vertex': low}
                if item['name'] not in deepest or residual < deepest[item['name']]['value']:
                    deepest[item['name']] = at
                if item['name'] not in highest or residual > highest[item['name']]['value']:
                    highest[item['name']] = at
            row['support'] = min(row['ground'].values())
        if faces:
            row['faces'] = dict((f.name, f.measure(time, posed[f.mesh], turns[f.mesh], spec['area_tolerance'])) for f in faces)
        lo, hi = (math.inf, None), (-math.inf, None)
        for joint in judged:
            det, off = _rotation(worlds[joint])
            lo, hi = min(lo, (det, joint)), max(hi, (det, joint))
            if det <= 0:
                mirrored.add(joint)
            if off > spec['rotation_tolerance']:
                uneven.add(joint)
            if off > skewed[0]:
                skewed = (off, {'time': round(time, 6), 'joint': joint})
        row['determinant'] = [round(lo[0], 6), round(hi[0], 6)]
        if lo[0] < determinant['lowest'][0]:
            determinant['lowest'] = (lo[0], {'time': round(time, 6), 'joint': lo[1]})
        if hi[0] > determinant['highest'][0]:
            determinant['highest'] = (hi[0], {'time': round(time, 6), 'joint': hi[1]})
        rows.append(row)
    tolerance = spec['ground_tolerance']
    findings = []
    summary = {'rotations': {'joints': len(judged), 'mirrored_joints': sorted(mirrored)[:64], 'scaled_or_sheared_joints': sorted(uneven)[:64],
                             'lowest_determinant': dict(determinant['lowest'][1], value=round(determinant['lowest'][0], 9)),
                             'highest_determinant': dict(determinant['highest'][1], value=round(determinant['highest'][0], 9)),
                             'largest_axis_error': dict(skewed[1], value=round(skewed[0], 9))}}
    if ground:
        below = [r['time'] for r in rows if r['support'] < -tolerance]
        above = [r['time'] for r in rows if r['support'] > tolerance]
        summary['ground'] = {'sets': [{'name': item['name'], 'mesh': item['mesh'], 'vertices': len(chosen), 'height': item['height'],
                                       'lowest': deepest[item['name']], 'highest': highest[item['name']],
                                       'times_in_contact': sum(abs(r['ground'][item['name']]) <= tolerance for r in rows)}
                                      for item, chosen in ground],
                             'times_below_ground': len(below), 'times_all_sets_above_ground': len(above)}
        findings += ['below_ground'] * bool(below) + ['all_sets_above_ground'] * bool(above)
    if faces:
        summary['faces'] = [f.summary() for f in faces]
        for n, code in enumerate(('faces_turned_over', 'edges_folded', 'zero_area_faces')):
            findings += [code] * any(f.totals[n] for f in faces)
    findings += ['mirrored_joints'] * bool(mirrored) + ['scaled_or_sheared_joints'] * bool(uneven)
    return {'findings': findings, 'summary': summary, 'times': rows}


def run(args, runs, import_folder=None):
    """The motion_check reply (CompareRefused for a request or source refusal)."""
    spec = validate(args)

    def load(source, where, triangles):
        data, label = cs.source_bytes(source, where, runs, import_folder)
        try:
            return cs.read_skinned(data, triangles), {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
    read, skin = load(spec['skin'], 'skin', True)
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    motion = spec['motion']
    if motion['kind'] == 'glb':
        source, came = (read, skin) if 'from' not in motion else load(motion['from'], 'motion.from', False)
        try:
            times, frames, name = _animated(source, spec, read)
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise CompareRefused('motion.animation', 'the animation cannot be read: %s' % error)
        came = dict(came, animation=name, fps=spec['fps'])
    else:
        data, came = motion.get('data'), {'source': 'inline'}
        if motion['kind'] == 'file':
            raw, label = cs.source_bytes(motion['source'], 'motion', runs, import_folder)
            if len(raw) > MAX_MOTION_BYTES:
                raise CompareRefused('motion.file', 'is larger than %d bytes' % MAX_MOTION_BYTES)
            try:
                data = json.loads(raw.decode('utf-8'))
            except (ValueError, RecursionError):
                raise CompareRefused('motion.file', '%s is not JSON text' % label)
            came = {'source': label, 'sha256': motion['source']['sha256']}
        times, frames = _sampled(data, spec, read)
        came.update(space=motion['space'], matrix_order=motion['order'])
    report = measure(read, times, frames, spec)
    report.update(skin=skin, motion=dict(came, times=len(times), first=round(times[0], 6), last=round(times[-1], 6)),
                  tolerances={'ground': spec['ground_tolerance'], 'area': spec['area_tolerance'], 'rotation': spec['rotation_tolerance']},
                  started_houdini=False,
                  note='Metres and seconds, Y up. ground: height of the lowest vertex of the set above its ground height, negative '
                       'below it; support is the lowest set. lowest_dot: posed face normal against the normal its joints carry it '
                       'to (below 0: turned over); lowest_edge_dot: normals of two faces that share an edge and were within 90 '
                       'degrees at rest. face counts triangles of the mesh in file order. Morph targets are not applied.')
    return report
