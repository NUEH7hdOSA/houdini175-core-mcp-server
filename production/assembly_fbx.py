"""assembly_job export: the reopened scene written as an ASCII FBX (ROP FBX) and/or a GLB (assembly_glb), each read back.

Every visible part is its own mesh named after its object (part_<id>, or part_<id>__<Name> per name with split_names):
skinned parts carry their Bone Deform skin (a Cluster per bone) and, with morphs, a blend shape channel per morph;
other parts are static meshes. Hidden objects (the capture calibration, variant objects, parts replaced by their
split meshes) are not written. The file is read back as text (fbx_ascii): bones and their bind positions, every mesh's
vertex count and positions, every point's weights, and every morph's per-point offsets. ROP FBX leaves out offsets
below about 1e-6; those are allowed and counted. With variants, variants.json lists the meshes each variant shows.
The GLB holds the same meshes (see assembly_glb). Worker side is Python 2.7; validate_export and check_report also
run in the parent.
"""
import json
import os
import re

FOLDER = 'export'
FILE = 'assembly.fbx'
GLB_FILE = 'assembly.glb'
FILES = {'fbx': FILE, 'glb': GLB_FILE}
VARIANTS = 'variants.json'
DRIVER = 'assembly_fbx'
KEYS = set(('format', 'formats', 'split_names', 'joint_axes', 'mesh_names', 'materials', 'material_assign', 'textures', 'vertex_colors', 'standalone_hip', 'colliders', 'render', 'attachments', 'morph_normals', 'hierarchy', 'accessories', 'glb_patch'))
VERTEX_TOLERANCE = 1e-5
WEIGHT_TOLERANCE = 1e-5
BONE_TOLERANCE = 1e-4
DELTA_TOLERANCE = 1e-5
DROPPED_TOLERANCE = 1e-5
SPLIT = '__'
GLB_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.glb\Z')
HEX = re.compile(r'^[0-9a-f]{64}\Z')
try:
    TEXT = basestring  # Python 2.7 worker: JSON strings are unicode
except NameError:
    TEXT = str


def _joint_axes(value, formats):
    from input_errors import InputError
    usage = ('needs "bone" (the Houdini bone frames), "world" (no rest rotation), "skeleton" (the rotations of the '
             'skeleton file) or {"reference": {"file": a .glb in the import folder, "sha256"}}')
    if isinstance(value, dict):
        ref = value.get('reference')
        if set(value) != set(('reference',)) or not isinstance(ref, dict) or set(ref) != set(('file', 'sha256')) \
                or not isinstance(ref['file'], TEXT) or not GLB_NAME.match(ref['file']) \
                or not isinstance(ref['sha256'], TEXT) or not HEX.match(ref['sha256']):
            raise InputError('export.joint_axes', usage)
        value = {'reference': {'file': str(ref['file']), 'sha256': str(ref['sha256'])}}
    elif value not in ('bone', 'world', 'skeleton'):
        raise InputError('export.joint_axes', usage)
    if 'glb' not in formats:
        raise InputError('export.joint_axes', 'only changes the GLB joints: add "glb" to the formats')
    return value if isinstance(value, dict) else str(value)


def validate_export(value, part_ids=(), rig=None, skinned=(), morphed=()):
    """The export block: format(s), split_names, joint_axes, mesh_names, materials; InputError says where."""
    from input_errors import InputError
    usage = ('takes {"format": "fbx" or "glb"} or {"formats": ["fbx", "glb"]} and optional split_names, joint_axes, '
             'mesh_names, materials with material_assign, textures')
    if not isinstance(value, dict) or set(value) - KEYS or ('format' in value) == ('formats' in value):
        raise InputError('export', usage)
    formats = [value['format']] if 'format' in value else value['formats']
    if not isinstance(formats, list) or not formats or not all(f in FILES for f in formats if isinstance(f, TEXT)) \
            or not all(isinstance(f, TEXT) for f in formats) or len(set(formats)) != len(formats):
        raise InputError('export.format' if 'format' in value else 'export.formats', usage)
    split = value.get('split_names', False)
    if not isinstance(split, bool):
        raise InputError('export.split_names', 'needs true or false')
    axes = _joint_axes(value['joint_axes'], formats) if 'joint_axes' in value else 'bone'
    if axes == 'skeleton' and 'skeleton' not in (rig or {}):
        raise InputError('export.joint_axes', '"skeleton" needs rig.skeleton (a skeleton file with rotations)')
    names = value.get('mesh_names', 'part')
    if names not in ('part', 'name'):
        raise InputError('export.mesh_names', 'needs "part" (part_<id>, part_<id>__<name>) or "name" (the name value '
                                              'alone with split_names, else the part id)')
    result = {'formats': sorted(str(f) for f in formats), 'split_names': split, 'joint_axes': axes,
              'mesh_names': str(names)}
    if ('materials' in value) != ('material_assign' in value):
        raise InputError('export.materials', 'materials and material_assign go together')
    if 'materials' in value:
        from assembly_materials import validate_materials
        result['materials'], result['material_assign'] = validate_materials(value['materials'], value['material_assign'],
                                                                            part_ids)
    textures = value.get('textures', 'embed')
    if textures not in ('embed', 'file'):
        raise InputError('export.textures', 'needs "embed" (PNG inside the GLB) or "file" (the GLB refers to the PNG '
                                            'next to it)')
    if 'textures' in value and 'glb' not in formats:
        raise InputError('export.textures', 'only changes the GLB: add "glb" to the formats')
    result['textures'] = str(textures)
    if 'vertex_colors' in value:
        if type(value['vertex_colors']) is not bool:
            raise InputError('export.vertex_colors', 'needs true or false')
        if 'glb' not in formats:
            raise InputError('export.vertex_colors', 'only changes the GLB: add "glb" to the formats')
        result['vertex_colors'] = value['vertex_colors']
    if 'standalone_hip' in value:
        if type(value['standalone_hip']) is not bool:
            raise InputError('export.standalone_hip', 'needs true or false')
        result['standalone_hip'] = value['standalone_hip']
    if 'colliders' in value:
        if not rig:
            raise InputError('export.colliders', 'needs a rig')
        from assembly_colliders import validate_colliders
        result['colliders'] = validate_colliders(value['colliders'])
    if 'attachments' in value:
        if not rig:
            raise InputError('export.attachments', 'needs a rig: attachments are given in a bone frame')
        from assembly_attachments import validate_attachments
        result['attachments'] = validate_attachments(value['attachments'], part_ids)
    if 'hierarchy' in value:
        if 'glb' not in formats:
            raise InputError('export.hierarchy', 'only changes the GLB: add "glb" to the formats')
        from assembly_hierarchy import validate_hierarchy
        result['hierarchy'] = validate_hierarchy(value['hierarchy'], part_ids, skinned, morphed, split, rig)
    if 'accessories' in value:
        if 'glb' not in formats:
            raise InputError('export.accessories', 'are GLB files: add "glb" to the formats')
        from assembly_accessory import check_bone_uses, validate_accessories
        result['accessories'] = validate_accessories(value['accessories'], skinned, rig, part_ids)
        check_bone_uses(result, rig['add_chains'])
    if 'render' in value:
        from assembly_render import validate_assembly_render
        result['render'] = validate_assembly_render(value['render'], rig)
    if 'morph_normals' in value:
        given = value['morph_normals']
        if isinstance(given, dict):
            from assembly_morph_normals import validate_settings
            given = validate_settings(given)
        elif given != 'turn' and not isinstance(given, bool):
            raise InputError('export.morph_normals', 'needs true, false, "turn" or the Normal SOP settings '
                             '{"add_normals_to": "vertices" or "points", "cusp_angle": 0-180, "weighting": "angle", "uniform" or "area"}')
        if given and 'glb' not in formats:
            raise InputError('export.morph_normals', 'only changes the GLB: add "glb" to the formats')
        result['morph_normals'] = given
    return result


def export_inputs(spec):
    """{file name: sha256} the export reads from the import folder (reference GLB, textures)."""
    from assembly_materials import texture_files
    found = texture_files(spec)
    axes = spec['export']['joint_axes']
    if isinstance(axes, dict):
        found[axes['reference']['file']] = axes['reference']['sha256']
    if 'glb_patch' in spec['export']:
        ref = spec['export']['glb_patch']['reference']
        found[ref['file']] = ref['sha256']
    return found


INPUT_LIMIT = 64 * 1024 * 1024


def import_input(folder, name):
    """Path of a reference GLB or texture PNG named by the export (its name already checked), or None."""
    path = os.path.join(folder, name)
    if name not in os.listdir(folder) or not os.path.isfile(path) or os.path.islink(path) or os.path.getsize(path) > INPUT_LIMIT:
        return None
    return path


def expected_files(spec):
    from assembly_materials import texture_files
    from assembly_colliders import FILE as COLLIDERS
    from assembly_render import FILE as RENDER
    return [FILES[f] for f in spec['export']['formats']] + ([VARIANTS] if 'variants' in spec else []) \
        + ([COLLIDERS] if spec['export'].get('colliders') else []) \
        + (['attachments.json'] if spec['export'].get('attachments') else []) \
        + ([RENDER] if 'render' in spec['export'] else []) + sorted(texture_files(spec)) \
        + ['accessory_%s.glb' % a['id'] for a in spec['export'].get('accessories') or []] \
        + (['joint_axes.json'] if 'glb' in spec['export']['formats'] and 'rig' in spec else []) \
        + (['patched.glb'] if 'glb_patch' in spec['export'] else []) \
        + (['standalone.hip'] if spec['export'].get('standalone_hip') else [])


def naming(mode):
    """Mesh (and object) name of a part, or of one name of it with split_names."""
    if mode == 'part':
        return mesh_name
    return lambda part_id, name=None: part_id if name is None else name


def mesh_name(part_id, name=None):
    return 'part_' + part_id + ('' if name is None else SPLIT + name)


def variant_meshes(variants, split, names, files=(FILE,), name_of=None):
    """variants.json content: per variant the meshes it shows. Without split_names a part shown with some names
    hidden is still one mesh; those names are listed so a game can see that it cannot hide them by mesh."""
    name_of = name_of or mesh_name
    out = []
    for variant in variants:
        shown, partial = [], {}
        for part, entry in sorted(variant['visible'].items()):
            mode, listed = entry['mode'], set(entry['names'])
            if split and names[part]:
                shown.extend(name_of(part, n) for n in sorted(names[part])
                             if (n not in listed if mode == 'all' else n in listed))
            else:
                shown.append(name_of(part))
                if listed:
                    partial[name_of(part)] = {'hidden_names' if mode == 'all' else 'only_names': sorted(listed)}
        item = {'id': variant['id'], 'meshes': shown}
        if partial:
            item['not_hideable_by_mesh'] = partial
        out.append(item)
    return {'files': list(files), 'split_names': split, 'variants': out}


def _distance(a, b, i, j):
    return sum((a[i + k] - b[j + k]) ** 2 for k in range(3)) ** .5


def compare_mesh(mesh, expected):
    """Read-back numbers of one FBX mesh against what was exported; ValueError when outside the tolerances.

    expected: {'P': flat positions, 'weights': per point {bone: weight} or None, 'morphs': [(name, flat offsets)]}."""
    P, count = expected['P'], len(expected['P']) // 3
    if len(mesh['vertices']) != len(P):
        raise ValueError('has %d vertices in the FBX, %d points in the scene' % (len(mesh['vertices']) // 3, count))
    result = {'points': count, 'vertex_max_error': max([_distance(mesh['vertices'], P, i, i) for i in range(0, len(P), 3)] or [0.])}
    if result['vertex_max_error'] > VERTEX_TOLERANCE:
        raise ValueError('FBX positions differ by %.6g' % result['vertex_max_error'])
    if expected['weights'] is None:
        if mesh['clusters']:
            raise ValueError('is skinned in the FBX but not in the scene')
    else:
        read = [dict() for _ in range(count)]
        for cluster in mesh['clusters']:
            for index, weight in zip(cluster['indexes'], cluster['weights']):
                read[index][cluster['bone']] = read[index].get(cluster['bone'], 0.) + weight
        worst = 0.
        for got, want in zip(read, expected['weights']):
            for bone in set(got) | set(want):
                worst = max(worst, abs(got.get(bone, 0.) - want.get(bone, 0.)))
        if worst > WEIGHT_TOLERANCE:
            raise ValueError('FBX weights differ by %.6g' % worst)
        result.update(clusters=len(mesh['clusters']), weight_max_error=worst)
    channels = dict((c['name'][:-len('_channel')] if c['name'].endswith('_channel') else c['name'], c) for c in mesh['channels'])
    from assembly_spec import node_name
    if sorted(channels) != sorted(node_name(n) for n, _ in expected['morphs']):
        raise ValueError('FBX blend shape channels %s differ from the morphs %s'
                         % (', '.join(sorted(channels)[:8]), ', '.join(n for n, _ in expected['morphs'][:8])))
    morphs = []
    for name, offsets in expected['morphs']:
        channel = channels[node_name(name)]
        listed = set(channel['indexes'])
        error = max([_distance(channel['deltas'], offsets, 3 * k, 3 * i) for k, i in enumerate(channel['indexes'])] or [0.])
        dropped = [sum(offsets[3 * i + k] ** 2 for k in range(3)) ** .5 for i in range(count) if i not in listed]
        dropped = [d for d in dropped if d > 0.]
        item = {'name': name, 'channel': channel['name'], 'points': len(listed), 'max_error': error,
                'dropped_points': len(dropped), 'largest_dropped': max(dropped or [0.])}
        if error > DELTA_TOLERANCE or item['largest_dropped'] > DROPPED_TOLERANCE:
            raise ValueError('FBX blend shape %s differs by %.6g (largest left-out offset %.6g)'
                             % (name, error, item['largest_dropped']))
        morphs.append(item)
    if morphs:
        result['morphs'] = morphs
    return result


def check_report(spec, report, folder):
    """Parent: the export folder holds exactly the reported files with their hashes, and the read-back passed."""
    import hashlib
    export = report.get('export')
    if not isinstance(export, dict) or export.get('checked') is not True:
        raise ValueError('the export was not read back')
    formats = spec['export']['formats']
    expected = expected_files(spec)
    if not os.path.isdir(folder) or sorted(os.listdir(folder)) != sorted(expected) or sorted(export.get('files') or {}) != sorted(expected):
        raise ValueError('export files differ from the request')
    for name in expected:
        with open(os.path.join(folder, name), 'rb') as handle:
            data = handle.read()
        if export['files'][name] != {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}:
            raise ValueError('%s differs from the report' % name)
    if 'fbx' in formats and (not (export.get('fbx') or {}).get('meshes')
                             or any(m.get('vertex_max_error', 1.) > VERTEX_TOLERANCE for m in export['fbx']['meshes'])):
        raise ValueError('the FBX meshes were not checked')
    if 'glb' in formats:
        from glb_io import read_glb
        meshes = (export.get('glb') or {}).get('meshes') or []
        if not meshes or any(m.get('position_max_error', 1.) > VERTEX_TOLERANCE for m in meshes):
            raise ValueError('the GLB meshes were not checked')
        with open(os.path.join(folder, GLB_FILE), 'rb') as handle:
            read = read_glb(handle.read())
        if sorted(read['meshes']) != sorted(m['name'] for m in meshes):
            raise ValueError('the GLB meshes differ from the report')
        if any(isinstance(i, TEXT) and i not in expected for i in read['images']):
            raise ValueError('the GLB refers to a texture that is not next to it')
        if 'hierarchy' in spec['export']:
            from assembly_hierarchy import check_parent
            check_parent(spec['export']['hierarchy'], export['glb'].get('hierarchy'), read['document'])
        if 'accessories' in spec['export']:
            from assembly_accessory import check_parent as check_accessories
            from skinned_files import kind
            skeleton = os.path.join(os.path.dirname(folder), 'rig', 'skeleton' + (kind(spec['rig']['skeleton']['file']) or '.json'))
            check_accessories(spec, export['glb'], folder, skeleton)
    if 'glb_patch' in spec['export']:
        from glb_io import read_glb
        with open(os.path.join(folder, 'patched.glb'), 'rb') as handle:
            read_glb(handle.read())
        if (export.get('glb_patch') or {}).get('checked') is not True:
            raise ValueError('the patched GLB was not read back')
    if spec['export'].get('standalone_hip') and (export.get('standalone_hip') or {}).get('opened_alone') is not True:
        raise ValueError('the standalone HIP was not opened on its own')
    if 'render' in spec['export']:
        from assembly_render import FILE as RENDER
        from render_png import read_png
        with open(os.path.join(folder, RENDER), 'rb') as handle:
            image = read_png(handle.read())
        if [image['width'], image['height']] != list(spec['export']['render']['settings']['resolution']) or image['max'] <= 0:
            raise ValueError('the render image differs from the request or is black')
    return export


def _point_weights(hou, geo, regions):
    from assembly_rig import weights
    pairs, _ = weights(geo, len(regions))
    return [dict((regions[r][0], w) for r, w in point) for point in pairs]


def _offsets(geo, attribute, kind):
    values = geo.pointFloatAttribValues(attribute)
    if kind == 'delta':
        return list(values)
    P = geo.pointFloatAttribValues('P')
    return [a - b for a, b in zip(values, P)]


def export_assembly(hou, spec, nodes, bones, regions, out, build_part, cook, variants=None, skeleton=None,
                    import_folder=None):
    """Worker, after the reopened scene was compared: write, read back and report the requested export files.

    nodes: {part id: (obj, source, last, pack, blend)} of the reopened scene; build_part(parent, part, obj_name,
    morph_filter) builds one more part object like the job's own (used per name with split_names)."""
    export = spec['export']
    split = export['split_names']
    name_of = naming(export['mesh_names'])
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    made, rules = {}, export.get('material_assign') or []
    if export.get('materials'):
        from assembly_materials import build_materials
        made = build_materials(hou, export['materials'], folder, import_folder)
    from assembly_materials import assign_materials
    plan, names = [], {}
    for part in spec['parts']:
        obj, source, last, pack, blend = nodes[part['id']]
        geo = cook(source, 'part ' + part['id'])
        present = sorted(set(geo.primStringAttribValues('name'))) if geo.findPrimAttrib('name') else []
        names[part['id']] = present
        if not split or not present:
            if obj.name() != name_of(part['id']):
                _rename(hou, obj, name_of(part['id']), part['id'])
            if blend is not None:
                blend.setName(obj.name())
            source = assign_materials(hou, obj, source, part['id'], rules, made)
            plan.append((obj.name(), part, source, blend, obj))
            continue
        if '' in present:
            raise ValueError('split_names: part %s has primitives without a name' % part['id'])
        obj.setDisplayFlag(False)
        for name in present:
            def keep(geo, pairs, kind=(part.get('morphs') or {}).get('kind')):
                return [p for p in pairs if any(abs(v) > 0. for v in _offsets(geo, p[1], kind))]
            piece = dict(part, names=[name], piece=name)
            target = name_of(part['id'], name)
            _free(hou, target, part['id'], name)
            piece_nodes = build_part(obj.parent(), piece, target, keep)
            if piece_nodes[0].name() != target:
                raise ValueError('export.mesh_names: the mesh name %s of part %s could not be used' % (target, part['id']))
            if piece_nodes[4] is not None:
                piece_nodes[4].setName(piece_nodes[0].name())
            piece_source = assign_materials(hou, piece_nodes[0], piece_nodes[1], part['id'], rules, made, True)
            plan.append((piece_nodes[0].name(), piece, piece_source, piece_nodes[4], piece_nodes[0]))
    report = {'formats': spec['export']['formats'], 'split_names': split, 'checked': True}
    files = {}
    if 'fbx' in report['formats']:
        files[FILE] = os.path.join(folder, FILE)
        report['fbx'] = _export_fbx(hou, plan, bones, regions, cook, files[FILE], split)
        pose = (spec.get('rig') or {}).get('test_pose')
        if pose and bones:
            report['fbx']['test_pose'] = _fbx_pose(hou, plan, bones, files[FILE], pose)
        report['fbx']['materials'] = _fbx_materials(files[FILE], plan)
    if 'glb' in report['formats']:
        from assembly_glb import export_glb
        glb_plan = [(name, part, source, obj, (part.get('morph_pairs') or []) if blend is not None else [],
                     (part.get('morphs') or {}).get('kind')) for name, part, source, blend, obj in plan]
        files[GLB_FILE] = os.path.join(folder, GLB_FILE)
        original = None
        if export.get('accessories'):
            from assembly_accessory import file_name, original_skeleton
            from skinned_files import kind as file_kind
            original = original_skeleton(os.path.join(out, 'rig', 'skeleton' + (file_kind(spec['rig']['skeleton']['file']) or '.json')),
                                         spec['rig'].get('unit'))
            heads = dict((b['id'], b['head']) for b in skeleton)
            original = [dict(b, head=heads.get(b['id']) if b['head'] is None else b['head']) for b in original]
            files.update((file_name(a['id']), os.path.join(folder, file_name(a['id']))) for a in export['accessories'])
        report['glb'] = export_glb(hou, glb_plan, bones, regions, cook, folder, export, skeleton, import_folder,
                                   (spec.get('rig') or {}).get('test_pose'), (spec.get('rig') or {}).get('basis'),
                                   (spec.get('rig') or {}).get('add_chains'), original)
        if bones:
            from assembly_glb import REST_DELTAS_FILE
            files[REST_DELTAS_FILE] = os.path.join(folder, REST_DELTAS_FILE)
    if export.get('colliders'):
        from assembly_colliders import FILE as COLLIDERS, write_listing
        files[COLLIDERS] = os.path.join(folder, COLLIDERS)
        from assembly_spec import node_name
        unknown = sorted(c['bone'] for c in export['colliders'] if node_name(c['bone']) not in (bones or {}))
        if unknown:
            raise ValueError('export.colliders: %s are not bones of the rig' % ', '.join(unknown[:8]))
        write_listing(files[COLLIDERS], export['colliders'], (report.get('glb') or {}).pop('collider_shapes', None))
        report['colliders'] = {'count': len(export['colliders']),
                               'glb_max_error': (report.get('glb') or {}).get('collider_max_error')}
    if export.get('attachments'):
        from assembly_attachments import FILE as ATTACHMENTS, attach, houdini_lookup, write_listing as write_attachments
        if 'glb' in report['formats']:
            from glb_io import read_glb
            with open(files[GLB_FILE], 'rb') as handle:
                read = read_glb(handle.read())
            worlds, names = read['joints'], sorted(read['joints'])
        else:
            worlds = dict((n, tuple(b.worldTransform().asTuple())) for n, b in bones.items())
            names = None
        records, attached = attach(export['attachments'], houdini_lookup(hou, nodes, cook), worlds, names,
                                   len(bones) - sum(len(a['joints']) - 1 for a in (report.get('glb') or {}).get('accessories') or []))
        attached['bone_frames'] = 'glb joints read back' if names is not None else 'houdini bones (no glb)'
        files[ATTACHMENTS] = os.path.join(folder, ATTACHMENTS)
        write_attachments(files[ATTACHMENTS], records, attached)
        report['attachments'] = dict(attached, local=dict((k, v['local']) for k, v in sorted(records.items())[:16]))
    if variants is not None:
        listing = variant_meshes(variants, split, names, [FILES[f] for f in report['formats']], name_of)
        files[VARIANTS] = os.path.join(folder, VARIANTS)
        with open(files[VARIANTS], 'w') as handle:
            json.dump(listing, handle, indent=2, sort_keys=True)
    from assembly_materials import texture_files
    for name in texture_files(spec):
        files[name] = os.path.join(folder, name)
    report['mesh_names'] = export['mesh_names']
    if 'glb_patch' in export:
        from assembly_glb_patch import FILE as PATCHED, write_patch
        files[PATCHED] = os.path.join(folder, PATCHED)
        report['glb_patch'] = write_patch(hou, spec, nodes, bones, regions, cook, skeleton, import_folder, files[PATCHED])
    if 'render' in export:
        from assembly_render import FILE as RENDER, render_assembly
        report['render'] = render_assembly(hou, export['render'], bones, out, folder)
        files[RENDER] = os.path.join(folder, RENDER)
    import hashlib
    report['files'] = {}
    for name, file_path in files.items():
        with open(file_path, 'rb') as handle:
            data = handle.read()
        report['files'][name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return report


def _free(hou, target, part_id, name=None):
    """export.mesh_names: refuse a mesh name that is not a node name or that another node in /obj already has."""
    from assembly_spec import node_name
    where = 'part %s' % part_id + ('' if name is None else ' name %s' % name)
    if node_name(target) != target:
        raise ValueError('export.mesh_names: %s gives the mesh name %s, which is not a Houdini node name' % (where, target))
    for parent in ('/obj', '/obj/Rig'):
        node = hou.node(parent)
        if node is not None and node.node(target) is not None:
            raise ValueError('export.mesh_names: %s gives the mesh name %s, which another mesh or bone already has '
                             '(%s)' % (where, target, node.node(target).path()))


def _rename(hou, obj, target, part_id):
    _free(hou, target, part_id)
    obj.setName(target)


def _fbx_materials(path, plan):
    """Materials and textures ROP FBX wrote (it writes Principled Shaders as Phong with colors and texture files)."""
    with open(path, 'rb') as handle:
        text = handle.read().decode('utf-8', 'replace')
    materials = sorted(set(re.findall(r'\n\tMaterial: \d+, "Material::([^"]*)"', text)))
    textures = sorted(set(os.path.basename(t.replace('\\\\', '/').replace('\\', '/'))
                          for t in re.findall(r'\n\t\tRelativeFilename: "([^"]*)"', text)))
    return {'materials': materials, 'texture_files': textures,
            'note': 'ROP FBX writes Phong materials (diffuse, emissive, opacity, texture file paths); roughness and '
                    'metallic are not carried'}


def _fbx_pose(hou, plan, bones, path, pose):
    """Rotate pose['bone'] in Houdini; pose the read-back FBX from its own Models and clusters (fbx_pose) with the
    same world change, and compare the skinned vertices with Houdini's deform. Vertices weighted to no moved bone must
    stay put in both. Returns the report numbers."""
    import fbx_ascii
    import fbx_pose
    from assembly_glb import STILL_TOLERANCE
    from assembly_rig import POSE_TOLERANCE
    from assembly_spec import node_name
    from glb_io import inverse, multiply
    name = node_name(pose['bone'])
    bone = bones[name]
    rest = tuple(bone.worldTransform().asTuple())
    before = bone.parmTuple('r').eval()
    bone.parmTuple('r').set([a + b for a, b in zip(before, pose['rotate'])])
    try:
        delta = multiply(tuple(bone.worldTransform().asTuple()), inverse(rest))
        shapes = {}
        for mesh, part, source, blend, obj in plan:
            if part['skin']:
                node = obj.displayNode()
                node.cook(force=True)
                shapes[mesh] = node.geometry().pointFloatAttribValues('P')
    finally:
        bone.parmTuple('r').set(before)
    with open(path, 'rb') as handle:
        tree = fbx_ascii.parse(handle.read().decode('utf-8', 'replace'))
    posed = fbx_pose.pose(tree, fbx_ascii.meshes(tree), name, delta)
    worst, still, motion, result = 0., 0, 0., []
    for mesh, (P, Q, unmoved) in sorted(posed['meshes'].items()):
        target = shapes[mesh]
        error = max([abs(a - b) for a, b in zip(Q, target)] or [0.])
        for v, keep in enumerate(unmoved):
            if keep:
                still += 1
                motion = max(motion, max(abs(Q[3 * v + a] - P[3 * v + a]) for a in range(3)),
                             max(abs(target[3 * v + a] - P[3 * v + a]) for a in range(3)))
        worst = max(worst, error)
        result.append({'name': mesh, 'max_error': error})
    if posed['bind_rest_max_error'] > BONE_TOLERANCE:
        raise ValueError('FBX bones at rest differ from their cluster binds by %.6g' % posed['bind_rest_max_error'])
    if worst > POSE_TOLERANCE:
        raise ValueError('FBX test pose differs from Houdini by %.6g' % worst)
    if motion > STILL_TOLERANCE:
        raise ValueError('FBX test pose moves vertices weighted to no moved bone by %.6g' % motion)
    return {'bone': pose['bone'], 'rotate': pose['rotate'], 'vertex_max_error': worst, 'meshes': result,
            'bind_rest_max_error': posed['bind_rest_max_error'], 'unmoved_vertices': still, 'unmoved_max_motion': motion}


def _export_fbx(hou, plan, bones, regions, cook, path, split):
    """ROP FBX of the visible objects, read back mesh by mesh."""
    import fbx_ascii
    driver = hou.node('/out').createNode('filmboxfbx', DRIVER)
    for parm, value in (('sopoutput', path.replace('\\', '/')), ('startnode', '/obj'), ('exportkind', 1),
                        ('forceskindeform', 1), ('forceblendshape', 1), ('invisobj', 'nonodes'), ('exportendeffectors', 0)):
        driver.parm(parm).set(value)
    driver.render()
    if driver.errors() or not os.path.isfile(path):
        raise ValueError('ROP FBX did not write the export: %s' % ' '.join(driver.errors())[:300])
    with open(path, 'rb') as handle:
        fbx = fbx_ascii.parse(handle.read().decode('utf-8', 'replace'))
    read_meshes = fbx_ascii.meshes(fbx)
    if sorted(read_meshes) != sorted(m[0] for m in plan):
        raise ValueError('FBX meshes %s differ from the parts %s' % (', '.join(sorted(read_meshes)[:8]), ', '.join(sorted(m[0] for m in plan)[:8])))
    report_meshes = []
    for name, part, source, blend, _ in plan:
        geo = cook(source, 'mesh ' + name)
        kind = (part.get('morphs') or {}).get('kind')
        pairs = part.get('morph_pairs') or []
        if blend is None:
            pairs = []
        expected = {'P': geo.pointFloatAttribValues('P'), 'weights': _point_weights(hou, geo, regions) if part['skin'] else None,
                    'morphs': [(m, _offsets(geo, a, kind)) for m, a in pairs]}
        try:
            item = compare_mesh(read_meshes[name], expected)
        except ValueError as error:
            raise ValueError('FBX mesh %s %s' % (name, error))
        report_meshes.append(dict(item, name=name, part=part['id'], names=part['names'] if split else None, skinned=part['skin']))
    read_bones = fbx_ascii.bones(fbx)
    if sorted(read_bones) != sorted(bones or {}):
        raise ValueError('FBX bones %s differ from the rig' % ', '.join(sorted(set(read_bones) ^ set(bones))[:8]))
    worst = 0.
    for mesh in read_meshes.values():
        for cluster in mesh['clusters']:
            head = bones[cluster['bone']].worldTransform().extractTranslates()
            worst = max(worst, max(abs(cluster['link'][12 + k] - head[k]) for k in range(3)))
    if worst > BONE_TOLERANCE:
        raise ValueError('FBX bind positions of the bones differ by %.6g' % worst)
    from assembly_glb import _same_tree
    ids = dict((v, k) for k, v in read_bones.items())
    up = {}
    for parent_id, kids in fbx['children'].items():
        for kid in kids:
            if parent_id in ids:
                up[kid] = parent_id
    tree = _same_tree('FBX', dict((n, ids.get(up.get(i))) for n, i in read_bones.items()), bones or {})
    return {'bones': len(read_bones), 'bone_position_max_error': worst, 'meshes': report_meshes, 'skeleton': tree}
