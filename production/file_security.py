"""Read-only owner/reparse checks, Python 2.7 compatible. Never alters ACLs."""
import os
import ctypes
from ctypes import wintypes as W

class SecurityError(Exception):pass

def is_reparse(path):
    if os.name!='nt':return os.path.islink(path)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetFileAttributesW.argtypes=[W.LPCWSTR];kernel.GetFileAttributesW.restype=W.DWORD
    value=kernel.GetFileAttributesW(path)
    if value==0xffffffff:raise SecurityError('File attributes unavailable')
    return bool(value&0x400)

def owner_matches(path):
    if os.name!='nt':return os.stat(path).st_uid==os.geteuid()
    adv=ctypes.WinDLL('advapi32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    adv.GetFileSecurityW.argtypes=[W.LPCWSTR,W.DWORD,W.LPVOID,W.DWORD,ctypes.POINTER(W.DWORD)]
    adv.GetFileSecurityW.restype=W.BOOL
    needed=W.DWORD()
    adv.GetFileSecurityW(path,1,None,0,ctypes.byref(needed))
    if not needed.value:raise SecurityError('Owner inspection unavailable')
    security=ctypes.create_string_buffer(needed.value)
    if not adv.GetFileSecurityW(path,1,security,needed.value,ctypes.byref(needed)):raise SecurityError('Owner inspection denied')
    owner=W.LPVOID();defaulted=W.BOOL()
    adv.GetSecurityDescriptorOwner.argtypes=[W.LPVOID,ctypes.POINTER(W.LPVOID),ctypes.POINTER(W.BOOL)]
    if not adv.GetSecurityDescriptorOwner(security,ctypes.byref(owner),ctypes.byref(defaulted)):raise SecurityError('Owner unavailable')
    kernel.GetCurrentProcess.restype=W.HANDLE
    adv.OpenProcessToken.argtypes=[W.HANDLE,W.DWORD,ctypes.POINTER(W.HANDLE)]
    token=W.HANDLE()
    if not adv.OpenProcessToken(kernel.GetCurrentProcess(),8,ctypes.byref(token)):raise SecurityError('Current owner identity unavailable')
    kernel.CloseHandle.argtypes=[W.HANDLE]
    try:
        adv.GetTokenInformation.argtypes=[W.HANDLE,ctypes.c_int,W.LPVOID,W.DWORD,ctypes.POINTER(W.DWORD)]
        size=W.DWORD();adv.GetTokenInformation(token,1,None,0,ctypes.byref(size))
        if not size.value:raise SecurityError('Current owner identity unavailable')
        buffer=ctypes.create_string_buffer(size.value)
        if not adv.GetTokenInformation(token,1,buffer,size.value,ctypes.byref(size)):raise SecurityError('Current owner inspection denied')
        sid=ctypes.cast(buffer,ctypes.POINTER(W.LPVOID))[0]
        adv.EqualSid.argtypes=[W.LPVOID,W.LPVOID];adv.EqualSid.restype=W.BOOL
        return bool(adv.EqualSid(owner,sid))
    finally:kernel.CloseHandle(token)

def check_path(root,path):
    # Decode before splitting: a CP932 character can contain the byte for a backslash.
    if os.name == 'nt':
        if isinstance(root, bytes):
            root = root.decode('mbcs')
        if isinstance(path, bytes):
            path = path.decode('mbcs')
    root=os.path.abspath(root);path=os.path.abspath(path)
    if os.path.normcase(path)!=os.path.normcase(root) and not os.path.normcase(path).startswith(os.path.normcase(root)+os.sep):raise SecurityError('Path outside session')
    current=path
    while True:
        if is_reparse(current):raise SecurityError('Reparse path refused')
        parent=os.path.dirname(current)
        if parent==current:break
        current=parent
    if not owner_matches(path):raise SecurityError('Unexpected file owner')
