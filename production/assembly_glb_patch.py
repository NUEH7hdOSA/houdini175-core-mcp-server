"""assembly_job export.glb_patch: a copy of the source GLB with only its skin replaced (Python 2.7 and 3).

export.glb_patch: {"reference": {"file": the .glb a skinned part was made from, "sha256"}}. The worker writes
patched.glb next to the other export files. It keeps every byte of the source's binary chunk (positions, normals, all
UVs, morph targets, indices, images: every buffer view stays where it was) and every node, mesh, material and texture,
and changes only the skin: the joints list (the source joints, then one new node per bone the rig added, under its
parent), the inverse bind matrices, and the JOINTS_0 / WEIGHTS_0 accessors of the skinned primitives, which point to new
data appended after the old bytes. The new weights come from the assembled parts' boneCapture, found per GLB vertex
through the glb_mesh / glb_primitive / glb_vertex point attributes the import gives every point. After writing, the
file is read back: the old bytes and all other accessors must be unchanged and the weights must match.
"""
import copy
import hashlib
import json
import struct

from glb_io import (BIN_CHUNK, FLOAT, IDENTITY, JSON_CHUNK, MAGIC, USHORT, _Builder, _transform, four_influences,
                    inverse, multiply, read_glb)

FILE = 'patched.glb'
SKIN_ATTRIBUTES = ('JOINTS_0', 'WEIGHTS_0')
POSITION_TOLERANCE = 1e-5
JOINT_TOLERANCE = 1e-4
WEIGHT_TOLERANCE = 1e-5


def validate_glb_patch(value, parts, rig):
    from input_errors import InputError
    from assembly_fbx import _joint_axes
    if not rig:
        raise InputError('export.glb_patch', 'needs a rig')
    try:
        ref = _joint_axes(value, ['glb'])
    except InputError:
        raise InputError('export.glb_patch', 'needs {"reference": {"file": the .glb a skinned part comes from, "sha256"}}')
    if not isinstance(ref, dict):
        raise InputError('export.glb_patch', 'needs {"reference": {"file", "sha256"}}')
    ref = ref['reference']
    if not any(p.get('skin') and p['source'].get('file') == ref['file'] and p['source'].get('sha256') == ref['sha256']
               for p in parts):
        raise InputError('export.glb_patch.reference', 'needs the file and sha256 of a skinned part source')
    return {'reference': ref}


def _sha(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def vertex_weights(hou, geos, regions, region_names):
    """{(mesh, primitive, vertex): {bone id: weight}} from the parts' cooked geometry."""
    from assembly_rig import weights
    found = {}
    for label, geo in geos:
        if any(geo.findPointAttrib(n) is None for n in ('glb_mesh', 'glb_primitive', 'glb_vertex')):
            raise ValueError('export.glb_patch: part %s has no glb_mesh/glb_primitive/glb_vertex point attributes '
                             '(it must come straight from the reference GLB)' % label)
        keys = zip(geo.pointIntAttribValues('glb_mesh'), geo.pointIntAttribValues('glb_primitive'),
                   geo.pointIntAttribValues('glb_vertex'))
        pairs, _ = weights(geo, len(regions))
        for key, entry, point in zip(keys, pairs, geo.points()):
            if key in found:
                raise ValueError('export.glb_patch: GLB vertex %s appears twice in the parts' % (key,))
            found[key] = (dict((region_names[r], w) for r, w in entry), tuple(point.position()))
    return found


def _new_joints(document, read, bones, skeleton):
    """(nodes to add [(bone id, name, parent name)], joint name -> bone id) for the rig bones the source lacks."""
    names = [document['nodes'][j]['name'] for j in document['skins'][0]['joints']]
    by_name = dict((b['name'], b) for b in skeleton)
    of_bone = {}
    for name in names:
        bone = by_name.get(name)
        if bone is None or bone['id'] not in bones:
            raise ValueError('export.glb_patch: joint %s of the reference is not a bone of the rig' % name)
        of_bone[bone['id']] = name
        gap = max(abs(a - b) for a, b in zip(bones[bone['id']].worldTransform().asTuple()[12:15], read['joints'][name][12:15]))
        if gap > JOINT_TOLERANCE:
            raise ValueError('export.glb_patch: bone %s lies %.6g m from its reference joint' % (bone['id'], gap))
    added = [b for b in skeleton if b['id'] not in of_bone and b['id'] in bones]
    taken = set(n.get('name') for n in document['nodes'])
    for b in added:
        if b['name'] in taken:
            raise ValueError('export.glb_patch: added bone %s has the name of a node of the reference' % b['name'])
    return added, of_bone


def patch_glb(data, bones, skeleton, found):
    """Bytes of the patched GLB and its report. bones: {bone id: Houdini bone}; found: from vertex_weights."""
    read = read_glb(data)
    document = copy.deepcopy(read['document'])
    if not document.get('skins'):
        raise ValueError('export.glb_patch: the reference has no skin')
    json_length = struct.unpack_from('<I', data, 12)[0]
    blob = bytes(data[28 + json_length:]) if 20 + json_length < len(data) else b''
    added, of_bone = _new_joints(document, read, bones, skeleton)
    nodes, skin = document['nodes'], document['skins'][0]
    index_of = dict((n.get('name'), i) for i, n in enumerate(nodes))
    worlds = dict((of_bone[b], read['joints'][of_bone[b]]) for b in of_bone)
    for b in added:
        world = tuple(bones[b['id']].worldTransform().asTuple())
        parent = b.get('parent')
        parent_name = of_bone.get(parent) or next((a['name'] for a in added if a['id'] == parent), None)
        if parent_name is None or parent_name not in worlds:
            raise ValueError('export.glb_patch: added bone %s has no parent joint' % b['id'])
        node = _transform(multiply(inverse(worlds[parent_name]), world))
        node['name'] = b['name']
        nodes.append(node)
        index_of[b['name']] = len(nodes) - 1
        nodes[index_of[parent_name]].setdefault('children', []).append(len(nodes) - 1)
        worlds[b['name']] = world
        of_bone[b['id']] = b['name']
    joint_names = [nodes[j]['name'] for j in skin['joints']] + [b['name'] for b in added]
    joint_index = dict((bone, joint_names.index(name)) for bone, name in of_bone.items())
    builder = _Builder()
    builder.blob = bytearray(blob)
    builder.blob.extend(b'\0' * (-len(builder.blob) % 4))
    builder.views, builder.accessors = list(document.get('bufferViews', [])), list(document.get('accessors', []))
    old_views, old_accessors = len(builder.views), len(builder.accessors)
    bind = list(read['inverse_bind'][n] for n in joint_names[:len(skin['joints'])])
    bind += [inverse(worlds[b['name']]) for b in added]
    skin['joints'] = list(skin['joints']) + [index_of[b['name']] for b in added]
    skin['inverseBindMatrices'] = builder.add(FLOAT, 'MAT4', [v for m in bind for v in m])
    trimmed, written, done = 0, {}, {}
    for node in nodes:
        if 'skin' not in node or 'mesh' not in node:
            continue
        mesh = document['meshes'][node['mesh']]
        shared = read['meshes'][mesh['name']]['shared_vertices']
        for k, primitive in enumerate(mesh['primitives']):
            slot = 0 if shared else k
            key = (node['mesh'], slot)
            if key not in done:
                count = document['accessors'][primitive['attributes']['POSITION']]['count']
                position = read_values(read, mesh['name'], slot, count)
                joints, weights = [], []
                for v in range(count):
                    entry = found.get((node['mesh'], slot, v))
                    if entry is None:
                        raise ValueError('export.glb_patch: GLB vertex %d of mesh %s primitive %d is not in the parts'
                                         % (v, mesh['name'], slot))
                    if max(abs(a - b) for a, b in zip(entry[1], position[3 * v:3 * v + 3])) > POSITION_TOLERANCE:
                        raise ValueError('export.glb_patch: part points moved from the reference (mesh %s): the patch '
                                         'keeps the reference positions, so parts must not be moved' % mesh['name'])
                    j, w, cut = four_influences(entry[0], joint_index)
                    joints.extend(j)
                    weights.extend(w)
                    trimmed += 1 if cut > 0 else 0
                    written[(node['mesh'], slot, v)] = (j, w)
                done[key] = (builder.add(USHORT, 'VEC4', joints), builder.add(FLOAT, 'VEC4', weights))
            primitive['attributes']['JOINTS_0'], primitive['attributes']['WEIGHTS_0'] = done[key]
    if len(written) != len(found):
        raise ValueError('export.glb_patch: %d part points are not skinned vertices of the reference'
                         % (len(found) - len(written)))
    builder.blob.extend(b'\0' * (-len(builder.blob) % 4))
    document.update(accessors=builder.accessors, bufferViews=builder.views, buffers=[{'byteLength': len(builder.blob)}])
    text = json.dumps(document, separators=(',', ':'), sort_keys=True).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    out = struct.pack('<III', MAGIC, 2, 28 + len(text) + len(builder.blob)) + struct.pack('<II', len(text), JSON_CHUNK) \
        + text + struct.pack('<II', len(builder.blob), BIN_CHUNK) + bytes(builder.blob)
    report = {'joints': len(joint_names), 'added_joints': [b['name'] for b in added], 'vertices': len(written),
              'trimmed_vertices': trimmed, 'kept_buffer_views': old_views, 'kept_accessors': old_accessors,
              'kept_bytes': len(blob), 'kept_bytes_sha256': _sha(blob)}
    check_patch(data, out, written, report)
    return out, report


def read_values(read, mesh_name, slot, count):
    mesh = read['meshes'][mesh_name]
    start = mesh['vertex_starts'][slot]
    return mesh['POSITION'][3 * start:3 * (start + count)]


def _skin_accessors(document):
    used = set()
    for skin in document.get('skins', []):
        used.add(skin['inverseBindMatrices'])
    for mesh in document.get('meshes', []):
        for primitive in mesh['primitives']:
            used.update(primitive['attributes'][n] for n in SKIN_ATTRIBUTES if n in primitive['attributes'])
    return used


def check_patch(old, new, written, report):
    """Read the patched bytes back: old binary bytes and every non-skin part of the document unchanged, weights as written."""
    before, after = read_glb(old), read_glb(new)
    a, b = before['document'], after['document']
    length = report['kept_bytes']
    json_length = struct.unpack_from('<I', new, 12)[0]
    if _sha(new[28 + json_length:28 + json_length + length]) != report['kept_bytes_sha256']:
        raise ValueError('export.glb_patch: the kept bytes changed')
    if b['bufferViews'][:len(a.get('bufferViews', []))] != a.get('bufferViews', []):
        raise ValueError('export.glb_patch: a buffer view of the reference moved')
    skin_only = _skin_accessors(a)
    for i, acc in enumerate(a.get('accessors', [])):
        if b['accessors'][i] != acc:
            raise ValueError('export.glb_patch: accessor %d changed' % i)
    for key in set(a) | set(b):
        if key not in ('nodes', 'skins', 'meshes', 'accessors', 'bufferViews', 'buffers') and a.get(key) != b.get(key):
            raise ValueError('export.glb_patch: %s changed' % key)
    for i, node in enumerate(a['nodes']):
        if dict((k, v) for k, v in b['nodes'][i].items() if k != 'children') != dict((k, v) for k, v in node.items() if k != 'children') \
                or not set(node.get('children', [])) <= set(b['nodes'][i].get('children', [])):
            raise ValueError('export.glb_patch: node %d changed' % i)
    for m, mesh in enumerate(a.get('meshes', [])):
        for k, primitive in enumerate(mesh['primitives']):
            got = b['meshes'][m]['primitives'][k]
            if dict((x, y) for x, y in got.items() if x != 'attributes') != dict((x, y) for x, y in primitive.items() if x != 'attributes') \
                    or dict((x, y) for x, y in got['attributes'].items() if x not in SKIN_ATTRIBUTES) \
                    != dict((x, y) for x, y in primitive['attributes'].items() if x not in SKIN_ATTRIBUTES):
                raise ValueError('export.glb_patch: mesh %s primitive %d changed beyond its skin' % (mesh.get('name'), k))
        if dict((x, y) for x, y in b['meshes'][m].items() if x != 'primitives') != dict((x, y) for x, y in mesh.items() if x != 'primitives'):
            raise ValueError('export.glb_patch: mesh %s changed' % mesh.get('name'))
    worst = 0.
    for name, joint in after['joints'].items():
        product = multiply(after['inverse_bind'][name], joint)
        worst = max(worst, max(abs(x - y) for x, y in zip(product, IDENTITY)))
    if worst > JOINT_TOLERANCE:
        raise ValueError('export.glb_patch: joints are not in their bind pose (%.6g)' % worst)
    error = 0.
    for mesh_name, mesh in after['meshes'].items():
        index = mesh['mesh_index']
        starts = mesh['vertex_starts'] + [len(mesh['POSITION']) // 3]
        for slot in range(len(starts) - 1):
            for v in range(starts[slot + 1] - starts[slot]):
                if (index, slot, v) not in written:
                    continue
                j, w = written[(index, slot, v)]
                g = starts[slot] + v
                if list(mesh['JOINTS_0'][4 * g:4 * g + 4]) != list(j):
                    raise ValueError('export.glb_patch: joints of mesh %s read back differently' % mesh_name)
                error = max(error, max(abs(x - y) for x, y in zip(mesh['WEIGHTS_0'][4 * g:4 * g + 4], w)))
    if error > WEIGHT_TOLERANCE:
        raise ValueError('export.glb_patch: weights read back %.6g off' % error)
    report.update(checked=True, bind_max_error=worst, weight_max_error=error, replaced_skin_accessors=len(skin_only))


def write_patch(hou, spec, nodes, bones, regions, cook, skeleton, import_folder, path):
    """Worker: read the reference, patch it from the parts made from it, write and check path; returns the report."""
    from assembly_fbx import import_input
    ref = spec['export']['glb_patch']['reference']
    source = import_input(import_folder, ref['file']) if import_folder else None
    if source is None:
        raise ValueError('export.glb_patch: %s is not in the import folder' % ref['file'])
    with open(source, 'rb') as handle:
        data = handle.read()
    if _sha(data) != ref['sha256']:
        raise ValueError('export.glb_patch: %s does not have the requested SHA-256' % ref['file'])
    parts = [p for p in spec['parts'] if p['skin'] and p['source'].get('file') == ref['file']
             and p['source'].get('sha256') == ref['sha256']]
    geos = [(p['id'], cook(nodes[p['id']][1], 'part ' + p['id'])) for p in parts]
    found = vertex_weights(hou, geos, regions, [r[0] for r in regions])
    out, report = patch_glb(data, bones, skeleton, found)
    with open(path, 'wb') as handle:
        handle.write(out)
    with open(path, 'rb') as handle:
        if handle.read() != out:
            raise ValueError('export.glb_patch: patched.glb did not read back as written')
    report['reference'] = dict(ref)
    return report
