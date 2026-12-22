"""motion_check on a small synthetic strip: ground heights, turned faces, folds, empty faces and joint determinants."""
import json
import math
import shutil
import struct
import tempfile
import unittest

import glb_io
from compare_skinned import CompareRefused
from motion_check import run
from test_compare_skinned import write
from test_glb_io import chunks, rebuild

I = glb_io.IDENTITY


def at(x=0., y=0., z=0., degrees=0., scale=(1., 1., 1.)):
    """Column-major matrix: scale, then a turn about Z, then a move."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (c * scale[0], s * scale[0], 0., 0., -s * scale[1], c * scale[1], 0., 0., 0., 0., scale[2], 0., x, y, z, 1.)


def strip():
    """Two quads in the XZ plane, 0..1 on joint a and 1..2 on joint b (head at x = 1); normals up; shared edge half and half."""
    P = [0., 0., 0., 1., 0., 0., 2., 0., 0., 0., 0., 1., 1., 0., 1., 2., 0., 1.]
    follow = {0: (1., 0.), 1: (0., 1.), 2: (0., 1.), 3: (1., 0.), 4: (0., 1.), 5: (0., 1.)}
    joints, weights = [], []
    for v in range(6):
        joints += [0, 1, 0, 0]
        weights += list(follow[v]) + [0., 0.]
    return {'joints': [{'name': 'a', 'parent': None, 'world': I}, {'name': 'b', 'parent': 0, 'world': at(1.)}],
            'meshes': [{'name': 'strip', 'world': None, 'skinned': True, 'positions': P, 'normals': [0., 1., 0.] * 6, 'uvs': [0.] * 12,
                        'indices': [0, 3, 1, 1, 3, 4, 1, 4, 2, 2, 4, 5], 'joints': joints, 'weights': weights, 'targets': []}]}


def animated(tracks, how='LINEAR'):
    """strip() with an animation 'move': [(node name, path, times, values)]."""
    document, rest = chunks(glb_io.write_glb(strip()))
    blob = bytearray(rest[8:])
    names = dict((n.get('name'), k) for k, n in enumerate(document['nodes']))
    animation = {'name': 'move', 'channels': [], 'samplers': []}

    def accessor(values, kind):
        start = len(blob)
        blob.extend(struct.pack('<%df' % len(values), *values))
        document['bufferViews'].append({'buffer': 0, 'byteOffset': start, 'byteLength': 4 * len(values)})
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': 5126, 'type': kind,
                                      'count': len(values) // glb_io.WIDTH[kind]})
        return len(document['accessors']) - 1
    for node, path, times, values in tracks:
        animation['channels'].append({'sampler': len(animation['samplers']), 'target': {'node': names[node], 'path': path}})
        animation['samplers'].append({'input': accessor(times, 'SCALAR'), 'interpolation': how,
                                      'output': accessor(values, 'VEC4' if path == 'rotation' else 'VEC3')})
    document['animations'] = [animation]
    document['buffers'][0]['byteLength'] = len(blob)
    return rebuild(document, struct.pack('<II', len(blob), glb_io.BIN_CHUNK) + bytes(blob))


class MotionTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.skin = write(self.folder, 'strip.glb', glb_io.write_glb(strip()))

    def check(self, frames, times=None, joints=('a', 'b'), motion=None, **extra):
        data = dict({'joints': list(joints), 'times': times or [k / 4. for k in range(len(frames))],
                     'matrices': [[list(m) for m in frame] for frame in frames]}, **(motion or {}))
        return run(dict({'skin': self.skin, 'motion': data}, **extra), self.folder, self.folder)

    def refused(self, path, call, *args, **kw):
        with self.assertRaises(CompareRefused) as caught:
            call(*args, **kw)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def test_ground_heights_per_time(self):
        ground = [{'name': 'left', 'mesh': 'strip', 'joints': ['a'], 'height': .5}, {'name': 'right', 'mesh': 'strip', 'joints': ['b'], 'height': .5}]
        report = self.check([(at(y=.5), at(1., .5)), (at(y=.75), at(1., .5)), (at(y=.75), at(1., 1.)), (at(y=.4), at(1., .5))], ground=ground)
        self.assertEqual([r['ground'] for r in report['times']], [
            {'left': 0., 'right': 0.}, {'left': .25, 'right': 0.}, {'left': .25, 'right': .5}, {'left': -.1, 'right': 0.}])
        self.assertEqual([r['support'] for r in report['times']], [0., 0., .25, -.1])
        left, right = report['summary']['ground']['sets']
        self.assertEqual((left['vertices'], left['lowest']['time'], left['times_in_contact'], right['times_in_contact']), (2, .75, 1, 3))
        self.assertAlmostEqual(left['lowest']['value'], -.1)
        self.assertEqual(report['findings'], ['below_ground', 'all_sets_above_ground'])

    def test_turned_faces_folds_and_empty_faces(self):
        """b carries its own quad: turning it is no flip, but the edge folds; the bridge between a and b does flip."""
        everything = [{'name': 'all', 'mesh': 'strip'}]
        still, bent, crossed = self.check([(I, at(1.)), (I, at(1., degrees=120.)), (I, at(-1., degrees=0.))], faces=everything)['times']
        self.assertEqual(still['faces']['all'], {'turned_over': 0, 'lowest_dot': 1., 'folded_edges': 0, 'lowest_edge_dot': 1., 'zero_area': 0})
        self.assertEqual((bent['faces']['all']['turned_over'], bent['faces']['all']['folded_edges']), (0, 1))
        self.assertAlmostEqual(bent['faces']['all']['lowest_edge_dot'], -.5)
        self.assertEqual((crossed['faces']['all']['turned_over'], crossed['faces']['all']['lowest_dot']), (2, -1.))
        flat = self.check([(I, at(0.))], faces=everything)
        self.assertEqual((flat['times'][0]['faces']['all']['zero_area'], flat['findings']), (2, ['zero_area_faces']))
        self.assertEqual(flat['summary']['faces'][0]['smallest_area']['face'], 0)

    def test_determinants(self):
        report = self.check([(I, at(1.)), (at(scale=(-1., 1., 1.)), at(1., scale=(1., 2., 1.)))])
        self.assertEqual([r['determinant'] for r in report['times']], [[1., 1.], [-1., 2.]])
        rotations = report['summary']['rotations']
        self.assertEqual((rotations['mirrored_joints'], rotations['scaled_or_sheared_joints']), (['a'], ['b']))
        self.assertEqual((rotations['lowest_determinant']['joint'], rotations['highest_determinant']['joint']), ('a', 'b'))
        self.assertEqual(rotations['largest_axis_error'], {'time': .25, 'joint': 'b', 'value': 3.})

    def test_matrix_order_space_and_file(self):
        ground = [{'name': 'b', 'mesh': 'strip', 'joints': ['b']}]
        rows = lambda m: [m[4 * c + r] for r in range(4) for c in range(4)]
        frame = (at(y=1.), at(1., 1.))
        plain = self.check([frame], ground=ground)['times']
        self.assertEqual(self.check([[rows(m) for m in frame]], motion={'matrix_order': 'row_major'}, ground=ground)['times'], plain)
        self.assertEqual(self.check([(at(y=1.), at(1.))], motion={'space': 'local'}, ground=ground)['times'], plain)
        self.assertIn('try row_major', self.refused('motion.matrix_order', self.check, [[rows(m) for m in frame]]))
        data = {'joints': ['a', 'b', 'elsewhere'], 'times': [0, 1], 'matrices': [[frame, I], [frame, I]]}
        named = write(self.folder, 'walk.json', json.dumps(data).encode())
        report = run({'skin': self.skin, 'motion': named, 'range': [1, 1], 'ground': ground}, self.folder, self.folder)
        self.assertEqual((report['times'][0]['ground'], report['motion']['times']), ({'b': 1.}, 1))

    def test_glb_animation(self):
        half = math.sqrt(.5)
        tracks = [('a', 'translation', [0., 1.], [0., 0., 0., 0., 2., 0.]), ('b', 'rotation', [0., 1.], [0., 0., 0., 1., 0., 0., half, half])]
        self.skin = write(self.folder, 'move.glb', animated(tracks))
        ground = [{'name': 'tip', 'mesh': 'strip', 'vertices': [[2, 2], [5, 5]]}]
        args = {'skin': self.skin, 'fps': 2, 'ground': ground}
        report = run(args, self.folder, self.folder)
        self.assertEqual([r['time'] for r in report['times']], [0., .5, 1.])
        for row, height in zip(report['times'], (0., 1. + math.sin(math.radians(45.)), 3.)):
            self.assertAlmostEqual(row['ground']['tip'], height, places=5)
        self.assertEqual((report['motion']['animation'], report['findings']), ('move', ['all_sets_above_ground']))
        step = write(self.folder, 'step.glb', animated(tracks, 'STEP'))
        carried = run(dict(args, motion={'from': step, 'animation': 'move'}), self.folder, self.folder)
        self.assertAlmostEqual(carried['times'][1]['ground']['tip'], 0.)
        spline = [('a', 'translation', [0., 1.], [0.] * 3 + [0.] * 3 + [0., 2., 0.] + [0., 2., 0.] + [0., 2., 0.] + [0.] * 3)]
        smooth = write(self.folder, 'spline.glb', animated(spline, 'CUBICSPLINE'))
        self.assertAlmostEqual(run(dict(args, motion={'from': smooth}), self.folder, self.folder)['times'][1]['ground']['tip'], 1., places=5)
        self.refused('motion.animation', run, dict(args, motion={'animation': 'run'}), self.folder, self.folder)
        self.refused('range', run, dict(args, range=[5, 6]), self.folder, self.folder)

    def test_refusals_name_the_field(self):
        frame = [(I, at(1.))]
        self.refused('motion.animation', run, {'skin': self.skin}, self.folder, self.folder)
        self.refused('motion.joints', self.check, [(I,)], joints=('a',), ground=[{'name': 'b', 'mesh': 'strip'}])
        self.refused('motion.joints', self.check, frame, joints=('x', 'y'))
        self.refused('motion.times', self.check, frame * 2, times=[1., 1.])
        self.refused('motion.matrices[0]', self.check, [(I,)])
        self.refused('motion.matrices[0]', self.check, [(I, I[:-1] + (float('nan'),))])
        for extra, path in (({'mesh': 'nope'}, 'ground[0].mesh'), ({'joints': ['nope']}, 'ground[0].joints'),
                            ({'vertices': [[0, 6]]}, 'ground[0].vertices'), ({'vertices': [[3, 1]]}, 'ground[0].vertices'),
                            ({'box': {'min': [5, 5, 5], 'max': [6, 6, 6]}}, 'ground[0]'), ({'height': 'low'}, 'ground[0].height'),
                            ({'name': '../a'}, 'ground[0].name'), ({'path': 'x'}, 'ground[0]')):
            with self.subTest(extra=extra):
                self.refused(path, self.check, frame, ground=[dict({'name': 'g', 'mesh': 'strip'}, **extra)])
        self.refused('faces[0]', self.check, frame, faces=[{'name': 'f', 'mesh': 'strip', 'vertices': [[0, 1]]}])
        self.refused('motion.file', run, {'skin': self.skin, 'motion': {'file': '../w.json', 'sha256': 'a' * 64}}, self.folder, self.folder)
        self.refused('range', self.check, [(I, at(1.))] * 241)


if __name__ == '__main__':
    unittest.main()
