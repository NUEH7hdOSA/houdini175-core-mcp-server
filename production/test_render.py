import math
import os
import struct
import tempfile
import unittest
import zlib

from render_png import read_png
from render_spec import aim, render_controls, render_nodes, render_schema, validate_render
from schema import validate_sop_request

GRAPH = {'nodes': [{'id': 'b', 'type': 'box', 'params': {}}], 'connections': [], 'output': 'b'}


def png(width, height, rows, colour=2, depth=8, filters=None):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    raw = b''.join(bytes(bytearray([(filters or [0] * height)[y]])) + bytes(bytearray(rows[y])) for y in range(height))
    header = struct.pack('>IIBBBBB', width, height, depth, colour, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


class RenderRequestTests(unittest.TestCase):
    def test_defaults_build_a_complete_scene(self):
        graph, _ = validate_sop_request(dict(GRAPH, render={}))
        render = graph['render']
        self.assertEqual(render['resolution'], [320, 240])
        self.assertEqual([n[0] for n in render_nodes(render)], ['camera', 'light', 'environment', 'render'])
        controls = dict(((k, n), v) for k, n, m, v in render_controls(render))
        self.assertEqual(controls[('render', 'vm_picture')], '$HIP/render.png')
        self.assertEqual(controls[('render', 'camera')], '/obj/job_camera')
        self.assertEqual(controls[('light', 'light_type')], 'distant')

    def test_opengl_engine_uses_the_opengl_rop(self):
        graph, _ = validate_sop_request(dict(GRAPH, render={'engine': 'opengl'}))
        render = graph['render']
        self.assertEqual(render_nodes(render)[-1], ('render', 'Driver', 'opengl', 'job_render'))
        controls = dict(((k, n), v) for k, n, m, v in render_controls(render))
        self.assertEqual((controls[('render', 'picture')], controls[('render', 'tres')], controls[('render', 'prerender')]),
                         ('$HIP/render.png', 0, ''))
        self.assertNotIn(('render', 'vm_samples'), controls)

    def test_aim_points_minus_z_at_the_target(self):
        for position, target in (([0., 2., 6.], [0., 0., 0.]), ([3., -1., 2.], [1., 1., -4.]), ([0., 0., 0.], [0., -5., 0.001])):
            rx, ry, _ = [math.radians(a) for a in aim(position, target)]
            direction = [-math.cos(rx) * math.sin(ry), math.sin(rx), -math.cos(rx) * math.cos(ry)]
            want = [t - p for p, t in zip(position, target)]
            length = math.sqrt(sum(c * c for c in want))
            for a, b in zip(direction, want):
                self.assertAlmostEqual(a, b / length, places=6)

    def test_out_of_bounds_and_unknown_settings_are_refused(self):
        for render in ({'resolution': [641, 240]}, {'resolution': [320, 481]}, {'samples': 5},
                       {'engine': 'pbrmicropoly'}, {'camera': {'position': [0, 0, 0], 'look_at': [0, 0, 0]}},
                       {'camera': {'path': '/obj/x'}}, {'output': 'C:/x.png'}, {'light': {'intensity': True}},
                       {'light': {'color': [2, 0, 0]}}, 'yes', {'resolution': [320.5, 240]}):
            with self.subTest(render=render), self.assertRaises(ValueError):
                validate_sop_request(dict(GRAPH, render=render))

    def test_environment_zero_skips_the_environment_light(self):
        graph, _ = validate_sop_request(dict(GRAPH, render={'environment': 0}))
        self.assertNotIn('environment', [n[0] for n in render_nodes(graph['render'])])

    def test_schema_matches_the_validator_limits(self):
        schema = render_schema()
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['samples']['maximum'], 4)
        self.assertEqual(schema['properties']['resolution']['items']['maximum'], 640)


class RenderLightsTests(unittest.TestCase):
    def test_extra_lights_and_ortho_camera(self):
        render = validate_render({'camera': {'projection': 'ortho', 'ortho_width': 8},
                                  'extra_lights': [{'type': 'point', 'position': [-4, 3, 0], 'intensity': 20},
                                                   {'color': [1, 0, 0]}]})
        names = [n[3] for n in render_nodes(render)]
        self.assertEqual(names, ['job_camera', 'job_light', 'job_light2', 'job_light3', 'job_environment', 'job_render'])
        controls = render_controls(render)
        self.assertIn(('camera', 'projection', 'menu', 'ortho'), controls)
        self.assertIn(('camera', 'orthowidth', 'scalar', 8.), controls)
        self.assertIn(('light2', 'light_type', 'menu', 'point'), controls)
        self.assertIn(('light3', 'light_color', 'tuple', [1., 0., 0.]), controls)
        self.assertEqual(render_schema()['properties']['extra_lights']['maxItems'], 3)

    def test_bad_extra_lights(self):
        for extra in ([{}] * 4, [{'type': 'sun'}], [{'type': 'spot', 'cone_angle': 200}], [3], {'type': 'point'}, [{'intensity': 500}]):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                validate_render({'extra_lights': extra})
        with self.assertRaises(ValueError):
            validate_render({'camera': {'projection': 'sphere'}})


class RenderPngTests(unittest.TestCase):
    def test_reads_every_filter_type(self):
        rows = [[10, 20, 30, 40, 50, 60]] * 5
        filtered = [[10, 20, 30, 30, 30, 30], [10, 20, 30, 40, 50, 60], [0] * 6, [5, 10, 15, 15, 15, 15], [0] * 6]
        info = read_png(png(2, 5, filtered, filters=[1, 0, 2, 3, 4]))
        self.assertEqual((info['width'], info['height'], info['channels']), (2, 5, 3))
        self.assertAlmostEqual(info['mean'], 35 / 255.0)

    def test_rgba16_and_black_images(self):
        info = read_png(png(1, 1, [[255, 255, 0, 0, 0, 0, 255, 255]], colour=6, depth=16))
        self.assertAlmostEqual(info['max'], 1.0)
        self.assertEqual(info['coverage'], 1.0)
        half = read_png(png(2, 1, [[9, 9, 9, 0, 9, 9, 9, 255]], colour=6))
        self.assertEqual(half['coverage'], 0.5)
        self.assertEqual(read_png(png(1, 1, [[0, 0, 0]]))['max'], 0)

    def test_corrupt_files_are_refused(self):
        good = png(1, 1, [[1, 2, 3]])
        for blob in (b'GIF89a', good[:-5] + b'xxxxx', good.replace(b'IHDR', b'IHDx')):
            with self.subTest(blob=blob[:12]), self.assertRaises(ValueError):
                read_png(blob)


if __name__ == '__main__':
    unittest.main()
