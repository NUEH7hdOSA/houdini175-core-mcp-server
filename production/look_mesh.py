"""A model as triangles with its colours, and its picture seen from far away (parallel projection).  No Houdini, no numpy.

  load        triangles, uv, vertex colours and base colour textures of GLB or OBJ bytes, in the rest pose
  View        a direction to look from: turn (degrees from the front of the model towards its left hand) and up
  draw        which triangle each pixel of a picture shows, and how near it is
  colours     the plain (unlit) colour of each pixel of such a picture

World: +y up, the model faces +z, its left hand is at +x.  Python 3 (parent).
"""
import math

MAX_TRIANGLES = 200000
MAX_TEXTURE = 2048 * 2048
GREY = (176, 176, 176)


class LookError(ValueError):
    pass


class Model(object):
    """points [(x, y, z)], triangles [(a, b, c)]; per triangle its mesh (index in names) and material (index in materials)."""

    def __init__(self, points, triangles, uv=None, vertex_colours=None, mesh_of=None, material_of=None, names=(), materials=()):
        if not points or not triangles:
            raise LookError('the model has no faces')
        if len(triangles) > MAX_TRIANGLES:
            raise LookError('the model has %d triangles, more than %d' % (len(triangles), MAX_TRIANGLES))
        if any(not math.isfinite(v) for p in points for v in p):
            raise LookError('the model has points without a usable place')
        self.points, self.triangles, self.uv, self.vertex_colours = points, triangles, uv, vertex_colours or {}
        self.mesh_of = mesh_of or [0] * len(triangles)
        self.material_of = material_of or [0] * len(triangles)
        self.names, self.materials = list(names) or ['model'], list(materials) or [None]
        self.warnings = []

    @property
    def coloured(self):
        return bool(self.vertex_colours) or any(m and (m['image'] or m['colour'] != (1., 1., 1.)) for m in self.materials)

    def only(self, names=None, low=None, high=None):
        """The triangles of some meshes, or whose middle lies in a box."""
        keep = []
        chosen = None if names is None else set(i for i, n in enumerate(self.names) if n in names)
        for t, tri in enumerate(self.triangles):
            if chosen is not None and self.mesh_of[t] not in chosen:
                continue
            if low is not None:
                a, b, c = (self.points[v] for v in tri)
                if not all(low[k] <= (a[k] + b[k] + c[k]) / 3. <= high[k] for k in range(3)):
                    continue
            keep.append(t)
        if not keep:
            raise LookError('no faces are left of the model')
        out = Model(self.points, [self.triangles[t] for t in keep], self.uv, self.vertex_colours, [self.mesh_of[t] for t in keep],
                    [self.material_of[t] for t in keep], self.names, self.materials)
        out.warnings = self.warnings
        return out

    def normal(self, t):
        a, b, c = (self.points[v] for v in self.triangles[t])
        u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        size = math.sqrt(sum(k * k for k in n))
        return tuple(k / size for k in n) if size > 0 else (0., 0., 0.)


# ---- reading --------------------------------------------------------------------------------------------------------

def load(data, name, textures_of=None):
    """Model of the bytes of a .glb or .obj.  textures_of: only the pictures of these meshes are read (large ones take seconds)."""
    try:
        return _glb(data, textures_of) if name.lower().endswith('.glb') or data[:4] == b'glTF' else _obj(data)
    except LookError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        raise LookError('the model cannot be read: %s' % (str(error)[:200] or type(error).__name__))


def _obj(data):
    from review_mesh import read_obj
    mesh = read_obj(data)
    triangles, owner = [], []
    for face, item in zip(mesh.faces, mesh.objects):
        for k in range(1, len(face) - 1):
            triangles.append((face[0], face[k], face[k + 1]))
            owner.append(item)
    return Model(mesh.points, triangles, mesh_of=owner, names=mesh.names)


def _glb(data, textures_of=None):
    from compare_skinned import _skinned, read_skinned
    from glb_io import _accessor
    scene = read_skinned(data, triangles=True)
    document, blob, cache = scene['document'], scene['blob'], scene['cache']
    warnings = []
    points, uv, colours, triangles, owner, material_of, names = [], [], {}, [], [], [], []
    by_name = _mesh_documents(document)
    shown = None if textures_of is None else set(p.get('material') for n in textures_of for p in by_name.get(n, {}).get('primitives', []))
    materials = [_material(document, blob, m, warnings, shown is None or k in shown) for k, m in enumerate(document.get('materials', []))] + [None]
    for name, mesh in scene['meshes'].items():
        start, flat, index = len(points), _skinned(mesh, scene['joints']), mesh.get('triangles') or []
        points += [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        uv += [tuple(mesh['UV'][i:i + 2]) for i in range(0, len(mesh['UV']), 2)]
        triangles += [(start + index[i], start + index[i + 1], start + index[i + 2]) for i in range(0, len(index) - 2, 3)]
        owner += [len(names)] * (len(index) // 3)
        names.append(name)
        seen, at = {}, start
        for primitive in by_name[name].get('primitives', []):
            if primitive.get('mode', 4) != 4:
                continue
            position = primitive['attributes']['POSITION']
            count = document['accessors'][position]['count']
            faces = document['accessors'][primitive['indices']]['count'] if 'indices' in primitive else count
            material_of += [primitive.get('material', len(materials) - 1)] * (faces // 3)
            if position in seen:
                continue
            seen[position] = at
            if 'COLOR_0' in primitive['attributes']:
                accessor = document['accessors'][primitive['attributes']['COLOR_0']]
                values, width = _accessor(document, blob, primitive['attributes']['COLOR_0'], cache)[0], 4 if accessor['type'] == 'VEC4' else 3
                full = {5121: 255., 5123: 65535.}.get(accessor['componentType'], 1.)
                for v in range(count):
                    colours[at + v] = tuple(_display(values[v * width + k] / full) for k in range(3))
            at += count
    out = Model(points, triangles, uv, colours, owner, material_of, names, materials)
    out.warnings = warnings
    return out


def _mesh_documents(document):
    """{the name read_skinned gives a mesh: its document}"""
    out = {}
    for index, node in enumerate(document.get('nodes', [])):
        if 'mesh' in node:
            mesh = document['meshes'][node['mesh']]
            name = mesh.get('name') or node.get('name') or 'mesh_%d' % node['mesh']
            out[name if name not in out else '%s#%d' % (name, index)] = mesh
    return out


def _display(linear):
    """A linear colour value 0-1 as it is stored in a picture (sRGB), 0-1."""
    v = min(1., max(0., linear))
    return 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055


def _material(document, blob, material, warnings, shown=True):
    pbr = material.get('pbrMetallicRoughness') or {}
    image, texture = None, pbr.get('baseColorTexture')
    if shown and texture is not None and not texture.get('texCoord'):
        source = document['images'][document['textures'][texture['index']]['source']]
        if 'bufferView' in source:
            view = document['bufferViews'][source['bufferView']]
            first = view.get('byteOffset', 0)
            try:
                image = Picture(blob[first:first + view['byteLength']])
            except LookError as refused:
                warnings.append('texture of material %s is not shown: %s' % (material.get('name', '?'), refused))
        else:
            warnings.append('texture of material %s is not inside the GLB and is not shown' % material.get('name', '?'))
    return {'colour': tuple(_display(v) for v in pbr.get('baseColorFactor', (1., 1., 1.))[:3]), 'image': image}


class Picture(object):
    """A decoded PNG: planes [R, G, B, A], each a list of rows of bytes."""

    def __init__(self, blob):
        from compare_skinned import CompareRefused
        from measurement_report import decode
        if blob[:2] == b'\xff\xd8':
            raise LookError('is a JPEG; save it as PNG')
        try:
            self.width, self.height, self.planes = decode(bytes(blob), '', MAX_TEXTURE)
        except CompareRefused as refused:
            raise LookError(str(refused))

    def at(self, x, y):
        x, y = min(self.width - 1, max(0, int(x))), min(self.height - 1, max(0, int(y)))
        r, g, b, _ = self.planes
        return r[y][x], g[y][x], b[y][x]


# ---- looking --------------------------------------------------------------------------------------------------------

class View(object):
    def __init__(self, turn, up=0.):
        t, u = math.radians(turn), math.radians(up)
        ct, st, cu, su = math.cos(t), math.sin(t), math.cos(u), math.sin(u)
        self.turn, self.elevation = turn, up
        self.right, self.up, self.towards = (ct, 0., -st), (-st * su, cu, -ct * su), (st * cu, su, ct * cu)

    def flat(self, p):
        """(to the right, upward, towards the viewer) in metres."""
        return tuple(a[0] * p[0] + a[1] * p[1] + a[2] * p[2] for a in (self.right, self.up, self.towards))

    def place(self, x, y, near):
        return tuple(x * self.right[k] + y * self.up[k] + near * self.towards[k] for k in range(3))


class Drawing(object):
    """face[row * width + column]: the triangle seen there, or -1; near: how close to the viewer, in metres.

    left, top: the view coordinates (metres) of the upper left corner; step: metres per pixel."""

    def __init__(self, model, view, left, top, step, width, height):
        self.model, self.view, self.left, self.top, self.step, self.width, self.height = model, view, left, top, step, width, height
        self.flat = [view.flat(p) for p in model.points]
        self.face, self.near = _fill(self.flat, model.triangles, left, top, step, width, height)

    def pixel(self, x, y):
        return (x - self.left) / self.step, (self.top - y) / self.step

    def metres(self, column, row):
        return self.left + column * self.step, self.top - row * self.step

    def weights(self, t, x, y):
        """Shares of the corners of triangle t at the view coordinates x, y."""
        (ax, ay, _), (bx, by, _), (cx, cy, _) = (self.flat[v] for v in self.model.triangles[t])
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if not area:
            return 1., 0., 0.
        v = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / area
        w = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / area
        return 1. - v - w, v, w

    def depth_at(self, x, y):
        """(near, triangle) at exact view coordinates, or None beside the model."""
        column, row = self.pixel(x, y)
        if not (0 <= column < self.width and 0 <= row < self.height):
            return None
        t = self.face[int(row) * self.width + int(column)]
        if t < 0:
            return None
        weights = [min(1.5, max(-.5, w)) for w in self.weights(t, x, y)]
        return sum(w * self.flat[v][2] for w, v in zip(weights, self.model.triangles[t])), t


def bounds(model, view):
    """(left, bottom, right, top) in metres as this view shows the model."""
    used = set(v for t in model.triangles for v in t)
    flat = [view.flat(model.points[v]) for v in used]
    return min(p[0] for p in flat), min(p[1] for p in flat), max(p[0] for p in flat), max(p[1] for p in flat)


def _fill(flat, triangles, left, top, step, width, height):
    face, near = [-1] * (width * height), [-1e30] * (width * height)
    ceil, scale = math.ceil, 1. / step
    points = [((p[0] - left) * scale - .5, (top - p[1]) * scale - .5, p[2]) for p in flat]  # whole numbers are pixel middles
    for t, (a, b, c) in enumerate(triangles):
        a, b, c = points[a], points[b], points[c]
        if a[1] > b[1]:
            a, b = b, a
        if b[1] > c[1]:
            b, c = c, b
            if a[1] > b[1]:
                a, b = b, a
        ax, ay, az = a
        bx, by, bz = b
        cx, cy, cz = c
        first, last = max(0, ceil(ay)), min(height - 1, int(cy // 1))
        if first > last or max(ax, bx, cx) < 0 or min(ax, bx, cx) > width - 1:
            continue
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if not area:
            continue
        slope = ((bz - az) * (cy - ay) - (cz - az) * (by - ay)) / area
        long = (cx - ax) / (cy - ay)
        fall = ((cz - az) * (bx - ax) - (bz - az) * (cx - ax)) / area
        for row in range(first, last + 1):
            one = ax + long * (row - ay)
            if row < by:
                two = ax + (bx - ax) / (by - ay) * (row - ay)
            elif cy > by:
                two = bx + (cx - bx) / (cy - by) * (row - by)
            else:
                two = bx
            if one > two:
                one, two = two, one
            start, end = max(0, ceil(one)), min(width - 1, int(two // 1))
            if start > end:
                continue
            z, at = az + slope * (start - ax) + fall * (row - ay), row * width
            for i in range(at + start, at + end + 1):
                if z > near[i]:
                    near[i] = z
                    face[i] = t
                z += slope
    return face, near


def colours(drawing, light=0.):
    """[(r, g, b) or None] of each pixel; light 0-1 darkens faces that turn away, so that the form is seen."""
    model, out, shade = drawing.model, [None] * len(drawing.face), {}
    towards, width = drawing.view.towards, drawing.width
    for i, t in enumerate(drawing.face):
        if t < 0:
            continue
        a, b, c = model.triangles[t]
        material = model.materials[model.material_of[t]]
        colour = GREY if not model.coloured else (255., 255., 255.)
        if model.coloured and (material or model.vertex_colours):
            image, tint = (material['image'], material['colour']) if material else (None, (1., 1., 1.))
            if image or a in model.vertex_colours:
                x, y = drawing.metres(i % width + .5, i // width + .5)
                w = drawing.weights(t, x, y)
                if image:
                    u = sum(k * model.uv[p][0] for k, p in zip(w, (a, b, c)))
                    v = sum(k * model.uv[p][1] for k, p in zip(w, (a, b, c)))
                    colour = image.at((u % 1.) * image.width, (v % 1.) * image.height)
                if a in model.vertex_colours:
                    tint = [q * sum(k * model.vertex_colours[p][n] for k, p in zip(w, (a, b, c))) for n, q in enumerate(tint)]
            colour = tuple(q * p for q, p in zip(colour, tint))
        if light:
            if t not in shade:
                n = model.normal(t)
                shade[t] = 1. - light + light * abs(sum(p * q for p, q in zip(n, towards)))
            colour = tuple(shade[t] * q for q in colour)
        out[i] = tuple(min(255, max(0, int(q + .5))) for q in colour)
    return out
