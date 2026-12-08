import unittest,uuid,time
from pathlib import Path
from mailbox_transport import Mailbox,DUMMY_KEY
from test_lease import TestLease
from sealed_handoff import publish_dummy_handoff,consume_dummy_handoff,HandoffError
class Tests(unittest.TestCase):
 def setUp(self):
  self.sid=uuid.uuid4().hex;self.root=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);self.root.mkdir()
  for n in ('inbox','outbox'):(self.root/n).mkdir()
  self.box=Mailbox(str(self.root),self.sid,DUMMY_KEY)
 def test_user_scoped_sealed_transfer_once_without_plaintext_key(self):
  publish_dummy_handoff(self.box,TestLease(self.sid,5))
  data=(self.root/'handoff.dpapi').read_bytes();self.assertNotIn(DUMMY_KEY.encode(),data)
  self.assertEqual(consume_dummy_handoff(self.box).sid,self.sid)
  with self.assertRaises(HandoffError):consume_dummy_handoff(self.box)
 def test_modified_blob_rejected_without_consuming(self):
  publish_dummy_handoff(self.box,TestLease(self.sid,5));p=self.root/'handoff.dpapi'
  data=bytearray(p.read_bytes());data[len(data)//2]^=255;p.write_bytes(data)
  with self.assertRaises(HandoffError):consume_dummy_handoff(self.box)
  self.assertFalse((self.root/'handoff.used').exists())
 def test_expired_handoff_rejected(self):
  publish_dummy_handoff(self.box,TestLease(self.sid,.01));time.sleep(.03)
  with self.assertRaises(HandoffError):consume_dummy_handoff(self.box)
if __name__=='__main__':unittest.main()
