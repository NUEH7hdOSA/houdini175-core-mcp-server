"""Write chains of new joints, the weights of the meshes that follow them, and motions as animations into a skinned .glb.  No Houdini.

Shared by cloth_motion (columns of bones around a skirt) and cord_motion (cords, ribbons, braids).  Everything else in the file
stays as it is: other meshes, materials, pictures, morphs and earlier animations.  Python 3 (parent), no numpy.
"""
import json
import re
import struct

import clothes_check as cc
from glb_io import ARRAY_BUFFER, BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, USHORT, WIDTH, _pack, decompose, inverse, multiply


def written(read, chains, rows, skin_name, motions):
    """(bytes, [animation names])
    chains: [{'parent': joint, 'names': [new joint], 'rests': [its matrix at rest]}], each joint below the one before
    rows: {mesh: ([joint, in the order of its skin], {vertex: [(number in that list, weight)], at most 4})} for every vertex of the mesh
    motions: [{'name', 'samples': [(label, time, {joint: world})], 'placed': {joint: [world at each sample]}}]; placed: new joints, and joints of the file
    that move differently from the samples"""
    document, blob = json.loads(json.dumps(read['document'])), bytearray(read['blob'])
    used = set(node.get('name') for node in document['nodes'])

    def add(component, kind, values, target=None, **more):
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(component, values)
        view = {'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)}
        if target:
            view['target'] = target
        document['bufferViews'].append(view)
        blob.extend(raw)
        document['accessors'].append(dict({'bufferView': len(document['bufferViews']) - 1, 'componentType': component, 'count': len(values) // WIDTH[kind], 'type': kind}, **more))
        return len(document['accessors']) - 1
    node_of = dict((name, joint['node']) for name, joint in read['joints'].items())
    bind_of = dict((name, joint['inverse_bind']) for name, joint in read['joints'].items())
    above_of = {}                                                   # new joint -> the joint above it
    for chain in chains:
        above, above_world = chain['parent'], read['joints'][chain['parent']]['world']
        for name, rest in zip(chain['names'], chain['rests']):
            if name in used:
                raise ValueError('the file already has a node %s: choose another prefix' % name)
            used.add(name)
            local = decompose(multiply(inverse(above_world), rest), 1e-4)
            if local is None:
                raise ValueError('the parent joint is scaled unevenly')
            document['nodes'].append(dict(local, name=name))
            node_of[name], bind_of[name], above_of[name] = len(document['nodes']) - 1, inverse(rest), above
            document['nodes'][node_of[above]].setdefault('children', []).append(node_of[name])
            above, above_world = name, rest
    for number, (name, (joints, weights)) in enumerate(rows.items()):
        node, mesh = cc._places(read)[name]
        binds = [v for joint in joints for v in bind_of[joint]]
        document['skins'].append({'joints': [node_of[j] for j in joints], 'inverseBindMatrices': add(FLOAT, 'MAT4', binds),
                                  'name': skin_name + ('_%d' % (number + 1) if number else '')})
        document['nodes'][node]['skin'] = len(document['skins']) - 1
        if sum(n.get('mesh') == mesh for n in document['nodes']) > 1:
            document['meshes'].append(json.loads(json.dumps(document['meshes'][mesh])))
            document['nodes'][node]['mesh'] = mesh = len(document['meshes']) - 1
        made = {}
        for p, _, first, count, _, _ in cc._primitives(read, name):
            attributes = document['meshes'][mesh]['primitives'][p]['attributes']
            for extra in [a for a in attributes if re.match(r'(JOINTS|WEIGHTS)_\d+$', a)]:
                del attributes[extra]
            if first not in made:
                numbers, shares = [], []
                for v in range(first, first + count):
                    row = list(weights[v]) + [(0, 0.)] * (4 - len(weights[v]))
                    numbers += [k if w else 0 for k, w in row]
                    shares += [w for _, w in row]
                made[first] = add(USHORT, 'VEC4', numbers, ARRAY_BUFFER), add(FLOAT, 'VEC4', shares, ARRAY_BUFFER)
            attributes['JOINTS_0'], attributes['WEIGHTS_0'] = made[first]
    names, taken = [], set(a.get('name') for a in document.get('animations', []))
    by_node = dict((j['node'], name) for name, j in read['joints'].items())
    for motion in motions:
        samples, placed = motion['samples'], motion['placed']
        start = samples[0][1]
        clock = add(FLOAT, 'SCALAR', [t - start for _, t, _ in samples], min=[0.], max=[samples[-1][1] - start])
        animation = {'name': motion['name'], 'samplers': [], 'channels': []}
        while animation['name'] in taken:
            animation['name'] += '_2'
        taken.add(animation['name'])

        def channels(target, locals_):
            parts, before = [decompose(m, 1e-3) for m in locals_], None
            if None in parts:
                raise ValueError('a joint of the motion is sheared, which an animation cannot hold')
            turns = []
            for part in parts:
                turn = part['rotation']
                if before and sum(a * b for a, b in zip(turn, before)) < 0:
                    turn = [-v for v in turn]
                turns += turn
                before = turn
            for path, kind, values in (('translation', 'VEC3', [v for part in parts for v in part['translation']]), ('rotation', 'VEC4', turns)):
                animation['samplers'].append({'input': clock, 'output': add(FLOAT, kind, [float(v) for v in values]), 'interpolation': 'LINEAR'})
                animation['channels'].append({'sampler': len(animation['samplers']) - 1, 'target': {'node': target, 'path': path}})

        def world(name, n):
            return placed[name][n] if name in placed else samples[n][2][name]
        for name, joint in read['joints'].items():
            if name not in samples[0][2] and name not in placed:
                continue
            above = read['parents'].get(joint['node'])
            still = read['worlds'][above] if above is not None else None
            if above in by_node and (by_node[above] in placed or by_node[above] in samples[0][2]):
                locals_ = [multiply(inverse(world(by_node[above], n)), world(name, n)) for n in range(len(samples))]
            else:
                locals_ = [multiply(inverse(still), world(name, n)) if still else world(name, n) for n in range(len(samples))]
            channels(joint['node'], locals_)
        for name, above in above_of.items():
            channels(node_of[name], [multiply(inverse(world(above, n)), world(name, n)) for n in range(len(samples))])
        document.setdefault('animations', []).append(animation)
        names.append(animation['name'])
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob)), names
