"""The user's own HIP files: listing, a scan before anything loads them, and read-only inspection.

The folder comes from the server's start-up environment (BOUNDED_MCP_HIP_DIR), never from a request; a request
names only a plain .hip file directly inside it.  A .hip file is a text cpio archive, so scan_hip reads it
without Houdini and lists everything that could run code when the file is loaded or cooked: HScript in
.start/.variables/.aliases/.takeconfig beyond the lines Houdini writes itself, the hou.session module, embedded
or extra asset libraries, custom expression functions, Python expressions and nodes, command nodes and
command-running HScript functions.  A file with any of these is loaded only after the MCP user approves that
exact file (by SHA-256), or when the server starts with BOUNDED_MCP_HIP_AUTO_APPROVE=1.  The worker copies the
file into its own job folder, hashes and scans the copy again, and refuses it unless it is clean or is the
approved file.

Inspection never cooks: parms with expressions are reported as their expression text, string parms as their
raw (unexpanded) text, and only constant numeric parms are evaluated.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import io
import json
import os
import re

Q = chr(34)

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

HIP_DIR_ENV = 'BOUNDED_MCP_HIP_DIR'
HIP_AUTO_APPROVE_ENV = 'BOUNDED_MCP_HIP_AUTO_APPROVE'
FILE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.-]{0,91}\.hip(lc)?\Z')
MAX_FILES = 64
MAX_BYTES = 256 * 1024 * 1024
MAX_ENTRIES = 200000
MAX_NODES = 2000
MAX_PARMS = 48
MAX_TEXT = 400
MAX_REPORT_BYTES = 8 * 1024 * 1024
FOLDER = 'hip'

# Load-time HScript that Houdini 17.5 writes itself.
NUMBER = r'-?[0-9.]+(e[+-]?[0-9]+)?'
START_LINE = re.compile(r'^(fplayback( -[a-z] [a-z0-9.]+)*|tcur NUM|fps NUM|tset NUM NUM|frange NUM NUM|'
                        r'unitlength NUM|unitmass NUM)\Z'.replace('NUM', NUMBER))
DEFAULT_PROMPT = "prompt '`strcat(oppwf(), \" -> \")`'"
VARIABLE_LINE = re.compile(r"^set -g [A-Za-z_][A-Za-z0-9_]{0,63} = '[^'`$\\]*'\Z")
DEFAULT_ALIASES = frozenset(("alias bye 'quit'", "alias cd 'opcf'", "alias cp 'opcp'", "alias h 'history'",
                             "alias hython 'python'", "alias ls 'opls'", "alias matramp 'opramp'", "alias opcd 'opcf'",
                             "alias oppwd 'oppwf'", "alias pwd 'oppwf'", "alias rm 'oprm'"))
TAKE_LINE = re.compile(r'^takename -g [A-Za-z0-9_]{1,64}\Z')
FALLBACK_LINE = re.compile(r'^[A-Za-z0-9]+/[A-Za-z0-9_:.]+ (otls/OPlib[A-Za-z0-9]+\.hda|[A-Za-z]:/PROGRA~1/SIDEEF~1/'
                           r'HOUDIN~1\.[0-9]{3}/houdini/otls/OPlib[A-Za-z0-9]+\.hda)\Z')
DUMMY_TYPE = re.compile(br'\x00\x00\x00[\x01-\x7f]([A-Z][A-Za-z0-9]*/[A-Za-z0-9_:.]{1,80})\x00')
COMMAND_NODE_TYPES = ('unix', 'shell')
APPLICATION_LINE = re.compile(r'^(compproject|texcache|shopvisible)( +[-+A-Za-z0-9.]+)*\Z')
# Only the default single take, with no parm overrides.
DEFAULT_TAKES = re.compile(br'^HoudiniTakeFile [0-9.]+\ntake name [A-Za-z0-9_]{1,64} kids 0\n\x00\x00\x00\x02e\n\Z')
CWD_LINE = re.compile(r'^(opcf /[A-Za-z0-9_/]*|takeset [A-Za-z0-9_]{1,64})\Z')
# Backtick strings that Houdini's own nodes store (Mantra apply_stylesheets) are left out of the scan.
HOUDINI_STRINGS = ('`pythonexprs(\\"\' \'.join(hou.styles.styles())\\")`',)


# Display-only commands Houdini writes into .application when a scene is saved from the GUI.
GUI_COMMANDS = frozenset(
    'audiopanel chopview colorsettings cplane desk glcache imgdispopt imgview imgview2d imgviewhist imgviewtime '
    'networkeditor omparm panepath performance viewagentopts viewbackground viewcamera viewdisplay viewdispopts viewdispset '
    'vieweffect viewergrouplist viewerinspect vieweroption viewerstow viewinfotext viewlayout viewlight viewname '
    'viewonionskin vieworthogrid viewposteffects viewroto viewsnapshotoption viewtransform viewtype viewupdate '
    'viewuvgrid'.split())
# Viewport names Houdini writes as backtick vpname() calls in viewtype/viewname lines.
VPNAME = re.compile(r'`vpname\("[A-Za-z0-9_.]{1,200}", ?[0-9]{1,2}\)`')
GUI_UNSAFE = re.compile(r'[`;]|\\\Z')
# hou.session that Houdini writes when autosave is turned on.
SESSION_LINE = re.compile(r'^hou\.hscript\("autosave (on|off)"\)\Z')
# .hiplc (Houdini Indie): each entry starts with this mark, a 28-digit hex header and its name.
LC_MARK = b'HouLC\x1a'
LC_HEADER = re.compile(br'^[0-9a-f]{28}\Z')
LC_CONTINUE = 'LIMITED_COMMERCIAL_FILE' + '!' * 3


RULES = {'.cwd': (CWD_LINE, 'startup_commands')}


def hip_dir(environ=None):
    folder = (os.environ if environ is None else environ).get(HIP_DIR_ENV, '')
    if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError('No HIP folder is configured; the user can start the server with ' + HIP_DIR_ENV +
                         ' set to a folder of .hip files')
    return folder


def hip_files(folder):
    """[(file name, absolute path)] of the regular .hip files directly inside folder."""
    found = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if FILE_RE.match(name) and os.path.isfile(path) and not os.path.islink(path):
            found.append((name, path))
    return found[:MAX_FILES]


def hip_path(name):
    if not isinstance(name, STRING) or not FILE_RE.match(name):
        raise ValueError('file must be a plain .hip file name from list_hip_files')
    files = dict(hip_files(hip_dir()))
    if name not in files:
        raise ValueError('No such .hip file in the HIP folder: ' + name)
    return files[name]


def read_hip(path):
    if os.path.getsize(path) > MAX_BYTES:
        raise ValueError('HIP file exceeds the size limit: ' + os.path.basename(path))
    with open(path, 'rb') as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('HIP file exceeds the size limit: ' + os.path.basename(path))
    return data


def cpio_entries(data):
    """[(name, bytes)] of an odc ('070707') cpio archive, the format Houdini writes .hip files in."""
    entries, i = [], 0
    while i < len(data):
        header = data[i:i + 76]
        if len(header) < 76 or header[:6] != b'070707' or not header[6:].isdigit():
            raise ValueError('Not a Houdini .hip archive (or a compressed or unsupported one)')
        namesize, filesize = int(header[59:65], 8), int(header[65:76], 8)
        start = i + 76 + namesize
        if namesize < 2 or start + filesize > len(data) or data[start - 1:start] != b'\x00':
            raise ValueError('Truncated .hip archive')
        name = data[i + 76:start - 1].decode('latin-1')
        entries.append((name, data[start:start + filesize]))
        i = start + filesize
        if len(entries) > MAX_ENTRIES:
            raise ValueError('HIP archive has too many entries')
        if name == 'TRAILER!!!' and data[i:i + 6] != b'070707':
            break
    if not entries:
        raise ValueError('Empty .hip archive')
    return entries


def hiplc_entries(data):
    """[(name, bytes)] of a .hiplc file; nested limited-commercial marks stay in the entry they belong to."""
    entries = []
    for chunk in data.split(LC_MARK)[1:]:
        name, sep, body = chunk[28:].partition(b'\x00')
        if not LC_HEADER.match(chunk[:28]) or not sep:
            raise ValueError('Not a Houdini .hiplc file (or a damaged one)')
        name = name.decode('latin-1')
        if name != LC_CONTINUE:
            entries.append((name, body))
        elif not entries:
            raise ValueError('Not a Houdini .hiplc file (or a damaged one)')
        elif body:
            entries[-1] = (entries[-1][0], entries[-1][1] + LC_MARK + chunk)
        if len(entries) > MAX_ENTRIES:
            raise ValueError('HIP archive has too many entries')
    if not entries:
        raise ValueError('Empty .hiplc file')
    return entries


def archive_entries(data):
    return hiplc_entries(data) if data.startswith(LC_MARK) else cpio_entries(data)


def source_name(name):
    """Name of the job's copy; a .hiplc stays a .hiplc."""
    return 'source.hiplc' if name.endswith('.hiplc') else 'source.hip'


def _application_line(line):
    if APPLICATION_LINE.match(line):
        return True
    return line.split(' ', 1)[0] in GUI_COMMANDS and not GUI_UNSAFE.search(VPNAME.sub('', line))



def _lines(raw):
    return [line.strip() for line in raw.decode('latin-1').splitlines() if line.strip()]


def _forbidden(text):
    from node_ops import FORBIDDEN_FUNCTIONS
    words = re.findall(r'[A-Za-z_][A-Za-z0-9_]*\s*\(', text)
    return sorted(set(w.rstrip('( \t').lower() for w in words) & set(FORBIDDEN_FUNCTIONS))


def _scan_section(name, raw, reasons):
    """Top-level (dot) sections; returns False for a name that is not one."""
    lines = _lines(raw)
    if name == '.hou.session':
        if any(not SESSION_LINE.match(l) for l in lines):
            reasons.add('session_module')
    elif name == '.start':
        if any(not START_LINE.match(l) and l != DEFAULT_PROMPT for l in lines):
            reasons.add('startup_commands')
    elif name == '.variables':
        if any(not VARIABLE_LINE.match(l) for l in lines):
            reasons.add('startup_commands')
    elif name == '.aliases':
        if set(lines) - DEFAULT_ALIASES:
            reasons.add('hscript_aliases')
    elif name == '.takeconfig':
        if any(not TAKE_LINE.match(l) for l in lines):
            reasons.add('take_commands')
    elif name in ('.OPlibraries', '.OPpreferences'):
        if raw.strip():
            reasons.add('asset_libraries')
    elif name == '.OPfallbacks':
        if any(not FALLBACK_LINE.match(l) for l in lines):
            reasons.add('asset_libraries')
    elif name == '.defotl':
        if raw.strip():
            reasons.add('embedded_assets')
    elif name == 'expression.func':
        if any(not l.startswith('#') for l in lines):
            reasons.add('custom_functions')
    elif name == '.takes':
        if not DEFAULT_TAKES.match(raw):
            reasons.add('take_overrides')
    elif name == '.application':
        if not all(_application_line(l) for l in lines):
            reasons.add('startup_commands')
    elif name in RULES:
        pattern, reason = RULES[name]
        if any(not pattern.match(l) for l in lines):
            reasons.add(reason)
    elif name == '.scenefilevisualizers':
        if raw.strip():
            reasons.add('unknown_section')
    elif name in ('.OPdummydefs', 'TRAILER!!!', '.styles', '.contextoptions', '.userdata'):
        pass
    elif name.startswith('.'):
        reasons.add('unknown_section')
    else:
        return False
    return True


def _scan_node_entry(name, raw, reasons):
    text = raw.decode('latin-1')
    if name.endswith('.init'):
        match = re.search(r'^type = (\S+)', text, re.M)
        kind = match.group(1).lower() if match else ''
        if 'python' in kind:
            reasons.add('python_node')
        elif kind.split('::')[0] in COMMAND_NODE_TYPES:
            reasons.add('command_node')
    elif name.endswith('.chn'):
        if re.search(r'language\s*=\s*python', text):
            reasons.add('python_expression')
        if _forbidden(text):
            reasons.add('command_functions')
    elif name.endswith('.spareparmdef'):
        if re.search(r'script_callback_language' + Q + r'\s+' + Q + 'python', text):
            reasons.add('python_callbacks')
    elif name.endswith('.parm'):
        for known in HOUDINI_STRINGS:
            text = text.replace(known, '')
        if any(_forbidden(quoted) for quoted in re.findall(r'`[^`]*`', text)):
            reasons.add('command_functions')


def scan_hip(data):
    """Sorted reasons this .hip file needs the user's approval before it is loaded (empty when clean)."""
    reasons = set()
    entries = archive_entries(data)
    fallback_types, dummy = set(), b''
    for name, raw in entries:
        if name == '.OPfallbacks':
            fallback_types.update(l.split(' ', 1)[0] for l in _lines(raw))
        if name == '.OPdummydefs':
            dummy = raw
        if not _scan_section(name, raw, reasons):
            _scan_node_entry(name, raw, reasons)
    # Fallback definitions stored in the file, for types the fallback libraries above do not supply.
    if set(t.decode('latin-1') for t in DUMMY_TYPE.findall(dummy)) - fallback_types:
        reasons.add('asset_definitions')
    return sorted(reasons)


def file_report(name, path):
    """list_hip_files entry: size, hash and the scan result."""
    try:
        size = os.path.getsize(path)
        if size > MAX_BYTES:
            return {'file': name, 'bytes': size, 'too_large': True}
        data = read_hip(path)
    except (IOError, OSError):
        return {'file': name, 'readable': False, 'error': 'file_unreadable'}
    try:
        reasons = scan_hip(data)
    except ValueError as error:
        return {'file': name, 'bytes': size, 'readable': False, 'error': str(error)}
    return {'file': name, 'bytes': size, 'sha256': hashlib.sha256(data).hexdigest(),
            'needs_approval': bool(reasons), 'reasons': reasons}


def hip_listing():
    """list_hip_files: no Houdini needed."""
    folder = hip_dir()
    return {'hip_files': [file_report(name, path) for name, path in hip_files(folder)],
            'note': 'Inspect one with hip_inspect_job (file = a name above). Files with needs_approval contain code '
                    'that can run when they load or cook; they open only after the user approves that exact file.'}


def hip_auto_approve_setting(environ=None):
    return (os.environ if environ is None else environ).get(HIP_AUTO_APPROVE_ENV) == '1'


def approval_message(name, digest, reasons):
    return '\n'.join(['The AI asks to open your HIP file in a new isolated Houdini 17.5 job. It contains code that can',
                      'run when Houdini loads or cooks it. Approve only if you trust this file.', '',
                      '%s (SHA-256 %s): %s' % (name, digest, ', '.join(reasons))])


def approve_hip(args, auto, can_elicit, ask):
    """Parent, before any worker: None for a clean file, else an approval record for this exact file."""
    from vex_approval import VexNotApproved
    data = read_hip(hip_path(args['file']))
    reasons = scan_hip(data)
    if not reasons:
        return None
    digest = hashlib.sha256(data).hexdigest()
    if auto:
        return {'mode': 'auto_approved_by_server_setting', 'hip_sha256': digest, 'reasons': reasons}
    if not can_elicit or ask is None:
        raise VexNotApproved('This MCP client cannot show an approval prompt, so a HIP file with code (' +
                             ', '.join(reasons) + ') was not opened. The user can allow it by starting the server with ' +
                             HIP_AUTO_APPROVE_ENV + '=1.')
    schema = {'type': 'object', 'required': ['approve'],
              'properties': {'approve': {'type': 'boolean', 'title': 'Open this HIP file',
                                         'description': 'Check only if you trust the HIP file listed above.'}}}
    reply = ask('elicitation/create', {'message': approval_message(args['file'], digest, reasons), 'requestedSchema': schema})
    result = reply.get('result') if isinstance(reply, dict) else None
    content = result.get('content') if isinstance(result, dict) else None
    if isinstance(result, dict) and result.get('action') == 'accept' and isinstance(content, dict) and content.get('approve') is True:
        return {'mode': 'approved_by_user', 'hip_sha256': digest, 'reasons': reasons}
    if reply is None:
        raise VexNotApproved('No approval arrived in time, so the HIP file was not opened.')
    raise VexNotApproved('The user did not approve the HIP file, so it was not opened.')


def validate_inspect(args):
    if type(args) is not dict or set(args) != set(('file',)):
        raise ValueError('hip_inspect_job takes exactly: file')
    if not isinstance(args['file'], STRING) or not FILE_RE.match(args['file']):
        raise ValueError('file must be a plain .hip file name from list_hip_files')
    return dict(args)


def worker_request(args, approval):
    """The worker's stdin: the request plus the approved hash (never from the AI)."""
    request = dict(args)
    request['approved_sha256'] = (approval or {}).get('hip_sha256')
    return request


# ---- worker -------------------------------------------------------------------------------------------------

def copy_checked(cwd, request):
    """Worker: copy the named file into the job, then re-scan the copy before Houdini sees it."""
    data = read_hip(hip_path(request['file']))
    folder = os.path.join(cwd, FOLDER)
    os.mkdir(folder)
    target = os.path.join(folder, source_name(request['file']))
    with open(target, 'wb') as handle:
        handle.write(data)
    digest = hashlib.sha256(data).hexdigest()
    reasons = scan_hip(data)
    if reasons and digest != request.get('approved_sha256'):
        raise ValueError('HIP file needs approval or changed since it was approved')
    return target, digest, reasons


def _clip(text):
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + '...'


def _parm_value(hou, parm):
    try:
        expression = parm.expression()
    except hou.OperationFailed:
        expression = None
    if expression is not None:
        return {'expression': _clip(expression), 'language': str(parm.expressionLanguage()).split('.')[-1]}
    kind = parm.parmTemplate().type()
    if kind == hou.parmTemplateType.String:
        return _clip(parm.unexpandedString())
    if kind == hou.parmTemplateType.Menu:
        return parm.evalAsString()
    value = parm.eval()
    return value if isinstance(value, (int, float)) else _clip(str(value))


SKIPPED_TEMPLATES = ('Folder', 'FolderSet', 'Separator', 'Label', 'Button')


def _node_record(hou, node):
    record = {'path': node.path(), 'type': node.type().nameWithCategory(),
              'inputs': [i.path() if i else None for i in node.inputs()], 'flags': {}}
    for flag, getter in (('display', 'isDisplayFlagSet'), ('render', 'isRenderFlagSet'), ('bypass', 'isBypassed'),
                         ('locked', 'isHardLocked')):
        if hasattr(node, getter):
            try:
                record['flags'][flag] = bool(getattr(node, getter)())
            except hou.Error:
                pass
    parms, skipped = {}, 0
    for parm in node.parms():
        if parm.parmTemplate().type().name() in SKIPPED_TEMPLATES:
            continue
        try:
            if parm.isAtDefault():
                continue
        except hou.Error:
            pass
        if len(parms) >= MAX_PARMS:
            skipped += 1
            continue
        parms[parm.name()] = _parm_value(hou, parm)
    record['parms'] = parms
    if skipped:
        record['parms_not_listed'] = skipped
    return record


def inspect_hip(hou, cwd, out, request):
    path, digest, reasons = copy_checked(cwd, request)
    hou.hipFile.load(path, suppress_save_prompt=True, ignore_load_warnings=True)
    nodes, total = [], 0
    for node in hou.node('/').allSubChildren():
        if node.isInsideLockedHDA():
            continue  # an asset's own contents are its definition, not the scene
        total += 1
        if len(nodes) < MAX_NODES:
            nodes.append(_node_record(hou, node))
    start, end = hou.playbar.frameRange()
    report = {'version': 1, 'file': request['file'], 'sha256': digest, 'approval_reasons': reasons,
              'fps': hou.fps(), 'frame_range': [start, end], 'node_count': total,
              'nodes_truncated': total > len(nodes), 'nodes': nodes,
              'cameras': [n['path'] for n in nodes if n['type'] == 'Object/cam'],
              'lights': [n['path'] for n in nodes if n['type'].split('::')[0] in
                         ('Object/hlight', 'Object/envlight', 'Object/ambient', 'Object/indirectlight')]}
    text = json.dumps(report, sort_keys=True)
    with io.open(os.path.join(out, 'hip_report.json'), 'w', encoding='utf-8') as handle:
        handle.write(text.decode('utf-8') if isinstance(text, bytes) else text)
    return report


def finish_inspection(run, args):
    path = os.path.join(str(run), 'artifacts', 'hip_report.json')
    if os.path.getsize(path) > MAX_REPORT_BYTES:
        raise ValueError('HIP inspection report too large')
    with io.open(path, encoding='utf-8') as handle:
        report = json.load(handle)
    if report.get('version') != 1 or report.get('file') != args['file'] or not isinstance(report.get('nodes'), list):
        raise ValueError('Malformed HIP inspection report')
    with open(os.path.join(str(run), FOLDER, source_name(args['file'])), 'rb') as handle:
        if hashlib.sha256(handle.read()).hexdigest() != report['sha256']:
            raise ValueError('HIP copy changed during inspection')
    report['note'] = ('Read-only: nothing was cooked. Expression parms show their expression and string parms their raw '
                      'text; only parms that differ from their defaults are listed.')
    return report
