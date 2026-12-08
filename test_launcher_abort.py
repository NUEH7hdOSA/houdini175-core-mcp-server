import unittest,uuid,io
from pathlib import Path
from unittest import mock
from mailbox_transport import Mailbox
from runtime_lease import RuntimeLease,TEST_MODE,FIXED_TEST_KEY
from runtime_launcher import launch_child,finish_child
class Tests(unittest.TestCase):
 def setUp(self):
  self.sid='61'*16;self.root=Path(__file__).resolve().parent/('case-'+uuid.uuid4().hex);self.root.mkdir()
  for n in ('inbox','outbox'):(self.root/n).mkdir()
  self.box=Mailbox(str(self.root),self.sid,FIXED_TEST_KEY);self.lease=RuntimeLease(self.sid,FIXED_TEST_KEY,5,TEST_MODE)
 def test_popen_failure_requests_authenticated_producer_abort(self):
  with self.assertRaises(RuntimeError) as e:launch_child(self.root,self.lease,[],popen=mock.Mock(side_effect=OSError('failure')))
  self.assertTrue(self.lease.revoked);self.assertTrue(e.exception.abort_notice_sent);self.assertTrue(self.box.is_aborted())
 def test_pipe_failure_aborts_and_closes_only_own_new_child(self):
  child=mock.Mock();child.stdin.write.side_effect=OSError('write failed');child.wait.return_value=1
  with self.assertRaises(RuntimeError):launch_child(self.root,self.lease,[],popen=lambda *a,**kw:child)
  self.assertTrue(self.box.is_aborted());child.stdin.close.assert_called_once();child.wait.assert_called_once()
 def test_abort_notice_does_not_wait_for_transaction_lock(self):
  (self.root/'transaction.lock').write_text('')
  with mock.patch('time.sleep',side_effect=AssertionError('wait')):self.box.request_abort()
  self.assertTrue(self.box.is_aborted())
 def test_child_exit_after_successful_pipe_also_revokes_producer(self):
  child=mock.Mock();child.wait.return_value=1
  code,sent=finish_child(self.root,self.lease,child)
  self.assertEqual(code,1);self.assertTrue(sent);self.assertTrue(self.box.is_aborted());self.assertTrue(self.lease.revoked)
 def test_abort_failure_reports_fallback_without_alternate_route(self):
  child=mock.Mock();child.wait.return_value=0
  with mock.patch.object(Mailbox,'request_abort',side_effect=OSError('denied')):
   code,sent=finish_child(self.root,self.lease,child)
  self.assertEqual(code,0);self.assertFalse(sent);self.assertTrue(self.lease.revoked)
if __name__=='__main__':unittest.main()
