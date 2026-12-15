"""Worker side of assembly_job rigs (Houdini 17.5): bones from the captured regions, Bone Deform, and checks.

The skinned geometry keeps its own boneCapture weights. Each region path is "<bone>/cregion 0" relative to the
capture root "../..", so bones and skinned part objects live together in /obj/Rig (a skinned object beside the Rig
network deforms wrongly without any error). Bones are placed from the skeleton (head, -Z towards the tail, length
|tail - head|) with default cregions, the layout Houdini's capture tools write; without a skeleton file each bone is
placed from its region's capture transform using a probed default region. The checks: the rest pose error, the weights (sums, influences, hash) and, for an
optional test pose, Houdini's deformed points against linear blend skinning computed here from the same weights.

Python 2.7 (worker).
"""
import hashlib
import re
import struct

REST_TOLERANCE = 1e-4
POSE_TOLERANCE = 1e-3
SAMPLE = 4000


REGION = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)/cregion( [0-9]+)?\Z')


def capture_regions(geo):
    """[(bone node name, capture 4x4 as 16 floats)] from the boneCapture property table, in region order.

    Accepted layout: region paths "<bone>/cregion" or "<bone>/cregion N" relative to a capture root of "../.." (or
    none), the layout Houdini writes when the bones and the skinned object share one network."""
    attrib = geo.findPointAttrib('boneCapture')
    if attrib is None:
        raise ValueError('skinned part has no boneCapture attribute')
    root = geo.findGlobalAttrib('pCaptSkelRoot')
    if root is not None and geo.attribValue('pCaptSkelRoot') not in ('', '../..'):
        raise ValueError('capture root is %r; only "../.." (bones beside the skinned object) is supported'
                         % geo.attribValue('pCaptSkelRoot'))
    tables = attrib.indexPairPropertyTables()
    if len(tables) != 1:
        raise ValueError('boneCapture needs exactly one property table')
    table = tables[0]
    regions = []
    for row in range(table.numIndices()):
        path = table.stringPropertyValueAtIndex('pCaptPath', row)
        match = REGION.match(path)
        if not match:
            raise ValueError('capture region %r is not "<bone>/cregion" or "<bone>/cregion N"' % path)
        data = table.floatListPropertyValueAtIndex('pCaptData', row)
        if len(data) < 16:
            raise ValueError('capture region %r has no 4x4 capture transform' % path)
        regions.append((match.group(1), tuple(data[:16])))
    if len(set(r[0] for r in regions)) != len(regions):
        raise ValueError('a bone has more than one capture region; one region per bone is supported')
    return regions


def weights(geo, region_count):
    """(per-point [(region, weight)], summary) from the boneCapture index pairs."""
    attrib = geo.findPointAttrib('boneCapture')
    size = attrib.size()
    flat = geo.pointFloatAttribValues('boneCapture')
    pairs, sums, most = [], [], 0
    digest = hashlib.sha256()
    for start in range(0, len(flat), size):
        chunk = flat[start:start + size]
        found = [(int(chunk[i]), chunk[i + 1]) for i in range(0, size, 2) if chunk[i] >= 0 and chunk[i + 1] != 0]
        for region, weight in found:
            if region >= region_count or weight < 0:
                raise ValueError('boneCapture names an unknown region or a negative weight')
        pairs.append(found)
        sums.append(sum(w for _, w in found))
        most = max(most, len(found))
        digest.update(struct.pack('<%df' % len(chunk), *chunk))
    return pairs, {'points': len(pairs), 'max_influences': most, 'min_sum': min(sums) if sums else 0.,
                   'max_sum': max(sums) if sums else 0., 'sha256': digest.hexdigest()}


def _bone_world(hou, bone):
    """Bone world transform from the skeleton: at the head, its -Z axis pointing to the tail (Houdini bones)."""
    head = hou.Vector3(bone['head'])
    direction = hou.Vector3(bone['tail']) - head
    rotate = hou.hmath.identityTransform()
    if direction.length() > 1e-9:
        rotate = hou.Vector3((0., 0., -1.)).matrixToRotateTo(direction.normalized())
    return rotate * hou.hmath.buildTranslate(head)


def build_bones(hou, rig_net, skeleton, regions):
    """Bones in parent-first order under rig_net, each at its skeleton head with -Z towards the tail and length
    |tail - head|, cregions left at their defaults (the layout Houdini's own capture tools write). Whether these bones
    fit the geometry's capture transforms is checked afterwards by the rest-pose deformation."""
    captured = dict(regions)
    missing = sorted(set(captured) - set(b['id'] for b in skeleton))
    if missing:
        raise ValueError('capture regions name bones missing from the skeleton: ' + ', '.join(missing[:8]))
    nodes = {}
    for bone in skeleton:
        node = rig_net.createNode('bone', bone['id'])
        if bone['parent'] is not None:
            node.setFirstInput(nodes[bone['parent']])
        length = sum((t - h) ** 2 for t, h in zip(bone['tail'], bone['head'])) ** .5
        node.parm('length').set(max(length, 1e-4))
        target = bone.get('world') or _bone_world(hou, bone)
        node.setWorldTransform(target)
        if not node.worldTransform().isAlmostEqual(target, 1e-5):
            raise ValueError('bone %s could not be placed at its skeleton head' % bone['id'])
        nodes[bone['id']] = node
    return nodes


def _probe_capture(hou, net, length):
    """Capture transform Houdini writes for a default region of a bone of this length at the origin."""
    bone = net.createNode('bone', 'zz_probe_bone')
    bone.parm('length').set(length)
    geo = net.createNode('geo', 'zz_probe_geo', run_init_scripts=False)
    sphere = geo.createNode('sphere')
    capture = geo.createNode('captureproximity')
    capture.setFirstInput(sphere)
    capture.parm('rootpath').set('')
    capture.parm('extraregions').set(bone.path() + '/cregion')
    try:
        capture.cook(force=True)
        table = capture.geometry().findPointAttrib('boneCapture').indexPairPropertyTables()[0]
        return hou.Matrix4(tuple(table.floatListPropertyValueAtIndex('pCaptData', 0)[:16]))
    finally:
        geo.destroy()
        bone.destroy()


def skeleton_from_regions(hou, net, regions):
    """Without a skeleton file: one root bone per capture region, placed and sized so that its default region is the
    region the geometry was captured with (probed with Capture Proximity; the rest check confirms it)."""
    one = _probe_capture(hou, net, 1.).inverted()
    two = _probe_capture(hou, net, 2.).inverted()
    axis = max(range(3), key=lambda i: abs(two.extractScales()[i] - one.extractScales()[i]))
    s1, s2 = one.extractScales()[axis], two.extractScales()[axis]
    out = []
    for name, capture in regions:
        target = hou.Matrix4(capture).inverted()
        length = min(max(1. + (target.extractScales()[axis] - s1) / (s2 - s1), 1e-4), 1000.)
        local = _probe_capture(hou, net, length).inverted()
        world = local.inverted() * target
        head = list(world.extractTranslates())
        tip = hou.Vector3((0., 0., -length)) * world
        out.append({'id': name, 'name': name, 'parent': None, 'head': head, 'tail': list(tip), 'basis': None,
                    'world': world})
    return out


def region_offsets(skeleton, regions, hou):
    """Largest distance between a capture region centre and its bone head (information only)."""
    heads = dict((b['id'], b['head']) for b in skeleton)
    worst = 0.
    for name, capture in regions:
        centre = hou.Matrix4(capture).inverted().extractTranslates()
        worst = max(worst, sum((a - b) ** 2 for a, b in zip(centre, heads[name])) ** .5)
    return worst


def deform_error(source, deformed, pairs=None, matrices=None):
    """Largest distance between deformed points and the expected ones (the source, or skinning by matrices)."""
    a = source.pointFloatAttribValues('P')
    b = deformed.pointFloatAttribValues('P')
    if len(a) != len(b):
        raise ValueError('Bone Deform changed the point count')
    count = len(a) // 3
    step = max(1, count // SAMPLE) if matrices is not None else 1
    worst = 0.
    for i in range(0, count, step):
        x, y, z = a[3 * i:3 * i + 3]
        if matrices is not None:
            total = sum(w for _, w in pairs[i]) or 1.
            ex = ey = ez = 0.
            for region, w in pairs[i]:
                m = matrices[region]
                ex += w / total * (x * m[0] + y * m[4] + z * m[8] + m[12])
                ey += w / total * (x * m[1] + y * m[5] + z * m[9] + m[13])
                ez += w / total * (x * m[2] + y * m[6] + z * m[10] + m[14])
            x, y, z = (ex, ey, ez) if pairs[i] else (x, y, z)
        d = ((b[3 * i] - x) ** 2 + (b[3 * i + 1] - y) ** 2 + (b[3 * i + 2] - z) ** 2) ** .5
        worst = max(worst, d)
    return worst


def skin_matrices(regions, rest, nodes):
    """Per region: rest bone world inverse times the bone's current world, as 16 floats (row vectors).

    capture * region-local * bone-world reduces to this, because capture is the inverse of the rest region world."""
    return [(rest[bone].inverted() * nodes[bone].worldTransform()).asTuple() for bone, _ in regions]
