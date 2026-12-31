"""Model reviews on disk: named parts and notes pinned to a model, edited by people (review page), AIs (tools) and files.

A review is a folder reviews/<32 hex> next to the server files:

  state.json                 the review (parts, notes, which model); every change makes a new revision
  model_<version>.obj/.glb   a copy of each version of the model the review was used on
  state_<version>.json       the review as it was before the model was changed (review_carry)
  base_<revision>.json       what an exported file held, so that an edited file can be merged with later changes
  review.json                the last export; may be edited in place and read back
  note_<id>.jpg/.png         what the person saw when writing a note
  parts_<sha256>.obj         the parts of one state, read by the part_group and part_names nodes

Every change goes through edit(): a list of operations is applied to a copy, checked, and saved whole or not at all.
A lock file keeps two servers (or the page and a tool) from saving over each other.  Python 3 (parent), no Houdini.
"""
import base64
import contextlib
import copy
import datetime
import hashlib
import json
import os
import re
import threading
import time
import uuid

import review_mesh
from review_mesh import MeshError, from_ranges, rounded, to_ranges

FORMAT = 'model-review/1'
FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'reviews')
ID = re.compile(r'^[0-9a-f]{32}\Z')
SHA = re.compile(r'^[0-9a-f]{64}\Z')
KEY = r'^(?!pl_)[A-Za-z_][A-Za-z0-9_]{0,31}$'
KEY_RE = re.compile(KEY + r'(?!\n)')
COLOR = re.compile(r'^#[0-9a-fA-F]{6}\Z')
BY = re.compile(r'^[^\x00-\x1f\x7f]{1,40}\Z')
STATUS = ('open', 'fixed', 'closed')
KINDS = ('point', 'line', 'area')
PERSON = 'person'
MAX_PARTS, MAX_NOTES, MAX_REPLIES, MAX_PATH, MAX_TEXT, MAX_NAME, MAX_OPS = 64, 300, 50, 64, 2000, 64, 100
MAX_PICTURE = 700 * 1024
MAX_FILE = 8 * 1024 * 1024
MAX_MODEL = 64 * 1024 * 1024
MAX_REVIEWS = 200
PALETTE = ('#4f8ef7', '#f2994a', '#27ae60', '#eb5757', '#9b51e0', '#f2c94c', '#2dc7c1', '#e667a8',
           '#8d6e53', '#a4c639', '#5c6bc0', '#ff8a65')
ABOUT = ('Notes and named parts of a 3D model. Any program or AI may edit this file and give it back (review page: read JSON, '
         'or the review_import tool). Positions are [x, y, z] in model units (Houdini: metres), Y up. To add a note, append '
         '{"kind": "point", "at": [x, y, z], "text": "..."} to notes without id; it is put on the nearest surface. '
         '{"kind": "line", "path": [[x, y, z], ...]} marks a stroke, {"kind": "area", "faces": [[first, count], ...]} a '
         'patch. moment {"motion", "time", "at"} says when in an animation a note was written and where the place was then; at itself is the place at rest. status is open, fixed (done, waiting for the person to look) or closed. replies are {"by", "text"}. parts: key is '
         'the ASCII name used in Houdini, name is free text, faces are ranges [first face number, number of faces] in the '
         'order of the model file; a face belongs to at most one part. Keep format, review, revision and model as they '
         'are: they tell which model and which state the file is about.')
_process_lock = threading.RLock()
_meshes = {}


class ReviewError(ValueError):
    def __init__(self, path, message):
        ValueError.__init__(self, message)
        self.path = path


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ---- files ----------------------------------------------------------------------------------------------------------

def folder_of(review, root=None):
    if not isinstance(review, str) or not ID.match(review):
        raise ReviewError('review', 'needs the 32-hex id of a review, as review_open gives it')
    path = os.path.join(root or FOLDER, review)
    if not os.path.isfile(os.path.join(path, 'state.json')) or os.path.islink(path):
        raise ReviewError('review', 'no review %s in this server folder; review_open without arguments lists them' % review)
    return path


def _write(path, data):
    part = '%s.%s.tmp' % (path, uuid.uuid4().hex[:8])
    with open(part, 'wb') as out:
        out.write(data)
    for attempt in range(20):
        try:
            os.replace(part, path)
            return
        except PermissionError:  # Windows: another process is reading the old file
            if attempt == 19:
                os.remove(part)
                raise
            time.sleep(.05)


def _read(path, limit=MAX_FILE):
    with open(path, 'rb') as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ReviewError('', 'a review file is larger than %d bytes' % limit)
    return data


def dump(value, **options):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, **options).encode('utf-8')


@contextlib.contextmanager
def locked(folder, wait=30., stale=300.):
    """One writer at a time, across threads and server processes."""
    path, limit = os.path.join(folder, 'lock'), time.monotonic() + wait
    with _process_lock:
        while True:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
                break
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - os.path.getmtime(path) > stale:
                        os.remove(path)
                        continue
                except OSError:
                    pass
                if time.monotonic() > limit:
                    raise ReviewError('review', 'another program is changing this review; try again in a moment')
                time.sleep(.05)
        try:
            yield
        finally:
            with contextlib.suppress(OSError):
                os.remove(path)


def load(review, root=None):
    return json.loads(_read(os.path.join(folder_of(review, root), 'state.json')).decode('utf-8'))


def save(state, folder):
    state['revision'] += 1
    state['updated_at'] = now()
    _write(os.path.join(folder, 'state.json'), dump(state, separators=(',', ':')))


def model_name(state):
    return 'model_%d.%s' % (state['model']['version'], state['model']['kind'])


def parse(data, kind):
    try:
        return review_mesh.read_glb(data) if kind == 'glb' else review_mesh.read_obj(data)
    except MeshError as refused:
        raise ReviewError('model', str(refused))
    except ValueError as refused:
        raise ReviewError('model', 'the %s cannot be used: %s' % (kind.upper(), refused))


def mesh_of(state, folder):
    """The model of a review from the review's own copy, kept in memory for the next call."""
    digest = state['model']['sha256']
    with _process_lock:
        if digest not in _meshes:
            data = _read(os.path.join(folder, model_name(state)), MAX_MODEL)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ReviewError('review', 'the copy of the model in this review was changed')
            while len(_meshes) >= 3:
                _meshes.pop(next(iter(_meshes)))
            _meshes[digest] = parse(data, state['model']['kind'])
        return _meshes[digest]


# ---- the model ------------------------------------------------------------------------------------------------------

def _model_source(value):
    text = lambda v, rule: isinstance(v, str) and rule.match(v)
    if isinstance(value, dict) and set(value) == {'job', 'sha256'} and text(value['job'], ID) and text(value['sha256'], SHA):
        return dict(value)
    if isinstance(value, dict) and set(value) == {'file', 'sha256'} and text(value['sha256'], SHA) \
            and isinstance(value['file'], str) and value['file'].lower().endswith(('.obj', '.glb')):
        return dict(value)
    raise ReviewError('model', 'needs {"job", "sha256"} (the sha256 of any geometry file or .glb export in the reply of an earlier '
                               'job) or {"file", "sha256"} of an .obj or .glb that list_import_files shows')


def model_bytes(source, runs):
    """(bytes, 'obj' | 'glb', label) of a verified job output or an import file."""
    import job_outputs
    if 'file' in source:
        from file_io import FILE_RE, import_dir, import_files
        if not FILE_RE.match(source['file']):
            raise ReviewError('model.file', 'needs a plain file name')
        try:
            path = dict(import_files(import_dir())).get(source['file'])
        except ValueError as refused:
            raise ReviewError('model.file', str(refused))
        if path is None:
            raise ReviewError('model.file', '%s is not in the import folder' % source['file'])
        name, wanted, label = source['file'], source['sha256'], source['file']
    else:
        run = os.path.join(runs, source['job'])
        from compare_skinned import CompareRefused, source_bytes, written_record
        if written_record(run):     # a .glb of character_rig, hair_locks or clothes_check
            try:
                data, label = source_bytes(source, 'model', runs)
            except CompareRefused as refused:
                raise ReviewError(refused.path, str(refused))
            return data, 'glb', label
        try:
            process = job_outputs._read_json(os.path.join(run, 'PROCESS.json'), 'PROCESS.json')
        except ValueError:
            raise ReviewError('model.job', 'no finished job %s in this server folder' % source['job'])
        if process.get('assembly_verified') is True:
            try:
                data, label = source_bytes(source, 'model', runs)
            except CompareRefused as refused:
                raise ReviewError(refused.path, str(refused))
            return data, 'glb', label
        if process.get('sop_readback_verified') is not True:
            raise ReviewError('model.job', 'job %s has no verified geometry' % source['job'])
        result = job_outputs._read_json(os.path.join(run, 'artifacts', 'RESULT.json'), 'RESULT.json')
        files = result.get('files') or {}
        if source['sha256'] not in [f.get('sha256') for f in files.values() if isinstance(f, dict)]:
            raise ReviewError('model.sha256', 'job %s lists no file with that SHA-256' % source['job'])
        # The OBJ keeps Houdini's own polygons; the GLB has triangles.
        name = next((n for n in ('geometry.obj', 'geometry.glb') if n in files), None)
        if name is None:
            raise ReviewError('model.job', 'job %s was delivered as hip_bgeo, which only Houdini can read: send it again with '
                              'delivery hip_bgeo_obj (or hip_bgeo_glb); a job_output node of this job is enough' % source['job'])
        path, wanted, label = os.path.join(run, 'artifacts', name), files[name].get('sha256'), 'job %s' % source['job']
    try:
        if os.path.islink(path) or os.path.getsize(path) > MAX_MODEL:
            raise ReviewError('model', 'the model file is larger than %d bytes' % MAX_MODEL)
        data = _read(path, MAX_MODEL)
    except OSError:
        raise ReviewError('model', 'the model file cannot be read')
    if hashlib.sha256(data).hexdigest() != wanted:
        raise ReviewError('model.sha256', 'the file does not have that SHA-256 (it changed or the hash is wrong)')
    return data, 'glb' if name.lower().endswith('.glb') else 'obj', label


def _model(source, data, kind, label, mesh, version):
    return {'source': source, 'kind': kind, 'label': label, 'sha256': hashlib.sha256(data).hexdigest(), 'version': version,
            'faces': len(mesh.faces), 'points': len(mesh.points), 'low': rounded(mesh.low), 'high': rounded(mesh.high)}


def _text(value, path, limit=MAX_TEXT, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not value.strip() and not empty) \
            or any(ord(c) < 32 and c not in '\n\t' for c in value) or any(0xd800 <= ord(c) < 0xe000 for c in value):
        raise ReviewError(path, 'needs %sup to %d characters of text' % ('' if empty else '1 or more, ', limit))
    return value.strip()


def create(source, runs, title=None, root=None):
    source = _model_source(source)
    root = root or FOLDER
    if os.path.isdir(root) and len(os.listdir(root)) >= MAX_REVIEWS:
        raise ReviewError('model', 'there are already %d reviews; the user removes old folders in reviews/' % MAX_REVIEWS)
    data, kind, label = model_bytes(source, runs)
    mesh, review = parse(data, kind), uuid.uuid4().hex
    state = {'format': FORMAT, 'id': review, 'title': _text(title, 'title', MAX_NAME) if title is not None else label[:MAX_NAME],
             'created_at': now(), 'revision': 0, 'model': _model(source, data, kind, label, mesh, 1), 'parts': [],
             'notes': [], 'next_note': 1}
    folder = os.path.join(root, review)
    os.makedirs(folder)
    _write(os.path.join(folder, model_name(state)), data)
    save(state, folder)
    return state


def listing(root=None):
    root, found = root or FOLDER, []
    for name in os.listdir(root) if os.path.isdir(root) else ():
        try:
            state = load(name, root)
        except (ValueError, OSError):
            continue
        found.append({'review': name, 'title': state['title'], 'updated_at': state['updated_at'], 'model': state['model']['label'],
                      'parts': len(state['parts']), 'notes': counts(state)})
    return sorted(found, key=lambda r: r['updated_at'], reverse=True)[:50]


def counts(state):
    return dict((s, sum(1 for n in state['notes'] if n['status'] == s)) for s in STATUS)


# ---- operations -----------------------------------------------------------------------------------------------------

def _number(value, path, low=-1e6, high=1e6):
    if type(value) not in (int, float) or value != value or not low <= value <= high:
        raise ReviewError(path, 'needs a number from %g to %g' % (low, high))
    return float(value)


def _vector(value, path):
    if not isinstance(value, list) or len(value) != 3:
        raise ReviewError(path, 'needs [x, y, z]')
    return [_number(v, '%s[%d]' % (path, i)) for i, v in enumerate(value)]


class Work(object):
    """A review being changed: the state, its mesh and the part of every face."""

    def __init__(self, state, mesh, by):
        self.state, self.mesh, self.by = state, mesh, by
        self.labels = [None] * len(mesh.faces)
        for part in state['parts']:
            for first, count in part['faces']:
                self.labels[first:first + count] = [part['key']] * count
        self.pictures = {}

    def finish(self):
        faces = dict((p['key'], []) for p in self.state['parts'])
        for n, key in enumerate(self.labels):
            if key is not None:
                faces[key].append(n)
        for part in self.state['parts']:
            part['faces'] = to_ranges(faces[part['key']])

    # places and faces

    def put(self, value, path, normal=None):
        """A place in space on the nearest surface."""
        at = _vector(value, path)
        found = self.mesh.nearest(at, _vector(normal, path) if normal is not None else None) or self.mesh.nearest(at)
        return self.pin(found), found['distance']

    @staticmethod
    def pin(found):
        return {'face': found['face'], 'triangle': found['triangle'], 'weights': rounded(found['weights'], 9),
                'at': rounded(found['at']), 'normal': rounded(found['normal'])}

    def part(self, key, path):
        for part in self.state['parts']:
            if part['key'] == key:
                return part
        raise ReviewError(path, 'no part %r; parts: %s' % (key, ', '.join(p['key'] for p in self.state['parts']) or 'none yet'))

    def note(self, ident, path):
        for note in self.state['notes']:
            if note['id'] == ident and type(ident) is int:
                return note
        raise ReviewError(path, 'no note %r' % (ident,))

    def faces(self, where, path):
        """The faces a request points to: exactly one of the ways below, optionally only those still without a part."""
        ways = ('faces', 'piece_at', 'smooth_at', 'box', 'sphere', 'mesh', 'note', 'part', 'all')
        if not isinstance(where, dict) or sum(w in where for w in ways) != 1 or set(where) - set(ways) - {'angle', 'free'}:
            raise ReviewError(path, 'needs exactly one of %s (with smooth_at also angle; free: true keeps faces that have a part)' % ', '.join(ways))
        way = next(w for w in ways if w in where)
        value, here, mesh = where[way], '%s.%s' % (path, way), self.mesh
        if 'angle' in where and way != 'smooth_at':
            raise ReviewError(path + '.angle', 'goes only with smooth_at')
        if 'free' in where and type(where['free']) is not bool:
            raise ReviewError(path + '.free', 'needs true or false')
        if way == 'faces':
            try:
                out = from_ranges(value, len(mesh.faces))
            except MeshError as refused:
                raise ReviewError(here, str(refused))
        elif way == 'piece_at':
            out = mesh.piece(self.put(value, here)[0]['face'])
        elif way == 'smooth_at':
            out = mesh.smooth(self.put(value, here)[0]['face'], _number(where.get('angle', 30.), path + '.angle', 0, 180))
        elif way == 'box':
            if not isinstance(value, dict) or set(value) != {'center', 'size'}:
                raise ReviewError(here, 'needs center and size')
            c, s = _vector(value['center'], here + '.center'), _vector(value['size'], here + '.size')
            out = mesh.inside(lambda p: all(abs(p[k] - c[k]) <= abs(s[k]) / 2. for k in range(3)))
        elif way == 'sphere':
            if not isinstance(value, dict) or set(value) != {'center', 'radius'}:
                raise ReviewError(here, 'needs center and radius')
            c, r = _vector(value['center'], here + '.center'), _number(value['radius'], here + '.radius', 0)
            out = mesh.inside(lambda p: review_mesh.distance(p, c) <= r)
        elif way == 'mesh':
            if value not in mesh.names:
                raise ReviewError(here, 'the model has no object %r; it has: %s' % (value, ', '.join(mesh.names[:20]) or 'no named objects'))
            index = mesh.names.index(value)
            out = set(n for n, o in enumerate(mesh.objects) if o == index)
        elif way == 'note':
            note = self.note(value, here)
            if note['kind'] != 'area':
                raise ReviewError(here, 'note %d is not an area' % value)
            out = from_ranges(note['faces'], len(mesh.faces))
        elif way == 'part':
            self.part(value, here)
            out = set(n for n, key in enumerate(self.labels) if key == value)
        else:
            if value is not True:
                raise ReviewError(here, 'needs true')
            out = set(range(len(mesh.faces)))
        if where.get('free'):
            out = set(n for n in out if self.labels[n] is None)
        return out

    # parts

    def part_add(self, op, path):
        if len(self.state['parts']) >= MAX_PARTS:
            raise ReviewError(path, 'at most %d parts' % MAX_PARTS)
        used = set(p['key'] for p in self.state['parts'])
        name = _text(op['name'], path + '.name', MAX_NAME) if 'name' in op else op.get('key')
        if 'key' in op:
            key = self._key(op['key'], path + '.key')
            if key in used:
                raise ReviewError(path + '.key', 'part %s exists already; use part_edit' % key)
        elif name is None:
            raise ReviewError(path, 'part_add needs a key or a name')
        else:
            key = re.sub(r'[^A-Za-z0-9_]+', '_', name).strip('_')[:28] if name.isascii() else ''
            key = key if key and KEY_RE.match(key) else 'part_1'
            stem, n = re.sub(r'_\d+$', '', key), 2
            while key in used:
                key, n = '%s_%d' % (stem, n), n + 1
        color = op.get('color') or next((c for c in PALETTE if c not in [p['color'] for p in self.state['parts']]),
                                        PALETTE[len(self.state['parts']) % len(PALETTE)])
        self.state['parts'].append({'key': key, 'name': name, 'color': self._color(color, path + '.color'), 'faces': []})
        if 'where' in op:
            return dict(self._assign(key, self.faces(op['where'], path + '.where')), part=key)
        return {'part': key}

    @staticmethod
    def _key(value, path):
        if not isinstance(value, str) or not KEY_RE.match(value):
            raise ReviewError(path, 'needs 1-32 letters, digits or _, not starting with a digit or with pl_ (the group name in Houdini)')
        return value

    @staticmethod
    def _color(value, path):
        if not isinstance(value, str) or not COLOR.match(value):
            raise ReviewError(path, 'needs a colour such as "#4f8ef7"')
        return value.lower()

    def part_edit(self, op, path):
        part = self.part(op['part'], path + '.part')
        if 'name' in op:
            part['name'] = _text(op['name'], path + '.name', MAX_NAME)
        if 'color' in op:
            part['color'] = self._color(op['color'], path + '.color')
        if 'key' in op and op['key'] != part['key']:
            new, old = self._key(op['key'], path + '.key'), part['key']
            if any(p['key'] == new for p in self.state['parts']):
                raise ReviewError(path + '.key', 'part %s exists already' % new)
            self.labels = [new if key == old else key for key in self.labels]
            part['key'] = new
        return {'part': part['key']}

    def part_delete(self, op, path):
        part = self.part(op['part'], path + '.part')
        self.labels = [None if key == part['key'] else key for key in self.labels]
        self.state['parts'].remove(part)
        return {'part': part['key']}

    def _assign(self, key, faces):
        changed = [n for n in faces if self.labels[n] != key]
        for n in changed:
            self.labels[n] = key
        return {'faces': len(faces), 'changed': len(changed)}

    def assign(self, op, path):
        key = op['part']
        if key is not None:
            self.part(key, path + '.part')
        return dict(self._assign(key, self.faces(op['where'], path + '.where')), part=key)

    def spread(self, op, path):
        seeds = op['seeds']
        if not isinstance(seeds, list) or not 1 <= len(seeds) <= 4 * MAX_PARTS:
            raise ReviewError(path + '.seeds', 'needs a list of {"part", "at": [x, y, z]}')
        starts = []
        for i, seed in enumerate(seeds):
            here = '%s.seeds[%d]' % (path, i)
            if not isinstance(seed, dict) or set(seed) != {'part', 'at'}:
                raise ReviewError(here, 'needs part and at')
            self.part(seed['part'], here + '.part')
            starts.append((seed['part'], self.put(seed['at'], here + '.at')[0]['face']))
        if type(op.get('overwrite', False)) is not bool:
            raise ReviewError(path + '.overwrite', 'needs true or false')
        allowed = None if op.get('overwrite') else set(n for n, key in enumerate(self.labels) if key is None)
        given = self.mesh.spread(starts, allowed)
        for n, key in given.items():
            self.labels[n] = key
        return {'faces': len(given), 'without_part': self.labels.count(None)}

    # notes

    def _shape(self, op, path):
        """kind, places and faces of a note from at, path or where."""
        given = [k for k in ('at', 'path', 'where') if k in op]
        if len(given) != 1:
            raise ReviewError(path, 'needs exactly one of at (a point), path (a line) or where (an area)')
        if given[0] == 'at':
            place, far = self.put(op['at'], path + '.at', op.get('normal'))
            return {'kind': 'point', 'place': place, 'path': [], 'faces': []}, far
        if given[0] == 'path':
            if not isinstance(op['path'], list) or not 2 <= len(op['path']) <= MAX_PATH:
                raise ReviewError(path + '.path', 'needs 2 to %d places [x, y, z]' % MAX_PATH)
            found = [self.put(p, '%s.path[%d]' % (path, i)) for i, p in enumerate(op['path'])]
            return {'kind': 'line', 'place': found[0][0], 'path': [f[0] for f in found], 'faces': []}, max(f[1] for f in found)
        faces = self.faces(op['where'], path + '.where')
        if not faces:
            raise ReviewError(path + '.where', 'holds no faces')
        return {'kind': 'area', 'place': self._middle(faces), 'path': [], 'faces': to_ranges(faces)}, 0.

    def _middle(self, faces):
        """A place inside an area, near its middle."""
        centre = [sum(self.mesh.centres[n][k] for n in faces) / len(faces) for k in range(3)]
        face = min(faces, key=lambda n: (review_mesh.distance(self.mesh.centres[n], centre), n))
        at = self.mesh.centres[face]
        best = min(((k,) + review_mesh.on_triangle(at, *self.mesh.corners(face, k)) for k in range(len(self.mesh.faces[face]) - 2)),
                   key=lambda t: review_mesh.distance(t[1], at))
        return self.pin({'face': face, 'triangle': best[0], 'weights': best[2], 'at': best[1], 'normal': self.mesh.normals[face]})

    def note_add(self, op, path):
        if len(self.state['notes']) >= MAX_NOTES:
            raise ReviewError(path, 'at most %d notes' % MAX_NOTES)
        shape, far = self._shape(op, path)
        note = dict(shape, id=self.state['next_note'], text=_text(op['text'], path + '.text'), by=self.by, at=now(),
                    status='open', position='ok', replies=[])
        if 'view' in op:
            view = op['view']
            if not isinstance(view, dict) or set(view) != {'eye', 'target'}:
                raise ReviewError(path + '.view', 'needs eye and target')
            note['view'] = dict((k, rounded(_vector(view[k], '%s.view.%s' % (path, k)))) for k in ('eye', 'target'))
        if 'moment' in op:
            note['moment'] = _moment(op['moment'], path + '.moment')
        if 'picture' in op:
            kind, data = _picture(op['picture'], path + '.picture')
            note['picture'] = 'note_%d.%s' % (note['id'], kind)
            self.pictures[note['picture']] = data
        self.state['next_note'] += 1
        self.state['notes'].append(note)
        return {'note': note['id'], 'distance': round(far, 6)}

    def note_edit(self, op, path):
        note = self.note(op['note'], path + '.note')
        if 'text' in op:
            note['text'] = _text(op['text'], path + '.text')
        if any(k in op for k in ('at', 'path', 'where')):
            shape, _ = self._shape(op, path)
            note.update(shape, position='ok')
        if 'status' in op:
            if op['status'] not in STATUS:
                raise ReviewError(path + '.status', 'needs one of ' + ', '.join(STATUS))
            note['status'] = op['status']
        if 'position' in op:
            if op['position'] != 'ok':
                raise ReviewError(path + '.position', 'only "ok" can be set: the mark was looked at and is in the right place')
            note['position'] = 'ok'
        if 'reply' in op:
            if len(note['replies']) >= MAX_REPLIES:
                raise ReviewError(path + '.reply', 'at most %d replies' % MAX_REPLIES)
            note['replies'].append({'by': self.by, 'at': now(), 'text': _text(op['reply'], path + '.reply')})
        return {'note': note['id'], 'status': note['status']}

    def note_delete(self, op, path):
        note = self.note(op['note'], path + '.note')
        self.state['notes'].remove(note)
        return {'note': note['id']}

    def title(self, op, path):
        self.state['title'] = _text(op['title'], path + '.title', MAX_NAME)
        return {}


def _moment(value, path):
    """When in an animation a note was written, and where its place was then."""
    if not isinstance(value, dict) or set(value) != {'motion', 'time', 'at'}:
        raise ReviewError(path, 'needs motion, time and at')
    return {'motion': _text(value['motion'], path + '.motion', 128), 'time': round(_number(value['time'], path + '.time'), 4), 'at': rounded(_vector(value['at'], path + '.at'))}


def _picture(value, path):
    match = re.match(r'^data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)\Z', value) if isinstance(value, str) and len(value) < 2 * MAX_PICTURE else None
    if match:
        try:
            data = base64.b64decode(match.group(2), validate=True)
        except ValueError:
            data = b''
        if len(data) <= MAX_PICTURE and data.startswith(b'\x89PNG\r\n\x1a\n' if match.group(1) == 'png' else b'\xff\xd8\xff'):
            return ('png' if match.group(1) == 'png' else 'jpg'), data
    raise ReviewError(path, 'needs a PNG or JPEG data URL of at most %d bytes' % MAX_PICTURE)


# operation: (required keys, optional keys)
OPS = {
    'part_add': ((), ('key', 'name', 'color', 'where')), 'part_edit': (('part',), ('key', 'name', 'color')),
    'part_delete': (('part',), ()), 'assign': (('part', 'where'), ()), 'spread': (('seeds',), ('overwrite',)),
    'note_add': (('text',), ('at', 'normal', 'path', 'where', 'view', 'picture', 'moment')),
    'note_edit': (('note',), ('text', 'at', 'normal', 'path', 'where', 'status', 'reply', 'position')),
    'note_delete': (('note',), ()), 'title': (('title',), ())}


def run_ops(work, ops):
    if not isinstance(ops, list) or not 1 <= len(ops) <= MAX_OPS:
        raise ReviewError('ops', 'needs a list of 1 to %d operations' % MAX_OPS)
    results = []
    for i, op in enumerate(ops):
        path = 'ops[%d]' % i
        kind = op.get('op') if isinstance(op, dict) else None
        if not isinstance(kind, str) or kind not in OPS:
            raise ReviewError(path + '.op', 'needs one of ' + ', '.join(OPS))
        need, may = OPS[kind]
        if set(need) - set(op) or set(op) - set(need) - set(may) - {'op'}:
            raise ReviewError(path, '%s needs %s and may have %s' % (kind, ', '.join(need) or 'nothing', ', '.join(may) or 'nothing more'))
        results.append(dict(getattr(work, kind)(op, path), op=kind))
    return results


def check_by(value):
    if not isinstance(value, str) or not BY.match(value) or value.strip().lower() == PERSON:
        raise ReviewError('by', 'needs a short name of the AI or program that edits, not "person" (kept for the review page)')
    return value.strip()


def _commit(work, folder):
    work.finish()
    for name, data in work.pictures.items():
        _write(os.path.join(folder, name), data)
    save(work.state, folder)


def edit(review, ops, by, revision=None, root=None):
    """(state, results) after all operations, or ReviewError and no change."""
    folder = folder_of(review, root)
    with locked(folder):
        state = load(review, root)
        if revision is not None and revision != state['revision']:
            raise ReviewError('revision', 'the review is at revision %d, not %r: read it again before changing it' % (state['revision'], revision))
        work = Work(state, mesh_of(state, folder), by)
        results = run_ops(work, ops)
        _commit(work, folder)
        return state, results


# ---- another version of the model -----------------------------------------------------------------------------------

def carry(review, source, runs, root=None):
    """Put the marks of a review on another version of its model; returns (state, report)."""
    folder, source = folder_of(review, root), _model_source(source)
    data, kind, label = model_bytes(source, runs)
    new = parse(data, kind)
    with locked(folder):
        state = load(review, root)
        old, before = mesh_of(state, folder), copy.deepcopy(state)
        work = Work(state, old, '')
        same = review_mesh.same_faces(old, new)
        needed = bool(state['parts']) or any(n['kind'] == 'area' for n in state['notes'])
        origin = review_mesh.face_map(old, new, same) if needed else []
        marks, order = [], {'ok': 0, 'check': 1, 'lost': 2}
        for note in state['notes']:
            grades, moved = [], 0.
            for place in [note['place']] + note['path']:
                found, how, far = review_mesh.move_place(old, new, dict(place, at=tuple(place['at'])), same)
                place.update(Work.pin(dict(found, distance=far)))
                grades.append(how)
                moved = max(moved, far)
            if note['kind'] == 'area':
                was = from_ranges(note['faces'], len(old.faces))
                now_in = [n for n, o in enumerate(origin) if o in was]
                note['faces'] = to_ranges(now_in)
                grades = ['ok' if same else grades[0]] if now_in else ['lost']
            note['position'] = max(grades + ([] if same else [note['position']]), key=order.get)
            marks.append({'note': note['id'], 'position': note['position'], 'moved': round(moved, 6), 'at': note['place']['at']})
        before_faces = dict((p['key'], sum(c for _, c in p['faces'])) for p in state['parts'])
        work.mesh, work.labels = new, [None if o is None else work.labels[o] for o in origin] or [None] * len(new.faces)
        state['model'] = _model(source, data, kind, label, new, state['model']['version'] + 1)
        _write(os.path.join(folder, 'state_%d.json' % before['model']['version']), dump(before, separators=(',', ':')))
        _write(os.path.join(folder, model_name(state)), data)
        _commit(work, folder)
        with _process_lock:
            _meshes.setdefault(state['model']['sha256'], new)
        parts = [{'part': p['key'], 'faces_before': before_faces[p['key']], 'faces': sum(c for _, c in p['faces'])} for p in state['parts']]
        return state, {'matched_by': 'face numbers' if same else 'nearest surface', 'notes': marks, 'parts': parts,
                       'faces_without_origin': sum(1 for o in origin if o is None),
                       'look_at': [m['note'] for m in marks if m['position'] != 'ok'],
                       'lost_parts': [p['part'] for p in parts if p['faces_before'] and not p['faces']]}


# ---- the file other programs edit -----------------------------------------------------------------------------------

def _file_note(note):
    out = {'id': note['id'], 'kind': note['kind'], 'status': note['status'], 'text': note['text'], 'by': note['by'], 'created': note['at'],
           'at': note['place']['at'], 'normal': note['place']['normal'], 'position': note['position'],
           'replies': [{'by': r['by'], 'created': r['at'], 'text': r['text']} for r in note['replies']]}
    if note['kind'] == 'line':
        out['path'] = [p['at'] for p in note['path']]
    if note['kind'] == 'area':
        out['faces'] = note['faces']
    for key in ('view', 'moment'):
        if key in note:
            out[key] = note[key]
    return out


def document(state):
    """The review as the JSON file people and other AIs edit."""
    model = state['model']
    return {'format': FORMAT, 'about': ABOUT, 'review': state['id'], 'revision': state['revision'], 'title': state['title'],
            'model': dict((k, model[k]) for k in ('label', 'sha256', 'version', 'faces', 'points', 'low', 'high')),
            'parts': [dict((k, p[k]) for k in ('key', 'name', 'color', 'faces')) for p in state['parts']],
            'notes': [_file_note(n) for n in state['notes']]}


def file_text(value):
    """Readable JSON: one line per note, reply list and range list."""
    head = dict((k, v) for k, v in value.items() if k not in ('parts', 'notes'))
    text = json.dumps(head, ensure_ascii=False, allow_nan=False, indent=1)[:-2]
    for key in ('parts', 'notes'):
        rows = ',\n  '.join(json.dumps(v, ensure_ascii=False, allow_nan=False) for v in value[key])
        text += ',\n "%s": [%s]' % (key, '\n  ' + rows + '\n ' if rows else '')
    return (text + '\n}\n').encode('utf-8')


def export(review, root=None):
    """(document, bytes): also kept as review.json, with the state it came from for a later merge."""
    folder = folder_of(review, root)
    with locked(folder):
        value = document(load(review, root))
        data = file_text(value)
        _write(os.path.join(folder, 'base_%d.json' % value['revision']), data)
        _write(os.path.join(folder, 'review.json'), data)
    return value, data


def read_document(data):
    if len(data) > MAX_FILE:
        raise ReviewError('data', 'the file is larger than %d bytes' % MAX_FILE)
    try:
        value = json.loads(data.decode('utf-8-sig'))
    except (ValueError, RecursionError):
        raise ReviewError('data', 'the file is not valid UTF-8 JSON')
    return check_document(value)


def check_document(value):
    if not isinstance(value, dict) or value.get('format') != FORMAT:
        raise ReviewError('data.format', 'needs "format": "%s", as review_export writes it' % FORMAT)
    for key, most in (('parts', MAX_PARTS), ('notes', MAX_NOTES)):
        rows = value.setdefault(key, [])
        if not isinstance(rows, list) or len(rows) > most or not all(isinstance(r, dict) for r in rows):
            raise ReviewError('data.' + key, 'needs a list of at most %d objects' % most)
    ids = [n['id'] for n in value['notes'] if n.get('id') is not None]
    if any(type(i) is not int or i < 1 for i in ids) or len(set(ids)) != len(ids):
        raise ReviewError('data.notes', 'each id is a whole number used once; leave id out for a new note')
    keys = [p.get('key') for p in value['parts']]
    if not all(isinstance(k, str) and KEY_RE.match(k) for k in keys) or len(set(keys)) != len(keys):
        raise ReviewError('data.parts', 'each part needs its own key of 1-32 letters, digits or _')
    return value


def _import(work, value, base, mode):
    """Apply what the file changed.  base: the file as it was exported (None: everything in the file counts)."""
    state, report = work.state, {'added': 0, 'changed': 0, 'deleted': 0, 'unchanged': 0, 'missing_in_file_kept': 0, 'conflicts': []}
    old = dict((kind, dict((row[key], row) for row in base[kind])) if base else (kind, {})
               for kind, key in (('parts', 'key'), ('notes', 'id')))
    here = lambda rows, key: dict((r[key], r) for r in rows)
    current = here(document(state)['parts'], 'key')
    changed = lambda row, was, field: field in row and (was is None or row[field] != was.get(field))

    def clash(kind, ident, field, row, was, live):
        # the file and somebody else changed the same field since the export: the file wins, and the reply says so
        if was is not None and live is not None and live.get(field) != was.get(field) and live.get(field) != row[field]:
            report['conflicts'].append({kind: ident, 'field': field, 'replaced': live.get(field) if field != 'faces' else 'faces painted since the export'})

    for i, row in enumerate(value['parts']):
        path, key = 'data.parts[%d]' % i, row['key']
        was, live = old['parts'].get(key), current.get(key)
        if live is None:
            if was is not None and mode == 'merge' and all(row.get(f) == was.get(f) for f in ('name', 'color', 'faces')):
                continue  # deleted here since the export and not touched in the file
            work.part_add(dict((f, row[f]) for f in ('key', 'name', 'color') if f in row), path)
            was, report['added'] = None, report['added'] + 1
        fields = [f for f in ('name', 'color', 'faces') if changed(row, was, f) and (live is None or row[f] != live.get(f))]
        for field in fields:
            clash('part', key, field, row, was, live)
            if field == 'faces':
                faces = work.faces({'faces': row['faces']}, path)
                before = from_ranges(was['faces'], len(work.mesh.faces)) if was else \
                    set(n for n, k in enumerate(work.labels) if k == key)
                for n in before - faces:
                    if work.labels[n] == key:
                        work.labels[n] = None
                work._assign(key, faces - before if was else faces)
            else:
                work.part_edit({'part': key, field: row[field]}, path)
        if live is not None:
            report['changed' if fields else 'unchanged'] += 1
    notes = here(state['notes'], 'id')
    for i, row in enumerate(value['notes']):
        path, ident = 'data.notes[%d]' % i, row.get('id')
        was, note = old['notes'].get(ident), notes.get(ident)
        if note is None and was is not None and mode == 'merge':
            continue  # deleted here since the export
        shape = {}
        kind = row.get('kind', 'line' if 'path' in row else 'area' if 'faces' in row else 'point')
        if kind not in KINDS:
            raise ReviewError(path + '.kind', 'needs one of ' + ', '.join(KINDS))
        field = {'point': 'at', 'line': 'path', 'area': 'faces'}[kind]
        if field not in row:
            raise ReviewError(path, 'a note of kind %s needs %s' % (kind, field))
        shape = {'where': {'faces': row['faces']}} if kind == 'area' else {field: row[field]}
        if ident is None and any(kind == n['kind'] and row.get('text') == n['text'] and row.get('created') is not None and row['created'] == n.get('written') for n in state['notes']):
            report['unchanged'] += 1
            continue  # the same file was read before
        if note is None:
            extra = dict((k, row[k]) for k in ('view', 'picture', 'moment') if row.get(k) is not None)
            if kind == 'point' and row.get('normal') is not None:
                extra['normal'] = row['normal']
            result = work.note_add(dict(shape, text=row.get('text'), **extra), path)
            note = work.note(result['note'], path)
            if isinstance(row.get('created'), str):
                note['written'] = row['created'][:40]
            if row.get('by') is not None:
                note['by'] = _author(row['by'], path + '.by', work.by)
            if row.get('status', 'open') != 'open':
                work.note_edit({'note': note['id'], 'status': row['status']}, path)
            report['added'] += 1
            touched = None
        else:
            live, op = _file_note(note), {'note': ident}
            for name in ('text', 'status'):
                if changed(row, was, name) and row[name] != live[name]:
                    clash('note', ident, name, row, was, live)
                    op[name] = row[name]
            if (changed(row, was, field) or kind != live['kind']) and row[field] != live.get(field):
                clash('note', ident, field, row, was, live)
                op.update(shape)
            touched = len(op) > 1
            if touched:
                work.note_edit(op, path)
        known = [(r['by'], r['text']) for r in note['replies']]
        replies = row.get('replies', [])
        if not isinstance(replies, list) or len(replies) > MAX_REPLIES:
            raise ReviewError(path + '.replies', 'needs a list of at most %d {"by", "text"}' % MAX_REPLIES)
        for k, reply in enumerate(replies):
            where = '%s.replies[%d]' % (path, k)
            if not isinstance(reply, dict) or 'text' not in reply:
                raise ReviewError(where, 'needs {"by", "text"}')
            text = _text(reply['text'], where + '.text')
            if (reply.get('by'), text) in known:
                known.remove((reply.get('by'), text))
                continue
            if was is not None and any(reply == r for r in was['replies']):
                continue
            if len(note['replies']) >= MAX_REPLIES:
                raise ReviewError(where, 'at most %d replies' % MAX_REPLIES)
            note['replies'].append({'by': _author(reply.get('by'), where + '.by', work.by), 'at': now(), 'text': text})
            touched = True if touched is not None else None
        if touched is not None:
            report['changed' if touched else 'unchanged'] += 1
    # what the file no longer has
    gone_parts = [k for k in current if k not in set(p['key'] for p in value['parts'])]
    gone_notes = [k for k in notes if k not in set(n.get('id') for n in value['notes'])]
    if mode == 'replace':
        for key in gone_parts:
            work.part_delete({'part': key}, 'data.parts')
        for ident in gone_notes:
            work.note_delete({'note': ident}, 'data.notes')
        report['deleted'] = len(gone_parts) + len(gone_notes)
    else:
        report['missing_in_file_kept'] = len(gone_parts) + len(gone_notes)
    if isinstance(value.get('title'), str) and value['title'] != (base or {}).get('title', None):
        work.title({'title': value['title']}, 'data')
    return report


def _author(value, path, by):
    """Who the file says wrote it; words nobody typed on the review page never count as the person's."""
    if value is None:
        return by
    if not isinstance(value, str) or not BY.match(value):
        raise ReviewError(path, 'needs a short name')
    return by if value.strip().lower() == PERSON and by != PERSON else value.strip()


def review_for(value, runs, root=None):
    """The review a file without a known one belongs to: of the same model, or a new one.  (id, whether it is new)"""
    ident, model = value.get('review'), value.get('model')
    if isinstance(ident, str) and ID.match(ident) and os.path.isfile(os.path.join(root or FOLDER, ident, 'state.json')):
        return ident, False
    if not isinstance(model, dict) or not isinstance(model.get('source'), dict):
        raise ReviewError('review', 'the file does not say which model it is about (model.source): open the model with review_open and give its review id')
    for row in listing(root):
        if load(row['review'], root)['model']['sha256'] == model.get('sha256'):
            return row['review'], False
    title = value.get('title')
    return create(model['source'], runs, title if isinstance(title, str) and title.strip() else None, root)['id'], True


def import_document(review, value, mode, by, root=None):
    """(state, report) after merging an edited file into its review."""
    if mode not in ('merge', 'replace'):
        raise ReviewError('mode', 'needs merge or replace')
    folder = folder_of(review, root)
    with locked(folder):
        state = load(review, root)
        model = value.get('model')
        digest = model.get('sha256') if isinstance(model, dict) else None
        painted = any(p.get('faces') for p in value['parts']) or any(n.get('faces') for n in value['notes'])
        if painted and digest != state['model']['sha256']:
            raise ReviewError('data.model', 'the file has face numbers of another version of the model (model.sha256 differs from this '
                              'review). Export again and repeat the change there, or leave out parts and area notes')
        base = None
        if value.get('review') == review and type(value.get('revision')) is int and value['revision'] > 0:
            path = os.path.join(folder, 'base_%d.json' % value['revision'])
            if os.path.isfile(path):
                base = json.loads(_read(path).decode('utf-8'))
        work = Work(state, mesh_of(state, folder), by)
        report = _import(work, value, base, mode)
        _commit(work, folder)
        return state, dict(report, compared_with_export=base is not None)


# ---- parts for Houdini ----------------------------------------------------------------------------------------------

def parts_name(sha256):
    return 'parts_%s.obj' % sha256


def write_parts(state, root=None):
    """{'sha256', 'parts': [{key, name, faces}]} of the file part_group and part_names read, or None without painted faces."""
    folder = folder_of(state['id'], root)
    painted = [p for p in state['parts'] if p['faces']]
    if not painted:
        return None
    mesh = mesh_of(state, folder)
    labels = Work(state, mesh, '').labels
    data = review_mesh.reference_obj(mesh, labels)
    digest = hashlib.sha256(data).hexdigest()
    path = os.path.join(folder, parts_name(digest))
    if not os.path.isfile(path):
        _write(path, data)
    return {'sha256': digest, 'parts': [{'part': p['key'], 'name': p['name'], 'faces': sum(c for _, c in p['faces'])} for p in painted],
            'faces_without_part': labels.count(None)}
