"""GLB writer and checking reader, and the assembly_job GLB comparison (no Houdini)."""
import json
import math
import struct
import unittest

import glb_io
from assembly_glb import compare

ROLL = (0., 1., 0., 0., -1., 0., 0., 0., 0., 0., 1., 0., 0., 1., 0., 1.)  # 90 degrees about Z, moved up 1


def scene():
    return {'joints': [{'name': 'b0', 'parent': None, 'world': glb_io.IDENTITY}, {'name': 'b1', 'parent': 0, 'world': ROLL}],
            'meshes': [{'name': 'part_tube', 'world': None, 'skinned': True, 'positions': [0., 0., 0., 1., 0., 0., 1., 1., 0., 0., 1., 0.],
                        'normals': [0., 0., 1.] * 4, 'uvs': [0., 1., 1., 1., 1., 0., 0., 0.], 'indices': [0, 1, 2, 0, 2, 3],
                        'joints': [0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0], 'weights': [1., 0, 0, 0, .5, .5, 0, 0, 1., 0, 0, 0, 1., 0, 0, 0],
                        'targets': [('open', [0., 0., 0., 0., .1, 0., 0., 0., 0., 0., 0., .2])]},
                       {'name': 'part_hat', 'world': (2., 0., 0., 0., 0., 2., 0., 0., 0., 0., 2., 0., 0., 3., 0., 1.), 'skinned': False,
                        'positions': [0., 0., 0., 1., 0., 0., 0., 0., 1.], 'normals': None, 'uvs': None, 'indices': [0, 2, 1], 'targets': []}]}


def chunks(data):
    length = struct.unpack_from('<I', data, 12)[0]
    return json.loads(data[20:20 + length].decode('utf-8')), data[20 + length:]


def rebuild(document, rest):
    text = json.dumps(document).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    body = struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text + rest
    return struct.pack('<III', glb_io.MAGIC, 2, 12 + len(body)) + body


class MatrixTests(unittest.TestCase):
    def test_decompose_and_compose(self):
        parts = glb_io.decompose(ROLL)
        self.assertAlmostEqual(parts['rotation'][2], math.sqrt(.5))
        self.assertEqual([round(v, 12) for v in glb_io.compose(parts)], [round(v, 12) for v in ROLL])
        self.assertIsNone(glb_io.decompose((1., 0., 0., 0., 0., 2., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)))
        product = glb_io.multiply(glb_io.inverse(ROLL), ROLL)
        self.assertEqual([round(v, 12) for v in product], list(glb_io.IDENTITY))

    def test_triangulate_reverses_houdini_winding(self):
        points, keys, indices = glb_io.triangulate([[0, 1, 2, 3], [3, 2, 4]])
        self.assertEqual(points, [0, 1, 2, 3, 4])
        self.assertEqual(indices, [3, 2, 1, 3, 1, 0, 4, 2, 3])
        points, keys, _ = glb_io.triangulate([[0, 1, 2], [2, 1, 3]], keys=['a', 'b', 'c', 'x', 'b', 'd'])
        self.assertEqual(points, [0, 1, 2, 2, 3])
        with self.assertRaises(ValueError):
            glb_io.triangulate([[0, 1]])

    def test_four_influences(self):
        joints, weights, trimmed = glb_io.four_influences({'a': .4, 'b': .3, 'c': .1, 'd': .1, 'e': .1}, dict((k, i) for i, k in enumerate('abcde')))
        self.assertEqual(joints, [0, 1, 2, 3])
        self.assertAlmostEqual(sum(weights), 1.)
        self.assertAlmostEqual(trimmed, .1)
        self.assertEqual(glb_io.four_influences({'a': 2.}, {'a': 0}), ([0, 0, 0, 0], [1., 0., 0., 0.], 0.))


class RoundTripTests(unittest.TestCase):
    def test_write_then_read(self):
        data = glb_io.write_glb(scene())
        self.assertEqual(len(data) % 4, 0)
        read = glb_io.read_glb(data)
        tube = read['meshes']['part_tube']
        self.assertEqual(tube['indices'], [0, 1, 2, 0, 2, 3])
        self.assertAlmostEqual(tube['targets'][0][1][4], .1, places=6)
        self.assertEqual(read['document']['meshes'][0]['extras']['targetNames'], ['open'])
        self.assertEqual([round(v, 6) for v in read['joints']['b1']], list(ROLL))
        self.assertEqual([round(v, 6) for v in glb_io.multiply(read['inverse_bind']['b1'], read['joints']['b1'])], list(glb_io.IDENTITY))
        self.assertEqual(read['meshes']['part_hat']['world'][13], 3.)
        self.assertEqual(read['document']['skins'][0]['skeleton'], 0)
        self.assertNotIn('JOINTS_0', read['meshes']['part_hat'])

    def test_reader_refusals(self):
        data = glb_io.write_glb(scene())
        document, rest = chunks(data)
        broken = json.loads(json.dumps(document))
        broken['accessors'][0]['max'] = [5., 5., 5.]
        with self.assertRaisesRegex(ValueError, 'min/max'):
            glb_io.read_glb(rebuild(broken, rest))
        broken = json.loads(json.dumps(document))
        broken['bufferViews'][0]['byteLength'] += 4096
        with self.assertRaisesRegex(ValueError, 'outside'):
            glb_io.read_glb(rebuild(broken, rest))
        broken = json.loads(json.dumps(document))
        broken['meshes'][0]['extras']['targetNames'] = []
        with self.assertRaisesRegex(ValueError, 'targetNames'):
            glb_io.read_glb(rebuild(broken, rest))
        with self.assertRaisesRegex(ValueError, 'length'):
            glb_io.read_glb(data[:-4])
        heavy = scene()
        heavy['meshes'][0]['weights'][0] = .9
        with self.assertRaisesRegex(ValueError, 'add up'):
            glb_io.read_glb(glb_io.write_glb(heavy))


class CompareTests(unittest.TestCase):
    """compare() against the scene numbers, with mesh_data's inputs built by hand (no Houdini geometry)."""

    def info(self):
        polygons = [[0, 1, 2, 3]]
        points, _, indices = glb_io.triangulate(polygons)
        P = [0., 0., 0., 0., 1., 0., 1., 1., 0., 1., 0., 0.]
        per_point = [{'b0': 1.}, {'b0': .5, 'b1': .5}, {'b1': 1.}, {'b1': 1.}]
        index = {'b0': 0, 'b1': 1}
        joints, weights = [], []
        for p in points:
            j, w, _ = glb_io.four_influences(per_point[p], index)
            joints.extend(j)
            weights.extend(w)
        offsets = [('open', [0., 0., 0., 0., 0., 0., 0., .25, 0., 0., 0., 0.])]
        mesh = {'name': 'm', 'world': None, 'skinned': True, 'positions': [P[3 * p + a] for p in points for a in range(3)],
                'normals': None, 'uvs': None, 'indices': indices, 'joints': joints, 'weights': weights,
                'targets': [('open', [o for p in points for o in offsets[0][1][3 * p:3 * p + 3]])]}
        info = {'polygons': polygons, 'P': P, 'points': points, 'skin': (per_point, index), 'offsets': offsets, 'world': None,
                'trimmed_points': 0, 'largest_trimmed_share': 0., 'most_influences': 2}
        return mesh, info

    def test_matches_and_refuses(self):
        mesh, info = self.info()
        read = glb_io.read_glb(glb_io.write_glb({'joints': scene()['joints'], 'meshes': [mesh]}))['meshes']['m']
        result = compare(read, mesh, info)
        self.assertEqual((result['triangles'], result['position_max_error'], result['weight_max_error']), (2, 0., 0.))
        moved = dict(info, P=[0., 0., 0., 0., 1.5] + info['P'][5:])
        with self.assertRaisesRegex(ValueError, 'positions differ'):
            compare(read, mesh, moved)
        other = dict(info, skin=([{'b1': 1.}] * 4, info['skin'][1]))
        with self.assertRaisesRegex(ValueError, 'weights differ'):
            compare(read, mesh, other)
        bent = dict(info, offsets=[('open', [0.] * 12)])
        with self.assertRaisesRegex(ValueError, 'morph open differs'):
            compare(read, mesh, bent)




class MorphNormalTests(unittest.TestCase):
    """Optional morph target NORMAL deltas: written, read back and compared (no Houdini)."""

    DELTAS = [0., 0., 0., .1, 0., -.1, 0., .2, 0., 0., -.3, .05]

    def with_normals(self):
        data = scene()
        data['meshes'][0]['target_normals'] = [list(self.DELTAS)]
        return data

    def test_write_then_read_normal_deltas(self):
        plain = glb_io.write_glb(scene())
        self.assertNotIn('target_normals', glb_io.read_glb(plain)['meshes']['part_tube'])
        self.assertNotIn('NORMAL', glb_io.read_glb(plain)['document']['meshes'][0]['primitives'][0]['targets'][0])
        data = glb_io.write_glb(self.with_normals())
        read = glb_io.read_glb(data)
        tube = read['meshes']['part_tube']
        self.assertEqual(len(tube['target_normals']), 1)
        for got, want in zip(tube['target_normals'][0], self.DELTAS):
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(tube['targets'][0][0], 'open')
        self.assertIn('NORMAL', read['document']['meshes'][0]['primitives'][0]['targets'][0])

    def test_writer_refusals(self):
        bad = self.with_normals()
        bad['meshes'][0]['target_normals'] = [self.DELTAS[:6]]
        with self.assertRaisesRegex(ValueError, 'NORMAL'):
            glb_io.write_glb(bad)
        bad = self.with_normals()
        bad['meshes'][0]['target_normals'] = []
        with self.assertRaisesRegex(ValueError, 'NORMAL'):
            glb_io.write_glb(bad)
        bad = self.with_normals()
        bad['meshes'][0]['normals'] = None
        with self.assertRaisesRegex(ValueError, 'NORMAL'):
            glb_io.write_glb(bad)

    def test_reader_refuses_mixed_targets(self):
        data = self.with_normals()
        data['meshes'][0]['targets'].append(('shut', [0.] * 12))
        data['meshes'][0]['target_normals'].append([0.] * 12)
        document, rest = chunks(glb_io.write_glb(data))
        del document['meshes'][0]['primitives'][0]['targets'][1]['NORMAL']
        with self.assertRaisesRegex(ValueError, 'no NORMAL deltas'):
            glb_io.read_glb(rebuild(document, rest))

    def test_compare_checks_normal_deltas(self):
        mesh, info = CompareTests().info()
        mesh = dict(mesh, normals=[0., 0., 1.] * 4, target_normals=[list(self.DELTAS)])
        info = dict(info, normal_offsets=[('open', list(self.DELTAS))])
        read = glb_io.read_glb(glb_io.write_glb({'joints': scene()['joints'], 'meshes': [mesh]}))['meshes']['m']
        result = compare(read, mesh, info)
        self.assertAlmostEqual(result['morphs'][0]['normal_max_error'], 0., places=6)
        wrong = dict(info, normal_offsets=[('open', [0.] * 12)])
        with self.assertRaisesRegex(ValueError, 'NORMAL deltas differ'):
            compare(read, mesh, wrong)
        plain = glb_io.read_glb(glb_io.write_glb({'joints': scene()['joints'], 'meshes': [dict(mesh, target_normals=None)]}))['meshes']['m']
        with self.assertRaisesRegex(ValueError, 'no NORMAL deltas'):
            compare(plain, mesh, info)
        with self.assertRaisesRegex(ValueError, 'not written'):
            compare(read, mesh, dict(info, normal_offsets=None))


class MorphNormalCornerTests(unittest.TestCase):
    def test_output_corners_follow_split_vertices(self):
        from assembly_morph_normals import output_corners
        # two triangles sharing points 1 and 2, with different vertex normals on point 1
        info = {'polygons': [[0, 1, 2], [2, 1, 3]], 'corners': [[0, 1, 2], [3, 4, 5]],
                'keys': ['a', 'b', 'c', 'x', 'd', 'e'], 'points': [0, 1, 2, 2, 1, 3]}
        self.assertEqual(output_corners(info), [(0, 0), (1, 1), (2, 2), (2, 3), (1, 4), (3, 5)])
        info = {'polygons': [[0, 1, 2, 3]], 'corners': [[0, 1, 2, 3]], 'keys': None, 'points': [0, 1, 2, 3]}
        self.assertEqual(output_corners(info), [(0, 0), (1, 1), (2, 2), (3, 3)])

if __name__ == '__main__':
    unittest.main()
