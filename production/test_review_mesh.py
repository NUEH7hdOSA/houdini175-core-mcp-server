import math
import unittest

import review_mesh as rm


def grid(n=8, size=1., height=lambda x, z: 0.):
    points = [(size * (x / n - .5), height(x / n - .5, z / n - .5), size * (z / n - .5)) for z in range(n + 1) for x in range(n + 1)]
    faces = [(z * (n + 1) + x, (z + 1) * (n + 1) + x, (z + 1) * (n + 1) + x + 1, z * (n + 1) + x + 1) for z in range(n) for x in range(n)]
    return points, faces


def cube(c=(0., 0., 0.), s=1., base=0):
    p = [tuple(c[k] + s * ((i >> k & 1) - .5) for k in range(3)) for i in range(8)]
    f = [(0, 4, 6, 2), (1, 3, 7, 5), (0, 1, 5, 4), (2, 6, 7, 3), (0, 2, 3, 1), (4, 5, 7, 6)]
    return p, [tuple(i + base for i in q) for q in f]


def obj(points, faces):
    return ('\n'.join(['v %r %r %r' % tuple(p) for p in points] + ['f ' + ' '.join(str(i + 1) for i in f) for f in faces])).encode()


class MeshTests(unittest.TestCase):
    def setUp(self):
        p, f = cube()
        q, g = cube((3., 0., 0.), 1., 8)
        self.two = rm.Mesh(p + q, f + g)

    def test_normals_point_outwards(self):
        for n, c in zip(self.two.normals[:6], self.two.centres[:6]):
            self.assertAlmostEqual(rm.dot(n, rm.unit(c)), 1.)

    def test_nearest_matches_brute_force(self):
        points, faces = grid(12, 2., lambda x, z: .3 * math.sin(7 * x) * math.cos(5 * z))
        mesh = rm.Mesh(points, faces)
        for i in range(60):
            place = (math.sin(i * 1.7) * 1.6, math.cos(i * 2.3) * .8, math.sin(i * .9 + 1) * 1.6)
            best = min(rm.distance(rm.on_triangle(place, *mesh.corners(n, k))[0], place)
                       for n in range(len(faces)) for k in range(2))
            found = mesh.nearest(place)
            self.assertAlmostEqual(found['distance'], best, places=9)
            again = mesh.place(found['face'], found['triangle'], found['weights'])
            self.assertLess(rm.distance(again, found['at']), 1e-9)

    def test_nearest_far_outside_and_by_direction(self):
        self.assertAlmostEqual(self.two.nearest((-50., 0., 0.))['distance'], 49.5)
        # just under the top of the cube, looking down: the bottom face counts, not the closer top
        self.assertEqual(self.two.nearest((0., .45, 0.), (0., -1., 0.))['at'][1], -.5)
        points, faces = grid(2)
        self.assertIsNone(rm.Mesh(points, faces).nearest((0., 0., 0.), (0., -1., 0.)))

    def test_picking(self):
        self.assertEqual(self.two.piece(0), set(range(6)))
        self.assertEqual(self.two.smooth(0, 30), {0})
        self.assertEqual(self.two.smooth(0, 95), set(range(6)))
        self.assertEqual(self.two.inside(lambda p: p[0] > 1), set(range(6, 12)))

    def test_split_corners_hold_together(self):
        points, faces = cube()
        loose = rm.Mesh([points[i] for f in faces for i in f], [tuple(range(4 * n, 4 * n + 4)) for n in range(6)])
        self.assertEqual(loose.piece(2), set(range(6)))

    def test_spread_stops_in_the_fold(self):
        # a valley: two slopes that meet at x = 0; one seed high on each side, one much closer to the fold
        points, faces = grid(20, 2., lambda x, z: 2 * abs(x))
        mesh = rm.Mesh(points, faces)
        a, b = mesh.nearest((-.9, .9, 0.))['face'], mesh.nearest((.2, .2, 0.))['face']
        given = mesh.spread([('left', a), ('right', b)])
        self.assertEqual(len(given), 400)
        wrong = [n for n, key in given.items() if (mesh.centres[n][0] < 0) != (key == 'left')]
        self.assertEqual(wrong, [])

    def test_ranges(self):
        self.assertEqual(rm.to_ranges({5, 1, 2, 3}), [[1, 3], [5, 1]])
        self.assertEqual(rm.from_ranges([[1, 3], [5, 1]], 6), {1, 2, 3, 5})
        for bad in ([[5, 2]], [[-1, 1]], [[0, 0]], [[True, 1]], 'x', [[1]]):
            with self.assertRaises(rm.MeshError):
                rm.from_ranges(bad, 6)

    def test_marks_follow_a_moved_mesh_by_number(self):
        points, faces = grid(8)
        old = rm.Mesh(points, faces)
        new = rm.Mesh([(x + 5, y + 3 * x, z) for x, y, z in points], faces)
        found = old.nearest((.3, .1, .2))
        place, how, far = rm.move_place(old, new, found, rm.same_faces(old, new))
        self.assertEqual(how, 'ok')
        self.assertAlmostEqual(place['at'][0], 5.3)
        self.assertAlmostEqual(place['at'][1], .9)

    def test_marks_on_another_mesh_go_to_the_nearest_surface_or_are_lost(self):
        old = rm.Mesh(*grid(8))
        finer = rm.Mesh(*grid(13))
        found = old.nearest((.3, .1, .2))
        self.assertEqual(rm.move_place(old, finer, found, False)[1], 'ok')
        self.assertNotIn(None, rm.face_map(old, finer, False))
        away = rm.Mesh([(x + 9, y, z) for x, y, z in grid(13)[0]], grid(13)[1])
        self.assertEqual(rm.move_place(old, away, found, False)[1], 'lost')
        self.assertEqual(set(rm.face_map(old, away, False)), {None})

    def test_readers_and_reference(self):
        points, faces = cube()
        mesh = rm.read_obj(b'# x\nvt 0 0\no body\n' + obj(points, faces))
        self.assertEqual(mesh.faces, faces)
        self.assertEqual(mesh.names, ['body'])
        self.assertEqual(rm.read_obj(b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3//1 -2//1 -1//1\n').faces, [(0, 1, 2)])
        for bad in (b'v 0 0 0\nf 1 2 3', b'v 0 0\n', b'v a b c\n', b'', b'v 0 0 0\nv nan 0 0\nv 0 1 0\nf 1 2 3'):
            with self.assertRaises(rm.MeshError):
                rm.read_obj(bad)
        labels = [None, 'a', 'a', 'b', None, None]
        text = rm.reference_obj(mesh, labels)
        again, names = rm.read_reference(text)
        self.assertEqual((again.faces, again.points, names), (faces, points, labels))
        self.assertIn(b'g a\nf 2 4 8 6\nf 1 2 6 5\ng b\n', text)

    def test_glb(self):
        import glb_io
        flat = [c for p in cube()[0] for c in p]
        tri = [i for f in cube()[1] for i in (f[0], f[1], f[2], f[0], f[2], f[3])]
        move = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 2., 0., 0., 1.)
        mesh = {'world': None, 'skinned': False, 'positions': flat, 'normals': None, 'uvs': None, 'indices': tri, 'targets': []}
        data = glb_io.write_glb({'joints': [], 'meshes': [dict(mesh, name='a'), dict(mesh, name='b', world=move)]})
        read = rm.read_glb(data)
        self.assertEqual((len(read.faces), read.names, read.objects[-1]), (24, ['a', 'b'], 1))
        self.assertAlmostEqual(read.high[0], 2.5)


if __name__ == '__main__':
    unittest.main()
