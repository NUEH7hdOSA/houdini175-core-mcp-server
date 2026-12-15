"""assembly_job variants and rules (no Houdini)."""
import unittest

from assembly_spec import validate_assembly
from assembly_variants import expected_prims, referenced_names, resolve

SHA = 'd' * 64


def request(variants, rules=None):
    parts = [{'id': pid, 'source': {'file': pid + '.bgeo.sc', 'sha256': SHA}, 'max_points': 100}
             for pid in ('body', 'coat', 'hat')]
    value = {'parts': parts, 'variants': variants}
    if rules is not None:
        value['rules'] = rules
    return value


class VariantTests(unittest.TestCase):
    def test_rules_in_order(self):
        rules = [{'hide': ['body:Arms'], 'when': ['coat'], 'unless': ['coat:Sleeveless']},
                 {'hide': ['hat'], 'when': ['coat:Hood']}]
        spec = validate_assembly(request([{'id': 'plain', 'show': ['body']},
                                          {'id': 'coat', 'show': ['body', 'coat', 'hat']},
                                          {'id': 'vest', 'show': ['body', 'coat:Sleeveless']}], rules))
        present = {'body': {'Arms', 'Legs'}, 'coat': {'Coat', 'Hood'}, 'hat': {'Hat'}}
        out = resolve(spec['variant_requests'], spec['variant_rules'], present)
        self.assertEqual(out[0]['parts'], {'body': ('all', [])})
        self.assertEqual(out[1]['parts'], {'body': ('all', ['Arms']), 'coat': ('all', [])})
        self.assertEqual(out[1]['rules_applied'], [0, 1])
        self.assertEqual(out[2]['parts'], {'body': ('all', []), 'coat': ('only', ['Sleeveless'])})
        counts = {'body': {'Arms': 4, 'Legs': 6}, 'coat': {'Coat': 10, 'Hood': 2, 'Sleeveless': 3}, 'hat': {'Hat': 5}}
        self.assertEqual(expected_prims(out[1]['parts'], counts), 6 + 15)
        self.assertEqual(expected_prims(out[2]['parts'], counts), 10 + 3)
        self.assertEqual(referenced_names(spec['variant_requests'], spec['variant_rules']),
                         {'body': {'Arms'}, 'coat': {'Sleeveless', 'Hood'}})

    def test_always_rule_and_hiding_everything(self):
        spec = validate_assembly(request([{'id': 'a', 'show': ['body', 'hat']}], [{'hide': ['hat']}]))
        self.assertEqual(spec['variants'][0]['parts'], {'body': ('all', [])})
        with self.assertRaises(ValueError) as caught:
            validate_assembly(request([{'id': 'a', 'show': ['hat']}], [{'hide': ['hat']}]))
        self.assertEqual(caught.exception.path, 'variants')

    def test_refusals_are_located(self):
        cases = [(request([{'id': 'a', 'show': ['shoe']}]), 'variants[0].show[0]'),
                 (request([{'id': 'a', 'show': ['body:bad name']}]), 'variants[0].show[0]'),
                 (request([{'id': 'a', 'show': []}]), 'variants[0].show'),
                 (request([{'id': 'a', 'show': ['body']}, {'id': 'a', 'show': ['body']}]), 'variants[1].id'),
                 (request([{'id': 'a', 'show': ['body']}], [{'when': ['body']}]), 'rules[0]'),
                 (request([{'id': 'a', 'show': ['body']}], [{'hide': ['body'], 'when': ['x']}]), 'rules[0].when[0]'),
                 (request([]), 'variants')]
        for value, path in cases:
            with self.subTest(path=path), self.assertRaises(ValueError) as caught:
                validate_assembly(value)
            self.assertEqual(caught.exception.path, path)
        rules_only = request([{'id': 'a', 'show': ['body']}])
        del rules_only['variants']
        rules_only['rules'] = []
        with self.assertRaises(ValueError) as caught:
            validate_assembly(rules_only)
        self.assertEqual(caught.exception.path, 'rules')


if __name__ == '__main__':
    unittest.main()
