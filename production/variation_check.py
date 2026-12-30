"""variation_check: one model in several shapes and expressions against its base, in one report.  No Houdini, no job budget.

  states       other files with the same points and faces, or morph values of a file (a body type at 0, 50, 100 %)
  expressions  morph values tried on the base and on every state
  identical    a state that must be the base exactly (strength 0): points, normals, uv, weights, morphs, faces, joints
  fixed        faces that must stay where they are
  attachments  a part that sits on a surface must keep its place on it: no gap, no sinking in, no sliding
  crossings    faces that go through each other: new, continued, resolved, told apart into meant overlaps at joints and surfaces
               that are pierced, with the face numbers of the file
  eyes         does an eye close, alone and together with other expressions; do the lids keep their depth, the iris its shape
  combine      expressions put on together, every one of a list with every one of another
  sway         collision shapes of spring bones: do they still fit the body, and do chains start inside them
A state is set against the base, an expression of a state against the same expression of the base, so what is reported comes from the
state.  An expression of the base is set against the base without it.  Everything is at the rest pose.  Python 3 (parent).
"""
import math
import re
import time

import compare_skinned as cs
import picture_views as pv
from compare_skinned import CompareRefused, _apply, _number
from eye_view import Eye
from crossing_places import Region, changes, crossed, places
from glb_io import compose, multiply
from surface_query import Surface

MAX_STATES = 16
MAX_EXPRESSIONS = 32
MAX_ROWS = 96
MAX_CHECKS = 16
MAX_JOINTS = 16
MAX_TRIANGLES = 1500000
MAX_VERTICES = 1500000
MAX_REGION = 600000
MAX_COLLIDERS = 64
MAX_CHAINS = 32
MAX_LISTED = 40          # places of one check
MAX_PAIRS = 5000
ALL_PAIRS = 40000        # of a whole reply
SECONDS = 200            # no new row that would pass this: clients wait 300 s at most
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}\Z')
STATUSES = ('new', 'continued', 'resolved')
KEYS = {'base', 'states', 'expressions', 'fixed', 'attachments', 'crossings', 'sway', 'tolerance', 'pairs', 'eyes', 'combine'}


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    name = {'type': 'string', 'pattern': NAME.pattern.replace(r'\Z', '$')}
    box = {'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False, 'properties': {'low': vec, 'high': vec}}
    number = lambda low, high, text, **more: dict({'type': 'number', 'minimum': low, 'maximum': high, 'description': text}, **more)
    region = lambda text: {'type': 'object', 'minProperties': 1, 'additionalProperties': False, 'description': text + '; places are those of the base without expression', 'properties': {
        'meshes': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 64},
        'box': dict(box, description='only faces whose middle lies in it (metres)'),
        'faces': {'type': 'array', 'minItems': 1, 'maxItems': 2000, 'description': 'ranges [first, last] of face numbers; needs one mesh in meshes for a .glb',
                  'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}}}}
    morphs = {'type': 'object', 'minProperties': 1, 'maxProperties': 64, 'additionalProperties': {'type': 'number', 'minimum': -10, 'maximum': 10}, 'description': 'morph name: strength; the others are 0'}
    collider = {'type': 'object', 'required': ['bone', 'shape', 'radius'], 'additionalProperties': False, 'properties': {
        'bone': {'type': 'string', 'maxLength': 128}, 'shape': {'type': 'string', 'enum': ['sphere', 'capsule']}, 'radius': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 100},
        'center': vec, 'start': vec, 'end': vec}}
    colliders = {'type': 'array', 'items': collider, 'minItems': 1, 'maxItems': MAX_COLLIDERS,
                 'description': 'as export.colliders of assembly_job, world places at rest in this state; default: those the .glb holds (assembly_job, or VRMC_springBone)'}
    source = {'file': {'type': 'string', 'maxLength': 96}, 'job': {'type': 'string', 'pattern': cs.JOB.pattern}, 'sha256': {'type': 'string', 'pattern': cs.HEX.pattern}}
    checks = lambda required, text, **fields: {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHECKS, 'description': text,
                                               'items': {'type': 'object', 'required': ['name'] + required, 'additionalProperties': False, 'properties': dict({'name': name}, **fields)}}
    return {'type': 'object', 'required': ['base'], 'additionalProperties': False, 'properties': {
        'base': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'description': 'the .glb or .obj everything is compared with (import folder or an earlier job)',
                 'properties': dict(source, morphs=morphs, colliders=colliders)},
        'states': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STATES, 'description': 'other shapes with the same points and faces: a file, or morphs of the base file, or both', 'items': {
            'type': 'object', 'required': ['name'], 'additionalProperties': False, 'properties': dict(
                {'name': name}, **dict(source, morphs=morphs, colliders=colliders, identical={'type': 'boolean', 'default': False, 'description': 'this state must be the base exactly, such as strength 0'}))}},
        'expressions': {'type': 'object', 'minProperties': 1, 'maxProperties': MAX_EXPRESSIONS, 'description': 'name: {morph: strength}, or name: true for the morph of that name at 1; tried on the base and every state',
                        'additionalProperties': {'oneOf': [{'type': 'boolean', 'const': True}, morphs]}},
        'combine': {'type': 'object', 'required': ['each', 'with'], 'additionalProperties': False, 'description': 'every expression of each added to every one of with, as extra rows "a + b" (a blink during a smile)', 'properties': dict(
            (k, {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': MAX_EXPRESSIONS, 'description': 'names of expressions'}) for k in ('each', 'with'))},
        'eyes': checks(['eye', 'skin', 'closed_by'], 'eyes that must close and keep their iris', eye=region('what is seen of the eye when it is open: the eyeball, or the faces a painted eye lies on'),
                       skin=region('what covers it: the face with its lids; faces of eye do not count'), iris=region('the iris (with pupil); its shape is checked while it can be seen'),
                       closed_by={'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 16,
                                  'description': 'every morph that closes this eye at 1 ("blink", "blinkLeft", a smile with closed eyes): where their strengths add up to 1 or more the eye must be closed'},
                       front=dict(vec, description='from the face to the viewer; default [0, 0, 1]'),
                       open=number(0, 1, 'share of the open eye that may stay visible when closed', default=.01),
                       depth=number(0, 10, 'metres the closed lid may lie before or behind the lid of the closing morph alone', default=.001),
                       stretch=number(0, 10, 'share an edge of the iris may get longer or shorter', default=.1)),
        'fixed': checks(['region'], 'faces that must not move in any state or expression', region=region('the faces'), tolerance=number(0, 10, 'metres; default tolerance')),
        'attachments': checks(['part', 'on'], 'parts that must keep their place on a surface that changes', part=region('the part; its points within reach of the surface at rest count'),
                              on=region('the surface it sits on'), reach=number(1e-6, 10, 'metres; default 1 % of the size of the model'),
                              tolerance=number(0, 10, 'metres a point may leave its place on the surface', default=.001)),
        'crossings': checks(['a'], 'faces that go through each other', a=region('one side'), b=region('the other side; without it, a against itself'),
                            joints={'type': 'array', 'minItems': 1, 'maxItems': MAX_JOINTS, 'description': 'places where the overlap is meant, such as a neck plugged into a body: both faces lie there in the base', 'items': {
                                'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False, 'properties': dict(box['properties'], depth=number(0, 100, 'metres it may go in; without it any depth is right'))}},
                            touch=number(0, 1, 'metres a face may stick through and still only touch; default 1e-5 of the size of the model'),
                            deeper=number(0, 10, 'metres a crossing of the base may get deeper', default=.001)),
        'sway': {'type': 'object', 'additionalProperties': False, 'description': 'the collision shapes of spring bones ({} for all defaults)', 'properties': {
            'on': region('the body the shapes stand for; without it their fit is not measured'),
            'chains': {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHAINS, 'description': 'default: the springs of VRMC_springBone', 'items': {
                'type': 'object', 'required': ['joints'], 'additionalProperties': False, 'properties': {
                    'joints': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 64}, 'radius': number(0, 10, 'metres around each joint', default=0)}}},
            'tolerance': number(0, 10, 'metres a shape may fit worse than in the base', default=.005)}},
        'tolerance': number(0, 1, 'metres a fixed point may move', default=1e-5),
        'pairs': {'type': 'integer', 'minimum': 0, 'maximum': MAX_PAIRS, 'default': 200, 'description': 'pairs of face numbers listed per check and status (new, continued, resolved)'}}}


def _object(value, where, required, optional=()):
    if not isinstance(value, dict) or set(value) - set(required) - set(optional) or not set(required) <= set(value):
        raise CompareRefused(where, 'takes %s%s' % (', '.join(sorted(required)), ('; optional ' + ', '.join(sorted(optional))) if optional else ''))


def _name(value, where, seen):
    if not isinstance(value, str) or not NAME.match(value) or value in seen:
        raise CompareRefused(where, 'needs a name of its own: up to 48 letters, digits, spaces or _.-')
    seen.add(value)
    return value


def _box(value, where):
    low, high = (pv.vector(value[k], 3, -1e6, 1e6, '%s.%s' % (where, k)) for k in ('low', 'high'))
    if not all(p < q for p, q in zip(low, high)):
        raise CompareRefused(where, 'low must lie below high on every axis')
    return low, high


def _region(value, where):
    _object(value, where, (), ('meshes', 'box', 'faces'))
    if not value:
        raise CompareRefused(where, 'needs meshes, box or faces')
    out = {'where': where, 'meshes': None, 'box': None, 'faces': None}
    if 'meshes' in value:
        names = value['meshes']
        if not isinstance(names, list) or not 1 <= len(names) <= 64 or not all(isinstance(n, str) and cs.MESH_NAME.match(n) for n in names):
            raise CompareRefused(where + '.meshes', 'needs 1 to 64 mesh names')
        out['meshes'] = names
    if 'box' in value:
        _object(value['box'], where + '.box', ('low', 'high'))
        out['box'] = _box(value['box'], where + '.box')
    if 'faces' in value:
        rows = value['faces']
        if not isinstance(rows, list) or not 1 <= len(rows) <= 2000 or not all(isinstance(r, list) and len(r) == 2 and all(type(v) is int and v >= 0 for v in r) and r[0] <= r[1] for r in rows):
            raise CompareRefused(where + '.faces', 'needs ranges [first, last] of face numbers')
        out['faces'] = rows
    return out


def _morphs(value, where):
    if not isinstance(value, dict) or not 1 <= len(value) <= 64:
        raise CompareRefused(where, 'needs {morph name: strength}')
    return dict((str(k), pv.vector([v], 1, -10, 10, '%s.%s' % (where, str(k)[:60]))[0]) for k, v in value.items())


def _colliders(value, where):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_COLLIDERS:
        raise CompareRefused(where, 'needs 1 to %d shapes' % MAX_COLLIDERS)
    out = []
    for n, item in enumerate(value):
        here = '%s[%d]' % (where, n)
        shape = item.get('shape') if isinstance(item, dict) else None
        ends = {'sphere': ('center',), 'capsule': ('start', 'end')}.get(shape if isinstance(shape, str) else None)
        if not ends:
            raise CompareRefused(here + '.shape', 'needs sphere or capsule')
        _object(item, here, ('bone', 'shape', 'radius') + ends)
        if not isinstance(item['bone'], str) or not cs.MESH_NAME.match(item['bone']):
            raise CompareRefused(here + '.bone', 'needs the name of a joint')
        out.append({'bone': item['bone'], 'shape': shape, 'radius': pv.vector([item['radius']], 1, 1e-6, 100, here + '.radius')[0],
                    'ends': [pv.vector(item[k], 3, -1e6, 1e6, here + '.' + k) for k in ends]})
    return out


def _checks(args, key, required, optional):
    rows, seen = args.get(key, []), set()
    if key in args and (not isinstance(rows, list) or not 1 <= len(rows) <= MAX_CHECKS):
        raise CompareRefused(key, 'needs 1 to %d entries' % MAX_CHECKS)
    for n, row in enumerate(rows):
        where = '%s[%d]' % (key, n)
        _object(row, where, ('name',) + required, optional)
        yield where, row, {'name': _name(row['name'], where + '.name', seen)}


def _model(value, where, extra=()):
    """(source or None, morphs, colliders)"""
    given = dict((k, value[k]) for k in ('file', 'job', 'sha256') if k in value)
    return {'source': pv.source(given, where, pv.FILE, '.glb or .obj') if given else None, 'morphs': _morphs(value['morphs'], where + '.morphs') if 'morphs' in value else {},
            'colliders': _colliders(value['colliders'], where + '.colliders') if 'colliders' in value else None}


def validate(args):
    _object(args, '', ('base',), KEYS - {'base'})
    _object(args['base'], 'base', ('sha256',), ('file', 'job', 'morphs', 'colliders'))
    pairs = args.get('pairs', 200)
    if type(pairs) is not int or not 0 <= pairs <= MAX_PAIRS:
        raise CompareRefused('pairs', 'needs a whole number from 0 to %d' % MAX_PAIRS)
    spec = {'base': _model(args['base'], 'base'), 'states': [], 'expressions': {}, 'fixed': [], 'attachments': [], 'crossings': [], 'eyes': [], 'parts': {}, 'sway': None,
            'tolerance': _number(args.get('tolerance'), 0, 1, 1e-5, 'tolerance'), 'pairs': pairs}
    rows, seen = args.get('states', []), {'base'}
    if 'states' in args and (not isinstance(rows, list) or not 1 <= len(rows) <= MAX_STATES):
        raise CompareRefused('states', 'needs 1 to %d states' % MAX_STATES)
    for n, row in enumerate(rows):
        where = 'states[%d]' % n
        _object(row, where, ('name',), ('file', 'job', 'sha256', 'morphs', 'colliders', 'identical'))
        if type(row.get('identical', False)) is not bool:
            raise CompareRefused(where + '.identical', 'needs true or false')
        one = dict(_model(row, where), name=_name(row['name'], where + '.name', seen), identical=row.get('identical', False), where=where)
        if not (one['source'] or one['morphs'] or one['colliders']):
            raise CompareRefused(where, 'needs a file or job with sha256, morphs or colliders: what is different in it')
        spec['states'].append(one)
    if 'expressions' in args:
        wanted = args['expressions']
        if not isinstance(wanted, dict) or not 1 <= len(wanted) <= MAX_EXPRESSIONS:
            raise CompareRefused('expressions', 'needs 1 to %d names' % MAX_EXPRESSIONS)
        for name, value in wanted.items():
            _name(name, 'expressions', set())
            spec['expressions'][name] = {name: 1.} if value is True else _morphs(value, 'expressions.' + name)
    if 'combine' in args:
        _object(args['combine'], 'combine', ('each', 'with'))
        for key in ('each', 'with'):
            names = args['combine'][key]
            if not isinstance(names, list) or not 1 <= len(names) <= MAX_EXPRESSIONS or not all(isinstance(n, str) and n in spec['expressions'] for n in names):
                raise CompareRefused('combine.' + key, 'needs names of expressions: ' + (', '.join(spec['expressions']) or 'none are given'))
        for one in args['combine']['each']:
            for two in args['combine']['with']:
                if one != two and not any(set(p) == {one, two} for p in spec['parts'].values()):
                    whole = '%s + %s' % (one, two)
                    spec['parts'][whole] = one, two
                    a, b = spec['expressions'][one], spec['expressions'][two]
                    spec['expressions'][whole] = dict((k, a.get(k, 0.) + b.get(k, 0.)) for k in list(a) + [k for k in b if k not in a])
    if (len(spec['states']) + 1) * (len(spec['expressions']) + 1) - 1 > MAX_ROWS:
        raise CompareRefused('expressions', 'states times expressions give more than %d rows: check them in several calls' % MAX_ROWS)
    for where, row, out in _checks(args, 'fixed', ('region',), ('tolerance',)):
        spec['fixed'].append(dict(out, region=_region(row['region'], where + '.region'), tolerance=_number(row.get('tolerance'), 0, 10, spec['tolerance'], where + '.tolerance')))
    for where, row, out in _checks(args, 'attachments', ('part', 'on'), ('reach', 'tolerance')):
        spec['attachments'].append(dict(out, where=where, part=_region(row['part'], where + '.part'), on=_region(row['on'], where + '.on'), reach=_number(row.get('reach'), 1e-6, 10, None, where + '.reach'),
                                        tolerance=_number(row.get('tolerance'), 0, 10, .001, where + '.tolerance')))
    for where, row, out in _checks(args, 'crossings', ('a',), ('b', 'joints', 'touch', 'deeper')):
        joints = row.get('joints', [])
        if not isinstance(joints, list) or 'joints' in row and not 1 <= len(joints) <= MAX_JOINTS:
            raise CompareRefused(where + '.joints', 'needs 1 to %d places' % MAX_JOINTS)
        out['joints'] = []
        for n, joint in enumerate(joints):
            here = '%s.joints[%d]' % (where, n)
            _object(joint, here, ('low', 'high'), ('depth',))
            out['joints'].append((_box(joint, here), _number(joint.get('depth'), 0, 100, math.inf, here + '.depth')))
        spec['crossings'].append(dict(out, where=where, a=_region(row['a'], where + '.a'), b=_region(row['b'], where + '.b') if 'b' in row else None,
                                      touch=_number(row.get('touch'), 0, 1, None, where + '.touch'), deeper=_number(row.get('deeper'), 0, 10, .001, where + '.deeper')))
    for where, row, out in _checks(args, 'eyes', ('eye', 'skin', 'closed_by'), ('iris', 'front', 'open', 'depth', 'stretch')):
        names = row['closed_by']
        if not isinstance(names, list) or not 1 <= len(names) <= 16 or not all(isinstance(n, str) and n for n in names) or len(set(names)) < len(names):
            raise CompareRefused(where + '.closed_by', 'needs 1 to 16 names of morphs')
        front = pv.vector(row.get('front', [0, 0, 1]), 3, -1e6, 1e6, where + '.front')
        if math.hypot(*front) < 1e-9:
            raise CompareRefused(where + '.front', 'needs a direction')
        spec['eyes'].append(dict(out, where=where, closed_by=names, front=front, eye=_region(row['eye'], where + '.eye'), skin=_region(row['skin'], where + '.skin'),
                                 iris=_region(row['iris'], where + '.iris') if 'iris' in row else None, open=_number(row.get('open'), 0, 1, .01, where + '.open'),
                                 depth=_number(row.get('depth'), 0, 10, .001, where + '.depth'), stretch=_number(row.get('stretch'), 0, 10, .1, where + '.stretch')))
    if 'sway' in args:
        value = args['sway']
        _object(value, 'sway', (), ('on', 'chains', 'tolerance'))
        spec['sway'] = {'on': _region(value['on'], 'sway.on') if 'on' in value else None, 'chains': None, 'tolerance': _number(value.get('tolerance'), 0, 10, .005, 'sway.tolerance')}
        if 'chains' in value:
            if not isinstance(value['chains'], list) or not 1 <= len(value['chains']) <= MAX_CHAINS:
                raise CompareRefused('sway.chains', 'needs 1 to %d chains' % MAX_CHAINS)
            spec['sway']['chains'] = []
            for n, chain in enumerate(value['chains']):
                here = 'sway.chains[%d]' % n
                _object(chain, here, ('joints',), ('radius',))
                if not isinstance(chain['joints'], list) or not 1 <= len(chain['joints']) <= 64 or not all(isinstance(j, str) and cs.MESH_NAME.match(j) for j in chain['joints']):
                    raise CompareRefused(here + '.joints', 'needs 1 to 64 joint names')
                radius = _number(chain.get('radius'), 0, 10, 0., here + '.radius')
                spec['sway']['chains'].append([(j, radius) for j in chain['joints']])
    if not (spec['fixed'] or spec['attachments'] or spec['crossings'] or spec['eyes'] or spec['sway'] or any(s['identical'] for s in spec['states'])):
        raise CompareRefused('', 'needs something to check: identical in a state, fixed, attachments, crossings, eyes or sway')
    if not spec['states'] and not spec['expressions'] and not spec['crossings']:
        raise CompareRefused('states', 'needs states or expressions to compare with the base')
    return spec


# ---- files ----------------------------------------------------------------------------------------------------------

class File(object):
    """Points at rest, triangles and what identical compares of one .glb or .obj."""

    def __init__(self, data, label, where):
        self.label, self.where, self.starts, self.read = label, where, {}, None
        try:
            (self._glb if data[:4] == b'glTF' else self._obj)(data)
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise CompareRefused(where, 'the model cannot be read: %s' % (str(error)[:200] or type(error).__name__))
        if not self.triangles or len(self.triangles) > MAX_TRIANGLES:
            raise CompareRefused(where, 'needs 1 to %d triangles, and has %d' % (MAX_TRIANGLES, len(self.triangles)))
        if any(not math.isfinite(v) for p in self.rest for v in p):
            raise CompareRefused(where, 'has points without a usable place')

    def _obj(self, data):
        from review_mesh import obj_parts
        points, faces, objects, names = obj_parts(data, MAX_TRIANGLES, MAX_VERTICES)
        self.rest, self.names, self.meshes, self.targets = points, names or ['model'], [], {}
        self.triangles, self.mesh_of, self.face_of = [], [], []
        for n, (face, item) in enumerate(zip(faces, objects)):
            for k in range(1, len(face) - 1):
                self.triangles.append((face[0], face[k], face[k + 1]))
                self.mesh_of.append(item)
                self.face_of.append(n)
        lines = {b'vt': [], b'vn': [], b'f': []}
        for line in data.splitlines():
            fields = line.split(b'#')[0].split()
            if fields and fields[0] in lines:
                lines[fields[0]].append(fields[1:])
        self.parts = {'points': [c for p in points for c in p], 'uv': lines[b'vt'], 'normals': lines[b'vn'], 'faces': lines[b'f']}

    def _glb(self, data):
        read = cs.read_skinned(data, triangles=True, most=MAX_VERTICES)
        self.read, self.rest, self.names, self.meshes, self.targets = read, [], [], [], {}
        self.triangles, self.mesh_of, self.face_of = [], [], []
        self.parts = {}
        for name, mesh in read['meshes'].items():
            start, flat, index = len(self.rest), cs._skinned(mesh, read['joints']), mesh.get('triangles') or []
            self.rest += [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
            self.triangles += [(start + index[i], start + index[i + 1], start + index[i + 2]) for i in range(0, len(index) - 2, 3)]
            self.mesh_of += [len(self.names)] * (len(index) // 3)
            self.face_of += range(len(index) // 3)
            self.names.append(name)
            self.meshes.append((start, mesh))
            for target, values in mesh['targets'].items():
                self.targets.setdefault(target, []).append((start, mesh, values))
            for part, value in (('points', mesh['P']), ('normals', mesh['N']), ('uv', mesh['UV']), ('weights', mesh['influences']), ('faces', index), ('colours', mesh.get('colours')),
                                ('place', mesh['world']), ('morphs', mesh['targets'])):
                self.parts['%s of %s' % (part, name)] = value
        self.parts['joints'] = dict((n, (j['world'], j['inverse_bind'], j['parent'])) for n, j in read['joints'].items())
        for node in read['nodes']:
            if 'mesh' not in node:
                continue
            rows, count = [], 0
            for primitive in read['document']['meshes'][node['mesh']].get('primitives', []):
                if primitive.get('mode', 4) == 4:
                    rows.append(count)
                    accessor = primitive['indices'] if 'indices' in primitive else primitive['attributes']['POSITION']
                    count += read['document']['accessors'][accessor]['count'] // 3
            if len(rows) > 1:
                mesh = read['document']['meshes'][node['mesh']]
                self.starts[mesh.get('name') or node.get('name') or 'mesh_%d' % node['mesh']] = rows

    def missing(self, morphs):
        return sorted(m for m in morphs if m not in self.targets)

    def placed(self, morphs):
        """The points with these morphs; only what a morph moves is worked out again."""
        moves = {}
        for name, strength in morphs.items():
            for start, mesh, values in self.targets.get(name, ()) if strength else ():
                own = moves.setdefault(start, (mesh, {}))[1]
                for v in range(len(values) // 3):
                    d = values[3 * v:3 * v + 3]
                    if d[0] or d[1] or d[2]:
                        old = own.get(v, (0., 0., 0.))
                        own[v] = tuple(p + strength * q for p, q in zip(old, d))
        if not moves:
            return self.rest
        out = list(self.rest)
        for start, (mesh, own) in moves.items():
            rows = sorted(own)
            part = {'skinned': mesh['skinned'], 'world': mesh['world'], 'P': [p + q for v in rows for p, q in zip(mesh['P'][3 * v:3 * v + 3], own[v])],
                    'influences': [mesh['influences'][v] for v in rows] if mesh['skinned'] else []}
            flat = cs._skinned(part, self.read['joints'])
            for k, v in enumerate(rows):
                out[start + v] = tuple(flat[3 * k:3 * k + 3])
        return out

    def same_faces(self, other):
        """Why the points and faces cannot be set against another file, or None."""
        if len(self.rest) != len(other.rest):
            return 'has %d points, the base %d' % (len(self.rest), len(other.rest))
        if self.names != other.names:
            return 'has the meshes %s, the base %s' % (', '.join(self.names[:12]), ', '.join(other.names[:12]))
        if self.triangles != other.triangles or self.mesh_of != other.mesh_of:
            return 'has other faces than the base, or another order of points'
        return None

    def nodes(self):
        """{node name: world matrix}"""
        if self.read is None:
            return {}
        nodes, up, known, out = self.read['nodes'], self.read['parents'], {}, {}
        def world(i):
            if i not in known:
                known[i] = compose(nodes[i]) if i not in up else multiply(world(up[i]), compose(nodes[i]))
            return known[i]
        for i, node in enumerate(nodes):
            out.setdefault(node.get('name', 'node_%d' % i), world(i))
        return out

    def _spring(self):
        value = ((self.read or {}).get('document') or {}).get('extensions', {})
        value = value.get('VRMC_springBone') if isinstance(value, dict) else None
        return value if isinstance(value, dict) else {}

    def colliders(self):
        """Shapes the file holds, in world places."""
        out, worlds = [], self.nodes()
        nodes = self.read['nodes'] if self.read else []
        name = lambda i: nodes[i].get('name', 'node_%d' % i)
        def add(bone, shape, radius, ends):
            if len(out) >= MAX_COLLIDERS:
                raise CompareRefused(self.where, 'holds more than %d collision shapes' % MAX_COLLIDERS)
            out.append({'bone': bone, 'shape': shape, 'radius': float(radius), 'ends': [_apply(worlds[bone], [float(v) for v in e]) for e in ends]})
        try:
            for i, node in enumerate(nodes):
                extras = node.get('extras')
                for c in extras.get('colliders') or () if isinstance(extras, dict) else ():
                    add(name(i), c['shape'], c['radius'], [c['offset'], c['tail']] if c['shape'] == 'capsule' else [c['offset']])
            for c in self._spring().get('colliders') or ():
                shape, one = list(c['shape'].items())[0]
                if shape in ('sphere', 'capsule'):
                    add(name(c['node']), shape, one.get('radius', 0.), [one.get('offset', (0, 0, 0))] + ([one.get('tail', (0, 0, 0))] if shape == 'capsule' else []))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise CompareRefused(self.where, 'holds collision shapes that cannot be read; give them as colliders')
        return out

    def springs(self):
        nodes = self.read['nodes'] if self.read else []
        try:
            return [[(nodes[j['node']].get('name', 'node_%d' % j['node']), float(j.get('hitRadius', 0.))) for j in s['joints']] for s in self._spring().get('springs') or ()]
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise CompareRefused(self.where, 'holds springs that cannot be read; give sway.chains')


def differences(base, other):
    """[what is not exactly the same] of two files."""
    out = []
    for part in list(base.parts) + [p for p in other.parts if p not in base.parts]:
        one, two = base.parts.get(part), other.parts.get(part)
        if one == two:
            continue
        entry = {'what': part}
        if one is None or two is None:
            entry['only_in'] = 'base' if two is None else 'state'
        elif part.startswith(('points', 'normals', 'uv')) and len(one) == len(two) and one and type(one[0]) is float:
            width = 2 if part.startswith('uv') else 3
            rows = [v for v in range(len(one) // width) if one[width * v:width * v + width] != two[width * v:width * v + width]]
            worst = max(rows, key=lambda v: math.dist(one[width * v:width * v + width], two[width * v:width * v + width]))
            entry.update(vertices=len(rows), first_vertex=rows[0], largest=math.dist(one[width * worst:width * worst + width], two[width * worst:width * worst + width]), largest_vertex=worst)
        elif isinstance(one, (list, tuple)) and len(one) != len(two):
            entry['count'] = [len(one), len(two)]
        elif isinstance(one, dict):
            entry['names'] = sorted(k for k in set(one) | set(two) if one.get(k) != two.get(k))[:12]
        elif isinstance(one, list):
            rows = [v for v, (p, q) in enumerate(zip(one, two)) if p != q]
            entry.update(entries=len(rows), first=rows[0])
        out.append(entry)
    return out


# ---- the checks -----------------------------------------------------------------------------------------------------

def _faces(model, P, spec):
    """Triangle numbers of a region."""
    where, chosen, ranges = spec['where'], None, spec['faces']
    if spec['meshes']:
        unknown = sorted(set(spec['meshes']) - set(model.names))
        if unknown:
            raise CompareRefused(where + '.meshes', 'the model has no mesh %s; it has %s' % (', '.join(unknown), ', '.join(model.names[:40])))
        chosen = set(k for k, n in enumerate(model.names) if n in spec['meshes'])
    if ranges and model.read is not None and len(model.names) > 1 and (not chosen or len(chosen) > 1):
        raise CompareRefused(where + '.faces', 'needs exactly one mesh in meshes: every mesh of a .glb counts its faces from 0')
    wanted = None
    if ranges:
        most = max(model.face_of)
        wanted = bytearray(most + 1)
        for first, last in ranges:
            for n in range(first, min(last, most) + 1):
                wanted[n] = 1
    out, box = [], spec['box']
    for t, corners in enumerate(model.triangles):
        if chosen is not None and model.mesh_of[t] not in chosen or wanted is not None and not wanted[model.face_of[t]]:
            continue
        if box:
            a, b, c = (P[v] for v in corners)
            if not all(box[0][k] <= (a[k] + b[k] + c[k]) / 3. <= box[1][k] for k in range(3)):
                continue
        out.append(t)
    if not out:
        raise CompareRefused(where, 'no faces are there')
    return out


def _vertex(model, v):
    """{mesh, vertex}: numbers as the file has them."""
    for (start, _), name in reversed(list(zip(model.meshes, model.names))):
        if v >= start:
            return {'mesh': name, 'vertex': v - start}
    return {'vertex': v}


class Fixed(object):
    def __init__(self, model, P, spec):
        self.spec, self.model, self.P = spec, model, P
        self.points = sorted(set(v for t in _faces(model, P, spec['region']) for v in model.triangles[t]))

    def check(self, P):
        way, worst, moved = 0., None, 0
        for v in self.points:
            if P[v] != self.P[v]:
                size = math.dist(P[v], self.P[v])
                moved += size > self.spec['tolerance']
                if size > way:
                    way, worst = size, v
        out = {'name': self.spec['name'], 'ok': not moved, 'largest_move': way}
        if moved:
            out.update(moved_points=moved, of=len(self.points), at=_vertex(self.model, worst))
        return out


class Attachment(object):
    """Every point of the part near the surface keeps its place on it: a face, the shares of its corners, and a height."""

    def __init__(self, model, P, spec, size):
        self.spec, self.model, self.held = spec, model, []
        part, on = _faces(model, P, spec['part']), _faces(model, P, spec['on'])
        if set(part) & set(on):
            raise CompareRefused(spec['where'], 'part and on share faces')
        numbers = sorted(set(v for t in on for v in model.triangles[t]))
        index = dict((v, k) for k, v in enumerate(numbers))
        surface = Surface([P[v] for v in numbers], [tuple(index[v] for v in model.triangles[t]) for t in on])
        reach = spec['reach'] or .01 * size
        surface.place([P[v] for v in numbers], max(2. * surface.edge, size / 200., 1e-9))
        for v in sorted(set(v for t in part for v in model.triangles[t])):
            got = surface.nearest(P[v], reach)
            if got:
                corners = tuple(numbers[k] for k in surface.triangles[got[1]])
                self.held.append((v, corners, got[2], self._local(P, P[v], corners, got[2])))
        if not self.held:
            raise CompareRefused(spec['where'], 'no point of the part lies within %g m of the surface: raise reach' % reach)

    @staticmethod
    def _local(P, p, corners, bary):
        """(place on the surface, along an edge, across it, height) of a point beside a face."""
        a, b, c = (P[v] for v in corners)
        u, v = [q - r for q, r in zip(b, a)], [q - r for q, r in zip(c, a)]
        n = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
        size, along = math.hypot(*n) or 1., math.hypot(*u) or 1.
        n, e = [q / size for q in n], [q / along for q in u]
        f = n[1] * e[2] - n[2] * e[1], n[2] * e[0] - n[0] * e[2], n[0] * e[1] - n[1] * e[0]
        d = [r - sum(w * q[k] for w, q in zip(bary, (a, b, c))) for k, r in enumerate(p)]
        return tuple(sum(q * r for q, r in zip(d, axis)) for axis in (e, f, n))

    def check(self, P):
        worst, off, heights, slide = None, 0, [], 0.
        largest = -1.
        for v, corners, bary, old in self.held:
            new = self._local(P, P[v], corners, bary)
            way, height = math.dist(new, old), new[2] - old[2]
            off += way > self.spec['tolerance']
            heights.append(height)
            slide = max(slide, math.hypot(new[0] - old[0], new[1] - old[1]))
            if way > largest:
                largest, worst = way, v
        out = {'name': self.spec['name'], 'ok': not off, 'largest_shift': largest, 'points': len(self.held)}
        if off:
            out.update(shifted_points=off, lifted=max(0., max(heights)), sunk=max(0., -min(heights)), slid=slide, at=_vertex(self.model, worst))
        return out


class Crossing(object):
    def __init__(self, model, P, spec, size, pairs):
        self.spec, self.model, self.base, self.limit = spec, model, P, pairs
        self.touch = spec['touch'] if spec['touch'] is not None else 1e-5 * size
        a = _faces(model, P, spec['a'])
        b = _faces(model, P, spec['b']) if spec['b'] else None
        if b and set(a) & set(b):
            raise CompareRefused(spec['where'], 'a and b share faces: leave b out to look for a crossing itself')
        if len(a) + len(b or ()) > MAX_REGION:
            raise CompareRefused(spec['where'], 'has %d triangles, more than %d: name fewer meshes or a box' % (len(a) + len(b or ()), MAX_REGION))
        self.a, self.b = Region(P, model.triangles, a), Region(P, model.triangles, b) if b else None

    def joint(self, P, pair, at):
        """Number of the joint both faces cross in, by where that place of each face lies in the base; None: a surface is pierced."""
        spots = []
        for t in pair:
            corners = self.model.triangles[t]
            a, b, c = (P[v] for v in corners)
            u, v, w = ([p - q for p, q in zip(r, a)] for r in (b, c, at))
            dot = lambda x, y: sum(p * q for p, q in zip(x, y))
            uu, uv, vv, wu, wv = dot(u, u), dot(u, v), dot(v, v), dot(w, u), dot(w, v)
            under = uu * vv - uv * uv
            one, two = ((vv * wu - uv * wv) / under, (uu * wv - uv * wu) / under) if under > 0. else (0., 0.)
            spots.append([sum(s * self.base[k][n] for s, k in zip((1. - one - two, one, two), corners)) for n in range(3)])
        for n, ((low, high), _) in enumerate(self.spec['joints']):
            if all(l <= s <= h for spot in spots for l, s, h in zip(low, spot, high)):
                return n
        return None

    def look(self, P):
        """{joint number or None: ([Place], {pair})} of one pose."""
        (found, cuts), kinds = crossed(P, self.a, self.b, self.touch), {}
        for pair, got in found.items():
            kinds.setdefault(self.joint(P, pair, got[0]) if self.spec['joints'] else None, {})[pair] = got
        return dict((kind, (places(P, self.a, self.b, rows, cuts), set(rows))) for kind, rows in kinds.items())

    def _numbers(self, pairs, room):
        """[{meshes, faces: [[face of a, face of b]]}] with the numbers of the file, and how many are left out."""
        rows, model = {}, self.model
        seen = set(tuple((model.mesh_of[t], model.face_of[t]) for t in pair) for pair in pairs)
        listed = sorted(seen)[:room]
        for (m, p), (n, q) in listed:
            rows.setdefault((m, n), []).append([p, q])
        return [{'meshes': [model.names[m], model.names[n]], 'faces': faces} for (m, n), faces in rows.items()], len(seen) - len(listed), len(listed)

    def _place(self, status, old, new, before, after, joint):
        shown = new or old
        deepest = max(shown, key=lambda p: p.depth)
        pairs = [(self.model.names[self.model.mesh_of[p]], self.model.names[self.model.mesh_of[q]]) for p, q in deepest.pairs[:1]][0]
        entry = {'status': status, 'kind': 'surface' if joint is None else 'joint', 'meshes': list(pairs), 'at': [round(v, 5) for v in deepest.at]}
        for key, rows in (('depth_before', old), ('depth', new)):
            if rows:
                entry[key] = round(max(p.depth for p in rows), 6)
        if not all(p.exact for p in old + new):
            entry['depth_is'] = 'at_least'
        own_old, own_new = (set(pair for p in rows for pair in p.pairs) for rows in (old, new))
        entry['pairs'] = {'new': len(own_new - before), 'continued': len(own_new & before), 'resolved': len(own_old - after)}
        return entry

    def check(self, before, after, room):
        """The row of this check: places and pairs of faces that are new, continued or resolved."""
        spec, out, listed, left_out = self.spec, [], dict((s, {'surface': [], 'joint': []}) for s in STATUSES), 0
        bad = {'new_surface': 0, 'deeper_surface': 0, 'too_deep_in_joint': 0}
        counts = dict((kind, dict.fromkeys(STATUSES, 0)) for kind in ('surface', 'joint'))
        for joint in sorted(set(before) | set(after), key=lambda k: -1 if k is None else k):
            (old_places, old), (new_places, new) = before.get(joint, ([], set())), after.get(joint, ([], set()))
            kind = 'surface' if joint is None else 'joint'
            for was, now in changes(self.a, self.b, old_places, new_places):
                status = 'continued' if was and now else 'new' if now else 'resolved'
                counts[kind][status] += 1
                entry, wrong = self._place(status, was, now, old, new, joint), None
                if joint is None and status == 'new':
                    wrong = 'new_surface'
                elif joint is None and status == 'continued' and entry['depth'] - entry['depth_before'] > spec['deeper']:
                    wrong = 'deeper_surface'
                elif joint is not None and now and entry['depth'] > spec['joints'][joint][1]:
                    wrong = 'too_deep_in_joint'
                if joint is not None:
                    entry['joint'] = joint
                if wrong:
                    bad[wrong] += 1
                    entry['problem'] = wrong
                out.append(entry)
            for status, rows in (('new', new - old), ('continued', new & old), ('resolved', old - new)):
                listed[status][kind] += rows
        out.sort(key=lambda e: ('problem' not in e, e['status'] == 'resolved', -e.get('depth', e.get('depth_before', 0.))))
        reply = {'name': spec['name'], 'ok': not any(bad.values()), 'places': counts, 'list': out[:MAX_LISTED]}
        if len(out) > MAX_LISTED:
            reply['places_not_listed'] = len(out) - MAX_LISTED
        problems = dict((k, n) for k, n in bad.items() if n)
        if problems:
            reply['problems'] = problems
        reply['pairs'], reply['face_pairs'], used = {}, {}, 0
        for kind in ('surface', 'joint'):
            for status in STATUSES:
                rows = listed[status][kind]
                if rows:
                    numbers, more, count = self._numbers(rows, max(0, min(self.limit, room - used)))
                    used, left_out = used + count, left_out + more
                    reply['pairs'].setdefault(kind, {})[status] = count + more
                    if numbers:
                        reply['face_pairs'].setdefault(kind, {})[status] = numbers
        if left_out:
            reply['pairs_not_listed'] = left_out
        return reply, used


def _eye(model, P, spec):
    iris = _faces(model, P, spec['iris']) if spec['iris'] else []
    lost = model.missing(spec['closed_by'])
    if lost:
        raise CompareRefused(spec['where'] + '.closed_by', 'the base has no morph %s; it has %s' % (', '.join(lost), ', '.join(sorted(model.targets)[:40]) or 'none'))
    eye = Eye(model.triangles, P, spec, _faces(model, P, spec['eye']), _faces(model, P, spec['skin']), iris)
    if not eye.skin:
        raise CompareRefused(spec['where'] + '.skin', 'has no faces besides those of the eye')
    if not eye.seen or iris and not eye.iris_seen:
        raise CompareRefused(spec['where'] + ('.eye' if not eye.seen else '.iris'), 'cannot be seen from the front in the base: another front, or skin that covers it')
    return eye


def _axis(p, ends):
    """The distance of a place to the middle line of a collision shape."""
    a, b = ends[0], ends[-1]
    d = [q - r for q, r in zip(b, a)]
    size = sum(v * v for v in d)
    s = min(1., max(0., sum((q - r) * v for q, r, v in zip(p, a, d)) / size)) if size else 0.
    return math.dist(p, [q + s * v for q, v in zip(a, d)])


class Sway(object):
    def __init__(self, model, P, spec, base):
        self.spec, self.region = spec, Region(P, model.triangles, _faces(model, P, spec['on'])) if spec['on'] else None
        self.chains = spec['chains'] if spec['chains'] is not None else model.springs()
        self.colliders = base['colliders'] or model.colliders()
        if not self.colliders:
            raise CompareRefused('sway', 'the base holds no collision shapes: give base.colliders')
        self.fit, (self.inside, missing) = self._fit(P, self.colliders), self._inside(model, self.colliders)
        if missing:
            raise CompareRefused('sway.chains', 'the base has no joint %s' % ', '.join(missing[:8]))

    def _fit(self, P, colliders):
        """[(how far it stands out of the body at most, how far it stays under it at least)] of every shape."""
        if self.region is None:
            return None
        surface = self.region.surface
        points = [P[v] for v in self.region.points]
        axes = list(zip(*points))
        size = math.dist([min(a) for a in axes], [max(a) for a in axes])
        surface.place(points, max(2. * surface.edge, size / 60., 1e-9))
        out = []
        for c in colliders:
            rows = []
            for k in range(5) if len(c['ends']) > 1 else (0,):
                p = [a + (b - a) * k / 4. for a, b in zip(c['ends'][0], c['ends'][-1])]
                got = surface.nearest(p, .5 * size)
                rows.append(c['radius'] + (got[0] if got[3] != self.region.inner else -got[0]) if got else math.inf)
            out.append((max(rows), min(rows)))
        return out

    def _inside(self, model, colliders):
        """({(chain, joint, collider): how deep the joint lies in the shape}, joints the file does not have)"""
        worlds, out, missing = model.nodes(), {}, []
        for n, chain in enumerate(self.chains):
            for joint, radius in chain:
                if joint not in worlds:
                    missing.append(joint)
                    continue
                for k, c in enumerate(colliders):
                    deep = c['radius'] + radius - _axis(worlds[joint][12:15], c['ends'])
                    if deep > 0.:
                        out[n, joint, k] = deep
        return out, missing

    def check(self, model, P, given):
        """given: the shapes of this state, or None for those of its file."""
        colliders = given if given is not None else model.colliders()
        out = {'ok': True, 'colliders': len(colliders)}
        problems = []
        same = [(c['bone'], c['shape']) for c in colliders] == [(c['bone'], c['shape']) for c in self.colliders]
        if not same:
            problems.append({'problem': 'other_colliders_than_the_base', 'base': len(self.colliders)})
        inside, missing = self._inside(model, colliders)
        if missing:
            problems.append({'problem': 'joints_missing', 'joints': missing[:12]})
        if same:
            fit, limit = self._fit(P, colliders), self.spec['tolerance']
            for k, c in enumerate(colliders):
                what = {'collider': k, 'bone': c['bone']}
                if fit is None:
                    break
                (out_new, in_new), (out_old, in_old) = fit[k], self.fit[k]
                if math.inf in (out_new, out_old):
                    if out_new != out_old:
                        problems.append(dict(what, problem='far_from_the_body'))
                elif out_new - out_old > limit:
                    problems.append(dict(what, problem='stands_out_more', before=round(out_old, 6), now=round(out_new, 6)))
                elif in_old - in_new > limit:
                    problems.append(dict(what, problem='lies_deeper_under_the_surface', before=round(-in_old, 6), now=round(-in_new, 6)))
            states = {'new': [k for k in inside if k not in self.inside], 'continued': [k for k in inside if k in self.inside], 'resolved': [k for k in self.inside if k not in inside]}
            out['chain_joints_in_colliders'] = dict((s, len(rows)) for s, rows in states.items())
            problems += [{'problem': 'chain_starts_in_a_collider', 'chain': n, 'joint': j, 'collider': k, 'bone': colliders[k]['bone'], 'depth': round(inside[n, j, k], 6)} for n, j, k in states['new']]
        if problems:
            out.update(ok=False, problems=problems[:MAX_LISTED])
        return out


# ---- report ---------------------------------------------------------------------------------------------------------

def compact(reply):
    """What an AI needs first: the verdict, the rows with a problem, and one line for every row."""
    out = dict((k, reply[k]) for k in ('ok', 'base_crossings', 'not_done', 'primitive_starts', 'warnings') if k in reply)
    if 'base_crossings' in out:
        out['base_crossings'] = dict((c['name'], dict((kind, sum(v.values())) for kind, v in c['places'].items() if any(v.values()))) for c in out['base_crossings'])
    good, bad = [], []
    for k, row in enumerate(reply['rows']):
        name = row['state'] + (' + ' + row['expression'] if 'expression' in row else '')
        if row['ok']:
            good.append(name)
            continue
        entry = {'row': 'rows[%d]' % k, 'state': name}
        if 'differences' in row:
            entry['differences'] = [d['what'] for d in row['differences']][:6]
        if 'missing_morphs' in row:
            entry['missing_morphs'] = row['missing_morphs']
        for check in ('fixed', 'attachments'):
            for one in row.get(check, ()):
                if not one['ok']:
                    entry[one['name']] = one.get('largest_move', one.get('largest_shift'))
        for one in row.get('eyes', ()):
            if not one['ok']:
                entry[one['name']] = dict((k, v) for k, v in one.items() if k in ('problems', 'visible', 'height', 'lid_depth_change', 'iris', 'closed_more_than_once'))
        if 'parts_that_fail_alone' in row:
            entry['parts_that_fail_alone'] = row['parts_that_fail_alone']
        for one in row.get('crossings', ()):
            if not one['ok']:
                entry[one['name']] = dict(one['problems'], worst=dict((k, v) for k, v in one['list'][0].items() if k in ('at', 'depth', 'meshes')))
        if not row.get('sway', {'ok': True})['ok']:
            entry['sway'] = sorted(set(p['problem'] for p in row['sway']['problems']))
        bad.append(entry)
    out.update(bad=bad, good=good if len(good) <= 12 else len(good))
    return out


def run(args, runs, import_folder=None):
    """The variation_check reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    began, spec, files = time.time(), validate(args), {}

    def load(source, where):
        key = tuple(sorted(source.items()))
        if key not in files:
            data, label = _file_bytes(source, where, runs, import_folder)
            files[key] = File(data, label, where)
        return files[key]
    base = load(spec['base']['source'], 'base')
    for where, morphs in [('base.morphs', spec['base']['morphs'])] + [('expressions.' + n, m) for n, m in spec['expressions'].items()]:
        if base.missing(morphs):
            raise CompareRefused(where, 'the base has no morph %s; it has %s' % (', '.join(base.missing(morphs)[:8]), ', '.join(sorted(base.targets)[:40]) or 'none'))
    mix = lambda own, more: dict((k, own.get(k, 0.) + more.get(k, 0.)) for k in list(own) + [k for k in more if k not in own])
    P = base.placed(spec['base']['morphs'])
    axes = list(zip(*[P[v] for t in base.triangles for v in t]))
    size = math.dist([min(a) for a in axes], [max(a) for a in axes])
    fixed = [Fixed(base, P, s) for s in spec['fixed']]
    attached = [Attachment(base, P, s, size) for s in spec['attachments']]
    crossings = [Crossing(base, P, s, size, spec['pairs']) for s in spec['crossings']]
    eyes = [_eye(base, P, s) for s in spec['eyes']]
    sway = Sway(base, P, spec['sway'], spec['base']) if spec['sway'] else None
    warnings, rows, room = [], [], ALL_PAIRS
    neutral = [c.look(P) for c in crossings]
    reply = {'ok': True, 'rows': rows}
    if crossings:
        reply['base_crossings'] = []
        for one, found in zip(crossings, neutral):
            listed, used = one.check(found, found, room)
            room -= used
            reply['base_crossings'].append(dict((k, v) for k, v in listed.items() if k != 'ok'))
            if any(joint is not None and p.depth > one.spec['joints'][joint][1] for joint, (ps, _) in found.items() for p in ps):
                warnings.append('%s: the base itself goes deeper into a joint than its depth allows' % one.spec['name'])
    plan = [(None, name) for name in spec['expressions']]
    for state in spec['states']:
        plan += [(state, None)] + [(state, name) for name in spec['expressions']]
    known, skipped = {None: neutral}, []         # the crossings of the base in each expression
    refused, slowest, last = {}, 0., time.time()
    for state, expression in plan:
        slowest, last = max(slowest, time.time() - last), time.time()
        name = state['name'] if state else 'base'
        row = {'state': name, 'ok': True}
        if expression:
            row['expression'] = expression
        if time.time() + slowest - began > SECONDS:
            skipped.append(name + (' + ' + expression if expression else ''))
            continue
        extra = spec['expressions'][expression] if expression else {}
        model = load(state['source'], state['where']) if state and state['source'] else base
        if name in refused:
            continue
        if state and model is not base and expression is None:
            why = model.same_faces(base)
            if why:
                refused[name] = why
                row.update(ok=False, differences=differences(base, model) if state['identical'] else [{'what': 'points or faces'}], cannot_compare=why)
                rows.append(row)
                continue
        own = state['morphs'] if state and (state['morphs'] or state['source']) else spec['base']['morphs']
        lost = model.missing(mix(own, extra))
        if lost:
            row.update(ok=False, missing_morphs=lost)
            rows.append(row)
            continue
        Q = model.placed(mix(own, extra))
        if state and state['identical'] and expression is None:
            found = differences(base, model) if model is not base else []
            if not found and Q != P:
                moved = [v for v in range(len(P)) if P[v] != Q[v]]
                found = [{'what': 'points with these morphs', 'vertices': len(moved), 'largest': max(math.dist(P[v], Q[v]) for v in moved)}]
            row['identical'] = not found
            if found:
                row['differences'] = found
        if fixed:
            row['fixed'] = [c.check(Q) for c in fixed]
        if attached:
            row['attachments'] = [c.check(Q) for c in attached]
        if crossings:
            against = known.get(expression if state else None)
            if against is None:
                against = known[expression] = [c.look(base.placed(mix(spec['base']['morphs'], extra))) for c in crossings]
            now = [c.look(Q) for c in crossings]
            if state is None:
                known[expression] = now
            row['crossings'] = []
            row['crossings_against'] = 'base' + (' + ' + expression if state and expression else '')
            for one, old, new in zip(crossings, against, now):
                listed, used = one.check(old, new, room)
                room -= used
                row['crossings'].append(listed)
        if eyes:
            alone = {}

            def only(morph):
                wanted = mix(own, {morph: 1. - own.get(morph, 0.)})
                if wanted == mix(own, extra):
                    return None
                key = name, morph
                if any(key not in e.alone for e in eyes) and key not in alone:
                    alone[key] = model.placed(wanted)
                return key, alone.get(key)
            row['eyes'] = [e.check(Q, mix(own, extra), only) for e in eyes]
        if sway and state and expression is None:
            same = model is base and state['colliders'] is None
            row['sway'] = sway.check(model, Q, state['colliders'] if state['colliders'] is not None else sway.colliders if same else None)
        row['ok'] = row.get('identical', True) and all(c['ok'] for key in ('fixed', 'attachments', 'crossings', 'eyes') for c in row.get(key, ())) and row.get('sway', {'ok': True})['ok']
        if expression in spec['parts'] and not row['ok']:
            alone = [p for p in spec['parts'][expression] if any(r['state'] == name and r.get('expression') == p and not r['ok'] for r in rows)]
            if alone:
                row['parts_that_fail_alone'] = alone
        rows.append(row)
    if any(any(w for w in (m.get('weights') or ())) for f in files.values() if f.read for m in f.read['document'].get('meshes', []) + f.read['nodes']):
        warnings.append('a file starts with morphs switched on; here every morph is 0 unless it is named')
    if room <= 0 or any('pairs_not_listed' in c for r in rows + [{'crossings': reply.get('base_crossings', [])}] for c in r.get('crossings', ())):
        warnings.append('not all pairs of faces are listed: raise pairs or name a smaller region')
    if skipped:
        reply['not_done'] = skipped
        warnings.append('stopped after %d s: check the rows of not_done in another call, or name smaller regions' % SECONDS)
    if base.starts:
        reply['primitive_starts'] = base.starts
    reply['ok'] = not skipped and all(r['ok'] for r in rows)
    reply.update(warnings=warnings, face_numbers='from 0, as the file has them: per mesh in a .glb (primitives one after the other), over the whole file in an .obj', started_houdini=False)
    return reply
