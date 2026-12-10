"""Optional make_hda block of sop_graph_job: collapse some job nodes into a new HDA saved with the job.

The job network itself is never changed: the chosen nodes are copied into a scratch subnet, wired to its
inputs, given promoted parameters (each internal parm then reads ch("../<name>")) and saved as
artifacts/<name>.hda.  After the HIP is reopened the HDA file is installed, one instance is cooked on the
same inputs and must give the same point count and bounds as the original output node.  A promoted
parameter's default is the job's literal value, so the copy cooks exactly like the job.

Validation: Python 2.7 and 3, no Houdini imports.  *_houdini helpers run in hython.
"""
import hashlib
import os
import re
import shutil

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


def validate_make_hda(value, graph):
    from node_ops import PARM, SPARE, _owner_control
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
        raise ValueError('promote lists at most %d parameters' % MAX_PROMOTED)
    promoted, names, targets = [], set(), set()
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) - {'node', 'parm', 'name', 'label', 'min', 'max'} \
                or not {'node', 'parm', 'name', 'min', 'max'} <= set(entry):
            raise ValueError('promote entries take node, parm, name, label, min and max')
        node, parm, pname = entry['node'], entry['parm'], entry['name']
        if node not in chosen or not isinstance(parm, STRING) or not PARM.match(parm) or _owner_control(nodes[node], parm) is None:
            raise ValueError('promote needs a numeric control the job sets on one of the HDA nodes: %s/%s' % (node, parm))
        if not isinstance(pname, STRING) or not SPARE.match(pname) or pname in names or (node, parm) in targets:
            raise ValueError('promoted names are distinct lowercase names, one per parm')
        plabel = entry.get('label', pname)
        if not isinstance(plabel, STRING) or not LABEL.match(plabel):
            raise ValueError('promoted labels are 1-48 plain characters')
        lo, hi = entry['min'], entry['max']
        if type(lo) not in (int, float) or type(hi) not in (int, float) or not -1e6 <= lo < hi <= 1e6:
            raise ValueError('promote min must be below max')
        names.add(pname)
        targets.add((node, parm))
        promoted.append({'node': str(node), 'parm': str(parm), 'name': str(pname), 'label': str(plabel),
                         'min': float(lo), 'max': float(hi)})
    driven = set((d['node'], d['parm']) for d in (graph.get('node_ops') or {}).get('driven', []))
    keyed = set((k['node'], k['parm']) for k in (graph.get('node_ops') or {}).get('keys', []))
    if targets & (driven | keyed):
        raise ValueError('A promoted parm cannot also carry a node_ops reference, expression or keys')
    for item in (graph.get('node_ops') or {}).get('driven', []):
        if item['node'] in chosen:
            sources = re.findall(r'\.\./([a-z][a-z0-9_]{0,23})/', item['expression'])
            if any(source not in chosen for source in sources):
                raise ValueError('A node inside make_hda reads a channel of a node outside it: ' + item['node'])
    return {'name': str(name), 'label': str(label), 'nodes': order, 'output': str(value['output']),
            'inputs': [str(i) for i in inputs], 'promote': promoted}


# ---- worker side (hython 17.5, Python 2.7) ------------------------------------------------------------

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
        copies = dict(zip(spec['nodes'], hou.copyNodesTo(originals, subnet)))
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
    finally:
        holder.destroy()
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        digest.update(handle.read())
    return {'name': spec['name'], 'label': spec['label'], 'file': os.path.basename(path), 'sha256': digest.hexdigest(),
            'nodes': list(spec['nodes']), 'inputs': list(spec['inputs']), 'promoted': promoted, 'points': points}


def verified_make_hda(job, request, report):
    """Parent: artifacts/hda holds exactly the requested HDA, with the hash the worker reported."""
    import json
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
                           'default is the job value, which must lie in min..max. The saved HDA is installed after the '
                           'HIP is reopened and must cook like the original output node.'}
