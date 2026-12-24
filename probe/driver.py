# python driver.py <production folder> <case> <out.json> [out.json of the case save]: one real MCP job (one Houdini start; keep: none).
# Set BOUNDED_MCP_IMPORT_DIR to the folder with head.glb.
import copy, hashlib, io, json, os, sys
code, case, out = sys.argv[1:4]
sys.path.insert(0, code)
from production_adapter import ProductionServer
from recipes import EXAMPLES

def first():
    value = json.loads(json.load(io.open(sys.argv[4], encoding='utf-8'))['full'])
    path = os.path.join(code, 'runs', value['job_id'], 'artifacts', 'geometry.bgeo.sc')
    return {'job': value['job_id'], 'sha256': hashlib.sha256(open(path, 'rb').read()).hexdigest()}

def head(rig=None, export=None, **part):
    data = open(os.path.join(os.environ['BOUNDED_MCP_IMPORT_DIR'], 'head.glb'), 'rb').read()
    source = {'file': 'head.glb', 'sha256': hashlib.sha256(data).hexdigest()}
    return 'assembly_job', {'delivery': 'hip_bgeo', 'parts': [dict({'id': 'head', 'source': source, 'max_points': 5000, 'skin': True}, **part)],
                            'rig': dict({'skeleton': source, 'test_pose': {'bone': 'upper', 'rotate': [0, 0, 30]}}, **(rig or {})),
                            'export': dict({'format': 'glb'}, **(export or {}))}

def save(): return 'sop_graph_job', copy.deepcopy(EXAMPLES['shape_keys']['request'])
def rigged(): return head(morphs={'from': first()}, export={'morph_normals': 'turn'})
def static():
    # the sculpted mesh itself as an unrigged part
    s = first()
    return 'assembly_job', {'delivery': 'hip_bgeo', 'parts': [{'id': 'ball', 'source': s, 'max_points': 5000, 'morphs': {'prefix': 'morph_'}}], 'export': {'format': 'glb'}}
def look():
    r = copy.deepcopy(EXAMPLES['shape_keys']['request'])
    keep = ('head', 'wide')
    r['nodes'] = [n for n in r['nodes'] if n['id'] in keep] + [{'id': 'look', 'type': 'shape_compare', 'params': {'mode': 'in_out'}}, {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}}]
    r['connections'] = [{'src': a, 'dst': b, 'input': i} for a, b, i in (('head', 'wide', 0), ('head', 'look', 0), ('wide', 'look', 1), ('look', 'shade', 0))]
    r.pop('wedge')
    r.update(delivery='hip_bgeo_glb', render={'camera': {'position': [1.1, .4, 1.6], 'look_at': [0, 0, 0]}, 'resolution': [480, 480]})
    return 'sop_graph_job', r
tool, args = dict((f.__name__, f) for f in (save, rigged, static, look))[case]()
from job_runner import run_job
server = ProductionServer(run_job)
def call(name, arguments, i):
    reply = server.handle({'jsonrpc': '2.0', 'id': i, 'method': 'tools/call', 'params': {'name': name, 'arguments': arguments}})
    return ('result' not in reply or bool(reply['result'].get('isError'))), (reply['result']['content'][0]['text'] if 'result' in reply else json.dumps(reply))
server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}})
server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
failed, text = call('sop_graph_estimate' if tool == 'sop_graph_job' else 'assembly_estimate', args, 2)
if failed or os.environ.get('ESTIMATE_ONLY'):
    print('ESTIMATE', failed, text[:3000]); sys.exit(int(failed))
failed, text = call(tool, args, 3)
with io.open(out, 'w', encoding='utf-8') as stream: stream.write(json.dumps({'case': case, 'failed': failed, 'full': text}, indent=1))
print(case, 'FAILED' if failed else 'ok')
try:
    value = json.loads(text)
    keys = ('job_id', 'shape_keys', 'wedge', 'verification_error', 'elapsed_seconds', 'files', 'render')
    print(json.dumps(dict((k, value[k]) for k in keys if k in value), indent=1)[:6000])
    for p in value.get('parts', []): print(json.dumps(dict((k, v) for k, v in p.items() if k in ('id', 'morphs', 'morph_faces', 'morphs_from')), indent=1)[:4000])
    print(json.dumps(value.get('export'), indent=1)[:6000])
except ValueError: print(text[:4000])
