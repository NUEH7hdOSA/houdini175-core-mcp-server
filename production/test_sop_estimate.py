"""sop_graph_estimate: projected cost before any worker, same refusals as sop_graph_job."""
import json
import unittest

from production_adapter import ProductionServer
from test_schema import sample


class EstimateTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.server = ProductionServer(lambda *a, **k: self.calls.append(a) or {})
        self.server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def estimate(self, args):
        return self.server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                   'params': {'name': 'sop_graph_estimate', 'arguments': args}})

    def test_reports_every_node_and_the_limits_without_a_worker(self):
        value = json.loads(self.estimate(sample())['result']['content'][0]['text'])
        self.assertTrue(value['valid'])
        self.assertFalse(value['started_houdini'])
        self.assertEqual(len(value['nodes']), len(sample()['nodes']))
        self.assertEqual(value['per_node_limit'], 20000)
        self.assertEqual(value['totals']['limit'] - value['totals']['projected_points'], value['totals']['headroom'])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.server.jobs, 0)

    def test_over_budget_gives_the_located_refusal(self):
        job = {'nodes': [{'id': 'g', 'type': 'grid', 'params': {'rows': 64, 'cols': 64}},
                         {'id': 'c', 'type': 'copyxform', 'params': {'count': 64}}],
               'connections': [{'src': 'g', 'dst': 'c', 'input': 0}], 'output': 'c'}
        error = self.estimate(job)['error']
        self.assertEqual(error['data']['path'], 'nodes[1]')
        self.assertEqual(error['data']['projected_points'], 64 * 64 * 64)


if __name__ == '__main__':
    unittest.main()
