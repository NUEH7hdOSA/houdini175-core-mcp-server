"""inspect_assembly without Houdini: which job is accepted, how references are sorted, what the parent refuses."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import assembly_inspect as inspection
from input_errors import InputError
from production_adapter import ProductionServer
from schema import validate_call

JOB = 'c' * 32


def sha(data):
    return hashlib.sha256(data).hexdigest()


class InspectTests(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.art = os.path.join(self.runs, JOB, 'artifacts')
        os.makedirs(self.art)
        self.save(os.path.join(self.art, 'assembly.hip'), b'a scene')
        self.job(True, sha(b'a scene'))

    def save(self, path, data):
        with open(path, 'wb') as handle:
            handle.write(data)

    def job(self, verified, digest):
        self.save(os.path.join(self.runs, JOB, 'PROCESS.json'), json.dumps({'assembly_verified': verified}).encode())
        self.save(os.path.join(self.art, 'ASSEMBLY.json'), json.dumps({'files': {'assembly.hip': {'sha256': digest}}, 'parts': []}).encode())

    def test_only_a_verified_unchanged_job_is_accepted(self):
        request = inspection.worker_request({'job': JOB}, self.runs)
        self.assertEqual(request, {'job': JOB, 'hip_sha256': sha(b'a scene')})
        self.job(False, sha(b'a scene'))
        with self.assertRaisesRegex(InputError, 'not verified'):
            inspection.source_job(self.runs, JOB)
        self.job(True, sha(b'another scene'))
        with self.assertRaisesRegex(InputError, 'changed'):
            inspection.source_job(self.runs, JOB)
        with self.assertRaisesRegex(InputError, 'no job'):
            inspection.source_job(self.runs, 'd' * 32)

    def test_validation(self):
        self.assertEqual(validate_call('inspect_assembly', {'job': JOB}), {'job': JOB})
        for args in ({}, {'job': 'x'}, {'job': '../' + JOB}, {'job': JOB, 'path': 'C:/x'}, [], {'job': JOB + '\n'}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_call('inspect_assembly', args)

    def test_unknown_job_uses_no_budget(self):
        server = ProductionServer(lambda *a, **k: self.fail('no worker'))
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'inspect_assembly', 'arguments': {'job': 'e' * 32}}})
        self.assertEqual((reply['error']['data']['path'], server.jobs), ('job', 0))

    def test_the_part_source_is_the_requested_file(self):
        copied = {'file': 'tube.glb', 'bytes': 1, 'sha256': 'a' * 64}
        self.assertEqual(inspection.part_source(copied), {'file': 'tube.glb', 'sha256': 'a' * 64})
        asked = {'file': 'tube_skin.glb', 'sha256': 'a' * 64}
        self.assertEqual(inspection.part_source(dict(copied, source=asked)), asked)

    def test_references_are_sorted_by_where_they_point(self):
        kind = lambda raw, expanded=None: inspection.classify(raw, expanded or raw, 'D:/work/inspected', 'C:/Houdini')
        self.assertEqual(kind('$HIP/parts/a.bgeo.sc', 'D:/work/inspected/parts/a.bgeo.sc'), 'own')
        with mock.patch('os.path.normcase', str.lower):
            self.assertEqual(kind('d:/WORK/inspected/a.bgeo'), 'own')
        for raw in ('D:/work/inspected2/a.bgeo', '$JOB/a.bgeo', '$HIP/../a.bgeo', 'E:/a.png'):
            self.assertEqual(kind(raw, raw.replace('$HIP', 'D:/work/inspected').replace('$JOB', 'D:/job')), 'external', raw)
        self.assertEqual((kind('op:/obj/a'), kind(''), kind('opdef:/Sop/x?y')), ('node', 'node', 'builtin'))
        self.assertEqual(kind('$HFS/houdini/pic/a.jpg', 'C:/Houdini/houdini/pic/a.jpg'), 'builtin')
        self.assertEqual(inspection.relative('D:/work/inspected/parts/a.bgeo.sc', 'D:/work/inspected'), 'parts/a.bgeo.sc')

    def test_dependencies_are_copied_once_and_missing_ones_reported(self):
        os.mkdir(os.path.join(self.art, 'parts'))
        self.save(os.path.join(self.art, 'parts', 'a.bgeo.sc'), b'points')
        target = os.path.join(self.runs, 'new')
        os.mkdir(target)
        ref = lambda name, parm: ('own', '$HIP/' + name, os.path.join(target, name), parm)
        files = inspection._bring(self.art, target, [ref('parts/a.bgeo.sc', '/obj/a/load/file'), ref('parts/a.bgeo.sc', '/obj/b/load/file'),
                                                     ref('parts/gone.bgeo.sc', '/obj/c/load/file'), ('external', 'E:/x', 'E:/x', '/obj/d/f')])
        self.assertEqual([(f['path'], f['found'], len(f['used_by'])) for f in files],
                         [('$HIP/parts/a.bgeo.sc', True, 2), ('$HIP/parts/gone.bgeo.sc', False, 1)])
        self.assertEqual(files[0]['sha256'], sha(b'points'))

    def finished(self, **change):
        run = os.path.join(self.runs, 'f' * 32)
        folder = os.path.join(run, 'artifacts', 'inspected')
        shutil.rmtree(run, ignore_errors=True)
        os.makedirs(folder)
        self.save(os.path.join(folder, 'assembly.hip'), b'a scene')
        self.save(os.path.join(folder, 'a.bgeo.sc'), b'points')
        report = {'version': 1, 'job': JOB, 'hip_sha256': sha(b'a scene'), 'same_as_job': True, 'parts': [{'id': 'p', 'same_as_job': False}],
                  'variants': [], 'probes': [{'restored': True}],
                  'dependencies': {'files': [{'path': '$HIP/a.bgeo.sc', 'found': True, 'sha256': sha(b'points')}]}}
        report.update(change)
        self.save(os.path.join(run, 'artifacts', inspection.REPORT), json.dumps(report).encode())
        return inspection.finish(run, {'job': JOB, 'hip_sha256': sha(b'a scene')})

    def test_parent_checks_the_report_again(self):
        self.assertIn('note', self.finished())
        for change, message in (({'job': 'd' * 32}, 'malformed'), ({'same_as_job': False}, 'differs from the job: p'),
                                ({'probes': [{'restored': False}]}, 'did not return'),
                                ({'dependencies': {'files': [{'path': '$HIP/a.bgeo.sc', 'found': True, 'sha256': '0'}]}}, 'dependency')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                self.finished(**change)


if __name__ == '__main__':
    unittest.main()
