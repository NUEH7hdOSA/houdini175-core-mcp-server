"""Simulate a garment over a moving body in a NEW Core worker; writes artifacts/cloth_motion.hip and cloth_motion.json."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(65537)
 request=json.loads(raw)
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 from cloth_motion import simulate
 simulate(hou,cwd,out,str(request['prepared_sha256']))
if __name__=='__main__':main()
