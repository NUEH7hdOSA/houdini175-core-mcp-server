"""Chains of bones added to an existing rig and their limited weights (no Houdini; generic shapes only)."""
import unittest

from assembly_chains import MAX_ADDED_BONES, capped, chain_bones, chain_weight, point_weights, validate_chains, validate_ranges
from assembly_spec import validate_assembly
from input_errors import InputError

SKELETON = [{'id': 'b0', 'name': 'b0', 'parent': None, 'head': [0., 1., 0.], 'tail': [1., 1., 0.]},
            {'id': 'b1', 'name': 'b1', 'parent': 'b0', 'head': [1., 1., 0.], 'tail': [2., 1., 0.]}]


def chain(parent='b1', prefix='c', count=3, z=.3):
    return {'parent': parent, 'bones': [{'name': '%s%d' % (prefix, i), 'head': [2., 1., z + .1 * i], 'tail': [2., 1., z + .1 * (i + 1)]}
                                        for i in range(count)]}


def request(**rig):
    rig = dict({'skeleton': {'file': 'rig.json', 'sha256': '0' * 64}}, **rig)
    return {'parts': [{'id': 'arm', 'source': {'job': 'a' * 32, 'sha256': 'b' * 64}, 'max_points': 100, 'skin': True}], 'rig': rig}


class ValidationTests(unittest.TestCase):
    def test_chains_are_read(self):
        chains = validate_chains([chain(), chain(prefix='d', z=-.3)])
        self.assertEqual([len(c['bones']) for c in chains], [3, 3])
        self.assertEqual(chains[0]['bones'][1]['head'], [2., 1., .4])

    def test_bad_chains_are_refused(self):
        cases = [([], 'rig.add_chains'), ([{'parent': 'b1'}], 'rig.add_chains[0]'),
                 ([chain(), chain()], 'rig.add_chains[1].bones[0].name'),
                 ([{'parent': 'b1', 'bones': [{'name': 'x', 'head': [0, 0, 0], 'tail': [0, 0, 0]}]}], 'rig.add_chains[0].bones[0]'),
                 ([{'parent': 'b1', 'bones': [{'name': '1x', 'head': [0, 0, 0], 'tail': [0, 0, 1]}]}], 'rig.add_chains[0].bones[0].name'),
                 ([chain(prefix='p%d_' % i, count=32) for i in range(5)], 'rig.add_chains')]
        for value, path in cases:
            with self.subTest(path=path), self.assertRaises(InputError) as caught:
                validate_chains(value)
            self.assertEqual(caught.exception.path, path)
        self.assertEqual(MAX_ADDED_BONES, 128)

    def test_ranges(self):
        chains = validate_chains([chain(), chain(prefix='d', z=-.3)])
        ranges = validate_ranges([{'part': 'arm', 'group': 'plates', 'root_blend': .05}], chains, {'arm'})
        self.assertEqual(ranges[0], {'part': 'arm', 'group': 'plates', 'chains': [0, 1], 'root_blend': .05, 'radius': 0.,
                                     'from': 'parent', 'max_influences': 4, 'blend_chains': False})
        for item, path in (({'part': 'body', 'group': 'g'}, '.part'), ({'part': 'arm'}, ''),
                           ({'part': 'arm', 'group': 'g', 'chains': [2]}, '.chains'),
                           ({'part': 'arm', 'names': ['a'], 'max_influences': 6}, '.max_influences'),
                           ({'part': 'arm', 'names': ['a'], 'from': 'nearest'}, '.from')):
            with self.subTest(item=item), self.assertRaises(InputError) as caught:
                validate_ranges([item], chains, {'arm'})
            self.assertEqual(caught.exception.path, 'rig.chain_weights[0]' + path)

    def test_assembly_request(self):
        spec = validate_assembly(request(add_chains=[chain()], chain_weights=[{'part': 'arm', 'names': ['plate']}]))
        self.assertEqual(spec['rig']['chain_weights'][0]['chains'], [0])
        with self.assertRaises(InputError):
            validate_assembly(request(chain_weights=[{'part': 'arm', 'names': ['plate']}]))
        no_file = request(add_chains=[chain()])
        del no_file['rig']['skeleton']
        with self.assertRaises(InputError):
            validate_assembly(no_file)


class BoneTests(unittest.TestCase):
    def test_chain_bones_hang_from_the_parent(self):
        added = chain_bones(SKELETON, validate_chains([chain()]))
        self.assertEqual([(b['id'], b['parent'], b['chain']) for b in added], [('c0', 'b1', 0), ('c1', 'c0', 0), ('c2', 'c1', 0)])
        self.assertEqual(SKELETON[1]['parent'], 'b0')

    def test_clashes_and_missing_parents_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'already a bone'):
            chain_bones(SKELETON, validate_chains([{'parent': 'b1', 'bones': [{'name': 'b0', 'head': [0, 0, 0], 'tail': [0, 0, 1]}]}]))
        with self.assertRaisesRegex(ValueError, 'not a bone'):
            chain_bones(SKELETON, validate_chains([chain(parent='hand')]))


class WeightTests(unittest.TestCase):
    BONES = [{'head': [0., 0., 0.], 'tail': [1., 0., 0.]}, {'head': [1., 0., 0.], 'tail': [2., 0., 0.]}]
    ENTRY = {'root_blend': .5, 'from': 'parent', 'max_influences': 4}

    def test_weights_run_along_the_chain(self):
        self.assertEqual(chain_weight([.5, .1, 0.], self.BONES)[0], {0: 1.})
        self.assertEqual(chain_weight([1., 0., 0.], self.BONES)[0], {0: .5, 1: .5})
        self.assertEqual(chain_weight([2., 0., 0.], self.BONES)[0], {1: 1.})

    def test_root_blend_keeps_the_rest_on_the_parent(self):
        self.assertEqual(point_weights([0., 0., 0.], {5: 1.}, [(self.BONES, [7, 8])], {0: 2}, self.ENTRY), {2: 1.})
        got = point_weights([.1, 0., 0.], {5: 1.}, [(self.BONES, [7, 8])], {0: 2}, self.ENTRY)
        self.assertAlmostEqual(got[7], .2)
        self.assertAlmostEqual(got[2], .8)
        got = point_weights([.1, 0., 0.], {5: .5, 6: .5}, [(self.BONES, [7, 8])], {0: 2}, dict(self.ENTRY, **{'from': 'original'}))
        self.assertAlmostEqual(got[5], .4)
        self.assertEqual(point_weights([1.5, 0., 0.], {5: 1.}, [(self.BONES, [7, 8])], {0: 2}, self.ENTRY), {8: 1.})

    def test_radius_fades_back_to_the_points_own_weights(self):
        entry = dict(self.ENTRY, radius=.2)
        near = point_weights([1.5, .05, 0.], {5: 1.}, [(self.BONES, [7, 8])], {0: 2}, entry)
        self.assertEqual(near, {8: 1.})
        far = point_weights([1.5, .5, 0.], {5: .25, 6: .75}, [(self.BONES, [7, 8])], {0: 2}, entry)
        self.assertEqual(far, {5: .25, 6: .75})
        half = point_weights([1.5, .15, 0.], {5: 1.}, [(self.BONES, [7, 8])], {0: 2}, entry)
        self.assertAlmostEqual(half[8], .5)
        self.assertAlmostEqual(half[5], .5)
        with self.assertRaises(InputError):
            validate_ranges([{'part': 'arm', 'names': ['a'], 'radius': -1}], [chain()], set(['arm']))

    def test_the_nearest_chain_wins(self):
        other = [{'head': [0., 0., 1.], 'tail': [1., 0., 1.]}]
        got = point_weights([.9, 0., .9], {5: 1.}, [(self.BONES, [7, 8]), (other, [9])], {0: 2, 1: 2}, dict(self.ENTRY, root_blend=0.))
        self.assertEqual(got, {9: 1.})

    def test_cap_keeps_the_largest_and_sums_to_one(self):
        got = capped({1: .4, 2: .3, 3: .2, 4: .05, 5: .05}, 4)
        self.assertEqual(sorted(got), [1, 2, 3, 4])
        self.assertAlmostEqual(sum(got.values()), 1.)


if __name__ == '__main__':
    unittest.main()
