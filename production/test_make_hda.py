import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import make_hda
from input_errors import InputError
from production_adapter import ProductionServer, failure_text, input_schema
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


class FakeHou:
    class OperationFailed(Exception):
        pass


class FakeNode:
    """Node, parm, template and geometry in one: one point whose height is the parm value while live."""

    def __init__(self):
        self.value, self.live, self.cooked = 2., True, 2.

    def parm(self, name):
        return self

    parmTemplate = type = geometry = lambda self: self

    def name(self):
        return 'Float'

    def eval(self):
        return self.value

    def set(self, value):
        self.value = value

    def cook(self, force):
        self.cooked = self.value if self.live else 2.

    def points(self):
        return [0]

    prims = points

    def pointFloatAttribValues(self, name):
        return (0., self.cooked, 0.)


class FakeNodes:
    def __init__(self):
        self.instance, self.original = FakeNode(), FakeNode()

    def node(self, name):
        return self.original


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

    def refusal(self, *promote, **extra):
        with self.assertRaises(InputError) as caught:
            validate_sop_request(job({'name': 'mcp_a', 'nodes': ['b', 't'], 'output': 't', 'promote': list(promote)}, **extra))
        return caught.exception

    def test_each_promote_refusal_names_its_field(self):
        good = {'node': 'b', 'parm': 'sizey', 'name': 'height', 'min': 0.1, 'max': 10.}
        twist = {'node': 't', 'parm': 'strength', 'name': 'twist', 'min': 0, 'max': 90}
        without = dict(good)
        del without['parm'], without['max']
        cases = [
            ('entry', ''), (dict(good, default=1), '.default'), (without, '.parm'), (dict(good, node='zz'), '.node'),
            (dict(good, node=['b']), '.node'), (dict(good, parm='type'), '.parm'), (dict(good, parm=3), '.parm'),
            (dict(good, name='Height'), '.name'), (dict(good, name='twist'), '.name'), (dict(good, label='a/b'), '.label'),
            (dict(good, min='0'), '.min'), (dict(good, max=1e9), '.max'), (dict(good, min=5, max=1), '.min'),
            (dict(good, min=3), '.min'), (dict(good, max=1), '.max'), (twist, '.parm')]
        for entry, path in cases:
            with self.subTest(entry=entry):
                self.assertEqual(self.refusal(twist, entry).path, 'make_hda.promote[1]' + path)
        error = self.refusal(without)
        self.assertIn('missing required keys parm, max', error.reason)
        self.assertIn('sizex', self.refusal(dict(good, parm='nope')).detail['allowed'])
        self.assertEqual(self.refusal(good, node_ops={'keys': [{'node': 'b', 'parm': 'sizey', 'frame': 1}]}).path,
                         'make_hda.promote[0].parm')

    def test_the_example_is_accepted_and_reaches_the_client(self):
        for node in ('b', 't'):
            example = json.loads(self.refusal({'node': node}).detail['example'])
            self.assertEqual(example['node'], node)
            validate_sop_request(job({'name': 'mcp_a', 'nodes': ['b', 't'], 'output': 't', 'promote': [example]}))
        server = ProductionServer(lambda *a, **k: self.fail('no job may start'))
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        args = job({'name': 'mcp_a', 'nodes': ['b'], 'output': 'b', 'promote': [{'node': 'b'}]})
        data = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                              'params': {'name': 'sop_graph_estimate', 'arguments': args}})['error']['data']
        self.assertEqual(data['path'], 'make_hda.promote[0].parm')
        self.assertEqual(json.loads(data['example'])['node'], 'b')

    def test_nearby_value_stays_in_range(self):
        near = make_hda.nearby_value
        self.assertEqual(near(2., 0., 10., False), 2.5)
        self.assertEqual(near(10., 0., 10., False), 7.5)
        self.assertEqual((near(3, 1., 9., True), near(9, 1., 9., True), near(1, .5, 1.5, True)), (4, 8, None))
        for value, low, high in ((0., 0., .01), (1., .99, 1.), (-5., -5., 5.)):
            other = near(value, low, high, False)
            self.assertTrue(low <= other <= high and other != value)

    def test_changed_values_are_compared_and_restored(self):
        world = FakeNodes()
        spec = {'promote': [{'name': 'height', 'node': 'b', 'parm': 'sizey', 'min': 0., 'max': 9.}]}
        run = lambda: make_hda.check_changed_values(FakeHou, world, spec, world.instance, world.original)
        entry, = run()
        self.assertEqual((entry['checked'], entry['value'], entry['output_changed'], entry['max_difference']), (True, 2.5, True, 0.))
        self.assertEqual((world.instance.value, world.original.value), (2., 2.))
        world.instance.live = False  # the HDA parm is not connected to anything inside
        with self.assertRaisesRegex(ValueError, 'differs from the job'):
            run()
        self.assertEqual((world.instance.value, world.original.value), (2., 2.))
        world.original.live = False
        self.assertFalse(run()[0]['output_changed'])
        clock = iter([0., 11.]).__next__
        self.assertIn('time', make_hda.check_changed_values(FakeHou, world, spec, world.instance, world.original, clock)[0]['reason'])

    def build(self, kind):
        """build_hda in a mocked Houdini whose copyNodesTo returns the copies in the opposite order."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        os.mkdir(os.path.join(folder, 'artifacts'))
        graph, _ = validate_sop_request(job({'name': 'mcp_a', 'nodes': ['cp', 't'], 'output': 't', 'promote': [
            {'node': 't', 'parm': 'strength', 'name': 'twist', 'min': -90, 'max': 90}]}))
        copies = {}
        for name in ('cp', 't'):
            copies[name] = mock.MagicMock()
            copies[name].name.return_value = name
        parm = copies['t'].parm.return_value
        parm.parmTemplate.return_value.type.return_value.name.return_value = kind
        parm.eval.return_value = 20.
        copies['cp'].parm.return_value = None
        hou = mock.MagicMock()
        hou.nodeType.return_value = None
        hou.copyNodesTo.return_value = [copies['t'], copies['cp']]
        subnet = hou.node.return_value.createNode.return_value.createNode.return_value
        definition = subnet.createDigitalAsset.return_value.type.return_value.definition.return_value

        def save(path, asset):
            with open(path, 'w') as handle:
                handle.write('hda')
        definition.save.side_effect = save
        path = make_hda.build_hda(hou, mock.MagicMock(), graph['make_hda'], os.path.join(folder, 'artifacts'))
        self.assertTrue(os.path.isfile(path))
        return parm

    def test_copies_are_found_by_name_not_by_order(self):
        self.assertEqual(self.build('Float').setExpression.call_args[0][0], 'ch("../twist")')

    def test_a_worker_refusal_reaches_the_client(self):
        with self.assertRaises(ValueError) as caught:
            self.build('String')
        reason = make_hda.worker_hda_error('Traceback (most recent call last):\nValueError: %s\n' % caught.exception)
        self.assertEqual(reason, 'make_hda: Promoted parm is not a float or int: t/strength')
        for other in ('ValueError: something else', 'IOError: make_hda: x', '', None):
            self.assertIsNone(make_hda.worker_hda_error(other))
        failure = RuntimeError('Native delivery failed')
        failure.job_id, failure.hda_error = 'abc', reason
        self.assertIn(reason, failure_text(failure))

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
