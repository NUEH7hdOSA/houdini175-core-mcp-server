import unittest,uuid,json
from pathlib import Path
from runtime_lease import RuntimeLease,TEST_MODE,RUNTIME_MODE,FIXED_TEST_KEY
from runtime_handoff import publish_runtime_handoff,consume_runtime_handoff
from mailbox_transport import Mailbox,MailboxError
from test_lease import LeaseError
class Tests(unittest.TestCase):
 def setUp(self):
  self.sid='61'*16;self.root=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);self.root.mkdir()
  for n in ('inbox','outbox'):(self.root/n).mkdir()
  self.box=Mailbox(str(self.root),self.sid,FIXED_TEST_KEY)
 def test_fixed_dummy_sealed_roundtrip_and_single_use(self):
  lease=RuntimeLease(self.sid,FIXED_TEST_KEY,5,TEST_MODE)
  publish_runtime_handoff(self.box,lease);self.assertNotIn(FIXED_TEST_KEY.encode(),(self.root/'handoff.dpapi').read_bytes())
  received=consume_runtime_handoff(self.box);self.assertEqual(received.key,FIXED_TEST_KEY)
  with self.assertRaises(Exception):consume_runtime_handoff(self.box)
 def test_production_mode_rejected_without_execution_gate(self):
  # Still fixed public bytes; never generate real entropy or a live capability.
  lease=RuntimeLease(self.sid,FIXED_TEST_KEY,5,RUNTIME_MODE)
  with self.assertRaises(Exception):publish_runtime_handoff(self.box,lease)
  with self.assertRaises(LeaseError):RuntimeLease.from_pipe(lease.pipe_message(),self.sid)
 def test_unknown_mode_and_wrong_key_or_session_rejected(self):
  lease=RuntimeLease(self.sid,FIXED_TEST_KEY,5,TEST_MODE);body=json.loads(lease.pipe_message())
  for field,value in (('mode','unknown'),('key','b'*64),('session','b'*32)):
   invalid=dict(body);invalid[field]=value
   with self.assertRaises(LeaseError):RuntimeLease.from_pipe(json.dumps(invalid).encode(),self.sid)
if __name__=='__main__':unittest.main()
