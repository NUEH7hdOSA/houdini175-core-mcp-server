import copy
import struct
import unittest

from schema import validate_graph
from sop_controls import houdini_type, settings
from fabric_textures import RECIPES, recipe_settings
from glb_proof import compare, decode
from test_glb_proof import encoded, mesh


def fabric_graph(**params):
    return {'nodes': [{'id': 'coat', 'type': 'box', 'params': {}},
                      {'id': 'cloth', 'type': 'fabric', 'params': params}],
            'connections': [{'src': 'coat', 'dst': 'cloth', 'input': 0}], 'output': 'cloth'}


class FabricVocabularyTests(unittest.TestCase):
    def test_fabric_controls_bind_a_job_material(self):
        node = validate_graph(fabric_graph(recipe=1, tint=[.2, .3, .4]))['nodes'][1]
        self.assertEqual(houdini_type('fabric'), 'material')
        self.assertEqual(settings(node), [('num_materials', 'scalar', 1),
                                          ('shop_materialpath1', 'text', '/mat/cloth')])

    def test_fabric_bounds(self):
        for params in ({'recipe': len(RECIPES)}, {'recipe': -1}, {'tint': [1.2, 0, 0]}, {'path': '/obj'}):
            with self.assertRaises(ValueError):
                validate_graph(fabric_graph(**params))
        graph = fabric_graph()
        graph['connections'] = []
        graph['nodes'] = graph['nodes'][1:]
        with self.assertRaises(ValueError):
            validate_graph(graph)

    def test_recipes_are_bounded_noise(self):
        self.assertEqual(sorted(RECIPES), ['cloth', 'hair', 'leather', 'skin'])
        for index in range(len(RECIPES)):
            spec = recipe_settings(index)
            self.assertTrue(0 < spec['low'] < spec['high'] <= 1)
            self.assertTrue(0 < spec['roughness'] <= 1)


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


class FabricGlbTests(unittest.TestCase):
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
