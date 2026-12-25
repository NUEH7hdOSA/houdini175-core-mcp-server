"""Chosen group names (group_name) and how group references resolve to them (no Houdini)."""
import unittest

from schema import validate_graph
from sim_spec import inner_nodes
from sop_controls import settings


def job(box=None, extra=(), links=(), output='b'):
    nodes = [{'id': 'g', 'type': 'grid', 'params': {'rows': 10, 'cols': 10}},
             {'id': 'top', 'type': 'group_box', 'params': dict({'element': 'point', 'center': [0, 0, 4.5], 'size': [12, 1, 1]}, **(box or {}))},
             {'id': 'b', 'type': 'blast', 'params': {'group': 'top'}}] + list(extra)
    return {'nodes': nodes, 'connections': [{'src': 'g', 'dst': 'top', 'input': 0}, {'src': 'top', 'dst': 'b', 'input': 0}] + list(links),
            'output': output}


def node(result, name):
    return [n for n in result['nodes'] if n['id'] == name][0]


class GroupNameTests(unittest.TestCase):
    def test_default_name_is_the_node_id(self):
        result = validate_graph(job())
        self.assertEqual(dict((c[0], c[2]) for c in settings(node(result, 'top')))['groupname'], 'top')
        self.assertEqual(node(result, 'b')['params']['group'], 'top')

    def test_chosen_name_reaches_the_maker_and_every_reader(self):
        result = validate_graph(job({'group_name': 'Pin_Top'}))
        self.assertEqual(dict((c[0], c[2]) for c in settings(node(result, 'top')))['groupname'], 'Pin_Top')
        self.assertEqual(dict((c[0], c[2]) for c in settings(node(result, 'b')))['group'], 'Pin_Top')

    def test_simulation_pins_use_the_chosen_name(self):
        cloth = {'id': 'c', 'type': 'sim_cloth', 'params': {'pin_group': 'top', 'self_collisions': 0}}
        graph = job({'group_name': 'collar'}, [cloth], [{'src': 'top', 'dst': 'c', 'input': 0}], 'c')
        graph['nodes'] = [n for n in graph['nodes'] if n['id'] != 'b']
        graph['connections'] = [l for l in graph['connections'] if l['dst'] != 'b']
        item = node(validate_graph(graph), 'c')
        self.assertEqual(item['params']['pin_group'], 'collar')
        self.assertIn('collar', repr(inner_nodes(item, False)))

    def test_names_must_be_plain_and_unique(self):
        for bad in ('1abc', 'a b', 'a*', '@P', 'x' * 49, 'a`b', '$F'):
            with self.assertRaises(ValueError):
                validate_graph(job({'group_name': bad}))
        twin = {'id': 'other', 'type': 'group_normal', 'params': {'group_name': 'top'}}
        with self.assertRaisesRegex(ValueError, 'made by both'):
            validate_graph(job(None, [twin], [{'src': 'b', 'dst': 'other', 'input': 0}], 'other'))


if __name__ == '__main__':
    unittest.main()
