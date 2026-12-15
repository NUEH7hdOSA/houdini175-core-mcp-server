import json
import unittest

from production_adapter import input_schema
from schema import validate_sop_request
from sim_spec import has_simulation, inner_nodes, verified_simulations


def job(params=None, collider=False, rows=4, cols=4):
    nodes = [{'id': 'src', 'type': 'grid', 'params': {'rows': rows, 'cols': cols}},
             {'id': 'sim', 'type': 'sim_cloth', 'params': params or {}}]
    links = [{'src': 'src', 'dst': 'sim', 'input': 0}]
    if collider:
        nodes.insert(1, {'id': 'ball', 'type': 'sphere', 'params': {}})
        links.append({'src': 'ball', 'dst': 'sim', 'input': 1})
    return {'nodes': nodes, 'connections': links, 'output': 'sim'}


def summary(frame=48):
    return {'id': 'sim', 'type': 'sim_cloth', 'frame': frame, 'points': 16,
            'bounds_min': [-1, 0, -1], 'bounds_max': [1, 0.5, 1]}


def chain(count):
    value = job()
    for index in range(2, count + 1):
        value['nodes'].append({'id': 's%d' % index, 'type': 'sim_cloth', 'params': {}})
        value['connections'].append({'src': value['output'], 'dst': 's%d' % index, 'input': 0})
        value['output'] = 's%d' % index
    return value


class SimRequestTests(unittest.TestCase):
    def test_defaults_and_cost(self):
        graph, _ = validate_sop_request(job())
        self.assertEqual(graph['nodes'][1]['params']['frame'], 48)
        self.assertEqual(graph['node_points']['sim'], 16)

    def test_collider_is_optional_input_one(self):
        graph, _ = validate_sop_request(job(collider=True))
        self.assertEqual(graph['node_points']['sim'], 16)
        validate_sop_request(chain(2))

    def test_refusals(self):
        missing_source = job()
        missing_source['connections'] = [{'src': 'src', 'dst': 'sim', 'input': 1}]
        bad_slot = job()
        bad_slot['connections'].append({'src': 'src', 'dst': 'sim', 'input': 2})
        cases = [job({'frame': 121}), job({'frame': 1}), job({'thickness': 0}), job({'solver': 'x'}),
                 job({'frame': 2}, rows=64, cols=64), job({'frame': 120}, rows=40, cols=40),
                 missing_source, bad_slot, chain(3)]
        for value in cases:
            with self.subTest(value=json.dumps(value)[:120]), self.assertRaises(ValueError):
                validate_sop_request(value)

    def test_schema_lists_sim_nodes(self):
        kinds = [alt['properties']['type']['enum'][0] for alt in input_schema()['properties']['nodes']['items']['oneOf']]
        self.assertIn('sim_cloth', kinds)
        self.assertNotIn('sim_rbd', kinds)

    def test_long_timeout_only_for_simulations(self):
        self.assertTrue(has_simulation(job()))
        self.assertFalse(has_simulation({'nodes': [{'type': 'box'}]}))
        self.assertFalse(has_simulation(None))


class InnerNetworkTests(unittest.TestCase):
    def test_cloth_network_and_frame(self):
        item = validate_sop_request(job({'frame': 30}, collider=True))[0]['nodes'][2]
        nodes = dict((n[0], n) for n in inner_nodes(item, True))
        self.assertEqual([n[0] for n in inner_nodes(item, True)], ['cloth', 'solver', 'at_frame', 'clean', 'output0'])
        self.assertEqual(nodes['solver'][3], [(0, 'cloth', 0), (1, 'cloth', 1), (2, 'IN', 1)])
        self.assertIn(('frame', 'scalar', 30.0), nodes['at_frame'][2])
        self.assertIn(('constrainttype', 'menu', 'cloth'), nodes['cloth'][2])
        self.assertEqual(dict((n[0], n) for n in inner_nodes(item, False))['solver'][3], [(0, 'cloth', 0), (1, 'cloth', 1)])


class VerifiedSimulationTests(unittest.TestCase):
    def test_accepts_matching_summary(self):
        self.assertEqual(verified_simulations(json.dumps(job()), {'simulations': [summary()]}), [summary()])
        self.assertIsNone(verified_simulations(json.dumps({'nodes': [{'id': 'b', 'type': 'box'}]}), {}))

    def test_refuses_mismatch(self):
        request = json.dumps(job())
        for claimed in (None, [], [summary(frame=10)], [dict(summary(), type='box')], [dict(summary(), points=0)],
                        [dict(summary(), bounds_min=[float('nan'), 0, 0])], [dict(summary(), extra=1)]):
            with self.subTest(claimed=claimed), self.assertRaises(ValueError):
                verified_simulations(request, {'simulations': claimed})
        with self.assertRaises(ValueError):
            verified_simulations(json.dumps({'nodes': []}), {'simulations': []})


if __name__ == '__main__':
    unittest.main()
