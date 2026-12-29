"""character_rig: bones and skin weights for a body, and its clothes, hair and ornaments joined into one skinned GLB.

The joints come from the shape of the body (body_joints.py) or from the caller, the weights from the joints
(body_weights.py).  Other parts follow the body under them, one bone, or chains of bones of their own (hair, a cape).
The file is written by glb_io, read back, compared and bent in test poses.  No Houdini, no job budget, no numpy.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import re
import uuid

import body_joints as bj
import body_weights as bw
import compare_skinned as cs
import glb_io
import picture_views as pv
from compare_skinned import CompareRefused

MAX_PARTS = 24
MAX_VERTICES = 200000
MAX_CHAINS = 48
MAX_LINKS = 12
MAX_BONES = 200
RECORD = 'RIGGED.json'
NAME = re.compile(r'^[a-z][a-z0-9_]{0,31}\Z')
GLB = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,91}\.glb\Z', re.IGNORECASE)
KEYS = {'parts', 'joints', 'mirror', 'naming', 'name', 'write'}
PART = {'name', 'file', 'job', 'sha256', 'meshes', 'bind', 'bone', 'chains', 'material'}
BINDS = ('body', 'follow', 'rigid', 'chains')
MATERIAL = {'base_color', 'opacity', 'roughness', 'metallic', 'double_sided', 'base_color_texture', 'normal_texture', 'orm_texture'}
IMAGES = (('base_color_texture', 'base_color_image'), ('normal_texture', 'normal_image'), ('orm_texture', 'orm_image'))
SIDED = {'mixamo': ('Left', 'Right'), 'vrm': ('left', 'right')}
NAMING = {
    'plain': {},
    'mixamo': {'hips': 'Hips', 'spine': 'Spine', 'chest': 'Spine1', 'neck': 'Neck', 'head': 'Head', 'shoulder': 'Shoulder', 'upper_arm': 'Arm',
               'forearm': 'ForeArm', 'hand': 'Hand', 'thigh': 'UpLeg', 'shin': 'Leg', 'foot': 'Foot', 'toe': 'ToeBase'},
    'unreal': {'hips': 'pelvis', 'spine': 'spine_01', 'chest': 'spine_02', 'neck': 'neck_01', 'head': 'head', 'shoulder': 'clavicle', 'upper_arm': 'upperarm',
               'forearm': 'lowerarm', 'hand': 'hand', 'thigh': 'thigh', 'shin': 'calf', 'foot': 'foot', 'toe': 'ball'},
    'vrm': {'hips': 'hips', 'spine': 'spine', 'chest': 'chest', 'neck': 'neck', 'head': 'head', 'shoulder': 'Shoulder', 'upper_arm': 'UpperArm',
            'forearm': 'LowerArm', 'hand': 'Hand', 'thigh': 'UpperLeg', 'shin': 'LowerLeg', 'foot': 'Foot', 'toe': 'Toes'}}
PLACES = bj.JOINTS + tuple(sorted(bj.TIPS.values()))
POSES = (('walk', 0.), ('walk', .25), ('squat', .6), ('raise_arms', 1.), ('bend', .6))


def named(joint, naming):
    """The name of a joint in the file."""
    if naming == 'plain':
        return joint
    stem, side = (joint[:-2], joint[-1]) if joint[-2:] in ('_l', '_r') else (joint, '')
    word = NAMING[naming][stem]
    if naming == 'unreal':
        return word + ('_' + side if side else '')
    return ('mixamorig:' if naming == 'mixamo' else '') + (SIDED[naming][side == 'r'] if side else '') + word


# ---- request --------------------------------------------------------------------------------------------------------

def _colour(value, where):
    return list(pv.vector(value, 3, 0, 1, where))


def _material(value, where):
    if not isinstance(value, dict) or set(value) - MATERIAL:
        raise CompareRefused(where, 'takes ' + ', '.join(sorted(MATERIAL)))
    out = {}
    for key in ('opacity', 'roughness', 'metallic'):
        if key in value:
            out[key] = pv.number(value[key], 0, 1, None, where + '.' + key)
    if 'base_color' in value:
        out['base_color'] = _colour(value['base_color'], where + '.base_color')
    if 'double_sided' in value:
        if type(value['double_sided']) is not bool:
            raise CompareRefused(where + '.double_sided', 'needs true or false')
        out['double_sided'] = value['double_sided']
    for key, _ in IMAGES:
        if key in value:
            out[key] = pv.source(value[key], where + '.' + key, pv.PNG, '.png')
    return out


def _chain(value, where):
    if not isinstance(value, dict) or set(value) != {'name', 'bone', 'points'} or not isinstance(value['name'], str) or not NAME.match(value['name']):
        raise CompareRefused(where, 'needs {"name" (small letters, digits, _), "bone": the joint it hangs from, "points": [[x, y, z], ...] from the root to the tip}')
    if value['bone'] not in bj.JOINTS:
        raise CompareRefused(where + '.bone', 'needs one of ' + ', '.join(bj.JOINTS))
    points = value['points']
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_LINKS + 1:
        raise CompareRefused(where + '.points', 'needs 2 to %d places: one bone between each pair' % (MAX_LINKS + 1))
    points = [pv.vector(p, 3, -1e4, 1e4, '%s.points[%d]' % (where, k)) for k, p in enumerate(points)]
    if any(math.dist(a, b) < 1e-4 for a, b in zip(points, points[1:])):
        raise CompareRefused(where + '.points', 'two places in a row are the same')
    return {'name': value['name'], 'bone': value['bone'], 'points': points}


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'parts' not in args:
        raise CompareRefused('', 'character_rig takes parts; optional joints, mirror, naming, name, write')
    spec = {'parts': [], 'naming': args.get('naming', 'plain'), 'name': args.get('name', 'character'), 'joints': {}}
    if spec['naming'] not in NAMING:
        raise CompareRefused('naming', 'needs one of ' + ', '.join(NAMING))
    if not isinstance(spec['name'], str) or not NAME.match(spec['name']):
        raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    for key in ('mirror', 'write'):
        spec[key] = args.get(key, True)
        if type(spec[key]) is not bool:
            raise CompareRefused(key, 'needs true or false')
    given = args.get('joints', {})
    if not isinstance(given, dict) or set(given) - set(PLACES):
        raise CompareRefused('joints', 'takes places [x, y, z] for ' + ', '.join(PLACES))
    spec['joints'] = dict((k, pv.vector(v, 3, -1e4, 1e4, 'joints.' + k)) for k, v in given.items())
    parts = args['parts']
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise CompareRefused('parts', 'needs 1 to %d parts' % MAX_PARTS)
    names, chains = set(), set()
    for n, item in enumerate(parts):
        where = 'parts[%d]' % n
        if not isinstance(item, dict) or set(item) - PART or not {'name', 'sha256', 'bind'} <= set(item):
            raise CompareRefused(where, 'takes name, file or job, sha256 and bind; optional meshes, bone, chains, material')
        if not isinstance(item['name'], str) or not NAME.match(item['name']) or item['name'] in names:
            raise CompareRefused(where + '.name', 'needs its own name of small letters, digits and _')
        names.add(item['name'])
        if item['bind'] not in BINDS:
            raise CompareRefused(where + '.bind', 'needs one of ' + ', '.join(BINDS))
        part = {'name': item['name'], 'bind': item['bind'], 'source': pv.source(dict((k, item[k]) for k in ('file', 'job', 'sha256') if k in item), where, GLB, '.glb'),
                'material': _material(item['material'], where + '.material') if 'material' in item else None, 'meshes': None, 'bone': None, 'chains': []}
        if 'meshes' in item:
            part['meshes'] = pv.model_request({'job': '0' * 32, 'sha256': '0' * 64, 'meshes': item['meshes']})['meshes']
        if ('bone' in item) != (item['bind'] == 'rigid') or ('bone' in item and item['bone'] not in bj.JOINTS):
            raise CompareRefused(where + '.bone', 'goes with bind rigid and names one of ' + ', '.join(bj.JOINTS))
        part['bone'] = item.get('bone')
        if ('chains' in item) != (item['bind'] == 'chains'):
            raise CompareRefused(where + '.chains', 'goes with bind chains')
        if 'chains' in item:
            if not isinstance(item['chains'], list) or not item['chains']:
                raise CompareRefused(where + '.chains', 'needs at least one chain')
            part['chains'] = [_chain(c, '%s.chains[%d]' % (where, k)) for k, c in enumerate(item['chains'])]
        for chain in part['chains']:
            if chain['name'] in chains:
                raise CompareRefused(where + '.chains', 'two chains are called ' + chain['name'])
            chains.add(chain['name'])
        spec['parts'].append(part)
    if not any(p['bind'] == 'body' for p in spec['parts']):
        raise CompareRefused('parts', 'one part must be the body itself (bind body)')
    links = sum(len(c['points']) - 1 for p in spec['parts'] for c in p['chains'])
    if len(chains) > MAX_CHAINS or links + len(bj.JOINTS) > MAX_BONES:
        raise CompareRefused('parts', 'at most %d chains and %d bones in all' % (MAX_CHAINS, MAX_BONES))
    return spec


def tool_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    sha, job, file_name = {'type': 'string', 'pattern': cs.HEX.pattern}, {'type': 'string', 'pattern': cs.JOB.pattern}, {'type': 'string', 'maxLength': 96}
    share = {'type': 'number', 'minimum': 0, 'maximum': 1}
    image = lambda note: {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': {'file': file_name, 'job': job, 'sha256': sha}, 'description': note}
    name = {'type': 'string', 'pattern': NAME.pattern.replace(r'\Z', '$')}
    return {'type': 'object', 'required': ['parts'], 'additionalProperties': False, 'properties': {
        'parts': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PARTS, 'description': 'All parts stand in the same place and size as they are worn, +y up, facing +z, metres', 'items': {
            'type': 'object', 'required': ['name', 'sha256', 'bind'], 'additionalProperties': False, 'properties': {
                'name': dict(name, description='name of its mesh in the new file'), 'file': file_name, 'job': job, 'sha256': sha,
                'meshes': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 64, 'description': 'only these meshes of the .glb'},
                'bind': {'type': 'string', 'enum': list(BINDS), 'description': 'body: the bare body, whose shape gives the joints (a head of its own is a second body part); follow: '
                         'takes the weights of the body under it (clothes); rigid: moves with one bone (eyes, a buckle, short hair on head); chains: has bones of its own '
                         '(long hair, a ribbon, a cape)'},
                'bone': {'type': 'string', 'enum': list(bj.JOINTS), 'description': 'with bind rigid'},
                'chains': {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHAINS, 'items': {
                    'type': 'object', 'required': ['name', 'bone', 'points'], 'additionalProperties': False, 'properties': {
                        'name': name, 'bone': {'type': 'string', 'enum': list(bj.JOINTS)},
                        'points': {'type': 'array', 'items': vec, 'minItems': 2, 'maxItems': MAX_LINKS + 1, 'description': 'root to tip, such as a path of picture_trace; one bone between each pair'}}}},
                'material': {'type': 'object', 'additionalProperties': False, 'description': 'replaces the materials of the .glb; textures are PNG files of earlier jobs (paint, bake, surface) or of the import folder',
                             'properties': {'base_color': dict(vec, description='linear RGB 0-1; with a texture leave it out'), 'opacity': share, 'roughness': share, 'metallic': share,
                                            'double_sided': {'type': 'boolean'}, 'base_color_texture': image('sRGB colours'), 'normal_texture': image('tangent space, green +V'),
                                            'orm_texture': image('occlusion, roughness, metallic in R, G, B')}}}}},
        'joints': {'type': 'object', 'additionalProperties': False, 'properties': dict((k, vec) for k in PLACES),
                   'description': 'places [x, y, z] that replace the ones found; the character\'s left is +x (_l)'},
        'mirror': {'type': 'boolean', 'default': True, 'description': 'a joint given for one side is mirrored to the other when that is not given'},
        'naming': {'type': 'string', 'enum': list(NAMING), 'default': 'plain', 'description': 'joint names in the file: plain (upper_arm_l), mixamo, unreal or vrm (humanoid names; the file itself is a plain GLB)'},
        'name': dict(name, default='character', description='file name without .glb'),
        'write': {'type': 'boolean', 'default': True, 'description': 'false: only find the joints and show them, to check before anything is written'}}}


# ---- parts ----------------------------------------------------------------------------------------------------------

def _turned(m, values):
    """Directions (normals) under the linear part of a matrix: by its cofactors, so that uneven scale is right too."""
    a, b, c = m[0:3], m[4:7], m[8:11]
    cross = lambda u, v: (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    x, y, z = cross(b, c), cross(c, a), cross(a, b)
    out = []
    for i in range(0, len(values), 3):
        n = [values[i] * x[k] + values[i + 1] * y[k] + values[i + 2] * z[k] for k in range(3)]
        size = math.sqrt(sum(v * v for v in n))
        out += [v / size for v in n] if size > 0 else [0., 0., 1.]
    return out


class Images(object):
    def __init__(self):
        self.items, self.known = [], {}

    def add(self, data, name):
        digest = hashlib.sha256(data).hexdigest()
        if digest not in self.known:
            self.known[digest] = len(self.items)
            self.items.append({'name': name, 'data': data})
        return self.known[digest]


def _read_part(part, where, images, runs, folder):
    """{'points', 'normals', 'uvs', 'targets', 'primitives', 'materials', 'warnings'} of the meshes of one .glb, in world space."""
    from measurement_report import _file_bytes
    data, label = _file_bytes(part['source'], where, runs, folder)
    try:
        read = cs.read_skinned(data, triangles=True)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, str(error)[:200]))
    if part['meshes'] and part['meshes'] - set(read['meshes']):
        raise CompareRefused(where + '.meshes', 'the .glb has no mesh %s; it has %s' % (', '.join(sorted(part['meshes'] - set(read['meshes']))), ', '.join(list(read['meshes'])[:40])))
    from look_mesh import _mesh_documents
    document, documents, warnings = read['document'], _mesh_documents(read['document']), []
    out = {'label': label, 'points': [], 'normals': [], 'uvs': [], 'colours': [], 'targets': {}, 'groups': {}, 'has_normals': True, 'has_uv': False}
    for name, mesh in read['meshes'].items():
        if part['meshes'] and name not in part['meshes'] or not mesh.get('triangles'):
            continue
        start, index = len(out['points']), mesh['triangles']
        flat = cs._skinned(mesh, read['joints'])
        count = len(flat) // 3
        out['points'] += [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        turned = _turned(mesh['world'], mesh['N']) if not mesh['skinned'] else [float(v) for v in mesh['N']]
        out['has_normals'] = out['has_normals'] and any(mesh['N'])
        out['normals'] += turned
        out['uvs'] += [float(v) for v in mesh['UV']]
        out['has_uv'] = out['has_uv'] or any(mesh['UV'])
        if 'colours' in mesh:
            out['colours'] += [1.] * (4 * start - len(out['colours'])) + [float(v) for v in mesh['colours']]
        m = mesh['world'] if not mesh['skinned'] else glb_io.IDENTITY
        for target, offsets in mesh['targets'].items():
            values = out['targets'].setdefault(target, [])
            values += [0.] * (3 * start - len(values))
            values += [offsets[i] * m[k] + offsets[i + 1] * m[4 + k] + offsets[i + 2] * m[8 + k] for i in range(0, 3 * count, 3) for k in range(3)]
        at = 0
        for primitive in documents[name].get('primitives', []):
            if primitive.get('mode', 4) != 4:
                continue
            size = document['accessors'][primitive['indices'] if 'indices' in primitive else primitive['attributes']['POSITION']]['count'] // 3 * 3
            key = None if part['material'] is not None else primitive.get('material')
            out['groups'].setdefault(key, []).extend(start + v for v in index[at:at + size])
            at += size
    if not out['points']:
        raise CompareRefused(where, '%s has no faces' % label)
    if out['colours']:
        out['colours'] += [1.] * (4 * len(out['points']) - len(out['colours']))
    if out['has_normals'] is False:
        out['normals'] = _normals(out['points'], [v for g in out['groups'].values() for v in g])
        warnings.append('%s had no normals; smooth ones were made' % part['name'])
    for values in out['targets'].values():
        values += [0.] * (3 * len(out['points']) - len(values))
    out['materials'] = dict((key, _own_material(read, key, part['name'], images, warnings)) for key in out['groups'] if key is not None)
    if part['material'] is not None or None in out['groups']:
        out['materials'][None] = _given_material(part, where, images, runs, folder)
    out['textured'] = any(m.get(k) is not None for m in out['materials'].values() for _, k in IMAGES)
    if out['textured'] and not out['has_uv']:
        raise CompareRefused(where + '.material', 'has a texture, but %s has no uv: add uv_auto before its output' % label)
    return out, warnings


def _own_material(read, key, name, images, warnings):
    """A material of the source file with its base colour, normal and metallic-roughness textures."""
    document = read['document']
    source = document['materials'][key]
    pbr = source.get('pbrMetallicRoughness') or {}
    out = {'name': '%s_%s' % (name, source.get('name', key)), 'base_color': list(pbr.get('baseColorFactor', (1., 1., 1., 1.))), 'metallic': pbr.get('metallicFactor', 1.),
           'roughness': pbr.get('roughnessFactor', 1.), 'emissive': source.get('emissiveFactor', (0., 0., 0.)), 'double_sided': bool(source.get('doubleSided')),
           'alpha_mode': source.get('alphaMode', 'OPAQUE'), 'occlusion': (source.get('occlusionTexture') or {}).get('index', -1) == (pbr.get('metallicRoughnessTexture') or {}).get('index', -2)}
    for slot, target in ((pbr.get('baseColorTexture'), 'base_color_image'), (source.get('normalTexture'), 'normal_image'), (pbr.get('metallicRoughnessTexture'), 'orm_image'),
                         (source.get('emissiveTexture'), 'emissive_image')):
        if slot is None:
            continue
        image = document['images'][document['textures'][slot['index']]['source']]
        if slot.get('texCoord') or 'bufferView' not in image:
            warnings.append('%s: a texture outside the GLB or on a second uv was left out' % name)
            continue
        view = document['bufferViews'][image['bufferView']]
        first = view.get('byteOffset', 0)
        out[target] = images.add(bytes(read['blob'][first:first + view['byteLength']]), image.get('name') or '%s_%s' % (name, target[:-6]))
    return out


def _given_material(part, where, images, runs, folder):
    from measurement_report import _file_bytes
    given = part['material'] or {}
    textured = 'orm_texture' in given
    out = {'name': part['name'], 'base_color': given.get('base_color', [1., 1., 1.] if 'base_color_texture' in given else [.6, .6, .6]) + [given.get('opacity', 1.)],
           'roughness': given.get('roughness', 1. if textured else .6), 'metallic': given.get('metallic', 1. if textured else 0.), 'double_sided': given.get('double_sided', False),
           'alpha_mode': 'BLEND' if given.get('opacity', 1.) < 1 else 'OPAQUE'}
    for key, target in IMAGES:
        if key in given:
            data, _ = _file_bytes(given[key], '%s.material.%s' % (where, key), runs, folder)
            if data[:8] != glb_io.PNG_SIGNATURE:
                raise CompareRefused('%s.material.%s' % (where, key), 'is not a PNG')
            out[target] = images.add(data, '%s_%s' % (part['name'], key[:-8]))
    return out


def _normals(points, index):
    """Smooth normals by area; points at the same place share theirs."""
    total = {}
    for i in range(0, len(index), 3):
        a, b, c = (points[v] for v in index[i:i + 3])
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        for p in (a, b, c):
            row = total.setdefault(p, [0., 0., 0.])
            for k in range(3):
                row[k] += n[k]
    out = []
    for p in points:
        n = total.get(p, (0., 0., 1.))
        size = math.sqrt(sum(v * v for v in n))
        out += [v / size for v in n] if size > 0 else [0., 0., 1.]
    return out


# ---- weights --------------------------------------------------------------------------------------------------------

def _chain_weights(points, chains, height):
    """[{bone: share}]: along a chain each bone takes over softly from the one before; between chains the nearer one wins softly."""
    out = []
    for p in points:
        found = []
        for chain in chains:
            best, along = math.inf, 0.
            for k, (a, b) in enumerate(zip(chain['points'], chain['points'][1:])):
                d = [y - x for x, y in zip(a, b)]
                t = min(1., max(0., sum((x - y) * z for x, y, z in zip(p, a, d)) / sum(v * v for v in d)))
                far = math.dist(p, bj.mix(a, b, t))
                if far < best:
                    best, along = far, k + t
            found.append((best, along, chain))
        found.sort(key=lambda f: f[0])
        nearest = max(found[0][0], .002 * height)
        row = {}
        for far, along, chain in found[:2]:
            part = (nearest / max(far, .002 * height)) ** 4
            count = len(chain['points']) - 1
            k = min(count - 1, int(along))
            t = along - k
            names = [chain['bone']] + ['%s_%d' % (chain['name'], n + 1) for n in range(count)]
            # inside bone k: its first half blends from the bone before, its second half into the next
            if t < .5:
                shares = [(names[k], .5 - t), (names[k + 1], .5 + t)]
            else:
                shares = [(names[k + 1], 1.5 - t), (names[min(k + 2, count)], t - .5)]
            for name, share in shares:
                row[name] = row.get(name, 0.) + part * share
        out.append(bw.trimmed(row))
    return out


# ---- joints ---------------------------------------------------------------------------------------------------------

def _joints(body, spec):
    """(places, how, warnings) with the caller's places in."""
    try:
        places, how, warnings = bj.find(body)
    except bj.BodyError as refused:
        raise CompareRefused('parts', 'the joints cannot be found: %s' % refused)
    given = dict(spec['joints'])
    if spec['mirror']:
        for name, p in spec['joints'].items():
            if name[-2:] in ('_l', '_r'):
                given.setdefault(name[:-1] + ('r' if name[-1] == 'l' else 'l'), (2 * places['middle'] - p[0], p[1], p[2]))
    for name, p in given.items():
        places[name], how[name] = p, 'given'
    for name, _, head, tail in bj.bones(places):
        if math.dist(head, tail) < 1e-3 * body.height:
            raise CompareRefused('joints', '%s has no length: its two ends are at the same place' % name)
    return places, how, warnings


def _skeleton(places, spec):
    """(the joints for write_glb, {plain name: index})"""
    joints, index = [], {}
    def add(plain, name, parent, place):
        index[plain] = len(joints)
        joints.append({'name': name, 'parent': None if parent is None else index[parent], 'world': glb_io.IDENTITY[:12] + tuple(float(v) for v in place) + (1.,)})
    for name, parent in bj.PARENTS:
        add(name, named(name, spec['naming']), parent, places[name])
    for part in spec['parts']:
        for chain in part['chains']:
            before = chain['bone']
            for k, p in enumerate(chain['points'][:-1]):
                name = '%s_%d' % (chain['name'], k + 1)
                if name in index:
                    raise CompareRefused('parts', 'the bone name %s is used twice' % name)
                add(name, name, before, p)
                before = name
    if len(set(j['name'] for j in joints)) != len(joints):
        raise CompareRefused('parts', 'a chain has the name of a body joint')
    return joints, index


# ---- checks ---------------------------------------------------------------------------------------------------------

def _posed(data, names):
    """How far edges stretch in a few poses: [{'pose', 'mesh', 'longest', 'over_double', 'at'}] by the largest."""
    import motion_presets as mp
    read = cs.read_skinned(data, triangles=True)
    parts = mp.roles(read)
    out = []
    rest = dict((n, cs._skinned(m, read['joints'])) for n, m in read['meshes'].items())
    for motion, time in POSES:
        times, frames = mp.sample(read, motion, parts, 20.)
        k = min(range(len(times)), key=lambda n: abs(times[n] - time))
        for name, mesh in read['meshes'].items():
            now, before, index = cs._skinned(mesh, read['joints'], frames[k]), rest[name], mesh['triangles']
            edges = set((min(a, b), max(a, b)) for i in range(0, len(index), 3) for a, b in ((index[i], index[i + 1]), (index[i + 1], index[i + 2]), (index[i + 2], index[i])))
            worst, over = (1., None), 0
            for a, b in edges:
                was = math.dist(before[3 * a:3 * a + 3], before[3 * b:3 * b + 3])
                if was < 1e-7:
                    continue
                ratio = math.dist(now[3 * a:3 * a + 3], now[3 * b:3 * b + 3]) / was
                over += ratio > 2
                if ratio > worst[0]:
                    worst = ratio, a
            out.append({'pose': motion, 'second': time, 'mesh': name, 'longest_edge': round(worst[0], 2), 'edges_over_double': round(over / max(1, len(edges)), 5),
                        'at_rest': [round(v, 3) for v in before[3 * worst[1]:3 * worst[1] + 3]] if worst[1] is not None else None})
    return sorted(out, key=lambda r: (-r['edges_over_double'], -r['longest_edge']))


def _picture(points, triangles, places, chains):
    """PNG of the figure from the front and the left with its bones."""
    import look_mesh as lm
    from picture_compare import _beside, encode
    model, blocks = lm.Model(points, triangles), []
    lines = [(head, tail) for _, _, head, tail in bj.bones(places)] + [pair for c in chains for pair in zip(c['points'], c['points'][1:])]
    for turn in (0, 90):
        view = lm.View(turn)
        left, bottom, right, top = lm.bounds(model, view)
        flat = [view.flat(p) for pair in lines for p in pair]
        left, right = min([left] + [p[0] for p in flat]), max([right] + [p[0] for p in flat])
        step = max((top - bottom) / 640., (right - left) / 900.)
        left, top = left - 8 * step, top + 8 * step
        width, height = int((right - left) / step) + 18, 658
        drawing = lm.Drawing(model, view, left, top, step, width, height)
        rows = [bytearray(b''.join(bytes(tuple(140 + c * 115 // 255 for c in p) if p else (255, 255, 255)) for p in line))
                for line in _lines(lm.colours(drawing, .5), width)]
        def dot(x, y, size, colour):
            for r in range(int(y) - size, int(y) + size + 1):
                for c in range(int(x) - size, int(x) + size + 1):
                    if 0 <= r < height and 0 <= c < width:
                        rows[r][3 * c:3 * c + 3] = bytes(colour)
        for a, b in lines:
            (ax, ay), (bx, by) = (drawing.pixel(*view.flat(p)[:2]) for p in (a, b))
            count = int(max(abs(ax - bx), abs(ay - by))) + 1
            for k in range(count + 1):
                dot(ax + (bx - ax) * k / count, ay + (by - ay) * k / count, 0, (30, 80, 220))
        for a, _ in lines:
            dot(*drawing.pixel(*view.flat(a)[:2]), 2, (225, 50, 40))
        blocks.append([bytes(r) for r in rows])
    rows = _beside(blocks)
    return encode(len(rows[0]) // 3, rows)


def _lines(values, width):
    return [values[k:k + width] for k in range(0, len(values), width)]


# ---- tool -----------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The character_rig reply; the PNG is under _picture.  CompareRefused for a request or source refusal."""
    from picture_compare import save
    spec, images, warnings, reads = validate(args), Images(), [], []
    for n, part in enumerate(spec['parts']):
        read, notes = _read_part(part, 'parts[%d]' % n, images, runs, import_folder)
        reads.append(read)
        warnings += notes
    if sum(len(r['points']) for r in reads) > MAX_VERTICES:
        raise CompareRefused('parts', 'more than %d vertices in all: reduce them first (quad_reduce)' % MAX_VERTICES)
    points, triangles, starts = [], [], {}
    for part, read in zip(spec['parts'], reads):
        if part['bind'] == 'body':
            starts[part['name']] = len(points)
            triangles += [tuple(len(points) + v for v in t) for g in read['groups'].values() for t in zip(g[::3], g[1::3], g[2::3])]
            points += read['points']
    try:
        body = bj.Body(points, triangles)
    except bj.BodyError as refused:
        raise CompareRefused('parts', str(refused))
    places, how, notes = _joints(body, spec)
    warnings += notes
    if not .3 <= body.height <= 4:
        warnings.append('the body is %.3g m high; this file is in metres' % body.height)
    chains = [c for p in spec['parts'] for c in p['chains']]
    found = dict((name, {'at': [round(v, 4) + 0. for v in places[name]], 'how': how.get(name, 'found')}) for name in PLACES)
    blob = _picture(points, triangles, places, chains)
    reply = {'written': False, 'height': round(body.height, 4), 'joints': found, 'started_houdini': False, 'image': save(blob, runs, 'rig'), '_picture': blob,
             'image_shows': 'the body from the front and from its left side, with bones (blue) and joints (red)',
             'rig_bones': [{'id': name, 'head': [round(v, 5) for v in head], 'tail': [round(v, 5) for v in tail], **({'parent': parent} if parent else {})}
                           for name, parent, head, tail in bj.bones(places)],
             'note': 'Metres. how: usual proportions means the shape has no sign of that joint there: look at it in the image. Move a joint by calling again with joints. '
                     'rig_bones are the same bones as rig.bones of sop_graph_job takes them. Hands have no finger bones.'}
    if not spec['write']:
        return dict(reply, warnings=warnings)
    joints, index = _skeleton(places, spec)
    rows = bw.body_weights(body, places)
    cover, meshes, listed, materials = None, [], [], []
    for part, read in zip(spec['parts'], reads):
        P, entry = read['points'], {'name': part['name'], 'bind': part['bind'], 'source': read['label'], 'vertices': len(read['points']),
                                    'triangles': sum(len(g) for g in read['groups'].values()) // 3}
        if part['bind'] == 'body':
            weights = [rows[body.of[starts[part['name']] + v]] for v in range(len(P))]
        elif part['bind'] == 'rigid':
            weights = [{part['bone']: 1.}] * len(P)
        elif part['bind'] == 'chains':
            weights = _chain_weights(P, part['chains'], body.height)
        else:
            cover = cover or bw.Cover(body, rows)
            weights, far = cover.garment(P, [t for g in read['groups'].values() for t in zip(g[::3], g[1::3], g[2::3])])
            entry['farthest_from_body'] = round(max(far), 4)
            if max(far) > .12 * body.height:
                warnings.append('%s hangs up to %.2f m from the body: its far parts follow the nearest limb; bind chains lets them swing' % (part['name'], max(far)))
        if any(not w for w in weights):                # points without faces
            weights = [w or {'hips': 1.} for w in weights]
        J, W = [], []
        for w in weights:
            pairs = sorted(w.items(), key=lambda item: -item[1]) + [(None, 0.)] * 4
            J += [index[j] if j else 0 for j, _ in pairs[:4]]
            W += [float(s) for _, s in pairs[:4]]
        primitives = []
        for key, group in read['groups'].items():
            primitives.append({'indices': group, 'material': len(materials)})
            materials.append(read['materials'][key])
        meshes.append({'name': part['name'], 'world': None, 'skinned': True, 'positions': [float(v) for p in P for v in p], 'normals': read['normals'],
                       'uvs': read['uvs'] if read['has_uv'] else None, 'colors': read['colours'] or None, 'primitives': primitives, 'joints': J, 'weights': W, 'targets': list(read['targets'].items())})
        listed.append(entry)
    data = glb_io.write_glb({'joints': joints, 'meshes': meshes, 'materials': materials, 'images': images.items})
    if len(data) > cs.MAX_BYTES:
        raise CompareRefused('parts', 'the file would be larger than %d bytes' % cs.MAX_BYTES)
    moved = _read_back(data, meshes)
    poses = _posed(data, spec)
    if poses and poses[0]['edges_over_double'] > .01:
        warnings.append('%s stretches a lot in %s (%.1f%% of its edges to more than double): look at the joints there' % (
            poses[0]['mesh'], poses[0]['pose'], 100 * poses[0]['edges_over_double']))
    job, digest, name = uuid.uuid4().hex, hashlib.sha256(data).hexdigest(), spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(data)
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(data), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    reply.update(written=True, job=job, file=name, sha256=digest, bytes=len(data), bones=len(joints), parts=listed, textures=len(images.items),
                 largest_move_at_rest=round(moved, 7), poses=poses[:6], warnings=warnings,
                 use='{"job", "sha256"} of this reply is a source for clothes_check, motion_check, picture_compare, review_open and compare_skinned')
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply


def _read_back(data, meshes):
    """Largest distance between a vertex as asked for and as the written file skins it at rest."""
    read, worst = cs.read_skinned(data, triangles=True), 0.
    if list(read['meshes']) != [m['name'] for m in meshes]:
        raise ValueError('the written file does not hold the expected meshes')
    for mesh in meshes:
        flat = cs._skinned(read['meshes'][mesh['name']], read['joints'])
        if len(flat) != len(mesh['positions']) or len(read['meshes'][mesh['name']]['triangles']) != sum(len(p['indices']) for p in mesh['primitives']):
            raise ValueError('the written file does not hold the expected vertices of ' + mesh['name'])
        worst = max([worst] + [abs(a - b) for a, b in zip(flat, mesh['positions'])])
    if worst > 1e-4:
        raise ValueError('the written file moves vertices at rest')
    return worst
