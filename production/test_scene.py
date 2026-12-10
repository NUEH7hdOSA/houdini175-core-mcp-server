import unittest

from production_adapter import input_schema
from scene_spec import scene_controls, validate_scene
from schema import validate_sop_request

NODES = [{'id': 'body', 'type': 'box', 'params': {}}, {'id': 'wheel', 'type': 'tube', 'params': {}},
         {'id': 'all', 'type': 'merge', 'params': {}}]
LINKS = [{'src': 'body', 'dst': 'all', 'input': 0}, {'src': 'wheel', 'dst': 'all', 'input': 1}]


def request(objects, **extra):
    return dict({'nodes': NODES, 'connections': LINKS, 'output': 'all', 'scene': {'objects': objects}}, **extra)


class SceneTests(unittest.TestCase):
    def test_objects_with_parents_and_transforms(self):
        graph, _ = validate_sop_request(request([
            {'id': 'car', 'source': 'body', 'translate': [0, 1, 0]},
            {'id': 'front', 'source': 'wheel', 'parent': 'car', 'rotate': [0, 0, 90], 'scale': [.5, .5, .5]}]))
        car, front = graph['scene']['objects']
        self.assertEqual((car['parent'], front['parent'], front['scale']), ('', 'car', [.5, .5, .5]))
        node, merge = scene_controls(front)
        self.assertIn(('objpath1', 'text', '/obj/job_geometry/wheel'), merge)
        self.assertIn(('r', 'tuple', [0., 0., 90.]), node)

    def test_null_objects(self):
        graph, _ = validate_sop_request(request([{'id': 'rig', 'rotate': [0, 90, 0]},
                                                 {'id': 'car', 'source': 'body', 'parent': 'rig'}]))
        rig = graph['scene']['objects'][0]
        self.assertEqual(rig['source'], '')
        self.assertEqual(scene_controls(rig)[1], [])

    def test_bad_scenes_are_refused(self):
        for objects in ([], [{'id': 'a', 'material': 'm'}], [{'id': 'a', 'source': 'nope'}], [{'id': 'A', 'source': 'body'}],
                        [{'id': 'a', 'source': 'body', 'parent': 'b'}, {'id': 'b', 'source': 'body'}],
                        [{'id': 'a', 'source': 'body'}, {'id': 'a', 'source': 'wheel'}],
                        [{'id': 'a', 'source': 'body', 'translate': [0, 0]}], [{'id': 'a', 'source': 'body', 'scale': [0, 1, 1]}],
                        [{'id': 'a', 'source': 'body', 'path': '/obj/x'}], [{'id': 'a', 'source': 'body', 'visible': True}],
                        [{'id': 'a', 'source': '/obj/job_geometry/body'}], [{'id': 'o%d' % i, 'source': 'body'} for i in range(17)]):
            with self.subTest(objects=objects), self.assertRaises(ValueError):
                validate_sop_request(request(objects))
        with self.assertRaises(ValueError):
            validate_sop_request(dict(request([{'id': 'a', 'source': 'body'}]), scene={'objects': [], 'lights': []}))

    def test_volume_nodes_cannot_be_objects(self):
        graph = {'nodes': NODES[:1] + [{'id': 'v', 'type': 'vdb_from_mesh', 'params': {}},
                                       {'id': 'm', 'type': 'vdb_to_mesh', 'params': {}}],
                 'connections': [{'src': 'body', 'dst': 'v', 'input': 0}, {'src': 'v', 'dst': 'm', 'input': 0}],
                 'output': 'm'}
        self.assertTrue(validate_sop_request(dict(graph, scene={'objects': [{'id': 'a', 'source': 'm'}]})))
        with self.assertRaisesRegex(ValueError, 'polygon SOP node'):
            validate_sop_request(dict(graph, scene={'objects': [{'id': 'a', 'source': 'v'}]}))

    def test_schema_lists_the_scene(self):
        self.assertEqual(input_schema()['properties']['scene']['properties']['objects']['maxItems'], 16)


if __name__ == '__main__':
    unittest.main()
