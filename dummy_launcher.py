"""TEST ONLY: public fixture passed over child stdin, never production credentials."""
import subprocess,sys,threading,os
from pathlib import Path
from test_lease import TestLease
from session_core import is_hex
from mailbox_transport import Mailbox,DUMMY_KEY
from sealed_handoff import consume_dummy_handoff
BASE=Path(__file__).resolve().parent

def main():
 if len(sys.argv)!=3 or sys.argv[1]!='--test-session' or not is_hex(sys.argv[2],32):raise SystemExit(2)
 lease=consume_dummy_handoff(Mailbox(str(BASE/'test-runs'/sys.argv[2]),sys.argv[2],DUMMY_KEY))
 child=subprocess.Popen([sys.executable,str(BASE/'adapter.py'),'--test-lease-stdin',lease.sid],stdin=subprocess.PIPE,cwd=str(BASE))
 child.stdin.write(lease.pipe_message()+b'\n');child.stdin.flush()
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
 t=threading.Thread(target=forward,daemon=True);t.start()
 code=child.wait();lease.revoke();return code
if __name__=='__main__':raise SystemExit(main())
