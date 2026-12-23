"""shape_follow: request, fixed subnet and the measurement in plain Python (no Houdini)."""
import ast
import copy
import json
import os
import re
import unittest

import rigid_fit
import shape_follow as follow
from limits import job_seconds
from schema import validate_graph
from sim_spec import inner_nodes
from test_softbody_pins import CUBE, CUBE_FACES


def graph(params=None, rest_rows=9, moved_rows=9):
    ball = lambda name, rows: {'id': name, 'type': 'sphere', 'params': {'rows': rows, 'cols': 12}}
    nodes = [{'id': 'part', 'type': 'box', 'params': {}}, {'id': 'hard', 'type': 'group_box', 'params': {}},
             {'id': 'ends', 'type': 'group_box', 'params': {'element': 'point'}}, ball('rest', rest_rows), ball('moved', moved_rows),
             {'id': 'f', 'type': 'shape_follow', 'params': params or {}}]
    links = [('part', 'hard', 0), ('hard', 'ends', 0), ('ends', 'f', 0), ('rest', 'f', 1), ('moved', 'f', 2)]
    return {'nodes': nodes, 'connections': [dict(zip(('src', 'dst', 'input'), l)) for l in links], 'output': 'f'}


def summary(**changes):
    after = [(x + 1, y, z) for x, y, z in CUBE]
    info = {'id': 'f', 'type': 'shape_follow', 'points': 8, 'surface_points': 108, 'surface_closed': True, 'max_move': 1.,
            'rigid': follow.rigid_report([0] * 4 + [-1] * 4, ['bolt'] * 8, [0] * 8, CUBE, after, after),
            'pins': {'points': 0, 'max_move': 0.}, 'joints': follow.joint_report([0] * 8, [''] * 8, CUBE, after, .001),
            'edges': follow.cloth_report.edges(CUBE_FACES, CUBE, after), 'warnings': [], 'bounds_min': [0, 0, 0],
            'bounds_max': [1, 1, 1]}
    return dict(info, **changes)


class RequestTests(unittest.TestCase):
    def test_network_holds_no_unfilled_names(self):
        value = validate_graph(graph({'rigid_group': 'hard', 'rigid_falloff': .1, 'pin_group': 'ends', 'pin_falloff': .2}))
        nodes = inner_nodes(value['nodes'][-1], False)
        self.assertEqual([n[0] for n in nodes], ['mark', 'weigh', 'field', 'pieces', 'ungroup', 'clean', 'output0'])
        for node in nodes[:4]:
            code = dict((c[0], c[2]) for c in node[2])['snippet']
            self.assertIsNone(re.search(r'\$[A-Z]', code))
            self.assertEqual(code.count('{'), code.count('}'))
            self.assertEqual(code.count('('), code.count(')'))
        self.assertIn('chosen("hard", @ptnum)', dict((c[0], c[2]) for c in nodes[0][2])['snippet'])
        self.assertEqual(value['node_points']['f'], 8)
        self.assertEqual(job_seconds('sop_graph_job', graph()), 240)

    def test_refusals(self):
        for value in (graph({'rigid_falloff': .1}), graph({'pin_falloff': .1}), graph({'rigid_pieces': 'whole'}),
                      graph({'rigid_group': 'part'}), graph({'locality': 0}), graph(moved_rows=10)):
            with self.subTest(value=value['nodes'][-1]), self.assertRaises(ValueError):
                validate_graph(value)
        for counts in ((10, 5001, 5001), (20000, 2001, 2001)):
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                follow.check_inputs(*counts)


class WorkerTests(unittest.TestCase):
    def test_calls_inside_the_worker_fit_their_functions(self):
        # The worker needs Houdini to run, so a call with too many arguments would only show up there.
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'native_worker.py'), encoding='utf-8') as stream:
            tree = ast.parse(stream.read())
        takes = dict((n.name, [a.arg for a in n.args.args]) for n in tree.body if isinstance(n, ast.FunctionDef))
        checked = 0
        for call in ast.walk(tree):
            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id in takes:
                names = takes[call.func.id]
                self.assertLessEqual(len(call.args) + len(call.keywords), len(names), call.func.id)
                for given, name in zip(call.args, names):
                    if isinstance(given, ast.Name) and given.id.endswith('_info'):
                        self.assertEqual(given.id, name)
                checked += 1
        self.assertGreater(checked, 3)


class MotionTests(unittest.TestCase):
    def test_a_rigidly_moved_surface_carries_every_point_with_it(self):
        q = (0., .6, 0., .8)
        move = lambda p: tuple(a + b for a, b in zip(rigid_fit.rotate(q, p), (1., 2., 3.)))
        share, spacing = follow.shares(CUBE, CUBE_FACES)
        self.assertAlmostEqual(sum(share), 8)
        for x in ((.5, .5, .5), (0., 0., 0.), (3., -1., .2)):
            goal = follow.soft_goal(x, CUBE, [move(p) for p in CUBE], share, spacing, 2.)
            self.assertLess(rigid_fit.length(rigid_fit.sub(goal, move(x))), 1e-6)

    def test_a_point_on_the_surface_goes_where_its_surface_point_goes(self):
        moved = CUBE[:7] + [(1.3, 1.3, 1.3)]
        share, spacing = follow.shares(CUBE, CUBE_FACES)
        goal = follow.soft_goal(CUBE[7], CUBE, moved, share, spacing, 2.)
        self.assertLess(rigid_fit.length(rigid_fit.sub(goal, moved[7])), .01)


class ReportTests(unittest.TestCase):
    def test_rigid_pieces_report_their_change_and_misfit(self):
        after = [(x, y * 1.1, z) for x, y, z in CUBE]
        value = follow.rigid_report([0] * 8, ['a'] * 8, [0] * 8, CUBE, CUBE, after)
        self.assertAlmostEqual(value['max_distance_change'], .1)
        self.assertAlmostEqual(value['pieces'][0]['max_misfit'], .1)

    def test_joints_give_the_gap_before_and_after(self):
        before = CUBE + [(x + 1, y, z) for x, y, z in CUBE]
        after = CUBE + [(x + 1.02, y, z) for x, y, z in CUBE]
        value = follow.joint_report([0] * 8 + [1] * 8, ['a'] * 8 + [''] * 8, before, after, .001)
        self.assertEqual(value['joints'], [{'parts': ['a', 'part1'], 'pairs': 4, 'max_gap_start': 0., 'max_gap_end': .02}])
        info = summary(joints=value)
        self.assertEqual(follow.warnings(info, .001), ['joint_opened'])

    def test_summary_is_checked(self):
        request = json.dumps(graph({'rigid_group': 'hard'}))
        good = summary()
        self.assertEqual(follow.verified_follows(request, {'shape_follows': [good]}), [good])
        for change in ({'id': 'x'}, {'points': 0}, {'warnings': ['joint_opened']}, {'extra': 1}, {'surface_points': 6000},
                       {'pins': {'points': 3, 'max_move': 0.}}, {'rigid': dict(good['rigid'], count=2)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                follow.verified_follows(request, {'shape_follows': [dict(copy.deepcopy(good), **change)]})
        self.assertIsNone(follow.verified_follows(json.dumps({'nodes': []}), {}))
        with self.assertRaises(ValueError):
            follow.verified_follows(json.dumps({'nodes': []}), {'shape_follows': [good]})

    def test_the_worker_reason_reaches_the_reply(self):
        reason = 'shape_follow node f: pin_group ends holds no points'
        self.assertEqual(follow.worker_follow_error('Traceback\nValueError: %s\n' % reason), reason)
        self.assertIsNone(follow.worker_follow_error('ValueError: other'))


if __name__ == '__main__':
    unittest.main()
