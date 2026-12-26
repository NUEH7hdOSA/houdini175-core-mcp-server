"""Stage file of a job: what the worker writes, what the reply, the error and the progress messages say."""
import json
import os
import shutil
import tempfile
import time
import unittest

import job_stages
from production_adapter import ProductionServer, failure_text
from worker_boundary import WorkerTimedOut


class StageFileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def test_seconds_run_to_the_next_stage(self):
        for stage, at in (('input_check', 10.), ('assembly', 12.5), ('reopen', 20.)):
            job_stages.mark(self.folder, stage, clock=lambda at=at: at)
        self.assertEqual(job_stages.summary(self.folder, 21.), [
            {'stage': 'input_check', 'seconds': 2.5}, {'stage': 'assembly', 'seconds': 7.5}, {'stage': 'reopen', 'seconds': 1.}])

    def test_only_known_stages_are_read(self):
        self.assertEqual(job_stages.reached(self.folder), [])
        with self.assertRaises(ValueError):
            job_stages.mark(self.folder, 'C:/secret')
        job_stages.mark(self.folder, 'assembly', clock=lambda: 1.)
        with open(os.path.join(self.folder, job_stages.FILE), 'a') as handle:
            handle.write('{"stage": "other", "at": 2}\n[1]\nnot json\n{"stage": "reopen", "at": "x"}\n{"stage": "reop')
        self.assertEqual(job_stages.reached(self.folder), [('assembly', 1.)])

    def test_the_error_names_the_failed_stage(self):
        for failure in (WorkerTimedOut('ab' * 16), RuntimeError('worker')):
            self.assertNotIn('Failed stage', failure_text(failure))
            failure.failed_stage = 'reopen'
            self.assertIn('Failed stage: reopen (', failure_text(failure))

    def test_the_reason_of_the_worker_is_told_without_folders(self):
        from assembly_spec import plain_reason
        failure = RuntimeError('worker')
        failure.job_id = 'abc'
        failure.reason = plain_reason('Node n5 made 4681 points in C:\\Users\\Some One\\runs\\a.hip, HIP/BGEO.')
        text = failure_text(failure)
        self.assertIn('Job ID: abc. Reason: Node n5 made 4681 points in a.hip, HIP/BGEO.', text)
        self.assertNotIn('Some One', text)
        self.assertEqual(plain_reason('no /home/me/x/f.png or D:/a/b.obj'), 'no f.png or b.obj')
        self.assertIsNone(plain_reason(None))

    def test_a_refusal_and_the_job_id_are_two_sentences(self):
        for reason in ('no such bone', 'no such bone.'):
            failure = RuntimeError('worker')
            failure.job_id, failure.hip_refusal = 'abc', reason
            self.assertIn('no such bone. Job ID: abc.', failure_text(failure))

    def test_announce_needs_a_known_stage(self):
        job_stages.announce('final_check')
        with self.assertRaises(ValueError):
            job_stages.announce('other')

    def test_progress_messages_follow_the_worker(self):
        def runner(name, args, **kw):
            with job_stages.watching(self.folder, poll=.005):
                job_stages.mark(self.folder, 'input_check')
                time.sleep(.05)
                job_stages.mark(self.folder, 'assembly')
            job_stages.announce('final_check')
            return {'job_id': 'abc'}
        for token, expected in (('t1', ['input_check', 'assembly', 'final_check']), (7, ['input_check', 'assembly', 'final_check']), (None, []), ([1], []), (True, [])):
            with self.subTest(token=token):
                sent = []
                if os.path.exists(os.path.join(self.folder, job_stages.FILE)):
                    os.remove(os.path.join(self.folder, job_stages.FILE))
                server = ProductionServer(runner)
                server.notify = sent.append
                server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
                server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
                params = {'name': 'list_import_files', 'arguments': {}}
                if token is not None:
                    params['_meta'] = {'progressToken': token}
                self.assertFalse(server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': params})['result']['isError'])
                self.assertEqual([m['params']['message'].split(':')[0] for m in sent], expected)
                self.assertEqual([m['params']['progress'] for m in sent], list(range(1, len(expected) + 1)))
                self.assertTrue(all(m['method'] == 'notifications/progress' and m['params']['progressToken'] == token for m in sent))
                json.dumps(sent)


if __name__ == '__main__':
    unittest.main()
