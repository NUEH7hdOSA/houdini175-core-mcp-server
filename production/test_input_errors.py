"""Pre-launch refusals name the field, the point and component, and what is allowed (no Houdini needed)."""
import unittest

from production_adapter import ProductionServer
from schema import validate_sop_request


def curve_job(points, unit=None, closed=0):
    params = {'points': points, 'closed': closed}
    if unit is not None:
        params['unit'] = unit
    return {'nodes': [{'id': 'outline', 'type': 'curve', 'params': params},
                      {'id': 'skin', 'type': 'polyextrude', 'params': {}}],
            'connections': [{'src': 'outline', 'dst': 'skin', 'input': 0}], 'output': 'skin'}


def coords(job):
    return validate_sop_request(job)[0]['nodes'][0]['params']['points']


class CurvePointTests(unittest.TestCase):
    def refusal(self, job):
        with self.assertRaises(ValueError) as caught:
            validate_sop_request(job)
        return caught.exception

    def test_too_many_decimals_names_point_component_and_limit(self):
        error = self.refusal(curve_job('0,0,0 0.1,0.1234567,0 1,0,0'))
        self.assertEqual(error.path, 'nodes[0].params.points[1].y')
        self.assertEqual(error.detail['decimals'], 7)
        self.assertEqual(error.detail['allowed_decimals'], 6)
        self.assertEqual(error.detail['node'], 'outline')
        self.assertIn('7 digits after the point', str(error))

    def test_list_input_names_the_same_path(self):
        error = self.refusal(curve_job([[0, 0, 0], [0.5, 0.1234567, 0], [1, 0, 0]]))
        self.assertEqual(error.path, 'nodes[0].params.points[1].y')

    def test_six_decimals_and_lists_are_accepted_exactly(self):
        self.assertEqual(coords(curve_job('0,0,0 0.123456,-1.5,2')), '0,0,0 0.123456,-1.5,2')
        self.assertEqual(coords(curve_job([[0, 0, 0], [0.123456, -1.5, 2.0]])), '0,0,0 0.123456,-1.5,2')

    def test_units_convert_exactly_to_metres(self):
        self.assertEqual(coords(curve_job([[0, 0, 0], [0.123456, 12, -3.5]], unit='mm')),
                         '0,0,0 0.000123456,0.012,-0.0035')
        self.assertEqual(coords(curve_job('0,0,0 1.25,0,0', unit='cm')), '0,0,0 0.0125,0,0')

    def test_range_wrong_shape_and_count_are_located(self):
        self.assertEqual(self.refusal(curve_job('0,0,0 1000,0,0')).path, 'nodes[0].params.points[1].x')
        self.assertEqual(self.refusal(curve_job('0,0,0 1,0')).path, 'nodes[0].params.points[1]')
        self.assertEqual(self.refusal(curve_job([[0, 0, 0], [1, 'a', 0]])).path, 'nodes[0].params.points[1].y')
        self.assertEqual(self.refusal(curve_job('0,0,0 1e-3,0,0')).path, 'nodes[0].params.points[1].x')
        self.assertEqual(self.refusal(curve_job([[0, 0, 0], [True, 0, 0]])).path, 'nodes[0].params.points[1].x')
        error = self.refusal(curve_job(' '.join(['%d,0,0' % i for i in range(33)])))
        self.assertEqual(error.path, 'nodes[0].params.points')
        self.assertEqual(error.detail['allowed_max_points'], 32)

    def test_repeated_adjacent_points_are_refused(self):
        error = self.refusal(curve_job('0,0,0 0.001,0,0 0.001,0,0'))
        self.assertEqual(error.path, 'nodes[0].params.points[2]')

    def test_other_params_and_budgets_are_located(self):
        job = curve_job('0,0,0 1,0,0')
        job['nodes'][1]['params'] = {'distance': 99}
        error = self.refusal(job)
        self.assertEqual(error.path, 'nodes[1].params.distance')
        self.assertEqual((error.detail['allowed_min'], error.detail['allowed_max']), (-10, 10))
        job = {'nodes': [{'id': 'g', 'type': 'grid', 'params': {'rows': 64, 'cols': 64}},
                         {'id': 'c', 'type': 'copyxform', 'params': {'count': 64}}],
               'connections': [{'src': 'g', 'dst': 'c', 'input': 0}], 'output': 'c'}
        error = self.refusal(job)
        self.assertEqual(error.path, 'nodes[1]')
        self.assertEqual((error.detail['projected_points'], error.detail['limit']), (64 * 64 * 64, 20000))


class AdapterRefusalTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.server = ProductionServer(lambda name, args: self.calls.append(name) or {})
        self.server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def test_error_carries_path_and_limits_before_any_worker(self):
        reply = self.server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {
            'name': 'sop_graph_job', 'arguments': curve_job('0,0,0 0.1,0.1234567,0 1,0,0')}})
        error = reply['error']
        self.assertEqual(error['code'], -32602)
        self.assertTrue(error['message'].startswith('Only bounded SOP/COP2 jobs with literal approved inputs. '))
        self.assertIn('nodes[0].params.points[1].y', error['message'])
        self.assertEqual(error['data']['path'], 'nodes[0].params.points[1].y')
        self.assertEqual(error['data']['allowed_decimals'], 6)
        self.assertEqual(self.calls, [])

    def test_schema_advertises_text_or_list_points(self):
        tools = self.server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'})['result']['tools']
        sop = [t for t in tools if t['name'] == 'sop_graph_job'][0]['inputSchema']
        curve = [a for a in sop['properties']['nodes']['items']['oneOf']
                 if a['properties']['type']['enum'] == ['curve']][0]['properties']['params']['properties']
        self.assertEqual([option['type'] for option in curve['points']['oneOf']], ['string', 'array'])
        self.assertEqual(curve['unit']['enum'], ['m', 'cm', 'mm'])


if __name__ == '__main__':
    unittest.main()
