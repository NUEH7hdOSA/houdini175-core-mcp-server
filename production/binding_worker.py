"""One own COP2 + fixed UV object + built-in material, no external input assets."""
import os,sys,json,hashlib
import hou
from pregeometry_python import verify_before_geometry
from binding_contract import validate_binding,references,shader_values
from worker_boundary import validate_working_directory
from file_security import check_path
from material_pack import record_material_report
from native_worker import menu,topology,corner_snapshot
from uv_checks import statistics
from cop2_worker import generate_material
BASE=os.path.dirname(os.path.abspath(__file__))
PATH_PARMS={'basecolor':'basecolor_texture','roughness':'rough_texture','normal':'baseNormal_texture'}
VALUES=shader_values()
def inspect_material(shader,out):
 result={}
 for key,parm in PATH_PARMS.items():
  p=shader.parm(parm);assert p.unexpandedString()==references()[key]
  expected=os.path.join(out,key+'.png');actual=os.path.abspath(p.eval());assert os.path.normcase(actual)==os.path.normcase(expected);check_path(out,actual)
  result[key]={'reference':p.unexpandedString(),'sha256':hashlib.sha256(open(actual,'rb').read()).hexdigest()}
 for name,value in VALUES.items():assert shader.parm(name).eval()==value
 assert list(shader.parmTuple('basecolor').eval())==[1.,1.,1.]
 return result

def main():
 raw=sys.stdin.read(32769)
 if len(raw)>32768:raise ValueError('Input limit')
 args=validate_binding(json.loads(raw));cwd=validate_working_directory(BASE,os.getcwd());out=os.path.join(cwd,'artifacts')
 verify_before_geometry(cwd, raw, hou)
 generate_material(args['material'], cwd)
 # Preserve the completed COP stage report, never overwrite past run data.
 os.rename(os.path.join(out,'RESULT.json'),os.path.join(out,'COP_STAGE_RESULT.json'))
 with open(os.path.join(out,'COP_STAGE_RESULT.json')) as f:cop=json.load(f)
 root=hou.node('/obj').createNode('geo','textured_object',run_init_scripts=False)
 if args['shape']=='box':
  source=root.createNode('box','source',run_init_scripts=False);menu(source,'type','poly');source.parmTuple('size').set((2.,3.,4.));uv=root.createNode('uvunwrap','uv',run_init_scripts=False);menu(uv,'nplanes','planes6');menu(uv,'layout','square');menu(uv,'scale','uniform');uv.parm('spacing').set(2.)
 else:
  source=root.createNode('grid','source',run_init_scripts=False);menu(source,'type','poly');source.parmTuple('size').set((8.,6.));source.parm('rows').set(4);source.parm('cols').set(5);uv=root.createNode('texture','uv',run_init_scripts=False);menu(uv,'type','texture');menu(uv,'axis','y');menu(uv,'coord','vertex');uv.parm('su').set(3.);uv.parm('sv').set(3.)
 uv.setInput(0,source);uv.parm('uvattrib').set('uv');surface=root.createNode('normal','surface',run_init_scripts=False);surface.setInput(0,uv);menu(surface,'type','typevertex');surface.setDisplayFlag(True);surface.setRenderFlag(True);geometry=surface.geometry()
 assert topology(source.geometry())==topology(geometry)
 before_topology=topology(geometry);before_uv=corner_snapshot(geometry);uvstats=statistics([[c[1] for c in face] for face in before_uv]);assert uvstats['degenerate_primitives']==0
 shader=hou.node('/mat').createNode('principledshader::2.0','generated_soil',run_init_scripts=False);assert shader.type().name()=='principledshader::2.0'
 shader.parmTuple('basecolor').set((1.,1.,1.))
 for name,value in VALUES.items():shader.parm(name).set(value)
 for key,parm in PATH_PARMS.items():shader.parm(parm).set(references()[key])
 root.parm('shop_materialpath').set(shader.path());original=inspect_material(shader,out)
 for name in ('mesh.bgeo.sc','mesh.obj'):
  path=os.path.join(out,name);assert not os.path.exists(path);geometry.saveToFile(path)
 scene=os.path.join(out,'scene.hip');assert not os.path.exists(scene);hou.hipFile.save(scene,save_to_recent_files=False)
 hou.hipFile.load(scene,suppress_save_prompt=True,ignore_load_warnings=True)
 loaded=hou.node('/obj/textured_object');material=hou.node(loaded.parm('shop_materialpath').eval());assert material is not None and material.path()=='/mat/generated_soil' and material.type().name()=='principledshader::2.0'
 assert inspect_material(material,out)==original
 reloaded=loaded.node('surface').geometry();assert topology(reloaded)==before_topology and corner_snapshot(reloaded)==before_uv
 assert hou.node('/obj/protected_texture_sentinel').parmTuple('t').eval()==(7,8,9)
 assert hou.node('/img/dry_soil_v1') is not None
 for key,value in original.items():assert value['sha256']==cop['files'][key+'.png']['sha256']
 report={'tool':'textured_soil_job','shape':args['shape'],'version':hou.applicationVersionString(),'python':sys.version.split()[0],'points':len(reloaded.points()),'primitives':len(reloaded.prims()),'uv':uvstats,'material_node':material.path(),'material_type':material.type().name(),'material_assignment':'Object shop_materialpath','material_parameters':VALUES,'texture_references':original,'parameters':args['material'],'cop_native_and_auxiliary_replay':cop['auxiliary_map_replay_equal'],'own_combined_hip_reloaded':True,'geometry_topology_positions_uv_equal':True,'material_reference_and_parameters_equal':True,'only_generated_texture_hashes_bound':True,'sentinel_preserved':True,'preview_rendered':False,'real_gui':False,'files':{}}
 for name in os.listdir(out):
  path=os.path.join(out,name);report['files'][name]={'bytes':os.path.getsize(path),'sha256':hashlib.sha256(open(path,'rb').read()).hexdigest()}
 assert len(report['files'])==12 and sum(v['bytes'] for v in report['files'].values())<32000000
 record_material_report(cwd, 'textured_soil_job', report)
 print(json.dumps({'combined_hip_verified':True,'preview_rendered':False,'shape':args['shape']}))
if __name__=='__main__':main()
