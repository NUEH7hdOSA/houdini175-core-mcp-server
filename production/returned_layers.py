"""Bind requested UV and normal values from the returned HOM mesh to the saved OBJ."""
from __future__ import print_function
import hashlib
import json
import math
import os

from file_security import SecurityError
from obj_shape import TOLERANCE, compare_normals, compare_with_mapping
from uv_checks import UVComparisonError, compare_mapped_corners
from written_obj import (MAX_BYTES, RETURNED_MESH, decode_mesh,
                         parse_attributes, read_private)


def filename(layer):
    if layer not in ('uv', 'normals'):
        raise ValueError('Unsupported OBJ corner layer')
    return 'obj-returned-' + layer + '.json'


def record_layer(job, fingerprint, mesh_digest, layer, owner, rows):
    """Called in the bundled Python with values obtained from the standard load."""
    name = filename(layer)
    record = {'schema': 1, 'job': os.path.basename(job), 'pid': os.getpid(), 'layer': layer,
              'obj': fingerprint, 'mesh_sha256': mesh_digest, 'owner': owner, 'values': rows}
    raw = json.dumps(record, separators=(',', ':'), allow_nan=False).encode('ascii')
    if len(raw) > MAX_BYTES:
        raise ValueError('Returned OBJ corner record exceeds the limit')
    fd = os.open(os.path.join(job, name), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
    with os.fdopen(fd, 'wb') as out:
        out.write(raw)


def read_layer(job, pid, layer, obj_info, mesh_digest, faces):
    raw = read_private(job, filename(layer))
    data = json.loads(raw.decode('ascii'))
    if (not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1
            or data.get('job') != os.path.basename(job) or type(data.get('pid')) is not int
            or data['pid'] != pid or data.get('mesh_sha256') != mesh_digest or data.get('layer') != layer
            or not isinstance(data.get('obj'), dict) or type(data['obj'].get('bytes')) is not int
            or data['obj'] != obj_info or data.get('owner') not in ('vertex', 'point')):
        raise ValueError('Unbound returned OBJ layer')
    dims = (2,3) if layer == 'uv' else (3,)
    rows = data.get('values')
    if (not isinstance(rows, list) or len(rows) != len(faces)
            or any(not isinstance(row, list) or len(row) != len(face) for row,face in zip(rows,faces))
            or any(not isinstance(vec,list) or len(vec) not in dims
                   or any(type(x) not in (int,float) or not math.isfinite(x) for x in vec)
                   for row in rows for vec in row)):
        raise ValueError('Invalid returned OBJ layer values')
    return data['owner'], rows, hashlib.sha256(raw).hexdigest()


def uv_snapshot(shape, values):
    points, faces = shape
    return [[(points[i], uv) for i,uv in zip(face,row)] for face,row in zip(faces,values)]


def compare_layer(layer, table, saved, returned, mapping, owner, rows):
    if table is None:
        raise ValueError('Unavailable saved OBJ layer')
    coords, refs = table
    if any(i is None for face in refs for i in face):
        return {'status': 'missing_file_references'}
    if owner == 'point':
        by_point = {}
        for face, face_values in zip(returned[1], rows):
            for point_index, value in zip(face, face_values):
                if by_point.setdefault(point_index, value) != value:
                    return {'status': 'inconsistent_point_values', 'point_index': point_index}
    file_rows = [[coords[i] for i in face] for face in refs]
    if layer == 'normals':
        return compare_normals(('obj_corner',file_rows), (owner,rows), saved[1],returned[1],mapping)
    try:
        result = compare_mapped_corners(uv_snapshot(saved,file_rows), uv_snapshot(returned,rows),
                                        saved[1],returned[1],mapping)
    except UVComparisonError as exc:
        return {'status': exc.checkpoint}
    return dict(result,status='match')


def replay_layers(job, pid, mesh_replay, requested):
    """Parent only, after the supervisor confirms the worker and descendants have exited."""
    if mesh_replay.get('status') != 'matched':
        raise ValueError('Returned mesh was not corroborated')
    raw = read_private(job,os.path.join('artifacts','geometry.obj'))
    obj_info = {'bytes':len(raw), 'sha256':hashlib.sha256(raw).hexdigest()}
    mesh = read_private(job,RETURNED_MESH)
    digest = hashlib.sha256(mesh).hexdigest()
    if obj_info['sha256'] != mesh_replay['obj_sha256'] or digest != mesh_replay['receipt_sha256']:
        raise ValueError('Returned mesh or OBJ changed during layer verification')
    returned = decode_mesh(json.loads(mesh.decode('ascii'))['shape'],1000000. + TOLERANCE)
    saved, uv, normals = parse_attributes(raw,'uv' in requested,'normals' in requested,layer_limit=None)
    _, mapping = compare_with_mapping(saved,returned)
    tables = {'uv':uv,'normals':normals}
    result = {}
    for layer in requested:
        try:
            owner, rows, sha = read_layer(job,pid,layer,obj_info,digest,returned[1])
            measured = compare_layer(layer,tables[layer],saved,returned,mapping,owner,rows)
            result[layer] = dict(measured, returned_owner=owner, receipt_sha256=sha)
        except FileNotFoundError:
            result[layer] = {'status':'missing_record'}
        except (OSError, SecurityError, ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError):
            result[layer] = {'status':'unverified'}
    return result
