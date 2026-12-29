"""Check the usage-report features on real Houdini: py -3.12 -B verify_driver.py REPO_PRODUCTION NEW_WORK_FOLDER [dry]"""
import hashlib, json, os, shutil, struct, subprocess, sys, time, traceback
REPO, WORK, DRY = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), len(sys.argv) > 3
sys.path.insert(0, REPO); os.chdir(REPO)
IMPORT = os.path.join(WORK, 'import'); os.makedirs(IMPORT)
os.environ['BOUNDED_MCP_IMPORT_DIR'] = IMPORT
os.environ['BOUNDED_MCP_JOB_BUDGET'] = '20'
import glb_io
from contact_sheet import encode_rgba
from job_runner import run_job
from production_adapter import ProductionServer
from test_expression_morphs import EYE, MOUTH, egg, scene

starts = [0]
def runner(name, args, *rest, **more):
    starts[0] += 1
    return {'job_id': '0' * 32} if DRY else run_job(name, args, *rest, **more)
server = ProductionServer(runner)
server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'v', 'version': '1'}}})
server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
ident = [10]
def call(name, args):
    ident[0] += 1
    reply = server.handle({'jsonrpc': '2.0', 'id': ident[0], 'method': 'tools/call', 'params': {'name': name, 'arguments': args}})
    if 'error' in reply: raise RuntimeError(name + ': ' + json.dumps(reply['error'], ensure_ascii=False)[:1500])
    text = [c['text'] for c in reply['result']['content'] if c['type'] == 'text'][0]
    if reply['result'].get('isError'): raise RuntimeError(name + ': ' + text[:1500])
    return json.loads(text)
def put(name, data):
    with open(os.path.join(IMPORT, name), 'wb') as handle: handle.write(data)
    return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}
results = {}
def step(name, work):
    began, before = time.time(), starts[0]
    try: value = dict(work() or {}, ok=True)
    except Exception as error: value = {'ok': False, 'error': str(error)[:1800], 'trace': traceback.format_exc()[-900:]}
    value.update(seconds=round(time.time() - began, 1), starts=starts[0] - before)
    results[name] = value; print(name, json.dumps(value, ensure_ascii=False), flush=True)
    with open(os.path.join(WORK, 'RESULTS.json'), 'w', encoding='utf-8') as handle: json.dump(dict(results, starts=starts[0]), handle, indent=1, ensure_ascii=False)
def expect(ok, text):
    if not ok and not DRY: raise RuntimeError('CHECK FAILED: ' + text)
def geometry(reply):
    files = reply.get('files') or {}
    one = files.get('geometry.bgeo.sc') if isinstance(files, dict) else [f for f in files if f.get('file') == 'geometry.bgeo.sc'][0]
    return {'job': reply['job_id'], 'sha256': one['sha256'] if isinstance(one, dict) else one}
def artifacts(job): return os.path.join(REPO, 'runs', job, 'artifacts')

BOX = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
FACES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
def box_obj(at, inside_out):
    rows = ['v %g %g %g' % tuple(a + .3 * c for a, c in zip(at, p)) for p in BOX]
    return ('\n'.join(rows + ['f ' + ' '.join(str(v + 1) for v in (f[::-1] if inside_out else f)) for f in FACES]) + '\n').encode()
def box_stl(at):
    tri = [t for f in FACES for t in ((f[0], f[1], f[2]), (f[0], f[2], f[3]))]
    return b'\0' * 80 + struct.pack('<I', 12) + b''.join(struct.pack('<12fH', 0, 0, 0, *[a + .3 * c for v in t for a, c in zip(at, BOX[v])], 0) for t in tri)
kept = {}

def loft():
    r = call('section_loft', {'picture': False, 'parts': [{'name': 'vase', 'sections': [{'at': [0, 0, 0], 'width': .4, 'depth': .4}, {'at': [0, .4, 0], 'width': .8, 'depth': .6}, {'at': [0, 1, 0], 'width': .3, 'depth': .3}]}]})
    obj = [f for f in r['files'] if f['file'].endswith('.obj')][0]
    kept['loft'] = (r['job'], obj['sha256'], obj['points']); return {'points': obj['points']}
def loft_in_houdini():
    job, digest, points = kept['loft']
    r = call('sop_graph_job', {'delivery': 'hip_bgeo', 'nodes': [{'id': 'vase', 'type': 'job_output', 'params': {'job': job, 'sha256': digest, 'format': 'obj', 'max_points': points}}], 'connections': [], 'output': 'vase'})
    if DRY: return
    kept['vase'] = geometry(r); expect(r['points'] == points, 'points %s != %s' % (r['points'], points)); return {'job': r['job_id'], 'points': r['points']}
def parts():
    put('p_good.obj', box_obj((0, 0, 0), False)); put('p_turned.obj', box_obj((1, 0, 0), True)); put('p_other.obj', box_obj((2, 0, 0), False)); put('p_print.stl', box_stl((3, 0, 0)))
    P, T = egg(); ball = b'\0' * 80 + struct.pack('<I', len(T)) + b''.join(struct.pack('<12fH', 0, 0, 0, *[P[v][k] + (3.7 if k == 0 else 0) for v in t for k in range(3)], 0) for t in T)
    put('p_ball.stl', ball); kept['merged'] = 8 * 4 + len(P)
    r = call('parts_check', {'requests': True})
    kept['plan'] = r['jobs']
    return {'problems': [[p['name'], p.get('problems')] for p in r['parts'] if p.get('problems')], 'file_points': [[p['name'], p['points']] for p in r['parts']], 'jobs': len(r['jobs']), 'planned_points': [j['points'] for j in r['jobs']], 'reversed': [j.get('reversed') for j in r['jobs']]}
def parts_in_houdini():
    out = []
    for job in kept['plan'][:2]:
        r = call('sop_graph_job', job['request'])
        if DRY: continue
        kept['boxes'] = geometry(r); out.append({'job': r['job_id'], 'points': r['points'], 'planned': job['points'], 'if_equal_corners_merge': kept['merged']})
    return {'jobs': out}
def look():
    red = put('red.png', encode_rgba(8, 8, [bytes([200, 40, 30, 255]) * 8] * 8))
    src = lambda k: kept.get(k, {'job': '0' * 32, 'sha256': '0' * 64})
    from usage_guide import LOOK_TEMPLATE
    e = json.loads(json.dumps(LOOK_TEMPLATE['export'])); e['formats'] = ['glb', 'fbx']; del e['format']
    e['materials'][0]['base_color_texture'] = red
    e['material_assign'] = [{'part': 'vase', 'material': 'paint'}, {'part': 'boxes', 'material': 'steel'}]
    r = call('assembly_job', {'parts': [{'id': 'vase', 'source': src('vase'), 'max_points': 5000}, {'id': 'boxes', 'source': src('boxes'), 'max_points': 20000, 'translate': [-1.5, 0, -1]}], 'export': e})
    if DRY: return
    kept['look'] = r['job_id']; expect(r['export']['standalone_hip']['opened_alone'], 'standalone'); return {'job': r['job_id'], 'standalone': r['export']['standalone_hip'], 'files': sorted(r['export']['files']), 'render': r['export']['render']}
def skinned():
    head = put('head.glb', glb_io.write_glb(scene(('old',), True)))
    e = {'format': 'glb', 'vertex_colors': True, 'standalone_hip': True, 'render': {'camera': {'position': [0, 1.6, 1.5], 'look_at': [0, 1.6, 0]}, 'light': {'position': [1, 2.5, 2], 'look_at': [0, 1.6, 0]}, 'environment': .5}}
    r = call('assembly_job', {'parts': [{'id': 'head', 'source': head, 'max_points': 20000, 'skin': True, 'morphs': {'prefix': 'morph_'}}], 'rig': {'skeleton': head, 'test_pose': {'bone': 'head', 'rotate': [0, 0, 20]}}, 'export': e})
    if DRY: return
    kept['skinned'] = r
    with open(os.path.join(artifacts(r['job_id']), 'export', 'assembly.glb'), 'rb') as handle: data = handle.read()
    from compare_skinned import read_skinned
    read = read_skinned(data, True); colours = {}; kept['names'] = list(read['meshes'])
    for name, mesh in read['meshes'].items():
        c = mesh.get('colours') or []; colours[name] = [round(v, 3) for v in c[:4]]
    expect(any(abs(c[0] - 1) < .01 and abs(c[1] - .5) < .01 for c in colours.values() if c), 'colours %s' % colours)
    return {'job': r['job_id'], 'standalone': r['export']['standalone_hip'], 'colours': colours, 'targets': dict((k, sorted(m['targets'])) for k, m in read['meshes'].items())}
def expressions():
    if DRY: return
    r = kept['skinned']
    f = r['export']['files']['assembly.glb']
    x = call('expression_morphs', {'model': {'job': r['job_id'], 'sha256': f['sha256']}, 'meshes': ['part_head__head' if 'part_head__head' in kept['names'] else sorted(kept['names'])[0]], 'eye': EYE, 'mouth': MOUTH, 'cut_mouth': True})
    return {'expressions': len(x['expressions']), 'warnings': x['warnings']}
CHECK = r'''
import hou, json, sys
hou.hipFile.load(sys.argv[1].replace("\\", "/"), suppress_save_prompt=True, ignore_load_warnings=True)
out = {"hip": hou.expandString("$HIP"), "objects": {}, "materials": [n.path() for n in hou.node("/mat").children()], "cameras_lights": [], "errors": []}
for n in hou.node("/obj").allSubChildren():
    if n.type().category().name() != "Object": continue
    kind = n.type().name()
    if kind.startswith("cam") or "light" in kind: out["cameras_lights"].append(n.path() + " " + kind)
    if kind == "geo" and n.isDisplayFlagSet() and n.displayNode() is not None:
        d = n.displayNode(); d.cook(force=True)
        g = d.geometry(); out["objects"][n.path()] = [len(g.iterPoints()), len(g.iterPrims()), [round(v, 4) for v in g.boundingBox().sizevec()]]
        out["errors"] += [n.path() + ": " + e for e in d.errors()]
open(sys.argv[2], "w").write(json.dumps(out))
'''
def alone(which):
    def work():
        if DRY: return
        job = kept['look'] if which == 'look' else kept['skinned']['job_id']
        folder = os.path.join(WORK, 'alone_' + which); os.mkdir(folder)
        shutil.copyfile(os.path.join(artifacts(job), 'export', 'standalone.hip'), os.path.join(folder, 'only.hip'))
        script, target = os.path.join(WORK, 'check.py'), os.path.join(WORK, which + '.json')
        with open(script, 'w') as handle: handle.write(CHECK)
        starts[0] += 1
        hython = os.path.join(os.environ['ProgramFiles'], 'Side Effects Software', 'Houdini 17.5.460', 'bin', 'hython.exe')
        done = subprocess.run([hython, script, os.path.join(folder, 'only.hip'), target], capture_output=True, timeout=240)
        expect(os.path.exists(target), done.stderr.decode('utf-8', 'replace')[-600:])
        with open(target) as handle: out = json.load(handle)
        expect(out['objects'] and not out['errors'] and all(v[0] for v in out['objects'].values()), json.dumps(out)[:900]); return out
    return work

for name, work in (('1 section_loft', loft), ('2 loft in Houdini', loft_in_houdini), ('3 parts_check', parts), ('4 parts in Houdini', parts_in_houdini), ('5 look, standalone', look),
                   ('6 skinned, colours, standalone', skinned), ('7 expressions', expressions), ('8 look alone', alone('look')), ('9 skinned alone', alone('skinned'))):
    step(name, work)
print('Houdini starts:', starts[0])
