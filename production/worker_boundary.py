"""Trusted internally allocated job roots only; no paths from MCP arguments."""
import os,re
from file_security import check_path

SOP_OBJ_READBACK_FAILED = 'SOP_OBJ_READBACK_FAILED_AFTER_HIP_BGEO_CHECK_V1'


OBJ_CHECKPOINT = 'SOP_OBJ_CHECKPOINT_V1 '
OBJ_BEFORE = 'before_load'
OBJ_RETURNED = 'load_returned'
OBJ_RAISED = 'load_raised'
OBJ_HOM_ERROR = 'load_hom_error'
OBJ_PYTHON_ERROR = 'load_python_error'
OBJ_GEOMETRY_FAILED = 'returned_polygon_check_failed'
# A worker emits one of these only after the standard load and polygon comparison passed.
OBJ_UV_FAILURES = {
    'returned_uv_missing': 'The returned OBJ has no UV attribute.',
    'returned_uv_changed': 'Returned U/V values differ beyond tolerance.',
    'returned_w_missing': 'A returned UV corner lacks its original nonzero W component.',
    'returned_w_changed': 'A returned UV W value differs beyond tolerance.',
    'returned_uv_unverified': 'The returned UV values could not be verified.',
}


def emit_obj_checkpoint(stream, job_id, stage):
    try:
        stream.write(OBJ_CHECKPOINT + job_id + ' ' + stage + '\n')
        stream.flush()
    except (IOError, OSError, ValueError):
        # Diagnostics are optional when the worker's stdout is unavailable.
        return


def read_obj_checkpoint(stdout, job_id):
    prefix = OBJ_CHECKPOINT + job_id + ' '
    events = []
    lines = stdout.split('\n')
    if lines[-1].startswith((OBJ_CHECKPOINT, SOP_OBJ_READBACK_FAILED)):
        return None
    for line in lines[:-1]:
        line = line.rstrip('\r')
        if line.startswith(OBJ_CHECKPOINT):
            if not line.startswith(prefix):
                return None
            events.append(line[len(prefix):])
        elif line == SOP_OBJ_READBACK_FAILED:
            events.append(OBJ_RAISED)
    if events == [OBJ_BEFORE]:
        return OBJ_BEFORE
    if events == [OBJ_BEFORE, OBJ_RETURNED]:
        return OBJ_RETURNED
    if len(events) == 2 and events[0] == OBJ_BEFORE and events[1] in (OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR):
        return events[1]
    if len(events) == 3 and events[:2] == [OBJ_BEFORE, OBJ_RETURNED]:
        if events[2] == OBJ_GEOMETRY_FAILED or events[2] in OBJ_UV_FAILURES:
            return events[2]
    return None


def obj_exception_status(receipt, checkpoint, marker_text, returned):
    """Compare independent observations of one standard load, before considering process exit."""
    if receipt is None:
        return 'absent'
    if returned in ('recorded', 'matched_mesh_only') or checkpoint in (OBJ_RETURNED, OBJ_GEOMETRY_FAILED) or checkpoint in OBJ_UV_FAILURES:
        return 'conflicting_return'
    if checkpoint == receipt['checkpoint']:
        return 'matches_checkpoint'
    if checkpoint == OBJ_BEFORE or not marker_text:
        return 'receipt_only'
    return 'different_exception' if checkpoint is not None else 'invalid_markers'


class WorkerDirectoryEncodingError(RuntimeError):
    """The bundled Windows Python cannot address this job directory."""

class WorkerDirectoryTooLong(RuntimeError):
    """The job cannot start in this directory using a verified local spelling."""


class WorkerBusy(RuntimeError):
    """Another adapter is holding the production slot for this installation."""


class WorkerTimedOut(RuntimeError):
    def __init__(self, job_id, checkpoint=None):
        self.checkpoint = checkpoint
        super(WorkerTimedOut, self).__init__('Worker job timed out')
        self.job_id = job_id


class SopObjReadbackFailed(RuntimeError):
    def __init__(self, job_id, exit_code, checkpoint=OBJ_RAISED):
        super(SopObjReadbackFailed, self).__init__('SOP job failed after a recorded OBJ checkpoint')
        self.job_id = job_id
        self.exit_code = exit_code
        self.checkpoint = checkpoint


class SopWorkerAbnormalExit(RuntimeError):
    """Parent-observed Windows exit with an internally allocated job identifier."""
    def __init__(self, job_id, exit_code, checkpoint=None):
        if not isinstance(job_id, str) or not re.match(r'^[0-9a-f]{32}\Z', job_id):
            raise ValueError('Invalid job id')
        if type(exit_code) is not int or not 0x80000000 <= exit_code <= 0xffffffff:
            raise ValueError('Invalid Windows exit value')
        super(SopWorkerAbnormalExit, self).__init__('SOP worker exited abnormally')
        self.job_id = job_id
        if checkpoint not in (None, OBJ_BEFORE, OBJ_RETURNED, OBJ_RAISED, OBJ_HOM_ERROR, OBJ_PYTHON_ERROR, OBJ_GEOMETRY_FAILED) and checkpoint not in OBJ_UV_FAILURES:
            raise ValueError('Invalid OBJ checkpoint')
        self.exit_code = exit_code
        self.checkpoint = checkpoint



class RequestedNormalsFailed(RuntimeError):
    def __init__(self, job_id, normal_status):
        super(RequestedNormalsFailed, self).__init__('Required normals failed standard OBJ verification')
        self.job_id = job_id
        self.normal_status = normal_status


class SopResultUnverified(RuntimeError):
    def __init__(self, job_id):
        super(SopResultUnverified, self).__init__('Standard OBJ readback evidence is missing or inconsistent')
        self.job_id = job_id


def validate_working_directory(base,cwd):
 base=os.path.abspath(base);cwd=os.path.abspath(cwd);runs=os.path.join(base,'runs')
 if os.path.normcase(os.path.dirname(cwd))!=os.path.normcase(runs) or re.match(r'^[0-9a-f]{32}\Z',os.path.basename(cwd)) is None:raise ValueError('Only internally allocated job run directory')
 check_path(runs,cwd)
 return cwd
