"""Curated catalog of standard Houdini Core 17.5 SOPs and selected SideFX Labs 17.5 SOPs.

Every entry is data: a bounded literal request vocabulary, the pinned operator name, the
Houdini 17.5.460 controls those literals set, and a conservative projected point rule.
Parameter names, menu tokens and operator versions were read from Houdini 17.5.460 itself
(hou.NodeType.parmTemplates(), no scene).  Python 2.7 and 3 compatible, no Houdini imports.

Spec tuples follow schema.PARAMS: (kind, lo, hi, default) where kind is 'int', 'float' or
'vN'.  The extra kind 'enum' is ('enum', tokens, None, default): one exact string token.
"""
import decimal
import math
import re

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)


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


# Named groups: only group_* nodes create them.  A group is named group_name when the request gives one,
# else its maker's validated node id.  A consumer's 'group' parameter is '' (whole input) or the id of an
# upstream group_* node; validation then swaps that id for the group's Houdini name.
GROUP_MAKERS = ('group_box', 'group_normal', 'group_combine', 'group_every', 'group_expression', 'group_rename', 'ray', 'part_group')
GROUP_NAME_PATTERN = r'^$|^[A-Za-z_][A-Za-z0-9_]{0,47}$'
GROUP_NAME = ('text', 48, GROUP_NAME_PATTERN, '')


def GROUPREF(required=False):
    return ('groupref', GROUP_MAKERS, 'required' if required else 'optional', '')


NODE_ID = P('@id')
# The group a group_* node makes: its group_name, else its node id.
GROUP_ID = P('@group')

# Literal text for the Font SOP.  Houdini expands $variables, `backticks` and \escapes in string
# parameters, so the vocabulary excludes those characters entirely.
def VEX_WRANGLE(inputs):
    """Attribute Wrangle with user-approved VEX; max_points is the declared point budget checked after cook."""
    return {'op': 'attribwrangle', 'inputs': inputs, 'cost': ('declared', 'max_points'),
            'params': {'code': ('vex', 4000, None, ''), 'run_over': ENUM(('point', 'primitive', 'vertex', 'detail'), 'point'),
                       'max_points': INT(1, 20000, 5000)},
            'controls': [('group', 'text', ''), ('class', 'menu', P('run_over')), ('snippet', 'text', P('code')),
                         ('exportlist', 'text', '*'), ('vex_cwdpath', 'text', '.')]}


TEXT_PATTERN = r'^[A-Za-z0-9 .,!?:;()+=*/_-]{1,32}$'
# keep_names / keep_groups: 1 to 16 plain identifiers separated by single spaces (no wildcards, no expressions).
NAMES_PATTERN = r'^[A-Za-z_][A-Za-z0-9_]{0,47}( [A-Za-z_][A-Za-z0-9_]{0,47}){0,15}$'
SELECT_KINDS = ('keep_names', 'keep_groups')


def _name_pattern(value):
    return ' '.join('@name=%s' % n for n in value.split(' '))


def SELECT(group):
    """Blast that keeps (or deletes) primitives by name value or by primitive group of the input; declared max_points."""
    return {'op': 'blast', 'inputs': 1, 'cost': ('declared', 'max_points'),
            'params': {'names': ('text', 800, NAMES_PATTERN, 'piece'), 'keep_selected': TOGGLE(1), 'max_points': INT(1, 20000, 5000)},
            'controls': [('group', 'text', P('names', group)), ('grouptype', 'menu', 'prims'),
                         ('negate', 'scalar', P('keep_selected')), ('removegrp', 'scalar', 0)]}


def TEXT(default):
    return ('text', 32, TEXT_PATTERN, default)


def pad4(vector):
    """Houdini float4 controls whose fourth component the request never sets."""
    return list(vector) + [0.]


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
               'params': {'strength': FLOAT(0, 100, 10.), 'filter_quality': INT(1, 5, 2), 'group': GROUPREF(),
                          'method': ENUM(('uniform', 'scaledominant', 'curvaturedominant'), 'uniform')},
               'controls': [('group', 'text', P('group')), ('method', 'menu', P('method')),
                            ('strength', 'scalar', P('strength')), ('filterquality', 'scalar', P('filter_quality'))]},
    'mountain': {'op': 'mountain::2.0', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'height': FLOAT(-10, 10, 1.), 'element_size': FLOAT(.01, 100, 1.),
                            'offset': V3([0., 0., 0.], -100, 100), 'group': GROUPREF()},
                 'controls': [('group', 'text', P('group')), ('height', 'scalar', P('height')),
                              ('elementsize', 'scalar', P('element_size')), ('offset', 'tuple', P('offset'))]},
    'peak': {'op': 'peak', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'distance': FLOAT(-10, 10, 0.), 'group': GROUPREF()},
             'controls': [('group', 'text', P('group')), ('dist', 'scalar', P('distance'))]},
    'uvtransform': {'op': 'uvtransform::2.0', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'translate': V3([0., 0., 0.], -10, 10), 'rotate': V3([0., 0., 0.], -360, 360),
                               'scale': V3([1., 1., 1.], .01, 100), 'group': GROUPREF()},
                    'controls': [('group', 'text', P('group')), ('uvattrib', 'text', 'uv'), ('t', 'tuple', P('translate')),
                                 ('r', 'tuple', P('rotate')), ('s', 'tuple', P('scale'))]},
    'uvflatten': {'op': 'uvflatten::3.0', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'method': ENUM(('scp', 'abf'), 'scp'), 'group': GROUPREF(),
                             'seams': ('groupref', ('uv_autoseam',), 'optional', '')},
                  'controls': [('group', 'text', P('group')), ('uvattrib', 'text', 'uv'), ('method', 'menu', P('method')),
                               ('seamgroup', 'text', P('seams'))]},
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
    # PolyReduce 2.0 never adds points, so every target keeps the input's point count as the bound.
    'polyreduce': {'op': 'polyreduce::2.0', 'inputs': 1, 'cost': ('scale', 1),
                   'params': {'target': ENUM(('poly_percent', 'pt_percent', 'poly_count', 'pt_count'), 'poly_percent'),
                              'percentage': FLOAT(1, 100, 50.), 'count': INT(4, 20000, 1000),
                              'keep_reducing': TOGGLE(0), 'tolerance': FLOAT(0, 1, 1e-05),
                              'original_points': TOGGLE(0), 'preserve_quads': TOGGLE(0),
                              'equalize_lengths': FLOAT(0, 1, 1e-10),
                              'boundary_weight': FLOAT(.1, 100, 1.), 'seam_weight': FLOAT(.1, 100, 1.),
                              'seam_attributes': ENUM(('all', 'uv'), 'all')},
                   'controls': [('group', 'text', ''), ('target', 'menu', P('target')),
                                ('percentage', 'scalar', P('percentage')), ('finalcount', 'scalar', P('count')),
                                ('reducepassedtarget', 'scalar', P('keep_reducing')),
                                ('qualitytolerance', 'scalar', P('tolerance')),
                                ('originalpoints', 'scalar', P('original_points')),
                                ('preservequads', 'scalar', P('preserve_quads')),
                                ('equalizelengths', 'scalar', P('equalize_lengths')),
                                ('boundaryweight', 'scalar', P('boundary_weight')),
                                ('vattribseamweight', 'scalar', P('seam_weight')),
                                ('seamattribs', 'text', P('seam_attributes', {'all': '* ^N', 'uv': 'uv'})),
                                ('hardfeaturepoints', 'text', ''), ('hardfeatureedges', 'text', ''),
                                ('softfeaturepoints', 'text', ''), ('softfeatureedges', 'text', ''),
                                ('useretainattrib', 'scalar', 0)]},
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

# ---- second batch: named groups, sweeps, projection, fracture, randomness, test geometry ----
TEST_SHAPE = {'t': V3([0., 0., 0.]), 'scale': FLOAT(.01, 20, 1.)}
CATALOG.update({
    'group_box': {'op': 'groupcreate', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'group_name': GROUP_NAME, 'element': ENUM(('primitive', 'point'), 'primitive'), 'center': V3([0., 0., 0.]),
                             'size': V3([1., 1., 1.], .001, 100), 'partial': TOGGLE(1)},
                  'controls': [('groupname', 'text', GROUP_ID), ('grouptype', 'menu', P('element')),
                               ('mergeop', 'menu', 'replace'), ('groupbase', 'scalar', 0),
                               ('groupbounding', 'scalar', 1), ('boundtype', 'menu', 'usebbox'),
                               ('size', 'tuple', P('size')), ('t', 'tuple', P('center')),
                               ('includenotwhollycontained', 'scalar', P('partial')),
                               ('groupnormal', 'scalar', 0), ('groupedges', 'scalar', 0)]},
    'group_normal': {'op': 'groupcreate', 'inputs': 1, 'cost': ('scale', 1), 'nonzero': ('dir',),
                     'params': {'group_name': GROUP_NAME, 'dir': ('v3', -1, 1, [0., 1., 0.]), 'angle': FLOAT(0, 180, 30.)},
                     'controls': [('groupname', 'text', GROUP_ID), ('grouptype', 'menu', 'primitive'),
                                  ('mergeop', 'menu', 'replace'), ('groupbase', 'scalar', 0),
                                  ('groupbounding', 'scalar', 0), ('groupnormal', 'scalar', 1),
                                  ('dir', 'tuple', P('dir')), ('angle', 'scalar', P('angle')),
                                  ('groupedges', 'scalar', 0)]},
    'keep_names': SELECT(_name_pattern),
    'keep_groups': SELECT(lambda value: value),
    'blast': {'op': 'blast', 'inputs': 1, 'cost': ('scale', 1),
              'params': {'group': GROUPREF(required=True), 'keep_selected': TOGGLE(0)},
              'controls': [('group', 'text', P('group')), ('grouptype', 'menu', 'guess'),
                           ('negate', 'scalar', P('keep_selected')), ('removegrp', 'scalar', 0)]},
    'extrude_faces': {'op': 'polyextrude::2.0', 'inputs': 1, 'cost': ('scale_param', 'divisions', 2, 1),
                      'params': {'group': GROUPREF(required=True), 'distance': FLOAT(-10, 10, .25),
                                 'inset': FLOAT(0, 5, 0.), 'divisions': INT(1, 8, 1),
                                 'mode': ENUM(('components', 'elements'), 'components')},
                      'controls': [('group', 'text', P('group')), ('splittype', 'menu', P('mode')),
                                   ('extrusionmode', 'menu', 'primnormal'), ('dist', 'scalar', P('distance')),
                                   ('inset', 'scalar', P('inset')), ('divs', 'scalar', P('divisions')),
                                   ('outputfront', 'scalar', 1), ('outputback', 'scalar', 0),
                                   ('outputside', 'scalar', 1)]},
    'sweep': {'op': 'sweep', 'inputs': 2, 'cost': ('product',),
              'params': {'scale': FLOAT(.01, 100, 1.), 'twist': FLOAT(-3600, 3600, 0.), 'roll': FLOAT(-360, 360, 0.),
                         'skin': ENUM(('off', 'on', 'auto'), 'auto')},
              'controls': [('xgrp', 'text', ''), ('pathgrp', 'text', ''), ('refgrp', 'text', ''),
                           ('cycle', 'menu', 'all'), ('scale', 'scalar', P('scale')), ('twist', 'scalar', P('twist')),
                           ('roll', 'scalar', P('roll')), ('skin', 'menu', P('skin')), ('polyout', 'scalar', 1),
                           ('newg', 'scalar', 0)]},
    'skin': {'op': 'skin', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'close': ENUM(('nonewv', 'wv'), 'nonewv')},
             'controls': [('uprims', 'text', ''), ('surftype', 'menu', 'quads'), ('closev', 'menu', P('close')),
                          ('skinops', 'menu', 'all'), ('polys', 'scalar', 1)]},
    # Ray SOP on input-0 points against the input-1 surface.  max_distance 0 means no limit; hit_group 1 makes the
    # group of points that hit (named group_name, else the node id) so later nodes can refer to this node.
    'ray': {'op': 'ray', 'inputs': 2, 'cost': ('first', 1),
            'params': {'method': ENUM(('minimum', 'project'), 'minimum'), 'dir': ('v3', -1, 1, [0., -1., 0.]),
                       'dir_from': ENUM(('vector', 'normal'), 'vector'), 'lift': FLOAT(-10, 10, 0.),
                       'scale': FLOAT(0, 1, 1.), 'bias': FLOAT(0, 10, 0.), 'max_distance': FLOAT(0, 100, 0.),
                       'reverse_rays': TOGGLE(0), 'group': GROUPREF(), 'put_distance': TOGGLE(0),
                       'put_normal': TOGGLE(0), 'put_hit_prim': TOGGLE(0), 'put_hit_uv': TOGGLE(0),
                       'hit_group': TOGGLE(0), 'group_name': GROUP_NAME},
            'controls': [('group', 'text', P('group')), ('entity', 'menu', 'point'), ('collision', 'text', ''),
                         ('method', 'menu', P('method')), ('dirmethod', 'menu', P('dir_from')), ('dir', 'tuple', P('dir')),
                         ('reverserays', 'scalar', P('reverse_rays')), ('dotrans', 'scalar', 1), ('lift', 'scalar', P('lift')),
                         ('bias', 'scalar', P('bias')), ('scale', 'scalar', P('scale')),
                         ('maxraydistcheck', 'scalar', P('max_distance', lambda d: int(d > 0))),
                         ('maxraydist', 'scalar', P('max_distance')), ('putdist', 'scalar', P('put_distance')),
                         ('putnml', 'scalar', P('put_normal')), ('useprimnumattrib', 'scalar', P('put_hit_prim')),
                         ('primnumattrib', 'text', 'hitprim'), ('useprimuvwattrib', 'scalar', P('put_hit_uv')),
                         ('primuvwattrib', 'text', 'hitprimuv'), ('getptattribs', 'scalar', 0),
                         ('newgrp', 'scalar', P('hit_group')), ('hitgrp', 'text', GROUP_ID)]},
    'voronoifracture': {'op': 'voronoifracture::2.0', 'inputs': 2, 'cost': ('voronoi',),
                        'params': {'inside_faces': TOGGLE(1)},
                        'controls': [('group', 'text', ''), ('createinteriorsurfaces', 'scalar', P('inside_faces')),
                                     ('outputpieceattrib', 'scalar', 1), ('pieceattrib', 'text', 'name')]},
    'attribrandomize': {'op': 'attribrandomize', 'inputs': 1, 'cost': ('scale', 1),
                        'params': {'min': ('v3', 0, 1, [0., 0., 0.]), 'max': ('v3', 0, 1, [1., 1., 1.]),
                                   'seed': INT(0, 9999, 0)},
                        'controls': [('group', 'text', ''), ('class', 'menu', 'point'), ('name', 'text', 'Cd'),
                                     ('operation', 'text', 'set'), ('distribution', 'text', 'uniform'),
                                     ('dimensions', 'scalar', 3),
                                     ('min', 'tuple', P('min', pad4)), ('max', 'tuple', P('max', pad4)),
                                     ('seed', 'scalar', P('seed', float))]},
    'pointjitter': {'op': 'pointjitter', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'scale': FLOAT(0, 10, .1), 'axis_scale': ('v3', 0, 1, [1., 1., 1.]),
                               'seed': INT(0, 9999, 1)},
                    'controls': [('group', 'text', ''), ('scale', 'scalar', P('scale')),
                                 ('axisscale', 'tuple', P('axis_scale')), ('seed', 'scalar', P('seed', float))]},
    'sort': {'op': 'sort', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'points': ENUM(('none', 'byx', 'byy', 'byz', 'rev', 'seed'), 'none'),
                        'prims': ENUM(('none', 'byx', 'byy', 'byz', 'rev', 'seed'), 'none'),
                        'seed': INT(0, 9999, 0)},
             'controls': [('ptsort', 'menu', P('points')), ('pointseed', 'scalar', P('seed')),
                          ('primsort', 'menu', P('prims')), ('primseed', 'scalar', P('seed'))]},
    'measure': {'op': 'measure::2.0', 'inputs': 1, 'cost': ('scale', 1),
                'params': {'measure': ENUM(('perimeter', 'area'), 'area')},
                'controls': [('group', 'text', ''), ('grouptype', 'menu', 'prims'),
                             ('measure', 'menu', P('measure'))]},
    'connectivity': {'op': 'connectivity', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'by': ENUM(('point', 'prim'), 'prim')},
                     'controls': [('connecttype', 'menu', P('by')), ('attribname', 'text', 'class')]},
})
# ---- third batch: OpenVDB signed distance fields, always converted back to polygons ----
# 'takes'/'yields' default to 'mesh'; schema.check_volume_flow keeps volumes between the two.
# The worker refuses a vdb_from_mesh whose input is more than VOXEL_LIMIT voxels across.
VOXEL_LIMIT = 100
SDF_VOLUME = {'takes': 'volume', 'yields': 'volume', 'cost': ('fixed', 1)}
CATALOG.update({
    'vdb_from_mesh': {'op': 'vdbfrompolygons', 'inputs': 1, 'takes': 'mesh', 'yields': 'volume', 'cost': ('fixed', 1),
                      'voxel_size': 'voxel_size',
                      'params': {'voxel_size': FLOAT(.01, 10, .1), 'band_voxels': INT(1, 6, 3),
                                 'fill_interior': TOGGLE(0)},
                      'controls': [('voxelsize', 'scalar', P('voxel_size')), ('group', 'text', ''),
                                   ('builddistance', 'scalar', 1), ('distancename', 'text', 'surface'),
                                   ('buildfog', 'scalar', 0), ('useworldspaceunits', 'scalar', 0),
                                   ('exteriorbandvoxels', 'scalar', P('band_voxels')),
                                   ('interiorbandvoxels', 'scalar', P('band_voxels')),
                                   ('fillinterior', 'scalar', P('fill_interior'))]},
    'vdb_smooth_sdf': dict(SDF_VOLUME, op='vdbsmoothsdf', inputs=1,
                           params={'operation': ENUM(('meanvalue', 'gaussian', 'medianvalue', 'meancurvature',
                                                      'laplacianflow'), 'meanvalue'),
                                   'radius': INT(1, 5, 1), 'iterations': INT(1, 10, 4)},
                           controls=[('group', 'text', ''), ('mask', 'scalar', 0), ('operation', 'text', P('operation')),
                                     ('radius', 'scalar', P('radius')), ('iterations', 'scalar', P('iterations')),
                                     ('useworldspaceunits', 'scalar', 0)]),
    'vdb_reshape_sdf': dict(SDF_VOLUME, op='vdbreshapesdf', inputs=1,
                            params={'operation': ENUM(('dilate', 'erode', 'open', 'close'), 'dilate'),
                                    'voxel_offset': FLOAT(0, 10, 1.)},
                            controls=[('group', 'text', ''), ('mask', 'scalar', 0),
                                      ('operation', 'text', P('operation')), ('useworldspaceunits', 'scalar', 0),
                                      ('voxeloffset', 'scalar', P('voxel_offset'))]),
    'vdb_combine': dict(SDF_VOLUME, op='vdbcombine', inputs=2,
                        params={'operation': ENUM(('sdfunion', 'sdfintersect', 'sdfdifference'), 'sdfunion')},
                        controls=[('agroup', 'text', ''), ('bgroup', 'text', ''), ('collation', 'text', 'pairs'),
                                  ('operation', 'menu', P('operation')), ('resample', 'menu', 'btoa')]),
    'vdb_smooth': dict(SDF_VOLUME, op='vdbsmooth', inputs=1,
                       params={'operation': ENUM(('mean', 'gauss', 'median'), 'mean'), 'radius': INT(1, 5, 1),
                               'iterations': INT(1, 10, 1)},
                       controls=[('group', 'text', ''), ('mask', 'scalar', 0), ('operation', 'text', P('operation')),
                                 ('worldunits', 'scalar', 0), ('radius', 'scalar', P('radius')),
                                 ('iterations', 'scalar', P('iterations'))]),
    'vdb_renormalize_sdf': dict(SDF_VOLUME, op='vdbrenormalizesdf', inputs=1,
                                params={'iterations': INT(1, 20, 4), 'accuracy': ENUM(('first', 'second', 'weno'), 'first')},
                                controls=[('group', 'text', ''), ('iterations', 'scalar', P('iterations')),
                                          ('accuracy', 'text', P('accuracy', {'first': 'upwind first', 'second': 'upwind second',
                                                                               'weno': 'hj weno'}))]),
    'vdb_activate_sdf': dict(SDF_VOLUME, op='vdbactivatesdf', inputs=1,
                             params={'half_width': INT(1, 10, 3)},
                             controls=[('group', 'text', ''), ('useworldspaceunits', 'scalar', 0),
                                       ('halfwidth', 'scalar', P('half_width'))]),
    # Only coarser voxels: a finer resample could exceed the voxel limit checked at vdb_from_mesh.
    'vdb_coarsen': dict(SDF_VOLUME, op='vdbresample', inputs=1,
                        params={'voxel_scale': FLOAT(1, 10, 2.), 'order': ENUM(('point', 'linear', 'quadratic'), 'linear')},
                        controls=[('group', 'text', ''), ('order', 'menu', P('order')), ('mode', 'menu', 'voxelscaleonly'),
                                  ('voxelscale', 'scalar', P('voxel_scale')), ('prune', 'scalar', 1), ('rebuild', 'scalar', 1),
                                  ('xformvectors', 'scalar', 0)]),
    # input 0 the source SDF, input 1 the target SDF; time_step is how far it moves towards the target.
    'vdb_morph_sdf': dict(SDF_VOLUME, op='vdbmorphsdf', inputs=2,
                          params={'time_step': FLOAT(0, 10, .5), 'renormalize_steps': INT(1, 10, 3)},
                          controls=[('sourcegroup', 'text', ''), ('targetgroup', 'text', ''), ('mask', 'scalar', 0),
                                    ('timestep', 'scalar', P('time_step')), ('normsteps', 'scalar', P('renormalize_steps'))]),
    'vdb_segment': dict(SDF_VOLUME, op='vdbsegmentbyconnectivity', inputs=1, params={},
                        controls=[('group', 'text', ''), ('colorsegments', 'scalar', 0), ('appendnumber', 'scalar', 1)]),
    # Spheres come out as points with pscale; feed them into Copy to Points.
    'vdb_to_spheres': {'op': 'vdbtospheres', 'inputs': 1, 'takes': 'volume', 'yields': 'mesh', 'cost': ('params', 'max_spheres'),
                       'params': {'max_spheres': INT(1, 2000, 50), 'min_radius': FLOAT(0, 50, 1.), 'overlapping': TOGGLE(0)},
                       'controls': [('group', 'text', ''), ('isovalue', 'scalar', 0.), ('worldunits', 'scalar', 0),
                                    ('useradiusmin', 'scalar', 1), ('radiusmin', 'scalar', P('min_radius')), ('useradiusmax', 'scalar', 0),
                                    ('usespheresmin', 'scalar', 0), ('usespheresmax', 'scalar', 1), ('spheresmax', 'scalar', P('max_spheres')),
                                    ('overlapping', 'scalar', P('overlapping')), ('dopscale', 'scalar', 1), ('doid', 'scalar', 0),
                                    ('preserve', 'scalar', 0)]},
    'vdb_to_mesh': {'op': 'convertvdb', 'inputs': 1, 'takes': 'volume', 'yields': 'mesh', 'cost': ('fixed', 20000),
                    'params': {'isovalue': FLOAT(-5, 5, 0.), 'adaptivity': FLOAT(0, 1, 0.)},
                    'controls': [('group', 'text', ''), ('conversion', 'menu', 'poly'),
                                 ('isovalue', 'scalar', P('isovalue')), ('adaptivity', 'scalar', P('adaptivity')),
                                 ('computenormals', 'scalar', 0)]},
})

# ---- fourth batch: modeling, topology and deformers ----
DEFORM = {'inputs': 1, 'cost': ('scale', 1)}
DETANGLE_PARAMS = {'thickness': FLOAT(.001, 1, .05), 'self_collisions': TOGGLE(1), 'cap_displacement': TOGGLE(0),
                   'max_displacement': FLOAT(0, 10, .5), 'resolve_all': TOGGLE(0), 'resolve_all_passes': INT(1, 10, 10),
                   'external_friction': FLOAT(0, 1, 1.), 'self_friction': FLOAT(0, 1, 1.)}
DETANGLE_CONTROLS = [('prevpos', 'text', 'prevpos'), ('disableselfattr', 'text', 'disableself'),
                     ('disableexternalattr', 'text', 'disableexternal'), ('weldattr', 'text', 'weld'),
                     ('thickness', 'scalar', P('thickness')), ('doself', 'scalar', P('self_collisions')),
                     ('updateoverlap', 'scalar', 0), ('updatedisable', 'scalar', 0), ('domark', 'scalar', 0),
                     ('doresolve', 'scalar', 1), ('capdisplace', 'scalar', P('cap_displacement')),
                     ('maxdisplace', 'scalar', P('max_displacement')), ('resolveall', 'scalar', P('resolve_all')),
                     ('resolveallmax', 'scalar', P('resolve_all_passes')),
                     ('externalfriction', 'scalar', P('external_friction')), ('selffriction', 'scalar', P('self_friction')),
                     ('sharedcache', 'text', '')]
CATALOG.update({
    'superquad': {'op': 'superquad', 'inputs': 0, 'cost': ('grid1', 'rows', 'cols'),
                  'params': {'radius': V3([1., 1., 1.], .005, 20), 'center': V3([0., 0., 0.]),
                             'rows': INT(3, 64, 16), 'cols': INT(3, 64, 16),
                             'exp_xy': FLOAT(.05, 10, .5), 'exp_z': FLOAT(.05, 10, .5)},
                  'controls': [('type', 'menu', 'poly'), ('surftype', 'menu', 'quads'), ('rad', 'tuple', P('radius')),
                               ('t', 'tuple', P('center')), ('orient', 'menu', 'y'), ('rows', 'scalar', P('rows')),
                               ('cols', 'scalar', P('cols')), ('expxy', 'scalar', P('exp_xy')),
                               ('expz', 'scalar', P('exp_z'))]},
    'font': {'op': 'font', 'inputs': 0, 'cost': ('text', 'text', 400),
             'params': {'text': TEXT('Houdini'), 'size': FLOAT(.01, 20, 1.), 'center': V3([0., 0., 0.]),
                        'align': ENUM(('left', 'center', 'right'), 'center')},
             'controls': [('type', 'menu', 'poly'), ('text', 'text', P('text')),
                          ('halign', 'menu', P('align')), ('valign', 'menu', 'middle'), ('t', 'tuple', P('center')),
                          ('fontsize', 'scalar', P('size')), ('hole', 'scalar', 1), ('addattrib', 'scalar', 0)]},
    'vex_wrangle': VEX_WRANGLE(1),
    'vex_wrangle2': VEX_WRANGLE(2),
    'edgedivide': {'op': 'edgedivide', 'inputs': 1, 'cost': ('scale_param', 'divisions', 1, 3),
                   'params': {'divisions': INT(2, 8, 2)},
                   'controls': [('group', 'text', ''), ('numdivs', 'scalar', P('divisions')),
                                ('applytoall', 'scalar', 1), ('sharedpoints', 'scalar', 1)]},
    'polybridge': {'op': 'polybridge', 'inputs': 1, 'cost': ('scale_param', 'divisions', 2, 1),
                   'params': {'source': GROUPREF(required=True), 'target': GROUPREF(required=True),
                              'divisions': INT(1, 32, 4), 'curved': TOGGLE(0)},
                   'controls': [('srcgroup', 'text', P('source')), ('dstgroup', 'text', P('target')),
                                ('divisions', 'scalar', P('divisions')),
                                ('spinetype', 'menu', P('curved', ('straight', 'curved')))]},
    'knife': {'op': 'knife', 'inputs': 1, 'cost': ('scale', 2), 'nonzero': ('dir',),
              'params': {'origin': V3([0., 0., 0.]), 'dir': ('v3', -1, 1, [0., 1., 0.]),
                         'keep': ENUM(('above', 'below', 'both'), 'both')},
              'controls': [('group', 'text', ''), ('knifeop', 'menu', P('keep')), ('origin', 'tuple', P('origin')),
                           ('dir', 'tuple', P('dir')), ('newg', 'scalar', 0)]},
    'starburst': {'op': 'starburst', 'inputs': 1, 'cost': ('scale', 3),
                  'params': {'inset': FLOAT(0, 1, .1), 'distance': FLOAT(-10, 10, 0.), 'group': GROUPREF()},
                  'controls': [('group', 'text', P('group')), ('inset', 'scalar', P('inset')),
                               ('dist', 'scalar', P('distance'))]},
    'dissolve': {'op': 'dissolve::2.0', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'group': GROUPREF(required=True)},
                 'controls': [('group', 'text', P('group')), ('invertsel', 'menu', 'delete'),
                              ('reminlinepts', 'scalar', 1), ('remunusedpts', 'scalar', 1),
                              ('bridge', 'menu', 'bridge')]},
    'polyexpand2d': {'op': 'polyexpand2d', 'inputs': 1, 'cost': ('scale_param', 'divisions', 2, 2),
                     'params': {'offset': FLOAT(.001, 10, .1), 'divisions': INT(1, 8, 1),
                                'output': ENUM(('curves', 'surfaces'), 'surfaces')},
                     'controls': [('group', 'text', ''), ('planepossrc', 'menu', 'fitplane'),
                                  ('output', 'menu', P('output')), ('offset', 'scalar', P('offset')),
                                  ('divs', 'scalar', P('divisions')), ('outputinside', 'scalar', 1),
                                  ('outputoutside', 'scalar', 1), ('newg', 'scalar', 0)]},
    'bulge': {'op': 'bulge', 'inputs': 2, 'cost': ('first', 1),
              'params': {'magnitude': FLOAT(-10, 10, 1.)},
              'controls': [('deformGrp', 'text', ''), ('magnetGrp', 'text', ''), ('mag', 'scalar', P('magnitude'))]},
    'magnet': {'op': 'magnet', 'inputs': 2, 'cost': ('first', 1),
               'params': {'translate': V3([0., 0., 0.], -10, 10), 'scale': V3([1., 1., 1.], .01, 10)},
               'controls': [('deformGrp', 'text', ''), ('magnetGrp', 'text', ''), ('t', 'tuple', P('translate')),
                            ('s', 'tuple', P('scale')), ('position', 'scalar', 1), ('color', 'scalar', 0),
                            ('nml', 'scalar', 0), ('velocity', 'scalar', 0)]},
    'ripple': dict(DEFORM, op='ripple::2.0',
                   params={'center': V3([0., 0., 0.]), 'height': FLOAT(-10, 10, .15), 'wavelength': FLOAT(.01, 100, 1.),
                           'decay': FLOAT(0, 10, .75), 'ripples': INT(1, 16, 3), 'size': FLOAT(.01, 100, 10.),
                           'seed': INT(0, 9999, 0)},
                   controls=[('group', 'text', ''), ('orient', 'menu', 'zx'), ('usecenter', 'scalar', 1),
                             ('t', 'tuple', P('center')), ('wavelength', 'scalar', P('wavelength')),
                             ('height', 'scalar', P('height')), ('decay', 'scalar', P('decay')),
                             ('nripples', 'scalar', P('ripples')), ('size', 'scalar', P('size')),
                             ('seed', 'scalar', P('seed', float)), ('up', 'tuple', [0., 1., 0.])]),
    'softxform': dict(DEFORM, op='softxform',
                      params={'group': GROUPREF(required=True), 'translate': V3([0., 0., 0.], -50, 50),
                              'rotate': V3([0., 0., 0.], -360, 360), 'scale': V3([1., 1., 1.], .01, 100),
                              'radius': FLOAT(.001, 100, .5),
                              'falloff': ENUM(('linear', 'quadratic', 'cubic', 'meta'), 'cubic')},
                      controls=[('group', 'text', P('group')), ('t', 'tuple', P('translate')),
                                ('r', 'tuple', P('rotate')), ('s', 'tuple', P('scale')),
                                ('distmetric', 'menu', 'global'), ('rad', 'scalar', P('radius')),
                                ('type', 'menu', P('falloff')), ('visualizefalloff', 'menu', 'never')]),
    'deltamush': dict(DEFORM, op='deltamush',
                      params={'iterations': INT(1, 100, 10), 'step': FLOAT(0, 1, .5), 'pin_border': TOGGLE(0),
                              'method': ENUM(('uniform', 'edgelength'), 'uniform'), 'recompute_normals': TOGGLE(1)},
                      controls=[('group', 'text', ''), ('method', 'menu', P('method')),
                                ('updateaffectednmls', 'scalar', P('recompute_normals')),
                                ('iterations', 'scalar', P('iterations')), ('stepsize', 'scalar', P('step')),
                                ('pinborder', 'scalar', P('pin_border'))]),
    'shrinkwrap': dict(DEFORM, op='shrinkwrap::2.0',
                       params={'shrink': FLOAT(0, 10, 0.)},
                       controls=[('group', 'text', ''), ('shrinkamount', 'scalar', P('shrink'))]),
    # Detangle (Vellum's collision fix-up): moves points out of collisions relative to the point attribute 'prevpos',
    # the last collision-free positions (attribcopy new_name 'prevpos' from the shape before the deformation).
    # With the attribute missing Houdini passes the geometry through unchanged, so schema.check_prevpos requires an
    # upstream attribcopy new_name prevpos.  detangle_collider adds a static collider on input 1.
    'detangle': dict(DEFORM, op='detangle', params=DETANGLE_PARAMS, controls=DETANGLE_CONTROLS),
    'detangle_collider': dict(DEFORM, op='detangle', inputs=2, cost=('first', 1), params=DETANGLE_PARAMS,
                              controls=DETANGLE_CONTROLS),
    'relax': dict(DEFORM, op='relax',
                  params={'iterations': INT(1, 100, 10), 'radius': FLOAT(.001, 100, 1.), 'group': GROUPREF()},
                  controls=[('group', 'text', P('group')), ('maxiterations', 'scalar', P('iterations')),
                            ('radius', 'scalar', P('radius')), ('relaxin3d', 'scalar', 1)]),
    'matchaxis': dict(DEFORM, op='matchaxis', nonzero=('from', 'to'),
                      params={'from': ('v3', -1, 1, [0., 1., 0.]), 'to': ('v3', -1, 1, [0., 0., 1.])},
                      controls=[('group', 'text', ''), ('from', 'tuple', P('from')), ('to', 'tuple', P('to'))]),
    'xformaxis': dict(DEFORM, op='xformaxis', nonzero=('dir',),
                      params={'origin': V3([0., 0., 0.]), 'dir': ('v3', -1, 1, [0., 1., 0.]),
                              'translate': FLOAT(-50, 50, 0.), 'rotate': FLOAT(-360, 360, 0.),
                              'scale': FLOAT(.01, 100, 1.)},
                      controls=[('group', 'text', ''), ('orig', 'tuple', P('origin')), ('dir', 'tuple', P('dir')),
                                ('trans', 'scalar', P('translate')), ('rot', 'scalar', P('rotate')),
                                ('scale', 'scalar', P('scale')), ('addattrib', 'scalar', 0)]),
})

# ---- fifth batch: groups, attributes and packed pieces ----
# Attribute names are fixed vocabularies; packed primitives, like volumes, only flow from pack to unpack.
# Multiparm controls (name1) use the first instance, which these SOPs create by default in 17.5.460.
ATTRIB_CLASS = ('point', 'primitive', 'vertex', 'detail')
CATALOG.update({
    'group_combine': {'op': 'groupcombine', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {'group_name': GROUP_NAME, 'a': GROUPREF(required=True), 'b': GROUPREF(required=True),
                                 'operation': ENUM(('or', 'and', 'xor', 'sub'), 'or')},
                      'controls': [('grouptype1', 'menu', 'guess'), ('group1', 'text', GROUP_ID),
                                   ('negate_a1', 'menu', 'off'), ('group_a1', 'text', P('a')),
                                   ('op_ab1', 'menu', P('operation')), ('negate_b1', 'menu', 'off'),
                                   ('group_b1', 'text', P('b')), ('op_bc1', 'menu', 'none')]},
    'group_every': {'op': 'grouprange', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'group_name': GROUP_NAME, 'element': ENUM(('prims', 'points'), 'prims'), 'take': INT(1, 99, 1),
                               'every': INT(2, 100, 2), 'offset': INT(0, 99, 0)},
                    'controls': [('enable1', 'scalar', 1), ('groupname1', 'text', GROUP_ID),
                                 ('grouptype1', 'menu', P('element')), ('mergeop1', 'menu', 'replace'),
                                 ('method1', 'menu', 'relative'), ('start1', 'scalar', 0), ('end1', 'scalar', 0),
                                 ('invert1', 'scalar', 0), ('selectamount1', 'scalar', P('take')),
                                 ('selecttotal1', 'scalar', P('every')), ('selectoffset1', 'scalar', P('offset'))]},
    'attribblur': {'op': 'attribblur', 'inputs': 1, 'cost': ('scale', 1),
                   'params': {'attribute': ENUM(('Cd', 'P', 'N'), 'Cd'), 'iterations': INT(1, 100, 5),
                              'mode': ENUM(('laplacian', 'volpreserving'), 'laplacian'), 'group': GROUPREF()},
                   'controls': [('group', 'text', P('group')), ('attributes', 'text', P('attribute')),
                                ('method', 'menu', 'uniform'), ('iterations', 'scalar', P('iterations')),
                                ('mode', 'menu', P('mode')), ('pinborder', 'scalar', 0),
                                ('influencetype', 'menu', 'connectivity')]},
    'attribtransfer': {'op': 'attribtransfer', 'inputs': 2, 'cost': ('first', 1),
                       'params': {'attribute': ENUM(('Cd', 'N', 'Alpha'), 'Cd'), 'radius': FLOAT(.001, 100, 1.),
                                  'blend': FLOAT(0, 100, 0.)},
                       'controls': [('srcgroups', 'text', ''), ('dstgroups', 'text', ''), ('detailattribs', 'scalar', 0),
                                    ('primitiveattribs', 'scalar', 0), ('pointattribs', 'scalar', 1),
                                    ('pointattriblist', 'text', P('attribute')), ('vertexattribs', 'scalar', 0),
                                    ('kernelradius', 'scalar', P('radius')), ('threshold', 'scalar', 1),
                                    ('thresholddist', 'scalar', P('radius')), ('blendwidth', 'scalar', P('blend'))]},
    'attribpromote': {'op': 'attribpromote', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {'attribute': ENUM(('Cd', 'Alpha', 'pscale'), 'Cd'),
                                 'from': ENUM(ATTRIB_CLASS, 'point'), 'to': ENUM(ATTRIB_CLASS, 'primitive'),
                                 'method': ENUM(('max', 'min', 'mean', 'median', 'sum', 'first', 'last'), 'mean')},
                      'controls': [('inname', 'text', P('attribute')), ('inclass', 'menu', P('from')),
                                   ('outclass', 'menu', P('to')), ('usepieceattrib', 'scalar', 0),
                                   ('method', 'menu', P('method')), ('useoutname', 'scalar', 0), ('deletein', 'scalar', 1)]},
    'enumerate': {'op': 'enumerate', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'element': ENUM(('point', 'primitive'), 'point'), 'attribute': ENUM(('index', 'id'), 'index')},
                  'controls': [('group', 'text', ''), ('grouptype', 'menu', P('element')),
                               ('attribname', 'text', P('attribute'))]},
    'cluster': {'op': 'cluster', 'inputs': 1, 'cost': ('scale', 1),
                'params': {'clusters': INT(1, 256, 10), 'seed': INT(0, 9999, 0), 'iterations': INT(1, 200, 50)},
                'controls': [('num_clusters', 'scalar', P('clusters')), ('cluster_attrib', 'text', 'cluster'),
                             ('output_center', 'scalar', 0),
                             ('control_attrib1', 'text', 'P'), ('control_weight1', 'scalar', 1.),
                             ('iterations', 'scalar', P('iterations')), ('random_seed', 'scalar', P('seed'))]},
    'bound': {'op': 'bound', 'inputs': 1, 'cost': ('fixed', 8),
              'params': {'oriented': TOGGLE(0), 'padding': FLOAT(0, 10, 0.)},
              'controls': [('group', 'text', ''), ('keepOriginal', 'scalar', 0), ('orientedbbox', 'scalar', P('oriented')),
                           ('dodivs', 'scalar', 0), ('minpad', 'tuple', P('padding', lambda v: [v, v, v])),
                           ('maxpad', 'tuple', P('padding', lambda v: [v, v, v]))]},
    'pack': {'op': 'pack', 'inputs': 1, 'takes': 'mesh', 'yields': 'packed', 'cost': ('scale', 1),
             'params': {'by_name': TOGGLE(0), 'pivot': ENUM(('origin', 'centroid'), 'centroid')},
             'controls': [('viewportlod', 'menu', 'full'), ('createpath', 'scalar', 0),
                          ('packbyname', 'scalar', P('by_name')), ('nameattribute', 'text', 'name'),
                          ('pivot', 'menu', P('pivot'))]},
    'unpack': {'op': 'unpack', 'inputs': 1, 'takes': 'packed', 'yields': 'mesh', 'cost': ('scale', 1),
               'params': {},
               'controls': [('group', 'text', ''), ('limit_iterations', 'scalar', 0)]},
    'assemble': {'op': 'assemble', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {},
                 'controls': [('group', 'text', ''), ('newgroups', 'scalar', 0), ('newname', 'scalar', 1),
                              ('connect', 'scalar', 1), ('pack_geo', 'scalar', 0)]},
    'explodedview': {'op': 'explodedview::2.0', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'scale': FLOAT(1, 10, 1.5)},
                     'controls': [('group', 'text', ''), ('pieceattrib', 'text', 'name'), ('class', 'menu', 'prim'),
                                  ('scale', 'scalar', P('scale')), ('overridecenter', 'scalar', 0)]},
    'triangulate2d': {'op': 'triangulate2d::3.0', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {},
                      'controls': [('points', 'text', ''), ('planepossrc', 'menu', 'fitplane'),
                                   ('useconstredges', 'scalar', 0), ('useconstrpolys', 'scalar', 0),
                                   ('refine', 'scalar', 0)]},
})

# Heightfields (2D height volumes).  They flow only between hf_* nodes and become polygons with hf_to_mesh.
# A heightfield's projected "points" are its voxels, so hf_to_mesh (one point per voxel) stays within the node limit.
HF = {'takes': 'heightfield', 'yields': 'heightfield', 'cost': ('first', 1)}
HF_COMBINE = ('replace', 'add', 'subtract', 'multiply', 'max', 'min')


def hf(op, params, controls, **extra):
    entry = dict(HF, op=op, inputs=1, params=params, controls=controls)
    entry.update(extra)
    return entry


CATALOG.update({
    'hf_create': {'op': 'heightfield', 'inputs': 0, 'yields': 'heightfield', 'cost': ('heightfield', 'size', 'grid_spacing'),
                  'params': {'size': ('v2', 1, 200, [20., 20.]), 'grid_spacing': FLOAT(.02, 10, .2),
                             'center': V3([0., 0., 0.]), 'initial_height': FLOAT(-50, 50, 0.)},
                  'controls': [('orient', 'menu', 'zx'), ('sampling', 'menu', 'center'), ('divisionmode', 'menu', 'size'),
                               ('gridspacing', 'scalar', P('grid_spacing')), ('size', 'tuple', P('size')),
                               ('t', 'tuple', P('center')), ('initialheight', 'scalar', P('initial_height')),
                               ('initialmask', 'scalar', 0.), ('scale', 'scalar', 1.)]},
    'hf_noise': hf('heightfield_noise',
                   {'amplitude': FLOAT(-50, 50, 2.), 'element_size': FLOAT(.01, 200, 5.), 'offset': V3([0., 0., 0.]),
                    'basis': ENUM(('perlin', 'simplex', 'sparse', 'worleyFA', 'alligator'), 'sparse'),
                    'fractal': ENUM(('none', 'fBm', 'mfT', 'hmfT'), 'hmfT'), 'roughness': FLOAT(0, 1, .5),
                    'octaves': FLOAT(1, 10, 8.), 'combine': ENUM(HF_COMBINE, 'add')},
                   [('layer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('combine', 'menu', P('combine')),
                    ('amp', 'scalar', P('amplitude')), ('elementsize', 'scalar', P('element_size')),
                    ('offset', 'tuple', P('offset')), ('basis', 'text', P('basis')), ('fractal', 'text', P('fractal')),
                    ('rough', 'scalar', P('roughness')), ('oct', 'scalar', P('octaves'))]),
    'hf_distort': hf('heightfield_distort',
                     {'amplitude': FLOAT(0, 50, 1.), 'element_size': FLOAT(.01, 200, 5.),
                      'noise': ENUM(('simplex', 'curl'), 'simplex'), 'roughness': FLOAT(0, 1, .5),
                      'octaves': INT(1, 10, 8), 'steps': INT(1, 10, 1)},
                     [('layer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('noisetype', 'menu', P('noise')),
                      ('amp', 'scalar', P('amplitude')), ('element_size', 'scalar', P('element_size')),
                      ('rough', 'scalar', P('roughness')), ('maxoctave', 'scalar', P('octaves')), ('steps', 'scalar', P('steps'))]),
    'hf_terrace': hf('heightfield_terrace',
                     {'min_height': FLOAT(-50, 50, 0.), 'max_height': FLOAT(-50, 50, 10.), 'step_size': FLOAT(.01, 50, 1.),
                      'offset': FLOAT(-50, 50, 0.), 'smooth_edges': FLOAT(0, 50, .2)},
                     [('heightlayer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('minheight', 'scalar', P('min_height')),
                      ('maxheight', 'scalar', P('max_height')), ('terracestepsize', 'scalar', P('step_size')),
                      ('terraceoffset', 'scalar', P('offset')), ('smoothedges', 'scalar', P('smooth_edges'))]),
    'hf_blur': hf('heightfield_blur',
                  {'radius': FLOAT(0, 50, 1.), 'iterations': INT(1, 50, 10),
                   'method': ENUM(('blur', 'boxblur', 'expand', 'shrink'), 'blur')},
                  [('layer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('method', 'menu', P('method')),
                   ('radius', 'scalar', P('radius')), ('iterations', 'scalar', P('iterations'))]),
    'hf_clip': hf('heightfield_clip',
                  {'min_height': FLOAT(-100, 100, 0.), 'max_height': FLOAT(-100, 100, 10.), 'clip_min': TOGGLE(1),
                   'clip_max': TOGGLE(1), 'soft': TOGGLE(0)},
                  [('heightlayer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('dominclip', 'scalar', P('clip_min')),
                   ('minclip', 'scalar', P('min_height')), ('domaxclip', 'scalar', P('clip_max')),
                   ('maxclip', 'scalar', P('max_height')), ('dosoftclip', 'scalar', P('soft')), ('maskoutput', 'menu', 'clip')]),
    'hf_slump': hf('heightfield_slump',
                   {'iterations': INT(1, 200, 50), 'mode': ENUM(('smooth', 'granular'), 'smooth'),
                    'spread_rate': FLOAT(0, 10, 1.), 'repose_angle': FLOAT(0, 90, 0.)},
                   [('slumpmode', 'menu', P('mode')), ('iterations', 'scalar', P('iterations')),
                    ('spread_rate', 'scalar', P('spread_rate')), ('repose_angle', 'scalar', P('repose_angle')),
                    ('doerosion', 'scalar', 0)]),
    'hf_erode_thermal': hf('heightfield_erode_thermal',
                           {'iterations': INT(1, 200, 50), 'global_rate': FLOAT(0, 20, 5.), 'erosion_rate': FLOAT(0, 1, .35),
                            'cut_angle': FLOAT(0, 90, 30.), 'seed': FLOAT(0, 1000, 0.)},
                           [('iterations', 'scalar', P('iterations')), ('globalerosionrate', 'scalar', P('global_rate')),
                            ('erosionrate', 'scalar', P('erosion_rate')), ('cutangle', 'scalar', P('cut_angle')),
                            ('seed', 'scalar', P('seed'))]),
    'hf_mask_feature': hf('heightfield_maskbyfeature',
                          {'by_slope': TOGGLE(1), 'min_slope': FLOAT(0, 90, 20.), 'max_slope': FLOAT(0, 90, 70.),
                           'by_height': TOGGLE(0), 'min_height': FLOAT(-100, 100, 0.), 'max_height': FLOAT(-100, 100, 10.),
                           'invert': TOGGLE(0), 'combine': ENUM(HF_COMBINE, 'replace')},
                          [('heightlayer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('combine', 'menu', P('combine')),
                           ('invertmask', 'scalar', P('invert')), ('maskbyslope', 'scalar', P('by_slope')),
                           ('min_slopeangle', 'scalar', P('min_slope')), ('max_slopeangle', 'scalar', P('max_slope')),
                           ('maskbyheight', 'scalar', P('by_height')), ('minheight', 'scalar', P('min_height')),
                           ('maxheight', 'scalar', P('max_height')), ('maskbycurvature', 'scalar', 0),
                           ('maskbydir', 'scalar', 0), ('maskbyocclusion', 'scalar', 0)]),
    'hf_mask_occlusion': hf('heightfield_maskbyocclusion',
                            {'view_distance': FLOAT(.1, 200, 10.), 'searches': INT(4, 64, 16), 'combine': ENUM(HF_COMBINE, 'replace')},
                            [('heightlayer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('combine', 'menu', P('combine')),
                             ('viewdistance', 'scalar', P('view_distance')), ('numsearches', 'scalar', P('searches'))]),
    'hf_pattern': hf('heightfield_pattern',
                     {'pattern': ENUM(('ramp', 'expramp', 'steps', 'stripes', 'stars', 'cells'), 'stripes'),
                      'height': FLOAT(-50, 50, 1.), 'size': FLOAT(.01, 200, 5.), 'rotate': FLOAT(-360, 360, 0.),
                      'offset': ('v2', -100, 100, [0., 0.]), 'combine': ENUM(HF_COMBINE, 'add')},
                     [('layer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('combine', 'menu', P('combine')),
                      ('pattern', 'menu', P('pattern')), ('height', 'scalar', P('height')), ('size', 'scalar', P('size')),
                      ('rotate', 'scalar', P('rotate')), ('t', 'tuple', P('offset'))]),
    'hf_xform': hf('heightfield_xform',
                   {'height_scale': FLOAT(-10, 10, 1.), 'height_offset': FLOAT(-50, 50, 0.),
                    'translate': ('v2', -100, 100, [0., 0.]), 'rotate': FLOAT(-360, 360, 0.)},
                   [('scale', 'scalar', 1.), ('gridscale', 'scalar', 1.), ('heightscale', 'scalar', P('height_scale')),
                    ('heightoffset', 'scalar', P('height_offset')), ('tx', 'scalar', P('translate', lambda v: v[0])),
                    ('tz', 'scalar', P('translate', lambda v: v[1])), ('ry', 'scalar', P('rotate'))]),
    'hf_project': hf('heightfield_project',
                     {'combine': ENUM(('replace', 'add', 'multiply', 'max', 'min'), 'max'), 'farthest': TOGGLE(1),
                      'max_distance': FLOAT(.1, 1000, 100.)},
                     [('layer', 'text', 'height'), ('combine', 'menu', P('combine')), ('hitfarthest', 'scalar', P('farthest')),
                      ('maxraydist', 'scalar', P('max_distance'))], inputs=2, takes=('heightfield', 'mesh')),
    'hf_layer': hf('heightfield_layer',
                   {'mode': ENUM(('replace', 'add', 'subtract', 'diff', 'multiply', 'max', 'min', 'blend'), 'add'),
                    'blend': FLOAT(0, 1, .5)},
                   [('layer', 'text', 'height'), ('mode', 'menu', P('mode')), ('blend', 'scalar', P('blend')),
                    ('masklayer', 'text', 'mask')], inputs=2),
    'hf_crop': hf('heightfield_crop', {'size': ('v2', .1, 400, [10., 10.]), 'center': V3([0., 0., 0.])},
                  [('orient', 'menu', 'zx'), ('usepoints', 'scalar', 0), ('cropbylayer', 'text', ''), ('size', 'tuple', P('size')),
                   ('t', 'tuple', P('center')), ('voxelpad', 'scalar', 0)]),
    'hf_flow_field': hf('heightfield_flowfield',
                        {'iterations': INT(1, 500, 200), 'rain_amount': FLOAT(0, 10, .3), 'rain_density': FLOAT(0, 1, .05),
                         'seed': INT(0, 9999, 0)},
                        [('heightlayer', 'text', 'height'), ('flowlayer', 'text', 'flow'), ('flowdirlayer', 'text', 'flowdir'),
                         ('waterlayer', 'text', 'water'), ('iterations', 'scalar', P('iterations')),
                         ('rainamount', 'scalar', P('rain_amount')), ('raindensity', 'scalar', P('rain_density')),
                         ('seed', 'scalar', P('seed', float)), ('domask', 'scalar', 1), ('doheight', 'scalar', 0)]),
    # input 1 is a polygon object: its footprint is cut out of (or kept in) the heightfield.
    'hf_cutout_by_object': hf('heightfield_cutoutbyobject',
                              {'combine': ENUM(('replace', 'intersect', 'union', 'subtract'), 'replace'), 'invert': TOGGLE(0),
                               'crop': TOGGLE(1)},
                              [('heightlayer', 'text', 'height'), ('alphalayer', 'text', 'Alpha'), ('combine', 'menu', P('combine')),
                               ('crop', 'scalar', P('crop')), ('invert', 'scalar', P('invert'))],
                              inputs=2, takes=('heightfield', 'mesh')),
    'hf_mask_by_object': hf('heightfield_maskbyobject',
                            {'method': ENUM(('ray', 'volume', 'sdf'), 'ray'), 'blur_radius': FLOAT(0, 100, 0.),
                             'combine': ENUM(('replace', 'add', 'subtract', 'diff', 'multiply'), 'replace'), 'invert': TOGGLE(0)},
                            [('heightlayer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('method', 'menu', P('method')),
                             ('combine', 'menu', P('combine')), ('blurradius', 'scalar', P('blur_radius')),
                             ('invertmask', 'scalar', P('invert')), ('value', 'scalar', 1.)],
                            inputs=2, takes=('heightfield', 'mesh')),
    # Scatter points over the heightfield (weighted by its mask); only the points come out.
    'hf_scatter': {'op': 'heightfield_scatter::2.0', 'inputs': 1, 'takes': 'heightfield', 'cost': ('params', 'count'),
                   'params': {'count': INT(1, 20000, 500), 'seed': INT(0, 9999, 0), 'relax': TOGGLE(1)},
                   'controls': [('layer', 'text', 'mask'), ('scattermethod', 'menu', 'totalpointcount'),
                                ('totalpointcount', 'scalar', P('count')), ('seed', 'scalar', P('seed')),
                                ('relax_points', 'scalar', P('relax')), ('keepterrain', 'scalar', 0), ('keepscatterpoints', 'scalar', 1),
                                ('instancenewpoints', 'scalar', 0), ('useemergencylimit', 'scalar', 1),
                                ('emergencylimit', 'scalar', 20000)]},
    'hf_to_mesh': {'op': 'convertheightfield', 'inputs': 1, 'takes': 'heightfield', 'cost': ('first', 1),
                   'params': {'lod': FLOAT(.05, 1, 1.), 'surface': ENUM(('quads', 'triangles', 'alttriangles'), 'quads')},
                   'controls': [('layer', 'text', 'height'), ('conversion', 'menu', 'poly'), ('surftype', 'menu', P('surface')),
                                ('lod', 'scalar', P('lod')), ('doextrude', 'scalar', 0)]},
})

# Fracture and UV additions.
CATALOG.update({
    'boolean_fracture': {'op': 'booleanfracture', 'inputs': 2, 'cost': ('scale', 3),
                         'params': {'detriangulate': ENUM(('none', 'unchanged', 'all'), 'unchanged')},
                         'controls': [('group', 'text', ''), ('inputsurface', 'menu', 'solid'),
                                      ('detriangulate', 'menu', P('detriangulate')), ('outputpieceattrib', 'scalar', 1),
                                      ('pieceattrib', 'text', 'name')]},
    'fracture_points': {'op': 'voronoifracturepoints', 'inputs': 1, 'cost': ('param_scale', 'count', 4),
                        'params': {'count': INT(1, 200, 25), 'seed': INT(0, 9999, 0)},
                        'controls': [('ptsperarea', 'scalar', 0), ('npts', 'scalar', P('count')), ('seed', 'scalar', P('seed')),
                                     ('volumeres', 'scalar', 30), ('visualize', 'scalar', 0)]},
    'rbd_fracture': {'op': 'rbdmaterialfracture::2.0', 'inputs': 1, 'cost': ('rbd', 'pieces'),
                     'params': {'pieces': INT(2, 30, 5), 'seed': FLOAT(0, 1000, 0.)},
                     'controls': [('materialtype', 'menu', 'concrete'), ('dosinglepass', 'scalar', 0),
                                  ('concrete_enablefracture1', 'scalar', 1), ('concrete_scatterfrom1', 'menu', 'volume'),
                                  ('concrete_scatterpts1', 'scalar', P('pieces')), ('concrete_scatterseed1', 'scalar', P('seed')),
                                  ('concrete_enablechipping', 'scalar', 0), ('concrete_edgedetail', 'scalar', 0),
                                  ('concrete_interiordetail', 'scalar', 0), ('concrete_applyconstraints', 'scalar', 0)]},
    'fractal': {'op': 'fractal', 'inputs': 1, 'cost': ('pow4', 'divisions'),
                'params': {'divisions': INT(1, 4, 2), 'smooth': FLOAT(0, 1, .6), 'scale': FLOAT(0, 10, 1.),
                           'seed': INT(0, 9999, 1), 'direction': V3([0., 1., 0.], -1, 1), 'fixed_boundary': TOGGLE(1)},
                'nonzero': ('direction',),
                'controls': [('group', 'text', ''), ('divs', 'scalar', P('divisions')), ('smooth', 'scalar', P('smooth')),
                             ('scale', 'scalar', P('scale')), ('seed', 'scalar', P('seed')), ('fixed', 'scalar', P('fixed_boundary')),
                             ('vtxnms', 'scalar', 0), ('dir', 'tuple', P('direction'))]},
    'uv_project': {'op': 'uvproject', 'inputs': 1, 'cost': ('scale', 1),
                   'params': {'projection': ENUM(('planar', 'spherical', 'cylindrical'), 'planar'),
                              'translate': V3([0., 0., 0.]), 'rotate': V3([0., 0., 0.], -360, 360),
                              'scale': V3([1., 1., 1.], .001, 100)},
                   'controls': [('uvattrib', 'text', 'uv'), ('group', 'text', ''), ('grouptype', 'menu', 'vertices'),
                                ('projtype', 'menu', P('projection', {'planar': 'texture', 'spherical': 'polar',
                                                                      'cylindrical': 'cylin'})),
                                ('t', 'tuple', P('translate')), ('r', 'tuple', P('rotate')), ('s', 'tuple', P('scale'))]},
    'uv_autoseam': {'op': 'uvautoseam', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'merge_threshold': FLOAT(0, 1, .5)},
                    'controls': [('group', 'text', ''), ('basesplit', 'menu', 'curvature'),
                                 ('mergethreshold', 'scalar', P('merge_threshold')), ('seamsgroupname', 'text', NODE_ID),
                                 ('useoutputislandattr', 'scalar', 0)]},
    'uv_fuse': {'op': 'uvfuse', 'inputs': 1, 'cost': ('scale', 1),
                'params': {'distance': FLOAT(0, 1, .001)},
                'controls': [('uvattrib', 'text', 'uv'), ('group', 'text', ''), ('usedist', 'scalar', 1),
                             ('dist', 'scalar', P('distance'))]},
})

# The Cap SOP is left out: on polygons it caps every face as its own surface (64 -> 512 points measured).
# Batch 8: curve ends and carving, patches, generated points, frames, lofts, repairs and per-primitive transforms.
CATALOG.update({
    'ends': {'op': 'ends', 'inputs': 1, 'cost': ('scale', 2),
             'params': {'close': ENUM(('open', 'closesharp', 'closeround', 'unroll', 'unrollshared'), 'closesharp')},
             'controls': [('group', 'text', ''), ('pshapeu', 'scalar', 0), ('closeu', 'menu', P('close')),
                          ('clampu', 'menu', 'sameclamp'), ('closev', 'menu', 'sameclosure'), ('clampv', 'menu', 'sameclamp')]},
    'carve': {'op': 'carve', 'inputs': 1, 'cost': ('scale', 2),
              'params': {'first': FLOAT(0, 1, .25), 'second': FLOAT(0, 1, .75)},
              'controls': [('group', 'text', ''), ('firstu', 'scalar', 1), ('domainu1', 'scalar', P('first')),
                           ('secondu', 'scalar', 1), ('domainu2', 'scalar', P('second')), ('firstv', 'scalar', 0),
                           ('secondv', 'scalar', 0), ('keepin', 'scalar', 1), ('keepout', 'scalar', 0),
                           ('extractop', 'menu', 'xisoparm'), ('keepOriginal', 'scalar', 0)]},
    'convertline': {'op': 'convertline', 'inputs': 1, 'cost': ('scale', 1), 'params': {},
                    'controls': [('computelength', 'scalar', 1), ('lengthname', 'text', 'restlength')]},
    'extract_centroid': {'op': 'extractcentroid', 'inputs': 1, 'cost': ('scale', 1),
                         'params': {'per': ENUM(('pieces', 'detail'), 'detail'), 'method': ENUM(('com', 'bbox'), 'com')},
                         'controls': [('partitiontype', 'menu', P('per')), ('pieceattrib', 'text', 'name'),
                                      ('class', 'menu', 'prim'), ('method', 'menu', P('method')), ('output', 'menu', 'points'),
                                      ('transferattributes', 'text', ''), ('transfergroups', 'text', '')]},
    'hole': {'op': 'hole', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'distance': FLOAT(0, 10, .001), 'angle': FLOAT(0, 180, 1.)},
             'controls': [('group', 'text', ''), ('break', 'scalar', 0), ('dist', 'scalar', P('distance')),
                          ('angle', 'scalar', P('angle')), ('snap', 'scalar', 0)]},
    'planar_patch': {'op': 'planarpatch', 'inputs': 0, 'cost': ('patch', 'size', 'edge_length'),
                     'params': {'shape': ENUM(('rectangle', 'trapezoid', 'circle', 'ring'), 'rectangle'),
                                'size': ('v2', .1, 50, [2., 2.]), 'edge_length': FLOAT(.02, 10, .1),
                                'plane': ENUM(('xy', 'yz', 'zx'), 'zx'), 'center': V3([0., 0., 0.])},
                     'controls': [('plane', 'menu', P('plane')), ('edgelen', 'scalar', P('edge_length')),
                                  ('outputcurves', 'scalar', 0), ('shape', 'menu', P('shape')), ('size', 'tuple', P('size')),
                                  ('t', 'tuple', P('center')), ('dopatchname', 'scalar', 0), ('dogroup_left', 'scalar', 0),
                                  ('dogroup_right', 'scalar', 0), ('dogroup_top', 'scalar', 0), ('dogroup_bot', 'scalar', 0),
                                  ('dointeriorgroup', 'scalar', 0)]},
    'point_generate': {'op': 'pointgenerate', 'inputs': 0, 'cost': ('params', 'count'),
                       'params': {'count': INT(1, 20000, 100), 'seed': FLOAT(0, 1000, 0.)},
                       'controls': [('group', 'text', ''), ('keep', 'scalar', 0), ('ptsperpt', 'scalar', 0),
                                    ('npts', 'scalar', P('count')), ('doattrib', 'scalar', 0), ('seed', 'scalar', P('seed')),
                                    ('dogroup', 'scalar', 0), ('dopointnum', 'scalar', 0), ('dopointidx', 'scalar', 0),
                                    ('docopyattribs', 'scalar', 0)]},
    'polyframe': {'op': 'polyframe', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'style': ENUM(('edge1', 'edge2', 'primC', 'texuv'), 'edge2'),
                             'entity': ENUM(('primitive', 'point'), 'point'), 'orthogonal': TOGGLE(1)},
                  'controls': [('group', 'text', ''), ('entity', 'menu', P('entity')), ('style', 'text', P('style')),
                               ('attribname', 'text', 'uv'), ('Non', 'scalar', 1), ('N', 'text', 'N'),
                               ('tangentuon', 'scalar', 1), ('tangentu', 'text', 'tangentu'), ('tangentvon', 'scalar', 1),
                               ('tangentv', 'text', 'tangentv'), ('signson', 'scalar', 0), ('ortho', 'scalar', P('orthogonal')),
                               ('lefthanded', 'scalar', 0)]},
    'polydoctor': {'op': 'polydoctor', 'inputs': 1, 'cost': ('scale', 2),
                   'params': {'passes': INT(1, 50, 50)},
                   'controls': [('group', 'text', ''), ('maxpasses', 'scalar', P('passes')), ('creategrps', 'scalar', 0),
                                ('visinvalidpts', 'scalar', 0), ('visrepairedpts', 'scalar', 0), ('visinvalidpolys', 'scalar', 0),
                                ('visrepairedpolys', 'scalar', 0), ('vismaxmanifold', 'scalar', 0),
                                ('exportmanifoldnumbers', 'scalar', 0)]},
    'rest': {'op': 'rest', 'inputs': 1, 'cost': ('scale', 1), 'params': {},
             'controls': [('file', 'text', ''), ('nml', 'menu', 'off'), ('quadric', 'menu', 'off')]},
    'tridivide': {'op': 'tridivide', 'inputs': 1, 'cost': ('pow', 'iterations', 4),
                  'params': {'iterations': INT(0, 4, 1)},
                  'controls': [('group', 'text', ''), ('root3iter', 'scalar', P('iterations')), ('dominedge', 'scalar', 0),
                               ('donumsplits', 'scalar', 0)]},
    'shape_blend': {'op': 'sblend::2.0', 'inputs': 2, 'cost': ('first', 1),
                    'params': {'blend': FLOAT(0, 1, .5)},
                    'controls': [('blend', 'scalar', P('blend')), ('attribs', 'text', '*'), ('ptidattr', 'text', ''),
                                 ('primidattr', 'text', ''), ('interp', 'menu', 'linear'), ('doslerp', 'scalar', 0)]},
    'prim_transform': {'op': 'primitive', 'inputs': 1, 'cost': ('scale', 1),
                       'params': {'translate': V3([0., 0., 0.]), 'rotate': V3([0., 0., 0.], -360, 360),
                                  'scale': V3([1., 1., 1.], .01, 100)},
                       'controls': [('group', 'text', ''), ('doxform', 'scalar', 1), ('dorot', 'menu', 'off'),
                                    ('t', 'tuple', P('translate')), ('r', 'tuple', P('rotate')), ('s', 'tuple', P('scale')),
                                    ('shear', 'tuple', [0., 0., 0.]), ('p', 'tuple', [0., 0., 0.]), ('pr', 'tuple', [0., 0., 0.]),
                                    ('lookatpath', 'text', '')]},
})

# Batch 9: splines and paths, attribute copy, vertex split, convex decomposition and more heightfield tools.
CATALOG.update({
    'polyspline': {'op': 'polyspline', 'inputs': 1, 'cost': ('scale_param', 'divisions', 0, 4),
                   'params': {'basis': ENUM(('bezier', 'sbezier', 'c1bezier', 'degree2', 'bspline', 'cardinal', 'linear'), 'cardinal'),
                              'divisions': INT(1, 32, 10), 'tension': FLOAT(0, 2, 1.)},
                   'controls': [('group', 'text', ''), ('basis', 'menu', P('basis')), ('closure', 'menu', 'cifpoly'),
                                ('divide', 'menu', 'standard'), ('polydivs', 'scalar', P('divisions')),
                                ('edgedivs', 'scalar', P('divisions')), ('first', 'scalar', 1), ('last', 'scalar', 1),
                                ('tension', 'scalar', P('tension'))]},
    'polypath': {'op': 'polypath', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'close_loops': TOGGLE(1), 'max_gap': FLOAT(0, 10, .01)},
                 'controls': [('connectends', 'scalar', 1), ('maxendptdist', 'scalar', P('max_gap')),
                              ('connectonlytoends', 'scalar', 1), ('closeloops', 'scalar', P('close_loops'))]},
    # Copying P needs copyp on; otherwise Houdini skips it.
    # new_name 'prevpos' copies input 1's attribute (usually P of the collision-free shape) under that name for detangle.
    'attribcopy': {'op': 'attribcopy', 'inputs': 2, 'cost': ('first', 1),
                   'params': {'attribute': ENUM(('Cd', 'uv', 'N', 'P'), 'Cd'), 'class': ENUM(('points', 'prims', 'vertices'), 'points'),
                              'new_name': ENUM(('', 'prevpos', 'rest'), '')},
                   'controls': [('srcgroup', 'text', ''), ('srcgrouptype', 'menu', P('class')), ('destgroup', 'text', ''),
                                ('destgrouptype', 'menu', P('class')), ('matchbyattribute', 'scalar', 0),
                                ('attrib', 'menu', 'otherattrib'), ('attribname', 'text', P('attribute')),
                                ('copyp', 'scalar', P('attribute', {'Cd': 0, 'uv': 0, 'N': 0, 'P': 1})),
                                ('usenewname', 'scalar', P('new_name', {'': 0, 'prevpos': 1, 'rest': 1})),
                                ('newname', 'text', P('new_name')), ('class', 'menu', 'sameasgroup')]},
    'vertex_split': {'op': 'vertexsplit', 'inputs': 1, 'cost': ('scale', 4),
                     'params': {'attribute': ENUM(('uv', 'N'), 'uv'), 'tolerance': FLOAT(0, 1, .001)},
                     'controls': [('group', 'text', ''), ('attribname', 'text', P('attribute')), ('tol', 'scalar', P('tolerance')),
                                  ('promote', 'scalar', 1)]},
    'convex_decomposition': {'op': 'convexdecomposition', 'inputs': 1, 'cost': ('scale', 2),
                             'params': {'max_concavity': FLOAT(.001, 10, 1.), 'solid': TOGGLE(1)},
                             'controls': [('group', 'text', ''), ('usepieceattrib', 'scalar', 0), ('maxconcavity', 'scalar', P('max_concavity')),
                                          ('treatassolid', 'scalar', P('solid')), ('mergesegments', 'scalar', 1),
                                          ('geometryoutput', 'menu', 'hulls'), ('outputsegmentattrib', 'scalar', 1),
                                          ('segmentattrib', 'text', 'name'), ('outputinteriorgroup', 'scalar', 0)]},
    'hf_remap': hf('heightfield_remap',
                   {'input_min': FLOAT(-100, 100, 0.), 'input_max': FLOAT(-100, 100, 1.), 'output_min': FLOAT(-100, 100, 0.),
                    'output_max': FLOAT(-100, 100, 1.), 'clamp': TOGGLE(1)},
                   [('layer', 'text', 'height'), ('masklayer', 'text', 'mask'), ('inputmin', 'scalar', P('input_min')),
                    ('inputmax', 'scalar', P('input_max')), ('outputmin', 'scalar', P('output_min')),
                    ('outputmax', 'scalar', P('output_max')), ('clampmin', 'scalar', P('clamp')), ('clampmax', 'scalar', P('clamp'))]),
    'hf_resample': hf('heightfield_resample', {'scale': FLOAT(.25, 2, .5)},
                      [('fixedresample', 'scalar', 0), ('resscale', 'scalar', P('scale')), ('filter', 'text', 'gauss')],
                      cost=('first_sq', 'scale')),
    # Erosion simulates up to its freeze frame on every cook and the job cooks it twice (17.5.460: a 30-frame erosion
    # of 140x140 voxels made a 44 s job), so at most 10 frames are offered.
    'hf_erode': hf('heightfield_erode::2.0',
                   {'frames': INT(1, 10, 10), 'global_rate': FLOAT(0, 10, 1.), 'hydro_rate': FLOAT(0, 1, .4),
                    'thermal_rate': FLOAT(0, 1, .03), 'rain': FLOAT(0, 2, .2)},
                   [('dofreeze', 'scalar', 1), ('freezeframe', 'scalar', P('frames')), ('globalerosionrate', 'scalar', P('global_rate')),
                    ('hydro_erosionrate', 'scalar', P('hydro_rate')), ('thermal_erosionrate', 'scalar', P('thermal_rate')),
                    ('rain_amount', 'scalar', P('rain'))]),
})

# Squab's medium/hard levels exceed the 20000 point node limit, so only 'easy' is offered.
for _name, _levels in (('testgeometry_rubbertoy', ()), ('testgeometry_pighead', ('easy', 'medium', 'hard')),
                       ('testgeometry_squab', ('easy',))):
    _params = dict(TEST_SHAPE)
    _controls = [('t', 'tuple', P('t')), ('uniformscale', 'scalar', P('scale')), ('addshader', 'scalar', 0)]
    if _levels:
        _params['difficulty'] = ENUM(_levels, _levels[min(1, len(_levels) - 1)])
        _controls.append(('difficulty', 'menu', P('difficulty')))
    CATALOG[_name.replace('testgeometry_', 'test_')] = {'op': _name, 'inputs': 0, 'cost': ('test_shape', _name),
                                                        'params': _params, 'controls': _controls}
CATALOG['test_shaderball'] = {'op': 'testgeometry_shaderball', 'inputs': 0,
                              'cost': ('test_shape', 'testgeometry_shaderball'),
                              'params': dict(TEST_SHAPE, pedestal=TOGGLE(1)),
                              'controls': [('t', 'tuple', P('t')), ('scale', 'scalar', P('scale')),
                                           ('use_pedestal', 'scalar', P('pedestal')),
                                           ('shop_materialpath_shell', 'text', ''),
                                           ('shop_materialpath_pedestal', 'text', '')]}
# Batch 10: remesh, a literal polyline, loft, cap, switch, time shift and attribute bookkeeping.
# Curve points: "x,y,z x,y,z ..." text or a list of [x, y, z] numbers, 2-32 points, each component with at most
# CURVE_DECIMALS digits after the point in the request's unit (m, cm or mm) and within +-CURVE_LIMIT_M metres.
# They are converted exactly (decimal arithmetic) to metres for the Curve SOP coords text.  Houdini keeps
# positions as 32-bit floats, about 7 significant digits.
CURVE_DECIMALS = 6
CURVE_LIMIT_M = 999
CURVE_MIN_POINTS, CURVE_MAX_POINTS = 2, 32
CURVE_UNITS = {'m': '1', 'cm': '0.01', 'mm': '0.001'}
_CURVE_NUMBER = re.compile(r'^-?[0-9]+(\.[0-9]+)?\Z')
AXES = ('x', 'y', 'z')


def _curve_component(raw, factor, unit, where):
    from input_errors import InputError, shown
    allowed = dict(allowed_decimals=CURVE_DECIMALS, unit=unit,
                   allowed_min=-CURVE_LIMIT_M / float(factor), allowed_max=CURVE_LIMIT_M / float(factor))
    if isinstance(raw, bool) or not isinstance(raw, (int, float) + STRINGS):
        raise InputError(where, 'needs a number, got %s' % shown(raw), **allowed)
    if isinstance(raw, STRINGS):
        if not _CURVE_NUMBER.match(raw):
            raise InputError(where, 'needs a plain decimal number such as -0.125, got %s' % shown(raw), **allowed)
        value = decimal.Decimal(raw)
    elif isinstance(raw, float):
        if raw != raw or raw in (float('inf'), float('-inf')):
            raise InputError(where, 'needs a finite number', **allowed)
        value = decimal.Decimal(repr(raw))
    else:
        value = decimal.Decimal(raw)
    exponent = value.normalize().as_tuple().exponent
    decimals = max(0, -exponent)
    if decimals > CURVE_DECIMALS:
        raise InputError(where, '%s has %d digits after the point; at most %d are allowed (in %s). Round it, or give '
                         'the points in a smaller unit (unit cm or mm)' % (raw if isinstance(raw, STRINGS) else repr(raw),
                                                                         decimals, CURVE_DECIMALS, unit),
                         decimals=decimals, **allowed)
    metres = value * factor
    if abs(metres) > CURVE_LIMIT_M:
        raise InputError(where, '%s %s is outside -%s to %s metres' % (raw, unit, CURVE_LIMIT_M, CURVE_LIMIT_M), **allowed)
    text = format(metres.normalize(), 'f')
    return '0' if text in ('-0', '0') else text


def curve_points(value, unit='m'):
    """Canonical Curve SOP coords text in metres; InputError paths are relative to the points param."""
    from input_errors import InputError, shown
    if unit not in CURVE_UNITS:
        raise InputError('', 'unit must be one of m, cm, mm, got %s' % shown(unit))
    factor = decimal.Decimal(CURVE_UNITS[unit])
    if isinstance(value, STRINGS):
        if len(value) > 4096:
            raise InputError('', 'points text is longer than 4096 characters')
        rows = [word.split(',') for word in value.split()]
        kind = 'text'
    elif isinstance(value, list):
        rows = value
        kind = 'list'
    else:
        raise InputError('', 'needs "x,y,z x,y,z ..." text or a list of [x, y, z] numbers, got %s' % shown(value))
    if not CURVE_MIN_POINTS <= len(rows) <= CURVE_MAX_POINTS:
        raise InputError('', 'needs %d to %d points, got %d' % (CURVE_MIN_POINTS, CURVE_MAX_POINTS, len(rows)),
                         points=len(rows), allowed_min_points=CURVE_MIN_POINTS, allowed_max_points=CURVE_MAX_POINTS)
    points = []
    for index, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 3:
            raise InputError('[%d]' % index, 'point %d needs exactly 3 components x, y, z%s' %
                             (index, ' separated by commas, points by spaces' if kind == 'text' else ''), point=index)
        points.append(tuple(_curve_component(raw, factor, unit, '[%d].%s' % (index, AXES[axis]))
                            for axis, raw in enumerate(row)))
    for index in range(1, len(points)):
        if [decimal.Decimal(c) for c in points[index]] == [decimal.Decimal(c) for c in points[index - 1]]:
            raise InputError('[%d]' % index, 'point %d is the same position as point %d; remove it or give more '
                             'digits (a smaller unit keeps more precision)' % (index, index - 1), point=index)
    return ' '.join(','.join(point) for point in points)
ATTRIB = r'[A-Za-z_][A-Za-z0-9_]{0,23}'
ATTRIB_LIST = r'^(' + ATTRIB + r'( ' + ATTRIB + r'){0,7})?\Z'
NEW_ATTRIB = r'^[a-z][A-Za-z0-9_]{0,23}\Z'
PROTECTED_ATTRIBS = ('P', 'Pw')
CATALOG.update({
    'remesh': {'op': 'remesh', 'inputs': 1, 'cost': ('declared', 'max_points'),
               'params': {'target_edge': FLOAT(.01, 10, .2), 'iterations': INT(1, 10, 2), 'smoothing': FLOAT(0, 1, 0.),
                          'max_points': INT(1, 20000, 5000)},
               'controls': [('group', 'text', ''), ('hard_edges', 'text', ''), ('iterations', 'scalar', P('iterations')),
                            ('recompute_normals', 'scalar', 1), ('smoothing_level', 'scalar', P('smoothing')),
                            ('target_edge', 'scalar', P('target_edge')), ('input_pts_only', 'scalar', 0),
                            ('limit_below', 'scalar', 0), ('limit_above', 'scalar', 0)]},
    'curve': {'op': 'curve', 'inputs': 0, 'cost': ('words', 'points'),
              'params': {'points': ('curvepoints', None, None, '0,0,0 1,0,0'), 'unit': ENUM(('m', 'cm', 'mm'), 'm'),
                         'closed': TOGGLE(0)},
              'controls': [('type', 'menu', 'poly'), ('method', 'menu', 'cv'), ('coords', 'text', P('points')),
                           ('close', 'scalar', P('closed')), ('reverse', 'scalar', 0)]},
    'polyloft': {'op': 'polyloft', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'close_u': TOGGLE(0), 'close_v': TOGGLE(0)},
                 'controls': [('proximity', 'scalar', 0), ('consolidate', 'scalar', 0), ('minimize', 'menu', 'point2'),
                              ('closeu', 'menu', P('close_u', {0: 'nonewu', 1: 'wu'})),
                              ('closev', 'menu', P('close_v', {0: 'nonewv', 1: 'wv'})),
                              ('creategroup', 'scalar', 0), ('group', 'text', ''), ('prim', 'scalar', 0)]},
    'polycap': {'op': 'polycap', 'inputs': 1, 'cost': ('scale', 1),
                'params': {'reverse': TOGGLE(0), 'triangulate': TOGGLE(0)},
                'controls': [('group', 'text', ''), ('capall', 'scalar', 1), ('reverse', 'scalar', P('reverse')),
                             ('triangulate', 'scalar', P('triangulate')), ('unique', 'scalar', 0), ('updatenorms', 'scalar', 1)]},
    'switch': {'op': 'switch', 'inputs': 2, 'cost': ('scale', 1), 'params': {'input': INT(0, 1, 0)},
               'controls': [('input', 'scalar', P('input'))]},
    'timeshift': {'op': 'timeshift', 'inputs': 1, 'cost': ('scale', 1), 'params': {'frame': INT(1, 240, 1)},
                  'controls': [('method', 'menu', 'byframe'), ('frame', 'scalar', P('frame', float)), ('integerframe', 'scalar', 1),
                               ('rangeclamp', 'menu', 'none')]},
    'attribcreate': {'op': 'attribcreate::2.0', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'name': ('text', 24, NEW_ATTRIB, 'value'),
                                'class': ENUM(('detail', 'primitive', 'point', 'vertex'), 'point'),
                                'type': ENUM(('float', 'int'), 'float'), 'size': INT(1, 3, 1), 'value': V3((0., 0., 0.), -1000, 1000)},
                     'controls': [('group', 'text', ''), ('encodenames', 'scalar', 0), ('enable1', 'scalar', 1),
                                  ('name1', 'text', P('name')), ('existing1', 'menu', 'error'), ('createvarmap1', 'scalar', 0),
                                  ('class1', 'menu', P('class')), ('type1', 'menu', P('type')), ('typeinfo1', 'menu', 'guess'),
                                  ('size1', 'scalar', P('size')), ('default1v', 'tuple', P('value', pad4)),
                                  ('writevalues1', 'scalar', 0), ('uselocal1', 'scalar', 0)]},
    'attribdelete': {'op': 'attribdelete', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'point': ('text', 200, ATTRIB_LIST, 'Cd'), 'primitive': ('text', 200, ATTRIB_LIST, ''),
                                'vertex': ('text', 200, ATTRIB_LIST, ''), 'detail': ('text', 200, ATTRIB_LIST, '')},
                     'controls': [('ptdel', 'text', P('point')), ('vtxdel', 'text', P('vertex')), ('primdel', 'text', P('primitive')),
                                  ('dtldel', 'text', P('detail')), ('updatevar', 'scalar', 1)]},
    'name': {'op': 'name', 'inputs': 1, 'cost': ('scale', 1),
             'params': {'name': TEXT('piece'), 'class': ENUM(('primitive', 'point'), 'primitive')},
             'controls': [('attribname', 'text', 'name'), ('class', 'menu', P('class')), ('donamefromgroup', 'scalar', 0),
                          ('group1', 'text', ''), ('name1', 'text', P('name'))]},
    'windingnumber': {'op': 'windingnumber', 'inputs': 2, 'cost': ('first', 1),
                      'params': {'mode': ENUM(('xyz', 'xy', 'yz', 'zx'), 'xyz'), 'solid_angle': TOGGLE(0)},
                      'controls': [('querypoints', 'text', ''), ('meshprims', 'text', ''), ('type', 'menu', P('mode')),
                                   ('attrib', 'text', 'winding_number'), ('assolidangle', 'scalar', P('solid_angle')),
                                   ('negate', 'scalar', 0), ('fullaccuracy', 'scalar', 0), ('accuracyscale', 'scalar', 2.)]},
})
# Labs batch 2: SideFX Labs 17.5 (1.232) SOPs whose contents hold no Python, shell or file access
# (checked with hda_library.inspect_definition; Labs OnCreated scripts only set node colours and are not run).
def _three(value):
    return [value, value, value]


def _two(value):
    return [value, value]


CATALOG.update({
    'labs_multi_bbox': {'op': 'gamedev::multi_bounding_box', 'inputs': 1, 'cost': ('cube', 'divisions', 8), 'labs': True,
                        'params': {'divisions': INT(1, 4, 2)},
                        'controls': [('divisions', 'tuple', P('divisions', _three)), ('isolate_index', 'scalar', 0)]},
    'labs_align_distribute': {'op': 'gamedev::sop_align_and_distribute', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                              'params': {'sort_by': ENUM(('0', '1', '2'), '0'),
                                         'offset': FLOAT(0, 10, 1.), 'axis': ENUM(('0', '1', '2'), '0'),
                                         'alignment': ENUM(('0', '1', '2'), '0')},
                              'controls': [('split_by', 'menu', '0'), ('sort_by', 'menu', P('sort_by')),
                                           ('offset', 'scalar', P('offset')), ('axis', 'menu', P('axis')),
                                           ('alignment', 'menu', P('alignment'))]},
    'labs_box_clip': {'op': 'gamedev::sop_box_clip', 'inputs': 1, 'cost': ('scale', 2), 'labs': True,
                      'params': {'size': V3((1., 1., 1.), .01, 100), 'center': V3((0., 0., 0.)), 'cap': TOGGLE(1)},
                      'controls': [('size', 'tuple', P('size')), ('t', 'tuple', P('center')), ('scale', 'scalar', 1.),
                                   ('neg_x', 'scalar', 1), ('pos_x', 'scalar', 1), ('neg_y', 'scalar', 1), ('pos_y', 'scalar', 1),
                                   ('neg_z', 'scalar', 1), ('pos_z', 'scalar', 1), ('cap', 'scalar', P('cap'))]},
    'labs_distance_from_border': {'op': 'gamedev::sop_distance_from_border', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                                  'params': {'metric': ENUM(('edge', 'global', 'surface'), 'edge'), 'reverse': TOGGLE(0),
                                             'as_color': TOGGLE(1)},
                                  'controls': [('outputtype', 'menu', 'normalized'), ('distmetric', 'menu', P('metric')),
                                               ('reverse', 'scalar', P('reverse')), ('bDistanceAsColor', 'scalar', P('as_color')),
                                               ('distattr', 'text', 'distancefromborder')]},
    'labs_extract_borders': {'op': 'gamedev::sop_extract_borders', 'inputs': 1, 'cost': ('scale', 2), 'labs': True,
                             'params': {'uv_borders': TOGGLE(0)},
                             'controls': [('as_curves', 'scalar', 1), ('uv_borders', 'scalar', P('uv_borders')),
                                          ('split_vertices', 'scalar', 0)]},
    'labs_extract_silhouette': {'op': 'gamedev::sop_extract_silhouette::1.0', 'inputs': 1, 'cost': ('scale', 2), 'labs': True,
                                'params': {'axis': ENUM(('0', '1', '2'), '1')},
                                'controls': [('mTraceAxis', 'menu', P('axis'))]},
    'labs_mesh_slice': {'op': 'gamedev::sop_mesh_slice', 'inputs': 1, 'cost': ('scale', 8), 'labs': True,
                        'params': {'divisions': INT(1, 4, 2), 'cap': TOGGLE(1)},
                        'controls': [('divisions', 'tuple', P('divisions', _three)), ('cap', 'scalar', P('cap')),
                                     ('isolate_index', 'scalar', 0), ('visualize_pieces', 'scalar', 0)]},
    'labs_remove_inside_faces': {'op': 'gamedev::sop_remove_inside_faces', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                                 'params': {'precision': FLOAT(.001, .05, .01)},
                                 'controls': [('bRemoveInside', 'scalar', 1), ('fPrecision', 'scalar', P('precision'))]},
    'labs_uv_transfer': {'op': 'gamedev::sop_uv_transfer', 'inputs': 2, 'cost': ('first', 1), 'labs': True,
                         'params': {'tolerance': FLOAT(0, 10, .01)},
                         'controls': [('uv_attribute', 'text', 'uv'), ('fuse_tolerance', 'scalar', P('tolerance'))]},
    'labs_color_gradient': {'op': 'gamedev::sop_color_gradient', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                            'params': {'axis': ENUM(('0', '1', '2', '3'), '1'), 'rotation': FLOAT(0, 360, 0.)},
                            'controls': [('group', 'text', ''), ('axis', 'menu', P('axis')), ('fRotationAngle', 'scalar', P('rotation')),
                                         ('custom_attribute', 'scalar', 0)]},
    'labs_spiral': {'op': 'gamedev::sop_spiral', 'inputs': 0, 'cost': ('params', 'points', 'helix_count'), 'labs': True,
                    'params': {'radius': FLOAT(.01, 50, 1.), 'height': FLOAT(0, 50, 2.), 'loops': FLOAT(.1, 50, 3.),
                               'points': INT(2, 500, 300), 'helix_count': INT(1, 10, 1)},
                    'controls': [('radius', 'tuple', P('radius', _two)), ('height', 'scalar', P('height')),
                                 ('loops', 'scalar', P('loops')), ('rotation', 'scalar', 0.), ('scale', 'tuple', [1., 1.]),
                                 ('points', 'scalar', P('points')), ('helix_count', 'scalar', P('helix_count'))]},
    'labs_voxel_mesh': {'op': 'gamedev::sop_voxelmesh', 'inputs': 1, 'cost': ('declared', 'max_points'), 'labs': True,
                        'params': {'resolution': FLOAT(.02, 10, .1), 'smooth_iterations': FLOAT(0, 10, 0.),
                                   'max_points': INT(1, 20000, 5000)},
                        'controls': [('res_preset', 'menu', '3'), ('resolution', 'scalar', P('resolution')),
                                     ('bounding_box_relative', 'scalar', 0), ('adaptivity', 'scalar', 0.),
                                     ('smooth_iterations', 'scalar', P('smooth_iterations'))]},
    'labs_occlusion': {'op': 'gamedev::sop_calculate_occlusion::2.0', 'inputs': 1, 'cost': ('scale', 1), 'labs': True,
                       'params': {'rays': INT(1, 100, 20), 'max_distance': FLOAT(.01, 100, 2.), 'as_color': TOGGLE(1)},
                       'controls': [('raycount', 'scalar', P('rays')), ('maxdist', 'scalar', P('max_distance')),
                                    ('colorout', 'scalar', P('as_color')), ('occattr', 'text', 'occlusion')]},
})
# More standard SOPs: literal values only, no groups by name, no attribute names from the request.
CATALOG.update({
    'delete_bounds': {'op': 'delete', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {'entity': ENUM(('primitive', 'point'), 'primitive'), 'size': V3((1., 1., 1.), .001, 100),
                                 'center': V3((0., 0., 0.)), 'mode': ENUM(('delete', 'keep'), 'delete')},
                      'controls': [('group', 'text', ''), ('entity', 'menu', P('entity')), ('negate', 'menu', P('mode', {'delete': 'dele', 'keep': 'keep'})),
                                   ('affectnumber', 'scalar', 0), ('affectvolume', 'scalar', 1), ('boundtype', 'menu', 'usebbox'),
                                   ('size', 'tuple', P('size')), ('t', 'tuple', P('center')), ('affectnormal', 'scalar', 0),
                                   ('affectdegenerate', 'scalar', 0), ('keeppoints', 'scalar', 0), ('removegrp', 'scalar', 0)]},
    'crease': {'op': 'crease', 'inputs': 1, 'cost': ('scale', 1), 'params': {'weight': FLOAT(0, 10, 1.)},
               'controls': [('group', 'text', ''), ('op', 'menu', 'set'), ('crease', 'scalar', P('weight')),
                            ('creaseattrib', 'text', 'creaseweight'), ('addcolor', 'scalar', 0)]},
    # input 0 the shape, input 1 rest points, input 2 the same points deformed.
    'point_deform': {'op': 'pointdeform', 'inputs': 3, 'cost': ('first', 1),
                     'params': {'radius': FLOAT(.001, 100, .1), 'min_points': INT(1, 64, 1), 'max_points': INT(1, 200, 100)},
                     'controls': [('group', 'text', ''), ('mode', 'menu', 'capturedeform'), ('radius', 'scalar', P('radius')),
                                  ('minpt', 'scalar', P('min_points')), ('maxpt', 'scalar', P('max_points')),
                                  ('attribs', 'text', '*'), ('delcaptatr', 'scalar', 1)]},
    'poly_stitch': {'op': 'polystitch', 'inputs': 1, 'cost': ('scale', 1), 'params': {'tolerance': FLOAT(0, 1, .002)},
                    'controls': [('stitch', 'text', ''), ('corners', 'text', ''), ('tol3d', 'scalar', P('tolerance')),
                                 ('consolidate', 'scalar', 0), ('findcorner', 'scalar', 0)]},
    'trail_velocity': {'op': 'trail', 'inputs': 1, 'cost': ('scale', 1),
                       'params': {'scale': FLOAT(0, 100, 1.), 'method': ENUM(('backward', 'central', 'forward'), 'central')},
                       'controls': [('result', 'menu', 'velocity'), ('velscale', 'scalar', P('scale')),
                                    ('velapproximation', 'menu', P('method', {'backward': 'Backward Difference',
                                                                              'central': 'Central Difference',
                                                                              'forward': 'Forward Difference'})),
                                    ('computeaccel', 'scalar', 0), ('computeangular', 'scalar', 0), ('matchbyattribute', 'scalar', 0)]},
    'point_replicate': {'op': 'pointreplicate', 'inputs': 1, 'cost': ('scale_param', 'per_point', 0, 1),
                        'params': {'per_point': INT(1, 100, 10), 'shape': ENUM(('box', 'sphere', 'cylinder', 'cone', 'grid', 'circle'), 'sphere'),
                                   'size': V3((.2, .2, .2), .001, 50), 'seed': INT(0, 9999, 0)},
                        'controls': [('group', 'text', ''), ('nptsperpt', 'scalar', P('per_point', float)), ('genfromattrib', 'scalar', 0),
                                     ('shape', 'menu', P('shape')), ('size', 'tuple', P('size')), ('t', 'tuple', [0., 0., 0.]),
                                     ('scale', 'scalar', 1.), ('seed', 'scalar', P('seed', float)), ('keepgeo', 'scalar', 0),
                                     ('docopyattribs', 'scalar', 0), ('donoise', 'scalar', 0), ('newg', 'scalar', 0)]},
    'cluster_points': {'op': 'clusterpoints', 'inputs': 1, 'cost': ('scale', 1),
                       'params': {'clusters': INT(1, 500, 10), 'iterations': INT(1, 200, 50), 'seed': INT(0, 9999, 0),
                                  'as_color': TOGGLE(1)},
                       'controls': [('num_clusters', 'scalar', P('clusters')), ('iterations', 'scalar', P('iterations')),
                                    ('random_seed', 'scalar', P('seed')), ('cluster_output', 'menu', 'clusterpoints'),
                                    ('attrib_name', 'text', 'cluster'), ('buildclusters', 'scalar', 1),
                                    ('color_output', 'menu', P('as_color', {0: 'off', 1: 'color'}))]},
    'shortest_path': {'op': 'findshortestpath', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {'start': INT(0, 1000000, 0), 'end': INT(0, 1000000, 1), 'keep_input': TOGGLE(0)},
                      'controls': [('startpts', 'text', P('start', str)), ('endpts', 'text', P('end', str)),
                                   ('multiplicity', 'menu', 'eachtoany'), ('outputpaths', 'scalar', 1), ('keep', 'scalar', P('keep_input')),
                                   ('enablecost', 'scalar', 0), ('enablecustomcost', 'scalar', 0), ('enableavoidedges', 'scalar', 0)]},
})
# Points, volumes and analysis: fixed attribute and layer names, literal values.
CATALOG.update({
    'point_velocity': {'op': 'pointvelocity', 'inputs': 1, 'cost': ('scale', 1),
                       'params': {'velocity': V3((0., 0., 0.), -100, 100), 'curl_noise': TOGGLE(1), 'curl_scale': FLOAT(0, 100, 1.),
                                  'swirl_size': FLOAT(.01, 100, 1.), 'turbulence': INT(1, 8, 3)},
                       'controls': [('group', 'text', ''), ('init', 'menu', 'reset'), ('addvel', 'scalar', 1),
                                    ('constvel', 'tuple', P('velocity')), ('addcurlnoise', 'scalar', P('curl_noise')),
                                    ('cnscale', 'scalar', P('curl_scale')), ('cnswirlsize', 'scalar', P('swirl_size')),
                                    ('cnturbulence', 'scalar', P('turbulence')), ('doconenoise', 'scalar', 0),
                                    ('addobjectmotion', 'scalar', 0)]},
    # SDF in, points out (inside the surface); feed them into Copy to Points or a VDB from particles.
    'points_from_volume': {'op': 'pointsfromvolume', 'inputs': 1, 'takes': 'volume', 'yields': 'mesh', 'cost': ('declared', 'max_points'),
                           'params': {'separation': FLOAT(.01, 10, .1), 'jitter': FLOAT(0, 1, 0.), 'seed': INT(0, 9999, 0),
                                      'max_points': INT(1, 20000, 5000)},
                           'controls': [('source', 'menu', 'sdf'), ('pointmethod', 'menu', 'dense'), ('particlesep', 'scalar', P('separation')),
                                        ('jitterscale', 'scalar', P('jitter')), ('jitterseed', 'scalar', P('seed', float)),
                                        ('invert', 'scalar', 0), ('dooversampling', 'scalar', 0), ('relaxpoints', 'scalar', 0),
                                        ('doscatter', 'scalar', 0), ('addscale', 'scalar', 0)]},
    # input 0 the polygons, input 1 an SDF: its value at each point becomes the attribute.
    'attrib_from_volume': {'op': 'attribfromvolume', 'inputs': 2, 'takes': ('mesh', 'volume'), 'cost': ('first', 1),
                           'params': {'attribute': ENUM(('dist', 'Cd'), 'dist')},
                           'controls': [('group', 'text', ''), ('field', 'text', ''), ('name', 'text', P('attribute')),
                                        ('type', 'menu', 'float'), ('size', 'scalar', P('attribute', {'dist': 1, 'Cd': 3})),
                                        ('createvarmap', 'scalar', 0), ('monoenable', 'scalar', 0), ('vectorenable', 'scalar', 0)]},
    'vdb_from_particles': {'op': 'vdbfromparticles', 'inputs': 1, 'takes': 'mesh', 'yields': 'volume', 'cost': ('fixed', 1),
                           'voxel_size': 'voxel_size',
                           'params': {'voxel_size': FLOAT(.01, 10, .1), 'radius_scale': FLOAT(.01, 100, 1.)},
                           'controls': [('group', 'text', ''), ('voxelsize', 'scalar', P('voxel_size')), ('useworldspaceunits', 'scalar', 0),
                                        ('radiusscale', 'scalar', P('radius_scale')), ('builddistance', 'scalar', 1),
                                        ('distancename', 'text', 'surface'), ('buildfog', 'scalar', 0), ('footprint', 'menu', 'sphere'),
                                        ('buildmask', 'scalar', 0)]},
    # Lines between nearby points (open curves; feed them into PolyWire).
    'connect_points': {'op': 'connectadjacentpieces', 'inputs': 1, 'cost': ('scale_param', 'max_connections', 0, 2),
                       'params': {'radius': FLOAT(.001, 100, .1), 'max_connections': INT(1, 10, 1)},
                       # Point cloud mode: each point links to at most max_connections neighbours within radius.
                       'controls': [('connecttype', 'menu', 'pointcloud'), ('searchradius', 'scalar', P('radius')),
                                    ('maxconnections', 'scalar', P('max_connections')),
                                    ('maxsearchpoints', 'scalar', P('max_connections')),
                                    ('createlengthattrib', 'scalar', 0), ('relaxpoints', 'scalar', 0)]},
    'graph_color': {'op': 'graphcolor', 'inputs': 1, 'cost': ('scale', 1),
                    'params': {'element': ENUM(('prim', 'point'), 'prim')},
                    'controls': [('type', 'menu', P('element')), ('attrib', 'text', 'color'), ('createworksets', 'scalar', 0),
                                 ('sortoutput', 'scalar', 0)]},
})
# Group-driven and blending SOPs.
CATALOG.update({
    # Distance falloff (0..1) from the points of an upstream group, written to the 'falloff' point attribute.
    'falloff': {'op': 'falloff', 'inputs': 1, 'cost': ('scale', 1),
                'params': {'group': GROUPREF(required=True), 'radius': FLOAT(.001, 1000, 1.),
                           'metric': ENUM(('edge', 'global', 'surface'), 'edge'), 'reverse': TOGGLE(0)},
                'controls': [('group', 'text', P('group')), ('rad', 'scalar', P('radius')), ('distmetric', 'menu', P('metric')),
                             ('outputtype', 'menu', 'normalized'), ('distattr', 'text', 'falloff'), ('reverse', 'scalar', P('reverse')),
                             ('mix', 'menu', 'overwrite'), ('outputgroup', 'scalar', 0), ('outputleadpt', 'scalar', 0),
                             ('outputdist', 'scalar', 0)]},
    # Converts an upstream group to points or primitives; the group keeps its name.
    # Group Expression: one VEX expression (e.g. @P.y > 0) picks the elements; the MCP user approves it like VEX.
    'group_expression': {'op': 'groupexpression', 'inputs': 1, 'cost': ('scale', 1),
                         'params': {'group_name': GROUP_NAME, 'element': ENUM(('point', 'primitive', 'vertex'), 'point'),
                                    'code': ('vex', 4000, None, '')},
                         'controls': [('grouptype', 'menu', P('element')), ('enable1', 'scalar', 1),
                                      ('groupname1', 'text', GROUP_ID), ('mergeop1', 'menu', 'replace'),
                                      ('snippet1', 'text', P('code')), ('vex_cwdpath', 'text', '.')]},
    # Group Transfer: the point and primitive group of input 1 named by 'group' is copied onto the nearest
    # input-0 elements within distance.
    'group_transfer': {'op': 'grouptransfer', 'inputs': 2, 'cost': ('first', 1),
                       'params': {'group': GROUPREF(required=True), 'distance': FLOAT(.0001, 100, .01)},
                       'controls': [('primitives', 'scalar', 1), ('primgroups', 'text', P('group')),
                                    ('points', 'scalar', 1), ('pointgroups', 'text', P('group')),
                                    ('edges', 'scalar', 0), ('edgegroups', 'text', ''),
                                    ('primnameprefix', 'text', ''), ('pointnameprefix', 'text', ''),
                                    ('edgenameprefix', 'text', ''), ('groupnameconflict', 'text', 'overwrite'),
                                    ('keepifempty', 'scalar', 1), ('threshold', 'scalar', 1),
                                    ('thresholddist', 'scalar', P('distance'))]},
    # Group Delete / Group Rename take away the group of an upstream group node; later readers must not use it.
    'group_delete': {'op': 'groupdelete', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'group': GROUPREF(required=True)},
                     'controls': [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'),
                                  ('group1', 'text', P('group')), ('removegrp', 'scalar', 0)]},
    'group_rename': {'op': 'grouprename', 'inputs': 1, 'cost': ('scale', 1),
                     'params': {'group': GROUPREF(required=True), 'group_name': GROUP_NAME},
                     'controls': [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'),
                                  ('group1', 'text', P('group')), ('newname1', 'text', GROUP_ID)]},
    'group_promote': {'op': 'grouppromote', 'inputs': 1, 'cost': ('scale', 1),
                      'params': {'group': GROUPREF(required=True), 'to': ENUM(('points', 'prims'), 'points'), 'only_full': TOGGLE(0)},
                      'controls': [('enable1', 'scalar', 1), ('fromtype1', 'menu', 'auto'),
                                   ('totype1', 'menu', P('to')), ('group1', 'text', P('group')), ('newname1', 'text', ''),
                                   ('preserve1', 'scalar', 0), ('onlyfull1', 'scalar', P('only_full')), ('toattrib1', 'scalar', 0)]},
    # input 0 the base shape, input 1 a target with the same points; weight 1 reaches the target.
    'blend_shape': {'op': 'blendshapes::2.0', 'inputs': 2, 'cost': ('first', 1),
                    'params': {'weight': FLOAT(-2, 2, .5)},
                    'controls': [('group', 'text', ''), ('diff', 'scalar', 1), ('doslerp', 'scalar', 0), ('attribs', 'text', 'P'),
                                 ('blend0', 'scalar', 0.), ('blend1', 'scalar', P('weight'))]},
})
# Metaballs: they flow only between metaball / meta_merge and become polygons with meta_to_mesh.
CATALOG.update({
    'metaball': {'op': 'metaball', 'inputs': 0, 'yields': 'meta', 'cost': ('fixed', 1),
                 'params': {'radius': V3((1., 1., 1.), .01, 50), 'center': V3((0., 0., 0.)), 'weight': FLOAT(-10, 10, 2.)},
                 'controls': [('rad', 'tuple', P('radius')), ('t', 'tuple', P('center')), ('r', 'tuple', [0., 0., 0.]),
                              ('metaweight', 'scalar', P('weight')), ('kernel', 'text', 'wyvill')]},
    'meta_merge': {'op': 'merge', 'inputs': 2, 'takes': 'meta', 'yields': 'meta', 'cost': ('fixed', 1), 'params': {}, 'controls': []},
    'meta_to_mesh': {'op': 'convertmeta', 'inputs': 1, 'takes': 'meta', 'cost': ('fixed', 20000),
                     'params': {'lod': FLOAT(.1, 4, 1.)},
                     'controls': [('group', 'text', ''), ('lod', 'scalar', P('lod')), ('buildpolysoup', 'scalar', 0)]},
})
# Tetrahedral meshes: they flow only from tetrahedralize to tet_surface, which returns polygons.
CATALOG.update({
    # Measured on 17.5.460: quality refinement adds at most max_steiner points; without it a few points are still
    # added (266 -> 270 on a sphere), so the projection doubles the input before adding max_steiner.
    'tetrahedralize': {'op': 'tetrahedralize::2.0', 'inputs': 1, 'takes': 'mesh', 'yields': 'tet', 'cost': ('add_param', 'max_steiner', 2),
                       'params': {'quality': TOGGLE(1), 'radius_edge': FLOAT(1.05, 4, 1.5), 'min_dihedral': FLOAT(0, 18, 10.),
                                  'max_steiner': INT(0, 5000, 500)},
                       'controls': [('group', 'text', ''), ('remove', 'scalar', 1), ('mode', 'menu', 'conform'),
                                    ('output', 'menu', 'tetrahedra'), ('keepprims', 'scalar', 0), ('usequality', 'scalar', P('quality')),
                                    ('radedgetol', 'scalar', P('radius_edge')), ('mindihedralang', 'scalar', P('min_dihedral')),
                                    ('useuniformmaxsize', 'scalar', 0), ('usetargetsizeattrib', 'scalar', 0), ('usemaxsizeattrib', 'scalar', 0),
                                    ('usemaxiter', 'scalar', 0), ('usemaxsteiner', 'scalar', 1), ('maxsteiner', 'scalar', P('max_steiner'))]},
    # The outer triangles of a tetrahedral mesh.
    'tet_surface': {'op': 'tetrasurface', 'inputs': 1, 'takes': 'tet', 'cost': ('scale', 1),
                    'params': {}, 'controls': [('buildpolysoup', 'scalar', 0)]},
})
# Clouds: a fog volume ('density') from polygons; vdb_to_mesh with a small positive isovalue shows it.
CATALOG.update({
    'cloud': {'op': 'cloud', 'inputs': 1, 'takes': 'mesh', 'yields': 'volume', 'cost': ('fixed', 1),
              'voxel_size': 'voxel_size',
              'params': {'voxel_size': FLOAT(.01, 10, .1), 'density': FLOAT(.1, 100, 10.), 'smoothing': INT(0, 10, 1)},
              'controls': [('input', 'menu', '0'), ('useworldspaceunits', 'scalar', 0), ('uniformsamples', 'menu', 'size'),
                           ('divsize', 'scalar', P('voxel_size')),
                           ('exteriorbandvoxels', 'scalar', 2), ('interiorbandvoxels', 'scalar', 2),
                           ('densitymultiplier', 'scalar', P('density')), ('smoothiterations', 'scalar', P('smoothing')),
                           ('fillsourcegeo', 'scalar', 0), ('addsecondary', 'scalar', 0), ('visshapes', 'scalar', 0)]},
    # Erodes and advects a cloud's density with fixed-time noise.
    'cloud_noise': {'op': 'cloudnoise', 'inputs': 1, 'takes': 'volume', 'yields': 'volume', 'cost': ('scale', 1),
                    'params': {'amount': FLOAT(0, 2, .1), 'element_size': FLOAT(.01, 10, .6), 'octaves': INT(1, 8, 4),
                               'offset': V3((0., 0., 0.)), 'advect': FLOAT(0, 2, .1)},
                    'controls': [('spatialscale', 'scalar', 1.), ('noiseamount', 'scalar', P('amount')), ('noisetype', 'text', 'snoise'),
                                 ('noiseoctaves', 'scalar', P('octaves')), ('noiseelementsize', 'scalar', P('element_size')),
                                 ('noiseoffset', 'tuple', P('offset')), ('advectnoise', 'scalar', 1), ('advectamp', 'scalar', P('advect')),
                                 ('time', 'scalar', 0.), ('usenoisemask', 'scalar', 0), ('upvectorfalloff', 'scalar', 0)]},
})
# NURBS surfaces: they flow only between nurbs_* nodes; a NURBS "point" is a control vertex.
# Convert's level of detail does not depend on surface size; measured on 17.5.460 (grids, spheres and tubes of
# 4-64 rows, lod 0.05-2) the polygon points stay within CVs * (1 + 11 * lod)^2, worst a 2x12 tube at 61% of it.
NURBS_COMMON = [('type', 'menu', 'nurbs'), ('surftype', 'menu', 'quads'), ('orderu', 'scalar', 4), ('orderv', 'scalar', 4),
                ('r', 'tuple', [0., 0., 0.])]
CATALOG.update({
    'nurbs_sphere': {'op': 'sphere', 'inputs': 0, 'yields': 'nurbs', 'cost': ('params', 'rows', 'cols'),
                     'params': {'radius': V3((1., 1., 1.), .01, 50), 'center': V3((0., 0., 0.)),
                                'rows': INT(4, 64, 13), 'cols': INT(4, 64, 24)},
                     'controls': NURBS_COMMON + [('rad', 'tuple', P('radius')), ('t', 'tuple', P('center')), ('scale', 'scalar', 1.),
                                                 ('rows', 'scalar', P('rows')), ('cols', 'scalar', P('cols'))]},
    'nurbs_tube': {'op': 'tube', 'inputs': 0, 'yields': 'nurbs', 'cost': ('params', 'rows', 'cols'),
                   'params': {'radius': ('v2', .01, 50, [1., 1.]), 'height': FLOAT(.01, 100, 1.), 'center': V3((0., 0., 0.)),
                              'rows': INT(4, 64, 4), 'cols': INT(4, 64, 12)},
                   'controls': NURBS_COMMON + [('rad', 'tuple', P('radius')), ('height', 'scalar', P('height')),
                                               ('t', 'tuple', P('center')), ('radscale', 'scalar', 1.), ('cap', 'scalar', 0),
                                               ('rows', 'scalar', P('rows')), ('cols', 'scalar', P('cols'))]},
    'nurbs_grid': {'op': 'grid', 'inputs': 0, 'yields': 'nurbs', 'cost': ('params', 'rows', 'cols'),
                   'params': {'size': ('v2', .01, 100, [4., 4.]), 'center': V3((0., 0., 0.)),
                              'rows': INT(4, 64, 6), 'cols': INT(4, 64, 6)},
                   'controls': NURBS_COMMON + [('size', 'tuple', P('size')), ('t', 'tuple', P('center')), ('orient', 'menu', 'zx'),
                                               ('rows', 'scalar', P('rows')), ('cols', 'scalar', P('cols'))]},
    # Inserts 'count' isoparms in U and V across the whole surface.
    'nurbs_refine': {'op': 'refine', 'inputs': 1, 'takes': 'nurbs', 'yields': 'nurbs', 'cost': ('scale_param', 'count', 1, 1),
                     'params': {'count': INT(1, 8, 1)},
                     'controls': [('group', 'text', ''), ('firstu', 'scalar', 1), ('secondu', 'scalar', 1), ('firstv', 'scalar', 1),
                                  ('secondv', 'scalar', 1), ('domainu1', 'scalar', 0.), ('domainu2', 'scalar', 1.),
                                  ('domainv1', 'scalar', 0.), ('domainv2', 'scalar', 1.), ('refineu', 'scalar', P('count')),
                                  ('refinev', 'scalar', P('count'))]},
    'nurbs_to_mesh': {'op': 'convert', 'inputs': 1, 'takes': 'nurbs', 'cost': ('nurbs_lod', 'lod'),
                      'params': {'lod': FLOAT(.05, 2, .25)},
                      'controls': [('group', 'text', ''), ('fromtype', 'menu', 'all'), ('totype', 'menu', 'poly'),
                                   ('surftype', 'menu', 'quads'), ('lodu', 'scalar', P('lod')), ('lodv', 'scalar', P('lod')),
                                   ('lodtrim', 'scalar', 1.), ('new', 'scalar', 0), ('interphull', 'scalar', 0)]},
})
# Surface editing SOPs.
CATALOG.update({
    # Pushes an upstream group along its normals with a soft falloff; needs point normals (put normal upstream).
    'soft_peak': {'op': 'softpeak', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'group': GROUPREF(required=True), 'distance': FLOAT(-100, 100, .5), 'radius': FLOAT(.001, 1000, 1.),
                             'falloff': ENUM(('linear', 'quadratic', 'cubic', 'meta'), 'cubic'),
                             'metric': ENUM(('edges', 'global', 'surface'), 'surface')},
                  'controls': [('group', 'text', P('group')), ('dist', 'scalar', P('distance')), ('rad', 'scalar', P('radius')),
                               ('type', 'menu', P('falloff')), ('distmetric', 'menu', P('metric')), ('applyrolloff', 'scalar', 0),
                               ('distattr', 'text', ''), ('leadptattr', 'text', ''), ('kernel', 'text', 'wyvill'),
                               ('leadnml', 'scalar', 1), ('updatenmls', 'scalar', 0), ('updateaffectednmls', 'scalar', 1)]},
    # Cuts both inputs along their intersection lines and stitches them into one triangulated mesh.
    'intersection_stitch': {'op': 'intersectionstitch', 'inputs': 2, 'cost': ('scale', 2),
                            'params': {'tolerance': FLOAT(0, 1, .01)},
                            'controls': [('agroup', 'text', ''), ('bgroup', 'text', ''), ('useproxtol', 'scalar', 1),
                                         ('proxtol', 'scalar', P('tolerance')), ('splitcurves', 'scalar', 1),
                                         ('keeppointattribs', 'scalar', 1), ('inputnumattrib', 'text', 'sourceinput'),
                                         ('primnumattrib', 'text', 'sourceprim'), ('primuvwattrib', 'text', 'sourceprimuv')]},
    # Rotates shared edges between triangles (triangulate first).
    'edge_flip': {'op': 'edgeflip', 'inputs': 1, 'cost': ('scale', 1),
                  'params': {'cycles': INT(1, 10, 1)},
                  'controls': [('group', 'text', ''), ('cycles', 'scalar', P('cycles')), ('cycleattribs', 'scalar', 0)]},
})
# For-each loops (Block Begin / Block End).  The two nodes name each other by node id, and
# schema.check_loops keeps the body linear, so the usual projection still bounds every cook.
NODE_NAME = ('text', 24, r'^[a-z][a-z0-9_]{0,23}\Z', '')
LOOP_MODE = ENUM(('piece', 'feedback'), 'piece')
CATALOG.update({
    'loop_begin': {'op': 'block_begin', 'inputs': 1, 'cost': ('scale', 1),
                   'params': {'end': NODE_NAME, 'mode': LOOP_MODE},
                   'controls': [('method', 'menu', P('mode')), ('blockpath', 'text', P('end', lambda v: '../' + v))]},
    # mode piece: run the body once per connected piece (the prim 'class' attribute of an upstream connectivity
    # node) and merge; pieces share no points, so splitting keeps the point count.  mode feedback: run it
    # 'iterations' times on its own output.
    'loop_end': {'op': 'block_end', 'inputs': 1, 'cost': ('scale', 1),
                 'params': {'begin': ('groupref', ('loop_begin',), 'required', ''), 'mode': LOOP_MODE,
                            'iterations': INT(1, 50, 4)},
                 'controls': [('blockpath', 'text', P('begin', lambda v: '../' + v)),
                              ('templatepath', 'text', P('begin', lambda v: '../' + v)),
                              ('itermethod', 'menu', P('mode', {'piece': 'pieces', 'feedback': 'count'})),
                              ('method', 'menu', P('mode', {'piece': 'merge', 'feedback': 'feedback'})),
                              ('iterations', 'scalar', P('iterations')), ('class', 'menu', 'primitive'),
                              ('useattrib', 'scalar', 1),
                              ('attrib', 'text', 'class'), ('usemaxiter', 'scalar', 0), ('dosinglepass', 'scalar', 0),
                              ('multithread', 'scalar', 0)]},
})
# Measured point counts in Houdini 17.5.460 (largest offered difficulty; scale does not change them).
TEST_SHAPE_POINTS = {'testgeometry_rubbertoy': 12874, 'testgeometry_pighead': 2886,
                     'testgeometry_squab': 5015, 'testgeometry_shaderball': 5418}

GENERATORS = tuple(sorted(k for k, v in CATALOG.items() if v['inputs'] == 0))
LABS_KINDS = tuple(sorted(k for k, v in CATALOG.items() if v.get('labs')))


def resolve(value, params, node_id=None):
    if is_ref(value):
        _, key, table = value
        if key == '@id':
            return node_id
        if key == '@group':
            return params.get('group_name') or node_id
        if table is None:
            return params[key]
        return table(params[key]) if callable(table) else table[params[key]]
    if isinstance(value, list):
        return [resolve(v, params, node_id) for v in value]
    return value


def controls(kind, params, node_id=None):
    return [(name, mode, resolve(value, params, node_id)) for name, mode, value in CATALOG[kind]['controls']]


def check_params(kind, params):
    for key in CATALOG[kind].get('nonzero', ()):
        if sum(c * c for c in params[key]) < 1e-6:
            raise ValueError('Direction must be nonzero: ' + kind + '/' + key)
    if kind == 'group_every' and params['take'] >= params['every']:
        raise ValueError('group_every must take fewer than every elements')
    if kind == 'attribpromote' and params['from'] == params['to']:
        raise ValueError('attribpromote needs two different classes')
    if kind == 'polybridge' and params['source'] == params['target']:
        raise ValueError('Bridge source and target groups must differ')
    if kind == 'hf_remap' and params['input_min'] >= params['input_max']:
        raise ValueError('hf_remap needs input_min below input_max')
    if kind == 'attribdelete':
        names = ' '.join(params[c] for c in ('point', 'primitive', 'vertex', 'detail')).split()
        if not names or any(n in PROTECTED_ATTRIBS for n in names):
            raise ValueError('attribdelete names at least one attribute and never P')
    if kind == 'attribcreate' and params['type'] == 'int' and any(v != int(v) for v in params['value']):
        raise ValueError('An int attribute takes whole-number values')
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
    if name == 'test_shape':
        return TEST_SHAPE_POINTS[rule[1]]
    if name == 'text':
        return len(params[rule[1]]) * rule[2]
    if name == 'cube':
        return rule[2] * params[rule[1]] ** 3
    if name == 'words':
        return len(params[rule[1]].split())
    if name == 'nurbs_lod':
        return int(math.ceil(total * (1 + 11 * params[rule[1]]) ** 2))
    if name == 'add_param':
        return total * rule[2] + params[rule[1]]
    if name == 'declared':
        return params[rule[1]]
    if name == 'heightfield':
        # center sampling: one voxel per grid_spacing along each side, rounded up.
        size, spacing = params[rule[1]], params[rule[2]]
        return int(math.ceil(size[0] / spacing - 1e-9)) * int(math.ceil(size[1] / spacing - 1e-9))
    if name == 'param_scale':
        return params[rule[1]] * rule[2]
    if name == 'first_sq':
        return int(math.ceil(inputs[0] * params[rule[1]] ** 2)) + 1
    if name == 'pow':
        return total * rule[2] ** params[rule[1]]
    if name == 'patch':
        # Planar patches mesh the bounding rectangle at edge_length; measured up to 1.7x on 17.5.460.
        size, edge = params[rule[1]], params[rule[2]]
        return int(2 * (size[0] / edge + 2) * (size[1] / edge + 2))
    if name == 'pow4':
        return total * 4 ** params[rule[1]]
    if name == 'rbd':
        # Measured on 17.5.460: each scatter point yields about five cells of <= 70 points; cut faces duplicate input
        # points.  Chipping is left off because its detail size is absolute, so its point count grows with object size.
        return (inputs[0] + 120 * params[rule[1]]) * 2
    if name == 'first':
        return inputs[0] * rule[1]
    if name == 'voronoi':
        # Each cell is a convex piece (<= 40 points) and cut surfaces duplicate input points.
        return (inputs[0] + 40 * inputs[1]) * 2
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
