"""soft_motion on two small legs under a trunk: shapes, springs, what is written, baked and shown."""
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import unittest

import numpy as np

import clothes_check as cc
import glb_io
import soft_motion
import soft_ready
import soft_shapes
from compare_skinned import CompareRefused
from number_arrays import unpacked
from test_clothes_check import HEADS, NAMES, leg, mesh, tube

PLACE = {'name': 'thigh', 'from': [.1, .72, .03], 'reach': .09, 'depth': .05, 'hertz': 6, 'mirror': True}


def model(animated=True, morph=False):
    """Two legs that lie side by side, shorts on one of them, and a hop as an animation."""
    heights = [.88 - .02 * k for k in range(38)]
    P, T = [], []
    for x in (.1, -.1):
        p, t = tube(x, [.07] * len(heights), heights, 16)
        T += [tuple(v + len(P) for v in f) for f in t]
        P += p
    body = mesh('body', P, T, leg)
    if morph:
        body['targets'] = [('smile', [.001] * len(body['positions']))]
    p, t = tube(.1, [.074] * 12, heights[3:15], 16, caps=False)
    parents = [None, 0, 1, 0, 3]
    joints = [{'name': n, 'parent': q, 'world': (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0.) + h + (1.,)} for n, q, h in zip(NAMES, parents, HEADS)]
    data = glb_io.write_glb({'joints': joints, 'meshes': [body, mesh('shorts', p, t, leg)]})
    if not animated:
        return data
    import struct
    size = struct.unpack_from('<I', data, 12)[0]
    document, blob = json.loads(data[20:20 + size].decode()), bytearray(data[28 + size:])
    times = [k / 30. for k in range(31)]
    moves = [c for t in times for c in (0., 1. + max(0., .2 * math.sin(2 * math.pi * t)), 0.)]
    for values, kind in ((times, 'SCALAR'), (moves, 'VEC3')):
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': 4 * len(values)})
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': 5126, 'count': len(times), 'type': kind})
        blob += struct.pack('<%df' % len(values), *values)
    document['accessors'][-2].update(min=[0.], max=[times[-1]])
    last = len(document['accessors'])
    document['animations'] = [{'name': 'hop', 'samplers': [{'input': last - 2, 'output': last - 1}], 'channels': [{'sampler': 0, 'target': {'node': 0, 'path': 'translation'}}]}]
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document).encode()
    text += b' ' * (-len(text) % 4)
    return struct.pack('<III', glb_io.MAGIC, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text + struct.pack('<II', len(blob), glb_io.BIN_CHUNK) + bytes(blob)


class SoftMotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.runs = os.path.join(cls.folder, 'runs')
        cls.args = cls.asked('a.glb', model(), follow=['shorts'], motions=['jump', 'walk', {'animation': 'hop'}])
        cls.reply = soft_motion.run(cls.args, cls.runs, cls.folder)
        cls.export = os.path.join(cls.runs, cls.reply['job'], 'artifacts', 'export')
        with open(os.path.join(cls.export, 'soft.glb'), 'rb') as stream:
            cls.read = cc._load(stream.read())
        with open(os.path.join(cls.export, 'soft_springs.json'), encoding='utf-8') as stream:
            cls.springs = json.load(stream)

    @classmethod
    def asked(cls, name, data, **more):
        with open(os.path.join(cls.folder, name), 'wb') as out:
            out.write(data)
        return dict({'skin': {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}, 'mesh': 'body', 'places': [PLACE], 'open': False}, **more)

    def test_the_reply(self):
        self.assertTrue(self.reply['ok'])
        self.assertEqual([p['name'] for p in self.reply['places']], ['thigh_l', 'thigh_r'])
        self.assertEqual([p['joint'] for p in self.reply['places']], ['LeftUpLeg', 'RightUpLeg'])
        for place in self.reply['places']:
            moved = place['largest_move']
            self.assertGreater(moved['jump'], 2 * moved['walk'])
            self.assertGreater(moved['walk'], 1e-4)
            self.assertLessEqual(moved['jump'], place['limit'] + 1e-6)
        self.assertEqual(self.reply['places'][0]['also_moves'], ['shorts'])
        self.assertNotIn('also_moves', self.reply['places'][1])
        self.assertEqual(self.reply['baked'], ['hop'])
        self.assertEqual([f['file'] for f in self.reply['files']], ['soft.glb', 'soft_springs.json', 'soft_motion.gd'])

    def test_only_the_place_moves(self):
        mesh = self.read['meshes']['body']
        P = np.array(mesh['P']).reshape(-1, 3)
        self.assertEqual(sorted(mesh['targets']), ['soft_thigh_%s_%d' % (s, k) for s in 'lr' for k in (1, 2, 3)])
        for name, values in mesh['targets'].items():
            size = np.linalg.norm(np.array(values).reshape(-1, 3), axis=1)
            side = P[:, 0] > 0 if '_l_' in name else P[:, 0] < 0
            near = np.linalg.norm(P - [.1 if '_l_' in name else -.1, .72, .03], axis=1) < PLACE['reach'] + 1e-6
            self.assertEqual(size[~(side & near)].max(), 0)
            self.assertAlmostEqual(size.max(), .8 * PLACE['depth'], places=5)
        self.assertEqual(sorted(self.read['meshes']['shorts']['targets']), ['soft_thigh_l_1', 'soft_thigh_l_2', 'soft_thigh_l_3'])

    def test_baked_values_are_those_of_the_springs(self):
        """The numbers of the file, driven by hand as the note in it says, give the values baked into the animation."""
        document = self.read['document']
        node = cc._places(self.read)['body'][0]
        animation = document['animations'][0]
        channel = next(c for c in animation['channels'] if c['target'] == {'node': node, 'path': 'weights'})
        sampler = animation['samplers'][channel['sampler']]
        times, values = (glb_io._accessor(document, self.read['blob'], sampler[k], {})[0] for k in ('input', 'output'))
        rows = np.array(values).reshape(len(times), 6)
        self.assertGreater(np.abs(rows).max(), .05)
        self.assertLessEqual(np.abs(rows).max(), 1)
        spring = self.springs['places'][0]
        motion = soft_motion._motions(self.read, {'motions': [{'kind': 'glb', 'animation': 'hop'}], 'joints': {}}, self.runs, self.folder)[0]
        self.assertTrue(motion.loop)
        M = motion.worlds[:, motion.names.index(spring['joint'])]
        k = len(spring['omega'])
        x, v, last, speed = np.zeros(k), np.zeros(k), None, None
        for turn in range(4):
            got = []
            for n in range(len(M) if turn == 3 else len(M) - 1):
                at, dt = M[n][:3, :3] @ spring['anchor'] + M[n][:3, 3], 1 / 60.
                if last is not None:
                    now = (at - last) / dt
                    blow = (M[n][:3, :3].T @ [0, -9.81, 0] - 9.81 * np.array(spring['down'])) * dt
                    if speed is not None:
                        blow -= M[n][:3, :3].T @ (now - speed)
                    speed = now
                    x, v = soft_shapes.spring(x, v + np.array(spring['push']) @ blow, np.array(spring['omega']), spring['decay'], dt)
                last = at
                a = x * spring['size'] / spring['limit']
                r = np.linalg.norm(a)
                got.append(a * np.tanh(r) / r if r > 1e-9 else a)
        self.assertLess(np.abs(np.array(got) - rows[:, :3]).max(), .01)

    def soft(self, count=3, **more):
        """The thigh as the tool solves it for these values, without hertz unless given."""
        place = dict(dict((k, v) for k, v in PLACE.items() if k not in ('hertz', 'mirror')), **more)
        spec = soft_motion.validate(dict(self.args, places=[place]))
        body = soft_motion.Skin(self.read, 'body', 'mesh')
        where, placed = soft_motion._placed(self.read, spec, body)[0]
        return soft_motion.Soft(self.read, placed, body, [], count, where)

    def shaken(self, hertz, push=4., seconds=4.):
        """The thigh bone shaken up and down with the same acceleration at any frequency."""
        times = [k / 240. for k in range(int(240 * seconds))]
        world = np.array(self.read['joints']['LeftUpLeg']['world'])
        frames = []
        for t in times:
            m = world.copy()
            m[13] += push / (2 * math.pi * hertz) ** 2 * math.cos(2 * math.pi * hertz * t)
            frames.append({'LeftUpLeg': tuple(m)})
        return soft_motion.Motion(self.read, 'shaken', times, frames)

    def test_a_softer_place_swings_more_and_slower(self):
        motion = soft_motion._motions(self.read, dict(soft_motion.validate(self.args), motions=[{'kind': 'ready', 'name': 'jump'}]), self.runs, self.folder)[0]
        soft, firm = (np.abs(self.soft(hertz=h, limit=1.).values(motion)).max() for h in (5., 10.))
        self.assertGreater(soft, 2 * firm)

    def test_the_same_push_swings_most_at_the_frequency_of_the_skin(self):
        soft = self.soft(hertz=6., limit=1.)
        decay = 3. / soft.settle
        low = np.abs(soft.values(self.shaken(1.5))[-480:]).max(axis=0)
        most = int(np.argmax(low))                                             # the shape that this direction pushes most
        own = soft.omega[most] / (2 * math.pi)
        size = {}
        for share in (.5, 1., 1.5):                                            # each as big as the textbook answer of a driven spring
            size[share] = np.abs(soft.values(self.shaken(share * own))[-480:]).max(axis=0)[most]
            answer = [1 / math.hypot(1 - (h / own) ** 2, 2 * decay * 2 * math.pi * h / soft.omega[most] ** 2) for h in (share * own, 1.5)]
            self.assertAlmostEqual(size[share] / low[most], answer[0] / answer[1], delta=.05 * answer[0])
        self.assertEqual(max(size, key=size.get), 1.)
        self.assertGreater(size[1.], 2.5 * low[most])
        self.assertGreater(soft.gain(self.shaken(own)), 2.5)
        self.assertAlmostEqual(soft.gain(self.shaken(1.)), 1, delta=.12)

    def test_more_fat_swings_slower_and_farther(self):
        some = [self.soft(fat=f) for f in (.5, 1., 2.)]
        self.assertGreater(some[0].hertz, 1.2 * some[1].hertz)
        self.assertGreater(some[1].hertz, 1.2 * some[2].hertz)
        self.assertLess(some[0].limit, some[1].limit)
        thin, thick = self.soft(depth=.025), self.soft(depth=.05)          # the thickness alone does it too
        self.assertGreater(thin.hertz, 1.2 * thick.hertz)
        table = soft_motion._by_fat(some[1])
        self.assertEqual([row for row in table if row[0] == 1.], [[1., 1., 1.]])
        self.assertAlmostEqual([row for row in table if row[0] == .5][0][1], some[0].hertz / some[1].hertz, delta=.02)

    def test_muscle_under_the_fat(self):
        slack, tensed, lean = self.soft(muscle=.6, tension=0), self.soft(muscle=.6, tension=1), self.soft(muscle=.8, tension=0)
        self.assertGreater(tensed.hertz, 1.3 * slack.hertz)
        self.assertGreater(lean.hertz, slack.hertz)
        self.assertGreater(slack.limit, lean.limit)
        for soft in (slack, tensed, lean):
            share = soft.tissue.lean_share
            self.assertTrue(((share > .2) & (share <= 1)).all(), share)
            self.assertTrue((soft.tissue.lean >= 0).all() and soft.tissue.lean.max() == 1)
        self.assertEqual(self.soft().tissue.lean_share.max(), 0)
        # what the script does with another tension is near to solving it anew
        share = slack.part_of_muscle()[int(np.argmin(abs(slack.tissue.omega - slack.tissue.lead)))]
        live = slack.hertz * math.sqrt(1 - share + 6 * share)
        self.assertAlmostEqual(live / tensed.hertz, 1, delta=.02)
        half = self.soft(muscle=.6, tension=.5).hertz
        self.assertAlmostEqual(slack.hertz * math.sqrt(1 - share + 6 ** .5 * share) / half, 1, delta=.15)

    def test_six_shapes_are_swings_of_their_own(self):
        three, six = self.soft(3), self.soft(6)
        self.assertEqual((len(three.omega), len(six.omega)), (3, 6))
        self.assertAlmostEqual(three.hertz, six.hertz, places=2)
        self.assertLessEqual(six.omega.min(), three.omega.min() + 1e-6)

    def test_the_spring_is_exact(self):
        omega, decay = np.array([30.]), 4.
        x, v = np.array([1.]), np.array([0.])
        for _ in range(10):
            x, v = soft_shapes.spring(x, v, omega, decay, .01)
        once = soft_shapes.spring(np.array([1.]), np.array([0.]), omega, decay, .1)
        self.assertAlmostEqual(float(x[0]), float(once[0][0]), places=9)
        w = math.sqrt(900 - 16)
        self.assertAlmostEqual(float(x[0]), math.exp(-.4) * (math.cos(.1 * w) + 4 / w * math.sin(.1 * w)), places=9)

    def test_standing_still_is_still_and_a_jump_flies(self):
        read, parts = self.read, soft_ready.presets.roles(self.read)
        times, frames, loop = soft_ready.sample(read, 'jump', parts, 60)
        self.assertFalse(loop)
        height = np.array([f['Hips'][13] for f in frames])
        times = np.array(times)
        self.assertAlmostEqual(height[0], height[-1], places=4)
        flying = height[(times > .9) & (times < 1.2)]
        self.assertTrue(np.allclose(np.diff(flying, 2) * 3600, -9.81, atol=.3))
        _, frames, loop = soft_ready.sample(read, 'run', parts, 60)
        self.assertTrue(loop)
        self.assertLess(max(abs(a - b) for j in frames[0] for a, b in zip(frames[0][j], frames[-1][j])), 1e-6)

    def test_ready_places_follow_the_body(self):
        body = soft_motion.Skin(self.read, 'body', 'mesh')
        parts = soft_ready.presets.roles(self.read)
        left, right = soft_ready.places(self.read, 'thighs', parts, body.rest)
        self.assertEqual((left['name'], right['name']), ('thigh_l', 'thigh_r'))
        self.assertAlmostEqual(left['reach'], 1.45 * .07, delta=.004)
        self.assertAlmostEqual(left['from'][0], -right['from'][0], places=6)
        with self.assertRaises(CompareRefused):
            soft_ready.places(self.read, 'belly', parts, body.rest)      # no arms

    def test_earlier_morphs_stay(self):
        args = self.asked('m.glb', model(morph=True), page=False, motions=['walk'])
        reply = soft_motion.run(args, self.runs, self.folder)
        with open(os.path.join(self.runs, reply['job'], 'artifacts', 'export', 'soft.glb'), 'rb') as stream:
            data = stream.read()
        read = cc._load(data)
        targets = read['meshes']['body']['targets']
        self.assertEqual(list(targets)[0], 'smile')
        self.assertEqual(len(targets), 7)
        self.assertTrue(np.allclose(targets['smile'], .001))
        self.assertNotIn('page', reply)
        with self.assertRaises(CompareRefused):         # not twice onto the same file
            soft_motion.run(self.asked('n.glb', data, page=False), self.runs, self.folder)

    def test_the_page_holds_the_same_numbers(self):
        with open(os.path.join(self.runs, 'pages', self.reply['page'].split('/')[-1]), encoding='utf-8') as page:
            text = page.read()
        data = json.loads(re.search(r'<script type="application/json" id="soft">(.*?)</script>', text, re.S).group(1))
        self.assertEqual([p['name'] for p in data['parts']], ['body', 'shorts'])
        self.assertEqual([m['name'] for m in data['motions']], ['jump', 'walk', 'hop'])
        self.assertEqual(len(unpacked(data['matrices'], 'f')), 12 * data['joints'] * sum(len(m['times']) for m in data['motions']))
        for shown, kept in zip(data['places'], self.springs['places']):
            self.assertEqual(shown['omega'], kept['omega'])
            moves = shown['moves'][0]
            vertices, values = unpacked(moves['vertices'], 'I'), unpacked(moves['values'], 'f')
            self.assertEqual(len(values), 9 * len(vertices))
            target = self.read['meshes']['body']['targets'][kept['morphs'][1]]
            for i in (0, len(vertices) // 2):
                for c in range(3):
                    self.assertAlmostEqual(values[9 * i + 3 + c], target[3 * vertices[i] + c], places=5)
        self.assertNotIn('://', text.split('<script type=')[0])

    def test_refusals(self):
        for change, path in (({'places': ['nose']}, 'places[0].ready'), ({'places': [dict(PLACE, hertz=90)]}, 'places[0].hertz'), ({'places': [{'name': 'x', 'from': [0, 0, 0]}]}, 'places[0]'),
                             ({'places': [dict(PLACE, **{'from': [0, .7, 0]})]}, 'places[0].mirror'), ({'mesh': 'hat'}, 'mesh'), ({'follow': ['body']}, 'follow'), ({'shapes': 9}, 'shapes'),
                             ({'places': [dict(PLACE, fat=9)]}, 'places[0].fat'), ({'places': [dict(PLACE, muscle=1)]}, 'places[0].muscle'), ({'places': [dict(PLACE, tension=.5)]}, 'places[0].tension'),
                             ({'motions': ['fly']}, 'motions[0]'), ({'motions': [{'animation': 'fly'}]}, 'motions[0].animation'), ({'places': [dict(PLACE, **{'from': [3, 3, 3]})]}, 'places[0]'),
                             ({'places': [PLACE, PLACE]}, 'places[1]'), ({'name': '../x'}, 'name'), ({'places': [dict(PLACE, joint='Tail', mirror=False)]}, 'places[0].joint')):
            with self.assertRaises(CompareRefused) as caught:
                soft_motion.run(dict(self.args, **change), self.runs, self.folder)
            self.assertEqual(caught.exception.path, path, str(caught.exception))

    def test_sparse_accessors(self):
        import struct
        blob = struct.pack('<2H', 1, 3) + struct.pack('<6f', *range(1, 7))
        document = {'bufferViews': [{'buffer': 0, 'byteLength': 4}, {'buffer': 0, 'byteOffset': 4, 'byteLength': 24}],
                    'accessors': [{'componentType': 5126, 'count': 4, 'type': 'VEC3', 'sparse': {'count': 2, 'indices': {'bufferView': 0, 'componentType': 5123}, 'values': {'bufferView': 1}}}]}
        self.assertEqual(glb_io._accessor(document, blob, 0, {})[0], [0, 0, 0, 1, 2, 3, 0, 0, 0, 4, 5, 6])
        document['accessors'][0]['count'] = 3
        with self.assertRaises(ValueError):
            glb_io._accessor(document, blob, 0, {})


if __name__ == '__main__':
    unittest.main()
