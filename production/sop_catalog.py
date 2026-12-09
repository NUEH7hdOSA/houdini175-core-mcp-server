"""Curated catalog of standard Houdini Core 17.5 SOPs and selected SideFX Labs 17.5 SOPs.

Every entry is data: a bounded literal request vocabulary, the pinned operator name, the
Houdini 17.5.460 controls those literals set, and a conservative projected point rule.
Parameter names, menu tokens and operator versions were read from Houdini 17.5.460 itself
(hou.NodeType.parmTemplates(), no scene).  Python 2.7 and 3 compatible, no Houdini imports.

Spec tuples follow schema.PARAMS: (kind, lo, hi, default) where kind is 'int', 'float' or
'vN'.  The extra kind 'enum' is ('enum', tokens, None, default): one exact string token.
"""


def P(key, table=None):
    """Reference to a validated request parameter, optionally mapped through a fixed table."""
    return ('$', key, table)


def is_ref(value):
    return type(value) is tuple and len(value) == 3 and value[0] == '$'


def V3(default, lo=-50, hi=50):
    return ('v3', lo, hi, list(default))


def FLOAT(lo, hi, default):
    return ('float', lo, hi, default)


def INT(lo, hi, default):
    return ('int', lo, hi, default)


def TOGGLE(default=0):
    return ('int', 0, 1, default)


def ENUM(tokens, default):
    return ('enum', tuple(tokens), None, default)


PLATONIC = {'tetrahedron': 0, 'cube': 1, 'octahedron': 2, 'icosahedron': 3, 'dodecahedron': 4,
            'soccerball': 5}
AXIS_MENU = ('0', '1', '2', '3')

# cost rules (see project_points): ('fixed', n) | ('params', key...) | ('grid1', u, v) |
# ('icosphere', key) | ('scale', factor) | ('scale_param', key, add, mul) | ('product',) |
# ('bevel',) | ('polywire',) | ('resample',)
CATALOG = {
    # ---- generators -------------------------------------------------------------------
    'torus': {'op': 'torus', 'inputs': 0, 'cost': ('params', 'rows', 'cols'),
              'params': {'radius': ('v2', .005, 20, [1., .5]), 'center': V3([0., 0., 0.]),
                         'rows': INT(3, 64, 12), 'cols': INT(3, 64, 24)},
              'controls': [('type', 'menu', 'poly'), ('surftype', 'menu', 'quads'), ('orient', 'menu', 'y'),
                           ('rad', 'tuple', P('radius')), ('t', 'tuple', P('center')),
                           ('rows', 'scalar', P('rows')), ('cols', 'scalar', P('cols'))]},
    'circle': {'op': 'circle', 'inputs': 0, 'cost': ('params', 'divisions'),
               'params': {'radius': ('v2', .005, 50, [1., 1.]), 'center': V3([0., 0., 0.]),
                          'divisions': INT(3, 512, 12), 'orient': ENUM(('xy', 'yz', 'zx'), 'zx')},
               'controls': [('type', 'menu', 'poly'), ('orient', 'menu', P('orient')), ('arc', 'menu', 'closed'),
                            ('rad', 'tuple', P('radius')), ('t', 'tuple', P('center')),
                            ('divs', 'scalar', P('divisions'))]},
    'line': {'op': 'line', 'inputs': 0, 'cost': ('params', 'points'), 'nonzero': ('dir',),
             'params': {'origin': V3([0., 0., 0.]), 'dir': ('v3', -1, 1, [0., 1., 0.]),
                        'length': FLOAT(.01, 100, 1.), 'points': INT(2, 1024, 2)},
             'controls': [('type', 'menu', 'poly'), ('origin', 'tuple', P('origin')), ('dir', 'tuple', P('dir')),
                          ('dist', 'scalar', P('length')), ('points', 'scalar', P('points'))]},
    'platonic': {'op': 'platonic', 'inputs': 0, 'cost': ('fixed', 64),
                 'params': {'solid': ENUM(sorted(PLATONIC), 'cube'), 'radius': FLOAT(.005, 20, 1.),
                            'center': V3([0., 0., 0.])},
                 'controls': [('type', 'scalar', P('solid', PLATONIC)), ('radius', 'scalar', P('radius')),
                              ('t', 'tuple', P('center'))]},
    # ---- deformers and attribute edits (point count unchanged) --------------------------
    'bend': {'op': 'bend', 'inputs': 1, 'cost': ('scale', 1), 'nonzero': ('capture_dir',),
             'params': {'angle': FLOAT(-360, 360, 0.), 'twist': FLOAT(-360, 360, 0.), 'taper': FLOAT(0, 10, 1.),
                        'capture_origin': V3([0., 0., 0.]), 'capture_dir': ('v3', -1, 1, [0., 0., 1.]),
                        'capture_length': FLOAT(.01, 100, 1.)},
             'controls': [('group', 'text', ''), ('bend', 'scalar', P('angle')), ('twist', 'scalar', P('twist')),
                          ('taper', 'scalar', P('taper')), ('origin', 'tuple', P('capture_origin')),
                          ('dir', 'tuple', P('capture_dir')), ('length', 'scalar', P('capture_length'))]},
    'twist': {'op': 'twist', 'inputs': 1, 'cost': ('scale', 1),
              'params': {'operation': ENUM(('twist', 'bend', 'shear', 'taper', 'ltaper', 'squash'), 'twist'),
                         'axis': ENUM(('x', 'y', 'z'), 'y'), 'strength': FLOAT(-720, 720, 1.),
                         'pivot': V3([0., 0., 0.])},
              'controls': [('group', 'text', ''), ('op', 'menu', P('operation')), ('paxis', 'menu', P('axis')),
                           ('strength', 'scalar', P('strength')), ('p', 'tuple', P('pivot'))]},
    'smooth': {'op': 'smooth::2.0', 'inputs': 1, 'cost': ('scale', 1),
               'params': {'strength': FLOAT(0, 100, 10.), 'filter_quality': INT(1, 5, 2),
                          'method': ENUM(('uniform', 'scaledominant', 'curvaturedominant'), 'uniform')},
               'controls': [('group', 'text', ''), ('method', 'menu', P('method')),
                            ('strength', 'scalar', P('strength')), ('filterquality', 'scalar', P('filter_quality'))]},
    'mountain': {'op': 'mountain::2.0', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'height': FLOAT(-10, 10, 1.), 'element_size': FLOAT(.01, 100, 1.),
                            'offset': V3([0., 0., 0.], -100, 100)},
                 'controls': [('group', 'text', ''), ('height', 'scalar', P('height')),
                              ('elementsize', 'scalar', P('element_size')), ('offset', 'tuple', P('offset'))]},
    'peak': {'op': 'peak', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'distance': FLOAT(-10, 10, 0.)},
             'controls': [('group', 'text', ''), ('dist', 'scalar', P('distance'))]},
    'uvtransform': {'op': 'uvtransform::2.0', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'translate': V3([0., 0., 0.], -10, 10), 'rotate': V3([0., 0., 0.], -360, 360),
                               'scale': V3([1., 1., 1.], .01, 100)},
                    'controls': [('group', 'text', ''), ('uvattrib', 'text', 'uv'), ('t', 'tuple', P('translate')),
                                 ('r', 'tuple', P('rotate')), ('s', 'tuple', P('scale'))]},
    'uvflatten': {'op': 'uvflatten::3.0', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'method': ENUM(('scp', 'abf'), 'scp')},
                  'controls': [('group', 'text', ''), ('uvattrib', 'text', 'uv'), ('method', 'menu', P('method'))]},
    'uvlayout': {'op': 'uvlayout::3.0', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'padding': INT(0, 64, 1), 'rotations': ENUM(('none', 'PI', 'PI2', 'PI4', 'PI8'), 'PI2')},
                 'controls': [('group', 'text', ''), ('uvattrib', 'text', 'uv'), ('padding', 'scalar', P('padding')),
                              ('rotstep', 'menu', P('rotations'))]},
    'attribnoise': {'op': 'attribnoise', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'attribute': ENUM(('Cd', 'P'), 'Cd'), 'amplitude': FLOAT(0, 10, 1.),
                               'element_size': FLOAT(.01, 100, 1.), 'offset': V3([0., 0., 0.], -100, 100)},
                    'controls': [('group', 'text', ''), ('attribs', 'text', P('attribute')),
                                 ('signature', 'menu', 'dim3'), ('mode', 'menu', 'add'),
                                 ('amp3', 'tuple', [P('amplitude'), P('amplitude'), P('amplitude')]),
                                 ('elementsize', 'scalar', P('element_size')), ('offset', 'tuple', P('offset'))]},
    'matchsize': {'op': 'matchsize', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'center': V3([0., 0., 0.]),
                             'justify_y': ENUM(('none', 'min', 'center', 'max'), 'center'),
                             'scale_to_size': TOGGLE(0), 'size': V3([1., 1., 1.], .005, 100)},
                  'controls': [('dotranslate', 'scalar', 1), ('t', 'tuple', P('center')),
                               ('justify_x', 'menu', 'center'), ('justify_y', 'menu', P('justify_y')),
                               ('justify_z', 'menu', 'center'), ('doscale', 'scalar', P('scale_to_size')),
                               ('size', 'tuple', P('size')), ('uniformscale', 'scalar', 1)]},
    'null': {'op': 'null', 'inputs': 1, 'cost': ('scale', 1), 'params': {}, 'controls': []},
    # ---- topology ------------------------------------------------------------------------
    'polybevel': {'op': 'polybevel::2.0', 'inputs': 1, 'cost': ('bevel',),
                  'params': {'offset': FLOAT(0, 5, .05), 'divisions': INT(1, 6, 2),
                             'shape': ENUM(('solid', 'crease', 'chamfer', 'round'), 'round')},
                  'controls': [('group', 'text', ''), ('grouptype', 'menu', 'edges'),
                               ('offset', 'scalar', P('offset')), ('divisions', 'scalar', P('divisions')),
                               ('filletshape', 'menu', P('shape'))]},
    'fuse': {'op': 'fuse::2.0', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'distance': FLOAT(0, 10, .001)},
             'controls': [('querygroup', 'text', ''), ('snaptype', 'menu', 'distancesnap'),
                          ('tol3d', 'scalar', P('distance')), ('consolidatesnappedpoints', 'scalar', 1)]},
    'clean': {'op': 'clean', 'inputs': 1, 'cost': ('scale', 1),
              'params': {'fuse_points': TOGGLE(0), 'delete_unused_points': TOGGLE(1)},
              'controls': [('fusepts', 'scalar', P('fuse_points')),
                           ('delunusedpts', 'scalar', P('delete_unused_points'))]},
    'reverse': {'op': 'reverse', 'inputs': 1, 'cost': ('scale', 1), 'params': {},
                'controls': [('group', 'text', ''), ('vtxsort', 'menu', 'reverse')]},
    'facet': {'op': 'facet', 'inputs': 1, 'cost': ('scale_param', 'unique_points', 1, 7),
              'params': {'unique_points': TOGGLE(0), 'post_normals': TOGGLE(0)},
              'controls': [('group', 'text', ''), ('unique', 'scalar', P('unique_points')),
                           ('postnml', 'scalar', P('post_normals'))]},
    'triangulate': {'op': 'divide', 'inputs': 1, 'cost': ('scale', 1), 'params': {},
                    'controls': [('group', 'text', ''), ('convex', 'scalar', 1), ('usemaxsides', 'scalar', 1),
                                 ('numsides', 'scalar', 3), ('smooth', 'scalar', 0), ('brick', 'scalar', 0),
                                 ('dual', 'scalar', 0)]},
    'polyreduce': {'op': 'polyreduce::2.0', 'inputs': 1, 'cost': ('scale', 1),
                   'params': {'percentage': FLOAT(1, 100, 50.)},
                   'controls': [('group', 'text', ''), ('target', 'menu', 'poly_percent'),
                                ('percentage', 'scalar', P('percentage'))]},
    'polyfill': {'op': 'polyfill', 'inputs': 1, 'cost': ('scale', 2),
                 'params': {'mode': ENUM(('none', 'tris', 'trifan', 'quadfan', 'quads'), 'quadfan')},
                 'controls': [('group', 'text', ''), ('fillmode', 'menu', P('mode')), ('subdivtoggle', 'scalar', 0)]},
    'clip': {'op': 'clip', 'inputs': 1, 'cost': ('scale', 2), 'nonzero': ('dir',),
             'params': {'keep': ENUM(('above', 'below', 'both'), 'above'), 'origin': V3([0., 0., 0.]),
                        'dir': ('v3', -1, 1, [0., 1., 0.]), 'distance': FLOAT(-50, 50, 0.)},
             'controls': [('group', 'text', ''), ('clipop', 'menu', P('keep')), ('origin', 'tuple', P('origin')),
                          ('dir', 'tuple', P('dir')), ('dist', 'scalar', P('distance'))]},
    'revolve': {'op': 'revolve', 'inputs': 1, 'cost': ('scale_param', 'divisions', 1, 1), 'nonzero': ('dir',),
                'params': {'origin': V3([0., 0., 0.]), 'dir': ('v3', -1, 1, [0., 1., 0.]),
                           'divisions': INT(3, 128, 12), 'sweep': FLOAT(1, 360, 360.),
                           'arc': ENUM(('closed', 'openarc'), 'closed')},
                'controls': [('group', 'text', ''), ('surftype', 'menu', 'quads'), ('origin', 'tuple', P('origin')),
                             ('dir', 'tuple', P('dir')), ('polys', 'scalar', 1), ('type', 'menu', P('arc')),
                             ('angle', 'tuple', [0., P('sweep')]), ('divs', 'scalar', P('divisions')),
                             ('cap', 'scalar', 0)]},
    'polywire': {'op': 'polywire', 'inputs': 1, 'cost': ('polywire',),
                 'params': {'radius': FLOAT(.0005, 5, .1), 'sides': INT(3, 16, 4), 'segments': INT(1, 8, 1)},
                 'controls': [('group', 'text', ''), ('radius', 'scalar', P('radius')), ('div', 'scalar', P('sides')),
                              ('segs', 'scalar', P('segments'))]},
    'edgecusp': {'op': 'edgecusp', 'inputs': 1, 'cost': ('scale', 8), 'params': {},
                 'controls': [('group', 'text', ''), ('updatenorms', 'scalar', 1)]},
    'resample': {'op': 'resample', 'inputs': 1, 'cost': ('resample',),
                 'params': {'segment_length': FLOAT(.001, 100, .1), 'max_segments': INT(1, 256, 8)},
                 'controls': [('group', 'text', ''), ('dolength', 'scalar', 1),
                              ('length', 'scalar', P('segment_length')), ('dosegs', 'scalar', 1),
                              ('segs', 'scalar', P('max_segments'))]},
    'scatter': {'op': 'scatter::2.0', 'inputs': 1, 'cost': ('params', 'count'),
                'params': {'count': INT(1, 4096, 100), 'seed': INT(0, 9999, 0), 'relax': TOGGLE(1)},
                'controls': [('group', 'text', ''), ('generateby', 'menu', 'bydensity'), ('forcetotal', 'scalar', 1),
                             ('npts', 'scalar', P('count')), ('seed', 'scalar', P('seed', float)),
                             ('relaxpoints', 'scalar', P('relax'))]},
    # ---- two inputs ----------------------------------------------------------------------
    'boolean': {'op': 'boolean::2.0', 'inputs': 2, 'cost': ('scale', 3),
                'params': {'operation': ENUM(('union', 'intersect', 'subtract'), 'union')},
                'controls': [('agroup', 'text', ''), ('bgroup', 'text', ''), ('asurface', 'menu', 'solid'),
                             ('bsurface', 'menu', 'solid'), ('booleanop', 'menu', P('operation')),
                             ('subtractchoices', 'menu', 'aminusb')]},
    'copytopoints': {'op': 'copytopoints', 'inputs': 2, 'cost': ('product',),
                     'params': {'pack': TOGGLE(0)},
                     'controls': [('sourcegroup', 'text', ''), ('targetgroup', 'text', ''),
                                  ('pack', 'scalar', P('pack')), ('transform', 'scalar', 1)]},
    # ---- SideFX Labs for Houdini 17.5 (Game Development Toolset 1.232) ------------------------
    'labs_axis_align': {'op': 'gamedev::sop_axis_align', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                        'params': {'x': ENUM(AXIS_MENU, '1'), 'y': ENUM(AXIS_MENU, '0'), 'z': ENUM(AXIS_MENU, '1'),
                                   'unit_size': TOGGLE(0)},
                        'controls': [('x', 'menu', P('x')), ('y', 'menu', P('y')), ('z', 'menu', P('z')),
                                     ('bUnitSize', 'scalar', P('unit_size'))]},
    'labs_disc': {'op': 'gamedev::sop_disc_generator', 'inputs': 0, 'cost': ('grid1', 'u_segments', 'v_segments'),
                  'labs': True,
                  'params': {'inner_radius': FLOAT(0, 50, 0.), 'outer_radius': FLOAT(.01, 50, 1.),
                             'arc_end': FLOAT(1, 360, 360.), 'u_segments': INT(3, 128, 16),
                             'v_segments': INT(1, 64, 8)},
                  'controls': [('innerradius', 'scalar', P('inner_radius')),
                               ('outerradius', 'scalar', P('outer_radius')),
                               ('arcstart', 'scalar', 0.), ('arcend', 'scalar', P('arc_end')),
                               ('usegments', 'scalar', P('u_segments')), ('vsegments', 'scalar', P('v_segments')),
                               ('addnoise', 'scalar', 0), ('addcolour', 'scalar', 0)]},
    'labs_sphere': {'op': 'gamedev::sphere_generator', 'inputs': 0, 'cost': ('icosphere', 'subdivisions'),
                    'labs': True,
                    'params': {'subdivisions': INT(0, 5, 3), 'scale': FLOAT(.005, 20, 1.)},
                    'controls': [('subdivisions', 'scalar', P('subdivisions')),
                                 ('uniformscale', 'scalar', P('scale')),
                                 ('cutsphere', 'scalar', 0), ('addcolour', 'scalar', 0)]},
    'labs_thicken': {'op': 'gamedev::sop_thicken', 'inputs': 1, 'cost': ('scale', 3), 'labs': True,
                     'params': {'depth': FLOAT(-5, 5, .1), 'both_directions': TOGGLE(0)},
                     'controls': [('depth', 'scalar', P('depth')),
                                  ('both_directions', 'scalar', P('both_directions')), ('reduce_back', 'scalar', 0)]},
    'labs_symmetrize': {'op': 'gamedev::sop_symmetrize', 'inputs': 1, 'cost': ('scale', 2), 'labs': True,
                        'nonzero': ('dir',),
                        'params': {'dir': ('v3', -1, 1, [1., 0., 0.]), 'origin': V3([0., 0., 0.])},
                        'controls': [('group', 'text', ''), ('dir2', 'tuple', P('dir')),
                                     ('origin2', 'tuple', P('origin'))]},
    'labs_soften_normals': {'op': 'gamedev::sop_soften_normals', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                            'params': {'cusp_angle': FLOAT(0, 180, 180.)},
                            'controls': [('cuspangle', 'scalar', P('cusp_angle')), ('harden_uv_seams', 'scalar', 0)]},
    'labs_quadrangulate': {'op': 'gamedev::sop_quadrangulate::2.0', 'inputs': 1, 'cost': ('scale', 1),
                           'labs': True, 'params': {'normal_angle': FLOAT(0, 180, 35.)},
                           'controls': [('normal_angle', 'scalar', P('normal_angle'))]},
    'labs_delete_small_parts': {'op': 'gamedev::sop_delete_small_parts', 'inputs': 1, 'cost': ('scale', 1),
                                'labs': True,
                                'params': {'mode': ENUM(('perimeter', 'area'), 'perimeter'),
                                           'threshold': FLOAT(0, 1000, .1)},
                                'controls': [('mode', 'menu', P('mode')), ('threshold', 'scalar', P('threshold')),
                                             ('bKeeplargest', 'scalar', 0), ('negate', 'scalar', 0)]},
    'labs_dissolve_flat_edges': {'op': 'gamedev::sop_dissolve_flat_edges', 'inputs': 1, 'cost': ('scale', 1),
                                 'labs': True, 'params': {'max_angle': FLOAT(0, 90, 0.)},
                                 'controls': [('maxedgeangle', 'scalar', P('max_angle'))]},
    'labs_edge_color': {'op': 'gamedev::sop_edge_color', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                        'params': {'color': ('v3', 0, 1, [1., 1., 1.])},
                        'controls': [('color', 'tuple', P('color'))]},
    'labs_uv_unitize': {'op': 'gamedev::sop_uv_unitize', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                        'params': {}, 'controls': [('group', 'text', '')]},
    'labs_calculate_slope': {'op': 'gamedev::sop_calculate_slope', 'inputs': 1, 'cost': ('scale', 1),
                             'labs': True, 'params': {},
                             'controls': [('vUp', 'tuple', [0., 1., 0.]), ('bSlopeCd', 'scalar', 1)]},
}

GENERATORS = tuple(sorted(k for k, v in CATALOG.items() if v['inputs'] == 0))
LABS_KINDS = tuple(sorted(k for k, v in CATALOG.items() if v.get('labs')))


def resolve(value, params):
    if is_ref(value):
        _, key, table = value
        if table is None:
            return params[key]
        return table(params[key]) if callable(table) else table[params[key]]
    if isinstance(value, list):
        return [resolve(v, params) for v in value]
    return value


def controls(kind, params):
    return [(name, mode, resolve(value, params)) for name, mode, value in CATALOG[kind]['controls']]


def check_params(kind, params):
    for key in CATALOG[kind].get('nonzero', ()):
        if sum(c * c for c in params[key]) < 1e-6:
            raise ValueError('Direction must be nonzero: ' + kind + '/' + key)
    if kind == 'labs_disc' and params['inner_radius'] >= params['outer_radius']:
        raise ValueError('Disc inner radius must be below outer radius')


def project_points(kind, params, inputs):
    """Conservative projected point count; inputs maps slot -> projected points of the source."""
    rule = CATALOG[kind]['cost']
    name = rule[0]
    total = sum(inputs.values())
    if name == 'fixed':
        return rule[1]
    if name == 'params':
        result = 1
        for key in rule[1:]:
            result *= params[key]
        return result
    if name == 'grid1':
        return (params[rule[1]] + 1) * (params[rule[2]] + 1)
    if name == 'icosphere':
        return 10 * 4 ** params[rule[1]] + 2
    if name == 'scale':
        return total * rule[1]
    if name == 'scale_param':
        return total * (rule[2] + rule[3] * params[rule[1]])
    if name == 'product':
        return inputs[0] * inputs[1]
    if name == 'bevel':
        divisions = params['divisions']
        return total * 2 * (divisions + 1) * (divisions + 2)
    if name == 'polywire':
        # Each edge becomes sides x (segments + 1) points; polygon meshes have <= 4 edges per point.
        return total * 4 * params['sides'] * (params['segments'] + 1)
    if name == 'resample':
        # Length resampling is capped at max_segments per edge; polygon meshes have <= 4 edges per point.
        return total * 4 * params['max_segments']
    raise ValueError('Unknown cost rule')
