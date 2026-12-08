"""Cross-check the fixed named-file job after its entire worker tree has drained."""
import hashlib
import json
import os
import stat

from file_security import check_path

FILES = ('artifacts/RESULT.json', 'readback-attributes.json', 'obj-conversion/readback.json',
         'obj-conversion/conversion.json', 'export-attributes.json', 'PRE_GEOMETRY.json')
RECEIPT = 'named-result-receipt.json'
OBJ_SHA = '76b3ffd5ac638d4287a31679db3a748b1b1a4385748a69588cba2a0970a4a6cc'
GRAPH_SHA = '07cba08281cbe2dec31624e212f5cd248e66b7b0057ef4ef9674f764a76cc6d3'


def read_local(job, relative, limit):
    path = os.path.join(job, *relative.split('/'))
    check_path(job, path)
    with open(path, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('Invalid diagnostic artifact')
        if os.stat(path).st_nlink > 1:
            raise ValueError('Unexpected linked diagnostic artifact')
        data = stream.read(limit + 1)
    if len(data) != info.st_size:
        raise ValueError('Diagnostic artifact size changed')
    return data


def digest(data):
    return hashlib.sha256(data).hexdigest()


def receipt(job, pid, payloads):
    return {'schema': 1, 'job': os.path.basename(job), 'worker_pid': pid,
            'sha256': dict((name, digest(data)) for name, data in payloads.items())}


def record(job):
    from file_conversion import write_receipt
    payloads = dict((name, read_local(job, name, 65536)) for name in FILES)
    write_receipt(os.path.join(job, RECEIPT), receipt(job, os.getpid(), payloads))


def verify(job, worker_pid):
    data = {name: read_local(job, name, 65536) for name in FILES}
    if json.loads(read_local(job, RECEIPT, 2048)) != receipt(job, worker_pid, data):
        raise ValueError('Same-worker diagnostic receipt mismatch')
    result, attributes, readback, conversion, exported, pre = [json.loads(data[k]) for k in FILES]
    destination = os.path.join(job, 'obj-conversion', 'converted.bgeo')
    obj = read_local(job, 'artifacts/geometry.obj', 32768)
    bgeo = read_local(job, 'obj-conversion/converted.bgeo', 8192)
    expected = {'geometry.obj', 'geometry.hip', 'geometry.bgeo.sc'}
    if set(result['files']) != expected:
        raise ValueError('Missing native artifacts')
    for name in expected:
        blob = obj if name == 'geometry.obj' else read_local(job, 'artifacts/' + name, 8000000)
        if result['files'][name] != {'bytes': len(blob), 'sha256': digest(blob)}:
            raise ValueError('Retained native artifact mismatch')
    if (result['own_obj_reloaded'] is not False or result['obj_derived_bgeo_reloaded'] is not True
            or result['obj_diagnostic_route'] != 'obj_converter_named_bgeo'
            or readback['route'] != result['obj_diagnostic_route'] or readback['conversion'] != conversion
            or result['own_hip_reloaded'] is not True or result['own_bgeo_reloaded'] is not True):
        raise ValueError('Incorrect evidence for the named-file route')
    if (pre['pid'] != worker_pid or pre['cwd'] != job or pre['stdin_sha256'] != GRAPH_SHA
            or pre['python_and_core_match'] is not True or pre['effective_temp']['status'] != 'match'
            or exported['worker_pid'] != worker_pid or attributes['worker_pid'] != worker_pid):
        raise ValueError('Incorrect worker, runtime or fixed job')
    if (conversion['state'] != 'ready_for_hom' or conversion['started'] is not True or conversion['exit'] != 0
            or conversion['output_path'] != destination or conversion['output_bytes'] != len(bgeo)
            or conversion['output_sha256'] != digest(bgeo) or conversion['source_sha256'] != OBJ_SHA
            or exported['obj_sha256'] != OBJ_SHA or attributes['obj_sha256'] != OBJ_SHA or digest(obj) != OBJ_SHA
            or conversion['source_bytes'] != len(obj) or exported['obj_bytes'] != len(obj)):
        raise ValueError('Named conversion bytes differ')
    preload = conversion['preload']
    if (readback['bgeo_load'] != {'status': 'loaded'} or attributes['bgeo_load'] != readback['bgeo_load']
            or attributes['bgeo_snapshot'] != {'status': 'captured'} or preload['state'] != 'verified_polygon_document'
            or preload['consumed'] != len(bgeo) or [preload[k] for k in ('points','polygons','corners')] != [8,6,24]
            or (result['points'], result['primitives']) != (8,6)):
        raise ValueError('Incomplete geometry readback')
    stages = {k: attributes[k] for k in ('sop_to_obj', 'obj_to_bgeo', 'sop_to_bgeo')}
    if stages != result['uv']['named_bgeo_attribute_checks'] or exported['sop_to_obj'] != stages['sop_to_obj']:
        raise ValueError('Inconsistent attribute comparison')
    final = stages['sop_to_bgeo']
    if (final['connectivity'] != 'match' or final['winding'] != 'match'
            or not 0 <= final['max_position_error'] <= 1e-5 or final['reversed_faces'] != 0):
        raise ValueError('Returned fixed-box geometry changed')
    result['named_bgeo_file'] = {'bytes': len(bgeo), 'sha256': digest(bgeo), 'relative_path': 'obj-conversion/converted.bgeo'}
    return result


def last_stage(job):
    from file_security import SecurityError
    try:
        evidence = json.loads(read_local(job, 'obj-conversion/readback.json', 65536))
        state = evidence['conversion']['state']
        if state != 'ready_for_hom':
            return 'conversion_' + state if state in ('invalid_output', 'nonzero_exit', 'timeout', 'missing_output', 'start_failed') else 'conversion_unverified'
        status = evidence['bgeo_load']['status']
        if status == 'loaded':
            return 'after_named_file_load'
        if status in ('failed', 'precheck_failed', 'geometry_creation_failed'):
            return 'named_file_load_' + status
    except (KeyError, ValueError, TypeError, OSError, SecurityError):
        pass
    return 'readback_unconfirmed'
