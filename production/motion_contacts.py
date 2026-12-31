"""motion_contacts: which parts of a moving character go through each other, when is it worst, and at which faces?  No Houdini.

Parts are meshes of one skinned .glb or some of their faces.  Every pair is posed through the motions and its crossing faces are set
against those of the rest pose, so what is built that way (a sleeve sewn into a shoulder) is no fault.  The reply has one short entry
for each pair with its worst moment.  Skinning is linear blend, as in motion_check; morph targets are not applied.  Python 3 (parent).
"""
import hashlib
import struct
import time as clock

import clothes_check as cc
import compare_skinned as cs
from clothes_exact import SAMPLES
from compare_skinned import CompareRefused
from crossing_places import Region, changes, crossed, places

KEYS = {'before', 'skin', 'parts', 'pairs', 'motions', 'joints', 'fps', 'touch', 'deeper', 'faces'}
PART_KEYS = {'name', 'mesh', 'materials', 'follows', 'box', 'faces'}
MAX_PARTS, MAX_PAIRS, MAX_RANGES, MAX_FACES = 16, 60, 2000, 100
MAX_ASKED = 200          # faces or points of one place whose depth is measured
MAX_SPANS = 12
SECONDS = 100.


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    base = cc.tool_schema()['properties']
    name = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    part = {'type': 'object', 'required': ['mesh'], 'additionalProperties': False, 'properties': {
        'name': dict(name, description='default: the name of the mesh'), 'mesh': name,
        'materials': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 32, 'description': 'only the faces with these materials'},
        'follows': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 64, 'description': 'only faces that follow these joints for more than half (a forearm of a body in one mesh)'},
        'box': {'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False, 'properties': {'low': vec, 'high': vec}, 'description': 'only faces that lie in it whole at rest (metres)'},
        'faces': {'type': 'array', 'minItems': 1, 'maxItems': MAX_RANGES, 'description': 'only these: ranges [first, last] of triangle numbers of the mesh',
                  'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}}}}
    metres = lambda default, text: {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': default, 'description': text}
    return {'type': 'object', 'required': ['skin', 'parts'], 'additionalProperties': False, 'properties': {
        'skin': base['skin'],
        'parts': {'type': 'array', 'minItems': 2, 'maxItems': MAX_PARTS, 'items': {'oneOf': [name, part]}, 'description': 'names of meshes, or some faces of one'},
        'pairs': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PAIRS, 'items': {'type': 'array', 'items': name, 'minItems': 2, 'maxItems': 2}, 'description': 'names of the parts to try against each other; default every two parts'},
        'motions': base['motions'], 'joints': base['joints'], 'fps': base['fps'],
        'touch': metres(.0005, 'metres parts may reach into each other and still only touch'),
        'deeper': metres(.002, 'metres a crossing that is there at rest may get deeper'),
        'before': dict(base['skin'], description='an earlier version of skin with the same parts: contacts then has only the pairs that differ from it'),
        'faces': {'type': 'integer', 'minimum': 1, 'maximum': MAX_FACES, 'default': 3, 'description': 'how many pairs of faces are listed for the worst moment'}}}


def _part(item, where):
    item = {'mesh': item} if isinstance(item, str) else item
    if not isinstance(item, dict) or set(item) - PART_KEYS or 'mesh' not in item:
        raise CompareRefused(where, 'needs the name of a mesh, or mesh and optional ' + ', '.join(sorted(PART_KEYS - {'mesh'})))
    for key in ('mesh', 'name'):
        if key in item and (not isinstance(item[key], str) or not cs.MESH_NAME.match(item[key])):
            raise CompareRefused('%s.%s' % (where, key), 'needs a name')
    for key, most in (('materials', 32), ('follows', 64)):
        if key in item and (not isinstance(item[key], list) or not 1 <= len(item[key]) <= most or not all(isinstance(n, str) and n for n in item[key])):
            raise CompareRefused('%s.%s' % (where, key), 'needs 1 to %d names' % most)
    if 'box' in item or 'faces' in item:
        from clothes_exact import openings
        openings([dict(((k, item[k]) for k in ("box", "faces") if k in item), name="x")], where)
    return dict(item, name=item.get('name', item['mesh']))


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'parts'} <= set(args):
        raise CompareRefused('', 'motion_contacts takes skin, parts and optional ' + ', '.join(sorted(KEYS - {'skin', 'parts'})))
    asked = dict((k, args[k]) for k in ('skin', 'motions', 'joints', 'fps') if k in args)
    base = cc.validate(dict(asked, body=['x'], clothes=['x']))
    spec = dict((k, base[k]) for k in ('skin', 'joints', 'fps', 'motions'))
    if not isinstance(args['parts'], list) or not 2 <= len(args['parts']) <= MAX_PARTS:
        raise CompareRefused('parts', 'needs 2 to %d parts' % MAX_PARTS)
    spec['parts'] = [_part(p, 'parts[%d]' % n) for n, p in enumerate(args['parts'])]
    names = [p['name'] for p in spec['parts']]
    for n, name in enumerate(names):
        if name in names[:n]:
            raise CompareRefused('parts[%d].name' % n, 'two parts are called %s: give each a name of its own' % name)
    pairs = args.get('pairs', [[a, b] for n, a in enumerate(names) for b in names[n + 1:]])
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_PAIRS:
        raise CompareRefused('pairs', 'needs 1 to %d pairs: name the ones that matter' % MAX_PAIRS)
    known = set()
    for n, pair in enumerate(pairs):
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) and p in names for p in pair) or pair[0] == pair[1] or frozenset(pair) in known:
            raise CompareRefused('pairs[%d]' % n, 'needs two different parts, each pair once; the parts are ' + ', '.join(names))
        known.add(frozenset(pair))
    spec['pairs'] = [(names.index(a), names.index(b)) for a, b in pairs]
    if 'before' in args:
        spec['before'] = cs._source(args['before'], 'before')
    spec['touch'] = cs._number(args.get('touch'), 0, 1, .0005, 'touch')
    spec['deeper'] = cs._number(args.get('deeper'), 0, 1, .002, 'deeper')
    spec['faces'] = args.get('faces', 3)
    if type(spec['faces']) is not int or not 1 <= spec['faces'] <= MAX_FACES:
        raise CompareRefused('faces', 'needs a whole number from 1 to %d' % MAX_FACES)
    return spec


# ---- the parts ------------------------------------------------------------------------------------------------------

class Scene(object):
    """The vertices of all parts in one list, so that parts of one mesh share the points between them."""

    def __init__(self, read, spec):
        self.read, self.rows, self.triangles, self.of, self.faces = read, [], [], [], []
        local, meshes, taken = {}, {}, {}
        for n, item in enumerate(spec['parts']):
            where, name = 'parts[%d]' % n, item['mesh']
            mesh = read['meshes'].get(name)
            if mesh is None:
                raise CompareRefused(where + '.mesh', 'the file has no mesh %s; it has: %s' % (name, ', '.join(sorted(read['meshes'])[:32])))
            groups = cc._primitives(read, name)
            if 'materials' in item:
                missing = [m for m in item['materials'] if m not in [g[1] for g in groups]]
                if missing:
                    raise CompareRefused(where + '.materials', 'mesh %s has no material %s; it has: %s' % (name, missing[0], ', '.join(sorted(set(str(g[1]) for g in groups)))))
            chosen = [f for g in groups if g[1] in item.get('materials', (g[1],)) for f in range(g[4], g[4] + g[5])]
            flat = mesh.get('triangles', [])
            if 'faces' in item:
                if max(r[1] for r in item['faces']) >= len(flat) // 3:
                    raise CompareRefused(where + '.faces', 'mesh %s has %d faces' % (name, len(flat) // 3))
                wanted = set(f for a, b in item['faces'] for f in range(a, b + 1))
                chosen = [f for f in chosen if f in wanted]
            if name not in meshes:
                meshes[name] = None if mesh['skinned'] else cc.Part._carrier(self, name, where)
            pairs = lambda v: cc.Part._pairs(mesh, name, v, meshes[name])
            if 'follows' in item:
                unknown = [j for j in item['follows'] if j not in read['joints']]
                if unknown:
                    raise CompareRefused(where + '.follows', 'the file has no joint %s; it has: %s' % (unknown[0], ', '.join(sorted(read['joints'])[:80])))
                own, share = set(item['follows']), {}
                for v in set(v for f in chosen for v in flat[3 * f:3 * f + 3]):
                    share[v] = sum(w for j, w in pairs(v) if cc._name(j) in own)
                chosen = [f for f in chosen if sum(share[v] for v in flat[3 * f:3 * f + 3]) > 1.5]
            if 'box' in item:
                low, high, rest = item['box']['low'], item['box']['high'], cc.rest_matrices(read)
                within = lambda v: all(a <= c <= b for a, c, b in zip(low, cc._place(mesh['P'][3 * v:3 * v + 3], pairs(v), rest), high))
                inside = dict((v, within(v)) for v in set(v for f in chosen for v in flat[3 * f:3 * f + 3]))
                chosen = [f for f in chosen if all(inside[v] for v in flat[3 * f:3 * f + 3])]
            if not chosen:
                raise CompareRefused(where, 'no face of mesh %s is left: look at materials, follows, box and faces' % name)
            for f in chosen:
                if (name, f) in taken:
                    raise CompareRefused(where, 'shares face %d of mesh %s with part %s: a face belongs to one part' % (f, name, spec['parts'][taken[(name, f)]]['name']))
                taken[(name, f)] = n
                corners = []
                for v in flat[3 * f:3 * f + 3]:
                    if (name, v) not in local:
                        local[(name, v)] = len(self.rows)
                        self.rows.append((tuple(mesh['P'][3 * v:3 * v + 3]), pairs(v)))
                    corners.append(local[(name, v)])
                self.triangles.append(tuple(corners))
                self.of.append(n)
                self.faces.append((name, f))
        self.rest = self.pose(cc.rest_matrices(read))
        self.regions = []
        for n, item in enumerate(spec['parts']):
            faces = [t for t, part in enumerate(self.of) if part == n and _area(self.rest, self.triangles[t])]
            if not faces:
                raise CompareRefused('parts[%d]' % n, 'has no face with area at rest')
            self.regions.append(Region(self.rest, self.triangles, faces))

    def needs(self):
        return set(cc._name(j) for _, pairs in self.rows for j, _ in pairs)

    def pose(self, matrices):
        return [cc._place(p, pairs, matrices) for p, pairs in self.rows]

    def follows(self, t):
        return cc._name(max(self.rows[self.triangles[t][0]][1], key=lambda p: p[1])[0])


def _area(P, triangle):
    a, b, c = (P[v] for v in triangle)
    u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
    return sum((u[i] * v[k] - u[k] * v[i]) ** 2 for i, k in ((0, 1), (1, 2), (2, 0))) > 1e-24


# ---- a pair ---------------------------------------------------------------------------------------------------------

class Pair(object):
    def __init__(self, scene, one, two, spec):
        self.scene, self.a, self.b, self.spec = scene, scene.regions[one], scene.regions[two], spec
        self.names = [spec['parts'][k]['name'] for k in (one, two)]
        self.before, self.rows, self.worst, self.first = self._places(scene.rest), [], None, None

    def _places(self, P):
        found, cuts = crossed(P, self.a, self.b, self.spec['touch'])
        out = []
        for place in places(P, self.a, self.b, found, cuts) if found else ():
            place.depth = self._depth(P, place, max(found[p][1] for p in place.pairs))
            if place.depth > self.spec['touch']:
                out.append(place)
        return out

    def _depth(self, P, place, through):
        """How far places of one part lie inside the other: large faces reach farther through each other than that."""
        sides, whole, half = (self.a, self.b), [], []
        for k, name in enumerate('ab'):
            deep, own, against = 0., sides[k], sides[1 - k]
            surface = against.surface       # placed by places()
            reach, points = 12. * surface.cell, []
            faces = sorted(set(p[k] for p in place.pairs))
            for t in faces[::-(-len(faces) // MAX_ASKED)]:
                corners = [P[v] for v in own.triangles[t]]
                points += [[sum(s * c[n] for s, c in zip(shares, corners)) for n in range(3)] for shares in SAMPLES]
            behind = sorted(v for side, v in place.behind if side == name)
            points += [P[own.members[v]] for v in behind[::-(-len(behind) // MAX_ASKED)]] if behind else []
            for p in points:
                got = surface.nearest(p, reach)
                if got and got[3] == against.inner:
                    deep = max(deep, got[0])
            if deep:
                (half if surface.lone_edges else whole).append(deep)
        if whole:
            return max(whole)
        # an open sheet has no inside: a leg in a skirt lies under it rightly, so the smaller way counts, or what the faces reach through
        return min(half + [through]) if len(half) < 2 else min(half)

    def look(self, label, t, P):
        now = self._places(P)
        worst, faces = None, (set(), set())
        for was, there in changes(self.a, self.b, self.before, now) if self.before or now else ():
            if not there:
                continue
            top, old = max(there, key=lambda p: p.depth), max([p.depth for p in was], default=None)
            if old is None or top.depth - old > self.spec['deeper']:
                for place in there:
                    for k in (0, 1):
                        faces[k].update(p[k] for p in place.pairs)
                if worst is None or top.depth > worst[0].depth:
                    worst = top, old
        self.rows.append((label, t, worst is not None))
        crossing = [len(f) for f in faces]
        if worst and self.first is None:
            self.first = {'motion': label, 'time': round(t, 4), 'depth': round(worst[0].depth, 6), 'crossing_faces': crossing}
        if worst and (self.worst is None or worst[0].depth > self.worst['depth']):
            place, old = worst
            scene, middle = self.scene, place.at
            far = lambda pair: sum((sum(P[v][k] for t in pair for v in scene.triangles[t]) / 6. - middle[k]) ** 2 for k in range(3))
            pairs = sorted(place.pairs, key=lambda p: (far(p), p))[:self.spec['faces']]
            self.worst = {'depth': place.depth, 'motion': label, 'time': round(t, 4), 'at': [round(c, 5) for c in middle],
                          'faces': [[scene.faces[p][1], scene.faces[q][1]] for p, q in pairs], 'crossing_faces': crossing, 'follow': [scene.follows(t) for t in pairs[0]]}
            if old is not None:
                self.worst['depth_at_rest'] = round(old, 6)

    def report(self):
        spans, last = [], None
        for label, t, bad in self.rows:
            if bad and last == label:
                spans[-1][2] = round(t, 4)
            elif bad:
                spans.append([label, round(t, 4), round(t, 4)])
            last = label if bad else None
        out = {'pair': self.names, 'times': sum(r[2] for r in self.rows), 'worst': dict(self.worst, depth=round(self.worst['depth'], 6)), 'first': self.first, 'spans': spans[:MAX_SPANS]}
        if len(spans) > MAX_SPANS:
            out['spans_not_listed'] = len(spans) - MAX_SPANS
        return out


# ---- the tool -------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The motion_contacts reply (CompareRefused for a request or file refusal)."""
    spec, began = validate(args), clock.monotonic()

    def load(source, where, triangles=True):
        data, label = cs.source_bytes(source, where, runs, import_folder)
        try:
            value = cc._load(data) if triangles else cs.read_skinned(data)
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
        return value, {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
    load.runs, load.folder = runs, import_folder
    read, source = load(spec['skin'], 'skin')
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    scene = Scene(read, spec)
    times, came, _ = cc._times(read, source, spec, load)
    asked = spec['fps']
    if args.get('fps') is None:
        for fps in cc.LOWER_FPS:
            if len(scene.rows) * len(times) <= cc.MAX_WORK:
                break
            spec['fps'] = fps
            times, came, _ = cc._times(read, source, spec, load)
    if len(scene.rows) * len(times) > cc.MAX_WORK:
        raise CompareRefused('', '%d vertices x times are more than %d: use fewer motions, a lower fps or smaller parts' % (len(scene.rows) * len(times), cc.MAX_WORK))
    missing = sorted(set(j for _, _, worlds in times for j in scene.needs() - set(worlds)))
    if missing:
        raise CompareRefused('motions', 'a motion lacks joints these parts follow: ' + ', '.join(missing[:16]))
    scenes = [(read, scene, [Pair(scene, one, two, spec) for one, two in spec['pairs']])]
    if 'before' in spec:
        old, earlier = load(spec['before'], 'before')
        try:
            scene = Scene(old, spec)
        except CompareRefused as refused:
            raise CompareRefused('before', 'the earlier version does not have the same parts: %s' % refused)
        missing = sorted(set(j for _, _, worlds in times for j in scene.needs() - set(worlds)))
        if missing:
            raise CompareRefused('before', 'a motion lacks joints the parts of the earlier version follow: ' + ', '.join(missing[:16]))
        scenes.append((old, scene, [Pair(scene, one, two, spec) for one, two in spec['pairs']]))
    pairs, left = scenes[0][2], 0
    for n, (label, t, worlds) in enumerate(times):
        if clock.monotonic() - began > SECONDS:
            left = len(times) - n
            break
        for one, scene, rows in scenes:
            P = scene.pose(cc._Matrices(one, worlds))
            for pair in rows:
                pair.look(label, t, P)
    bad = sorted((p for p in pairs if p.worst), key=lambda p: -p.worst['depth'])
    reply = {'ok': not bad and not left, 'contacts': [p.report() for p in bad], 'clear': [p.names for p in pairs if not p.worst],
             'crossing_at_rest': [{'pair': p.names, 'places': len(p.before), 'depth': round(max(q.depth for q in p.before), 6)} for p in pairs if p.before],
             'times_checked': len(times) - left, 'motions': came, 'skin': source, 'settings': dict((k, spec[k]) for k in ('touch', 'deeper', 'fps')), 'started_houdini': False, 'warnings': [],
             'note': 'Metres and seconds. contacts: pairs that go through each other where they do not at rest, or deeper than there; worst first. faces: [triangle of the first part, of the second] '
                     'as numbered in their meshes, nearest to at (the place in that pose). crossing_faces: how many faces of each part cross at that time; first: the first time with a contact. spans: [motion, first time, last time] with a contact. depth: how far one part lies under the surface of the other. '
                     'Between two times looked at nothing is known: raise fps for fast motions.'}
    if 'before' in spec:
        reply['against_before'] = dict(_against(scenes[1][2], pairs), before=earlier)
        same = reply['against_before']['same']
        reply['contacts'] = [c for c in reply['contacts'] if c['pair'] not in same]
        reply['note'] += ' ok judges all pairs; contacts leaves out those that are the same as in before (against_before.same, named with their depth in still_there).'
    if left:
        reply['warnings'].append('%d times were not looked at within %d s: fewer pairs or motions, a lower fps, or smaller parts' % (left, SECONDS))
    if spec['fps'] != asked:
        reply['note'] += ' The meshes are heavy, so fps was lowered from %g to %g.' % (asked, spec['fps'])
    return reply


def _against(before, after):
    """What became of each pair since the earlier version; the same: both clear, or as deep within touch."""
    out = {'new': [], 'gone': [], 'worse': [], 'better': [], 'same': [], 'still_there': []}
    for old, new in zip(before, after):
        one, two = (p.worst['depth'] if p.worst else None for p in (old, new))
        row = {'pair': new.names, 'depth': [None if d is None else round(d, 6) for d in (one, two)], 'times': [sum(r[2] for r in p.rows) for p in (old, new)]}
        if one is None and two is None:
            out['same'].append(new.names)
        elif one is None or two is None:
            out['new' if one is None else 'gone'].append(row)
        elif abs(two - one) > new.spec['touch'] or row['times'][0] != row['times'][1]:
            out['worse' if (two - one if abs(two - one) > new.spec['touch'] else row['times'][1] - row['times'][0]) > 0 else 'better'].append(row)
        else:
            out['same'].append(new.names)
            out['still_there'].append(row)
    return dict((k, v) for k, v in out.items() if v or k == 'same')


def compact(reply):
    out = dict((k, v) for k, v in reply.items() if k not in ('settings', 'motions', 'clear', 'note', 'against_before'))
    out['clear'] = [' / '.join(p) for p in reply['clear']]
    if 'against_before' in reply:
        line = lambda r: '%s: %s -> %s m, %d -> %d times' % ((' / '.join(r['pair']),) + tuple('clear' if d is None else '%.4g' % d for d in r['depth']) + tuple(r['times']))
        out['against_before'] = dict((k, [line(r) for r in rows]) for k, rows in reply['against_before'].items() if k not in ('same', 'before'))
        del out['clear']
    return out
