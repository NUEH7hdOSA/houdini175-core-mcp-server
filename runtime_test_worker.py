"""Isolated HOM + FAKE callbacks + fixed public dummy entropy. Never uses real hou.ui."""
import sys,os,time,json
import hou
from session_core import is_hex
from runtime_bootstrap import start_test
from runtime_io import make_runtime_io
from hom_backend import PreviewBackend
BASE=os.path.dirname(os.path.abspath(__file__))
class Plain(object):pass
class UI(object):
 def __init__(self):self.callbacks=[lambda:None]
 def addEventLoopCallback(self,fn):self.callbacks.append(fn)
 def removeEventLoopCallback(self,fn):self.callbacks.remove(fn)
 def eventLoopCallbacks(self):return tuple(self.callbacks)
class HIP(object):
 def __init__(self):self.callbacks=[]
 def path(self):return hou.hipFile.path()
 def addEventCallback(self,fn):self.callbacks.append(fn)
 def removeEventCallback(self,fn):self.callbacks.remove(fn)
 def eventCallbacks(self):return tuple(self.callbacks)
class Facade(object):
 _codex_bootstrap_fake=True
 def __init__(self):self.session=Plain();self.ui=UI();self.hipFile=HIP()
 def applicationVersion(self):return hou.applicationVersion()
 def isUIAvailable(self):return True # explicit FAKE UI, hython is not a GUI

def main():
 if len(sys.argv)!=2 or not is_hex(sys.argv[1],32):raise RuntimeError('Fixed test context required')
 parent=os.path.join(BASE,'case-'+sys.argv[1]);facade=Facade();calls=[]
 sentinel=hou.node('/obj').createNode('geo','protected_sentinel',run_init_scripts=False);sentinel.parmTuple('t').set((7,8,9));scene=hou.hipFile.path()
 def fixed(n):calls.append(n);return b'a'*n
 controller=start_test(facade,os.getpid(),fixed,pid=os.getpid,backend_factory=lambda h,s:PreviewBackend(hou,s),io_factory=make_runtime_io,root_parent=parent)
 while not controller.closed:
  for callback in list(facade.ui.callbacks):callback()
  time.sleep(.005)
 controller.io.join(3)
 assert not controller.io.is_alive() and calls==[16,32]
 assert len(facade.ui.callbacks)==1 and not facade.hipFile.callbacks
 assert sentinel.parmTuple('t').eval()==(7,8,9) and hou.hipFile.path()==scene
 assert controller.session.created==1 and hou.node('/obj/mcp_preview_'+controller.sid[:12]) is not None
 print('BOOTSTRAP_RESULT:'+json.dumps({'version':hou.applicationVersionString(),'fixed_dummy_rng_calls':calls,'production_rng_called':False,'real_gui_callback':False,'fake_callback_cleanup':True,'sentinel_preserved':True,'geometry_retained':True,'scene_path_unchanged':True,'io_finished':True,'io_reason':controller.io.reason,'owner_step_max_seconds':controller.pump.max_step_seconds}))
if __name__=='__main__':main()
