"""export.colliders: validation, joint-local shapes and the GLB readback (no Houdini; generic shapes)."""
import unittest

from assembly_colliders import check_readback, listing, local_shapes, validate_colliders
from input_errors import InputError

SPHERE = {'bone': 'b1', 'shape': 'sphere', 'radius': .05, 'center': [1., 1., 0.]}
CAPSULE = {'bone': 'b1', 'shape': 'capsule', 'radius': .02, 'start': [1., 1., 0.], 'end': [2., 1., 0.]}


def moved(x, y, z):
    return (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., x, y, z, 1.)


def turned(x, y, z):
    """90 degrees about z, then moved: the joint's x axis points along world y."""
    return (0., 1., 0., 0., -1., 0., 0., 0., 0., 0., 1., 0., x, y, z, 1.)


class ColliderTests(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(validate_colliders([SPHERE, CAPSULE])[1]['end'], [2., 1., 0.])
        bad = [[], [dict(SPHERE, radius=0)], [dict(SPHERE, shape='box')], [dict(SPHERE, end=[0, 0, 0])],
               [dict(CAPSULE, end=[1., 1., 0.])], [dict(SPHERE, center=[0, 0])], [dict(SPHERE, bone='a b')],
               [SPHERE] * 65]
        for value in bad:
            with self.subTest(value=str(value)[:60]), self.assertRaises(InputError):
                validate_colliders(value)

    def test_local_shapes_and_readback(self):
        colliders = validate_colliders([SPHERE, CAPSULE])
        worlds = {'b1': turned(1., 1., 0.)}
        shapes = local_shapes(colliders, worlds)
        self.assertEqual([s['shape'] for s in shapes['b1']], ['sphere', 'capsule'])
        for got, want in zip(shapes['b1'][1]['tail'], [0., -1., 0.]):
            self.assertAlmostEqual(got, want)
        document = {'nodes': [{'name': 'b1', 'extras': {'colliders': shapes['b1']}}]}
        self.assertLess(check_readback(colliders, document, worlds), 1e-12)
        with self.assertRaises(ValueError):
            check_readback(colliders, document, {'b1': moved(1., 1., 0.)})
        with self.assertRaises(ValueError):
            check_readback(colliders, {'nodes': [{'name': 'b1'}]}, worlds)
        listed = listing(colliders, shapes)
        self.assertEqual(len(listed['colliders']), 2)
        self.assertEqual(listed['colliders'][0]['joint'], 'b1')

    def test_unknown_bone(self):
        with self.assertRaises(ValueError):
            local_shapes(validate_colliders([dict(SPHERE, bone='zz')]), {'b1': moved(0., 0., 0.)})


if __name__ == '__main__':
    unittest.main()
