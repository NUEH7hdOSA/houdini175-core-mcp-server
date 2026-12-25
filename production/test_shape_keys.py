"""shape_save, shape_apply, shape_transfer: request, fixed subnets and the measurement in plain Python (no Houdini)."""
import ast
import copy
import json
import os
import unittest

import shape_compare as compare
import shape_keys as keys
import shape_transfer as transfer
from input_errors import InputError
from production_adapter import input_schema, sop_estimate
from schema import validate_graph, validate_sop_request
from sim_spec import inner_nodes
from sop_controls import settings
from test_softbody_pins import CUBE, CUBE_FACES

BALL = {'id': 'ball', 'type': 'sphere', 'params': {'rows': 12, 'cols': 16}}


def stroke(brush='inflate'):
    return {'strokes': [{'brush': brush, 'path': [[.4, 0, .2]], 'radius': .3, 'strength': .1}], 'symmetry': 'x'}


def request(weights=None, **more):
    nodes = [BALL, {'id': 'wide', 'type': 'sculpt', 'params': stroke()}, {'id': 'thin', 'type': 'sculpt', 'params': stroke('dig')},
             {'id': 'save_a', 'type': 'shape_save', 'params': {'name': 'face_wide'}},
             {'id': 'save_b', 'type': 'shape_save', 'params': {'name': 'chin'}},
             {'id': 'use', 'type': 'shape_apply', 'params': dict({'weights': weights or {'face_wide': .5, 'chin': 1}}, **more)}]
    links = [('ball', 'wide', 0), ('ball', 'thin', 0), ('ball', 'save_a', 0), ('wide', 'save_a', 1), ('save_a', 'save_b', 0),
             ('thin', 'save_b', 1), ('save_b', 'use', 0)]
    return {'nodes': copy.deepcopy(nodes), 'connections': [dict(zip(('src', 'dst', 'input'), l)) for l in links], 'output': 'use'}


def moved(offset, points=CUBE):
    return [tuple(offset) for _ in points]


class RequestTests(unittest.TestCase):
    def test_accepted_and_projected(self):
        graph = validate_graph(request())
        self.assertEqual(graph['node_points']['use'], graph['node_points']['ball'])
        node = graph['nodes'][-1]
        self.assertEqual(node['params']['weights'], {'face_wide': .5, 'chin': 1.})
        self.assertEqual(settings(node), [('w_chin', 'scalar', 1.), ('w_face_wide', 'scalar', .5)])

    def test_refused(self):
        for weights in ({'face wide': 1}, {'a': 3}, {'a': True}, {'a': '1'}, {}, [1], {'1a': 1}, {'a\n': 1},
                        dict(('s%d' % i, 1) for i in range(17))):
            sent = request()
            sent['nodes'][-1]['params']['weights'] = weights
            with self.assertRaises(ValueError):
                validate_graph(sent)
        for name in ('', 'a b', 'a\n', '9', 'x' * 25):
            sent = request()
            sent['nodes'][3]['params']['name'] = name
            with self.assertRaises(ValueError):
                validate_graph(sent)

    def test_inputs(self):
        sent = request()
        sent['connections'][-1]['input'] = 1
        with self.assertRaises(InputError):
            validate_graph(sent)
        sent = request()
        sent['connections'].append({'src': 'save_a', 'dst': 'use', 'input': 1})
        validate_graph(sent)

    def test_wedge_drives_a_weight(self):
        sent = dict(request(), delivery='hip_bgeo', wedge={'node': 'use', 'parm': 'w_face_wide', 'start': 0, 'end': 1, 'count': 3})
        self.assertEqual(validate_sop_request(sent)[0]['wedge']['values'], [0., .5, 1.])

    def test_hints_name_a_missing_shape(self):
        self.assertEqual(sop_estimate(request())['hints'], [])
        found = sop_estimate(request({'nose': 1}))['hints']
        self.assertEqual([h['path'] for h in found], ['nodes[5].params.weights.nose'])

    def test_schema_offers_the_nodes(self):
        kinds = dict((a['properties']['type']['enum'][0], a) for a in input_schema()['properties']['nodes']['items']['oneOf'])
        self.assertEqual(kinds['shape_apply']['properties']['params']['properties']['weights']['maxProperties'], keys.MAX_SHAPES)
        self.assertIn('landmarks', kinds['shape_transfer']['properties']['params']['properties'])


class SubnetTests(unittest.TestCase):
    def test_apply_reads_the_connected_source(self):
        node = validate_graph(request())['nodes'][-1]
        one, two = [dict((n[0], n) for n in inner_nodes(node, second)) for second in (False, True)]
        self.assertIn('point(0, "morph_chin"', one['add'][2][1][2])
        self.assertIn('point(1, "morph_chin"', two['add'][2][1][2])
        self.assertIn('chf("../w_chin")', one['add'][2][1][2])
        self.assertEqual(two['add'][3], [(0, 'IN', 0), (1, 'IN', 1)])
        self.assertIn('morph_*', one['clean'][2][0][2])
        node['params']['keep_shapes'] = 1
        self.assertNotIn('morph_*', dict((n[0], n) for n in inner_nodes(node, False))['clean'][2][0][2])

    def test_worker_modules_are_python_27(self):
        here = os.path.dirname(os.path.abspath(__file__))
        for name in ('shape_keys.py', 'shape_transfer.py', 'shape_compare.py', 'assembly_morph_source.py'):
            with open(os.path.join(here, name), encoding='utf-8') as source:
                tree = ast.parse(source.read())
            self.assertFalse([n for n in ast.walk(tree) if isinstance(n, (ast.JoinedStr, ast.AnnAssign, ast.Nonlocal))])


class MeasureTests(unittest.TestCase):
    def test_zero_half_full(self):
        shape = [(1., moved((1., 0., 0.)))]
        self.assertEqual(keys.blend(CUBE, shape, 0.), CUBE)
        self.assertEqual([q[0] - p[0] for p, q in zip(CUBE, keys.blend(CUBE, shape, .5))], [.5] * 8)

    def test_two_shapes_that_only_turn_faces_over_together(self):
        x = sorted(set(p[0] for p in CUBE))
        width = x[1] - x[0]
        push = [(.7 * width if p[0] == x[0] else 0., 0., 0.) for p in CUBE]
        pull = [(-.7 * width if p[0] == x[1] else 0., 0., 0.) for p in CUBE]
        report = keys.combination_report(CUBE_FACES, CUBE, [('a', push), ('b', pull)], 1000)
        self.assertEqual((report['checked'], report['combinations'], report['bad_count']), (3, 3, 1))
        self.assertEqual(report['bad'][0]['morphs'], ['a', 'b'])
        parts = [0] * 8
        self.assertEqual(keys.safe_share(CUBE_FACES, CUBE, [(1., push), (1., pull)], parts), .7)
        self.assertEqual(keys.combination_report(CUBE_FACES, CUBE, [('a', push), ('b', pull)], 1)['checked'], 1)

    def test_combinations(self):
        self.assertEqual(len(keys.combinations(list('abcd'))), 4 + 6 + 1)

    def test_colors(self):
        self.assertIsNone(keys.color_change(None, None))
        red = [(1., 0., 0.)] * 4
        self.assertEqual(keys.color_change(None, red), {'changed_points': 4, 'max_change': 1., 'mean_change': 1.})
        tint = [(0., -1., -1.)] * 4
        self.assertEqual(keys._tinted(None, [(1., tint)]), red)
        self.assertEqual(keys._tinted(red, [(0., tint)]), red)
        self.assertEqual(keys._tinted(red, [(1., tint)]), red)  # never below 0


class TransferTests(unittest.TestCase):
    params = {'align': 'none', 'landmarks': [], 'neighbours': 4, 'max_distance': 0., 'same_side': 0, 'group': ''}

    def test_exact_where_points_coincide(self):
        offsets = [(float(i), 0., 0.) for i in range(8)]
        for i, p in enumerate(CUBE):
            kept, _ = transfer.neighbours(p, (0., 0., 0.), CUBE, [(0., 0., 0.)] * 8, self.params)
            self.assertAlmostEqual(transfer.carried(kept, CUBE, p, (0., 0., 0.), offsets, [1.] * 3, 0.)[0], i, places=5)

    def test_bounds_scale_place_and_difference(self):
        double = [tuple(2 * c + 5 for c in p) for p in CUBE]
        p = dict(self.params, align='bounds')
        at, ratio = transfer.placed(double[3], p, transfer.box(double), transfer.box(CUBE))
        self.assertEqual(ratio, [2.] * 3)
        for a, b in zip(at, CUBE[3]):
            self.assertAlmostEqual(a, b)

    def test_landmark_pulls_its_place_exactly(self):
        p = dict(self.params, landmarks=[{'from': [1., 2., 3.], 'to': [0., 0., 0.]}, {'from': [5., 5., 5.], 'to': [4., 4., 4.]}])
        at, _ = transfer.placed((0., 0., 0.), p, transfer.box(CUBE), transfer.box(CUBE))
        for a, b in zip(at, (1., 2., 3.)):
            self.assertAlmostEqual(a, b, places=6)

    def test_other_side_is_left_out(self):
        points, turned = [(0., 0., 0.), (0., .01, 0.)], [(0., -1., 0.), (0., 1., 0.)]
        kept, _ = transfer.neighbours((0., .002, 0.), (0., 1., 0.), points, turned, dict(self.params, same_side=1))
        self.assertEqual([i for _, i in kept], [1])

    def test_a_slope_along_the_surface_is_kept(self):
        cloud = [(x / 4., 0., z / 4.) for x in range(5) for z in range(5)]
        offsets = [(0., q[0] + 2 * q[2], 0.) for q in cloud]
        up, p = (0., 1., 0.), dict(self.params, neighbours=8)
        for at in ((.4, 0., .55), (.31, 0., .47), (.4, .1, .55)):  # the last one lies above the source
            kept, _ = transfer.neighbours(at, up, cloud, [up] * 25, p)
            self.assertAlmostEqual(transfer.carried(kept, cloud, at, up, offsets, [1.] * 3, 0.)[1], at[0] + 2 * at[2], delta=.01)
            self.assertAlmostEqual(sum(transfer.fitted(kept, cloud, at, up)), 1.)

    def test_max_distance_fades(self):
        self.assertEqual(transfer.carried([(2., 0)], [(2., 0., 0.)], (0., 0., 0.), (0., 1., 0.), [(1., 0., 0.)], [1.] * 3, 1.), (0., 0., 0.))
        self.assertAlmostEqual(transfer.carried([(.2, 0)], [(.2, 0., 0.)], (0., 0., 0.), (0., 1., 0.), [(1., 0., 0.)], [1.] * 3, 1.)[0], 1.)

    def test_landmarks_checked(self):
        for bad in ([{'from': [0, 0, 0]}], [{'from': [0, 0], 'to': [0, 0, 0]}], [{'from': [0, 0, 'x'], 'to': [0, 0, 0]}], {}):
            with self.assertRaises(ValueError):
                transfer.check_landmarks(bad)


class CompareTests(unittest.TestCase):
    def test_accepted_and_needs_both_inputs(self):
        sent = {'nodes': [BALL, {'id': 'wide', 'type': 'sculpt', 'params': stroke()},
                          {'id': 'look', 'type': 'shape_compare', 'params': {'mode': 'in_out'}}],
                'connections': [{'src': 'ball', 'dst': 'wide', 'input': 0}, {'src': 'ball', 'dst': 'look', 'input': 0},
                                {'src': 'wide', 'dst': 'look', 'input': 1}], 'output': 'look'}
        node = validate_graph(sent)['nodes'][-1]
        self.assertEqual(node['params'], {'mode': 'in_out', 'range': 0.})
        self.assertEqual([n[0] for n in inner_nodes(node, True)], ['change', 'range', 'plain', 'paint', 'clean', 'output0'])
        sent['connections'].pop()
        with self.assertRaises(ValueError):
            validate_graph(sent)

    def test_amount_and_side(self):
        grown = [tuple(.5 + 1.2 * (c - .5) for c in p) for p in CUBE]
        amount = compare.changes('amount', CUBE_FACES, CUBE, grown)
        self.assertAlmostEqual(amount[0], .1 * 3 ** .5)
        self.assertTrue(all(v > 0 for v in compare.changes('in_out', CUBE_FACES, CUBE, grown)))
        self.assertTrue(all(v < 0 for v in compare.changes('in_out', CUBE_FACES, grown, CUBE)))
        self.assertEqual(compare.changes('color', CUBE_FACES, CUBE, CUBE, None, [(1., .5, 1.)] * 8), [.5] * 8)

    def test_colours(self):
        self.assertEqual(compare.paint(0., 1.), compare.GREY)
        self.assertEqual(compare.paint(0., 0.), compare.GREY)
        for value, color in ((.5, compare.OUT[0]), (3., compare.OUT[1]), (-.5, compare.IN[0]), (-1., compare.IN[1])):
            for a, b in zip(compare.paint(value, 1.), color):
                self.assertAlmostEqual(a, b)

    def test_summary_is_checked_by_the_parent(self):
        info = compare.summary('amount', CUBE, [0.] * 7 + [.2], 0.)
        self.assertEqual((info['range'], info['changed_points'], info['peak'], info['warnings']), (.2, 1, [1., 1., 1.], []))
        self.assertEqual(compare.summary('amount', CUBE, [0.] * 8, 0.)['warnings'], ['nothing_changed'])
        self.assertEqual(compare.summary('amount', CUBE, [.2] * 8, .1)['warnings'], ['changes_beyond_range'])
        self.assertEqual(compare.summary('amount', CUBE, [.2] * 8, 9.)['warnings'], ['range_too_wide'])
        node = {'id': 'look', 'type': 'shape_compare', 'params': {'mode': 'amount', 'range': 0.}}
        info.update(id='look', type='shape_compare')
        self.assertTrue(compare.valid(node, info))
        self.assertFalse(compare.valid(node, dict(info, mode='color')))
        self.assertFalse(compare.valid(node, dict(info, peak=None)))


class AssemblyMorphsTests(unittest.TestCase):
    source = {'job': '0' * 32, 'sha256': '1' * 64}

    def test_from_another_job(self):
        from assembly_morphs import validate_morphs
        self.assertEqual(validate_morphs({'from': self.source}, 'x'), {'prefix': 'morph_', 'kind': 'delta', 'from': self.source})
        self.assertEqual(validate_morphs({'from': self.source, 'attributes': ['morph_a']}, 'x')['attributes'], ['morph_a'])
        for bad in ({'from': self.source, 'kind': 'position'}, {'from': {'job': 'x', 'sha256': '1' * 64}},
                    {'from': {'file': 'a.glb', 'sha256': '1' * 64}}, {'from': None}):
            with self.assertRaises(InputError):
                validate_morphs(bad, 'x')

    def test_missing_source_is_refused_before_houdini(self):
        import tempfile
        from assembly_morph_source import check_sources
        spec = {'parts': [{'id': 'a', 'morphs': {'prefix': 'morph_', 'kind': 'delta', 'from': self.source}}]}
        with tempfile.TemporaryDirectory() as runs, self.assertRaises(InputError) as caught:
            check_sources(spec, runs, None)
        self.assertIn('parts[0].morphs.from', str(caught.exception.path if hasattr(caught.exception, 'path') else caught.exception))


class TurnedNormalsTests(unittest.TestCase):
    def turned(self, polygons, base, moved, points, normals):
        from assembly_morph_normals import turned_normals
        flat = turned_normals(polygons, base, moved, points, [c for n in normals for c in n])
        return [flat[i:i + 3] for i in range(0, len(flat), 3)]

    def test_option(self):
        from assembly_fbx import validate_export
        self.assertEqual(validate_export({'format': 'glb', 'morph_normals': 'turn'})['morph_normals'], 'turn')
        with self.assertRaises(InputError):
            validate_export({'format': 'fbx', 'morph_normals': 'turn'})

    def test_custom_normals_turn_with_the_face(self):
        square = [(0., 0., 0.), (1., 0., 0.), (1., 0., 1.), (0., 0., 1.)]
        up = [(-y, x, z) for x, y, z in square]  # a quarter turn about Z
        leaning = (.6, .8, 0.)
        for n in self.turned([[0, 1, 2, 3]], square, up, [0, 1, 2, 3], [leaning] * 4):
            for a, b in zip(n, (-.8, .6, 0.)):
                self.assertAlmostEqual(a, b)
        self.assertEqual(self.turned([[0, 1, 2, 3]], square, square, [0], [leaning]), [list(leaning)])

    def test_split_points_turn_alike_but_layers_do_not_mix(self):
        # two squares that share an edge as separate points, and a third one below that faces the other way
        base = [(0., 0., 0.), (1., 0., 0.), (1., 0., 1.), (0., 0., 1.), (1., 0., 0.), (2., 0., 0.), (2., 0., 1.), (1., 0., 1.),
                (1., 0., 1.), (2., 0., 1.), (2., 0., 0.), (1., 0., 0.)]
        moved = [(x, x - 1. if i in (5, 6) else y, z) for i, (x, y, z) in enumerate(base)]
        faces = [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]]
        left, right, below = self.turned(faces, base, moved, [1, 4, 11], [(0., 1., 0.), (0., 1., 0.), (0., -1., 0.)])
        for a, b in zip(left, right):
            self.assertAlmostEqual(a, b)
        self.assertLess(left[0], -.1)
        self.assertEqual(below, [0., -1., 0.])


class ReportTests(unittest.TestCase):
    def test_parent_checks_the_summary(self):
        sent = request({'face_wide': 0})
        faces = {'count': 6, 'turned': 0, 'folded_edges': 0, 'collapsed': 0}
        common = {'points': 8, 'max_move': 0., 'moved_points': 0, 'max_error': 0., 'faces': faces, 'warnings': [], 'color': None}
        saves = [dict(common, id=i, type='shape_save', name=n, attribute='morph_' + n, moved_points=2)
                 for i, n in (('save_a', 'face_wide'), ('save_b', 'chin'))]
        use = dict(common, id='use', type='shape_apply', unchanged=True, safe_share=1.,
                   shapes=[{'name': 'face_wide', 'weight': 0., 'max_offset': .1}])
        text = json.dumps(sent)
        self.assertEqual(len(keys.verified_shapes(text, {'shape_keys': saves + [use]})), 3)
        for change in ({'unchanged': False}, {'shapes': []}, {'safe_share': .5}, {'faces': dict(faces, turned=1)}, {'id': 'x'},
                       {'color': {}}):
            with self.assertRaises(ValueError):
                keys.verified_shapes(text, {'shape_keys': saves + [dict(use, **change)]})
        with self.assertRaises(ValueError):
            keys.verified_shapes(json.dumps({'nodes': []}), {'shape_keys': []})

    def test_worker_error_reaches_the_reply(self):
        reason = 'shape_save node a: inputs 0 and 1 need the same points'
        self.assertEqual(keys.worker_shape_error('Traceback\nValueError: %s\n' % reason), reason)
        self.assertIsNone(keys.worker_shape_error('ValueError: other'))


if __name__ == '__main__':
    unittest.main()
