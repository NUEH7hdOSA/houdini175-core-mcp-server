"""Worker side of `rig`: bones, Capture Proximity, Bone Deform and a ROP FBX driver; then FBX readback.

Python 2.7 (hython 17.5). See rig_spec.py for the request shape.
"""
import hashlib
import os

NET = 'job_rig'
SKIN = 'skin'
FOLDER = 'rig'
DRIVER = 'job_rig_fbx'
POSITION_TOLERANCE = 1e-4
WEIGHT_TOLERANCE = 1e-3
FBX_SCRIPTS = ('prerender', 'preframe', 'postframe', 'postrender')
POSE_DEGREES = 30.


def _bone_matrix(hou, bone):
    head, tail = hou.Vector3(bone['head']), hou.Vector3(bone['tail'])
    # A Houdini bone points down its local -Z axis from its origin.
    rotate = hou.Vector3((0., 0., -1.)).matrixToRotateTo((tail - head).normalized())
    return rotate * hou.hmath.buildTranslate(head), (tail - head).length()


def _skin_controls(rig):
    """[(object merge controls, capture controls)] per skin part; a part is captured only by its listed bones."""
    skin = rig['skin']
    result = []
    for part in skin['parts']:
        regions = ' '.join('/obj/%s/%s/cregion' % (NET, bone) for bone in part['bones'])
        result.append(([('numobj', 1), ('enable1', 1), ('objpath1', '/obj/job_geometry/' + part['node']),
                        ('group1', ''), ('pack', 0), ('xformtype', 0)],
                       [('rootpath', ''), ('extraregions', regions), ('maxinfluences', skin['max_influences']),
                        ('dropoff', skin['dropoff']), ('normweights', 1)]))
    return result


def _driver_controls(rig):
    return [('startnode', '/obj/' + NET), ('sopoutput', '$HIP/%s/%s.fbx' % (FOLDER, rig['name'])), ('trange', 0),
            ('mkpath', 1), ('exportkind', 1), ('invisobj', 0)] + [(name, '') for name in FBX_SCRIPTS]


def _set(node, controls):
    for name, value in controls:
        parm = node.parm(name)
        parm.deleteAllKeyframes()
        parm.set(value)


def _check(node, controls, label):
    for name, value in controls:
        parm = node.parm(name)
        if isinstance(value, str):
            changed = parm.unexpandedString() != value
        else:
            changed = abs(parm.eval() - value) > 1e-9
        if parm.keyframes() or changed:
            raise ValueError('Rig setting changed after reopening: %s/%s' % (label, name))


def skin_objects(rig):
    """[(skinned object name, part indices)]: one object "skin" with every part, or with skin.meshes parts one
    object per part named after its node (ROP FBX writes one mesh per object)."""
    parts = rig['skin']['parts']
    if rig['skin'].get('meshes') == 'parts':
        return [(part['node'], [index]) for index, part in enumerate(parts)]
    return [(SKIN, list(range(len(parts))))]


def build_rig(hou, rig):
    """Before the HIP is saved: bones, the skinned object(s) and the FBX driver, all with literal settings."""
    net = hou.node('/obj').createNode('subnet', NET, run_init_scripts=False)
    for bone in rig['bones']:
        node = net.createNode('bone', bone['id'])
        if bone['parent']:
            node.setFirstInput(net.node(bone['parent']))
        matrix, length = _bone_matrix(hou, bone)
        node.setWorldTransform(matrix)
        node.parm('length').set(length)
    controls = _skin_controls(rig)
    for name, indices in skin_objects(rig):
        holder = net.createNode('geo', name, run_init_scripts=False)
        parts = holder.createNode('merge', 'parts')
        for slot, index in enumerate(indices):
            merge_controls, capture_controls = controls[index]
            merge = holder.createNode('object_merge', 'source%d' % index, run_init_scripts=False)
            _set(merge, merge_controls)
            capture = holder.createNode('captureproximity', 'capture%d' % index)
            capture.setFirstInput(merge)
            _set(capture, capture_controls)
            parts.setInput(slot, capture)
        deform = holder.createNode('bonedeform', 'deform')
        deform.setFirstInput(parts)
        deform.setDisplayFlag(True)
        deform.setRenderFlag(True)
    driver = hou.node('/out').createNode('filmboxfbx', DRIVER)
    _set(driver, _driver_controls(rig))


def _weights(hou, sop, strip=''):
    """[{bone: weight}] per point, read through a temporary Capture Attribute Unpack."""
    holder = hou.node('/obj').createNode('geo', 'rig_weights_readback', run_init_scripts=False)
    try:
        merge = holder.createNode('object_merge')
        merge.parm('objpath1').set(sop.path())
        merge.parm('xformtype').set(0)
        unpack = holder.createNode('captureattribunpack')
        unpack.setFirstInput(merge)
        geo = unpack.geometry()
        paths = geo.stringListAttribValue('boneCapture_pCaptPath')
        names = []
        for path in paths:
            name = path.split('/')[0]
            if strip and name.endswith(strip):
                name = name[:-len(strip)]
            names.append(name)
        result = []
        for point in geo.points():
            entry = {}
            for index, weight in zip(point.intListAttribValue('boneCapture_index'),
                                     point.floatListAttribValue('boneCapture_data')):
                if index >= 0 and weight > 0:
                    entry[names[index]] = entry.get(names[index], 0.) + weight
            result.append(entry)
        return result, [tuple(p.position()) for p in geo.points()]
    finally:
        holder.destroy()


def _check_bones(hou, rig):
    net = hou.node('/obj/' + NET)
    if net is None or sorted(c.name() for c in net.children()) != sorted([b['id'] for b in rig['bones']] + [n for n, _ in skin_objects(rig)]):
        raise ValueError('Rig objects changed after reopening')
    for bone in rig['bones']:
        node = net.node(bone['id'])
        inputs = [i.name() for i in node.inputs() if i is not None]
        if node.type().name() != 'bone' or inputs != ([bone['parent']] if bone['parent'] else []):
            raise ValueError('Bone changed after reopening: ' + bone['id'])
        _close_points(_ends(hou, node), (bone['head'], bone['tail']), 'Bone placement differs: ' + bone['id'])


def _ends(hou, node):
    world = node.worldTransform()
    head = hou.Vector4((0., 0., 0., 1.)) * world
    tail = hou.Vector4((0., 0., -node.parm('length').eval(), 1.)) * world
    return [head[0], head[1], head[2]], [tail[0], tail[1], tail[2]]


def _close_points(actual, expected, message):
    for a, b in zip(actual, expected):
        if any(abs(x - y) > POSITION_TOLERANCE * max(1., abs(y)) for x, y in zip(a, b)):
            raise ValueError(message)


def _check_skin(hou, rig):
    """[(skinned object, its part indices)] after checking each object's network against the request."""
    controls = _skin_controls(rig)
    holders = []
    for name, indices in skin_objects(rig):
        holder = hou.node('/obj/%s/%s' % (NET, name))
        expected = [('parts', 'merge'), ('deform', 'bonedeform')]
        for index in indices:
            expected += [('source%d' % index, 'object_merge'), ('capture%d' % index, 'captureproximity')]
        if holder is None or sorted((c.name(), c.type().name()) for c in holder.children()) != sorted(expected):
            raise ValueError('Skin network changed after reopening')
        parts = holder.node('parts')
        for index in indices:
            merge_controls, capture_controls = controls[index]
            source, capture = holder.node('source%d' % index), holder.node('capture%d' % index)
            _check(source, merge_controls, source.name())
            _check(capture, capture_controls, capture.name())
            if capture.inputs() != (source,):
                raise ValueError('Skin network wiring changed after reopening')
        if parts.inputs() != tuple(holder.node('capture%d' % i) for i in indices) or \
                holder.node('deform').inputs()[:1] != (parts,) or not holder.node('deform').isDisplayFlagSet():
            raise ValueError('Skin network wiring changed after reopening')
        holders.append((holder, indices))
    return holders


def _part_bones(holders, rig):
    """The allowed bones for every merged point, in object and merge order."""
    allowed = []
    for holder, indices in holders:
        for index in indices:
            part = rig['skin']['parts'][index]
            allowed += [set(part['bones'])] * len(holder.node('source%d' % index).geometry().points())
    return allowed


def _all_weights(hou, holders):
    weights, positions = [], []
    for holder, _ in holders:
        w, p = _weights(hou, holder.node('parts'))
        weights += w
        positions += p
    return weights, positions


def _compare_weights(actual, expected):
    if len(actual) != len(expected):
        raise ValueError('FBX readback has %d points, the skin has %d' % (len(actual), len(expected)))
    worst = 0.
    for a, b in zip(actual, expected):
        for name in set(a) | set(b):
            worst = max(worst, abs(a.get(name, 0.) - b.get(name, 0.)))
    if worst > WEIGHT_TOLERANCE:
        raise ValueError('FBX skin weights differ by %g' % worst)
    return worst


def _pose_delta(hou, bone):
    """World-space turn of POSE_DEGREES about the bone head, across the bone."""
    head, tail = hou.Vector3(bone['head']), hou.Vector3(bone['tail'])
    direction = (tail - head).normalized()
    axis = direction.cross(hou.Vector3((1., 0., 0.)))
    if axis.length() < 1e-3:
        axis = direction.cross(hou.Vector3((0., 0., 1.)))
    turn = hou.hmath.buildRotateAboutAxis(axis.normalized(), POSE_DEGREES)
    return hou.hmath.buildTranslate(-head) * turn * hou.hmath.buildTranslate(head)


def _posed(hou, bone_node, deforms, delta):
    """Points of every deform (in order) with the bone turned by delta."""
    rest = bone_node.worldTransform()
    bone_node.setWorldTransform(rest * delta)
    try:
        points = []
        for deform in deforms:
            deform.cook(force=True)
            points += [tuple(p.position()) for p in deform.geometry().points()]
        return points
    finally:
        bone_node.setWorldTransform(rest)
        for deform in deforms:
            deform.cook(force=True)


def fbx_mesh_order(found, names):
    """Indices into found (the skinned objects of an FBX readback, by name) in the order of names; ValueError
    naming the missing or extra meshes."""
    if sorted(found) != sorted(names):
        raise ValueError('FBX readback holds the skinned meshes %s, the rig wrote %s'
                         % (', '.join(sorted(found)) or 'none', ', '.join(sorted(names))))
    return [found.index(name) for name in names]


def _read_fbx(hou, path, rig, pose):
    network, _ = hou.hipFile.importFBX(path)
    try:
        objects = dict((n.name(), n) for n in network.allSubChildren() if n.type().category() == hou.objNodeTypeCategory())
        # FBX keeps joints, not bone lengths: each bone comes back as a joint null at its head plus an <id>_bone.
        for bone in rig['bones']:
            joint, node = objects.get(bone['id']), objects.get(bone['id'] + '_bone')
            if joint is None or node is None or node.type().name() != 'bone':
                raise ValueError('FBX readback is missing bone ' + bone['id'])
            head = joint.worldTransform().extractTranslates()
            _close_points([[head[0], head[1], head[2]]], [bone['head']], 'FBX joint position differs: ' + bone['id'])
        captures = [n for n in network.allSubChildren() if n.type().name() == 'captureoverride']
        deforms = [n for n in network.allSubChildren() if n.type().name() == 'bonedeform']
        if len(captures) != len(deforms):
            raise ValueError('FBX readback holds %d captured and %d deformed meshes' % (len(captures), len(deforms)))
        names = [n for n, _ in skin_objects(rig)]
        captures = [captures[k] for k in fbx_mesh_order([c.parent().name() for c in captures], names)]
        deforms = [deforms[k] for k in fbx_mesh_order([d.parent().name() for d in deforms], names)]
        weights, rest = [], []
        for capture, deform in zip(captures, deforms):
            weights += _weights(hou, capture, strip='_bone')[0]
            rest += [tuple(p.position()) for p in deform.geometry().points()]
        bones = sum(1 for n in objects.values() if n.type().name() == 'bone')
        bone, delta, expected = pose
        # FBX joints import as nulls named after the bones; each <id>_bone only aims at the next joint.
        target = objects.get(bone)
        if target is None:
            raise ValueError('FBX readback is missing joint ' + bone)
        for parm in tuple(target.parmTuple('t')) + tuple(target.parmTuple('r')):
            parm.deleteAllKeyframes()
        _close_points(_posed(hou, target, deforms, delta), expected,
                      'FBX skin bends differently from the rig when %s turns' % bone)
        return weights, rest, bones
    finally:
        network.destroy()


def run_rig(hou, rig, out):
    """After the HIP is reopened: check the rig, export it and read the FBX back."""
    _check_bones(hou, rig)
    holders = _check_skin(hou, rig)
    driver = hou.node('/out/' + DRIVER)
    if driver is None or driver.type().name() != 'filmboxfbx':
        raise ValueError('Rig FBX driver missing after reopening')
    _check(driver, _driver_controls(rig), DRIVER)
    weights, positions = _all_weights(hou, holders)
    allowed = _part_bones(holders, rig)
    limit = rig['skin']['max_influences']
    if len(allowed) != len(weights):
        raise ValueError('Skin parts do not add up to the skinned points')
    for entry, bones in zip(weights, allowed):
        if not entry or not set(entry) <= bones or len(entry) > limit or abs(sum(entry.values()) - 1.) > WEIGHT_TOLERANCE:
            raise ValueError('Skin weights are missing, unnormalised, over max_influences or outside the part bones')
    deforms = [holder.node('deform') for holder, _ in holders]
    deformed = []
    for deform in deforms:
        deformed += [tuple(p.position()) for p in deform.geometry().points()]
    _close_points(deformed, positions, 'Bone Deform moves the skin at rest')
    weighted = [b for b in rig['bones'] if any(b['id'] in entry for entry in weights)]
    bone = weighted[-1]
    delta = _pose_delta(hou, bone)
    expected = _posed(hou, hou.node('/obj/%s/%s' % (NET, bone['id'])), deforms, delta)
    moved = sum(1 for a, b in zip(expected, positions) if max(abs(x - y) for x, y in zip(a, b)) > POSITION_TOLERANCE)
    if not moved:
        raise ValueError('Turning bone %s does not move the skin' % bone['id'])
    driver.render()
    path = os.path.join(out, FOLDER, rig['name'] + '.fbx')
    if not os.path.isfile(path):
        raise ValueError('ROP FBX did not write the rig')
    read_weights, read_rest, read_bones = _read_fbx(hou, path, rig, (bone['id'], delta, expected))
    difference = _compare_weights(read_weights, weights)
    _close_points(read_rest, positions, 'FBX rest positions differ from the skin')
    with open(path, 'rb') as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    used = set()
    for entry in weights:
        used.update(entry)
    return {'file': FOLDER + '/' + rig['name'] + '.fbx', 'bytes': os.path.getsize(path), 'sha256': digest,
            'bones': len(rig['bones']), 'bones_with_weights': len(used), 'points': len(weights),
            'max_influences': limit, 'parts': len(rig['skin']['parts']), 'readback_bones': read_bones, 'max_weight_difference': difference,
            'meshes': [name for name, _ in skin_objects(rig)],
            'pose_check': {'bone': bone['id'], 'degrees': POSE_DEGREES, 'moved_points': moved}}


def verified_rig(job, request, report):
    """Parent: artifacts/rig holds exactly the requested FBX, with the hash the worker reported."""
    import json
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    rig = graph.get('rig')
    folder = os.path.join(job, 'artifacts', FOLDER)
    if rig is None:
        if os.path.exists(folder) or 'rig' in report:
            raise ValueError('Unrequested rig files')
        return None
    claimed = report.get('rig')
    name = rig['name'] + '.fbx'
    if not isinstance(claimed, dict) or claimed.get('file') != FOLDER + '/' + name or os.listdir(folder) != [name]:
        raise ValueError('Rig files differ from the request')
    path = os.path.join(folder, name)
    with open(path, 'rb') as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    if digest != claimed.get('sha256') or os.path.getsize(path) != claimed.get('bytes'):
        raise ValueError('Rig evidence differs from ' + name)
    return claimed
