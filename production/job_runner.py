"""Trusted local launcher, no caller paths, native job code or persistent state."""
import json,os,uuid,pathlib,threading,time
from written_obj import retained_load_return, verify_saved_mesh, replay_returned_mesh, require_returned_replay, retained_rule_lookup, retained_export, retained_load_exception, worker_request_identity
from native_readback import retained_readbacks, verified_sop_result, required_uv_status, required_normal_status, verified_native_delivery, verified_render, verified_textures
from houdini_host import HFS, require_houdini
try:
 from windows_worker import CleanupUnconfirmed, installation_job, run_worker, worker_base_path
except ImportError:
 if os.name=='nt':raise
 # Elsewhere run_job stops at require_houdini, before any of these is used.
 installation_job=run_worker=worker_base_path=None
 class CleanupUnconfirmed(RuntimeError):pass
from worker_logs import WorkerLogs
from limits import job_seconds
import job_stages
from schema import validate_call, validate_sop_request
from sop_controls import require_matches
from file_security import SecurityError, check_path
from worker_boundary import obj_exception_status, OBJ_BEFORE, OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR, RequestedNormalsFailed, SopResultUnverified, WorkerTimedOut, SopObjReadbackFailed, SopWorkerAbnormalExit, read_obj_checkpoint
BASE=pathlib.Path(__file__).resolve().parent
CLEANUP_UNCONFIRMED = threading.Event()
def run_job(name,args,hip_approval=None):
 graph=validate_call(name,args)
 if name=='sop_graph_job':
  from labs_library import LABS_ENV, labs_kinds
  if labs_kinds(graph) and not os.environ.get(LABS_ENV):
   raise ValueError('Labs SOPs need the pinned SideFX Labs 17.5 library; set '+LABS_ENV+' on the server')
  from hda_library import check_library_unchanged
  check_library_unchanged(graph)
  from file_io import check_imports_exist
  check_imports_exist(graph, str(BASE/'runs'))
 if name=='list_import_files':
  from server_status import require_library
  require_library('import')
  from file_io import import_listing
  return import_listing()
 if name=='hda_library_job':
  from server_status import require_library
  require_library('hda')
  from hda_library import library_dir, library_files
  library_files(library_dir())
 if name=='list_hip_files':
  from server_status import require_library
  require_library('hip')
  from hip_library import hip_listing
  return hip_listing()
 if name=='assembly_job':
  from assembly_spec import resolve_sources
  resolve_sources(graph, str(BASE/'runs'))
 if name=='inspect_assembly':
  from assembly_inspect import worker_request as inspection_request
  args=inspection_request(graph, str(BASE/'runs'))
 if name in ('hip_inspect_job','hip_edit_job','hip_rig_job'):
  from hip_library import hip_path, worker_request
  hip_path(args['file'])
  args=worker_request(graph, hip_approval)
 require_houdini()
 with installation_job(HFS) as job:
  return run_admitted_job(name, args, job)

def record_process_end(run, info, timed_out, checkpoint=None):
 if timed_out:
  info.update(job_id=run.name, timed_out=True)
  with (run/'TIMEOUT.json').open('x',encoding='utf-8') as out:
   json.dump(info,out,indent=2)
  raise WorkerTimedOut(run.name, checkpoint)
 (run/'PROCESS.json').write_text(json.dumps(info,indent=2),encoding='utf-8')

OCL_DEVICE_ENV = 'BOUNDED_MCP_OCL_DEVICETYPE'
OCL_DEVICE_TYPES = ('CPU', 'GPU')


def ocl_device_type(environ=None):
    """OpenCL device the workers use (Vellum solves with OpenCL).  CPU unless the server was started with
    BOUNDED_MCP_OCL_DEVICETYPE=GPU: on some PCs the CPU OpenCL driver cannot build Houdini 17.5's Vellum kernels
    (clBuildProgram -11) and every Vellum job runs into its time limit."""
    raw = (os.environ if environ is None else environ).get(OCL_DEVICE_ENV, '').strip().upper()
    if raw in ('',) + OCL_DEVICE_TYPES:
        return raw or 'CPU'
    raise SystemExit('%s must be CPU or GPU' % OCL_DEVICE_ENV)


def worker_environment(run):
    """Resolve the installed worker's tools and libraries in its own environment."""
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(('HOUDINI_', 'PYTHON'))}
    install_bin = str(HFS / 'bin')
    inherited_path = env.get('PATH', '')
    first = inherited_path.split(os.pathsep, 1)[0].strip('"')
    if not first or os.path.normcase(os.path.normpath(first)) != os.path.normcase(install_bin):
        env['PATH'] = install_bin + (os.pathsep + inherited_path if inherited_path else '')
    env.update(HOUDINI_USER_PREF_DIR=str(run / 'prefs' / '__HVER__'),
               HOUDINI_PATH=(HFS / 'houdini').as_posix(),
               HOUDINI_SCRIPT_LICENSE='hescape', PYTHONHOME='', PYTHONPATH='',
               HOUDINI_OCL_DEVICETYPE=ocl_device_type())
    for key in ('TEMP', 'TMP', 'TMPDIR', 'HOUDINI_TEMP_DIR'):
        env[key] = str(run / 'temp')
    return env


def run_admitted_job(name, args, job):
 verified_files = {}
 written_geometry = None
 rule_lookup = None
 return_receipt = None
 exception_receipt = None
 exception_status = 'absent'
 completed = None
 stages = []
 try:
  if CLEANUP_UNCONFIRMED.is_set():
   raise RuntimeError('Previous worker cleanup unconfirmed')
  job_id = uuid.uuid4().hex
  worker_base = worker_base_path(BASE, job_id)
  runs = worker_base / 'runs'
  runs.mkdir(exist_ok=True)
  check_path(str(worker_base), str(runs))
  run = runs / job_id
  run.mkdir()
  check_path(str(runs), str(run))
  prefs = run / 'prefs' / '17.5'
  prefs.mkdir(parents=True)
  check_path(str(run), str(prefs))
  temp = run / 'temp'
  temp.mkdir()
  check_path(str(run), str(temp))
  env = worker_environment(run)
  worker={'sop_graph_job':'native_worker.py','cop2_soil_job':'cop2_worker.py','textured_soil_job':'binding_worker.py','verify_uv_box_via_bgeo':'named_bgeo_worker.py','hda_library_job':'hda_inspect_worker.py','hip_inspect_job':'hip_inspect_worker.py','hip_edit_job':'hip_edit_worker.py','hip_rig_job':'hip_rig_worker.py','assembly_job':'assembly_worker.py','inspect_assembly':'assembly_inspect_worker.py','cloth_motion_job':'cloth_motion_worker.py','water_job':'water_worker.py'}[name]
  native_only = name == 'sop_graph_job' and args.get('delivery') in ('hip_bgeo','hip_bgeo_glb')
  standard_obj = name == 'sop_graph_job' and not native_only
  request = json.dumps(args,allow_nan=False)
  if name == 'cloth_motion_job':
   from cloth_motion import validate as validate_cloth, write_input
   request = json.dumps({'prepared_sha256': write_input(run, validate_cloth(args), str(runs))})
  if name == 'water_job':
   from water import validate as validate_water
   request = json.dumps(validate_water(args), allow_nan=False)
  logs = WorkerLogs()
  try:
   with job_stages.watching(str(run)):
    completed = run_worker([str(HFS/'bin/hython.exe'), str(worker_base/worker)], cwd=run,
                           env=env, request=request, timeout=job_seconds(name, args), job=job, capture=logs)
   finished_at = time.time()
  except CleanupUnconfirmed:
   CLEANUP_UNCONFIRMED.set()
   with (run/'CLEANUP-UNCONFIRMED.json').open('x',encoding='utf-8') as out:
    json.dump({'job_id':run.name,'verified':False},out)
   raise
  info={'exit':completed.returncode,'process_tree':completed.tree,
        'stderr':completed.stderr.replace(str(worker_base),'[SPIKE_ROOT]').replace(str(BASE),'[SPIKE_ROOT]').replace(str(pathlib.Path.home()),'[USER_HOME]')}
  info['worker_io'] = logs.save(run, completed.tree['root_pid'])
  stages = job_stages.summary(str(run), finished_at)
  if stages:
   info['stages'] = stages
  request_identified = True
  if standard_obj:
   identity = worker_request_identity(str(run), completed.tree['root_pid'], request)
   info['standard_obj_request'] = identity
   request_identified = identity['status'] == 'match'
   if identity['status'] == 'different' or (not request_identified and not completed.returncode and not completed.timed_out):
    info['sop_readback_verified'] = False
    record_process_end(run, info, completed.timed_out)
    failure = RuntimeError('Standard OBJ worker input could not be verified')
    failure.job_id = run.name
    failure.sop_input_status = identity['status']
    failure.exit_code = completed.returncode
    raise failure
   if request_identified:
    rule_lookup = retained_rule_lookup(str(run), completed.tree['root_pid'], str(HFS / 'houdini' / 'GEOio.json'))
    info['obj_rule_lookup'] = rule_lookup
    info['returned_mesh_replay'] = replay_returned_mesh(str(run), completed.tree['root_pid'])
    kinds = {node['type'] for node in args['nodes']}
    layer_names = []
    if kinds.intersection(('texture', 'uvunwrap')):
     layer_names.append('uv')
    if 'normal' in kinds:
     layer_names.append('normals')
    found = info['returned_mesh_replay']
    if layer_names and found['status'] == 'matched' and rule_lookup.get('obj', {}).get('sha256') == found['obj_sha256']:
     from returned_layers import replay_layers
     try:
      info['returned_obj_layers'] = replay_layers(str(run), completed.tree['root_pid'], found, layer_names)
     except (OSError, ValueError, TypeError, KeyError, RecursionError, SecurityError) as error:
      info['returned_layers_error'] = str(error)
      info['returned_obj_layers'] = {layer: {'status': 'unverified'} for layer in layer_names}
  checkpoint = None
  if standard_obj:
   reported_checkpoint = read_obj_checkpoint(logs.markers.text(), run.name)
   if request_identified:
    checkpoint = reported_checkpoint
   elif reported_checkpoint is not None:
    info['obj_checkpoint_status'] = 'unverified_request'
  exception_stages = (OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR)
  if rule_lookup is not None:
   pid = completed.tree['root_pid']
   return_receipt = retained_load_return(str(run), pid, rule_lookup.get('obj'))
   replay = info['returned_mesh_replay']
   if (replay['status'] == 'matched' and rule_lookup.get('obj')
       and replay['obj_sha256'] == rule_lookup['obj']['sha256']):
    if return_receipt['status'] != 'recorded':
     return_receipt = {'status': 'matched_mesh_only', 'return_record_status': return_receipt['status']}
    return_receipt['matched_mesh'] = replay['measurement']
    return_receipt['mesh_receipt_sha256'] = replay['receipt_sha256']
   error_record = retained_load_exception(str(run), pid)
   exception_status = obj_exception_status(error_record, checkpoint, logs.markers.text(), return_receipt['status'])
   if exception_status == 'conflicting_return' or (return_receipt['status'] in ('recorded', 'matched_mesh_only') and checkpoint in exception_stages):
    return_receipt['status'] = 'conflicting_records'
    if error_record:
     return_receipt['exception_record_sha256'] = error_record['sha256']
   info['standard_obj_return'] = return_receipt
   if exception_status != 'absent':
    info['obj_exception_evidence'] = {'status': exception_status, 'receipt_sha256': error_record['sha256']}
    if exception_status in ('matches_checkpoint', 'receipt_only'):
     exception_receipt = error_record
     info['obj_load_error_record'] = exception_receipt
     if exception_status == 'receipt_only':
      info['obj_stdout_checkpoint'] = checkpoint
      info['obj_checkpoint_source'] = 'verified_exception_record'
      checkpoint = exception_receipt['checkpoint']
  if checkpoint is not None:
   info['obj_checkpoint'] = checkpoint
  if name == 'sop_graph_job' and not completed.returncode and not completed.timed_out:
   try:
    if native_only:
     report = verified_native_delivery(str(run), completed.tree['root_pid'], request)
    else:
     if not identity['startup_verified']:
      raise ValueError('Standard OBJ worker runtime or isolation not verified')
     if return_receipt['status'] == 'conflicting_records':
      raise ValueError('Conflicting records for the same standard OBJ call')
     if error_record is not None:
      raise ValueError('A standard OBJ load exception was recorded in this job')
     report = verified_sop_result(str(run), completed.tree['root_pid'])
     report['standard_obj_return'] = return_receipt
     require_returned_replay(str(run), report, info['returned_mesh_replay'])
     if 'uv' in layer_names:
      info['required_obj_uv'] = required_uv_status(report)
     if 'normals' in layer_names:
      info['required_obj_normals'] = required_normal_status(report)
     requested = [layer for layer in ('uv', 'normals') if info.get('required_obj_' + layer) == 'match']
     info['saved_mesh_replay'] = verify_saved_mesh(str(run), completed.tree['root_pid'], report, requested)
     if layer_names:
      if info['returned_mesh_replay']['status'] == 'outside_replay_limit':
       info['returned_obj_layers'] = {layer: {'status':'outside_replay_limit'} for layer in layer_names}
      layers = info.get('returned_obj_layers', {})
      if any(layers.get(layer, {}).get('status') not in ('match', 'outside_replay_limit') for layer in requested):
       raise ValueError('Saved OBJ and returned corner attributes could not be matched')
      if ('normals' in requested and layers['normals']['status'] == 'match'
          and layers['normals']['returned_owner'] != report['obj_normals']['returned_owner']):
       layers['normals']['status'] = 'reported_owner_differs'
       raise ValueError('Returned normal ownership differs from the worker report')
      report['returned_obj_layers'] = layers
     report['saved_mesh_replay'] = info['saved_mesh_replay']
     report['returned_mesh_replay'] = info['returned_mesh_replay']
    request_graph, _ = validate_sop_request(args)
    require_matches(request_graph, report.get('saved_sop_graph'))
    rendered = verified_render(str(run), request, report)
    if rendered is not None:
     info['render'] = report['render'] = rendered
    from file_io import verified_imports
    copied = verified_imports(str(run), request, report)
    if copied is not None:
     info['imports'] = copied
    from make_hda import verified_make_hda
    made = verified_make_hda(str(run), request, report)
    if made is not None:
     info['make_hda'] = made
    textures = verified_textures(str(run), request, report)
    if textures is not None:
     info['textures'] = report['textures'] = textures
    from top_wedge import verified_wedge
    wedged = verified_wedge(str(run), request, report)
    if wedged is not None:
     info['wedge'] = report['wedge'] = wedged
    from sim_spec import verified_simulations
    simulated = verified_simulations(request, report)
    if simulated is not None:
     info['simulations'] = simulated
    from surface_fit import verified_fits
    fitted = verified_fits(request, report)
    if fitted is not None:
     info['surface_fits'] = fitted
    from shape_follow import verified_follows
    followed = verified_follows(request, report)
    if followed is not None:
     info['shape_follows'] = followed
    from sculpt_build import verified_sculpts
    sculpted = verified_sculpts(request, report)
    if sculpted is not None:
     info['sculpts'] = sculpted
    from uv_layouts import verified_layouts
    unfolded = verified_layouts(str(run), request, report)
    if unfolded is not None:
     info['uv_layouts'] = report['uv_layouts'] = unfolded
    from quad_reduce import verified_reduces
    reduced = verified_reduces(request, report)
    if reduced is not None:
     info['quad_reduces'] = reduced
    from shape_keys import verified_shapes
    shaped = verified_shapes(request, report)
    if shaped is not None:
     info['shape_keys'] = shaped
    from part_labels import verified_labels
    labelled = verified_labels(request, report)
    if labelled is not None:
     info['part_labels'] = labelled
    from bake_build import verified_bake
    baked = verified_bake(str(run), request, report)
    if baked is not None:
     info['bake'] = report['bake'] = baked
    from turnaround_build import verified_paint, verified_turnarounds
    turned = verified_turnarounds(request, report)
    if turned is not None:
     info['turnarounds'] = turned
    painted = verified_paint(str(run), request, report)
    if painted is not None:
     info['paint'] = report['paint'] = painted
    from final_scale import verified_final
    final = verified_final(request, report)
    if final is not None:
     info['final_check'] = final
    from rig_build import verified_rig
    rigged = verified_rig(str(run), request, report)
    if rigged is not None:
     info['rig'] = rigged
    from file_export import verified_exports, deliver_exports
    exported = verified_exports(str(run), request, report)
    if exported is not None:
     info['exports'] = exported
     delivered = deliver_exports(str(run), run.name)
     if delivered is not None:
      info['exports_delivered_to'] = report['exports_delivered_to'] = delivered
   except (OSError, SecurityError, ValueError, RecursionError) as error:
    info['sop_readback_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['sop_readback_verified'] = True
    if not native_only:
     info['sop_geometry_verified'] = True
     if rule_lookup.get('obj') is not None and rule_lookup['obj'] != report['files']['geometry.obj']:
      rule_lookup['status'] = 'different_obj'
     info['sop_readback_verified'] = rule_lookup['status'] == 'fixed_install_only'
  if request_identified and name == 'sop_graph_job' and (not info.get('sop_readback_verified')
                                  or info.get('required_obj_uv', 'match') != 'match'
                                  or info.get('required_obj_normals', 'match') != 'match'):
   if not native_only:
    written_geometry = retained_export(str(run), completed.tree['root_pid'])
   if written_geometry is not None:
    info['written_obj_geometry'] = written_geometry
   verified_files = retained_readbacks(str(run), completed.tree['root_pid'])
   if verified_files:
    info['verified_native_artifacts'] = verified_files
  if name == 'verify_uv_box_via_bgeo' and not completed.timed_out:
   from named_bgeo_proof import verify, last_stage
   info['named_readback_verified'] = False
   if completed.returncode:
    info['named_stage'] = last_stage(str(run))
   else:
    try:
     report = verify(str(run), completed.tree['root_pid'])
    except (OSError, ValueError, TypeError, KeyError, SecurityError) as error:
     info['verification_error'] = str(error)
     info['named_stage'] = 'evidence_unverified'
    else:
     info['named_readback_verified'] = True
     info['named_stage'] = 'verified'
  if name == 'hda_library_job' and not completed.returncode and not completed.timed_out:
   from hda_library import finish_inspection
   try:
    report = finish_inspection(run)
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['hda_inspection_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['hda_inspection_verified'] = True
  if name in ('hip_edit_job', 'hip_rig_job') and not completed.returncode and not completed.timed_out:
   from hip_edit import finish_edit
   from hip_rig import finish_rig
   try:
    report = (finish_edit if name == 'hip_edit_job' else finish_rig)(run, args)
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['hip_inspection_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['hip_inspection_verified'] = True
  if name == 'assembly_job' and not completed.returncode and not completed.timed_out:
   from assembly_spec import finish_assembly
   job_stages.announce('final_check')
   try:
    report = finish_assembly(run, args)
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['assembly_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['assembly_verified'] = True
   stages.append({'stage': 'final_check', 'seconds': round(time.time() - finished_at, 3)})
   if info['assembly_verified']:
    report['stages'] = stages
  if name == 'inspect_assembly' and not completed.returncode and not completed.timed_out:
   from assembly_inspect import finish as finish_assembly_inspection
   try:
    report = finish_assembly_inspection(run, args)
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['hip_inspection_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['hip_inspection_verified'] = True
  if name in ('cloth_motion_job', 'water_job') and not completed.returncode and not completed.timed_out:
   if name == 'water_job':
    from water import finish as finish_job
   else:
    from cloth_motion import finish as finish_job
   job_stages.announce('final_check')
   try:
    report = finish_job(run, args, str(runs))
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['hip_inspection_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['hip_inspection_verified'] = True
  if name == 'hip_inspect_job' and not completed.returncode and not completed.timed_out:
   from hip_library import finish_inspection as finish_hip
   try:
    report = finish_hip(run, args)
   except (OSError, SecurityError, ValueError, TypeError, KeyError, RecursionError) as error:
    info['hip_inspection_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['hip_inspection_verified'] = True
  if name in ('cop2_soil_job', 'textured_soil_job') and not completed.returncode and not completed.timed_out:
   import zlib
   from material_results import verify
   try:
    report = verify(run, name, args, completed.tree['root_pid'])
   except (OSError, SecurityError, ValueError, TypeError, KeyError, OverflowError, RecursionError, zlib.error) as error:
    info['material_delivery_verified'] = False
    info['verification_error'] = str(error)
   else:
    info['material_delivery_verified'] = True
  record_process_end(run, info, completed.timed_out, checkpoint)
  if native_only and not info.get('sop_readback_verified'):
   failure = RuntimeError('Native delivery failed')
   failure.job_id, failure.native_delivery_failed = run.name, True
   failure.glb_requested = args.get('delivery') == 'hip_bgeo_glb'
   raise failure
  if name == 'verify_uv_box_via_bgeo' and not info['named_readback_verified']:
   failure = RuntimeError('Named-file diagnostic failed')
   failure.job_id, failure.named_stage = run.name, info['named_stage']
   raise failure
  if completed.returncode:
   if name == 'sop_graph_job' and checkpoint and (completed.returncode == 1 or
      (exception_receipt and 0 < completed.returncode < 0x80000000)):
    raise SopObjReadbackFailed(run.name, completed.returncode, checkpoint)
   if name == 'sop_graph_job' and 0x80000000 <= completed.returncode <= 0xffffffff:
    raise SopWorkerAbnormalExit(run.name, completed.returncode, checkpoint)
   if name in ('assembly_job', 'inspect_assembly', 'cloth_motion_job', 'water_job'):
    from assembly_spec import worker_error
    reason = worker_error(info['stderr'])
    if reason:
     who = {'cloth_motion_job': 'cloth', 'water_job': 'water'}.get(name, 'assembly')
     failure = RuntimeError(who + ' worker refused: ' + reason)
     failure.job_id, failure.hip_refusal = run.name, who + ' worker refused: ' + reason
     raise failure
   raise RuntimeError('Native job failed; private PROCESS.json retained; no retry')
  if name == 'sop_graph_job':
   if not info['sop_readback_verified']:
    failure = SopResultUnverified(run.name)
    failure.geometry_verified = info.get('sop_geometry_verified', False)
    failure.returned_layers = info.get('returned_obj_layers', {})
    raise failure
   if info.get('required_obj_uv', 'match') != 'match':
    failure = RuntimeError('Requested OBJ UV verification failed')
    failure.job_id, failure.required_obj_uv = run.name, info['required_obj_uv']
    raise failure
   if info.get('required_obj_normals', 'match') != 'match':
    raise RequestedNormalsFailed(run.name, info['required_obj_normals'])
  elif name == 'hda_library_job' and not info.get('hda_inspection_verified'):
   failure = RuntimeError('HDA library inspection failed: ' + info.get('verification_error', 'no report'))
   failure.job_id = run.name
   raise failure
  elif name == 'assembly_job' and not info.get('assembly_verified'):
   failure = RuntimeError('Assembly verification failed: ' + info.get('verification_error', 'no report'))
   failure.job_id = run.name
   failure.hip_refusal = 'assembly verification failed: ' + info.get('verification_error', 'no report')
   raise failure
  elif name in ('hip_inspect_job', 'hip_edit_job', 'hip_rig_job', 'inspect_assembly', 'cloth_motion_job', 'water_job') and not info.get('hip_inspection_verified'):
   failure = RuntimeError('HIP inspection failed: ' + info.get('verification_error', 'no report'))
   failure.job_id = run.name
   failure.hip_refusal = info.get('verification_error', 'no report')
   raise failure
  elif name in ('cop2_soil_job','textured_soil_job') and not info['material_delivery_verified']:
   failure = RuntimeError('Material delivery verification failed')
   failure.job_id = run.name
   failure.material_delivery_failed = True
   raise failure
  if rule_lookup is not None:
   report['obj_rule_lookup'] = rule_lookup
  report['job_id']=run.name;report['artifact_directory']=str(BASE/'runs'/run.name/'artifacts');return report
 except RuntimeError as failure:
  if name == 'assembly_job' and completed is not None and stages:
   failure.job_id, failure.failed_stage = run.name, stages[-1]['stage']
  if name == 'sop_graph_job' and completed is not None:
   from vex_approval import worker_vex_error
   vex_error = worker_vex_error(completed.stderr)
   if vex_error:
    failure.job_id, failure.vex_error = run.name, vex_error
   from make_hda import worker_hda_error
   hda_error = worker_hda_error(completed.stderr)
   if hda_error:
    failure.job_id, failure.hda_error = run.name, hda_error
   from surface_fit import worker_fit_error
   fit_error = worker_fit_error(completed.stderr)
   if fit_error:
    failure.job_id, failure.fit_error = run.name, fit_error
   from shape_follow import worker_follow_error
   follow_error = worker_follow_error(completed.stderr)
   if follow_error:
    failure.job_id, failure.fit_error = run.name, follow_error
   from sculpt_build import worker_sculpt_error
   sculpt_error = worker_sculpt_error(completed.stderr)
   if sculpt_error:
    failure.job_id, failure.fit_error = run.name, sculpt_error
   from turnaround_build import worker_turnaround_error
   turnaround_error = worker_turnaround_error(completed.stderr)
   if turnaround_error:
    failure.job_id, failure.fit_error = run.name, turnaround_error
   from quad_reduce import worker_reduce_error
   reduce_error = worker_reduce_error(completed.stderr)
   if reduce_error:
    failure.job_id, failure.fit_error = run.name, reduce_error
   from shape_keys import worker_shape_error
   shape_error = worker_shape_error(completed.stderr)
   if shape_error:
    failure.job_id, failure.fit_error = run.name, shape_error
   from part_labels import worker_label_error
   label_error = worker_label_error(completed.stderr)
   if label_error:
    failure.job_id, failure.fit_error = run.name, label_error
   from sim_spec import worker_sim_error
   sim_error = worker_sim_error(completed.stderr)
   if sim_error:
    failure.job_id, failure.sim_error = run.name, sim_error
   from assembly_spec import plain_reason, worker_error
   reason = plain_reason(worker_error(completed.stderr) if completed.returncode and not completed.timed_out else info.get('verification_error'))
   if reason:
    failure.job_id, failure.reason = run.name, reason
  if exception_receipt is not None:
   failure.exception_receipt = exception_receipt
  if exception_status in ('different_exception', 'invalid_markers'):
   failure.exception_status = exception_status
  if return_receipt is not None:
   failure.standard_obj_return = return_receipt
  if rule_lookup is not None:
   failure.obj_rule_lookup = rule_lookup
  if written_geometry is not None:
   failure.job_id = run.name
   failure.written_obj_geometry = written_geometry
  if verified_files:
   failure.job_id = run.name
   failure.verified_native_artifacts = verified_files
  raise

