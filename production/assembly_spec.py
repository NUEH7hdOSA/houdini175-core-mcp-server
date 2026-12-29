"""assembly_job: put verified parts side by side in one new HIP, with per-part and whole-scene limits.

Each part is an earlier job's verified geometry.bgeo.sc (job ID + SHA-256, see job_outputs.py) or a .bgeo/.bgeo.sc
file of the user import folder pinned by its SHA-256. The worker copies every part into artifacts/parts/<id>.bgeo.sc
(checking the hash again), gives each its own /obj geometry object with a literal transform, saves
artifacts/assembly.hip, reopens it and checks every part's point order, topology and positions against the copy.
This is step 3 of the assembly plan; weights, morphs and visibility rules come in later steps.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import os
import re

from input_errors import InputError, shown

IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
MAX_PARTS = 32
MAX_PART_POINTS = 300000
MAX_SCENE_POINTS = 300000
PART_KEYS = set(('id', 'source', 'translate', 'rotate', 'scale', 'max_points', 'names', 'groups', 'skin', 'morphs', 'min_size'))
NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,47}\Z')
MAX_NAMES = 64
MAX_BONES = 256
RIG_KEYS = set(('skeleton', 'test_pose', 'unit', 'add_chains', 'chain_weights', 'parametric', 'basis'))
BONE_NAME = re.compile(u'^[^/\\x00-\\x1f]{1,64}\\Z')
UNITS = {'m': 1., 'cm': .01, 'mm': .001}
HEAD_KEYS = ('head', 'position', 'origin', 'translate')
KEYS = set(('parts', 'delivery', 'rig', 'variants', 'rules', 'export'))
FOLDER = 'parts'
SOURCES = 'sources'
TEXT = (str, type(u''))


def _vector(value, lo, hi, default, where):
    if value is None:
        return list(default)
    if not isinstance(value, list) or len(value) != 3:
        raise InputError(where, 'needs [x, y, z]')
    out = []
    for i, x in enumerate(value):
        if type(x) not in (int, float) or not lo <= x <= hi:
            raise InputError('%s[%d]' % (where, i), 'needs a number from %s to %s, got %s' % (lo, hi, shown(x)),
                             allowed_min=lo, allowed_max=hi)
        out.append(float(x))
    return out


def _final_check(part, scale, here):
    """What the worker measures at the part's own scale (final_scale.py)."""
    from final_scale import MIN_SIZE, SIZE_RANGE
    size = part.get('min_size', MIN_SIZE)
    if type(size) not in (int, float) or not SIZE_RANGE[0] <= size <= SIZE_RANGE[1]:
        raise InputError(here + '.min_size', 'needs a number from %g to %g (metres)' % SIZE_RANGE,
                         allowed_min=SIZE_RANGE[0], allowed_max=SIZE_RANGE[1])
    return {'scale': scale, 'min_size': float(size)}


def _source(value, where):
    from job_outputs import JOB_RE, SHA_RE
    from file_io import FILE_RE
    if not isinstance(value, dict) or not isinstance(value.get('sha256'), TEXT) or not SHA_RE.match(value['sha256']):
        raise InputError(where, 'needs {"job": <32 hex>, "sha256": <64 hex>} or {"file": <import file>, "sha256": <64 hex>}')
    if set(value) == set(('job', 'sha256')):
        if not isinstance(value['job'], TEXT) or not JOB_RE.match(value['job']):
            raise InputError(where + '.job', 'needs the 32-hex job ID of an earlier job')
        return {'job': str(value['job']), 'sha256': str(value['sha256'])}
    if set(value) == set(('file', 'sha256')):
        name = value['file']
        if not isinstance(name, TEXT) or not FILE_RE.match(name) or '..' in name or \
                not name.lower().endswith(('.bgeo', '.bgeo.sc', '.fbx', '.glb')):
            raise InputError(where + '.file', 'needs a plain .bgeo, .bgeo.sc, .fbx or .glb name from list_import_files')
        return {'file': str(name), 'sha256': str(value['sha256'])}
    raise InputError(where, 'takes job and sha256, or file and sha256')


def validate_assembly(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'parts' not in args:
        raise InputError('', 'assembly_job takes parts and optional delivery, rig, variants, rules, export')
    if args.get('delivery', 'hip_bgeo') != 'hip_bgeo':
        raise InputError('delivery', 'only hip_bgeo for now')
    parts = args['parts']
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise InputError('parts', 'needs 1 to %d parts' % MAX_PARTS, limit=MAX_PARTS)
    seen, out, total = set(), [], 0
    for index, part in enumerate(parts):
        here = 'parts[%d]' % index
        if not isinstance(part, dict) or set(part) - PART_KEYS or not set(('id', 'source', 'max_points')) <= set(part):
            raise InputError(here, 'a part needs id, source and max_points; optional translate, rotate, scale, min_size')
        if not isinstance(part['id'], TEXT) or not IDENT.match(part['id']):
            raise InputError(here + '.id', 'needs a lowercase id of 1-24 letters, digits or _ starting with a letter')
        if part['id'] in seen:
            raise InputError(here + '.id', 'id %s is used by an earlier part' % shown(part['id']))
        seen.add(part['id'])
        points = part['max_points']
        if type(points) is not int or not 1 <= points <= MAX_PART_POINTS:
            raise InputError(here + '.max_points', 'needs a whole number from 1 to %d' % MAX_PART_POINTS,
                             allowed_min=1, allowed_max=MAX_PART_POINTS)
        total += points
        scale = part.get('scale', 1.)
        if type(scale) not in (int, float) or not .001 <= scale <= 1000:
            raise InputError(here + '.scale', 'needs a number from 0.001 to 1000', allowed_min=.001, allowed_max=1000)
        names = part.get('names', [])
        if not isinstance(names, list) or len(names) > MAX_NAMES or len(set(names)) != len(names) or \
                any(not isinstance(n, TEXT) or not NAME.match(n) for n in names):
            raise InputError(here + '.names', 'needs up to %d different primitive name values (letters, digits, _)' % MAX_NAMES)
        groups = part.get('groups', [])
        if not isinstance(groups, list) or len(groups) > MAX_NAMES or len(set(groups)) != len(groups) or \
                any(not isinstance(n, TEXT) or not NAME.match(n) for n in groups):
            raise InputError(here + '.groups', 'needs up to %d different primitive group names of the source (letters, digits, _)' % MAX_NAMES)
        skin = part.get('skin', False)
        if type(skin) is not bool:
            raise InputError(here + '.skin', 'needs true or false')
        if skin and 'rig' not in args:
            raise InputError(here + '.skin', 'a skinned part needs a rig')
        out.append({'id': str(part['id']), 'names': [str(n) for n in names], 'groups': [str(g) for g in groups], 'skin': skin,
                    'source': _source(part['source'], here + '.source'),
                    'translate': _vector(part.get('translate'), -1000, 1000, (0., 0., 0.), here + '.translate'),
                    'rotate': _vector(part.get('rotate'), -360, 360, (0., 0., 0.), here + '.rotate'),
                    'scale': float(scale), 'max_points': points,
                    'final_check': None if scale == 1. and 'min_size' not in part else
                    _final_check(part, float(scale), here),
                    'morphs': _morphs(part.get('morphs'), here + '.morphs')})
    if total > MAX_SCENE_POINTS:
        raise InputError('parts', 'the parts declare %d points together, at most %d for the scene' % (total, MAX_SCENE_POINTS),
                         projected_points=total, limit=MAX_SCENE_POINTS)
    spec = {'parts': out, 'delivery': 'hip_bgeo', 'declared_points': total}
    for index, part in enumerate(out):
        if part['skin'] and (part['translate'] != [0., 0., 0.] or part['rotate'] != [0., 0., 0.] or part['scale'] != 1.):
            raise InputError('parts[%d]' % index, 'a skinned part keeps the rig space: leave translate, rotate and scale out')
    if 'rig' in args:
        spec['rig'] = _rig(args['rig'])
        if not any(p['skin'] for p in out):
            raise InputError('rig', 'a rig needs at least one part with skin true')
        _chains(args['rig'], spec, out)
    if 'variants' in args or 'rules' in args:
        from assembly_variants import resolve, validate_variants
        if 'variants' not in args:
            raise InputError('rules', 'rules need variants')
        variants, rules = validate_variants(args['variants'], args.get('rules', []), set(p['id'] for p in out))
        spec['variants'] = resolve(variants, rules)
        spec['variant_rules'] = rules
        spec['variant_requests'] = variants
        for item in spec['variants']:
            if not item['parts']:
                raise InputError('variants', 'variant %s shows nothing after the rules' % item['id'])
    if 'export' in args:
        from assembly_fbx import validate_export
        spec['export'] = validate_export(args['export'], [p['id'] for p in spec['parts']], spec.get('rig'),
                                         [p['id'] for p in spec['parts'] if p['skin']],
                                         [p['id'] for p in spec['parts'] if p['morphs']])
        if 'glb_patch' in args['export']:
            from assembly_glb_patch import validate_glb_patch
            spec['export']['glb_patch'] = validate_glb_patch(args['export']['glb_patch'], spec['parts'], spec.get('rig'))
    return spec


def _chains(value, spec, parts):
    from assembly_chains import validate_chains, validate_ranges
    if 'chain_weights' in value and 'add_chains' not in value:
        raise InputError('rig.chain_weights', 'chain weights need rig.add_chains')
    if 'add_chains' not in value:
        return
    if 'skeleton' not in spec['rig']:
        raise InputError('rig.add_chains', 'adding chains needs rig.skeleton (the existing bones to keep)')
    spec['rig']['add_chains'] = validate_chains(value['add_chains'])
    if 'chain_weights' in value:
        spec['rig']['chain_weights'] = validate_ranges(value['chain_weights'], spec['rig']['add_chains'],
                                                       set(p['id'] for p in parts if p['skin']))


def _finish_chains(spec, rig, out):
    """Parent: the chain copies of the skinned parts match the report; existing bones and outside weights kept."""
    from assembly_chains import FOLDER as CHAINS
    folder = os.path.join(out, CHAINS)
    if 'add_chains' not in spec['rig']:
        if os.path.exists(folder) or 'added_bones' in rig:
            raise ValueError('chain files appeared without rig.add_chains')
        return
    skinned = [p['id'] for p in spec['parts'] if p['skin']]
    if not os.path.isdir(folder) or sorted(os.listdir(folder)) != sorted(i + '.bgeo.sc' for i in skinned):
        raise ValueError('the chain copies of the skinned parts differ from the request')
    if len(rig.get('added_bones') or []) != sum(len(c['bones']) for c in spec['rig']['add_chains']):
        raise ValueError('the added bones differ from the request')
    if (rig.get('existing_bones') or {}).get('names_parents_unchanged') is not True:
        raise ValueError('the existing bones were not checked')
    from assembly_chains import WEIGHTS
    wanted = dict(('%s_%d.bgeo.sc' % (e['part'], r), e['weights_from']['sha256'])
                  for r, e in enumerate(spec['rig'].get('chain_weights', [])) if 'weights_from' in e)
    weights = os.path.join(out, WEIGHTS)
    if sorted(os.listdir(weights) if os.path.isdir(weights) else []) != sorted(wanted) or \
            any(_sha256(os.path.join(weights, n)) != sha for n, sha in wanted.items()):
        raise ValueError('the weight source copies differ from the request')
    reports = rig.get('chain_weights') or {}
    for pid in skinned:
        item = reports.get(pid) or {}
        path = os.path.join(folder, pid + '.bgeo.sc')
        if item.get('outside_unchanged') is not True or (item.get('file') or {}).get('sha256') != _sha256(path):
            raise ValueError('part %s chain weights were not checked' % pid)


def _morphs(value, where):
    if value is None:
        return None
    from assembly_morphs import validate_morphs
    return validate_morphs(value, where)


def _rig(value):
    from job_outputs import SHA_RE
    from file_io import FILE_RE
    if not isinstance(value, dict) or set(value) - RIG_KEYS:
        raise InputError('rig', 'takes optional skeleton, unit, parametric, basis, test_pose, add_chains and chain_weights')
    rig = {}
    skeleton = value.get('skeleton')
    if skeleton is not None:
        if not isinstance(skeleton, dict) or set(skeleton) != set(('file', 'sha256')) or \
                not isinstance(skeleton['file'], TEXT) or not FILE_RE.match(skeleton['file']) or \
                '..' in skeleton['file'] or not skeleton['file'].lower().endswith(('.json', '.fbx', '.glb')) or \
                not isinstance(skeleton['sha256'], TEXT) or not SHA_RE.match(skeleton['sha256']):
            raise InputError('rig.skeleton', 'needs {"file": <.json, .fbx or .glb name in the import folder>, "sha256": <64 hex>}')
        rig['skeleton'] = {'file': str(skeleton['file']), 'sha256': str(skeleton['sha256'])}
    unit = value.get('unit')
    if unit is not None:
        if unit not in UNITS:
            raise InputError('rig.unit', 'the skeleton positions are in m, cm or mm, got %s' % shown(unit))
        if unit != 'm' and skeleton is None:
            raise InputError('rig.unit', 'unit applies to a skeleton file')
        rig['unit'] = str(unit)
    if 'parametric' in value:
        from assembly_parametric import validate_parametric
        if skeleton is None:
            raise InputError('rig.parametric', 're-proportions the bones of a skeleton file: give rig.skeleton')
        if 'add_chains' in value:
            raise InputError('rig.parametric', 'cannot be combined with add_chains in one job: re-proportion first, '
                                               'then add chains to its output')
        rig['parametric'] = validate_parametric(value['parametric'])
    if 'basis' in value:
        from assembly_joints import validate_declared
        if skeleton is None:
            raise InputError('rig.basis', 'declares how the basis of a skeleton file reads: give rig.skeleton')
        rig['basis'] = validate_declared(value['basis'])
    pose = value.get('test_pose')
    if pose is not None:
        if not isinstance(pose, dict) or set(pose) != set(('bone', 'rotate')) or \
                not isinstance(pose['bone'], TEXT) or not BONE_NAME.match(pose['bone']):
            raise InputError('rig.test_pose', 'needs {"bone": <bone name>, "rotate": [x, y, z] degrees}')
        rig['test_pose'] = {'bone': pose['bone'],
                            'rotate': _vector(pose['rotate'], -90, 90, (0., 0., 0.), 'rig.test_pose.rotate')}
    return rig


def node_name(name):
    """The Houdini node name a bone gets: letters, digits and _ (others become _), not starting with a digit."""
    out = ''.join(c if (c.isalnum() and ord(c) < 128) or c == '_' else '_' for c in name)
    return '_' + out if out[:1].isdigit() else out


def _bone_list(value):
    """Bones from the accepted skeleton layouts: a list, {"bones": list}, or {name: bone}."""
    if isinstance(value, dict) and isinstance(value.get('bones'), (list, dict)):
        value = value['bones']
    if isinstance(value, dict):
        out = []
        for name in sorted(value):
            bone = value[name]
            if not isinstance(bone, dict):
                raise InputError('rig.skeleton', 'bone %s is not an object' % shown(name))
            out.append(dict(bone, id=bone.get('id', bone.get('name', name))))
        return out
    if isinstance(value, list):
        return [dict(b, id=b.get('id', b.get('name'))) if isinstance(b, dict) else b for b in value]
    raise InputError('rig.skeleton', 'the skeleton is a list of bones, {"bones": [...]} or {name: bone}')


def _file_unit(value):
    """(the layout without its top-level unit, that unit or None): "unit" next to the bones names their unit."""
    if not isinstance(value, dict) or 'unit' not in value or isinstance(value['unit'], dict):
        return value, None
    unit = value['unit']
    if unit not in UNITS:
        raise InputError('rig.skeleton', 'the skeleton file unit is %s; it must be m, cm or mm' % shown(unit))
    return dict((k, v) for k, v in value.items() if k != 'unit'), str(unit)


def _rotation_keys(bone, where, vec):
    """Optional rest rotation keys besides basis (used by export.joint_axes "skeleton"): rotation or matrix as 3 rows
    of 3 numbers (or 4 rows of 4, the upper 3x3 taken), quaternion as [x, y, z, w]."""
    out = {}
    for key in ('rotation', 'matrix'):
        if key in bone and 'rotation' not in out:
            rows = bone[key]
            if not isinstance(rows, list) or len(rows) not in (3, 4) or any(not isinstance(r, list) or len(r) != len(rows) for r in rows):
                raise InputError('rig.skeleton', '%s %s is 3 rows of 3 numbers or 4 rows of 4' % (where, key))
            out['rotation'] = [vec(row, len(rows), '%s %s' % (where, key))[:3] for row in rows[:3]]
    if 'quaternion' in bone:
        out['quaternion'] = vec(bone['quaternion'], 4, where + ' quaternion')
    return out


def parse_skeleton(data, unit=None, info=None):
    """[{id, name, parent, head, tail, basis}] in parent-first order; id is the Houdini node name.

    Each bone: id or name; a position as head, position, origin or translate; optional tail, parent (missing, null or
    "" for a root; several roots are allowed) and basis; other keys are ignored. The positions' unit is the call's
    rig.unit or the file's top-level "unit" (m, cm or mm; refused when the two differ; m when neither is given);
    positions are converted to m. info, when given, receives the unit used and where it came from.
    """
    import json
    try:
        layout, file_unit = _file_unit(json.loads(data.decode('utf-8') if isinstance(data, bytes) else data))
        bones = _bone_list(layout)
    except ValueError as error:
        if isinstance(error, InputError):
            raise
        raise InputError('rig.skeleton', 'the skeleton file is not valid JSON')
    if not 1 <= len(bones) <= MAX_BONES:
        raise InputError('rig.skeleton', 'the skeleton needs 1 to %d bones, has %d' % (MAX_BONES, len(bones)))
    if unit is not None and file_unit is not None and unit != file_unit:
        raise InputError('rig.unit', 'rig.unit is %s but the skeleton file says "unit": "%s"; give one of them, or the '
                         'same unit in both' % (unit, file_unit))
    used = unit or file_unit or 'm'
    if info is not None:
        info.update(unit=used, unit_from='rig.unit' if unit else 'skeleton file' if file_unit else 'default (m)')
    factor = UNITS[used]

    def vec(v, n, where, scale=1.):
        if not isinstance(v, list) or len(v) != n or any(type(x) not in (int, float) or x != x or not abs(x) <= 1e6
                                                         for x in v):
            raise InputError('rig.skeleton', '%s needs %d finite numbers' % (where, n))
        return [float(x) * scale for x in v]
    found, order, names = {}, [], {}
    for index, bone in enumerate(bones):
        where = 'bone %d' % index
        if not isinstance(bone, dict) or not isinstance(bone.get('id'), TEXT) or not BONE_NAME.match(bone['id']):
            raise InputError('rig.skeleton', where + ' needs an id or name of 1-64 characters without /')
        key = [k for k in HEAD_KEYS if k in bone]
        if not key:
            raise InputError('rig.skeleton', '%s (%s) needs a position: one of %s' % (where, bone['id'], ', '.join(HEAD_KEYS)))
        node = node_name(bone['id'])
        if node in names:
            raise InputError('rig.skeleton', 'bones %s and %s get the same Houdini name %s' % (names[node], bone['id'], node))
        names[node] = bone['id']
        parent = bone.get('parent')
        if parent == '':
            parent = None
        basis = bone.get('basis')
        if basis is not None and (not isinstance(basis, list) or len(basis) != 3):
            raise InputError('rig.skeleton', where + ' basis is 3 rows of 3 numbers')
        head = vec(bone[key[0]], 3, where + ' ' + key[0], factor)
        found[bone['id']] = {'id': node, 'name': bone['id'], 'parent': parent, 'head': head,
                             'tail': vec(bone['tail'], 3, where + ' tail', factor) if 'tail' in bone else None,
                             'basis': [vec(row, 3, where + ' basis') for row in basis] if basis is not None else None}
        found[bone['id']].update(_rotation_keys(bone, where, vec))
        order.append(bone['id'])
    if len(found) != len(bones):
        raise InputError('rig.skeleton', 'bone names repeat')
    for bone in found.values():
        if bone['parent'] is not None and (not isinstance(bone['parent'], TEXT) or bone['parent'] not in found):
            raise InputError('rig.skeleton', 'bone %s names an unknown parent %s' % (bone['name'], shown(bone['parent'])))
    for bone in found.values():
        if bone['tail'] is None:
            children = [b['head'] for b in found.values() if b['parent'] == bone['name'] and b['head'] != bone['head']]
            bone['tail'] = children[0] if children else [bone['head'][0], bone['head'][1] + .05, bone['head'][2]]
    ordered, placed = [], set()
    while len(ordered) < len(found):
        # one pass in file order places every bone whose parent is placed: a parent-first file keeps its order
        before = len(ordered)
        for name in order:
            if name not in placed and (found[name]['parent'] is None or found[name]['parent'] in placed):
                ordered.append(found[name])
                placed.add(name)
        if len(ordered) == before:
            raise InputError('rig.skeleton', 'the skeleton parents form a loop')
    for bone in ordered:
        bone['parent'] = found[bone['parent']]['id'] if bone['parent'] is not None else None
    return ordered


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def resolve_sources(spec, runs, import_folder=None):
    """Parent: each part's verified source with its recorded counts; ValueError names the part and the check."""
    from file_io import MAX_BYTES, import_dir, import_files
    files = None
    records = []
    for index, part in enumerate(spec['parts']):
        source = part['source']
        here = 'parts[%d].source' % index
        try:
            if 'job' in source:
                from job_outputs import source_record
                record = source_record(runs, source['job'], source['sha256'])
            else:
                if files is None:
                    files = dict(import_files(import_folder or import_dir()))
                path = files.get(source['file'])
                if path is None:
                    raise ValueError('not in the import folder: ' + source['file'])
                if os.path.getsize(path) > MAX_BYTES or _sha256(path) != source['sha256']:
                    raise ValueError('%s does not have the given SHA-256 (or is too large)' % source['file'])
                record = {'path': path, 'bytes': os.path.getsize(path), 'points': None, 'primitives': None}
                record.update(_skinned_record(part, index, path))
        except InputError:
            raise
        except ValueError as error:
            raise InputError(here, str(error), part=part['id'])
        if record['points'] is not None and record['points'] > part['max_points']:
            raise InputError('parts[%d].max_points' % index, 'source has %d points, more than max_points %d'
                             % (record['points'], part['max_points']), part=part['id'], projected_points=record['points'])
        records.append(dict(dict((k, v) for k, v in record.items() if k == 'skinned_file'), id=part['id'], path=record['path'],
                            bytes=record['bytes'], points=record['points'], primitives=record['primitives'],
                            bounds=record.get('bounds')))
    _check_weight_sources(spec, records, runs, import_folder)
    from assembly_morph_source import check_sources
    check_sources(spec, runs, import_folder)
    if 'skeleton' in spec.get('rig', {}):
        bones = skeleton_bones(spec, import_folder or import_dir())
        # Before the worker converts a .fbx/.glb skeleton its bones are names and parents only; the worker reads their rotations.
        if 'export' in spec and spec['export']['joint_axes'] == 'skeleton' and all('head' in b for b in bones):
            from assembly_joints import skeleton_frames
            try:
                skeleton_frames(bones, spec['rig'].get('basis'))
            except ValueError as error:
                raise InputError('export.joint_axes', '"skeleton": %s' % error)
    if 'export' in spec:
        from assembly_fbx import export_inputs
        wanted = export_inputs(spec)
        if wanted:
            from assembly_fbx import import_input
            for name, digest in sorted(wanted.items()):
                path = import_input(import_folder or import_dir(), name)
                if path is None or _sha256(path) != digest:
                    raise InputError('export', '%s is not in the import folder with the given SHA-256' % name)
    return records


def _check_weight_sources(spec, records, runs, import_folder):
    """Parent: each chain_weights weights_from source exists with its SHA-256, and has the part's point count
    when both counts are known before Houdini starts."""
    from file_io import MAX_BYTES, import_dir, import_files
    points = dict((r['id'], r['points']) for r in records)
    files = None
    for index, entry in enumerate((spec.get('rig') or {}).get('chain_weights', [])):
        source = entry.get('weights_from')
        if not source:
            continue
        here = 'rig.chain_weights[%d].weights_from' % index
        try:
            if 'job' in source:
                from job_outputs import source_record
                count = source_record(runs, source['job'], source['sha256'])['points']
            else:
                if files is None:
                    files = dict(import_files(import_folder or import_dir()))
                path = files.get(source['file'])
                if path is None or os.path.getsize(path) > MAX_BYTES or _sha256(path) != source['sha256']:
                    raise ValueError('%s is not in the import folder with the given SHA-256' % source['file'])
                count = None
        except ValueError as error:
            raise InputError(here, str(error))
        if count is not None and points.get(entry['part']) is not None and count != points[entry['part']]:
            raise InputError(here, 'the weight source has %d points, part %s has %d' % (count, entry['part'], points[entry['part']]))


def _skinned_record(part, index, path):
    """Points, polygons and the summary of a skinned .fbx/.glb part source (read without Houdini)."""
    from skinned_files import kind, public, summary
    if kind(path) is None:
        return {}
    with open(path, 'rb') as handle:
        data = handle.read()
    try:
        found = summary(path, data)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise InputError('parts[%d].source' % index, 'the file cannot be read as a skinned file: %s' % error, part=part['id'])
    shown_summary = dict(public(found, part['skin']), sha256=part['source']['sha256'])
    if part['skin'] and not found['skinned_points']:
        raise InputError('parts[%d].skin' % index, 'the file has no skinned mesh', part=part['id'])
    morphs = dict((m['name'], m['morphs']) for m in found['meshes'] if m['morphs'] and (m['skinned'] or not part['skin']))
    if morphs and part['skin'] and not part['morphs']:
        raise InputError('parts[%d].morphs' % index, 'the file has blend shapes (%s); add "morphs": {"prefix": "morph_"} to keep '
                         'them as morphs, or remove them from the file' % '; '.join('%s: %s' % (k, ', '.join(v[:8])) for k, v in sorted(morphs.items())),
                         part=part['id'])
    if morphs and not part['skin']:
        raise InputError('parts[%d].skin' % index, 'the file has blend shapes, which only skinned parts keep', part=part['id'])
    return {'points': shown_summary['loaded_points'], 'primitives': sum(m['polygons'] for m in found['meshes']
                                                                       if m['skinned'] or not part['skin']),
            'skinned_file': shown_summary}


def skeleton_path(spec, folder):
    from file_io import MAX_BYTES
    name = spec['rig']['skeleton']['file']
    path = os.path.join(folder, name)
    from skinned_files import kind
    limit = MAX_BYTES if kind(name) else 4 * 1024 * 1024
    if name not in os.listdir(folder) or not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > limit:
        raise InputError('rig.skeleton.file', 'not a skeleton file of at most %d MB in the import folder: %s' % (limit // (1024 * 1024), name))
    if _sha256(path) != spec['rig']['skeleton']['sha256']:
        raise InputError('rig.skeleton.sha256', '%s does not have the given SHA-256' % name)
    return path


def skeleton_bones(spec, folder, info=None):
    """The skeleton file's bones, or None when the rig takes its bones from the capture regions."""
    if 'skeleton' not in spec['rig']:
        return None
    from skinned_files import kind
    if kind(spec['rig']['skeleton']['file']):
        bones = _file_joints(spec, folder, info)
    else:
        with open(skeleton_path(spec, folder), 'rb') as handle:
            bones = parse_skeleton(handle.read(), spec['rig'].get('unit'), info)
    if 'parametric' in spec['rig']:
        from assembly_parametric import plan, check_names
        try:
            if all('head' in b for b in bones):
                plan(bones, spec['rig']['parametric'])
            else:
                check_names(bones, spec['rig']['parametric'])
        except ValueError as error:
            raise InputError('rig.parametric', str(error))
    known = [b['id'] for b in bones]
    if 'add_chains' in spec['rig']:
        from assembly_chains import chain_bones
        try:
            known += [b['id'] for b in chain_bones(bones, spec['rig']['add_chains'])]
        except ValueError as error:
            raise InputError('rig.add_chains', str(error))
    pose = spec['rig'].get('test_pose')
    if pose and node_name(pose['bone']) not in known:
        raise InputError('rig.test_pose.bone', 'no bone %s in the skeleton' % shown(pose['bone']))
    export = spec.get('export') or {}
    named = [('export.colliders[%d].bone' % i, c['bone']) for i, c in enumerate(export.get('colliders') or [])]
    named += [('export.render.pose[%d].bone' % i, p['bone']) for i, p in enumerate((export.get('render') or {}).get('pose', []))]
    named += [('export.attachments[%d].bone' % i, a['bone']) for i, a in enumerate(export.get('attachments') or [])]
    named += [('export.hierarchy[%d].parent_bone' % i, h['parent_bone']) for i, h in enumerate(export.get('hierarchy') or [])
              if h['parent_bone'] is not None]
    for where, bone in named:
        if node_name(bone) not in known:
            raise InputError(where, 'no bone %s in the skeleton or rig.add_chains (bones: %s)'
                             % (shown(bone), ', '.join(sorted(known)[:12]) + (' ...' if len(known) > 12 else '')))
    return bones


def _file_joints(spec, folder, info):
    """Joints of a .fbx/.glb skeleton: the worker's conversion when it ran, else (parent) names and parents only."""
    if spec['rig'].get('unit') is not None:
        raise InputError('rig.unit', 'a .fbx or .glb skeleton keeps its own unit: leave rig.unit out')
    if spec['rig'].get('converted') is not None:
        bones = spec['rig']['converted']
    else:
        from skinned_files import summary
        path = skeleton_path(spec, folder)
        with open(path, 'rb') as handle:
            try:
                found = summary(path, handle.read())
            except (ValueError, KeyError, IndexError, TypeError) as error:
                raise InputError('rig.skeleton', 'the file cannot be read for its joints: %s' % error)
        bones = [{'id': node_name(j['name']), 'name': j['name'], 'parent': None if j['parent'] is None else node_name(j['parent'])}
                 for j in found['joints']]
    if not 1 <= len(bones) <= MAX_BONES:
        raise InputError('rig.skeleton', 'the skeleton needs 1 to %d joints, has %d' % (MAX_BONES, len(bones)))
    if info is not None:
        info.update(unit='m', unit_from='the file (converted by Houdini FBX import)' if spec['rig']['skeleton']['file'].lower().endswith('.fbx') else 'the file (glTF metres)')
    return bones


def estimate(spec, records):
    """What assembly_job would load, without a worker."""
    _check_glb_selectors(spec, records)
    known = sum(r['points'] for r in records if r['points'] is not None)
    return {'valid': True, 'started_houdini': False,
            'parts': [dict({'id': r['id'], 'points': r['points'], 'primitives': r['primitives'], 'bytes': r['bytes'],
                            'max_points': p['max_points'], 'part_limit': MAX_PART_POINTS,
                            'final_size': None if not isinstance(r.get('bounds'), list) or p['names'] or p['groups'] else
                            [v * p['scale'] for v in r['bounds']]},
                           **dict((k, r[k]) for k in ('skinned_file',) if k in r))
                      for r, p in zip(records, spec['parts'])],
            'totals': {'recorded_points': known, 'declared_points': spec['declared_points'],
                       'scene_limit': MAX_SCENE_POINTS, 'headroom': MAX_SCENE_POINTS - spec['declared_points'],
                       'parts': len(records), 'part_count_limit': MAX_PARTS},
            'rig': spec.get('rig'),
            'variants': spec.get('variants'),
            'export': spec.get('export'),
            'note': 'points is the count the earlier job recorded (null for import files: their max_points is checked '
                    'after loading). final_size is the recorded size times the part scale, before rotation; the faces of a '
                    'scaled part are measured at that size by the job (parts[].final_check in its reply).'}


def _render_schema():
    """export.render: the sop_graph_job render settings an assembly render takes, plus pose."""
    from assembly_render import REFUSED, MAX_POSED
    from render_spec import render_schema
    value = render_schema()
    value['properties'] = dict((k, v) for k, v in value['properties'].items() if k not in REFUSED)
    value['properties']['engine'] = dict(value['properties']['engine'], enum=['raytrace', 'pbrraytrace'])
    value['properties']['pose'] = {
        'type': 'array', 'maxItems': MAX_POSED,
        'description': 'bones of the rig to turn for the image only (the exported files stay at rest): rotate [x, y, z] '
                       'degrees on the own rotate of the bone object, added to its rest rotation (bones point along -Z, '
                       'so x or y swings a bone, z twists it)',
        'items': {'type': 'object', 'required': ['bone', 'rotate'], 'additionalProperties': False,
                  'properties': {'bone': {'type': 'string', 'maxLength': 64},
                                 'rotate': {'type': 'array', 'items': {'type': 'number', 'minimum': -360, 'maximum': 360},
                                            'minItems': 3, 'maxItems': 3}}}}
    value['description'] = ('one Mantra image render.png next to the exported files, after they were checked; the '
                            'sop_graph_job render settings without turntable, aovs or environment maps')
    return value


def _check_glb_selectors(spec, records):
    """A skinned .glb part becomes one name value per skinned mesh (the mesh name) and has no groups: refuse a
    selector it cannot meet before any worker, and say what it can select."""
    ranges = (spec.get('rig') or {}).get('chain_weights') or []
    for i, (part, record) in enumerate(zip(spec['parts'], records)):
        found = record.get('skinned_file') or {}
        if found.get('format') != 'glb':
            continue
        names = sorted(m['name'] for m in found.get('meshes', []) if m.get('skinned') or not part.get('skin'))
        hint = ('a .glb part has one name value per mesh it uses (%s) and no groups; select by names, limit '
                'chain_weights with radius, or import a .bgeo/.fbx that has the group' % ', '.join(names[:16]))
        if part.get('groups'):
            raise InputError('parts[%d].groups' % i, hint)
        missing = sorted(set(part.get('names') or []) - set(names))
        if missing:
            raise InputError('parts[%d].names' % i, '%s not found: %s' % (', '.join(missing[:8]), hint))
        for r, entry in enumerate(ranges):
            if entry['part'] != part['id']:
                continue
            if 'group' in entry:
                raise InputError('rig.chain_weights[%d].group' % r, hint)
            missing = sorted(set(entry['names']) - set(names))
            if missing:
                raise InputError('rig.chain_weights[%d].names' % r, '%s not found: %s' % (', '.join(missing[:8]), hint))


def copy_parts(spec, out, runs, import_folder):
    """Worker: copy each source into artifacts/parts/<id>.bgeo.sc, checking its SHA-256 while copying."""
    from file_io import _copy, import_files
    from job_outputs import worker_source
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    files = dict(import_files(import_folder)) if import_folder else {}
    copied, converted = [], {}
    for part in spec['parts']:
        source = part['source']
        path = worker_source(out, source['job'], source['sha256']) if 'job' in source else files.get(source['file'])
        if not path:
            raise ValueError('part %s: source not found' % part['id'])
        from skinned_files import kind
        ext = kind(source.get('file', ''))
        if ext:
            sources = os.path.join(out, SOURCES)
            if not os.path.isdir(sources):
                os.mkdir(sources)
            record = _copy(path, os.path.join(sources, part['id'] + ext))
        else:
            record = _copy(path, os.path.join(folder, part['id'] + '.bgeo.sc'))
        if record['sha256'] != source['sha256']:
            raise ValueError('part %s: the copy does not have the requested SHA-256' % part['id'])
        if ext:
            import hou
            from skinned_import import convert
            target = os.path.join(folder, part['id'] + '.bgeo.sc')
            bones, info = convert(hou, os.path.join(out, SOURCES, part['id'] + ext), target, part['skin'])
            converted[source['sha256']] = bones
            record = dict(record, converted=dict(_copy_record(target), **info))
        copied.append(dict(record, id=part['id'], source=dict(source)))  # record names the copy, source what was asked for
    if 'skeleton' in spec.get('rig', {}):
        from skinned_files import kind
        ext = kind(spec['rig']['skeleton']['file']) or '.json'
        os.mkdir(os.path.join(out, 'rig'))
        record = _copy(skeleton_path(spec, import_folder), os.path.join(out, 'rig', 'skeleton' + ext))
        if record['sha256'] != spec['rig']['skeleton']['sha256']:
            raise ValueError('the copied skeleton does not have the requested SHA-256')
        if ext != '.json':
            bones = converted.get(record['sha256'])
            if bones is None:
                import hou
                from skinned_import import convert
                scratch = os.path.join(out, 'rig', '_joints.bgeo.sc')
                bones, _ = convert(hou, os.path.join(out, 'rig', 'skeleton' + ext), scratch, True)
                os.remove(scratch)
            spec['rig']['converted'] = bones
    return copied


def _copy_record(path):
    return {'bytes': os.path.getsize(path), 'sha256': _sha256(path)}


def geometry_digest(geo):
    """(points, primitives, topology SHA-256, position SHA-256) of a hou.Geometry; same in every Houdini session."""
    import struct
    positions = geo.pointFloatAttribValues('P')
    topology = hashlib.sha256()
    count = 0
    for prim in geo.prims():
        numbers = [v.point().number() for v in prim.vertices()]
        topology.update(struct.pack('<I', len(numbers)))
        topology.update(struct.pack('<%dI' % len(numbers), *numbers))
        count += 1
    return {'points': len(positions) // 3, 'primitives': count, 'topology_sha256': topology.hexdigest(),
            'positions_sha256': hashlib.sha256(struct.pack('<%df' % len(positions), *positions)).hexdigest()}


def assembly_schema():
    from assembly_materials import materials_schema
    from assembly_hierarchy import hierarchy_schema
    from assembly_accessory import accessories_schema
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    sha = {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}
    source = {'oneOf': [
        {'type': 'object', 'required': ['job', 'sha256'], 'additionalProperties': False,
         'properties': {'job': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}, 'sha256': sha}},
        {'type': 'object', 'required': ['file', 'sha256'], 'additionalProperties': False,
         'properties': {'file': {'type': 'string', 'maxLength': 96}, 'sha256': sha}}]}
    part = {'type': 'object', 'required': ['id', 'source', 'max_points'], 'additionalProperties': False,
            'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}, 'source': source,
                           'translate': vec, 'rotate': vec, 'scale': {'type': 'number', 'minimum': .001, 'maximum': 1000},
                           'max_points': {'type': 'integer', 'minimum': 1, 'maximum': MAX_PART_POINTS}}}
    part['properties']['names'] = {'type': 'array', 'maxItems': MAX_NAMES,
                                   'items': {'type': 'string', 'pattern': '^[A-Za-z][A-Za-z0-9_]{0,47}$'},
                                   'description': 'keep only primitives whose name attribute is one of these (empty = all)'}
    part['properties']['groups'] = {'type': 'array', 'maxItems': MAX_NAMES,
                                    'items': {'type': 'string', 'pattern': '^[A-Za-z][A-Za-z0-9_]{0,47}$'},
                                    'description': 'keep only primitives in one of these primitive groups of the source; with names, '
                                                   'a primitive is kept when it matches either (empty = all)'}
    part['properties']['min_size'] = {
        'type': 'number', 'minimum': 1e-9, 'maximum': 1, 'default': 1e-5,
        'description': 'metres: a part with scale other than 1 (or with this given) is measured at its scaled size, and faces '
                       'thinner than this count as lost (reply parts[].final_check: ok, thinnest, too_small, turned, collapsed_points)'}
    part['properties']['morphs'] = {
        'type': 'object', 'additionalProperties': False,
        'description': 'blend shapes from point attributes already in the geometry: a list of attributes or a prefix '
                       '(morph name = the rest of the name); kind delta (offset from P, default) or position (target)',
        'properties': {'attributes': {'type': 'array', 'minItems': 1, 'maxItems': 16,
                                      'items': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,31}$'}},
                       'prefix': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,23}$'},
                       'kind': {'type': 'string', 'enum': ['delta', 'position']},
                       'from': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False,
                                'properties': {'job': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}, 'sha256': sha,
                                               'file': {'type': 'string', 'maxLength': 96}},
                                'description': 'take the morphs from another geometry that lies on this part (a sop_graph_job '
                                               'whose output has shapes kept by shape_save, or a .bgeo): by nearest points, exact '
                                               'where they coincide; the polygons may differ. prefix is morph_ when left out'}}}
    part['properties']['skin'] = {'type': 'boolean', 'description': 'deform with the rig by the boneCapture weights already in the geometry'}
    rig = {'type': 'object', 'additionalProperties': False, 'properties': {
        'unit': {'type': 'string', 'enum': ['m', 'cm', 'mm'],
                 'description': 'units of the skeleton positions; the skeleton file may say it instead as a top-level '
                                '"unit" (refused when the two differ; m when neither)'},
        'skeleton': {'type': 'object', 'required': ['file', 'sha256'], 'additionalProperties': False,
                     'properties': {'file': {'type': 'string', 'maxLength': 96}, 'sha256': sha}},
        'parametric': {
            'type': 'object', 'additionalProperties': False,
            'description': 're-proportion the skinned parts from a joint table (needs rig.skeleton, not with add_chains): '
                           'joints give new rest head/tail in metres, sections a radial scale around a bone, mirror fills '
                           'the other side; bones not given are carried by their parent. Points, morphs and capture '
                           'transforms follow each bone\'s map by their own weights (unchanged), and the table becomes the rig rest',
            'properties': {
                'joints': {'type': 'array', 'maxItems': 256, 'items': {
                    'type': 'object', 'required': ['bone'], 'additionalProperties': False,
                    'properties': {'bone': {'type': 'string', 'maxLength': 64}, 'head': vec, 'tail': vec,
                                   'head_offset': vec, 'tail_offset': vec}}},
                'sections': {'type': 'array', 'maxItems': 256, 'items': {
                    'type': 'object', 'required': ['bone', 'scale'], 'additionalProperties': False,
                    'properties': {'bone': {'type': 'string', 'maxLength': 64},
                                   'scale': {'type': 'number', 'minimum': 0.1, 'maximum': 10}}}},
                'mirror': {'type': 'object', 'required': ['axis'], 'additionalProperties': False,
                           'properties': {'axis': {'type': 'string', 'enum': ['x', 'y', 'z']},
                                          'pairs': {'type': 'array', 'maxItems': 256, 'items': {
                                              'type': 'array', 'items': {'type': 'string'}, 'minItems': 2, 'maxItems': 2}},
                                          'replace': {'type': 'array', 'items': {'type': 'string'}, 'minItems': 2, 'maxItems': 2}}}}},
        'basis': {'type': 'object', 'required': ['read_as', 'along'], 'additionalProperties': False,
                  'description': 'declares how the basis/rotation of each skeleton bone reads, instead of guessing it: '
                                 'read_as rows (each row one local axis in world) or columns, and along, the local axis '
                                 'meant to point from head to tail (+X..-Z). Every bone with a basis then takes its '
                                 'roll from it even where that axis does not follow the bone (reported per bone as '
                                 'along_angle_deg); export.joint_axes "skeleton" reads it the same way',
                  'properties': {'read_as': {'type': 'string', 'enum': ['rows', 'columns']},
                                 'along': {'type': 'string', 'enum': ['+X', '-X', '+Y', '-Y', '+Z', '-Z']}}},
        'test_pose': {'type': 'object', 'required': ['bone', 'rotate'], 'additionalProperties': False,
                      'properties': {'bone': {'type': 'string', 'maxLength': 64}, 'rotate': vec}},
        'add_chains': {
            'type': 'array', 'minItems': 1, 'maxItems': 32,
            'description': 'new bone chains (128 bones at most) hung from bones of rig.skeleton, in metres; the first bone '
                           'hangs from parent, each next one from the bone before; the existing bones are checked unchanged',
            'items': {'type': 'object', 'required': ['parent', 'bones'], 'additionalProperties': False, 'properties': {
                'parent': {'type': 'string', 'maxLength': 64, 'description': 'an existing bone of the skeleton'},
                'bones': {'type': 'array', 'minItems': 1, 'maxItems': 32, 'items': {
                    'type': 'object', 'required': ['name', 'head', 'tail'], 'additionalProperties': False,
                    'properties': {'name': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,63}$'},
                                   'head': vec, 'tail': vec}}}}}},
        'chain_weights': {
            'type': 'array', 'minItems': 1, 'maxItems': 32,
            'description': 'needs add_chains. Each range reweights only the points of one skinned part in a point group (a .glb part has none: one name value per mesh) '
                           'or in primitives with the listed name values; every other point keeps its weights to the bit '
                           '(checked). Either computed (chains, root_blend, from, radius, max_influences) or copied from '
                           'weights_from, a geometry with the same points',
            'items': {'type': 'object', 'required': ['part'], 'additionalProperties': False, 'properties': {
                'part': {'type': 'string', 'description': 'id of a part with skin true'},
                'group': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,63}$',
                          'description': 'a point group of the part (give group or names, not both)'},
                'names': {'type': 'array', 'minItems': 1, 'maxItems': 64,
                          'items': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,63}$'},
                          'description': 'primitive name values of the part'},
                'chains': {'type': 'array', 'minItems': 1, 'items': {'type': 'integer', 'minimum': 0},
                           'description': 'indexes into add_chains (default all); each point follows its nearest chain'},
                'root_blend': {'type': 'number', 'minimum': 0, 'maximum': 100,
                               'description': 'metres from the chain root over which its weight rises from 0 to 1'},
                'from': {'type': 'string', 'enum': ['parent', 'original'],
                         'description': 'where the rest of the weight stays near the root: the chain parent bone '
                                        '(default) or the point\'s own imported weights'},
                'radius': {'type': 'number', 'minimum': 0, 'maximum': 100,
                           'description': 'metres; full effect up to half of it from the nearest chain, fading to the '
                                          'point\'s own weights at it (0 = no limit, default)'},
                'max_influences': {'type': 'integer', 'enum': [4, 8], 'description': 'largest weights kept, renormalised'},
                'blend_chains': {'type': 'boolean', 'description': 'mix the two nearest chains by inverse distance '
                                                                   'instead of following the nearest only (default false)'},
                'keep_attribute': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,63}$',
                                   'description': 'a float point attribute 0..1 of the part: the share of the imported '
                                                  'weights each point keeps (keep*original + (1-keep)*chains)'},
                'weights_from': {
                    'type': 'object', 'additionalProperties': False,
                    'description': 'copy weights point by point (same count and positions) from an earlier job output '
                                   '{job, sha256} or a .bgeo/.bgeo.sc of the import folder {file, sha256}: its '
                                   'boneCapture, or float point attributes <prefix><bone>; leave chains, root_blend and from out',
                    'properties': {'job': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}, 'file': {'type': 'string', 'maxLength': 96},
                                   'sha256': sha, 'prefix': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,23}$'}}}}}}}}
    selectors = {'type': 'array', 'maxItems': 64,
                 'items': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}(:[A-Za-z][A-Za-z0-9_]{0,47})?$'},
                 'description': '"part" (a whole part) or "part:Name" (its primitives with that name attribute)'}
    variants = {'type': 'array', 'minItems': 1, 'maxItems': 32,
                'description': 'visibility sets, each built as a hidden /obj/variant_<id> object from the final part outputs',
                'items': {'type': 'object', 'required': ['id', 'show'], 'additionalProperties': False,
                          'properties': {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}, 'show': selectors}}}
    rules = {'type': 'array', 'maxItems': 64,
             'description': 'applied once each in order to every variant: hide when any when selector is visible '
                            '(empty when = always) unless any unless selector is visible',
             'items': {'type': 'object', 'required': ['hide'], 'additionalProperties': False,
                       'properties': {'hide': selectors, 'when': selectors, 'unless': selectors}}}
    return {'type': 'object', 'required': ['parts'], 'additionalProperties': False,
            'properties': {'export': {'type': 'object', 'additionalProperties': False,
                                      'description': 'after reopening, write artifacts/export/assembly.fbx (ROP FBX, ASCII) and/or '
                                                     'assembly.glb (glTF 2.0 binary written by the server: triangles, normals and uv when '
                                                     'present, JOINTS_0/WEIGHTS_0 with the 4 largest weights renormalised, morph targets '
                                                     'named in mesh.extras.targetNames, metres, Y up): the rig bones and each visible part '
                                                     'as a mesh part_<id> (skinned parts with their weights and one blend shape per morph), '
                                                     'each file read back and compared with the scene; with variants also variants.json '
                                                     '(the meshes each variant shows). split_names: one mesh per name instead '
                                                     '(part_<id>__<Name>; parts without names stay one mesh), so a game can show and hide '
                                                     'names by mesh. Give format or formats. Materials (materials with material_assign, or a '
                                                     'shop_materialpath the parts already carry) become one GLB primitive each, mapped from '
                                                     'Principled Shader 2.0 to pbrMetallicRoughness (values glTF cannot hold are reported); '
                                                     'primitives without one share a default material; a uv2 attribute becomes TEXCOORD_1, Cd with vertex_colors true COLOR_0. '
                                                     'ROP FBX writes the same materials as Phong with their texture files. Copied to a new '
                                                     '<export folder>/<job id> when the server was started with BOUNDED_MCP_EXPORT_DIR.',
                                      'properties': {'format': {'type': 'string', 'enum': ['fbx', 'glb']},
                                                     'formats': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'uniqueItems': True,
                                                                 'items': {'type': 'string', 'enum': ['fbx', 'glb']}},
                                                     'split_names': {'type': 'boolean'},
                                                     'joint_axes': {'description': 'GLB joint rest frames: "bone" (default, the Houdini '
                                                                                   'bone frames, -Z along the bone, as in the FBX), '
                                                                                   '"world" (joints only placed at the bone heads, no rest '
                                                                                   'rotation), "skeleton" (the rotations in rig.skeleton: '
                                                                                   'basis, rotation or matrix, rows or columns found from '
                                                                                   'the bone directions, or quaternion [x, y, z, w]) or '
                                                                                   '{"reference": a .glb in the import folder}: the world '
                                                                                   'rotation of each joint with a bone\'s name, and the '
                                                                                   'nodes above its root, with unmatched names and position '
                                                                                   'differences reported. The skin is the same either way: '
                                                                                   'inverse binds follow the joints and the test pose is '
                                                                                   'checked on the GLB.',
                                                                    'oneOf': [{'type': 'string', 'enum': ['bone', 'world', 'skeleton']},
                                                                              {'type': 'object', 'additionalProperties': False, 'required': ['reference'],
                                                                               'properties': {'reference': {'type': 'object', 'additionalProperties': False,
                                                                                                            'required': ['file', 'sha256'],
                                                                                                            'properties': {'file': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\\.glb$'},
                                                                                                                           'sha256': sha}}}}]},
                                                     'mesh_names': {'type': 'string', 'enum': ['part', 'name'],
                                                                    'description': 'part (default): part_<id> or part_<id>__<Name>; name: '
                                                                                   'the name value alone with split_names, else the part '
                                                                                   'id (a name another mesh or bone has is refused)'},
                                                     'materials': materials_schema(sha),
                                                     'material_assign': {'type': 'array', 'minItems': 1, 'maxItems': 64,
                                                                         'description': 'materials on parts, later entries winning: a '
                                                                                        'whole part, or only its primitives with these '
                                                                                        'name values',
                                                                         'items': {'type': 'object', 'additionalProperties': False,
                                                                                   'required': ['part', 'material'],
                                                                                   'properties': {'part': {'type': 'string'}, 'material': {'type': 'string'},
                                                                                                  'names': {'type': 'array', 'minItems': 1, 'maxItems': 64,
                                                                                                            'items': {'type': 'string'}}}}},
                                                     'textures': {'type': 'string', 'enum': ['embed', 'file'],
                                                                  'description': 'GLB textures: embed (default, PNG inside the GLB) '
                                                                                 'or file (the GLB refers to the PNG copied next to it)'},
                                                     'vertex_colors': {'type': 'boolean', 'default': False,
                                                                       'description': 'GLB: write Cd and Alpha as vertex colours (COLOR_0, linear). Viewers multiply the '
                                                                                      'material with them, so leave it out when Cd only holds masks'},
                                                     'standalone_hip': {'type': 'boolean', 'default': False,
                                                                        'description': 'also write standalone.hip, one file that opens on another computer without the parts '
                                                                                       'folder: geometry locked inside, bones, morphs and materials live, with render also '
                                                                                       'the camera and lights; material PNGs lie next to it'},
                                                     'morph_normals': {'default': False, 'oneOf': [
                                                         {'type': 'boolean'}, {'type': 'string', 'enum': ['turn']},
                                                         {'type': 'object', 'additionalProperties': False, 'properties': {
                                                             'add_normals_to': {'type': 'string', 'enum': ['vertices', 'points'], 'default': 'vertices'},
                                                             'cusp_angle': {'type': 'number', 'minimum': 0, 'maximum': 180, 'default': 60},
                                                             'weighting': {'type': 'string', 'enum': ['angle', 'uniform', 'area'], 'default': 'angle'}}}],
                                                                       'description': 'GLB only: writes NORMAL deltas for every morph target '
                                                                                      '(base NORMAL + delta = the unit normal of the morphed shape, '
                                                                                      'recomputed with the Normal SOP settings of the base normals; one '
                                                                                      'delta per output vertex). true recovers those settings from the '
                                                                                      'base normals and refuses when they cannot be told apart; an object '
                                                                                      'gives them explicitly (checked against the base normals). turn '
                                                                                      'turns the base normals with the surface instead: for a mesh of '
                                                                                      'another tool (a .glb or .fbx part) or custom normals. '
                                                                                      'Default false: POSITION deltas only'},
                                                     'render': _render_schema(),
                                                     'glb_patch': {'type': 'object', 'required': ['reference'], 'additionalProperties': False,
                                                                   'properties': {'reference': {'type': 'object', 'required': ['file', 'sha256'],
                                                                                                'additionalProperties': False,
                                                                                                'properties': {'file': {'type': 'string', 'maxLength': 100},
                                                                                                               'sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'}}}},
                                                                   'description': 'export/patched.glb: a copy of the .glb a skinned part came from with only '
                                                                                  'its skin replaced (joints plus a node per added bone, inverse binds, '
                                                                                  'JOINTS_0/WEIGHTS_0 per original vertex); every other buffer view, '
                                                                                  'node, mesh, material and image stays byte-identical, checked on read-back'},
                                                     'hierarchy': hierarchy_schema(),
                                                     'accessories': accessories_schema(),
                                                     'attachments': {'type': 'array', 'minItems': 1, 'maxItems': 64, 'items': {
                                                         'type': 'object', 'required': ['name', 'part', 'primitive', 'barycentric', 'bone'],
                                                         'additionalProperties': False,
                                                         'properties': {'name': {'type': 'string', 'maxLength': 64},
                                                                        'part': {'type': 'string', 'description': 'a part id'},
                                                                        'primitive': {'type': 'integer', 'minimum': 0,
                                                                                      'description': 'primitive number of the part geometry after its names/groups filter'},
                                                                        'corners': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0},
                                                                                    'minItems': 3, 'maxItems': 3,
                                                                                    'description': 'vertices of that polygon making the triangle, default [0, 1, 2]'},
                                                                        'barycentric': {'type': 'array', 'items': {'type': 'number', 'minimum': 0},
                                                                                        'minItems': 3, 'maxItems': 3, 'description': 'weights of the 3 corners, sum 1'},
                                                                        'offset': {'type': 'number', 'minimum': -1, 'maximum': 1,
                                                                                   'description': 'metres along the face normal'},
                                                                        'bone': {'type': 'string', 'maxLength': 64, 'description': 'the parent bone'}}},
                                                                     'description': 'points fixed on a part surface (rest pose): position and right-handed frame '
                                                                                    '(Y face normal, X edge corner 0 to 1) in world and local to the bone (the GLB joint '
                                                                                    'read back, so joint_axes applies), in export/attachments.json; no bones are added'},
                                                     'colliders': {'type': 'array', 'minItems': 1, 'maxItems': 64, 'items': {
                                                         'type': 'object', 'required': ['bone', 'shape', 'radius'], 'additionalProperties': False,
                                                         'properties': {'bone': {'type': 'string', 'maxLength': 64, 'description': 'a bone of the rig (an added one too)'},
                                                                        'shape': {'type': 'string', 'enum': ['sphere', 'capsule']},
                                                                        'radius': {'type': 'number', 'exclusiveMinimum': 0},
                                                                        'center': dict(vec, description='sphere only'),
                                                                        'start': dict(vec, description='capsule only'),
                                                                        'end': dict(vec, description='capsule only')}},
                                                                   'description': 'collision shapes on bones for spring bones: {bone, shape "sphere", '
                                                                                  'radius, center} or {bone, shape "capsule", radius, start, end}, world '
                                                                                  'metres at rest; in the GLB joint extras (read back) and colliders.json'}}},
                           'variants': variants, 'rules': rules, 'rig': rig, 'parts': {'type': 'array', 'items': part, 'minItems': 1, 'maxItems': MAX_PARTS},
                           'delivery': {'type': 'string', 'enum': ['hip_bgeo']}}}


def worker_error(stderr):
    """The worker's last ValueError line (its own located refusal), printable ASCII, for the AI to act on."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^((?:[A-Za-z_]\w*\.)*[A-Za-z_]\w*): (.+)$', lines[-1]) if lines else None
    if not match:
        return None
    kind = match.group(1).split('.')[-1]
    text = match.group(2) if kind in ('ValueError', 'InputError') else '%s: %s' % (match.group(1), match.group(2))
    return ''.join(c for c in text if ' ' <= c <= '~')[:900]


_PATH = re.compile(r'(?:[A-Za-z]:\\+|\\\\)(?:[^\'"<>|:*?\\/,;]+\\+)*|[A-Za-z]:/(?:[^\s\'"/,;]+/)*|(?<![\w.$])/(?:[^\s\'"/]+/)+')


def plain_reason(text):
    """A refusal in one printable line without folders of this computer (their last part, the file name, stays)."""
    text = _PATH.sub('', ' '.join(str(text or '').split()))
    return ''.join(c for c in text if ' ' <= c <= '~')[:900].rstrip(' .') or None


def finish_assembly(run, args):
    """Parent, after the worker stopped: the report, the saved HIP and every part copy agree with the request."""
    import json
    spec = validate_assembly(args)
    out = os.path.join(str(run), 'artifacts')
    with open(os.path.join(out, 'ASSEMBLY.json'), 'rb') as handle:
        report = json.loads(handle.read(8 * 1024 * 1024).decode('utf-8'))
    if report.get('own_hip_reloaded') is not True:
        raise ValueError('assembly HIP was not reopened')
    hip = os.path.join(out, 'assembly.hip')
    if report['files']['assembly.hip'] != {'bytes': os.path.getsize(hip), 'sha256': _sha256(hip)}:
        raise ValueError('assembly.hip differs from the report')
    listed = report.get('parts') or []
    if [p.get('id') for p in listed] != [p['id'] for p in spec['parts']]:
        raise ValueError('assembly parts differ from the request')
    if sorted(os.listdir(os.path.join(out, FOLDER))) != sorted(p['id'] + '.bgeo.sc' for p in spec['parts']):
        raise ValueError('part copies differ from the request')
    from skinned_files import kind
    kinds = dict((p['id'], kind(p['source'].get('file', ''))) for p in spec['parts'])
    expected = sorted(i + k for i, k in kinds.items() if k)
    if sorted(os.listdir(os.path.join(out, SOURCES)) if os.path.isdir(os.path.join(out, SOURCES)) else []) != expected:
        raise ValueError('skinned file copies differ from the request')
    for part, item in zip(spec['parts'], listed):
        path = os.path.join(out, FOLDER, part['id'] + '.bgeo.sc')
        if kinds[part['id']]:
            original = os.path.join(out, SOURCES, part['id'] + kinds[part['id']])
            converted = (item.get('copy') or {}).get('converted') or {}
            if _sha256(original) != part['source']['sha256'] or item['copy']['sha256'] != part['source']['sha256'] \
                    or converted.get('sha256') != _sha256(path):
                raise ValueError('part %s copy or its converted geometry differs from the report' % part['id'])
        elif _sha256(path) != part['source']['sha256'] or item['copy']['sha256'] != part['source']['sha256']:
            raise ValueError('part %s copy does not have the requested SHA-256' % part['id'])
        if part['morphs']:
            from assembly_morphs import TOLERANCE
            morphs = item.get('morphs') or []
            if not morphs or any(not m.get('max_error', 1.) <= TOLERANCE for m in morphs):
                raise ValueError('part %s morphs were not checked' % part['id'])
        if part['final_check']:
            from final_scale import check_claim
            check_claim(item.get('final_check'), part['final_check'])
        if not 0 < item['points'] <= part['max_points']:
            raise ValueError('part %s point count is outside its max_points' % part['id'])
    from assembly_morph_source import finish as finish_morph_sources
    finish_morph_sources(spec, listed, out)
    if report['points'] > MAX_SCENE_POINTS:
        raise ValueError('scene exceeds its point limit')
    if 'variants' in spec and [v.get('id') for v in report.get('variants') or []] != [v['id'] for v in spec['variants']]:
        raise ValueError('assembly variants differ from the request')
    if 'rig' in spec:
        from assembly_rig import REST_TOLERANCE, POSE_TOLERANCE
        rig = report.get('rig') or {}
        ext = (kind(spec['rig']['skeleton']['file']) if 'skeleton' in spec['rig'] else None) or '.json'
        skeleton = os.path.join(out, 'rig', 'skeleton' + ext)
        if 'skeleton' not in spec['rig']:
            if os.path.exists(os.path.join(out, 'rig')):
                raise ValueError('a skeleton copy appeared without a skeleton file')
        elif os.listdir(os.path.join(out, 'rig')) != ['skeleton' + ext] or _sha256(skeleton) != spec['rig']['skeleton']['sha256'] \
                or (rig.get('skeleton') or {}).get('sha256') != spec['rig']['skeleton']['sha256']:
            raise ValueError('the rig skeleton copy differs from the request')
        for part, item in zip(spec['parts'], listed):
            if part['skin'] and not (item.get('rest_max_error', 1.) <= REST_TOLERANCE and item.get('weights')):
                raise ValueError('part %s was not checked in the rest pose' % part['id'])
            if part['skin'] and item.get('weights_unchanged') is not True:
                raise ValueError('part %s weights were not checked after its capture was renewed' % part['id'])
        if rig.get('recaptured') is not True:
            raise ValueError('the capture transforms were not renewed')
        _finish_chains(spec, rig, out)
        pose = rig.get('test_pose')
        if spec['rig'].get('test_pose') and not (pose and all(v <= POSE_TOLERANCE for v in pose['max_error'].values())):
            raise ValueError('the test pose was not checked')
    elif os.path.exists(os.path.join(out, 'rig')):
        raise ValueError('a rig folder appeared without a rig request')
    from assembly_fbx import FOLDER as EXPORT_FOLDER, check_report
    if 'export' in spec:
        check_report(spec, report, os.path.join(out, EXPORT_FOLDER))
        from file_export import deliver_exports
        delivered = deliver_exports(str(run), os.path.basename(str(run)), folder=EXPORT_FOLDER)
        if delivered is not None:
            report['export']['delivered_to'] = delivered
    elif os.path.exists(os.path.join(out, EXPORT_FOLDER)) or 'export' in report:
        raise ValueError('export files appeared without an export request')
    return report
