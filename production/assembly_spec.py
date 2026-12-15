"""assembly_job: put verified parts side by side in one new HIP, with per-part and whole-scene limits.

Each part is an earlier job's verified geometry.bgeo.sc (job ID + SHA-256, see job_outputs.py) or a .bgeo/.bgeo.sc
file of the user import folder pinned by its SHA-256. The worker copies every part into artifacts/parts/<id>.bgeo.sc
(checking the hash again), gives each its own /obj geometry object with a literal transform, saves
artifacts/assembly.hip, reopens it and checks every part's point order, topology and positions against the copy.
This is step 3 of the assembly plan; weights, morphs and visibility rules come in later steps.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import os
import re

from input_errors import InputError, shown

IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
MAX_PARTS = 32
MAX_PART_POINTS = 50000
MAX_SCENE_POINTS = 250000
PART_KEYS = set(('id', 'source', 'translate', 'rotate', 'scale', 'max_points'))
KEYS = set(('parts', 'delivery'))
FOLDER = 'parts'
TEXT = (str, type(u''))


def _vector(value, lo, hi, default, where):
    if value is None:
        return list(default)
    if not isinstance(value, list) or len(value) != 3:
        raise InputError(where, 'needs [x, y, z]')
    out = []
    for i, x in enumerate(value):
        if type(x) not in (int, float) or not lo <= x <= hi:
            raise InputError('%s[%d]' % (where, i), 'needs a number from %s to %s, got %s' % (lo, hi, shown(x)),
                             allowed_min=lo, allowed_max=hi)
        out.append(float(x))
    return out


def _source(value, where):
    from job_outputs import JOB_RE, SHA_RE
    from file_io import FILE_RE
    if not isinstance(value, dict) or not isinstance(value.get('sha256'), TEXT) or not SHA_RE.match(value['sha256']):
        raise InputError(where, 'needs {"job": <32 hex>, "sha256": <64 hex>} or {"file": <import file>, "sha256": <64 hex>}')
    if set(value) == set(('job', 'sha256')):
        if not isinstance(value['job'], TEXT) or not JOB_RE.match(value['job']):
            raise InputError(where + '.job', 'needs the 32-hex job ID of an earlier job')
        return {'job': str(value['job']), 'sha256': str(value['sha256'])}
    if set(value) == set(('file', 'sha256')):
        name = value['file']
        if not isinstance(name, TEXT) or not FILE_RE.match(name) or '..' in name or \
                not name.lower().endswith(('.bgeo', '.bgeo.sc')):
            raise InputError(where + '.file', 'needs a plain .bgeo or .bgeo.sc name from list_import_files')
        return {'file': str(name), 'sha256': str(value['sha256'])}
    raise InputError(where, 'takes job and sha256, or file and sha256')


def validate_assembly(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'parts' not in args:
        raise InputError('', 'assembly_job takes parts and optional delivery')
    if args.get('delivery', 'hip_bgeo') != 'hip_bgeo':
        raise InputError('delivery', 'only hip_bgeo for now')
    parts = args['parts']
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise InputError('parts', 'needs 1 to %d parts' % MAX_PARTS, limit=MAX_PARTS)
    seen, out, total = set(), [], 0
    for index, part in enumerate(parts):
        here = 'parts[%d]' % index
        if not isinstance(part, dict) or set(part) - PART_KEYS or not set(('id', 'source', 'max_points')) <= set(part):
            raise InputError(here, 'a part needs id, source and max_points; optional translate, rotate, scale')
        if not isinstance(part['id'], TEXT) or not IDENT.match(part['id']):
            raise InputError(here + '.id', 'needs a lowercase id of 1-24 letters, digits or _ starting with a letter')
        if part['id'] in seen:
            raise InputError(here + '.id', 'id %s is used by an earlier part' % shown(part['id']))
        seen.add(part['id'])
        points = part['max_points']
        if type(points) is not int or not 1 <= points <= MAX_PART_POINTS:
            raise InputError(here + '.max_points', 'needs a whole number from 1 to %d' % MAX_PART_POINTS,
                             allowed_min=1, allowed_max=MAX_PART_POINTS)
        total += points
        scale = part.get('scale', 1.)
        if type(scale) not in (int, float) or not .001 <= scale <= 1000:
            raise InputError(here + '.scale', 'needs a number from 0.001 to 1000', allowed_min=.001, allowed_max=1000)
        out.append({'id': str(part['id']), 'source': _source(part['source'], here + '.source'),
                    'translate': _vector(part.get('translate'), -1000, 1000, (0., 0., 0.), here + '.translate'),
                    'rotate': _vector(part.get('rotate'), -360, 360, (0., 0., 0.), here + '.rotate'),
                    'scale': float(scale), 'max_points': points})
    if total > MAX_SCENE_POINTS:
        raise InputError('parts', 'the parts declare %d points together, at most %d for the scene' % (total, MAX_SCENE_POINTS),
                         projected_points=total, limit=MAX_SCENE_POINTS)
    return {'parts': out, 'delivery': 'hip_bgeo', 'declared_points': total}


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def resolve_sources(spec, runs, import_folder=None):
    """Parent: each part's verified source with its recorded counts; ValueError names the part and the check."""
    from file_io import MAX_BYTES, import_dir, import_files
    files = None
    records = []
    for index, part in enumerate(spec['parts']):
        source = part['source']
        here = 'parts[%d].source' % index
        try:
            if 'job' in source:
                from job_outputs import source_record
                record = source_record(runs, source['job'], source['sha256'])
            else:
                if files is None:
                    files = dict(import_files(import_folder or import_dir()))
                path = files.get(source['file'])
                if path is None:
                    raise ValueError('not in the import folder: ' + source['file'])
                if os.path.getsize(path) > MAX_BYTES or _sha256(path) != source['sha256']:
                    raise ValueError('%s does not have the given SHA-256 (or is too large)' % source['file'])
                record = {'path': path, 'bytes': os.path.getsize(path), 'points': None, 'primitives': None}
        except InputError:
            raise
        except ValueError as error:
            raise InputError(here, str(error), part=part['id'])
        if record['points'] is not None and record['points'] > part['max_points']:
            raise InputError('parts[%d].max_points' % index, 'source has %d points, more than max_points %d'
                             % (record['points'], part['max_points']), part=part['id'], projected_points=record['points'])
        records.append({'id': part['id'], 'path': record['path'], 'bytes': record['bytes'],
                        'points': record['points'], 'primitives': record['primitives']})
    return records


def estimate(spec, records):
    """What assembly_job would load, without a worker."""
    known = sum(r['points'] for r in records if r['points'] is not None)
    return {'valid': True, 'started_houdini': False,
            'parts': [{'id': r['id'], 'points': r['points'], 'primitives': r['primitives'], 'bytes': r['bytes'],
                       'max_points': p['max_points'], 'part_limit': MAX_PART_POINTS}
                      for r, p in zip(records, spec['parts'])],
            'totals': {'recorded_points': known, 'declared_points': spec['declared_points'],
                       'scene_limit': MAX_SCENE_POINTS, 'headroom': MAX_SCENE_POINTS - spec['declared_points'],
                       'parts': len(records), 'part_count_limit': MAX_PARTS},
            'note': 'points is the count the earlier job recorded (null for import files: their max_points is checked '
                    'after loading).'}


def copy_parts(spec, out, runs, import_folder):
    """Worker: copy each source into artifacts/parts/<id>.bgeo.sc, checking its SHA-256 while copying."""
    from file_io import _copy, import_files
    from job_outputs import worker_source
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    files = dict(import_files(import_folder)) if import_folder else {}
    copied = []
    for part in spec['parts']:
        source = part['source']
        path = worker_source(out, source['job'], source['sha256']) if 'job' in source else files.get(source['file'])
        if not path:
            raise ValueError('part %s: source not found' % part['id'])
        record = _copy(path, os.path.join(folder, part['id'] + '.bgeo.sc'))
        if record['sha256'] != source['sha256']:
            raise ValueError('part %s: the copy does not have the requested SHA-256' % part['id'])
        copied.append(dict(record, id=part['id']))
    return copied


def geometry_digest(geo):
    """(points, primitives, topology SHA-256, position SHA-256) of a hou.Geometry; same in every Houdini session."""
    import struct
    positions = geo.pointFloatAttribValues('P')
    topology = hashlib.sha256()
    count = 0
    for prim in geo.prims():
        numbers = [v.point().number() for v in prim.vertices()]
        topology.update(struct.pack('<I', len(numbers)))
        topology.update(struct.pack('<%dI' % len(numbers), *numbers))
        count += 1
    return {'points': len(positions) // 3, 'primitives': count, 'topology_sha256': topology.hexdigest(),
            'positions_sha256': hashlib.sha256(struct.pack('<%df' % len(positions), *positions)).hexdigest()}


def assembly_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    sha = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
    source = {'oneOf': [
        {'type': 'object', 'required': ['job', 'sha256'], 'additionalProperties': False,
         'properties': {'job': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}, 'sha256': sha}},
        {'type': 'object', 'required': ['file', 'sha256'], 'additionalProperties': False,
         'properties': {'file': {'type': 'string', 'maxLength': 96}, 'sha256': sha}}]}
    part = {'type': 'object', 'required': ['id', 'source', 'max_points'], 'additionalProperties': False,
            'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}, 'source': source,
                           'translate': vec, 'rotate': vec, 'scale': {'type': 'number', 'minimum': .001, 'maximum': 1000},
                           'max_points': {'type': 'integer', 'minimum': 1, 'maximum': MAX_PART_POINTS}}}
    return {'type': 'object', 'required': ['parts'], 'additionalProperties': False,
            'properties': {'parts': {'type': 'array', 'items': part, 'minItems': 1, 'maxItems': MAX_PARTS},
                           'delivery': {'type': 'string', 'enum': ['hip_bgeo']}}}


def finish_assembly(run, args):
    """Parent, after the worker stopped: the report, the saved HIP and every part copy agree with the request."""
    import json
    spec = validate_assembly(args)
    out = os.path.join(str(run), 'artifacts')
    with open(os.path.join(out, 'ASSEMBLY.json'), 'rb') as handle:
        report = json.loads(handle.read(8 * 1024 * 1024).decode('utf-8'))
    if report.get('own_hip_reloaded') is not True:
        raise ValueError('assembly HIP was not reopened')
    hip = os.path.join(out, 'assembly.hip')
    if report['files']['assembly.hip'] != {'bytes': os.path.getsize(hip), 'sha256': _sha256(hip)}:
        raise ValueError('assembly.hip differs from the report')
    listed = report.get('parts') or []
    if [p.get('id') for p in listed] != [p['id'] for p in spec['parts']]:
        raise ValueError('assembly parts differ from the request')
    if sorted(os.listdir(os.path.join(out, FOLDER))) != sorted(p['id'] + '.bgeo.sc' for p in spec['parts']):
        raise ValueError('part copies differ from the request')
    for part, item in zip(spec['parts'], listed):
        path = os.path.join(out, FOLDER, part['id'] + '.bgeo.sc')
        if _sha256(path) != part['source']['sha256'] or item['copy']['sha256'] != part['source']['sha256']:
            raise ValueError('part %s copy does not have the requested SHA-256' % part['id'])
        if not 0 < item['points'] <= part['max_points']:
            raise ValueError('part %s point count is outside its max_points' % part['id'])
    if report['points'] > MAX_SCENE_POINTS:
        raise ValueError('scene exceeds its point limit')
    return report
