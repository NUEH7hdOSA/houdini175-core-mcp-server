"""Exact literal graph vocabulary; Python 2.7 and 3 compatible, no Houdini imports."""
import re,math,copy
try:STRING=(basestring,)
except NameError:STRING=(str,)
PARAMS={
 'box':{'size':('v3',.005,20,[1.,1.,1.]),'center':('v3',-50,50,[0.,0.,0.])},
 'sphere':{'radius':('float',.005,5,.5),'center':('v3',-50,50,[0.,0.,0.]),'rows':('int',4,24,12),'cols':('int',6,32,24),'scale':('v3',.1,5,[1.,1.,1.])},
 'grid':{'size':('v2',.1,50,[10.,10.]),'rows':('int',2,64,16),'cols':('int',2,64,16)},
 'copyxform':{'count':('int',1,64,2),'translate':('v3',-50,50,[1.,0.,0.]),
              'rotate':('v3',-180,180,[0.,0.,0.]),'pivot':('v3',-50,50,[0.,0.,0.])},
 'xform':{'translate':('v3',-50,50,[0.,0.,0.]),'rotate':('v3',-180,180,[0.,0.,0.]),'scale':('v3',.1,5,[1.,1.,1.])},'merge':{},'normal':{'cusp_angle':('float',0,180,60.),'weighting':('enum',('uniform','angle','area'),None,'angle'),'reverse':('int',0,1,0)},'texture':{'scale':('v2',.1,8,[1.,1.]),'offset':('v2',-8,8,[0.,0.])},'uvunwrap':{'spacing':('float',.001,.1,.02)},
 'tube':{'radius':('v2',.005,5,[.5,.5]),'height':('float',.01,20,1.),'center':('v3',-50,50,[0.,0.,0.]),'rows':('int',2,32,2),'cols':('int',3,48,12),'caps':('int',0,1,1)},
 'mirror':{'origin':('v3',-50,50,[0.,0.,0.]),'dir':('v3',-1,1,[1.,0.,0.]),'consolidate':('int',0,1,0),'tolerance':('float',0,1,.0001),'keep_original':('int',0,1,1)},
 'subdivide':{'iterations':('int',1,3,1),'algorithm':('enum',('osdcc','osdloop','osdbilinear','houdini'),None,'osdcc'),'boundary':('enum',('none','edge','corner'),None,'corner'),'uv_interpolation':('enum',('none','corner','corner1','corner2','sharp','bilinear'),None,'corner1')},
 'color':{'color':('v3',0,1,[1.,1.,1.])},
 'polyextrude':{'distance':('float',-10,10,.25),'inset':('float',0,5,0.),'divisions':('int',1,8,1),'output_back':('int',0,1,0)}}
MAX_NODES=64;MAX_LINKS=96;MAX_NODE_POINTS=20000;MAX_TOTAL_POINTS=400000
PARAMS['noise_material']={'tint':('v3',0,1,[.8,.8,.8]),'frequency':('v2',.5,64,[8.,8.]),'turbulence':('int',1,6,3),'seed':('int',0,9999,0),
 'contrast':('float',0,1,.3),'weave':('int',0,32,0),'roughness':('float',0,1,.6),'metallic':('float',0,1,0.)}
GENERATORS=('box','sphere','grid','tube');ONE_INPUT=('xform','copyxform','normal','texture','uvunwrap','mirror','subdivide','color','polyextrude','noise_material')
# Curated standard Core 17.5 and Labs 17.5 SOPs: same literal rules, data-driven controls and costs.
from sop_catalog import CATALOG,check_params,project_points
for _kind in sorted(CATALOG):
 if _kind in PARAMS:raise RuntimeError('Catalog SOP collides with a hand-written SOP: '+_kind)
 PARAMS[_kind]=CATALOG[_kind]['params']
GENERATORS+=tuple(k for k in sorted(CATALOG) if CATALOG[k]['inputs']==0)
ONE_INPUT+=tuple(k for k in sorted(CATALOG) if CATALOG[k]['inputs']==1)
TWO_INPUT=tuple(k for k in sorted(CATALOG) if CATALOG[k]['inputs']==2)
THREE_INPUT=tuple(k for k in sorted(CATALOG) if CATALOG[k]['inputs']==3)
# Assets from the user's inspected HDA library (hda_library.py); parms are checked against its manifest.
USER_HDA={'asset':('text',96,r'^[A-Za-z_][A-Za-z0-9_.:]{0,95}$',''),'parms':('hdaparms',None,None,{}),'max_points':('int',1,20000,5000)}
USER_HDA_KINDS=('user_hda0','user_hda1','user_hda2')
PARAMS.update(user_hda0=USER_HDA,user_hda1=USER_HDA,user_hda2=USER_HDA)
GENERATORS+=('user_hda0',);ONE_INPUT+=('user_hda1',);TWO_INPUT+=('user_hda2',)
# Geometry files from the user's import folder (file_io.py); max_points is the declared budget.
from file_io import FILE as IMPORT_FILE
# file_import and job_output may declare up to MAX_IMPORT_POINTS when it only feeds keep_names / keep_groups, which bring it back
# under MAX_NODE_POINTS (their own declared max_points, checked after cook).
MAX_IMPORT_POINTS=300000
PARAMS['file_import']={'file':('text',96,IMPORT_FILE,''),'max_points':('int',1,MAX_IMPORT_POINTS,5000)}
PARAMS['alembic_import']={'file':('text',96,IMPORT_FILE,''),'frame':('int',1,240,1),'max_points':('int',1,20000,5000)}
from job_outputs import JOB as _JOB, SHA256 as _SHA256
PARAMS['job_output']={'format':('enum',('bgeo','obj'),None,'bgeo'),'part':('text',24,r'^$|^[a-z][a-z0-9_]{0,23}\Z',''),'job':('text',32,_JOB,''),'sha256':('text',64,_SHA256,''),'max_points':('int',1,MAX_IMPORT_POINTS,5000)}
GENERATORS+=('file_import','alembic_import','job_output')
DECLARED_KINDS=USER_HDA_KINDS+('file_import','alembic_import','job_output')
# Bounded Vellum cloth, soft bodies and grains (sim_spec.py): input 0 simulated, optional input 1 a static collider.
from sim_spec import SIM_KINDS,PARAMS as _SIM_PARAMS,MAX_COLLIDER_POINTS,MAX_SIMS,check_sim,output_points
PARAMS.update(_SIM_PARAMS)
# An accessory laid along a surface by a guide (surface_fit.py): inputs accessory, surface, guide.
from surface_fit import PARAMS as _FIT_PARAMS,KIND as FIT_KIND,check as check_fit
PARAMS.update(_FIT_PARAMS);THREE_INPUT+=(FIT_KIND,)
# Parts carried along by a light closed surface (shape_follow.py): inputs parts, surface at rest, surface moved.
from shape_follow import PARAMS as _FOLLOW_PARAMS,KIND as FOLLOW_KIND,check as check_follow,check_inputs as check_follow_inputs
PARAMS.update(_FOLLOW_PARAMS);THREE_INPUT+=(FOLLOW_KIND,)
# Sculpting: brush strokes, side copy, voxel shapes, fine relief and automatic uv (sculpt_spec.py).
from sculpt_spec import PARAMS as _SCULPT_PARAMS,KINDS as SCULPT_KINDS,INPUTS as _SCULPT_INPUTS,check as check_sculpt,output_points as sculpt_points
PARAMS.update(_SCULPT_PARAMS);ONE_INPUT+=tuple(k for k in SCULPT_KINDS if _SCULPT_INPUTS[k]==1);TWO_INPUT+=tuple(k for k in SCULPT_KINDS if _SCULPT_INPUTS[k]==2)
# A deformation kept as a difference and put on again at any strength (shape_keys.py).
from shape_keys import PARAMS as _SHAPE_PARAMS,KINDS as SHAPE_KINDS,APPLY as SHAPE_APPLY,check as check_shape
PARAMS.update(_SHAPE_PARAMS);TWO_INPUT+=('shape_save','shape_transfer','shape_compare')
# A quad base body from front, side and back pictures with normals drawn on them (turnaround_spec.py).
from turnaround_spec import PARAMS as _TURNAROUND_PARAMS,KIND as TURNAROUND_KIND,check as check_turnaround,points as turnaround_points
PARAMS.update(_TURNAROUND_PARAMS);GENERATORS+=(TURNAROUND_KIND,)
# The named parts of a model review as primitive groups or names (part_labels.py).
from part_labels import PARAMS as _LABEL_PARAMS,KINDS as LABEL_KINDS,check as check_labels
PARAMS.update(_LABEL_PARAMS);ONE_INPUT+=LABEL_KINDS
# Fewer polygons, still quads, with the same look (quad_reduce.py).
from quad_reduce import PARAMS as _REDUCE_PARAMS,KIND as REDUCE_KIND,check as check_reduce
PARAMS.update(_REDUCE_PARAMS);ONE_INPUT+=(REDUCE_KIND,)
PARAMS['attrib_vop']={'run_over':('enum',('point','primitive','vertex','detail'),None,'point'),'vop':('vopnet',None,None,{'nodes':[],'connections':[]})}
from input_errors import InputError, at, shown as _shown
def number(v,kind,lo,hi):
 if type(v) not in ((int,) if kind=='int' else (int,float)) or not lo<=v<=hi:
  raise ValueError('Bounded literal number required: needs %s from %s to %s, got %s'%('a whole number' if kind=='int' else 'a number',lo,hi,_shown(v)))
 return int(v) if kind=='int' else float(v)
def ident(v):return isinstance(v,STRING) and re.match(r'^[a-z][a-z0-9_]{0,23}\Z',v) is not None
def _param(kind,key,typ,lo,hi,value,params):
 if typ=='groupref':
  if not isinstance(value,STRING) or (value!='' and not ident(value)) or (value=='' and hi=='required'):raise ValueError('Group reference must name an upstream group node')
  return str(value)
 if typ=='text':
  if not isinstance(value,STRING) or not re.match(hi,value):raise ValueError('Text must be 1-32 plain characters matching %s, got %s'%(hi,_shown(value)))
  return str(value)
 if typ=='strokes':
  from sculpt_spec import check_strokes
  return check_strokes(value)
 if typ=='shapeweights':
  from shape_keys import check_weights
  return check_weights(value)
 if typ=='landmarks':
  from shape_transfer import check_landmarks
  return check_landmarks(value)
 if typ=='curvepoints':
  from sop_catalog import curve_points
  return curve_points(value,params.get('unit','m'))
 if typ=='hdaparms':
  from hda_library import check_hda_params
  return check_hda_params(value)
 if typ=='vopnet':
  from vop_graph import check_vop
  return check_vop(value)
 if typ=='vex':
  from vex_policy import check_vex
  return check_vex(value)
 if typ=='enum':
  if not isinstance(value,STRING) or value not in lo:raise ValueError('Approved menu token required: one of %s, got %s'%(', '.join(lo),_shown(value)))
  return str(value)
 if typ.startswith('v'):
  if type(value) is not list or len(value)!=int(typ[1:]):raise ValueError('Fixed vector required: a list of %s numbers from %s to %s'%(typ[1:],lo,hi))
  out=[]
  for i,x in enumerate(value):
   try:out.append(number(x,'float',lo,hi))
   except ValueError as error:raise InputError('[%d]'%i,str(error),allowed_min=lo,allowed_max=hi)
  return out
 try:return number(value,typ,lo,hi)
 except ValueError as error:raise InputError('',str(error),allowed_min=lo,allowed_max=hi)
def validate_graph(v,also_used=()):
 """also_used: ids of nodes another block of the request reads, so they need not feed the output."""
 if type(v) is not dict or set(v)!=set(('nodes','connections','output')):raise ValueError('Exact graph fields required')
 nodes=v['nodes'];links=v['connections']
 if type(nodes) is not list or not 1<=len(nodes)<=MAX_NODES:raise InputError('nodes','needs a list of 1 to %d nodes'%MAX_NODES,limit=MAX_NODES)
 if type(links) is not list or len(links)>MAX_LINKS:raise InputError('connections','needs a list of at most %d connections'%MAX_LINKS,limit=MAX_LINKS)
 result=[];indices={};incoming={};projected={}
 for index,item in enumerate(nodes):
  here='nodes[%d]'%index
  if type(item) is not dict or set(item)!=set(('id','type','params')):raise InputError(here,'a node needs exactly id, type and params')
  if not ident(item['id']):raise InputError(here+'.id','needs a lowercase id of 1-24 letters, digits or _ starting with a letter')
  if item['id'] in indices:raise InputError(here+'.id','id %s is used by an earlier node'%_shown(item['id']))
  if not isinstance(item['type'],STRING) or item['type'] not in PARAMS:raise InputError(here+'.type','unknown node type %s'%_shown(item['type']))
  if type(item['params']) is not dict:raise InputError(here+'.params','needs an object')
  name=item['id'];kind=item['type'];params=item['params'];spec=PARAMS[kind]
  where=dict(node=name,type=kind)
  if set(params)-set(spec):
   raise InputError(here+'.params','Unapproved parameter: %s does not take %s; allowed: %s'%(kind,', '.join(sorted(set(params)-set(spec))),', '.join(sorted(spec)) or 'none'),**where)
  normalized={}
  for key,(typ,lo,hi,default) in spec.items():
   value=params.get(key,copy.deepcopy(default))
   try:normalized[key]=_param(kind,key,typ,lo,hi,value,params)
   except ValueError as error:raise at(here+'.params.'+key,error,parameter=key,**where)
  try:
   if kind=='mirror' and sum(c*c for c in normalized['dir'])<1e-6:raise ValueError('Mirror direction must be nonzero')
   if kind in CATALOG:check_params(kind,normalized)
   if kind==FIT_KIND:check_fit(normalized)
   if kind==FOLLOW_KIND:check_follow(normalized)
   if kind in SCULPT_KINDS:check_sculpt(kind,normalized)
   if kind in SHAPE_KINDS:check_shape(kind,normalized)
   if kind==TURNAROUND_KIND:check_turnaround(normalized)
   if kind in LABEL_KINDS:check_labels(kind,normalized)
   if kind==REDUCE_KIND:check_reduce(normalized)
  except ValueError as error:raise at(here+'.params',error,**where)
  indices[name]=index;incoming[name]={};result.append({'id':name,'type':kind,'params':normalized})
 for number_,link in enumerate(links):
  here='connections[%d]'%number_
  if type(link) is not dict or set(link)!=set(('src','dst','input')) or not ident(link['src']) or not ident(link['dst']) or link['src'] not in indices or link['dst'] not in indices or indices[link['src']]>=indices[link['dst']] or type(link['input']) is not int:raise InputError(here,'Only forward in-job edges permitted: src and dst must be ids of nodes in this job, src listed before dst, input a whole number')
  kind=result[indices[link['dst']]]['type'];slot=link['input'];limit=7 if kind=='merge' else 2 if kind in THREE_INPUT+('sim_solver',) else 1 if kind in TWO_INPUT+SIM_KINDS+(SHAPE_APPLY,) else 0
  if kind in GENERATORS:raise InputError(here+'.dst','Invalid or duplicate input: %s (%s) takes no inputs'%(link['dst'],kind))
  if not 0<=slot<=limit or slot in incoming[link['dst']]:raise InputError(here+'.input','Invalid or duplicate input: %s (%s) takes inputs 0 to %d, each once'%(link['dst'],kind,limit))
  incoming[link['dst']][slot]=link['src']
 if not ident(v['output']) or v['output'] not in indices:raise InputError('output','Output node not in job: needs the id of a node in nodes')
 from vex_policy import check_vex_totals
 check_vex_totals({'nodes':result})
 check_group_refs(result,indices,incoming)
 check_prevpos(result,indices,incoming)
 check_loops(result,indices,incoming)
 check_volume_flow(result,indices,links,v['output'])
 for node in result:
  name=node['id'];kind=node['type'];p=node['params'];ins=incoming[name]
  here='nodes[%d]'%indices[name];where=dict(node=name,type=kind)
  if kind in ONE_INPUT and set(ins)!=set((0,)):raise InputError(here,'Exactly one input required by %s (%s)'%(name,kind),**where)
  if kind in TWO_INPUT and set(ins)!=set((0,1)):raise InputError(here,'Exactly two inputs required by %s (%s), on inputs 0 and 1'%(name,kind),**where)
  if kind in THREE_INPUT and set(ins)!=set((0,1,2)):raise InputError(here,'Exactly three inputs required by %s (%s), on inputs 0, 1 and 2'%(name,kind),**where)
  if kind=='merge' and (not ins or set(ins)!=set(range(len(ins)))):raise InputError(here,'Contiguous merge inputs required by %s, from input 0'%name,**where)
  if kind==SHAPE_APPLY and 0 not in ins:raise InputError(here,'%s (%s) needs the mesh to move on input 0; input 1 is an optional mesh with the saved shapes'%(name,kind),**where)
  if kind in SIM_KINDS:check_sim_inputs(here,name,kind,p,ins,projected,where)
  if kind==FOLLOW_KIND:
   try:check_follow_inputs(*[projected[ins[slot]] for slot in (0,1,2)])
   except ValueError as error:raise at(here,error,**where)
  if kind in SCULPT_KINDS:
   try:sculpted=sculpt_points(kind,p,dict((slot,projected[src]) for slot,src in ins.items()))
   except ValueError as error:raise at(here,error,**where)
  cost=sculpted if kind in SCULPT_KINDS else turnaround_points(p) if kind==TURNAROUND_KIND else project_points(kind,p,dict((slot,projected[src]) for slot,src in ins.items())) if kind in CATALOG else p['max_points'] if kind in DECLARED_KINDS else 8 if kind=='box' else p['rows']*p['cols'] if kind in ('grid','sphere','tube') else output_points(kind,projected[ins[0]],p) if kind in SIM_KINDS and 0 in ins else projected[ins[0]] if kind in (FIT_KIND,FOLLOW_KIND)+SHAPE_KINDS+LABEL_KINDS else sum(projected[src] for src in ins.values())
  if kind=='copyxform':cost *= p['count']
  if kind=='mirror':cost *= 2
  if kind=='subdivide':cost *= 4**p['iterations']
  if kind=='polyextrude':cost *= p['divisions']+1+p['output_back']
  if kind=='uvunwrap' and cost>2048:raise InputError(here,'UV unwrap point budget exceeded: %s projects %d input points, at most 2048'%(name,cost),projected_points=cost,limit=2048,**where)
  if kind in ('file_import','job_output') and cost>MAX_NODE_POINTS:
   from sop_catalog import SELECT_KINDS
   users=[n['type'] for n in result if name in incoming[n['id']].values()]
   if not users or any(t not in SELECT_KINDS for t in users):raise InputError(here,'A %s above %d points must feed only keep_names / keep_groups nodes (%s feeds %s)'%(kind,MAX_NODE_POINTS,name,', '.join(sorted(set(users))) or 'the output'),projected_points=cost,limit=MAX_NODE_POINTS,**where)
  elif cost>MAX_NODE_POINTS:raise InputError(here,'Projected point budget exceeded: %s (%s) projects %d points, at most %d per node'%(name,kind,cost,MAX_NODE_POINTS),projected_points=cost,limit=MAX_NODE_POINTS,**where)
  projected[name]=cost
 sims=[n['id'] for n in result if n['type'] in SIM_KINDS]
 if len(sims)>MAX_SIMS:raise InputError('nodes','At most %d simulation nodes per job; %s asks for %d'%(MAX_SIMS,', '.join(sims),len(sims)),limit=MAX_SIMS)
 if sum(projected.values())>MAX_TOTAL_POINTS:raise InputError('nodes','Total graph point budget exceeded: all nodes together project %d points, at most %d'%(sum(projected.values()),MAX_TOTAL_POINTS),projected_points=sum(projected.values()),limit=MAX_TOTAL_POINTS)
 seen=set();todo=[v['output']]+[n for n in also_used if n in indices]
 while todo:
  name=todo.pop()
  if name in seen:continue
  seen.add(name);todo.extend(incoming[name].values())
 if seen!=set(indices):raise InputError('nodes','Disconnected or unused nodes refused: %s do not feed the output'%', '.join(sorted(set(indices)-seen)))
 name_group_refs(result,indices)
 return {'nodes':result,'connections':copy.deepcopy(links),'output':v['output'],'projected_points':projected[v['output']],'node_points':dict(projected)}

def check_sim_inputs(here,name,kind,p,ins,projected,where):
 if 0 not in ins:raise InputError(here,'%s (%s) needs the geometry to simulate on input 0; input 1 is an optional static collider'%(name,kind),**where)
 if kind=='sim_solver' and 2 in ins:
  if not p['stretch_iterations']:raise InputError(here,'%s (sim_solver) has a rest shape on input 2 but stretch_iterations 0, so nothing would use it: set stretch_iterations (e.g. 10)'%name,**where)
  if projected[ins[2]]!=projected[ins[0]]:raise InputError(here,'%s (sim_solver) rest shape on input 2 needs the same points as input 0: it projects %d, input 0 %d'%(name,projected[ins[2]],projected[ins[0]]),**where)
 if kind=='sim_cloth' and p.get('attach_group') and 1 not in ins:raise InputError(here,'%s (sim_cloth) attach_group attaches points to the collider: connect one on input 1'%name,**where)
 if 1 in ins and projected[ins[1]]>MAX_COLLIDER_POINTS:
  raise InputError(here,'Collider point budget exceeded: %s collider projects %d points, at most %d'%(name,projected[ins[1]],MAX_COLLIDER_POINTS),projected_points=projected[ins[1]],limit=MAX_COLLIDER_POINTS,**where)
 try:check_sim(kind,p,projected[ins[0]],1 in ins)
 except ValueError as error:raise at(here,error,**where)

def upstream(name,incoming):
 seen=set();todo=list(incoming[name].values())
 while todo:
  node=todo.pop()
  if node not in seen:seen.add(node);todo.extend(incoming[node].values())
 return seen

def geometry_class(kind,side,slot=0):
 value=CATALOG.get(kind,{}).get(side,'mesh')
 return value[slot] if isinstance(value,tuple) else value

def check_volume_flow(result,indices,links,output):
 """Volumes and packed pieces stay between their producer and converter; every job returns polygons."""
 for link in links:
  if geometry_class(result[indices[link['src']]]['type'],'yields')!=geometry_class(result[indices[link['dst']]]['type'],'takes',link['input']):
   raise ValueError('Volume, heightfield, packed and polygon inputs cannot be mixed; use vdb_from_mesh/vdb_to_mesh, hf_create/hf_to_mesh, pack/unpack, metaball/meta_to_mesh, nurbs_*/nurbs_to_mesh and tetrahedralize/tet_surface')
 if geometry_class(result[indices[output]]['type'],'yields')!='mesh':raise ValueError('Job output must be polygons; end volumes with vdb_to_mesh, heightfields with hf_to_mesh, metaballs with meta_to_mesh, NURBS with nurbs_to_mesh, tetrahedra with tet_surface and packed pieces with unpack')

GROUP_REMOVERS=('group_delete','group_rename')
def makes_group(node):
 from sop_catalog import GROUP_MAKERS
 return node['type'] in GROUP_MAKERS and (node['type']!='ray' or node['params']['hit_group']==1)

def group_name(node):
 """The Houdini name of the group a group_* node makes: its group_name, else its id."""
 return node['params'].get('group_name') or node['id']

def check_group_refs(result,indices,incoming):
 """A group name must come from an upstream group_* node, so it always exists when cooked: no group_delete or
 group_rename between the maker and the reader takes it away, and no two makers share a Houdini group name."""
 owners={}
 for node in result:
  if makes_group(node):
   name=group_name(node)
   if name in owners:raise InputError('nodes[%d].params.group_name'%indices[node['id']],'Group name %s is made by both %s and %s; give each group node its own group_name'%(name,owners[name],node['id']),node=node['id'],type=node['type'],parameter='group_name')
   owners[name]=node['id']
 for node in result:
  above=upstream(node['id'],incoming)
  for key,(typ,lo,hi,default) in PARAMS[node['type']].items():
   ref=node['params'][key] if typ=='groupref' else ''
   here='nodes[%d].params.%s'%(indices[node['id']],key)
   if ref and (ref not in indices or result[indices[ref]]['type'] not in lo or ref not in above):
    usable=[n['id'] for n in result if n['id'] in above and n['type'] in lo and (n['type']!='ray' or makes_group(n))]
    why=('no node has id %s'%ref if ref not in indices else '%s is a %s node, which makes no group'%(ref,result[indices[ref]]['type']) if result[indices[ref]]['type'] not in lo
         else '%s is not upstream of %s (connect it into the input chain of %s)'%(ref,node['id'],node['id']))
    raise InputError(here,'Group reference must name an upstream group node: %s needs the id of an upstream %s node; %s. Usable here: %s'%(key,'/'.join(lo),why,', '.join(usable) or 'none (add a %s node upstream)'%lo[0]),node=node['id'],type=node['type'],parameter=key)
   if ref and result[indices[ref]]['type']=='ray' and not makes_group(result[indices[ref]]):
    raise InputError(here,'Group reference %s is a ray node without hit_group 1, so it makes no group'%ref,node=node['id'],type=node['type'],parameter=key)
   source=incoming[node['id']].get(1)
   if ref and node['type']=='group_transfer' and (source is None or ref not in upstream(source,incoming)|set((source,))):
    raise InputError(here,'group_transfer copies a group of its input 1: %s must be upstream of input 1'%ref,node=node['id'],type=node['type'],parameter=key)
   for other in result:
    if ref and other['type'] in GROUP_REMOVERS and other['id'] in above and other['id']!=node['id'] and other['params']['group']==ref and ref in upstream(other['id'],incoming):
     raise InputError(here,'Group %s is %s by %s before %s reads it%s'%(ref,'deleted' if other['type']=='group_delete' else 'renamed',other['id'],node['id'],'' if other['type']=='group_delete' else '; refer to %s instead'%other['id']))

def name_group_refs(result,indices):
 """Swap every reference to a group_* node for the Houdini name of its group (after all graph checks)."""
 from sop_catalog import GROUP_MAKERS
 for node in result:
  for key,(typ,lo,hi,default) in PARAMS[node['type']].items():
   ref=node['params'][key] if typ=='groupref' else ''
   if ref and result[indices[ref]]['type'] in GROUP_MAKERS:node['params'][key]=group_name(result[indices[ref]])

def check_prevpos(result,indices,incoming):
 """Detangle with a prevpos name passes geometry through unchanged when the attribute is missing, so the
 attribute must come from an attribcopy (new_name prevpos) on the geometry reaching input 0."""
 for index,node in enumerate(result):
  if node['type'] not in ('detangle','detangle_collider') or 0 not in incoming[node['id']]:continue
  feed=incoming[node['id']][0];chain=upstream(feed,incoming)|set((feed,))
  if not any(result[indices[n]]['type']=='attribcopy' and result[indices[n]]['params']['new_name']=='prevpos' for n in chain):
   raise InputError('nodes[%d]'%index,'%s (%s) needs the point attribute prevpos on input 0: put an attribcopy with attribute P and new_name prevpos (input 1 = the collision-free shape) upstream of it'%(node['id'],node['type']),node=node['id'],type=node['type'])

LOOP_LINEAR_NATIVE=('xform','color','normal','polyextrude','mirror','subdivide','copyxform','merge')
LOOP_STEADY_NATIVE=('xform','color')
def check_loops(result,indices,incoming):
 """loop_begin and loop_end name each other; the body between them only reads the loop and only feeds it,
 holds nodes whose cost is linear in their input (feedback bodies: one input and no growth), and
 holds no other loop, so the projection of the whole input bounds every piece and every iteration."""
 kind=lambda n:result[indices[n]]['type'];params=lambda n:result[indices[n]]['params'];consumers={}
 for name,ins in incoming.items():
  for src in ins.values():consumers.setdefault(src,set()).add(name)
 for node in result:
  if node['type']=='loop_end' and params(node['params']['begin'])['end']!=node['id']:raise ValueError('loop_begin and loop_end must name each other')
  if node['type']!='loop_begin':continue
  b=node['id'];e=node['params']['end'];mode=node['params']['mode']
  if e not in indices or kind(e)!='loop_end' or params(e)['begin']!=b:raise ValueError('loop_begin and loop_end must name each other')
  if params(e)['mode']!=mode:raise ValueError('loop_begin and loop_end must use the same mode')
  down=set();todo=[b]
  while todo:
   for c in consumers.get(todo.pop(),()):
    if c not in down:down.add(c);todo.append(c)
  if e not in down:raise ValueError('loop_end must be downstream of its loop_begin')
  body=(down&upstream(e,incoming))-set((e,));inside=body|set((b,))
  if not consumers.get(b,set())<=body|set((e,)):raise ValueError('Loop body nodes may only feed the loop')
  for n in body:
   rule=CATALOG.get(kind(n),{}).get('cost',('',))
   linear=kind(n) in LOOP_LINEAR_NATIVE or (kind(n) not in ('loop_begin','loop_end') and rule[0] in ('scale','scale_param'))
   steady=kind(n) in LOOP_STEADY_NATIVE or (rule==('scale',1) and CATALOG[kind(n)]['inputs']==1)
   if not linear:raise ValueError('Loop body nodes must be nodes whose size follows their input; '+kind(n)+' is not')
   if mode=='feedback' and not steady:raise ValueError('Feedback loop bodies only take one-input nodes that keep the point count; '+kind(n)+' does not')
   if not set(incoming[n].values())<=inside or not consumers.get(n,set())<=body|set((e,)):raise ValueError('Loop body nodes may only read and feed the loop')
  if mode=='piece' and not any(kind(u)=='connectivity' and params(u)['by']=='prim' for u in upstream(b,incoming)):
   raise ValueError("Piece loops need an upstream connectivity node with by 'prim'")

def validate_sop_request(arguments):
    """The output choice belongs to the request; the SOP graph keeps its existing vocabulary."""
    if not isinstance(arguments, dict):
        raise ValueError('Expected a SOP graph request')
    graph = arguments.copy()
    delivery = graph.pop('delivery', 'hip_bgeo_obj')
    if delivery not in ('hip_bgeo_obj', 'hip_bgeo', 'hip_bgeo_glb'):
        raise ValueError('Unsupported SOP delivery')
    render = graph.pop('render', None)
    scene = graph.pop('scene', None)
    materials = graph.pop('materials', None)
    output_material = graph.pop('output_material', '')
    textures = graph.pop('textures', None)
    surface = graph.pop('surface', None)
    animation = graph.pop('animation', None)
    node_ops = graph.pop('node_ops', None)
    make_hda = graph.pop('make_hda', None)
    exports = graph.pop('exports', None)
    wedge = graph.pop('wedge', None)
    rig = graph.pop('rig', None)
    final_check = graph.pop('final_check', None)
    bake = graph.pop('bake', None)
    paint = graph.pop('paint', None)
    from bake_spec import node_ids, validate_bake
    from turnaround_spec import node_ids as paint_ids, validate_paint, TEXTURE as PAINTED
    result = validate_graph(graph, node_ids(bake) + paint_ids(paint))
    incoming = dict((n['id'], {}) for n in result['nodes'])
    for link in result['connections']:
        incoming[link['dst']][link['input']] = link['src']
    from hda_library import validate_hda_nodes
    used = validate_hda_nodes(result, incoming)
    if paint is not None:
        result['paint'] = validate_paint(paint, result, geometry_class)
    from file_io import validate_imports
    imports = validate_imports(result)
    if imports:
        result['imports'] = imports
    if used:
        result['user_hdas'] = used
    ids = ()
    texture_ids = ()
    if textures is not None:
        from cop_spec import validate_textures
        result['textures'] = validate_textures(textures)
        texture_ids = tuple(result['textures']['outputs'])
    if bake is not None:
        from bake_spec import PREFIX, texture_ids as bake_ids
        result['bake'] = validate_bake(bake, result, geometry_class)
        if any(t.startswith(PREFIX) for t in texture_ids):
            raise ValueError('textures outputs may not be named %s* in a job with bake' % PREFIX)
        texture_ids += bake_ids(result['bake'])
    if paint is not None:
        if PAINTED in texture_ids:
            raise ValueError('textures outputs may not be named %s in a job with paint' % PAINTED)
        texture_ids += (PAINTED,)
    if surface is not None:
        from surface_spec import MATERIAL, compile_surface, surface_material, validate_surface
        if textures is not None:
            raise InputError('surface', 'cannot be combined with textures: it makes the textures graph itself')
        result['surface'] = validate_surface(surface, result.get('bake'))
        from cop_spec import validate_textures
        result['textures'] = validate_textures(compile_surface(result['surface']), True)
        texture_ids += tuple(result['textures']['outputs'])
        if result['surface']['apply']:
            if materials is not None or output_material != '':
                raise InputError('surface.apply', '1 makes the output material itself: leave out materials and output_material')
            materials, output_material = [surface_material()], MATERIAL
    if result.get('textures'):
        from cop_image import check_images
        more = check_images(result)
        if more:
            result['imports'] = list(result.get('imports') or []) + [n for n in more if n not in (result.get('imports') or [])]
        if bake is not None and result['textures']['resolution'] != result['bake']['resolution'] and any(
                n['type'] == 'cop_image' and n['params']['file'].startswith('bake/') and not n['params']['job'] for n in result['textures']['nodes']):
            raise ValueError('The textures or surface resolution must equal bake.resolution when it reads this job\'s bake maps')
    if materials is not None:
        from material_spec import validate_materials
        from cop_spec import output_format
        linear = [t for t in texture_ids if t in ((result.get('textures') or {}).get('outputs') or ())
                  and output_format(result['textures'], t)[0] == 'linear']
        if bake is not None:
            from bake_spec import PREFIX, is_color
            linear += [PREFIX + m for m in result['bake']['maps'] if not is_color(m)]
        result['materials'] = validate_materials(materials, texture_ids, linear)
        ids = tuple(m['id'] for m in result['materials'])
    if output_material != '':
        from material_spec import material_ref
        result['output_material'] = material_ref(output_material, ids)
    if scene is not None:
        from scene_spec import validate_scene
        result['scene'] = validate_scene(scene, result, lambda kind: geometry_class(kind, 'yields'), ids)
    if render is not None:
        from render_spec import validate_render
        result['render'] = validate_render(render)
        from render_spec import map_import
        if map_import(result['render']):
            imports = list(result.get('imports') or [])
            if map_import(result['render']) not in imports:
                imports.append(map_import(result['render']))
            result['imports'] = imports
    if animation is not None:
        from anim_spec import validate_animation
        objects = tuple(o['id'] for o in result['scene']['objects']) if result.get('scene') else ()
        result['animation'] = validate_animation(animation, objects)
    if node_ops is not None:
        from node_ops import validate_node_ops
        result['node_ops'] = validate_node_ops(node_ops, result, geometry_class)
    if wedge is not None:
        from top_wedge import validate_wedge
        if (result.get('render') or {}).get('aovs'):
            raise ValueError('render.aovs cannot be combined with wedge')
        result['wedge'] = validate_wedge(wedge, result)
    if exports is not None:
        from file_export import validate_exports
        result['exports'] = validate_exports(exports, result, geometry_class)
    if rig is not None:
        from rig_spec import validate_rig
        result['rig'] = validate_rig(rig, result, geometry_class)
    if make_hda is not None:
        from make_hda import validate_make_hda
        result['make_hda'] = validate_make_hda(make_hda, result)
    if final_check is not None:
        from final_scale import validate_final
        result['final_check'] = validate_final(final_check)
    return result, delivery


def validate_call(name,args):
 if name=='sop_graph_job':return validate_sop_request(args)[0]
 if name=='textured_soil_job':
  from binding_contract import validate_binding
  return validate_binding(args)
 if name=='list_hip_files':
  if args!={}:raise ValueError('list_hip_files takes no arguments')
  return {}
 if name=='inspect_assembly':
  from assembly_inspect import validate as validate_inspection
  return validate_inspection(args)
 if name=='cloth_motion_job':
  from cloth_motion import validate as validate_cloth
  validate_cloth(args)
  return args
 if name=='water_job':
  from water import validate as validate_water
  validate_water(args)
  return args
 if name=='hip_rig_job':
  from hip_rig import validate as validate_rig_edit
  return validate_rig_edit(args)
 if name=='hip_edit_job':
  from hip_edit import validate_edit
  return validate_edit(args)
 if name=='hip_inspect_job':
  from hip_library import validate_inspect
  return validate_inspect(args)
 if name in ('hda_library_job','list_import_files'):
  if args!={}:raise ValueError('hda_library_job takes no arguments')
  return {}
 if name=='assembly_job':
  from assembly_spec import validate_assembly
  return validate_assembly(args)
 if name=='assembly_controls_job':
  from assembly_controls import validate
  return validate(args)
 if name=='cop2_soil_job':
  from material_pack import validate_material
  return validate_material(args)
 raise ValueError('Only bounded SOP graph or fixed COP2 recipe permitted')
