"""Optional animation block of sop_graph_job: keyframes and a bounded CHOP network on scene object transforms.

Python 2.7 and 3, no Houdini imports.  Only scene objects are animated, only their transform channels,
and only with literal keys, fixed interpolation functions and a curated set of CHOPs whose channels
are exported to those objects.  Nothing here accepts an expression, path or script.
"""
import copy
import re

from sop_catalog import ENUM, FLOAT, INT, P, TOGGLE

FPS = 24
MAX_FRAME = 240
MAX_CHANNELS = 48
MAX_KEYS = 32
MAX_CHOP_NODES = 24
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
CHANNELS = {'tx': (-1000, 1000), 'ty': (-1000, 1000), 'tz': (-1000, 1000), 'rx': (-3600, 3600), 'ry': (-3600, 3600),
            'rz': (-3600, 3600), 'sx': (.001, 1000), 'sy': (.001, 1000), 'sz': (.001, 1000)}
INTERPOLATIONS = ('constant', 'linear', 'bezier', 'ease', 'easein', 'easeout')
FRAMES = FLOAT(0, MAX_FRAME, 1.)
TARGET = {'object': ('ident', None, None, ''), 'channel': ENUM(sorted(CHANNELS), 'ty')}

CHOPS = {
    'chop_wave': {'op': 'wave', 'inputs': 0,
                  'params': dict(TARGET, shape=ENUM(('const', 'sin', 'normal', 'tri', 'ramp', 'square', 'pulse'), 'sin'),
                                 period=FLOAT(1, 960, 24.), phase=FLOAT(0, 1, 0.), amplitude=FLOAT(-1000, 1000, 1.),
                                 offset=FLOAT(-1000, 1000, 0.), decay=FLOAT(0, 10, 0.)),
                  'controls': [('wavetype', 'menu', P('shape')), ('units', 'menu', 'frames'), ('period', 'scalar', P('period')),
                               ('phase', 'scalar', P('phase')), ('amp', 'scalar', P('amplitude')), ('offset', 'scalar', P('offset')),
                               ('bias', 'scalar', 0.), ('decay', 'scalar', P('decay')), ('ramp', 'scalar', 0.)]},
    'chop_noise': {'op': 'noise', 'inputs': 0,
                   'params': dict(TARGET, type=ENUM(('sparse', 'perlin', 'harmonic', 'brownian', 'alligator'), 'sparse'),
                                  seed=INT(0, 9999, 1), period=FLOAT(1, 960, 24.), harmonics=INT(1, 8, 3), roughness=FLOAT(0, 1, .5),
                                  amplitude=FLOAT(0, 1000, 1.)),
                   'controls': [('function', 'menu', P('type')), ('units', 'menu', 'frames'), ('seed', 'scalar', P('seed', float)),
                                ('period', 'scalar', P('period')), ('harmon', 'scalar', P('harmonics')), ('rough', 'scalar', P('roughness')),
                                ('exp', 'scalar', 1.), ('amp', 'scalar', P('amplitude')), ('constraint', 'menu', 'none'), ('normal', 'scalar', 0)]},
    'chop_lag': {'op': 'lag', 'inputs': 1, 'params': {'lag': FRAMES},
                 'controls': [('units', 'menu', 'frames'), ('lagmethod', 'menu', 'value'), ('lag', 'tuple', P('lag', lambda v: [v, v]))]},
    'chop_filter': {'op': 'filter', 'inputs': 1,
                    'params': {'type': ENUM(('gauss', 'box', 'edge', 'sharpen', 'despike'), 'gauss'), 'width': FRAMES,
                               'passes': INT(1, 10, 1), 'effect': FLOAT(0, 1, 1.)},
                    'controls': [('units', 'menu', 'frames'), ('type', 'menu', P('type')), ('width', 'scalar', P('width')),
                                 ('passes', 'scalar', P('passes')), ('effect', 'scalar', P('effect'))]},
    'chop_spring': {'op': 'spring', 'inputs': 1,
                    'params': {'stiffness': FLOAT(0, 1000, 100.), 'mass': FLOAT(.01, 100, 1.), 'damping': FLOAT(0, 100, 1.)},
                    'controls': [('units', 'menu', 'frames'), ('springk', 'scalar', P('stiffness')), ('mass', 'scalar', P('mass')),
                                 ('dampingk', 'scalar', P('damping')), ('method', 'menu', 'disp'), ('condfromchan', 'scalar', 1)]},
    'chop_limit': {'op': 'limit', 'inputs': 1,
                   'params': {'type': ENUM(('clamp', 'loop', 'zigzag'), 'clamp'), 'min': FLOAT(-1000, 1000, -1.),
                              'max': FLOAT(-1000, 1000, 1.)},
                   'controls': [('units', 'menu', 'frames'), ('type', 'menu', P('type')), ('min', 'scalar', P('min')),
                                ('max', 'scalar', P('max')), ('quantvalue', 'menu', 'off'), ('quantindex', 'menu', 'off')]},
    'chop_shift': {'op': 'shift', 'inputs': 1, 'params': {'frames': FLOAT(-MAX_FRAME, MAX_FRAME, 0.)},
                   'controls': [('units', 'menu', 'frames'), ('relative', 'menu', 'rel'), ('start', 'scalar', P('frames'))]},
    'chop_math': {'op': 'math', 'inputs': 1, 'params': {'gain': FLOAT(-1000, 1000, 1.), 'add': FLOAT(-1000, 1000, 0.)},
                  'controls': [('units', 'menu', 'frames'), ('preop', 'menu', 'off'), ('chanop', 'menu', 'off'), ('chopop', 'menu', 'off'),
                               ('postop', 'menu', 'off'), ('preoff', 'scalar', 0.), ('gain', 'scalar', P('gain')),
                               ('postoff', 'scalar', P('add'))]},
    'chop_combine': {'op': 'math', 'inputs': 2, 'params': {'operation': ENUM(('add', 'sub', 'mul', 'avg', 'min', 'max'), 'add')},
                     'controls': [('units', 'menu', 'frames'), ('preop', 'menu', 'off'), ('chanop', 'menu', 'off'),
                                  ('chopop', 'menu', P('operation')), ('postop', 'menu', 'off'), ('match', 'menu', 'index'),
                                  ('align', 'menu', 'none'), ('preoff', 'scalar', 0.), ('gain', 'scalar', 1.), ('postoff', 'scalar', 0.)]},
    'chop_merge': {'op': 'merge', 'inputs': 2, 'params': {},
                   'controls': [('units', 'menu', 'frames'), ('align', 'menu', 'none'), ('duplicate', 'menu', 'unique')]},
    'chop_cycle': {'op': 'cycle', 'inputs': 1,
                   'params': {'before': FLOAT(0, MAX_FRAME, 0.), 'after': FLOAT(0, MAX_FRAME, 24.), 'mirror': TOGGLE(0)},
                   'controls': [('units', 'menu', 'frames'), ('before', 'scalar', P('before')), ('after', 'scalar', P('after')),
                                ('mirror', 'scalar', P('mirror')), ('blendregion', 'scalar', 0.)]},
    'chop_slope': {'op': 'slope', 'inputs': 1, 'params': {'type': ENUM(('slope', 'accel'), 'slope')},
                   'controls': [('units', 'menu', 'frames'), ('type', 'menu', P('type')), ('method', 'menu', 'cn')]},
    'chop_area': {'op': 'area', 'inputs': 1, 'params': {'order': ENUM(('first', 'second'), 'first')},
                  'controls': [('units', 'menu', 'frames'), ('order', 'menu', P('order')), ('relative', 'menu', 'rel'),
                               ('constant1', 'scalar', 0.), ('constant2', 'scalar', 0.)]},
    'chop_envelope': {'op': 'envelope', 'inputs': 1, 'params': {'width': FLOAT(1, MAX_FRAME, 12.)},
                      'controls': [('units', 'menu', 'frames'), ('method', 'menu', 'exp'), ('bounds', 'menu', 'mag'),
                                   ('width', 'scalar', P('width')), ('norm', 'scalar', 0), ('resample', 'scalar', 0)]},
    'chop_trigger': {'op': 'trigger', 'inputs': 1,
                     'params': {'threshold': FLOAT(-1000, 1000, .5), 'attack': FLOAT(0, MAX_FRAME, 4.), 'peak': FLOAT(-1000, 1000, 1.),
                                'decay': FLOAT(0, MAX_FRAME, 4.), 'sustain': FLOAT(-1000, 1000, .5), 'release': FLOAT(0, MAX_FRAME, 8.)},
                     'controls': [('units', 'menu', 'frames'), ('threshold', 'scalar', 1), ('threshup', 'scalar', P('threshold')),
                                  ('threshdown', 'scalar', P('threshold')), ('attack', 'scalar', P('attack')), ('peak', 'scalar', P('peak')),
                                  ('peaklen', 'scalar', 0.), ('decay', 'scalar', P('decay')), ('sustain', 'scalar', P('sustain')),
                                  ('release', 'scalar', P('release')), ('delay', 'scalar', 0.)]},
    # Export CHOP: sends its single input channel to one object transform parm, whatever the channel is named.
    'chop_export': {'op': 'export', 'inputs': 1, 'params': dict(TARGET),
                    'controls': [('units', 'menu', 'frames'), ('channels', 'text', '*'), ('path', 'text', P('channel')),
                                 ('active', 'scalar', 1)]},
}


def object_node_name(object_id):
    from scene_spec import object_node_name as name
    return name(object_id)


def channel_name(target):
    return object_node_name(target[0]) + ':' + target[1]


def chop_controls(node, frame_range):
    from sop_catalog import resolve
    entry = CHOPS[node['type']]
    controls = [(name, mode, resolve(value, node['params'])) for name, mode, value in entry['controls']]
    if node['type'] == 'chop_export':
        controls += [('nodepath', 'text', '/obj/' + object_node_name(node['params']['object']))]
    if entry['inputs'] == 0:
        controls += [('channelname', 'text', channel_name((node['params']['object'], node['params']['channel']))),
                     ('range', 'menu', 'user'), ('start', 'scalar', float(frame_range[0])), ('end', 'scalar', float(frame_range[1])),
                     ('rate', 'scalar', float(FPS)), ('left', 'menu', 'hold'), ('right', 'menu', 'hold')]
    return controls


def _number(value, lo, hi, integer=False):
    from schema import number
    return number(value, 'int' if integer else 'float', lo, hi)


def _param(spec, value, object_ids):
    from schema import STRING
    typ, lo, hi, default = spec
    if value is None:
        value = copy.deepcopy(default)
    if typ == 'ident':
        if not isinstance(value, STRING) or value not in object_ids:
            raise ValueError('CHOP targets must name a scene object')
        return str(value)
    if typ == 'enum':
        if not isinstance(value, STRING) or value not in lo:
            raise ValueError('Approved menu token required')
        return str(value)
    return _number(value, lo, hi, typ == 'int')


def _keys(item, object_ids):
    if not isinstance(item, dict) or set(item) - {'object', 'channel', 'interpolation', 'keys'}:
        raise ValueError('Keyed channels take object, channel, interpolation and keys')
    if item.get('object') not in object_ids or item.get('channel') not in CHANNELS:
        raise ValueError('Keys must name a scene object and a transform channel')
    interpolation = item.get('interpolation', 'bezier')
    if interpolation not in INTERPOLATIONS:
        raise ValueError('Interpolation must be one of ' + ', '.join(INTERPOLATIONS))
    keys = item.get('keys')
    if type(keys) is not list or not 1 <= len(keys) <= MAX_KEYS:
        raise ValueError('Each channel needs 1-%d keys' % MAX_KEYS)
    lo, hi = CHANNELS[item['channel']]
    result, frames = [], set()
    for key in keys:
        if not isinstance(key, dict) or set(key) != {'frame', 'value'}:
            raise ValueError('Keys are {frame, value}')
        frame = _number(key['frame'], 1, MAX_FRAME, True)
        if frame in frames:
            raise ValueError('Duplicate key frame')
        frames.add(frame)
        result.append({'frame': frame, 'value': _number(key['value'], lo, hi)})
    return {'object': str(item['object']), 'channel': str(item['channel']), 'interpolation': str(interpolation),
            'keys': sorted(result, key=lambda k: k['frame'])}


def _chop_graph(value, object_ids):
    if not isinstance(value, dict) or set(value) - {'nodes', 'connections', 'exports'}:
        raise ValueError('chops takes nodes, connections and exports')
    nodes, links, exports = value.get('nodes'), value.get('connections', []), value.get('exports')
    if type(nodes) is not list or not 1 <= len(nodes) <= MAX_CHOP_NODES or type(links) is not list or len(links) > 2 * MAX_CHOP_NODES:
        raise ValueError('CHOP graph limits exceeded')
    from schema import STRING
    result, index, incoming = [], {}, {}
    for item in nodes:
        if not isinstance(item, dict) or set(item) != {'id', 'type', 'params'} or not isinstance(item['id'], STRING) \
                or not IDENT.match(item['id']) or item['id'] in index or not isinstance(item['type'], STRING) \
                or item['type'] not in CHOPS or type(item['params']) is not dict:
            raise ValueError('Invalid CHOP node')
        spec = CHOPS[item['type']]['params']
        if set(item['params']) - set(spec):
            raise ValueError('Unapproved CHOP parameter')
        params = dict((k, _param(spec[k], item['params'].get(k), object_ids)) for k in spec)
        if item['type'] == 'chop_limit' and params['min'] >= params['max']:
            raise ValueError('chop_limit needs min below max')
        index[item['id']] = len(result)
        incoming[item['id']] = {}
        result.append({'id': str(item['id']), 'type': str(item['type']), 'params': params})
    for link in links:
        if not isinstance(link, dict) or set(link) != {'src', 'dst', 'input'} or link.get('src') not in index \
                or link.get('dst') not in index or index[link['src']] >= index[link['dst']] or type(link['input']) is not int:
            raise ValueError('Only forward CHOP edges permitted')
        kind = result[index[link['dst']]]['type']
        if not 0 <= link['input'] < CHOPS[kind]['inputs'] or link['input'] in incoming[link['dst']]:
            raise ValueError('Invalid or duplicate CHOP input')
        incoming[link['dst']][link['input']] = str(link['src'])
    channels = {}
    for node in result:
        ins = incoming[node['id']]
        if set(ins) != set(range(CHOPS[node['type']]['inputs'])):
            raise ValueError('Every CHOP input must be connected: ' + node['id'])
        if CHOPS[node['type']]['inputs'] == 0:
            channels[node['id']] = {(node['params']['object'], node['params']['channel'])}
        elif node['type'] == 'chop_export':
            if len(channels[ins[0]]) != 1:
                raise ValueError('chop_export takes exactly one channel: ' + node['id'])
            channels[node['id']] = {(node['params']['object'], node['params']['channel'])}
        elif node['type'] == 'chop_merge':
            if channels[ins[0]] & channels[ins[1]]:
                raise ValueError('chop_merge inputs must carry different channels')
            channels[node['id']] = channels[ins[0]] | channels[ins[1]]
        else:
            channels[node['id']] = set(channels[ins[0]])
    sources = set(l['src'] for l in links)
    for node in result:
        if node['type'] == 'chop_export' and (node['id'] in sources or type(exports) is not list or node['id'] not in exports):
            raise ValueError('chop_export must be a final, exported CHOP: ' + node['id'])
    if type(exports) is not list or not 1 <= len(exports) <= 16 or len(set(exports)) != len(exports) or any(e not in index for e in exports):
        raise ValueError('chops needs 1-16 distinct exported node ids')
    exported = set()
    for node_id in exports:
        if exported & channels[node_id]:
            raise ValueError('Two exported CHOP nodes drive the same channel')
        exported |= channels[node_id]
    seen, todo = set(), list(exports)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(incoming[name].values())
    if seen != set(index):
        raise ValueError('Disconnected or unused CHOP nodes refused')
    graph = {'nodes': result, 'connections': [{'src': str(l['src']), 'dst': str(l['dst']), 'input': l['input']} for l in links],
             'exports': [str(e) for e in exports]}
    return graph, exported


def validate_animation(value, object_ids):
    if not object_ids:
        raise ValueError('animation needs scene objects to animate')
    if not isinstance(value, dict) or set(value) - {'frame_range', 'render_frame', 'keys', 'chops'}:
        raise ValueError('animation takes frame_range, render_frame, keys and chops')
    frame_range = value.get('frame_range', [1, 48])
    if type(frame_range) is not list or len(frame_range) != 2:
        raise ValueError('frame_range is [start, end]')
    start, end = [_number(f, 1, MAX_FRAME, True) for f in frame_range]
    if start >= end:
        raise ValueError('frame_range start must be before end')
    render_frame = _number(value.get('render_frame', start), start, end, True)
    keyed = [_keys(item, object_ids) for item in (value.get('keys') or [])]
    if type(value.get('keys', [])) is not list:
        raise ValueError('keys is a list')
    targets = [(k['object'], k['channel']) for k in keyed]
    if len(set(targets)) != len(targets):
        raise ValueError('A channel can be keyed only once')
    chops, exported = (None, set())
    if value.get('chops') is not None:
        chops, exported = _chop_graph(value['chops'], object_ids)
    if exported & set(targets):
        raise ValueError('A channel cannot be both keyed and driven by CHOPs')
    if not keyed and chops is None:
        raise ValueError('animation needs keys or chops')
    if len(targets) + len(exported) > MAX_CHANNELS:
        raise ValueError('Too many animated channels')
    return {'frame_range': [start, end], 'render_frame': render_frame, 'keys': keyed, 'chops': chops,
            'channels': [list(c) for c in sorted(set(targets) | exported)]}


def animation_schema():
    def param(spec):
        typ, lo, hi, default = spec
        if typ == 'ident':
            return {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$', 'description': 'scene object id'}
        if typ == 'enum':
            return {'type': 'string', 'enum': list(lo), 'default': default}
        return {'type': 'integer' if typ == 'int' else 'number', 'minimum': lo, 'maximum': hi, 'default': default}
    variants = [{'type': 'object', 'additionalProperties': False, 'required': ['id', 'type', 'params'],
                 'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}, 'type': {'const': kind},
                                'params': {'type': 'object', 'additionalProperties': False,
                                           'properties': dict((k, param(s)) for k, s in CHOPS[kind]['params'].items())}}}
                for kind in sorted(CHOPS)]
    frame = {'type': 'integer', 'minimum': 1, 'maximum': MAX_FRAME}
    key = {'type': 'object', 'additionalProperties': False, 'required': ['frame', 'value'],
           'properties': {'frame': frame, 'value': {'type': 'number'}}}
    keyed = {'type': 'object', 'additionalProperties': False, 'required': ['object', 'channel', 'keys'],
             'properties': {'object': {'type': 'string'}, 'channel': {'type': 'string', 'enum': sorted(CHANNELS)},
                            'interpolation': {'type': 'string', 'enum': list(INTERPOLATIONS), 'default': 'bezier'},
                            'keys': {'type': 'array', 'minItems': 1, 'maxItems': MAX_KEYS, 'items': key}}}
    link = {'type': 'object', 'additionalProperties': False, 'required': ['src', 'dst', 'input'],
            'properties': {'src': {'type': 'string'}, 'dst': {'type': 'string'}, 'input': {'type': 'integer', 'minimum': 0, 'maximum': 1}}}
    return {'type': 'object', 'additionalProperties': False,
            'properties': {'frame_range': {'type': 'array', 'items': frame, 'minItems': 2, 'maxItems': 2, 'default': [1, 48]},
                           'render_frame': frame,
                           'keys': {'type': 'array', 'maxItems': MAX_CHANNELS, 'items': keyed},
                           'chops': {'type': 'object', 'additionalProperties': False, 'required': ['nodes', 'exports'],
                                     'properties': {'nodes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_CHOP_NODES,
                                                              'items': {'oneOf': variants}},
                                                    'connections': {'type': 'array', 'items': link},
                                                    'exports': {'type': 'array', 'minItems': 1, 'maxItems': 16,
                                                                'items': {'type': 'string'}}}}},
            'description': 'Optional animation of scene object transforms (24 fps, frames 1-240). keys: literal keyframes '
                           'per object channel (tx..sz) with a fixed interpolation. chops: a CHOP network (/ch/job_motion); '
                           'chop_wave/chop_noise name the object and channel they drive (wave value = amplitude * (wave + offset)), other CHOPs pass channels through '
                           '(chop_combine keeps input 0 names, chop_merge joins different channels; chop_export, an Export CHOP, sends its one input channel to the object and channel it names and must be a final exported node), and each exports id is '
                           'exported to its channels. render renders render_frame. A channel is keyed or CHOP-driven, not both.'}
