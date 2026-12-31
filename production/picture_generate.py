"""picture_generate: pictures from more directions, a normal map, layers (hair, face, clothes ...), or a 3D model, from one picture.  No Houdini, no job budget.

The image and 3D models run in a process of their own (generator_worker.py) with the Python of the generator folder, which
the user set up with generator_setup.py and named in BOUNDED_MCP_GENERATOR_DIR.  They take minutes, so a call returns after
wait seconds with the job, and {"job"} asks again.  One runs at a time; it ends with the server.  Finished files are read
back here before their record is written.  Python 3 (parent), no numpy.
"""
import array
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import uuid

import compare_skinned as cs
import generator_setup
import glb_io
import look_mesh
import picture_views as pv
from compare_skinned import CompareRefused

SETTING = 'BOUNDED_MCP_GENERATOR_DIR'
RECORD = 'GENERATED.json'
KEYS = {'make', 'picture', 'model', 'views', 'about', 'seed', 'steps', 'guidance', 'size', 'faces', 'detail', 'height', 'background_tolerance', 'name', 'region', 'whole', 'normals', 'own', 'parts', 'wait'}
ONLY = {'model': ('views', 'model'), 'own': ('views',), 'parts': ('views',), 'views': ('views',), 'about': ('views',), 'normals': ('views', 'layers'), 'size': ('views', 'normals', 'layers'), 'steps': ('views', 'model', 'layers'), 'seed': ('views', 'model', 'layers'), 'guidance': ('views', 'model'),
        'faces': ('model',), 'detail': ('model',), 'height': ('model',), 'name': ('model',), 'whole': ('model',), 'region': ('views', 'normals', 'model')}
STEPS = {'views': 40, 'model': 50, 'layers': 30, 'normals': 8}         # normals takes one step, whatever stands here
AROUND = 'front_turn45_left_back_right_turn315'      # the directions the image model was trained with
ON_MESH = 'front_left_back_right_top_bottom'
TEN = ON_MESH + '_turn45_turn135_turn225_turn315'     # the image model draws the first six, the mesh carries their colours to the diagonals
# What a part needs to be seen from: an eye has no back.  The first is what the image model learned without a mesh, the second what it learned with one.
PRESETS = {'around': AROUND, 'six': ON_MESH, 'ten': TEN, 'eye': 'front_turn30_turn330', 'face': 'front_turn45_left_right_turn315',
           'hair': 'front_turn45_left_turn135_back_turn225_right_turn315_top', 'clothes': 'front_turn45_left_turn135_back_turn225_right_turn315'}
SPIN = re.compile(r'^(?:front|left|back|right|turn(?:[1-9]|[1-9][0-9]|[12][0-9]{2}|3[0-5][0-9]))\Z')
NAME = re.compile(r'^[a-z][a-z0-9_]{0,31}\Z')
FRONT = re.compile(r'^(?!job_)[A-Za-z0-9][A-Za-z0-9 _-]*\.png\Z', re.I)      # the names paint accepts
SIZES = (512, 640, 768)
LAYER_SIZES = (768, 1024, 1280)
MAX_VIEWS = 12
MAX_PARTS = 8
MAX_WAIT, MAX_SECONDS = 240, 3 * 3600
FRAME = 1.1                 # as in generator_worker.py
WORKER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'generator_worker.py')
RUNNING = {}                # {'job', 'process', 'log'} of the one that runs


# ---- request --------------------------------------------------------------------------------------------------------

def _whole(args, key, low, high, default):
    value = args.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise CompareRefused(key, 'needs a whole number from %d to %d' % (low, high))
    return value


def _region(value):
    """[left, top, right, bottom] as shares of the picture, or None for all of it."""
    if value is None:
        return None
    if not isinstance(value, list) or len(value) != 4 or any(type(v) not in (int, float) or not 0 <= v <= 1 for v in value) or value[2] - value[0] < .02 or value[3] - value[1] < .02:
        raise CompareRefused('region', 'needs [left, top, right, bottom] as shares of the picture from 0 to 1, at least .02 wide and high, such as [.3, 0, .7, .25] for a head')
    return [float(v) for v in value]


def _turned(q, p):
    """p turned by the quaternion [x, y, z, w] of length 1."""
    x, y, z, w = q
    tx, ty, tz = 2 * (y * p[2] - z * p[1]), 2 * (z * p[0] - x * p[2]), 2 * (x * p[1] - y * p[0])
    return p[0] + w * tx + y * tz - z * ty, p[1] + w * ty + z * tx - x * tz, p[2] + w * tz + x * ty - y * tx


def _view(turn, up, q=None):
    """The look_mesh.View of a direction, or of the viewer in front (right +x, up +y, looking along -z) carried around the subject by a quaternion."""
    view = look_mesh.View(turn, up)
    if q:
        view.right, view.up, view.towards = (_turned(q, p) for p in ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.)))
    return view


def _named(q):
    """(name, quaternion or None) of a turn: the name the other tools know where there is one, else None as name.  Within half a degree of a side it is that side."""
    view = _view(0, 0, q)
    for name in ON_MESH.split('_'):
        side = look_mesh.View(*pv.direction(name))
        if all(sum(a * b for a, b in zip(u, v)) > math.cos(math.radians(.5)) for u, v in ((view.up, side.up), (view.towards, side.towards))):
            return name, None
    up = math.degrees(math.asin(max(-1., min(1., view.towards[1]))))
    if abs(view.right[1]) > math.sin(math.radians(1)) or view.up[1] < 0 or abs(round(up)) > 80:       # tilted, upside down, or nearly from above
        return None, q
    turn, up = round(math.degrees(math.atan2(view.towards[0], view.towards[2]))) % 360, round(up)
    if not up and turn % 90 == 0:
        return ('front', 'left', 'back', 'right')[turn // 90], q
    return 'turn%d%s' % (turn, '%s%d' % ('up' if up > 0 else 'down', abs(up)) if up else ''), q


def directions(value):
    """[(name, quaternion or None)] of views: a preset, names joined by _, or a list of names and quaternions."""
    entries = PRESETS.get(value, value).split('_') if isinstance(value, str) else value
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_VIEWS:
        raise CompareRefused('views', 'needs a preset (%s), 1 to %d directions joined by _, or a list of directions and quaternions' % (', '.join(PRESETS), MAX_VIEWS))
    out, free = [], 0
    for entry in entries:
        if isinstance(entry, list):
            size = math.sqrt(sum(v * v for v in entry)) if len(entry) == 4 and all(type(v) in (int, float) and abs(v) <= 1e6 for v in entry) else 0
            if not size > 1e-6:
                raise CompareRefused('views', 'a quaternion is four numbers [x, y, z, w], not all 0; [0, 0, 0, 1] is the front')
            name, q = _named([v / size for v in entry])
            if name is None:
                free += 1
                name = 'look%d' % free
            out.append((name, q))
        elif isinstance(entry, str) and entry != 'side' and pv.VIEWS.match(entry) and '_' not in entry:
            turn, up = pv.direction(entry)
            out.append((('front', 'left', 'back', 'right')[turn // 90] if not up and turn % 90 == 0 else entry, None))
        else:
            raise CompareRefused('views', '%s is no direction: front, left, back, right, top, bottom, turn<degrees>, turn<degrees>up<degrees> or down<degrees>, or [x, y, z, w]' % json.dumps(entry)[:60])
    names = [name for name, _ in out]
    if len(set(names)) != len(names):
        raise CompareRefused('views', 'names a direction twice (%s; quaternions less than a degree apart count as one)' % ', '.join(names))
    return out


def _parts(value, spec):
    """The sources of the pieces that are looked at together in place of one model."""
    if spec['model'] or spec['region']:
        raise CompareRefused('parts', 'stands in place of model and goes without region')
    if not isinstance(value, list) or not 2 <= len(value) <= MAX_PARTS or any(not isinstance(v, dict) or set(v) != {'job', 'sha256'} for v in value):
        raise CompareRefused('parts', 'needs 2 to %d of {job, sha256}: the .glb or .obj files that make model wrote for layers of the picture' % MAX_PARTS)
    out = [pv.model_request(v) for v in value]
    if len(set(v['source']['job'] for v in out)) != len(out):
        raise CompareRefused('parts', 'names a piece twice')
    return out


def validate(args):
    if not isinstance(args, dict):
        raise CompareRefused('', 'takes an object')
    if 'job' in args:
        if set(args) - {'job', 'wait', 'stop'} or not isinstance(args['job'], str) or not cs.JOB.match(args['job']) or type(args.get('stop', False)) is not bool:
            raise CompareRefused('job', 'asking again takes the job of an earlier picture_generate, and optional wait or stop')
        return {'job': args['job'], 'wait': _whole(args, 'wait', 0, MAX_WAIT, 60), 'stop': args.get('stop', False)}
    if set(args) - KEYS or not {'make', 'picture'} <= set(args):
        raise CompareRefused('', 'picture_generate takes make and picture, or job; optional ' + ', '.join(sorted(KEYS - {'make', 'picture'})))
    make = args['make']
    if make not in STEPS:
        raise CompareRefused('make', 'needs views (pictures from more directions), normals (a normal map), layers (hair, face, clothes ... each alone) or model (a 3D model)')
    for key in sorted(set(args) & set(ONLY)):
        if make not in ONLY[key]:
            raise CompareRefused(key, 'goes with make ' + ' or '.join(ONLY[key]))
    about = args.get('about', '')
    if not isinstance(about, str) or len(about) > 300 or any(ord(c) < 32 for c in about):
        raise CompareRefused('about', 'needs a short English description of the subject, up to 300 characters')
    spec = {'make': make, 'picture': pv.source(args['picture'], 'picture', pv.PNG, '.png'), 'about': about,
            'seed': _whole(args, 'seed', 0, 2 ** 31 - 1, 0), 'steps': _whole(args, 'steps', 15 if make == 'layers' else 8, 100, STEPS[make]),
            'guidance': pv.number(args.get('guidance'), 1.01, 15, 3. if make == 'views' else 7., 'guidance'),
            'background_tolerance': pv.number(args.get('background_tolerance'), .01, .4, .06, 'background_tolerance'), 'wait': _whole(args, 'wait', 0, MAX_WAIT, 60), 'region': _region(args.get('region'))}
    if make != 'model':
        sizes = LAYER_SIZES if make == 'layers' else SIZES
        spec['size'] = args.get('size', 1024 if make == 'layers' else 768)
        if spec['size'] not in sizes or type(spec['size']) is not int:
            raise CompareRefused('size', 'needs one of ' + ', '.join(map(str, sizes)))
    if make in ('views', 'layers'):
        spec['normals'] = args.get('normals', False)
        if type(spec['normals']) is not bool:
            raise CompareRefused('normals', 'needs true or false')
    if make == 'views':
        spec['model'] = pv.model_request(args['model']) if 'model' in args else None
        spec['parts'] = _parts(args['parts'], spec) if 'parts' in args else None
        meshed = spec['model'] or spec['parts']
        spec['views'] = directions(args.get('views', 'six' if meshed else 'around'))
        names = [name for name, _ in spec['views']]
        if not meshed and (not 2 <= len(names) <= 6 or not all(SPIN.match(n) for n in names) or any(q for _, q in spec['views'])):
            raise CompareRefused('views', 'without model are 2 to 6 directions at eye level (front, left, back, right, turn<degrees>), such as the preset around; more of them, from above or below, or in between need a mesh: make model first')
        spec['own'] = args.get('own', {})
        if not isinstance(spec['own'], dict) or set(spec['own']) - set(names) - set(ON_MESH.split('_')) or spec['own'] and not meshed:
            raise CompareRefused('own', 'needs {view: picture} for some of the views or of front, left, back, right, top, bottom, and model or parts')
        spec['own'] = dict((n, pv.source(v, 'own.' + n, pv.PNG, '.png')) for n, v in sorted(spec['own'].items()))
    elif make == 'model':
        spec['model'] = pv.model_request(args['model']) if 'model' in args else None
        spec.update(faces=_whole(args, 'faces', 500, 200000, 12000), detail=_whole(args, 'detail', 7, 9, 9),
                    height=pv.number(args.get('height'), .001, 1000, 1.7, 'height'), name=args.get('name', 'model'), whole=pv.source(args['whole'], 'whole', pv.PNG, '.png') if 'whole' in args else None)
        if not isinstance(spec['name'], str) or not NAME.match(spec['name']):
            raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    return spec


def tool_schema():
    props = pv.request_schema()
    source = dict((k, props['model']['properties'][k]) for k in ('file', 'job', 'sha256'))
    return {'type': 'object', 'required': ['make', 'picture'], 'additionalProperties': False, 'properties': {
        'make': {'type': 'string', 'enum': ['views', 'normals', 'layers', 'model'], 'description': 'layers: a drawn character taken apart into hair, face, eyes, clothes, shoes, accessories, each a transparent picture with its hidden places filled in; views: the subject of the picture seen from more directions; normals: the normal map of the picture, of the same size; model: a closed 3D mesh of it, without colours'},
        'picture': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': source,
                    'description': 'one PNG with the whole subject once, from the front, on a plain or transparent background'},
        'model': dict(props['model'], description='views: a finished mesh of the subject (upright, facing +z); the pictures then follow its form and fit it exactly, ready for paint. model, for a layer or region: the mesh made from the whole picture with the same height; the piece gets its depth from it'),
        'views': {'type': ['string', 'array'], 'maxLength': 240, 'minItems': 1, 'maxItems': MAX_VIEWS, 'items': {'type': ['string', 'array'], 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4},
                  'description': 'which directions: a preset (%s); or up to %d joined by _ of front, left, back, right, top, bottom, turn<degrees> (towards its left hand), turn<degrees>up<degrees> or down<degrees>; or a list of such names and quaternions [x, y, z, w] that turn the viewer from the front ([0, 0, 0, 1]) around the subject: [0, sin(a/2), 0, cos(a/2)] is turn a. '
                  'Ask only for what the part needs. Default six with model, around without; without model only 2 to 6 at eye level, best around' % ('; '.join('%s: %s' % (k, v.replace('_', ' ')) for k, v in PRESETS.items()), MAX_VIEWS)},
        'own': {'type': 'object', 'additionalProperties': False, 'properties': {}, 'patternProperties': {'^[a-z0-9]{3,16}$': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': source}},
                'description': 'views with model: your own pictures of the same subject from other sides, {view: picture}; they are kept as they are and win over drawn ones (front: picture)'},
        'parts': {'type': 'array', 'minItems': 2, 'maxItems': MAX_PARTS, 'items': {'type': 'object', 'required': ['job', 'sha256'], 'additionalProperties': False, 'properties': dict((k, source[k]) for k in ('job', 'sha256'))},
                  'description': 'views, instead of model: the pieces that make model wrote for layers of this picture (hair, face, clothes; same height, each with model for its depth). Each piece keeps to the colours of its own layer, so no skin lands on hair; '
                  'nothing is drawn by the image model: give the back and sides as own'},
        'normals': {'type': 'boolean', 'default': False, 'description': 'views, layers: a normal map of every picture too; of views also the sheet of them for turnaround_body'},
        'about': {'type': 'string', 'maxLength': 300, 'description': 'views: what it is, in English, such as "a girl in a blue coat, short hair"'},
        'seed': {'type': 'integer', 'minimum': 0, 'maximum': 2 ** 31 - 1, 'default': 0, 'description': 'another number gives another result'},
        'steps': {'type': 'integer', 'minimum': 8, 'maximum': 100, 'description': 'default 40 for views, 30 for layers, 50 for model; fewer (layers: at least 15) is faster and rougher'},
        'guidance': {'type': 'number', 'minimum': 1.01, 'maximum': 15, 'description': 'how strictly it follows the picture and text; default 3 for views, 7 for model'},
        'size': {'type': 'integer', 'enum': sorted(set(SIZES + LAYER_SIZES)), 'description': 'views (512, 640, 768): side of each picture; layers (768 to 1280, default 1024): how large figure and head are drawn; normals: how large the model sees it; smaller needs less GPU memory'},
        'faces': {'type': 'integer', 'minimum': 500, 'maximum': 200000, 'default': 12000, 'description': 'model: about how many triangles; sop_graph_job takes up to 20000 points per node'},
        'detail': {'type': 'integer', 'minimum': 7, 'maximum': 9, 'default': 9, 'description': 'model: fineness of the surface search; 8 is faster'},
        'height': {'type': 'number', 'minimum': .001, 'maximum': 1000, 'default': 1.7, 'description': 'model: metres from bottom to top, of the whole figure also with region or whole'},
        'name': {'type': 'string', 'pattern': NAME.pattern.replace(r'\Z', '$'), 'default': 'model', 'description': 'model: file name'},
        'region': {'type': 'array', 'minItems': 4, 'maxItems': 4, 'items': {'type': 'number', 'minimum': 0, 'maximum': 1},
                   'description': 'only this part of the picture, [left, top, right, bottom] as shares of it from the top left: a head, hand or shoe gets all the detail that the whole figure would share. A model lands at its place in the whole figure'},
        'whole': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': source,
                  'description': 'model: when picture is one layer of a drawing (clothes, hair, an accessory alone on transparent ground), the drawing of the whole figure on a canvas of the same size: the piece gets its size and place from it'},
        'background_tolerance': props['background_tolerance'],
        'job': {'type': 'string', 'pattern': cs.JOB.pattern, 'description': 'instead of all others: ask for one that was started (its id works too)'},
        'stop': {'type': 'boolean', 'description': 'with job: end it'},
        'wait': {'type': 'integer', 'minimum': 0, 'maximum': MAX_WAIT, 'default': 60, 'description': 'seconds to wait for the result before the call returns'}}}


# ---- the generator ----------------------------------------------------------------------------------------------------

def generator(environ=None):
    """{'state', 'parts', 'action'}: whether the user set the models up; no paths."""
    folder = (os.environ if environ is None else environ).get(SETTING, '').strip()
    if not folder:
        state, action = 'not_set_up', 'The user runs generator_setup.py (PICTURE_TO_3D.md) and starts the server with %s set to that folder.' % SETTING
    elif not os.path.isabs(folder) or not os.path.isdir(folder):
        state, action = 'not_found', '%s must be the absolute path of the folder that generator_setup.py made; the user fixes it and restarts the server.' % SETTING
    else:
        parts = [p for p, there in generator_setup.state(folder).items() if there]
        if parts:
            return {'state': 'ready', 'parts': parts, 'folder': folder}
        state, action = 'incomplete', 'The user runs generator_setup.py for that folder again until it says Ready.'
    return {'state': state, 'parts': [], 'action': action}


def _start(folder, job):
    command = [generator_setup.python_of(folder), '-I', '-B', WORKER, folder, job]
    env = dict((k, v) for k, v in os.environ.items() if not k.startswith(('BOUNDED_MCP_', 'PYTHON')))
    env.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HOME=os.path.join(folder, 'cache'), HF_HUB_DISABLE_TELEMETRY='1')
    log = open(os.path.join(job, 'LOG.txt'), 'wb')
    try:
        # The worker ends when this pipe closes, so it never outlives the server.
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=log, stderr=log, cwd=job, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    finally:
        log.close()


def _alive(job=None):
    process = RUNNING.get('process')
    return process is not None and process.poll() is None and (job is None or RUNNING['job'] == job)


def _end():
    process = RUNNING.get('process')
    if process is not None:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdin.close()
    RUNNING.clear()


# ---- starting ---------------------------------------------------------------------------------------------------------

def _frames(model, looks, side):
    """How the server looks at the mesh for each picture: the box middle in the middle, its longest side 1 / FRAME of the picture."""
    low, high = model.limits()
    size, middle = max(b - a for a, b in zip(low, high)), [(a + b) / 2. for a, b in zip(low, high)]
    if size <= 0:
        raise CompareRefused('model', 'has no size')
    step, out = FRAME * size / side, []
    for name, q in looks:
        turn, up = (0, 0) if q else pv.direction(name)
        # top and bottom are drawn with the front the other way up, as the model learned them
        view = _view(180 if name in ('top', 'bottom') else turn, up, q)
        x, y, _ = view.flat(middle)
        out.append((view, x - step * side / 2, y + step * side / 2, step))
    return out


def _begin(spec, args, runs, import_folder):
    from measurement_report import _file_bytes
    found = generator()
    if found['state'] != 'ready':
        raise CompareRefused('make', 'the generator is %s. %s' % (found['state'].replace('_', ' '), found['action']))
    for part in [spec['make']] + ['normals'] * bool(spec.get('normals')):
        if part not in found['parts']:
            raise CompareRefused('make', 'only %s is installed; the user runs generator_setup.py with --parts %s for it' % (' and '.join(found['parts']), part))
    if _alive():
        raise CompareRefused('make', 'one is running already: ask for it with {"job": "%s"}, or end it with stop' % RUNNING['job'])
    data, label = _file_bytes(spec['picture'], 'picture', runs, import_folder)
    try:
        look = look_mesh.Picture(data)
        warnings = _doubts(look, pv.figures(look, 1, tolerance=spec['background_tolerance'])[0], spec['region'], bool(spec.get('whole') or _layer_place(spec['picture'], runs)))
    except look_mesh.LookError as refused:
        raise CompareRefused('picture', '%s: %s' % (label, refused))
    whole = None
    if spec.get('whole'):
        whole, whole_label = _file_bytes(spec['whole'], 'whole', runs, import_folder)
        try:
            drawn = look_mesh.Picture(whole)
        except look_mesh.LookError as refused:
            raise CompareRefused('whole', '%s: %s' % (whole_label, refused))
        if (drawn.width, drawn.height) != (look.width, look.height):
            raise CompareRefused('whole', 'is %d x %d, picture is %d x %d: both need the same canvas' % (drawn.width, drawn.height, look.width, look.height))
    request = dict((k, v) for k, v in spec.items() if k not in ('picture', 'model', 'parts', 'whole', 'own', 'wait'))
    if spec['make'] == 'model' and whole is None:
        request['place'] = _layer_place(spec['picture'], runs)
    model, alone, layers = None, [], []
    if spec['make'] == 'model' and spec['model']:
        if not (request.get('place') or request['region'] or whole is not None):
            raise CompareRefused('model', 'gives a piece its depth: picture must be a layer of make layers, or come with region or whole')
        model, model_label = pv.load_model(spec['model'], runs, import_folder)
        request['beside'] = True
    if spec['make'] == 'views':
        names = [n for n, _ in spec['views']]
        request['mesh'] = bool(spec['model'] or spec['parts'])
        if request['mesh']:
            if spec['parts']:
                model, alone, request['pieces'], layers = _joined(spec['parts'], runs, import_folder)
                model_label = '%d parts' % len(alone)
            else:
                model, model_label = pv.load_model(spec['model'], runs, import_folder)
            # Only the six directions the image model learned are drawn, all of them or none; the mesh carries their colours to every other one.
            looks = spec['views'] + [(n, None) for n in ON_MESH.split('_') if n not in names]
            frames = _frames(model, looks, spec['size'])
            request.update(wanted=len(names), draw=[[n for n, _ in looks].index(n) for n in ON_MESH.split('_')])
            own = dict(((n, _file_bytes(v, 'own.' + n, runs, import_folder)) for n, v in spec['own'].items()))
            if spec['own'] or spec['parts'] or '_'.join(names) != ON_MESH:
                request['front_is_picture'] = 'front' not in own
                own.setdefault('front', (data, label))
            for name, (picture, named) in own.items():
                try:
                    look_mesh.Picture(picture)
                except look_mesh.LookError as refused:
                    raise CompareRefused('own.' + name, '%s: %s' % (named, refused))
            request['own'] = sorted(own)
            request['frames'] = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in frames]
            request['views'] = [{'name': n} for n, _ in looks]
        else:
            request['views'] = [{'name': n, 'direction': list(pv.direction(n))} for n in names]
        if not request['mesh'] and '_'.join(names) != AROUND:
            warnings.append('the image model learned the directions %s: others are less certain' % AROUND)
    job = uuid.uuid4().hex
    folder = os.path.join(runs, job)
    os.makedirs(os.path.join(folder, 'artifacts', 'export'))
    if model is not None:
        used = dict((v, k) for k, v in enumerate(model.used))
        _dump(folder, 'points.bin', 'f', (c for v in model.used for c in model.points[v]))
        _dump(folder, 'triangles.bin', 'I', (used[v] for t in model.triangles for v in t))
        if spec['make'] == 'views':
            faces = array.array('i')
            for view, x, y, s in frames:
                faces.extend(look_mesh.Drawing(model, view, x, y, s, spec['size'], spec['size']).face)
            _dump(folder, 'faces.bin', 'i', faces)
        if alone:
            faces = array.array('i')
            for piece in alone:             # also what the others hide
                for view, x, y, s in frames:
                    faces.extend(look_mesh.Drawing(piece, view, x, y, s, spec['size'], spec['size']).face)
            _dump(folder, 'piece_faces.bin', 'i', faces)
        for n, layer in enumerate(layers):
            with open(os.path.join(folder, 'piece_%d.png' % n), 'xb') as out:
                out.write(layer)
        for name, (picture, _) in (own.items() if spec['make'] == 'views' else ()):
            with open(os.path.join(folder, 'own_%s.png' % name), 'xb') as out:
                out.write(picture)
    with open(os.path.join(folder, 'picture.png'), 'xb') as out:
        out.write(data)
    if whole is not None:
        with open(os.path.join(folder, 'whole.png'), 'xb') as out:
            out.write(whole)
    kept = {'arguments': args, 'warnings': warnings, 'picture': label}
    if model is not None:
        kept['model'] = model_label
    with open(os.path.join(folder, 'ASKED.json'), 'x', encoding='utf-8') as out:
        json.dump(kept, out)
    with open(os.path.join(folder, 'REQUEST.json'), 'x', encoding='utf-8') as out:
        json.dump(request, out, indent=2)
    _end()
    try:
        RUNNING.update(job=job, process=_start(found['folder'], folder), since=time.monotonic())
    except OSError:
        raise CompareRefused('make', 'the Python of the generator cannot be started: the user runs generator_setup.py again')
    return job


def _joined(parts, runs, import_folder):
    """(one look_mesh.Model of the pieces, each piece alone, [{'triangles', 'box', 'whole'}], their layer pictures)."""
    models, pieces, layers, first = [], [], [], None
    for n, part in enumerate(parts):
        key, folder = 'parts[%d]' % n, os.path.join(runs, part['source']['job'])
        model, _ = pv.load_model(part, runs, import_folder)
        try:
            with open(os.path.join(folder, 'REQUEST.json'), encoding='utf-8') as source:
                made = json.load(source)
            with open(os.path.join(folder, 'picture.png'), 'rb') as source:
                layer = source.read(cs.MAX_BYTES)
            place, height = made['place'], made['height']
            look_mesh.Picture(layer)
        except (OSError, ValueError, KeyError, TypeError, look_mesh.LookError):
            place = None
        if not place:
            raise CompareRefused(key, 'was not made by make model from a layer of make layers')
        if (place['whole'], height) != (first or (place['whole'], height)):
            raise CompareRefused(key, 'has another height, or is a layer of another picture, than parts[0]')
        first = place['whole'], height
        used = dict((v, k) for k, v in enumerate(model.used))
        models.append(look_mesh.Model([model.points[v] for v in model.used], [tuple(used[v] for v in t) for t in model.triangles]))
        pieces.append({'triangles': len(model.triangles), 'box': place['box'], 'whole': place['whole']})
        layers.append(layer)
    points, triangles = [], []
    for model in models:
        triangles += [tuple(v + len(points) for v in t) for t in model.triangles]
        points += model.points
    try:
        return look_mesh.Model(points, triangles), models, pieces, layers
    except look_mesh.LookError as refused:
        raise CompareRefused('parts', str(refused))


def _layer_place(source, runs):
    """{'box', 'whole'} in pixels of the first picture when source is a layer that make layers left, else None."""
    if 'job' not in source:
        return None
    try:
        with open(os.path.join(runs, source['job'], RECORD), encoding='utf-8') as record:
            made = json.load(record)
    except (OSError, ValueError):
        return None
    for entry in made.get('files') or []:
        if entry.get('sha256') == source['sha256'] and 'box' in entry:
            return {'box': entry['box'], 'whole': made['whole']}
    return None


def _doubts(look, figure, region=None, layer=False):
    """What is wrong with the picture as a reference: too small, cut off, several figures."""
    mask, step, left, top = figure
    height, width, out = len(mask) * step, max(len(row) for row in mask) * step, []
    if region:
        height = min(height, int((region[3] - region[1]) * look.height))
    if height < 400:
        out.append('the subject is only %d pixels high: from 700 on small forms are seen better' % height)
    if region or layer:             # cut on purpose; a layer may be in several pieces
        return out
    if left < step or top < step or left + width > look.width - step or top + height > look.height - step:
        out.append('the subject touches the edge of the picture: what is cut off there is guessed or missing')
    sizes = sorted((sum(b - a for _, a, b in region) for region in pv.regions(mask)), reverse=True)
    several = sum(size > .3 * sizes[0] for size in sizes)
    if several > 1:
        out.append('%d separate figures are seen and taken for one subject: of a sheet with several views, give the front alone' % several)
    return out


def _dump(folder, name, code, values):
    data = values if isinstance(values, array.array) else array.array(code, values)
    if data.itemsize != 4:
        raise ValueError('unexpected number size')
    if sys.byteorder == 'big':
        data = array.array(code, data)
        data.byteswap()
    with open(os.path.join(folder, name), 'xb') as out:
        data.tofile(out)


# ---- the result -------------------------------------------------------------------------------------------------------

def _status(folder):
    for _ in range(20):
        try:
            with open(os.path.join(folder, 'STATUS.json'), encoding='utf-8') as source:
                return json.load(source)
        except FileNotFoundError:
            return {'state': 'running', 'stage': 'starting', 'seconds': 0}
        except (OSError, ValueError):       # just being replaced
            time.sleep(.05)
    return {'state': 'running', 'stage': 'unknown', 'seconds': 0}


def _floats(folder, name, code):
    data = array.array(code)
    with open(os.path.join(folder, name), 'rb') as source:
        data.frombytes(source.read(cs.MAX_BYTES))
    if sys.byteorder == 'big':
        data.byteswap()
    return data


def _write_mesh(folder, name):
    """(files, facts) of the mesh the worker left: checked, then written as .glb and .obj."""
    flat, index = _floats(folder, 'points.bin', 'f'), _floats(folder, 'triangles.bin', 'I')
    count = len(flat) // 3
    if not count or len(flat) % 3 or not index or len(index) % 3 or max(index) >= count or not all(map(math.isfinite, flat)):
        raise ValueError('the generator left no usable mesh')
    points = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
    triangles = [tuple(index[i:i + 3]) for i in range(0, len(index), 3)]
    total, edges = [[0., 0., 0.] for _ in points], {}
    for t in triangles:
        a, b, c = (points[v] for v in t)
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        n = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
        for k in t:
            total[k] = [p + q for p, q in zip(total[k], n)]
        for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
            key = (a, b) if a < b else (b, a)
            edges[key] = edges.get(key, 0) + 1
    normals = []
    for n in total:
        size = math.sqrt(sum(k * k for k in n))
        normals += [k / size for k in n] if size else [0., 1., 0.]
    glb = glb_io.write_glb({'joints': [], 'materials': [], 'images': [], 'meshes': [{
        'name': name, 'world': None, 'skinned': False, 'positions': list(flat), 'normals': normals, 'uvs': None, 'primitives': [{'indices': list(index), 'material': None}],
        'joints': None, 'weights': None, 'targets': []}]})
    if len(cs.read_skinned(glb, triangles=True)['meshes'][name]['triangles']) != len(index):
        raise ValueError('the written file does not hold the expected faces')
    text = '\n'.join(['g ' + name] + ['v %.9g %.9g %.9g' % p for p in points] + ['f %d %d %d' % (a + 1, b + 1, c + 1) for a, b, c in triangles]) + '\n'
    files = [_put(folder, name + '.glb', glb), dict(_put(folder, name + '.obj', text.encode('ascii')), points=count)]
    low, high = ([round(f(p[k] for p in points), 4) for k in range(3)] for f in (min, max))
    model = look_mesh.Model(points, triangles)
    return files, {'points': count, 'faces': len(triangles), 'low': low, 'high': high, 'open_edges': sum(n != 2 for n in edges.values())}, model


def _put(folder, name, data):
    with open(os.path.join(folder, 'artifacts', 'export', name), 'wb') as out:
        out.write(data)
    return {'file': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}


def _smaller(data, width):
    """A PNG no wider than width, on white."""
    from picture_compare import encode
    picture = look_mesh.Picture(data)
    step = max(1, -(-picture.width // width))
    r, g, b, alpha = ([row[step // 2::step] for row in plane[step // 2::step]] for plane in picture.planes)
    rows = [bytes(255 + (v - 255) * a // 255 for r1, g1, b1, a in zip(*four) for v in (r1, g1, b1)) for four in zip(r, g, b, alpha)]
    return encode(len(r[0]), rows)


def _paint(job, names, picture):
    """The paint block for the mesh of these views; the front from the user's own picture where paint can read it."""
    own = picture['file'] if 'file' in picture and FRONT.match(picture['file']) else None
    block = _single(job, names)
    if own:
        block['front'] = own
    return block if 'front' in block else None


def _single(job, names, kind=''):
    """Views as pictures of their own for paint and turnaround_body, which know no tilted ones and take 9 besides the four sides."""
    sides, name = ('front', 'left', 'back', 'right'), 'job_%s_%s%%s.png' % (job, kind)
    block = dict((n, name % n) for n in names if n in sides)
    return dict(block, extra=','.join('%s=%s' % (n, name % n) for n in [n for n in names if n not in sides and not n.startswith('look')][:9]))


def _start_of(model, runs):
    """The name of the mesh of the views for turnaround_body.start, when make model wrote it: its .obj has the same form as its .glb."""
    if 'job' not in model:
        return None
    try:
        with open(os.path.join(runs, model['job'], RECORD), encoding='utf-8') as record:
            made = json.load(record)
    except (OSError, ValueError):
        return None
    if not any(f.get('sha256') == model['sha256'] for f in made.get('files') or []):
        return None
    return next(('job_%s_%s' % (model['job'], f['file']) for f in made['files'] if f['file'].endswith('.obj')), None)


def _finish(folder, job, status):
    """The files of a finished worker, read back, recorded and described."""
    with open(os.path.join(folder, 'ASKED.json'), encoding='utf-8') as source:
        asked = json.load(source)
    with open(os.path.join(folder, 'REQUEST.json'), encoding='utf-8') as source:
        request = json.load(source)
    warnings, info = list(asked['warnings']), status.get('info') or {}
    reply = {'job': job, 'state': 'done', 'seconds': status['seconds'], 'seed': request['seed']}
    if request['make'] == 'normals':
        with open(os.path.join(folder, 'artifacts', 'export', 'normals.png'), 'rb') as source:
            data = source.read(cs.MAX_BYTES)
        look_mesh.Picture(data)
        files, shown = [{'file': 'normals.png', 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}], _smaller(data, 900)
        reply['picture'] = 'job_%s_normals.png' % job
        use = ('Look at it: right is red, up is green (OpenGL), towards the viewer is blue. picture is its name in turnaround_body (one per direction: front, left ...); {job, sha256} is a picture of picture_trace. '
               'It is read off the colours: drawn shadows and patterns can look like form.')
    elif request['make'] == 'layers':
        files, layers = [], dict((entry['name'], entry) for entry in info['layers'])
        for name in ['sheet'] + [m + n for n in layers for m in ('', 'normal')[:2 if request['normals'] else 1]]:
            with open(os.path.join(folder, 'artifacts', 'export', name + '.png'), 'rb') as source:
                data = source.read(cs.MAX_BYTES)
            files.append({'file': name + '.png', 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
            if name in layers:
                files[-1].update(box=layers[name]['box'], size=layers[name]['size'])
            if name == 'sheet':
                shown = _smaller(data, 1200)
        reply.update(layers=list(layers), not_in_the_picture=info['missing'], whole=info['whole'])
        use = ('Look at the sheet (order: layers). box: where the layer lies in your picture, in its pixels; size: of the file, larger than box where it was drawn finer (head and face). arms and legs hold sleeves and stockings, '
               'the body under the clothes is not drawn. A 3D piece in its place: make model with picture {job, sha256 of a layer} and the same height for all. normal<layer>.png is the normal map of that layer.')
    elif request['make'] == 'model':
        files, facts, model = _write_mesh(folder, request['name'])
        reply.update(facts)
        part = request.get('region') or request.get('place') or 'whole' in asked['arguments']
        if facts['open_edges']:
            warnings.append('%d edges are open or shared by more than two faces: fuse, clean or remesh before booleans and simulations' % facts['open_edges'])
        if info.get('crumbs_removed'):
            warnings.append('%d loose crumbs were left out' % info['crumbs_removed'])
        if request.get('beside') and info.get('depth') is None:
            warnings.append('model: this mesh does not lie behind or around the piece as seen from the front (another height or place?): the depth is centred on 0')
        from section_loft import picture
        shown = picture(model.points, model.triangles)
        use = ('Look at it: front, left and from above. The .glb is a model for picture_compare, picture_fit, review_open and picture_generate make views; the .obj is node job_output {job, sha256, '
               'format "obj", max_points %d} of sop_graph_job (uv_auto, sculpt, paint). The back and what is hidden are guessed; triangles, no uv, no colours.' % facts['points'])
        if part:
            use += (' It has its size and place (x, y) from the picture; ' + ('its depth (z) is where the mesh you gave shows it.' if info.get('depth') is not None else
                    'its depth (z) is not known from the front and is centred on 0: give model, the mesh of the whole picture, or move it with node transform.'))
    else:
        files, names = [], [v['name'] for v in request['views'][:request.get('wanted')]]
        maps = ['sheetnormals'] + ['normal' + n for n in names] if request.get('normals') else []
        for name in ['sheet'] + names + maps:
            with open(os.path.join(folder, 'artifacts', 'export', name + '.png'), 'rb') as source:
                data = source.read(cs.MAX_BYTES)
            read = look_mesh.Picture(data)
            if (read.width, read.height) != (request['size'] * (len(names) if name.startswith('sheet') else 1), request['size']):
                raise ValueError('the generator left a picture of the wrong size')
            files.append({'file': name + '.png', 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
            if name == 'sheet':
                shown = _smaller(data, 1200)
        reply.update(order='_'.join(names), sheet='job_%s_sheet.png' % job)
        if request['mesh']:
            paint = _paint(job, names, {} if request.get('region') or request.get('own') else asked['arguments']['picture'])
            if paint:
                reply['paint'] = paint
            reply['drawn'] = info.get('drawn', True)
        if maps and 'front' in names and {'left', 'right'} & set(names):
            reply['turnaround'] = _single(job, names, 'normal') if any(n.startswith('look') for n in names) else {'sheet': 'job_%s_sheetnormals.png' % job, 'order': '_'.join(names)}
            start = _start_of(asked['arguments'].get('model') or {}, os.path.dirname(folder))
            if start:
                reply['turnaround']['start'] = start
        use = ('Look at the pictures: the same subject in all of them? Else another seed. paint is the ready paint block of sop_graph_job for this mesh (its front is your picture, whose face is better than a drawn one); without a mesh sheet and order go there; '
               '{job, sha256} is a picture of picture_compare and picture_fit. drawn false: your pictures showed all that these views need, nothing was invented. ' + ('normal<view>.png are the normal maps; turnaround, where the views allow it, goes to turnaround_body as it is.' if maps else 'These are colours: turnaround_body needs normals true.'))
    record = dict(files[0], files=files, request=asked['arguments'])
    if request['make'] == 'layers':
        record['whole'] = info['whole']
    with open(os.path.join(folder, RECORD + '.new'), 'w', encoding='utf-8') as out:
        json.dump(dict(record, reply=dict(reply, files=files, warnings=warnings)), out, indent=2)
    os.replace(os.path.join(folder, RECORD + '.new'), os.path.join(folder, RECORD))
    from file_export import deliver_exports
    reply.update(files=files, warnings=warnings, started_houdini=False, use=use, gpu=info.get('gpu', 'none: ran on the processor'), _picture=shown)
    if deliver_exports(folder, job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply


def _ask(job, wait, runs):
    folder = os.path.join(runs, job)
    if not os.path.isfile(os.path.join(folder, 'ASKED.json')):
        raise CompareRefused('job', 'is not one of picture_generate')
    record = os.path.join(folder, RECORD)
    if os.path.isfile(record):
        with open(record, encoding='utf-8') as source:
            return dict(json.load(source)['reply'], started_houdini=False)
    end = time.monotonic() + wait
    while _alive(job) and time.monotonic() < end:
        if time.monotonic() - RUNNING['since'] > MAX_SECONDS:
            _end()
            raise ValueError('job %s ran longer than %d hours and was ended' % (job, MAX_SECONDS // 3600))
        try:
            RUNNING['process'].wait(min(1., max(.01, end - time.monotonic())))
        except subprocess.TimeoutExpired:
            pass
    running, status = _alive(job), _status(folder)
    if running:
        reply = dict((k, status[k]) for k in ('stage', 'step', 'steps', 'seconds') if k in status)
        return dict({'job': job, 'state': 'running'}, **dict(reply, use='Not finished: ask again with {"job", "wait": 240}. Other tools work meanwhile.'))
    if RUNNING.get('job') == job:
        _end()
    if status['state'] == 'made':
        return _finish(folder, job, status)
    reason = status.get('reason') if status['state'] == 'failed' else 'it ended before it was done (stopped, or the server was restarted)'
    raise CompareRefused('job', 'job %s made nothing: %s' % (job, reason))


def run(args, runs, import_folder=None):
    """The picture_generate reply (CompareRefused for a request or file refusal)."""
    spec = validate(args)
    if 'job' in spec:
        if spec['stop'] and _alive(spec['job']):
            _end()
            return {'job': spec['job'], 'state': 'stopped', 'started_houdini': False}
        return _ask(spec['job'], spec['wait'], runs)
    return _ask(_begin(spec, args, runs, import_folder), spec['wait'], runs)
