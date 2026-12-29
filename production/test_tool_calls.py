"""base and patch, ids that stand for jobs, and short replies (no Houdini)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from input_errors import InputError
from production_adapter import ProductionServer
from recipes import EXAMPLES
from request_book import RequestBook, files_of
from request_patch import apply, pick
from test_recipes import call
from tool_calls import compact_from_env

JOB, SHA, GLB = 'a' * 32, 'b' * 64, 'c' * 64
REPORT = {
    'job_id': JOB, 'version': '17.5.460', 'python': '2.7.15', 'points': 15260, 'primitives': 15244, 'bounds': [-0.123456, 0.123456, 0.0, 0.2],
    'node_types': ['box'] * 26, 'saved_sop_graph': {'nodes': [{'id': 'n%d' % i, 'params': {'size': [1.0, 2.0, 3.0]}} for i in range(26)]},
    'files': {'geometry.bgeo.sc': {'bytes': 1, 'sha256': SHA}, 'geometry.glb': {'bytes': 2, 'sha256': GLB}, 'scene.hip': {'bytes': 3, 'sha256': 'd' * 64}},
    'own_hip_reloaded': True, 'artifact_directory': 'X:\\runs\\a\\artifacts',
    'simulations': [{'id': 'drape', 'cloth': {'warnings': ['not_settled'], 'edges': [0.1234567] * 40, 'motion': {'settled': False}}}],
    'request_sha256': 'e' * 64}


def server(run=None, compact=True, folder=None):
    s = ProductionServer(run or (lambda *a, **k: json.loads(json.dumps(REPORT))), compact, folder)
    s.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
              'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 't', 'version': '1'}}})
    s.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
    return s


def text(reply):
    return json.loads(reply['result']['content'][0]['text'])


class PatchTests(unittest.TestCase):
    def setUp(self):
        self.request = {'nodes': [{'id': 'wing', 'type': 'box', 'params': {'size': [1, 2, 4]}}, {'id': 'raise', 'type': 'xform', 'params': {}}],
                        'connections': [{'src': 'wing', 'dst': 'raise', 'input': 0}], 'output': 'raise', 'render': {'samples': 2, 'camera': {'focal': 50}}}

    def changed(self, patch, **kw):
        before = json.dumps(self.request)
        value = apply(self.request, patch, ('nodes', 'scene', 'render'), **kw)
        self.assertEqual(json.dumps(self.request), before)
        return value

    def test_a_node_is_named_by_its_id_and_params_may_be_left_out(self):
        for path in ('wing.size', 'wing.params.size', 'nodes.wing.size', 'nodes[0].params.size', 'nodes.0.size'):
            self.assertEqual(self.changed({path: [1, 1, 1]})['nodes'][0]['params']['size'], [1, 1, 1], path)
        self.assertEqual(self.changed({'wing': {'size': [3, 3, 3], 'center': [0, 1, 0]}})['nodes'][0]['params'],
                         {'size': [3, 3, 3], 'center': [0, 1, 0]})
        self.assertEqual(self.changed({'nodes': {'wing': {'size*': 2}}})['nodes'][0]['params'], {'size': [2, 4, 8]})
        self.assertEqual(self.changed({'wing.type': 'sphere'})['nodes'][0]['type'], 'sphere')

    def test_multiply_add_append_replace_and_remove(self):
        self.assertEqual(self.changed({'wing.size*': 1.5})['nodes'][0]['params']['size'], [1.5, 3, 6])
        self.assertEqual(self.changed({'wing.size*': [1, 1, .5]})['nodes'][0]['params']['size'], [1, 2, 2])
        self.assertEqual(self.changed({'render.samples+': 1})['render']['samples'], 3)
        self.assertEqual(len(self.changed({'nodes+': {'id': 'x', 'type': 'box', 'params': {}}})['nodes']), 3)
        self.assertEqual(self.changed({'render': {'samples': 3}})['render'], {'samples': 3, 'camera': {'focal': 50}})
        self.assertEqual(self.changed({'render=': {'samples': 3}})['render'], {'samples': 3})
        self.assertNotIn('render', self.changed({'render': None}))
        self.assertEqual(self.changed({'connections.wing>raise': None})['connections'], [])
        gone = self.changed({'wing': None})
        self.assertEqual(([n['id'] for n in gone['nodes']], gone['connections']), (['raise'], []))
        self.assertEqual(self.changed({'scene.objects': [1]})['scene'], {'objects': [1]})

    def test_what_cannot_be_meant_is_refused_with_the_names_there(self):
        for patch, words in (({'wingg.size': 1}, 'wing, raise'), ({'wing.size*': 'a'}, 'number'), ({'wing.center': None}, 'not there'),
                             ({'wing.center*': 2}, 'not set'), ({'nodes[7].id': 'x'}, 'no item 7'), ({'': 1}, 'empty'), ({'wing..size': 1}, 'read'),
                             ({}, 'changes'), ({'output.x': 1}, 'plain value')):
            with self.assertRaises(InputError) as caught:
                self.changed(patch)
            self.assertIn(words, str(caught.exception), patch)
        self.request['nodes'][0]['id'] = 'render'
        with self.assertRaises(InputError) as caught:
            self.changed({'render.size': 1})
        self.assertIn('nodes.render', str(caught.exception))

    def test_pick(self):
        self.assertEqual(pick({'a': [{'id': 'x', 'v': 3}]}, 'a.x.v'), 3)
        with self.assertRaises(InputError):
            pick({'a': 1}, 'b')


class CallTests(unittest.TestCase):
    def test_an_estimate_id_runs_the_job_with_the_same_request(self):
        seen = []
        s = server(lambda name, args, **k: seen.append((name, args)) or dict(REPORT))
        first = text(call(s, 'sop_graph_estimate', EXAMPLES['cloth_drape']['request']))
        self.assertEqual((first['id'], first['ok']), ('r1', True))
        done = text(call(s, 'sop_graph_job', {'base': 'r1'}))
        self.assertEqual(done['id'], 'r2')
        self.assertEqual(seen, [('sop_graph_job', EXAMPLES['cloth_drape']['request'])])

    def test_an_example_is_a_base_and_a_patch_changes_it(self):
        s = server()
        self.assertTrue(text(call(s, 'sop_graph_estimate', {'base': 'cloth_drape', 'patch': {'body.size*': 1.1}}))['ok'])
        kept = text(call(s, 'job_result', {'id': 'r1', 'path': 'request.nodes.body.params.size'}))
        self.assertEqual(kept, {'request': [.55, 1.65, .33]})

    def test_star_uses_the_default_of_a_left_out_value(self):
        s = server()
        call(s, 'sop_graph_estimate', {'nodes': [{'id': 'a', 'type': 'box', 'params': {}}], 'connections': [], 'output': 'a'})
        call(s, 'sop_graph_estimate', {'base': 'r1', 'patch': {'a.size*': 2}})
        self.assertEqual(s.requests.load('r2')['arguments']['nodes'][0]['params'], {'size': [2, 2, 2]})

    def test_a_refused_request_is_corrected_by_its_id(self):
        s = server()
        bad = {'nodes': [{'id': 'a', 'type': 'box', 'params': {'size': [1, 2]}}], 'connections': [], 'output': 'a'}
        error = call(s, 'sop_graph_estimate', bad)['error']
        self.assertEqual(error['data']['path'], 'nodes[0].params.size')
        self.assertNotIn('reason', error['data'])
        fixed = call(s, 'sop_graph_estimate', {'base': error['data']['base'], 'patch': {error['data']['path']: [1, 2, 3]}})
        self.assertTrue(text(fixed)['ok'])

    def test_wrong_bases_are_refused(self):
        s = server()
        call(s, 'sop_graph_estimate', {'base': 'lod'})
        for name, args in (('sop_graph_job', {'base': 'r9'}), ('sop_graph_job', {'base': 'nope'}), ('assembly_job', {'base': 'r1'}),
                           ('sop_graph_job', {'patch': {'a': 1}}), ('sop_graph_job', {'base': 'r1', 'response': 'long'})):
            self.assertEqual(call(s, name, args)['error']['code'], -32602, args)
        self.assertEqual(s.jobs, 0)

    def test_the_short_reply_keeps_what_matters_and_the_rest_is_readable(self):
        s = server()
        reply = call(s, 'sop_graph_job', EXAMPLES['cloth_drape']['request'])['result']['content'][0]['text']
        value = json.loads(reply)
        self.assertLess(len(reply), 700)
        self.assertEqual((value['ok'], value['points'], value['files']), (True, 15260, ['geometry.bgeo.sc', 'geometry.glb', 'scene.hip']))
        self.assertEqual(value['warnings'], ['simulations[drape].cloth: not_settled'])
        self.assertEqual(value['bounds'], [-.1235, .1235, 0, .2])
        self.assertIn('simulations[0].cloth.edges', value['more'])
        self.assertNotIn(SHA, reply)
        self.assertEqual(len(text(call(s, 'job_result', {'id': 'r1', 'path': 'simulations[0].cloth.edges'}))['simulations[0].cloth.edges']), 40)
        self.assertEqual(text(call(s, 'job_result', {'id': 'r1', 'path': '*'}))['reply']['job_id'], JOB)
        full = text(call(s, 'sop_graph_job', {'base': 'r1', 'response': 'full'}))
        self.assertEqual((full['job_id'], full['id']), (JOB, 'r2'))

    def test_after_a_patch_only_the_difference_comes_back(self):
        replies = [dict(REPORT), dict(REPORT, points=99)]
        s = server(lambda *a, **k: replies.pop(0))
        call(s, 'sop_graph_job', {'base': 'lod'})
        value = text(call(s, 'sop_graph_job', {'base': 'r1', 'patch': {'delivery': 'hip_bgeo'}}))
        self.assertEqual(value['points'], 99)
        self.assertNotIn('bounds', value)
        self.assertIn('bounds', value['same_as_r1'])
        self.assertEqual(value['warnings'], ['simulations[drape].cloth: not_settled'])

    def test_a_failed_job_says_why_in_short(self):
        def fail(*a, **k):
            error = RuntimeError('x')
            error.job_id, error.sim_error = JOB, 'the pin group is empty'
            raise error
        s = server(fail)
        reply = call(s, 'sop_graph_job', {'base': 'lod'})
        self.assertTrue(reply['result']['isError'])
        value = text(reply)
        self.assertEqual((value['id'], value['ok']), ('r1', False))
        self.assertIn('the pin group is empty', value['error'])
        self.assertEqual(text(call(s, 'job_result', {}))['newest'][0]['state'], 'failed')

    def test_full_mode_is_as_before(self):
        s = server(compact=False)
        self.assertEqual(text(call(s, 'sop_graph_job', EXAMPLES['lod']['request']))['version'], '17.5.460')
        self.assertTrue(compact_from_env({}))
        self.assertFalse(compact_from_env({'BOUNDED_MCP_REPLY': 'full'}))
        with self.assertRaises(SystemExit):
            compact_from_env({'BOUNDED_MCP_REPLY': 'short'})

    def test_status_and_import_list_are_short(self):
        s = server()
        reply = call(s, 'server_status', {})['result']['content'][0]['text']
        self.assertLess(len(reply), 1200)
        self.assertEqual(json.loads(reply)['jobs_left'], 6)
        self.assertIn('limits', text(call(s, 'server_status', {'response': 'full'})))

    def test_the_list_offers_base_and_requires_nothing_beside_it(self):
        listed = dict((t['name'], t['inputSchema']) for t in server().handle({'jsonrpc': '2.0', 'id': 99, 'method': 'tools/list'})['result']['tools'])
        self.assertIn('base', listed['sop_graph_job']['properties'])
        self.assertNotIn('required', listed['hair_locks'])
        self.assertEqual(listed['compare_skinned']['properties']['base']['type'], 'object')


class BookTests(unittest.TestCase):
    def setUp(self):
        self.folder = os.path.join(tempfile.mkdtemp(), 'requests')
        self.addCleanup(shutil.rmtree, os.path.dirname(self.folder))

    def entry(self, **kw):
        return dict({'tool': 'sop_graph_job', 'arguments': {}, 'state': 'ok', 'reply': REPORT, 'job': JOB, 'at': 'now'}, **kw)

    def test_ids_outlive_a_server_and_two_servers_never_share_one(self):
        one, two = RequestBook(self.folder), RequestBook(self.folder)
        self.assertEqual([one.save(self.entry()), two.save(self.entry(tool='x')), one.save(self.entry())], ['r1', 'r2', 'r3'])
        self.assertEqual(RequestBook(self.folder).load('r2')['tool'], 'x')

    def test_old_entries_go_and_numbers_do_not_come_back(self):
        book = RequestBook(self.folder)
        with mock.patch('request_book.KEEP', 3):
            for _ in range(5):
                last = book.save(self.entry())
        self.assertEqual((last, sorted(os.listdir(self.folder))), ('r5', ['r3.json', 'r4.json', 'r5.json']))
        with self.assertRaises(InputError):
            book.load('r1')

    def test_only_an_id_is_read(self):
        for name in ('../r1', 'r0', 'r1/..', 'x', 3, None):
            with self.assertRaises(InputError):
                RequestBook(self.folder).load(name)

    def test_a_job_id_brings_the_hash_of_the_file_that_fits(self):
        book = RequestBook()
        book.save(self.entry())
        node = book.expand({'nodes': [{'params': {'job': 'r1', 'max_points': 5}}]})['nodes'][0]['params']
        self.assertEqual((node['job'], node['sha256']), (JOB, SHA))
        self.assertEqual(book.expand({'model': {'job': 'r1'}})['model'], {'job': JOB, 'sha256': GLB})
        self.assertEqual(book.expand({'parts': [{'source': {'job': 'r1'}}]})['parts'][0]['source']['sha256'], SHA)
        self.assertEqual(book.expand({'model': {'job': 'r1', 'file': 'geometry.glb'}})['model'], {'job': JOB, 'sha256': GLB})
        self.assertEqual(book.expand({'model': {'job': 'r1', 'sha256': 'cccccccc'}})['model']['sha256'], GLB)
        self.assertEqual(book.expand({'job': 'r1'}), {'job': JOB})
        with self.assertRaises(InputError):
            book.expand({'model': {'job': 'r1', 'file': 'other.glb'}})

    def test_bake_maps_and_parts(self):
        book = RequestBook()
        book.save(self.entry(reply={'bake': {'files': {'normal': {'file': 'normal.png', 'sha256': SHA}, 'ao': {'file': 'ao.png', 'sha256': GLB}}},
                                    'parts': [{'id': 'body', 'copy': {'sha256': GLB, 'converted': {'sha256': SHA}}}]}))
        self.assertEqual(book.expand({'surface': {'bake': {'job': 'r1'}}})['surface']['bake'], {'job': JOB, 'normal': SHA, 'ao': GLB})
        self.assertEqual(book.expand({'a': [{'params': {'job': 'r1', 'part': 'body'}}]})['a'][0]['params']['sha256'], SHA)
        self.assertEqual(book.expand({'a': [{'params': {'job': 'r1', 'file': 'bake/ao.png'}}]})['a'][0]['params']['sha256'], GLB)

    def test_a_part_of_a_reply_as_a_value(self):
        book = RequestBook()
        book.save(self.entry())
        self.assertEqual(book.expand({'n': 'ref:r1.points'}), {'n': 15260})
        with self.assertRaises(InputError):
            book.expand({'n': 'ref:r1.nothing'})

    def test_short_hashes_of_import_files(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        with open(os.path.join(folder, 'a.glb'), 'wb') as out:
            out.write(b'x')
        full = '2d711642b726b04401627ca9fbac32f5c8530fb1903cc4db02258717921a4881'
        with mock.patch.dict('os.environ', {'BOUNDED_MCP_IMPORT_DIR': folder}):
            self.assertEqual(RequestBook().expand({'s': {'file': 'a.glb', 'sha256': full[:8]}})['s']['sha256'], full)
            with self.assertRaises(InputError):
                RequestBook().expand({'s': {'file': 'a.glb', 'sha256': '0' * 8}})

    def test_files_of_leaves_out_what_the_job_read(self):
        self.assertEqual(files_of({'source': {'file': 'in.glb', 'sha256': SHA}, 'file': 'out.glb', 'sha256': GLB}), {'out.glb': GLB})


if __name__ == '__main__':
    unittest.main()
