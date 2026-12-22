"""final_check: requests, the estimate, the measurement at the final scale and the parent's check (no Houdini)."""
import copy
import json
import math
import unittest

import final_scale as fs
from assembly_spec import validate_assembly
from production_adapter import sop_estimate
from schema import validate_sop_request


def ring(big, small, cols=48, rows=8):
    P, polygons = [], []
    for c in range(cols):
        for r in range(rows):
            a, b = 2 * math.pi * c / cols, 2 * math.pi * r / rows
            P.extend(((big + small * math.cos(b)) * math.cos(a), small * math.sin(b), (big + small * math.cos(b)) * math.sin(a)))
            polygons.append([c * rows + r, c * rows + (r + 1) % rows, (c + 1) % cols * rows + (r + 1) % rows, (c + 1) % cols * rows + r])
    return polygons, P


def job(final, radius=(1., .05), extra=()):
    nodes = [{'id': 'ring', 'type': 'torus', 'params': {'radius': list(radius), 'rows': 8, 'cols': 48}}] + list(extra)
    links = [{'src': a['id'], 'dst': b['id'], 'input': 0} for a, b in zip(nodes, nodes[1:])]
    return {'nodes': nodes, 'connections': links, 'output': nodes[-1]['id'], 'final_check': final}


class FinalScaleTests(unittest.TestCase):
    def test_requests(self):
        self.assertEqual(validate_sop_request(job({'scale': .01}))[0]['final_check'], {'scale': .01, 'min_size': 1e-5})
        for value, path in (({}, 'final_check'), ({'scale': 0}, 'final_check.scale'), ({'scale': True}, 'final_check.scale'),
                            ({'scale': 1, 'min_size': 2}, 'final_check.min_size'), ({'scale': 1, 'x': 1}, 'final_check')):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                validate_sop_request(job(value))
            self.assertEqual(caught.exception.path, path)

    def test_estimate_matches_the_measured_edge(self):
        value = sop_estimate(job({'scale': .01}))
        want = 2 * .05 * math.sin(math.pi / 8) * .01
        self.assertAlmostEqual(value['final_check']['smallest_edge'], want, 12)
        self.assertTrue(value['final_check']['fits'])
        self.assertEqual(value['hints'], [])
        polygons, P = ring(1., .05)
        edge = min(math.dist(P[3 * a:3 * a + 3], P[3 * b:3 * b + 3]) for p in polygons for a, b in zip(p, p[1:] + p[:1]))
        self.assertAlmostEqual(edge * .01, want, 9)

    def test_estimate_points_at_the_node_that_gets_too_small(self):
        value = sop_estimate(job({'scale': .0001}, extra=[{'id': 'half', 'type': 'xform', 'params': {'scale': [.5, 1, 1]}}]))
        self.assertFalse(value['final_check']['fits'])
        self.assertEqual(value['hints'][0]['path'], 'nodes[0].params')
        self.assertAlmostEqual(value['final_check']['smallest_edge'], math.sin(math.pi / 8) * .05 * .0001, 12)

    def test_the_estimate_leaves_room_for_triangle_heights(self):
        # an edge just above min_size: the triangles of the ring are thinner than their shortest edge
        polygons, P = ring(1., .05)
        scale = 1.02e-5 / (2 * .05 * math.sin(math.pi / 8))
        value = sop_estimate(job({'scale': scale}))['final_check']
        self.assertGreater(value['smallest_edge'], value['min_size'])
        self.assertFalse(value['fits'])
        self.assertFalse(fs.measure(polygons, P, {'scale': scale, 'min_size': 1e-5})['ok'])

    def test_estimate_says_what_it_cannot_know(self):
        value = sop_estimate(job({'scale': .01}, extra=[{'id': 'bevel', 'type': 'polybevel', 'params': {}}]))['final_check']
        self.assertEqual((value['smallest_edge'], value['fits'], value['not_estimated']), (None, None, ['bevel']))
        self.assertIsNone(sop_estimate({k: v for k, v in job(None).items() if k != 'final_check'})['final_check'])

    def test_sound_ring_passes_and_small_ring_is_reported(self):
        polygons, P = ring(1., .05)
        good = fs.measure(polygons, P, {'scale': .01, 'min_size': 1e-5})
        self.assertTrue(good['ok'])
        self.assertEqual((good['triangles'], good['degenerate_before']), (2 * 8 * 48, 0))
        self.assertAlmostEqual(good['final_size'][0], .021, 6)
        bad = fs.measure(polygons, P, {'scale': .0001, 'min_size': 1e-5})
        self.assertFalse(bad['ok'])
        self.assertTrue(0 < bad['too_small'] <= bad['triangles'])
        self.assertEqual(len(bad['places']), fs.PLACES)
        self.assertLess(bad['thinnest'], 1e-5)

    def test_faces_below_the_float_spacing_were_never_sound(self):
        square = [4000., 0., 0., 4000.001, 0., 0., 4000.001, .001, 0., 4000., .001, 0.]
        found = fs.measure([[0, 1, 2, 3]], square, {'scale': .01, 'min_size': 1e-9})
        self.assertEqual((found['degenerate_before'], found['thinnest']), (2, None))

    def test_flat_source_faces_are_counted_apart(self):
        found = fs.measure([[0, 1, 2], [0, 1, 1]], [0., 0., 0., 1., 0., 0., 0., 1., 0.], {'scale': .01, 'min_size': 1e-5})
        self.assertEqual((found['degenerate_before'], found['too_small'], found['ok']), (1, 0, True))

    def test_parent_checks_the_claim(self):
        final = {'scale': .0001, 'min_size': 1e-5}
        polygons, P = ring(1., .05)
        good = json.loads(json.dumps(fs.measure(polygons, P, final)))
        request = json.dumps({'final_check': {'scale': .0001}})
        self.assertEqual(fs.verified_final(request, {'final_check': good}), good)
        for change in ({'ok': True}, {'scale': 1.}, {'too_small': 0}, {'extra': 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fs.verified_final(request, {'final_check': dict(copy.deepcopy(good), **change)})
        with self.assertRaises(ValueError):
            fs.verified_final(request, {})
        with self.assertRaises(ValueError):
            fs.verified_final('{}', {'final_check': good})

    def test_assembly_part_scale(self):
        part = {'id': 'a', 'source': {'job': 'a' * 32, 'sha256': 'b' * 64}, 'max_points': 9}
        check = lambda **k: validate_assembly({'parts': [dict(part, **k)]})['parts'][0]['final_check']
        self.assertIsNone(check())
        self.assertEqual(check(scale=.01), {'scale': .01, 'min_size': 1e-5})
        self.assertEqual(check(min_size=1e-4), {'scale': 1., 'min_size': 1e-4})
        with self.assertRaises(ValueError) as caught:
            check(scale=.01, min_size=0)
        self.assertEqual(caught.exception.path, 'parts[0].min_size')


if __name__ == '__main__':
    unittest.main()
