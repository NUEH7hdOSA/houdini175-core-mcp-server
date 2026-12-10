"""Writing job geometry out through ROP Geometry / ROP Alembic output drivers.

A request names up to 4 exports: a file stem, a polygon node of the job, a format and a frame (or a frame range
for Alembic).  The drivers are created in /out before the job HIP is saved, so the saved HIP carries them; after
the HIP is reopened every driver must still hold its literal settings, then it is executed and each written file
is read back and compared with its source node.  Files land in artifacts/exports.  When the server was started
with BOUNDED_MCP_EXPORT_DIR, the parent copies the verified files into a new <dir>/<job id> folder.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import os
import re
import shutil

EXPORT_DIR_ENV = 'BOUNDED_MCP_EXPORT_DIR'
FOLDER = 'exports'
GEOMETRY_FORMATS = ('bgeo.sc', 'obj', 'ply', 'stl')
FORMATS = GEOMETRY_FORMATS + ('abc',)
NAME = re.compile(r'^[a-z][a-z0-9_]{0,31}$')
MAX_EXPORTS = 4
TEXT = (str, type(u''))
KEYS = {'name', 'node', 'format', 'frame', 'frames'}


def _frame(value, label):
    if type(value) is not int or not 1 <= value <= 240:
        raise ValueError(label + ' must be a frame from 1 to 240')
    return value


def validate_exports(value, graph, kind_of):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_EXPORTS:
        raise ValueError('exports is a list of 1 to %d files' % MAX_EXPORTS)
    kinds = dict((n['id'], n['type']) for n in graph['nodes'])
    result = []
    names = set()
    for item in value:
        if not isinstance(item, dict) or not set(item) <= KEYS or not {'name', 'node', 'format'} <= set(item):
            raise ValueError('Each export has name, node, format and optional frame (frames for abc)')
        name, node, fmt = item['name'], item['node'], item['format']
        if not isinstance(name, TEXT) or not NAME.match(name) or name in names:
            raise ValueError('Export names are distinct, lower case, up to 32 characters')
        if node not in kinds or kind_of(kinds[node], 'yields') != 'mesh':
            raise ValueError('Exports read a polygon node of the job: ' + str(node))
        if fmt not in FORMATS:
            raise ValueError('Export formats: ' + ', '.join(FORMATS))
        names.add(name)
        entry = {'name': str(name), 'node': str(node), 'format': str(fmt), 'file': str(name) + '.' + str(fmt)}
        if fmt == 'abc':
            if 'frame' in item:
                raise ValueError('abc exports take frames [start, end]')
            frames = item.get('frames', [1, 1])
            if not isinstance(frames, list) or len(frames) != 2:
                raise ValueError('frames is [start, end]')
            start, end = _frame(frames[0], 'frames'), _frame(frames[1], 'frames')
            if end < start:
                raise ValueError('frames end before they start')
            entry['frames'] = [start, end]
        else:
            if 'frames' in item:
                raise ValueError('Only abc exports take a frame range')
            entry['frame'] = _frame(item.get('frame', 1), 'frame')
        result.append(entry)
    return result


def export_controls(entry):
    """[(parm, value)] for the /out driver of one export."""
    sop = '/obj/job_geometry/' + entry['node']
    path = '$HIP/' + FOLDER + '/' + entry['file']
    if entry['format'] == 'abc':
        start, end = entry['frames']
        return [('use_sop_path', 1), ('sop_path', sop), ('filename', path), ('trange', 0 if start == end else 1),
                ('f1', float(start)), ('f2', float(end)), ('f3', 1.), ('mkpath', 1)]
    frame = float(entry['frame'])
    return [('soppath', sop), ('sopoutput', path), ('trange', 1), ('f1', frame), ('f2', frame), ('f3', 1.), ('mkpath', 1)]


def _driver_type(entry):
    return 'alembic' if entry['format'] == 'abc' else 'geometry'


def build_exports(hou, exports):
    """Worker, before the HIP is saved: one /out driver per export, holding literal settings."""
    for entry in exports:
        node = hou.node('/out').createNode(_driver_type(entry), 'export_' + entry['name'])
        for name, value in export_controls(entry):
            parm = node.parm(name)
            parm.deleteAllKeyframes()
            parm.set(value)


def _counts(geo):
    return len(geo.points()), len(geo.prims()), list(geo.boundingBox().sizevec())


def _close(a, b):
    return all(abs(x - y) <= 1e-3 * max(1.0, abs(y)) for x, y in zip(a, b))


def _read_alembic(hou, path, frame):
    holder = hou.node('/obj').createNode('geo', 'export_readback', run_init_scripts=False)
    try:
        reader = holder.createNode('alembic')
        reader.parm('fileName').set(path)
        reader.parm('loadmode').set(reader.parm('loadmode').parmTemplate().menuItems().index('houdini'))
        reader.parm('polysoup').set(0)
        reader.parm('frame').deleteAllKeyframes()
        reader.parm('frame').set(float(frame))
        reader.cook(force=True)
        return _counts(reader.geometry())
    finally:
        holder.destroy()


def run_exports(hou, exports, out):
    """Worker, after the HIP is reopened: check each driver, execute it and read every file back."""
    folder = os.path.join(out, FOLDER)
    result = []
    for entry in exports:
        node = hou.node('/out/export_' + entry['name'])
        if node is None or node.type().name() != _driver_type(entry):
            raise ValueError('Export driver missing after reopening: ' + entry['name'])
        for name, value in export_controls(entry):
            parm = node.parm(name)
            if isinstance(value, TEXT):
                changed = parm.unexpandedString() != value
            else:
                changed = abs(parm.eval() - value) > 1e-9
            if parm.keyframes() or changed:
                raise ValueError('Export driver setting changed: %s/%s' % (entry['name'], name))
        node.render()
        path = os.path.join(folder, entry['file'])
        if not os.path.isfile(path):
            raise ValueError('Export did not write ' + entry['file'])
        source = hou.node('/obj/job_geometry/' + entry['node'])
        frames = entry['frames'] if entry['format'] == 'abc' else [entry['frame']]
        checks = []
        for frame in sorted(set(frames)):
            expected = _counts(source.geometryAtFrame(frame))
            if entry['format'] == 'abc':
                actual = _read_alembic(hou, path, frame)
            else:
                geo = hou.Geometry()
                geo.loadFromFile(path)
                actual = _counts(geo)
            # STL keeps only triangles, so only its bounds are compared.
            same = _close(actual[2], expected[2]) and (entry['format'] == 'stl' or actual[:2] == expected[:2])
            if not same or actual[0] == 0:
                raise ValueError('Export %s does not match node %s at frame %d' % (entry['file'], entry['node'], frame))
            checks.append({'frame': frame, 'points': actual[0], 'primitives': actual[1], 'bounds': actual[2]})
        with open(path, 'rb') as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        result.append({'file': entry['file'], 'node': entry['node'], 'bytes': os.path.getsize(path), 'sha256': digest,
                       'checks': checks})
    hou.setFrame(1)
    return result


def verified_exports(job, request, report):
    """Parent: artifacts/exports holds exactly the requested files, with the hashes the worker reported."""
    import json
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    exports = graph.get('exports') or []
    folder = os.path.join(job, 'artifacts', FOLDER)
    if not exports:
        if os.path.exists(folder) or 'exports' in report:
            raise ValueError('Unrequested export files')
        return None
    claimed = report.get('exports')
    files = [e['file'] for e in exports]
    if (not isinstance(claimed, list) or [c.get('file') for c in claimed] != files
            or sorted(os.listdir(folder)) != sorted(files)):
        raise ValueError('Export files differ from the request')
    for item in claimed:
        path = os.path.join(folder, item['file'])
        with open(path, 'rb') as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
        if digest != item.get('sha256') or os.path.getsize(path) != item.get('bytes'):
            raise ValueError('Export evidence differs from ' + item['file'])
    return claimed


def deliver_exports(job, job_id, environ=None):
    """Parent, after verification: copy into a new <export dir>/<job id> folder when the server has one."""
    target_root = (os.environ if environ is None else environ).get(EXPORT_DIR_ENV, '')
    if not target_root:
        return None
    if not os.path.isabs(target_root) or not os.path.isdir(target_root):
        raise ValueError(EXPORT_DIR_ENV + ' is not an existing absolute folder')
    target = os.path.join(target_root, job_id)
    os.mkdir(target)
    source = os.path.join(job, 'artifacts', FOLDER)
    for name in sorted(os.listdir(source)):
        shutil.copyfile(os.path.join(source, name), os.path.join(target, name))
    return target


def exports_schema():
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_EXPORTS,
            'description': 'Optional files written by ROP Geometry (bgeo.sc, obj, ply, stl; one frame) or ROP Alembic '
                           '(abc; frames [start, end]) drivers in /out from a polygon node of the job, saved in the HIP, '
                           'run after it is reopened and read back. Copied to the user export folder when the server '
                           'was started with BOUNDED_MCP_EXPORT_DIR.',
            'items': {'type': 'object', 'additionalProperties': False, 'required': ['name', 'node', 'format'],
                      'properties': {'name': {'type': 'string', 'pattern': NAME.pattern},
                                     'node': {'type': 'string'}, 'format': {'enum': list(FORMATS)},
                                     'frame': {'type': 'integer', 'minimum': 1, 'maximum': 240},
                                     'frames': {'type': 'array', 'minItems': 2, 'maxItems': 2,
                                                'items': {'type': 'integer', 'minimum': 1, 'maximum': 240}}}}}
