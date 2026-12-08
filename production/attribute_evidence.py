"""Record UV/normal snapshots on the two sides of an isolated named-file conversion."""
import hashlib
import os

from corner_compare import compare_snapshots
from file_conversion import write_receipt
from hom_corner_snapshot import geometry_corner_snapshot
from obj_snapshot import obj_corner_snapshot
from order_trace import error_detail, tracked_errors
from stages import compare_attribute_stages, stage_summary


MAX_OBJ_BYTES = 32768


def record_export(job, sop_geometry, polygon_type, verify_path):
    """Read the job's emitted OBJ, bind its exact bytes to the snapshots, and persist them."""
    verify_path(job)
    path = os.path.join(job, "artifacts", "geometry.obj")
    verify_path(path)
    with open(path, "rb") as stream:
        payload = stream.read(MAX_OBJ_BYTES + 1)
    emitted = obj_corner_snapshot(payload)
    sop = geometry_corner_snapshot(sop_geometry, polygon_type)
    receipt = {
        "schema": 1, "worker_pid": os.getpid(), "obj_bytes": len(payload),
        "obj_sha256": hashlib.sha256(payload).hexdigest(), "sop": sop, "obj": emitted,
        "sop_to_obj": compare_snapshots(sop["faces"], emitted["faces"]),
    }
    write_receipt(os.path.join(job, "export-attributes.json"), receipt)
    return receipt


def record_readback(job, exported, geometry, polygon_type, bgeo_load, verify_path):
    """Keep the export verdict even if conversion, loading, or snapshot collection fails."""
    verify_path(job)
    if exported["worker_pid"] != os.getpid():
        raise ValueError("Export receipt belongs to another worker")
    result = {
        "schema": 1, "worker_pid": os.getpid(), "obj_sha256": exported["obj_sha256"],
        "bgeo_load": bgeo_load, "bgeo_snapshot": {"status": "not_attempted"},
        "stages": {"sop": stage_summary(exported["sop"]), "obj": stage_summary(exported["obj"])},
        "sop_to_obj": exported["sop_to_obj"],
    }
    try:
        if bgeo_load["status"] != "loaded":
            return result
        if geometry is None:
            result["bgeo_snapshot"] = {"status": "unavailable", "reason": "No in-memory geometry"}
            return result
        try:
            bg_snapshot = geometry_corner_snapshot(geometry, polygon_type)
            result.update(compare_attribute_stages(exported["sop"], exported["obj"], bg_snapshot))
            result["bgeo_snapshot"] = {"status": "captured"}
        except tracked_errors() as error:
            kind, message = error_detail(error)
            result["bgeo_snapshot"] = {"status": "unavailable", "error_type": kind, "error": message}
        return result
    finally:
        write_receipt(os.path.join(job, "readback-attributes.json"), result)
