"""The corrections of clothes_check: weights taken over from the body, covered body faces taken out, and the new .glb.

Only weights of the named clothes and faces of the named body meshes change; everything else in the file (positions,
normals, uvs, morphs, skeleton, animations, materials, textures) keeps its bytes: new arrays are added at the end of
the binary part and the changed primitives point to them.
Python 3 (parent).
"""
import json
import math
import struct

import clothes_check as cc
from compare_skinned import CompareRefused
from glb_io import ARRAY_BUFFER, BIN_CHUNK, ELEMENT_ARRAY_BUFFER, FLOAT, JSON_CHUNK, MAGIC, UINT, USHORT, WIDTH, _accessor, _pack

APART = .8  # difference of the weights of two neighbours (2: nothing in common) from which they are evened out
LOOSE = 4.  # how much wider changed weights fade out per metre of distance between cloth and body
CREASE_ROUNDS = 6  # evening out where neighbours of close-fitting cloth differ
LOOSE_WIDTH = .15  # loose cloth is evened out over about this part of the body height
MAX_EVENING = 400000  # vertices x rounds


class Fixer:
    def __init__(self, read, body, clothes, spec):
        self.read, self.body, self.clothes, self.spec, self.settings = read, body, clothes, spec, spec['fix']
        self.warnings, self.targets, self.kept, self.missing = [], {}, {}, {}
        followed, used = body.skeleton, {}
        for index, node in enumerate(read['nodes']):
            if 'mesh' in node:
                used[node['mesh']] = used.get(node['mesh'], 0) + 1
        self.places = cc._places(read)
        for part in [body] + clothes:
            for name in part.names:
                if used[self.places[name][1]] > 1:
                    raise CompareRefused('fix', 'mesh %s is used by several nodes, so it cannot be changed for one of them; check it without fix' % name)
        if not self.settings['weights']:
            return
        for garment in clothes:
            if garment.weights:
                self.targets[garment.index] = self._targets(garment, followed)
            else:
                self.warnings.append('%s has no skin weights (it hangs below one joint), so only the body under it can be changed' % garment.item['mesh'])

    # ---- weights ------------------------------------------------------------------------------------------------

    def _targets(self, garment, followed):
        """{vertex: ((joint, weight), ...)} of the body right under it, only with joints of the garment's own skin."""
        skin = self.read['document']['skins'][self.read['nodes'][self.places[garment.item['mesh']][0]]['skin']]
        usable = set(self.read['nodes'][n].get('name', 'node_%d' % n) for n in skin['joints'])
        self.kept[garment.index], self.missing[garment.index] = 0, set()
        change = garment.item['change_own_bones']
        blend = {}
        for v in garment.used:
            own = sum(w for j, w in garment.rows[v][1] if j not in followed)
            if garment.anchor[v] is None or (own > .05 and not change):
                self.kept[garment.index] += 1
                continue
            t, bary = garment.anchor[v]
            mixed = {}
            for corner, share in zip(self.body.surface.triangles[t], bary):
                for joint, w in self.body.rows[corner][1]:
                    joint = cc._name(joint)
                    if share * w > 0.:
                        mixed[joint] = mixed.get(joint, 0.) + share * w
            self.missing[garment.index] |= set(mixed) - usable
            mixed = dict((j, w) for j, w in mixed.items() if j in usable)
            if sum(mixed.values()) < .5:
                self.kept[garment.index] += 1
                continue
            blend[v] = _shares(mixed)
        if garment.item['rigid']:
            blend = self._pieces(garment, blend)
        else:
            blend = self._even(garment, blend)
        return dict((v, tuple(sorted(pairs.items()))) for v, pairs in blend.items())

    def _pieces(self, garment, blend):
        self.piece = getattr(self, 'piece', {})
        out = {}
        for members in _connected(garment):
            nearest = min((v for v in members if v in blend), key=lambda v: garment.gap[v], default=None)
            if nearest is None or not all(v in blend for v in members):
                continue
            for v in members:
                out[v] = blend[nearest]
                self.piece[(garment.index, v)] = members
        return out

    def _even(self, garment, blend):
        """Loose cloth lies over several limbs, and a crease has two near each other: neighbours that follow different ones
        would be torn apart."""
        weld = garment.surface.weld
        value, count = {}, {}
        for v, pairs in blend.items():
            value.setdefault(weld[v], pairs)
        loose, crease = set(weld[v] for v in blend if garment.gap[v] > self.spec['cover']), set()
        for a, b in garment.surface.edges:
            if a in value and b in value and sum(abs(value[a].get(j, 0.) - value[b].get(j, 0.)) for j in set(value[a]) | set(value[b])) > APART:
                crease.update((a, b))
        if not loose and not crease:
            return blend
        near = {}
        for a, b in garment.surface.edges:
            if a in value and b in value:
                near.setdefault(a, []).append(b)
                near.setdefault(b, []).append(a)
        width = LOOSE_WIDTH * self.spec['tall'] / max(garment.surface.edge, 1e-6)
        rounds = min(int(1.5 * width * width) + 1, MAX_EVENING // len(loose)) if loose else 0
        for k in range(max(rounds, CREASE_ROUNDS if crease else 0)):
            fresh = {}
            for v in (loose if k < rounds else set()) | (crease if k < CREASE_ROUNDS else set()):
                mixed = dict(value[v])
                for other in near.get(v, ()):
                    for j, w in value[other].items():
                        mixed[j] = mixed.get(j, 0.) + w
                fresh[v] = _shares(mixed)
            value.update(fresh)
        return dict((v, value[weld[v]]) for v in blend)

    def _spread(self, garment, need, before):
        """Each vertex's share of the body weights: what it needs, fading out around the ones in need over blend, and over
        more where the cloth hangs away from the body."""
        blend, aims = self.settings['blend'], self.targets[garment.index]
        share = dict(before)
        if garment.item['rigid']:
            for v, s in need.items():
                for m in self.piece.get((garment.index, v), ()):
                    share[m] = max(share.get(m, 0.), s)
            return share
        spots = {}
        for v, s in need.items():
            corner = garment.surface.weld[v]
            if s > spots.get(corner, (0, 0.))[1]:
                spots[corner] = (garment.rest[v], s, max(blend + LOOSE * max(0., garment.gap[v] - self.spec['cover']), 1e-6))
        cells, size = {}, max([r for _, _, r in spots.values()] or [1.])
        key = lambda p: tuple(math.floor(c / size) for c in p)
        for spot in spots.values():
            cells.setdefault(key(spot[0]), []).append(spot)
        for v in aims:
            here = garment.rest[v]
            x, y, z = key(here)
            best = share.get(v, 0.)
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for k in (-1, 0, 1):
                        for p, s, r in cells.get((x + i, y + j, z + k), ()):
                            if s > best:
                                best = max(best, s * (1. - min(1., math.dist(p, here) / r)))
            if best > 0.:
                share[v] = best
        return share

    def _apply(self, shares):
        """Give every garment vertex its weights for these shares, cut to as many as its file has room for."""
        for garment in self.clothes:
            aims, share = self.targets.get(garment.index), shares.get(garment.index, {})
            if aims is None:
                continue
            room = self._room(garment)
            garment.rows = list(garment.origin_rows)
            for v, s in share.items():
                point, pairs = garment.origin_rows[v]
                mixed = dict((j, (1. - s) * w) for j, w in pairs)
                for j, w in aims[v]:
                    mixed[j] = mixed.get(j, 0.) + s * w
                kept = sorted(((w, j) for j, w in mixed.items() if w > 1e-4), key=lambda p: (-p[0], p[1]))[:room]
                total = sum(w for w, _ in kept)
                garment.rows[v] = (point, tuple((j, w / total) for w, j in kept))
            garment.alike = {}
            for v in garment.used:
                garment.alike.setdefault((garment.surface.weld[v], garment.rows[v][1]), []).append(v)
            shown = set(v for t in garment.outer for v in garment.surface.triangles[t])
            garment.watched = [m for m in garment.alike.values() if any(v in shown for v in m)]

    def _room(self, garment):
        mesh = self.read['document']['meshes'][self.places[garment.item['mesh']][1]]
        return 4 * min(2 if 'JOINTS_1' in p['attributes'] and 'WEIGHTS_1' in p['attributes'] else 1
                       for p in mesh['primitives'] if p.get('mode', 4) == 4)

    # ---- the order of corrections --------------------------------------------------------------------------------

    def solve(self, found, was, times, late):
        """was: the rows of _scan for the file as it is.  Garments only meet the body, so each one keeps its own best round."""
        look = lambda aims=None: cc._scan(self.read, self.body, self.clothes, times, self.spec, aims)
        shares, current = {}, found
        best = [(cc._score([f]), {}, f) for f in found]
        refused = [[] for _ in found]
        if self.targets and cc._score(found)[1]:
            for _ in range(cc.ROUNDS):
                fresh = dict((g.index, self._spread(g, dict((v, s) for v, s in current[k]['need'].items() if v in self.targets.get(g.index, {})),
                                                    shares.get(g.index, {}))) for k, g in enumerate(self.clothes) if g.index in self.targets)
                if fresh == shares or late():
                    break
                shares = fresh
                self._apply(shares)
                current, rows = look(self.targets)
                for k, garment in enumerate(self.clothes):
                    score = cc._score([current[k]])
                    if score >= best[k][0]:
                        continue
                    worse = cc._worse(was, rows, garment.item['mesh'], self.spec['tolerance'])
                    if worse:
                        refused[k] = worse
                    else:
                        best[k], refused[k] = (score, shares.get(garment.index, {}), current[k]), []
                if not any(b[0][1] for b in best):
                    break
            shares = dict((g.index, b[1]) for g, b in zip(self.clothes, best) if b[1])
            self._apply(shares)
        state = [b[2] for b in best]
        if late():
            self.warnings.append('the time for corrections ran out; use fewer motions or one garment per call for a better result')
        hidden = self._hide(state, late, look)
        report = []
        for garment in self.clothes:
            changed = [s for s in shares.get(garment.index, {}).values() if s > 0.]
            row = {'mesh': garment.item['mesh'], 'changed_vertices': len(changed), 'largest_share_of_body_weights': round(max(changed, default=0.), 3),
                   'left_alone': self.kept.get(garment.index, 0)}
            if self.missing.get(garment.index):
                row['body_joints_not_in_its_skin'] = sorted(self.missing[garment.index])[:16]
            report.append(row)
        rows = {}
        for garment in self.clothes:
            for v in shares.get(garment.index, {}):
                rows.setdefault(garment.item['mesh'], {})[garment.origin[v][1]] = garment.rows[v][1]
        return {'weights': rows, 'hidden': hidden, 'report': report, 'refused': [w for k in refused for w in k]}

    def _hide(self, state, late, look):
        """{mesh: set of triangle numbers} to take out of the body."""
        mode, margin, surface = self.settings['hide'], self.settings['margin'], self.body.surface
        if mode == 'none':
            return {}
        safe = set(v for g in self.clothes for v, (_, hem) in g.covered.items() if hem >= min(margin, self.spec['cover']))
        may = set(t for t, corners in enumerate(surface.triangles) if all(v in safe for v in corners))
        chosen = set(may) if mode == 'covered' else set()
        if mode == 'touched':
            wanted = set(t for f in state for t in f['touch'])
            poking = set(v for f in state for v in f['poke'])
            wanted |= set(t for t, corners in enumerate(surface.triangles) if any(v in poking for v in corners))
            for _ in range(2):  # one ring more, so that no ragged edge stays
                wanted |= set(o for t in wanted for v in surface.triangles[t] for o in surface.around[surface.weld[v]])
            chosen = wanted & may
        out = {}
        for t in chosen:
            mesh, face = self.body.faces[surface.kept[t]]
            out.setdefault(mesh, set()).add(face)
        return out

    # ---- what else changed ---------------------------------------------------------------------------------------

    def rest_move(self):
        """How far changed weights move a vertex in the rest pose (0 when the file was bound in its rest pose)."""
        matrices = cc.rest_matrices(self.read)
        return max([math.dist(cc._place(row[0], row[1], matrices), g.rest[v]) for g in self.clothes for v, row in enumerate(g.rows)
                    if row is not g.origin_rows[v]] or [0.])

    def compare(self, before, after):
        out = []
        if self.rest_move() > self.spec['tolerance']:
            out.append('the file is not bound in its rest pose, so changed weights moved vertices at rest by up to %.4f m' % self.rest_move())
        for garment, a, b in zip(self.clothes, before, after):
            if b['stretch'][0] > 1.5 and b['stretch'][0] > 1.25 * a['stretch'][0]:
                out.append('%s now stretches up to %.2f times (before %.2f): look at it in motion, or lower the change with a smaller fix.blend'
                           % (garment.item['mesh'], b['stretch'][0], a['stretch'][0]))
            if a['stretch'][0] < 1.01 and b['stretch'][0] > 1.1 and not garment.item['rigid'] \
                    and max(garment.gap[v] for v in garment.used) <= self.spec['cover']:
                out.append('%s was hard before and bends now; if it is a hard ornament, ask with rigid true' % garment.item['mesh'])
            if self.kept.get(garment.index) and b['inside']:
                out.append('%d vertices of %s follow bones that carry no part of the body and kept their weights (change_own_bones changes them too)'
                           % (self.kept[garment.index], garment.item['mesh']))
        return out


def _shares(mixed):
    total = sum(mixed.values())
    return dict((j, w / total) for j, w in mixed.items())


def _connected(garment):
    """Lists of the vertices of each connected piece."""
    weld, up = garment.surface.weld, {}

    def root(a):
        while up.setdefault(a, a) != a:
            up[a] = up[up[a]]
            a = up[a]
        return a
    for a, b in garment.surface.edges:
        up[root(a)] = root(b)
    pieces = {}
    for v in garment.used:
        pieces.setdefault(root(weld[v]), []).append(v)
    return list(pieces.values())


# ---- the new file ----------------------------------------------------------------------------------------------

def write(data, read, changes):
    """Bytes of the .glb with new weights {mesh: {vertex: ((joint, weight), ...)}} and without the hidden faces."""
    length = struct.unpack_from('<I', data, 12)[0]
    document, places, cache = json.loads(data[20:20 + length].decode('utf-8')), cc._places(read), {}
    blob = bytearray(read['blob'])

    def add(component, kind, values, target):
        blob.extend(b'\0' * (-len(blob) % 4))
        raw = _pack(component, values)
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw), 'target': target})
        blob.extend(raw)
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': component,
                                      'count': len(values) // WIDTH[kind], 'type': kind})
        return len(document['accessors']) - 1
    values_of = lambda index: list(_accessor(read['document'], read['blob'], index, cache)[0])
    for mesh, rows in changes['weights'].items():
        node, index = places[mesh]
        skin = document['skins'][document['nodes'][node]['skin']]
        number = dict((document['nodes'][n].get('name', 'node_%d' % n), k) for k, n in reversed(list(enumerate(skin['joints']))))
        made = {}
        for p, _, first, count, _, _ in cc._primitives(read, mesh):
            attributes = document['meshes'][index]['primitives'][p]['attributes']
            mine = [v for v in rows if first <= v < first + count]
            if not mine:
                continue
            sets = [s for s in (0, 1) if 'JOINTS_%d' % s in attributes and 'WEIGHTS_%d' % s in attributes]
            key = (first,) + tuple(attributes[n % s] for s in sets for n in ('JOINTS_%d', 'WEIGHTS_%d'))
            if key not in made:
                joints = [values_of(attributes['JOINTS_%d' % s]) for s in sets]
                weights = [values_of(attributes['WEIGHTS_%d' % s]) for s in sets]
                for v in mine:
                    pairs = list(rows[v]) + [(None, 0.)] * (4 * len(sets) - len(rows[v]))
                    for n, (joint, w) in enumerate(pairs):
                        joints[n // 4][4 * (v - first) + n % 4] = 0 if joint is None else number[joint]
                        weights[n // 4][4 * (v - first) + n % 4] = w
                made[key] = [(add(USHORT, 'VEC4', j, ARRAY_BUFFER), add(FLOAT, 'VEC4', w, ARRAY_BUFFER)) for j, w in zip(joints, weights)]
            for s, (j, w) in zip(sets, made[key]):
                attributes['JOINTS_%d' % s], attributes['WEIGHTS_%d' % s] = j, w
    for mesh, faces in changes['hidden'].items():
        for p, _, _, count, start, size in cc._primitives(read, mesh):
            gone = set(f - start for f in faces if start <= f < start + size)
            if not gone:
                continue
            primitive = document['meshes'][places[mesh][1]]['primitives'][p]
            indices = values_of(primitive['indices']) if 'indices' in primitive else list(range(count))
            kept = [i for f in range(size) if f not in gone for i in indices[3 * f:3 * f + 3]] or [0, 0, 0]  # an empty list is not allowed
            primitive['indices'] = add(UINT if count > 65535 else USHORT, 'SCALAR', kept, ELEMENT_ARRAY_BUFFER)
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob))
