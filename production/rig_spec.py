"""Bounded skeleton with automatic skin weights for sop_graph_job (`rig`).

A rig is a single tree of up to 64 bones, each given by literal world-space head and tail points, plus the
polygon nodes of the job to skin: one node moved by every bone, or up to 16 parts each moved only by its listed bones. The worker builds the bones in /obj/job_rig, captures the node with Capture
Proximity, deforms it with Bone Deform and writes a skinned FBX to artifacts/rig/<name>.fbx through ROP FBX.

Python 2.7 (worker) and 3 (parent).
"""
import re

NAME = re.compile(r'^[a-z][a-z0-9_]{0,23}$')
MAX_BONES = 64
LIMIT = 50.
MIN_LENGTH = .001
KEYS = {'name', 'bones', 'skin'}
BONE_KEYS = {'id', 'parent', 'head', 'tail'}
SKIN_KEYS = {'node', 'parts', 'max_influences', 'dropoff', 'meshes'}
MESHES = ('one', 'parts')
PART_KEYS = {'node', 'bones'}
MAX_PARTS = 16
TEXT = (str, type(u''))


def _number(value, low, high, label):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError('%s must be a number from %g to %g' % (label, low, high))
    return float(value)


def _point(value, label):
    if not isinstance(value, list) or len(value) != 3:
        raise ValueError(label + ' is [x, y, z]')
    return [_number(v, -LIMIT, LIMIT, label) for v in value]


def _name(value, label):
    if not isinstance(value, TEXT) or not NAME.match(value):
        raise ValueError(label + ' is lower case, up to 24 characters')
    return str(value)


def _bones(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_BONES:
        raise ValueError('rig.bones is a list of 1 to %d bones' % MAX_BONES)
    result = []
    seen = set()
    for index, item in enumerate(value):
        if not isinstance(item, dict) or not set(item) <= BONE_KEYS or not {'id', 'head', 'tail'} <= set(item):
            raise ValueError('Each bone has id, head, tail and an optional parent')
        bone = {'id': _name(item['id'], 'Bone id'), 'head': _point(item['head'], 'head'),
                'tail': _point(item['tail'], 'tail')}
        if bone['id'] in seen:
            raise ValueError('Bone ids are distinct')
        if sum((t - h) ** 2 for h, t in zip(bone['head'], bone['tail'])) < MIN_LENGTH ** 2:
            raise ValueError('Bone %s is shorter than %g' % (bone['id'], MIN_LENGTH))
        parent = item.get('parent', '')
        if index == 0:
            if parent != '':
                raise ValueError('The first bone is the root and has no parent')
        elif parent not in seen:
            raise ValueError('Bone %s needs the id of an earlier bone as parent' % bone['id'])
        bone['parent'] = str(parent)
        seen.add(bone['id'])
        result.append(bone)
    return result


def _part(item, kinds, kind_of, bone_ids):
    if not isinstance(item, dict) or set(item) != PART_KEYS:
        raise ValueError('Each skin part has node and bones')
    node = item['node']
    if node not in kinds or kind_of(kinds[node], 'yields') != 'mesh':
        raise ValueError('A skin part reads a polygon node of the job: ' + str(node))
    bones = item['bones']
    if not isinstance(bones, list) or not bones or len(set(bones)) != len(bones) or not set(bones) <= set(bone_ids):
        raise ValueError('Skin part %s lists distinct bone ids of the rig' % node)
    return {'node': str(node), 'bones': [str(b) for b in bones]}


def _skin(value, graph, kind_of, bone_ids):
    if not isinstance(value, dict) or not set(value) <= SKIN_KEYS or len({'node', 'parts'} & set(value)) != 1:
        raise ValueError('rig.skin has node or parts, and optional max_influences, dropoff, meshes')
    kinds = dict((n['id'], n['type']) for n in graph['nodes'])
    if 'node' in value:
        parts = [_part({'node': value['node'], 'bones': list(bone_ids)}, kinds, kind_of, bone_ids)]
    else:
        if not isinstance(value['parts'], list) or not 1 <= len(value['parts']) <= MAX_PARTS:
            raise ValueError('rig.skin.parts is a list of 1 to %d parts' % MAX_PARTS)
        parts = [_part(item, kinds, kind_of, bone_ids) for item in value['parts']]
        if len(set(part['node'] for part in parts)) != len(parts):
            raise ValueError('Each skin part reads a different node')
    influences = value.get('max_influences', 2)
    if type(influences) is not int or not 1 <= influences <= 4:
        raise ValueError('max_influences is an integer from 1 to 4')
    result = {'parts': parts, 'max_influences': influences,
              'dropoff': _number(value.get('dropoff', 1.), .1, 10., 'dropoff')}
    meshes = value.get('meshes', 'one')
    if meshes not in MESHES:
        raise ValueError('rig.skin.meshes is one (a single skinned mesh) or parts (one skinned mesh per part)')
    if meshes == 'parts':
        clash = sorted(set(part['node'] for part in parts) & (set(bone_ids) | {'skin'}))
        if clash:
            raise ValueError('rig.skin.meshes parts names each mesh after its node; these nodes share a name with a '
                             'bone or "skin": ' + ', '.join(clash))
        result['meshes'] = 'parts'
    return result


def validate_rig(value, graph, kind_of):
    if not isinstance(value, dict) or not set(value) <= KEYS or not {'bones', 'skin'} <= set(value):
        raise ValueError('rig has bones, skin and an optional name')
    bones = _bones(value['bones'])
    return {'name': _name(value.get('name', 'rig'), 'rig.name'), 'bones': bones,
            'skin': _skin(value['skin'], graph, kind_of, [b['id'] for b in bones])}


def rig_schema():
    point = {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'number', 'minimum': -LIMIT, 'maximum': LIMIT}}
    name = {'type': 'string', 'pattern': NAME.pattern}
    return {'type': 'object', 'additionalProperties': False, 'required': ['bones', 'skin'],
            'description': 'Optional skeleton: one tree of up to %d bones from literal world head/tail points (the first '
                           'is the root, each other names an earlier parent) and polygon nodes of the job skinned '
                           '(each part only by its listed bones) with Capture Proximity and Bone Deform. Saved in the HIP, written as a skinned FBX '
                           '(artifacts/rig/<name>.fbx) after reopening and read back: bones, rest positions and '
                           'per-point weights must match.' % MAX_BONES,
            'properties': {'name': name,
                           'bones': {'type': 'array', 'minItems': 1, 'maxItems': MAX_BONES,
                                     'items': {'type': 'object', 'additionalProperties': False,
                                               'required': ['id', 'head', 'tail'],
                                               'properties': {'id': name, 'parent': name, 'head': point, 'tail': point}}},
                           'skin': {'type': 'object', 'additionalProperties': False,
                                    'description': 'node (moved by every bone) or parts: up to %d polygon nodes, '
                                                   'each moved only by its listed bones' % MAX_PARTS,
                                    'properties': {'node': {'type': 'string'},
                                                   'parts': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PARTS,
                                                             'items': {'type': 'object', 'additionalProperties': False,
                                                                       'required': ['node', 'bones'],
                                                                       'properties': {'node': {'type': 'string'},
                                                                                      'bones': {'type': 'array', 'minItems': 1, 'maxItems': MAX_BONES,
                                                                                                'items': name}}}},
                                                   'max_influences': {'type': 'integer', 'minimum': 1, 'maximum': 4},
                                                   'dropoff': {'type': 'number', 'minimum': .1, 'maximum': 10},
                                                   'meshes': {'type': 'string', 'enum': list(MESHES), 'default': 'one',
                                                               'description': 'one: every part in one skinned mesh "skin"; '
                                                                              'parts: one skinned mesh per part, named '
                                                                              'after its node (a game can show or hide '
                                                                              'each, and assembly_job reads the names)'}}}}}
