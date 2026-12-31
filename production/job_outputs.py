"""Reading a verified earlier job's BGEO in sop_graph_job (`job_output` node), by job ID and SHA-256 only.

The node names an earlier job of this server folder (runs/<job>) and the SHA-256 of its geometry.bgeo.sc. Before a
worker starts, the parent accepts it only when that job's PROCESS.json says its readback was verified, its
RESULT.json says the BGEO was reopened and lists the same SHA-256, and the file on disk still has it. The worker then
copies it into artifacts/imports/job_<job>.bgeo.sc (checking the hash again) and a File SOP reads that copy, exactly as
file_import does. With part, the job is an assembly_job and the file its verified copy of that part (parts/<id>.bgeo.sc), which
is how a skinned .glb or .fbx reaches sop_graph_job with its bone weights. No paths come from the request.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import json
import os
import re

JOB = r'^[0-9a-f]{32}\Z'
SHA256 = r'^[0-9a-f]{64}\Z'
JOB_RE = re.compile(JOB)
SHA_RE = re.compile(SHA256)
PICTURE_RE = re.compile(r'^job_([0-9a-f]{32})_([a-z][a-z0-9]{0,23})\.png\Z')     # a picture of picture_generate, as turnaround_body and paint name it
MESH_RE = re.compile(r'^job_([0-9a-f]{32})_([a-z][a-z0-9_]{0,31})\.obj\Z')        # its mesh, as turnaround_body.start names it
PART_RE = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
SOURCE = 'geometry.bgeo.sc'
MAX_BYTES = 256 * 1024 * 1024


def copy_name(job, part='', form='bgeo'):
    return 'job_%s%s%s' % (job, '_' + part if part else '', '.obj' if form == 'obj' else '.bgeo.sc')


def obj_file(run, sha256):
    """The .obj a tool of this server wrote without Houdini (section_loft, mesh_deform, picture_generate), as its record in runs/<job> lists it: (path, entry)."""
    record = next((path for path in (os.path.join(run, name) for name in ('LOFT.json', 'EDITED.json', 'GENERATED.json')) if os.path.isfile(path) and not os.path.islink(path)), None)
    if record is None:
        raise ValueError('job_output: format obj reads the .obj of section_loft, mesh_deform or picture_generate; this job wrote none (other jobs: format bgeo)')
    value = _read_json(record, os.path.basename(record))
    listed = [f for f in value.get('files') or [value] if isinstance(f, dict) and re.match(r'^[A-Za-z0-9_-]{1,64}\.obj\Z', f.get('file') or '')]
    if not listed or listed[0].get('sha256') != sha256:
        raise ValueError('job_output: the job lists a different SHA-256 for its .obj (files[1].sha256 of the section_loft or picture_generate reply, sha256 of the mesh_deform reply)')
    return os.path.join(run, 'artifacts', 'export', str(listed[0]['file'])), listed[0]


def obj_record(runs, job, sha256):
    """Parent: the unchanged .obj of an earlier section_loft, mesh_deform or picture_generate."""
    run = os.path.join(runs, job)
    if not JOB_RE.match(job) or not SHA_RE.match(sha256):
        raise ValueError('job_output needs a 32-hex job ID and a 64-hex SHA-256')
    if not os.path.isdir(run) or os.path.islink(run):
        raise ValueError('job_output: no job %s in this server folder' % job)
    path, entry = obj_file(run, sha256)
    if not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > MAX_BYTES or file_sha256(path) != sha256:
        raise ValueError('job_output: the .obj of job %s changed since it was written' % job)
    return {'job': job, 'sha256': sha256, 'path': path, 'bytes': os.path.getsize(path), 'points': entry.get('points')}


def made_picture(runs, name):
    """(path, sha256) of a picture or mesh that an earlier picture_generate wrote, by its name job_<job>_<view>.png or job_<job>_<name>.obj, unchanged since then."""
    kind = name[-4:]
    job, view = (MESH_RE if kind == '.obj' else PICTURE_RE).match(name).groups()
    run = os.path.join(runs, job)
    record = os.path.join(run, 'GENERATED.json')
    if os.path.islink(run) or not os.path.isfile(record) or os.path.islink(record):
        raise ValueError('%s: no finished picture_generate with that job in this server folder' % name)
    listed = [f for f in _read_json(record, 'GENERATED.json').get('files') or [] if isinstance(f, dict) and f.get('file') == view + kind]
    if not listed:
        raise ValueError('%s: that job made no %s' % (name, view + kind))
    path = os.path.join(run, 'artifacts', 'export', view + kind)
    if not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > MAX_BYTES or file_sha256(path) != listed[0].get('sha256'):
        raise ValueError('%s changed since it was made' % name)
    return path, listed[0]['sha256']


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _read_json(path, what):
    try:
        with open(path, 'rb') as handle:
            raw = handle.read(16 * 1024 * 1024 + 1)
    except (IOError, OSError):
        raise ValueError('job_output: the earlier job has no ' + what)
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError('job_output: the earlier job ' + what + ' is too large')
    try:
        value = json.loads(raw.decode('utf-8'))
    except ValueError:
        raise ValueError('job_output: the earlier job ' + what + ' is not valid JSON')
    if not isinstance(value, dict):
        raise ValueError('job_output: the earlier job ' + what + ' is not an object')
    return value


def part_record(runs, job, sha256, part):
    """Parent: the verified copy of one part of an earlier assembly_job."""
    run = os.path.join(runs, job)
    if not JOB_RE.match(job) or not SHA_RE.match(sha256) or not PART_RE.match(part):
        raise ValueError('job_output needs a 32-hex job ID, a 64-hex SHA-256 and the id of a part')
    if not os.path.isdir(run) or os.path.islink(run):
        raise ValueError('job_output: no job %s in this server folder' % job)
    if _read_json(os.path.join(run, 'PROCESS.json'), 'PROCESS.json').get('assembly_verified') is not True:
        raise ValueError('job_output: job %s is not a verified assembly_job, and only those have parts' % job)
    listed = dict((p.get('id'), p) for p in _read_json(os.path.join(run, 'artifacts', 'ASSEMBLY.json'), 'ASSEMBLY.json').get('parts') or [])
    if part not in listed:
        raise ValueError('job_output: job %s has no part %s; it has %s' % (job, part, ', '.join(sorted(listed))))
    copy = listed[part].get('copy') or {}
    if (copy.get('converted') or copy).get('sha256') != sha256:
        raise ValueError('job_output: job %s lists a different SHA-256 for part %s (parts[].copy.converted.sha256 of its reply, or '
                         'parts[].copy.sha256 when the part was a .bgeo)' % (job, part))
    path = os.path.join(run, 'artifacts', 'parts', part + '.bgeo.sc')
    if not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > MAX_BYTES or file_sha256(path) != sha256:
        raise ValueError('job_output: part %s of job %s changed since it was verified' % (part, job))
    points = listed[part].get('file_points', listed[part].get('points'))      # the names and groups of the part do not cut its file
    return {'job': job, 'sha256': sha256, 'path': path, 'bytes': os.path.getsize(path), 'points': points if type(points) is int else None}


def source_record(runs, job, sha256):
    """Parent: the verified source of one job_output, or ValueError saying which check failed."""
    if not JOB_RE.match(job) or not SHA_RE.match(sha256):
        raise ValueError('job_output needs a 32-hex job ID and a 64-hex SHA-256')
    run = os.path.join(runs, job)
    if not os.path.isdir(run) or os.path.islink(run):
        raise ValueError('job_output: no job %s in this server folder' % job)
    process = _read_json(os.path.join(run, 'PROCESS.json'), 'PROCESS.json')
    if process.get('sop_readback_verified') is not True:
        raise ValueError('job_output: job %s was not verified (sop_readback_verified is not true)' % job)
    result = _read_json(os.path.join(run, 'artifacts', 'RESULT.json'), 'RESULT.json')
    if result.get('own_bgeo_reloaded') is not True:
        raise ValueError('job_output: job %s did not reopen its BGEO' % job)
    listed = (result.get('files') or {}).get(SOURCE) or {}
    if listed.get('sha256') != sha256:
        raise ValueError('job_output: job %s lists a different SHA-256 for %s' % (job, SOURCE))
    path = os.path.join(run, 'artifacts', SOURCE)
    if not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > MAX_BYTES:
        raise ValueError('job_output: job %s has no usable %s' % (job, SOURCE))
    if file_sha256(path) != sha256:
        raise ValueError('job_output: %s of job %s changed since it was verified' % (SOURCE, job))
    points = result.get('points')
    return {'job': job, 'sha256': sha256, 'path': path, 'bytes': os.path.getsize(path),
            'points': points if type(points) is int else None,
            'primitives': result.get('primitives') if type(result.get('primitives')) is int else None,
            'bounds': result.get('bounds')}


def check_job_outputs(graph, runs):
    """Parent, before a worker starts: every job_output is verified and within its declared max_points."""
    records = []
    for node in graph['nodes']:
        if node['type'] != 'job_output':
            continue
        p = node['params']
        if p.get('format') == 'obj' and p.get('part'):
            raise ValueError('job_output %s: part belongs to an assembly_job, format obj to section_loft, mesh_deform or picture_generate; use one of them' % node['id'])
        record = obj_record(runs, p['job'], p['sha256']) if p.get('format') == 'obj' else part_record(runs, p['job'], p['sha256'], p['part']) if p.get('part') else source_record(runs, p['job'], p['sha256'])
        if record['points'] is not None and record['points'] > p['max_points']:
            raise ValueError('job_output %s: job %s has %d points, more than its max_points %d%s'
                             % (node['id'], p['job'], record['points'], p['max_points'], '. The whole file of a part is read, also when the part '
                                'was given names: raise max_points and feed the node into keep_names' if p.get('part') else ''))
        records.append(dict(record, node=node['id']))
    return records


def worker_source(out, job, sha256, part='', form='bgeo'):
    """Worker: the source path inside this server folder (out = runs/<this job>/artifacts)."""
    runs = os.path.dirname(os.path.dirname(os.path.abspath(out)))
    if not JOB_RE.match(job) or not SHA_RE.match(sha256):
        raise ValueError('job_output needs a 32-hex job ID and a 64-hex SHA-256')
    if form == 'obj':
        return obj_file(os.path.join(runs, job), sha256)[0]
    if part:
        if not PART_RE.match(part):
            raise ValueError('job_output part must be the id of a part')
        return os.path.join(runs, job, 'artifacts', 'parts', part + '.bgeo.sc')
    return os.path.join(runs, job, 'artifacts', SOURCE)
