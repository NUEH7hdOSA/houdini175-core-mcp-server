import json
import threading
import unittest
from session_core import Session, install_callback

SID='1'*32
CAP='a'*64  # deliberately fake test credential, never a real access grant

class Backend:
    def __init__(self):self.boxes=[]
    def status(self):return {'version':'17.5.460','preview_count':len(self.boxes)}
    def create_box(self,dims):self.boxes.append(dims);return {'created':True}

class Tests(unittest.TestCase):
    def setUp(self):self.backend=Backend();self.session=Session(SID,CAP,self.backend)
    def request(self,op='status',args=None,number=1,**updates):
        r={'session':SID,'capability':CAP,'id':('%032x'%number),'operation':op,'arguments':args or {}};r.update(updates);return r
    def test_authentication_and_session_binding(self):
        for update in [{'capability':'b'*64},{'session':'2'*32},{'id':'../../bad'}]:
            self.assertIn('error',self.session.dispatch(self.request(**update)))
        self.assertFalse(self.backend.boxes)
    def test_exact_whitelist_and_dimensions(self):
        for request in [self.request('exec'),self.request('create_preview_box',{'code':'x'}),self.request(extra='x'),self.request('create_preview_box',{'width':True,'height':1,'depth':1})]:
            self.assertIn('error',self.session.dispatch(request))
        good=self.session.dispatch(self.request('create_preview_box',{'width':1,'height':2,'depth':3},number=2))
        self.assertIn('result',good);self.assertEqual(self.backend.boxes,[(1.,2.,3.)])
    def test_replay_no_duplicate_and_conflict_rejected(self):
        request=self.request('create_preview_box',{'width':1,'height':2,'depth':3})
        a=self.session.dispatch(request);b=self.session.dispatch(request)
        self.assertEqual(a,b);self.assertEqual(len(self.backend.boxes),1)
        self.assertIn('error',self.session.dispatch(self.request('status')))
    def test_stop_is_final_without_deleting_geometry(self):
        self.session.dispatch(self.request('create_preview_box',{'width':1,'height':1,'depth':1}))
        self.assertIn('result',self.session.dispatch(self.request('stop',number=2)))
        self.assertIn('error',self.session.dispatch(self.request(number=3)))
        self.assertEqual(len(self.backend.boxes),1)
    def test_owner_thread_required(self):
        answers=[]
        t=threading.Thread(target=lambda:answers.append(self.session.dispatch(self.request('create_preview_box',{'width':1,'height':1,'depth':1}))))
        t.start();t.join();self.assertIn('error',answers[0]);self.assertFalse(self.backend.boxes)
    def test_box_limit(self):
        for i in range(8):self.assertIn('result',self.session.dispatch(self.request('create_preview_box',{'width':1,'height':1,'depth':1},number=i+1)))
        self.assertIn('error',self.session.dispatch(self.request('create_preview_box',{'width':1,'height':1,'depth':1},number=9)))
        self.assertEqual(len(self.backend.boxes),8)
    def test_callback_stop_unregisters_only_own_callback(self):
        class UI:
            def __init__(self):self.callbacks=['unrelated']
            def addEventLoopCallback(self,c):self.callbacks.append(c)
            def removeEventLoopCallback(self,c):self.callbacks.remove(c)
        ui=UI();pending=[self.request('stop')];answers=[]
        stop=install_callback(ui,self.session,lambda:pending.pop(0) if pending else None,answers.append)
        self.assertEqual(len(ui.callbacks),2)
        ui.callbacks[-1]();self.assertEqual(ui.callbacks,['unrelated']);stop();self.assertFalse(self.session.active)
    def test_responses_do_not_expose_capability(self):
        self.assertNotIn(CAP,json.dumps(self.session.dispatch(self.request())))
    def test_stop_still_available_at_request_limit(self):
        for i in range(64):self.assertIn('result',self.session.dispatch(self.request(number=i+1)))
        self.assertIn('error',self.session.dispatch(self.request(number=65)))
        self.assertIn('result',self.session.dispatch(self.request('stop',number=66)))
    def test_backend_failure_stops_without_retry(self):
        def fail(values):raise RuntimeError('private scene details')
        self.backend.create_box=fail
        answer=self.session.dispatch(self.request('create_preview_box',{'width':1,'height':1,'depth':1}))
        self.assertIn('error',answer);self.assertFalse(self.session.active)
        self.assertNotIn('private',json.dumps(answer))

if __name__=='__main__':unittest.main()
