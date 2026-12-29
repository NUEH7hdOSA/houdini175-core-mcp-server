"""expression_morphs: blink, mouth shapes and moods as morph targets of a finished .glb, from a few places on the face.  No Houdini.

The places (corners of an eye, corners of the mouth, a brow) are given for the front view; the depth comes from the face.
  sliders      close_l, close_r, close_at, open, wide, corners, brow_height, brow_tilt: small fields that move the face
  expressions  named sets of slider values; the ready ones carry the VRM 1.0 names (blink, aa, happy ...)
  cut_mouth    the closed mouth is cut open along its line, with a dark pocket behind it, so that open shows an inside
Every other mesh, the skeleton, weights, animations and morph targets that are there already stay.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import re
import struct
import uuid

import clothes_check as cc
import compare_skinned as cs
import glb_io
from clothes_fit import _back, _cross, _linear, _size, _unit
from compare_skinned import CompareRefused

RECORD = 'EXPRESSIONS.json'
KEYS = {'model', 'meshes', 'eye', 'eyes', 'mouth', 'brow', 'brows', 'expressions', 'cut_mouth', 'strength', 'name', 'picture'}
NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,31}\Z')
SLIDERS = {'close_l': (0., 1.), 'close_r': (0., 1.), 'close_at': (0., 1.), 'open': (0., 2.), 'wide': (-.8, 1.), 'corners': (-1., 1.),
           'brow_height': (-1., 1.), 'brow_tilt': (-1., 1.)}
READY = {
    'blink': {'close_l': 1, 'close_r': 1}, 'blinkLeft': {'close_l': 1}, 'blinkRight': {'close_r': 1},
    'aa': {'open': 1.}, 'ih': {'open': .3, 'wide': .15}, 'ou': {'open': .4, 'wide': -.4}, 'ee': {'open': .55, 'wide': .08}, 'oh': {'open': .8, 'wide': -.3},
    'happy': {'close_l': 1, 'close_r': 1, 'close_at': .55, 'corners': .5, 'wide': .1, 'open': .25, 'brow_height': .3},
    'angry': {'brow_tilt': .8, 'brow_height': -.4, 'corners': -.35, 'close_l': .15, 'close_r': .15},
    'sad': {'brow_tilt': -.8, 'corners': -.4, 'close_l': .3, 'close_r': .3},
    'relaxed': {'close_l': .5, 'close_r': .5, 'corners': .3, 'brow_height': .1},
    'surprised': {'brow_height': 1., 'open': .6, 'wide': -.25}}
MAX_EXPRESSIONS = 32
MAX_TURNED = .08          # share of the faces that move: above it a warning


# ---- request ------------------------------------------------------------------------------------------------------------

def tool_schema():
    source = cs.tool_schema()['properties']['base']
    place = lambda text: {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 3, 'description': text + '; [x, y] in metres seen from the front ([x, y, z]: z is not used)'}
    eye = {'type': 'object', 'required': ['inner', 'outer', 'top', 'bottom'], 'additionalProperties': False, 'properties': {
        'inner': place('corner at the nose'), 'outer': place('corner at the temple'), 'top': place('highest place of the opening, on the edge of the upper lid'),
        'bottom': place('lowest place, on the edge of the lower lid')}}
    brow = {'type': 'array', 'items': place('from the nose outwards'), 'minItems': 2, 'maxItems': 16}
    return {'type': 'object', 'required': ['model', 'meshes'], 'additionalProperties': False, 'properties': {
        'model': dict(source, description='the finished .glb, upright and facing +z at rest: an earlier job (character_rig, character_swap ...) or a file of the import folder'),
        'meshes': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 8,
                   'description': 'the face first, then meshes that move with it (lashes, brows). Leave out eyeballs, hair, teeth'},
        'eye': dict(eye, description='one eye; the other is its mirror image over x = 0. The character\'s left is +x'),
        'eyes': {'type': 'object', 'required': ['l', 'r'], 'additionalProperties': False, 'properties': {'l': eye, 'r': eye}, 'description': 'both eyes of an uneven face, instead of eye'},
        'mouth': {'type': 'object', 'required': ['left', 'right'], 'additionalProperties': False, 'properties': {
            'left': place('corner at +x'), 'right': place('corner at -x'), 'middle': place('the line between the lips, half way'), 'chin': place('lowest place of the chin')}},
        'brow': dict(brow, description='places along one brow; the other is mirrored'),
        'brows': {'type': 'object', 'required': ['l', 'r'], 'additionalProperties': False, 'properties': {'l': brow, 'r': brow}},
        'expressions': {'type': 'object', 'minProperties': 1, 'maxProperties': MAX_EXPRESSIONS, 'description': 'name: slider values, or name: true for a ready one (%s). Default: every ready one '
                        'the given places allow' % ', '.join(READY),
                        'additionalProperties': {'oneOf': [{'type': 'boolean', 'const': True}, {'type': 'object', 'additionalProperties': False, 'minProperties': 1, 'properties': {
                            'close_l': _range('close_l', 'lids of the left eye'), 'close_r': _range('close_r', 'lids of the right eye'),
                            'close_at': _range('close_at', 'where the lids meet: 0 at the lower lid, .55 a smiling arch; default .12'),
                            'open': _range('open', 'opening of the mouth; 1: .7 of its width'), 'wide': _range('wide', 'share by which the mouth gets wider, below 0 narrower'),
                            'corners': _range('corners', 'corners of the mouth up, below 0 down'), 'brow_height': _range('brow_height', 'brows up or down'),
                            'brow_tilt': _range('brow_tilt', 'inner ends down (angry), below 0 up (sad)')}}]}},
        'strength': {'type': 'number', 'minimum': .1, 'maximum': 2, 'default': 1, 'description': 'of mouth and brows in all expressions'},
        'cut_mouth': {'type': 'boolean', 'default': False, 'description': 'cut the face along the line of the mouth and put a dark pocket behind it. Needed when the mouth is only painted or modelled closed; '
                                                                        'leave it out when the lips are already apart'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'expressions', 'description': 'file name without .glb'},
        'picture': {'type': 'boolean', 'default': True, 'description': 'the face in every expression, side by side in the order of the reply'}}}


def _range(key, text):
    return {'type': 'number', 'minimum': SLIDERS[key][0], 'maximum': SLIDERS[key][1], 'description': text}


def _place(value, where):
    if not isinstance(value, list) or len(value) not in (2, 3) or any(type(v) not in (int, float) or not abs(v) < 1e4 for v in value):
        raise CompareRefused(where, 'needs [x, y] in metres, seen from the front')
    return float(value[0]), float(value[1])


def _eye(value, where):
    if not isinstance(value, dict) or set(value) != {'inner', 'outer', 'top', 'bottom'}:
        raise CompareRefused(where, 'needs inner, outer, top and bottom')
    out = dict((k, _place(v, '%s.%s' % (where, k))) for k, v in value.items())
    low, high = sorted((out['inner'][0], out['outer'][0]))
    if high - low < 1e-4 or not all(low < out[k][0] < high for k in ('top', 'bottom')):
        raise CompareRefused(where, 'top and bottom need to lie between inner and outer')
    if out['top'][1] - out['bottom'][1] < 1e-4 or not all(out['bottom'][1] - (high - low) < out[k][1] < out['top'][1] + (high - low) for k in ('inner', 'outer')):
        raise CompareRefused(where, 'top needs to lie above bottom, and the corners beside them')
    return out


def _pair(args, one, both, read):
    """{'l', 'r'} of a thing given once (mirrored) or for both sides."""
    if one in args and both in args:
        raise CompareRefused(both, 'give %s or %s, not both' % (one, both))
    if both in args:
        if not isinstance(args[both], dict) or set(args[both]) != {'l', 'r'}:
            raise CompareRefused(both, 'needs l and r')
        out = dict((s, read(args[both][s], '%s.%s' % (both, s))) for s in 'lr')
    elif one in args:
        given = read(args[one], one)
        flip = (lambda v: dict((k, (-p[0], p[1])) for k, p in v.items())) if isinstance(given, dict) else (lambda v: [(-p[0], p[1]) for p in v])
        first = list(given.values())[0] if isinstance(given, dict) else given[0]
        out = {'l': given, 'r': flip(given)} if first[0] > 0 else {'l': flip(given), 'r': given}
    else:
        return None
    middle = lambda v: sum(p[0] for p in (v.values() if isinstance(v, dict) else v)) / len(v)
    if not middle(out['l']) > middle(out['r']):
        raise CompareRefused(both if both in args else one, 'l is the character\'s left, at the larger x')
    return out


def _brow(value, where):
    if not isinstance(value, list) or not 2 <= len(value) <= 16:
        raise CompareRefused(where, 'needs 2 to 16 places from the nose outwards')
    out = [_place(p, '%s[%d]' % (where, k)) for k, p in enumerate(value)]
    if abs(out[0][0] - out[-1][0]) < 1e-4:
        raise CompareRefused(where, 'needs to run from the nose outwards')
    return out


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'model', 'meshes'} <= set(args):
        raise CompareRefused('', 'expression_morphs takes model, meshes and optional ' + ', '.join(sorted(KEYS - {'model', 'meshes'})))
    meshes = args['meshes']
    if not isinstance(meshes, list) or not 1 <= len(meshes) <= 8 or any(not isinstance(m, str) for m in meshes) or len(set(meshes)) != len(meshes):
        raise CompareRefused('meshes', 'needs 1 to 8 different mesh names, the face first')
    spec = {'model': cs._source(args['model'], 'model'), 'meshes': meshes, 'eyes': _pair(args, 'eye', 'eyes', _eye), 'brows': _pair(args, 'brow', 'brows', _brow),
            'mouth': None, 'strength': cs._number(args.get('strength'), .1, 2., 1., 'strength')}
    for key, usual in (('cut_mouth', False), ('picture', True)):
        spec[key] = args.get(key, usual)
        if type(spec[key]) is not bool:
            raise CompareRefused(key, 'needs true or false')
    if 'mouth' in args:
        value = args['mouth']
        if not isinstance(value, dict) or set(value) - {'left', 'right', 'middle', 'chin'} or not {'left', 'right'} <= set(value):
            raise CompareRefused('mouth', 'takes left and right, optional middle and chin')
        m = dict((k, _place(v, 'mouth.' + k)) for k, v in value.items())
        if m['left'][0] - m['right'][0] < 1e-4:
            raise CompareRefused('mouth', 'left is the corner at the larger x')
        m.setdefault('middle', tuple((a + b) / 2. for a, b in zip(m['left'], m['right'])))
        wide = m['left'][0] - m['right'][0]
        if not m['right'][0] + .2 * wide < m['middle'][0] < m['left'][0] - .2 * wide:
            raise CompareRefused('mouth.middle', 'needs to lie about half way between the corners')
        m.setdefault('chin', (m['middle'][0], m['middle'][1] - 1.1 * wide))
        if m['chin'][1] > m['middle'][1] - .2 * wide:
            raise CompareRefused('mouth.chin', 'needs to lie below the mouth')
        spec['mouth'] = m
    if spec['cut_mouth'] and not spec['mouth']:
        raise CompareRefused('cut_mouth', 'needs mouth')
    if not (spec['eyes'] or spec['mouth'] or spec['brows']):
        raise CompareRefused('', 'needs eye, mouth or brow: places on the face')
    able = set()
    able |= {'close_l', 'close_r', 'close_at'} if spec['eyes'] else set()
    able |= {'open', 'wide', 'corners'} if spec['mouth'] else set()
    able |= {'brow_height', 'brow_tilt'} if spec['brows'] else set()
    wanted = args.get('expressions')
    spec['expressions'] = {}
    if wanted is None:
        for name, sliders in READY.items():     # moods also work without one of the parts, a blink without eyes does not
            kept = dict((k, v) for k, v in sliders.items() if k in able)
            if kept and not (name[:5] == 'blink' and not spec['eyes']) and not (len(name) == 2 and not spec['mouth']):
                spec['expressions'][name] = kept
    else:
        if not isinstance(wanted, dict) or not 1 <= len(wanted) <= MAX_EXPRESSIONS:
            raise CompareRefused('expressions', 'needs 1 to %d named sets of sliders' % MAX_EXPRESSIONS)
        for name, sliders in wanted.items():
            here = 'expressions.' + str(name)[:40]
            if not NAME.match(name):
                raise CompareRefused(here, 'needs a name of letters, digits and _')
            if sliders is True:
                if name not in READY:
                    raise CompareRefused(here, 'is no ready expression; they are %s' % ', '.join(READY))
                sliders = dict((k, v) for k, v in READY[name].items() if k in able)
            if not isinstance(sliders, dict) or not sliders or set(sliders) - set(SLIDERS):
                raise CompareRefused(here, 'needs true or values of ' + ', '.join(SLIDERS))
            if set(sliders) - able:
                raise CompareRefused(here + '.' + sorted(set(sliders) - able)[0], 'needs %s' % ('eye' if 'close' in sorted(set(sliders) - able)[0] else 'brow' if 'brow' in sorted(set(sliders) - able)[0] else 'mouth'))
            spec['expressions'][name] = dict((k, cs._number(v, *SLIDERS[k], None, '%s.%s' % (here, k))) for k, v in sliders.items())
    name = args.get('name', 'expressions')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    spec['name'] = name
    return spec


# ---- the fields ---------------------------------------------------------------------------------------------------------

def _ease(t):
    """1 at 0, 0 from 1 on, smooth."""
    t = min(1., max(0., t))
    return 1. - t * t * (3. - 2. * t)


def _arc(a, top, b, full=2.):
    """y over x of a curve through three places, flat at the top one; full above 2: rounder, with steeper ends."""
    def y(x):
        end = a if (x < top[0]) == (a[0] < top[0]) else b
        t = min(1., abs(x - top[0]) / max(abs(end[0] - top[0]), 1e-9))
        return top[1] + (end[1] - top[1]) * t ** full
    return y


class Front(object):
    """How far forward the face reaches at (x, y), from its triangles that look forward."""

    def __init__(self, points, triangles, size):
        self.cell, self.grid = max(size, 1e-6), {}
        for t in triangles:
            a, b, c = (points[v] for v in t)
            if _cross([q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)])[2] <= 0:
                continue
            for i in range(int(min(a[0], b[0], c[0]) // self.cell), int(max(a[0], b[0], c[0]) // self.cell) + 1):
                for j in range(int(min(a[1], b[1], c[1]) // self.cell), int(max(a[1], b[1], c[1]) // self.cell) + 1):
                    self.grid.setdefault((i, j), []).append((a, b, c))

    def at(self, x, y):
        best = None
        for a, b, c in self.grid.get((int(x // self.cell), int(y // self.cell)), ()):
            area = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])
            v = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / area
            w = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / area
            if v >= -1e-9 and w >= -1e-9 and v + w <= 1. + 1e-9:
                z = a[2] + v * (b[2] - a[2]) + w * (c[2] - a[2])
                best = z if best is None or z > best else best
        return best


class Eye(object):
    def __init__(self, places, front):
        self.low, self.high = sorted((places['inner'][0], places['outer'][0]))
        self.wide, self.front = self.high - self.low, front
        self.upper, self.lower = (_arc(places['inner'], places[k], places['outer'], 3.) for k in ('top', 'bottom'))
        self.tall = places['top'][1] - places['bottom'][1]

    def move(self, p, close, at):
        x, y, z = p
        side = max(self.low - x, x - self.high, 0.) / (.25 * self.wide)
        if side >= 1. or not close:
            return 0., 0., 0.
        inside = min(self.high, max(self.low, x))
        u, l = self.upper(inside), self.lower(inside)
        gap = u - l
        if gap <= 0.:
            return 0., 0., 0.
        meet = l + at * gap
        if y > u:
            to, share = meet + .02 * gap, _ease((y - u) / (.9 * self.tall))
            dy = (to - u) * share
        elif y < l:
            to, share = meet - .02 * gap, _ease((l - y) / (.6 * self.tall))
            dy = (to - l) * share
        else:
            dy, share = meet + .04 * gap * ((y - l) / gap - .5) - y, 1.
        zu, zl = self.front.at(inside, u + .04 * self.tall), self.front.at(inside, l - .04 * self.tall)
        dz = 0.
        if zu is not None and zl is not None:   # the closed lid runs from rim to rim over the ball, not into the socket
            aim = zl + (zu - zl) * at + .06 * gap
            dz = aim - z if l <= y <= u else (aim - (zu if y > u else zl)) * share
        f = close * _ease(side)
        return 0., f * dy, f * dz


class Mouth(object):
    def __init__(self, places, front):
        self.p, self.front = places, front
        self.cx, self.half = (places['left'][0] + places['right'][0]) / 2., (places['left'][0] - places['right'][0]) / 2.
        self.line = _arc(places['right'], places['middle'], places['left'])
        self.chin = self.line(self.cx) - places['chin'][1]

    def move(self, p, lower, sliders, strength):
        x, y, z = p
        k = (x - self.cx) / self.half
        base = self.line(min(self.p['left'][0], max(self.p['right'][0], x)))
        below = base - y if lower else 0.
        above = 0. if lower else y - base
        near = _ease((math.hypot(k, (below or above) / (1.1 * self.half)) - 1.) / 1.2) if abs(k) > 1 else _ease((below or above) / (1.8 * self.half))
        if near <= 0. and abs(k) >= 2.2:
            return 0., 0., 0.
        opening = 1.4 * self.half * strength * sliders.get('open', 0.)
        bow = (1. - k * k) ** .8 if abs(k) < 1 else 0.
        dx = strength * sliders.get('wide', 0.) * (x - self.cx) * near
        dy = .5 * self.half * strength * sliders.get('corners', 0.) * min(1., k * k) * near
        if lower:
            dy -= .8 * opening * (bow * _ease(below / (1.3 * self.chin)) + .12 * (1. - bow) * _ease(abs(k) / 2.2) * _ease(below / (1.3 * self.chin)))
        else:
            dy += .2 * opening * bow * _ease(above / (1.2 * self.half))
        if not dx and not dy:
            return 0., 0., 0.
        a, b = self.front.at(x, y), self.front.at(x + dx, y + dy)
        dz = b - a if a is not None and b is not None else 0.
        most = .7 * math.hypot(dx, dy)          # past an edge of the face (the chin) the front falls away
        return dx, dy, min(most, max(-most, dz))


class Brow(object):
    def __init__(self, line, eye, front):
        self.line, self.front = line, front
        self.wide = abs(line[-1][0] - line[0][0])
        gap = min(p[1] for p in line) - max(eye.upper(eye.low + .5 * eye.wide), eye.upper(eye.low)) if eye else .5 * self.wide
        self.reach = max(.25 * self.wide, .9 * gap)

    def move(self, p, sliders, strength):
        x, y = p[:2]
        best, along, start = 1e9, 0., 0.
        for a, b in zip(self.line, self.line[1:]):
            size = math.dist(a, b)
            t = min(1., max(0., ((x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / max(size * size, 1e-18)))
            d = math.hypot(x - a[0] - t * (b[0] - a[0]), y - a[1] - t * (b[1] - a[1]))
            if d < best:
                best, along = d, start + t * size
            start += size
        f = _ease(best / self.reach)
        if not f:
            return 0., 0., 0.
        inner = 1. - along / max(start, 1e-9)
        dy = strength * f * self.wide * (.22 * sliders.get('brow_height', 0.) - .2 * sliders.get('brow_tilt', 0.) * (inner - .35))
        a, b = self.front.at(x, y), self.front.at(x, y + dy)
        dz = b - a if a is not None and b is not None else 0.
        return 0., dy, min(abs(dy), max(-abs(dy), dz))


# ---- the face as one list of vertices ------------------------------------------------------------------------------------

class Face(object):
    """The vertices of one mesh with everything they carry, so that new ones can be put between them."""

    def __init__(self, read, name):
        mesh, document = read['meshes'][name], read['document']
        self.name, self.mesh_index = name, cc._places(read)[name][1]
        self.columns, self.targets, self.groups = {}, [], []
        values = lambda index: cs._accessor(document, read['blob'], index, read['cache'])[0]
        primitives = document['meshes'][self.mesh_index]['primitives']
        listed = cc._primitives(read, name)
        used = [primitives[p] for p, _, _, _, _, _ in listed]
        if any(set(p['attributes']) != set(used[0]['attributes']) or len(p.get('targets', [])) != len(used[0].get('targets', [])) for p in used):
            raise CompareRefused('meshes', 'the primitives of mesh %s carry different attributes' % name)
        for key in used[0]['attributes']:
            flat, seen = [], set()
            for (p, _, first, count, _, _), primitive in zip(listed, used):
                if first in seen:
                    continue
                seen.add(first)
                accessor = document['accessors'][primitive['attributes'][key]]
                flat += values(primitive['attributes'][key])
            self.columns[key] = [glb_io.WIDTH[accessor['type']], flat, accessor]
        for t in range(len(used[0].get('targets', []))):
            row, seen = {}, set()
            for (p, _, first, count, _, _), primitive in zip(listed, used):
                if first in seen:
                    continue
                seen.add(first)
                for key, index in primitive['targets'][t].items():
                    row.setdefault(key, []).extend(values(index))
            self.targets.append(row)
        flat = mesh['triangles']
        for (_, _, _, _, first, size), primitive in zip(listed, used):
            self.groups.append((primitive.get('material'), [tuple(flat[3 * f:3 * f + 3]) for f in range(first, first + size)]))
        self.old = len(mesh['P']) // 3
        self.count = self.old
        rest = cs._skinned(mesh, read['joints'])
        self.points = [tuple(rest[k:k + 3]) for k in range(0, len(rest), 3)]
        self.skinned = mesh['skinned']
        matrices = cc.rest_matrices(read)
        self.world = [[mesh['world'][4 * c + r] for c in range(3)] for r in range(3)]
        self.linear = [_linear([(j, w / (sum(pairs.values()) or 1.)) for j, w in pairs.items()], matrices) for pairs in mesh['influences']] if self.skinned else None
        self.lower = set()

    def back(self, v, d):
        """A move at rest as the file stores it."""
        return _back(self.linear[v] if self.skinned else self.world, d) or (0., 0., 0.)

    def between(self, a, b, t):
        """A new vertex on the edge from a to b."""
        for key, (width, flat, _) in self.columns.items():
            if key[:6] in ('JOINTS', 'WEIGHT'):
                continue
            row = [(1 - t) * p + t * q for p, q in zip(flat[width * a:width * a + width], flat[width * b:width * b + width])]
            if key == 'NORMAL':
                row = _unit(row) or flat[3 * a:3 * a + 3]
            flat.extend(row)
        sets = sorted(k[8:] for k in self.columns if k.startswith('WEIGHTS_'))
        if sets:
            mixed = {}
            for v, share in ((a, 1 - t), (b, t)):
                for s in sets:
                    for j, w in zip(self.columns['JOINTS_' + s][1][4 * v:4 * v + 4], self.columns['WEIGHTS_' + s][1][4 * v:4 * v + 4]):
                        if w:
                            mixed[j] = mixed.get(j, 0.) + share * w
            pairs = sorted(mixed.items(), key=lambda p: -p[1])[:4 * len(sets)]
            total = sum(w for _, w in pairs) or 1.
            pairs = [(j, w / total) for j, w in pairs] + [(0, 0.)] * (4 * len(sets) - len(pairs))
            for n, s in enumerate(sets):
                self.columns['JOINTS_' + s][1].extend(j for j, _ in pairs[4 * n:4 * n + 4])
                self.columns['WEIGHTS_' + s][1].extend(w for _, w in pairs[4 * n:4 * n + 4])
        for target in self.targets:
            for flat in target.values():
                flat.extend((1 - t) * p + t * q for p, q in zip(flat[3 * a:3 * a + 3], flat[3 * b:3 * b + 3]))
        self.points.append(tuple((1 - t) * p + t * q for p, q in zip(self.points[a], self.points[b])))
        if self.skinned:
            self.linear.append([[(1 - t) * p + t * q for p, q in zip(r, s)] for r, s in zip(self.linear[a], self.linear[b])])
        self.count += 1
        return self.count - 1

    def shifted(self, v, d):
        """A copy of v moved by d (at rest)."""
        out = self.between(v, v, 0.)
        self.points[out] = tuple(p + q for p, q in zip(self.points[v], d))
        flat = self.columns['POSITION'][1]
        flat[3 * out:3 * out + 3] = [p + q for p, q in zip(flat[3 * v:3 * v + 3], self.back(v, d))]
        return out


def seam(face, line, low, high, front, unit):
    """Puts edges of the face along y = line(x) from low to high, seen from the front: (pairs of vertices on it, height above it).  unit: a length to measure by."""
    f = lambda p: p[1] - line(min(high, max(low, p[0])))

    def ahead(p):
        z = front.at(p[0], p[1])
        return z is not None and z - p[2] < .25 * unit
    for v in range(face.count):                 # a vertex almost on the line goes onto it, so that no slivers are made
        p = face.points[v]
        if low < p[0] < high and 0. < abs(f(p)) < .02 * unit and ahead(p):
            d = (0., -f(p), 0.)
            face.points[v] = tuple(a + b for a, b in zip(p, d))
            flat = face.columns['POSITION'][1]
            flat[3 * v:3 * v + 3] = [a + b for a, b in zip(flat[3 * v:3 * v + 3], face.back(v, d))]
    value = [f(p) if abs(f(p)) > 1e-4 * unit else 0. for p in face.points]
    before, made, pairs = face.count, {}, set()

    def split(a, b):
        """The vertex where the edge a b meets the line, or None."""
        key = (min(a, b), max(a, b))
        if key not in made:
            made[key] = None
            if value[a] * value[b] < 0:
                start, end, p, q = 0., 1., face.points[key[0]], face.points[key[1]]
                sign = f(p) > 0
                for _ in range(40):
                    t = (start + end) / 2.
                    start, end = (t, end) if (f([u + t * (v - u) for u, v in zip(p, q)]) > 0) == sign else (start, t)
                r = [u + start * (v - u) for u, v in zip(p, q)]
                if low <= r[0] <= high and ahead(r):
                    made[key] = face.between(key[0], key[1], start)
                    value.append(0.)
        return made[key]
    for n, (material, triangles) in enumerate(face.groups):
        out = []
        for t in triangles:
            ring = []
            for a, b in zip(t, t[1:] + t[:1]):
                ring.append(a)
                m = split(a, b)
                if m is not None:
                    ring.append(m)
            zero = [k for k, v in enumerate(ring) if value[v] == 0. and low - 1e-9 <= face.points[v][0] <= high + 1e-9 and ahead(face.points[v])]
            if len(zero) >= 2 and len(ring) > 3:
                a, b = zero[0], zero[-1]        # along the line into two rings
                parts = [p for p in (ring[a:b + 1], ring[b:] + ring[:a + 1]) if len(p) > 2]
                pairs.add((min(ring[a], ring[b]), max(ring[a], ring[b])))
            else:
                parts = [ring]
                if len(zero) == 2:
                    pairs.add((min(ring[zero[0]], ring[zero[1]]), max(ring[zero[0]], ring[zero[1]])))
            for part in parts:
                start = next((k for k, v in enumerate(part) if len(part) > 3 and v >= before), 0)      # from a new vertex, so that no face is flat
                part = part[start:] + part[:start]
                out += [(part[0], b, c) for b, c in zip(part[1:], part[2:])]
        face.groups[n] = (material, out)
    return pairs, f


def cut(face, mouth, front):
    """Opens the face along the line of the mouth: (faces of the pocket, number of cut edges)."""
    edges, f = seam(face, mouth.line, mouth.p['right'][0], mouth.p['left'][0], front, mouth.half)
    spot = lambda v: tuple(round(c, 6) for c in face.points[v])
    ends = {}
    for a, b in edges:
        for v, w in ((a, b), (b, a)):
            ends.setdefault(spot(v), set()).add(spot(w))
    corners = set(p for p, others in ends.items() if len(others) == 1)
    if len(edges) < 2:
        raise CompareRefused('mouth', 'no edges of mesh %s cross the line between left and right: check the places in the picture' % face.name)
    if any(len(o) > 2 for o in ends.values()) or len(corners) != 2:
        raise CompareRefused('cut_mouth', 'the line of the mouth does not run through mesh %s in one piece (it may be open already: leave cut_mouth out)' % face.name)
    on, twin = set(v for e in edges for v in e), {}
    for n, (material, triangles) in enumerate(face.groups):
        out = []
        for t in triangles:
            if any(v in on for v in t) and f([sum(face.points[v][k] for v in t) / 3. for k in range(2)]) < 0:
                t = tuple(v if v not in on or spot(v) in corners else twin[v] if v in twin else twin.setdefault(v, face.shifted(v, (0., 0., 0.))) for v in t)
            out.append(t)
        face.groups[n] = (material, out)
    face.lower = set(twin.values())
    # the pocket: from the upper lip back, over and forward to the lower lip
    line = sorted(set(spot(v) for v in on))
    pick = dict((spot(v), v) for v in on)
    deep, faces, rows = .9 * mouth.half, [], []
    for k, s in enumerate(line):
        v = pick[s]
        up, low = face.shifted(v, (0., 0., 0.)), face.shifted(v, (0., 0., 0.))
        bow = max(.05, 1. - ((s[0] - mouth.cx) / mouth.half) ** 2) ** .5
        rows.append((up, face.shifted(v, (0., .1 * mouth.half * bow, -deep * bow)), face.shifted(v, (0., -.1 * mouth.half * bow, -deep * bow)), low))
        face.lower |= {rows[-1][2], low}
    for a, b in zip(rows, rows[1:]):
        for i in range(3):                      # a lies at -x of b; seen from the front
            faces += [(a[i], a[i + 1], b[i + 1]), (a[i], b[i + 1], b[i])]
    inner = lambda t: _cross([q - p for p, q in zip(face.points[t[0]], face.points[t[1]])], [q - p for p, q in zip(face.points[t[0]], face.points[t[2]])])
    if sum(inner(t)[2] for t in faces) < 0:
        faces = [t[::-1] for t in faces]
    return faces, len(line)


# ---- targets ---------------------------------------------------------------------------------------------------------------

def _area_normals(face, points, weld):
    out = {}
    for _, triangles in face.groups:
        for t in triangles:
            a, b, c = (points[v] for v in t)
            n = _cross([q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)])
            for v in t:
                row = out.setdefault(weld[v], [0., 0., 0.])
                for k in range(3):
                    row[k] += n[k]
    return out


def shape(face, spec, parts, sliders):
    """[move at rest] of every vertex for one set of sliders."""
    eyes, mouth, brows = parts
    strength, moves = spec['strength'], []
    for v, p in enumerate(face.points):
        total = [0., 0., 0.]
        found = []
        if eyes:
            found += [eyes[s].move(p, sliders.get('close_' + s, 0.), sliders.get('close_at', .12)) for s in 'lr' if sliders.get('close_' + s)]
        if mouth and any(sliders.get(k) for k in ('open', 'wide', 'corners')):
            lower = v in face.lower or v not in face.upper and p[1] < mouth.line(min(mouth.p['left'][0], max(mouth.p['right'][0], p[0])))
            found.append(mouth.move(p, lower, sliders, strength))
        if brows and any(sliders.get(k) for k in ('brow_height', 'brow_tilt')):
            found += [b.move(p, sliders, strength) for b in brows.values()]
        for d in found:
            total = [a + b for a, b in zip(total, d)]
        moves.append(tuple(total))
    return moves


def _front_only(face, moves, front, depth):
    """Only the front of the head moves: what lies far behind it at the same place (back of the head, ears) stays."""
    out = []
    for v, d in enumerate(moves):
        if any(d) and v < face.pocket:
            z = front.at(face.points[v][0], face.points[v][1])
            if z is not None:
                f = _ease((z - face.points[v][2] - .5 * depth) / depth)
                d = tuple(f * c for c in d)
        out.append(d)
    return out


# ---- the tool ----------------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The expression_morphs reply (CompareRefused for a request or source refusal)."""
    spec = validate(args)
    data, label = cs.source_bytes(spec['model'], 'model', runs, import_folder)
    try:
        read = cc._load(data)
    except CompareRefused:
        raise
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
        raise CompareRefused('model', '%s cannot be read as a GLB: %s' % (label, error))
    missing = [m for m in spec['meshes'] if m not in read['meshes']]
    if missing:
        raise CompareRefused('meshes', 'the file has no mesh %s; it has %s' % (missing[0], ', '.join(list(read['meshes'])[:40])))
    places = cc._places(read)
    for name in spec['meshes']:
        if sum(n.get('mesh') == places[name][1] for n in read['nodes']) > 1:
            raise CompareRefused('meshes', 'mesh %s is used by several nodes' % name)
    faces = [Face(read, name) for name in spec['meshes']]
    first, warnings = faces[0], []
    size = max(max(p[k] for p in first.points) - min(p[k] for p in first.points) for k in range(2))
    front = Front(first.points, [t for _, ts in first.groups for t in ts], size / 40.)
    for key, where in [('eyes', s) for s in 'lr' if spec['eyes']] + [('brows', s) for s in 'lr' if spec['brows']] + ([('mouth', None)] if spec['mouth'] else []):
        thing = spec[key] if where is None else spec[key][where]
        for name, p in (thing.items() if isinstance(thing, dict) else enumerate(thing)):
            if front.at(*p) is None and name not in ('chin', 'top', 'bottom'):
                raise CompareRefused(key if where is None else '%s.%s' % (key, where), 'place %s [%g, %g] is not on the front of mesh %s: metres at rest, the face looks to +z' % (name, p[0], p[1], first.name))
    eyes = dict((s, Eye(e, front)) for s, e in spec['eyes'].items()) if spec['eyes'] else None
    mouth = Mouth(spec['mouth'], front) if spec['mouth'] else None
    brows = dict((s, Brow(b, eyes and eyes[s], front)) for s, b in spec['brows'].items()) if spec['brows'] else None
    taken = set(n for m in spec['meshes'] for n in read['meshes'][m]['targets'])
    clash = sorted(taken & set(spec['expressions']))
    if clash:
        raise CompareRefused('expressions', 'the file already has a morph target %s; choose another name' % clash[0])
    pocket, cut_edges = [], 0
    for eye in (eyes or {}).values():           # edges along both lids, so that they close on each other also where the mesh is coarse
        for line in (eye.upper, eye.lower):
            seam(first, line, eye.low, eye.high, front, eye.tall)
    for face in faces:
        face.pocket, face.upper = face.count, set()
    if spec['cut_mouth']:
        before = first.count
        pocket, cut_edges = cut(first, mouth, front)
        used = set(v for t in pocket for v in t)
        first.pocket = min(used)
        first.upper = (set(v for v in range(before, first.count)) - first.lower)
    width = spec['mouth'] and 2 * mouth.half or eyes and eyes['l'].wide or brows['l'].wide
    listed, made = [], dict((f.name, []) for f in faces)
    for name, sliders in spec['expressions'].items():
        entry = {'name': name, 'sliders': sliders, 'largest_move': 0.}
        for face in faces:
            moves = _front_only(face, shape(face, spec, (eyes, mouth, brows), sliders), front, width)
            made[face.name].append(moves)
            entry['largest_move'] = round(max(entry['largest_move'], max(map(_size, moves))), 5)
            turned = moving = 0
            for _, triangles in face.groups:
                for t in triangles:
                    if not any(any(moves[v]) for v in t):
                        continue
                    old = [face.points[v] for v in t]
                    new = [tuple(a + b for a, b in zip(face.points[v], moves[v])) for v in t]
                    a, b = (_cross([q - p for p, q in zip(s[0], s[1])], [q - p for p, q in zip(s[0], s[2])]) for s in (old, new))
                    moving += 1
                    turned += a[2] > 0 and b[2] < 0 and _size(b) > .02 * _size(a)
            if turned:
                entry['turned_faces'] = entry.get('turned_faces', 0) + turned
            if turned > MAX_TURNED * max(moving, 1) and turned > 4:
                warnings.append('%s: %d faces of mesh %s turn over; look at the picture, and use smaller values or check the places' % (name, turned, face.name))
        if entry['largest_move'] == 0:
            warnings.append('%s moves nothing: no vertices lie at the given places' % name)
        listed.append(entry)
    new = write(data, read, faces, made, list(spec['expressions']), pocket)
    again = cs.read_skinned(new, True)
    for face in faces:
        mesh = again['meshes'][face.name]
        if len(mesh['P']) // 3 != face.count or not set(spec['expressions']) <= set(mesh['targets']):
            raise ValueError('the written file does not hold mesh %s as expected' % face.name)
    for name, mesh in read['meshes'].items():
        if name not in spec['meshes'] and (again['meshes'][name]['P'] != mesh['P'] or again['meshes'][name]['influences'] != mesh['influences']):
            raise ValueError('mesh %s changed in the written file' % name)
    job, name = uuid.uuid4().hex, spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(new)
    digest = hashlib.sha256(new).hexdigest()
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(new), 'request': args}, out, indent=2)
    if mouth and not spec['cut_mouth'] and any(s.get('open') for s in spec['expressions'].values()):
        warnings.append('open only shows an inside when the lips are apart in the mesh; otherwise ask with cut_mouth true')
    from file_export import deliver_exports
    reply = {'job': job, 'file': name, 'sha256': digest, 'bytes': len(new), 'expressions': listed, 'vertices_added': sum(f.count - f.old for f in faces), 'warnings': warnings,
             'started_houdini': False, 'use': 'the .glb {"job", "sha256"} plays in Godot, Unity and Blender as blend shapes 0-1. To correct one, send the call again for the same model with '
                                              'its sliders in expressions; sliders of two expressions add up in the game'}
    if cut_edges:
        reply['mouth_cut_at'] = cut_edges
    if spec['picture']:
        try:
            reply['_picture'] = picture(new, spec, (eyes, mouth, brows), again)
        except Exception as error:              # the file is good without its picture
            from look_mesh import LookError
            if not isinstance(error, LookError):
                raise
            warnings.append('no picture: %s' % error)
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply


def write(data, read, faces, made, names, pocket):
    length = struct.unpack_from('<I', data, 12)[0]
    document, blob = json.loads(data[20:20 + length].decode('utf-8')), bytearray(read['blob'])
    blob.extend(b'\0' * (-len(blob) % 4))
    builder, base, views, start = glb_io._Builder(), len(document['accessors']), len(document['bufferViews']), len(blob)
    put = lambda *a, **k: base + builder.add(*a, **k)
    if pocket:
        document.setdefault('materials', []).append({'name': 'mouth_inside', 'doubleSided': True, 'pbrMetallicRoughness': {'baseColorFactor': [.12, .015, .02, 1.], 'metallicFactor': 0., 'roughnessFactor': 1.}})
    for n, face in enumerate(faces):
        mesh, attributes = document['meshes'][face.mesh_index], {}
        for key, (width, flat, accessor) in face.columns.items():
            kind = accessor['type']
            if key.startswith('JOINTS'):
                attributes[key] = put(glb_io.USHORT, kind, [int(v) for v in flat], glb_io.ARRAY_BUFFER)
            else:
                attributes[key] = put(glb_io.FLOAT, kind, [float(v) for v in flat], glb_io.ARRAY_BUFFER, bounds=key == 'POSITION')
        targets = [dict((k, put(glb_io.FLOAT, 'VEC3', [float(v) for v in flat], glb_io.ARRAY_BUFFER, bounds=k == 'POSITION')) for k, flat in row.items()) for row in face.targets]
        seen, weld = {}, []
        for v, p in enumerate(face.points):
            side = 0 if v < face.pocket else 1
            weld.append(seen.setdefault((tuple(round(c, 6) for c in p), v in face.lower, side), len(seen)))
        old = _area_normals(face, face.points, weld)
        normals = 'NORMAL' in face.columns and all('NORMAL' in t for t in face.targets)
        for moves in made[face.name]:
            row = {'POSITION': put(glb_io.FLOAT, 'VEC3', [float(c) for v, d in enumerate(moves) for c in (face.back(v, d) if any(d) else d)], glb_io.ARRAY_BUFFER, bounds=True)}
            if normals:
                new, flat = _area_normals(face, [tuple(a + b for a, b in zip(p, d)) for p, d in zip(face.points, moves)], weld), []
                for v in range(face.count):
                    a, b = _unit(old.get(weld[v], (0., 0., 0.))), _unit(new.get(weld[v], (0., 0., 0.)))
                    turn = tuple(q - p for p, q in zip(a, b)) if a and b else (0., 0., 0.)
                    flat += [float(c) for c in (face.back(v, turn) if _size(turn) > 1e-6 else (0., 0., 0.))]
                row['NORMAL'] = put(glb_io.FLOAT, 'VEC3', flat, glb_io.ARRAY_BUFFER)
            targets.append(row)
        kind, primitives = glb_io.UINT if face.count > 65535 else glb_io.USHORT, []
        groups = face.groups + ([(len(document['materials']) - 1, pocket)] if pocket and not n else [])
        for material, triangles in groups:
            item = {'attributes': attributes, 'mode': 4, 'targets': targets, 'indices': put(kind, 'SCALAR', [v for t in triangles for v in t], glb_io.ELEMENT_ARRAY_BUFFER)}
            if material is not None:
                item['material'] = material
            primitives.append(item)
        there = (mesh.get('extras') or {}).get('targetNames') or list(read['meshes'][face.name]['targets'])
        mesh['primitives'] = primitives
        mesh['weights'] = (list(mesh.get('weights', [])) + [0.] * len(there))[:len(there)] + [0.] * len(names)
        mesh['extras'] = dict(mesh.get('extras') or {}, targetNames=there + names)
        node = document['nodes'][cc._places(read)[face.name][0]]
        if 'weights' in node:
            node['weights'] = list(node['weights']) + [0.] * len(names)
        for animation in document.get('animations', []):     # a track of the old morphs needs a value for the new ones too
            for channel in animation['channels']:
                if channel['target'].get('path') == 'weights' and document['nodes'][channel['target'].get('node', -1)] is node and there:
                    sampler = dict(animation['samplers'][channel['sampler']])
                    flat = cs._accessor(read['document'], read['blob'], sampler['output'], read['cache'])[0]
                    sampler['output'] = put(glb_io.FLOAT, 'SCALAR', [float(x) for k in range(0, len(flat), len(there)) for x in list(flat[k:k + len(there)]) + [0.] * len(names)])
                    animation['samplers'].append(sampler)
                    channel['sampler'] = len(animation['samplers']) - 1
    document['bufferViews'] += [dict(v, byteOffset=v['byteOffset'] + start) for v in builder.views]
    document['accessors'] += [dict(a, bufferView=a['bufferView'] + views) for a in builder.accessors]
    blob += builder.blob
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', glb_io.MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text
            + struct.pack('<II', len(blob), glb_io.BIN_CHUNK) + bytes(blob))


def picture(data, spec, parts, read, tile=260, across=5):
    """PNG: the face at rest and in every expression, from the front."""
    import look_mesh as lm
    from picture_compare import encode
    whole = lm.load(data, 'x.glb', spec['meshes'])
    eyes, mouth, brows = parts
    xs, ys = [], []
    for e in (spec['eyes'] or {}).values():
        xs += [p[0] for p in e.values()]
        ys += [p[1] for p in e.values()]
    for b in (spec['brows'] or {}).values():
        xs += [p[0] for p in b]
        ys += [p[1] for p in b]
    if mouth:
        xs += [p[0] for p in spec['mouth'].values()]
        ys += [p[1] for p in spec['mouth'].values()]
    span = 1.5 * max(max(xs) - min(xs), max(ys) - min(ys))
    middle, step = ((min(xs) + max(xs)) / 2., (min(ys) + max(ys)) / 2.), span / tile
    model = whole.only(set(spec['meshes']))
    offsets = {}
    start = 0
    for name, mesh in read['meshes'].items():
        offsets[name] = start
        start += len(mesh['P']) // 3
    tiles, rest = [], list(model.points)
    for expression in [None] + list(spec['expressions']):
        points = list(rest)
        for name in spec['meshes'] if expression else ():
            mesh = dict(read['meshes'][name])
            mesh['P'] = [a + b for a, b in zip(mesh['P'], mesh['targets'][expression])]
            flat = cs._skinned(mesh, read['joints'])
            points[offsets[name]:offsets[name] + len(flat) // 3] = [tuple(flat[k:k + 3]) for k in range(0, len(flat), 3)]
        model.points = points
        drawing = lm.Drawing(model, lm.View(0), middle[0] - span / 2., middle[1] + span / 2., step, tile, tile)
        values = lm.colours(drawing, .45)
        tiles.append([b''.join(bytes(p) if p else b'\xff\xff\xff' for p in values[k:k + tile]) for k in range(0, tile * tile, tile)])
    blank, rows = [b'\xff\xff\xff' * tile] * tile, []
    for k in range(0, len(tiles), across):
        line = tiles[k:k + across]
        line += [blank] * (min(across, len(tiles)) - len(line))
        rows += [b''.join(t[r] for t in line) for r in range(tile)]
    return encode(len(rows[0]) // 3, rows)
