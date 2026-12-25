"""Optional make_hda block of sop_graph_job: collapse some job nodes into a new HDA saved with the job.

The job network itself is never changed: the chosen nodes are copied into a scratch subnet, wired to its
inputs, given promoted parameters (each internal parm then reads ch("../<name>")) and saved as
artifacts/<name>.hda.  After the HIP is reopened the HDA file is installed, one instance is cooked on the
same inputs and must give the same point count and bounds as the original output node.  A promoted
parameter's default is the job's literal value, so the copy cooks exactly like the job.

Validation: Python 2.7 and 3, no Houdini imports.  *_houdini helpers run in hython.
"""
import functools
import hashlib
import json
import math
import os
import re
import shutil
import time

from input_errors import InputError, shown

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

NAME = re.compile(r'^[a-z][a-z0-9_]{2,31}\Z')
LABEL = re.compile(r'^[A-Za-z0-9 _.()-]{1,48}\Z')
MAX_PROMOTED = 32
REFUSED_KINDS = ('noise_material',)  # its shader lives outside the SOP network
SCRATCH = 'make_hda_scratch'
TOLERANCE = 1e-4
CHECK_SECONDS = 10.  # changed-value cooks stop here; the rest is reported as not checked
XYZ = ('t', 'r', 's', 'p', 'size', 'origin', 'dir', 'center')
REQUIRED = ('node', 'parm', 'name', 'min', 'max')
LIMIT = 1e6


def _controls(item):
    """[(channel, value)] of the numeric controls the job sets on this node.

    Only tuples Houdini splits into x, y, z are expanded; another one (a colour, a tube radius) is listed as its name
    with * and no value, because its channel letters differ from node to node."""
    from sop_controls import settings
    found = []
    for name, mode, value in settings(item):
        if mode == 'scalar' and type(value) in (int, float):
            found.append((name, value))
        elif mode == 'tuple' and all(type(v) in (int, float) for v in value):
            found.extend((name + c, v) for c, v in zip('xyz', value)) if name in XYZ else found.append((name + '*', None))
    return found


def _example(nodes, chosen, node=None):
    """A promote entry that this very job would accept, as compact JSON; None when no chosen node has a control."""
    for name in ([node] if node in chosen else []) + list(chosen):
        controls = [c for c in _controls(nodes[name]) if c[1] is not None]
        if controls:
            parm, value = controls[0]
            return json.dumps({'node': name, 'parm': parm, 'name': 'my_' + re.sub('[^a-z0-9_]', '_', parm.lower())[:20],
                               'min': value - 1, 'max': value + 1}, sort_keys=True)
    return None


def _promote_entry(entry, where, nodes, chosen, promoted):
    """One checked promote entry; every refusal names the field and shows an entry that would pass."""
    from node_ops import PARM, SPARE, _owner_control
    keys = 'node, parm, name, min and max (label is optional)'
    if not isinstance(entry, dict):
        raise InputError(where, 'a promote entry is an object with ' + keys, example=_example(nodes, chosen))
    example = _example(nodes, chosen, entry.get('node') if isinstance(entry.get('node'), STRING) else None)
    unknown = sorted(str(k) for k in set(entry) - set(REQUIRED) - {'label'})
    if unknown:
        raise InputError(where + '.' + shown(unknown[0]).strip("u'"), 'unknown key; a promote entry takes ' + keys, example=example)
    missing = [k for k in REQUIRED if k not in entry]
    if missing:
        raise InputError(where + '.' + missing[0], 'missing required key%s %s; a promote entry takes %s'
                         % ('s' if len(missing) > 1 else '', ', '.join(missing), keys), example=example)
    node, parm, name, label = entry['node'], entry['parm'], entry['name'], entry.get('label', entry['name'])
    if not isinstance(node, STRING) or node not in chosen:
        raise InputError(where + '.node', '%s is not one of make_hda.nodes' % shown(node), allowed=', '.join(chosen), example=example)
    if not isinstance(parm, STRING) or not PARM.match(parm) or _owner_control(nodes[node], parm) is None:
        raise InputError(where + '.parm', '%s is not a numeric control the job sets on %s' % (shown(parm), node),
                         allowed=', '.join(c for c, _ in _controls(nodes[node])[:40]) or 'none on this node', example=example)
    if any((p['node'], p['parm']) == (node, parm) for p in promoted):
        raise InputError(where + '.parm', '%s/%s is already promoted by an earlier entry' % (node, parm))
    if not isinstance(name, STRING) or not SPARE.match(name):
        raise InputError(where + '.name', '%s is not a parameter name: 1-24 lowercase letters, digits or _, a letter first'
                         % shown(name), example=example)
    if any(p['name'] == name for p in promoted):
        raise InputError(where + '.name', '%s is already the name of an earlier entry; each name is used once' % name)
    if not isinstance(label, STRING) or not LABEL.match(label):
        raise InputError(where + '.label', 'a label is 1-48 letters, digits, spaces or _.()-')
    for key in ('min', 'max'):
        if type(entry[key]) not in (int, float) or not -LIMIT <= entry[key] <= LIMIT:
            raise InputError(where + '.' + key, '%s must be a number from %g to %g' % (key, -LIMIT, LIMIT), example=example)
    if not entry['min'] < entry['max']:
        raise InputError(where + '.min', 'min %g must be below max %g' % (entry['min'], entry['max']))
    value = dict(_controls(nodes[node])).get(parm)
    if value is not None and not entry['min'] <= value <= entry['max']:
        raise InputError(where + ('.min' if value < entry['min'] else '.max'),
                         'the job sets %s/%s to %g, which must lie from min to max' % (node, parm, value), value=value)
    return {'node': str(node), 'parm': str(parm), 'name': str(name), 'label': str(label),
            'min': float(entry['min']), 'max': float(entry['max'])}


def validate_make_hda(value, graph):
    if not isinstance(value, dict) or set(value) - {'name', 'label', 'nodes', 'output', 'promote'} \
            or not {'name', 'nodes', 'output'} <= set(value):
        raise ValueError('make_hda takes name, label, nodes, output and promote')
    name, label = value['name'], value.get('label', value['name'])
    if not isinstance(name, STRING) or not NAME.match(name) or not isinstance(label, STRING) or not LABEL.match(label):
        raise ValueError('make_hda name is 3-32 lowercase letters, digits or _; label is 1-48 plain characters')
    nodes = dict((n['id'], n) for n in graph['nodes'])
    chosen = value['nodes']
    if type(chosen) is not list or not chosen or len(set(chosen)) != len(chosen) or any(c not in nodes for c in chosen):
        raise ValueError('make_hda nodes lists distinct job node ids')
    if any(nodes[c]['type'] in REFUSED_KINDS for c in chosen):
        raise ValueError('make_hda cannot include ' + ', '.join(REFUSED_KINDS))
    if value['output'] not in chosen:
        raise ValueError('make_hda output must be one of its nodes')
    inputs = []
    for link in graph['connections']:
        if link['dst'] in chosen and link['src'] not in chosen and link['src'] not in inputs:
            inputs.append(link['src'])
    if len(inputs) > 4:
        raise ValueError('make_hda nodes may take at most 4 outside inputs')
    order = [n['id'] for n in graph['nodes'] if n['id'] in chosen]
    raw = value.get('promote', [])
    if type(raw) is not list or len(raw) > MAX_PROMOTED:
        raise InputError('make_hda.promote', 'must be a list of at most %d entries' % MAX_PROMOTED, maximum=MAX_PROMOTED)
    promoted = []
    for index, entry in enumerate(raw):
        promoted.append(_promote_entry(entry, 'make_hda.promote[%d]' % index, nodes, order, promoted))
    driven = set((d['node'], d['parm']) for d in (graph.get('node_ops') or {}).get('driven', []))
    keyed = set((k['node'], k['parm']) for k in (graph.get('node_ops') or {}).get('keys', []))
    for index, item in enumerate(promoted):
        if (item['node'], item['parm']) in driven | keyed:
            raise InputError('make_hda.promote[%d].parm' % index, '%s/%s also carries a node_ops reference, expression or '
                             'keys; promote another parm or drop that node_ops entry' % (item['node'], item['parm']))
    for item in (graph.get('node_ops') or {}).get('driven', []):
        if item['node'] in chosen:
            sources = re.findall(r'\.\./([a-z][a-z0-9_]{0,23})/', item['expression'])
            if any(source not in chosen for source in sources):
                raise ValueError('A node inside make_hda reads a channel of a node outside it: ' + item['node'])
    return {'name': str(name), 'label': str(label), 'nodes': order, 'output': str(value['output']),
            'inputs': [str(i) for i in inputs], 'promote': promoted}


# ---- worker side (hython 17.5, Python 2.7) ------------------------------------------------------------

def _named(function):
    """A refusal raised inside starts with "make_hda: ", which is how the parent knows it may show the line."""
    @functools.wraps(function)
    def call(*args, **kw):
        try:
            return function(*args, **kw)
        except ValueError as error:
            raise ValueError('make_hda: %s' % error)
    return call


def worker_hda_error(stderr):
    """Parent: the worker's own one-line make_hda refusal, printable ASCII, or None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (make_hda: .+)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


@_named
def build_hda(hou, root, spec, out):
    """Copy the chosen nodes into a scratch subnet, promote parms, save artifacts/<name>.hda; the scratch is removed."""
    if hou.nodeType(hou.sopNodeTypeCategory(), spec['name']) is not None:
        raise ValueError('An operator type with this name already exists: ' + spec['name'])
    # Houdini keeps backup copies next to a re-saved HDA, so it is built outside artifacts and copied in once.
    build = os.path.join(os.path.dirname(out), 'hda_build')
    os.mkdir(build)
    path = os.path.join(build, spec['name'] + '.hda')
    holder = hou.node('/obj').createNode('geo', SCRATCH, run_init_scripts=False)
    try:
        subnet = holder.createNode('subnet', spec['name'], run_init_scripts=False)
        originals = [root.node(n) for n in spec['nodes']]
        # copyNodesTo does not keep the given order, so the copies are found by name.
        copies = dict((n.name(), n) for n in hou.copyNodesTo(originals, subnet))
        if set(copies) != set(spec['nodes']):
            raise ValueError('The copied nodes do not have the names of the job nodes')
        for name in spec['nodes']:
            for index, source in enumerate(root.node(name).inputs()):
                if source is not None and source.name() in spec['inputs']:
                    copies[name].setInput(index, subnet.indirectInputs()[spec['inputs'].index(source.name())])
        output = subnet.createNode('output', 'output0', run_init_scripts=False)
        output.setInput(0, copies[spec['output']])
        group = subnet.parmTemplateGroup()
        values = []
        for item in spec['promote']:
            parm = copies[item['node']].parm(item['parm'])
            kind = parm.parmTemplate().type().name() if parm is not None else None
            if kind not in ('Float', 'Int'):
                raise ValueError('Promoted parm is not a float or int: %s/%s' % (item['node'], item['parm']))
            value = parm.eval()
            if not item['min'] <= value <= item['max']:
                raise ValueError('%s/%s is %r, outside the promoted range' % (item['node'], item['parm'], value))
            if kind == 'Float':
                template = hou.FloatParmTemplate(item['name'], item['label'], 1, default_value=(value,),
                                                 min=item['min'], max=item['max'])
            else:
                template = hou.IntParmTemplate(item['name'], item['label'], 1, default_value=(int(value),),
                                               min=int(item['min']), max=int(item['max']))
            group.append(template)
            values.append((item, value))
        subnet.setParmTemplateGroup(group)
        for item, value in values:
            subnet.parm(item['name']).set(value)
            copies[item['node']].parm(item['parm']).setExpression('ch("../%s")' % item['name'], hou.exprLanguage.Hscript, True)
        count = len(spec['inputs'])
        asset = subnet.createDigitalAsset(name=spec['name'], hda_file_name=path, description=spec['label'],
                                          min_num_inputs=count, max_num_inputs=count, ignore_external_references=True)
        definition = asset.type().definition()
        definition.setParmTemplateGroup(group)
        definition.save(path, asset)
    finally:
        holder.destroy()
    hou.hda.uninstallFile(path, change_oplibraries_file=False)
    folder = os.path.join(out, 'hda')
    os.mkdir(folder)
    final = os.path.join(folder, spec['name'] + '.hda')
    shutil.copyfile(path, final)
    return final


def nearby_value(value, low, high, integer):
    """Another value of a promoted parm, a modest step toward the side with more room; None when there is none."""
    if integer:
        low, high = int(math.ceil(low)), int(math.floor(high))
        steps = [value + 1, value - 1] if high - value >= value - low else [value - 1, value + 1]
        return next((v for v in steps if low <= v <= high), None)
    up, down = high - value, value - low
    step = min(max(up, down) / 2., max(abs(value) * .25, .05))
    return (value + step if up >= down else value - step) if step > 0 else None


def largest_difference(first, second):
    """Largest coordinate difference of two flat position lists of the same length."""
    return max([abs(a - b) for a, b in zip(first, second)] or [0.])


def _measured(hou, node):
    """(points, primitives, flat positions) after a cook, or None when the node cannot cook with these values."""
    try:
        node.cook(force=True)
        geo = node.geometry()
        return len(geo.points()), len(geo.prims()), geo.pointFloatAttribValues('P')
    except hou.OperationFailed:
        return None


def check_changed_values(hou, root, spec, instance, original, clock=time.time):
    """Set each promoted parm, and the job parm it stands for, to the same other value: both must cook alike."""
    checks, start, slowest = [], clock(), 0.
    base = _measured(hou, original)
    for item in spec['promote']:
        outer, inner = instance.parm(item['name']), root.node(item['node']).parm(item['parm'])
        value, kept = outer.eval(), inner.eval()
        other = nearby_value(value, item['min'], item['max'], outer.parmTemplate().type().name() == 'Int')
        entry = {'name': item['name'], 'value': other, 'checked': False}
        checks.append(entry)
        if other is None:
            entry['reason'] = 'no other value fits the range'
            continue
        if clock() - start + slowest > CHECK_SECONDS:
            entry['reason'] = 'the time for these checks (%d s) was used up' % CHECK_SECONDS
            continue
        began = clock()
        try:
            outer.set(other)
            inner.set(other)
            a, b = _measured(hou, instance), _measured(hou, original)
        finally:
            outer.set(value)
            inner.set(kept)
        slowest = max(slowest, clock() - began)
        if a is None and b is None:
            entry['reason'] = 'neither the job node nor the HDA cooks with this value'
            continue
        if a is None or b is None or a[:2] != b[:2]:
            raise ValueError('HDA instance with %s = %r cooks differently from the job with %s/%s at that value'
                             % (item['name'], other, item['node'], item['parm']))
        difference = largest_difference(a[2], b[2])
        size = max([1.] + [abs(v) for v in b[2]])
        if not difference <= TOLERANCE * size:
            raise ValueError('HDA instance with %s = %r differs from the job by %g' % (item['name'], other, difference))
        entry.update(checked=True, points=a[0], max_difference=difference,
                     output_changed=base is None or b[:2] != base[:2] or largest_difference(b[2], base[2]) > 1e-9)
    if checks:
        original.cook(force=True)
    return checks


@_named
def verify_hda(hou, root, spec, path):
    """Install the saved HDA, cook one instance on the job's own inputs and compare with the original output."""
    hou.hda.installFile(path, change_oplibraries_file=False)
    definitions = hou.hda.definitionsInFile(path)
    if [d.nodeTypeName() for d in definitions] != [spec['name']]:
        raise ValueError('Saved HDA holds unexpected definitions')
    definition = definitions[0]
    if any(s in definition.sections() for s in ('PythonModule', 'OnCreated', 'OnLoaded', 'OnInstalled')):
        raise ValueError('Saved HDA unexpectedly holds scripts')
    holder = hou.node('/obj').createNode('geo', SCRATCH, run_init_scripts=False)
    try:
        instance = holder.createNode(spec['name'], 'check', run_init_scripts=False)
        merges = []
        for index, source in enumerate(spec['inputs']):
            relay = holder.createNode('object_merge', 'in%d' % index, run_init_scripts=False)
            relay.parm('objpath1').set(root.node(source).path())
            instance.setInput(index, relay)
            merges.append(relay)
        for item in spec['promote']:
            parm = instance.parm(item['name'])
            if parm is None:
                raise ValueError('Saved HDA lacks promoted parm ' + item['name'])
        instance.cook(force=True)
        original = root.node(spec['output'])
        original.cook(force=True)
        a, b = instance.geometry(), original.geometry()
        if len(a.points()) != len(b.points()) or len(a.prims()) != len(b.prims()):
            raise ValueError('HDA instance cooks differently from the job output %s' % spec['output'])
        box_a, box_b = a.boundingBox(), b.boundingBox()
        for u, v in zip(list(box_a.minvec()) + list(box_a.maxvec()), list(box_b.minvec()) + list(box_b.maxvec())):
            if abs(u - v) > TOLERANCE * max(1., abs(v)):
                raise ValueError('HDA instance bounds differ from the job output %s' % spec['output'])
        promoted = [{'name': i['name'], 'label': i['label'], 'default': instance.parm(i['name']).eval(),
                     'min': i['min'], 'max': i['max'], 'drives': i['node'] + '/' + i['parm']} for i in spec['promote']]
        points = len(a.points())
        changed = check_changed_values(hou, root, spec, instance, original)
    finally:
        holder.destroy()
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        digest.update(handle.read())
    return {'name': spec['name'], 'label': spec['label'], 'file': os.path.basename(path), 'sha256': digest.hexdigest(),
            'nodes': list(spec['nodes']), 'inputs': list(spec['inputs']), 'promoted': promoted, 'points': points,
            'changed_value_checks': changed}


def verified_make_hda(job, request, report):
    """Parent: artifacts/hda holds exactly the requested HDA, with the hash the worker reported."""
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    spec = graph.get('make_hda')
    folder = os.path.join(job, 'artifacts', 'hda')
    if spec is None:
        if os.path.exists(folder) or 'make_hda' in report:
            raise ValueError('Unrequested HDA output')
        return None
    claimed = report.get('make_hda')
    if not isinstance(claimed, dict) or sorted(os.listdir(folder)) != [spec['name'] + '.hda']:
        raise ValueError('HDA output differs from the request')
    digest = hashlib.sha256()
    with open(os.path.join(folder, spec['name'] + '.hda'), 'rb') as handle:
        digest.update(handle.read())
    if claimed.get('sha256') != digest.hexdigest() or claimed.get('name') != spec['name']:
        raise ValueError('HDA evidence differs from the saved file')
    return claimed


def make_hda_schema():
    ident = {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}
    return {'type': 'object', 'additionalProperties': False, 'required': ['name', 'nodes', 'output'],
            'properties': {
                'name': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{2,31}$'},
                'label': {'type': 'string', 'pattern': '^[A-Za-z0-9 _.()-]{1,48}$'},
                'nodes': {'type': 'array', 'minItems': 1, 'items': ident}, 'output': ident,
                'promote': {'type': 'array', 'maxItems': MAX_PROMOTED, 'items': {
                    'type': 'object', 'additionalProperties': False, 'required': ['node', 'parm', 'name', 'min', 'max'],
                    'properties': {'node': ident, 'parm': {'type': 'string', 'pattern': '^[A-Za-z_][A-Za-z0-9_]{0,31}$'},
                                   'name': ident, 'label': {'type': 'string', 'pattern': '^[A-Za-z0-9 _.()-]{1,48}$'},
                                   'min': {'type': 'number'}, 'max': {'type': 'number'}}}}},
            'description': 'Collapse job nodes into a new SOP HDA saved as artifacts/<name>.hda (the job network is '
                           'unchanged). Links from other job nodes become the HDA inputs (up to 4, in graph order). '
                           'promote adds HDA parameters that drive a numeric control of an inner node (e.g. sizex); its '
                           'default is the job value, which must lie in min..max, e.g. {"node": "b", "parm": "sizey", '
                           '"name": "height", "min": 0.1, "max": 10}; label is optional. A refused entry names its '
                           'field (make_hda.promote[i].parm) and shows an entry this job accepts. The saved HDA is '
                           'installed after the HIP is reopened and must cook like the original output node, first with '
                           'the job values, then with each promoted parm at another value in its range set on both '
                           '(reply make_hda.changed_value_checks; output_changed false: the parm has no visible effect).'}
