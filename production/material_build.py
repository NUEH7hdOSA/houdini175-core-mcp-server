"""Worker side of the optional materials (Python 2.7, runs inside hython 17.5)."""
from material_spec import material_controls, material_node_name
from scene_build import _apply, _check
from scene_spec import object_node_name

KIND = 'principledshader::2.0'
BUILDER = 'materialbuilder'
BUILDER_CHILDREN = {'surface_globals': 'global', 'displacement_globals': 'global', 'surface_output': 'output',
                    'displacement_output': 'output', 'output_collect': 'collect'}
BUILDER_LINKS = {('principled', 'surface', 'output_collect', 'shader1'), ('displacement_output', 'shader', 'output_collect', 'shader2')}


# A shader core's layer goes through Compute Lighting into the surface output, as the Material Palette builders do.
LIGHTING = 'computelighting::2.0'
LIGHTING_OUT = (('Cf', 'Cf'), ('out_Of', 'Of'), ('out_F', 'F'))


def _children(node):
    return dict((c.name(), c.type().name()) for c in node.children())


def _build_standard(hou, material):
    from mat_standard import KINDS, CORES, standard_controls
    op = KINDS[material['kind']]
    if material['kind'] not in CORES:
        node = hou.node('/mat').createNode(op, material_node_name(material['id']), run_init_scripts=False)
        if node.type().name() != op:
            raise ValueError('Unexpected material type: ' + node.type().name())
        _apply(node, standard_controls(material))
        return
    node = hou.node('/mat').createNode(BUILDER, material_node_name(material['id']))
    if node.type().name() != BUILDER or _children(node) != BUILDER_CHILDREN:
        raise ValueError('Unexpected Material Builder contents: ' + material['id'])
    core = node.createNode(op, 'shader', run_init_scripts=False)
    _apply(core, standard_controls(material))
    light = node.createNode(LIGHTING, 'lighting', run_init_scripts=False)
    light.setInput(list(light.inputNames()).index('layer'), core, list(core.outputNames()).index('layer'))
    output = node.node('surface_output')
    for src, dst in LIGHTING_OUT:
        output.setInput(list(output.inputNames()).index(dst), light, list(light.outputNames()).index(src))


def _verify_standard(hou, material):
    from mat_standard import KINDS, CORES, standard_controls
    from vop_graph import vop_links
    op = KINDS[material['kind']]
    node = hou.node('/mat/' + material_node_name(material['id']))
    if material['kind'] in CORES:
        expected = dict(BUILDER_CHILDREN, shader=op, lighting=LIGHTING)
        links = {('surface_output', 'shader', 'output_collect', 'shader1'), ('displacement_output', 'shader', 'output_collect', 'shader2'),
                 ('shader', 'layer', 'lighting', 'layer')} | set(('lighting', src, 'surface_output', dst) for src, dst in LIGHTING_OUT)
        if node is None or node.type().name() != BUILDER or _children(node) != expected or vop_links(node) != links:
            raise ValueError('Saved Material Builder differs from the request: ' + material['id'])
        node = node.node('shader')
    elif node is None or node.type().name() != op:
        raise ValueError('Saved material missing: ' + material['id'])
    _check(node, standard_controls(material), material['id'])
    return node


def _build_builder(hou, material):
    from vop_graph import build_vop
    node = hou.node('/mat').createNode(BUILDER, material_node_name(material['id']))
    if node.type().name() != BUILDER or _children(node) != BUILDER_CHILDREN:
        raise ValueError('Unexpected Material Builder contents: ' + material['id'])
    shader = node.createNode(KIND, 'principled', run_init_scripts=False)
    _apply(shader, material_controls(material))
    node.node('output_collect').setInput(0, shader, list(shader.outputNames()).index('surface'))
    build_vop(node, material['vop'], {'globals': node.node('surface_globals'), 'output': shader})


def _assignments(graph):
    pairs = []
    if graph.get('output_material'):
        pairs.append(('/obj/job_geometry', graph['output_material']))
    for obj in (graph.get('scene') or {}).get('objects', []):
        if obj.get('material'):
            pairs.append(('/obj/' + object_node_name(obj['id']), obj['material']))
    return pairs


def build_materials(hou, graph):
    """Create the shaders and set object material paths before the job HIP is saved (after the scene exists)."""
    for material in graph['materials']:
        if 'kind' in material:
            _build_standard(hou, material)
            continue
        if 'vop' in material:
            _build_builder(hou, material)
            continue
        node = hou.node('/mat').createNode(KIND, material_node_name(material['id']), run_init_scripts=False)
        if node.type().name() != KIND:
            raise ValueError('Unexpected material type: ' + node.type().name())
        _apply(node, material_controls(material))
    for path, material_id in _assignments(graph):
        hou.node(path).parm('shop_materialpath').set('/mat/' + material_node_name(material_id))


def verify_materials(hou, graph):
    """After reopening the saved HIP: same shader values and object assignments."""
    report = {'materials': [], 'assignments': []}
    for material in graph['materials']:
        if 'kind' in material:
            node = _verify_standard(hou, material)
            report['materials'].append({'id': material['id'], 'kind': material['kind'], 'node': node.path()})
            continue
        node = hou.node('/mat/' + material_node_name(material['id']))
        if node is None or node.type().name() != (BUILDER if 'vop' in material else KIND):
            raise ValueError('Saved material missing: ' + material['id'])
        if 'vop' in material:
            from vop_graph import observe_vop
            observe_vop(node, material['vop'], 'shader', BUILDER_CHILDREN, BUILDER_LINKS)
            node = node.node('principled')
        _check(node, material_controls(material), material['id'])
        report['materials'].append({'id': material['id'], 'node': node.path()})
    for path, material_id in _assignments(graph):
        parm = hou.node(path).parm('shop_materialpath')
        expected = '/mat/' + material_node_name(material_id)
        if parm.unexpandedString() != expected or parm.keyframes() or parm.isLocked():
            raise ValueError('Saved material assignment changed: ' + path)
        report['assignments'].append({'object': path, 'material': material_id})
    return report
