"""Compare closed polygon meshes after a standard OBJ load in Houdini's Python 2.7."""
from collections import Counter, defaultdict
from itertools import product
from math import floor, isinf, isnan


TOLERANCE = 1e-5


def snapshot(geometry, polygon_type):
    """Index positions by the HOM point number referenced by each primitive."""
    points = geometry.points()
    xyz = [None] * len(points)
    for point in points:
        index = point.number()
        coord = tuple(point.position())
        if (not 0 <= index < len(xyz) or xyz[index] is not None or len(coord) != 3
                or any(isnan(x) or isinf(x) for x in coord)):
            raise ValueError("Invalid OBJ comparison point")
        xyz[index] = coord
    rings = []
    for prim in geometry.prims():
        if prim.type() != polygon_type or not prim.isClosed():
            raise ValueError("Expected closed polygon for OBJ comparison")
        ring = tuple(vertex.point().number() for vertex in prim.vertices())
        if len(ring) < 3 or any(not 0 <= i < len(xyz) for i in ring):
            raise ValueError("Invalid polygon corner in OBJ comparison")
        rings.append(ring)
    return tuple(xyz), tuple(rings)


def directed_ring(ring):
    # Equal cyclic rotations represent the same face; winding is significant.
    first = min(ring)
    return min(ring[i:] + ring[:i] for i, value in enumerate(ring) if value == first)


def distance(a, b):
    return max(abs(a[i] - b[i]) for i in (0, 1, 2))


def cell(point):
    return tuple(int(floor(v / TOLERANCE)) for v in point)


def compare(reference, returned):
    return compare_with_mapping(reference, returned)[0]


def position_labels(source, returned):
    """Use each distinct source position as the initial label for topology matching."""
    labels = {}
    cells = defaultdict(list)
    for pos in source:
        if pos not in labels:
            labels[pos] = len(labels)
            cells[cell(pos)].append(pos)
    offsets = tuple(product((-1, 0, 1), repeat=3))
    right = []
    for pos in returned:
        if pos in labels:
            right.append(labels[pos])
            continue
        x, y, z = cell(pos)
        nearby = []
        for a, b, c in offsets:
            group = cells.get((x + a, y + b, z + c), ())
            if len(group) > 64:
                raise ValueError("OBJ point correspondence unverified in dense cluster")
            nearby.extend(other for other in group if distance(other, pos) <= TOLERANCE)
            if len(nearby) > 1:
                raise ValueError("OBJ position matches multiple distinct source positions")
        if not nearby:
            raise ValueError("OBJ position outside tolerance")
        right.append(labels[nearby[0]])
    return [labels[pos] for pos in source], right


def refine_labels(labels, faces, shared_ids):
    """Refine a point by its directed, incident polygon corners on both meshes' shared scale."""
    corners = [[] for _ in labels]
    for face in faces:
        size = len(face)
        for i, point in enumerate(face):
            corners[point].append((size, labels[face[i - 1]], labels[face[(i + 1) % size]]))
    result = []
    for label, uses in zip(labels, corners):
        signature = (label, tuple(sorted(uses)))
        result.append(shared_ids.setdefault(signature, len(shared_ids)))
    return result


def correspondence(source, returned, source_faces, returned_faces):
    left, right = position_labels(source, returned)
    # Stop if a pass no longer divides a class. Bound work even on long, symmetric strips.
    for iteration in range(9):
        counts = Counter(left)
        if counts != Counter(right):
            raise ValueError("OBJ point multiplicity or incident faces changed")
        if len(counts) == len(left):
            lookup = dict((label, index) for index, label in enumerate(left))
            method = "directed_neighbourhoods" if iteration else "position_neighbours"
            return [lookup[label] for label in right], method
        if iteration == 8:
            break
        classes = {}
        left = refine_labels(left, source_faces, classes)
        right = refine_labels(right, returned_faces, classes)
        if len(classes) == len(counts):
            break
    raise ValueError("OBJ coincident point correspondence unverified")


def compare_with_mapping(reference, returned):
    """Return a positive result only with a bijection preserving every directed face."""
    src, source_faces = reference
    dst, dest_faces = returned
    if not src or not source_faces or len(src) != len(dst) or len(source_faces) != len(dest_faces):
        raise ValueError("OBJ point or face count changed")
    face_counts = Counter(directed_ring(face) for face in source_faces)
    n = len(src)

    def certify(mapping, method):
        # Each caller supplies a full destination-to-source permutation.
        largest_error = max(distance(src[mapping[i]], dst[i]) for i in range(n))
        if largest_error > TOLERANCE:
            return None
        faces = Counter(directed_ring(tuple(mapping[i] for i in ring)) for ring in dest_faces)
        if faces != face_counts:
            return None
        return {"verified": True, "points": n, "polygons": len(source_faces),
                "corners": sum(map(len, source_faces)), "point_mapping": method,
                "max_position_error": largest_error, "position_tolerance": TOLERANCE,
                "shared_point_indices_and_directed_faces": True}

    result = certify(range(n), "point_numbers")
    if result:
        return result, range(n)

    # Try the full sorted permutation first. This also handles coincident points
    # when their relative numbering has survived export and re-import.
    mapping = [0] * n
    for original, loaded in zip(sorted(range(n), key=src.__getitem__),
                                sorted(range(n), key=dst.__getitem__)):
        mapping[loaded] = original
    result = certify(mapping, "sorted_positions")
    if result:
        return result, mapping

    mapping, method = correspondence(src, dst, source_faces, dest_faces)
    result = certify(mapping, method)
    if not result:
        raise ValueError("OBJ directed face connectivity or multiplicity changed")
    return result, mapping

def explicit_normals(geo, owner=None):
    """Read explicit N on the requested owner, or prefer vertex N for OBJ comparison."""
    if owner == 'point':
        attr = geo.findPointAttrib('N')
    else:
        attr = geo.findVertexAttrib('N')
        if attr is None and owner is None:
            attr = geo.findPointAttrib('N')
            owner = 'point'
        else:
            owner = 'vertex'
    if attr is None:
        return 'absent', ()
    rows = []
    for prim in geo.prims():
        vectors = []
        for vertex in prim.vertices():
            element = vertex if owner == 'vertex' else vertex.point()
            value = element.attribValue(attr)
            if (not isinstance(value, (list, tuple)) or len(value) != 3
                    or any(type(x) not in (int, float) or isnan(x) or isinf(x) for x in value)):
                return owner, None
            vectors.append(tuple(value))
        rows.append(tuple(vectors))
    return owner, rows


def compare_normals(source, returned, source_faces, returned_faces, point_map):
    """Compare explicit corner values on a previously verified directed mesh."""
    ref_owner, ref = source
    out_owner, out = returned
    result = {'source_owner': ref_owner, 'returned_owner': out_owner,
              'status': None, 'corners_compared': 0, 'corners_outside_tolerance': 0,
              'max_component_error': None, 'component_tolerance': TOLERANCE}
    if ref_owner == 'absent' or out_owner == 'absent':
        if ref_owner == out_owner:
            result['status'] = 'absent_both'
        else:
            result['status'] = 'missing' if out_owner == 'absent' else 'added'
        return result
    if ref is None or out is None:
        result['status'] = 'invalid_vector'
        return result

    def aligned(faces, rows, mapping=None):
        groups = {}
        if len(faces) != len(rows):
            return None
        for points, vectors in zip(faces, rows):
            ring = tuple(points) if mapping is None else tuple(mapping[p] for p in points)
            if len(ring) != len(vectors) or len(set(ring)) != len(ring):
                return None
            key = directed_ring(ring)
            if key in groups:
                return None
            start = ring.index(key[0])
            groups[key] = vectors[start:] + vectors[:start]
        return groups

    left = aligned(source_faces, ref)
    right = aligned(returned_faces, out, point_map)
    if left is None or right is None or set(left) != set(right):
        result['status'] = 'correspondence_unverified'
        return result
    worst = 0.
    for key, vectors in left.items():
        for a, b in zip(vectors, right[key]):
            error = distance(a, b)
            worst = max(worst, error)
            result['corners_compared'] += 1
            result['corners_outside_tolerance'] += int(error > TOLERANCE)
    result['max_component_error'] = worst
    result['status'] = 'changed' if result['corners_outside_tolerance'] else 'match'
    return result
