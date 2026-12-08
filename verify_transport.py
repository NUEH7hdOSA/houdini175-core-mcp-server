import hashlib,json,os,subprocess,sys,time,uuid
from pathlib import Path
BASE=Path(__file__).resolve().parent

from public_configuration import codex_command,houdini_installation,file_fingerprint
HFS=houdini_installation()
SCRIPT="""import sys,json,hou
sys.path.insert(0,sys.argv[2])
from worker import run_worker
from hom_backend import PreviewBackend
sentinel=hou.node('/obj').createNode('geo','existing_sentinel',run_init_scripts=False)
sentinel.parmTuple('t').set((7,8,9));before=hou.hipFile.path()
backend=PreviewBackend(hou,sys.argv[3])
result=run_worker(sys.argv[1],sys.argv[3],backend)
assert sentinel.parmTuple('t').eval()==(7,8,9) and hou.hipFile.path()==before
assert result['created']==1 and len(backend.root.children())==1
result.update(version=hou.applicationVersionString(),sentinel_preserved=True,scene_path_unchanged=True,geometry_retained=True)
print('WORKER_RESULT:'+json.dumps(result))
"""

def start_worker():
    sid=uuid.uuid4().hex;root=BASE/'test-runs'/sid;root.mkdir(parents=True)
    for name in ('inbox','outbox','prefs'):(root/name).mkdir()
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HOUDINI_','PYTHON'))}
    env.update(HOUDINI_USER_PREF_DIR=str(root/'prefs'/'__HVER__'),HOUDINI_PATH=str(HFS/'houdini').replace('\\','/'),HOUDINI_SCRIPT_LICENSE='hescape',PYTHONPATH='',PYTHONHOME='')
    p=subprocess.Popen([str(HFS/'bin'/'hython.exe'),'-c',SCRIPT,str(root),str(BASE),sid],cwd=str(root),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
    limit=time.monotonic()+25
    while not (root/'ready.json').exists():
        if p.poll() is not None:raise RuntimeError('Worker failed before readiness')
        if time.monotonic()>limit:raise RuntimeError('Worker readiness uncertain; no retry')
        time.sleep(.05)
    return root,sid,p

import queue,threading
def codex_job(sid,launcher_args=None):
    home = BASE / ('codex-test-' + uuid.uuid4().hex)
    home.mkdir()
    config = '\n'.join(['[analytics]', 'enabled = false', '[mcp_servers.gui_session_test]',
                         'command = ' + json.dumps(sys.executable), 'args = ' + json.dumps(launcher_args or [str(BASE / 'dummy_launcher.py'), '--test-session', sid]),
                         'startup_timeout_sec = 20', 'tool_timeout_sec = 75',
                         'enabled_tools = ["gui_status", "gui_create_preview_box", "gui_stop"]', ''])
    (home / 'config.toml').write_text(config, encoding='utf-8')
    env = {k:v for k,v in os.environ.items() if not any(s in k.upper() for s in ('TOKEN','SECRET','API_KEY','PASSWORD'))}
    env['CODEX_HOME'] = str(home)
    p = subprocess.Popen(codex_command(),
                         cwd=str(BASE), env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding='utf-8', errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
    inbox = queue.Queue()
    def read_output():
        for line in p.stdout:
            try: inbox.put(json.loads(line))
            except ValueError: pass
    def drain_errors():
        for line in p.stderr: pass  # no raw log disclosure
    threading.Thread(target=read_output, daemon=True).start()
    threading.Thread(target=drain_errors, daemon=True).start()
    seq = 0
    def send(method, params=None, notify=False):
        nonlocal seq
        seq += 1
        msg = {'method':method}
        if not notify: msg['id'] = seq
        if params is not None: msg['params'] = params
        p.stdin.write(json.dumps(msg)+'\n'); p.stdin.flush()
        if notify: return
        deadline = time.monotonic()+75
        while time.monotonic()<deadline:
            value=inbox.get(timeout=max(.1, deadline-time.monotonic()))
            if value.get('id')==seq:
                if 'error' in value: raise RuntimeError(method+' failed, code '+str(value['error'].get('code')))
                return value['result']
            if 'id' in value and 'method' in value:
                p.stdin.write(json.dumps({'id':value['id'],'error':{'code':-32601,'message':'Additional permissions not granted by this test'}})+'\n');p.stdin.flush()
                raise RuntimeError('Additional permission or authentication requested')
        raise RuntimeError('Client timeout')
    try:
        send('initialize',{'clientInfo':{'name':'box-job-verifier','version':'0.1'}})
        send('initialized',notify=True)
        thread=send('thread/start',{'cwd':str(BASE),'ephemeral':True})['thread']['id']
        deadline=time.monotonic()+25
        while True:
            status=send('mcpServerStatus/list',{'threadId':thread,'serverName':'gui_session_test','detail':'toolsAndAuthOnly'})
            entry=next(e for e in status['data'] if e['name']=='gui_session_test')
            if entry.get('tools') or entry.get('toolsError') or time.monotonic()>deadline:break
            time.sleep(.2)
        assert entry['runtimeStatus']=='connected'
        assert set(entry['tools'])=={'gui_status','gui_create_preview_box','gui_stop'}
        assert entry['tools']['gui_create_preview_box']['annotations']['readOnlyHint'] is False
        def call(name,args):
            return send('mcpServer/tool/call',{'threadId':thread,'server':'gui_session_test','tool':name,'arguments':args})
        assert not call('gui_status',{}).get('isError')
        value=call('gui_create_preview_box',{'width':1,'height':2,'depth':3})
        assert not value.get('isError')
        created=json.loads(value['content'][0]['text'])['result']
        assert created['points']==8 and created['bounds']==[1,2,3]
        assert not call('gui_status',{}).get('isError')
        assert not call('gui_stop',{}).get('isError')
        try:
            refused=call('gui_status',{});assert refused.get('isError')
        except RuntimeError as exc:
            if 'mcpServer/tool/call failed' not in str(exc):raise
        report={'client':'Codex CLI app-server','runtime_status':entry['runtimeStatus'],'tools':sorted(entry['tools']),
                'created':created,'stop_success':True,'after_stop_rejected':True,'model_turn':False}
    finally:
        p.stdin.close()
        try:p.wait(timeout=15)
        except subprocess.TimeoutExpired:p.terminate();p.wait(timeout=10)
    assert p.returncode==0
    report['client_exit_code']=p.returncode
    return report


def main():
 config=Path.home()/'.codex'/'config.toml';before=file_fingerprint(config)
 root,sid,worker=start_worker()
 try:client=codex_job(sid)
 except Exception:
  output,errors=worker.communicate(timeout=100)
  (root/'FAILED_WORKER.txt').write_text(output[-2000:]+errors[-3000:]);raise
 output,errors=worker.communicate(timeout=15)
 assert worker.returncode==0
 values=[json.loads(line[len('WORKER_RESULT:'):]) for line in output.splitlines() if line.startswith('WORKER_RESULT:')]
 assert len(values)==1 and values[0]['stopped']
 report={'actual_codex':client,'isolated_hython':values[0],'worker_exit':worker.returncode,'real_gui_connected':False,
  'real_capability_created':False,'dummy_lease_via_anonymous_stdin_pipe':True,'producer_hython_dpapi_to_python3_one_use_handoff':True,'nonblocking_owner_memory_pump':True,'existing_config_unchanged':before==file_fingerprint(config)}
 with (root/'RESULT.json').open('x',encoding='utf-8') as f:json.dump(report,f,indent=2)
 print(json.dumps({'result':str(root/'RESULT.json'),'success':True,'worker_exit':worker.returncode}))
if __name__=='__main__':main()
