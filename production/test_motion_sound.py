"""motion_sound: pitches and times of the made sound, the swing of simple cases, the page and the refusals."""
import array
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import wave

import glb_io
import motion_sound
import sound_tone
from compare_skinned import CompareRefused
from test_clothes_check import scene

RATE = sound_tone.RATE


def strength(samples, hz):
    """How much of one frequency is in the samples."""
    turn = 2 * math.pi * hz / RATE
    a, x, y = 2 * math.cos(turn), 0., 0.
    for v in samples:
        x, y = a * x - y + v, x
    return math.sqrt(max(0., x * x + y * y - a * x * y))


class ToneTests(unittest.TestCase):
    def test_pitch_time_and_strength_of_a_hit(self):
        modes = [(1000., .5, 1.)]
        got = sound_tone.ring(modes, [(.1, 1., 1e-4), (.6, .5, 1e-4)], RATE)
        self.assertEqual(max(map(abs, got[:4801])), 0.)
        self.assertGreater(max(map(abs, got[4801:4850])), .5)
        part = got[4850:9650]
        best = max(range(980, 1021, 2), key=lambda hz: strength(part, hz))
        self.assertEqual(best, 1000)
        top = lambda a, b: max(map(abs, got[a:b]))
        self.assertAlmostEqual(20 * math.log10(top(4900, 5000) / top(16900, 17000)), 30., delta=.2)      # half of the time to fall by 60 dB
        alone = sound_tone.ring(modes, [(.6, 1., 1e-4)], RATE)
        whole, first = sound_tone.ring(modes, [(.1, 1., 1e-4), (.6, 1., 1e-4)], RATE), sound_tone.ring(modes, [(.1, 1., 1e-4)], RATE)
        self.assertLess(max(abs(w - a - b) for w, a, b in zip(whole, alone, first)), 1e-9)

    def test_form_and_material_set_the_pitch(self):
        base = sound_tone.settings({'preset': 'gamelan'}, 'x')
        self.assertAlmostEqual(sound_tone.pitch(dict(base, size=220.)) / sound_tone.pitch(base), .25)
        self.assertAlmostEqual(sound_tone.pitch(dict(base, thickness=10.)) / sound_tone.pitch(base), 2.)
        self.assertGreater(sound_tone.tone(base)[0][0][1], 10 * sound_tone.tone(dict(base, material='wood'))[0][0][1])
        self.assertAlmostEqual(sound_tone.tone(base)[0][1][0] - sound_tone.tone(base)[0][0][0], 7.)
        for name in sound_tone.PRESETS:
            modes, contact = sound_tone.tone(sound_tone.settings({'preset': name}, 'x'))
            self.assertTrue(modes and all(20 <= f <= 20000 for f, _, _ in modes) and 0 < contact < .01, name)
        self.assertAlmostEqual(sound_tone.pitch(sound_tone.settings({}, 'x')), 3600., delta=5)

    def test_even(self):
        s = sound_tone.settings({}, 'x')
        push = lambda even: [p for _, p, _ in sound_tone.blows(s, [(0., .01), (1., 1.)], even)]
        self.assertAlmostEqual(push(0.)[1] / push(0.)[0], 100.)
        self.assertAlmostEqual(push(1.)[1] / push(1.)[0], 1.)


class SwingTests(unittest.TestCase):
    """Without a file: one place that moves up and down."""

    def hits(self, high, sound=None, kind='bell', **more):
        item = motion_sound.validate({'items': [{'name': 'a', 'hits': [[0, 1]], 'sound': sound or {}}], 'seconds': 1})['items'][0]
        item.update(dict(kind=kind, cord=.08, gap=.002, count=1 if kind == 'bell' else 2), **more)
        rows = [[0., high(k / 60.), 0., 1., 0., 0., 0., -1., 0., 0., 0., 1.] for k in range(121)]
        return motion_sound.swing(item, motion_sound.Curve(rows, 60., False), None, None, more.get('steps', []), .004, (0., 0., 1.), 2.)

    def test_rest_is_silent_and_a_step_rings(self):
        self.assertEqual(self.hits(lambda t: 1.), [])
        got = self.hits(lambda t: 1., steps=[.5])
        self.assertTrue(got)
        self.assertGreaterEqual(got[0][0], .5)
        self.assertLess(got[0][0], .7)

    def test_a_ball_strikes_when_the_bell_falls_away(self):
        soft = self.hits(lambda t: 1. + .004 * math.sin(2 * math.pi * 3 * t))      # 1.4 m/s2, less than gravity
        hard = self.hits(lambda t: 1. + .04 * math.sin(2 * math.pi * 4 * t))       # 25 m/s2
        self.assertLess(max([v for _, v in soft] or [0.]), .1)
        self.assertGreater(max(v for _, v in hard), .5)

    def test_smooth_curve(self):
        curve = motion_sound.Curve([[math.sin(2 * math.pi * k / 24.)] for k in range(25)], 24., True)
        for t in (.2, .51, .999, 1., 1.26, 7.73):
            self.assertAlmostEqual(curve.at(t)[0], math.sin(2 * math.pi * t), places=2)
        self.assertEqual(motion_sound.Curve([[1.], [2.]], 24., False).at(5.), [2.])


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        value = scene()
        data = glb_io.write_glb(value)
        with open(os.path.join(cls.folder, 'a.glb'), 'wb') as out:
            out.write(data)
        cls.runs = os.path.join(cls.folder, 'runs')
        read = motion_sound.cc._load(data)
        cls.joint = motion_sound.presets.roles(read, {})['thigh_l']
        x, y, z = read['joints'][cls.joint]['world'][12:15]
        cls.args = {'skin': {'file': 'a.glb', 'sha256': hashlib.sha256(data).hexdigest()}, 'motions': ['walk'], 'seconds': 1.5, 'open': False, 'clothes': ['skirt'], 'items': [
            {'name': 'bell', 'joint': cls.joint, 'at': [x, y, z + .15], 'pan': -.5},
            {'name': 'tags', 'joint': cls.joint, 'at': [x, y, z + .15], 'kind': 'pieces', 'count': 2},
            {'name': 'drum', 'hits': [[.5, .3], [9., 1.]], 'sound': {'preset': 'clappers'}}]}
        cls.reply = motion_sound.run(cls.args, cls.runs, cls.folder)

    def read(self, sound):
        path = os.path.join(self.folder, *sound['wav'].split('/'))
        with open(path, 'rb') as stream:
            self.assertEqual(hashlib.sha256(stream.read()).hexdigest(), sound['wav_sha256'])
        with wave.open(path) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (2, 2, RATE))
            return array.array('h', w.readframes(w.getnframes()))

    def page(self, reply):
        with open(os.path.join(self.folder, *reply['page'].split('/')), encoding='utf-8') as stream:
            text = stream.read()
        return text, json.loads(re.search(r'<script type="application/json" id="sound">(.*?)</script>', text, re.S).group(1))

    def test_reply_and_file(self):
        sound = self.reply['sounds'][0]
        samples = self.read(sound)
        self.assertEqual(len(samples), 2 * int(1.5 * RATE))
        self.assertAlmostEqual(max(map(abs, samples)) / 32767., motion_sound.LOUDEST, places=3)
        self.assertEqual((samples[-1], sound['repeated'], sound['foot_put_on_ground'], self.reply['ok'], self.reply['started_houdini']), (0, True, True, True, False))
        self.assertGreater(sound['steps'], 1)
        items = dict((i['name'], i) for i in sound['items'])
        self.assertGreater(items['bell']['hits'], 0)
        self.assertEqual((items['drum']['hits'], items['drum']['hardest']), (1, {'time': .5, 'speed': .3}))       # the hit after the end is left out
        self.assertNotIn('note', motion_sound.compact(self.reply))

    def test_page_holds_the_same_hits(self):
        text, data = self.page(self.reply)
        self.assertIn("default-src 'none'", text)
        self.assertNotRegex(text, r'(?i)(src|href)="?https?:|fetch\(|XMLHttpRequest')
        self.assertEqual([i['name'] for i in data['items']], ['bell', 'tags', 'drum'])
        self.assertEqual(len(data['tracks'][0]['hits'][0]), self.reply['sounds'][0]['items'][0]['hits'])

    def test_one_gain_for_all_motions_and_hits_only(self):
        ask = lambda speed: {'items': [{'name': 'a', 'hits': [[0, speed]]}], 'seconds': .5, 'open': False}
        loud = max(self.read(motion_sound.run(dict(ask(1.), even=0), self.runs)['sounds'][0]))
        self.assertAlmostEqual(loud / 32767., motion_sound.LOUDEST, places=2)
        args = dict(self.args, motions=['walk', 'jump'], seconds=.5, items=self.args['items'][:1])
        tops = [max(map(abs, self.read(s))) for s in motion_sound.run(args, self.runs, self.folder)['sounds']]
        self.assertAlmostEqual(max(tops) / 32767., motion_sound.LOUDEST, places=3)
        self.assertNotEqual(*tops)

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_the_page_makes_the_same_sound(self):
        text, _ = self.page(self.reply)
        scripts = re.findall(r'<script>(.*?)</script>', text, re.S)
        blob = re.search(r'id="sound">(.*?)</script>', text, re.S).group(1)
        fake = '''var node = function (id) { return {textContent: id === 'sound' ? DATA : '', style: {}, dataset: {}, children: [], options: [], clientWidth: 0, setAttribute: function () {}, getAttribute: function () { return ''; },
            addEventListener: function () {}, appendChild: function (c) { return c; }}; }, all = {};
          var window = {addEventListener: function () {}}, document = {documentElement: {}, querySelectorAll: function () { return []; }, createElement: node, getElementById: function (id) { return all[id] = all[id] || node(id); }};
          var DATA = %s;''' % json.dumps(blob)
        tail = "var s = window.soundPage.mix(window.soundPage.tracks[0]); console.log(JSON.stringify([s[0].length, Array.from(s[0].slice(24000, 25000)), Array.from(s[1].slice(24000, 25000))]));"
        path = os.path.join(self.folder, 'page.js')
        with open(path, 'w', encoding='utf-8') as out:
            out.write('\n'.join([fake] + scripts + [tail]))
        length, left, right = json.loads(subprocess.run(['node', path], capture_output=True, text=True).stdout)
        samples = self.read(self.reply['sounds'][0])
        self.assertEqual(2 * length, len(samples))
        for n in range(1000):
            self.assertAlmostEqual(left[n] * 32767., samples[2 * (24000 + n)], delta=2)
            self.assertAlmostEqual(right[n] * 32767., samples[2 * (24000 + n) + 1], delta=2)

    def test_refusals(self):
        bell, hits = self.args['items'][0], {'name': 'a', 'hits': [[0, 1]]}
        for args, path in (({}, ''), ({'items': []}, 'items'), ({'items': [hits]}, 'seconds'), ({'items': [bell]}, 'skin'), (dict(self.args, items=[dict(hits, joint='x')]), 'items[0]'),
                           (dict(self.args, items=[bell, bell]), 'items[1].name'), (dict(self.args, items=[dict(bell, joint='none')]), 'items[0].joint'), (dict(self.args, items=[dict(bell, count=3)]), 'items[0].count'),
                           (dict(self.args, items=[dict(bell, sound={'size': 1})]), 'items[0].sound.size'), (dict(self.args, items=[dict(bell, sound={'material': 'tin'})]), 'items[0].sound.material'),
                           (dict(self.args, items=[dict(bell, sound={'shape': 'bar', 'material': 'steel', 'size': 5, 'thickness': 40})]), 'items[0].sound'), (dict(self.args, clothes=['none']), 'clothes[0]'),
                           (dict(self.args, items=[dict(bell, facing=[0, 0, 0])]), 'items[0].facing'), (dict(self.args, ground='x'), 'ground'), (dict(self.args, open=1), 'open'),
                           ({'items': [dict(hits, hits=[[0, 0]])], 'seconds': 1}, 'items[0].hits[0]'), ({'items': [hits], 'seconds': 1, 'jolt': .01}, '')):
            with self.subTest(path=path, args=str(args)[-120:]), self.assertRaises(CompareRefused) as caught:
                motion_sound.run(args, self.runs, self.folder)
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
