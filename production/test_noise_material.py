import copy
import unittest

from schema import validate_graph
from sop_controls import houdini_type, settings
from noise_materials import SIZE, baked_pixels, detail_values
from glb_proof import compare, decode
from test_glb_proof import encoded, mesh


def material_graph(**params):
    return {'nodes': [{'id': 'body', 'type': 'box', 'params': {}},
                      {'id': 'cloth', 'type': 'noise_material', 'params': params}],
            'connections': [{'src': 'body', 'dst': 'cloth', 'input': 0}], 'output': 'cloth'}


class NoiseMaterialVocabularyTests(unittest.TestCase):
    def test_tint_is_baked_into_the_texture(self):
        self.assertEqual(len(baked_pixels([1., .5], [.2, .5, 1.])), 8)
        rgba = baked_pixels([1., .5], [.2, .5, 1.])
        self.assertEqual(rgba[:4], [124, 188, 255, 255])
        self.assertEqual(rgba[4:], [58, 92, 128, 255])
        self.assertEqual(baked_pixels([0.], [1., 1., 1.]), [0, 0, 0, 255])

    def test_controls_bind_a_job_material(self):
        node = validate_graph(material_graph(tint=[.2, .3, .4], frequency=[3., 30.], weave=8))['nodes'][1]
        self.assertEqual(houdini_type('noise_material'), 'material')
        self.assertEqual(node['params']['frequency'], [3., 30.])
        self.assertEqual(node['params']['contrast'], .3)
        self.assertEqual(settings(node), [('num_materials', 'scalar', 1),
                                          ('shop_materialpath1', 'text', '/mat/cloth')])

    def test_bounds(self):
        for params in ({'tint': [1.2, 0, 0]}, {'frequency': [0., 1.]}, {'frequency': [8.]}, {'turbulence': 0},
                       {'seed': 10000}, {'contrast': 1.5}, {'weave': 33}, {'weave': 1.5}, {'roughness': -.1},
                       {'metallic': 2}, {'recipe': 0}, {'path': '/obj'}):
            with self.assertRaises(ValueError):
                validate_graph(material_graph(**params))
        graph = material_graph()
        graph['connections'] = []
        graph['nodes'] = graph['nodes'][1:]
        with self.assertRaises(ValueError):
            validate_graph(graph)

    def test_detail_values_respect_contrast_and_weave(self):
        noise = [float(i % 7) for i in range(SIZE * SIZE)]
        flat = detail_values(noise, {'contrast': .4, 'weave': 0})
        self.assertAlmostEqual(min(flat), .6)
        self.assertAlmostEqual(max(flat), 1.)
        woven = detail_values(noise, {'contrast': .4, 'weave': 8})
        self.assertNotEqual(flat, woven)
        self.assertTrue(all(.6 - 1e-9 <= v <= 1. for v in woven))
        self.assertEqual(set(detail_values(noise, {'contrast': 0., 'weave': 4})), {1.})


def with_material(name='cloth', png=b'\x89PNG\r\n\x1a\nxx'):
    faces, doc, blob = mesh()
    for corner in faces[0]:
        corner.extend([None, name])
    offset = len(blob)
    blob += png + b'\0' * ((-len(png)) % 4)
    doc['bufferViews'].append({'buffer': 0, 'byteOffset': offset, 'byteLength': len(png)})
    doc['buffers'][0]['byteLength'] = len(blob)
    doc['images'] = [{'mimeType': 'image/png', 'bufferView': 4}]
    doc['textures'] = [{'source': 0}]
    doc['materials'] = [{'name': name, 'pbrMetallicRoughness': {'baseColorTexture': {'index': 0},
                                                                'baseColorFactor': [.2, .3, .4, 1]}}]
    doc['meshes'][0]['primitives'][0]['material'] = 0
    return faces, doc, blob


class NoiseMaterialGlbTests(unittest.TestCase):
    def test_materials_are_refused_without_request(self):
        faces, doc, blob = with_material()
        with self.assertRaises(ValueError):
            decode(encoded(doc, blob))

    def test_material_names_follow_source_faces(self):
        faces, doc, blob = with_material()
        result = compare(copy.deepcopy(faces), *decode(encoded(doc, blob), materials={'cloth'}))
        self.assertEqual(result['source_material_corners'], 4)
        wrong = copy.deepcopy(faces)
        wrong[0][0][4] = 'skin'
        with self.assertRaises(ValueError):
            compare(wrong, *decode(encoded(doc, blob), materials={'cloth', 'skin'}))

    def test_material_must_embed_png_and_be_requested(self):
        faces, doc, blob = with_material(png=b'GIF89a__')
        with self.assertRaises(ValueError):
            decode(encoded(doc, blob), materials={'cloth'})
        faces, doc, blob = with_material()
        with self.assertRaises(ValueError):
            decode(encoded(doc, blob), materials={'skin'})


if __name__ == '__main__':
    unittest.main()
