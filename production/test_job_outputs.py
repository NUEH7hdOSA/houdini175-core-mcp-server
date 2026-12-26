"""job_output: an earlier verified job's BGEO by job ID and SHA-256, checked before any worker."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import file_io
from file_io import check_imports_exist, copy_imports, import_controls
from job_outputs import copy_name, part_record, source_record, worker_source
from schema import validate_sop_request

JOB = 'a' * 32


def request(job=JOB, sha=None, max_points=500, extra=None):
    nodes = [{'id': 'part', 'type': 'job_output', 'params': {'job': job, 'sha256': sha or '0' * 64, 'max_points': max_points}}]
    links = []
    if extra:
        nodes.append(extra)
        links.append({'src': 'part', 'dst': extra['id'], 'input': 0})
    return {'nodes': nodes, 'connections': links, 'output': nodes[-1]['id']}


class JobOutputTests(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.data = b'bgeo bytes'
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.make(JOB)

    def make(self, job, verified=True, reloaded=True, listed=None, points=120):
        art = os.path.join(self.runs, job, 'artifacts')
        os.makedirs(art)
        with open(os.path.join(art, 'geometry.bgeo.sc'), 'wb') as f:
            f.write(self.data)
        with open(os.path.join(self.runs, job, 'PROCESS.json'), 'w') as f:
            json.dump({'sop_readback_verified': verified}, f)
        with open(os.path.join(art, 'RESULT.json'), 'w') as f:
            json.dump({'own_bgeo_reloaded': reloaded, 'points': points, 'primitives': 40,
                       'files': {'geometry.bgeo.sc': {'sha256': listed or self.sha}}}, f)

    def test_validates_and_reads_the_copy_through_a_file_sop(self):
        graph, _ = validate_sop_request(request(sha=self.sha))
        self.assertEqual(graph['imports'], [copy_name(JOB)])
        self.assertEqual(graph['projected_points'], 500)
        self.assertEqual(import_controls(graph['nodes'][0]),
                         [('filemode', 'menu', 'read'), ('file', 'text', '$HIP/imports/job_%s.bgeo.sc' % JOB)])

    def test_bad_ids_are_located(self):
        with self.assertRaises(ValueError) as caught:
            validate_sop_request(request(job='XYZ'))
        self.assertEqual(caught.exception.path, 'nodes[0].params.job')

    def test_verified_source_is_accepted_with_its_counts(self):
        record = source_record(self.runs, JOB, self.sha)
        self.assertEqual((record['points'], record['primitives']), (120, 40))
        graph, _ = validate_sop_request(request(sha=self.sha))
        check_imports_exist(graph, self.runs)

    def test_each_failed_check_is_refused_before_a_worker(self):
        cases = [('b' * 32, dict(verified=False), 'not verified'),
                 ('c' * 32, dict(reloaded=False), 'did not reopen'),
                 ('d' * 32, dict(listed='1' * 64), 'different SHA-256')]
        for job, change, message in cases:
            self.make(job, **change)
            with self.subTest(job=job), self.assertRaisesRegex(ValueError, message):
                source_record(self.runs, job, self.sha)
        with self.assertRaisesRegex(ValueError, 'no job'):
            source_record(self.runs, 'e' * 32, self.sha)
        with open(os.path.join(self.runs, JOB, 'artifacts', 'geometry.bgeo.sc'), 'ab') as f:
            f.write(b'!')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            source_record(self.runs, JOB, self.sha)

    def test_points_over_max_points_are_refused(self):
        graph, _ = validate_sop_request(request(sha=self.sha, max_points=100))
        with self.assertRaisesRegex(ValueError, '120 points, more than its max_points 100'):
            check_imports_exist(graph, self.runs)

    def test_worker_copy_checks_the_hash_and_needs_no_import_folder(self):
        here = os.path.join(self.runs, 'f' * 32, 'artifacts')
        os.makedirs(here)
        graph, _ = validate_sop_request(request(sha=self.sha))

        class Hou(object):
            def hscript(self, command):
                self.command = command
        os.environ.pop(file_io.IMPORT_DIR_ENV, None)
        copied = copy_imports(Hou(), graph, here)
        self.assertEqual(copied, [{'file': copy_name(JOB), 'bytes': len(self.data), 'sha256': self.sha}])
        other = os.path.join(self.runs, '9' * 32, 'artifacts')
        os.makedirs(other)
        graph, _ = validate_sop_request(request(sha='1' * 64))
        with self.assertRaisesRegex(ValueError, 'requested SHA-256'):
            copy_imports(Hou(), graph, other)

    def test_import_folder_names_cannot_pose_as_job_copies(self):
        bad = {'nodes': [{'id': 'f', 'type': 'file_import', 'params': {'file': 'job_x.bgeo.sc'}}], 'connections': [], 'output': 'f'}
        with self.assertRaisesRegex(ValueError, 'kept for job_output'):
            validate_sop_request(bad)

    def assembly(self, verified=True):
        art = os.path.join(self.runs, 'b' * 32, 'artifacts')
        os.makedirs(os.path.join(art, 'parts'))
        with open(os.path.join(art, 'parts', 'head.bgeo.sc'), 'wb') as f:
            f.write(self.data)
        with open(os.path.join(self.runs, 'b' * 32, 'PROCESS.json'), 'w') as f:
            json.dump({'assembly_verified': verified}, f)
        with open(os.path.join(art, 'ASSEMBLY.json'), 'w') as f:
            json.dump({'parts': [{'id': 'head', 'points': 90, 'copy': {'sha256': '1' * 64, 'converted': {'sha256': self.sha}}}]}, f)

    def test_a_part_of_an_assembly(self):
        self.assembly()
        sent = request(job='b' * 32, sha=self.sha)
        sent['nodes'][0]['params']['part'] = 'head'
        graph, _ = validate_sop_request(sent)
        self.assertEqual(graph['imports'], ['job_%s_head.bgeo.sc' % ('b' * 32)])
        check_imports_exist(graph, self.runs)
        self.assertEqual(worker_source(os.path.join(self.runs, 'c' * 32, 'artifacts'), 'b' * 32, self.sha, 'head'),
                         part_record(self.runs, 'b' * 32, self.sha, 'head')['path'])
        for job, sha, part in (('b' * 32, '1' * 64, 'head'), ('b' * 32, self.sha, 'hat'), (JOB, self.sha, 'head'), ('b' * 32, self.sha, '../x')):
            with self.assertRaises(ValueError):
                part_record(self.runs, job, sha, part)
        with open(os.path.join(self.runs, 'b' * 32, 'artifacts', 'parts', 'head.bgeo.sc'), 'ab') as f:
            f.write(b'x')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            part_record(self.runs, 'b' * 32, self.sha, 'head')

    def test_a_part_cut_by_names_counts_its_whole_file(self):
        self.assembly()
        listed = os.path.join(self.runs, 'b' * 32, 'artifacts', 'ASSEMBLY.json')
        with open(listed) as f:
            report = json.load(f)
        report['parts'][0]['file_points'] = 39667
        with open(listed, 'w') as f:
            json.dump(report, f)
        sent = request(job='b' * 32, sha=self.sha)
        sent['nodes'][0]['params'].update(part='head', max_points=20000)
        with self.assertRaisesRegex(ValueError, '39667 points.*keep_names'):
            check_imports_exist(validate_sop_request(sent)[0], self.runs)

    def test_an_unverified_assembly_has_no_parts(self):
        self.assembly(verified=False)
        with self.assertRaisesRegex(ValueError, 'not a verified assembly_job'):
            part_record(self.runs, 'b' * 32, self.sha, 'head')


if __name__ == '__main__':
    unittest.main()
