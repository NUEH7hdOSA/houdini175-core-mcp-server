"""A point identity includes its directed polygon uses, even when positions coincide."""
import unittest

from obj_shape import compare_with_mapping


class CoincidentPoints(unittest.TestCase):
    points = ((0., 0., 0.), (0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., -1., 0.))
    faces = ((0, 2, 3), (1, 4, 2))

    def test_reassigned_coincident_numbers_preserve_corner_identity(self):
        returned = ((1, 2, 3), (0, 4, 2))
        result, point_map = compare_with_mapping((self.points, self.faces), (self.points, returned))
        self.assertEqual(list(point_map), [1, 0, 2, 3, 4])
        self.assertEqual(result['point_mapping'], 'directed_neighbourhoods')
        self.assertEqual(result['max_position_error'], 0.)

    def test_reusing_one_of_two_coincident_points_is_a_topology_change(self):
        with self.assertRaises(ValueError):
            compare_with_mapping((self.points, self.faces), (self.points, ((0, 2, 3), (0, 4, 2))))

    def test_coincident_case_with_reversed_face_is_rejected(self):
        with self.assertRaises(ValueError):
            compare_with_mapping((self.points, self.faces), (self.points, ((1, 2, 3), (0, 2, 4))))


class WrittenNormalReadback(unittest.TestCase):
    def measure(self, face, normal=b'0 0 1'):
        import hashlib
        import os
        import tempfile
        from native_readback import TOLERANCE, required_normal_status
        from written_obj import measure_written_layers

        points = ((0., 0., 0.), (1., 0., 0.), (0., 1., 0.))
        shape = (points, ((0, 1, 2),))
        normals = ('vertex', [[(0., 0., 1.)] * 3])
        raw = b'v 0 0 0\nv 1 0 0\nv 0 1 0\nvn ' + normal + b'\nf ' + face + b'\n'
        fingerprint = {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        fd, path = tempfile.mkstemp(suffix='.obj')
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
            layers = measure_written_layers(path, fingerprint, shape, None, normals)
        finally:
            os.remove(path)
        returned = {'source_owner': 'vertex', 'returned_owner': 'vertex', 'status': 'match',
                    'component_tolerance': TOLERANCE, 'corners_compared': 3,
                    'corners_outside_tolerance': 0, 'max_component_error': 0.}
        report = {'obj_geometry': {'corners': 3}, 'files': {'geometry.obj': fingerprint},
                  'obj_normals': returned, 'written_obj_normals': layers['normals']}
        return required_normal_status(report)

    def test_missing_file_references_even_if_returned_normals_match(self):
        self.assertEqual(self.measure(b'3 2 1'), 'written_missing')
        self.assertEqual(self.measure(b'3//1 2 1//1'), 'written_partial')

    def test_changed_values_even_if_returned_normals_match(self):
        self.assertEqual(self.measure(b'3//1 2//1 1//1', b'0 0 -1'), 'written_changed')

    def test_requested_normals_without_uv(self):
        self.assertEqual(self.measure(b'3//1 2//1 1//1'), 'match')


class ReturnedShapeReplayTests(unittest.TestCase):
    def test_missing_record_does_not_imply_the_native_call_returned(self):
        from unittest.mock import patch
        from written_obj import replay_returned_mesh

        with patch('written_obj.os.lstat', side_effect=FileNotFoundError):
            self.assertEqual(replay_returned_mesh('test-job', 10), {'status': 'unavailable'})

    def test_large_shape_exemption_checks_the_saved_obj(self):
        from unittest.mock import patch
        from written_obj import MAX_REPLAY_CORNERS, require_returned_replay

        count = MAX_REPLAY_CORNERS // 4 + 1
        shape = dict(points=4, polygons=count, corners=count*4)
        vertices = b'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\n'
        payload = vertices + b'f 1 2 3 4\n' * count
        with patch('written_obj.read_private', return_value=payload):
            result = {'status': 'unavailable'}
            require_returned_replay('test-job', {'obj_geometry': shape}, result)
            self.assertEqual(result, {'status': 'outside_replay_limit', 'corners': count*4})
            with self.assertRaises(ValueError):
                require_returned_replay('test-job', {'obj_geometry': dict(shape, corners=count*4+1)},
                                        {'status': 'unavailable'})

    def test_missing_small_shape_cannot_claim_independent_verification(self):
        from written_obj import require_returned_replay

        with self.assertRaises(ValueError):
            require_returned_replay('unused', {'obj_geometry': {'corners': 24}}, {'status': 'unavailable'})


class SavedMeshReplay(unittest.TestCase):
    def measure(self, raw, reported_override=None):
        from hashlib import sha256
        from unittest.mock import patch
        from written_obj import verify_saved_mesh

        source = (((0., 0., 0.), (1., 0., 0.), (0., 1., 0.)), ((0, 1, 2),))
        fingerprint = {'bytes': len(raw), 'sha256': sha256(raw).hexdigest()}
        measured, _ = compare_with_mapping(source, source)
        measured.update(sha256=fingerprint['sha256'])
        measured.update(reported_override or {})
        report = {'files': {'geometry.obj': fingerprint}, 'written_obj_geometry': measured}
        with patch('written_obj.read_private', return_value=raw), patch('written_obj.read_source', return_value=source):
            return verify_saved_mesh('synthetic-job', 42, report)

    prefix = b'v 0 0 0\nv 1 0 0\nv 0 1 0\n'

    def test_cyclic_face_start_preserves_saved_winding(self):
        self.assertTrue(self.measure(self.prefix + b'f 2 1 3\n')['verified'])

    def test_inverted_saved_face_fails_even_if_counts_match(self):
        with self.assertRaisesRegex(ValueError, 'Saved OBJ geometry'):
            self.measure(self.prefix + b'f 1 2 3\n')

    def test_measured_rounding_must_agree_with_report(self):
        raw = self.prefix.replace(b'v 0 0 0', b'v 0.0000001 0 0') + b'f 3 2 1\n'
        with self.assertRaisesRegex(ValueError, 'worker measurement'):
            self.measure(raw)
        self.assertEqual(self.measure(raw, {'max_position_error': 1e-7})['max_position_error'], 1e-7)


class SavedLayerReplay(unittest.TestCase):
    shape = (((0., 0., 0.), (1., 0., 0.), (0., 1., 0.)), ((0, 1, 2),))
    rings = [(0, 0, 0)]

    def replay(self, layer, reference, coords, rings, report):
        from written_obj import verify_saved_layers
        key = 'uv' if layer == 'uv' else 'normals'
        bundle = {'uv': {'written_obj': report}, 'written_obj_normals': report}
        return verify_saved_layers(self.shape, self.shape, {key: reference},
                                   {key: (coords, rings)}, (0, 1, 2), bundle, (key,))[key]

    def test_explicit_w_change_with_complete_references(self):
        reference = [[[.5, 0., .25]] * 3]
        with self.assertRaisesRegex(ValueError, 'w_changed'):
            self.replay('uv', reference, [(.5, 0., -.25)], self.rings, {})

    def test_different_normals_with_complete_references(self):
        reference = {'owner': 'vertex', 'values': [[[0., 0., 1.]] * 3]}
        with self.assertRaisesRegex(ValueError, 'normals: changed'):
            self.replay('normals', reference, [(1., 0., 0.)], self.rings, {})

    def test_source_limit_proves_only_reference_coverage(self):
        report = {'referenced_corners': 3, 'explicit_w_pairs': 3}
        result = self.replay('uv', 'size_limit', [(0., 0., 1.)], self.rings, report)
        self.assertEqual(result['status'], 'coverage_only_source_limit')
        self.assertEqual(result['referenced_corners'], 3)
        for rings in ([(0, None, 0)], [(None, None, None)]):
            with self.assertRaisesRegex(ValueError, 'incomplete face references'):
                self.replay('uv', 'size_limit', [(0., 0., 1.)], rings, report)
        with self.assertRaisesRegex(ValueError, 'W references'):
            self.replay('uv', 'size_limit', [(0., 0.)], self.rings, report)

    def test_missing_reference_is_not_a_size_limit(self):
        with self.assertRaisesRegex(ValueError, 'unverified'):
            self.replay('normals', None, [(0., 0., 1.)], self.rings, {})


class StandardObjReturnReceipt(unittest.TestCase):
    def setUp(self):
        import hashlib
        import os
        import tempfile
        from pathlib import Path
        from order_trace import record_obj_return

        import uuid
        self.job = Path(tempfile.gettempdir()) / ('return-check-' + uuid.uuid4().hex)
        self.job.mkdir()
        self.addCleanup(self.job.rmdir)
        (self.job / 'artifacts').mkdir()
        self.addCleanup((self.job / 'artifacts').rmdir)
        self.obj = self.job / 'artifacts' / 'geometry.obj'
        self.addCleanup(self.obj.unlink, missing_ok=True)
        self.addCleanup((self.job / 'obj-load-return.json').unlink, missing_ok=True)
        self.obj.write_bytes(b'fixed local OBJ')
        self.before = {'bytes': self.obj.stat().st_size, 'sha256': hashlib.sha256(self.obj.read_bytes()).hexdigest()}
        self.pid = os.getpid()
        self.capture = lambda: record_obj_return(str(self.job), self.before)

    def read(self, pid=None):
        from written_obj import retained_load_return
        return retained_load_return(str(self.job), self.pid if pid is None else pid, self.before)

    def test_missing_or_non_matching_files_do_not_prove_return(self):
        self.assertEqual(self.read()['status'], 'unavailable')
        self.capture()
        self.assertEqual(self.read()['status'], 'recorded')
        self.assertEqual(self.read(self.pid + 1)['status'], 'invalid_record')
        self.obj.write_bytes(b'another local OBJ')
        self.assertEqual(self.read()['status'], 'identity_unverified')

    def test_earlier_receipt_is_never_replaced(self):
        marker = self.job / 'obj-load-return.json'
        marker.write_bytes(b'occupied')
        with self.assertRaises(FileExistsError):
            self.capture()
        self.assertEqual(marker.read_bytes(), b'occupied')
        self.assertEqual(self.read()['status'], 'invalid_record')
