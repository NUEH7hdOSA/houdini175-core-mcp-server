"""The node turnaround_body (a quad base body from front, side and back pictures with normals drawn on them) and the paint
block (a colour texture from coloured pictures of the same kind), as data of sop_graph_job.

turnaround_build.py is the worker side; turnaround_solve.py, quad_mesh.py and paint_solve.py hold the numpy work.
Python 2.7 and 3, no Houdini and no numpy imports: the parent process has neither.
"""
import itertools

from input_errors import InputError, at, shown

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)

KIND = 'turnaround_body'
VIEWS = ('front', 'side', 'back', 'left', 'right')
SIDES = ('side', 'left', 'right')      # left and right: the body's own; side: either one, used for both flanks
ORDERS = tuple('_'.join(o) for views in (('front', 'side', 'back'), ('front', 'side'), ('front', 'back'), ('front', 'left', 'back', 'right'))
               for o in itertools.permutations(views))
PICTURES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff')
PICTURE = r'^$|^[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}$'
FACES = ('auto', 'right', 'left')
MAX_QUADS = 16000
SPARE = 1.25              # the face count is met approximately; the point budget covers this much more
NAME = lambda: ('text', 96, PICTURE, '')
PARAMS = {KIND: {
    'sheet': NAME(), 'front': NAME(), 'side': NAME(), 'back': NAME(), 'left': NAME(), 'right': NAME(), 'order': ('enum', ORDERS, None, 'front_side_back'),
    'side_faces': ('enum', FACES, None, 'auto'), 'normal_format': ('enum', ('auto', 'opengl', 'directx'), None, 'auto'),
    'height': ('float', .01, 100, 1.7), 'target_quads': ('int', 700, MAX_QUADS, 8000), 'adaptivity': ('float', 0, 1, .5),
    'symmetry': ('int', 0, 1, 0), 'background_tolerance': ('float', .01, .4, .06)}}
PREFIX = 'turnaround_'    # the mesh the worker makes: artifacts/imports/turnaround_<node id>.obj
FOLDER = 'paint'
TEXTURE = 'paint_color'   # the name a materials entry uses
FILE = FOLDER + '/color.png'
RESOLUTIONS = (256, 512, 1024)
PAINT = {'sheet', 'front', 'side', 'back', 'left', 'right', 'order', 'side_faces', 'mesh', 'resolution', 'remove_lighting', 'padding', 'background_tolerance'}


def views_of(p):
    """The views the pictures show."""
    return tuple(p['order'].split('_')) if p['sheet'] else tuple(v for v in VIEWS if p[v])


def check_pictures(p):
    given = [k for k in ('sheet',) + VIEWS if p[k]]
    for key in given:
        name = p[key]
        if '..' in name or name.lower().startswith('job_') or not name.lower().endswith(PICTURES):
            raise InputError('.' + key, 'needs the name of a picture of the import folder ending in ' + ', '.join(PICTURES))
    if not given:
        raise InputError('.sheet', 'needs one picture with all views next to each other, or front, side (or left and right) and back as single pictures')
    if p['sheet'] and len(given) > 1:
        raise InputError('.sheet', 'holds all views: leave out the single pictures')
    if p['side'] and (p['left'] or p['right']):
        raise InputError('.side', 'stands for both flanks: give either side, or left and right')
    if not p['sheet'] and 'front' not in given:
        raise InputError('.front', 'is required when there is no sheet')


def check(p):
    check_pictures(p)
    if not set(SIDES) & set(views_of(p)):
        raise InputError('.side' if not p['sheet'] else '.order', 'is required: only the side view shows how deep the body is')


def points(p):
    return int(p['target_quads'] * SPARE)


def mesh_file(node_id):
    return PREFIX + node_id + '.obj'


def nodes_of(graph):
    return [n for n in graph.get('nodes', ()) if n['type'] == KIND]


def has_turnaround(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(args, dict) and ('paint' in args or isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') == KIND for n in nodes))


def picture_names(p):
    return [p[k] for k in ('sheet',) + VIEWS if p[k]]


def made_files(graph):
    return [mesh_file(n['id']) for n in nodes_of(graph)]


def files(graph):
    """Everything this module puts into artifacts/imports: pictures, then the meshes made from them."""
    names = [name for n in nodes_of(graph) for name in picture_names(n['params'])]
    names += picture_names(graph['paint']) if graph.get('paint') else []
    return names + made_files(graph)


# ---- paint block --------------------------------------------------------------------------------------------------

def node_ids(value):
    """The node a paint block names, before the graph is checked: it counts as used."""
    return (value['mesh'],) if isinstance(value, dict) and isinstance(value.get('mesh'), STRINGS) else ()


def validate_paint(value, graph, geometry_class):
    from schema import number
    if not isinstance(value, dict) or set(value) - PAINT:
        raise InputError('paint', 'takes ' + ', '.join(sorted(PAINT)))
    import re
    spec, out = PARAMS[KIND], {}
    for key in ('sheet',) + VIEWS:
        name = value.get(key, '')
        if not isinstance(name, STRINGS) or not re.match(PICTURE + r'\Z', name) or name.endswith('\n'):
            raise InputError('paint.' + key, 'needs a plain file name of the import folder, got %s' % shown(name))
        out[key] = str(name)
    for key, choices in (('order', ORDERS), ('side_faces', FACES)):
        out[key] = value.get(key, choices[0])
        if not isinstance(out[key], STRINGS) or out[key] not in choices:
            raise InputError('paint.' + key, 'needs one of %s, got %s' % (', '.join(choices), shown(out[key])))
        out[key] = str(out[key])
    for key, kind, lo, hi, default in (('remove_lighting', 'float', 0, 1, 1.), ('padding', 'int', 0, 64, 8),
                                       ('background_tolerance',) + spec['background_tolerance']):
        try:
            out[key] = number(value.get(key, default), kind, lo, hi)
        except ValueError as error:
            raise at('paint.' + key, error)
    out['resolution'] = value.get('resolution', 1024)
    if type(out['resolution']) is not int or out['resolution'] not in RESOLUTIONS:
        raise InputError('paint.resolution', 'needs one of ' + ', '.join(str(r) for r in RESOLUTIONS))
    nodes = dict((n['id'], n) for n in graph['nodes'])
    out['mesh'] = value.get('mesh', graph['output'])
    if not isinstance(out['mesh'], STRINGS) or out['mesh'] not in nodes or geometry_class(nodes[out['mesh']]['type'], 'yields') != 'mesh':
        raise InputError('paint.mesh', 'needs the id of a node of this job that gives polygons, got %s' % shown(out['mesh']))
    out['mesh'] = str(out['mesh'])
    try:
        check_pictures(out)
    except ValueError as error:
        raise at('paint', error)
    return out


def paint_schema():
    name = lambda note: {'type': 'string', 'pattern': PICTURE, 'maxLength': 96, 'description': note}
    props = dict((v, name('%s view as a picture of its own, instead of sheet' % v)) for v in VIEWS)
    props.update(
        sheet=name('coloured picture with all views next to each other or in rows: a file of the import folder'),
        order={'type': 'string', 'enum': list(ORDERS), 'default': ORDERS[0], 'description': 'what the sheet shows from left to right (then the next row)'},
        side_faces={'type': 'string', 'enum': list(FACES), 'default': 'auto', 'description': 'where the body looks in the side view'},
        mesh={'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$', 'description': 'node of the mesh with a uv (uv_auto), upright and '
              'facing +z; default: the output'},
        resolution={'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 1024},
        remove_lighting={'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 1, 'description': '1 takes the painted light and '
                         'shade out of the colours, 0 keeps them'},
        padding={'type': 'integer', 'minimum': 0, 'maximum': 64, 'default': 8, 'description': 'texels the colours run on past the uv borders'},
        background_tolerance={'type': 'number', 'minimum': .01, 'maximum': .4, 'default': .06})
    return {'type': 'object', 'additionalProperties': False, 'properties': props,
            'description': 'Optional colour texture paint/color.png of a mesh from coloured front, back and side pictures, joined without '
                           'visible borders. The mesh may come from any node (file_import, job_output, turnaround_body); left and right '
                           'give each flank its own picture. A materials entry names it %s (base_color_texture).' % TEXTURE}
