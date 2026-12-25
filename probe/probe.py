"""Temporary check of model reviews in Houdini 17.5 through the real MCP server (stdio). python probe.py <production> <out> [first last]"""
import json, os, subprocess, sys, time
prod, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
lo, hi = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1, 5)
os.makedirs(out, exist_ok=True)
keep = os.path.join(out, 'STATE.json')
S = json.load(open(keep)) if os.path.exists(keep) else {}
p = subprocess.Popen([sys.executable, os.path.join(prod, 'production_adapter.py')], cwd=prod, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=open(os.path.join(out, 'stderr.txt'), 'ab'), encoding='utf-8')
n = 0
def rpc(method, params, note=False):
    global n
    n += 1
    m = {'jsonrpc': '2.0', 'method': method, 'params': params}
    if not note: m['id'] = n
    p.stdin.write(json.dumps(m) + '\n'); p.stdin.flush()
    while not note:
        r = json.loads(p.stdout.readline())
        if r.get('id') == n: return r
rpc('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'probe', 'version': '1'}})
rpc('notifications/initialized', {}, True)
def call(name, args, label):
    t = time.time(); r = rpc('tools/call', {'name': name, 'arguments': args})
    json.dump(r, open(os.path.join(out, label + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    text = r['error']['message'] + ' ' + json.dumps(r['error'].get('data')) if 'error' in r else r['result']['content'][0]['text']
    print('==', label, round(time.time() - t, 1), 's', 'ERROR' if 'error' in r or r['result'].get('isError') else 'ok')
    try: v = json.loads(text)
    except ValueError: v = None
    if v is None or 'error' in r: print(text[:1800])
    elif 'part_labels' in v: print(json.dumps(v['part_labels']))
    return v if isinstance(v, dict) else {}
link = lambda a, b, i=0: {'src': a, 'dst': b, 'input': i}
BASE = [{'id': 'ball', 'type': 'sphere', 'params': {'radius': .5, 'rows': 20, 'cols': 30}},
        {'id': 'cube', 'type': 'box', 'params': {'size': [.6, .6, .6], 'center': [1.5, 0, 0]}},
        {'id': 'fine', 'type': 'subdivide', 'params': {'iterations': 3, 'algorithm': 'osdbilinear'}}, {'id': 'both', 'type': 'merge', 'params': {}}]
BL = [link('cube', 'fine'), link('ball', 'both'), link('fine', 'both', 1)]
def graph(nodes, links, last, delivery='hip_bgeo_obj'):
    return {'nodes': BASE + nodes, 'connections': BL + links, 'output': last, 'delivery': delivery}
def sha(v, end):
    f = v.get('files', {})
    for k in f:
        if k.endswith(end): return f[k]['sha256'] if isinstance(f[k], dict) else f[k]
def job(label, g):
    e = call('sop_graph_estimate', g, label + '_estimate')
    return call('sop_graph_job', g, label)
def labels(**k): return dict({'review': S['review'], 'sha256': S['parts']}, **k)
def node(i, t, **k): return {'id': i, 'type': t, 'params': k}
if lo <= 1 <= hi:
    v = job('1_base', graph([], [], 'both'))
    S['base'] = {'job': v['job_id'], 'sha256': sha(v, '.obj')}
    r = call('review_open', {'model': S['base'], 'title': 'probe'}, '1_open')
    S['review'] = r['review']
    r = call('review_edit', {'review': S['review'], 'ops': [
        {'op': 'part_add', 'key': 'top', 'name': 'top', 'where': {'box': {'center': [0, .5, 0], 'size': [2, .8, 2]}}},
        {'op': 'part_add', 'key': 'cube', 'name': 'cube', 'where': {'piece_at': [1.5, .3, 0]}},
        {'op': 'note_add', 'text': 'top', 'at': [0, .5, 0]}, {'op': 'note_add', 'text': 'side', 'at': [1.8, 0, 0]}]}, '1_edit')
    S['parts'] = r['parts']['sha256']; print(json.dumps(r['parts']))
if lo <= 2 <= hi:  # same faces, points moved far: by number; the group is used by a later node
    g = graph([node('move', 'twist', operation='twist', strength=40), node('up', 'xform', translate=[0, 3, 0]), node('names', 'part_names', **labels(rest='body')),
               node('pick', 'part_group', **labels(part='top')), node('only', 'blast', group='pick', keep_selected=1)],
              [link('both', 'move'), link('move', 'up'), link('up', 'names'), link('names', 'pick'), link('pick', 'only')], 'only')
    job('2_number', g)
if lo <= 3 <= hi:  # another mesh: by surface; GLB for the review
    g = graph([node('more', 'subdivide', iterations=1, algorithm='osdbilinear'), node('names', 'part_names', **labels(rest='body')), node('pick', 'part_group', **labels(part='cube', group_name='my_cube'))],
              [link('both', 'more'), link('more', 'names'), link('names', 'pick')], 'pick', 'hip_bgeo_glb')
    v = job('3_surface', g); S['fine'] = {'job': v['job_id'], 'sha256': sha(v, '.glb')}
    r = call('review_carry', {'review': S['review'], 'model': S['fine']}, '3_carry'); print(json.dumps(r.get('carried'))); S['parts2'] = r['parts']['sha256']
if lo <= 4 <= hi:  # parts file made from a GLB, back on the first mesh
    g = graph([node('names', 'part_names', **labels(sha256=S['parts2'])), node('pick', 'part_group', **labels(part='top', sha256=S['parts2']))],
              [link('both', 'names'), link('names', 'pick')], 'pick')
    job('4_from_glb', g)
if lo <= 5 <= hi:  # refused: the part is not there
    g = graph([node('more', 'subdivide', iterations=1, algorithm='osdbilinear'), node('far', 'xform', translate=[20, 0, 0]), node('pick', 'part_group', **labels(part='top'))],
              [link('both', 'more'), link('more', 'far'), link('far', 'pick')], 'pick')
    job('5_far', g)
json.dump(S, open(keep, 'w'))
p.stdin.close(); p.wait(30)
