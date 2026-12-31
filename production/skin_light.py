"""skin_light: what a game engine needs to show light under and through the skin of a finished .glb.  No Houdini.

For every point of the skin: how thick the body is below it and how strongly it curves, written into the file as a second uv
(TEXCOORD_1), so it moves with the bones and needs no picture.  Beside it a material for Godot 4 with the tables of skin_tables
inside.  Everything else of the file stays; it is read back and compared array by array.  Python 3 (parent), no numpy.
"""
import array
import base64
import hashlib
import json
import math
import os
import re
import statistics
import struct

import array_changes as ac
import clothes_check as cc
import compare_skinned as cs
import skin_tables as st
from compare_skinned import CompareRefused
from glb_io import BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, _pack
from mesh_edit import cross, unit

KEYS = {'skin', 'meshes', 'materials', 'tone', 'look', 'softness', 'thickness_scale', 'replace_uv2', 'name'}
MAX_PLACES = 150000
MAX_NAMES = 64
REACH = .04             # metres: no light comes through more
RAYS = 7                # in a cone of 30 degrees around the way straight in
SMOOTH = 2              # rounds the curvature is evened out
CHANNEL = 'TEXCOORD_1'
SHOWS = .008            # metres of skin that still let light through one can see
STRONG = {'natural': (1., 1.), 'anime': (4., .4)}      # softness and thickness_scale when none are given
HERE = os.path.dirname(os.path.abspath(__file__))


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    names = {'type': 'array', 'items': {'type': 'string', 'minLength': 1, 'maxLength': 128}, 'minItems': 1, 'maxItems': MAX_NAMES}
    number = lambda low, high, text: {'type': 'number', 'minimum': low, 'maximum': high, 'description': text}
    return {'type': 'object', 'required': ['skin'], 'additionalProperties': False, 'properties': {
        'skin': cc.tool_schema()['properties']['skin'],
        'meshes': dict(names, description='face, body, hands. Without meshes and materials the reply only lists what the file has'),
        'materials': dict(names, description='only faces with these materials'),
        'tone': {'type': 'string', 'enum': sorted(st.SKINS), 'default': 'light', 'description': 'How light runs under the skin. The colour stays that of the model'},
        'look': {'type': 'string', 'enum': sorted(STRONG), 'default': 'natural', 'description': 'anime: two flat tones, stronger effect. natural: smooth shading, sizes as in life'},
        'softness': number(0, 20, 'Width of the warm shadow edge. 1 as in life (a few millimetres). Default 1, anime 4'),
        'thickness_scale': number(.05, 2, 'Below 1 ears glow as if thinner. Default 1, anime .4'),
        'replace_uv2': {'type': 'boolean', 'default': False, 'description': 'Write over a second uv the skin has already (often for light maps)'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'skin_light', 'description': 'file name without .glb'}}}


def validate(args):
    if type(args) is not dict or set(args) - KEYS or 'skin' not in args:
        raise CompareRefused('', 'skin_light takes skin and optional ' + ', '.join(sorted(KEYS - {'skin'})))
    name, look = args.get('name', 'skin_light'), args.get('look', 'natural')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    if not isinstance(look, str) or look not in STRONG:
        raise CompareRefused('look', 'needs one of ' + ', '.join(sorted(STRONG)))
    tone = args.get('tone', 'light')
    if not isinstance(tone, str) or tone not in st.SKINS:
        raise CompareRefused('tone', 'needs one of ' + ', '.join(sorted(st.SKINS)))
    out = {'skin': cs._source(args['skin'], 'skin'), 'name': name, 'look': look, 'tone': tone,
           'softness': cs._number(args.get('softness'), 0, 20, STRONG[look][0], 'softness'),
           'thickness_scale': cs._number(args.get('thickness_scale'), .05, 2, STRONG[look][1], 'thickness_scale'),
           'replace_uv2': args.get('replace_uv2', False)}
    if type(out['replace_uv2']) is not bool:
        raise CompareRefused('replace_uv2', 'needs true or false')
    for key in ('meshes', 'materials'):
        rows = args.get(key)
        if rows is not None and (not isinstance(rows, list) or not 1 <= len(rows) <= MAX_NAMES or not all(isinstance(r, str) and r for r in rows)):
            raise CompareRefused(key, 'needs 1 to %d names' % MAX_NAMES)
        out[key] = rows
    return out


# ---- the body -------------------------------------------------------------------------------------------------------

class Body(object):
    """Skin faces with points at one spot joined, across seams and across the meshes that make up the skin."""

    def __init__(self, points, triangles):
        ids, self.place_of, self.P = {}, [], []
        for p in points:
            k = ids.setdefault(tuple(round(c, 6) for c in p), len(self.P))
            if k == len(self.P):
                self.P.append(p)
            self.place_of.append(k)
        at = self.place_of
        self.F = [f for f in ((at[a], at[b], at[c]) for a, b, c in triangles) if len(set(f)) == 3]
        self.faces = [cross([q - p for p, q in zip(self.P[a], self.P[b])], [q - p for p, q in zip(self.P[a], self.P[c])]) for a, b, c in self.F]
        sums = [[0., 0., 0.] for _ in self.P]
        for f, n in zip(self.F, self.faces):
            for v in f:
                sums[v] = [a + b for a, b in zip(sums[v], n)]
        self.N = [unit(n) for n in sums]

    def curvature(self):
        """Mean curvature (1/m, without sign) of every place, from the angles of the faces around it, evened out a little."""
        P, pull, area, near = self.P, [[0., 0., 0.] for _ in self.P], [0.] * len(self.P), [set() for _ in self.P]
        for f, n in zip(self.F, self.faces):
            twice = math.sqrt(sum(c * c for c in n))
            for i in range(3):
                a, b, c = f[i], f[i - 2], f[i - 1]
                near[a].update((b, c))
                area[a] += twice / 6.
                u, v = [q - p for p, q in zip(P[a], P[b])], [q - p for p, q in zip(P[a], P[c])]
                w = min(max(sum(p * q for p, q in zip(u, v)) / max(twice, 1e-18), 0.), 20.) / 2.
                for d in range(3):
                    step = w * (P[c][d] - P[b][d])
                    pull[b][d] += step
                    pull[c][d] -= step
        bend = [-sum(p * n for p, n in zip(pull[v], self.N[v])) / (2. * area[v]) if area[v] else 0. for v in range(len(P))]
        for _ in range(SMOOTH):
            bend = [(bend[v] + sum(bend[o] for o in near[v])) / (1. + len(near[v])) for v in range(len(P))]
        return [abs(b) for b in bend]

    def thickness(self, wanted):
        """{place: metres to the other side} at most REACH: the middle of several ways inwards."""
        grid, cell, floor, P = {}, self._cell(), math.floor, self.P
        for t, f in enumerate(self.F):
            box = [(floor(min(P[v][d] for v in f) / cell), floor(max(P[v][d] for v in f) / cell)) for d in range(3)]
            for x in range(box[0][0], box[0][1] + 1):
                for y in range(box[1][0], box[1][1] + 1):
                    for z in range(box[2][0], box[2][1] + 1):
                        grid.setdefault((x, y, z), []).append(t)
        self.corners = [(P[a], [q - p for p, q in zip(P[a], P[b])], [q - p for p, q in zip(P[a], P[c])]) for a, b, c in self.F]
        out = {}
        for v in wanted:
            n = self.N[v]
            if not any(n):
                out[v] = REACH
                continue
            side = unit(cross(n, (0., 1., 0.) if abs(n[1]) < .9 else (1., 0., 0.)))
            other = cross(n, side)
            found = []
            for k in range(RAYS):
                r, turn = .577 * math.sqrt(k / float(RAYS)), 2.39996 * k
                a, b = r * math.cos(turn), r * math.sin(turn)
                way = unit([-c + a * p + b * q for c, p, q in zip(n, side, other)])
                found.append(self._leaves([p - 1e-4 * c for p, c in zip(P[v], n)], way, grid, cell, v))
            out[v] = statistics.median(found)
        return out

    def _cell(self):
        step = [math.dist(self.P[a], self.P[b]) for a, b, _ in self.F]
        return max(1.5 * sum(step) / len(step), REACH / 40.)

    def _leaves(self, start, way, grid, cell, own):
        """Metres until the ray goes out through a face."""
        at = [math.floor(c / cell) for c in start]
        turn = [1 if w > 0 else -1 for w in way]
        wall = [((a + (s > 0)) * cell - c) / w if w else math.inf for a, s, c, w in zip(at, turn, start, way)]
        jump = [abs(cell / w) if w else math.inf for w in way]
        dx, dy, dz = way
        sx, sy, sz = start
        best, seen = REACH, set()
        while True:
            for t in grid.get(tuple(at), ()):
                if t in seen or own in self.F[t]:
                    continue
                seen.add(t)
                n = self.faces[t]
                det = -(dx * n[0] + dy * n[1] + dz * n[2])
                if det >= 0.:       # only faces met from inside
                    continue
                (ax, ay, az), (ux, uy, uz), (vx, vy, vz) = self.corners[t]
                ox, oy, oz = sx - ax, sy - ay, sz - az
                far = (ox * n[0] + oy * n[1] + oz * n[2]) / det
                if not 0. < far < best:
                    continue
                qx, qy, qz = oy * dz - oz * dy, oz * dx - ox * dz, ox * dy - oy * dx
                b, c = (vx * qx + vy * qy + vz * qz) / det, -(ux * qx + uy * qy + uz * qz) / det
                if b >= -1e-6 and c >= -1e-6 and b + c <= 1.000001:
                    best = far
            axis = wall.index(min(wall))
            if wall[axis] >= best:
                return best
            at[axis] += turn[axis]
            wall[axis] += jump[axis]


# ---- files ----------------------------------------------------------------------------------------------------------

def _chosen(read, spec):
    """[(mesh, primitive, first point, number of points, first triangle, number of triangles, material)] of the skin."""
    rows = [(name,) + (p, first, count, begin, size, material) for name in read['meshes'] for p, material, first, count, begin, size in cc._primitives(read, name)]
    for key, k in (('meshes', 0), ('materials', 6)):
        have = sorted(set(r[k] for r in rows if r[k] is not None))
        absent = [n for n in spec[key] or () if n not in have]
        if absent:
            raise CompareRefused(key, 'the file has no %s; it has: %s' % (', '.join(absent[:4]), ', '.join(have[:40])))
        if spec[key]:
            rows = [r for r in rows if r[k] in spec[key]]
    if not rows:
        raise CompareRefused('materials', 'no faces of these meshes have these materials')
    return rows


def _write(read, values):
    """The file with the second uv: values {(mesh index, primitive): [x, y, ...]}."""
    document, blob = json.loads(json.dumps(read['document'])), bytearray(read['blob'])
    for (mesh, p), row in sorted(values.items()):
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(FLOAT, row)
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw), 'target': 34962})
        blob.extend(raw)
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': FLOAT, 'count': len(row) // 2, 'type': 'VEC2'})
        document['meshes'][mesh]['primitives'][p]['attributes'][CHANNEL] = len(document['accessors']) - 1
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob))


def shader():
    with open(os.path.join(HERE, 'skin_light.gdshader'), encoding='utf-8') as handle:
        return handle.read().replace('HALF_THICKNESS', '%g' % st.THICKNESS_HALF)


def material(spec, tables, names):
    """skin_light.tres: shader, tables and settings in one file that Godot 4 opens as a ShaderMaterial."""
    root = lambda rows: base64.b64encode(array.array('B', [int(round(255 * math.sqrt(min(max(c, 0.), 1.)))) for rgb in rows for c in rgb]).tobytes()).decode('ascii')
    # Rows of the edge table: curvature.  Godot reads the first row as v = 0.
    pictures = [('edge', st.COSINES, st.CURVATURES, root([rgb for row in tables['edge'] for rgb in row])), ('through', st.THICKNESSES, 1, root(tables['through']))]
    quote = lambda text: '"%s"' % text.replace('\\', '\\\\').replace('"', '\\"')
    out = ['[gd_resource type="ShaderMaterial" load_steps=6 format=4]', '', '[sub_resource type="Shader" id="shader"]', 'code = ' + quote(shader()), '']
    for name, width, height, data in pictures:
        out += ['[sub_resource type="Image" id="%s_image"]' % name, 'data = {', '"data": PackedByteArray("%s"),' % data, '"format": "RGB8",', '"height": %d,' % height,
                '"mipmaps": false,', '"width": %d' % width, '}', '', '[sub_resource type="ImageTexture" id="%s"]' % name, 'image = SubResource("%s_image")' % name, '']
    out += ['[resource]', 'shader = SubResource("shader")', 'shader_parameter/edge_table = SubResource("edge")', 'shader_parameter/through_table = SubResource("through")',
            'shader_parameter/skin_albedo = Vector3(%s)' % ', '.join('%.5f' % c for c in tables['albedo'])]
    out += ['shader_parameter/%s = %r' % (key, float(spec[key])) for key in ('softness', 'thickness_scale')]
    out += ['shader_parameter/anime = %s' % str(spec['look'] == 'anime').lower(), 'metadata/skin_materials = PackedStringArray(%s)' % ', '.join(map(quote, names)), '']
    return '\n'.join(out)


def run(args, runs, import_folder=None):
    """The skin_light reply (CompareRefused for a request or file refusal)."""
    from weights_check import _save
    spec = validate(args)
    data, label = cs.source_bytes(spec['skin'], 'skin', runs, import_folder)
    try:
        read = cs.read_skinned(data, True)
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
        raise CompareRefused('skin', '%s cannot be read as a GLB: %s' % (label, error))
    rows, source = _chosen(read, spec), {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
    if not spec['meshes'] and not spec['materials']:
        return {'ok': True, 'written': False, 'skin': source, 'has': [{'mesh': r[0], 'material': r[6], 'points': r[3], 'triangles': r[5]} for r in rows[:200]],
                'started_houdini': False, 'note': 'Call again with meshes, materials or both: what of this is skin.'}
    places, document, warnings = cc._places(read), read['document'], []
    taken = sorted(set(r[0] for r in rows if CHANNEL in document['meshes'][places[r[0]][1]]['primitives'][r[1]]['attributes']))
    if taken and not spec['replace_uv2']:
        raise CompareRefused('replace_uv2', '%s has a second uv already; true writes over it' % ', '.join(taken[:8]))
    nameless = [r[0] for r in rows if not r[6]]
    points, triangles, start = [], [], {}
    for name in sorted(set(r[0] for r in rows)):
        flat = cs._skinned(read['meshes'][name], read['joints'])
        start[name] = len(points)
        points += [tuple(flat[k:k + 3]) for k in range(0, len(flat), 3)]
    for name, _, _, _, begin, size, _ in rows:
        own = read['meshes'][name]['triangles'][3 * begin:3 * (begin + size)]
        triangles += [tuple(start[name] + v for v in own[k:k + 3]) for k in range(0, len(own), 3)]
    if len(set(v for t in triangles for v in t)) > 4 * MAX_PLACES:
        raise CompareRefused('meshes', 'the skin has more than %d points' % (4 * MAX_PLACES))
    body = Body(points, triangles)
    if not body.F:
        raise CompareRefused('meshes', 'these meshes have no faces')
    used = sorted(set(v for f in body.F for v in f))
    if len(used) > MAX_PLACES:
        raise CompareRefused('meshes', 'the skin has %d places, more than %d: choose fewer meshes, or a lighter model (quad_reduce)' % (len(used), MAX_PLACES))
    bend, thick = body.curvature(), body.thickness(used)
    values, seen = {}, {}
    for name, p, first, count, _, _, _ in rows:
        key = places[name][1], p
        row = []
        for v in range(start[name] + first, start[name] + first + count):
            k = body.place_of[v]
            row += [st.coded(thick.get(k, REACH), st.THICKNESS_HALF), st.coded(bend[k], st.CURVATURE_HALF)]
        if key in values and max(map(lambda a, b: abs(a - b), values[key], row)) > 1e-4:
            raise CompareRefused('meshes', 'mesh %s is used by several nodes in different sizes, so one second uv cannot serve them' % name)
        values[key] = row
        seen.setdefault(name, []).extend(thick.get(body.place_of[v], REACH) for v in range(start[name] + first, start[name] + first + count))
    new = _write(read, values)
    old, again = ac.Contents(data), ac.Contents(new)
    wrong = [n for n in set(old.arrays) | set(again.arrays) if not re.search(r'\.%s(#\d+)?\Z' % CHANNEL, n)
             and (n not in old.arrays or n not in again.arrays or ac.difference(old.arrays[n], again.arrays[n], 0.) is not None)]
    wrong += [n for n in set(old.others) | set(again.others) if old.others.get(n) != again.others.get(n)]
    if wrong:
        raise CompareRefused('', 'not kept: the change would also reach ' + ', '.join(sorted(wrong)[:12]))
    if nameless:
        warnings.append('faces of %s have no material, so skin_light.gd cannot tell them by name: put skin_light.tres on them by hand' % ', '.join(sorted(set(nameless))[:8]))
    names = sorted(set(r[6] for r in rows if r[6]))
    shared = sorted(set(m for n in read['meshes'] for _, m, _, _, _, _ in cc._primitives(read, n) if m in names) and
                    set(n for n in read['meshes'] for p, m, _, _, _, _ in cc._primitives(read, n) if m in names and (n, p) not in set((r[0], r[1]) for r in rows)))
    if shared:
        warnings.append('%s use a material of the skin too but were not chosen; without the second uv they keep their old material' % ', '.join(shared[:8]))
    thinnest = sorted(v for row in seen.values() for v in row)[int(.005 * sum(map(len, seen.values())))]
    if thinnest * spec['thickness_scale'] > SHOWS:
        warnings.append('the thinnest skin is %.0f mm, which lets no light through that one can see; thickness_scale %.2g would let ears and fingers glow' % (1e3 * thinnest, max(.05, .5 * SHOWS / thinnest)))
    size = [max(p[d] for p in body.P) - min(p[d] for p in body.P) for d in range(3)]
    if max(size) > 5 or max(size) < .02:
        warnings.append('the skin is %.3g m large: thickness is read in metres, so a model in other units gets the wrong light' % max(size))
    solved = st.tables(st.SKINS[spec['tone']])
    reply = {'ok': True, 'written': True, 'skin': source, 'look': spec['look'], 'softness': spec['softness'], 'thickness_scale': spec['thickness_scale'],
             'meshes': [{'mesh': n, 'points': len(v), 'thinnest_mm': round(1e3 * sorted(v)[int(.005 * len(v))], 2),
                         'share_light_passes': round(sum(t * spec['thickness_scale'] < SHOWS for t in v) / float(len(v)), 4)} for n, v in sorted(seen.items())],
             'materials': names, 'warnings': warnings, 'started_houdini': False,
             'note': 'Godot 4 (tried in 4.5.1), any renderer: copy the three files into the project, add a node with skin_light.gd, choose sun, model and material (skin_light.tres). '
                     'The second uv holds thickness t/(t+2 mm) and curvature k/(k+250/m). All other arrays of the .glb are the same.'}
    with open(os.path.join(HERE, 'skin_light.gd'), 'rb') as handle:
        script = handle.read().replace(b'\r\n', b'\n')
    _save(reply, [(spec['name'] + '.glb', new), ('skin_light.tres', material(spec, solved, names).encode('utf-8')), ('skin_light.gd', script)], runs, args)
    reply['use'] = '{"job", "sha256"} of the .glb is a source for the other tools'
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('note', 'use'))
