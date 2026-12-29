"""character_swap: put new meshes into a finished, skinned .glb and keep its bones, animations and every other mesh.

A new head, other hair or a garment with another uv takes the place of the old mesh, moves with one bone or takes the
weights of the mesh it replaces.  What no mesh uses any more (vertices, textures, materials) leaves the file.  The file is
read back and compared with the old one.  No Houdini, no job budget, no numpy.  Python 3 (parent).
"""
import hashlib
import json
import math
import os
import struct
import uuid

import body_weights as bw
import character_rig as cr
import compare_skinned as cs
import glb_io
import picture_views as pv
from compare_skinned import CompareRefused

RECORD = 'SWAPPED.json'
KEYS = {'model', 'parts', 'remove', 'name'}
PART = {'name', 'file', 'job', 'sha256', 'meshes', 'bone', 'like', 'material'}
LOST = ('KHR_draco_mesh_compression', 'EXT_meshopt_compression', 'KHR_mesh_quantization')


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'model' not in args or not (args.get('parts') or args.get('remove')):
        raise CompareRefused('', 'character_swap takes model and parts or remove; optional name')
    spec = {'model': pv.source(args['model'], 'model', cr.GLB, '.glb'), 'parts': [], 'remove': args.get('remove', []), 'name': args.get('name', 'character')}
    if not isinstance(spec['name'], str) or not cr.NAME.match(spec['name']):
        raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    if not isinstance(spec['remove'], list) or any(not isinstance(n, str) for n in spec['remove']) or len(set(spec['remove'])) != len(spec['remove']):
        raise CompareRefused('remove', 'needs a list of mesh names, each once')
    parts, taken = args.get('parts', []), set(spec['remove'])
    if not isinstance(parts, list) or len(parts) > cr.MAX_PARTS:
        raise CompareRefused('parts', 'needs up to %d parts' % cr.MAX_PARTS)
    for n, item in enumerate(parts):
        where = 'parts[%d]' % n
        if not isinstance(item, dict) or set(item) - PART or not {'name', 'sha256'} <= set(item):
            raise CompareRefused(where, 'takes name, file or job and sha256; optional meshes, bone or like, material')
        if not isinstance(item['name'], str) or not 1 <= len(item['name']) <= 128 or item['name'] in taken:
            raise CompareRefused(where + '.name', 'needs the name of the mesh it replaces or a new one, each once')
        taken.add(item['name'])
        if 'bone' in item and 'like' in item or any(not isinstance(item.get(k, ''), str) for k in ('bone', 'like')):
            raise CompareRefused(where, 'takes bone (moves with this joint) or like (weights of this mesh of model), not both')
        spec['parts'].append({
            'name': item['name'], 'source': pv.source(dict((k, item[k]) for k in ('file', 'job', 'sha256') if k in item), where, cr.GLB, '.glb'),
            'meshes': pv.model_request({'job': '0' * 32, 'sha256': '0' * 64, 'meshes': item['meshes']})['meshes'] if 'meshes' in item else None,
            'bone': item.get('bone'), 'like': item.get('like'), 'material': cr._material(item['material'], where + '.material') if 'material' in item else None})
    return spec


def tool_schema():
    part = cr.tool_schema()['properties']['parts']['items']['properties']
    source = {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'properties': dict((k, part[k]) for k in ('file', 'job', 'sha256'))}
    mesh = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    return {'type': 'object', 'required': ['model'], 'additionalProperties': False, 'properties': {
        'model': dict(source, description='the finished skinned .glb: an earlier job (character_rig, cloth_motion_job, assembly_job ...) or a file of the import folder'),
        'parts': {'type': 'array', 'maxItems': cr.MAX_PARTS, 'description': 'new meshes, standing where they are worn on model at rest (metres)', 'items': {
            'type': 'object', 'required': ['name', 'sha256'], 'additionalProperties': False, 'properties': {
                'name': dict(mesh, description='a mesh of model: it is replaced; any other name: added'), 'file': part['file'], 'job': part['job'], 'sha256': part['sha256'],
                'meshes': part['meshes'], 'material': part['material'],
                'bone': dict(mesh, description='moves with this joint of model (a head, hair, a buckle); the plain names of character_rig (head, hand_l) work too'),
                'like': dict(mesh, description='takes the weights of the nearest place of this mesh of model; default without bone: the mesh it replaces')}}},
        'remove': {'type': 'array', 'items': mesh, 'maxItems': 64, 'description': 'meshes to take out'},
        'name': {'type': 'string', 'pattern': cr.NAME.pattern.replace(r'\Z', '$'), 'default': 'character', 'description': 'file name without .glb'}}}


# ---- weights --------------------------------------------------------------------------------------------------------

def _joint(name, read, where):
    names = list(read['joints'])
    for test in (lambda n: n == name, lambda n: n.split(':')[-1] == name,
                 lambda n: name in cr.bj.JOINTS and n in [cr.named(name, naming) for naming in cr.NAMING],
                 lambda n: n.lower().split(':')[-1] == name.lower()):
        found = [n for n in names if test(n)]
        if len(found) == 1:
            return found[0]
    raise CompareRefused(where, 'model has no single joint %s; it has %s' % (name, ', '.join(names[:80])))


def _weights_like(points, mesh, joints):
    """The influences at the nearest place of a mesh at rest, and the farthest such place."""
    from surface_query import Surface
    flat, index = cs._skinned(mesh, joints), mesh['triangles']
    places = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
    faces = [t for t in zip(index[::3], index[1::3], index[2::3]) if len(set(places[v] for v in t)) == 3]
    surface = Surface(places, faces)
    size = max(max(p[k] for p in places + points) - min(p[k] for p in places + points) for k in range(3))
    surface.place(places, max(size / 40., 1e-6))
    out, far, face = [], 0., None
    for p in points:
        distance, face, bary, _ = surface.nearest(p, 2 * size, face)
        row = {}
        for v, share in zip(surface.triangles[face], bary):
            for joint, weight in mesh['influences'][v].items():
                row[joint] = row.get(joint, 0.) + share * weight
        out.append(bw.trimmed(row))
        far = max(far, distance)
    return out, far


def _to_bind(points, normals, weights, joints):
    """Places and normals as the file stores them, so that the skin at rest puts them where they were given."""
    known, P, N = {}, [], []
    for k, (p, row) in enumerate(zip(points, weights)):
        n = normals[3 * k:3 * k + 3]
        key = tuple(sorted(row.items()))
        if key not in known:
            m = [0.] * 16
            for joint, weight in key:
                m = [a + weight * b for a, b in zip(m, glb_io.multiply(joints[joint]['world'], joints[joint]['inverse_bind']))]
            same = max(abs(a - b) for a, b in zip(m, glb_io.IDENTITY)) < 1e-6
            known[key] = None if same else glb_io.inverse(m)
        if known[key] is not None:
            p, n = cs._apply(known[key], p), cr._turned(known[key], n)
        P += [float(v) for v in p]
        N += n
    return P, N


# ---- the document ---------------------------------------------------------------------------------------------------

def _slots(item):
    """All texture slots of a material, those of extensions too."""
    if isinstance(item, dict):
        for key, value in item.items():
            if key.endswith('Texture') and isinstance(value, dict) and 'index' in value:
                yield value
            else:
                yield from _slots(value)


def packed(document, blob, builder):
    """GLB bytes with only what the scene still uses; new accessors and views lie behind the old ones."""
    offset = len(blob) + (-len(blob) % 4)
    views = document.get('bufferViews', []) + [dict(v, byteOffset=v['byteOffset'] + offset) for v in builder.views]
    accessors, raw = document.get('accessors', []), bytes(blob) + b'\0' * (offset - len(blob)) + bytes(builder.blob)

    def kept(key, used):
        """Keeps the used items of a list; the new number of each."""
        used = sorted(set(used))
        document[key] = [document[key][k] for k in used]
        if not used:
            del document[key]
        return dict((old, new) for new, old in enumerate(used))
    now = kept('meshes', [n['mesh'] for n in document['nodes'] if 'mesh' in n]) if document.get('meshes') else {}
    for node in document['nodes']:
        if 'mesh' in node:
            node['mesh'] = now[node['mesh']]
    primitives = [p for m in document.get('meshes', []) for p in m['primitives']]
    variants = [v for p in primitives for v in p.get('extensions', {}).get('KHR_materials_variants', {}).get('mappings', [])]
    users = [p for p in primitives if 'material' in p] + variants
    if document.get('materials'):
        now = kept('materials', [u['material'] for u in users])
        for u in users:
            u['material'] = now[u['material']]
    slots = [s for m in document.get('materials', []) for s in _slots(m)]
    if document.get('textures'):
        now = kept('textures', [s['index'] for s in slots])
        for s in slots:
            s['index'] = now[s['index']]
    if document.get('images'):
        sources = [holder for t in document.get('textures', []) for holder in [t] + list(t.get('extensions', {}).values()) if 'source' in holder]
        now = kept('images', [h['source'] for h in sources])
        for h in sources:
            h['source'] = now[h['source']]
    # accessors
    places = [(p, 'indices') for p in primitives if 'indices' in p] + [(s, 'inverseBindMatrices') for s in document.get('skins', []) if 'inverseBindMatrices' in s]
    shared = {}
    for group in [p['attributes'] for p in primitives] + [t for p in primitives for t in p.get('targets', [])]:
        if id(group) not in shared:
            shared[id(group)] = group
            places += [(group, key) for key in group]
    places += [(s, key) for a in document.get('animations', []) for s in a['samplers'] for key in ('input', 'output')]
    order = sorted(set(holder[key] for holder, key in places))
    now = dict((old, new) for new, old in enumerate(order))
    for holder, key in places:
        holder[key] = now[holder[key]]
    document['accessors'] = [json.loads(json.dumps(accessors[k])) for k in order]
    # views, each once, and their bytes
    holders = [h for a in document['accessors'] for h in [a] + [a.get('sparse', {}).get(k, {}) for k in ('indices', 'values')] if 'bufferView' in h]
    holders += [i for i in document.get('images', []) if 'bufferView' in i]
    order, out, fresh = sorted(set(h['bufferView'] for h in holders)), bytearray(), []
    for k in order:
        view = views[k]
        first = view.get('byteOffset', 0)
        out += b'\0' * (-len(out) % 4)
        fresh.append(dict(view, buffer=0, byteOffset=len(out)))
        out += raw[first:first + view['byteLength']]
    now = dict((old, new) for new, old in enumerate(order))
    for h in holders:
        h['bufferView'] = now[h['bufferView']]
    out += b'\0' * (-len(out) % 4)
    document.update(bufferViews=fresh, buffers=[{'byteLength': len(out)}])
    text = json.dumps(document, separators=(',', ':'), sort_keys=True).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return struct.pack('<III', glb_io.MAGIC, 2, 28 + len(text) + len(out)) + struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text \
        + struct.pack('<II', len(out), glb_io.BIN_CHUNK) + bytes(out)


def _motions(read):
    document, cache = read['document'], {}
    out = []
    for a in document.get('animations', []):
        for c in a['channels']:
            s = a['samplers'][c['sampler']]
            out.append((a.get('name'), c['target'].get('node'), c['target']['path'], s.get('interpolation', 'LINEAR'),
                        glb_io._accessor(document, read['blob'], s['input'], cache)[0], glb_io._accessor(document, read['blob'], s['output'], cache)[0]))
    return out


# ---- tool -----------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The character_swap reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    spec, warnings, images = validate(args), [], cr.Images()
    source, label = _file_bytes(spec['model'], 'model', runs, import_folder)
    try:
        read = cs.read_skinned(source, triangles=True)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise CompareRefused('model', '%s cannot be read as a GLB: %s' % (label, str(error)[:200]))
    old = json.loads(json.dumps(read['document']))         # stays as it was
    document, joints, meshes = read['document'], read['joints'], read['meshes']
    if not document.get('skins') or not joints:
        raise CompareRefused('model', '%s has no skin: character_rig joins parts and gives them bones' % label)
    if set(LOST) & set(document.get('extensionsUsed', [])) or len(document.get('buffers', [])) != 1:
        raise CompareRefused('model', 'is compressed or has more than one buffer: export it as a plain .glb')
    holder = {}                                            # the node of each mesh, by the names read_skinned gives
    for name, k in zip(meshes, [k for k, n in enumerate(document['nodes']) if 'mesh' in n]):
        holder[name] = k
    for name in spec['remove']:
        if name not in meshes:
            raise CompareRefused('remove', 'model has no mesh %s; it has %s' % (name, ', '.join(meshes)))
    builder, base, listed, expected = glb_io._Builder(), len(document.get('accessors', [])), [], {}
    first_material, materials, gone = len(document.get('materials', [])), [], [holder[n] for n in spec['remove']]
    total = sum(len(m['P']) // 3 for n, m in meshes.items() if n not in spec['remove'] and n not in [p['name'] for p in spec['parts']])
    for n, part in enumerate(spec['parts']):
        where = 'parts[%d]' % n
        got, notes = cr._read_part(part, where, images, runs, import_folder)
        warnings += notes
        P, total = got['points'], total + len(got['points'])
        if total > cr.MAX_VERTICES:
            raise CompareRefused(where, 'more than %d vertices in all: reduce them first (quad_reduce)' % cr.MAX_VERTICES)
        entry = {'name': part['name'], 'replaces': part['name'] in meshes, 'source': got['label'], 'vertices': len(P), 'triangles': sum(len(g) for g in got['groups'].values()) // 3}
        if part['bone'] is not None:
            entry['bone'] = _joint(part['bone'], read, where + '.bone')
            weights, skin = [{entry['bone']: 1.}] * len(P), None
        else:
            like = part['like'] if part['like'] is not None else part['name']
            if like not in meshes or not meshes[like]['skinned']:
                raise CompareRefused(where + ('.like' if part['like'] is not None else ''), 'needs bone, or like with a skinned mesh of model: ' + ', '.join(k for k, m in meshes.items() if m['skinned']))
            weights, far = _weights_like(P, meshes[like], joints)
            entry.update(like=like, farthest_from_it=round(far, 4))
            skin = document['nodes'][holder[like]]['skin']
        used = set(j for row in weights for j in row)
        names = [[document['nodes'][k].get('name', 'node_%d' % k) for k in s['joints']] for s in document['skins']]
        skin = next((k for k in ([skin] if skin is not None else range(len(names))) if used <= set(names[k])), None)
        if skin is None:
            raise CompareRefused(where, 'its joints belong to different skins of model')
        J, W = [], []
        for row in weights:
            pairs = sorted(row.items(), key=lambda item: -item[1])[:4]
            J += [names[skin].index(j) for j, _ in pairs] + [0] * (4 - len(pairs))
            W += [float(s) for _, s in pairs] + [0.] * (4 - len(pairs))
        stored, normals = _to_bind(P, got['normals'], weights, joints)
        put = lambda *a, **k: base + builder.add(*a, **k)
        attributes = {'POSITION': put(glb_io.FLOAT, 'VEC3', stored, glb_io.ARRAY_BUFFER, bounds=True), 'NORMAL': put(glb_io.FLOAT, 'VEC3', normals, glb_io.ARRAY_BUFFER),
                      'JOINTS_0': put(glb_io.UBYTE if len(names[skin]) < 256 else glb_io.USHORT, 'VEC4', J, glb_io.ARRAY_BUFFER), 'WEIGHTS_0': put(glb_io.FLOAT, 'VEC4', W, glb_io.ARRAY_BUFFER)}
        if got['has_uv']:
            attributes['TEXCOORD_0'] = put(glb_io.FLOAT, 'VEC2', got['uvs'], glb_io.ARRAY_BUFFER)
        if got['colours']:
            attributes['COLOR_0'] = put(glb_io.FLOAT, 'VEC4', got['colours'], glb_io.ARRAY_BUFFER)
        if got['targets']:
            warnings.append('%s: its morph targets were left out' % part['name'])
        primitives = []
        for key, group in got['groups'].items():
            primitives.append({'attributes': attributes, 'mode': 4, 'material': first_material + len(materials),
                               'indices': put(glb_io.USHORT if len(P) <= 65535 else glb_io.UINT, 'SCALAR', group, glb_io.ELEMENT_ARRAY_BUFFER)})
            materials.append(got['materials'][key])
        document['meshes'].append({'name': part['name'], 'primitives': primitives})
        fresh = {'name': part['name'], 'mesh': len(document['meshes']) - 1, 'skin': skin}
        spot = holder.get(part['name'])
        if spot is not None and meshes[part['name']]['targets']:
            warnings.append('%s: the morph targets of the old mesh are gone' % part['name'])
        if spot is not None and meshes[part['name']]['skinned']:
            node = document['nodes'][spot]
            node.pop('weights', None)
            node.update(mesh=fresh['mesh'], skin=skin)
        else:
            if spot is not None:
                gone.append(spot)
            document['nodes'].append(fresh)
            scenes = document.setdefault('scenes', [{'nodes': []}])
            scenes[document.get('scene', 0)].setdefault('nodes', []).append(len(document['nodes']) - 1)
        expected[part['name']] = [float(v) for p in P for v in p]
        listed.append(entry)
    for k in gone:                      # the node stays, since bones or other parts may hang from it
        for key in ('mesh', 'skin', 'weights'):
            document['nodes'][k].pop(key, None)
    if not any('mesh' in n for n in document['nodes']):
        raise CompareRefused('remove', 'no mesh would be left')
    if images.items or materials:
        first_image, first_texture = len(document.get('images', [])), len(document.get('textures', []))
        for item in images.items:
            jpeg = bytes(item['data'][:3]) == glb_io.JPEG_SIGNATURE
            builder.blob.extend(b'\0' * (-len(builder.blob) % 4))
            builder.views.append({'buffer': 0, 'byteOffset': len(builder.blob), 'byteLength': len(item['data'])})
            builder.blob.extend(item['data'])
            document.setdefault('images', []).append({'name': item['name'], 'mimeType': 'image/jpeg' if jpeg else 'image/png', 'bufferView': len(old.get('bufferViews', [])) + len(builder.views) - 1})
            document.setdefault('textures', []).append({'source': len(document['images']) - 1})
        document.setdefault('materials', []).extend(glb_io._material(m, dict((k, first_texture + k) for k in range(len(images.items)))) for m in materials)
    document.setdefault('accessors', []).extend(dict(a, bufferView=a['bufferView'] + len(old.get('bufferViews', []))) for a in builder.accessors)
    # animations of morphs that are gone
    lost = set(k for k in range(len(document['nodes'])) if 'mesh' not in document['nodes'][k] or document['nodes'][k]['mesh'] >= len(old['meshes']))
    for a in document.get('animations', []):
        channels = [c for c in a['channels'] if not (c['target']['path'] == 'weights' and c['target'].get('node') in lost)]
        if len(channels) != len(a['channels']):
            used = sorted(set(c['sampler'] for c in channels))
            a['samplers'] = [a['samplers'][k] for k in used]
            a['channels'] = [dict(c, sampler=used.index(c['sampler'])) for c in channels]
    document['animations'] = [a for a in document.get('animations', []) if a['channels']]
    if not document['animations']:
        del document['animations']
    data = packed(document, read['blob'], builder)
    if len(data) > cs.MAX_BYTES:
        raise CompareRefused('parts', 'the file would be larger than %d bytes' % cs.MAX_BYTES)
    moved, kept = _read_back(data, dict(read, document=old), expected, spec, lost)
    job, digest, name = uuid.uuid4().hex, hashlib.sha256(data).hexdigest(), spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(data)
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(data), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    reply = {'job': job, 'file': name, 'sha256': digest, 'bytes': len(data), 'bytes_before': len(source), 'parts': listed, 'removed': spec['remove'], 'kept': kept,
             'animations': [a.get('name') for a in document.get('animations', [])], 'joints': len(joints), 'largest_move_at_rest': round(moved, 7), 'warnings': warnings,
             'started_houdini': False, 'use': '{"job", "sha256"} is a source for clothes_check, motion_check, picture_compare, review_open, compare_skinned and character_swap'}
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply


def _read_back(data, old, expected, spec, lost):
    """(largest move of a new vertex at rest, names of the untouched meshes); ValueError when anything else changed."""
    read, worst = cs.read_skinned(data, triangles=True), 0.
    for name, places in expected.items():
        flat = cs._skinned(read['meshes'][name], read['joints'])
        if len(flat) != len(places):
            raise ValueError('the written file does not hold the expected vertices of ' + name)
        worst = max([worst] + [abs(a - b) for a, b in zip(flat, places)])
    if worst > 1e-4:
        raise ValueError('the written file moves vertices at rest')
    kept = [n for n in old['meshes'] if n not in expected and n not in spec['remove']]
    if set(read['meshes']) != set(kept) | set(expected) or any(read['meshes'][n] != old['meshes'][n] for n in kept) or read['joints'] != old['joints']:
        raise ValueError('the written file changed something else')
    if _motions(read) != [m for m in _motions(old) if not (m[2] == 'weights' and m[1] in lost)]:
        raise ValueError('the written file changed an animation')
    return worst, kept
