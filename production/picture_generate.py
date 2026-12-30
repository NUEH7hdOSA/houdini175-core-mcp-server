"""picture_generate: pictures from more directions, or a 3D model, from one picture.  No Houdini, no job budget.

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
KEYS = {'make', 'picture', 'model', 'views', 'about', 'seed', 'steps', 'guidance', 'size', 'faces', 'detail', 'height', 'background_tolerance', 'name', 'wait'}
ONLY = {'views': {'model', 'views', 'about', 'size'}, 'model': {'faces', 'detail', 'height', 'name'}}
AROUND = 'front_turn45_left_back_right_turn315'      # the directions the image model was trained with
ON_MESH = 'front_left_back_right_top_bottom'
SPIN = re.compile(r'^(?:front|left|back|right|turn(?:[1-9]|[1-9][0-9]|[12][0-9]{2}|3[0-5][0-9]))\Z')
NAME = re.compile(r'^[a-z][a-z0-9_]{0,31}\Z')
FRONT = re.compile(r'^(?!job_)[A-Za-z0-9][A-Za-z0-9 _-]*\.png\Z', re.I)      # the names paint accepts
SIZES = (512, 640, 768)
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
    if make not in ('views', 'model'):
        raise CompareRefused('make', 'needs views (pictures from more directions) or model (a 3D model)')
    other = 'model' if make == 'views' else 'views'
    for key in sorted(set(args) & ONLY[other]):
        raise CompareRefused(key, 'goes with make %s' % other)
    about = args.get('about', '')
    if not isinstance(about, str) or len(about) > 300 or any(ord(c) < 32 for c in about):
        raise CompareRefused('about', 'needs a short English description of the subject, up to 300 characters')
    spec = {'make': make, 'picture': pv.source(args['picture'], 'picture', pv.PNG, '.png'), 'about': about,
            'seed': _whole(args, 'seed', 0, 2 ** 31 - 1, 0), 'steps': _whole(args, 'steps', 8, 100, 40 if make == 'views' else 50),
            'guidance': pv.number(args.get('guidance'), 1.01, 15, 3. if make == 'views' else 7., 'guidance'),
            'background_tolerance': pv.number(args.get('background_tolerance'), .01, .4, .06, 'background_tolerance'), 'wait': _whole(args, 'wait', 0, MAX_WAIT, 60)}
    if make == 'views':
        spec['model'] = pv.model_request(args['model']) if 'model' in args else None
        views = args.get('views', ON_MESH if spec['model'] else AROUND)
        names = views.split('_') if isinstance(views, str) else []
        if spec['model'] and views != ON_MESH:
            raise CompareRefused('views', 'are always %s with model: leave views out' % ON_MESH)
        if not spec['model'] and (not 2 <= len(names) <= 6 or len(set(names)) != len(names) or not all(SPIN.match(n) for n in names)):
            raise CompareRefused('views', 'needs 2 to 6 different directions around the subject joined by _, of front, left, back, right and turn<degrees>, such as ' + AROUND)
        spec.update(views=names, size=args.get('size', 768))
        if spec['size'] not in SIZES or type(spec['size']) is not int:
            raise CompareRefused('size', 'needs one of ' + ', '.join(map(str, SIZES)))
    else:
        spec.update(faces=_whole(args, 'faces', 500, 200000, 12000), detail=_whole(args, 'detail', 7, 9, 9),
                    height=pv.number(args.get('height'), .001, 1000, 1.7, 'height'), name=args.get('name', 'model'))
        if not isinstance(spec['name'], str) or not NAME.match(spec['name']):
            raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    return spec


def tool_schema():
    props = pv.request_schema()
    source = dict((k, props['model']['properties'][k]) for k in ('file', 'job', 'sha256'))
    return {'type': 'object', 'required': ['make', 'picture'], 'additionalProperties': False, 'properties': {
        'make': {'type': 'string', 'enum': ['views', 'model'], 'description': 'views: the subject of the picture seen from more directions; model: a closed 3D mesh of it, without colours'},
        'picture': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': source,
                    'description': 'one PNG with the whole subject once, from the front, on a plain or transparent background'},
        'model': dict(props['model'], description='views only: a finished mesh of the subject (upright, facing +z); the pictures then follow its form and fit it exactly, ready for paint'),
        'views': {'type': 'string', 'maxLength': 80, 'default': AROUND, 'description': 'views without model: 2 to 6 of front, left, back, right, turn<degrees> joined by _ ; the default works best'},
        'about': {'type': 'string', 'maxLength': 300, 'description': 'views: what it is, in English, such as "a girl in a blue coat, short hair"'},
        'seed': {'type': 'integer', 'minimum': 0, 'maximum': 2 ** 31 - 1, 'default': 0, 'description': 'another number gives another result'},
        'steps': {'type': 'integer', 'minimum': 8, 'maximum': 100, 'description': 'default 40 for views, 50 for model; fewer is faster and rougher'},
        'guidance': {'type': 'number', 'minimum': 1.01, 'maximum': 15, 'description': 'how strictly it follows the picture and text; default 3 for views, 7 for model'},
        'size': {'type': 'integer', 'enum': list(SIZES), 'default': 768, 'description': 'views: side of each picture; smaller needs less GPU memory'},
        'faces': {'type': 'integer', 'minimum': 500, 'maximum': 200000, 'default': 12000, 'description': 'model: about how many triangles; sop_graph_job takes up to 20000 points per node'},
        'detail': {'type': 'integer', 'minimum': 7, 'maximum': 9, 'default': 9, 'description': 'model: fineness of the surface search; 8 is faster'},
        'height': {'type': 'number', 'minimum': .001, 'maximum': 1000, 'default': 1.7, 'description': 'model: metres from bottom to top'},
        'name': {'type': 'string', 'pattern': NAME.pattern.replace(r'\Z', '$'), 'default': 'model', 'description': 'model: file name'},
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

def _frames(model, names, side):
    """How the server looks at the mesh for each picture: the box middle in the middle, its longest side 1 / FRAME of the picture."""
    low, high = model.limits()
    size, middle = max(b - a for a, b in zip(low, high)), [(a + b) / 2. for a, b in zip(low, high)]
    if size <= 0:
        raise CompareRefused('model', 'has no size')
    step, out = FRAME * size / side, []
    for name in names:
        turn, up = pv.direction(name)
        # top and bottom are drawn with the front the other way up, as the model learned them
        view = look_mesh.View(180 if up else turn, up)
        x, y, _ = view.flat(middle)
        out.append((view, x - step * side / 2, y + step * side / 2, step))
    return out


def _begin(spec, args, runs, import_folder):
    from measurement_report import _file_bytes
    found = generator()
    if found['state'] != 'ready':
        raise CompareRefused('make', 'the generator is %s. %s' % (found['state'].replace('_', ' '), found['action']))
    if spec['make'] not in found['parts']:
        raise CompareRefused('make', 'only %s is installed; the user runs generator_setup.py with --parts %s for it' % (' and '.join(found['parts']), spec['make']))
    if _alive():
        raise CompareRefused('make', 'one is running already: ask for it with {"job": "%s"}, or end it with stop' % RUNNING['job'])
    data, label = _file_bytes(spec['picture'], 'picture', runs, import_folder)
    try:
        look = look_mesh.Picture(data)
        warnings = _doubts(look, pv.figures(look, 1, tolerance=spec['background_tolerance'])[0])
    except look_mesh.LookError as refused:
        raise CompareRefused('picture', '%s: %s' % (label, refused))
    request = dict((k, v) for k, v in spec.items() if k not in ('picture', 'model', 'wait'))
    model = None
    if spec['make'] == 'views':
        request['views'] = [{'name': n, 'direction': list(pv.direction(n))} for n in spec['views']]
        request['mesh'] = spec['model'] is not None
        if spec['model']:
            model, model_label = pv.load_model(spec['model'], runs, import_folder)
            frames = _frames(model, spec['views'], spec['size'])
            request['frames'] = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in frames]
        elif '_'.join(spec['views']) != AROUND:
            warnings.append('the image model learned the directions %s: others are less certain' % AROUND)
    job = uuid.uuid4().hex
    folder = os.path.join(runs, job)
    os.makedirs(os.path.join(folder, 'artifacts', 'export'))
    if model is not None:
        used = dict((v, k) for k, v in enumerate(model.used))
        _dump(folder, 'points.bin', 'f', (c for v in model.used for c in model.points[v]))
        _dump(folder, 'triangles.bin', 'I', (used[v] for t in model.triangles for v in t))
        faces = array.array('i')
        for view, x, y, s in frames:
            faces.extend(look_mesh.Drawing(model, view, x, y, s, spec['size'], spec['size']).face)
        _dump(folder, 'faces.bin', 'i', faces)
    with open(os.path.join(folder, 'picture.png'), 'xb') as out:
        out.write(data)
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


def _doubts(look, figure):
    """What is wrong with the picture as a reference: too small, cut off, several figures."""
    mask, step, left, top = figure
    height, width, out = len(mask) * step, max(len(row) for row in mask) * step, []
    if height < 400:
        out.append('the subject is only %d pixels high: from 700 on small forms are seen better' % height)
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
    block = dict((n, 'job_%s_%s.png' % (job, n)) for n in names if n not in ('top', 'bottom'))
    if own:
        block['front'] = own
    return dict(block, extra=','.join('%s=job_%s_%s.png' % (n, job, n) for n in names if n in ('top', 'bottom')))


def _finish(folder, job, status):
    """The files of a finished worker, read back, recorded and described."""
    with open(os.path.join(folder, 'ASKED.json'), encoding='utf-8') as source:
        asked = json.load(source)
    with open(os.path.join(folder, 'REQUEST.json'), encoding='utf-8') as source:
        request = json.load(source)
    warnings, info = list(asked['warnings']), status.get('info') or {}
    reply = {'job': job, 'state': 'done', 'seconds': status['seconds'], 'seed': request['seed']}
    if request['make'] == 'model':
        files, facts, model = _write_mesh(folder, request['name'])
        reply.update(facts)
        if facts['open_edges']:
            warnings.append('%d edges are open or shared by more than two faces: fuse, clean or remesh before booleans and simulations' % facts['open_edges'])
        if info.get('crumbs_removed'):
            warnings.append('%d loose crumbs were left out' % info['crumbs_removed'])
        from section_loft import picture
        shown = picture(model.points, model.triangles)
        use = ('Look at it: front, left and from above. The .glb is a model for picture_compare, picture_fit, review_open and picture_generate make views; the .obj is node job_output {job, sha256, '
               'format "obj", max_points %d} of sop_graph_job (uv_auto, sculpt, paint). The back and what is hidden are guessed; triangles, no uv, no colours.' % facts['points'])
    else:
        files, names = [], [v['name'] for v in request['views']]
        for name in ['sheet'] + names:
            with open(os.path.join(folder, 'artifacts', 'export', name + '.png'), 'rb') as source:
                data = source.read(cs.MAX_BYTES)
            read = look_mesh.Picture(data)
            if (read.width, read.height) != (request['size'] * (len(names) if name == 'sheet' else 1), request['size']):
                raise ValueError('the generator left a picture of the wrong size')
            files.append({'file': name + '.png', 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
            if name == 'sheet':
                shown = _smaller(data, 1200)
        reply.update(order='_'.join(names), sheet='job_%s_sheet.png' % job)
        if request['mesh']:
            reply['paint'] = _paint(job, names, asked['arguments']['picture'])
        use = ('Look at the pictures: the same subject in all of them? Else another seed. paint is the ready paint block of sop_graph_job for this mesh (its front is your picture, whose face is better than a drawn one); without a mesh sheet and order go there; '
               '{job, sha256} is a picture of picture_compare and picture_fit. These are colours, not normals: not for turnaround_body.')
    record = dict(files[0], files=files, request=asked['arguments'])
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
