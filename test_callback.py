import unittest
from owner_pump import OwnerPump,install_owner_callback
from session_core import Session
from test_owner_pump import Backend,SID,request
from test_lease import TestLease
from mailbox_transport import DUMMY_KEY
class UI:
 def __init__(self):self.callbacks=[lambda:None]
 def addEventLoopCallback(self,fn):self.callbacks.append(fn)
 def removeEventLoopCallback(self,fn):self.callbacks.remove(fn)
class Tests(unittest.TestCase):
 def test_local_stop_unregisters_only_own_callback_and_retains_backend(self):
  ui=UI();backend=Backend();lease=TestLease(SID,5);pump=OwnerPump(Session(SID,DUMMY_KEY,backend),lease)
  stop=install_owner_callback(ui,pump);self.assertEqual(len(ui.callbacks),2)
  ticket=pump.submit(request());ui.callbacks[-1]();self.assertEqual(ticket.get_nowait()['result']['count'],1)
  stop();stop();self.assertEqual(len(ui.callbacks),1);self.assertTrue(pump.closed);self.assertEqual(len(backend.calls),1)
 def test_expiry_unregisters_without_file_io(self):
  clock=[100.];lease=TestLease(SID,1,clock=lambda:clock[0]);ui=UI();pump=OwnerPump(Session(SID,DUMMY_KEY,Backend()),lease)
  install_owner_callback(ui,pump);clock[0]=102.;ui.callbacks[-1]();self.assertEqual(len(ui.callbacks),1)
if __name__=='__main__':unittest.main()
