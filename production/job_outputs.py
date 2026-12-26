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
PART_RE = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
SOURCE = 'geometry.bgeo.sc'
MAX_BYTES = 256 * 1024 * 1024


def copy_name(job, part=''):
    return 'job_%s%s.bgeo.sc' % (job, '_' + part if part else '')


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
        record = part_record(runs, p['job'], p['sha256'], p['part']) if p.get('part') else source_record(runs, p['job'], p['sha256'])
        if record['points'] is not None and record['points'] > p['max_points']:
            raise ValueError('job_output %s: job %s has %d points, more than its max_points %d%s'
                             % (node['id'], p['job'], record['points'], p['max_points'], '. The whole file of a part is read, also when the part '
                                'was given names: raise max_points and feed the node into keep_names' if p.get('part') else ''))
        records.append(dict(record, node=node['id']))
    return records


def worker_source(out, job, sha256, part=''):
    """Worker: the source path inside this server folder (out = runs/<this job>/artifacts)."""
    runs = os.path.dirname(os.path.dirname(os.path.abspath(out)))
    if not JOB_RE.match(job) or not SHA_RE.match(sha256):
        raise ValueError('job_output needs a 32-hex job ID and a 64-hex SHA-256')
    if part:
        if not PART_RE.match(part):
            raise ValueError('job_output part must be the id of a part')
        return os.path.join(runs, job, 'artifacts', 'parts', part + '.bgeo.sc')
    return os.path.join(runs, job, 'artifacts', SOURCE)
