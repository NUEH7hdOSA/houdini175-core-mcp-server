"""Bounded signed mailbox. No listener, credential creation or automatic GUI start."""
import ctypes
import hashlib
import hmac
import json
import math
import os
import sys
import time
import timeit
import uuid
from contextlib import contextmanager
from session_core import dimensions,is_hex
from file_security import check_path,SecurityError

DUMMY_KEY='a'*64  # public test fixture only, not a real capability
MAX_REQUEST=4096
MAX_RESPONSE=8192

class MailboxError(Exception):pass

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')

class Mailbox(object):
    def __init__(self,root,session_id,key):
        if not is_hex(session_id,32) or not is_hex(key,64):raise MailboxError('Invalid session')
        self.root=os.path.abspath(root);self.session_id=session_id;self.key=key.encode('ascii')
        self.inbox=os.path.join(self.root,'inbox');self.outbox=os.path.join(self.root,'outbox')
        self._layout()

    def _safe(self,path):
        try:check_path(self.root,path)
        except (SecurityError,OSError):raise MailboxError('Ownership or reparse inspection failed')

    def _layout(self):
        for path in (self.root,self.inbox,self.outbox):
            self._safe(path)
            if not os.path.isdir(path):raise MailboxError('Missing session directory')
        if len(os.listdir(self.inbox))>81 or len(os.listdir(self.outbox))>66:raise MailboxError('Mailbox file limit')

    @contextmanager
    def _lock(self):
        self._layout();path=os.path.join(self.root,'transaction.lock');deadline=timeit.default_timer()+1
        while True:
            try:
                fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);break
            except OSError as exc:
                import errno
                if exc.errno!=errno.EEXIST:raise MailboxError('Lock access denied')
                # The other owner may unlink its marker immediately after EEXIST.
                # Never open/read/follow that marker; wait boundedly and retry O_EXCL.
                if timeit.default_timer()>deadline:raise MailboxError('Mailbox busy; no action taken')
                time.sleep(.01)
        try:yield
        finally:
            self._safe(path)
            os.unlink(path)  # only our scoped, exclusive transaction marker

    def _pack(self,body):
        return canonical({'body':body,'mac':hmac.new(self.key,canonical(body),hashlib.sha256).hexdigest()})

    def _unpack(self,raw,limit):
        if len(raw)>limit:raise MailboxError('Message size limit')
        try:
            value=json.loads(raw.decode('ascii'))
            if not isinstance(value,dict) or set(value)!={'body','mac'} or not isinstance(value['body'],dict) or not is_hex(value['mac'],64):raise ValueError()
            expected=hmac.new(self.key,canonical(value['body']),hashlib.sha256).hexdigest()
            if not hmac.compare_digest(value['mac'].encode('ascii'),expected.encode('ascii')):raise ValueError()
            return value['body']
        except (ValueError,TypeError,RuntimeError):raise MailboxError('Message authentication or format rejected')

    def _read(self,path,limit):
        self._safe(path)
        try:
            with open(path,'rb') as stream:raw=stream.read(limit+1)
        except OSError:raise MailboxError('Message read denied')
        self._safe(path)
        if len(raw)>limit:raise MailboxError('Message size limit')
        return raw

    def _publish(self,path,raw,limit):
        if len(raw)>limit:raise MailboxError('Message size limit')
        parent=os.path.dirname(path);self._safe(parent)
        if os.path.exists(path):
            if self._read(path,limit)==raw:return
            raise MailboxError('Existing message conflict; no overwrite')
        staging=os.path.join(parent,'.stage-'+uuid.uuid4().hex)
        fd=os.open(staging,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0),0o600)
        with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
        self._safe(staging)
        if os.name=='nt':
            from ctypes import wintypes as W
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.MoveFileExW.argtypes=[W.LPCWSTR,W.LPCWSTR,W.DWORD];kernel.MoveFileExW.restype=W.BOOL
            if not kernel.MoveFileExW(staging,path,8):raise MailboxError('Atomic no-replace publication failed')
        else:
            os.link(staging,path);os.unlink(staging)
        self._safe(path)

    def _request_body(self,raw):
        body=self._unpack(raw,MAX_REQUEST)
        if set(body)!={'session','id','operation','arguments','deadline'} or body['session']!=self.session_id or not is_hex(body['id'],32):raise MailboxError('Request binding rejected')
        op,args=body['operation'],body['arguments']
        if op not in ('status','create_preview_box','stop') or not isinstance(args,dict):raise MailboxError('Operation rejected')
        try:
            if op=='create_preview_box':dimensions(args)
            elif args:raise ValueError()
        except (ValueError,TypeError,OverflowError):raise MailboxError('Arguments rejected')
        deadline=body['deadline']
        if type(deadline) not in (int,float) or math.isnan(float(deadline)) or math.isinf(float(deadline)):raise MailboxError('Invalid expiry')
        return body

    def prepare(self,operation,arguments,request_id=None,now=None,ttl=20.):
        now=time.time() if now is None else now
        if not 0<ttl<=30:raise MailboxError('Invalid TTL')
        raw=self._pack({'session':self.session_id,'id':request_id or uuid.uuid4().hex,'operation':operation,'arguments':arguments,'deadline':now+ttl})
        self._request_body(raw)
        return raw

    def publish_request(self,raw):
        body=self._request_body(raw)
        with self._lock():
            names=[n for n in os.listdir(self.inbox) if n.endswith('.json')]
            target=body['id']+'.json'
            if target not in names:
                if len(names)>=65 or (len(names)>=64 and body['operation']!='stop'):raise MailboxError('Total request limit')
                pending=[n for n in names if not os.path.exists(os.path.join(self.outbox,n))]
                if len(pending)>=16:raise MailboxError('Pending request limit')
            self._publish(os.path.join(self.inbox,target),raw,MAX_REQUEST)

    def claim_worker(self):
        with self._lock():
            path=os.path.join(self.root,'worker.claim')
            if os.path.exists(path):raise MailboxError('Session already claimed; no worker restart')
            self._publish(path,canonical({'session':self.session_id,'test_worker':True}),MAX_REQUEST)

    def claim_adapter(self):
        with self._lock():
            path=os.path.join(self.root,'adapter.claim')
            if os.path.exists(path):raise MailboxError('Adapter already claimed; no automatic restart')
            self._publish(path,canonical({'session':self.session_id,'dummy_adapter':True}),MAX_REQUEST)

    def publish_terminal(self):
        with self._lock():
            self._publish(os.path.join(self.root,'closed.json'),self._pack({'session':self.session_id,'state':'closed','mode':'SESSION_CONTROL_V1'}),MAX_RESPONSE)

    def is_closed(self):
        self._layout();path=os.path.join(self.root,'closed.json')
        if not os.path.exists(path):return False
        body=self._unpack(self._read(path,MAX_RESPONSE),MAX_RESPONSE)
        if body!={'session':self.session_id,'state':'closed','mode':'SESSION_CONTROL_V1'}:raise MailboxError('Terminal binding rejected')
        return True

    def request_abort(self):
        # Fixed signed stop notice has its own atomic no-replace slot. It never
        # waits for the transaction lock that a pending owner operation may hold.
        self._layout()
        self._publish(os.path.join(self.root,'abort.json'),self._pack({'session':self.session_id,'state':'abort','mode':'SESSION_CONTROL_V1'}),MAX_RESPONSE)

    def is_aborted(self):
        self._layout();path=os.path.join(self.root,'abort.json')
        if not os.path.exists(path):return False
        body=self._unpack(self._read(path,MAX_RESPONSE),MAX_RESPONSE)
        if body!={'session':self.session_id,'state':'abort','mode':'SESSION_CONTROL_V1'}:raise MailboxError('Abort binding rejected')
        return True

    def pump(self,session,now=None):
        clock=time.time if now is None else lambda:now
        try:
            with self._lock():
                for name in sorted(os.listdir(self.inbox)):
                    if name.startswith('.stage-'):continue
                    if not name.endswith('.json') or not is_hex(name[:-5],32):raise MailboxError('Unexpected inbox file')
                    raw=self._read(os.path.join(self.inbox,name),MAX_REQUEST);body=self._request_body(raw)
                    if name!=body['id']+'.json':raise MailboxError('Filename binding rejected')
                    digest=hashlib.sha256(raw).hexdigest();response_path=os.path.join(self.outbox,name)
                    if os.path.exists(response_path):
                        previous=self._unpack(self._read(response_path,MAX_RESPONSE),MAX_RESPONSE)
                        if previous.get('request_digest')!=digest:raise MailboxError('Processed request conflict')
                        continue
                    accepted_mono=timeit.default_timer()
                    checked_at=clock()
                    if not checked_at<body['deadline']<=checked_at+30:raise MailboxError('Request expired or excessive lifetime')
                    request={k:body[k] for k in ('session','id','operation','arguments')}
                    request['capability']=self.key.decode('ascii')
                    if hasattr(session,'dispatch_bounded'):response=session.dispatch_bounded(request,body['deadline'],accepted_mono+(body['deadline']-checked_at))
                    else:response=session.dispatch(request)
                    envelope={'session':self.session_id,'id':body['id'],'request_digest':digest,'response':response,'deadline':clock()+5}
                    self._publish(response_path,self._pack(envelope),MAX_RESPONSE)
                    return True
                return False
        except (MailboxError,OSError,SecurityError) as exc:
            session.stop()
            failure=MailboxError('Mailbox violation; processing stopped without retry')
            failure.test_reason=str(exc) if isinstance(exc,MailboxError) else type(exc).__name__
            raise failure

    def read_response(self,request_raw,now=None):
        now=time.time() if now is None else now;request=self._request_body(request_raw)
        self._layout();path=os.path.join(self.outbox,request['id']+'.json')
        if not os.path.exists(path):return None
        body=self._unpack(self._read(path,MAX_RESPONSE),MAX_RESPONSE)
        if set(body)!={'session','id','request_digest','response','deadline'} or body['session']!=self.session_id or body['id']!=request['id'] or body['request_digest']!=hashlib.sha256(request_raw).hexdigest():raise MailboxError('Response binding rejected')
        if not now<body['deadline']<=now+30:raise MailboxError('Response expired')
        return body['response']
