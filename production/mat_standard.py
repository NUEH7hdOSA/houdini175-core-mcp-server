"""Standard /mat materials other than Principled: Classic and Toon Color shaders as material nodes, and the Glass,
Car Paint and Brushed Metal shader cores inside a Material Builder (core layer -> Compute Lighting -> surface output).

A request names the kind and literal parms by their Houdini 17.5 names (from mat_parms_175.json): numbers, 0/1
toggles or menu tokens.  Texture parms (names ending in Texture/_texture, or texture) take only an output id of the
job textures block and point at that PNG; no other string parm can be set.  Python 2.7 and 3.
"""
import json
import os

TEXT = (str, type(u''))
KINDS = {'classic': 'classicshader', 'toon': 'tooncolorshader', 'glass': 'glassshader',
         'carpaint': 'carpaintshadercore', 'brushedmetal': 'brushedmetalshadercore'}
CORES = ('glass', 'carpaint', 'brushedmetal')
MAX_PARMS = 48
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mat_parms_175.json')) as _handle:
    TYPES = json.load(_handle)['types']


def is_texture_parm(name):
    return name == 'texture' or name.endswith('Texture') or name.endswith('_texture')


def _value(op, name, value, texture_ids):
    entry = TYPES[op]['parms'].get(name)
    if entry is None:
        raise ValueError('%s has no parm %s' % (op, name))
    if entry['type'] == 'String':
        if not is_texture_parm(name) or not isinstance(value, TEXT) or value not in texture_ids:
            raise ValueError('%s/%s: only texture parms can be set, to a textures output id' % (op, name))
        return str(value)
    if entry.get('menu'):
        if not isinstance(value, TEXT) or value not in entry['menu']:
            raise ValueError('%s/%s takes one of %s' % (op, name, ', '.join(entry['menu'])))
        return str(value)
    if entry['type'] == 'Toggle':
        if type(value) is not int or value not in (0, 1):
            raise ValueError('%s/%s takes 0 or 1' % (op, name))
        return value
    if entry['type'] not in ('Float', 'Int') or entry['n'] > 4:
        raise ValueError('%s/%s cannot be set' % (op, name))
    items = value if entry['n'] > 1 else [value]
    if type(items) is not list or len(items) != entry['n'] or any(
            type(i) not in ((int,) if entry['type'] == 'Int' else (int, float)) or not -1e4 <= i <= 1e4 for i in items):
        raise ValueError('%s/%s takes %d numbers within 1e4' % (op, name, entry['n']))
    items = [float(i) if entry['type'] == 'Float' else i for i in items]
    return items if entry['n'] > 1 else items[0]


def check_standard(item, texture_ids):
    if set(item) - {'id', 'kind', 'params'} or item.get('kind') not in KINDS:
        raise ValueError('Standard materials take id, kind (%s) and params' % ', '.join(sorted(KINDS)))
    params = item.get('params', {})
    if not isinstance(params, dict) or len(params) > MAX_PARMS:
        raise ValueError('Standard material params is a map of at most %d Houdini parm names' % MAX_PARMS)
    op = KINDS[item['kind']]
    return {'id': str(item['id']), 'kind': str(item['kind']),
            'params': dict((str(k), _value(op, k, v, texture_ids)) for k, v in sorted(params.items()))}


def standard_controls(material):
    from cop_spec import texture_file
    op = KINDS[material['kind']]
    controls = []
    for name, value in sorted(material['params'].items()):
        entry = TYPES[op]['parms'][name]
        if entry['type'] == 'String':
            controls.append((name, 'text', '$HIP/' + texture_file(value)))
        elif entry.get('menu'):
            controls.append((name, 'menu', value))
        else:
            controls.append((name, 'tuple' if entry['n'] > 1 else 'scalar', value))
    return controls


def standard_schema_properties():
    return {'kind': {'type': 'string', 'enum': ['principled'] + sorted(KINDS),
                     'description': 'principled (default, the fields above) or a standard /mat shader: classic (Classic '
                                    'Shader), toon (Toon Color Shader), glass/carpaint/brushedmetal (shader cores in a '
                                    'Material Builder). Non-principled kinds take only id, kind and params.'},
            'params': {'type': 'object', 'maxProperties': MAX_PARMS,
                       'additionalProperties': {'type': ['number', 'string', 'array'], 'items': {'type': 'number'}, 'maxItems': 4},
                       'description': 'Houdini 17.5 parm name -> literal number (or 2-4 number list), 0/1 toggle or menu '
                                      'token; texture parms take a textures output id. E.g. classic diff_color, '
                                      'spec_rough; toon colorhigh, colormid, colorlow; glass ior, refrcolor.'}}
