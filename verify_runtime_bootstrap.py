import os,sys,uuid,time,subprocess,json,hashlib
from pathlib import Path
from verify_transport import codex_job,HFS
from public_configuration import file_fingerprint
BASE=Path(__file__).resolve().parent

def main():
 context=uuid.uuid4().hex;parent=BASE/('case-'+context);parent.mkdir();(parent/'prefs').mkdir()
 sid='61'*16
 env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HOUDINI_','PYTHON'))}
 env.update(HOUDINI_USER_PREF_DIR=str(parent/'prefs'/'__HVER__'),HOUDINI_PATH=str(HFS/'houdini').replace('\\','/'),HOUDINI_SCRIPT_LICENSE='hescape',PYTHONPATH='',PYTHONHOME='')
 worker=subprocess.Popen([str(HFS/'bin'/'hython.exe'),str(BASE/'runtime_test_worker.py'),context],cwd=str(parent),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
 limit=time.monotonic()+25
 while not (parent/sid/'ready.json').exists():
  if worker.poll() is not None:
   out,err=worker.communicate();(parent/'FAILED.txt').write_text(out[-1000:]+err[-3000:]);raise RuntimeError('Fixed bootstrap worker failed before readiness')
  if time.monotonic()>limit:raise RuntimeError('Startup outcome uncertain; no retry')
  time.sleep(.02)
 config=Path.home()/'.codex'/'config.toml';before=file_fingerprint(config)
 try:client=codex_job(sid,[str(BASE/'runtime_launcher.py'),'--fixed-bootstrap-test',context,sid])
 except Exception:
  out,err=worker.communicate(timeout=100);(parent/'FAILED.txt').write_text(out[-1000:]+err[-3000:]);raise
 out,err=worker.communicate(timeout=15);assert worker.returncode==0
 results=[json.loads(line[len('BOOTSTRAP_RESULT:'):]) for line in out.splitlines() if line.startswith('BOOTSTRAP_RESULT:')];assert len(results)==1
 client['created'].pop('scope_name',None)
 report={'actual_codex':client,'isolated_hom_fake_gui_bootstrap':results[0],'worker_exit':worker.returncode,'config_unchanged':before==file_fingerprint(config),'production_enabled':False,'production_secret_generated':False,'real_gui_attached':False}
 (parent/'BOOTSTRAP_RESULT.json').write_text(json.dumps(report,indent=2));(BASE/'BOOTSTRAP_RESULT.json').write_text(json.dumps(report,indent=2))
 print(json.dumps({'success':True,'worker_exit':worker.returncode,'result':str(parent/'BOOTSTRAP_RESULT.json')}))
if __name__=='__main__':main()
