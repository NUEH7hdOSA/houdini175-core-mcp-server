"""Dormant adapter entry. Runtime mode requires the disabled production gate."""
import os,sys
from pathlib import Path
from session_core import is_hex
from runtime_lease import RuntimeLease,TEST_MODE,RUNTIME_MODE
from runtime_bootstrap import PRODUCTION_ENABLED
from mailbox_transport import Mailbox
from adapter import SessionClient,serve
BASE=Path(__file__).resolve().parent

def selection(args):
 if len(args)==3 and args[0]=='--fixed-bootstrap-test' and all(is_hex(v,32) for v in args[1:]):
  context,sid=args[1:];return BASE/('case-'+context)/sid,sid,False
 if len(args)==2 and args[0]=='--approved-session' and is_hex(args[1],32) and PRODUCTION_ENABLED is True:
  return BASE/'session-runs'/args[1],args[1],True
 raise ValueError('Runtime entry disabled or invalid explicit test selection')
def main():
 root,sid,allow_runtime=selection(sys.argv[1:])
 incoming=os.fdopen(sys.stdin.fileno(),'rb',buffering=0,closefd=False)
 raw=incoming.readline(1026)
 if not raw.endswith(b'\n') or len(raw)>1025:raise ValueError('Bounded lease required')
 lease=RuntimeLease.from_pipe(raw[:-1],sid,allow_runtime)
 if lease.mode!=(RUNTIME_MODE if allow_runtime else TEST_MODE):raise ValueError('Lease mode mismatch')
 lease.bind_adapter();box=Mailbox(str(root),sid,lease.key);box.claim_adapter()
 serve(SessionClient(box,lease),lease,box,incoming)
if __name__=='__main__':main()
