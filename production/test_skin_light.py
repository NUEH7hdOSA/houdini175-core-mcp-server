"""skin_light: thickness and curvature are those of known shapes, the tables those of the reference, all else of the file stays."""
import base64
import json
import math
import os
import re
import shutil
import tempfile
import unittest

import compare_skinned as cs
import glb_io
import skin_light as sl
import skin_tables as st
from compare_skinned import CompareRefused
from test_clothes_check import scene
from test_compare_skinned import write


def ball(radius, rows=24):
    P, T, across = [(0., radius, 0.)], [], 2 * rows
    for i in range(1, rows):
        a = math.pi * i / rows
        P += [(radius * math.sin(a) * math.sin(2 * math.pi * k / across), radius * math.cos(a), radius * math.sin(a) * math.cos(2 * math.pi * k / across)) for k in range(across)]
    P.append((0., -radius, 0.))
    at = lambda i, k: 1 + (i - 1) * across + k % across
    for k in range(across):
        T += [(0, at(1, k), at(1, k + 1)), (len(P) - 1, at(rows - 1, k + 1), at(rows - 1, k))]
        for i in range(1, rows - 1):
            T += [(at(i, k), at(i + 1, k), at(i + 1, k + 1)), (at(i, k), at(i + 1, k + 1), at(i, k + 1))]
    return P, T


def sheet(thick, size=.04, n=12):
    P, T = [], []
    for z, turn in ((thick / 2, False), (-thick / 2, True)):
        first = len(P)
        P += [(size * (i / n - .5), size * (j / n - .5), z) for j in range(n + 1) for i in range(n + 1)]
        for j in range(n):
            for i in range(n):
                a = first + j * (n + 1) + i
                for t in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)):
                    T.append(t[::-1] if turn else t)
    return P, T


class TableTests(unittest.TestCase):
    def test_same_numbers_as_the_reference(self):
        """Printed by symplect3d v0.4.0: Subsurface::albedo and ::transmitted of its presets."""
        for name, albedo, through in (('light', (.3977, .2235, .1820), {1: (.2565, .0857, .0236), 3: (.0741, .0095, .0008), 8: (.0054, .0001, 0.)}),
                                      ('blushing', (.3746, .1411, .1357), {2: (.1195, .0109, .0019)}), ('dark', (.0741, .0332, .0200), {3: (.0094, .0008, 0.)})):
            got = st.tables(st.SKINS[name])
            for a, b in zip(got['albedo'], albedo):
                self.assertAlmostEqual(a, b, delta=6e-5)
            for mm, rgb in through.items():
                for c in range(3):
                    stacks = [st.layers(st.SKINS[name], band) for band in st.BANDS[c]]
                    self.assertAlmostEqual(sum(st.exitance(st._slab(s, mm * 1e-3), 0., True) for s in stacks) / 3, rgb[c], delta=6e-5)

    def test_flat_skin_has_a_plain_edge_and_bent_skin_a_warm_one(self):
        edge = st.tables(st.LIGHT)['edge']
        for i, rgb in enumerate(edge[0]):
            for v in rgb:
                self.assertAlmostEqual(v, max(0., 2. * i / (st.COSINES - 1) - 1.), delta=1e-6)
        for v in edge[-1][0] + edge[-1][-1]:         # so small that light goes everywhere
            self.assertAlmostEqual(v, .25, delta=1e-4)
        dark = edge[st.CURVATURES // 2][st.COSINES // 2 - 4]
        self.assertGreater(dark[0], dark[1])
        self.assertGreater(dark[1], dark[2])

    def test_codes(self):
        self.assertEqual(st.coded(2e-3, 2e-3), .5)
        self.assertAlmostEqual(st.decoded(st.coded(.0071, 2e-3), 2e-3), .0071)
        self.assertEqual(st.decoded(1., 1.), math.inf)


class BodyTests(unittest.TestCase):
    def test_ball(self):
        body = sl.Body(*ball(.005))
        for bend in body.curvature():
            self.assertAlmostEqual(bend, 200., delta=12.)
        for thick in body.thickness(range(len(body.P))).values():
            self.assertAlmostEqual(thick, .0094, delta=.0005)         # the middle of a cone: a little under the 10 mm straight through

    def test_sheet(self):
        body = sl.Body(*sheet(.003))
        inner = [v for v, p in enumerate(body.P) if max(abs(p[0]), abs(p[1])) < .012]
        self.assertTrue(inner)
        bend = body.curvature()
        for v, thick in body.thickness(inner).items():
            self.assertAlmostEqual(thick, .0032, delta=.0002)
            self.assertAlmostEqual(bend[v], 0., delta=1e-6)

    def test_nothing_behind_is_solid(self):
        P, T = sheet(.003)
        body = sl.Body(P[:len(P) // 2], T[:len(T) // 2])
        self.assertEqual(set(body.thickness(range(len(body.P))).values()), {sl.REACH})


class SkinLightTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)
        self.skin = write(self.folder, 'legs.glb', glb_io.write_glb(scene()))

    def run_it(self, **args):
        reply = sl.run(json.loads(json.dumps(dict({'skin': self.skin}, **args))), self.runs, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply

    def file(self, reply, k):
        with open(os.path.join(self.runs, reply['job'], 'artifacts', 'export', reply['files'][k]['file']), 'rb') as handle:
            return handle.read()

    def refused(self, path, **args):
        with self.assertRaises(CompareRefused) as caught:
            self.run_it(**args)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def test_lists_what_the_file_has(self):
        reply = self.run_it()
        self.assertFalse(reply['written'])
        self.assertEqual(set(r['mesh'] for r in reply['has']), {'body', 'trousers', 'skirt', 'charm'})

    def test_writes_only_the_second_uv(self):
        reply = self.run_it(meshes=['charm', 'body'], look='anime', name='light')
        self.assertEqual([f['file'] for f in reply['files']], ['light.glb', 'skin_light.tres', 'skin_light.gd'])
        read = cs.read_skinned(self.file(reply, 0), True)
        have = dict((m['name'], 'TEXCOORD_1' in p['attributes']) for m in read['document']['meshes'] for p in m['primitives'])
        self.assertEqual(have, {'body': True, 'charm': True, 'trousers': False, 'skirt': False})
        primitive = next(m for m in read['document']['meshes'] if m['name'] == 'charm')['primitives'][0]
        values = cs._accessor(read['document'], read['blob'], primitive['attributes']['TEXCOORD_1'], {})[0]
        self.assertEqual(len(values), 16)
        self.assertTrue(all(0. <= v <= 1. for v in values))
        self.assertNotIn('note', sl.compact(reply))
        # its own file is a source again, and has a second uv now
        source = {'job': reply['job'], 'sha256': reply['files'][0]['sha256']}
        self.refused('replace_uv2', skin=source, meshes=['body'])
        self.assertTrue(self.run_it(skin=source, meshes=['body'], replace_uv2=True)['written'])

    def test_material_file(self):
        reply = self.run_it(meshes=['body'], tone='dark', softness=3)
        text = self.file(reply, 1).decode('utf-8')
        self.assertNotIn('HALF_THICKNESS', text)
        self.assertIn('shader_parameter/softness = 3.0', text)
        self.assertIn('shader_parameter/anime = false', text)
        sizes = [len(base64.b64decode(d)) for d in re.findall(r'PackedByteArray\("([^"]*)"\)', text)]
        self.assertEqual(sizes, [3 * st.COSINES * st.CURVATURES, 3 * st.THICKNESSES])
        code = re.search(r'code = "((?:[^"\\]|\\.)*)"', text, re.S).group(1)
        self.assertEqual(code.replace('\\"', '"').replace('\\\\', '\\'), sl.shader())

    def test_says_when_nothing_is_thin_enough(self):
        self.assertIn('thickness_scale', ' '.join(self.run_it(meshes=['body'])['warnings']))
        self.assertEqual(self.run_it(meshes=['body'])['meshes'][0]['share_light_passes'], 0.)

    def test_refusals(self):
        self.assertIn('it has: body, charm', self.refused('meshes', meshes=['face']))
        for path, args in (('look', {'look': 'comic'}), ('tone', {'tone': 'green'}), ('thickness_scale', {'thickness_scale': 9}),
                           ('softness', {'softness': -1}), ('name', {'name': '../x'}), ('meshes', {'meshes': []}), ('replace_uv2', {'replace_uv2': 1}), ('', {'colour': 1})):
            self.refused(path, **args)


if __name__ == '__main__':
    unittest.main()
