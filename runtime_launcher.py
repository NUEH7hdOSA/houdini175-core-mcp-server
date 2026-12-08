"""One-use sealed handoff -> child stdin. No production default or permanent registration."""
import os,sys,subprocess,threading
from pathlib import Path
from runtime_adapter import selection
from runtime_handoff import consume_runtime_handoff
from runtime_lease import FIXED_TEST_KEY
from mailbox_transport import Mailbox
BASE=Path(__file__).resolve().parent

def notify_abort(root,lease):
 lease.revoke()
 try:Mailbox(str(root),lease.sid,lease.key).request_abort();return True
 except Exception:return False # one attempt only; expiry/manual stop fallback

def finish_child(root,lease,child):
 try:code=child.wait()
 finally:sent=notify_abort(root,lease)
 return code,sent

def launch_child(root,lease,args,popen=subprocess.Popen):
 child=None
 try:
  child=popen([sys.executable,str(BASE/'runtime_adapter.py')]+args,stdin=subprocess.PIPE,cwd=str(BASE))
  child.stdin.write(lease.pipe_message()+b'\n');child.stdin.flush()
  return child
 except Exception:
  sent=notify_abort(root,lease)
  if child is not None:
   try:child.stdin.close()
   except (OSError,ValueError):pass
   try:child.wait(timeout=2)
   except subprocess.TimeoutExpired:child.terminate();child.wait(timeout=2) # only own newly created adapter, no RPC forwarded
  error=RuntimeError('Target adapter startup failed; no automatic retry')
  error.abort_notice_sent=sent
  raise error

def main():
 root,sid,allow_runtime=selection(sys.argv[1:])
 lease=consume_runtime_handoff(Mailbox(str(root),sid,FIXED_TEST_KEY),allow_runtime)
 child=launch_child(root,lease,sys.argv[1:])
 def forward():
  incoming=os.fdopen(sys.stdin.fileno(),'rb',buffering=0,closefd=False)
  try:
   while True:
    line=incoming.readline(65537)
    if not line or len(line)>65536:break
    child.stdin.write(line);child.stdin.flush()
  except (OSError,ValueError):pass
  finally:
   try:child.stdin.close()
   except (OSError,ValueError):pass
 threading.Thread(target=forward,daemon=True).start()
 code,sent=finish_child(root,lease,child)
 if not sent:sys.stderr.write('Session abort notice unavailable; use owner stop handle or lease expiry.\n')
 return code
if __name__=='__main__':raise SystemExit(main())
