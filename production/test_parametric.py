"""rig.parametric: the joint table plan, bone maps, mirror and capture transforms (no Houdini)."""
import math
import unittest

from assembly_parametric import (apply_map, bone_map, capture_after, identity_maps, plan, refit_points,
                                 refit_vectors, validate_parametric)
from assembly_spec import validate_assembly
from input_errors import InputError

# A small anonymous body: a spine with an arm chain on each side, mirrored in X.
SKELETON = [
    {'id': 'hips', 'name': 'hips', 'parent': None, 'head': [0., 1., 0.], 'tail': [0., 1.5, 0.], 'basis': None},
    {'id': 'arm_L', 'name': 'arm_L', 'parent': 'hips', 'head': [.2, 1.5, 0.], 'tail': [.5, 1.5, 0.], 'basis': None},
    {'id': 'hand_L', 'name': 'hand_L', 'parent': 'arm_L', 'head': [.5, 1.5, 0.], 'tail': [.6, 1.5, 0.], 'basis': None},
    {'id': 'arm_R', 'name': 'arm_R', 'parent': 'hips', 'head': [-.2, 1.5, 0.], 'tail': [-.5, 1.5, 0.], 'basis': None},
    {'id': 'hand_R', 'name': 'hand_R', 'parent': 'arm_R', 'head': [-.5, 1.5, 0.], 'tail': [-.6, 1.5, 0.], 'basis': None},
]


def table(**value):
    return validate_parametric(value)


class PlanTests(unittest.TestCase):
    def test_neutral_table_moves_nothing(self):
        new, maps, report = plan(SKELETON, table(joints=[{'bone': 'hips', 'head': [0., 1., 0.]}]))
        self.assertEqual(report['moved_bones'], [])
        for bone, m in maps.items():
            for p in ([0., 0., 0.], [1., 2., 3.]):
                self.assertLess(max(abs(a - b) for a, b in zip(apply_map(m, p), p)), 1e-12)

    def test_longer_arm_carries_the_hand_and_mirror_fills_the_right(self):
        new, maps, report = plan(SKELETON, table(joints=[{'bone': 'arm_L', 'tail': [.7, 1.5, 0.]}],
                                                 sections=[{'bone': 'arm_L', 'scale': 2.}],
                                                 mirror={'axis': 'x', 'replace': ['_L', '_R']}))
        by = dict((b['name'], b) for b in new)
        self.assertEqual(report['mirrored_joints'], ['arm_R'])
        self.assertEqual([round(v, 9) for v in by['hand_L']['head']], [.7, 1.5, 0.])  # carried by the arm
        self.assertEqual([round(v, 9) for v in by['hand_L']['tail']], [.8, 1.5, 0.])
        self.assertEqual([round(v, 9) for v in by['arm_R']['tail']], [-.7, 1.5, 0.])
        self.assertEqual([round(v, 9) for v in by['hand_R']['tail']], [-.8, 1.5, 0.])
        self.assertLess(report['mirror_max_error'], 1e-12)
        self.assertAlmostEqual(report['length_ratio']['arm_L'], 5. / 3.)
        # A point on the arm surface: 0.05 m above the middle of the arm goes to the new middle, twice as far out.
        moved = apply_map(maps['arm_L'], [.35, 1.55, 0.])
        self.assertEqual([round(v, 9) for v in moved], [.45, 1.6, 0.])
        self.assertEqual(report['sections'], {'arm_L': 2., 'arm_R': 2.})

    def test_turning_a_bone_keeps_points_on_it(self):
        _, maps, _ = plan(SKELETON, table(joints=[{'bone': 'arm_L', 'tail': [.2, 1.8, 0.]}]))
        self.assertEqual([round(v, 9) for v in apply_map(maps['arm_L'], [.5, 1.5, 0.])], [.2, 1.8, 0.])
        self.assertEqual([round(v, 9) for v in apply_map(maps['hand_L'], [.6, 1.5, 0.])], [.2, 1.9, 0.])

    def test_weighted_points_vectors_and_capture_transforms(self):
        _, maps, _ = plan(SKELETON, table(joints=[{'bone': 'arm_L', 'tail': [.8, 1.5, 0.]}]))
        regions = [maps['hips'], maps['arm_L']]
        point = [.2, 1.5, 0.]
        moved = refit_points([point], [[(0, .5), (1, .5)]], regions)[0]
        self.assertEqual([round(v, 9) for v in moved], [.2, 1.5, 0.])  # at the shared joint both maps agree
        stretched = refit_vectors([[1., 0., 0.]], [[(1, 1.)]], regions)[0]
        self.assertAlmostEqual(stretched[0], 2.)  # a delta along the arm doubles with it
        # A capture transform C (row vectors: p C) after the map gives p' C' = p C.
        capture = [1., 0., 0., 0., 0., 0., -1., 0., 0., 1., 0., 0., -.2, 0., 1.5, 1.]
        after = capture_after(capture, maps['arm_L'])
        p = [.4, 1.6, .1]
        q = apply_map(maps['arm_L'], p)
        row = lambda v, c: [sum(([v[0], v[1], v[2], 1.][k]) * c[k * 4 + j] for k in range(4)) for j in range(4)]
        self.assertLess(max(abs(a - b) for a, b in zip(row(q, after), row(p, capture))), 1e-12)

    def test_offsets_add_to_the_carried_position(self):
        new, _, _ = plan(SKELETON, table(joints=[{'bone': 'arm_L', 'tail': [.7, 1.5, 0.]},
                                                 {'bone': 'hand_L', 'tail_offset': [0., .1, 0.]}]))
        by = dict((b['name'], b) for b in new)
        self.assertEqual([round(v, 9) for v in by['hand_L']['head']], [.7, 1.5, 0.])
        self.assertEqual([round(v, 9) for v in by['hand_L']['tail']], [.8, 1.6, 0.])
        with self.assertRaises(InputError):
            validate_parametric({'joints': [{'bone': 'a', 'head': [0, 0, 0], 'head_offset': [0, 0, 0]}]})

    def test_identity_maps(self):
        for m in identity_maps(SKELETON).values():
            self.assertLess(max(abs(a - b) for a, b in zip(apply_map(m, [3., -1., 2.]), [3., -1., 2.])), 1e-12)

    def test_validation_and_plan_refusals(self):
        for value, path in (({}, 'rig.parametric'), ({'joints': [{'bone': 'a'}]}, 'rig.parametric.joints[0]'),
                            ({'sections': [{'bone': 'a', 'scale': 20}]}, 'rig.parametric.sections[0].scale'),
                            ({'joints': [{'bone': 'a', 'head': [0, 0, 0]}], 'mirror': {'axis': 'w', 'pairs': []}}, 'rig.parametric.mirror')):
            with self.assertRaises(InputError) as caught:
                validate_parametric(value)
            self.assertEqual(caught.exception.path, path)
        with self.assertRaises(ValueError):
            plan(SKELETON, table(joints=[{'bone': 'tail_bone', 'head': [0, 0, 0]}]))
        with self.assertRaises(ValueError):
            plan(SKELETON, table(joints=[{'bone': 'arm_L', 'tail': [.2, 1.5, 0.]}]))  # no length
        base = {'parts': [{'id': 'body', 'source': {'file': 'body.fbx', 'sha256': 'a' * 64}, 'max_points': 10, 'skin': True}],
                'rig': {'parametric': {'joints': [{'bone': 'hips', 'head': [0, 1, 0]}]}}}
        with self.assertRaises(InputError) as caught:
            validate_assembly(base)
        self.assertEqual(caught.exception.path, 'rig.parametric')


if __name__ == '__main__':
    unittest.main()
