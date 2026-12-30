"""mesh_untangle: crossings found, sides pushed apart, and the rest of the file unchanged."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import look_mesh
import mesh_edit
import mesh_untangle
from compare_skinned import CompareRefused, read_skinned, source_bytes


def legs(apart, sides=16, rings=33):
    """A closed tube bent to a U; legs of radius .1 whose middles lie 2 * apart from each other."""
    points, faces = [], []
    for i in range(rings):
        t = i / (rings - 1.)
        if t < .35 or t > .65:
            s = -1 if t < .5 else 1
            middle, way = (s * apart, 1 - min(t, 1 - t) / .35, 0.), (0., s, 0.)
        else:
            a = math.pi * (t - .35) / .3
            middle, way = (-apart * math.cos(a), -.2 * math.sin(a), 0.), mesh_edit.unit((apart * math.sin(a), -.2 * math.cos(a), 0.))
        across = (way[1], -way[0], 0.)
        for k in range(sides):
            b = 2 * math.pi * k / sides
            points.append((middle[0] + .1 * math.cos(b) * across[0], middle[1] + .1 * math.cos(b) * across[1] + 1e-3 * math.cos(b), .1 * math.sin(b)))
    for i in range(rings - 1):
        for k in range(sides):
            a, b = i * sides + k, i * sides + (k + 1) % sides
            faces += [(a, b, b + sides), (a, b + sides, a + sides)]
    for ring, turned in ((0, True), (rings - 1, False)):
        points.append(tuple(sum(points[ring * sides + k][n] for k in range(sides)) / sides for n in range(3)))
        for k in range(sides):
            a, b = ring * sides + k, ring * sides + (k + 1) % sides
            faces.append((len(points) - 1, b, a) if turned else (len(points) - 1, a, b))
    return points, faces


def obj(points, faces):
    return ('\n'.join(['# mine', 'mtllib a.mtl'] + ['v %r %r %r' % tuple(p) for p in points] + ['vt 0 0', 'vn 0 0 1'] + ['f ' + ' '.join('%d/1/1' % (v + 1) for v in f) for f in faces]) + '\n').encode()


class Tests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)

    def make(self, data, name='legs.obj', only=None, **args):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return mesh_untangle.run(json.loads(json.dumps(dict({'model': dict({'file': name, 'sha256': hashlib.sha256(data).hexdigest()}, **(only or {}))}, **args))), self.runs, self.folder)

    def written(self, reply):
        return source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs)[0]

    def test_legs_apart_have_nothing_to_find(self):
        reply = self.make(obj(*legs(.14)), fix=True)
        self.assertEqual((reply['crossings'], reply['regions'], 'job' in reply), (0, 0, False))

    def test_legs_in_each_other_are_found_and_parted(self):
        points, faces = legs(.085)
        reply = self.make(obj(points, faces))
        self.assertGreater(reply['crossings'], 50)
        self.assertAlmostEqual(reply['places'][0]['depth'], .03, delta=.012)
        self.assertLess(abs(reply['places'][0]['at'][0]), .02)
        self.assertNotIn('job', reply)
        reply = self.make(obj(points, faces), fix=True)
        self.assertEqual((reply['crossings_left'], reply['left']), (0, []))
        self.assertLess(reply['largest_move'], .05)
        data = self.written(reply)
        self.assertIn(b'mtllib a.mtl', data)
        self.assertIn(b'\nvn 0 0 1\n', data)             # the normals away from the change stay
        model = look_mesh.load(data, 'a.obj')
        self.assertEqual(model.triangles, look_mesh.load(obj(points, faces), 'a.obj').triangles)
        far = [math.dist(p, q) for p, q in zip(points, model.points) if abs(p[0]) > .16 and p[1] > .3]
        self.assertLess(max(far), .004)                 # the outer sides stay
        self.assertEqual(self.make(data, 'again.obj')['crossings'], 0)
        self.assertLess(len(json.dumps(mesh_untangle.compact(reply))), 400)

    def test_a_sheet_through_itself(self):
        n, points, faces = 30, [], []
        for i in range(n + 1):
            for j in range(n + 1):
                s = 2. * i / n
                x, z = (s, 0.) if s < .9 else (2 - s, .12) if s > 1.1 else (.9 + .1 * math.sin((s - .9) / .2 * math.pi), .06 - .06 * math.cos((s - .9) / .2 * math.pi))
                if s > 1.1:
                    z -= .18 * math.exp(-((x - .4) ** 2 + (j / n - .5) ** 2) / .02)
                points.append((x, 1. * j / n, z))
        for i in range(n):
            for j in range(n):
                a = i * (n + 1) + j
                faces += [(a, a + n + 1, a + n + 2), (a, a + n + 2, a + 1)]
        reply = self.make(obj(points, faces), fix=True, most=.15)
        self.assertGreater(reply['crossings'], 10)
        self.assertEqual(reply['crossings_left'], 0)

    def test_a_skinned_file_keeps_all_but_its_points(self):
        from test_character_rig import figure, glb
        import character_rig
        body = figure('a')
        with open(os.path.join(self.folder, 'body.glb'), 'wb') as out:
            out.write(glb({'body': body}))
        with open(os.path.join(self.folder, 'body.glb'), 'rb') as data:
            digest = hashlib.sha256(data.read()).hexdigest()
        rigged = character_rig.run({'parts': [{'name': 'body', 'file': 'body.glb', 'sha256': digest, 'bind': 'body'}]}, self.runs, self.folder)
        data = self.written(rigged)
        model = look_mesh.load(data, 'a.glb')
        points = [(x, y, z + (.03 if y > 1.5 else 0.)) for x, y, z in model.points]
        new, warnings = mesh_edit.write(data, model, points)
        self.assertEqual(warnings, [])
        for p, q in zip(points, look_mesh.load(new, 'a.glb').points):
            self.assertLess(math.dist(p, q), 1e-6)
        one, two = read_skinned(data, triangles=True), read_skinned(new, triangles=True)
        self.assertEqual(one['joints'], two['joints'])
        for key in ('UV', 'influences', 'triangles'):
            self.assertEqual(one['meshes']['body'][key], two['meshes']['body'][key])
        turned = [v for v in range(len(model.points)) if math.dist(one['meshes']['body']['N'][3 * v:3 * v + 3], two['meshes']['body']['N'][3 * v:3 * v + 3]) > 1e-4]
        self.assertTrue(turned and all(1.3 < points[v][1] < 1.7 for v in turned), [points[v] for v in turned][:4])
        self.assertIs(mesh_edit.write(data, model, model.points)[0], data)

    def test_a_node_that_is_scaled_and_turned(self):
        import glb_io
        points, faces = legs(.085)
        scene = {'joints': [], 'meshes': [{'name': 'legs', 'world': (0, 0, -2., 0, 0, 2., 0, 0, 2., 0, 0, 0, 1., 2., 3., 1.), 'skinned': False, 'positions': [v for p in points for v in p], 'normals': None, 'uvs': None,
                                           'primitives': [{'indices': [v for f in faces for v in f], 'material': None}], 'joints': None, 'weights': None, 'targets': []}], 'materials': [], 'images': []}
        data = glb_io.write_glb(scene)
        model = look_mesh.load(data, 'a.glb')
        there = [(x + .01, y, z) for x, y, z in model.points]
        for p, q in zip(there, look_mesh.load(mesh_edit.write(data, model, there)[0], 'a.glb').points):
            self.assertLess(math.dist(p, q), 1e-5)

    def test_refusals(self):
        data = obj(*legs(.14))
        for path, args in (('fix', {'fix': 1}), ('rounds', {'rounds': 0}), ('gap', {'gap': -1}), ('most', {'most': 0}), ('', {'depth': 1})):
            with self.assertRaises(CompareRefused) as caught:
                self.make(data, **args)
            self.assertEqual(caught.exception.path, path)
        with self.assertRaises(CompareRefused) as caught:
            self.make(data, only={'meshes': ['nothing']})
        self.assertEqual(caught.exception.path, 'model.meshes')


if __name__ == '__main__':
    unittest.main()
