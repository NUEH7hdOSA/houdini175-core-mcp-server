"""Observe the current Windows interpreter without importing Houdini or performing job I/O."""
from __future__ import print_function

import ctypes
import json
import os
import sys
from ctypes import wintypes


def loaded_python_dll():
    """Resolve the module already used by CPython, including 64-bit handles."""
    module_filename = ctypes.WinDLL("kernel32", use_last_error=True).GetModuleFileNameW
    module_filename.argtypes = (wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD)
    module_filename.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    count = module_filename(sys.dllhandle, buffer, len(buffer))
    if count == 0:
        raise ctypes.WinError(ctypes.get_last_error())
    if count >= len(buffer):
        raise ValueError("Loaded DLL path exceeds the output buffer")
    return buffer.value


def path_text(value):
    """Decode Python 2 byte paths with the Windows filesystem encoding."""
    if isinstance(value, bytes):
        return value.decode(sys.getfilesystemencoding())
    return value


def capture():
    """Keep independent observations when a Windows path cannot be measured."""
    sources = (
        ("executable", lambda: sys.executable),
        ("prefix", lambda: sys.prefix),
        ("exec_prefix", lambda: sys.exec_prefix),
        ("python_dll", loaded_python_dll),
        ("stdlib_os", lambda: os.__file__),
        ("hou_module", lambda: getattr(sys.modules.get("hou"), "__file__", None)),
        ("native_hou_module", lambda: getattr(sys.modules.get("_hou"), "__file__", None)),
        ("PYTHONHOME", lambda: os.environ.get("PYTHONHOME")),
        ("PYTHONPATH", lambda: os.environ.get("PYTHONPATH")),
    )
    result = {"python_version": list(sys.version_info[:3])}
    errors = {}
    for field, observe in sources:
        try:
            result[field] = path_text(observe())
        except (AttributeError, EnvironmentError, ValueError, ctypes.ArgumentError) as exc:
            result[field] = None
            # A decoder exception can contain the whole byte string, including environment text.
            reason = "Path could not be decoded" if isinstance(exc, UnicodeError) else repr(exc)
            errors[field] = {"type": type(exc).__name__, "reason": reason}
    if errors:
        result["capture_errors"] = errors
    return result


if __name__ == "__main__":
    print(json.dumps(capture(), ensure_ascii=True, sort_keys=True))
