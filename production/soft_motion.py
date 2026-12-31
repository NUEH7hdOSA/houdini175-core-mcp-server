"""soft_motion: soft places of a character (belly, upper arms, thighs, calves, cheeks ...) that lag behind and settle after a landing.  No Houdini.

For every soft place the tissue under the skin is solved once (soft_shapes.py).  What it can do becomes a few morph targets, and each of
them is one damped spring that the motion of a joint drives.  The same springs are used three times: baked into the animations of the
file, played live on a page for the user, and written down with a script for Godot, which moves the morphs in the game for any motion.
The model keeps its skeleton, weights, points, animations and morph targets.  Python 3 with numpy (parent).
"""
import json
import math
import os
import re
import struct

import clothes_check as cc
import compare_skinned as cs
import motion_check as mc
import motion_presets as presets
from compare_skinned import CompareRefused
from glb_io import ARRAY_BUFFER, BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, UINT, USHORT, _accessor, _pack, inverse, multiply
from number_arrays import packed

KEYS = {'skin', 'mesh', 'follow', 'places', 'shapes', 'motions', 'joints', 'bake', 'name', 'page', 'open'}
PLACE_KEYS = {'ready', 'name', 'from', 'to', 'reach', 'depth', 'fat', 'muscle', 'tension', 'hertz', 'settle', 'amount', 'limit', 'joint', 'mirror'}
READY = ('belly', 'thighs', 'calves', 'upper_arms')
READY_MOTIONS = ('jump', 'walk', 'run', 'twist')
NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,31}\Z')
MAX_PLACES, MAX_FOLLOW, MAX_MOTIONS, MAX_VERTICES = 16, 16, 6, 120000
FPS = 60.
MAX_SECONDS = 60.          # of one animation that gets the morph tracks
SETTLE, TENSION = .35, .3
HERTZ_RANGE = 2., 25.       # of what the tissue is worked out to do
TURNED = .02               # a face this much smaller than before is no evidence of a fold
ABOUT = ('Springs of soft places for a game, one per morph target. Every frame: p = world place of the joint times anchor; the change of its speed '
         'since the last frame, turned back into the axes of the joint and with the sign changed, plus (gravity in the axes of the joint - 9.81 down) dt, '
         'times push gives a blow to each spring: v += amount push . blow. Then x\'\' = -omega^2 x - 2 decay x\'. value = x size / limit; the values of '
         'a place are scaled by tanh(r)/r with r their length. Another tension t of the muscle than the one given: omega times sqrt(1 - muscle + muscle tighten^(t - tension)), '
         'decay times (1 + t) / (1 + tension). Metres, seconds, column vectors; anchor, push and down are in the rest axes of the joint.')


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    base = cc.tool_schema()['properties']
    name = {'type': 'string', 'minLength': 1, 'maxLength': 128}
    number = lambda low, high, text, **more: dict({'type': 'number', 'minimum': low, 'maximum': high, 'description': text}, **more)
    vec = lambda text: {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3, 'description': text}
    place = {'type': 'object', 'additionalProperties': False, 'properties': {
        'ready': {'type': 'string', 'enum': list(READY), 'description': 'find it from the skeleton; the values below then change it. Or give name, from and reach'},
        'name': {'type': 'string', 'maxLength': 32, 'description': 'of a place of your own; its morphs are soft_NAME_1 ...'},
        'from': vec('metres at rest: the middle of the soft place, a little under the skin, or one end of its line'), 'to': vec('the other end of the line'),
        'reach': number(.002, 2, 'metres around the line; the softness fades to 0 there'), 'depth': number(.001, 2, 'metres of soft tissue under the skin; default half of reach'),
        'fat': number(.3, 3, 'how much fat there is compared with what the form of the body suggests: 2 swings slower and farther, .5 faster and less', default=1),
        'muscle': number(.1, .9, 'the share of muscle in all that lies between skin and bone, under the fat: .7 athletic, .3 soft. Without it muscle and fat count as one mixture'),
        'tension': number(0, 1, 'of that muscle: 0 slack, 1 tensed: quicker, smaller, sooner over; the script and the page can change it while it runs', default=TENSION),
        'hertz': number(1, 30, 'swings per second, lower is softer and larger; default: worked out from the thickness of the soft tissue and fat'),
        'settle': number(.05, 5, 'seconds until a twentieth of a swing is left', default=SETTLE), 'amount': number(0, 5, 'strength', default=1),
        'limit': number(.0005, 1, 'metres the skin moves at most; default .8 of depth'),
        'joint': dict(name, description='whose motion drives it; default the one the place follows most'),
        'mirror': {'type': 'boolean', 'default': False, 'description': 'also at -x: gives NAME_l at +x and NAME_r'}}}
    return {'type': 'object', 'required': ['skin', 'mesh', 'places'], 'additionalProperties': False, 'properties': {
        'skin': base['skin'], 'mesh': dict(name, description='the skinned mesh of the body'),
        'follow': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': MAX_FOLLOW, 'description': 'meshes that lie on the body and swing with it: tight clothes, straps, a face of its own'},
        'places': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PLACES, 'items': {'oneOf': [{'type': 'string', 'enum': list(READY)}, place]}},
        'shapes': {'type': 'integer', 'minimum': 3, 'maximum': 6, 'description': 'morph targets per place; 6 follows quick motions better. Default 3, with muscle 6'},
        'motions': {'type': 'array', 'minItems': 1, 'maxItems': MAX_MOTIONS, 'items': {'oneOf': [{'type': 'string', 'enum': list(READY_MOTIONS)}, base['motions']['items']['oneOf'][1]]}, 'description': 'to measure and to show: %s, or as in clothes_check. Default: the four' % ', '.join(READY_MOTIONS)},
        'joints': base['joints'],
        'bake': {'type': 'boolean', 'default': True, 'description': 'write the swinging into every animation of the file, for players without a script'},
        'name': {'type': 'string', 'maxLength': 64, 'default': 'soft', 'description': 'file name without .glb'},
        'page': {'type': 'boolean', 'default': True, 'description': 'make a page that plays it with sliders'},
        'open': {'type': 'boolean', 'default': True, 'description': "show the page in the user's default browser"}}}


def _vector(value, where):
    if not isinstance(value, list) or len(value) != 3 or not all(type(c) in (int, float) and math.isfinite(c) and abs(c) < 1e4 for c in value):
        raise CompareRefused(where, 'needs three numbers (metres)')
    return [float(c) for c in value]


def _named(value, where):
    if not isinstance(value, str) or not cs.MESH_NAME.match(value):
        raise CompareRefused(where, 'needs a name')
    return value


def _place(item, where):
    if isinstance(item, str):
        item = {'ready': item}
    if not isinstance(item, dict) or set(item) - PLACE_KEYS or ('ready' in item) == ('name' in item):
        raise CompareRefused(where, 'needs ready (%s), or name, from and reach; optional: %s' % (', '.join(READY), ', '.join(sorted(PLACE_KEYS - {'ready', 'name', 'from', 'reach'}))))
    out = {}
    if 'ready' in item:
        if item['ready'] not in READY:
            raise CompareRefused(where + '.ready', 'is one of %s. Any other place, such as a cheek, needs name, from and reach' % ', '.join(READY))
        if set(item) & {'from', 'to', 'joint', 'mirror'}:
            raise CompareRefused(where, 'a ready place finds its line, joint and both sides itself')
        out['ready'] = item['ready']
    else:
        if not isinstance(item['name'], str) or not NAME.match(item['name']):
            raise CompareRefused(where + '.name', 'needs 1 to 32 letters, digits or _, a letter first')
        if not {'from', 'reach'} <= set(item):
            raise CompareRefused(where, 'needs from (a place under the skin) and reach')
        out['name'], out['from'] = item['name'], _vector(item['from'], where + '.from')
        out['to'] = _vector(item['to'], where + '.to') if 'to' in item else out['from']
        if 'joint' in item:
            out['joint'] = _named(item['joint'], where + '.joint')
        if type(item.get('mirror', False)) is not bool:
            raise CompareRefused(where + '.mirror', 'needs true or false')
        out['mirror'] = item.get('mirror', False)
        if out['mirror'] and abs(out['from'][0]) < 1e-4:
            raise CompareRefused(where + '.mirror', 'the place lies on x = 0, so it has no other side')
    for key, low, high in (('reach', .002, 2.), ('depth', .001, 2.), ('fat', .3, 3.), ('muscle', .1, .9), ('tension', 0., 1.), ('hertz', 1., 30.), ('settle', .05, 5.), ('amount', 0., 5.), ('limit', .0005, 1.)):
        if key in item:
            out[key] = cs._number(item[key], low, high, None, '%s.%s' % (where, key))
    if 'tension' in out and 'muscle' not in out:
        raise CompareRefused(where + '.tension', 'is of the muscle under the fat: give muscle too')
    return out


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'mesh', 'places'} <= set(args):
        raise CompareRefused('', 'soft_motion takes skin, mesh, places and optional ' + ', '.join(sorted(KEYS - {'skin', 'mesh', 'places'})))
    spec = {'skin': cs._source(args['skin'], 'skin'), 'mesh': _named(args['mesh'], 'mesh')}
    for key, most in (('follow', MAX_FOLLOW), ('places', MAX_PLACES), ('motions', MAX_MOTIONS)):
        if key in args and (not isinstance(args[key], list) or not 1 <= len(args[key]) <= most):
            raise CompareRefused(key, 'needs a list of 1 to %d entries' % most)
    spec['follow'] = [_named(m, 'follow[%d]' % n) for n, m in enumerate(args.get('follow', []))]
    if spec['mesh'] in spec['follow'] or len(set(spec['follow'])) < len(spec['follow']):
        raise CompareRefused('follow', 'names a mesh twice, or the body itself')
    spec['places'] = [_place(p, 'places[%d]' % n) for n, p in enumerate(args['places'])]
    spec['shapes'] = args.get('shapes')
    if spec['shapes'] is not None and (type(spec['shapes']) is not int or not 3 <= spec['shapes'] <= 6):
        raise CompareRefused('shapes', 'needs 3 to 6')
    for key in ('bake', 'page', 'open'):
        spec[key] = args.get(key, True)
        if type(spec[key]) is not bool:
            raise CompareRefused(key, 'needs true or false')
    name = args.get('name', 'soft')
    if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
        raise CompareRefused('name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
    spec['name'], spec['motions'] = name, []
    for n, motion in enumerate(args.get('motions', list(READY_MOTIONS))):
        if isinstance(motion, str):
            if motion not in READY_MOTIONS:
                raise CompareRefused('motions[%d]' % n, 'a ready motion is one of %s; an animation of the file is {"animation": name}' % ', '.join(READY_MOTIONS))
            spec['motions'].append({'kind': 'ready', 'name': motion})
        else:
            try:
                spec['motions'].append(mc._motion(motion if motion is not None else 0))
            except CompareRefused as refused:
                raise CompareRefused(refused.path.replace('motion', 'motions[%d]' % n, 1), str(refused))
    spec['joints'] = cc.validate({'skin': args['skin'], 'body': ['x'], 'clothes': ['x'], 'joints': args.get('joints', {})})['joints']
    return spec


# ---- motions --------------------------------------------------------------------------------------------------------

def _whole(source, name, read):
    """(times, frames) of a whole animation at FPS; motion_check reads only a few seconds at once."""
    animations = source['document'].get('animations') or []
    index = [a.get('name', 'animation_%d' % k) for k, a in enumerate(animations)].index(name) if name is not None else 0
    keys = [_accessor(source['document'], source['blob'], animations[index]['samplers'][c['sampler']]['input'], source['cache'])[0]
            for c in animations[index]['channels'] if c['target'].get('path') in ('translation', 'rotation', 'scale')] if animations else []
    if not keys:
        return mc._animated(source, {'motion': {'animation': name}, 'fps': FPS}, read)      # says what is wrong
    first, last = min(k[0] for k in keys), max(k[-1] for k in keys)
    if last - first > MAX_SECONDS:
        raise CompareRefused('motion.animation', 'is longer than %g seconds' % MAX_SECONDS)
    count, times, frames, label = int(math.floor((last - first) * FPS + 1e-6)) + 1, [], [], name
    for n in range(0, count, mc.MAX_FRAMES):
        lo, hi = first + n / FPS, first + (min(count, n + mc.MAX_FRAMES) - 1) / FPS
        t, f, label = mc._animated(source, {'motion': {'animation': name}, 'fps': FPS, 'range': [lo, hi + 1e-7]}, read)
        times, frames = times + t, frames + f
    if last - times[-1] > 1e-4:                     # the end of the animation, between two steps
        t, f, label = mc._animated(source, {'motion': {'animation': name}, 'fps': FPS, 'range': [last, last]}, read)
        times, frames = times + t, frames + f
    return times, frames, label


class Motion(object):
    """The places of all joints over time as an array."""

    def __init__(self, read, label, times, frames, loop=None):
        import numpy as np
        self.label, self.times = label, np.array(times, float)
        self.names = [n for n in read['joints'] if all(n in f for f in frames)]
        self.worlds = np.array([[f[n] for n in self.names] for f in frames], float).reshape(len(frames), -1, 4, 4).transpose(0, 1, 3, 2)
        self.frames = frames
        self.loop = bool(len(frames) > 2 and np.abs(self.worlds[0] - self.worlds[-1]).max() < 2e-3) if loop is None else loop


def _motions(read, spec, runs, import_folder):
    import soft_ready
    out, parts = [], None
    for n, motion in enumerate(spec['motions']):
        here = 'motions[%d]' % n
        try:
            if motion['kind'] == 'ready':
                parts = parts or presets.roles(read, spec['joints'])
                times, frames, loop = soft_ready.sample(read, motion['name'], parts, int(FPS))
                out.append(Motion(read, motion['name'], times, frames, loop))
                continue
            if motion['kind'] == 'glb':
                source = _read(motion['from'], here + '.from', runs, import_folder)[1] if 'from' in motion else read
                names = [a.get('name', 'animation_%d' % k) for k, a in enumerate(source['document'].get('animations') or [])]
                if motion['animation'] is not None and motion['animation'] not in names:
                    raise CompareRefused('motion.animation', 'the .glb has no animation %s; it has: %s' % (motion['animation'], ', '.join(names[:16]) or 'none'))
                times, frames, label = _whole(source, motion['animation'], read)
            else:
                data, label = motion.get('data'), 'given'
                if motion['kind'] == 'file':
                    data, info = cc.mc_file(motion['source'], here, runs, import_folder)
                    label = info['source']
                times, frames = mc._sampled(data, {'motion': motion}, read)
            out.append(Motion(read, label, times, frames))
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('motion', here, 1) if re.match(r'motion(\.|\Z)', refused.path) else refused.path, str(refused))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise CompareRefused(here, 'the motion cannot be read: %s' % error)
    return out


# ---- the model ------------------------------------------------------------------------------------------------------

def _read(source, where, runs, import_folder):
    data, label = cs.source_bytes(source, where, runs, import_folder)
    try:
        return data, cc._load(data), label
    except CompareRefused:
        raise
    except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
        raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))


class Skin(object):
    """One mesh at rest: its points in the scene, what they follow, and the way back into the space of the file."""

    def __init__(self, read, name, where):
        import numpy as np
        mesh = read['meshes'].get(name)
        if mesh is None:
            raise CompareRefused(where, 'the file has no mesh %s; it has: %s' % (name, ', '.join(sorted(read['meshes'])[:32])))
        node, index = cc._places(read)[name]
        primitives = read['document']['meshes'][index]['primitives']
        if any(p.get('mode', 4) != 4 for p in primitives) or len(set(len(p.get('targets', [])) for p in primitives)) > 1:
            raise CompareRefused(where, 'mesh %s has lines or points, or primitives with different morph targets' % name)
        if sum(n.get('mesh') == index for n in read['nodes']) > 1:
            raise CompareRefused(where, 'mesh %s is used by several nodes' % name)
        self.name, self.node, self.index, self.mesh = name, node, index, mesh
        self.P = np.array(mesh['P'], float).reshape(-1, 3)
        self.T = np.array(mesh['triangles'], int).reshape(-1, 3)
        if len(self.P) > MAX_VERTICES or not len(self.T):
            raise CompareRefused(where, 'mesh %s has %d points; 1 to %d work' % (name, len(self.P), MAX_VERTICES))
        carrier = None if mesh['skinned'] else cc.Part._carrier(self._with(read), name, where)
        self.pairs = [cc.Part._pairs(mesh, name, v, carrier) for v in range(len(self.P))]
        self.matrices = cc.rest_matrices(read)
        self.numbers = {}
        rows = [[(self.numbers.setdefault(j, len(self.numbers)), w) for j, w in pairs] for pairs in self.pairs]
        self.most = max(map(len, rows))
        self.J = np.array([[j for j, _ in r] + [0] * (self.most - len(r)) for r in rows])
        self.W = np.array([[w for _, w in r] + [0.] * (self.most - len(r)) for r in rows])
        self.A = self._mixed(self.matrices)
        self.rest = np.einsum('nab,nb->na', self.A[:, :, :3], self.P) + self.A[:, :, 3]

    @staticmethod
    def _with(read):
        part = cc.Part.__new__(cc.Part)
        part.read = read
        return part

    def _mixed(self, matrices):
        import numpy as np
        M = np.array([matrices[j] for j in self.numbers], float).reshape(-1, 4, 4).transpose(0, 2, 1)[:, :3]
        return np.einsum('nk,nkab->nab', self.W, M[self.J])

    def back(self, vertices, shapes):
        """Displacements in the scene at rest as displacements in the file."""
        import numpy as np
        return np.linalg.solve(self.A[vertices][:, :, :3], shapes)


def _normals(P, T, same):
    """Unit normals of points that share their place."""
    import numpy as np
    n = np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])
    out = np.zeros((same.max() + 1, 3))
    for k in range(3):
        np.add.at(out, same[T[:, k]], n)
    out /= np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-18)
    return out[same]


class Soft(object):
    """One soft place, solved: its springs and what each of its shapes does to each mesh."""

    def __init__(self, read, place, body, followers, count, where):
        import numpy as np
        from soft_shapes import Tissue, softness
        self.name = place['name']
        self.where, self.fat, self.muscle, self.tension = where, place['fat'], place['share'], place['tension']
        try:
            tissue = Tissue(body.rest, body.T, place, count)
        except (ValueError, np.linalg.LinAlgError) as error:
            raise CompareRefused(where, '%s %s' % (self.name, error))
        near, soft = tissue.vertices, softness(body.rest[tissue.vertices], place)
        follows = {}
        for v, s in zip(near, soft):
            for j, w in body.pairs[v]:
                j = j if isinstance(j, str) else j[1]
                follows[j] = follows.get(j, 0.) + s * w
        self.joint = place.get('joint') or max(sorted(follows), key=lambda j: follows[j])
        if self.joint not in read['joints']:
            raise CompareRefused(where + '.joint', 'the skin has no joint %s' % self.joint)
        self.settle, self.amount, self.given = place['settle'], place['amount'], 'hertz' in place
        self.tissue = tissue
        self.tune(place['hertz'] if self.given else float(np.clip(tissue.hertz, *HERTZ_RANGE)))
        self.limit = place['limit']
        self.place, self.size = place, np.maximum(tissue.size, 1e-12)
        self.main = int(np.argmax(np.linalg.norm(tissue.push, axis=0) * self.size / tissue.omega ** 2))
        self.rest = np.array(read['joints'][self.joint]['world'], float).reshape(4, 4).T
        turn = self.rest[:3, :3] / np.linalg.norm(self.rest[:3, :3], axis=0)
        self.anchor = np.linalg.solve(self.rest, np.append(tissue.anchor, 1.))[:3]       # in the rest axes of the joint
        self.push, self.down = turn.T @ tissue.push, turn.T @ np.array([0., -1., 0.])
        # a morph at 1 moves the point that moves most by limit
        moves = tissue.shapes * (self.limit / self.size)
        self.moves = {body.name: self._kept(near, moves)}
        for skin in followers:
            self.moves[skin.name] = self._kept(*self._carried(body.rest[near], moves, skin.rest, place))

    def tune(self, hertz):
        self.hertz = round(hertz, 2)
        self.omega = self.tissue.tuned(self.hertz)

    @staticmethod
    def _kept(vertices, moves):
        import numpy as np
        big = np.abs(moves).max((1, 2)) > 1e-6
        return vertices[big], moves[big]

    @staticmethod
    def _carried(points, moves, others, place):
        """What lies on the skin takes the move of the nearest points of it, less the farther away it is."""
        import numpy as np
        middle = (np.array(place['from']) + np.array(place['to'])) / 2
        wide = place['reach'] + np.linalg.norm(np.array(place['to']) - np.array(place['from'])) / 2
        near = np.nonzero(np.linalg.norm(others - middle, axis=1) < 1.5 * wide)[0]
        out = np.zeros((len(near),) + moves.shape[1:])
        for first in range(0, len(near), 256):
            d = np.linalg.norm(others[near[first:first + 256], None] - points, axis=2)
            pick = np.argpartition(d, min(3, d.shape[1] - 1), axis=1)[:, :4]
            own = np.take_along_axis(d, pick, 1)
            w = 1 / np.maximum(own, 1e-6) ** 2
            w *= (np.clip(1.5 - own.min(1) / (.4 * place['reach']), 0, 1) / w.sum(1))[:, None]
            out[first:first + 256] = np.einsum('nk,nkas->nas', w, moves[pick])
        return near, out

    def gain(self, motion):
        """How much larger the swinging is than the same pushes would make it if they came slowly: well above 1 when the motion has the
        frequency of the place in it, below 1 when it is too quick for it."""
        import numpy as np
        from soft_shapes import drive, pushes
        M, times = motion.worlds[:, motion.names.index(self.joint)], motion.times
        if len(times) < 4:
            return None
        if motion.loop:
            M, times = self._again(M, times)
        still = pushes(M, times, self.anchor, self.down) @ self.push / self.omega ** 2
        x = drive(M, times, self.anchor, self.push, self.omega, self.settle, self.down)
        count = len(motion.times) if motion.loop else len(times)
        size = lambda a: float((((a[-count:] - a[-count:].mean(0)) * self.size) ** 2).sum())
        return round(math.sqrt(size(x) / size(still)), 2) if size(still) > 1e-14 else None

    def _again(self, M, times):
        """A loop so often that the swinging has settled into it."""
        import numpy as np
        span = times[-1] - times[0]
        turns = min(40, max(2, int(math.ceil(1.5 * self.settle / max(span, 1e-3))) + 1))
        return np.concatenate([M[:-1]] * turns + [M[-1:]]), np.concatenate([times[:-1] + k * span for k in range(turns)] + [times[-1:] + (turns - 1) * span])

    def values(self, motion):
        """(times, shapes) morph values over a motion; a loop swings itself in first."""
        import numpy as np
        from soft_shapes import drive, shares
        M, times = motion.worlds[:, motion.names.index(self.joint)], motion.times
        count = len(times)
        if motion.loop:
            M, times = self._again(M, times)
        x = drive(M, times, self.anchor, self.amount * self.push, self.omega, self.settle, self.down)[-count:]
        return shares(x, self.size, self.limit)

    def part_of_muscle(self):
        """Per shape how much of its stiffness goes with the muscle.  The strain energy alone says too much, because a muscle that tightens
        hands the bending over to the fat: so the first shape is made to fit the place solved anew with the muscle at its other end."""
        import numpy as np
        from soft_ready import MUSCLE, tense
        part = self.tissue.lean_share
        if not self.muscle or part.max() <= 0:
            return part
        end = 1. if self.tension < .5 else 0.
        far = self.tissue.other(depth=self.place['depth'], firm=self.place['firm'], layer=self.place['layer'], muscle=tense(end)).hertz / self.tissue.hertz
        k = (MUSCLE[1] / MUSCLE[0]) ** (end - self.tension)
        return np.clip(part * (far ** 2 - 1) / (k - 1) / max(part[int(np.argmin(abs(self.tissue.omega - self.tissue.lead)))], 1e-6), .001, .999)

    def record(self):
        """What a game needs."""
        from soft_ready import MUSCLE
        flat = lambda a: [round(float(v), 7) for v in a]
        return {'name': self.name, 'joint': self.joint, 'morphs': self.morphs, 'anchor': flat(self.anchor), 'push': [flat(p) for p in self.push.T], 'down': flat(self.down),
                'omega': flat(self.omega), 'decay': round(min(3. / self.settle, .999 * float(self.omega.min())), 6), 'size': flat(self.size), 'limit': round(self.limit, 6), 'amount': self.amount, 'tension': self.tension, 'muscle': flat(self.part_of_muscle()), 'tighten': MUSCLE[1] / MUSCLE[0]}


def _placed(read, spec, body):
    """The places with all their numbers."""
    import soft_ready
    parts, out = None, []
    for n, item in enumerate(spec['places']):
        where = 'places[%d]' % n
        if 'ready' in item:
            parts = parts or presets.roles(read, spec['joints'])
            found = soft_ready.places(read, item['ready'], parts, body.rest)
            for f in found:
                f.update((k, item[k]) for k in ('reach', 'depth') if k in item)
            firm = soft_ready.PLACES[item['ready']]
        else:
            found, firm = [dict((k, item[k]) for k in ('name', 'from', 'to', 'reach', 'depth', 'joint') if k in item)], soft_ready.OTHERS
            if item['mirror']:
                other = dict(found[0], **dict((k, [-item[k][0]] + item[k][1:]) for k in ('from', 'to')))
                one, two = ('_l', '_r') if item['from'][0] > 0 else ('_r', '_l')
                found[0]['name'], other['name'] = item['name'] + one, item['name'] + two
                twin = next((j for j in _twins(item.get('joint')) if j in read['joints']), None)
                if twin:
                    other['joint'] = twin
                found.append(other)
        for f in found:
            f.update(settle=item.get('settle', SETTLE), amount=item.get('amount', 1.), fat=item.get('fat', 1.), share=item.get('muscle'), tension=item.get('tension', TENSION))
            f['plain'] = f.get('depth', .5 * f['reach']), firm
            f.update(soft_ready.layers(*f['plain'], fat=f['fat'], share=f['share'], tension=f['tension']))
            f['limit'] = soft_ready.farthest(f)
            f.update((k, item[k]) for k in ('limit', 'hertz') if k in item)
            if any(o['name'] == f['name'] for _, o in out):
                raise CompareRefused(where, 'there are two places called %s' % f['name'])
            out.append((where, f))
    if len(out) > MAX_PLACES:
        raise CompareRefused('places', 'come to %d with both sides; %d are the most' % (len(out), MAX_PLACES))
    return out


def _twins(joint):
    for a, b in (('Left', 'Right'), ('left', 'right'), ('_l', '_r'), ('_L', '_R'), ('.l', '.r'), ('.L', '.R')):
        for one, two in ((a, b), (b, a)):
            if joint and one in joint:
                yield joint.replace(one, two)


# ---- writing --------------------------------------------------------------------------------------------------------

def _written(data, read, skins, softs, baked):
    """Bytes of the file with the new morph targets, and their values in the animations."""
    import numpy as np
    length = struct.unpack_from('<I', data, 12)[0]
    document, blob = json.loads(data[20:20 + length].decode('utf-8')), bytearray(read['blob'])

    def add(kind, values, target=None, bounds=False):
        blob.extend(b'\0' * (-len(blob) % 4))
        array = np.asarray(values, np.float32)
        raw = array.astype('<f4').tobytes()
        view = {'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)}
        if target:
            view['target'] = target
        document['bufferViews'].append(view)
        blob.extend(raw)
        entry = {'bufferView': len(document['bufferViews']) - 1, 'componentType': FLOAT, 'count': array.size if kind == 'SCALAR' else len(array), 'type': kind}
        if bounds:
            low, high = (array.min(0), array.max(0))
            entry['min'], entry['max'] = [float(v) for v in np.atleast_1d(low)], [float(v) for v in np.atleast_1d(high)]
        document['accessors'].append(entry)
        return len(document['accessors']) - 1

    def some(array):
        """A VEC3 accessor that writes down only the rows that are not 0."""
        rows = np.nonzero(np.abs(array).max(1) > 0)[0]
        if 2 * len(rows) > len(array) or not len(rows):
            return add('VEC3', array, ARRAY_BUFFER, True)
        blob.extend(b'\0' * (-len(blob) % 4))
        wide = len(array) > 65535
        entry = {'componentType': FLOAT, 'count': len(array), 'type': 'VEC3', 'min': [float(v) for v in array.astype(np.float32).min(0)], 'max': [float(v) for v in array.astype(np.float32).max(0)],
                 'sparse': {'count': len(rows)}}
        for key, raw in (('indices', rows.astype('<u4' if wide else '<u2').tobytes()), ('values', array[rows].astype('<f4').tobytes())):
            blob.extend(b'\0' * (-len(blob) % 4))
            document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': len(raw)})
            blob.extend(raw)
            entry['sparse'][key] = dict({'bufferView': len(document['bufferViews']) - 1}, **({'componentType': UINT if wide else USHORT} if key == 'indices' else {}))
        document['accessors'].append(entry)
        return len(document['accessors']) - 1
    turned = {}
    for skin in skins:
        mesh = document['meshes'][skin.index]
        old = len(mesh['primitives'][0].get('targets', []))
        _, same = np.unique(np.round(skin.P / max(np.ptp(skin.P), 1e-9) * 1e6).astype(int), axis=0, return_inverse=True)
        same = same.ravel()
        lit = all('NORMAL' in p['attributes'] for p in mesh['primitives'])
        before = _normals(skin.P, skin.T, same)
        flat = np.cross(skin.P[skin.T[:, 1]] - skin.P[skin.T[:, 0]], skin.P[skin.T[:, 2]] - skin.P[skin.T[:, 0]])
        names, made = [], []
        for soft in softs:
            near, moves = soft.moves[skin.name]
            if not len(near):
                continue
            moves = skin.back(near, moves)
            for k, name in enumerate(soft.morphs):
                move = np.zeros_like(skin.P)
                move[near] = moves[:, :, k]
                for sign in (1, -1):
                    P = skin.P + sign * move
                    new = np.cross(P[skin.T[:, 1]] - P[skin.T[:, 0]], P[skin.T[:, 2]] - P[skin.T[:, 0]])
                    over = (np.einsum('ij,ij->i', new, flat) < 0) & (np.linalg.norm(new, axis=1) > TURNED * np.linalg.norm(flat, axis=1))
                    turned[soft.name] = max(turned.get(soft.name, 0), int(over.sum()))
                lean = _normals(skin.P + move, skin.T, same) - before if lit else None
                if lean is not None:
                    lean[np.abs(lean).max(1) < 1e-5] = 0.
                names.append(name)
                made.append((move, lean))
        if not names:
            continue
        shared = {}
        for p, _, first, count, _, _ in cc._primitives(read, skin.name):
            primitive = mesh['primitives'][p]
            if (first, count) not in shared:
                shared[(first, count)] = [dict([('POSITION', some(move[first:first + count]))]
                                               + ([('NORMAL', some(lean[first:first + count]))] if lit else [])) for move, lean in made]
            primitive['targets'] = primitive.get('targets', []) + shared[(first, count)]
        extras = mesh.setdefault('extras', {}) if isinstance(mesh.get('extras', {}), dict) else {}
        given = (extras.get('targetNames') or (mesh['primitives'][0].get('extras') or {}).get('targetNames') or [])[:old]
        extras['targetNames'] = given + ['target_%d' % t for t in range(len(given), old)] + names
        mesh['extras'] = extras
        still = (mesh.get('weights') or [0.] * old)
        mesh['weights'] = still + [0.] * len(names)
        node = document['nodes'][skin.node]
        if 'weights' in node:
            still = node['weights']
            node['weights'] = still + [0.] * len(names)
        for index, (motion, values) in baked.items():
            animation = document['animations'][index]
            own = [c for c in animation['channels'] if c['target'].get('node') == skin.node and c['target'].get('path') == 'weights']
            table = np.zeros((len(motion.times), old + len(names)))
            table[:, :old] = still
            if own and old:
                sampler = animation['samplers'][own[0]['sampler']]
                keys, rows = (_accessor(read['document'], read['blob'], sampler[k], read['cache'])[0] for k in ('input', 'output'))
                table[:, :old] = [mc._key(keys, rows, old, sampler.get('interpolation', 'LINEAR'), t, False) for t in motion.times]
            for soft, value in values:
                if soft.morphs[0] in names:
                    at = old + names.index(soft.morphs[0])
                    table[:, at:at + value.shape[1]] = value
            animation['samplers'].append({'input': add('SCALAR', motion.times, bounds=True), 'output': add('SCALAR', table.ravel()), 'interpolation': 'LINEAR'})
            if own:
                own[0]['sampler'] = len(animation['samplers']) - 1
            else:
                animation['channels'].append({'sampler': len(animation['samplers']) - 1, 'target': {'node': skin.node, 'path': 'weights'}})
    blob.extend(b'\0' * (-len(blob) % 4))
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return (struct.pack('<III', MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text
            + struct.pack('<II', len(blob), BIN_CHUNK) + bytes(blob)), turned


def _kept(read, new, skins, softs):
    """ValueError when something of the old file is not in the new one as it was."""
    again = cc._load(new)
    for name, mesh in read['meshes'].items():
        other = again['meshes'].get(name)
        if other is None or any(other.get(k) != mesh.get(k) for k in ('P', 'N', 'UV', 'triangles', 'influences', 'world')) or any(other['targets'].get(t) != v for t, v in mesh['targets'].items()):
            raise ValueError('mesh %s changed in the written file' % name)
    if any(again['joints'][n]['world'] != j['world'] or again['joints'][n]['inverse_bind'] != j['inverse_bind'] for n, j in read['joints'].items()):
        raise ValueError('a joint changed in the written file')
    for skin in skins:
        for soft in softs:
            if len(soft.moves[skin.name][0]) and not set(soft.morphs) <= set(again['meshes'][skin.name]['targets']):
                raise ValueError('mesh %s lacks morphs of %s in the written file' % (skin.name, soft.name))
    return again


# ---- the page -------------------------------------------------------------------------------------------------------

def _by_fat(soft):
    """[[fat, hertz, limit]] of one place, both against what they are now: for the fat slider."""
    import soft_ready
    now, out = soft_ready.farthest(soft.place), []
    for fat in (.3, .5, .75, 1., 1.5, 2., 3.):
        made = soft_ready.layers(*soft.place['plain'], fat=fat, share=soft.muscle, tension=soft.tension)
        try:
            out.append([fat, round(soft.tissue.other(**made).hertz / soft.tissue.hertz, 4), round(soft_ready.farthest(made) / now, 4)])
        except (ValueError, ArithmeticError):
            pass
    for a, b in zip(out[::-1][1:], out[::-1]):         # more fat never swings faster
        a[1] = max(a[1], b[1])
    return out or [[1., 1., 1.]]


def page_data(title, read, skins, softs, motions, spec):
    import numpy as np
    joints, parts = {}, []
    for skin in skins:
        numbers = [joints.setdefault(j, len(joints)) for j in skin.numbers]
        held = [len(p) for p in skin.pairs]
        rows = [(j, w) for r, h in zip(zip(skin.J, skin.W), held) for j, w in zip(r[0][:h], r[1][:h])]
        parts.append({'name': skin.name, 'points': packed('f', skin.P.ravel().tolist()), 'held': packed('H', held), 'joints': packed('H', [numbers[j] for j, _ in rows]),
                      'shares': packed('f', [float(w) for _, w in rows]), 'triangles': packed('I', skin.T.ravel().tolist())})
    places, by_fat = [], {}
    for soft in softs:
        if soft.where not in by_fat:
            by_fat[soft.where] = _by_fat(soft)
        entry = dict(soft.record(), hertz=soft.hertz, settle=soft.settle, fat=soft.fat, given=soft.given, share=soft.muscle, main=soft.main, by_fat=by_fat[soft.where], moves=[])
        entry['at'] = joints.setdefault(('', soft.joint), len(joints))
        for n, skin in enumerate(skins):
            near, moves = soft.moves[skin.name]
            if len(near):
                entry['moves'].append({'part': n, 'vertices': packed('I', near.tolist()), 'values': packed('f', skin.back(near, moves).transpose(0, 2, 1).ravel().tolist())})
        places.append(entry)
    matrices = []
    for motion in motions:
        for worlds in motion.frames:
            row = cc._Matrices(read, worlds)
            for joint in joints:             # ('', name): the joint itself, not what it does to the skin
                m = worlds[joint[1]] if isinstance(joint, tuple) and joint[0] == '' else row[joint]
                matrices += [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10], m[12], m[13], m[14]]
    low, high = skins[0].rest.min(0), skins[0].rest.max(0)
    return {'title': title, 'parts': parts, 'places': places, 'joints': len(joints), 'matrices': packed('f', matrices), 'tall': float((high - low).max()), 'wide': float(high[0] - low[0]), 'floor': float(low[1]),
            'motions': [{'name': m.label, 'ready': s['kind'] == 'ready', 'loop': m.loop, 'times': [round(float(t), 5) for t in m.times]} for m, s in zip(motions, spec['motions'])]}


def build_page(data):
    from view_page import page, read_asset
    return page(data['title'], read_asset('soft_motion.html'), [read_asset('view3d.js'), read_asset('soft_motion.js')], read_asset('uv_view.css') + read_asset('soft_motion.css'), {'soft': data})


# ---- the tool -------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The soft_motion reply (CompareRefused for a request or source refusal)."""
    spec = validate(args)
    try:
        import numpy as np
    except ImportError:
        raise CompareRefused('', 'soft_motion needs numpy in the Python that runs this server (pip install numpy)')
    from view_page import read_asset
    from weights_check import _save
    data, read, label = _read(spec['skin'], 'skin', runs, import_folder)
    if not read['joints']:
        raise CompareRefused('skin', 'the .glb has no skin')
    body = Skin(read, spec['mesh'], 'mesh')
    if not body.mesh['skinned']:
        raise CompareRefused('mesh', 'mesh %s is not skinned' % spec['mesh'])
    skins = [body] + [Skin(read, name, 'follow[%d]' % n) for n, name in enumerate(spec['follow'])]
    softs = [Soft(read, place, body, skins[1:], spec['shapes'] or (6 if place['share'] else 3), where) for where, place in _placed(read, spec, body)]
    for where in sorted(set(s.where for s in softs if not s.given)):           # both sides alike
        pair = [s for s in softs if s.where == where]
        for soft in pair:
            soft.tune(sum(s.tissue.hertz for s in pair) / len(pair) if len(pair) > 1 else soft.hertz)
    for soft in softs:
        soft.morphs = ['soft_%s_%d' % (soft.name, k + 1) for k in range(len(soft.omega))]
        for skin in skins:
            if set(soft.morphs) & set(skin.mesh['targets']):
                raise CompareRefused('places', 'mesh %s already has the morph target %s: start from the file without it' % (skin.name, soft.morphs[0]))
    motions = _motions(read, spec, runs, import_folder)
    warnings, listed = [], []
    for soft in softs:
        near, moves = soft.moves[body.name]
        entry = {'name': soft.name, 'joint': soft.joint, 'points': len(near), 'hertz': soft.hertz, 'settle': soft.settle, 'limit': round(soft.limit, 5), 'largest_move': {}, 'gain': {}}
        for motion in motions:
            if soft.joint not in motion.names:
                raise CompareRefused('motions', '%s does not say where joint %s is' % (motion.label, soft.joint))
            value = soft.values(motion)
            top = np.sqrt((np.einsum('vck,tk->tvc', moves, value) ** 2).sum(2).max(1))
            entry['largest_move'][motion.label] = round(float(top.max()), 5)
            entry['gain'][motion.label] = soft.gain(motion)
        if soft.muscle:
            entry['muscle'] = soft.muscle
        if max(entry['largest_move'].values()) > .95 * soft.limit:
            warnings.append('%s reaches its limit of %g m: less fat, higher hertz, lower amount, or raise limit when the skin may move that far' % (soft.name, round(soft.limit, 4)))
        for skin in skins[1:]:
            if len(soft.moves[skin.name][0]):
                entry.setdefault('also_moves', []).append(skin.name)
        listed.append(entry)
    for skin in skins[1:]:
        if not any(len(s.moves[skin.name][0]) for s in softs):
            warnings.append('mesh %s lies on no soft place, so nothing was added to it' % skin.name)
    baked = {}
    if spec['bake']:
        names = [a.get('name', 'animation_%d' % k) for k, a in enumerate(read['document'].get('animations') or [])]
        for index, name in enumerate(names):
            if names.index(name) != index:
                warnings.append('two animations are called %s: only the first got the swinging' % name)
                continue
            try:
                times, frames, _ = _whole(read, name, read)
                motion = Motion(read, name, times, frames)
                baked[index] = motion, [(s, s.values(motion)) for s in softs]
            except (CompareRefused, ValueError, KeyError, IndexError, TypeError) as error:
                warnings.append('animation %s got no swinging: %s' % (name, error))
    new, turned = _written(data, read, skins, softs, baked)
    _kept(read, new, skins, softs)
    for entry in listed:
        if turned.get(entry['name']):
            entry['faces_turned_at_limit'] = turned[entry['name']]
            warnings.append('%s: at its limit %d faces turn over; lower limit, or give it more reach' % (entry['name'], turned[entry['name']]))
    springs = {'format': 'soft-motion/1', 'about': ABOUT, 'places': [s.record() for s in softs]}
    reply = {'ok': True, 'places': listed, 'morphs': sum(len(s.morphs) for s in softs), 'baked': [m.label for m, _ in baked.values()], 'skin': {'source': label, 'sha256': spec['skin']['sha256']}}
    _save(reply, [(spec['name'] + '.glb', new), (spec['name'] + '_springs.json', json.dumps(springs, indent=1).encode('utf-8')),
                  ('soft_motion.gd', read_asset('soft_motion.gd').encode('utf-8'))], runs, args)
    reply['use'] = ('In a game: put soft_motion.gd on a node, give it the springs file and the character, and it swings with every motion; morphs go from -1 to 1. '
                    'Without a script the animations of the .glb hold the swinging (baked). {"job", "sha256"} of the .glb is a source for the other checks, which do not apply morphs.')
    if spec['page']:
        import hashlib
        from uv_view import PAGES, show
        text = build_page(page_data(label, read, skins, softs, motions, spec)).encode('utf-8')
        folder = os.path.join(runs, PAGES)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, 'soft_%s.html' % hashlib.sha256(json.dumps(args, sort_keys=True).encode('utf-8')).hexdigest()[:32])
        with open(path, 'wb') as stream:
            stream.write(text)
        reply.update(page='runs/%s/%s' % (PAGES, os.path.basename(path)), page_bytes=len(text), opened=show(path, spec['open']))
        if spec['open'] and not reply['opened']:
            warnings.append('no browser took the page: tell the user the file, below the production folder of this server')
    reply.update(warnings=warnings, started_houdini=False,
                 note='Metres and seconds. largest_move: how far the skin moves in each motion. gain: how much of that is resonance (1: the skin just follows the pushes; higher: the motion has the hertz of the place in it). To change it send the call again for the same skin: fat more swings slower and farther, hertz lower is softer, settle longer swings on, '
                      'amount and limit give the size. The page has sliders for them and gives back a text with the chosen values.')
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('skin', 'note', 'page_bytes'))
