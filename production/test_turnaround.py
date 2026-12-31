"""turnaround_body and paint: requests, and the numpy work on pictures drawn here from a known shape (no Houdini)."""
import json
import os
import shutil
import tempfile
import unittest

import turnaround_build as build
import turnaround_spec as spec
from file_io import copy_imports
from limits import job_seconds
from material_spec import material_controls
from schema import validate_sop_request
from sop_controls import houdini_type, settings

try:
    import numpy as np
    import paint_solve
    import quad_mesh
    import turnaround_solve as solve
except ImportError:
    np = None

HEIGHT = 240          # pixels of the pictures drawn here
SKIN, CLOTH = (.8, .5, .4), (.1, .2, .6)


def request(params=None, **more):
    nodes = [{'id': 'body', 'type': 'turnaround_body', 'params': dict({'sheet': 'n.png'}, **(params or {}))},
             {'id': 'uv', 'type': 'uv_auto', 'params': {}}, {'id': 'shade', 'type': 'normal', 'params': {}}]
    links = [{'src': a, 'dst': b, 'input': 0} for a, b in (('body', 'uv'), ('uv', 'shade'))]
    return dict({'delivery': 'hip_bgeo_glb', 'nodes': nodes, 'connections': links, 'output': 'shade'}, **more)


class RequestTests(unittest.TestCase):
    def test_a_job_with_mesh_and_paint(self):
        graph, _ = validate_sop_request(request(paint={'sheet': 'c.png'}, materials=[{'id': 'm', 'base_color_texture': 'paint_color'}],
                                                output_material='m'))
        self.assertEqual(graph['imports'], ['n.png', 'c.png', 'turnaround_body.obj'])
        self.assertEqual(graph['projected_points'], 10000)
        self.assertEqual(graph['paint']['mesh'], 'shade')
        item = graph['nodes'][0]
        self.assertEqual(houdini_type(item['type']), 'file')
        self.assertIn(('file', 'text', '$HIP/imports/turnaround_body.obj'), settings(item))
        controls = dict((k, v) for k, _, v in material_controls(graph['materials'][0]))
        self.assertEqual(controls['basecolor_texture'], '$HIP/paint/color.png')
        self.assertEqual(controls['basecolor_textureColorSpace'], 'auto')
        self.assertEqual(list(controls['basecolor']), [1., 1., 1.])
        self.assertEqual(job_seconds('sop_graph_job', request()), 240)

    def test_paint_only_one_group(self):
        value = request()
        value['nodes'].insert(1, {'id': 'head', 'type': 'group_box', 'params': {'element': 'primitive', 'group_name': 'top_part'}})
        first = value['connections'][0]
        value['connections'][0:1] = [{'src': first['src'], 'dst': 'head', 'input': 0}, dict(first, src='head')]
        paint = lambda **extra: validate_sop_request(dict(value, paint=dict({'sheet': 'c.png'}, **extra)))[0]['paint']
        self.assertEqual((paint()['group'], paint()['group_side']), ('', 'inside'))
        self.assertEqual((paint(group='head', group_side='outside')['group'], paint(group='head', group_side='outside')['group_side']), ('top_part', 'outside'))
        for extra, word in (({'group': 'shade'}, 'group'), ({'group': 'nobody'}, 'group'), ({'group_side': 'outside'}, 'group_side'), ({'own_colors': 1}, 'own_colors'), ({'group': 'head', 'own_colors': 2}, 'own_colors'),
                            ({'lines_order': 'front_side'}, 'lines_order'), ({'lines': 'n.png', 'lines_order': 'front_nose'}, 'lines_order'), ({'lines': 'n.png', 'group': 'head', 'own_colors': 1}, 'own_colors'),
                            ({'lines': '../n.png'}, 'lines'), ({'group': 'head', 'mesh': 'body'}, 'group')):
            with self.subTest(extra=extra), self.assertRaises(ValueError) as caught:
                paint(**extra)
            self.assertEqual(caught.exception.path, 'paint.' + word)

    def test_the_sheet_of_normals_for_paint_is_an_import_too(self):
        value = validate_sop_request(request(paint={'sheet': 'c.png', 'lines': 'n.png'}))[0]
        self.assertEqual(value['paint']['lines_order'], 'front_side_back')
        self.assertIn('n.png', spec.files(value))

    def test_a_further_picture_may_hold_several_views(self):
        params = validate_sop_request(request({'extra': 'frontleft_frontright=d.png,top=e.png'}))[0]['nodes'][0]['params']
        self.assertEqual(spec.views_of(params)[-3:], ('frontleft', 'frontright', 'top'))
        self.assertEqual(spec.picture_names(params)[-2:], ['d.png', 'e.png'])
        with self.assertRaises(ValueError):
            validate_sop_request(request({'extra': 'frontleft_frontleft=d.png'}))

    def test_refusals_name_the_field(self):
        for params, word in (({'sheet': ''}, 'sheet'), ({'front': 'a.png'}, 'sheet'), ({'sheet': '', 'side': 'a.png'}, 'front'),
                             ({'sheet': '', 'front': 'a.png'}, 'side'), ({'sheet': 'a.obj'}, 'sheet'), ({'sheet': '../a.png'}, 'sheet'),
                             ({'target_quads': 100}, 'target_quads'), ({'order': 'top'}, 'order')):
            with self.subTest(params=params), self.assertRaises(ValueError) as caught:
                validate_sop_request(request(params))
            self.assertIn('params.' + word, str(getattr(caught.exception, 'path', '')) + str(caught.exception))
        for paint in ({}, {'front': 'a.png', 'side': 'b.png', 'left': 'c.png'}, {'sheet': 'c.png', 'mesh': 'nobody'}, {'sheet': 'c.png', 'resolution': 300}, {'sheet': 'c.png', 'remove_lighting': 2},
                      {'sheet': 'c.png\n'}, {'sheet': 'c.png', 'x': 1}, {'side': 'c.png'}, []):
            with self.subTest(paint=paint), self.assertRaises(ValueError):
                validate_sop_request(request(paint=paint))
        clash = request()
        clash['nodes'].insert(0, {'id': 'f', 'type': 'file_import', 'params': {'file': 'turnaround_body.obj'}})
        clash['connections'][0]['src'] = 'body'
        clash['nodes'].append({'id': 'all', 'type': 'merge', 'params': {}})
        clash['connections'] += [{'src': 'shade', 'dst': 'all', 'input': 0}, {'src': 'f', 'dst': 'all', 'input': 1}]
        clash['output'] = 'all'
        with self.assertRaisesRegex(ValueError, 'name of a mesh'):
            validate_sop_request(clash)

    def test_start_names_a_mesh_of_picture_generate(self):
        name = 'job_%s_model.obj' % ('a' * 32)
        graph, _ = validate_sop_request(request({'start': name, 'order': 'front_left_back'}))
        self.assertEqual(graph['imports'], ['n.png', name, 'turnaround_body.obj'])
        for wrong in ({'start': 'model.obj'}, {'start': name}, {'start': name, 'order': 'front_left', 'symmetry': 1}, {'start': name, 'order': 'front_left', 'form': 'head'}, {'start': '../' + name}):
            with self.assertRaisesRegex(ValueError, 'start'):
                validate_sop_request(request(wrong))

    def test_further_views(self):
        p = validate_sop_request(request({'order': 'front_side_back_top', 'extra': 'turn30=a 1.png,turn330up20=b.png'},
                                         paint={'sheet': 'c.png', 'order': 'left_front', 'extra': 'bottom=d.png'}))[0]
        body = p['nodes'][0]['params']
        self.assertEqual(spec.views_of(body), ('front', 'side', 'back', 'top', 'turn30', 'turn330up20'))
        self.assertEqual(p['imports'], ['n.png', 'a 1.png', 'b.png', 'c.png', 'd.png', 'turnaround_body.obj'])
        self.assertEqual([spec.direction(v) for v in ('turn30', 'turn330up20', 'turn5down80', 'left', 'top')],
                         [(30, 0), (330, 20), (5, -80), (90, 0), (0, 90)])
        ten = 'front_left_back_right_frontleft_backleft_backright_frontright_top_bottom'
        self.assertEqual(len(spec.views_of(validate_sop_request(request({'order': ten}))[0]['nodes'][0]['params'])), 10)
        self.assertEqual([spec.direction(v) for v in ('frontleft', 'backright', 'auto1')], [(45, 0), (225, 0), None])
        self.assertEqual([build.other_side(v) for v in ('turn30up20', 'frontleft', 'backright')], ['turn330up20', 'frontright', 'backleft'])
        for params, word in (({'extra': 'auto5=a.png'}, 'extra'), ({'order': 'front_side_side'}, 'twice'), ({'extra': 'turn90=a.png'}, 'call it left'), ({'extra': 'turn360=a.png'}, 'extra'),
                             ({'extra': 'turn30=a.obj'}, 'extra'), ({'extra': 'turn30=../a.png'}, 'extra'), ({'extra': 'turn30=a.png,'}, 'extra'),
                             ({'extra': 'front=a.png'}, 'extra'), ({'order': 'front_side_left'}, 'both flanks'), ({'order': 'side_back'}, 'front'),
                             ({'order': 'front_side_turn30up95'}, 'order'), ({'misfits': 'x'}, 'misfits')):
            with self.subTest(params=params), self.assertRaises(ValueError) as caught:
                validate_sop_request(request(params))
            self.assertIn(word, str(getattr(caught.exception, 'path', '')) + str(caught.exception))
        for paint in ({'sheet': 'c.png', 'order': 'nothing'}, {'sheet': 'c.png', 'extra': 'x'}, {'sheet': 'c.png', 'extra': 3}, {'sheet': 'c.png', 'misfits': 'x'}):
            with self.subTest(paint=paint), self.assertRaises(ValueError):
                validate_sop_request(request(paint=paint))

    def test_worker_refusals_reach_the_reply(self):
        self.assertEqual(build.worker_turnaround_error('x\nValueError: turnaround_body body: too small\n'), 'turnaround_body body: too small')
        self.assertIsNone(build.worker_turnaround_error('ValueError: something else'))

    def test_a_fault_of_the_server_names_its_place(self):
        def said(action):
            try:
                action()
            except ValueError:
                return build._place()
        self.assertEqual(said(lambda: build._need(False, 'x', 'y')), '')
        self.assertRegex(said(lambda: int('x')), r'inside the server.*test_turnaround\.py line \d+')


def capsule(p, a, b, r):
    a, b = np.array(a, float), np.array(b, float)
    t = np.clip((p - a).dot(b - a) / (b - a).dot(b - a), 0, 1)
    return np.sqrt(((p - a - t[..., None] * (b - a)) ** 2).sum(axis=-1)) - r


def shape(p):
    """A simple figure 1.7 tall: head with a nose, body, arms held away, legs, feet that point to +z."""
    parts = [capsule(p, (0, 1.55, 0), (0, 1.58, 0), .12), capsule(p, (0, 1.55, .1), (0, 1.55, .14), .03), capsule(p, (0, 1.3, 0), (0, 1.5, 0), .06),
             capsule(p * np.array([1, 1, 1.3]), (0, .95, 0), (0, 1.2, 0), .16)]
    for s in (1, -1):
        parts += [capsule(p, (s * .14, 1.27, 0), (s * .5, .9, .03), .045), capsule(p, (s * .09, .9, 0), (s * .11, .07, 0), .07),
                  capsule(p, (s * .11, .055, 0), (s * .12, .05, .14), .05)]
    out = parts[0]
    for d in parts[1:]:                 # rounded where they meet
        h = np.clip(.5 + .5 * (d - out) / .04, 0, 1)
        out = d * (1 - h) + out * h - .04 * h * (1 - h)
    return out


def distance_to_shape(points, rounds=8):
    """Mean distance to the true surface after the best move and scaling (robust least squares)."""
    p, middle = points.copy(), points.mean(axis=0)
    for turn in range(rounds):
        d = shape(p)
        n = np.stack([shape(p + e) - shape(p - e) for e in np.eye(3) * 1e-4], 1) / 2e-4
        design = np.concatenate([n, (n * (p - middle)).sum(axis=1)[:, None]], 1)
        weight = 1 / (1 + (d / .004) ** 2)
        s = np.linalg.solve(design.T.dot(design * weight[:, None]), design.T.dot(d * weight))
        p = p - s[:3] - (p - middle) * s[3]
    return np.abs(shape(p)).mean()


def draw(right, view):
    """Normals as the viewer sees them, coverage and places, at twice the size."""
    right, view, up = np.array(right, float), np.array(view, float), np.array([0, 1., 0])
    size, step = 2 * HEIGHT, 1.8 / (2 * HEIGHT)
    wide = int(1.3 / step) // 4 * 4
    x, y = np.meshgrid((np.arange(wide) + .5 - wide / 2.) * step, 1.75 - (np.arange(size) + .5) * step)
    start = (x[..., None] * right + y[..., None] * up + view * .5).reshape(-1, 3)
    depth, going = np.zeros(len(start)), np.arange(len(start))
    for _ in range(60):
        d = shape(start[going] - depth[going][:, None] * view)
        depth[going] += d
        going = going[(d > 2e-4) & (depth[going] < 1)]
    hit = depth < .95
    p = start - depth[:, None] * view
    n = np.zeros(p.shape)
    n[hit] = np.stack([shape(p[hit] + e) - shape(p[hit] - e) for e in np.eye(3) * 1e-4], 1)
    n = quad_mesh.unit(n + 1e-12)
    seen = np.stack([n.dot(right), n[:, 1], n.dot(view)], 1)
    return seen, hit, p, (size, wide)


def halved(colors, hit, back, size):
    out = np.where(hit[:, None], colors, np.array(back, float)).reshape(size + (3,))
    return np.round(out.reshape(size[0] // 2, 2, size[1] // 2, 2, 3).mean(axis=(1, 3)) * 255) / 255


@unittest.skipIf(np is None, 'needs numpy, which hython has')
class PictureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.normal, cls.color, cls.one_lamp = {}, {}, {}
        light = np.array([.3, .7, .65])
        fixed = np.array([.4, .75, .55])
        c, s = np.cos(np.radians(35)), np.sin(np.radians(35))
        for name, right, view in (('front', (1, 0, 0), (0, 0, 1)), ('side', (0, 0, 1), (-1, 0, 0)), ('back', (-1, 0, 0), (0, 0, -1)),
                                  ('turn35', (c, 0, -s), (s, 0, c))):
            n, hit, p, size = draw(right, view)
            cls.normal[name] = halved(n * .5 + .5, hit, (.5, .5, 1), size)
            paint = np.where((p[:, 1:2] > .75) & (p[:, 1:2] < 1.) & (np.abs(p[:, :1]) < .25), np.array(CLOTH), np.array(SKIN))
            cls.color[name] = halved(paint_solve.to_srgb(paint * (.3 + .7 * np.maximum(n.dot(light), 0))[:, None]), hit, (1, 1, 1), size)
            # one lamp that stays in place while the viewer walks around the body: the back lies in the shade
            lit = np.maximum(n.dot(np.array([right, (0, 1., 0), view])).dot(fixed), 0)[:, None]
            cls.one_lamp[name] = halved(paint_solve.to_srgb(paint * (.25 + .7 * lit)), hit, (1, 1, 1), size)
        cls.one_lamp.pop('turn35')
        cls.slanted = dict((kind, views.pop('turn35')) for kind, views in (('normal', cls.normal), ('color', cls.color)))
        cls.p = validate_sop_request(request({'target_quads': 3000}))[0]['nodes'][0]['params']
        cls.sheet = np.concatenate([cls.normal[v] for v in ('front', 'side', 'back')], 1)
        cls.points, cls.quads, cls.info = build.body_from_views(build.cut_views(cls.p, lambda name: (cls.sheet, None)), cls.p)

    def test_the_mesh_is_closed_quads_near_the_true_shape(self):
        info = self.info
        self.assertTrue(info['closed'])
        self.assertEqual((info['handles'], info['points'] - info['quads'], info['side_faces']), (0, 2, 'right'))
        self.assertLess(abs(info['quads'] - 3000), 450)
        self.assertGreater(info['regular_points'], .85)
        self.assertEqual(info['warnings'], [])
        self.assertAlmostEqual(self.points[:, 1].min(), 0, 6)
        self.assertAlmostEqual(np.ptp(self.points[:, 1]), 1.7, 6)
        # back to the size and place of the drawn figure
        true = 1.7                      # 1.70 (top of the head) - 0.0 (soles)
        best = min(np.abs(shape(self.points * true / 1.7 + np.array([0, 0, z]))).mean() for z in np.linspace(0, .1, 41))
        self.assertLess(best, .006)
        self.assertLess(max(info['normal_miss'].values()), 12)
        quads = quad_mesh.quality(self.points, self.quads)
        self.assertEqual(quads['turned_faces'], 0)
        a, b, c = [self.points[self.quads[:, k]] for k in range(3)]
        self.assertGreater((a * np.cross(b, c)).sum(), 0)      # outward

    def test_more_points_than_32_bits_can_pair(self):
        # numpy on Windows makes int32 of int; 46,341 * 46,341 does not fit in it
        side = 160
        index = np.arange(side * side, dtype=np.int32).reshape(side, side)
        a, b, c, d = [np.roll(np.roll(index, -x, 0), -y, 1).ravel() for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
        torus = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
        both = np.concatenate([torus, torus + np.int32(side * side)])
        count = 2 * side * side
        self.assertGreater(count, 46341)
        self.assertEqual(both.dtype, np.int32)
        self.assertEqual(quad_mesh.pair_keys(both[:, 0], both[:, 1], count).dtype, np.int64)
        net = quad_mesh.Net(both, count)
        self.assertTrue(all(net.twin[net.twin[h]] == h and net.start[net.after[h]] == net.start[net.twin[h]] for h in range(0, len(net.twin), 97)))
        places = np.random.RandomState(1).rand(count, 3)
        flat = np.tile(np.array([0., 0, 1]), (count, 1))
        steps = quad_mesh.levels(places, flat, quad_mesh.edges_of(both), np.ones(count), np.ones(count), flat, np.ones(count))
        for level in steps:
            self.assertTrue(level.e.min() >= 0 and level.e.max() < len(level.p))

    def test_flips_and_a_left_facing_side_are_found(self):
        cut = {}
        for name, rgb in self.normal.items():
            rgb = np.where(np.abs(rgb - np.array([.5, .5, 1])).max(axis=2)[:, :, None] < .01, rgb, rgb * np.array([1, -1, 1]) + np.array([0, 1, 0]))
            if name == 'side':          # the same body seen from its left
                rgb = rgb[:, ::-1] * np.array([-1, 1, 1]) + np.array([1, 0, 0])
                rgb = np.where(np.abs(rgb - np.array([.5, .5, 1])).max(axis=2)[:, :, None] < .01, np.array([.5, .5, 1]), rgb)
            cut[name] = (rgb, solve.cut_out(rgb))
        points, quads, info = build.body_from_views(cut, dict(self.p, symmetry=1, target_quads=1500))
        self.assertEqual(info['side_faces'], 'left')
        self.assertEqual([v['flips'] for v in info['views'].values()], [[1, -1, 1]] * 3)
        self.assertGreater(points[points[:, 1] < .1][:, 2].max(), -points[points[:, 1] < .1][:, 2].min())   # the feet point to +z
        self.assertLess(abs(points[:, 0].max() + points[:, 0].min()), .01)
        self.assertNotIn('normals_do_not_fit_the_outline', info['warnings'])

    def test_a_tint_from_one_corner_is_taken_out(self):
        self.assertFalse(self.info['straightened'])
        cut = {}
        for name, rgb in self.normal.items():        # red and green lean into each other, as in pictures painted by an AI
            mask, n = solve.cut_out(rgb), rgb * 2 - 1
            flat = np.stack([.58 * n[:, :, 0] + .35 * n[:, :, 1] + .12, -.3 * n[:, :, 0] + .9 * n[:, :, 1] + .19], 2)
            flat /= np.maximum(np.sqrt((flat ** 2).sum(axis=2)) / .99, 1)[:, :, None]
            tinted = np.dstack([flat, np.sqrt(1 - (flat ** 2).sum(axis=2))]) * .5 + .5
            cut[name] = np.where(mask[:, :, None], tinted, rgb), mask
        points, _, info = build.body_from_views(cut, self.p)
        self.assertEqual(info['warnings'], ['normals_straightened'])
        self.assertTrue(info['closed'] and all(v['used'] for v in info['views'].values()))
        self.assertLess(distance_to_shape(points), .012)

    def test_figures_on_a_floor_line_are_told_apart(self):
        sheet = np.concatenate([self.color[v] for v in ('front', 'side', 'back')], 1).copy()
        plain = solve.panels(solve.cut_out(sheet), 3)
        feet = np.nonzero(solve.cut_out(sheet).any(axis=1))[0].max()
        sheet[feet + 1:feet + 3, 5:-5] = .1
        found = solve.panels(solve.cut_out(sheet), 3)
        self.assertLess(max(abs(a - b) for one, other in zip(plain, found) for a, b in zip(one, other)), 3)

    def test_a_finished_mesh_moves_to_the_views(self):
        params = validate_sop_request(request({'target_quads': 3000, 'order': 'front_right_back', 'start': 'job_%s_model.obj' % ('a' * 32)}))[0]['nodes'][0]['params']
        cut = build.cut_views(params, lambda name: (self.sheet, None))
        triangles = np.concatenate([self.quads[:, :3], self.quads[:, [0, 2, 3]]])
        rough = self.points * np.array([.94, 1, 1.12]) + [2, 0, 0]
        open_one = triangles[5:]                        # a small hole is closed
        points, quads, info = build.body_from_start((rough, open_one), cut, params)
        self.assertTrue(info['closed'])
        self.assertEqual(set(info), set(build.KEYS) - {'id', 'type', 'seconds'})
        self.assertTrue(all(v['used'] for v in info['views'].values()), info)
        self.assertLess(distance_to_shape(points - [2, 0, 0]), .7 * distance_to_shape(rough - [2, 0, 0]))
        self.assertAlmostEqual(points[:, 0].mean(), 2, delta=.03)       # where the mesh was
        self.assertAlmostEqual(np.ptp(points[:, 1]), np.ptp(rough[:, 1]), delta=.06)

    def test_samples_cover_large_faces_as_well_as_small_ones(self):
        import view_fit
        points = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [1.01, 0, 0], [1.01, 1, 0]], float)
        found = view_fit.cloud(points, np.array([[0, 1, 2, 3], [1, 4, 5, 2]]), 10000)
        large = (found[:, 0] < 1).sum()
        self.assertGreater(large, 9000)
        self.assertLess(len(found) - large, 600)

    def test_a_deep_crease_is_told_from_open_surface(self):
        import rough_mesh
        y, x = np.mgrid[-1:1:41j, -1:1:41j]
        z = np.minimum(np.abs(x) * 4, .8)                                 # a plate with a sharp valley along x = 0
        top = np.stack([x, y, z], 2).reshape(-1, 3)
        points = np.concatenate([top, top * [1, 1, 0] - [0, 0, .8]])
        k = np.arange(41 * 41).reshape(41, 41)
        a, b, c, d = (v.ravel() for v in (k[:-1, :-1], k[:-1, 1:], k[1:, 1:], k[1:, :-1]))
        triangles = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
        rim = np.concatenate([k[0], k[:, -1], k[-1, ::-1], k[::-1, 0]])
        wall = np.concatenate([np.stack([rim[:-1], rim[1:], rim[1:] + 1681], 1), np.stack([rim[:-1], rim[1:] + 1681, rim[:-1] + 1681], 1)])
        out, _, facts = rough_mesh.started(points, np.concatenate([triangles, triangles[:, ::-1] + 1681, wall]), 3000, .5)
        room, inner = facts['room'], np.abs(out[:, 1]) < .8
        self.assertLess(np.median(room[inner & (np.abs(out[:, 0]) < .03) & (out[:, 2] > -.2)]), .3)
        self.assertGreater(np.median(room[inner & (np.abs(np.abs(out[:, 0]) - .6) < .1) & (out[:, 2] > .5)]), .9)

    def test_more_faces_lie_where_a_picture_shows_fine_forms(self):
        import rough_mesh
        import turnaround_solve as solve
        y, x = np.mgrid[0:200, 0:200]
        a, b = (x - 99.5) / 90., (99.5 - y) / 90.
        ball = np.stack([a, b, np.sqrt(np.maximum(1 - a ** 2 - b ** 2, .02))], 2)
        eye = np.exp(-((a - .4) ** 2 + (b - .3) ** 2) / .01)[:, :, None]
        drawn = solve.unit(ball + eye * np.stack([np.sin(a * 40), np.sin(b * 40), 0 * a], 2) * .6)
        view = solve.View('front', drawn / 2 + .5, a ** 2 + b ** 2 < 1, 200, (1, 1, 1), False)
        fine = rough_mesh.fine_places(view)
        self.assertGreater(fine.max(), .9)
        self.assertLess(np.median(fine[view.inside]), .3)
        points = solve.unit(np.random.RandomState(1).normal(size=(4000, 3)))
        factor = rough_mesh.finer_at([(0, 0, view)], points)(points, points)
        at = points.dot(solve.unit(np.array([.4, .3, .866])))
        self.assertLess(factor[at > .995].mean(), .75)
        self.assertGreater(factor[points[:, 2] < 0].min(), .999)         # the picture does not see the back

    def test_air_does_not_get_in_and_gaps_stay_open(self):
        import rough_mesh
        points, triangles = [], []
        for middle in (0, 1.6):                         # two boxes with a gap of .6 between them, one with an open lid
            base = len(points)
            points += [[middle + x, y, z] for x in (-.5, .5) for y in (-.5, .5) for z in (-.5, .5)]
            for a, b, c, d in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
                triangles += [[base + a, base + b, base + c], [base + a, base + c, base + d]]
        field, low = rough_mesh.closed_field(np.array(points), np.array(triangles), .05)
        at = lambda *p: field[tuple(np.round((np.array(p) - low) / .05).astype(int))]
        self.assertGreater(at(0, 0, 0), 1)
        self.assertGreater(at(1.6, 0, 0), 1)
        self.assertLess(at(.8, 0, 0), 0)
        self.assertAlmostEqual((field > 0).sum() * .05 ** 3, 2, delta=.7)
        folder = tempfile.mkdtemp()
        try:
            path = os.path.join(folder, 'a.obj')
            with open(path, 'w') as stream:
                stream.write('v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nf 1/1 2/2 3/3 4/4\nf -4//1 -3//1 -2//1\n')
            self.assertEqual(rough_mesh.read_obj(path)[1].tolist(), [[0, 1, 2], [0, 2, 3], [0, 1, 2]])
            with open(path, 'w') as stream:
                stream.write('v 0 0 0\nf 1 2 3\n')
            with self.assertRaises(ValueError):
                rough_mesh.read_obj(path)
        finally:
            shutil.rmtree(folder)

    def test_without_a_back_view(self):
        cut = dict((k, (v, solve.cut_out(v))) for k, v in self.normal.items() if k != 'back')
        _, _, info = build.body_from_views(cut, dict(self.p, target_quads=1000, adaptivity=0.))
        self.assertTrue(info['closed'])
        self.assertIn('no_back_view', info['warnings'])

    def with_slanted(self, name):
        cut = dict((k, (v, solve.cut_out(v))) for k, v in list(self.normal.items()) + [(name, self.slanted['normal'])])
        points, quads, info = build.body_from_views(cut, self.p)
        return info, distance_to_shape(points)

    def test_a_slanted_view_corrects_the_shape_and_its_angle_is_found(self):
        info, miss = self.with_slanted('turn28')
        seen = info['views']['turn28']
        self.assertTrue(seen['used'] and info['closed'])
        self.assertAlmostEqual(seen['turn'], 35, delta=4)
        self.assertEqual(info['warnings'], [])
        plain = distance_to_shape(self.points)
        self.assertLess(miss, plain + .0002)      # pictures this small gain little; it must not get worse
        self.assertLess(miss, .002)

    def test_the_direction_of_an_unnamed_view_is_found(self):
        info, _ = self.with_slanted('auto1')
        seen = info['views']['auto1']
        self.assertTrue(seen['used'])
        self.assertAlmostEqual(seen['turn'], 35, delta=4)
        self.assertAlmostEqual(seen['up'], 0, delta=4)

    def test_a_diagonal_view_needs_no_angle(self):
        info, _ = self.with_slanted('frontleft')
        self.assertAlmostEqual(info['views']['frontleft']['turn'], 35, delta=4)

    def test_a_view_named_wrongly_is_left_out(self):
        info, miss = self.with_slanted('turn325')
        seen = info['views']['turn325']
        self.assertEqual((seen['used'], seen['looks_like'], info['warnings']), (False, 'turn35', ['view_left_out']))

    def test_paint_takes_slanted_views(self):
        pictures = dict(self.color, turn35=self.slanted['color'])
        colors, middle, facts = self.paint(1., pictures, {'turn35': ((35, 0), 12.)})
        self.assertEqual((facts['left_out'], set(facts['outline_match'])), ([], set(pictures)))
        self.assertGreater(facts['outline_match']['turn35'], .85)
        _, _, less = self.paint(1.)
        self.assertLess(facts['unseen'], less['unseen'] + 1e-9)
        self.assertEqual(facts['directions']['turn35'][1], 0)
        wrong = dict(self.color, top=self.slanted['color'])
        _, _, facts = self.paint(1., wrong, {'top': ((0, 90), 12.)})
        self.assertEqual(facts['left_out'], ['top'])
        # the right outline with other colours: the picture shows another side of the body
        painted = np.where(solve.cut_out(self.slanted['color'])[:, :, None], np.array(CLOTH), 1.)
        _, _, facts = self.paint(1., dict(self.color, turn35=painted), {'turn35': ((35, 0), 12.)})
        self.assertEqual(facts['left_out'], ['turn35'])

    def test_pictures_that_cannot_be_used(self):
        rows = np.concatenate([self.sheet, self.sheet], 0)
        self.assertEqual([(a < 60, b > 400) for a, b, _, _ in solve.panels(solve.cut_out(rows), 6)][2:4], [(True, False), (False, True)])
        with self.assertRaises(solve.Refused) as caught:
            build.cut_views(dict(self.p, order='front_side'), lambda name: (self.sheet, None))
        self.assertIn('3 separate figures but order names 2', str(caught.exception))
        noise = np.random.RandomState(0).rand(80, 80, 3)
        with self.assertRaises(solve.Refused):
            solve.cut_out(noise)

    def test_labels(self):
        mask = np.array([[1, 0, 1, 1], [1, 0, 0, 1], [1, 1, 0, 0], [0, 0, 0, 1]], bool)
        names, sizes = solve.label(mask)
        self.assertEqual(sorted(sizes[1:]), [1, 3, 4])
        self.assertTrue((names[~mask] == 0).all())
        self.assertEqual(len(set(names[mask])), 3)

    def test_each_flank_takes_its_own_picture(self):
        red = np.where(solve.cut_out(self.color['side'])[:, :, None], np.array([.9, .1, .1]), 1.)
        green = np.where(solve.cut_out(self.color['side'])[:, :, None], np.array([.1, .9, .1]), 1.)[:, ::-1]
        # the picture that looks to the right shows the right flank (-x), also when the names are swapped
        for names in (('right', 'left'), ('left', 'right')):
            colors, middle, facts = self.paint(0., {names[0]: red, names[1]: green})
            for side, channel in ((-1, 0), (1, 1)):
                leg = (middle[:, 0] * side > .16) & (middle[:, 1] < .7) & (middle[:, 1] > .2)
                self.assertGreater(leg.sum(), 20)
                self.assertTrue((colors[leg].argmax(axis=1) == channel).all())
        self.assertEqual(set(facts['outline_match']), {'left', 'right'})

    def paint(self, remove, colors=None, slanted=None, chosen=None, own=False):
        n = len(self.quads)
        g = int(np.ceil(np.sqrt(n)))
        corner = np.stack([np.arange(n) % g, np.arange(n) // g], 1) / float(g)
        uv = np.stack([corner + (np.array(c) * .9 + .05) / g for c in ((0, 0), (1, 0), (1, 1), (0, 1))], 1).reshape(-1, 2)
        pictures = dict((k, (v, solve.cut_out(v))) for k, v in (colors or self.color).items())
        image, facts = paint_solve.paint(self.points, self.quads.tolist(), uv, pictures, 512, remove, slanted=slanted, chosen=chosen, own=own)
        at = ((corner + .5 / g) * 512).astype(int)
        return paint_solve.to_linear(image[at[:, 1], at[:, 0]]), self.points[self.quads].mean(axis=1), facts

    def test_paint_removes_the_light_and_shows_no_border(self):
        def spread_of(colors, middle):
            skin = (middle[:, 1] < .7) & (middle[:, 1] > .15)
            bright = np.log(colors[skin].sum(axis=1))
            return bright.std()
        plain, middle, facts = self.paint(0.)
        clean, _, _ = self.paint(1.)
        self.assertEqual(facts['side_faces'], 'right')
        self.assertGreater(min(facts['outline_match'].values()), .85)
        self.assertGreater(spread_of(plain, middle), .15)
        self.assertLess(spread_of(clean, middle), .5 * spread_of(plain, middle))
        cloth = clean[(middle[:, 1] > .8) & (middle[:, 1] < .92) & (np.abs(middle[:, 0]) < .2)]
        self.assertTrue((np.median(cloth, axis=0).argmax() == 2) and np.median(cloth, axis=0)[2] > 3 * np.median(cloth, axis=0)[0])

    def test_a_part_can_keep_to_its_own_colours(self):
        height = self.points[self.quads].mean(axis=1)[:, 1]
        upper, strip = height > .93, (height > .94) & (height < .98) & (np.abs(self.points[self.quads].mean(axis=1)[:, 0]) < .2)      # the cloth of the picture reaches up into the part
        plain, _, _ = self.paint(0., chosen=upper)
        own, _, facts = self.paint(0., chosen=upper, own=True)
        hue = lambda c: c / np.maximum(c.sum(axis=-1, keepdims=True), 1e-6)
        off = lambda image: np.abs(hue(image[strip]) - hue(np.array(SKIN))).max(axis=1).mean()
        self.assertGreater(facts['foreign_colors'], .01)
        self.assertLess(off(own), .4 * off(plain))

    def test_one_part_keeps_the_place_and_light_of_the_whole_body(self):
        height = self.points[self.quads].mean(axis=1)[:, 1]
        head = height > .8 * height.max()
        whole, _, facts = self.paint(1., chosen=np.ones(len(head), bool))
        alone, _, found = self.paint(1., chosen=head)       # and the body is painted by the same light, so the neck shows no line
        self.assertLess(np.abs(alone[head] - whole[head]).max(), .01)
        self.assertLess(np.median(np.abs(alone[head] - self.paint(1.)[0][head])), .05)
        self.assertGreater(min(found['outline_match'].values()), min(facts['outline_match'].values()) - .05)
        self.assertLess(found['covered'], .5 * facts['covered'])
        self.assertLess(abs(facts['unseen'] - self.paint(1.)[2]['unseen']), .02)     # enough samples to tell what is hidden

    def test_parts_inside_out_are_painted_like_the_rest(self):
        ring = [(np.cos(t), np.sin(t)) for t in np.linspace(0, 2 * np.pi, 13)[:-1]]
        tube = lambda way: (np.array([(c * .2, y, s * .2) for y in (0., 1.) for c, s in ring]),
                            np.array([t[::way] for k in range(12) for m in ((k + 1) % 12,) for t in ((k, k + 12, m), (m, k + 12, m + 12))]))
        points, one = tube(1)
        _, other = tube(-1)
        for parts in ((one, other), (other, one)):
            both = np.concatenate([parts[0], parts[1] + len(points)])
            out, turned = paint_solve.outward_faces(np.concatenate([points, points + 1.]), both)
            self.assertEqual(turned.sum(), 24)
            self.assertEqual(turned[:24].all(), not turned[24:].any())
        uv = np.array([[[0, 0], [1, 0], [0, 1]]] * 3, float)
        owner, _ = paint_solve.raster(uv, np.arange(9).reshape(3, 3), 64)
        self.assertGreater(paint_solve.uv_overlap(uv, owner, 64), 2.7)
        places, three = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0]] * 3), np.arange(9).reshape(3, 3)
        self.assertEqual(paint_solve.without_uv(uv, places, three), 0)
        uv[2] = 0
        self.assertAlmostEqual(paint_solve.without_uv(uv, places, three), 1 / 3.)

    def test_a_tuft_of_hair_does_not_move_the_colours(self):
        mask = np.zeros((420, 200), bool)
        mask[60:400, 60:140] = True
        mask[60:160, 40:160] = True
        rgb = np.where(mask[:, :, None], .3, 1.)
        tall = mask.copy()
        tall[40:60, 98:102] = True                 # the picture has a tuft that the mesh lacks
        y, x = np.nonzero(mask)
        places = np.stack([(x + .5 - 100) / 340., (400 - y - .5) / 340., 0 * x], 1)
        low, high = places.min(axis=0), places.max(axis=0)
        picture = paint_solve.Picture('front', np.where(tall[:, :, None], .3, 1.), tall)
        before = paint_solve.outline_match(picture, places, low, high, 0, 1)
        after = picture.laid_over(places, low, high, 0, 1)
        self.assertGreater(after, before + .02)
        self.assertLess(abs(picture.height - 340), 6)
        same = paint_solve.Picture('front', rgb, mask)
        same.laid_over(places, low, high, 0, 1)
        self.assertEqual((same.height, same.width), (340, 120))

    def test_a_picture_that_fits_is_not_stretched(self):
        # legs and arms are thin beside the cells of the comparison: half a cell more on one side alone would look like a better place
        y, x = np.mgrid[:1400, :900]
        mask = (abs(x - 450) < 130) & (y < 700) | (abs(abs(x - 450) - 90) < 35) & (y >= 700) | (abs(abs(x - 450) - y * .5 - 60) < 30) & (y > 150) & (y < 750)
        picture = paint_solve.Picture('front', np.where(mask[:, :, None], .3, 1.), mask)
        rows, columns = np.nonzero(mask)
        places = np.stack([(columns + .5) / 1400., 1 - (rows + .5) / 1400., 0. * rows], 1)
        low, high = places.min(axis=0), places.max(axis=0)
        held = picture.top, picture.left, picture.height, picture.width
        self.assertGreater(picture.laid_over(places, low, high, 0, 1), .97)
        self.assertEqual((picture.top, picture.left, picture.height, picture.width), held)

    def test_a_back_in_the_shade_becomes_as_bright_as_the_front(self):
        def back_and_front(remove):
            colors, middle, _ = self.paint(remove, self.one_lamp)
            skin, normals = (middle[:, 1] < .7) & (middle[:, 1] > .15), quad_mesh.point_normals(self.points, self.quads)[self.quads].mean(axis=1)
            bright = np.log(colors.sum(axis=1))
            return np.median(bright[skin & (normals[:, 2] < -.6)]) - np.median(bright[skin & (normals[:, 2] > .6)])
        self.assertLess(back_and_front(0.), -.4)
        self.assertLess(abs(back_and_front(1.)), .1)

    def test_the_cloth_behind_an_arm_does_not_run_on_to_it(self):
        # an arm drawn a little thinner than it is on the mesh
        side = self.color['side'].copy()
        cloth, body = side[:, :, 2] > 1.2 * side[:, :, 0], solve.cut_out(side)
        for _ in range(int(round(.004 * HEIGHT))):
            new = solve.grow(cloth) & ~cloth & body
            side[new] = np.array(CLOTH)
            cloth |= new
        colors, middle, _ = self.paint(1., dict(self.color, side=side))
        hand = (np.abs(middle[:, 0]) > .35) & (middle[:, 1] < 1.)
        self.assertGreater(hand.sum(), 40)
        ratio = colors[hand, 2] / colors[hand, 0]
        self.assertLess(ratio.max(), 1.)

    def test_the_worker_writes_the_mesh_and_a_report_the_parent_accepts(self):
        raw = request({'target_quads': 3000})
        graph, _ = validate_sop_request(raw)
        home, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        reader, build.read_picture = build.read_picture, lambda hou, path: (self.sheet, None)
        before = os.environ.get('BOUNDED_MCP_IMPORT_DIR')
        os.environ['BOUNDED_MCP_IMPORT_DIR'] = home
        try:
            with open(os.path.join(home, 'n.png'), 'wb') as stream:
                stream.write(b'x')

            class Hou(object):
                hscript = staticmethod(lambda text: None)
            records = copy_imports(Hou, graph, out)
            self.assertEqual([r['file'] for r in records], graph['imports'])
            with open(os.path.join(out, 'imports', 'turnaround_body.obj')) as stream:
                lines = stream.read().split('\n')
        finally:
            build.read_picture = reader
            os.environ.pop('BOUNDED_MCP_IMPORT_DIR')
            if before is not None:
                os.environ['BOUNDED_MCP_IMPORT_DIR'] = before
            shutil.rmtree(home)
            shutil.rmtree(out)
        report = {'turnarounds': json.loads(json.dumps(graph['turnaround_reports']))}
        said = build.verified_turnarounds(json.dumps(raw), report)[0]
        self.assertEqual(sum(1 for l in lines if l.startswith('f ')), said['quads'])
        for key, value in (('points', 5), ('closed', False), ('warnings', ['x'])):
            with self.assertRaises(ValueError):
                build.verified_turnarounds(json.dumps(raw), {'turnarounds': [dict(said, **{key: value})]})
        with self.assertRaises(ValueError):
            build.verified_turnarounds(json.dumps(request()), {})
        # the lines drawn on a face count as misses: the parent must allow a head as much as the worker does
        lined = {'turnarounds': [dict(said, normal_miss=dict(said['normal_miss'], back=35.))]}
        head = request({'target_quads': 3000, 'form': 'head'})
        self.assertEqual(build.verified_turnarounds(json.dumps(head), lined), lined['turnarounds'])
        with self.assertRaises(ValueError):
            build.verified_turnarounds(json.dumps(raw), lined)


if __name__ == '__main__':
    unittest.main()
