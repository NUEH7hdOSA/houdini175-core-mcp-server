"""mesh_deform: a region moves, all the rest of the file stays, and a part goes to Houdini and back."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import glb_io
import job_outputs
import look_mesh
import mesh_deform
import mesh_edit
import schema
from compare_skinned import CompareRefused, read_skinned, source_bytes


def sheet(n=20, lift=0.):
    """A flat square of 1 m, normal up."""
    points = [(i / n, lift, j / n) for i in range(n + 1) for j in range(n + 1)]
    faces = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            faces += [(a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1)]
    return points, faces


def cube():
    """A cube whose corners are stored once per side, with hard normals."""
    points, normals, faces = [], [], []
    for axis in range(3):
        for side in (0, 1):
            n = [0., 0., 0.]
            n[axis] = 2. * side - 1
            u, v = [k for k in range(3) if k != axis]
            row = []
            for a, b in ((0, 0), (1, 0), (1, 1), (0, 1)):
                p = [0., 0., 0.]
                p[axis], p[u], p[v] = float(side), float(a), float(b)
                row.append(len(points))
                points.append(tuple(p))
                normals.append(tuple(n))
            if mesh_edit.cross([b - a for a, b in zip(points[row[0]], points[row[1]])], [b - a for a, b in zip(points[row[0]], points[row[2]])])[axis] * n[axis] < 0:
                row.reverse()
            faces += [(row[0], row[1], row[2]), (row[0], row[2], row[3])]
    return points, normals, faces


def glb(*meshes, joints=()):
    """meshes: (name, points, normals, faces, more entries)"""
    out = []
    for name, points, normals, faces, more in meshes:
        out.append(dict({'name': name, 'world': (1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1.), 'skinned': False, 'positions': [c for p in points for c in p],
                         'normals': [c for p in normals for c in p], 'uvs': [c for p in points for c in (p[0], p[2])], 'primitives': [{'indices': [v for f in faces for v in f], 'material': None}],
                         'joints': None, 'weights': None, 'targets': []}, **more))
    return glb_io.write_glb({'joints': list(joints), 'meshes': out, 'materials': [], 'images': []})


def obj(points, faces, normal=None):
    end = '//1' if normal else ''
    return ('\n'.join(['# mine', 'mtllib a.mtl', 'o one'] + ['v %r %r %r' % tuple(p) for p in points] + (['vn %g %g %g' % normal] if normal else []) + ['usemtl red']
                      + ['f ' + ' '.join('%d%s' % (v + 1, end) for v in f) for f in faces]) + '\n').encode()


class Tests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)

    def make(self, data, **args):
        name = 'a.glb' if data[:4] == b'glTF' else 'a.obj'
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return mesh_deform.run(json.loads(json.dumps(dict(args, model={'file': name, 'sha256': hashlib.sha256(data).hexdigest()}))), self.runs, self.folder)

    def written(self, reply):
        return source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs)[0]

    def points(self, reply):
        data = self.written(reply)
        return look_mesh.load(data, 'a.glb' if data[:4] == b'glTF' else 'a.obj').points

    def refused(self, path, data, **args):
        with self.assertRaises(CompareRefused) as caught:
            self.make(data, **args)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def finished_job(self, data):
        """What a sop_graph_job leaves behind."""
        job = hashlib.md5(data).hexdigest()
        os.makedirs(os.path.join(self.runs, job, 'artifacts'))
        with open(os.path.join(self.runs, job, 'PROCESS.json'), 'w') as out:
            json.dump({'sop_readback_verified': True}, out)
        with open(os.path.join(self.runs, job, 'artifacts', 'geometry.obj'), 'wb') as out:
            out.write(data)
        return {'job': job, 'sha256': hashlib.sha256(data).hexdigest()}

    def test_a_sphere_of_a_sheet_moves_softly(self):
        points, faces = sheet()
        data = obj(points, faces, (0, 1, 0))
        reply = self.make(data, edits=[{'do': 'move', 'by': [0, .05, 0], 'region': {'sphere': {'center': [.5, 0, .5], 'radius': .3}}}])
        new = self.points(reply)
        for p, q in zip(points, new):
            far = math.dist(p, (.5, 0, .5))
            if far > .3:
                self.assertEqual(p, q)
            elif far < .14:
                self.assertAlmostEqual(q[1], .05, places=9)
            else:
                self.assertTrue(0 <= q[1] <= .05)
        self.assertEqual((reply['largest_move'], reply['turned_faces'], reply['warnings']), (.05, 0, []))
        self.assertEqual(reply['checked']['same'], ['faces', 'uv', 'all_other_lines'])
        text = self.written(reply)
        self.assertIn(b'usemtl red', text)
        self.assertLess(len(json.dumps(mesh_deform.compact(reply))), 700)
        # faces out of reach keep their line and normal, the slope gets new ones that fit
        self.assertIn(b'\nf 1//1 2//1 23//1\n', text)
        lines = text.splitlines()
        normals = [tuple(float(c) for c in l.split()[1:]) for l in lines if l.startswith(b'vn ')]
        self.assertGreater(len(normals), 20)
        slopes = {}
        for t in look_mesh.load(text, 'a.obj').triangles:
            n = mesh_deform._slope(t, new)
            for v in t:
                slopes[v] = tuple(a + b for a, b in zip(slopes.get(v, (0, 0, 0)), n))
        for l in lines:
            if l.startswith(b'f '):
                for corner in l.split()[1:]:
                    v, _, n = corner.split(b'/')
                    self.assertLess(math.dist(normals[int(n) - 1], mesh_edit.unit(slopes[int(v) - 1])), 1e-4)

    def test_a_hard_cut_warns_and_a_fade_does_not(self):
        data = obj(*sheet())
        region = {'box': {'low': [.3, -1, .3], 'high': [.7, 1, .7]}, 'fade': 0}
        self.assertIn('step', self.make(data, edits=[{'do': 'move', 'by': [0, .1, 0], 'region': region}])['warnings'][0])

    def test_seams_stay_closed_and_hard_edges_hard(self):
        points, normals, faces = cube()
        data = glb(('cube', points, normals, faces, {}))
        reply = self.make(data, edits=[{'do': 'rotate', 'axis': 'y', 'angle': 90, 'region': {'meshes': ['cube']}}])
        mesh = read_skinned(self.written(reply), triangles=True)['meshes']['cube']
        for v, (p, n) in enumerate(zip(points, normals)):
            self.assertLess(math.dist(mesh['P'][3 * v:3 * v + 3], (p[2], p[1], 1 - p[0])), 1e-6)
            self.assertLess(math.dist(mesh['N'][3 * v:3 * v + 3], (n[2], n[1], -n[0])), 1e-6)
        # one stored point named: its twins at the same corner come along
        reply = self.make(data, edits=[{'do': 'move', 'by': [-.2, 0, 0], 'region': {'points': {'cube': [[0, 0]]}}}])
        self.assertEqual(reply['moved_points'], 3)
        self.assertEqual(sum(math.dist(p, (-.2, 0, 0)) < 1e-6 for p in self.points(reply)), 3)

    def test_two_meshes_and_a_seed(self):
        points, faces = sheet(4)
        twice = points + [(x + 3, y, z) for x, y, z in points]
        data = glb(('floor', points, [(0, 1, 0)] * 25, faces, {}), ('roof', [(x, y + .1, z) for x, y, z in twice], [(0, 1, 0)] * 50, faces + [tuple(v + 25 for v in f) for f in faces], {}))
        listed = self.make(data)
        self.assertEqual([(m['name'], m['points'], m['triangles']) for m in listed['meshes']], [('floor', 25, 32), ('roof', 50, 64)])
        self.assertNotIn('job', listed)
        reply = self.make(data, edits=[{'do': 'move', 'by': [0, 1, 0], 'region': {'meshes': ['roof'], 'seed': [3, .1, 0]}}])
        new = self.points(reply)
        self.assertEqual([v for v in range(75) if new[v][1] > .5], list(range(50, 75)))
        self.assertEqual(reply['checked']['points_that_stayed'], 50)
        self.assertEqual(self.make(data, edits=[{'do': 'move', 'by': [0, 1, 0], 'region': {'points': {'roof': [[0, 24]]}}}])['moved_points'], 25)

    def test_hold_scale_inflate_smooth(self):
        points, faces = sheet()
        bumpy = [(x, .02 * ((v * 7) % 3), z) for v, (x, _, z) in enumerate(points)]
        half = {'box': {'low': [-1, -1, -1], 'high': [2, 1, 2]}}
        reply = self.make(obj(bumpy, faces), edits=[{'do': 'smooth', 'times': 5, 'region': half}], hold=[{'box': {'low': [-1, -1, -1], 'high': [.5, 1, 2]}}])
        new = self.points(reply)
        self.assertTrue(all(p == q for p, q in zip(bumpy, new) if p[0] <= .5))
        self.assertLess(max(q[1] for q in new if .6 < q[0] < 1), .031)
        up = self.points(self.make(obj(points, faces), edits=[{'do': 'inflate', 'by': .1, 'region': half}]))
        self.assertTrue(all(abs(p[1] - .1) < 1e-8 for p in up))
        big = self.points(self.make(obj(points, faces), edits=[{'do': 'scale', 'by': [2, 1, 1], 'pivot': [0, 0, 0], 'region': half}]))
        self.assertAlmostEqual(max(p[0] for p in big), 2.)
        self.refused('edits[0]', obj(points, faces), edits=[{'do': 'inflate', 'by': .1, 'region': half}], hold=[half])

    def test_a_skinned_file_keeps_weights_morphs_and_bones(self):
        from test_character_rig import figure, glb as figure_glb
        import character_rig
        with open(os.path.join(self.folder, 'body.glb'), 'wb') as out:
            out.write(figure_glb({'body': figure('a')}))
        with open(os.path.join(self.folder, 'body.glb'), 'rb') as data:
            digest = hashlib.sha256(data.read()).hexdigest()
        data = self.written(character_rig.run({'parts': [{'name': 'body', 'file': 'body.glb', 'sha256': digest, 'bind': 'body'}]}, self.runs, self.folder))
        one = read_skinned(data, triangles=True)
        bone = max(one['joints'], key=lambda j: one['joints'][j]['world'][13])
        reply = self.make(data, edits=[{'do': 'move', 'by': [0, 0, .02], 'region': {'bones': [bone]}}])
        two = read_skinned(self.written(reply), triangles=True)
        self.assertEqual(set(reply['checked']['same']), {'faces', 'uv_colours_and_weights', 'morphs', 'materials', 'animations', 'bones'})
        self.assertEqual(one['joints'], two['joints'])
        a, b = one['meshes']['body'], two['meshes']['body']
        self.assertEqual(a['influences'], b['influences'])
        old, new = look_mesh.load(data, 'a.glb').points, self.points(reply)
        for v, pairs in enumerate(a['influences']):
            self.assertAlmostEqual(new[v][2] - old[v][2], .02 * pairs.get(bone, 0.) / sum(pairs.values()), delta=2e-5)
        self.assertIn('head', self.refused('edits[0].region.bones', data, edits=[{'do': 'move', 'by': [0, 0, 1], 'region': {'bones': ['nobody']}}]).lower())

    def test_a_check_that_fails_keeps_nothing(self):
        points, faces = sheet(4)
        data = glb(('floor', points, [(0, 1, 0)] * 25, faces, {}))
        model = look_mesh.load(data, 'a.glb')
        goal = [(x, y + .1, z) if v == 12 else (x, y, z) for v, (x, y, z) in enumerate(model.points)]
        new, _ = mesh_edit.write(data, model, goal)
        self.assertEqual(mesh_deform.proof(data, new, model, goal, {12})['points_that_stayed'], 24)
        with self.assertRaises(CompareRefused):
            mesh_deform.proof(data, new, model, goal, set())
        with self.assertRaises(CompareRefused):
            mesh_deform.proof(data, new, model, model.points, {12})
        other = glb(('floor', points, [(0, 1, 0)] * 25, faces[::-1], {}))
        with self.assertRaises(CompareRefused) as caught:
            mesh_deform.proof(data, other, model, model.points, set())
        self.assertIn('faces', str(caught.exception))
        text = obj(points, faces)
        with self.assertRaises(CompareRefused):
            mesh_deform.proof(text, text.replace(b'usemtl red', b'usemtl blue'), look_mesh.load(text, 'a.obj'), points, set())

    def test_a_part_goes_to_houdini_and_back(self):
        points, normals, faces = cube()
        flat, more = sheet()
        data = glb(('floor', flat, [(0, 1, 0)] * len(flat), more, {}), ('cube', points, normals, faces, {}))
        taken = self.make(data, take={'box': {'low': [.19, -1, .19], 'high': [.81, .5, .81]}, 'meshes': ['floor']})
        self.assertEqual((taken['part_points'], taken['part_faces'], taken['warnings']), (169, 288, []))
        part = {'job': taken['job'], 'sha256': taken['sha256']}
        text = self.written(taken)
        record = job_outputs.obj_record(self.runs, taken['job'], taken['sha256'])      # job_output reads it
        self.assertEqual(record['points'], 169)
        self.assertEqual(job_outputs.worker_source(os.path.join(self.runs, 'f' * 32, 'artifacts'), taken['job'], taken['sha256'], form='obj'), record['path'])
        # Houdini rounds, starts faces at another corner, and here lifts one place
        small = look_mesh.load(text, 'p.obj')
        at = next(v for v, p in enumerate(small.points) if math.dist(p, (.5, 0, .5)) < 1e-6)
        shaped = [(x, y + (.03 if v == at else 0.), z) for v, (x, y, z) in enumerate(small.points)]
        lines = ['# File exported', 'g'] + ['v %.6g %.6g %.6g' % (x + 1e-7, y, z) for x, y, z in shaped] + ['f %d %d %d' % (b + 1, c + 1, a + 1) for a, b, c in small.triangles]
        result = self.finished_job(('\n'.join(lines) + '\n').encode())
        reply = self.make(data, edits=[{'do': 'put_back', 'part': part, 'result': result}])
        self.assertEqual((reply['moved_points'], reply['largest_move']), (1, .03))
        new, old = self.points(reply), look_mesh.load(data, 'a.glb').points
        self.assertEqual([v for v in range(len(old)) if old[v] != new[v]], [10 * 21 + 10])
        # everything lifted: the border shows a step, a fade takes it away
        lifted = self.finished_job(text.replace(b'v ', b'v ').replace(b' 0 ', b' 0.1 '))
        self.assertIn('step', self.make(data, edits=[{'do': 'put_back', 'part': part, 'result': lifted}])['warnings'][0])
        soft = self.make(data, edits=[{'do': 'put_back', 'part': part, 'result': lifted, 'fade': .3}])
        self.assertLess(soft['moved_points'], 169)
        # refusals
        fewer = self.finished_job(b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
        self.assertIn('no remesh', self.refused('edits[0].result', data, edits=[{'do': 'put_back', 'part': part, 'result': fewer}]))
        self.refused('edits[0].part', obj(points, faces), edits=[{'do': 'put_back', 'part': part, 'result': result}])
        self.refused('edits[0].part', data, edits=[{'do': 'put_back', 'part': result, 'result': result}])

    def test_refusals(self):
        data = obj(*sheet(4))
        move = {'do': 'move', 'by': [0, 1, 0], 'region': {'meshes': ['one']}}
        for path, args in (('', {'other': 1}), ('edits', {'edits': []}), ('hold', {'hold': [{'meshes': ['one']}]}), ('take', {'take': {'meshes': ['one']}, 'edits': [move]}),
                           ('edits[0].do', {'edits': [{'do': 'fly'}]}), ('edits[0]', {'edits': [{'do': 'move', 'by': [0, 1, 0]}]}), ('edits[0]', {'edits': [dict(move, angle=3)]}),
                           ('edits[0].region', {'edits': [dict(move, region={'seed': [0, 0, 0]})]}), ('edits[0].region.meshes', {'edits': [dict(move, region={'meshes': ['two']})]}),
                           ('edits[0].region.box', {'edits': [dict(move, region={'box': {'low': [1, 1, 1], 'high': [0, 0, 0]}})]}),
                           ('edits[0].region.points.one', {'edits': [dict(move, region={'points': {'one': [[0, 25]]}})]}), ('edits[0].region.bones', {'edits': [dict(move, region={'bones': ['a']})]}),
                           ('edits[0].region', {'edits': [dict(move, region={'sphere': {'center': [9, 9, 9], 'radius': 1}})]}),
                           ('edits[0].by', {'edits': [{'do': 'inflate', 'by': None, 'region': move['region']}]}), ('edits[0].times', {'edits': [{'do': 'smooth', 'times': 0, 'region': move['region']}]})):
            self.refused(path, data, **args)
        self.assertNotIn('job', self.make(data, edits=[dict(move, by=[0, 0, 0])]))

    def test_the_houdini_limit_is_the_one_of_the_schema(self):
        self.assertEqual(mesh_deform.HOUDINI_POINTS, schema.MAX_NODE_POINTS)


if __name__ == '__main__':
    unittest.main()
