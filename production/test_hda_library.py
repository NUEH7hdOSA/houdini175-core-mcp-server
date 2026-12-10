import copy
import unittest

import hda_library
from hda_library import approve_hdas, check_hda_params, validate_hda_nodes
from schema import validate_graph, validate_sop_request
from vex_approval import VexNotApproved

MANIFEST = {'version': 1, 'files': [
    {'file': 'block.hda', 'sha256': 'a' * 64, 'definitions': [
        {'asset': 'my_block', 'category': 'Sop', 'inputs': [0, 1], 'usable': True, 'needs_approval': False, 'reasons': [],
         'parms': {'width': {'type': 'Float', 'n': 3, 'min': 0.1, 'max': 5.}, 'divs': {'type': 'Int', 'n': 1, 'min': 2, 'max': 10},
                   'lift': {'type': 'Toggle', 'n': 1}, 'mode': {'type': 'Menu', 'n': 1, 'menu': ['polygon', 'mesh']}}},
        {'asset': 'my_obj', 'category': 'Object', 'inputs': [0, 1], 'usable': False, 'needs_approval': True, 'reasons': []}]},
    {'file': 'risky.hda', 'sha256': 'b' * 64, 'definitions': [
        {'asset': 'my_risky', 'category': 'Sop', 'inputs': [1, 1], 'usable': True, 'needs_approval': True,
         'reasons': ['script:OnCreated'], 'parms': {}}]}]}


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def job(*nodes, **extra):
    nodes = list(nodes)
    links = extra.get('links', [])
    return dict({'nodes': nodes, 'connections': links, 'output': nodes[-1]['id']})


class HdaValidationTests(unittest.TestCase):
    def setUp(self):
        self.saved = hda_library.load_manifest
        hda_library.load_manifest = lambda path=None: copy.deepcopy(MANIFEST)

    def tearDown(self):
        hda_library.load_manifest = self.saved

    def test_block_parms_resolve_to_controls(self):
        graph, _ = validate_sop_request(job(N('h', 'user_hda0', asset='my_block', parms={'width': [1, 2, 3.], 'divs': 4, 'lift': 1, 'mode': 'mesh'}, max_points=300)))
        node = graph['nodes'][0]
        self.assertEqual(node['params']['resolved'], {'width': ['tuple', [1., 2., 3.]], 'divs': ['scalar', 4],
                                                      'lift': ['scalar', 1], 'mode': ['menu', 'mesh']})
        self.assertEqual(graph['projected_points'], 300)
        self.assertEqual(graph['user_hdas'], [{'asset': 'my_block', 'file': 'block.hda', 'sha256': 'a' * 64,
                                               'needs_approval': False, 'reasons': []}])
        from sop_controls import houdini_type, settings
        self.assertEqual(houdini_type('user_hda0', node['params']), 'my_block')
        self.assertEqual(settings(node)[0], ('divs', 'scalar', 4))

    def test_refusals(self):
        bad = [
            N('h', 'user_hda0', asset='nope', parms={}),
            N('h', 'user_hda0', asset='my_obj', parms={}),
            N('h', 'user_hda0', asset='my_block', parms={'width': [9., 1., 1.]}),
            N('h', 'user_hda0', asset='my_block', parms={'width': [1., 1.]}),
            N('h', 'user_hda0', asset='my_block', parms={'divs': 2.5}),
            N('h', 'user_hda0', asset='my_block', parms={'lift': 2}),
            N('h', 'user_hda0', asset='my_block', parms={'mode': 'nurbs'}),
            N('h', 'user_hda0', asset='my_block', parms={'secret': 1}),
            N('h', 'user_hda0', asset='my_block', parms={'bad name': 1}),
            N('h', 'user_hda0', asset='my_block', parms={'mode': {'x': 1}}),
            N('h', 'user_hda0', asset='my_risky', parms={}),  # needs exactly one input
            N('h', 'user_hda0', asset='../evil', parms={}),
            N('h', 'user_hda0', asset='my_block', parms={}, max_points=0),
        ]
        for node in bad:
            with self.subTest(node=node), self.assertRaises(ValueError):
                validate_sop_request(job(node))

    def test_one_input_hda(self):
        graph, _ = validate_sop_request(job(N('b', 'box'), N('r', 'user_hda1', asset='my_risky', parms={}, max_points=50),
                                            links=[{'src': 'b', 'dst': 'r', 'input': 0}]))
        self.assertTrue(graph['user_hdas'][0]['needs_approval'])

    def test_shape_check(self):
        self.assertEqual(check_hda_params({'a': 1, 'b': [1, 2.], 'c': 'tok'}), {'a': 1, 'b': [1, 2.], 'c': 'tok'})
        for value in ({'a': None}, {'a': [1] * 5}, {'a': True and [True]}, [], {'a': 'x' * 65}):
            with self.assertRaises(ValueError):
                check_hda_params(value)


class HdaApprovalTests(unittest.TestCase):
    def graph(self, risky):
        return {'user_hdas': [{'asset': 'x', 'file': 'x.hda', 'sha256': 'c' * 64, 'needs_approval': risky, 'reasons': ['python_node']}]}

    def test_safe_hdas_need_no_approval(self):
        self.assertIsNone(approve_hdas(self.graph(False), False, False, None))
        self.assertIsNone(approve_hdas({}, False, False, None))

    def test_risky_hdas(self):
        graph = self.graph(True)
        self.assertEqual(approve_hdas(graph, True, False, None)['mode'], 'auto_approved_by_server_setting')
        asked = []
        def accept(method, params):
            asked.append(params['message'])
            return {'result': {'action': 'accept', 'content': {'approve': True}}}
        self.assertEqual(approve_hdas(graph, False, True, accept)['mode'], 'approved_by_user')
        self.assertIn('python_node', asked[0])
        with self.assertRaises(VexNotApproved):
            approve_hdas(graph, False, True, lambda m, p: {'result': {'action': 'decline'}})
        with self.assertRaises(VexNotApproved):
            approve_hdas(graph, False, False, None)

    def test_auto_setting(self):
        self.assertTrue(hda_library.hda_auto_approve_setting({'BOUNDED_MCP_HDA_AUTO_APPROVE': '1'}))
        self.assertFalse(hda_library.hda_auto_approve_setting({'BOUNDED_MCP_VEX_AUTO_APPROVE': '1'}))


class HdaManifestTests(unittest.TestCase):
    def test_no_manifest_means_no_hda_nodes(self):
        with self.assertRaises(ValueError):
            hda_library.load_manifest(path='no_such_manifest.json')

    def test_plain_graphs_do_not_need_a_manifest(self):
        self.assertEqual(validate_hda_nodes(validate_graph(job(N('b', 'box'))), {'b': {}}, manifest=None), [])


if __name__ == '__main__':
    unittest.main()
