import copy
import unittest

from node_ops import FORBIDDEN_FUNCTIONS, check_expression, hscript_digest
from production_adapter import input_schema
from schema import validate_sop_request
from vex_approval import VexNotApproved, approve_hscript, hscript_auto_approve_setting


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


def job(ops):
    return {'nodes': [N('a', 'box', size=[2., 1., 1.]), N('b', 'box'), N('m', 'merge'), N('s', 'smooth'), N('r', 'polyreduce')],
            'connections': [L('a', 'm'), L('b', 'm', 1), L('m', 's'), L('s', 'r')], 'output': 'r', 'node_ops': ops}


SPARE = {'node': 'a', 'name': 'width', 'type': 'float', 'value': 2., 'min': 0., 'max': 10.}


class NodeOpsValidationTests(unittest.TestCase):
    def test_full_block(self):
        graph, _ = validate_sop_request(job({
            'spare_parms': [SPARE], 'references': [{'node': 'b', 'parm': 'sizex', 'source': 'a', 'source_parm': 'width'}],
            'expressions': [{'node': 'a', 'parm': 'sizex', 'expression': 'ch("width")'}],
            'keys': [{'node': 'a', 'parm': 'sizez', 'frame': 24}, {'node': 'a', 'parm': 'sizez', 'frame': 1}],
            'bypass': ['s'], 'lock': ['b']}))
        ops = graph['node_ops']
        self.assertEqual([d['expression'] for d in ops['driven']], ['ch("width")', 'ch("../a/width")'])
        self.assertEqual(ops['keys'], [{'node': 'a', 'parm': 'sizez', 'frames': [1, 24]}])
        self.assertEqual((ops['bypass'], ops['lock']), (['s'], ['b']))

    def test_same_node_reference(self):
        graph, _ = validate_sop_request(job({'spare_parms': [SPARE],
                                             'references': [{'node': 'a', 'parm': 'sizex', 'source': 'a', 'source_parm': 'width'}]}))
        self.assertEqual(graph['node_ops']['driven'][0]['expression'], 'ch("width")')

    def test_forbidden_expressions(self):
        for name in FORBIDDEN_FUNCTIONS:
            with self.assertRaises(ValueError):
                check_expression('%s("x") + 1' % name.upper())
        for text in ('`ls`', '', 'x' * 301, 'ch("a")\n', u'ch("é")'):
            with self.assertRaises(ValueError):
                check_expression(text)
        self.assertEqual(check_expression('fit(ch("../a/width"), 0, 10, 1, 2) * $F'), 'fit(ch("../a/width"), 0, 10, 1, 2) * $F')
        self.assertEqual(check_expression('ch("system")'), 'ch("system")')  # a parm named like a function

    def test_refusals(self):
        bad = [
            {}, {'unknown': []},
            {'expressions': [{'node': 'a', 'parm': 'type', 'expression': '1'}]},
            {'expressions': [{'node': 'z', 'parm': 'sizex', 'expression': '1'}]},
            {'expressions': [{'node': 'a', 'parm': 'sizex', 'expression': 'run("x")'}]},
            {'expressions': [{'node': 'a', 'parm': 'sizex', 'expression': '1'}, {'node': 'a', 'parm': 'sizex', 'expression': '2'}]},
            {'references': [{'node': 'a', 'parm': 'sizex', 'source': 'a', 'source_parm': 'sizex'}]},
            {'references': [{'node': 'a', 'parm': 'sizex', 'source': '../../x', 'source_parm': 'tx'}]},
            {'references': [{'node': 'a', 'parm': 'sizex', 'source': 'b', 'source_parm': 'a/b'}]},
            {'spare_parms': [dict(SPARE, name='sizex')]}, {'spare_parms': [SPARE, SPARE]},
            {'spare_parms': [dict(SPARE, type='string')]}, {'spare_parms': [dict(SPARE, min=5., max=1.)]},
            {'spare_parms': [dict(SPARE, value=20.)]}, {'spare_parms': [dict(SPARE, name='Width')]},
            {'keys': [{'node': 'a', 'parm': 'sizez', 'frame': 0}]},
            {'keys': [{'node': 'a', 'parm': 'sizez', 'frame': 1}, {'node': 'a', 'parm': 'sizez', 'frame': 1}]},
            {'expressions': [{'node': 'a', 'parm': 'sizez', 'expression': '1'}], 'keys': [{'node': 'a', 'parm': 'sizez', 'frame': 1}]},
            {'bypass': ['a']}, {'bypass': ['r', 'r']}, {'lock': ['zz']},
        ]
        for ops in bad:
            with self.subTest(ops=ops), self.assertRaises(ValueError):
                validate_sop_request(job(copy.deepcopy(ops)))

    def test_bypass_needs_room_for_its_input(self):
        graph = {'nodes': [N('g', 'grid', rows=10, cols=10), N('p', 'polyreduce'), N('b', 'bound')],
                 'connections': [L('g', 'p'), L('p', 'b')], 'output': 'b', 'node_ops': {'bypass': ['b']}}
        with self.assertRaises(ValueError):
            validate_sop_request(graph)
        graph['node_ops'] = {'bypass': ['p']}
        self.assertEqual(validate_sop_request(graph)[0]['node_ops']['bypass'], ['p'])

    def test_schema(self):
        self.assertIn('node_ops', input_schema()['properties'])


class HScriptApprovalTests(unittest.TestCase):
    def graph(self):
        return validate_sop_request(job({'spare_parms': [SPARE], 'expressions': [{'node': 'a', 'parm': 'sizex', 'expression': 'ch("width")'}]}))[0]

    def test_auto_setting_is_read_from_environment(self):
        self.assertTrue(hscript_auto_approve_setting({'BOUNDED_MCP_HSCRIPT_AUTO_APPROVE': '1'}))
        self.assertFalse(hscript_auto_approve_setting({'BOUNDED_MCP_VEX_AUTO_APPROVE': '1'}))

    def test_auto_and_prompt(self):
        graph = self.graph()
        self.assertEqual(approve_hscript(graph, True, False, None)['mode'], 'auto_approved_by_server_setting')
        asked = []
        def accept(method, params):
            asked.append(params['message'])
            return {'result': {'action': 'accept', 'content': {'approve': True}}}
        record = approve_hscript(graph, False, True, accept)
        self.assertEqual(record, {'mode': 'approved_by_user', 'hscript_sha256': hscript_digest(graph)})
        self.assertIn('a/sizex = ch("width")', asked[0])
        with self.assertRaises(VexNotApproved):
            approve_hscript(graph, False, True, lambda m, p: {'result': {'action': 'decline'}})
        with self.assertRaises(VexNotApproved):
            approve_hscript(graph, False, False, None)

    def test_references_need_no_approval(self):
        graph = validate_sop_request(job({'spare_parms': [SPARE],
                                          'references': [{'node': 'a', 'parm': 'sizex', 'source': 'a', 'source_parm': 'width'}]}))[0]
        self.assertIsNone(approve_hscript(graph, False, False, None))


if __name__ == '__main__':
    unittest.main()
