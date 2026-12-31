"""water_job without Houdini: the request, the numbers the VEX gets, the light against its own rules, and what is made of the worker's files."""
import array
import json
import math
import os
import pathlib
import re
import shutil
import struct
import tempfile
import unittest
import uuid

try:
    import numpy as np
except ImportError:
    np = None

import water
import water_vex
from glb_io import JSON_CHUNK
from input_errors import InputError
from schema import validate_call


class Request(unittest.TestCase):
    def test_every_value_is_filled_in(self):
        spec = water.validate({'drip': {}})
        self.assertNotIn(None, spec.values())
        self.assertEqual(spec['liquid'], water.validate({'drip': {'liquid': {'like': 'water'}}})['liquid'])
        held = spec['flow'] * spec['every'] * spec['liquid']['density'] * spec['gravity']
        self.assertAlmostEqual(held / (2 * math.pi * spec['outlet'] * spec['liquid']['tension']), .68, places=6)
        thread = water.validate({'thread': {'upper': .003}})
        self.assertEqual((thread['lower'], thread['seconds']), (.003, 1.9))
        self.assertEqual(water.validate({'light': {}})['frames'], 72)
        args = {'light': {'size': 64}}
        self.assertIs(validate_call('water_job', args), args)

    def test_refusals_name_the_place(self):
        for args, path in (({}, ''), ({'light': {}, 'drip': {}}, ''), ({'light': {'size': 100}}, 'light.size'), ({'light': {'size': 1024, 'seconds': 12, 'fps': 20}}, 'light.seconds'),
                           ({'light': {'tile': True}}, 'light.tile'), ({'light': {'depth': float('nan')}}, 'light.depth'), ({'drip': {'liquid': 'lava'}}, 'drip.liquid'),
                           ({'drip': {'liquid': {'viscosity': 99}}}, 'drip.liquid.viscosity'), ({'drip': {'every': 1, 'flow': 1e-8}}, 'drip.flow'), ({'drip': {'flow': 1e-4}}, 'drip.flow'),
                           ({'drip': {'outlet': .03}}, 'drip.outlet'), ({'thread': {'start': .1, 'end': .05}}, 'thread.end'), ({'thread': {'seconds': 9}}, 'thread.seconds'),
                           ({'drip': {'rings': 200, 'sides': 32}}, 'drip.rings'), ({'light': {}, 'name': '../x'}, 'name'), ({'light': {}, 'open': 1}, 'open')):
            with self.subTest(args=args), self.assertRaises(InputError) as caught:
                water.validate(args)
            self.assertEqual(caught.exception.path, path)

    def test_schema_offers_what_validate_takes(self):
        properties = water.tool_schema()['properties']
        for kind in water.KINDS:
            self.assertEqual(set(properties[kind]['properties']), set(water.FIELDS[kind]) | {'normals' if kind == 'light' else 'liquid'})

    def test_vex_gets_every_number_once(self):
        for args in ({'drip': {'liquid': 'honey'}}, {'thread': {}}):
            spec = water.validate(args)
            names = re.findall(r'#define (\w+) \S+\n', water.setup(spec, spec['solved']))
            self.assertEqual(len(names), len(set(names)))
            for code in (water_vex.SOLVE, water_vex.MESH):
                self.assertEqual(code.count('$SETUP'), 1)
                self.assertNotIn('$', code.replace('$SETUP', ''))
                words = set(re.findall(r'\b[A-Z][A-Z0-9]{2,}\b', re.sub(r'//.*', '', code))) - {'SETUP'}
                self.assertLessEqual(words, set(names))


class Rhythm(unittest.TestCase):
    def test_from_drop_to_drop(self):
        held = [1. + (f % 40) / 20. for f in range(200)]
        first, count, loops = water.rhythm(held, 199)
        self.assertEqual((count, loops, (first - 1) % 40), (40, True, 39))

    def test_a_string_that_runs_on_has_no_loop(self):
        self.assertEqual(water.rhythm([1.] * 301, 300), (61, 240, False))
        self.assertEqual(water.rhythm([1.] * 101, 100, False), (0, 101, False))


@unittest.skipIf(np is None, 'needs numpy')
class Light(unittest.TestCase):
    def test_keeps_the_light_and_closes(self):
        import water_light
        spec, files = water.validate({'light': {'size': 64, 'seconds': 1, 'fps': 8}}), {}
        facts = water_light.make(spec, files.__setitem__)
        self.assertAlmostEqual(facts['mean'], 1., delta=.01)
        self.assertGreater(facts['brightest'], 1.5)
        self.assertLess(facts['darkest'], .8)
        self.assertEqual(len(files), 17)
        self.assertEqual(len({v for k, v in files.items() if k.startswith('light_0')}), 8)
        self.assertTrue(all(w[2] == int(w[2]) for w in facts['waves']))        # whole turns: the loop closes


class Finish(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.run_folder = pathlib.Path(self.runs, uuid.uuid4().hex)
        self.out = self.run_folder / 'artifacts'
        self.out.mkdir(parents=True)

    def report(self, **facts):
        (self.out / water.REPORT).write_text(json.dumps(dict(version=1, solve_seconds=1., **facts)))

    def tube(self, args, frames=3, loops=True):
        spec, values = water.validate(args), array.array('f')
        for f in range(frames):
            around = [(j, 2 * math.pi * i / spec['sides']) for j in range(spec['rings']) for i in range(spec['sides'])]
            values.extend(v for j, a in around for v in (.002 * math.cos(a), -.01 * (1 + f) * j / (spec['rings'] - 1), .002 * math.sin(a)))
            values.extend(v for j, a in around for v in (math.cos(a), 0., math.sin(a)))
        (self.out / 'mesh.f32').write_bytes(values.tobytes())
        self.report(first=5, frames=frames, loops=loops, largest_drop_m3=5e-8, bodies=2, work=9)
        return spec

    def test_drop_becomes_a_glb_with_a_shape_per_frame(self):
        args = {'drip': {'rings': 40, 'sides': 8}, 'open': False}
        self.tube(args)
        reply = water.finish(self.run_folder, args, self.runs)
        self.assertEqual((reply['frames'], reply['loops'], reply['drop_mm3'], reply['size_m'], reply['warnings']), (3, True, 50., [.004, .03], []))
        data = (self.out / 'export' / 'water.glb').read_bytes()
        length, kind = struct.unpack_from('<II', data, 12)
        self.assertEqual((kind, struct.unpack_from('<I', data, 8)[0]), (JSON_CHUNK, len(data)))
        document = json.loads(data[20:20 + length])
        self.assertEqual(len(document['meshes'][0]['primitives'][0]['targets']), 2)
        sampler = document['animations'][0]['samplers'][0]
        keys = document['accessors'][sampler['input']]['count']
        self.assertEqual((sampler['interpolation'], keys, document['accessors'][sampler['output']]['count']), ('STEP', 4, 8))
        page = pathlib.Path(self.runs).joinpath(*reply['page'].split('/')[1:]).read_text(encoding='utf-8')
        self.assertNotIn('http://', page.replace('http://www.w3.org', ''))
        self.assertTrue((self.run_folder / water.RECORD).is_file())
        self.assertNotIn('page_sha256', water.compact(reply))

    def test_faces_look_outwards(self):
        spec = {'rings': 3, 'sides': 8}
        at = lambda k: (math.cos(2 * math.pi * (k % 8) / 8), -float(k // 8), math.sin(2 * math.pi * (k % 8) / 8))
        faces = water.faces(spec['rings'], spec['sides'])
        for k in range(0, len(faces), 3):
            a, b, c = (at(i) for i in faces[k:k + 3])
            u, v = [y - x for x, y in zip(a, b)], [y - x for x, y in zip(a, c)]
            normal = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            self.assertGreater(normal[0] * (a[0] + b[0] + c[0]) + normal[2] * (a[2] + b[2] + c[2]), 0)

    def test_no_loop_is_said_and_a_broken_mesh_refused(self):
        args = {'drip': {'rings': 40, 'sides': 8, 'liquid': 'honey', 'outlet': .004}, 'open': False}
        self.tube(args, loops=False)
        whole = (self.out / 'mesh.f32').read_bytes()
        for broken in (whole[:-4], whole + b'\0' * 4, struct.pack('<f', float('nan')) + whole[4:]):
            (self.out / 'mesh.f32').write_bytes(broken)
            with self.assertRaisesRegex(ValueError, 'not complete'):
                water.finish(self.run_folder, args, self.runs)
        (self.out / 'mesh.f32').write_bytes(whole)
        self.assertIn('does not loop', water.finish(self.run_folder, args, self.runs)['warnings'][0])

    @unittest.skipIf(np is None, 'needs numpy')
    def test_light(self):
        import water_light
        args = {'light': {'size': 64, 'seconds': 1, 'fps': 8, 'depth': .2}, 'name': 'pool', 'open': False}
        spec, folder = water.validate(args), self.out / 'export'
        folder.mkdir()
        facts = water_light.make(spec, lambda name, data: (folder / ('pool_' + name)).write_bytes(data))
        self.report(white=water_light.BRIGHTEST, scene={'surface_slope': spec['strength'], 'floor_brightness': 1.}, **facts)
        reply = water.finish(self.run_folder, args, self.runs)
        self.assertEqual((reply['frames'], reply['files']['frames'], len(os.listdir(str(folder)))), (8, 'pool_light_NNN.png', 17))
        self.assertIn('faint', reply['warnings'][0])
        (folder / 'pool_light_003.png').unlink()
        with self.assertRaisesRegex(ValueError, 'not complete'):
            water.finish(self.run_folder, args, self.runs)


if __name__ == '__main__':
    unittest.main()
