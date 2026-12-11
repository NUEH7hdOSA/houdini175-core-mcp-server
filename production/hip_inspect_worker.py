"""Inspect one of the user's .hip files in a NEW Core worker without cooking; writes artifacts/hip_report.json."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(32769)
 request=json.loads(raw)
 if type(request) is not dict or set(request)!=set(('file','approved_sha256')):raise ValueError('hip_inspect_job request')
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 from hip_library import inspect_hip
 inspect_hip(hou,cwd,out,request)
if __name__=='__main__':main()
