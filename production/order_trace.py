"""Write stage evidence for one isolated worker without reading the geometry files."""
from __future__ import print_function
from contextlib import contextmanager
import json
import os
import sys

try:
    INTEGER_TYPES = (int, long)
except NameError:
    INTEGER_TYPES = (int,)


def text_value(value):
    if isinstance(value, bytes):
        return value.decode(sys.getfilesystemencoding(), "replace")
    return value


def tracked_errors():
    """HOM 17.5 uses classic Python 2 classes outside the Exception hierarchy."""
    return (Exception, getattr(sys.modules.get("hou"), "Error", Exception))


def error_detail(error):
    kind = error.__class__.__name__
    formatters = (repr, str) if isinstance(error, Exception) else (str, repr)
    for formatter in formatters:
        try:
            message = text_value(formatter(error))
            if message:
                return kind, message
        except tracked_errors():
            continue
    return kind, "Exception message unavailable"


def preserve_primary_error(action, operation):
    """A secondary trace I/O error must not replace the active worker exception."""
    try:
        return action()
    except tracked_errors():
        try:
            sys.stderr.write("Diagnostic trace I/O failed during " + operation + "\n")
            sys.stderr.flush()
        except tracked_errors():
            pass


def reported_os_codes(error):
    """Read the numeric fields carried by this exception, without sampling thread state."""
    if not isinstance(error, EnvironmentError):
        return {}
    result = {}
    for name in ('errno', 'winerror'):
        try:
            value = getattr(error, name, None)
        except tracked_errors():
            continue
        if type(value) in INTEGER_TYPES and -0x80000000 <= value <= 0xffffffff:
            result[name] = value
    return result


def record_obj_return(directory, fingerprint):
    """Record the return before writing to stdout or inspecting the returned mesh."""
    record = {'schema': 1, 'job': os.path.basename(directory), 'pid': os.getpid(),
              'phase': 'standard_obj_load_returned', 'obj_file': 'artifacts/geometry.obj',
              'obj': fingerprint}
    path = os.path.join(directory, 'obj-load-return.json')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags, 0o600), 'wb') as stream:
        stream.write(json.dumps(record, ensure_ascii=True, allow_nan=False).encode('ascii'))


def record_obj_exception(directory, fingerprint, checkpoint, error):
    """Save only fields obtained from the exception raised by the standard OBJ call."""
    record = {'schema': 1, 'job': os.path.basename(directory), 'worker_pid': os.getpid(),
              'phase': 'standard_obj_load_exception', 'checkpoint': checkpoint,
              'obj': fingerprint, 'obj_file': 'artifacts/geometry.obj', 'details': {},
              'truncated_fields': []}
    def add(name, value):
        value = text_value(value)
        if not isinstance(value, type(u'')) or not value:
            return
        if len(value) > 2048:
            record['truncated_fields'].append(name)
        record['details'][name] = value[:2048]

    add('class_name', error.__class__.__name__)
    if checkpoint == 'load_python_error':
        codes = reported_os_codes(error)
        if codes:
            record['exception_codes'] = codes
    if checkpoint in ('load_raised', 'load_hom_error'):
        for name in ('exceptionTypeName', 'description', 'instanceMessage'):
            try:
                add(name, getattr(error, name)())
            except tracked_errors():
                continue
    if 'instanceMessage' not in record['details']:
        add('formatted_message', error_detail(error)[1])
    path = os.path.join(directory, 'OBJ-LOAD-ERROR.json')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags, 0o600), 'wb') as stream:
        stream.write((json.dumps(record, ensure_ascii=True, sort_keys=True) + '\n').encode('ascii'))


@contextmanager
def open_trace(directory, preparation=False):
    filename = "setup-stages.jsonl" if preparation else "order-stages.jsonl"
    path = os.path.join(directory, filename)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0)
    stream = os.fdopen(os.open(path, flags, 0o600), "wb")
    try:
        yield stream
    except:
        # Python 2 classic exceptions and control-flow exceptions also need cleanup.
        preserve_primary_error(stream.close, "close")
        raise
    else:
        stream.close()


@contextmanager
def stage(stream, name, path):
    def write(status, **detail):
        detail.update(stage=name, status=status, pid=os.getpid(), path=text_value(path))
        stream.write((json.dumps(detail, ensure_ascii=True, sort_keys=True) + "\n").encode("ascii"))
        stream.flush()

    write("start")
    try:
        yield
    except tracked_errors() as error:
        kind, detail = error_detail(error)
        preserve_primary_error(lambda: write("failed", error_type=kind, error=detail), "failure record")
        raise
    write("passed")
