"""export.attachments: surface points in a bone frame (no Houdini: the corner lookup is given)."""
import math
import unittest

from assembly_attachments import attach, frame, quaternion, validate_attachments
from assembly_fbx import validate_export
from glb_io import multiply
from input_errors import InputError

IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)
TURNED = (0., 1., 0., 0., -1., 0., 0., 0., 0., 0., 1., 0., 0., 2., 0., 1.)  # 90 degrees about Z, head at y=2
TRIANGLE = ([0., 1., 0.], [1., 1., 0.], [0., 1., -1.])  # in the y=1 plane
UP = [0., 1., 0.]


def entry(**extra):
    return dict({'name': 'badge', 'part': 'body', 'primitive': 0, 'barycentric': [.2, .3, .5], 'bone': 'spine',
                 'corners': [0, 1, 2], 'offset': 0.}, **extra)


class AttachmentTests(unittest.TestCase):
    def test_frame_is_on_the_face_and_right_handed(self):
        world, info = frame(TRIANGLE, [.2, .3, .5], UP, .01)
        self.assertAlmostEqual(info['determinant'], 1., places=12)
        self.assertAlmostEqual(info['plane_distance'], .01, places=12)
        self.assertEqual([round(v, 9) for v in world[4:7]], [0., 1., 0.])  # Y = normal, on the side Houdini gave
        self.assertEqual([round(v, 9) for v in world[0:3]], [1., 0., 0.])  # X = edge corner 0 -> 1
        self.assertEqual([round(v, 9) for v in world[12:15]], [.3, 1.01, -.5])
        flipped, _ = frame(TRIANGLE, [.2, .3, .5], [0., -1., 0.], 0.)
        self.assertEqual([round(v, 9) for v in flipped[4:7]], [0., -1., 0.])

    def test_local_transform_brings_the_world_back_and_bones_stay(self):
        records, report = attach([entry()], lambda e: (TRIANGLE, UP), {'spine': TURNED}, ['root', 'spine'], 2)
        local = records['badge']['local']['matrix']
        back = multiply(TURNED, local)
        self.assertLess(max(abs(a - b) for a, b in zip(back, records['badge']['world']['matrix'])), 1e-8)
        self.assertEqual(report['glb_joints_after'], 2)
        self.assertEqual([round(v, 6) for v in records['badge']['local']['position']], [-1., -.3, -.5])
        q = records['badge']['local']['quaternion']
        self.assertAlmostEqual(sum(v * v for v in q), 1., places=6)
        self.assertAlmostEqual(abs(q[2]), math.sqrt(.5), places=6)
        with self.assertRaises(ValueError):
            attach([entry()], lambda e: (TRIANGLE, UP), {'spine': TURNED}, ['root', 'spine', 'extra'], 2)
        with self.assertRaises(ValueError):
            attach([entry(bone='hand')], lambda e: (TRIANGLE, UP), {'spine': TURNED})
        with self.assertRaises(ValueError):
            attach([entry()], lambda e: (([0., 0., 0.],) * 3, UP), {'spine': TURNED})

    def test_quaternion_of_identity_and_half_turn(self):
        self.assertEqual(quaternion([[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]), [0., 0., 0., 1.])
        q = quaternion([[-1., 0., 0.], [0., 1., 0.], [0., 0., -1.]])
        self.assertAlmostEqual(abs(q[1]), 1.)

    def test_validation_names_the_field(self):
        good = {'name': 'a', 'part': 'body', 'primitive': 3, 'barycentric': [1, 0, 0], 'bone': 'spine'}
        self.assertEqual(validate_attachments([good], ['body'])[0]['corners'], [0, 1, 2])
        for change, path in (({'part': 'hat'}, '.part'), ({'barycentric': [.5, .4, 0]}, '.barycentric'),
                             ({'corners': [0, 0, 1]}, '.corners'), ({'primitive': -1}, '.primitive'),
                             ({'offset': 2}, '.offset')):
            with self.assertRaises(InputError) as caught:
                validate_attachments([dict(good, **change)], ['body'])
            self.assertEqual(caught.exception.path, 'export.attachments[0]' + path)
        with self.assertRaises(InputError) as caught:
            validate_attachments([good, good], ['body'])
        self.assertEqual(caught.exception.path, 'export.attachments[1].name')
        with self.assertRaises(InputError) as caught:
            validate_export({'format': 'glb', 'attachments': [good]}, ['body'], None)
        self.assertEqual(caught.exception.path, 'export.attachments')
        self.assertEqual(len(validate_export({'format': 'glb', 'attachments': [good]}, ['body'], {'skeleton': {}})['attachments']), 1)


if __name__ == '__main__':
    unittest.main()
