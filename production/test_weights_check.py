"""weights_check on two small legs: a stray patch, a hard border and rules; written, read back and measured again."""
import json
import shutil
import tempfile
import unittest

import glb_io
import weights_check
from compare_skinned import CompareRefused, read_skinned, source_bytes
from test_clothes_check import mesh, scene
from test_compare_skinned import write

THIGH, OTHER = 1, 2  # LeftUpLeg, LeftLeg


def patch(p):
    """The left leg as usual, but a spot on the front of the thigh follows the shin too."""
    if p[0] > 0 and p[2] > .03 and .66 < p[1] < .78:
        return [(OTHER, .7), (THIGH, .3)]
    first = 1 if p[0] > 0 else 3
    s = min(1., max(0., (.55 - p[1]) / .1))
    return [(first, 1. - s), (first + 1, s)]


def border(p):
    """The knee turns from thigh to shin from one ring to the next."""
    first = 1 if p[0] > 0 else 3
    return [(first + (p[1] < .5), 1.)]


def model(follow):
    out = scene()
    body = out['meshes'][0]
    P = list(zip(*[iter(body['positions'])] * 3))
    T = list(zip(*[iter(body['indices'])] * 3))
    out['meshes'][0] = mesh('body', P, T, follow)
    return glb_io.write_glb(out)


class WeightsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder, cls.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        cls.stray = write(cls.folder, 'stray.glb', model(patch))
        cls.hard = write(cls.folder, 'hard.glb', model(border))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)
        shutil.rmtree(cls.runs)

    def check(self, skin, **extra):
        return weights_check.run(dict({'skin': skin, 'motions': ['squat'], 'fps': 8, 'meshes': ['body']}, **extra), self.runs, self.folder)

    def refused(self, path, **extra):
        with self.assertRaises(CompareRefused) as caught:
            self.check(self.stray, **extra)
        self.assertEqual(caught.exception.path, path, str(caught.exception))

    def written(self, reply, number=0):
        entry = reply['files'][number]
        return read_skinned(source_bytes({'job': reply['job'], 'sha256': entry['sha256']}, 'skin', self.runs)[0], True)

    def test_a_stray_patch_is_named_and_taken_out(self):
        reply = self.check(self.stray, fix={})
        self.assertFalse(reply['ok'])
        area = reply['areas'][0]
        self.assertEqual(area['stray_patch']['joint'], 'LeftLeg')
        self.assertLess(abs(area['centre'][1] - .72), .06)
        self.assertIn('LeftLeg', [p['joint'] for p in area['pulled_apart_by']])
        self.assertTrue(reply['fix']['ok'], reply['fix'])
        self.assertLess(reply['fix']['largest_move_at_rest'], 1e-6)
        before, after = read_skinned(open(self.folder + '/stray.glb', 'rb').read(), True), self.written(reply)
        for name, one in after['meshes'].items():
            self.assertEqual((one['P'], one['triangles']), (before['meshes'][name]['P'], before['meshes'][name]['triangles']))
            if name != 'body':
                self.assertEqual(one['influences'], before['meshes'][name]['influences'])
        P = after['meshes']['body']['P']
        for v, row in enumerate(after['meshes']['body']['influences']):
            if P[3 * v] > 0 and .6 < P[3 * v + 1]:
                self.assertLess(row.get('LeftLeg', 0.), .2)
            self.assertAlmostEqual(sum(row.values()), 1., 4)
        far = [v for v in range(len(P) // 3) if P[3 * v] < 0]  # the other leg was fine and stays
        self.assertTrue(all(after['meshes']['body']['influences'][v] == before['meshes']['body']['influences'][v] for v in far))

    def test_a_hard_border_is_evened_out(self):
        reply = self.check(self.hard, fix={})
        self.assertGreater(reply['meshes'][0]['bad_edges'], 0)
        self.assertNotIn('stray_patch', reply['areas'][0])
        was, now = reply['fix']['bad_edges']
        self.assertLess(now, was)
        self.assertLess(reply['fix']['after'][0]['largest_stretch'], reply['meshes'][0]['largest_stretch'])

    def test_rules(self):
        place = {'mesh': 'body', 'near': [.1, .72, .07], 'radius': .1}
        reply = self.check(self.stray, fix={'auto': False, 'rules': [dict(place, never=['LeftLeg'])]})
        self.assertTrue(reply['fix']['ok'], reply['fix'])
        self.assertGreater(reply['fix']['vertices_by_rule'][0], 0)
        reply = self.check(self.stray, fix={'rules': [{'mesh': 'body', 'hold': True}]})
        self.assertFalse(reply['fix']['written'])
        self.assertNotIn('files', reply)
        reply = self.check(self.stray, fix={'auto': False, 'rules': [dict(place, follow='LeftUpLeg')]})
        rows, P = self.written(reply)['meshes']['body']['influences'], self.written(reply)['meshes']['body']['P']
        inside = [v for v in range(len(rows)) if sum((a - b) ** 2 for a, b in zip(P[3 * v:3 * v + 3], place['near'])) < .0099]
        self.assertTrue(inside and all(rows[v] == {'LeftUpLeg': 1.} for v in inside))

    def test_only_fills_points_that_lose_everything(self):
        rule = {'mesh': 'body', 'near': [.1, .72, .07], 'radius': .1, 'only': ['LeftUpLeg']}
        reply = self.check(self.hard, fix={'auto': False, 'rules': [dict(rule, near=[.1, .3, 0.], radius=.12)]})
        rows, P = self.written(reply)['meshes']['body']['influences'], self.written(reply)['meshes']['body']['P']
        self.assertTrue(all(rows[v] == {'LeftUpLeg': 1.} for v in range(len(rows)) if P[3 * v] > 0 and abs(P[3 * v + 1] - .3) < .05))

    def test_colours_and_picture(self):
        reply = self.check(self.stray, colours='stretch', picture=True)
        self.assertTrue(reply['_picture'].startswith(b'\x89PNG'))
        self.assertEqual(reply['files'][0]['file'], 'stretch_colours.glb')
        read = self.written(reply)
        self.assertEqual(read['document']['materials'][-1]['name'], 'vertex_colours')
        self.assertTrue(all('COLOR_0' in p['attributes'] for m in read['document']['meshes'] for p in m['primitives']))
        json.dumps(dict((k, v) for k, v in reply.items() if k != '_picture'), allow_nan=False)

    def test_both_files_are_sources(self):
        reply = self.check(self.stray, colours='LeftLeg', fix={})
        self.assertEqual([f['file'] for f in reply['files']], ['weights_fixed.glb', 'LeftLeg_colours.glb'])
        for entry in reply['files']:
            source = {'job': reply['job'], 'sha256': entry['sha256']}
            self.assertEqual(self.check(source)['ok'], entry['file'] == 'weights_fixed.glb')

    def test_the_cut_to_four_joints_keeps_neighbours_alike(self):
        a = weights_check._cut({'a': .4, 'b': .3, 'c': .15, 'd': .0751, 'e': .0749}, 4)
        b = weights_check._cut({'a': .4, 'b': .3, 'c': .15, 'd': .0749, 'e': .0751}, 4)
        self.assertLessEqual(max(len(a), len(b)), 4)
        self.assertLess(weights_check._apart(a, b), .01)

    def test_refusals_name_the_field(self):
        self.refused('meshes[0]', meshes=['nothing'])
        self.refused('colours', colours='nothing')
        self.refused('fix.rules[0].never', fix={'rules': [{'mesh': 'body', 'never': ['nothing']}]})
        self.refused('fix.rules[0]', fix={'rules': [{'mesh': 'body'}]})
        self.refused('fix.rules[0]', fix={'rules': [{'mesh': 'body', 'near': [0, 0, 0], 'hold': True}]})
        self.refused('fix.rules[0]', fix={'rules': [{'mesh': 'body', 'near': [9, 9, 9], 'radius': .1, 'never': ['LeftLeg']}]})
        self.refused('fix', fix={'auto': False})
        self.refused('max_stretch', max_stretch=1)


if __name__ == '__main__':
    unittest.main()
