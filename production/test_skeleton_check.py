"""skeleton_check: names, parents, rest places and binds of the joints equipment brings along, and the meshes that suffer."""
import hashlib
import json
import os
import shutil
import struct
import tempfile
import unittest

import glb_io
import skeleton_check as sk
from compare_skinned import CompareRefused
from reply_text import compact
from test_variation_check import ball, mesh

JOINTS = (('hips', None, (0., 1., 0.)), ('spine', 0, (0., 1.2, 0.)), ('arm', 1, (.2, 1.4, 0.)), ('hand', 2, (.6, 1.4, 0.)))


def model(names=('body',), joints=JOINTS, follow=(0, 2, 3)):
    """One ball per joint of follow in every mesh."""
    P, T, own = [], [], []
    for j in follow:
        p, t = ball(joints[j][2], .05, 5, 6)
        T += [tuple(v + len(P) for v in f) for f in t]
        P += p
        own += [j] * len(p)
    meshes = [mesh(n, P, T) for n in names]
    for m in meshes:
        m['joints'] = [v for j in own for v in (j, 0, 0, 0)]
    return glb_io.write_glb({'joints': [{'name': n, 'parent': up, 'world': glb_io.IDENTITY[:12] + at + (1.,)} for n, up, at in joints], 'meshes': meshes})


def changed(which, **new):
    keys = ('name', 'parent', 'at')
    return tuple(tuple(new.get(k, v) for k, v in zip(keys, j)) if n == which else j for n, j in enumerate(JOINTS))


class SkeletonTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)

    def file(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def check(self, *equipment, **args):
        files = [self.file('part%d.glb' % n, data) for n, data in enumerate(equipment)]
        reply = sk.run(json.loads(json.dumps(dict({'body': self.file('body.glb', model()), 'equipment': files}, **args))), self.folder, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply

    def test_equipment_that_fits(self):
        reply = self.check(model(('coat',)))
        self.assertTrue(reply['ok'], reply)
        self.assertEqual(reply['skins'][0]['differences'], [])

    def test_another_place_names_the_meshes_and_how_far_they_jump(self):
        reply = self.check(model(('coat', 'ring'), changed(3, at=(.6, 1.43, 0.))), model(('hat',)))
        one = reply['skins'][0]
        self.assertFalse(reply['ok'])
        self.assertEqual([(d['joint'], d['problems'], d['moved']) for d in one['differences']], [('hand', ['other_place'], .03)])
        for part in one['meshes']:
            self.assertAlmostEqual(part['largest_jump'], .03, places=5)
            self.assertEqual((part['vertices_that_jump'], part['joints']), (part['vertices'] // 3, ['hand']))
        short = compact(reply, sk.compact)
        self.assertEqual(short['fit'], ['part1.glb'])
        self.assertEqual(short['do_not_fit'][0]['joints'], {'other_place': 'hand'})
        self.assertEqual(sorted(short['do_not_fit'][0]['meshes']), ['coat', 'ring'])

    def test_missing_names_get_the_joint_they_probably_are(self):
        reply = self.check(model(('coat',), changed(2, name='mixamorig:Arm.001')))
        rows = dict((d['joint'], d) for d in reply['skins'][0]['differences'])
        self.assertEqual(rows['mixamorig:Arm.001']['probably'], 'arm')
        self.assertEqual(list(rows), ['mixamorig:Arm.001'])
        self.assertEqual(reply['skins'][0]['meshes'][0]['vertices_without_a_joint'], reply['skins'][0]['meshes'][0]['vertices'] // 3)
        self.assertTrue(self.check(model(('coat',), changed(2, name='mixamorig:Arm.001')), rename={'mixamorig:Arm.001': 'arm'})['ok'])

    def test_another_parent(self):
        reply = self.check(model(('coat',), changed(3, parent=1)))
        row = reply['skins'][0]['differences'][0]
        self.assertEqual((row['joint'], row['problems'], row['parent'], row['parent_in_the_body']), ('hand', ['other_parent'], 'spine', 'arm'))

    def test_unused_joints_are_listed_and_do_not_fail(self):
        reply = self.check(model(('coat',), changed(3, at=(.7, 1.4, 0.)), follow=(0, 2)))
        self.assertTrue(reply['ok'])
        self.assertFalse(reply['skins'][0]['differences'][0]['carries_weight'])

    def test_another_bind_with_the_same_joints(self):
        data = model(('coat',))
        length = struct.unpack_from('<I', data, 12)[0]
        document = json.loads(data[20:20 + length])
        accessor = document['accessors'][document['skins'][0]['inverseBindMatrices']]
        start = 28 + length + document['bufferViews'][accessor['bufferView']].get('byteOffset', 0) + accessor.get('byteOffset', 0) + 64 * 3 + 48
        value = struct.unpack_from('<f', data, start)[0]
        data = data[:start] + struct.pack('<f', value + .05) + data[start + 4:]
        reply = self.check(data)
        self.assertEqual([(d['joint'], d['problems']) for d in reply['skins'][0]['differences']], [('hand', ['other_bind'])])

    def test_refusals(self):
        body = self.file('body.glb', model())
        for path, args in (('equipment', {'body': body}), ('body_mesh', {'body': body, 'body_mesh': 'nose', 'equipment': [body]}), ('rename', {'body': body, 'equipment': [body], 'rename': {'x': 'hips'}})):
            with self.assertRaises(CompareRefused) as caught:
                sk.run(args, self.folder, self.folder)
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
