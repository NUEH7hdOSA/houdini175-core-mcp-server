"""eyes and combine of variation_check: does an eye close alone and with other expressions, do lids and iris keep their form."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import glb_io
import variation_check as vc
from compare_skinned import CompareRefused
from reply_text import compact
from test_variation_check import mesh


def grid(x0, x1, y0, y1, z, n=6):
    P = [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * k / n, z) for k in range(n + 1) for i in range(n + 1)]
    T = [t for k in range(n) for i in range(n) for a in (k * (n + 1) + i,) for t in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1))]
    return P, T


def moves(P, chosen, way):
    return [c for p in P for c in (way(p) if chosen(p) else (0., 0., 0.))]


def face():
    """An eye 30 x 20 mm behind an opening of the same size; the upper lid is a sheet whose lower edge comes down."""
    eye, et = grid(-.02, .02, -.012, .012, 0.)
    iris, it = grid(-.005, .005, -.005, .005, .0005)
    lid, lt = grid(-.015, .015, .01, .02, .002)
    skin, st = list(lid), list(lt)
    for box in ((-.03, -.015, -.03, .03), (.015, .03, -.03, .03), (-.015, .015, .02, .03), (-.015, .015, -.03, -.01)):
        p, t = grid(*box, z=.002)
        st += [tuple(v + len(skin) for v in f) for f in t]
        skin += p
    edge = lambda p: abs(p[0]) < .0151 and .0099 < p[1] < .0201 and p[1] < .0199
    down = lambda size: lambda p: (0., -size * (.02 - p[1]) / .01, 0.)
    joints = [{'name': 'head', 'parent': None, 'world': glb_io.IDENTITY}]
    return glb_io.write_glb({'joints': joints, 'meshes': [
        mesh('eye', eye, et), mesh('iris', iris, it, [('wide_eye', [c for p in iris for c in (p[0] * .5, 0., 0.)]), ('look', [.004, 0., 0.] * len(iris))]),
        mesh('face', skin, st, [('blink', moves(skin, edge, down(.0205))), ('happy', moves(skin, edge, down(-.004))), ('laugh', moves(skin, edge, down(.0205))),
                                ('puff', moves(skin, edge, lambda p: (0., 0., .003)))])]})


EYE = {'name': 'left', 'eye': {'meshes': ['eye']}, 'iris': {'meshes': ['iris']}, 'skin': {'meshes': ['face']}, 'closed_by': ['blink', 'laugh']}


class EyeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        data = face()
        with open(os.path.join(self.folder, 'face.glb'), 'wb') as out:
            out.write(data)
        self.base = {'file': 'face.glb', 'sha256': hashlib.sha256(data).hexdigest()}

    def rows(self, eye=None, **args):
        self.reply = vc.run(json.loads(json.dumps(dict({'base': self.base, 'eyes': [dict(EYE, **(eye or {}))]}, **args))), self.folder, self.folder)
        json.dumps(self.reply, allow_nan=False)
        return dict((r['expression'], r) for r in self.reply['rows'])

    def test_a_blink_closes_alone_and_stays_open_with_a_smile(self):
        rows = self.rows(expressions={'blink': True, 'happy': True, 'puff': True}, combine={'each': ['blink'], 'with': ['happy', 'puff', 'blink']})
        self.assertEqual(list(rows), ['blink', 'happy', 'puff', 'blink + happy', 'blink + puff'])
        alone = rows['blink']['eyes'][0]
        self.assertTrue(alone['ok'], alone)
        self.assertEqual((alone['closed'], alone['visible'], alone['iris']), (True, 0, 'hidden'))
        self.assertTrue(rows['happy']['ok'])
        self.assertNotIn('closed', rows['happy']['eyes'][0])
        both = rows['blink + happy']['eyes'][0]
        self.assertEqual(both['problems'], ['still_open'])
        self.assertAlmostEqual(both['height'], .0035, delta=.0004)
        self.assertLess(both['at'][1], -.0055)
        out = rows['blink + puff']['eyes'][0]
        self.assertEqual(out['problems'], ['lid_too_far_forward'])
        self.assertAlmostEqual(out['lid_depth_change'], .003, places=5)
        self.assertEqual(out['lid_against'], 'blink alone')
        short = compact(self.reply, vc.compact)
        self.assertEqual([b['state'] for b in short['bad']], ['base + blink + happy', 'base + blink + puff'])
        self.assertEqual(short['bad'][0]['left']['problems'], ['still_open'])

    def test_two_closing_morphs_together_are_named(self):
        rows = self.rows(expressions={'blink': True, 'laugh': True, 'half': {'blink': .5}}, combine={'each': ['blink'], 'with': ['laugh']})
        self.assertEqual(rows['blink + laugh']['eyes'][0]['closed_more_than_once'], 2)
        self.assertNotIn('closed', rows['half']['eyes'][0])
        self.assertAlmostEqual(rows['half']['eyes'][0]['visible'], .49, delta=.03)

    def test_the_iris_may_move_but_not_change_its_shape(self):
        rows = self.rows(expressions={'look': True, 'wide_eye': True})
        self.assertTrue(rows['look']['ok'])
        self.assertEqual(rows['wide_eye']['eyes'][0]['problems'], ['iris_deformed'])
        self.assertAlmostEqual(rows['wide_eye']['eyes'][0]['iris']['longest'], 1.5, places=3)
        self.assertTrue(self.rows({'stretch': .6}, expressions={'wide_eye': True})['wide_eye']['ok'])

    def test_a_part_that_fails_alone_is_named(self):
        rows = self.rows(expressions={'wide_eye': True, 'happy': True}, combine={'each': ['happy'], 'with': ['wide_eye']})
        self.assertEqual(rows['happy + wide_eye']['parts_that_fail_alone'], ['wide_eye'])

    def test_a_hole_where_the_painted_eye_was_shows_no_lid(self):
        from eye_view import Eye
        P = [(0., 0., 0.), (.01, 0., 0.), (0., .01, 0.), (-1., -1., -.2), (1., -1., -.2), (0., 1., -.2), (-1., -1., .001), (1., -1., .001), (0., 1., .001)]
        spec = {'name': 'e', 'closed_by': ['blink'], 'front': (0., 0., 1.), 'open': .01, 'depth': .001, 'stretch': .1}
        eye = Eye([(0, 1, 2), (3, 4, 5), (6, 7, 8)], P[:6] + [(9., 9., 9.)] * 3, spec, [0], [1, 2], [])
        gone = P[:2] + [(.005, 1e-7, 0.)]
        found = eye.check(gone + P[3:], {'blink': 1.}, lambda m: ('alone', gone + P[3:6] + [(9., 9., 9.)] * 3))
        self.assertEqual((found['ok'], found['lid_depth_change']), (True, 0))

    def test_refusals(self):
        for path, eye, args in (('eyes[0].closed_by', {'closed_by': ['wink']}, {}), ('eyes[0].eye', {'front': [0, 0, -1], 'skin': {'meshes': ['face', 'iris']}, 'eye': {'meshes': ['eye'], 'box': {'low': [-1, -1, -1], 'high': [1, 1, 1]}},
                                                                                               'iris': {'meshes': ['nose']}}, {}),
                                ('combine.with', {}, {'combine': {'each': ['blink'], 'with': ['sad']}}), ('eyes[0].front', {'front': [0, 0, 0]}, {})):
            with self.assertRaises(CompareRefused) as caught:
                self.rows(eye, **dict({'expressions': {'blink': True}}, **args))
            if path != 'eyes[0].eye':
                self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
