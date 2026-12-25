"""usage: hython check.py <production folder> <out folder>   quad_reduce on several shapes, without the MCP around it."""
import json, os, sys, time, traceback
sys.path.insert(0, sys.argv[1])
import hou
import quad_reduce, sim_build, cloth_report
from sculpt_build import _faces, _positions
OUT = sys.argv[2]
rows = []
trail = []
plain_passes = quad_reduce.passes
def passes(p, start, found):
    ok = plain_passes(p, start, found)
    trail.append([found['faces'], found['after']['triangles'], found['after']['others'], round(found['deviation']['max_percent'], 3), found['flipped_faces'], round(found['border_mismatch'], 4), round((found['uv_shift'] or {'p95': 0})['p95'], 5), ok])
    return ok
quad_reduce.passes = passes
def save():
    with open(os.path.join(OUT, 'check.json'), 'w') as f: json.dump(rows, f, indent=1)
root = hou.node('/obj').createNode('geo', 'p', run_init_scripts=False)
def make(kind, name, parms, *ins):
    n = root.createNode(kind, name, run_init_scripts=False)
    for i, s in enumerate(ins): n.setInput(i, s)
    for k, v in parms.items():
        (n.parmTuple(k) if isinstance(v, (list, tuple)) else n.parm(k)).set(v)
    return n
W = '''v@w = set(smooth(-.5, .5, @P.x), smooth(-.5, .5, @P.y), 0); f@one = 1; v@morph_a = set(0, .1 * smooth(0, .5, @P.y), 0);'''
def dress(name, src, tris):
    s = make('uvautoseam', name + '_seam', {'seamsgroupname': 'uv_seams', 'mergethreshold': .3}, src)
    f = make('uvflatten::3.0', name + '_flat', {'seamgroup': 'uv_seams'}, s)
    last = make('uvlayout::3.0', name + '_lay', {}, f)
    last = make('attribwrangle', name + '_w', {'snippet': W}, last)
    last = make('attribwrangle', name + '_mat', {'class': 'primitive', 'snippet': 's@shop_materialpath = @P.x > .02 ? "/mat/a" : "/mat/b"; if (@P.y > 0) i@group_top = 1;'}, last)
    last = make('normal', name + '_n', {'type': 1, 'cuspangle': 40}, last)
    return make('divide', name + '_tri', {}, last) if tris else last
box = make('box', 'box1', {})
sub = make('subdivide', 'sub1', {'iterations': 4}, box)
hard = make('polybevel::2.0', 'bev1', {'offset': .08, 'divisions': 2}, box)
hsub = make('subdivide', 'hsub1', {'iterations': 2, 'algorithm': 'osdbilinear'} if False else {'iterations': 2}, hard)
flat = make('subdivide', 'flat1', {'iterations': 4, 'overridecrease': 1, 'creaseweight': 10}, box)
tor = make('torus', 'tor1', {'rows': 32, 'cols': 64, 'rad': (1, .35)})
ext = make('polyextrude::2.0', 'ext1', {'group': '0', 'dist': .8, 'inset': .15, 'outputback': 0}, box)
ext2 = make('polyextrude::2.0', 'ext2', {'group': '3', 'dist': 1.2, 'inset': .2, 'outputback': 0}, ext)
limb = make('subdivide', 'limb1', {'iterations': 4}, ext2)
big = make('subdivide', 'big1', {'iterations': 5}, ext2)
sph = make('sphere', 'sph1', {'type': 'polymesh', 'rows': 30, 'cols': 40})
vdb = make('vdbfrompolygons', 'vdb1', {'voxelsize': .06}, ext2)
org = make('convertvdb', 'org1', {'conversion': 'poly'}, vdb)
def carried(old, new):
    out = {}
    for name in ('w', 'morph_a', 'one'):
        if new.findPointAttrib(name) is None: out[name] = None; continue
        d = []
        for q in new.points()[::max(1, len(new.points()) // 600)]:
            pr, u, v, far = old.nearestPrim(q.position())
            a, b = pr.attribValueAtInterior(name, u, v), q.attribValue(name)
            a, b = [x if isinstance(x, tuple) else (x,) for x in (a, b)]
            d.append(max(abs(x - y) for x, y in zip(a, b)))
        d.sort(); out[name] = [round(d[-1], 5), round(d[int(.95 * len(d))], 5)]
    a = new.findVertexAttrib('N')
    if a:
        bad = []
        for pr in list(new.prims())[::max(1, len(new.prims()) // 400)]:
            pn = pr.normal()
            for v in pr.vertices(): bad.append(hou.Vector3(v.attribValue(a)).dot(pn))
        out['N_dot_face_min'] = round(min(bad), 3); out['N_dot_face_mean'] = round(sum(bad) / len(bad), 4)
    return out
count = [0]
def run(name, src, params, change=None):
    count[0] += 1
    p = dict((k, v[3]) for k, v in quad_reduce.PARAMS['quad_reduce'].items()); p.update(params)
    item = {'id': 'r%d' % count[0], 'type': 'quad_reduce', 'params': p}
    row = {'shape': name, 'params': params, 'change': change}
    n = None
    try:
        n = root.createNode('subnet', item['id'], run_init_scripts=False)
        for c in n.children(): c.destroy()
        sim_build.build_sim(n, item, False)
        n.setInput(0, src)
        for k, v in (change or {}).items(): n.node('reduce').parm(k).set(v)
        del trail[:]
        t0 = time.time()
        row['info'] = quad_reduce.check_reduce_cook(hou, item, n)
        row['seconds'] = round(time.time() - t0, 2)
        row['trail'] = list(trail)
        row['finalcount'] = n.node('reduce').evalParm('finalcount')
        row['warned'] = dict((c.name(), [w[:300] for w in c.warnings()]) for c in n.children() if c.warnings())
        if not change: sim_build.observe_sim(n, item, False)
        row['input_N'] = carried(src.geometry(), src.geometry()).get('N_dot_face_min')
        row['carried'] = carried(src.geometry(), n.geometry())
        g = n.geometry()
        row['edge_groups'] = [e.name() for e in g.edgeGroups()]
    except:
        row['failed'] = traceback.format_exc()[-900:]
    if n is not None:
        try: n.destroy()
        except: pass
    rows.append(row); save()
shapes = [('box_smooth', sub), ('box_bevel', hsub), ('box_flat', flat), ('torus', tor), ('limb', limb), ('uvsphere', sph), ('voxel', org), ('big', big)]
for name, src in shapes:
    for tris in (0, 1):
        try:
            d = dress(name + ('_t' if tris else ''), src, tris); d.cook(force=True)
        except:
            rows.append({'shape': name, 'failed': traceback.format_exc()[-600:]}); save(); continue
        run(name + ('_t' if tris else ''), d, {})
        if tris: continue
        for dev in (.1, .3, .5, 1.): run(name, d, {'max_deviation': dev})
        whole = len(d.geometry().prims())
        for share in (.9, .75, .6, .5, .4, .25, .1): run(name, d, {'goal': 'count', 'count': int(whole * share)})
        for ch in ({'softfeatureedgeweight': 1.}, {'softfeatureedgeweight': 50.}, {'softfeatureedges': ''}):
            run(name, d, {'goal': 'count', 'count': whole // 4}, ch)
print('done', len(rows))
