"""assembly_job morphs: blend shapes made from point attributes already in a part's geometry.

A part names its morph attributes by a list or by a prefix. Each attribute is a 3-float point attribute that is either
an offset from P (kind "delta", shape = P + attribute) or a target position (kind "position", shape = attribute). The
worker makes one fixed Attribute VOP per morph (Bind -> Add with P -> P; no code from the request), feeds them to
Blend Shapes (input 0 the base, inputs 1..N the shapes, differencing on, P only; weights blend1..blendN, all 0 at rest),
and skins after the blend (Blend Shapes -> capture renewal -> Bone Deform). Checked per morph at weight 1 against the
attribute itself. The worker side is Python 2.7.
"""
import re

MAX_MORPHS = 16
TOLERANCE = 1e-5
ATTRIB = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,31}\Z')
PREFIX = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,23}\Z')
KINDS = ('delta', 'position')
KEYS = set(('attributes', 'prefix', 'kind', 'from'))
RESERVED = set(('load', 'keep_names', 'skin', 'morphs', 'capture_unpack', 'default_regions', 'renew_capture',
                'capture_pack'))
TEXT = (str, type(u''))


def validate_morphs(value, where):
    """{"attributes": [...]} or {"prefix": "..."}, optional kind and from; InputError says where."""
    from input_errors import InputError
    if isinstance(value, dict) and 'from' in value:
        from assembly_morph_source import validate_from
        source = validate_from(value['from'], where + '.from')
        rest = dict((k, v) for k, v in value.items() if k != 'from')
        if not set(rest) & set(('attributes', 'prefix')):
            rest['prefix'] = 'morph_'
        checked = validate_morphs(rest, where)
        if checked['kind'] != 'delta':
            raise InputError(where + '.kind', 'morphs taken from another geometry are differences: leave kind out')
        return dict(checked, **{'from': source})
    if not isinstance(value, dict) or set(value) - KEYS or len([k for k in ('attributes', 'prefix') if k in value]) != 1:
        raise InputError(where, 'takes attributes (a list) or prefix, and optional kind (delta or position) and from')
    kind = value.get('kind', 'delta')
    if kind not in KINDS:
        raise InputError(where + '.kind', 'needs delta (offset from P) or position (target position)')
    if 'prefix' in value:
        if not isinstance(value['prefix'], TEXT) or not PREFIX.match(value['prefix']):
            raise InputError(where + '.prefix', 'needs 1-24 letters, digits or _ starting with a letter or _')
        return {'prefix': str(value['prefix']), 'kind': kind}
    names = value['attributes']
    if not isinstance(names, list) or not 1 <= len(names) <= MAX_MORPHS or len(set(names)) != len(names):
        raise InputError(where + '.attributes', 'needs 1 to %d different point attribute names' % MAX_MORPHS)
    for index, name in enumerate(names):
        if not isinstance(name, TEXT) or not ATTRIB.match(name) or name == 'P':
            raise InputError('%s.attributes[%d]' % (where, index), 'needs a point attribute name other than P')
    return {'attributes': [str(n) for n in names], 'kind': kind}


def morph_names(morphs, attributes):
    """[(morph name, attribute)] for the attributes present on the geometry; ValueError when they do not fit.

    attributes is [(name, size, is float)] of the point attributes. A prefix takes every float point attribute of size 3
    starting with it (sorted); the morph name is the rest of the name."""
    found = dict((name, (size, is_float)) for name, size, is_float in attributes)
    if 'prefix' in morphs:
        chosen = sorted(n for n in found if n.startswith(morphs['prefix']) and len(n) > len(morphs['prefix']))
        if not chosen:
            raise ValueError('no point attribute starts with %s' % morphs['prefix'])
        pairs = [(n[len(morphs['prefix']):], n) for n in chosen]
    else:
        absent = [n for n in morphs['attributes'] if n not in found]
        if absent:
            raise ValueError('no point attribute named %s' % ', '.join(absent[:8]))
        pairs = [(n, n) for n in morphs['attributes']]
    if len(pairs) > MAX_MORPHS:
        raise ValueError('%d morph attributes, at most %d' % (len(pairs), MAX_MORPHS))
    for _, name in pairs:
        if found[name] != (3, True):
            raise ValueError('morph attribute %s is not a 3-float point attribute' % name)
    from assembly_spec import node_name
    nodes = [node_name(m) for m, _ in pairs]
    if len(set(nodes)) != len(nodes) or RESERVED & set(nodes):
        raise ValueError('morph names %s collide with each other or with the part nodes' % ', '.join(nodes[:8]))
    return pairs


def vop_spec(attribute, kind):
    """The fixed Attribute VOP that writes the morph shape into P (checked like any attrib_vop network)."""
    from vop_graph import check_vop
    nodes = [{'id': 'shape', 'type': 'bind', 'params': {'parmname': attribute, 'parmtype': 'vector'}}]
    if kind == 'delta':
        nodes.append({'id': 'sum', 'type': 'add', 'params': {}})
        links = [{'src': 'globals', 'output': 'P', 'dst': 'sum', 'input': 'input1'},
                 {'src': 'shape', 'output': attribute, 'dst': 'sum', 'input': 'input2'},
                 {'src': 'sum', 'output': 'sum', 'dst': 'output', 'input': 'P'}]
    else:
        links = [{'src': 'shape', 'output': attribute, 'dst': 'output', 'input': 'P'}]
    return check_vop({'nodes': nodes, 'connections': links})


def build_morphs(obj, base, pairs, kind):
    """Worker: one Attribute VOP per morph and a Blend Shapes node 'morphs' with every weight 0."""
    from assembly_spec import node_name
    from vop_graph import build_vop
    blend = obj.createNode('blendshapes', 'morphs')
    blend.setInput(0, base)
    for index, (name, attribute) in enumerate(pairs):
        shape = obj.createNode('attribvop', node_name(name), run_init_scripts=False)
        shape.setFirstInput(base)
        build_vop(shape, vop_spec(attribute, kind))
        blend.setInput(index + 1, shape)
    blend.parm('nblends').set(len(pairs) + 1)
    blend.parm('diff').set(1)
    blend.parm('attribs').set('P')
    for index in range(1, len(pairs) + 1):
        blend.parm('blend%d' % index).set(0.)
    return blend


def morph_error(base, shaped, values, kind):
    """Largest distance between a shaped point list and the expected one (P + attribute, or the attribute)."""
    worst = 0.
    for i in range(0, len(base), 3):
        expect = [values[i + k] + (base[i + k] if kind == 'delta' else 0.) for k in range(3)]
        worst = max(worst, sum((shaped[i + k] - expect[k]) ** 2 for k in range(3)) ** .5)
    return worst
