"""rig.chain_weights blend_chains and keep_attribute (no Houdini; straight chains around a cylinder)."""
import unittest

from assembly_chains import point_weights, validate_ranges
from input_errors import InputError

# Two vertical chains, at x = +0.2 and x = -0.2, each one bone from y = 0 down to y = -1.
LEFT = [{'head': [.2, 0., 0.], 'tail': [.2, -1., 0.]}]
RIGHT = [{'head': [-.2, 0., 0.], 'tail': [-.2, -1., 0.]}]
CHAINS = [(LEFT, [7]), (RIGHT, [8])]
PARENTS = {0: 2, 1: 2}
ENTRY = {'root_blend': 0., 'radius': 0., 'from': 'parent', 'max_influences': 4, 'blend_chains': False}


class BlendTests(unittest.TestCase):
    def test_nearest_only_by_default(self):
        self.assertEqual(point_weights([.05, -.5, 0.], {5: 1.}, CHAINS, PARENTS, ENTRY), {7: 1.})

    def test_two_nearest_mix_by_inverse_distance(self):
        blend = dict(ENTRY, blend_chains=True)
        half = point_weights([0., -.5, .3], {5: 1.}, CHAINS, PARENTS, blend)
        self.assertAlmostEqual(half[7], .5)
        self.assertAlmostEqual(half[8], .5)
        on = point_weights([.2, -.5, 0.], {5: 1.}, CHAINS, PARENTS, blend)
        self.assertEqual(on, {7: 1.})
        # 0.1 from the left chain, 0.3 from the right one: 3/4 left, 1/4 right
        got = point_weights([.1, -.5, 0.], {5: 1.}, CHAINS, PARENTS, blend)
        self.assertAlmostEqual(got[7], .75)
        self.assertAlmostEqual(got[8], .25)

    def test_one_chain_blends_as_before(self):
        blend = dict(ENTRY, blend_chains=True)
        self.assertEqual(point_weights([.05, -.5, 0.], {5: 1.}, CHAINS[:1], PARENTS, blend), {7: 1.})

    def test_keep_shares_the_original_weights(self):
        got = point_weights([.2, -.5, 0.], {5: .5, 6: .5}, CHAINS, PARENTS, ENTRY, keep=.25)
        self.assertAlmostEqual(got[7], .75)
        self.assertAlmostEqual(got[5], .125)
        self.assertAlmostEqual(got[6], .125)
        self.assertEqual(point_weights([.2, -.5, 0.], {5: 1.}, CHAINS, PARENTS, ENTRY, keep=1.), {5: 1.})
        self.assertEqual(point_weights([.2, -.5, 0.], {5: 1.}, CHAINS, PARENTS, ENTRY, keep=0.),
                         point_weights([.2, -.5, 0.], {5: 1.}, CHAINS, PARENTS, ENTRY))

    def test_validation(self):
        chains = [[{'name': 'a'}], [{'name': 'b'}]]
        got = validate_ranges([{'part': 'p', 'group': 'g', 'blend_chains': True, 'keep_attribute': 'keep'}], chains, ['p'])
        self.assertTrue(got[0]['blend_chains'])
        self.assertEqual(got[0]['keep_attribute'], 'keep')
        self.assertFalse(validate_ranges([{'part': 'p', 'group': 'g'}], chains, ['p'])[0]['blend_chains'])
        source = {'file': 'w.bgeo.sc', 'sha256': 'a' * 64, 'prefix': 'w'}
        for item in ({'blend_chains': 1}, {'keep_attribute': 'a b'}, {'keep_attribute': 3},
                     {'blend_chains': True, 'weights_from': source}, {'keep_attribute': 'k', 'weights_from': source}):
            with self.subTest(item=item), self.assertRaises(InputError):
                validate_ranges([dict({'part': 'p', 'group': 'g'}, **item)], chains, ['p'])


if __name__ == '__main__':
    unittest.main()
