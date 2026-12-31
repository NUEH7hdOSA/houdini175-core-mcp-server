"""Optional surface block of sop_graph_job: a stack of material layers, as in Substance Painter, turned into PBR maps.

The first layer covers everything; each later one lies on it where its mask is white.  The block is turned into an
ordinary textures graph (cop_patterns nodes), so it is built, saved in the HIP, written and verified in the same way.
Python 2.7 and 3, no Houdini imports.
"""
import copy

from cop_catalog import CATALOG
from input_errors import InputError, at, shown
from surface_looks import LOOKS
from surface_presets import MATERIALS

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)

OUTPUTS = ('base_color', 'normal', 'roughness', 'metallic', 'ao', 'height', 'orm', 'opacity')
RESOLUTIONS = (128, 256, 512, 1024)
MAX_LAYERS = 6
PATTERNS = dict((k[4:], CATALOG[k]['params']) for k in
                ('cop_tile_noise', 'cop_cells', 'cop_bricks', 'cop_weave', 'cop_scratches', 'cop_scatter', 'cop_scales', 'cop_strands', 'cop_leaves'))
WHERE = ('all', 'noise', 'edges', 'hollows', 'high', 'low', 'pattern', 'image', 'own')
RGB, SHARE = ('v3', 0, 1, None), ('float', 0, 1, None)
LAYER = {'color': RGB, 'color2': RGB, 'roughness': ('v2', 0, 1, None), 'metallic': SHARE, 'relief': ('float', -1, 1, None),
         'thickness': ('float', -1, 1, 0.), 'level': ('int', 0, 1, 0), 'opacity': ('float', 0, 1, 1.), 'scale': ('float', .1, 16, 1.),
         'seed': ('int', 0, 9999, None)}
MASK = {'amount': SHARE, 'softness': ('float', .001, 1, None), 'breakup': ('float', 0, 1, .6), 'cells': ('i2', 1, 256, [6, 6]),
        'width': ('float', .001, .1, .006), 'invert': ('int', 0, 1, 0), 'seed': ('int', 0, 9999, None),
        'gain': ('float', 0, 20, None)}
TOP = {'height_scale': ('float', 0, 1, .02), 'ao_strength': ('float', 0, 4, 1.), 'flip_green': ('int', 0, 1, 0), 'seed': ('int', 0, 9999, 1),
       'apply': ('int', 0, 1, 0), 'scale': ('float', .1, 16, 1.), 'cutout': ('int', 0, 1, 0)}
BAKED_GAIN = 5.          # soft edges give a baked curvature of only 0.5 + 0.1; sharp ones simply reach white
OUTLINE = {'amount': .9, 'softness': .06}       # everything of a pattern but its black ground
BAKED = ('curvature', 'ao', 'normal')
MATERIAL = 'surface'      # the id of the material that apply makes
APPLIED = ('base_color', 'roughness', 'metallic', 'normal')
AMOUNTS = {'noise': .45, 'edges': .7, 'hollows': .6, 'high': .4, 'low': .4, 'pattern': None, 'image': None, 'all': None, 'own': None}


def _read(spec, given, where):
    from cop_spec import _param
    out = {}
    for key, rule in spec.items():
        try:
            out[key] = _param(rule, given[key]) if key in given else copy.deepcopy(rule[3])
        except ValueError as error:
            raise at(where + key, error)
    return out


def _object(value, keys, where):
    if not isinstance(value, dict) or set(value) - set(keys):
        raise InputError(where, 'takes ' + ', '.join(sorted(keys)))
    return value


def _pattern(value, where, seed, scale=1., extra=()):
    """{'type', params} of one generator, and its params left out filled in; cells are scaled to whole, tiling counts."""
    if not isinstance(value, dict) or not isinstance(value.get('type'), STRINGS) or value['type'] not in PATTERNS:
        raise InputError(where + '.type', 'needs one of ' + ', '.join(sorted(PATTERNS)))
    kind = str(value['type'])
    spec = PATTERNS[kind]
    given = dict((k, v) for k, v in value.items() if k != 'type' and k not in extra)
    _object(given, spec, where)
    params = _read(spec, given, where + '.')
    if 'seed' not in given:
        params['seed'] = seed
    step = [1, 1]
    if kind == 'weave':
        step = [2, 2] if params['pattern'] == 'plain' else [4, 4]
    elif kind == 'strands':
        step = [params['clump'], 1]
    elif kind in ('bricks', 'scales') and params['shift'] not in (0., 1.):
        step = [1, 2]
    if scale != 1.:
        params['cells'] = [min(256 // s * s, max(s, int(round(c * scale / s)) * s)) for c, s in zip(params['cells'], step)]
    return {'type': 'cop_' + kind, 'params': params}


def _shifted(value, by):
    """A copy of a look's layer whose fixed seeds all move together: layers that share a pattern keep sharing it."""
    if not isinstance(value, dict):
        return copy.deepcopy(value)
    return dict((k, (v + by) % 10000 if k == 'seed' else _shifted(v, by)) for k, v in value.items())


def _look(value, seed):
    """(layers, defaults) of the named look, changed layer by layer, with the caller's own layers on top."""
    name = value.get('look')
    if name is None:
        if 'changes' in value:
            raise InputError('surface.changes', 'goes with look: it changes the named layers of a look')
        return value.get('layers'), {}
    if not isinstance(name, STRINGS) or name not in LOOKS:
        raise InputError('surface.look', 'needs one of %s, got %s' % (', '.join(sorted(LOOKS)), shown(name)))
    look, changes = LOOKS[name], value.get('changes', {})
    names = [layer['name'] for layer in look['layers']]
    _object(changes, names, 'surface.changes')
    layers = []
    for layer in look['layers']:
        change, layer = changes.get(layer['name'], {}), _shifted(layer, seed - 1)
        part = layer.pop('name')
        if type(change) is int and change == 0 and layers:
            continue
        if not isinstance(change, dict):
            raise InputError('surface.changes.' + part, 'needs the fields to change, or 0 to leave the layer out (not the first one)')
        # Checked here, so that a mistake is reported by the name the caller used and not by a place in the stack.
        _object(change, tuple(LAYER) + ('material', 'pattern', 'detail', 'mask'), 'surface.changes.' + part)
        for key, item in change.items():
            if key in ('mask', 'pattern', 'detail') and isinstance(item, dict) and isinstance(layer.get(key), dict) \
                    and item.get('type', layer[key].get('type')) == layer[key].get('type') and item.get('where', layer[key].get('where')) == layer[key].get('where'):
                item = dict(layer[key], **item)
            layer[key] = item
        layers.append(layer)
    more = value.get('layers', [])
    if type(more) is not list:
        raise InputError('surface.layers', 'needs a list')
    return layers + more, dict((k, v) for k, v in look.items() if k in TOP)


def _layer(value, number, seed, scale=1.):
    where = 'surface.layers[%d]' % number
    _object(value, tuple(LAYER) + ('material', 'pattern', 'detail', 'mask'), where)
    name = value.get('material')
    if name is not None and (not isinstance(name, STRINGS) or name not in MATERIALS):
        raise InputError(where + '.material', 'needs one of %s, got %s' % (', '.join(sorted(MATERIALS)), shown(name)))
    preset = MATERIALS[name] if name else {'color': [.5, .5, .5], 'color2': value.get('color', [.5, .5, .5]), 'roughness': [.5, .5], 'metallic': 0.,
                                           'relief': 0., 'pattern': {'type': 'tile_noise'}, 'detail': None}
    out = _read(LAYER, value, where + '.')
    for key in ('color', 'color2', 'roughness', 'metallic', 'relief'):
        if key not in value:
            out[key] = copy.deepcopy(preset[key])
    if 'color' in value and 'color2' not in value:
        # keep the contrast of the material when only its main colour is given
        out['color2'] = [min(1., c * 1.25) for c in out['color']] if name else list(out['color'])
    if 'seed' not in value:
        out['seed'] = (seed + 101 * number) % 10000
    out['pattern'] = _pattern(value.get('pattern', preset['pattern']), where + '.pattern', out['seed'], out['scale'] * scale)
    detail = value['detail'] if 'detail' in value else (None if 'pattern' in value else preset['detail'])
    out['detail'] = None
    if detail is not None:
        out['detail'] = _pattern(detail, where + '.detail', (out['seed'] + 17) % 10000, out['scale'] * scale, ('amount',))
        out['detail']['amount'] = _read({'amount': ('float', -1, 1, .3)}, dict((k, v) for k, v in detail.items() if k == 'amount'),
                                        where + '.detail.')['amount']
    out['mask'] = _mask(value.get('mask', {'where': 'own'} if number and out['pattern']['type'] == 'cop_leaves' else {}), where + '.mask', number, out['seed'], scale)
    if out['mask']['where'] == 'own':
        out['mask']['pattern'] = _outline(out['pattern'])
    return out


def _outline(pattern):
    """The same leaves or scales as a mask; the other patterns are their own mask."""
    if pattern['type'] != 'cop_leaves':
        return pattern
    return {'type': pattern['type'], 'params': dict(pattern['params'], output='mask')}


def _mask(value, where, number, seed, scale=1.):
    _object(value, tuple(MASK) + ('where', 'pattern', 'image'), where)
    place = value.get('where', 'pattern' if 'pattern' in value else 'image' if 'image' in value else 'all')
    if not isinstance(place, STRINGS) or place not in WHERE:
        raise InputError(where + '.where', 'needs one of ' + ', '.join(WHERE))
    if number == 0 and place != 'all':
        raise InputError(where, 'the first layer covers everything: put the mask on a later layer')
    if ('pattern' in value) != (place == 'pattern') or ('image' in value) != (place == 'image'):
        raise InputError(where, 'pattern goes with where "pattern", image with where "image"')
    out = _read(MASK, value, where + '.')
    out['where'] = str(place)
    if out['seed'] is None:
        out['seed'] = (seed + 53) % 10000
    out['cells'] = [min(256, max(1, int(round(c * scale)))) for c in out['cells']]
    out['scan'] = 'amount' in value or 'softness' in value or place == 'noise'
    if out['amount'] is None:
        out['amount'] = AMOUNTS[place] if AMOUNTS[place] is not None else .5
    if out['softness'] is None:
        out['softness'] = .1 if place in ('noise', 'pattern', 'image') else .25
    if place == 'pattern':
        out['pattern'] = _pattern(value['pattern'], where + '.pattern', out['seed'], scale)
    if place == 'image':
        out['image'] = _object(value['image'], ('file', 'job', 'sha256', 'color_space'), where + '.image')
    return out


def validate_surface(value, bake=None):
    """The block with every default filled in."""
    _object(value, tuple(TOP) + ('resolution', 'look', 'changes', 'layers', 'outputs', 'bake'), 'surface')
    layers, defaults = _look(value, _read({'seed': TOP['seed']}, dict((k, v) for k, v in value.items() if k == 'seed'), 'surface.')['seed'])
    out = _read(TOP, dict(defaults, **value), 'surface.')
    out['resolution'] = value.get('resolution', 512)
    if type(out['resolution']) is not int or out['resolution'] not in RESOLUTIONS:
        raise InputError('surface.resolution', 'needs one of ' + ', '.join(str(r) for r in RESOLUTIONS))
    if type(layers) is not list or not 1 <= len(layers) <= MAX_LAYERS:
        raise InputError('surface.layers', 'needs 1-%d layers, the lowest first, those of a look included' % MAX_LAYERS)
    out['layers'] = [_layer(layer, i, out['seed'], out['scale']) for i, layer in enumerate(layers)]
    names = value.get('outputs', ['base_color', 'normal', 'orm'])
    if type(names) is not list or not names or any(not isinstance(n, STRINGS) or n not in OUTPUTS for n in names) or len(set(names)) != len(names):
        raise InputError('surface.outputs', 'needs a list of different maps out of ' + ', '.join(OUTPUTS))
    if 'opacity' in names and not out['cutout']:
        raise InputError('surface.outputs', 'opacity needs cutout 1')
    wanted = set(names) | (set(('opacity',)) if out['apply'] and out['cutout'] else set()) | (set(APPLIED) if out['apply'] else set())
    out['outputs'] = [n for n in OUTPUTS if n in wanted]
    out['bake'] = _baked(value.get('bake', 0), bake, out)
    return out


def _baked(value, bake, surface):
    """{map: cop_image params} of the baked maps the masks, the normal and the ao use."""
    if type(value) is int and value in (0, 1):
        if not value:
            return {}
        if not bake or not set(bake['maps']) & set(BAKED):
            raise InputError('surface.bake', '1 needs a bake block in this job with some of the maps ' + ', '.join(BAKED))
        if bake['flip_green'] != surface['flip_green']:
            raise InputError('surface.flip_green', 'must equal bake.flip_green')
        return dict((m, {'file': 'bake/' + m}) for m in BAKED if m in bake['maps'])
    keys = ('job',) + BAKED
    if not isinstance(value, dict) or set(value) - set(keys) or 'job' not in value or len(value) < 2:
        raise InputError('surface.bake', 'takes 1 (the bake block of this job) or {"job": id, "curvature": sha256, "ao": sha256, '
                                         '"normal": sha256} of an earlier one')
    return dict((m, {'file': 'bake/%s.png' % m, 'job': value['job'], 'sha256': value[m]}) for m in BAKED if m in value)


class _Graph(object):
    def __init__(self):
        self.nodes, self.links = [], []

    def add(self, name, kind, params=None, inputs=()):
        if not inputs:      # a pattern that several layers share (a marking on fur) is cooked once
            for node in self.nodes:
                if node['type'] == kind and node['params'] == (params or {}) and not any(l['dst'] == node['id'] for l in self.links):
                    return node['id']
        self.nodes.append({'id': name, 'type': kind, 'params': params or {}})
        self.links += [{'src': source, 'dst': name, 'input': slot} for slot, source in enumerate(inputs) if source]
        return name


def compile_surface(surface):
    """The textures request the stack stands for."""
    graph, baked = _Graph(), {}
    masked = [layer['mask']['where'] for layer in surface['layers']]
    use = {'curvature': 'edges' in masked or 'hollows' in masked, 'ao': 'hollows' in masked or set(('ao', 'orm')) & set(surface['outputs']),
           'normal': 'normal' in surface['outputs']}
    for name in BAKED:
        if name in surface['bake'] and use[name]:
            baked[name] = graph.add('baked_' + name, 'cop_image', surface['bake'][name])
    color = data = None
    span = 0.
    for i, layer in enumerate(surface['layers']):
        prefix = 'l%d_' % i
        source = graph.add(prefix + 'pattern', layer['pattern']['type'], layer['pattern']['params'])
        if layer['detail']:
            fine = graph.add(prefix + 'detail', layer['detail']['type'], layer['detail']['params'])
            amount = layer['detail']['amount']
            source = graph.add(prefix + 'detailed', 'cop_mask_mix', {'mode': 'normal' if amount >= 0 else 'subtract', 'opacity': abs(amount)},
                               (fine, source))
        inputs = (source,)
        if i:
            inputs = (source, color, _build_mask(graph, prefix, layer['mask'], color, baked, span))
        own = {'opacity': layer['opacity']}
        color, data = (
            graph.add(prefix + 'color', 'cop_layer_color', dict(own, color=layer['color'], color2=layer['color2'], relief=layer['relief'],
                                                                thickness=layer['thickness'], level=layer['level']), inputs),
            graph.add(prefix + 'data', 'cop_layer_data', dict(own, roughness=layer['roughness'][0], roughness2=layer['roughness'][1],
                                                              metallic=layer['metallic']), inputs[:1] + ((data,) + inputs[2:] if i else ())))
        span += abs(layer['relief']) + abs(layer['thickness'])
    _finish(graph, surface, color, data, baked)
    return {'resolution': surface['resolution'], 'nodes': graph.nodes, 'connections': graph.links, 'outputs': list(surface['outputs']),
            'output_options': {'base_color': {'color_space': 'srgb'} if surface['cutout'] else {'opaque': True}} if 'base_color' in surface['outputs'] else {}}


def _build_mask(graph, prefix, mask, below, baked, span):
    place, name = mask['where'], prefix + 'mask'
    if place == 'all':
        return graph.add(name, 'cop_color', {'color': [1., 1., 1.]})
    scan = {'amount': mask['amount'], 'softness': mask['softness'], 'invert': mask['invert']}
    noise = {'cells': mask['cells'], 'octaves': 6, 'roughness': .6, 'contrast': 1.6, 'seed': mask['seed']}
    if place == 'noise':
        return graph.add(name, 'cop_scan', scan, (graph.add(prefix + 'mask_noise', 'cop_tile_noise', noise),))
    if place == 'own':
        source = graph.add(prefix + 'mask_source', mask['pattern']['type'], mask['pattern']['params'])
        return source if mask['pattern']['params'].get('output') == 'mask' else \
            graph.add(name, 'cop_scan', dict(OUTLINE, amount=mask['amount'] if mask['scan'] else OUTLINE['amount']), (source,))
    if place in ('pattern', 'image'):
        source = graph.add(prefix + 'mask_source', *((mask['pattern']['type'], mask['pattern']['params']) if place == 'pattern'
                                                     else ('cop_image', mask['image'])))
        return graph.add(name, 'cop_scan', scan, (source,)) if mask['scan'] else \
            graph.add(name, 'cop_invert', {}, (source,)) if mask['invert'] else source
    if mask['invert']:
        raise InputError('surface mask', 'invert goes with noise, pattern and image; use hollows for edges and low for high')
    stretch = 1. / max(span, .02)
    params = {'where': place, 'amount': mask['amount'], 'softness': mask['softness'], 'breakup': mask['breakup']}
    source, occlusion = below, None
    if place in ('high', 'low'):
        params.update(source='alpha', gain=min(20., stretch))
    elif 'curvature' in baked:
        source, occlusion = baked['curvature'], baked.get('ao') if place == 'hollows' else None
        params['gain'] = BAKED_GAIN
    else:
        source = graph.add(prefix + 'mask_curve', 'cop_height_curvature', {'source': 'alpha', 'radius': mask['width'], 'gain': min(50., 4. * stretch)},
                           (below,))
    if mask['gain'] is not None:
        params['gain'] = mask['gain']
    noise['contrast'] = 3.      # the mask of a sharp edge is an even band: only a strong noise breaks it up
    return graph.add(name, 'cop_wear_mask', params, (source, graph.add(prefix + 'mask_noise', 'cop_tile_noise', noise), occlusion))


def _finish(graph, surface, color, data, baked):
    wanted = surface['outputs']
    if surface['cutout']:
        # the holes are the black ground of the pattern of the first layer; base_color carries them as alpha
        shape = _outline(surface['layers'][0]['pattern'])
        cut = graph.add('cut_shape', shape['type'], shape['params'])
        if shape['type'] != 'cop_leaves':
            cut = graph.add('cut_mask', 'cop_scan', OUTLINE, (cut,))
        if 'opacity' in wanted:
            graph.add('opacity', 'cop_channel_pack', dict((c, '0.lum') for c in ('red', 'green', 'blue')), (cut,))
        if 'base_color' in wanted:
            graph.add('base_color', 'cop_channel_pack', {'red': '0.red', 'green': '0.green', 'blue': '0.blue', 'alpha': '1.lum'}, (color, cut))
    elif 'base_color' in wanted:
        graph.add('base_color', 'cop_bright', {}, (color,))
    if 'normal' in wanted:
        params = {'source': 'alpha', 'height_scale': surface['height_scale'], 'flip_green': surface['flip_green']}
        if 'normal' in baked:
            graph.add('normal', 'cop_normal_mix', {}, (graph.add('layer_normal', 'cop_height_to_normal', params, (color,)), baked['normal']))
        else:
            graph.add('normal', 'cop_height_to_normal', params, (color,))
    grey = lambda channel: dict((c, '0.' + channel) for c in ('red', 'green', 'blue'))
    if 'roughness' in wanted:
        graph.add('roughness', 'cop_channel_pack', grey('red'), (data,))
    if 'metallic' in wanted:
        graph.add('metallic', 'cop_channel_pack', grey('green'), (data,))
    if set(('ao', 'orm')) & set(wanted):
        params = {'source': 'alpha', 'height_scale': surface['height_scale'], 'strength': surface['ao_strength']}
        shade = graph.add('layer_ao' if 'ao' in baked or 'ao' not in wanted else 'ao', 'cop_height_ao', params, (color,))
        if 'ao' in baked:
            shade = graph.add('ao' if 'ao' in wanted else 'joined_ao', 'cop_mask_mix', {'mode': 'multiply'}, (shade, baked['ao']))
        if 'orm' in wanted:
            graph.add('orm', 'cop_channel_pack', {'red': '0.lum', 'green': '1.red', 'blue': '1.green'}, (shade, data))
    if 'height' in wanted:
        graph.add('height', 'cop_channel_pack', grey('alpha'), (color,))


def surface_material(cutout=False):
    """The material of apply: the maps alone decide, so every value they multiply is 1."""
    return dict({'id': MATERIAL, 'base_color': [1., 1., 1.], 'use_point_color': 0, 'roughness': 1., 'metallic': 1.,
            'base_color_texture': 'base_color', 'roughness_texture': 'roughness', 'metallic_texture': 'metallic', 'normal_texture': 'normal'},
                **({'opacity_texture': 'opacity'} if cutout else {}))


def surface_schema():
    from cop_spec import _param_schema

    def prop(rule, note, default=None):
        item = _param_schema(rule[:3] + (rule[3] if rule[3] is not None else default,))
        if item.get('default') is None:
            item.pop('default', None)
        return dict(item, description=note) if note else item

    def pattern(note, extra=None):
        keys = dict((key, {}) for params in PATTERNS.values() for key in params)
        props = dict(keys, type={'type': 'string', 'enum': sorted(PATTERNS)}, **(extra or {}))
        return {'type': 'object', 'required': ['type'], 'additionalProperties': False, 'properties': props, 'description': note}
    notes = {'color': 'linear colour of the low (dark) parts of the pattern', 'color2': 'linear colour of the high parts',
             'roughness': '[low parts, high parts]', 'relief': 'height of the pattern, a part of height_scale', 'thickness': 'lifts the whole layer',
             'level': '1 = the layer hides the relief below it (mud, snow); 0 = it follows it (paint, dust)',
             'scale': 'multiplies the cells of the pattern: 2 = finer', 'seed': 'other random places'}
    mask_notes = {'amount': 'how much is covered', 'softness': 'width of the edge of the mask', 'breakup': 'how much noise breaks up edges, hollows, high and low',
                  'gain': 'for edges, hollows, high and low: strengthens the map they come from (left out: chosen for you, 5 for a bake); raise it '
                          'when a soft shape shows no wear',
                  'cells': 'size of that noise (whole counts across, up)', 'width': 'edges and hollows without a bake: how wide, part of the image',
                  'invert': '1 swaps black and white (noise, pattern, image)'}
    image = {'type': 'object', 'additionalProperties': False, 'required': ['file'], 'description': 'as the params of cop_image',
             'properties': dict((k, {'type': 'string'}) for k in ('file', 'job', 'sha256', 'color_space'))}
    mask = {'type': 'object', 'additionalProperties': False, 'description': 'where the layer shows (not for the first one)',
            'properties': dict(dict((k, prop(r, mask_notes.get(k))) for k, r in MASK.items()),
                               where={'type': 'string', 'enum': list(WHERE), 'default': 'all', 'description': 'own: the outline of the pattern of this layer '
                                      '(leaves lying on soil; the default for leaves); edges (worn corners) and hollows (dirt, rust) come '
                                      'from the baked curvature with bake, else from the relief of the layers below; high and low from that relief'},
                               pattern=pattern('a generator as the mask, e.g. bricks with output mask, or scratches'), image=image)}
    layer = dict((k, prop(r, notes.get(k))) for k, r in LAYER.items())
    layer.update(mask=mask, pattern=pattern('replaces the pattern of the material: a cop_ generator without cop_, with its params'),
                 detail=pattern('a second, finer pattern mixed in by amount (negative: cut out)', {'amount': {'type': 'number', 'minimum': -1, 'maximum': 1}}),
                 material={'type': 'string', 'enum': sorted(MATERIALS), 'description': 'start values; every other field changes them'})
    top_notes = {'height_scale': 'height of the full relief as a part of the image width, for normal and ao',
                 'flip_green': '1 for DirectX normal maps', 'apply': '1 also makes the material "surface" from the maps and puts it on the output, which needs a uv'}
    top_notes.update(scale='multiplies the cells of every pattern and mask: 2 = everything half as large',
                     cutout='1: the black ground of the pattern of the first layer becomes holes, as the alpha of base_color.png and as the map opacity '
                            '(a leaf, grass or hair card); turn on alpha cutout for that material in the game engine')
    props = dict((k, prop(r, top_notes.get(k))) for k, r in TOP.items())
    props.update(look={'type': 'string', 'enum': sorted(LOOKS), 'description': 'a ready stack of layers, in place of layers; layers then adds more on top. '
                       '(layer names; width of one tile): ' + '; '.join('%s: %s (%s; %g m)' % (k, LOOKS[k]['about'], ', '.join(l['name'] for l in LOOKS[k]['layers']), LOOKS[k]['tile'])
                                                            for k in sorted(LOOKS))},
                 changes={'type': 'object', 'description': 'changes layers of the look by name: {"stripes": {"color": [0.02, 0.01, 0.01]}}; fields as in layers, those of mask, pattern and '
                          'detail one by one; 0 leaves the layer out', 'additionalProperties': {'type': ['object', 'integer']}})
    props.update(resolution={'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 512},
                 layers={'type': 'array', 'minItems': 1, 'maxItems': MAX_LAYERS, 'description': 'the lowest first',
                         'items': {'type': 'object', 'additionalProperties': False, 'properties': layer}},
                 outputs={'type': 'array', 'items': {'type': 'string', 'enum': list(OUTPUTS)}, 'minItems': 1, 'uniqueItems': True,
                          'default': ['base_color', 'normal', 'orm'], 'description': 'orm = occlusion, roughness, metallic in red, green, blue'},
                 bake={'description': '1: use curvature, ao and normal of this job\'s bake block (same resolution) for the masks, the normal and the ao; '
                                      'or {"job", "curvature": sha256, "ao": sha256, "normal": sha256} of an earlier job, so layers can be tried without baking again',
                       'type': ['integer', 'object'], 'default': 0})
    return {'type': 'object', 'additionalProperties': False, 'anyOf': [{'required': ['layers']}, {'required': ['look']}], 'properties': props,
            'description': 'Optional layered material (Substance-like): a stack of materials with masks becomes a tiling PBR set, cop/<map>.png. '
                           'Not together with textures. Materials: ' + '; '.join('%s (%s)' % (k, MATERIALS[k]['about']) for k in sorted(MATERIALS)) + '.'}
