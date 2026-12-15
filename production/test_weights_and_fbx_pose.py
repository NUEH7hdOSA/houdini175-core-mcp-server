"""Weights taken from another geometry, and the pose of a written FBX computed from the file (no Houdini; generic shapes)."""
import math
import unittest

import fbx_pose
from assembly_chains import same_positions, source_weights, validate_ranges
from glb_io import IDENTITY
from input_errors import InputError

SHA = 'c' * 64


class FakeAttrib(object):
    def __init__(self, name, size=1, kind='Float'):
        self._name, self._size, self._kind = name, size, kind

    def name(self):
        return self._name

    def size(self):
        return self._size

    def dataType(self):
        kind = self._kind
        return type('T', (), {'name': lambda self: kind})()


class FakeGeo(object):
    """Point float attributes only."""
    def __init__(self, columns, sizes=None):
        self.columns, self.sizes = columns, sizes or {}

    def pointAttribs(self):
        return [FakeAttrib(n, self.sizes.get(n, 1)) for n in sorted(self.columns)]

    def pointFloatAttribValues(self, name):
        return self.columns[name]


def ranges(entry):
    chains = [{'parent': 'b1', 'bones': [{'name': 'c0'}]}]
    return validate_ranges([dict({'part': 'arm', 'group': 'tip'}, **entry)], chains, set(['arm']))


class WeightSourceTests(unittest.TestCase):
    def test_a_source_is_read(self):
        entry = ranges({'weights_from': {'file': 'w.bgeo.sc', 'sha256': SHA, 'prefix': 'w_'}})[0]
        self.assertEqual(entry['weights_from'], {'file': 'w.bgeo.sc', 'sha256': SHA, 'prefix': 'w_'})
        entry = ranges({'weights_from': {'job': 'a' * 32, 'sha256': SHA}})[0]
        self.assertEqual(entry['weights_from'], {'job': 'a' * 32, 'sha256': SHA, 'prefix': None})

    def test_bad_sources_are_refused(self):
        cases = [{'weights_from': {'file': 'w.fbx', 'sha256': SHA}},
                 {'weights_from': {'file': '../w.bgeo', 'sha256': SHA}},
                 {'weights_from': {'file': 'w.bgeo', 'sha256': SHA, 'prefix': 'bad-prefix'}},
                 {'weights_from': {'file': 'w.bgeo', 'sha256': SHA, 'path': 'x'}},
                 {'weights_from': {'file': 'w.bgeo', 'sha256': SHA}, 'root_blend': 10}]
        for entry in cases:
            with self.subTest(entry=entry), self.assertRaises(InputError):
                ranges(entry)

    def test_weights_by_attribute(self):
        geo = FakeGeo({'w_c0': [0., .25, 1.], 'w_b1': [1., .75, 0.], 'other': [5., 5., 5.]})
        self.assertEqual(source_weights(geo, 'w_', set(['b1', 'c0'])), [{'b1': 1.}, {'b1': .75, 'c0': .25}, {'c0': 1.}])

    def test_unknown_bones_and_shapes_are_refused(self):
        with self.assertRaises(ValueError):
            source_weights(FakeGeo({'w_zz': [1.]}), 'w_', set(['b1']))
        with self.assertRaises(ValueError):
            source_weights(FakeGeo({'w_b1': [1., 1., 1.]}, {'w_b1': 3}), 'w_', set(['b1']))
        with self.assertRaises(ValueError):
            source_weights(FakeGeo({'q_b1': [1.]}), 'w_', set(['b1']))

    def test_positions_must_match(self):
        self.assertEqual(same_positions([0., 0., 0., 1., 0., 0.], [0., 0., 0., 1., 0., 2e-6]), 2e-6)
        with self.assertRaises(ValueError):
            same_positions([0., 0., 0.], [0., 0., 0., 1., 0., 0.])


def model(name, translate, rotate=(0., 0., 0.), kind='LimbNode', order=0, extra=''):
    body = ('Properties70:  {\n P: "RotationOrder", "enum", "", "",%d\n'
            ' P: "Lcl Translation", "Lcl Translation", "", "A",%r,%r,%r\n'
            ' P: "Lcl Rotation", "Lcl Rotation", "", "A",%r,%r,%r\n%s}\n') % ((order,) + tuple(translate) + tuple(rotate) + (extra,))
    return ('Model', name, kind, body)


def two_bones():
    """A root bone at x=0, a child bone at x=1, and a mesh with one vertex on each."""
    tree = {'objects': {1: model('root', (0., 0., 0.)), 2: model('tip', (1., 0., 0.)), 3: model('mesh', (0., 0., 0.), kind='Mesh')},
            'children': {1: [2]}}
    def link(x):
        return (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., x, 0., 0., 1.)
    meshes = {'mesh': {'vertices': [0.5, 0., 0., 1.5, 0., 0.], 'clusters': [
        {'bone': 'root', 'indexes': [0], 'weights': [1.], 'link': link(0.)},
        {'bone': 'tip', 'indexes': [1], 'weights': [1.], 'link': link(1.)}]}}
    return tree, meshes


def about_z(degrees, at=(0., 0., 0.)):
    rotation = fbx_pose.euler((0., 0., degrees))
    to = fbx_pose._matrix(((1, 0, 0), (0, 1, 0), (0, 0, 1)), at)
    back = fbx_pose._matrix(((1, 0, 0), (0, 1, 0), (0, 0, 1)), [-a for a in at])
    from glb_io import multiply
    return multiply(to, multiply(rotation, back))


class FbxPoseTests(unittest.TestCase):
    def test_properties_and_euler_orders(self):
        props = fbx_pose.properties(model('a', (1., 2., 3.), (90., 0., 0.), order=4)[3])
        self.assertEqual(props['Lcl Translation'], [1., 2., 3.])
        m = fbx_pose.local(props)
        self.assertAlmostEqual(m[12], 1.)
        self.assertAlmostEqual(m[6], 1.)   # x rotation of 90: the y axis goes to z
        xyz = fbx_pose.euler((30., 40., 0.), 'XYZ')
        yxz = fbx_pose.euler((30., 40., 0.), 'YXZ')
        self.assertGreater(max(abs(a - b) for a, b in zip(xyz, yxz)), 1e-3)

    def test_rest_pose_keeps_the_vertices(self):
        tree, meshes = two_bones()
        result = fbx_pose.pose(tree, meshes, 'tip', IDENTITY)
        rest, posed, still = result['meshes']['mesh']
        self.assertEqual(result['bind_rest_max_error'], 0.)
        self.assertEqual(posed, rest)
        self.assertEqual(still, [True, False])

    def test_rotating_the_root_moves_both_and_the_tip_only_its_own(self):
        tree, meshes = two_bones()
        _, posed, still = fbx_pose.pose(tree, meshes, 'root', about_z(90.))['meshes']['mesh']
        for got, want in zip(posed, [0., .5, 0., 0., 1.5, 0.]):
            self.assertAlmostEqual(got, want)
        self.assertEqual(still, [False, False])
        _, posed, still = fbx_pose.pose(tree, meshes, 'tip', about_z(90., (1., 0., 0.)))['meshes']['mesh']
        for got, want in zip(posed, [.5, 0., 0., 1., .5, 0.]):
            self.assertAlmostEqual(got, want)
        self.assertEqual(still, [True, False])

    def test_a_moved_bind_is_reported(self):
        tree, meshes = two_bones()
        meshes['mesh']['clusters'][1]['link'] = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 1.25, 0., 0., 1.)
        self.assertAlmostEqual(fbx_pose.pose(tree, meshes, 'tip', IDENTITY)['bind_rest_max_error'], .25)

    def test_unsupported_and_missing_are_refused(self):
        tree, meshes = two_bones()
        with self.assertRaises(ValueError):
            fbx_pose.pose(tree, meshes, 'nobody', IDENTITY)
        pivot = model('p', (0., 0., 0.), extra=' P: "RotationPivot", "Vector3D", "Vector", "",0,1,0\n')
        with self.assertRaises(ValueError):
            fbx_pose.local(fbx_pose.properties(pivot[3]))


if __name__ == '__main__':
    unittest.main()
