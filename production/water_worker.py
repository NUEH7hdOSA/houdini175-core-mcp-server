"""Compute light on the floor of water, or a dripping liquid, in a NEW Core worker; writes artifacts/water.hip and water.json."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(65537)
 spec=json.loads(raw)
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 from water import simulate
 simulate(hou,out,spec)
if __name__=='__main__':main()
