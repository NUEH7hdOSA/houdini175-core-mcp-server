"""Optional bake block of sop_graph_job: maps of a light mesh, read from a detailed one, as PNG files in artifacts/bake.

low is the mesh the maps are for (it needs a uv), high the one with the shape.  sculpt_detail nodes at the end of high are
drawn per texel instead of per point, so their relief may be far finer than any mesh of the job.  The colour maps follow the
shape: worn edges and dirty hollows.  Python 2.7 and 3, no Houdini imports.
"""
import copy

from input_errors import InputError, at, shown

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)

MAPS = ('normal', 'ao', 'height', 'curvature', 'color', 'roughness', 'metallic')
RESOLUTIONS = (128, 256, 512, 1024)
MAX_WORK = 1024 * 1024 * 32   # texels x rays
MAX_DETAILS = 4
FOLDER = 'bake'
PREFIX = 'bake_'              # a materials entry names a map bake_<map>
RGB = lambda default: ('v3', 0, 1, default)
SHARE = lambda default: ('float', 0, 1, default)
WEAR = {'base_color': RGB([.35, .35, .38]), 'edge_color': RGB([.75, .73, .7]), 'dirt_color': RGB([.08, .06, .04]),
        'base_roughness': SHARE(.5), 'edge_roughness': SHARE(.3), 'dirt_roughness': SHARE(.9),
        'base_metallic': SHARE(0.), 'edge_metallic': SHARE(0.), 'dirt_metallic': SHARE(0.),
        'edge_amount': SHARE(.6), 'dirt_amount': SHARE(.6), 'noise_size': ('float', 0, 50, 0.), 'seed': ('int', 0, 999, 0)}
NUMBERS = {'padding': ('int', 0, 64, 8), 'samples': ('int', 4, 128, 32), 'flip_green': ('int', 0, 1, 0),
           'max_distance': ('float', 0, 50, 0.), 'ao_distance': ('float', 0, 50, 0.), 'edge_width': ('float', 0, 50, 0.),
           'height_range': ('float', 0, 50, 0.)}
KEYS = ('low', 'high', 'resolution', 'maps', 'wear') + tuple(sorted(NUMBERS))


def _value(spec, value):
    from schema import number
    kind, lo, hi, default = spec
    if kind == 'v3':
        if type(value) is not list or len(value) != 3:
            raise ValueError('needs [r, g, b], linear, 0-1')
        return [number(c, 'float', lo, hi) for c in value]
    return number(value, kind, lo, hi)


def _section(spec, given, where):
    out = {}
    for key in sorted(spec):
        try:
            out[key] = _value(spec[key], given[key]) if key in given else copy.deepcopy(spec[key][3])
        except ValueError as error:
            raise at(where + key, error)
    return out


def node_ids(value):
    """The nodes a bake block names, before the graph is checked: they count as used."""
    if not isinstance(value, dict):
        return ()
    return tuple(v for v in (value.get('low'), value.get('high')) if isinstance(v, STRINGS))


def details_of(graph, high):
    """(the node whose surface is looked up, the sculpt_detail nodes above it in order)."""
    nodes = dict((n['id'], n) for n in graph['nodes'])
    source = dict((l['dst'], l['src']) for l in graph['connections'] if l['input'] == 0)
    found = []
    while nodes[high]['type'] == 'sculpt_detail':
        found.insert(0, nodes[high]['params'])
        high = source[high]
    return high, found


def validate_bake(value, graph, geometry_class):
    if not isinstance(value, dict) or set(value) - set(KEYS):
        raise InputError('bake', 'takes ' + ', '.join(sorted(KEYS)))
    nodes = dict((n['id'], n) for n in graph['nodes'])
    out = _section(NUMBERS, value, 'bake.')
    out['low'] = value.get('low', graph['output'])
    out['high'] = value.get('high')
    for key in ('low', 'high'):
        if not isinstance(out[key], STRINGS) or out[key] not in nodes:
            raise InputError('bake.' + key, 'needs the id of a node of this job, got %s' % shown(out[key]))
        out[key] = str(out[key])
        if geometry_class(nodes[out[key]]['type'], 'yields') != 'mesh':
            raise InputError('bake.' + key, '%s gives no polygons' % out[key])
    out['resolution'] = value.get('resolution', 512)
    if type(out['resolution']) is not int or out['resolution'] not in RESOLUTIONS:
        raise InputError('bake.resolution', 'needs one of ' + ', '.join(str(r) for r in RESOLUTIONS))
    maps = value.get('maps', ['normal', 'ao'])
    if type(maps) is not list or not maps or any(not isinstance(m, STRINGS) or m not in MAPS for m in maps) or len(set(maps)) != len(maps):
        raise InputError('bake.maps', 'needs a list of different maps out of ' + ', '.join(MAPS))
    out['maps'] = [str(m) for m in maps]
    if out['resolution'] ** 2 * out['samples'] > MAX_WORK:
        raise InputError('bake.samples', 'resolution x resolution x samples is at most %d: at %d use at most %d samples'
                         % (MAX_WORK, out['resolution'], MAX_WORK // out['resolution'] ** 2))
    wear = value.get('wear', {})
    if not isinstance(wear, dict) or set(wear) - set(WEAR):
        raise InputError('bake.wear', 'takes ' + ', '.join(sorted(WEAR)))
    if wear and not set(out['maps']) & set(('color', 'roughness', 'metallic')):
        raise InputError('bake.wear', 'only the maps color, roughness and metallic use it: add one of them to bake.maps')
    out['wear'] = _section(WEAR, wear, 'bake.wear.')
    if len(details_of(graph, out['high'])[1]) > MAX_DETAILS:
        raise InputError('bake.high', 'ends in more than %d sculpt_detail nodes' % MAX_DETAILS)
    return out


def map_file(name):
    return FOLDER + '/' + name + '.png'


def texture_ids(bake):
    """The names a materials entry may use for the maps."""
    return tuple(PREFIX + m for m in bake['maps'])


def is_color(name):
    return name == 'color'


def bake_schema():
    def prop(spec, note):
        kind, lo, hi, default = spec
        item = {'type': 'integer' if kind == 'int' else 'number', 'minimum': lo, 'maximum': hi}
        if kind == 'v3':
            item = {'type': 'array', 'items': item, 'minItems': 3, 'maxItems': 3}
        return dict(item, default=default, **({'description': note} if note else {}))
    notes = {'padding': 'texels the maps run on past the uv borders', 'samples': 'rays per texel for ao, curvature and wear',
             'flip_green': '1 for DirectX normal maps (default +V: OpenGL, glTF)',
             'max_distance': 'm between the two surfaces that is still looked through; 0 = 2 % of the size',
             'ao_distance': 'm the shading looks around; 0 = 20 % of the size',
             'edge_width': 'm: how wide a worn edge or a hollow is, at least 2.5 texels; 0 = 2 % of the size',
             'height_range': 'm shown as white (minus: black, 0.5 is the light surface); 0 = the largest found, see the reply'}
    wear_notes = {'noise_size': 'm of the patches that break up the wear; 0 = 10 % of the size',
                  'edge_amount': 'how much of the edges is worn', 'dirt_amount': 'how much dirt lies in the hollows'}
    node = {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}
    props = dict((k, prop(s, notes[k])) for k, s in NUMBERS.items())
    props.update(
        low=dict(node, description='node of the light mesh the maps are for, with a uv (uv_auto) and normals (normal after it); '
                                   'default: the output'),
        high=dict(node, description='node of the detailed mesh; it need not feed the output. sculpt_detail nodes at its end are drawn '
                                    'per texel'),
        resolution={'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 512},
        maps={'type': 'array', 'items': {'type': 'string', 'enum': list(MAPS)}, 'minItems': 1, 'maxItems': len(MAPS),
              'uniqueItems': True, 'default': ['normal', 'ao']},
        wear={'type': 'object', 'additionalProperties': False, 'description': 'Colours (linear) and values of the maps color, '
              'roughness and metallic: a base, worn edges and dirt in the hollows',
              'properties': dict((k, prop(s, wear_notes.get(k))) for k, s in WEAR.items())})
    return {'type': 'object', 'additionalProperties': False, 'required': ['high'], 'properties': props,
            'description': 'Optional maps of a light mesh baked from a detailed one, as bake/<map>.png: normal (tangent space), ao, height, '
                           'curvature (0.5 flat, white edges, black hollows), color (sRGB), roughness and metallic from wear. A materials '
                           'entry names them bake_normal (normal_texture), bake_color, bake_roughness, bake_metallic.'}
