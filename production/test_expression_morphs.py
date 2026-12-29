"""expression_morphs on a made-up egg-shaped head: the lids meet, the mouth opens where it was cut, the rest stays."""
import math
import os
import shutil
import tempfile
import unittest

import expression_morphs as em
import glb_io
from compare_skinned import CompareRefused, read_skinned, source_bytes
from test_compare_skinned import write

EYE = {'inner': [.02, 1.54], 'outer': [.05, 1.54], 'top': [.035, 1.552], 'bottom': [.035, 1.528]}
MOUTH = {'left': [.022, 1.46], 'right': [-.022, 1.46], 'middle': [0., 1.457]}
BROW = [[.018, 1.57], [.035, 1.575], [.052, 1.57]]


def egg(rings=40, around=48):
    P = [(0., 1.62, 0.), (0., 1.38, 0.)]
    for k in range(1, rings):
        a = math.pi * k / rings
        for s in range(around):
            b = 2 * math.pi * (s + .37) / around
            P.append((.08 * math.sin(a) * math.sin(b), 1.5 + .12 * math.cos(a), .09 * math.sin(a) * math.cos(b)))
    at = lambda k, s: 2 + (k - 1) * around + s % around
    T = [(0, at(1, s), at(1, s + 1)) for s in range(around)] + [(1, at(rings - 1, s + 1), at(rings - 1, s)) for s in range(around)]
    for k in range(1, rings - 1):
        for s in range(around):
            T += [(at(k, s), at(k + 1, s), at(k + 1, s + 1)), (at(k, s), at(k + 1, s + 1), at(k, s + 1))]
    return P, T


def scene(targets=(), colors=False):
    P, T = egg()
    N = [glb for p in P for glb in em._unit((p[0] / .0064, (p[1] - 1.5) / .0144, p[2] / .0081))]
    head = {'name': 'head', 'world': None, 'skinned': True, 'positions': [c for p in P for c in p], 'normals': N, 'uvs': [c for p in P for c in (p[0], p[1])],
            'indices': [v for t in T for v in t], 'joints': [0, 1, 0, 0] * len(P), 'weights': [.75, .25, 0., 0.] * len(P),
            'targets': [(n, [0., .001, 0.] * len(P)) for n in targets]}
    if colors:
        head['colors'] = [1., .5, .5, 1.] * len(P)
    ball = dict(head, name='hat', positions=[c + (.4 if k % 3 == 1 else 0.) for k, c in enumerate(head['positions'])], targets=[])
    joints = [{'name': n, 'parent': up, 'world': glb_io.IDENTITY[:12] + (0., y, 0., 1.)} for n, up, y in (('neck', None, 1.35), ('head', 0, 1.42))]
    return {'joints': joints, 'meshes': [head, ball]}


class ExpressionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def make(self, model=None, **args):
        self.data = glb_io.write_glb(model or scene())
        source = write(self.root, 'head.glb', self.data)
        reply = em.run(dict({'model': source, 'meshes': ['head'], 'picture': False}, **args), os.path.join(self.root, 'runs'), self.root)
        data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', os.path.join(self.root, 'runs'))
        self.new = data
        return reply, read_skinned(data, True)

    @staticmethod
    def moved(mesh, name):
        """[(place at rest, place in the expression)]"""
        P, D = mesh['P'], mesh['targets'][name]
        return [(tuple(P[k:k + 3]), tuple(a + b for a, b in zip(P[k:k + 3], D[k:k + 3]))) for k in range(0, len(P), 3)]

    def test_lids_meet_and_only_one_side_for_a_wink(self):
        reply, read = self.make(eye=EYE)
        self.assertEqual([e['name'] for e in reply['expressions']], ['blink', 'blinkLeft', 'blinkRight', 'happy', 'angry', 'sad', 'relaxed'])
        eye = em.Eye(dict((k, tuple(v)) for k, v in EYE.items()), None)
        rows = self.moved(read['meshes']['head'], 'blinkLeft')
        inside = [(p, q) for p, q in rows if p[2] > 0 and .025 < p[0] < .045 and eye.lower(p[0]) - 1e-6 <= p[1] <= eye.upper(p[0]) + 1e-6]
        self.assertGreater(len(inside), 8)
        for p, q in inside:
            meet = eye.lower(p[0]) + .12 * (eye.upper(p[0]) - eye.lower(p[0]))
            self.assertAlmostEqual(q[1], meet, delta=.001)
        self.assertTrue(all(p == q for p, q in rows if p[0] < 0 or p[2] < 0))
        self.assertTrue(any(p != q for p, q in self.moved(read['meshes']['head'], 'blink') if p[0] < 0))

    def test_the_cut_mouth_opens_and_is_closed_at_rest(self):
        reply, read = self.make(mouth=MOUTH, cut_mouth=True, expressions={'aa': True})
        self.assertGreater(reply['mouth_cut_at'], 4)
        head, mouth = read['meshes']['head'], em.Mouth({'left': (.022, 1.46), 'right': (-.022, 1.46), 'middle': (0., 1.457), 'chin': (0., 1.41)}, None)
        skin = [t for t in zip(*[iter(head['triangles'])] * 3)]
        document = read['document']['meshes'][0]
        self.assertEqual(len(document['primitives']), 2)
        pocket = read['document']['accessors'][document['primitives'][1]['indices']]['count'] // 3
        skin = skin[:-pocket]
        rows = self.moved(head, 'aa')
        lips = {}
        for v in set(v for t in skin for v in t):
            p, q = rows[v]
            if p[2] > 0 and abs(p[0]) < .012 and abs(p[1] - mouth.line(p[0])) < 1e-6:
                lips.setdefault(tuple(round(c, 6) for c in p), []).append(q[1])
        self.assertGreater(len(lips), 2)
        for ys in lips.values():
            self.assertEqual(len(ys), 2)                  # one for each lip
            self.assertGreater(max(ys) - min(ys), .01)
        edges = {}
        for t in skin:                                  # at rest the skin is closed but for the line itself
            ring = [tuple(round(c, 5) for c in head['P'][3 * v:3 * v + 3]) for v in t]
            for a, b in zip(ring, ring[1:] + ring[:1]):
                if a != b:
                    edges[(a, b)] = edges.get((a, b), 0) + 1
        self.assertTrue(all((b, a) in edges for a, b in edges))
        self.assertEqual([m['name'] for m in read['document']['materials']], ['mouth_inside'])

    def test_everything_else_stays(self):
        model = scene(('old',), True)
        reply, read = self.make(model, eye=EYE, mouth=MOUTH, brow=BROW, cut_mouth=True)
        before = read_skinned(self.data, True)
        self.assertEqual(len(reply['expressions']), 13)
        old, head = before['meshes']['head'], read['meshes']['head']
        self.assertEqual(read['meshes']['hat']['P'], before['meshes']['hat']['P'])
        count = len(old['P']) // 3
        self.assertLess(max(abs(a - b) for a, b in zip(old['P'], head['P'])), .0006)      # only snapped onto the lines
        self.assertEqual(old['influences'], head['influences'][:count])
        self.assertTrue(all(abs(sum(i.values()) - 1) < 1e-6 and set(i) == {'neck', 'head'} for i in head['influences']))
        self.assertEqual(list(head['targets'])[0], 'old')
        self.assertTrue(all(abs(v - .001) < 1e-6 for v in head['targets']['old'][1::3]))
        self.assertEqual(len(head['colours']), 4 * len(head['P']) // 3)
        glb_io.read_glb(self.new)                      # the strict reader takes it too

    def test_brows_and_own_sliders(self):
        reply, read = self.make(brow=BROW, expressions={'up': {'brow_height': 1}, 'cross': {'brow_tilt': 1}}, strength=.5)
        rows = self.moved(read['meshes']['head'], 'up')
        self.assertGreater(max(q[1] - p[1] for p, q in rows), .003)
        inner = [q[1] - p[1] for p, q in self.moved(read['meshes']['head'], 'cross') if p[2] > 0 and abs(abs(p[0]) - .02) < .004 and abs(p[1] - 1.571) < .004]
        self.assertLess(min(inner), -.0005)

    def test_the_picture_shows_every_expression(self):
        reply = em.run({'model': write(self.root, 'head.glb', glb_io.write_glb(scene())), 'meshes': ['head'], 'eye': EYE, 'expressions': {'blink': True}},
                       os.path.join(self.root, 'runs'), self.root)
        self.assertTrue(reply['_picture'].startswith(glb_io.PNG_SIGNATURE))

    def test_refusals(self):
        for args, path in (({}, ''), ({'eye': dict(EYE, top=[.035, 1.5])}, 'eye'), ({'eye': dict(EYE, top=[.2, 1.6])}, 'eye'),
                           ({'mouth': {'left': [-.02, 1.46], 'right': [.02, 1.46]}}, 'mouth'), ({'eye': EYE, 'cut_mouth': True}, 'cut_mouth'),
                           ({'eye': EYE, 'expressions': {'a b': True}}, 'expressions.a b'), ({'eye': EYE, 'expressions': {'grin': True}}, 'expressions.grin'),
                           ({'eye': EYE, 'expressions': {'grin': {'open': 1}}}, 'expressions.grin.open'), ({'eye': EYE, 'meshes': ['face']}, 'meshes'),
                           ({'mouth': {'left': [.52, 1.46], 'right': [.48, 1.46]}}, 'mouth'), ({'eye': EYE, 'expressions': {'grin': {'close_l': 2}}}, 'expressions.grin.close_l')):
            with self.subTest(args=args), self.assertRaises(CompareRefused) as caught:
                self.make(**args)
            self.assertEqual(caught.exception.path, path, str(caught.exception))
        with self.assertRaises(CompareRefused):
            self.make(scene(('blink',)), eye=EYE)


if __name__ == '__main__':
    unittest.main()
