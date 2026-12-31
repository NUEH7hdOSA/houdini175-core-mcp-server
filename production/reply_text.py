"""Short replies: whether it worked, the id, warnings and the main numbers; the rest stays readable by id (no Houdini).

The full reply of a job proves what was checked (hashes, readbacks, measurements per corner).  A client that shapes a
model reads it on every try, so the compact form drops the evidence, rounds numbers, shortens long lists and says under
more where they are.  job_result {"id", "path"} returns any part whole, "response": "full" the whole reply at once.
Python 3 (parent).
"""
import json

TARGET = 2000       # characters a compact reply aims for
LISTED = 4          # entries kept of a long list
VECTOR = 4
TEXT = 300
# Evidence and fixed notes: true for every verified job, or only needed to prove it.
DROP = frozenset((
    'bytes', 'note', 'use', 'started_houdini', 'server_instance', 'version', 'python', 'image_shows', 'obj_rule_lookup',
    'standard_obj_return', 'saved_mesh_replay', 'returned_mesh_replay', 'returned_obj_layers', 'saved_sop_graph', 'node_types',
    'node_count', 'connection_count', 'written_obj_geometry', 'written_obj_normals', 'obj_geometry', 'obj_normals',
    'normal_attribute', 'existing_sentinel_preserved', 'own_hip_reloaded', 'own_bgeo_reloaded', 'own_obj_reloaded', 'stages',
    'per_node_limit', 'node_limit', 'connection_limit', 'vex_approval', 'hscript_approval', 'hda_approval', 'hip_approval',
    'job_id', 'delivery', 'request', 'next', 'success', 'license_category', 'process_tree', 'imports', 'reopened_transform'))
ALWAYS = ('id', 'ok', 'error', 'warnings', 'hints', 'points', 'primitives', 'files', 'dir', 'read')
INPUTS = ('skin', 'model', 'body', 'inputs')     # where a reply names the files it read


def _hash(key):
    return key == 'sha256' or key.endswith('_sha256')


def number(value):
    if isinstance(value, float):
        short = float('%.4g' % value)
        return int(short) if short == int(short) and abs(short) < 1e15 else short
    return value


def _file_names(value):
    """['a.glb'] of a files entry, either {name: {...}} or [{file: name}]."""
    if isinstance(value, dict) and value and all(isinstance(v, dict) for v in value.values()):
        return [v.get('file') or k for k, v in value.items()]
    return None


def squeeze(value, path, more):
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in DROP or _hash(key) or item is None or item in ('', [], {}):
                continue
            here = path + '.' + key if path else key
            names = _file_names(item) if key == 'files' else None
            kept = names if names is not None else squeeze(item, here, more)
            if kept not in ({}, []):
                out[key] = kept
        return out
    if isinstance(value, list):
        if all(type(v) in (int, float) for v in value):
            if len(value) <= VECTOR:
                return [number(v) for v in value]
            more.append(path)
            return '%d numbers' % len(value)
        kept = [squeeze(v, '%s[%d]' % (path, i), more) for i, v in enumerate(value[:LISTED])]
        if len(value) > LISTED:
            more.append(path)
            kept.append('+%d more' % (len(value) - LISTED))
        return kept
    if isinstance(value, str) and len(value) > TEXT:
        more.append(path)
        return value[:TEXT] + '...'
    return number(value)


def warnings_of(value, path=''):
    """Every warning below the top level, as 'where: warning'."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            here = path + '.' + key if path else key
            if key == 'warnings' and isinstance(item, list):
                found += [('%s: ' % path if path else '') + (w if isinstance(w, str) else json.dumps(w, ensure_ascii=False)) for w in item]
            else:
                found += warnings_of(item, here)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            name = next((str(item[k]) for k in ('id', 'name', 'node') if isinstance(item, dict) and k in item), index)
            found += warnings_of(item, '%s[%s]' % (path, name))
    return found


def _without_warnings(value):
    if isinstance(value, dict):
        return dict((k, _without_warnings(v)) for k, v in value.items() if k != 'warnings')
    return [_without_warnings(v) for v in value] if isinstance(value, list) else value


def identities(value):
    """['a.glb 1a2b3c4d']: the files a check read, so that its reply can be set against an earlier one."""
    found = []
    for key in INPUTS:
        rows = value.get(key)
        for row in rows.values() if key == 'inputs' and isinstance(rows, dict) else [rows]:
            if isinstance(row, dict) and isinstance(row.get('source'), str) and isinstance(row.get('sha256'), str):
                text = '%s %s' % (row['source'], row['sha256'][:8])
                if text not in found:
                    found.append(text)
    return found


def _fit(out, more):
    """Largest optional entries become a pointer until the reply is near TARGET."""
    size = lambda v: len(json.dumps(v, ensure_ascii=False))
    while size(out) > TARGET:
        key = max((k for k in out if k not in ALWAYS), key=lambda k: size(out[k]), default=None)
        if key is None or size(out[key]) < 80:
            break
        value = out.pop(key)
        scalars = dict((k, v) for k, v in value.items() if not isinstance(v, (dict, list))) if isinstance(value, dict) else {}
        if scalars and size(scalars) < min(400, size(value)):
            out[key] = scalars
        more[:] = [m for m in more if not m.startswith((key + '.', key + '['))] + ([key] if key not in more else [])
        if scalars and size(scalars) >= 400:
            break
    return out


def compact(value, special=None):
    """The short form of a successful reply object, without id and ok; special is a tool's own compact(value)."""
    found = warnings_of(value)
    body = _without_warnings(value)
    more = []
    out = squeeze(special(body) if special else body, '', more)
    for key in INPUTS:          # said shorter under read
        if isinstance(value.get(key), dict) and identities({key: value[key]}):
            out.pop(key, None)
    if 'job' in out and isinstance(out['job'], str) and len(out['job']) == 32:
        del out['job']
    known = identities(value)
    if known:
        out['read'] = known
    folder = out.pop('artifact_directory', None)
    if folder:
        out['dir'] = folder
    out['warnings'] = [w if len(w) <= TEXT else w[:TEXT] + '...' for w in found[:8]] + (['+%d more' % (len(found) - 8)] if len(found) > 8 else [])
    out = _fit(out, more)
    if more:
        out['more'] = sorted(set(more), key=more.index)[:12]
    return out


def estimate(value):
    nodes = value.get('nodes') or []
    large = [n for n in nodes if n['headroom'] < n['projected_points']]
    out = {'points': value['output_projected_points'], 'total_points': value['totals']['projected_points'],
           'near_limit': dict((n['id'], n['projected_points']) for n in large), 'hints': value.get('hints'),
           'simulations': value.get('simulations'), 'final_check': value.get('final_check')}
    return out


def import_list(value):
    files = value.get('import_files') or []
    return {'import_files': dict((f['file'], (f.get('sha256') or '')[:8] or f.get('error') or 'too_large') for f in files)}


def status(value):
    libraries = {}
    for name, state in value['libraries'].items():
        text = state['state'] if state['enabled'] else state['state'] + ': ' + state['action']
        libraries[name] = text + (' choices: ' + ', '.join(state['choices']) if state.get('choices') else '')
    out = {'version': value['version'], 'jobs_left': value['jobs']['remaining'], 'libraries': libraries,
           'approval_prompts': value['client_can_show_approval_prompts'],
           'restart_needed': value['code']['changed_on_disk_since_start'], 'git_commit': (value['code']['git_commit_at_start'] or '')[:8]}
    if value.get('generator'):
        out['picture_generate'] = ', '.join(value['generator']['parts']) or value['generator']['state']
    last = value.get('last_job')
    if last:
        out['last_job'] = dict((k, last[k]) for k in ('tool', 'status', 'finished_at'))
    if value.get('idle_timeout_seconds'):
        out['idle_timeout_seconds'] = value['idle_timeout_seconds']
    out['full'] = '{"response": "full"} adds limits, features and tools'
    return out


SPECIAL = {'sop_graph_estimate': estimate}
WHOLE = {'server_status': status, 'list_import_files': import_list}    # replies written out as they are


def failure(text):
    """The short form of an isError text: a JSON object stays, a report loses its evidence lines."""
    from production_adapter import JOB_FAILURE
    try:
        value = json.loads(text)
    except ValueError:
        value = None
    if isinstance(value, dict):
        return dict((k, v) for k, v in value.items() if not _hash(k) and k not in ('server_instance', 'retry', 'started_houdini'))
    lines = [line for line in text.split('\n') if not line.startswith(('Verified geometry readback', 'Saved OBJ', 'Request SHA-256',
                                                                       'The retained OBJ', 'The pre-load OBJ'))]
    short = ' '.join(lines).replace(JOB_FAILURE, '').strip() or 'The job failed; its files are kept.'
    return {'error': short[:900]}
