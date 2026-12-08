import unittest,time,threading
from contextlib import contextmanager
from unittest import mock
import test_mailbox as fixture
from test_owner_pump import Backend,SID,request
from session_core import Session
from test_lease import TestLease
from mailbox_transport import DUMMY_KEY,MailboxError
from owner_pump import OwnerPump
class TransportTests(unittest.TestCase):
 def setUp(self):fixture.Tests.setUp(self)
 def test_delayed_lock_rechecks_request_deadline(self):
  clock=[100.];raw=self.box.prepare('status',{},request_id='0'*31+'1',now=100.,ttl=5.);self.box.publish_request(raw)
  @contextmanager
  def delayed():clock[0]=106.;yield
  with mock.patch('mailbox_transport.time.time',side_effect=lambda:clock[0]),mock.patch.object(self.box,'_lock',delayed):
   with self.assertRaises(MailboxError):self.box.pump(self.session)
  self.assertEqual(self.session.count,0)
 def test_response_expiry_starts_after_dispatch_completion(self):
  clock=[100.];raw=self.box.prepare('status',{},request_id='0'*31+'1',now=100.,ttl=20.);self.box.publish_request(raw)
  def dispatch(req):clock[0]=107.;return {'result':{'done':True}}
  self.session.dispatch=dispatch
  with mock.patch('mailbox_transport.time.time',side_effect=lambda:clock[0]):self.box.pump(self.session)
  valid=False
  try:valid=self.box.read_response(raw,now=107.)=={'result':{'done':True}}
  except MailboxError:pass
  self.assertTrue(valid,'Response expired before it could be received')
 def test_busy_lock_timeout_is_independent_of_wall_clock(self):
  (self.root/'transaction.lock').write_text('busy')
  with mock.patch('time.time',return_value=0.),mock.patch('timeit.default_timer',side_effect=[10.,12.]),mock.patch('time.sleep',side_effect=AssertionError('Wall-clock stall extended lock wait')):
   with self.assertRaises(MailboxError):
    with self.box._lock():self.fail('Busy lock was acquired')
 def test_signed_deadline_is_forwarded_without_changing_core_request_shape(self):
  raw=self.box.prepare('status',{},request_id='0'*31+'1',now=100.,ttl=5.);self.box.publish_request(raw)
  class Recipient(fixture.FakeSession):
   def dispatch(self,req):raise AssertionError('Deadline was dropped')
   def dispatch_bounded(self,req,expires_at,monotonic_expiry):
    self.req=req;self.expires_at=expires_at;return {'result':{'done':True}}
  recipient=Recipient();self.box.pump(recipient,now=101.)
  self.assertEqual(recipient.expires_at,105.)
  self.assertEqual(set(recipient.req),{'session','capability','id','operation','arguments'})
 def test_validated_monotonic_deadline_survives_later_wall_rollback(self):
  raw=self.box.prepare('status',{},request_id='0'*31+'1',now=100.,ttl=5.);self.box.publish_request(raw)
  class Recipient(fixture.FakeSession):
   def dispatch_bounded(self,req,expires_at,*extra):
    self.extra=extra;return {'result':{'done':True}}
  recipient=Recipient()
  with mock.patch('time.time',return_value=104.),mock.patch('timeit.default_timer',return_value=10.):self.box.pump(recipient)
  self.assertEqual(recipient.extra,(11.,),'Validated one-second budget must be carried, not recomputed after rollback')
class OwnerDeadlineTests(unittest.TestCase):
 def test_owner_rejects_request_expired_during_handoff(self):
  backend=Backend();pump=OwnerPump(Session(SID,DUMMY_KEY,backend),TestLease(SID,5))
  with mock.patch('time.time',return_value=100.):
   try:ticket=pump.submit(request(),expires_at=105.)
   except TypeError:self.fail('Owner handoff has no bounded request expiry')
  with mock.patch('owner_pump.time.time',return_value=106.):pump.step()
  self.assertIn('error',ticket.get_nowait());self.assertEqual(backend.calls,[]);self.assertTrue(pump.closed)
 def test_proxy_expiry_before_handoff_never_queues_owner_work(self):
  from thread_transport import IOProxy
  backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  with mock.patch('time.time',return_value=100.):result=IOProxy(pump,lease).dispatch_bounded(request(),99.)
  self.assertIn('error',result);self.assertIsNone(pump.pending);pump.step()
  self.assertEqual(backend.calls,[]);self.assertTrue(pump.closed)
 def test_monotonic_expiry_rejects_even_when_wall_clock_is_before_deadline(self):
  backend=Backend();pump=OwnerPump(Session(SID,DUMMY_KEY,backend),TestLease(SID,5))
  with mock.patch('time.time',return_value=100.),mock.patch('timeit.default_timer',return_value=10.):ticket=pump.submit(request(),expires_at=105.)
  with mock.patch('time.time',return_value=100.),mock.patch('timeit.default_timer',return_value=16.):pump.step()
  self.assertIn('error',ticket.get_nowait());self.assertEqual(backend.calls,[])
 def test_stop_during_submit_does_not_leave_pending_uncompleted_work(self):
  import owner_pump
  backend=Backend();pump=OwnerPump(Session(SID,DUMMY_KEY,backend),TestLease(SID,5));entered=threading.Event();resume=threading.Event();out=[]
  original=owner_pump.json.loads
  def delayed(raw):entered.set();resume.wait(3);return original(raw)
  def submit():
   try:out.append(pump.submit(request()))
   except Exception as error:out.append(type(error).__name__)
  with mock.patch('owner_pump.json.loads',side_effect=delayed):
   worker=threading.Thread(target=submit);worker.start()
   try:
    self.assertTrue(entered.wait(3));pump.stop()
   finally:resume.set();worker.join(3)
  self.assertFalse(worker.is_alive());self.assertIsNone(pump.pending);self.assertEqual(out,['PumpStopped']);self.assertEqual(backend.calls,[])
 def test_stop_completes_ticket_when_pending_is_cleared_after_first_observation(self):
  class ClearingPump(OwnerPump):
   def __getattribute__(self,name):
    value=object.__getattribute__(self,name)
    if name=='pending' and value is not None and object.__getattribute__(self,'clear_on_read'):
     object.__setattr__(self,'pending',None);object.__setattr__(self,'clear_on_read',False)
    return value
  pump=ClearingPump(Session(SID,DUMMY_KEY,Backend()),TestLease(SID,5));pump.clear_on_read=False
  ticket=pump.submit(request());pump.clear_on_read=True
  try:pump.stop()
  except TypeError:self.fail('stop reread a concurrently cleared pending slot')
  self.assertIn('error',ticket.get_nowait());self.assertTrue(pump.closed);self.assertIsNone(pump.pending)
if __name__=='__main__':unittest.main()
