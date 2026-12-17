"""Group Expression, Group Transfer, Group Delete, Group Rename and the Ray SOP options (no Houdini)."""
import unittest

from schema import validate_graph
from sop_controls import settings
from vex_approval import VexNotApproved, approve_vex
from vex_policy import approval_message, vex_digest, vex_nodes

EXPR = '@P.y > 0.5'


def chain(*nodes, **extra):
    """A grid followed by the given nodes in a line; extra links/nodes may be added."""
    items = [{'id': 'g', 'type': 'grid', 'params': {'rows': 10, 'cols': 10}}] + list(nodes) + list(extra.get('more', ()))
    links = [{'src': a['id'], 'dst': b['id'], 'input': 0} for a, b in zip(items, items[1:len(nodes) + 1])]
    return {'nodes': items, 'connections': links + list(extra.get('links', ())), 'output': extra.get('output', nodes[-1]['id'])}


def controls(result, name):
    return dict((c[0], c[2]) for c in settings([n for n in result['nodes'] if n['id'] == name][0]))


def expr(name='up', **params):
    return {'id': name, 'type': 'group_expression', 'params': dict({'code': EXPR}, **params)}


class GroupExpressionTests(unittest.TestCase):
    def test_expression_reaches_the_node_under_the_group_name(self):
        result = validate_graph(chain(expr(element='primitive', group_name='Upper'), {'id': 'b', 'type': 'blast', 'params': {'group': 'up'}}))
        made = controls(result, 'up')
        self.assertEqual((made['grouptype'], made['groupname1'], made['snippet1'], made['mergeop1']), ('primitive', 'Upper', EXPR, 'replace'))
        self.assertEqual(controls(result, 'b')['group'], 'Upper')

    def test_expression_needs_user_approval_like_vex(self):
        result = validate_graph(chain(expr()))
        self.assertEqual([n['id'] for n in vex_nodes(result)], ['up'])
        self.assertIn(EXPR, approval_message(result))
        self.assertIn('group expression over each point', approval_message(result))
        self.assertNotEqual(vex_digest(result), vex_digest(validate_graph(chain(expr(element='vertex')))))
        with self.assertRaises(VexNotApproved):
            approve_vex(result, False, True, lambda method, params: {'result': {'action': 'decline'}})
        self.assertEqual(approve_vex(result, True, False, None)['mode'], 'auto_approved_by_server_setting')

    def test_expression_escape_routes_are_refused(self):
        for code in ('', '@P.y > `1`', 's@x == "$HIP"', 'pcwrite("a", "P", @P)', 's@f == "C:/x"'):
            with self.subTest(code=code), self.assertRaises(ValueError):
                validate_graph(chain(expr(code=code)))


class GroupTransferTests(unittest.TestCase):
    def job(self, source_input=1):
        box = {'id': 'bx', 'type': 'box', 'params': {}}
        sel = {'id': 'sel', 'type': 'group_box', 'params': {'element': 'point', 'group_name': 'contact'}}
        tr = {'id': 'tr', 'type': 'group_transfer', 'params': {'group': 'sel', 'distance': .2}}
        return {'nodes': [box, {'id': 'g', 'type': 'grid', 'params': {}}, sel, tr],
                'connections': [{'src': 'g', 'dst': 'sel', 'input': 0}, {'src': 'sel', 'dst': 'tr', 'input': source_input},
                                {'src': 'bx', 'dst': 'tr', 'input': 1 - source_input}], 'output': 'tr'}

    def test_group_of_input_one_is_copied_by_name(self):
        made = controls(validate_graph(self.job()), 'tr')
        self.assertEqual((made['pointgroups'], made['primgroups'], made['thresholddist'], made['threshold']), ('contact', 'contact', .2, 1))

    def test_group_must_come_from_input_one(self):
        with self.assertRaisesRegex(ValueError, 'upstream of input 1'):
            validate_graph(self.job(source_input=0))


class GroupDeleteRenameTests(unittest.TestCase):
    sel = {'id': 'sel', 'type': 'group_box', 'params': {'element': 'point'}}

    def test_delete_and_rename_name_the_group(self):
        result = validate_graph(chain(self.sel, {'id': 'rn', 'type': 'group_rename', 'params': {'group': 'sel', 'group_name': 'Hem'}},
                                      {'id': 'b', 'type': 'blast', 'params': {'group': 'rn'}}))
        self.assertEqual((controls(result, 'rn')['group1'], controls(result, 'rn')['newname1']), ('sel', 'Hem'))
        self.assertEqual(controls(result, 'b')['group'], 'Hem')
        result = validate_graph(chain(self.sel, {'id': 'dl', 'type': 'group_delete', 'params': {'group': 'sel'}}))
        self.assertEqual(controls(result, 'dl')['group1'], 'sel')

    def test_reading_a_deleted_or_renamed_group_is_refused(self):
        for kind, word in (('group_delete', 'deleted'), ('group_rename', 'renamed')):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, word):
                validate_graph(chain(self.sel, {'id': 'x', 'type': kind, 'params': {'group': 'sel'}},
                                     {'id': 'b', 'type': 'blast', 'params': {'group': 'sel'}}))

    def test_rename_cannot_reuse_an_existing_name(self):
        with self.assertRaisesRegex(ValueError, 'made by both'):
            validate_graph(chain(self.sel, {'id': 'rn', 'type': 'group_rename', 'params': {'group': 'sel', 'group_name': 'sel'}}))


class RayOptionTests(unittest.TestCase):
    def job(self, ray=None, after=()):
        nodes = [{'id': 'body', 'type': 'sphere', 'params': {}}, {'id': 'g', 'type': 'grid', 'params': {}},
                 {'id': 'r', 'type': 'ray', 'params': dict(ray or {})}] + list(after)
        links = [{'src': 'g', 'dst': 'r', 'input': 0}, {'src': 'body', 'dst': 'r', 'input': 1}]
        links += [{'src': a['id'], 'dst': b['id'], 'input': 0} for a, b in zip(nodes[2:], nodes[3:])]
        return {'nodes': nodes, 'connections': links, 'output': nodes[-1]['id']}

    def test_defaults_keep_the_earlier_behaviour(self):
        made = controls(validate_graph(self.job()), 'r')
        self.assertEqual((made['dirmethod'], made['scale'], made['bias'], made['maxraydistcheck'], made['newgrp'],
                          made['putdist'], made['reverserays'], made['group']), ('vector', 1., 0., 0, 0, 0, 0, ''))

    def test_options_map_to_houdini(self):
        made = controls(validate_graph(self.job({'dir_from': 'normal', 'scale': .5, 'bias': .01, 'max_distance': .3,
                                                 'reverse_rays': 1, 'put_distance': 1, 'put_normal': 1, 'put_hit_prim': 1,
                                                 'put_hit_uv': 1, 'hit_group': 1, 'group_name': 'hit'})), 'r')
        self.assertEqual((made['dirmethod'], made['scale'], made['bias'], made['maxraydistcheck'], made['maxraydist'],
                          made['reverserays'], made['putdist'], made['putnml'], made['useprimnumattrib'],
                          made['useprimuvwattrib'], made['newgrp'], made['hitgrp']),
                         ('normal', .5, .01, 1, .3, 1, 1, 1, 1, 1, 1, 'hit'))

    def test_hit_group_can_be_read_downstream_only_when_made(self):
        blast = {'id': 'b', 'type': 'blast', 'params': {'group': 'r', 'keep_selected': 1}}
        self.assertEqual(controls(validate_graph(self.job({'hit_group': 1}, [blast])), 'b')['group'], 'r')
        with self.assertRaisesRegex(ValueError, 'without hit_group'):
            validate_graph(self.job({}, [blast]))

    def test_ray_only_the_points_of_a_group(self):
        nodes = [{'id': 'body', 'type': 'sphere', 'params': {}}, {'id': 'g', 'type': 'grid', 'params': {}},
                 {'id': 'hem', 'type': 'group_box', 'params': {'element': 'point'}}, {'id': 'r', 'type': 'ray', 'params': {'group': 'hem'}}]
        links = [{'src': 'g', 'dst': 'hem', 'input': 0}, {'src': 'hem', 'dst': 'r', 'input': 0}, {'src': 'body', 'dst': 'r', 'input': 1}]
        self.assertEqual(controls(validate_graph({'nodes': nodes, 'connections': links, 'output': 'r'}), 'r')['group'], 'hem')


if __name__ == '__main__':
    unittest.main()
