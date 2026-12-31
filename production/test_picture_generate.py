"""picture_generate: one picture to more views or a 3D model.  A small stand-in takes the place of the image models."""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from unittest import mock

import compare_skinned as cs
import file_io
import generator_setup
import look_mesh
import picture_generate as pg
import turnaround_spec
from job_outputs import check_job_outputs, made_picture
from picture_compare import encode

try:
    import numpy as np
    import scipy  # noqa: F401
    import skimage  # noqa: F401
    import generator_worker as gw
except ImportError:
    np = None

HERE = os.path.dirname(os.path.abspath(__file__))
STAND_IN = r'''
import json, os, struct, sys, time
sys.path.insert(0, %r)
from picture_compare import encode
home, job = sys.argv[1:3]
request = json.load(open(os.path.join(job, 'REQUEST.json')))
def put(**state):
    with open(os.path.join(job, 'STATUS.json.new'), 'w') as out: json.dump(state, out)
    os.replace(os.path.join(job, 'STATUS.json.new'), os.path.join(job, 'STATUS.json'))
put(state='running', stage='drawing', step=1, steps=2, seconds=.1)
if request['seed'] == 1: sys.stdin.read()                       # goes on until it is ended
if request['seed'] == 2: put(state='failed', stage='error', seconds=1, reason='the GPU ran out of memory'); sys.exit(1)
if request['seed'] == 3: sys.exit(1)
if request['make'] == 'model':
    points = [(-1, 0, -1), (1, 0, -1), (0, 0, 1), (0, 2, 0)]
    faces = [(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)]
    if request['seed'] == 4: faces = [(0, 1, 9)]
    if request['seed'] == 5: faces = faces[1:]
    with open(os.path.join(job, 'points.bin'), 'wb') as out: out.write(struct.pack('<12f', *[c for p in points for c in p]))
    with open(os.path.join(job, 'triangles.bin'), 'wb') as out: out.write(struct.pack('<%%dI' %% (3 * len(faces)), *[v for f in faces for v in f]))
elif request['make'] == 'layers':
    names = ['fronthair', 'face']
    for name in ['sheet'] + names + (['normal' + n for n in names] if request['normals'] else []):
        side = {'sheet': 8, 'face': 400}.get(name, 12)
        with open(os.path.join(job, 'artifacts', 'export', name + '.png'), 'wb') as out: out.write(encode(side, [b'\xff' * 3 * (side // 4) + b'\x80\x40\xff' * (side // 2) + b'\xff' * 3 * (side // 4) if 1 < y < side - 2 else b'\xff' * 3 * side for y in range(side)]))
    put(state='made', stage='done', seconds=2, info={'layers': [{'name': 'fronthair', 'box': [0, 0, 300, 600], 'size': [12, 12]}, {'name': 'face', 'box': [100, 60, 200, 160], 'size': [400, 400]}], 'missing': ['tail'], 'whole': [60, 60, 240, 540]})
    sys.exit(0)
elif request['make'] == 'normals':
    with open(os.path.join(job, 'artifacts', 'export', 'normals.png'), 'wb') as out: out.write(encode(8, [b'\x80\x80\xff' * 8] * 8))
else:
    side, names = request['size'], [v['name'] for v in request['views'][:request.get('wanted')]]
    def tiles(count): return encode(side * count, [(b'\x80' * (3 * 100) + b'\x20\x60\xc0' * (side - 200) + b'\x80' * 300) * count if 50 < y < side - 50 else b'\x80' * (3 * side * count) for y in range(side)])
    for name in names + ['sheet'] + (['normal' + n for n in names] + ['sheetnormals'] if request['normals'] else []):
        with open(os.path.join(job, 'artifacts', 'export', name + '.png'), 'wb') as out: out.write(tiles(len(names) if name.startswith('sheet') and request['seed'] != 4 else 1))
put(state='made', stage='done', seconds=2, info={'device': 'cpu', 'drawn': request['seed'] != 6})
''' % HERE


def drawing(width=300, height=600, margin=60):
    """A dark figure on white."""
    row = b'\xff\xff\xff' * margin + b'\x30\x50\x70' * (width - 2 * margin) + b'\xff\xff\xff' * margin
    return encode(width, [row if margin <= y < height - margin else b'\xff' * 3 * width for y in range(height)])


class Ready(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(pg._end)
        self.runs, self.files, self.generator = (os.path.join(self.home, n) for n in ('runs', 'import', 'generator'))
        for folder in (self.runs, self.files, self.generator):
            os.mkdir(folder)
        worker = os.path.join(self.home, 'stand_in.py')
        with open(worker, 'w') as out:
            out.write(STAND_IN)
        for patch in (mock.patch.dict(os.environ, {pg.SETTING: self.generator}), mock.patch.object(pg, 'WORKER', worker),
                      mock.patch.object(generator_setup, 'python_of', lambda folder: sys.executable),
                      mock.patch.object(generator_setup, 'state', lambda folder: {'views': True, 'model': True, 'normals': True, 'layers': True})):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop('BOUNDED_MCP_EXPORT_DIR', None)
        self.picture = self.put('figure.png', drawing())

    def put(self, name, data):
        with open(os.path.join(self.files, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def run_it(self, **args):
        return pg.run(dict({'picture': self.picture, 'wait': 60}, **args), self.runs, self.files)

    def refused(self, where, **args):
        with self.assertRaises(cs.CompareRefused) as caught:
            self.run_it(**args)
        self.assertEqual(caught.exception.path, where)
        return str(caught.exception)


class RunTests(Ready):
    def test_a_model_reaches_picture_tools_and_sop_graph_job(self):
        reply = self.run_it(make='model', name='figure')
        self.assertEqual((reply['state'], reply['points'], reply['faces'], reply['open_edges'], reply['started_houdini']), ('done', 4, 4, 0, False))
        self.assertTrue(reply['_picture'].startswith(b'\x89PNG'))
        glb, obj = reply['files']
        data, _ = cs.source_bytes({'job': reply['job'], 'sha256': glb['sha256']}, 'model', self.runs)
        self.assertEqual(look_mesh.load(data, 'x').limits(), ([-1, 0, -1], [1, 2, 1]))
        node = {'id': 'm', 'type': 'job_output', 'params': {'job': reply['job'], 'sha256': obj['sha256'], 'format': 'obj', 'part': '', 'max_points': 10}}
        self.assertEqual(check_job_outputs({'nodes': [node]}, self.runs)[0]['points'], 4)
        again = pg.run({'job': reply['job']}, self.runs)
        self.assertEqual(again['files'], reply['files'])

    def test_normal_maps_reach_turnaround_body_by_name(self):
        reply = self.run_it(make='normals')
        self.assertEqual(made_picture(self.runs, reply['picture'])[1], reply['files'][0]['sha256'])
        reply = self.run_it(make='views', size=512, normals=True)
        self.assertEqual(len(reply['files']), 14)
        self.assertEqual(reply['turnaround'], {'sheet': 'job_%s_sheetnormals.png' % reply['job'], 'order': pg.AROUND})
        for name in (reply['turnaround']['sheet'], 'job_%s_normalturn315.png' % reply['job']):
            made_picture(self.runs, name)
        self.refused('normals', make='model', normals=True)
        self.refused('normals', make='views', normals=1)
        self.refused('guidance', make='normals', guidance=3)
        with mock.patch.object(generator_setup, 'state', lambda folder: {'views': True, 'model': True, 'normals': False, 'layers': False}):
            self.assertIn('--parts normals', self.refused('make', make='views', normals=True))

    def test_a_layer_goes_on_to_3d_in_its_place(self):
        reply = self.run_it(make='layers', normals=True)
        self.assertEqual((reply['layers'], reply['not_in_the_picture'], reply['whole']), (['fronthair', 'face'], ['tail'], [60, 60, 240, 540]))
        self.assertEqual([f['file'] for f in reply['files']], ['sheet.png', 'fronthair.png', 'normalfronthair.png', 'face.png', 'normalface.png'])
        face = reply['files'][3]
        self.assertEqual((face['box'], face['size']), ([100, 60, 200, 160], [400, 400]))
        made_picture(self.runs, 'job_%s_normalfronthair.png' % reply['job'])
        piece = self.run_it(make='model', picture={'job': reply['job'], 'sha256': face['sha256']})
        with open(os.path.join(self.runs, piece['job'], 'REQUEST.json')) as source:
            self.assertEqual(json.load(source)['place'], {'box': [100, 60, 200, 160], 'whole': [60, 60, 240, 540]})
        self.assertIn('size and place', piece['use'])
        mesh = {'job': piece['job'], 'sha256': piece['files'][0]['sha256']}
        deep = self.run_it(make='model', picture={'job': reply['job'], 'sha256': face['sha256']}, model=mesh)
        with open(os.path.join(self.runs, deep['job'], 'REQUEST.json')) as source:
            self.assertTrue(json.load(source)['beside'])
        self.assertIn('centred on 0', ' '.join(deep['warnings']))       # the stand-in of the worker finds no depth
        self.assertIn('piece', self.refused('model', make='model', model=mesh))
        self.refused('region', make='layers', region=[0, 0, 1, .5])
        self.refused('size', make='layers', size=512)
        self.refused('steps', make='layers', steps=10)

    def test_a_part_or_a_layer_keeps_its_place(self):
        reply = self.run_it(make='model', region=[.2, 0, .8, .4], name='head')
        with open(os.path.join(self.runs, reply['job'], 'REQUEST.json')) as source:
            self.assertEqual(json.load(source)['region'], [.2, 0, .8, .4])
        self.assertIn('depth (z) is not known', reply['use'])
        whole = self.put('whole.png', drawing())
        reply = self.run_it(make='model', whole=whole, name='skirt')
        self.assertTrue(os.path.isfile(os.path.join(self.runs, reply['job'], 'whole.png')))
        self.assertIn('same canvas', self.refused('whole', make='model', whole=self.put('other.png', drawing(200, 600))))
        self.refused('whole', make='views', whole=whole)
        for wrong in ([0, 0, 1], [.5, 0, .5, 1], [0, 0, 1, 2], [0, 0, 1, True], 'head'):
            self.refused('region', make='model', region=wrong)

    def test_views_reach_paint_by_name(self):
        reply = self.run_it(make='views', size=512)
        self.assertEqual([f['file'] for f in reply['files']], ['sheet.png'] + [n + '.png' for n in pg.AROUND.split('_')])
        self.assertEqual(reply['order'], pg.AROUND)
        self.assertRegex(reply['order'], turnaround_spec.ORDER)
        path, sha = made_picture(self.runs, reply['sheet'])
        self.assertEqual(sha, reply['files'][0]['sha256'])
        self.assertTrue(cs.source_bytes({'job': reply['job'], 'sha256': sha}, 'picture', self.runs)[0].startswith(b'\x89PNG'))
        paint = {'sheet': reply['sheet'], 'order': reply['order'], 'extra': '', 'front': '', 'side': '', 'back': '', 'left': '', 'right': ''}
        turnaround_spec.check_pictures(paint)
        graph = {'nodes': [], 'paint': paint, 'imports': [reply['sheet']]}
        file_io.check_imports_exist(graph, self.runs)       # no import folder is needed
        out = os.path.join(self.runs, 'c' * 32, 'artifacts')
        os.makedirs(out)
        with mock.patch('turnaround_build.build_turnarounds', return_value=[], create=True) if np else mock.patch.dict(sys.modules, {'turnaround_build': mock.Mock(build_turnarounds=lambda *a: [])}):
            self.assertEqual([r['sha256'] for r in file_io.copy_imports(mock.Mock(), graph, out)], [sha])
        with open(path, 'ab') as handle:
            handle.write(b'x')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            file_io.check_imports_exist(graph, self.runs)
        for name in ('job_%s_sheet.png' % ('d' * 32), 'job_%s_top.png' % reply['job']):
            with self.assertRaises(ValueError):
                made_picture(self.runs, name)
        with self.assertRaises(ValueError):
            turnaround_spec.check_pictures(dict(paint, sheet='job_x.png'))

    def test_views_of_a_mesh_come_with_what_each_pixel_shows(self):
        made = self.run_it(make='model')
        reply = self.run_it(make='views', model={'job': made['job'], 'sha256': made['files'][0]['sha256']}, size=512)
        self.assertEqual(reply['order'], pg.ON_MESH)
        block = dict({'sheet': '', 'side': '', 'order': 'front_side_back'}, **reply['paint'])
        turnaround_spec.check_pictures(block)
        self.assertRegex(block['extra'], turnaround_spec.EXTRA)
        self.assertEqual((block['front'], sorted(turnaround_spec.views_of(block))), ('figure.png', ['back', 'bottom', 'front', 'left', 'right', 'top']))
        self.assertEqual(pg._paint('a' * 32, ['front', 'top'], {'job': 'b' * 32})['front'], 'job_%s_front.png' % ('a' * 32))
        folder = os.path.join(self.runs, reply['job'])
        faces = pg._floats(folder, 'faces.bin', 'i')
        self.assertEqual(len(faces), 6 * 512 * 512)
        self.assertEqual(set(faces[5 * 512 * 512:]), {-1, 0})       # from below only the floor
        self.assertEqual(set(faces[4 * 512 * 512:5 * 512 * 512]), {-1, 1, 2, 3})

    def test_ten_views_keep_the_pictures_of_the_user(self):
        made = self.run_it(make='model')
        model, left = {'job': made['job'], 'sha256': made['files'][0]['sha256']}, self.put('left.png', drawing())
        reply = self.run_it(make='views', model=model, views=pg.TEN, own={'left': left}, size=512, normals=True)
        folder = os.path.join(self.runs, reply['job'])
        with open(os.path.join(folder, 'REQUEST.json')) as source:
            request = json.load(source)
        self.assertEqual((request['draw'], request['wanted'], request['own'], len(request['frames'])), ([0, 1, 2, 3, 4, 5], 10, ['front', 'left'], 10))
        self.assertTrue(request['front_is_picture'])
        self.assertTrue(all(os.path.isfile(os.path.join(folder, 'own_%s.png' % n)) for n in request['own']))
        self.assertEqual(len(pg._floats(folder, 'faces.bin', 'i')), 10 * 512 * 512)
        for block in (dict({'sheet': '', 'side': '', 'order': 'front_side_back'}, **reply['paint']), {'sheet': reply['turnaround']['sheet'], 'order': pg.TEN, 'extra': '', 'front': '', 'side': '', 'back': '', 'left': '', 'right': ''}):
            turnaround_spec.check_pictures(block)
            self.assertEqual(sorted(turnaround_spec.views_of(block)), sorted(pg.TEN.split('_')))
        start = reply['turnaround']['start']
        self.assertEqual(start, 'job_%s_model.obj' % made['job'])
        self.assertEqual(made_picture(self.runs, start)[1], made['files'][1]['sha256'])
        self.refused('own', make='views', own={'left': left})
        self.refused('own', make='views', model=model, own={'turn45': left})
        self.refused('views', make='views', views=pg.TEN)

    def test_pieces_stand_in_place_of_one_model(self):
        layers = self.run_it(make='layers')
        whole = self.run_it(make='model')
        pieces = []
        layer = next(f for f in layers['files'] if f['file'] == 'face.png')
        for name in ('skin', 'mask'):
            made = self.run_it(make='model', picture={'job': layers['job'], 'sha256': layer['sha256']}, name=name)
            pieces.append({'job': made['job'], 'sha256': made['files'][0]['sha256']})
        reply = self.run_it(make='views', parts=pieces, views='ten', size=512)
        self.assertEqual((reply['state'], reply['order']), ('done', pg.TEN))
        folder = os.path.join(self.runs, reply['job'])
        with open(os.path.join(folder, 'REQUEST.json')) as source:
            request = json.load(source)
        self.assertEqual([(p['triangles'], p['box']) for p in request['pieces']], [(4, [100, 60, 200, 160])] * 2)
        self.assertTrue(request['front_is_picture'])
        self.assertNotIn('parts', request)
        self.assertEqual(len(pg._floats(folder, 'piece_faces.bin', 'i')), 2 * 10 * 512 * 512)
        self.assertEqual(len(pg._floats(folder, 'triangles.bin', 'I')), 2 * 12)
        self.assertTrue(os.path.isfile(os.path.join(folder, 'piece_1.png')))
        one = {'job': whole['job'], 'sha256': whole['files'][0]['sha256']}
        self.assertIn('layer', self.refused('parts[1]', make='views', parts=[pieces[0], one]))
        self.refused('parts', make='views', parts=pieces[:1])
        self.refused('parts', make='views', parts=[pieces[0], pieces[0]])
        self.refused('parts', make='views', parts=pieces, model=one)
        self.refused('parts', make='model', parts=pieces)
        low = self.run_it(make='model', picture={'job': layers['job'], 'sha256': layer['sha256']}, height=.5)
        self.assertIn('height', self.refused('parts[1]', make='views', parts=[pieces[0], {'job': low['job'], 'sha256': low['files'][0]['sha256']}]))

    def test_a_part_gets_only_the_views_it_needs(self):
        made = self.run_it(make='model')
        model, half = {'job': made['job'], 'sha256': made['files'][0]['sha256']}, lambda a: math.radians(a) / 2
        reply = self.run_it(make='views', model=model, views='eye', size=512, normals=True, seed=6)
        self.assertEqual((reply['order'], reply['drawn']), (pg.PRESETS['eye'], False))
        self.assertEqual([f['file'] for f in reply['files']], ['sheet.png', 'front.png', 'turn30.png', 'turn330.png', 'sheetnormals.png', 'normalfront.png', 'normalturn30.png', 'normalturn330.png'])
        self.assertNotIn('turnaround', reply)                   # no side view: it could not tell the depth
        with open(os.path.join(self.runs, reply['job'], 'REQUEST.json')) as source:
            request = json.load(source)
        self.assertEqual(([v['name'] for v in request['views']], request['draw'], request['wanted'], request['own']),
                         (['front', 'turn30', 'turn330', 'left', 'back', 'right', 'top', 'bottom'], [0, 3, 4, 5, 6, 7], 3, ['front']))
        tilted = [0, 0, math.sin(half(20)), math.cos(half(20))]
        reply = self.run_it(make='views', model=model, views=['front', 'left', [0, 2 * math.sin(half(30.4)), 0, 2 * math.cos(half(30.4))], tilted, 'turn330down20'], size=512, normals=True)
        self.assertEqual(reply['order'], 'front_left_turn30_look1_turn330down20')
        for block in (reply['paint'], reply['turnaround']):
            block = dict({'sheet': '', 'side': '', 'back': '', 'right': '', 'order': 'front_side_back', 'symmetry': 0, 'form': 'body'}, **block)
            turnaround_spec.check(block)
            self.assertEqual(sorted(turnaround_spec.views_of(block)), ['front', 'left', 'turn30', 'turn330down20'])
        made_picture(self.runs, 'job_%s_normalturn330down20.png' % reply['job'])
        with open(os.path.join(self.runs, reply['job'], 'REQUEST.json')) as source:
            frames = json.load(source)['frames']
        self.assertAlmostEqual(frames[2]['right'][2], -math.sin(math.radians(30.4)))        # the exact turn, whatever the name says
        self.assertAlmostEqual(frames[3]['right'][1], math.sin(math.radians(20)))
        # the picture from a side alone
        self.assertNotIn('paint', self.run_it(make='views', model=dict(model), views='left', own={'front': self.put('f.png', drawing())}, size=512))
        for wrong in ('nose', 'side', 'front_front', 'turn90_left', '', [], [[0, 0, 0, 0]], [[0, 0, 1]], [[0, 0, 0, True]], ['front', [0, 0, 0, 5]], [5], 5, 'front_auto1', ['front_left'], [[0, 0, 0, float('nan')]]):
            self.refused('views', make='views', model=model, views=wrong)
        for wrong in ('six', 'hair', 'left', 'front_turn30up20', ['front', [0, .3, 0, .95]]):
            self.assertIn('make model first', self.refused('views', make='views', views=wrong))
        self.assertEqual(self.run_it(make='views', views='eye', size=512)['order'], pg.PRESETS['eye'])

    def test_a_quaternion_means_the_view_of_its_name(self):
        def turned(turn, up):
            a, b = math.radians(turn) / 2, -math.radians(up) / 2          # around y, after rising around x
            return [math.cos(a) * math.sin(b), math.sin(a) * math.cos(b), -math.sin(a) * math.sin(b), math.cos(a) * math.cos(b)]
        for name in ['front', 'left', 'back', 'right', 'top', 'bottom', 'turn30', 'turn200up35', 'turn330down20', 'turn90up10', 'turn0down45']:
            q = turned(*pg.pv.direction(name))
            for sign in (1, -1):
                self.assertEqual(pg.directions([[sign * v for v in q]])[0][0], name)
            plain, view = look_mesh.View(*pg.pv.direction(name)), pg._view(0, 0, q)
            for one, two in ((plain.right, view.right), (plain.up, view.up), (plain.towards, view.towards)):
                for a, b in zip(one, two):
                    self.assertAlmostEqual(a, b, places=9)
        self.assertEqual([n for n, _ in pg.directions([turned(40, 85), [0, 0, 1, 0], turned(0, 90)])], ['look1', 'look2', 'top'])
        for preset in pg.PRESETS.values():
            self.assertRegex(preset, turnaround_spec.ORDER)

    def test_it_goes_on_between_calls_and_can_be_ended(self):
        reply = self.run_it(make='model', seed=1, wait=1)
        self.assertEqual((reply['state'], reply['stage']), ('running', 'drawing'))
        self.assertIn('running already', self.refused('make', make='model'))
        process = pg.RUNNING['process']
        self.assertEqual(pg.run({'job': reply['job'], 'stop': True}, self.runs)['state'], 'stopped')
        self.assertIsNotNone(process.poll())
        with self.assertRaisesRegex(cs.CompareRefused, 'stopped'):
            pg.run({'job': reply['job']}, self.runs)

    def test_failures_are_told(self):
        self.assertIn('out of memory', self.refused('job', make='model', seed=2))
        self.assertIn('ended before', self.refused('job', make='model', seed=3))
        for make in ('model', 'views'):
            with self.assertRaisesRegex(ValueError, 'the generator left'):
                self.run_it(make=make, seed=4, size=512) if make == 'views' else self.run_it(make=make, seed=4)
        self.assertIn('edges are open', self.run_it(make='model', seed=5)['warnings'][-1])

    def test_doubtful_pictures_are_named(self):
        self.picture = self.put('small.png', drawing(150, 300, 20))
        self.assertIn('pixels high', self.run_it(make='model')['warnings'][0])
        row = (b'\xff' * 180 + b'\x30\x50\x70' * 200 + b'\xff' * 180) * 2
        self.picture = self.put('two.png', encode(640, [row if y > 60 else b'\xff' * 1920 for y in range(600)]))
        told = ' '.join(self.run_it(make='model')['warnings'])
        self.assertIn('touches the edge', told)
        self.assertIn('2 separate figures', told)
        self.picture = self.put('empty.png', encode(300, [b'\xff' * 900] * 300))
        self.refused('picture', make='model')

    def test_requests_are_checked(self):
        self.refused('make', make='film')
        self.refused('faces', make='views', faces=5000)
        self.refused('views', make='model', views='front_back')
        self.refused('views', make='views', views='front_top')
        self.refused('views', make='views', views='front_front')
        self.refused('size', make='views', size=1000)
        self.refused('guidance', make='model', guidance=0)
        self.refused('name', make='model', name='../x')
        self.refused('steps', make='model', steps=True)
        for wrong in ({'job': 'x'}, {'job': 'a' * 32, 'seed': 1}, {'job': 'a' * 32}, {}, []):
            with self.assertRaises(cs.CompareRefused):
                pg.run(wrong, self.runs)
        self.assertEqual([n for n in os.listdir(self.runs)], [])

    def test_without_a_generator_the_reply_says_what_to_do(self):
        with mock.patch.dict(os.environ, {pg.SETTING: ''}):
            self.assertIn('generator_setup.py', self.refused('make', make='model'))
            self.assertEqual(pg.generator()['state'], 'not_set_up')
        with mock.patch.dict(os.environ, {pg.SETTING: os.path.join(self.home, 'gone')}):
            self.assertEqual(pg.generator()['state'], 'not_found')
        with mock.patch.object(generator_setup, 'state', lambda folder: {'views': False, 'model': True}):
            self.assertIn('--parts views', self.refused('make', make='views'))
        with mock.patch.object(generator_setup, 'state', lambda folder: {'views': False, 'model': False}):
            self.assertEqual(pg.generator()['state'], 'incomplete')
        from server_status import _generator
        self.assertNotIn(self.generator, json.dumps(_generator()))

    def test_schema(self):
        schema = pg.tool_schema()
        self.assertEqual(set(schema['properties']), pg.KEYS | {'job', 'stop'})
        json.dumps(schema)
        self.assertTrue(re.match(schema['properties']['name']['pattern'], 'model'))


class SetupTests(unittest.TestCase):
    def test_state_needs_every_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.assertEqual(generator_setup.state(folder), {'views': False, 'model': False, 'normals': False, 'layers': False})
        with open(os.path.join(folder, generator_setup.READY), 'w') as out:
            json.dump({'parts': ['views', 'model']}, out)
        python = generator_setup.python_of(folder)
        os.makedirs(os.path.dirname(python))
        open(python, 'w').close()
        os.makedirs(os.path.join(folder, 'source', 'TripoSG'))
        self.assertEqual(generator_setup.state(folder)['model'], False)
        os.makedirs(os.path.join(folder, 'models', 'triposg'))
        self.assertEqual(generator_setup.state(folder), {'views': False, 'model': True, 'normals': False, 'layers': False})


@unittest.skipUnless(np, 'needs numpy, scipy and scikit-image, as in the generator folder')
class WorkerTests(unittest.TestCase):
    def ball(self, depth=6, start=4):
        return gw.field_surface(lambda p: .6 - np.linalg.norm(p - [.1, .2, 0], axis=1), depth, start)

    def test_the_surface_of_a_field_is_closed_and_in_place(self):
        points, triangles = self.ball()
        np.testing.assert_allclose(np.linalg.norm(points - [.1, .2, 0], axis=1), .6, atol=.002)
        edges = np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1)
        self.assertEqual(set(np.unique(edges, axis=0, return_counts=True)[1]), {2})
        same = gw.outward(points, triangles)
        a, b, c = (points[same[:, k]] for k in range(3))
        self.assertAlmostEqual(np.einsum('ij,ij->', a, np.cross(b, c)) / 6, 4 / 3 * math.pi * .6 ** 3, places=2)
        np.testing.assert_array_equal(same, gw.outward(points, triangles[:, ::-1]))

    def test_a_thin_part_is_followed_and_a_cut_shape_is_closed(self):
        points, triangles = gw.field_surface(lambda p: np.where((np.abs(p[:, 0]) < .05) & (np.abs(p[:, 1]) < .5), 1., -1.), 7, 5)
        self.assertGreater(np.ptp(points[:, 2]), 2.)        # reaches both ends of the space
        edges = np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]]), axis=1)
        self.assertEqual(set(np.unique(edges, axis=0, return_counts=True)[1]), {2})
        with self.assertRaises(gw.Refused):
            gw.field_surface(lambda p: -np.ones(len(p)), 5, 4)
        with self.assertRaisesRegex(gw.Refused, 'whole space'):     # a field with its signs the other way round
            gw.field_surface(lambda p: np.linalg.norm(p, axis=1) - .5, 5, 4)

    def test_a_thin_wave_is_found_as_if_every_place_was_asked(self):
        """Guessed values between the known places may not stand in for answers: they left gaps and ridges."""
        asked = []

        def field(p):
            asked.append(len(p))
            return (.004 - np.abs(p[:, 2] - .15 * np.sin(3 * p[:, 0]) * np.cos(2 * p[:, 1]))).clip(-.05, .05).astype(np.float32)
        points, _ = gw.field_surface(field, 7, 5)
        few = sum(asked)
        every, _ = gw.field_surface(field, 7, 7)
        self.assertEqual(len(points), len(every))
        self.assertLess(few, .2 * 129 ** 3)

    def test_a_shell_as_thin_as_a_cell_becomes_a_wall_without_slits(self):
        """A hollow head, open below: the outside stays, the wall grows inwards, a socket in front stays open."""
        def shell(p):
            r = np.linalg.norm(p, axis=1)
            field = np.maximum(.016 - np.abs(r - .7), .3 - np.linalg.norm(p - [0, 0, .75], axis=1))
            return np.where((p[:, 1] < -.55) | (np.linalg.norm(p - [0, 0, 1.0], axis=1) < .2), -.01, field).astype(np.float32)
        with mock.patch.object(gw, 'firm', lambda grid, reach: grid):
            torn = gw.field_surface(shell, 6, 6)
        points, triangles = gw.field_surface(shell, 6, 6)
        euler = lambda p, t: len(np.unique(t)) - .5 * len(t)
        self.assertEqual(euler(points, triangles), 2)           # one closed wall; without firm it has slits
        self.assertLess(euler(*torn), -100)
        radius = np.linalg.norm(points, axis=1)
        far = (points[:, 1] > -.4) & (points[:, 2] < .3)
        self.assertLess(radius[far].max(), .7 + 2 / 32.)
        self.assertGreater((radius[far] < .67).sum(), 100)
        self.assertGreater(np.linalg.norm(points - [0, 0, 1.0], axis=1).min(), .2 - 2 / 32.)
        flat = np.full((20, 20, 20), -1., np.float32)
        flat[3:17, 10, 3:17] = 1
        self.assertTrue((gw.firm(flat, 2) == flat).all())       # a sheet is no hollow
        skirt = flat.copy()
        skirt[3:17, :11, 3:17] = 1
        skirt[4:16, :10, 4:16] = -1
        made = gw.firm(skirt, 2) > 0
        self.assertEqual(made[10, :, 10].nonzero()[0].tolist(), [8, 9, 10])
        self.assertEqual(made[:, 4, 10].nonzero()[0].tolist(), [3, 4, 5, 14, 15, 16])       # still hollow

    def test_crumbs_go_and_the_rest_stands_on_the_ground(self):
        points, triangles = self.ball()
        more = np.concatenate([points, [[5, 5, 5], [5, 6, 5], [6, 5, 5]]])
        kept, faces, crumbs = gw.without_crumbs(more, np.concatenate([triangles, [[len(points), len(points) + 1, len(points) + 2]]]))
        self.assertEqual((len(kept), len(faces), crumbs), (len(points), len(triangles), 1))
        stood = gw.stood_up(kept, 1.7)
        np.testing.assert_allclose((stood.min(axis=0)[1], stood.max(axis=0)[1]), (0, 1.7), atol=1e-9)

    def test_normals_lie_on_the_picture_again(self):
        mask, colours = np.zeros((300, 200), np.float32), np.zeros((300, 200, 3), np.float32)
        mask[40:280, 60:130] = 1
        colours[40:280, 60:130, 0] = np.linspace(0, 1, 70)
        colours[40:280, 60:130, 1] = np.linspace(0, 1, 240)[:, None]
        back = gw.laid_back(gw.framed(mask, colours, 512, 1.), mask)
        self.assertEqual(back.shape, (300, 200, 3))
        inner = np.s_[45:275, 65:125]
        self.assertLess(np.abs(back[inner] - colours[inner])[..., :2].max(), .02)
        out = gw.as_picture(np.array([[[0, 0, 2.], [1, 0, -1], [.6, .8, 0]]]), np.array([[1, 1, 0]], np.float32))
        self.assertEqual(out[0, 0].tolist(), [128, 128, 255, 255])
        self.assertEqual(out[0, 1, 0], 255)
        self.assertEqual(out[0, 2].tolist(), [128, 128, 255, 0])

    def test_a_cut_out_knows_its_place_in_the_picture(self):
        self.assertEqual(gw.in_box((0, 10, 50, 100), (100, 100), [40, 20, 60, 60]), [40, 24, 50, 60])
        self.assertEqual(gw.around((10, 10, 30, 50), None, .5, (60, 100)), [0, 0, 40, 60])
        words = [tag for group in (gw.BODY, gw.HEAD) for tag, _ in group]
        files = [name for group in (gw.BODY, gw.HEAD) for _, name in group]
        self.assertEqual((len(set(words)), len(set(files))), (24, 24))
        self.assertTrue(all(re.match(r'^[a-z][a-z0-9]{0,9}\Z', name) for name in files))        # normal<name> still fits a picture name

    def test_a_layer_the_picture_does_not_show_is_left_out(self):
        mask, colours = np.ones((40, 40), np.float32), np.zeros((40, 40, 3), np.float32) + [.8, .2, .2]
        layer = np.zeros((80, 80, 4), np.float32)
        layer[20:60, 20:60] = .8, .25, .2, 1
        self.assertTrue(gw.shown_in(layer, mask, colours))
        layer[..., :3] = .5
        self.assertFalse(gw.shown_in(layer, mask, colours))
        self.assertLessEqual(gw.EXTRAS, set(name for group in (gw.BODY, gw.HEAD) for _, name in group))

    def test_a_layer_is_written_without_seams(self):
        job = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, job, True)
        os.makedirs(os.path.join(job, 'artifacts', 'export'))
        layer = np.zeros((60, 40, 4), np.float32)
        layer[10:50, 10:30] = 0, 0, 0, .5                   # a dark, half transparent edge
        layer[12:48, 12:28] = .8, .4, .2, 1
        layer[2, 2] = 1, 1, 1, 1                            # a crumb
        info = gw.write_layers(None, job, {'normals': False}, gw.Status(job), {'hair': (layer, [0, 0, 20, 30]), 'tail': (layer * 0, [0, 0, 20, 30])})
        self.assertEqual(info, {'layers': [{'name': 'hair', 'box': [0, 0, 20, 30], 'size': [40, 60]}], 'missing': ['tail']})
        from PIL import Image
        back = np.asarray(Image.open(os.path.join(job, 'artifacts', 'export', 'hair.png')))
        self.assertEqual((back[10, 10].tolist(), back[2, 2, 3]), ([204, 102, 51, 128], 0))
        drawn = gw.unsquared(np.ones((512, 512, 4), np.float32), (300, 200), (50, 40, 150, 280))
        self.assertEqual(drawn.shape[:2], (576, 384))       # the 240 pixels are drawn 460.8 high

    def test_a_piece_lands_where_the_picture_shows_it(self):
        mask = np.zeros((200, 100), np.float32)
        mask[20:180, 10:90] = 1                                 # 160 pixels are 1.6 m
        head = gw.within(mask, [.3, 0, .7, .25])
        self.assertEqual(gw.bounds(head), (30, 20, 70, 50))
        points, _ = self.ball()
        for part, low, high in ((gw.bounds(head), (-.2, None), (.2, None)), ((70, 100, 90, 160), (None, .2), (None, .8))):
            put = gw.in_place(points * [1, 1.1, 1.2], part, gw.bounds(mask), 1.6)
            for k in range(2):
                if low[k] is not None:
                    np.testing.assert_allclose((put[:, k].min(), put[:, k].max()), (low[k], high[k]), atol=1e-6)
            middle = (put.min(axis=0) + put.max(axis=0)) / 2
            np.testing.assert_allclose(middle, ((part[0] + part[2] - 100) / 200, 1.8 - (part[1] + part[3]) / 200, 0), atol=1e-6)
        with self.assertRaises(gw.Refused):
            gw.within(mask, [0, 0, .05, 1])

    def test_a_piece_gets_its_depth_from_the_whole_figure(self):
        points, triangles = self.ball()
        points = points - points.mean(axis=0)
        fringe = points * [.8, .4, .1] + [0, .5, 1.4]                        # hides a part of the face
        whole = np.concatenate([points + [0, 0, .3], fringe]), np.concatenate([triangles, triangles + len(points)])
        scale, shift = gw.depth_beside((points, triangles), whole)
        self.assertEqual(scale, 1)
        self.assertAlmostEqual(shift, .3, delta=.02)
        scale, shift = gw.depth_beside((points * [1, 1, 2] + [0, 0, 5], triangles), whole)          # made twice as deep as the figure shows it
        self.assertAlmostEqual(scale, .5, delta=.03)
        self.assertAlmostEqual(5 * scale + shift, .3, delta=.05)
        self.assertIsNone(gw.depth_beside((points + [5, 0, 0], triangles), whole))

    def test_what_the_image_model_notes_reaches_the_dictionary_of_the_caller(self):
        def copied(value):                                  # what accelerate does before a model that waits outside the GPU
            return dict((k, copied(v)) for k, v in value.items()) if isinstance(value, Mapping) else value

        def forward(sample, timestep, cross_attention_kwargs=None, **_):
            copied(cross_attention_kwargs)['cache_hidden_states']['layer'] = sample
        noted = {}
        with mock.patch.dict(sys.modules, {'torch': mock.Mock()}):
            gw.halved(forward)('seen', 0, cross_attention_kwargs={'cache_hidden_states': noted})
        self.assertEqual(noted, {'layer': 'seen'})

    def test_the_worker_ends_with_the_server_and_loads_libraries_meanwhile(self):
        code = ('import sys, threading, time; sys.path.insert(0, %r); import generator_worker as gw; '
                'threading.Thread(target=gw.end_with_server, daemon=True).start(); time.sleep(.3); import sqlite3, ctypes, ssl; print("loaded", flush=True); time.sleep(60)') % HERE
        child = subprocess.Popen([sys.executable, '-c', code], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(child.stdout.close)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), b'loaded')
        self.assertIsNone(child.poll())
        child.stdin.close()
        self.assertEqual(child.wait(20), 3)

    def test_touching_walls_are_parted(self):
        def boxes(*corners):
            points, faces = [], []
            for x, y, z in corners:
                n = len(points)
                points += [(x + a, y + b, z + c) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
                for q in ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)):
                    faces += [[n + q[0], n + q[1], n + q[2]], [n + q[0], n + q[2], n + q[3]]]
            points, same = np.unique(np.array(points, float), axis=0, return_inverse=True)
            return points, same.reshape(-1)[np.array(faces)]
        # two boxes share an edge, a third touches in one corner only
        points, triangles = boxes((0, 0, 0), (1, 1, 0), (2, 2, 1))
        triangles = gw.outward(points, triangles)
        fresh, faces = gw.parted(points, triangles)
        self.assertEqual((len(points), len(fresh)), (21, 24))
        np.testing.assert_array_equal(fresh[faces], points[triangles])
        self.assertEqual(gw.without_crumbs(fresh, faces, 1)[2], 3)          # three pieces now
        edges = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
        self.assertEqual(set(np.unique(edges, axis=0, return_counts=True)[1]), {2})
        whole = self.ball()
        self.assertEqual(len(gw.parted(*whole)[0]), len(whole[0]))

    def test_each_pixel_of_a_mesh_looks_at_the_viewer(self):
        """The server draws the frames, the worker reads them: both must mean the same directions."""
        points, triangles = self.ball(5, 4)
        triangles = gw.outward(points, triangles)
        points = points * 1.5 + [3, 1, -2]
        model = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()])
        names, side = pg.ON_MESH.split('_'), 48
        frames = pg._frames(model, [(n, None) for n in names], side)
        faces = np.array([look_mesh.Drawing(model, v, x, y, s, side, side).face for v, x, y, s in frames])
        control, shown = gw.surface_maps(points, triangles, faces, [{'left': x, 'top': y, 'step': s, 'right': v.right, 'up': v.up} for v, x, y, s in frames], side)
        self.assertAlmostEqual(shown.mean(), math.pi / 4 / pg.FRAME ** 2, delta=.03)
        for k, name in enumerate(names):
            towards = gw.towards(*pg.pv.direction(name))
            place, normal = control[k][:3, side // 2, side // 2] - .5, control[k][3:, side // 2, side // 2] * 2 - 1
            self.assertGreater(normal @ towards, .97, name)
            self.assertAlmostEqual(place @ towards, .5, delta=.03, msg=name)
        self.assertTrue((control[0][:, 0, 0] == .5).all())
        # in the picture from above, the front of the subject (-y there) is at the upper edge, as the model learned it
        row = np.flatnonzero(shown[4].any(axis=1))[0]
        self.assertLess(control[4][1, row, side // 2], .2)

    def test_a_mesh_carries_colours_to_the_views_between(self):
        points, triangles = self.ball(5, 4)
        triangles = gw.outward(points, triangles)
        points = points * [1, 1.2, .8] + [3, 1, -2]
        model = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()])
        names, side = pg.TEN.split('_'), 96
        looks = pg._frames(model, [(n, None) for n in names], side)
        frames = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in looks]
        maps, shown = gw.surface_maps(points, triangles, np.array([look_mesh.Drawing(model, v, x, y, s, side, side).face for v, x, y, s in looks]), frames, side)
        places = [m[:3].transpose(1, 2, 0) for m in maps]                   # each place in its own colour, so that a wrong place shows
        for k in range(6, 10):
            out, known = gw.carried(maps, shown, frames, dict(enumerate(places[:6])), k, (points.min(axis=0), points.max(axis=0)))
            self.assertGreater(known[shown[k]].mean(), .97)
            self.assertLess(np.abs(out - places[k])[known].mean(), .01)
            self.assertTrue((out[~shown[k]] == 1).all())

    def test_a_picture_that_does_not_fit_leaves_no_second_eye(self):
        points, triangles = self.ball(5, 4)
        triangles = gw.outward(points, triangles)
        model, side = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()]), 96
        looks = pg._frames(model, [(n, None) for n in ('front', 'left', 'top', 'turn45')], side)
        frames = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in looks]
        maps, shown = gw.surface_maps(points, triangles, np.array([look_mesh.Drawing(model, v, x, y, s, side, side).face for v, x, y, s in looks]), frames, side)
        hair, eye = np.float32([.7, .4, .3]), np.float32([.1, .6, .6])
        front, left, drawn = (np.zeros((side, side, 3), np.float32) + hair for _ in range(3))
        left[40:56, 14:26] = eye                                 # the front shows hair at this place
        drawn[:] = .5                                            # what the image model made up
        box, weights = (points.min(axis=0), points.max(axis=0)), {0: 12., 1: 4.}
        out, known = gw.carried(maps, shown, frames, {0: front, 1: left, 2: drawn}, 3, box, weights)
        self.assertGreater(known[shown[3]].mean(), .9)
        sides = shown[3] & (np.abs(np.arange(side) - side / 2)[:, None] < side / 3)              # the very top is seen from above alone
        self.assertLess(np.abs(out[sides] - hair).max(), .1)
        alone, _ = gw.carried(maps, shown, frames, {1: left}, 3, box, {1: 4.})      # nothing speaks against it
        self.assertGreater((np.abs(alone[shown[3]] - eye).max(axis=1) < .05).sum(), 20)

    def test_a_piece_keeps_the_colours_of_its_own_layer(self):
        from PIL import Image
        ball, triangles = self.ball(5, 4)
        triangles = gw.outward(ball, triangles)
        inner = (ball - ball.mean(axis=0)) * .6 + [0, -1, 2.]            # a face that looks out of the hair
        points, corners = np.concatenate([ball - ball.mean(axis=0), inner]), np.concatenate([triangles, triangles + len(ball)])
        whole = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in corners.tolist()])
        looks, side = pg._frames(whole, [(n, None) for n in ('front', 'left', 'turn45')], 96), 96
        frames = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in looks]
        drawn = lambda model: np.array([look_mesh.Drawing(model, v, x, y, s, side, side).face for v, x, y, s in looks], np.int32)
        faces, job = drawn(whole), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, job, True)
        pieces = [look_mesh.Model([tuple(p) for p in q.tolist()], [tuple(t) for t in triangles.tolist()]) for q in (points[:len(ball)], inner)]
        np.concatenate([drawn(piece) for piece in pieces]).astype('<i4').tofile(os.path.join(job, 'piece_faces.bin'))
        hair, skin = np.uint8([180, 100, 75, 255]), np.uint8([250, 220, 200, 255])
        for n, colour in enumerate((hair, skin)):
            Image.fromarray(np.zeros((40, 40, 4), np.uint8) + colour).save(os.path.join(job, 'piece_%d.png' % n))
        _, shown = gw.surface_maps(points, corners, faces, frames, side)
        left = np.zeros((side, side, 3), np.float32) + hair[:3] / np.float32(255)
        left[30:70, 20:60] = skin[:3] / np.float32(255)                  # skin where the mesh has hair
        request = {'size': side, 'frames': frames, 'views': [{'name': n} for n in ('front', 'left', 'turn45')],
                   'pieces': [{'triangles': len(triangles), 'box': [0, 0, 40, 40], 'whole': [5, 5, 35, 35]}, {'triangles': len(triangles), 'box': [10, 10, 30, 30], 'whole': [5, 5, 35, 35]}]}
        out = gw.carried_by_part(job, request, points, corners, faces, shown, {0: left, 1: left}, {0: 12., 1: 4.}, [2])[2]
        seen = faces[2].reshape(side, side)
        for mine, colour in (((seen >= 0) & (seen < len(triangles)), hair), (seen >= len(triangles), skin)):
            self.assertGreater(mine.sum(), 100)
            self.assertLess(np.abs(out[mine] - colour[:3] / 255.).max(), .02)
        self.assertTrue((out[seen < 0] == 1).all())

    def test_a_strand_keeps_its_colour_and_does_not_spread_it(self):
        mask, colours = np.zeros((60, 60), np.float32), np.ones((60, 60, 3), np.float32)
        mask[30:55, 10:50], colours[30:55, 10:50] = 1, [.7, .4, .3]
        mask[8:26, 30:32], colours[8:26, 30:32] = 1, [.6, .6, .6]
        out = gw.without_ground(mask, colours, 3)
        np.testing.assert_allclose(out[12, 30], [.6, .6, .6], atol=1e-6)
        np.testing.assert_allclose(out[12, 45], [.7, .4, .3], atol=1e-6)
        np.testing.assert_allclose(out[40, 5], [.7, .4, .3], atol=1e-6)

    def test_the_back_of_a_thin_body_is_not_taken_from_its_front(self):
        points, triangles = self.ball(5, 4)
        triangles = gw.outward(points, triangles)
        points = points * [1, 1, .2]
        model, side = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()]), 96
        looks = pg._frames(model, [(n, None) for n in ('front', 'back', 'bottom', 'turn170')], side)
        frames = [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in looks]
        maps, shown = gw.surface_maps(points, triangles, np.array([look_mesh.Drawing(model, v, x, y, s, side, side).face for v, x, y, s in looks]), frames, side)
        shirt, vest, grey = (np.zeros((side, side, 3), np.float32) + c for c in ([.9, .9, .8], [.1, .4, .4], [.5, .5, .5]))
        out, _ = gw.carried(maps, shown, frames, {0: shirt, 1: vest, 2: grey}, 3, (points.min(axis=0), points.max(axis=0)), {0: 12.})      # only the front is the user's
        self.assertGreater((np.abs(out[shown[3]] - vest[0, 0]).max(axis=1) < .05).mean(), .8)
        self.assertEqual((np.abs(out[shown[3]] - grey[0, 0]).max(axis=1) < .05).sum(), 0)

    def test_nothing_is_drawn_where_the_pictures_show_enough(self):
        from PIL import Image
        points, triangles = self.ball(5, 4)
        triangles = gw.outward(points, triangles)
        points = points * [1, 1, .3]                            # flat like an eye in its socket: the front shows nearly all of it
        model, side = look_mesh.Model([tuple(p) for p in points.tolist()], [tuple(t) for t in triangles.tolist()]), 96
        job, asked = tempfile.mkdtemp(), []
        self.addCleanup(shutil.rmtree, job, True)
        os.makedirs(os.path.join(job, 'artifacts', 'export'))
        points.astype('<f4').tofile(os.path.join(job, 'points.bin'))
        triangles.astype('<u4').tofile(os.path.join(job, 'triangles.bin'))
        for name in ('picture.png', 'own_front.png'):
            with open(os.path.join(job, name), 'wb') as out:
                out.write(drawing(300, 300))

        def draw(home, request, control, seen, status):
            asked.append(control.shape)
            return [Image.new('RGB', (side, side), (255, 0, 0))] * len(control)
        for names, wanted, drawn in ((pg.PRESETS['eye'], 3, False), ('front_turn30_back', 3, True)):
            names = names.split('_') + [n for n in pg.ON_MESH.split('_') if n not in names.split('_')]
            looks = pg._frames(model, [(n, None) for n in names], side)
            np.concatenate([np.array(look_mesh.Drawing(model, v, x, y, s, side, side).face, '<i4') for v, x, y, s in looks]).tofile(os.path.join(job, 'faces.bin'))
            request = {'size': side, 'views': [{'name': n} for n in names], 'wanted': wanted, 'draw': [names.index(n) for n in pg.ON_MESH.split('_')], 'mesh': True, 'own': ['front'], 'front_is_picture': True,
                       'frames': [{'left': x, 'top': y, 'step': s, 'right': list(v.right), 'up': list(v.up)} for v, x, y, s in looks], 'background_tolerance': .06, 'region': None, 'normals': True}
            with mock.patch.object(gw, 'draw_views', draw), mock.patch.object(gw, 'device', lambda: ('cpu', None)), mock.patch.dict(sys.modules, {'torch': mock.MagicMock()}), \
                    mock.patch.object(gw, 'normals_of', lambda home, squares, status: [np.zeros((side, side, 3), np.float32) + np.array([0, 0, 1], np.float32) for _ in squares]):
                self.assertEqual(gw.make_views('', job, request, mock.Mock())['drawn'], drawn)
            export = os.path.join(job, 'artifacts', 'export')
            self.assertEqual(Image.open(os.path.join(export, 'sheetnormals.png')).size, (side * wanted, side))
            middle = np.asarray(Image.open(os.path.join(export, 'turn30.png')))[side // 2, side // 2]
            self.assertLess(np.abs(middle[:3].astype(int) - [0x30, 0x50, 0x70]).max(), 6)       # in the colour of the picture
            self.assertFalse(os.path.exists(os.path.join(export, 'top.png')))
        self.assertEqual(asked, [(6, 6, side, side)])
        self.assertEqual(tuple(np.asarray(Image.open(os.path.join(export, 'back.png')))[side // 2, side // 2][:3]), (255, 0, 0))

    def test_ridges_of_a_torn_mesh_do_not_reach_the_normals(self):
        flat = np.zeros((200, 200, 3), np.float32) + [0, 0, 1]
        mesh = flat.copy()
        ridges = np.sign(np.arange(50) % 4 - 1.5)[None, :, None] * [.8, 0, 0]
        mesh[75:125, 75:125] = ridges + [0, 0, .6]
        mesh[:, :20] = [.6, 0, .8]                      # a whole side that leans is form, not damage
        out = gw.formed(flat, mesh, np.ones((200, 200), np.float32))
        self.assertLess(np.abs(out[80:120, 80:120, 0]).max(), .2)
        self.assertGreater(np.abs(mesh[80:120, 80:120, 0]).min(), .7)
        self.assertGreater(out[100, 5, 0], .5)

    def test_large_forms_come_from_the_mesh_and_small_ones_from_the_picture(self):
        y, x = np.mgrid[:200, :200]
        mask = np.ones((200, 200), np.float32)
        flat = np.zeros((200, 200, 3), np.float32) + [0, 0, 1]
        tilted = np.zeros((200, 200, 3), np.float32) + [.6, 0, .8]
        fine = flat + np.stack([.3 * np.sin(x / 2.), 0 * x, 0 * x], axis=2)
        out = gw.formed(fine, tilted, mask)
        self.assertAlmostEqual(out[60:140, 60:140, 0].mean(), .6, delta=.05)
        self.assertGreater(out[60:140, 60:140, 0].std(), .1)
        wide = gw.stretched(np.arange(12.).reshape(3, 4, 1), (1, 0, 3, 3), (10, 20, 30, 50), (60, 40))
        self.assertEqual((wide.shape, wide[0, 0, 0], wide[59, 39, 0]), ((60, 40, 1), wide[20, 10, 0], wide[49, 29, 0]))

    def test_direction_maps_point_to_the_viewer(self):
        maps = gw.direction_maps([(0, 0), (90, 0), (0, 90)], 4)
        self.assertEqual(maps.shape, (3, 6, 4, 4))
        np.testing.assert_allclose(maps[:, 3:, 0, 0] * 2 - 1, [[0, -1, 0], [1, 0, 0], [0, 0, 1]], atol=1e-6)

    def test_the_subject_is_cut_out_and_centred(self):
        pixels = np.full((200, 100, 4), 255, np.uint8)
        pixels[40:180, 30:60, :3] = 40
        pixels[90:110, 40:50, :3] = 255              # white inside the figure stays part of it
        pixels[60:64, 31:34, :3] = 255               # a gap near the outline does not
        mask, colours = gw.subject(pixels, .06)
        self.assertEqual(mask[61, 32], 0)
        self.assertGreater(mask[100, 45], .4)
        self.assertEqual((mask[10, 10], mask[60, 45]), (0, 1))
        try:
            import PIL  # noqa: F401
        except ImportError:
            return
        square = gw.framed(mask, colours, 100, .5)
        dark = np.argwhere(square[..., 0] < .3)
        np.testing.assert_allclose(dark.min(axis=0) + dark.max(axis=0), 99, atol=2)
        self.assertAlmostEqual(np.ptp(dark[:, 0]) + 1, 90, delta=2)
        loop = np.full((200, 200, 4), 255, np.uint8)
        loop[20:180, 20:180, :3] = 90
        loop[60:72, 23:35, :3] = 255                 # a loop of hair: in the very colour of the background
        loop[120:132, 23:35, :3] = 252               # white cloth: nearly
        mask, _ = gw.subject(loop, .06)
        self.assertEqual((mask[66, 29], mask[126, 29]), (0, 1))
        clear = np.zeros((50, 50, 4), np.uint8)
        clear[10:40, 10:40] = 255
        self.assertEqual(gw.subject(clear, .06)[0].sum(), 900)
        blurred = np.full((60, 60, 4), 255, np.uint8)
        blurred[20:40, 20:40, :3], blurred[20:40, 19, :3] = 55, 155
        mask, colours = gw.subject(blurred, .06)        # half background: half the share, but the colour of the inside
        self.assertAlmostEqual(mask[30, 19], .5, places=2)
        self.assertAlmostEqual(colours[30, 19, 0], 55 / 255, places=2)
        with self.assertRaises(gw.Refused):
            gw.subject(np.full((50, 50, 4), 255, np.uint8), .06)


if __name__ == '__main__':
    unittest.main()
