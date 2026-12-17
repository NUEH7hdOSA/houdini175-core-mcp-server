"""session_library: a session-only switch to a folder the user listed at start, approved by the user (no Houdini)."""
import json
import os
import tempfile
import unittest
from unittest import mock

from production_adapter import ProductionServer
from session_library import SessionLibraries, parse_choices


def accept(method, params):
    accept.seen.append(params)
    return {'result': {'action': 'accept', 'content': {'approve': True}}}


class ParseTests(unittest.TestCase):
    def test_only_named_absolute_entries_are_kept(self):
        root = os.path.abspath(os.sep)
        found, skipped = parse_choices('a=%s|bad name=%s|b=relative|a=%s| |c%s' % (root, root, root, root))
        self.assertEqual(found, {'a': root})
        self.assertEqual(skipped, 4)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.folders = [tempfile.mkdtemp(), tempfile.mkdtemp()]
        for index, folder in enumerate(self.folders):
            with open(os.path.join(folder, 'part%d.bgeo' % index), 'wb') as handle:
                handle.write(b'x' * (index + 1))
        self.env = {'BOUNDED_MCP_IMPORT_DIR_CHOICES': 'first=%s|second=%s|gone=%s' % (
            self.folders[0], self.folders[1], os.path.join(self.folders[0], 'missing'))}
        self.patch = mock.patch.dict(os.environ, self.env, clear=True)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.server = ProductionServer(lambda *a, **k: {})
        self.next_id = 0
        self.send('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {'elicitation': {}}})
        self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        accept.seen = []
        self.server.ask = accept

    def send(self, method, params=None):
        self.next_id += 1
        message = {'jsonrpc': '2.0', 'id': self.next_id, 'method': method}
        if params is not None:
            message['params'] = params
        return self.server.handle(message)

    def call(self, name, args):
        reply = self.send('tools/call', {'name': name, 'arguments': args})
        return reply['result'] if 'result' in reply else reply

    def body(self, name, args):
        return json.loads(self.call(name, args)['content'][0]['text'])

    def listed(self):
        from file_io import import_files
        from file_io import import_dir
        return sorted(name for name, _ in import_files(import_dir()))

    def test_status_and_list_follow_the_choice_and_never_show_paths(self):
        status = self.body('server_status', {})['libraries']['import']
        self.assertEqual((status['state'], status['source'], status['choices']),
                         ('directory_unset', 'start_setting', ['first', 'gone', 'second']))
        reply = self.body('session_library', {'library': 'import', 'choice': 'second'})
        self.assertEqual((reply['outcome'], reply['approval'], reply['state']), ('selected', 'approved_by_user', 'ready'))
        self.assertIn(self.folders[1], accept.seen[0]['message'])  # the user sees the path in the prompt
        self.assertNotIn(self.folders[1], json.dumps(reply))
        status = self.body('server_status', {})['libraries']['import']
        self.assertEqual((status['state'], status['source'], status['session_choice']), ('ready', 'session_choice', 'second'))
        self.assertNotIn(self.folders[1], json.dumps(status))
        self.assertEqual(self.listed(), ['part1.bgeo'])
        self.body('session_library', {'library': 'import', 'choice': 'first'})
        self.assertEqual(self.listed(), ['part0.bgeo'])
        self.assertEqual(self.server.jobs, 0)

    def test_null_restores_the_start_setting(self):
        self.body('session_library', {'library': 'import', 'choice': 'first'})
        reply = self.body('session_library', {'library': 'import', 'choice': None})
        self.assertEqual((reply['outcome'], reply['state']), ('start_setting_restored', 'directory_unset'))
        self.assertNotIn('BOUNDED_MCP_IMPORT_DIR', os.environ)

    def test_unknown_unready_declined_and_promptless_choices_change_nothing(self):
        result = self.call('session_library', {'library': 'import', 'choice': 'other'})
        self.assertTrue(result['isError'])
        self.assertEqual(json.loads(result['content'][0]['text'])['error'], 'unknown_choice')
        self.assertEqual(json.loads(self.call('session_library', {'library': 'import', 'choice': 'gone'})['content'][0]['text'])['error'], 'not_found')
        self.server.ask = lambda m, p: {'result': {'action': 'decline'}}
        self.assertEqual(json.loads(self.call('session_library', {'library': 'import', 'choice': 'first'})['content'][0]['text'])['error'], 'declined')
        self.server.client_elicitation = False
        self.assertEqual(json.loads(self.call('session_library', {'library': 'import', 'choice': 'first'})['content'][0]['text'])['error'], 'no_approval_prompt')
        self.assertNotIn('BOUNDED_MCP_IMPORT_DIR', os.environ)
        bad = self.call('session_library', {'library': 'labs', 'choice': 'first'})
        self.assertEqual(bad['error']['code'], -32602)

    def test_auto_approve_needs_no_prompt(self):
        os.environ['BOUNDED_MCP_LIBRARY_AUTO_APPROVE'] = '1'
        server = SessionLibraries()
        reply = server.select({'library': 'import', 'choice': 'first'}, False, None)
        self.assertEqual(reply['approval'], 'auto_approved_by_server_setting')

    def test_a_new_server_process_starts_from_its_own_settings(self):
        # The choice lives in the process environment, which a restarted server process reads afresh.
        self.body('session_library', {'library': 'import', 'choice': 'first'})
        with mock.patch.dict(os.environ, self.env, clear=True):
            fresh = ProductionServer(lambda *a, **k: {})
            self.assertEqual(fresh.session_libraries.describe('import')['source'], 'start_setting')
            self.assertNotIn('BOUNDED_MCP_IMPORT_DIR', os.environ)


if __name__ == '__main__':
    unittest.main()
