"""motion_contacts: one entry per pair of parts with its worst moment and faces; what is there at rest is no contact."""
import json
import shutil
import tempfile
import unittest

import glb_io
import motion_contacts as mc
from compare_skinned import CompareRefused
from reply_text import compact
from test_clothes_check import scene
from test_compare_skinned import write

LEFT = {'mesh': 'body', 'name': 'left leg', 'follows': ['LeftUpLeg', 'LeftLeg']}
RIGHT = {'mesh': 'body', 'name': 'right leg', 'follows': ['RightUpLeg', 'RightLeg']}


class ContactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.skin = write(cls.folder, 'legs.glb', glb_io.write_glb(scene()))

    def look(self, parts, skin=None, **extra):
        reply = mc.run(json.loads(json.dumps(dict({'skin': skin or self.skin, 'parts': parts, 'motions': ['walk'], 'fps': 6}, **extra))), self.folder, self.folder)
        json.dumps(reply, allow_nan=False)
        return reply

    def refused(self, path, parts, **extra):
        with self.assertRaises(CompareRefused) as caught:
            self.look(parts, **extra)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def test_the_worst_moment_of_each_pair(self):
        reply = self.look(['skirt', LEFT, RIGHT])
        self.assertFalse(reply['ok'])
        self.assertEqual([c['pair'] for c in reply['contacts']], [['skirt', 'left leg'], ['skirt', 'right leg']])
        self.assertEqual((reply['clear'], reply['crossing_at_rest']), ([['left leg', 'right leg']], []))
        worst = reply['contacts'][0]['worst']
        self.assertLess(worst['depth'], .14)            # no more than the leg is thick, though it hangs far inside the skirt
        self.assertGreater(worst['depth'], .01)
        self.assertEqual((worst['motion'], len(worst['faces'])), ('walk', 3))
        self.assertEqual(worst['follow'][0], 'Hips')
        body = [t for t in scene()['meshes'] if t['name'] == 'body'][0]
        corner = body['indices'][3 * worst['faces'][0][1]]
        self.assertGreater(body['positions'][3 * corner], 0)        # a face of the left leg, by its number in the mesh
        self.assertTrue(any(a <= worst['time'] <= b for _, a, b in reply['contacts'][0]['spans']))
        short = compact(reply, mc.compact)
        self.assertEqual(short['clear'], ['left leg / right leg'])
        self.assertLess(len(json.dumps(short)), 1000)

    def test_only_the_pairs_asked_for(self):
        reply = self.look(['skirt', LEFT, RIGHT], pairs=[['right leg', 'left leg']])
        self.assertEqual((reply['ok'], reply['contacts'], reply['clear']), (True, [], [['right leg', 'left leg']]))

    def test_what_crosses_at_rest_is_no_contact(self):
        value = scene()
        charm = next(m for m in value['meshes'] if m['name'] == 'charm')
        charm['positions'] = [c - .03 if n % 3 == 2 else c for n, c in enumerate(charm['positions'])]      # into the thigh
        count = len(charm['positions']) // 3
        charm['joints'] = [1, 0, 0, 0] * count                                                              # and moving with it
        skin = write(self.folder, 'sunk.glb', glb_io.write_glb(value))
        reply = self.look(['charm', {'mesh': 'body', 'name': 'thigh', 'follows': ['LeftUpLeg']}], skin)
        self.assertEqual((reply['ok'], reply['contacts']), (True, []), reply)
        self.assertEqual(reply['crossing_at_rest'][0]['pair'], ['charm', 'thigh'])

    def test_part_of_a_mesh_by_box_and_faces(self):
        box = {'mesh': 'body', 'name': 'shin', 'box': {'low': [0, 0, -1], 'high': [1, .4, 1]}}
        self.assertTrue(self.look(['charm', box])['ok'])
        self.assertIn('shares face', self.refused('parts[1]', [LEFT, {'mesh': 'body', 'name': 'some', 'faces': [[0, 5]]}]))

    def test_how_many_faces_and_the_first_moment(self):
        one = self.look(['skirt', LEFT])['contacts'][0]
        self.assertEqual(one['first']['time'], one['spans'][0][1])
        self.assertTrue(all(n > 0 for n in one['worst']['crossing_faces'] + one['first']['crossing_faces']))
        self.assertLessEqual(one['first']['depth'], one['worst']['depth'])

    def test_against_an_earlier_version(self):
        value = scene()
        skirt = next(m for m in value['meshes'] if m['name'] == 'skirt')
        skirt['positions'] = [c * (1.25 if n % 3 != 1 else 1) for n, c in enumerate(skirt['positions'])]
        wide = write(self.folder, 'wide.glb', glb_io.write_glb(value))
        same = self.look(['skirt', LEFT, RIGHT], before=self.skin)
        self.assertEqual((same['ok'], same['contacts'], len(same['against_before']['still_there'])), (False, [], 2))
        better = self.look(['skirt', LEFT, RIGHT], wide, before=self.skin)
        kinds = better['against_before']
        self.assertEqual(sorted(tuple(r['pair']) for k in ('better', 'gone') for r in kinds.get(k, ())), [('skirt', 'left leg'), ('skirt', 'right leg')])
        self.assertEqual(kinds['same'], [['left leg', 'right leg']])
        short = compact(better, mc.compact)
        self.assertEqual(short['read'][0][:8], 'wide.glb')
        self.refused('before', ['skirt', LEFT], before=write(self.folder, 'bare.glb', glb_io.write_glb(dict(scene(), meshes=scene()['meshes'][:1]))))

    def test_what_is_refused(self):
        self.refused('parts', ['skirt'])
        self.refused('parts[1].name', ['skirt', 'skirt'])
        self.refused('parts[1].mesh', ['skirt', 'hat'])
        self.refused('pairs[0]', ['skirt', 'charm'], pairs=[['skirt', 'skirt']])
        self.refused('parts[1].follows', ['skirt', dict(LEFT, follows=['Tail'])])
        self.refused('parts[1]', ['skirt', {'mesh': 'body', 'box': {'low': [5, 5, 5], 'high': [6, 6, 6]}}])


if __name__ == '__main__':
    unittest.main()
