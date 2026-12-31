"""model_look: both looks show the same places, light and normals are right, holes are holes, and the page holds the model it was given."""
import base64
import json
import re
import unittest
from unittest import mock

import glb_io
import look_mesh
import model_look
from measurement_report import decode
from number_arrays import unpacked
from test_picture_tools import BOXES, Case, glb, obj

RED, GREEN, BLUE = (200, 30, 30), (20, 180, 40), (30, 40, 210)


def rgba(rows):
    """PNG bytes of rows of (r, g, b, a)."""
    from contact_sheet import encode_rgba
    return encode_rgba(len(rows[0]), len(rows), [bytes(c for p in row for c in p) for row in rows])


def square(z, size=1., normals=None):
    points = [(-size, 0., z), (size, 0., z), (size, 2. * size, z), (-size, 2. * size, z)]
    return {'world': None, 'skinned': False, 'positions': [c for p in points for c in p], 'normals': normals and [c for _ in points for c in normals],
            'uvs': [0., 1., 1., 1., 1., 0., 0., 0.], 'primitives': [{'indices': [0, 1, 2, 0, 2, 3], 'material': 0}], 'joints': None, 'weights': None, 'targets': []}


def scene(image, mode='OPAQUE', normals=None):
    """A textured card in front of a green one."""
    front, back = dict(square(.5, normals=normals), name='card'), dict(square(0.), name='wall')
    back['primitives'] = [dict(back['primitives'][0], material=1)]
    return glb_io.write_glb({'joints': [], 'meshes': [front, back], 'images': [{'name': 'a', 'data': image}], 'materials': [
        {'name': 'card', 'base_color': [1., 1., 1., 1.], 'base_color_image': 0, 'alpha_mode': mode}, {'name': 'wall', 'base_color': [0., 1., 0., 1.]}]})


CARD = rgba([[RED + (255,), BLUE + (0,)], [BLUE + (255,), RED + (255,)]])      # as seen: upper left red, upper right a hole


class LookTests(Case):
    def look(self, **args):
        return model_look.run(json.loads(json.dumps(dict({'open': False}, **args))), self.runs, self.folder)

    def pixels(self, reply):
        width, height, (r, g, b, _) = decode(reply['_picture'], '')
        return width, height, lambda x, y: (r[y][x], g[y][x], b[y][x])

    def quarters(self, data, looks=('colour',)):
        """The colours in the middle of the four quarters: upper left, upper right, lower left, lower right."""
        reply = self.look(model=self.put('a.glb', data), views=['front'], looks=list(looks), height=200)
        width, height, at = self.pixels(reply)
        return [at(width * x // 4, height * y // 4) for y in (1, 3) for x in (1, 3)], reply

    def test_textures_lie_the_right_way_up(self):
        found, reply = self.quarters(scene(CARD))
        self.assertEqual(found, [RED, BLUE, BLUE, RED])
        self.assertEqual((reply['warnings'], reply['started_houdini']), ([], False))

    def test_what_lies_behind_a_hole_is_seen_in_every_look(self):
        for mode in ('MASK', 'BLEND'):
            self.assertEqual(self.quarters(scene(CARD, mode))[0], [RED, (0, 255, 0), BLUE, RED])
        model = look_mesh.load(scene(CARD, 'MASK'), 'a.glb')
        near = look_mesh.Drawing(model, look_mesh.View(0), -1., 2., .02, 100, 100)
        self.assertEqual([round(near.near[25 * 100 + x], 6) for x in (25, 75)], [.5, 0.])

    def test_rows_show_the_same_places(self):
        reply = self.look(model=self.put('a.glb', glb(BOXES, {'head': (1., 0., 0.)})), views=['front', 'left'], looks=['colour', 'clay', 'facets', 'lit'], height=200)
        width, height, at = self.pixels(reply)
        row = (height - 30) // 4
        shown = [[[at(x, y + n * (row + 10)) != (255, 255, 255) for x in range(width)] for y in range(row)] for n in range(4)]
        self.assertTrue(any(map(any, shown[0])))
        self.assertTrue(shown[0] == shown[1] == shown[2] == shown[3])
        self.assertEqual((reply['columns'], reply['rows']), (['front', 'left'], ['colour', 'clay', 'facets', 'lit']))

    def test_clay_takes_the_normals_of_the_file_and_facets_do_not(self):
        plain, tilted = scene(CARD), scene(CARD, normals=(.8, 0., .6))
        clay = [self.quarters(data, ['clay'])[0][0] for data in (plain, tilted)]
        self.assertEqual(clay[0][0] > clay[1][0], True)          # turned away from a light from the left
        self.assertEqual(self.quarters(tilted, ['facets'])[0][0], clay[0])

    def test_normals_follow_scale_and_mirroring(self):
        size = .5 ** .5
        mesh = {'N': [size, size, 0.], 'skinned': False, 'world': (2., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1.)}
        n = look_mesh._normals(mesh, {})[0]
        self.assertAlmostEqual(n[1] / n[0], 2., places=6)       # across a surface that became twice as wide
        self.assertEqual(look_mesh._normals(dict(mesh, N=[0., 0., 0.]), {})[0], (0., 0., 0.))

    def test_close_up_and_parts(self):
        source = self.put('a.obj', obj(BOXES))
        reply = self.look(model=source, views=['front'], close_up={'center': [0, 1.65, 0], 'size': .1}, height=150)
        width, height, at = self.pixels(reply)
        self.assertEqual((width, height), (150, 310))
        self.assertNotIn((255, 255, 255), [at(x, y) for x in (0, 149) for y in (0, 149)])
        self.assertIn('no colours', reply['warnings'][0])
        self.assertIn('shows nothing', self.look(model=source, looks=['clay'], close_up={'center': [9, 9, 9], 'size': .1})['warnings'][0])
        self.assertEqual(self.look(model=dict(source, meshes=['head']))['low'], [-.1, 1.5, -.1])

    def test_wide_models_stay_within_the_picture(self):
        wide = obj({'bar': ((-10, 0, 0), (10, .1, .1))})
        self.assertLessEqual(self.pixels(self.look(model=self.put('w.obj', wide), height=1000))[0], model_look.WIDEST)

    def test_the_page_holds_the_model(self):
        data = scene(CARD, 'MASK', (0., 0., 1.))
        with mock.patch('webbrowser.open', return_value=True) as browser:
            reply = self.look(model=self.put('a.glb', data), page=True, open=True, height=120)
        self.assertTrue(reply['opened'])
        self.assertIn(reply['page'].split('/')[-1], browser.call_args[0][0])
        with open(self.runs + '/pages/' + reply['page'].split('/')[-1], encoding='utf-8') as stream:
            text = stream.read()
        self.assertNotRegex(text, r'(?:src|href)="http')
        held = json.loads(re.search(r'<script type="application/json" id="look">(.*?)</script>', text, re.S).group(1))
        self.assertEqual(base64.b64decode(held['images'][0].split(',')[1]), CARD)
        self.assertEqual([(held['names'][g['mesh']], g['start'], g['count'], g['image']) for g in held['groups']], [('card', 0, 2, 0), ('wall', 2, 2, None)])
        self.assertAlmostEqual(held['groups'][0]['cut'], 128 / 255.)
        model, points, corners = look_mesh.load(data, 'a.glb'), unpacked(held['points'], 'f'), unpacked(held['triangles'], 'I')
        self.assertEqual([tuple(points[3 * v:3 * v + 3]) for v in corners], [model.points[v] for t in model.triangles for v in t])
        self.assertEqual(held['light'], list(model_look.KEY_LIGHT))

    def test_a_jpeg_is_named_and_kept_for_the_page(self):
        data = scene(b'\xff\xd8\xff\xe0' + bytes(20))
        reply = self.look(model=self.put('a.glb', data), views=['front'], height=120)
        self.assertIn('JPEG', reply['warnings'][0])
        self.assertTrue(model_look.page_data('a', look_mesh.load(data, 'a.glb'), {})['images'][0].startswith('data:image/jpeg'))

    def test_refusals(self):
        source = self.put('a.obj', obj(BOXES))
        for path, args in (('views', {'views': ['front', 'front']}), ('views', {'views': ['side']}), ('views', {'views': [3]}), ('looks', {'looks': ['clay', 'wire']}), ('looks', {'looks': []}),
                           ('close_up', {'close_up': {'center': [0, 0, 0]}}), ('close_up.size', {'close_up': {'center': [0, 0, 0], 'size': None}}), ('height', {'height': 5000}),
                           ('page', {'page': 1}), ('', {'pictures': []}), ('model.meshes', {'model': dict(source, meshes=['wing'])})):
            with self.subTest(path=path, args=args):
                self.refused(path, self.look, **dict({'model': source}, **args))
        with mock.patch.object(model_look, 'MAX_PAGE_FACES', 3):
            self.refused('page', self.look, model=source, page=True)


if __name__ == '__main__':
    unittest.main()
