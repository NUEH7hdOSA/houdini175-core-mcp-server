"""clothes_fit: change the shape of clothes at rest so that they lie outside the body, also while it moves.  No Houdini.

clothes_check corrects weights and hides skin; a garment that is too tight needs another shape.  At rest and at every time
of the motions, places of the clothes (vertices, and points inside their faces) that lie less than clearance outside the
body are moved out along its surface.  The moves go back into the rest shape through the weights, run out smoothly over
blend, and take the layers of thick cloth along.  Weights, uvs, faces and all other meshes stay.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import struct
import time as clock
import uuid

import clothes_check as cc
import compare_skinned as cs
import glb_io
from compare_skinned import CompareRefused

RECORD = 'FITTED.json'
KEYS = {'skin', 'body', 'clothes', 'motions', 'joints', 'fps', 'clearance', 'blend', 'most', 'name'}
ROUNDS = 6
SECONDS = 100.          # no new round is started after this
LAYER = .008            # metres: vertices this close to each other at rest are layers of one cloth and move together
MAX_SMOOTH = 60
INNER = ((1 / 3., 1 / 3., 1 / 3.), (.5, .5, 0.), (0., .5, .5), (.5, 0., .5))


# ---- request -----------------------------------------------------------------------------------------------------------

def tool_schema():
    number = lambda low, high, default, text: {'type': 'number', 'minimum': low, 'maximum': high, 'default': default, 'description': text}
    checked = cc.tool_schema()['properties']
    clothes = json.loads(json.dumps(checked['clothes']))
    for one in clothes['items']['oneOf']:
        if 'properties' in one:
            one['properties'].pop('change_own_bones')
            one['properties'].pop('openings')
            one['properties']['rigid']['description'] = 'hard ornaments: every connected piece is moved as a whole'
    clothes['description'] = 'clothes and ornaments to move out, inner layers first'
    motions = dict(checked['motions'], minItems=0, default=[], description='also fit these motions, as in clothes_check; default only the rest shape. Take gentle ones (walk): '
                                                                            'a squat needs cloth_motion_job for a loose skirt, not a wider shape')
    return {'type': 'object', 'required': ['skin', 'body', 'clothes'], 'additionalProperties': False, 'properties': {
        'skin': checked['skin'], 'body': dict(checked['body'], description='what must stay underneath'), 'clothes': clothes, 'motions': motions, 'joints': checked['joints'],
        'fps': number(1, 60, 8, 'times per second of the motions'),
        'clearance': number(0, .05, .002, 'metres the clothes lie outside the body at least'),
        'blend': number(0, .5, .04, 'metres over which a move runs out in the cloth around it'),
        'most': number(.001, .3, .05, 'metres; no place is moved farther than this'),
        'name': {'type': 'string', 'maxLength': 64, 'default': 'clothes_fitted', 'description': 'file name without .glb'}}}


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'body', 'clothes'} <= set(args):
        raise CompareRefused('', 'clothes_fit takes skin, body, clothes and optional ' + ', '.join(sorted(KEYS - {'skin', 'body', 'clothes'})))
    given = dict((k, v) for k, v in args.items() if k in ('skin', 'body', 'clothes', 'joints'))
    motions = args.get('motions', [])
    if motions != []:
        given['motions'] = motions
    for k, item in enumerate(args['clothes'] if isinstance(args['clothes'], list) else []):
        if isinstance(item, dict) and 'change_own_bones' in item:
            raise CompareRefused('clothes[%d]' % k, 'change_own_bones belongs to clothes_check')
        if isinstance(item, dict) and 'openings' in item:
            raise CompareRefused('clothes[%d]' % k, 'openings belong to clothes_check: here every face of the garment moves along')
    spec = cc.validate(given)
    if motions == []:
        spec['motions'] = []
    spec['fps'] = cs._number(args.get('fps'), 1., 60., 8., 'fps')
    spec['clearance'] = cs._number(args.get('clearance'), 0., .05, .002, 'clearance')
    spec['blend'] = cs._number(args.get('blend'), 0., .5, .04, 'blend')
    spec['most'] = cs._number(args.get('most'), .001, .3, .05, 'most')
    name = args.get('name', 'clothes_fitted')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    spec['name'] = name
    return spec


# ---- moves -------------------------------------------------------------------------------------------------------------

def _linear(pairs, matrices):
    """The 3x3 part (rows) of the skin matrix of one vertex."""
    m = [[0.] * 3 for _ in range(3)]
    for j, w in pairs:
        s = matrices[j]
        for r in range(3):
            for c in range(3):
                m[r][c] += w * s[4 * c + r]
    return m


def _back(m, d):
    """The vector that m turns into d, or None when m is flat (a vertex pulled apart by opposite joints)."""
    cross = lambda a, b: (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
    c = [cross(m[1], m[2]), cross(m[2], m[0]), cross(m[0], m[1])]
    det = sum(a * b for a, b in zip(m[0], c[0]))
    if abs(det) <= .05 * max(sum(v * v for v in row) for row in m) ** 1.5:
        return None
    return tuple(sum(c[r][k] * d[r] for r in range(3)) / det for k in range(3))


def _size(v):
    return math.sqrt(sum(c * c for c in v))


class Cloth(object):
    """One garment: its places, joined over uv seams, and who lies next to whom."""

    def __init__(self, garment, spec):
        self.g, self.spec = garment, spec
        weld, self.members = garment.surface.weld, {}
        for v in garment.used:
            self.members.setdefault(weld[v], []).append(v)
        self.near = dict((w, set()) for w in self.members)
        for a, b in garment.surface.edges:
            self.near[a].add(b)
            self.near[b].add(a)
        self.layers = self._layers(min(LAYER, .6 * garment.surface.edge))
        self.moved = dict((w, (0., 0., 0.)) for w in self.members)      # at rest, as the file stores places
        self.pieces = None
        if garment.item['rigid']:
            from clothes_fix import _connected
            self.pieces = [sorted(set(weld[v] for v in piece)) for piece in _connected(garment)]

    def _layers(self, gap):
        cells, out = {}, {}
        for w, members in self.members.items():
            p = self.g.rest[members[0]]
            cells.setdefault(tuple(math.floor(c / gap) for c in p), []).append((w, p))
        for (x, y, z), here in cells.items():
            around = [q for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) for q in cells.get((x + a, y + b, z + c), ())]
            for w, p in here:
                close = [o for o, q in around if o != w and o not in self.near[w] and math.dist(p, q) <= gap]
                if close:
                    out[w] = close
        return out

    def place(self, matrices, moved=None):
        """Every vertex at one time, with the moves so far."""
        out, g, weld = [], self.g, self.g.surface.weld
        for v, (p, pairs) in enumerate(g.rows):
            d = self.moved.get(weld[v])
            out.append(cc._place(tuple(a + b for a, b in zip(p, d)) if d and any(d) else p, pairs, matrices))
        return out

    def wanted(self, body, matrices, cell, need, unjudged):
        """Adds to need {place: move at rest} what this time asks for."""
        g, spec, clear = self.g, self.spec, self.spec['clearance']
        posed, weld, surface = self.place(matrices), g.surface.weld, body.surface
        crossed = cc._Crossed(body, g, posed, cell)

        def out_of(p, v):
            """The move (in this pose) that takes p out of the body; v: a vertex near it."""
            got = surface.nearest(p, spec['reach'])
            if v in g.open:
                return None
            anchor = g.anchor[v]
            if anchor and g.gap[v] > spec['cover']:
                behind = cc._through(body, g, v, p, dict(spec, tolerance=max(clear, 1e-5)))
                if behind and (got and got[3] < 0 or crossed.near(p, behind)):
                    q, n = surface.point(*anchor), surface.normal(anchor[0])
                    deep = sum((a - b) * c for a, b, c in zip(q, p, n)) + clear
                    return tuple(deep * c for c in n)
            if not got or got[3] == 0 or got[3] > 0 and got[0] >= clear:
                return None
            q = surface.point(got[1], got[2])
            if anchor and g.gap[v] <= spec['cover']:
                if math.dist(surface.point(got[1], got[2], body.rest), surface.point(*anchor, positions=body.rest)) > spec['reach'] + g.gap[v]:
                    unjudged.add(weld[v])       # another limb pressed into this one
                    return None
            way = tuple(got[3] * (a - b) for a, b in zip(p, q))
            n = tuple(c / got[0] for c in way) if got[0] > 1e-7 else surface.normal(got[1])
            deep = clear - got[3] * got[0]
            return tuple(deep * c for c in n)

        def ask(v, d):
            back = _back(_linear(g.rows[v][1], matrices), d)
            w = weld[v]
            if back is not None and _size(back) > _size(need.get(w, (0., 0., 0.))):
                need[w] = back
        for w, members in self.members.items():
            v = members[0]
            d = out_of(posed[v], v)
            if d:
                ask(v, d)
        if self.pieces is None:
            for corners in g.surface.triangles:
                a, b, c = (posed[v] for v in corners)
                if max(math.dist(a, b), math.dist(b, c), math.dist(c, a)) < 2. * clear:
                    continue
                for shares in INNER:
                    p = tuple(sum(s * q[k] for s, q in zip(shares, (a, b, c))) for k in range(3))
                    d = out_of(p, corners[max(range(3), key=lambda k: shares[k])])
                    if d:
                        for s, v in zip(shares, corners):
                            if s:
                                ask(v, d)
                        break

    def move(self, need):
        """Takes the moves over, smoothly.  Returns the largest."""
        if self.pieces is not None:
            for piece in self.pieces:
                best = max((need[w] for w in piece if w in need), key=_size, default=None)
                for w in piece if best else ():
                    self._add(w, best)
            return max(map(_size, need.values()), default=0.)
        rounds = min(MAX_SMOOTH, int(2. * (self.spec['blend'] / max(self.g.surface.edge, 1e-6)) ** 2) + 1) if self.spec['blend'] else 0
        field = dict(need)
        self._together(field)
        for _ in range(rounds):
            fresh = {}
            for w in set(field) | set(o for a in field for o in self.near[a]):
                around = self.near[w]
                mean = [sum(field[o][k] for o in around if o in field) / max(len(around), 1) for k in range(3)]
                own = need.get(w)
                if own:                         # at least what it needs, in that direction
                    size = _size(own)
                    lacks = size - sum(a * b for a, b in zip(mean, own)) / size
                    if lacks > 0.:
                        mean = [a + lacks * b / size for a, b in zip(mean, own)]
                if _size(mean) > 1e-6:
                    fresh[w] = tuple(mean)
            field = fresh
            self._together(field)
        for w, d in field.items():
            self._add(w, d)
        return max(map(_size, need.values()), default=0.)

    def _together(self, field):
        for w, close in self.layers.items():
            best = max([field[o] for o in close + [w] if o in field], key=_size, default=None)
            if best:
                field[w] = best

    def _add(self, w, d):
        total = tuple(a + b for a, b in zip(self.moved[w], d))
        size = _size(total)
        self.moved[w] = tuple(c * self.spec['most'] / size for c in total) if size > self.spec['most'] else total


# ---- the new file --------------------------------------------------------------------------------------------------------

def _normals(points, triangles, weld):
    """Area normals of the joined places."""
    out = {}
    for t in triangles:
        a, b, c = (points[v] for v in t)
        n = _cross([y - x for x, y in zip(a, b)], [y - x for x, y in zip(a, c)])
        for v in t:
            row = out.setdefault(weld[v], [0., 0., 0.])
            for k in range(3):
                row[k] += n[k]
    return out


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    size = _size(v)
    return tuple(c / size for c in v) if size > 1e-20 else None


def changes(cloths):
    """{mesh: {vertex: (place, change of the normal)}} as the file stores them."""
    out = {}
    for cloth in cloths:
        g, weld = cloth.g, cloth.g.surface.weld
        old = [p for p, _ in g.rows]
        new = [tuple(a + b for a, b in zip(p, cloth.moved.get(weld[v], (0., 0., 0.)))) for v, p in enumerate(old)]
        before, after = (_normals(p, g.surface.triangles, weld) for p in (old, new))
        for v in g.used:
            d = cloth.moved[weld[v]]
            a, b = _unit(before[weld[v]]), _unit(after[weld[v]])
            turn = tuple(y - x for x, y in zip(a, b)) if a and b else (0., 0., 0.)
            if any(d) or _size(turn) > 1e-6:
                mesh, vertex = g.origin[v]
                out.setdefault(mesh, {})[vertex] = (new[v], turn)
    return out


def write(data, read, changed):
    length = struct.unpack_from('<I', data, 12)[0]
    document, blob = json.loads(data[20:20 + length].decode('utf-8')), bytearray(read['blob'])
    blob.extend(b'\0' * (-len(blob) % 4))
    builder, places, made = glb_io._Builder(), cc._places(read), {}
    base, views, start = len(document['accessors']), len(document['bufferViews']), len(blob)
    values = lambda index: list(cs._accessor(read['document'], read['blob'], index, read['cache'])[0])
    for mesh, rows in changed.items():
        index = places[mesh][1]
        for p, _, first, count, _, _ in cc._primitives(read, mesh):
            attributes = document['meshes'][index]['primitives'][p]['attributes']
            mine = [v for v in rows if first <= v < first + count]
            for name in ('POSITION', 'NORMAL'):
                if not mine or name not in attributes:
                    continue
                key = (name, attributes[name])
                if key not in made:
                    flat = values(attributes[name])
                    for v in mine:
                        at = 3 * (v - first)
                        flat[at:at + 3] = rows[v][0] if name == 'POSITION' else _unit([a + b for a, b in zip(flat[at:at + 3], rows[v][1])]) or flat[at:at + 3]
                    made[key] = base + builder.add(glb_io.FLOAT, 'VEC3', [float(c) for c in flat], glb_io.ARRAY_BUFFER, bounds=name == 'POSITION')
                attributes[name] = made[key]
    document['bufferViews'] += [dict(v, byteOffset=v['byteOffset'] + start) for v in builder.views]
    document['accessors'] += [dict(a, bufferView=a['bufferView'] + views) for a in builder.accessors]
    blob += builder.blob
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', glb_io.MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text
            + struct.pack('<II', len(blob), glb_io.BIN_CHUNK) + bytes(blob))


# ---- the tool --------------------------------------------------------------------------------------------------------------

def _look(cloths, body, poses, cell):
    """(need per garment, places left inside, places not judged, deepest) over all times."""
    needs, skipped = [{} for _ in cloths], [set() for _ in cloths]
    for matrices in poses:
        body.surface.place(body.pose(matrices), cell)
        for cloth, need, unjudged in zip(cloths, needs, skipped):
            cloth.wanted(body, matrices, cell, need, unjudged)
    return needs, skipped


def _stretch(cloth):
    """How much longer the longest-pulled edge got at rest."""
    g, weld, worst = cloth.g, cloth.g.surface.weld, 1.
    pick = dict((w, m[0]) for w, m in cloth.members.items())
    for a, b in g.surface.edges:
        p, q = g.rows[pick[a]][0], g.rows[pick[b]][0]
        after = math.dist([x + y for x, y in zip(p, cloth.moved[a])], [x + y for x, y in zip(q, cloth.moved[b])])
        worst = max(worst, after / max(math.dist(p, q), 1e-9))
    return worst


def run(args, runs, import_folder=None):
    """The clothes_fit reply (CompareRefused for a request or source refusal)."""
    spec, began = validate(args), clock.monotonic()

    def load(source, where, triangles=True):
        data, label = cs.source_bytes(source, where, runs, import_folder)
        try:
            value = cc._load(data) if triangles else cs.read_skinned(data)
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
        load.data = data
        return value, {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
    load.runs, load.folder = runs, import_folder
    read, skin = load(spec['skin'], 'skin')
    data = load.data
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    used = {}
    for node in read['nodes']:
        if 'mesh' in node:
            used[node['mesh']] = used.get(node['mesh'], 0) + 1
    body, clothes, ready = cc._model(read, spec)
    places = cc._places(read)
    for k, garment in enumerate(clothes):
        if used[places[garment.item['mesh']][1]] > 1:
            raise CompareRefused('clothes[%d]' % k, 'mesh %s is used by several nodes, so its shape cannot be changed for one of them' % garment.item['mesh'])
    times, came, _ = cc._times(read, skin, spec, load)
    cc._fits(body, clothes, times)
    poses = [cc.rest_matrices(read)] + [cc._Matrices(read, worlds) for _, _, worlds in times]
    needs = body.needs().union(*[g.needs() for g in clothes])
    missing = sorted(set(needs) - set.intersection(*[set(p.worlds) for p in poses]))
    if missing:
        raise CompareRefused('motions', 'a motion lacks joints these meshes follow: ' + ', '.join(missing[:16]))
    cloths = [Cloth(g, ready) for g in clothes]
    cell = max(1.5 * body.surface.edge, ready['reach'] / 6.)
    enough = max(.1 * spec['clearance'], 1e-5)
    first = best = None
    for _ in range(ROUNDS + 1):
        found, skipped = _look(cloths, body, poses, cell)
        left = [(sum(_size(d) for d in need.values() if _size(d) > enough), sum(_size(d) > enough for d in need.values()), max(map(_size, need.values()), default=0.)) for need in found]
        if first is None:
            first, best = left, [(l, dict(c.moved)) for l, c in zip(left, cloths)]
        for k, cloth in enumerate(cloths):
            if left[k] < best[k][0]:
                best[k] = (left[k], dict(cloth.moved))
        if not any(l[1] for l in left) or clock.monotonic() - began > SECONDS or _ == ROUNDS:
            break
        for cloth, need in zip(cloths, found):
            cloth.move(need)
    warnings, listed = [], []
    for cloth, (after, moved), before, unjudged in zip(cloths, best, first, skipped):
        cloth.moved = moved
        name, sizes = cloth.g.item['mesh'], [_size(d) for d in moved.values()]
        stretch = _stretch(cloth)
        listed.append({'mesh': name, 'places': len(moved), 'too_close_before': before[1], 'too_close_after': after[1], 'deepest_before': round(before[2], 5),
                       'deepest_after': round(after[2], 5), 'moved': sum(s > 1e-6 for s in sizes), 'largest_move': round(max(sizes), 5), 'largest_stretch_at_rest': round(stretch, 3)})
        if after[1]:
            warnings.append('%s: %d places still lie too close or inside: %s' % (name, after[1], 'they reached most (%g m)' % spec['most'] if max(sizes) > .999 * spec['most'] else
                            'more edges there, clothes_check fix (weights, hidden skin), or cloth_motion_job for a loose skirt'))
        if stretch > 1.5:
            warnings.append('%s: an edge at rest got %.2f times as long; a larger blend spreads it' % (name, stretch))
        if unjudged:
            warnings.append('%s: %d places lie where one part of the body presses into another and were left alone' % (name, len(unjudged)))
        if cloth.g.open:
            warnings.append('%s: %d vertices lie past an open edge of the body and were left alone' % (name, len(cloth.g.open)))
    reply = {'clothes': listed, 'times': len(poses), 'motions': came, 'skin': skin, 'warnings': warnings, 'started_houdini': False}
    if not any(l['too_close_after'] < l['too_close_before'] or l['deepest_after'] < l['deepest_before'] for l in listed):
        return dict(reply, written=False, reason='nothing lies too close, so nothing was changed' if not any(l['too_close_before'] for l in listed) else 'no change made it better')
    changed = changes(cloths)
    new = write(data, read, changed)
    again = cc._load(new)
    for mesh, m in again['meshes'].items():     # the written file holds the moves and nothing else
        old, want = read['meshes'][mesh], list(read['meshes'][mesh]['P'])
        for v, (p, _) in changed.get(mesh, {}).items():
            want[3 * v:3 * v + 3] = p
        if max([abs(a - b) for a, b in zip(m['P'], want)] or [0.]) > 1e-6 or m['triangles'] != old['triangles'] or m['influences'] != old['influences'] or m['UV'] != old['UV']:
            raise ValueError('the written file does not hold mesh %s as expected' % mesh)
    job, name = uuid.uuid4().hex, spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(new)
    digest = hashlib.sha256(new).hexdigest()
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(new), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    if any(read['meshes'][m]['targets'] for m in changed):
        warnings.append('morph targets keep their offsets: look at them on the changed shape')
    reply.update(written=True, job=job, file=name, sha256=digest, bytes=len(new),
                 use='clothes_check {"job", "sha256"} with the motions of the game next; its fix adjusts weights and hides skin where the shape alone is not enough')
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
