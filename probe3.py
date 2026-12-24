# hython probe3.py <geometry.bgeo.sc of the job worn> <new out.json>: which settings of uvautoseam/uvflatten unfold it without overlap.
import json, sys, time
import numpy as np
import hou
src, out = sys.argv[1:3]
R = {'parms': {}, 'cases': []}
def save():
    with open(out, 'w') as f: f.write(json.dumps(R, indent=1, sort_keys=True))
geo = hou.node('/obj').createNode('geo', 'g', run_init_scripts=False)
f = geo.createNode('file'); f.parm('file').set(src)
d = geo.createNode('attribdelete'); d.setInput(0, f)
for p in ('vtxdel', 'ptdel'): d.parm(p).set('uv')
R['points'], R['faces'] = len(d.geometry().points()), len(d.geometry().prims())
def overlap(node, n=512):
    g = node.geometry(); a = g.findVertexAttrib('uv'); count = np.zeros((n, n), np.int32); area = 0.; flips = 0; zero = 0
    c = (np.arange(n) + .5) / n
    lo, hi = np.array([9., 9.]), np.array([-9., -9.])
    for prim in g.prims():
        q = np.array([v.attribValue(a)[:2] for v in prim.vertices()])
        lo, hi = np.minimum(lo, q.min(0)), np.maximum(hi, q.max(0))
        for k in range(1, len(q) - 1):
            A, B, C = q[0], q[k], q[k + 1]
            s = (B[0]-A[0])*(C[1]-A[1]) - (B[1]-A[1])*(C[0]-A[0]); area += abs(s) / 2
            flips += s < 0; zero += abs(s) < 1e-12
            if abs(s) < 1e-12: continue
            x0, x1 = [int(np.clip(np.floor(v * n), 0, n)) for v in (min(A[0],B[0],C[0]), max(A[0],B[0],C[0]) + 1./n)]
            y0, y1 = [int(np.clip(np.floor(v * n), 0, n)) for v in (min(A[1],B[1],C[1]), max(A[1],B[1],C[1]) + 1./n)]
            X, Y = np.meshgrid(c[x0:x1], c[y0:y1])
            e = [((Q[0]-P[0])*(Y-P[1]) - (Q[1]-P[1])*(X-P[0])) / s for P, Q in ((A,B),(B,C),(C,A))]
            count[y0:y1, x0:x1] += (e[0] > 0) & (e[1] > 0) & (e[2] > 0)
    return {'uv_area': round(float(area), 4), 'covered': round(float((count > 0).mean()), 4), 'twice': round(float((count > 1).sum()) / max(1, (count > 0).sum()), 4),
            'flipped': int(flips), 'zero': int(zero), 'box': [round(float(v), 3) for v in list(lo) + list(hi)]}
def info(node):
    r = {}
    for t in node.parmTuples():
        p = t.parmTemplate()
        try: r[t.name()] = [repr(p.type()), [repr(v) for v in t.eval()], list(p.menuItems()) if hasattr(p, 'menuItems') else None]
        except: r[t.name()] = 'unreadable'
    return r
def case(name, seam={}, flat={}, lay={}):
    row = {'name': name}; t = time.time()
    try:
        s = geo.createNode('uvautoseam'); s.setInput(0, d)
        given = dict({'basesplit': 'curvature', 'mergethreshold': .5, 'seamsgroupname': 'uv_seams', 'useoutputislandattr': 0}, **seam)
        for k, v in given.items(): s.parm(k).set(v)
        u = geo.createNode('uvflatten::3.0'); u.setInput(0, s)
        for k, v in dict({'uvattrib': 'uv', 'method': 'scp', 'seamgroup': 'uv_seams'}, **flat).items(): u.parm(k).set(v)
        l = geo.createNode('uvlayout::3.0'); l.setInput(0, u)
        for k, v in dict({'uvattrib': 'uv', 'padding': 4, 'rotstep': 'PI2'}, **lay).items(): l.parm(k).set(v)
        if not R['parms']: R['parms'] = {'uvautoseam': info(s), 'uvflatten': info(u), 'uvlayout': info(l)}
        l.cook(force=True)
        g = s.geometry().findEdgeGroup('uv_seams'); row['seams'] = len(g.edges()) if g else None
        row['flat'], row['packed'] = overlap(u), overlap(l)
        row['notes'] = [str(m) for n in (s, u, l) for m in n.warnings() + n.errors()]
    except: row['error'] = str(sys.exc_info()[1])
    row['seconds'] = round(time.time() - t, 2); R['cases'].append(row); save()
save()
case('now')
for v in (0., .1, .2, .3, .4, .7, 1.): case('merge %s' % v, {'mergethreshold': v})
for v in (0., .2, .5): case('abf %s' % v, {'mergethreshold': v}, {'method': 'abf'})
for token in (R['parms'].get('uvautoseam', {}).get('basesplit') or [0, 0, None])[2] or []:
    for v in (0., .25, .5): case('%s %s' % (token, v), {'basesplit': token, 'mergethreshold': v})
print(json.dumps(R['cases'], indent=1))
