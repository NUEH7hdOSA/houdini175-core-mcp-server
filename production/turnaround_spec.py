"""The node turnaround_body (a quad base body from front, side and back pictures with normals drawn on them) and the paint
block (a colour texture from coloured pictures of the same kind), as data of sop_graph_job.

turnaround_build.py is the worker side; turnaround_solve.py, quad_mesh.py and paint_solve.py hold the numpy work.
Python 2.7 and 3, no Houdini and no numpy imports: the parent process has neither.
"""
import re

from input_errors import InputError, at, shown
from job_outputs import MESH_RE, PICTURE_RE

try:
    STRINGS = (basestring,)  # noqa: F821  Python 2.7 worker
except NameError:
    STRINGS = (str,)

KIND = 'turnaround_body'
VIEWS = ('front', 'side', 'back', 'left', 'right')
SIDES = ('side', 'left', 'right')      # left and right: the body's own; side: either one, used for both flanks
# Further views by where the viewer stands: degrees around the body from its front towards its left hand, and above the ground.
# turn30: half way round to the left flank; turn330: the same on the right; turn30up20: from slightly above.
# frontleft, frontright, backleft, backright: slanted by an angle nobody measured (15-75 degrees); auto1-auto4: any direction (a search of some seconds each).
SLANTED = r'(?:turn(?:[0-9]|[1-9][0-9]|[12][0-9]{2}|3[0-5][0-9])(?:(?:up|down)(?:[1-9]|[1-7][0-9]|80))?|(?:front|back)(?:left|right)|auto[1-4]|top|bottom)'
VIEW = r'(?:front|side|back|left|right|%s)' % SLANTED
ORDER = r'^%s(?:_%s){0,11}$' % (VIEW, VIEW)
FILE_NAME = r'[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}'
EXTRA = r'^$|^{0}(?:_{0}){{0,8}}={1}(?:,{0}(?:_{0}){{0,8}}={1}){{0,8}}$'.format(SLANTED, FILE_NAME)
MAX_VIEWS = 12
MISFITS = ('leave_out', 'use')
PICTURES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff')
PICTURE = r'^$|^%s$' % FILE_NAME
FACES = ('auto', 'right', 'left')
MAX_QUADS = 16000
SPARE = 1.25              # the face count is met approximately; the point budget covers this much more
NAME = lambda: ('text', 96, PICTURE, '')
PARAMS = {KIND: {
    'sheet': NAME(), 'front': NAME(), 'side': NAME(), 'back': NAME(), 'left': NAME(), 'right': NAME(), 'order': ('text', 200, ORDER, 'front_side_back'),
    'extra': ('text', 900, EXTRA, ''), 'misfits': ('enum', MISFITS, None, 'leave_out'),
    'side_faces': ('enum', FACES, None, 'auto'), 'normal_format': ('enum', ('auto', 'opengl', 'directx'), None, 'auto'),
    'height': ('float', .01, 100, 1.7), 'target_quads': ('int', 700, MAX_QUADS, 8000), 'adaptivity': ('float', 0, 1, .5),
    'form': ('enum', ('body', 'head'), None, 'body'),
    'symmetry': ('int', 0, 1, 0), 'background_tolerance': ('float', .01, .4, .06),
    'start': ('text', 80, r'^$|^job_[0-9a-f]{32}_[a-z][a-z0-9_]{0,31}[.]obj$', '')}}
ORDER_NOTE = ('what the sheet shows from left to right (then the next row), joined by _: front, side (or left and right), back, and further '
              'views top, bottom, frontleft, frontright, backleft, backright (left and right of the body; the angle is found), turn<degrees>, turn<degrees>up<degrees> or down<degrees>. Degrees count from the front towards the left hand '
              'of the body: turn30 shows front and left flank, turn330 front and right flank, turn150 back and left flank. auto1 to auto4: a view whose direction is searched')
EXTRA_NOTE = 'further views as pictures of their own, besides the sheet or front, side and back: frontleft=a.png,turn330up20=b.png,top=c.png,auto1=d.png; a picture with several figures next to each other: frontleft_frontright=e.png'
MISFIT_NOTE = 'what happens to a further view that does not show the same body or pose: leave_out (named in warnings) or use it anyway'
PREFIX = 'turnaround_'    # the mesh the worker makes: artifacts/imports/turnaround_<node id>.obj
FOLDER = 'paint'
TEXTURE = 'paint_color'   # the name a materials entry uses
FILE = FOLDER + '/color.png'
RESOLUTIONS = (256, 512, 1024, 2048)
PAINT = {'sheet', 'front', 'side', 'back', 'left', 'right', 'order', 'extra', 'misfits', 'side_faces', 'mesh', 'group', 'group_side', 'own_colors', 'lines', 'lines_order', 'resolution', 'remove_lighting', 'padding', 'background_tolerance'}
GROUP_SIDES = ('inside', 'outside')


def sheet_views(p):
    return tuple(p['order'].split('_')) if p['sheet'] else ()


def extras(p):
    """[(views it shows, file name)] of the pictures given besides the sheet or the single front, side and back."""
    parts = [part.split('=', 1) for part in p['extra'].split(',')] if p['extra'] else []
    return [(tuple(views.split('_')), name) for views, name in parts]


def views_of(p):
    """The views the pictures show."""
    return (sheet_views(p) or tuple(v for v in VIEWS if p[v])) + tuple(name for names, _ in extras(p) for name in names)


def slack(view):
    """Degrees round the body that a picture may differ from its name."""
    return 30. if view in ('frontleft', 'frontright', 'backleft', 'backright') else 12.


def direction(view):
    """(turn, up) in degrees of a named view; side: None, since it may show either flank; auto: None, it is searched."""
    named = {'front': (0, 0), 'left': (90, 0), 'back': (180, 0), 'right': (270, 0), 'side': None, 'top': (0, 90), 'bottom': (0, -90)}
    named.update({'frontleft': (45, 0), 'backleft': (135, 0), 'backright': (225, 0), 'frontright': (315, 0)})
    if view in named:
        return named[view]
    if view.startswith('auto'):
        return None
    turn, sign, up = re.match(r'^turn(\d+)(?:(up|down)(\d+))?$', view).groups()
    return int(turn), int(up or 0) * (-1 if sign == 'down' else 1)


def check_pictures(p):
    given = [k for k in ('sheet',) + VIEWS if p[k]]
    for key, name in [(key, p[key]) for key in given] + [('extra', name) for _, name in extras(p)]:
        if '..' in name or (name.lower().startswith('job_') and not PICTURE_RE.match(name)) or not name.lower().endswith(PICTURES):
            raise InputError('.' + key, 'needs the name of a picture of the import folder ending in ' + ', '.join(PICTURES) + ', or job_<job>_<view>.png of a picture_generate')
    if not given:
        raise InputError('.sheet', 'needs one picture with all views next to each other, or front, side (or left and right) and back as single pictures')
    if p['sheet'] and len(given) > 1:
        raise InputError('.sheet', 'holds all views: leave out the single pictures')
    if p['side'] and (p['left'] or p['right']):
        raise InputError('.side', 'stands for both flanks: give either side, or left and right')
    if not p['sheet'] and 'front' not in given:
        raise InputError('.front', 'is required when there is no sheet')
    views, where = views_of(p), '.extra' if p['extra'] else '.order'
    if len(set(views)) != len(views) or len(views) > MAX_VIEWS:
        raise InputError(where, 'names a view twice or more than %d views: %s' % (MAX_VIEWS, ', '.join(views)))
    if 'side' in views and set(views) & {'left', 'right'}:
        raise InputError(where, 'side stands for both flanks: name either side, or left and right')
    if 'front' not in views:
        raise InputError('.order', 'must name the front view')
    for view in views:
        if view.startswith('turn') and direction(view)[1] == 0 and direction(view)[0] % 90 == 0:
            raise InputError(where, '%s: call it %s' % (view, ('front', 'left', 'back', 'right')[direction(view)[0] // 90]))


def check(p):
    check_pictures(p)
    if p.get('start'):
        if not MESH_RE.match(p['start']):
            raise InputError('.start', 'needs job_<job>_<name>.obj of a picture_generate')
        if 'side' in views_of(p):
            raise InputError('.start', 'needs left or right instead of side: the mesh has both flanks')
        if p['symmetry'] or p['form'] != 'body':
            raise InputError('.start', 'keeps the form of its mesh: leave out symmetry and form')
        return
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
    return [p[k] for k in ('sheet',) + VIEWS if p[k]] + [name for _, name in extras(p)] + ([p['lines']] if p.get('lines') else [])


def made_files(graph):
    return [mesh_file(n['id']) for n in nodes_of(graph)]


def files(graph):
    """Everything this module puts into artifacts/imports: pictures, then the meshes made from them."""
    names = [name for n in nodes_of(graph) for name in picture_names(n['params']) + [n['params']['start']] * bool(n['params'].get('start'))]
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
    spec, out = PARAMS[KIND], {}
    for key in ('sheet', 'lines') + VIEWS:
        name = value.get(key, '')
        if not isinstance(name, STRINGS) or not re.match(PICTURE + r'\Z', name) or name.endswith('\n'):
            raise InputError('paint.' + key, 'needs a plain file name of the import folder, got %s' % shown(name))
        out[key] = str(name)
    for key in ('order', 'extra'):
        _, longest, pattern, default = spec[key]
        out[key] = value.get(key, default)
        if not isinstance(out[key], STRINGS) or len(out[key]) > longest or not re.match(pattern, out[key]) or out[key].endswith('\n'):
            raise InputError('paint.' + key, 'needs %s, got %s' % (
                'view names joined by _, such as front_left_back_right or front_side_back_turn30' if key == 'order' else
                'view=file pairs joined by commas, such as turn30=a.png,top=b.png', shown(out[key])))
        out[key] = str(out[key])
    for key, choices in (('misfits', MISFITS), ('side_faces', FACES)):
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
    from schema import group_name, makes_group
    out['group'], out['group_side'] = value.get('group', ''), value.get('group_side', 'inside')
    if out['group_side'] not in GROUP_SIDES or ('group_side' in value and not out['group']):
        raise InputError('paint.group_side', 'needs inside or outside, together with group')
    out['own_colors'] = value.get('own_colors', 0)
    if type(out['own_colors']) is not int or out['own_colors'] not in (0, 1) or (out['own_colors'] and not out['group']):
        raise InputError('paint.own_colors', 'needs 0 or 1; 1 needs group')
    out['lines_order'] = value.get('lines_order', 'front_side_back')
    if not isinstance(out['lines_order'], STRINGS) or not re.match(ORDER, out['lines_order']) or len(out['lines_order']) > 200 or out['lines_order'].endswith('\n'):
        raise InputError('paint.lines_order', 'needs view names joined by _, such as front_side_back, got %s' % shown(out['lines_order']))
    out['lines_order'] = str(out['lines_order'])
    if 'lines_order' in value and not out['lines']:
        raise InputError('paint.lines_order', 'goes with lines')
    if out['lines'] and out['own_colors']:
        raise InputError('paint.own_colors', 'is not needed with lines, which leaves the colours of other parts out itself')
    if out['group'] != '':
        maker = nodes.get(out['group']) if isinstance(out['group'], STRINGS) else None
        if maker is None or not makes_group(maker):
            raise InputError('paint.group', 'needs the id of a node of this job that makes a primitive group, got %s' % shown(out['group']))
        above, wait = set(), [out['mesh']]
        while wait:
            here = wait.pop()
            above.add(here)
            wait += [link['src'] for link in graph['connections'] if link['dst'] == here and link['src'] not in above]
        if out['group'] not in above:
            raise InputError('paint.group', '%s is not upstream of %s, the mesh of paint' % (out['group'], out['mesh']))
        out['group'] = group_name(maker)
    try:
        check_pictures(out)
        if out['lines']:
            check_pictures(lines_of(out))
    except ValueError as error:
        raise at('paint', error)
    return out


def lines_of(p):
    """The drawn normals named by paint.lines, as the pictures cut_views takes."""
    return dict(p, sheet=p['lines'], order=p['lines_order'], extra='', **dict((v, '') for v in VIEWS))


def paint_schema():
    name = lambda note: {'type': 'string', 'pattern': PICTURE, 'maxLength': 96, 'description': note}
    props = dict((v, name('%s view as a picture of its own, instead of sheet' % v)) for v in VIEWS)
    props.update(
        sheet=name('coloured picture with all views next to each other or in rows: a file of the import folder'),
        order={'type': 'string', 'pattern': ORDER, 'maxLength': 200, 'default': 'front_side_back', 'description': ORDER_NOTE},
        extra={'type': 'string', 'pattern': EXTRA, 'maxLength': 900, 'default': '', 'description': EXTRA_NOTE},
        misfits={'type': 'string', 'enum': list(MISFITS), 'default': 'leave_out', 'description': MISFIT_NOTE},
        side_faces={'type': 'string', 'enum': list(FACES), 'default': 'auto', 'description': 'where the body looks in the side view'},
        mesh={'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$', 'description': 'node of the mesh with a uv (uv_auto), upright and '
              'facing +z; default: the output'},
        group={'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$', 'description': 'id of a node that makes a primitive group: only these faces of mesh get '
               'colour, while the pictures are laid over the whole mesh. For a head and a body with a uv each (example head_split), one job per part'},
        own_colors={'type': 'integer', 'enum': [0, 1], 'default': 0, 'description': '1: with group, take only colours that belong to this part and fill the rest from beside them: no eye on the hair, no hand on the skirt. Not for a part that shares its colours with its neighbours (foreign_colors in the reply: the share left out)'},
        lines=name('for a head: the sheet of normals it was made from (turnaround_body form head). Eyes, brows and mouth of the coloured pictures are found and laid on the drawn ones, '
                   'hair over the face is left out and what it hides taken from the other half; line_match in the reply says how well. Use with group = the head, while mesh also holds the hair'),
        lines_order={'type': 'string', 'pattern': ORDER, 'maxLength': 200, 'default': 'front_side_back', 'description': 'what the sheet in lines shows'},
        group_side={'type': 'string', 'enum': list(GROUP_SIDES), 'default': 'inside', 'description': 'outside: all faces but those of group'},
        resolution={'type': 'integer', 'enum': list(RESOLUTIONS), 'default': 1024},
        remove_lighting={'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 1, 'description': '1 takes the painted light and '
                         'shade out of the colours, 0 keeps them'},
        padding={'type': 'integer', 'minimum': 0, 'maximum': 64, 'default': 8, 'description': 'texels the colours run on past the uv borders'},
        background_tolerance={'type': 'number', 'minimum': .01, 'maximum': .4, 'default': .06})
    return {'type': 'object', 'additionalProperties': False, 'properties': props,
            'description': 'Optional colour texture paint/color.png of a mesh from coloured front, back and side pictures, joined without '
                           'visible borders. The mesh may come from any node (file_import, job_output, turnaround_body); left and right '
                           'give each flank its own picture. A materials entry names it %s (base_color_texture).' % TEXTURE}
