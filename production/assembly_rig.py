"""Worker side of assembly_job rigs (Houdini 17.5): bones from the captured regions, Bone Deform, and checks.

The skinned geometry keeps its own boneCapture weights. Each region path is "<bone>/cregion 0" relative to the
capture root "../..", so bones and skinned part objects live together in /obj/Rig (a skinned object beside the Rig
network deforms wrongly without any error). Bones are placed from the skeleton (head, -Z towards the tail, the roll
from its basis when the basis can be read, length |tail - head|) with default cregions; without a skeleton file each
bone is placed from its region's capture transform using a probed default region, which only works for regions that
were left at their defaults.

The capture transforms are then renewed: Capture Proximity measures the default regions of the bones just built (a
calibration geometry in the Rig network, regions in the part's table order) and fixed SOPs copy those transforms into
each part (Capture Attribute Unpack, Attribute Copy of the detail attributes, Capture Attribute Pack) before Bone
Deform. The weights (region index and weight pairs) are kept and checked by hash. With renewed transforms a point
moves by its bones' motion from the rest pose (rest world inverse times current world), whatever region shapes or
bone rolls the geometry was first captured with. The checks: the rest pose error, the weights (sums, influences, hash,
unchanged by the renewal), how far the original capture transforms were from the built bones (information, and a
refusal without a skeleton file), and, for an optional test pose, Houdini's deformed points against linear blend
skinning computed here from the same weights.

Python 2.7 (worker).
"""
import hashlib
import math
import re
import struct

REST_TOLERANCE = 1e-4
POSE_TOLERANCE = 1e-3
SAMPLE = 4000


REGION = re.compile(r'^([A-Za-z_][A-Za-z0-9_]*)/cregion( [0-9]+)?\Z')
CALIBRATION = 'capture_calibration'
RENEWED_ATTRIBUTES = 'boneCapture_pCaptPath boneCapture_pCaptData pCaptSkelRoot pCaptFrame'
BASIS_TOLERANCE = 1e-3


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
    """(per-point [(region, weight)], summary) from the boneCapture index pairs.

    sha256 is over the raw floats; pairs_sha256 over each point's (region, weight) pairs sorted by region, so it
    does not change when Capture Attribute Pack trims unused (-1) slots or reorders a point's pairs."""
    attrib = geo.findPointAttrib('boneCapture')
    size = attrib.size()
    flat = geo.pointFloatAttribValues('boneCapture')
    pairs, sums, most = [], [], 0
    digest, paired = hashlib.sha256(), hashlib.sha256()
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
        paired.update(struct.pack('<i', len(found)))
        for region, weight in sorted(found):
            paired.update(struct.pack('<if', region, weight))
    return pairs, {'points': len(pairs), 'max_influences': most, 'min_sum': min(sums) if sums else 0.,
                   'max_sum': max(sums) if sums else 0., 'sha256': digest.hexdigest(), 'pairs_sha256': paired.hexdigest()}


def region_names(paths):
    """Bone node names of region paths "<bone>/cregion" or "<bone>/cregion N"."""
    return [REGION.match(p).group(1) for p in paths]


def calibration_orders(names):
    """Orders to try for Capture Proximity's extraregions so that its table follows names (17.5.460 writes the
    regions in reverse order; the result is compared, so a different order is only tried, never assumed)."""
    return [list(reversed(names)), list(names)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(a):
    n = _dot(a, a) ** .5
    return [x / n for x in a] if n > 1e-12 else None


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def bone_axes(head, tail, basis):
    """(rows X, Y, Z of a Houdini bone frame, how the basis was read) or (None, why it was not used).

    The basis is a 3x3 rotation read as rows or as columns; one of its axes must follow the bone (head to tail). The
    first of the other two axes becomes the bone's X (its roll) and -Z points to the tail. Not used when the basis is
    missing or not a rotation, when no axis follows the bone, or when rows and columns would give different rolls."""
    if basis is None:
        return None, 'no basis'
    direction = _unit([t - h for t, h in zip(tail, head)])
    if direction is None:
        return None, 'zero length'
    rows = [[float(x) for x in row] for row in basis]
    if any(abs(_dot(rows[i], rows[j]) - (1. if i == j else 0.)) > BASIS_TOLERANCE for i in range(3) for j in range(3)):
        return None, 'basis is not a rotation'
    columns = [[rows[j][i] for j in range(3)] for i in range(3)]
    found = []
    for label, axes in (('rows', rows), ('columns', columns)):
        along = [k for k in range(3) if abs(_dot(axes[k], direction)) > 1. - BASIS_TOLERANCE]
        if len(along) == 1:
            other = axes[[j for j in range(3) if j != along[0]][0]]
            found.append((label, _unit([o - _dot(other, direction) * d for o, d in zip(other, direction)])))
    if not found:
        return None, 'no basis axis follows the bone'
    if len(found) == 2 and _dot(found[0][1], found[1][1]) < 1. - BASIS_TOLERANCE:
        return None, 'rows and columns give different rolls'
    z = [-d for d in direction]
    x = found[0][1]
    return [x, _cross(z, x), z], found[0][0] if len(found) == 1 else 'rows or columns'


def _bone_world(hou, bone):
    """Bone world transform from the skeleton: at the head, its -Z axis pointing to the tail (Houdini bones), rolled
    to the basis axes when bone_axes could read them."""
    if bone.get('axes'):
        rows = [tuple(a) + (0.,) for a in bone['axes']] + [tuple(bone['head']) + (1.,)]
        return hou.Matrix4(tuple(rows))
    head = hou.Vector3(bone['head'])
    direction = hou.Vector3(bone['tail']) - head
    rotate = hou.hmath.identityTransform()
    if direction.length() > 1e-9:
        rotate = hou.Vector3((0., 0., -1.)).matrixToRotateTo(direction.normalized())
    return rotate * hou.hmath.buildTranslate(head)


def build_bones(hou, rig_net, skeleton, regions, declared=None):
    """Bones in parent-first order under rig_net, each at its skeleton head with -Z towards the tail and length
    |tail - head|, cregions left at their defaults (the layout Houdini's own capture tools write). Whether these bones
    fit the geometry's capture transforms is checked afterwards by the rest-pose deformation.

    Returns (nodes, basis summary): how many bones took their roll from a basis and why others did not."""
    captured = dict(regions)
    missing = sorted(set(captured) - set(b['id'] for b in skeleton))
    if missing:
        raise ValueError('capture regions name bones missing from the skeleton: ' + ', '.join(missing[:8]))
    rolls, basis = skeleton_rolls(skeleton, declared)
    nodes = {}
    for bone in skeleton:
        if bone['id'] in rolls:
            bone = dict(bone, axes=rolls[bone['id']])
        node = rig_net.createNode('bone', bone['id'])
        if bone['parent'] is not None:
            node.setFirstInput(nodes[bone['parent']])
        length = sum((t - h) ** 2 for t, h in zip(bone['tail'], bone['head'])) ** .5
        node.parm('length').set(max(length, 1e-4))
        target = bone.get('world') or _bone_world(hou, bone)
        node.setWorldTransform(target)
        if not node.worldTransform().isAlmostEqual(target, 1e-5):
            if bone.get('world'):
                raise ValueError('bone %s could not be placed from its capture region: without a skeleton file only '
                                 'capture regions left at their defaults can be used; give a skeleton file' % bone['id'])
            raise ValueError('bone %s could not be placed at its skeleton head' % bone['id'])
        nodes[bone['id']] = node
    return nodes, basis


def declared_axes(head, tail, basis, declared):
    """(rows X, Y, Z of a Houdini bone frame, angle in degrees between the declared along axis and the bone) or
    (None, why): the basis read as declared (rig.basis); the bone still points -Z to its tail, and its X is the first
    other declared axis (the next one when that is within 25 degrees of the bone) made perpendicular to the bone."""
    from assembly_joints import declared_axis
    direction = _unit([t - h for t, h in zip(tail, head)])
    if direction is None:
        return None, 'zero length'
    rows = [[float(x) for x in row] for row in basis]
    if any(abs(_dot(rows[i], rows[j]) - (1. if i == j else 0.)) > BASIS_TOLERANCE for i in range(3) for j in range(3)):
        return None, 'basis is not a rotation'
    axes = rows if declared['read_as'] == 'rows' else [[rows[j][i] for j in range(3)] for i in range(3)]
    along, sign = declared_axis(declared)
    angle = math.degrees(math.acos(max(-1., min(1., sign * _dot(axes[along], direction)))))
    for k in [(along + 1) % 3, (along + 2) % 3]:
        if abs(_dot(axes[k], direction)) < math.cos(math.radians(25.)):
            x = _unit([o - _dot(axes[k], direction) * d for o, d in zip(axes[k], direction)])
            z = [-d for d in direction]
            return [x, _cross(z, x), z], angle
    return None, 'no declared axis is across the bone'


def skeleton_rolls(skeleton, declared=None):
    """({bone id: axes} from the skeleton's basis, summary). All or nothing: the basis is used only when every bone
    that has one is read the same way (all as rows or all as columns); otherwise no bone uses it, since a file whose
    basis follows another convention (parent-relative, another axis order) would give some bones wrong rolls.

    declared (rig.basis) names the reading instead: every bone with a basis takes its roll from it."""
    if declared is not None:
        return _declared_rolls(skeleton, declared)
    found, ignored = {}, {}
    for bone in skeleton:
        if bone.get('basis') is None or bone.get('world'):
            continue
        axes, how = bone_axes(bone['head'], bone['tail'], bone['basis'])
        if axes:
            found[bone['id']] = (axes, how)
        else:
            ignored[bone['id']] = how
    layouts = set(how for _, how in found.values()) - set(('rows or columns',))
    summary = {'basis_used': False, 'basis_bones': 0, 'basis_read_as': None,
               'basis_with_basis': len(found) + len(ignored)}
    if not found and not ignored:
        summary['basis_reason'] = 'no bone has a basis'
    elif ignored:
        reasons = sorted(set(ignored.values()))
        summary['basis_reason'] = ('%d of %d bones have a basis that cannot be read as a rotation with one axis along '
                                   'the bone (%s), so the basis convention is unknown and no roll was taken from it'
                                   % (len(ignored), len(found) + len(ignored), '; '.join(reasons)))
        summary['basis_ignored_examples'] = dict(sorted(ignored.items())[:8])
    elif len(layouts) > 1:
        summary['basis_reason'] = 'some bases read as rows and others as columns, so no roll was taken from them'
    else:
        summary.update(basis_used=True, basis_bones=len(found),
                       basis_read_as=layouts.pop() if layouts else 'rows or columns')
        return dict((name, axes) for name, (axes, _) in found.items()), summary
    return {}, summary


def _declared_rolls(skeleton, declared):
    found, ignored, angles = {}, {}, {}
    for bone in skeleton:
        if bone.get('basis') is None or bone.get('world') or bone.get('tail') is None:
            continue
        axes, how = declared_axes(bone['head'], bone['tail'], bone['basis'], declared)
        if axes:
            found[bone['id']] = axes
            angles[bone['id']] = round(how, 4)
        else:
            ignored[bone['id']] = how
    off = sorted((k for k, a in angles.items() if a > 1.), key=lambda k: -angles[k])
    summary = {'basis_used': bool(found), 'basis_bones': len(found), 'basis_read_as': declared['read_as'],
               'basis_declared': dict(declared), 'basis_with_basis': len(found) + len(ignored),
               'basis_off_axis_bones': len(off), 'basis_max_along_angle_deg': max(angles.values() or [0.]),
               'basis_off_axis_examples': dict((k, angles[k]) for k in off[:8])}
    if ignored:
        summary['basis_ignored_examples'] = dict(sorted(ignored.items())[:8])
        summary['basis_reason'] = '%d bones kept their default roll: %s' % (len(ignored), '; '.join(sorted(set(ignored.values()))))
    elif not found:
        summary['basis_reason'] = 'no bone has a basis'
    return found, summary


def build_calibration(hou, rig_net, paths):
    """The Capture Attribute Unpack node of a geometry in rig_net that holds Houdini's own capture of the built bones'
    default regions, its regions in the order of paths (the part's table)."""
    names = region_names(paths)
    geo = rig_net.createNode('geo', CALIBRATION, run_init_scripts=False)
    geo.setDisplayFlag(False)
    sphere = geo.createNode('sphere', 'surface')
    capture = sphere.createOutputNode('captureproximity', 'default_regions')
    capture.parm('rootpath').set('')
    unpack = capture.createOutputNode('captureattribunpack', 'regions')
    for order in calibration_orders(names):
        capture.parm('extraregions').set(' '.join(rig_net.node(n).path() + '/cregion' for n in order))
        unpack.cook(force=True)
        if not unpack.errors() and region_names(unpack.geometry().stringListAttribValue('boneCapture_pCaptPath')) == names:
            return unpack
    raise ValueError('Capture Proximity did not give the regions in the order of the part, so the capture transforms '
                     'could not be renewed')


def renew_capture(obj, last, calibration_path):
    """Fixed SOPs in a part object: unpack its capture, copy the calibration's detail attributes (paths, transforms,
    root, frame), pack again; the point index and weight pairs are untouched. Returns the pack node."""
    unpack = obj.createNode('captureattribunpack', 'capture_unpack')
    unpack.setFirstInput(last)
    calibration = obj.createNode('object_merge', 'default_regions')
    calibration.parm('objpath1').set(calibration_path)
    renew = obj.createNode('attribcopy', 'renew_capture')
    renew.setInput(0, unpack)
    renew.setInput(1, calibration)
    renew.parm('class').set('detail')
    renew.parm('attrib').set('otherattrib')
    renew.parm('attribname').set(RENEWED_ATTRIBUTES)
    pack = obj.createNode('captureattribpack', 'capture_pack')
    pack.setFirstInput(renew)
    return pack


def capture_change(hou, original, renewed):
    """Per region: original capture times the inverse of the renewed one, as 16 floats (row vectors). Skinning the
    rest positions by these gives where the ORIGINAL capture transforms would have put them with the built bones."""
    return [(hou.Matrix4(a) * hou.Matrix4(b).inverted()).asTuple() for (_, a), (_, b) in zip(original, renewed)]


def region_bone_distance(skeleton, regions, hou):
    """(largest distance from an original region centre to its bone segment, that bone, its length)."""
    bones = dict((b['id'], b) for b in skeleton)
    worst = (0., None, 0.)
    for name, capture in regions:
        centre = list(hou.Matrix4(capture).inverted().extractTranslates())
        head, tail = bones[name]['head'], bones[name]['tail']
        axis = [t - h for t, h in zip(tail, head)]
        length = _dot(axis, axis) ** .5
        s = min(max(_dot([c - h for c, h in zip(centre, head)], axis) / (length * length), 0.), 1.) if length > 1e-12 else 0.
        near = [h + s * a for h, a in zip(head, axis)]
        d = sum((c - n) ** 2 for c, n in zip(centre, near)) ** .5
        if d > worst[0]:
            worst = (d, name, length)
    return worst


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


def region_paths(geo):
    """The boneCapture region path strings, in table order."""
    table = geo.findPointAttrib('boneCapture').indexPairPropertyTables()[0]
    return [table.stringPropertyValueAtIndex('pCaptPath', row) for row in range(table.numIndices())]
