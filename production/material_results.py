"""Verify the dry-soil delivery after the Windows worker tree has stopped."""
import hashlib
import json
import os
from pathlib import Path
import stat
import struct
import zlib

from binding_contract import references, shader_values, validate_binding
from file_security import check_path
from material_pack import NAMES, maps_from_source, png_scanlines, validate_material

MAPS = {name + '.png' for name in NAMES}
COP_FILES = MAPS | {'cop_source_samples.json', 'dry_soil_source.hip'}
BOUND_FILES = COP_FILES | {'COP_STAGE_RESULT.json', 'scene.hip', 'mesh.bgeo.sc', 'mesh.obj'}
COP = 'cop2_soil_job'
BOUND = 'textured_soil_job'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def read_private(job, relative, limit):
    path = job / relative
    check_path(str(job), str(path))
    with path.open('rb') as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and 0 < info.st_size <= limit,
                'Invalid size or file type for ' + relative)
        blob = stream.read(info.st_size + 1)
        require(len(blob) == info.st_size, 'File size changed for ' + relative)
        return blob


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def assert_png(blob, expected_rows, color, name):
    """Accept the worker's RGBA8/filter-0 format independently of zlib version."""
    require(blob.startswith(b'\x89PNG\r\n\x1a\n'), 'Invalid PNG signature for ' + name)
    tags, data_parts = [], []
    pos = 8
    while pos < len(blob):
        require(pos + 12 <= len(blob) and len(tags) < 100, 'Invalid PNG framing')
        length = int.from_bytes(blob[pos:pos + 4], 'big')
        end = pos + 8 + length
        require(end + 4 <= len(blob), 'Truncated PNG chunk')
        tag, data = blob[pos + 4:pos + 8], blob[pos + 8:end]
        require(zlib.crc32(tag + data) == int.from_bytes(blob[end:end + 4], 'big'), 'Invalid PNG checksum')
        tags.append(tag)
        if tag == b'IHDR':
            require(data == struct.pack('>IIBBBBB', 128, 128, 8, 6, 0, 0, 0), 'Unexpected PNG layout')
        elif tag == b'sRGB':
            require(data == b'\0', 'Unexpected PNG color intent')
        elif tag == b'IDAT':
            data_parts.append(data)
        elif tag == b'IEND':
            require(not data and end + 4 == len(blob), 'Invalid PNG end')
        pos = end + 4
    expected_tags = [b'IHDR'] + ([b'sRGB'] if color else []) + [b'IDAT'] * len(data_parts) + [b'IEND']
    require(data_parts and tags == expected_tags, 'Unexpected PNG chunk order or color space for ' + name)
    decoder = zlib.decompressobj()
    pixels = decoder.decompress(b''.join(data_parts), len(expected_rows) + 1)
    require(decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail and pixels == expected_rows,
            'Pixel replay differs for ' + name)


def artifact_content(job, tool):
    limit = 8_000_000 if tool == COP else 32_000_000
    expected = COP_FILES if tool == COP else BOUND_FILES
    folder = job / 'artifacts'
    check_path(str(job), str(folder))
    require({p.name for p in folder.iterdir()} == expected | {'RESULT.json'}, 'Material artifact set differs')
    content, total = {}, 0
    for name in sorted(expected):
        cap = 32768 if name == 'COP_STAGE_RESULT.json' else 1800000 if name.endswith('.json') else 140000 if name in MAPS else limit
        blob = read_private(job, 'artifacts/' + name, min(cap, limit - total))
        total += len(blob)
        content[name] = blob
    require(total < limit, 'Material artifact size limit')
    return content


def check_cop(report, content, settings):
    require(report['parameters'] == settings and report['size'] == 128 and report['recipe'] == 'dry_soil_v1'
            and all(report.get(k) is True for k in ('own_source_hip_reloaded', 'core_worker_cop_cook',
                        'reloaded_noise_and_gradient_equal', 'auxiliary_map_replay_equal', 'sentinel_preserved')),
            'Incomplete COP replay report')
    samples = json.loads(content['cop_source_samples.json'])
    require(samples['parameters'] == settings and samples['size'] == 128, 'Saved sample settings differ')
    source = samples['noise_height']
    heights, maps = maps_from_source(source, settings)
    require(report['raw_source_sha256'] == digest(json.dumps(source, separators=(',', ':')).encode('ascii'))
            and report['raw_height_range'] == [min(source), max(source)], 'Saved noise differs from the COP report')
    require(heights == samples['periodic_height'], 'Saved height field differs')
    for name, rgba in maps.items():
        assert_png(content[name + '.png'], png_scanlines(rgba, 128), name in ('basecolor', 'albedo_height'), name)


def check_binding(report, args):
    shape = args['shape']
    require(report['tool'] == BOUND and report['shape'] == shape and report['parameters'] == args['material'],
            'Combined scene request differs')
    counts = (8, 6, 24) if shape == 'box' else (20, 12, 48)
    require((report['points'], report['primitives'], report['uv']['corner_count']) == counts
            and report['uv']['degenerate_primitives'] == 0, 'Combined scene shape differs')
    require(all(report.get(k) is True for k in ('own_combined_hip_reloaded','geometry_topology_positions_uv_equal',
                'material_reference_and_parameters_equal','only_generated_texture_hashes_bound',
                'cop_native_and_auxiliary_replay','sentinel_preserved')), 'Combined scene replay incomplete')
    require(report['material_type'] == 'principledshader::2.0' and report['material_node'] == '/mat/generated_soil'
            and report['material_parameters'] == shader_values(), 'Shader settings differ')
    expected = {k: {'reference': v, 'sha256': report['files'][k + '.png']['sha256']} for k, v in references().items()}
    require(report['texture_references'] == expected, 'Texture bindings differ')


def check_content(job, tool, arguments, raw, stage_raw=None):
    """Also usable for a read-only content check on saved reports predating worker receipts."""
    require(tool in (COP, BOUND), 'Unexpected material tool')
    content = artifact_content(job, tool)
    fingerprints = {name: {'bytes': len(data), 'sha256': digest(data)} for name, data in content.items()}
    report = json.loads(raw)
    require(report['files'] == fingerprints, 'Delivered material bytes differ from report')
    if tool == BOUND:
        args = validate_binding(arguments)
        check_binding(report, args)
        settings = args['material']
        if stage_raw is not None:
            require(content['COP_STAGE_RESULT.json'] == stage_raw, 'COP stage report changed during verification')
        cop = json.loads(content['COP_STAGE_RESULT.json'])
        require(cop['files'] == {k: fingerprints[k] for k in COP_FILES}, 'COP stage artifact bytes differ')
    else:
        settings, cop = validate_material(arguments), report
    check_cop(cop, content, settings)
    return report


def verify(run, tool, arguments, pid):
    job = Path(run)
    from written_obj import worker_request_identity

    request = json.dumps(arguments, allow_nan=False)
    identity = worker_request_identity(str(job), pid, request)
    require(identity['status'] == 'match', 'Material worker input evidence differs')
    require(identity['startup_verified'], 'Material worker runtime or isolation not verified')
    raw = read_private(job, 'artifacts/RESULT.json', 32768)
    receipts = [(tool, raw)]
    stage_raw = None
    if tool == BOUND:
        stage_raw = read_private(job, 'artifacts/COP_STAGE_RESULT.json', 32768)
        receipts.append((COP, stage_raw))
    for stage, data in receipts:
        stamp = json.loads(read_private(job, 'material-result-' + stage + '.json', 1024))
        require(stamp == {'job': job.name, 'worker_pid': pid, 'tool': stage, 'report_sha256': digest(data)},
                'Material worker receipt differs')
    return check_content(job, tool, arguments, raw, stage_raw)
