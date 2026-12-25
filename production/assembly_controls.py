"""assembly_controls_job: declarative controls that re-proportion a rigged model, re-captured and re-exported per
condition in one call, with a round trip back to the defaults.

Request: {"assembly": <assembly_job arguments with rig.skeleton, skinned parts and a GLB export, no rig.parametric>,
          "controls": [{"name", "min", "max", "default",
                        "drives": [{"bone", "head": [dx, dy, dz], "tail": [dx, dy, dz], "section": ds}]}],
          "mirror": optional, as rig.parametric.mirror,
          "conditions": [{"name", "values": {control: value}}]}
A drive moves a bone's rest head/tail by (value - default) x its vector (metres per unit, as head_offset/tail_offset) and its radial section
scale by 1 + (value - default) x ds; several controls add up. Each condition becomes one rig.parametric table and one
assembly_job (a new Houdini process: the capture is renewed from the new rest, morphs and weights follow, the files
are written and read back). The defaults run first and once more at the end. Afterwards, without Houdini, every
condition's GLB is compared with the defaults' (compare_skinned: rest and skinned positions, each morph, each joint
weight, by vertex), and the closing defaults run must give the first one back exactly, point by point and morph by
morph, so no capture or morph of an earlier condition is left behind.
Python 3 (parent).
"""
import json
import os
import re

MAX_CONTROLS = 16
MAX_DRIVES = 32
MAX_CONDITIONS = 3
NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,31}\Z')
ROUND_TRIP_TOLERANCE = 1e-9


from input_errors import InputError


class ControlsRefused(InputError):
    def __init__(self, path, message):
        InputError.__init__(self, path, message)


def _number(value, where, low=-1e6, high=1e6):
    if type(value) not in (int, float) or value != value or not low <= value <= high:
        raise ControlsRefused(where, 'needs a number from %g to %g' % (low, high))
    return float(value)


def _vec(value, where):
    if not isinstance(value, list) or len(value) != 3:
        raise ControlsRefused(where, 'needs [dx, dy, dz] in metres per unit of the control')
    return [_number(v, where, -100, 100) for v in value]


def validate(args):
    from assembly_spec import validate_assembly, BONE_NAME
    if type(args) is not dict or set(args) - {'assembly', 'controls', 'conditions', 'mirror'} or \
            not {'assembly', 'controls', 'conditions'} <= set(args):
        raise ControlsRefused('', 'assembly_controls_job takes assembly, controls, conditions and optional mirror')
    base = args['assembly']
    if not isinstance(base, dict) or 'parametric' in (base.get('rig') or {}):
        raise ControlsRefused('assembly', 'needs assembly_job arguments without rig.parametric (the controls make it)')
    try:
        spec = validate_assembly(base)
    except InputError as error:
        raise ControlsRefused('assembly.' + error.path, error.reason)
    if 'skeleton' not in spec.get('rig', {}) or 'add_chains' in spec['rig']:
        raise ControlsRefused('assembly.rig', 'needs rig.skeleton (a skeleton file) and no add_chains')
    if 'glb' not in (spec.get('export') or {}).get('formats', []):
        raise ControlsRefused('assembly.export', 'needs a GLB export: the conditions are compared on their GLBs')
    controls = args['controls']
    if not isinstance(controls, list) or not 1 <= len(controls) <= MAX_CONTROLS:
        raise ControlsRefused('controls', 'needs 1 to %d controls' % MAX_CONTROLS)
    out, names = [], set()
    for i, c in enumerate(controls):
        here = 'controls[%d]' % i
        if not isinstance(c, dict) or set(c) != {'name', 'min', 'max', 'default', 'drives'}:
            raise ControlsRefused(here, 'takes name, min, max, default and drives')
        if not isinstance(c['name'], str) or not NAME.match(c['name']) or c['name'] in names:
            raise ControlsRefused(here + '.name', 'needs a unique name (letters, digits, _)')
        names.add(c['name'])
        low, high = _number(c['min'], here + '.min'), _number(c['max'], here + '.max')
        default = _number(c['default'], here + '.default')
        if not low <= default <= high or low >= high:
            raise ControlsRefused(here, 'needs min < max and the default between them')
        drives = c['drives']
        if not isinstance(drives, list) or not 1 <= len(drives) <= MAX_DRIVES:
            raise ControlsRefused(here + '.drives', 'needs 1 to %d drives' % MAX_DRIVES)
        parsed = []
        for k, d in enumerate(drives):
            where = '%s.drives[%d]' % (here, k)
            if not isinstance(d, dict) or 'bone' not in d or set(d) - {'bone', 'head', 'tail', 'section'} or len(d) < 2:
                raise ControlsRefused(where, 'takes bone and head, tail and/or section')
            if not isinstance(d['bone'], str) or not BONE_NAME.match(d['bone']):
                raise ControlsRefused(where + '.bone', 'needs a bone name of rig.skeleton')
            entry = {'bone': d['bone']}
            for key in ('head', 'tail'):
                if key in d:
                    entry[key] = _vec(d[key], where + '.' + key)
            if 'section' in d:
                entry['section'] = _number(d['section'], where + '.section', -10, 10)
            parsed.append(entry)
        out.append({'name': c['name'], 'min': low, 'max': high, 'default': default, 'drives': parsed})
    conditions = args['conditions']
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= MAX_CONDITIONS:
        raise ControlsRefused('conditions', 'needs 1 to %d conditions (the defaults run before and after them)' % MAX_CONDITIONS)
    by_name = dict((c['name'], c) for c in out)
    parsed_conditions, seen = [], {'defaults', 'defaults_again'}
    for i, cond in enumerate(conditions):
        here = 'conditions[%d]' % i
        if not isinstance(cond, dict) or set(cond) != {'name', 'values'} or not isinstance(cond['values'], dict):
            raise ControlsRefused(here, 'takes name and values {control: value}')
        if not isinstance(cond['name'], str) or not NAME.match(cond['name']) or cond['name'] in seen:
            raise ControlsRefused(here + '.name', 'needs a unique name other than defaults')
        seen.add(cond['name'])
        values = {}
        for key, value in cond['values'].items():
            if key not in by_name:
                raise ControlsRefused(here + '.values', 'names no control %s' % key)
            values[key] = _number(value, '%s.values.%s' % (here, key), by_name[key]['min'], by_name[key]['max'])
        parsed_conditions.append({'name': cond['name'], 'values': values})
    result = {'assembly': base, 'spec': spec, 'controls': out, 'conditions': parsed_conditions}
    if 'mirror' in args:
        from assembly_parametric import validate_parametric
        try:
            result['mirror'] = validate_parametric({'sections': [{'bone': out[0]['drives'][0]['bone'], 'scale': 1}],
                                                    'mirror': args['mirror']})['mirror']
        except InputError as error:
            raise ControlsRefused('mirror', error.reason)
    return result


def table(skeleton, controls, values, mirror=None):
    """The rig.parametric table of one set of control values (the defaults where a value is not given): drives
    become head_offset / tail_offset and section scales, so no rest position is needed here."""
    names = set(b['name'] for b in skeleton)
    heads, tails, sections, touched = {}, {}, {}, []
    for control in controls:
        offset = values.get(control['name'], control['default']) - control['default']
        for drive in control['drives']:
            bone = drive['bone']
            if bone not in names:
                raise ControlsRefused('controls', 'drive names bone %s, which is not in rig.skeleton' % bone)
            if bone not in touched:
                touched.append(bone)
            if 'head' in drive:
                heads[bone] = [a + offset * d for a, d in zip(heads.get(bone, [0., 0., 0.]), drive['head'])]
            if 'tail' in drive:
                tails[bone] = [a + offset * d for a, d in zip(tails.get(bone, [0., 0., 0.]), drive['tail'])]
            if 'section' in drive:
                sections[bone] = sections.get(bone, 1.) + offset * drive['section']
    joints, section_list = [], []
    for bone in touched:
        entry = {'bone': bone}
        if bone in heads:
            entry['head_offset'] = [round(v, 12) for v in heads[bone]]
        if bone in tails:
            entry['tail_offset'] = [round(v, 12) for v in tails[bone]]
        if len(entry) > 1:
            joints.append(entry)
        if bone in sections:
            if not .1 <= sections[bone] <= 10:
                raise ControlsRefused('conditions', 'bone %s gets a section scale of %.4g, outside 0.1 to 10'
                                      % (bone, sections[bone]))
            section_list.append({'bone': bone, 'scale': round(sections[bone], 12)})
    value = {}
    if joints:
        value['joints'] = joints
    if section_list:
        value['sections'] = section_list
    if mirror is not None:
        value['mirror'] = mirror
    return value


def requests(request, skeleton):
    """[(run name, values, assembly_job arguments)]: the defaults, each condition, the defaults again."""
    runs = [('defaults', {})] + [(c['name'], c['values']) for c in request['conditions']] + [('defaults_again', {})]
    out = []
    for name, values in runs:
        args = json.loads(json.dumps(request['assembly']))
        rig = args.setdefault('rig', {})
        rig['parametric'] = table(skeleton, request['controls'], values, request.get('mirror'))
        out.append((name, values, args))
    return out


def _glb(job_id, runs):
    path = os.path.join(runs, job_id, 'artifacts', 'export', 'assembly.glb')
    with open(path, 'rb') as handle:
        return handle.read()


def _summary(report):
    """The comparison summary of one condition against the defaults: per mesh the largest point and morph changes."""
    meshes = []
    for m in report['meshes']:
        meshes.append({'mesh': m['base'], 'vertices': m['vertices'][1], 'rest_position': m['rest_position'],
                       'rest_skinned': m['rest_skinned'],
                       'morphs': dict((k, v) for k, v in m['morphs'].items()),
                       'weights_max': m.get('weights_max')})
    return {'meshes': meshes, 'joints_world_max': report['joints']['world_max'],
            'joints_only_in_one': report['joints']['only_in_base'] + report['joints']['only_in_target']}


def run_controls(runner, request, runs):
    """Run every condition as an assembly_job through runner and compare them; returns the reply."""
    from compare_skinned import compare, read_skinned
    plans = request['plans']
    results, reads = [], {}
    for name, values, args in plans:
        value = runner('assembly_job', args)
        job = value['job_id']
        rig = value.get('rig') or {}
        glb = ((value.get('export') or {}).get('files') or {}).get('assembly.glb')
        reads[name] = read_skinned(_glb(job, runs))
        results.append({'condition': name, 'values': dict((c['name'], values.get(c['name'], c['default']))
                                                          for c in request['controls']),
                        'job_id': job, 'glb': glb, 'parametric': rig.get('parametric'),
                        'rest_check': {'weights_unchanged': rig.get('weights_unchanged'),
                                       'test_pose': rig.get('test_pose')},
                        'export_inverse_bind_max_error': ((value.get('export') or {}).get('glb') or {}).get('inverse_bind_max_error')})
    spec = {'tolerance': 1e-6, 'match': 'index', 'match_tolerance': 1e-5}
    for entry in results:
        if entry['condition'] in ('defaults',):
            continue
        report = compare(reads['defaults'], reads[entry['condition']], spec)
        entry['against_defaults'] = _summary(report)
    back = compare(reads['defaults'], reads['defaults_again'], dict(spec, tolerance=ROUND_TRIP_TOLERANCE))
    worst = 0.
    for m in back['meshes']:
        values = [m['rest_position']['max'], m['rest_skinned']['max'], m.get('weights_max') or 0.] + \
            [v['max'] for v in m['morphs'].values()]
        worst = max([worst] + values)
    worst = max(worst, back['joints']['world_max'], back['joints']['inverse_bind_max'])
    if not back['within_tolerance'] or worst > ROUND_TRIP_TOLERANCE:
        raise RuntimeError('assembly_controls_job: the defaults run after the conditions differs from the first one '
                           'by %.3g' % worst)
    return {'conditions': results, 'round_trip': {'within_tolerance': True, 'max_difference': worst,
                                                  'tolerance': ROUND_TRIP_TOLERANCE,
                                                  'checked': 'every vertex position (rest and skinned), every morph '
                                                             'offset, every joint weight, every joint matrix'},
            'houdini_runs': len(results),
            'note': 'Each condition is its own assembly_job (job_id) with its own files; against_defaults gives the '
                    'largest change by vertex and morph against the defaults run.'}


def prepare(request, runs, import_folder=None):
    """Parent, before any worker: the skeleton, one assembly_job request per run, each validated and its sources
    checked like assembly_job (so a bad condition is refused before Houdini starts)."""
    from assembly_spec import validate_assembly, resolve_sources, skeleton_bones
    from file_io import import_dir
    resolve_sources(request['spec'], runs, import_folder)
    skeleton = skeleton_bones(request['spec'], import_folder or import_dir())
    plans = requests(request, skeleton)
    for name, _, args in plans:
        try:
            resolve_sources(validate_assembly(args), runs, import_folder)
        except InputError as error:
            where = error.path.replace('rig.parametric', 'conditions (%s)' % name)
            raise ControlsRefused(where, error.reason)
    request['plans'] = plans
    return request
