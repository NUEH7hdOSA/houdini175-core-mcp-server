"""weights_check: where do bad skin weights tear a character apart in motion, and can just those places be corrected?  No Houdini.

A skinned .glb is posed through motions.  Every edge is compared with its length at rest; edges that grow past max_stretch are
grouped into areas, each with the worst edge, the joints that pull its two ends apart and why.  With fix, rules change the
weights where the caller says so (only / never these joints, follow one joint, hold), stray patches of a joint are taken out
of the areas, and the weights around what is left are evened out until nothing tears.  Everything else in the file stays.
Skinning is linear blend, as in motion_check; morph targets are not applied.  Python 3 (parent).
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
import motion_presets as presets
from compare_skinned import CompareRefused
from glb_io import multiply

KEYS = {'skin', 'meshes', 'motions', 'joints', 'fps', 'max_stretch', 'areas', 'colours', 'picture', 'fix'}
FIX_KEYS = {'auto', 'rules', 'name'}
WHERE = {'mesh', 'near', 'radius', 'following', 'vertices'}
ACTIONS = ('only', 'never', 'follow', 'hold')
DEFAULT_MOTIONS = ['walk', 'squat', 'raise_arms', 'bend']
RECORD = 'WEIGHTS.json'
MAX_RULES, MAX_AREAS, MAX_WORK = 32, 32, 1500000
RINGS, PASSES = (1, 2, 4, 7, 11, 16), 3  # how far weights are evened out around a bad place, tried in this order
SOLVE_SECONDS = 80.
SAME = .02     # vertices at one place count as one point when their weights differ less than this (closed lips do not)
SHORT = .002   # of the size of the figure; shorter edges count as that long, since nobody sees them open
FOLLOWS = .05  # share from which a vertex counts as following a joint


# ---- request ----------------------------------------------------------------------------------------------------------

def _names(value, where, most=64):
    if not isinstance(value, list) or not 1 <= len(value) <= most or not all(isinstance(n, str) and cs.MESH_NAME.match(n) for n in value):
        raise CompareRefused(where, 'needs 1 to %d names' % most)
    return list(value)


def _rule(item, where):
    if not isinstance(item, dict) or 'mesh' not in item or set(item) - WHERE - set(ACTIONS) or sum(k in item for k in ACTIONS) != 1:
        raise CompareRefused(where, 'takes mesh, one of %s, and optional near with radius, following, vertices' % ', '.join(ACTIONS))
    out = {'mesh': _names([item['mesh']], where + '.mesh')[0]}
    if ('near' in item) != ('radius' in item):
        raise CompareRefused(where, 'near and radius go together')
    if 'near' in item:
        if not isinstance(item['near'], list) or len(item['near']) != 3:
            raise CompareRefused(where + '.near', 'needs [x, y, z] in metres at rest')
        out['near'] = [cs._number(c, -1e4, 1e4, None, where + '.near') for c in item['near']]
        if None in out['near']:
            raise CompareRefused(where + '.near', 'needs [x, y, z] in metres at rest')
        out['radius'] = cs._number(item['radius'], 1e-5, 1e4, None, where + '.radius')
    if 'following' in item:
        out['following'] = _names(item['following'], where + '.following')
    if 'vertices' in item:
        chosen = item['vertices']
        if not isinstance(chosen, list) or not 1 <= len(chosen) <= 4096 or any(type(v) is not int or v < 0 for v in chosen):
            raise CompareRefused(where + '.vertices', 'needs 1 to 4096 vertex numbers of the mesh')
        out['vertices'] = set(chosen)
    for key in ('only', 'never'):
        if key in item:
            out[key] = _names(item[key], '%s.%s' % (where, key))
    if 'follow' in item:
        out['follow'] = _names([item['follow']], where + '.follow')[0]
    if 'hold' in item:
        if item['hold'] is not True:
            raise CompareRefused(where + '.hold', 'needs true')
        out['hold'] = True
    return out


def validate(args):
    if type(args) is not dict or set(args) - KEYS or 'skin' not in args:
        raise CompareRefused('', 'weights_check takes skin and optional ' + ', '.join(sorted(KEYS - {'skin'})))
    asked = dict((k, args[k]) for k in ('skin', 'joints', 'fps') if k in args)
    base = cc.validate(dict(asked, body=['x'], clothes=['x'], motions=args.get('motions', DEFAULT_MOTIONS)))
    spec = dict((k, base[k]) for k in ('skin', 'joints', 'fps', 'motions'))
    spec['meshes'] = _names(args['meshes'], 'meshes') if 'meshes' in args else None
    spec['max_stretch'] = cs._number(args.get('max_stretch'), 1.05, 100., 2., 'max_stretch')
    spec['areas'] = args.get('areas', 8)
    if type(spec['areas']) is not int or not 1 <= spec['areas'] <= MAX_AREAS:
        raise CompareRefused('areas', 'needs a whole number from 1 to %d' % MAX_AREAS)
    if type(args.get('picture', False)) is not bool:
        raise CompareRefused('picture', 'needs true or false')
    spec['picture'] = args.get('picture', False)
    spec['colours'] = _names([args['colours']], 'colours')[0] if 'colours' in args else None
    if 'fix' in args:
        fix = args['fix']
        if not isinstance(fix, dict) or set(fix) - FIX_KEYS or type(fix.get('auto', True)) is not bool:
            raise CompareRefused('fix', 'takes auto (true or false), rules, name')
        rules, name = fix.get('rules', []), fix.get('name', 'weights_fixed')
        if not isinstance(rules, list) or len(rules) > MAX_RULES:
            raise CompareRefused('fix.rules', 'needs a list of up to %d rules' % MAX_RULES)
        if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
            raise CompareRefused('fix.name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
        spec['fix'] = {'auto': fix.get('auto', True), 'name': name, 'rules': [_rule(r, 'fix.rules[%d]' % n) for n, r in enumerate(rules)]}
        if not spec['fix']['auto'] and not any('hold' not in r for r in spec['fix']['rules']):
            raise CompareRefused('fix', 'changes nothing: leave auto on or give rules')
    return spec


def tool_schema():
    base = cc.tool_schema()['properties']
    name = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    names = {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 64}
    rule = {'type': 'object', 'required': ['mesh'], 'additionalProperties': False, 'properties': {
        'mesh': name,
        'near': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3, 'description': 'centre at rest, metres (areas[].centre)'},
        'radius': {'type': 'number', 'exclusiveMinimum': 0, 'description': 'metres around near'},
        'following': dict(names, description='only vertices that follow one of these joints'),
        'vertices': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 1, 'maxItems': 4096},
        'only': dict(names, description='keep only the weights of these joints there'),
        'never': dict(names, description='take the weights of these joints out there'),
        'follow': dict(name, description='move there with this joint alone (hard parts)'),
        'hold': {'type': 'boolean', 'const': True, 'description': 'change nothing there'}}}
    return {'type': 'object', 'required': ['skin'], 'additionalProperties': False, 'properties': {
        'skin': base['skin'], 'meshes': dict(names, description='meshes to look at; default all skinned ones'),
        'motions': dict(base['motions'], default=DEFAULT_MOTIONS), 'joints': base['joints'], 'fps': base['fps'],
        'max_stretch': {'type': 'number', 'minimum': 1.05, 'maximum': 100, 'default': 2, 'description': 'an edge longer than this many times its length at rest is bad'},
        'areas': {'type': 'integer', 'minimum': 1, 'maximum': MAX_AREAS, 'default': 8, 'description': 'how many areas are described, the worst first'},
        'colours': dict(name, description='also write a .glb with vertex colours instead of materials: "stretch" (grey, yellow at max_stretch, red above) or a joint name (its weights)'),
        'picture': {'type': 'boolean', 'default': False, 'description': 'add a picture of the worst mesh at its worst moment, coloured by stretch'},
        'fix': {'type': 'object', 'additionalProperties': False, 'description': 'write a corrected .glb; {} corrects the areas found', 'properties': {
            'auto': {'type': 'boolean', 'default': True, 'description': 'take stray patches of a joint out and even weights out around bad edges'},
            'rules': {'type': 'array', 'maxItems': MAX_RULES, 'items': rule, 'description': 'applied first, in order; each has one of only, never, follow, hold. Without near, following or vertices: the whole mesh'},
            'name': {'type': 'string', 'maxLength': 64, 'default': 'weights_fixed', 'description': 'file name without .glb'}}}}}


# ---- one mesh ---------------------------------------------------------------------------------------------------------

def _shares(row):
    total = sum(row.values())
    return dict((j, w / total) for j, w in row.items()) if total > 0. else {}


def _apart(a, b):
    return sum(abs(a.get(j, 0.) - b.get(j, 0.)) for j in set(a) | set(b))


def _cut(row, room):
    """At most room joints.  What the first joint left out had is taken from all, so neighbours stay alike after the cut."""
    if len(row) <= room:
        return row
    order = sorted(row.items(), key=lambda p: (-p[1], p[0]))
    less = order[room][1]
    kept = _shares(dict((j, w - less) for j, w in order[:room] if w > less))
    return kept or _shares(dict(order[:room]))


class Skin:
    """One skinned mesh as points (vertices of one place with the same weights are one point) and the edges between them."""

    def __init__(self, name, mesh, joints, frames, short):
        self.name, self.frames = name, frames
        flat, P = cs._skinned(mesh, joints), mesh['P']
        size = max(max(flat[k::3]) - min(flat[k::3]) for k in range(3)) if flat else 0.
        grid, spots = max(size * 1e-6, 1e-9), {}
        self.of, self.rows, self.bind, self.rest, self.members = [], [], [], [], []
        for v, row in enumerate(mesh['influences']):
            row, p = _shares(row), tuple(flat[3 * v:3 * v + 3])
            here = spots.setdefault(tuple(round(c / grid) for c in p), [])
            for n in here:
                if _apart(self.rows[n], row) < SAME and math.dist(self.bind[n], P[3 * v:3 * v + 3]) <= 4 * grid:
                    break
            else:
                n = len(self.rows)
                self.rows.append(row)
                self.bind.append(tuple(P[3 * v:3 * v + 3]))
                self.rest.append(p)
                self.members.append([])
                here.append(n)
            self.members[n].append(v)
            self.of.append(n)
        self.seams = [here for here in spots.values() if len(here) > 1]
        self.origin, pairs, index = list(self.rows), set(), mesh['triangles']
        for i in range(0, len(index), 3):
            a, b, c = (self.of[v] for v in index[i:i + 3])
            pairs.update((min(p, q), max(p, q)) for p, q in ((a, b), (b, c), (c, a)) if p != q)
        self.edges = [(a, b, math.dist(self.rest[a], self.rest[b])) for a, b in sorted(pairs)]
        self.short = max(short, grid)
        self.near = [[] for _ in self.rows]
        for a, b in pairs:
            self.near[a].append(b)
            self.near[b].append(a)
        self.at = {}
        for e, (a, b, _) in enumerate(self.edges):
            self.at.setdefault(a, []).append(e)
            self.at.setdefault(b, []).append(e)

    def place(self, n, matrices):
        x, y, z = self.bind[n]
        X = Y = Z = 0.
        for joint, w in self.rows[n].items():
            m = matrices[joint]
            X += w * (m[0] * x + m[4] * y + m[8] * z + m[12])
            Y += w * (m[1] * x + m[5] * y + m[9] * z + m[13])
            Z += w * (m[2] * x + m[6] * y + m[10] * z + m[14])
        return X, Y, Z

    def stretch(self, chosen=None):
        """{edge: (largest length over length at rest, number of the time)}; edges whose ends move alike are left out (1)."""
        rows = self.rows
        # both ends with the same weights move as one stiff piece
        asked = [e for e in (range(len(self.edges)) if chosen is None else chosen) if rows[self.edges[e][0]] is not rows[self.edges[e][1]]
                 and _apart(rows[self.edges[e][0]], rows[self.edges[e][1]]) > 1e-6]
        points, best = sorted(set(n for e in asked for n in self.edges[e][:2])), dict((e, (1., 0)) for e in asked)
        for k, matrices in enumerate(self.frames):
            now = dict((n, self.place(n, matrices)) for n in points)
            for e in asked:
                a, b, length = self.edges[e]
                ratio = 1. + (math.dist(now[a], now[b]) - length) / max(length, self.short)
                if ratio > best[e][0]:
                    best[e] = (ratio, k)
        return best

    def opened(self):
        """(places where vertices that lie together at rest part, widest gap): lips and lids do so on purpose."""
        gaps = [0.] * len(self.seams)
        for matrices in self.frames:
            for k, here in enumerate(self.seams):
                places = [self.place(n, matrices) for n in here]
                gaps[k] = max([gaps[k]] + [math.dist(places[0], p) for p in places[1:]])
        wide = [g for g in gaps if g > 1e-4]
        return len(wide), max(wide, default=0.)

    def islands(self, joint, start):
        """(points around start that follow joint, whether another patch of the same connected piece is larger)"""
        follows = lambda n: self.rows[n].get(joint, 0.) > FOLLOWS

        def flood(seeds, test):
            seen, todo = set(seeds), list(seeds)
            while todo:
                for o in self.near[todo.pop()]:
                    if o not in seen and test(o):
                        seen.add(o)
                        todo.append(o)
            return seen
        if not follows(start):
            return set(), False
        mine, others = flood([start], follows), set()
        for n in flood([start], lambda o: True):
            if n not in mine and n not in others and follows(n):
                patch = flood([n], follows)
                if len(patch) > len(mine):
                    return mine, True
                others |= patch
        return mine, False


def _groups(skin, bad):
    """Bad edges as lists that touch or lie one step apart."""
    up = {}

    def root(a):
        while up.setdefault(a, a) != a:
            up[a] = up[up[a]]
            a = up[a]
        return a
    ends = set(n for e in bad for n in skin.edges[e][:2])
    for a in ends:
        for other in skin.near[a]:
            if other in ends:
                up[root(other)] = root(a)
    groups = {}
    for e in sorted(bad):
        groups.setdefault(root(skin.edges[e][0]), []).append(e)
    return list(groups.values())


def _areas(skin, bad, times):
    """What there is to say about each group of bad edges."""
    out = []
    for edges in _groups(skin, bad):
        points = set(n for e in edges for n in skin.edges[e][:2])
        worst = max(edges, key=lambda e: bad[e][0])
        a, b, length = skin.edges[worst]
        centre = [sum(skin.rest[n][k] for n in points) / len(points) for k in range(3)]
        rows = skin.rows[a], skin.rows[b]
        pulls = sorted(((rows[0].get(j, 0.) - rows[1].get(j, 0.), j) for j in set(rows[0]) | set(rows[1])), key=lambda p: -abs(p[0]))[:4]
        entry = {'mesh': skin.name, 'bad_edges': len(edges), 'points': len(points), 'centre': [round(c, 4) for c in centre],
                 'radius': round(max(math.dist(centre, skin.rest[n]) for n in points) + length, 4),
                 'worst': {'vertices': [skin.members[a][0], skin.members[b][0]], 'stretch': round(bad[worst][0], 3), 'length_at_rest': round(length, 5),
                           'motion': times[bad[worst][1]][0], 'time': round(times[bad[worst][1]][1], 4),
                           'weights': [dict((j, round(w, 3)) for j, w in sorted(r.items(), key=lambda p: -p[1])) for r in rows]},
                 'pulled_apart_by': [{'joint': j, 'difference': round(abs(d), 3)} for d, j in pulls if abs(d) > .01]}
        for d, joint in pulls[:3]:
            patch, larger = skin.islands(joint, a if d > 0 else b)
            if patch and larger:
                entry['stray_patch'] = {'joint': joint, 'points': len(patch)}
                break
        out.append(entry)
    return out


# ---- corrections ------------------------------------------------------------------------------------------------------

class Fixer:
    def __init__(self, skin, usable, room, limit, late):
        self.skin, self.usable, self.room, self.limit, self.late = skin, usable, room, limit, late
        self.held, self.barred = set(), {}  # points nothing changes; point -> test of joints that must not come back

    def chosen(self, rule):
        skin, out = self.skin, []
        for n, row in enumerate(skin.rows):
            if 'near' in rule and math.dist(rule['near'], skin.rest[n]) > rule['radius']:
                continue
            if 'following' in rule and not any(row.get(j, 0.) > FOLLOWS for j in rule['following']):
                continue
            if 'vertices' in rule and not any(v in rule['vertices'] for v in skin.members[n]):
                continue
            out.append(n)
        return out

    def rule(self, rule, where):
        points = self.chosen(rule)
        if not points:
            raise CompareRefused(where, 'chooses no vertex of mesh %s' % self.skin.name)
        if 'hold' in rule:
            self.held.update(points)
            return len(points)
        points, empty, changed = [n for n in points if n not in self.held], [], 0
        if 'follow' in rule:
            for n in points:
                self.skin.rows[n] = {rule['follow']: 1.}
            self.held.update(points)  # a later evening out must not bend it again
            return len(points)
        only, never = set(rule.get('only', ())), set(rule.get('never', ()))
        bar = lambda j: (j not in only) if only else j in never
        for n in points:
            before = self.barred.get(n)
            self.barred[n] = bar if before is None else (lambda j, a=before, b=bar: a(j) or b(j))
            row = self.skin.rows[n]
            kept = dict((j, w) for j, w in row.items() if not bar(j))
            if len(kept) == len(row):
                continue
            changed += 1
            self.skin.rows[n] = _shares(kept)
            if sum(kept.values()) < .02:
                empty.append(n)
        self.fill(empty, where, only)
        return changed

    def fill(self, empty, where, only=()):
        """Points whose joints were all taken out follow their neighbours, from the rim of the patch inwards."""
        rows, left = self.skin.rows, set(empty)
        for n in empty:
            rows[n] = {}
        while left:
            fresh = {}
            for n in left:
                row = {}
                for o in self.skin.near[n]:
                    if o not in left:
                        for j, w in rows[o].items():
                            if not self.bars(n, j):
                                row[j] = row.get(j, 0.) + w
                if row:
                    fresh[n] = _shares(row)
            if not fresh:
                if len(only) == 1:
                    fresh = dict((n, {next(iter(only)): 1.}) for n in left)
                else:
                    raise CompareRefused(where, 'leaves %d points of mesh %s without any joint, and their neighbours have no allowed one either; '
                                         'use follow, or only with one joint' % (len(left), self.skin.name))
            for n, row in fresh.items():
                rows[n] = row
            left -= set(fresh)

    def bars(self, n, joint):
        return n in self.barred and self.barred[n](joint)

    def strays(self, bad):
        """Takes patches of a joint out that lie apart from where the joint really works."""
        gone = {}
        for e in sorted(bad, key=lambda e: -bad[e][0]):
            a, b, _ = self.skin.edges[e]
            for joint in sorted(set(self.skin.rows[a]) | set(self.skin.rows[b])):
                difference = self.skin.rows[a].get(joint, 0.) - self.skin.rows[b].get(joint, 0.)
                if abs(difference) < .1 or self.late():
                    continue
                patch, larger = self.skin.islands(joint, a if difference > 0 else b)
                patch -= self.held
                if not larger or not patch:
                    continue
                empty = []
                for n in patch:
                    kept = dict((j, w) for j, w in self.skin.rows[n].items() if j != joint)
                    if sum(kept.values()) < .2:   # a remainder that small says nothing about the place
                        empty.append(n)
                    self.skin.rows[n] = _shares(kept)
                try:
                    self.fill(empty, 'fix')
                except CompareRefused:            # the whole piece follows only this joint
                    for n in empty:
                        self.skin.rows[n] = {joint: 1.}
                gone[joint] = gone.get(joint, 0) + len(patch)
        return gone

    def score(self, ratio):
        bad = [r - self.limit for r, _ in ratio.values() if r > self.limit]
        return len(bad), sum(bad)

    def even(self):
        """Evens weights out around each group of bad edges, over no more rings of neighbours than it takes."""
        skin = self.skin
        ratio = skin.stretch()
        for _ in range(PASSES):
            bad = dict((e, r) for e, r in ratio.items() if r[0] > self.limit)
            groups = sorted(_groups(skin, bad), key=lambda g: -max(bad[e][0] for e in g))
            helped = False
            for edges in groups:
                if self.late():
                    return
                helped |= self.one(set(n for e in edges for n in skin.edges[e][:2]), ratio)
            if not helped:
                break

    def one(self, spot, ratio):
        skin, best, kept, touched = self.skin, None, None, set()
        rows, seen, ring, rings = list(skin.rows), set(spot), set(spot), 0
        for wanted in RINGS:
            while rings < wanted and ring:
                ring = set(o for n in ring for o in skin.near[n]) - seen
                seen, rings = seen | ring, rings + 1
            active = [n for n in seen if n not in self.held and skin.near[n]]
            if not active or self.late():
                break
            self.relax(active, rings)
            edges = set(e for n in active for e in skin.at.get(n, ()))
            before = self.score(dict((e, ratio[e]) for e in edges if e in ratio))
            fresh = skin.stretch(edges)
            now = self.score(fresh)
            gain = before[0] - now[0], before[1] - now[1]
            if gain[1] > 1e-6 and (best is None or gain[1] > 1.1 * best[1]):  # a wider change must be worth it
                best, kept, touched, result = gain, dict((n, skin.rows[n]) for n in active), edges, fresh
            for n in active:
                skin.rows[n] = rows[n]
            if best and not now[0]:
                break
        if best is None:
            return False
        for n, row in kept.items():
            skin.rows[n] = row
        for e in touched:
            ratio.pop(e, None)
        ratio.update(result)
        return True

    def relax(self, active, rings):
        """The smoothest weights inside, with the ones around them as they are."""
        skin, place = self.skin, dict((n, k) for k, n in enumerate(active))
        names = sorted(set(j for n in active for o in [n] + skin.near[n] for j in skin.rows[o]))
        value = [[skin.rows[n].get(j, 0.) for j in names] for n in active]
        around = []
        for n in active:
            inner, fixed = [], [0.] * len(names)
            for o in skin.near[n]:
                if o in place:
                    inner.append(place[o])
                else:
                    fixed = [f + skin.rows[o].get(j, 0.) for f, j in zip(fixed, names)]
            around.append((inner, fixed, 1. / len(skin.near[n]), [k for k, j in enumerate(names) if self.bars(n, j)]))
        for _ in range(min(4 + rings * rings, 120)):
            for k, (inner, fixed, share, barred) in enumerate(around):
                total = [share * sum(c) for c in zip(fixed, *[value[o] for o in inner])] if inner else [share * f for f in fixed]
                for b in barred:
                    total[b] = 0.
                value[k] = total
        for n, row in zip(active, value):
            if sum(row) > 1e-3:
                skin.rows[n] = _cut(_shares(dict((j, w) for j, w in zip(names, row) if w > 1e-5)), self.room)

    def finish(self):
        """{vertex: ((joint, share), ...)} of every changed vertex, cut to as many joints as the file has room for."""
        out = {}
        for n, row in enumerate(self.skin.rows):
            if _apart(row, self.skin.origin[n]) < 1e-6:
                self.skin.rows[n] = self.skin.origin[n]
                continue
            row = _cut(row, self.room)
            self.skin.rows[n] = row
            for v in self.skin.members[n]:
                out[v] = tuple(row.items())
        return out


def _repair(read, skins, spec, late):
    """(weights by mesh, report by mesh)"""
    document, places, used = read['document'], cc._places(read), {}
    for node in read['nodes']:
        if 'mesh' in node:
            used[node['mesh']] = used.get(node['mesh'], 0) + 1
    by_name, fixers = dict((s.name, s) for s in skins), {}
    changed, report = {}, []

    def fixer(name, where):
        if name not in fixers:
            if name not in by_name:
                raise CompareRefused(where, 'mesh %s is not among the skinned meshes that are checked: %s' % (name, ', '.join(sorted(by_name))))
            node, mesh = places[name]
            if used[mesh] > 1:
                raise CompareRefused('fix', 'mesh %s is used by several nodes, so it cannot be changed for one of them' % name)
            joints = set(read['nodes'][n].get('name', 'node_%d' % n) for n in document['skins'][read['nodes'][node]['skin']]['joints'])
            room = 4 * min(2 if 'JOINTS_1' in p['attributes'] and 'WEIGHTS_1' in p['attributes'] else 1
                           for p in document['meshes'][mesh]['primitives'] if p.get('mode', 4) == 4)
            fixers[name] = Fixer(by_name[name], joints, room, spec['max_stretch'], late)
        return fixers[name]
    counts = []
    for k, rule in enumerate(spec['fix']['rules']):
        where = 'fix.rules[%d]' % k
        one = fixer(rule['mesh'], where + '.mesh')
        for key in ('only', 'never', 'following', 'follow'):
            for joint in [rule[key]] if isinstance(rule.get(key), str) else rule.get(key, ()):
                if joint not in one.usable:
                    raise CompareRefused('%s.%s' % (where, key), 'the skin of mesh %s has no joint %s; it has: %s'
                                         % (rule['mesh'], joint, ', '.join(sorted(one.usable)[:80])))
        counts.append(one.rule(rule, where))
    for skin in skins:
        entry, bad = {'mesh': skin.name}, {}
        if spec['fix']['auto']:
            bad = dict((e, r) for e, r in skin.stretch().items() if r[0] > spec['max_stretch'])
        if bad:
            one = fixer(skin.name, 'fix')
            gone = one.strays(bad)
            if gone:
                entry['stray_patches_removed'] = gone
            one.even()
        if skin.name in fixers:
            rows = fixers[skin.name].finish()
            if rows:
                changed[skin.name] = rows
                report.append(dict(entry, changed_vertices=len(rows)))
    return changed, report, counts


# ---- what is seen -----------------------------------------------------------------------------------------------------

def _heat(ratio, limit):
    """Grey up to half way to the limit, yellow at it, red from half as much again."""
    s = (ratio - 1.) / (limit - 1.)
    stops = ((.5, (.72, .72, .72)), (1., (1., .8, .1)), (1.5, (.85, .05, .05)))
    if s <= .5:
        return stops[0][1]
    for (a, p), (b, q) in zip(stops, stops[1:]):
        if s <= b:
            return tuple(x + (s - a) / (b - a) * (y - x) for x, y in zip(p, q))
    return stops[-1][1]


def _colours(skin, ratio, show, limit):
    """A colour for each vertex of the mesh."""
    if show != 'stretch':
        blue, red = (.1, .15, .6), (.9, .1, .05)
        points = [tuple(a + r.get(show, 0.) * (b - a) for a, b in zip(blue, red)) for r in skin.rows]
    else:
        worst = [1.] * len(skin.rows)
        for e, (r, _) in ratio.items():
            for n in skin.edges[e][:2]:
                worst[n] = max(worst[n], r)
        points = [_heat(r, limit) for r in worst]
    return [points[n] for n in skin.of]


def coloured(data, read, colours):
    """The .glb with vertex colours in place of its materials."""
    from glb_io import ARRAY_BUFFER, BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, _pack
    document, blob = json.loads(data[20:20 + struct.unpack_from('<I', data, 12)[0]].decode('utf-8')), bytearray(read['blob'])
    places, made = cc._places(read), {}
    document.setdefault('materials', []).append({'name': 'vertex_colours', 'pbrMetallicRoughness': {'metallicFactor': 0., 'roughnessFactor': 1.}, 'doubleSided': True})
    for mesh, (_, index) in places.items():
        for p, _, first, count, _, _ in cc._primitives(read, mesh):
            primitive = document['meshes'][index]['primitives'][p]
            primitive['material'] = len(document['materials']) - 1
            if (index, first) not in made:
                blob.extend(b'\0' * (-len(blob) % 4))
                raw = _pack(FLOAT, [float(c) for rgb in (colours.get(mesh) or [(.72, .72, .72)] * (first + count))[first:first + count] for c in rgb])
                document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw), 'target': ARRAY_BUFFER})
                blob.extend(raw)
                document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': FLOAT, 'count': count, 'type': 'VEC3'})
                made[(index, first)] = len(document['accessors']) - 1
            primitive['attributes']['COLOR_0'] = made[(index, first)]
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob))


def _picture(read, skins, ratios, worlds, limit):
    """PNG of the mesh with the worst edge at that moment, from the front and the left, coloured by the largest stretch."""
    import look_mesh as lm
    from picture_compare import _beside, encode
    colours = dict((s.name, _colours(s, r, 'stretch', limit)) for s, r in zip(skins, ratios))
    points, triangles, paint = [], [], []
    worst = max(range(len(skins)), key=lambda k: max(ratios[k].values(), default=(1., 0)))
    for name, mesh in read['meshes'].items():
        if name != skins[worst].name:  # other meshes would hide it
            continue
        flat, first = cs._skinned(mesh, read['joints'], worlds), len(points)
        points += [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        paint += colours.get(name) or [(.72, .72, .72)] * (len(flat) // 3)
        index = mesh.get('triangles', [])
        triangles += [tuple(first + v for v in index[i:i + 3]) for i in range(0, len(index), 3)]
    model, blocks = lm.Model(points, triangles, vertex_colours=dict(enumerate(paint))), []
    for turn in (0, 90):
        view = lm.View(turn)
        left, bottom, right, top = lm.bounds(model, view)
        step = max((top - bottom) / 620., (right - left) / 620.)
        width, height = int((right - left) / step) + 18, int((top - bottom) / step) + 18
        drawing = lm.Drawing(model, view, left - 8 * step, top + 8 * step, step, width, height)
        values = lm.colours(drawing, .5)
        blocks.append([b''.join(bytes(p) if p else b'\xff\xff\xff' for p in values[k:k + width]) for k in range(0, len(values), width)])
    rows = _beside(blocks)
    return encode(len(rows[0]) // 3, rows)


# ---- the tool ---------------------------------------------------------------------------------------------------------

def _build(read, spec, times):
    matrices = []
    for _, _, worlds in times:
        matrices.append(dict((j, multiply(worlds.get(j, joint['world']), joint['inverse_bind'])) for j, joint in read['joints'].items()))
    names = spec['meshes'] or [n for n, m in read['meshes'].items() if m['skinned']]
    for k, name in enumerate(names):
        if name not in read['meshes'] or not read['meshes'][name]['skinned']:
            raise CompareRefused('meshes[%d]' % k, 'the file has no skinned mesh %s; it has: %s' % (
                name, ', '.join(n for n, m in read['meshes'].items() if m['skinned'])))
    places = [cs._skinned(read['meshes'][n], read['joints']) for n in names]
    size = max([max(p[k::3]) - min(p[k::3]) for p in places if p for k in range(3)] or [0.])
    return [Skin(n, read['meshes'][n], read['joints'], matrices, SHORT * size) for n in names if read['meshes'][n].get('triangles')]


def _look(skins, times, spec):
    ratios, listed, areas = [], [], []
    for skin in skins:
        ratio = skin.stretch()
        bad = dict((e, r) for e, r in ratio.items() if r[0] > spec['max_stretch'])
        worst = max(ratio.values(), default=(1., 0))
        opened, gap = skin.opened()
        entry = {'mesh': skin.name, 'vertices': len(skin.of), 'edges': len(skin.edges), 'bad_edges': len(bad),
                 'bad_share': round(len(bad) / max(1, len(skin.edges)), 5), 'largest_stretch': round(worst[0], 3)}
        if opened:
            entry['places_that_open'] = {'count': opened, 'widest': round(gap, 5)}
        listed.append(entry)
        ratios.append(ratio)
        areas += _areas(skin, bad, times)
    areas.sort(key=lambda a: -a['worst']['stretch'] * math.sqrt(a['bad_edges']))
    return ratios, listed, areas


def compact(value):
    """For the short reply: the meshes that tear, and each place in a few words."""
    out = dict((k, v) for k, v in value.items() if k not in ('settings', 'skin'))
    out['meshes'] = dict((m['mesh'], m['bad_edges']) for m in value['meshes'] if m['bad_edges'])
    out['areas'] = [{'mesh': a['mesh'], 'bad_edges': a['bad_edges'], 'centre': a['centre'], 'stretch': a['worst']['stretch'],
                     'between': [j['joint'] for j in a['pulled_apart_by']]} for a in value['areas']]
    return out


def run(args, runs, import_folder=None):
    """The weights_check reply (CompareRefused for a request or file refusal)."""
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
    read, source = load(spec['skin'], 'skin')
    data = load.data
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    if spec['colours'] not in (None, 'stretch') and spec['colours'] not in read['joints']:
        raise CompareRefused('colours', 'needs "stretch" or a joint: ' + ', '.join(sorted(read['joints'])[:80]))
    times, came, _ = cc._times(read, source, spec, load)
    count = sum(len(m['P']) // 3 for n, m in read['meshes'].items() if m['skinned'] and (not spec['meshes'] or n in spec['meshes']))
    asked = spec['fps']
    if args.get('fps') is None:
        for fps in cc.LOWER_FPS:
            if count * len(times) <= MAX_WORK:
                break
            spec['fps'] = fps
            times, came, _ = cc._times(read, source, spec, load)
    if count * len(times) > MAX_WORK:
        raise CompareRefused('', '%d vertices x times are more than %d: use fewer motions, a lower fps or fewer meshes' % (count * len(times), MAX_WORK))
    skins = _build(read, spec, times)
    if not skins:
        raise CompareRefused('meshes', 'no skinned mesh with triangles')
    ratios, listed, areas = _look(skins, times, spec)
    reply = {'ok': not areas, 'meshes': listed, 'areas_found': len(areas), 'areas': areas[:spec['areas']], 'times_checked': len(times), 'motions': came,
             'skin': source, 'settings': {'max_stretch': spec['max_stretch'], 'fps': spec['fps']}, 'started_houdini': False,
             'note': 'Metres and seconds; places are at rest. A bad edge grows past max_stretch times its length. stray_patch: the joint also works in a '
                     'larger, separate patch of the same piece, so this one is most likely a mistake. centre and radius of an area fit near and radius '
                     'of a rule. places_that_open: vertices that lie together at rest and part (lips do so on purpose).'}
    if spec['fps'] != asked:
        reply['note'] += ' The meshes are heavy, so fps was lowered from %g to %g.' % (asked, spec['fps'])
    files = []
    if spec['colours']:
        files.append((spec['colours'].replace(':', '_') + '_colours.glb', coloured(data, read, dict(
            (s.name, _colours(s, r, spec['colours'], spec['max_stretch'])) for s, r in zip(skins, ratios)))))
    if spec['picture']:
        worst = max(((r, k) for ratio in ratios for r, k in ratio.values()), default=(1., 0))[1]
        reply['picture_shows'] = {'mesh': skins[max(range(len(skins)), key=lambda k: max(ratios[k].values(), default=(1., 0)))].name, 'motion': times[worst][0], 'time': round(times[worst][1], 4)}
        reply['_picture'] = _picture(read, skins, ratios, times[worst][2], spec['max_stretch'])
    new = _fix(reply, read, data, skins, ratios, spec, times, began) if 'fix' in spec else None
    if new:
        files.insert(0, (spec['fix']['name'] + '.glb', new))
    if files:
        _save(reply, files, runs, args)
    return reply


def _fix(reply, read, data, skins, ratios, spec, times, began):
    from clothes_fix import write
    rest = dict((s.name, list(s.rest)) for s in skins)
    changed, report, counts = _repair(read, skins, spec, lambda: clock.monotonic() - began > SOLVE_SECONDS)
    if not changed:
        reply['fix'] = {'written': False, 'reason': 'nothing is worse than max_stretch, so nothing was changed' if reply['ok'] else 'no change made it better'}
        return None
    new = write(data, read, {'weights': changed, 'hidden': {}})
    again = cc._load(new)
    for name, mesh in read['meshes'].items():
        if (again['meshes'][name]['P'], again['meshes'][name]['triangles']) != (mesh['P'], mesh['triangles']):
            raise ValueError('the written file changed the shape of mesh ' + name)
    after = _build(again, spec, times)
    _, listed, areas = _look(after, times, spec)
    before_all, after_all = (sum(m['bad_edges'] for m in part) for part in (reply['meshes'], listed))
    if not spec['fix']['rules'] and after_all >= before_all:
        reply['fix'] = {'written': False, 'reason': 'no change made it better: the bend may need more joints or more faces there, or a rule'}
        return None
    moved = 0.
    for skin in after:
        was = rest[skin.name]
        old = next(s for s in skins if s.name == skin.name)
        moved = max([moved] + [math.dist(skin.rest[n], was[old.of[skin.members[n][0]]]) for n in range(len(skin.rows))])
    reply['fix'] = {'written': True, 'ok': not areas, 'weights': report, 'largest_move_at_rest': round(moved, 6), 'bad_edges': [before_all, after_all],
                    'after': [dict((k, m[k]) for k in ('mesh', 'bad_edges', 'bad_share', 'largest_stretch')) for m in listed], 'areas_left': areas[:spec['areas']]}
    if counts:
        reply['fix']['vertices_by_rule'] = counts
    warnings = []
    if moved > 1e-4:
        warnings.append('the file is not bound in its rest pose, so changed weights moved vertices at rest')
    if areas:
        warnings.append('places still stretch: give a rule for them (areas_left), or the shape needs more edge loops there')
    if warnings:
        reply['fix']['warnings'] = warnings
    reply['note'] += ' The top level describes the file as it was; fix describes the written file, read back.'
    return new


def _save(reply, files, runs, args):
    job = uuid.uuid4().hex
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    listed = []
    for name, data in files:
        with open(os.path.join(folder, name), 'xb') as out:
            out.write(data)
        listed.append({'file': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump(dict(listed[0], files=listed, request=args), out, indent=2)
    from file_export import deliver_exports
    reply.update(job=job, files=listed, use='{"job", "sha256"} is a source for weights_check, clothes_check, motion_check, compare_skinned and review_open; changed clothes and bodies meet differently in motion: clothes_check next')
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
