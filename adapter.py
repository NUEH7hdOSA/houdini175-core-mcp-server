"""Test-only stdio adapter. Public dummy credentials; never attach to a GUI."""
import json
from pathlib import Path
import sys
import time
import queue
import threading
import os
BASE=Path(__file__).resolve().parent
from protocol_base import Server
from mailbox_transport import Mailbox,MailboxError,DUMMY_KEY,dimensions,is_hex
from test_lease import TestLease,LeaseError

NAMES={'gui_status':'status','gui_create_preview_box':'create_preview_box','gui_stop':'stop'}
def tool(name,live_mode=False):
    editing=name=='gui_create_preview_box'
    description=('TEMPORARY LIVE GUI session: fixed bounded status/create/stop; create edits only a fresh preview subnet, stop retains geometry. No save or scene replacement.' if live_mode else 'DUMMY TEST ONLY: bounded isolated session operation; no live GUI connection.')
    return {'name':name,'description':description,
        'inputSchema':{'type':'object','properties':{k:{'type':'number','minimum':.1,'maximum':10} for k in ('width','height','depth')} if editing else {},'required':['width','height','depth'] if editing else [],'additionalProperties':False},
        'annotations':{'readOnlyHint':name=='gui_status','destructiveHint':False,'idempotentHint':name!='gui_create_preview_box','openWorldHint':False}}

class SessionClient:
    def __init__(self,mailbox,lease=None):self.mailbox=mailbox;self.stopped=False;self.lease=lease
    def invoke(self,op,args):
        if self.stopped:raise MailboxError('Session stopped')
        try:
            if self.lease:self.lease.require()
            if self.mailbox.is_closed():raise MailboxError('Session revoked')
            raw=self.mailbox.prepare(op,args);self.mailbox.publish_request(raw)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline:
                if self.lease:self.lease.require()
                response=self.mailbox.read_response(raw)
                if response is not None:return response
                if self.mailbox.is_closed():raise MailboxError('Session closed; outcome uncertain')
                time.sleep(.02)
            raise MailboxError('Outcome uncertain; no automatic retry')
        except Exception:
            self.stopped=True
            raise
        finally:
            if op=='stop':
                self.stopped=True
                if self.lease:self.lease.revoke()

class AdapterServer(Server):
    def __init__(self,client,live_mode=False):super().__init__();self.client=client;self.live_mode=live_mode
    def handle(self,message):
        if isinstance(message,dict) and message.get('method')=='tools/call' and isinstance(message.get('params'),dict) and message['params'].get('name') not in NAMES:
            return {'jsonrpc':'2.0','id':message.get('id'),'error':{'code':-32602,'message':'Only fixed bounded operations are allowed'}}
        response=super().handle(message)
        if not isinstance(message,dict) or response is None:return response
        params=message.get('params',{});method=message.get('method')
        if method=='initialize' and 'result' in response:response['result']['serverInfo']={'name':'houdini175-session-adapter','version':'0.2.0'}
        if method=='tools/list' and 'result' in response:response['result']['tools']=[tool(n,self.live_mode) for n in NAMES]
        if method=='tools/call' and isinstance(params,dict) and response.get('error',{}).get('message')=='Only the fixed argument-free read tools are allowed':
            try:
                name=params.get('name');args=params.get('arguments',{})
                if name not in NAMES or set(params)-{'name','arguments','_meta'} or not isinstance(args,dict):raise ValueError()
                if name=='gui_create_preview_box':dimensions(args)
                elif args:raise ValueError()
            except (ValueError,TypeError,OverflowError):return {'jsonrpc':'2.0','id':message['id'],'error':{'code':-32602,'message':'Only fixed bounded operations are allowed'}}
            try:
                result=self.client.invoke(NAMES[name],args)
                value={'content':[{'type':'text','text':json.dumps(result,sort_keys=True)}],'isError':'error' in result}
            except Exception:value={'content':[{'type':'text','text':'Test session unavailable or outcome uncertain; no automatic retry.'}],'isError':True}
            return {'jsonrpc':'2.0','id':message['id'],'result':value}
        return response

def read_test_lease(stream,sid):
    raw=stream.readline(1026)
    if not raw.endswith(b'\n') or len(raw)>1025:raise ValueError('Bounded dummy lease line required')
    lease=TestLease.from_pipe(raw[:-1],sid);lease.bind_adapter();return lease

def main():
    if len(sys.argv)!=3 or sys.argv[1]!='--test-lease-stdin' or not is_hex(sys.argv[2],32):raise SystemExit('Only --test-lease-stdin ID is supported')
    # Unbuffered pipe: a daemon read must not retain CPython's buffered-stdin lock
    # during expiry-driven interpreter shutdown.
    input_stream=os.fdopen(sys.stdin.fileno(),'rb',buffering=0,closefd=False)
    lease=read_test_lease(input_stream,sys.argv[2])
    box=Mailbox(str(BASE/'test-runs'/sys.argv[2]),sys.argv[2],DUMMY_KEY);box.claim_adapter()
    serve(SessionClient(box,lease),lease,box,input_stream)

def serve(client,lease,box,input_stream):
    server=AdapterServer(client,live_mode=getattr(lease,'mode',None)=='SESSION_CAPABILITY_V1')
    incoming=queue.Queue(maxsize=1)
    def read_input():
        while True:
            raw=input_stream.readline(65537);incoming.put(raw)
            if not raw or len(raw)>65536:break
    threading.Thread(target=read_input,daemon=True).start()
    while True:
        try:lease.require()
        except LeaseError:break
        if box.is_closed():break
        try:raw=incoming.get(timeout=.05)
        except queue.Empty:continue
        if not raw or len(raw)>65536:break
        try:response=server.handle(json.loads(raw.decode('utf-8')))
        except (ValueError,UnicodeError):response={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Parse error'}}
        if response is not None:print(json.dumps(response),flush=True)
        if client.stopped:break
    lease.revoke()
if __name__=='__main__':main()
