"""Pins on sim_softbody and its body report: volume, folded faces, crossings, struts (no Houdini)."""
import copy
import io
import json
import os
import unittest

import body_report
import cloth_report
import rigid_fit
from production_adapter import sop_estimate
from schema import validate_graph
from sim_spec import inner_nodes, verified_simulations

CUBE = [(x, y, z) for x in (0., 1.) for y in (0., 1.) for z in (0., 1.)]
# Clockwise seen from outside, as in Houdini.
CUBE_FACES = [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]]


def graph(params=None, **outer):
    nodes = [{'id': 'ball', 'type': 'sphere', 'params': {'center': [0, 2, 0], 'rows': 9, 'cols': 12}},
             {'id': 'top', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 2.5, 0], 'size': [1, .3, 1]}},
             {'id': 'body', 'type': 'sim_softbody', 'params': dict({'self_collisions': 0}, **(params or {}))}]
    return dict({'nodes': nodes, 'connections': [{'src': 'ball', 'dst': 'top', 'input': 0},
                                                 {'src': 'top', 'dst': 'body', 'input': 0}], 'output': 'body'}, **outer)


def network(params, collider=False):
    item = validate_graph(graph(params))['nodes'][-1]
    nodes = inner_nodes(item, collider)
    return dict((n[0], n) for n in nodes), [n[0] for n in nodes]


class PinTests(unittest.TestCase):
    def test_held_points_come_before_the_skin_and_the_struts(self):
        nodes, names = network({'interior': 'struts', 'pin_group': 'top'})
        self.assertEqual(names, ['pin_points', 'pin', 'cloth', 'struts', 'solver', 'at_frame', 'clean', 'output0'])
        self.assertEqual(nodes['cloth'][3], [(0, 'pin', 0)])
        self.assertEqual(nodes['solver'][3], [(0, 'struts', 0), (1, 'struts', 1)])
        self.assertIn(('doselfcollisions', 'scalar', 0), nodes['solver'][2])

    def test_strengths_add_soft_pins_after_the_struts(self):
        for interior in ('struts', 'pressure'):
            nodes, names = network({'interior': interior, 'pin_group': 'top', 'pin_falloff': .2}, True)
            self.assertEqual(names[:8], ['pin_points', 'hold', 'soft_points', 'cloth', interior, 'soft_pins', 'soften', 'solver'])
            self.assertEqual(nodes['soft_pins'][3], [(0, interior, 0), (1, interior, 1)])
            self.assertEqual(nodes['solver'][3], [(0, 'soft_pins', 0), (1, 'soften', 0), (2, 'IN', 1)])
            self.assertEqual(nodes['body_check'][3], [(0, 'at_frame', 0), (1, 'lower', 0)])

    def test_attributes_are_carried(self):
        clean = dict((c[0], c[2]) for c in network({'keep_attributes': 'boneCapture'})[0]['clean'][2])
        self.assertEqual(clean['ptdel'], '* ^N ^uv ^Cd ^boneCapture')

    def test_refusals(self):
        for params in ({'pin_group': 'top', 'self_collisions': 1}, {'pin_strength': 'grip', 'self_collisions': 1},
                       {'pin_falloff': .1}, {'pin_group': 'ball'}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(graph(params))

    def test_the_estimate_counts_the_group(self):
        value = sop_estimate(graph({'pin_group': 'top'}))['simulations'][0]
        self.assertIn('pin_group', value['group_points'])
        self.assertIn('pin_group', value['groups_checked'])


class GuideTests(unittest.TestCase):
    def test_the_guide_shows_the_example_request_as_it_is(self):
        from recipes import EXAMPLES
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'CLOSED_BODY.md')
        with io.open(path, encoding='utf-8') as stream:
            shown = stream.read().split('```json')[1].split('```')[0]
        self.assertEqual(json.loads(shown), EXAMPLES['body_hang']['request'])


class BodyTests(unittest.TestCase):
    PARTS = [0] * 8

    def scaled(self, x=1., y=1., z=1.):
        return [(a * x, b * y, c * z) for a, b, c in CUBE]

    def test_volume_is_positive_outward_and_follows_the_shape(self):
        self.assertTrue(body_report.is_closed(CUBE_FACES))
        value = body_report.volume(CUBE_FACES, CUBE, self.scaled(y=.5), self.PARTS)
        self.assertEqual(value, {'start': 1, 'end': .5, 'ratio': .5, 'parts': 1, 'smallest_part_ratio': .5})
        self.assertEqual(body_report.volume(CUBE_FACES, CUBE, self.scaled(y=-1), self.PARTS)['ratio'], -1)
        self.assertIsNone(body_report.volume(CUBE_FACES[1:], CUBE, CUBE, self.PARTS))

    def test_a_turned_body_has_no_turned_faces(self):
        half = [(-x, y, -z) for x, y, z in CUBE]
        self.assertEqual(body_report.face_changes(CUBE_FACES, CUBE, half, self.PARTS),
                         {'count': 6, 'turned': 0, 'folded_edges': 0})

    def test_a_face_pushed_through_is_turned(self):
        end = [(x, y if y == 0 else -.5, z) for x, y, z in CUBE]
        self.assertGreater(body_report.face_changes(CUBE_FACES, CUBE, end, self.PARTS)['turned'], 0)

    def test_folded_neighbours(self):
        points = [(0., 0., 0.), (1., 0., 0.), (1., 0., 1.), (0., 0., 1.), (2., 0., 0.), (2., 0., 1.)]
        faces = [[0, 1, 2, 3], [1, 4, 5, 2]]
        end = points[:4] + [(.1, .05, 0.), (.1, .05, 1.)]
        self.assertEqual(body_report.face_changes(faces, points, end, [0] * 6)['folded_edges'], 1)
        self.assertEqual(body_report.face_changes(faces, points, points, [0] * 6)['folded_edges'], 0)

    def test_crossings_leave_out_neighbours_and_find_cuts(self):
        self.assertEqual(body_report.crossings(CUBE_FACES, CUBE), (0, set()))
        other = [(x * .3 + .35, y * 2 - .5, z * .3 + .4) for x, y, z in CUBE]
        faces = CUBE_FACES + [[i + 8 for i in f] for f in CUBE_FACES]
        apart = CUBE + [(x + 5, y, z) for x, y, z in CUBE]
        value = body_report.self_intersections(faces, apart, CUBE + other)
        self.assertEqual((value['start'], value['end'], value['faces']), (0, 8, 2))

    def test_warnings_and_validation(self):
        from test_sim import body_summary
        good = body_summary(struts=8)['body']
        self.assertEqual(good['warnings'], [])
        self.assertTrue(body_report.valid_body(good, 48, True))
        self.assertFalse(body_report.valid_body(good, 48, False))
        bad = copy.deepcopy(good)
        bad['volume'].update(ratio=.5, smallest_part_ratio=.5)
        bad['pins']['fixed_max_move'] = .01
        bad['self_intersections'].update(end=3, faces=2)
        self.assertFalse(body_report.valid_body(bad, 48, True))
        bad['warnings'] = body_report.warnings(bad)
        self.assertEqual(bad['warnings'], ['fixed_points_moved', 'volume_lost_over_20_percent', 'self_intersections'])
        self.assertTrue(body_report.valid_body(bad, 48, True))

    def test_the_summary_needs_the_reload_check(self):
        from sim_spec import contact_pairs
        from test_sim import body_summary
        value = graph({'interior': 'struts'})
        info = dict(body_summary(struts=8), id='body', end_intersections=0, **contact_pairs('body', {}))
        self.assertEqual(verified_simulations(json.dumps(value), {'simulations': [info]}), [info])
        for change in ({'reload_difference': .01}, {'reload_difference': None}, {'body': None}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verified_simulations(json.dumps(value), {'simulations': [dict(info, **change)]})


class ReportTests(unittest.TestCase):
    def test_fixed_points_do_not_count_as_moving_or_resting(self):
        start, end = [(0., 0., 0.), (1., 0., 0.)], [(0., 0., 0.), (1., 1. / 24, 0.)]
        value = cloth_report.motion([(1, start), (2, end)], [1., 0.])
        self.assertEqual((value['mean_speed'], value['free_points']), ([1.], 1))
        self.assertEqual(cloth_report.motion([(1, start), (2, end)], [1., 1.])['max_speed'], [0.])

    def test_a_reload_that_solves_differently_is_refused(self):
        from unittest import mock
        with mock.patch.dict('sys.modules', hou=mock.Mock()):
            import sim_build

        class Shape(object):
            def __init__(self, flat):
                self.flat = flat

            def geometry(self):
                return self

            def pointFloatAttribValues(self, name):
                return self.flat
        info = {'id': 'body'}
        sim_build.check_reload(info, [(0., 0., 0.)], Shape([0., 0., 5e-5]))
        self.assertEqual(info['reload_difference'], 5e-5)
        for flat in ([0., 0., .01], [0.] * 6, [float('nan'), 0., 0.]):
            with self.subTest(flat=flat), self.assertRaisesRegex(ValueError, '^simulation node body: '):
                sim_build.check_reload(info, [(0., 0., 0.)], Shape(flat))


class RigidFitTests(unittest.TestCase):
    def test_turns_are_found(self):
        import math
        for degrees in (0, 30, 120, 179, 180):
            s, c = math.sin(math.radians(degrees / 2.)), math.cos(math.radians(degrees / 2.))
            q = (s * .6, 0., s * .8, c)
            moved = [tuple(v + 3 for v in rigid_fit.rotate(q, p)) for p in CUBE]
            motion = rigid_fit.fit(CUBE, moved)
            self.assertAlmostEqual(rigid_fit.degrees(motion[0]), degrees, places=3)
            for p, wanted in zip(CUBE, moved):
                self.assertLess(rigid_fit.length(rigid_fit.sub(rigid_fit.place(motion, p), wanted)), 1e-6)

    def test_a_mirrored_set_is_not_mirrored(self):
        motion = rigid_fit.fit(CUBE, [(-x, y, z) for x, y, z in CUBE])
        a, b = rigid_fit.place(motion, CUBE[0]), rigid_fit.place(motion, CUBE[7])
        self.assertAlmostEqual(rigid_fit.length(rigid_fit.sub(a, b)), 3 ** .5)


if __name__ == '__main__':
    unittest.main()
