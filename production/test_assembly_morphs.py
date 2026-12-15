"""assembly_job morph rules (no Houdini): request checks, attribute matching, the fixed VOP and the check arithmetic."""
import unittest

from assembly_morphs import morph_error, morph_names, validate_morphs, vop_spec
from assembly_spec import validate_assembly

SHA = 'c' * 64
ATTRS = [('P', 3, True), ('N', 3, True), ('delta_smile', 3, True), ('delta_blink', 3, True), ('delta_bad', 1, True),
         ('target_open', 3, True), ('id', 1, False)]


class MorphTests(unittest.TestCase):
    def test_request_rules(self):
        self.assertEqual(validate_morphs({'prefix': 'delta_'}, 'm'), {'prefix': 'delta_', 'kind': 'delta'})
        self.assertEqual(validate_morphs({'attributes': ['target_open'], 'kind': 'position'}, 'm')['kind'], 'position')
        cases = [({}, 'm'), ({'prefix': 'a', 'attributes': ['b']}, 'm'), ({'prefix': 'a', 'kind': 'x'}, 'm.kind'),
                 ({'attributes': ['P']}, 'm.attributes[0]'), ({'attributes': ['a', 'a']}, 'm.attributes'),
                 ({'attributes': ['a%d' % i for i in range(17)]}, 'm.attributes'), ({'prefix': '1x'}, 'm.prefix')]
        for value, path in cases:
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                validate_morphs(value, 'm')
            self.assertEqual(caught.exception.path, path)
        spec = validate_assembly({'parts': [{'id': 'face', 'source': {'file': 'face.bgeo.sc', 'sha256': SHA},
                                             'max_points': 100, 'morphs': {'prefix': 'delta_'}}]})
        self.assertEqual(spec['parts'][0]['morphs']['prefix'], 'delta_')
        with self.assertRaises(ValueError) as caught:
            validate_assembly({'parts': [{'id': 'face', 'source': {'file': 'face.bgeo.sc', 'sha256': SHA},
                                          'max_points': 100, 'morphs': {'prefix': ''}}]})
        self.assertEqual(caught.exception.path, 'parts[0].morphs.prefix')

    def test_attribute_matching(self):
        with self.assertRaises(ValueError):
            morph_names({'prefix': 'delta_', 'kind': 'delta'}, ATTRS)  # delta_bad has one float
        good = [a for a in ATTRS if a[0] != 'delta_bad']
        self.assertEqual(morph_names({'prefix': 'delta_', 'kind': 'delta'}, good),
                         [('blink', 'delta_blink'), ('smile', 'delta_smile')])
        self.assertEqual(morph_names({'attributes': ['target_open'], 'kind': 'position'}, good), [('target_open', 'target_open')])
        for morphs in ({'prefix': 'shape_', 'kind': 'delta'}, {'attributes': ['missing'], 'kind': 'delta'},
                       {'attributes': ['id'], 'kind': 'delta'}):
            with self.subTest(morphs=morphs), self.assertRaises(ValueError):
                morph_names(morphs, good)
        with self.assertRaises(ValueError):
            morph_names({'prefix': 'x', 'kind': 'delta'}, [('xload', 3, True)])  # morph name load is a part node

    def test_fixed_vop_and_error(self):
        delta = vop_spec('delta_smile', 'delta')
        self.assertEqual([n['type'] for n in delta['nodes']], ['bind', 'add'])
        self.assertEqual(vop_spec('target_open', 'position')['connections'][-1]['dst'], 'output')
        base, values = [0., 0., 0., 1., 0., 0.], [0., .01, 0., 0., 0., 0.]
        self.assertEqual(morph_error(base, [0., .01, 0., 1., 0., 0.], values, 'delta'), 0.)
        self.assertAlmostEqual(morph_error(base, base, values, 'delta'), .01)
        self.assertEqual(morph_error(base, values, values, 'position'), 0.)


if __name__ == '__main__':
    unittest.main()
