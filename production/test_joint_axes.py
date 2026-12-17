"""Declared basis convention (rig.basis) and rest delta matrices for the GLB joints (no Houdini)."""
import math
import unittest

from assembly_joints import CONVENTION, rest_deltas, skeleton_frames, validate_declared
from assembly_rig import skeleton_rolls
from input_errors import InputError


def rot_z(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[c, -s, 0.], [s, c, 0.], [0., 0., 1.]]


def rot_x(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[1., 0., 0.], [0., c, -s], [0., s, c]]


def world(rows, head):
    """16-number column-major matrix from rotation rows (column convention) and a head."""
    return tuple(v for c in range(3) for v in (rows[0][c], rows[1][c], rows[2][c], 0.)) + tuple(head) + (1.,)


# A synthetic rig whose parent and child follow different axis conventions: the root's +Y follows its bone, the
# child's joint frame is a standard frame turned 30 degrees off its bone (as many humanoid joint tables are).
SKELETON = [
    {'id': 'root', 'head': [0., 0., 0.], 'tail': [0., 1., 0.], 'basis': [[1., 0., 0.], [0., 1., 0.], [0., 0., 1.]]},
    {'id': 'child', 'head': [0., 1., 0.], 'tail': [0., 2., 0.], 'basis': rot_z(30.)},
    {'id': 'side', 'head': [0., 1., 0.], 'tail': [1., 1., 0.], 'basis': rot_z(-90.)},
]
DECLARED = {'read_as': 'columns', 'along': '+Y'}


class DeclaredTests(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(validate_declared({'read_as': 'rows', 'along': '-Z'}), {'read_as': 'rows', 'along': '-Z'})
        for bad in ({'read_as': 'rows'}, {'read_as': 'diag', 'along': '+X'}, {'read_as': 'rows', 'along': 'Y'}, 'rows'):
            with self.assertRaises(InputError) as caught:
                validate_declared(bad)
            self.assertEqual(caught.exception.path, 'rig.basis')

    def test_guessing_gives_up_but_declared_reading_uses_every_basis(self):
        _, guessed = skeleton_rolls(SKELETON)
        self.assertFalse(guessed['basis_used'])
        rolls, summary = skeleton_rolls(SKELETON, DECLARED)
        self.assertTrue(summary['basis_used'])
        self.assertEqual(summary['basis_bones'], 3)
        self.assertEqual(summary['basis_off_axis_bones'], 1)
        self.assertAlmostEqual(summary['basis_off_axis_examples']['child'], 30., places=3)
        for bone in SKELETON:
            x, y, z = rolls[bone['id']]
            direction = [t - h for t, h in zip(bone['tail'], bone['head'])]
            n = math.sqrt(sum(d * d for d in direction))
            self.assertAlmostEqual(sum(-a * d / n for a, d in zip(z, direction)), 1., places=9)  # -Z to the tail
            self.assertAlmostEqual(sum(a * b for a, b in zip(x, z)), 0., places=9)
            cross = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
            for a, b in zip(cross, z):
                self.assertAlmostEqual(a, b, places=9)  # right-handed

    def test_skeleton_frames_follow_the_declaration_without_refusing(self):
        with self.assertRaises(ValueError):
            skeleton_frames([dict(b, tail=[0., 0., 5.]) if b['id'] == 'root' else b for b in SKELETON])
        frames, summary = skeleton_frames(SKELETON, DECLARED)
        self.assertTrue(summary['declared'])
        self.assertEqual(summary['off_axis_bones'], 1)
        for r in range(3):
            for c in range(3):
                self.assertAlmostEqual(frames['child'][r][c], rot_z(30.)[r][c], places=9)  # columns: kept as is
        as_rows, _ = skeleton_frames([dict(b, basis=[[b['basis'][j][i] for j in range(3)] for i in range(3)])
                                      for b in SKELETON], {'read_as': 'rows', 'along': '+Y'})
        for r in range(3):
            for c in range(3):
                self.assertAlmostEqual(as_rows['child'][r][c], rot_z(30.)[r][c], places=9)  # rows: transposed back


    def test_fitted_reading_is_also_given_as_rig_basis(self):
        # Bones along +X whose file columns are their local axes (+Y along each bone), each rolled differently.
        from test_glb_materials import chain, rolled
        bones = chain(lambda k: rolled(30 * k + 10))
        fitted, summary = skeleton_frames(bones)
        self.assertEqual((summary['read_as'], summary['as_rig_basis']), ('rows', {'read_as': 'columns', 'along': '+Y'}))
        declared, _ = skeleton_frames(bones, summary['as_rig_basis'])
        for k in fitted:
            for r in range(3):
                for c in range(3):
                    self.assertAlmostEqual(declared[k][r][c], fitted[k][r][c], places=9)

class RestDeltaTests(unittest.TestCase):
    def test_delta_turns_the_bone_frame_into_the_joint_frame(self):
        bone = rot_x(-90.)  # a Houdini bone along +Y: -Z of its frame points up
        joint_rows = rot_z(30.)
        joints = [{'name': 'root', 'parent': None, 'world': world(rot_z(0.), [0, 0, 0])},
                  {'name': 'child', 'parent': 0, 'world': world(joint_rows, [0, 1, 0])},
                  {'name': 'wrap', 'parent': None, 'world': world(rot_z(0.), [0, 0, 0]), 'skin': False}]
        entries, summary = rest_deltas({'root': world(rot_z(0.), [0, 0, 0]), 'child': world(bone, [0, 1, 0])}, joints)
        self.assertEqual(sorted(entries), ['child', 'root'])
        self.assertEqual(summary['identity_bones'], 1)
        delta = entries['child']['rest_delta']
        product = [[sum(bone[i][k] * delta[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(product[i][j], joint_rows[i][j], places=8)
        self.assertEqual(entries['child']['parent'], 'root')
        self.assertAlmostEqual(entries['child']['joint_local_rest'][0][1], joint_rows[0][1], places=8)
        self.assertIn('J = H D', CONVENTION)
        self.assertGreater(summary['max_rest_delta_angle_deg'], 90.)


if __name__ == '__main__':
    unittest.main()
