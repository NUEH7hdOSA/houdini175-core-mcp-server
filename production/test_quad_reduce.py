"""quad_reduce: request, fixed subnet, measurement and search in plain Python (no Houdini)."""
import copy
import json
import unittest

import quad_measure as measure
import quad_reduce as reduce
from limits import job_seconds
from production_adapter import input_schema, sop_estimate
from schema import validate_graph
from sim_spec import inner_nodes
from sop_controls import houdini_type, settings


def request(params=None, **more):
    nodes = [{'id': 'ball', 'type': 'sphere', 'params': {'rows': 12, 'cols': 16}},
             {'id': 'top', 'type': 'group_box', 'params': {'element': 'point'}},
             {'id': 'light', 'type': 'quad_reduce', 'params': params or {}}]
    return {'nodes': nodes, 'output': 'light',
            'connections': [{'src': 'ball', 'dst': 'top', 'input': 0}, {'src': 'top', 'dst': 'light', 'input': 0}]}


def found(quads=100, triangles=0, percent=.1, shift=None, flipped=0, border=0., weights=None):
    return {'weights': weights, 'border_mismatch': border, 'after': {'quads': quads, 'triangles': triangles, 'others': 0, 'quad_share': 1.}, 'flipped_faces': flipped,
            'deviation': {'max': .001, 'mean': .0005, 'max_percent': percent}, 'uv_shift': shift}


class RequestTests(unittest.TestCase):
    def test_accepted_and_projected(self):
        graph = validate_graph(request({'detail_group': 'top'}))
        self.assertEqual(graph['node_points']['light'], graph['node_points']['ball'])
        self.assertEqual(houdini_type('quad_reduce'), 'subnet')
        self.assertEqual(settings(graph['nodes'][-1]), [])
        self.assertEqual(job_seconds('sop_graph_job', request()), 240)

    def test_refused(self):
        for params in ({'goal': 'half'}, {'count': 3}, {'max_deviation': 0}, {'crease_angle': 0}, {'detail_group': 'ball'},
                       {'detail_group': 'none'}, {'percentage': 50}, {'join_triangles': 2}):
            with self.assertRaises(ValueError):
                validate_graph(request(params))

    def test_hints(self):
        self.assertEqual(sop_estimate(request())['hints'], [])
        self.assertEqual([h['path'] for h in sop_estimate(request({'count': 50, 'detail_weight': 3}))['hints']],
                         ['nodes[2].params.count', 'nodes[2].params.detail_weight'])
        self.assertEqual(sop_estimate(request({'goal': 'count', 'count': 50}))['hints'], [])

    def test_schema_describes_every_parameter(self):
        kinds = dict((a['properties']['type']['enum'][0], a) for a in input_schema()['properties']['nodes']['items']['oneOf'])
        for name, value in kinds['quad_reduce']['properties']['params']['properties'].items():
            self.assertTrue(value.get('description'), name)

    def test_subnet(self):
        for params in ({}, {'join_triangles': 0, 'keep_normals': 0}, {'detail_group': 'top', 'crease_angle': 10}):
            node = validate_graph(request(params))['nodes'][-1]
            nodes, seen = inner_nodes(node, False), set(['IN'])
            for name, kind, controls, links in nodes:
                self.assertTrue(all(source in seen for _, source, _ in links), name)
                self.assertNotIn('%(', repr(controls))
                self.assertNotIn('%%', repr(controls))
                seen.add(name)
            self.assertEqual(nodes[-1][0], 'output0')
            self.assertEqual('join' in seen, node['params']['join_triangles'] == 1)
            self.assertEqual('shade' in seen, node['params']['keep_normals'] == 1)
            controls = dict((c[0], c[2]) for c in dict((n[0], n[2]) for n in nodes)['reduce'])
            self.assertEqual(controls['preservequads'], 1)
            self.assertNotIn('finalcount', controls)   # the worker chooses it


class MeasureTests(unittest.TestCase):
    def test_sides(self):
        self.assertEqual(measure.sides([[0, 1, 2, 3], [0, 1, 2], [0, 1, 2, 3, 4], [4, 5, 6, 7]]),
                         {'quads': 2, 'triangles': 1, 'others': 1, 'quad_share': .5})

    def test_summary(self):
        value = measure.summary(2., [0., .01, .02, .01], [0, 1, 0, 0], [0, 0, 0, 1], [0., .1, .2, .3])
        self.assertEqual(value, {'deviation': {'max': .02, 'mean': .01, 'max_percent': 1.}, 'flipped_faces': 1, 'border_mismatch': .25,
                                 'uv_shift': {'p95': .3, 'max': .3}})
        self.assertIsNone(measure.summary(1., [0.], [0], [0])['uv_shift'])

    def test_open_edges(self):
        self.assertEqual(measure.open_edges([[0, 1, 2, 3], [3, 2, 4, 5]]), 6)
        self.assertEqual(measure.open_edges([[0, 1, 2], [0, 2, 1]]), 0)

    def test_size_and_share(self):
        self.assertEqual(measure.size_of([(0, 0, 0), (1, 3, 2)]), 3)
        self.assertEqual(measure.share_value(list(range(100)), .95), 95)


class SearchTests(unittest.TestCase):
    start = {'quads': 4000, 'triangles': 0, 'others': 0}

    def params(self, **more):
        return validate_graph(request(more))['nodes'][-1]['params']

    def test_look_finds_the_smallest_count_within_the_deviation(self):
        asked = []

        def attempt(count):
            asked.append(count)
            return found(count, percent=100. / count)
        count, tries = reduce.search(self.params(max_deviation=.2), self.start, attempt)
        self.assertTrue(500 <= count <= 510, count)
        self.assertEqual(tries, len(asked))
        self.assertLessEqual(tries, reduce.SEARCH)

    def test_look_gives_the_input_back_when_nothing_can_go(self):
        count, _ = reduce.search(self.params(), self.start, lambda count: found(count, percent=5.))
        self.assertGreaterEqual(count, .98 * 4000)

    def test_a_refused_reduction_says_what_would_do(self):
        seen = [dict(found(percent=v), faces=n) for n, v in ((60, 4.), (320, .8), (1000, .23), (1470, .21))]
        self.assertEqual(reduce.next_deviation(1536, seen), .236)
        self.assertIsNone(reduce.next_deviation(1536, seen[-1:]))

    def test_triangles_turned_faces_and_slid_uv_do_not_pass(self):
        p = self.params()
        self.assertTrue(reduce.passes(p, self.start, found(shift={'p95': .005, 'max': .3})))
        for bad in (found(triangles=1), found(flipped=1), found(percent=.31), found(border=.05), found(weights={'sum_min': 1., 'sum_max': 1., 'p95_change': .2, 'max_change': .3}), found(shift={'p95': .02, 'max': .3})):
            self.assertFalse(reduce.passes(p, self.start, bad))
        self.assertTrue(reduce.passes(p, dict(self.start, triangles=5), found(triangles=5)))

    def test_count_asks_for_a_few_more_when_triangles_appear(self):
        p = self.params(goal='count', count=100)
        self.assertEqual(reduce.search(p, self.start, lambda c: found(c, percent=9.)), (100, 1))
        count, tries = reduce.search(p, self.start, lambda c: found(c, triangles=int(c < 110)))
        self.assertTrue(110 <= count <= 120 and tries == 3, (count, tries))


class ReportTests(unittest.TestCase):
    def good(self, params=None, **more):
        info = {'id': 'light', 'type': 'quad_reduce', 'points_before': 500, 'faces_before': 996, 'before': measure.sides([[0, 1, 2]] * 996),
                'joined_triangles': 996, 'before_joined': 498, 'points': 102, 'faces': 100, 'after': measure.sides([[0, 1, 2, 3]] * 100),
                'kept_percent': 20.08, 'deviation': {'max': .001, 'mean': .0002, 'max_percent': .1}, 'uv_shift': None, 'flipped_faces': 0,
                'border_mismatch': 0., 'lost_attributes': [], 'weights': None, 'open_edges': {'before': 0, 'after': 0}, 'tries': 9, 'try_deviation': None}
        info.update(more)
        info['warnings'] = reduce.warnings(validate_graph(request(params))['nodes'][-1]['params'], info)
        return info

    def test_verified(self):
        sent, good = json.dumps(request()), self.good()
        self.assertEqual(good['warnings'], [])
        self.assertEqual(reduce.verified_reduces(sent, {'quad_reduces': [good]}), [good])
        for change in ({'faces': 90}, {'warnings': ['x']}, {'id': 'other'}, {'deviation': {'max': 1., 'mean': 1., 'max_percent': 50.}},
                       {'flipped_faces': 2}, {'extra': 1}, {'uv_shift': {'p95': -1, 'max': 0}}):
            with self.assertRaises(ValueError):
                reduce.verified_reduces(sent, {'quad_reduces': [dict(copy.deepcopy(good), **change)]})
        with self.assertRaises(ValueError):
            reduce.verified_reduces(sent, {})
        plain = json.dumps({'nodes': []})
        self.assertIsNone(reduce.verified_reduces(plain, {}))
        with self.assertRaises(ValueError):
            reduce.verified_reduces(plain, {'quad_reduces': [good]})

    def test_warnings(self):
        far = {'max': .1, 'mean': .1, 'max_percent': 3.}
        self.assertEqual(self.good({'goal': 'count', 'count': 100}, deviation=far)['warnings'], ['over_max_deviation'])
        self.assertEqual(self.good({'goal': 'count', 'count': 50})['warnings'], ['far_from_count'])
        self.assertEqual(self.good(uv_shift={'p95': .2, 'max': .2}, border_mismatch=.1, lost_attributes=['point w'], flipped_faces=1, open_edges={'before': 0, 'after': 4})['warnings'],
                         ['uv_moved', 'flipped_faces', 'border_moved', 'opened', 'lost_attributes'])
        self.assertEqual(self.good(faces=498, after=measure.sides([[0, 1, 2]] * 498))['warnings'], ['hardly_reduced', 'not_all_quads'])

    def test_broken_weights_are_named(self):
        weights = {'sum_min': .25, 'sum_max': 1., 'p95_change': .13, 'max_change': .2}
        self.assertEqual(self.good({'goal': 'count', 'count': 100}, weights=weights)['warnings'], ['weights_changed', 'weights_do_not_sum_to_1'])

    def test_refusals_reach_the_client(self):
        reason = 'quad_reduce node light: detail_group top holds no points of the input'
        self.assertEqual(reduce.worker_reduce_error('Traceback\nValueError: ' + reason + '\n'), reason)
        self.assertIsNone(reduce.worker_reduce_error('ValueError: other'))


if __name__ == '__main__':
    unittest.main()
