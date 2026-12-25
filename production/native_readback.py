"""Tie completed native geometry readbacks to the bytes retained by this job."""
from __future__ import print_function

import hashlib
import json
import os
import stat

from file_security import SecurityError, check_path
from obj_shape import TOLERANCE

NATIVE_FILES = ('geometry.hip', 'geometry.bgeo.sc')
OBJ = 'geometry.obj'
SOP_FILES = NATIVE_FILES + (OBJ,)
MAX_BYTES = 8000000


def fingerprint(job, name):
    if name not in SOP_FILES + ('geometry.glb', 'render.png'):
        raise ValueError('Unexpected native artifact')
    path = os.path.join(job, 'artifacts', name)
    check_path(job, path)
    with open(path, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
            raise ValueError('Invalid native artifact size or type')
        remaining = info.st_size
        digest = hashlib.sha256()
        while remaining:
            block = stream.read(min(65536, remaining))
            if not block:
                raise ValueError('Native artifact was truncated')
            digest.update(block)
            remaining -= len(block)
        if stream.read(1):
            raise ValueError('Native artifact grew during verification')
    return {'bytes': info.st_size, 'sha256': digest.hexdigest()}


def receipt_path(job, name):
    return os.path.join(job, 'readback-' + name + '.json')


def record_readback(job, name, before, result_bytes=None):
    """Called only after reopening this file and comparing its in-memory geometry."""
    if fingerprint(job, name) != before:
        raise ValueError('Native artifact changed during readback')
    receipt = dict(before, schema=1, file=name,
                   job=os.path.basename(job), worker_pid=os.getpid())
    if name == OBJ or result_bytes is not None:
        receipt['report_sha256'] = hashlib.sha256(result_bytes).hexdigest()
    payload = (json.dumps(receipt, sort_keys=True) + '\n').encode('ascii')
    fd = os.open(receipt_path(job, name), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write(payload)


def retained_readbacks(job, worker_pid, result_bytes=None, native_only=False):
    """Parent-side check after the worker tree has stopped. Inspect each file independently."""
    retained = {}
    final_file = 'geometry.bgeo.sc' if native_only else OBJ
    for name in (NATIVE_FILES if native_only or result_bytes is None else SOP_FILES):
        path = receipt_path(job, name)
        try:
            check_path(job, path)
            if os.stat(path).st_nlink != 1 or os.lstat(os.path.join(job, 'artifacts', name)).st_nlink != 1:
                continue
            with open(path, 'rb') as receipt_file:
                raw = receipt_file.read(1025)
            if len(raw) > 1024:
                continue
            data = json.loads(raw.decode('ascii'))
            actual = fingerprint(job, name)
            expected = dict(actual, schema=1, file=name, job=os.path.basename(job), worker_pid=worker_pid)
            if result_bytes is not None and name == final_file:
                expected['report_sha256'] = hashlib.sha256(result_bytes).hexdigest()
            if data == expected and type(data['schema']) is int and type(data['bytes']) is int and type(data['worker_pid']) is int:
                retained[name] = actual
        except (IOError, OSError, SecurityError, ValueError):
            continue
    return retained


# sim_rigid's contact report (up to MAX_CONTACTS pairs of names, two simulations) alone can pass 32 KiB.
MAX_RESULT_BYTES = 131072


def read_result_bytes(job):
    path = os.path.join(job, 'artifacts', 'RESULT.json')
    check_path(job, path)
    with open(path, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_RESULT_BYTES:
            raise ValueError('Invalid SOP result file')
        raw = stream.read(MAX_RESULT_BYTES + 1)
        if len(raw) != info.st_size:
            raise ValueError('SOP result changed')
    return raw


def verify_noise_materials(job, report, material_ids):
    """The textures folder holds exactly one reported PNG per requested noise_material, with matching digests."""
    noise_materials = report.get('noise_materials') if isinstance(report, dict) else None
    folder = os.path.join(job, 'artifacts', 'textures')
    if (not isinstance(noise_materials, dict) or set(noise_materials) != material_ids or not os.path.isdir(folder)
            or set(os.listdir(folder)) != {name + '.png' for name in material_ids}):
        raise ValueError('Noise material texture evidence is missing or inconsistent')
    for name, entry in noise_materials.items():
        if not isinstance(entry, dict) or entry.get('texture') != 'textures/' + name + '.png':
            raise ValueError('Noise material texture evidence is missing or inconsistent')
        path = os.path.join(folder, name + '.png')
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= 1000000:
            raise ValueError('Noise material texture evidence is missing or inconsistent')
        with open(path, 'rb') as stream:
            data = stream.read()
        if (entry.get('bytes') != len(data) or entry.get('sha256') != hashlib.sha256(data).hexdigest()
                or not data.startswith(b'\x89PNG\r\n\x1a\n')):
            raise ValueError('Noise material texture digest differs')


def verified_native_delivery(job, worker_pid, request):
    """Verify the final report against this request, the retained native files and their receipts."""
    from written_obj import worker_request_identity

    identity = worker_request_identity(job, worker_pid, request)
    if identity['status'] != 'match':
        raise ValueError('Native worker input evidence differs')
    if not identity['startup_verified']:
        raise ValueError('Native worker runtime or isolation not verified')
    raw = read_result_bytes(job)
    files = retained_readbacks(job, worker_pid, raw, native_only=True)
    report = json.loads(raw.decode('utf8'))
    names = set(os.listdir(os.path.join(job, 'artifacts')))
    delivery = json.loads(request).get('delivery')
    expected = set(NATIVE_FILES)
    if delivery == 'hip_bgeo_glb':
        expected.add('geometry.glb')
        files['geometry.glb'] = fingerprint(job, 'geometry.glb')
    material_ids = {n.get('id') for n in json.loads(request).get('nodes', []) if n.get('type') == 'noise_material'}
    listed = names - {'textures'} if material_ids else names
    if 'render' in json.loads(request):
        listed = listed - {'render.png'}
        if (json.loads(request)['render'] or {}).get('turntable'):
            listed = listed - {'turntable', 'contact_sheet.png'}
        if (json.loads(request)['render'] or {}).get('aovs'):
            listed = listed - {'aov'}
    if set(('textures', 'surface')) & set(json.loads(request)):
        listed = listed - {'cop'}
    if 'bake' in json.loads(request):
        listed = listed - {'bake'}
    if 'paint' in json.loads(request):
        listed = listed - {'paint'}
    if any(n.get('type') == 'uv_auto' for n in json.loads(request).get('nodes', [])):
        listed = listed - {'uv'}
    if 'make_hda' in json.loads(request):
        listed = listed - {'hda'}
    from schema import validate_sop_request
    if validate_sop_request(json.loads(request))[0].get('imports'):
        listed = listed - {'imports'}
    if 'exports' in json.loads(request):
        listed = listed - {'exports'}
    if 'wedge' in json.loads(request):
        listed = listed - {'wedge'}
    if 'rig' in json.loads(request):
        listed = listed - {'rig'}
    if material_ids:
        verify_noise_materials(job, report, material_ids)
    if (set(files) != expected or listed != expected | {'RESULT.json'}
            or not isinstance(report, dict) or report.get('files') != files
            or report.get('delivery') != delivery or delivery not in ('hip_bgeo','hip_bgeo_glb') or report.get('own_obj_reloaded') is not False
            or report.get('request_sha256') != hashlib.sha256(request.encode('ascii')).hexdigest()
            or any(report.get(k) is not True for k in ('own_hip_reloaded','own_bgeo_reloaded','existing_sentinel_preserved'))
            or any(type(report.get(k)) is not int or report[k] < 1 for k in ('points','primitives','corners'))):
        raise ValueError('Native delivery evidence is missing or inconsistent')
    if delivery == 'hip_bgeo_glb':
        from glb_proof import verify
        report['glb_geometry'] = verify(job, worker_pid, report)
    return report


def verified_sop_result(job, worker_pid):
    """Verify the full standard OBJ result after the worker exits."""
    raw = read_result_bytes(job)
    retained = retained_readbacks(job, worker_pid, raw)
    if set(retained) != set(SOP_FILES):
        raise ValueError('Incomplete or inconsistent native readback receipts')
    report = json.loads(raw.decode('utf-8'))
    if (not isinstance(report, dict) or report.get('files') != retained
            or any(report.get(key) is not True for key in ('own_hip_reloaded', 'own_bgeo_reloaded', 'own_obj_reloaded'))):
        raise ValueError('Native result file verification failed')
    shape = report.get('obj_geometry')
    if (not isinstance(shape, dict) or shape.get('verified') is not True
            or shape.get('shared_point_indices_and_directed_faces') is not True
            or shape.get('position_tolerance') != TOLERANCE
            or type(shape.get('max_position_error')) not in (float, int)
            or not 0 <= shape['max_position_error'] <= TOLERANCE
            or shape.get('points') != report.get('points') or shape.get('polygons') != report.get('primitives')
            or any(type(shape.get(k)) is not int or shape[k] <= 0 for k in ('points', 'polygons', 'corners'))):
        raise ValueError('OBJ geometry verification missing or inconsistent')
    written = report.get('written_obj_geometry')
    if not isinstance(written, dict) or written.get('verified') is not True:
        raise ValueError('Saved OBJ coordinates or directed faces could not be verified')
    if (written.get('sha256') != retained[OBJ]['sha256']
            or written.get('shared_point_indices_and_directed_faces') is not True
            or any(type(written.get(k)) is not int or written[k] != shape[k]
                   for k in ('points', 'polygons', 'corners'))
            or written.get('position_tolerance') != TOLERANCE
            or type(written.get('max_position_error')) not in (float, int)
            or not 0 <= written['max_position_error'] <= TOLERANCE):
        raise ValueError('Saved OBJ geometry evidence does not match the retained file or returned mesh')
    return report


def required_uv_status(report):
    """Check both the reopened UV corners and those referenced by the output file."""
    uv = report.get('uv')
    total = report['obj_geometry']['corners']
    if not isinstance(uv, dict) or type(uv.get('corner_count')) is not int or uv['corner_count'] != total:
        return 'returned_unverified'

    def complete(data):
        if not isinstance(data, dict) or type(data.get('corners')) is not int or data['corners'] != total:
            return False
        explicit = data.get('explicit_w_pairs')
        return (type(explicit) is int and 0 <= explicit <= total
                and all(type(data.get(k)) in (float, int) and 0 <= data[k] <= TOLERANCE
                        for k in ('max_position_error', 'max_uv_error', 'max_w_error')))

    returned = uv.get('obj_roundtrip')
    if (not complete(returned) or returned.get('matched_by') != 'directed_point_rings'
            or uv.get('hip_bgeo_topology_positions_uv_equal') is not True):
        return 'returned_unverified'
    written = uv.get('written_obj')
    if not isinstance(written, dict) or written.get('sha256') != report['files'][OBJ]['sha256']:
        return 'written_unverified'
    status = written.get('status')
    present = written.get('referenced_corners')
    if (type(written.get('corners')) is not int or written['corners'] != total
            or type(present) is not int or not 0 <= present <= total):
        return 'written_unverified'
    if (status == 'missing' and present == 0) or (status == 'partial' and 0 < present < total):
        return 'written_' + status
    if present == total:
        if status == 'matched' and complete(written):
            return 'match'
        if status in ('uv_changed', 'w_missing', 'w_changed'):
            return 'written_' + status
    return 'written_unverified'


def required_normal_status(report):
    """Decide whether the explicit Normal SOP survived the standard OBJ read."""
    data = report.get('obj_normals')
    if not isinstance(data, dict):
        return 'unverified'
    source = data.get('source_owner')
    returned = data.get('returned_owner')
    if source == 'absent':
        return 'source_missing'
    if source not in ('point', 'vertex'):
        return 'unverified'
    status = data.get('status')
    if returned == 'absent' and status == 'missing':
        return 'missing'
    if returned not in ('point', 'vertex'):
        return 'unverified'
    if status in ('invalid_vector', 'correspondence_unverified'):
        return status
    total = report['obj_geometry']['corners']
    returned_status = normal_measurement(data, total)
    if returned_status != 'match':
        return returned_status
    written = report.get('written_obj_normals')
    if (not isinstance(written, dict) or written.get('sha256') != report['files'][OBJ]['sha256']
            or written.get('source_owner') != source or type(written.get('corners')) is not int
            or written['corners'] != total or type(written.get('referenced_corners')) is not int):
        return 'written_unverified'
    count = written['referenced_corners']
    if written.get('status') == 'missing' and count == 0:
        return 'written_missing'
    if written.get('status') == 'partial' and 0 < count < total:
        return 'written_partial'
    if count != total:
        return 'written_unverified'
    measured = normal_measurement(written, total)
    return 'match' if measured == 'match' else 'written_' + measured


def normal_measurement(data, total):
    status = data.get('status')
    compared = data.get('corners_compared')
    outside = data.get('corners_outside_tolerance')
    worst = data.get('max_component_error')
    if (type(compared) is not int or compared != total
            or type(outside) is not int or not 0 <= outside <= total
            or data.get('component_tolerance') != TOLERANCE
            or type(worst) not in (int, float) or not 0 <= worst < float('inf')):
        return 'unverified'
    if status == 'match' and outside == 0 and worst <= TOLERANCE:
        return 'match'
    if status == 'changed' and outside > 0 and worst > TOLERANCE:
        return 'changed'
    return 'unverified'


def verified_textures(job, request, report):
    """Re-read every artifacts/cop/<id>.png outside Houdini and tie it to the report and the request."""
    from render_png import read_png
    from schema import validate_sop_request
    from cop_spec import output_format
    textures = validate_sop_request(json.loads(request))[0].get('textures')
    folder = os.path.join(job, 'artifacts', 'cop')
    claimed = report.get('textures')
    if textures is None:
        if os.path.exists(folder) or claimed is not None:
            raise ValueError('Unrequested texture output')
        return None
    outputs = textures['outputs']
    if not isinstance(claimed, dict) or set(claimed) != set(outputs) or set(os.listdir(folder)) != {o + '.png' for o in outputs}:
        raise ValueError('Texture evidence is missing or inconsistent')
    result = {}
    for output in outputs:
        path = os.path.join(folder, output + '.png')
        check_path(job, path)
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_BYTES:
            raise ValueError('Invalid texture file')
        with open(path, 'rb') as stream:
            data = stream.read()
        entry = claimed[output]
        png = read_png(data, statistics=True)
        color_space, opaque = output_format(textures, output)
        if (not isinstance(entry, dict) or entry.get('bytes') != len(data) or entry.get('sha256') != hashlib.sha256(data).hexdigest()
                or png['has_srgb_chunk'] != (color_space == 'srgb') or (opaque and png['min_alpha'] != 255)
                or entry.get('file') != 'cop/' + output + '.png'
                or [png['width'], png['height']] != [textures['resolution']] * 2 or png['channels'] != 4 or png['bit_depth'] != 8):
            raise ValueError('Texture evidence differs from ' + output + '.png')
        result[output] = dict(entry, width=png['width'], height=png['height'], mean=png['mean'], has_srgb_chunk=png['has_srgb_chunk'],
                              min_alpha=png['min_alpha'], mean_rgba=png['mean_rgba'], verified_outside_houdini=True)
    return result


def verified_render(job, request, report):
    """Re-read the worker's render.png outside Houdini and tie it to the report and the request."""
    from render_png import read_png
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    render = graph.get('render')
    names = set(os.listdir(os.path.join(job, 'artifacts')))
    if render is None:
        if 'render.png' in names or 'render' in report:
            raise ValueError('Unrequested render output')
        return None
    claimed = report.get('render')
    actual = fingerprint(job, 'render.png')
    if not isinstance(claimed, dict) or claimed.get('file') != actual:
        raise ValueError('Render evidence differs from render.png')
    path = os.path.join(job, 'artifacts', 'render.png')
    with open(path, 'rb') as stream:
        info = read_png(stream.read())
    if [info['width'], info['height']] != render['resolution'] or info['max'] <= 0:
        raise ValueError('Render image does not match the request')
    for key in ('width', 'height', 'channels', 'bit_depth', 'coverage'):
        if claimed.get(key) != info[key]:
            raise ValueError('Render evidence differs from render.png')
    info['file'] = actual
    info['engine'] = render['engine']
    info['samples'] = render['samples']
    if render['turntable'] or 'turntable' in claimed or 'turntable' in names:
        info['turntable'] = verified_turntable(job, render, claimed.get('turntable'))
    if render['aovs'] or 'aovs' in claimed or 'aov' in names:
        info['aovs'] = verified_aovs(job, render, claimed.get('aovs'))
    info['verified_outside_houdini'] = True
    return info


AOV_CHANNELS = {'float': 1, 'vector': 3}


def verified_aovs(job, render, claimed):
    """Every requested AOV is an uncompressed EXR of the render size with the reported hash and finite pixels."""
    from exr_read import read_exr
    from render_spec import AOV_FOLDER, AOVS, aov_file
    folder = os.path.join(job, 'artifacts', AOV_FOLDER)
    if not render['aovs'] or not isinstance(claimed, list) or not os.path.isdir(folder) \
            or sorted(os.listdir(folder)) != sorted(aov_file(n) for n in render['aovs']) \
            or [item.get('aov') for item in claimed] != render['aovs']:
        raise ValueError('AOV output differs from the request')
    result = []
    for name, item in zip(render['aovs'], claimed):
        path = os.path.join(folder, aov_file(name))
        check_path(job, path)
        if os.path.getsize(path) > 4 * MAX_BYTES:
            raise ValueError('AOV file too large: ' + name)
        with open(path, 'rb') as stream:
            blob = stream.read()
        if hashlib.sha256(blob).hexdigest() != item.get('sha256'):
            raise ValueError('AOV differs from its evidence: ' + name)
        info = read_exr(blob)
        colour = [c for c in info['channels'] if c.split('.')[-1] not in ('A', 'a')]
        if [info['width'], info['height']] != render['resolution'] or len(colour) != AOV_CHANNELS[AOVS[name][1]]:
            raise ValueError('AOV image does not match the request: ' + name)
        result.append({'aov': name, 'file': item['file'], 'bytes': len(blob), 'sha256': item['sha256'],
                       'channels': info['channels'], 'data_window': info['data_window'], 'stats': info['stats']})
    return result


def verified_turntable(job, render, claimed):
    """Each view is a non-black PNG of the requested size with the reported hash, and the sheet tiles them."""
    from contact_sheet import FOLDER, MAX_BYTES, SHEET, check_sheet, sha256, view_name
    from render_png import read_png
    out = os.path.join(job, 'artifacts')
    wanted = [view_name(i) for i in range(render['turntable'])]
    if not render['turntable'] or not isinstance(claimed, dict) or not os.path.isdir(os.path.join(out, FOLDER)):
        raise ValueError('Turntable output differs from the request')
    if sorted(os.listdir(os.path.join(out, FOLDER))) != wanted or [v.get('file') for v in claimed.get('views', [])] != wanted:
        raise ValueError('Turntable views differ from the request')
    blobs = []
    for name, view in zip(wanted, claimed['views']):
        path = os.path.join(out, FOLDER, name)
        check_path(job, path)
        if os.path.getsize(path) > MAX_BYTES:
            raise ValueError('Turntable view too large')
        with open(path, 'rb') as stream:
            blob = stream.read()
        stats = read_png(blob)
        if sha256(blob) != view.get('sha256') or [stats['width'], stats['height']] != render['resolution'] or stats['max'] <= 0:
            raise ValueError('Turntable view differs from its evidence: ' + name)
        blobs.append(blob)
    path = os.path.join(out, SHEET)
    check_path(job, path)
    with open(path, 'rb') as stream:
        sheet = stream.read()
    if sha256(sheet) != (claimed.get('sheet') or {}).get('sha256'):
        raise ValueError('Contact sheet differs from its evidence')
    layout = check_sheet(sheet, blobs)
    return {'views': claimed['views'], 'sheet': dict(claimed['sheet'], **layout), 'tiles_checked': True}
