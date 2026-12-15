"""The pose of a written FBX, computed from the file alone (Python 2.7 and 3, no Houdini).

Each Model's local transform comes from its Properties70 (Lcl Translation, Lcl Rotation with RotationOrder,
Lcl Scaling, PreRotation, PostRotation); a world transform is its parent Model's world times its local. Pivots and
offsets are not supported (refused when not zero), nor inheritance other than RSrs when a scale is not 1.

pose(tree, meshes, moved, delta) rotates the bone `moved` by the world change `delta` (the change Houdini made),
keeps the file's locals for every bone below it, and skins each mesh with the file's clusters:
v' = sum w * world'(bone) * inverse(TransformLink) * world(mesh) * v, with the mesh Model's world from its own
properties (writers disagree on what the cluster Transform holds, so it is not used). Matrices are column-major 4x4
tuples (glb_io).
"""
import math
import re

from glb_io import IDENTITY, inverse, multiply

ORDERS = {0: 'XYZ', 1: 'XZY', 2: 'YZX', 3: 'YXZ', 4: 'ZXY', 5: 'ZYX'}
UNSUPPORTED = ('RotationPivot', 'ScalingPivot', 'RotationOffset', 'ScalingOffset', 'GeometricTranslation',
               'GeometricRotation', 'GeometricScaling')
P_LINE = re.compile(r'P:\s*"([^"]*)"\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*,\s*"[^"]*"\s*((?:,[^\n]*)?)')


def properties(body):
    """{name: [values]} of a Model's Properties70, from an ASCII body or a binary node (fbx_binary)."""
    out = {}
    if isinstance(body, dict):
        for item in body['nodes']:
            if item['name'] == 'Properties70':
                for p in item['nodes']:
                    if p['name'] == 'P' and len(p['props']) >= 4:
                        out[p['props'][0]] = list(p['props'][4:])
        return out
    start = body.find('Properties70:')
    if start < 0:
        return out
    end = body.find('}', start)
    for match in P_LINE.finditer(body[start:end]):
        values = []
        for item in match.group(2).split(',')[1:]:
            item = item.strip().strip('"')
            try:
                values.append(float(item))
            except ValueError:
                values.append(item)
        out[match.group(1)] = values
    return out


def _axis(axis, degrees):
    a = math.radians(degrees)
    c, s = math.cos(a), math.sin(a)
    rows = {'X': ((1, 0, 0), (0, c, -s), (0, s, c)), 'Y': ((c, 0, s), (0, 1, 0), (-s, 0, c)),
            'Z': ((c, -s, 0), (s, c, 0), (0, 0, 1))}[axis]
    return _matrix(rows)


def _matrix(rows, translate=(0., 0., 0.)):
    """Column-major 4x4 from 3x3 rows (column-vector form) and a translation."""
    out = [0.] * 16
    for r in range(3):
        for c in range(3):
            out[c * 4 + r] = float(rows[r][c])
        out[12 + r] = float(translate[r])
    out[15] = 1.
    return tuple(out)


def euler(angles, order='XYZ'):
    """Rotation applying the axes in `order` (first letter first), angles in degrees as (x, y, z)."""
    out = IDENTITY
    for axis in order:
        out = multiply(_axis(axis, angles['XYZ'.index(axis)]), out)
    return out


def _vector(props, name, default):
    values = props.get(name)
    if not values:
        return default
    if len(values) < 3:
        raise ValueError('FBX property %s has %d values' % (name, len(values)))
    return tuple(float(v) for v in values[:3])


def local(props):
    """T * PreRotation * R * PostRotation^-1 * S of one Model (column vectors)."""
    for name in UNSUPPORTED:
        if any(abs(v) > 1e-9 for v in _vector(props, name, (0., 0., 0.)) if name != 'GeometricScaling') or \
                (name == 'GeometricScaling' and any(abs(v - 1.) > 1e-9 for v in _vector(props, name, (1., 1., 1.)))):
            raise ValueError('FBX %s is not supported' % name)
    order = ORDERS.get(int((props.get('RotationOrder') or [0])[0]))
    if order is None:
        raise ValueError('FBX RotationOrder %r is unknown' % props.get('RotationOrder'))
    scale = _vector(props, 'Lcl Scaling', (1., 1., 1.))
    inherit = int((props.get('InheritType') or [0])[0])
    if inherit != 1 and any(abs(v - 1.) > 1e-9 for v in scale):
        raise ValueError('FBX InheritType %d with a scale is not supported' % inherit)
    t = _matrix(((1, 0, 0), (0, 1, 0), (0, 0, 1)), _vector(props, 'Lcl Translation', (0., 0., 0.)))
    pre = euler(_vector(props, 'PreRotation', (0., 0., 0.)))
    post = euler(_vector(props, 'PostRotation', (0., 0., 0.)))
    r = euler(_vector(props, 'Lcl Rotation', (0., 0., 0.)), order)
    s = _matrix(((scale[0], 0, 0), (0, scale[1], 0), (0, 0, scale[2])))
    return multiply(t, multiply(pre, multiply(r, multiply(inverse(post), s))))


def hierarchy(tree):
    """({model id: name}, {model id: parent model id or None}, {model id: local}) of every Model."""
    objects = tree['objects']
    models = dict((i, o[1]) for i, o in objects.items() if o[0] == 'Model')
    parent = dict((i, None) for i in models)
    for up, kids in tree['children'].items():
        if up in models:
            for kid in kids:
                if kid in models:
                    parent[kid] = up
    locals_ = dict((i, local(properties(objects[i][3]))) for i in models)
    return models, parent, locals_


def worlds(parent, locals_, override=None):
    """World of every model; override {id: world} replaces a model's world (its children follow)."""
    out = {}

    def world(i):
        if i not in out:
            if override and i in override:
                out[i] = override[i]
            else:
                up = parent[i]
                out[i] = locals_[i] if up is None else multiply(world(up), locals_[i])
        return out[i]
    for i in parent:
        world(i)
    return out


def apply(m, x, y, z):
    return [m[a] * x + m[4 + a] * y + m[8 + a] * z + m[12 + a] for a in range(3)]


def pose(tree, meshes, moved, delta):
    """Rest check and posed vertices. Returns {'bind_rest_max_error', 'meshes': {name: (rest, posed, still)}} where
    still flags vertices with no weight on the moved bone or any bone below it."""
    models, parent, locals_ = hierarchy(tree)
    by_name = dict((n, i) for i, n in models.items())
    if moved not in by_name:
        raise ValueError('FBX has no bone %s' % moved)
    rest = worlds(parent, locals_)
    k = by_name[moved]
    posed = worlds(parent, locals_, {k: multiply(delta, rest[k])})
    below = set([k])
    for _ in parent:
        below |= set(i for i, up in parent.items() if up in below)
    gap, out = 0., {}
    for name, mesh in meshes.items():
        if name not in by_name:
            raise ValueError('FBX has no mesh model %s' % name)
        bind = rest[by_name[name]]
        P = mesh['vertices']
        count = len(P) // 3
        result = [[0., 0., 0.] for _ in range(count)]
        moving = [False] * count
        for cluster in mesh['clusters']:
            bone = by_name[cluster['bone']]
            link = tuple(cluster['link']) if len(cluster['link']) == 16 else IDENTITY
            gap = max(gap, max(abs(a - b) for a, b in zip(rest[bone], link)))
            skin = multiply(posed[bone], multiply(inverse(link), bind))
            for i, w in zip(cluster['indexes'], cluster['weights']):
                if w:
                    x, y, z = apply(skin, *P[3 * i:3 * i + 3])
                    result[i][0] += w * x
                    result[i][1] += w * y
                    result[i][2] += w * z
                    moving[i] = moving[i] or bone in below
        if mesh['clusters']:
            out[name] = (P, [c for v in result for c in v], [not m for m in moving])
    return {'bind_rest_max_error': gap, 'meshes': out}
