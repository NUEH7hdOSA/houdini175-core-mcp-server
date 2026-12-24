# hython probe.py <production folder> <out folder> [case ...]: builds and checks many shape requests in ONE hython start.
import io, json, os, sys, time, traceback
code, out = sys.argv[1:3]
sys.path.insert(0, code)
import hou
from schema import validate_sop_request
from sop_controls import houdini_type, apply_settings, observe
from sim_build import build_sim
from sculpt_spec import KINDS as SCULPT
from sculpt_build import checked_sculpt
from shape_keys import KINDS, add_sliders, checked_shape

def link(a, b, s=0): return {'src': a, 'dst': b, 'input': s}
def chain(*n): return [link(a, b) for a, b in zip(n, n[1:])]
def node(i, t, **p): return {'id': i, 'type': t, 'params': p}
def job(nodes, links, output): return {'delivery': 'hip_bgeo', 'nodes': nodes, 'connections': links, 'output': output}
def st(brush, path, radius, strength, **k): return dict(brush=brush, path=path, radius=radius, strength=strength, **k)
WIDE = node('wide', 'sculpt', symmetry='x', strokes=[st('raise', [[.48, 0, .1]], .35, .08)])
CHIN = node('chin', 'sculpt', strokes=[st('raise', [[0, -.4, .3]], .25, .07)])
SAVES = [node('sa', 'shape_save', name='face_wide'), node('sb', 'shape_save', name='chin_long')]
def saved(before=(), last='b', fine=0):
    """base (+ more nodes) -> two sculpts -> two saves; ends in sb"""
    n = [node('b', 'sphere', radius=.5, rows=24, cols=32)] + list(before) + [WIDE, CHIN] + SAVES
    names = ['b'] + [x['id'] for x in before]
    return n, chain(*names) + [link(names[-1], 'wide'), link(names[-1], 'chin'), link(names[-1], 'sa'), link('wide', 'sa', 1), link('sa', 'sb'), link('chin', 'sb', 1)]
def use(w, before=(), **k):
    n, l = saved(before)
    return job(n + [node('x', 'shape_apply', weights=w, **k)], l + [link('sb', 'x')], 'x')
NORMALS, CORNERS = [node('n', 'normal', cusp_angle=180)], [node('n', 'normal', cusp_angle=5)]
C = {}
for w in (0, .5, 1): C['apply_%d' % (100 * w)] = use({'face_wide': w})
C['apply_0_all'] = use({'face_wide': 0, 'chin_long': 0}, NORMALS)
C['both'] = use({'face_wide': 1, 'chin_long': 1}, NORMALS)
C['both_corner_normals'] = use({'face_wide': 1, 'chin_long': 1}, CORNERS)
C['opposite_keep'] = use({'face_wide': -1, 'chin_long': 2}, keep_shapes=1)
C['colored'] = use({'face_wide': .5, 'chin_long': 1}, [node('c', 'color', color=[.8, .5, .3])])
n = [node('b', 'sphere', radius=.5, rows=24, cols=32), node('c', 'color', color=[.8, .5, .3]), node('t', 'attribnoise', attribute='Cd', amplitude=.4, element_size=.3), node('s', 'shape_save', name='blush')]
C['color_only'] = job(n + [node('x', 'shape_apply', weights={'blush': .5})], chain('b', 'c', 't') + [link('c', 's'), link('t', 's', 1), link('s', 'x')], 'x')
C['color_onto_plain'] = job(n + [node('x', 'shape_apply', weights={'blush': 1})], chain('b', 'c', 't') + [link('b', 's'), link('t', 's', 1), link('s', 'x')], 'x')
n, l = saved()
C['from_input_1'] = job(n + [node('m', 'mountain', height=.05, element_size=.3), node('x', 'shape_apply', weights={'face_wide': 1})], l + [link('b', 'm'), link('m', 'x'), link('sb', 'x', 1)], 'x')
C['after_xform'] = job(n + [node('m', 'xform', rotate=[0, 90, 0], scale=[2, 2, 2]), node('x', 'shape_apply', weights={'face_wide': 1})], l + [link('sb', 'm'), link('m', 'x')], 'x')
def carry(targets, **k):
    ids = ['b'] + [t['id'] for t in targets]
    return job(n + targets + [node('t', 'shape_transfer', **k), node('x', 'shape_apply', weights={'face_wide': 1, 'chin_long': 1})], l + chain(*ids) + [link(ids[-1], 't'), link('sb', 't', 1), link('t', 'x')], 'x')
C['transfer_same'] = carry([])
C['transfer_split_points'] = carry([node('m', 'facet', unique_points=1)])
C['transfer_remesh'] = carry([node('m', 'voxel_remesh', voxel_size=.03)])
C['transfer_scaled'] = carry([node('m', 'voxel_remesh', voxel_size=.04), node('g', 'xform', scale=[1.5, 2, 1.5], translate=[3, 1, 0])], align='bounds', landmarks=[{'from': [0, -.4, .3], 'to': [3, .15, .5]}])
C['transfer_fades'] = carry([node('m', 'voxel_remesh', voxel_size=.04, grow=.06)], max_distance=.1, neighbours=24)
C['transfer_group'] = carry([node('m', 'voxel_remesh', voxel_size=.04), node('g', 'group_box', element='point', center=[.5, 0, 0], size=[.6, 2, 2])], group='g')
C['transfer_large'] = carry([node('m', 'voxel_remesh', voxel_size=.0165)])
C['conform_other_topology'] = job([node('b', 'sphere', radius=.5, rows=24, cols=32), node('q', 'sphere', radius=.45, center=[0, 0, 0], rows=20, cols=26, scale=[1.3, 1.1, 1]), node('goal', 'voxel_remesh', voxel_size=.03),
    node('r', 'ray', method='minimum'), node('s', 'shape_save', name='person'), node('x', 'shape_apply', weights={'person': .5})],
    [link('q', 'goal'), link('b', 'r'), link('goal', 'r', 1), link('b', 's'), link('r', 's', 1), link('s', 'x')], 'x')
def look(kind, before=(), **k):
    n, l = saved(before)
    last = before[-1]['id'] if before else 'b'
    n = [x for x in n if x['id'] not in ('sa', 'sb', 'chin')]
    return job(n + [node('x', 'shape_compare', mode=kind, **k)], [e for e in l if e['src'] not in ('sa', 'sb', 'chin') and e['dst'] not in ('sa', 'sb', 'chin')] + [link(last, 'x'), link('wide', 'x', 1)], 'x')
C['look_amount'] = look('amount')
C['look_in_out'] = look('in_out', NORMALS)
C['look_range'] = look('amount', range=.02)
C['look_back'] = job([node('b', 'sphere', radius=.5, rows=24, cols=32), WIDE, node('x', 'shape_compare', mode='in_out')], [link('b', 'wide'), link('wide', 'x'), link('b', 'x', 1)], 'x')
C['look_color'] = job([node('b', 'sphere'), node('c', 'attribnoise', attribute='Cd'), node('x', 'shape_compare', mode='color')], [link('b', 'c'), link('b', 'x'), link('c', 'x', 1)], 'x')
C['look_nothing'] = job([node('b', 'sphere'), node('c', 'normal'), node('x', 'shape_compare')], [link('b', 'c'), link('b', 'x'), link('c', 'x', 1)], 'x')
C['look_no_color_REFUSE'] = look('color')
C['turned_over'] = job([node('b', 'sphere', radius=.5), node('w', 'xform', scale=[.1, 1, 1]), node('s', 'shape_save', name='thin'), node('x', 'shape_apply', weights={'thin': 2})], [link('b', 'w'), link('b', 's'), link('w', 's', 1), link('s', 'x')], 'x')
C['same_REFUSE'] = job([node('b', 'sphere'), node('c', 'normal'), node('x', 'shape_save', name='a')], [link('b', 'c'), link('b', 'x'), link('c', 'x', 1)], 'x')
C['points_REFUSE'] = job([node('b', 'sphere'), node('c', 'voxel_remesh'), node('x', 'shape_save', name='a')], [link('b', 'c'), link('b', 'x'), link('c', 'x', 1)], 'x')
C['missing_REFUSE'] = use({'nose': 1})

def run(name, request):
    began = time.time()
    hou.hipFile.clear(suppress_save_prompt=True)
    graph, _ = validate_sop_request(json.loads(json.dumps(request)))
    root = hou.node('/obj').createNode('geo', 'job_geometry', run_init_scripts=False)
    nodes = {}
    second = dict((l['dst'], 1) for l in graph['connections'] if l['input'] == 1)
    for item in graph['nodes']:
        n = nodes[item['id']] = root.createNode(houdini_type(item['type'], item['params']), item['id'], run_init_scripts=False)
        if item['type'] in KINDS: add_sliders(hou, n, item)
        apply_settings(n, item)
        if item['type'] in SCULPT + KINDS: build_sim(n, item, item['id'] in second)
    for l in graph['connections']: nodes[l['dst']].setInput(l['input'], nodes[l['src']])
    for i in graph['nodes']:
        if i['type'] in SCULPT: checked_sculpt(hou, i, nodes[i['id']])
    said = {'shapes': [checked_shape(hou, i, nodes[i['id']]) for i in graph['nodes'] if i['type'] in KINDS]}
    o = nodes[graph['output']]; o.setDisplayFlag(True); o.setRenderFlag(True)
    said['attributes'] = sorted(a.name() for a in o.geometry().pointAttribs())
    g = o.geometry()
    if g.findVertexAttrib('N') is not None:
        # the turned corner normals against the ones Houdini makes from the final shape (cusp 180: smooth)
        v = hou.sopNodeTypeCategory().nodeVerb('normal'); v.setParms({'type': 1, 'cuspangle': 180}); fresh = hou.Geometry(); v.execute(fresh, [g])
        a, b = [x.vertexFloatAttribValues('N') for x in (g, fresh)]
        dots = [sum(a[i + k] * b[i + k] for k in range(3)) for i in range(0, len(a), 3)]
        said['normals'] = {'worst_dot': min(dots), 'mean_dot': sum(dots) / len(dots), 'length': [f(sum(a[i + k] ** 2 for k in range(3)) ** .5 for i in range(0, len(a), 3)) for f in (min, max)]}
    said['seconds'] = round(time.time() - began, 2)
    before = o.geometry().pointFloatAttribValues('P')
    hip = os.path.join(out, name + '.hip').replace('\\', '/')
    hou.hipFile.save(hip); hou.hipFile.load(hip, suppress_save_prompt=True, ignore_load_warnings=True)
    observe(hou.node('/obj/job_geometry'), graph)
    after = hou.node('/obj/job_geometry/' + graph['output']).geometry().pointFloatAttribValues('P')
    said['reload_difference'] = max(abs(a - b) for a, b in zip(before, after))
    return said

if not os.path.isdir(out): os.makedirs(out)
result = {}
for name in sys.argv[3:] or sorted(C):
    try: result[name] = run(name, C[name])
    except: result[name] = {'error': ' / '.join(traceback.format_exc().splitlines()[-4:])[-1500:]}
    with io.open(os.path.join(out, 'result.json'), 'wb') as f: f.write(json.dumps(result, indent=1, sort_keys=True))
    print(name + ' ' + json.dumps(result[name], sort_keys=True)[:600])
    sys.stdout.flush()
