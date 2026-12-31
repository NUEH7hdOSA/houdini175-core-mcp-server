"""Light, Houdini-free answers about the server itself: folder libraries, uptime, idle limit, jobs and past results.

Nothing here starts a worker or takes caller paths.  Folder states never include the folder's path or file
names, only what a client needs to tell setup, permission and scan problems apart.
Python 3 (parent).
"""
import datetime
import hashlib
import json
import os
import time
import uuid
from collections import OrderedDict

# name -> (environment variable, kind of entry, what the folder holds, tools that need it)
LIBRARIES = OrderedDict([
    ('import', ('BOUNDED_MCP_IMPORT_DIR', 'folder', 'geometry files', ['list_import_files', 'file_import', 'alembic_import', 'turnaround_body', 'paint'])),
    ('hip', ('BOUNDED_MCP_HIP_DIR', 'folder', '.hip files', ['list_hip_files', 'hip_inspect_job', 'hip_edit_job', 'hip_rig_job'])),
    ('hda', ('BOUNDED_MCP_HDA_DIR', 'folder', '.hda files', ['hda_library_job', 'user_hda0', 'user_hda1', 'user_hda2'])),
    ('export', ('BOUNDED_MCP_EXPORT_DIR', 'folder', 'exported files (written)', ['exports'])),
    ('labs', ('BOUNDED_MCP_LABS_HDA', 'file', 'the pinned SideFX Labs 17.5 library', ['labs_*'])),
])

ACTIONS = {
    'ready': 'None.',
    'directory_unset': 'The user sets {env} to an absolute path of {what} and restarts the MCP server.',
    'export_unset': 'Nothing is missing for a job: jobs, their files and tools that write files work without this folder, and later calls name a file by job and sha256. Only when the user '
                    'wants copies in a folder of their own, they set {env} to an absolute path and restart the MCP server.',
    'not_absolute': '{env} must be an absolute path; the user fixes it and restarts the MCP server.',
    'not_found': 'The folder named by {env} does not exist; the user creates it or fixes {env} and restarts the server.',
    'not_a_directory': '{env} names a file, not a folder; the user fixes it and restarts the MCP server.',
    'not_a_file': '{env} must name the library file itself; the user fixes it and restarts the MCP server.',
    'access_denied': 'The server account cannot read that folder; the user grants read access (or moves the files) '
                     'and calls again. No restart is needed.',
    'not_writable': 'The server account cannot write that folder; the user grants write access. No restart is needed.',
    'scan_failed': 'The folder could not be listed (it may be offline or locked); the user checks the drive and calls again.',
    'file_unreadable': 'Some entries could not be read; their entries say so. The user checks those files.',
}


class LibraryUnavailable(Exception):
    """A list tool could not use its folder; code is one of the ACTIONS keys."""

    def __init__(self, library, code, action):
        Exception.__init__(self, '%s: %s' % (library, code))
        self.library = library
        self.code = code
        self.action = action


def _state(path, kind, writable=False):
    if not path:
        return 'directory_unset'
    if not os.path.isabs(path):
        return 'not_absolute'
    try:
        os.stat(path)
    except PermissionError:
        return 'access_denied'
    except FileNotFoundError:
        return 'not_found'
    except OSError:
        return 'scan_failed'
    if kind == 'file':
        if not os.path.isfile(path):
            return 'not_a_file'
        try:
            with open(path, 'rb') as handle:
                handle.read(1)
        except PermissionError:
            return 'access_denied'
        except OSError:
            return 'scan_failed'
        return 'ready'
    if not os.path.isdir(path):
        return 'not_a_directory'
    try:
        os.listdir(path)
    except PermissionError:
        return 'access_denied'
    except OSError:
        return 'scan_failed'
    if writable and not os.access(path, os.W_OK):
        return 'not_writable'
    return 'ready'


def library_status(name, environ=None):
    env, kind, what, needed_by = LIBRARIES[name]
    path = (os.environ if environ is None else environ).get(env, '').strip()
    state = _state(path, kind, writable=(name == 'export'))
    return {'state': state, 'enabled': state == 'ready', 'configured': bool(path),
            'readable': state in ('ready', 'not_writable'), 'setting': env, 'holds': what, 'used_by': needed_by,
            'action': ACTIONS['export_unset' if name == 'export' and state == 'directory_unset' else state].format(env=env, what=what)}


def libraries(environ=None):
    return OrderedDict((name, library_status(name, environ)) for name in LIBRARIES)


def require_library(name, environ=None):
    """Raise LibraryUnavailable before a list tool touches its folder, unless the folder is ready."""
    status = library_status(name, environ)
    if not status['enabled']:
        raise LibraryUnavailable(name, status['state'], status['action'])


def refusal_text(failure, tool):
    """The isError text of a list tool that could not use its folder: a code and what to do first."""
    return json.dumps({'error': failure.code, 'library': failure.library, 'tool': tool, 'action': failure.action,
                       'started_houdini': False,
                       'retry': 'Calling again changes nothing until the action above is done.'}, allow_nan=False)


def request_sha256(name, arguments):
    """SHA-256 of the tool call: the tool name and its arguments as canonical JSON (sorted keys, no spaces, UTF-8)."""
    canonical = json.dumps({'name': name, 'arguments': arguments}, sort_keys=True, separators=(',', ':'),
                           ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _utc(stamp):
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


class StatusBook:
    """What this server process has done: when it started, its jobs and their results by request hash."""

    MAX_RESULTS = 32
    MAX_RESULT_BYTES = 4 * 1024 * 1024

    def __init__(self, clock=time.monotonic, wall=time.time):
        self.clock = clock
        self.wall = wall
        self.instance = uuid.uuid4().hex
        self.started = clock()
        self.started_wall = wall()
        self.last_message = self.started
        self.idle_timeout = None
        self.results = OrderedDict()
        self.last_job = None
        from code_revision import code_digest, git_commit
        self.code_at_start = code_digest()
        self.commit_at_start = git_commit()

    def touch(self):
        self.last_message = self.clock()

    def finish(self, tool, digest, result, job_id=None):
        state = 'failed' if result.get('isError') else 'succeeded'
        self.last_job = {'tool': tool, 'request_sha256': digest, 'status': state, 'finished_at': _utc(self.wall())}
        if job_id:
            self.last_job['job_id'] = job_id
        size = sum(len(item.get('text', '')) for item in result.get('content', []))
        self.results.pop(digest, None)
        if size <= self.MAX_RESULT_BYTES:
            self.results[digest] = {'tool': tool, 'status': state, 'finished_at': self.last_job['finished_at'],
                                    'result': result}
            while len(self.results) > self.MAX_RESULTS:
                self.results.popitem(last=False)

    def lookup(self, digest):
        record = self.results.get(digest)
        if record is None:
            return {'request_sha256': digest, 'status': 'unknown', 'server_instance': self.instance,
                    'note': 'This server process has no finished job with that request hash. It keeps the last '
                            '%d results in memory only; a restarted server (new server_instance) has none. '
                            'If server_status shows the same instance, the request did not finish in this process.' % self.MAX_RESULTS}
        return dict(record, request_sha256=digest, server_instance=self.instance)

    def status(self, server):
        from houdini_host import status as host_status
        now = self.clock()
        return {
            'server': server.server_name, 'version': '0.5.0', 'server_instance': self.instance, 'process_id': os.getpid(),
            'started_at': _utc(self.started_wall), 'uptime_seconds': int(now - self.started),
            'idle_seconds_before_this_call': int(now - self.last_message),
            'idle_timeout_seconds': self.idle_timeout,
            'idle_timeout_note': ('no idle limit: the server runs until the client closes the connection'
                                  if self.idle_timeout is None else
                                  'the server exits after this many seconds without any client message'),
            'client_can_show_approval_prompts': bool(server.client_elicitation),
            'jobs': {'budget': server.job_budget, 'used': server.jobs, 'remaining': max(0, server.job_budget - server.jobs),
                     'note': 'Houdini jobs per server process; list tools, server_status and job_result do not count. '
                             'When none remain, the user restarts the MCP server.'},
            'houdini': host_status(server.host_state()) if hasattr(server, 'host_state') else None,
            'note': 'The server answers one call at a time, so this reply also means no job is running now.',
            'last_job': self.last_job,
            'results_kept': len(self.results),
            'generator': _generator(),
            'libraries': _with_sessions(libraries(), getattr(server, 'session_libraries', None)),
            'code': self.code(),
            'tools': sorted(server.tool_names()) if hasattr(server, 'tool_names') else None,
            'features': _features(),
            'limits': _limits(),
        }

    def code(self):
        from code_revision import code_digest
        now = code_digest()
        changed = None if now['sha256'] is None or self.code_at_start['sha256'] is None \
            else now['sha256'] != self.code_at_start['sha256']
        return {'sha256_at_start': self.code_at_start['sha256'], 'files': self.code_at_start['files'],
                'missing_files': self.code_at_start['missing'], 'git_commit_at_start': self.commit_at_start,
                'changed_on_disk_since_start': changed,
                'note': ('The files on disk differ from the ones this process loaded: its tool list and checks are '
                         'out of date. The user restarts the MCP server (or reconnects it in the client).'
                         if changed else 'This process runs the code that is on disk.' if changed is False else
                         'The code on disk could not be read to compare.')}


def _with_sessions(states, sessions):
    """Each library entry with where its folder comes from (start setting or session choice) and its choices."""
    if sessions is not None:
        for name, state in states.items():
            state.update(sessions.describe(name))
    return states


def _generator():
    """Whether picture_generate can run, without the folder's path."""
    from picture_generate import generator
    return dict((k, v) for k, v in generator().items() if k != 'folder')


def _features():
    try:
        from code_revision import features
        return features()
    except Exception as failed:  # a feature list must never break the status call
        return {'error': type(failed).__name__}


def _limits():
    try:
        from limits import limits
        return limits()
    except Exception as failed:  # nor may the limits table
        return {'error': type(failed).__name__}
