"""Houdini 17.5 SOP controls and comparison of the reopened editable network."""
import math

from sop_catalog import CATALOG, controls as catalog_controls
from sim_spec import SIM_KINDS
from surface_fit import KIND as FIT_KIND
from shape_follow import KIND as FOLLOW_KIND
from sculpt_spec import KINDS as SCULPT_KINDS
from quad_reduce import KIND as REDUCE_KIND
from shape_keys import KINDS as SHAPE_KINDS, controls as shape_controls
from part_labels import KINDS as LABEL_KINDS

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)


# Request vocabulary -> versioned Houdini 17.5 operator name, where they differ.
HOUDINI_TYPES = {'polyextrude': 'polyextrude::2.0', 'noise_material': 'material', 'file_import': 'file', 'job_output': 'file', 'turnaround_body': 'file',
                 'alembic_import': 'alembic', 'attrib_vop': 'attribvop'}
HOUDINI_TYPES.update((kind, 'subnet') for kind in SIM_KINDS + (FIT_KIND, FOLLOW_KIND, REDUCE_KIND) + SCULPT_KINDS + SHAPE_KINDS + LABEL_KINDS)
VOP_COMPILER = 'vcc -q $VOP_INCLUDEPATH -o $VOP_OBJECTFILE -e $VOP_ERRORFILE $VOP_SOURCEFILE'


def houdini_type(kind, params=None):
    if kind in ('user_hda0', 'user_hda1', 'user_hda2'):
        return params['asset']
    if kind in CATALOG:
        return CATALOG[kind]['op']
    return HOUDINI_TYPES.get(kind, kind)


def settings(item):
    kind, p = item['type'], item['params']
    if kind in CATALOG:
        return catalog_controls(kind, p, item['id'])
    if kind in ('user_hda0', 'user_hda1', 'user_hda2'):
        from hda_library import hda_controls
        return hda_controls(item)
    if kind in ('file_import', 'alembic_import', 'job_output', 'turnaround_body'):
        from file_io import import_controls
        return import_controls(item)
    if kind == 'box':
        return [('type', 'menu', 'poly'), ('size', 'tuple', p['size']), ('t', 'tuple', p['center'])]
    if kind == 'sphere':
        return [('type', 'menu', 'polymesh'), ('rad', 'tuple', [p['radius'] * s for s in p['scale']]),
                ('t', 'tuple', p['center']), ('rows', 'scalar', p['rows']), ('cols', 'scalar', p['cols'])]
    if kind == 'grid':
        return [('type', 'menu', 'poly'), ('size', 'tuple', p['size']),
                ('rows', 'scalar', p['rows']), ('cols', 'scalar', p['cols'])]
    if kind == 'copyxform':
        return [('ncy', 'scalar', p['count']), ('t', 'tuple', p['translate']),
                ('r', 'tuple', p['rotate']), ('s', 'tuple', [1., 1., 1.]),
                ('p', 'tuple', p['pivot']), ('scale', 'scalar', 1.)]
    if kind == 'xform':
        return [('t', 'tuple', p['translate']), ('r', 'tuple', p['rotate']), ('s', 'tuple', p['scale'])]
    if kind == 'texture':
        return [('type', 'menu', 'texture'), ('axis', 'menu', 'y'), ('coord', 'menu', 'vertex'),
                ('uvattrib', 'text', 'uv'), ('group', 'text', ''), ('campath', 'text', ''),
                ('angle', 'scalar', 0.), ('fixseams', 'scalar', 0),
                ('su', 'scalar', p['scale'][0]), ('sv', 'scalar', p['scale'][1]), ('sw', 'scalar', 1.),
                ('offsetu', 'scalar', p['offset'][0]), ('offsetv', 'scalar', p['offset'][1]), ('offsetw', 'scalar', 0.)]
    if kind == 'uvunwrap':
        return [('nplanes', 'menu', 'planes6'), ('layout', 'menu', 'square'), ('scale', 'menu', 'uniform'),
                ('uvattrib', 'text', 'uv'), ('group', 'text', ''), ('planegroup', 'text', ''),
                ('spacing', 'scalar', p['spacing'] * 100.), ('r', 'tuple', [0., 0., 0.])]
    if kind == 'tube':
        return [('type', 'menu', 'poly'), ('orient', 'menu', 'y'), ('rad', 'tuple', p['radius']),
                ('radscale', 'scalar', 1.), ('height', 'scalar', p['height']), ('t', 'tuple', p['center']),
                ('rows', 'scalar', p['rows']), ('cols', 'scalar', p['cols']), ('cap', 'scalar', p['caps'])]
    if kind == 'mirror':
        return [('origin', 'tuple', p['origin']), ('dir', 'tuple', p['dir']), ('dist', 'scalar', 0.),
                ('keepOriginal', 'scalar', p['keep_original']), ('consolidatepts', 'scalar', p['consolidate']),
                ('consolidatetol', 'scalar', p['tolerance'])]
    if kind == 'subdivide':
        return [('algorithm', 'menu', p['algorithm']), ('iterations', 'scalar', p['iterations']),
                ('vtxboundary', 'menu', p['boundary']), ('fvarlinear', 'menu', p['uv_interpolation'])]
    if kind == 'color':
        return [('class', 'menu', 'point'), ('colortype', 'menu', '0'), ('group', 'text', ''),
                ('color', 'tuple', p['color'])]
    if kind == 'polyextrude':
        # Connected components keep the point budget at input points x (divisions + 1 + output_back).
        return [('splittype', 'menu', 'components'), ('extrusionmode', 'menu', 'primnormal'), ('group', 'text', ''),
                ('dist', 'scalar', p['distance']), ('inset', 'scalar', p['inset']), ('divs', 'scalar', p['divisions']),
                ('outputfront', 'scalar', 1), ('outputback', 'scalar', p['output_back']), ('outputside', 'scalar', 1)]
    if kind == 'noise_material':
        # The shader is created by noise_materials under the node's own validated id.
        return [('num_materials', 'scalar', 1), ('shop_materialpath1', 'text', '/mat/' + item['id'])]
    if kind == 'normal':
        return [('type', 'menu', 'typevertex'), ('docompute', 'scalar', 1), ('cuspangle', 'scalar', p['cusp_angle']),
                ('method', 'menu', p['weighting']), ('reverse', 'scalar', p['reverse'])]
    if kind in SHAPE_KINDS:
        return shape_controls(item)
    if kind == 'merge' or kind in SIM_KINDS or kind in (FIT_KIND, FOLLOW_KIND, REDUCE_KIND) + SCULPT_KINDS + LABEL_KINDS:
        # A simulation's controls live on its fixed inner network (sim_build.observe_sim).
        return []
    if kind == 'attrib_vop':
        return [('bindclass', 'menu', p['run_over']), ('vexsrc', 'menu', 'myself'), ('vop_compiler', 'text', VOP_COMPILER)]
    raise ValueError('Unsupported SOP node type')


def apply_settings(node, item):
    for name, mode, value in settings(item):
        parm = node.parmTuple(name) if mode == 'tuple' else node.parm(name)
        # Some defaults are expressions (ray's dir is @N); a literal request replaces them.
        # ParmTuple.deleteAllKeyframes() raises TypeError on int tuples in 17.5.460, so clear each channel.
        for channel in (parm if mode == 'tuple' else [parm]):
            channel.deleteAllKeyframes()
        if mode == 'menu':
            value = parm.parmTemplate().menuItems().index(value)
        parm.set(value)


def observe(root, graph):
    from node_ops import channel_rules, observe_channel
    specs = {n['id']: n for n in graph['nodes']}
    rules = channel_rules(graph)
    ops = graph.get('node_ops') or {}
    nodes, links = {}, []
    for node in root.children():
        name = node.name()
        if name not in specs or node.type().name() != houdini_type(specs[name]['type'], specs[name]['params']):
            raise ValueError('Unexpected saved SOP: ' + name)
        if (node.isHardLocked() and name not in ops.get('lock', ())) or node.isSoftLocked() \
                or (node.isBypassed() and name not in ops.get('bypass', ())):
            raise ValueError('Saved SOP is locked or bypassed: ' + name)
        if specs[name]['type'] == 'attrib_vop':
            from vop_graph import observe_vop
            observe_vop(node, specs[name]['params']['vop'])
        if specs[name]['type'] in SIM_KINDS or specs[name]['type'] in (FIT_KIND, FOLLOW_KIND, REDUCE_KIND) + SCULPT_KINDS + SHAPE_KINDS + LABEL_KINDS:
            from sim_build import observe_sim
            inputs = node.inputs()
            observe_sim(node, specs[name], len(inputs) > 1 and inputs[1] is not None,
                        len(inputs) > 2 and inputs[2] is not None)
        controls = {}
        for key, mode, _ in settings(specs[name]):
            parm = node.parmTuple(key) if mode == 'tuple' else node.parm(key)
            channels = list(parm) if mode == 'tuple' else [parm]
            for channel in channels:
                observe_channel(channel, rules.get((name, channel.name())), name + '/' + key)
            if mode == 'tuple':
                value = list(parm.eval())
            elif mode == 'menu':
                tokens = parm.parmTemplate().menuItems()
                index = parm.evalAsInt()
                if not 0 <= index < len(tokens):
                    raise ValueError('Invalid saved menu index: ' + name + '/' + key)
                value = tokens[index]
            elif mode == 'text':
                value = parm.unexpandedString()
            else:
                value = parm.eval()
                if isinstance(value, bool):  # HOM toggle parameter
                    value = int(value)
            controls[key] = value
        nodes[name] = {'type': specs[name]['type'], 'controls': controls}
        for wire in node.inputConnections():
            upstream = wire.inputNode()
            if upstream.parent() != root or wire.outputIndex() != 0:
                raise ValueError('Unexpected saved input source: ' + name)
            links.append([name, wire.inputIndex(), upstream.name()])
    if root.displayNode() is None or root.renderNode() is None:
        raise ValueError('Missing saved display or render output')
    return {'nodes': nodes, 'links': sorted(links), 'display': root.displayNode().name(),
            'render': root.renderNode().name(), 'literal_controls_unlocked': True, 'active_sops_unlocked': True}


def same_value(actual, expected):
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected)
                and all(same_value(a, b) for a, b in zip(actual, expected)))
    if isinstance(expected, string_types):
        return actual == expected
    if type(expected) is int:
        return type(actual) is int and actual == expected
    return (type(actual) in (int, float) and not math.isinf(actual) and not math.isnan(actual)
            and abs(actual - expected) <= 1e-6)


def require_matches(graph, observed):
    if not isinstance(observed, dict):
        raise ValueError('Missing saved HIP graph observation')
    nodes = observed.get('nodes')
    if not isinstance(nodes, dict) or set(nodes) != {s['id'] for s in graph['nodes']}:
        raise ValueError('Saved HIP node set differs from request')
    if (observed.get('display') != graph['output'] or observed.get('render') != graph['output']
            or observed.get('literal_controls_unlocked') is not True or observed.get('active_sops_unlocked') is not True):
        raise ValueError('Saved HIP output or editability differs from request')
    expected_links = sorted([l['dst'], l['input'], l['src']] for l in graph['connections'])
    links = observed.get('links')
    if (links != expected_links or any(type(slot) is not int for _, slot, _ in links)):
        raise ValueError('Saved HIP input slots differ from request')
    for item in graph['nodes']:
        name = item['id']
        data = nodes[name]
        if not isinstance(data, dict) or data.get('type') != item['type']:
            raise ValueError('Saved HIP node type differs: ' + name)
        controls = data.get('controls')
        expected = settings(item)
        if not isinstance(controls, dict) or set(controls) != {k for k, _, _ in expected}:
            raise ValueError('Missing or extra saved HIP controls: ' + name)
        for key, _, desired in expected:
            if not same_value(controls[key], desired):
                raise ValueError('Saved HIP control differs: ' + name + '/' + key)
