# python driver.py <production folder> <work folder>: big skinned GLB, take a part, ONE Houdini start, put it back, compare.  ESTIMATE_ONLY=1: no start.
import hashlib, json, math, os, struct, sys, time
code, work = sys.argv[1:3]
sys.path.insert(0, code)
os.makedirs(work, exist_ok=True)
os.environ['BOUNDED_MCP_IMPORT_DIR'] = work
import glb_io, compare_skinned as cs
from glb_io import FLOAT
from production_adapter import ProductionServer
from job_runner import run_job
n, nb = 550, 300
P = [(i / n, 1 + .1 * math.sin(9 * i / n) * math.cos(7 * j / n), j / n) for i in range(n + 1) for j in range(n + 1)]
F = [f for i in range(n) for j in range(n) for a in (i * (n + 1) + j,) for f in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1))]
b = glb_io._Builder()
pos = b.add(FLOAT, 'VEC3', [c for p in P for c in p], 34962, True)
nor = b.add(FLOAT, 'VEC3', [c for p in P for c in (0., 1., 0.)], 34962)
uv = b.add(FLOAT, 'VEC2', [c for p in P for c in (p[0], p[2])], 34962)
jo = b.add(5123, 'VEC4', [c for p in P for c in (min(nb - 1, int(p[0] * nb)), min(nb - 1, int(p[0] * nb) + 1), 0, 0)], 34962)
we = b.add(FLOAT, 'VEC4', [c for p in P for c in (.75, .25, 0., 0.)], 34962)
mo = b.add(FLOAT, 'VEC3', [c for p in P for c in (0., .01, 0.)], None, True)
ix = b.add(5125, 'SCALAR', [v for f in F for v in f], 34963)
ib = b.add(FLOAT, 'MAT4', [c for k in range(nb) for c in (1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, -k / nb, -1., 0, 1.)])
nodes = [{'name': 'b0', 'translation': [0, 1, 0], 'children': list(range(1, nb))}] + [{'name': 'b%d' % k, 'translation': [k / nb, 0, 0]} for k in range(1, nb)] + [{'name': 'm', 'mesh': 0, 'skin': 0}]
d = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0, nb]}], 'nodes': nodes, 'skins': [{'joints': list(range(nb)), 'inverseBindMatrices': ib}],
     'meshes': [{'name': 'body', 'extras': {'targetNames': ['smile']}, 'primitives': [{'attributes': {'POSITION': pos, 'NORMAL': nor, 'TEXCOORD_0': uv, 'JOINTS_0': jo, 'WEIGHTS_0': we}, 'indices': ix, 'targets': [{'POSITION': mo}]}]}],
     'accessors': b.accessors, 'bufferViews': b.views, 'buffers': [{'byteLength': len(b.blob)}]}
t = json.dumps(d).encode(); t += b' ' * (-len(t) % 4); blob = bytes(b.blob) + b'\0' * (-len(b.blob) % 4)
data = struct.pack('<III', 0x46546C67, 2, 28 + len(t) + len(blob)) + struct.pack('<II', len(t), 0x4E4F534A) + t + struct.pack('<II', len(blob), 0x004E4942) + blob
open(os.path.join(work, 'big.glb'), 'wb').write(data)
model = {'file': 'big.glb', 'sha256': hashlib.sha256(data).hexdigest()}
server = ProductionServer(run_job)
count = [1]
def call(name, args):
    count[0] += 1
    s = time.time()
    r = server.handle({'jsonrpc': '2.0', 'id': count[0], 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
    if 'result' not in r or r['result'].get('isError'):
        print('FAILED', name, json.dumps(r)[:4000]); sys.exit(1)
    print(name, 'ok %.1f s' % (time.time() - s))
    return json.loads(r['result']['content'][0]['text'])
server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}})
server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
top = P[(n // 2) * (n + 1) + n // 2]
taken = call('mesh_deform', {'model': model, 'take': {'sphere': {'center': list(top), 'radius': .06}}})
part = {'job': taken['job'], 'sha256': taken['sha256']}
print('part', taken['part_points'], 'points', taken['part_faces'], 'faces')
graph = {'delivery': 'hip_bgeo_obj', 'nodes': [{'id': 'part', 'type': 'job_output', 'params': dict(part, format='obj', max_points=taken['part_points'])},
         {'id': 'shape', 'type': 'sculpt', 'params': {'strokes': [{'brush': 'raise', 'path': [list(top)], 'radius': .03, 'strength': .01}]}}],
         'connections': [{'src': 'part', 'dst': 'shape', 'input': 0}], 'output': 'shape'}
print(json.dumps(call('sop_graph_estimate', graph))[:600])
if os.environ.get('ESTIMATE_ONLY'): sys.exit(0)
job = call('sop_graph_job', graph)      # the one Houdini start
folder = os.path.join(code, 'runs', job['job_id'], 'artifacts')
result = {'job': job['job_id'], 'sha256': hashlib.sha256(open(os.path.join(folder, 'geometry.obj'), 'rb').read()).hexdigest()}
print('houdini', json.dumps(job.get('sculpts'))[:800])
back = call('mesh_deform', {'model': model, 'edits': [{'do': 'put_back', 'part': part, 'result': result}]})
print(json.dumps(dict((k, v) for k, v in back.items() if k != 'edits'), indent=1)[:2500])
one, two = cs.read_skinned(data, triangles=True), cs.read_skinned(open(os.path.join(code, 'runs', back['job'], 'artifacts', 'export', back['file']), 'rb').read(), triangles=True)
a, c = one['meshes']['body'], two['meshes']['body']
moved = [v for v in range(len(P)) if a['P'][3 * v:3 * v + 3] != c['P'][3 * v:3 * v + 3]]
far = max(math.dist(P[v], top) for v in moved)
high = max(math.dist(a['P'][3 * v:3 * v + 3], c['P'][3 * v:3 * v + 3]) for v in moved)
normals = sum(a['N'][3 * v:3 * v + 3] != c['N'][3 * v:3 * v + 3] for v in range(len(P)))
same = [k for k in ('UV', 'influences', 'targets', 'triangles') if a[k] == c[k]] + [k for k in ('joints',) if one[k] == two[k]]
print('moved', len(moved), 'farthest from the stroke %.4f' % far, 'highest %.4f' % high, 'normals changed', normals, 'same', same)
print('PASS' if len(same) == 5 and far <= .0305 and .005 < high < .012 and back['turned_faces'] == 0 else 'CHECK')
