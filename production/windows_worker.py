"""Start a Windows worker in its own kill-on-close Job Object with three private pipes."""
import ctypes as ct
from ctypes import wintypes as w
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from worker_boundary import WorkerBusy, WorkerDirectoryEncodingError, WorkerDirectoryTooLong
from dataclasses import dataclass
import io
import msvcrt
import os
import subprocess
import threading
import time

kernel = ct.WinDLL('kernel32', use_last_error=True)
size = ct.c_size_t


def api(name, result, *args):
    function = getattr(kernel, name)
    function.restype = result
    function.argtypes = args
    return function


class BasicLimits(ct.Structure):
    _fields_ = [('times', ct.c_longlong * 2), ('flags', w.DWORD),
                ('min_ws', size), ('max_ws', size), ('active_limit', w.DWORD),
                ('affinity', size), ('priority', w.DWORD), ('scheduling', w.DWORD)]


class Limits(ct.Structure):
    _fields_ = [('basic', BasicLimits), ('io', ct.c_ulonglong * 6), ('memory', size * 4)]


class Accounting(ct.Structure):
    _fields_ = [('times', ct.c_longlong * 4), ('faults', w.DWORD), ('total', w.DWORD),
                ('active', w.DWORD), ('terminated', w.DWORD)]


class Startup(ct.Structure):
    _fields_ = [('cb', w.DWORD), ('reserved', w.LPWSTR), ('desktop', w.LPWSTR), ('title', w.LPWSTR),
                ('dimensions', w.DWORD * 7), ('flags', w.DWORD), ('show', w.WORD), ('reserved_size', w.WORD),
                ('reserved_bytes', ct.c_void_p), ('stdin', w.HANDLE), ('stdout', w.HANDLE), ('stderr', w.HANDLE)]


class ExtendedStartup(ct.Structure):
    _fields_ = [('standard', Startup), ('attributes', ct.c_void_p)]


class ProcessInfo(ct.Structure):
    _fields_ = [('process', w.HANDLE), ('thread', w.HANDLE), ('pid', w.DWORD), ('tid', w.DWORD)]


create_job = api('CreateJobObjectW', w.HANDLE, ct.c_void_p, w.LPCWSTR)
set_job = api('SetInformationJobObject', w.BOOL, w.HANDLE, ct.c_int, ct.c_void_p, w.DWORD)
query_job = api('QueryInformationJobObject', w.BOOL, w.HANDLE, ct.c_int, ct.c_void_p, w.DWORD, ct.c_void_p)
terminate_job = api('TerminateJobObject', w.BOOL, w.HANDLE, w.UINT)
close = api('CloseHandle', w.BOOL, w.HANDLE)
init_attrs = api('InitializeProcThreadAttributeList', w.BOOL, ct.c_void_p, w.DWORD, w.DWORD, ct.POINTER(size))
set_attr = api('UpdateProcThreadAttribute', w.BOOL, ct.c_void_p, w.DWORD, size, ct.c_void_p, size, ct.c_void_p, ct.c_void_p)
delete_attrs = api('DeleteProcThreadAttributeList', None, ct.c_void_p)
create_process = api('CreateProcessW', w.BOOL, w.LPCWSTR, w.LPWSTR, ct.c_void_p, ct.c_void_p, w.BOOL,
                     w.DWORD, ct.c_void_p, w.LPCWSTR, ct.POINTER(ExtendedStartup), ct.POINTER(ProcessInfo))
exit_code = api('GetExitCodeProcess', w.BOOL, w.HANDLE, ct.POINTER(w.DWORD))


def checked(value):
    if not value:
        raise ct.WinError(ct.get_last_error())
    return value


def new_job(stack, name=None):
    ct.set_last_error(0)
    job = create_job(None, name)
    error = ct.get_last_error()
    if not job:
        raise ct.WinError(error)
    stack.callback(close, job)
    if name and error == 183:  # ERROR_ALREADY_EXISTS, another adapter owns the slot.
        raise WorkerBusy()
    limits = Limits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    checked(set_job(job, 9, ct.byref(limits), ct.sizeof(limits)))
    return job


@contextmanager
def installation_job(installation):
    """Own the named Job Object from admission through publishing the result."""
    path = os.path.normcase(os.path.realpath(installation))
    key = sha256(path.encode('utf-8')).hexdigest()
    with ExitStack() as stack:
        yield new_job(stack, r'Global\HoudiniMCP.CoreJob.' + key)


def counts(job):
    data = Accounting()
    checked(query_job(job, 1, ct.byref(data), ct.sizeof(data), None))
    return data.total, data.active


def spawn(job, argv, cwd, env, child_fds):
    handles = (w.HANDLE * 3)(*(msvcrt.get_osfhandle(fd) for fd in child_fds))
    jobs = (w.HANDLE * 1)(job)
    needed = size()
    init_attrs(None, 2, 0, ct.byref(needed))
    if not needed.value:
        raise ct.WinError(ct.get_last_error())
    attributes = ct.create_string_buffer(needed.value)
    checked(init_attrs(attributes, 2, 0, ct.byref(needed)))
    with ExitStack() as attributes_scope:
        attributes_scope.callback(delete_attrs, attributes)
        for handle in handles:
            os.set_handle_inheritable(handle, True)
            attributes_scope.callback(os.set_handle_inheritable, handle, False)
        # HANDLE_LIST limits inheritance. JOB_LIST assigns the job at process creation.
        checked(set_attr(attributes, 0, 0x20002, handles, ct.sizeof(handles), None, None))
        checked(set_attr(attributes, 0, 0x2000D, jobs, ct.sizeof(jobs), None, None))
        si = ExtendedStartup()
        si.standard.cb = ct.sizeof(si)
        si.standard.flags = subprocess.STARTF_USESTDHANDLES
        si.standard.stdin, si.standard.stdout, si.standard.stderr = handles
        si.attributes = ct.addressof(attributes)
        command = ct.create_unicode_buffer(subprocess.list2cmdline(argv))
        block = '\0'.join(k+'='+v for k,v in sorted(env.items(), key=lambda p:p[0].upper()))+'\0\0'
        environment = ct.create_unicode_buffer(block)
        flags = subprocess.CREATE_NO_WINDOW | 0x00000400 | 0x00080000  # Unicode env, extended startup.
        info = ProcessInfo()
        checked(create_process(argv[0], command, None, None, True, flags, environment, str(cwd),
                               ct.byref(si), ct.byref(info)))
        close(info.thread)
        return info


def utf16_length(path):
    return len(os.fspath(path).encode('utf-16-le', 'surrogatepass')) // 2


def short_directory(path):
    name = str(path)
    # GetShortPathNameW can require extended syntax to inspect an existing long local path.
    if len(path.drive) != 2 or not path.is_absolute():
        raise WorkerDirectoryTooLong()
    source = '\\\\?\\' + name
    get_short = api('GetShortPathNameW', w.DWORD, w.LPCWSTR, w.LPWSTR, w.DWORD)
    size_needed = get_short(source, None, 0)
    if not 1 < size_needed <= 32768:
        raise WorkerDirectoryTooLong()
    buf = ct.create_unicode_buffer(size_needed)
    actual = get_short(source, buf, size_needed)
    if not 0 < actual < size_needed:
        raise WorkerDirectoryTooLong()
    alias = type(path)(buf.value.removeprefix('\\\\?\\'))
    if not alias.is_absolute() or alias.drive.lower() != path.drive.lower() or not path.samefile(alias):
        raise WorkerDirectoryTooLong()
    return alias


def worker_path_encodable(path):
    # Python 2 on Windows receives script arguments through the ANSI code page.
    try:
        for part in path.parts[1:]:
            encoded = part.encode('mbcs')
            # 17.5 normalizes separator bytes before decoding the Windows path.
            # HOM interprets its preference path as UTF-8; libUT returns ACP bytes.
            if encoded != part.encode('utf-8') or encoded.decode('mbcs') != part or b'\\' in encoded or b'/' in encoded:
                return False
        return True
    except UnicodeError:
        return False


def worker_base_path(base, job_id):
    """Keep the UUID intact for the worker, receipts and parent-side checks."""
    suffix = os.path.join('runs', job_id)
    encodable = worker_path_encodable(base)
    if encodable and utf16_length(base / suffix) <= 258:
        return base
    try:
        alias = short_directory(base)
    except (OSError, WorkerDirectoryTooLong) as error:
        if not encodable:
            raise WorkerDirectoryEncodingError() from error
        raise WorkerDirectoryTooLong() from error
    if not worker_path_encodable(alias):
        raise WorkerDirectoryEncodingError()
    if utf16_length(alias / suffix) > 258:
        raise WorkerDirectoryTooLong()
    return alias


class CleanupUnconfirmed(RuntimeError):
    """The current adapter must not accept another job until it is restarted."""


@dataclass
class Outcome:
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool
    tree: dict


def run_worker(argv, *, cwd, env, request, timeout, job=None, capture=None):
    with ExitStack() as scope:
        if job is None:
            job = new_job(scope)
        with ExitStack() as child_ends:
            streams = []
            child_fds = []
            for direction in ('input','output','output'):
                r, wfd = os.pipe()
                child, parent = (r,wfd) if direction=='input' else (wfd,r)
                child_ends.callback(os.close, child)
                stream = os.fdopen(parent, 'wb' if direction=='input' else 'rb', buffering=0)
                streams.append(stream)
                scope.callback(stream.close)
                child_fds.append(child)
            deadline = time.monotonic()+timeout
            info = spawn(job, argv, cwd, env, child_fds)
            scope.callback(close, info.process)

        # Released child-side handles are essential for EOF. Drain both output pipes
        # concurrently while a third thread delivers the bounded JSON request.
        output = [b'', b'']
        eof = [False, False]
        errors = []
        def receive(index, stream):
            try:
                if capture is None:
                    output[index] = stream.read()
                else:
                    capture.streams[index].drain(stream)
                    output[index] = capture.streams[index].preview()
                eof[index] = True
            except OSError as exc:
                errors.append(exc)
        def send():
            try:
                data = memoryview(request.encode('ascii'))
                while data:
                    data = data[streams[0].write(data):]
            except BrokenPipeError:
                pass   # An early worker exit may close stdin without reading.
            except OSError as exc:
                errors.append(exc)
            finally:
                streams[0].close()
        threads = [threading.Thread(target=send, daemon=True)]
        threads += [threading.Thread(target=receive, args=(i,streams[i+1]), daemon=True) for i in range(2)]
        try:
            for thread in threads:
                thread.start()
            while True:
                total, active = counts(job)
                if not active and all(not thread.is_alive() for thread in threads):
                    timed_out = False
                    break
                remaining = deadline-time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                time.sleep(min(.015, remaining))
        finally:
            # This handle belongs only to this invocation. Never locate helpers by PID or name.
            try:
                total, active = counts(job)
                if active:
                    checked(terminate_job(job, 1460))   # ERROR_TIMEOUT
                limit = time.monotonic()+5.
                while active and time.monotonic()<limit:
                    time.sleep(.01)
                    total, active = counts(job)
                for thread in threads:
                    if thread.ident is not None:
                        thread.join(max(0.,limit-time.monotonic()))
                if active or any(thread.is_alive() for thread in threads) or not all(eof):
                    raise CleanupUnconfirmed('Worker cleanup or output drain unconfirmed')
            except OSError as exc:
                raise CleanupUnconfirmed('Worker cleanup could not be verified') from exc

        if errors:
            raise OSError('Worker pipe I/O failed') from errors[0]
        code = w.DWORD()
        checked(exit_code(info.process,ct.byref(code)))
        def decode(raw):
            with io.TextIOWrapper(io.BytesIO(raw),encoding=None,errors='replace') as stream:
                return stream.read()
        return Outcome(code.value,decode(output[0]),decode(output[1]),timed_out,
                       {'root_pid':info.pid,'total_processes':total,'active_processes':active,
                        'stdout_eof':eof[0],'stderr_eof':eof[1]})
