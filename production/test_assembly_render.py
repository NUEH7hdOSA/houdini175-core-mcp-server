"""export.render: validation of the pose and the render settings (no Houdini)."""
import unittest

from assembly_fbx import expected_files, validate_export
from assembly_render import validate_assembly_render
from input_errors import InputError

RIG = {'capture_regions': True}


class AssemblyRenderTests(unittest.TestCase):
    def test_defaults_and_pose(self):
        result = validate_assembly_render({'pose': [{'bone': 'b1', 'rotate': [0, 0, 30]}]}, RIG)
        self.assertEqual(result['pose'], [{'bone': 'b1', 'rotate': [0., 0., 30.]}])
        self.assertEqual(result['settings']['resolution'], [320, 240])
        self.assertEqual(validate_assembly_render({}, None)['pose'], [])

    def test_refusals(self):
        bad = [({'turntable': 4}, RIG), ({'aovs': ['depth']}, RIG), ({'environment_map': 'kiara_noon'}, RIG),
               ({'engine': 'opengl'}, RIG), ({'resolution': [800, 600]}, RIG), ({'samples': 9}, RIG),
               ({'pose': [{'bone': 'b1', 'rotate': [0, 0, 30]}]}, None),
               ({'pose': [{'bone': 'b1', 'rotate': [0, 0, 400]}]}, RIG),
               ({'pose': [{'bone': 'b1', 'rotate': [0, 0]}]}, RIG),
               ({'pose': [{'bone': 'b1', 'rotate': [0, 0, 1]}] * 2}, RIG),
               ({'pose': [{'bone': 'b%d' % i, 'rotate': [0, 0, 1]} for i in range(17)]}, RIG), ([], RIG)]
        for value, rig in bad:
            with self.subTest(value=str(value)[:60]), self.assertRaises(InputError):
                validate_assembly_render(value, rig)

    def test_render_png_is_an_export_file(self):
        export = validate_export({'format': 'glb', 'render': {}}, ['a'], RIG)
        self.assertIn('render.png', expected_files({'export': export}))
        self.assertNotIn('render.png', expected_files({'export': validate_export({'format': 'glb'}, ['a'], RIG)}))


if __name__ == '__main__':
    unittest.main()
