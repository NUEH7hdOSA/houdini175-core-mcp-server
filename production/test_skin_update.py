"""skin_update: weights and places of joints change, the shape at rest and every other array stay, anything else is refused."""
import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import unittest

import array_changes
import clothes_fix
import compare_skinned as cs
import glb_io
import skin_update as su
from reply_text import compact
from test_clothes_check import scene
from test_compare_skinned import write

KNEE = 'LeftLeg'


def animated(data, how='LINEAR'):
    """The file with an animation that writes the place and the turn of the left knee."""
    read = cs.read_skinned(data)
    document, blob = read['document'], bytearray(read['blob'])
    node = read['joints'][KNEE]['node']
    place = document['nodes'][node]['translation']
    keys = [0., 0., 0.] + place + [0., 0., 0.] if how == 'CUBICSPLINE' else place

    def add(kind, values, width):
        blob.extend(b'\0' * (-len(blob) % 4))
        document['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': 4 * len(values)})
        blob.extend(struct.pack('<%df' % len(values), *values))
        document['accessors'].append({'bufferView': len(document['bufferViews']) - 1, 'componentType': 5126, 'count': len(values) // width, 'type': kind})
        return len(document['accessors']) - 1
    times = add('SCALAR', [0., 1.], 1)
    half = math.sqrt(.5)
    document['animations'] = [{'name': 'kick', 'samplers': [{'input': times, 'output': add('VEC3', keys * 2, 3), 'interpolation': how}, {'input': times, 'output': add('VEC4', [0., 0., 0., 1., half, 0., 0., half], 4)}],
                               'channels': [{'sampler': 0, 'target': {'node': node, 'path': 'translation'}}, {'sampler': 1, 'target': {'node': node, 'path': 'rotation'}}]}]
    document['buffers'][0]['byteLength'] = len(blob)
    text = json.dumps(document).encode()
    text += b' ' * (-len(text) % 4)
    return struct.pack('<III', 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), 0x4E4F534A) + text + struct.pack('<II', len(blob), 0x004E4942) + bytes(blob)


class SkinUpdateTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)
        self.data = glb_io.write_glb(scene())
        self.skin = write(self.folder, 'legs.glb', self.data)

    def update(self, skin=None, **args):
        reply = su.run(json.loads(json.dumps(dict({'skin': skin or self.skin}, **args))), self.runs, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply

    def new(self, reply):
        with open(os.path.join(reply.get('artifact_directory') or os.path.join(self.runs, reply['job'], 'artifacts', 'export'), reply['files'][0]['file']), 'rb') as handle:
            data = handle.read()
        self.assertEqual(hashlib.sha256(data).hexdigest(), reply['files'][0]['sha256'])
        return data

    def refused(self, path, **args):
        with self.assertRaises(cs.CompareRefused) as caught:
            self.update(**args)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        self.assertEqual(os.listdir(self.runs), [])
        return str(caught.exception)

    def test_rows_change_only_these_weights(self):
        reply = self.update(weights=[{'mesh': 'body', 'rows': [[5, {'LeftUpLeg': 3, KNEE: 1}], [6, {KNEE: 1}]]}])
        self.assertEqual((reply['ok'], reply['written'], reply['weights'], reply['joints_moved']), (True, True, {'body': 2}, {}))
        read = cs.read_skinned(self.new(reply))
        self.assertEqual(read['meshes']['body']['influences'][5], {'LeftUpLeg': .75, KNEE: .25})
        check = array_changes.run({'base': self.skin, 'target': {'job': reply['job'], 'sha256': reply['files'][0]['sha256']}, 'expected': [
            {'array': 'body.JOINTS_0', 'rows': [[5, 6]]}, {'array': 'body.WEIGHTS_0', 'rows': [[5, 6]]}]}, self.runs, self.folder)
        self.assertTrue(check['ok'], check)
        self.assertIn('changed', compact(reply, su.compact))

    def test_a_moved_joint_keeps_the_shape_and_its_children(self):
        reply = self.update(joints=[{'joint': 'LeftUpLeg', 'move': [.01, .02, 0]}])
        before, after = cs.read_skinned(self.data), cs.read_skinned(self.new(reply))
        self.assertEqual(reply['joints_moved'], {'LeftUpLeg': round(math.hypot(.01, .02), 6)})
        self.assertLess(reply['largest_move_at_rest'], 1e-6)
        for name, way in (('LeftUpLeg', (.01, .02, 0)), (KNEE, (0, 0, 0)), ('Hips', (0, 0, 0))):
            for a, b, w in zip(before['joints'][name]['world'][12:15], after['joints'][name]['world'][12:15], way):
                self.assertAlmostEqual(a + w, b, places=6)
        self.assertEqual({c['array']: c['rows'] for c in reply['changed'] if 'array' in c}, {next(c['array'] for c in reply['changed'] if 'array' in c): 1})
        follow = self.update(joints=[{'joint': 'LeftUpLeg', 'move': [.01, .02, 0], 'children': 'follow'}])
        self.assertEqual(sorted(follow['joints_moved']), sorted(['LeftUpLeg', KNEE]))

    def test_translation_keys_move_along(self):
        for how in ('LINEAR', 'CUBICSPLINE'):
            data = animated(self.data, how)
            reply = self.update(write(self.folder, how + '.glb', data), joints=[{'joint': KNEE, 'move': [0, .03, 0]}])
            read = cs.read_skinned(self.new(reply))
            sampler = read['document']['animations'][0]['samplers'][read['document']['animations'][0]['channels'][0]['sampler']]
            values = glb_io._accessor(read['document'], read['blob'], sampler['output'], {})[0]
            node = read['nodes'][read['joints'][KNEE]['node']]['translation']
            at = 3 if how == 'CUBICSPLINE' else 0
            for a, b in zip(values[at:at + 3], node):
                self.assertAlmostEqual(a, b, places=6)
            if at:
                self.assertEqual(list(values[:3]), [0., 0., 0.])
            self.assertTrue(any('translation tracks' in w for w in reply['warnings']))

    def test_weights_and_places_of_an_edited_version(self):
        read = cs.read_skinned(self.data, True)
        edited = clothes_fix.write(self.data, read, {'weights': {'body': dict((v, ((KNEE, 1.),)) for v in range(4, 9)), 'trousers': {0: ((KNEE, 1.),)}}, 'hidden': {}})
        other = write(self.folder, 'edited.glb', edited)
        reply = self.update(weights=[{'mesh': 'body', 'from': other, 'vertices': [[0, 6]]}])
        self.assertLessEqual(reply['weights']['body'], 3)
        after = cs.read_skinned(self.new(reply))['meshes']
        self.assertEqual((after['body']['influences'][5], after['body']['influences'][8]), ({KNEE: 1.}, read['meshes']['body']['influences'][8]))
        self.assertEqual(after['trousers']['influences'], read['meshes']['trousers']['influences'])
        moved = self.update(joints=[{'joint': KNEE, 'to': [.1, .52, .01]}])
        with open(os.path.join(self.folder, 'moved.glb'), 'wb') as out:
            out.write(self.new(moved))
        taken = self.update(joints=[{'from': {'file': 'moved.glb', 'sha256': moved['files'][0]['sha256']}}])
        self.assertEqual(list(taken['joints_moved']), [KNEE])
        same = self.update(joints=[{'from': self.skin}])
        self.assertFalse(same['written'])

    def test_what_is_refused(self):
        self.refused('', name='x')
        self.assertIn('no joint', self.refused('joints[0].joint', joints=[{'joint': 'Tail', 'move': [0, 1, 0]}]))
        self.refused('weights[0].mesh', weights=[{'mesh': 'hat', 'rows': [[0, {KNEE: 1}]]}])
        self.refused('weights[0].rows', weights=[{'mesh': 'body', 'rows': [[99999, {KNEE: 1}]]}])
        self.refused('weights[0]', weights=[{'mesh': 'body', 'rows': [[0, {'Tail': 1}]]}])
        self.refused('weights[0].rows[0]', weights=[{'mesh': 'body', 'rows': [[0, {KNEE: 0}]]}])
        self.refused('joints[1].joint', joints=[{'joint': KNEE, 'move': [0, 1, 0]}] * 2)
        value = scene()
        value['meshes'][0]['positions'][0] += .01
        self.assertIn('lie elsewhere', self.refused('weights[0].from', weights=[{'mesh': 'body', 'from': write(self.folder, 'other.glb', glb_io.write_glb(value))}]))

    def test_a_file_not_bound_in_its_rest_pose_is_not_kept(self):
        read = cs.read_skinned(self.data)
        document = read['document']
        document['nodes'][read['joints'][KNEE]['node']]['translation'][2] += .05
        text = json.dumps(document).encode()
        text += b' ' * (-len(text) % 4)
        blob = read['blob']
        data = struct.pack('<III', 0x46546C67, 2, 28 + len(text) + len(blob)) + struct.pack('<II', len(text), 0x4E4F534A) + text + struct.pack('<II', len(blob), 0x004E4942) + blob
        v = next(v for v, row in enumerate(read['meshes']['body']['influences']) if row == {KNEE: 1.})
        rows = [{'mesh': 'body', 'rows': [[v, {'Hips': 1}]]}]
        skin = write(self.folder, 'posed.glb', data)
        self.assertIn('at rest', self.refused('weights', skin=skin, weights=rows))
        self.assertTrue(self.update(skin, weights=rows, rest_tolerance=.1)['written'])

    def test_a_change_outside_the_request_is_found(self):
        old, value = array_changes.Contents(self.data), scene()
        value['meshes'][1]['positions'][4] += .001
        changed, wrong, _ = su._compared(old, array_changes.Contents(glb_io.write_glb(value)), su._allowed(cs.read_skinned(self.data, True), {'body': {1: ()}}, {}, {}))
        self.assertEqual((changed, [w for w in wrong if 'NORMAL' not in w]), ([], ['trousers.POSITION']))


if __name__ == '__main__':
    unittest.main()
