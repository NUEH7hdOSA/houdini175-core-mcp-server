"""character_swap: new meshes in a skinned file; everything else stays the same."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import character_rig
import character_swap
import compare_skinned as cs
import glb_io
import picture_compare
from compare_skinned import CompareRefused, source_bytes
from test_character_rig import cut, figure, glb, tube


def animated(data):
    """The file with a second skin mesh of its own, a swinging head and a morph with an animation."""
    read = cs.read_skinned(data, triangles=True)
    document, builder, start = read['document'], glb_io._Builder(), len(read['blob'])
    base, views = len(document['accessors']), len(document['bufferViews'])
    times = base + builder.add(glb_io.FLOAT, 'SCALAR', [0., 1.], bounds=True)
    turn = base + builder.add(glb_io.FLOAT, 'VEC4', [0., 0., 0., 1., 0., .3826834, 0., .9238795])
    mesh = next(m for m in document['meshes'] if m['name'] == 'hat')
    count = document['accessors'][mesh['primitives'][0]['attributes']['POSITION']]['count']
    mesh['primitives'][0]['targets'] = [{'POSITION': base + builder.add(glb_io.FLOAT, 'VEC3', [.01] * (3 * count), bounds=True)}]
    mesh['extras'] = {'targetNames': ['tall']}
    grow = base + builder.add(glb_io.FLOAT, 'SCALAR', [0., 1.])
    nodes = dict((n['name'], k) for k, n in enumerate(document['nodes']))
    document['accessors'] += [dict(a, bufferView=a['bufferView'] + views) for a in builder.accessors]
    document['animations'] = [{'name': 'nod', 'samplers': [{'input': times, 'output': turn}, {'input': times, 'output': grow}],
                               'channels': [{'sampler': 1, 'target': {'node': nodes['hat'], 'path': 'weights'}}, {'sampler': 0, 'target': {'node': nodes['head'], 'path': 'rotation'}}]}]
    assert start % 4 == 0
    return character_swap.packed(document, read['blob'], builder)


class SwapTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.root)
        cls.folder, cls.runs = os.path.join(cls.root, 'in'), os.path.join(cls.root, 'runs')
        os.makedirs(cls.folder)
        os.makedirs(cls.runs)
        shorts = cut(*figure('a', grow=.012), lambda p: .55 < p[1] < 1.02 and abs(p[0]) < .24)
        cls.source = cls.put('parts.glb', glb({'body': figure('a'), 'shorts': shorts, 'hat': tube([(1.72, .12), (1.85, .1)], 8), 'cap': tube([(1.7, .13), (1.82, .06)], 12)}))
        cls.red = cls.put('red.png', picture_compare.encode(4, [bytes((200, 20, 20)) * 4] * 4))
        cls.blue = cls.put('blue.png', picture_compare.encode(4, [bytes((20, 20, 200)) * 4] * 4))
        part = lambda name, **extra: dict(cls.source, name=name, meshes=[name], **extra)
        rigged = character_rig.run(json.loads(json.dumps({'parts': [
            part('body', bind='body'), part('shorts', bind='follow', material={'base_color_texture': cls.blue}),
            part('hat', bind='rigid', bone='head', material={'base_color_texture': cls.red})]})), cls.runs, cls.folder)
        cls.model = cls.put('old.glb', animated(source_bytes({'job': rigged['job'], 'sha256': rigged['sha256']}, 'x', cls.runs, None)[0]))

    @classmethod
    def put(cls, name, data):
        with open(os.path.join(cls.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def bytes_of(self, name):
        with open(os.path.join(self.folder, name), 'rb') as source:
            return source.read()

    def swap(self, **args):
        reply = character_swap.run(json.loads(json.dumps(dict({'model': self.model}, **args))), self.runs, self.folder)
        return reply, cs.read_skinned(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)[0], triangles=True)

    def refused(self, path, **args):
        with self.assertRaises(CompareRefused) as caught:
            self.swap(**args)
        self.assertEqual(caught.exception.path, path)

    def test_another_hat(self):
        reply, read = self.swap(parts=[dict(self.source, name='hat', meshes=['cap'], bone='head', material={'base_color_texture': self.blue})])
        self.assertEqual((reply['kept'], reply['animations']), (['body', 'shorts'], ['nod']))
        self.assertTrue(reply['parts'][0]['replaces'])
        self.assertLess(reply['largest_move_at_rest'], 1e-5)
        self.assertEqual(len(read['document']['animations'][0]['channels']), 1)         # the morph went with the old hat
        self.assertTrue(any('morph' in w for w in reply['warnings']))
        self.assertEqual(set(j for row in read['meshes']['hat']['influences'] for j in row), {'head'})
        blobs = [read['document']['bufferViews'][i['bufferView']] for i in read['document']['images']]
        red = self.bytes_of('red.png')
        self.assertFalse(any(read['blob'][v['byteOffset']:v['byteOffset'] + v['byteLength']] == red for v in blobs))
        glb_io.read_glb(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)[0])

    def test_a_garment_takes_the_weights_of_the_old_one(self):
        reply, read = self.swap(parts=[dict(self.source, name='shorts', meshes=['shorts'])], name='again')
        old = cs.read_skinned(self.bytes_of('old.glb'))['meshes']['shorts']['influences']
        self.assertEqual(reply['file'], 'again.glb')
        self.assertEqual(reply['parts'][0]['like'], 'shorts')
        for a, b in zip(old, read['meshes']['shorts']['influences']):
            for joint in set(a) | set(b):
                self.assertAlmostEqual(a.get(joint, 0.), b.get(joint, 0.), delta=.02)

    def test_adding_and_removing(self):
        reply, read = self.swap(parts=[dict(self.source, name='cap', meshes=['cap'], bone='head')], remove=['hat'])
        self.assertEqual(list(read['meshes']), ['body', 'shorts', 'cap'])
        self.assertFalse(reply['parts'][0]['replaces'])
        again = character_swap.run({'model': {'job': reply['job'], 'sha256': reply['sha256']}, 'remove': ['cap']}, self.runs, self.folder)
        self.assertEqual(again['kept'], ['body', 'shorts'])
        self.assertLess(again['bytes'], reply['bytes'])

    def test_refusals(self):
        cap = dict(self.source, name='cap', meshes=['cap'])
        self.refused('')
        self.refused('remove', remove=['shoe'])
        self.refused('parts[0]', parts=[cap])
        self.refused('parts[0].like', parts=[dict(cap, like='shoe')])
        self.refused('parts[0].bone', parts=[dict(cap, bone='tail')])
        self.refused('parts[0]', parts=[dict(cap, bone='head', like='hat')])
        self.refused('model', model=self.source, parts=[dict(cap, bone='head')])


if __name__ == '__main__':
    unittest.main()
