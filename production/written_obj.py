"""Independent polygon check on retained OBJ bytes. This module never invokes a loader."""
import hashlib
import io
import json
import math
import os
import re
import stat

from file_security import SecurityError, check_path
from native_readback import MAX_BYTES
from worker_boundary import OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR
from obj_shape import TOLERANCE, compare_normals, compare_with_mapping
from uv_checks import UVComparisonError, compare_mapped_corners, validate_snapshot

REFERENCE = 'sop-export-source.json'
MAX_POINTS = 20000
MAX_FACES = 40000
MAX_RING = 256
MAX_UV_CORNERS = 65536
DECIMAL = re.compile(br'^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?\Z')
INDEX = re.compile(br'^[+-]?[0-9]+\Z')


def save_source(job, shape, uv_snapshot=None, normals=None):
    """The worker owns this optional file and creates it once, before geometry export."""
    try:
        if any(len(face) > MAX_RING for face in shape[1]):
            return
        reference = {'schema': 1, 'job': os.path.basename(job), 'pid': os.getpid(), 'shape': shape}
        if uv_snapshot is not None:
            reference['uv'] = 'size_limit'
            if sum(map(len, shape[1])) <= MAX_UV_CORNERS:
                reference['uv'] = [[corner[1] for corner in face] for face in uv_snapshot]
        if normals is not None:
            owner, values = normals
            reference['normals'] = {'owner': owner, 'values': values if owner == 'absent' or
                                    sum(map(len, shape[1])) <= MAX_UV_CORNERS else 'size_limit'}
        data = json.dumps(reference, separators=(',', ':'), allow_nan=False).encode('ascii')
        if len(data) > MAX_BYTES and 'normals' in reference:
            reference['normals'] = 'size_limit'
            data = json.dumps(reference, separators=(',', ':'), allow_nan=False).encode('ascii')
        if len(data) > MAX_BYTES and isinstance(reference.get('uv'), list):
            reference['uv'] = 'size_limit'
            data = json.dumps(reference, separators=(',', ':'), allow_nan=False).encode('ascii')
        if len(data) > MAX_BYTES:
            return
        fd = os.open(os.path.join(job, REFERENCE), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
        with os.fdopen(fd, 'wb') as out:
            out.write(data)
    except (IOError, OSError, ValueError):
        # The export and the native read still run if the optional reference cannot be saved.
        return


def read_private(job, relative, limit=MAX_BYTES):
    path = os.path.join(job, relative)
    check_path(job, path)
    with open(path, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('Unusable file')
        data = stream.read(info.st_size + 1)
        if len(data) != info.st_size:
            raise ValueError('File size changed')
        return data


def worker_request_identity(job, worker_pid, request):
    expected = hashlib.sha256(request.encode('ascii')).hexdigest()
    result = {'expected_sha256': expected, 'observed_sha256': None,
              'status': 'unverified', 'startup_verified': False}
    try:
        pre = json.loads(read_private(job, 'PRE_GEOMETRY.json', 65536).decode('utf8'))
    except (OSError, SecurityError, ValueError, RecursionError):
        return result
    if (not isinstance(pre, dict) or type(pre.get('pid')) is not int or pre['pid'] != worker_pid
            or not isinstance(pre.get('cwd'), str) or os.path.normcase(pre['cwd']) != os.path.normcase(job)
            or pre.get('stage') != 'before_geometry'):
        return result
    actual = pre.get('stdin_sha256')
    if not isinstance(actual, str) or not re.fullmatch('[0-9a-f]{64}', actual):
        return result
    result.update(observed_sha256=actual, status='match' if expected == actual else 'different')
    if result['status'] == 'match':
        isolation = (pre.get('effective_temp'), pre.get('effective_preferences'))
        result['startup_verified'] = pre.get('python_and_core_match') is True and all(
            isinstance(check, dict) and check.get('status') == 'match' for check in isolation)
    return result


def decode_mesh(shape, maximum):
    points, faces = shape
    if (not isinstance(points, list) or not 0 < len(points) <= MAX_POINTS
            or not isinstance(faces, list) or not 0 < len(faces) <= MAX_FACES):
        raise ValueError('Invalid mesh size')
    for point in points:
        if (not isinstance(point, list) or len(point) != 3
                or not all(type(v) in (int, float) and math.isfinite(v) and abs(v) <= maximum for v in point)):
            raise ValueError('Invalid mesh position')
    for face in faces:
        if (not isinstance(face, list) or not 3 <= len(face) <= MAX_RING
                or not all(type(i) is int and 0 <= i < len(points) for i in face)):
            raise ValueError('Invalid mesh face')
    return tuple(map(tuple, points)), tuple(map(tuple, faces))


def read_source(job, pid, include_uv=False, include_normals=False):
    data = json.loads(read_private(job, REFERENCE).decode('ascii'))
    if (not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1
            or type(data.get('pid')) is not int or data['pid'] != pid or data.get('job') != os.path.basename(job)):
        raise ValueError('Unbound reference')
    shape = decode_mesh(data['shape'], math.nextafter(1000000., 0.))
    if include_normals:
        return shape, data.get('uv'), data.get('normals')
    return (shape, data.get('uv')) if include_uv else shape


def polygon_payload(raw):
    return parse_polygons(raw, capture_uv=False)[0]


def parse_polygons(raw, capture_uv):
    shape, uv, _ = parse_attributes(raw, capture_uv, capture_normals=False)
    return shape, uv


def parse_attributes(raw, capture_uv, capture_normals, layer_limit=MAX_UV_CORNERS):
    """Parse the polygon subset emitted by the bundled Wavefront writer. Never follow references."""
    points, rings = [], []
    # Each captured layer keeps its own table and face-corner index rings.
    layers = {axis: ([], []) for axis, enabled in ((1, capture_uv), (2, capture_normals)) if enabled}
    corners = 0
    counts = [0, 0, 0]
    max_ref = [-1, -1, -1]
    for line in io.BytesIO(raw):
        if len(line) > 65536:
            raise ValueError('Oversized record')
        fields = line.partition(b'#')[0].split()
        if not fields:
            continue
        op, args = fields[0], fields[1:]
        if op in (b'g', b'o', b's', b'usemtl', b'mtllib'):
            continue
        if op in (b'v', b'vt', b'vn'):
            limits = {b'v': (3, 4), b'vt': (1, 3), b'vn': (3, 3)}
            lo, hi = limits[op]
            if not lo <= len(args) <= hi or not all(DECIMAL.match(t) for t in args):
                raise ValueError('Invalid coordinate')
            values = tuple(map(float, args))
            if any(math.isnan(v) or math.isinf(v) for v in values):
                raise ValueError('Nonfinite coordinate')
            if op == b'v':
                if (len(points) >= MAX_POINTS or max(map(abs, values[:3])) > 2000000
                        or (len(values) == 4 and values[3] != 1.0)):
                    raise ValueError('Unsupported position')
                points.append(values[:3])
            axis = (b'v', b'vt', b'vn').index(op)
            counts[axis] += 1
            if axis in layers:
                if layer_limit is None or counts[axis] <= layer_limit:
                    layers[axis][0].append(values)
                else:
                    del layers[axis]
            continue
        if op != b'f' or not 3 <= len(args) <= MAX_RING or len(rings) >= MAX_FACES:
            raise ValueError('Unsupported OBJ record')
        corners += len(args)
        if layer_limit is not None and corners > layer_limit:
            layers.clear()
        ring = []
        indices = {axis: [] for axis in layers}
        for token in args:
            elements = token.split(b'/')
            if len(elements) > 3 or not elements[0] or not elements[-1]:
                raise ValueError('Invalid corner')
            for axis, val in enumerate(elements):
                if not val:
                    continue
                if len(val) > 12 or not INDEX.match(val):
                    raise ValueError('Invalid index')
                index = int(val)
                resolved = index - 1 if index > 0 else counts[axis] + index
                if index == 0 or resolved < 0:
                    raise ValueError('Invalid index')
                max_ref[axis] = max(resolved, max_ref[axis])
                if axis == 0:
                    ring.append(resolved)
                elif axis in layers:
                    indices[axis].append(resolved)
            for axis, values in indices.items():
                if len(elements) <= axis or not elements[axis]:
                    values.append(None)
        # The bundled 17.5 writer reverses native polygon winding in the text file.
        rings.append(tuple(reversed(ring)))
        for axis, values in indices.items():
            layers[axis][1].append(tuple(reversed(values)))
    if not points or not rings or any(high >= count for high, count in zip(max_ref, counts)):
        raise ValueError('Missing geometry or referenced element')
    return (tuple(points), tuple(rings)), layers.get(1), layers.get(2)


def compare_file_uv(snapshot, faces, shape, parsed, point_map):
    coords, refs = parsed
    total = sum(map(len, refs))
    present = sum(index is not None for row in refs for index in row)
    coverage = {'corners': total, 'referenced_corners': present}
    if present < total:
        return dict(coverage, status='missing' if present == 0 else 'partial')
    dst_positions, dst_faces = shape
    target = [[(dst_positions[p], coords[t]) for p, t in zip(face, row)] for face, row in zip(dst_faces, refs)]
    try:
        measure = compare_mapped_corners(snapshot, target, faces, dst_faces, point_map)
    except UVComparisonError as error:
        status = {'returned_uv_changed': 'uv_changed', 'returned_w_missing': 'w_missing',
                  'returned_w_changed': 'w_changed'}[error.checkpoint]
        return dict(coverage, status=status)
    except ValueError:
        return dict(coverage, status='unverified', reason='corner_values_or_correspondence')
    return dict(coverage, status='matched', max_uv_error=measure['max_uv_error'],
                max_position_error=measure['max_position_error'],
                max_w_error=measure['max_w_error'], explicit_w_pairs=measure['explicit_w_pairs'])


def measure_written_layers(path, fingerprint, source, uv, normals):
    """Compare the stored polygon mesh and requested layers against the export source."""
    active = [key for key, layer in (('uv', uv), ('normals', normals)) if layer is not None]
    active.append('geometry')
    result = {}
    try:
        with open(path, 'rb') as stream:
            raw = stream.read(fingerprint['bytes'] + 1)
        if len(raw) != fingerprint['bytes'] or hashlib.sha256(raw).hexdigest() != fingerprint['sha256']:
            return {k: {'status': 'unverified', 'reason': 'file_changed'} for k in active}
        shape, uv_refs, normal_refs = parse_attributes(raw, uv is not None, normals is not None,
                                                     layer_limit=None)
        result['geometry'], point_map = compare_with_mapping(source, shape)
        if uv is not None:
            result['uv'] = compare_file_uv(uv, source[1], shape, uv_refs, point_map)
        if normals is not None:
            result['normals'] = compare_file_normals(normals, normal_refs, source[1], shape[1], point_map)
    except (IOError, OSError, ValueError, OverflowError):
        for key in active:
            result.setdefault(key, {'status': 'unverified', 'reason': 'file_or_geometry_unverified'})
    for measurement in result.values():
        measurement['sha256'] = fingerprint['sha256']
    return result


def measure_written_uv(path, fingerprint, source, snapshot):
    return measure_written_layers(path, fingerprint, source, snapshot, None)['uv']


def corner_uv_result(source, raw_uv, shape, parsed, point_map):
    if raw_uv == 'size_limit' or (isinstance(raw_uv, list) and parsed is None):
        return {'status': 'unverified', 'reason': 'size_limit'}
    positions, faces = source
    if (not isinstance(raw_uv, list) or len(raw_uv) != len(faces)
            or any(not isinstance(row, list) or len(row) != len(face) for row, face in zip(raw_uv, faces))):
        return {'status': 'unverified', 'reason': 'invalid_source'}
    source_snapshot = [[(positions[i], uv) for i, uv in zip(face, row)] for face, row in zip(faces, raw_uv)]
    try:
        validate_snapshot(source_snapshot)
    except (ValueError, OverflowError):
        return {'status': 'unverified', 'reason': 'invalid_source'}
    return compare_file_uv(source_snapshot, faces, shape, parsed, point_map)


def corner_normal_result(reference, parsed, source_faces, written_faces, point_map):
    if reference == 'size_limit' or parsed is None:
        return {'status': 'unverified', 'reason': 'source_or_capture_limit'}
    if not isinstance(reference, dict) or reference.get('owner') not in ('vertex', 'point', 'absent'):
        return {'status': 'unverified', 'reason': 'invalid_source'}
    owner, values = reference['owner'], reference.get('values')
    if values == 'size_limit':
        return {'status': 'unverified', 'reason': 'source_or_capture_limit'}
    if owner == 'absent':
        if values != []:
            return {'status': 'unverified', 'reason': 'invalid_source'}
    elif (not isinstance(values, list) or len(values) != len(source_faces) or
          any(not isinstance(row, list) or len(row) != len(face) for row, face in zip(values, source_faces)) or
          any(not isinstance(v, list) or len(v) != 3 or
              not all(type(c) in (float, int) and -1e100 < c < 1e100 for c in v)
              for row in values for v in row)):
        return {'status': 'unverified', 'reason': 'invalid_source'}
    return compare_file_normals((owner, values), parsed, source_faces, written_faces, point_map)


def compare_file_normals(reference, parsed, source_faces, written_faces, point_map):
    owner, values = reference
    coords, rings = parsed
    total = sum(map(len, rings))
    present = sum(i is not None for row in rings for i in row)
    result = {'corners': total, 'referenced_corners': present, 'source_owner': owner}
    if present < total:
        status = 'partial' if present else 'absent_both' if owner == 'absent' else 'missing'
        return dict(result, status=status)
    if owner == 'absent':
        return dict(result, status='added')
    written = [[coords[i] for i in row] for row in rings]
    comparison = compare_normals((owner, values), ('obj_corner', written), source_faces, written_faces, point_map)
    result.update({k:comparison[k] for k in ('status', 'corners_compared', 'corners_outside_tolerance',
                                            'max_component_error', 'component_tolerance')})
    return result


def preload_record(job, pid):
    """Read the original worker's pre-load observation. The retained file is checked separately."""
    try:
        raw = read_private(job, 'OBJ-GEOIO-LOOKUP.json')
        record = json.loads(raw.decode('ascii'))
    except (OSError, SecurityError, ValueError, RecursionError):
        return None, None, None
    if (not isinstance(record, dict) or type(record.get('schema')) is not int or record['schema'] != 1
            or record.get('phase') != 'before_standard_obj_load' or record.get('job') != os.path.basename(job)
            or type(record.get('pid')) is not int or record['pid'] != pid
            or record.get('obj_file') != 'artifacts/geometry.obj'):
        return None, None, None
    obj = record.get('obj')
    if (not isinstance(obj, dict) or type(obj.get('bytes')) is not int or not 0 < obj['bytes'] <= MAX_BYTES
            or not isinstance(obj.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', obj['sha256'])):
        return None, None, None
    return record, {'bytes': obj['bytes'], 'sha256': obj['sha256']}, hashlib.sha256(raw).hexdigest()


def preload_fingerprint(job, pid):
    _, fingerprint, _ = preload_record(job, pid)
    return fingerprint


def retained_rule_lookup(job, pid, installed):
    """Describe the bound worker's pre-load lookup, without opening other search paths."""
    record, fingerprint, digest = preload_record(job, pid)
    if record is None:
        return {'status': 'receipt_unavailable'}
    evidence = {'status': 'unconfirmed', 'receipt_sha256': digest, 'obj': fingerprint}
    lookup = record.get('lookup')
    if not isinstance(lookup, dict):
        return evidence
    first, paths = lookup.get('first'), lookup.get('all')
    if not (isinstance(first, str) and 0 < len(first) <= 32767 and isinstance(paths, list)
            and 0 < len(paths) <= 64 and all(isinstance(p, str) and 0 < len(p) <= 32767 for p in paths)):
        return evidence
    from obj_rule_lookup import installed_keys, lookup_status
    try:
        status = lookup_status(first, paths, installed_keys(installed), lookup.get('installed_sha256'))
    except (OSError, ValueError):
        return evidence
    if lookup.get('status') != status or (status == 'fixed_install_only' and lookup.get('errors') != {}):
        evidence['status'] = 'inconsistent_receipt'
    else:
        evidence['status'] = status
    return evidence


def retained_load_return(job, pid, before):
    """Bind optional return evidence to the pre-load observation and surviving OBJ bytes."""
    try:
        os.lstat(os.path.join(job, 'obj-load-return.json'))
        raw = read_private(job, 'obj-load-return.json', limit=8192)
    except FileNotFoundError:
        return {'status': 'unavailable'}
    except (OSError, SecurityError, ValueError):
        return {'status': 'invalid_record'}
    try:
        item = json.loads(raw.decode('ascii'))
        if (not isinstance(item, dict) or type(item.get('schema')) is not int or item['schema'] != 1
                or item.get('phase') != 'standard_obj_load_returned' or type(item.get('pid')) is not int
                or item['pid'] != pid or item.get('job') != os.path.basename(job)
                or item.get('obj_file') != 'artifacts/geometry.obj'):
            return {'status': 'invalid_record'}
        actual = item.get('obj')
        if not before or not isinstance(actual, dict) or type(actual.get('bytes')) is not int or actual != before:
            return {'status': 'identity_unverified'}
        contents = read_private(job, os.path.join('artifacts', 'geometry.obj'))
        if len(contents) != before['bytes'] or hashlib.sha256(contents).hexdigest() != before['sha256']:
            return {'status': 'identity_unverified'}
    except (UnicodeError, ValueError, RecursionError, OSError, SecurityError):
        return {'status': 'invalid_record'}
    return {'status': 'recorded', 'file': 'obj-load-return.json',
            'sha256': hashlib.sha256(raw).hexdigest(), 'obj_sha256': before['sha256']}


def retained_load_exception(job, pid):
    """Validate the private exception record against the same PID's pre-load OBJ fingerprint."""
    try:
        raw = read_private(job, 'OBJ-LOAD-ERROR.json', limit=128*1024)
        data = json.loads(raw.decode('ascii'))
    except (OSError, SecurityError, ValueError, RecursionError):
        return None
    if (not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1
            or data.get('phase') != 'standard_obj_load_exception' or data.get('job') != os.path.basename(job)
            or type(data.get('worker_pid')) is not int or data['worker_pid'] != pid
            or data.get('checkpoint') not in (OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR)
            or data.get('obj_file') != 'artifacts/geometry.obj'):
        return None
    details = data.get('details')
    if not isinstance(details, dict) or not isinstance(details.get('class_name'), str) or not details['class_name']:
        return None
    fingerprint = preload_fingerprint(job, pid)
    obj = data.get('obj')
    if not fingerprint or not isinstance(obj, dict) or type(obj.get('bytes')) is not int or obj != fingerprint:
        return None
    receipt = {'checkpoint': data['checkpoint'], 'file': 'OBJ-LOAD-ERROR.json',
               'sha256': hashlib.sha256(raw).hexdigest()}
    codes = data.get('exception_codes')
    if (data['checkpoint'] == OBJ_PYTHON_ERROR and isinstance(codes, dict) and codes
            and codes.keys() <= {'errno', 'winerror'}
            and all(type(v) is int and -0x80000000 <= v <= 0xffffffff for v in codes.values())):
        receipt['exception_codes'] = codes
    return receipt


def retained_export(job, pid):
    """Parent only. Inspect the bytes that remain after the original worker tree stops."""
    try:
        raw = read_private(job, os.path.join('artifacts', 'geometry.obj'))
    except (OSError, SecurityError, ValueError):
        return None
    retained = {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
    before = preload_fingerprint(job, pid)
    identity = {'status': 'unverified'}
    if before is not None:
        identity = {'status': 'match' if before == retained else 'changed', 'before': before}
    result = dict(retained, status='unverified', preload_identity=identity)
    try:
        source, reference_uv, normals = read_source(job, pid, include_normals=True)
    except (OSError, SecurityError, TypeError, ValueError, KeyError, OverflowError, RecursionError):
        if before is None:
            return None
        result['reason'] = 'source_snapshot_unavailable'
        return result
    try:
        shape, parsed_uv, parsed_n = parse_attributes(raw, isinstance(reference_uv, list), isinstance(normals, dict))
    except ValueError:
        result['reason'] = 'unsupported_or_invalid_obj'
        return result
    try:
        match, point_map = compare_with_mapping(source, shape)
    except ValueError:
        result['reason'] = 'geometry_correspondence_not_verified'
        return result
    result.update(status='matched', points=match['points'], polygons=match['polygons'],
                  corners=match['corners'], max_position_error=match['max_position_error'],
                  position_tolerance=match['position_tolerance'], winding='OBJ reversed relative to SOP')
    if reference_uv is not None:
        result['uv'] = corner_uv_result(source, reference_uv, shape, parsed_uv, point_map)
    if normals is not None:
        result['normals'] = corner_normal_result(normals, parsed_n, source[1], shape[1], point_map)
    return result

RETURNED_MESH = 'obj-returned-mesh.json'
MAX_REPLAY_CORNERS = 65536


def record_returned_mesh(job, fingerprint, shape):
    """Record the mesh read from HOM immediately after its standard OBJ call (worker, Python 2.7)."""
    points, faces = shape
    if (len(points) > MAX_POINTS or len(faces) > MAX_FACES
            or sum(map(len, faces)) > MAX_REPLAY_CORNERS or any(len(f) > MAX_RING for f in faces)):
        return
    record = {'schema': 1, 'phase': 'standard_obj_returned_mesh', 'job': os.path.basename(job),
              'pid': os.getpid(), 'obj': fingerprint, 'shape': shape}
    data = json.dumps(record, separators=(',', ':'), allow_nan=False).encode('ascii')
    if len(data) > MAX_BYTES:
        raise ValueError('Unexpected returned mesh record size')
    target = os.path.join(job, RETURNED_MESH)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
    return hashlib.sha256(data).hexdigest()


def replay_returned_mesh(job, pid):
    """Independently compare two worker snapshots after the worker and its children have exited."""
    try:
        os.lstat(os.path.join(job, RETURNED_MESH))
        payload = read_private(job, RETURNED_MESH)
    except FileNotFoundError:
        return {'status': 'unavailable'}
    except (OSError, ValueError, SecurityError):
        return {'status': 'invalid_record'}
    try:
        item = json.loads(payload.decode('ascii'))
        if (not isinstance(item, dict) or type(item.get('schema')) is not int or item['schema'] != 1
                or item.get('phase') != 'standard_obj_returned_mesh' or item.get('job') != os.path.basename(job)
                or type(item.get('pid')) is not int or item['pid'] != pid):
            return {'status': 'invalid_record'}
        geometry = read_private(job, os.path.join('artifacts', 'geometry.obj'))
        fingerprint = {'bytes': len(geometry), 'sha256': hashlib.sha256(geometry).hexdigest()}
        if (not isinstance(item.get('obj'), dict) or type(item['obj'].get('bytes')) is not int
                or item['obj'] != fingerprint):
            return {'status': 'different_obj'}
        returned = decode_mesh(item['shape'], 1000000. + TOLERANCE)
        if sum(map(len, returned[1])) > MAX_REPLAY_CORNERS:
            return {'status': 'invalid_record'}
    except (KeyError, TypeError, UnicodeError, OSError, ValueError, OverflowError, RecursionError, SecurityError):
        return {'status': 'invalid_record'}
    evidence = {'receipt_sha256': hashlib.sha256(payload).hexdigest(), 'obj_sha256': fingerprint['sha256']}
    try:
        source = read_source(job, pid)
    except (KeyError, TypeError, OSError, ValueError, OverflowError, RecursionError, SecurityError):
        return dict(evidence, status='source_unavailable')
    try:
        measured = compare_with_mapping(source, returned)[0]
    except ValueError as error:
        return dict(evidence, status='comparison_failed', detail=str(error))
    return dict(evidence, status='matched', measurement=measured)


def verify_saved_layers(source, saved, references, parsed, point_map, report, requested):
    """Corroborate the successful worker layer checks against the retained file."""
    results = {}
    for key in requested:
        layer = parsed[key]
        reference = references[key]
        reported = report['uv']['written_obj'] if key == 'uv' else report['written_obj_normals']
        limited = reference == 'size_limit' or (
            key == 'normals' and isinstance(reference, dict) and reference.get('values') == 'size_limit')
        if limited:
            # Large jobs can omit the source values. Verify every saved face reference
            # and label exactly which part of the independent comparison was possible.
            rings = layer[1]
            total = sum(map(len, rings))
            covered = sum(index is not None for ring in rings for index in ring)
            if covered != total or covered != reported['referenced_corners']:
                raise ValueError('Saved OBJ ' + key + ': incomplete face references')
            if key == 'uv':
                explicit = sum(len(layer[0][index]) == 3 for ring in rings for index in ring)
                if explicit < reported['explicit_w_pairs']:
                    raise ValueError('Saved OBJ uv: insufficient explicit W references')
            if key == 'normals' and isinstance(reference, dict):
                if reference.get('owner') != reported['source_owner']:
                    raise ValueError('Saved OBJ normals: source ownership differs')
            results[key] = {'status': 'coverage_only_source_limit', 'corners': total,
                            'referenced_corners': covered}
            continue
        if key == 'uv':
            actual = corner_uv_result(source, reference, saved, layer, point_map)
        else:
            actual = corner_normal_result(reference, layer, source[1], saved[1], point_map)
        if actual['status'] not in ('matched', 'match'):
            raise ValueError('Saved OBJ ' + key + ': ' + actual['status'])
        if any(reported.get(field) != value for field, value in actual.items()):
            raise ValueError('Saved OBJ ' + key + ': values differ from the worker measurement')
        results[key] = actual
    return results


def verify_saved_mesh(job, pid, report, requested=()):
    """Recompute the saved OBJ measurement from the export source after the worker exits."""
    raw = read_private(job, os.path.join('artifacts', 'geometry.obj'))
    fingerprint = {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
    if fingerprint != report['files']['geometry.obj']:
        raise ValueError('Saved OBJ changed before the parent geometry comparison')
    try:
        if requested:
            source, uv_reference, normal_reference = read_source(job, pid, include_normals=True)
        else:
            source = read_source(job, pid)
    except (TypeError, KeyError, ValueError, OverflowError, RecursionError) as error:
        raise ValueError('Saved OBJ source snapshot is invalid: ' + str(error))
    saved, uv, normals = parse_attributes(raw, 'uv' in requested, 'normals' in requested, layer_limit=None)
    try:
        measurement, point_map = compare_with_mapping(source, saved)
    except ValueError as error:
        raise ValueError('Saved OBJ geometry: ' + str(error))
    measurement['sha256'] = fingerprint['sha256']
    reported = report['written_obj_geometry']
    if any(reported.get(key) != value for key, value in measurement.items()):
        raise ValueError('Saved OBJ geometry differs from the worker measurement')
    if requested:
        measurement['attributes'] = verify_saved_layers(
            source, saved, {'uv': uv_reference, 'normals': normal_reference},
            {'uv': uv, 'normals': normals}, point_map, report, requested)
    return measurement


def require_returned_replay(job, report, replay):
    shape = report['obj_geometry']
    if replay['status'] == 'unavailable' and shape['corners'] > MAX_REPLAY_CORNERS:
        # Eligibility comes from the retained file as well as the result.
        raw = read_private(job, os.path.join('artifacts', 'geometry.obj'))
        positions, faces = polygon_payload(raw)
        actual = (len(positions), len(faces), sum(map(len, faces)))
        if actual == (shape['points'], shape['polygons'], shape['corners']):
            replay['status'] = 'outside_replay_limit'
            replay['corners'] = actual[2]
            return
    if replay['status'] != 'matched' or replay['measurement'] != shape:
        raise ValueError('Returned OBJ shape replay: ' + replay['status'] + '; report not corroborated')
