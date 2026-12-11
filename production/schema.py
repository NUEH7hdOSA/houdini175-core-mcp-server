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
 'xform':{'translate':('v3',-50,50,[0.,0.,0.]),'rotate':('v3',-180,180,[0.,0.,0.]),'scale':('v3',.1,5,[1.,1.,1.])},'merge':{},'normal':{},'texture':{'scale':('v2',.1,8,[1.,1.]),'offset':('v2',-8,8,[0.,0.])},'uvunwrap':{'spacing':('float',.001,.1,.02)},
 'tube':{'radius':('v2',.005,5,[.5,.5]),'height':('float',.01,20,1.),'center':('v3',-50,50,[0.,0.,0.]),'rows':('int',2,32,2),'cols':('int',3,48,12),'caps':('int',0,1,1)},
 'mirror':{'origin':('v3',-50,50,[0.,0.,0.]),'dir':('v3',-1,1,[1.,0.,0.]),'consolidate':('int',0,1,0)},
 'subdivide':{'iterations':('int',1,2,1)},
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
PARAMS['file_import']={'file':('text',96,IMPORT_FILE,''),'max_points':('int',1,20000,5000)}
PARAMS['alembic_import']={'file':('text',96,IMPORT_FILE,''),'frame':('int',1,240,1),'max_points':('int',1,20000,5000)}
GENERATORS+=('file_import','alembic_import')
DECLARED_KINDS=USER_HDA_KINDS+('file_import','alembic_import')
PARAMS['attrib_vop']={'run_over':('enum',('point','primitive','vertex','detail'),None,'point'),'vop':('vopnet',None,None,{'nodes':[],'connections':[]})}
def number(v,kind,lo,hi):
 if type(v) not in ((int,) if kind=='int' else (int,float)) or not lo<=v<=hi:raise ValueError('Bounded literal number required')
 return int(v) if kind=='int' else float(v)
def ident(v):return isinstance(v,STRING) and re.match(r'^[a-z][a-z0-9_]{0,23}\Z',v) is not None
def validate_graph(v):
 if type(v) is not dict or set(v)!=set(('nodes','connections','output')):raise ValueError('Exact graph fields required')
 nodes=v['nodes'];links=v['connections']
 if type(nodes) is not list or not 1<=len(nodes)<=MAX_NODES or type(links) is not list or len(links)>MAX_LINKS:raise ValueError('Graph limits exceeded')
 result=[];indices={};incoming={};projected={}
 for index,item in enumerate(nodes):
  if type(item) is not dict or set(item)!=set(('id','type','params')) or not ident(item['id']) or item['id'] in indices or not isinstance(item['type'],STRING) or item['type'] not in PARAMS or type(item['params']) is not dict:raise ValueError('Invalid node')
  name=item['id'];kind=item['type'];params=item['params'];spec=PARAMS[kind]
  if set(params)-set(spec):raise ValueError('Unapproved parameter')
  normalized={}
  for key,(typ,lo,hi,default) in spec.items():
   value=params.get(key,copy.deepcopy(default))
   if typ=='groupref':
    if not isinstance(value,STRING) or (value!='' and not ident(value)) or (value=='' and hi=='required'):raise ValueError('Group reference must name an upstream group node')
    normalized[key]=str(value)
   elif typ=='text':
    if not isinstance(value,STRING) or not re.match(hi,value):raise ValueError('Text must be 1-32 plain characters')
    normalized[key]=str(value)
   elif typ=='hdaparms':
    from hda_library import check_hda_params
    normalized[key]=check_hda_params(value)
   elif typ=='vopnet':
    from vop_graph import check_vop
    normalized[key]=check_vop(value)
   elif typ=='vex':
    from vex_policy import check_vex
    normalized[key]=check_vex(value)
   elif typ=='enum':
    if not isinstance(value,STRING) or value not in lo:raise ValueError('Approved menu token required')
    normalized[key]=str(value)
   elif typ.startswith('v'):
    if type(value) is not list or len(value)!=int(typ[1:]):raise ValueError('Fixed vector required')
    normalized[key]=[number(x,'float',lo,hi) for x in value]
   else:normalized[key]=number(value,typ,lo,hi)
  if kind=='mirror' and sum(c*c for c in normalized['dir'])<1e-6:raise ValueError('Mirror direction must be nonzero')
  if kind in CATALOG:check_params(kind,normalized)
  indices[name]=index;incoming[name]={};result.append({'id':name,'type':kind,'params':normalized})
 for link in links:
  if type(link) is not dict or set(link)!=set(('src','dst','input')) or not ident(link['src']) or not ident(link['dst']) or link['src'] not in indices or link['dst'] not in indices or indices[link['src']]>=indices[link['dst']] or type(link['input']) is not int:raise ValueError('Only forward in-job edges permitted')
  kind=result[indices[link['dst']]]['type'];slot=link['input'];limit=7 if kind=='merge' else 2 if kind in THREE_INPUT else 1 if kind in TWO_INPUT else 0
  if kind in GENERATORS or not 0<=slot<=limit or slot in incoming[link['dst']]:raise ValueError('Invalid or duplicate input')
  incoming[link['dst']][slot]=link['src']
 if not ident(v['output']) or v['output'] not in indices:raise ValueError('Output node not in job')
 from vex_policy import check_vex_totals
 check_vex_totals({'nodes':result})
 check_group_refs(result,indices,incoming)
 check_loops(result,indices,incoming)
 check_volume_flow(result,indices,links,v['output'])
 for node in result:
  name=node['id'];kind=node['type'];p=node['params'];ins=incoming[name]
  if kind in ONE_INPUT and set(ins)!=set((0,)):raise ValueError('Exactly one input required')
  if kind in TWO_INPUT and set(ins)!=set((0,1)):raise ValueError('Exactly two inputs required')
  if kind in THREE_INPUT and set(ins)!=set((0,1,2)):raise ValueError('Exactly three inputs required')
  if kind=='merge' and (not ins or set(ins)!=set(range(len(ins)))):raise ValueError('Contiguous merge inputs required')
  cost=project_points(kind,p,dict((slot,projected[src]) for slot,src in ins.items())) if kind in CATALOG else p['max_points'] if kind in DECLARED_KINDS else 8 if kind=='box' else p['rows']*p['cols'] if kind in ('grid','sphere','tube') else sum(projected[src] for src in ins.values())
  if kind=='copyxform':cost *= p['count']
  if kind=='mirror':cost *= 2
  if kind=='subdivide':cost *= 4**p['iterations']
  if kind=='polyextrude':cost *= p['divisions']+1+p['output_back']
  if kind=='uvunwrap' and cost>2048:raise ValueError('UV unwrap point budget exceeded')
  if cost>MAX_NODE_POINTS:raise ValueError('Projected point budget exceeded')
  projected[name]=cost
 if sum(projected.values())>MAX_TOTAL_POINTS:raise ValueError('Total graph point budget exceeded')
 seen=set();todo=[v['output']]
 while todo:
  name=todo.pop()
  if name in seen:continue
  seen.add(name);todo.extend(incoming[name].values())
 if seen!=set(indices):raise ValueError('Disconnected or unused nodes refused')
 return {'nodes':result,'connections':copy.deepcopy(links),'output':v['output'],'projected_points':projected[v['output']],'node_points':dict(projected)}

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

def check_group_refs(result,indices,incoming):
 """A group name must come from an upstream group_* node, so it always exists when cooked."""
 for node in result:
  for key,(typ,lo,hi,default) in PARAMS[node['type']].items():
   ref=node['params'][key] if typ=='groupref' else ''
   if ref and (ref not in indices or result[indices[ref]]['type'] not in lo or ref not in upstream(node['id'],incoming)):
    raise ValueError('Group reference must name an upstream group node')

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
    animation = graph.pop('animation', None)
    node_ops = graph.pop('node_ops', None)
    make_hda = graph.pop('make_hda', None)
    exports = graph.pop('exports', None)
    wedge = graph.pop('wedge', None)
    rig = graph.pop('rig', None)
    result = validate_graph(graph)
    incoming = dict((n['id'], {}) for n in result['nodes'])
    for link in result['connections']:
        incoming[link['dst']][link['input']] = link['src']
    from hda_library import validate_hda_nodes
    used = validate_hda_nodes(result, incoming)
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
    if materials is not None:
        from material_spec import validate_materials
        result['materials'] = validate_materials(materials, texture_ids)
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
    if animation is not None:
        from anim_spec import validate_animation
        objects = tuple(o['id'] for o in result['scene']['objects']) if result.get('scene') else ()
        result['animation'] = validate_animation(animation, objects)
    if node_ops is not None:
        from node_ops import validate_node_ops
        result['node_ops'] = validate_node_ops(node_ops, result, geometry_class)
    if wedge is not None:
        from top_wedge import validate_wedge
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
    return result, delivery


def validate_call(name,args):
 if name=='sop_graph_job':return validate_sop_request(args)[0]
 if name=='textured_soil_job':
  from binding_contract import validate_binding
  return validate_binding(args)
 if name=='list_hip_files':
  if args!={}:raise ValueError('list_hip_files takes no arguments')
  return {}
 if name=='hip_edit_job':
  from hip_edit import validate_edit
  return validate_edit(args)
 if name=='hip_inspect_job':
  from hip_library import validate_inspect
  return validate_inspect(args)
 if name in ('hda_library_job','list_import_files'):
  if args!={}:raise ValueError('hda_library_job takes no arguments')
  return {}
 if name=='cop2_soil_job':
  from material_pack import validate_material
  return validate_material(args)
 raise ValueError('Only bounded SOP graph or fixed COP2 recipe permitted')
