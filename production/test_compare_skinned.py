"""compare_skinned: two skinned GLBs compared without Houdini, by bone, morph and vertex with the vertex that differs."""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import glb_io
from compare_skinned import CompareRefused, read_skinned, run, validate
from test_glb_io import ROLL, scene


def write(folder, name, data):
    with open(os.path.join(folder, name), 'wb') as handle:
        handle.write(data)
    return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)
        self.base = write(self.folder, 'base.glb', glb_io.write_glb(scene()))

    def compare(self, target_scene, **extra):
        target = write(self.folder, 'target.glb', glb_io.write_glb(target_scene))
        return run(dict({'base': self.base, 'target': target}, **extra), self.runs, self.folder)

    def test_identical_files_are_within_tolerance(self):
        report = self.compare(scene())
        self.assertTrue(report['within_tolerance'])
        tube = [m for m in report['meshes'] if m['base'] == 'part_tube'][0]
        self.assertEqual(tube['paired'], 4)
        self.assertEqual(tube['morphs']['open']['max'], 0.)
        self.assertFalse(report['started_houdini'])

    def test_one_moved_vertex_one_morph_and_one_weight_are_located(self):
        changed = scene()
        tube = changed['meshes'][0]
        tube['positions'] = list(tube['positions'])
        tube['positions'][7] += .01  # vertex 2, y
        tube['targets'] = [('open', [0., 0., 0., 0., .1, 0., 0., 0., 0., 0., 0., .25])]  # vertex 3
        tube['weights'] = [1., 0, 0, 0, .3, .7, 0, 0, 1., 0, 0, 0, 1., 0, 0, 0]  # vertex 1
        report = self.compare(changed)
        self.assertFalse(report['within_tolerance'])
        entry = [m for m in report['meshes'] if m['base'] == 'part_tube'][0]
        self.assertEqual(entry['rest_position']['at']['target'], 2)
        self.assertAlmostEqual(entry['rest_position']['max'], .01, places=6)
        self.assertEqual(entry['rest_position']['over_tolerance'], 1)
        self.assertEqual(entry['morphs']['open']['at']['target'], 3)
        self.assertAlmostEqual(entry['morphs']['open']['max'], .05, places=6)
        self.assertEqual(entry['weights']['b0']['at']['target'], 1)
        self.assertAlmostEqual(entry['weights']['b1']['max'], .2, places=6)
        self.assertEqual(report['meshes_over_tolerance'], ['part_tube'])

    def test_other_joint_axes_with_matching_binds_skin_the_same(self):
        # The target's joint b1 has another rest rotation but its inverse bind follows it: skinning is unchanged.
        changed = scene()
        changed['joints'][1]['world'] = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 1., 0., 1.)
        report = self.compare(changed)
        self.assertGreater(report['joints']['world_max'], .5)
        entry = [m for m in report['meshes'] if m['base'] == 'part_tube'][0]
        self.assertLess(entry['rest_skinned']['max'], 1e-6)
        # The same world pose then also moves both files alike.
        posed = self.compare(changed, pose=[{'bone': 'b1', 'rotate': [0, 0, 45]}])
        entry = [m for m in posed['meshes'] if m['base'] == 'part_tube'][0]
        self.assertLess(entry['posed_skinned']['max'], 1e-6)

    def test_position_match_survives_reordered_vertices(self):
        changed = scene()
        tube = changed['meshes'][0]
        order = [2, 0, 3, 1]
        for key, width in (('positions', 3), ('normals', 3), ('uvs', 2), ('joints', 4), ('weights', 4)):
            tube[key] = [tube[key][width * o + k] for o in order for k in range(width)]
        tube['targets'] = [(n, [d[3 * o + k] for o in order for k in range(3)]) for n, d in tube['targets']]
        remap = dict((o, i) for i, o in enumerate(order))
        tube['indices'] = [remap[i] for i in tube['indices']]
        self.assertFalse(self.compare(changed)['within_tolerance'])
        report = self.compare(changed, match='position')
        self.assertTrue(report['within_tolerance'], json.dumps(report['meshes'], indent=1)[:2000])

    def test_job_exports_are_found_only_when_verified_and_listed(self):
        job = 'a' * 32
        export = os.path.join(self.runs, job, 'artifacts', 'export')
        os.makedirs(export)
        data = glb_io.write_glb(scene())
        source = write(export, 'assembly.glb', data)
        with open(os.path.join(self.runs, job, 'artifacts', 'ASSEMBLY.json'), 'w') as handle:
            json.dump({'export': {'files': {'assembly.glb': {'bytes': len(data), 'sha256': source['sha256']}}}}, handle)
        process = os.path.join(self.runs, job, 'PROCESS.json')
        with open(process, 'w') as handle:
            json.dump({'assembly_verified': False}, handle)
        args = {'base': self.base, 'target': {'job': job, 'sha256': source['sha256']}}
        with self.assertRaises(CompareRefused) as caught:
            run(args, self.runs, self.folder)
        self.assertEqual(caught.exception.path, 'target.job')
        with open(process, 'w') as handle:
            json.dump({'assembly_verified': True}, handle)
        self.assertTrue(run(args, self.runs, self.folder)['within_tolerance'])
        with self.assertRaises(CompareRefused) as caught:
            run(dict(args, target={'job': job, 'sha256': 'b' * 64}), self.runs, self.folder)
        self.assertEqual(caught.exception.path, 'target.sha256')

    def test_validation_names_the_field(self):
        for args, path in (({'base': {'file': '../x.glb', 'sha256': 'a' * 64}, 'target': self.base}, 'base'),
                           ({'base': self.base, 'target': self.base, 'tolerance': 5}, 'tolerance'),
                           ({'base': self.base, 'target': self.base, 'pose': [{'bone': 'b', 'rotate': [0, 0]}]}, 'pose[0]')):
            with self.assertRaises(CompareRefused) as caught:
                validate(args)
            self.assertEqual(caught.exception.path, path)

    def test_lenient_reader_takes_separate_vertex_arrays_per_primitive(self):
        data = glb_io.write_glb(scene())
        length = int.from_bytes(data[12:16], 'little')
        document = json.loads(data[20:20 + length])
        mesh = [m for m in document['meshes'] if m['name'] == 'part_hat'][0]
        mesh['primitives'].append(copy.deepcopy(mesh['primitives'][0]))
        mesh['primitives'][1]['attributes']['POSITION'] = mesh['primitives'][0]['attributes']['POSITION']
        from test_glb_io import rebuild
        read = read_skinned(rebuild(document, data[20 + length:]))
        self.assertEqual(len(read['meshes']['part_hat']['P']), 9)  # the shared array counts once


class AdapterTests(unittest.TestCase):
    def test_tool_runs_without_a_worker_or_budget(self):
        from production_adapter import ProductionServer
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        base = write(folder, 'a.glb', glb_io.write_glb(scene()))
        with mock.patch.dict(os.environ, {'BOUNDED_MCP_IMPORT_DIR': folder}):
            server = ProductionServer(lambda *a, **k: self.fail('no worker'))
            server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
            server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                   'params': {'name': 'compare_skinned', 'arguments': {'base': base, 'target': base}}})
            self.assertTrue(json.loads(reply['result']['content'][0]['text'])['within_tolerance'])
            bad = server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                                 'params': {'name': 'compare_skinned', 'arguments': {'base': base}}})
            self.assertEqual(bad['error']['code'], -32602)
            self.assertEqual(server.jobs, 0)


if __name__ == '__main__':
    unittest.main()
