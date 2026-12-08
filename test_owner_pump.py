import unittest,threading,time,json
from test_lease import TestLease,LeaseError
from owner_pump import OwnerPump,PumpBusy,PumpStopped
from session_core import Session
from mailbox_transport import DUMMY_KEY
SID='5'*32
class Backend:
 def __init__(self):self.calls=[]
 def status(self):self.calls.append(threading.current_thread().ident);return {'count':len(self.calls)}
 def create_box(self,values):return {'bounds':list(values)}
def request(n=1,op='status'):
 return {'session':SID,'capability':DUMMY_KEY,'id':'%032x'%n,'operation':op,'arguments':{}}
class Tests(unittest.TestCase):
 def test_lease_pipe_roundtrip_binding_and_expiry(self):
  clock=[100.];lease=TestLease(SID,5,clock=lambda:clock[0]);raw=lease.pipe_message()
  self.assertNotIn(b'path',raw)
  child=TestLease.from_pipe(raw,SID,clock=lambda:clock[0]);child.require()
  child.bind_adapter()
  with self.assertRaises(LeaseError):child.bind_adapter()
  clock[0]=106.
  with self.assertRaises(LeaseError):child.require()
 def test_only_public_dummy_metadata_and_bound_lifetime(self):
  lease=TestLease(SID,5);data=json.loads(lease.pipe_message().decode())
  data['key']='b'*64
  with self.assertRaises(LeaseError):TestLease.from_pipe(json.dumps(data).encode(),SID)
  with self.assertRaises(LeaseError):TestLease(SID,91)
  with self.assertRaises(LeaseError):TestLease.from_pipe(b'x'*1025,SID)
 def test_revoke_before_dispatch_and_no_callback_wait(self):
  backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  self.assertFalse(pump.step());lease.revoke();self.assertFalse(pump.step())
  with self.assertRaises(PumpStopped):pump.submit(request())
  self.assertEqual(backend.calls,[])
 def test_owner_dispatch_and_single_slot(self):
  backend=Backend();pump=OwnerPump(Session(SID,DUMMY_KEY,backend),TestLease(SID,5))
  ticket=pump.submit(request())
  with self.assertRaises(PumpBusy):pump.submit(request(2))
  self.assertTrue(pump.step());self.assertEqual(backend.calls,[threading.current_thread().ident])
  self.assertEqual(ticket.get_nowait(),{'result':{'count':1}})
 def test_wrong_thread_step_rejected_and_stop_retains_result(self):
  backend=Backend();pump=OwnerPump(Session(SID,DUMMY_KEY,backend),TestLease(SID,5));errors=[]
  def other():
   try:pump.step()
   except RuntimeError:errors.append(True)
  t=threading.Thread(target=other);t.start();t.join();self.assertEqual(errors,[True])
  ticket=pump.submit(request(1,'stop'));self.assertTrue(pump.step())
  self.assertTrue(ticket.get_nowait()['result']['geometry_retained'])
  with self.assertRaises(PumpStopped):pump.submit(request(2))
if __name__=='__main__':unittest.main()
