"""Optional textures block of sop_graph_job: a bounded COP2 graph whose outputs become PNG files.

Python 2.7 and 3, no Houdini imports.  Node params reuse schema.validate_graph's literal rules through
a temporary vocabulary, so the same checks (types, ranges, menu tokens, plain text) apply.
"""
import copy
import re

from cop_catalog import CATALOG, GENERATORS

MAX_NODES = 24
MAX_LINKS = 32
MAX_OUTPUTS = 4
RESOLUTIONS = (64, 128, 256, 512, 1024)
MAX_PIXEL_WORK = 24 * 512 * 512  # nodes x pixels; a 1024 texture allows six nodes
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
FOLDER = 'cop'


def _param(spec, value):
    from schema import number, STRING
    typ, lo, hi, default = spec
    if value is None:
        value = copy.deepcopy(default)
    if typ == 'text':
        if not isinstance(value, STRING) or not re.match(hi, value):
            raise ValueError('Text must be 1-32 plain characters')
        return str(value)
    if typ == 'enum':
        if not isinstance(value, STRING) or value not in lo:
            raise ValueError('Approved menu token required')
        return str(value)
    if typ.startswith('v'):
        if type(value) is not list or len(value) != int(typ[1:]):
            raise ValueError('Fixed vector required')
        return [number(x, 'float', lo, hi) for x in value]
    return number(value, typ, lo, hi)


def validate_textures(value):
    from schema import STRING
    if not isinstance(value, dict) or set(value) - {'resolution', 'nodes', 'connections', 'outputs'}:
        raise ValueError('textures takes resolution, nodes, connections and outputs')
    resolution = value.get('resolution', 256)
    if resolution not in RESOLUTIONS or type(resolution) is not int:
        raise ValueError('Texture resolution must be one of %s' % (RESOLUTIONS,))
    nodes, links, outputs = value.get('nodes'), value.get('connections', []), value.get('outputs')
    if type(nodes) is not list or not 1 <= len(nodes) <= MAX_NODES or type(links) is not list or len(links) > MAX_LINKS:
        raise ValueError('Texture graph limits exceeded')
    if len(nodes) * resolution * resolution > MAX_PIXEL_WORK:
        raise ValueError('Texture graph too large for this resolution')
    result, index, incoming = [], {}, {}
    for item in nodes:
        if not isinstance(item, dict) or set(item) != {'id', 'type', 'params'} or not isinstance(item['id'], STRING) \
                or not IDENT.match(item['id']) or item['id'] in index or not isinstance(item['type'], STRING) \
                or item['type'] not in CATALOG or type(item['params']) is not dict:
            raise ValueError('Invalid texture node')
        spec = CATALOG[item['type']]['params']
        if set(item['params']) - set(spec):
            raise ValueError('Unapproved texture parameter')
        params = dict((key, _param(spec[key], item['params'].get(key))) for key in spec)
        if item['type'] == 'cop_clamp' and params['low'] >= params['high']:
            raise ValueError('cop_clamp needs low below high')
        index[item['id']] = len(result)
        incoming[item['id']] = {}
        result.append({'id': str(item['id']), 'type': str(item['type']), 'params': params})
    for link in links:
        if not isinstance(link, dict) or set(link) != {'src', 'dst', 'input'} or link.get('src') not in index \
                or link.get('dst') not in index or index[link['src']] >= index[link['dst']] or type(link['input']) is not int:
            raise ValueError('Only forward texture edges permitted')
        kind = result[index[link['dst']]]['type']
        if not 0 <= link['input'] < CATALOG[kind]['inputs'] or link['input'] in incoming[link['dst']]:
            raise ValueError('Invalid or duplicate texture input')
        incoming[link['dst']][link['input']] = str(link['src'])
    for node in result:
        if set(incoming[node['id']]) != set(range(CATALOG[node['type']]['inputs'])):
            raise ValueError('Every texture input must be connected: ' + node['id'])
    if type(outputs) is not list or not 1 <= len(outputs) <= MAX_OUTPUTS or len(set(outputs)) != len(outputs) \
            or any(o not in index for o in outputs):
        raise ValueError('textures needs 1-%d distinct output node ids' % MAX_OUTPUTS)
    seen, todo = set(), list(outputs)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(incoming[name].values())
    if seen != set(index):
        raise ValueError('Disconnected or unused texture nodes refused')
    return {'resolution': resolution, 'nodes': result,
            'connections': [{'src': str(l['src']), 'dst': str(l['dst']), 'input': l['input']} for l in links],
            'outputs': [str(o) for o in outputs]}


def texture_file(output_id):
    return FOLDER + '/' + output_id + '.png'


def _param_schema(spec):
    typ, lo, hi, default = spec
    if typ == 'enum':
        return {'type': 'string', 'enum': list(lo), 'default': default}
    if typ == 'text':
        return {'type': 'string', 'pattern': hi, 'maxLength': lo, 'default': default}
    scalar = {'type': 'integer' if typ == 'int' else 'number', 'minimum': lo, 'maximum': hi}
    if typ.startswith('v'):
        return {'type': 'array', 'items': scalar, 'minItems': int(typ[1:]), 'maxItems': int(typ[1:]), 'default': default}
    return dict(scalar, default=default)


def textures_schema():
    variants = []
    for kind in sorted(CATALOG):
        variants.append({'type': 'object', 'additionalProperties': False, 'required': ['id', 'type', 'params'],
                         'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'},
                                        'type': {'const': kind},
                                        'params': {'type': 'object', 'additionalProperties': False,
                                                   'properties': dict((k, _param_schema(s)) for k, s in CATALOG[kind]['params'].items())}}})
    return {'type': 'object', 'additionalProperties': False, 'required': ['nodes', 'outputs'],
            'properties': {'resolution': {'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 256},
                           'nodes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_NODES, 'items': {'oneOf': variants}},
                           'connections': {'type': 'array', 'maxItems': MAX_LINKS, 'items': {
                               'type': 'object', 'additionalProperties': False, 'required': ['src', 'dst', 'input'],
                               'properties': {'src': {'type': 'string'}, 'dst': {'type': 'string'},
                                              'input': {'type': 'integer', 'minimum': 0, 'maximum': 1}}}},
                           'outputs': {'type': 'array', 'minItems': 1, 'maxItems': MAX_OUTPUTS, 'items': {'type': 'string'}}},
            'description': 'Optional COP2 texture graph (square images, %s px). Generators: %s. Two-input nodes take '
                           'input 0 as foreground A and input 1 as background B. Each output id is written as '
                           'artifacts/cop/<id>.png (sRGB 8-bit RGBA) and can feed material base_color_texture, '
                           'roughness_texture, metallic_texture or emission_texture (needs uv on the geometry).'
                           % ('/'.join(str(r) for r in RESOLUTIONS), ', '.join(GENERATORS))}
