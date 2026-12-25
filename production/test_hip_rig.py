"""hip_rig_job without Houdini: the request, where refusals point, and what the parent checks afterwards."""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import hip_rig
from input_errors import InputError
from schema import validate_call

REQUEST = {'file': 'rig.hip', 'capture': '/obj/skin/capture1', 'rig': '/obj/rig',
           'chains': [{'parent': 'spine', 'bones': [{'name': 'tail_1', 'head': [0, 1, 0], 'tail': [0, 1, 1]},
                                                    {'name': 'tail_2', 'head': [0, 1, 1], 'tail': [0, 1, 2]}]}],
           'weights': [{'group': 'back', 'root_blend': .1, 'radius': .5}]}


def changed(path, value):
    request = copy.deepcopy(REQUEST)
    place = request
    for key in path[:-1]:
        place = place[key]
    if value is None:
        del place[path[-1]]
    else:
        place[path[-1]] = value
    return request


class RequestTests(unittest.TestCase):
    def test_defaults_and_a_second_check_by_the_worker(self):
        checked = validate_call('hip_rig_job', REQUEST)
        self.assertEqual(checked['weights'], [{'group': 'back', 'chains': [0], 'root_blend': .1, 'radius': .5, 'from': 'parent', 'max_influences': 4,
                                               'blend_chains': False}])
        self.assertNotIn('frame', checked)
        self.assertEqual(hip_rig.validate(json.loads(json.dumps(checked))), checked)

    def test_refusals_use_the_names_of_this_tool(self):
        cases = [(('file',), '../rig.hip', 'file'), (('capture',), '/obj/skin', 'capture'), (('capture',), '/out/a/b', 'capture'),
                 (('rig',), 'rig', 'rig'), (('rig',), '/obj/../x', 'rig'), (('chains',), [], 'chains'), (('chains',), None, ''),
                 (('chains', 0, 'bones', 1, 'name'), 'tail_1', 'chains[0].bones[1].name'),
                 (('chains', 0, 'bones', 0, 'tail'), [0, 1, 0], 'chains[0].bones[0]'),
                 (('weights', 0, 'chains'), [1], 'weights[0].chains'), (('weights', 0, 'group'), 'a*', 'weights[0].group'),
                 (('weights', 0, 'names'), ['x'], 'weights[0]'), (('weights', 0, 'part'), 'x', 'weights[0]'),
                 (('weights', 0, 'weights_from'), {}, 'weights[0]'), (('weights', 0), 5, 'weights[0]'), (('weights',), 'all', 'weights'),
                 (('frame',), 'one', 'frame'), (('path',), 'C:/x', '')]
        for path, value, where in cases:
            with self.subTest(path=path, value=value), self.assertRaises(InputError) as caught:
                validate_call('hip_rig_job', changed(path, value))
            self.assertEqual(caught.exception.path, where, str(caught.exception))
            self.assertNotIn('rig.add_chains', str(caught.exception))

    def test_same_state(self):
        before = {'/obj/a': ([None], (1., 0.)), '/obj/b': (['/obj/a'], (0., 1.))}
        self.assertEqual(hip_rig._same_state(before, copy.deepcopy(before))['objects'], 2)
        for after in ({'/obj/a': before['/obj/a']}, dict(before, **{'/obj/b': ([None], (0., 1.))}), dict(before, **{'/obj/b': (['/obj/a'], (0., 1.1))})):
            with self.subTest(after=after), self.assertRaises(ValueError):
                hip_rig._same_state(before, after)

    def test_moved(self):
        self.assertEqual(hip_rig._moved((0., 0., 0., 1., 0., 0.), (0., 3., 4., 1., 0., 0.)), [5., 0.])
        with self.assertRaises(ValueError):
            hip_rig._moved((0., 0., 0.), ())


class FinishTests(unittest.TestCase):
    def setUp(self):
        self.run_folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run_folder)
        for folder, name, data in (('hip', 'source.hip', b'old'), ('artifacts', 'edited.hip', b'new')):
            os.makedirs(os.path.join(self.run_folder, folder))
            with open(os.path.join(self.run_folder, folder, name), 'wb') as handle:
                handle.write(data)

    def finish(self, **change):
        sha = lambda data: hashlib.sha256(data).hexdigest()
        report = {'version': 1, 'file': 'rig.hip', 'sha256': sha(b'old'), 'saved': {'sha256': sha(b'new')}, 'bones': [{}, {}], 'ranges': [{}],
                  'checks': {'probes': [{}], 'rest_max_error': 0., 'weights': {'outside_unchanged': True}}}
        report.update(change)
        with open(os.path.join(self.run_folder, 'artifacts', 'hip_rig.json'), 'w') as handle:
            json.dump(report, handle)
        return hip_rig.finish_rig(self.run_folder, hip_rig.validate(REQUEST))

    def test_the_report_must_match_the_files_and_the_request(self):
        self.assertIn('edited.hip', self.finish()['note'])
        for change, message in (({'file': 'x.hip'}, 'Malformed'), ({'sha256': '0'}, 'copy changed'), ({'saved': {'sha256': '0'}}, 'Saved HIP'),
                                ({'refused': 'no capture'}, 'no capture'), ({'bones': [{}]}, 'match the request'),
                                ({'checks': {'probes': [{}], 'rest_max_error': 1., 'weights': {'outside_unchanged': True}}}, 'not checked'),
                                ({'checks': {'probes': [{}], 'rest_max_error': 0., 'weights': {}}}, 'not checked')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                self.finish(**change)


if __name__ == '__main__':
    unittest.main()
