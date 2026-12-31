"""cloth_motion_job without Houdini: the request, what the worker is given, and what is made of its report (a stand-in pushes the cloth out)."""
import hashlib
import json
import math
import os
import pathlib
import shutil
import tempfile
import unittest
import uuid

try:
    import numpy as np
except ImportError:
    np = None

import cloth_motion
import glb_io
import motion_check
from clothes_check import run as clothes_check
from compare_skinned import read_skinned, source_bytes
from input_errors import InputError
from schema import validate_call
from test_clothes_check import mesh, scene, tube
from test_compare_skinned import write


def legs_with_skirt():
    """The legs of test_clothes_check in a skirt that hangs from well above the hips, so that a raised thigh finds room under the waistband."""
    value = scene()
    skirt = tube(0., [.24] * 10, [1.1 - .06 * k for k in range(10)], seg=16, caps=False)
    value['meshes'][2] = mesh('skirt', *skirt, follow=lambda p: [(0, 1.)])
    return value


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder, cls.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        cls.data = glb_io.write_glb(legs_with_skirt())
        cls.skin = write(cls.folder, 'legs.glb', cls.data)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)
        shutil.rmtree(cls.runs)

    def request(self, **more):
        return dict({'skin': self.skin, 'body': ['body'], 'garment': 'skirt', 'motions': ['squat']}, **more)

    def prepared(self, args):
        run = pathlib.Path(self.runs) / uuid.uuid4().hex
        run.mkdir()
        digest = cloth_motion.write_input(run, cloth_motion.validate(args), self.runs, self.folder)
        raw = (run / cloth_motion.INPUT).read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
        return run, digest, json.loads(raw.decode('ascii'))


class RequestTests(Base):
    def test_defaults_and_refusals(self):
        spec = cloth_motion.validate(self.request())
        self.assertEqual((spec['columns'], spec['links'], spec['slow'], spec['cloth']['thickness']), (12, 3, 2., .006))
        self.assertEqual(validate_call('cloth_motion_job', self.request()), self.request())
        for path, more in (('columns', {'columns': 3}), ('columns', {'columns': 24, 'links': 6}), ('links', {'links': 1.5}), ('slow', {'slow': 0}),
                           ('cloth', {'cloth': {'wind': 1}}), ('cloth.substeps', {'cloth': {'substeps': 9}}), ('prefix', {'prefix': '1a'}),
                           ('name', {'name': '../x'}), ('garment', {'garment': {'mesh': 'skirt'}}), ('over', {'over': ['skirt']}), ('over', {'over': 'belt'}), ('motions', {'motions': ['walk'] * 5}), ('', {'code': 'x'})):
            with self.assertRaises(InputError) as caught:
                cloth_motion.validate(self.request(**more))
            self.assertEqual(caught.exception.path, path, str(caught.exception))

    def test_the_files_are_looked_at_before_houdini(self):
        cloth_motion.check(self.request(), self.runs, self.folder)
        for path, more in (('garment', {'garment': 'cape'}), ('parent', {'parent': 'Tail'}), ('hold', {'hold': 1.}), ('motions', {'motions': ['walk', 'squat'], 'slow': 6})):
            with self.assertRaises(InputError) as caught:
                cloth_motion.check(self.request(**more), self.runs, self.folder)
            self.assertEqual(caught.exception.path, path, str(caught.exception))

    def test_input_of_the_worker(self):
        _, _, value = self.prepared(self.request(motions=['walk', 'squat']))
        self.assertEqual([m['label'] for m in value['motions']], ['walk', 'squat'])
        self.assertEqual([m['loop'] for m in value['motions']], [True, False])
        self.assertEqual(len(value['frames']), sum(m['count'] for m in value['motions']))
        self.assertTrue(all(len(f) == len(value['body']) for f in value['frames']))
        self.assertEqual(len(value['points']), 3 * 160)
        self.assertEqual(len(value['held']), 16)
        self.assertEqual(len(value['body']), 3 * 384)

    def test_vex_of_the_moving_body(self):
        code = cloth_motion.moving_code({'count': 25, 'loop': True}, 2.)
        self.assertIn('if (t > 24) t -= 24;', code)
        self.assertNotIn('t -=', cloth_motion.moving_code({'count': 25, 'loop': False}, 2.))
        self.assertEqual(cloth_motion.frame_of({'count': 25, 'loop': True}, 2., 24), 12 + 96)
        self.assertEqual(cloth_motion.simulated_frames({'count': 25, 'loop': True}, 2.), 12 + 96 + 1)


@unittest.skipIf(np is None, 'needs numpy, which hython has')
class SteadyBonesTests(unittest.TestCase):
    def turns(self):
        """Largest turn in degrees between two frames of a bone on a narrow strip that swings by 3 degrees a frame and trembles."""
        import cloth_bones
        rest = np.array([(x, 1. - .05 * k, .2) for k in range(9) for x in (-.001, .001)])
        weights = np.zeros((18, 2))
        weights[:2, 1] = weights[2:, 0] = 1
        shapes, tremble = [], np.random.RandomState(1)
        for f in range(12):
            a = math.radians(3 * f)
            y = rest[:, 1] - 1
            shapes.append(np.stack([rest[:, 0], 1 + math.cos(a) * y, .2 - math.sin(a) * y], axis=1) + tremble.uniform(-.003, .003, rest.shape))
        body = np.array([(5., 0, 0), (6., 0, 0), (5., 1, 0)])
        moves, facts = cloth_bones.fit(rest, weights, shapes, [body] * 12, np.array([[0, 1, 2]]), .004)
        self.assertLess(facts['mean_error'], .01)
        turn = moves[:, 0, :3, :3]
        cosine = (np.einsum('fij,fij->f', turn[:-1], turn[1:]) - 1) / 2
        return float(np.degrees(np.arccos(np.clip(cosine, -1, 1))).max())

    def test_a_bone_does_not_turn_over_between_two_frames(self):
        import cloth_bones
        self.assertLess(self.turns(), 15)
        steady, cloth_bones.STEADY = cloth_bones.STEADY, 0.
        try:
            self.assertGreater(self.turns(), 40)
        finally:
            cloth_bones.STEADY = steady


@unittest.skipIf(np is None, 'needs numpy, which hython has')
class ReportTests(Base):
    def job(self, push=True, **more):
        """What the worker does, with cloth that is as wide everywhere as the body needs."""
        import cloth_bones
        args = self.request(**more)
        run, digest, value = self.prepared(args)
        rest = np.array(value['points']).reshape(-1, 3)
        heads, weights = cloth_bones.layout(rest, value['held'], value['columns'], value['links'])
        self.assertLess(abs(weights.sum(axis=1) - 1).max(), 1e-9)
        self.assertLessEqual((weights > 0).sum(axis=1).max(), 4)
        said = []
        for motion in value['motions']:
            shapes = []
            for body in value['frames'][motion['first']:motion['first'] + motion['count']]:
                body, cloth = np.array(body).reshape(-1, 3), rest.copy()
                turn, out = np.arctan2(body[:, 0], body[:, 2]), np.hypot(body[:, 0], body[:, 2])
                for v in range(len(cloth) if push else 0):
                    x, y, z = cloth[v]
                    beside = np.abs(np.angle(np.exp(1j * (turn - math.atan2(x, z))))) < .5
                    near = out[beside & (np.abs(body[:, 1] - y) < .12)]
                    if v not in value['held'] and len(near):
                        cloth[v, [0, 2]] *= max(1., (near.max() + .03) / math.hypot(x, z))
                shapes.append(cloth)
            said.append(cloth_motion._followed(value, motion, shapes, weights, 1., 10, lambda: False))
        (run / 'artifacts').mkdir()
        cloth_motion._write_report(str(run / 'artifacts'), digest, heads, weights, said, 2.)
        return run, args, cloth_motion.finish(run, args, self.runs, self.folder)

    def test_bones_carry_the_cloth_and_the_file_is_a_source(self):
        run, args, reply = self.job()
        self.assertTrue(reply['written'], reply)
        self.assertEqual(reply['parent'], 'Hips')
        failing = lambda count: count['inside_body'] + count['body_showing']
        self.assertGreater(failing(reply['before']), 10)
        self.assertLess(failing(reply['after']), failing(reply['before']) / 3.)
        self.assertEqual(reply['animations'], ['squat_cloth'])
        data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'skin', self.runs)
        old, new = read_skinned(self.data, True), read_skinned(data, True)
        self.assertEqual(len(new['joints']), len(old['joints']) + 36)
        for name in ('body', 'trousers', 'charm'):
            self.assertEqual(old['meshes'][name]['influences'], new['meshes'][name]['influences'])
        self.assertEqual(old['meshes']['skirt']['P'], new['meshes']['skirt']['P'])
        again = clothes_check({'skin': {'job': reply['job'], 'sha256': reply['sha256']}, 'body': ['body'], 'clothes': ['skirt'],
                               'motions': [{'animation': 'squat_cloth'}]}, self.runs)
        self.assertEqual(again['clothes'][0]['inside_body']['vertices'], reply['after']['inside_body'])

    def test_the_animation_moves_the_body_as_before(self):
        run, args, reply = self.job()
        data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'skin', self.runs)
        import clothes_check as cc
        new = cc._load(data)
        times, frames, _ = motion_check._animated(new, {'motion': {'animation': 'squat_cloth'}, 'fps': 24}, new)
        model = cloth_motion.read_model(cloth_motion.validate(args), self.runs, self.folder)
        self.assertGreaterEqual(len(times), len(model['times']) - 1)          # the motion ends between two samples
        for worlds, (_, _, wanted) in zip(frames, model['times']):
            for joint, m in wanted.items():
                self.assertLess(max(abs(a - b) for a, b in zip(m, worlds[joint])), 1e-4, joint)

    def test_the_file_is_checked_between_the_keys_too(self):
        run, args, reply = self.job()
        data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'skin', self.runs)
        import clothes_check as cc
        times = [t for _, t, _ in cloth_motion._animated_times(cc._load(data), reply['animations'])]
        self.assertEqual(times, sorted(times))
        self.assertAlmostEqual(max(b - a for a, b in zip(times, times[1:])), .5 / cloth_motion.FPS, places=5)

    def test_a_belt_over_the_garment_follows_it(self):
        value = legs_with_skirt()
        belt = tube(0., [.25] * 2, [1.0, .97], seg=16, caps=False)
        far = tube(0., [.25] * 2, [1.6, 1.5], seg=16, caps=False)
        P, T = belt[0] + far[0], belt[1] + [tuple(v + len(belt[0]) for v in t) for t in far[1]]
        value['meshes'].append(mesh('trim', P, T, lambda p: [(0, 1.)]))
        plain, data = self.skin, glb_io.write_glb(value)
        type(self).skin = write(self.folder, 'belt.glb', data)
        try:
            _, _, reply = self.job(over=['trim'])
            with self.assertRaises(InputError) as caught:
                cloth_motion.check(self.request(over=['body']), self.runs, self.folder)
        finally:
            type(self).skin = plain
        self.assertEqual(caught.exception.path, 'over[0]')
        self.assertEqual(reply['over'], {'trim': 32})
        new = read_skinned(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'skin', self.runs)[0], True)['meshes']
        old = read_skinned(data, True)['meshes']
        self.assertEqual(old['trim']['P'], new['trim']['P'])
        self.assertEqual(old['trim']['influences'][32:], new['trim']['influences'][32:])
        self.assertTrue(all(any(j.startswith('cloth_') for j in row) and abs(sum(row.values()) - 1) < 1e-5 for row in new['trim']['influences'][:32]))
        self.assertEqual(old['body']['influences'], new['body']['influences'])

    def test_no_file_when_nothing_got_better(self):
        run, _, reply = self.job(push=False, columns=4, links=1)
        if not reply['written']:
            self.assertIn('reason', reply)
            self.assertFalse((run / cloth_motion.RECORD).exists())
        self.assertLessEqual(reply['motions'][0]['bones']['points_inside'], 160)

    def test_a_report_of_another_request_is_refused(self):
        run, args, _ = self.job()
        path = run / 'artifacts' / cloth_motion.REPORT
        report = json.loads(path.read_text())
        report['motions'][0]['moves'][0][0][0] = float('1e9')
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            cloth_motion.finish(run, args, self.runs, self.folder)


if __name__ == '__main__':
    unittest.main()
