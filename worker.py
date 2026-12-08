"""Isolated dummy worker. Owner thread runs HOM; I/O thread owns all mailbox waits."""
import time
from mailbox_transport import Mailbox,DUMMY_KEY
from session_core import Session
from owner_pump import OwnerPump
from test_lease import TestLease
from thread_transport import IOThread

def run_worker(root,sid,backend):
 lease=TestLease(sid,90);session=Session(sid,DUMMY_KEY,backend)
 pump=OwnerPump(session,lease);io=IOThread(Mailbox(root,sid,DUMMY_KEY),pump,lease);io.start()
 while not pump.closed:
  pump.step();time.sleep(.005) # test event loop only; never part of step/callback
 io.join(3) # test teardown only, never part of callback
 if io.is_alive():raise RuntimeError('Own I/O thread teardown uncertain')
 return {'stopped':not session.active,'created':session.created,'dummy_only':True,'gui_callback':False,
         'owner_step_max_seconds':pump.max_step_seconds,'io_reason':io.reason,'io_thread_finished':True,'owner_thread_only_hom':True}
