"""sim_cloth attach, stitch, drape and Post-Process (no Houdini; grids, a sphere collider and group boxes)."""
import json
import unittest

from schema import validate_graph
from sim_spec import inner_nodes, verified_simulations
from test_sim import cloth_summary

GROUPS = {'top': [0, 0, 4.5], 'left': [-4.5, 0, 0], 'right': [4.5, 0, 0]}


def graph(cloth=None, collider=True, rows=10, cols=10):
    nodes = [{'id': 'g', 'type': 'grid', 'params': {'rows': rows, 'cols': cols}}]
    links, last = [], 'g'
    for name, center in sorted(GROUPS.items()):
        nodes.append({'id': name, 'type': 'group_box', 'params': {'element': 'point', 'center': center, 'size': [12, 1, 1]}})
        links.append({'src': last, 'dst': name, 'input': 0})
        last = name
    if collider:
        nodes.append({'id': 'body', 'type': 'sphere', 'params': {}})
        links.append({'src': 'body', 'dst': 'c', 'input': 1})
    nodes.append({'id': 'c', 'type': 'sim_cloth', 'params': cloth or {}})
    links.append({'src': last, 'dst': 'c', 'input': 0})
    return {'nodes': nodes, 'connections': links, 'output': 'c'}


def cloth(result):
    return [n for n in result['nodes'] if n['id'] == 'c'][0]


def network(params, collider=True):
    item = cloth(validate_graph(graph(params, collider)))
    return item, dict((n[0], n) for n in inner_nodes(item, collider)), [n[0] for n in inner_nodes(item, collider)]


class AttachStitchTests(unittest.TestCase):
    def test_attach_holds_the_group_to_the_collider(self):
        item, nodes, names = network({'attach_group': 'top'})
        self.assertEqual(names[:4], ['attach_points', 'cloth', 'attach', 'solver'])
        self.assertEqual(nodes['attach_points'][3], [(0, 'IN', 0)])
        self.assertIn(('group1', 'text', 'top'), nodes['attach_points'][2])
        self.assertEqual(nodes['attach'][3], [(0, 'cloth', 0), (1, 'cloth', 1), (2, 'IN', 1)])
        self.assertIn(('constrainttype', 'menu', 'attach'), nodes['attach'][2])
        self.assertIn(('group', 'text', 'top'), nodes['attach'][2])
        self.assertEqual(nodes['solver'][3], [(0, 'attach', 0), (1, 'attach', 1), (2, 'IN', 1)])
        self.assertFalse(any(c[0] in ('maxdistcheck', 'maxdist') for c in nodes['attach'][2]))

    def test_stitch_ties_two_groups(self):
        item, nodes, names = network({'stitch_group': 'left', 'stitch_target': 'right', 'stitch_rest_scale': 0})
        self.assertEqual(names[:5], ['stitch_points', 'stitch_target_points', 'cloth', 'stitch', 'solver'])
        self.assertEqual(nodes['cloth'][3], [(0, 'stitch_target_points', 0)])
        self.assertEqual(nodes['stitch'][3], [(0, 'cloth', 0), (1, 'cloth', 1)])
        for control in (('constrainttype', 'menu', 'stitch'), ('group', 'text', 'left'), ('targetgroup', 'text', 'right'),
                        ('stretchrestscale', 'scalar', 0.0)):
            self.assertIn(control, nodes['stitch'][2])

    def test_pins_attach_and_stitch_chain_in_order(self):
        item, nodes, names = network({'pin_group': 'top', 'self_collisions': 0, 'attach_group': 'left',
                                      'stitch_group': 'left', 'stitch_target': 'right'})
        self.assertEqual(names[:9], ['pin_points', 'pin', 'attach_points', 'stitch_points', 'stitch_target_points',
                                     'cloth', 'attach', 'stitch', 'solver'])
        self.assertEqual(nodes['attach_points'][3], [(0, 'pin', 0)])
        self.assertEqual(nodes['stitch'][3], [(0, 'attach', 0), (1, 'attach', 1)])

    def test_refusals(self):
        cases = [({'attach_group': 'top'}, False), ({'stitch_group': 'left'}, True), ({'stitch_target': 'right'}, True),
                 ({'stitch_group': 'left', 'stitch_target': 'left'}, True), ({'stitch_rest_scale': 0.5}, True),
                 ({'stitch_group': 'left', 'stitch_target': 'right', 'stitch_rest_scale': 1.5}, True),
                 ({'attach_group': 'g'}, True), ({'attach_group': 'nope'}, True)]
        for params, collider in cases:
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params, collider))


class DrapeAndPostTests(unittest.TestCase):
    def test_drape_replaces_the_solver(self):
        item, nodes, names = network({'drape': 1})
        self.assertEqual(nodes['solver'][1], 'vellumdrape')
        self.assertIn(('doselfcollisions', 'scalar', 1), nodes['solver'][2])
        self.assertEqual(network({})[1]['solver'][1], 'vellumsolver')

    def test_without_post_process_nothing_changes(self):
        names = network({}, collider=False)[2]
        self.assertEqual(names, ['cloth', 'solver', 'at_frame', 'clean', 'output0'])

    def test_post_process_on_the_end_frame(self):
        item, nodes, names = network({'subdivide': 'catmull', 'subdivide_depth': 2, 'smooth': 0.1, 'thicken': 1.5})
        self.assertEqual(names[-7:], ['at_frame', 'lower', 'end_check', 'post', 'post_normals', 'clean', 'output0'])
        self.assertEqual(nodes['end_check'][3], [(0, 'at_frame', 0), (1, 'lower', 0)])
        self.assertEqual(nodes['post'][3], [(0, 'at_frame', 0)])
        for control in (('subdivide', 'menu', 'catmull'), ('depth', 'scalar', 2), ('spatialblur', 'scalar', 0.1),
                        ('doextrude', 'scalar', 1), ('extrude_scale', 'scalar', 1.5)):
            self.assertIn(control, nodes['post'][2])
        self.assertIn(('type', 'menu', 'typevertex'), nodes['post_normals'][2])
        self.assertEqual(nodes['clean'][3], [(0, 'post_normals', 0)])
        smooth_only = network({'smooth': 0.2})[1]['post'][2]
        self.assertIn(('doextrude', 'scalar', 0), smooth_only)
        self.assertIn(('subdivide', 'menu', 'none'), smooth_only)

    def test_post_process_projects_its_growth(self):
        cases = (({}, 100), ({'smooth': 1}, 100), ({'subdivide': 'loop'}, 600),
                 ({'subdivide': 'catmull', 'subdivide_depth': 2}, 3600), ({'thicken': 1}, 300),
                 ({'subdivide': 'catmull', 'thicken': 1}, 1800))
        for params, points in cases:
            with self.subTest(params=params):
                self.assertEqual(validate_graph(graph(params))['node_points']['c'], points)

    def test_post_refusals(self):
        cases = [({'subdivide_depth': 2}, 10), ({'subdivide': 'bilinear'}, 10), ({'subdivide_depth': 3, 'subdivide': 'loop'}, 10),
                 ({'thicken': 5}, 10), ({'smooth': -1}, 10), ({'drape': 2}, 10),
                 ({'subdivide': 'catmull', 'subdivide_depth': 2, 'thicken': 1}, 30)]
        for params, size in cases:
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params, rows=size, cols=size))

    def test_summary_points_may_grow_up_to_the_bound(self):
        request = json.dumps(graph({'subdivide': 'catmull', 'thicken': 1}))
        info = dict(cloth_summary(), **{'id': 'c', 'type': 'sim_cloth', 'frame': 48, 'points': 4000 * 18,
                'bounds_min': [-1, 0, -1], 'bounds_max': [1, 1, 1]})
        self.assertEqual(verified_simulations(request, {'simulations': [info]}), [info])
        info['points'] = 4000 * 18 + 1
        with self.assertRaises(ValueError):
            verified_simulations(request, {'simulations': [info]})
        with self.assertRaises(ValueError):
            verified_simulations(json.dumps(graph({})), {'simulations': [dict(info, points=4001)]})


if __name__ == '__main__':
    unittest.main()
