import hashlib
import os
import shutil
import struct
import tempfile
import unittest

from exr_read import read_exr, read_header
from native_readback import verified_aovs
from render_spec import AOVS, render_controls, render_schema, validate_render


def attribute(name, kind, data):
    return name.encode() + b'\x00' + kind.encode() + b'\x00' + struct.pack('<i', len(data)) + data


def exr(channels, display, window, value=0.5, pixel_type=2, compression=0):
    """A single-part scanline EXR with every pixel of every channel set to value."""
    x0, y0, x1, y1 = window
    chlist = b''.join(c.encode() + b'\x00' + struct.pack('<iB3xii', pixel_type, 0, 1, 1) for c in sorted(channels)) + b'\x00'
    header = b'\x76\x2f\x31\x01' + struct.pack('<I', 2)
    header += attribute('channels', 'chlist', chlist)
    header += attribute('compression', 'compression', bytes(bytearray([compression])))
    header += attribute('dataWindow', 'box2i', struct.pack('<iiii', *window))
    header += attribute('displayWindow', 'box2i', struct.pack('<iiii', 0, 0, display[0] - 1, display[1] - 1))
    header += b'\x00'
    width, height = x1 - x0 + 1, y1 - y0 + 1
    pixel = struct.pack('<f', value) if pixel_type == 2 else struct.pack('<H', 0x3c00)
    line = pixel * width * len(channels)
    start = len(header) + 8 * height
    table, lines = [], b''
    for y in range(y0, y1 + 1):
        table.append(start + len(lines))
        lines += struct.pack('<ii', y, len(line)) + line
    return header + struct.pack('<%dQ' % height, *table) + lines


class AovRequestTests(unittest.TestCase):
    def test_none_by_default(self):
        render = validate_render({})
        self.assertEqual(render['aovs'], [])
        self.assertNotIn('vm_numaux', [name for _, name, _, _ in render_controls(render)])

    def test_planes_are_written_to_their_own_float_exr(self):
        controls = dict((name, value) for key, name, _, value in render_controls(validate_render({'aovs': ['normal', 'depth']}))
                        if key == 'render')
        self.assertEqual(controls['vm_numaux'], 2)
        self.assertEqual(controls['vm_image_exr_compression'], 'none')
        self.assertEqual((controls['vm_variable_plane1'], controls['vm_vextype_plane1']), ('N', 'vector'))
        self.assertEqual((controls['vm_variable_plane2'], controls['vm_pfilter_plane2']), ('Pz', 'minmax min'))
        self.assertEqual(controls['vm_filename_plane2'], '$HIP/aov/depth.exr')
        self.assertEqual(controls['vm_quantize_plane1'], 'float')
        self.assertEqual(controls['vm_usefile_plane1'], 1)

    def test_refusals(self):
        for value in ({'aovs': 'depth'}, {'aovs': ['depth', 'depth']}, {'aovs': ['beauty']}, {'aovs': [1]},
                      {'aovs': [['depth']]}, {'aovs': ['depth'], 'engine': 'opengl'}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_render(value)

    def test_schema_lists_names(self):
        self.assertEqual(render_schema()['properties']['aovs']['items']['enum'], sorted(AOVS))


class ExrReaderTests(unittest.TestCase):
    def test_reads_cropped_float_and_half_planes(self):
        info = read_exr(exr(['N.x', 'N.y', 'N.z'], (8, 6), (2, 1, 5, 3), value=-0.25))
        self.assertEqual((info['width'], info['height'], info['data_window']), (8, 6, [2, 1, 5, 3]))
        self.assertEqual(info['channels'], ['N.x', 'N.y', 'N.z'])
        self.assertEqual(info['stats']['N.y'], {'min': -0.25, 'max': -0.25, 'non_finite': 0})
        self.assertEqual(read_exr(exr(['Z'], (4, 4), (0, 0, 3, 3), pixel_type=1))['stats']['Z']['max'], 1.0)

    def test_counts_non_finite(self):
        info = read_exr(exr(['Z'], (2, 2), (0, 0, 1, 1), value=float('inf')))
        self.assertEqual(info['stats']['Z'], {'min': None, 'max': None, 'non_finite': 4})

    def test_refusals(self):
        for blob in (b'not an exr', exr(['Z'], (4, 4), (0, 0, 3, 3), compression=3),
                     exr(['Z'], (4, 4), (0, 0, 5, 3))):
            with self.subTest(blob=blob[:12]), self.assertRaises(ValueError):
                read_exr(blob)
        self.assertEqual(read_header(exr(['Z'], (4, 4), (0, 0, 3, 3)))['compression'], 0)


class VerifiedAovTests(unittest.TestCase):
    def setUp(self):
        self.job = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.job)
        os.makedirs(os.path.join(self.job, 'artifacts', 'aov'))
        self.render = {'aovs': ['depth', 'normal'], 'resolution': [8, 6]}
        self.files = {'depth': exr(['Z'], (8, 6), (1, 1, 4, 4), 2.0), 'normal': exr(['N.x', 'N.y', 'N.z'], (8, 6), (1, 1, 4, 4))}
        for name, blob in self.files.items():
            with open(os.path.join(self.job, 'artifacts', 'aov', name + '.exr'), 'wb') as out:
                out.write(blob)
        self.claimed = [{'aov': n, 'file': 'aov/%s.exr' % n, 'sha256': hashlib.sha256(self.files[n]).hexdigest()}
                        for n in self.render['aovs']]

    def test_accepts_matching_files(self):
        result = verified_aovs(self.job, self.render, self.claimed)
        self.assertEqual(result[0]['stats']['Z']['max'], 2.0)
        self.assertEqual(result[1]['data_window'], [1, 1, 4, 4])

    def test_refuses_mismatch(self):
        wrong_hash = [dict(self.claimed[0], sha256='0' * 64), self.claimed[1]]
        for render, claimed in ((self.render, wrong_hash), (self.render, self.claimed[::-1]), (self.render, None),
                                ({'aovs': ['depth', 'normal'], 'resolution': [8, 8]}, self.claimed),
                                ({'aovs': ['depth'], 'resolution': [8, 6]}, self.claimed[:1])):
            with self.subTest(render=render), self.assertRaises(ValueError):
                verified_aovs(self.job, render, claimed)


if __name__ == '__main__':
    unittest.main()
