"""assembly_job rig rules: skeleton file, skinned parts, names, and the skinning arithmetic (no Houdini)."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from assembly_rig import capture_regions, deform_error
from assembly_spec import node_name, parse_skeleton, resolve_sources, validate_assembly, worker_error

JOB = 'b' * 32
BONES = [{'id': 'Root', 'head': [0, 0, 0], 'tail': [0, 1, 0]},
         {'id': 'Arm', 'parent': 'Root', 'head': [0, 1, 0], 'tail': [1, 1, 0], 'basis': [[1, 0, 0], [0, 1, 0], [0, 0, 1]]},
         {'id': 'Hand', 'parent': 'Arm', 'head': [1, 1, 0], 'tail': [1.2, 1, 0]}]


def write(path, data):
    with open(path, 'wb') as handle:
        handle.write(data)


class FakeGeo(object):
    def __init__(self, points):
        self.points = [float(x) for p in points for x in p]

    def pointFloatAttribValues(self, name):
        return self.points


class FakeTable(object):
    """The Houdini 17.5 hou.IndexPairPropertyTable methods capture_regions uses (names as in 17.5.460)."""
    def __init__(self, rows):
        self.rows = rows

    def numIndices(self):
        return len(self.rows)

    def stringPropertyValueAtIndex(self, name, row):
        assert name == 'pCaptPath'
        return self.rows[row][0]

    def floatListPropertyValueAtIndex(self, name, row):
        assert name == 'pCaptData'
        return self.rows[row][1]


class FakeCapture(object):
    def __init__(self, rows):
        self.table = FakeTable(rows)

    def indexPairPropertyTables(self):
        return [self.table]


class FakeCaptured(object):
    def __init__(self, rows):
        self.attrib = FakeCapture(rows)

    def findPointAttrib(self, name):
        return self.attrib if name == 'boneCapture' else None

    def findGlobalAttrib(self, name):
        return None


class RigTests(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.imports = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.addCleanup(shutil.rmtree, self.imports)
        self.data = b'skinned part'
        self.sha = hashlib.sha256(self.data).hexdigest()
        art = os.path.join(self.runs, JOB, 'artifacts')
        os.makedirs(art)
        write(os.path.join(art, 'geometry.bgeo.sc'), self.data)
        write(os.path.join(self.runs, JOB, 'PROCESS.json'), json.dumps({'sop_readback_verified': True}).encode())
        write(os.path.join(art, 'RESULT.json'), json.dumps({'own_bgeo_reloaded': True, 'points': 30, 'primitives': 10,
                   'files': {'geometry.bgeo.sc': {'sha256': self.sha}}}).encode())
        self.skeleton = json.dumps(BONES).encode()
        write(os.path.join(self.imports, 'rig.json'), self.skeleton)

    def args(self, rig=None, **part):
        base = {'id': 'body', 'source': {'job': JOB, 'sha256': self.sha}, 'max_points': 100, 'skin': True}
        base.update(part)
        value = {'parts': [base]}
        value['rig'] = rig if rig is not None else {
            'skeleton': {'file': 'rig.json', 'sha256': hashlib.sha256(self.skeleton).hexdigest()}}
        return value

    def test_skeleton_order_and_refusals(self):
        bones = parse_skeleton(json.dumps(list(reversed(BONES))))
        self.assertEqual([b['id'] for b in bones], ['Root', 'Arm', 'Hand'])
        self.assertIsNone(bones[0]['parent'])
        bad = [BONES[:1] + [dict(BONES[1], parent='Missing')],
               [dict(BONES[0], head=[0, 0])], BONES + [BONES[1]], 'not json']
        for data in bad:
            with self.subTest(data=str(data)[:40]), self.assertRaises(ValueError) as caught:
                parse_skeleton(data if isinstance(data, str) else json.dumps(data))
            self.assertEqual(caught.exception.path, 'rig.skeleton')
        loop = [dict(BONES[0]), {'id': 'A', 'parent': 'B', 'head': [0, 0, 0], 'tail': [0, 1, 0]},
                {'id': 'B', 'parent': 'A', 'head': [0, 0, 0], 'tail': [0, 1, 0]}]
        with self.assertRaises(ValueError):
            parse_skeleton(json.dumps(loop))

    def test_other_skeleton_layouts(self):
        mixamo = {'bones': [{'name': 'mixamorig:Hips', 'position': [0, 100, 0]},
                            {'name': 'mixamorig:Spine', 'parent': 'mixamorig:Hips', 'position': [0, 110, 0]},
                            {'name': 'spine.001', 'parent': 'mixamorig:Spine', 'translate': [0, 120, 0], 'roll': 0},
                            {'name': 'Prop', 'parent': '', 'origin': [50, 0, 0]}]}
        bones = parse_skeleton(json.dumps(mixamo), 'cm')
        self.assertEqual([b['id'] for b in bones], ['mixamorig_Hips', 'Prop', 'mixamorig_Spine', 'spine_001'])
        self.assertEqual(bones[0]['head'], [0., 1., 0.])
        self.assertEqual(bones[0]['tail'], [0., 1.1, 0.])
        self.assertEqual(bones[2]['parent'], 'mixamorig_Hips')
        self.assertAlmostEqual(bones[3]['tail'][1], 1.25)
        by_name = parse_skeleton(json.dumps({'Root': {'head': [0, 0, 0]}, 'Tip': {'parent': 'Root', 'head': [0, 1, 0]}}))
        self.assertEqual([b['id'] for b in by_name], ['Root', 'Tip'])
        self.assertEqual(node_name('2nd bone'), '_2nd_bone')
        with self.assertRaises(ValueError) as caught:
            parse_skeleton(json.dumps([{'name': 'a:b', 'head': [0, 0, 0]}, {'name': 'a.b', 'head': [0, 0, 0]}]))
        self.assertIn('same Houdini name', str(caught.exception))
        with self.assertRaises(ValueError):
            parse_skeleton(json.dumps([{'name': 'NoPosition'}]))

    def test_rig_from_capture_regions_needs_no_file(self):
        spec = validate_assembly(self.args(rig={'test_pose': {'bone': 'mixamorig:LeftArm', 'rotate': [0, 0, 20]}}))
        self.assertNotIn('skeleton', spec['rig'])
        self.assertEqual(len(resolve_sources(spec, self.runs, self.imports)), 1)
        with self.assertRaises(ValueError) as caught:
            validate_assembly(self.args(rig={'unit': 'cm'}))
        self.assertEqual(caught.exception.path, 'rig.unit')

    def test_skinned_parts_need_a_rig_and_rig_space(self):
        value = self.args()
        del value['rig']
        cases = [(value, 'parts[0].skin'), (self.args(translate=[1, 0, 0]), 'parts[0]'),
                 (self.args(rig={'skeleton': {'file': '../rig.json', 'sha256': 'a' * 64}}), 'rig.skeleton'),
                 (self.args(rig={'skeleton': {'file': 'rig.json', 'sha256': 'a' * 64},
                                 'test_pose': {'bone': 'Arm', 'rotate': [0, 120, 0]}}), 'rig.test_pose.rotate[1]'),
                 (self.args(names=['Hair', 'Hair']), 'parts[0].names'), (self.args(names=['bad name']), 'parts[0].names')]
        for request, path in cases:
            with self.subTest(path=path), self.assertRaises(ValueError) as caught:
                validate_assembly(request)
            self.assertEqual(caught.exception.path, path)
        spec = validate_assembly(self.args(names=['Body', 'Hair']))
        self.assertEqual(spec['parts'][0]['names'], ['Body', 'Hair'])

    def test_skeleton_file_is_checked_before_a_worker(self):
        spec = validate_assembly(self.args())
        self.assertEqual(len(resolve_sources(spec, self.runs, self.imports)), 1)
        wrong = validate_assembly(self.args(rig={'skeleton': {'file': 'rig.json', 'sha256': 'c' * 64}}))
        with self.assertRaises(ValueError) as caught:
            resolve_sources(wrong, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'rig.skeleton.sha256')
        pose = validate_assembly(self.args(rig=dict(self.args()['rig'], test_pose={'bone': 'Leg', 'rotate': [0, 0, 30]})))
        with self.assertRaises(ValueError) as caught:
            resolve_sources(pose, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'rig.test_pose.bone')

    def test_linear_blend_skinning_arithmetic(self):
        source = FakeGeo([(1, 0, 0), (0, 1, 0)])
        identity = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)
        moved = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 2, 0, 1)
        pairs = [[(0, 1.)], [(0, .5), (1, .5)]]
        expected = FakeGeo([(1, 0, 0), (0, 2, 0)])
        self.assertAlmostEqual(deform_error(source, expected, pairs, [identity, moved]), 0.)
        self.assertAlmostEqual(deform_error(source, FakeGeo([(1, 0, 0), (0, 1, 0)]), pairs, [identity, moved]), 1.)
        self.assertEqual(deform_error(source, source), 0.)

    def test_capture_regions_and_worker_refusal(self):
        data = list(range(20))
        regions = capture_regions(FakeCaptured([('Root/cregion 0', data), ('Arm/cregion 0', data)]))
        self.assertEqual([r[0] for r in regions], ['Root', 'Arm'])
        self.assertEqual(len(regions[0][1]), 16)
        self.assertEqual(capture_regions(FakeCaptured([('Hips/cregion', data)]))[0][0], 'Hips')
        for path in ('/obj/Rig/Root/cregion 0', 'Rig/Root/cregion 0'):
            with self.assertRaises(ValueError):
                capture_regions(FakeCaptured([(path, data)]))
        stderr = 'Traceback (most recent call last):\n  File "x"\nValueError: bone Root could not be placed\n'
        self.assertEqual(worker_error(stderr), 'bone Root could not be placed')
        self.assertIsNone(worker_error('Segmentation fault'))
        self.assertEqual(worker_error('x\nhou.InvalidSize: Invalid size.'), 'hou.InvalidSize: Invalid size.')


if __name__ == '__main__':
    unittest.main()
