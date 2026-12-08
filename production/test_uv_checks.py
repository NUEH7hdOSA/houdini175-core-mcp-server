import unittest
from uv_checks import statistics,compare_corners
class Tests(unittest.TestCase):
 def test_area_and_bounds(self):
  uv=[[[0.,0.,0.],[1.,0.,0.],[1.,1.,0.],[0.,1.,0.]]];s=statistics(uv);self.assertEqual(s['degenerate_primitives'],0);self.assertEqual(s['signed_area_range'],[1.,1.]);self.assertEqual(s['range'],[[0.,1.],[0.,1.]])
  uv.append([[0.,0.,0.]]*3);self.assertEqual(statistics(uv)['degenerate_primitives'],1)
 def test_nonfinite_refused(self):
  with self.assertRaises(ValueError):statistics([[[float('nan'),0.,0.]]*3])
 def test_roundtrip_nonfinite_and_truncated_coordinates_rejected(self):
  import copy
  left=[[[[0.,0.,0.],[0.,0.,0.]],[[1.,0.,0.],[1.,0.,0.]]]]
  for coordinate in ([float('nan'),0.,0.],[float('inf'),0.,0.],[0.,0.],[]):
   right=copy.deepcopy(left);right[0][0][0]=coordinate
   with self.assertRaises(ValueError):compare_corners(left,right)
  for coordinate in ([float('nan'),0.,0.],[0.,float('inf'),0.],[0.],[]):
   right=copy.deepcopy(left);right[0][0][1]=coordinate
   with self.assertRaises(ValueError):compare_corners(left,right)
 def test_roundtrip_matching_and_refusal(self):
  left=[[[[0.,0.,0.],[0.,0.,0.]],[[1.,0.,0.],[1.,0.,0.]]]]
  self.assertEqual(compare_corners(left,left)['max_uv_error'],0.)
  right=[[[[0.,0.,0.],[.1,0.,0.]],[[1.,0.,0.],[1.,0.,0.]]]]
  with self.assertRaises(ValueError):compare_corners(left,right)


class WrittenUVTests(unittest.TestCase):
    def test_saved_uv_references_are_checked_per_corner(self):
        from copy import deepcopy
        from written_obj import compare_file_uv, parse_attributes

        # Two positions deliberately use the same vt. The third reference remains distinct.
        lines = b'v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0.2 0.3\nvt 0.5 0.6 0.25\n'
        ref, coords, _ = parse_attributes(lines + b'f 3/2 2/1 1/1\n', True, False)
        self.assertEqual(ref[1], ((0, 1, 2),))
        snapshot = [[(ref[0][i], coords[0][t]) for i, t in zip(ref[1][0], coords[1][0])]]
        tests = ((b'f -1/-1 -2/-2 -3/-2\n', 'matched'), (b'f 3/2 2 1/1\n', 'partial'),
                 (b'f 3 2 1\n', 'missing'), (b'f 3/1 2/2 1/1\n', 'uv_changed'))
        for face, status in tests:
            with self.subTest(face=face):
                shape, layer, _ = parse_attributes(lines + face, True, False)
                self.assertEqual(compare_file_uv(snapshot, ref[1], shape, layer, [0, 1, 2])['status'], status)
        missing = deepcopy(coords)
        missing[0][1] = missing[0][1][:2]
        self.assertEqual(compare_file_uv(snapshot, ref[1], ref, missing, [0, 1, 2])['status'], 'w_missing')

    def test_success_checks_are_not_limited_by_diagnostic_capture(self):
        from written_obj import parse_attributes
        raw = b'v 0 0 0\nv 1 0 0\nv 0 1 0\nvt 0 0\nf 3/1 2/1 1/1\n'
        self.assertIsNone(parse_attributes(raw, True, False, layer_limit=2)[1])
        shape, uv, _ = parse_attributes(raw, True, False, layer_limit=None)
        self.assertEqual(uv[1], [(0, 0, 0)])

    def test_parent_requires_both_measurements_and_the_saved_obj_hash(self):
        from copy import deepcopy
        from native_readback import required_uv_status
        digest = '1' * 64
        base = dict(max_position_error=0., max_uv_error=0., max_w_error=0., explicit_w_pairs=0, corners=3)
        checked = {'obj_geometry': {'corners': 3}, 'files': {'geometry.obj': {'sha256': digest}},
                   'uv': {'corner_count': 3, 'hip_bgeo_topology_positions_uv_equal': True,
                          'obj_roundtrip': dict(base, matched_by='directed_point_rings'),
                          'written_obj': dict(base, status='matched', referenced_corners=3, sha256=digest)}}
        self.assertEqual(required_uv_status(checked), 'match')
        for side, key, value, expected in (
            ('obj_roundtrip', 'corners', True, 'returned_unverified'),
            ('obj_roundtrip', 'max_w_error', float('nan'), 'returned_unverified'),
            ('written_obj', 'max_uv_error', 1e-4, 'written_unverified'),
            ('written_obj', 'explicit_w_pairs', -1, 'written_unverified'),
            ('written_obj', 'sha256', '2' * 64, 'written_unverified'),
            ('written_obj', 'referenced_corners', 2, 'written_unverified'),
        ):
            data = deepcopy(checked)
            data['uv'][side][key] = value
            self.assertEqual(required_uv_status(data), expected)
        for section, expected in [('written_obj', 'written_unverified'), ('obj_roundtrip', 'returned_unverified')]:
            data = deepcopy(checked)
            data['uv'].pop(section)
            self.assertEqual(required_uv_status(data), expected)

if __name__=='__main__':unittest.main()
