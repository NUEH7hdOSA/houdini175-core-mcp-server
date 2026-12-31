"""motion_view: the page holds what clothes_check finds, its poses are those of the check, and its notes come back through review_import."""
import hashlib
import json
import os
import re
import shutil
import tempfile
import unittest

import clothes_check
import glb_io
import model_review
import motion_view
import review_store
from compare_skinned import CompareRefused
from number_arrays import unpacked
from test_clothes_check import scene
from unittest import mock


class MotionViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        data = glb_io.write_glb(scene())
        with open(os.path.join(cls.folder, 'a.glb'), 'wb') as out:
            out.write(data)
        cls.source = {'file': 'a.glb', 'sha256': hashlib.sha256(data).hexdigest()}
        cls.args = {'skin': cls.source, 'body': ['body'], 'clothes': ['trousers', 'skirt'], 'motions': ['walk', 'squat']}
        cls.runs, cls.reviews = os.path.join(cls.folder, 'runs'), os.path.join(cls.folder, 'reviews')
        cls.reply = motion_view.run(dict(cls.args, open=False), cls.runs, cls.folder)
        with open(os.path.join(cls.runs, 'pages', cls.reply['page'].split('/')[-1]), encoding='utf-8') as page:
            cls.text = page.read()
        cls.data = json.loads(re.search(r'<script type="application/json" id="motion">(.*?)</script>', cls.text, re.S).group(1))

    def test_same_findings_as_the_check(self):
        check = clothes_check.run(self.args, self.runs, self.folder)
        self.assertEqual((self.reply['ok'], self.reply['findings'], self.reply['times_checked']), (check['ok'], check['findings'], check['times_checked']))
        self.assertFalse(self.reply['ok'])
        rows = [max([0.] + [c[k] for c in row.get('clothes', ()) for k in ('deepest', 'largest')]) for row in self._all_times(check)]
        shown = []
        for n in range(len(self.data['times'])):
            deep = [0.]
            for part in self.data['parts']:
                starts, depths = unpacked(part['found']['starts'], 'I'), unpacked(part['found']['depths'], 'f')
                deep += depths[starts[n]:starts[n + 1]]
            shown.append(max(deep))
        for a, b in zip(rows, shown):
            self.assertAlmostEqual(a, b, places=4)
        self.assertAlmostEqual(max(rows), self.reply['places'][0]['depth'], places=4)

    def _all_times(self, check):
        found = dict(((r['motion'], r['time']), r) for r in check['times_with_findings'])
        names = [m['name'] for m in self.data['motions'] for _ in range(m['count'])]
        return [found.get((name, t), {}) for name, t in zip(names, self.data['times'])]

    def test_poses_and_the_pose_at_rest(self):
        got = clothes_check.Prepared(self.args, clothes_check.validate(self.args), self.runs, self.folder)
        matrices, count, size = unpacked(self.data['matrices'], 'f'), len(self.data['times']), 12 * self.data['joints']
        self.assertEqual(len(matrices), (count + 1) * size)
        for part, own in zip(self.data['parts'], [got.body] + got.clothes):
            points, held = unpacked(part['points'], 'f'), unpacked(part['held'], 'H')
            joints, shares = unpacked(part['joints'], 'H'), unpacked(part['shares'], 'f')
            for n, wanted in ((count, own.rest), (5, own.pose(clothes_check._Matrices(got.read, got.times[5][2])))):
                row, at = matrices[n * size:(n + 1) * size], 0
                for v in range(len(held)):
                    place = [0., 0., 0.]
                    for i in range(at, at + held[v]):
                        m = row[12 * joints[i]:12 * joints[i] + 12]
                        for k in range(3):
                            place[k] += shares[i] * (sum(m[3 * c + k] * points[3 * v + c] for c in range(3)) + m[9 + k])
                    at += held[v]
                    for a, b in zip(place, wanted[v]):
                        self.assertAlmostEqual(a, b, places=4)

    def test_places_are_sorted_and_name_their_moment(self):
        places = self.data['places']
        self.assertEqual([p['depth'] for p in places], sorted((p['depth'] for p in places), reverse=True))
        self.assertEqual(len(places), self.reply['places_found'])
        for p in places:
            self.assertEqual(p['time'], self.data['times'][p['sample']])
            self.assertEqual(p['joint'] is None, p['kind'] == 'through')

    def test_one_file_that_loads_nothing(self):
        self.assertIn("default-src 'none'", self.text)
        self.assertNotRegex(self.text, r'(?i)(src|href)="?https?:|fetch\(|XMLHttpRequest')
        for name in ('worst', 'places', 'chart', 'write', 'save', 'read'):
            self.assertIn('id="%s"' % name, self.text)

    def test_refusals(self):
        for args, path in ((dict(self.args, open=1), 'open'), (dict(self.args, fix={}), ''), (dict(self.args, clothes=['none']), 'clothes[0].mesh'), ({}, '')):
            with self.subTest(path=path), self.assertRaises(CompareRefused) as caught:
                motion_view.run(args, self.runs, self.folder)
            self.assertEqual(caught.exception.path, path)

    def test_notes_of_the_page_become_a_review(self):
        place = self.data['places'][0]
        note = {'kind': 'point', 'status': 'open', 'text': 'looser here', 'by': 'person (file)', 'created': '2026-12-31T00:00:00.000Z', 'at': place['at_rest'],
                'moment': {'motion': place['motion'], 'time': place['time'], 'at': place['at']}, 'mark': {'part': 1, 'triangle': 0, 'weights': [1, 0, 0]}, 'replies': []}
        value = {'format': 'model-review/1', 'title': 'a.glb', 'model': {'label': 'a.glb', 'sha256': self.source['sha256'], 'source': self.data['source']}, 'parts': [], 'notes': [note]}
        ask = lambda name, args: json.loads(model_review.run(name, args, self.runs, self.reviews)[0]['text'])
        with mock.patch.dict(os.environ, {'BOUNDED_MCP_IMPORT_DIR': self.folder}):
            first = ask('review_import', {'data': value})
            again = ask('review_import', {'data': value})
        self.assertEqual((first['imported']['new_review'], first['imported']['added']), (True, 1))
        self.assertEqual((again['review'], again['imported']['new_review'], again['imported']['added']), (first['review'], False, 0))
        read = ask('review_read', {'review': first['review']})['note_list'][0]
        self.assertEqual((read['by'], read['moment']['motion'], read['text']), ('person (file)', place['motion'], 'looser here'))
        for bad, path in ((dict(value, model={}), 'review'), (dict(value, notes=[dict(note, created='x', moment={'time': 1})]), 'data.notes[0].moment')):
            with self.subTest(path=path), self.assertRaises(review_store.ReviewError) as caught:
                ask('review_import', {'data': bad})
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
