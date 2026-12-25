"""Sculpting nodes and the bake block: requests, fixed networks and measuring in plain Python (no Houdini)."""
import copy
import json
import os
import re
import tempfile
import unittest

import bake_build
import bake_spec
import sculpt_build as build
import sculpt_spec as spec
from limits import job_seconds
from material_spec import material_controls
from production_adapter import sop_estimate
from schema import validate_graph, validate_sop_request
from sim_spec import inner_nodes
from sop_controls import houdini_type
from test_softbody_pins import CUBE, CUBE_FACES

DAB = {'brush': 'raise', 'path': [[0, .5, 0]], 'radius': .2, 'strength': .05}


def link(src, dst, slot=0):
    return {'src': src, 'dst': dst, 'input': slot}


def one(kind, params, second=False):
    nodes = [{'id': 'ball', 'type': 'sphere', 'params': {}}, {'id': 'top', 'type': 'group_box', 'params': {'element': 'point'}},
             {'id': 'x', 'type': kind, 'params': params}]
    return {'nodes': nodes, 'connections': [link('ball', 'top'), link('top', 'x')] + ([link('ball', 'x', 1)] if second else []), 'output': 'x'}


def strokes(*changes):
    return {'strokes': [dict(DAB, **c) for c in changes]}


def node(graph):
    return validate_graph(graph)['nodes'][-1]


def bake_job(bake, detail=None):
    names = ('ball', 'fine', 'relief', 'light', 'uv', 'shade')
    nodes = [{'id': 'ball', 'type': 'sphere', 'params': {}}, {'id': 'fine', 'type': 'subdivide', 'params': {}},
             {'id': 'relief', 'type': 'sculpt_detail', 'params': detail or {}}, {'id': 'light', 'type': 'polyreduce', 'params': {}},
             {'id': 'uv', 'type': 'uv_auto', 'params': {}}, {'id': 'shade', 'type': 'normal', 'params': {}}]
    links = [link('ball', 'fine'), link('fine', 'relief'), link('ball', 'light'), link('light', 'uv'), link('uv', 'shade')]
    assert names
    return {'delivery': 'hip_bgeo_glb', 'nodes': nodes, 'connections': links, 'output': 'shade', 'bake': bake}


REQUESTS = [
    one('sculpt', dict(strokes(*[{'brush': b, 'strength': .5} for b in spec.BRUSHES if b != 'move'], {'brush': 'move', 'path': [[0, .5, 0], [.1, .6, 0]]}, {'mask': 'inside', 'taper': 1, 'path': [[0, 0, 0], [1, 0, 0]]},
                               {'mask': 'outside', 'falloff': 'flat'}), symmetry='x', mask_group='top', mask_falloff=.1)),
    one('sculpt', strokes({})), one('sculpt', {'mask_group': 'top'}),
    one('sculpt_mirror', {'axis': 'z', 'from_side': 'negative'}, True),
    one('voxel_build', {'operation': 'subtract', 'blend': .1, 'grow': -.05, 'smooth': 2}, True),
    one('voxel_build', {'close_holes': 0}, True), one('voxel_remesh', {}),
    one('uv_auto', {})] + [one('sculpt_detail', dict({'pattern': p, 'mask': 'inside'}, **({'image': 'a.png', 'coords': 'uv'} if p == 'image' else {})))
                           for p in ('wrinkles', 'pores', 'weave', 'noise', 'image')]


class RequestTests(unittest.TestCase):
    def test_networks_are_complete_and_have_no_unfilled_names(self):
        for request in REQUESTS:
            item = node(request)
            with self.subTest(item=item['type']):
                nodes, seen = inner_nodes(item, False), {'IN'}
                self.assertEqual(houdini_type(item['type']), 'subnet')
                for name, kind, controls, links in nodes:
                    self.assertTrue(set(l[1] for l in links) <= seen, name)
                    self.assertNotIn(name, seen)
                    seen.add(name)
                    self.check_code(dict((c[0], c[2]) for c in controls).get('snippet', ''))
                self.assertEqual(nodes[-1][0], 'output0')

    def check_code(self, code):
        self.assertNotIn('setcomp', code)  # changes its argument in place and gives back a number
        self.assertIsNone(re.search(r'\n +(vector|int|float) \w+\[\](,|;)', code.replace('        vector q[], w[];', '')), code)
        self.assertIsNone(re.search(r'\$(?!HIP/)', code), code)
        self.assertNotIn("u'", code)
        for a, b in ('{}', '()', '[]'):
            self.assertEqual(code.count(a), code.count(b), code)

    def test_bake_network_has_no_unfilled_names(self):
        graph, _ = validate_sop_request(bake_job({'high': 'relief', 'maps': list(bake_spec.MAPS)}, {'pattern': 'weave', 'coords': 'uv'}))
        bake = graph['bake']
        self.assertEqual((bake['low'], bake_spec.details_of(graph, 'relief')[0]), ('shade', 'fine'))
        sizes = dict(bake_build.sizes_of(bake, 1., 1.), texel=.001)
        for name, kind, controls, links in bake_build.network(bake, 'fine', bake_spec.details_of(graph, 'relief')[1], sizes, True):
            self.check_code(dict((c[0], c[2]) for c in controls).get('snippet', ''))

    def test_clay_and_move(self):
        given = lambda s: node(one('sculpt', strokes(s)))['params']['strokes'][0]
        self.assertEqual([given({'brush': b})['falloff'] for b in ('clay', 'clay_buildup', 'raise')], ['flat', 'flat', 'smooth'])
        self.assertEqual(given({'brush': 'clay', 'falloff': 'sharp'})['falloff'], 'sharp')
        drag = {'brush': 'move', 'path': [[0, .5, 0], [.1, .7, 0]], 'strength': 1}
        codes = dict((n[0], dict((c[0], c[2]) for c in n[2]).get('snippet')) for n in
                     inner_nodes(node(one('sculpt', dict(strokes(drag), symmetry='x'))), False))
        self.assertEqual(codes['path1'].count('push(want'), 1)
        self.assertIn('step[0] = -step[0]', codes['stroke1'])
        for bad in ({'path': [[0, .5, 0]]}, {'path': [[0, 0, 0]] * 3}, {'strength': 1.5}, {'taper': .5}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                given(dict(drag, **bad))
        self.assertEqual([h['path'] for h in sop_estimate(one('sculpt', strokes(dict(drag, radius=.1))))['hints']],
                         ['nodes[2].params.strokes[0].path'])

    def test_points_and_time(self):
        value = validate_graph(one('voxel_remesh', {'max_points': 9000}))
        self.assertEqual(value['node_points']['x'], 9000)
        self.assertEqual(job_seconds('sop_graph_job', one('uv_auto', {})), 240)

    def test_refusals(self):
        bad = [one('sculpt', {}), one('sculpt', strokes({'brush': 'paint'})), one('sculpt', strokes({'radius': 0})),
               one('sculpt', strokes({'brush': 'smooth', 'strength': 2})), one('sculpt', strokes({'path': []})),
               one('sculpt', strokes({'path': [[0, 0]]})), one('sculpt', strokes({'path': [[0, 0, float('nan')]]})),
               one('sculpt', strokes({'size': 1})), one('sculpt', {'strokes': [{'brush': 'raise'}]}), one('sculpt', {'strokes': [DAB] * 41}),
               one('sculpt', dict(strokes({}), mask_falloff=.1)), one('sculpt', dict(strokes({}), mask_group='ball')),
               one('voxel_build', {'blend': 2, 'voxel_size': .05}, True), one('voxel_build', {}), one('sculpt_mirror', {}),
               one('sculpt_detail', {'depth': 0}), one('sculpt_detail', {'pattern': 'image'}), one('sculpt_detail', {'image': 'a.png'}),
               one('sculpt_detail', {'pattern': 'image', 'image': '../a.png'}), one('sculpt_detail', {'pattern': 'image', 'image': 'a.exe'}),
               one('sculpt_detail', {'coords': 'uv'}), one('sculpt_detail', {'direction': [0, 0, 0]})]
        for value in bad:
            with self.subTest(value=value['nodes'][-1]), self.assertRaises(ValueError):
                validate_graph(value)
        with self.assertRaises(ValueError) as caught:
            validate_graph(one('sculpt', strokes({}, {'path': [[0, 0, 0], [0, 'a', 0]]})))
        self.assertEqual(caught.exception.path, 'nodes[2].params.strokes[1].path[1]')

    def test_bake_refusals(self):
        good = {'high': 'relief'}
        validate_sop_request(bake_job(good))
        for bake in ({}, {'high': 'none'}, dict(good, maps=[]), dict(good, maps=['ao', 'ao']), dict(good, resolution=300),
                     dict(good, resolution=1024, samples=64), dict(good, wear={'seed': 1}), dict(good, wear={'x': 1}, maps=['color']),
                     dict(good, extra=1), dict(good, low='ball2'), 'relief'):
            with self.subTest(bake=bake), self.assertRaises(ValueError):
                validate_sop_request(bake_job(bake))
        with self.assertRaises(ValueError):  # a side branch without the bake that reads it
            validate_graph(dict((k, v) for k, v in bake_job(good).items() if k in ('nodes', 'connections', 'output')))

    def test_maps_can_be_used_by_a_material(self):
        request = bake_job({'high': 'relief', 'maps': ['normal', 'color']})
        request['materials'] = [{'id': 'skin', 'base_color_texture': 'bake_color', 'normal_texture': 'bake_normal'}]
        request['output_material'] = 'skin'
        graph, _ = validate_sop_request(request)
        values = dict((c[0], c[2]) for c in material_controls(graph['materials'][0]))
        self.assertEqual((values['basecolor_texture'], values['baseNormal_texture']), ('$HIP/bake/color.png', '$HIP/bake/normal.png'))
        self.assertEqual((values['basecolor_textureColorSpace'], values['baseNormal_colorspace']), ('auto', 'linear'))
        request['bake']['maps'].append('metallic')
        request['materials'][0]['metallic_texture'] = 'bake_metallic'
        values = dict((c[0], c[2]) for c in material_controls(validate_sop_request(request)[0]['materials'][0]))
        self.assertEqual(values['metallic_textureColorSpace'], 'linear')
        self.assertEqual((values['metallic'], values['basecolor'], values['rough']), (1., [1., 1., 1.], .3))  # shader: number x map
        request['materials'][0]['roughness_texture'] = 'bake_roughness'
        with self.assertRaises(ValueError):
            validate_sop_request(request)

    def test_images_are_imported(self):
        graph, _ = validate_sop_request(dict(REQUESTS[-1], delivery='hip_bgeo'))
        self.assertEqual(graph['imports'], ['a.png'])

    def test_hints(self):
        said = lambda request: [h['path'] for h in sop_estimate(request)['hints']]
        self.assertEqual(said(one('sculpt', strokes({'mask': 'inside'}, {'strength': 1}))),
                         ['nodes[2].params.strokes[0].mask', 'nodes[2].params.strokes[1].strength'])
        self.assertEqual(said(one('sculpt', strokes({'brush': 'mask'}, {'mask': 'inside'}))), [])


class MeasureTests(unittest.TestCase):
    def test_volume_and_folds(self):
        self.assertAlmostEqual(abs(build.volume(CUBE_FACES, CUBE)), 1)
        self.assertEqual(build.folded(CUBE_FACES, CUBE, CUBE), 0)
        inside_out = [(1 - x, y, z) for x, y, z in CUBE]
        self.assertGreater(build.folded(CUBE_FACES, CUBE, inside_out), 0)
        self.assertEqual(build.change(CUBE_FACES, CUBE, [(x + 1, y, z) for x, y, z in CUBE])['max_move'], 1)

    def test_uv_report(self):
        value = build.uv_report([[(0, 0), (.5, 0), (.5, .5), (0, .5)], [(.6, 0), (1, 0), (1, 1)], [(0, 0), (0, 0), (0, 0)]])
        self.assertEqual((value['islands'], value['faces_without_uv_area'], value['uv_area']), (2, 1, .45))

    def summary(self, item):
        info = {'id': 'x', 'type': 'sculpt', 'points': 8, 'faces': 6, 'bounds_min': [0] * 3, 'bounds_max': [1] * 3, 'edge_length': .05,
                'max_move': .1, 'moved_points': 3, 'folded_faces': 0, 'mask': None,
                'strokes': [{'brush': 'raise', 'touched': 9, 'max_move': .1, 'snap_distance': 0., 'edge_length': .05}]}
        return dict(info, warnings=build.warnings(item, info))

    def test_the_summary_is_checked(self):
        request = dict(one('sculpt', strokes({})), delivery='hip_bgeo')
        good = self.summary(node(one('sculpt', strokes({}))))
        self.assertEqual(good['warnings'], [])
        self.assertEqual(build.verified_sculpts(json.dumps(request), {'sculpts': [good]}), [good])
        for change in ({'id': 'y'}, {'points': 0}, {'strokes': []}, {'warnings': ['folded_faces']}, {'folded_faces': 2}, {'extra': 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                build.verified_sculpts(json.dumps(request), {'sculpts': [dict(copy.deepcopy(good), **change)]})
        with self.assertRaises(ValueError):
            build.verified_sculpts(json.dumps(request), {})
        self.assertIsNone(build.verified_sculpts('{"nodes": []}', {}))

    def test_coarse_and_missing_strokes_are_named(self):
        item = node(one('sculpt', strokes({'radius': .06}, {})))
        info = self.summary(node(one('sculpt', strokes({}))))
        info['strokes'].append(dict(info['strokes'][0], touched=0))
        self.assertEqual(build.warnings(item, info), ['strokes[0]_finer_than_the_mesh', 'strokes[1]_touched_nothing'])

    def test_a_baked_detail_may_be_finer_than_the_mesh(self):
        graph, _ = validate_sop_request(bake_job({'high': 'relief'}))
        self.assertEqual(build.baked_nodes(graph), ['relief'])
        item = [n for n in graph['nodes'] if n['id'] == 'relief'][0]
        info = {'folded_faces': 0, 'max_move': .01, 'edge_length': 1.}
        self.assertEqual(build.warnings(item, info), ['finer_than_the_mesh'])
        self.assertEqual(build.warnings(item, info, True), [])

    def test_refusals_reach_the_reply(self):
        for text in ('sculpting node x: made no surface', 'bake: the uv of x has no area'):
            self.assertEqual(build.worker_sculpt_error('Traceback\nValueError: %s\n' % text), text)
        self.assertIsNone(build.worker_sculpt_error('ValueError: other'))


class BakeFileTests(unittest.TestCase):
    def test_pixels(self):
        flat = bake_build.pixels('normal', [0, 0, 1, 0, 1, 0], [2, 0])
        self.assertEqual(flat, [128, 128, 255, 255] * 2)
        self.assertEqual(bake_build.pixels('normal', [0, 1, 0], [2], flip_green=1)[1], 0)
        self.assertEqual(bake_build.pixels('height', [.1, -.1], [2, 1], height_range=.1), [255] * 4 + [0, 0, 0, 255])
        self.assertEqual(bake_build.pixels('curvature', [0.], [2])[0], 128)

    def test_files_are_read_again(self):
        from material_pack import write_png
        import hashlib
        request = bake_job({'high': 'relief', 'maps': ['normal'], 'resolution': 128})
        with tempfile.TemporaryDirectory() as job:
            os.makedirs(os.path.join(job, 'artifacts', 'bake'))
            path = os.path.join(job, 'artifacts', 'bake', 'normal.png')
            write_png(path, [128, 128, 255, 255] * 128 * 128, 128)
            with open(path, 'rb') as stream:
                data = stream.read()
            info = {'low': 'shade', 'high': 'relief', 'surface': 'fine', 'details': 1, 'resolution': 128, 'texel_size': .01, 'covered': .5,
                    'missed': 0., 'uv_overlap': 0., 'low_normals': True, 'max_height': .1, 'height_range': .1, 'distances': {}, 'seconds': 1.,
                    'files': {'normal': {'file': 'bake/normal.png', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                                         'mean_rgb': [.5, .5, 1.]}}, 'warnings': []}
            from unittest import mock
            with mock.patch('file_security.check_path'):
                read = lambda claimed: bake_build.verified_bake(job, json.dumps(request), {'bake': claimed})
                self.assertTrue(read(info)['files']['normal']['verified_outside_houdini'])
                for change in ({'high': 'fine'}, {'missed': .5}, {'files': {}}, {'files': {'normal': dict(info['files']['normal'], bytes=1)}}):
                    with self.subTest(change=change), self.assertRaises(ValueError):
                        read(dict(info, **change))
                with self.assertRaises(ValueError):
                    bake_build.verified_bake(job, '{"nodes": []}', {})


if __name__ == '__main__':
    unittest.main()
