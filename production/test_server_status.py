"""server_status, job_result and list-tool diagnostics; no Houdini, no worker."""
import json
import os
import tempfile
import unittest
from unittest import mock

import server_status
from production_adapter import ProductionServer, serve
from server_status import LibraryUnavailable, library_status, request_sha256
from test_schema import sample


class LibraryStateTests(unittest.TestCase):
    def test_states_tell_setup_permission_and_scan_apart(self):
        env = 'BOUNDED_MCP_IMPORT_DIR'
        self.assertEqual(library_status('import', {})['state'], 'directory_unset')
        self.assertEqual(library_status('import', {env: 'relative/folder'})['state'], 'not_absolute')
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(library_status('import', {env: folder})['state'], 'ready')
            self.assertTrue(library_status('import', {env: folder})['readable'])
            self.assertEqual(library_status('import', {env: os.path.join(folder, 'gone')})['state'], 'not_found')
            path = os.path.join(folder, 'file.bgeo')
            open(path, 'wb').close()
            self.assertEqual(library_status('import', {env: path})['state'], 'not_a_directory')
            with mock.patch('os.listdir', side_effect=PermissionError()):
                self.assertEqual(library_status('import', {env: folder})['state'], 'access_denied')
            with mock.patch('os.listdir', side_effect=OSError()):
                self.assertEqual(library_status('import', {env: folder})['state'], 'scan_failed')

    def test_status_never_shows_the_path(self):
        with tempfile.TemporaryDirectory() as folder:
            text = json.dumps(library_status('hip', {'BOUNDED_MCP_HIP_DIR': folder}))
            self.assertNotIn(folder, text)
            self.assertNotIn(os.path.basename(folder), text)


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.fail_with = None

        def runner(name, args, **kw):
            self.calls.append(name)
            if self.fail_with is not None:
                raise self.fail_with
            return {'new_files': True, 'job_id': 'abc'}
        self.server = ProductionServer(runner)
        self.next_id = 0
        self.send('initialize', {'protocolVersion': '2025-03-26'})
        self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def send(self, method, params=None):
        self.next_id += 1
        message = {'jsonrpc': '2.0', 'id': self.next_id, 'method': method}
        if params is not None:
            message['params'] = params
        return self.server.handle(message)

    def call(self, name, args):
        return self.send('tools/call', {'name': name, 'arguments': args})['result']

    def test_initialize_lists_library_states(self):
        self.next_id += 1
        server = ProductionServer(lambda *a, **k: {})
        with mock.patch.dict(os.environ, {}, clear=True):
            reply = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        self.assertIn('directory_unset: import, hip, hda, export', reply['result']['instructions'])

    def test_an_export_folder_that_is_not_set_stops_no_job(self):
        action = library_status('export', {})['action']
        self.assertIn('work without this folder', action)
        self.assertIn('BOUNDED_MCP_EXPORT_DIR', action)
        self.assertNotIn('work without', library_status('import', {})['action'])

    def test_list_failure_gives_a_code_and_action_without_using_the_budget(self):
        self.fail_with = LibraryUnavailable('import', 'access_denied', server_status.ACTIONS['access_denied'])
        result = self.call('list_import_files', {})
        self.assertTrue(result['isError'])
        body = json.loads(result['content'][0]['text'])
        self.assertEqual((body['error'], body['library'], body['started_houdini']), ('access_denied', 'import', False))
        self.fail_with = OSError('disk gone')
        body = json.loads(self.call('list_hip_files', {})['content'][0]['text'])
        self.assertEqual((body['error'], body['library']), ('scan_failed', 'hip'))
        self.assertEqual(self.server.jobs, 0)

    def test_list_tools_do_not_count_and_budget_has_its_own_code(self):
        self.fail_with = None
        for _ in range(8):
            self.assertFalse(self.call('list_import_files', {})['isError'])
        for _ in range(self.server.job_budget):
            self.assertFalse(self.call('sop_graph_job', sample())['isError'])
        result = self.call('sop_graph_job', sample())
        self.assertEqual(json.loads(result['content'][0]['text'])['error'], 'job_budget_exhausted')

    def test_results_carry_their_hash_and_can_be_looked_up(self):
        args = sample()
        value = json.loads(self.call('sop_graph_job', args)['content'][0]['text'])
        digest = request_sha256('sop_graph_job', args)
        self.assertEqual(value['request_sha256'], digest)
        self.assertEqual(value['server_instance'], self.server.book.instance)
        found = json.loads(self.call('job_result', {'request_sha256': digest})['content'][0]['text'])
        self.assertEqual(found['status'], 'succeeded')
        self.assertEqual(json.loads(found['result']['content'][0]['text'])['job_id'], 'abc')
        missing = json.loads(self.call('job_result', {'request_sha256': '0' * 64})['content'][0]['text'])
        self.assertEqual(missing['status'], 'unknown')
        self.assertEqual(self.calls, ['sop_graph_job'])
        bad = self.send('tools/call', {'name': 'job_result', 'arguments': {'request_sha256': 'XYZ'}})
        self.assertEqual(bad['error']['code'], -32602)

    def test_failed_job_text_names_its_hash(self):
        self.fail_with = RuntimeError('worker died')
        result = self.call('sop_graph_job', sample())
        self.assertIn('Request SHA-256: ' + request_sha256('sop_graph_job', sample()), result['content'][0]['text'])
        status = json.loads(self.call('server_status', {})['content'][0]['text'])
        self.assertEqual(status['last_job']['status'], 'failed')

    def test_hash_ignores_key_order(self):
        self.assertEqual(request_sha256('t', {'a': 1, 'b': [1, 2]}), request_sha256('t', {'b': [1, 2], 'a': 1}))

    def test_status_reports_uptime_idle_limit_and_budget(self):
        status = json.loads(self.call('server_status', {})['content'][0]['text'])
        for key in ('server_instance', 'process_id', 'started_at', 'uptime_seconds', 'idle_timeout_seconds', 'jobs', 'libraries'):
            self.assertIn(key, status)
        self.assertIsNone(status['idle_timeout_seconds'])
        self.assertEqual(status['jobs']['used'], 0)
        self.assertEqual(set(status['libraries']), {'import', 'hip', 'hda', 'export', 'labs'})
        self.assertEqual(self.calls, [])

    def test_serve_records_the_idle_limit(self):
        import queue
        incoming = queue.Queue()
        incoming.put(b'')
        serve(self.server, incoming, lambda value: None, idle_timeout=600)
        self.assertEqual(self.server.book.idle_timeout, 600)


if __name__ == '__main__':
    unittest.main()
