"""The limits table of server_status: the listed number is accepted and one more is refused by the validators."""
import json
import unittest

import assembly_controls
import assembly_spec
import limits
import server_status
from production_adapter import ProductionServer
from schema import validate_sop_request

JOB, SHA = '0' * 32, 'a' * 64
TABLE = limits.limits()


def boxes(count, links):
    """count nodes that all reach the output, with exactly links connections (merges take extra links)."""
    nodes = [{'id': 'b0', 'type': 'box', 'params': {'size': [1., 1., 1.]}}]
    wires = []
    for i in range(1, count):
        nodes.append({'id': 'm%d' % i, 'type': 'merge', 'params': {}})
        wires.append({'src': nodes[i - 1]['id'], 'dst': 'm%d' % i, 'input': 0})
    slot = 1
    while len(wires) < links:
        for i in range(1, count):
            if len(wires) < links:
                wires.append({'src': 'b0', 'dst': 'm%d' % i, 'input': slot})
        slot += 1
    return {'nodes': nodes, 'connections': wires, 'output': nodes[-1]['id']}


def parts(count, points):
    return {'parts': [{'id': 'p%d' % i, 'source': {'job': JOB, 'sha256': SHA}, 'max_points': points} for i in range(count)]}


class LimitTests(unittest.TestCase):
    def accepted(self, validate, args):
        try:
            validate(args)
            return True
        except ValueError:
            return False

    def boundary(self, validate, make, limit):
        self.assertTrue(self.accepted(validate, make(limit)), 'the listed limit %d is refused' % limit)
        self.assertFalse(self.accepted(validate, make(limit + 1)), 'more than %d is accepted' % limit)

    def test_sop_graph_boundaries(self):
        sop = TABLE['sop_graph_job']
        self.boundary(validate_sop_request, lambda n: boxes(n, n - 1), sop['nodes'])
        self.boundary(validate_sop_request, lambda n: boxes(24, n), sop['connections'])

    def test_assembly_boundaries(self):
        table = TABLE['assembly_job']
        check = assembly_spec.validate_assembly
        self.boundary(check, lambda n: parts(n, 10), table['parts'])
        self.boundary(check, lambda n: parts(1, n), table['points_per_part'])
        half = table['points_all_parts'] // 2
        self.boundary(check, lambda n: {'parts': [dict(p, max_points=m) for p, m in
                                                  zip(parts(2, 1)['parts'], (half, n - half))]}, table['points_all_parts'])

    def test_every_value_is_a_positive_number(self):
        def walk(value, path):
            if isinstance(value, dict):
                self.assertTrue(value, path)
                for key, inner in value.items():
                    walk(inner, path + '.' + key)
            else:
                self.assertTrue(type(value) is int and value > 0, path)
        walk(TABLE, 'limits')
        self.assertEqual(TABLE['assembly_controls_job']['conditions'], assembly_controls.MAX_CONDITIONS)

    def test_tools_exist(self):
        names = set(ProductionServer(lambda *a: {}).tool_names())
        self.assertFalse(set(TABLE) - names - {'request'})

    def test_job_seconds(self):
        seconds = limits.job_seconds
        self.assertEqual(seconds('list_hip_files', None), 45)
        self.assertEqual(seconds('sop_graph_job', {'nodes': []}), 45)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [], 'render': {}}), 105)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [], 'rig': {}}), 105)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [], 'render': {'turntable': 8}}), 240)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [], 'wedge': {}}), 240)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [{'type': 'sim_cloth'}]}), 240)
        self.assertEqual(seconds('sop_graph_job', {'nodes': [{'type': 'surface_fit'}]}), 240)
        self.assertEqual((seconds('assembly_job', {'parts': []}), seconds('assembly_job', {'rig': {}})), (105, 240))
        self.assertEqual((seconds('hip_edit_job', {}), seconds('hip_inspect_job', {})), (105, 105))

    def test_server_status_carries_the_table(self):
        self.assertEqual(server_status._limits(), json.loads(json.dumps(TABLE)))


if __name__ == '__main__':
    unittest.main()
