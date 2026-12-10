"""Attribute VOP (geometry VOP) networks built from fixed VOP nodes, without code.

params.vop = {'nodes': [{'id', 'type', 'params'}], 'connections': [{'src', 'output', 'dst', 'input'}]}

Node types and their connector and parm names come from vop_catalog_parms_175.json, read from Houdini 17.5.460.
'globals' (Geometry VOP Global Parameters) and 'output' (Geometry VOP Output) are fixed.  Parms take literal
numbers, 0/1 toggles or menu tokens; the signature follows the connections and free string parms (files, shader
paths) are never set.  Bind reads (or, with exportparm, writes) a plain attribute name.  Python 2.7 and 3.
"""
import json
import os
import re

TEXT = (str, type(u''))
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
ATTRIB = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,31}\Z')
FIXED = {'globals': 'geometryvopglobal::2.0', 'output': 'geometryvopoutput'}
DYNAMIC = ('add', 'subtract', 'multiply', 'divide', 'min', 'max')
NUMERIC = ('float', 'int', 'toggle', 'angle', 'float2', 'float3', 'vector', 'normal', 'point', 'direction', 'float4', 'color')
MAX_NODES, MAX_LINKS = 24, 64
TOKENS_LIMITED = {('constant', 'consttype'): NUMERIC, ('bind', 'parmtype'): NUMERIC}
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vop_catalog_parms_175.json')) as _handle:
    TYPES = json.load(_handle)['types']
KINDS = sorted(k for k in TYPES if k not in FIXED.values())


def _parm_rule(kind, name):
    entry = TYPES[kind]['parms'].get(name)
    if entry is None or name == 'signature':
        return None
    if entry['type'] == 'String' and not entry.get('menu') and not (kind == 'bind' and name == 'parmname'):
        return None
    return entry


def _value(kind, name, value):
    entry = _parm_rule(kind, name)
    if entry is None:
        raise ValueError('VOP %s has no settable parm %s' % (kind, name))
    typ, size = entry['type'], entry['n']
    if kind == 'bind' and name == 'parmname':
        if not isinstance(value, TEXT) or not ATTRIB.match(value):
            raise ValueError('bind parmname is a plain attribute name')
        return str(value)
    if entry.get('menu'):
        allowed = TOKENS_LIMITED.get((kind, name), entry['menu'])
        if not isinstance(value, TEXT) or value not in allowed:
            raise ValueError('VOP %s/%s takes one of %s' % (kind, name, ', '.join(allowed)))
        return str(value)
    if typ == 'Toggle':
        if value not in (0, 1) or type(value) is not int:
            raise ValueError('VOP toggles take 0 or 1')
        return value
    if typ not in ('Float', 'Int') or size > 4:
        raise ValueError('VOP %s/%s cannot be set' % (kind, name))
    items = value if size > 1 else [value]
    if type(items) is not list or len(items) != size:
        raise ValueError('VOP %s/%s takes %d numbers' % (kind, name, size))
    for item in items:
        if type(item) not in ((int,) if typ == 'Int' else (int, float)) or not -1e6 <= item <= 1e6:
            raise ValueError('VOP %s/%s takes numbers within 1e6' % (kind, name))
    items = [float(i) if typ == 'Float' else i for i in items]
    return items if size > 1 else items[0]


def _inputs(kind):
    return ['input%d' % i for i in range(1, 5)] if kind in DYNAMIC else TYPES[kind]['inputs']


def _outputs(node_id, kind, result, order):
    # A Bind VOP's output is named after its parm name.
    if kind == 'bind':
        name = result[order[node_id]]['params'].get('parmname')
        return [name, 'bound_' + name] if name else []
    return TYPES[kind]['outputs']


def check_vop(value):
    if not isinstance(value, dict) or set(value) != {'nodes', 'connections'}:
        raise ValueError('vop takes nodes and connections')
    nodes, links = value['nodes'], value['connections']
    if type(nodes) is not list or not 0 <= len(nodes) <= MAX_NODES or type(links) is not list or not 0 < len(links) <= MAX_LINKS:
        raise ValueError('vop has at most %d nodes and 1-%d connections' % (MAX_NODES, MAX_LINKS))
    order, kinds, result = {'globals': -1}, {'globals': FIXED['globals'], 'output': FIXED['output']}, []
    for item in nodes:
        if not isinstance(item, dict) or set(item) != {'id', 'type', 'params'} or not isinstance(item['id'], TEXT) \
                or not IDENT.match(item['id']) or item['id'] in order or item['id'] == 'output' \
                or item['type'] not in KINDS or not isinstance(item['params'], dict):
            raise ValueError('vop nodes take a new lowercase id, one of the listed types and params')
        params = dict((str(k), _value(item['type'], k, v)) for k, v in sorted(item['params'].items()))
        order[item['id']] = len(result)
        kinds[item['id']] = item['type']
        result.append({'id': str(item['id']), 'type': str(item['type']), 'params': params})
    order['output'] = len(result)
    seen, used, edges = set(), set(), []
    for link in links:
        if not isinstance(link, dict) or set(link) != {'src', 'output', 'dst', 'input'}:
            raise ValueError('vop connections take src, output, dst and input')
        src, dst, out, inp = link['src'], link['dst'], link['output'], link['input']
        if src not in order or dst not in order or src == 'output' or dst == 'globals' or order[src] >= order[dst]:
            raise ValueError('vop connections run forward from globals or an earlier node to a later node or output')
        if out not in _outputs(src, kinds[src], result, order) or inp not in _inputs(kinds[dst]) or (dst, inp) in seen:
            raise ValueError('vop connection names an unknown or already used connector: %s.%s -> %s.%s' % (src, out, dst, inp))
        seen.add((dst, inp))
        used.add(src)
        edges.append({'src': str(src), 'output': str(out), 'dst': str(dst), 'input': str(inp)})
    for kind_id, kind in kinds.items():
        if kind in DYNAMIC:
            count = len([1 for d, _ in seen if d == kind_id])
            if sorted(i for d, i in seen if d == kind_id) != ['input%d' % i for i in range(1, count + 1)]:
                raise ValueError('%s inputs are connected in order from input1' % kind_id)
    if not any(e['dst'] == 'output' for e in edges) or any(n['id'] not in used for n in result):
        raise ValueError('Every vop node must feed a later node and the output must be connected')
    return {'nodes': result, 'connections': edges}


def _set(node, name, value):
    parm = node.parmTuple(name)
    for channel in parm:
        channel.deleteAllKeyframes()
    entry = TYPES[node.type().name()]['parms'][name]
    if entry['type'] == 'Menu':
        value = parm.parmTemplate().menuItems().index(value)
    parm.set(value if isinstance(value, list) else [value])


def build_vop(vop_node, spec):
    """Worker: fill an Attribute VOP created with run_init_scripts=False."""
    made = {}
    for name, kind in sorted(FIXED.items()):
        made[name] = vop_node.createNode(kind, name, run_init_scripts=False)
    for item in spec['nodes']:
        made[item['id']] = vop_node.createNode(item['type'], item['id'], run_init_scripts=False)
        for name, value in sorted(item['params'].items()):
            _set(made[item['id']], name, value)
    for edge in sorted(spec['connections'], key=lambda e: (e['dst'], e['input'])):
        src, dst = made[edge['src']], made[edge['dst']]
        index = int(edge['input'][5:]) - 1 if dst.type().name() in DYNAMIC else list(dst.inputNames()).index(edge['input'])
        dst.setInput(index, src, list(src.outputNames()).index(edge['output']))
    return made


def check_vop_cook(node_id, node):
    geo = node.geometry()
    errors = node.errors()
    if geo is None or errors:
        raise ValueError('Attribute VOP %s failed to compile or cook: %s' % (node_id, ' | '.join(' '.join(e.split()) for e in errors)[:800]))


def observe_vop(vop_node, spec):
    """After reopening: the inner network holds exactly the requested nodes, parms and connections."""
    expected = dict(FIXED, **dict((n['id'], n['type']) for n in spec['nodes']))
    actual = dict((c.name(), c.type().name()) for c in vop_node.children())
    if actual != expected:
        raise ValueError('Attribute VOP nodes differ from the request: ' + vop_node.name())
    for item in spec['nodes']:
        node = vop_node.node(item['id'])
        for name, value in item['params'].items():
            parm = node.parmTuple(name)
            if any(channel.keyframes() for channel in parm):
                raise ValueError('VOP parm has keys: %s/%s' % (item['id'], name))
            if TYPES[item['type']]['parms'][name]['type'] == 'Menu':
                got = parm.parmTemplate().menuItems()[parm[0].evalAsInt()]
            elif isinstance(value, TEXT):
                got = parm[0].unexpandedString()
            else:
                got = list(parm.eval()) if isinstance(value, list) else parm.eval()[0]
            same = got == value if isinstance(value, TEXT) else \
                all(abs(a - b) < 1e-6 for a, b in zip(got if isinstance(got, list) else [got], value if isinstance(value, list) else [value]))
            if not same:
                raise ValueError('VOP parm changed: %s/%s' % (item['id'], name))
    links = set()
    for child in vop_node.children():
        for connection in child.inputConnections():
            # In 17.5 a VOP connection's inputName() is the upstream output and outputName() the downstream input.
            links.add((connection.inputNode().name(), connection.inputName(), child.name(), connection.outputName()))
    wanted = set((e['src'], e['output'], e['dst'], e['input']) for e in spec['connections'])
    if links != wanted:
        raise ValueError('Attribute VOP connections differ from the request: %s extra %s missing %s'
                         % (vop_node.name(), sorted(links - wanted)[:4], sorted(wanted - links)[:4]))


def vop_schema():
    return {'type': 'object', 'additionalProperties': False, 'required': ['nodes', 'connections'],
            'description': 'Attribute VOP network without code. nodes: up to %d of %s, params by Houdini 17.5 parm name '
                           '(numbers, 0/1 toggles or menu tokens; bind parmname is an attribute name). connections: '
                           '{src (globals or an earlier node id), output (its output name, e.g. P, Cd, N, ptnum), dst (a later '
                           'node id or output), input (e.g. P, Cd, N, v, force on output; input1-input4 in order on %s)}.'
                           % (MAX_NODES, ', '.join(KINDS), '/'.join(DYNAMIC)),
            'properties': {'nodes': {'type': 'array', 'maxItems': MAX_NODES, 'items': {
                'type': 'object', 'additionalProperties': False, 'required': ['id', 'type', 'params'],
                'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}, 'type': {'type': 'string', 'enum': KINDS},
                               'params': {'type': 'object'}}}},
                'connections': {'type': 'array', 'minItems': 1, 'maxItems': MAX_LINKS, 'items': {
                    'type': 'object', 'additionalProperties': False, 'required': ['src', 'output', 'dst', 'input'],
                    'properties': {k: {'type': 'string'} for k in ('src', 'output', 'dst', 'input')}}}}}
