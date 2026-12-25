import base64
import json
import os
import struct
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
        for mark in ('@NONCE@', '@SCRIPT@', '@VIEW3D@'):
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


if __name__ == '__main__':
    unittest.main()
