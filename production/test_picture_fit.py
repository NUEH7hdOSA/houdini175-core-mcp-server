"""picture_fit: a head shape brought back to its pictures, only where it may move, with the best state returned."""
import json
import math
import unittest

import look_mesh
import picture_compare
import picture_fit
import picture_views
from compare_skinned import source_bytes
from test_picture_tools import Case


def head(jaw=0., nose=.018, rows=24, around=36, name='head'):
    """An egg with a nose; jaw: how much wider it is below the middle."""
    points, faces = [], []
    for i in range(rows + 1):
        a = math.pi * i / rows
        for k in range(around):
            b = 2 * math.pi * k / around
            x, y, z = math.sin(a) * math.sin(b), math.cos(a), math.sin(a) * math.cos(b)
            out = nose * math.exp(-(x * x + (y + .1) ** 2) / .03) if z > 0 else 0.
            points.append((.09 * x * (1 + jaw * math.exp(-((y + .5) / .3) ** 2)), 1.6 + .12 * y, .1 * z + out))
    for i in range(rows):
        for k in range(around):
            p, q = i * around + k, i * around + (k + 1) % around
            faces += [(p, p + around, q + around), (p, q + around, q)]
    return points, faces


def obj(points, faces):
    return ('\n'.join(['o head'] + ['v %r %r %r' % tuple(p) for p in points] + ['f %d %d %d' % tuple(v + 1 for v in f) for f in faces]) + '\n').encode()


class Tests(Case):
    def art(self, points, faces, views=('front', 'left')):
        out = []
        for name in views:
            model, view = look_mesh.Model(points, faces), look_mesh.View(*picture_views.direction(name))
            left, bottom, right, top = look_mesh.bounds(model, view)
            step = (top - bottom) / 300
            wide = int((right - left) / step) + 40
            d = look_mesh.Drawing(model, view, left - 20 * step, top + 20 * step, step, wide, 340)
            out.append(dict(self.put(name + '.png', picture_compare.encode(wide, [b''.join(b'\xb0\x90\x80' if t >= 0 else b'\xff\xff\xff' for t in d.face[r * wide:(r + 1) * wide]) for r in range(340)])), views=name))
        return out

    def fit(self, **args):
        return picture_fit.run(json.loads(json.dumps(args)), self.runs, self.folder)

    def points(self, reply):
        return look_mesh.load(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs)[0], 'a.obj').points

    def test_a_jaw_as_wide_as_drawn(self):
        true, faces = head(jaw=.14)
        reply = self.fit(model=self.put('a.obj', obj(*head())), pictures=self.art(true, faces), rounds=6, goal=.99, symmetry=True)
        front = reply['views'][0]['overlap']
        self.assertGreater(front[1], front[0] + .012)
        now = self.points(reply)
        width = lambda points: max(p[0] for p in points if abs(p[1] - 1.54) < .012)
        self.assertLess(abs(width(now) - width(true)), .35 * abs(width(head()[0]) - width(true)))
        mirrored = max(math.dist((-now[k][0],) + now[k][1:], now[k - k % 36 + (36 - k % 36) % 36]) for k in range(len(now)))
        self.assertLess(mirrored, 2e-4)
        self.assertLessEqual(reply['stretch'], .15)
        self.assertLess(len(json.dumps(picture_fit.compact(reply))), 900)

    def test_only_the_box_moves(self):
        true, faces = head(jaw=.14)
        low = {'low': [-1, 1, -1], 'high': [1, 1.56, 1]}
        reply = self.fit(model=self.put('a.obj', obj(*head())), pictures=self.art(true, faces, ('front',)), move={'box': low}, rounds=3)
        off = [math.dist(p, q) for p, q in zip(head()[0], self.points(reply)) if p[1] > 1.57]
        self.assertLess(max(off), 1e-6)

    def test_a_marked_place_goes_where_it_is_drawn(self):
        points, faces = head()
        pictures = self.art(points, faces)
        figures = picture_views.load_figures(picture_views.pictures_request(pictures), .06, self.runs, self.folder)
        drawn = {}
        for figure in figures:
            fit = picture_views.fit(figure, look_mesh.Model(points, faces))
            x, y, _ = fit.view.flat((.03, 1.646, .085))
            px, py = fit.to_picture(x, y)
            drawn[figure.name] = [px / figure.picture.width, py / figure.picture.height]
        reply = self.fit(model=self.put('a.obj', obj(points, faces)), pictures=pictures, landmarks=[{'name': 'eye', 'at': [.03, 1.64, .086], 'drawn': drawn}], rounds=5)
        before, after = reply['landmarks'][0]['off']
        self.assertGreater(before, .005)
        self.assertLess(after, .4 * before)
        self.assertGreater(min(v['overlap'][1] for v in reply['views']), .97)

    def test_what_already_fits_is_left_alone(self):
        points, faces = head()
        reply = self.fit(model=self.put('a.obj', obj(points, faces)), pictures=self.art(points, faces))
        self.assertEqual(reply['stopped'], 'goal_reached')
        self.assertNotIn('job', reply)
        self.assertEqual(reply['rounds'], [])

    def test_too_much_stretch_is_not_taken(self):
        true, faces = head(jaw=.5)
        reply = self.fit(model=self.put('a.obj', obj(*head())), pictures=self.art(true, faces, ('front',)), stretch=.03, rounds=4)
        self.assertEqual(reply['stopped'], 'stretch')
        self.assertLessEqual(reply.get('stretch', 0), .03)
        self.assertTrue(reply['not_met'])

    def test_refusals(self):
        points, faces = head()
        model, art = self.put('a.obj', obj(points, faces)), self.art(points, faces, ('front',))
        for path, extra in (('move', {'move': {}}), ('move.box', {'move': {'box': 1}}), ('move.meshes', {'move': {'meshes': ['tail']}}), ('rounds', {'rounds': 0}), ('symmetry', {'symmetry': 'x'}), ('', {'colour': 1})):
            self.refused(path, self.fit, model=model, pictures=art, **extra)


if __name__ == '__main__':
    unittest.main()
