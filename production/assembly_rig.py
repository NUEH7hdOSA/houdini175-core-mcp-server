"""Worker side of assembly_job rigs (Houdini 17.5): bones from the captured regions, Bone Deform, and checks.

The skinned geometry keeps its own boneCapture weights. Each region path is "<bone>/cregion 0" relative to the
capture root "../..", so bones and skinned part objects live together in /obj/Rig. Bones are placed from the skeleton
(head, -Z towards the tail); each capture region (cregion, which carries the region's own non-uniform scale and offset)
is placed so that its world transform is the inverse of its capture transform (pCaptData), so the rest pose leaves
every point in place. The checks: the rest pose error, the weights (sums, influences, hash) and, for an
optional test pose, Houdini's deformed points against linear blend skinning computed here from the same weights.

Python 2.7 (worker).
"""
import hashlib
import struct

REST_TOLERANCE = 1e-4
POSE_TOLERANCE = 1e-3
SAMPLE = 4000


def capture_regions(geo):
    """[(bone, capture 4x4 as 16 floats)] from the boneCapture property table, in region order."""
    attrib = geo.findPointAttrib('boneCapture')
    if attrib is None:
        raise ValueError('skinned part has no boneCapture attribute')
    tables = attrib.indexPairPropertyTables()
    if len(tables) != 1:
        raise ValueError('boneCapture needs exactly one property table')
    table = tables[0]
    regions = []
    for row in range(table.numIndices()):
        path = table.stringPropertyValueAtIndex('pCaptPath', row)
        if not path.endswith('/cregion 0') or '/' in path[:-len('/cregion 0')]:
            raise ValueError('capture region %r is not "<bone>/cregion 0"' % path)
        data = table.floatListPropertyValueAtIndex('pCaptData', row)
        regions.append((path[:-len('/cregion 0')], tuple(data[:16])))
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
        rows = hou.Vector3((0., 0., -1.)).matrixToRotateTo(direction.normalized()).asTupleOfTuples()
        rotate = hou.Matrix4(tuple(tuple(row) + (0.,) for row in rows) + ((0., 0., 0., 1.),))
    return rotate * hou.hmath.buildTranslate(head)


def build_bones(hou, rig_net, skeleton, regions):
    """Bones in parent-first order under rig_net, placed from the skeleton; each captured bone's region is set so
    that its world transform is the inverse of the capture transform (pCaptData), which keeps the rest pose."""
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
        target = _bone_world(hou, bone)
        node.setWorldTransform(target)
        if not node.worldTransform().isAlmostEqual(target, 1e-5):
            raise ValueError('bone %s could not be placed at its skeleton head' % bone['id'])
        nodes[bone['id']] = node
    for name, capture in regions:
        region = nodes[name].node('cregion')
        if region is None:
            raise ValueError('bone %s has no cregion' % name)
        for parm in region.parms():
            parm.deleteAllKeyframes()
        target = hou.Matrix4(capture).inverted()
        region.setWorldTransform(target)
        if not region.worldTransform().isAlmostEqual(target, 1e-5):
            raise ValueError('capture region of bone %s could not be placed at its capture transform' % name)
    return nodes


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


def skin_matrices(hou, regions, nodes):
    """Per region: capture transform times the region's current world transform, as 16 floats (row vectors)."""
    out = []
    for bone, capture in regions:
        out.append((hou.Matrix4(capture) * nodes[bone].node('cregion').worldTransform()).asTuple())
    return out
