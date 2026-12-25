"""Automatic uv: measuring, patterns, the pattern files and the page, in plain Python (no Houdini)."""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import sculpt_build as build
import sculpt_spec as spec
import uv_layouts
import uv_measure
import uv_view
from compare_skinned import CompareRefused
from number_arrays import packed, unpacked
from sim_spec import inner_nodes
from test_sculpt import node, one
from test_softbody_pins import CUBE, CUBE_FACES
from view_page import page, script_text

FACES = [list(f) for f in CUBE_FACES]


def tiles(shrink=0.):
    """The six faces of the cube in a 3 x 2 arrangement."""
    return [[((i % 3 + shrink + a * (1 - 2 * shrink)) / 3., (i // 3 + shrink + b * (1 - 2 * shrink)) / 3.)
             for a, b in ((0, 0), (1, 0), (1, 1), (0, 1))] for i in range(6)]


def grid(n):
    points = [(i / n, j / n, 0.) for j in range(n + 1) for i in range(n + 1)]
    faces = [[j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i] for j in range(n) for i in range(n)]
    return faces, points, [[points[p][:2] for p in f] for f in faces]


class MeasureTests(unittest.TestCase):
    def test_a_cube_in_tiles(self):
        value = uv_measure.measure(FACES, tiles(.1), CUBE)
        self.assertAlmostEqual(value['usage'], 6 * (.8 / 3) ** 2, delta=.005)
        self.assertEqual((value['islands'], value['overlap'], value['stretched'], value['seam_length'], value['empty_faces'], value['outside']),
                         (6, 0, 0, 12, 0, False))
        self.assertEqual(len(uv_measure.borders(FACES, tiles(.1))), 24)

    def test_one_flat_sheet_has_no_seam_and_no_overlap(self):
        faces, points, rings = grid(20)
        value = uv_measure.measure(faces, rings, points)
        self.assertEqual((value['usage'], value['overlap'], value['islands'], value['seam_length'], value['score']), (1, 0, 1, 0, 1))
        self.assertEqual(len(uv_measure.borders(faces, rings)), 80)

    def test_overlap_and_outside_and_empty(self):
        rings = tiles()
        rings[1] = rings[0]
        value = uv_measure.measure(FACES, rings, CUBE)
        self.assertAlmostEqual(value['overlap'], .2, places=2)
        rings[1] = [(u + 1, v) for u, v in tiles()[1]]
        self.assertTrue(uv_measure.measure(FACES, rings, CUBE)['outside'])
        rings[1] = [(0., 0.)] * 4
        self.assertEqual(uv_measure.measure(FACES, rings, CUBE)['empty_faces'], 1)
        flat = [CUBE[0]] * 4 + list(CUBE[4:])  # a face without size in the mesh is not the fault of the uv
        self.assertLessEqual(uv_measure.measure(FACES, rings, flat)['empty_faces'], 1)

    def test_a_concave_face_covers_its_own_area_once(self):
        ring = [(0, 0), (1, 0), (1, .25), (.25, .25), (.25, 1), (0, 1)]
        usage, overlap = uv_measure.raster([ring])
        self.assertAlmostEqual(usage, .4375, delta=.005)
        self.assertEqual(overlap, 0)

    def test_stretch(self):
        faces, points, rings = grid(4)
        self.assertEqual(set(round(v, 6) for v in uv_measure.stretch(faces, rings, points)), {1.})
        wide = [[(u, v / 3.) for u, v in r] for r in rings]
        self.assertAlmostEqual(max(uv_measure.stretch(faces, wide, points)), 3.)
        self.assertEqual(uv_measure.measure(faces, wide, points)['stretched'], 1)


class PatternTests(unittest.TestCase):
    def test_seed_0_is_the_settings_as_given_and_seeds_repeat(self):
        p = node(one('uv_auto', {'merge_threshold': .4}))['params']
        self.assertEqual(spec.uv_recipe(p, 0), {'merge_threshold': .4, 'method': 'scp', 'rotstep': 'PI2', 'align': 'intrinsic',
                                                  'iterations': 1, 'wobble': 0.})
        seen = [json.dumps(spec.uv_recipe(p, s), sort_keys=True) for s in range(43)]
        self.assertEqual(seen, [json.dumps(spec.uv_recipe(p, s), sort_keys=True) for s in range(43)])
        self.assertGreater(len(set(seen)), 20)
        for p['merge_threshold'] in (0, 1):
            self.assertTrue(all(0 <= spec.uv_recipe(p, s)['merge_threshold'] <= 1 for s in range(20)))

    def test_the_network_holds_every_pattern_and_the_pick(self):
        item = node(one('uv_auto', {'tries': 3, 'seed': 5}))
        self.assertEqual(spec.uv_names(item['params']), ['packed0', 'packed1', 'packed2'])
        item['pick'] = 2
        nodes = dict((n[0], n) for n in inner_nodes(item, False))
        self.assertEqual(nodes['pick'][2], [('input', 'scalar', 2)])
        self.assertEqual(nodes['pick'][3], [(0, 'packed0', 0), (1, 'packed1', 0), (2, 'packed2', 0)])
        self.assertEqual([n[0] for n in inner_nodes(node(one('uv_auto', {})), False)], ['seams', 'flat', 'packed', 'plain', 'clean', 'output0'])

    def test_repeats_are_named_and_the_best_is_picked(self):
        layouts = [tiles(.2), tiles(.1), tiles(.1)]
        patterns = build.uv_patterns(FACES, CUBE, [4, 5, 6], layouts)
        self.assertEqual([q['same_as'] for q in patterns], [None, None, 5])
        self.assertEqual(build.best_pattern(patterns), 1)
        turned = tiles(.1)[3:] + tiles(.1)[:3]  # other faces in the same six places
        self.assertEqual([q['same_as'] for q in build.uv_patterns(FACES, CUBE, [0, 1], [tiles(.1), turned])], [None, 0])
        self.assertEqual(set(patterns[0]), set(build.PATTERN_KEYS))


def job(folder, params, layouts, change=None):
    """A finished job folder as the worker leaves it: (request, report)."""
    request = json.dumps(dict(one('uv_auto', params), delivery='hip_bgeo'))
    item = node(one('uv_auto', params))
    patterns = build.uv_patterns(FACES, CUBE, spec.uv_seeds(item['params']), layouts)
    pick = build.best_pattern(patterns)
    info = dict(build.uv_report(patterns, pick, layouts[pick]), id='x', type='uv_auto', points=8, faces=6, bounds_min=[0] * 3, bounds_max=[1] * 3)
    info['warnings'] = build.warnings(item, info)
    item['layouts'] = (FACES, [tuple(map(float, p)) for p in CUBE], pick, [(q['seed'], r) for q, r in zip(patterns, layouts) if q['same_as'] is None])
    os.mkdir(os.path.join(folder, 'artifacts'))
    with mock.patch('file_security.check_path'):
        listed = uv_layouts.write_layouts(os.path.join(folder, 'artifacts'), {'nodes': [item]})
    return request, {'sculpts': [info], 'uv_layouts': listed}


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.job = '0' * 32
        self.folder = os.path.join(self.runs, self.job)
        os.mkdir(self.folder)
        self.request, self.report = job(self.folder, {'tries': 3}, [tiles(.2), tiles(.1), tiles(.1)])

    def verified(self, report=None):
        with mock.patch('file_security.check_path'):
            return uv_layouts.verified_layouts(self.folder, self.request, report or self.report)

    def test_the_parent_measures_again_and_makes_the_page(self):
        self.assertEqual(build.verified_sculpts(self.request, self.report), self.report['sculpts'])
        entry, = self.verified()
        self.assertEqual((entry['node'], entry['seed'], entry['different_patterns'], entry['page']), ('x', 1, 2, 'artifacts/uv/x.html'))
        with open(os.path.join(self.folder, 'artifacts', 'uv', 'x.html'), 'rb') as stream:
            text = stream.read()
        self.assertEqual(hashlib.sha256(text).hexdigest(), entry['page_sha256'])
        shown = json.loads(text.decode().split('id="uv">')[1].split('</script>')[0])['parts'][0]
        self.assertEqual(([p['seed'] for p in shown['patterns']], shown['next'], shown['tries']), ([0, 1], 3, 4))  # seed 2 was a repeat

    def test_a_wrong_number_or_file_is_refused(self):
        for change in (lambda r: r['sculpts'][0]['patterns'][0].update(usage=.9), lambda r: r['uv_layouts'][0].update(sha256='0' * 64),
                       lambda r: r['uv_layouts'].clear(), lambda r: r['sculpts'][0].update(faces=7)):
            report = copy.deepcopy(self.report)
            change(report)
            with self.assertRaises(ValueError):
                self.verified(report)
        for change in ({'seed': 0}, {'usage': 2}, {'patterns': []}):
            with self.assertRaises(ValueError):
                build.verified_sculpts(self.request, {'sculpts': [dict(self.report['sculpts'][0], **change)]})

    def test_no_uv_node_no_patterns(self):
        with tempfile.TemporaryDirectory() as empty:
            request = json.dumps(dict(one('voxel_remesh', {}), delivery='hip_bgeo'))
            self.assertIsNone(uv_layouts.verified_layouts(empty, request, {}))
            with self.assertRaises(ValueError):
                uv_layouts.verified_layouts(empty, request, {'uv_layouts': []})

    def test_the_tool_opens_the_page_of_a_job(self):
        entry, = self.verified()
        with open(os.path.join(self.folder, 'PROCESS.json'), 'w') as stream:
            json.dump({'sop_readback_verified': True, 'uv_layouts': [entry]}, stream)
        with mock.patch('uv_view.webbrowser.open', return_value=True) as browser:
            reply = uv_view.run({'job': self.job, 'node': 'x'}, self.runs)
            self.assertTrue(reply['opened'])
            self.assertTrue(browser.call_args[0][0].startswith('file:///'))
            self.assertFalse(uv_view.run({'job': self.job, 'node': 'x', 'open': False}, self.runs)['opened'])
        with self.assertRaises(CompareRefused) as caught:
            uv_view.run({'job': self.job, 'node': 'y', 'open': False}, self.runs)
        self.assertEqual(caught.exception.path, 'node')
        with open(os.path.join(self.folder, 'artifacts', 'uv', 'x.html'), 'a') as stream:
            stream.write(' ')
        with self.assertRaises(CompareRefused):
            uv_view.run({'job': self.job, 'node': 'x', 'open': False}, self.runs)


class PageTests(unittest.TestCase):
    def test_numbers_come_back(self):
        for kind, values in (('f', [0., .5, -2.]), ('I', [0, 70000]), ('H', [0, 65535]), ('B', [0, 255])):
            self.assertEqual(unpacked(json.loads(json.dumps(packed(kind, values))), kind), values)
        with self.assertRaises(ValueError):
            unpacked(packed('H', [1]), 'I')

    def test_data_cannot_leave_its_element(self):
        name = '</script><script>alert(1)</script>\u2028'
        self.assertNotIn('<', script_text({'name': name}))
        self.assertEqual(json.loads(script_text({'name': name})), {'name': name})
        text = page(name, '', ['var a;'], '', {'uv': {'name': name}})
        self.assertNotIn('<script>alert', text)
        with self.assertRaises(ValueError):
            page('x', '', ['"</script>"'])

    def test_the_page_needs_no_network(self):
        text = uv_view.build_page('cube', [uv_view.part('cube', FACES, CUBE, [uv_view.pattern(FACES, tiles(.1), CUBE, 0)])])
        self.assertIn("default-src 'none'", text)
        for sign in ('http://', 'https://', 'src=', '@import', 'url('):
            self.assertNotIn(sign, text)


class GlbTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        import struct
        # two triangles of a square, split along the diagonal as at a uv seam
        P = [0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 0, 0, 1, 1, 0, 0, 1, 0]
        UV = [0, 1, .4, 1, .4, .6, .5, 1, .9, .6, .5, .6]
        blob = struct.pack('<18f12f', *(P + UV))
        document = {'asset': {'version': '2.0'}, 'buffers': [{'byteLength': len(blob)}], 'nodes': [{'mesh': 0, 'name': 'n'}],
                    'bufferViews': [{'buffer': 0, 'byteOffset': 0, 'byteLength': 72}, {'buffer': 0, 'byteOffset': 72, 'byteLength': 48}],
                    'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 6, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]},
                                  {'bufferView': 1, 'componentType': 5126, 'count': 6, 'type': 'VEC2'}],
                    'meshes': [{'name': 'square', 'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}}]}]}
        self.document, self.blob, self.struct = document, blob, struct

    def write(self, name='a.glb'):
        text = json.dumps(self.document).encode()
        text += b' ' * (-len(text) % 4)
        data = self.struct.pack('<III', 0x46546C67, 2, 28 + len(text) + len(self.blob)) + self.struct.pack('<II', len(text), 0x4E4F534A) + text \
            + self.struct.pack('<II', len(self.blob), 0x004E4942) + self.blob
        with open(os.path.join(self.folder, name), 'wb') as stream:
            stream.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest(), 'open': False}

    def test_a_glb_of_the_import_folder(self):
        runs = os.path.join(self.folder, 'runs')
        reply = uv_view.run(self.write(), runs, self.folder)
        mesh, = reply['meshes']
        self.assertEqual((mesh['mesh'], mesh['islands'], mesh['overlap'], reply['opened']), ('square', 2, 0, False))
        self.assertAlmostEqual(mesh['usage'], .16, delta=.01)
        self.assertAlmostEqual(mesh['seam_length'], 2 ** .5, places=5)
        self.assertTrue(os.path.isfile(os.path.join(runs, 'pages', reply['page'].split('/')[-1])))

    def test_no_uv_and_bad_requests(self):
        del self.document['meshes'][0]['primitives'][0]['attributes']['TEXCOORD_0']
        with self.assertRaises(CompareRefused) as caught:
            uv_view.run(self.write(), self.folder, self.folder)
        self.assertIn('no mesh of this GLB has a uv (square)', str(caught.exception))
        good = {'file': 'a.glb', 'sha256': '0' * 64}
        for args, path in (({}, ''), (dict(good, open=1), 'open'), ({'file': 'a.glb'}, ''), (dict(good, file='a.obj'), 'file'),
                           (dict(good, job='0' * 32), ''), ({'job': 'x', 'node': 'a'}, 'job'), (good, 'sha256'), ({'path': 'C:/x'}, '')):
            with self.subTest(args=args), self.assertRaises(CompareRefused) as caught:
                uv_view.run(args, self.folder, self.folder)
            self.assertEqual(caught.exception.path, path)


class RingOrderTests(unittest.TestCase):
    def test_corners_are_read_by_vertex_number(self):
        """polyextrude with a back numbers the vertices of its faces in another order than the faces."""
        import sculpt_build
        corner = lambda n: type('Vertex', (), {'linearNumber': lambda self: n})()
        face = lambda *numbers: type('Face', (), {'vertices': lambda self: [corner(n) for n in numbers], 'numVertices': lambda self: len(numbers)})()
        geo = type('Geo', (), {'prims': lambda self: [face(3, 4, 5), face(0, 1, 2)], 'vertexFloatAttribValues': lambda self, name: [v for k in range(6) for v in (k, -k, 0)],
                               'findVertexAttrib': lambda self, name: type('Attrib', (), {'size': lambda self: 3})()})()
        self.assertEqual(sculpt_build._rings(geo), [[(3, -3), (4, -4), (5, -5)], [(0, 0), (1, -1), (2, -2)]])


if __name__ == '__main__':
    unittest.main()
