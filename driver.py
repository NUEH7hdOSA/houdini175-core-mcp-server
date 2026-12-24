# python driver.py <production folder> <case> <out.json>: one real MCP job (one Houdini start) through ProductionServer.
import io, json, sys
code, case, out = sys.argv[1:4]
sys.path.insert(0, code)
from production_adapter import ProductionServer, sop_estimate
from recipes import EXAMPLES
import copy
def view(*eye): return {'camera': {'position': list(eye), 'look_at': [0, 0, 0]}, 'resolution': [640, 480], 'engine': 'pbrraytrace', 'samples': 3, 'environment': .45, 'environment_map': 'skylit_garage',
                         'light': {'type': 'distant', 'position': [-3, 3, 1], 'intensity': .7}}
def example(name, **more):
    return dict(copy.deepcopy(EXAMPLES[name]['request']), **more)
def layered(): return example('layered_surface', render=view(0, 1.6, .9))
def worn(): return example('worn_prop', render=view(1.4, 1, 1.6))
def rebake():
    # argv[4]: the out.json of the case worn; the layers again from its bake, without baking
    first = json.loads(json.load(io.open(sys.argv[4], encoding='utf-8'))['full'])
    files = first['bake']['files']
    args = example('worn_prop', render=view(1.4, 1, 1.6))
    args.pop('bake')
    args['surface']['bake'] = dict((m, files[m]['sha256']) for m in ('curvature', 'ao', 'normal'))
    args['surface']['bake']['job'] = first['job_id']
    args['surface']['layers'][0]['material'] = 'copper'; del args['surface']['layers'][0]['color']
    args['surface']['layers'][1] = {'material': 'verdigris', 'mask': {'where': 'hollows', 'amount': .8}}
    return args
def nouv():
    args = example('layered_surface')
    args['nodes'] = args['nodes'][:1]; args['connections'] = []; args['output'] = 'panel'
    return args
def big():
    # six layers at 1024 with every map: the time limit
    args = example('layered_surface')
    args['surface'].update(resolution=1024, outputs=['base_color', 'normal', 'roughness', 'metallic', 'ao', 'height', 'orm'])
    args['surface']['layers'] = [{'material': 'cobblestone'}] + [{'material': m, 'mask': {'where': w}} for m, w in (('moss', 'low'), ('dirt', 'hollows'), ('dust', 'high'), ('steel', 'edges'), ('snow', 'noise'))]
    return args
CASES = dict((f.__name__, f) for f in (layered, worn, rebake, nouv, big))
args = CASES[case]()
estimate = sop_estimate(args)
from job_runner import run_job
server = ProductionServer(run_job)
server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'}}})
server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'sop_graph_job', 'arguments': args}})
text = reply['result']['content'][0]['text'] if 'result' in reply else json.dumps(reply)
record = {'case': case, 'hints': estimate['hints'], 'error': reply.get('result', {}).get('isError', 'result' not in reply)}
try:
    value = json.loads(text)
    record.update((k, value.get(k)) for k in ('job_id', 'sop_readback_verified', 'verification_error', 'textures', 'elapsed_seconds'))
except ValueError: record['text'] = text
with io.open(out, 'w', encoding='utf-8') as stream: stream.write(json.dumps(dict(record, full=text), indent=1))
print(json.dumps(record, indent=1))
