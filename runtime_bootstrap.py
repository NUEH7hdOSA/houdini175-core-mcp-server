"""Dormant bootstrap. Import does not access Houdini, create credentials or register callbacks."""
import binascii,os,threading
from session_core import Session
from owner_pump import OwnerPump
from runtime_lease import RuntimeLease,TEST_MODE,RUNTIME_MODE
from test_lease import LeaseError
from file_security import check_path
PRODUCTION_ENABLED=False
BASE=os.path.dirname(os.path.abspath(__file__))
HANDLE='mcp_preview_stop'
class BootstrapError(Exception):pass

def is_main_thread():
 # Python 3 exposes main_thread(); CPython 2.7/Houdini needs its actual
 # _MainThread instance type. A mutable thread name is never sufficient.
 if hasattr(threading,'main_thread'):return threading.current_thread() is threading.main_thread()
 return isinstance(threading.current_thread(),threading._MainThread)

def hex_bytes(source,size):
 raw=source(size)
 if not isinstance(raw,bytes) or len(raw)!=size:raise BootstrapError('Entropy source failed')
 return binascii.hexlify(raw).decode('ascii')

def target_ok(hou,expected_pid,pid):
 return (type(expected_pid) is int and expected_pid>0 and pid()==expected_pid and hou.isUIAvailable()
         and tuple(hou.applicationVersion())==(17,5,460))

class GuardBackend(object):
 def __init__(self,controller,backend):self.controller=controller;self.backend=backend
 def check(self):
  c=self.controller
  if not target_ok(c.hou,c.expected_pid,c.pid) or c.hou.hipFile.path()!=c.scene:raise BootstrapError('Target session changed')
 def status(self):self.check();return self.backend.status()
 def create_box(self,values):self.check();return self.backend.create_box(values)

class Controller(object):
 def __init__(self,hou,expected_pid,pid,sid,lease,root,backend):
  self.hou=hou;self.expected_pid=expected_pid;self.pid=pid;self.sid=sid;self.lease=lease;self.root=root
  self.scene=hou.hipFile.path();self.owner=threading.current_thread().ident
  self.session=Session(sid,lease.key,GuardBackend(self,backend));self.pump=OwnerPump(self.session,lease)
  self.closed=False;self.ui_state=False;self.hip_state=False;self.io=None
  self.stop_handle=lambda:self.stop(retry_cleanup=True);self.ui_callback=lambda:self.tick();self.hip_callback=lambda *a:self.stop()
 def stop(self,retry_cleanup=False):
  if threading.current_thread().ident!=self.owner:raise BootstrapError('Owner thread required')
  self.closed=True;self.pump.stop()
  for state,remove,inventory,callback in (('ui_state',self.hou.ui.removeEventLoopCallback,self.hou.ui.eventLoopCallbacks,self.ui_callback),('hip_state',self.hou.hipFile.removeEventCallback,self.hou.hipFile.eventCallbacks,self.hip_callback)):
   if getattr(self,state) and (getattr(self,state)!='cleanup_failed' or retry_cleanup):
    try:remove(callback);setattr(self,state,False)
    except Exception:
     # Houdini 17.5 remove raises when add failed before attachment. Inspect
     # presence; never remove any other callback and never retry removal here.
     try:absent=not any(item is callback for item in inventory())
     except Exception:absent=False
     setattr(self,state,False if absent else 'cleanup_failed')
  cleanup=not self.ui_state and not self.hip_state
  if cleanup and getattr(self.hou.session,HANDLE,None) is self.stop_handle:delattr(self.hou.session,HANDLE)
  return {'stopped':True,'geometry_retained':True,'callback_cleanup_confirmed':cleanup}
 def tick(self):
  if self.closed:return
  try:
   if not self.session.active or not target_ok(self.hou,self.expected_pid,self.pid) or self.hou.hipFile.path()!=self.scene:
    self.stop();return
   self.pump.step()
   if self.pump.closed:self.stop()
  except Exception:self.stop()

def _start(hou,expected_pid,random_source,pid,backend_factory,io_factory,root_parent,mode,clock=None):
 c=None;lease=None;phase='target'
 try:
  if not target_ok(hou,expected_pid,pid):raise BootstrapError('Target session mismatch')
  if not is_main_thread():raise BootstrapError('GUI startup must run on the Python main thread')
  phase='stop_handle_collision'
  if hasattr(hou.session,HANDLE):raise BootstrapError('Existing stop handle is protected')
  phase='entropy'
  sid=hex_bytes(random_source,16);key=hex_bytes(random_source,32)
  lease=RuntimeLease(sid,key,90,mode,clock)
  phase='allocation';parent=os.path.abspath(root_parent)
  check_path(BASE,parent)
  root=os.path.join(parent,sid);os.mkdir(root)
  for name in ('inbox','outbox'):os.mkdir(os.path.join(root,name))
  phase='backend';c=Controller(hou,expected_pid,pid,sid,lease,root,backend_factory(hou,sid))
  setattr(hou.session,HANDLE,c.stop_handle)
  phase='hip_registration';c.hip_state='registration_uncertain';hou.hipFile.addEventCallback(c.hip_callback);c.hip_state=True
  lease.require()
  phase='ui_registration';c.ui_state='registration_uncertain';hou.ui.addEventLoopCallback(c.ui_callback);c.ui_state=True
  lease.require()
  phase='io_start';c.io=io_factory(root,c.pump,lease);c.io.start()
  return c
 except Exception:
  if lease:lease.revoke()
  if c:c.stop()
  failure=BootstrapError('Bootstrap failed or refused; no automatic retry')
  failure.controller=c
  failure.phase=phase
  raise failure

def start_test(hou,expected_pid,random_source,pid=os.getpid,backend_factory=None,io_factory=None,root_parent=None,clock=None):
 if getattr(hou,'_codex_bootstrap_fake',False) is not True or backend_factory is None or io_factory is None or root_parent is None:raise BootstrapError('Explicit fixed-dummy fake-backend context required')
 return _start(hou,expected_pid,random_source,pid,backend_factory,io_factory,root_parent,TEST_MODE,clock)

def start_approved(hou,expected_pid,enable=False):
 # Gate is deliberately disabled. Never exercised with real entropy or GUI in this phase.
 if PRODUCTION_ENABLED is not True or enable is not True:raise BootstrapError('Production bootstrap disabled; explicit session approval required')
 if not target_ok(hou,expected_pid,os.getpid) or hasattr(hou.session,HANDLE) or not is_main_thread():raise BootstrapError('Target or stop handle refused before startup')
 from hom_backend import PreviewBackend
 from runtime_io import make_runtime_io
 parent=os.path.join(BASE,'session-runs')
 if not os.path.exists(parent):os.mkdir(parent)
 return _start(hou,expected_pid,os.urandom,os.getpid,lambda h,s:PreviewBackend(h,s,use_undo=True),make_runtime_io,parent,RUNTIME_MODE)
