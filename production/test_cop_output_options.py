"""Optional COP texture output options: per-output color space and opaque alpha (no Houdini)."""
import os
import shutil
import struct
import tempfile
import unittest
import zlib

import cop_build
from cop_spec import output_format, textures_schema, validate_textures
from production_adapter import input_schema


def graph(**extra):
    return dict({'nodes': [{'id': 'base', 'type': 'cop_color', 'params': {}}, {'id': 'data', 'type': 'cop_noise', 'params': {}}],
                 'connections': [], 'outputs': ['base', 'data']}, **extra)


def as_stored(values):
    """The 32-bit floats a COP plane holds."""
    return list(struct.unpack('%df' % len(values), struct.pack('%df' % len(values), *values)))


class FakeCop(object):
    def __init__(self, size, color, alpha=None):
        self.size, self.color, self.alpha = size, color, alpha

    def cook(self, force=True):
        pass

    def xRes(self):
        return self.size

    def yRes(self):
        return self.size

    def allPixels(self, plane):
        return self.color if plane == 'C' else self.alpha

    def allPixelsAsString(self, plane):
        values = self.allPixels(plane)
        return struct.pack('%df' % len(values), *values)

    def planes(self):
        return ['C', 'A'] if self.alpha is not None else ['C']


def png_chunks(path):
    with open(path, 'rb') as handle:
        data = handle.read()
    names, pixels, at = [], b'', 8
    while at < len(data):
        length = struct.unpack_from('>I', data, at)[0]
        name = data[at + 4:at + 8]
        body = data[at + 8:at + 8 + length]
        names.append(name)
        if name == b'IDAT':
            pixels += body
        at += 12 + length
    raw = zlib.decompress(pixels)
    size = struct.unpack_from('>I', data, 16)[0]
    rows = [raw[y * (1 + size * 4) + 1:(y + 1) * (1 + size * 4)] for y in range(size)]
    return names, b''.join(reversed(rows))  # back to COP bottom-up order


COLOR = as_stored([.5, .25, .9, .02, 1.2, -.3, .5, .25, .9, .02, 1.2, -.3])
ALPHA = as_stored([.5, .6, .7, .8])


def srgb8(c):
    c = min(max(c, 0.), 1.)
    return cop_build._srgb_lut()[int(c * cop_build.LUT_SIZE)]


class OutputOptionValidationTests(unittest.TestCase):
    def test_accepted_and_kept(self):
        checked = validate_textures(graph(output_options={'data': {'color_space': 'linear', 'opaque': True}, 'base': {}}))
        self.assertEqual(checked['output_options'], {'data': {'color_space': 'linear', 'opaque': True}, 'base': {}})
        self.assertEqual(output_format(checked, 'data'), ('linear', True))
        self.assertEqual(output_format(checked, 'base'), ('srgb', False))

    def test_absent_keeps_defaults(self):
        checked = validate_textures(graph())
        self.assertNotIn('output_options', checked)
        self.assertEqual(output_format(checked, 'base'), ('srgb', False))
        self.assertEqual(output_format(validate_textures(graph(output_options={'base': {'color_space': 'srgb'}})), 'data'),
                         ('srgb', False))

    def test_refused(self):
        for options in ({'other': {'opaque': True}}, {'nodes': {}}, {1: {}},
                        {'data': {'colour_space': 'linear'}}, {'data': 'linear'}, {'data': {'color_space': 'Linear'}},
                        {'data': {'color_space': 'gamma'}}, {'data': {'color_space': 1}}, {'data': {'opaque': 1}},
                        {'data': {'opaque': 'yes'}}, [], 'linear'):
            with self.subTest(options=options), self.assertRaises(ValueError):
                validate_textures(graph(output_options=options))

    def test_schema(self):
        schema = input_schema()['properties']['textures']
        self.assertIn('output_options', schema['properties'])
        self.assertEqual(schema['properties'], textures_schema()['properties'])
        item = schema['properties']['output_options']['additionalProperties']
        self.assertEqual(item['properties']['color_space']['enum'], ['srgb', 'linear'])
        self.assertFalse(item['additionalProperties'])


class OutputPixelTests(unittest.TestCase):
    def setUp(self):
        self.node = FakeCop(2, COLOR, ALPHA)
        self.folder = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.folder)

    def test_default_is_srgb_with_chunk(self):
        rgba = list(cop_build._pixels(self.node, 2))
        self.assertEqual(rgba, list(cop_build._pixels(self.node, 2, 'srgb', False)))
        want = []
        for i in range(4):
            want.extend(srgb8(c) for c in COLOR[3 * i:3 * i + 3])
            want.append(int(round(255 * ALPHA[i])))
        self.assertEqual(rgba, want)

    def test_linear_is_not_encoded(self):
        rgba = list(cop_build._pixels(self.node, 2, 'linear', False))
        want = []
        for i in range(4):
            want.extend(int(round(255 * min(max(c, 0.), 1.))) for c in COLOR[3 * i:3 * i + 3])
            want.append(int(round(255 * ALPHA[i])))
        self.assertEqual(rgba, want)
        self.assertEqual(rgba[:3], [128, 64, 229])
        self.assertEqual(rgba[4:7], [5, 255, 0])

    def test_opaque_sets_alpha_255(self):
        for space in ('srgb', 'linear'):
            rgba = list(cop_build._pixels(self.node, 2, space, True))
            self.assertEqual(rgba[3::4], [255] * 4)
            plain = cop_build._pixels(self.node, 2, space, False)
            self.assertEqual(rgba[0::4], list(plain[0::4]))
        self.assertEqual(list(cop_build._pixels(FakeCop(2, COLOR), 2, 'srgb', True))[3::4], [255] * 4)

    def test_written_png_chunks_and_pixels(self):
        from material_pack import write_png
        for name, space, opaque, chunk in (('a', 'srgb', False, True), ('b', 'linear', False, False), ('c', 'linear', True, False)):
            rgba = list(cop_build._pixels(self.node, 2, space, opaque))
            path = os.path.join(self.folder, name + '.png')
            write_png(path, rgba, 2, space != 'linear')
            names, pixels = png_chunks(path)
            self.assertEqual(b'sRGB' in names, chunk, name)
            self.assertEqual(list(bytearray(pixels)), rgba, name)
            if opaque:
                self.assertEqual(list(bytearray(pixels))[3::4], [255] * 4)


if __name__ == '__main__':
    unittest.main()
