"""assembly_job worker: verified parts (optionally skinned to one rig) in a NEW Core session, saved, reopened, compared."""
import os,sys,json,hashlib
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
def _fingerprint(path):
 with open(path,'rb') as handle:data=handle.read()
 return {'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
def _build_part(parent,part,folder_name):
 obj=parent.createNode('geo','part_'+part['id'],run_init_scripts=False)
 obj.parmTuple('t').set(part['translate']);obj.parmTuple('r').set(part['rotate']);obj.parm('scale').set(part['scale'])
 load=obj.createNode('file','load')
 load.parm('file').set('$HIP/%s/%s.bgeo.sc'%(folder_name,part['id']))
 last=load
 if part['names']:
  keep=obj.createNode('blast','keep_names');keep.setFirstInput(last)
  keep.parm('group').set(' '.join('@name=%s'%n for n in part['names']));keep.parm('grouptype').set('prims');keep.parm('negate').set(1)
  last=keep
 source=last
 if part['skin']:
  deform=obj.createNode('bonedeform','skin');deform.setFirstInput(last);last=deform
 last.setDisplayFlag(True);last.setRenderFlag(True)
 return obj,source,last
def _cook(node,label):
 node.cook(force=True)
 if node.errors():raise ValueError('%s could not cook: %s'%(label,' '.join(node.errors())[:300]))
 return node.geometry()
def _measure(spec,nodes,bones,regions):
 from assembly_spec import geometry_digest
 from assembly_rig import weights,deform_error
 parts={}
 for part in spec['parts']:
  obj,source,last=nodes[part['id']]
  geo=_cook(source,'part '+part['id'])
  digest=geometry_digest(geo)
  if digest['points']>part['max_points']:raise ValueError('part %s has %d points, more than max_points %d'%(part['id'],digest['points'],part['max_points']))
  if part['names']:
   found=set(geo.primStringAttribValues('name')) if geo.findPrimAttrib('name') else set()
   absent=sorted(set(part['names'])-found)
   if absent:raise ValueError('part %s has no primitives named %s'%(part['id'],', '.join(absent[:8])))
  if part['skin']:
   from assembly_rig import capture_regions
   if capture_regions(geo)!=regions:raise ValueError('part %s has different capture regions from the first skinned part'%part['id'])
   pairs,summary=weights(geo,len(regions))
   digest['weights']=summary
   digest['rest_max_error']=deform_error(geo,_cook(last,'skin of '+part['id']))
   if digest['rest_max_error']>1e-4:raise ValueError('part %s moves in the rest pose by %.6g m: the bones do not match its capture transforms (check the skeleton positions and unit, or leave the skeleton out to place bones from the capture regions)'%(part['id'],digest['rest_max_error']))
  parts[part['id']]=digest
 return parts
def _test_pose(spec,nodes,bones,regions):
 from assembly_rig import weights,deform_error,skin_matrices,POSE_TOLERANCE
 pose=spec['rig'].get('test_pose')
 if not pose:return None
 from assembly_spec import node_name
 if node_name(pose['bone']) not in bones:raise ValueError('test_pose bone %s is not a bone of the rig'%pose['bone'])
 rest=dict((name,node.worldTransform()) for name,node in bones.items())
 bone=bones[node_name(pose['bone'])];before=bone.parmTuple('r').eval()
 bone.parmTuple('r').set([a+b for a,b in zip(before,pose['rotate'])])
 try:
  matrices=skin_matrices(regions,rest,bones);result={}
  for part in spec['parts']:
   if not part['skin']:continue
   obj,source,last=nodes[part['id']]
   geo=_cook(source,'part '+part['id']);pairs,summary=weights(geo,len(regions))
   result[part['id']]=deform_error(geo,_cook(last,'skin of '+part['id']),pairs,matrices)
   if result[part['id']]>POSE_TOLERANCE:raise ValueError('part %s test pose differs from linear blend skinning by %.6g'%(part['id'],result[part['id']]))
 finally:
  bone.parmTuple('r').set(before)
 return {'bone':pose['bone'],'rotate':pose['rotate'],'max_error':result}
def main():
 raw=sys.stdin.read(32769)
 from assembly_spec import validate_assembly,copy_parts,FOLDER,skeleton_bones
 spec=validate_assembly(json.loads(raw))
 cwd=validate_working_directory(BASE,os.getcwd())
 verify_before_geometry(cwd,raw,hou)
 assert hou.applicationVersion()==(17,5,460)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 folder=None
 if 'skeleton' in spec.get('rig',{}) or any('file' in p['source'] for p in spec['parts']):
  from file_io import import_dir
  folder=import_dir()
 copied=copy_parts(spec,out,os.path.dirname(cwd),folder)
 hou.hipFile.clear(suppress_save_prompt=True)
 hou.hscript('set -g HIP = "%s"' % out.replace('\\','/'))
 rig_net=hou.node('/obj').createNode('subnet','Rig') if 'rig' in spec else None
 nodes={}
 for part in spec['parts']:
  nodes[part['id']]=_build_part(rig_net if part['skin'] else hou.node('/obj'),part,FOLDER)
 bones,regions,skeleton={},None,None
 if rig_net is not None:
  from assembly_rig import capture_regions,build_bones
  from assembly_rig import skeleton_from_regions
  first=[p for p in spec['parts'] if p['skin']][0]
  regions=capture_regions(_cook(nodes[first['id']][1],'part '+first['id']))
  skeleton=skeleton_bones(spec,folder) or skeleton_from_regions(hou,rig_net,regions)
  bones=build_bones(hou,rig_net,skeleton,regions)
 parts=_measure(spec,nodes,bones,regions)
 if sum(d['points'] for d in parts.values())>250000:raise ValueError('scene exceeds 250000 points')
 pose=_test_pose(spec,nodes,bones,regions) if rig_net is not None else None
 hip=os.path.join(out,'assembly.hip')
 hou.hipFile.save(hip.replace('\\','/'))
 hou.hipFile.clear(suppress_save_prompt=True)
 hou.hipFile.load(hip.replace('\\','/'),suppress_save_prompt=True,ignore_load_warnings=True)
 reopened_nodes,transforms={},{}
 for part in spec['parts']:
  base='/obj/Rig/part_' if part['skin'] else '/obj/part_'
  obj=hou.node(base+part['id'])
  if obj is None:raise ValueError('part %s missing after reopening'%part['id'])
  source=obj.node('keep_names') or obj.node('load')
  reopened_nodes[part['id']]=(obj,source,obj.displayNode())
  t=[round(v,6) for v in obj.parmTuple('t').eval()];r=[round(v,6) for v in obj.parmTuple('r').eval()]
  transforms[part['id']]={'translate':t,'rotate':r,'scale':obj.parm('scale').eval()}
  if t!=[round(v,6) for v in part['translate']] or r!=[round(v,6) for v in part['rotate']] or abs(obj.parm('scale').eval()-part['scale'])>1e-9:
   raise ValueError('part %s transform changed after reopening'%part['id'])
 reopened_bones=dict((b['id'],hou.node('/obj/Rig/'+b['id'])) for b in skeleton) if skeleton else {}
 if skeleton and any(n is None for n in reopened_bones.values()):raise ValueError('bones missing after reopening')
 reopened=_measure(spec,reopened_nodes,reopened_bones,regions)
 if reopened!=parts:raise ValueError('reopened parts differ from the saved scene')
 report={'own_hip_reloaded':True,'parts':[dict(parts[p['id']],id=p['id'],copy=c,reopened_transform=transforms[p['id']]) for p,c in zip(spec['parts'],copied)],
         'points':sum(d['points'] for d in parts.values()),'primitives':sum(d['primitives'] for d in parts.values()),
         'files':{'assembly.hip':_fingerprint(hip)},'worker_stdin_sha256':hashlib.sha256(raw.encode('utf-8') if not isinstance(raw,bytes) else raw).hexdigest()}
 if skeleton:
  from assembly_rig import region_offsets
  report['rig']={'bones':len(skeleton),'captured_bones':len(regions),'test_pose':pose,
                 'bones_from':'skeleton_file' if 'skeleton' in spec['rig'] else 'capture_regions',
                 'renamed_bones':dict((b['name'],b['id']) for b in skeleton if b['name']!=b['id']),
                 'region_centre_max_offset':region_offsets(skeleton,regions,hou)}
  if 'skeleton' in spec['rig']:report['rig']['skeleton']=_fingerprint(os.path.join(out,'rig','skeleton.json'))
 with open(os.path.join(out,'ASSEMBLY.json'),'w') as handle:json.dump(report,handle,indent=2)
if __name__=='__main__':main()
