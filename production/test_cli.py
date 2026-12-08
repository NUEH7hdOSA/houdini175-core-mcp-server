import unittest,subprocess,sys,json,pathlib
from test_schema import sample
class Tests(unittest.TestCase):
 def test_nonfinite_id_wire_response_and_no_job_directory(self):
  root=pathlib.Path(__file__).resolve().parent;runs=root/'runs';before=set(runs.iterdir()) if runs.exists() else set()
  messages=[json.dumps({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}}),json.dumps({'jsonrpc':'2.0','method':'notifications/initialized'}),json.dumps({'jsonrpc':'2.0','id':'BAD_ID','method':'tools/call','params':{'name':'sop_graph_job','arguments':sample()}}).replace('"BAD_ID"','1e999'),json.dumps({'jsonrpc':'2.0','id':2,'method':'ping'})]
  proc=subprocess.run([sys.executable,'-B',str(root/'production_adapter.py')],input='\n'.join(messages)+'\n',cwd=root,capture_output=True,text=True,timeout=10)
  self.assertEqual(proc.returncode,0);out=[json.loads(s) for s in proc.stdout.splitlines()];self.assertEqual(len(out),3);self.assertIsNone(out[1]['id']);self.assertIn('error',out[1]);self.assertEqual(out[2]['id'],2);self.assertEqual(before,set(runs.iterdir()) if runs.exists() else set())
 def test_oversized_wire_line_exits_without_job(self):
  root=pathlib.Path(__file__).resolve().parent
  proc=subprocess.run([sys.executable,'-B',str(root/'production_adapter.py')],input='x'*33000+'\n',cwd=root,capture_output=True,text=True,timeout=10)
  self.assertEqual(proc.returncode,0);self.assertEqual(proc.stdout,'')
if __name__=='__main__':unittest.main()
