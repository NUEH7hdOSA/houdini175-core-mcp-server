import json
from pathlib import Path
import unittest
import uuid
from unittest import mock
from mailbox_transport import Mailbox, MailboxError, DUMMY_KEY
from file_security import check_path

BASE=Path(__file__).resolve().parent
SID='3'*32

class FakeSession:
    def __init__(self):self.active=True;self.count=0
    def dispatch(self,request):
        if not self.active:return {'error':'Session stopped'}
        if request['operation']=='stop':self.active=False;return {'result':{'stopped':True}}
        self.count+=1;return {'result':{'count':self.count}}
    def stop(self):self.active=False

class Tests(unittest.TestCase):
    def setUp(self):
        root=BASE/('case-'+uuid.uuid4().hex);root.mkdir()
        for name in ('inbox','outbox'):(root/name).mkdir()
        self.root=root;self.box=Mailbox(str(root),SID,DUMMY_KEY);self.session=FakeSession()
    def request(self,number=1):return self.box.prepare('status',{},request_id='%032x'%number,now=100.,ttl=5.)
    def test_atomic_no_replace_and_authenticated_roundtrip(self):
        raw=self.request();self.box.publish_request(raw)
        self.assertEqual(len(list((self.root/'inbox').glob('*.json'))),1)
        self.box.pump(self.session,now=101.)
        result=self.box.read_response(raw,now=101.)
        self.assertEqual(result,{'result':{'count':1}})
        self.assertNotIn(DUMMY_KEY,(self.root/'inbox'/('0'*31+'1.json')).read_text())
    def test_duplicate_and_conflict_never_overwrite(self):
        raw=self.request();self.box.publish_request(raw);self.box.publish_request(raw)
        self.box.pump(self.session,now=101.);self.box.pump(self.session,now=101.)
        self.assertEqual(self.session.count,1)
        changed=self.box.prepare('stop',{},request_id='0'*31+'1',now=100.,ttl=5.)
        with self.assertRaises(MailboxError):self.box.publish_request(changed)
        self.assertEqual(self.box.read_response(raw,now=101.),{'result':{'count':1}})
    def test_expired_and_forged_rejected_before_backend(self):
        raw=self.request();self.box.publish_request(raw)
        with self.assertRaises(MailboxError):self.box.pump(self.session,now=106.)
        self.assertEqual(self.session.count,0)
    def test_forged_mac_rejected(self):
        obj=json.loads(self.request().decode());obj['mac']='f'*64
        path=self.root/'inbox'/('0'*31+'1.json');path.write_text(json.dumps(obj))
        with self.assertRaises(MailboxError):self.box.pump(self.session,now=101.)
        self.assertEqual(self.session.count,0)
    def test_size_queue_and_filename_limits(self):
        with self.assertRaises(MailboxError):self.box.prepare('status',{'blob':'x'*5000},now=100.)
        for i in range(16):self.box.publish_request(self.request(i+1))
        with self.assertRaises(MailboxError):self.box.publish_request(self.request(17))
        with self.assertRaises(MailboxError):self.box.prepare('status',{},request_id='../bad',now=100.)
    def test_owner_and_reparse_rejections(self):
        with mock.patch('file_security.owner_matches',return_value=False):
            with self.assertRaises(MailboxError):self.box.publish_request(self.request())
        with mock.patch('file_security.is_reparse',return_value=True):
            with self.assertRaises(MailboxError):self.box.publish_request(self.request())
    def test_actual_owner_and_normal_paths(self):
        check_path(str(self.root),str(self.root))
    def test_concurrent_identical_publication(self):
        import concurrent.futures
        raw=self.request()
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _:self.box.publish_request(raw),range(4)))
        self.assertEqual(len(list((self.root/'inbox').glob('*.json'))),1)
        self.box.pump(self.session,now=101.)
        self.assertEqual(self.session.count,1)
    def test_busy_lock_is_not_inspected_after_collision(self):
        import threading,time
        lock=self.root/'transaction.lock';lock.write_text('')
        original=self.box._safe;calls=[]
        def inspect(path):
            if Path(path)==lock:calls.append(path)
            return original(path)
        def release():time.sleep(.05);lock.unlink()
        t=threading.Thread(target=release);t.start()
        with mock.patch.object(self.box,'_safe',side_effect=inspect):self.box.publish_request(self.request())
        t.join()
        self.assertEqual(len(calls),1) # only our owned marker before unlink
    def test_oversize_incoming_and_response_expiry(self):
        path=self.root/'inbox'/('0'*31+'1.json');path.write_bytes(b'x'*4097)
        with self.assertRaises(MailboxError):self.box.pump(self.session,now=101.)
        self.assertEqual(self.session.count,0)
    def test_response_expiry_and_foreign_binding(self):
        raw=self.request();self.box.publish_request(raw);self.box.pump(self.session,now=101.)
        with self.assertRaises(MailboxError):self.box.read_response(raw,now=107.)
        foreign=Mailbox(str(self.root),'4'*32,DUMMY_KEY)
        with self.assertRaises(MailboxError):foreign.publish_request(raw)
    def test_stop_slot_reserved_after_64_requests(self):
        for i in range(64):
            self.box.publish_request(self.request(i+1));self.box.pump(self.session,now=101.)
        with self.assertRaises(MailboxError):self.box.publish_request(self.request(65))
        stop=self.box.prepare('stop',{},request_id='%032x'%65,now=100.)
        self.box.publish_request(stop);self.box.pump(self.session,now=101.)
        self.assertFalse(self.session.active)
    def test_response_size_failure_stops_and_future_request_rejected(self):
        self.session.dispatch=lambda request:{'result':{'large':'x'*9000}}
        raw=self.request();self.box.publish_request(raw)
        with self.assertRaises(MailboxError):self.box.pump(self.session,now=101.)
        self.assertFalse(self.session.active)
        self.assertFalse(list((self.root/'outbox').glob('*.json')))
    def test_response_tamper_rejected(self):
        raw=self.request();self.box.publish_request(raw);self.box.pump(self.session,now=101.)
        path=self.root/'outbox'/('0'*31+'1.json');data=json.loads(path.read_text());data['body']['response']={'result':{'count':999}};path.write_text(json.dumps(data))
        with self.assertRaises(MailboxError):self.box.read_response(raw,now=101.)
    def test_stop_prevents_following_execution_and_single_worker(self):
        self.box.claim_worker()
        with self.assertRaises(MailboxError):self.box.claim_worker()
        raw=self.box.prepare('stop',{},request_id='0'*31+'1',now=100.);self.box.publish_request(raw);self.box.pump(self.session,now=101.)
        self.box.publish_request(self.request(2));self.box.pump(self.session,now=101.)
        self.assertEqual(self.session.count,0)

if __name__=='__main__':unittest.main()
