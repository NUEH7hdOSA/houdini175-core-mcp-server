import json
import queue
import time
import unittest
from unittest import mock

import production_adapter
from production_adapter import ProductionServer, make_ask
from schema import validate_graph, validate_sop_request
from vex_approval import AUTO_APPROVE_ENV, VexNotApproved, approve_vex
from vex_policy import approval_message, check_vex, vex_digest

CODE = 'float h = @P.y;\n@P.y += 0.1 * sin(h);  // lift\n'


def graph(code=CODE, kind='vex_wrangle', **params):
    nodes = [{'id': 'b', 'type': 'box', 'params': {}}]
    links = []
    if kind == 'vex_wrangle2':
        nodes.append({'id': 's', 'type': 'sphere', 'params': {}})
        links.append({'src': 's', 'dst': 'w', 'input': 1})
    nodes.append({'id': 'w', 'type': kind, 'params': dict(params, code=code)})
    links.append({'src': 'b', 'dst': 'w', 'input': 0})
    return {'nodes': nodes, 'connections': links, 'output': 'w'}


class VexPolicyTests(unittest.TestCase):
    def test_plain_vex_is_accepted(self):
        for code in (CODE, '#include <math.h>\n@Cd = set(1, 0, 0);', 'i@id = @ptnum; s@name = "piece";',
                     '#define K 2\nif (@P.y > 0) removepoint(0, @ptnum);', 'addpoint(0, {0, 1, 0});'):
            with self.subTest(code=code):
                self.assertEqual(check_vex(code), code)

    def test_escape_routes_are_refused(self):
        for code in ('@P.y += `1+1`;', 's@p = "$HIP";', '#include "my.h"', '#include <../../x.h>', '#pragma opname x',
                     'pcwrite("x", "P", @P);', 's@f = "C:/secret.txt";', 'vector c = point("op:/obj/x", "P", 0);',
                     's@f = "a\\\\b";', '', 'x' * 4001, '@P.y += 1; \x00', 'float caf\xe9 = 1;'):
            with self.subTest(code=code[:30]), self.assertRaises(ValueError):
                check_vex(code)

    def test_comments_and_strings_do_not_hide_or_fake_matches(self):
        self.assertTrue(check_vex('// pcwrite is not called here\n@P.y += 1;'))
        self.assertTrue(check_vex('s@note = "pcwrite";'))
        with self.assertRaises(ValueError):
            check_vex('/* x */ pcwrite("pts", "P", @P);')

    def test_graph_limits_and_budget(self):
        validated = validate_graph(graph(run_over='primitive', max_points=12))
        self.assertEqual(validated['projected_points'], 12)
        self.assertEqual(validated['nodes'][-1]['params']['run_over'], 'primitive')
        self.assertTrue(validate_graph(graph(kind='vex_wrangle2')))
        many = graph()
        for n in range(4):
            many['nodes'].append({'id': 'w%d' % n, 'type': 'vex_wrangle', 'params': {'code': CODE}})
            many['connections'].append({'src': many['output'], 'dst': 'w%d' % n, 'input': 0})
            many['output'] = 'w%d' % n
        with self.assertRaisesRegex(ValueError, 'At most 4 VEX nodes'):
            validate_graph(many)
        with self.assertRaises(ValueError):
            validate_graph(graph(max_points=20001))

    def test_message_shows_the_code_and_the_digest(self):
        validated = validate_graph(graph())
        message = approval_message(validated)
        self.assertIn(CODE, message)
        self.assertIn(vex_digest(validated), message)
        self.assertNotEqual(vex_digest(validated), vex_digest(validate_graph(graph(code=CODE + ' '))))


def accept(method, params):
    return {'jsonrpc': '2.0', 'id': 'x', 'result': {'action': 'accept', 'content': {'approve': True}}}


class ApprovalTests(unittest.TestCase):
    def setUp(self):
        self.graph = validate_graph(graph())

    def test_user_acceptance_is_required(self):
        self.assertEqual(approve_vex(self.graph, False, True, accept)['mode'], 'approved_by_user')
        for reply in (None, {'result': {'action': 'decline'}}, {'result': {'action': 'cancel'}},
                      {'result': {'action': 'accept', 'content': {'approve': False}}},
                      {'result': {'action': 'accept', 'content': {'approve': 'yes'}}}, {'error': {'code': -1}}):
            with self.subTest(reply=reply), self.assertRaises(VexNotApproved):
                approve_vex(self.graph, False, True, lambda method, params: reply)

    def test_no_prompt_support_refuses_unless_auto(self):
        with self.assertRaisesRegex(VexNotApproved, AUTO_APPROVE_ENV):
            approve_vex(self.graph, False, False, accept)
        self.assertEqual(approve_vex(self.graph, True, False, None)['mode'], 'auto_approved_by_server_setting')

    def test_jobs_without_vex_need_no_approval(self):
        self.assertIsNone(approve_vex(validate_graph({'nodes': [{'id': 'b', 'type': 'box', 'params': {}}],
                                                       'connections': [], 'output': 'b'}), False, False, None))


class ServerApprovalTests(unittest.TestCase):
    def server(self, capabilities, version='2025-06-18', auto=False):
        self.calls = []
        def runner(name, args):
            self.calls.append(args)
            return {'points': 8}
        with mock.patch.dict('os.environ', {AUTO_APPROVE_ENV: '1'} if auto else {}, clear=False):
            if not auto:
                import os
                os.environ.pop(AUTO_APPROVE_ENV, None)
            server = ProductionServer(runner)
        init = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                              'params': {'protocolVersion': version, 'capabilities': capabilities}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        return server, init

    def call(self, server):
        return server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                              'params': {'name': 'sop_graph_job', 'arguments': dict(graph(), delivery='hip_bgeo')}})

    def test_prompted_user_approves_then_the_job_runs(self):
        server, init = self.server({'elicitation': {}})
        self.assertEqual(init['result']['protocolVersion'], '2025-06-18')
        asked = []
        server.ask = lambda method, params: asked.append((method, params)) or accept(method, params)
        result = self.call(server)['result']
        self.assertFalse(result['isError'])
        self.assertEqual(asked[0][0], 'elicitation/create')
        self.assertIn(CODE, asked[0][1]['message'])
        self.assertEqual(json.loads(result['content'][0]['text'])['vex_approval']['mode'], 'approved_by_user')
        self.assertEqual(len(self.calls), 1)

    def test_declined_or_unsupported_prompt_never_starts_a_worker(self):
        server, _ = self.server({'elicitation': {}})
        server.ask = lambda method, params: {'result': {'action': 'decline'}}
        self.assertTrue(self.call(server)['result']['isError'])
        old, _ = self.server({}, version='2025-03-26')
        old.ask = accept
        self.assertTrue(self.call(old)['result']['isError'])
        self.assertEqual(self.calls, [])
        self.assertEqual(old.jobs, 0)

    def test_auto_approval_comes_only_from_the_server_environment(self):
        server, _ = self.server({}, auto=True)
        server.ask = None
        result = self.call(server)['result']
        self.assertEqual(json.loads(result['content'][0]['text'])['vex_approval']['mode'],
                         'auto_approved_by_server_setting')


class AskTests(unittest.TestCase):
    def test_waits_for_the_matching_reply_and_turns_away_other_requests(self):
        incoming, sent = queue.Queue(), []
        for message in ({'jsonrpc': '2.0', 'id': 9, 'method': 'tools/list'},
                        {'jsonrpc': '2.0', 'id': 'other', 'result': {}},
                        {'jsonrpc': '2.0', 'id': 'bounded-mcp-approval-1', 'result': {'action': 'accept'}}):
            incoming.put(json.dumps(message).encode())
        ask = make_ask(incoming, [time.monotonic() + 5], sent.append)
        reply = ask('elicitation/create', {'message': 'm'})
        self.assertEqual(reply['result'], {'action': 'accept'})
        self.assertEqual(sent[0]['method'], 'elicitation/create')
        self.assertEqual(sent[1], {'jsonrpc': '2.0', 'id': 9, 'error': {'code': -32000,
                                                                     'message': 'Waiting for the user to approve VEX'}})

    def test_cancel_or_deadline_gives_no_reply(self):
        incoming = queue.Queue()
        incoming.put(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {}}).encode())
        self.assertIsNone(make_ask(incoming, [time.monotonic() + 5], lambda v: None)('elicitation/create', {}))
        self.assertIsNone(make_ask(queue.Queue(), [time.monotonic() + .2], lambda v: None)('elicitation/create', {}))


class WorkerErrorTests(unittest.TestCase):
    def test_only_the_workers_own_vex_line_is_surfaced(self):
        from vex_approval import worker_vex_error
        tail = 'Traceback (most recent call last):\n  File "x"\nValueError: VEX node w made 408 points (declared max_points 100)\n'
        self.assertEqual(worker_vex_error(tail), 'VEX node w made 408 points (declared max_points 100)')
        for other in ('ValueError: Volume too fine', 'ValueError: VEX node W x', '', None, 'VEX node w x'):
            self.assertIsNone(worker_vex_error(other))

    def test_failure_text_names_the_vex_problem(self):
        failure = RuntimeError('Native delivery failed')
        failure.job_id, failure.vex_error = 'abc', 'VEX node w failed to cook: Syntax error'
        self.assertIn('Syntax error', production_adapter.failure_text(failure))


if __name__ == '__main__':
    unittest.main()
