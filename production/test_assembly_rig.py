"""assembly_job rig rules: skeleton file, skinned parts, names, and the skinning arithmetic (no Houdini)."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import math

from assembly_rig import bone_axes, calibration_orders, capture_regions, deform_error, region_names, skeleton_rolls, weights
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
        # a parent-first file keeps its own order (game exports list joints in skeleton order)
        self.assertEqual([b['id'] for b in bones], ['mixamorig_Hips', 'mixamorig_Spine', 'spine_001', 'Prop'])
        late = {'bones': [{'name': 'Tip', 'parent': 'Mid', 'position': [0, 2, 0]}, {'name': 'Base', 'position': [0, 0, 0]},
                          {'name': 'Mid', 'parent': 'Base', 'position': [0, 1, 0]}]}
        self.assertEqual([b['id'] for b in parse_skeleton(json.dumps(late))], ['Base', 'Mid', 'Tip'])
        self.assertEqual(bones[0]['head'], [0., 1., 0.])
        self.assertEqual(bones[0]['tail'], [0., 1.1, 0.])
        self.assertEqual(bones[1]['parent'], 'mixamorig_Hips')
        self.assertAlmostEqual(bones[2]['tail'][1], 1.25)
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
                 (self.args(names=['Cap', 'Cap']), 'parts[0].names'), (self.args(names=['bad name']), 'parts[0].names')]
        for request, path in cases:
            with self.subTest(path=path), self.assertRaises(ValueError) as caught:
                validate_assembly(request)
            self.assertEqual(caught.exception.path, path)
        spec = validate_assembly(self.args(names=['Torso', 'Cap']))
        self.assertEqual(spec['parts'][0]['names'], ['Torso', 'Cap'])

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

    def test_skeleton_unit_in_the_file(self):
        layout = {'unit': 'cm', 'bones': [{'name': 'mixamorig:Hips', 'position': [0, 100, 0]},
                                          {'name': 'spine.001', 'parent': 'mixamorig:Hips', 'position': [0, 125, 0]}]}
        info = {}
        bones = parse_skeleton(json.dumps(layout), None, info)
        self.assertEqual(bones[0]['head'], [0., 1., 0.])
        self.assertEqual(info, {'unit': 'cm', 'unit_from': 'skeleton file'})
        self.assertEqual(parse_skeleton(json.dumps(layout), 'cm')[1]['head'], [0., 1.25, 0.])
        by_name = {'unit': 'mm', 'Root': {'head': [0, 1000, 0]}}
        self.assertEqual(parse_skeleton(json.dumps(by_name))[0]['head'], [0., 1., 0.])
        with self.assertRaises(ValueError) as caught:
            parse_skeleton(json.dumps(layout), 'm')
        self.assertEqual(caught.exception.path, 'rig.unit')
        with self.assertRaises(ValueError) as caught:
            parse_skeleton(json.dumps(dict(layout, unit='inch')))
        self.assertEqual(caught.exception.path, 'rig.skeleton')
        info = {}
        parse_skeleton(json.dumps(BONES), None, info)
        self.assertEqual(info['unit'], 'm')
        self.assertNotIn('unit', validate_assembly(self.args())['rig'])

    def test_job_refuses_a_unit_conflict_before_counting_a_job(self):
        from file_io import IMPORT_DIR_ENV
        from production_adapter import ProductionServer
        skeleton = json.dumps({'unit': 'cm', 'bones': BONES}).encode()
        write(os.path.join(self.imports, 'units.json'), skeleton)
        write(os.path.join(self.imports, 'part.bgeo.sc'), self.data)
        rig = {'unit': 'm', 'skeleton': {'file': 'units.json', 'sha256': hashlib.sha256(skeleton).hexdigest()}}
        source = {'file': 'part.bgeo.sc', 'sha256': self.sha}
        calls = []
        server = ProductionServer(lambda *a, **k: calls.append(a) or {})
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        with mock.patch.dict(os.environ, {IMPORT_DIR_ENV: self.imports}):
            for ident, tool in ((2, 'assembly_estimate'), (3, 'assembly_job')):
                with self.subTest(tool=tool):
                    reply = server.handle({'jsonrpc': '2.0', 'id': ident, 'method': 'tools/call',
                                           'params': {'name': tool, 'arguments': self.args(rig=rig, source=source)}})
                    self.assertEqual(reply['error']['data']['path'], 'rig.unit')
                    self.assertIn('"unit": "cm"', reply['error']['message'])
        self.assertEqual((calls, server.jobs), ([], 0))

    def test_roll_from_a_basis(self):
        # A chain whose bones point along +X with rolls of 0, 25, 50 and 75 degrees about that axis.
        for degrees in (0, 25, 50, 75):
            a = math.radians(degrees)
            along, side = [1., 0., 0.], [0., math.cos(a), math.sin(a)]
            up = [along[1] * side[2] - along[2] * side[1], along[2] * side[0] - along[0] * side[2],
                  along[0] * side[1] - along[1] * side[0]]
            for label, basis in (('y along the bone (rows)', [side, along, up]),
                                 ('-z along the bone (rows)', [side, up, [-x for x in along]])):
                with self.subTest(degrees=degrees, layout=label):
                    axes, how = bone_axes([0, 0, 0], [2, 0, 0], basis)
                    if degrees == 0 and label.startswith('-z'):
                        # Read as columns this basis has X along the bone with another roll: not used.
                        self.assertEqual((axes, how), (None, 'rows and columns give different rolls'))
                        continue
                    self.assertIn(how, ('rows', 'rows or columns'))
                    for got, want in zip(axes[0], side):
                        self.assertAlmostEqual(got, want)
                    for got, want in zip(axes[2], [-1, 0, 0]):
                        self.assertAlmostEqual(got, want)
            columns = [[side[i], along[i], up[i]] for i in range(3)]
            axes, how = bone_axes([0, 0, 0], [2, 0, 0], columns)
            self.assertIsNotNone(axes)
            self.assertAlmostEqual(axes[0][1], side[1])
        self.assertEqual(bone_axes([0, 0, 0], [0, 1, 0], None), (None, 'no basis'))
        self.assertEqual(bone_axes([0, 0, 0], [0, 1, 0], [[2, 0, 0], [0, 1, 0], [0, 0, 1]])[1], 'basis is not a rotation')
        tilted = [[1, 0, 0], [0, math.cos(.5), math.sin(.5)], [0, -math.sin(.5), math.cos(.5)]]
        self.assertEqual(bone_axes([0, 0, 0], [0, 1, 0], tilted)[1], 'no basis axis follows the bone')
        quarter = [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]
        self.assertEqual(bone_axes([0, 0, 0], [0, 0, -1], quarter)[1], 'rows and columns give different rolls')

    def test_weight_pairs_hash_ignores_padding_and_order(self):
        class Weights(object):
            def __init__(self, size, flat):
                self.width, self.flat = size, flat

            def size(self):
                return self.width

            def findPointAttrib(self, name):
                return self

            def pointFloatAttribValues(self, name):
                return self.flat

        wide = Weights(6, [3, .25, 1, .75, -1, -1, 0, 1, -1, -1, -1, -1])
        packed = Weights(4, [1, .75, 3, .25, 0, 1, -1, -1])
        a, b = weights(wide, 4)[1], weights(packed, 4)[1]
        self.assertNotEqual(a['sha256'], b['sha256'])
        self.assertEqual(a['pairs_sha256'], b['pairs_sha256'])
        moved = Weights(4, [1, .5, 3, .5, 0, 1, -1, -1])
        self.assertNotEqual(weights(moved, 4)[1]['pairs_sha256'], a['pairs_sha256'])

    def test_basis_is_used_for_all_bones_or_none(self):
        along_x = [[0, 1, 0], [1, 0, 0], [0, 0, 1]]
        chain = [{'id': 'A', 'head': [0, 0, 0], 'tail': [1, 0, 0], 'basis': along_x},
                 {'id': 'B', 'head': [1, 0, 0], 'tail': [2, 0, 0], 'basis': along_x},
                 {'id': 'C', 'head': [2, 0, 0], 'tail': [3, 0, 0]}]
        rolls, summary = skeleton_rolls(chain)
        self.assertEqual(sorted(rolls), ['A', 'B'])
        self.assertEqual((summary['basis_used'], summary['basis_bones']), (True, 2))
        # One basis that follows another convention (no axis along its bone): no bone takes a roll.
        turned = [[math.cos(.5), math.sin(.5), 0], [-math.sin(.5), math.cos(.5), 0], [0, 0, 1]]
        odd = chain[:1] + [dict(chain[1], basis=turned)] + chain[2:]
        rolls, summary = skeleton_rolls(odd)
        self.assertEqual(rolls, {})
        self.assertFalse(summary['basis_used'])
        self.assertIn('1 of 2 bones', summary['basis_reason'])
        self.assertEqual(summary['basis_ignored_examples'], {'B': 'no basis axis follows the bone'})
        rolls, summary = skeleton_rolls([dict(b, basis=None) for b in chain])
        self.assertEqual((rolls, summary['basis_reason']), ({}, 'no bone has a basis'))

    def test_calibration_region_order(self):
        paths = ['Hips/cregion 0', 'Spine/cregion', 'spine_001/cregion 0']
        self.assertEqual(region_names(paths), ['Hips', 'Spine', 'spine_001'])
        self.assertEqual(calibration_orders(['A', 'B', 'C']), [['C', 'B', 'A'], ['A', 'B', 'C']])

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
