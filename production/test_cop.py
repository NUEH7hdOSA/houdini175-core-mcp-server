import io
import json
import os
import re
import unittest

from cop_build import _node_controls
from cop_catalog import CATALOG, controls
from cop_patterns import INTERNAL
from cop_spec import MAX_NODES, validate_textures
from material_spec import material_controls
from production_adapter import input_schema
from schema import validate_sop_request

HERE = os.path.dirname(os.path.abspath(__file__))
with io.open(os.path.join(HERE, 'cop_catalog_parms_175.json'), encoding='utf-8') as handle:
    FIXTURE = json.load(handle)


def T(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


class CopCatalogFixtureTests(unittest.TestCase):
    def test_every_control_exists_in_houdini_17_5(self):
        for kind, entry in CATALOG.items():
            parms = FIXTURE['types'][entry['op']]['parms']
            params = dict((k, s[3]) for k, s in entry['params'].items())
            if kind == 'cop_image':
                params.update(file='bake/ao', color_space='linear')
            for name, mode, value in _node_controls({'type': kind, 'params': params}, 64):
                key = name if name in parms else re.sub(r'\d+', '#', name)
                with self.subTest(kind=kind, parm=name):
                    self.assertIn(key, parms)
                    if mode == 'menu':
                        self.assertIn(value, parms[key]['menu'])
                    if mode == 'tuple':
                        self.assertEqual(len(value), parms[key]['n'])

    def test_input_counts_match_houdini(self):
        for kind, entry in CATALOG.items():
            lo, hi = FIXTURE['types'][entry['op']]['inputs']
            self.assertTrue(lo <= entry['inputs'] <= hi or (entry['inputs'] == 0 and lo == 0), kind)


class TextureRequestTests(unittest.TestCase):
    def graph(self, textures, **extra):
        return dict({'nodes': [{'id': 'g', 'type': 'grid', 'params': {}}], 'connections': [], 'output': 'g',
                     'textures': textures}, **extra)

    def test_texture_graph_and_material_binding(self):
        textures = {'resolution': 128, 'nodes': [T('n', 'cop_noise'), T('r', 'cop_ramp'), T('m', 'cop_over')],
                    'connections': [L('n', 'm'), L('r', 'm', 1)], 'outputs': ['m', 'n']}
        graph, _ = validate_sop_request(self.graph(textures, materials=[{'id': 'p', 'base_color_texture': 'm', 'roughness_texture': 'n'}],
                                                   output_material='p'))
        self.assertEqual(graph['textures']['outputs'], ['m', 'n'])
        settings = material_controls(graph['materials'][0])
        self.assertIn(('basecolor_texture', 'text', '$HIP/cop/m.png'), settings)
        self.assertIn(('rough_useTexture', 'scalar', 1), settings)
        self.assertIn(('metallic_useTexture', 'scalar', 0), settings)

    def test_contrast_maps_to_scale_and_offset(self):
        self.assertEqual(controls('cop_contrast', {'contrast': 2., 'center': .5}), [('global', 'tuple', [2., -.5])])

    def test_bad_texture_graphs(self):
        ok = [T('n', 'cop_noise')]
        for textures in ({'nodes': ok, 'outputs': ['n'], 'resolution': 300}, {'nodes': ok, 'outputs': []},
                         {'nodes': ok, 'outputs': ['x']}, {'nodes': [T('n', 'cop_vexgenerate')], 'outputs': ['n']},
                         {'nodes': [T('n', 'cop_font', text='$HIP')], 'outputs': ['n']},
                         {'nodes': [T('n', 'cop_font', text='`ls`')], 'outputs': ['n']},
                         {'nodes': ok + [T('b', 'cop_blur')], 'outputs': ['n']},
                         {'nodes': ok + [T('b', 'cop_blur')], 'connections': [L('n', 'b')], 'outputs': ['n']},
                         {'nodes': ok + [T('o', 'cop_over')], 'connections': [L('n', 'o')], 'outputs': ['o']},
                         {'nodes': ok + [T('b', 'cop_blur', size=100.)], 'connections': [L('n', 'b')], 'outputs': ['b']},
                         {'nodes': [T('n%d' % i, 'cop_noise') for i in range(MAX_NODES + 1)], 'outputs': ['n0']},
                         {'nodes': [T('n%d' % i, 'cop_noise') for i in range(7)], 'outputs': ['n%d' % i for i in range(4)],
                          'resolution': 1024},
                         {'nodes': [T('c', 'cop_clamp', low=.5, high=.5), T('n', 'cop_noise')], 'outputs': ['c']},
                         {'nodes': ok, 'outputs': ['n'], 'file': 'x.png'}):
            with self.subTest(textures=textures), self.assertRaises(ValueError):
                validate_textures(textures)
        with self.assertRaises(ValueError):
            validate_sop_request(self.graph({'nodes': ok, 'outputs': ['n']}, materials=[{'id': 'p', 'base_color_texture': 'other'}]))
        with self.assertRaises(ValueError):
            validate_sop_request(dict(self.graph(None), materials=[{'id': 'p', 'base_color_texture': 'n'}]))

    def test_schema(self):
        textures = input_schema()['properties']['textures']
        self.assertEqual(len(textures['properties']['nodes']['items']['oneOf']), len(CATALOG) - len(INTERNAL))


if __name__ == '__main__':
    unittest.main()
