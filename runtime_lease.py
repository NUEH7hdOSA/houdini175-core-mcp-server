"""Capability lease data model. Production creation is gated by runtime_bootstrap."""
import json,time
from test_lease import TestLease,LeaseError
from session_core import is_hex
FIXED_TEST_KEY='61'*32
TEST_MODE='FIXED_DUMMY_BOOTSTRAP_TEST'
RUNTIME_MODE='SESSION_CAPABILITY_V1'
class RuntimeLease(TestLease):
 def __init__(self,sid,key,ttl,mode,clock=None):
  if not is_hex(key,64) or mode not in (TEST_MODE,RUNTIME_MODE):raise LeaseError('Invalid runtime lease')
  if mode==TEST_MODE and key!=FIXED_TEST_KEY:raise LeaseError('Only fixed public dummy key permitted')
  TestLease.__init__(self,sid,ttl,clock);self.key=key;self.mode=mode
 def pipe_message(self):
  self.require()
  return json.dumps({'mode':self.mode,'session':self.sid,'key':self.key,'expires_ms':self.wall_expires_ms},sort_keys=True).encode('ascii')
 @classmethod
 def from_pipe(cls,raw,sid,allow_runtime=False,clock=None):
  if len(raw)>1024:raise LeaseError('Lease size rejected')
  try:
   body=json.loads(raw.decode('ascii'))
   if set(body)!={'mode','session','key','expires_ms'} or body['session']!=sid:raise ValueError()
   if body['mode']==RUNTIME_MODE and allow_runtime is not True:raise ValueError()
   remaining=(body['expires_ms']-int(time.time()*1000))/1000.
   return cls(sid,body['key'],remaining,body['mode'],clock)
  except (ValueError,TypeError,KeyError):raise LeaseError('Runtime lease rejected')
