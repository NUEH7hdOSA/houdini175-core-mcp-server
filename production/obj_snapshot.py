"""Read OBJ face-corner attributes for the small, fixed geometry diagnostic."""
import re

from corner_compare import validate_faces, validate_vector


INDEX = re.compile(r"[+-]?[0-9]+\Z")
VECTOR_DIMENSIONS = {"v": (3,), "vt": (2, 3), "vn": (3,)}
IGNORED_METADATA = frozenset(("g", "o", "s", "usemtl", "mtllib"))


def index_of(token, table):
    if not INDEX.match(token) or len(token) > 10:
        raise ValueError("Invalid OBJ index")
    value = int(token, 10)
    offset = value - 1 if value > 0 else len(table) + value
    if value == 0 or not 0 <= offset < len(table):
        raise ValueError("OBJ index outside the currently declared records")
    return table[offset]


def read_corner(token, tables):
    terms = token.split("/")
    if len(terms) > 3 or not terms[0] or (len(terms) > 1 and not terms[-1]):
        raise ValueError("Unsupported OBJ corner syntax")
    return {
        "position": index_of(terms[0], tables["v"]),
        "uv": index_of(terms[1], tables["vt"]) if len(terms) >= 2 and terms[1] else None,
        "normal": index_of(terms[2], tables["vn"]) if len(terms) == 3 else None,
    }


def obj_corner_snapshot(payload):
    """Parse v/vt/vn and polygon records. Metadata names never cause file access."""
    if not isinstance(payload, bytes) or len(payload) > 32768:
        raise ValueError("Expected a bounded OBJ byte string")
    text = payload.decode("ascii")
    tables = {name: [] for name in VECTOR_DIMENSIONS}
    faces = []
    for number, original in enumerate(text.splitlines(), 1):
        fields = original.split("#", 1)[0].split()
        if not fields:
            continue
        kind, values = fields[0], fields[1:]
        try:
            if kind in tables:
                if len(values) not in VECTOR_DIMENSIONS[kind] or len(tables[kind]) >= 256:
                    raise ValueError("Unexpected vector dimensions or OBJ record count")
                vector = tuple(float(value) for value in values)
                validate_vector(vector, VECTOR_DIMENSIONS[kind])
                tables[kind].append(vector)
            elif kind == "f":
                if not 3 <= len(values) <= 8 or len(faces) >= 16:
                    raise ValueError("Polygon lies outside this diagnostic's bounds")
                faces.append([read_corner(token, tables) for token in values])
            elif kind not in IGNORED_METADATA:
                raise ValueError("Unsupported OBJ record: " + kind)
        except ValueError as error:
            raise ValueError("OBJ line %d: %s" % (number, error))
    validate_faces(faces)
    corners = [corner for face in faces for corner in face]
    return {
        "faces": faces,
        "records": {name: len(values) for name, values in tables.items()},
        "face_count": len(faces),
        "corner_count": len(corners),
        "corners_with_uv": sum(corner["uv"] is not None for corner in corners),
        "corners_with_normal": sum(corner["normal"] is not None for corner in corners),
    }
