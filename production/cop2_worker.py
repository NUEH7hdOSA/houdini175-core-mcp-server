"""Parameterized standard COP2 in a NEW Core worker. No scripts/GUI/vendor nodes."""
import os,sys,json,math,time,hashlib
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
from material_pack import record_material_report
from material_pack import parse_request,validate_material,maps_from_source,write_png,NAMES
BASE=os.path.dirname(os.path.abspath(__file__))
def source_pixels(node):
 pixels=node.allPixels('C');assert len(pixels)==128*128*3
 source=[pixels[i*3] for i in range(128*128)];assert all(not math.isnan(v) and not math.isinf(v) for v in source)
 return source

def main(settings=None):
 raw = sys.stdin.read(32769) if settings is None else json.dumps(settings, allow_nan=False)
 settings = parse_request(raw)
 cwd = validate_working_directory(BASE, os.getcwd())
 verify_before_geometry(cwd, raw, hou)
 generate_material(settings, cwd)

def generate_material(settings, cwd):
 size=settings['size'];out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 assert hou.applicationVersion()==(17,5,460)
 started=time.time();scene=hou.hipFile.path();sentinel=hou.node('/obj').createNode('geo','protected_texture_sentinel',run_init_scripts=False);sentinel.parmTuple('t').set((7,8,9))
 graph=hou.node('/img').createNode('img','dry_soil_v1',run_init_scripts=False);graph.setUserData('mcp_material_settings',json.dumps(settings,sort_keys=True))
 noise=graph.createNode('noise','source_height',run_init_scripts=False);noise.parm('overridesize').set(1);noise.parmTuple('size').set((size,size));noise.parm('percomp').set(0);noise.parm('seed').set(settings['seed']);noise.parm('turb').set(4);noise.parm('rough').set(.5);noise.parmTuple('sfreq').set((settings['frequency'],)*2)
 gradient=graph.createNode('gradient','gradient_normal_reference',run_init_scripts=False);gradient.setInput(0,noise);gradient.parm('output').set(1)
 hou.setFrame(1);source=source_pixels(noise);reference=gradient.allPixels('C');assert noise.xRes()==size and noise.yRes()==size and len(reference)==size*size*3
 assert all(not math.isnan(v) and not math.isinf(v) for v in reference)
 height,maps=maps_from_source(source,settings)
 for name in NAMES:write_png(os.path.join(out,name+'.png'),maps[name],size,name in ('basecolor','albedo_height'))
 with open(os.path.join(out,'cop_source_samples.json'),'w') as f:json.dump({'size':size,'noise_height':source,'periodic_height':height,'parameters':settings},f)
 assert sentinel.parmTuple('t').eval()==(7,8,9) and hou.hipFile.path()==scene
 hip=os.path.join(out,'dry_soil_source.hip');assert not os.path.exists(hip);hou.hipFile.save(hip,save_to_recent_files=False)
 # Only this job's newly created HIP is read; metadata is inert typed JSON, never executable.
 hou.hipFile.load(hip,suppress_save_prompt=True,ignore_load_warnings=True)
 loaded=hou.node('/img/dry_soil_v1');restored=validate_material(json.loads(loaded.userData('mcp_material_settings')));assert restored==settings
 second=source_pixels(loaded.node('source_height'));assert second==source
 assert loaded.node('gradient_normal_reference').allPixels('C')==reference
 replay_height,replay_maps=maps_from_source(second,restored);assert replay_height==height and replay_maps==maps
 assert hou.node('/obj/protected_texture_sentinel').parmTuple('t').eval()==(7,8,9)
 report={'recipe':'dry_soil_v1','size':size,'parameters':settings,'version':hou.applicationVersionString(),'python':sys.version.split()[0],'license_category':str(hou.licenseCategory()),'standard_cop_types':['noise','gradient'],'gradient_mode':'Normal Map reference','raw_height_range':[min(source),max(source)],'raw_source_sha256':hashlib.sha256(json.dumps(source,separators=(',',':')).encode('ascii')).hexdigest(),'normal_reference_range':[min(reference),max(reference)],'core_worker_cop_cook':True,'python_auxiliary':'mirror tile, PBR mapping, explicit normals, PNG packing; typed metadata replay','row_convention':'COP bottom-up -> PNG top-down; OpenGL +Y vectors preserved','basecolor_encoding':'sRGB RGB; scalar/normal/alpha linear','height_mean':sum(height)/len(height),'sentinel_preserved':True,'own_source_hip_reloaded':True,'reloaded_noise_and_gradient_equal':True,'auxiliary_map_replay_equal':True,'copstance_loaded':False,'gpu_or_gui_operations':False,'elapsed_seconds':time.time()-started,'files':{}}
 for name in os.listdir(out):
  path=os.path.join(out,name);report['files'][name]={'bytes':os.path.getsize(path),'sha256':hashlib.sha256(open(path,'rb').read()).hexdigest()}
 assert len(report['files'])==8 and sum(v['bytes'] for v in report['files'].values())<8000000
 record_material_report(cwd, 'cop2_soil_job', report)
 print(json.dumps({'success':True,'version':report['version'],'files':9,'own_hip_replay':True}))
if __name__=='__main__':main()
