"""PNG statistics in the textures reply: read back from the written file, outside Houdini."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from cop_spec import output_format, validate_textures
from material_pack import write_png
from native_readback import verified_textures
from render_png import read_png

SIZE = 64


class TextureStatisticsTests(unittest.TestCase):
    def setUp(self):
        self.job = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.job)
        self.folder = os.path.join(self.job, 'artifacts', 'cop')
        os.makedirs(self.folder)

    def request(self, **options):
        return {'nodes': [{'id': 'g', 'type': 'grid', 'params': {}}], 'connections': [], 'output': 'g',
                'textures': {'resolution': SIZE, 'nodes': [{'id': 'n', 'type': 'cop_noise', 'params': {}}], 'outputs': ['n'],
                             'output_options': {'n': options}}}

    def verify(self, request, rgba, chunk=None):
        color_space, _ = output_format(validate_textures(request['textures']), 'n')
        path = os.path.join(self.folder, 'n.png')
        write_png(path, rgba, SIZE, color_space == 'srgb' if chunk is None else chunk)
        with open(path, 'rb') as handle:
            data = handle.read()
        entry = {'file': 'cop/n.png', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(), 'mean': 0.}
        return verified_textures(self.job, json.dumps(request), {'textures': {'n': entry}})['n']

    def test_statistics_of_a_data_map(self):
        half = [128, 128, 255, 255] * (SIZE * SIZE // 2)
        result = self.verify(self.request(color_space='linear', opaque=True), half + [0, 128, 255, 255] * (SIZE * SIZE // 2))
        self.assertEqual((result['width'], result['height'], result['has_srgb_chunk'], result['min_alpha']), (SIZE, SIZE, False, 255))
        for got, want in zip(result['mean_rgba'], [64 / 255., 128 / 255., 1., 1.]):
            self.assertAlmostEqual(got, want, places=9)
        self.assertAlmostEqual(result['mean'], sum(result['mean_rgba'][:3]) / 3, places=9)
        json.dumps(result)

    def test_srgb_chunk_and_lowest_alpha(self):
        rgba = [10, 20, 30, 200] * (SIZE * SIZE)
        rgba[7] = 3
        result = self.verify(self.request(), rgba)
        self.assertTrue(result['has_srgb_chunk'])
        self.assertEqual(result['min_alpha'], 3)

    def test_file_that_breaks_the_requested_format_is_refused(self):
        with self.assertRaises(ValueError):
            self.verify(self.request(color_space='linear'), [1, 2, 3, 255] * (SIZE * SIZE), chunk=True)
        os.remove(os.path.join(self.folder, 'n.png'))
        with self.assertRaises(ValueError):
            self.verify(self.request(opaque=True), [1, 2, 3, 254] * (SIZE * SIZE))

    def test_plain_read_is_unchanged(self):
        path = os.path.join(self.folder, 'x.png')
        write_png(path, [1, 2, 3, 4] * 16, 4)
        with open(path, 'rb') as handle:
            self.assertEqual(set(read_png(handle.read())), {'width', 'height', 'channels', 'bit_depth', 'mean', 'max', 'coverage'})


if __name__ == '__main__':
    unittest.main()
