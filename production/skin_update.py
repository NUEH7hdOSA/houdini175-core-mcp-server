"""skin_update: change only what moves a finished, skinned .glb (weights, places of joints) and refuse the file when anything else changed.  No Houdini.

Weights come from a list or from another version of the file (edited elsewhere: only its weights are taken over).  Joints get a new place
at rest; their inverse binds are made to fit, so the shape at rest stays.  Translation keys of animations move along.  The written file is
read back and compared with the old one array by array: a change outside the request, or a point that moved at rest, and it is not kept.
Python 3 (parent).
"""
import hashlib
import json
import math
import re
import struct

import array_changes as ac
import clothes_check as cc
import compare_skinned as cs
from compare_skinned import CompareRefused
from glb_io import BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, _accessor, _pack, compose, inverse, multiply

KEYS = {'skin', 'weights', 'joints', 'name', 'rest_tolerance'}
MAX_ENTRIES, MAX_ROWS, MAX_JOINTS = 64, 4096, 256
SAME_PLACE = 1e-5       # metres between points of two versions of a mesh
NOISE = 1e-9
WEIGHT_NOISE = 1e-6


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    source = cc.tool_schema()['properties']['skin']
    name = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    ranges = {'type': 'array', 'minItems': 1, 'maxItems': 2000, 'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}}
    return {'type': 'object', 'required': ['skin'], 'additionalProperties': False, 'properties': {
        'skin': source,
        'weights': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ENTRIES, 'description': 'one entry per mesh, with rows or from', 'items': {
            'type': 'object', 'required': ['mesh'], 'additionalProperties': False, 'properties': {
                'mesh': name,
                'rows': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ROWS, 'items': {'type': 'array', 'minItems': 2, 'maxItems': 2}, 'description': '[[vertex, {joint: share}], ...]; the shares of a vertex are made to add up to 1'},
                'from': dict(source, description='another version of the file with the same points in the same order: only its weights are taken'),
                'vertices': dict(ranges, description='with from: only these ranges [first, last]')}}},
        'joints': {'type': 'array', 'minItems': 1, 'maxItems': MAX_JOINTS, 'description': 'new places of joints at rest; the shape at rest stays', 'items': {
            'type': 'object', 'additionalProperties': False, 'properties': {
                'joint': name, 'to': dict(vec, description='metres, in the space of the whole model'), 'move': dict(vec, description='metres added to its place'),
                'children': {'type': 'string', 'enum': ['stay', 'follow'], 'default': 'stay', 'description': 'follow: everything below it moves by the same way'},
                'from': dict(source, description='instead of joint: take the places of the joints of this file'),
                'names': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': MAX_JOINTS, 'description': 'with from: only these joints'}}}},
        'rest_tolerance': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 1e-4, 'description': 'metres a point may move at rest'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'skin_updated', 'description': 'file name without .glb'}}}


def _vector(value, where):
    if not isinstance(value, list) or len(value) != 3 or not all(type(c) in (int, float) and math.isfinite(c) and abs(c) < 1e6 for c in value):
        raise CompareRefused(where, 'needs three numbers (metres)')
    return [float(c) for c in value]


def _named(value, where):
    if not isinstance(value, str) or not cs.MESH_NAME.match(value):
        raise CompareRefused(where, 'needs a name')
    return value


def validate(args):
    if type(args) is not dict or set(args) - KEYS or 'skin' not in args or not {'weights', 'joints'} & set(args):
        raise CompareRefused('', 'skin_update takes skin, weights or joints or both, and optional name, rest_tolerance')
    name = args.get('name', 'skin_updated')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    spec = {'skin': cs._source(args['skin'], 'skin'), 'name': name, 'rest_tolerance': cs._number(args.get('rest_tolerance'), 0, 1, 1e-4, 'rest_tolerance'), 'weights': [], 'joints': []}
    for key, most in (('weights', MAX_ENTRIES), ('joints', MAX_JOINTS)):
        if key in args and (not isinstance(args[key], list) or not 1 <= len(args[key]) <= most):
            raise CompareRefused(key, 'needs a list of 1 to %d entries' % most)
    for n, item in enumerate(args.get('weights', ())):
        where = 'weights[%d]' % n
        if not isinstance(item, dict) or set(item) - {'mesh', 'rows', 'from', 'vertices'} or 'mesh' not in item or ('rows' in item) == ('from' in item) or 'vertices' in item and 'rows' in item:
            raise CompareRefused(where, 'needs mesh and either rows, or from with optional vertices')
        out = {'mesh': _named(item['mesh'], where + '.mesh')}
        if any(w['mesh'] == out['mesh'] for w in spec['weights']):
            raise CompareRefused(where + '.mesh', 'mesh %s has an entry already' % out['mesh'])
        if 'from' in item:
            out['from'] = cs._source(item['from'], where + '.from')
            if 'vertices' in item:
                rows = item['vertices']
                if not isinstance(rows, list) or not 1 <= len(rows) <= 2000 or not all(isinstance(r, list) and len(r) == 2 and all(type(v) is int and v >= 0 for v in r) and r[0] <= r[1] for r in rows):
                    raise CompareRefused(where + '.vertices', 'needs ranges [first, last]')
                out['vertices'] = rows
        else:
            out['rows'] = {}
            if not isinstance(item['rows'], list) or not 1 <= len(item['rows']) <= MAX_ROWS:
                raise CompareRefused(where + '.rows', 'needs 1 to %d rows; for more give from' % MAX_ROWS)
            for k, row in enumerate(item['rows']):
                here = '%s.rows[%d]' % (where, k)
                if not isinstance(row, list) or len(row) != 2 or type(row[0]) is not int or row[0] < 0 or not isinstance(row[1], dict) or not row[1]:
                    raise CompareRefused(here, 'needs [vertex, {joint: share, ...}]')
                if row[0] in out['rows']:
                    raise CompareRefused(here, 'vertex %d is given twice' % row[0])
                if not all(type(w) in (int, float) and math.isfinite(w) and w >= 0 for w in row[1].values()) or not sum(row[1].values()) > 0:
                    raise CompareRefused(here, 'needs shares of 0 or more, not all 0')
                out['rows'][row[0]] = row[1]
        spec['weights'].append(out)
    for n, item in enumerate(args.get('joints', ())):
        where = 'joints[%d]' % n
        if not isinstance(item, dict) or not (('joint' in item and not set(item) - {'joint', 'to', 'move', 'children'} and ('to' in item) != ('move' in item))
                                              or ('from' in item and not set(item) - {'from', 'names'})):
            raise CompareRefused(where, 'needs joint with to or move (and optional children), or from with optional names')
        if 'from' in item:
            out = {'from': cs._source(item['from'], where + '.from')}
            if 'names' in item:
                if not isinstance(item['names'], list) or not 1 <= len(item['names']) <= MAX_JOINTS:
                    raise CompareRefused(where + '.names', 'needs 1 to %d names' % MAX_JOINTS)
                out['names'] = [_named(j, where + '.names') for j in item['names']]
        else:
            way = 'to' if 'to' in item else 'move'
            out = {'joint': _named(item['joint'], where + '.joint'), way: _vector(item[way], '%s.%s' % (where, way)), 'children': item.get('children', 'stay')}
            if out['children'] not in ('stay', 'follow'):
                raise CompareRefused(where + '.children', 'needs stay or follow')
        spec['joints'].append(out)
    return spec


# ---- weights --------------------------------------------------------------------------------------------------------

def _weights(read, spec, load, warnings):
    """{mesh: {vertex: ((joint, share), ...)}} of the vertices whose weights really change."""
    from weights_check import _apart, _cut, _shares
    places, document, out = cc._places(read), read['document'], {}
    for n, item in enumerate(spec['weights']):
        where, name = 'weights[%d]' % n, item['mesh']
        mesh = read['meshes'].get(name)
        if mesh is None or not mesh['skinned']:
            raise CompareRefused(where + '.mesh', 'the file has no skinned mesh %s; it has: %s' % (name, ', '.join(sorted(k for k, m in read['meshes'].items() if m['skinned'])[:32])))
        node, index = places[name]
        if sum(o.get('mesh') == index for o in read['nodes']) > 1:
            raise CompareRefused(where + '.mesh', 'mesh %s is used by several nodes, so it cannot be changed for one of them' % name)
        joints = set(read['nodes'][k].get('name', 'node_%d' % k) for k in document['skins'][read['nodes'][node]['skin']]['joints'])
        room = 4 * min(2 if 'JOINTS_1' in p['attributes'] and 'WEIGHTS_1' in p['attributes'] else 1 for p in document['meshes'][index]['primitives'] if p.get('mode', 4) == 4)
        count = len(mesh['P']) // 3
        if 'from' in item:
            other = load(item['from'], where + '.from')['meshes'].get(name)
            if other is None or not other['skinned']:
                raise CompareRefused(where + '.from', 'that file has no skinned mesh %s' % name)
            if len(other['P']) != len(mesh['P']):
                raise CompareRefused(where + '.from', 'mesh %s has %d points there and %d here: weights can only be taken over with the same points' % (name, len(other['P']) // 3, count))
            away = [v for v in range(count) if math.dist(mesh['P'][3 * v:3 * v + 3], other['P'][3 * v:3 * v + 3]) > SAME_PLACE]
            if away:
                raise CompareRefused(where + '.from', '%d points of mesh %s lie elsewhere there (the first is %d): another shape or another order of the points' % (len(away), name, away[0]))
            wanted = range(count)
            if 'vertices' in item:
                if max(r[1] for r in item['vertices']) >= count:
                    raise CompareRefused(where + '.vertices', 'mesh %s has %d points' % (name, count))
                wanted = sorted(set(v for a, b in item['vertices'] for v in range(a, b + 1)))
            rows = dict((v, other['influences'][v]) for v in wanted)
        else:
            rows = item['rows']
            if max(rows) >= count:
                raise CompareRefused(where + '.rows', 'mesh %s has %d points' % (name, count))
            crowded = [v for v, row in rows.items() if sum(w > 0 for w in row.values()) > room]
            if crowded:
                raise CompareRefused(where + '.rows', 'vertex %d has more than %d joints, which mesh %s has no room for' % (crowded[0], room, name))
        changed, cut = {}, 0
        for v, row in rows.items():
            foreign = [j for j, w in row.items() if w > 0 and j not in joints]
            if foreign:
                raise CompareRefused(where, 'vertex %d follows %s, which the skin of mesh %s does not have (new joints: character_swap or assembly_job)' % (v, foreign[0], name))
            row = _shares(dict((j, w) for j, w in row.items() if w > 0))
            if not row:
                raise CompareRefused(where, 'vertex %d has no weights' % v)
            if len(row) > room:
                cut, row = cut + 1, _shares(_cut(row, room))
            if _apart(row, _shares(mesh['influences'][v])) > WEIGHT_NOISE:
                changed[v] = tuple(sorted(row.items(), key=lambda p: (-p[1], p[0])))
        if cut:
            warnings.append('%d points of %s had more than %d joints: the smallest shares were left out' % (cut, name, room))
        if changed:
            out[name] = changed
            twins = {}
            for v in range(count):
                twins.setdefault(tuple(mesh['P'][3 * v:3 * v + 3]), []).append(v)
            new = lambda v: dict(changed[v]) if v in changed else _shares(mesh['influences'][v])
            parted = sum(1 for same in twins.values() if len(same) > 1 and any(v in changed for v in same) and any(
                _apart(_shares(mesh['influences'][same[0]]), _shares(mesh['influences'][v])) < WEIGHT_NOISE < _apart(new(same[0]), new(v)) for v in same[1:]))
            if parted:
                warnings.append('at %d places of %s two points that lie together had the same weights and now differ: the seam opens in motion; give both the same row' % (parted, name))
    return out


# ---- joints ---------------------------------------------------------------------------------------------------------

def _translated(m, place):
    return tuple(m[:12]) + tuple(place) + (1.,)


def _places_of_joints(read, spec, load, warnings):
    """{node: new world matrix} of everything that moves."""
    nodes, worlds, joints = read['nodes'], dict(read['worlds']), read['joints']
    known = dict((j['node'], name) for name, j in joints.items())
    asked = set()

    def node_of(name, where):
        if name not in joints:
            raise CompareRefused(where, 'the file has no joint %s; it has: %s' % (name, ', '.join(sorted(joints)[:80])))
        same = [i for i in set(k for s in read['document']['skins'] for k in s['joints']) if nodes[i].get('name', 'node_%d' % i) == name]
        if len(same) > 1:
            raise CompareRefused(where, 'the file has %d joints called %s' % (len(same), name))
        if joints[name]['node'] in asked:
            raise CompareRefused(where, 'joint %s is given twice' % name)
        asked.add(joints[name]['node'])
        return joints[name]['node']

    def below(i):
        out = [i]
        for k in out:
            out += nodes[k].get('children', [])
        return out
    for n, item in enumerate(spec['joints']):
        where = 'joints[%d]' % n
        if 'from' in item:
            other = load(item['from'], where + '.from')['joints']
            absent = [j for j in item.get('names', ()) if j not in other]
            if absent:
                raise CompareRefused(where + '.names', 'that file has no joint %s' % absent[0])
            names, turned = item.get('names') or [j for j in joints if j in other], []
            if not names:
                raise CompareRefused(where + '.from', 'that file has no joint with a name of this one')
            for name in names:
                i = node_of(name, where + '.names')
                worlds[i] = _translated(worlds[i], other[name]['world'][12:15])
                if max(abs(a - b) for a, b in zip(worlds[i][:12], other[name]['world'][:12])) > 1e-4:
                    turned.append(name)
            if turned:
                warnings.append('%d joints are also turned or sized another way in that file (%s): only places were taken' % (len(turned), ', '.join(turned[:8])))
            continue
        i = node_of(item['joint'], where + '.joint')
        old = worlds[i][12:15]
        way = item['move'] if 'move' in item else [a - b for a, b in zip(item['to'], old)]
        for k in below(i) if item['children'] == 'follow' else [i]:
            worlds[k] = _translated(worlds[k], [a + b for a, b in zip(worlds[k][12:15], way)])
    moved = dict((i, w) for i, w in worlds.items() if math.dist(w[12:15], read['worlds'][i][12:15]) > NOISE)
    if moved and any(k not in known and 'mesh' in nodes[k] and 'skin' not in nodes[k] for k in moved):
        warnings.append('meshes that hang below a joint moved with it, as asked by children follow')
    return moved


def _bind(data, read, moved):
    """(bytes of the file with the joints in their new places, names of the nodes and skins that changed, number of animation tracks moved along)"""
    document, blob, cache = json.loads(json.dumps(read['document'])), bytearray(read['blob']), {}
    nodes, parents = document['nodes'], read['parents']
    world = lambda i: moved.get(i, read['worlds'][i])

    def add(kind, values, count):
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(FLOAT, values)
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)})
        blob.extend(raw)
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': FLOAT, 'count': count, 'type': kind})
        return len(document['accessors']) - 1
    shifted = {}
    for i in sorted(set(moved) | set(c for i in moved for c in nodes[i].get('children', []))):
        local = compose(nodes[i])
        try:
            new = multiply(inverse(world(parents[i])), world(i)) if i in parents else world(i)
        except (ValueError, ZeroDivisionError):
            raise CompareRefused('joints', 'the node above %s has no size, so nothing below it can be placed' % nodes[i].get('name', i))
        way = [a - b for a, b in zip(new[12:15], local[12:15])]
        if max(map(abs, way)) <= NOISE:
            continue
        shifted[i] = way
        if 'matrix' in nodes[i]:
            nodes[i]['matrix'][12:15] = [float(v) for v in new[12:15]]
        else:
            nodes[i]['translation'] = [float(v) for v in new[12:15]]
    skins = {}
    for s, skin in enumerate(document.get('skins', [])):
        rows = [k for k, i in enumerate(skin['joints']) if i in moved]
        if not rows:
            continue
        given = 'inverseBindMatrices' in skin
        values = list(_accessor(read['document'], read['blob'], skin['inverseBindMatrices'], cache)[0]) if given else [c for _ in skin['joints'] for c in cs.IDENTITY]
        for k in rows:
            i = skin['joints'][k]
            values[16 * k:16 * k + 16] = multiply(inverse(moved[i]), multiply(read['worlds'][i], values[16 * k:16 * k + 16]))
        skin['inverseBindMatrices'] = add('MAT4', values, len(skin['joints']))
        skins[s] = rows
    tracks = 0
    for animation in document.get('animations', []):
        for channel in animation['channels']:
            i = channel['target'].get('node')
            if channel['target']['path'] != 'translation' or i not in shifted:
                continue
            sampler = dict(animation['samplers'][channel['sampler']])
            values, cubic = list(_accessor(read['document'], read['blob'], sampler['output'], cache)[0]), sampler.get('interpolation') == 'CUBICSPLINE'
            for k in range(len(values) // 3):
                if not cubic or k % 3 == 1:         # a spline key is tangent, value, tangent
                    values[3 * k:3 * k + 3] = [a + b for a, b in zip(values[3 * k:3 * k + 3], shifted[i])]
            sampler['output'] = add('VEC3', values, len(values) // 3)
            animation['samplers'].append(sampler)
            channel['sampler'] = len(animation['samplers']) - 1
            tracks += 1
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob)), shifted, skins, tracks


# ---- nothing else ---------------------------------------------------------------------------------------------------

def _allowed(read, weights, shifted, skins):
    """[(pattern of the name of an array or a value, rows that may change or None for all)]"""
    document, places, out = read['document'], cc._places(read), []
    text = lambda *parts: re.compile(''.join(parts) + r'(#\d+)?\Z', re.S)
    for name, rows in weights.items():
        index = places[name][1]
        mesh = document['meshes'][index]
        label = '(%s|%s)' % (re.escape(mesh.get('name') or 'mesh_%d' % index), re.escape('%s#%d' % (mesh.get('name') or 'mesh_%d' % index, index)))
        for p, _, first, count, _, _ in cc._primitives(read, name):
            part = '' if len(mesh['primitives']) == 1 else r'\.%d' % p
            out.append((text(label, part, r'\.(JOINTS|WEIGHTS)_[01]'), set(v - first for v in rows if first <= v < first + count)))
    for i in shifted:
        name = re.escape(read['nodes'][i].get('name', 'node_%d' % i))
        out += [(text(r'node\.', name), None), (text(r'animation\..*\.', name, r'\.translation\.values'), None)]
    for s, rows in skins.items():
        out.append((text(r'skin\.', re.escape(document['skins'][s].get('name') or str(s)), r'\.inverse_binds'), set(rows)))
    return out


def _compared(old, new, allowed):
    """(what changed, what else changed, number of arrays that are the same)"""
    changed, wrong, same = [], [], 0
    for name in list(old.arrays) + [n for n in new.arrays if n not in old.arrays]:
        rules = [rows for pattern, rows in allowed if pattern.match(name)]
        if name not in old.arrays:
            if not (rules and name.startswith('skin.')):       # a skin without binds got some
                wrong.append(name)
            else:
                changed.append({'array': name, 'rows': len(rules[0])})
            continue
        if name not in new.arrays:
            wrong.append(name)
            continue
        got = ac.difference(old.arrays[name], new.arrays[name], WEIGHT_NOISE if re.search(r'\.WEIGHTS_[01](#\d+)?\Z', name) else 0.)
        if got is None:
            same += 1
            continue
        before, after, rows, _ = got
        if len(before) != len(after) or not rules or not any(r is None or set(rows) <= r for r in rules):
            wrong.append(name)
        else:
            changed.append({'array': name, 'rows': len(rows)})
    nodes = 0
    for name in list(old.others) + [n for n in new.others if n not in old.others]:
        if name in old.others and name in new.others and old.others[name] == new.others[name]:
            continue
        one, two = old.others.get(name), new.others.get(name)
        fields = [k for k in set(one) | set(two) if one.get(k) != two.get(k)] if isinstance(one, dict) and isinstance(two, dict) else ['']
        if any(p.match(name) for p, _ in allowed) and set(fields) <= {'translation', 'matrix'}:
            nodes += 1
        else:
            wrong.append(name)
    if nodes:
        changed.append({'nodes': nodes})
    return changed, wrong, same


def run(args, runs, import_folder=None):
    """The skin_update reply (CompareRefused for a request or file refusal)."""
    from clothes_fix import write
    from weights_check import _save
    spec, seen = validate(args), {}

    def load(source, where):
        key = json.dumps(source, sort_keys=True)
        if key not in seen:
            data, label = cs.source_bytes(source, where, runs, import_folder)
            try:
                seen[key] = data, label, cc._load(data)
            except CompareRefused:
                raise
            except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
                raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
        return seen[key][2]
    read = load(spec['skin'], 'skin')
    data, label = seen[json.dumps(spec['skin'], sort_keys=True)][:2]
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    old, warnings = ac.Contents(data), []
    weights, moved = _weights(read, spec, load, warnings), _places_of_joints(read, spec, load, warnings)
    source = {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
    if not weights and not moved:
        return {'ok': True, 'written': False, 'skin': source, 'warnings': warnings + ['the file has these weights and places already'], 'started_houdini': False}
    new, shifted, skins, tracks = data, {}, {}, 0
    if weights:
        new = write(new, read, {'weights': weights, 'hidden': {}})
    if moved:
        new, shifted, skins, tracks = _bind(new, cc._load(new) if weights else read, moved)
    again = cc._load(new)
    changed, wrong, same = _compared(old, ac.Contents(new), _allowed(read, weights, shifted, skins))
    if wrong:
        raise CompareRefused('', 'not kept: the change would also reach ' + ', '.join(wrong[:12]))
    farthest = 0., None, 0
    for name, mesh in read['meshes'].items():
        if not mesh['skinned'] and mesh['world'] != again['meshes'][name]['world'] and any('follow' == j.get('children') for j in spec['joints']):
            continue
        one, two = cs._skinned(mesh, read['joints']), cs._skinned(again['meshes'][name], again['joints'])
        for v in range(len(one) // 3):
            farthest = max(farthest, (math.dist(one[3 * v:3 * v + 3], two[3 * v:3 * v + 3]), name, v), key=lambda f: f[0])
    if farthest[0] > spec['rest_tolerance']:
        raise CompareRefused('weights' if weights else 'joints', 'not kept: vertex %d of mesh %s would move %.6f m at rest, more than rest_tolerance: the file is not bound in the pose its joints have'
                             % (farthest[2], farthest[1], farthest[0]))
    if moved and any(k.startswith(('VRM', 'MTOON', 'SPRING')) for k in map(str.upper, (read['document'].get('extensions') or {}))):
        warnings.append('the file has VRM data: offsets of colliders and spring bones are kept as they are, so on moved joints they moved along')
    if tracks:
        warnings.append('%d translation tracks of animations were moved along with their joints' % tracks)
    reply = {'ok': True, 'written': True, 'changed': changed, 'the_same': '%d arrays and everything that is no array' % same if not shifted else '%d arrays and all else but the named nodes' % same,
             'weights': dict((m, len(rows)) for m, rows in weights.items()), 'joints_moved': dict(
                 (read['nodes'][i].get('name', 'node_%d' % i), round(math.dist(w[12:15], read['worlds'][i][12:15]), 6)) for i, w in moved.items()),
             'largest_move_at_rest': round(farthest[0], 7), 'skin': source, 'warnings': warnings, 'started_houdini': False,
             'note': 'Read back and compared with skin array by array; changed lists everything that differs. weights: changed points per mesh. Next: weights_check and clothes_check for the motion.'}
    _save(reply, [(spec['name'] + '.glb', new)], runs, args)
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('skin', 'note', 'use'))
