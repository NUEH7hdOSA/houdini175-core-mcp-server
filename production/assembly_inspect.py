"""inspect_assembly: what the HIP of an earlier assembly_job depends on, and where it can be edited.

The request names only the job.  The parent accepts it when that job was verified and its assembly.hip still has the
SHA-256 of its report.  The worker copies that HIP alone into a new folder, loads it, lists every file the scene
names, copies just those files next to it and cooks every part and variant there.  So a report with no external
dependency was proved by a scene that worked in another folder with nothing but the listed files.  Then it reads the
structure (parts, their node order, bones, variants), lists the parms meant for editing with their values, and tries
one morph weight and one bone per skinned part to show that the shape follows; nothing is saved.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import io
import json
import os
import shutil

from input_errors import InputError
from job_outputs import JOB_RE, SHA_RE, _read_json, file_sha256

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

HIP = 'assembly.hip'
REPORT = 'assembly_inspection.json'
FOLDER = 'inspected'
MAX_BYTES = 256 * 1024 * 1024
MAX_TOTAL_BYTES = 1024 * 1024 * 1024
MAX_FILES = 256
MAX_BONES = 512
MAX_REPORT_BYTES = 8 * 1024 * 1024
MOVED = 1e-6
PROBE_DEGREES = 20.
PROBE_WEIGHT = .5
# Nodes of a part in cook order: what each is for, and whether a person should change it.
ROLES = (
    ('load', 'reads the part file', True),
    ('keep_names', 'keeps the requested primitives', True),
    ('morphs', 'blends the morph targets', True),
    ('capture_unpack', 'opens the capture weights', False),
    ('default_regions', 'fetches the rest matrices of the bones', False),
    ('renew_capture', 'binds the weights to those rest matrices', False),
    ('capture_pack', 'closes the capture weights', False),
    ('skin', 'moves the points with the bones (Bone Deform)', False),
)


def validate(args):
    if type(args) is not dict or set(args) != set(('job',)):
        raise InputError('', 'inspect_assembly takes exactly: job')
    if not isinstance(args['job'], STRING) or not JOB_RE.match(args['job']):
        raise InputError('job', 'needs the 32-hex job ID of an earlier assembly_job')
    return {'job': str(args['job'])}


def source_job(runs, job):
    """Parent: (path of the HIP, its SHA-256, the job's report), or an InputError saying which check failed."""
    run = os.path.join(runs, job)
    if not os.path.isdir(run) or os.path.islink(run):
        raise InputError('job', 'no job %s in this server folder' % job)
    try:
        process = _read_json(os.path.join(run, 'PROCESS.json'), 'PROCESS.json')
        report = _read_json(os.path.join(run, 'artifacts', 'ASSEMBLY.json'), 'ASSEMBLY.json')
    except ValueError:
        raise InputError('job', 'job %s is not a finished assembly_job' % job)
    if process.get('assembly_verified') is not True:
        raise InputError('job', 'assembly_job %s was not verified' % job)
    listed = ((report.get('files') or {}).get(HIP) or {}).get('sha256')
    path = os.path.join(run, 'artifacts', HIP)
    if not isinstance(listed, STRING) or not SHA_RE.match(listed) or not os.path.isfile(path) or os.path.islink(path) \
            or os.path.getsize(path) > MAX_BYTES or file_sha256(path) != listed:
        raise InputError('job', '%s of job %s is missing or changed since it was verified' % (HIP, job))
    return path, listed, report


def worker_request(args, runs):
    """The worker's stdin: the job and the HIP hash the parent just checked."""
    return {'job': args['job'], 'hip_sha256': source_job(runs, args['job'])[1]}


def _inside(path, folder):
    path, folder = [os.path.normcase(os.path.normpath(p)).replace('\\', '/').rstrip('/') for p in (path, folder)]
    return path == folder or path.startswith(folder + '/')


def classify(raw, expanded, hip_folder, houdini_folder):
    """'node', 'builtin', 'own' (below $HIP), or 'external' for one file reference."""
    text = raw.strip()
    if not text or text.startswith('op:'):
        return 'node'
    if text.startswith('opdef:') or text.startswith('oplib:'):
        return 'builtin'
    if '..' in expanded.replace('\\', '/').split('/'):
        return 'external'
    if _inside(expanded, hip_folder):
        return 'own'
    if houdini_folder and _inside(expanded, houdini_folder):
        return 'builtin'
    return 'external'


def part_source(copied):
    """Where a part came from: the requested source, or what a report from before that was recorded has."""
    given = copied.get('source') or copied
    return dict((key, given[key]) for key in ('job', 'file', 'sha256') if key in given)


def relative(path, folder):
    """path below folder with forward slashes."""
    path, folder = [os.path.normpath(p).replace('\\', '/') for p in (path, folder)]
    return path[len(folder.rstrip('/')) + 1:]


# ---- worker (hython 17.5, Python 2.7) ----------------------------------------------------------------------------

def _references(hou, folder):
    """[(kind, raw text, expanded path, parm path)] of every file the loaded scene names."""
    found, home = [], hou.expandString('$HFS')
    for parm, raw in hou.fileReferences():
        if parm is not None and parm.node().isInsideLockedHDA():
            continue
        text = parm.unexpandedString() if parm is not None else raw
        if parm is not None and parm.isAtDefault():
            continue  # a file parm nobody set, such as an unused output path
        expanded = hou.expandString(text)
        found.append((classify(text, expanded, folder, home), text, expanded, parm.path() if parm is not None else None))
    return found


def _bring(source, folder, references):
    """Copy the files below $HIP that the scene names from the job's artifacts; [dependency record]."""
    records, total = {}, 0
    for kind, text, expanded, parm in references:
        if kind != 'own':
            continue
        name = relative(expanded, folder)
        if name in records:
            records[name]['used_by'].append(parm)
            continue
        if len(records) >= MAX_FILES:
            raise ValueError('the HIP names more than %d files' % MAX_FILES)
        origin = os.path.join(source, *name.split('/'))
        records[name] = record = {'path': '$HIP/' + name, 'used_by': [parm], 'found': os.path.isfile(origin) and not os.path.islink(origin)}
        if not record['found']:
            continue
        total += os.path.getsize(origin)
        if total > MAX_TOTAL_BYTES:
            raise ValueError('the files of the HIP are larger than %d bytes together' % MAX_TOTAL_BYTES)
        target = os.path.join(folder, *name.split('/'))
        if not os.path.isdir(os.path.dirname(target)):
            os.makedirs(os.path.dirname(target))
        shutil.copyfile(origin, target)
        record.update(bytes=os.path.getsize(target), sha256=file_sha256(target))
    return [records[name] for name in sorted(records)]


def _cook(node):
    node.cook(force=True)
    if node.errors():
        raise ValueError('%s could not cook in the new folder: %s' % (node.path(), ' '.join(node.errors())[:300]))
    return node.geometry()


def _positions(node):
    return _cook(node).pointFloatAttribValues('P')


def _change(before, after):
    return max([abs(a - b) for a, b in zip(before, after)] or [0.]) if len(before) == len(after) else None


def _probe(node, parm, value):
    """Largest coordinate change of node when parm is set to value for one cook; the value is put back."""
    kept, before = parm.eval(), _positions(node)
    parm.set(value)
    try:
        change = _change(before, _positions(node))
    finally:
        parm.set(kept)
    return {'parm': parm.path(), 'tried': value, 'largest_change': change, 'changes_shape': change is None or change > MOVED,
            'restored': _change(before, _positions(node)) == 0.}


def _numbers(parms):
    return dict((p.name(), p.eval()) for p in parms)


def _transform_entry(node, use, names=('t', 'r')):
    return {'node': node.path(), 'use': use, 'parms': _numbers([p for n in names for p in node.parmTuple(n)])}


def _part(hou, obj, claimed, skeleton_net):
    """(record, [editable entry], [probe]) of one part object."""
    from assembly_rig import capture_regions, weights
    from assembly_spec import geometry_digest
    order, editable, probes = [], [], []
    for name, use, edit in ROLES:
        node = obj.node(name)
        if node is not None:
            order.append({'node': node.path(), 'type': node.type().name(), 'use': use, 'edit': edit,
                          'inputs': [i.name() if i is not None else None for i in node.inputs()]})
    source = obj.node('keep_names') or obj.node('load')
    digest = geometry_digest(_cook(source))
    record = {'id': claimed['id'], 'object': obj.path(), 'nodes': order, 'points': digest['points'], 'primitives': digest['primitives'],
              'same_as_job': all(digest[k] == claimed.get(k) for k in digest), 'skinned': obj.node('skin') is not None}
    entry = _transform_entry(obj, 'place of the part')
    entry['parms']['scale'] = obj.parm('scale').eval()
    editable.append(entry)
    editable.append({'node': obj.node('load').path(), 'use': 'geometry of the part: another .bgeo.sc with the same names'
                     + (' and capture regions' if record['skinned'] else ''),
                     'parms': {'file': obj.node('load').parm('file').unexpandedString()}})
    final, blend = obj.displayNode(), obj.node('morphs')
    if blend is not None:
        count = blend.parm('nblends').eval() - 1
        channels = []
        for index in range(1, count + 1):
            shape = blend.inputs()[index]
            channels.append({'parm': 'blend%d' % index, 'morph': shape.name(), 'value': blend.parm('blend%d' % index).eval()})
        record['morphs'] = len(channels)
        editable.append({'node': blend.path(), 'use': 'morph weights, 0 to 1', 'parms': dict((c['parm'], c['value']) for c in channels),
                         'morphs': dict((c['parm'], c['morph']) for c in channels)})
        if channels:
            probes.append(_probe(final, blend.parm('blend1'), PROBE_WEIGHT))
    if record['skinned']:
        geo = _cook(obj.node('capture_pack'))
        regions = capture_regions(geo)
        totals = [0.] * len(regions)
        for pairs in weights(geo, len(regions))[0]:
            for region, weight in pairs:
                totals[region] += weight
        record['captured_bones'] = len(regions)
        strongest = regions[totals.index(max(totals))][0]
        bone = skeleton_net.node(strongest)
        probes.append(_probe(final, bone.parm('rx'), bone.parm('rx').eval() + PROBE_DEGREES))
    return record, editable, probes


def inspect(hou, cwd, out, request, runs):
    source = os.path.join(runs, request['job'], 'artifacts')
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    path = os.path.join(folder, HIP)
    shutil.copyfile(os.path.join(source, HIP), path)
    if file_sha256(path) != request['hip_sha256']:
        raise ValueError('%s changed since it was checked' % HIP)
    claimed = _read_json(os.path.join(source, 'ASSEMBLY.json'), 'ASSEMBLY.json')
    hou.hipFile.load(path.replace('\\', '/'), suppress_save_prompt=True, ignore_load_warnings=True)
    here = folder.replace('\\', '/')
    hou.hscript('set -g HIP = "%s"' % here)
    references = _references(hou, here)
    files = _bring(source, here, references)
    external = [{'reference': text[:400] if text.startswith('$') else os.path.basename(expanded), 'used_by': parm}
                for kind, text, expanded, parm in references if kind == 'external']
    foreign = sorted(set(n.type().nameWithCategory() for n in hou.node('/').allSubChildren()
                         if n.type().definition() is not None and not n.isInsideLockedHDA()
                         and not _inside(n.type().definition().libraryFilePath(), hou.expandString('$HFS'))
                         and not n.type().definition().libraryFilePath().startswith('oplib:')))
    net = hou.node('/obj/Rig')
    parts, editable, probes = [], [], []
    for item in claimed['parts']:
        obj = (net.node('part_' + item['id']) if net is not None else None) or hou.node('/obj/part_' + item['id'])
        if obj is None:
            raise ValueError('part %s is not in the HIP' % item['id'])
        record, places, tried = _part(hou, obj, item, net)
        parts.append(record)
        editable += places
        probes += tried
    bones = []
    for node in (net.children() if net is not None else ()):
        if node.type().name() != 'bone':
            continue
        above = [i for i in node.inputs() if i is not None]
        bones.append(dict(_transform_entry(node, 'pose of the bone (its rest is the pose it was saved in)'),
                          name=node.name(), parent=above[0].name() if above else None))
    variants = []
    for item in claimed.get('variants') or []:
        obj = hou.node('/obj/variant_' + item['id'])
        if obj is None:
            raise ValueError('variant %s is not in the HIP' % item['id'])
        geo = _cook(obj.node('variant'))
        variants.append({'id': item['id'], 'object': obj.path(), 'points': len(geo.iterPoints()), 'primitives': len(geo.iterPrims()),
                         'same_as_job': (len(geo.iterPoints()), len(geo.iterPrims())) == (item['points'], item['primitives']),
                         'depends_on': sorted(n.parm('objpath1').eval() for n in obj.children() if n.type().name() == 'object_merge')})
    missing = [f['path'] for f in files if not f['found']]
    sources = dict((p['id'], part_source(p.get('copy') or {})) for p in claimed['parts'])
    for record in parts:
        record['source'] = sources[record['id']]
    report = {'version': 1, 'job': request['job'], 'hip_sha256': request['hip_sha256'],
              'dependencies': {'files': files, 'external': external, 'missing': missing, 'asset_libraries': foreign,
                               'external_count': len(external) + len(foreign), 'reopened_in_a_new_folder': True},
              'self_contained': not external and not missing and not foreign,
              'parts': parts, 'variants': variants, 'editable': editable,
              'bones': {'count': len(bones), 'listed': bones[:MAX_BONES]},
              'probes': probes}
    report['same_as_job'] = all(p['same_as_job'] for p in parts) and all(v['same_as_job'] for v in variants)
    text = json.dumps(report, sort_keys=True)
    with io.open(os.path.join(out, REPORT), 'w', encoding='utf-8') as handle:
        handle.write(text.decode('utf-8') if isinstance(text, bytes) else text)
    return report


# ---- parent, after the worker -------------------------------------------------------------------------------------

def finish(run, request):
    out = os.path.join(str(run), 'artifacts')
    path = os.path.join(out, REPORT)
    if os.path.getsize(path) > MAX_REPORT_BYTES:
        raise ValueError('assembly inspection report too large')
    with io.open(path, encoding='utf-8') as handle:
        report = json.load(handle)
    if report.get('version') != 1 or report.get('job') != request['job'] or report.get('hip_sha256') != request['hip_sha256']:
        raise ValueError('malformed assembly inspection report')
    folder = os.path.join(out, FOLDER)
    if file_sha256(os.path.join(folder, HIP)) != request['hip_sha256']:
        raise ValueError('the inspected HIP copy changed')
    for item in report['dependencies']['files']:
        name = item['path'][len('$HIP/'):]
        if item['found'] and ('..' in name.split('/') or file_sha256(os.path.join(folder, *name.split('/'))) != item['sha256']):
            raise ValueError('a copied dependency differs from the report')
    if report['same_as_job'] is not True:
        raise ValueError('a part or variant cooked in the new folder differs from the job: ' + ', '.join(
            [p['id'] for p in report['parts'] if not p['same_as_job']] + [v['id'] for v in report['variants'] if not v['same_as_job']]))
    if any(not p['restored'] for p in report['probes']):
        raise ValueError('a tried parm did not return to its shape')
    report['note'] = ('Nothing was changed in the earlier job; the copy under artifacts/%s holds the HIP and only the files listed under '
                      'dependencies.files, and every part and variant cooked there as in the job. editable lists the parms meant '
                      'for editing with their present values (bones.listed for poses); nodes with edit false keep the skin bound, so '
                      'change the bones or the part file instead. A new rest pose, other parts or a new export need a new '
                      'assembly_job. probes: each parm was changed for one cook to see the shape follow.' % FOLDER)
    return report
