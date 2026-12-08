"""Measure the current Windows Core worker before it creates geometry (Python 2.7)."""
from __future__ import print_function
import ctypes
from ctypes import wintypes as W
import hashlib
import json
import os
import re

from python_paths import capture, path_text
from order_trace import error_detail, tracked_errors


class FileInformation(ctypes.Structure):
    _fields_ = [
        ("attributes", W.DWORD), ("created", W.FILETIME), ("accessed", W.FILETIME),
        ("written", W.FILETIME), ("volume", W.DWORD), ("size_high", W.DWORD),
        ("size_low", W.DWORD), ("links", W.DWORD), ("index_high", W.DWORD),
        ("index_low", W.DWORD),
    ]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
open_existing = kernel.CreateFileW
open_existing.argtypes = (W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE)
open_existing.restype = W.HANDLE
file_info = kernel.GetFileInformationByHandle
file_info.argtypes = (W.HANDLE, ctypes.POINTER(FileInformation))
file_info.restype = W.BOOL
close_handle = kernel.CloseHandle
close_handle.argtypes = (W.HANDLE,)
close_handle.restype = W.BOOL


def identity(path):
    # Metadata access only. BACKUP_SEMANTICS allows directory handles as well.
    handle = open_existing(path, 0, 7, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        info = FileInformation()
        if not file_info(handle, ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not (info.index_high or info.index_low):
            raise ValueError("file index unavailable")
        return (info.volume, info.index_high, info.index_low)
    finally:
        close_handle(handle)


def local_drive(path):
    if not isinstance(path, type(u"")):
        return None
    value = path.replace("/", "\\")
    if value.startswith("\\\\?\\"):
        value = value[4:]
    return value[:2].lower() if re.match(r"^[A-Za-z]:\\", value) else None


def check_paths(runtime, install):
    join = os.path.join
    python = join(install, "python27")
    hom = join(install, "houdini", "python2.7libs")
    def variants(directory, module):
        return [join(directory, module + ext) for ext in (".py", ".pyc", ".pyo")]
    expected = {
        "executable": [join(install, "bin", "hython.exe")],
        "prefix": [python], "exec_prefix": [python],
        "python_dll": [join(install, "bin", "python27.dll"), join(python, "python27.dll")],
        "stdlib_os": variants(join(python, "Lib"), "os"),
        "hou_module": variants(hom, "hou"), "native_hou_module": [join(hom, "_hou.pyd")],
    }
    results = {}
    for field, paths in expected.items():
        value = runtime.get(field)
        known = [p for p in paths if os.path.exists(p)]
        result = {"observed": value, "expected": known, "status": "unavailable"}
        if known and local_drive(value) == local_drive(install) and local_drive(install):
            try:
                actual = identity(value)
                ids = [(p, identity(p)) for p in known]
                matched = next((p for p, key in ids if key == actual), None)
                result.update(status="match" if matched else "different", matched=matched)
            except (OSError, ValueError) as exc:
                result["reason"] = repr(exc)
        results[field] = result
    return results


def loaded_temp_directory(install, evidence):
    """Query the UT library already required by the measured 17.5.460 hython executable."""
    get_module = kernel.GetModuleHandleW
    get_module.argtypes = (W.LPCWSTR,)
    get_module.restype = W.HMODULE
    handle = get_module(u"libUT.dll")
    if not handle:
        raise ValueError("libUT.dll is not already loaded")
    filename = kernel.GetModuleFileNameW
    filename.argtypes = (W.HMODULE, W.LPWSTR, W.DWORD)
    filename.restype = W.DWORD
    buf = ctypes.create_unicode_buffer(32768)
    length = filename(handle, buf, len(buf))
    if not 0 < length < len(buf):
        raise ValueError("cannot resolve loaded libUT.dll path")
    path = evidence["loaded_libUT"] = buf.value
    expected = evidence["expected_libUT"] = os.path.join(install, "bin", "libUT.dll")
    if not local_drive(path) or local_drive(path) != local_drive(expected) or identity(path) != identity(expected):
        raise ValueError("loaded libUT.dll differs from installed 17.5.460 library")
    # Supplying an existing handle avoids loading a second copy. HDK returns a borrowed const char*.
    getter = ctypes.CDLL(path, handle=handle)["?UTgetTmpDir@@YAPEBDXZ"]
    getter.argtypes = ()
    getter.restype = ctypes.c_char_p
    value = getter()
    if not value:
        raise ValueError("UTgetTmpDir returned an empty directory")
    evidence["returned_path_bytes_hex"] = value.encode("hex")
    # The directory still has to match the job and its Windows file identity below.
    decoded = path_text(value)
    if decoded.encode("mbcs") != value:
        raise ValueError("Houdini temp directory is not lossless in the Windows code page")
    return decoded


def temp_path_key(path):
    path = path.replace("/", "\\")
    if path.startswith("\\\\?\\"):
        path = path[4:]
    return path.rstrip("\\").lower()


def match_job_directory(job, expected, actual):
    from file_security import check_path
    check_path(job, expected)
    if not os.path.isdir(expected) or not local_drive(expected) or local_drive(actual) != local_drive(expected):
        return False
    if temp_path_key(actual) != temp_path_key(expected):
        # Look up only the trusted directory. Never open an unexpected path to check an alias.
        get_short = kernel.GetShortPathNameW
        get_short.argtypes = (W.LPCWSTR, W.LPWSTR, W.DWORD)
        get_short.restype = W.DWORD
        buf = ctypes.create_unicode_buffer(32768)
        count = get_short(expected, buf, len(buf))
        if not 0 < count < len(buf):
            return False
        long_parts = temp_path_key(expected).split(os.sep)
        short_parts = temp_path_key(buf.value).split(os.sep)
        observed_parts = temp_path_key(actual).split(os.sep)
        if (len(observed_parts) != len(long_parts) or len(short_parts) != len(long_parts)
                or any(part not in (long_name, short_name)
                       for part, long_name, short_name in zip(observed_parts, long_parts, short_parts))):
            return False
    return identity(actual) == identity(expected)


def check_effective_temp(job, install, evidence):
    evidence["expected"] = os.path.join(job, "temp")
    actual = evidence["observed"] = loaded_temp_directory(install, evidence)
    evidence["status"] = "match" if match_job_directory(job, evidence['expected'], actual) else "unconfirmed"


def verify_before_geometry(cwd, raw, hou):
    record = {"stage": "before_geometry", "geometry_io_performed_at_capture": False,
              "cwd": path_text(cwd), "pid": os.getpid(), "stdin_sha256": hashlib.sha256(raw).hexdigest(),
              "python_and_core_match": False, "effective_temp": {"status": "not_measured"},
              "effective_preferences": {"status": "not_measured"}}
    try:
        record["measurement_step"] = "python_capture"
        runtime = record["runtime"] = capture()
        record["measurement_step"] = "bundled_path_comparison"
        install = os.path.join(path_text(os.environ["ProgramFiles"]), "Side Effects Software", "Houdini 17.5.460")
        checks = record["path_checks"] = check_paths(runtime, install)
        record["measurement_step"] = "houdini_core"
        context = record["core"] = {}
        context["houdini_version"] = list(hou.applicationVersion())
        context["application"] = path_text(hou.applicationName())
        context["requested_license"] = path_text(os.environ.get("HOUDINI_SCRIPT_LICENSE"))
        category = hou.licenseCategory()
        context["license_category"] = str(category)
        context["commercial"] = category == hou.licenseCategoryType.Commercial
        core = (context["houdini_version"] == [17, 5, 460] and context["application"] == "hescape"
                and context["requested_license"] == "hescape" and context["commercial"])
        ok = (core and runtime["python_version"] == [2, 7, 15]
              and all(c["status"] == "match" for c in checks.values()))
        record["python_and_core_match"] = ok
        if ok:
            record["measurement_step"] = "effective_temp"
            record["effective_temp"]["status"] = "unconfirmed"
            check_effective_temp(path_text(cwd), install, record["effective_temp"])
        if record["effective_temp"]["status"] == "match":
            record["measurement_step"] = "effective_preferences"
            prefs = record["effective_preferences"]
            prefs["status"] = "unconfirmed"
            prefs["expected"] = os.path.join(path_text(cwd), "prefs", "17.5")
            prefs["observed"] = path_text(hou.homeHoudiniDirectory())
            if match_job_directory(path_text(cwd), prefs["expected"], prefs["observed"]):
                prefs["status"] = "match"
        if not ok or record["effective_preferences"]["status"] == "match":
            record["measurement_step"] = "comparison_complete"
    except tracked_errors() as exc:
        record["measurement_error_type"], record["measurement_error"] = error_detail(exc)
    target = os.path.join(cwd, "PRE_GEOMETRY.json")
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write((json.dumps(record, sort_keys=True, ensure_ascii=True) + "\n").encode("ascii"))
    if not record["python_and_core_match"]:
        raise RuntimeError("Bundled Python/Core identity unconfirmed; see PRE_GEOMETRY.json")
    if record["effective_temp"]["status"] != "match":
        raise RuntimeError("Effective Houdini temp not confirmed in this job; see PRE_GEOMETRY.json")

    if record["effective_preferences"]["status"] != "match":
        raise RuntimeError("Effective Houdini preferences not confirmed in this job; see PRE_GEOMETRY.json")
