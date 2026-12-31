"""array_changes: only the rows that changed, and whether everything else is the same."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import array_changes as ac
import glb_io
from compare_skinned import CompareRefused
from reply_text import compact
from test_variation_check import ball, mesh, obj


def model(lift=0., weight=1., extra=0., head=0.):
    P, T = ball((0, 0, 0), .1, 6, 8)
    Q = [(p[0], p[1] + (lift if k in (3, 4, 9) else 0.), p[2]) for k, p in enumerate(P)]
    blink = [0., 0., 0.] * len(P)
    blink[3 * 5 + 1] = .01 + extra
    one, two = mesh('face', Q, T, [('blink', blink), ('smile', [0., .001, 0.] * len(P))]), mesh('hair', P, T)
    one['joints'][1], one['weights'][:2] = 1, [weight, 1. - weight]
    joints = [{'name': n, 'parent': up, 'world': glb_io.IDENTITY[:12] + p + (1.,)} for n, up, p in (('root', None, (0., 0., 0.)), ('tip', 0, (0., .2 + head, 0.)))]
    return glb_io.write_glb({'joints': joints, 'meshes': [one, two]})


class ArrayTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)

    def compare(self, one, two, ending='glb', **args):
        sides = {}
        for side, data in (('base', one), ('target', two)):
            name = '%s.%s' % (side, ending)
            with open(os.path.join(self.folder, name), 'wb') as out:
                out.write(data)
            sides[side] = {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}
        reply = ac.run(json.loads(json.dumps(dict(sides, **args))), self.runs, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply, dict((e['array'], e) for e in reply['changed'])

    def test_many_files_in_one_short_list(self):
        def put(name, data):
            with open(os.path.join(self.folder, name), 'wb') as out:
                out.write(data)
            return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}
        old = put('old.glb', model())
        pairs = [{'base': old, 'target': put('same.glb', model())}, {'base': old, 'target': put('moved.glb', model(lift=.5))}, {'base': old, 'target': put('morph.glb', model(extra=.01, head=.1))}]
        reply = ac.run({'pairs': pairs, 'expected': ['face.POSITION']}, self.runs, self.folder)
        self.assertEqual([f['ok'] for f in reply['files']], [True, True, False])
        self.assertEqual(reply['files'][1]['changed'], {'face': ['POSITION']})
        self.assertIn('face.morph.blink.POSITION', reply['files'][2]['unexpected'])
        short = compact(reply, ac.compact)
        self.assertEqual(short['same_files'], ['same.glb ' + pairs[0]['target']['sha256'][:8]])
        self.assertEqual([f['file'].split()[0] for f in short['changed_files']], ['moved.glb', 'morph.glb'])
        self.assertEqual(short['changed_files'][1]['changed']['face'], ['morph'])
        self.assertLess(len(json.dumps(short)), 900)
        self.assertIn('hat.POSITION', ac.run({'pairs': pairs, 'expected': ['hat.POSITION']}, self.runs, self.folder)['warnings'][0])
        for path, args in (('pairs', {'pairs': pairs, 'write': True}), ('pairs', {'pairs': []}), ('pairs[1].target.sha256', {'pairs': [pairs[0], {'base': old, 'target': dict(old, sha256='0' * 64)}]})):
            with self.assertRaises(CompareRefused) as caught:
                ac.run(args, self.runs, self.folder)
            self.assertEqual(caught.exception.path, path)

    def test_the_same_file(self):
        reply, changed = self.compare(model(), model(), expected=[])
        self.assertTrue(reply['ok'] and reply['identical'])
        self.assertIn('face.morph.blink.POSITION', reply['same'])
        self.assertEqual(changed, {})

    def test_only_the_changed_rows_come_back(self):
        reply, changed = self.compare(model(), model(lift=.5), expected=['face.POSITION'])
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(list(changed), ['face.POSITION'])
        one = changed['face.POSITION']
        self.assertEqual((one['changed_rows'], one['ranges']), (3, [[3, 4], [9, 9]]))
        self.assertAlmostEqual(one['largest'], .5, places=6)
        self.assertEqual([v[0] for v in one['values']], [3, 4, 9])
        self.assertIn('hair.POSITION', reply['same'])
        _, changed = self.compare(model(), model(lift=.5), give='difference', rows=2)
        self.assertAlmostEqual(changed['face.POSITION']['values'][0][2], .5, places=6)
        self.assertEqual(changed['face.POSITION']['values_not_listed'], 1)
        short = compact(reply, ac.compact)
        self.assertEqual(short['changed'][0]['changed_rows'], 3)
        self.assertLess(len(json.dumps(short)), 700)

    def test_what_nobody_expected_makes_it_fail(self):
        reply, changed = self.compare(model(), model(lift=.5, weight=.75, extra=.01), expected=['face.morph.*', {'array': 'face.POSITION', 'rows': [[0, 4]]}])
        self.assertFalse(reply['ok'])
        self.assertEqual(changed['face.POSITION']['unexpected'], [[9, 9]])
        self.assertEqual(changed['face.WEIGHTS_0']['unexpected'], [[0, 0]])
        self.assertNotIn('unexpected', changed['face.morph.blink.POSITION'])
        self.assertNotIn('face.morph.smile.POSITION', changed)
        self.assertEqual(compact(reply, ac.compact)['changed'][-1]['array'], 'face.morph.blink.POSITION')

    def test_a_moved_joint_shows_in_nodes_and_binds(self):
        reply, changed = self.compare(model(), model(head=.1), expected=[])
        self.assertTrue(any(k.endswith('.inverse_binds') for k in changed), changed)
        self.assertIn('node.tip', [e['what'] for e in reply['other_changes']])
        self.assertFalse(reply['ok'])

    def test_tolerance_and_expected_that_stayed(self):
        reply, _ = self.compare(model(), model(lift=1e-6), tolerance=1e-5, expected=['face.POSITION'])
        self.assertTrue(reply['identical'])
        self.assertIn('face.POSITION', reply['warnings'][0])

    def test_obj_with_new_points_and_a_file_of_all_changes(self):
        P, T = ball((0, 0, 0), .1, 6, 8)
        reply, changed = self.compare(obj(P, T), obj([(0., 9., 0.)] + P[1:] + [(1., 1., 1.)], T), 'obj', write=True, rows=0, expected=['points'])
        self.assertTrue(reply['ok'])
        self.assertEqual((changed['points']['changed_rows'], changed['points']['new_rows']), (1, 1))
        with open(os.path.join(self.runs, reply['job'], 'artifacts', 'export', 'changes.json')) as handle:
            written = json.load(handle)
        self.assertEqual(written['arrays'][0]['values'], [[0, 0., 9., 0.], [len(P), 1., 1., 1.]])

    def test_refusals(self):
        for path, args in (('expected[0]', {'expected': ['nose.POSITION']}), ('give', {'give': 'all'}), ('rows', {'rows': -1}), ('', {'more': 1})):
            with self.assertRaises(CompareRefused) as caught:
                self.compare(model(), model(), **args)
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
