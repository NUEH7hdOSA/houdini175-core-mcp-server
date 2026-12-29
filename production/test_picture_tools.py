"""picture_compare and picture_trace on a figure of boxes: differences found where they were made, lines laid in space."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import glb_io
import look_mesh
import picture_compare
import picture_trace
import picture_views
from compare_skinned import CompareRefused

BOXES = {'trunk': ((-.2, .8, -.12), (.2, 1.5, .12)), 'head': ((-.1, 1.5, -.1), (.1, 1.8, .14)), 'leg_l': ((.03, 0., -.08), (.17, .8, .08)),
         'leg_r': ((-.17, 0., -.08), (-.03, .8, .08)), 'pack': ((-.12, 1., -.25), (.05, 1.4, -.12))}
SIDES = ((0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5))


def box(low, high):
    points = [tuple((high if i >> k & 1 else low)[k] for k in range(3)) for i in range(8)]
    return points, [t for a, b, c, d in SIDES for t in ((a, b, c), (a, c, d))]


def obj(boxes):
    lines, start = [], 1
    for name, (low, high) in boxes.items():
        points, triangles = box(low, high)
        lines += ['o ' + name] + ['v %f %f %f' % p for p in points] + ['f %d %d %d' % tuple(start + v for v in t) for t in triangles]
        start += len(points)
    return ('\n'.join(lines) + '\n').encode('ascii')


def glb(boxes, colours):
    meshes, materials = [], []
    for name, (low, high) in boxes.items():
        points, triangles = box(low, high)
        meshes.append({'name': name, 'world': None, 'skinned': False, 'positions': [c for p in points for c in p], 'normals': None, 'uvs': None,
                       'primitives': [{'indices': [v for t in triangles for v in t], 'material': len(materials)}], 'joints': None, 'weights': None, 'targets': []})
        materials.append({'name': name, 'base_color': list(colours.get(name, (.5, .5, .5))) + [1.], 'roughness': 1., 'metallic': 0.})
    return glb_io.write_glb({'joints': [], 'meshes': meshes, 'materials': materials, 'images': []})


STEP, WIDE, HIGH, TOP = .005, 200, 400, 1.9


def draw(data, name, turns):
    """A sheet of figures side by side, white behind them."""
    model, panels = look_mesh.load(data, name), []
    for turn, up in turns:
        d = look_mesh.Drawing(model, look_mesh.View(turn, up), -.5, TOP if up < 60 else 1., STEP, WIDE, HIGH)
        c = look_mesh.colours(d)
        panels.append([b''.join(bytes(int(v) for v in p) if p else b'\xff\xff\xff' for p in c[r * WIDE:(r + 1) * WIDE]) for r in range(HIGH)])
    return picture_compare.encode(WIDE * len(turns), [b''.join(p[r] for p in panels) for r in range(HIGH)])


class Case(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.folder, self.runs = os.path.join(self.root, 'in'), os.path.join(self.root, 'runs')
        os.makedirs(self.folder)
        os.makedirs(self.runs)

    def put(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def sheet(self, views='front_left_back_right', data=None, name='art.png'):
        turns = [picture_views.direction(v) for v in views.split('_')]
        return dict(self.put(name, draw(data or obj(BOXES), 'a.obj' if data is None else 'a.glb', turns)), views=views)

    def compare(self, **args):
        return picture_compare.run(json.loads(json.dumps(args)), self.runs, self.folder)

    def trace(self, **args):
        return picture_trace.run(json.loads(json.dumps(args)), self.runs, self.folder)

    def refused(self, path, call, **args):
        with self.assertRaises(CompareRefused) as caught:
            call(**args)
        self.assertEqual(caught.exception.path, path)


class CompareTests(Case):
    def test_the_same_figure_is_within_tolerance(self):
        reply = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=[self.sheet()])
        self.assertNotIn('_picture', reply)                 # numbers first, pictures when asked for
        reply = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=[self.sheet()], show=['front', 'left'])
        self.assertEqual(reply['image_views'], ['front', 'left'])
        self.assertTrue(reply['within_tolerance'], reply['views'])
        self.assertGreater(reply['overlap']['lowest'], .97)
        self.assertEqual([v['view'] for v in reply['views']], ['front', 'left', 'back', 'right'])
        self.assertEqual(reply['_picture'][:8], glb_io.PNG_SIGNATURE)
        self.assertFalse(reply['started_houdini'])

    def test_a_floor_line_under_the_figures(self):
        views = 'front_left_back_right'
        picture = look_mesh.Picture(draw(obj(BOXES), 'a.obj', [picture_views.direction(v) for v in views.split('_')]))
        wide, feet = picture.width, max(y for y, row in enumerate(picture.planes[0]) if min(row) < 250)
        rows = [bytearray(b for x in range(wide) for b in (p[y][x] for p in picture.planes[:3])) for y in range(picture.height)]
        for y in (feet + 1, feet + 2):
            rows[y][30:-30] = b'\x20' * (3 * wide - 60)
        art = dict(self.put('floor.png', picture_compare.encode(wide, [bytes(r) for r in rows])), views=views)
        reply = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=[art])
        self.assertGreater(reply['overlap']['lowest'], .97)

    def test_a_thin_leg_and_a_large_pack_are_found_where_they_are(self):
        wrong = dict(BOXES, leg_l=((.03, 0., -.08), (.12, .8, .08)), pack=((-.12, 1., -.31), (.05, 1.4, -.12)))
        reply = self.compare(model=self.put('a.obj', obj(wrong)), pictures=[self.sheet()])
        self.assertFalse(reply['within_tolerance'])
        views = dict((v['view'], v) for v in reply['views'])
        leg = views['front']['outline'][0]
        self.assertEqual((leg['only_in'], leg['mesh']), ('picture', 'leg_l'))
        self.assertAlmostEqual(leg['thickness'], .05, delta=.012)
        self.assertTrue(.08 < leg['at'][0] < .2 and 0 < leg['at'][1] < .8, leg)
        pack = views['left']['outline'][0]
        self.assertEqual((pack['only_in'], pack['mesh']), ('model', 'pack'))
        self.assertLess(pack['at'][2], -.2)

    def test_slanted_and_top_views(self):
        pictures = [self.sheet('turn30_turn330up20', name='b.png'), self.sheet('top', name='c.png')]
        reply = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=pictures)
        self.assertGreater(reply['overlap']['lowest'], .95)

    def test_colours_of_materials(self):
        right = dict(trunk=(.8, .1, .1), head=(.9, .7, .5), leg_l=(.1, .1, .5), leg_r=(.1, .1, .5), pack=(.2, .5, .2))
        art = self.sheet('front_back', glb(BOXES, right))
        same = self.compare(model=self.put('a.glb', glb(BOXES, right)), pictures=[art])
        self.assertTrue(same['within_tolerance'], same['views'])
        reply = self.compare(model=self.put('b.glb', glb(BOXES, dict(right, head=(.1, .8, .8)))), pictures=[art])
        place = reply['views'][0]['colour']['places'][0]
        self.assertEqual(place['mesh'], 'head')
        self.assertGreater(place['at'][1], 1.5)

    def test_only_some_meshes(self):
        art = self.sheet('front', glb({'head': BOXES['head']}, {}))
        reply = self.compare(model=dict(self.put('a.obj', obj(BOXES)), meshes=['head']), pictures=[art])
        self.assertGreater(reply['overlap']['lowest'], .97)
        self.assertAlmostEqual(reply['height'], .3, places=3)

    def test_close_up(self):
        reply = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=[self.sheet()], close_up={'view': 'left', 'center': [0, 1.6, 0], 'size': .4})
        self.assertIn('_picture', reply)
        self.assertTrue(os.path.isfile(os.path.join(self.runs, 'pages', os.path.basename(reply['image']))))

    def test_an_obj_may_have_as_many_faces_as_a_glb(self):
        side = 460
        lines = ['v %d %d 0' % (x, y) for y in range(side) for x in range(side)]
        lines += ['f %d %d %d %d' % (a, a + 1, a + side + 1, a + side) for y in range(side - 1) for a in range(y * side + 1, y * side + side)]
        self.assertEqual(len(look_mesh.load('\n'.join(lines).encode(), 'a.obj').triangles), 2 * (side - 1) ** 2)     # 421,362

    def test_a_large_model_is_drawn_once_and_found_alike(self):
        wrong = dict(BOXES, leg_l=((.03, 0., -.08), (.12, .8, .08)))
        args = {'model': self.put('a.obj', obj(wrong)), 'pictures': [self.sheet()]}
        exact, before = self.compare(**args), look_mesh.LARGE
        look_mesh.LARGE = 0
        try:
            fine = self.compare(show=['front'], **args)
        finally:
            look_mesh.LARGE = before
        for a, b in zip(exact['views'], fine['views']):
            self.assertAlmostEqual(a['overlap'], b['overlap'], delta=.012)
        a, b = exact['views'][0]['outline'][0], fine['views'][0]['outline'][0]
        self.assertEqual((a['only_in'], a['mesh']), (b['only_in'], b['mesh']))
        self.assertLess(math.dist(a['at'], b['at']), .03)
        self.assertAlmostEqual(a['thickness'], b['thickness'], delta=.008)

    def test_how_much_of_a_part_is_seen(self):
        boxes = dict(BOXES, ear=((.1, 1.6, -.03), (.12, 1.7, .03)), lock=((.13, 1.65, -.1), (.14, 1.8, .1)))
        # the picture shows the lower three quarters of the ear in the left view
        line = [self.sheet_at('left', p) for p in ((.12, 1.6, -.03), (.12, 1.6, .03), (.12, 1.675, .03), (.12, 1.675, -.03))]
        parts = [{'name': 'left ear', 'meshes': ['ear'], 'drawn': {'left': line}}, {'name': 'top', 'box': {'low': [-.2, 1.79, -.2], 'high': [.12, 1.9, .2]}}]
        reply = self.compare(model=self.put('a.obj', obj(boxes)), pictures=[self.sheet()], parts=parts)
        ear = dict((v['view'], v) for v in reply['parts'][0]['views'])
        self.assertAlmostEqual(ear['left']['visible'], .5, delta=.03)
        self.assertEqual(list(ear['left']['hidden_by']), ['lock'])
        self.assertAlmostEqual(ear['left']['drawn_visible'], .75, delta=.05)
        self.assertAlmostEqual(ear['left']['drawn_overlap'], .67, delta=.05)
        self.assertEqual(ear['right']['visible'], 0)
        self.assertEqual(list(ear['right']['hidden_by']), ['head'])
        self.assertEqual(reply['parts'][1]['views'], [])        # a flat top is edge-on from all four sides
        self.assertEqual(picture_compare.compact(reply)['parts']['left ear']['right'], 0)

    def sheet_at(self, view, p):
        x, y, _ = look_mesh.View(*picture_views.direction(view)).flat(p)
        return [((x + .5) / STEP + ('front', 'left', 'back', 'right').index(view) * WIDE) / (4 * WIDE), (TOP - y) / STEP / HIGH]

    def test_marked_places(self):
        there, mine = (.05, 1.7, .14), (.03, 1.68, .1)
        marks = [{'name': 'eye', 'at': list(mine), 'drawn': {'front': self.sheet_at('front', there), 'left': self.sheet_at('left', there)}},
                 {'name': 'flat', 'at': list(mine), 'drawn': {'front': self.sheet_at('front', there)}},
                 {'name': 'odd', 'at': list(mine), 'drawn': {'front': self.sheet_at('front', there), 'left': self.sheet_at('left', (.05, 1.6, .14))}}]
        eye, flat, odd = self.compare(model=self.put('a.obj', obj(BOXES)), pictures=[self.sheet()], landmarks=marks)['landmarks']
        self.assertLess(math.dist(eye['move'], (.02, .02, .04)), .006)
        self.assertLess(eye['views_disagree'], .005)
        self.assertAlmostEqual(flat['move'][2], 0, places=4)        # one view says nothing about the depth
        self.assertGreater(odd['views_disagree'], .04)

    def test_refusals(self):
        model, art = self.put('a.obj', obj(BOXES)), self.sheet()
        self.refused('pictures[0].views', self.compare, model=model, pictures=[dict(art, views='sideways')])
        self.refused('pictures', self.compare, model=model, pictures=[art, dict(art, views='front')])
        self.refused('model.meshes', self.compare, model=dict(model, meshes=['hat']), pictures=[art])
        ear = {'name': 'ear', 'meshes': ['head']}
        self.refused('parts[0]', self.compare, model=model, pictures=[art], parts=[{'name': 'ear'}])
        self.refused('parts[1].name', self.compare, model=model, pictures=[art], parts=[ear, ear])
        self.refused('parts[0].meshes', self.compare, model=model, pictures=[art], parts=[dict(ear, meshes=[])])
        self.refused('parts[0].drawn', self.compare, model=model, pictures=[art], parts=[dict(ear, drawn={'top': []})])
        self.refused('landmarks[0].drawn.front[0]', self.compare, model=model, pictures=[art], landmarks=[{'name': 'eye', 'at': [0, 1, 0], 'drawn': {'front': [2, 0]}}])
        self.refused('close_up.view', self.compare, model=model, pictures=[art], close_up={'view': 'top', 'center': [0, 1, 0], 'size': .4})
        with self.assertRaises(CompareRefused):
            self.compare(model=model, pictures=[dict(art, sha256='0' * 64)])
        jpeg = dict(self.put('j.png', b'\xff\xd8\xff\xe0' + b'0' * 64), views='front')
        self.refused('pictures[0]', self.compare, model=model, pictures=[jpeg])


class TraceTests(Case):
    def setUp(self):
        super().setUp()
        self.args = {'model': self.put('a.obj', obj(BOXES)), 'pictures': [self.sheet()]}

    def at(self, view, p):
        """Shares of the sheet where a place is seen."""
        x, y, _ = look_mesh.View(*picture_views.direction(view)).flat(p)
        panel = ('front', 'left', 'back', 'right').index(view)
        return [((x + .5) / STEP + panel * WIDE) / (4 * WIDE), (TOP - y) / STEP / HIGH]

    def test_a_line_on_the_surface(self):
        line = {'name': 'belt', 'view': 'front', 'points': [self.at('front', (-.15, 1.1, 0)), self.at('front', (.15, 1.1, 0))], 'count': 5, 'lift': .01}
        found = self.trace(lines=[line], **self.args)['lines'][0]
        self.assertEqual(len(found['path']), 5)
        for k, p in enumerate(found['path']):
            self.assertLess(math.dist(p, (-.15 + .075 * k, 1.1, .13)), .01)
        self.assertEqual(found['beside_the_model'], 0)

    def test_two_views_give_depth_beside_the_surface(self):
        truth = [(.12 + .05 * math.sin(k / 3.), 1.75 - .05 * k, -.05 + .1 * math.cos(k / 4.)) for k in range(13)]
        line = {'view': 'front', 'points': [self.at('front', p) for p in truth], 'count': 12,
                'also': {'view': 'left', 'points': [self.at('left', p) for p in truth[::2]]}}
        found = self.trace(lines=[line], **self.args)['lines'][0]
        self.assertLess(max(min(math.dist(p, q) for q in truth) for p in found['path']), .035)
        self.assertLess(math.dist(found['path'][0], truth[0]), .02)

    def test_places_of_a_close_up(self):
        close = {'center': [0, 1.65, 0], 'size': .4}
        found = self.trace(lines=[{'view': 'front', 'close_up': close, 'points': [[.5, .5]]}], **self.args)['lines'][0]
        self.assertLess(math.dist(found['path'][0], (0, 1.65, .14)), .01)

    def test_refusals(self):
        two = [[.1, .1], [.1, .2]]
        self.refused('lines[0].view', self.trace, lines=[{'view': 'top', 'points': two}], **self.args)
        self.refused('lines[0].points[1][0]', self.trace, lines=[{'view': 'front', 'points': [[.1, .1], [2, .1]]}], **self.args)
        self.refused('lines[0].also', self.trace, lines=[{'view': 'front', 'points': two, 'also': {'view': 'front', 'points': two}}], **self.args)
        self.refused('lines[0].also.view', self.trace, lines=[{'view': 'front', 'points': two, 'also': {'view': 'back', 'points': two}}], **self.args)


if __name__ == '__main__':
    unittest.main()
