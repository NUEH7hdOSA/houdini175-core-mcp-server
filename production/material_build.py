"""Worker side of the optional materials (Python 2.7, runs inside hython 17.5)."""
from material_spec import material_controls, material_node_name
from scene_build import _apply, _check
from scene_spec import object_node_name

KIND = 'principledshader::2.0'
BUILDER = 'materialbuilder'
BUILDER_CHILDREN = {'surface_globals': 'global', 'displacement_globals': 'global', 'surface_output': 'output',
                    'displacement_output': 'output', 'output_collect': 'collect'}
BUILDER_LINKS = {('principled', 'surface', 'output_collect', 'shader1'), ('displacement_output', 'shader', 'output_collect', 'shader2')}


def _children(node):
    return dict((c.name(), c.type().name()) for c in node.children())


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
