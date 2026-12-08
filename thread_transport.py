"""I/O thread only: filesystem locks and waits never run in OwnerPump.step."""
import threading,time,timeit,os
from owner_pump import PumpBusy,PumpStopped
from test_lease import LeaseError
from mailbox_transport import MailboxError,canonical,MAX_RESPONSE
from sealed_handoff import publish_dummy_handoff
class IOProxy(object):
 def __init__(self,pump,lease,timeout=2,abort_check=None):self.pump=pump;self.lease=lease;self.timeout=timeout;self.abort_check=abort_check
 def stop(self):self.lease.revoke()
 def dispatch(self,request):return self.dispatch_bounded(request,None)
 def dispatch_bounded(self,request,expires_at,monotonic_expiry=None):
  started=timeit.default_timer()
  if monotonic_expiry is None:
   budget=self.timeout if expires_at is None else min(self.timeout,max(0.,expires_at-time.time()))
   deadline=started+budget
  else:deadline=min(started+self.timeout,monotonic_expiry)
  if deadline<=started:self.lease.revoke();return {'error':'Request expired before handoff; no action taken'}
  try:ticket=self.pump.submit(request,expires_at=expires_at,monotonic_expiry=deadline)
  except (PumpBusy,PumpStopped):self.lease.revoke();return {'error':'Owner handoff busy or inactive; no retry'}
  while timeit.default_timer()<deadline:
   if self.abort_check and self.abort_check():self.lease.revoke();return {'error':'Adapter startup aborted; outcome uncertain; no retry'}
   try:return ticket.get_nowait()
   except PumpBusy:pass
   try:self.lease.require()
   except LeaseError:return {'error':'Lease inactive; outcome uncertain; no retry'}
   time.sleep(.005)
  self.lease.revoke();return {'error':'Owner timeout; outcome uncertain; no retry'}
class IOThread(threading.Thread):
 def __init__(self,mailbox,pump,lease,publisher=None):
  threading.Thread.__init__(self);self.daemon=True;self.mailbox=mailbox;self.pump=pump;self.lease=lease
  self.reason=None;self.finished=threading.Event()
  self.publisher=publisher or publish_dummy_handoff
 def run(self):
  try:
   self.mailbox.claim_worker()
   self.publisher(self.mailbox,self.lease)
   with self.mailbox._lock():self.mailbox._publish(os.path.join(self.mailbox.root,'ready.json'),canonical({'mode':getattr(self.lease,'mode','PUBLIC_DUMMY_ONLY'),'ready':True}),MAX_RESPONSE)
   proxy=IOProxy(self.pump,self.lease,abort_check=self.mailbox.is_aborted)
   while True:
    self.lease.require()
    if self.mailbox.is_aborted():self.lease.revoke();raise LeaseError('Producer abort requested')
    self.mailbox.pump(proxy);time.sleep(.02)
  except LeaseError:self.reason='lease_ended'
  except Exception as exc:
   self.reason=getattr(exc,'test_reason',type(exc).__name__)
   self.lease.revoke()
  finally:
   if self.reason=='lease_ended':
    try:self.mailbox.publish_terminal()
    except Exception:self.reason='terminal_notice_unavailable'
   self.finished.set()
