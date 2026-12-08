"""Explicit PUBLIC DUMMY lease only. No production credential generation/acceptance."""
import json,time,timeit,threading
from session_core import is_hex
from mailbox_transport import DUMMY_KEY
class LeaseError(Exception):pass
class TestLease(object):
 def __init__(self,sid,ttl,clock=None):
  if not is_hex(sid,32) or type(ttl) not in (int,float) or not 0<ttl<=90:raise LeaseError('Invalid test lease')
  self.sid=sid;self.clock=clock or timeit.default_timer;self.expires=self.clock()+ttl
  self.wall_expires_ms=int(time.time()*1000+ttl*1000);self.revoked=False;self.bound=False;self.lock=threading.Lock()
 def require(self):
  if self.revoked or self.clock()>=self.expires:raise LeaseError('Test lease expired or revoked')
 def revoke(self):self.revoked=True
 def bind_adapter(self):
  self.require()
  if not self.lock.acquire(False):raise LeaseError('Adapter binding busy')
  try:
   if self.bound:raise LeaseError('Adapter already bound')
   self.bound=True
  finally:self.lock.release()
 def pipe_message(self):
  self.require()
  return json.dumps({'mode':'PUBLIC_DUMMY_ONLY','session':self.sid,'key':DUMMY_KEY,'expires_ms':self.wall_expires_ms},sort_keys=True).encode('ascii')
 @classmethod
 def from_pipe(cls,raw,sid,clock=None):
  if len(raw)>1024:raise LeaseError('Test lease size limit')
  try:
   body=json.loads(raw.decode('ascii'))
   if set(body)!={'mode','session','key','expires_ms'} or body['mode']!='PUBLIC_DUMMY_ONLY' or body['session']!=sid or body['key']!=DUMMY_KEY:raise ValueError()
   remaining=(body['expires_ms']-int(time.time()*1000))/1000.
   return cls(sid,remaining,clock)
  except (ValueError,TypeError,KeyError):raise LeaseError('Test lease rejected')
