"""hair_locks: hair as closed locks along paths, written as a .glb with uv along each lock.  No Houdini, no job budget.

A lock is a flat, rounded tube that grows from its root, is widest near the root and runs to a point.  Its flat side faces
away from the head.  Locks between two others are blended around the head; with the head given, locks are kept outside it
and a cap of hair can be laid over the skull.  hair_fit.py moves the locks to the outline of drawn hair.  The reply holds bone places for character_rig.  Python 3 (parent).
"""
import hashlib
import json
import math
import os
import random
import uuid

import character_rig as cr
import compare_skinned as cs
import glb_io
import hair_fit
import picture_views as pv
from compare_skinned import CompareRefused
from picture_trace import spaced

RECORD = 'HAIR.json'
MAX_LOCKS = 120         # given
MAX_ALL = 400           # with mirrored and blended ones
MAX_PATH = 32
MAX_TRIANGLES = 100000
FINE = 48               # places a path is smoothed to
KEYS = {'locks', 'fill', 'center', 'head', 'cap', 'sides', 'segments', 'uv', 'chain_links', 'material', 'seed', 'name', 'fit'}
SHAPE = {'width': (.0005, 5., .03), 'thickness': (.0002, 5., .012), 'root': (.05, 2., .6), 'tip': (0., 2., 0.), 'belly': (.05, .95, .3),
         'ridge': (0., 1., .4), 'twist': (-1080., 1080., 0.)}
LOCK = {'name', 'path', 'mirror'} | set(SHAPE)
FILL = {'from', 'to', 'count', 'vary'}


# ---- request --------------------------------------------------------------------------------------------------------

def _whole(value, low, high, default, where):
    if value is None:
        return default
    if type(value) is not int or not low <= value <= high:
        raise CompareRefused(where, 'needs a whole number from %d to %d' % (low, high))
    return value


def _name(value, where, taken):
    if not isinstance(value, str) or not cr.NAME.match(value) or value in taken:
        raise CompareRefused(where, 'needs its own name of small letters, digits and _, starting with a letter')
    taken.add(value)
    return value


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or not {'locks', 'center'} <= set(args):
        raise CompareRefused('', 'hair_locks takes locks and center; optional ' + ', '.join(sorted(KEYS - {'locks', 'center'})))
    spec = {'center': pv.vector(args['center'], 3, -1e4, 1e4, 'center'), 'sides': _whole(args.get('sides'), 3, 16, 6, 'sides'),
            'segments': _whole(args.get('segments'), 2, 32, 8, 'segments'), 'chain_links': _whole(args.get('chain_links'), 0, 6, 3, 'chain_links'),
            'seed': _whole(args.get('seed'), 0, 65535, 0, 'seed'), 'uv': args.get('uv', 'shared'), 'locks': [], 'fill': [], 'head': None, 'cap': None,
            'name': args.get('name', 'hair'), 'material': cr._material(args.get('material', {}), 'material')}
    if spec['uv'] not in ('shared', 'own', 'packed'):
        raise CompareRefused('uv', 'needs shared, own or packed')
    if not isinstance(spec['name'], str) or not cr.NAME.match(spec['name']):
        raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    locks, taken = args['locks'], set()
    if not isinstance(locks, list) or not 1 <= len(locks) <= MAX_LOCKS:
        raise CompareRefused('locks', 'needs 1 to %d locks' % MAX_LOCKS)
    for n, item in enumerate(locks):
        where = 'locks[%d]' % n
        if not isinstance(item, dict) or set(item) - LOCK or not {'name', 'path'} <= set(item):
            raise CompareRefused(where, 'takes name and path; optional ' + ', '.join(sorted(LOCK - {'name', 'path'})))
        lock = {'name': _name(item['name'], where + '.name', taken), 'mirror': item.get('mirror', False), 'given': True}
        if type(lock['mirror']) is not bool:
            raise CompareRefused(where + '.mirror', 'needs true or false')
        path = item['path']
        if not isinstance(path, list) or not 2 <= len(path) <= MAX_PATH:
            raise CompareRefused(where + '.path', 'needs 2 to %d places [x, y, z] from the root to the tip' % MAX_PATH)
        lock['path'] = [pv.vector(p, 3, -1e4, 1e4, '%s.path[%d]' % (where, k)) for k, p in enumerate(path)]
        if any(math.dist(a, b) < 1e-5 for a, b in zip(lock['path'], lock['path'][1:])):
            raise CompareRefused(where + '.path', 'two places in a row are the same')
        for key, (low, high, default) in SHAPE.items():
            lock[key] = pv.number(item.get(key), low, high, default, '%s.%s' % (where, key))
        spec['locks'].append(lock)
        if lock['mirror']:
            _name(lock['name'] + '_m', where + '.name', taken)
            spec['locks'].append(dict(lock, name=lock['name'] + '_m', path=[(-x, y, z) for x, y, z in lock['path']], twist=-lock['twist']))
    fill, total = args.get('fill', []), len(spec['locks'])
    if not isinstance(fill, list):
        raise CompareRefused('fill', 'needs a list')
    for n, item in enumerate(fill):
        where = 'fill[%d]' % n
        if not isinstance(item, dict) or set(item) - FILL or not {'from', 'to', 'count'} <= set(item):
            raise CompareRefused(where, 'needs from, to (names of locks) and count; optional vary')
        for key in ('from', 'to'):
            if not isinstance(item[key], str) or item[key] not in taken:
                raise CompareRefused('%s.%s' % (where, key), 'needs the name of a lock (a mirrored one is called <name>_m)')
        if item['from'] == item['to']:
            raise CompareRefused(where, 'from and to are the same lock')
        spec['fill'].append({'from': item['from'], 'to': item['to'], 'count': _whole(item['count'], 1, 40, 1, where + '.count'),
                             'vary': pv.number(item.get('vary'), 0, .5, 0., where + '.vary')})
        total += spec['fill'][-1]['count']
    if total > MAX_ALL or total * (2 * spec['sides'] * spec['segments']) > MAX_TRIANGLES:
        raise CompareRefused('locks', 'too much hair: at most %d locks and %d triangles in all' % (MAX_ALL, MAX_TRIANGLES))
    if 'head' in args:
        head = args['head']
        if not isinstance(head, dict) or set(head) - {'file', 'job', 'sha256', 'meshes', 'box', 'gap'}:
            raise CompareRefused('head', 'takes file or job, sha256; optional meshes, box, gap')
        try:
            spec['head'] = dict(pv.model_request(dict((k, v) for k, v in head.items() if k != 'gap')), gap=pv.number(head.get('gap'), 0, 1, .002, 'head.gap'))
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('model', 'head', 1), str(refused))
    if 'cap' in args:
        cap = args['cap']
        if spec['head'] is None or not isinstance(cap, dict) or set(cap) - {'low', 'high', 'lift'} or not {'low', 'high'} <= set(cap):
            raise CompareRefused('cap', 'needs {"low", "high"}: the box of the skull where hair grows, optional lift; and head')
        low, high = (pv.vector(cap[k], 3, -1e4, 1e4, 'cap.' + k) for k in ('low', 'high'))
        if not all(a < b for a, b in zip(low, high)):
            raise CompareRefused('cap', 'low must lie below high on every axis')
        spec['cap'] = {'low': low, 'high': high, 'lift': pv.number(cap.get('lift'), 0, 1, .003, 'cap.lift')}
    spec['fit'] = hair_fit.validate(args['fit'], taken, spec['head'] is not None) if 'fit' in args else None
    return spec


def tool_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    name = {'type': 'string', 'pattern': cr.NAME.pattern.replace(r'\Z', '$')}
    notes = {'width': 'metres, across, at the widest place', 'thickness': 'metres, away from the head', 'root': 'width at the root as a share of width',
             'tip': 'width at the tip as a share of width; 0 runs to a point', 'belly': 'where along the lock it is widest, 0 root to 1 tip',
             'ridge': '0 rounded outside, 1 a sharp ridge along the middle', 'twist': 'degrees around the path from root to tip'}
    shape = dict((k, {'type': 'number', 'minimum': low, 'maximum': high, 'default': default, 'description': notes[k]}) for k, (low, high, default) in SHAPE.items())
    model = dict(pv.request_schema()['model'])
    material = cr.tool_schema()['properties']['parts']['items']['properties']['material']
    return {'type': 'object', 'required': ['locks', 'center'], 'additionalProperties': False, 'properties': {
        'locks': {'type': 'array', 'minItems': 1, 'maxItems': MAX_LOCKS, 'items': {'type': 'object', 'required': ['name', 'path'], 'additionalProperties': False, 'properties': dict(
            shape, name=name, path={'type': 'array', 'items': vec, 'minItems': 2, 'maxItems': MAX_PATH,
                                    'description': 'root to tip in metres, such as a path of picture_trace; a smooth curve is laid through it. Begin a little inside the head'},
            mirror={'type': 'boolean', 'default': False, 'description': 'also make it on the other side (x to -x), called <name>_m'})}},
        'fill': {'type': 'array', 'items': {'type': 'object', 'required': ['from', 'to', 'count'], 'additionalProperties': False, 'properties': {
            'from': name, 'to': name, 'count': {'type': 'integer', 'minimum': 1, 'maximum': 40},
            'vary': {'type': 'number', 'minimum': 0, 'maximum': .5, 'default': 0, 'description': 'random share by which length and width differ'}}},
            'description': 'locks blended between two others, around the head: draw a few and fill the rest'},
        'center': dict(vec, description='middle of the skull; the flat side of the locks turns away from it'),
        'head': dict(model, description='the head or body, as model of picture_compare: locks are pushed out until gap metres lie between them and it (the first tenth '
                                        'at the root stays), and cap needs it', properties=dict(model['properties'], gap={'type': 'number', 'minimum': 0, 'maximum': 1, 'default': .002})),
        'cap': {'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False, 'description': 'a layer over the skull in the colour of the hair, so no skin shows between the locks: '
                'the faces of head inside this box, lift metres off it', 'properties': {'low': vec, 'high': vec, 'lift': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': .003}}},
        'sides': {'type': 'integer', 'minimum': 3, 'maximum': 16, 'default': 6, 'description': 'points around a lock'},
        'segments': {'type': 'integer', 'minimum': 2, 'maximum': 32, 'default': 8, 'description': 'steps along a lock; a lock has about 2 x sides x segments triangles'},
        'uv': {'type': 'string', 'enum': ['shared', 'own', 'packed'], 'default': 'shared', 'description': 'v runs from the root (1, top of the picture) to the tip (0). shared: every lock shows the whole picture '
               '(one drawn strand serves all); own: each lock has its own column; packed: each lock has a place of its own in its true size, for paint, bake and surface'},
        'fit': hair_fit.schema(name),
        'chain_links': {'type': 'integer', 'minimum': 0, 'maximum': 6, 'default': 3, 'description': 'bones per lock in chains of the reply; 0: none'},
        'material': material, 'seed': {'type': 'integer', 'minimum': 0, 'maximum': 65535, 'default': 0}, 'name': dict(name, default='hair', description='file name without .glb')}}


# ---- small vectors --------------------------------------------------------------------------------------------------

def _sub(a, b):
    return tuple(p - q for p, q in zip(a, b))


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b))


def _cross(a, b):
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(v):
    size = math.sqrt(_dot(v, v))
    return tuple(k / size for k in v) if size > 1e-12 else None


# ---- locks ----------------------------------------------------------------------------------------------------------

def smooth_path(points, count):
    """count places evenly spaced along a smooth curve through the points."""
    if len(points) > 2:
        ends = [tuple(2 * a - b for a, b in zip(points[0], points[1]))] + list(points) + [tuple(2 * a - b for a, b in zip(points[-1], points[-2]))]
        fine = []
        for p, a, b, q in zip(ends, ends[1:], ends[2:], ends[3:]):
            for k in range(8):
                t = k / 8.
                fine.append(tuple(.5 * (2 * a[i] + (b[i] - p[i]) * t + (2 * p[i] - 5 * a[i] + 4 * b[i] - q[i]) * t * t + (3 * a[i] - p[i] - 3 * b[i] + q[i]) * t ** 3) for i in range(3)))
        points = fine + [points[-1]]
    return spaced(points, count)


def _away(p, center):
    """From the head to p; below its middle, straight to the side, since hair hangs there."""
    return p[0] - center[0], max(0., p[1] - center[1]), p[2] - center[2]


def blend(one, two, t, center):
    """A lock between two: directions and distances from the middle of the head are blended apart, so it goes around the head."""
    path = []
    for p, q in zip(smooth_path(one['path'], FINE), smooth_path(two['path'], FINE)):
        a, b = _away(p, center), _away(q, center)
        ra, rb, ua, ub = math.sqrt(_dot(a, a)), math.sqrt(_dot(b, b)), _unit(a), _unit(b)
        turned = _unit(tuple((1 - t) * m + t * n for m, n in zip(ua, ub))) if ua and ub else None
        low = [min(0., v[1] - center[1]) for v in (p, q)]
        away = tuple(((1 - t) * ra + t * rb) * k for k in turned) if turned else tuple((1 - t) * m + t * n for m, n in zip(a, b))
        path.append((center[0] + away[0], center[1] + away[1] + (1 - t) * low[0] + t * low[1], center[2] + away[2]))
    out = dict((k, (1 - t) * one[k] + t * two[k]) for k in SHAPE)
    out['path'] = path
    return out


def filled(spec):
    """The given locks and those of fill."""
    by_name, out, dice = dict((lock['name'], lock) for lock in spec['locks']), list(spec['locks']), random.Random(spec['seed'])
    for n, item in enumerate(spec['fill']):
        for k in range(item['count']):
            lock = blend(by_name[item['from']], by_name[item['to']], (k + 1.) / (item['count'] + 1), spec['center'])
            if item['vary']:
                kept = 1. - item['vary'] * dice.random()
                lock['path'] = lock['path'][:max(3, int(round(kept * FINE)))]
                lock['width'] *= 1. + item['vary'] * (2 * dice.random() - 1)
            out.append(dict(lock, name='fill%d_%d' % (n, k), given=False))
    return out


def frames(path, center):
    """[(place, across, outward)] along a path: outward turns away from the head and does not flip."""
    out, before = [], None
    for k, p in enumerate(path):
        along = _unit(_sub(path[min(k + 1, len(path) - 1)], path[max(k - 1, 0)])) or (0., -1., 0.)
        flat = lambda v: tuple(a - _dot(v, along) * b for a, b in zip(v, along))
        radial = flat(_away(p, center))
        strong = min(1., math.sqrt(_dot(radial, radial)) / max(1e-9, math.dist(p, center)) * 2)
        radial = _unit(radial)
        kept = _unit(flat(before)) if before else None
        if radial and kept:
            outward = _unit(tuple((1 + strong) * a * (strong > .05) + b for a, b in zip(radial, kept))) if _dot(radial, kept) > -.5 else kept
        else:
            outward = radial or kept or _unit(flat((0., 0., 1.))) or _unit(flat((1., 0., 0.)))
        before = outward
        out.append((p, _cross(along, outward), outward))
    return out


def _profile(lock, t):
    belly = lock['belly']
    low, share = (lock['root'], t / belly) if t < belly else (lock['tip'], (1 - t) / (1 - belly))
    return low + (1 - low) * math.sin(min(1., share) * math.pi / 2)


def tube(lock, path, center, sides, segments):
    """(points, uv, triangles, first point of each place that two points share) of one closed lock."""
    pointed, points, uv, triangles, twin = lock['tip'] <= 0, [], [], [], {}
    rows = frames(path, center)
    for k in range(segments if pointed else segments + 1):
        t = k / float(segments)
        (p, across, outward), size, turn = rows[k], _profile(lock, t), math.radians(lock['twist'] * t)
        c, s = math.cos(turn), math.sin(turn)
        across, outward = tuple(c * a + s * b for a, b in zip(across, outward)), tuple(c * b - s * a for a, b in zip(across, outward))
        for i in range(sides + 1):
            angle = 2 * math.pi * i / sides - math.pi / 2       # begins in the middle of the inner side, where the uv seam hides
            x, y = math.cos(angle), math.sin(angle)
            y = (1 - lock['ridge']) * y + lock['ridge'] * (1 - abs(x)) if y > 0 else .5 * y   # flatter towards the head
            if i == sides:
                twin[len(points)] = len(points) - sides
            points.append(tuple(p[a] + .5 * size * (lock['width'] * x * across[a] + 1.333 * lock['thickness'] * y * outward[a]) for a in range(3)))
            uv.append((i / float(sides), 1. - t))
    ring = sides + 1
    for k in range(segments - 1 if pointed else segments):
        for i in range(sides):
            a, b = k * ring + i, k * ring + i + 1
            triangles += [(a, a + ring, b), (b, a + ring, b + ring)]
    for i in range(1, sides - 1):
        triangles.append((0, i, i + 1))
    last = (segments - 1 if pointed else segments) * ring
    if pointed:
        tip = len(points)
        points.append(path[segments])
        uv.append((.5, 0.))
        triangles += [(last + i, tip, last + i + 1) for i in range(sides)]
    else:
        triangles += [(last, last + i + 1, last + i) for i in range(1, sides - 1)]
    return points, uv, triangles, twin


# ---- the head -------------------------------------------------------------------------------------------------------

class Head(object):
    def __init__(self, model):
        from surface_query import Surface
        used = sorted(set(v for t in model.triangles for v in t))
        new = dict((v, k) for k, v in enumerate(used))
        self.points, self.triangles = [model.points[v] for v in used], [tuple(new[v] for v in t) for t in model.triangles]
        self.surface = Surface(self.points, self.triangles)
        self.tall = max(p[1] for p in self.points) - min(p[1] for p in self.points)
        self.surface.place(self.points, max(self.tall / 40., 1e-4))

    def outside(self, path, thickness, gap, reach):
        """(path moved out of the head, farthest move): the first tenth keeps its place and the next eases in."""
        out, most, faces = [], 0., None
        for k, p in enumerate(path):
            t = k / (len(path) - 1.)
            found, share = self.surface.nearest(p, reach, faces), min(1., max(0., (t - .1) / .15))
            if found and share:
                distance, faces, bary, side = found
                off = distance if side >= 0 else -distance
                wanted = gap + .35 * thickness
                if off < wanted:
                    n = self.surface.normal(faces)
                    move = share * (wanted - off)
                    p, most = tuple(a + move * b for a, b in zip(p, n)), max(most, move)
            out.append(p)
        return out, most

    def cap(self, box):
        """(points, triangles) of the skull inside the box, lifted off it."""
        kept = [t for t in self.triangles if all(box['low'][k] <= sum(self.points[v][k] for v in t) / 3. <= box['high'][k] for k in range(3))]
        if not kept:
            raise CompareRefused('cap', 'no face of head lies in this box')
        flat = cr._normals(self.points, [v for t in self.triangles for v in t])
        used = sorted(set(v for t in kept for v in t))
        new = dict((v, k) for k, v in enumerate(used))
        return [tuple(self.points[v][k] + box['lift'] * flat[3 * v + k] for k in range(3)) for v in used], [tuple(new[v] for v in t) for t in kept]


# ---- tool -----------------------------------------------------------------------------------------------------------

def _mesh(name, points, uv, triangles, normals):
    return {'name': name, 'world': None, 'skinned': False, 'positions': [float(v) for p in points for v in p], 'normals': normals, 'uvs': [float(v) for p in uv for v in p],
            'primitives': [{'indices': [v for t in triangles for v in t], 'material': 0}], 'joints': None, 'weights': None, 'targets': []}


def build(locks, spec, head, warnings):
    """The locks as one mesh: points, uv, triangles, normals; owner: the lock of each point; paths and sizes (girth, length)
    of the locks; moved: how many were pushed out of the head."""
    out = {'points': [], 'uv': [], 'triangles': [], 'normals': [], 'owner': [], 'paths': [], 'sizes': [], 'moved': 0}
    for n, lock in enumerate(locks):
        path = smooth_path(lock['path'], FINE)
        if head:
            path, most = head.outside(path, lock['thickness'], spec['head']['gap'], .25 * head.tall)
            out['moved'] += most > .001
            if most > .02 * head.tall + lock['thickness'] and lock['given']:
                warnings.append('%s ran up to %.3g m through the head and was pushed out: look at it with picture_compare' % (lock['name'], most))
        length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
        path = spaced(path, spec['segments'] + 1)
        steps = [_unit(_sub(b, a)) for a, b in zip(path, path[1:])]
        bend = max([0.] + [math.degrees(math.acos(max(-1., min(1., _dot(a, b))))) for a, b in zip(steps, steps[1:]) if a and b])
        if bend > 60 and lock['given']:
            warnings.append('%s bends %.0f degrees in one step: more segments or a smoother path' % (lock['name'], bend))
        P, U, T, twin = tube(lock, path, spec['center'], spec['sides'], spec['segments'])
        N = cr._normals([P[twin.get(k, k)] for k in range(len(P))], [v for t in T for v in t])
        if spec['uv'] == 'own':
            U = [((n + .02 + .96 * u) / len(locks), v) for u, v in U]
        out['triangles'] += [tuple(len(out['points']) + v for v in t) for t in T]
        out['points'] += P
        out['uv'] += U
        out['normals'] += N
        out['owner'] += [n] * len(P)
        out['paths'].append(path)
        ring = spec['sides'] + 1
        out['sizes'].append((max(sum(math.dist(P[k + i], P[k + i + 1]) for i in range(spec['sides'])) for k in range(0, len(P) - ring + 1, ring)), length))
    return out


def run(args, runs, import_folder=None):
    """The hair_locks reply (CompareRefused for a request or file refusal)."""
    spec, warnings, head, images = validate(args), [], None, cr.Images()
    material = cr._given_material({'name': spec['name'], 'material': spec['material']}, '', images, runs, import_folder)
    if spec['head']:
        try:
            model, _ = pv.load_model(spec['head'], runs, import_folder)
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('model', 'head', 1), str(refused))
        head = Head(model)
    locks, fitted = filled(spec), None
    if spec['fit']:
        figures = pv.load_figures(spec['fit']['pictures'], spec['fit']['tolerance'], runs, import_folder)
        locks, fitted = hair_fit.run(spec['fit'], locks, lambda now: build(now, spec, head, []), (head.points, head.triangles) if head else None, figures)
        fitted['locks'] = [{'name': lock['name'], 'path': [[round(v, 4) for v in p] for p in lock['path']]} for lock in locks if lock['given']]
    hair = build(locks, spec, head, warnings)
    points, uv, sizes, cap = hair['points'], hair['uv'], hair['sizes'], None
    if spec['cap']:
        P, T = head.cap(spec['cap'])
        low, high = [min(p[k] for p in P) for k in (0, 2)], [max(p[k] for p in P) for k in (0, 2)]
        sizes.append((max(high[0] - low[0], 1e-6), max(high[1] - low[1], 1e-6)))
        cap = [((p[0] - low[0]) / sizes[-1][0], (high[1] - p[2]) / sizes[-1][1]) for p in P] if spec['uv'] == 'packed' else [(.5, .9)] * len(P)     # seen from above
    if spec['uv'] == 'packed':
        corners, scale = hair_fit.packed(sizes)
        place = lambda k, at: tuple(corners[k][i] + at[i] * sizes[k][i] * scale for i in (0, 1))
        uv = [place(k, at) for k, at in zip(hair['owner'], uv)]
        cap = [place(-1, at) for at in cap or []]
    meshes = [_mesh('hair', points, uv, hair['triangles'], hair['normals'])]
    if spec['cap']:
        meshes.append(_mesh('cap', P, cap, T, cr._normals(P, [v for t in T for v in t])))
    listed, chains = [], []
    for lock, path in zip(locks, hair['paths']):
        if lock['given']:
            length = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
            listed.append({'name': lock['name'], 'length': round(length, 4), 'root': [round(v, 4) for v in path[0]], 'tip': [round(v, 4) for v in path[-1]]})
            if spec['chain_links']:
                chains.append({'name': lock['name'], 'bone': 'head', 'points': [[round(v, 5) for v in p] for p in spaced(path, spec['chain_links'] + 1)]})
    data = glb_io.write_glb({'joints': [], 'meshes': meshes, 'materials': [material], 'images': images.items})
    if len(data) > cs.MAX_BYTES:
        raise CompareRefused('locks', 'the file would be larger than %d bytes' % cs.MAX_BYTES)
    read = cs.read_skinned(data, triangles=True)
    for mesh in meshes:
        if len(read['meshes'][mesh['name']]['triangles']) != len(mesh['primitives'][0]['indices']):
            raise ValueError('the written file does not hold the expected faces')
    if len(chains) > cr.MAX_CHAINS or len(chains) * spec['chain_links'] > cr.MAX_BONES - 21:
        warnings.append('chains has more bones than character_rig takes (%d chains, %d bones in all): give it the chains of the long locks only; the others follow the '
                        'nearest one' % (cr.MAX_CHAINS, cr.MAX_BONES))
    job, digest, name = uuid.uuid4().hex, hashlib.sha256(data).hexdigest(), spec['name'] + '.glb'
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(data)
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(data), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    low, high = [min(p[k] for p in points) for k in range(3)], [max(p[k] for p in points) for k in range(3)]
    reply = {'job': job, 'file': name, 'sha256': digest, 'bytes': len(data), 'locks_in_all': len(locks), 'locks': listed, 'pushed_out_of_the_head': hair['moved'],
             'meshes': [{'name': m['name'], 'vertices': len(m['positions']) // 3, 'triangles': len(m['primitives'][0]['indices']) // 3} for m in meshes],
             'bounds': {'low': [round(v, 4) for v in low], 'high': [round(v, 4) for v in high]}, 'chains': chains, **({'fit': fitted} if fitted else {}), 'warnings': warnings, 'started_houdini': False,
             'use': '{"job", "sha256"} is a model for picture_compare and a part for character_rig: bind chains with chains of this reply for long hair, bind rigid with bone head for short '
                    'hair. To change the hair send the locks again with other numbers.'}
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
