"""Worker side of the optional OBJ-level scene (Python 2.7, runs inside hython 17.5)."""
from render_scene import _parm, _same
from scene_spec import object_node_name, scene_controls


def _apply(node, controls):
    for name, mode, value in controls:
        parm = _parm(node, name, mode)
        for channel in (parm if mode == 'tuple' else [parm]):
            channel.deleteAllKeyframes()
        if mode == 'menu':
            value = parm.parmTemplate().menuItems().index(value)
        parm.set(value)


def _check(node, controls, label):
    for name, mode, expected in controls:
        parm = _parm(node, name, mode)
        channels = parm if mode == 'tuple' else [parm]
        if any(p.isLocked() or p.keyframes() for p in channels):
            raise ValueError('Saved scene control is locked or animated: %s/%s' % (label, name))
        if mode == 'tuple':
            actual = list(parm.eval())
        elif mode == 'menu':
            actual = parm.parmTemplate().menuItems()[parm.evalAsInt()]
        elif mode == 'text':
            actual = parm.unexpandedString()
        else:
            actual = parm.eval()
        if not _same(actual, expected):
            raise ValueError('Saved scene control changed: %s/%s' % (label, name))


def build_scene(hou, scene):
    """Create the scene objects before the job HIP is saved; job_geometry stops being displayed."""
    hou.node('/obj/job_geometry').setDisplayFlag(False)
    made = {}
    for obj in scene['objects']:
        if not obj['source']:
            node = hou.node('/obj').createNode('null', object_node_name(obj['id']), run_init_scripts=False)
            _apply(node, scene_controls(obj)[0])
            if obj['parent']:
                node.setFirstInput(made[obj['parent']])
            made[obj['id']] = node
            continue
        node = hou.node('/obj').createNode('geo', object_node_name(obj['id']), run_init_scripts=False)
        merge = node.createNode('object_merge', 'source', run_init_scripts=False)
        merge.setDisplayFlag(True)
        merge.setRenderFlag(True)
        node_controls, merge_controls = scene_controls(obj)
        _apply(node, node_controls)
        _apply(merge, merge_controls)
        if obj['parent']:
            node.setFirstInput(made[obj['parent']])
        made[obj['id']] = node
    return made


def _static_controls(controls, animated):
    """Split t/r/s into per-channel controls and drop the channels the animation block owns."""
    result = []
    for name, mode, value in controls:
        if name in ('t', 'r', 's') and animated:
            result += [(name + axis, 'scalar', v) for axis, v in zip('xyz', value) if name + axis not in animated]
        else:
            result.append((name, mode, value))
    return result


def _verify_parent(node, obj):
    parent = node.inputs()[0] if node.inputs() else None
    expected_parent = object_node_name(obj['parent']) if obj['parent'] else None
    if (parent.name() if parent is not None else None) != expected_parent:
        raise ValueError('Saved scene parent changed: ' + obj['id'])


def _verify_null(node, obj, animated):
    if node is None or node.type().name() != 'null' or node.children():
        raise ValueError('Saved null object missing: ' + obj['id'])
    _verify_parent(node, obj)
    owned = set(channel for object_id, channel in animated if object_id == obj['id'])
    _check(node, _static_controls(scene_controls(obj)[0], owned), obj['id'])
    origin = list(node.worldTransform().extractTranslates())
    return {'id': obj['id'], 'node': node.path(), 'points': 0, 'primitives': 0, 'parent': obj['parent'], 'null': True,
            'world_bounds_min': origin, 'world_bounds_max': origin}


def verify_scene(hou, scene, animated=()):
    """After reopening the saved HIP: same objects, parents, transforms and sources; report world bounds.

    animated holds [object id, channel] pairs checked by the animation block instead."""
    report = []
    if hou.node('/obj/job_geometry').isDisplayFlagSet():
        raise ValueError('job_geometry must stay hidden in a scene job')
    for obj in scene['objects']:
        node = hou.node('/obj/' + object_node_name(obj['id']))
        if not obj['source']:
            report.append(_verify_null(node, obj, animated))
            continue
        merge = node.node('source') if node is not None else None
        if node is None or merge is None or node.type().name() != 'geo' or merge.type().name() != 'object_merge':
            raise ValueError('Saved scene object missing: ' + obj['id'])
        parent = node.inputs()[0] if node.inputs() else None
        expected_parent = object_node_name(obj['parent']) if obj['parent'] else None
        if (parent.name() if parent is not None else None) != expected_parent:
            raise ValueError('Saved scene parent changed: ' + obj['id'])
        node_controls, merge_controls = scene_controls(obj)
        owned = set(channel for object_id, channel in animated if object_id == obj['id'])
        _check(node, _static_controls(node_controls, owned), obj['id'])
        _check(merge, merge_controls, obj['id'] + '/source')
        if node.displayNode() != merge:
            raise ValueError('Saved scene object displays another node: ' + obj['id'])
        geo = merge.geometry()
        if geo is None or not geo.points():
            raise ValueError('Scene object has no geometry: ' + obj['id'])
        box = geo.boundingBox()
        world = node.worldTransform()
        corners = [hou.Vector3(x, y, z) * world for x in (box.minvec()[0], box.maxvec()[0])
                   for y in (box.minvec()[1], box.maxvec()[1]) for z in (box.minvec()[2], box.maxvec()[2])]
        report.append({'id': obj['id'], 'node': node.path(), 'points': len(geo.points()), 'primitives': len(geo.prims()),
                       'parent': obj['parent'],
                       'world_bounds_min': [min(c[i] for c in corners) for i in range(3)],
                       'world_bounds_max': [max(c[i] for c in corners) for i in range(3)]})
    return report
