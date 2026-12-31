"""Reading geometry files from the user's import folder (File SOP and Alembic SOP nodes).

The folder comes from the server's start-up environment (BOUNDED_MCP_IMPORT_DIR), never from a request; a
request names only a plain file name directly inside it.  list_import_files lists the folder without starting
Houdini.  The worker copies each named file into artifacts/imports (hashing it, with a size limit) and the
File/Alembic SOP reads $HIP/imports/<file>, so the saved HIP and its inputs stay together.  max_points is the
declared point budget, checked after the node cooks.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import os
import re

IMPORT_DIR_ENV = 'BOUNDED_MCP_IMPORT_DIR'
FILE = r'^[A-Za-z0-9][A-Za-z0-9 _.-]{0,95}$'
FILE_RE = re.compile(FILE)
# .fbx: the File SOP reads every mesh of the file in world space, with a name primitive attribute per object.
GEOMETRY_EXTENSIONS = ('.bgeo', '.bgeo.sc', '.obj', '.ply', '.stl', '.fbx')
ALEMBIC_EXTENSIONS = ('.abc',)
SKINNED_EXTENSIONS = ('.glb',)
DATA_EXTENSIONS = ('.json',)  # skeletons of assembly_job and motions of motion_check
MAX_FILES = 64
MAX_BYTES = 256 * 1024 * 1024
KINDS = ('file_import', 'alembic_import', 'job_output', 'turnaround_body')
FOLDER = 'imports'


def import_dir(environ=None):
    folder = (os.environ if environ is None else environ).get(IMPORT_DIR_ENV, '')
    if not folder or not os.path.isabs(folder) or not os.path.isdir(folder):
        raise ValueError('No import folder is configured; the user can start the server with ' + IMPORT_DIR_ENV +
                         ' set to a folder of geometry files')
    return folder


def _allowed(name):
    from render_spec import MAP_EXTENSIONS
    lower = name.lower()
    return lower.endswith(GEOMETRY_EXTENSIONS + ALEMBIC_EXTENSIONS + SKINNED_EXTENSIONS + DATA_EXTENSIONS + MAP_EXTENSIONS)


def _node(name):
    from render_spec import MAP_EXTENSIONS
    lower = name.lower()
    if lower.endswith(ALEMBIC_EXTENSIONS):
        return 'alembic_import'
    if lower.endswith(SKINNED_EXTENSIONS):
        return 'assembly_job'
    if lower.endswith(DATA_EXTENSIONS):
        return 'assembly_job rig.skeleton or motion_check'
    return 'render.environment_map' if lower.endswith(MAP_EXTENSIONS) else 'file_import'


def import_files(folder):
    found = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        if FILE_RE.match(name) and '..' not in name and _allowed(name) and os.path.isfile(path) and not os.path.islink(path):
            found.append((name, path))
    return found[:MAX_FILES]


def import_listing():
    """list_import_files: names and sizes, no Houdini needed."""
    folder = import_dir()
    files = []
    for name, path in import_files(folder):
        try:
            size = os.path.getsize(path)
        except OSError:
            files.append({'file': name, 'readable': False, 'error': 'file_unreadable'})
            continue
        entry = {'file': name, 'bytes': size, 'too_large': size > MAX_BYTES, 'node': _node(name), 'sha256': None}
        if size <= MAX_BYTES:
            try:
                entry['sha256'] = _file_sha256(path)
            except OSError:
                entry.update(readable=False, error='file_unreadable')
        files.append(entry)
    return {'import_files': files,
            'note': 'Use file_import (bgeo, bgeo.sc, obj, ply, stl, fbx) or alembic_import (abc) nodes with file set to one '
                    'of these names and a max_points budget; images (hdr, exr, rat, pic, tif, png, jpg) go in '
                    'render.environment_map; front, side and back pictures of a body in turnaround_body and paint (png, jpg, tif). Files are copied into the job before they are read. .fbx and .glb '
                    'files with skins are also assembly_job part sources and skeletons (bones and weights kept); assembly_job, '
                    'weights_from, .json skeletons, joint_axes references and textures name a file as {"file", "sha256"} with the sha256 '
                    'listed here.'}


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def import_path(name):
    return '$HIP/' + FOLDER + '/' + name


def display_name(item):
    """The file a node reads, as named inside artifacts/imports."""
    if item['type'] == 'job_output':
        from job_outputs import copy_name
        return copy_name(item['params']['job'], item['params'].get('part'), item['params'].get('format'))
    if item['type'] == 'turnaround_body':
        from turnaround_spec import mesh_file
        return mesh_file(item['id'])
    return item['params']['file']


def import_controls(item):
    p = item['params']
    if item['type'] in ('job_output', 'turnaround_body'):
        return [('filemode', 'menu', 'read'), ('file', 'text', import_path(display_name(item)))]
    if item['type'] == 'file_import':
        return [('filemode', 'menu', 'read'), ('file', 'text', import_path(p['file']))]
    return [('fileName', 'text', import_path(p['file'])), ('loadmode', 'menu', 'houdini'), ('polysoup', 'menu', 'none'),
            ('frame', 'scalar', float(p['frame'])), ('fps', 'scalar', 24.)]


def validate_imports(result):
    """[file names] the job reads, after checking each node's extension; [] when there are none."""
    names = []
    for node in result['nodes']:
        if node['type'] not in KINDS or node['type'] == 'turnaround_body':
            continue
        if node['type'] == 'job_output':
            name = display_name(node)
            if name not in names:
                names.append(name)
            continue
        name = node['params']['file']
        if name.lower().startswith('job_'):
            raise ValueError('Import file names starting with job_ are kept for job_output copies')
        lower = name.lower()
        if '..' in name or not FILE_RE.match(name):
            raise ValueError('Import files are plain names inside the import folder')
        if node['type'] == 'file_import' and not lower.endswith(GEOMETRY_EXTENSIONS):
            raise ValueError('file_import reads ' + ', '.join(GEOMETRY_EXTENSIONS) + ' files')
        if node['type'] == 'alembic_import' and not lower.endswith(ALEMBIC_EXTENSIONS):
            raise ValueError('alembic_import reads .abc files')
        if name not in names:
            names.append(str(name))
    from sculpt_spec import images
    from turnaround_spec import files, made_files
    made = made_files(result)
    if set(n.lower() for n in names) & set(made):
        raise ValueError('An import file has the name of a mesh this job makes: ' + ', '.join(made))
    for name in images(result['nodes']) + files(result):
        if name not in names:
            names.append(name)
    from part_labels import COPY, files as part_files
    if any(COPY.match(name) for name in names):
        raise ValueError('Import file names review_<sha256>.obj are kept for the parts of model reviews')
    return names + part_files(result['nodes'])


def _made_pictures(graph):
    """The pictures and meshes of picture_generate that turnaround_body and paint read."""
    from job_outputs import MESH_RE, PICTURE_RE
    from turnaround_spec import files
    return sorted(set(name for name in files(graph) if PICTURE_RE.match(name) or MESH_RE.match(name)))


def _folder_names(graph):
    from cop_image import copy_name, images
    from turnaround_spec import made_files
    jobs = set(made_files(graph))
    jobs.update(display_name(n) for n in graph.get('nodes', ()) if n['type'] == 'job_output')
    jobs.update(copy_name(p) for p in images(graph) if p['job'])
    from part_labels import files as part_files
    jobs.update(part_files(graph.get('nodes', ())))
    jobs.update(_made_pictures(graph))
    return [name for name in graph.get('imports') or [] if name not in jobs]


def check_imports_exist(graph, runs=None):
    """Parent, before a worker starts."""
    if runs is not None and any(n['type'] == 'job_output' for n in graph.get('nodes', ())):
        from job_outputs import check_job_outputs
        check_job_outputs(graph, runs)
    if runs is not None:
        from cop_image import check_job_images
        check_job_images(graph, runs)
        from job_outputs import made_picture
        for name in _made_pictures(graph):
            made_picture(runs, name)
        from part_labels import check_sources
        check_sources(graph, os.path.dirname(runs))
    names = _folder_names(graph)
    if not names:
        return
    files = dict(import_files(import_dir()))
    for name in names:
        if name not in files:
            raise ValueError('Not in the import folder: ' + name)
        if os.path.getsize(files[name]) > MAX_BYTES:
            raise ValueError('Import file exceeds the size limit: ' + name)


def _copy(source, target):
    digest = hashlib.sha256()
    size = 0
    with open(source, 'rb') as src:
        with open(target, 'wb') as dst:
            while True:
                block = src.read(1 << 20)
                if not block:
                    break
                size += len(block)
                if size > MAX_BYTES:
                    raise ValueError('Import file exceeds the size limit: ' + os.path.basename(source))
                digest.update(block)
                dst.write(block)
    return {'file': os.path.basename(target), 'bytes': size, 'sha256': digest.hexdigest()}


def copy_imports(hou, graph, out):
    """Worker: copy the named files into artifacts/imports and point $HIP at artifacts before anything cooks."""
    names = graph.get('imports') or []
    if not names:
        return None
    folder_names = _folder_names(graph)
    files = dict(import_files(import_dir())) if folder_names else {}
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    copied = []
    for name in folder_names:
        if name not in files:
            raise ValueError('Not in the import folder: ' + name)
        copied.append(_copy(files[name], os.path.join(folder, name)))
    from job_outputs import worker_source
    for item in graph['nodes']:
        if item['type'] != 'job_output' or os.path.exists(os.path.join(folder, display_name(item))):
            continue
        p = item['params']
        record = _copy(worker_source(out, p['job'], p['sha256'], p.get('part'), p.get('format')), os.path.join(folder, display_name(item)))
        if record['sha256'] != p['sha256']:
            raise ValueError('job_output %s: the copied file does not have the requested SHA-256' % item['id'])
        copied.append(record)
    from part_labels import KINDS as LABEL_KINDS, copy_name as parts_copy, source_path
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(out))))
    for item in graph['nodes']:
        if item['type'] in LABEL_KINDS and not os.path.exists(os.path.join(folder, parts_copy(item['params']))):
            record = _copy(source_path(base, item['params']), os.path.join(folder, parts_copy(item['params'])))
            if record['sha256'] != item['params']['sha256']:
                raise ValueError('%s: the parts file of the review changed' % item['id'])
            copied.append(record)
    from cop_image import copy_job_images
    copied += copy_job_images(graph, out, folder, _copy)
    from job_outputs import made_picture
    for name in _made_pictures(graph):
        path, sha256 = made_picture(os.path.dirname(os.path.dirname(os.path.abspath(out))), name)
        copied.append(_copy(path, os.path.join(folder, name)))
        if copied[-1]['sha256'] != sha256:
            raise ValueError('%s changed while it was copied' % name)
    from turnaround_build import build_turnarounds
    copied += build_turnarounds(hou, graph, folder)
    copied.sort(key=lambda record: names.index(record['file']))
    # The HIP is saved into artifacts later; until then $HIP must already point there.
    hou.hscript('set -g HIP = "%s"' % out.replace('\\', '/'))
    return copied


def check_import_budgets(graph, nodes):
    for item in graph['nodes']:
        if item['type'] in KINDS:
            node = nodes[item['id']]
            node.cook(force=True)
            if node.errors():
                raise ValueError('Import node %s could not read %s' % (item['id'], display_name(item)))
            points = len(node.geometry().points())
            if item['type'] != 'turnaround_body' and points > item['params']['max_points']:
                raise ValueError('Import node %s read %d points, more than its max_points %d'
                                 % (item['id'], points, item['params']['max_points']))


def verified_imports(job, request, report):
    """Parent: artifacts/imports holds exactly the requested files, with the hashes the worker reported."""
    import json
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    names = graph.get('imports') or []
    folder = os.path.join(job, 'artifacts', FOLDER)
    if not names:
        if os.path.exists(folder) or 'imports' in report:
            raise ValueError('Unrequested import copies')
        return None
    claimed = report.get('imports')
    if not isinstance(claimed, list) or sorted(os.listdir(folder)) != sorted(names):
        raise ValueError('Import copies differ from the request')
    actual = []
    for name in names:
        digest = hashlib.sha256()
        with open(os.path.join(folder, name), 'rb') as handle:
            for block in iter(lambda: handle.read(1 << 20), b''):
                digest.update(block)
        actual.append({'file': name, 'bytes': os.path.getsize(os.path.join(folder, name)), 'sha256': digest.hexdigest()})
    if actual != claimed:
        raise ValueError('Import evidence differs from the copied files')
    return claimed
