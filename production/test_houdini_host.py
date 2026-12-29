"""The server starts anywhere; jobs that need Houdini are refused where they cannot run."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import houdini_host
from production_adapter import ProductionServer, startup_instructions, tools
from test_schema import sample

HERE = Path(__file__).resolve().parent


def started(state, runner=None):
    server = ProductionServer(runner or (lambda name, args: {'job_id': 'x'}), host_state=state)
    server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
    server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    return server


def call(server, ident, name, args):
    return server.handle({'jsonrpc': '2.0', 'id': ident, 'method': 'tools/call',
                          'params': {'name': name, 'arguments': args}})['result']


class HostTests(unittest.TestCase):
    def test_states(self):
        with tempfile.TemporaryDirectory() as folder:
            hfs = Path(folder)
            self.assertEqual(houdini_host.host_state('posix', hfs), 'not_windows')
            self.assertEqual(houdini_host.host_state('nt', hfs), 'houdini_missing')
            (hfs / 'bin').mkdir()
            (hfs / 'bin' / 'hython.exe').write_bytes(b'')
            self.assertEqual(houdini_host.host_state('nt', hfs), 'ready')

    def test_every_job_tool_is_named_and_no_other(self):
        started_words = ('_job',)
        names = [tool['name'] for tool in tools()]
        self.assertEqual(set(houdini_host.HOUDINI_TOOLS),
                         {n for n in names if n.endswith(started_words)} | {'inspect_assembly'})

    def test_refused_before_a_job_is_counted(self):
        def runner(name, args):
            raise AssertionError('no job may start')
        server = started('not_windows', runner)
        reply = call(server, 2, 'sop_graph_job', sample())
        self.assertTrue(reply['isError'])
        value = json.loads(reply['content'][0]['text'])
        self.assertEqual((value['error'], value['state'], value['started_houdini']),
                         ('houdini_unavailable', 'not_windows', False))
        self.assertEqual(server.jobs, 0)
        status = json.loads(call(server, 3, 'server_status', {})['content'][0]['text'])
        self.assertFalse(status['houdini']['jobs_can_run'])
        self.assertIn('sop_graph_job', status['houdini']['tools_that_start_houdini'])

    def test_descriptions_change_only_where_houdini_cannot_run(self):
        def listed(state):
            reply = started(state).handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
            return {t['name'] for t in reply['result']['tools'] if t['description'].startswith('NOT AVAILABLE')}
        self.assertEqual(listed('ready'), set())
        self.assertEqual(listed('houdini_missing'), set(houdini_host.HOUDINI_TOOLS))

    def test_start_text_stays_inside_what_clients_keep(self):
        for state in houdini_host.ACTIONS:
            self.assertLessEqual(startup_instructions(True, state).index('Details ('), 2048, state)

    def test_stdio_answers_on_this_computer(self):
        messages = [{'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}},
                    {'jsonrpc': '2.0', 'method': 'notifications/initialized'},
                    {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                     'params': {'name': 'sop_graph_estimate', 'arguments': sample()}}]
        done = subprocess.run([sys.executable, '-B', str(HERE / 'production_adapter.py')], cwd=str(HERE), text=True,
                              input=''.join(json.dumps(m) + '\n' for m in messages), capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        last = json.loads(done.stdout.splitlines()[-1])
        self.assertTrue(json.loads(last['result']['content'][0]['text'])['ok'])

    @unittest.skipIf(os.name == 'nt', 'the refusal of run_job on other systems')
    def test_run_job_refuses_by_itself(self):
        from job_runner import run_job
        with self.assertRaises(houdini_host.HoudiniUnavailable):
            run_job('sop_graph_job', sample())


if __name__ == '__main__':
    unittest.main()
