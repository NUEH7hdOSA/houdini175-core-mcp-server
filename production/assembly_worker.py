"""assembly_job worker: verified parts (optionally skinned to one rig) in a NEW Core session, saved, reopened, compared."""
import os,sys,json,hashlib
import hou
from pregeometry_python import verify_before_geometry
from worker_boundary import validate_working_directory
from file_security import check_path
BASE=os.path.dirname(os.path.abspath(__file__))
MORPH_FACE_CHECKS=600000
def _fingerprint(path):
 with open(path,'rb') as handle:data=handle.read()
 return {'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
def _build_part(parent,part,folder_name,obj_name=None,morph_filter=None):
 obj=parent.createNode('geo',obj_name or 'part_'+part['id'],run_init_scripts=False)
 obj.parmTuple('t').set(part['translate']);obj.parmTuple('r').set(part['rotate']);obj.parm('scale').set(part['scale'])
 load=obj.createNode('file','load')
 load.parm('file').set('$HIP/%s/%s.bgeo.sc'%(part.get('folder',folder_name),part['id']))
 last=load
 if part['names'] or part.get('groups'):
  keep=obj.createNode('blast','keep_names');keep.setFirstInput(last)
  keep.parm('group').set(' '.join(['@name=%s'%n for n in part['names']]+list(part.get('groups',[]))));keep.parm('grouptype').set('prims');keep.parm('negate').set(1)
  last=keep
 source=last;pack=None;blend=None
 if part.get('morphs'):
  from assembly_morphs import morph_names,build_morphs
  geo=_cook(last,'part '+part['id'])
  attributes=[(a.name(),a.size(),a.dataType()==hou.attribData.Float) for a in geo.pointAttribs()]
  try:pairs=morph_names(part['morphs'],attributes)
  except ValueError as error:raise ValueError('part %s morphs: %s'%(part['id'],error))
  if morph_filter is not None:pairs=morph_filter(geo,pairs)
  if pairs:blend=build_morphs(obj,last,pairs,part['morphs']['kind']);last=blend
  part['morph_pairs']=pairs
 if part['skin']:
  from assembly_rig import renew_capture,CALIBRATION
  pack=renew_capture(obj,last,'/obj/Rig/%s/regions'%CALIBRATION)
  deform=obj.createNode('bonedeform','skin');deform.setFirstInput(pack);last=deform
 last.setDisplayFlag(True);last.setRenderFlag(True)
 return obj,source,last,pack,blend
def _existing_unchanged(existing,skeleton,bones):
 from assembly_rig import skeleton_rolls,_bone_world
 rolls,_=skeleton_rolls(existing);worst=0.
 for bone,used in zip(existing,skeleton):
  if bone!=used:raise ValueError('bone %s changed when the chains were added'%bone['id'])
  node=bones[bone['id']];parent=[n for n in node.inputs() if n is not None]
  if (parent[0].name() if parent else None)!=bone['parent']:raise ValueError('bone %s has another parent after the chains were added'%bone['id'])
  target=_bone_world(hou,dict(bone,axes=rolls[bone['id']]) if bone['id'] in rolls else bone)
  worst=max(worst,max(abs(a-b) for a,b in zip(node.worldTransform().asTuple(),target.asTuple())))
 if worst>1e-5:raise ValueError('existing bones moved by %.6g when the chains were added'%worst)
 return {'bones':len(existing),'names_parents_unchanged':True,'world_max_difference':worst}
def _cook(node,label):
 node.cook(force=True)
 if node.errors():raise ValueError('%s could not cook: %s'%(label,' '.join(node.errors())[:300]))
 return node.geometry()
def _measure(spec,nodes,bones,regions,from_regions=False):
 from assembly_spec import geometry_digest
 from assembly_rig import weights,deform_error,capture_regions,capture_change,region_names,REST_TOLERANCE
 parts={}
 for part in spec['parts']:
  obj,source,last,pack,blend=nodes[part['id']]
  if part.get('groups'):
   loaded=_cook(obj.node('load'),'part '+part['id'])
   absent=sorted(g for g in part['groups'] if loaded.findPrimGroup(g) is None or not loaded.findPrimGroup(g).prims())
   if absent:raise ValueError('part %s has no primitive group %s'%(part['id'],', '.join(absent[:8])))
  geo=_cook(source,'part '+part['id'])
  digest=geometry_digest(geo)
  if digest['points']>part['max_points']:raise ValueError('part %s has %d points, more than max_points %d'%(part['id'],digest['points'],part['max_points']))
  if part['names']:
   found=set(geo.primStringAttribValues('name')) if geo.findPrimAttrib('name') else set()
   absent=sorted(set(part['names'])-found)
   if absent:raise ValueError('part %s has no primitives named %s'%(part['id'],', '.join(absent[:8])))
  if blend is not None:
   digest['morphs']=_check_morphs(part,geo,blend)
  if part['skin']:
   own=capture_regions(geo)
   if [r[0] for r in own]!=[r[0] for r in regions]:raise ValueError('part %s has different capture regions from the first skinned part'%part['id'])
   pairs,summary=weights(geo,len(regions))
   digest['weights']=summary
   packed=_cook(pack,'renewed capture of '+part['id'])
   renewed=capture_regions(packed)
   if [r[0] for r in renewed]!=[r[0] for r in regions]:raise ValueError('part %s: the renewed capture names other regions'%part['id'])
   if weights(packed,len(renewed))[1]['pairs_sha256']!=summary['pairs_sha256']:raise ValueError('part %s: renewing the capture transforms changed the weights'%part['id'])
   digest['weights_unchanged']=True
   digest['original_capture_rest_error']=deform_error(geo,geo,pairs,capture_change(hou,own,renewed))
   if from_regions and digest['original_capture_rest_error']>REST_TOLERANCE:raise ValueError('part %s: the bones placed from its capture regions miss its capture transforms by %.6g m; without a skeleton file only capture regions left at their defaults can be used; give a skeleton file'%(part['id'],digest['original_capture_rest_error']))
   digest['rest_max_error']=deform_error(geo,_cook(last,'skin of '+part['id']))
   if digest['rest_max_error']>REST_TOLERANCE:raise ValueError('part %s moves in the rest pose by %.6g m after its capture transforms were renewed'%(part['id'],digest['rest_max_error']))
  parts[part['id']]=digest
 return parts
def _check_morphs(part,geo,blend):
 from assembly_morphs import morph_error,TOLERANCE
 base=geo.pointFloatAttribValues('P');out=[]
 for index,(name,attribute) in enumerate(part['morph_pairs']):
  values=geo.pointFloatAttribValues(attribute)
  blend.parm('blend%d'%(index+1)).set(1.)
  try:shaped=_cook(blend,'morph %s of %s'%(name,part['id'])).pointFloatAttribValues('P')
  finally:blend.parm('blend%d'%(index+1)).set(0.)
  if len(shaped)!=len(base):raise ValueError('part %s morph %s changed the point count'%(part['id'],name))
  error=morph_error(base,shaped,values,part['morphs']['kind'])
  if error>TOLERANCE:raise ValueError('part %s morph %s differs from its attribute %s by %.6g m'%(part['id'],name,attribute,error))
  largest=max([sum((shaped[i+k]-base[i+k])**2 for k in range(3))**.5 for i in range(0,len(base),3)] or [0.])
  out.append({'name':name,'attribute':attribute,'max_error':error,'max_offset':largest})
 rest=_cook(blend,'morphs of '+part['id']).pointFloatAttribValues('P')
 if max([abs(a-b) for a,b in zip(rest,base)] or [0.])>TOLERANCE:raise ValueError('part %s moves with every morph weight 0'%part['id'])
 return out
def _morph_faces(part,geo):
 """Do faces turn over when the morphs are used alone, in pairs or all together?"""
 from cloth_report import triples
 from rigid_fit import sub
 from shape_keys import combination_report
 if any(prim.type()!=hou.primType.Polygon for prim in geo.prims()):return None
 faces=[[v.point().number() for v in prim.vertices()] for prim in geo.prims()]
 points=triples(geo.pointFloatAttribValues('P'));shapes=[]
 for name,attribute in part['morph_pairs']:
  offsets=triples(geo.pointFloatAttribValues(attribute))
  shapes.append((name,offsets if part['morphs']['kind']=='delta' else [sub(q,p) for p,q in zip(points,offsets)]))
 return combination_report(faces,points,shapes,MORPH_FACE_CHECKS)
def _name_counts(geo):
 counts={}
 values=geo.primStringAttribValues('name') if geo.findPrimAttrib('name') else ['']*len(geo.iterPrims())
 for value in values:counts[value]=counts.get(value,0)+1
 return counts
def _variants(spec,nodes,reopened=False):
 from assembly_variants import resolve,referenced_names,expected_prims,build_variant
 counts=dict((p['id'],_name_counts(_cook(nodes[p['id']][1],'part '+p['id']))) for p in spec['parts'])
 for part,names in referenced_names(spec['variant_requests'],spec['variant_rules']).items():
  absent=sorted(n for n in names if n not in counts[part])
  if absent:raise ValueError('variants name primitives that part %s does not have: %s'%(part,', '.join(absent[:8])))
 present=dict((k,set(v)) for k,v in counts.items())
 resolved=resolve(spec['variant_requests'],spec['variant_rules'],present)
 for variant in resolved:
  for part,(mode,names) in list(variant['parts'].items()):
   if mode=='all' and set(counts[part])<=set(names):del variant['parts'][part]
 out=[]
 for variant in resolved:
  if not variant['parts']:raise ValueError('variant %s shows nothing after the rules'%variant['id'])
  if reopened:
   obj=hou.node('/obj/variant_'+variant['id']);merge=obj.node('variant') if obj else None
   if merge is None:raise ValueError('variant %s missing after reopening'%variant['id'])
  else:
   obj,merge=build_variant(hou,variant,dict((k,nodes[k][2]) for k in variant['parts']))
  geo=_cook(merge,'variant '+variant['id'])
  expected=expected_prims(variant['parts'],counts)
  prims=len(geo.iterPrims())
  if prims!=expected:raise ValueError('variant %s has %d primitives, the visible parts have %d'%(variant['id'],prims,expected))
  out.append({'id':variant['id'],'points':len(geo.iterPoints()),'primitives':prims,'rules_applied':variant['rules_applied'],
              'visible':dict((k,{'mode':m,'names':n}) for k,(m,n) in variant['parts'].items())})
 return out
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
   obj,source,last,pack,blend=nodes[part['id']]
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
 from job_stages import mark
 mark(cwd,'input_check')
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 folder=None
 from assembly_fbx import export_inputs
 if 'skeleton' in spec.get('rig',{}) or any('file' in p['source'] or 'file' in ((p.get('morphs') or {}).get('from') or {}) for p in spec['parts']) or ('export' in spec and export_inputs(spec)):
  from file_io import import_dir
  folder=import_dir()
 copied=copy_parts(spec,out,os.path.dirname(cwd),folder)
 from assembly_morph_source import apply_sources
 morphs_from=apply_sources(hou,spec,out,FOLDER,folder)
 parametric=None
 if 'parametric' in spec.get('rig',{}):
  from assembly_parametric import plan,refit_parts
  old_bones=skeleton_bones(spec,folder,{})
  new_bones,maps,parametric=plan(old_bones,spec['rig']['parametric'])
  parametric['parts']=refit_parts(hou,spec,out,FOLDER,maps,old_bones)
 hou.hipFile.clear(suppress_save_prompt=True)
 hou.hscript('set -g HIP = "%s"' % out.replace('\\','/'))
 added,chain_reports,existing=[],None,None
 aligned=None
 if 'rig' in spec:
  from assembly_regions import align_parts
  aligned=align_parts(hou,spec,out,FOLDER)
 if 'add_chains' in spec.get('rig',{}):
  from assembly_chains import chain_bones,apply_chains,FOLDER as CHAINS
  existing=skeleton_bones(spec,folder,{})
  added=chain_bones(existing,spec['rig']['add_chains'])
  chain_reports=apply_chains(hou,spec,existing,added,out,FOLDER,folder)
  for part in spec['parts']:
   if part['skin']:part['folder']=CHAINS
 mark(cwd,'assembly')
 rig_net=hou.node('/obj').createNode('subnet','Rig') if 'rig' in spec else None
 nodes={}
 for part in spec['parts']:
  nodes[part['id']]=_build_part(rig_net if part['skin'] else hou.node('/obj'),part,FOLDER)
 bones,regions,skeleton={},None,None
 if rig_net is not None:
  from assembly_rig import capture_regions,build_bones,build_calibration,region_bone_distance,skeleton_from_regions
  first=[p for p in spec['parts'] if p['skin']][0]
  first_geo=_cook(nodes[first['id']][1],'part '+first['id'])
  regions=capture_regions(first_geo)
  unit_info={}
  skeleton=skeleton_bones(spec,folder,unit_info) or skeleton_from_regions(hou,rig_net,regions)
  if parametric is not None:skeleton=new_bones
  if added:skeleton=skeleton+added
  bones,basis=build_bones(hou,rig_net,skeleton,regions,spec['rig'].get('basis'))
  if parametric is not None:
   from assembly_parametric import frame_checks
   parametric['frames']=frame_checks(hou,skeleton,bones)
  if existing is not None:existing_report=_existing_unchanged(existing,skeleton,bones)
  distance=region_bone_distance(skeleton,regions,hou)
  if 'skeleton' in spec['rig'] and distance[0]>max(distance[2],.01)+.01:raise ValueError('the capture region of bone %s lies %.6g m from that bone (length %.6g m): the skeleton does not fit the geometry (check its positions and unit: rig.unit or a top-level "unit" in the skeleton file)'%(distance[1],distance[0],distance[2]))
  from assembly_rig import region_paths
  build_calibration(hou,rig_net,region_paths(first_geo))
 from_regions=rig_net is not None and 'skeleton' not in spec['rig']
 parts=_measure(spec,nodes,bones,regions,from_regions)
 from assembly_spec import MAX_SCENE_POINTS
 if sum(d['points'] for d in parts.values())>MAX_SCENE_POINTS:raise ValueError('scene exceeds %d points'%MAX_SCENE_POINTS)
 pose=_test_pose(spec,nodes,bones,regions) if rig_net is not None else None
 variants=_variants(spec,nodes) if 'variants' in spec else None
 hip=os.path.join(out,'assembly.hip')
 hou.hipFile.save(hip.replace('\\','/'))
 mark(cwd,'reopen')
 hou.hipFile.clear(suppress_save_prompt=True)
 hou.hipFile.load(hip.replace('\\','/'),suppress_save_prompt=True,ignore_load_warnings=True)
 reopened_nodes,transforms={},{}
 for part in spec['parts']:
  base='/obj/Rig/part_' if part['skin'] else '/obj/part_'
  obj=hou.node(base+part['id'])
  if obj is None:raise ValueError('part %s missing after reopening'%part['id'])
  source=obj.node('keep_names') or obj.node('load')
  reopened_nodes[part['id']]=(obj,source,obj.displayNode(),obj.node('capture_pack'),obj.node('morphs'))
  t=[round(v,6) for v in obj.parmTuple('t').eval()];r=[round(v,6) for v in obj.parmTuple('r').eval()]
  transforms[part['id']]={'translate':t,'rotate':r,'scale':obj.parm('scale').eval()}
  if t!=[round(v,6) for v in part['translate']] or r!=[round(v,6) for v in part['rotate']] or abs(obj.parm('scale').eval()-part['scale'])>1e-9:
   raise ValueError('part %s transform changed after reopening'%part['id'])
 reopened_bones=dict((b['id'],hou.node('/obj/Rig/'+b['id'])) for b in skeleton) if skeleton else {}
 if skeleton and any(n is None for n in reopened_bones.values()):raise ValueError('bones missing after reopening')
 reopened=_measure(spec,reopened_nodes,reopened_bones,regions,from_regions)
 if reopened!=parts:raise ValueError('reopened parts differ from the saved scene')
 if variants is not None and _variants(spec,reopened_nodes,True)!=variants:raise ValueError('reopened variants differ from the saved scene')
 final={}
 for part in spec['parts']:
  if part['final_check']:
   from final_scale import measure_geometry
   final[part['id']]={'final_check':measure_geometry(_cook(reopened_nodes[part['id']][1],'part '+part['id']),part['final_check'])}
 for part in spec['parts']:
  if part.get('morph_pairs'):final.setdefault(part['id'],{})['morph_faces']=_morph_faces(part,_cook(reopened_nodes[part['id']][1],'part '+part['id']))
 for pid,item in morphs_from.items():final.setdefault(pid,{})['morphs_from']=item
 exported=None
 if 'export' in spec:
  mark(cwd,'export')
  from assembly_fbx import export_assembly
  build=lambda parent,piece,name,keep:_build_part(parent,piece,FOLDER,name,keep)
  exported=export_assembly(hou,spec,reopened_nodes,reopened_bones,regions,out,build,_cook,variants,skeleton,folder)
 mark(cwd,'report')
 for part in spec['parts']:
  if part['names'] or part.get('groups'):final.setdefault(part['id'],{})['file_points']=len(_cook(reopened_nodes[part['id']][0].node('load'),'part '+part['id']).iterPoints())
 report={'own_hip_reloaded':True,'parts':[dict(dict(parts[p['id']],**final.get(p['id'],{})),id=p['id'],copy=c,reopened_transform=transforms[p['id']]) for p,c in zip(spec['parts'],copied)],
         'points':sum(d['points'] for d in parts.values()),'primitives':sum(d['primitives'] for d in parts.values()),
         'files':{'assembly.hip':_fingerprint(hip)},'worker_stdin_sha256':hashlib.sha256(raw.encode('utf-8') if not isinstance(raw,bytes) else raw).hexdigest()}
 if variants is not None:report['variants']=variants
 if exported is not None:report['export']=exported
 if skeleton:
  from assembly_rig import region_offsets
  report['rig']={'bones':len(skeleton),'captured_bones':len(regions),'test_pose':pose,
                 'bones_from':'skeleton_file' if 'skeleton' in spec['rig'] else 'capture_regions',
                 'renamed_bones':dict((b['name'],b['id']) for b in skeleton if b['name']!=b['id']),
                 'region_centre_max_offset':region_offsets(skeleton,regions,hou),
                 'region_centre_max_distance_to_bone':distance[0],'recaptured':True,
                 'weights_unchanged':all(parts[p['id']].get('weights_unchanged') for p in spec['parts'] if p['skin']),
                 'original_capture_rest_max_error':dict((p['id'],parts[p['id']]['original_capture_rest_error']) for p in spec['parts'] if p['skin'])}
  report['rig'].update(basis)
  if parametric is not None:report['rig']['parametric']=parametric
  if aligned is not None:
   from assembly_regions import FOLDER as ALIGNED
   for pid,item in aligned['parts'].items():
    if item['rewritten']:item['file']=_fingerprint(os.path.join(out,ALIGNED,pid+'.bgeo.sc'))
   report['rig']['aligned_regions']=aligned
  if existing is not None:
   report['rig'].update(added_bones=[{'name':b['name'],'id':b['id'],'parent':b['parent'],'chain':b['chain']} for b in added],
                        existing_bones=existing_report,chain_weights=chain_reports)
   from assembly_chains import FOLDER as CHAINS
   for pid,item in chain_reports.items():item['file']=_fingerprint(os.path.join(out,CHAINS,pid+'.bgeo.sc'))
  if 'skeleton' in spec['rig']:
   from skinned_files import kind
   report['rig']['skeleton']=_fingerprint(os.path.join(out,'rig','skeleton'+(kind(spec['rig']['skeleton']['file']) or '.json')))
   report['rig'].update(unit_info)
 if spec.get('export',{}).get('standalone_hip'):
  from assembly_standalone import write_standalone
  report['export']['standalone_hip'],alone=write_standalone(hou,spec,os.path.join(out,'export'),_cook)
  report['export']['files'][os.path.basename(alone)]=_fingerprint(alone)
 with open(os.path.join(out,'ASSEMBLY.json'),'w') as handle:json.dump(report,handle,indent=2)
if __name__=='__main__':main()
