"""Pin strength, light proxy, sim_solver layers, the cloth report and the group counts of the estimate (no Houdini)."""
import copy
import io
import json
import os
import re
import unittest
from collections import UserString

import cloth_report
import cloth_vex
from group_preview import count
from production_adapter import sop_estimate
from recipes import EXAMPLES
from schema import validate_graph, validate_sop_request
from sim_spec import MAX_LAYER_WORK, inner_nodes, solver_steps


def graph(kind='sim_cloth', params=None, lower=False, rest=False, rows=10, cols=8):
    """grid 7 x 9 m with one point per metre, its first row (z = -4.5) in group top."""
    nodes = [{'id': 'g', 'type': 'grid', 'params': {'size': [7, 9], 'rows': rows, 'cols': cols}},
             {'id': 'top', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 0, -4.5], 'size': [8, 1, .5]}},
             {'id': 'body', 'type': 'box', 'params': {}},
             {'id': 'c', 'type': kind, 'params': dict({'self_collisions': 0} if kind == 'sim_cloth' else {}, **(params or {}))}]
    links = [{'src': 'g', 'dst': 'top', 'input': 0}, {'src': 'top', 'dst': 'c', 'input': 0}]
    if lower:
        links.append({'src': 'body', 'dst': 'c', 'input': 1})
    else:
        del nodes[2]
    if rest:
        links.append({'src': 'g', 'dst': 'c', 'input': 2})
    return {'nodes': nodes, 'connections': links, 'output': 'c'}


def network(kind, params, lower=False, rest=False):
    value = validate_graph(graph(kind, params, lower, rest))
    item = [n for n in value['nodes'] if n['id'] == 'c'][0]
    nodes = inner_nodes(item, lower, rest)
    return item, dict((n[0], n) for n in nodes), [n[0] for n in nodes]


def snippet(node):
    return dict((c[0], c[2]) for c in node[2])['snippet']


class PinStrengthTests(unittest.TestCase):
    def test_partly_held_points_get_soft_pins_scaled_by_their_strength(self):
        item, nodes, names = network('sim_cloth', {'pin_group': 'top', 'pin_falloff': .5})
        self.assertEqual(names[:7], ['pin_points', 'hold', 'soft_points', 'cloth', 'soft_pins', 'soften', 'solver'])
        self.assertIn(('pintype', 'menu', 'soft'), nodes['soft_pins'][2])
        self.assertEqual(nodes['soften'][3], [(0, 'soft_pins', 1), (1, 'soft_pins', 0)])
        self.assertEqual(nodes['solver'][3], [(0, 'soft_pins', 0), (1, 'soften', 0)])
        self.assertIn('inpointgroup(0, "top", @ptnum)', snippet(nodes['hold']))

    def test_an_attribute_alone_is_enough(self):
        item, nodes, names = network('sim_cloth', {'pin_strength': 'grip'}, lower=True)
        self.assertEqual(names[:2], ['hold', 'soft_points'])
        self.assertIn('point(0, "grip", @ptnum)', snippet(nodes['hold']))
        self.assertEqual(nodes['solver'][3], [(0, 'soft_pins', 0), (1, 'soften', 0), (2, 'IN', 1)])

    def test_plain_pins_keep_their_network(self):
        self.assertEqual(network('sim_cloth', {'pin_group': 'top'})[2][:4], ['pin_points', 'pin', 'cloth', 'solver'])

    def test_refusals(self):
        for params in ({'pin_falloff': .5}, {'pin_strength': 'grip', 'self_collisions': 1}, {'pin_strength': 'a b'},
                       {'pin_strength': 'a"); removepoint(0, 0); //'}, {'pin_group': 'top', 'pin_falloff': 6}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params=params))


class ProxyTests(unittest.TestCase):
    def test_the_proxy_is_solved_and_every_input_point_follows(self):
        item, nodes, names = network('sim_cloth', {'pin_group': 'top', 'proxy_points': 60}, lower=True)
        self.assertEqual(names, ['pin_points', 'pin', 'ids', 'parts', 'triangles', 'proxy', 'snap', 'swap', 'split', 'cloth', 'solver', 'at_frame',
                                 'turn', 'spread', 'lower', 'end_check', 'clean', 'output0'])
        self.assertEqual(nodes['cloth'][3], [(0, 'split', 0)])
        self.assertEqual(nodes['spread'][3], [(0, 'parts', 0), (1, 'split', 0), (2, 'turn', 0)])
        self.assertEqual(nodes['end_check'][3], [(0, 'spread', 0), (1, 'lower', 0)])
        self.assertEqual(nodes['clean'][3], [(0, 'spread', 0)])
        self.assertIn(('ptdel', 'text', '* ^N ^uv ^Cd ^cloth_src ^cloth_weight'), nodes['clean'][2])
        self.assertIn(('finalcount', 'scalar', 60), nodes['proxy'][2])

    def test_the_proxy_keeps_holds_and_groups(self):
        code = snippet(network('sim_cloth', {'pin_group': 'top', 'pin_falloff': 2, 'proxy_points': 60, 'attach_group': 'top'},
                               lower=True)[1]['snap'])
        for line in ('f@sim_hold = point(1, "sim_hold", near);', 'i@stopped = point(1, "stopped", near);',
                     'i@group_top = inpointgroup(1, "top", near);'):
            self.assertIn(line, code)
        plain = snippet(network('sim_cloth', {'proxy_points': 60})[1]['snap'])
        self.assertNotIn('stopped', plain)

    def test_text_of_another_type_goes_into_the_code_as_it_is(self):
        # As unicode in the Python 2.7 worker: not a str there, and its repr would be a VEX syntax error.
        class Text(UserString):
            def __repr__(self):
                return "u'%s'" % self.data
        self.assertEqual(cloth_vex._fill('$A = $B;', A=Text('x'), B=.5), 'x = 0.5;')

    def test_the_limits_count_the_proxy(self):
        big = graph(params={'proxy_points': 2000, 'frame': 60}, rows=64, cols=64)
        self.assertEqual(validate_graph(big)['node_points']['c'], 4096)
        for params in ({}, {'proxy_points': 2000, 'frame': 100}, {'proxy_points': 20},
                       {'proxy_points': 2000, 'frame': 60, 'thicken': 1}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params=params, rows=64, cols=64))


class GuideTests(unittest.TestCase):
    def test_the_guide_shows_the_example_request_as_it_is(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'LAYERED_CLOTH.md')
        with io.open(path, encoding='utf-8') as stream:
            shown = stream.read().split('```json')[1].split('```')[0]
        self.assertEqual(json.loads(shown), EXAMPLES['cloth_layer']['request'])


class RefusalTests(unittest.TestCase):
    def test_the_worker_reason_reaches_the_reply(self):
        from production_adapter import failure_text
        from sim_spec import worker_sim_error
        reason = 'simulation node c: c pin_group top holds no points'
        self.assertEqual(worker_sim_error('Traceback\n  File "x"\nValueError: %s\n' % reason), reason)
        for other in ('', None, 'ValueError: other', 'KeyError: simulation node c: x'):
            self.assertIsNone(worker_sim_error(other))
        failure = RuntimeError('stopped')
        failure.job_id, failure.sim_error, failure.native_delivery_failed = '0' * 32, reason, True
        self.assertIn(reason, failure_text(failure))


class LayerTests(unittest.TestCase):
    def test_without_the_new_parameters_nothing_changes(self):
        item, nodes, names = network('sim_solver', {})
        self.assertEqual(names, ['solver', 'at_frame', 'clean', 'output0'])
        self.assertEqual([s[0] for s in solver_steps(item)], ['step', 'relax', 'push'])

    def test_lower_layer_rest_shape_and_pins(self):
        item, nodes, names = network('sim_solver', {'pin_group': 'top', 'stretch_iterations': 8, 'frame': 5}, True, True)
        self.assertEqual(names, ['pin_points', 'pin', 'hold', 'rest', 'lower', 'solver', 'at_frame', 'end_check', 'clean', 'output0'])
        self.assertEqual(nodes['rest'][3], [(0, 'hold', 0), (1, 'IN', 2)])
        self.assertIn('point(1, "P", @ptnum)', snippet(nodes['rest']))
        self.assertEqual(nodes['solver'][3], [(0, 'rest', 0), (1, 'lower', 0)])
        layer = solver_steps(item, True)[-1]
        self.assertEqual(layer[3], [(0, 'push', 0), (1, 'Prev_Frame', 0), (2, 'Input_2', 0)])
        self.assertIn('it < max(8, 1)', snippet(layer))

    def test_without_input_two_the_start_is_the_rest_shape(self):
        item, nodes, names = network('sim_solver', {'stretch_iterations': 3})
        self.assertEqual(snippet(nodes['rest']), 'v@sim_rest = @P;\n')
        self.assertIn('if (0) for (int i = 0; i < n; i++) if (w[i] > 0)', snippet(solver_steps(item)[-1]))

    def test_refusals(self):
        other = graph('sim_solver', {'stretch_iterations': 3}, rest=True)
        other['nodes'].insert(0, {'id': 'small', 'type': 'grid', 'params': {'rows': 3, 'cols': 3}})
        other['connections'][-1]['src'] = 'small'
        points = 64 * 64
        for value in (graph('sim_solver', {}, rest=True), other,
                      graph('sim_solver', {'stretch_iterations': 50, 'frame': MAX_LAYER_WORK // points // 50 + 1}, rows=64, cols=64)):
            with self.subTest(value=value['nodes'][-1]), self.assertRaises(ValueError):
                validate_graph(value)

    def test_codes_hold_no_unfilled_names(self):
        p = validate_graph(graph('sim_solver', {'pin_group': 'top', 'pin_falloff': .1}, True))['nodes'][-1]['params']
        for code in (cloth_vex.strength_code(p), cloth_vex.layer_code(p, True), cloth_vex.check_code(.01, .05),
                     cloth_vex.spread_code(True), cloth_vex.rest_code(False), cloth_vex.TURN, cloth_vex.LOWER, cloth_vex.SOFTEN,
                     cloth_vex.snap_code(dict(p, attach_group='top'))):
            self.assertIsNone(re.search(r'\$[A-Z]', code))
            self.assertEqual(code.count('{'), code.count('}'))


class ReportTests(unittest.TestCase):
    SQUARE = [(0., 0., 0.), (1., 0., 0.), (1., 0., 1.), (0., 0., 1.)]

    def test_pins_are_counted_by_strength(self):
        moved = [(0., 0., 0.), (1., .2, 0.), (1., .4, 1.), (0., 9., 1.)]
        value = cloth_report.pins([1., .55, .25, 0.], self.SQUARE, moved)
        self.assertEqual((value['fixed'], value['partial'], value['free']), (1, 2, 1))
        self.assertEqual(value['strength_histogram'], [1, 0, 1, 0, 0, 1, 0, 0, 0, 1])
        self.assertEqual((value['fixed_max_move'], value['partial_max_move'], value['partial_mean_move']), (0, .4, .3))

    def test_edges_against_the_rest_shape(self):
        longer = [(x * 1.1, y, z * .8) for x, y, z in self.SQUARE]
        value = cloth_report.edges([[0, 1, 2, 3]], self.SQUARE, longer)
        self.assertEqual(value, {'count': 4, 'max_stretch': .1, 'max_shrink': .2, 'mean_change': .15, 'over_5_percent': 1})

    def test_motion_tells_whether_it_settled(self):
        up = lambda d: [(x, y + d, z) for x, y, z in self.SQUARE]
        value = cloth_report.motion([(8, up(0)), (9, up(.01)), (10, up(.011))])
        self.assertEqual((value['frames'], value['max_speed'], value['settled']), ([9, 10], [.24, .024], True))
        self.assertFalse(cloth_report.motion([(9, up(0)), (10, up(.01))])['settled'])

    def test_seams_between_parts(self):
        rest = self.SQUARE + [(1., 0., 0.), (2., 0., 0.), (2., 0., 1.), (1., 0., 1.)]
        faces = [[0, 1, 2, 3], [4, 5, 6, 7]]
        parts = cloth_report.part_of_points(9, faces)
        self.assertEqual(parts, [0] * 4 + [1] * 4 + [-1])
        end = [p if i < 4 else (p[0] + .03, p[1], p[2]) for i, p in enumerate(rest)]
        value = cloth_report.seams(parts, rest + [(9., 9., 9.)], end + [(9., 9., 9.)], .001, .01)
        self.assertEqual(value, {'parts': 2, 'pairs': 2, 'max_gap': .03, 'mean_gap': .03, 'opened': 2})
        self.assertEqual(cloth_report.proxy(parts[:8], [0, 2, 5], [0, .002])['parts'],
                         [{'points': 4, 'proxy_points': 2}, {'points': 4, 'proxy_points': 1}])

    def test_a_broken_shape_is_named(self):
        from test_sim import cloth_summary
        report = copy.deepcopy(cloth_summary()['cloth'])
        self.assertEqual(cloth_report.warnings(report), [])
        report['edges']['max_stretch'] = 59.9
        report['contacts'].update(crossings=3, points_inside=0, collider_points=0, min_gap=.1)
        self.assertFalse(cloth_report.valid_report(report, 48))
        report['warnings'] = ['edge_stretched_over_50_percent', 'cuts_into_collider']
        self.assertTrue(cloth_report.valid_report(report, 48))

    def test_a_changed_report_is_refused(self):
        from test_sim import cloth_summary
        good = cloth_summary()['cloth']
        self.assertTrue(cloth_report.valid_report(good, 48))
        self.assertFalse(cloth_report.valid_report(good, 47))
        for key, part in (('pins', {'fixed': 5}), ('edges', {'max_stretch': float('nan')}), ('motion', {'settled': 1}),
                          ('contacts', {'crossings': 0}), ('contacts', {'ground_points': None}), ('seams', {'opened': 1}),
                          ('proxy', {'points': 1})):
            bad = copy.deepcopy(good)
            bad[key] = dict(bad[key] or {}, **part)
            with self.subTest(key=key, part=part):
                self.assertFalse(cloth_report.valid_report(bad, 48))


class GroupCountTests(unittest.TestCase):
    def counted(self, value, key='pin_group'):
        return sop_estimate(value)['simulations'][0]['group_points'][key]

    def test_a_box_over_a_grid_is_counted(self):
        self.assertEqual(self.counted(graph(params={'pin_group': 'top'})), {'points': 8, 'of': 80})
        self.assertEqual(self.counted(graph('sim_solver', {'pin_group': 'top'})), {'points': 8, 'of': 80})

    def test_an_empty_group_gives_a_hint(self):
        value = graph(params={'pin_group': 'top'})
        value['nodes'][1]['params']['center'] = [0, 5, 0]
        hints = sop_estimate(value)['hints']
        self.assertEqual([h['path'] for h in hints], ['nodes[2].params.pin_group'])

    def test_points_on_the_box_edge_are_named(self):
        value = graph(params={'pin_group': 'top'})
        value['nodes'][1]['params'].update(center=[0, 0, -4], size=[8, 1, 1])
        self.assertEqual(self.counted(value)['on_the_box_edge'], 16)

    def test_transforms_merges_and_combinations(self):
        nodes = [{'id': 'g', 'type': 'grid', 'params': {'size': [2, 2], 'rows': 3, 'cols': 3}},
                 {'id': 'turn', 'type': 'xform', 'params': {'rotate': [90, 0, 0], 'translate': [0, 5, 0]}},
                 {'id': 'b', 'type': 'box', 'params': {}}, {'id': 'both', 'type': 'merge', 'params': {}},
                 {'id': 'high', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 6, 0], 'size': [9, .1, 9]}},
                 {'id': 'every', 'type': 'group_every', 'params': {'element': 'points', 'every': 2}},
                 {'id': 'either', 'type': 'group_combine', 'params': {'a': 'high', 'b': 'every', 'operation': 'or'}},
                 {'id': 'c', 'type': 'sim_cloth', 'params': {'self_collisions': 0, 'pin_group': 'either'}}]
        links = [('g', 'turn', 0), ('turn', 'both', 0), ('b', 'both', 1), ('both', 'high', 0), ('high', 'every', 0),
                 ('every', 'either', 0), ('either', 'c', 0)]
        value = {'nodes': nodes, 'connections': [dict(zip(('src', 'dst', 'input'), l)) for l in links], 'output': 'c'}
        checked = validate_graph(value)
        node = checked['nodes'][-1]
        self.assertEqual(count(checked, node, 'high'), {'points': 3, 'of': 17})
        self.assertEqual(count(checked, node, 'every'), {'points': 9, 'of': 17})
        self.assertEqual(count(checked, node, 'either')['points'], 10)

    def test_the_reason_is_given_when_only_houdini_can_tell(self):
        value = copy.deepcopy(EXAMPLES['cloth_layer']['request'])
        answer = self.counted(value)
        self.assertIsNone(answer['points'])
        self.assertIn('Houdini', answer['reason'])
        wide = graph(params={'pin_group': 'top'})
        wide['nodes'][1]['params']['element'] = 'primitive'
        self.assertIn('primitives', self.counted(wide)['reason'])

    def test_the_example_is_a_valid_request(self):
        validate_sop_request(copy.deepcopy(EXAMPLES['cloth_layer']['request']))


if __name__ == '__main__':
    unittest.main()
