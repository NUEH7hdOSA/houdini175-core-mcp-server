"""cloth_motion_job, over: what is worn over the garment (a belt, its buckle) follows the cloth right under it.  No Houdini.

A belt as a collider does not work: where the body bends, belt and body meet and leave the cloth no room.  So the pieces of the named
meshes that lie on the garment everywhere take over its weights, and with them its new bones.  Python 3 (parent).
"""
import json
import struct

import clothes_check as cc
from clothes_fix import _connected, write
from compare_skinned import CompareRefused
from glb_io import BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, _accessor, _pack

NEAR = .03      # m: a piece belongs over the garment when all of it lies this close to it


def riders(read, garment_name, names):
    """{mesh: {vertex: ((joint, weight), ...)}} for the connected pieces that lie on the garment everywhere."""
    garment = cc.Part(read, [{'mesh': garment_name, 'materials': None}], 'garment')
    garment.surface.place(garment.rest, NEAR)
    out = {}
    for k, name in enumerate(names):
        part = cc.Part(read, [{'mesh': name, 'materials': None}], 'over[%d]' % k)
        for piece in _connected(part):
            found = {}
            for v in piece:
                got = garment.surface.nearest(part.rest[v], NEAR)
                if got is None:
                    break
                found[part.origin[v][1]] = _mixed(garment, got)
            else:
                out.setdefault(name, {}).update(found)
        if name not in out:
            raise CompareRefused('over[%d]' % k, 'no connected piece of mesh %s lies within %g m of the garment everywhere' % (name, NEAR))
    return out


def _mixed(garment, got):
    """The weights of the garment at a place of its surface, at most four."""
    total = {}
    for corner, share in zip(garment.surface.triangles[got[1]], got[2]):
        for joint, w in garment.rows[corner][1]:
            total[joint] = total.get(joint, 0.) + max(share, 0.) * w
    pairs = sorted(total.items(), key=lambda p: (-p[1], p[0]))[:4]
    whole = sum(w for _, w in pairs)
    return tuple((j, w / whole) for j, w in pairs if w > 0.)


def _with_joints(data, read, garment_name, names):
    """The file in which each of these meshes has a skin that also holds the joints of the garment's skin."""
    length = struct.unpack_from('<I', data, 12)[0]
    document, places, blob = json.loads(data[20:20 + length].decode('utf-8')), cc._places(read), bytearray(read['blob'])

    def binds(skin):
        return list(_accessor(read['document'], read['blob'], skin['inverseBindMatrices'], {})[0])
    source = document['skins'][document['nodes'][places[garment_name][0]]['skin']]
    given = binds(source)
    for name in names:
        node = document['nodes'][places[name][0]]
        old = document['skins'][node['skin']]
        joints, matrices = list(old['joints']), binds(old)
        for k, joint in enumerate(source['joints']):
            if joint not in joints:
                joints.append(joint)
                matrices += given[16 * k:16 * k + 16]
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(FLOAT, matrices)
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)})
        blob.extend(raw)
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': FLOAT, 'count': len(joints), 'type': 'MAT4'})
        document['skins'].append(dict(old, joints=joints, inverseBindMatrices=len(document['accessors']) - 1))
        node['skin'] = len(document['skins']) - 1
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob))


def carry(data, garment_name, names):
    """(the file in which the pieces over the garment follow it, {mesh: number of its vertices that do})"""
    read = cc._load(data)
    rows = riders(read, garment_name, names)
    data = _with_joints(data, read, garment_name, list(rows))
    return write(data, cc._load(data), {'weights': rows, 'hidden': {}}), dict((name, len(found)) for name, found in rows.items())
