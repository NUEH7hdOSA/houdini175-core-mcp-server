"""Owner-thread memory pump. No filesystem, sleeps, joins or GUI registration."""
import json,threading,timeit,time,math
from test_lease import LeaseError
class PumpBusy(Exception):pass
class PumpStopped(Exception):pass
class Ticket(object):
 def __init__(self,expires_at=None,monotonic_expiry=None):
  self.response=None;self.expires_at=expires_at
  self.monotonic_expiry=monotonic_expiry
  if self.monotonic_expiry is None and expires_at is not None:self.monotonic_expiry=timeit.default_timer()+max(0.,expires_at-time.time())
 def get_nowait(self):
  if self.response is None:raise PumpBusy('No response yet')
  return self.response
class OwnerPump(object):
 def __init__(self,session,lease):
  self.session=session;self.lease=lease;self.owner=threading.current_thread().ident
  self.lock=threading.Lock();self.pending=None;self.inflight=False;self.closed=False
  self.max_step_seconds=0.
 def submit(self,request,expires_at=None,monotonic_expiry=None):
  try:self.lease.require()
  except LeaseError:raise PumpStopped('Lease inactive')
  if self.closed:raise PumpStopped('Pump stopped')
  for expiry in (expires_at,monotonic_expiry):
   if expiry is not None and (type(expiry) not in (int,float) or isinstance(expiry,bool) or math.isnan(float(expiry)) or math.isinf(float(expiry))):raise PumpStopped('Invalid request expiry')
  raw=json.dumps(request,allow_nan=False)
  if len(raw)>4096:raise PumpStopped('Request too large')
  if not self.lock.acquire(False):raise PumpBusy('Memory slot busy')
  try:
   if self.closed:raise PumpStopped('Pump stopped')
   if self.pending is not None or self.inflight:raise PumpBusy('Memory slot full')
   copied=json.loads(raw)
   try:self.lease.require()
   except LeaseError:raise PumpStopped('Lease inactive')
   if self.closed:raise PumpStopped('Pump stopped')
   ticket=Ticket(expires_at,monotonic_expiry);item=(copied,ticket);self.pending=item
   if self.closed or self.lease.revoked:
    if self.pending is item:self.pending=None
    ticket.response={'error':'Session stopped before publication'}
    raise PumpStopped('Pump stopped')
   return ticket
  finally:self.lock.release()
 def stop(self):
  if threading.current_thread().ident!=self.owner:raise RuntimeError('Owner thread required')
  self.closed=True;self.lease.revoke();self.session.stop()
  item=self.pending;self.pending=None
  if item is not None:item[1].response={'error':'Session stopped before dispatch'}
 def step(self):
  if threading.current_thread().ident!=self.owner:raise RuntimeError('Owner thread required')
  try:self.lease.require()
  except LeaseError:self.stop();return False
  if self.closed:return False
  if not self.lock.acquire(False):return False
  try:
   item=self.pending
   if item is None:return False
   self.pending=None;self.inflight=True
  finally:self.lock.release()
  request,ticket=item;started=timeit.default_timer()
  try:
   self.lease.require()
   if (ticket.expires_at is not None and time.time()>=ticket.expires_at) or (ticket.monotonic_expiry is not None and timeit.default_timer()>=ticket.monotonic_expiry):
    ticket.response={'error':'Request expired before owner dispatch; no action taken'};self.lease.revoke();return True
   response=self.session.dispatch(request)
   try:self.lease.require()
   except LeaseError:
    self.lease.revoke();response={'error':'Lease ended during operation; outcome uncertain; no retry'}
   ticket.response=response
  except LeaseError:ticket.response={'error':'Lease inactive before dispatch'}
  finally:
   self.inflight=False;self.max_step_seconds=max(self.max_step_seconds,timeit.default_timer()-started)
   if not self.session.active or self.lease.revoked:self.stop()
  return True

def install_owner_callback(ui,pump):
 """Explicit dormant helper. This repository tests FAKE ui only; never auto-register."""
 if threading.current_thread().ident!=pump.owner:raise RuntimeError('Owner thread required')
 registered=[False]
 def stop():
  pump.stop()
  if registered[0]:
   ui.removeEventLoopCallback(tick);registered[0]=False
 def tick():
  try:pump.step()
  except Exception:stop();return
  if pump.closed:stop()
 ui.addEventLoopCallback(tick);registered[0]=True
 return stop
