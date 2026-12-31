"""openings, measure and since of clothes_check."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import clothes_check
import clothes_fit
import glb_io
from compare_skinned import CompareRefused
from test_clothes_check import scene, tube

CAP = {'name': 'waist', 'box': {'low': [-1, .795, -1], 'high': [1, .85, 1]}}


def model(cap=False, narrow=None, body=None):
    """The legs with trousers and skirt of test_clothes_check; cap closes the skirt inside, at the hips, narrow pulls in one vertex of it."""
    value = scene()
    parts = dict((m['name'], m) for m in value['meshes'])
    skirt = parts['skirt']
    if cap:
        count = len(skirt['positions']) // 3
        skirt['positions'] += [0., .80, 0.]
        skirt['joints'] += [0, 0, 0, 0]
        skirt['weights'] += [1., 0., 0., 0.]
        skirt['indices'] += [v for s in range(16) for v in (count, 32 + (s + 1) % 16, 32 + s)]
    if narrow:
        skirt['positions'][3 * narrow] *= .9
    if body:
        parts['body']['positions'][3 * body] += .001
    return glb_io.write_glb(value)


class ExactTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def file(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def check(self, data, clothes, **extra):
        reply = clothes_check.run(json.loads(json.dumps(dict({'skin': self.file('new.glb', data), 'body': ['body'], 'clothes': [clothes], 'motions': ['walk'], 'fps': 6}, **extra))), self.folder, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply

    def test_a_disc_over_the_waist_is_no_fault_once_it_is_named(self):
        plain = self.check(model(), 'skirt', measure={})
        closed = self.check(model(cap=True), 'skirt', measure={})
        named = self.check(model(cap=True), {'mesh': 'skirt', 'openings': [CAP]}, measure={})
        self.assertGreater(closed['measured'][0]['crossing_places_at_rest'], 0)
        self.assertEqual(named['measured'][0]['crossing_places_at_rest'], 0)
        opening = named['measured'][0].pop('openings')[0]
        self.assertEqual((opening['name'], opening['faces']), ('waist', 16))
        self.assertGreater(opening['body_goes_through_at_times'], 0)
        self.assertEqual(named['measured'], plain['measured'])
        self.assertEqual(named['clothes'][0]['inside_body'], plain['clothes'][0]['inside_body'])

    def test_faces_that_cross_only_in_motion_and_the_distance(self):
        reply = self.check(model(), 'skirt', measure={})
        one = reply['measured'][0]
        self.assertFalse(reply['ok'])
        self.assertIn('faces_cross', reply['findings'])
        self.assertEqual((one['ok'], one['crossing_places_at_rest']), (False, 0))
        self.assertGreater(one['worst']['depth'], .002)
        self.assertEqual([f[0] for f in one['worst']['faces']], ['skirt', 'body'])
        self.assertLess(one['smallest_distance']['distance'], 0)
        self.assertTrue(all(n > 0 for n in one['worst']['crossing_faces']))
        self.assertLessEqual(one['first']['time'], max(r['time'] for r in one['times']))
        calm = self.check(model(), 'charm', measure={})['measured'][0]
        self.assertIn('smallest_distance', calm)

    def test_only_the_changed_part_is_looked_at(self):
        old = self.file('old.glb', model())
        reply = self.check(model(narrow=100), 'skirt', since=old, measure={})
        row = reply['rechecked']['clothes'][0]
        self.assertEqual(row['changed'], 1)
        self.assertTrue(1 < row['vertices'] < 12, row)
        self.assertLessEqual(reply['clothes'][0]['inside_body']['vertices'], row['vertices'])
        whole = self.check(model(narrow=100), 'skirt', measure={})
        self.assertGreaterEqual(whole['measured'][0]['times_with_new_or_deeper'], reply['measured'][0]['times_with_new_or_deeper'])

    def test_changed_skin_brings_the_cloth_beside_it_along(self):
        row = self.check(model(body=60), 'skirt', since=self.file('old.glb', model()), reach=.2)['rechecked']['clothes'][0]
        self.assertEqual(row['changed'], 0)
        self.assertTrue(0 < row['vertices'] < row['of'], row)

    def test_nothing_changed_is_no_pass_and_new_faces_count_whole(self):
        reply = self.check(model(), 'skirt', since=self.file('old.glb', model()), measure={})
        self.assertFalse(reply['ok'])
        self.assertIn('nothing_changed', reply['findings'])
        row = self.check(model(cap=True), 'skirt', since=self.file('old.glb', model()))['rechecked']['clothes'][0]
        self.assertEqual(row['vertices'], row['of'])
        self.assertIn('all_because', row)

    def test_refusals(self):
        data = model()
        source = self.file('old.glb', data)
        whole = {'name': 'all', 'box': {'low': [-9, -9, -9], 'high': [9, 9, 9]}}
        for path, clothes, extra in (('clothes[0].openings[0]', {'mesh': 'skirt', 'openings': [CAP]}, {}), ('clothes[0].openings', {'mesh': 'skirt', 'openings': [whole]}, {}),
                                     ('clothes[0].openings[0].materials', {'mesh': 'skirt', 'openings': [{'name': 'a', 'materials': ['lid']}]}, {}),
                                     ('since', 'skirt', {'since': source, 'fix': {}}), ('measure', 'skirt', {'measure': {}, 'fix': {}}), ('measure', 'skirt', {'measure': 1})):
            with self.assertRaises(CompareRefused) as caught:
                self.check(data, clothes, **extra)
            self.assertEqual(caught.exception.path, path, str(caught.exception))
        with self.assertRaises(CompareRefused):
            clothes_fit.validate({'skin': source, 'body': ['body'], 'clothes': [{'mesh': 'skirt', 'openings': [CAP]}]})


if __name__ == '__main__':
    unittest.main()
