"""motion_sound: a WAV of what bells and hanging ornaments sound like while a character moves.  No Houdini, no recordings.

Each item hangs on a cord from a joint of a skinned .glb.  Its swing is worked out in small steps from the motion of the joint; the
ball in a bell strikes the shell, tags and plates that hang in a row strike each other, and clothes push them without a sound.  Time and
speed of every hit make the sound (sound_tone.py).  Instead of a joint an item can bring its hits, from any other simulation.
The page lets a person change material and form by ear.  Nothing is changed.  Python 3 (parent).
"""
import bisect
import hashlib
import json
import math
import os
import re
import struct

import clothes_check as cc
import compare_skinned as cs
import motion_presets as presets
import sound_tone
from compare_skinned import CompareRefused
from glb_io import inverse, multiply
from uv_view import PAGES, show
from view_page import page, read_asset

KEYS = {'skin', 'motions', 'joints', 'items', 'clothes', 'seconds', 'fps', 'ground', 'jolt', 'even', 'open'}
SWING = {'joint', 'at', 'kind', 'count', 'cord', 'gap', 'facing'}
ITEM = SWING | {'name', 'hits', 'sound', 'volume', 'pan'}
KINDS, GROUND = ('bell', 'pieces'), ('auto', 'keep', 'off')
MAX_ITEMS, MAX_MOTIONS, MAX_SECONDS, MAX_HITS, MAX_PIECES = 8, 4, 30, 5000, 6
MAX_WORK = 480             # hanging things x seconds
RATE = 4800                # steps per second of the swing
SETTLE = 1.                # seconds they hang still before the motion starts
SOFTEST = .01              # m/s; slower contacts make no sound
LOUDEST = 10. ** (-3. / 20.)
CELL, BESIDE = .012, .06   # metres: grid of the clothes behind an item, and how far it reaches to the sides
NAME = re.compile(r'^[^\x00-\x1f]{1,64}$')


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    base = cc.tool_schema()['properties']
    name = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    number = lambda low, high, default, text: dict({'type': 'number', 'minimum': low, 'maximum': high, 'description': text}, **({} if default is None else {'default': default}))
    item = {'type': 'object', 'required': ['name'], 'additionalProperties': False, 'properties': {
        'name': dict(name, maxLength=64), 'joint': dict(name, description='it hangs from this joint'),
        'at': dict(vec, description='where the cord is fastened in the rest pose, metres; on the surface of the clothes, not inside'),
        'kind': {'type': 'string', 'enum': list(KINDS), 'default': 'bell', 'description': 'bell: a loose ball inside; pieces: tags or plates one in front of the other that strike each other'},
        'count': {'type': 'integer', 'minimum': 2, 'maximum': MAX_PIECES, 'default': 3, 'description': 'of pieces'},
        'cord': number(.01, 1., .08, 'metres from the fastening to the middle of the item'),
        'gap': number(0., .05, .002, 'metres between pieces that hang still'),
        'facing': dict(vec, description='direction away from the body in the rest pose; default [0, 0, 1]'),
        'hits': {'type': 'array', 'minItems': 1, 'maxItems': MAX_HITS, 'items': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2},
                 'description': 'instead of joint and at: [second, speed in m/s] of hits known from elsewhere'},
        'sound': sound_tone.schema(), 'volume': number(0., 4., 1., 'of this item among the others'), 'pan': number(-1., 1., 0., '-1 left, 1 right')}}
    return {'type': 'object', 'required': ['items'], 'additionalProperties': False, 'properties': {
        'skin': base['skin'], 'items': {'type': 'array', 'minItems': 1, 'maxItems': MAX_ITEMS, 'items': item},
        'motions': base['motions'], 'joints': base['joints'],
        'clothes': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 8, 'description': 'meshes of skin the items lie against and are pushed by'},
        'seconds': number(.1, MAX_SECONDS, None, 'length; a motion that ends as it begins is repeated. default: each motion once; needed when only hits are given'),
        'fps': number(1, 120, None, 'times per second read from the motion; default: as its keys are spaced'),
        'ground': {'type': 'string', 'enum': list(GROUND), 'default': 'auto', 'description': 'keep: the lower foot stays on the ground, so a waist that stands still in the file goes up and down; auto: only when it does stand still; off'},
        'jolt': number(0., .05, .004, 'metres a step shakes the body down and forwards, which files leave out; without it a bell may stay silent in a smooth walk. 0: none'),
        'even': number(0., 1., .4, 'soft hits made louder: 0 as computed, 1 all hits equal'),
        'open': {'type': 'boolean', 'default': True, 'description': "show the page in the user's default browser"}}}


def _vector(value, where):
    if not isinstance(value, list) or len(value) != 3 or not all(type(v) in (int, float) and abs(v) < 1e4 for v in value):
        raise CompareRefused(where, 'needs [x, y, z]')
    return tuple(float(v) for v in value)


def _item(item, where, names):
    if not isinstance(item, dict) or set(item) - ITEM or 'name' not in item:
        raise CompareRefused(where, 'takes name and ' + ', '.join(sorted(ITEM - {'name'})))
    if not isinstance(item['name'], str) or not NAME.match(item['name']) or item['name'] in names:
        raise CompareRefused(where + '.name', 'needs a name of its own of 1 to 64 characters')
    out = {'name': item['name'], 'volume': cs._number(item.get('volume'), 0., 4., 1., where + '.volume'), 'pan': cs._number(item.get('pan'), -1., 1., 0., where + '.pan')}
    kind = item.get('kind', 'bell')
    if kind not in KINDS:
        raise CompareRefused(where + '.kind', 'needs one of ' + ', '.join(KINDS))
    out['sound'] = sound_tone.settings(item.get('sound', {}), where + '.sound', 'clear_bell' if kind == 'bell' else 'wood_tag')
    if 'hits' in item:
        if set(item) & SWING:
            raise CompareRefused(where, 'has hits, so nothing swings: leave out ' + ', '.join(sorted(set(item) & SWING)))
        hits = item['hits']
        if not isinstance(hits, list) or not 1 <= len(hits) <= MAX_HITS:
            raise CompareRefused(where + '.hits', 'needs 1 to %d hits' % MAX_HITS)
        for n, h in enumerate(hits):
            if not isinstance(h, list) or len(h) != 2 or not all(type(v) in (int, float) for v in h) or not 0 <= h[0] <= MAX_SECONDS or not 0 < h[1] <= 100:
                raise CompareRefused('%s.hits[%d]' % (where, n), 'needs [second from 0 to %g, speed above 0 to 100 m/s]' % MAX_SECONDS)
        return dict(out, hits=sorted((float(t), float(v)) for t, v in hits))
    if not isinstance(item.get('joint'), str) or 'at' not in item:
        raise CompareRefused(where, 'needs joint and at (where it hangs), or hits')
    count = item.get('count', 3)
    if type(count) is not int or not 2 <= count <= MAX_PIECES or (kind == 'bell' and 'count' in item):
        raise CompareRefused(where + '.count', 'needs 2 to %d, and kind pieces' % MAX_PIECES)
    facing = _vector(item.get('facing', [0, 0, 1]), where + '.facing')
    if not math.hypot(*facing) > 1e-6:
        raise CompareRefused(where + '.facing', 'needs a direction')
    return dict(out, kind=kind, joint=item['joint'], at=_vector(item['at'], where + '.at'), count=1 if kind == 'bell' else count, facing=_unit(facing),
                cord=cs._number(item.get('cord'), .01, 1., .08, where + '.cord'), gap=cs._number(item.get('gap'), 0., .05, .002, where + '.gap'))


def validate(args):
    if type(args) is not dict or set(args) - KEYS or 'items' not in args:
        raise CompareRefused('', 'motion_sound takes items and optional ' + ', '.join(sorted(KEYS - {'items'})))
    if not isinstance(args['items'], list) or not 1 <= len(args['items']) <= MAX_ITEMS:
        raise CompareRefused('items', 'needs 1 to %d items' % MAX_ITEMS)
    spec = {'items': []}
    for n, item in enumerate(args['items']):
        spec['items'].append(_item(item, 'items[%d]' % n, [i['name'] for i in spec['items']]))
    swings = any('hits' not in i for i in spec['items'])
    spec['seconds'] = cs._number(args.get('seconds'), .1, MAX_SECONDS, None, 'seconds')
    if 'skin' in args:
        motions = args.get('motions', list(presets.DEFAULT))
        if not isinstance(motions, list) or not 1 <= len(motions) <= MAX_MOTIONS:
            raise CompareRefused('motions', 'needs 1 to %d motions' % MAX_MOTIONS)
        base = cc.validate(dict(((k, args[k]) for k in ('skin', 'joints') if k in args), motions=motions, body=['x'], clothes=['x']))
        spec.update((k, base[k]) for k in ('skin', 'joints', 'motions'))
    elif swings:
        raise CompareRefused('skin', 'is needed: an item hangs from a joint')
    elif set(args) & {'motions', 'joints', 'clothes', 'fps', 'ground', 'jolt'} or spec['seconds'] is None:
        raise CompareRefused('seconds' if spec['seconds'] is None else '', 'without skin give items with hits and seconds; motions, joints, clothes, fps, ground and jolt need skin')
    spec['clothes'] = args.get('clothes', [])
    if not isinstance(spec['clothes'], list) or len(spec['clothes']) > 8 or not all(isinstance(m, str) for m in spec['clothes']):
        raise CompareRefused('clothes', 'needs up to 8 names of meshes')
    spec['fps'] = cs._number(args.get('fps'), 1, 120, None, 'fps')
    spec['ground'] = args.get('ground', 'auto')
    if spec['ground'] not in GROUND:
        raise CompareRefused('ground', 'needs one of ' + ', '.join(GROUND))
    spec['jolt'] = cs._number(args.get('jolt'), 0., .05, .004, 'jolt')
    spec['even'] = cs._number(args.get('even'), 0., 1., .4, 'even')
    if type(args.get('open', True)) is not bool:
        raise CompareRefused('open', 'needs true or false')
    return spec


# ---- the motion of the places --------------------------------------------------------------------------------------

def _unit(v):
    size = math.hypot(*v)
    return tuple(c / size for c in v) if size else (0., 0., 1.)


def _turned(m, v):
    return tuple(m[k] * v[0] + m[4 + k] * v[1] + m[8 + k] * v[2] for k in range(3))


def _point(m, p):
    return tuple(c + m[12 + k] for k, c in enumerate(_turned(m, p)))


class Curve(object):
    """Rows of numbers at even times with a smooth line through them; a closed motion goes round."""

    def __init__(self, rows, fps, closed):
        self.rows, self.fps, self.closed = rows, fps, closed
        self.count = len(rows) - 1 if closed else len(rows)

    def around(self, t):
        """Numbers of the four rows around t, and their shares."""
        x = max(0., t) * self.fps
        n = int(x + 1e-9)
        u = max(0., x - n)
        if self.closed:
            ids = [(n + k) % self.count for k in (-1, 0, 1, 2)]
            if t <= 0:
                ids[0] = ids[1]
        else:
            ids = [min(max(n + k, 0), self.count - 1) for k in (-1, 0, 1, 2)]
        return ids, (.5 * u * (-1 + u * (2 - u)), 1 + .5 * u * u * (3 * u - 5), .5 * u * (1 + u * (4 - 3 * u)), .5 * u * u * (u - 1))

    def at(self, t):
        ids, shares = self.around(t)
        a, b, c, d = (self.rows[i] for i in ids)
        p, q, r, s = shares
        return [p * w + q * x + r * y + s * z for w, x, y, z in zip(a, b, c, d)]


def _keys_per_second(document, name):
    """How closely the keys of an animation stand, at least 24 and at most 120 a second."""
    for k, animation in enumerate(document.get('animations') or []):
        if name is None or animation.get('name', 'animation_%d' % k) == name:
            best = 0.
            for sampler in animation.get('samplers', []):
                keys = document['accessors'][sampler['input']]
                length = keys['max'][0] - keys['min'][0] if 'max' in keys and 'min' in keys else 0
                if length > 0:
                    best = max(best, (keys['count'] - 1) / length)
            return max(24., min(120., round(best, 3)))
    return 24.


class Body(object):
    """What the motion does to the ground under the feet."""

    def __init__(self, read, spec):
        self.read, self.feet, self.hips = read, None, None
        self.front = (0., 0., 1.)
        try:
            parts = presets.roles(read, spec['joints'])
        except CompareRefused:
            if spec['joints'] or spec['ground'] == 'keep':
                raise
            return
        above = dict((j, presets.above(read, j)) for j in read['joints'])
        self.feet = [[j for j in above if parts['shin_' + side] in above[j]] or [parts['shin_' + side]] for side in 'lr']
        left = [a - b for a, b in zip(*(read['joints'][parts['thigh_' + side]]['world'][12:15] for side in 'lr'))]
        self.front = _unit((-left[2], 0., left[0]))
        shared = [j for j in above[parts['thigh_l']] if j in above[parts['thigh_r']]]
        self.hips = shared[0] if shared else parts['thigh_l']

    def steps(self, worlds, fps, closed, spec, seconds):
        """(height added to the body at each row, times of steps, whether the foot was put on the ground)"""
        none = [0.] * len(worlds)
        if not self.feet:
            return none, [], False
        heights = [[[w[j][13] for j in side] for side in self.feet] for w in worlds]
        low = [[min(h[s][k] for h in heights) for k in range(len(side))] for s, side in enumerate(self.feet)]
        up = [[min(v - l for v, l in zip(h[s], low[s])) for s in (0, 1)] for h in heights]
        under = [min(u) for u in up]
        waist = [w[self.hips][13] for w in worlds]
        put = spec['ground'] == 'keep' or (spec['ground'] == 'auto' and max(waist) - min(waist) < .001 and max(under) > .003)
        lift = [-u for u in under] if put else none
        near, steps, count = .012, [], len(worlds)
        if spec['jolt']:
            down = [[u[s] + y < near for u, y in zip(up, lift)] for s in (0, 1)]
            total = int(seconds * fps) + 1
            for s in (0, 1):
                for n in range(1, total):
                    i, j = ((n - 1) % (count - 1), n % (count - 1)) if closed else (n - 1, n)
                    if j < count and down[s][j] and not down[s][i]:
                        steps.append(n / fps)
        steps.sort()
        return lift, [t for n, t in enumerate(steps) if not n or t - steps[n - 1] > .1], put


class Cloth(object):
    """The clothes behind one item as heights over a grid that turns with its joint, at each row of the motion."""

    def __init__(self, scene, item, joint):
        self.item, self.scene = item, scene
        f = item['facing']
        d = (0., -1., 0.) if abs(f[1]) < .9 else (0., 0., -1.)
        along = sum(a * b for a, b in zip(d, f))
        self.d = _unit([a - along * b for a, b in zip(d, f)])
        self.f = f
        self.s = (self.d[1] * f[2] - self.d[2] * f[1], self.d[2] * f[0] - self.d[0] * f[2], self.d[0] * f[1] - self.d[1] * f[0])
        self.wide, self.long = 2 * int(math.ceil(BESIDE / CELL)) + 1, int(math.ceil((item['cord'] + .06) / CELL)) + 1
        reach = 2. * (item['cord'] + BESIDE)
        self.triangles = [t for t in scene.triangles if min(math.dist(scene.rest[v], item['at']) for v in t) < reach]
        self.used = sorted(set(v for t in self.triangles for v in t))
        self.back = inverse(joint['world'])

    def rows(self, matrices, worlds):
        """Heights over the grid in one pose; None where there is no cloth."""
        turn = multiply(worlds[self.item['joint']], self.back)
        middle, axes = _point(turn, self.item['at']), [_unit(_turned(turn, v)) for v in (self.s, self.d, self.f)]
        local = {}
        for v in self.used:
            p = [a - b for a, b in zip(cc._place(self.scene.rows[v][0], self.scene.rows[v][1], matrices), middle)]
            local[v] = [sum(a * b for a, b in zip(p, axis)) for axis in axes]
        half, grid = self.wide // 2, [None] * (self.wide * self.long)
        deepest = self.item['cord'] + BESIDE
        for t in self.triangles:
            a, b, c = (local[v] for v in t)
            n = min(24, 1 + int(max(math.dist(a[:2], b[:2]), math.dist(b[:2], c[:2]), math.dist(a[:2], c[:2])) / (.6 * CELL)))
            for i in range(n + 1):
                for j in range(n + 1 - i):
                    u, v = i / n, j / n
                    x, y, z = (p + u * (q - p) + v * (r - p) for p, q, r in zip(a, b, c))
                    col, row = round(x / CELL) + half, round(y / CELL) + 1
                    if 0 <= col < self.wide and 0 <= row < self.long and abs(z) < deepest:
                        k = col * self.long + row
                        if grid[k] is None or z > grid[k]:
                            grid[k] = z
        for _ in range(3):       # small holes
            new = list(grid)
            for k, z in enumerate(grid):
                if z is None:
                    beside = [grid[n] for n, ok in ((k - 1, k % self.long), (k + 1, (k + 1) % self.long), (k - self.long, k >= self.long), (k + self.long, k + self.long < len(grid))) if ok and grid[n] is not None]
                    if len(beside) > 1:
                        new[k] = sum(beside) / len(beside)
            grid = new
        return [-1. if z is None else z for z in grid]


# ---- the swing ------------------------------------------------------------------------------------------------------

def swing(item, places, cloth, lift, steps, jolt, front, seconds):
    """[(second, speed)] of the hits of one item.  places: Curve of fastening, side, down and facing; cloth: Curve of grids or None."""
    dt, n = 1. / RATE, item['count']
    size, thick = item['sound']['size'] / 1e3, max(.0005, item['sound']['thickness'] / 2e3)
    bell = item['kind'] == 'bell'
    half = min(.5 * size, .05) if bell else thick
    hooks = [0.] if bell else [half + k * (2 * half + item['gap']) for k in range(n)]
    cords = [item['cord'] * (1. if k % 2 == 0 else 1.08) for k in range(n)]
    room = max(.002, .3 * min(size, .1))
    wide, long_ = (cloth.wide, cloth.long) if cloth else (0, 0)
    drag, fall = 1. - .9 * dt, 9.81 * dt
    P, V, ball, speed, hits = None, None, None, [0., 0., 0.], []
    for step in range(-int(SETTLE * RATE), int(seconds * RATE) + 1):
        t = max(0, step) * dt
        row = places.at(t)
        up, shake = lift.at(t)[0] if lift else 0., 0.
        k = bisect.bisect_right(steps, t)
        while k and t - steps[k - 1] < .4:
            k -= 1
            q = t - steps[k]
            shake += jolt * math.exp(-q / .05) * math.sin(56.55 * q)     # down, and forwards as the foot brakes the body
        x0, y0, z0 = row[0] + shake * front[0], row[1] + up - shake, row[2] + shake * front[2]
        fx, fy, fz = _unit(row[9:12])
        if P is None:
            P = [[x0 + fx * h, y0 + fy * h - c, z0 + fz * h] for h, c in zip(hooks, cords)]
            V = [[0., 0., 0.] for _ in P]
            ball = [P[0][0], P[0][1] - room, P[0][2]]
            old = None
        if cloth:
            ids, shares = cloth.curve.around(t)
            grids = [cloth.curve.rows[i] for i in ids]
            sx, sy, sz = _unit(row[3:6])
            dx, dy, dz = _unit(row[6:9])
        for i, (p, v) in enumerate(zip(P, V)):
            hx, hy, hz, cord = x0 + fx * hooks[i], y0 + fy * hooks[i], z0 + fz * hooks[i], cords[i]
            ox, oy, oz = p
            v[0], v[1], v[2] = v[0] * drag, v[1] * drag - fall, v[2] * drag
            a, b, c = ox + v[0] * dt - hx, oy + v[1] * dt - hy, oz + v[2] * dt - hz
            r = math.sqrt(a * a + b * b + c * c)
            if r > cord:
                r = cord / r
                a, b, c = a * r, b * r, c * r
            v[0], v[1], v[2] = (hx + a - ox) * RATE, (hy + b - oy) * RATE, (hz + c - oz) * RATE
            if cloth:
                for _ in range(2):
                    px, py, pz = hx + a - x0, hy + b - y0, hz + c - z0
                    col = min(max((px * sx + py * sy + pz * sz) / CELL + wide // 2, 0.), wide - 1.001)
                    line = min(max((px * dx + py * dy + pz * dz) / CELL + 1, 0.), long_ - 1.001)
                    m, u = int(col), int(line)
                    at = m * long_ + u
                    m, u = col - m, line - u
                    weights = ((at, (1 - m) * (1 - u)), (at + 1, (1 - m) * u), (at + long_, m * (1 - u)), (at + long_ + 1, m * u))
                    if any(g[c_] <= -1. for g in grids[1:3] for c_, _ in weights):
                        break
                    level = [sum(g[c_] * w for c_, w in weights) for g in grids]
                    push = sum(h * w for h, w in zip(level, shares)) + half * (2 * i + 1) - .0002 * i - (px * fx + py * fy + pz * fz)
                    if push <= 0.:
                        break
                    a, b, c = a + fx * push, b + fy * push, c + fz * push
                    out = (level[2] - level[1]) * cloth.curve.fps + ((x0 - old[0]) * fx + (y0 - old[1]) * fy + (z0 - old[2]) * fz) * RATE if old else 0.
                    away = v[0] * fx + v[1] * fy + v[2] * fz
                    if out > away:         # the cloth takes it along at its own speed, and its cloth is soft
                        v[0], v[1], v[2] = (w + (out - away) * g for w, g in zip(v, (fx, fy, fz)))
                    v[0], v[1], v[2] = (w * (1. - 6. * dt) for w in v)
                    r = math.sqrt(a * a + b * b + c * c)
                    if r > cord:
                        r = cord / r
                        a, b, c = a * r, b * r, c * r
            p[0], p[1], p[2] = hx + a, hy + b, hz + c
        old = x0, y0, z0
        for i in range(n - 1):           # pieces meet face to face
            p, q, v, w = P[i], P[i + 1], V[i], V[i + 1]
            apart = (q[0] - p[0]) * fx + (q[1] - p[1]) * fy + (q[2] - p[2]) * fz
            if apart < 2 * half:
                move = .5 * (2 * half - apart)
                close = (v[0] - w[0]) * fx + (v[1] - w[1]) * fy + (v[2] - w[2]) * fz
                for g, axis in enumerate((fx, fy, fz)):
                    p[g] -= axis * move
                    q[g] += axis * move
                    if close > 0:
                        v[g] -= axis * close * .775
                        w[g] += axis * close * .775
                if close > SOFTEST and step > 0:
                    hits.append((t, close))
        if bell:
            p, v = P[0], V[0]
            speed[1] -= fall
            for g in range(3):
                ball[g] += speed[g] * dt
            e = [ball[g] - p[g] for g in range(3)]
            r = math.sqrt(e[0] * e[0] + e[1] * e[1] + e[2] * e[2])
            if r > room:
                e = [c / r for c in e]
                close = sum((speed[g] - v[g]) * e[g] for g in range(3))
                for g in range(3):
                    ball[g] = p[g] + e[g] * room
                    if close > 0:
                        speed[g] -= 1.5 * close * e[g]
                if close > 0:
                    rel = [speed[g] - v[g] for g in range(3)]
                    off = sum(rel[g] * e[g] for g in range(3))
                    rub = .06 if close > SOFTEST else 3. * dt
                    for g in range(3):
                        speed[g] -= (rel[g] - off * e[g]) * rub
                if close > SOFTEST and step > 0:
                    hits.append((t, close))
    return hits


# ---- the tool -------------------------------------------------------------------------------------------------------

class _Scene(object):
    """The clothes as one list of vertices, rows as of clothes_check."""

    def __init__(self, read, names):
        self.rows, self.triangles = [], []
        for n, name in enumerate(names):
            if name not in read['meshes']:
                raise CompareRefused('clothes[%d]' % n, 'the file has no mesh %s; it has: %s' % (name, ', '.join(sorted(read['meshes'])[:32])))
            part = cc.Part(read, [{'mesh': name, 'materials': None}], 'clothes[%d]' % n)
            first = len(self.rows)
            self.rows += part.rows
            self.triangles += [tuple(first + v for v in t) for t in part.surface.triangles]
        rest = cc.rest_matrices(read)
        self.rest = [cc._place(p, pairs, rest) for p, pairs in self.rows]


def _closed(worlds, joints):
    return len(worlds) > 3 and all(math.dist(worlds[0][j][12:15], worlds[-1][j][12:15]) < .005 for j in joints)


def _hits(read, body, scene, spec, label, fps, times, worlds):
    """({item: hits}, facts of this motion, warnings)"""
    items = [i for i in spec['items'] if 'hits' not in i]
    length, warnings = times[-1] - times[0], []
    closed = _closed(worlds, set(i['joint'] for i in items) | set(j for side in body.feet or () for j in side))
    seconds = spec['seconds'] or length
    if seconds > length + 1e-6 and not closed:
        warnings.append('%s does not end as it begins, so it is not repeated: the last pose is held after %.2f s' % (label, length))
    if sum(i['count'] for i in items) * seconds * len(spec['motions']) > MAX_WORK:
        raise CompareRefused('seconds', 'hanging things x seconds of all motions are more than %d: use fewer items, pieces, motions or seconds' % MAX_WORK)
    lift, steps, put = body.steps(worlds, fps, closed, spec, seconds)
    found = {}
    for item in items:
        joint = read['joints'][item['joint']]
        cloth = Cloth(scene, item, joint) if scene else None
        shape = cloth or Cloth(_Nothing, item, joint)
        rows = []
        for w in worlds:
            turn = multiply(w[item['joint']], shape.back)
            rows.append([c for v in (_point(turn, item['at']),) for c in v] + [c for axis in (shape.s, shape.d, shape.f) for c in _turned(turn, axis)])
        if cloth and not cloth.triangles:
            warnings.append('%s: clothes have no face near it, so nothing holds it back from the body' % item['name'])
            cloth = None
        if cloth:
            cloth.curve = Curve([cloth.rows(cc._Matrices(read, w), w) for w in worlds], fps, closed)
        found[item['name']] = swing(item, Curve(rows, fps, closed), cloth, Curve([[y] for y in lift], fps, closed) if put else None, steps, spec['jolt'], body.front, seconds)
    return found, {'motion': label, 'seconds': round(seconds, 3), 'read_at_fps': round(fps, 3), 'repeated': closed and seconds > length + 1e-6, 'steps': len(steps), 'foot_put_on_ground': put}, warnings


class _Nothing(object):
    rest, triangles = [], []


def _mix(items, found, even, seconds):
    count = int(round(seconds * sound_tone.RATE))
    left, right = [0.] * count, [0.] * count
    for item in items:
        hits = [h for h in found[item['name']] if h[0] < seconds]
        if not hits or not item['volume']:
            continue
        got = sound_tone.ring(sound_tone.tone(item['sound'])[0], sound_tone.blows(item['sound'], hits, even, item['volume']), count)
        angle = (item['pan'] + 1.) * math.pi / 4.
        a, b = math.cos(angle), math.sin(angle)
        left = [x + a * v for x, v in zip(left, got)]
        right = [x + b * v for x, v in zip(right, got)]
    end = min(count, sound_tone.RATE // 5)
    for k in range(end):              # fade out, so that the end does not click
        left[-1 - k] *= k / end
        right[-1 - k] *= k / end
    return left, right


def _write(runs, name, blob):
    folder = os.path.join(runs, PAGES)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, 'wb') as stream:
        stream.write(blob)
    return path, 'runs/%s/%s' % (PAGES, name)


def page_data(spec, tracks, title):
    return {'title': title, 'rate': sound_tone.RATE, 'materials': sound_tone.MATERIALS, 'shapes': sound_tone.SHAPES, 'presets': sound_tone.PRESETS, 'default': sound_tone.DEFAULT, 'limits': sound_tone.LIMITS,
            'even': spec['even'], 'peak': LOUDEST, 'items': [dict((k, i[k]) for k in ('name', 'sound', 'volume', 'pan')) for i in spec['items']],
            'tracks': [{'name': t['motion'], 'seconds': t['seconds'], 'hits': [[[round(a, 7), round(v, 6)] for a, v in t['hits'][i['name']] if a < t['seconds']] for i in spec['items']]} for t in tracks]}


def build_page(data):
    return page(data['title'], read_asset('motion_sound.html'), [read_asset('motion_sound.js')], read_asset('uv_view.css') + read_asset('motion_sound.css'), {'sound': data})


def run(args, runs, import_folder=None):
    """The motion_sound reply (CompareRefused for a request or file refusal)."""
    spec = validate(args)
    tracks, warnings, source = [], [], None
    given = dict((i['name'], i['hits']) for i in spec['items'] if 'hits' in i)
    if 'skin' in spec:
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
        for n, item in enumerate(spec['items']):
            if 'joint' in item and item['joint'] not in read['joints']:
                raise CompareRefused('items[%d].joint' % n, 'the skin has no joint %s; it has: %s' % (item['joint'], ', '.join(sorted(read['joints'])[:80])))
        body, scene = Body(read, spec), _Scene(read, spec['clothes']) if spec['clothes'] else None
        if not body.feet and spec['jolt']:
            warnings.append('the legs were not recognised, so steps give no jolt: name thigh_l, shin_l, thigh_r, shin_r in joints')
        for motion in spec['motions']:
            fps = spec['fps']
            if fps is None:
                fps = 24.
                if motion['kind'] == 'glb':
                    document = (read if 'from' not in motion else load(motion['from'], 'motions.from', False)[0])['document']
                    fps = _keys_per_second(document, motion.get('animation'))
            rows, came, _ = cc._times(read, source, dict(spec, motions=[motion], fps=fps), load)
            times, worlds = [t for _, t, _ in rows], [w for _, _, w in rows]
            if len(times) < 2:
                raise CompareRefused('motions', '%s has one time only' % came[0]['label'])
            if motion['kind'] not in ('ready', 'glb'):
                fps = (len(times) - 1) / (times[-1] - times[0])
                if max(abs(b - a - 1. / fps) for a, b in zip(times, times[1:])) > .1 / fps:
                    raise CompareRefused('motions', 'the times of %s are not evenly spaced' % came[0]['label'])
            missing = [i['joint'] for i in spec['items'] if 'joint' in i and any(i['joint'] not in w for w in worlds)]
            if missing:
                raise CompareRefused('motions', '%s lacks the joint %s' % (came[0]['label'], missing[0]))
            label = came[0]['label'] if came[0]['label'] not in [t['motion'] for t in tracks] else '%s #%d' % (came[0]['label'], len(tracks))
            found, facts, more = _hits(read, body, scene, spec, label, fps, times, worlds)
            tracks.append(dict(facts, hits=dict(found, **given)))
            warnings += more
    else:
        tracks.append({'motion': 'hits', 'seconds': spec['seconds'], 'hits': given})
    mixed = [_mix(spec['items'], t['hits'], spec['even'], t['seconds']) for t in tracks]
    loudest = max(max(max(side), -min(side)) for pair in mixed for side in pair)
    gain = LOUDEST / loudest if loudest > 0 else 1.
    out = []
    for t, (left, right) in zip(tracks, mixed):
        blob = sound_tone.wav(left, right, gain)
        digest = hashlib.sha256(blob).hexdigest()
        items = []
        for i in spec['items']:
            hits = [h for h in t['hits'][i['name']] if h[0] < t['seconds']]
            items.append({'name': i['name'], 'hits': len(hits)})
            if hits:
                top = max(hits, key=lambda h: h[1])
                items[-1].update(first=round(hits[0][0], 3), hardest={'time': round(top[0], 3), 'speed': round(top[1], 3)})
            else:
                warnings.append('%s is silent in %s: %s' % (i['name'], t['motion'], 'nothing brings the pieces together; let them lie on the clothes (at on their surface, clothes named) or give a livelier motion'
                                                             if i.get('kind') == 'pieces' else 'raise jolt, or give a livelier motion'))
        out.append(dict((k, v) for k, v in t.items() if k != 'hits'))
        out[-1].update(wav=_write(runs, 'sound_%s.wav' % digest[:32], blob)[1], wav_sha256=digest, wav_bytes=len(blob), items=items)
    title = source['source'] if source else ', '.join(i['name'] for i in spec['items'])[:120]
    text = build_page(page_data(spec, tracks, title)).encode('utf-8')
    path, name = _write(runs, 'sound_%s.html' % hashlib.sha256(json.dumps(dict(args, open=True), sort_keys=True).encode('utf-8')).hexdigest()[:32], text)
    reply = {'ok': loudest > 0, 'sounds': out, 'page': name, 'opened': show(path, args.get('open', True)), 'tones': [
                 {'name': i['name'], 'hz': round(sound_tone.pitch(i['sound']), 1), 'sound': i['sound']} for i in spec['items']], 'started_houdini': False, 'warnings': warnings,
             'note': 'Seconds, metres per second. One gain for all WAVs of a call, so they compare in loudness; 48 kHz, 16 bit, stereo. What it sounds like only a person can judge: '
                     'let the user try the page and take the items text it gives back. steps: feet that came down. foot_put_on_ground: the file keeps the waist at one height, so the body '
                     'was moved to stand on its lower foot; the swing seen in a picture has to be made the same way.'}
    if source:
        reply['skin'] = source
    if args.get('open', True) and not reply['opened']:
        warnings.append('no browser took the page: tell the user the file, below the production folder of this server')
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('skin', 'note'))
