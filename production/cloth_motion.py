"""cloth_motion_job: a skirt or cape that gives way to the moving body.  One Vellum simulation per motion with the posed body as a
moving collider; bones that follow the simulated cloth; a new skinned .glb with these bones and the motions as animations.

Parent (Python 3): validate -> write_input (poses body and garment, into the job folder) -> the worker -> finish (writes the .glb,
checks it with clothes_check against the file as it was, and keeps it only when fewer places fail).
Worker (Python 2.7): simulate.  Everything the worker sees is in the rest frame of the joint the garment hangs from, so the held edge
stands still there.
"""
import hashlib
import json
import math
import os
import re

INPUT, REPORT, RECORD = 'cloth_input.json', 'cloth_motion.json', 'CLOTH_MOTION.json'
HIP = 'cloth_motion.hip'
FPS, SETTLE = 24, 12        # frames the cloth hangs still before the motion starts
MAX_POINTS, MAX_COLLIDER = 4000, 5000
MAX_FRAMES, MAX_WORK = 400, 500000        # simulated frames; garment points x simulated frames, all motions together
MAX_MOTIONS = 4
MAX_INFLUENCE_BONES = 96
SOLVE_SECONDS = 210.
KEYS = {'skin', 'body', 'garment', 'over', 'motions', 'joints', 'parent', 'hold', 'columns', 'links', 'slow', 'cloth', 'prefix', 'name'}
CLOTH = {'thickness': (.001, .05, .006), 'bend_stiffness': (.0001, 100., .1), 'substeps': (1, 5, 3)}
PREFIX = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,23}\Z')


# ---- request ---------------------------------------------------------------------------------------------------------

def _refused(where, reason):
    from input_errors import InputError
    return InputError(where, reason)


def validate(args):
    """The checked request; the skin, body and motions are read as clothes_check reads them."""
    import clothes_check as cc
    from compare_skinned import CompareRefused
    if not isinstance(args, dict) or set(args) - KEYS or not {'skin', 'body', 'garment'} <= set(args):
        raise _refused('', 'cloth_motion_job takes skin, body, garment and optional ' + ', '.join(sorted(KEYS - {'skin', 'body', 'garment'})))

    def number(value, low, high, default, where, whole=False):
        if value is None:
            return default
        if type(value) not in ((int,) if whole else (int, float)) or not low <= value <= high:
            raise _refused(where, 'needs a %snumber from %g to %g' % ('whole ' if whole else '', low, high))
        return value
    try:
        motions = args.get('motions', ['walk', 'squat'])
        base = cc.validate(dict({'skin': args['skin'], 'body': args['body'], 'clothes': [args['garment']], 'motions': motions, 'fps': FPS},
                                **({'joints': args['joints']} if 'joints' in args else {})))
    except CompareRefused as refused:
        path = re.sub(r'^clothes\[0\](\.mesh)?$', 'garment', refused.path)
        raise _refused(path, str(refused))
    if not isinstance(args['garment'], str):
        raise _refused('garment', 'needs the name of one mesh')
    over = args.get('over', [])
    if not isinstance(over, list) or len(over) > 4 or not all(isinstance(n, str) and 1 <= len(n) <= 128 for n in over) or len(set(over)) != len(over) \
            or args['garment'] in over:
        raise _refused('over', 'needs up to 4 names of other meshes worn over the garment')
    if len(base['motions']) > MAX_MOTIONS:
        raise _refused('motions', 'needs 1 to %d motions' % MAX_MOTIONS)
    parent = args.get('parent')
    if parent is not None and (not isinstance(parent, str) or not 1 <= len(parent) <= 128):
        raise _refused('parent', 'needs the name of a joint of the skin')
    cloth = args.get('cloth', {})
    if not isinstance(cloth, dict) or set(cloth) - set(CLOTH):
        raise _refused('cloth', 'takes ' + ', '.join(sorted(CLOTH)))
    prefix, name = args.get('prefix', 'cloth'), args.get('name', 'cloth_motion')
    if not isinstance(prefix, str) or not PREFIX.match(prefix):
        raise _refused('prefix', 'needs 1 to 24 letters, digits or _ not starting with a digit')
    if not isinstance(name, str) or not re.match(r'^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}\Z', name):
        raise _refused('name', 'needs 1 to 64 letters, digits, spaces, _ or - (without .glb)')
    spec = {'base': base, 'garment': args['garment'], 'over': over, 'parent': parent, 'hold': number(args.get('hold'), .001, 1., .03, 'hold'),
            'columns': number(args.get('columns'), 4, 24, 12, 'columns', True), 'links': number(args.get('links'), 1, 6, 3, 'links', True),
            'slow': float(number(args.get('slow'), 1, 6, 2, 'slow')), 'prefix': prefix, 'name': name,
            'cloth': dict((k, number(cloth.get(k), low, high, default, 'cloth.' + k, k == 'substeps')) for k, (low, high, default) in CLOTH.items())}
    if spec['columns'] * spec['links'] > MAX_INFLUENCE_BONES:
        raise _refused('columns', 'columns x links must stay within %d bones' % MAX_INFLUENCE_BONES)
    return spec


def tool_schema():
    import clothes_check as cc
    shared = cc.tool_schema()['properties']
    number = lambda low, high, default, text, kind='number': {'type': kind, 'minimum': low, 'maximum': high, 'default': default, 'description': text}
    return {'type': 'object', 'required': ['skin', 'body', 'garment'], 'additionalProperties': False, 'properties': {
        'skin': shared['skin'], 'body': dict(shared['body'], description='what the garment must stay outside of: the body and tight clothes under the garment'),
        'garment': {'type': 'string', 'maxLength': 128, 'description': 'the mesh to simulate: a skirt, a coat tail or a cape as a mesh of its own'},
        'over': {'type': 'array', 'maxItems': 4, 'uniqueItems': True, 'items': {'type': 'string', 'maxLength': 128},
                 'description': 'meshes with parts worn over the garment, such as a belt: their connected pieces that lie on it (within 3 cm everywhere) follow it. '
                                'Do not name such a belt in body: it leaves the cloth no room'},
        'motions': dict(shared['motions'], maxItems=MAX_MOTIONS, description='as motions of clothes_check (default walk and squat); each becomes an animation of the file'),
        'joints': shared['joints'],
        'parent': {'type': 'string', 'maxLength': 128, 'description': 'the joint the garment hangs from (default: the one its upper edge follows most)'},
        'hold': number(.001, 1, .03, 'm below the highest point of the garment that stay fixed to the parent (the waistband)'),
        'columns': number(4, 24, 12, 'bones around the garment', 'integer'), 'links': number(1, 6, 3, 'bones from the waistband to the hem', 'integer'),
        'slow': number(1, 6, 2, 'the motion is simulated this many times slower, so that the cloth is not flung about'),
        'cloth': {'type': 'object', 'additionalProperties': False, 'properties': {
            'thickness': number(.001, .05, .006, 'm the cloth keeps from the body'), 'bend_stiffness': number(.0001, 100, .1, 'higher keeps the folds of the model'),
            'substeps': number(1, 5, 3, 'more for fast motions', 'integer')}},
        'prefix': {'type': 'string', 'pattern': PREFIX.pattern, 'default': 'cloth', 'description': 'the new bones are <prefix>_<column>_<link>'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'cloth_motion', 'description': 'name of the new .glb, without .glb'}}}


# ---- parent, before the worker ------------------------------------------------------------------------------------------

def _welded(points, triangles):
    """(places, triangles by place, place of every vertex)"""
    number, places, of = {}, [], []
    for p in points:
        key = tuple(int(round(v * 1e5)) for v in p)
        if key not in number:
            number[key] = len(places)
            places.append(p)
        of.append(number[key])
    faces = [tuple(of[v] for v in t) for t in triangles]
    return places, [t for t in faces if len(set(t)) == 3], of


def _apply(m, p):
    return tuple(m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r] for r in range(3))


def read_model(spec, runs, import_folder=None):
    """Everything the parent knows about the file: used before and again after the worker."""
    import clothes_check as cc
    from compare_skinned import CompareRefused, source_bytes
    from glb_io import inverse, multiply
    base = spec['base']

    def load(source, where, triangles=True):
        data, label = source_bytes(source, where, runs, import_folder)
        load.data = data
        try:
            return cc._load(data), {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
        except (ValueError, KeyError, IndexError, TypeError) as error:
            if isinstance(error, CompareRefused):
                raise
            raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
    load.runs, load.folder = runs, import_folder
    read, skin = load(base['skin'], 'skin')
    data = load.data
    body, garment = cc.Part(read, base['body'], 'body'), cc.Part(read, base['clothes'], 'garment')
    if not read['meshes'][spec['garment']]['skinned']:
        raise CompareRefused('garment', 'mesh %s has no skin: character_rig with bind follow gives it one' % spec['garment'])
    if max(math.dist(a, row[0]) for a, row in zip(garment.rest, garment.rows)) > 1e-3:
        raise CompareRefused('skin', 'the file is not bound in its rest pose, which this job needs')
    if spec['over']:
        from cloth_over import riders
        for k, name in enumerate(spec['over']):
            if name not in read['meshes'] or not read['meshes'][name]['skinned']:
                raise CompareRefused('over[%d]' % k, 'the file has no skinned mesh ' + name)
        riders(read, spec['garment'], spec['over'])
    times, came, _ = cc._times(read, skin, base, load)
    places, faces, of = _welded(garment.rest, garment.surface.triangles)
    top = max(p[1] for p in places)
    held = [k for k, p in enumerate(places) if p[1] >= top - spec['hold']]
    if len(held) < 3 or len(held) == len(places):
        raise CompareRefused('hold', '%d of %d points would be held: it is a length in metres below the highest point' % (len(held), len(places)))
    parent = spec['parent']
    if parent is None:
        total = {}
        edge = set(held)
        for v, k in enumerate(of):
            if k in edge:
                for joint, w in garment.rows[v][1]:
                    total[joint] = total.get(joint, 0.) + w
        parent = max(sorted(total), key=total.get)
    if parent not in read['joints']:
        raise CompareRefused('parent', 'the skin has no joint ' + parent)
    rest = inverse(read['joints'][parent]['world'])
    carried = [multiply(worlds[parent], rest) for _, _, worlds in times]
    return {'read': read, 'data': data, 'skin': skin, 'body': body, 'garment': garment, 'times': times, 'came': came, 'places': places, 'faces': faces,
            'of': of, 'held': held, 'parent': parent, 'carried': carried}


def collider(model):
    """(rest places, faces, [places in the frame of the parent at each time]) of the body near the garment, without the arms."""
    import clothes_check as cc
    import motion_presets as presets
    from glb_io import inverse
    read, body = model['read'], model['body']
    try:
        roles = presets.roles(read, None)
    except cc.CompareRefused:
        roles = {}
    arms = set(roles[r] for r in ('upper_arm_l', 'upper_arm_r') if r in roles)
    skip = set(j for j in read['joints'] if j in arms or arms & set(presets.above(read, j)))
    high = max(p[1] for p in model['places']) + .15
    follows = [max(pairs, key=lambda pair: pair[1])[0] for _, pairs in body.rows]
    use = [not (cc._name(j) in skip or p[1] > high) for j, p in zip(follows, body.rest)]
    places, _, of = _welded(body.rest, [])
    first = {}
    for v, k in enumerate(of):
        first.setdefault(k, v)
    triangles = [t for t in body.surface.triangles if all(use[v] for v in t)]
    kept = sorted(set(of[v] for t in triangles for v in t))
    number = dict((k, n) for n, k in enumerate(kept))
    faces = [tuple(number[of[v]] for v in t) for t in triangles]
    faces = [t for t in faces if len(set(t)) == 3]
    rows, frames = [body.rows[first[k]] for k in kept], []
    for (_, _, worlds), carried in zip(model['times'], model['carried']):
        matrices, back = cc._Matrices(read, worlds), inverse(carried)
        frames.append([_apply(back, cc._place(p, pairs, matrices)) for p, pairs in rows])
    return [places[k] for k in kept], faces, frames


def check(args, runs, import_folder=None):
    """Refuse before Houdini starts what can be seen in the files."""
    from compare_skinned import CompareRefused
    try:
        _prepared(validate(args), runs, import_folder)
    except CompareRefused as refused:
        path = re.sub(r'^(clothes|garment)(\[0\])?(\.mesh)?$', 'garment', refused.path)
        raise _refused(path, str(refused))


def write_input(run, spec, runs, import_folder=None):
    """Pose the body, write the worker's input into the job folder and return its SHA-256."""
    raw = json.dumps(_prepared(spec, runs, import_folder), separators=(',', ':'), allow_nan=False).encode('ascii')
    with open(os.path.join(str(run), INPUT), 'xb') as out:
        out.write(raw)
    return hashlib.sha256(raw).hexdigest()


def _prepared(spec, runs, import_folder):
    from compare_skinned import CompareRefused
    model = read_model(spec, runs, import_folder)
    rest, faces, frames = collider(model)
    if not faces:
        raise CompareRefused('body', 'no face of the body lies near the garment')
    if len(model['places']) > MAX_POINTS or len(rest) > MAX_COLLIDER:
        raise CompareRefused('garment', 'the garment has %d points (at most %d) and the body near it %d (at most %d): reduce them with quad_reduce first'
                             % (len(model['places']), MAX_POINTS, len(rest), MAX_COLLIDER))
    motions, first = [], 0
    for item in model['came']:
        count = item['times']
        here, last = frames[first], frames[first + count - 1]
        loop = count > 2 and max(math.dist(a, b) for a, b in zip(here, last)) < 1e-3 and max(math.dist(a, b) for a, b in zip(here, rest)) > .01
        motions.append({'label': item['label'], 'first': first, 'count': count, 'loop': loop})
        first += count
    total = sum(simulated_frames(m, spec['slow']) for m in motions)
    if total > MAX_FRAMES or total * len(model['places']) > MAX_WORK:
        raise CompareRefused('motions', '%d frames x %d points would be simulated, at most %d frames and %d together: use fewer or shorter motions, or a smaller slow'
                             % (total, len(model['places']), MAX_FRAMES, MAX_WORK))
    flat = lambda shape: [round(v, 6) for p in shape for v in p]
    return {'version': 1, 'points': flat(model['places']), 'faces': [v for t in model['faces'] for v in t], 'held': model['held'], 'body': flat(rest),
             'body_faces': [v for t in faces for v in t], 'frames': [flat(f) for f in frames], 'motions': motions,
             'columns': spec['columns'], 'links': spec['links'], 'slow': spec['slow'], 'cloth': spec['cloth']}


def simulated_frames(motion, slow):
    return SETTLE + int(math.ceil((motion['count'] - 1) * slow)) * (2 if motion['loop'] else 1) + 1


# ---- worker ----------------------------------------------------------------------------------------------------------------

def moving_code(motion, slow):
    """VEX: the body at the time of the frame, between two of its stored poses; it goes from rest to the first pose while the cloth settles."""
    span = motion['count'] - 1
    wrap = 'if (t > %d) t -= %d;\n' % (span, span) if motion['loop'] else ''
    return ('float t = (@Frame - %d) / %.6f;\n'
            'if (t < 0) {\n    vector a = point(0, "m0000", @ptnum);\n    @P = lerp(@P, a, smooth(1, %d, @Frame));\n} else {\n'
            '%st = clamp(t, 0, %d);\nint k = min(int(t), %d);\n'
            'vector a = point(0, sprintf("m%%04d", k), @ptnum), b = point(0, sprintf("m%%04d", k + 1), @ptnum);\n@P = lerp(a, b, t - k);\n}\n'
            % (SETTLE, slow, SETTLE, wrap, span, max(span - 1, 0)))


def frame_of(motion, slow, k):
    """The simulated frame that shows sample k of the motion; the second round of a loop."""
    return SETTLE + ((motion['count'] - 1 if motion['loop'] else 0) + k) * slow


def _geometry(hou, path, points, faces, stored=(), held=()):
    """A .bgeo.sc with outward polygons (Houdini lists corners clockwise), stored poses and the group hold."""
    geo = hou.Geometry()
    made = geo.createPoints([hou.Vector3(p) for p in points])
    for t in faces:
        polygon = geo.createPolygon()
        for v in reversed(t):
            polygon.addVertex(made[v])
    for name, shape in stored:
        geo.addAttrib(hou.attribType.Point, name, (0., 0., 0.))
        geo.setPointFloatAttribValues(name, shape)
    if held:
        group = geo.createPointGroup('hold')
        group.add([made[v] for v in held])
    geo.saveToFile(path)


def _followed(value, motion, shapes, weights, solved, frames, late):
    """The part of the report about one motion: how good the cloth is, and the moves of the bones that follow it."""
    import numpy as np
    import cloth_bones
    rest, faces = np.array(value['points']).reshape(-1, 3), np.array(value['body_faces']).reshape(-1, 3)
    bodies = [np.array(pose).reshape(-1, 3) for pose in value['frames'][motion['first']:motion['first'] + motion['count']]]
    away = [cloth_bones.depths(s, b, cloth_bones.point_normals(b, faces))[0] for s, b in zip(shapes, bodies)]
    moves, facts = cloth_bones.fit(rest, weights, shapes, bodies, faces, value['cloth']['thickness'] * .7, late=late)
    return {'label': motion['label'], 'simulated_frames': frames, 'solve_seconds': round(solved, 2),
            'cloth_points_inside': int((np.max(away, axis=0) > .002).sum()), 'cloth_deepest': round(max(0., float(np.max(away))), 5),
            'bones': dict((k, round(v, 5) if isinstance(v, float) else v) for k, v in facts.items()),
            'moves': [[[round(float(v), 7) for v in m.T.ravel()] for m in frame] for frame in moves]}


def _write_report(out, digest, heads, weights, motions, seconds):
    rows = []
    for row in weights:
        pairs = sorted(((float(w), int(b)) for b, w in enumerate(row) if w > 1e-5), reverse=True)[:4]
        total = sum(w for w, _ in pairs)
        rows.append([[b, round(w / total, 7)] for w, b in pairs])
    report = {'version': 1, 'input_sha256': digest, 'heads': [[[round(float(v), 7) for v in p] for p in column] for column in heads], 'weights': rows,
              'motions': motions, 'seconds': round(seconds, 2)}
    with open(os.path.join(out, REPORT), 'wb') as handle:
        handle.write(json.dumps(report, separators=(',', ':'), allow_nan=False).encode('ascii'))


def simulate(hou, cwd, out, digest):
    """Worker: solve every motion, fit the bones, save the HIP and the report."""
    import time
    import numpy as np
    import cloth_bones
    from job_stages import mark
    from sim_build import build_sim
    from sim_spec import PARAMS
    began = time.time()
    with open(os.path.join(cwd, INPUT), 'rb') as handle:
        raw = handle.read()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('the prepared input changed')
    value = json.loads(raw.decode('ascii'))
    shape = lambda flat: [flat[k:k + 3] for k in range(0, len(flat), 3)]
    points, faces, slow = shape(value['points']), shape(value['faces']), value['slow']
    heads, weights = cloth_bones.layout(np.array(points), value['held'], value['columns'], value['links'])
    folder = os.path.join(out, 'imports')
    os.mkdir(folder)
    hou.hscript('set -g HIP = "%s"' % out.replace('\\', '/'))
    hou.setFps(FPS)
    _geometry(hou, os.path.join(folder, 'garment.bgeo.sc'), points, faces, held=value['held'])
    root = hou.node('/obj').createNode('geo', 'cloth_motion', run_init_scripts=False)
    garment = root.createNode('file', 'garment', run_init_scripts=False)
    garment.parm('file').set('$HIP/imports/garment.bgeo.sc')
    longest = max(simulated_frames(m, slow) for m in value['motions'])
    hou.playbar.setFrameRange(1, longest)
    params = dict((k, v[3]) for k, v in PARAMS['sim_cloth'].items())
    params.update(value['cloth'], ground=0, self_collisions=0, pin_group='hold', frame=longest)
    said = []
    mark(cwd, 'assembly')
    for n, motion in enumerate(value['motions']):
        poses = value['frames'][motion['first']:motion['first'] + motion['count']]
        _geometry(hou, os.path.join(folder, 'body_%d.bgeo.sc' % n), shape(value['body']), shape(value['body_faces']),
                  [('m%04d' % k, pose) for k, pose in enumerate(poses)])
        stored = root.createNode('file', 'body_%d' % n, run_init_scripts=False)
        stored.parm('file').set('$HIP/imports/body_%d.bgeo.sc' % n)
        moving = root.createNode('attribwrangle', 'moving_body_%d' % n, run_init_scripts=False)
        moving.parm('class').set('point')
        moving.parm('snippet').set(moving_code(motion, slow))
        moving.setInput(0, stored)
        subnet = root.createNode('subnet', 'cloth_%d' % n, run_init_scripts=False)
        build_sim(subnet, {'id': 'cloth_%d' % n, 'type': 'sim_cloth', 'params': params}, True)
        subnet.setInput(0, garment)
        subnet.setInput(1, moving)
        solver, wanted, shapes = subnet.node('solver'), {}, [None] * motion['count']
        for k in range(motion['count']):
            wanted.setdefault(int(round(frame_of(motion, slow, k))), []).append(k)
        started = time.time()
        for frame in range(1, max(wanted) + 1):
            hou.setFrame(frame)
            geo = solver.geometry()
            if solver.errors() or geo is None or len(geo.points()) != len(points):
                raise ValueError('the cloth could not be solved at frame %d of %s: %s' % (frame, motion['label'], ' '.join(solver.errors())[:300]))
            for k in wanted.get(frame, ()):
                shapes[k] = np.array(geo.pointFloatAttribValues('P')).reshape(-1, 3)
            if time.time() - began > SOLVE_SECONDS:
                raise ValueError('the time ran out at frame %d of %s: use fewer or shorter motions, or a smaller slow' % (frame, motion['label']))
        if not all(np.isfinite(s).all() for s in shapes):
            raise ValueError('the cloth of %s flew apart: raise slow or cloth.substeps' % motion['label'])
        solved = time.time() - started
        said.append(_followed(value, motion, shapes, weights, solved, max(wanted), lambda: time.time() - began > SOLVE_SECONDS + 15))
    mark(cwd, 'export')
    hou.setFrame(1)
    hou.hipFile.save(os.path.join(out, HIP))
    _write_report(out, digest, heads, weights, said, time.time() - began)


# ---- parent, after the worker ---------------------------------------------------------------------------------------------

def finish(run, args, runs, import_folder=None):
    """Write the .glb, check it and give the reply."""
    import clothes_check as cc
    spec = validate(args)
    out = os.path.join(str(run), 'artifacts')
    with open(os.path.join(str(run), INPUT), 'rb') as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    with open(os.path.join(out, REPORT), 'rb') as handle:
        report = json.loads(handle.read(64 * 1024 * 1024).decode('ascii'))
    model = read_model(spec, runs, import_folder)
    checked = _checked(report, digest, spec, model)
    data, names = written(model, spec, checked)
    if spec['over']:
        from cloth_over import carry
        data, followers = carry(data, spec['garment'], spec['over'])
    again = cc._load(data)
    before = _look(model['read'], spec, model['times'])
    after = _look(again, spec, _animated_times(again, names))        # also halfway between the keys, where a game shows it too
    better = cc._score(after[0]) < cc._score(before[0])
    reply = {'written': better, 'job': run.name, 'garment': spec['garment'], 'parent': model['parent'], 'bones': spec['columns'] * spec['links'],
             'skin': model['skin'], 'motions': [dict((k, v) for k, v in m.items() if k != 'moves') for m in report['motions']],
             'before': cc._count(before[0]), 'after': dict(cc._count(after[0]), ok=after[1], worst=after[2]), 'hip': 'artifacts/' + HIP,
             'seconds': report['seconds'],
             'note': 'before and after count the vertices that fail in these motions, as clothes_check does. motions: cloth_points_inside is the simulated cloth itself, '
                     'bones how near the bones come to it.'}
    if spec['over']:
        reply['over'] = followers
    if not better:
        reply['reason'] = ('the garment with bones is no better than before, so no file was written: look at motions. cloth_points_inside high: raise slow, '
                           'cloth.substeps or cloth.thickness; only bones.points_inside high: more columns or links')
        return reply
    folder = os.path.join(out, 'export')
    os.makedirs(folder)
    name = spec['name'] + '.glb'
    with open(os.path.join(folder, name), 'xb') as handle:
        handle.write(data)
    sha = hashlib.sha256(data).hexdigest()
    with open(os.path.join(str(run), RECORD), 'x', encoding='utf-8') as handle:
        json.dump({'file': name, 'sha256': sha, 'bytes': len(data), 'request': args}, handle, indent=2)
    from file_export import deliver_exports
    if deliver_exports(str(run), run.name, folder='export'):
        reply['delivered_to_export_folder'] = True
    reply.update(file=name, sha256=sha, bytes=len(data), animations=names,
                 use='{"job", "sha256"} of this reply is a source for clothes_check ({"animation": name} plays the motion with the cloth), motion_check and picture_compare. '
                     'The new bones <prefix>_<column>_<link> can also be swung by the spring bones of a game engine')
    return reply


def _look(read, spec, times):
    import clothes_check as cc
    body, clothes, ready = cc._model(read, spec['base'])
    step = max(1, int(math.ceil(cc._work(body, clothes, times) / float(cc.MAX_WORK))))
    some = times[::step + 1 - step % 2]        # odd, so that times on the keys and between them both stay in
    found, _ = cc._scan(read, body, clothes, some, ready)
    listed, _ = cc._report(body, clothes, found, spec['base']['tolerance'])
    return found, cc._passed(clothes, found, spec['base']['tolerance']), listed[0]


def _animated_times(read, names):
    """The keys and halfway between them: two looks, so that a long motion stays within what one look may hold."""
    import motion_check as mc
    out = []
    for name in names:
        times, frames, _ = mc._animated(read, {'motion': {'animation': name}, 'fps': FPS}, read)
        rows = list(zip(times, frames))
        if len(times) > 1:
            between, frames, _ = mc._animated(read, {'motion': {'animation': name}, 'fps': FPS, 'range': [times[0] + .5 / FPS, times[-1]]}, read)
            rows = sorted(rows + list(zip(between, frames)), key=lambda row: row[0])
        out += [(name, t, worlds) for t, worlds in rows]
    return out


def _checked(report, digest, spec, model):
    """The worker's report, held against the request."""
    bones = spec['columns'] * spec['links']
    fine = lambda v: type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e4
    if report.get('version') != 1 or report.get('input_sha256') != digest or len(report['motions']) != len(model['came']):
        raise ValueError('the cloth report does not belong to this request')
    if len(report['heads']) != spec['columns'] or any(len(c) != spec['links'] + 1 or not all(len(p) == 3 and all(map(fine, p)) for p in c) for c in report['heads']):
        raise ValueError('the bones of the cloth report are not valid')
    if len(report['weights']) != len(model['places']):
        raise ValueError('the weights of the cloth report are not valid')
    for row in report['weights']:
        if not 1 <= len(row) <= 4 or any(type(b) is not int or not 0 <= b <= bones or not fine(w) or w < 0 for b, w in row) or abs(sum(w for _, w in row) - 1) > 1e-4:
            raise ValueError('the weights of the cloth report are not valid')
    for motion, came in zip(report['motions'], model['came']):
        if motion['label'] != came['label'] or len(motion['moves']) != came['times'] or any(
                len(frame) != bones or not all(len(m) == 16 and all(map(fine, m)) for m in frame) for frame in motion['moves']):
            raise ValueError('the moves of the cloth report are not valid')
    return report


def written(model, spec, report):
    """(bytes, [animation names]): the file with new joints, a skin of its own for the garment and one animation per motion."""
    import struct
    import clothes_check as cc
    from glb_io import (ARRAY_BUFFER, BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, USHORT, WIDTH, _pack, decompose, inverse, multiply)
    read, links = model['read'], spec['links']
    document, blob = json.loads(json.dumps(read['document'])), bytearray(read['blob'])
    used = set(node.get('name') for node in document['nodes'])

    def add(component, kind, values, target=None, **more):
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(component, values)
        view = {'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)}
        if target:
            view['target'] = target
        document['bufferViews'].append(view)
        blob.extend(raw)
        document['accessors'].append(dict({'bufferView': len(document['bufferViews']) - 1, 'componentType': component, 'count': len(values) // WIDTH[kind], 'type': kind}, **more))
        return len(document['accessors']) - 1
    parent = read['joints'][model['parent']]
    nodes, rests = [], []
    for c, column in enumerate(report['heads']):
        above, above_world = parent['node'], parent['world']
        for k in range(links):
            name = '%s_%d_%d' % (spec['prefix'], c + 1, k + 1)
            if name in used:
                raise ValueError('the file already has a node %s: choose another prefix' % name)
            rest = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.) + tuple(float(v) for v in column[k]) + (1.,)
            local = decompose(multiply(inverse(above_world), rest), 1e-4)
            if local is None:
                raise ValueError('the parent joint is scaled unevenly')
            document['nodes'].append(dict(local, name=name))
            nodes.append(len(document['nodes']) - 1)
            rests.append(rest)
            document['nodes'][above].setdefault('children', []).append(nodes[-1])
            above, above_world = nodes[-1], rest
    # a skin of its own: the joints of the garment's old skin are not needed, only the parent and the new ones
    node, mesh = cc._places(read)[spec['garment']]
    binds = [v for m in [parent['inverse_bind']] + [inverse(r) for r in rests] for v in m]
    skin = {'joints': [parent['node']] + nodes, 'inverseBindMatrices': add(FLOAT, 'MAT4', binds), 'name': spec['prefix'] + '_skin'}
    document['skins'].append(skin)
    document['nodes'][node]['skin'] = len(document['skins']) - 1
    if sum(n.get('mesh') == mesh for n in document['nodes']) > 1:
        document['meshes'].append(json.loads(json.dumps(document['meshes'][mesh])))
        document['nodes'][node]['mesh'] = mesh = len(document['meshes']) - 1
    bones, row_of = spec['columns'] * links, {}
    for (_, v), k in zip(model['garment'].origin, model['of']):
        row_of[v] = report['weights'][k]
    made = {}
    for p, _, first, count, _, _ in cc._primitives(read, spec['garment']):
        attributes = document['meshes'][mesh]['primitives'][p]['attributes']
        for extra in [a for a in attributes if re.match(r'(JOINTS|WEIGHTS)_\d+$', a)]:
            del attributes[extra]
        if first not in made:
            joints, weights = [], []
            for v in range(first, first + count):
                row = row_of.get(v, [[bones, 1.]])
                row = row + [[bones, 0.]] * (4 - len(row))
                joints += [0 if b == bones or not w else b + 1 for b, w in row]
                weights += [w for _, w in row]
            made[first] = add(USHORT, 'VEC4', joints, ARRAY_BUFFER), add(FLOAT, 'VEC4', weights, ARRAY_BUFFER)
        attributes['JOINTS_0'], attributes['WEIGHTS_0'] = made[first]
    names, first = [], 0
    taken = set(a.get('name') for a in document.get('animations', []))
    by_node = dict((j['node'], name) for name, j in read['joints'].items())
    for motion, came in zip(report['motions'], model['came']):
        count = came['times']
        samples = model['times'][first:first + count]
        carried = model['carried'][first:first + count]
        first += count
        start = samples[0][1]
        clock = add(FLOAT, 'SCALAR', [t - start for _, t, _ in samples], min=[0.], max=[samples[-1][1] - start])
        animation = {'name': '%s_%s' % (came['label'].replace(' ', '_'), spec['prefix']), 'samplers': [], 'channels': []}
        while animation['name'] in taken:
            animation['name'] += '_2'
        taken.add(animation['name'])

        def channels(target, locals_):
            parts, before = [decompose(m, 1e-3) for m in locals_], None
            if None in parts:
                raise ValueError('a joint of the motion is sheared, which an animation cannot hold')
            turns = []
            for part in parts:
                turn = part['rotation']
                if before and sum(a * b for a, b in zip(turn, before)) < 0:
                    turn = [-v for v in turn]
                turns += turn
                before = turn
            for path, kind, values in (('translation', 'VEC3', [v for part in parts for v in part['translation']]), ('rotation', 'VEC4', turns)):
                animation['samplers'].append({'input': clock, 'output': add(FLOAT, kind, [float(v) for v in values]), 'interpolation': 'LINEAR'})
                animation['channels'].append({'sampler': len(animation['samplers']) - 1, 'target': {'node': target, 'path': path}})
        for name, joint in read['joints'].items():
            if name not in samples[0][2]:
                continue
            above = read['parents'].get(joint['node'])
            still = read['worlds'][above] if above is not None else None
            if above in by_node and by_node[above] in samples[0][2]:
                locals_ = [multiply(inverse(worlds[by_node[above]]), worlds[name]) for _, _, worlds in samples]
            else:
                locals_ = [multiply(inverse(still), worlds[name]) if still else worlds[name] for _, _, worlds in samples]
            channels(joint['node'], locals_)
        placed = [[multiply(multiply(m, tuple(move)), rests[b]) for b, move in enumerate(frame)] for m, frame in zip(carried, motion['moves'])]
        for b, target in enumerate(nodes):
            channels(target, [multiply(inverse(frame[b - 1] if b % links else worlds[model['parent']]), frame[b])
                              for frame, (_, _, worlds) in zip(placed, samples)])
        document.setdefault('animations', []).append(animation)
        names.append(animation['name'])
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob)), names
