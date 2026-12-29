"""Short ids for requests and their replies, so a client names an earlier one instead of sending it again.

Every accepted, refused or failed request of a tool that takes real arguments is kept under an id such as r12: its full
arguments, the full reply and its Houdini job.  With a folder the entries outlive the server process (a process runs few
jobs, then the user restarts it); without one they live in memory.  Numbers are never used twice in a folder, also with
two servers on it.  The same ids stand for a job in later requests: {"job": "r12"} gets the 32-hex job id, and the SHA-256
of the file that is meant, before the validators see it.
Python 3 (parent).
"""
import json
import os
import re

from input_errors import InputError
from request_patch import pick

ID = re.compile(r'^r[1-9][0-9]{0,8}\Z')
REFERENCE = re.compile(r'^ref:(r[1-9][0-9]{0,8})\.(\S{1,200})\Z')
SHORT_SHA = re.compile(r'^[0-9a-f]{8,63}\Z')
SHA = re.compile(r'^[0-9a-f]{64}\Z')
NAME = re.compile(r'^[a-z][a-z0-9_]{2,31}\Z')
KEEP = 400
MAX_BYTES = 8 * 1024 * 1024
FOLDER = 'requests'     # below runs/


class RequestBook:
    def __init__(self, folder=None):
        self.folder = folder
        self.memory = {}
        self.last = 0
        self.names_in_memory = {}

    def _path(self, ident):
        return os.path.join(self.folder, ident + '.json')

    def _numbers(self):
        if self.folder is None:
            return sorted(self.memory)
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        return sorted(int(n[1:-5]) for n in names if n.endswith('.json') and ID.match(n[:-5]))

    def save(self, entry):
        """The new id; an entry that cannot be written is kept in memory, so a full disk never fails a job."""
        numbers = self._numbers()
        number = max(numbers[-1] if numbers else 0, self.last, max(self.memory) if self.memory else 0) + 1
        data = json.dumps(entry, allow_nan=False, ensure_ascii=False)
        if len(data) > MAX_BYTES:
            entry = dict(entry, reply=None)
            data = json.dumps(entry, allow_nan=False, ensure_ascii=False)
        if self.folder is not None:
            try:
                os.makedirs(self.folder, exist_ok=True)
                for number in range(number, number + 100):
                    try:
                        with open(self._path('r%d' % number), 'x', encoding='utf-8') as out:
                            out.write(data)
                        break
                    except FileExistsError:
                        continue
                else:
                    raise OSError('no free id')
                for old in numbers[:max(0, len(numbers) + 1 - KEEP)]:
                    os.remove(self._path('r%d' % old))
                self.last = number
                return 'r%d' % number
            except OSError:
                pass
        self.memory[number] = json.loads(data)
        self.last = number
        for old in sorted(self.memory)[:-KEEP]:
            del self.memory[old]
        return 'r%d' % number

    def load(self, ident, where='base'):
        if not isinstance(ident, str) or not ID.match(ident):
            raise InputError(where, 'needs an id such as r12 from an earlier reply')
        number = int(ident[1:])
        if number in self.memory:
            return self.memory[number]
        if self.folder is not None:
            try:
                with open(self._path(ident), encoding='utf-8') as handle:
                    return json.loads(handle.read(4 * MAX_BYTES))
            except (OSError, ValueError):
                pass
        recent = ', '.join('r%d' % n for n in sorted(set(self._numbers()) | set(self.memory))[-5:])
        raise InputError(where, 'no kept request %s; the newest are %s' % (ident, recent or 'none'))

    # --- requests kept under a name (save_as): a template that patches adapt; never pruned ----------------------------

    def _named_path(self, name):
        return os.path.join(self.folder, 'named', name + '.json')

    def save_named(self, name, entry):
        """A later request of the same name replaces the earlier one."""
        self.names_in_memory[name] = entry
        if self.folder is not None:
            try:
                os.makedirs(os.path.join(self.folder, 'named'), exist_ok=True)
                with open(self._named_path(name) + '.new', 'w', encoding='utf-8') as out:
                    out.write(json.dumps(entry, allow_nan=False, ensure_ascii=False))
                os.replace(self._named_path(name) + '.new', self._named_path(name))
            except OSError:
                pass

    def named(self, name):
        if not isinstance(name, str) or not NAME.match(name):
            return None
        if self.folder is not None:
            try:
                with open(self._named_path(name), encoding='utf-8') as handle:
                    return json.loads(handle.read(4 * MAX_BYTES))
            except (OSError, ValueError):
                pass
        return self.names_in_memory.get(name)

    def names(self):
        found = set(self.names_in_memory)
        if self.folder is not None:
            try:
                found |= set(n[:-5] for n in os.listdir(os.path.join(self.folder, 'named')) if n.endswith('.json') and NAME.match(n[:-5]))
            except OSError:
                pass
        return sorted(found)

    def recent(self, count=10):
        out = []
        for number in sorted(set(self._numbers()) | set(self.memory), reverse=True)[:count]:
            entry = self.load('r%d' % number)
            out.append({'id': 'r%d' % number, 'tool': entry['tool'], 'state': entry['state'], 'at': entry['at']})
        return out

    # --- references in a request -------------------------------------------------------------------------------------

    def expand(self, value, where='', top=True, top_sha=False):
        """The request with ids and short hashes written out; top_sha: the request itself takes job with sha256."""
        if isinstance(value, str):
            found = REFERENCE.match(value)
            if not found:
                return value
            reply = self.load(found.group(1), where).get('reply')
            try:
                return pick(reply, found.group(2))
            except InputError as refused:
                raise InputError(where, '%s: %s' % (value[:80], refused.reason))
        if isinstance(value, list):
            return [self.expand(item, '%s[%d]' % (where, i), False) for i, item in enumerate(value)]
        if not isinstance(value, dict):
            return value
        value = dict((key, self.expand(item, (where + '.' if where else '') + str(key), False)) for key, item in value.items())
        job = value.get('job')
        if isinstance(job, str) and ID.match(job):
            self._write_out(value, job, where, top and not top_sha)
        elif isinstance(value.get('file'), str) and isinstance(value.get('sha256'), str) and SHORT_SHA.match(value['sha256']) and 'job' not in value:
            value['sha256'] = _import_sha(value['file'], value['sha256'], where + '.sha256')
        return value

    def _write_out(self, value, ident, where, top):
        entry = self.load(ident, where + '.job' if where else 'job')
        if not entry.get('job'):
            raise InputError(where + '.job' if where else 'job', '%s (%s, %s) made no files' % (ident, entry['tool'], entry['state']))
        value['job'] = entry['job']
        files = files_of(entry.get('reply'))
        for key, short in list(value.items()):
            if key != 'job' and isinstance(short, str) and SHORT_SHA.match(short):
                full = sorted(set(sha for sha in files.values() if sha.startswith(short)))
                if len(full) != 1:
                    raise InputError('%s.%s' % (where, key), '%s of %s begin with %s' % ('no file' if not full else 'several files', ident, short))
                value[key] = full[0]
        if where.endswith('surface.bake'):      # takes one hash per map instead of sha256
            if set(value) == {'job'}:
                value.update((m, files[n]) for m in ('curvature', 'ao', 'normal') for n in (m, m + '.png', 'bake/%s.png' % m) if n in files)
            return
        if top or 'sha256' in value or not files:
            return
        named = value.get('file')
        if isinstance(named, str) and named:
            last = named.split('/')[-1]
            hits = [name for name in files if name == named or name.split('/')[-1] in (last, last.rsplit('.', 1)[0])]
            if not where.endswith(('.params', '.image')):   # there file and job are two ways to say it, never both
                del value['file']
        else:
            # A part of an assembly and geometry nodes read .bgeo.sc; the tools without Houdini read .glb, then .obj.
            part = value.get('part')
            hits = ['parts/' + part] if isinstance(part, str) and part and 'parts/' + part in files else []
            geometry = where.endswith(('.params', '.source', '.weights_from', '.from'))
            for ending in ('.bgeo.sc',) if geometry else ('.glb', '.obj', '.fbx'):
                hits = hits or [name for name in files if name.endswith(ending)]
        if len(hits) > 1 and len(set(files[name] for name in hits)) > 1:
            raise InputError(where or 'job', '%s has several files that fit: %s; add "file", or sha256' % (ident, ', '.join(hits)[:300]))
        if not hits:
            raise InputError(where or 'job', '%s has no file that fits here; it has %s' % (ident, ', '.join(files)[:300] or 'none'))
        value['sha256'] = files[hits[0]]


def _import_sha(name, short, where):
    from file_io import import_dir, import_files, _file_sha256
    try:
        path = dict(import_files(import_dir())).get(name)
        full = _file_sha256(path) if path else None
    except (OSError, ValueError):
        full = None
    if full is None:
        raise InputError(where, 'a short SHA-256 needs a readable file of the import folder; %s is not one' % name[:96])
    if not full.startswith(short):
        raise InputError(where, '%s has changed: its SHA-256 now begins with %s, not %s' % (name, full[:8], short))
    return full


def files_of(reply):
    """{file name: SHA-256} of everything a reply lists: files, exports, maps, and parts as parts/<id>."""
    found = {}

    def look(value, key):
        if isinstance(value, list):
            for item in value:
                look(item, key)
        if not isinstance(value, dict):
            return
        sha = value.get('sha256')
        if isinstance(sha, str) and SHA.match(sha):
            name = value.get('file') or value.get('name') or key
            if isinstance(name, str) and name:
                found.setdefault(name, sha)
        for name, item in value.items():
            if name not in ('source', 'model', 'imports', 'skeleton', 'request'):  # what the job read, not what it made
                look(item, name)

    if isinstance(reply, dict):
        for part in reply.get('parts') or ():
            copied = part.get('copy') if isinstance(part, dict) else None
            if isinstance(copied, dict) and part.get('id'):
                sha = (copied.get('converted') or copied).get('sha256')
                if isinstance(sha, str) and SHA.match(sha):
                    found['parts/' + str(part['id'])] = sha
        look(dict((k, v) for k, v in reply.items() if k != 'parts'), '')
    return found
