"""sop_graph_examples, node descriptions, defaults, estimate hints and located group refusals (no Houdini)."""
import copy
import json
import unittest

from production_adapter import GUIDE, ProductionServer, input_schema, sop_estimate, tools
from recipes import EXAMPLES, examples_call
from schema import PARAMS


def server():
    s = ProductionServer(lambda *a, **k: {'job_id': '0' * 32})
    s.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
              'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}})
    s.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    return s


def call(s, name, args):
    s.test_ids = getattr(s, 'test_ids', 10) + 1
    return s.handle({'jsonrpc': '2.0', 'id': s.test_ids, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})


class ExampleTests(unittest.TestCase):
    def test_every_example_passes_the_estimate_without_hints(self):
        for name, example in EXAMPLES.items():
            with self.subTest(example=name):
                value = sop_estimate(copy.deepcopy(example['request']))
                self.assertTrue(value['valid'])
                self.assertEqual(value['hints'], [])
                self.assertTrue(example['goal'] and example['steps'] and example['adapt'])

    def test_examples_tool_lists_and_returns_requests_without_a_job(self):
        s = server()
        listed = json.loads(call(s, 'sop_graph_examples', {})['result']['content'][0]['text'])
        self.assertEqual([e['name'] for e in listed['examples']], sorted(EXAMPLES))
        one = json.loads(call(s, 'sop_graph_examples', {'name': 'rigid_drop'})['result']['content'][0]['text'])
        self.assertEqual(one['request'], EXAMPLES['rigid_drop']['request'])
        refused = call(s, 'sop_graph_examples', {'name': 'nope'})
        self.assertEqual(refused['error']['data']['path'], 'name')
        self.assertEqual(s.jobs, 0)

    def test_examples_tool_is_described_with_every_example(self):
        tool = [t for t in tools() if t['name'] == 'sop_graph_examples'][0]
        for name in EXAMPLES:
            self.assertIn(name, tool['description'])
            self.assertIn(name, GUIDE)
        self.assertEqual(tool['inputSchema']['properties']['name']['enum'], sorted(EXAMPLES))

    def test_examples_call_refuses_other_keys(self):
        with self.assertRaises(ValueError):
            examples_call({'nme': 'lod'})


class SchemaHelpTests(unittest.TestCase):
    def setUp(self):
        self.kinds = dict((o['properties']['type']['enum'][0], o)
                          for o in input_schema()['properties']['nodes']['items']['oneOf'])

    def test_every_node_type_says_its_inputs(self):
        for kind, option in self.kinds.items():
            self.assertIn('Inputs:', option['description'], kind)
        self.assertIn('static collider', self.kinds['sim_cloth']['description'])
        self.assertIn('input 1 the surface', self.kinds['ray']['description'])

    def test_numbers_and_menus_carry_the_server_default(self):
        for kind, option in self.kinds.items():
            props = option['properties']['params']['properties']
            for key, (typ, lo, hi, default) in PARAMS[kind].items():
                if typ in ('int', 'float', 'enum') or typ[:1] == 'v' and typ[1:].isdigit():
                    self.assertEqual(props[key].get('default'), default, '%s.%s' % (kind, key))

    def test_simulation_groups_say_empty_is_none(self):
        props = self.kinds['sim_cloth']['properties']['params']['properties']
        for key in ('pin_group', 'attach_group', 'stitch_group', 'stitch_target'):
            self.assertIn('Empty (default) = none', props[key]['description'])
            self.assertNotIn('means all', props[key]['description'])
        self.assertIn('24 fps', props['frame']['description'])


class HintTests(unittest.TestCase):
    def test_polyreduce_count_with_percent_target_is_hinted(self):
        request = {'nodes': [{'id': 'toy', 'type': 'test_rubbertoy', 'params': {}},
                             {'id': 'lod', 'type': 'polyreduce', 'params': {'percentage': 25, 'count': 500}}],
                   'connections': [{'src': 'toy', 'dst': 'lod', 'input': 0}], 'output': 'lod'}
        hints = sop_estimate(request)['hints']
        self.assertEqual([h['path'] for h in hints], ['nodes[1].params.count'])

    def test_rigid_pieces_name_without_a_name_source_is_hinted(self):
        request = copy.deepcopy(EXAMPLES['rigid_drop']['request'])
        request['nodes'] = [n for n in request['nodes'] if n['type'] != 'name']
        request['connections'] = [{'src': 'crate_a', 'dst': 'all', 'input': 0}, {'src': 'crate_b', 'dst': 'all', 'input': 1},
                                  {'src': 'ball', 'dst': 'all', 'input': 2}, {'src': 'all', 'dst': 'balls', 'input': 0},
                                  {'src': 'balls', 'dst': 'drop', 'input': 0}]
        value = sop_estimate(request)
        self.assertIn('pieces name', value['hints'][0]['hint'])
        self.assertEqual(value['simulations'][0]['max_pieces'], min(200, 120000 // (72 * 6)))

    def test_cloth_simulations_give_their_frame_limit(self):
        sims = sop_estimate(copy.deepcopy(EXAMPLES['cloth_attach']['request']))['simulations']
        self.assertEqual((sims[0]['input_points'], sims[0]['max_frame']), (1500, 100))

    def test_settle_without_the_body_is_hinted(self):
        request = copy.deepcopy(EXAMPLES['cloth_drape']['request'])
        request['connections'] = [l for l in request['connections'] if not (l['dst'] == 'settle' and l['input'] == 1)]
        hints = sop_estimate(request)['hints']
        self.assertEqual(len(hints), 1)
        self.assertIn('fall off', hints[0]['hint'])


class GroupRefusalTests(unittest.TestCase):
    def test_bad_group_reference_names_the_field_and_the_usable_groups(self):
        request = copy.deepcopy(EXAMPLES['cloth_pinned']['request'])
        request['nodes'][4]['params']['pin_group'] = 'upright'
        refused = call(server(), 'sop_graph_estimate', request)['error']
        self.assertEqual(refused['data']['path'], 'nodes[4].params.pin_group')
        self.assertIn('Usable here: top_edge', refused['message'])
        self.assertIn('upright is a xform node', refused['message'])


if __name__ == '__main__':
    unittest.main()
