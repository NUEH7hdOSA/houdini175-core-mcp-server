"""hip_rig_job: add bone chains to a rig in a copy of the user's .hip, and weight only chosen points to them.

The request names the capture SOP (the node whose output carries the capture weights) and the network that holds the
bones.  The worker opens a copy, adds the bones under existing ones, and inserts a few fixed SOPs right behind that
capture SOP:

  capture (untouched) -> unpack -> group copy -> attribute copy (weights) -> attribute copy (regions) -> group delete -> pack

The new weights come from one locked node beside them, and only the points of the requested ranges are copied from it,
so everything upstream stays live and every other point keeps the weights the user's own nodes give it.  Whatever read
the capture SOP now reads the pack.  Nothing else in the scene changes; the original file is never written.

Checked before saving and again after reopening: existing objects keep their parents and world transforms; the user's
capture SOP gives the same weights; points outside the ranges have the same (region, weight) pairs to the bit; the skin
does not move at rest; and turning the first bone of each chain moves points in range and none outside.

The rules for the weights along a chain are those of assembly_job's rig.chain_weights (assembly_chains.py).
Python 2.7 (worker) and 3 (parent).
"""
import io
import json
import os

from hip_edit import NODE_PATH, _number, _sha, _write_report, saved_name
from hip_library import FILE_RE, STRING
from input_errors import InputError

KEYS = set(('file', 'capture', 'rig', 'chains', 'weights', 'frame'))
RANGE_KEYS = set(('group', 'names', 'chains', 'root_blend', 'from', 'radius', 'max_influences', 'blend_chains'))
MAX_POINTS = 300000
REST_TOLERANCE = 1e-4
STILL_TOLERANCE = 1e-5
PROBE_DEGREES = 20.
REPORT = 'hip_rig.json'
GROUP = 'mcp_chain_points'
POINT_ATTRIBUTES = 'boneCapture_index boneCapture_data'
REGION_ATTRIBUTES = 'boneCapture_pCaptPath boneCapture_pCaptData'


# ---- request ---------------------------------------------------------------------------------------------------

def _renamed(error):
    """An assembly_chains refusal under this tool's field names."""
    names = (('rig.add_chains', 'chains'), ('rig.chain_weights', 'weights'))
    text = [error.path if isinstance(error, InputError) else '', error.reason if isinstance(error, InputError) else str(error)]
    for old, new in names:
        text = [t.replace(old, new) for t in text]
    return InputError(text[0], text[1], **(error.detail if isinstance(error, InputError) else {}))


def _node(value, where, example):
    if not isinstance(value, STRING) or not (NODE_PATH.match(value) or value == '/obj') or value.split('/')[1] != 'obj':
        raise InputError(where, 'needs an absolute node path under /obj such as ' + example)
    return str(value)


def validate(args):
    from assembly_chains import validate_chains, validate_ranges
    if type(args) is not dict or set(args) - KEYS or not KEYS - set(('frame',)) <= set(args):
        raise InputError('', 'hip_rig_job takes file, capture, rig, chains, weights and optional frame')
    if not isinstance(args['file'], STRING) or not FILE_RE.match(args['file']):
        raise InputError('file', 'needs a plain .hip file name from list_hip_files')
    out = {'file': str(args['file']), 'capture': _node(args['capture'], 'capture', '/obj/skin/capture1'),
           'rig': _node(args['rig'], 'rig', '/obj/rig')}
    if out['capture'].count('/') < 3:
        raise InputError('capture', 'needs the path of a SOP inside a geometry object such as /obj/skin/capture1')
    frame = args.get('frame')
    if frame is not None:
        if not _number(frame) or not -100000 <= frame <= 100000:
            raise InputError('frame', 'needs a frame number')
        out['frame'] = float(frame)
    weights = args['weights']
    if isinstance(weights, list):
        for k, item in enumerate(weights):
            if not isinstance(item, dict) or set(item) - RANGE_KEYS or len([n for n in ('group', 'names') if n in item]) != 1:
                raise InputError('weights[%d]' % k, 'takes group (a point or primitive group) or names (primitive name values), and '
                                                    'optional chains, root_blend, from, radius, max_influences, blend_chains')
        weights = [dict(item, part='capture') for item in weights]
    try:
        out['chains'] = validate_chains(args['chains'])
        out['weights'] = validate_ranges(weights, out['chains'], ['capture'])
    except InputError as error:
        raise _renamed(error)
    for item in out['weights']:
        del item['part']
    return out


def tool_schema():
    vector = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    name = {'type': 'string', 'maxLength': 64}
    path = {'type': 'string', 'maxLength': 800}
    item = lambda required, props: {'type': 'object', 'required': required, 'additionalProperties': False, 'properties': props}
    return item(['file', 'capture', 'rig', 'chains', 'weights'], {
        'file': {'type': 'string', 'maxLength': 96},
        'capture': dict(path, description='the SOP whose output carries the capture weights, before Bone Deform'),
        'rig': dict(path, description='the network that holds the bones: /obj or a subnet in it'),
        'frame': {'type': 'number', 'description': 'a frame at which the rig stands in its capture pose; default: the frame saved in the file'},
        'chains': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': item(['parent', 'bones'], {
            'parent': dict(name, description='an existing object in the rig network'),
            'bones': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': item(['name', 'head', 'tail'], {
                'name': name, 'head': vector, 'tail': vector})}}),
            'description': 'head and tail in world space, in the units of the scene, in the capture pose'},
        'weights': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': item([], {
            'group': name, 'names': {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 64},
            'chains': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'description': 'indexes into chains; default all'},
            'root_blend': {'type': 'number', 'minimum': 0, 'maximum': 100, 'default': 0},
            'from': {'type': 'string', 'enum': ['parent', 'original'], 'default': 'parent'},
            'radius': {'type': 'number', 'minimum': 0, 'maximum': 100, 'default': 0},
            'max_influences': {'type': 'integer', 'enum': [4, 8], 'default': 4},
            'blend_chains': {'type': 'boolean', 'default': False,
                             'description': 'mix the two nearest chains by inverse distance, as in assembly_job rig.chain_weights'}}),
            'description': 'the points to weight: one of group or names, as in assembly_job rig.chain_weights'}})


# ---- worker (hython 17.5, Python 2.7) ----------------------------------------------------------------------------

def _cook(node):
    node.cook(force=True)
    if node.errors():
        raise ValueError('%s could not cook: %s' % (node.path(), ' '.join(node.errors())[:300]))
    return node.geometry()


def _table(geo, where):
    """([region path], [20 floats per region]) of a packed capture."""
    attrib = geo.findPointAttrib('boneCapture')
    if attrib is None:
        raise ValueError('%s gives no capture weights (boneCapture); name the SOP right before Bone Deform' % where)
    tables = attrib.indexPairPropertyTables()
    if len(tables) != 1:
        raise ValueError('%s: boneCapture needs exactly one region table' % where)
    rows = range(tables[0].numIndices())
    return ([tables[0].stringPropertyValueAtIndex('pCaptPath', r) for r in rows],
            [tuple(tables[0].floatListPropertyValueAtIndex('pCaptData', r)) for r in rows])


def _root(geo, node):
    """The node region paths start from."""
    text = geo.attribValue('pCaptSkelRoot') if geo.findGlobalAttrib('pCaptSkelRoot') is not None else ''
    root = node.node(text) if text else node.parent().parent()
    if root is None:
        raise ValueError('the capture root %s of %s does not exist' % (text, node.path()))
    return root


def _region_node(root, path):
    """The object a region path '<object>/cregion N' belongs to, or None."""
    owner = path.split('/cregion')[0]
    return root.node(owner)


def _pairs(geo, count):
    from assembly_rig import weights
    return [sorted(p) for p in weights(geo, count)[0]]


def _state(hou, skip=()):
    """{path: (parent paths, world transform)} of every object in the scene."""
    found = {}
    for node in hou.node('/obj').allSubChildren():
        if node.type().category() == hou.objNodeTypeCategory() and not node.isInsideLockedHDA() and node.path() not in skip \
                and hasattr(node, 'worldTransform'):
            found[node.path()] = ([i.path() if i is not None else None for i in node.inputs()], node.worldTransform().asTuple())
    return found


def _same_state(before, after):
    if set(before) != set(after):
        raise ValueError('objects appeared or vanished: ' + ', '.join(sorted(set(before) ^ set(after))[:8]))
    worst = 0.
    for path, (inputs, world) in before.items():
        if after[path][0] != inputs:
            raise ValueError('%s has another parent now' % path)
        worst = max(worst, max(abs(a - b) for a, b in zip(world, after[path][1])))
    if worst > STILL_TOLERANCE:
        raise ValueError('existing objects moved by %.6g' % worst)
    return {'objects': len(before), 'parents_unchanged': True, 'world_max_difference': worst}


def _deformed(node, packed):
    """Points of packed moved by the present pose, through a temporary Bone Deform."""
    deform = node.parent().createNode('bonedeform', 'mcp_check')
    try:
        deform.setFirstInput(packed)
        return _cook(deform).pointFloatAttribValues('P')
    finally:
        deform.destroy()


def _moved(before, after):
    """Distance per point of two flat position lists."""
    if len(before) != len(after):
        raise ValueError('the point count changed')
    return [((before[i] - after[i]) ** 2 + (before[i + 1] - after[i + 1]) ** 2 + (before[i + 2] - after[i + 2]) ** 2) ** .5
            for i in range(0, len(before), 3)]


def _add_bones(hou, net, chains):
    """[(hou node, entry)] of the new bones, placed in world space under their parents."""
    from assembly_chains import chain_bones
    from assembly_rig import _bone_world
    present = [n for n in net.children() if n.type().category() == hou.objNodeTypeCategory()]
    try:
        added = chain_bones([{'id': n.name(), 'name': n.name()} for n in present], chains)
    except ValueError as error:
        raise _renamed(error)
    nodes = {}
    for bone in added:
        parent = nodes.get(bone['parent']) or net.node(bone['parent'])
        node = net.createNode('bone', bone['id'])
        if node.name() != bone['id']:
            raise ValueError('the rig network already has a node %s' % bone['id'])
        node.setFirstInput(parent)
        node.parm('length').set(sum((t - h) ** 2 for t, h in zip(bone['tail'], bone['head'])) ** .5)
        target = _bone_world(hou, bone)
        node.setWorldTransform(target)
        if not node.worldTransform().isAlmostEqual(target, 1e-4):
            raise ValueError('bone %s could not be placed under %s (is that object scaled?)' % (bone['id'], parent.path()))
        node.moveToGoodPosition()
        nodes[bone['id']] = node
    return [(nodes[b['id']], b) for b in added]


def _new_regions(capture, root, bones):
    """Capture data Houdini itself writes for the new bones' default regions, seen from the captured object."""
    parent = capture.parent()
    sphere = parent.createNode('sphere', 'mcp_probe')
    probe = sphere.createOutputNode('captureproximity')
    try:
        probe.parm('rootpath').set('')
        probe.parm('extraregions').set(' '.join(node.path() + '/cregion' for node, _ in bones))
        geo = _cook(probe)
        paths, data = _table(geo, 'the probe')
        base = _root(geo, probe)
        by_node = dict((_region_node(base, p).path(), d) for p, d in zip(paths, data) if _region_node(base, p) is not None)
        missing = [node.path() for node, _ in bones if node.path() not in by_node]
        if missing:
            raise ValueError('Capture Proximity gave no region for ' + ', '.join(missing[:8]))
        return ([root.relativePathTo(node) + '/cregion 0' for node, _ in bones], [by_node[node.path()] for node, _ in bones])
    finally:
        probe.destroy()
        sphere.destroy()


def _reweight(geo, packed, world, spec, bones, owners, first):
    """Set the chain weights of the points in range on geo (unpacked); (points in range, [range report])."""
    from assembly_chains import _range_points, point_weights
    import hou
    chains = {}
    for k, (node, bone) in enumerate(bones):
        chains.setdefault(bone['chain'], []).append((bone, first + k))
    heads = dict((bone['chain'], bone['parent']) for _, bone in reversed(bones))
    rig = bones[0][0].parent()
    taken, reports = {}, []
    for r, entry in enumerate(spec['weights']):
        points = _range_points(packed, entry, 'geometry')
        if not points:
            raise ValueError('weights[%d]: no point is in this range' % r)
        shared = points & set(taken)
        if shared:
            raise ValueError('weights[%d] and weights[%d] share points' % (taken[min(shared)], r))
        for p in points:
            taken[p] = r
        picked = [([b for b, _ in chains[c]], [region for _, region in chains[c]]) for c in entry['chains']]
        parents = {}
        for i, c in enumerate(entry['chains']):
            parents[i] = owners.get(rig.node(heads[c]).path())
            if parents[i] is None and entry['from'] == 'parent' and entry['root_blend'] > 0:
                raise ValueError('weights[%d]: %s has no capture region to blend from; use from "original"' % (r, heads[c]))
        most = 0
        for number in sorted(points):
            point = geo.point(number)
            original = {}
            for region, w in zip(point.intListAttribValue('boneCapture_index'), point.floatListAttribValue('boneCapture_data')):
                if region >= 0 and w > 0:
                    original[region] = original.get(region, 0.) + w
            new = point_weights(list(hou.Vector3(point.position()) * world), original, picked, parents, entry)
            keys = sorted(new)
            point.setAttribValue('boneCapture_index', keys)
            point.setAttribValue('boneCapture_data', [new[k] for k in keys])
            most = max(most, len(keys))
        reports.append(dict((k, v) for k, v in entry.items()))
        reports[-1].update(points=len(points), most_influences=most)
    return sorted(taken), reports


def _insert(hou, capture, geo, points, out):
    """The fixed SOPs behind capture; (the pack node, [new node paths], [paths of the nodes that read capture])."""
    parent = capture.parent()
    temp = os.path.join(os.path.dirname(out), 'chain_weights.bgeo.sc').replace('\\', '/')
    group = geo.createPointGroup(GROUP)
    group.add([geo.point(n) for n in points])
    geo.saveToFile(temp)
    readers = [(c.outputNode(), c.inputIndex()) for c in capture.outputConnections()]
    shown = (capture.isDisplayFlagSet(), capture.isRenderFlagSet())
    source = parent.createNode('file', 'mcp_chain_weights')
    source.parm('file').set(temp)
    _cook(source)
    source.setHardLocked(True)
    source.parm('file').set('')
    os.remove(temp)
    source.setComment('Weights of the added bone chains, frozen by hip_rig_job')
    unpack = parent.createNode('captureattribunpack', 'mcp_chain_unpack')
    unpack.setFirstInput(capture)
    mark = parent.createNode('groupcopy', 'mcp_chain_group')
    mark.setInput(0, unpack)
    mark.setInput(1, source)
    mark.parm('pointgroups').set(GROUP)
    change = parent.createNode('attribcopy', 'mcp_chain_copy')
    change.setInput(0, mark)
    change.setInput(1, source)
    for name, value in (('srcgroup', GROUP), ('srcgrouptype', 'points'), ('destgroup', GROUP), ('destgrouptype', 'points'),
                        ('attrib', 'otherattrib'), ('attribname', POINT_ATTRIBUTES), ('class', 'sameasgroup')):
        change.parm(name).set(value)
    regions = parent.createNode('attribcopy', 'mcp_chain_regions')
    regions.setInput(0, change)
    regions.setInput(1, source)
    for name, value in (('class', 'detail'), ('attrib', 'otherattrib'), ('attribname', REGION_ATTRIBUTES)):
        regions.parm(name).set(value)
    tidy = parent.createNode('groupdelete', 'mcp_chain_tidy')
    tidy.setFirstInput(regions)
    tidy.parm('group1').set(GROUP)
    pack = parent.createNode('captureattribpack', 'mcp_chain_capture')
    pack.setFirstInput(tidy)
    for reader, index in readers:
        reader.setInput(index, pack)
    if shown[0]:
        pack.setDisplayFlag(True)
    if shown[1]:
        pack.setRenderFlag(True)
    made = [source, unpack, mark, change, regions, tidy, pack]
    for node in made:
        node.moveToGoodPosition()
    return pack, [n.path() for n in made], [n.path() for n, _ in readers]


def _check(hou, before, spec, points):
    """Everything promised about the scene that is loaded now; the measured record."""
    capture, pack = hou.node(spec['capture']), hou.node(before['pack'])
    if capture is None or pack is None:
        raise ValueError('the capture nodes are missing')
    record = {'existing_objects': _same_state(before['state'], _state(hou, before['bones']))}
    geo = _cook(capture)
    old = _table(geo, spec['capture'])
    if old != before['table'] or _pairs(geo, len(old[0])) != before['pairs']:
        raise ValueError('the weights of %s changed' % spec['capture'])
    packed = _cook(pack)
    paths, data = _table(packed, before['pack'])
    count = len(old[0])
    if paths[:count] != old[0] or len(paths) != count + len(before['bones']) \
            or max([abs(a - b) for u, v in zip(data, old[1]) for a, b in zip(u, v)] or [0.]) > 1e-6:
        raise ValueError('the existing capture regions changed')
    inside, changed, worst = set(points), 0, 0.
    pairs = _pairs(packed, len(paths))
    if len(pairs) != len(before['pairs']):
        raise ValueError('the point count changed')
    for number, (was, now) in enumerate(zip(before['pairs'], pairs)):
        if number in inside:
            worst = max(worst, abs(sum(w for _, w in now) - 1.))
            changed += was != now
        elif was != now:
            raise ValueError('point %d is outside every range but its weights changed' % number)
    if worst > 1e-5:
        raise ValueError('the weights in range do not sum to 1 (off by %.6g)' % worst)
    record['weights'] = {'points_in_range': len(inside), 'points_changed': changed, 'points_outside': len(pairs) - len(inside),
                         'outside_unchanged': True, 'sum_max_error': worst, 'regions': [count, len(paths)]}
    still = _deformed(capture, pack)
    rest = max(_moved(packed.pointFloatAttribValues('P'), still) or [0.])
    if rest > REST_TOLERANCE:
        raise ValueError('the skin moves by %.6g in the capture pose with the new bones' % rest)
    record['rest_max_error'] = rest
    record['probes'] = []
    for path in before['roots']:
        bone = hou.node(path)
        turn = bone.parm('rx')
        kept = turn.eval()
        turn.set(kept + PROBE_DEGREES)
        try:
            moves = _moved(still, _deformed(capture, pack))
        finally:
            turn.set(kept)
        outside = max([m for n, m in enumerate(moves) if n not in inside] or [0.])
        within = max([moves[n] for n in points] or [0.])
        if outside > STILL_TOLERANCE:
            raise ValueError('turning %s moves points outside the ranges by %.6g' % (path, outside))
        record['probes'].append({'bone': path, 'degrees': PROBE_DEGREES, 'largest_move_in_range': within,
                                 'points_moved': sum(m > STILL_TOLERANCE for m in moves), 'largest_move_outside': outside})
    if not any(p['points_moved'] for p in record['probes']):
        raise ValueError('turning the new chains moves no point: the ranges hold no point near them')
    return record


def _edit(hou, spec, out):
    from hip_edit import file_writers
    if 'frame' in spec:
        hou.setFrame(spec['frame'])
    writers = file_writers(hou)
    if writers:
        raise ValueError('not opened for cooking: these nodes write files when cooked: ' + ', '.join(writers[:8]))
    capture, net = hou.node(spec['capture']), hou.node(spec['rig'])
    if capture is None or capture.type().category() != hou.sopNodeTypeCategory():
        raise ValueError('capture: %s is not a SOP of this file (hip_inspect_job lists the nodes)' % spec['capture'])
    if net is None or net.childTypeCategory() != hou.objNodeTypeCategory():
        raise ValueError('rig: %s is not an object network of this file' % spec['rig'])
    if capture.isInsideLockedHDA() or not capture.parent().isEditable() or net.isInsideLockedHDA() or not net.isEditable():
        raise ValueError('capture and rig must lie outside locked assets')
    for chain in spec['chains']:
        parent = net.node(chain['parent'])
        if parent is None or parent.type().category() != hou.objNodeTypeCategory():
            raise ValueError('chains: %s has no object %s' % (spec['rig'], chain['parent']))
    geo = _cook(capture)
    if len(geo.iterPoints()) > MAX_POINTS:
        raise ValueError('%s has more than %d points' % (spec['capture'], MAX_POINTS))
    table = _table(geo, spec['capture'])
    root = _root(geo, capture)
    before = {'state': _state(hou), 'table': table, 'pairs': _pairs(geo, len(table[0]))}
    gap = max(_moved(geo.pointFloatAttribValues('P'), _deformed(capture, capture)) or [0.])
    if gap > REST_TOLERANCE:
        raise ValueError('the rig is not in its capture pose at frame %g: the skin moves by %.6g there; give frame, a frame at which it '
                         'is' % (hou.frame(), gap))
    bones = _add_bones(hou, net, spec['chains'])
    before['bones'] = [node.path() for node, _ in bones]
    first = {}
    for node, bone in bones:
        first.setdefault(bone['chain'], node.path())
    before['roots'] = [first[c] for c in sorted(first)]
    paths, data = _new_regions(capture, root, bones)
    unpack = capture.createOutputNode('captureattribunpack')
    loose = _cook(unpack).freeze()
    unpack.destroy()
    owners = {}
    for k, path in enumerate(table[0]):
        node = _region_node(root, path)
        if node is not None:
            owners.setdefault(node.path(), k)
    flat = list(loose.floatListAttribValue('boneCapture_pCaptData'))
    loose.setGlobalAttribValue('boneCapture_pCaptPath', list(loose.stringListAttribValue('boneCapture_pCaptPath')) + paths)
    loose.setGlobalAttribValue('boneCapture_pCaptData', flat + [v for row in data for v in row])
    points, ranges = _reweight(loose, geo, capture.parent().worldTransform(), spec, bones, owners, len(table[0]))
    pack, made, readers = _insert(hou, capture, loose, points, out)
    before['pack'] = pack.path()
    others = sorted(set(n.path() for n in capture.dependents()) - set(made) - set(readers) - set([capture.parent().path()]))
    report = {'bones': [{'path': node.path(), 'parent': node.inputs()[0].path(), 'head': b['head'], 'tail': b['tail'], 'chain': b['chain']}
                        for node, b in bones],
              'nodes_added': made, 'now_read_the_new_capture': readers, 'still_refer_to_the_old_capture': others[:32], 'ranges': ranges,
              'frame': hou.frame()}
    return before, points, report


def rig_hip(hou, cwd, out, request):
    from hip_library import copy_checked
    path, digest, reasons = copy_checked(cwd, request)
    head = {'version': 1, 'file': request['file'], 'sha256': digest}
    hou.hipFile.load(path, suppress_save_prompt=True, ignore_load_warnings=True)
    try:
        before, points, report = _edit(hou, request, out)
        _check(hou, before, request, points)
        saved = os.path.join(out, saved_name(request['file']))
        hou.hipFile.save(saved)
        hou.hipFile.load(saved, suppress_save_prompt=True, ignore_load_warnings=True)
        if 'frame' in request:
            hou.setFrame(request['frame'])
        report['checks'] = _check(hou, before, request, points)
    except (ValueError, hou.Error) as error:
        _write_report(out, REPORT, dict(head, refused=str(error)[:600]))
        return None
    report.update(head, approval_reasons=reasons, saved={'file': os.path.basename(saved), 'sha256': _sha(saved), 'reopened_and_checked': True})
    _write_report(out, REPORT, report)
    return report


# ---- parent, after the worker -------------------------------------------------------------------------------------

def finish_rig(run, args):
    from hip_library import FOLDER, MAX_REPORT_BYTES, source_name
    out = os.path.join(str(run), 'artifacts')
    path = os.path.join(out, REPORT)
    if os.path.getsize(path) > MAX_REPORT_BYTES:
        raise ValueError('HIP rig report too large')
    with io.open(path, encoding='utf-8') as handle:
        report = json.load(handle)
    if report.get('version') != 1 or report.get('file') != args['file']:
        raise ValueError('Malformed HIP rig report')
    if _sha(os.path.join(str(run), FOLDER, source_name(args['file']))) != report['sha256']:
        raise ValueError('HIP copy changed during the edit')
    if 'refused' in report:
        raise ValueError('Edit refused, no result to use: ' + str(report['refused'])[:600])
    if _sha(os.path.join(out, saved_name(args['file']))) != report['saved']['sha256']:
        raise ValueError('Saved HIP differs from the report')
    wanted = [b['name'] for chain in args['chains'] for b in chain['bones']]
    checks = report.get('checks') or {}
    if len(report['bones']) != len(wanted) or len(report['ranges']) != len(args['weights']) or len(checks.get('probes') or []) != len(args['chains']):
        raise ValueError('HIP rig report does not match the request')
    if (checks.get('weights') or {}).get('outside_unchanged') is not True or not checks.get('rest_max_error', 1.) <= REST_TOLERANCE:
        raise ValueError('the edited rig was not checked')
    report['note'] = ('artifacts/%s is the edited copy; the original file is unchanged. The new weights and the region table live in the '
                      'locked node mcp_chain_weights; nodes before the named capture SOP stay live for every other point, but if the '
                      'capture regions themselves are changed there, run this job again.' % saved_name(args['file']))
    return report
