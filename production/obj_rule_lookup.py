"""Record what the SOP worker can find immediately before its standard OBJ load."""
from __future__ import print_function

import ctypes
import hashlib
import json
import os
import sys
from ctypes import wintypes

from order_trace import tracked_errors
from python_paths import path_text

STOCK_SHA256 = 'c7b0a937456bac4c29449363260f8155c7e8d38e263b6989906ce42e2e758c71'


def path_key(path):
    return path_text(path).replace('/', '\\').lower()


def installed_keys(path):
    keys = {path_key(path)}
    short_path = ctypes.WinDLL('kernel32', use_last_error=True).GetShortPathNameW
    short_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    short_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = short_path(path, buffer, len(buffer))
    if 0 < length < len(buffer):
        keys.add(path_key(buffer.value))
    return keys


def lookup_status(first, paths, keys, digest):
    if first is None or paths is None or not paths:
        return 'unconfirmed'
    first_key, head = path_key(first), path_key(paths[0])
    def matches_install(value):
        # HOM may use 8.3 names for directories and the long name for GEOio.json.
        parts = value.split('\\')
        variants = [key.split('\\') for key in keys]
        return all(len(path) == len(parts) for path in variants) and all(
            any(parts[i] == path[i] for path in variants) for i in range(len(parts)))
    first_installed = matches_install(first_key)
    if first_key != head and not (first_installed and matches_install(head)):
        return 'lookup_disagrees'
    if not first_installed:
        return 'other_path_first'
    if digest != STOCK_SHA256:
        return 'installed_content_unconfirmed'
    if len(paths) != 1:
        return 'multiple_entries'
    return 'fixed_install_only'


def observe(hou, installed):
    record = {'first': None, 'all': None, 'installed_sha256': None, 'errors': {}}
    for key, query in [('first', hou_find_first), ('all', hou_find_all)]:
        try:
            record[key] = query(hou)
        except tracked_errors() as error:
            record['errors'][key] = error.__class__.__name__
    # Only read the known installation file. Other search entries are names observed by HOM.
    try:
        keys = installed_keys(installed)
        with open(installed, 'rb') as stream:
            raw = stream.read(65537)
        if len(raw) <= 65536:
            record['installed_sha256'] = hashlib.sha256(raw).hexdigest()
        record['status'] = lookup_status(record['first'], record['all'], keys, record['installed_sha256'])
    except tracked_errors() as error:
        record['status'] = 'unconfirmed'
        record['errors']['installed'] = error.__class__.__name__
    return record


def hou_find_first(hou):
    value = path_text(hou.findFile('GEOio.json'))
    if not isinstance(value, type(u'')) or not value or len(value) > 32767:
        raise ValueError('Invalid first search result')
    return value


def hou_find_all(hou):
    values = hou.findFiles('GEOio.json')
    if not isinstance(values, (tuple, list)) or len(values) > 64:
        raise ValueError('Invalid search list')
    paths = [path_text(v) for v in values]
    if any(not isinstance(v, type(u'')) or not v or len(v) > 32767 for v in paths):
        raise ValueError('Invalid search path')
    return paths


def record_lookup(job, fingerprint, hou):
    record = {'schema': 1, 'phase': 'before_standard_obj_load', 'job': os.path.basename(job),
              'pid': os.getpid(), 'obj_file': 'artifacts/geometry.obj', 'obj': fingerprint}
    try:
        installed = os.path.join(path_text(os.environ['ProgramFiles']), 'Side Effects Software',
                                 'Houdini 17.5.460', 'houdini', 'GEOio.json')
        record['lookup'] = observe(hou, installed)
    except tracked_errors() as error:
        record['lookup'] = {'status': 'unconfirmed', 'error': error.__class__.__name__}
    path = os.path.join(job, 'OBJ-GEOIO-LOOKUP.json')
    try:
        data = (json.dumps(record, sort_keys=True, ensure_ascii=True) + '\n').encode('ascii')
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
    except (IOError, OSError) as error:
        sys.stderr.write('OBJ lookup record unavailable (%s)\n' % error.__class__.__name__)
