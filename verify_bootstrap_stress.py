"""Fresh independent fixed-dummy stress trials, fake GUI/backend, actual signed file I/O."""
import json,time,threading,uuid
from pathlib import Path
from runtime_bootstrap import start_test
from runtime_io import make_runtime_io
from runtime_handoff import consume_runtime_handoff
from mailbox_transport import Mailbox
from adapter import SessionClient
from test_runtime_bootstrap import FakeHou,Backend
BASE=Path(__file__).resolve().parent

def trial(delay):
 parent=BASE/('case-'+uuid.uuid4().hex);parent.mkdir();hou=FakeHou();backend=Backend()
 c=start_test(hou,123,lambda n:b'a'*n,pid=lambda:123,backend_factory=lambda h,s:backend,io_factory=make_runtime_io,root_parent=str(parent))
 deadline=time.monotonic()+5
 while not (Path(c.root)/'ready.json').exists() and time.monotonic()<deadline:time.sleep(.01)
 lease=consume_runtime_handoff(Mailbox(c.root,c.sid,c.lease.key));lease.bind_adapter()
 box=Mailbox(c.root,c.sid,lease.key);box.claim_adapter();client=SessionClient(box,lease);out=[]
 def request_loop():
  try:
   assert 'result' in client.invoke('status',{})
   for i in range(8):assert 'result' in client.invoke('create_preview_box',{'width':1,'height':2,'depth':3})
   assert 'error' in client.invoke('create_preview_box',{'width':1,'height':2,'depth':3})
   for i in range(5):assert 'result' in client.invoke('status',{})
   assert 'result' in client.invoke('stop',{})
   out.append({'success':True})
  except Exception as error:out.append({'success':False,'error_type':type(error).__name__})
 t=threading.Thread(target=request_loop);t.start();deadline=time.monotonic()+60
 while t.is_alive() and time.monotonic()<deadline:
  for callback in list(hou.ui.callbacks):callback()
  time.sleep(delay)
 if not c.closed:c.stop()
 t.join(3);c.io.join(3)
 result={'owner_tick_delay_seconds':delay,'success':bool(out and out[0].get('success')),'created':c.session.created,'io_reason':c.io.reason,'client_finished':not t.is_alive(),'io_finished':not c.io.is_alive(),'own_callbacks_removed':len(hou.ui.callbacks)==1 and not hou.hipFile.callbacks,'native_gui':False}
 (parent/'STRESS_RESULT.json').write_text(json.dumps(result,indent=2));return result

def main():
 results=[trial(d) for d in (.003,.015,.05)]
 report={'trials':results,'fresh_queues':True,'fixed_public_dummy_entropy_only':True,'real_gui_used':False,'historical_failure_cause_resolved':False}
 (BASE/'BOOTSTRAP_STRESS.json').write_text(json.dumps(report,indent=2));print(json.dumps(report))
 assert all(r['success'] and r['created']==8 and r['own_callbacks_removed'] and r['io_finished'] for r in results)
if __name__=='__main__':main()
