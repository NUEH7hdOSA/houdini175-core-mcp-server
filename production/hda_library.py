"""The user's own HDA library: inspection, the trusted manifest, and user_hda nodes in sop_graph_job.

The library folder comes from the server's start-up environment (BOUNDED_MCP_HDA_DIR), never from a request.
hda_library_job inspects every .hda/.otl file there in a worker (definitions are read with
hou.hda.definitionsInFile; a file is installed for a closer look only when it has no install script or Python
module) and the parent writes hda_manifest.json next to this module.  sop_graph_job can then place user_hda0/1/2
nodes whose asset is in the manifest and set only Float, Int, Toggle and Menu parameters inside their UI ranges.
An HDA with Python, event scripts, parameter callbacks, command-running HScript, pcwrite or file references
runs only after the MCP user approves it (or the server starts with BOUNDED_MCP_HDA_AUTO_APPROVE=1).
Every file is re-hashed when a job uses it, so an edited HDA must be inspected again.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import io
import json
import os
import re

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

HDA_DIR_ENV = 'BOUNDED_MCP_HDA_DIR'
HDA_AUTO_APPROVE_ENV = 'BOUNDED_MCP_HDA_AUTO_APPROVE'
HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, 'hda_manifest.json')
EXTENSIONS = ('.hda', '.otl')
MAX_FILES = 16
MAX_BYTES = 64 * 1024 * 1024
MAX_PARMS = 256
MAX_REPORT_BYTES = 4 * 1024 * 1024
ASSET = re.compile(r'^[A-Za-z_][A-Za-z0-9_.:]{0,95}\Z')
PARM = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
KINDS = {'user_hda0': 0, 'user_hda1': 1, 'user_hda2': 2}
PARM_TYPES = ('Float', 'Int', 'Toggle', 'Menu')
SCRIPT_SECTIONS = ('PythonModule', 'OnCreated', 'OnLoaded', 'OnInstalled', 'OnUninstalled', 'OnUpdated', 'OnDeleted',
                   'OnNameChanged', 'OnInputChanged', 'PreFirstCreate', 'PostLastDelete', 'SyncNodeVersion',
                   'PythonCook', 'OnPreRender', 'OnPostRender')


# ---- files (parent and worker) --------------------------------------------------------------------------

def library_dir(environ=None):
    folder = (os.environ if environ is None else environ).get(HDA_DIR_ENV, '')
    if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError('No HDA library is configured; the user can start the server with ' + HDA_DIR_ENV +
                         ' set to a folder of .hda files')
    return folder


def library_files(folder):
    """[(file name, absolute path)] of the regular .hda/.otl files directly inside folder."""
    found = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if name.lower().endswith(EXTENSIONS) and os.path.isfile(path) and not os.path.islink(path):
            found.append((name, path))
    if not found:
        raise ValueError('The HDA library folder has no .hda or .otl files')
    if len(found) > MAX_FILES:
        raise ValueError('At most %d HDA files are inspected' % MAX_FILES)
    return found


def file_sha256(path, copy_to=None):
    digest = hashlib.sha256()
    size = 0
    target = open(copy_to, 'wb') if copy_to else None
    try:
        with open(path, 'rb') as source:
            while True:
                block = source.read(1 << 20)
                if not block:
                    break
                size += len(block)
                if size > MAX_BYTES:
                    raise ValueError('HDA file exceeds the size limit: ' + os.path.basename(path))
                digest.update(block)
                if target:
                    target.write(block)
    finally:
        if target:
            target.close()
    return digest.hexdigest()


def load_manifest(path=MANIFEST):
    if not os.path.isfile(path):
        raise ValueError('Run hda_library_job first: no HDA library has been inspected')
    with io.open(path, encoding='utf-8') as handle:
        return json.load(handle)


def manifest_assets(manifest):
    assets = {}
    for entry in manifest['files']:
        for definition in entry['definitions']:
            if definition.get('usable'):
                assets[definition['asset']] = dict(definition, file=entry['file'], sha256=entry['sha256'])
    return assets


# ---- request validation (parent and worker) ----------------------------------------------------------

def check_hda_params(value):
    """Shape check of a user_hda node's parms object; values are checked against the manifest later."""
    if not isinstance(value, dict) or len(value) > MAX_PARMS:
        raise ValueError('user_hda parms is an object of at most %d parameters' % MAX_PARMS)
    result = {}
    for name, item in value.items():
        if not isinstance(name, STRING) or not PARM.match(name):
            raise ValueError('user_hda parm names are Houdini parm names')
        if type(item) is list:
            if not 1 <= len(item) <= 4 or any(type(v) not in (int, float) for v in item):
                raise ValueError('user_hda vector values are 1-4 numbers')
            result[str(name)] = list(item)
        elif type(item) in (int, float):
            result[str(name)] = item
        elif isinstance(item, STRING) and len(item) <= 64:
            result[str(name)] = str(item)
        else:
            raise ValueError('user_hda parm values are numbers, number lists or menu tokens')
    return result


def _parm_value(name, spec, value):
    kind = spec['type']
    if kind == 'Menu':
        if not isinstance(value, STRING) or value not in spec['menu']:
            raise ValueError('user_hda menu %s takes one of %s' % (name, ', '.join(spec['menu'])))
        return 'menu', str(value)
    if kind == 'Toggle':
        if type(value) is not int or value not in (0, 1):
            raise ValueError('user_hda toggle %s takes 0 or 1' % name)
        return 'scalar', value
    values = value if type(value) is list else [value]
    if len(values) != spec['n'] or any(type(v) not in (int, float) for v in values):
        raise ValueError('user_hda parm %s takes %d numbers' % (name, spec['n']))
    if kind == 'Int' and any(type(v) is not int for v in values):
        raise ValueError('user_hda parm %s takes integers' % name)
    for v in values:
        if not spec['min'] <= v <= spec['max']:
            raise ValueError('user_hda parm %s must stay within %r..%r' % (name, spec['min'], spec['max']))
    values = [int(v) if kind == 'Int' else float(v) for v in values]
    return ('tuple', values) if spec['n'] > 1 else ('scalar', values[0])


def hda_controls(item):
    """sop_controls-style settings of a validated user_hda node."""
    return [(name, mode, value) for name, (mode, value) in sorted(item['params']['resolved'].items())]


def validate_hda_nodes(result, incoming, manifest=None):
    """Check user_hda nodes against the manifest; adds params['resolved'] and returns the HDAs used."""
    nodes = [n for n in result['nodes'] if n['type'] in KINDS]
    if not nodes:
        return []
    assets = manifest_assets(manifest if manifest is not None else load_manifest())
    used = []
    for node in nodes:
        params = node['params']
        asset = assets.get(params['asset'])
        if asset is None:
            raise ValueError('Unknown or unusable HDA asset (run hda_library_job to see the list): ' + params['asset'])
        connected = len(incoming[node['id']])
        if not asset['inputs'][0] <= connected <= asset['inputs'][1]:
            raise ValueError('HDA %s takes %d-%d inputs' % (params['asset'], asset['inputs'][0], asset['inputs'][1]))
        resolved = {}
        for name, value in params['parms'].items():
            spec = asset['parms'].get(name)
            if spec is None:
                raise ValueError('HDA %s has no settable parm %s' % (params['asset'], name))
            resolved[name] = list(_parm_value(name, spec, value))
        params['resolved'] = resolved
        if params['asset'] not in [u['asset'] for u in used]:
            used.append({'asset': str(params['asset']), 'file': asset['file'], 'sha256': asset['sha256'],
                         'needs_approval': asset['needs_approval'], 'reasons': list(asset['reasons'])})
    return used


def approval_message(used):
    parts = ['The AI asks to use HDAs from your library that contain code or file access in a new isolated',
             'Houdini 17.5 job. Approve only if you trust these HDA files; their scripts can run when they are',
             'installed, created or cooked.', '']
    for item in used:
        if item['needs_approval']:
            parts.append('%s (%s, SHA-256 %s): %s' % (item['asset'], item['file'], item['sha256'], ', '.join(item['reasons'])))
    return '\n'.join(parts)


# ---- worker: inspection ---------------------------------------------------------------------------------

def _template_spec(template):
    kind = template.type().name()
    items = list(template.menuItems()) if hasattr(template, 'menuItems') else []
    if kind == 'Menu' or (kind == 'Int' and items):
        if not items or any(not isinstance(i, STRING) or not i or len(i) > 64 for i in items):
            return None
        return {'type': 'Menu', 'n': 1, 'menu': [str(i) for i in items]}
    if kind == 'Toggle':
        return {'type': 'Toggle', 'n': 1}
    if kind in ('Float', 'Int') and 1 <= template.numComponents() <= 4:
        lo, hi = template.minValue(), template.maxValue()
        if kind == 'Int':
            lo, hi = int(lo), int(hi)
        if lo >= hi:
            return None
        return {'type': str(kind), 'n': template.numComponents(), 'min': lo, 'max': hi,
                'default': list(template.defaultValue())}
    return None


def _walk_templates(group):
    stack = list(group.entries())
    while stack:
        template = stack.pop(0)
        if template.type().name() == 'Folder':
            stack = list(template.parmTemplates()) + stack
        else:
            yield template


def _forbidden(text):
    from node_ops import FORBIDDEN_FUNCTIONS
    words = re.findall(r'[A-Za-z_][A-Za-z0-9_]*\s*\(', text)
    return sorted(set(w.rstrip('( ').lower() for w in words) & set(FORBIDDEN_FUNCTIONS))


def _scan_parm(hou, parm, reasons):
    expression, language = None, None
    if parm.keyframes():  # parm.expression() raises hou.OperationFailed on unanimated parms
        expression, language = parm.expression(), parm.expressionLanguage()
    if expression is not None:
        if language == hou.exprLanguage.Python:
            reasons.add('python_expression')
        elif _forbidden(expression):
            reasons.add('command_functions:' + ','.join(_forbidden(expression)))
    template = parm.parmTemplate()
    if template.type().name() != 'String':
        return
    # unexpandedString() raises on keyed string parms; their expression is the text to check.
    raw = expression if expression is not None else parm.unexpandedString()
    if '`' in raw and _forbidden(raw):
        reasons.add('command_functions:' + ','.join(_forbidden(raw)))
    if 'pcwrite' in raw:
        reasons.add('vex_pcwrite')
    if template.stringType() == hou.stringParmType.FileReference and raw.strip():
        reasons.add('file_reference:' + parm.node().type().name() + '/' + parm.name())


def _scan_contents(hou, type_name, reasons):
    """Create one instance without init scripts and look at every node inside it (nothing is cooked)."""
    holder = hou.node('/obj').createNode('geo', 'hda_probe', run_init_scripts=False)
    try:
        try:
            instance = holder.createNode(type_name, 'probe', run_init_scripts=False)
        except hou.Error:  # e.g. an inner node type that is not installed; hou errors are not Exceptions in 17.5
            reasons.add('contents_not_scanned')
            return
        for node in [instance] + list(instance.allSubChildren()):
            if node != instance and 'python' in node.type().name().lower():
                reasons.add('python_node')
            inner = node.type().definition()
            if inner is not None and node != instance and any(s in inner.sections() for s in SCRIPT_SECTIONS):
                reasons.add('nested_hda_scripts')
            if node != instance:
                for parm in node.parms():
                    _scan_parm(hou, parm, reasons)
    finally:
        holder.destroy()


def _record(definition):
    return {'asset': str(definition.nodeTypeName()), 'label': str(definition.description())[:80],
            'category': str(definition.nodeTypeCategory().name()),
            'inputs': [definition.minNumInputs(), definition.maxNumInputs()], 'parms': {}, 'usable': False}


def inspect_definition(hou, definition, installed):
    record = _record(definition)
    if record['category'] != 'Sop':
        record['note'] = 'Only SOP HDAs can be used in sop_graph_job'
        record['needs_approval'], record['reasons'] = True, []
        return record
    sections = definition.sections()
    reasons = set('script:' + s for s in SCRIPT_SECTIONS if s in sections)
    for template in _walk_templates(definition.parmTemplateGroup()):
        if template.scriptCallback().strip():
            reasons.add('parm_callbacks')
        if hasattr(template, 'itemGeneratorScript') and template.itemGeneratorScript().strip():
            reasons.add('menu_scripts')
        spec = _template_spec(template)
        if spec is not None and PARM.match(template.name()) and len(record['parms']) < MAX_PARMS:
            record['parms'][str(template.name())] = spec
    if installed:
        _scan_contents(hou, definition.nodeTypeName(), reasons)
    else:
        reasons.add('contents_not_scanned')
    record['reasons'] = sorted(reasons)
    record['needs_approval'] = bool(reasons)
    record['usable'] = ASSET.match(record['asset']) is not None and record['inputs'][0] <= 2
    if not record['usable']:
        record['note'] = 'Only SOP HDAs needing at most 2 inputs and with a plain type name can be used'
    return record


def inspect_library(hou, cwd, out):
    folder = library_dir()
    copies = os.path.join(cwd, 'hda')
    os.mkdir(copies)
    files, seen = [], set()
    for index, (name, path) in enumerate(library_files(folder)):
        copy = os.path.join(copies, '%02d%s' % (index, os.path.splitext(name)[1].lower()))
        digest = file_sha256(path, copy)
        definitions = list(hou.hda.definitionsInFile(copy))
        installable = all('OnInstalled' not in d.sections() and 'PythonModule' not in d.sections() for d in definitions)
        if installable:
            hou.hda.installFile(copy, change_oplibraries_file=False)
        records = []
        for definition in definitions:
            record = inspect_definition(hou, definition, installable)
            if record['asset'] in seen:
                record['usable'], record['note'] = False, 'The same asset name is in an earlier file'
            seen.add(record['asset'])
            records.append(record)
        if installable:
            hou.hda.uninstallFile(copy, change_oplibraries_file=False)
        files.append({'file': name, 'sha256': digest, 'definitions': records})
    report = {'version': 1, 'files': files}
    text = json.dumps(report, sort_keys=True)
    with io.open(os.path.join(out, 'hda_library.json'), 'w', encoding='utf-8') as handle:
        handle.write(text.decode('utf-8') if isinstance(text, bytes) else text)
    return report


def check_library_unchanged(graph):
    """Parent, before a worker starts: every HDA file the job uses still has its inspected hash."""
    used = graph.get('user_hdas') or []
    if not used:
        return
    files = dict(library_files(library_dir()))
    for item in used:
        if item['file'] not in files or file_sha256(files[item['file']]) != item['sha256']:
            raise ValueError('HDA file changed or missing since it was inspected; run hda_library_job again: ' + item['file'])


def approve_hdas(graph, auto, can_elicit, ask):
    """Approval record for HDAs that contain code or file access, or raise VexNotApproved."""
    from vex_approval import VexNotApproved
    risky = [u for u in graph.get('user_hdas') or [] if u['needs_approval']]
    if not risky:
        return None
    digests = sorted(u['sha256'] for u in risky)
    if auto:
        return {'mode': 'auto_approved_by_server_setting', 'hda_sha256': digests}
    if not can_elicit or ask is None:
        raise VexNotApproved('This MCP client cannot show an approval prompt, so HDAs with code or file access were '
                             'not used. The user can allow them by starting the server with ' + HDA_AUTO_APPROVE_ENV + '=1.')
    schema = {'type': 'object', 'required': ['approve'],
              'properties': {'approve': {'type': 'boolean', 'title': 'Use these HDAs',
                                         'description': 'Check only if you trust the HDA files listed above.'}}}
    reply = ask('elicitation/create', {'message': approval_message(risky), 'requestedSchema': schema})
    result = reply.get('result') if isinstance(reply, dict) else None
    content = result.get('content') if isinstance(result, dict) else None
    if isinstance(result, dict) and result.get('action') == 'accept' and isinstance(content, dict) and content.get('approve') is True:
        return {'mode': 'approved_by_user', 'hda_sha256': digests}
    if reply is None:
        raise VexNotApproved('No approval arrived in time, so the HDAs were not used.')
    raise VexNotApproved('The user did not approve the HDAs, so nothing was cooked.')


def hda_auto_approve_setting(environ=None):
    return (os.environ if environ is None else environ).get(HDA_AUTO_APPROVE_ENV) == '1'


# ---- worker: installing the HDAs a job uses ----------------------------------------------------------------

def install_user_hdas(hou, graph, cwd):
    used = graph.get('user_hdas') or []
    if not used:
        return None
    files = dict(library_files(library_dir()))
    copies = os.path.join(cwd, 'user_hda')
    os.mkdir(copies)
    installed = set()
    for index, item in enumerate(used):
        if item['file'] in installed:
            continue
        if item['file'] not in files:
            raise ValueError('HDA file is no longer in the library: ' + item['file'])
        copy = os.path.join(copies, '%02d%s' % (index, os.path.splitext(item['file'])[1].lower()))
        if file_sha256(files[item['file']], copy) != item['sha256']:
            raise ValueError('HDA file changed since it was inspected; run hda_library_job again: ' + item['file'])
        hou.hda.installFile(copy, change_oplibraries_file=False)
        installed.add(item['file'])
    return [{'asset': u['asset'], 'file': u['file'], 'sha256': u['sha256']} for u in used]


def check_hda_budgets(graph, nodes):
    for item in graph['nodes']:
        if item['type'] in KINDS:
            node = nodes[item['id']]
            node.cook(force=True)
            points = len(node.geometry().points())
            if points > item['params']['max_points']:
                raise ValueError('HDA node %s made %d points, more than its max_points %d'
                                 % (item['id'], points, item['params']['max_points']))


# ---- parent: verify the worker's report and write the manifest -------------------------------------------

def _check_record(record):
    if not isinstance(record, dict) or not isinstance(record.get('asset'), STRING) or len(record['asset']) > 200:
        raise ValueError('Malformed HDA inspection record')
    if record.get('usable'):
        if not ASSET.match(record['asset']) or record.get('category') != 'Sop':
            raise ValueError('Malformed usable HDA record')
        lo, hi = record['inputs']
        if type(lo) is not int or type(hi) is not int or not 0 <= lo <= hi:
            raise ValueError('Malformed HDA inputs')
        for name, spec in record['parms'].items():
            if not PARM.match(name) or spec.get('type') not in PARM_TYPES or spec.get('n') not in (1, 2, 3, 4):
                raise ValueError('Malformed HDA parm record')
            if spec['type'] in ('Float', 'Int') and not spec['min'] < spec['max']:
                raise ValueError('Malformed HDA parm range')
        if type(record.get('needs_approval')) is not bool or type(record.get('reasons')) is not list:
            raise ValueError('Malformed HDA approval record')


def finish_inspection(run):
    path = os.path.join(str(run), 'artifacts', 'hda_library.json')
    if os.path.getsize(path) > MAX_REPORT_BYTES:
        raise ValueError('HDA inspection report too large')
    with io.open(path, encoding='utf-8') as handle:
        report = json.load(handle)
    current = dict((name, file_sha256(p)) for name, p in library_files(library_dir()))
    if report.get('version') != 1 or sorted(f['file'] for f in report['files']) != sorted(current):
        raise ValueError('HDA library changed during inspection')
    for entry in report['files']:
        if entry['sha256'] != current[entry['file']]:
            raise ValueError('HDA file changed during inspection: ' + entry['file'])
        for record in entry['definitions']:
            _check_record(record)
    temp = MANIFEST + '.tmp'
    with io.open(temp, 'w', encoding='utf-8') as handle:
        handle.write(json.dumps(report, sort_keys=True, indent=1))
    os.replace(temp, MANIFEST)
    return {'hda_library': report['files'],
            'note': 'Use an asset with usable=true as a user_hda0/1/2 node (by connected input count) in sop_graph_job; '
                    'only the listed parms can be set, inside min..max, and max_points is the declared point budget. '
                    'needs_approval HDAs run only after the user approves them.'}
