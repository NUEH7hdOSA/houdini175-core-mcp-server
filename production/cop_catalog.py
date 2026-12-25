"""Curated catalog of standard Houdini 17.5 COP2 nodes for the optional textures block of sop_graph_job.

Same data shape as sop_catalog: a bounded literal vocabulary, the pinned operator, and the controls those
literals set.  Parameter names and menu tokens were read from Houdini 17.5.460.  Python 2.7 and 3, no Houdini.
"""
from cop_vex import ENTRIES as VEX_ENTRIES
from sop_catalog import ENUM, FLOAT, INT, P, TEXT, TOGGLE, resolve


def V2(default, lo=-10, hi=10):
    return ('v2', lo, hi, list(default))


def RGB(default):
    return ('v3', 0, 1, list(default))


def rgba(vector):
    return list(vector) + [1.]


def grey4(value):
    return [value, value, value, 1.]


PIXEL_SIZE = FLOAT(0, 64, 3.)
CATALOG = {
    # Generators: the builder adds overridesize=1 and size=(resolution, resolution).
    'cop_color': {'op': 'color', 'inputs': 0, 'params': {'color': RGB([.5, .5, .5]), 'alpha': FLOAT(0, 1, 1.)},
                  'controls': [('color', 'tuple', P('color', rgba))]},  # alpha is filled in by controls()
    'cop_ramp': {'op': 'ramp', 'inputs': 0,
                 'params': {'type': ENUM(('horiz', 'vert', 'radial', 'concentric'), 'horiz'),
                            'interpolation': ENUM(('step', 'linear', 'easein', 'easeout', 'halfcos'), 'linear'),
                            'start_color': RGB([0., 0., 0.]), 'end_color': RGB([1., 1., 1.]), 'cycles': FLOAT(.1, 20, 1.),
                            'phase': FLOAT(0, 1, 0.), 'rotate': FLOAT(-360, 360, 0.), 'center': V2([.5, .5], 0, 1)},
                 'controls': [('ramp', 'menu', P('type')), ('ginterp', 'menu', P('interpolation')), ('cycles', 'scalar', P('cycles')),
                              ('phase', 'scalar', P('phase')), ('rotate', 'scalar', P('rotate')), ('center', 'tuple', P('center')),
                              ('wrap', 'scalar', 1), ('numpoints', 'scalar', 2), ('p1enable', 'scalar', 1), ('p1pos', 'scalar', 0.),
                              ('p1color', 'tuple', P('start_color', rgba)), ('p2enable', 'scalar', 1), ('p2pos', 'scalar', 1.),
                              ('p2color', 'tuple', P('end_color', rgba))]},
    'cop_noise': {'op': 'noise', 'inputs': 0,
                  'params': {'type': ENUM(('fast', 'hq', 'ffast', 'alligator', 'random'), 'hq'), 'seed': INT(0, 9999, 1),
                             'turbulence': INT(1, 10, 3), 'roughness': FLOAT(0, 1, .5),
                             'frequency': V2([10., 10.], .1, 200), 'offset': V2([0., 0.], -1000, 1000),
                             'amplitude': FLOAT(0, 10, 1.), 'shift': FLOAT(-10, 10, 0.), 'per_channel': TOGGLE(0)},
                  'controls': [('noisetype', 'menu', P('type')), ('seed', 'scalar', P('seed')), ('percomp', 'scalar', P('per_channel')),
                               ('turb', 'scalar', P('turbulence')), ('rough', 'scalar', P('roughness')), ('exp', 'scalar', 1.),
                               ('sfreq', 'tuple', P('frequency')), ('soffset', 'tuple', P('offset')), ('tfreq', 'scalar', 0.),
                               ('amp', 'tuple', P('amplitude', lambda a: [a, a, a, 0.])),
                               ('shift', 'tuple', P('shift', lambda s: [s, s, s, 1.])), ('adjustaspect', 'scalar', 1)]},
    'cop_shape': {'op': 'shape', 'inputs': 0,
                  'params': {'shape': ENUM(('nsided', 'star', 'circle', 'ring', 'rectangle'), 'circle'), 'sides': INT(3, 64, 6),
                             'points': INT(3, 64, 5), 'inner_radius': FLOAT(0, 1, .4), 'fill': ENUM(('closed', 'hollow'), 'closed'),
                             'thickness': FLOAT(.001, .5, .02), 'color': RGB([1., 1., 1.]), 'translate': V2([0., 0.], -1, 1),
                             'scale': V2([1., 1.], .01, 10), 'rotate': FLOAT(-360, 360, 0.)},
                  'controls': [('shape', 'menu', P('shape')), ('numsides', 'scalar', P('sides')), ('numpoints', 'scalar', P('points')),
                               ('innerrad', 'scalar', P('inner_radius')), ('fill', 'menu', P('fill')), ('thickness', 'scalar', P('thickness')),
                               ('keepaspect', 'scalar', 1), ('color', 'tuple', P('color', rgba)), ('translate', 'tuple', P('translate')),
                               ('scale', 'tuple', P('scale')), ('rotate', 'scalar', P('rotate')), ('pivot', 'tuple', [.5, .5])]},
    'cop_font': {'op': 'font', 'inputs': 0,
                 'params': {'text': TEXT('Houdini'), 'size': FLOAT(1, 1000, 100.), 'color': RGB([1., 1., 1.]),
                            'translate': V2([0., 0.], -1, 1), 'align': ENUM(('left', 'center', 'right'), 'center'),
                            'rotate': FLOAT(-360, 360, 0.)},
                 'controls': [('usefile', 'scalar', 0), ('text', 'text', P('text')), ('textsize', 'scalar', P('size')),
                              ('color', 'tuple', P('color', rgba)), ('units', 'menu', 'uv'), ('translate', 'tuple', P('translate')),
                              ('halign', 'menu', P('align')), ('valign', 'menu', 'middle'), ('rotation', 'scalar', P('rotate'))]},
    # Filters.
    'cop_blur': {'op': 'blur', 'inputs': 1, 'params': {'size': PIXEL_SIZE},
                 'controls': [('units', 'menu', 'pixel'), ('blursize', 'scalar', P('size')), ('useindepy', 'scalar', 0)]},
    'cop_bright': {'op': 'bright', 'inputs': 1, 'params': {'brightness': FLOAT(0, 10, 1.), 'shift': FLOAT(-1, 1, 0.)},
                   'controls': [('bright', 'scalar', P('brightness')), ('bshift', 'scalar', P('shift')), ('usecomp', 'scalar', 0)]},
    'cop_contrast': {'op': 'contrast', 'inputs': 1, 'params': {'contrast': FLOAT(0, 10, 1.), 'center': FLOAT(0, 1, .5)},
                     # 'contrast'/'center' are UI callbacks in 17.5; the cooked control is global = (scale, offset).
                     'controls': [('global', 'tuple', P('contrast'))]},  # offset is filled in by controls()
    'cop_gamma': {'op': 'gamma', 'inputs': 1, 'params': {'gamma': FLOAT(.1, 10, 1.)},
                  'controls': [('gamma', 'scalar', P('gamma')), ('usecomp', 'scalar', 0)]},
    'cop_hsv': {'op': 'hsv', 'inputs': 1,
                'params': {'hue_shift': FLOAT(-180, 180, 0.), 'saturation': FLOAT(0, 4, 1.), 'value': FLOAT(0, 4, 1.)},
                'controls': [('op', 'menu', 'adjust'), ('hueshift', 'scalar', P('hue_shift')), ('satscale', 'scalar', P('saturation')),
                             ('valscale', 'scalar', P('value'))]},
    'cop_invert': {'op': 'invert', 'inputs': 1, 'params': {}, 'controls': []},
    'cop_mono': {'op': 'mono', 'inputs': 1,
                 'params': {'source': ENUM(('lum', 'average', 'max', 'min', 'red', 'green', 'blue'), 'lum')},
                 'controls': [('op', 'menu', P('source')), ('keepasvec', 'scalar', 1)]},
    'cop_quantize': {'op': 'quantize', 'inputs': 1, 'params': {'step': FLOAT(.01, 1, .1)},
                     'controls': [('step', 'scalar', P('step'))]},
    'cop_clamp': {'op': 'limit', 'inputs': 1, 'params': {'low': FLOAT(-10, 10, 0.), 'high': FLOAT(-10, 10, 1.)},
                  'controls': [('lower', 'scalar', 1), ('lval', 'scalar', P('low')), ('upper', 'scalar', 1), ('uval', 'scalar', P('high'))]},
    'cop_edge': {'op': 'edge', 'inputs': 1, 'params': {'method': ENUM(('prewitt', 'sobel'), 'sobel')},
                 'controls': [('type', 'menu', P('method'))]},
    'cop_sharpen': {'op': 'sharpen', 'inputs': 1, 'params': {'size': PIXEL_SIZE},
                    'controls': [('units', 'menu', 'pixel'), ('ssize', 'tuple', P('size', lambda s: [s, s]))]},
    'cop_median': {'op': 'median', 'inputs': 1, 'params': {'size': ENUM(('3', '5'), '3')},
                   'controls': [('fsize', 'menu', P('size'))]},
    'cop_expand': {'op': 'expand', 'inputs': 1,
                   'params': {'mode': ENUM(('expand', 'shrink'), 'expand'), 'size': PIXEL_SIZE},
                   'controls': [('op', 'menu', P('mode')), ('units', 'menu', 'pixel'), ('size', 'scalar', P('size')), ('useysize', 'scalar', 0)]},
    'cop_flip': {'op': 'flip', 'inputs': 1, 'params': {'flip_x': TOGGLE(1), 'flip_y': TOGGLE(0)},
                 'controls': [('xflip', 'scalar', P('flip_x')), ('yflip', 'scalar', P('flip_y')), ('flop', 'scalar', 0)]},
    # Tile (COP2 'tile') changes the image size, so tiling is cop_transform with scale < 1 and wrap 'repeat'.
    'cop_transform': {'op': 'xform', 'inputs': 1,
                      'params': {'translate': V2([0., 0.], -1, 1), 'rotate': FLOAT(-360, 360, 0.), 'scale': V2([1., 1.], .01, 10),
                                 'wrap': ENUM(('repeat', 'clamp', 'decal', 'mirror'), 'repeat')},
                      'controls': [('units', 'menu', 'uv'), ('t', 'tuple', P('translate')), ('rz', 'scalar', P('rotate')),
                                   ('s', 'tuple', P('scale')), ('p', 'tuple', [.5, .5]), ('wrap', 'menu', P('wrap')), ('useblur', 'scalar', 0)]},
    'cop_streak': {'op': 'streak', 'inputs': 1, 'params': {'angle': FLOAT(-360, 360, 0.), 'length': PIXEL_SIZE},
                   'controls': [('rot', 'scalar', P('angle')), ('size', 'scalar', P('length'))]},
    'cop_colorwheel': {'op': 'colorwheel', 'inputs': 0,
                       'params': {'scale': FLOAT(.1, 4, 1.), 'sat_center': FLOAT(0, 1, 0.), 'sat_edge': FLOAT(0, 1, 1.),
                                  'value_center': FLOAT(0, 1, 1.), 'value_edge': FLOAT(0, 1, 1.)},
                       'controls': [('scale', 'scalar', P('scale')), ('satCenter', 'scalar', P('sat_center')),
                                    ('satEdge', 'scalar', P('sat_edge')), ('valCenter', 'scalar', P('value_center')),
                                    ('valEdge', 'scalar', P('value_edge'))]},
    'cop_grain': {'op': 'grain', 'inputs': 1,
                  'params': {'amplitude': FLOAT(0, 4, .5), 'size': FLOAT(.1, 64, 1.), 'seed': INT(0, 9999, 1)},
                  'controls': [('amp', 'scalar', P('amplitude')), ('gsize', 'scalar', P('size')), ('seed', 'scalar', P('seed')),
                               ('timevary', 'scalar', 0), ('compvary', 'scalar', 0)]},
    'cop_emboss': {'op': 'emboss', 'inputs': 1, 'params': {'strength': FLOAT(0, 10, 1.), 'light': V2([1., 1.], -10, 10)},
                   'controls': [('bumpscale', 'scalar', P('strength')), ('lightpos', 'tuple', P('light', lambda v: list(v) + [1.]))]},
    'cop_defocus': {'op': 'defocus', 'inputs': 1, 'params': {'size': PIXEL_SIZE, 'shape': ENUM(('circle', 'poly'), 'circle')},
                    'controls': [('defocusx', 'scalar', P('size')), ('usey', 'scalar', 0), ('shape', 'menu', P('shape')),
                                 ('ring', 'scalar', 0), ('boost', 'scalar', 0)]},
    'cop_radialblur': {'op': 'radialblur', 'inputs': 1,
                       'params': {'radial': FLOAT(0, 1, .1), 'angular': FLOAT(0, 180, 0.), 'center': V2([.5, .5], 0, 1)},
                       'controls': [('radialblur', 'scalar', P('radial')), ('angularblur', 'scalar', P('angular')),
                                    ('center', 'tuple', P('center', lambda v: list(v) + [0.]))]},
    'cop_levels': {'op': 'levels', 'inputs': 1,
                   'params': {'in_min': FLOAT(0, 1, 0.), 'in_max': FLOAT(0, 1, 1.), 'gamma': FLOAT(.1, 10, 1.),
                              'out_min': FLOAT(0, 1, 0.), 'out_max': FLOAT(0, 1, 1.)},
                   # 17.5 orders these pairs max first: from = (frommax, frommin).
                   'controls': [('from', 'tuple', [P('in_max'), P('in_min')]), ('gamma', 'scalar', P('gamma')),
                                ('to', 'tuple', [P('out_max'), P('out_min')])]},
    'cop_colorcorrect': {'op': 'colorcorrect', 'inputs': 1,
                         'params': {'gain': ('v3', 0, 4, [1., 1., 1.]), 'add': ('v3', -1, 1, [0., 0., 0.]),
                                    'gamma': ('v3', .1, 4, [1., 1., 1.]), 'contrast': ('v3', 0, 4, [1., 1., 1.])},
                         'controls': [('mult', 'tuple', P('gain')), ('add', 'tuple', P('add')), ('gamma', 'tuple', P('gamma')),
                                      ('contrast', 'tuple', P('contrast'))]},
    'cop_blend': {'op': 'blend', 'inputs': 2, 'params': {'factor': FLOAT(0, 1, .5)},
                  'controls': [('blendop', 'menu', 'factor'), ('factor', 'scalar', P('factor'))]},
}
# Two-input composites: input 0 is the foreground (A), input 1 the background (B).
for _name in ('add', 'subtract', 'multiply', 'max', 'min', 'over', 'under', 'inside', 'outside', 'screen', 'atop', 'xor', 'diff'):
    CATALOG['cop_' + _name] = {'op': _name, 'inputs': 2,
                               'params': {'fg_weight': FLOAT(0, 4, 1.), 'bg_weight': FLOAT(0, 4, 1.)},
                               'controls': [('fgweight', 'scalar', P('fg_weight')), ('bgweight', 'scalar', P('bg_weight')),
                                            ('useblur', 'scalar', 0), ('t', 'tuple', [0., 0.]), ('s', 'tuple', [1., 1.])]}
CATALOG.update(VEX_ENTRIES)
# A picture; the builder's size controls scale it to the resolution.
CATALOG['cop_image'] = {
    'op': 'file', 'inputs': 0,
    'params': {'file': ('image', 96, r'^[A-Za-z0-9][A-Za-z0-9 _./-]{0,95}$', ''), 'job': ('image', 32, r'^([0-9a-f]{32})?$', ''),
               'sha256': ('image', 64, r'^([0-9a-f]{64})?$', ''), 'color_space': ENUM(('auto', 'srgb', 'linear'), 'auto')},
    'controls': [],
    'description': 'A picture as an input, scaled to the resolution. file is "bake/<map>" (a map of this job\'s bake block), a picture name of '
                   'the import folder, or, with job and sha256, "bake/<map>.png" or "cop/<id>.png" of an earlier job (both from its reply). '
                   'color_space says how the file is stored: auto is linear for bake maps other than color and for exr, hdr, rat and pic files, else srgb; srgb is turned into linear.'}
GENERATORS = tuple(sorted(k for k, v in CATALOG.items() if v['inputs'] == 0))


def controls(kind, params):
    if kind == 'cop_contrast':
        k = params['contrast']
        return [('global', 'tuple', [k, params['center'] * (1. - k)])]
    if kind == 'cop_image':
        from cop_image import hip_path
        return [('filename1', 'text', hip_path(params)), ('linearize', 'scalar', int(params['color_space'] == 'srgb')),
                ('colorspace', 'menu', params['color_space']), ('overridedepth', 'menu', 'specific'), ('depth', 'menu', 'float32')]
    if kind == 'cop_color':
        return [('color', 'tuple', list(params['color']) + [params['alpha']])]
    return [(name, mode, resolve(value, params)) for name, mode, value in CATALOG[kind]['controls']]
