"""sim_cloth pin_group and keep_attributes (no Houdini; a grid and a group box)."""
import unittest

from schema import validate_graph
from sim_spec import inner_nodes


def graph(cloth=None, group_first=True):
    nodes = [{'id': 'g', 'type': 'grid', 'params': {'rows': 10, 'cols': 10}},
             {'id': 'top', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 0, 4.5], 'size': [12, 1, 1]}},
             {'id': 'c', 'type': 'sim_cloth', 'params': dict({'pin_group': 'top', 'self_collisions': 0}, **(cloth or {}))}]
    links = [{'src': 'g', 'dst': 'top', 'input': 0}, {'src': 'top', 'dst': 'c', 'input': 0}]
    if not group_first:
        links = [{'src': 'g', 'dst': 'c', 'input': 0}, {'src': 'c', 'dst': 'top', 'input': 0}]
    return {'nodes': nodes, 'connections': links, 'output': 'c' if group_first else 'top'}


def cloth(result):
    return [n for n in result['nodes'] if n['id'] == 'c'][0]


class ClothPinTests(unittest.TestCase):
    def test_pins_come_before_the_cloth_constraints(self):
        item = cloth(validate_graph(graph({'keep_attributes': 'boneCapture name'})))
        nodes = inner_nodes(item, False)
        names = [n[0] for n in nodes]
        self.assertEqual(names[:3], ['pin_points', 'pin', 'cloth'])
        self.assertEqual(dict((n[0], n[3]) for n in nodes)['cloth'], [(0, 'pin', 0)])
        clean = dict((c[0], c[2]) for c in dict((n[0], n[2]) for n in nodes)['clean'])
        self.assertEqual(clean['ptdel'], '* ^N ^uv ^Cd ^boneCapture ^name')

    def test_without_pins_nothing_changes(self):
        item = cloth(validate_graph(graph({'pin_group': ''})))
        names = [n[0] for n in inner_nodes(item, False)]
        self.assertNotIn('pin', names)
        self.assertEqual(dict((c[0], c[2]) for c in dict((n[0], n[2]) for n in inner_nodes(item, False))['clean'])['ptdel'],
                         '* ^N ^uv ^Cd')

    def test_stopped_is_never_kept(self):
        item = cloth(validate_graph(graph({'keep_attributes': 'stopped boneCapture'})))
        clean = dict((n[0], n[2]) for n in inner_nodes(item, False))['clean']
        self.assertEqual(dict((c[0], c[2]) for c in clean)['ptdel'], '* ^N ^uv ^Cd ^boneCapture')

    def test_refusals(self):
        for params, group_first in (({'self_collisions': 1}, True), ({}, False), ({'pin_group': 'g'}, True),
                                    ({'keep_attributes': 'a*'}, True), ({'keep_attributes': 'a  b'}, True),
                                    ({'keep_attributes': ' '.join('a%d' % i for i in range(9))}, True)):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params, group_first))


if __name__ == '__main__':
    unittest.main()
