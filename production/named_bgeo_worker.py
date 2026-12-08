"""Standard SOP composition in one NEW official hython session; no GUI imports."""
import os,sys,json,math,hashlib
import hou
from schema import validate_graph
from file_security import check_path
from worker_boundary import validate_working_directory
from uv_checks import statistics
BASE=os.path.dirname(os.path.abspath(__file__))
def menu(node,name,token):
 p=node.parm(name);p.set(p.parmTemplate().menuItems().index(token))
def topology(geo):
 return (tuple(tuple(p.position()) for p in geo.points()),tuple(tuple(v.point().number() for v in prim.vertices()) for prim in geo.prims()))
def corner_snapshot(geo):
 vertex=geo.findVertexAttrib('uv');point=geo.findPointAttrib('uv')
 if vertex is None and point is None:raise ValueError('UV attribute missing after export')
 return [[[list(v.point().position()),list(v.attribValue(vertex) if vertex is not None else v.point().attribValue(point))] for v in prim.vertices()] for prim in geo.prims()]

def main():
 raw=sys.stdin.read(32769)
 if hashlib.sha256(raw).hexdigest() != '07cba08281cbe2dec31624e212f5cd248e66b7b0057ef4ef9674f764a76cc6d3':
  raise ValueError('Expected the fixed UV box request for this diagnostic')
 graph=validate_graph(json.loads(raw));cwd=os.path.abspath(os.getcwd());parent=os.path.join(BASE,'runs')
 validate_working_directory(BASE,cwd)
 from pregeometry_python import verify_before_geometry
 verify_before_geometry(cwd,raw,hou)
 from order_trace import tracked_errors, error_detail
 visibility={}
 for key,fn in [('env',lambda:os.environ.get('HOUDINI_PATH')),('paths',lambda:hou.houdiniPath()),('find_all',lambda:hou.findFiles('GEOio.json')),('find_first',lambda:hou.findFile('GEOio.json'))]:
  try:visibility[key]=fn()
  except tracked_errors() as err:visibility[key]={'error':error_detail(err)}
 with os.fdopen(os.open(os.path.join(cwd,'GEOIO-VISIBILITY.json'),os.O_WRONLY|os.O_CREAT|os.O_EXCL), 'w') as log:json.dump(visibility,log,indent=2)
 from order_trace import open_trace, stage
 with open_trace(cwd, preparation=True) as preparation:
  with stage(preparation, 'build_graph', '/obj/job_geometry'):
   out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
   assert hou.applicationVersion()==(17,5,460)
   sentinel=hou.node('/obj').createNode('geo','protected_sentinel',run_init_scripts=False);sentinel.parmTuple('t').set((7,8,9));initial_scene=hou.hipFile.path()
   root=hou.node('/obj').createNode('geo','job_geometry',run_init_scripts=False);nodes={}
   for item in graph['nodes']:
    kind=item['type'];n=root.createNode(kind,item['id'],run_init_scripts=False);p=item['params'];nodes[item['id']]=n
    assert n.type().name()==kind
    if kind=='box':menu(n,'type','poly');n.parmTuple('size').set(p['size']);n.parmTuple('t').set(p['center'])
    elif kind=='sphere':
     menu(n,'type','polymesh');n.parmTuple('rad').set((p['radius'],)*3);n.parmTuple('t').set(p['center']);n.parm('rows').set(p['rows']);n.parm('cols').set(p['cols'])
    elif kind=='grid':
     menu(n,'type','poly');n.parmTuple('size').set(p['size']);n.parm('rows').set(p['rows']);n.parm('cols').set(p['cols'])
    elif kind=='xform':
     for key,parm in (('translate','t'),('rotate','r'),('scale','s')):n.parmTuple(parm).set(p[key])
    elif kind=='normal':menu(n,'type','typevertex')
    elif kind=='texture':
     menu(n,'type','texture');menu(n,'axis','y');menu(n,'coord','vertex');n.parm('uvattrib').set('uv');n.parm('group').set('');n.parm('campath').set('');n.parm('angle').set(0);n.parm('fixseams').set(0)
     for parm,value in (('su',p['scale'][0]),('sv',p['scale'][1]),('sw',1.),('offsetu',p['offset'][0]),('offsetv',p['offset'][1]),('offsetw',0.)):n.parm(parm).set(value)
    elif kind=='uvunwrap':
     menu(n,'nplanes','planes6');menu(n,'layout','square');menu(n,'scale','uniform');n.parm('uvattrib').set('uv');n.parm('group').set('');n.parm('planegroup').set('');n.parm('spacing').set(p['spacing']*100.);n.parmTuple('r').set((0.,0.,0.))
   for link in graph['connections']:nodes[link['dst']].setInput(link['input'],nodes[link['src']])
   output=nodes[graph['output']];output.setDisplayFlag(True);output.setRenderFlag(True)
  with stage(preparation, 'cook_output', '/obj/job_geometry/' + graph['output']):
   output.cook(force=True)
  with stage(preparation, 'inspect_output', '/obj/job_geometry/' + graph['output']):
   geo=output.geometry()
   points=len(geo.points());prims=len(geo.prims());bounds=list(geo.boundingBox().sizevec())
   assert 0<points<=20000 and 0<prims<=40000 and points<=graph['projected_points']
   assert all(not math.isnan(v) and not math.isinf(v) and abs(v)<1000000 for p in geo.points() for v in p.position())
   uv_nodes=[item for item in graph['nodes'] if item['type'] in ('texture','uvunwrap')];uv_summary=None;uv_snapshot=None;original_topology=None
   if uv_nodes:
    for item in uv_nodes:assert topology(nodes[item['id']].geometry())==topology(nodes[item['id']].inputs()[0].geometry())
    uv_snapshot=corner_snapshot(geo);original_topology=topology(geo);uv_summary=statistics([[corner[1] for corner in prim] for prim in uv_snapshot]);uv_summary['vertex_attribute']=geo.findVertexAttrib('uv') is not None;uv_summary['node_settings']=uv_nodes;uv_summary['projection_preserves_topology_positions']=True
   assert sentinel.parmTuple('t').eval()==(7,8,9) and hou.hipFile.path()==initial_scene
 from attribute_evidence import record_export
 from readback import read_obj_derived_bgeo
 with open_trace(cwd) as trace:
     for name in ('geometry.bgeo.sc', 'geometry.obj'):
         path = os.path.join(out, name)
         with stage(trace, 'write_bgeo' if name.endswith('.sc') else 'write_obj', path):
             assert not os.path.exists(path)
             geo.saveToFile(path)
     obj_path = os.path.join(out, 'geometry.obj')
     def verify_job_path(path):
         check_path(cwd, path)
     with stage(trace, 'capture_sop_and_obj_attributes', obj_path):
         exported = record_export(cwd, geo, hou.primType.Polygon, verify_job_path)
     from named_bgeo_proof import OBJ_SHA
     if exported['obj_sha256'] != OBJ_SHA:
         raise ValueError('Fixed UV box export differs from the archived fixture')
     hip = os.path.join(out, 'geometry.hip')
     with stage(trace, 'write_hip', hip):
         assert not os.path.exists(hip)
         hou.hipFile.save(hip, save_to_recent_files=False)
     with stage(trace, 'convert_obj_and_load_named_bgeo', obj_path):
         converter = r"C:\Program Files\Side Effects Software\Houdini 17.5.460\bin\gwavefront.exe"
         with open(converter, 'rb') as executable:
             executable_sha = hashlib.sha256(executable.read()).hexdigest()
         if executable_sha != "4358b6828d07da6e696e824a4d44227ce20f1b54dfed9243345992afc5b83215":
             raise RuntimeError('Diagnostic converter does not match the prepared executable')
         readback = read_obj_derived_bgeo(cwd, [converter], verify_job_path, hou, exported)
         if readback['conversion']['state'] != 'ready_for_hom' or readback['bgeo_load']['status'] != 'loaded':
             raise RuntimeError('OBJ-derived BGEO unavailable; see obj-conversion/readback.json')
     with stage(trace, 'verify_uv_box_correspondence', readback['conversion']['output_path']):
         attributes = readback['attribute_checks']
         if attributes['bgeo_snapshot']['status'] != 'captured':
             raise ValueError('BGEO snapshot unavailable; see readback-attributes.json')
         if attributes['sop_to_bgeo']['connectivity'] != 'match':
             raise ValueError('BGEO face correspondence differs; see readback-attributes.json')
     with stage(trace, 'read_hip', hip):
         hou.hipFile.load(hip, suppress_save_prompt=True, ignore_load_warnings=True)
     with stage(trace, 'target_sop', '/obj/job_geometry/' + graph['output']):
         loaded = hou.node('/obj/job_geometry/' + graph['output']).geometry()
         assert len(loaded.points()) == points and len(loaded.prims()) == prims
         assert list(loaded.boundingBox().sizevec()) == bounds
         assert hou.node('/obj/protected_sentinel').parmTuple('t').eval() == (7, 8, 9)
     bgeo_path = os.path.join(out, 'geometry.bgeo.sc')
     with stage(trace, 'read_bgeo', bgeo_path):
         imported = hou.Geometry()
         imported.loadFromFile(bgeo_path)
         assert len(imported.points()) == points and len(imported.prims()) == prims
 if uv_snapshot is not None:
  assert topology(loaded)==original_topology and corner_snapshot(loaded)==uv_snapshot
  assert topology(imported)==original_topology and corner_snapshot(imported)==uv_snapshot
  uv_summary['hip_bgeo_topology_positions_uv_equal']=True
  uv_summary['named_bgeo_attribute_checks'] = dict((name, attributes[name]) for name in ('sop_to_obj', 'obj_to_bgeo', 'sop_to_bgeo'))
 report={'version':hou.applicationVersionString(),'python':sys.version.split()[0],'points':points,'primitives':prims,'bounds':bounds,'node_types':[i['type'] for i in graph['nodes']],'node_count':len(nodes),'connection_count':len(graph['connections']),'normal_attribute':bool(loaded.findVertexAttrib('N') or loaded.findPointAttrib('N')),'existing_sentinel_preserved':True,'own_hip_reloaded':True,'own_bgeo_reloaded':True,'own_obj_reloaded':False,'obj_derived_bgeo_reloaded':True,'obj_diagnostic_route':'obj_converter_named_bgeo','real_gui':False,'uv':uv_summary,'files':{}}
 for name in os.listdir(out):
  path=os.path.join(out,name);report['files'][name]={'bytes':os.path.getsize(path),'sha256':hashlib.sha256(open(path,'rb').read()).hexdigest()}
 assert len(report['files'])==3 and sum(v['bytes'] for v in report['files'].values())<8000000
 with open(os.path.join(out,'RESULT.json'),'w') as f:json.dump(report,f,indent=2)
 from named_bgeo_proof import record
 record(cwd)
 print(json.dumps({'success':True,'points':points,'primitives':prims}))
if __name__=='__main__':main()
