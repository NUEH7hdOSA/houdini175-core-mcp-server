"""Inspect the user's HDA library in a NEW Core worker; writes artifacts/hda_library.json only."""
import os,sys,json
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def main():
 raw=sys.stdin.read(32769)
 if json.loads(raw)!={}:raise ValueError('hda_library_job takes no arguments')
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 from hda_library import inspect_library
 inspect_library(hou,cwd,out)
if __name__=='__main__':main()
