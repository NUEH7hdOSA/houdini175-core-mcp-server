"""export.hierarchy: origins and parents of static GLB meshes, written and read back (no Houdini)."""
import copy
import unittest

import assembly_hierarchy as hierarchy
from assembly_fbx import validate_export
from assembly_spec import validate_assembly
from glb_io import IDENTITY, compose, multiply, read_glb, write_glb
from input_errors import InputError

SCALED = (2., 0., 0., 0., 0., 2., 0., 0., 0., 0., 2., 0., 0., 3., 0., 1.)  # uniform scale 2, moved up 3
TURNED = (0., 1., 0., 0., -1., 0., 0., 0., 0., 0., 1., 0., 5., 0., 0., 1.)  # 90 degrees about Z at x = 5
TRIANGLE = [0., 0., 0., 1., 0., 0., 0., 0., 1.]


def mesh(name, world):
    return {'name': name, 'world': world, 'skinned': False, 'positions': list(TRIANGLE), 'normals': [0., 1., 0.] * 3,
            'uvs': None, 'indices': [0, 2, 1], 'targets': []}


def run(entries, joints=(), holder=None):
    meshes = [mesh('part_clasp', TURNED), mesh('part_ring', SCALED), mesh('part_bead', IDENTITY)]
    infos = [{'P': list(TRIANGLE), 'points': [0, 1, 2], 'world': m['world']} for m in meshes]
    entries = hierarchy.validate_hierarchy(entries, ['ring', 'clasp', 'bead'], rig={'skeleton': {}})
    joints = list(joints)
    plans = hierarchy.apply(entries, ['clasp', 'ring', 'bead'], meshes, infos, joints)
    scene = {'joints': joints, 'meshes': meshes}
    if holder is not None:
        scene['mesh_parent'] = holder
    read = read_glb(write_glb(scene))
    return plans, read, joints, entries


class HierarchyTests(unittest.TestCase):
    def test_child_before_parent_keeps_the_scene_and_gets_local_transforms(self):
        plans, read, joints, entries = run([{'mesh': 'clasp', 'origin': [5, 1, 0], 'rotate': [0, 0, 0], 'parent': 'ring'},
                                            {'mesh': 'ring', 'origin': 'center'}, {'mesh': 'bead', 'parent': 'clasp'}])
        nodes = hierarchy.check(plans, read, joints)
        self.assertEqual(nodes['part_ring']['origin_world'], [1., 3., 1.])  # bounds 0..2, y = 3
        self.assertEqual((nodes['part_clasp']['parent'], nodes['part_clasp']['parent_kind']), ('part_ring', 'mesh'))
        self.assertEqual(nodes['part_clasp']['local']['position'], [4., -2., -1.])
        self.assertEqual(nodes['part_bead']['local']['position'], [-5., -1., 0.])
        self.assertLess(max(n['world_position_max_error'] for n in nodes.values()), 1e-6)
        self.assertEqual(len(read['document']['scenes'][0]['nodes']), 1)  # only the ring is at the top
        ring = [n for n in read['document']['nodes'] if n['name'] == 'part_ring'][0]
        self.assertNotIn('scale', ring)  # the part scale is baked into the vertices
        self.assertEqual(read['meshes']['part_clasp']['NORMAL'][:3], [-1., 0., 0.])  # turned with the vertices
        hierarchy.check_parent(entries, {'nodes': nodes}, read['document'])
        wrong = copy.deepcopy(nodes)
        wrong['part_bead']['parent'] = 'part_ring'
        with self.assertRaises(ValueError):
            hierarchy.check_parent(entries, {'nodes': wrong}, read['document'])

    def test_a_static_mesh_hangs_from_a_bone_and_others_from_the_holder(self):
        joints = [{'name': 'b0', 'parent': 1, 'world': TURNED}, {'name': 'top', 'parent': None, 'world': SCALED, 'skin': False}]
        plans, read, joints, _ = run([{'mesh': 'clasp', 'parent_bone': 'b0'}, {'mesh': 'ring'}], joints, 1)
        nodes = hierarchy.check(plans, read, joints, 'top')
        self.assertEqual((nodes['part_clasp']['parent'], nodes['part_clasp']['parent_kind']), ('b0', 'bone'))
        self.assertEqual(nodes['part_clasp']['local'], {'position': [0., 0., 0.], 'quaternion': [0., 0., 0., 1.]})
        self.assertEqual(nodes['part_ring']['parent'], 'top')
        self.assertEqual(hierarchy.parents(read['document'])['part_bead'], 'top')

    def test_readback_catches_a_changed_parent_or_transform(self):
        plans, read, joints, _ = run([{'mesh': 'clasp', 'parent': 'ring'}])
        moved = copy.deepcopy(read)
        [n for n in moved['document']['nodes'] if n['name'] == 'part_clasp'][0]['translation'][0] += .01
        with self.assertRaisesRegex(ValueError, 'local transform'):
            hierarchy.check(plans, moved, joints)
        [n for n in read['document']['nodes'] if n['name'] == 'part_ring'][0]['children'] = []
        with self.assertRaisesRegex(ValueError, 'hangs from'):
            hierarchy.check(plans, read, joints)

    def test_rotation_order_is_x_then_y_then_z(self):
        turn = hierarchy.rotation([90, 0, 90])
        by_step = multiply(hierarchy.rotation([0, 0, 90]), hierarchy.rotation([90, 0, 0]))
        self.assertLess(max(abs(a - b) for a, b in zip(turn, by_step)), 1e-12)
        self.assertEqual([round(v, 9) for v in hierarchy.rotation([90, 0, 0])[4:7]], [0., 0., 1.])  # Y goes to Z
        self.assertEqual(compose({}), IDENTITY)

    def test_unknown_meshes_and_bones_are_named(self):
        with self.assertRaisesRegex(ValueError, 'parent_bone'):
            run([{'mesh': 'clasp', 'parent_bone': 'nope'}])
        entries = hierarchy.validate_hierarchy([{'mesh': 'ring:Gem'}], ['ring'], split=True)
        with self.assertRaisesRegex(ValueError, 'no mesh ring:Gem'):
            hierarchy.apply(entries, ['ring:Stone'], [mesh('a', IDENTITY)], [{'P': TRIANGLE, 'points': [0, 1, 2]}], [])


class RequestTests(unittest.TestCase):
    def refused(self, entries, path, **extra):
        with self.assertRaises(InputError) as caught:
            validate_export(dict({'format': 'glb', 'hierarchy': entries}, **extra), ['ring', 'clasp', 'body'], None, ['body'], ['clasp'])
        self.assertEqual(caught.exception.path, 'export.hierarchy' + path)

    def test_refusals_name_the_field(self):
        self.refused([], '')
        self.refused([{'mesh': 'hat'}], '[0].mesh')
        self.refused([{'mesh': 'body'}], '[0].mesh')
        self.refused([{'mesh': 'clasp'}], '[0].mesh')
        self.refused([{'mesh': 'ring:Gem'}], '[0].mesh')
        self.refused([{'mesh': 'ring'}, {'mesh': 'ring'}], '[1].mesh')
        self.refused([{'mesh': 'ring', 'origin': [0, 0]}], '[0].origin')
        self.refused([{'mesh': 'ring', 'origin': [0, 0, float('nan')]}], '[0].origin')
        self.refused([{'mesh': 'ring', 'parent': 'ring'}], '[0].parent')
        self.refused([{'mesh': 'ring', 'parent_bone': 'b0'}], '[0].parent_bone')
        self.refused([{'mesh': 'ring', 'parent': 'clasp', 'parent_bone': 'b0'}], '[0]')
        self.refused([{'mesh': 'ring:A', 'parent': 'ring:B'}, {'mesh': 'ring:B', 'parent': 'ring:A'}], '[0].parent', split_names=True)
        with self.assertRaises(InputError):
            validate_export({'format': 'fbx', 'hierarchy': [{'mesh': 'ring'}]}, ['ring'])

    def test_whole_request(self):
        part = lambda i: {'id': i, 'source': {'job': 'a' * 32, 'sha256': 'b' * 64}, 'max_points': 100}
        spec = validate_assembly({'parts': [part('ring'), part('clasp')], 'export': {'format': 'glb', 'hierarchy': [
            {'mesh': 'clasp', 'origin': [0, 1, 0], 'parent': 'ring'}]}})
        self.assertEqual(spec['export']['hierarchy'], [{'mesh': 'clasp', 'origin': [0., 1., 0.], 'rotate': None,
                                                       'parent': 'ring', 'parent_bone': None}])


if __name__ == '__main__':
    unittest.main()
