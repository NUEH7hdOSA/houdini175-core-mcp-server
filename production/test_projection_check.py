"""projection_check: tilt and gap of the same faces before and after, and what of it the projection did."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import glb_io
import projection_check as pc
from compare_skinned import CompareRefused
from reply_text import compact
from test_variation_check import mesh

N = 8


def sheet(height, size=.1):
    """A square of N x N fields; height(x, z) is its place above 0."""
    P = [(size * (i / N - .5), height(size * (i / N - .5), size * (k / N - .5)), size * (k / N - .5)) for k in range(N + 1) for i in range(N + 1)]
    T = [t for k in range(N) for i in range(N) for a in [k * (N + 1) + i] for t in ((a, a + N + 1, a + 1), (a + 1, a + N + 1, a + N + 2))]
    return P, T


def model(height, floor=lambda x, z: 0.):
    return glb_io.write_glb({'joints': [{'name': 'root', 'parent': None, 'world': glb_io.IDENTITY}], 'meshes': [mesh('patch', *sheet(height)), mesh('floor', *sheet(floor, .4))]})


REGION = {'name': 'patch', 'part': {'meshes': ['patch']}, 'on': {'meshes': ['floor']}}


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def file(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def check(self, before, after, region=REGION, **args):
        reply = pc.run(json.loads(json.dumps(dict({'before': self.file('a.glb', before), 'after': self.file('b.glb', after), 'regions': [region], 'reach': .1}, **args))), self.folder, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply, reply['regions'][0]

    def test_a_clean_projection(self):
        reply, one = self.check(model(lambda x, z: .03), model(lambda x, z: .002), gap=[.001, .003])
        self.assertTrue(reply['ok'], one)
        self.assertEqual((one['before']['gap']['mean'], one['after']['gap']['mean'], one['turned']['largest'], one['faces']), (.03, .002, 0., 2 * N * N))
        self.assertAlmostEqual(one['area'][0], 1., places=3)
        self.assertEqual(compact(reply, pc.compact)['good'], ['patch'])

    def test_a_tilt_that_came_with_the_projection(self):
        ridge = lambda x, z: .02 + (x if x > 0 else 0.)                 # 45 degrees on one half
        reply, one = self.check(model(lambda x, z: .02), model(ridge))
        self.assertFalse(reply['ok'])
        self.assertEqual(one['found'], {'tilted_by_projection': N * N})
        worst = one['worst']['tilted_by_projection'][0]
        self.assertEqual((worst['lean'], worst['face'][0]), ([0., 45.], 'patch'))
        self.assertGreater(worst['at'][0], 0)
        self.assertAlmostEqual(one['turned']['largest'], 45., places=1)
        self.assertAlmostEqual(one['area'][1], math.sqrt(2), places=3)

    def test_a_tilt_the_source_had_is_no_fault_of_the_projection(self):
        ridge = lambda x, z: .02 + (x if x > 0 else 0.)
        reply, one = self.check(model(ridge), model(lambda x, z: ridge(x, z) - .01))
        self.assertTrue(reply['ok'])
        self.assertEqual(one['found'], {'tilted_already': N * N})
        slope = lambda x, z: x
        _, one = self.check(model(lambda x, z: .02, slope), model(lambda x, z: x + .02, slope))       # laid along a slope: it turned, and lies flat on it
        self.assertAlmostEqual(one['before']['lean']['largest'], 45., places=1)
        self.assertLess(one['after']['lean']['largest'], .1)

    def test_gaps_before_and_after(self):
        sunk = lambda x, z: .002 if x < .03 else -.004
        reply, one = self.check(model(lambda x, z: .002), model(sunk), gap=[0, .01])
        self.assertFalse(reply['ok'])
        self.assertEqual(list(k for k in one['found'] if k.startswith('too_')), ['too_near_by_projection'])
        self.assertEqual(one['worst']['too_near_by_projection'][0]['gap'], [.002, -.004])
        self.assertAlmostEqual(one['after']['gap']['smallest'], -.004, places=6)
        _, one = self.check(model(lambda x, z: .05), model(lambda x, z: .05), gap=[0, .01])
        self.assertEqual(list(one['found']), ['too_far_already'])
        self.assertFalse(one['ok'])

    def test_a_surface_in_a_file_of_its_own_and_a_box(self):
        lone = glb_io.write_glb({'joints': [{'name': 'root', 'parent': None, 'world': glb_io.IDENTITY}], 'meshes': [mesh('ground', *sheet(lambda x, z: .01, .4))]})
        region = {'name': 'half', 'part': {'meshes': ['patch'], 'box': {'low': [0, -1, -1], 'high': [1, 1, 1]}}, 'on': {'meshes': ['ground']}}
        reply, one = self.check(model(lambda x, z: .03), model(lambda x, z: .012), region, surface=self.file('c.glb', lone))
        self.assertEqual((one['faces'], one['after']['gap']['mean']), (N * N, .002))
        self.assertEqual(sorted(reply['inputs']), ['after', 'before', 'surface'])
        self.assertEqual(len(compact(reply, pc.compact)['read']), 3)

    def test_what_is_refused(self):
        def refused(path, *files, **args):
            with self.assertRaises(CompareRefused) as caught:
                self.check(*files, **args)
            self.assertEqual(caught.exception.path, path, str(caught.exception))
        flat = model(lambda x, z: .01)
        other = glb_io.write_glb({'joints': [{'name': 'root', 'parent': None, 'world': glb_io.IDENTITY}], 'meshes': [mesh('patch', *sheet(lambda x, z: 0.))]})
        refused('after', flat, other)
        refused('regions[0]', flat, flat, region=dict(REGION, on={'meshes': ['patch']}))
        refused('regions[0]', flat, model(lambda x, z: 1.))
        refused('gap', flat, flat, gap=[1, 0])


if __name__ == '__main__':
    unittest.main()
