"""Standard SOP composition in one NEW official hython session; no GUI imports."""
import os,sys,json,math,hashlib,time
import hou
from collections import Counter
from written_obj import save_source, measure_written_layers, record_returned_mesh
from native_readback import fingerprint, record_readback
from returned_layers import record_layer
from pregeometry_python import verify_before_geometry
from schema import validate_sop_request
from sop_controls import apply_settings, houdini_type, observe, require_matches
from file_security import check_path
from order_trace import preserve_primary_error, record_obj_exception, record_obj_return, tracked_errors
from worker_boundary import (OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR, OBJ_GEOMETRY_FAILED, validate_working_directory,
                             OBJ_BEFORE, OBJ_RETURNED, emit_obj_checkpoint)
from uv_checks import UVComparisonError, statistics, compare_mapped_corners
from obj_shape import snapshot as polygon_snapshot, compare_with_mapping, explicit_normals, compare_normals
BASE=os.path.dirname(os.path.abspath(__file__))
def topology(geo):
 return (tuple(tuple(p.position()) for p in geo.points()),tuple(tuple(v.point().number() for v in prim.vertices()) for prim in geo.prims()))
def corner_snapshot(geo):
 vertex=geo.findVertexAttrib('uv');point=geo.findPointAttrib('uv')
 if vertex is None and point is None:raise UVComparisonError('returned_uv_missing', 'UV attribute missing after export')
 return [[[list(v.point().position()),list(v.attribValue(vertex) if vertex is not None else v.point().attribValue(point))] for v in prim.vertices()] for prim in geo.prims()]

def native_uv_layers(geo):
    """Capture both possible UV owners, including unused shared points."""
    def value(element, attribute):
        uv = tuple(element.attribValue(attribute))
        if len(uv) not in (2, 3) or any(math.isnan(c) or math.isinf(c) for c in uv):
            raise ValueError('Invalid native UV tuple')
        return uv

    point_attr = geo.findPointAttrib('uv')
    vertex_attr = geo.findVertexAttrib('uv')
    points = vertices = None
    if point_attr is not None:
        points = tuple(value(p, point_attr) for p in sorted(geo.points(), key=lambda p: p.number()))
    if vertex_attr is not None:
        vertices = tuple(tuple(value(v, vertex_attr) for v in face.vertices()) for face in geo.prims())
    return points, vertices


def attributed_rings(faces, vertex_values, point_map):
    rings = Counter()
    for face, values in zip(faces, vertex_values):
        ring = tuple((point_map[p], uv) for p, uv in zip(face, values))
        start = min(ring)
        # A repeated point can have different UVs at its two corners.
        rings[min(ring[i:] + ring[:i] for i, item in enumerate(ring) if item == start)] += 1
    return rings


def verify_native_uv(source, current, reference, returned, point_map, name):
    if reference == returned and source == current:
        return
    for a, b in zip(source, current):
        if (a is None) != (b is None):
            raise ValueError('Native UV attribute owner changed: ' + name)
    if any(pos != reference[0][point_map[i]] for i, pos in enumerate(returned[0])):
        raise ValueError('Native point coordinates changed: ' + name)
    if current[0] is not None and any(uv != source[0][point_map[i]] for i, uv in enumerate(current[0])):
        raise ValueError('Native point UV changed: ' + name)
    if current[1] is not None:
        left = attributed_rings(reference[1], source[1], xrange(len(reference[0])))
        right = attributed_rings(returned[1], current[1], point_map)
        if left != right:
            raise ValueError('Native vertex UV changed: ' + name)


def verify_native_readback(cwd, name, geo, reference, source_uv_layers, source_layers):
    returned = polygon_snapshot(geo, hou.primType.Polygon)
    same_mesh_order = returned == reference
    if same_mesh_order:
        point_map = xrange(len(reference[0]))
    else:
        _, point_map = compare_with_mapping(reference, returned)
    for owner, original in source_layers:
        current = explicit_normals(geo, owner)
        if same_mesh_order and original[1] is not None and current == original:
            continue
        comparison = compare_normals(original, current, reference[1], returned[1], point_map)
        if comparison['status'] not in ('match', 'absent_both'):
            raise ValueError('Native %s N %s: %s' % (owner, comparison['status'], name))
    if source_uv_layers is not None:
        verify_native_uv(source_uv_layers, native_uv_layers(geo), reference, returned, point_map, name)




def finish_native_delivery(cwd, graph, raw, shape, bounds, layers, uv_layers, bgeo_before, reopened_graph, delivery, glb_source, noise_materials=None, render_info=None, scene_info=None, material_info=None, texture_info=None, animation_info=None, node_ops_info=None, make_hda_info=None, import_info=None, export_info=None, wedge_info=None, rig_info=None, sim_info=None, fit_info=None, final_info=None, follow_info=None, sculpt_info=None, bake_info=None, shape_info=None, uv_info=None, reduce_info=None, label_info=None, turnaround_info=None, paint_info=None):
    """Commit the native report only after both independently reopened geometries matched."""
    from native_readback import NATIVE_FILES
    files = {name: fingerprint(cwd, name) for name in NATIVE_FILES}
    if glb_source is not None:
        files['geometry.glb'] = fingerprint(cwd, 'geometry.glb')
    if sum(item['bytes'] for item in files.values()) >= 8000000:
        raise ValueError('Native delivery exceeds the artifact budget')
    normal_owners = [owner for owner, (actual, values) in layers if actual == owner and values is not None]
    if any(node['type'] == 'normal' for node in graph['nodes']) and not normal_owners:
        raise ValueError('Requested native normals missing')
    report = {'saved_sop_graph': reopened_graph, 'delivery': delivery, 'request_sha256': hashlib.sha256(raw).hexdigest(),
              'version': hou.applicationVersionString(), 'python': sys.version.split()[0],
              'points': len(shape[0]), 'primitives': len(shape[1]), 'corners': sum(map(len, shape[1])),
              'node_count': len(graph['nodes']), 'connection_count': len(graph['connections']),
              'bounds': bounds, 'uv_owners': [name for name, values in zip(('point','vertex'), uv_layers)
                                             if values is not None],
              'normal_owners': normal_owners, 'own_hip_reloaded': True, 'own_bgeo_reloaded': True,
              'own_obj_reloaded': False, 'existing_sentinel_preserved': True, 'files': files}
    if glb_source is not None:
        report['glb_source_sha256'] = glb_source
    if noise_materials:
        report['noise_materials'] = noise_materials
    if render_info is not None:
        report['render'] = render_info
    if scene_info is not None:
        report['scene'] = scene_info
    if material_info is not None:
        report['materials'] = material_info
    if texture_info is not None:
        report['textures'] = texture_info
    if animation_info is not None:
        report['animation'] = animation_info
    if node_ops_info is not None:
        report['node_ops'] = node_ops_info
    if make_hda_info is not None:
        report['make_hda'] = make_hda_info
    if graph.get('imports'):
        report['imports'] = import_info
    if export_info is not None:
        report['exports'] = export_info
    if wedge_info is not None:
        report['wedge'] = wedge_info
    if rig_info is not None:
        report['rig'] = rig_info
    if sim_info:
        report['simulations'] = sim_info
    if fit_info:
        report['surface_fits'] = fit_info
    if follow_info:
        report['shape_follows'] = follow_info
    if sculpt_info:
        report['sculpts'] = sculpt_info
    if uv_info:
        report['uv_layouts'] = uv_info
    if shape_info:
        report['shape_keys'] = shape_info
    if label_info:
        report['part_labels'] = label_info
    if reduce_info:
        report['quad_reduces'] = reduce_info
    if bake_info is not None:
        report['bake'] = bake_info
    if turnaround_info:
        report['turnarounds'] = turnaround_info
    if paint_info is not None:
        report['paint'] = paint_info
    if final_info is not None:
        report['final_check'] = final_info
    if graph.get('user_hdas'):
        report['user_hdas'] = [{'asset': u['asset'], 'file': u['file'], 'sha256': u['sha256']} for u in graph['user_hdas']]
    encoded = json.dumps(report, indent=2, allow_nan=False).encode('ascii')
    record_readback(cwd, 'geometry.bgeo.sc', bgeo_before, encoded)
    path = os.path.join(cwd, 'artifacts', 'RESULT.json')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(encoded)
    print(json.dumps({'success': True, 'delivery': delivery, 'points': report['points'],
                      'primitives': report['primitives']}))


def check_voxel_counts(graph, nodes):
 """Refuse VDB grids finer than VOXEL_LIMIT voxels across their input before the volume cooks."""
 from sop_catalog import CATALOG, VOXEL_LIMIT
 for item in graph['nodes']:
  key=CATALOG.get(item['type'],{}).get('voxel_size')
  if key:
   size=max(nodes[item['id']].inputs()[0].geometry().boundingBox().sizevec())
   if size/item['params'][key]>VOXEL_LIMIT:raise ValueError('Volume too fine: input is %.1f voxels across (limit %d); raise voxel_size' % (size/item['params'][key], VOXEL_LIMIT))

def check_vex_budgets(graph, nodes):
 """Cook each approved VEX node and hold it to the point budget the request declared."""
 from vex_policy import vex_nodes
 from sop_catalog import CATALOG
 declared=[item for item in graph['nodes'] if CATALOG.get(item['type'],{}).get('cost',('',))[0]=='declared']
 for item in vex_nodes(graph)+[i for i in declared if i not in vex_nodes(graph)]:
  node=nodes[item['id']];geo=node.geometry()
  if geo is None:raise ValueError('Node %s failed to cook: %s' % (item['id'], ' | '.join(' '.join(e.split()) for e in node.errors())[:800]))
  if 'max_points' in item['params'] and len(geo.points())>item['params']['max_points']:raise ValueError('Node %s made %d points (declared max_points %d)' % (item['id'], len(geo.points()), item['params']['max_points']))

def check_extrusions(graph, nodes):
 """Narrow slivers left by clips can shoot out by metres when they are extruded: stop instead of delivering that."""
 for item in graph['nodes']:
  if item['type']!='polyextrude':continue
  node=nodes[item['id']]
  if not node.inputs() or node.inputs()[0] is None:continue
  before,after=node.inputs()[0].geometry(),node.geometry()
  if before is None or after is None or not len(before.points()) or not len(after.points()):continue
  a,b=before.boundingBox(),after.boundingBox()
  out=max(max(p-q for p,q in zip(a.minvec(),b.minvec())),max(q-p for p,q in zip(a.maxvec(),b.maxvec())))
  most=20*abs(item['params']['distance'])+.25*a.sizevec().length()
  if out>most:raise ValueError('Node %s (polyextrude) threw points %.3g m out of a mesh %.3g m across: it has slivers, such as a clip leaves. Put a fuse before it (distance about the thickness, .003 for cloth)' % (item['id'],out,a.sizevec().length()))

def main():
 raw=sys.stdin.read(32769)
 if len(raw)>32768:raise ValueError('Input limit')
 graph, delivery=validate_sop_request(json.loads(raw));native_only=delivery in ('hip_bgeo', 'hip_bgeo_glb')
 cwd=os.path.abspath(os.getcwd());parent=os.path.join(BASE,'runs')
 validate_working_directory(BASE,cwd)
 verify_before_geometry(cwd, raw, hou)
 out=os.path.join(cwd,'artifacts');os.mkdir(out);check_path(cwd,out)
 assert hou.applicationVersion()==(17,5,460)
 sentinel=hou.node('/obj').createNode('geo','protected_sentinel',run_init_scripts=False);sentinel.parmTuple('t').set((7,8,9));initial_scene=hou.hipFile.path()
 from labs_library import install_labs
 install_labs(hou, graph, cwd)
 from hda_library import install_user_hdas, check_hda_budgets
 user_hda_info=install_user_hdas(hou, graph, cwd)
 from file_io import copy_imports, check_import_budgets
 import_info=copy_imports(hou, graph, out)
 turnaround_info=graph.pop('turnaround_reports', None)
 root=hou.node('/obj').createNode('geo','job_geometry',run_init_scripts=False);nodes={}
 from sim_spec import SIM_KINDS
 from surface_fit import KIND as FIT_KIND,checked_fit
 from shape_follow import KIND as FOLLOW_KIND,checked_follow
 from sculpt_spec import KINDS as SCULPT_KINDS
 from shape_keys import KINDS as SHAPE_KINDS,add_sliders,checked_shape
 from part_labels import KINDS as LABEL_KINDS,checked_labels
 from quad_reduce import KIND as REDUCE_KIND,checked_reduce
 colliders,rests=[dict((l['dst'],l['src']) for l in graph['connections'] if l['input']==slot) for slot in (1,2)]
 for item in graph['nodes']:
  kind=houdini_type(item['type'],item['params']);n=root.createNode(kind,item['id'],run_init_scripts=False);p=item['params'];nodes[item['id']]=n
  assert n.type().name()==kind
  if item['type'] in SHAPE_KINDS:add_sliders(hou, n, item)
  apply_settings(n, item)
  if item['type']=='attrib_vop':
   from vop_graph import build_vop
   build_vop(n, p['vop'])
  if item['type'] in SIM_KINDS or item['type'] in (FIT_KIND,FOLLOW_KIND,REDUCE_KIND)+SCULPT_KINDS+SHAPE_KINDS+LABEL_KINDS:
   from sim_build import build_sim
   build_sim(n, item, colliders.get(item['id']) is not None, item['type']=='sim_solver' and item['id'] in rests)
 for link in graph['connections']:nodes[link['dst']].setInput(link['input'],nodes[link['src']])
 sim_info=[]
 for item in graph['nodes']:
  if item['type'] in SIM_KINDS:
   from sim_build import checked_sim
   sim_info.append(checked_sim(item, nodes[item['id']], nodes.get(colliders.get(item['id'])), nodes.get(rests.get(item['id']))))
 fit_info=[checked_fit(hou, item, nodes[item['id']]) for item in graph['nodes'] if item['type']==FIT_KIND]
 follow_info=[checked_follow(hou, item, nodes[item['id']]) for item in graph['nodes'] if item['type']==FOLLOW_KIND]
 from sculpt_build import baked_nodes, checked_sculpt
 sculpt_info=[checked_sculpt(hou, item, nodes[item['id']], item['id'] in baked_nodes(graph)) for item in graph['nodes'] if item['type'] in SCULPT_KINDS]
 from uv_layouts import write_layouts
 uv_info=write_layouts(out, graph)
 shape_info=[checked_shape(hou, item, nodes[item['id']]) for item in graph['nodes'] if item['type'] in SHAPE_KINDS]
 label_info=[checked_labels(hou, item, nodes[item['id']]) for item in graph['nodes'] if item['type'] in LABEL_KINDS]
 reduce_info=[checked_reduce(hou, item, nodes[item['id']]) for item in graph['nodes'] if item['type']==REDUCE_KIND]
 from vop_graph import check_vop_cook
 for item in graph['nodes']:
  if item['type']=='attrib_vop':check_vop_cook(item['id'], nodes[item['id']])
 node_ops_info=None
 if graph.get('node_ops'):
  from node_ops import apply_node_ops, verify_node_ops
  node_ops_info=apply_node_ops(hou, root, graph)
 from noise_materials import build_noise_materials
 noise_materials=build_noise_materials(hou, graph, out)
 assert not noise_materials or delivery=='hip_bgeo_glb', 'noise_material requires hip_bgeo_glb delivery'
 check_voxel_counts(graph, nodes)
 check_vex_budgets(graph, nodes)
 check_hda_budgets(graph, nodes)
 check_import_budgets(graph, nodes)
 check_extrusions(graph, nodes)
 make_hda_path=None
 if graph.get('make_hda'):
  from make_hda import build_hda, verify_hda
  make_hda_path=build_hda(hou, root, graph['make_hda'], out)
 output=nodes[graph['output']];output.setDisplayFlag(True);output.setRenderFlag(True);output.cook(force=True);geo=output.geometry()
 points=len(geo.points());prims=len(geo.prims());bounds=list(geo.boundingBox().sizevec())
 assert 0<points<=20000 and 0<prims<=40000 and points<=graph['projected_points']
 assert all(not math.isnan(v) and not math.isinf(v) and abs(v)<1000000 for p in geo.points() for v in p.position())
 final_info=None
 if graph.get('final_check'):
  from final_scale import measure_geometry
  final_info=measure_geometry(geo,graph['final_check'])
 obj_reference=polygon_snapshot(geo,hou.primType.Polygon)
 source_layers = [(owner, explicit_normals(geo, owner)) for owner in ('vertex', 'point')]
 source_normals = source_layers[0][1] if source_layers[0][1][0] == 'vertex' else source_layers[1][1]
 uv_nodes=[item for item in graph['nodes'] if item['type'] in ('texture','uvunwrap')];uv_summary=None;uv_snapshot=None;source_uv_layers=None
 if uv_nodes:
  for item in uv_nodes:assert topology(nodes[item['id']].geometry())==topology(nodes[item['id']].inputs()[0].geometry())
  uv_snapshot=corner_snapshot(geo);source_uv_layers=native_uv_layers(geo);uv_summary=statistics([[corner[1] for corner in prim] for prim in uv_snapshot]);uv_summary['vertex_attribute']=geo.findVertexAttrib('uv') is not None;uv_summary['node_settings']=uv_nodes;uv_summary['projection_preserves_topology_positions']=True
 assert sentinel.parmTuple('t').eval()==(7,8,9) and hou.hipFile.path()==initial_scene
 if native_only and source_uv_layers is None:
  source_uv_layers = native_uv_layers(geo)
 render=graph.get('render');render_info=None;scene_info=None;material_info=None;texture_info=None;animation_info=None
 bake_info=None
 if graph.get('bake'):
  from bake_build import build_bake, verify_bake
  bake_info=build_bake(hou, graph, out)
 paint_info=None
 if graph.get('paint'):
  from turnaround_build import build_paint
  paint_info=build_paint(hou, graph, out)
 if graph.get('textures'):
  from cop_build import build_textures, write_textures, verify_textures
  # after the bake: a cop_image may read its maps through $HIP, which the later save keeps
  hou.hscript('set -g HIP = "%s"' % out.replace('\\', '/'))
  if (graph.get('surface') or {}).get('apply'):
   if geo.findVertexAttrib('uv') is None and geo.findPointAttrib('uv') is None:raise ValueError('surface: apply needs a uv on the output: put uv_auto, uvunwrap or texture before it')
  build_textures(hou, graph['textures'])
  texture_info = write_textures(hou, graph['textures'], out)
 if graph.get('scene'):
  from scene_build import build_scene, verify_scene
  build_scene(hou, graph['scene'])
 if graph.get('materials'):
  from material_build import build_materials, verify_materials
  build_materials(hou, graph)
 if graph.get('animation'):
  from anim_build import build_animation, verify_animation
  animation_info = build_animation(hou, graph['animation'])
 if render:
  from render_scene import build_render_scene, verify_render_scene, run_render
  build_render_scene(hou, render)
 export_info=None;wedge_info=None
 if graph.get('wedge'):
  from top_wedge import build_wedge, run_wedge
  build_wedge(hou, graph['wedge'], graph, cwd)
 if graph.get('exports'):
  from file_export import build_exports, run_exports
  build_exports(hou, graph['exports'])
 rig_info=None
 if graph.get('rig'):
  from rig_build import build_rig, run_rig
  build_rig(hou, graph['rig'])
 if not native_only:
  save_source(cwd, obj_reference, uv_snapshot, source_normals)
 for name in (('geometry.bgeo.sc',) if native_only else ('geometry.bgeo.sc','geometry.obj')):
  path=os.path.join(out,name);assert not os.path.exists(path);geo.saveToFile(path)
 from sim_build import check_reload, end_positions
 sim_ends=dict((info['id'], end_positions(nodes[info['id']])) for info in sim_info if 'seconds' in info)
 hip=os.path.join(out,'geometry.hip');assert not os.path.exists(hip);hou.hipFile.save(hip,save_to_recent_files=False)
 # Reload only the job's own newly saved HIP, never an external/user scene.
 hip_before = fingerprint(cwd, 'geometry.hip');reload_began=time.time()
 hou.hipFile.load(hip,suppress_save_prompt=True,ignore_load_warnings=True)
 reopened_graph = observe(hou.node('/obj/job_geometry'), graph)
 require_matches(graph, reopened_graph)
 for info in sim_info:
  if info['id'] in sim_ends:check_reload(info, sim_ends[info['id']], hou.node('/obj/job_geometry/'+info['id']))
 loaded=hou.node('/obj/job_geometry/'+graph['output']).geometry();assert len(loaded.points())==points and len(loaded.prims())==prims and list(loaded.boundingBox().sizevec())==bounds
 assert hou.node('/obj/protected_sentinel').parmTuple('t').eval()==(7,8,9)
 verify_native_readback(cwd, 'geometry.hip', loaded, obj_reference, source_uv_layers, source_layers)
 record_readback(cwd, 'geometry.hip', hip_before)
 if graph.get('bake'):verify_bake(hou, graph)
 for info in sim_info:
  if 'seconds' in info:info['seconds']['reload']=round(time.time()-reload_began,3)
 if graph.get('scene'):
  scene_info = verify_scene(hou, graph['scene'], graph['animation']['channels'] if graph.get('animation') else ())
 material_info = verify_materials(hou, graph) if graph.get('materials') else None
 if graph.get('textures'):
  texture_info = verify_textures(hou, graph['textures'], texture_info)
 if graph.get('node_ops'):
  node_ops_info = verify_node_ops(hou, hou.node('/obj/job_geometry'), graph)
 if graph.get('animation'):
  animation_info = verify_animation(hou, graph['animation'], animation_info)
  hou.setFrame(graph['animation']['render_frame'])
  if graph.get('node_ops'):
   verify_node_ops(hou, hou.node('/obj/job_geometry'), graph)
 make_hda_info = verify_hda(hou, hou.node('/obj/job_geometry'), graph['make_hda'], make_hda_path) if make_hda_path else None
 if graph.get('exports'):
  export_info = run_exports(hou, graph['exports'], out)
 if graph.get('rig'):
  rig_info = run_rig(hou, graph['rig'], out)
 if graph.get('wedge'):
  wedge_info = run_wedge(hou, graph['wedge'], graph, out, cwd)
 if render:
  render_info = run_render(hou, render, verify_render_scene(hou, render), out)
  render_info['file'] = fingerprint(cwd, 'render.png')
 imported = hou.Geometry()
 bgeo_before = fingerprint(cwd, 'geometry.bgeo.sc')
 imported.loadFromFile(os.path.join(out, 'geometry.bgeo.sc'))
 verify_native_readback(cwd, 'geometry.bgeo.sc', imported, obj_reference, source_uv_layers, source_layers)
 if native_only:
  glb_source = None
  if delivery == 'hip_bgeo_glb':
   from native_glb import export_glb
   glb_source = export_glb(hou, hou.node('/obj/job_geometry/'+graph['output']), cwd, imported, bool(noise_materials))
  return finish_native_delivery(cwd, graph, raw, obj_reference, bounds, source_layers, source_uv_layers,
                                bgeo_before, reopened_graph, delivery, glb_source, noise_materials, render_info, scene_info, material_info, texture_info, animation_info, node_ops_info, make_hda_info, import_info, export_info, wedge_info, rig_info, sim_info, fit_info, final_info, follow_info, sculpt_info, bake_info, shape_info, uv_info, reduce_info, label_info, turnaround_info, paint_info)
 record_readback(cwd, 'geometry.bgeo.sc', bgeo_before)
 obj = hou.Geometry()
 obj_path = os.path.join(out, 'geometry.obj')
 obj_before = fingerprint(cwd, 'geometry.obj')
 job_id = os.path.basename(cwd)
 from obj_rule_lookup import record_lookup
 record_lookup(cwd, obj_before, hou)
 emit_obj_checkpoint(sys.stdout, job_id, OBJ_BEFORE)
 try:
  obj.loadFromFile(obj_path)
 except tracked_errors() as error:
  if isinstance(error, hou.OperationFailed):
   stage = OBJ_RAISED
  elif isinstance(error, getattr(hou, 'Error', ())):
   stage = OBJ_HOM_ERROR
  else:
   stage = OBJ_PYTHON_ERROR
  preserve_primary_error(lambda: record_obj_exception(cwd, obj_before, stage, error), 'recording the standard OBJ error')
  emit_obj_checkpoint(sys.stdout, job_id, stage)
  raise
 preserve_primary_error(lambda: record_obj_return(cwd, obj_before), 'recording the standard OBJ return')
 emit_obj_checkpoint(sys.stdout, job_id, OBJ_RETURNED)
 try:
  returned_shape = polygon_snapshot(obj, hou.primType.Polygon)
  mesh_digest = preserve_primary_error(lambda: record_returned_mesh(cwd, obj_before, returned_shape),
                         'recording the returned OBJ geometry')
  obj_shape, point_map = compare_with_mapping(obj_reference, returned_shape)
 except (ValueError, hou.OperationFailed):
  emit_obj_checkpoint(sys.stdout, job_id, OBJ_GEOMETRY_FAILED)
  raise
 normal_requested = any(node['type'] == 'normal' for node in graph['nodes'])
 returned_normals = explicit_normals(obj)
 if normal_requested and mesh_digest:
  preserve_primary_error(lambda: record_layer(cwd, obj_before, mesh_digest, 'normals',
                                              returned_normals[0], returned_normals[1]),
                         'recording returned OBJ normals')
 if uv_snapshot is not None:
  uv_summary['hip_bgeo_topology_positions_uv_equal']=True
  try:
   returned_uv = corner_snapshot(obj)
   if mesh_digest:
    uv_owner = 'vertex' if obj.findVertexAttrib('uv') is not None else 'point'
    preserve_primary_error(lambda: record_layer(cwd, obj_before, mesh_digest, 'uv', uv_owner,
                                                [[c[1] for c in face] for face in returned_uv]),
                           'recording returned OBJ UVs')
   uv_summary['obj_roundtrip']=compare_mapped_corners(uv_snapshot, returned_uv,
                                                      obj_reference[1], returned_shape[1], point_map)
  except UVComparisonError as error:
   emit_obj_checkpoint(sys.stdout, job_id, error.checkpoint)
   raise
  except (ValueError, TypeError, hou.OperationFailed):
   emit_obj_checkpoint(sys.stdout, job_id, 'returned_uv_unverified')
   raise
 written_layers = measure_written_layers(obj_path, obj_before, obj_reference, uv_snapshot,
                                        source_normals if normal_requested else None)
 if uv_snapshot is not None:
  uv_summary['written_obj'] = written_layers['uv']
 report={'version':hou.applicationVersionString(),'python':sys.version.split()[0],'points':points,'primitives':prims,'bounds':bounds,'node_types':[i['type'] for i in graph['nodes']],'node_count':len(nodes),'connection_count':len(graph['connections']),'normal_attribute':bool(loaded.findVertexAttrib('N') or loaded.findPointAttrib('N')),'existing_sentinel_preserved':True,'own_hip_reloaded':True,'own_bgeo_reloaded':True,'own_obj_reloaded':True,'real_gui':False,'uv':uv_summary,'files':{}}
 if normal_requested:
  report['written_obj_normals'] = written_layers['normals']
 report['saved_sop_graph'] = reopened_graph
 report['obj_geometry'] = obj_shape
 report['written_obj_geometry'] = written_layers['geometry']
 report['obj_normals'] = compare_normals(source_normals, returned_normals,
                                         obj_reference[1], returned_shape[1], point_map)
 for name in sorted(set(os.listdir(out)) - set(['render.png', 'cop', 'hda', 'imports', 'exports', 'wedge', 'rig', 'bake', 'uv', 'paint', 'turntable', 'contact_sheet.png', 'aov'])):
  path=os.path.join(out,name);report['files'][name]={'bytes':os.path.getsize(path),'sha256':hashlib.sha256(open(path,'rb').read()).hexdigest()}
 if render_info is not None:
  report['render'] = render_info
 if scene_info is not None:
  report['scene'] = scene_info
 if material_info is not None:
  report['materials'] = material_info
 if texture_info is not None:
  report['textures'] = texture_info
 if animation_info is not None:
  report['animation'] = animation_info
 if node_ops_info is not None:
  report['node_ops'] = node_ops_info
 if make_hda_info is not None:
  report['make_hda'] = make_hda_info
 if user_hda_info is not None:
  report['user_hdas'] = user_hda_info
 if import_info is not None:
  report['imports'] = import_info
 if export_info is not None:
  report['exports'] = export_info
 if wedge_info is not None:
  report['wedge'] = wedge_info
 if rig_info is not None:
  report['rig'] = rig_info
 if sim_info:
  report['simulations'] = sim_info
 if fit_info:
  report['surface_fits'] = fit_info
 if follow_info:
  report['shape_follows'] = follow_info
 if sculpt_info:
  report['sculpts'] = sculpt_info
 if uv_info:
  report['uv_layouts'] = uv_info
 if shape_info:
  report['shape_keys'] = shape_info
 if label_info:
  report['part_labels'] = label_info
 if reduce_info:
  report['quad_reduces'] = reduce_info
 if bake_info is not None:
  report['bake'] = bake_info
 if turnaround_info:
  report['turnarounds'] = turnaround_info
 if paint_info is not None:
  report['paint'] = paint_info
 if final_info is not None:
  report['final_check'] = final_info
 assert len(report['files'])==3 and sum(v['bytes'] for v in report['files'].values())<8000000
 result_bytes = json.dumps(report, indent=2, allow_nan=False).encode('ascii')
 record_readback(cwd, 'geometry.obj', obj_before, result_bytes)
 with open(os.path.join(out, 'RESULT.json'), 'wb') as result_file:
  result_file.write(result_bytes)
 print(json.dumps({'success':True,'points':points,'primitives':prims}))
if __name__=='__main__':main()
