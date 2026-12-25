"""cop_image: a picture as a source of the textures block, always read from a copy inside the job's artifacts.

file names one of three places, never a path:
  bake/<map>                                a map of this job's own bake block
  bake/<map>.png or cop/<id>.png with job   a PNG of an earlier verified job, with the sha256 its reply gave
  <file name>                               a picture of the import folder (list_import_files)
Python 2.7 (worker) and 3 (parent), no Houdini imports.
"""
import re

OUTPUT = re.compile(r'^(bake|cop)/([a-z][a-z0-9_]{0,23})\.png\Z')
OWN = re.compile(r'^bake/([a-z]+)\Z')
PICTURES = ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.exr', '.hdr', '.rat', '.pic')
FLOATS = ('.exr', '.hdr', '.rat', '.pic')  # hold linear values


def check_image(params):
    """The rules between file, job, sha256 and color_space; returns params with color_space decided."""
    from bake_spec import MAPS, is_color
    from file_io import FILE_RE
    from job_outputs import JOB_RE, SHA_RE
    name, space = params['file'], params['color_space']
    own, output = OWN.match(name), OUTPUT.match(name)
    if params['job'] or params['sha256']:
        if not output or not JOB_RE.match(params['job']) or not SHA_RE.match(params['sha256']):
            raise ValueError('cop_image with job needs file "bake/<map>.png" or "cop/<id>.png" of that job, its 32-hex job ID and '
                             'the sha256 of the file from its reply')
    elif not own and (output or not FILE_RE.match(name) or '..' in name or name.lower().startswith('job_')
                      or not name.lower().endswith(PICTURES)):
        raise ValueError('cop_image file needs "bake/<map>" (this job), a picture name of the import folder, or an output file of an '
                         'earlier job with job and sha256')
    if own and own.group(1) not in MAPS:
        raise ValueError('cop_image: bake has the maps ' + ', '.join(MAPS))
    if space == 'auto':
        baked = own.group(1) if own else output.group(2) if output and output.group(1) == 'bake' else None
        if output and baked is None:
            raise ValueError('cop_image: say color_space "srgb" or "linear" for a cop/ file (has_srgb_chunk in the reply of that job)')
        space = 'linear' if (baked is not None and not is_color(baked)) or name.lower().endswith(FLOATS) else 'srgb'
    return dict(params, color_space=space)


def copy_name(params):
    """The name of the copy in artifacts/imports; None for a map of this job's own bake."""
    if params['job']:
        return 'job_%s_%s.png' % (params['job'], params['file'][:-4].replace('/', '_'))
    return None if OWN.match(params['file']) else params['file']


def hip_path(params):
    return '$HIP/' + ('imports/' + copy_name(params) if copy_name(params) else params['file'] + '.png')


def images(graph):
    return [n['params'] for n in (graph.get('textures') or {}).get('nodes', ()) if n['type'] == 'cop_image']


def check_images(graph):
    """Own bake maps must be asked for, at the size of the textures; returns the import copies the job needs."""
    names, bake = [], graph.get('bake')
    for params in images(graph):
        own = OWN.match(params['file']) if not params['job'] else None
        if own:
            if not bake or own.group(1) not in bake['maps']:
                raise ValueError('cop_image %s: add %s to bake.maps of this job' % (params['file'], own.group(1)))
        elif copy_name(params) not in names:
            names.append(copy_name(params))
    return names


def _listed(result, name):
    folder, key = OUTPUT.match(name).groups()
    entry = (((result.get('bake') or {}).get('files') if folder == 'bake' else result.get('textures')) or {}).get(key)
    return entry.get('sha256') if isinstance(entry, dict) else None


def check_job_images(graph, runs):
    """Parent, before a worker starts: each PNG of an earlier job is verified, listed there and unchanged."""
    import os
    from job_outputs import _read_json, file_sha256
    for params in images(graph):
        if not params['job']:
            continue
        run = os.path.join(runs, params['job'])
        if not os.path.isdir(run) or os.path.islink(run):
            raise ValueError('cop_image: no job %s in this server folder' % params['job'])
        if _read_json(os.path.join(run, 'PROCESS.json'), 'PROCESS.json').get('sop_readback_verified') is not True:
            raise ValueError('cop_image: job %s was not verified' % params['job'])
        path = source_path(runs, params)
        if (_listed(_read_json(os.path.join(run, 'artifacts', 'RESULT.json'), 'RESULT.json'), params['file']) != params['sha256']
                or not os.path.isfile(path) or os.path.islink(path) or file_sha256(path) != params['sha256']):
            raise ValueError('cop_image: %s of job %s does not have the requested sha256' % (params['file'], params['job']))


def source_path(runs, params):
    import os
    return os.path.join(runs, params['job'], 'artifacts', *params['file'].split('/'))


def copy_job_images(graph, out, folder, copy):
    """Worker: copy the PNGs of earlier jobs into artifacts/imports; returns their records."""
    import os
    runs, records = os.path.dirname(os.path.dirname(os.path.abspath(out))), []
    for params in images(graph):
        target = os.path.join(folder, copy_name(params) or '')
        if not params['job'] or os.path.exists(target):
            continue
        records.append(copy(source_path(runs, params), target))
        if records[-1]['sha256'] != params['sha256']:
            raise ValueError('cop_image: the copied %s does not have the requested sha256' % params['file'])
    return records
