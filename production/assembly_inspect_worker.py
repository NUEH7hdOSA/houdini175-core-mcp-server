"""Inspect the HIP of an earlier assembly_job in a NEW Core worker; writes artifacts/assembly_inspection.json."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(32769)
 request=json.loads(raw)
 from assembly_inspect import inspect,validate,SHA_RE
 if type(request) is not dict or set(request)!=set(('job','hip_sha256')) or not SHA_RE.match(request['hip_sha256']):raise ValueError('inspect_assembly request')
 validate({'job':request['job']})
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 inspect(hou,cwd,out,request,os.path.dirname(cwd))
if __name__=='__main__':main()
