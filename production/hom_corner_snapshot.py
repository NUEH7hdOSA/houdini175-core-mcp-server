"""Snapshot the corners of a small closed-polygon Houdini geometry for an isolated test."""
from corner_compare import validate_faces


def attribute_source(geometry, name):
    vertex = geometry.findVertexAttrib(name)
    point = geometry.findPointAttrib(name)
    return vertex, point


def attribute_value(vertex, point, attributes):
    vertex_attribute, point_attribute = attributes
    if vertex_attribute is not None:
        return vertex.attribValue(vertex_attribute)
    if point_attribute is not None:
        return point.attribValue(point_attribute)
    return None


def geometry_corner_snapshot(geometry, polygon_type):
    prims = geometry.prims()
    if not 1 <= len(prims) <= 16:
        raise ValueError("Expected a small set of polygon faces")

    attributes = {key: attribute_source(geometry, name)
                  for key, name in (("uv", "uv"), ("normal", "N"))}
    faces = []
    for prim in prims:
        if prim.type() != polygon_type or not prim.isClosed():
            raise ValueError("Expected closed polygons")
        vertices = prim.vertices()
        if not 3 <= len(vertices) <= 8:
            raise ValueError("Expected bounded polygon corners")
        face = []
        for vertex in vertices:
            point = vertex.point()
            corner = {"position": tuple(point.position())}
            corner.update((name, attribute_value(vertex, point, pair)) for name, pair in attributes.items())
            face.append(corner)
        faces.append(face)

    validate_faces(faces)
    owners = {}
    for name, (vertex_attribute, point_attribute) in attributes.items():
        owner = "vertex" if vertex_attribute is not None else "point" if point_attribute is not None else None
        owners[name] = {"selected": owner, "vertex_exists": vertex_attribute is not None,
                        "point_exists": point_attribute is not None}
    corners = [corner for face in faces for corner in face]
    return {
        "faces": faces, "attributes": owners, "face_count": len(faces), "corner_count": len(corners),
        "corners_with_uv": sum(corner["uv"] is not None for corner in corners),
        "corners_with_normal": sum(corner["normal"] is not None for corner in corners),
    }
