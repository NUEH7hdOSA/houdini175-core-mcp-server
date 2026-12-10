import unittest

from material_spec import material_schema, validate_materials
from mat_standard import standard_controls


class StandardMaterialTests(unittest.TestCase):
    def test_kinds_and_controls(self):
        entry = validate_materials([{'id': 'c', 'kind': 'classic', 'params': {'diff_color': [1, 0, 0], 'spec_rough': .2,
                                                                             'diff_colorTexture': 'label'}}], ('label',))[0]
        self.assertEqual(entry, {'id': 'c', 'kind': 'classic', 'params': {'diff_color': [1., 0., 0.], 'spec_rough': .2, 'diff_colorTexture': 'label'}})
        controls = dict((n, (m, v)) for n, m, v in standard_controls(entry))
        self.assertEqual(controls['diff_color'], ('tuple', [1., 0., 0.]))
        self.assertEqual(controls['diff_colorTexture'][0], 'text')
        self.assertTrue(controls['diff_colorTexture'][1].startswith('$HIP/'))
        for kind in ('toon', 'glass', 'carpaint', 'brushedmetal'):
            self.assertEqual(validate_materials([{'id': 'm', 'kind': kind}])[0]['params'], {})
        self.assertIn('vop', validate_materials([{'id': 'p', 'kind': 'principled', 'vop': {
            'nodes': [], 'connections': [{'src': 'globals', 'output': 'N', 'dst': 'output', 'input': 'basecolor'}]}}])[0])

    def test_refusals(self):
        bad = [({'kind': 'classic', 'params': {'spec_model': 'phong'}}, ()),
               ({'kind': 'classic', 'params': {'diff_colorTexture': 'C:/x.png'}}, ('label',)),
               ({'kind': 'classic', 'params': {'diff_colorTexture': 'nope'}}, ('label',)),
               ({'kind': 'classic', 'params': {'nope': 1}}, ()),
               ({'kind': 'classic', 'params': {'diff_color': [1, 0]}}, ()),
               ({'kind': 'classic', 'base_color': [1, 0, 0]}, ()),
               ({'kind': 'toon', 'params': {'ogl_glsl_shader': 'x'}}, ()),
               ({'kind': 'skin'}, ()),
               ({'params': {'basecolor': [1, 0, 0]}}, ())]
        for item, ids in bad:
            with self.subTest(item=item), self.assertRaises(ValueError):
                validate_materials([dict(item, id='m')], ids)

    def test_schema(self):
        props = material_schema()['items']['properties']
        self.assertIn('glass', props['kind']['enum'])
        self.assertIn('params', props)


if __name__ == '__main__':
    unittest.main()
