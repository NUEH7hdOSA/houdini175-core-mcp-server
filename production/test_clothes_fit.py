"""clothes_fit on two small legs: tight trousers and an ornament pushed out at rest and in motion, nothing else changed."""
import math
import os
import shutil
import tempfile
import unittest

import clothes_fit
import glb_io
from compare_skinned import CompareRefused, read_skinned, source_bytes
from test_clothes_check import STEPS, mesh, scene, tube
from test_compare_skinned import write


def tight(radius=.066, thickness=0.):
    out = scene()
    P, T = tube(.1, [radius] * 14, STEPS[2:16], caps=False)
    if thickness:
        inner, _ = tube(.1, [radius - thickness] * 14, STEPS[2:16], caps=False)
        T = T + [tuple(v + len(P) for v in t)[::-1] for t in T]
        P = P + inner
    out['meshes'][1] = mesh('trousers', P, T, lambda p: [(1, 1.)])
    for m in out['meshes']:
        m['normals'] = [0., 0., 1.] * (len(m['positions']) // 3)
    return out


class FitTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def fit(self, model, clothes=('trousers',), **more):
        source = write(self.root, 'model.glb', glb_io.write_glb(model))
        reply = clothes_fit.run(dict({'skin': source, 'body': ['body'], 'clothes': list(clothes)}, **more), os.path.join(self.root, 'runs'), self.root)
        if reply['written']:
            data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', os.path.join(self.root, 'runs'))
            return reply, read_skinned(data, True)
        return reply, None

    def test_tight_clothes_come_out_and_the_rest_stays(self):
        model = tight()
        before = read_skinned(glb_io.write_glb(model), True)
        reply, read = self.fit(model, clearance=.003)
        row = reply['clothes'][0]
        self.assertGreater(row['too_close_before'], 100)
        self.assertEqual(row['too_close_after'], 0)
        P = read['meshes']['trousers']['P']
        apothem = .07 * math.cos(math.pi / 10)
        self.assertGreater(min(math.hypot(P[k] - .1, P[k + 2]) for k in range(0, len(P), 3)), apothem)
        self.assertLess(row['largest_move'], .02)
        for name in ('body', 'skirt', 'charm'):
            self.assertEqual(read['meshes'][name]['P'], before['meshes'][name]['P'])
            self.assertEqual(read['meshes'][name]['N'], before['meshes'][name]['N'])
        self.assertEqual(read['meshes']['trousers']['influences'], before['meshes']['trousers']['influences'])
        self.assertEqual(read['meshes']['trousers']['triangles'], before['meshes']['trousers']['triangles'])

    def test_a_good_fit_is_left_alone(self):
        reply, _ = self.fit(tight(.09))
        self.assertFalse(reply['written'])
        self.assertIn('nothing lies too close', reply['reason'])
        self.assertFalse(os.path.exists(os.path.join(self.root, 'runs')))

    def test_a_motion_asks_for_more_than_the_rest_shape(self):
        model = tight(.076)
        self.assertFalse(self.fit(model, clearance=.001)[0]['written'])
        reply, _ = self.fit(model, clearance=.001, motions=['walk'])
        row = reply['clothes'][0]
        self.assertGreater(row['too_close_before'], row['too_close_after'])
        self.assertGreater(reply['times'], 2)

    def test_both_layers_of_thick_cloth_move(self):
        reply, read = self.fit(tight(.0745, .006), clearance=.002)
        self.assertEqual(reply['clothes'][0]['too_close_after'], 0)
        P = read['meshes']['trousers']['P']
        radii = [math.hypot(P[k] - .1, P[k + 2]) for k in range(0, len(P), 3)]
        half = len(radii) // 2
        self.assertGreater(min(a - b for a, b in zip(radii[:half], radii[half:])), .003)       # the outside stays outside

    def test_a_hard_ornament_keeps_its_shape(self):
        model = tight(.09)
        charm = model['meshes'][3]
        charm['positions'] = [c - (.03 if k % 3 == 2 else 0.) for k, c in enumerate(charm['positions'])]
        want = [charm['positions'][k] - charm['positions'][k % 3] for k in range(24)]
        reply, read = self.fit(model, [{'mesh': 'charm', 'rigid': True}])
        self.assertLess(reply['clothes'][0]['deepest_after'], reply['clothes'][0]['deepest_before'])
        P = read['meshes']['charm']['P']
        self.assertLess(max(abs(P[k] - P[k % 3] - want[k]) for k in range(24)), 1e-6)

    def test_most_is_kept_and_said(self):
        reply, _ = self.fit(tight(.05), most=.005)
        self.assertLessEqual(reply['clothes'][0]['largest_move'], .005)
        self.assertTrue(any('they reached most' in w for w in reply['warnings']))

    def test_moves_go_back_through_the_weights(self):
        turn = {0: (0., 0., 1., 0., 0., 1., 0., 0., -1., 0., 0., 0., 0., 0., 0., 1.)}
        m = clothes_fit._linear(((0, 1.),), turn)
        back = clothes_fit._back(m, (0., 0., .1))
        self.assertAlmostEqual(back[0], .1)
        self.assertIsNone(clothes_fit._back([[0.] * 3] * 3, (1., 0., 0.)))

    def test_refusals(self):
        for more, path in (({'most': 1}, 'most'), ({'name': '../x'}, 'name'), ({'motions': ['fly']}, 'motions[0]'), ({'fix': {}}, ''),
                           ({'clothes': [{'mesh': 'trousers', 'change_own_bones': True}]}, 'clothes[0]'), ({'clothes': ['hat']}, 'clothes[0].mesh')):
            with self.subTest(more=more), self.assertRaises(CompareRefused) as caught:
                self.fit(tight(), **more)
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
