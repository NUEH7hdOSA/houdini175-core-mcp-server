"""User-scoped DPAPI, public dummy metadata only. No production capability generation."""
import ctypes,os
from ctypes import wintypes as W
from mailbox_transport import canonical,MailboxError
from test_lease import TestLease,LeaseError
class HandoffError(Exception):pass
LIMIT=16384
class Blob(ctypes.Structure):
 _fields_=[('cbData',W.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]
def crypt(raw,sid,protect):
 if os.name!='nt' or not raw or len(raw)>LIMIT:raise HandoffError('Unsupported or oversized sealed handoff')
 data=ctypes.create_string_buffer(raw);entropy=ctypes.create_string_buffer(sid.encode('ascii'))
 src=Blob(len(raw),ctypes.cast(data,ctypes.POINTER(ctypes.c_ubyte)))
 ent=Blob(32,ctypes.cast(entropy,ctypes.POINTER(ctypes.c_ubyte)));dst=Blob()
 api=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
 kernel.LocalFree.argtypes=[W.HLOCAL];kernel.LocalFree.restype=W.HLOCAL
 if protect:
  fn=api.CryptProtectData;fn.argtypes=[ctypes.POINTER(Blob),W.LPCWSTR,ctypes.POINTER(Blob),W.LPVOID,W.LPVOID,W.DWORD,ctypes.POINTER(Blob)]
  fn.restype=W.BOOL;ok=fn(ctypes.byref(src),None,ctypes.byref(ent),None,None,1,ctypes.byref(dst))
 else:
  fn=api.CryptUnprotectData;fn.argtypes=[ctypes.POINTER(Blob),W.LPVOID,ctypes.POINTER(Blob),W.LPVOID,W.LPVOID,W.DWORD,ctypes.POINTER(Blob)]
  fn.restype=W.BOOL;ok=fn(ctypes.byref(src),None,ctypes.byref(ent),None,None,1,ctypes.byref(dst))
 if not ok:raise HandoffError('Sealed handoff integrity or user-context rejected')
 try:
  if dst.cbData>LIMIT:raise HandoffError('Sealed handoff size rejected')
  return ctypes.string_at(dst.pbData,dst.cbData)
 finally:kernel.LocalFree(ctypes.cast(dst.pbData,W.HLOCAL))
def publish_dummy_handoff(box,lease):
 if lease.sid!=box.session_id:raise HandoffError('Handoff session mismatch')
 raw=lease.pipe_message();TestLease.from_pipe(raw,box.session_id)
 sealed=crypt(raw,box.session_id,True)
 with box._lock():
  path=os.path.join(box.root,'handoff.dpapi')
  if os.path.exists(path):raise HandoffError('Handoff already published')
  box._publish(path,sealed,LIMIT)
def consume_dummy_handoff(box):
 try:
  with box._lock():
   used=os.path.join(box.root,'handoff.used')
   if os.path.exists(used):raise HandoffError('Handoff already consumed')
   raw=crypt(box._read(os.path.join(box.root,'handoff.dpapi'),LIMIT),box.session_id,False)
   lease=TestLease.from_pipe(raw,box.session_id)
   box._publish(used,canonical({'session':box.session_id,'dummy_only':True}),1024)
   return lease
 except (MailboxError,LeaseError,OSError):raise HandoffError('Sealed handoff unavailable or expired; no retry')
