"""session_library: switch a folder library, for this server process only, to a folder the user listed at start.

The AI never names a path.  The user lists the folders a session may switch to when starting the server, one
setting per library, as name=absolute path entries separated by |:

    BOUNDED_MCP_IMPORT_DIR_CHOICES = shots=D:\\work\\shots|props=D:\\work\\props

The AI calls session_library with a library and the name of one of those entries (or null to go back to the
start setting).  The MCP user then approves that exact folder in a prompt (MCP elicitation) that shows its path,
unless the user started the server with BOUNDED_MCP_LIBRARY_AUTO_APPROVE=1.  The choice lives in this process's
own environment, so the list tools, the jobs and server_status all see the same folder, and it is gone when the
server process exits.  Replies and server_status carry the entry name only, never the path.
Python 3 (parent).
"""
import datetime
import os
import re

from server_status import LIBRARIES, library_status

SWITCHABLE = ('import', 'hip', 'hda', 'export')
CHOICES_SUFFIX = '_CHOICES'
AUTO_APPROVE_ENV = 'BOUNDED_MCP_LIBRARY_AUTO_APPROVE'
NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z')
MAX_CHOICES = 16
SCHEMA = {'type': 'object', 'required': ['approve'],
          'properties': {'approve': {'type': 'boolean', 'title': 'Use this folder',
                                     'description': 'Check only if this server may read (or, for export, write) '
                                                    'the folder shown above until it exits.'}}}


def tool_schema():
    return {'type': 'object', 'required': ['library', 'choice'], 'additionalProperties': False,
            'properties': {
                'library': {'enum': list(SWITCHABLE),
                            'description': 'The folder library to switch for this server process.'},
                'choice': {'type': ['string', 'null'], 'maxLength': 32,
                           'description': 'The name of one entry the user listed in <library setting>_CHOICES '
                                          '(server_status libraries.<library>.choices), or null to go back to the '
                                          'start setting.'}}}


def choices_setting(library):
    return LIBRARIES[library][0] + CHOICES_SUFFIX


def parse_choices(text):
    """{name: path} from 'name=path|name=path'; malformed entries are skipped and counted, never guessed."""
    found, skipped = {}, 0
    for entry in (text or '').split('|'):
        entry = entry.strip()
        if not entry:
            continue
        name, sep, path = entry.partition('=')
        name, path = name.strip(), path.strip().strip('"')
        if not sep or not NAME_RE.match(name) or name in found or not os.path.isabs(path) or len(found) >= MAX_CHOICES:
            skipped += 1
            continue
        found[name] = path
    return found, skipped


class SessionLibraries:
    """The choices the user listed at start (read once) and the session selection of each library."""

    def __init__(self, environ=None, clock=None):
        source = os.environ if environ is None else environ
        self.environ = source
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'))
        self.auto = source.get(AUTO_APPROVE_ENV) == '1'
        self.choices, self.skipped = {}, {}
        for library in SWITCHABLE:
            self.choices[library], self.skipped[library] = parse_choices(source.get(choices_setting(library), ''))
        self.start_values = dict((library, source.get(LIBRARIES[library][0])) for library in SWITCHABLE)
        self.selected = {}

    def describe(self, library):
        """What server_status adds to a library entry: where its folder comes from and the names it may switch to."""
        if library not in SWITCHABLE:
            return {}
        info = {'source': 'session_choice' if library in self.selected else 'start_setting',
                'choices': sorted(self.choices[library]), 'choices_setting': choices_setting(library)}
        if self.choices[library] and library not in self.selected:
            info['session_action'] = ('The AI may call session_library with one of choices; the user approves the '
                                      'folder in a prompt. It lasts until the server exits.')
        if self.skipped[library]:
            info['choices_skipped'] = self.skipped[library]
        if library in self.selected:
            info['session_choice'] = self.selected[library]['choice']
            info['session_choice_since'] = self.selected[library]['at']
            info['session_note'] = ('Chosen with session_library for this server process only; it ends when the '
                                    'server exits, or with session_library choice null.')
        return info

    def _set(self, library, value):
        env = LIBRARIES[library][0]
        if value is None:
            self.environ.pop(env, None)
        else:
            self.environ[env] = value

    def select(self, args, can_elicit, ask):
        """Apply a validated request; returns the reply, or raises LibraryChoiceRefused."""
        library, choice = args['library'], args['choice']
        if choice is None:
            had = self.selected.pop(library, None)
            self._set(library, self.start_values[library])
            return self._reply(library, 'start_setting_restored' if had else 'start_setting_kept', None)
        if choice not in self.choices[library]:
            listed = sorted(self.choices[library])
            raise LibraryChoiceRefused(
                'choice', 'unknown_choice',
                ('%s is not one of the folders the user listed in %s (%s). The AI cannot add folders; the user adds '
                 'name=absolute path entries there and restarts the server.'
                 % (choice, choices_setting(library), ', '.join(listed) if listed else 'none listed')))
        path = self.choices[library][choice]
        state = library_status(library, {LIBRARIES[library][0]: path})
        if not state['enabled']:
            raise LibraryChoiceRefused('choice', state['state'],
                                       'The folder of %s is not usable (%s), so nothing changed. %s'
                                       % (choice, state['state'], state['action']))
        mode = 'auto_approved_by_server_setting'
        if not self.auto:
            mode = self._ask(library, choice, path, can_elicit, ask)
        self._set(library, path)
        self.selected[library] = {'choice': choice, 'at': self.clock(), 'approval': mode}
        return self._reply(library, 'selected', mode)

    @staticmethod
    def _ask(library, choice, path, can_elicit, ask):
        if not can_elicit or ask is None:
            raise LibraryChoiceRefused('choice', 'no_approval_prompt',
                                       'This MCP client cannot show an approval prompt, so the folder was not '
                                       'switched. The user can allow listed folders without prompts by starting the '
                                       'server with ' + AUTO_APPROVE_ENV + '=1.')
        what = LIBRARIES[library][2]
        message = ('The AI asks to use the %s folder "%s" for this server session only:\n%s\n'
                   'It holds %s. The choice ends when the server exits.' % (library, choice, path, what))
        reply = ask('elicitation/create', {'message': message, 'requestedSchema': SCHEMA})
        result = reply.get('result') if isinstance(reply, dict) else None
        content = result.get('content') if isinstance(result, dict) else None
        if isinstance(result, dict) and result.get('action') == 'accept' and isinstance(content, dict) \
                and content.get('approve') is True:
            return 'approved_by_user'
        if reply is None:
            raise LibraryChoiceRefused('choice', 'no_answer', 'No approval arrived in time, so the folder was not switched.')
        raise LibraryChoiceRefused('choice', 'declined', 'The user did not approve the folder, so nothing changed.')

    def _reply(self, library, outcome, mode):
        status = library_status(library, self.environ)
        status.update(self.describe(library))
        return {'library': library, 'outcome': outcome, 'approval': mode, 'state': status['state'],
                'enabled': status['enabled'], 'status': status, 'started_houdini': False,
                'note': 'list tools, jobs and server_status now use this folder until the server exits.'}


class LibraryChoiceRefused(Exception):
    def __init__(self, path, code, message):
        Exception.__init__(self, message)
        self.path = path
        self.code = code


def validate(args):
    if type(args) is not dict or set(args) != {'library', 'choice'}:
        raise ValueError('session_library takes exactly: library, choice')
    if args['library'] not in SWITCHABLE:
        raise ValueError('library must be one of ' + ', '.join(SWITCHABLE))
    choice = args['choice']
    if choice is not None and (not isinstance(choice, str) or not NAME_RE.match(choice)):
        raise ValueError('choice must be null or an entry name (letters, digits, _ and -, up to 32)')
    return dict(args)
