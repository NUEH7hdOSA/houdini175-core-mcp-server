"""measurement_report on synthetic silhouettes and made-up measurements."""
import json
import os
import shutil
import struct
import tempfile
import unittest
import zlib

from compare_skinned import CompareRefused
from contact_sheet import encode_rgba
from measurement_report import run
from test_compare_skinned import write


def picture(width, height, inside, front=(200, 100, 50, 255), back=(0, 0, 0, 0)):
    return encode_rgba(width, height, [bytearray(b''.join(bytes(front if inside(x, y) else back) for x in range(width))) for y in range(height)])


def square(left, top, side=4):
    return lambda x, y: left <= x < left + side and top <= y < top + side


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.a = dict(write(self.folder, 'a.png', picture(12, 10, square(2, 3))), name='a')
        self.b = dict(write(self.folder, 'b.png', picture(12, 10, square(3, 3))), name='b')

    def report(self, **args):
        return run(args, self.folder, self.folder)

    def pair(self, files=None, **extra):
        return self.report(files=files or [self.a, self.b], images=[dict({'name': 'shape', 'base': 'a', 'target': 'b'}, **extra)])

    def refused(self, path, **args):
        with self.assertRaises(CompareRefused) as caught:
            self.report(**args)
        self.assertEqual(caught.exception.path, path, str(caught.exception))

    def test_shifted_square(self):
        entry, = self.pair()['images']
        self.assertEqual((entry['different_pixels'], entry['pixels'], entry['largest_difference']), (8, 120, {'steps': 255, 'pixel': [2, 3]}))
        shape = entry['silhouette']
        self.assertEqual((shape['in_both'], shape['only_in_base'], shape['only_in_target'], shape['overlap']), (12, 4, 4, .6))
        self.assertEqual((shape['base'], shape['first_difference']), ({'pixels': 16, 'box': [2, 3, 5, 6], 'centroid': [3.5, 4.5]}, [2, 3]))
        self.assertEqual((shape['box_shift'], shape['centroid_shift']), ([1, 0, 1, 0], [1., 0.]))
        self.assertIsNone(entry['within_limits'])

    def test_limits_and_region(self):
        self.assertEqual(self.pair(min_overlap=.6, max_different_share=.07)['outside_limits'], [])
        failed = self.pair(min_overlap=.61)
        self.assertEqual((failed['within_limits'], failed['outside_limits']), (False, ['shape']))
        inner = self.pair(region=[3, 3, 3, 4], min_overlap=1)
        self.assertEqual((inner['images'][0]['different_pixels'], inner['within_limits']), (0, True))
        self.assertEqual(inner['images'][0]['silhouette']['base']['box'], [3, 3, 5, 6])

    def test_other_masks_agree_with_alpha(self):
        files = [dict(write(self.folder, n + '.png', picture(12, 10, square(x, 3), (240, 240, 240, 255), (10, 20, 30, 255))), name=n)
                 for n, x in (('a', 2), ('b', 3))]
        for mask in ({'by': 'brightness'}, {'by': 'background', 'color': [12, 18, 30]}):
            with self.subTest(mask=mask):
                self.assertEqual(self.pair(files, mask=mask)['images'][0]['silhouette']['overlap'], .6)
        dark = self.pair(files, mask={'by': 'brightness', 'dark': True})['images'][0]['silhouette']
        self.assertEqual((dark['base']['pixels'], dark['in_both']), (104, 100))

    def test_ring_centroid_and_empty_silhouette(self):
        ring = lambda x, y: square(2, 2, 5)(x, y) and not square(3, 3, 3)(x, y)
        a = dict(write(self.folder, 'a.png', picture(12, 10, ring)), name='a')
        empty = dict(write(self.folder, 'b.png', picture(12, 10, lambda x, y: False)), name='b')
        shape = self.pair([a, empty])['images'][0]['silhouette']
        self.assertEqual((shape['base']['pixels'], shape['base']['centroid'], shape['overlap'], shape['box_shift']), (16, [4., 4.], 0., None))
        self.assertFalse(self.pair([empty, dict(empty, name='x'), dict(empty, name='a')], min_overlap=.5)['within_limits'])

    def test_grey_16_bit(self):
        def chunk(tag, data):
            return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
        def grey(value):
            return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 1, 16, 0, 0, 0, 0)) + \
                chunk(b'IDAT', zlib.compress(b'\0' + struct.pack('>HH', 0, value))) + chunk(b'IEND', b'')
        files = [dict(write(self.folder, n + '.png', grey(v)), name=n) for n, v in (('a', 0x8000), ('b', 0x9000))]
        entry, = self.pair(files, mask={'by': 'brightness'})['images']
        self.assertEqual((entry['different_pixels'], entry['largest_difference']['steps'], entry['silhouette']['overlap']), (1, 16, 1.))

    def test_measurements(self):
        report = self.report(files=[self.a], measurements=[
            {'name': 'height', 'value': 1.52, 'expected': 1.5, 'tolerance': .05, 'unit': 'm', 'about': ['a'], 'measured_by': 'engine 4.3'},
            {'name': 'mark', 'value': [10, 20], 'expected': [13, 24], 'tolerance': 4.9, 'unit': 'px'},
            {'name': 'slide', 'value': .3, 'max': .2}, {'name': 'frame time', 'value': 7}])
        height, mark, slide, plain = report['measurements']
        self.assertEqual((height['deviation'], height['within_limits'], height['about']), (.02, True, ['a']))
        self.assertEqual((mark['deviation'], mark['within_limits'], slide['within_limits'], plain['within_limits']), (5., False, False, None))
        self.assertEqual((report['outside_limits'], report['without_limits']), (['mark', 'slide'], ['frame time']))
        self.assertEqual(len(report['report_sha256']), 64)

    def test_job_files_need_a_verified_job(self):
        job = '1' * 32
        os.makedirs(os.path.join(self.folder, job, 'artifacts', 'export'))
        shutil.copy(os.path.join(self.folder, 'a.png'), os.path.join(self.folder, job, 'artifacts', 'export', 'render.png'))
        made = {'name': 'a', 'job': job, 'sha256': self.a['sha256']}
        images = [{'name': 'same', 'base': 'a', 'target': 'b'}]
        files = [made, dict(self.a, name='b')]
        self.refused('files[0].job', files=files, images=images)
        for verified in (False, True):
            with open(os.path.join(self.folder, job, 'PROCESS.json'), 'w') as handle:
                json.dump({'assembly_verified': verified}, handle)
            if not verified:
                self.refused('files[0].job', files=files, images=images)
        self.assertEqual(self.report(files=files, images=images)['images'][0]['different_pixels'], 0)
        self.refused('files[0].sha256', files=[dict(made, sha256='a' * 64)], measurements=[{'name': 'x', 'value': 1}])

    def test_refusals_name_the_field(self):
        one = [{'name': 'x', 'value': 1}]
        self.refused('')
        self.refused('files[0]', files=[{'name': 'a', 'sha256': 'a' * 64}], measurements=one)
        self.refused('files[0]', files=[{'name': 'a', 'file': '../a.png', 'sha256': 'a' * 64}], measurements=one)
        self.refused('files[0].sha256', files=[dict(self.a, sha256='a' * 64)], measurements=one)
        self.refused('files[1].name', files=[self.a, self.a], measurements=one)
        small = dict(write(self.folder, 'c.png', picture(5, 5, square(0, 0))), name='b')
        self.refused('images[0]', files=[self.a, small], images=[{'name': 's', 'base': 'a', 'target': 'b'}])
        text = dict(write(self.folder, 'd.png', b'not a picture'), name='b')
        self.refused('files[1]', files=[self.a, text], images=[{'name': 's', 'base': 'a', 'target': 'b'}])
        with open(os.path.join(self.folder, 'a.png'), 'rb') as handle:
            torn = dict(write(self.folder, 'e.png', handle.read()[:-30]), name='b')
        self.refused('files[1]', files=[self.a, torn], images=[{'name': 's', 'base': 'a', 'target': 'b'}])
        for extra, path in (({'base': 'z'}, '.base'), ({'mask': {'by': 'x'}}, '.mask.by'), ({'mask': {'by': 'background'}}, '.mask'),
                            ({'tolerance': 1.5}, '.tolerance'), ({'region': [0, 0, 99, 1]}, '.region'), ({'min_overlap': 2}, '.min_overlap')):
            with self.subTest(extra=extra):
                self.refused('images[0]' + path, files=[self.a, self.b], images=[dict({'name': 's', 'base': 'a', 'target': 'b'}, **extra)])
        for extra, path in (({'value': 'x'}, '.value'), ({'value': [1]}, '.value'), ({'expected': 1}, ''), ({'expected': [1, 2], 'tolerance': 1}, '.expected'),
                            ({'min': 2, 'max': 1}, '.min'), ({'about': ['q']}, '.about'), ({'unit': '<b>'}, '.unit'), ({'value': float('nan')}, '.value')):
            with self.subTest(extra=extra):
                self.refused('measurements[0]' + path, measurements=[dict({'name': 'x', 'value': 1}, **extra)])


if __name__ == '__main__':
    unittest.main()
