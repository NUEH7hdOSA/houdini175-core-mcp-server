"""assembly_controls_job: controls -> parametric tables -> one assembly_job per condition, compared (fake runner)."""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import glb_io
from assembly_controls import ControlsRefused, prepare, run_controls, table, validate
from test_glb_io import scene


def write(folder, name, data):
    with open(os.path.join(folder, name), 'wb') as handle:
        handle.write(data)
    return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}


class ControlsTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)
        self.body = write(self.folder, 'body.glb', glb_io.write_glb(scene()))
        patch = mock.patch.dict(os.environ, {'BOUNDED_MCP_IMPORT_DIR': self.folder})
        patch.start()
        self.addCleanup(patch.stop)
        self.args = {'assembly': {'parts': [{'id': 'body', 'source': self.body, 'max_points': 100, 'skin': True,
                                             'morphs': {'prefix': 'morph_'}}],
                                  'rig': {'skeleton': self.body}, 'export': {'format': 'glb'}},
                     'controls': [{'name': 'reach', 'min': 0, 'max': 1, 'default': 0,
                                   'drives': [{'bone': 'b1', 'tail': [.5, 0, 0]}, {'bone': 'b1', 'section': .5}]}],
                     'conditions': [{'name': 'long', 'values': {'reach': 1}}]}
        self.jobs = []

    def runner(self, stale=False):
        def run(name, args):
            self.assertEqual(name, 'assembly_job')
            job = '%032x' % (len(self.jobs) + 1)
            self.jobs.append(args['rig']['parametric'])
            moved = scene()
            if 'sections' in args['rig']['parametric'] and args['rig']['parametric']['sections'][0]['scale'] != 1:
                moved['meshes'][0]['positions'] = [v * 1.1 for v in moved['meshes'][0]['positions']]
            if stale and len(self.jobs) == 3:
                moved['meshes'][0]['targets'] = [('open', [0.] * 12)]
            folder = os.path.join(self.runs, job, 'artifacts', 'export')
            os.makedirs(folder)
            data = glb_io.write_glb(moved)
            write(folder, 'assembly.glb', data)
            return {'job_id': job, 'rig': {'parametric': {'moved_bones': []}, 'weights_unchanged': True},
                    'export': {'files': {'assembly.glb': {'sha256': hashlib.sha256(data).hexdigest()}},
                               'glb': {'inverse_bind_max_error': 0.}}}
        return run

    def test_tables_add_drives_relative_to_the_default(self):
        request = validate(self.args)
        skeleton = [{'name': 'b1'}]
        self.assertEqual(table(skeleton, request['controls'], {}),
                         {'joints': [{'bone': 'b1', 'tail_offset': [0., 0., 0.]}], 'sections': [{'bone': 'b1', 'scale': 1.}]})
        self.assertEqual(table(skeleton, request['controls'], {'reach': 1.}),
                         {'joints': [{'bone': 'b1', 'tail_offset': [.5, 0., 0.]}], 'sections': [{'bone': 'b1', 'scale': 1.5}]})

    def test_runs_defaults_conditions_and_defaults_again_and_compares(self):
        request = prepare(validate(self.args), self.runs, self.folder)
        reply = run_controls(self.runner(), request, self.runs)
        self.assertEqual([c['condition'] for c in reply['conditions']], ['defaults', 'long', 'defaults_again'])
        self.assertEqual(reply['houdini_runs'], 3)
        self.assertTrue(reply['round_trip']['within_tolerance'])
        long = reply['conditions'][1]['against_defaults']['meshes']
        tube = [m for m in long if m['mesh'] == 'part_tube'][0]
        self.assertGreater(tube['rest_position']['max'], .05)
        self.assertEqual(self.jobs[0], self.jobs[2])

    def test_a_left_over_morph_fails_the_round_trip(self):
        request = prepare(validate(self.args), self.runs, self.folder)
        with self.assertRaises(RuntimeError):
            run_controls(self.runner(stale=True), request, self.runs)

    def test_refusals_name_the_field(self):
        cases = [
            (dict(self.args, conditions=[{'name': 'x', 'values': {'reach': 5}}]), 'conditions[0].values.reach'),
            (dict(self.args, conditions=[{'name': 'defaults', 'values': {}}]), 'conditions[0].name'),
            (dict(self.args, controls=[dict(self.args['controls'][0], default=3)]), 'controls[0]'),
            (dict(self.args, assembly=dict(self.args['assembly'], export={'format': 'fbx'})), 'assembly.export'),
        ]
        for args, path in cases:
            with self.assertRaises(ControlsRefused) as caught:
                validate(args)
            self.assertEqual(caught.exception.path, path)
        bad = copy.deepcopy(self.args)
        bad['controls'][0]['drives'][0]['bone'] = 'nobody'
        with self.assertRaises(ControlsRefused):
            prepare(validate(bad), self.runs, self.folder)
        shrink = copy.deepcopy(self.args)
        shrink['controls'][0]['drives'][1]['section'] = -2.
        with self.assertRaises(ControlsRefused) as caught:
            prepare(validate(shrink), self.runs, self.folder)
        self.assertEqual(caught.exception.path, 'conditions')


if __name__ == '__main__':
    unittest.main()
