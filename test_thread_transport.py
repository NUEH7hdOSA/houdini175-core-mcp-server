import unittest,time,threading
from pathlib import Path
from unittest import mock
from test_owner_pump import Backend,request,SID
from owner_pump import OwnerPump,PumpBusy,PumpStopped
from session_core import Session
from test_lease import TestLease,LeaseError
from mailbox_transport import DUMMY_KEY
from thread_transport import IOProxy
class Tests(unittest.TestCase):
 def test_io_timeout_revokes_before_late_owner_dispatch(self):
  backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  proxy=IOProxy(pump,lease,timeout=.03);out=[]
  t=threading.Thread(target=lambda:out.append(proxy.dispatch(request())));t.start();t.join(1)
  self.assertFalse(t.is_alive());self.assertIn('error',out[0]);pump.step()
  self.assertEqual(backend.calls,[])
 def test_owner_step_never_touches_files_or_sleeps_when_busy(self):
  lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,Backend()),lease)
  pump.lock.acquire()
  try:
   with mock.patch('builtins.open',side_effect=AssertionError('file IO')),mock.patch('time.sleep',side_effect=AssertionError('sleep')):
    self.assertFalse(pump.step())
  finally:pump.lock.release()
 def test_expiry_during_backend_reports_uncertain(self):
  clock=[100.];lease=TestLease(SID,1,clock=lambda:clock[0]);backend=Backend()
  def status():clock[0]=102.;return {'done':True}
  backend.status=status;pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  ticket=pump.submit(request());pump.step()
  self.assertIn('uncertain',ticket.get_nowait()['error']);self.assertTrue(pump.closed)
 def test_stdin_lease_stops_client_before_publication(self):
  from adapter import SessionClient
  lease=TestLease(SID,1);lease.revoke()
  class Forbidden:
   def prepare(self,*args):raise AssertionError('must not publish')
  client=SessionClient(Forbidden(),lease=lease)
  with self.assertRaises(LeaseError):client.invoke('status',{})
 def test_local_stop_with_pending_item_never_dispatches_it(self):
  backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  ticket=pump.submit(request());pump.stop()
  self.assertIn('error',ticket.get_nowait());self.assertFalse(pump.step());self.assertEqual(backend.calls,[])
 def test_busy_handoff_fails_closed_without_dispatch(self):
  backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  pump.submit(request());proxy=IOProxy(pump,lease,timeout=.03)
  result=proxy.dispatch(request(2));self.assertIn('error',result)
  self.assertFalse(pump.step());self.assertEqual(backend.calls,[])
if __name__=='__main__':unittest.main()
