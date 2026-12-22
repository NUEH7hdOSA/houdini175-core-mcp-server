"""surface_fit: request, fixed subnet, the fit and the gap measurement in plain Python (no Houdini)."""
import copy
import json
import math
import unittest
from unittest import mock

import surface_fit as sf
from recipes import EXAMPLES
from schema import validate_graph, validate_sop_request
from sim_spec import inner_nodes
from sop_controls import houdini_type, settings


def defaults(**changes):
    out = dict((k, copy.deepcopy(v[3])) for k, v in sf.PARAMS['surface_fit'].items())
    out.update(changes)
    return out


def tube(radius, rings=9, sides=64, height=1.):
    """Side faces of a closed-loop tube along Y, wound like Houdini (clockwise seen from outside)."""
    at = lambda r, s: (radius(2 * math.pi * s / sides) * math.cos(2 * math.pi * s / sides), height * (r / (rings - 1.) - .5),
                       radius(2 * math.pi * s / sides) * math.sin(2 * math.pi * s / sides))
    return [[at(r, s), at(r, s + 1), at(r + 1, s + 1), at(r + 1, s)] for r in range(rings - 1) for s in range(sides)]


def ring(big, small, cols, rows=8):
    points = []
    for c in range(cols):
        a = 2 * math.pi * c / cols
        for r in range(rows):
            b = 2 * math.pi * r / rows
            points.append(((big + small * math.cos(b)) * math.cos(a), small * math.sin(b), (big + small * math.cos(b)) * math.sin(a)))
    faces = [[c * rows + r, ((c + 1) % cols) * rows + r, ((c + 1) % cols) * rows + (r + 1) % rows, c * rows + (r + 1) % rows]
             for c in range(cols) for r in range(rows)]
    guide = [(big * math.cos(2 * math.pi * c / cols), 0., big * math.sin(2 * math.pi * c / cols)) for c in range(cols)]
    return points, faces, guide


def cast(polygons, origin, direction):
    """(hit, outward normal) of the first face a ray meets (brute force stand-in for VEX intersect)."""
    best = None
    for corners in polygons:
        for k in range(1, len(corners) - 1):
            a, b, c = corners[0], corners[k], corners[k + 1]
            n = sf._unit(sf._cross(sf._sub(c, a), sf._sub(b, a)))
            slope = sf._dot(n, direction)
            if abs(slope) < 1e-9:
                continue
            t = sf._dot(n, sf._sub(a, origin)) / slope
            p = sf._add(origin, direction, t)
            if t > 0 and sf._len(sf._sub(p, sf._closest(p, a, b, c))) < 1e-7 and (best is None or t < best[0]):
                best = (t, p, n if slope > 0 else tuple(-v for v in n))
    return best[1], best[2]


def around(polygons, guide):
    return zip(*[cast(polygons, (0., g[1], 0.), sf._unit((g[0], 0., g[2]))) for g in guide])


class SurfaceTests(unittest.TestCase):
    def test_houdini_winding_gives_positive_distance_outside(self):
        shell = sf.Surface(tube(lambda a: .1))
        d, q, prim = shell.distance((.15, 0., 0.))
        self.assertAlmostEqual(d, .05, places=9)
        self.assertAlmostEqual(q[0], .1, places=9)
        self.assertLess(shell.distance((.09, 0., 0.))[0], 0)
        self.assertAlmostEqual(shell.distance((3., 0., 0.))[0], 2.9, places=9)  # far outside the grid

    def test_grid_agrees_with_brute_force(self):
        faces = tube(lambda a: .1 + .03 * math.cos(3 * a))
        shell = sf.Surface(faces)
        for k in range(200):
            p = (.2 * math.sin(k * 1.7), .8 * math.sin(k * .37), .2 * math.cos(k * 2.3))
            want = min(sf._len(sf._sub(p, sf._closest(p, *t[:3]))) for t in shell.tris)
            self.assertAlmostEqual(abs(shell.distance(p)[0]), want, places=9)

    def test_edges_take_their_side_from_the_facing_face(self):
        # a wedge: the closest point of p is on the shared edge, and only one of the faces sees p from its front
        edge = [(0., 0., 0.), (0., 0., 1.)]
        up = [edge[0], edge[1], (-1., 0., 1.), (-1., 0., 0.)]
        down = [edge[1], edge[0], (-1., -.2, 0.), (-1., -.2, 1.)]
        shell = sf.Surface([up, down])
        self.assertAlmostEqual(abs(shell.distance((.1, .01, .5))[0]), math.hypot(.1, .01), places=9)


class FitTests(unittest.TestCase):
    def run_fit(self, surface, cols=48, guide_cols=None, **changes):
        points, faces, _ = ring(.1, .006, cols)
        guide = ring(.1, .006, guide_cols or cols)[2]
        params = defaults(**changes)
        hits, normals = around(surface, guide)
        after, along, _ = sf.fit(points, guide, True, params, hits, normals)
        edges, change = sf.section_change(points, after, faces, along, len(guide))
        info = sf.measure(sf.Surface(surface), after, faces, along, len(guide), True, params, hits)
        return points, after, along, edges, change, info

    def test_a_ring_keeps_its_sections_and_gets_the_clearance_all_round(self):
        oval = tube(lambda a: .07 + .015 * math.cos(2 * a), sides=128)
        _, after, along, edges, change, info = self.run_fit(oval)
        self.assertEqual(edges, 48 * 8)
        self.assertLess(change, 1e-9)
        self.assertGreater(info['gap_min'], .0012)
        self.assertLess(info['gap_max'], .0028)
        self.assertEqual((len(info['sections']), info['penetrating_samples'], info['contacts']), (48, 0, []))
        self.assertEqual(sorted(set(int(round(s)) % 48 for s in along)), list(range(48)))

    def test_sections_between_guide_points_stay_rigid(self):
        circle = tube(lambda a: .08, sides=96)
        _, _, along, edges, change, _ = self.run_fit(circle, cols=48, guide_cols=24)
        self.assertEqual(edges, 48 * 8)
        self.assertLess(change, 1e-9)
        self.assertTrue(any(.4 < s % 1. < .6 for s in along))

    def test_a_sparse_guide_does_not_hide_where_the_ring_stands_off(self):
        oval = tube(lambda a: .07 + .015 * math.cos(2 * a), sides=128)
        points, after, along, _, _, info = self.run_fit(oval, guide_cols=6)
        shell = sf.Surface(oval)
        sections = {}
        for p, s in zip(after, along):
            sections.setdefault(round(s, 3) % 6, []).append(shell.distance(p)[0])
        widest = max(min(v) for v in sections.values())
        self.assertGreater(widest, max(s['gap'] for s in info['sections']) + .001)
        self.assertAlmostEqual(info['gap_max'], widest, places=5)
        self.assertEqual(info['widest']['gap'], info['gap_max'])

    def test_the_attachment_frame_places_the_ring(self):
        half = math.sqrt(.5)
        params = defaults(origin=[1., 2., 3.], orient=[half, 0., 0., half], clearance=0.)  # Y becomes Z
        points, _, guide = ring(.1, .006, 16)
        place = lambda p: sf._add(sf.rotate(params['orient'], p), params['origin'])
        self.assertLess(sf._len(sf._sub(sf.to_local(params, place((.1, .2, .3))), (.1, .2, .3))), 1e-12)
        self.assertLess(sf._len(sf._sub(sf.rotate(params['orient'], (0., 1., 0.)), (0., 0., 1.))), 1e-12)
        hits = [place(tuple(.8 * v for v in g)) for g in guide]
        normals = [sf._unit(sf._sub(place(g), params['origin'])) for g in guide]
        after, _, line = sf.fit(points, guide, True, params, hits, normals)
        self.assertAlmostEqual(sf._len(sf._sub(line[0], params['origin'])), .08 + .006, places=6)
        self.assertLess(max(abs(p[2] - 3.) for p in after), .0061)
        world = sf.fit([place(p) for p in points], [place(g) for g in guide], True, dict(params, space='world'), hits, normals)[0]
        self.assertLess(max(sf._len(sf._sub(a, b)) for a, b in zip(after, world)), 1e-12)

    def test_an_open_strip_lies_on_a_plane_with_its_ends(self):
        guide = [(.1 * k, .5, 0.) for k in range(5)]
        points = [(-.02, .49, 0.), (.2, .49, .01), (.2, .51, -.01), (.42, .5, 0.)]
        params = defaults(method='nearest', clearance=.003)
        after, along, _ = sf.fit(points, guide, False, params, [(g[0], 0., 0.) for g in guide], [(0., 1., 0.)] * 5)
        self.assertEqual(along, [0., 2., 2., 4.])
        for got, want in zip(after, [(-.02, .003, 0.), (.2, .003, .01), (.2, .023, -.01), (.42, .013, 0.)]):
            self.assertLess(sf._len(sf._sub(got, want)), 1e-12)

    def test_contacts_wrap_around_and_penetration_is_reported(self):
        circle = tube(lambda a: .08, sides=96)
        points, faces, guide = ring(.1, .006, 48)
        hits, normals = around(circle, guide)
        params = defaults(clearance=.005)
        after, along, _ = sf.fit(points, guide, True, params, hits, normals)
        pushed = [sf._add(p, (-1., 0., 0.), .007) if abs((s + 2) % 48) <= 4.01 else p for p, s in zip(after, along)]
        info = sf.measure(sf.Surface(circle), pushed, faces, along, 48, True, params, hits)
        self.assertEqual(info['contact_count'], 1)
        self.assertEqual((info['contacts'][0]['from_guide'], info['contacts'][0]['to_guide']), (46, 2))
        self.assertGreater(info['penetrating_samples'], 0)
        self.assertAlmostEqual(info['deepest'], .002, places=3)
        self.assertEqual(info['gap_min'], info['contacts'][0]['gap'])

    def test_weight_spread_compares_within_a_section(self):
        along = [0., 0., 1., 7.9999]
        pairs = [[(0, 1.)], [(0, .75), (1, .25)], [(3, 1.)], [(0, 1.)]]
        self.assertAlmostEqual(sf.weight_spread(pairs, along, 8), .25)
        self.assertEqual(sf.weight_spread([pairs[0], pairs[0], pairs[2], pairs[3]], along, 8), 0.)


class RequestTests(unittest.TestCase):
    def test_request_becomes_a_fixed_subnet_without_open_placeholders(self):
        graph, _ = validate_sop_request(copy.deepcopy(EXAMPLES['surface_fit']['request']))
        item = [n for n in graph['nodes'] if n['type'] == 'surface_fit'][0]
        self.assertEqual((houdini_type('surface_fit'), settings(item)), ('subnet', []))
        self.assertEqual(graph['node_points']['fit'], graph['node_points']['ring'])
        nodes = inner_nodes(item, True)
        self.assertEqual([n[0] for n in nodes], ['fit', 'clean', 'output0'])
        code = [v for k, _, v in nodes[0][2] if k == 'snippet'][0]
        self.assertNotIn('$', code)
        self.assertNotIn('`', code)
        self.assertEqual(code.count('{'), code.count('}'))
        self.assertEqual(code.count('('), code.count(')'))
        skin = [n[0] for n in inner_nodes(dict(item, params=dict(item['params'], follow_skin=1)), True)]
        self.assertEqual(skin, ['fit', 'to_anchor', 'skin', 'back', 'clean', 'output0'])

    def test_refusals(self):
        request = copy.deepcopy(EXAMPLES['surface_fit']['request'])
        request.pop('delivery')
        fit = [n for n in request['nodes'] if n['type'] == 'surface_fit'][0]
        for params, text in (({'orient': [0, 0, 0, .5]}, 'unit quaternion'), ({'method': 'up'}, 'menu token'),
                             ({'clearance': -1}, 'number')):
            fit['params'] = params
            with self.assertRaisesRegex(ValueError, text):
                validate_graph(copy.deepcopy(request))
        fit['params'] = {}
        request['connections'] = [l for l in request['connections'] if l['input'] != 2]
        with self.assertRaisesRegex(ValueError, 'three inputs'):
            validate_graph(request)

    def test_a_worker_refusal_reaches_the_reply(self):
        import production_adapter
        item = {'id': 'fit', 'params': {}}
        for text in ('fit: guide point 47 found no surface', 'fit guide (input 2) must be one polyline', 'the surface has no faces'):
            with mock.patch.object(sf, 'check_fit_cook', side_effect=ValueError(text)):
                with self.assertRaises(ValueError) as caught:
                    sf.checked_fit(None, item, None)
            line = sf.worker_fit_error('Traceback\n  File "x"\nValueError: %s\n' % caught.exception)
            self.assertEqual(line, 'surface_fit node fit: ' + text.replace('fit: ', '').replace('fit guide', 'guide'))
            failure = RuntimeError('Native delivery failed')
            failure.job_id, failure.fit_error = 'abc', line
            self.assertIn(line, production_adapter.failure_text(failure))
        for other in ('ValueError: Volume too fine', 'surface_fit node fit: x', '', None):
            self.assertIsNone(sf.worker_fit_error(other))

    def test_summary_must_match_the_request(self):
        request = json.dumps({'nodes': [{'id': 'fit', 'type': 'surface_fit', 'params': {}}]})
        info = dict.fromkeys(sf.SUMMARY_KEYS, 0)
        info.update(id='fit', type='surface_fit', guides=3, sections=[{'gap': .1}, {'gap': .3}], contacts=[], gap_min=.1,
                    gap_max=.3, widest={'along': 1., 'gap': .3}, gap_mean=.2, follow_skin=None)
        self.assertEqual(sf.verified_fits(request, {'surface_fits': [info]}), [info])
        for change in ({'id': 'x'}, {'gap_max': .2}, {'gap_max': .4}, {'contact_count': 1}, {'follow_skin': {}}, {'section_max_change': 1.}):
            with self.assertRaises(ValueError):
                sf.verified_fits(request, {'surface_fits': [dict(info, **change)]})
        with self.assertRaises(ValueError):
            sf.verified_fits(json.dumps({'nodes': []}), {'surface_fits': [info]})
        self.assertIsNone(sf.verified_fits(json.dumps({'nodes': []}), {}))
        self.assertTrue(sf.has_fit(json.loads(request)))


if __name__ == '__main__':
    unittest.main()
