import json
import math
import os
import shutil
import tempfile
import unittest

from contact_sheet import FOLDER, SHEET, check_sheet, decode_rgba, encode_rgba, grid, make_sheet, orbit, sha256, view_name
from native_readback import verified_turntable
from render_spec import validate_render


def solid(width, height, rgba):
    return encode_rgba(width, height, [bytearray(bytes(bytearray(rgba)) * width) for _ in range(height)])


class TurntableRequestTests(unittest.TestCase):
    def test_off_by_default(self):
        render = validate_render({})
        self.assertEqual(render['turntable'], 0)
        self.assertNotIn('turntable_views', render)

    def test_views_orbit_look_at_at_camera_height_and_distance(self):
        render = validate_render({'camera': {'position': [0, 2, 5], 'look_at': [0, 1, 0]}, 'turntable': 4})
        views = render['turntable_views']
        self.assertEqual(len(views), 4)
        self.assertEqual(views[0]['position'], [0., 2., 5.])
        for view in views:
            x, y, z = view['position']
            self.assertAlmostEqual(math.hypot(x, z), 5., places=5)
            self.assertEqual(y, 2.)
        self.assertAlmostEqual(views[1]['position'][0], 5., places=5)
        self.assertAlmostEqual(views[1]['rotate'][1], 90., places=4)

    def test_refusals(self):
        for value in ({'turntable': 1}, {'turntable': 13}, {'turntable': 2.}, {'turntable': True},
                      {'turntable': 12, 'resolution': [640, 480]},
                      {'turntable': 3, 'camera': {'position': [0, 5, 0], 'look_at': [0, 0, 0]}}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_render(value)

    def test_orbit_needs_horizontal_offset(self):
        with self.assertRaises(ValueError):
            orbit({'position': [1, 3, 1], 'look_at': [1, 0, 1]}, 4)


class ContactSheetTests(unittest.TestCase):
    def test_grid(self):
        self.assertEqual([grid(n) for n in (2, 4, 6, 9, 12)], [(2, 1), (2, 2), (3, 2), (3, 3), (4, 3)])

    def test_tiles_in_reading_order_on_black(self):
        views = [solid(2, 2, (255, 0, 0, 255)), solid(2, 2, (0, 255, 0, 255)), solid(2, 2, (0, 0, 255, 128))]
        width, height, rows = decode_rgba(make_sheet(views))
        self.assertEqual((width, height), (4, 4))
        self.assertEqual(bytes(rows[0][0:4]), b'\xff\x00\x00\xff')
        self.assertEqual(bytes(rows[0][8:12]), b'\x00\xff\x00\xff')
        self.assertEqual(bytes(rows[3][0:4]), b'\x00\x00\xff\x80')
        self.assertEqual(bytes(rows[3][8:12]), b'\x00\x00\x00\xff')
        self.assertEqual(check_sheet(make_sheet(views), views)['columns'], 2)

    def test_check_refuses_changed_tile(self):
        views = [solid(2, 2, (255, 0, 0, 255)), solid(2, 2, (0, 255, 0, 255))]
        with self.assertRaises(ValueError):
            check_sheet(make_sheet(views[::-1]), views)

    def test_views_must_share_size(self):
        with self.assertRaises(ValueError):
            make_sheet([solid(2, 2, (1, 1, 1, 255)), solid(3, 2, (1, 1, 1, 255))])


class VerifiedTurntableTests(unittest.TestCase):
    def setUp(self):
        self.job = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.job)
        os.makedirs(os.path.join(self.job, 'artifacts', FOLDER))
        self.render = {'turntable': 2, 'resolution': [2, 2]}
        self.blobs = [solid(2, 2, (200, 10, 10, 255)), solid(2, 2, (10, 200, 10, 255))]
        for i, blob in enumerate(self.blobs):
            with open(os.path.join(self.job, 'artifacts', FOLDER, view_name(i)), 'wb') as out:
                out.write(blob)
        self.sheet = make_sheet(self.blobs)
        with open(os.path.join(self.job, 'artifacts', SHEET), 'wb') as out:
            out.write(self.sheet)
        self.claimed = {'views': [{'file': view_name(i), 'sha256': sha256(b)} for i, b in enumerate(self.blobs)],
                        'sheet': {'file': SHEET, 'sha256': sha256(self.sheet)}}

    def test_accepts_matching_evidence(self):
        info = verified_turntable(self.job, self.render, self.claimed)
        self.assertTrue(info['tiles_checked'])
        self.assertEqual((info['sheet']['width'], info['sheet']['height']), (4, 2))

    def test_refuses_changed_view_extra_file_or_wrong_sheet(self):
        bad_hash = json.loads(json.dumps(self.claimed))
        bad_hash['views'][1]['sha256'] = '0' * 64
        bad_sheet = json.loads(json.dumps(self.claimed))
        bad_sheet['sheet']['sha256'] = '0' * 64
        for claimed in (bad_hash, bad_sheet, None):
            with self.subTest(claimed=claimed), self.assertRaises(ValueError):
                verified_turntable(self.job, self.render, claimed)
        with open(os.path.join(self.job, 'artifacts', FOLDER, 'extra.png'), 'wb') as out:
            out.write(self.blobs[0])
        with self.assertRaises(ValueError):
            verified_turntable(self.job, self.render, self.claimed)

    def test_refuses_unrequested_turntable(self):
        with self.assertRaises(ValueError):
            verified_turntable(self.job, {'turntable': 0, 'resolution': [2, 2]}, self.claimed)


if __name__ == '__main__':
    unittest.main()
