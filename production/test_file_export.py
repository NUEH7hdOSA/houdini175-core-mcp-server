import os
import shutil
import tempfile
import unittest

from file_export import EXPORT_DIR_ENV, deliver_exports, export_controls
from production_adapter import input_schema
from schema import validate_sop_request


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


BASE = {'nodes': [N('t', 'torus'), N('x', 'xform'), N('v', 'vdb_from_mesh'), N('m', 'vdb_to_mesh')],
        'connections': [{'src': 't', 'dst': 'x', 'input': 0}, {'src': 'x', 'dst': 'v', 'input': 0},
                        {'src': 'v', 'dst': 'm', 'input': 0}], 'output': 'm'}


def job(exports):
    return dict(BASE, exports=exports)


class ExportValidationTests(unittest.TestCase):
    def test_entries_and_controls(self):
        graph, _ = validate_sop_request(job([{'name': 'ring', 'node': 'x', 'format': 'ply', 'frame': 3},
                                              {'name': 'spin', 'node': 't', 'format': 'abc', 'frames': [1, 24]}]))
        ply, abc = graph['exports']
        self.assertEqual((ply['file'], ply['frame'], abc['file'], abc['frames']), ('ring.ply', 3, 'spin.abc', [1, 24]))
        self.assertEqual(dict(export_controls(ply))['sopoutput'], '$HIP/exports/ring.ply')
        self.assertEqual(dict(export_controls(abc))['sop_path'], '/obj/job_geometry/t')
        self.assertEqual(dict(export_controls(abc))['trange'], 1)
        graph, _ = validate_sop_request(job([{'name': 'one', 'node': 'x', 'format': 'abc'}]))
        self.assertEqual(dict(export_controls(graph['exports'][0]))['trange'], 0)

    def test_fbx_export(self):
        graph, _ = validate_sop_request(job([{'name': 'car', 'node': 'x', 'format': 'fbx', 'frame': 2}]))
        controls = dict(export_controls(graph['exports'][0]))
        self.assertEqual((controls['startnode'], controls['sopoutput'], controls['f1'], controls['prerender']),
                         ('/obj/export_car_src', '$HIP/exports/car.fbx', 2., ''))

    def test_refusals(self):
        ok = {'name': 'ring', 'node': 'x', 'format': 'obj'}
        bad = [[], [ok] * 5, [ok, dict(ok)], [dict(ok, name='Ring')], [dict(ok, name='../a')], [dict(ok, node='zz')],
               [dict(ok, node='v')], [dict(ok, format='usd')], [dict(ok, format='fbx', frames=[1, 2])], [dict(ok, frame=0)], [dict(ok, frames=[1, 2])],
               [dict(ok, format='abc', frame=2)], [dict(ok, format='abc', frames=[5, 2])], [dict(ok, path='C:/x')]]
        for exports in bad:
            with self.subTest(exports=exports), self.assertRaises(ValueError):
                validate_sop_request(job(exports))

    def test_schema(self):
        self.assertIn('exports', input_schema()['properties'])


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.job = os.path.join(self.root, 'job')
        os.makedirs(os.path.join(self.job, 'artifacts', 'exports'))
        with open(os.path.join(self.job, 'artifacts', 'exports', 'ring.obj'), 'w') as handle:
            handle.write('v 0 0 0\n')
        self.target = os.path.join(self.root, 'out')
        os.mkdir(self.target)

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_copies_into_a_new_job_folder_once(self):
        self.assertIsNone(deliver_exports(self.job, 'abc123', {}))
        path = deliver_exports(self.job, 'abc123', {EXPORT_DIR_ENV: self.target})
        self.assertEqual(os.listdir(path), ['ring.obj'])
        with self.assertRaises(OSError):
            deliver_exports(self.job, 'abc123', {EXPORT_DIR_ENV: self.target})
        with self.assertRaises(ValueError):
            deliver_exports(self.job, 'x', {EXPORT_DIR_ENV: 'relative'})


if __name__ == '__main__':
    unittest.main()
