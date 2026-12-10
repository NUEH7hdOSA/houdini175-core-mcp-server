"""Optional node_ops block of sop_graph_job: the parameter and node actions of Houdini's right-click menus.

- spare_parms: add a float/int/toggle spare parameter (a channel) with a literal value and range.
- references: paste a channel relative reference -- the target gets ch("../<source>/<parm>").
- expressions: an HScript expression on a parm.  The MCP user approves every expression before any worker
  starts (or starts the server with BOUNDED_MCP_HSCRIPT_AUTO_APPROVE=1); functions that run commands, Python,
  other expressions or look up files are refused outright, and so are backticks.
- keys: Set Keyframe -- key the parm's current value at a frame.
- bypass / lock: the node's bypass flag / hard lock (the cooked geometry is stored in the HIP).

A target is a numeric component of a control the job sets on that node, or a spare parm of that node.
Whatever drives it, the target must evaluate to its requested literal (the spare's value) when the job runs
and after the HIP is reopened, so every range and the projected point budget still hold; in the saved HIP the
user can then change the driving channel and everything linked to it follows.

Validation is Python 2.7 and 3 and imports no Houdini module; *_houdini helpers run inside hython.
"""
import hashlib
import re

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

PARM = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,31}\Z')
SPARE = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
MAX_SPARES = 32
MAX_EXPRESSIONS = 64
MAX_KEYS = 64
MAX_EXPRESSION_CHARS = 300
MAX_FRAME = 240
TOLERANCE = 1e-5
# HScript expression functions that run commands or Python, evaluate other text as an expression, or search files.
FORBIDDEN_FUNCTIONS = ('system', 'systemes', 'systemraw', 'run', 'runb', 'rune', 'execute', 'executeb', 'executee',
                       'pythonexprf', 'pythonexprs', 'eval', 'evals', 'findfile', 'findfiles')
_EXPRESSION_CHARS = re.compile(r'^[\x20-\x7e]*\Z')
_WORD = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
# Houdini names tuple components <tuple name> + one of these suffixes.
COMPONENTS = ('x', 'y', 'z', 'w', 'r', 'g', 'b', 'a', 'u', 'v', '1', '2', '3', '4')
SPARE_TYPES = {'float': ('float', -1e6, 1e6), 'int': ('int', -1000000, 1000000), 'toggle': ('int', 0, 1)}


def check_expression(text):
    if not isinstance(text, STRING) or not 1 <= len(text) <= MAX_EXPRESSION_CHARS or not _EXPRESSION_CHARS.match(text):
        raise ValueError('An expression is 1-%d characters of plain ASCII' % MAX_EXPRESSION_CHARS)
    if '`' in text:
        raise ValueError('Expressions may not contain backticks')
    for word in _WORD.findall(re.sub(r'"[^"]*"|\'[^\']*\'', ' ', text)):
        if word.lower() in FORBIDDEN_FUNCTIONS:
            raise ValueError('HScript function not allowed in expressions: ' + word)
    return str(text)


def reference_expression(node, source, source_parm):
    return 'ch("%s")' % (source_parm if source == node else '../%s/%s' % (source, source_parm))


def _number(value, lo, hi, integer):
    from schema import number
    return number(value, 'int' if integer else 'float', lo, hi)


def _owner_control(item, parm):
    from sop_controls import settings
    for name, mode, _ in settings(item):
        if (mode == 'scalar' and parm == name) or (mode == 'tuple' and parm.startswith(name) and parm[len(name):] in COMPONENTS):
            return name
    return None


def _target(entry, keys, nodes, spares):
    if not isinstance(entry, dict) or set(entry) != set(keys):
        raise ValueError('node_ops entries take ' + ', '.join(sorted(keys)))
    node, parm = entry.get('node'), entry.get('parm')
    if node not in nodes or not isinstance(parm, STRING) or not PARM.match(parm):
        raise ValueError('node_ops target must be a job node and a parm name')
    if (node, parm) not in spares and _owner_control(nodes[node], parm) is None:
        raise ValueError('node_ops can only target a numeric control the job sets, or a spare parm: %s/%s' % (node, parm))
    return str(node), str(parm)


def _spares(raw, nodes):
    if type(raw) is not list or len(raw) > MAX_SPARES:
        raise ValueError('spare_parms is a list of at most %d entries' % MAX_SPARES)
    result = []
    seen = set()
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) - {'node', 'name', 'type', 'value', 'min', 'max'} \
                or not {'node', 'name', 'type'} <= set(entry):
            raise ValueError('spare_parms entries take node, name, type, value, min and max')
        node, name, kind = entry['node'], entry['name'], entry['type']
        if node not in nodes or not isinstance(name, STRING) or not SPARE.match(name) or kind not in SPARE_TYPES:
            raise ValueError('A spare parm needs a job node, a lowercase name and type float, int or toggle')
        if (node, name) in seen or _owner_control(nodes[node], name) is not None:
            raise ValueError('Spare parm name already used on ' + node + ': ' + name)
        seen.add((node, name))
        typ, lo, hi = SPARE_TYPES[kind]
        integer = typ == 'int'
        low = _number(entry.get('min', 0 if kind == 'toggle' else 0.), lo, hi, integer) if kind != 'toggle' else 0
        high = _number(entry.get('max', 1 if kind == 'toggle' else 10.), lo, hi, integer) if kind != 'toggle' else 1
        if low >= high:
            raise ValueError('Spare parm min must be below max')
        value = _number(entry.get('value', low), low, high, integer)
        result.append({'node': str(node), 'name': str(name), 'type': str(kind), 'value': value, 'min': low, 'max': high})
    return result


def validate_node_ops(value, graph, kind_of):
    """graph is validate_graph's result; kind_of(kind, side) gives the geometry class."""
    if not isinstance(value, dict) or set(value) - {'spare_parms', 'references', 'expressions', 'keys', 'bypass', 'lock'}:
        raise ValueError('node_ops takes spare_parms, references, expressions, keys, bypass and lock')
    nodes = dict((n['id'], n) for n in graph['nodes'])
    spares = _spares(value.get('spare_parms', []), nodes)
    spare_ids = set((s['node'], s['name']) for s in spares)
    driven = {}
    refs, exprs = value.get('references', []), value.get('expressions', [])
    if type(refs) is not list or type(exprs) is not list or len(refs) + len(exprs) > MAX_EXPRESSIONS:
        raise ValueError('At most %d references and expressions together' % MAX_EXPRESSIONS)
    for entry in refs:
        node, parm = _target(entry, ('node', 'parm', 'source', 'source_parm'), nodes, spare_ids)
        source, source_parm = entry['source'], entry['source_parm']
        if source not in nodes or not isinstance(source_parm, STRING) or not PARM.match(source_parm):
            raise ValueError('Reference source must be a job node and a parm name')
        if (node, parm) == (source, source_parm):
            raise ValueError('A parm cannot reference itself')
        if (node, parm) in driven:
            raise ValueError('A parm can hold one reference or expression')
        driven[(node, parm)] = {'node': node, 'parm': parm, 'kind': 'reference', 'source': str(source),
                                'source_parm': str(source_parm), 'expression': reference_expression(node, source, source_parm)}
    for entry in exprs:
        node, parm = _target(entry, ('node', 'parm', 'expression'), nodes, spare_ids)
        if (node, parm) in driven:
            raise ValueError('A parm can hold one reference or expression')
        driven[(node, parm)] = {'node': node, 'parm': parm, 'kind': 'expression', 'expression': check_expression(entry['expression'])}
    raw_keys = value.get('keys', [])
    if type(raw_keys) is not list or len(raw_keys) > MAX_KEYS:
        raise ValueError('keys is a list of at most %d entries' % MAX_KEYS)
    keyed = {}
    for entry in raw_keys:
        node, parm = _target(entry, ('node', 'parm', 'frame'), nodes, spare_ids)
        frame = entry['frame']
        if type(frame) is not int or not 1 <= frame <= MAX_FRAME:
            raise ValueError('Key frames are integers 1-%d' % MAX_FRAME)
        if (node, parm) in driven:
            raise ValueError('A parm with a reference or expression cannot also be keyed')
        frames = keyed.setdefault((node, parm), [])
        if frame in frames:
            raise ValueError('Duplicate key frame')
        frames.append(frame)
    bypass = _ids(value.get('bypass', []), nodes, 'bypass')
    _check_bypass(bypass, graph, nodes, kind_of)
    lock = _ids(value.get('lock', []), nodes, 'lock')
    ops = {'spare_parms': spares, 'driven': [driven[k] for k in sorted(driven)],
           'keys': [{'node': n, 'parm': p, 'frames': sorted(f)} for (n, p), f in sorted(keyed.items())],
           'bypass': bypass, 'lock': lock}
    if not any(ops.values()):
        raise ValueError('node_ops is empty')
    return ops


def _ids(value, ids, label):
    if type(value) is not list or len(value) != len(set(value)) or any(v not in ids for v in value):
        raise ValueError(label + ' must list distinct job node ids')
    return [str(v) for v in value]


def _check_bypass(bypass, graph, nodes, kind_of):
    from sop_catalog import GROUP_MAKERS
    incoming = {}
    for link in graph['connections']:
        incoming.setdefault(link['dst'], {})[link['input']] = link['src']
    for name in bypass:
        kind = nodes[name]['type']
        source = incoming.get(name, {}).get(0)
        if source is None or kind in GROUP_MAKERS + ('uv_autoseam',) \
                or kind_of(kind, 'yields') != kind_of(nodes[source]['type'], 'yields'):
            raise ValueError('Cannot bypass %s: it needs an input of the same geometry kind and must not create groups' % name)
        if graph['node_points'][source] > graph['node_points'][name]:
            raise ValueError('Cannot bypass %s: its input may have more points than the node passes on' % name)


def expressions_to_approve(graph):
    ops = graph.get('node_ops') or {}
    return [d for d in ops.get('driven', []) if d['kind'] == 'expression']


def hscript_digest(graph):
    digest = hashlib.sha256()
    for item in expressions_to_approve(graph):
        for part in (item['node'], item['parm'], item['expression']):
            data = part.encode('utf-8')
            digest.update(str(len(data)).encode('ascii') + b':' + data)
    return digest.hexdigest()


def hscript_approval_message(graph):
    parts = ['The AI asks to put its own HScript expressions on parameters in a new isolated Houdini 17.5 job.',
             'Approve only if you have read them. Functions that run commands or Python, evaluate other text,',
             'or search files are already refused, and each parameter must still give its requested value.', '']
    for item in expressions_to_approve(graph):
        parts.append('%s/%s = %s' % (item['node'], item['parm'], item['expression']))
    parts += ['', 'SHA-256 of the expressions above: ' + hscript_digest(graph)]
    return '\n'.join(parts)


def requested_values(graph):
    """{(node, parm): requested value} for every driven or keyed target (control components and spares)."""
    from sop_controls import settings
    ops = graph['node_ops']
    nodes = dict((n['id'], n) for n in graph['nodes'])
    spares = dict(((s['node'], s['name']), s['value']) for s in ops['spare_parms'])
    result = {}
    for item in ops['driven'] + ops['keys']:
        key = (item['node'], item['parm'])
        result[key] = spares[key] if key in spares else ('control', settings(nodes[key[0]]))
    return result


def channel_rules(graph):
    """{(node, parm): ('expr', text) | ('keys', frames)} for the reopened-HIP comparison of controls."""
    ops = graph.get('node_ops') or {}
    rules = dict(((d['node'], d['parm']), ('expr', d['expression'])) for d in ops.get('driven', []))
    rules.update(((k['node'], k['parm']), ('keys', k['frames'])) for k in ops.get('keys', []))
    return rules


# ---- worker side (hython 17.5, Python 2.7) ------------------------------------------------------------

def _numeric_parm(node, name, label):
    parm = node.parm(name)
    if parm is None:
        raise ValueError('node_ops parm not found: ' + label)
    template = parm.parmTemplate()
    if template.type().name() not in ('Float', 'Int', 'Toggle') or (template.type().name() == 'Int' and template.menuItems()):
        raise ValueError('node_ops target is not a numeric parm: ' + label)
    return parm


def _expected(parm, value, label):
    """A spare's literal, or the requested value of the job control whose parm tuple holds parm."""
    if not (isinstance(value, tuple) and value and value[0] == 'control'):
        return value
    owner = parm.tuple()
    for name, mode, requested in value[1]:
        if name == owner.name() and mode == 'scalar' and len(owner) == 1:
            return requested
        if name == owner.name() and mode == 'tuple':
            return requested[[p.name() for p in owner].index(parm.name())]
    raise ValueError('node_ops target is not a component of a numeric job control: ' + label)


def _check_value(parm, expected, label):
    actual = parm.eval()
    if abs(float(actual) - float(expected)) > TOLERANCE * max(1., abs(float(expected))):
        raise ValueError('%s evaluates to %r, not the requested %r' % (label, actual, expected))


def apply_node_ops(hou, root, graph):
    ops = graph.get('node_ops')
    if not ops:
        return None
    for spare in ops['spare_parms']:
        node = root.node(spare['node'])
        if node.parm(spare['name']) is not None:
            raise ValueError('Spare parm name already used: %s/%s' % (spare['node'], spare['name']))
        if spare['type'] == 'float':
            template = hou.FloatParmTemplate(spare['name'], spare['name'], 1, default_value=(spare['value'],),
                                             min=spare['min'], max=spare['max'])
        elif spare['type'] == 'int':
            template = hou.IntParmTemplate(spare['name'], spare['name'], 1, default_value=(spare['value'],),
                                           min=spare['min'], max=spare['max'])
        else:
            template = hou.ToggleParmTemplate(spare['name'], spare['name'], default_value=bool(spare['value']))
        node.addSpareParmTuple(template)
        node.parm(spare['name']).set(spare['value'])
    wanted = requested_values(graph)
    for item in ops['driven']:
        label = item['node'] + '/' + item['parm']
        parm = _numeric_parm(root.node(item['node']), item['parm'], label)
        _expected(parm, wanted[(item['node'], item['parm'])], label)
        if item['kind'] == 'reference':
            _numeric_parm(root.node(item['source']), item['source_parm'], item['source'] + '/' + item['source_parm'])
        parm.setExpression(item['expression'], hou.exprLanguage.Hscript, True)
    for item in ops['keys']:
        label = item['node'] + '/' + item['parm']
        parm = _numeric_parm(root.node(item['node']), item['parm'], label)
        _expected(parm, wanted[(item['node'], item['parm'])], label)
        value = parm.eval()
        for frame in item['frames']:
            key = hou.Keyframe()
            key.setFrame(frame)
            key.setValue(value)
            parm.setKeyframe(key)
    for name in ops['bypass']:
        root.node(name).bypass(True)
    for name in ops['lock']:
        node = root.node(name)
        node.cook(force=True)  # a hard lock keeps the geometry cooked at this moment
        node.setHardLocked(True)
    return verify_node_ops(hou, root, graph, wanted)


def verify_node_ops(hou, root, graph, wanted=None):
    """Spare parms, expressions, keys and flags as requested, and every target at its requested value."""
    ops = graph.get('node_ops')
    if not ops:
        return None
    wanted = wanted or requested_values(graph)
    for spare in ops['spare_parms']:
        parm = root.node(spare['node']).parm(spare['name'])
        label = spare['node'] + '/' + spare['name']
        if parm is None or not parm.isSpare():
            raise ValueError('Saved spare parm missing: ' + label)
        expected_type = {'float': 'Float', 'int': 'Int', 'toggle': 'Toggle'}[spare['type']]
        if parm.parmTemplate().type().name() != expected_type:
            raise ValueError('Saved spare parm type changed: ' + label)
        if (spare['node'], spare['name']) not in wanted:
            if parm.keyframes() or parm.isLocked():
                raise ValueError('Saved spare parm is animated or locked: ' + label)
            _check_value(parm, spare['value'], label)
    report = []
    for (node, name), value in sorted(wanted.items()):
        parm = root.node(node).parm(name)
        label = node + '/' + name
        if parm is None:
            raise ValueError('Saved node_ops parm missing: ' + label)
        observe_channel(parm, channel_rules(graph).get((node, name)), label)
        expected = _expected(parm, value, label)
        _check_value(parm, expected, label)
        report.append({'node': node, 'parm': name, 'value': parm.eval()})
    for item in graph['nodes']:
        node = root.node(item['id'])
        if node.isBypassed() != (item['id'] in ops['bypass']) or node.isHardLocked() != (item['id'] in ops['lock']):
            raise ValueError('Saved bypass or lock flag differs: ' + item['id'])
    return {'spare_parms': [dict(s) for s in ops['spare_parms']], 'driven': [dict(d) for d in ops['driven']],
            'keys': [dict(k) for k in ops['keys']], 'bypass': list(ops['bypass']), 'lock': list(ops['lock']),
            'targets': report}


def observe_channel(parm, rule, label):
    """Allowed expression or keys on a reopened parm; raises otherwise."""
    if parm.isLocked():
        raise ValueError('Saved SOP control is locked: ' + label)
    keys = parm.keyframes()
    if rule is None:
        if keys:
            raise ValueError('Saved SOP control is locked or animated: ' + label)
        return
    kind, expected = rule
    if kind == 'expr':
        if len(keys) != 1 or keys[0].expression() != expected or keys[0].expressionLanguage().name() != 'Hscript':
            raise ValueError('Saved channel expression changed: ' + label)
    elif sorted(int(round(k.frame())) for k in keys) != list(expected) or len(set(k.value() for k in keys)) != 1:
        raise ValueError('Saved keyframes changed: ' + label)


def node_ops_schema():
    ident = {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}
    parm = {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,31}$',
            'description': 'Houdini parm name: a component of a control the job sets (e.g. tx, sizex, divs) or a spare parm'}
    def obj(required, **props):
        return {'type': 'object', 'additionalProperties': False, 'required': required, 'properties': props}
    return {'type': 'object', 'additionalProperties': False,
            'properties': {
                'spare_parms': {'type': 'array', 'maxItems': MAX_SPARES, 'items': obj(
                    ['node', 'name', 'type'], node=ident, name=ident, type={'type': 'string', 'enum': sorted(SPARE_TYPES)},
                    value={'type': 'number'}, min={'type': 'number'}, max={'type': 'number'})},
                'references': {'type': 'array', 'maxItems': MAX_EXPRESSIONS, 'items': obj(
                    ['node', 'parm', 'source', 'source_parm'], node=ident, parm=parm, source=ident, source_parm=parm)},
                'expressions': {'type': 'array', 'maxItems': MAX_EXPRESSIONS, 'items': obj(
                    ['node', 'parm', 'expression'], node=ident, parm=parm,
                    expression={'type': 'string', 'minLength': 1, 'maxLength': MAX_EXPRESSION_CHARS})},
                'keys': {'type': 'array', 'maxItems': MAX_KEYS, 'items': obj(
                    ['node', 'parm', 'frame'], node=ident, parm=parm, frame={'type': 'integer', 'minimum': 1, 'maximum': MAX_FRAME})},
                'bypass': {'type': 'array', 'items': ident}, 'lock': {'type': 'array', 'items': ident}},
            'description': 'Right-click actions on job SOPs. spare_parms adds channels; references paste ch("../src/parm") '
                           '(relative reference); expressions are HScript the MCP user must approve (system/run/python/'
                           'eval/file functions and backticks refused); keys Set Keyframe at the current value; bypass and '
                           'lock (hard lock) set node flags. Every driven or keyed parm must evaluate to its requested value '
                           '(a control\'s literal param, a spare\'s value) when the job runs; afterwards changing the driving '
                           'channel in the saved HIP moves everything linked to it.'}
