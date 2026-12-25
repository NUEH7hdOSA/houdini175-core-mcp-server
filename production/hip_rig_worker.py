"""Add bone chains to a rig in a copy of one of the user's .hip files in a NEW Core worker; writes artifacts/edited.hip and hip_rig.json."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(65537)
 request=json.loads(raw)
 from hip_rig import validate
 checked=validate(dict((k,v) for k,v in request.items() if k!='approved_sha256'))
 checked['approved_sha256']=request.get('approved_sha256')
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 from hip_rig import rig_hip
 rig_hip(hou,cwd,out,checked)
if __name__=='__main__':main()
