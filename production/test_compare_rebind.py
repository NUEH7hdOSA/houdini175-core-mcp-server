"""compare_rebind on synthetic skins that differ only in bone positions, and on the ways a re-bind goes wrong."""
import json
import os
import shutil
import struct
import tempfile
import unittest
from unittest import mock

import glb_io
from compare_rebind import run
from compare_skinned import CompareRefused
from production_adapter import ProductionServer
from test_compare_skinned import write
from test_glb_io import scene


def moved(offset=(.25, 0., 0.)):
    """The scene with joint b1 elsewhere; write_glb takes the inverse binds from the joint worlds, like a re-bind."""
    other = scene()
    world = list(other['joints'][1]['world'])
    world[12:15] = [a + b for a, b in zip(world[12:15], offset)]
    other['joints'][1]['world'] = tuple(world)
    return other


class RebindTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.base = write(self.folder, 'base.glb', glb_io.write_glb(scene()))

    def compare(self, data, **extra):
        data = data if isinstance(data, bytes) else glb_io.write_glb(data)
        return run(dict({'base': self.base, 'target': write(self.folder, 'target.glb', data)}, **extra), self.folder, self.folder)

    def test_only_the_bone_moved(self):
        report = self.compare(moved())
        self.assertTrue(report['only_bones_moved'])
        joint, = report['joints']['changed']
        self.assertEqual((joint['joint'], joint['head_moved'], joint['turned_degrees'], joint['vertices']), ('b1', .25, 0., 3))
        self.assertEqual(joint['world_base'][12:15], [0., 1., 0.])
        self.assertEqual(joint['world_target'][12:15], [.25, 1., 0.])
        self.assertEqual(report['joints']['unchanged_count'], 1)
        full, _, half = report['vertices']  # the vertices that follow b1, most first
        self.assertEqual((full['base'], full['position'], full['influences_base'], full['influences_target']),
                         (2, [1., 1., 0.], {'b1': 1.}, {'b1': 1.}))
        self.assertEqual((half['base'], half['influences_target']), (1, {'b0': .5, 'b1': .5}))

    def test_chosen_vertices(self):
        row, = self.compare(moved(), vertices=[{'mesh': 'part_tube', 'vertex': 0}])['vertices']
        self.assertEqual((row['base'], row['influences_base'], row['position_in_target']), (0, {'b0': 1.}, [0., 0., 0.]))
        for bad, path in (([{'mesh': 'part_tube', 'vertex': 9}], 'vertices[0]'), ([{'mesh': 'x', 'vertex': 0}], 'vertices[0].mesh'),
                          ([{'mesh': 'part_tube'}], 'vertices[0]'), ([], 'vertices')):
            with self.subTest(bad=bad), self.assertRaises(CompareRefused) as caught:
                self.compare(moved(), vertices=bad)
            self.assertEqual(caught.exception.path, path)

    def test_stale_bind(self):
        """The joint node moved but the inverse bind is the old one."""
        document_data = bytearray(glb_io.write_glb(moved()))
        before, after = glb_io.read_glb(glb_io.write_glb(scene())), glb_io.read_glb(bytes(document_data))

        old = struct.pack('<16f', *after['inverse_bind']['b1'])
        new = struct.pack('<16f', *before['inverse_bind']['b1'])
        self.assertEqual(document_data.count(old), 1)
        start = document_data.index(old)
        document_data[start:start + 64] = new
        report = self.compare(bytes(document_data))
        self.assertFalse(report['only_bones_moved'])
        self.assertFalse(report['binds_follow_the_joints'])
        self.assertEqual(report['joints']['stale_binds'][0]['joint'], 'b1')
        self.assertFalse(report['positions_unchanged'])
        tube = [m for m in report['meshes'] if m['base'] == 'part_tube'][0]
        self.assertEqual((tube['position']['max'], tube['rest_skinned']['at']['base']), (0., 2))
        self.assertAlmostEqual(tube['rest_skinned']['max'], .25, places=6)

    def test_changed_weights_and_positions_are_not_a_plain_rebind(self):
        other = moved()
        tube = other['meshes'][0]
        tube['weights'][4:6] = [.75, .25]
        report = self.compare(other)
        self.assertEqual((report['only_bones_moved'], report['positions_unchanged'], report['influences_unchanged']), (False, True, False))
        self.assertAlmostEqual(report['meshes'][-1]['share']['max'], .25)
        other = moved()
        other['meshes'][0]['positions'][0] = .5
        report = self.compare(other)
        self.assertEqual((report['positions_unchanged'], report['influences_unchanged']), (False, True))
        self.assertFalse(self.compare(scene())['only_bones_moved'], 'nothing moved')

    def test_validation(self):
        for args, path in (({}, ''), ({'base': self.base, 'target': self.base, 'pose': []}, ''),
                           ({'base': self.base, 'target': self.base, 'weight_tolerance': 5}, 'weight_tolerance'),
                           ({'base': self.base, 'target': {'file': '../x.glb', 'sha256': 'a' * 64}}, 'target')):
            with self.subTest(args=args), self.assertRaises(CompareRefused) as caught:
                run(args, self.folder, self.folder)
            self.assertEqual(caught.exception.path, path)

    def test_file_tools_run_without_a_worker_or_budget(self):
        with mock.patch.dict(os.environ, {'BOUNDED_MCP_IMPORT_DIR': self.folder}):
            server = ProductionServer(lambda *a, **k: self.fail('no worker'))
            server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
            server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            calls = [('compare_rebind', {'base': self.base, 'target': self.base}, 'only_bones_moved'),
                     ('motion_check', {'skin': self.base, 'motion': {'joints': ['b0'], 'times': [0], 'matrices': [list(glb_io.IDENTITY)]}}, 'times'),
                     ('measurement_report', {'measurements': [{'name': 'x', 'value': 1}]}, 'report_sha256')]
            for k, (name, args, key) in enumerate(calls):
                with self.subTest(name=name):
                    call = lambda n, a: server.handle({'jsonrpc': '2.0', 'id': n, 'method': 'tools/call', 'params': {'name': name, 'arguments': a}})
                    self.assertIn(key, json.loads(call(10 + k, args)['result']['content'][0]['text']))
                    refused = call(20 + k, {'path': 'C:/x'})['error']
                    self.assertEqual((refused['code'], refused['data']['path']), (-32602, 'path'))   # the field no tool has
            self.assertEqual(server.jobs, 0)


if __name__ == '__main__':
    unittest.main()
