"""usage: hython check.py <production folder> <out folder>   quad_reduce on several shapes, without the MCP around it."""
import json, math, os, sys, time, traceback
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
        for k, v in (change or {}).items(): (n.node(k.split('/')[0]).parm(k.split('/')[1]) if '/' in k else n.node('reduce').parm(k)).set(v)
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
        if g.findPointGroup('top'): row['top_faces'] = sum(1 for q in g.prims() if q.boundingBox().center()[1] < -.5)
        row['edge_groups'] = [e.name() for e in g.edgeGroups()]
    except:
        row['failed'] = traceback.format_exc()[-900:]
    if n is not None:
        try: n.destroy()
        except: pass
    rows.append(row); save()
shapes = [('box_smooth', sub), ('box_bevel', hsub), ('box_flat', flat), ('torus', tor), ('limb', limb), ('uvsphere', sph), ('voxel', org), ('big', big)]

def bones(src, ys=(-.5, .2)):
    """The limb with boneCapture of two bones, as a rig has it."""
    net = hou.node('/obj').createNode('subnet', 'bones', run_init_scripts=False)
    for c in net.children(): c.destroy()
    ids = []
    for k, y in enumerate(ys):
        b = net.createNode('bone', 'b%d' % k); b.parm('length').set(.7)
        m = hou.hmath.buildRotate(90, 0, 0) * hou.hmath.buildTranslate(0, y, 0); b.setWorldTransform(m); ids.append(b)
    c = root.createNode('captureproximity', 'cap'); c.setInput(0, src)
    row = {'capture_parms': [q.name() for q in c.parms()][:40]}
    for nm, v in (('rootpath', ''), ('extraregions', ' '.join(b.path() + '/cregion' for b in ids)), ('maxinfluences', len(ys)), ('usecaptpose', 1)):
        if c.parm(nm): c.parm(nm).set(v)
    c.cook(force=True)
    row.update(capture_errors=list(c.errors()), capture_warnings=list(c.warnings())); rows.append(row)
    return c
def weights(node):
    u = root.createNode('captureattribunpack'); u.setInput(0, node); g = u.geometry()
    out = []
    for q in g.points():
        d = dict((i, w) for i, w in zip(q.intListAttribValue('boneCapture_index'), q.floatListAttribValue('boneCapture_data')) if i >= 0)
        out.append((tuple(q.position()), d))
    u.destroy(); return out
def split(src, name):
    """Like a GLB: triangles, one point per corner value, point N and uv."""
    t = make('divide', name + '_d', {}, src)
    a = make('attribpromote', name + '_u', {'inname': 'uv', 'inclass': 3, 'outclass': 2}, t) if False else None
    w = make('attribwrangle', name + '_s', {'class': 'vertex', 'snippet': 'v@puv = v@uv; v@pn = v@N;'}, t)
    f = make('splitpoints', name + '_f', {}, w) if hou.nodeType(hou.sopNodeTypeCategory(), 'splitpoints') else make('facet', name + '_f', {'unique': 1}, w)
    return f
def glb(src, name):
    f = split(src, name)
    if f.type().name() == 'splitpoints':
        f.parm('attribname').set('puv pn') if f.parm('attribname') else None
        if f.parm('useattrib'): f.parm('useattrib').set(1)
    g = make('attribwrangle', name + '_p', {'snippet': 'int v = pointvertex(0, @ptnum); vector a = vertex(0, "puv", v), b = vertex(0, "pn", v); v@uv = a; v@N = b;'}, f)
    return make('attribdelete', name + '_x', {'vtxdel': '*', 'ptdel': 'puv pn'}, g)
def final():
    d = dress('fin', limb, 0)
    top = make('groupcreate', 'top', {'groupname': 'top', 'grouptype': 1, 'groupbase': 0, 'groupbounding': 1, 'size': (4, 1.4, 4), 't': (0, -1.2, 0)}, d)
    rows.append({'top_faces_before': sum(1 for q in top.geometry().prims() if q.boundingBox().center()[1] < -.5)})
    for extra in ({}, {'detail_weight': 1}, {'detail_weight': 5}, {'goal': 'count', 'count': 600}): run('limb_detail', top, dict(extra, detail_group='top'))
    c = bones(d, [-1.2, -.7, -.2, .3, .8, 1.3])
    u = make('captureattribunpack', 'fu', {}, c)
    w = make('attribwrangle', 'fw', {'snippet': '''int names[]; float values[], total = 0;
for (int i = 0; i < 6; i++) { float far = abs(@P.y - (-1.2 + .5 * i)) + .3 * abs(@P.x - .1 * i); float x = exp(-far * far); push(names, i); push(values, x); total += x; }
for (int i = 0; i < 6; i++) values[i] /= total;
int turn = @ptnum % 6, a[]; float b[];
for (int i = 0; i < 6; i++) { push(a, names[(i + turn) % 6]); push(b, values[(i + turn) % 6]); }
i[]@boneCapture_index = a; f[]@boneCapture_data = b;'''}, u)
    k = make('captureattribpack', 'fk', {}, w)
    old = weights(k); rows.append({'six_bones_before': max(len(x[1]) for x in old), 'names': sorted(set(i for x in old for i in x[1]))})
    for params in ({}, {'max_deviation': 1.}, {'goal': 'count', 'count': 200}):
        run('six_bones', k, params)
        p = dict((q, v[3]) for q, v in quad_reduce.PARAMS['quad_reduce'].items()); p.update(params); item = {'id': 'rs', 'type': 'quad_reduce', 'params': p}
        sn = root.createNode('subnet', 'rs', run_init_scripts=False); [x.destroy() for x in sn.children()]
        sim_build.build_sim(sn, item, False); sn.setInput(0, k); info = quad_reduce.check_reduce_cook(hou, item, sn)
        worst, sums, most = [], [], 0
        for pos, got in weights(sn):
            v = [math.exp(-(abs(pos[1] - (-1.2 + .5 * i)) + .3 * abs(pos[0] - .1 * i)) ** 2) for i in range(6)]
            worst.append(max(abs(got.get(i, 0) - v[i] / sum(v)) for i in range(6))); sums.append(sum(got.values())); most = max(most, len(got))
        worst.sort(); rows.append({'six_bones': params, 'faces': info['faces'], 'error_max': worst[-1], 'error_p95': worst[int(.95 * len(worst))], 'sum_min': min(sums), 'sum_max': max(sums), 'most_influences': most}); save(); sn.destroy()
if os.environ.get('ONLY') == 'final':
    shapes = []
    try: final()
    except: rows.append({'shape': 'final', 'failed': traceback.format_exc()[-1500:]})
if os.environ.get('ONLY'): shapes = [q for q in shapes if q[0] in os.environ['ONLY'].split()]
for name, src in shapes:
    for tris in (0, 1):
        try:
            d = dress(name + ('_t' if tris else ''), src, tris); d.cook(force=True)
        except:
            rows.append({'shape': name, 'failed': traceback.format_exc()[-600:]}); save(); continue
        run(name + ('_t' if tris else ''), d, {})
        if tris: continue
        run(name, d, {'goal': 'count', 'count': len(d.geometry().prims()) // 4})
        if name in ('limb', 'box_flat', 'torus', 'voxel'):
            try:
                g = glb(d, name + '_g'); g.cook(force=True)
                rows.append({'input': name + '_g', 'points_with_split': len(g.geometry().points()), 'points_welded': len(d.geometry().points()), 'prims': len(g.geometry().prims())})
                run(name + '_g', g, {}); run(name + '_g', g, {'weld': 0})
            except:
                rows.append({'shape': name + '_g', 'failed': traceback.format_exc()[-600:]}); save()
        if name == 'limb':
            top = make('groupcreate', 'top', {'groupname': 'top', 'grouptype': 1, 'groupbase': 0, 'groupbounding': 1, 'size': (4, 1.4, 4), 't': (0, -1.2, 0)}, d)
            for w in (.1, 1, 2, 3, 5): run('limb_detail', top, {'detail_group': 'top', 'goal': 'count', 'count': 600, 'detail_weight': w})
            for w in (.01, .1, .3, 2, 5, 20): run('limb_detail', top, {'detail_group': 'top', 'goal': 'count', 'count': 600, 'detail_weight': 1}, {'detail/snippet': 'f@qr_detail = inpointgroup(0, "top", @ptnum) ? %r : 1;' % w})
            run('limb_plain', d, {'goal': 'count', 'count': 600}); run('limb_detail_look', top, {'detail_group': 'top'})
            n = make('attribwrangle', 'cnt', {'class': 'detail', 'snippet': 'f@x = 0;'}, top)
            rows.append({'limb_top_faces_before': sum(1 for q in top.geometry().prims() if q.boundingBox().center()[1] < -.5)})
            try:
                c = bones(d); run('limb_bones', c, {}); run('limb_bones', c, {'max_deviation': 1.}); run('limb_bones', c, {'goal': 'count', 'count': 200})
                p = dict((k, v[3]) for k, v in quad_reduce.PARAMS['quad_reduce'].items()); item = {'id': 'rb', 'type': 'quad_reduce', 'params': p}
                sn = root.createNode('subnet', 'rb', run_init_scripts=False); [x.destroy() for x in sn.children()]
                sim_build.build_sim(sn, item, False); sn.setInput(0, c); info = quad_reduce.check_reduce_cook(hou, item, sn)
                a, b = weights(c), weights(sn)
                worst, sums = [], []
                for pos, d2 in b:
                    q = min(a, key=lambda e: sum((x - y) ** 2 for x, y in zip(e[0], pos)))
                    worst.append(max(abs(d2.get(i, 0) - q[1].get(i, 0)) for i in set(d2) | set(q[1]) or [0])); sums.append(sum(d2.values()))
                worst.sort()
                rows.append({'bones': info['faces'], 'weight_error_max': worst[-1], 'weight_error_p95': worst[int(.95 * len(worst))], 'sum_min': min(sums), 'sum_max': max(sums), 'most_influences': max(len(x[1]) for x in b)})
            except:
                rows.append({'shape': 'limb_bones', 'failed': traceback.format_exc()[-900:]}); save()
print('done', len(rows)); save()
