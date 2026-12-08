"""Sealed one-use handoff for dormant bootstrap; runtime mode requires explicit gate."""
import os
from sealed_handoff import crypt,LIMIT,HandoffError
from mailbox_transport import canonical,MailboxError
from runtime_lease import RuntimeLease
from test_lease import LeaseError

def publish_runtime_handoff(box,lease,allow_runtime=False):
 if lease.sid!=box.session_id:raise HandoffError('Handoff session mismatch')
 raw=lease.pipe_message();RuntimeLease.from_pipe(raw,box.session_id,allow_runtime)
 sealed=crypt(raw,box.session_id,True);lease.require()
 with box._lock():
  if box.is_closed():raise HandoffError('Session already closed')
  path=os.path.join(box.root,'handoff.dpapi')
  if os.path.exists(path):raise HandoffError('Handoff already published')
  box._publish(path,sealed,LIMIT)

def consume_runtime_handoff(box,allow_runtime=False):
 try:
  with box._lock():
   if box.is_closed():raise HandoffError('Session revoked')
   used=os.path.join(box.root,'handoff.used')
   if os.path.exists(used):raise HandoffError('Handoff already consumed')
   raw=crypt(box._read(os.path.join(box.root,'handoff.dpapi'),LIMIT),box.session_id,False)
   lease=RuntimeLease.from_pipe(raw,box.session_id,allow_runtime)
   box._publish(used,canonical({'session':box.session_id,'mode':lease.mode}),1024)
   return lease
 except (MailboxError,LeaseError,OSError):raise HandoffError('Handoff rejected; no automatic retry')
