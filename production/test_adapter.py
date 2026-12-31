import os
import json
from pathlib import Path
import re
import unittest
from production_adapter import ProductionServer
from test_schema import sample
class Tests(unittest.TestCase):
 def setUp(self):
  self.calls=[]
  def runner(n,a):self.calls.append((n,a));return {'new_files':True}
  self.s=ProductionServer(runner)
  self.s.handle({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
  self.s.handle({'jsonrpc':'2.0','method':'notifications/initialized'})
 def call(self,name,args):
  self.next_id=getattr(self,'next_id',1)+1
  return self.s.handle({'jsonrpc':'2.0','id':self.next_id,'method':'tools/call','params':{'name':name,'arguments':args}})
 def test_list(self):
  value=self.s.handle({'jsonrpc':'2.0','id':2,'method':'tools/list'})
  self.assertEqual({t['name'] for t in value['result']['tools']},{'sop_graph_job','cop2_soil_job','textured_soil_job','hda_library_job','list_import_files','list_hip_files','inspect_assembly','hip_inspect_job','hip_edit_job','hip_rig_job','cloth_motion_job','character_swap','server_status','job_result','sop_graph_estimate','assembly_job','assembly_estimate','sop_graph_examples','usage_guide','tool_help','run_batch','session_library','compare_skinned', 'compare_rebind', 'motion_check', 'measurement_report','clothes_check','clothes_fit','weights_check','picture_compare','picture_trace','character_rig','section_loft','parts_check','expression_morphs','hair_locks','uv_view','assembly_controls_job', 'review_open', 'review_read', 'review_edit', 'review_carry', 'review_export', 'review_import', 'mesh_untangle', 'picture_fit', 'variation_check', 'mesh_deform', 'array_changes', 'skeleton_check', 'motion_contacts', 'motion_view', 'skin_update', 'projection_check', 'model_look', 'cord_motion', 'motion_sound', 'picture_generate'})
 def test_a_job_refused_before_houdini_says_why_and_does_not_count(self):
  import job_runner
  server=ProductionServer(job_runner.run_job)
  server.handle({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
  server.handle({'jsonrpc':'2.0','method':'notifications/initialized'})
  graph=dict(sample(),nodes=[{'id':'m','type':'job_output','params':{'job':'0'*32,'sha256':'1'*64,'part':'','max_points':10}}],connections=[],output='m')
  value=server.handle({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'sop_graph_job','arguments':graph}})
  self.assertIn('result',value,value)
  text=value['result']['content'][0]['text']
  self.assertTrue(value['result']['isError'])
  self.assertIn('no job '+'0'*32+' in this server folder',text)
  self.assertNotIn(str(job_runner.BASE),text)
  self.assertEqual(server.jobs,0)
 def test_valid_graph_dispatch(self):
  v=self.call('sop_graph_job',sample());self.assertFalse(v['result']['isError']);self.assertEqual(len(self.calls),1)
 def test_readme_soil_example_matches_advertised_tool_contract(self):
  readme = Path(__file__).with_name('README.md').read_text(encoding='utf-8')
  example = re.search(r'^## COP2 土素材の呼び出し\s*\n\n```json\n(.+?)\n```', readme, re.MULTILINE | re.DOTALL)
  self.assertIsNotNone(example, 'README must include the COP2 call example')
  payload = json.loads(example[1])
  self.assertEqual(set(payload), {'name', 'arguments'})
  self.assertEqual(payload['name'], 'cop2_soil_job')
  listed = self.s.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'})
  advertised = {tool['name']: tool['inputSchema'] for tool in listed['result']['tools']}
  self.assertIn(payload['name'], advertised)
  schema = advertised[payload['name']]
  args = payload['arguments']
  self.assertIsInstance(args, dict)
  self.assertLessEqual(set(schema['required']), set(args))
  self.assertLessEqual(set(args), set(schema['properties']))
  for key, value in args.items():
   with self.subTest(argument=key):
    self.assert_documented_value(value, schema['properties'][key])
  self.assertEqual(self.calls, [])

 def assert_documented_value(self, value, rules):
  types = {'string': (str,), 'integer': (int,), 'number': (int, float), 'array': (list,)}
  self.assertIn(type(value), types[rules['type']])
  if 'enum' in rules:
   self.assertIn(value, rules['enum'])
  if 'minimum' in rules:
   self.assertGreaterEqual(value, rules['minimum'])
  if 'maximum' in rules:
   self.assertLessEqual(value, rules['maximum'])
  if rules['type'] == 'array':
   self.assertGreaterEqual(len(value), rules['minItems'])
   self.assertLessEqual(len(value), rules['maxItems'])
   for item in value:
    self.assert_documented_value(item, rules['items'])
 def test_rejected_input_has_no_backend_side_effect(self):
  v=sample();v['nodes'][0]['type']='python'
  self.assertIn('error',self.call('sop_graph_job',v));self.assertEqual(self.calls,[])
  self.assertIn('error',self.call('cop2_soil_job',{'recipe':'x','size':128}));self.assertEqual(self.calls,[])
 def test_nonfinite_or_invalid_ids_rejected_before_backend(self):
  import json
  for ident in (float('inf'),float('-inf'),float('nan'),True,{},[]):
   value=self.s.handle({'jsonrpc':'2.0','id':ident,'method':'tools/call','params':{'name':'sop_graph_job','arguments':sample()}})
   self.assertIn('error',value);self.assertIsNone(value['id']);json.dumps(value,allow_nan=False)
  self.assertEqual(self.calls,[])
 def test_job_count_bound_and_unknown(self):
  for i in range(6):self.call('sop_graph_job',sample())
  self.assertTrue(self.call('sop_graph_job',sample())['result']['isError']);self.assertEqual(len(self.calls),6)
  self.assertIn('error',self.call('python',{}))
@unittest.skipUnless(os.name == 'nt', 'runs a worker in a Windows Job Object')
class SopObjFailureTests(unittest.TestCase):
    def invoke(self, worker, delivery=None, mock_timeout=None):
        import subprocess
        import sys
        import uuid
        from unittest import mock

        import job_runner

        real_run = job_runner.run_worker
        directory = Path(__file__).resolve().parent / 'test-runs' / ('diagnostic-' + uuid.uuid4().hex)
        directory.mkdir(parents=True)
        # An own installation path: the one-job lock is per installation, so a real job on this PC cannot interfere.
        with mock.patch.object(job_runner, 'BASE', directory), mock.patch.object(
                job_runner, 'HFS', directory / 'hfs'), mock.patch.object(job_runner, 'require_houdini'):
            with mock.patch.object(job_runner, 'run_worker') as launch:
                def launch_fixture(argv, **kwargs):
                    if mock_timeout is not None:
                        kwargs['timeout'] = mock_timeout
                    return real_run([sys.executable, '-I', '-c', worker], **kwargs)
                launch.side_effect = launch_fixture
                server = ProductionServer(job_runner.run_job)
                server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                               'params': {'protocolVersion': '2025-03-26'}})
                server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
                arguments = sample()
                if delivery is not None:
                    arguments['delivery'] = delivery
                response = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                                          'params': {'name': 'sop_graph_job', 'arguments': arguments}})
                self.assertEqual(launch.call_count, 1, response)
            run, = (directory / 'runs').iterdir()
            artifacts = run / 'artifacts'
            files = {p.name for p in artifacts.iterdir()} if artifacts.exists() else set()
            log_name = 'TIMEOUT.json' if mock_timeout is not None else 'PROCESS.json'
            process = json.loads((run / log_name).read_text(encoding='utf-8'))
            return json.loads(json.dumps(response)), run.name, files, process

    written = """
from pathlib import Path
root = Path('artifacts')
root.mkdir()
for file in ('geometry.hip', 'geometry.bgeo.sc', 'geometry.obj'):
    (root / file).write_bytes(b'Synthetic worker artifact')
"""

    def test_obj_readback_failure_preserves_job_error_and_explains_partial_artifacts(self):
        response, job, files, process = self.invoke(self.written + """
import hashlib, json, os, sys
raw = sys.stdin.buffer.read()
pre = {'cwd': str(Path.cwd()), 'pid': os.getpid(), 'stage': 'before_geometry',
       'stdin_sha256': hashlib.sha256(raw).hexdigest()}
Path('PRE_GEOMETRY.json').write_text(json.dumps(pre))
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' before_load')
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' load_raised', flush=True)
print('Private native diagnostic', file=sys.stderr)
sys.exit(1)
""")
        self.assertTrue(response['result']['isError'])
        self.assertEqual(set(response['result']), {'isError', 'content'})
        text, = response['result']['content']
        self.assertEqual(text['type'], 'text')
        for phrase in ('do not automatically retry', 'Stage: OBJ readback', 'Job ID: ' + job,
                       'Worker exit: 1', 'standard OBJ load raised a Houdini operation error'):
            self.assertIn(phrase, text['text'])
        self.assertNotIn('readback passed', text['text'])
        self.assertNotIn('Verified geometry readback', text['text'])
        self.assertNotIn('Private native diagnostic', text['text'])
        self.assertNotIn(str(Path(__file__).parent), text['text'])
        self.assertEqual(files, {'geometry.hip', 'geometry.bgeo.sc', 'geometry.obj'})
        self.assertEqual(process['exit'], 1)

    def test_request_identity_uses_the_current_worker_input(self):
        for different in (False, True):
            with self.subTest(different=different):
                worker = '''
import hashlib, json, os, sys
from pathlib import Path
raw = sys.stdin.buffer.read()
args = json.loads(raw)
if DIFFERENT:
    args['nodes'][0]['id'] = 'other'
    raw = json.dumps(args, allow_nan=False).encode('ascii')
pre = {'cwd': str(Path.cwd()), 'pid': os.getpid(), 'stage': 'before_geometry',
       'stdin_sha256': hashlib.sha256(raw).hexdigest()}
Path('PRE_GEOMETRY.json').write_text(json.dumps(pre))
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' before_load')
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' load_raised', flush=True)
sys.exit(1)
'''.replace('DIFFERENT', repr(different))
                response, job, _, process = self.invoke(worker)
                self.assertTrue(response['result']['isError'])
                self.assertEqual(process['standard_obj_request']['status'],
                                 'different' if different else 'match')
                text = response['result']['content'][0]['text']
                self.assertIn(job, text)
                if different:
                    self.assertNotIn('obj_checkpoint', process)
                    self.assertNotIn('verified_native_artifacts', process)
                    self.assertIn('differs from the submitted request', text)
                else:
                    self.assertIn('Stage: OBJ readback', text)

    def test_unbound_read_error_marker_cannot_certify_native_files(self):
        response, job, files, process = self.invoke(self.written + """
import sys
print('SOP_OBJ_READBACK_FAILED_AFTER_HIP_BGEO_CHECK_V1', flush=True)
sys.exit(1)
""")
        self.assertTrue(response['result']['isError'])
        self.assertNotIn('obj_checkpoint', process)
        text = response['result']['content'][0]['text']
        self.assertNotIn('Stage: OBJ readback', text)
        self.assertNotIn('readback passed', text)

    def test_obj_markers_require_verified_input_even_on_failed_exit(self):
        for exit_code in (1, 0xC0000409):
            with self.subTest(exit_code=exit_code):
                worker = """
import ctypes
from pathlib import Path
prefix = 'SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' '
print(prefix + 'before_load')
print(prefix + 'load_raised', flush=True)
ctypes.windll.kernel32.ExitProcess(CODE)
""".replace('CODE', str(exit_code))
                response, job, _, process = self.invoke(worker)
                self.assertTrue(response['result']['isError'])
                self.assertEqual(process['exit'], exit_code)
                self.assertEqual(process['standard_obj_request']['status'], 'unverified')
                self.assertNotIn('obj_checkpoint', process)
                self.assertNotIn('obj_load_error_record', process)
                self.assertEqual(process['obj_checkpoint_status'], 'unverified_request')
                self.assertNotIn('Stage: OBJ readback', response['result']['content'][0]['text'])
                self.assertNotIn('load raised a Houdini', response['result']['content'][0]['text'])
                self.assertGreater(process['worker_io']['stdout']['observed_bytes'], 0)
                if exit_code != 1:
                    self.assertIn('0xC0000409', response['result']['content'][0]['text'])

    def test_timeout_preserves_obj_stage_only_for_matching_input(self):
        for bound in (False, True):
            with self.subTest(bound=bound):
                worker = """
import hashlib, json, os, sys, time
from pathlib import Path
raw = sys.stdin.buffer.read()
if BOUND:
    data = {'pid': os.getpid(), 'cwd': str(Path.cwd()), 'stage': 'before_geometry',
            'stdin_sha256': hashlib.sha256(raw).hexdigest()}
    Path('PRE_GEOMETRY.json').write_text(json.dumps(data))
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' before_load', flush=True)
time.sleep(60)
""".replace('BOUND', repr(bound))
                response, _, _, process = self.invoke(worker, mock_timeout=3)
                message = response['result']['content'][0]['text']
                self.assertTrue(response['result']['isError'] and process['timed_out'])
                self.assertIn('timed out', message)
                self.assertEqual('Immediately before the standard OBJ load call' in message, bound)
                self.assertEqual(process.get('obj_checkpoint'), 'before_load' if bound else None)
                self.assertEqual(process['process_tree']['active_processes'], 0)

    def test_native_only_worker_output_does_not_set_obj_checkpoint(self):
        response, _, _, process = self.invoke("""
from pathlib import Path
print('SOP_OBJ_CHECKPOINT_V1 ' + Path.cwd().name + ' before_load', flush=True)
raise SystemExit(1)
""", delivery='hip_bgeo')
        self.assertTrue(response['result']['isError'])
        self.assertNotIn('standard_obj_request', process)
        self.assertNotIn('obj_checkpoint', process)
        self.assertGreater(process['worker_io']['stdout']['observed_bytes'], 0)

    def test_native_output_verification_uses_current_worker_request(self):
        import hashlib
        from unittest import mock
        from native_readback import verified_native_delivery

        job = str(Path.cwd() / 'isolated-native-job')
        request = json.dumps({'delivery': 'hip_bgeo'})
        setup = {'pid': 23, 'cwd': job, 'stage': 'before_geometry',
                 'stdin_sha256': hashlib.sha256(request.encode('ascii')).hexdigest(),
                 'python_and_core_match': True, 'effective_temp': {'status': 'match'},
                 'effective_preferences': {'status': 'match'}}
        startup_failures = ({'python_and_core_match': 1},
                            {'effective_temp': {'status': 'unconfirmed'}},
                            {'effective_preferences': None})
        for changes in ({'pid': 24}, {'cwd': job + '-old'}, {'stage': 'after_geometry'},
                        {'stdin_sha256': '0' * 64}, None, {}, *startup_failures):
            with self.subTest(startup=changes):
                with mock.patch('written_obj.read_private') as read, \
                        mock.patch('native_readback.read_result_bytes',
                                   side_effect=ValueError('artifact inspection entered')) as result:
                    if changes is None:
                        read.side_effect = FileNotFoundError()
                    else:
                        read.return_value = json.dumps(dict(setup, **changes)).encode('utf8')
                    if changes == {}:
                        expected = 'artifact inspection entered'
                    elif changes in startup_failures:
                        expected = 'Native worker runtime or isolation not verified'
                    else:
                        expected = 'Native worker input evidence differs'
                    with self.assertRaisesRegex(ValueError, expected):
                        verified_native_delivery(job, 23, request)
                    self.assertEqual(result.call_count, int(changes == {}))

    def test_standard_output_requires_runtime_and_isolation_before_receipt_checks(self):
        from unittest import mock

        worker = self.written + '''
import hashlib, json, os, sys
raw = sys.stdin.buffer.read()
pre = {'pid': os.getpid(), 'cwd': str(Path.cwd()), 'stage': 'before_geometry',
       'stdin_sha256': hashlib.sha256(raw).hexdigest(), 'python_and_core_match': True,
       'effective_temp': {'status': 'match'}, 'effective_preferences': {'status': 'unconfirmed'}}
Path('PRE_GEOMETRY.json').write_text(json.dumps(pre))
'''
        with mock.patch('job_runner.verified_sop_result') as verify:
            response, _, _, process = self.invoke(worker)
        verify.assert_not_called()
        self.assertTrue(response['result']['isError'])
        self.assertEqual(process['standard_obj_request']['status'], 'match')
        self.assertIs(process['standard_obj_request']['startup_verified'], False)
        self.assertIn('isolation not verified', process['verification_error'])
        self.assertIs(process['sop_readback_verified'], False)

    def test_early_failure_keeps_generic_error(self):
        response, job, files, process = self.invoke("import sys; sys.exit(1)")
        self.assertTrue(response['result']['isError'])
        text, = response['result']['content']
        self.assertEqual(text['type'], 'text')
        first, second, third = text['text'].split('\n')
        self.assertEqual(first, 'Isolated job unavailable/failed; partial files retained, do not automatically retry.')
        self.assertTrue(second.startswith('Request SHA-256: '))
        self.assertRegex(third, r'^id: r[1-9][0-9]*\Z')
        self.assertEqual(files, set())
        self.assertEqual(process['exit'], 1)

    def test_artifact_names_and_stderr_do_not_prove_native_checks(self):
        response, job, files, process = self.invoke(self.written + """
import sys
print('SOP_OBJ_READBACK_FAILED_AFTER_HIP_BGEO_CHECK_V1', file=sys.stderr)
sys.exit(1)
""")
        text, = response['result']['content']
        self.assertTrue(response['result']['isError'])
        self.assertNotIn(job, text['text'])
        self.assertNotIn('readback passed', text['text'])
        self.assertEqual(files, {'geometry.hip', 'geometry.bgeo.sc', 'geometry.obj'})

    def test_exit_zero_and_unbound_report_do_not_prove_obj_readback(self):
        response, job, files, process = self.invoke(self.written + """
(root / 'RESULT.json').write_text('{"own_obj_reloaded": true}')
""")
        self.assertTrue(response['result']['isError'])
        text, = response['result']['content']
        self.assertIn('Standard OBJ readback evidence', text['text'])
        self.assertIn(job, text['text'])
        self.assertIs(process['sop_readback_verified'], False)
        self.assertEqual(process['exit'], 0)



class SessionDispatchTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.server = ProductionServer(self.run_counted)
        self.server.handle(self.request(1, 'initialize', {'protocolVersion': '2025-03-26'}))
        self.server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})

    def run_counted(self, name, arguments):
        self.calls.append(name)
        return {'count': len(self.calls)}

    @staticmethod
    def request(ident, method, params=None):
        return {'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params or {}}

    def job(self, ident):
        return self.request(ident, 'tools/call', {'name': 'sop_graph_job', 'arguments': sample()})

    def test_replayed_obj_does_not_dispatch_or_spend_another_slot(self):
        job = self.job(4)
        first = self.server.handle(job)
        self.assertFalse(first['result']['isError'])
        replay = self.server.handle([job, self.job('4'), self.request(5, 'ping')])
        self.assertEqual([r['id'] for r in replay], [4, '4', 5])
        self.assertEqual(replay[0]['error']['code'], -32600)
        self.assertFalse(replay[1]['result']['isError'])
        self.assertEqual(self.server.jobs, 2)
        self.assertEqual(len(self.calls), 2)

    def test_failed_worker_id_remains_used(self):
        def fail(name, arguments):
            self.calls.append(name)
            raise RuntimeError('simulated failed worker')
        self.server.runner = fail
        job = self.job(4)
        results = self.server.handle([job, job])
        self.assertTrue(results[0]['result']['isError'])
        self.assertEqual(results[1]['error']['code'], -32600)
        self.assertEqual(len(self.calls), 1)

    def test_batches_respect_handshake_and_notification_silence(self):
        server = ProductionServer(self.run_counted)
        init = self.request(17, 'initialize', {'protocolVersion': '2025-03-26'})
        answers = server.handle([init, self.job(18)])
        self.assertEqual([a['error']['code'] for a in answers], [-32600, -32000])
        self.assertFalse(server.initialized)
        self.assertIsNone(server.handle([{'jsonrpc':'2.0', 'method':'notifications/initialized', 'params': 1}]))
        self.assertFalse(server.ready)
        self.assertEqual(self.calls, [])

    def test_mixed_invalid_entries_keep_later_requests_and_ids(self):
        batch = [None, [], self.job(True), self.job(3.25), self.request(22, 'ping'),
                 self.job(22), self.job(23)]
        answers = self.server.handle(batch)
        self.assertEqual([r['id'] for r in answers], [None, None, None, None, 22, 22, 23])
        self.assertTrue(all(r['error']['code']==-32600 for r in answers[:4]))
        self.assertEqual(answers[5]['error']['code'], -32600)
        self.assertFalse(answers[-1]['result']['isError'])
        self.assertEqual(self.calls, ['sop_graph_job'])
        self.assertEqual(self.server.handle([])['error']['code'], -32600)

if __name__=='__main__':unittest.main()


