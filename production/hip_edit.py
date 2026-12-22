"""hip_edit_job: change a few literal parms of a copy of the user's .hip file, save it, optionally render it.

Only Float, Int, Toggle and Menu parms that are not locked, animated or driven by an expression, outside locked
assets, can change.  Values must sit inside the parm's strict limits and near its UI range (floats within 100
range-widths, ints within 2), so an edit cannot ask for a huge cook.
The edited scene is saved as artifacts/edited.hip, reopened and checked; the original file is never written.
An optional Mantra render uses a new driver (the scene's own ROPs and their scripts never run) and is refused
when the scene has nodes that write files while cooking.

Python 2.7 (worker) and 3 (parent).
"""
import io
import json
import os
import re

from hip_library import FILE_RE, STRING

NODE_PATH = re.compile(r'^/(obj|out|mat|shop|ch|img)(/[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}){1,12}\Z')
PARM = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}\Z')
TOKEN = re.compile(r'^[A-Za-z0-9_.+-]{1,64}\Z')
MAX_EDITS = 32
FLOAT_WIDEN = 100
INT_WIDEN = 2
RESOLUTION = ((16, 640), (16, 480))
MAX_SAMPLES = 4
SAVED = 'edited.hip'
EDITABLE = ('Float', 'Int', 'Toggle', 'Menu')


def _number(value):
    return type(value) in (int, float) and value == value and abs(value) < 1e12


def _value(value):
    if _number(value):
        return value
    if isinstance(value, STRING) and TOKEN.match(value):
        return str(value)
    if type(value) is list and 2 <= len(value) <= 4 and all(_number(v) for v in value):
        return list(value)
    raise ValueError('value must be a number, a menu token or a list of 2-4 numbers')


def _edit(edit):
    if type(edit) is not dict or set(edit) != set(('node', 'parm', 'value')):
        raise ValueError('Each edit takes exactly: node, parm, value')
    if not isinstance(edit['node'], STRING) or not NODE_PATH.match(edit['node']):
        raise ValueError('node must be an absolute node path such as /obj/geo1/box1')
    if not isinstance(edit['parm'], STRING) or not PARM.match(edit['parm']):
        raise ValueError('parm must be a parm name')
    return {'node': str(edit['node']), 'parm': str(edit['parm']), 'value': _value(edit['value'])}


def _render(render):
    keys = set(('camera', 'resolution', 'samples', 'frame'))
    if type(render) is not dict or not set(render) <= keys or 'camera' not in render:
        raise ValueError('render takes camera and optional resolution, samples, frame')
    if not isinstance(render['camera'], STRING) or not NODE_PATH.match(render['camera']):
        raise ValueError('render camera must be an /obj camera path')
    size = render.get('resolution', [320, 240])
    ok = type(size) is list and len(size) == 2 and all(type(v) is int for v in size)
    if not ok or not all(lo <= v <= hi for v, (lo, hi) in zip(size, RESOLUTION)):
        raise ValueError('render resolution must be [16-640, 16-480]')
    samples = render.get('samples', 3)
    if type(samples) is not int or not 1 <= samples <= MAX_SAMPLES:
        raise ValueError('render samples must be 1-4')
    frame = render.get('frame', 1)
    if not _number(frame) or not -100000 <= frame <= 100000:
        raise ValueError('render frame must be a number')
    return {'camera': str(render['camera']), 'resolution': size, 'samples': samples, 'frame': float(frame)}


def validate_edit(args):
    if type(args) is not dict or not set(('file', 'edits')) <= set(args) <= set(('file', 'edits', 'render')):
        raise ValueError('hip_edit_job takes file, edits and optional render')
    if not isinstance(args['file'], STRING) or not FILE_RE.match(args['file']):
        raise ValueError('file must be a plain .hip file name from list_hip_files')
    edits = args['edits']
    if type(edits) is not list or not 1 <= len(edits) <= MAX_EDITS:
        raise ValueError('edits must list 1-32 parm changes')
    edits = [_edit(e) for e in edits]
    if len(set((e['node'], e['parm']) for e in edits)) != len(edits):
        raise ValueError('Each node parm may be edited once')
    result = {'file': str(args['file']), 'edits': edits}
    if 'render' in args:
        result['render'] = _render(args['render'])
    return result


# Worker side.

def _target(hou, edit):
    """(component parms, template) the edit addresses, or ValueError."""
    node = hou.node(edit['node'])
    if node is None:
        raise ValueError('No such node: ' + edit['node'])
    if node.isInsideLockedHDA():
        raise ValueError('Nodes inside a locked asset cannot be edited: ' + edit['node'])
    tuple_ = node.parmTuple(edit['parm'])
    parm = node.parm(edit['parm'])
    if tuple_ is not None:
        parms = list(tuple_)
    elif parm is not None:
        parms = [parm]
    else:
        raise ValueError('No such parm: ' + edit['node'] + '/' + edit['parm'])
    return parms, parms[0].parmTemplate()


def allowed_range(kind, lo, hi, lo_strict, hi_strict):
    """The values an edit may set: strict limits as they are, UI ends widened."""
    span = max(hi - lo, 1)
    widen = FLOAT_WIDEN if kind == 'Float' else INT_WIDEN
    return (lo if lo_strict else lo - widen * span), (hi if hi_strict else hi + widen * span)


def target_values(template, value, count):
    """Per-component raw values to set for this template, or ValueError."""
    kind = template.type().name()
    if kind not in EDITABLE:
        raise ValueError('Only Float, Int, Toggle and Menu parms can be edited, not ' + kind)
    values = value if type(value) is list else [value]
    if len(values) != count:
        raise ValueError('Give ' + str(count) + ' value(s) for this parm')
    if kind == 'Menu':
        items = list(template.menuItems())
        if any(not isinstance(v, STRING) or v not in items for v in values):
            raise ValueError('Menu value must be one of: ' + ', '.join(items[:40]))
        return [items.index(v) for v in values]
    if any(not _number(v) for v in values):
        raise ValueError('This parm takes numbers')
    if kind == 'Toggle':
        if any(v not in (0, 1) for v in values):
            raise ValueError('Toggle values are 0 or 1')
        return [int(v) for v in values]
    if kind == 'Int' and any(int(v) != v for v in values):
        raise ValueError('This parm takes whole numbers')
    lo, hi = allowed_range(kind, template.minValue(), template.maxValue(),
                           template.minIsStrict(), template.maxIsStrict())
    if any(not lo <= v <= hi for v in values):
        raise ValueError('Value outside ' + repr([lo, hi]) + ' for this parm')
    return [int(v) for v in values] if kind == 'Int' else [float(v) for v in values]


def _current(parms, template):
    if template.type().name() == 'Menu':
        items = template.menuItems()
        return [items[p.evalAsInt()] for p in parms]
    return [p.eval() for p in parms]


def _plain(parms):
    """Refuse parms whose value comes from somewhere else."""
    for p in parms:
        if p.isLocked() or p.keyframes() or p.getReferencedParm() != p:
            raise ValueError('Parm is locked, animated or driven by an expression or reference: ' + p.path())


def apply_edits(hou, edits):
    records = []
    for edit in edits:
        parms, template = _target(hou, edit)
        if type(edit['value']) is not list and len(parms) > 1:
            raise ValueError('Give a list of values for ' + edit['parm'])
        raw = target_values(template, edit['value'], len(parms))
        _plain(parms)
        before = _current(parms, template)
        for p, v in zip(parms, raw):
            p.set(v)
        records.append({'node': edit['node'], 'parm': edit['parm'], 'type': template.type().name(),
                        'before': before, 'after': _current(parms, template)})
    check_edits(hou, edits)
    return records


def _same(a, b):
    if isinstance(a, STRING) or isinstance(b, STRING):
        return a == b
    return abs(float(a) - float(b)) <= 1e-5 * max(1.0, abs(float(b)))


def check_edits(hou, edits):
    """Every edited parm holds its requested literal (also after the saved file is reopened)."""
    for edit in edits:
        parms, template = _target(hou, edit)
        _plain(parms)
        wanted = edit['value'] if type(edit['value']) is list else [edit['value']]
        actual = _current(parms, template)
        if len(actual) != len(wanted) or not all(_same(a, w) for a, w in zip(actual, wanted)):
            raise ValueError('Edited parm does not hold its value: ' + edit['node'] + '/' + edit['parm'])


def file_writers(hou):
    """Nodes that write files when cooked: File nodes in write mode, point-cloud writes in VEX or VOPs."""
    found = []
    for node in hou.node('/').allSubChildren():
        kind = node.type().name().split('::')[0]
        mode = node.parm('filemode')
        snippet = node.parm('snippet')
        if kind == 'file' and mode is not None and mode.evalAsString() == 'write':
            found.append(node.path())
        elif kind == 'pcwrite' or (snippet is not None and re.search(r'pcwrite', snippet.unexpandedString())):
            found.append(node.path())
    return found


def _driver(hou, render, picture):
    camera = hou.node(render['camera'])
    if camera is None or camera.type().name() != 'cam':
        raise ValueError('render camera must be a camera object in the file: ' + render['camera'])
    driver = hou.node('/out').createNode('ifd', 'bounded_mcp_render', run_init_scripts=True)
    width, height = render['resolution']
    texts = {'camera': camera.path(), 'vm_picture': picture, 'vm_renderengine': 'raytrace'}
    for name in ('prerender', 'preframe', 'postframe', 'postrender'):
        texts[name] = ''
    for name, value in sorted(texts.items()):
        driver.parm(name).set(value)
    numbers = [('trange', 0), ('override_camerares', 1), ('res_overridex', width), ('res_overridey', height),
               ('vm_verbose', 0), ('vm_alfprogress', 0), ('soho_outputmode', 0)]
    for name, value in numbers:
        driver.parm(name).set(value)
    driver.parm('res_fraction').set('specific')
    driver.parmTuple('vm_samples').set((render['samples'], render['samples']))
    return driver


def render_scene(hou, render, out):
    from render_png import read_png
    writers = file_writers(hou)
    if writers:
        raise ValueError('Not rendered: these nodes write files when cooked: ' + ', '.join(writers[:8]))
    path = os.path.join(out, 'render.png')
    driver = _driver(hou, render, path.replace(os.sep, '/'))
    frame = render['frame']
    hou.setFrame(frame)
    driver.render(frame_range=(frame, frame), verbose=False, output_progress=False)
    with open(path, 'rb') as handle:
        info = read_png(handle.read())
    if [info['width'], info['height']] != render['resolution']:
        raise ValueError('Render resolution mismatch')
    return info


def _sha(path):
    import hashlib
    with open(path, 'rb') as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def edit_hip(hou, cwd, out, request):
    from hip_library import copy_checked
    path, digest, reasons = copy_checked(cwd, request)
    hou.hipFile.load(path, suppress_save_prompt=True, ignore_load_warnings=True)
    try:
        records = apply_edits(hou, request['edits'])
    except ValueError as error:
        _write(out, {'version': 1, 'file': request['file'], 'sha256': digest, 'refused': str(error)[:500]})
        return None
    saved = os.path.join(out, saved_name(request['file']))
    hou.hipFile.save(saved)
    hou.hipFile.load(saved, suppress_save_prompt=True, ignore_load_warnings=True)
    check_edits(hou, request['edits'])
    saved_record = {'file': os.path.basename(saved), 'sha256': _sha(saved), 'reopened_and_checked': True}
    report = {'version': 1, 'file': request['file'], 'sha256': digest, 'approval_reasons': reasons,
              'edits': records, 'saved': saved_record}
    if request.get('render'):
        try:
            report['render'] = render_scene(hou, request['render'], out)
        except (ValueError, IOError, OSError, hou.Error) as error:
            report['render_error'] = str(error)[:500]
    _write(out, report)
    return report


def saved_name(name):
    return 'edited.hiplc' if name.endswith('.hiplc') else SAVED


def _write(out, report):
    _write_report(out, 'hip_edit.json', report)


def _write_report(out, name, report):
    text = json.dumps(report, sort_keys=True)
    with io.open(os.path.join(out, name), 'w', encoding='utf-8') as handle:
        handle.write(text.decode('utf-8') if isinstance(text, bytes) else text)


def finish_edit(run, args):
    """Parent: tie the worker's report to the saved file, its source copy and the render image."""
    from hip_library import FOLDER, source_name, MAX_REPORT_BYTES
    out = os.path.join(str(run), 'artifacts')
    path = os.path.join(out, 'hip_edit.json')
    if os.path.getsize(path) > MAX_REPORT_BYTES:
        raise ValueError('HIP edit report too large')
    with io.open(path, encoding='utf-8') as handle:
        report = json.load(handle)
    if report.get('version') != 1 or report.get('file') != args['file']:
        raise ValueError('Malformed HIP edit report')
    if 'refused' in report:
        raise ValueError('Edit refused, nothing was saved: ' + str(report['refused'])[:500])
    if _sha(os.path.join(str(run), FOLDER, source_name(args['file']))) != report['sha256']:
        raise ValueError('HIP copy changed during the edit')
    if _sha(os.path.join(out, saved_name(args['file']))) != report['saved']['sha256']:
        raise ValueError('Saved HIP differs from the report')
    wanted = [(e['node'], e['parm']) for e in args['edits']]
    if [(r['node'], r['parm']) for r in report['edits']] != wanted:
        raise ValueError('HIP edit report does not match the request')
    if 'render' in report:
        from render_png import read_png
        with open(os.path.join(out, 'render.png'), 'rb') as handle:
            info = read_png(handle.read())
        if [info['width'], info['height']] != args['render']['resolution']:
            raise ValueError('Render image does not match the request')
        report['render']['verified_outside_houdini'] = True
    report['note'] = ('artifacts/' + saved_name(args['file']) + ' is the edited copy; the original file is unchanged. '
                      'The render used a new Mantra driver; the scene ROPs and their scripts did not run.')
    return report
