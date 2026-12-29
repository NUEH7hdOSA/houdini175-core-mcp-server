"""run_batch, save_as and located refusals (no Houdini)."""
import json
import os
import shutil
import tempfile
import unittest

import batch
from input_errors import InputError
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
                          lambda tool, args: {'result': {'content': [{'text': '{"ok":true}'}]}}, clock=lambda: next(now))
        self.assertEqual((len(value['steps']), value['not_run'], value['ok']), (2, 1, False))

    def test_requests_that_make_no_sense_are_refused(self):
        s = server()
        for args in ({}, {'steps': []}, {'steps': [{'tool': 'run_batch', 'arguments': {}}]}, {'steps': [{'tool': 'x', 'arguments': {}}]},
                     {'patches': [{}]}, {'steps': [{'tool': 'sop_graph_job'}]}, {'steps': [{'tool': 'server_status', 'arguments': {}}], 'patches': [{}]}):
            self.assertEqual(call(s, 'run_batch', args)['error']['code'], -32602, args)
        value = text(call(s, 'run_batch', {'steps': [{'tool': 'sop_graph_job', 'arguments': {'base': '$1'}}]}))
        self.assertIn('no id yet', value['steps'][0]['error'])


class Asked:
    """Stands in for the tools: the 'make' tool keeps its size, 'look' measures it against 5."""
    def __init__(self, broken=()):
        self.kept, self.calls, self.broken = {}, [], broken

    def load(self, ident):
        if ident not in self.kept:
            raise InputError('base', 'no kept request')
        return self.kept[ident]

    def keep(self, tool, reply):
        ident = 'r%d' % (len(self.kept) + 1)
        self.kept[ident] = {'tool': tool, 'state': 'ok', 'reply': reply}
        return {'result': {'content': [{'text': json.dumps({'id': ident, 'ok': True})}]}}

    def call(self, tool, args):
        self.calls.append(tool)
        if tool == 'look':
            return self.keep(tool, {'overlap': {'mean': 1 - abs(self.kept[args['of']]['reply']['size'] - 5) / 10}, 'word': 'x'})
        size = args.get('patch', {}).get('size', 1)
        if size in self.broken:
            return {'error': {'message': self.broken[size]}}
        return self.keep(tool, {'size': size})

    def run(self, clock=lambda: 0, **args):
        args = dict({'tool': 'make', 'base': 'r1', 'best': {'path': 'overlap.mean', 'want': 'max'},
                     'then': [{'tool': 'look', 'arguments': {'of': '$1'}}]}, **args)
        return batch.run(args, ['make', 'look', 'make_job'], self.call, self.load, clock)


class BestTests(unittest.TestCase):
    def test_only_the_best_is_described(self):
        asked = Asked()
        asked.keep('make', {'size': 2})
        value = asked.run(patches=[{'size': 3}, {'size': 6}, {'size': 9}])
        self.assertEqual(value['base_value'], .7)
        best = value['best']
        self.assertEqual((best['n'], best['patch'], best['value'], best['delta'], best['beats_base']), (2, {'size': 6}, .9, .2, True))
        self.assertEqual([r['id'] for r in best['replies']], ['r5', 'r6'])
        self.assertEqual(value['others'], [{'n': 1, 'id': 'r3', 'value': .8}, {'n': 3, 'id': 'r7', 'value': .6}])
        self.assertNotIn('not_run', value)

    def test_a_best_that_is_worse_than_the_base_says_so(self):
        asked = Asked()
        asked.keep('make', {'size': 5})
        best = asked.run(patches=[{'size': 3}, {'size': 9}])['best']
        self.assertEqual((best['delta'], best['beats_base']), (-.2, False))

    def test_least_wins_when_asked_and_no_further_step_is_needed(self):
        asked = Asked()
        asked.keep('make', {'size': 4})
        value = batch.run({'tool': 'make', 'base': 'r1', 'patches': [{'size': 8}, {'size': 3}], 'best': {'path': 'size', 'want': 'min'}},
                          ['make'], asked.call, asked.load)
        self.assertEqual((value['best']['value'], value['best']['delta'], value['best']['beats_base']), (3, -1, True))

    def test_a_grid_tries_every_combination(self):
        asked = Asked()
        value = asked.run(grid={'size': [4, 5], 'turn': [0, 1]})
        self.assertEqual(value['best']['patch'], {'size': 5, 'turn': 0})
        self.assertEqual(value['others'][0]['patch'], {'size': 5, 'turn': 1})
        self.assertNotIn('base_value', value)       # r1 is no earlier reply here
        with self.assertRaises(InputError):
            asked.run(grid={'size': [1, 2, 3, 4], 'turn': [1, 2, 3, 4]})

    def test_a_failed_candidate_does_not_end_the_search(self):
        value = Asked({3: 'too thin'}).run(patches=[{'size': 3}, {'size': 6}])
        self.assertEqual((value['ok'], value['best']['n'], value['others']), (True, 2, [{'n': 1, 'error': 'too thin'}]))

    def test_it_stops_when_nothing_can_work(self):
        value = Asked({3: 'no', 4: 'no'}).run(patches=[{'size': 3}, {'size': 4}, {'size': 5}])
        self.assertEqual((value['ok'], len(value['others']), value['not_run']), (False, 2, 1))
        value = Asked({4: 'job_budget_exhausted'}).run(patches=[{'size': 3}, {'size': 4}, {'size': 5}])
        self.assertEqual((value['best']['n'], value['not_run']), (1, 1))
        value = Asked().run(patches=[{'size': 3}, {'size': 4}, {'size': 5}], best={'path': 'word', 'want': 'max'})
        self.assertIn('not a number', value['others'][0]['error'])

    def test_the_base_is_not_measured_with_a_houdini_job(self):
        asked = Asked()
        asked.keep('make', {'size': 2})
        asked.run(patches=[{'size': 3}], then=[{'tool': 'make_job', 'arguments': {}}, {'tool': 'look', 'arguments': {'of': '$1'}}])
        self.assertEqual(asked.calls, ['make', 'make_job', 'look'])

    def test_time_runs_out(self):
        now = iter([0, 10, 20, 250, 260, 270])
        value = Asked().run(clock=lambda: next(now), patches=[{'size': 3}, {'size': 4}, {'size': 5}])
        self.assertEqual(value['best']['n'], 1)
        self.assertEqual(value['others'], [{'n': 2, 'id': 'r3', 'error': 'not measured: out of time'}])
        self.assertEqual(value['not_run'], 1)

    def test_through_the_server_the_full_reply_is_read(self):
        def run(name, args, **k):
            reply = json.loads(json.dumps(REPORT))
            reply['simulations'][0]['cloth']['reach'] = args['nodes'][0]['params'].get('size', [0])[0]
            return reply
        s = server(run)
        first = {'nodes': [{'id': 'a', 'type': 'box', 'params': {'size': [1, 1, 1]}}], 'connections': [], 'output': 'a'}
        call(s, 'sop_graph_job', first)
        value = text(call(s, 'run_batch', {'tool': 'sop_graph_job', 'base': 'r1', 'grid': {'a.size*': [.5, 1.5, 2]},
                                           'best': {'path': 'simulations[0].cloth.reach', 'want': 'max'}}))
        self.assertEqual((value['best']['id'], value['best']['value'], value['base_value']), ('r4', 2, 1))
        self.assertEqual([r['value'] for r in value['others']], [1.5, .5])
        self.assertLess(len(json.dumps(value)), 900)

    def test_searches_that_make_no_sense_are_refused(self):
        best = {'path': 'x', 'want': 'max'}
        for args in ({'patches': [{}], 'then': []}, {'patches': [{}], 'best': {'path': 'x'}}, {'patches': [{}], 'best': {'path': 'x', 'want': 'most'}},
                     {'patches': [{}], 'grid': {'a': [1]}}, {'grid': {}}, {'grid': {'a': 1}}, {'patches': [{}], 'then': [{'tool': 'run_batch', 'arguments': {}}], 'best': best}):
            args = dict({'tool': 'sop_graph_job', 'base': 'lod'}, **args)
            self.assertEqual(call(server(), 'run_batch', args)['error']['code'], -32602, args)
        self.assertIn('error', call(server(), 'run_batch', {'steps': [{'tool': 'server_status', 'arguments': {}}], 'best': best}))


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
