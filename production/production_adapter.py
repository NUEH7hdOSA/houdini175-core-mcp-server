"""Isolated production-job MCP spike; no live session or arbitrary execution tool."""
import json,sys,os,threading,queue,time
from protocol_base import Server
from worker_boundary import WorkerDirectoryEncodingError, WorkerDirectoryTooLong
from node_help import node_description
from houdini_host import host_state, mark_tools, start_note
import copy
from schema import PARAMS,MAX_NODES,MAX_LINKS,validate_call
from worker_boundary import RequestedNormalsFailed, SopResultUnverified, WorkerBusy, WorkerTimedOut, OBJ_BEFORE, OBJ_RETURNED, OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR, OBJ_GEOMETRY_FAILED, OBJ_UV_FAILURES, SopObjReadbackFailed, SopWorkerAbnormalExit

JOB_FAILURE = 'Isolated job unavailable/failed; partial files retained, do not automatically retry.'

def failure_text(failure):
    from job_stages import failure_note
    text, reason = _failure_text(failure), getattr(failure, 'reason', None)
    if reason and reason not in text:
        text += '' if str(failure.job_id) in text else ' Job ID: %s.' % failure.job_id
        text += ' Reason: %s.' % reason
    return text + failure_note(getattr(failure, 'failed_stage', None))

def _failure_text(failure):
    if getattr(failure, 'vex_error', None):
        return f'{JOB_FAILURE} Job ID: {failure.job_id}. {failure.vex_error}. Nothing was delivered; fix the VEX and send a new job.'
    if getattr(failure, 'hda_error', None):
        return f'{JOB_FAILURE} Job ID: {failure.job_id}. {failure.hda_error}. Nothing was delivered; fix make_hda and send a new job.'
    if getattr(failure, 'fit_error', None):
        return f'{JOB_FAILURE} Job ID: {failure.job_id}. {failure.fit_error}. Nothing was delivered; correct the request and send a new job.'
    if getattr(failure, 'sim_error', None):
        return f'{JOB_FAILURE} Job ID: {failure.job_id}. {failure.sim_error}. Nothing was delivered; correct the request and send a new job.'
    if getattr(failure, 'hip_refusal', None):
        return 'HIP job did not complete: ' + str(failure.hip_refusal)[:600].rstrip(' .') + '. Job ID: ' + str(failure.job_id) + '.'
    if isinstance(failure, WorkerDirectoryEncodingError):
        return 'Houdini Core and its bundled Python use incompatible encodings for this folder. No usable short path was found. No worker was started.'
    if isinstance(failure, WorkerDirectoryTooLong):
        return 'The worker directory is too long and has no usable short path. No worker was started.'
    if isinstance(failure, WorkerBusy):
        return 'Another production job is running. This request did not start a worker.'
    if hasattr(failure, 'sop_input_status'):
        reason = ('differs from the submitted request' if failure.sop_input_status == 'different'
                  else 'could not be tied to the submitted request')
        code = failure.exit_code
        exit_value = f'0x{code:08X}' if 0x80000000 <= code <= 0xffffffff else str(code)
        return (f'{JOB_FAILURE} Standard OBJ readback evidence is unverified. Standard OBJ worker input {reason}. '
                f'Job ID: {failure.job_id}. '
                f'Worker exit: {exit_value}. See the local PROCESS.json.')
    if hasattr(failure, 'named_stage'):
        return f'Named-file diagnostic failed. Job ID: {failure.job_id}. Last stage: {failure.named_stage}.'
    if getattr(failure, 'material_delivery_failed', False):
        return f'Material delivery verification failed. Job ID: {failure.job_id}. See the local PROCESS.json.'
    diagnostic = JOB_FAILURE
    if isinstance(failure, WorkerTimedOut):
        diagnostic += (f' Job ID: {failure.job_id}. Worker job timed out at its time limit (45 s, 105 s with render, textures, HIP or assembly work, 240 s with a simulation, surface_fit, shape_follow, sculpting nodes, shape_save, shape_apply, shape_transfer, shape_compare, quad_reduce, turnaround_body, bake, paint, wedge, turntable or assembly rig). '
                       'No worker processes remain; both output streams reached EOF.')
    elif getattr(failure, 'native_delivery_failed', False):
        label = 'HIP/BGEO/GLB' if getattr(failure, 'glb_requested', False) else 'HIP/BGEO'
        return f'Could not verify the requested {label} delivery. Job ID: {failure.job_id}. See PROCESS.json.'
    elif hasattr(failure, 'required_obj_uv'):
        diagnostic += (f' Job ID: {failure.job_id}. Worker exit: 0. '
                       f'The standard OBJ load returned and polygon geometry matched. '
                       f'Requested OBJ UV: {failure.required_obj_uv}.')
    elif isinstance(failure, RequestedNormalsFailed):
        diagnostic += (f' Job ID: {failure.job_id}. Worker exit: 0. '
                       f'The standard OBJ load returned and polygon geometry matched. '
                       f'Requested OBJ normals: {failure.normal_status}.')
    elif isinstance(failure, SopResultUnverified) and getattr(failure, 'returned_layers', None):
        diagnostic += f' Job ID: {failure.job_id}. Worker exit: 0.'
        for name, record in failure.returned_layers.items():
            diagnostic += f" Saved OBJ to returned {name}: {record['status']}."
        diagnostic += ' See the local PROCESS.json.'
    elif isinstance(failure, SopResultUnverified) and getattr(failure, 'geometry_verified', False):
        diagnostic += (f' Job ID: {failure.job_id}. Worker exit: 0. '
                       'Returned OBJ geometry matched. The stock-rule check did not pass.')
    elif isinstance(failure, SopResultUnverified):
        diagnostic += f' Job ID: {failure.job_id}. Worker exit: 0. Standard OBJ readback evidence is missing or inconsistent.'
    elif isinstance(failure, SopObjReadbackFailed):
        diagnostic += (f' Stage: OBJ readback. Job ID: {failure.job_id}. '
                       f'Worker exit: {failure.exit_code}.')
    elif isinstance(failure, SopWorkerAbnormalExit):
        diagnostic += f' Job ID: {failure.job_id}. Worker exit: 0x{failure.exit_code:08X}.'
    elif getattr(failure, 'verified_native_artifacts', None) or getattr(failure, 'written_obj_geometry', None):
        diagnostic += f' Job ID: {failure.job_id}.'
    checkpoints = {
        OBJ_BEFORE: 'Immediately before the standard OBJ load call.',
        OBJ_RETURNED: 'The standard OBJ load call returned.',
        OBJ_RAISED: 'The standard OBJ load raised a Houdini operation error.',
        OBJ_HOM_ERROR: 'The standard OBJ load raised a Houdini error other than OperationFailed.',
        OBJ_PYTHON_ERROR: 'The standard OBJ load raised a Python exception.',
        OBJ_GEOMETRY_FAILED: 'The standard OBJ load returned; polygon geometry verification failed.',
    }
    checkpoint = getattr(failure, 'checkpoint', None)
    returned = getattr(failure, 'standard_obj_return', None) or {}
    if returned.get('status') == 'conflicting_records':
        diagnostic += ' Standard OBJ return and exception evidence conflict; the outcome is unverified.'
    elif getattr(failure, 'exception_status', None) == 'different_exception':
        diagnostic += ' Standard OBJ exception records disagree on the exception kind.'
    elif getattr(failure, 'exception_status', None) == 'invalid_markers':
        diagnostic += ' The OBJ exception record could not be reconciled with the worker checkpoints.'
    elif returned.get('status') == 'matched_mesh_only' and checkpoint in (None, OBJ_BEFORE):
        diagnostic += ' The returned mesh record confirms that the standard OBJ load returned.'
    elif returned.get('status') == 'recorded' and checkpoint in (None, OBJ_BEFORE):
        diagnostic += ' The worker recorded a normal return from the standard OBJ load before inspecting the mesh.'
    elif checkpoint in OBJ_UV_FAILURES:
        diagnostic += ' The standard OBJ load returned and polygon geometry matched. ' + OBJ_UV_FAILURES[checkpoint]
    elif checkpoint in checkpoints:
        diagnostic += ' Last recorded checkpoint: ' + checkpoints[checkpoint]
    if returned.get('status') == 'recorded':
        diagnostic += f" Local return record: {returned['file']} (SHA-256 {returned['sha256']})."
    shape = returned.get('matched_mesh')
    if shape and returned.get('status') in ('recorded', 'matched_mesh_only'):
        diagnostic += (f" Returned mesh independently matched the source: {shape['points']} points, "
                       f"{shape['polygons']} polygons, {shape['corners']} corners.")
    lookup = getattr(failure, 'obj_rule_lookup', None)
    if lookup is not None:
        diagnostic += f" Pre-load GEOio.json lookup: {lookup['status']}."
    receipt = getattr(failure, 'exception_receipt', None)
    if receipt is not None:
        if checkpoint != receipt['checkpoint']:
            diagnostic += ' Recorded OBJ load stage: ' + checkpoints[receipt['checkpoint']]
        codes = receipt.get('exception_codes', {})
        if codes:
            values = ', '.join(f'{name}={codes[name]}' for name in ('errno', 'winerror') if name in codes)
            diagnostic += f' Python exception fields: {values}.'
        diagnostic += f" Local exception record: {receipt['file']} (SHA-256 {receipt['sha256']})."
    for name, item in getattr(failure, 'verified_native_artifacts', {}).items():
        diagnostic += (f'\nVerified geometry readback: artifacts/{name} '
                       f"({item['bytes']} bytes, SHA-256 {item['sha256']}).")
    written = getattr(failure, 'written_obj_geometry', None)
    if written is not None:
        if written['status'] == 'matched':
            finding = (f"matched source positions and directed polygons "
                       f"({written['points']} points, {written['polygons']} faces)")
        else:
            finding = 'source geometry unverified (' + written['reason'] + ')'
        diagnostic += (f"\nSaved OBJ file comparison: {finding}. "
                       f"{written['bytes']} bytes, SHA-256 {written['sha256']}.")
        identity = written.get('preload_identity', {}).get('status')
        if identity == 'match':
            diagnostic += '\nThe retained OBJ matches the size and SHA-256 recorded before the standard load.'
        elif identity == 'changed':
            diagnostic += '\nThe retained OBJ differs from the file fingerprint recorded before the standard load.'
        elif identity == 'unverified':
            diagnostic += '\nThe pre-load OBJ fingerprint could not be verified for this worker and job.'
    if written is not None and 'uv' in written:
        uv = written['uv']
        if uv['status'] == 'matched':
            diagnostic += (f"\nSaved OBJ texture coordinates: matched on {uv['corners']} corners; "
                           f"explicit W pairs: {uv['explicit_w_pairs']}.")
        elif uv['status'] in ('missing', 'partial'):
            diagnostic += (f"\nSaved OBJ texture coordinates: {uv['referenced_corners']} of "
                           f"{uv['corners']} corners reference a texture coordinate.")
        elif uv['status'] in ('uv_changed', 'w_missing', 'w_changed'):
            diagnostic += f"\nSaved OBJ texture coordinates: {uv['status']}."
        else:
            diagnostic += "\nSaved OBJ texture coordinates: unverified."
    if written is not None and 'normals' in written:
        normals = written['normals']
        diagnostic += f"\nSaved OBJ explicit normals: {normals['status']}."
        if 'referenced_corners' in normals:
            diagnostic += f" References on {normals['referenced_corners']} of {normals['corners']} corners."
        if 'corners_outside_tolerance' in normals:
            diagnostic += f" Outside tolerance: {normals['corners_outside_tolerance']}."
    return diagnostic


def validation_refusal(summary, refused):
 """The -32602 error for a request refused before any worker starts: the summary, the exact field and the reason.

 Messages come from the validators, which name request fields and limits, never local paths."""
 from input_errors import error_data
 reason=str(refused).strip() if isinstance(refused,ValueError) else ''
 error={'code':-32602,'message':summary+('. '+reason[:600] if reason else '')}
 data=error_data(refused)
 if data is not None:
  data['retry']='Fix this field and send a new request; nothing was started.'
  error['data']=data
 return error


def node_inputs(kind):
 """Input count of a sop_graph_job node type: 0-3, or -1 for merge (0-7)."""
 from schema import GENERATORS, ONE_INPUT, TWO_INPUT, THREE_INPUT
 from sim_spec import SIM_KINDS
 from shape_keys import APPLY
 if kind=='merge':return -1
 if kind in SIM_KINDS+(APPLY,):return 2
 for count,kinds in enumerate((GENERATORS,ONE_INPUT,TWO_INPUT,THREE_INPUT)):
  if kind in kinds:return count
 return 1

def describe(prop, kind, key, typ, default):
 """Adds the server default (what a left-out parameter becomes) and the meaning from node_help to a parameter schema."""
 from node_help import parameter_description
 if typ not in ('hdaparms','vopnet','vex','curvepoints') and not (typ in ('groupref','text') and default==''):
  prop['default']=copy.deepcopy(default)
 note=parameter_description(kind,key)
 if note:prop['description']=note if typ!='groupref' or 'upstream' in note else note+' ('+prop.get('description','')+')'

def input_schema():
 alternatives=[]
 for kind,spec in PARAMS.items():
  properties={}
  for key,(typ,lo,hi,default) in spec.items():
   if typ=='enum':
    properties[key]={'type':'string','enum':list(lo)};describe(properties[key],kind,key,typ,default);continue
   if typ=='text':
    properties[key]={'type':'string','pattern':hi,'maxLength':lo};describe(properties[key],kind,key,typ,default);continue
   if typ=='strokes':
    from sculpt_spec import strokes_schema
    properties[key]=strokes_schema();continue
   if typ=='shapeweights':
    from shape_keys import weights_schema
    properties[key]=weights_schema();continue
   if typ=='landmarks':
    from shape_transfer import landmarks_schema
    properties[key]=landmarks_schema();continue
   if typ=='curvepoints':
    from sop_catalog import CURVE_DECIMALS, CURVE_LIMIT_M, CURVE_MAX_POINTS, CURVE_MIN_POINTS
    note=('%d-%d points as "x,y,z x,y,z ..." text or a list of [x, y, z] numbers, in the node unit (m, cm or mm; '
          'default m), at most %d digits after the point, within +-%d m. Converted exactly to metres; Houdini keeps '
          'positions as 32-bit floats (about 7 significant digits). A refusal names the point and component, '
          'e.g. nodes[0].params.points[1].y.')%(CURVE_MIN_POINTS,CURVE_MAX_POINTS,CURVE_DECIMALS,CURVE_LIMIT_M)
    properties[key]={'description':note,'oneOf':[{'type':'string','maxLength':4096},{'type':'array','minItems':CURVE_MIN_POINTS,'maxItems':CURVE_MAX_POINTS,'items':{'type':'array','items':{'type':'number'},'minItems':3,'maxItems':3}}]};continue
   if typ=='hdaparms':
    properties[key]={'type':'object','maxProperties':256,'additionalProperties':{'type':['number','string','array'],'items':{'type':'number'},'maxItems':4},'description':'Parm name -> value for parms that hda_library_job lists for this asset: numbers (or 2-4 number lists) inside min..max, 0/1 toggles, menu tokens.'};continue
   if typ=='vopnet':
    from vop_graph import vop_schema
    properties[key]=vop_schema();continue
   if typ=='vex':
    properties[key]={'type':'string','minLength':1,'maxLength':lo,'description':'VEX snippet; the MCP user must approve it before cook. No ` $ file/node path strings, #include other than <math.h>/<voplib.h>, or pcwrite.'};continue
   if typ=='groupref':
    properties[key]={'type':'string','pattern':'^[a-z][a-z0-9_]{0,23}$' if hi=='required' else '^$|^[a-z][a-z0-9_]{0,23}$','description':'id of an upstream '+'/'.join(lo)+' node'+('' if hi=='required' else '; empty means the whole input')}
   else:
    scalar={'type':'integer' if typ=='int' else 'number','minimum':lo,'maximum':hi}
    properties[key]={'type':'array','items':scalar,'minItems':int(typ[1:]),'maxItems':int(typ[1:])} if typ.startswith('v') else scalar
   describe(properties[key],kind,key,typ,default)
  alternatives.append({'type':'object','description':node_description(kind,node_inputs(kind)),'properties':{'id':{'type':'string','pattern':'^[a-z][a-z0-9_]{0,23}$'},'type':{'type':'string','enum':[kind]},'params':{'type':'object','properties':properties,'additionalProperties':False}},'required':['id','type','params'],'additionalProperties':False})
 from render_spec import render_schema
 from scene_spec import scene_schema
 from material_spec import material_schema
 from cop_spec import textures_schema
 from anim_spec import animation_schema
 from node_ops import node_ops_schema
 from make_hda import make_hda_schema
 from file_export import exports_schema
 from top_wedge import wedge_schema
 from rig_spec import rig_schema
 from final_scale import final_schema
 from bake_spec import bake_schema
 from surface_spec import surface_schema
 from turnaround_spec import paint_schema
 return {'type':'object','properties':{'delivery':{'type':'string','enum':['hip_bgeo_obj','hip_bgeo','hip_bgeo_glb'],'default':'hip_bgeo_obj'},'nodes':{'type':'array','items':{'oneOf':alternatives},'minItems':1,'maxItems':MAX_NODES},'connections':{'type':'array','maxItems':MAX_LINKS,'items':{'type':'object','properties':{'src':{'type':'string'},'dst':{'type':'string'},'input':{'type':'integer','minimum':0,'maximum':7}},'required':['src','dst','input'],'additionalProperties':False}},'output':{'type':'string'},'render':render_schema(),'scene':scene_schema(),'materials':material_schema(),'textures':textures_schema(),'animation':animation_schema(),'node_ops':node_ops_schema(),'make_hda':make_hda_schema(),'exports':exports_schema(),'wedge':wedge_schema(),'rig':rig_schema(),'final_check':final_schema(),'bake':bake_schema(),'paint':paint_schema(),'surface':surface_schema(),'output_material':{'type':'string','pattern':'^[a-z][a-z0-9_]{0,23}$','description':'id of a job material for the job_geometry object'}},'required':['nodes','connections','output'],'additionalProperties':False}
def controls_input_schema():
 from assembly_spec import assembly_schema
 num={'type':'number'};vec={'type':'array','items':num,'minItems':3,'maxItems':3}
 drive={'type':'object','required':['bone'],'additionalProperties':False,'properties':{'bone':{'type':'string','maxLength':64},'head':vec,'tail':vec,'section':num}}
 control={'type':'object','required':['name','min','max','default','drives'],'additionalProperties':False,'properties':{'name':{'type':'string','pattern':'^[A-Za-z_][A-Za-z0-9_]{0,31}$'},'min':num,'max':num,'default':num,'drives':{'type':'array','items':drive,'minItems':1,'maxItems':32}}}
 condition={'type':'object','required':['name','values'],'additionalProperties':False,'properties':{'name':{'type':'string','pattern':'^[A-Za-z_][A-Za-z0-9_]{0,31}$'},'values':{'type':'object','additionalProperties':num}}}
 mirror=assembly_schema()['properties']['rig']['properties']['parametric']['properties']['mirror']
 return {'type':'object','required':['assembly','controls','conditions'],'additionalProperties':False,'properties':{'assembly':assembly_schema(),'controls':{'type':'array','items':control,'minItems':1,'maxItems':16},'conditions':{'type':'array','items':condition,'minItems':1,'maxItems':3},'mirror':mirror}}
def compare_skinned_schema():
 from compare_skinned import tool_schema
 return tool_schema()
# Tools that read finished files without Houdini: each module has tool_schema() and run(args, runs folder).
FILE_TOOLS=('compare_skinned','compare_rebind','motion_check','measurement_report','clothes_check','clothes_fit','weights_check','picture_compare','picture_trace','character_rig','character_swap','expression_morphs','hair_locks','section_loft','parts_check','uv_view', 'mesh_untangle', 'picture_fit', 'mesh_deform', 'variation_check', 'array_changes', 'skeleton_check', 'motion_contacts', 'motion_view', 'skin_update', 'projection_check', 'model_look', 'cord_motion', 'motion_sound', 'soft_motion')
def file_tool_schema(name):
 import importlib
 return importlib.import_module(name).tool_schema()
from model_review import TOOLS as REVIEW_TOOLS
def hip_rig_schema():
 from hip_rig import tool_schema
 return tool_schema()
def cloth_motion_schema():
 from cloth_motion import tool_schema
 return tool_schema()
def session_library_schema():
 from session_library import tool_schema
 return tool_schema()
def assembly_input_schema():
 from assembly_spec import assembly_schema
 return assembly_schema()
def material_input_schema():
 rgb={'type':'array','items':{'type':'number','minimum':0,'maximum':1},'minItems':3,'maxItems':3}
 import copy
 return {'type':'object','properties':{'recipe':{'type':'string','enum':['dry_soil_v1']},'size':{'type':'integer','enum':[128]},'seed':{'type':'integer','minimum':0,'maximum':65535},'frequency':{'type':'number','minimum':1,'maximum':20},'color_low':copy.deepcopy(rgb),'color_high':copy.deepcopy(rgb),'normal_strength':{'type':'number','minimum':0,'maximum':3},'roughness':{'type':'number','minimum':.5,'maximum':.92}},'required':['recipe','size'],'additionalProperties':False}
def examples_schema():
 from recipes import examples_schema as schema
 return schema()
def tools():
 from usage_guide import SUMMARIES, usage_schema
 from model_review import DESCRIPTIONS as REVIEWS,tool_schema as review_schema
 catalog=[{'name':name,'description':description,'inputSchema':schema,'annotations':{'readOnlyHint':False,'destructiveHint':False,'idempotentHint':False,'openWorldHint':False}} for name,description,schema in tuple((name,REVIEWS[name],review_schema(name)) for name in REVIEW_TOOLS)+(
 ('sop_graph_job',SUMMARIES['sop_graph_job']+'NEW isolated Core job: up to 64 approved standard SOPs (incl. tapered tube, mirror, subdivide, point color, procedural noise-texture material) plus user_hda0/user_hda1/user_hda2 (an asset from the user HDA library as listed by hda_library_job, by connected input count, with parms inside the listed ranges and a declared max_points; HDAs with code or file access need user approval like VEX, or BOUNDED_MCP_HDA_AUTO_APPROVE=1 at server start) plus file_import (File SOP: bgeo/bgeo.sc/obj/ply/stl/fbx; an FBX gives all its meshes in world space with a name attribute per object) and alembic_import (Alembic SOP unpacked to Houdini geometry at a literal frame) reading a plain file name from the user import folder (see list_import_files), copied into artifacts/imports first, with a declared max_points; plus job_output (the verified geometry.bgeo.sc of an earlier job of this server, named only by its 32-hex job ID and the 64-hex SHA-256 its reply listed; accepted only when the readback of that job was verified and the file is unchanged, copied into artifacts/imports, declared max_points checked against its recorded point count before any worker); plus attrib_vop (Attribute VOP over points/primitives/vertices/detail built from fixed VOP nodes wired by connector name, no code or approval needed) plus a curated catalog of Core 17.5 SOPs (torus, circle, line, platonic, bend, twist, smooth, mountain, peak, polybevel, boolean, copytopoints, scatter, revolve, polywire, resample, clip, polyfill, polyreduce (keep a percentage or a point/polygon count, preserve quads, original points only, boundary and UV-seam weights), fuse, clean, facet, triangulate, uvflatten, uvlayout, uvtransform, attribnoise, matchsize, group_box, group_normal, blast, keep_names/keep_groups (keep primitives by 1-16 plain name values or input primitive groups, declared max_points; a file_import may declare up to 300000 points only when it feeds just these), extrude_faces, sweep, skin, ray (minimum or project along a vector or N, scale, bias, lift, max_distance, reverse_rays, optional point group; can write dist, N, hitprim, hitprimuv and a hit_group), voronoifracture, attribrandomize, pointjitter, sort, measure, connectivity, test_rubbertoy/pighead/squab/shaderball, vdb_from_mesh, vdb_combine, vdb_smooth_sdf, vdb_reshape_sdf, vdb_to_mesh, superquad, font (plain text only), edgedivide, polybridge, knife, starburst, dissolve, polyexpand2d, bulge, magnet, ripple, softxform, deltamush, shrinkwrap, detangle/detangle_collider (push points out of collisions relative to the point attribute prevpos made by attribcopy attribute P new_name prevpos from the collision-free shape on input 1; refused before any worker without such an upstream attribcopy, since Houdini would pass the shape through unchanged), relax (Point Relax: spreads points apart; use smooth to even out bumps), remesh (declare max_points), curve (2-32 literal x,y,z points as text or [x,y,z] lists, unit m/cm/mm, up to 6 decimals), polyloft, polycap, switch, timeshift, attribcreate (new attributes only), attribdelete (never P), name, windingnumber, matchaxis, xformaxis, group_combine, group_every, attribblur, attribtransfer, attribpromote, enumerate, cluster, bound, pack, unpack, assemble, explodedview, triangulate2d, boolean_fracture, fracture_points, rbd_fracture (concrete, no chipping), fractal, uv_project, uv_autoseam (uvflatten seams= its id), uv_fuse, hf_create/noise/distort/terrace/blur/clip/slump/erode_thermal/mask_feature/mask_occlusion/pattern/xform/project/layer/to_mesh (heightfields only flow between hf_* nodes and end with hf_to_mesh, <=20000 voxels); vex_wrangle/vex_wrangle2 (AI-written VEX; the MCP user must approve the code before any worker starts, via an elicitation prompt or a server-start auto-approve setting; declare max_points); packed pieces may only flow from pack to unpack; VDB volumes may only flow between vdb_* nodes and the output must be polygons, <=100 voxels across; the full list is the nodes[].type values of the schema, each with a description of its inputs) and labs_* SideFX Labs 17.5 SOPs when the server has the pinned Labs library; menu params take only the listed tokens; groups only as ids of upstream group nodes (group_box, group_normal, group_combine, group_every, group_expression, group_rename, ray with hit_group 1), no group patterns; the optional group_name of a group node (letters, digits, _; unique in the job) names the Houdini group, else its id; group_expression picks elements with one VEX expression such as @P.y > 0 (user-approved like VEX); group_transfer copies a group of input 1 onto input-0 elements within distance; group_delete/group_rename remove or rename an upstream group, and later nodes may not read the old one, forward-only in-job edges, literal typed params, <=20000 projected points per node. UV texture: fixed orthographic-Y vertex uv; uvunwrap: <=2048 input points, spacing fraction. polyextrude: PolyExtrude 2.0 on all faces as connected components (distance, inset, divisions, output_back). A normal SOP requires matching explicit OBJ normals on every returned corner. Default hip_bgeo_obj verifies HIP/BGEO/OBJ. hip_bgeo_glb adds a verified static GLB of the final SOP. Explicit hip_bgeo writes and verifies only HIP/BGEO; never edits current GUI. No arbitrary paths or Python; HScript only as user-approved node_ops expressions. Optional scene: up to 16 /obj objects that each show one polygon SOP node of the job with a literal transform and an optional earlier parent (job_geometry is then hidden). Optional textures: a COP2 graph (up to 24 of 44 curated cop_* nodes, square 64-1024 px, incl. cop_height_to_normal for tangent-space normal maps and cop_channel_pack for ORM maps) whose outputs are saved as PNGs (statistics in the reply) and can drive material textures. Optional final_check {scale, min_size}: measures the output at the size it gets later and reports faces lost there (ok, thinnest, too_small, turned, collapsed_points). Optional node_ops (right-click actions): spare float/int/toggle parms, channel relative references ch("../node/parm"), HScript expressions (user-approved like VEX; system/run/python/eval/file functions and backticks refused), Set Keyframe, bypass and hard lock; every driven parm must still evaluate to its requested literal. Optional wedge (minimal TOP): a Wedge TOP varies one float control of a job node over 2-6 values; ROP Geometry writes the output for each (ROP Mantra a PNG too with render true), Wait for All collects; at most 2 Houdini processes at once, outputs in artifacts/wedge, each variant read back. Optional exports: up to 4 files written by ROP Geometry (bgeo.sc/obj/ply/stl, one frame) or ROP Alembic (abc, frame range) or ROP FBX (fbx, one frame) output drivers saved in the HIP, run after reopening and read back against their node; copied into a new per-job folder of the user export folder when the server was started with BOUNDED_MCP_EXPORT_DIR. Optional make_hda: copy chosen job nodes into a new SOP HDA (artifacts/hda/<name>.hda) with promoted parms that drive inner numeric controls; verified by cooking an installed instance like the original output. Optional animation: keyframes (6 interpolations) and a CHOP network (16 curated chop_* nodes incl. cycle, slope, area, envelope, trigger and chop_export, an Export CHOP that sends one channel to a chosen object transform parm) on scene object transform channels, 24 fps, frames 1-240; render uses render_frame. Optional materials: up to 8 Principled Shader 2.0 materials from literal color/roughness/metallic/coat/sheen/transparency/opacity/emission values, assigned by output_material or a scene object material. Optional render: one Mantra PNG (render.png) of the job output from a literal camera/light, <=640x480, <=4x4 samples, rendered from the reopened HIP. surface_fit lays an accessory (input 0) along a surface (input 1) by a guide curve (input 2): each cross section moves rigidly onto the surface at clearance, placed by an attachment frame (origin, orient quaternion), optionally with one set of surface boneCapture weights per section (follow_skin); surface_fits in the reply gives gap_min, gap_max and the gap at every guide point, contacts and penetration. shape_follow carries parts (input 0) along with a light closed surface at rest (input 1) and moved (input 2, same points): one smooth motion, rigid_group pieces turn and move without distortion, pin_group ends stay; shape_follows in the reply gives the inner distance change of the rigid pieces, the gaps between parts before and after, and the stretch. Simulation nodes sim_cloth (optional pin_group = an upstream group_* node id with self_collisions 0, pin_strength = a point attribute 0-1 or pin_falloff = a fade-out distance for partly held points, proxy_points = solve a light copy and carry every input point along (up to 20000 points; cloth_src and cloth_weight name the three input points each one follows), keep_attributes up to 8 point attributes such as boneCapture; attach_group holds a group to the input-1 collider, stitch_group + stitch_target sew the nearest points at stitch_rest_scale 0-1 x their gap (0 closes it), an empty group stops the job; drape 1 uses Vellum Drape (a slowed solve, time scale .2); Post-Process on the end frame: subdivide none/catmull/loop with subdivide_depth 1-2 (up to 6x points per level), smooth 0-2 (spatial blur), thicken 0-4 (extrude by thickness x thicken, up to 3x points), then vertex normals are rebuilt; the reply has a cloth report for sim_cloth and sim_solver: pins (fixed, partial, free, strength_histogram, moves), edges (stretch), motion (speeds of the last frames, settled), contacts, seams (gaps between parts that touched at the start), proxy, and seconds), sim_softbody, sim_grains (Vellum), sim_solver (a Solver SOP with fixed per-frame steps, then optional layer steps: input 1 the lower layer that points are pushed collide_gap out of, input 2 the rest shape whose edge lengths stretch_iterations restores, pins as in sim_cloth) and sim_rigid (packed rigid bodies: pieces = connected parts or name values (string or integer) are packed and moved by fixed server VEX in a Solver SOP with gravity, y=0 ground, bounce, friction, density, initial_velocity and substeps 1-10; collision shapes are per-piece oriented bounding boxes, or bounding spheres for pieces in sphere_group; static_group pieces stay put; reply adds pieces, moving and the contact report contacts (sorted [a, b] pairs of piece names, ground, collider that came within 0.01 m), first_contact_frames, contact_count, contacts_truncated (over 500 pairs), end_intersections (pairs, ground and collider included, that still interpenetrate deeper than 0.005 m at the end frame; faces that only touch do not count) and max_penetration (deepest overlap in m); <=200 pieces, pieces x frame x substeps <=120000): input 0 is the geometry to simulate, optional input 1 a static collider (<=5000 points), the result is the shape at the literal end frame; simulated points at most sim_cloth 4000, sim_grains 5000, sim_softbody 4000, sim_solver 10000, sim_rigid 20000. sim_softbody interior pressure (default, a hollow skin that bounces like a ball) or struts (Vellum struts fill the body like a gummy: strut_stiffness 1-10000 default 30, struts_per_point 1-4, strut_damping 0-1 default .1; needs a closed surface with outward normals), with pin_group, pin_strength, pin_falloff and keep_attributes as in sim_cloth (pins need self_collisions 0); its summary has body (pins, struts, volume with its ratio, faces turned and folded, self_intersections at the start and the end, edges, motion, contacts, warnings) and the same contact keys as sim_rigid (pairs of the node id with ground or a collider part named by the collider primitive name, else collider; end_intersections counts Intersection Analysis points of the body against the collider at the end frame, no max_penetration). Optional rig: one bone tree (<=64 bones from literal world head/tail points) skinning one polygon node with Capture Proximity (1-4 influences) and Bone Deform, written as a skinned FBX (artifacts/rig/<name>.fbx) after reopening and read back for bone placement, rest positions and per-point weights. Not a finished character/terrain pipeline.',input_schema()),
 ('cop2_soil_job','NEW isolated128-square standard COP2 soil. Optional typed seed/frequency, linear RGB color_low/high, normal_strength and central roughness. Colors must be componentwise ordered and differ. No code/paths. COP2 plus Python auxiliary; own source HIP is reloaded and recooked, not COP-only regeneration.',material_input_schema()),
 ('textured_soil_job','NEW fixed UV box/ground with internally generated COP2 soil and built-in PrincipledShader2.0, saved as one HIP with known relative PNG references. No arbitrary paths, shader types or render request.',{'type':'object','properties':{'shape':{'type':'string','enum':['box','ground']},'material':material_input_schema()},'required':['shape','material'],'additionalProperties':False}),
 ('list_import_files','List the files (geometry bgeo, bgeo.sc, obj, ply, stl, fbx, abc; skinned glb for assembly_job; json skeletons and motions; png maps) in the user import folder, each with its SHA-256 that jobs ask for, (the folder the user set with BOUNDED_MCP_IMPORT_DIR when starting the server). No Houdini is started. Read them with file_import (not glb) / alembic_import nodes in sop_graph_job, or as assembly_job parts and skeletons ({file, sha256}).',{'type':'object','properties':{},'additionalProperties':False}),
 ('list_hip_files','List the .hip files in the user HIP folder (the folder the user set with BOUNDED_MCP_HIP_DIR when starting the server). No Houdini is started. Each file is scanned without loading it: needs_approval with reasons (session module, startup commands, Python expressions or nodes, command-running HScript, embedded or extra asset libraries) means Houdini opens it only after the user approves that exact file.',{'type':'object','properties':{},'additionalProperties':False}),
 ('inspect_assembly','NEW isolated Core job that opens the HIP of an earlier verified assembly_job, named only by its job ID, and returns what it depends on and where it can be edited; the earlier job is never changed. The HIP is copied alone into a new folder, only the files the scene names are copied beside it, and every part and variant must cook there as in the job: dependencies.files (path below $HIP, SHA-256, the node parms that read it), dependencies.external and external_count (0 and self_contained true: the scene needs nothing else), missing. parts gives each part object, its source, its nodes in cook order with what each is for and whether it is meant for editing; editable lists the parms to edit with their present values (part transforms, part files, morph weights), bones.listed the bones with parent, position and rotation, variants the parts each one shows. probes: one morph weight and one bone per skinned part changed for one cook, to show that the shape follows. Refused before Houdini starts when the job is unknown, unverified or its HIP changed.',{'type':'object','required':['job'],'additionalProperties':False,'properties':{'job':{'type':'string','pattern':'^[0-9a-f]{32}$','description':'job_id of an earlier assembly_job reply'}}}),
 ('hip_inspect_job','NEW isolated Core job that loads a copy of one .hip file from the user HIP folder, named as list_hip_files lists it; the original is never changed. Without cooking anything it reports the node tree: path, type, inputs, display/render/bypass/lock flags and parms that differ from their defaults (expressions as text, strings unexpanded), plus fps, frame range, cameras and lights. HIP files with code need the user approval (an elicitation prompt, or BOUNDED_MCP_HIP_AUTO_APPROVE=1 at server start).',{'type':'object','required':['file'],'properties':{'file':{'type':'string','maxLength':96}},'additionalProperties':False}),
 ('hip_edit_job','NEW isolated Core job that changes up to 32 parms of a copy of one .hip file from the user HIP folder and saves it as artifacts/edited.hip (the original is never changed), then reopens it and checks every value. Each edit names a node path and parm as hip_inspect_job reports them; only Float, Int, Toggle and Menu parms that are not locked, animated or expression-driven, outside locked assets; numbers inside strict limits and near the UI range (floats within 100 range-widths, ints within 2), menu tokens, a list for tuple parms. Optional render: a Mantra PNG (artifacts/render.png, <=640x480, 1-4 samples) through the given camera at a frame, with a new driver (the scene ROPs and their scripts never run); refused when nodes would write files while cooking. Same approval as hip_inspect_job.',{'type': 'object', 'required': ['file', 'edits'], 'additionalProperties': False, 'properties': {'file': {'type': 'string', 'maxLength': 96}, 'edits': {'type': 'array', 'items': {'type': 'object', 'required': ['node', 'parm', 'value'], 'additionalProperties': False, 'properties': {'node': {'type': 'string', 'maxLength': 800}, 'parm': {'type': 'string', 'maxLength': 64}, 'value': {'type': ['number', 'string', 'array'], 'items': {'type': 'number'}, 'maxItems': 4}}}, 'minItems': 1, 'maxItems': 32}, 'render': {'type': 'object', 'required': ['camera'], 'additionalProperties': False, 'properties': {'camera': {'type': 'string', 'maxLength': 800}, 'resolution': {'type': 'array', 'items': {'type': 'integer'}, 'minItems': 2, 'maxItems': 2}, 'frame': {'type': 'number'}, 'samples': {'type': 'integer', 'minimum': 1, 'maximum': 4}}}}}),
 ('hip_rig_job','NEW isolated Core job that adds bone chains to the rig in a copy of one .hip file from the user HIP folder and weights only chosen points to them; saves artifacts/edited.hip (the original is never changed). capture is the SOP whose output carries the capture weights (right before Bone Deform), rig the network that holds the bones (paths from hip_inspect_job); chains [{"parent": existing object, "bones": [{"name","head","tail"}]}] in world space in the capture pose; weights [{"group" (point or primitive group) or "names" (primitive name values), "chains","root_blend","from","radius","max_influences"}] as in assembly_job rig.chain_weights. A few fixed SOPs go in behind the capture SOP and its readers are connected to them, so the user nodes before it stay live and all other points keep their weights to the bit. Checked before saving and after reopening: existing objects keep parents and world transforms, the capture SOP gives the same weights, the skin does not move at rest, and turning each new chain moves only points in range (checks.probes). Refused when the rig is not in its capture pose at frame, inside locked assets, or when nodes would write files while cooking. Same approval as hip_inspect_job.',hip_rig_schema()),
 ('cloth_motion_job','NEW isolated Core job for a skirt, coat tail or cape: simulates the garment with Vellum over the MOVING body and gives a new skinned .glb in which the garment hangs on bones of its own that follow the cloth, with every motion as an animation. skin is a skinned .glb with body and garment (as for clothes_check); body names what the garment must stay outside of, garment one mesh. motions: walk, run, jump, squat, bend..., an animation of the file or a recorded motion, at most 4; each is simulated from the rest pose, a loop twice so that it closes. The top edge (hold metres) stays fixed to parent. columns x links bones are placed around the garment and moved so that the skinned garment comes nearest to the cloth and stays outside the body. The reply counts what breaks through before and after as clothes_check does; the file is written only when it got better (written, reason). The body keeps its weights, other meshes are untouched. One garment per call, about 1 to 4 minutes. In a game play the animations, or swing the new bones with spring bones. If it times out: fewer motions, or a smaller slow.',cloth_motion_schema()),
 ('assembly_job',SUMMARIES['assembly_job']+'NEW isolated Core job that puts verified parts side by side in one new HIP (artifacts/assembly.hip): up to 32 parts, each an earlier job output ({"job","sha256"}, the readback of that job verified) or a .bgeo/.bgeo.sc or skinned .fbx/.glb of the user import folder ({"file","sha256"}; a skinned file keeps its mesh, joints and per-point weights, is summarised before Houdini starts and refuses blend shapes unless morphs is given; the same file may be the rig.skeleton), with a literal translate/rotate/scale and a declared max_points (<=300000 per part, <=300000 together); a part with scale other than 1 (or with min_size) is also measured at its scaled size, for faces lost there (parts[].final_check); optional names keep only primitives whose name attribute is listed and optional groups only the listed primitive groups of the source (refused when a name or group is absent). Optional rig: bones rebuilt as Bone objects in /obj/Rig, either from a skeleton .json of the import folder ({"file","sha256"}; rig.add_chains [{"parent": existing bone, "bones": [{"name","head","tail"}]}] adds up to 128 bones in metres while the existing bones are checked unchanged, and rig.chain_weights [{"part","group" or "names","chains","root_blend","from","radius","max_influences" 4|8,"blend_chains","keep_attribute"} or {"part","group" or "names","weights_from":{"job" or "file","sha256","prefix"}}] weights only those points to the chains (radius in m fades the chains out to the imported weights; blend_chains true mixes the two nearest chains by inverse distance so neighbouring chains around a skirt blend smoothly; keep_attribute names a float point attribute 0..1 giving how much of the imported weights each point keeps; weights_from copies them point by point from a geometry with the same points), every other point kept to the bit; a list of bones, {"bones": list} or {name: bone}; each bone has id or name, a position as head/position/origin/translate, optional tail, parent (several roots allowed) and basis (a 3x3 rotation, rows or columns, one axis along the bone: it sets the roll, but only when every bone with a basis reads the same way, else no bone uses it; reported as basis_used and basis_reason; rig.basis {"read_as": "rows"|"columns", "along": "+X".."-Z"} declares the reading instead, so every bone with a basis takes its roll from it even where that axis does not follow the bone, reported per bone as an along angle, and export.joint_axes "skeleton" reads it the same way); other keys ignored; the position unit m/cm/mm is rig.unit or a top-level "unit" in the file (refused when they differ, m when neither); names outside letters, digits and _ become _), or without a file from the capture regions of the geometry itself (one root bone per region; ONLY for capture regions left at their defaults, otherwise refused: give a skeleton file); rig.parametric (with a skeleton file, not with add_chains) re-proportions the skinned parts from a joint table: joints [{bone, head and/or tail}] in metres, sections [{bone, scale}] radial 0.1-10, mirror {axis, pairs or replace ["_L","_R"]} fills the other side; bones not given are carried by their parent (head by its map, own length kept); each point, delta/position morph and capture transform moves by its bones\' affine maps with its own weights (unchanged, checked), topology unchanged, a neutral table checked to move nothing, then the table is the rig rest and every later check runs on it (reply rig.parametric: moved bones, length ratios, mirror error, per part largest shift, frames parents/direction/determinant); bones point along -Z in their own frame, so a test_pose or render pose rotate [x, y, z] (degrees on the own rotate of the bone object, added to its rest rotation) swings a bone with x or y and twists it with z; parts with skin true keep the boneCapture weights already in their geometry; skinned parts may capture different bones of the same skeleton (gear weighted only to a hand or head bone): their capture tables are matched by bone name to one table (the regions of the first skinned part in order, then the bones the other parts add), and each rewritten part is checked to keep its (bone, weight) pairs (reported in rig.aligned_regions); their capture transforms are renewed from the default regions of the built bones (Capture Proximity, then fixed unpack/copy/pack SOPs; recaptured: true, weights hash unchanged) and they are deformed by Bone Deform, so region shapes and bone rolls the geometry was first captured with do not matter; checked: every capture region names a skeleton bone, each region lies near its bone, the rest pose moves no point (<=1e-4), weight sums, influences and hash, and with test_pose (one bone rotated up to 90 degrees) Houdini deformation against linear blend skinning from the same weights (<=1e-3). Every source is checked before any worker, copied into artifacts/parts with its SHA-256 checked again, given its own /obj object, saved, reopened and compared part by part (point and primitive counts, topology and position hashes, transforms, weights). Optional per-part morphs: blend shapes from 3-float point attributes already in the geometry, named by a list or a prefix (morph name = rest of the name), kind delta (offset from P) or position (target), at most 16, or taken from another geometry that lies on the part (from: {job, sha256}), so shapes sculpted on an unrigged mesh reach a rigged one; parts[].morph_faces names the combinations that turn faces over; built with fixed Attribute VOPs (no code) into Blend Shapes (weights blend1..N, all 0 at rest) before skinning, each checked at weight 1 against its attribute (<=1e-5). Optional variants (up to 32 visibility sets, each a list of selectors "part" or "part:Name" by primitive name attribute) and rules (up to 64, applied once each in order to every variant: hide some selectors when any when selector is visible, unless any unless selector is visible; empty when = always): each variant is built as a hidden /obj/variant_<id> object merging the final part outputs (skinned and morphed) and checked by primitive count against the visible parts; names the geometry lacks are refused. Optional export {"format":"fbx"|"glb"} or {"formats":["fbx","glb"]}, split_names, joint_axes: after reopening, ROP FBX writes artifacts/export/assembly.fbx (ASCII) and/or the server writes artifacts/export/assembly.glb (glTF 2.0, plain Python: triangles, normals and uv when present, JOINTS_0/WEIGHTS_0 with the 4 largest weights renormalised and the trimmed share reported, POSITION morph targets named in mesh.extras.targetNames (export.morph_normals true or Normal SOP settings {add_normals_to, cusp_angle, weighting} also writes their NORMAL deltas), metres, Y up, a uv2 attribute as TEXCOORD_1), each with the rig bones and every visible part as a mesh part_<id> (skinned parts with their weights and a blend shape per morph; others static); split_names true makes one mesh per name attribute (part_<id>__<Name>) so a game can toggle names by mesh; joint_axes bone (Houdini bone frames, default), world (GLB joints at the bone heads without rest rotation), skeleton (the basis/rotation/matrix/quaternion of each bone in rig.skeleton; rows or columns found from the bone directions over the whole file, else refused) or {"reference":{"file","sha256"}} (a .glb of the import folder: the world rotation of each joint named like a bone and the nodes above its root; unmatched names and position differences reported); whatever the axes, inverse binds follow the joints (rest moves nothing), and export/joint_axes.json lists per joint the Houdini bone frame, the GLB joint frame read back, the rest delta D (joint = bone x D, 3x3 column-vector convention, columns = local axes in world) with its angle, and the parent-local rest rotation (reply glb.rest_deltas: largest angles and the convention) and rig.test_pose is checked on the GLB by rotating only that joint; mesh_names part (default) or name (the name value with split_names, else the part id; clashes refused); materials (up to 32 Principled Shader 2.0 values: base_color, opacity, roughness, metallic, emission, double_sided, PNG textures from the import folder copied next to the export) with material_assign (part, optional names) become one GLB primitive per shop_materialpath, mapped to pbrMetallicRoughness with unmappable values reported, a default material otherwise, textures embed or file; ROP FBX writes them as Phong with their texture files; with variants also export/variants.json (the meshes each variant shows); colliders (up to 64 {bone, shape sphere|capsule, radius, center or start/end} in rest world metres) go into the GLB joint extras (read back) and export/colliders.json; accessories (GLB: [{id, bone, parts, optional chains}]: skinned parts on rig.add_chains go to accessory_<id>.glb with a skeleton of their own in the space of the body bone, and the joint order, parents and rest of the body skeleton in assembly.glb are compared with rig.skeleton); hierarchy (GLB: up to 64 {mesh "part" or "part:Name", optional origin [x,y,z] world metres or "center", rotate, and parent (another static mesh) or parent_bone}: a pivot and a parent node for each static piece a game moves on its own; the mesh stays in place, and the parent, the parent-local transform and the world vertices are read back and compared in export.glb.hierarchy); attachments (up to 64 {name, part, primitive, barycentric [a,b,c], bone, optional corners [i,j,k] of that polygon and offset along its normal}: a point on the part surface at rest with a right-handed frame, Y the face normal and X the edge corner 0 to 1, given in world and local to the bone (position and quaternion [x,y,z,w]; the bone frame is the GLB joint read back, so joint_axes applies), checked in the triangle, on the face plane plus offset, determinant +1, bone x local = world, GLB joints unchanged in number; export/attachments.json); render (sop_graph_job render settings plus a pose of up to 16 bone rotations) draws one Mantra render.png of the checked scene while the exported files stay at rest; vertex_colors true writes Cd and Alpha into the .glb; glb_patch {reference: {file, sha256} of the .glb a skinned part came from} writes export/patched.glb, that file with only its skin replaced (its joints plus one node per added bone, inverse binds, JOINTS_0/WEIGHTS_0 for each original vertex, found through the glb_mesh/glb_primitive/glb_vertex point attributes every imported GLB point carries) while every other byte, buffer view, node, mesh, material and image stays as it was (read back and compared). The reply gives stages (seconds of input_check, assembly, reopen, export, report, final_check); a failed or timed-out job names the Failed stage, and a client that sends _meta.progressToken gets notifications/progress at each stage. Each file is read back without Houdini import: the FBX as text (bones, bind positions, vertices, weights, morph offsets; offsets ROP FBX leaves out below about 1e-6 counted as dropped_points), the GLB by a checking reader (glTF structure, then positions per polygon corner, normals, uv, weights, morph offsets, joint and inverse bind matrices); copied into a new <export dir>/<job id> when the server was started with BOUNDED_MCP_EXPORT_DIR.',assembly_input_schema()),
 ('sop_graph_estimate','Check a sop_graph_job request without running it: same arguments as sop_graph_job. Starts no Houdini and does not use the job budget. Returns the projected points of every node, the output and the whole graph against the limits (per node, per graph, node count, connections), simulations (end frame in seconds, collider, for sim_rigid the most pieces its frame x substeps allow, group_points: how many points each pin, attach or stitch group holds, or the reason why only Houdini can tell, which groups are checked when the job cooks), hints (fields that pass but are probably not what was meant, each with its path) with the headroom left; or the same located refusal sop_graph_job would give (error.data.path).',input_schema()),
 ('assembly_estimate','Check an assembly_job request without running it: same arguments. Starts no Houdini and does not use the job budget. Returns each part with the point and primitive counts its earlier job recorded (for a skinned .fbx/.glb its meshes, joints and weights; a .glb also gives each joint head and the skinned mesh bounds in metres, to place add_chains, colliders and a render camera), the scene totals against the limits and the checked rig and export, or the located refusal (names, groups and bones the files cannot meet are refused here).',assembly_input_schema()),
 ('server_status','Light status of this MCP server; starts no Houdini and does not use the job budget. Returns server_instance (new for every server process) and process_id, started_at, uptime, idle time before this call, idle_timeout_seconds (null = no idle limit), the job budget used and remaining, the last job (tool, request_sha256, succeeded/failed, job_id) and, for each folder library (import, hip, hda, export, labs), enabled/readable and a state: ready, directory_unset, not_absolute, not_found, not_a_directory, not_a_file, access_denied, not_writable or scan_failed, with the action the user takes first. It also returns code (sha256_at_start of the server files, git_commit_at_start, and changed_on_disk_since_start: true means this process is older than the files on disk and the user restarts the MCP server), tools (the tool names this process serves) and features (the optional keys of assembly_job parts/export/chain_weights and of the simulation nodes) and limits (per tool: the largest accepted counts, points, bytes and the job time limits in seconds, read from the same constants that refuse a request; plan and split work with them before you send a job). No paths or file names. Use it first to check that the server has the features you need, and to tell a dropped client connection from a failed worker.',{'type':'object','properties':{},'additionalProperties':False}),
 ('usage_guide','How to use this server, by goal; starts no Houdini and does not use the job budget. Without arguments: the working steps, the topics, the rules and what needs approval. With {"topic"}: the call order for that goal (geometry, large_mesh, equipment, contacts, projection, cloth, softbody, turnaround, sculpt, shape_keys, review, bake, uv, rigid, fit, lod, groups, textures, surface, render, assembly, proportions, check_files, variations, weights, parts, sections, expressions, clothes_motion, sound, character, pictures, hip, hda, requests, folders), or the full description of sop_graph_job or assembly_job, which some clients cut short. Read the topic of your goal before the first job.',usage_schema()),
 ('sop_graph_examples','Worked sop_graph_job requests for common goals; starts no Houdini and does not use the job budget. Without arguments it lists the examples (cloth_drape: drape a cloth over a body, settle, clean, GLB; cloth_pinned: a cloth pinned at one end that falls over a body; cloth_attach: a skirt held to a body at its top ring; cloth_stitch: two panels sewn along an edge; cloth_layer: a fine garment draped by a light copy over a lower layer; body_hang: a filled closed shape held at its top, with a strap that follows; turnaround: a quad base body with a colour texture from front, side and back pictures; paint_mesh: a texture for a body you already have from its four views; sculpt_form: a head built from volumes and shaped with symmetric brush strokes; head_on_body: a head made on its own put on a figure, with a neck between; head_split: head and body as two files with their own uv; clothes_from_body: a fitted garment from the faces of the body; shape_keys: sculpted changes kept as named shapes and applied at any strength; bake_detail: a light mesh with automatic uv and baked normal, AO and wear maps; uv_layouts: automatic uv in several patterns, the best kept, with a page to compare them; layered_surface: paint, rust and dust layers on steel as a tiling PBR set; worn_prop: paint worn off at the baked edges of a model; rigid_drop: boxes and balls falling with a contact report; lod: levels of detail with exports; quad_light: fewer polygons, still quads, with the same look; group_transfer: a group from where two meshes meet; surface_fit: a ring fitted around a limb with the gap read all around; pbr_textures: a tileable albedo, normal and ORM set). With {"name"} it returns the steps, what to change for your own model, and a full request that passes sop_graph_estimate. Read one before building a pipeline you have not built before.',examples_schema()),
 ('job_result','Read an earlier reply again. {}: the newest ids with tool and state (after a lost reply). {"id"}: its short reply. {"id", "path"}: one part of the full reply. {"request_sha256"}: look up the finished result of an earlier tools/call in this server process by its request_sha256 (every job reply carries it; it is SHA-256 of {"arguments":...,"name":...} as JSON with sorted keys, no spaces, UTF-8). Returns the same result content, or status unknown when this process never finished that request. Use it after a lost reply instead of sending the job again. Starts no Houdini; the last 32 results are kept in memory only.',{'type':'object','properties':{'id':{'type':'string','maxLength':10,'description':'id of an earlier reply, such as r12'},'path':{'type':'string','maxLength':200,'description':'part of the full reply, such as files or simulations[0].cloth; * for all of it, request for the arguments'},'request_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'}},'additionalProperties':False}),
 ('assembly_controls_job','Declarative controls for a rigged model, re-proportioned, re-captured and re-exported per condition in one call. assembly: assembly_job arguments with rig.skeleton, skinned parts and a GLB export (no rig.parametric, no add_chains). controls (up to 16): {name, min, max, default, drives: [{bone, head [dx,dy,dz], tail [dx,dy,dz] (metres per unit), section (radial scale per unit)}]}; several controls on one bone add up. Optional mirror as rig.parametric.mirror. conditions (1-3): {name, values {control: value within min..max}}. Each condition becomes a rig.parametric table and its own assembly_job (a new Houdini process: capture renewed from the new rest, morphs and weights carried, files written and read back, all assembly checks); the defaults run first and again last (so up to 5 Houdini runs, one call, one budget job; allow several minutes). Then, without Houdini, each condition GLB is compared with the defaults (largest change by vertex and morph) and the closing defaults run must equal the first exactly (every vertex, morph, weight and joint, <=1e-9) or the call fails. Every condition is validated and its sources checked before the first run.',controls_input_schema()),
 ('compare_skinned','Compare two skinned glTF binaries without Houdini (no job budget): base and target are each a .glb of the import folder ({"file","sha256"} from list_import_files) or a .glb export of an earlier verified assembly_job ({"job","sha256"} as its reply listed under export.files). Any exporter\'s triangle GLB is read (separate vertex arrays per primitive, several skins, morph names from mesh.extras.targetNames). Meshes pair by name or the meshes pairs; vertices by index (match index) or by nearest rest position (match position, match_tolerance, ties by normal and uv). Per mesh it returns the largest difference, the vertex that has it (index in each file and its primitive and vertex in that primitive) and how many exceed tolerance for: rest positions as stored, rest skinned positions (weights x joint world x inverse bind, so other joint axes with matching binds read the same), each morph target alone, each joint weight (as shares by joint name); per joint the world rest and inverse bind difference; optional pose (up to 16 joints rotated about world X, Y, Z at their head, carried to the joints below) compares posed skinned positions too. within_tolerance sums it up.',compare_skinned_schema()),
 ('compare_rebind','Check without Houdini (no job budget) that a skin was only bound again to moved bones: base and target are two skinned .glb as for compare_skinned. A moved joint is expected here, not a difference. It returns together: only_bones_moved (at least one joint moved and everything else stayed), positions_unchanged (largest difference of the stored and of the skinned rest position, with its vertex), influences_unchanged (the non-zero influences of each vertex and their shares), every joint whose world rest matrix changed (world_base, world_target, head_moved in metres, turned_degrees, how many vertices follow it), stale_binds (the joint moved but its inverse bind did not follow, so its vertices leave their place at rest) and rows with the original position and the influences of both files for vertices you name, or for those that follow the moved joints most. Use it after assembly_job re-binds a part to another rig.skeleton; use compare_skinned for any other difference and for morphs.',file_tool_schema('compare_rebind')),
 ('motion_check','Pose a skinned .glb through a motion without Houdini (no job budget) and measure every time: ground (height of the lowest vertex of each named vertex set above its ground height, negative below it, and times when every set is above it), faces (in each named face set: faces turned over against the way their joints carry them, edges folded past 90 degrees, faces without area, with the lowest normal dot products) and the determinant of each joint rotation (1 expected; below 0 mirrored). motion is an animation of the .glb itself or of another .glb with the same joint names, a .json of the import folder {"joints","times","matrices":[time][joint][16]} (for example recorded in a game engine; space world or local, matrix_order column_major or row_major), or those keys inline for a few times. Vertex sets are chosen by mesh with joints and min_weight, vertex ranges or a rest box. findings lists what was found; summary names the worst time, vertex, face or joint. Up to 240 times and 2000000 (vertices + faces) x times per call. Morph targets are not applied.',file_tool_schema('motion_check')),
 ('measurement_report','Tie measurements made outside this server (a game engine, another program) to the files they are about, without Houdini (no job budget), and count pixel differences. files names each file with its SHA-256 (import folder or a verified job, for example its render.png), checked again; images compares pairs of PNG files of one size: differing pixels, largest and mean difference, and the silhouettes chosen by mask (alpha, brightness or distance from a background colour) as pixels in both, only in base, only in target, overlap, bounding boxes, centroids and their shifts; measurements compares each value or 2D/3D landmark with expected and tolerance or min and max. within_limits, outside_limits and without_limits sum it up and report_sha256 identifies the report. It does not verify the measured values themselves and writes no file.',file_tool_schema('measurement_report')),
 ('clothes_check','Do clothes and ornaments break through the body while the character moves, and fix it, without Houdini (no job budget). skin is a skinned .glb with body and clothes in it; body and clothes name its meshes (or {mesh, materials} for parts of one mesh; clothes also rigid for hard ornaments). motions: ready ones made from the skeleton of any two-legged character (walk, run, jump, squat, raise_arms, bend; default walk, jump, squat; joints names the leg and arm joints when their names are unusual), animations of a .glb, or sampled matrices as in motion_check. At every time it counts inside_body (clothes under the body surface, and passed_through: loose cloth a limb went through) and body_showing (covered body in front of the clothes), with the worst place, time and joint. fix {} then writes a NEW .glb: failing vertices take over the weights of the body under them, only as much as needed and fading out (blend); body faces that still touch and are safely covered are taken out (hide touched, covered or none; margin from a hem); everything else keeps its bytes. The written file is read back and checked again: fix.before, fix.after, warnings, and fix.job + fix.sha256 for later calls; the source stays as it was. Up to 240 times and 1500000 vertices x times; one garment per call is fastest, 1 to 4 minutes with fix. Bones a game moves by physics stand still in the ready motions. Long skirts and capes in deep squats need swinging bones (assembly_job rig.add_chains) or cloth too. Morph targets are not applied. openings names faces that only close a neck, sleeve or hem; they are not judged. measure {} adds crossing faces (new or deeper than at rest) and the smallest distance. since, an earlier version of skin: only what differs is looked at again.',file_tool_schema('clothes_check')),
 ('clothes_fit','Move clothes that cut into the body outwards by changing their shape at rest, without Houdini (no job budget). skin is a skinned .glb with body and clothes; body and clothes name its meshes as in clothes_check. At rest, and at every time of motions when given (ready ones such as walk, animations, sampled matrices), every place of the clothes that lies inside the body or closer than clearance is moved out; the moves go back through the weights into the rest shape, run out smoothly over blend, take both layers of thick cloth along, and move hard ornaments (rigid) as a whole. Only positions and normals of the named clothes change. Returns places too close before and after, the largest move and stretch, and a new .glb. For tight sleeves, trousers, coats over legs; a loose skirt in a squat needs cloth_motion_job.',file_tool_schema('clothes_fit')),
 ('weights_check','Find where bad skin weights tear a skinned .glb apart in motion and correct only those places, without Houdini (no job budget). Every edge is compared with its length at rest through motions (ready ones: walk, run, jump, squat, raise_arms, bend; or as motion_check). Returns per mesh the bad edges and per area: centre and radius at rest, the worst edge with both vertex numbers and their weights, the joints that pull it apart, and stray_patch when a joint works far from its own place. fix {} takes stray patches out and evens weights out around bad edges only; fix.rules say it exactly for a place (near + radius, following, vertices): only or never these joints, follow one joint, hold. Writes a new .glb (all else unchanged), reads it back and measures again. colours "stretch" or a joint name also writes a .glb coloured by it; picture shows the worst moment.',file_tool_schema('weights_check')),
 ('picture_compare','Lay reference pictures over a model and say where they differ, without Houdini (no job budget). model is an upright .glb or .obj facing +z (import folder or an earlier job); pictures are PNGs with a plain or transparent background, each with views: front, left, back, right, side, top, bottom, turn<degrees> (turn30, turn330, turn30up20), or several figures on one sheet in reading order (front_left_back_right). Up to 12 views, for example a turn in 30 degree steps. Per view: overlap of the outlines, mean_gap in metres, outline (places only the picture or only the model covers: thickness, and at, the place on the model, which fits a sculpt stroke) and colour (places whose colour differs, for a model with materials). The reply holds numbers only; show [views] adds an image with picture, model and difference side by side, close_up {view, center, size} one place, such as the face, larger. parts: how much each view shows of an ear or a hand and what hides it. landmarks: how far corners of eyes, nose tip or chin are off, in space. Models up to 1.5 million triangles. For a picture of only the hair or the head name model.meshes or model.box. Use it after every change until the pictures are met.',file_tool_schema('picture_compare')),
 ('picture_trace','Turn lines seen in reference pictures into paths in space on the model, without Houdini (no job budget). model and pictures as in picture_compare. Each line has a view and points [x, y] as shares 0-1 of the whole picture, or of a close_up square of picture_compare, which is more exact. It is laid on the surface seen there (lift: metres off it); with also, the same line in a second view at least 20 degrees away, it gets its true depth beside the surface too (loose hair, ribbons). The path of each line is ready as path of a sculpt stroke, points of a curve node or of a chain of character_rig. Use it for hems, seams, belts, hair locks and places to sculpt.',file_tool_schema('picture_trace')),
 ('picture_fit','Correct a finished model until it agrees with reference pictures of it, without Houdini (no job budget): it draws the model, compares, moves places softly, compares again, and returns only the best state as a new file with what could not be met. model and pictures as in picture_compare; all pictures count together, so give several directions. move says which meshes or box may change (hold a finished face still by leaving it out), landmarks [{name, at, drawn: {view: [x, y]}}] pull corners of eyes and mouth, nose tip or chin to where the pictures draw them; symmetry changes left and right alike. It stops at goal, at stretch (surface bent too much), or when nothing gets better. Uv, materials, bones, weights, morphs and animations stay. It corrects proportions and outlines of a shape that is already near, not missing parts or hollows; hair is hair_locks. Look at the result with picture_compare show, then mesh_untangle.',file_tool_schema('picture_fit')),
 ('character_rig','Give a character bones and skin weights and join its parts into one skinned .glb, without Houdini (no job budget). parts are .glb files (jobs or import folder) that stand as worn, each with bind: body (the bare body with the arms held away; its shape gives 21 joints from hips to toes), follow (clothes take the weights of the body under them), rigid with bone (eyes, a buckle, short hair) or chains with places from root to tip (long hair, a cape: bones of their own for a game to swing). material gives a part colour, normal and ORM textures from earlier jobs. The reply shows the joints in an image and says how each was found; joints replaces places, write false only shows them. naming: plain, mixamo, unreal or vrm. The file is read back and bent in test poses (poses: how far edges stretch). Next: clothes_check with {"job", "sha256"} of the reply. Fingers get no bones; for morphs, variants, colliders or FBX use assembly_job with the exported file.',file_tool_schema('character_rig')),
 ('character_swap','Exchange meshes of a finished, skinned .glb and keep its bones, animations and all other meshes, without Houdini (no job budget): a new head, other hair, a garment with another uv or fewer faces, without rigging or simulating again. model is the finished .glb (character_rig, cloth_motion_job, assembly_job or import folder). parts are .glb files that stand as worn on model at rest; name of a mesh of model replaces it, another name adds one. A part moves with bone (head, a buckle), or takes the weights of the nearest place of the mesh like (default: the mesh it replaces, so a new garment keeps bones it got from cloth_motion_job). material puts textures of earlier jobs on. remove takes meshes out. Textures and vertices nothing uses any more leave the file. It is read back: untouched meshes, joints and animations are compared with the old file, new parts stand where they were given (largest_move_at_rest). Morph targets of new parts are left out. Next: clothes_check for what moves, picture_compare for the look.',file_tool_schema('character_swap')),
 ('parts_check','Check many part files at once before any job, without Houdini (no job budget): is every file there and readable, how large, closed, facing outwards. For .obj, .stl and .glb it gives points, faces, size and every problem of every file in one reply: missing (with files of a similar name), changed, inside out (whole or some pieces), single faces turned against their neighbours, faces without area, the same file twice, a size that suggests other units. Then it plans sop_graph_job calls within the limits of a node and a job: which parts go together, which are reversed, a file that is too large split along its groups. requests true writes each job ready to send, with exact max_points and the name of each part.',file_tool_schema('parts_check')),
 ('expression_morphs','Give a finished face blinking, mouth shapes and moods as morph targets, without Houdini (no job budget). model is an upright .glb facing +z; meshes names its face mesh, then lashes or brows of their own. Give a few places seen from the front in metres: the corners and edges of an eye, the corners of the mouth, a brow; the other side is mirrored, or give both. Makes blink, blinkLeft, blinkRight, aa, ih, ou, ee, oh, happy, angry, sad, relaxed, surprised (the VRM names), or your own from sliders (close_l, close_r, close_at, open, wide, corners, brow_height, brow_tilt). Painted eyes close too, because edges are laid along the lids; cut_mouth cuts a closed or painted mouth open and puts a dark inside behind it. Skeleton, weights, animations, other meshes and morphs stay. A picture shows every expression.',file_tool_schema('expression_morphs')),
 ('section_loft','Make smooth quad parts from a series of cross-sections along a path: torso, sleeve, trouser leg, horn, handle, bottle, petal, wing, cape. Without Houdini (no job budget). Each section has a place, a size (width, depth, or front and back apart; power from oval to box) or a drawn outline, a turn and a direction; the surface passes through every one. sides and rows set the faces, ends are flat, round, point or open, thickness gives cloth an inner side, open makes a sheet, mirror adds the other side. Up to 64 parts in one call, each a group with uvs, all facing outwards. Writes a .glb (for picture_compare, character_rig) and an .obj with the quads for the node job_output (format obj) of sop_graph_job; tells the size, whether each part is closed and where a surface folds into itself.',file_tool_schema('section_loft')),
 ('hair_locks','Make hair from paths, without Houdini (no job budget): each lock is a closed, flat strand that runs to a point, written with uv as a .glb. locks [{name, path from the root to the tip, width, thickness, root, tip, belly, ridge, twist, length, sections, mirror}]; sections set width, thickness and twist at places along the lock; groups change several locks by factors (length, width, thickness); paths come from picture_trace or are written by hand. fill blends locks between two others around the head, so a few drawn ones make a full head. With head, locks are pushed out of the head and shoulders, and cap lays a layer over the skull so no skin shows. center is the middle of the skull. fit {pictures} moves the locks until the outline of the hair meets the drawn outline of front, side and back pictures, and returns the paths; with color (the hair in light and shade) every lock alone is also tried with another tip, middle, length and width against all pictures, fringes in front of the face included, and not_met names what is left. check in the reply names locks that sink into others or pass through them (separate lifts them apart), how far the hair lies off the head and, with covers, how much of eyes and brows the hair hides per view. uv shared: one drawn strand serves every lock; own: a column each; packed: a place for each in its true size, for paint. The reply has the triangle count, warnings and chains, ready as chains of character_rig (long hair that swings). Look with picture_compare, change numbers, send again.',file_tool_schema('hair_locks')),
 ('mesh_deform','Move only a part of a finished .glb or .obj, however large the rest is, without Houdini (no job budget): up to 1.5 million points and triangles, any number of bones. model alone lists meshes, sizes and joints. edits run one after the other: {do: move, rotate, scale, inflate or smooth, region, ...}; region picks points by meshes, box, sphere, path, points (numbers), bones or a seed on the connected surface, and fade lets the change run out softly. hold names regions that must not move. Only positions and normals there change: point order, faces, uv, materials, bones, weights, morphs and animations stay; the new file is read again and compared (checked), and not kept when anything else differs. Freer shapes: take writes the region as a small .obj (at most 20000 points for Houdini) -> sop_graph_job with job_output {format obj} and nodes that keep points and faces (sculpt, bend ...) -> the edit put_back {part, result} lays it onto the large model under the old point numbers. Read turned_faces and warnings.',file_tool_schema('mesh_deform')),
 ('mesh_untangle','Find where a mesh goes through itself (thighs, armpits, folds of cloth) and push the two sides apart there, without Houdini (no job budget). model is a .glb or .obj (import folder or an earlier job); meshes or box narrow it down. Without fix the reply has the number of crossings and the places with their depth, deepest first. With fix the buried points move half of the way out, the other side the other half, the points around follow softly, and a new file is written: uv, materials, bones, weights, morphs and animations stay, only points and normals change. gap is the room left, most the farthest a point may go. crossings_left and left say what stayed. It looks at each mesh alone, in the rest pose: clothes against a moving body is clothes_check. Unconnected pieces of a mesh count only with separate_pieces.',file_tool_schema('mesh_untangle')),
 ('variation_check','Check one model in several shapes and expressions against its base, in one report, without Houdini (no job budget). base is a .glb or .obj; states are other files with the same points and faces or morph values of a file (a body type at 0, 50, 100 %); expressions are morph values tried on the base and on every state. Asked for by name: identical (a state must be the base exactly), fixed (faces that must not move), attachments (a part keeps its place on a surface: lifted, sunk, slid), crossings (faces of a and b, or of a itself, that go through each other: places that are new, continued or resolved, with depth before and after; joints name boxes where the overlap is meant, everything else is a pierced surface; pairs of face numbers as the file has them) and sway (collision shapes of spring bones still fit the body, chains do not start inside them), and eyes (does an eye close when the morphs of closed_by add up to 1, do the lids keep their depth, does the iris keep its shape). combine adds every expression of one list to every one of another, such as a one-eyed blink to each mood. A state is set against the base with the same expression, an expression of the base against the base without it. ok is false for a new or deeper pierced surface, too deep a joint, a shifted attachment, a moved fixed point or any difference in identical; crossings the base already has are listed, not blamed. Everything is measured at the rest pose; moving clothes: clothes_check. To push crossings apart: mesh_untangle.',file_tool_schema('variation_check')),
 ('array_changes','Say which arrays of a new .glb or .obj differ from the file before, return only the rows that changed, and confirm that all else stayed, without Houdini (no job budget). base and target are files of the same kind (import folder or an earlier job); pairs takes up to 32 of them at once and returns a short list: name and hash of each file and only the parts that changed; every array is compared number by number: points, normals, uv, colours, joints, weights, faces, tangents and morph targets of each mesh, inverse binds, animation times and values; nodes, materials with their pictures and extras too. Arrays are named as mesh.POSITION, mesh.morph.blink.POSITION, skin.0.inverse_binds (mesh.1.POSITION for the second primitive); an .obj has points, uv, normals, faces. expected names what was meant to change, with * for any text, or with ranges of rows: anything else that changed is unexpected and makes ok false; [] means nothing may change. changed gives per array how many rows, ranges, the largest change, and values [row, numbers] of target or as difference (rows sets how many; job_result path changed[0].values reads them). write true puts every changed row into changes.json. Rows are paired by number, so points in another order count as changed: then compare_skinned with match position.',file_tool_schema('array_changes')),
 ('skeleton_check','Do the bones that clothes and ornaments bring along fit the skeleton of the body, and which parts suffer where they do not, without Houdini (no job budget). body is a skinned .glb; equipment are other skinned .glb files put on it; further skins of the body file are checked too. Joints are paired by name (rename for those that differ on purpose): missing in the body (with the joint it probably is), two of the same name, another parent, another place, turn or size at rest, another inverse bind. For each mesh: how many vertices would jump and how far when it is put on the joints of the body, and how many follow a joint the body does not have. ok is false when a joint that carries weight, or one above it, does not fit; unused joints are listed only. Nothing is changed. After the correction: compare_rebind, clothes_check.',file_tool_schema('skeleton_check')),
 ('motion_contacts','Which parts of a moving character go through each other, when is it worst and at which faces, without Houdini (no job budget). skin is a skinned .glb; parts are 2 to 16 of its meshes, or some faces of one: by materials, by the joints they follow (a forearm of a body in one mesh), by a box at rest or by face numbers. Every two parts are tried, or only pairs. motions as in clothes_check: ready ones for two legs, animations, or sampled matrices, such as those recorded in a game. What goes through each other at rest already is listed under crossing_at_rest and counts only when it gets deeper. contacts has one entry per pair, the worst first: worst with depth, motion, time, place, triangle numbers of both meshes and the joints they follow, how many faces cross, the first moment, and spans of time with a contact; clear names the other pairs. ok is false when there is a contact. With before = an earlier version of the file only the pairs that got new, worse, better or clear are described. Nothing is changed. For clothes on a body, with a repair: clothes_check.',file_tool_schema('motion_contacts')),
 ('skin_update','Change only what moves a finished, skinned .glb and keep everything else, without Houdini (no job budget). weights: per mesh, rows [[vertex, {joint: share}]] or from = another version of the file with the same points, edited elsewhere, of which only the weights are taken (vertices limits them). joints: new places at rest (to, move, or from another file); children stay or follow; the inverse binds are made to fit so that the shape at rest stays, and translation keys of animations move along. A NEW .glb is written, read back and compared with the old one array by array; it is NOT kept when anything outside the request differs (points, normals, uv, morphs, faces, materials, other weights) or a point moves at rest by more than rest_tolerance. changed lists what differs. Joints are not turned, added or renamed: character_swap or assembly_job do that. To repair tearing weights: weights_check fix; to compare two files somebody else made: array_changes.',file_tool_schema('skin_update')),
 ('motion_sound','Make the sound of bells and hanging ornaments that fits a motion, without Houdini (no job budget) and without recordings: one WAV per motion, up to 4 (motions as in clothes_check). items hang from a joint of skin at a place (at, rest pose): kind bell has a loose ball inside, pieces are tags or plates that strike each other; clothes pushes them. Their swing is worked out from the motion, and time and speed of each hit make the sound. sound says what the thing is: preset (clear_bell, gamelan, wood_tag, clappers, glass_chime, clay_bell, metal_charm) and shape, material, size, thickness, pitch, ring, beat, bright, hard. An item can bring hits [[second, speed]] from another simulation instead; then no skin is needed. Files often hold the waist still: the lower foot is then put on the ground (ground) and every step shakes the body a little (jolt). The reply has the WAV files, hits and hardest hit of each item, and a page for the user (open) with sliders for every sound; you cannot hear it, so let the user judge and pass on the text the page gives back.',file_tool_schema('motion_sound')),
 ('model_look','Draw a finished model without Houdini (no job budget) in its plain colours and as grey clay, each view of both at the same places, to tell a wrong form from a wrong texture. model is a .glb or .obj standing up (+y) and facing +z: file of the import folder or job, with sha256; meshes and box take a part of it. One picture comes back: a column per view (views, by default front, turn45, left, back), a row per look (looks: colour without light, clay, facets = clay with flat faces, lit = colours in light). Wrong in clay: correct the form. Smooth in facets but wrong in clay: the normals. Right in clay and wrong in colour: texture, uv or material. close_up {center, size} shows one place larger in every view. The rest pose is drawn; textures inside the .glb as PNG are shown, holes of alpha MASK and BLEND too (half see-through counts as a hole), JPEG textures only on the page. page true also makes one HTML file for the user, both looks side by side turning together, where they mark what is wrong with form or colour and get a text to paste here; open false only makes it. To lay reference pictures over a model use picture_compare. Nothing is changed.',file_tool_schema('model_look')),
 ('motion_view','Show the user where clothes and body go through each other while the character moves, without Houdini (no job budget): a page in their browser that plays the motions, colours those places by depth, has a strip of all times, a list with the deepest first, and a button to the worst moment. skin, body, clothes, motions, joints, fps, tolerance, cover and reach as in clothes_check, and the same findings; nothing is changed. The user marks places as repair or fine and writes notes on the model; the page then gives a text to paste here, or a JSON file that review_import reads (without review). The page is a single file that loads nothing from the network, so it also opens on another computer without this server; it holds the 3D model. open false only makes it. The reply has ok, the deepest places and opened (false: tell the user the page file). Call it when a person should judge, or to show the result of a fix.',file_tool_schema('motion_view')),
 ('soft_motion','Make soft places of a character (belly, thighs, calves, upper arms, cheeks, any place you name) lag behind the motion and settle after a landing, without Houdini (no job budget). skin is a skinned .glb, mesh its body; places are belly, thighs, calves, upper_arms, found from the skeleton and the thickness of the body, or your own: name, from (a point under the skin, metres at rest), reach, and mirror for both sides (cheeks need this). The tissue of each place is worked out once and becomes 3 to 6 morph targets, each a damped spring driven by the speed changes of its joint. How fast and far a place swings follows from the thickness of its soft tissue; fat 2 is twice as much, muscle .7 puts muscle under the fat (tension 0 slack to 1 tensed), hertz and settle set it by hand, amount and limit the size. gain in the reply tells where the motion hits the own frequency of a place. follow names tight clothes that swing along. Writes: the .glb with the new morphs, the swinging baked into all its animations, NAME_springs.json and soft_motion.gd, a script that drives the morphs live in Godot 4 for any motion. Skeleton, weights, points and earlier morphs stay. A page shows the character stiff and swinging side by side, jumping, walking, running and twisting, with sliders and a text to paste here. Not for loose cloth or hair (cloth_motion_job, spring bones); crossings it may cause are not checked.',file_tool_schema('soft_motion')),
 ('cord_motion','Make cords, ribbons, tassels, braids and pony tails swing while the character moves, without Houdini (no job budget): gives a new skinned .glb with chains of bones along them and every motion as an animation. skin is a skinned .glb with body and cords; body names what they must stay outside of (the body and the clothes they lie on). cords: meshes without swinging bones; every long thin connected piece becomes a cord that hangs from the joint its upper end follows, a bead or metal tip hangs on its cord; the strands of a braid are one cord with together true; held both fixes the other end too. chains: joints the file already has (character_rig bind chains), named by the first one that swings. stiffness is a length in metres: how long a level piece is that sags by an eighth of its length (thread .02, cord .06, plaited hair .1). They are solved as thin rods that keep their length, slide on the moving body and push each other away; what is solved is what the bones show. motions as clothes_check, at most 4; walks and runs are closed into loops; after holds the last pose of others until the cords rest. The reply counts what goes into the body before and after, read from the written file, and has look, a ready request for motion_view. Not for wide cloth (cloth_motion_job) or full hair. 10 to 60 seconds.',file_tool_schema('cord_motion')),
 ('projection_check','What laying a shape onto a surface did to it (projection, wrap, shrink, fit), without Houdini (no job budget). before and after are the same mesh in the same order of points and faces, as .glb or .obj, also as morph values of one file; surface is another file when after does not hold it. For each region (part: the projected faces, on: the surface under them; chosen by meshes, box or face numbers) both states are measured on the same faces: lean (angle between a face and the surface under it), gap (signed distance, below 0 inside), how far each face turned, and how its area changed. found tells apart what was so in the source (tilted_already, too_near_already) from what the projection did (tilted_by_projection, too_near_by_projection, too_far_by_projection, lost_its_area), with the worst faces of each. gap [smallest, largest] and max_tilt say what is right. Nothing is changed. For crossing faces of finished parts: variation_check, motion_contacts.',file_tool_schema('projection_check')),
 ('uv_view','Show a uv layout to the user without Houdini (no job budget): a page in their browser with the 2D uv map beside the 3D model. Clicking an island or a face lights up the same place in both; the page shows the share of the texture in use, overlap, stretch and seam length, a checker, and for a uv_auto node every pattern of its tries with a reroll button. Give {"job","node"} for a uv_auto node of an earlier verified sop_graph_job, {"job","sha256"} for a .glb such a job made, or {"file","sha256"} for a .glb of the import folder. The page is a single file that loads nothing from the network; open false only makes it. The reply has the same numbers per mesh and opened (false: tell the user the page file). When the user picks a pattern, the page gives them a sentence with the uv_auto settings: run the job again with those.',file_tool_schema('uv_view')),
 ('session_library','Switch one folder library (import, hip, hda or export) for this server process only to a folder the user listed at start in <library setting>_CHOICES (such as BOUNDED_MCP_IMPORT_DIR_CHOICES = name=absolute path|name=absolute path); server_status libraries.<library>.choices lists the names. The AI names only an entry, never a path. The MCP user approves the folder in a prompt that shows its path (or the user started the server with BOUNDED_MCP_LIBRARY_AUTO_APPROVE=1); a folder that is not ready is refused and nothing changes. choice null goes back to the start setting. Afterwards the list tools, jobs and server_status use that folder (libraries.<library>.source session_choice); the choice ends when the server exits. Starts no Houdini and does not use the job budget.',session_library_schema()),
 ('hda_library_job','NEW isolated Core job that reads the user\'s HDA library (the folder the user set with BOUNDED_MCP_HDA_DIR when starting the server; no paths from the AI). Lists each asset with its label, input count, the Float/Int/Toggle/Menu parms that sop_graph_job may set (with min/max and menu tokens), and needs_approval with reasons (Python, event scripts, callbacks, command-running HScript, file references). Run it again after editing an HDA.',{'type':'object','properties':{},'additionalProperties':False}))]
 import batch
 catalog.append(dict(catalog[0],name=batch.TOOL,description=batch.DESCRIPTION,inputSchema=batch.schema([t['name'] for t in catalog])))
 from tool_texts import TOOL,HELP_DESCRIPTION,help_schema
 catalog.append(dict(catalog[0],name=TOOL,description=HELP_DESCRIPTION,inputSchema=help_schema([t['name'] for t in catalog])))
 return catalog
DEFAULT_JOB_BUDGET=6
MAX_JOB_BUDGET=1000
JOB_BUDGET_ENV='BOUNDED_MCP_JOB_BUDGET'

def job_budget_from_env(environ=None):
 """Houdini jobs one server process may run: 6, or what the user set in BOUNDED_MCP_JOB_BUDGET (1 to 1000) at start."""
 raw=(os.environ if environ is None else environ).get(JOB_BUDGET_ENV,'').strip()
 if not raw:return DEFAULT_JOB_BUDGET
 if not raw.isascii() or not raw.isdigit() or not 1<=int(raw)<=MAX_JOB_BUDGET:
  raise SystemExit('%s must be a whole number from 1 to %d' % (JOB_BUDGET_ENV,MAX_JOB_BUDGET))
 return int(raw)

class ProductionServer(Server):
 server_name = 'houdini175-isolated-production-spike'
 job_budget = DEFAULT_JOB_BUDGET
 tool_catalog = staticmethod(tools)
 def tool_names(self):return [t['name'] for t in self.tool_catalog()]
 validate_job = staticmethod(validate_call)
 validation_error = 'Only bounded SOP/COP2 jobs with literal approved inputs'
 def __init__(self, runner, compact=False, requests=None, host_state='ready'):
  """compact: short replies unless a call asks for response full.  requests: folder that keeps requests by id."""
  super().__init__()
  self.compact = compact
  from request_book import RequestBook
  self.requests = RequestBook(requests)
  self.runner = runner
  # Whether this computer can start Houdini; main() measures it (houdini_host.host_state).
  self.host_state = host_state if callable(host_state) else lambda: host_state
  self.jobs = 0
  # Read once at start: the user sets it when launching the server; no tool call can change it.
  self.job_budget = job_budget_from_env()
  self.request_ids = set()
  # Read once at start: short tools/list texts with tool_help for the rest, or the full catalog.
  from tool_texts import full_from_env
  self.full_tool_text = full_from_env()
  from vex_approval import auto_approve_setting, hscript_auto_approve_setting
  # Read once at start: the user sets it when launching the server; no tool call can change it.
  self.vex_auto_approve = auto_approve_setting()
  self.hscript_auto_approve = hscript_auto_approve_setting()
  from hda_library import hda_auto_approve_setting
  self.hda_auto_approve = hda_auto_approve_setting()
  from hip_library import hip_auto_approve_setting
  self.hip_auto_approve = hip_auto_approve_setting()
  self.client_elicitation = False
  self.ask = None
  self.notify = None
  from server_status import StatusBook
  self.book = StatusBook()
  from session_library import SessionLibraries
  # The choices are read once at start; the session selection lives only in this process.
  self.session_libraries = SessionLibraries()

 def handle(self, message):
  if not isinstance(message, list):
   return self._handle_one(message)
  if not message:
   return self._invalid_request(None, 'Empty request batch')
  responses = []
  for item in message:
   response = self._handle_one(item, in_batch=True)
   if response is not None:
    responses.append(response)
  return responses or None

 @staticmethod
 def _invalid_request(ident, reason):
  return {'jsonrpc': '2.0', 'id': ident, 'error': {'code': -32600, 'message': reason}}

 def _handle_one(self, message, in_batch=False):
  if not isinstance(message, dict):
   return self._invalid_request(None, 'Invalid request')
  if message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
   return self._invalid_request(None, 'Invalid request')
  if 'id' not in message:
   # Let the protocol base advance a valid initialized notification. Notifications never receive replies.
   super().handle(message)
   return None
  ident = message['id']
  if type(ident) not in (str, int):
   return self._invalid_request(None, 'A string or integer request ID is required')
  if ident in self.request_ids:
   return self._invalid_request(ident, 'Request ID already used in this session')
  self.request_ids.add(ident)
  if in_batch and message['method'] == 'initialize':
   return self._invalid_request(ident, 'Initialization requires a standalone request')
  if message['method']=='tools/call' and self.ready:
   from tool_calls import short_call
   return short_call(self,message)
  return self._dispatch(message)

 def _dispatch(self, message):
  """The answer to one checked message whose arguments are written out in full."""
  response=super().handle(message)
  if not isinstance(message,dict) or response is None:return response
  method=message.get('method');params=message.get('params',{})
  if method=='initialize' and 'result' in response:
   from vex_approval import ELICITATION_VERSIONS, client_can_elicit
   response['result']['serverInfo']={'name':self.server_name,'version':'0.5.0'}
   if params.get('protocolVersion') in ELICITATION_VERSIONS:response['result']['protocolVersion']=params['protocolVersion']
   self.client_elicitation=response['result']['protocolVersion'] in ELICITATION_VERSIONS and client_can_elicit(params)
  if method=='initialize' and 'result' in response:response['result']['instructions']=startup_instructions(self.full_tool_text,self.host_state())
  if method=='tools/list' and 'result' in response:response['result']['tools']=self.listed_tools()
  if method=='tools/call' and response.get('error',{}).get('message')=='Only the fixed argument-free read tools are allowed':
   if params.get('name')=='assembly_estimate' and not set(params)-{'name','arguments','_meta'}:
    return self.assembly_estimate_call(message['id'],params.get('arguments',{}))
   if params.get('name')=='sop_graph_estimate' and not set(params)-{'name','arguments','_meta'}:
    return self.estimate_call(message['id'],params.get('arguments',{}))
   if params.get('name') in FILE_TOOLS and not set(params)-{'name','arguments','_meta'}:
    return self.compare_call(message['id'],params['name'],params.get('arguments',{}))
   if params.get('name') in REVIEW_TOOLS and not set(params)-{'name','arguments','_meta'}:
    return self.review_call(message['id'],params['name'],params.get('arguments',{}))
   if params.get('name')=='session_library' and not set(params)-{'name','arguments','_meta'}:
    return self.session_library_call(message['id'],params.get('arguments',{}))
   if params.get('name')=='tool_help' and not set(params)-{'name','arguments','_meta'}:
    return self.help_call(message['id'],params.get('arguments',{}))
   if params.get('name')=='usage_guide' and not set(params)-{'name','arguments','_meta'}:
    return self.usage_call(message['id'],params.get('arguments',{}))
   if params.get('name')=='sop_graph_examples' and not set(params)-{'name','arguments','_meta'}:
    return self.examples_call(message['id'],params.get('arguments',{}))
   if params.get('name') in ('server_status','job_result') and not set(params)-{'name','arguments','_meta'}:
    return self.status_call(message['id'],params.get('name'),params.get('arguments',{}))
   try:
    if set(params)-{'name','arguments','_meta'}:raise ValueError()
    name=params.get('name');args=params.get('arguments',{});spec=self.validate_job(name,args)
    if name=='assembly_job':self.check_assembly_sources(spec)
    if name=='inspect_assembly':
     from assembly_inspect import source_job
     source_job(os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'),spec['job'])
    if name=='cloth_motion_job':
     from cloth_motion import check
     check(args,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'))
    if name=='assembly_controls_job':
     from assembly_controls import prepare
     prepare(spec,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'))
   except (ValueError,TypeError,OverflowError,OSError) as refused:return {'jsonrpc':'2.0','id':message['id'],'error':validation_refusal(self.validation_error,refused)}
   from server_status import request_sha256
   digest=request_sha256(name,args)
   with self.progress(params.get('_meta')):result,job_id=self.run_call(name,args)
   self.book.finish(name,digest,result,job_id)
   result['content'][0]['text']=with_hash(result['content'][0]['text'],digest,self.book.instance)
   return {'jsonrpc':'2.0','id':message['id'],'result':result}
  return response

 def listed_tools(self):
  from tool_calls import with_base
  state=self.host_state()
  if self.full_tool_text:return mark_tools(with_base(with_library_states(self.tool_catalog())),state)
  from tool_texts import short_catalog
  return mark_tools(with_base(short_catalog(self.tool_catalog())),state)

 def help_call(self, ident, args):
  from tool_texts import tool_help
  try:value=tool_help(args,self.tool_catalog())
  except ValueError as refused:return {'jsonrpc':'2.0','id':ident,'error':validation_refusal('tool_help',refused)}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False,ensure_ascii=False,separators=(',',':'))}],'isError':False}}

 def progress(self, meta):
  """notifications/progress for each stage of the job, when the client sent a progress token and can be written to."""
  import contextlib,job_stages
  token=meta.get('progressToken') if isinstance(meta,dict) else None
  if self.notify is None or type(token) not in (str,int):return contextlib.nullcontext()
  count=[0]
  def report(stage):
   count[0]+=1
   self.notify({'jsonrpc':'2.0','method':'notifications/progress',
                'params':{'progressToken':token,'progress':count[0],'message':'%s: %s'%(stage,job_stages.MEANING[stage])}})
  return job_stages.listening(report)

 def check_assembly_sources(self, spec):
  """assembly_job: the sources, skeleton and its unit are checked before a job is counted, as assembly_estimate does."""
  from assembly_spec import resolve_sources
  resolve_sources(spec,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'))

 def assembly_estimate_call(self, ident, args):
  from assembly_spec import validate_assembly, resolve_sources, estimate
  try:
   spec=validate_assembly(args)
   value=estimate(spec,resolve_sources(spec,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs')))
  except (ValueError,TypeError,OverflowError,OSError) as refused:return {'jsonrpc':'2.0','id':ident,'error':validation_refusal(self.validation_error,refused)}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def estimate_call(self, ident, args):
  try:value=sop_estimate(args)
  except (ValueError,TypeError,OverflowError) as refused:return {'jsonrpc':'2.0','id':ident,'error':validation_refusal(self.validation_error,refused)}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def compare_call(self, ident, name, args):
  import importlib
  from compare_skinned import CompareRefused
  try:value=importlib.import_module(name).run(args,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'))
  except CompareRefused as refused:
   error={'code':-32602,'message':self.validation_error+'. '+str(refused)[:600],'data':{'path':refused.path,'retry':'Fix this field and send a new request; nothing was started.'}}
   return {'jsonrpc':'2.0','id':ident,'error':error}
  except (ValueError,OSError) as refused:
   return {'jsonrpc':'2.0','id':ident,'error':validation_refusal(self.validation_error,refused)}
  picture=value.pop('_picture',None)
  content=[{'type':'text','text':json.dumps(value,allow_nan=False)}]
  if picture:
   import base64
   content.append({'type':'image','mimeType':'image/png','data':base64.b64encode(picture).decode('ascii')})
  return {'jsonrpc':'2.0','id':ident,'result':{'content':content,'isError':False}}

 def review_call(self, ident, name, args):
  from model_review import run
  try:content=run(name,args,os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs'))
  except (ValueError,OSError) as refused:
   reason=str(refused) if isinstance(refused,ValueError) else 'a file of the review cannot be read or written'
   return {'jsonrpc':'2.0','id':ident,'error':{'code':-32602,'message':reason[:600],'data':{'path':getattr(refused,'path',''),'retry':'Nothing was changed. Fix this field and send a new request.'}}}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':content,'isError':False}}

 def session_library_call(self, ident, args):
  from session_library import validate, LibraryChoiceRefused
  try:args=validate(args)
  except ValueError as refused:return {'jsonrpc':'2.0','id':ident,'error':validation_refusal(self.validation_error,refused)}
  try:value=self.session_libraries.select(args,self.client_elicitation,self.ask)
  except LibraryChoiceRefused as refused:
   text=json.dumps({'error':refused.code,'path':refused.path,'library':args['library'],'action':str(refused),'changed':False,'started_houdini':False},allow_nan=False)
   return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':text}],'isError':True}}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def usage_call(self, ident, args):
  from usage_guide import usage_call
  try:value=usage_call(args,dict((t['name'],t['description']) for t in tools()))
  except ValueError as refused:return {'jsonrpc':'2.0','id':ident,'error':{'code':-32602,'message':str(refused),'data':{'path':'topic'}}}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def examples_call(self, ident, args):
  from recipes import examples_call
  try:value=examples_call(args)
  except ValueError as refused:return {'jsonrpc':'2.0','id':ident,'error':{'code':-32602,'message':str(refused),'data':{'path':'name'}}}
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def status_call(self, ident, name, args):
  if name=='server_status':
   if args!={}:return {'jsonrpc':'2.0','id':ident,'error':{'code':-32602,'message':'server_status takes no arguments'}}
   value=self.book.status(self)
  else:
   if isinstance(args,dict) and 'request_sha256' not in args:
    from tool_calls import kept_result
    from input_errors import InputError
    try:value=kept_result(self,args)
    except InputError as refused:return {'jsonrpc':'2.0','id':ident,'error':validation_refusal('job_result',refused)}
    return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False,ensure_ascii=False,separators=(',',':'))}],'isError':False}}
   digest=args.get('request_sha256') if isinstance(args,dict) else None
   if set(args if isinstance(args,dict) else {'x'})-{'request_sha256'} or not isinstance(digest,str) or len(digest)!=64 or set(digest)-set('0123456789abcdef'):
    return {'jsonrpc':'2.0','id':ident,'error':{'code':-32602,'message':'job_result takes request_sha256: 64 lowercase hex digits','data':{'path':'request_sha256'}}}
   value=self.book.lookup(digest)
  return {'jsonrpc':'2.0','id':ident,'result':{'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}}

 def run_call(self, name, args):
  """(tools/call result, job id or None) for a validated job request."""
  from server_status import LibraryUnavailable, refusal_text
  from houdini_host import HOUDINI_TOOLS, HoudiniUnavailable, refusal_text as host_refusal
  job_id=None
  if name in HOUDINI_TOOLS and self.host_state()!='ready':  # before any approval question
   return {'content':[{'type':'text','text':host_refusal(HoudiniUnavailable(self.host_state()),name)}],'isError':True},None
  try:
   approval=self.approve(name,args)
  except Exception as refused:
   return {'content':[{'type':'text','text':str(refused)}],'isError':True},None
  counted=name not in LIST_TOOLS
  try:
   if counted and self.jobs>=self.job_budget:raise BudgetExhausted()
   if counted:self.jobs+=1
   hip_approval=(approval or {}).get('hip_approval')
   if name=='assembly_controls_job':
    from assembly_controls import validate,prepare,run_controls
    runs=os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs')
    value=run_controls(self.runner,prepare(validate(args),runs),runs)
   else:
    value=self.runner(name,args,hip_approval=hip_approval) if hip_approval else self.runner(name,args)
   if approval is not None:value.update(approval)
   job_id=value.get('job_id') if isinstance(value,dict) else None
   result={'content':[{'type':'text','text':json.dumps(value,allow_nan=False)}],'isError':False}
  except BudgetExhausted:
   result={'content':[{'type':'text','text':budget_text(self.job_budget)}],'isError':True}
  except LibraryUnavailable as missing:
   if counted:self.jobs-=1
   result={'content':[{'type':'text','text':refusal_text(missing,name)}],'isError':True}
  except HoudiniUnavailable as missing:
   if counted:self.jobs-=1
   result={'content':[{'type':'text','text':host_refusal(missing,name)}],'isError':True}
  except (WorkerBusy, WorkerDirectoryTooLong, WorkerDirectoryEncodingError) as busy:
   if counted:self.jobs-=1
   result={'content':[{'type':'text','text':failure_text(busy)}],'isError':True}
  except Exception as failure:
   if name in LIST_TOOLS:
    from server_status import LibraryUnavailable as Missing, ACTIONS
    result={'content':[{'type':'text','text':refusal_text(Missing(LIST_TOOLS[name],'scan_failed',ACTIONS['scan_failed']),name)}],'isError':True}
   else:
    job_id=getattr(failure,'job_id',None)
    result={'content':[{'type':'text','text':failure_text(failure)}],'isError':True}
  return result,job_id

# Node types that can give primitives a name attribute (sim_rigid pieces name); code, files and HDAs may as well.
NAME_SOURCES=('name','assemble','voronoifracture','rbd_fracture','boolean_fracture','file_import','alembic_import',
              'job_output','part_names','user_hda0','user_hda1','user_hda2','vex_wrangle','vex_wrangle2','attrib_vop')

def _upstream(name, links):
 above=set();todo=[name]
 while todo:
  for link in links:
   if link['dst']==todo[-1] and link['src'] not in above:above.add(link['src']);todo.insert(0,link['src'])
  todo.pop()
 return above

def simulation_notes(graph):
 """Per simulation node: end frame in seconds, and for sim_rigid the most pieces its frame x substeps allow."""
 from sim_spec import SIM_KINDS, MAX_RIGID_PIECES, MAX_RIGID_WORK
 notes=[]
 for node in graph['nodes']:
  if node['type'] not in SIM_KINDS:continue
  p=node['params'];note={'id':node['id'],'type':node['type'],'end_frame':p['frame'],'seconds_at_24fps':round(p['frame']/24.,3),
                         'collider':any(l['dst']==node['id'] and l['input']==1 for l in graph['connections'])}
  if node['type'] in ('sim_cloth','sim_softbody'):
   from sim_spec import MAX_WORK, solved_points
   feed=[l['src'] for l in graph['connections'] if l['dst']==node['id'] and l['input']==0]
   if feed:note['input_points']=graph['node_points'][feed[0]];note['solved_points']=solved_points(p,note['input_points']);note['max_frame']=min(120,MAX_WORK//max(1,note['solved_points']))
  if node['type']=='sim_rigid':
   note['max_pieces']=min(MAX_RIGID_PIECES,MAX_RIGID_WORK//(p['frame']*p['substeps']))
   note['pieces_checked']='when the job cooks the pieces, before any frame is solved'
  if node['type'] in ('sim_cloth','sim_solver','sim_softbody'):
   from group_preview import count
   chosen=[k for k in ('pin_group','attach_group','stitch_group','stitch_target') if p.get(k)]
   if chosen:note['group_points']=dict((k,count(graph,node,p[k])) for k in chosen)
  if node['type'] in ('sim_cloth','sim_softbody'):
   groups=[k for k in ('pin_group','attach_group','stitch_group','stitch_target') if p.get(k)]
   if groups:note['groups_checked']='%s must hold points when the job cooks; an empty one stops the job (it still uses a job): make each group_box a little larger than the edge it should catch'%', '.join(groups)
  notes.append(note)
 return notes

def estimate_hints(args, graph):
 """Requests that pass validation but probably do not do what was meant."""
 from sculpt_spec import KINDS as SCULPT_KINDS,hints as sculpt_hints
 from shape_keys import APPLY,hints as shape_hints
 hints=[];raw=dict((n.get('id'),n.get('params') or {}) for n in args.get('nodes',[]) if isinstance(n,dict))
 for index,node in enumerate(graph['nodes']):
  p=node['params'];given=raw.get(node['id'],{});kind=node['type']
  if kind=='polyreduce':
   if p['target'].endswith('_percent') and 'count' in given:hints.append({'path':'nodes[%d].params.count'%index,'hint':'count is ignored with target %s; use target poly_count or pt_count, or leave count out'%p['target']})
   if p['target'].endswith('_count') and 'percentage' in given:hints.append({'path':'nodes[%d].params.percentage'%index,'hint':'percentage is ignored with target %s'%p['target']})
  if kind==APPLY:
   above=_upstream(node['id'],graph['connections']);hints+=shape_hints(index,node,[n for n in graph['nodes'] if n['id'] in above])
  if kind=='quad_reduce':
   from quad_reduce import hints as reduce_hints
   hints+=reduce_hints(index,node,given)
  if kind in SCULPT_KINDS:
   above=_upstream(node['id'],graph['connections']);hints+=sculpt_hints(index,node,[n for n in graph['nodes'] if n['id'] in above])
  if kind=='sim_rigid' and p['pieces']=='name':
   above=_upstream(node['id'],graph['connections'])
   if not any(n['id'] in above and n['type'] in NAME_SOURCES for n in graph['nodes']):
    hints.append({'path':'nodes[%d].params.pieces'%index,'hint':'pieces name needs a primitive name attribute, and no upstream node makes one: put a name node on each piece before the merge, or use pieces connected'})
  if kind in ('sim_cloth','sim_softbody'):
   feed=[l['src'] for l in graph['connections'] if l['dst']==node['id'] and l['input']==0]
   has_collider=any(l['dst']==node['id'] and l['input']==1 for l in graph['connections'])
   first=[n for n in graph['nodes'] if n['id'] in feed and n['type']==kind]
   if first and not has_collider and any(l['dst']==first[0]['id'] and l['input']==1 for l in graph['connections']):
    hints.append({'path':'nodes[%d]'%index,'hint':'%s follows %s, which had a collider on input 1, but has none itself: the settled shape will fall off the body. Connect the same body to input 1 of %s too.'%(node['id'],first[0]['id'],node['id'])})
  if kind in ('sim_cloth','sim_solver','sim_softbody','shape_follow'):
   from group_preview import count
   for key in ('pin_group','attach_group','stitch_group','stitch_target','rigid_group'):
    if p.get(key) and count(graph,node,p[key])['points']==0:hints.append({'path':'nodes[%d].params.%s'%(index,key),'hint':'this group holds no points, so the job would stop: move or enlarge its group_box'})
  if kind=='sim_cloth' and p['proxy_points'] and graph['node_points'][next(l['src'] for l in graph['connections'] if l['dst']==node['id'] and l['input']==0)]<=p['proxy_points']:
   hints.append({'path':'nodes[%d].params.proxy_points'%index,'hint':'the input projects no more points than proxy_points, so nothing is lightened: leave proxy_points out or lower it'})
  if kind=='sim_cloth' and p.get('pin_group') and p.get('attach_group'):
   hints.append({'path':'nodes[%d].params'%index,'hint':'pin_group holds points where they start; attach_group holds them to the moving or fixed collider. Most drapes need only one of them.'})
 return hints

def sop_estimate(args):
 """Projected cost of a sop_graph_job request against its limits; raises the same refusals as the job."""
 from schema import validate_sop_request, MAX_NODE_POINTS, MAX_TOTAL_POINTS, MAX_NODES, MAX_LINKS
 from server_status import request_sha256
 graph,delivery=validate_sop_request(args)
 points=graph['node_points'];total=sum(points.values())
 final,final_hints=None,[]
 if 'final_check' in graph:
  from final_scale import estimate as final_estimate
  final,final_hints=final_estimate(graph)
 nodes=[{'id':n['id'],'type':n['type'],'projected_points':points[n['id']],'headroom':MAX_NODE_POINTS-points[n['id']]} for n in graph['nodes']]
 return {'valid':True,'started_houdini':False,'delivery':delivery,'output':graph['output'],
         'output_projected_points':graph['projected_points'],'nodes':nodes,
         'largest_node':max(nodes,key=lambda n:n['projected_points'])['id'],
         'totals':{'projected_points':total,'limit':MAX_TOTAL_POINTS,'headroom':MAX_TOTAL_POINTS-total,
                   'nodes':len(nodes),'node_limit':MAX_NODES,'connections':len(graph['connections']),'connection_limit':MAX_LINKS},
         'per_node_limit':MAX_NODE_POINTS,
         'note':'Projected counts are conservative upper bounds from the node parameters; declared nodes (file_import, user HDAs, VEX, remesh) count their max_points. Run sop_graph_job with the same arguments to build it.',
         'simulations':simulation_notes(graph),'hints':estimate_hints(args,graph)+final_hints,'final_check':final,
         'request_sha256':request_sha256('sop_graph_job',args)}

LIST_TOOLS={'list_import_files':'import','list_hip_files':'hip'}

def with_hash(text, digest, instance):
 """The reply text with the request hash: inside a JSON object reply, else on a last line."""
 try:value=json.loads(text)
 except ValueError:value=None
 if isinstance(value,dict):
  value.update(request_sha256=digest,server_instance=instance)
  return json.dumps(value,allow_nan=False)
 return text+'\nRequest SHA-256: %s (server_instance %s). Look it up with job_result before sending this job again.'%(digest,instance)

class BudgetExhausted(Exception):
 pass

def budget_text(budget):
 return json.dumps({'error':'job_budget_exhausted','budget':budget,'started_houdini':False,
                    'action':'This server process has run its %d Houdini jobs. The user restarts the MCP server (or reconnects the client) to run more, or starts it with a higher BOUNDED_MCP_JOB_BUDGET for long work; list tools, server_status and job_result still work.'%budget,
                    'retry':'Calling again in this server process is refused the same way.'},allow_nan=False)

from usage_guide import guide as _guide
GUIDE=_guide()

def startup_instructions(full=False,host_state='ready'):
 """initialize instructions: the goal-based guide plus which folder libraries this process can use, without paths."""
 from server_status import libraries
 groups={}
 for name,state in libraries().items():
  if host_state=='ready' or name in ('import','export'):groups.setdefault(state['state'],[]).append(name)
 from usage_guide import START
 # Clients may keep only the first 2048 characters, so START and the folder states come before the details.
 text=START+start_note(host_state)+'Folders at start: '+'; '.join('%s: %s'%(state,', '.join(names)) for state,names in groups.items())+('. Jobs run without them; export only adds copies.' if host_state=='ready' else '.')
 return text+'\n\n'+GUIDE if full else text

def with_library_states(catalog):
 from server_status import library_status
 owners={'list_import_files':'import','list_hip_files':'hip','hda_library_job':'hda'}
 for tool in catalog:
  if tool['name'] in owners:
   state=library_status(owners[tool['name']])
   tool['description']+=' Now: library %s (%s).'%(state['state'],'enabled' if state['enabled'] else state['action'])
 return catalog

def _approve(self, name, args):
 if name in ('hip_inspect_job','hip_edit_job','hip_rig_job'):
  from hip_library import approve_hip
  record=approve_hip(args, getattr(self,'hip_auto_approve',False), self.client_elicitation, self.ask)
  return {'hip_approval':record} if record else None
 if name!='sop_graph_job':return None
 from schema import validate_sop_request
 from vex_approval import approve_hscript, approve_vex
 graph=validate_sop_request(args)[0]
 records={'vex_approval':approve_vex(graph, self.vex_auto_approve, self.client_elicitation, self.ask),
          'hscript_approval':approve_hscript(graph, getattr(self,'hscript_auto_approve',False), self.client_elicitation, self.ask)}
 from hda_library import approve_hdas
 records['hda_approval']=approve_hdas(graph, getattr(self,'hda_auto_approve',False), self.client_elicitation, self.ask)
 records=dict((k,v) for k,v in records.items() if v is not None)
 return records or None
ProductionServer.approve=_approve

APPROVAL_WAIT_SECONDS=240
IDLE_TIMEOUT_ENV='BOUNDED_MCP_IDLE_TIMEOUT_SECONDS'
MAX_IDLE_TIMEOUT_SECONDS=7*24*3600

def idle_timeout_from_env(environ=None):
 """Seconds without any client message before the server exits; None means no idle limit (the default).

 The value is read once at start-up from BOUNDED_MCP_IDLE_TIMEOUT_SECONDS and never from a request. Unset,
 empty or 0 keeps the server running until the client closes stdin. Other values must be whole seconds from
 60 to 604800."""
 raw=(os.environ if environ is None else environ).get(IDLE_TIMEOUT_ENV,'').strip()
 if raw in ('','0'):return None
 try:value=int(raw)
 except ValueError:raise SystemExit('%s must be a whole number of seconds' % IDLE_TIMEOUT_ENV)
 if not 60<=value<=MAX_IDLE_TIMEOUT_SECONDS:
  raise SystemExit('%s must be 0 or from 60 to %d' % (IDLE_TIMEOUT_ENV,MAX_IDLE_TIMEOUT_SECONDS))
 return value

def make_ask(incoming, deadline, write):
 """Send one request to the client and wait for its reply; other traffic meanwhile gets a busy error.

 deadline is a one-item list holding a time.monotonic() limit, or None for no limit beyond the approval wait."""
 counter=[0]
 def ask(method, params):
  counter[0]+=1;ident='bounded-mcp-approval-%d' % counter[0]
  write({'jsonrpc':'2.0','id':ident,'method':method,'params':params})
  limit=time.monotonic()+APPROVAL_WAIT_SECONDS
  if deadline is not None and deadline[0] is not None:limit=min(deadline[0],limit)
  while time.monotonic()<limit:
   try:raw=incoming.get(timeout=.1)
   except queue.Empty:continue
   if not raw or len(raw)>32768:return None
   try:message=json.loads(raw.decode('utf-8'))
   except (ValueError,UnicodeError,RecursionError):continue
   if not isinstance(message,dict):continue
   if message.get('id')==ident and 'method' not in message:return message
   if message.get('method')=='ping' and 'id' in message:
    write({'jsonrpc':'2.0','id':message['id'],'result':{}})
   elif 'method' in message and 'id' in message:
    write({'jsonrpc':'2.0','id':message['id'],'error':{'code':-32000,'message':'Waiting for the user to approve VEX'}})
   elif message.get('method')=='notifications/cancelled':return None
  return None
 return ask

def serve(server, incoming, write, idle_timeout=None, clock=time.monotonic):
 """Answer client messages until stdin closes, an oversized line arrives, or the optional idle limit passes.

 The idle limit restarts after every message has been answered, so a long job never counts as idle time."""
 deadline=[None if idle_timeout is None else clock()+idle_timeout]
 server.ask=make_ask(incoming,deadline,write)
 server.notify=write
 book=getattr(server,'book',None)
 if book is not None:book.idle_timeout=idle_timeout
 while deadline[0] is None or clock()<deadline[0]:
  try:raw=incoming.get(timeout=.1)
  except queue.Empty:continue
  if not raw or len(raw)>32768:break
  try:value=server.handle(json.loads(raw.decode('utf-8')))
  except (ValueError,UnicodeError,RecursionError):value={'jsonrpc':'2.0','id':None,'error':{'code':-32700,'message':'Invalid JSON'}}
  if value is not None:write(value)
  if book is not None:book.touch()
  if idle_timeout is not None:deadline[0]=clock()+idle_timeout

def main(server=None):
 if len(sys.argv)!=1:raise SystemExit('No arguments supported')
 idle_timeout=idle_timeout_from_env()
 from job_runner import ocl_device_type
 ocl_device_type()
 from job_runner import run_job
 if server is None:
  from request_book import FOLDER
  from tool_calls import compact_from_env
  server=ProductionServer(run_job,compact_from_env(),os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs',FOLDER),host_state)
 incoming=queue.Queue(maxsize=1);stream=os.fdopen(sys.stdin.fileno(),'rb',buffering=0,closefd=False)
 def read():
  while True:
   raw=stream.readline(32769);incoming.put(raw)
   if not raw or len(raw)>32768:break
 threading.Thread(target=read,daemon=True).start()
 serve(server,incoming,lambda value:print(json.dumps(value,allow_nan=False),flush=True),idle_timeout)
if __name__=='__main__':main()
