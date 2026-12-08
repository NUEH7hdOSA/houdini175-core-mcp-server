import unittest,types,threading,uuid
from pathlib import Path
from unittest import mock
from runtime_bootstrap import start_test,start_approved,BootstrapError
class FakeHip:
 def __init__(self):self.callbacks=[];self.scene='untitled.hip';self.fail=None
 def path(self):return self.scene
 def addEventCallback(self,fn):
  if self.fail=='before':raise RuntimeError('add failed')
  self.callbacks.append(fn)
  if self.fail=='after':raise RuntimeError('add failed after attachment')
 def removeEventCallback(self,fn):
  if fn not in self.callbacks:raise RuntimeError('Callback not registered')
  self.callbacks.remove(fn)
 def eventCallbacks(self):return tuple(self.callbacks)
class FakeUI:
 def __init__(self):self.callbacks=[lambda:None];self.fail=None;self.remove_fail=False
 def addEventLoopCallback(self,fn):
  if self.fail=='before':raise RuntimeError('failed')
  self.callbacks.append(fn)
  if self.fail=='after':raise RuntimeError('failed after attachment')
 def removeEventLoopCallback(self,fn):
  if self.remove_fail:raise RuntimeError('remove failed')
  if fn not in self.callbacks:raise RuntimeError('Callback not registered')
  self.callbacks.remove(fn)
 def eventLoopCallbacks(self):return tuple(self.callbacks)
class FakeHou:
 _codex_bootstrap_fake=True
 def __init__(self):self.ui=FakeUI();self.hipFile=FakeHip();self.session=types.SimpleNamespace()
 def isUIAvailable(self):return True
 def applicationVersion(self):return (17,5,460)
class Backend:
 def __init__(self):self.calls=0
 def status(self):self.calls+=1;return {'test':True}
 def create_box(self,values):self.calls+=1;return {'bounds':list(values)}
class IO:
 def __init__(self):self.started=False;self.finished=threading.Event();self.reason=None
 def start(self):self.started=True
class Tests(unittest.TestCase):
 def setup_start(self,hou=None,**kw):
  self.hou=hou or FakeHou();self.io=IO();self.backend=Backend();self.entropy=[]
  def fixed(n):self.entropy.append(n);return b'a'*n
  parent=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);parent.mkdir()
  self.kw=dict(root_parent=str(parent),expected_pid=123,random_source=fixed,pid=lambda:123,backend_factory=lambda h,s:self.backend,io_factory=lambda *a:self.io)
  self.kw.update(kw)
  with mock.patch('os.urandom',side_effect=AssertionError('SYSTEM RNG FORBIDDEN')):
   return start_test(self.hou,**self.kw)
 def test_default_gate_never_calls_rng_or_callbacks(self):
  hou=FakeHou()
  with mock.patch('os.urandom',side_effect=AssertionError('RNG')):
   with self.assertRaises(BootstrapError):start_approved(hou,123)
   with self.assertRaises(BootstrapError):start_approved(hou,123,enable=True)
  self.assertEqual(len(hou.ui.callbacks),1)
 def test_fixed_dummy_start_stop_retains_unrelated_callbacks(self):
  c=self.setup_start();self.assertEqual(self.entropy,[16,32]);self.assertTrue(self.io.started)
  self.assertEqual(len(self.hou.ui.callbacks),2);self.assertEqual(len(self.hou.hipFile.callbacks),1)
  c.stop();c.stop();self.assertEqual(len(self.hou.ui.callbacks),1);self.assertFalse(self.hou.hipFile.callbacks)
  self.assertTrue(c.lease.revoked);self.assertFalse(hasattr(self.hou.session,'mcp_preview_stop'))
 def test_target_mismatch_and_name_collision_before_entropy(self):
  hou=FakeHou();hou.session.mcp_preview_stop='user-owned';calls=[]
  for h,p in ((hou,123),(FakeHou(),124)):
   with self.assertRaises(BootstrapError):self.setup_start(h,expected_pid=p)
   calls.extend(self.entropy)
  self.assertEqual(calls,[]);self.assertEqual(hou.session.mcp_preview_stop,'user-owned')
 def test_add_failure_after_attachment_removes_only_own(self):
  hou=FakeHou();hou.ui.fail='after'
  with self.assertRaises(BootstrapError) as error:self.setup_start(hou)
  self.assertTrue(error.exception.controller.lease.revoked)
  self.assertEqual(len(hou.ui.callbacks),1);self.assertFalse(hou.hipFile.callbacks);self.assertFalse(self.io.started)
 def test_stop_does_not_remove_replaced_handle(self):
  c=self.setup_start();self.hou.session.mcp_preview_stop='replacement';c.stop()
  self.assertEqual(self.hou.session.mcp_preview_stop,'replacement')
 def test_hip_event_stops_and_scene_guard_rejects(self):
  c=self.setup_start();self.hou.hipFile.callbacks[0]('AfterLoad');self.assertTrue(c.lease.revoked)
  c=self.setup_start();self.hou.hipFile.scene='other.hip'
  result=c.session.dispatch({'session':c.sid,'capability':c.lease.key,'id':'1'*32,'operation':'status','arguments':{}})
  self.assertIn('error',result);self.assertEqual(self.backend.calls,0);c.tick();self.assertTrue(c.closed)
 def test_failure_matrix_revokes_and_never_starts_io(self):
  for location in ('ui_before','hip_before','hip_after'):
   hou=FakeHou()
   if location.startswith('ui'):hou.ui.fail='before'
   else:hou.hipFile.fail=location.split('_')[1]
   with self.assertRaises(BootstrapError) as e:self.setup_start(hou)
   self.assertTrue(e.exception.controller.lease.revoked);self.assertFalse(self.io.started)
   self.assertEqual(len(hou.ui.callbacks),1);self.assertFalse(hou.hipFile.callbacks)
   self.assertTrue(e.exception.controller.stop()['callback_cleanup_confirmed'])
 def test_io_start_failure_and_async_failure_stop(self):
  class Failed(IO):
   def start(self):self.started=True;raise RuntimeError('start failed')
  with self.assertRaises(BootstrapError) as e:self.setup_start(io_factory=lambda *a:Failed())
  self.assertTrue(e.exception.controller.closed);self.assertTrue(e.exception.controller.lease.revoked)
  c=self.setup_start();c.lease.revoke();c.tick();self.assertTrue(c.closed)
 def test_failed_cleanup_is_not_automatically_retried(self):
  c=self.setup_start();self.hou.ui.remove_fail=True
  result=c.stop();self.assertFalse(result['callback_cleanup_confirmed'])
  with mock.patch.object(self.hou.ui,'removeEventLoopCallback',side_effect=AssertionError('automatic retry')):
   c.tick();c.stop()
  self.hou.ui.remove_fail=False
  self.assertTrue(self.hou.session.mcp_preview_stop()['callback_cleanup_confirmed'])
 def test_expiry_during_registration_never_publishes(self):
  clock=[100.];hou=FakeHou();add=hou.ui.addEventLoopCallback
  def late(fn):add(fn);clock[0]=190.
  hou.ui.addEventLoopCallback=late
  with self.assertRaises(BootstrapError) as e:self.setup_start(hou,clock=lambda:clock[0])
  self.assertTrue(e.exception.controller.lease.revoked);self.assertFalse(self.io.started)
  self.assertEqual(len(hou.ui.callbacks),1)
 def test_entropy_failure_does_not_register_or_allocate_session(self):
  for source in (lambda n:b'x',lambda n:None):
   with self.assertRaises(BootstrapError) as e:self.setup_start(random_source=source)
   self.assertIsNone(e.exception.controller);self.assertEqual(len(self.hou.ui.callbacks),1)
 def test_renamed_worker_is_not_treated_as_gui_main_thread(self):
  outcomes=[]
  def worker():
   try:self.setup_start();outcomes.append('accepted')
   except BootstrapError:outcomes.append('rejected')
  t=threading.Thread(target=worker,name='MainThread');t.start();t.join()
  self.assertEqual(outcomes,['rejected'])
 def test_real_io_observes_launcher_abort_and_only_fake_callbacks_stop(self):
  import time
  from runtime_io import make_runtime_io
  from mailbox_transport import Mailbox
  from runtime_handoff import consume_runtime_handoff
  from runtime_launcher import launch_child
  c=self.setup_start(io_factory=make_runtime_io)
  limit=time.monotonic()+3
  while not (Path(c.root)/'ready.json').exists() and time.monotonic()<limit:time.sleep(.01)
  self.assertTrue((Path(c.root)/'ready.json').exists())
  lease=consume_runtime_handoff(Mailbox(c.root,c.sid,c.lease.key))
  with self.assertRaises(RuntimeError):launch_child(Path(c.root),lease,[],popen=mock.Mock(side_effect=OSError('failed')))
  limit=time.monotonic()+3
  while not c.closed and time.monotonic()<limit:
   for callback in list(self.hou.ui.callbacks):callback()
   time.sleep(.01)
  c.io.join(3)
  self.assertFalse(c.io.is_alive());self.assertTrue(c.closed);self.assertTrue(c.lease.revoked)
  self.assertEqual(len(self.hou.ui.callbacks),1);self.assertFalse(self.hou.hipFile.callbacks)
if __name__=='__main__':unittest.main()
