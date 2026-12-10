"""A minimal TOP network: wedge one numeric SOP control, write each variant, optionally render it, then collect.

The request names a job node, one of its numeric controls, a start and end value and 2-6 variants.  Before the
job HIP is saved the worker builds a topnet (/obj/job_tasks) holding only fixed node types:

  wedge (exports each value to the control) -> ropgeometry (the job output, one .bgeo.sc per variant)
                                           -> ropmantra (optional, the job camera, one .png per variant)
  -> waitforall (collect)

No shell, Python or file-pattern TOPs are created.  The local scheduler runs at most max_processes (1-2) Houdini
processes at once; its temp folder is the job folder (outside artifacts) and every output goes to
$HIP/wedge, inside artifacts.  After the HIP is reopened the worker checks the TOP settings, cooks the graph and
reads every variant back: each .bgeo.sc must match the output node cooked in this session with the control at
that value (the control is then restored to its literal), each .png is checked by the parent.

Python 2.7 (worker) and 3 (parent).
"""
import hashlib
import os

FOLDER = 'wedge'
TEXT = (str, type(u''))
KEYS = {'node', 'parm', 'start', 'end', 'count', 'render', 'max_processes'}
NETWORK = '/obj/job_tasks'


def validate_wedge(value, graph):
    from node_ops import PARM, _owner_control
    if not isinstance(value, dict) or set(value) - KEYS or not {'node', 'parm', 'start', 'end', 'count'} <= set(value):
        raise ValueError('wedge takes node, parm, start, end, count, render and max_processes')
    nodes = dict((n['id'], n) for n in graph['nodes'])
    node, parm = value['node'], value['parm']
    if node not in nodes or not isinstance(parm, TEXT) or not PARM.match(parm):
        raise ValueError('wedge needs a job node and one of its controls')
    from sop_controls import settings
    owner = _owner_control(nodes[node], parm)
    desired = [v for name, _, v in settings(nodes[node]) if name == owner]
    if owner is None or not desired or not all(type(v) is float for v in (desired[0] if isinstance(desired[0], list) else [desired[0]])):
        raise ValueError('wedge needs a float control the job sets: %s/%s' % (node, parm))
    ops = graph.get('node_ops') or {}
    if (node, parm) in set((d['node'], d['parm']) for d in ops.get('driven', []) + ops.get('keys', [])):
        raise ValueError('A wedged control cannot also carry a node_ops reference, expression or keys')
    start, end, count = value['start'], value['end'], value['count']
    if type(start) not in (int, float) or type(end) not in (int, float) or not -1e6 <= start <= 1e6 \
            or not -1e6 <= end <= 1e6 or start == end:
        raise ValueError('wedge start and end are different numbers')
    if type(count) is not int or not 2 <= count <= 6:
        raise ValueError('wedge count is 2 to 6')
    render = value.get('render', False)
    if type(render) is not bool or (render and not graph.get('render')):
        raise ValueError('wedge render needs the job render block')
    if render and graph['render']['engine'] == 'opengl':
        raise ValueError('wedge render runs Mantra, not the opengl engine')
    processes = value.get('max_processes', 1)
    if type(processes) is not int or not 1 <= processes <= 2:
        raise ValueError('wedge max_processes is 1 or 2')
    values = [float(start) + (float(end) - float(start)) * i / (count - 1) for i in range(count)]
    return {'node': str(node), 'parm': str(parm), 'values': values, 'render': render, 'max_processes': processes}


def wedge_files(spec):
    files = ['geo_%d.bgeo.sc' % i for i in range(len(spec['values']))]
    if spec['render']:
        files += ['render_%d.png' % i for i in range(len(spec['values']))]
    return files


def top_controls(spec, graph, cwd):
    """[(node, parm, value)] for every TOP setting the worker sets and checks after reopening."""
    values = spec['values']
    controls = [('w', 'wedgecount', len(values)), ('w', 'wedgeattributes', 1), ('w', 'name1', 'wedgevalue'),
                ('w', 'type1', 0), ('w', 'wedgetype1', 0), ('w', 'floatrange1x', values[0]), ('w', 'floatrange1y', values[-1]),
                ('w', 'exportchannel1', 1), ('w', 'channel1', '/obj/job_geometry/%s/%s' % (spec['node'], spec['parm'])),
                ('geometry', 'soppath', '/obj/job_geometry/' + graph['output']),
                ('geometry', 'sopoutput', '$HIP/' + FOLDER + '/geo_`@wedgeindex`.bgeo.sc'),
                ('localscheduler', 'maxprocsmenu', 2), ('localscheduler', 'maxprocs', spec['max_processes']),
                ('localscheduler', 'tempdirmenu', 2),
                ('localscheduler', 'tempdircustom', os.path.join(cwd, 'pdgtemp').replace('\\', '/'))]
    if spec['render']:
        render = graph['render']
        controls += [('render', 'camera', '/obj/job_camera'), ('render', 'override_camerares', 0),
                     ('render', 'vm_picture', '$HIP/' + FOLDER + '/render_`@wedgeindex`.png'),
                     ('render', 'vm_renderengine', render['engine']),
                     ('render', 'vm_samplesx', render['samples']), ('render', 'vm_samplesy', render['samples'])]
    return controls


def build_wedge(hou, spec, graph, cwd):
    """Worker, before the HIP is saved."""
    net = hou.node('/obj').createNode('topnet', 'job_tasks')
    wedge = net.createNode('wedge', 'w')
    wedge.parm('wedgeattributes').set(1)
    geometry = net.createNode('ropgeometry', 'geometry')
    geometry.setInput(0, wedge)
    collect = net.createNode('waitforall', 'collect')
    collect.setInput(0, geometry)
    if spec['render']:
        render = net.createNode('ropmantra', 'render')
        render.setInput(0, wedge)
        collect.setInput(1, render)
    for name, parm, value in top_controls(spec, graph, cwd):
        target = net.node(name).parm(parm)
        target.deleteAllKeyframes()
        target.set(value)
    return net


def _check_controls(hou, spec, graph, cwd):
    net = hou.node(NETWORK)
    if net is None:
        raise ValueError('TOP network missing after reopening')
    expected = ['collect', 'geometry', 'localscheduler', 'w'] + (['render'] if spec['render'] else [])
    if sorted(c.name() for c in net.children()) != sorted(expected):
        raise ValueError('TOP network nodes differ from the request')
    for name, parm, value in top_controls(spec, graph, cwd):
        target = net.node(name).parm(parm)
        if target.keyframes():
            raise ValueError('TOP setting has keys: %s/%s' % (name, parm))
        actual = target.unexpandedString() if isinstance(value, TEXT) else target.eval()
        if (actual != value) if isinstance(value, TEXT) else abs(actual - value) > 1e-6:
            raise ValueError('TOP setting changed: %s/%s' % (name, parm))
    return net


def _counts(geo):
    return len(geo.points()), len(geo.prims()), [round(v, 4) for v in geo.boundingBox().sizevec()]


def run_wedge(hou, spec, graph, out, cwd):
    """Worker, after the HIP is reopened: cook the TOP graph and read every variant back."""
    import pdg
    net = _check_controls(hou, spec, graph, cwd)
    collect = net.node('collect')
    collect.cook(True)
    context = collect.getPDGGraphContext()
    if not context.cook(True, pdg.cookType.Full, collect.getPDGNode().name):
        raise ValueError('TOP graph failed to cook')
    folder = os.path.join(out, FOLDER)
    if sorted(os.listdir(folder)) != sorted(wedge_files(spec)):
        raise ValueError('TOP outputs differ from the request: ' + ', '.join(sorted(os.listdir(folder))))
    source = hou.node('/obj/job_geometry/' + graph['output'])
    control = hou.node('/obj/job_geometry/' + spec['node']).parm(spec['parm'])
    literal = control.eval()
    variants = []
    try:
        for index, value in enumerate(spec['values']):
            control.set(value)
            expected = _counts(source.geometry())
            geo = hou.Geometry()
            geo.loadFromFile(os.path.join(folder, 'geo_%d.bgeo.sc' % index))
            actual = _counts(geo)
            if actual[:2] != expected[:2] or any(abs(a - b) > 1e-3 * max(1., abs(b)) for a, b in zip(actual[2], expected[2])):
                raise ValueError('Wedge variant %d does not match the output with %s = %g' % (index, spec['parm'], value))
            variants.append({'index': index, 'value': value, 'points': actual[0], 'primitives': actual[1], 'bounds': actual[2]})
    finally:
        control.set(literal)
    if control.eval() != literal or control.keyframes():
        raise ValueError('Wedged control was not restored')
    return {'node': spec['node'], 'parm': spec['parm'], 'variants': variants, 'files': _hashes(folder, wedge_files(spec))}


def _hashes(folder, names):
    result = {}
    for name in names:
        with open(os.path.join(folder, name), 'rb') as handle:
            result[name] = hashlib.sha256(handle.read()).hexdigest()
    return result


def verified_wedge(job, request, report):
    """Parent: artifacts/wedge holds exactly the variants, with the reported hashes; renders are real PNGs."""
    import json
    from render_png import read_png
    from schema import validate_sop_request
    graph, _ = validate_sop_request(json.loads(request))
    spec = graph.get('wedge')
    folder = os.path.join(job, 'artifacts', FOLDER)
    if spec is None:
        if os.path.exists(folder) or 'wedge' in report:
            raise ValueError('Unrequested wedge outputs')
        return None
    claimed = report.get('wedge')
    names = wedge_files(spec)
    if not isinstance(claimed, dict) or sorted(os.listdir(folder)) != sorted(names) or claimed.get('files') != _hashes(folder, names):
        raise ValueError('Wedge outputs differ from the report')
    if [v.get('value') for v in claimed.get('variants', [])] != spec['values']:
        raise ValueError('Wedge values differ from the request')
    if spec['render']:
        renders = []
        for name in names:
            if name.endswith('.png'):
                with open(os.path.join(folder, name), 'rb') as handle:
                    info = read_png(handle.read())
                if [info['width'], info['height']] != graph['render']['resolution'] or info['max'] <= 0:
                    raise ValueError('Wedge render does not match the request: ' + name)
                renders.append({'file': name, 'coverage': info.get('coverage')})
        claimed['renders'] = renders
    return claimed


def wedge_schema():
    return {'type': 'object', 'additionalProperties': False, 'required': ['node', 'parm', 'start', 'end', 'count'],
            'description': 'Optional minimal TOP wedge: vary one float control of a job node from start to end over '
                           '2-6 variants with a Wedge TOP, write the job output for each through ROP Geometry (and, with '
                           'render true and a render block, a Mantra PNG through ROP Mantra), then collect with Wait for '
                           'All. At most max_processes (1-2) Houdini processes run at once; outputs stay in artifacts/wedge '
                           'and are read back against the output node cooked at each value.',
            'properties': {'node': {'type': 'string'}, 'parm': {'type': 'string'},
                           'start': {'type': 'number'}, 'end': {'type': 'number'},
                           'count': {'type': 'integer', 'minimum': 2, 'maximum': 6},
                           'render': {'type': 'boolean', 'default': False},
                           'max_processes': {'type': 'integer', 'minimum': 1, 'maximum': 2, 'default': 1}}}
