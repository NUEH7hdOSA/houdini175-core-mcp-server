import copy
import unittest

from production_adapter import input_schema
from schema import validate_sop_request


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


BASE = {'nodes': [N('g', 'grid', rows=8, cols=8), N('b', 'box', size=[1., 2., 1.]), N('m', 'mountain'),
                  N('cp', 'copytopoints'), N('t', 'twist', strength=20.)],
        'connections': [L('g', 'm'), L('b', 'cp'), L('m', 'cp', 1), L('cp', 't')], 'output': 't'}


def job(make, **extra):
    return dict(copy.deepcopy(BASE), make_hda=make, **extra)


class MakeHdaTests(unittest.TestCase):
    def test_inputs_follow_graph_order(self):
        graph, _ = validate_sop_request(job({'name': 'mcp_scatter', 'nodes': ['t', 'cp'], 'output': 't',
                                             'promote': [{'node': 't', 'parm': 'strength', 'name': 'twist', 'min': -90, 'max': 90}]}))
        spec = graph['make_hda']
        self.assertEqual((spec['nodes'], spec['inputs'], spec['label']), (['cp', 't'], ['b', 'm'], 'mcp_scatter'))
        self.assertEqual(spec['promote'][0], {'node': 't', 'parm': 'strength', 'name': 'twist', 'label': 'twist',
                                              'min': -90., 'max': 90.})

    def test_refusals(self):
        promote = {'node': 'b', 'parm': 'sizey', 'name': 'height', 'min': 0.1, 'max': 10.}
        bad = [
            {'name': 'x', 'nodes': ['b'], 'output': 'b'},
            {'name': 'Bad', 'nodes': ['b'], 'output': 'b'},
            {'name': 'mcp_a', 'nodes': [], 'output': 'b'},
            {'name': 'mcp_a', 'nodes': ['b', 'b'], 'output': 'b'},
            {'name': 'mcp_a', 'nodes': ['zz'], 'output': 'zz'},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 't'},
            {'name': 'mcp_a', 'label': 'bad/label', 'nodes': ['b'], 'output': 'b'},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [dict(promote, node='t')]},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [dict(promote, parm='type')]},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [dict(promote, min=5., max=1.)]},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [promote, dict(promote, parm='sizex')]},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [promote, dict(promote, name='other')]},
            {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'extra': 1},
        ]
        for make in bad:
            with self.subTest(make=make), self.assertRaises(ValueError):
                validate_sop_request(job(make))

    def test_channels_must_stay_inside(self):
        ops = {'spare_parms': [{'node': 'g', 'name': 'w', 'type': 'float', 'value': 1., 'min': .1, 'max': 5.}],
               'references': [{'node': 'b', 'parm': 'sizex', 'source': 'g', 'source_parm': 'w'}]}
        with self.assertRaises(ValueError):
            validate_sop_request(job({'name': 'mcp_a', 'nodes': ['b'], 'output': 'b'}, node_ops=ops))
        graph, _ = validate_sop_request(job({'name': 'mcp_a', 'nodes': ['g', 'b'], 'output': 'b'}, node_ops=ops))
        self.assertEqual(graph['make_hda']['inputs'], [])
        promoted = {'name': 'mcp_a', 'nodes': ['b'], 'output': 'b',
                    'promote': [{'node': 'b', 'parm': 'sizex', 'name': 'width', 'min': 0, 'max': 5}]}
        with self.assertRaises(ValueError):
            validate_sop_request(job(promoted, node_ops={'keys': [{'node': 'b', 'parm': 'sizex', 'frame': 1}]}))

    def test_schema(self):
        self.assertIn('make_hda', input_schema()['properties'])


if __name__ == '__main__':
    unittest.main()
