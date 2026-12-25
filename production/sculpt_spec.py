"""Sculpting nodes of sop_graph_job, as data: what a request may say, and the fixed subnet each node becomes.

  sculpt          a list of brush strokes, each a path on the surface with a radius and a strength
  sculpt_mirror   copies what was done on one side to the other (input 0 after, input 1 before)
  voxel_build     adds, takes away or intersects two shapes as volumes, rounded where they meet
  voxel_remesh    welds everything into one even mesh (like DynaMesh)
  sculpt_detail   wrinkles, pores, weave, noise or an image as fine relief; the bake block draws it per texel
  uv_auto         seams, unfolding and packing in one node; seed and tries make other patterns and keep the best

sculpt_build.py checks the cooked nodes and writes the report.  Python 2.7 and 3, no Houdini imports.
"""
import math

import sculpt_vex as vex
from input_errors import InputError, at, shown
from sop_catalog import GROUP_MAKERS, VOXEL_LIMIT

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)

BRUSHES = ('raise', 'clay', 'clay_buildup', 'move', 'dig', 'smooth', 'pinch', 'inflate', 'groove', 'mask', 'unmask')
LAYING = ('raise', 'clay', 'clay_buildup', 'dig', 'inflate', 'groove')
FLAT = ('clay', 'clay_buildup')                  # falloff flat unless the request says otherwise
SHARES = ('smooth', 'pinch', 'move', 'mask', 'unmask')   # their strength is a share, 0-1; the others are metres
# key: (kind, lo, hi, default); a default of None must be given
STROKE = {'brush': ('enum', BRUSHES, None, None), 'radius': ('float', .0005, 50, None), 'strength': ('float', 0, 10, None),
          'falloff': ('enum', ('smooth', 'sharp', 'flat'), None, 'smooth'), 'taper': ('float', 0, 1, 0.),
          'mask': ('enum', ('off', 'inside', 'outside'), None, 'off'), 'snap': ('int', 0, 1, 1), 'through': ('int', 0, 1, 0),
          'iterations': ('int', 1, 50, 10)}
MAX_STROKES = 40
MAX_PATH = 32
MAX_STROKE_POINTS = 400   # path points of all strokes of one node
LIMIT_M = 1000
AXES = ('none', 'x', 'y', 'z')
MAX_BAND = 20             # voxels a volume may reach beyond its surface
IMAGES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.exr', '.hdr', '.rat', '.pic')
IMAGE = r'^$|^[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}$'
VOXEL = {'voxel_size': ('float', .0005, 10, .05), 'grow': ('float', -5, 5, 0.), 'smooth': ('int', 0, 20, 0),
         'close_holes': ('int', 0, 1, 1), 'adaptivity': ('float', 0, 1, 0.), 'max_points': ('int', 1, 20000, 20000)}
PARAMS = {
    'sculpt': {'strokes': ('strokes', None, None, []), 'symmetry': ('enum', AXES, None, 'none'),
               'symmetry_origin': ('float', -50, 50, 0.), 'mask_group': ('groupref', GROUP_MAKERS, 'optional', ''),
               'mask_falloff': ('float', 0, 5, 0.)},
    'sculpt_mirror': {'axis': ('enum', AXES[1:], None, 'x'), 'origin': ('float', -50, 50, 0.),
                      'from_side': ('enum', ('positive', 'negative'), None, 'positive')},
    'voxel_build': dict(VOXEL, operation=('enum', ('add', 'subtract', 'intersect'), None, 'add'), blend=('float', 0, 5, 0.)),
    'voxel_remesh': dict(VOXEL),
    'sculpt_detail': {'pattern': ('enum', ('wrinkles', 'pores', 'weave', 'noise', 'image'), None, 'noise'),
                      'size': ('float', .0001, 50, .05), 'depth': ('float', -1, 1, .005), 'seed': ('int', 0, 999, 0),
                      'direction': ('v3', -1, 1, [1., 0., 0.]), 'coords': ('enum', ('position', 'uv'), None, 'position'),
                      'image': ('text', 96, IMAGE, ''), 'mask': ('enum', ('off', 'inside', 'outside'), None, 'off')},
    'uv_auto': {'merge_threshold': ('float', 0, 1, .3), 'method': ('enum', ('scp', 'abf'), None, 'scp'),
                'padding': ('int', 0, 64, 4), 'seed': ('int', 0, 9999, 0), 'tries': ('int', 1, 8, 1)}}
KINDS = tuple(sorted(PARAMS))
INPUTS = {'sculpt': 1, 'sculpt_mirror': 2, 'voxel_build': 2, 'voxel_remesh': 1, 'sculpt_detail': 1, 'uv_auto': 1}
VOXEL_KINDS = ('voxel_build', 'voxel_remesh')


# ---- request ------------------------------------------------------------------------------------------------------

def _number(value, kind, lo, hi):
    from schema import number
    try:
        return number(value, kind, lo, hi)
    except ValueError as error:
        raise InputError('', str(error), allowed_min=lo, allowed_max=hi)


def _stroke(item):
    allowed = set(STROKE) | set(('path',))
    if not isinstance(item, dict) or set(item) - allowed:
        raise ValueError('a stroke takes %s' % ', '.join(sorted(allowed)))
    out = {}
    for key in sorted(STROKE):
        kind, lo, hi, default = STROKE[key]
        if key == 'falloff' and item.get('brush') in FLAT:
            default = 'flat'
        value = item.get(key, default)
        if value is None:
            raise InputError('.' + key, 'is required: a stroke needs brush, path, radius and strength')
        try:
            if kind == 'enum':
                if not isinstance(value, STRINGS) or value not in lo:
                    raise ValueError('needs one of %s, got %s' % (', '.join(lo), shown(value)))
                out[key] = str(value)
            else:
                out[key] = _number(value, kind, lo, hi)
        except ValueError as error:
            raise at('.' + key, error)
    if out['brush'] in SHARES and out['strength'] > 1:
        raise InputError('.strength', 'is a share from 0 to 1 for the brush %s (metres only for %s)'
                         % (out['brush'], ', '.join(LAYING)), allowed_min=0, allowed_max=1)
    path = item.get('path')
    if type(path) is not list or not 1 <= len(path) <= MAX_PATH:
        raise InputError('.path', 'needs a list of 1 to %d points [x, y, z] in metres; one point is a single dab' % MAX_PATH)
    if out['brush'] == 'move' and len(path) != 2:
        raise InputError('.path', 'needs exactly two points for the brush move: where it grabs and where that place goes')
    if out['brush'] == 'move' and out['taper'] > 0:
        raise InputError('.taper', 'is for strokes along a path, not for the brush move')
    out['path'] = []
    for i, point in enumerate(path):
        if type(point) is not list or len(point) != 3:
            raise InputError('.path[%d]' % i, 'needs [x, y, z] in metres')
        try:
            out['path'].append([_number(c, 'float', -LIMIT_M, LIMIT_M) for c in point])
        except ValueError as error:
            raise at('.path[%d]' % i, error)
    return out


def check_strokes(value):
    if type(value) is not list or len(value) > MAX_STROKES:
        raise ValueError('strokes needs a list of at most %d strokes; chain a second sculpt node for more' % MAX_STROKES)
    out = []
    for i, item in enumerate(value):
        try:
            out.append(_stroke(item))
        except ValueError as error:
            raise at('[%d]' % i, error)
    if sum(len(s['path']) for s in out) > MAX_STROKE_POINTS:
        raise ValueError('the strokes of one node have at most %d path points together' % MAX_STROKE_POINTS)
    return out


def band(p):
    """Voxels the volume must reach on each side of its surface."""
    return 3 + int(math.ceil(max(p.get('blend', 0), abs(p['grow'])) / p['voxel_size'] - 1e-9))


def check(kind, p):
    if kind == 'sculpt':
        if not p['strokes'] and not p['mask_group']:
            raise ValueError('sculpt needs strokes (or a mask_group, to make a mask for later nodes)')
        if p['mask_falloff'] > 0 and not p['mask_group']:
            raise ValueError('mask_falloff fades out around mask_group: name an upstream group node there')
    if kind in VOXEL_KINDS and band(p) > MAX_BAND:
        raise ValueError('blend and grow reach at most %d voxels: raise voxel_size to at least %.4g'
                         % (MAX_BAND - 3, max(p.get('blend', 0), abs(p['grow'])) / (MAX_BAND - 3)))
    if kind == 'sculpt_detail':
        if p['depth'] == 0:
            raise ValueError('depth 0 changes nothing')
        if (p['pattern'] == 'image') != bool(p['image']):
            raise ValueError('image names a picture of the import folder, for pattern image only')
        if p['image'] and ('..' in p['image'] or p['image'].lower().startswith('job_') or not p['image'].lower().endswith(IMAGES)):
            raise ValueError('image needs a file name of the import folder ending in ' + ', '.join(IMAGES))
        if p['coords'] == 'uv' and p['pattern'] not in ('weave', 'image'):
            raise ValueError('coords uv is for the patterns weave and image; the others follow the position')
        if sum(c * c for c in p['direction']) < 1e-6:
            raise ValueError('direction must be nonzero')


def output_points(kind, params, inputs):
    """Projected points; inputs maps slot -> projected points."""
    if kind == 'sculpt_mirror' and inputs[0] != inputs[1]:
        raise ValueError('sculpt_mirror inputs 0 and 1 are the same shape after and before the change: they project %d and %d '
                         'points' % (inputs[0], inputs[1]))
    return params['max_points'] if kind in VOXEL_KINDS else inputs[0]


def images(nodes):
    """Import files the detail nodes read."""
    return [n['params']['image'] for n in nodes if n['type'] == 'sculpt_detail' and n['params']['image']]


def uses_mask(p):
    return bool(p['mask_group']) or any(s['mask'] != 'off' or s['brush'] in ('mask', 'unmask') for s in p['strokes'])


def strokes_schema():
    props = {}
    for key, (kind, lo, hi, default) in STROKE.items():
        props[key] = {'type': 'string', 'enum': list(lo)} if kind == 'enum' else \
            {'type': 'integer' if kind == 'int' else 'number', 'minimum': lo, 'maximum': hi}
        if default is not None and key != 'falloff':  # falloff: the default depends on the brush
            props[key]['default'] = default
    notes = {
        'brush': 'raise: build up along the surface direction of the path; clay: lay a flat strip that fills hollows first and '
                 'leaves what stands higher; clay_buildup: lay strips that add up where the path runs back over itself, for rough '
                 'volume; move: grab the surface at path[0] and drag it to path[1], everything within radius follows softly; dig: the reverse; inflate: each point along its own '
                 'normal; smooth: even out; pinch: pull towards the path; groove: a narrow cut that also pinches (falloff sharp '
                 'is best); mask / unmask: paint the area that later strokes with mask inside / outside obey',
        'radius': 'm around the path; use at least 2-3 edge lengths of the mesh',
        'strength': 'm at the middle for raise, clay, clay_buildup (one pass), dig, inflate and groove; a share 0-1 for smooth, pinch, '
                    'mask, unmask and move (1: all the way)',
        'falloff': 'from the path to the radius: smooth (round; the default), sharp (pointed), flat (a plateau with a soft border; default of clay and '
                   'clay_buildup)',
        'taper': 'share of the path over which the stroke fades in and out (1: strongest only in the middle)',
        'mask': 'inside: only where the mask is painted; outside: only where it is not; off: everywhere',
        'snap': '1 lays the path on the surface, so its points only need to be near it',
        'through': '1 also moves surfaces facing away from the path (the far side of a thin part)',
        'iterations': 'brush smooth: rounds'}
    for key, note in notes.items():
        props[key]['description'] = note
    point = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    props['path'] = {'type': 'array', 'items': point, 'minItems': 1, 'maxItems': MAX_PATH,
                     'description': 'points [x, y, z] in m, joined by a smooth curve; one point is a single dab'}
    return {'type': 'array', 'maxItems': MAX_STROKES, 'description': 'Strokes, done in this order.',
            'items': {'type': 'object', 'additionalProperties': False, 'required': ['brush', 'path', 'radius', 'strength'],
                      'properties': props}}


def hints(index, node, above):
    """Requests that pass but probably do not do what was meant; above: the upstream nodes."""
    p, out = node['params'], []
    say = lambda key, text: out.append({'path': 'nodes[%d].params.%s' % (index, key), 'hint': text})
    painted = lambda n: n['type'] == 'sculpt' and uses_mask(n['params'])
    if node['type'] == 'sculpt':
        ready = bool(p['mask_group']) or any(painted(n) for n in above)
        outside = [n for n in above if n['type'] in ('file_import', 'job_output', 'user_hda0', 'user_hda1', 'user_hda2')]
        for i, stroke in enumerate(p['strokes']):
            if stroke['mask'] == 'inside' and not ready and not outside:
                say('strokes[%d].mask' % i, 'nothing is masked yet, so mask inside leaves everything as it is: paint with brush '
                                            'mask in an earlier stroke, or give mask_group')
            ready = ready or stroke['brush'] == 'mask'
            if stroke['strength'] == 0:
                say('strokes[%d].strength' % i, 'strength 0 does nothing')
            if stroke['brush'] in LAYING and stroke['strength'] > stroke['radius']:
                say('strokes[%d].strength' % i, 'strength is in metres and larger than the radius: this makes a spike; repeat '
                                                'softer strokes, or voxel_remesh between two sculpt nodes')
            if stroke['brush'] == 'move' and math.sqrt(sum((a - b) ** 2 for a, b in zip(*stroke['path']))) * stroke['strength'] > stroke['radius']:
                say('strokes[%d].path' % i, 'drags further than the radius: the border stretches or folds; use a larger radius, or '
                                            'several shorter moves with voxel_remesh between them')
    if node['type'] == 'sculpt_detail' and abs(p['depth']) > p['size']:
        say('depth', 'deeper than the pattern is wide: this folds the surface; try a tenth to a quarter of size')
    return out


# ---- subnets ------------------------------------------------------------------------------------------------------

def _wrangle(name, over, code, links):
    return (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)


def _delete(name, link, point='', vertex='', detail='', prim=''):
    return (name, 'attribdelete', [('ptdel', 'text', point), ('vtxdel', 'text', vertex), ('primdel', 'text', prim),
                                   ('dtldel', 'text', detail)], [(0, link, 0)])


def stroke_names(i):
    return 'path%d' % (i + 1), 'stroke%d' % (i + 1), 'even%d' % (i + 1)


def _sculpt(p):
    nodes, last = [], 'IN'
    if uses_mask(p):
        if p['mask_group']:
            nodes.append(_wrangle('chosen', 'point', vex.fill(vex.CHOSEN, GROUP=str(p['mask_group'])), [(0, 'IN', 0)]))
            last = 'chosen'
        nodes.append(_wrangle('mask', 'point', vex.fill(vex.START_MASK, GROUPED=int(bool(p['mask_group'])),
                                                        FALLOFF=float(p['mask_falloff'])), [(0, last, 0)]))
        last = 'mask'
        if p['mask_group']:
            nodes.append(('ungroup', 'groupdelete', [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'),
                                                     ('group1', 'text', 'sc_chosen'), ('removegrp', 'scalar', 0)], [(0, 'mask', 0)]))
            last = 'ungroup'
    axis = None if p['symmetry'] == 'none' else 'xyz'.index(p['symmetry'])
    for i, stroke in enumerate(p['strokes']):
        path, name, even = stroke_names(i)
        nodes += [_wrangle(path, 'detail', vex.path_code(stroke, axis, p['symmetry_origin']), [(0, last, 0)]),
                  _wrangle(name, 'point', vex.stroke_code(stroke, axis), [(0, path, 0)])]
        last = name
        if stroke['brush'] == 'smooth':
            nodes.append(_wrangle(even, 'detail', vex.smooth_code(stroke), [(0, name, 0)]))
            last = even
    return nodes + [_delete('clean', last, 'N sc_*', 'N', 'sc_*')]


def _voxel(kind, p):
    size, reach = float(p['voxel_size']), band(p)
    nodes, sides = [], (('a', 0), ('b', 1)) if kind == 'voxel_build' else (('a', 0),)
    for name, slot in sides:
        feed = ('IN', slot)
        if p['close_holes']:
            nodes.append((name + '_closed', 'polyfill', [('group', 'text', ''), ('fillmode', 'menu', 'tris'), ('subdivtoggle', 'scalar', 0)],
                          [(0, 'IN', slot)]))
            feed = (name + '_closed', 0)
        nodes.append((name, 'vdbfrompolygons', [
            ('voxelsize', 'scalar', size), ('group', 'text', ''), ('builddistance', 'scalar', 1), ('distancename', 'text', 'surface'),
            ('buildfog', 'scalar', 0), ('useworldspaceunits', 'scalar', 0), ('exteriorbandvoxels', 'scalar', reach),
            ('interiorbandvoxels', 'scalar', reach), ('fillinterior', 'scalar', 0)], [(0,) + feed]))
    last = 'a'
    if kind == 'voxel_build':
        nodes.append(('joined', 'vdbcombine', [
            ('agroup', 'text', ''), ('bgroup', 'text', ''), ('collation', 'text', 'pairs'), ('resample', 'menu', 'btoa'),
            ('operation', 'menu', {'add': 'sdfunion', 'subtract': 'sdfdifference', 'intersect': 'sdfintersect'}[p['operation']])],
            [(0, 'a', 0), (1, 'b', 0)]))
        last = 'joined'
        if p['blend'] > 0:
            nodes.append(('blend', 'volumewrangle', [('snippet', 'text', vex.blend_code(p))], [(0, 'joined', 0), (1, 'a', 0), (2, 'b', 0)]))
            last = 'blend'
    if p['smooth']:
        nodes.append(('even', 'vdbsmoothsdf', [('group', 'text', ''), ('mask', 'scalar', 0), ('operation', 'text', 'meancurvature'),
                                               ('radius', 'scalar', 1), ('iterations', 'scalar', p['smooth']),
                                               ('useworldspaceunits', 'scalar', 0)], [(0, last, 0)]))
        last = 'even'
    nodes.append(('mesh', 'convertvdb', [('group', 'text', ''), ('conversion', 'menu', 'poly'), ('isovalue', 'scalar', float(p['grow'])),
                                         ('adaptivity', 'scalar', float(p['adaptivity'])), ('computenormals', 'scalar', 0)], [(0, last, 0)]))
    return nodes + [_delete('clean', 'mesh', 'N', 'N', '*')]


UV_LEFTOVERS = 'curvature coverage numnonpacked'   # attributes uvautoseam and uvlayout leave behind; a GLB would carry them


# What the seeds 1, 2, ... change, in turn: merge_threshold by this much, rotation step, alignment, the other way to unfold,
# and the order the islands are laid out in.  Seed 0 is the settings as given.  Simple hard shapes mostly change with the
# threshold, round ones also with the wobble.  uvlayout only looks at its random seed when it has more than one iteration.
UV_SHIFTS = (.1, .05, .15, 0., -.1, .2, .05)
UV_STEPS = ('PI2', 'PI4')
UV_ALIGN = ('intrinsic', 'extrinsic', 'intrinsic')
UV_WOBBLE = .02      # of the size of the mesh: how far it is bent, smoothly, while its seams are looked for
UV_SEARCH = 1024     # texels uvlayout packs with; padding counts in them


def uv_recipe(p, seed):
    """The settings of one pattern: the same seed always gives the same ones."""
    if seed == 0:
        return {'merge_threshold': float(p['merge_threshold']), 'method': p['method'], 'rotstep': 'PI2', 'align': 'intrinsic',
                'iterations': 1, 'wobble': 0.}
    other = 'abf' if p['method'] == 'scp' else 'scp'
    return {'merge_threshold': round(max(0., min(1., p['merge_threshold'] + UV_SHIFTS[(seed - 1) % len(UV_SHIFTS)])), 6),
            'method': other if seed % 2 == 0 else p['method'], 'rotstep': UV_STEPS[seed % 4 == 3], 'align': UV_ALIGN[seed % len(UV_ALIGN)],
            'iterations': 3, 'wobble': UV_WOBBLE}


def uv_seeds(p):
    return range(p['seed'], p['seed'] + p['tries'])


def uv_names(p):
    """The packed node of every pattern, in the order of uv_seeds()."""
    return ['packed' + _uv_suffix(p, i) for i in range(p['tries'])]


def _uv_suffix(p, index):
    return '' if p['tries'] == 1 else str(index)


def _uv(p, pick):
    nodes = []
    for index, seed in enumerate(uv_seeds(p)):
        r, end, source = uv_recipe(p, seed), _uv_suffix(p, index), 'IN'
        if r['wobble']:
            nodes.append(_wrangle('wobble' + end, 'point', vex.wobble_code(r['wobble'], seed), [(0, 'IN', 0)]))
            source = 'wobble' + end
        nodes.append(('seams' + end, 'uvautoseam', [('group', 'text', ''), ('basesplit', 'menu', 'curvature'),
                                                    ('mergethreshold', 'scalar', r['merge_threshold']), ('seamsgroupname', 'text', 'uv_seams'),
                                                    ('useoutputislandattr', 'scalar', 0)], [(0, source, 0)]))
        source = 'seams' + end
        if r['wobble']:
            nodes.append(_wrangle('back' + end, 'point', vex.BACK, [(0, source, 0), (1, 'IN', 0)]))
            source = 'back' + end
        nodes += [('flat' + end, 'uvflatten::3.0', [('group', 'text', ''), ('uvattrib', 'text', 'uv'), ('method', 'menu', r['method']),
                                                    ('seamgroup', 'text', 'uv_seams')], [(0, source, 0)]),
                  ('packed' + end, 'uvlayout::3.0', [('group', 'text', ''), ('uvattrib', 'text', 'uv'), ('padding', 'scalar', p['padding']),
                                                     ('rotstep', 'menu', r['rotstep']), ('axisalignislands', 'menu', r['align']),
                                                     ('resolution', 'menu', 'custom'), ('customresolution', 'scalar', UV_SEARCH),
                                                     ('iterations', 'scalar', r['iterations']), ('randseed', 'scalar', seed)], [(0, 'flat' + end, 0)])]
    last = 'packed'
    if p['tries'] > 1:
        nodes.append(('pick', 'switch', [('input', 'scalar', pick)], [(i, name, 0) for i, name in enumerate(uv_names(p))]))
        last = 'pick'
    return nodes + [_delete('plain', last, UV_LEFTOVERS, UV_LEFTOVERS, UV_LEFTOVERS, UV_LEFTOVERS),
                    ('clean', 'groupdelete', [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'), ('group1', 'text', 'uv_seams'),
                                              ('removegrp', 'scalar', 0)], [(0, 'plain', 0)])]


def inner_nodes(item):
    """The fixed subnet, in the form of sim_spec.inner_nodes()."""
    kind, p = item['type'], item['params']
    if kind == 'sculpt':
        nodes = _sculpt(p)
    elif kind in VOXEL_KINDS:
        nodes = _voxel(kind, p)
    elif kind == 'uv_auto':
        nodes = _uv(p, item.get('pick', 0))  # pick: set by the worker once it has measured the patterns
    elif kind == 'sculpt_mirror':
        nodes = [_wrangle('copy', 'point', vex.mirror_code(p), [(0, 'IN', 0), (1, 'IN', 1)]), _delete('clean', 'copy', 'N sc_*', 'N')]
    else:
        nodes = [_wrangle('relief', 'point', vex.detail_code(p), [(0, 'IN', 0)]), _delete('clean', 'relief', 'N', 'N')]
    return nodes + [('output0', 'output', [], [(0, 'clean', 0)])]


def has_sculpt(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') in KINDS for n in nodes)
