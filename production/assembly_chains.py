"""assembly_job: chains of bones added to an existing rig, and weights for them limited to part of the geometry.

rig.add_chains: [{"parent": <existing bone>, "bones": [{"name", "head", "tail"}, ...]}]. The first bone of a chain
hangs from the existing bone, each next bone from the one before; positions are in metres (the scene). The existing
bones keep their names, parents, positions and rotations: the worker checks this after the bones are built and
refuses when anything differs.

rig.chain_weights: [{"part", "group" | "names", "chains", "root_blend", "from", "max_influences"}]. Only the points of
the point group (or the points of primitives whose name is listed) get weights on the chosen chains; every other point
keeps its imported weights unchanged to the bit (checked). For a point in range: the nearest chain is found, and its
weight runs along that chain's bones (1 on a bone's middle, shared linearly with the next bone across each joint).
Over the first root_blend metres from the chain's root the chain weight rises from 0 to 1 and the rest stays on the
chain's parent bone ("from": "parent", default) or on the point's imported weights ("from": "original"). Then only
the max_influences (4 or 8) largest weights are kept and they are scaled to sum to 1.

The pure functions run under Python 2.7 (hython) and 3; apply_chains needs hou.
"""
import math
import re

MAX_ADDED_BONES = 128
MAX_CHAINS = 32
MAX_CHAIN_BONES = 32
MAX_RANGES = 32
INFLUENCES = (4, 8)
FROM = ('parent', 'original')
CHAIN_KEYS = set(('parent', 'bones'))
BONE_KEYS = set(('name', 'head', 'tail'))
RANGE_KEYS = set(('part', 'group', 'names', 'chains', 'root_blend', 'from', 'max_influences', 'weights_from', 'radius',
                  'blend_chains', 'keep_attribute'))
KEEP_TOLERANCE = 1e-6
WEIGHT_SOURCE_KEYS = set(('job', 'file', 'sha256', 'prefix'))
PREFIX = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,23}\Z')
WEIGHTS = 'weights'
POSITION_TOLERANCE = 1e-5
NEW_BONE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
GROUP = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
MIN_LENGTH = 1e-4
LIMIT = 1e4
FOLDER = 'chains'
TEXT = (str, type(u''))


def _error(where, reason, **detail):
    from input_errors import InputError
    return InputError(where, reason, **detail)


def _point(value, where):
    if not isinstance(value, list) or len(value) != 3 or any(type(v) not in (int, float) or not -LIMIT <= v <= LIMIT for v in value):
        raise _error(where, 'needs [x, y, z] in metres, each from -%g to %g' % (LIMIT, LIMIT))
    return [float(v) for v in value]


def validate_chains(value):
    """rig.add_chains -> [{parent, bones: [{name, head, tail}]}]; InputError says where."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CHAINS:
        raise _error('rig.add_chains', 'needs 1 to %d chains' % MAX_CHAINS, limit=MAX_CHAINS)
    out, names, total = [], set(), 0
    for c, chain in enumerate(value):
        here = 'rig.add_chains[%d]' % c
        if not isinstance(chain, dict) or set(chain) != CHAIN_KEYS:
            raise _error(here, 'a chain takes parent (an existing bone) and bones [{"name", "head", "tail"}, ...]')
        if not isinstance(chain['parent'], TEXT) or not 1 <= len(chain['parent']) <= 64:
            raise _error(here + '.parent', 'needs the name of an existing bone')
        bones = chain['bones']
        if not isinstance(bones, list) or not 1 <= len(bones) <= MAX_CHAIN_BONES:
            raise _error(here + '.bones', 'needs 1 to %d bones' % MAX_CHAIN_BONES, limit=MAX_CHAIN_BONES)
        made = []
        for b, bone in enumerate(bones):
            where = '%s.bones[%d]' % (here, b)
            if not isinstance(bone, dict) or set(bone) != BONE_KEYS:
                raise _error(where, 'a bone takes name, head and tail')
            if not isinstance(bone['name'], TEXT) or not NEW_BONE.match(bone['name']):
                raise _error(where + '.name', 'needs 1-64 letters, digits or _ not starting with a digit')
            if bone['name'] in names:
                raise _error(where + '.name', 'bone %s is added twice' % bone['name'])
            names.add(bone['name'])
            head, tail = _point(bone['head'], where + '.head'), _point(bone['tail'], where + '.tail')
            if _length(head, tail) < MIN_LENGTH:
                raise _error(where, 'head and tail are closer than %g m' % MIN_LENGTH)
            made.append({'name': str(bone['name']), 'head': head, 'tail': tail})
        total += len(made)
        if total > MAX_ADDED_BONES:
            raise _error('rig.add_chains', 'adds %d bones or more, at most %d' % (total, MAX_ADDED_BONES), limit=MAX_ADDED_BONES)
        out.append({'parent': chain['parent'], 'bones': made})
    return out


def validate_ranges(value, chains, skinned):
    """rig.chain_weights -> [{part, group|names, chains, root_blend, from, max_influences}]."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_RANGES:
        raise _error('rig.chain_weights', 'needs 1 to %d ranges' % MAX_RANGES, limit=MAX_RANGES)
    out = []
    for r, item in enumerate(value):
        here = 'rig.chain_weights[%d]' % r
        if not isinstance(item, dict) or set(item) - RANGE_KEYS or 'part' not in item or \
                len([k for k in ('group', 'names') if k in item]) != 1:
            raise _error(here, 'takes part, group (a point group) or names (primitive name values), and optional chains, '
                         'root_blend, from, max_influences')
        if item['part'] not in skinned:
            raise _error(here + '.part', 'needs the id of a part with skin true')
        entry = {'part': str(item['part'])}
        if 'group' in item:
            if not isinstance(item['group'], TEXT) or not GROUP.match(item['group']):
                raise _error(here + '.group', 'needs a point group name (letters, digits, _)')
            entry['group'] = str(item['group'])
        else:
            names = item['names']
            if not isinstance(names, list) or not 1 <= len(names) <= 64 or len(set(names)) != len(names) or \
                    any(not isinstance(n, TEXT) or not GROUP.match(n) for n in names):
                raise _error(here + '.names', 'needs 1 to 64 different primitive name values (letters, digits, _)')
            entry['names'] = [str(n) for n in names]
        if 'weights_from' in item:
            entry['weights_from'] = _weights_source(item, here)
        picked = item.get('chains', list(range(len(chains))))
        if not isinstance(picked, list) or not picked or len(set(picked)) != len(picked) or \
                any(type(i) is not int or not 0 <= i < len(chains) for i in picked):
            raise _error(here + '.chains', 'needs indexes into rig.add_chains (0 to %d)' % (len(chains) - 1))
        entry['chains'] = picked
        blend = item.get('root_blend', 0.)
        if type(blend) not in (int, float) or not 0 <= blend <= 100:
            raise _error(here + '.root_blend', 'needs a length in metres from 0 to 100')
        entry['root_blend'] = float(blend)
        radius = item.get('radius', 0.)
        if type(radius) not in (int, float) or not 0 <= radius <= 100:
            raise _error(here + '.radius', 'needs a distance in metres from 0 (no limit) to 100')
        entry['radius'] = float(radius)
        entry['from'] = item.get('from', 'parent')
        if entry['from'] not in FROM:
            raise _error(here + '.from', 'needs parent or original')
        entry['max_influences'] = item.get('max_influences', 4)
        if entry['max_influences'] not in INFLUENCES or type(entry['max_influences']) is not int:
            raise _error(here + '.max_influences', 'needs 4 or 8')
        entry['blend_chains'] = item.get('blend_chains', False)
        if not isinstance(entry['blend_chains'], bool):
            raise _error(here + '.blend_chains', 'needs true (mix the two nearest chains by distance) or false')
        if 'keep_attribute' in item:
            if not isinstance(item['keep_attribute'], TEXT) or not GROUP.match(item['keep_attribute']):
                raise _error(here + '.keep_attribute', 'needs a float point attribute name (letters, digits, _)')
            entry['keep_attribute'] = str(item['keep_attribute'])
        if 'weights_from' in entry and (entry['blend_chains'] or 'keep_attribute' in entry):
            raise _error(here, 'blend_chains and keep_attribute work on chain weights, not with weights_from')
        out.append(entry)
    return out


def _weights_source(item, here):
    """{"job"|"file", "sha256", optional "prefix"}: an earlier job's verified geometry or a .bgeo/.bgeo.sc of the
    import folder whose points (same count and positions) carry the weights."""
    from assembly_spec import _source
    value = item['weights_from']
    if set(item) & set(('chains', 'root_blend', 'from')):
        raise _error(here, 'weights_from gives the weights itself: leave chains, root_blend and from out')
    if not isinstance(value, dict) or set(value) - WEIGHT_SOURCE_KEYS:
        raise _error(here + '.weights_from', 'takes job or file, sha256 and optional prefix')
    prefix = value.get('prefix')
    if prefix is not None and (not isinstance(prefix, TEXT) or not PREFIX.match(prefix)):
        raise _error(here + '.weights_from.prefix', 'needs 1-24 letters, digits or _ (float point attributes <prefix><bone>)')
    source = _source(dict((k, v) for k, v in value.items() if k != 'prefix'), here + '.weights_from')
    if 'file' in source and not source['file'].lower().endswith(('.bgeo', '.bgeo.sc')):
        raise _error(here + '.weights_from.file', 'needs a .bgeo or .bgeo.sc name')
    return dict(source, prefix=None if prefix is None else str(prefix))


def source_weights(geo, prefix, bones):
    """Per point {bone id: weight} from a geometry: float point attributes <prefix><bone id>, or its boneCapture when
    prefix is None. Only `bones` may be named: the bones with a capture region in the part, the added ones included."""
    if prefix is None:
        from assembly_rig import capture_regions, weights
        regions = capture_regions(geo)
        unknown = sorted(set(r[0] for r in regions) - set(bones))
        if unknown:
            raise ValueError('the weight source names bones the part has no region for: %s' % ', '.join(unknown[:8]))
        pairs, _ = weights(geo, len(regions))
        return [dict((regions[r][0], w) for r, w in point) for point in pairs]
    columns = []
    for attrib in geo.pointAttribs():
        name = attrib.name()
        if not name.startswith(prefix):
            continue
        bone = name[len(prefix):]
        if bone not in bones:
            raise ValueError('weight attribute %s names a bone the part has no region for' % name)
        if attrib.size() != 1 or attrib.dataType().name() != 'Float':
            raise ValueError('weight attribute %s is not a single float' % name)
        columns.append((bone, geo.pointFloatAttribValues(name)))
    if not columns:
        raise ValueError('the weight source has no point attribute starting with %s' % prefix)
    count = len(columns[0][1])
    return [dict((bone, values[i]) for bone, values in columns if values[i] > 0) for i in range(count)]


def same_positions(a, b):
    """Largest coordinate difference of two flat position lists of one length (ValueError otherwise)."""
    if len(a) != len(b):
        raise ValueError('the weight source has %d points, the part %d' % (len(b) // 3, len(a) // 3))
    return max([abs(x - y) for x, y in zip(a, b)] or [0.])


def chain_bones(skeleton, chains):
    """The added bones as skeleton entries (id, name, parent id, head, tail, basis None, chain index), in order;
    ValueError when a parent is not a bone of the skeleton or an added name is one already."""
    from assembly_spec import node_name
    ids = dict((b['id'], b) for b in skeleton)
    by_name = dict((b.get('name', b['id']), b['id']) for b in skeleton)
    out = []
    for c, chain in enumerate(chains):
        parent = by_name.get(chain['parent']) or (chain['parent'] if chain['parent'] in ids else None)
        if parent is None:
            raise ValueError('rig.add_chains[%d].parent: %s is not a bone of the skeleton' % (c, chain['parent']))
        for bone in chain['bones']:
            bid = node_name(bone['name'])
            if bid in ids or bone['name'] in by_name:
                raise ValueError('rig.add_chains[%d]: bone %s is already a bone of the skeleton' % (c, bone['name']))
            entry = {'id': bid, 'name': bone['name'], 'parent': parent, 'head': list(bone['head']),
                     'tail': list(bone['tail']), 'basis': None, 'chain': c}
            out.append(entry)
            ids[bid] = entry
            parent = bid
    return out


def _length(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def _project(p, head, tail):
    """(distance to the segment, parameter 0..1 along it)."""
    axis = [t - h for t, h in zip(tail, head)]
    span = sum(a * a for a in axis)
    t = min(max(sum((x - h) * a for x, h, a in zip(p, head, axis)) / span, 0.), 1.) if span > 0 else 0.
    near = [h + t * a for h, a in zip(head, axis)]
    return _length(p, near), t


def chain_weight(p, bones):
    """({bone index in the chain: weight}, distance, arc length from the chain root) for a point and a chain's bones."""
    best = None
    for k, bone in enumerate(bones):
        d, t = _project(p, bone['head'], bone['tail'])
        if best is None or d < best[0] - 1e-12:
            best = (d, k, t)
    d, k, t = best
    n = len(bones)
    if t < .5 and k > 0:
        weights = {k: .5 + t, k - 1: .5 - t}
    elif t >= .5 and k < n - 1:
        weights = {k: 1.5 - t, k + 1: t - .5}
    else:
        weights = {k: 1.}
    arc = sum(_length(b['head'], b['tail']) for b in bones[:k]) + t * _length(bones[k]['head'], bones[k]['tail'])
    return dict((i, w) for i, w in weights.items() if w > 0), d, arc


def _nearest(p, chains, two):
    """[(distance, chain index, weights, arc, regions, mix)]: the nearest chain with mix 1, or with two the two
    nearest, mixed by inverse distance (a point on one chain follows it alone; halfway between, half each)."""
    found = []
    for c, (bones, regions) in enumerate(chains):
        weights, distance, arc = chain_weight(p, bones)
        found.append((distance, c, weights, arc, regions))
    best = None
    for item in found:
        if best is None or item[0] < best[0] - 1e-12:
            best = item
    if not two or len(found) < 2:
        return [best + (1.,)]
    second = None
    for item in found:
        if item[1] != best[1] and (second is None or item[0] < second[0] - 1e-12):
            second = item
    total = best[0] + second[0]
    mix = 1. if total <= 0 else second[0] / total
    return [best + (mix,), second + (1. - mix,)]


def point_weights(p, original, chains, parent_region, entry, keep=0.):
    """New {region: weight} for one point in range. chains: [(bones, [region of each bone])] for the chosen chains;
    original: {region: weight}; parent_region: {chain index in chains: the parent bone's region}; keep: the share of
    the original weights kept (0..1, from keep_attribute): weight = keep * original + (1 - keep) * chain weights."""
    picked = _nearest(p, chains, entry.get('blend_chains'))
    distance = picked[0][0]
    # radius: full effect up to half the radius from the nearest chain, fading to the point's own weights at it
    near = min(max(2. * (entry['radius'] - distance) / entry['radius'], 0.), 1.) if entry.get('radius') else 1.
    out = {}

    def add(weights, amount):
        total = sum(weights.values())
        if amount <= 0:
            return
        if total <= 0:
            raise ValueError('a point in range has no imported weight to blend from')
        for region, w in weights.items():
            out[region] = out.get(region, 0.) + amount * w / total
    for _, c, weights, arc, regions, mix in picked:
        share = min(arc / entry['root_blend'], 1.) if entry['root_blend'] > 0 else 1.
        add(dict((regions[k], w) for k, w in weights.items()), near * share * mix)
        add(original if entry['from'] == 'original' else {parent_region[c]: 1.}, near * (1. - share) * mix)
    add(original, 1. - near)
    if keep > 0:
        for region in list(out):
            out[region] *= 1. - keep
        add(original, keep)
    return capped(out, entry['max_influences'])


def capped(weights, most):
    """The `most` largest weights (ties by region), scaled to sum to 1."""
    kept = sorted(((w, r) for r, w in weights.items() if w > 0), key=lambda x: (-x[0], x[1]))[:most]
    total = sum(w for w, _ in kept)
    return dict((r, w / total) for w, r in kept)


def _range_points(geo, entry, label):
    """Point numbers in range: the point group, a primitive group's points, or the points of named primitives."""
    if 'group' in entry:
        group = geo.findPointGroup(entry['group'])
        if group is not None:
            return set(p.number() for p in group.points())
        group = geo.findPrimGroup(entry['group'])
        if group is None:
            raise ValueError('part %s has no point or primitive group %s' % (label, entry['group']))
        prims = group.prims()
    else:
        if geo.findPrimAttrib('name') is None:
            raise ValueError('part %s has no name attribute' % label)
        wanted = set(entry['names'])
        prims = [p for p in geo.prims() if p.attribValue('name') in wanted]
        absent = wanted - set(p.attribValue('name') for p in prims)
        if absent:
            raise ValueError('part %s has no primitives named %s' % (label, ', '.join(sorted(absent)[:8])))
    return set(v.point().number() for prim in prims for v in prim.vertices())


def _named_pairs(geo):
    """Per point sorted [(region path, weight)] read from the packed capture."""
    from assembly_rig import capture_regions, weights
    regions = capture_regions(geo)
    pairs, _ = weights(geo, len(regions))
    return [sorted((regions[r][0], w) for r, w in point) for point in pairs]


def _load_sources(hou, spec, out, import_folder):
    """Worker: copy each weights_from source into artifacts/weights/<part>_<range>.bgeo.sc (SHA-256 checked) and load it."""
    import os
    from file_io import _copy, import_files
    from job_outputs import worker_source
    loaded = {}
    entries = [(r, e) for r, e in enumerate(spec['rig'].get('chain_weights', [])) if 'weights_from' in e]
    if not entries:
        return loaded
    folder = os.path.join(out, WEIGHTS)
    os.mkdir(folder)
    files = dict(import_files(import_folder)) if import_folder else {}
    for r, entry in entries:
        source = entry['weights_from']
        path = worker_source(out, source['job'], source['sha256']) if 'job' in source else files.get(source['file'])
        if not path:
            raise ValueError('chain_weights[%d]: the weight source was not found' % r)
        target = os.path.join(folder, '%s_%d.bgeo.sc' % (entry['part'], r))
        if _copy(path, target)['sha256'] != source['sha256']:
            raise ValueError('chain_weights[%d]: the weight source does not have the requested SHA-256' % r)
        geo = hou.Geometry()
        geo.loadFromFile(target.replace('\\', '/'))
        loaded[r] = geo
    return loaded


def apply_chains(hou, spec, skeleton, added, out, parts_folder, import_folder=None):
    """Worker: for every skinned part, a copy in artifacts/chains/<id>.bgeo.sc whose capture table also has the
    added bones' regions (at the end, so the existing region numbers stay) and whose points in range carry chain
    weights. Returns {part id: report}; ValueError when a range is missing, ranges overlap, or a point outside every
    range changed its weights."""
    import os
    from skinned_import import capture_data
    rig = spec['rig']
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    probed = capture_data(hou, added)
    by_id = dict((b['id'], b) for b in skeleton + added)
    chains = []
    for c in range(len(rig['add_chains'])):
        chains.append([b for b in added if b['chain'] == c])
    reports = {}
    sources = _load_sources(hou, spec, out, import_folder)
    for part in spec['parts']:
        if not part['skin']:
            continue
        source = os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc').replace('\\', '/')
        obj = hou.node('/obj').createNode('geo', 'chains_' + part['id'], run_init_scripts=False)
        try:
            load = obj.createNode('file')
            load.parm('file').set(source)
            unpack = load.createOutputNode('captureattribunpack')
            unpack.cook(force=True)
            if unpack.errors():
                raise ValueError('part %s capture could not be unpacked: %s' % (part['id'], ' '.join(unpack.errors())[:200]))
            load.cook(force=True)
            before = _named_pairs(load.geometry())
            geo = unpack.geometry().freeze()
            reports[part['id']] = _reweight(hou, geo, part, rig, chains, by_id, added, probed, load.geometry(), sources)
            temp = os.path.join(folder, '_' + part['id'] + '.bgeo.sc').replace('\\', '/')
            geo.saveToFile(temp)
            load.parm('file').set(temp)
            pack = unpack.createOutputNode('captureattribpack')
            unpack.setInput(0, load)
            pack.setFirstInput(load)
            pack.cook(force=True)
            if pack.errors():
                raise ValueError('part %s capture could not be packed: %s' % (part['id'], ' '.join(pack.errors())[:200]))
            target = os.path.join(folder, part['id'] + '.bgeo.sc')
            pack.geometry().saveToFile(target.replace('\\', '/'))
            os.remove(temp)
            check = hou.Geometry()
            check.loadFromFile(target.replace('\\', '/'))
            after = _named_pairs(check)
            _verify(part['id'], before, after, reports[part['id']])
        finally:
            obj.destroy()
    return reports


def _reweight(hou, geo, part, rig, chains, by_id, added, probed, packed, sources=None):
    """Change the unpacked capture of geo in place; the report of what changed."""
    paths = list(geo.stringListAttribValue('boneCapture_pCaptPath'))
    data = list(geo.floatListAttribValue('boneCapture_pCaptData'))
    first = len(paths)
    index = dict((p.split('/')[0], k) for k, p in enumerate(paths))
    for k, bone in enumerate(added):
        index[bone['id']] = len(paths)
        paths.append('%s/cregion 0' % bone['id'])
        data.extend(probed[20 * k:20 * k + 20])
    entries = [(r, e) for r, e in enumerate(rig.get('chain_weights', [])) if e['part'] == part['id']]
    given = {}
    for r, entry in entries:
        if 'weights_from' not in entry:
            continue
        found = source_weights(sources[r], entry['weights_from']['prefix'], set(index))
        gap = same_positions(packed.pointFloatAttribValues('P'), sources[r].pointFloatAttribValues('P'))
        if gap > POSITION_TOLERANCE:
            raise ValueError('chain_weights[%d]: the weight source points lie up to %.6g m from the part points' % (r, gap))
        given[r] = (found, gap)
    for r, entry in entries:
        for c in entry.get('chains', []) if 'weights_from' not in entry else []:
            parent = rig_parent(chains[c], by_id)
            if parent not in index:
                raise ValueError('part %s: the parent bone %s of chain %d has no capture region in the part' % (part['id'], parent, c))
    geo.setGlobalAttribValue('boneCapture_pCaptPath', paths)
    geo.setGlobalAttribValue('boneCapture_pCaptData', data)
    taken, report = {}, {'ranges': [], 'added_regions': len(paths) - first}
    for r, entry in entries:
        points = _range_points(packed, entry, part['id'])
        clash = set(points) & set(taken)
        if clash:
            raise ValueError('part %s: chain weight ranges %d and %d share points' % (part['id'], taken[min(clash)], r))
        for p in points:
            taken[p] = r
        if r in given:
            report['ranges'].append(_copy_weights(geo, points, given[r], index, entry, r))
            continue
        picked = [(chains[c], [index[b['id']] for b in chains[c]]) for c in entry['chains']]
        parents = dict((i, index[rig_parent(chains[c], by_id)]) for i, c in enumerate(entry['chains']))
        most = 0
        keeps = _keep_values(geo, entry, part['id']) if 'keep_attribute' in entry else None
        for number in sorted(points):
            point = geo.point(number)
            regions = point.intListAttribValue('boneCapture_index')
            values = point.floatListAttribValue('boneCapture_data')
            original = {}
            for region, w in zip(regions, values):
                if region >= 0 and w > 0:
                    original[region] = original.get(region, 0.) + w
            new = point_weights(list(point.position()), original, picked, parents, entry, keeps[number] if keeps else 0.)
            keys = sorted(new)
            point.setAttribValue('boneCapture_index', keys)
            point.setAttribValue('boneCapture_data', [new[k] for k in keys])
            most = max(most, len(keys))
        item = {'range': r, 'points': len(points), 'chains': entry['chains'], 'max_influences': most,
                'root_blend': entry['root_blend'], 'from': entry['from'], 'blend_chains': entry['blend_chains']}
        if keeps:
            values = [keeps[n] for n in points]
            item['keep_attribute'] = {'name': entry['keep_attribute'], 'min': min(values or [0.]), 'max': max(values or [0.])}
        report['ranges'].append(item)
    report['points_in_range'] = len(taken)
    report['in_range'] = sorted(taken)
    return report


def _keep_values(geo, entry, label):
    """Per point number, keep_attribute clamped to 0..1 (values further than KEEP_TOLERANCE outside are refused)."""
    name = entry['keep_attribute']
    attrib = geo.findPointAttrib(name)
    if attrib is None or attrib.size() != 1 or attrib.dataType().name() != 'Float':
        raise ValueError('part %s has no float point attribute %s (keep_attribute)' % (label, name))
    values = geo.pointFloatAttribValues(name)
    bad = [v for v in values if not -KEEP_TOLERANCE <= v <= 1. + KEEP_TOLERANCE]
    if bad:
        raise ValueError('part %s keep_attribute %s holds %g, outside 0..1' % (label, name, bad[0]))
    return [min(max(v, 0.), 1.) for v in values]


def _copy_weights(geo, points, given, index, entry, r):
    """Set the in-range points' weights from the source, point by point; the range report."""
    found, gap = given
    most = 0
    for number in sorted(points):
        weights = dict((index[b], w) for b, w in found[number].items() if w > 0)
        if not weights:
            raise ValueError('chain_weights[%d]: source point %d has no weight' % (r, number))
        new = capped(weights, entry['max_influences'])
        keys = sorted(new)
        point = geo.point(number)
        point.setAttribValue('boneCapture_index', keys)
        point.setAttribValue('boneCapture_data', [new[k] for k in keys])
        most = max(most, len(keys))
    return {'range': r, 'points': len(points), 'weights_from': dict(entry['weights_from']), 'max_influences': most,
            'position_max_difference': gap}


def rig_parent(chain, by_id):
    return chain[0]['parent']


def _verify(label, before, after, report):
    """Outside every range: the same (region, weight) pairs to the bit. Inside: sum 1 within 1e-5."""
    inside = set(report.pop('in_range'))
    if len(before) != len(after):
        raise ValueError('part %s changed its point count while weights were added' % label)
    changed, worst = 0, 0.
    for number, (old, new) in enumerate(zip(before, after)):
        if number in inside:
            worst = max(worst, abs(sum(w for _, w in new) - 1.))
            changed += old != new
        elif old != new:
            raise ValueError('part %s point %d is outside every range but its weights changed' % (label, number))
    if worst > 1e-5:
        raise ValueError('part %s weights in range do not sum to 1 (off by %.6g)' % (label, worst))
    report.update(outside_unchanged=True, outside_points=len(before) - len(inside), changed_points=changed,
                  weight_sum_max_error=worst)
