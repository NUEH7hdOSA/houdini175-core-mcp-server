import unittest,json,uuid,subprocess,sys
from pathlib import Path
from mailbox_transport import Mailbox,DUMMY_KEY,MailboxError
from test_lease import TestLease
from adapter import read_test_lease
import io
class Tests(unittest.TestCase):
 def test_pipe_rejects_expired_oversize_and_wrong_session(self):
  sid='6'*32;lease=TestLease(sid,5)
  self.assertEqual(read_test_lease(io.BytesIO(lease.pipe_message()+b'\n'),sid).sid,sid)
  for raw in (b'x'*1025,TestLease('7'*32,5).pipe_message()):
   with self.assertRaises(Exception):read_test_lease(io.BytesIO(raw+b'\n'),sid)
 def test_adapter_claim_cannot_be_reused(self):
  root=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);root.mkdir()
  for n in ('inbox','outbox'):(root/n).mkdir()
  box=Mailbox(str(root),'6'*32,DUMMY_KEY);box.claim_adapter()
  with self.assertRaises(MailboxError):box.claim_adapter()
 def test_terminal_marker_authenticated_and_session_bound(self):
  root=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);root.mkdir()
  for n in ('inbox','outbox'):(root/n).mkdir()
  box=Mailbox(str(root),'6'*32,DUMMY_KEY);self.assertFalse(box.is_closed());box.publish_terminal()
  self.assertTrue(box.is_closed())
  self.assertEqual(json.loads((root/'closed.json').read_text())['body']['mode'],'SESSION_CONTROL_V1')
  other=Mailbox(str(root),'7'*32,DUMMY_KEY)
  with self.assertRaises(MailboxError):other.is_closed()
 def test_idle_adapter_exits_on_expiry_without_rpc(self):
  import time
  base=Path(__file__).resolve().parent;sid=uuid.uuid4().hex;root=base/'test-runs'/sid;root.mkdir(parents=True)
  for n in ('inbox','outbox'):(root/n).mkdir()
  child=subprocess.Popen([sys.executable,str(base/'adapter.py'),'--test-lease-stdin',sid],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
  child.stdin.write(TestLease(sid,.4).pipe_message()+b'\n');child.stdin.flush()
  try:
   try:code=child.wait(timeout=2)
   except subprocess.TimeoutExpired:self.fail('Idle adapter retained access after lease expiry')
   self.assertEqual(code,0)
  finally:
   if child.poll() is None:child.terminate();child.wait(timeout=3)
   child.stdin.close();child.stdout.close();child.stderr.close()
 def test_idle_adapter_exits_on_authenticated_local_stop(self):
  import time
  base=Path(__file__).resolve().parent;sid=uuid.uuid4().hex;root=base/'test-runs'/sid;root.mkdir(parents=True)
  for n in ('inbox','outbox'):(root/n).mkdir()
  child=subprocess.Popen([sys.executable,str(base/'adapter.py'),'--test-lease-stdin',sid],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
  child.stdin.write(TestLease(sid,5).pipe_message()+b'\n');child.stdin.flush()
  try:
   limit=time.monotonic()+2
   while not (root/'adapter.claim').exists() and time.monotonic()<limit:time.sleep(.01)
   self.assertTrue((root/'adapter.claim').exists())
   Mailbox(str(root),sid,DUMMY_KEY).publish_terminal()
   self.assertEqual(child.wait(timeout=2),0)
  finally:
   if child.poll() is None:child.terminate();child.wait(timeout=3)
   child.stdin.close();child.stdout.close();child.stderr.close()
if __name__=='__main__':unittest.main()
