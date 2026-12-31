"""cord_motion: cords, ribbons, tassels and braids that swing while the character moves, as bones and animations in a new .glb.

Each cord gets a chain of bones along its middle (or a chain of joints the file already has is taken); the chain is solved as a thin elastic
rod against the moving body and the other cords (cord_solver.py), and every motion is written as an animation.  The solver works on the bones
themselves, so nothing is lost between what is solved and what a game shows.  The written file is read back and checked with clothes_check.
No Houdini, no job budget, no numpy.  Python 3 (parent).
"""
import hashlib
import json
import math
import os
import re
import time as clock
import uuid

import clothes_check as cc
import compare_skinned as cs
import cord_shape as shape
import cord_solver as solver
from compare_skinned import CompareRefused
from glb_io import decompose, inverse, multiply

RECORD = 'CORDS.json'
FPS = 30
CYCLES = re.compile(r'walk|run|jog|sprint|cycle|loop|idle|breath', re.IGNORECASE)
MAX_ITEMS, MAX_CORDS, MAX_LINKS, MAX_BONES = 16, 48, 24, 256
MAX_MOTIONS = 4
SECONDS = 170                          # the solver stops here: clients wait 300 s at most
LOOKS, STEPS = 120, 4                   # a second: how often contacts are looked for; short steps in each of these
SETTLE = 1.                             # s the cords hang in the first pose before a motion begins, half of it on the way there
ROUNDS = 6                              # of a loop, until its end meets its start
BLEND = .5                              # of a loop, from where on its end goes over into the round before
SEAM = .01                              # m: a loop whose cords come back this near is closed
TOUCH = .01                             # m: a piece this near a cord hangs on it
KEYS = {'skin', 'body', 'cords', 'chains', 'motions', 'joints', 'fps', 'loop', 'after', 'damping', 'friction', 'prefix', 'name'}
SHARED = {'stiffness', 'radius'}
CORD = {'mesh', 'materials', 'together', 'held', 'root', 'parent', 'links'} | SHARED
CHAIN = {'joint', 'to'} | SHARED
PREFIX = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,23}\Z')


# ---- request ---------------------------------------------------------------------------------------------------------

def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'body'} <= set(args) or not ('cords' in args or 'chains' in args):
        raise CompareRefused('', 'cord_motion takes skin, body, cords or chains, and optional ' + ', '.join(sorted(KEYS - {'skin', 'body', 'cords', 'chains'})))
    cords, chains = args.get('cords', []), args.get('chains', [])
    for where, items in (('cords', cords), ('chains', chains)):
        if not isinstance(items, list) or len(items) > MAX_ITEMS or (where in args and not items):
            raise CompareRefused(where, 'needs 1 to %d entries' % MAX_ITEMS)

    def common(item, here):
        return {'stiffness': cs._number(item.get('stiffness'), 0., 5., .06, here + '.stiffness'), 'radius': cs._number(item.get('radius'), .0005, .2, None, here + '.radius')}
    out = {'cords': [], 'chains': []}
    for k, item in enumerate(cords):
        here = 'cords[%d]' % k
        item = {'mesh': item} if isinstance(item, str) else item
        if not isinstance(item, dict) or 'mesh' not in item or set(item) - CORD:
            raise CompareRefused(here, 'needs a mesh name or {"mesh"} with optional ' + ', '.join(sorted(CORD - {'mesh'})))
        row = dict(cc._meshes([dict((key, item[key]) for key in ('mesh', 'materials') if key in item)], here)[0], **common(item, here))
        if type(item.get('together', False)) is not bool:
            raise CompareRefused(here + '.together', 'needs true or false')
        if item.get('held', 'start') not in ('start', 'both'):
            raise CompareRefused(here + '.held', 'needs start or both')
        root = item.get('root')
        if root is not None and (not isinstance(root, list) or len(root) != 3 or not all(type(v) in (int, float) and math.isfinite(v) and abs(v) < 1e4 for v in root)):
            raise CompareRefused(here + '.root', 'needs [x, y, z] in metres')
        if 'parent' in item and (not isinstance(item['parent'], str) or not cs.MESH_NAME.match(item['parent'])):
            raise CompareRefused(here + '.parent', 'needs the name of a joint of the skin')
        links = item.get('links')
        if links is not None and (type(links) is not int or not 2 <= links <= MAX_LINKS):
            raise CompareRefused(here + '.links', 'needs a whole number from 2 to %d' % MAX_LINKS)
        out['cords'].append(dict(row, together=item.get('together', False), both=item.get('held') == 'both', root=root, parent=item.get('parent'), links=links))
    for k, item in enumerate(chains):
        here = 'chains[%d]' % k
        item = {'joint': item} if isinstance(item, str) else item
        if not isinstance(item, dict) or 'joint' not in item or set(item) - CHAIN:
            raise CompareRefused(here, 'needs the name of the first swinging joint or {"joint"} with optional ' + ', '.join(sorted(CHAIN - {'joint'})))
        for key in ('joint', 'to'):
            if key in item and (not isinstance(item[key], str) or not cs.MESH_NAME.match(item[key])):
                raise CompareRefused(here + '.' + key, 'needs the name of a joint of the skin')
        out['chains'].append(dict(common(item, here), joint=item['joint'], to=item.get('to')))
    motions = args.get('motions', ['walk', 'squat'])
    if not isinstance(motions, list) or not 1 <= len(motions) <= MAX_MOTIONS:
        raise CompareRefused('motions', 'needs 1 to %d motions' % MAX_MOTIONS)
    prefix, name = args.get('prefix', 'cord'), args.get('name', 'cord_motion')
    if not isinstance(prefix, str) or not PREFIX.match(prefix):
        raise CompareRefused('prefix', 'needs 1 to 24 letters, digits or _ not starting with a digit')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    base = cc.validate(dict({'skin': args['skin'], 'body': args['body'], 'clothes': ['x'], 'motions': motions, 'fps': cs._number(args.get('fps'), 12., 60., float(FPS), 'fps')},
                            **({'joints': args['joints']} if 'joints' in args else {})))
    if type(args.get('loop', False)) is not bool:
        raise CompareRefused('loop', 'needs true or false')
    return dict(out, base=base, loop=args.get('loop'), after=cs._number(args.get('after'), 0., 3., 0., 'after'), prefix=prefix, name=name,
                damping=cs._number(args.get('damping'), 0., 20., 1.5, 'damping'), friction=cs._number(args.get('friction'), 0., 2., .3, 'friction'))


def tool_schema():
    check = cc.tool_schema()['properties']
    joint = {'type': 'string', 'maxLength': 128}

    def number(low, high, text, default=None):
        return dict({'type': 'number', 'minimum': low, 'maximum': high, 'description': text}, **({} if default is None else {'default': default}))
    shared = {'stiffness': number(0, 5, 'm: a level piece this long sags by an eighth of its length at its end; limp thread .02, cord .06, plaited hair .1, leather or wire .3', .06),
              'radius': number(.0005, .2, 'm the middle line keeps from the body; default from the mesh (half the thickness of a flat ribbon)')}
    return {'type': 'object', 'required': ['skin', 'body'], 'additionalProperties': False, 'properties': {
        'skin': check['skin'],
        'body': dict(check['body'], description='what the cords must stay outside of: the body and the clothes they lie on'),
        'cords': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ITEMS, 'description': 'meshes without swinging bones: every long thin connected piece becomes a cord with bones of its own; short '
                  'pieces that touch a cord (a bead, a metal tip) hang on it, others stay as they are',
                  'items': {'oneOf': [joint, {'type': 'object', 'required': ['mesh'], 'additionalProperties': False, 'properties': dict({
                      'mesh': joint, 'materials': {'type': 'array', 'items': joint, 'minItems': 1, 'maxItems': 32, 'description': 'only the faces with these materials'},
                      'together': {'type': 'boolean', 'default': False, 'description': 'all pieces are one cord: the strands of a braid, a tassel'},
                      'held': {'type': 'string', 'enum': ['start', 'both'], 'default': 'start', 'description': 'both: the other end is fixed too, each end to the joint it follows'},
                      'root': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3, 'description': 'a place near the held end at rest; default: the higher end'},
                      'parent': dict(joint, description='the joint the cord hangs from; default: the one its held end follows most'),
                      'links': {'type': 'integer', 'minimum': 2, 'maximum': MAX_LINKS, 'description': 'bones along each cord; default by length, 4 to 10'}}, **shared)}]}},
        'chains': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ITEMS, 'description': 'chains of joints the file already has (character_rig bind chains): the first joint that swings, or {"joint", "to": last one}',
                   'items': {'oneOf': [joint, {'type': 'object', 'required': ['joint'], 'additionalProperties': False, 'properties': dict({'joint': joint, 'to': joint}, **shared)}]}},
        'motions': dict(check['motions'], maxItems=MAX_MOTIONS, default=['walk', 'squat'], description='as motions of clothes_check; each becomes an animation of the new file'),
        'joints': check['joints'], 'fps': number(12, 60, 'keys per second of the animations', FPS),
        'loop': {'type': 'boolean', 'description': 'whether a motion that ends as it began is played round and round, so that the cords must close too; default: by its name and whether it is on the move at its ends'},
        'after': number(0, 3, 's added to a motion that is no loop: the last pose is held while the cords come to rest', 0),
        'damping': number(0, 20, 'per second: higher comes to rest sooner', 1.5),
        'friction': number(0, 2, 'on the body: higher slides less', .3),
        'prefix': {'type': 'string', 'pattern': PREFIX.pattern, 'default': 'cord', 'description': 'the new bones are <prefix>_<cord>_<link>'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'cord_motion', 'description': 'name of the new .glb, without .glb'}}}


# ---- what swings -----------------------------------------------------------------------------------------------------

def _strongest(rows):
    total = {}
    for pairs in rows:
        for joint, w in pairs:
            total[cc._name(joint)] = total.get(cc._name(joint), 0.) + w
    return max(sorted(total), key=total.get)


def _of_mesh(read, item, here, number, spec, warnings):
    """([cord], {mesh: {vertex: [(joint, weight)]}}) of one entry of cords."""
    part = cc.Part(read, [item], here)
    mesh = item['mesh']
    if not read['meshes'][mesh]['skinned']:
        raise CompareRefused(here + '.mesh', 'mesh %s has no skin: character_rig with bind follow or rigid gives it one' % mesh)
    if max(math.dist(a, row[0]) for a, row in zip(part.rest, part.rows)) > 1e-3:
        raise CompareRefused('skin', 'the file is not bound in its rest pose, which this tool needs')
    places, triangles, of = shape.welded(part.rest, part.surface.triangles)
    own = [[] for _ in places]
    for v, k in enumerate(of):
        own[k].append(v)
    groups = shape.pieces(len(places), triangles)
    if item['together']:
        groups = [sorted(k for g in groups for k in g)]
    cords, short, rows = [], [], {}
    for group in groups:
        found = shape.middle(places, triangles, group, item['together'], item['root'])
        if found is None or found[0].length < shape.THIN * found[2]:
            short.append(group)
            continue
        line, along, width = found
        links = item['links'] or min(10, max(4, round(line.length / max(.035, 1.5 * width))))
        if len(cords) + number >= MAX_CORDS:
            raise CompareRefused(here, 'more than %d cords in all: name fewer meshes, or together for the strands of one' % MAX_CORDS)
        thick = shape.thickness(places, along, line, links)
        label = '%s_%d' % (spec['prefix'], number + len(cords) + 1)
        ends = [[part.rows[v][1] for k in group if near(along[k]) for v in own[k]] for near in (lambda a: a <= .1 * line.length, lambda a: a >= .9 * line.length)]
        parent = item['parent'] or _strongest(ends[0])
        if parent not in read['joints']:
            raise CompareRefused(here + '.parent', 'the skin has no joint ' + parent)
        names = ['%s_%d' % (label, k + 1) for k in range(links)]
        cords.append({'label': label, 'mesh': mesh, 'line': line, 'names': names, 'parent': parent, 'end': _strongest(ends[1]) if item['both'] else None, 'new': True, 'extra': [],
                      'points': [line.place(line.length * k / links) for k in range(links + 1)], 'radius': [item['radius'] or r for r in thick[0]], 'sides': None if item['radius'] else thick[1],
                      'stiffness': item['stiffness']})
        for k in group:
            row = [(parent if bone < 0 else names[bone], w) for bone, w in shape.shares(along[k], line.length, links)]
            if item['both'] and along[k] > line.length * (1 - .5 / links):          # the held end goes with what holds it
                give = along[k] / line.length * links - links + .5
                row = [(j, w * (1 - min(give, 1.))) for j, w in row if w * (1 - min(give, 1.)) > 1e-6] + [(cords[-1]['end'], min(give, 1.))]
                merged = {}
                for j, w in row:
                    merged[j] = merged.get(j, 0.) + w
                row = sorted(merged.items())
            for v in own[k]:
                rows[part.origin[v][1]] = row
    if not cords:
        raise CompareRefused(here, 'mesh %s has no long thin piece (longer than %g times its width); for a braid of several strands use together, for wide cloth cloth_motion_job' % (mesh, shape.THIN))
    carried = 0
    for group in short:
        best = None
        for cord in cords:
            for k in group:
                a, far = cord['line'].along(places[k])
                inner = min(max(a, 0.), cord['line'].length)
                far = math.dist(places[k], cord['line'].place(inner)) - max(cord['radius'])
                if best is None or far < best[0]:
                    best = far, cord, inner
        if best[0] <= TOUCH:
            cord, links = best[1], len(best[1]['names'])
            segment = min(links - 1, int(best[2] / cord['line'].length * links))
            bone, one, other = cord['names'][segment], cord['points'][segment], cord['points'][segment + 1]
            carried += 1
            centre = [(min(places[k][n] for k in group) + max(places[k][n] for k in group)) / 2 for n in range(3)]
            size = math.dist(one, other)
            share = sum((c - a) * (b - a) for a, b, c in zip(one, other, centre)) / size ** 2
            far = sorted(math.dist(places[k], centre) for k in group)
            cord['extra'].append((segment, share, far[int(.9 * (len(far) - 1))]))
            for k in group:
                for v in own[k]:
                    rows[part.origin[v][1]] = [(bone, 1.)]
    if len(short) > carried:
        warnings.append('%s: %d short pieces touch no cord and stay as they are' % (mesh, len(short) - carried))
    return cords, {mesh: rows}, carried


def _of_chain(read, item, here, taken):
    """A cord made of joints of the file."""
    joints, below = read['joints'], {}
    by_node = dict((j['node'], n) for n, j in joints.items())
    above_of = dict((n, by_node.get(read['parents'].get(j['node']))) for n, j in joints.items())
    for name, up in above_of.items():
        below.setdefault(up, []).append(name)
    for key in ('joint', 'to'):
        if item[key] and item[key] not in joints:
            raise CompareRefused(here + '.' + key, 'the skin has no joint ' + item[key])
    if above_of[item['joint']] is None:
        raise CompareRefused(here + '.joint', '%s hangs from no other joint, so nothing would move it' % item['joint'])
    names = [item['joint']]
    if item['to']:
        names = [item['to']]
        while names[0] != item['joint']:
            up = above_of[names[0]]
            if up is None:
                raise CompareRefused(here + '.to', '%s does not lie below %s' % (item['to'], item['joint']))
            names.insert(0, up)
    else:
        while below.get(names[-1]):
            if len(below[names[-1]]) > 1:
                raise CompareRefused(here + '.to', 'the chain parts at %s into %s: name the last joint' % (names[-1], ', '.join(sorted(below[names[-1]])[:8])))
            names.append(below[names[-1]][0])
    if len(names) > MAX_LINKS or taken & set(names):
        raise CompareRefused(here, 'has more than %d joints' % MAX_LINKS if len(names) > MAX_LINKS else 'shares joints with another chain')
    points = [tuple(joints[n]['world'][12:15]) for n in names]
    near = []                                                   # vertices that follow the chain more than anything else
    meshes = {}
    for mesh, value in read['meshes'].items():
        if value['skinned']:
            for v, pairs in enumerate(value['influences']):
                if pairs and max(sorted(pairs), key=pairs.get) in names:
                    near.append((max(sorted(pairs), key=pairs.get), tuple(value['P'][3 * v:3 * v + 3])))
                    meshes[mesh] = meshes.get(mesh, 0) + 1
    last = [p for j, p in near if j == names[-1]]
    if len(points) > 1:
        way = [b - a for a, b in zip(points[-2], points[-1])]
        size = math.sqrt(sum(v * v for v in way)) or 1.
        way = [v / size for v in way]
        reach = max([sum((a - b) * c for a, b, c in zip(p, points[-1], way)) for p in last] or [0.])
        points.append(tuple(a + (reach if reach > .2 * size else size) * b for a, b in zip(points[-1], way)))
    elif last:
        points.append(max(last, key=lambda p: math.dist(p, points[0])))
    else:
        raise CompareRefused(here + '.joint', 'one joint without vertices has no direction')
    if min(math.dist(a, b) for a, b in zip(points, points[1:])) < 1e-4:
        raise CompareRefused(here, 'two joints of the chain are at the same place')
    line = shape.Line(points)
    off = sorted(math.dist(p, line.place(min(max(line.along(p)[0], 0.), line.length))) for _, p in near)
    radius = item['radius'] or (min(.2, max(.0005, off[int(.7 * (len(off) - 1))])) if off else .01)
    return {'label': item['joint'], 'mesh': None, 'follow': meshes, 'line': line, 'names': names, 'parent': above_of[item['joint']], 'end': None, 'new': False, 'points': points,
            'radius': [radius] * len(points), 'sides': None, 'extra': [], 'stiffness': item['stiffness']}


# ---- the moving body -------------------------------------------------------------------------------------------------

def _mix(a, b, t):
    return tuple(x + t * (y - x) for x, y in zip(a, b))


class Track(object):
    """One motion in time: at rest until -SETTLE, in the first pose from -SETTLE / 2 on, the motion from 0, a loop again and again."""

    def __init__(self, times, loop):
        self.times, self.loop, self.span = [t - times[0] for t in times], loop, times[-1] - times[0]
        self.hint = 0

    def at(self, t):
        """(pose, pose, share); pose -1 is the rest pose"""
        if t < 0. or self.span <= 0.:
            s = min(1., max(0., (t + SETTLE) / (SETTLE / 2)))
            return -1, 0, s * s * (3. - 2. * s)
        t = t % self.span if self.loop else min(t, self.span)
        k, times = self.hint, self.times
        if not times[k] <= t:
            k = 0
        while k + 2 < len(times) and times[k + 1] <= t:
            k += 1
        self.hint = k
        return k, k + 1, (t - times[k]) / (times[k + 1] - times[k])


class Body(object):
    """The faces the cords can reach, as cord_solver.World looks at them."""

    def __init__(self, part, triangles):
        used = sorted(set(v for t in triangles for v in t))
        number = dict((v, k) for k, v in enumerate(used))
        self.rows, self.rest = [part.rows[v] for v in used], [part.rest[v] for v in used]
        self.surface = cc.Surface(self.rest, [tuple(number[v] for v in t) for t in triangles])
        self.cell = max(1.5 * self.surface.edge, .02)

    def take(self, read, worlds, track):
        self.poses, self.track = [], track
        for frame in worlds:
            matrices = cc._Matrices(read, frame)
            self.poses.append([cc._place(p, pairs, matrices) for p, pairs in self.rows])
        self.poses.append(self.rest)                         # pose -1
        self.speeds = {}

    def place(self, t, boxes):
        if t is None:
            self.surface.place(self.rest, self.cell)
            return
        a, b, s = self.track.at(t)
        P = [(p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1]), p[2] + s * (q[2] - p[2])) for p, q in zip(self.poses[a], self.poses[b])]
        near = set()
        slack = self.surface.edge                             # a face whose corners all lie outside may still reach in
        for (x, y, z), (u, v, w) in boxes:
            x, y, z, u, v, w = x - slack, y - slack, z - slack, u + slack, v + slack, w + slack
            near.update(k for k, p in enumerate(P) if x < p[0] < u and y < p[1] < v and z < p[2] < w)
        self.surface.place(P, self.cell, [t for t, (i, j, k) in enumerate(self.surface.triangles) if i in near or j in near or k in near])

    def speed(self, t):
        a, b, _ = self.track.at(t)
        if a not in self.speeds:
            took = SETTLE / 3 if a < 0 else self.track.times[b] - self.track.times[a]
            self.speeds[a] = max(math.dist(p, q) for p, q in zip(self.poses[a], self.poses[b])) / took
        return self.speeds[a]

    def nearest(self, p, reach):
        got = self.surface.nearest(p, reach)
        if got is None or not got[3]:
            return None
        far, t, bary, side = got
        q = self.surface.point(t, bary)
        out = tuple(side * (a - b) / far for a, b in zip(p, q)) if far > 1e-6 else self.surface.normal(t)
        return q, out, side * far, t, bary

    def held(self, got, t, dt):
        """(place on the skin at t, its way until t + dt, the way out)"""
        ends = []
        for time in (t, t + dt - 1e-9):                      # just before the end: a loop must not be back at its start
            a, b, s = self.track.at(time)
            one, two = self.poses[a], self.poses[b]
            corners = [_mix(one[v], two[v], s) for v in self.surface.triangles[got[3]]]
            ends.append([sum(w * c[n] for w, c in zip(got[4], corners)) for n in range(3)])
        return ends[0], [b - a for a, b in zip(*ends)], got[1]


def _reached(part, cords, read, times):
    """The faces of the body that come near a cord at some time."""
    found = set()
    some = times[::max(1, len(times) // 24)]
    for matrices, carried in [(cc.rest_matrices(read), None)] + [(cc._Matrices(read, worlds), worlds) for _, _, worlds in some]:
        P = part.pose(matrices)
        for cord in cords:
            root, reach = cord['points'][0], cord['line'].length + max(cord['radius']) + .12
            if carried:
                root = cc._place(root, ((cord['parent'], 1.),), matrices)
            x, y, z = root
            reach *= reach
            found.update(v for v, p in enumerate(P) if (p[0] - x) ** 2 + (p[1] - y) ** 2 + (p[2] - z) ** 2 < reach)
    return [t for t in part.surface.triangles if t[0] in found or t[1] in found or t[2] in found]


# ---- one motion ------------------------------------------------------------------------------------------------------

def _rigid(turn, was, now):
    """The matrix that turns about the place was and brings it to now."""
    columns = [solver.turned(turn, axis) for axis in ((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))]
    moved = [sum(columns[c][r] * was[c] for c in range(3)) for r in range(3)]
    return columns[0] + (0.,) + columns[1] + (0.,) + columns[2] + (0.,) + tuple(b - a for a, b in zip(moved, now)) + (1.,)


def _is_loop(label, samples, asked):
    """A walk ends in the pose it began with and is on the move there; a jump ends as it began too, but standing still."""
    first, last = samples[0][2], samples[-1][2]
    away = lambda a, b: max(abs(x - y) for name in a for x, y in zip(a[name], b[name]))
    if asked is False or len(samples) < 4 or away(first, last) > 1e-3:
        return False
    if asked or CYCLES.search(label):
        return True
    steps = [away(a[2], b[2]) / (b[1] - a[1]) for a, b in zip(samples, samples[1:])]
    return min(steps[0], steps[-1]) > .15 * max(steps)


def _longer(samples, seconds, fps):
    """The last pose held for some seconds."""
    label, last, worlds = samples[-1]
    return samples + [(label, last + (k + 1) / fps, worlds) for k in range(round(seconds * fps))]


def _solve(read, cords, body, samples, loop, spec, late):
    """(worlds of every joint of the cords at each sample, facts)"""
    track = Track([t for _, t, _ in samples], loop)
    if body:
        body.take(read, [worlds for _, _, worlds in samples], track)
    joints = {}
    for name in set(c['parent'] for c in cords) | set(c['end'] for c in cords if c['end']):
        back, rows = inverse(read['joints'][name]['world']), []
        for _, _, worlds in samples:
            m = multiply(worlds[name], back)
            part = decompose(m, 1e-3)
            if part is None:
                raise CompareRefused('motions', 'joint %s is sheared in this motion' % name)
            rows.append((m, tuple(part['rotation'])))
        joints[name] = rows + [(cs.IDENTITY, (0., 0., 0., 1.))]
    apply = lambda m, p: tuple(m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r] for r in range(3))
    held = [([apply(m, c['points'][0]) for m, _ in joints[c['parent']]], [q for _, q in joints[c['parent']]],
             [apply(m, c['points'][-1]) for m, _ in joints[c['end']]] if c['end'] else None) for c in cords]

    def roots(t):
        a, b, s = track.at(t)
        return [(_mix(p[a], p[b], s), solver.between(q[a], q[b], s), _mix(e[a], e[b], s) if e else None) for p, q, e in held]
    rods = [solver.Cord(c['points'], c['radius'], c['stiffness'], bool(c['end']), c['sides'], c['extra']) for c in cords]
    world = solver.World(rods, roots, body, damping=spec['damping'], friction=spec['friction'])
    world.run(-SETTLE, 0., int(SETTLE * LOOKS), STEPS)
    state = lambda: [list(zip(r.X, r.Y, r.Z)) for r in rods]
    settled, rounds, best, before = state(), 0, None, None
    while True:
        shots, start = [state()], rounds * track.span
        world.damping = spec['damping'] if rounds < 2 else max(spec['damping'], 1.) * 1.5 ** (rounds - 1)
        world.touched = [0] * len(rods)
        for a, b in zip(track.times, track.times[1:]):
            world.run(start + a, start + b, max(1, round((b - a) * LOOKS)), STEPS)
            shots.append(state())
            if late():
                raise CompareRefused('motions', 'the time ran out: use fewer cords, links or motions, or a lighter body')
        rounds += 1
        if not loop:
            break
        if before:
            seam = max(math.dist(p, q) for one, two in zip(shots[0], shots[-1]) for p, q in zip(one, two))
            if best is None or seam < best[0]:
                best = seam, before, shots, world.damping
            if seam < SEAM or rounds == ROUNDS:
                break
        before = shots
    if loop:                                                  # the end goes over into the round before, whose end is the start of this one
        seam, before, shots, damped = best
        for n, t in enumerate(track.times):
            s = min(1., max(0., (t / track.span - BLEND) / (1. - BLEND)))
            s = s * s * (3. - 2. * s)
            shots[n] = [[_mix(p, q, s) for p, q in zip(*rows)] for rows in zip(shots[n], before[n])]
        for n, shot in enumerate(shots):                      # that may have put a cord a little into the body
            for rod, row in zip(rods, shot):
                rod.X, rod.Y, rod.Z = ([p[k] for p in row] for k in range(3))
            world.tidy(track.times[n] if n + 1 < len(shots) else 0.)
            shots[n] = state()
    sunk = [0] * len(cords)                                    # samples at which the held end itself is in the body: no solver can help that
    if body:
        for n, t in enumerate(track.times):
            t = min(t, track.span - 1e-9) if loop else t
            ends = [place for place, _, _ in roots(t)]
            body.place(t, [([v - .06 for v in p], [v + .06 for v in p]) for p in ends])
            for c, p in enumerate(ends):
                got = (c, 0) not in world.skipped and body.nearest(p, .05)
                sunk[c] += bool(got and got[2] < 0.)
    placed, facts = {}, []
    for c, (cord, rod) in enumerate(zip(cords, rods)):
        twist, moves, bent = 0., 0., [[] for _ in cord['names']]
        for n, shot in enumerate(shots):
            rod.X, rod.Y, rod.Z = ([p[k] for p in shot[c]] for k in range(3))
            matrix, turn = joints[cord['parent']][n]
            turns = rod.frames(turn)
            if cord['end']:
                x, y, z, w = solver.times(joints[cord['end']][n][1], tuple(-v for v in turns[-1][:3]) + (turns[-1][3],))
                way = solver.turned(turns[-1], rod.along[-1])
                angle = 2 * math.atan2(x * way[0] + y * way[1] + z * way[2], w)
                twist = angle + 2 * math.pi * round((twist - angle) / (2 * math.pi))       # no jump between two samples
                count = len(turns)
                for k in range(count):
                    a, d = twist * (k + .5) / count / 2, solver.turned(turns[k], rod.along[k])
                    turns[k] = solver.times(tuple(math.sin(a) * v for v in d) + (math.cos(a),), turns[k])
            for k, name in enumerate(cord['names']):
                rest = read['joints'][name]['world'] if not cord['new'] else _rest(cord['points'][k])
                bent[k].append(multiply(_rigid(turns[k], cord['points'][k], shot[c][k]), rest))
            moves = max(moves, math.dist(shot[c][-1], apply(matrix, cord['points'][-1])))
        placed.update(zip(cord['names'], bent))
        first = apply(joints[cord['parent']][0][0], cord['points'][-1])
        facts.append({'tip_moves': round(moves, 4), 'hangs_lower': round(math.dist(settled[c][-1], first), 4), 'touches_body': bool(world.touched[c]), 'held_end_in_body': sunk[c]})
    through = _between(rods, shots, world)
    return placed, facts, dict({'loop': loop}, **({'rounds': rounds, 'seam': round(seam, 4), 'damping': round(damped, 2)} if loop else {}), **({'cords_overlap': through} if through else {}))


def _rest(p):
    return cs.IDENTITY[:12] + tuple(p) + (1.,)


def _between(rods, shots, world):
    """How far cords go into each other in what is written: {'deepest', 'times'} or None."""
    deepest, times = 0., 0
    for shot in shots:
        for rod, row in zip(rods, shot):
            rod.X, rod.Y, rod.Z = ([p[k] for p in row] for k in range(3))
        most = max([wide - solver.gap(rods[i], k, rods[j], m)[0] for (i, k, j, m), wide in world.rest_gap.items()] or [0.])
        times += most > .001
        deepest = max(deepest, most)
    return {'deepest': round(deepest, 4), 'times': times} if times else None


# ---- the tool --------------------------------------------------------------------------------------------------------

def _look(read, spec, meshes, times):
    """What clothes_check finds for the cords in these poses."""
    ask = dict(spec['base'], clothes=[{'mesh': m, 'materials': None, 'rigid': False, 'change_own_bones': False} for m in meshes])
    body, clothes, ready = cc._model(read, ask)
    step = max(1, math.ceil(cc._work(body, clothes, times) / cc.MAX_WORK))
    some = times[::step]
    found, _ = cc._scan(read, body, clothes, some, ready)
    listed, _ = cc._report(body, clothes, found, ask['tolerance'])
    return found, cc._passed(clothes, found, ask['tolerance']), listed, len(some)


def _crowded(cords, warnings):
    """Cords that run inside each other along most of their length are strands of one."""
    for i, one in enumerate(cords):
        for other in cords[i + 1:]:
            if one['mesh'] and one['mesh'] == other['mesh']:
                near = [math.dist(p, other['line'].place(min(max(other['line'].along(p)[0], 0.), other['line'].length))) < max(one['radius']) + max(other['radius']) for p in one['points']]
                if sum(near) > .6 * len(near):
                    warnings.append('%s and %s of mesh %s lie side by side all along: if they are strands of one braid, set together true' % (one['label'], other['label'], one['mesh']))
                    return


def run(args, runs, import_folder=None):
    spec, began = validate(args), clock.monotonic()
    late = lambda: clock.monotonic() - began > SECONDS

    def load(source, where, triangles=True):
        data, label = cs.source_bytes(source, where, runs, import_folder)
        load.data = data
        try:
            return cc._load(data), {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
        except (ValueError, KeyError, IndexError, TypeError) as error:
            if isinstance(error, CompareRefused):
                raise
            raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
    load.runs, load.folder = runs, import_folder
    read, skin = load(spec['base']['skin'], 'skin')
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    part = cc.Part(read, spec['base']['body'], 'body')
    cords, changed, warnings, carried = [], {}, [], 0
    for k, item in enumerate(spec['cords']):
        here = 'cords[%d]' % k
        made, rows, hung = _of_mesh(read, item, here, len(cords), spec, warnings)
        for mesh, some in rows.items():
            if set(some) & set(changed.get(mesh, ())):
                raise CompareRefused(here, 'names faces of mesh %s that another entry has already' % mesh)
            changed.setdefault(mesh, {}).update(some)
        cords, carried = cords + made, carried + hung
    for k, item in enumerate(spec['chains']):
        cords.append(_of_chain(read, item, 'chains[%d]' % k, set(n for c in cords for n in c['names'])))
    swinging = set(n for c in cords for n in c['names'])
    if len(swinging) > MAX_BONES:
        raise CompareRefused('cords', '%d bones, at most %d: use fewer links' % (len(swinging), MAX_BONES))
    for cord in cords:
        if cord['parent'] in swinging or cord['end'] in swinging:
            raise CompareRefused('cords', '%s hangs from a joint of another swinging chain: solve one after the other' % cord['label'])
    if set(cc._name(j) for _, pairs in part.rows for j, _ in pairs) & swinging:
        raise CompareRefused('body', 'the body follows joints that shall swing: name only the meshes the cords must stay outside of')
    _crowded(cords, warnings)
    times, came, _ = cc._times(read, skin, spec['base'], load)
    needed = part.needs() | set(c['parent'] for c in cords) | set(c['end'] for c in cords if c['end'])
    missing = sorted(needed - set.intersection(*[set(worlds) for _, _, worlds in times]))
    if missing:
        raise CompareRefused('motions', 'a motion lacks joints that are needed: ' + ', '.join(missing[:16]))
    near = _reached(part, cords, read, times)
    body = Body(part, near) if near else None
    motions, solved, first = [], [], 0
    for motion in came:
        samples = times[first:first + motion['times']]
        first += motion['times']
        loop, started = _is_loop(motion['label'], samples, spec['loop']), clock.monotonic()
        if not loop:
            samples = _longer(samples, spec['after'], spec['base']['fps'])
        placed, facts, said = _solve(read, cords, body, samples, loop, spec, late)
        motions.append({'name': '%s_%s' % (motion['label'].replace(' ', '_'), spec['prefix']), 'samples': samples, 'placed': placed})
        solved.append((dict({'label': motion['label'], 'times': len(samples), 'solve_seconds': round(clock.monotonic() - started, 1)}, **said), facts))
    from chain_glb import written
    rows = {}
    for mesh, some in changed.items():
        joints, weights = [], {}
        for v, pairs in enumerate(read['meshes'][mesh]['influences']):
            pairs = some.get(v) or sorted(pairs.items(), key=lambda p: (-p[1], p[0]))
            pairs = sorted(pairs, key=lambda p: -p[1])[:4]
            total = sum(w for _, w in pairs) or 1.
            for joint, _ in pairs:
                if joint not in joints:
                    joints.append(joint)
            weights[v] = [(joint, w / total) for joint, w in pairs]
        number = dict((j, k) for k, j in enumerate(joints))
        rows[mesh] = joints, dict((v, [(number[j], w) for j, w in row]) for v, row in weights.items())
    new = [c for c in cords if c['new']]
    try:
        data, names = written(read, [{'parent': c['parent'], 'names': c['names'], 'rests': [_rest(p) for p in c['points'][:-1]]} for c in new], rows, spec['prefix'] + '_skin', motions)
    except ValueError as error:
        raise CompareRefused('prefix', str(error))
    # the file as it is on disk, played and looked at
    from cloth_motion import _animated_times
    again = cc._load(data)
    taken = set(item['mesh'] for item in spec['base']['body'])
    meshes = [m for m in dict.fromkeys(list(changed) + [m for c in cords if not c['new'] for m in c['follow']]) if m not in taken][:cc.MAX_MESHES]
    checked = {}
    if meshes:
        before, after = _look(read, spec, meshes, times), _look(again, spec, meshes, _animated_times(again, names))
        checked = {'before': cc._count(before[0]), 'after': dict(cc._count(after[0]), ok=after[1], times=after[3], clothes=[c for c in after[2]])}
        if not after[1]:
            warnings.append('something of a cord still goes into the body: look at after.clothes[].where, or at the page of motion_view. A larger radius, more links or a higher fps help; what is in the body at '
                            'rest already has to be modelled outside first')
    listed = []
    for c, cord in enumerate(cords):
        facts = [f[c] for _, f in solved]
        row = {'cord': cord['label'], 'mesh': cord['mesh'] or sorted(cord['follow']), 'parent': cord['parent'], 'length': round(cord['line'].length, 4), 'bones': len(cord['names']),
               'radius': round(max(cord['radius']), 4), 'tip_moves': max(f['tip_moves'] for f in facts), 'hangs_lower': max(f['hangs_lower'] for f in facts),
               'touches_body': any(f['touches_body'] for f in facts)}
        if any(f['held_end_in_body'] for f in facts):
            row['held_end_in_body'] = sum(f['held_end_in_body'] for f in facts)
            warnings.append('%s: its held end goes into the body itself at %d times (a thigh that comes up over a belt, say), which swinging cannot avoid: another parent, or a place farther out' % (
                cord['label'], row['held_end_in_body']))
        if cord['sides']:
            row['flat'] = True
        if cord['end']:
            row['end'] = cord['end']
        listed.append(row)
        if row['hangs_lower'] > .3 * cord['line'].length:
            warnings.append('%s hangs %.3f m away from where it is modelled: raise stiffness when it should keep its shape' % (cord['label'], row['hangs_lower']))
    for said, _ in solved:
        if said.get('seam', 0.) > .02:
            warnings.append('%s: after %d rounds the cords come back %.3f m beside their start; from the middle of the loop on they go over into the round before. More damping closes it better' % (said['label'], said['rounds'], said['seam']))
    job, name = uuid.uuid4().hex, spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(data)
    digest = hashlib.sha256(data).hexdigest()
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(data), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    reply = dict({'written': True, 'ok': checked['after']['ok'] if checked else None, 'job': job, 'file': name, 'sha256': digest, 'bytes': len(data), 'animations': names, 'cords': listed,
                  'pieces_carried': carried, 'motions': [m for m, _ in solved], 'skin': skin}, **checked)
    reply.update(warnings=warnings, seconds=round(clock.monotonic() - began, 1), started_houdini=False,
                 note='Metres and seconds. tip_moves: farthest the free end gets from where it would be without swinging; hangs_lower: how far it settles from the modelled place; before and after count '
                      'vertices as clothes_check does, after from the written file, also halfway between its keys.',
                 use='{"job", "sha256"} of this reply is a source for motion_check, clothes_check and picture_compare; to show the user, send look to motion_view. In a game play the animations, or swing the bones '
                     'with the spring bones of the engine')
    if meshes:
        reply['look'] = {'skin': {'job': job, 'sha256': digest}, 'body': args['body'], 'clothes': meshes, 'motions': [{'animation': n} for n in names]}
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
