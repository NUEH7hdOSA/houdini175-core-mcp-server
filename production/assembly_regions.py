"""assembly_job: give every skinned part the same capture region table.

Skinned files written from one skeleton often capture only the bones that carry weights (a sword on the hand bone,
a helmet on the head bone), so their boneCapture tables differ. The worker needs one table for the whole rig (the
calibration, the renewed capture transforms and the export all follow it). Before anything is built, each skinned
part whose table differs is rewritten: its regions are matched by bone name to one table (the first skinned part's
regions in their order, then each region the other parts add, in part order), point weights move to the new region
numbers, and regions a part did not have get the capture data of the first part that has them. The weights stay the
same (bone, weight) pairs, which is checked after the rewrite. The first part's region numbers never change.

Python 2.7 (worker); the planning functions are plain Python.
"""
import os

FOLDER = 'aligned'


def union_names(tables):
    """One region name list: the first table's order, then the names each later table adds, in order."""
    names = []
    for table in tables:
        for name in table:
            if name not in names:
                names.append(name)
    return names


def remap(table, names):
    """Old region index -> new index for a table whose names are all in names."""
    position = dict((n, k) for k, n in enumerate(names))
    return [position[n] for n in table]


def region_stride(paths, data):
    """Floats per region in pCaptData (Houdini writes 20); ValueError when the data does not divide evenly."""
    if not paths or len(data) % len(paths):
        raise ValueError('capture data of %d floats does not fit %d regions' % (len(data), len(paths)))
    return len(data) // len(paths)


def aligned_table(names, sources):
    """(paths, data) for names; sources is [(paths, data, names)] of each part, the first that has a name wins."""
    paths, data, stride = [], [], None
    for name in names:
        for part_paths, part_data, part_names in sources:
            if name in part_names:
                step = region_stride(part_paths, part_data)
                if stride is None:
                    stride = step
                elif step != stride:
                    raise ValueError('skinned parts store %d and %d capture floats per region' % (stride, step))
                k = part_names.index(name)
                paths.append(part_paths[k])
                data.extend(part_data[k * step:(k + 1) * step])
                break
    return paths, data


def align_parts(hou, spec, out, parts_folder):
    """Worker: rewrite the skinned parts whose region table differs into artifacts/aligned/<id>.bgeo.sc (and point
    part['folder'] at it). Returns None when every table already matches, else the report."""
    from assembly_rig import capture_regions
    skinned = [p for p in spec['parts'] if p['skin']]
    if len(skinned) < 2:
        return None
    loaded = []
    for part in skinned:
        geo = hou.Geometry()
        geo.loadFromFile(os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc').replace('\\', '/'))
        try:
            loaded.append((part, [r[0] for r in capture_regions(geo)]))
        except ValueError as error:
            raise ValueError('part %s: %s' % (part['id'], error))
    names = union_names([t for _, t in loaded])
    if all(t == names for _, t in loaded):
        return None
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    unpacked = [(part, table, _unpacked(hou, os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc')))
                for part, table in loaded]
    sources = [(list(g.stringListAttribValue('boneCapture_pCaptPath')), list(g.floatListAttribValue('boneCapture_pCaptData')),
                table) for _, table, g in unpacked]
    paths, data = aligned_table(names, sources)
    report = {'regions': len(names), 'parts': {}}
    for part, table, geo in unpacked:
        if table == names:
            report['parts'][part['id']] = {'rewritten': False, 'regions': len(table)}
            continue
        source = os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc')
        target = os.path.join(folder, part['id'] + '.bgeo.sc')
        _rewrite(hou, geo, remap(table, names), paths, data, source, target, part['id'])
        part['folder'] = FOLDER
        report['parts'][part['id']] = {'rewritten': True, 'regions': len(table), 'added_regions': len(names) - len(table)}
    return report


def _unpacked(hou, path):
    obj = hou.node('/obj').createNode('geo', 'align_probe', run_init_scripts=False)
    try:
        load = obj.createNode('file')
        load.parm('file').set(path.replace('\\', '/'))
        unpack = load.createOutputNode('captureattribunpack')
        unpack.cook(force=True)
        if unpack.errors():
            raise ValueError('capture could not be unpacked: %s' % ' '.join(unpack.errors())[:200])
        return unpack.geometry().freeze()
    finally:
        obj.destroy()


def _pairs(geo, names):
    """Per point sorted (bone name, weight) pairs of a packed geometry."""
    from assembly_rig import weights, capture_regions
    regions = [r[0] for r in capture_regions(geo)] if names is None else names
    pairs, _ = weights(geo, len(regions))
    return [sorted((regions[r], w) for r, w in point) for point in pairs]


def _rewrite(hou, geo, mapping, paths, data, source, target, label):
    original = hou.Geometry()
    original.loadFromFile(source.replace('\\', '/'))
    before = _pairs(original, None)
    for point in geo.points():
        regions = point.intListAttribValue('boneCapture_index')
        point.setAttribValue('boneCapture_index', [mapping[r] if r >= 0 else r for r in regions])
    geo.setGlobalAttribValue('boneCapture_pCaptPath', paths)
    geo.setGlobalAttribValue('boneCapture_pCaptData', data)
    temp = target[:-len('.bgeo.sc')] + '_unpacked.bgeo.sc'
    geo.saveToFile(temp.replace('\\', '/'))
    obj = hou.node('/obj').createNode('geo', 'align_' + label, run_init_scripts=False)
    try:
        load = obj.createNode('file')
        load.parm('file').set(temp.replace('\\', '/'))
        pack = load.createOutputNode('captureattribpack')
        pack.cook(force=True)
        if pack.errors():
            raise ValueError('part %s capture could not be packed: %s' % (label, ' '.join(pack.errors())[:200]))
        pack.geometry().saveToFile(target.replace('\\', '/'))
    finally:
        obj.destroy()
        os.remove(temp)
    check = hou.Geometry()
    check.loadFromFile(target.replace('\\', '/'))
    if _pairs(check, None) != before:
        raise ValueError('part %s: aligning the capture regions changed its weights' % label)
