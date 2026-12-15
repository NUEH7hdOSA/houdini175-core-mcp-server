"""Read-back checks of the exported skeleton tree (no Houdini; generic shapes only)."""
import unittest

import glb_io
from assembly_glb import _same_tree, skeleton_match
from test_glb_io import scene


class FakeBone(object):
    def __init__(self, name, parent=None):
        self._name, self._parent = name, parent

    def name(self):
        return self._name

    def inputs(self):
        return (self._parent,) if self._parent is not None else ()


def rig():
    b0 = FakeBone('b0')
    return {'b0': b0, 'b1': FakeBone('b1', b0)}


class SkeletonTreeTests(unittest.TestCase):
    def test_glb_tree_matches_the_rig(self):
        document = glb_io.read_glb(glb_io.write_glb(scene()))['document']
        self.assertEqual(skeleton_match(document, rig()), {'bones': 2, 'names_parents_match': True})

    def test_a_moved_parent_or_a_missing_bone_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'b1'):
            _same_tree('FBX', {'b0': None, 'b1': None}, rig())
        with self.assertRaisesRegex(ValueError, 'b1'):
            _same_tree('GLB', {'b0': None}, rig())


if __name__ == '__main__':
    unittest.main()
