import unittest
from adapter import AdapterServer

class Client:
    def __init__(self):self.calls=[]
    def invoke(self,op,args):self.calls.append((op,args));return {'result':{'backend':'fake'}}

class Tests(unittest.TestCase):
    def test_lifecycle_schema_and_fixed_operations(self):
        client=Client();server=AdapterServer(client)
        def ask(method,params=None):return server.handle({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
        self.assertIn('error',ask('tools/call',{'name':'gui_status'}))
        ask('initialize',{'protocolVersion':'2025-03-26'});server.handle({'jsonrpc':'2.0','method':'notifications/initialized'})
        tools=ask('tools/list',{'cursor':None,'_meta':None})['result']['tools']
        self.assertEqual({t['name'] for t in tools},{'gui_status','gui_create_preview_box','gui_stop'})
        self.assertTrue(tools[0]['annotations']['readOnlyHint'])
        self.assertFalse(tools[1]['annotations']['readOnlyHint'])
        self.assertIn('result',ask('tools/call',{'name':'gui_status','arguments':{}}))
        self.assertIn('error',ask('tools/call',{'name':'gui_create_preview_box','arguments':{'path':'/'}}))
        self.assertIn('error',ask('tools/call',{'name':'exec','arguments':{'code':'bad'}}))
        self.assertEqual(client.calls,[('status',{})])
        self.assertIn('error',ask('tools/call',{'name':'houdini_version','arguments':{}}))

class ModeTests(unittest.TestCase):
 def test_live_mode_description_discloses_current_session_editing(self):
  server=AdapterServer(Client(),live_mode=True)
  server.handle({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}})
  server.handle({'jsonrpc':'2.0','method':'notifications/initialized'})
  response=server.handle({'jsonrpc':'2.0','id':2,'method':'tools/list','params':{}})
  for tool in response['result']['tools']:
   self.assertIn('LIVE GUI',tool['description']);self.assertNotIn('DUMMY',tool['description'])

class FailureTests(unittest.TestCase):
 def test_publication_uncertainty_permanently_stops_this_client(self):
  from adapter import SessionClient
  class Box:
   count=0
   def is_closed(self):return False
   def prepare(self,*a):return b'fixed'
   def publish_request(self,raw):self.count+=1;raise RuntimeError('publication succeeded then bookkeeping failed')
  box=Box();client=SessionClient(box)
  for _ in range(2):
   with self.assertRaises(Exception):client.invoke('status',{})
  self.assertEqual(box.count,1)
if __name__=='__main__':unittest.main()
