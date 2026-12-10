"""Attribute VOP (geometry) and Material Builder (shader) VOP networks built from fixed VOP nodes, without code.

params.vop = {'nodes': [{'id', 'type', 'params'}], 'connections': [{'src', 'output', 'dst', 'input'}]}

Node types and their connector and parm names come from vop_catalog_parms_175.json, read from Houdini 17.5.460.
'globals' (Geometry VOP Global Parameters) and 'output' (Geometry VOP Output) are fixed.  Parms take literal
numbers, 0/1 toggles or menu tokens; the signature follows the connections and free string parms (files, shader
paths) are never set.  Bind reads a plain attribute name.  In a Material Builder ('shader' context) 'globals' is the
surface Global Variables VOP, 'output' is a fixed Principled Shader VOP whose listed inputs can be driven, and a
Texture VOP may read a PNG of the job textures block through its 'texture' param (a textures output id).
Python 2.7 and 3.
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
_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, 'vop_catalog_parms_175.json')) as _handle:
    TYPES = json.load(_handle)['types']
KINDS = sorted(k for k in TYPES if k not in FIXED.values())
with open(os.path.join(_HERE, 'vop_shader_parms_175.json')) as _handle:
    TYPES.update(json.load(_handle)['types'])
SHADER_TARGETS = ('basecolor', 'ior', 'rough', 'aniso', 'metallic', 'reflect', 'reflecttint', 'coat', 'coatrough',
                  'transparency', 'transcolor', 'sheen', 'sheentint', 'emitcolor', 'emitint', 'opac', 'opaccolor')
# role -> (node name, type, allowed output-node inputs or None for all)
CONTEXTS = {'geometry': {'globals': ('globals', FIXED['globals']), 'output': ('output', FIXED['output']),
                         'kinds': KINDS, 'targets': None},
            'shader': {'globals': ('surface_globals', 'global'), 'output': ('principled', 'principledshader::2.0'),
                       'kinds': KINDS + ['texture'], 'targets': SHADER_TARGETS}}
# Request type -> versioned Houdini 17.5 operator name, where they differ.
VOP_OPS = {'texture': 'texture::2.0'}
RESERVED = ('globals', 'output', 'surface_globals', 'displacement_globals', 'surface_output', 'displacement_output',
            'output_collect', 'principled')


def _parm_rule(kind, name):
    entry = TYPES[kind]['parms'].get(name)
    if entry is None or name == 'signature':
        return None
    if entry['type'] == 'String' and not entry.get('menu') and not (kind == 'bind' and name == 'parmname'):
        return None
    return entry


def _value(kind, name, value, texture_ids=()):
    if kind == 'texture' and name == 'texture':
        if not isinstance(value, TEXT) or value not in texture_ids:
            raise ValueError('texture VOP texture names an output of the job textures block')
        return str(value)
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


def check_vop(value, context='geometry', texture_ids=()):
    roles = CONTEXTS[context]
    if not isinstance(value, dict) or set(value) != {'nodes', 'connections'}:
        raise ValueError('vop takes nodes and connections')
    nodes, links = value['nodes'], value['connections']
    if type(nodes) is not list or not 0 <= len(nodes) <= MAX_NODES or type(links) is not list or not 0 < len(links) <= MAX_LINKS:
        raise ValueError('vop has at most %d nodes and 1-%d connections' % (MAX_NODES, MAX_LINKS))
    order, kinds, result = {'globals': -1}, {'globals': roles['globals'][1], 'output': roles['output'][1]}, []
    for item in nodes:
        if not isinstance(item, dict) or set(item) != {'id', 'type', 'params'} or not isinstance(item['id'], TEXT) \
                or not IDENT.match(item['id']) or item['id'] in order or item['id'] in RESERVED \
                or item['type'] not in roles['kinds'] or not isinstance(item['params'], dict):
            raise ValueError('vop nodes take a new lowercase id, one of the listed types and params')
        params = dict((str(k), _value(item['type'], k, v, texture_ids)) for k, v in sorted(item['params'].items()))
        if item['type'] == 'texture' and 'texture' not in params:
            raise ValueError('texture VOP needs texture (a textures output id); other image files are not read')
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
        allowed = _inputs(kinds[dst]) if dst != 'output' or roles['targets'] is None else roles['targets']
        if out not in _outputs(src, kinds[src], result, order) or inp not in allowed or (dst, inp) in seen:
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


def _set(node, kind, name, value):
    if kind == 'texture' and name == 'texture':
        from cop_spec import texture_file
        node.parm('map').deleteAllKeyframes()
        node.parm('map').set('$HIP/' + texture_file(value))
        return
    parm = node.parmTuple(name)
    for channel in parm:
        channel.deleteAllKeyframes()
    entry = TYPES[kind]['parms'][name]
    if entry['type'] == 'Menu':
        value = parm.parmTemplate().menuItems().index(value)
    parm.set(value if isinstance(value, list) else [value])


def build_vop(parent, spec, roles=None):
    """Worker: fill a VOP network.  roles maps globals/output to existing nodes; by default the fixed Attribute VOP
    nodes are created (the Attribute VOP itself is made with run_init_scripts=False)."""
    if roles is None:
        roles = dict((role, parent.createNode(kind, role, run_init_scripts=False)) for role, kind in sorted(FIXED.items()))
    made = dict(roles)
    for item in spec['nodes']:
        made[item['id']] = parent.createNode(VOP_OPS.get(item['type'], item['type']), item['id'], run_init_scripts=False)
        if made[item['id']].type().name() != VOP_OPS.get(item['type'], item['type']):
            raise ValueError('Unexpected VOP type for ' + item['id'])
        for name, value in sorted(item['params'].items()):
            _set(made[item['id']], item['type'], name, value)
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


def vop_links(parent):
    links = set()
    for child in parent.children():
        for connection in child.inputConnections():
            # In 17.5 a VOP connection's inputName() is the upstream output and outputName() the downstream input.
            links.add((connection.inputNode().name(), connection.inputName(), child.name(), connection.outputName()))
    return links


def observe_vop(parent, spec, context='geometry', extra_nodes=None, extra_links=()):
    """After reopening: the network holds exactly the requested nodes, parms and connections."""
    roles = CONTEXTS[context]
    names = {'globals': roles['globals'][0], 'output': roles['output'][0]}
    expected = dict((names[r], roles[r][1]) for r in names)
    expected.update(extra_nodes or {})
    expected.update((n['id'], VOP_OPS.get(n['type'], n['type'])) for n in spec['nodes'])
    actual = dict((c.name(), c.type().name()) for c in parent.children())
    if actual != expected:
        raise ValueError('VOP nodes differ from the request: ' + parent.name())
    for item in spec['nodes']:
        node = parent.node(item['id'])
        for name, value in item['params'].items():
            if item['type'] == 'texture' and name == 'texture':
                from cop_spec import texture_file
                if node.parm('map').unexpandedString() != '$HIP/' + texture_file(value) or node.parm('map').keyframes():
                    raise ValueError('Texture VOP map changed: ' + item['id'])
                continue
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
    for item in spec['nodes']:
        if item['type'] == 'texture' and 'texture' not in item['params'] and parent.node(item['id']).parm('map').unexpandedString():
            raise ValueError('Texture VOP map changed: ' + item['id'])
    rename = lambda n: names.get(n, n)
    wanted = set((rename(e['src']), e['output'], rename(e['dst']), e['input']) for e in spec['connections']) | set(extra_links)
    links = vop_links(parent)
    if links != wanted:
        raise ValueError('VOP connections differ from the request: %s extra %s missing %s'
                         % (parent.name(), sorted(links - wanted)[:4], sorted(wanted - links)[:4]))


def vop_schema(context='geometry'):
    if context == 'shader':
        schema = vop_schema()
        schema['properties']['nodes']['items']['properties']['type']['enum'] = CONTEXTS['shader']['kinds']
        schema['description'] = ('Shader VOP network inside a Material Builder, same node rules as attrib_vop plus texture '
                                 '(params.texture = a textures output id; reads that job PNG, uv input from a bind of uv). '
                                 'globals is the surface Global Variables VOP (P, N, I, s, t, Cf...). output is a Principled '
                                 'Shader VOP whose inputs %s can be driven; its other values come from the material fields.'
                                 % ', '.join(SHADER_TARGETS))
        return schema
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
