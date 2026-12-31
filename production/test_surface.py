"""Pattern, mask and blend nodes, cop_image and the surface block: rules, generated VEX and the graph they make (no Houdini)."""
import hashlib
import json
import os
import re
import tempfile
import unittest

import cop_patterns
import cop_vex
from cop_catalog import CATALOG
from cop_image import check_job_images, copy_job_images, copy_name, hip_path
from cop_spec import output_format, textures_schema, validate_textures
from file_io import _copy
from material_spec import material_controls
from native_readback import verified_native_delivery  # noqa: F401  (imports with the surface rules)
from schema import validate_sop_request
from surface_looks import LOOKS
from surface_presets import MATERIALS
from surface_spec import OUTPUTS, compile_surface, surface_schema, validate_surface

SOLID = [m for m in OUTPUTS if m != 'opacity']
JOB, SHA = 'a' * 32, 'b' * 64


def T(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


def one(kind, inputs=0, **params):
    names = 'abc'[:inputs]
    return {'nodes': [T(n, 'cop_tile_noise') for n in names] + [T('x', kind, **params)],
            'connections': [L(n, 'x', i) for i, n in enumerate(names)], 'outputs': ['x']}


def code(textures):
    checked = validate_textures(textures)
    return cop_vex.snippet(checked['nodes'][-1], [l['input'] for l in checked['connections'] if l['dst'] == checked['nodes'][-1]['id']])


def request(**blocks):
    return dict({'delivery': 'hip_bgeo', 'nodes': [T('b', 'box'), T('u', 'uvunwrap')], 'connections': [L('b', 'u')], 'output': 'u'}, **blocks)


def layered(*layers, **more):
    return validate_textures(compile_surface(validate_surface(dict({'layers': list(layers)}, **more))), True)


PUBLIC = sorted(set(cop_patterns.ENTRIES) - set(cop_patterns.INTERNAL))


class NodeTests(unittest.TestCase):
    def test_every_node_validates_and_writes_plain_vex(self):
        for kind in PUBLIC:
            entry = CATALOG[kind]
            for count in sorted(set((entry.get('min_inputs', entry['inputs']), entry['inputs']))):
                with self.subTest(kind=kind, inputs=count):
                    text = code(one(kind, count))
                    self.assertFalse(set('$`#@') & set(text))
                    self.assertEqual(text.count('{'), text.count('}'))
                    self.assertEqual(text.count('('), text.count(')'))
                    read = set(int(n) for n in re.findall(r'cinput\((\d)', text))
                    self.assertEqual(read, set(range(count)))

    def test_ints_are_made_float_before_they_meet_floats(self):
        """VEX gives int * float the type of the left operand, so a bare int name may not start such a product."""
        for kind in PUBLIC:
            text = code(one(kind, CATALOG[kind]['inputs']))
            ints = set(re.findall(r'\bint (\w+)', text))
            for left, right in re.findall(r'(?<![\w.(])(\w+) [*/] ([\w.]+)', text):
                if left in ints or left.isdigit():
                    self.assertTrue(right in ints or right.isdigit(), (kind, left, right))

    def test_tiling_rules(self):
        validate_textures(one('cop_bricks', cells=[3, 7], shift=0))
        for bad in (one('cop_bricks', cells=[3, 7]), one('cop_weave', cells=[3, 4]), one('cop_weave', cells=[6, 8], pattern='twill'),
                    one('cop_scales', cells=[4, 5]), one('cop_strands', cells=[10, 4], clump=3),
                    one('cop_tile_noise', cells=[2.5, 3]), one('cop_tile_noise', cells=[0, 3])):
            with self.assertRaises(ValueError):
                validate_textures(bad)

    def test_stops(self):
        validate_textures(one('cop_gradient_map', 1, stops=[[0, 0, 0, 0], [.5, 1, 0, 0], [1, 1, 1, 1]]))
        for stops in ([[0, 0, 0, 0]], [[0, 0, 0, 0], [0, 1, 1, 1]], [[0, 0, 0], [1, 1, 1]], [[0, 0, 0, 0], [1, 1, 1, 2]], 'x'):
            with self.assertRaises(ValueError):
                validate_textures(one('cop_gradient_map', 1, stops=stops))

    def test_optional_inputs(self):
        for kind, count in (('cop_mask_mix', 1), ('cop_height_mix', 1), ('cop_wear_mask', 0)):
            with self.assertRaises(ValueError):
                validate_textures(one(kind, count))
        self.assertNotIn('tx_px2', code(one('cop_mask_mix', 2)))
        self.assertIn('tx_px2', code(one('cop_mask_mix', 3)))

    def test_color_space_defaults(self):
        for kind, space in (('cop_tile_noise', 'linear'), ('cop_normal_mix', 'linear'), ('cop_gradient_map', 'srgb'), ('cop_mask_mix', 'srgb')):
            self.assertEqual(output_format(validate_textures(one(kind, CATALOG[kind]['inputs'])), 'x')[0], space)

    def test_internal_nodes_are_not_for_clients(self):
        for kind in cop_patterns.INTERNAL:
            with self.assertRaises(ValueError):
                validate_textures(one(kind, 1))
        offered = [v['properties']['type']['const'] for v in textures_schema()['properties']['nodes']['items']['oneOf']]
        self.assertEqual(sorted(offered), sorted(set(CATALOG) - set(cop_patterns.INTERNAL)))


class PixelTests(unittest.TestCase):
    def test_numpy_and_the_loop_write_the_same_bytes(self):
        import random
        import struct
        from cop_build import _fast_pixels, _pixels
        from material_pack import png_scanlines
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest('numpy is optional')
        values = [random.uniform(-.2, 1.2) for _ in range(61)] + [0., 1., float('nan')]

        class Cop(object):
            data = {'C': values * 3, 'A': values}

            def cook(self, force):
                pass

            def xRes(self):
                return 8
            yRes = xRes

            def planes(self):
                return ('C', 'A')

            def allPixels(self, plane):
                return struct.unpack('%df' % len(self.data[plane]), self.allPixelsAsString(plane))

            def allPixelsAsString(self, plane):
                return struct.pack('%df' % len(self.data[plane]), *self.data[plane])
        from unittest import mock
        for space in ('srgb', 'linear'):
            for opaque in (False, True):
                fast = _fast_pixels(Cop(), 8, space, opaque)
                with mock.patch('cop_build._fast_pixels', return_value=None):
                    slow = _pixels(Cop(), 8, space, opaque)
                self.assertEqual(list(fast), slow)
                self.assertEqual(png_scanlines(fast, 8), png_scanlines(slow, 8))


class ImageTests(unittest.TestCase):
    def image(self, **params):
        return validate_textures(one('cop_image', **params))['nodes'][0]['params']

    def test_sources(self):
        own = self.image(file='bake/curvature')
        self.assertEqual((hip_path(own), own['color_space']), ('$HIP/bake/curvature.png', 'linear'))
        self.assertEqual(self.image(file='bake/color')['color_space'], 'srgb')
        self.assertEqual(hip_path(self.image(file='Photo 1.jpg')), '$HIP/imports/Photo 1.jpg')
        earlier = self.image(file='bake/ao.png', job=JOB, sha256=SHA)
        self.assertEqual(copy_name(earlier), 'job_%s_bake_ao.png' % JOB)

    def test_refused(self):
        for params in ({}, {'file': 'bake/nothing'}, {'file': '../x.png'}, {'file': 'a/b.png'}, {'file': 'x.txt'}, {'file': 'C:/x.png'},
                       {'file': 'bake/ao.png'}, {'file': 'bake/ao.png', 'job': JOB}, {'file': 'x.png', 'job': JOB, 'sha256': SHA},
                       {'file': 'cop/a.png', 'job': JOB, 'sha256': SHA}, {'file': 'job_x.png'}, {'file': 'x.png', 'job': 'A' * 32}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                self.image(**params)

    def test_copies_are_imports_and_bake_maps_must_exist(self):
        graph = validate_sop_request(request(textures=one('cop_image', file='bake/ao.png', job=JOB, sha256=SHA)))[0]
        self.assertEqual(graph['imports'], ['job_%s_bake_ao.png' % JOB])
        with self.assertRaises(ValueError):
            validate_sop_request(request(textures=one('cop_image', file='bake/ao')))
        with self.assertRaises(ValueError):
            validate_sop_request(request(textures=one('cop_image', file='bake/curvature'), bake={'high': 'b', 'low': 'u', 'resolution': 256}))
        validate_sop_request(request(textures=one('cop_image', file='bake/ao'), bake={'high': 'b', 'low': 'u', 'resolution': 256}))
        with self.assertRaises(ValueError):
            validate_sop_request(request(textures=one('cop_image', file='bake/ao'), bake={'high': 'b', 'low': 'u', 'resolution': 512}))

    def test_an_earlier_job_is_checked_and_copied(self):
        with tempfile.TemporaryDirectory() as runs:
            made = os.path.join(runs, JOB, 'artifacts', 'bake')
            os.makedirs(made)
            data = b'picture'
            sha = hashlib.sha256(data).hexdigest()
            for path, content in ((os.path.join(made, 'ao.png'), data),
                                  (os.path.join(runs, JOB, 'PROCESS.json'), b'{"sop_readback_verified": true}'),
                                  (os.path.join(runs, JOB, 'artifacts', 'RESULT.json'),
                                   json.dumps({'bake': {'files': {'ao': {'sha256': sha}}}}).encode())):
                with open(path, 'wb') as handle:
                    handle.write(content)
            graph = {'textures': validate_textures(one('cop_image', file='bake/ao.png', job=JOB, sha256=sha))}
            check_job_images(graph, runs)
            out = os.path.join(runs, 'c' * 32, 'artifacts')
            os.makedirs(out)
            self.assertEqual([r['sha256'] for r in copy_job_images(graph, out, out, _copy)], [sha])
            with self.assertRaises(ValueError):
                check_job_images({'textures': validate_textures(one('cop_image', file='bake/ao.png', job=JOB, sha256=SHA))}, runs)
            with open(os.path.join(made, 'ao.png'), 'wb') as handle:
                handle.write(b'changed')
            with self.assertRaises(ValueError):
                check_job_images(graph, runs)


class SurfaceTests(unittest.TestCase):
    def test_every_material_and_every_mask(self):
        for name in MATERIALS:
            for scale in (.2, 1, 5):
                layered({'material': name, 'scale': scale})
        masks = [{}, {'where': 'noise', 'invert': 1}, {'where': 'edges'}, {'where': 'hollows'}, {'where': 'high'}, {'where': 'low'},
                 {'pattern': {'type': 'bricks', 'output': 'mask'}}, {'pattern': {'type': 'scratches'}, 'amount': .3}, {'image': {'file': 'm.png'}}]
        for mask in masks:
            layered({'material': 'steel'}, {'material': 'rust', 'mask': mask}, outputs=SOLID)
        layered(*[{'material': 'soil', 'mask': {'where': 'hollows'} if i else {}} for i in range(6)], outputs=SOLID)

    def test_values_and_defaults(self):
        layer = validate_surface({'layers': [{'material': 'paint', 'color': [.4, .1, .1], 'seed': 9}]})['layers'][0]
        self.assertEqual((layer['color'], layer['metallic'], layer['pattern']['params']['seed']), ([.4, .1, .1], 0., 9))
        self.assertAlmostEqual(layer['color2'][0], .5)
        self.assertNotEqual(*[validate_surface({'layers': [{'material': 'rust'}], 'seed': s})['layers'][0]['seed'] for s in (1, 2)])

    def test_bad_blocks_name_the_field(self):
        for surface, path in (({'layers': []}, 'surface.layers'), ({'layers': [{'material': 'cheese'}]}, 'surface.layers[0].material'),
                              ({'layers': [{}] * 7}, 'surface.layers'), ({'layers': [{'mask': {'where': 'noise'}}]}, 'surface.layers[0].mask'),
                              ({'layers': [{}, {'mask': {'where': 'edges', 'amount': 2}}]}, 'surface.layers[1].mask.amount'),
                              ({'layers': [{'pattern': {'type': 'x'}}]}, 'surface.layers[0].pattern.type'),
                              ({'layers': [{'pattern': {'type': 'cells', 'style': 'smooth'}}]}, 'surface.layers[0].pattern'),
                              ({'layers': [{}], 'outputs': ['x']}, 'surface.outputs'), ({'layers': [{}], 'bake': 1}, 'surface.bake'),
                              ({'layers': [{'roughness': .5}]}, 'surface.layers[0].roughness')):
            with self.subTest(path=path), self.assertRaises(ValueError) as caught:
                validate_surface(surface)
            self.assertEqual(getattr(caught.exception, 'path', None), path)

    def test_apply_makes_the_material(self):
        graph = validate_sop_request(request(surface={'layers': [{'material': 'gold'}], 'apply': 1, 'outputs': ['orm']}))[0]
        self.assertEqual(graph['textures']['outputs'], ['base_color', 'normal', 'roughness', 'metallic', 'orm'])
        self.assertEqual(graph['output_material'], 'surface')
        self.assertIn(('basecolor_texture', 'text', '$HIP/cop/base_color.png'), material_controls(graph['materials'][0]))
        for more in ({'materials': [{'id': 'm'}]}, {'textures': one('cop_tile_noise')}):
            with self.assertRaises(ValueError):
                validate_sop_request(request(surface={'layers': [{}], 'apply': 1}, **more))

    def test_bake_maps_feed_masks_normal_and_ao(self):
        bake = {'high': 'b', 'low': 'u', 'maps': ['normal', 'ao', 'curvature']}
        layers = [{'material': 'paint'}, {'material': 'steel', 'mask': {'where': 'edges'}}, {'material': 'dirt', 'mask': {'where': 'hollows'}}]
        graph = validate_sop_request(request(bake=bake, surface={'bake': 1, 'layers': layers}))[0]
        links = graph['textures']['connections']
        for link in (L('baked_curvature', 'l1_mask'), L('baked_curvature', 'l2_mask'), L('baked_ao', 'l2_mask', 2), L('baked_normal', 'normal', 1)):
            self.assertIn(link, links)
        self.assertNotIn('imports', graph)
        graph = validate_sop_request(request(surface={'bake': {'job': JOB, 'curvature': SHA}, 'layers': layers}))[0]
        self.assertEqual(graph['imports'], ['job_%s_bake_curvature.png' % JOB])

    def test_every_look_compiles(self):
        for name, look in LOOKS.items():
            with self.subTest(look=name):
                self.assertEqual(len(set(l['name'] for l in look['layers'])), len(look['layers']))
                for scale in (.3, 1, 4):
                    layered_look = validate_surface({'look': name, 'scale': scale, 'resolution': 1024, 'outputs': list(OUTPUTS) if look.get('cutout') else SOLID})
                    validate_textures(compile_surface(layered_look), True)

    def test_a_shared_pattern_is_cooked_once(self):
        nodes = validate_textures(compile_surface(validate_surface({'look': 'leopard'})), True)['nodes']
        self.assertEqual(sum(n['type'] == 'cop_strands' for n in nodes), 1)

    def test_a_look_is_changed_by_layer_name(self):
        plain = validate_surface({'look': 'zebra'})
        self.assertEqual(plain['height_scale'], LOOKS['zebra']['height_scale'])
        changed = validate_surface({'look': 'zebra', 'height_scale': .01, 'changes': {'stripes': {'color': [.1, 0, 0], 'mask': {'amount': .3}}}, 'layers': [{'material': 'dust', 'mask': {'where': 'hollows'}}]})
        self.assertEqual((len(changed['layers']), changed['height_scale'], changed['layers'][1]['color']), (3, .01, [.1, 0., 0.]))
        self.assertEqual(changed['layers'][1]['mask']['amount'], .3)
        self.assertEqual(changed['layers'][1]['mask']['pattern'], plain['layers'][1]['mask']['pattern'])   # the rest of the mask stays
        self.assertEqual(len(validate_surface({'look': 'old_tree', 'changes': {'moss': 0}})['layers']), 2)
        self.assertEqual(LOOKS['zebra']['layers'][1]['color'], [.004, .003, .003])   # the data itself is untouched

    def test_the_seed_moves_layers_that_share_a_pattern_together(self):
        for seed in (1, 40, 9999):
            for name in ('zebra', 'old_brick_wall', 'forest_floor'):
                layers = validate_surface({'look': name, 'seed': seed})['layers']
                pairs = {'zebra': (0, 1), 'old_brick_wall': (0, 1), 'forest_floor': (2, 3)}[name]
                self.assertEqual(*[layers[i]['pattern'] for i in pairs])
        self.assertNotEqual(*[validate_surface({'look': 'zebra', 'seed': s})['layers'][0]['pattern']['params']['seed'] for s in (1, 2)])

    def test_bad_looks_name_the_field(self):
        for surface, path in (({}, 'surface.layers'), ({'look': 'unicorn'}, 'surface.look'), ({'look': ['zebra']}, 'surface.look'),
                              ({'look': 'zebra', 'changes': {'moss': 0}}, 'surface.changes'), ({'layers': [{}], 'changes': {}}, 'surface.changes'),
                              ({'look': 'zebra', 'changes': {'coat': 0}}, 'surface.changes.coat'), ({'look': 'zebra', 'changes': {'coat': {'colour': 1}}}, 'surface.changes.coat'),
                              ({'look': 'zebra', 'changes': []}, 'surface.changes'), ({'look': 'zebra', 'layers': {}}, 'surface.layers'),
                              ({'look': 'zebra', 'layers': [{}] * 5}, 'surface.layers'), ({'look': 'zebra', 'outputs': ['opacity']}, 'surface.outputs')):
            with self.subTest(surface=surface), self.assertRaises(ValueError) as caught:
                validate_surface(surface)
            self.assertEqual(getattr(caught.exception, 'path', None), path)

    def test_own_mask_is_the_outline_of_the_same_leaves(self):
        surface = validate_surface({'layers': [{'material': 'soil'}, {'material': 'leaves'}]})
        mask = surface['layers'][1]['mask']
        self.assertEqual(mask['where'], 'own')
        self.assertEqual(mask['pattern']['params'], dict(surface['layers'][1]['pattern']['params'], output='mask'))
        nodes = dict((n['id'], n) for n in layered({'material': 'soil'}, {'material': 'gravel', 'mask': {'where': 'own'}})['nodes'])
        self.assertEqual(nodes['l1_mask']['type'], 'cop_scan')

    def test_cutout_puts_the_outline_into_alpha_and_the_material(self):
        graph = validate_sop_request(request(surface={'look': 'leaf', 'apply': 1, 'outputs': ['base_color']}))[0]
        self.assertIn('opacity', graph['textures']['outputs'])
        self.assertEqual(output_format(graph['textures'], 'base_color'), ('srgb', False))
        self.assertIn(L('cut_shape', 'base_color', 1), graph['textures']['connections'])
        controls = material_controls(graph['materials'][0])
        self.assertIn(('opaccolor_texture', 'text', '$HIP/cop/opacity.png'), controls)
        self.assertIn(('opaccolor_textureColorSpace', 'text', 'linear'), controls)
        solid = validate_sop_request(request(surface={'look': 'zebra', 'apply': 1}))[0]
        self.assertEqual(output_format(solid['textures'], 'base_color'), ('srgb', True))
        self.assertFalse([c for c in material_controls(solid['materials'][0]) if c[0].startswith('opaccolor')])

    def test_schema_lists_the_materials(self):
        layer = surface_schema()['properties']['layers']['items']['properties']
        self.assertEqual(layer['material']['enum'], sorted(MATERIALS))


if __name__ == '__main__':
    unittest.main()
