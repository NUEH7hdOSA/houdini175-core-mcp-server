# python driver.py <production folder> <case> <out.json> [out.json of an earlier case]: one real MCP job (one Houdini start).
# cases: example; skin (head.glb of BOUNDED_MCP_IMPORT_DIR as a part); reduce <skin.json>; back <reduce.json>
import copy, hashlib, io, json, os, sys
code, case, out = sys.argv[1:4]
sys.path.insert(0, code)
from production_adapter import ProductionServer
from recipes import EXAMPLES
def earlier():
    value = json.loads(json.load(io.open(sys.argv[4], encoding='utf-8'))['full'])
    folder = os.path.join(code, 'runs', value['job_id'], 'artifacts')
    name = [n for n in ('geometry.bgeo.sc', 'assembly.bgeo.sc') if os.path.exists(os.path.join(folder, n))]
    print('files', sorted(os.listdir(folder)))
    return {'job': value['job_id'], 'sha256': hashlib.sha256(open(os.path.join(folder, name[0]), 'rb').read()).hexdigest()}
def glb():
    data = open(os.path.join(os.environ['BOUNDED_MCP_IMPORT_DIR'], 'head.glb'), 'rb').read()
    return {'file': 'head.glb', 'sha256': hashlib.sha256(data).hexdigest()}
def rigged(source): return 'assembly_job', {'delivery': 'hip_bgeo', 'parts': [{'id': 'head', 'source': source, 'max_points': 5000, 'skin': True}],
    'rig': {'skeleton': glb(), 'test_pose': {'bone': 'upper', 'rotate': [0, 0, 30]}}, 'export': {'format': 'glb'}}
def example(): return 'sop_graph_job', dict(copy.deepcopy(EXAMPLES['quad_light']['request']), render={'camera': {'position': [2, 1.6, 2.6], 'look_at': [0, 0, 0]}, 'resolution': [480, 480]})
def skin(): return rigged(glb())
def reduce():
    value = json.loads(json.load(io.open(sys.argv[4], encoding='utf-8'))['full'])
    s = {'job': value['job_id'], 'part': 'head', 'sha256': value['parts'][0]['copy']['converted']['sha256']}
    return 'sop_graph_job', {'delivery': 'hip_bgeo', 'nodes': [{'id': 'model', 'type': 'job_output', 'params': dict(s, max_points=5000)}, {'id': 'light', 'type': 'quad_reduce', 'params': {'max_deviation': .5}}],
                             'connections': [{'src': 'model', 'dst': 'light', 'input': 0}], 'output': 'light'}
def back(): return rigged(earlier())
tool, args = dict((f.__name__, f) for f in (example, skin, reduce, back))[case]()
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
print(case, 'FAILED' if failed else 'ok'); print(text[:7000])
