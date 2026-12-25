import base64
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import review_store as rs
from test_review_mesh import cube, grid, obj

JPEG = 'data:image/jpeg;base64,' + base64.b64encode(b'\xff\xd8\xff' + b'x' * 20).decode()


def two_cubes(shift=0.):
    p, f = cube((shift, 0., 0.))
    q, g = cube((3. + shift, 0., 0.), 1., 8)
    return obj(p + q, f + g)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.base)
        self.runs, self.root = os.path.join(self.base, 'runs'), os.path.join(self.base, 'reviews')

    def job(self, data, number=1, name='geometry.obj', **extra):
        """A finished job folder with one geometry file; returns its model source."""
        ident = '%032x' % number
        out = os.path.join(self.runs, ident, 'artifacts')
        os.makedirs(out)
        with open(os.path.join(out, name), 'wb') as handle:
            handle.write(data)
        digest = hashlib.sha256(data).hexdigest()
        files = {name: {'sha256': digest}, 'geometry.bgeo.sc': {'sha256': 'b' * 64}}
        for path, value in ((os.path.join(out, 'RESULT.json'), {'files': files}),
                            (os.path.join(self.runs, ident, 'PROCESS.json'), dict({'sop_readback_verified': True}, **extra))):
            with open(path, 'w') as handle:
                json.dump(value, handle)
        return {'job': ident, 'sha256': digest}

    def start(self, data=None):
        self.source = self.job(data or two_cubes())
        return rs.create(self.source, self.runs, 'Test', self.root)['id']

    def edit(self, review, *ops, **kw):
        return rs.edit(review, list(ops), kw.pop('by', 'ai'), root=self.root, **kw)

    def refuses(self, path, call, *args, **kw):
        with self.assertRaises(rs.ReviewError) as caught:
            call(*args, **kw)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)


class SourceTests(StoreCase):
    def test_sources(self):
        source = self.job(two_cubes())
        state = rs.create(dict(source, sha256='b' * 64), self.runs, root=self.root)  # the BGEO hash names the job too
        self.assertEqual((state['model']['kind'], state['model']['faces'], state['revision']), ('obj', 12, 1))
        self.refuses('model.sha256', rs.create, dict(source, sha256='c' * 64), self.runs, root=self.root)
        self.refuses('model.job', rs.create, {'job': 'd' * 32, 'sha256': 'b' * 64}, self.runs, root=self.root)
        self.refuses('model', rs.create, {'path': 'C:/x.obj'}, self.runs, root=self.root)
        self.refuses('model.job', rs.create, self.job(b'x', 2, 'geometry.hip'), self.runs, root=self.root)
        self.refuses('model.job', rs.create, self.job(two_cubes(), 3, sop_readback_verified=False), self.runs, root=self.root)
        with open(os.path.join(self.runs, source['job'], 'artifacts', 'geometry.obj'), 'ab') as handle:
            handle.write(b'\n')
        self.refuses('model.sha256', rs.create, source, self.runs, root=self.root)
        self.assertEqual([r['title'] for r in rs.listing(self.root)], ['job ' + source['job']])


class EditTests(StoreCase):
    def test_parts(self):
        review = self.start()
        state, results = self.edit(review, {'op': 'part_add', 'name': '左の箱', 'where': {'piece_at': [0, 0, .5]}},
                                   {'op': 'part_add', 'name': 'Right box', 'where': {'box': {'center': [3, 0, 0], 'size': [1.2, 1.2, 1.2]}}},
                                   {'op': 'assign', 'part': None, 'where': {'smooth_at': [3, .5, 0], 'angle': 10}})
        self.assertEqual([(p['key'], p['name'], p['faces']) for p in state['parts']],
                         [('part_1', '左の箱', [[0, 6]]), ('Right_box', 'Right box', [[6, 3], [10, 2]])])
        self.assertEqual(results[0], {'op': 'part_add', 'part': 'part_1', 'faces': 6, 'changed': 6})
        state, _ = self.edit(review, {'op': 'part_edit', 'part': 'part_1', 'key': 'left', 'color': '#ABCDEF'},
                             {'op': 'assign', 'part': 'left', 'where': {'all': True, 'free': True}}, {'op': 'part_delete', 'part': 'Right_box'})
        self.assertEqual([(p['key'], p['color'], p['faces']) for p in state['parts']], [('left', '#abcdef', [[0, 6], [9, 1]])])

    def test_spread(self):
        review = self.start()
        state, results = self.edit(review, {'op': 'part_add', 'key': 'a'}, {'op': 'part_add', 'key': 'b'},
                                   {'op': 'spread', 'seeds': [{'part': 'a', 'at': [0, .5, 0]}, {'part': 'b', 'at': [3, .5, 0]}]})
        self.assertEqual([p['faces'] for p in state['parts']], [[[0, 6]], [[6, 6]]])
        self.assertEqual(results[2]['without_part'], 0)

    def test_notes(self):
        review = self.start()
        state, results = self.edit(review, {'op': 'note_add', 'text': 'もっと丸く', 'at': [.1, .7, 0], 'picture': JPEG,
                                            'view': {'eye': [0, 3, 3], 'target': [0, 0, 0]}},
                                   {'op': 'note_add', 'text': 'cut', 'path': [[0, .5, 0], [.4, .5, 0]]},
                                   {'op': 'note_add', 'text': 'all this', 'where': {'piece_at': [3, 0, .5]}}, by='person')
        self.assertEqual([n['kind'] for n in state['notes']], ['point', 'line', 'area'])
        self.assertEqual(state['notes'][0]['place']['at'], [.1, .5, 0])
        self.assertAlmostEqual(results[0]['distance'], .2)
        folder = os.path.join(self.root, review)
        with open(os.path.join(folder, 'note_1.jpg'), 'rb') as handle:
            self.assertEqual(handle.read(3), b'\xff\xd8\xff')
        state, _ = self.edit(review, {'op': 'note_edit', 'note': 1, 'status': 'fixed', 'reply': 'done'}, {'op': 'note_delete', 'note': 2})
        self.assertEqual((state['notes'][0]['status'], state['notes'][0]['replies'][0]['by']), ('fixed', 'ai'))
        self.assertEqual(self.edit(review, {'op': 'note_add', 'text': 'x', 'at': [0, 0, 0]})[1][0]['note'], 4)  # numbers are never reused

    def test_a_refused_operation_changes_nothing(self):
        review = self.start()
        before = rs.load(review, self.root)
        good = {'op': 'part_add', 'key': 'a'}
        for path, op in (('ops[1].op', {'op': 'run'}), ('ops[1]', {'op': 'assign', 'part': 'a'}),
                         ('ops[1].part', {'op': 'assign', 'part': 'zz', 'where': {'all': True}}),
                         ('ops[1].where', {'op': 'assign', 'part': 'a', 'where': {'all': True, 'note': 1}}),
                         ('ops[1].key', {'op': 'part_add', 'key': 'a'}), ('ops[1].key', {'op': 'part_add', 'key': 'a b'}),
                         ('ops[1].key', {'op': 'part_add', 'key': 'ab\n'}),
                         ('ops[1].text', {'op': 'note_add', 'text': '  ', 'at': [0, 0, 0]}),
                         ('ops[1].at[1]', {'op': 'note_add', 'text': 'x', 'at': [0, float('nan'), 0]}),
                         ('ops[1].picture', {'op': 'note_add', 'text': 'x', 'at': [0, 0, 0], 'picture': 'data:image/png;base64,AAAA'}),
                         ('ops[1].note', {'op': 'note_edit', 'note': True}),
                         ('ops[1].where.faces', {'op': 'assign', 'part': 'a', 'where': {'faces': [[0, 13]]}})):
            self.refuses(path, self.edit, review, good, op)
        self.assertEqual(rs.load(review, self.root), before)
        self.refuses('revision', self.edit, review, good, revision=99)
        self.refuses('by', rs.check_by, 'Person')
        self.refuses('review', rs.load, '../' + 'a' * 29, self.root)


class CarryTests(StoreCase):
    def marked(self):
        review = self.start()
        self.edit(review, {'op': 'part_add', 'key': 'left', 'where': {'piece_at': [0, 0, .5]}},
                  {'op': 'note_add', 'text': 'a', 'at': [.2, .5, .1]}, {'op': 'note_add', 'text': 'b', 'where': {'piece_at': [3, 0, .5]}})
        return review

    def test_moved_points_keep_every_mark(self):
        review = self.marked()
        state, report = rs.carry(review, self.job(two_cubes(10.), 2), self.runs, self.root)
        self.assertEqual((report['matched_by'], report['look_at'], report['lost_parts']), ('face numbers', [], []))
        self.assertEqual(state['notes'][0]['place']['at'], [10.2, .5, .1])
        self.assertEqual((state['parts'][0]['faces'], state['notes'][1]['faces']), ([[0, 6]], [[6, 6]]))
        self.assertEqual(state['model']['version'], 2)
        self.assertTrue(os.path.isfile(os.path.join(self.root, review, 'state_1.json')))

    def test_other_faces_follow_the_surface_and_say_what_was_lost(self):
        review = self.marked()
        p, f = cube()
        tri = [t for q in f for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]
        state, report = rs.carry(review, self.job(obj(p, tri), 2), self.runs, self.root)
        self.assertEqual(report['matched_by'], 'nearest surface')
        self.assertEqual(state['parts'][0]['faces'], [[0, 12]])
        self.assertEqual(report['look_at'], [2])
        self.assertEqual([n['position'] for n in state['notes']], ['ok', 'lost'])
        self.assertEqual(state['notes'][0]['place']['at'], [.2, .5, .1])


class FileTests(StoreCase):
    def setUp(self):
        StoreCase.setUp(self)
        self.review = self.start()
        self.edit(self.review, {'op': 'part_add', 'key': 'left', 'name': '左', 'where': {'piece_at': [0, 0, .5]}},
                  {'op': 'note_add', 'text': 'a', 'at': [.2, .5, .1]}, {'op': 'note_add', 'text': 'b', 'at': [3, .5, 0]}, by='person')

    def file(self):
        value, data = rs.export(self.review, self.root)
        self.assertEqual(json.loads(data.decode('utf-8')), value)
        return json.loads(data.decode('utf-8'))

    def back(self, value, mode='merge', by='other'):
        return rs.import_document(self.review, rs.read_document(rs.dump(value)), mode, by, self.root)

    def test_untouched_file_changes_nothing(self):
        value = self.file()
        state, report = self.back(value)
        self.assertEqual((report['added'], report['changed'], report['conflicts']), (0, 0, []))
        self.assertEqual(rs.document(state)['notes'], value['notes'])
        self.assertEqual(rs.document(state)['parts'], value['parts'])

    def test_another_ai_edits_the_file(self):
        value = self.file()
        value['notes'][0].update(status='fixed', replies=[{'by': 'robot', 'text': 'rounder now'}])
        value['notes'].append({'at': [0, 0, .9], 'text': 'new', 'by': 'person'})
        value['parts'].append({'key': 'right', 'name': 'R', 'faces': [[6, 6]]})
        value['parts'][0]['faces'] = [[0, 5]]
        state, report = self.back(value)
        self.assertEqual((report['added'], report['changed']), (2, 2))
        self.assertEqual((state['notes'][0]['status'], state['notes'][0]['replies'][0]['by']), ('fixed', 'robot'))
        self.assertEqual((state['notes'][2]['place']['at'], state['notes'][2]['by']), ([0, 0, .5], 'other'))  # not the person's words
        self.assertEqual([p['faces'] for p in state['parts']], [[[0, 5]], [[6, 6]]])

    def test_changes_made_meanwhile_survive(self):
        value = self.file()
        self.edit(self.review, {'op': 'note_edit', 'note': 1, 'text': 'a, better', 'reply': 'also'}, {'op': 'note_delete', 'note': 2},
                  {'op': 'assign', 'part': 'left', 'where': {'faces': [[8, 1]]}}, by='person')
        value['notes'][0]['status'] = 'fixed'
        value['parts'][0]['faces'] = [[1, 5]]
        state, report = self.back(value)
        self.assertEqual([(n['id'], n['text'], n['status'], len(n['replies'])) for n in state['notes']], [(1, 'a, better', 'fixed', 1)])
        self.assertEqual(state['parts'][0]['faces'], [[1, 5], [8, 1]])
        self.assertEqual([c['field'] for c in report['conflicts']], ['faces'])
        value['notes'][0]['text'] = 'mine'
        self.assertEqual(self.back(value)[1]['conflicts'][-1], {'note': 1, 'field': 'text', 'replaced': 'a, better'})

    def test_missing_entries(self):
        value = self.file()
        value['notes'], value['parts'] = value['notes'][:1], []
        state, report = self.back(value)
        self.assertEqual((len(state['notes']), report['missing_in_file_kept']), (2, 2))
        state, report = self.back(value, 'replace')
        self.assertEqual((len(state['notes']), len(state['parts']), report['deleted']), (1, 0, 2))

    def test_refusals(self):
        value = self.file()
        self.refuses('data.format', rs.read_document, b'{}')
        self.refuses('data', rs.read_document, b'{')
        self.refuses('data.notes', self.back, dict(value, notes=[{'id': 1}, {'id': 1}]))
        self.refuses('data.notes[0].text', self.back, dict(value, notes=[{'at': [0, 0, 0]}]))
        self.refuses('data.notes[0]', self.back, dict(value, notes=[{'text': 'x'}]))
        self.refuses('data.parts', self.back, dict(value, parts=[{'key': '../x'}]))
        self.refuses('data.model', self.back, dict(value, model={'sha256': 'f' * 64}))
        text_only = dict(value, model={}, parts=[], notes=[{'at': [0, 0, 1], 'text': 'x'}])
        self.assertEqual(self.back(text_only)[1]['added'], 1)

    def test_parts_file_for_houdini(self):
        state = rs.load(self.review, self.root)
        info = rs.write_parts(state, self.root)
        self.assertEqual((info['parts'], info['faces_without_part']), ([{'part': 'left', 'name': '左', 'faces': 6}], 6))
        with open(os.path.join(self.root, self.review, rs.parts_name(info['sha256'])), 'rb') as handle:
            data = handle.read()
        self.assertIn(b'\ng left\nf ', data)
        self.assertEqual(hashlib.sha256(data).hexdigest(), info['sha256'])


if __name__ == '__main__':
    unittest.main()
