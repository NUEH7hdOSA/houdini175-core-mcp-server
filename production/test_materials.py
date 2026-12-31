import unittest

from material_spec import material_controls
from production_adapter import input_schema
from schema import validate_sop_request

NODES = [{'id': 'body', 'type': 'box', 'params': {}}, {'id': 'ball', 'type': 'sphere', 'params': {}},
         {'id': 'all', 'type': 'merge', 'params': {}}]
LINKS = [{'src': 'body', 'dst': 'all', 'input': 0}, {'src': 'ball', 'dst': 'all', 'input': 1}]


def request(**extra):
    return dict({'nodes': NODES, 'connections': LINKS, 'output': 'all'}, **extra)


class MaterialTests(unittest.TestCase):
    def test_defaults_and_controls(self):
        graph, _ = validate_sop_request(request(materials=[{'id': 'gold', 'base_color': [1, .7, .2], 'metallic': 1}],
                                                output_material='gold'))
        gold = graph['materials'][0]
        self.assertEqual((gold['metallic'], gold['roughness'], gold['use_point_color'], graph['output_material']),
                         (1., .3, 1, 'gold'))
        controls = material_controls(gold)
        self.assertIn(('basecolor', 'tuple', [1., .7, .2]), controls)
        self.assertIn(('metallic', 'scalar', 1.), controls)

    def test_light_under_the_skin_is_set_only_when_asked(self):
        plain, skin = validate_sop_request(request(materials=[
            {'id': 'plain'}, {'id': 'skin', 'subsurface': .5, 'subsurface_color': [1, .4, .3], 'subsurface_distance': .004}]))[0]['materials']
        self.assertFalse([c for c in material_controls(plain) if c[0].startswith('sss')])
        self.assertEqual([c for c in material_controls(skin) if c[0].startswith('sss')],
                         [('sss', 'scalar', .5), ('ssscolor', 'tuple', [1., .4, .3]), ('sssdist', 'scalar', .004)])
        for bad in ({'subsurface': 2}, {'subsurface_distance': .1}, {'subsurface': 1, 'subsurface_distance': -1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_sop_request(request(materials=[dict(bad, id='a')]))

    def test_scene_objects_take_materials(self):
        graph, _ = validate_sop_request(request(
            materials=[{'id': 'red', 'base_color': [1, 0, 0]}, {'id': 'glass', 'transparency': 1, 'roughness': 0}],
            scene={'objects': [{'id': 'a', 'source': 'body', 'material': 'red'}, {'id': 'b', 'source': 'ball', 'material': 'glass'},
                               {'id': 'c', 'source': 'ball'}]}))
        self.assertEqual([o['material'] for o in graph['scene']['objects']], ['red', 'glass', ''])

    def test_bad_materials_are_refused(self):
        for extra in ({'materials': []}, {'materials': [{'base_color': [1, 1, 1]}]},
                      {'materials': [{'id': 'a', 'roughness': 2}]}, {'materials': [{'id': 'a', 'base_color': [1, 1]}]},
                      {'materials': [{'id': 'a', 'shader': 'x'}]}, {'materials': [{'id': 'a'}, {'id': 'a'}]},
                      {'materials': [{'id': 'a', 'use_point_color': True}]}, {'materials': [{'id': 'a', 'metallic': float('nan')}]},
                      {'materials': [{'id': 'm%d' % i} for i in range(9)]},
                      {'output_material': 'none'}, {'materials': [{'id': 'a'}], 'output_material': 'b'},
                      {'materials': [{'id': 'a'}], 'output_material': '/mat/a'},
                      {'materials': [{'id': 'a'}], 'scene': {'objects': [{'id': 'o', 'source': 'body', 'material': 'b'}]}}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_sop_request(request(**extra))

    def test_schema(self):
        props = input_schema()['properties']
        self.assertEqual(props['materials']['maxItems'], 8)
        self.assertIn('material', props['scene']['properties']['objects']['items']['properties'])


if __name__ == '__main__':
    unittest.main()
