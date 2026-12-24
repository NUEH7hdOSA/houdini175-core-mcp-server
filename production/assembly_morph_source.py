"""assembly_job morphs.from: a part takes its morph targets from another geometry, for example shapes sculpted on an unrigged
copy of the model and kept with shape_save.

The source ({"job", "sha256"} or a .bgeo of the import folder) is read as a cloud of points by the same fixed subnet as the
sop_graph_job node shape_transfer: the difference is exact where a point of the source lies on the part's point (also when the
part has several points there, as the vertices of a GLB do), and a smooth mean of the nearest ones where the polygons differ.
The two must lie on each other in the part's own space (before its translate, rotate and scale).

The part with its new morph_<name> attributes is saved as artifacts/morphed/<id>.bgeo.sc, before anything else touches it;
weights, points and faces stay as they were. Worker side is Python 2.7.
"""
import os

FOLDER = 'morphed'
SOURCES = 'morph_sources'
MAX_POINTS = 40000


def validate_from(value, where):
    from assembly_spec import _source
    from input_errors import InputError
    source = _source(value, where)
    if 'file' in source and not source['file'].lower().endswith(('.bgeo', '.bgeo.sc')):
        raise InputError(where + '.file', 'needs a .bgeo or .bgeo.sc name')
    return source


def wanted(spec):
    return [p for p in spec['parts'] if (p.get('morphs') or {}).get('from')]


def check_sources(spec, runs, import_folder):
    """Parent, before Houdini starts: every source exists with its SHA-256."""
    from assembly_spec import _sha256
    from file_io import MAX_BYTES, import_dir, import_files
    from input_errors import InputError
    from job_outputs import source_record
    for index, part in enumerate(spec['parts']):
        source = (part.get('morphs') or {}).get('from')
        if not source:
            continue
        here = 'parts[%d].morphs.from' % index
        try:
            if 'job' in source:
                source_record(runs, source['job'], source['sha256'])
            else:
                path = dict(import_files(import_folder or import_dir())).get(source['file'])
                if path is None or os.path.getsize(path) > MAX_BYTES or _sha256(path) != source['sha256']:
                    raise ValueError('%s is not in the import folder with the given SHA-256' % source['file'])
        except ValueError as error:
            raise InputError(here, str(error), part=part['id'])


def item_of(part):
    from shape_keys import PARAMS, TRANSFER
    params = dict((k, v[3]) for k, v in PARAMS[TRANSFER].items())
    return {'id': part['id'], 'type': TRANSFER, 'params': params}


def apply_sources(hou, spec, out, parts_folder, import_folder):
    """Worker: {part id: report}; points part['folder'] at the copy that has the morphs."""
    from file_io import _copy, import_files
    from job_outputs import worker_source
    from shape_keys import checked_shape
    from sim_build import build_sim
    parts, reports = wanted(spec), {}
    if not parts:
        return reports
    for name in (FOLDER, SOURCES):
        os.mkdir(os.path.join(out, name))
    files = dict(import_files(import_folder)) if import_folder else {}
    for part in parts:
        source = part['morphs']['from']
        path = worker_source(out, source['job'], source['sha256']) if 'job' in source else files.get(source['file'])
        if not path:
            raise ValueError('part %s: the morph source was not found' % part['id'])
        copy = os.path.join(out, SOURCES, part['id'] + '.bgeo.sc')
        if _copy(path, copy)['sha256'] != source['sha256']:
            raise ValueError('part %s: the morph source does not have the requested SHA-256' % part['id'])
        target = os.path.join(out, FOLDER, part['id'] + '.bgeo.sc')
        obj = hou.node('/obj').createNode('geo', 'morph_source', run_init_scripts=False)
        try:
            loads = []
            for name, file_path in (('mesh', os.path.join(out, part.get('folder', parts_folder), part['id'] + '.bgeo.sc')),
                                    ('cloud', copy)):
                load = obj.createNode('file', name)
                load.parm('file').set(file_path.replace('\\', '/'))
                loads.append(load)
            count = len(loads[0].geometry().points())
            if count > MAX_POINTS:
                raise ValueError('part %s has %d points, more than %d with morphs.from' % (part['id'], count, MAX_POINTS))
            item, subnet = item_of(part), obj.createNode('subnet', 'carry')
            build_sim(subnet, item, False)
            for slot, load in enumerate(loads):
                subnet.setInput(slot, load)
            try:
                reports[part['id']] = checked_shape(hou, item, subnet)
            except ValueError as error:
                raise ValueError('part %s morphs.from: %s' % (part['id'], str(error).split(': ', 1)[-1]))
            subnet.geometry().saveToFile(target.replace('\\', '/'))
        finally:
            obj.destroy()
        part['folder'] = FOLDER
    return reports


def finish(spec, listed, out):
    """Parent, after the worker: the copies and the reports match the request."""
    from assembly_spec import _sha256
    from shape_transfer import valid
    parts = wanted(spec)
    names = sorted(p['id'] + '.bgeo.sc' for p in parts)
    for folder in (FOLDER, SOURCES):
        path = os.path.join(out, folder)
        if sorted(os.listdir(path) if os.path.isdir(path) else []) != names:
            raise ValueError('the morph source copies differ from the request')
    by_id = dict((item['id'], item) for item in listed)
    for part in parts:
        if _sha256(os.path.join(out, SOURCES, part['id'] + '.bgeo.sc')) != part['morphs']['from']['sha256'] \
                or not valid(item_of(part), by_id[part['id']].get('morphs_from')):
            raise ValueError('part %s morphs were not checked against their source' % part['id'])
