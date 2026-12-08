"""Isolated fixed-box experiment for an OBJ-derived BGEO file in a single worker."""
import hashlib
import os

from file_conversion import prepare_converted_geometry, write_receipt
from order_trace import error_detail, tracked_errors
from attribute_evidence import record_readback


def read_obj_derived_bgeo(job, converter_command, verify_path, hou, exported):
    conversion = prepare_converted_geometry(
        job, converter_command, verify_path, exported["obj_bytes"], exported["obj_sha256"],
    )
    geometry = None
    result = {"schema": 1, "route": "obj_converter_named_bgeo", "conversion": conversion,
              "bgeo_load": {"status": "not_attempted"}}
    try:
        if conversion["state"] != "ready_for_hom":
            return result

        path = conversion["output_path"]
        try:
            verify_path(path)
            with open(path, "rb") as stream:
                payload = stream.read(8193)
            if len(payload) != conversion["output_bytes"] or hashlib.sha256(payload).hexdigest() != conversion["output_sha256"]:
                result["bgeo_load"] = {"status": "precheck_failed", "reason": "converted file changed"}
                return result
        except tracked_errors() as error:
            kind, message = error_detail(error)
            result["bgeo_load"] = {"status": "precheck_failed", "error_type": kind, "error": message}
            return result

        try:
            geometry = hou.Geometry()
        except tracked_errors() as error:
            kind, message = error_detail(error)
            result["bgeo_load"] = {"status": "geometry_creation_failed", "error_type": kind, "error": message}
            return result

        try:
            geometry.loadFromFile(path)
        except tracked_errors() as error:
            kind, message = error_detail(error)
            result["bgeo_load"] = {"status": "failed", "error_type": kind, "error": message}
            return result
        result["bgeo_load"] = {"status": "loaded"}
        return result
    finally:
        write_receipt(os.path.join(job, "obj-conversion", "readback.json"), result)
        result["attribute_checks"] = record_readback(
            job, exported, geometry, hou.primType.Polygon, result["bgeo_load"], verify_path,
        )
