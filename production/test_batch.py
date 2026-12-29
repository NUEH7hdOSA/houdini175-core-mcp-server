"""run_batch, save_as and located refusals (no Houdini)."""
import json
import os
import shutil
import tempfile
import unittest

import batch
from production_adapter import tools
from recipes import EXAMPLES
from request_book import RequestBook
from request_check import problems
from test_recipes import call
from test_tool_calls import JOB, REPORT, SHA, server, text

SCHEMAS = dict((t['name'], t['inputSchema']) for t in tools())


class BatchTests(unittest.TestCase):
    def test_a_step_uses_the_ids_of_the_earlier_ones(self):
        seen = []
        s = server(lambda name, args, **k: seen.append(args) or json.loads(json.dumps(REPORT)))
        value = text(call(s, 'run_batch', {'steps': [
            {'tool': 'sop_graph_estimate', 'arguments': {'base': 'lod'}},
            {'tool': 'sop_graph_job', 'arguments': {'base': '$1'}},
            {'tool': 'sop_graph_estimate', 'arguments': {'nodes': [{'id': 'a', 'type': 'job_output', 'params': {'job': '$2'}}], 'connections': [], 'output': 'a'}}]}))
        self.assertTrue(value['ok'], value)
        self.assertEqual([r['id'] for r in value['steps']], ['r1', 'r2', 'r3'])
        self.assertEqual(seen, [EXAMPLES['lod']['request']])
        node = s.requests.load('r3')['arguments']['nodes'][0]['params']
        self.assertEqual((node['job'], node['sha256']), (JOB, SHA))

    def test_a_failed_step_ends_it_unless_told_otherwise(self):
        steps = [{'tool': 'sop_graph_estimate', 'arguments': {'base': 'nope'}}, {'tool': 'sop_graph_estimate', 'arguments': {'base': 'lod'}}]
        value = text(call(server(), 'run_batch', {'steps': steps}))
        self.assertEqual((value['ok'], len(value['steps']), value['not_run']), (False, 1, 1))
        value = text(call(server(), 'run_batch', {'steps': steps, 'keep_going': True}))
        self.assertEqual((value['ok'], [r['ok'] for r in value['steps']]), (False, [False, True]))

    def test_patches_try_several_changes_of_one_base(self):
        s = server()
        call(s, 'sop_graph_estimate', {'base': 'cloth_drape'})
        value = text(call(s, 'run_batch', {'tool': 'sop_graph_estimate', 'base': 'r1', 'patches': [{'even.max_points': 1500}, {'even.max_points': 1800}]}))
        self.assertEqual([r['id'] for r in value['steps']], ['r2', 'r3'])
        self.assertNotEqual(value['steps'][0]['points'], value['steps'][1]['points'])

    def test_the_job_budget_counts_every_job(self):
        s = server()
        s.job_budget = 2
        value = text(call(s, 'run_batch', {'tool': 'sop_graph_job', 'base': 'lod', 'patches': [{}, {}, {}]}))
        self.assertEqual([r['ok'] for r in value['steps']], [True, True, False])
        self.assertEqual(value['steps'][2]['error'], 'job_budget_exhausted')

    def test_no_step_starts_after_the_limit(self):
        now = iter([0, 100, 250])
        value = batch.run({'steps': [{'tool': 'x', 'arguments': {}}] * 3}, ['x'],
                          lambda tool, args: {'result': {'content': [{'text': '{"ok":true}'}]}}, lambda: next(now))
        self.assertEqual((len(value['steps']), value['not_run'], value['ok']), (2, 1, False))

    def test_requests_that_make_no_sense_are_refused(self):
        s = server()
        for args in ({}, {'steps': []}, {'steps': [{'tool': 'run_batch', 'arguments': {}}]}, {'steps': [{'tool': 'x', 'arguments': {}}]},
                     {'patches': [{}]}, {'steps': [{'tool': 'sop_graph_job'}]}, {'steps': [{'tool': 'server_status', 'arguments': {}}], 'patches': [{}]}):
            self.assertEqual(call(s, 'run_batch', args)['error']['code'], -32602, args)
        value = text(call(s, 'run_batch', {'steps': [{'tool': 'sop_graph_job', 'arguments': {'base': '$1'}}]}))
        self.assertIn('no id yet', value['steps'][0]['error'])


class NamedTests(unittest.TestCase):
    def test_a_request_kept_under_a_name_is_a_base(self):
        s = server()
        call(s, 'sop_graph_estimate', {'base': 'lod', 'save_as': 'my_lod'})
        self.assertTrue(text(call(s, 'sop_graph_estimate', {'base': 'my_lod'}))['ok'])
        self.assertEqual(text(call(s, 'job_result', {}))['saved_as'], ['my_lod'])

    def test_only_what_works_is_kept_and_examples_stay(self):
        s = server()
        call(s, 'sop_graph_estimate', {'base': 'lod', 'patch': {'output': 'nope'}, 'save_as': 'bad_one'})
        self.assertEqual(s.requests.names(), [])
        for name in ('lod', 'r12', '../x', 'A', 5):
            self.assertIn('error', call(s, 'sop_graph_estimate', {'base': 'lod', 'save_as': name}), name)

    def test_names_outlive_the_server(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        RequestBook(os.path.join(folder, 'requests')).save_named('my_lod', {'tool': 'x'})
        self.assertEqual(RequestBook(os.path.join(folder, 'requests')).named('my_lod'), {'tool': 'x'})


class RefusalTests(unittest.TestCase):
    def test_a_wrong_texture_parameter_is_named_with_the_right_ones(self):
        request = {'nodes': [{'id': 'a', 'type': 'box', 'params': {}}], 'connections': [], 'output': 'a',
                   'textures': {'nodes': [{'id': 'n', 'type': 'cop_blur', 'params': {'sise': 3}}], 'connections': [], 'outputs': ['n']}}
        error = call(server(), 'sop_graph_estimate', request)['error']
        self.assertEqual(error['data']['path'], 'textures.nodes[0].params.sise')
        self.assertIn('did you mean size', error['message'])

    def test_every_wrong_place_comes_back_at_once(self):
        request = {'nodes': [{'id': 'a', 'type': 'box', 'params': {'size': [1, 2]}}, {'id': 'b', 'type': 'sphere', 'params': {'radius': 99}}],
                   'connections': [], 'output': 'a'}
        data = call(server(), 'sop_graph_estimate', request)['error']['data']
        self.assertEqual(data['path'], 'nodes[0].params.size')
        self.assertEqual(len(data['also']), 1)
        self.assertIn('nodes[1].params.radius', data['also'][0])

    def test_valid_requests_have_no_problems(self):
        for name, example in EXAMPLES.items():
            self.assertEqual(problems(example['request'], SCHEMAS['sop_graph_job']), [], name)

    def test_an_unknown_node_type_gets_a_near_one(self):
        found = problems({'nodes': [{'id': 'a', 'type': 'spere', 'params': {}}], 'connections': [], 'output': 'a'}, SCHEMAS['sop_graph_job'])
        self.assertEqual(found[0][0], 'nodes[0].type')
        self.assertIn('sphere', found[0][1])


if __name__ == '__main__':
    unittest.main()
