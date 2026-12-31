import base64
import json
import os
import re
import shutil
import struct
import subprocess
import unittest
import urllib.request
from unittest import mock

import local_page
import model_review as mr
import review_store as rs
from test_review_store import JPEG, StoreCase, two_cubes
from usage_guide import CLIENT_TEXT_LIMIT


class ToolCase(StoreCase):
    def setUp(self):
        super().setUp()
        self.addCleanup(local_page.close_all)

    def call(self, name, _environ=None, **args):
        content = mr.run(name, args, self.runs, self.root, _environ or {})
        self.content = content
        return json.loads(content[0]['text'])

    def open(self):
        return self.call('review_open', model=self.job(two_cubes()), title='Two boxes')


class ToolTests(ToolCase):
    def test_texts_and_schemas(self):
        self.assertEqual(set(mr.TOOLS), set(mr.DESCRIPTIONS))
        for name in mr.TOOLS:
            self.assertLess(len(mr.DESCRIPTIONS[name]), CLIENT_TEXT_LIMIT, name)
            json.dumps(mr.tool_schema(name))

    def test_open_list_and_reopen(self):
        first = self.open()
        self.assertTrue(first['page']['url'].startswith('http://127.0.0.1:'))
        self.assertEqual((first['title'], first['model']['faces'], first['parts']), ('Two boxes', 12, None))
        self.assertEqual([r['review'] for r in self.call('review_open')['reviews']], [first['review']])
        self.assertEqual(self.call('review_open', review=first['review'])['page']['url'], first['page']['url'])
        with mock.patch.dict(os.environ, {'BOUNDED_MCP_LOCAL_PAGES': '0'}):
            self.assertIsNone(self.call('review_open', review=first['review'])['page']['url'])

    def test_the_whole_round(self):
        review = self.open()['review']
        done = self.call('review_edit', review=review, by='Checker', ops=[
            {'op': 'part_add', 'key': 'left', 'name': '左', 'where': {'piece_at': [0, 0, 0]}},
            {'op': 'note_add', 'text': 'too flat', 'at': [0, .5, 0]}])
        self.assertEqual([p['part'] for p in done['parts']['parts']], ['left'])
        rs.edit(review, [{'op': 'note_add', 'text': 'round this', 'at': [3, .5, 0], 'picture': JPEG, 'view': {'eye': [0, 0, 9], 'target': [0, 0, 0]}}],
                rs.PERSON, root=self.root)
        read = self.call('review_read', review=review)
        self.assertEqual([(n['by'], n['part']) for n in read['note_list']], [('Checker', 'left'), ('person', None)])
        self.assertEqual(len(self.call('review_read', review=review, part='left')['note_list']), 1)
        one = self.call('review_read', review=review, note=2)
        self.assertEqual(self.content[1]['mimeType'], 'image/jpeg')
        self.assertTrue(base64.b64decode(self.content[1]['data']).startswith(b'\xff\xd8\xff'))
        self.assertIn('view', one['note'])
        carried = self.call('review_carry', review=review, model=self.job(two_cubes(.1), 2))
        self.assertEqual(carried['model']['version'], 2)
        self.assertIn('carried', carried)
        self.call('review_edit', review=review, ops=[{'op': 'note_edit', 'note': 2, 'status': 'fixed', 'reply': 'rounded'}])
        self.assertEqual(len(self.call('review_read', review=review)['note_list']), 1)
        self.assertEqual(self.call('review_read', review=review, status='fixed')['note_list'][0]['replies'][0]['text'], 'rounded')

    def test_file_edited_in_place_as_data_and_from_the_import_folder(self):
        review = self.open()['review']
        self.call('review_edit', review=review, ops=[{'op': 'note_add', 'text': 'one', 'at': [0, .5, 0]}])
        self.refuses('review', self.call, 'review_import', review=review)
        out = os.path.join(self.base, 'out')
        os.mkdir(out)
        from file_export import EXPORT_DIR_ENV
        sent = self.call('review_export', {EXPORT_DIR_ENV: out}, review=review)
        self.assertEqual(os.listdir(out), [sent['export_folder']])
        self.assertNotEqual(self.call('review_export', {EXPORT_DIR_ENV: out}, review=review)['export_folder'], sent['export_folder'])
        value = sent['data']
        value['notes'][0]['text'] = 'changed elsewhere'
        with open(os.path.join(self.root, review, 'review.json'), 'w', encoding='utf-8') as handle:
            json.dump(value, handle)
        self.assertEqual(self.call('review_import', review=review)['imported']['changed'], 1)
        self.assertEqual(self.call('review_read', review=review)['note_list'][0]['text'], 'changed elsewhere')
        value['notes'][0]['text'] = 'inline'
        self.call('review_import', review=review, data=value, by='Other AI')
        self.assertEqual(self.call('review_read', review=review)['note_list'][0]['text'], 'inline')
        self.refuses('data.review', self.call, 'review_import', review=review, data=dict(value, review='f' * 32))

    def test_refusals(self):
        review = self.open()['review']
        self.refuses('', self.call, 'review_read')
        self.refuses('status', self.call, 'review_read', review=review, status='x')
        self.refuses('note', self.call, 'review_read', review=review, note=5)
        self.refuses('ops', self.call, 'review_edit', review=review, ops=[{'op': 'note_add', 'text': 'x', 'at': [0, 0, 0], 'picture': JPEG}])
        self.refuses('revision', self.call, 'review_edit', review=review, ops=[], revision='1')
        with self.assertRaises(rs.ReviewError):  # only the page speaks as the person
            self.call('review_edit', review=review, by='person', ops=[{'op': 'title', 'title': 'x'}])


class PageTests(ToolCase):
    def setUp(self):
        super().setUp()
        self.reply = self.open()
        self.url = self.reply['page']['url']

    def fetch(self, name='', body=None):
        origin = self.url[:self.url.index('/', 8)]
        request = urllib.request.Request(self.url + name, None if body is None else json.dumps(body).encode(),
                                         {'Content-Type': 'application/json', 'Origin': origin} if body is not None else {})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as reply:
            return reply.read()

    def test_page_and_mesh(self):
        page = self.fetch().decode()
        for mark in ('@NONCE@', '@SCRIPT@', '@VIEW3D@', '@OFFLINE@', '@DATA@', '@POLICY@'):
            self.assertNotIn(mark, page)
        data = self.fetch('mesh')
        size, = struct.unpack('<I', data[:4])
        head = json.loads(data[4:4 + size])
        self.assertEqual((size % 4, head['points'], head['faces'], head['triangles']), (0, 16, 12, 24))
        self.assertEqual(len(data), 4 + size + 12 * 16 + 12 * 24 + 4 * 24 + 4 * 16)

    def test_person_writes_through_the_page(self):
        done = json.loads(self.fetch('ops', {'ops': [{'op': 'note_add', 'text': 'here', 'at': [0, .5, 0], 'picture': JPEG}]}))
        note = done['state']['notes'][0]
        self.assertEqual((note['by'], note['picture'], done['results'][0]['note']), ('person', True, 1))
        self.assertTrue(self.fetch('picture_1').startswith(b'\xff\xd8\xff'))
        self.assertEqual(json.loads(self.fetch('revision'))['revision'], done['state']['revision'])
        text = json.loads(self.fetch('file'))['text']
        value = json.loads(text)
        value['notes'][0]['text'] = 'there'
        back = json.loads(self.fetch('import', {'text': json.dumps(value)}))
        self.assertEqual((back['report']['changed'], back['state']['notes'][0]['text']), (1, 'there'))


class ServerTests(unittest.TestCase):
    def test_refusal_names_the_field_and_starts_no_worker(self):
        from production_adapter import ProductionServer
        calls = []
        server = ProductionServer(lambda *a, **k: calls.append(a))
        server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'x', 'version': '1'}}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'review_read', 'arguments': {'review': 'x'}}})
        self.assertEqual((reply['error']['code'], reply['error']['data']['path'], calls), (-32602, 'review', []))


class OfflinePageTests(ToolCase):
    """The page as one file: it holds the review, and its answers are those of the store."""

    def page(self, review):
        reply = self.call('review_export', review=review, page=True)
        self.assertIsNone(reply['data'])
        with open(os.path.join(self.root, review, 'review.html'), encoding='utf-8') as page:
            text = page.read()
        return text, dict(re.findall(r'<script type="application/json" id="([^"]+)">(.*?)</script>', text, re.S))

    def test_the_file(self):
        review = self.open()['review']
        rs.edit(review, [{'op': 'note_add', 'text': '</script><b>', 'at': [0, .5, 0], 'picture': JPEG}], rs.PERSON, root=self.root)
        text, blocks = self.page(review)
        self.assertIn("default-src 'none'", text)
        self.assertNotRegex(text, r'@(NONCE|SCRIPT|VIEW3D|OFFLINE|DATA|POLICY)@')
        state = json.loads(blocks['review-state'])
        self.assertEqual((state['review'], state['notes'][0]['text']), (review, '</script><b>'))
        self.assertTrue(state['notes'][0]['picture'].startswith('data:image/jpeg;base64,'))
        self.assertEqual(base64.b64decode(blocks['review-mesh']), mr.Page(review, self.root).get('mesh')[1])

    @unittest.skipUnless(shutil.which('node'), 'needs node')
    def test_written_on_another_computer_and_read_back(self):
        review = self.open()['review']
        rs.edit(review, [{'op': 'note_add', 'text': 'first', 'at': [0, .5, 0]}], rs.PERSON, root=self.root)
        _, blocks = self.page(review)
        ops = [{'op': 'part_add', 'name': 'Left box'}, {'op': 'part_add', 'name': '右'}, {'op': 'assign', 'part': 'Left_box', 'where': {'piece_at': [0, .5, 0]}},
               {'op': 'assign', 'part': 'part_1', 'where': {'smooth_at': [3, .5, 0], 'angle': 30}},
               {'op': 'spread', 'seeds': [{'part': 'part_1', 'at': [3, .5, 0]}], 'overwrite': False},
               {'op': 'note_edit', 'note': 1, 'reply': 'yes', 'status': 'closed'},
               {'op': 'note_add', 'text': 'second', 'at': [3, .6, .1], 'picture': JPEG, 'view': {'eye': [0, 0, 9], 'target': [0, 0, 0]}},
               {'op': 'note_add', 'text': 'patch', 'where': {'faces': [[2, 2]]}}]
        script = 'const B = %s; globalThis.document = {getElementById: function (i) { return B[i] ? {textContent: B[i]} : null; }};\n%s\n' % (
            json.dumps(blocks), mr.read_asset('review_offline.js'))
        script += ('localReview.ask("ops", {ops: %s}).then(function () { return localReview.ask("file"); }).then(function (v) { process.stdout.write(v.text); }, '
                   'function (e) { console.error(e.message); process.exit(1); });' % json.dumps(ops))
        saved = json.loads(subprocess.run(['node', '-'], input=script.encode('utf-8'), stdout=subprocess.PIPE, check=True, timeout=30).stdout.decode('utf-8'))
        # the same operations by the store, on a copy
        state = rs.load(review, self.root)
        work = rs.Work(state, rs.mesh_of(state, rs.folder_of(review, self.root)), 'x')
        rs.run_ops(work, ops)
        work.finish()
        here = rs.document(state)
        self.assertEqual(saved['parts'], here['parts'])
        for a, b in zip(saved['notes'], here['notes']):
            self.assertEqual([a.get(k) for k in ('kind', 'status', 'text', 'at', 'normal', 'faces')], [b.get(k) for k in ('kind', 'status', 'text', 'at', 'normal', 'faces')])
        # somebody adds a note here before the file comes back
        rs.edit(review, [{'op': 'note_add', 'text': 'meanwhile', 'at': [0, -.5, 0]}], rs.PERSON, root=self.root)
        done = self.call('review_import', data=saved)
        self.assertEqual((done['review'], done['imported']['added'], done['imported']['conflicts']), (review, 4, []))
        state = rs.load(review, self.root)
        self.assertEqual([n['text'] for n in state['notes']], ['first', 'meanwhile', 'second', 'patch'])
        self.assertEqual((state['notes'][0]['status'], state['notes'][0]['replies'][0]['by'], state['notes'][2]['by']), ('closed', 'person (file)', 'person (file)'))
        self.assertIsNotNone(rs.load(review, self.root)['notes'][2]['picture'])
        self.assertEqual(self.call('review_import', data=saved)['imported']['added'], 0)


if __name__ == '__main__':
    unittest.main()
