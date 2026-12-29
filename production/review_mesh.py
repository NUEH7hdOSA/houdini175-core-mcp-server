"""The mesh behind a model review: polygons read from an OBJ or GLB, the nearest face, and ways to pick faces.

A review marks faces and places of a model.  Everything here works on plain lists, without Houdini:

  Mesh            points, polygons (outside seen counter-clockwise, as in OBJ and glTF), the object each polygon is from
  Mesh.nearest    the closest face among those that face the same way as a given direction
  piece, smooth, spread, inside    faces picked from a place, by shape or by distance along the surface
  same_faces, face_map, move_place    carry marks to another version of the model
  reference_obj   the model with its parts as groups, for the part_group and part_names nodes

"The same way" is one rule everywhere (also in the VEX of part_labels.py): the strongest axis of the direction is taken,
and a face counts when its normal has a positive share of that axis.  So a sleeve never takes the mark of the arm's other
side, and thin parts keep their two sides apart.  Python 2.7 (worker) and 3 (parent).
"""
import heapq
import math

MAX_FACES = 200000
MAX_POINTS = 400000
WELD = 1e-6        # share of the size: points closer than this count as one when neighbours are looked up
NO_PART = 'pl_none'  # names starting with pl_ are kept for part_labels.py
CHECK, LOST = .01, .05   # share of the size a mark may move to a changed mesh: above CHECK look at it, above LOST it is lost


class MeshError(ValueError):
    pass


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    size = math.sqrt(dot(a, a))
    return (a[0] / size, a[1] / size, a[2] / size) if size > 0 else (0., 0., 0.)


def distance(a, b):
    d = sub(a, b)
    return math.sqrt(dot(d, d))


def strongest(n):
    """(axis, sign) of the largest component of a direction; ties go to the first axis."""
    axis = max(range(3), key=lambda k: (abs(n[k]), -k))
    return axis, 1. if n[axis] >= 0 else -1.


def on_triangle(p, a, b, c):
    """(closest place, weights of a, b, c) on a triangle."""
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a, (1., 0., 0.)
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b, (0., 1., 0.)
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        t = d1 / (d1 - d3) if d1 != d3 else 0.
        return tuple(a[k] + t * ab[k] for k in range(3)), (1. - t, t, 0.)
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c, (0., 0., 1.)
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        t = d2 / (d2 - d6) if d2 != d6 else 0.
        return tuple(a[k] + t * ac[k] for k in range(3)), (1. - t, 0., t)
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0:
        span = (d4 - d3) + (d5 - d6)
        t = (d4 - d3) / span if span else 0.
        return tuple(b[k] + t * (c[k] - b[k]) for k in range(3)), (0., 1. - t, t)
    total = va + vb + vc
    if total == 0:
        return a, (1., 0., 0.)
    v, w = vb / total, vc / total
    return tuple(a[k] + v * ab[k] + w * ac[k] for k in range(3)), (1. - v - w, v, w)


class Mesh(object):
    def __init__(self, points, faces, objects=None, names=()):
        """objects: for each face the index of its name in names (a GLB mesh), or None."""
        if not points or not faces or len(points) > MAX_POINTS or len(faces) > MAX_FACES:
            raise MeshError('a review takes a model of 1 to %d faces and at most %d points; this one has %d and %d'
                            % (MAX_FACES, MAX_POINTS, len(faces), len(points)))
        self.points = [tuple(float(v) for v in p) for p in points]
        if any(v != v or abs(v) > 1e6 for p in self.points for v in p):
            raise MeshError('the model has points without a usable place')
        self.faces = [tuple(f) for f in faces]
        self.objects = list(objects) if objects is not None else [0] * len(self.faces)
        self.names = list(names)
        self.low = tuple(min(p[k] for p in self.points) for k in range(3))
        self.high = tuple(max(p[k] for p in self.points) for k in range(3))
        self.size = distance(self.low, self.high) or 1.
        self.normals = [self._normal(f) for f in self.faces]
        self.centres = [tuple(sum(self.points[i][k] for i in f) / float(len(f)) for k in range(3)) for f in self.faces]
        self._weld = self._edges = self._grid = None

    def _normal(self, face):
        """Newell normal, unit length; zero for a face without area."""
        total = [0., 0., 0.]
        for i, p in enumerate(face):
            a, b = self.points[p], self.points[face[(i + 1) % len(face)]]
            total[0] += (a[1] - b[1]) * (a[2] + b[2])
            total[1] += (a[2] - b[2]) * (a[0] + b[0])
            total[2] += (a[0] - b[0]) * (a[1] + b[1])
        return unit(total)

    # ---- neighbours -------------------------------------------------------------------------------------------------

    def weld(self):
        """For each point the number of the first point at the same place: seams of a GLB hold together."""
        if self._weld is None:
            step, seen, self._weld = max(self.size * WELD, 1e-12), {}, []
            for i, p in enumerate(self.points):
                self._weld.append(seen.setdefault(tuple(int(round(v / step)) for v in p), i))
        return self._weld

    def neighbours(self):
        """For each face the faces across its edges."""
        if self._edges is None:
            weld, edges = self.weld(), {}
            for n, face in enumerate(self.faces):
                for i, p in enumerate(face):
                    a, b = weld[p], weld[face[(i + 1) % len(face)]]
                    if a != b:
                        edges.setdefault((min(a, b), max(a, b)), []).append(n)
            self._edges = [[] for _ in self.faces]
            for users in edges.values():
                for n in users if len(users) <= 8 else ():
                    self._edges[n].extend(m for m in users if m != n)
        return self._edges

    # ---- the nearest face -------------------------------------------------------------------------------------------

    def corners(self, face, k):
        """The k-th triangle of a face, fanned from its first corner."""
        f = self.faces[face]
        return self.points[f[0]], self.points[f[k + 1]], self.points[f[k + 2]]

    def _cells(self):
        if self._grid is None:
            count = sum(len(f) - 2 for f in self.faces)
            spans = [self.high[k] - self.low[k] for k in range(3)]
            area = 2. * (spans[0] * spans[1] + spans[1] * spans[2] + spans[2] * spans[0])
            cell = max(math.sqrt(area / count) * 1.5 if area else 0., self.size / 200.)
            grid = {}
            for n, face in enumerate(self.faces):
                for k in range(len(face) - 2):
                    tri = self.corners(n, k)
                    lo = [int(math.floor((min(p[a] for p in tri) - self.low[a]) / cell)) for a in range(3)]
                    hi = [int(math.floor((max(p[a] for p in tri) - self.low[a]) / cell)) for a in range(3)]
                    for x in range(lo[0], hi[0] + 1):
                        for y in range(lo[1], hi[1] + 1):
                            for z in range(lo[2], hi[2] + 1):
                                grid.setdefault((x, y, z), []).append((n, k))
            self._grid = (cell, grid, [int(math.floor(s / cell)) for s in spans])
        return self._grid

    def nearest(self, place, direction=None):
        """{'face', 'triangle', 'weights', 'at', 'normal', 'distance'}, or None when no face looks that way."""
        cell, grid, top = self._cells()
        look = strongest(direction) if direction is not None and any(direction) else None
        start = [int(math.floor((place[a] - self.low[a]) / cell)) for a in range(3)]
        # the first ring that touches the grid, and the last that still can
        ring = max([0] + [max(-start[a], start[a] - top[a]) for a in range(3)])
        last = max(max(start[a], top[a] - start[a]) for a in range(3))
        best, found, seen = None, None, set()
        while ring <= last:
            for key in _shell(start, ring, top):
                for item in grid.get(key, ()):
                    if item in seen:
                        continue
                    seen.add(item)
                    if look is not None and self.normals[item[0]][look[0]] * look[1] <= 0:
                        continue
                    at, weights = on_triangle(place, *self.corners(*item))
                    far = distance(at, place)
                    if best is None or far < best or (far == best and item < found[0]):
                        best, found = far, (item, at, weights)
            if best is not None and best <= ring * cell:
                break
            ring += 1
        if found is None:
            return None
        (face, k), at, weights = found
        return {'face': face, 'triangle': k, 'weights': weights, 'at': at, 'normal': self.normals[face], 'distance': best}

    def place(self, face, triangle, weights):
        """The place of a mark kept as face, triangle and weights, on this shape of the mesh."""
        tri = self.corners(face, triangle)
        return tuple(sum(w * p[k] for w, p in zip(weights, tri)) for k in range(3))

    # ---- picking faces ----------------------------------------------------------------------------------------------

    def piece(self, face):
        """All faces that hang together with this one."""
        around, seen, todo = self.neighbours(), set((face,)), [face]
        while todo:
            for n in around[todo.pop()]:
                if n not in seen:
                    seen.add(n)
                    todo.append(n)
        return seen

    def smooth(self, face, angle):
        """Faces reached from this one without crossing an edge sharper than angle (degrees)."""
        limit = math.cos(math.radians(angle)) - 1e-9
        around, seen, todo = self.neighbours(), set((face,)), [face]
        while todo:
            here = todo.pop()
            for n in around[here]:
                if n not in seen and dot(self.normals[here], self.normals[n]) >= limit:
                    seen.add(n)
                    todo.append(n)
        return seen

    def spread(self, seeds, allowed=None):
        """{face: seed key}: every face goes to the seed that is closest along the surface.

        seeds [(key, face)].  Crossing an edge costs more the more it bends inwards (or sharply), so borders settle in
        folds and creases, where parts usually meet.  allowed limits the faces that may be given out."""
        around, out, queue = self.neighbours(), {}, []
        for order, (key, face) in enumerate(seeds):
            heapq.heappush(queue, (0., order, face, key))
        while queue:
            far, order, face, key = heapq.heappop(queue)
            if face in out:
                continue
            out[face] = key
            for n in around[face]:
                if n in out or (allowed is not None and n not in allowed):
                    continue
                step = sub(self.centres[n], self.centres[face])
                bend = 1. - dot(self.normals[face], self.normals[n])      # 0 flat, 1 a right angle, 2 folded back
                inwards = dot(step, self.normals[face]) > 0
                cost = math.sqrt(dot(step, step)) * (1. + (24. if inwards else 6.) * bend)
                heapq.heappush(queue, (far + cost + 1e-12, order, n, key))
        return out

    def inside(self, test):
        """Faces whose centre passes the test."""
        return set(n for n, c in enumerate(self.centres) if test(c))

    def measure(self, faces):
        """Where a set of faces is, for a reader without the picture."""
        used = [self.points[i] for n in faces for i in self.faces[n]]
        centre = [sum(self.centres[n][k] for n in faces) / float(len(faces)) for k in range(3)]
        return {'faces': len(faces), 'centre': rounded(centre),
                'low': rounded([min(p[k] for p in used) for k in range(3)]),
                'high': rounded([max(p[k] for p in used) for k in range(3)])}


def _shell(start, ring, top):
    """Cells of the grid at exactly ring steps from start."""
    span = [range(max(0, start[a] - ring), min(top[a], start[a] + ring) + 1) for a in range(3)]
    for x in span[0]:
        for y in span[1]:
            if abs(x - start[0]) == ring or abs(y - start[1]) == ring:
                for z in span[2]:
                    yield (x, y, z)
            else:
                for z in (start[2] - ring, start[2] + ring):
                    if 0 <= z <= top[2]:
                        yield (x, y, z)


def rounded(values, digits=6):
    return [round(v, digits) + 0. for v in values]


# ---- ranges: faces as [[first, count], ...] -------------------------------------------------------------------------

def to_ranges(faces):
    out = []
    for n in sorted(faces):
        if out and out[-1][0] + out[-1][1] == n:
            out[-1][1] += 1
        else:
            out.append([n, 1])
    return out


def from_ranges(value, count):
    """The set of faces, or MeshError when it is not a list of [first, count] inside the model."""
    whole = lambda v: type(v) is int
    if not isinstance(value, list) or len(value) > count:
        raise MeshError('faces need a list of [first face, number of faces]')
    out = set()
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2 or not all(whole(v) for v in pair) \
                or pair[0] < 0 or pair[1] < 1 or pair[0] + pair[1] > count:
            raise MeshError('faces need [first face, number of faces] inside 0 to %d, got %r' % (count - 1, pair))
        out.update(range(pair[0], pair[0] + pair[1]))
    return out


# ---- another version of the model -----------------------------------------------------------------------------------

def same_faces(old, new):
    """The same points and polygons in the same order, wherever the points are now."""
    return len(old.points) == len(new.points) and old.faces == new.faces


def grade(far, size):
    return 'ok' if far <= CHECK * size else 'check' if far <= LOST * size else 'lost'


def move_place(old, new, place, same):
    """(place on the new mesh, 'ok' | 'check' | 'lost', distance).  place: {'face', 'triangle', 'weights', 'at', 'normal'}."""
    if same:
        at = new.place(place['face'], place['triangle'], place['weights'])
        return {'face': place['face'], 'triangle': place['triangle'], 'weights': place['weights'], 'at': at,
                'normal': new.normals[place['face']]}, 'ok', distance(at, place['at'])
    found = new.nearest(place['at'], place['normal'])
    if found is None:
        found = new.nearest(place['at'])
        found['distance'] = max(found['distance'], 2 * LOST * old.size)
    far = found.pop('distance')
    return found, grade(far, old.size), far


def face_map(old, new, same):
    """For each face of the new mesh the face of the old one it came from, or None where nothing is near."""
    if same:
        return list(range(len(new.faces)))
    out = []
    for centre, normal in zip(new.centres, new.normals):
        found = old.nearest(centre, normal)
        out.append(found['face'] if found and found['distance'] <= LOST * old.size else None)
    return out


# ---- readers --------------------------------------------------------------------------------------------------------

def read_obj(data):
    """Mesh of the points and polygons of OBJ bytes; colours, materials and lines are left out."""
    return Mesh(*obj_parts(data, MAX_FACES, MAX_POINTS))


def obj_parts(data, most_faces, most_points):
    """(points, faces, object of each face, object names) of OBJ bytes."""
    points, faces, objects, names, current = [], [], [], [], 0
    for line in data.splitlines():
        fields = line.split(b'#')[0].split()
        if not fields:
            continue
        try:
            if fields[0] == b'v':
                points.append(tuple(float(v) for v in fields[1:4]))
                if len(points[-1]) != 3:
                    raise ValueError()
            elif fields[0] == b'o' and len(fields) > 1:
                name = b' '.join(fields[1:]).decode('utf-8', 'replace')[:128]
                if name not in names:
                    names.append(name)
                current = names.index(name)
            elif fields[0] == b'f':
                ring = []
                for corner in fields[1:]:
                    index = int(corner.split(b'/')[0])
                    index = index - 1 if index > 0 else len(points) + index
                    if not 0 <= index < len(points):
                        raise ValueError()
                    ring.append(index)
                if len(ring) < 3:
                    raise ValueError()
                faces.append(ring)
                objects.append(current)
        except ValueError:
            raise MeshError('the OBJ has a line that cannot be read')
        if len(faces) > most_faces or len(points) > most_points:
            raise MeshError('the OBJ has more than %d faces or %d points' % (most_faces, most_points))
    return points, faces, objects, names


def read_glb(data):
    """Mesh of all triangles of a GLB in its rest pose, one object per glTF mesh."""
    from compare_skinned import _skinned, read_skinned
    try:
        scene = read_skinned(data, triangles=True)
    except (KeyError, IndexError, TypeError) as failed:
        raise MeshError('the GLB cannot be read (%s)' % type(failed).__name__)
    points, faces, objects, names = [], [], [], []
    for name, mesh in scene['meshes'].items():
        flat, start, tri = _skinned(mesh, scene['joints']), len(points), mesh.get('triangles') or []
        points += [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        faces += [(start + tri[i], start + tri[i + 1], start + tri[i + 2]) for i in range(0, len(tri) - 2, 3)]
        objects += [len(names)] * (len(tri) // 3)
        names.append(name)
    return Mesh(points, faces, objects, names)


def reference_obj(mesh, labels):
    """OBJ bytes of the mesh with every face in a group named after its part (labels: the name of each face, or None)."""
    lines, current = ['v %.9g %.9g %.9g' % p for p in mesh.points], False
    for face, label in zip(mesh.faces, labels):
        if label != current:
            current = label
            lines.append('g ' + (label or NO_PART))
        lines.append('f ' + ' '.join('%d' % (p + 1) for p in face))
    return ('\n'.join(lines) + '\n').encode('ascii')


def read_reference(data):
    """(mesh, labels) of reference_obj."""
    labels, current = [], None
    for line in data.splitlines():
        if line.startswith(b'g '):
            current = line[2:].decode('ascii')
            current = None if current == NO_PART else current
        elif line.startswith(b'f '):
            labels.append(current)
    return read_obj(data), labels
