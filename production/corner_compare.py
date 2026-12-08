"""Bounded correspondence for a small isolated UV box diagnostic."""
import math


TOLERANCE = 1e-5


def validate_vector(values, sizes):
    if not isinstance(values, (list, tuple)) or len(values) not in sizes:
        raise ValueError("Unexpected corner vector dimensions")
    if any(type(value) not in (int, float) or math.isnan(value)
           or math.isinf(value) or abs(value) > 1000000 for value in values):
        raise ValueError("Non-finite or out-of-range corner vector")


def validate_faces(faces):
    if not isinstance(faces, (list, tuple)) or not 1 <= len(faces) <= 16:
        raise ValueError("Expected a small set of polygon faces")
    for face in faces:
        if not isinstance(face, (list, tuple)) or not 3 <= len(face) <= 8:
            raise ValueError("Expected bounded polygon corners")
        for corner in face:
            validate_vector(corner["position"], (3,))
            for attribute, sizes in (("uv", (2, 3)), ("normal", (3,))):
                if corner.get(attribute) is not None:
                    validate_vector(corner[attribute], sizes)


def component_error(left, right):
    return max(abs(a - b) for a, b in zip(left, right))


def face_alignments(reference, observed):
    if len(reference) != len(observed):
        return
    count = len(reference)
    for direction in (1, -1):
        for offset in range(count):
            ordered = [observed[(offset + direction * index) % count] for index in range(count)]
            errors = [component_error(left["position"], right["position"])
                      for left, right in zip(reference, ordered)]
            if max(errors) <= TOLERANCE:
                yield direction, ordered, max(errors)


def match_faces(reference, observed):
    if len(reference) != len(observed):
        return "mismatch", []
    matches = []
    for face in reference:
        candidates = [
            (index, direction, ordered, error)
            for index, other_face in enumerate(observed)
            for direction, ordered, error in face_alignments(face, other_face)
        ]
        if not candidates:
            return "mismatch", []
        if len(candidates) != 1:
            return "ambiguous", []
        matches.append(candidates[0])
    if len(set(match[0] for match in matches)) != len(matches):
        return "ambiguous", []
    return "match", matches


def measure_attribute(corners, name, dimensions):
    reference_count = sum(left.get(name) is not None for left, _ in corners)
    observed_count = sum(right.get(name) is not None for _, right in corners)
    count = len(corners)
    result = {"corners": count, "reference_present": reference_count, "observed_present": observed_count}
    if reference_count == 0:
        result["status"] = "reference_absent"
    elif observed_count == 0:
        result["status"] = "observed_absent"
    elif reference_count != count or observed_count != count:
        result["status"] = "partial"
    else:
        error = max(component_error(left[name][:dimensions], right[name][:dimensions]) for left, right in corners)
        result.update(status="match" if error <= TOLERANCE else "mismatch", max_component_error=error)
    return result


def compare_snapshots(reference, observed):
    """Align polygon cycles by positions so attribute values cannot influence correspondence."""
    validate_faces(reference)
    validate_faces(observed)
    connectivity, matches = match_faces(reference, observed)
    result = {"connectivity": connectivity, "winding": "not_compared",
              "uv": {"status": "not_compared"}, "normal": {"status": "not_compared"}}
    if connectivity != "match":
        return result
    corners = [
        (left, right)
        for face, match in zip(reference, matches)
        for left, right in zip(face, match[2])
    ]
    reversed_faces = sum(match[1] == -1 for match in matches)
    result.update(
        winding="match" if reversed_faces == 0 else "mismatch",
        reversed_faces=reversed_faces,
        max_position_error=max(match[3] for match in matches),
        uv=measure_attribute(corners, "uv", 2),
        normal=measure_attribute(corners, "normal", 3),
    )
    return result
