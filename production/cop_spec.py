"""Optional textures block of sop_graph_job: a bounded COP2 graph whose outputs become PNG files.

Python 2.7 and 3, no Houdini imports.  Node params reuse schema.validate_graph's literal rules through
a temporary vocabulary, so the same checks (types, ranges, menu tokens, plain text) apply.
"""
import copy
import re

from cop_catalog import CATALOG, GENERATORS
from cop_patterns import INTERNAL, MAX_STOPS, check_node, check_stops
from cop_vex import check_inputs, is_data

MAX_NODES = 24
MAX_LINKS = 32
MAX_OUTPUTS = 4
MAX_LAYERED = 72  # nodes of a compiled surface block (surface_spec limits the layers)
RESOLUTIONS = (64, 128, 256, 512, 1024)
MAX_PIXEL_WORK = 24 * 512 * 512  # nodes x pixels; a 1024 texture allows six nodes
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
FOLDER = 'cop'


def _param(spec, value):
    from schema import number, STRING
    typ, lo, hi, default = spec
    if value is None:
        value = copy.deepcopy(default)
    if typ == 'image':
        if not isinstance(value, STRING) or not re.match(hi, value) or len(value) > lo:
            raise ValueError('cop_image: file, job and sha256 must be plain names or lowercase hex')
        return str(value)
    if typ == 'text':
        if not isinstance(value, STRING) or not re.match(hi, value):
            raise ValueError('Text must be 1-32 plain characters')
        return str(value)
    if typ == 'enum':
        if not isinstance(value, STRING) or value not in lo:
            raise ValueError('Approved menu token required')
        return str(value)
    if typ == 'stops':
        return check_stops(value)
    if typ[:1] in 'vi' and typ[1:].isdigit():
        if type(value) is not list or len(value) != int(typ[1:]):
            raise ValueError('Fixed vector required')
        return [number(x, 'int' if typ[0] == 'i' else 'float', lo, hi) for x in value]
    return number(value, typ, lo, hi)


def validate_textures(value, layered=False):
    """layered: the graph was made by the surface block, which has its own limits and may use the internal nodes."""
    from schema import STRING
    if not isinstance(value, dict) or set(value) - {'resolution', 'nodes', 'connections', 'outputs', 'output_options'}:
        raise ValueError('textures takes resolution, nodes, connections, outputs and optional output_options')
    resolution = value.get('resolution', 256)
    if resolution not in RESOLUTIONS or type(resolution) is not int:
        raise ValueError('Texture resolution must be one of %s' % (RESOLUTIONS,))
    nodes, links, outputs = value.get('nodes'), value.get('connections', []), value.get('outputs')
    most = (MAX_LAYERED,) * 4 if layered else (MAX_NODES, MAX_LINKS, MAX_OUTPUTS, 0)
    if type(nodes) is not list or not 1 <= len(nodes) <= most[0] or type(links) is not list or len(links) > most[1] + most[3]:
        raise ValueError('Texture graph limits exceeded')
    if not layered and len(nodes) * resolution * resolution > MAX_PIXEL_WORK:
        raise ValueError('Texture graph too large for this resolution')
    result, index, incoming = [], {}, {}
    for item in nodes:
        if not isinstance(item, dict) or set(item) != {'id', 'type', 'params'} or not isinstance(item['id'], STRING) \
                or not IDENT.match(item['id']) or item['id'] in index or not isinstance(item['type'], STRING) \
                or item['type'] not in CATALOG or (item['type'] in INTERNAL and not layered) or type(item['params']) is not dict:
            raise ValueError('Invalid texture node')
        spec = CATALOG[item['type']]['params']
        if set(item['params']) - set(spec):
            raise ValueError('Unapproved texture parameter')
        params = dict((key, _param(spec[key], item['params'].get(key))) for key in spec)
        if item['type'] == 'cop_clamp' and params['low'] >= params['high']:
            raise ValueError('cop_clamp needs low below high')
        if item['type'] == 'cop_image':
            from cop_image import check_image
            params = check_image(params)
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
        if 'min_inputs' in CATALOG[node['type']]:
            check_inputs(node, incoming[node['id']])
        elif set(incoming[node['id']]) != set(range(CATALOG[node['type']]['inputs'])):
            raise ValueError('Every texture input must be connected: ' + node['id'])
        else:
            check_node(node, incoming[node['id']])
    if type(outputs) is not list or not 1 <= len(outputs) <= most[2] or len(set(outputs)) != len(outputs) \
            or any(o not in index for o in outputs):
        raise ValueError('textures needs 1-%d distinct output node ids' % most[2])
    seen, todo = set(), list(outputs)
    while todo:
        name = todo.pop()
        if name not in seen:
            seen.add(name)
            todo.extend(incoming[name].values())
    if seen != set(index):
        raise ValueError('Disconnected or unused texture nodes refused')
    checked = {'resolution': resolution, 'nodes': result,
               'connections': [{'src': str(l['src']), 'dst': str(l['dst']), 'input': l['input']} for l in links],
               'outputs': [str(o) for o in outputs]}
    if 'output_options' in value:
        checked['output_options'] = validate_output_options(value['output_options'], checked['outputs'])
    return checked


COLOR_SPACES = ('srgb', 'linear')


def validate_output_options(value, outputs):
    """output_options: {output id: {color_space: 'srgb' or 'linear', opaque: bool}} for listed outputs only.

    An output without an entry, or an entry without a key, keeps the default: sRGB-encoded RGB with an sRGB chunk
    (linear for a cop_height_to_normal or cop_channel_pack output, which hold data), and the alpha plane as cooked (1 where the node has none)."""
    from schema import STRING
    if not isinstance(value, dict):
        raise ValueError('textures.output_options must be an object of output id to options')
    checked = {}
    for name, options in value.items():
        if not isinstance(name, STRING) or name not in outputs:
            raise ValueError('textures.output_options names %r, which is not one of the outputs' % (name,))
        where = 'textures.output_options.%s' % name
        if not isinstance(options, dict) or set(options) - {'color_space', 'opaque'}:
            raise ValueError(where + ' takes color_space ("srgb" or "linear") and opaque (true or false)')
        item = {}
        if 'color_space' in options:
            if not isinstance(options['color_space'], STRING) or options['color_space'] not in COLOR_SPACES:
                raise ValueError(where + '.color_space needs "srgb" or "linear"')
            item['color_space'] = str(options['color_space'])
        if 'opaque' in options:
            if not isinstance(options['opaque'], bool):
                raise ValueError(where + '.opaque needs true or false')
            item['opaque'] = options['opaque']
        checked[str(name)] = item
    return checked


def output_format(textures, output):
    """(color_space, opaque) of one output; defaults 'srgb' ('linear' for the data nodes of cop_vex) and False."""
    kind = [n['type'] for n in textures['nodes'] if n['id'] == output][0]
    options = (textures.get('output_options') or {}).get(output) or {}
    return options.get('color_space', 'linear' if is_data(kind) else 'srgb'), bool(options.get('opaque', False))


def texture_file(output_id):
    from turnaround_spec import FILE, TEXTURE
    if output_id == TEXTURE:
        return FILE
    from bake_spec import MAPS, PREFIX, map_file
    if output_id.startswith(PREFIX) and output_id[len(PREFIX):] in MAPS:
        return map_file(output_id[len(PREFIX):])
    return FOLDER + '/' + output_id + '.png'


def _param_schema(spec):
    typ, lo, hi, default = spec
    if typ == 'enum':
        return {'type': 'string', 'enum': list(lo), 'default': default}
    if typ in ('text', 'image'):
        return {'type': 'string', 'pattern': hi, 'maxLength': lo, 'default': default}
    scalar = {'type': 'integer' if typ in ('int', 'i2') else 'number', 'minimum': lo, 'maximum': hi}
    if typ == 'stops':
        return {'type': 'array', 'minItems': 2, 'maxItems': MAX_STOPS, 'default': default,
                'items': {'type': 'array', 'items': {'type': 'number', 'minimum': lo, 'maximum': hi}, 'minItems': 4, 'maxItems': 4}}
    if typ[:1] in 'vi' and typ[1:].isdigit():
        return {'type': 'array', 'items': scalar, 'minItems': int(typ[1:]), 'maxItems': int(typ[1:]), 'default': default}
    return dict(scalar, default=default)


def textures_schema():
    variants = []
    for kind in sorted(set(CATALOG) - set(INTERNAL)):
        note = {'description': CATALOG[kind]['description']} if 'description' in CATALOG[kind] else {}
        variants.append(dict(note, **{'type': 'object', 'additionalProperties': False, 'required': ['id', 'type', 'params'],
                         'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'},
                                        'type': {'const': kind},
                                        'params': {'type': 'object', 'additionalProperties': False,
                                                   'properties': dict((k, _param_schema(s)) for k, s in CATALOG[kind]['params'].items())}}}))
    return {'type': 'object', 'additionalProperties': False, 'required': ['nodes', 'outputs'],
            'properties': {'resolution': {'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 256},
                           'nodes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_NODES, 'items': {'oneOf': variants}},
                           'connections': {'type': 'array', 'maxItems': MAX_LINKS, 'items': {
                               'type': 'object', 'additionalProperties': False, 'required': ['src', 'dst', 'input'],
                               'properties': {'src': {'type': 'string'}, 'dst': {'type': 'string'},
                                              'input': {'type': 'integer', 'minimum': 0, 'maximum': 3}}}},
                           'outputs': {'type': 'array', 'minItems': 1, 'maxItems': MAX_OUTPUTS, 'items': {'type': 'string'}},
                           'output_options': {'type': 'object', 'description': 'optional per-output PNG format, keyed by output id: '
                                              'color_space "srgb" (default, except linear for cop_height_to_normal and cop_channel_pack outputs: RGB encoded with the sRGB curve, sRGB chunk written) or '
                                              '"linear" (RGB stored as computed, clamped to 0-1, no sRGB chunk; for data maps such as '
                                              'normal, roughness or height maps); opaque true writes alpha 255 for every pixel '
                                              '(default false: the alpha plane as cooked, 1 where the node has none)',
                                              'additionalProperties': {'type': 'object', 'additionalProperties': False,
                                                                       'properties': {'color_space': {'type': 'string', 'enum': list(COLOR_SPACES)},
                                                                                      'opaque': {'type': 'boolean', 'default': False}}}}},
            'description': 'Optional COP2 texture graph (square images, %s px). Generators: %s. Two-input nodes take '
                           'input 0 as foreground A and input 1 as background B. cop_height_to_normal makes a normal map and '
                           'cop_channel_pack an ORM map in one node each. Each output id is written as '
                           'artifacts/cop/<id>.png (sRGB 8-bit RGBA unless output_options sets linear or opaque) and can feed material base_color_texture, '
                           'roughness_texture, metallic_texture or emission_texture (needs uv on the geometry). The reply lists per output '
                           'width, height, has_srgb_chunk, min_alpha (0-255) and mean_rgba (0-1, as stored), read back from the PNG.'
                           % ('/'.join(str(r) for r in RESOLUTIONS), ', '.join(GENERATORS))}
