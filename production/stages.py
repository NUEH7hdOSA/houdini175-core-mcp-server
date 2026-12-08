"""Evidence for attribute comparison across SOP, emitted OBJ, and loaded BGEO."""
from corner_compare import compare_snapshots
from hom_corner_snapshot import geometry_corner_snapshot
from obj_snapshot import obj_corner_snapshot


def stage_summary(snapshot):
    summary = {key: snapshot[key] for key in (
        "face_count", "corner_count", "corners_with_uv", "corners_with_normal",
    )}
    for key in ("attributes", "records"):
        if key in snapshot:
            summary[key] = snapshot[key]
    return summary


def compare_attribute_stages(sop, emitted_obj, bgeo):
    """Compare both transitions and net change without merging their outcomes."""
    return {
        "stages": {
            "sop": stage_summary(sop), "obj": stage_summary(emitted_obj), "bgeo": stage_summary(bgeo),
        },
        "sop_to_obj": compare_snapshots(sop["faces"], emitted_obj["faces"]),
        "obj_to_bgeo": compare_snapshots(emitted_obj["faces"], bgeo["faces"]),
        "sop_to_bgeo": compare_snapshots(sop["faces"], bgeo["faces"]),
    }


def inspect_attribute_stages(sop_geometry, obj_bytes, bgeo_geometry, polygon_type):
    sop = geometry_corner_snapshot(sop_geometry, polygon_type)
    emitted_obj = obj_corner_snapshot(obj_bytes)
    bgeo = geometry_corner_snapshot(bgeo_geometry, polygon_type)
    return compare_attribute_stages(sop, emitted_obj, bgeo)
