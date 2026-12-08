"""Dormant runtime I/O factory; tests use only the fixed public fixture."""
from mailbox_transport import Mailbox
from thread_transport import IOThread
from runtime_handoff import publish_runtime_handoff
from runtime_lease import RUNTIME_MODE

def make_runtime_io(root,pump,lease):
 def publish(box,value):return publish_runtime_handoff(box,value,allow_runtime=value.mode==RUNTIME_MODE)
 return IOThread(Mailbox(root,lease.sid,lease.key),pump,lease,publisher=publish)
