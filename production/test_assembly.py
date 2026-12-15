"""assembly_job request rules, source checks, estimate and the parent's final check (no Houdini)."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from assembly_spec import MAX_PART_POINTS, MAX_SCENE_POINTS, estimate, finish_assembly, resolve_sources, validate_assembly
from production_adapter import ProductionServer

JOB = 'a' * 32


def write(path, data):
    with open(path, 'wb') as handle:
        handle.write(data)


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.data = b'part bytes'
        self.sha = hashlib.sha256(self.data).hexdigest()
        art = os.path.join(self.runs, JOB, 'artifacts')
        os.makedirs(art)
        write(os.path.join(art, 'geometry.bgeo.sc'), self.data)
        write(os.path.join(self.runs, JOB, 'PROCESS.json'), json.dumps({'sop_readback_verified': True}).encode())
        write(os.path.join(art, 'RESULT.json'), json.dumps({'own_bgeo_reloaded': True, 'points': 300, 'primitives': 100,
                   'files': {'geometry.bgeo.sc': {'sha256': self.sha}}}).encode())

    def args(self, **part):
        base = {'id': 'tube_a', 'source': {'job': JOB, 'sha256': self.sha}, 'max_points': 400, 'translate': [1, 0, 0]}
        base.update(part)
        return {'parts': [base]}

    def test_valid_request_and_estimate(self):
        spec = validate_assembly(self.args())
        value = estimate(spec, resolve_sources(spec, self.runs))
        self.assertEqual(value['parts'][0]['points'], 300)
        self.assertEqual(value['totals']['scene_limit'], MAX_SCENE_POINTS)

    def test_groups_are_kept(self):
        spec = validate_assembly(self.args(groups=['lid', 'base'], names=['Side']))
        self.assertEqual((spec['parts'][0]['groups'], spec['parts'][0]['names']), (['lid', 'base'], ['Side']))
        self.assertEqual(validate_assembly(self.args())['parts'][0]['groups'], [])

    def test_refusals_are_located(self):
        cases = [(dict(max_points=MAX_PART_POINTS + 1), 'parts[0].max_points'), (dict(translate=[0, 0, 5000]), 'parts[0].translate[2]'),
                 (dict(source={'job': 'x', 'sha256': self.sha}), 'parts[0].source.job'),
                 (dict(source={'file': 'a.obj', 'sha256': self.sha}), 'parts[0].source.file'),
                 (dict(groups=['ok', 'ok']), 'parts[0].groups'), (dict(groups=['bad group']), 'parts[0].groups'),
                 (dict(groups='lid'), 'parts[0].groups')]
        for change, path in cases:
            with self.subTest(path=path), self.assertRaises(ValueError) as caught:
                validate_assembly(self.args(**change))
            self.assertEqual(caught.exception.path, path)
        many = {'parts': [dict(self.args()['parts'][0], id='p%d' % i, max_points=MAX_SCENE_POINTS // 5) for i in range(6)]}
        with self.assertRaises(ValueError) as caught:
            validate_assembly(many)
        self.assertEqual(caught.exception.detail['limit'], MAX_SCENE_POINTS)

    def test_sources_are_checked_before_a_worker(self):
        spec = validate_assembly(self.args(max_points=200))
        with self.assertRaises(ValueError) as caught:
            resolve_sources(spec, self.runs)
        self.assertEqual(caught.exception.path, 'parts[0].max_points')
        spec = validate_assembly(self.args(source={'job': 'b' * 32, 'sha256': self.sha}))
        with self.assertRaisesRegex(ValueError, 'no job'):
            resolve_sources(spec, self.runs)

    def test_import_file_needs_the_given_hash(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        write(os.path.join(folder, 'rig.bgeo.sc'), self.data)
        spec = validate_assembly(self.args(source={'file': 'rig.bgeo.sc', 'sha256': self.sha}))
        self.assertIsNone(resolve_sources(spec, self.runs, folder)[0]['points'])
        spec = validate_assembly(self.args(source={'file': 'rig.bgeo.sc', 'sha256': '0' * 64}))
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            resolve_sources(spec, self.runs, folder)

    def test_parent_final_check(self):
        run = os.path.join(self.runs, 'f' * 32)
        out = os.path.join(run, 'artifacts')
        os.makedirs(os.path.join(out, 'parts'))
        write(os.path.join(out, 'parts', 'tube_a.bgeo.sc'), self.data)
        write(os.path.join(out, 'assembly.hip'), b'hip')
        report = {'own_hip_reloaded': True, 'points': 300, 'primitives': 100,
                  'files': {'assembly.hip': {'bytes': 3, 'sha256': hashlib.sha256(b'hip').hexdigest()}},
                  'parts': [{'id': 'tube_a', 'points': 300, 'copy': {'sha256': self.sha}}]}
        write(os.path.join(out, 'ASSEMBLY.json'), json.dumps(report).encode())
        self.assertEqual(finish_assembly(run, self.args())['points'], 300)
        write(os.path.join(out, 'assembly.hip'), b'hip!')
        with self.assertRaisesRegex(ValueError, 'differs'):
            finish_assembly(run, self.args())

    def test_estimate_tool_runs_no_worker(self):
        calls = []
        server = ProductionServer(lambda *a, **k: calls.append(a) or {})
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                               'params': {'name': 'assembly_estimate', 'arguments': self.args(max_points=MAX_PART_POINTS + 1)}})
        self.assertEqual(reply['error']['data']['path'], 'parts[0].max_points')
        self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
