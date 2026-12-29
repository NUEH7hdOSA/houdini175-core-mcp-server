"""export.accessories: request rules, the accessory file in the bone's frame and the body skeleton check (no Houdini)."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import assembly_accessory as aa
import assembly_glb
import glb_io
from assembly_hierarchy import rotation
from assembly_spec import validate_assembly

SHA = 'c' * 64
CHAINS = [{'parent': 'Hand', 'bones': [{'name': 'charm_0', 'head': [1, 1, 0], 'tail': [1, .9, 0]},
                                       {'name': 'charm_1', 'head': [1, .9, 0], 'tail': [1, .8, 0]}]},
          {'parent': 'Root', 'bones': [{'name': 'tail_0', 'head': [0, 0, 0], 'tail': [0, 0, -1]}]}]
SKELETON = [{'id': 'Root', 'head': [0, 0, 0], 'tail': [0, 1, 0]}, {'id': 'Spare', 'parent': 'Root', 'head': [0, 1, 0], 'tail': [0, 2, 0]},
            {'id': 'Hand', 'parent': 'Root', 'head': [1, 1, 0], 'tail': [1.2, 1, 0]}]


def request(accessories, **export):
    part = lambda i: {'id': i, 'source': {'job': 'a' * 32, 'sha256': SHA}, 'max_points': 9, 'skin': True}
    return {'parts': [part('body'), part('charm'), part('tail')],
            'rig': {'skeleton': {'file': 's.json', 'sha256': SHA}, 'add_chains': copy.deepcopy(CHAINS)},
            'export': dict({'format': 'glb', 'accessories': accessories}, **export)}


CHARM = {'id': 'charm', 'bone': 'Hand', 'parts': ['charm']}


class RequestTests(unittest.TestCase):
    def test_defaults_to_the_chains_of_the_bone(self):
        export = validate_assembly(request([CHARM]))['export']
        self.assertEqual(export['accessories'], [dict(CHARM, chains=[0])])
        from assembly_fbx import expected_files
        self.assertIn('accessory_charm.glb', expected_files(validate_assembly(request([CHARM]))))

    def test_refusals_are_located(self):
        two = lambda **k: [CHARM, dict({'id': 'b', 'bone': 'Root', 'parts': ['tail']}, **k)]
        cases = [([], 'export.accessories'), ([dict(CHARM, bone='Spare')], 'export.accessories[0].bone'),
                 ([dict(CHARM, chains=[1])], 'export.accessories[0].chains'), ([dict(CHARM, parts=['none'])], 'export.accessories[0].parts'),
                 (two(parts=['charm']), 'export.accessories[1].parts'), (two(id='charm'), 'export.accessories[1].id'),
                 ([dict(CHARM, parts=['charm', 'tail', 'body'])], 'export.accessories'), ([dict(CHARM, x=1)], 'export.accessories[0]')]
        for value, path in cases:
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                validate_assembly(request(value))
            self.assertEqual(caught.exception.path, path)
        with self.assertRaises(ValueError) as caught:
            validate_assembly(dict(request([CHARM]), export={'format': 'fbx', 'accessories': [CHARM]}))
        self.assertEqual(caught.exception.path, 'export.accessories')

    def test_things_in_the_body_file_cannot_use_a_bone_it_lacks(self):
        ball = {'bone': 'charm_1', 'shape': 'sphere', 'radius': .1, 'center': [0, 0, 0]}
        with self.assertRaises(ValueError) as caught:
            validate_assembly(request([CHARM], colliders=[ball]))
        self.assertEqual(caught.exception.path, 'export.colliders[0].bone')
        validate_assembly(request([CHARM], colliders=[dict(ball, bone='tail_0')]))


class Matrix(object):
    def __init__(self, m):
        self.m = m

    def asTuple(self):
        return self.m

    def extractTranslates(self):
        return self.m[12:15]


class Bone(object):
    def __init__(self, net, name, parent, world):
        self._net, self._name, self._parent, self.world = net, name, parent, tuple(world)
        net.kids.append(self)

    name = lambda self: self._name
    parent = lambda self: self._net
    inputs = lambda self: (self._parent,) if self._parent else ()
    worldTransform = lambda self: Matrix(self.world)


class Net(object):
    def __init__(self):
        self.kids = []

    children = lambda self: self.kids


def placed(degrees, head):
    return rotation(degrees)[:12] + tuple(float(v) for v in head) + (1.,)


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        net = Net()
        root = Bone(net, 'Root', None, placed((0, 0, 0), (0, 0, 0)))
        hand = Bone(net, 'Hand', root, placed((30, 40, 50), (1, 1, 0)))
        Bone(net, 'Spare', root, placed((0, 0, 9), (0, 1, 0)))
        first = Bone(net, 'charm_0', hand, placed((90, 0, 0), (1, 1, 0)))
        Bone(net, 'charm_1', first, placed((80, 0, 10), (1, .9, 0)))
        Bone(net, 'tail_0', root, placed((0, 0, 0), (0, 0, 0)))
        self.bones = dict((b.name(), b) for b in net.kids)
        self.regions = [(b.name(),) for b in net.kids]
        self.weights = {'body': [{'Root': 1.}, {'Hand': 1.}, {'Root': .5, 'Hand': .5}], 'tail': [{'tail_0': 1.}] * 3,
                        'charm': [{'Hand': 1.}, {'charm_0': .5, 'Hand': .5}, {'charm_1': 1.}]}
        self.P = {'body': [0., 0., 0., 1., 0., 0., 0., 1., 0.], 'tail': [0., 0., 0., 0., 0., -1., .1, 0., -1.],
                  'charm': [1., 1., 0., 1.1, .9, 0., 1., .8, .1]}
        self.original = [{'id': b['id'], 'parent': b.get('parent'), 'head': b['head'], 'world': None} for b in SKELETON]

    def fake_mesh(self, geo, label, skin, offsets, world, table=None, colors=False):
        points, index = skin
        joints, weights = [], []
        for entry in points:
            j, w, _ = glb_io.four_influences(entry, index)
            joints.extend(j)
            weights.extend(w)
        P = self.P[geo]
        mesh = {'name': label, 'world': None, 'skinned': True, 'positions': list(P), 'normals': None, 'uvs': None, 'uvs2': None,
                'indices': [2, 1, 0], 'primitives': [{'material': None, 'indices': [2, 1, 0]}], 'targets': [], 'joints': joints, 'weights': weights}
        return mesh, {'polygons': [[0, 1, 2]], 'P': P, 'points': [0, 1, 2], 'skin': skin, 'offsets': [], 'world': None, 'trimmed_points': 0,
                      'largest_trimmed_share': 0., 'most_influences': 2}

    def export(self, accessories=(dict(CHARM, chains=[0]),), chains=CHAINS):
        plan = [('part_' + i, {'id': i, 'skin': True}, i, None, [], None) for i in ('body', 'charm', 'tail')]
        pairs = lambda geo, count: ([[([r[0] for r in self.regions].index(b), w) for b, w in e.items()] for e in self.weights[geo]], {})
        with mock.patch('assembly_glb.mesh_data', self.fake_mesh), mock.patch('assembly_rig.weights', pairs):
            return assembly_glb.export_glb(None, plan, self.bones, self.regions, lambda source, label: source, self.folder,
                                           {'joint_axes': 'bone', 'accessories': list(accessories)}, None, None, None, None, chains, self.original)

    def read(self, name):
        with open(os.path.join(self.folder, name), 'rb') as handle:
            return glb_io.read_glb(handle.read())

    def test_body_keeps_its_skeleton_and_the_accessory_has_its_own(self):
        report = self.export()
        body, charm = self.read('assembly.glb'), self.read('accessory_charm.glb')
        order = lambda r: [r['document']['nodes'][i]['name'] for i in r['document']['skins'][0]['joints']]
        # Houdini made Hand before Spare; the file's order wins
        self.assertEqual(order(body), ['Root', 'Spare', 'Hand', 'tail_0'])
        self.assertEqual(sorted(body['meshes']), ['part_body', 'part_tail'])
        self.assertEqual(report['body_skeleton']['added_joints'], ['tail_0'])
        self.assertTrue(report['body_skeleton']['order_unchanged'])
        self.assertEqual(report['body_skeleton']['rotations_compared'], 0)
        self.assertEqual(order(charm), ['accessory_charm_root', 'charm_0', 'charm_1'])
        self.assertEqual(sorted(charm['meshes']), ['part_charm'])
        self.assertEqual([round(v, 12) for v in charm['joints']['accessory_charm_root']], list(glb_io.IDENTITY))
        # under the bone, the file lies where the scene had it
        got = aa._turned(self.bones['Hand'].world, charm['meshes']['part_charm']['POSITION'], 1.)
        self.assertLess(max(abs(a - b) for a, b in zip(got, self.P['charm'])), 1e-6)
        self.assertLess(report['accessories'][0]['scene_position_max_error'], 1e-6)

    def test_weights_outside_the_file_are_refused(self):
        self.weights['charm'][0] = {'Root': .2, 'Hand': .8}
        with self.assertRaisesRegex(ValueError, r'part_charm of accessory charm has weights .*Root \(1 points\)'):
            self.export()
        self.weights['charm'][0], self.weights['body'][0] = {'Hand': 1.}, {'charm_1': 1.}
        with self.assertRaisesRegex(ValueError, r'part_body of assembly.glb has weights .*charm_1'):
            self.export()

    def test_parent_reads_the_files_again(self):
        report = self.export()
        path = os.path.join(self.folder, 'skeleton.json')
        with open(path, 'w') as handle:
            json.dump(SKELETON, handle)
        spec = {'rig': {'add_chains': CHAINS}, 'export': {'joint_axes': 'bone', 'accessories': [dict(CHARM, chains=[0])]}}
        aa.check_parent(spec, report, self.folder, path)
        with open(path, 'w') as handle:
            json.dump([SKELETON[0], SKELETON[2], SKELETON[1]], handle)
        with self.assertRaisesRegex(ValueError, 'body joint 1 of assembly.glb is Spare'):
            aa.check_parent(spec, report, self.folder, path)


class JointMatrixTests(unittest.TestCase):
    def test_file_joints_are_read_as_they_are(self):
        from assembly_joints import skeleton_frames
        from skinned_import import skeleton_list
        turned = placed((0, 0, 45), (0, 0, 0))  # no axis of the joint follows the bone
        bones = skeleton_list([('Root', None, turned), ('Arm', 'Root', placed((90, 0, 0), (1, .2, .3)))])
        frames, report = skeleton_frames(bones)
        self.assertEqual(report['read_as'], 'joint matrices')
        for c in range(3):
            for r in range(3):
                self.assertAlmostEqual(frames['Root'][r][c], turned[4 * c + r], 12)

    def test_a_glb_skeleton_passes_the_check_before_the_worker(self):
        from assembly_spec import resolve_sources
        spec = validate_assembly(request([CHARM], joint_axes='skeleton'))
        named = [{'id': b['id'], 'name': b['id'], 'parent': b.get('parent')} for b in SKELETON]
        record = {'path': 'x', 'bytes': 1, 'points': 3, 'primitives': 1}
        with mock.patch('job_outputs.source_record', return_value=record), mock.patch('assembly_spec.skeleton_bones', return_value=named):
            self.assertEqual(len(resolve_sources(spec, 'runs', 'imports')), 3)


class BodyTests(unittest.TestCase):
    def original(self, turn=0.):
        world = placed((0, 0, turn), (0, 1, 0))
        return [{'id': 'Root', 'parent': None, 'head': [0, 0, 0], 'world': glb_io.IDENTITY},
                {'id': 'Arm', 'parent': 'Root', 'head': [0, 1, 0], 'world': world}]

    def glb(self):
        joints = [{'name': 'Root', 'parent': None, 'world': glb_io.IDENTITY}, {'name': 'Arm', 'parent': 0, 'world': placed((0, 0, 0), (0, 1, 0))}]
        mesh = {'name': 'm', 'world': None, 'skinned': True, 'positions': [0., 0., 0., 1., 0., 0., 0., 1., 0.], 'normals': None, 'uvs': None,
                'indices': [0, 1, 2], 'targets': [], 'joints': [0] * 12, 'weights': [1., 0., 0., 0.] * 3}
        return glb_io.read_glb(glb_io.write_glb({'joints': joints, 'meshes': [mesh]}))

    def test_rest_and_parents(self):
        read = self.glb()
        found = aa.check_body(read['document'], read['joints'], self.original(), True)
        self.assertEqual((found['rotations_compared'], found['positions_compared']), (2, 2))
        with self.assertRaisesRegex(ValueError, 'differs at rest'):
            aa.check_body(read['document'], read['joints'], self.original(5.), True)
        self.assertIn('note', aa.check_body(read['document'], read['joints'], self.original(5.), False))
        moved = self.original()
        moved[1]['head'] = [0, 1.01, 0]
        with self.assertRaisesRegex(ValueError, 'differs at rest'):
            aa.check_body(read['document'], read['joints'], moved, True)
        loose = self.original()
        loose[1]['parent'] = None
        with self.assertRaisesRegex(ValueError, 'hangs from Root'):
            aa.check_body(read['document'], read['joints'], loose, True)

    def test_glb_skeleton_file_gives_order_and_rest(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = os.path.join(folder, 'skeleton.glb')
        read = self.glb()
        joints = [{'name': 'Arm', 'parent': 1, 'world': placed((0, 0, 0), (0, 1, 0))}, {'name': 'Root', 'parent': None, 'world': glb_io.IDENTITY}]
        mesh = dict(name='m', world=None, skinned=True, positions=[0., 0., 0., 1., 0., 0., 0., 1., 0.], normals=None, uvs=None,
                    indices=[0, 1, 2], targets=[], joints=[0] * 12, weights=[1., 0., 0., 0.] * 3)
        with open(path, 'wb') as handle:
            handle.write(glb_io.write_glb({'joints': joints, 'meshes': [mesh]}))
        original = aa.original_skeleton(path)
        self.assertEqual([(b['id'], b['parent']) for b in original], [('Arm', 'Root'), ('Root', None)])
        with self.assertRaisesRegex(ValueError, 'body joint 0'):
            aa.check_body(read['document'], read['joints'], original, True)


if __name__ == '__main__':
    unittest.main()
