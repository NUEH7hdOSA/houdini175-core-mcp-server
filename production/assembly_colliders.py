"""assembly_job export.colliders: collision shapes on bones, for engines' spring bones (Python 2.7 and 3, no Houdini).

export.colliders: [{"bone": <bone id>, "shape": "sphere", "radius", "center": [x, y, z]}
                   or {"bone", "shape": "capsule", "radius", "start": [x, y, z], "end": [x, y, z]}]
Points are world positions in metres at the rest pose. The GLB carries each shape in the extras of its joint node,
converted to that joint's local frame ({"colliders": [{"shape", "radius", "offset", "tail"}]}); colliders.json next to
the files lists every shape with its bone, world points and GLB-local points, for the FBX and any other use. After
writing, the GLB is read back and the local points, put through the read joint matrices, must give the world points.
"""
import json

from glb_io import inverse, multiply

TEXT = (str, type(u''))
MAX_COLLIDERS = 64
SHAPES = {'sphere': ('center',), 'capsule': ('start', 'end')}
FILE = 'colliders.json'
TOLERANCE = 1e-5


def validate_colliders(value):
    from input_errors import InputError
    from assembly_spec import NAME
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_COLLIDERS:
        raise InputError('export.colliders', 'needs 1 to %d colliders' % MAX_COLLIDERS, limit=MAX_COLLIDERS)
    out = []
    for i, item in enumerate(value):
        here = 'export.colliders[%d]' % i
        shape = item.get('shape') if isinstance(item, dict) else None
        if shape not in SHAPES or set(item) != set(('bone', 'shape', 'radius') + SHAPES[shape]):
            raise InputError(here, 'takes bone, shape "sphere" with radius and center, or shape "capsule" with radius, '
                                   'start and end')
        if not isinstance(item['bone'], TEXT) or not NAME.match(item['bone']):
            raise InputError(here + '.bone', 'needs a bone id of the rig (an added bone too)')
        radius = item['radius']
        if type(radius) not in (int, float) or not .001 <= radius <= 10:
            raise InputError(here + '.radius', 'needs metres from 0.001 to 10')
        entry = {'bone': str(item['bone']), 'shape': shape, 'radius': float(radius)}
        for key in SHAPES[shape]:
            point = item[key]
            if not isinstance(point, list) or len(point) != 3 or any(type(v) not in (int, float) or abs(v) > 1000 for v in point):
                raise InputError(here + '.' + key, 'needs [x, y, z] in metres, each within 1000')
            entry[key] = [float(v) for v in point]
        if shape == 'capsule' and sum((a - b) ** 2 for a, b in zip(entry['start'], entry['end'])) < 1e-12:
            raise InputError(here, 'a capsule needs different start and end points (use a sphere)')
        out.append(entry)
    return out


def _apply(m, p):
    return [m[a] * p[0] + m[4 + a] * p[1] + m[8 + a] * p[2] + m[12 + a] for a in range(3)]


def local_shapes(colliders, worlds):
    """{joint name: [GLB extras shape]} from the colliders and {joint name: world matrix}; ValueError for an unknown bone."""
    from assembly_spec import node_name
    out = {}
    for c in colliders:
        name = node_name(c['bone'])
        if name not in worlds:
            raise ValueError('export.colliders: bone %s is not a joint of the export' % c['bone'])
        back = inverse(worlds[name])
        points = [_apply(back, c[k]) for k in SHAPES[c['shape']]]
        shape = {'shape': c['shape'], 'radius': c['radius'], 'offset': points[0]}
        if c['shape'] == 'capsule':
            shape['tail'] = points[1]
        out.setdefault(name, []).append(shape)
    return out


def check_readback(colliders, document, joints):
    """Largest distance between the requested world points and the GLB extras put through the read joint matrices."""
    from assembly_spec import node_name
    nodes = dict((n.get('name'), n) for n in document.get('nodes', []))
    worst, used = 0., {}
    for c in colliders:
        name = node_name(c['bone'])
        shapes = ((nodes.get(name) or {}).get('extras') or {}).get('colliders') or []
        k = used.get(name, 0)
        used[name] = k + 1
        if k >= len(shapes) or shapes[k].get('shape') != c['shape'] or abs(shapes[k].get('radius', -1) - c['radius']) > 1e-9:
            raise ValueError('GLB collider %d of joint %s differs from the request' % (k, name))
        got = [shapes[k]['offset']] + ([shapes[k]['tail']] if c['shape'] == 'capsule' else [])
        for local, key in zip(got, SHAPES[c['shape']]):
            world = _apply(joints[name], local)
            worst = max(worst, max(abs(a - b) for a, b in zip(world, c[key])))
    if any(len(((nodes.get(n) or {}).get('extras') or {}).get('colliders') or []) != k for n, k in used.items()):
        raise ValueError('GLB joints hold more colliders than requested')
    if worst > TOLERANCE:
        raise ValueError('GLB colliders read back %.6g m from the request' % worst)
    return worst


def listing(colliders, shapes):
    """colliders.json content: every shape with its bone, world points and GLB-local points (None without a GLB)."""
    from assembly_spec import node_name
    used, out = {}, []
    for c in colliders:
        name = node_name(c['bone'])
        k = used.get(name, 0)
        used[name] = k + 1
        out.append(dict(c, joint=name, glb_local=(shapes or {}).get(name, [None] * (k + 1))[k]))
    return {'units': 'm', 'space': 'rest pose, world', 'colliders': out}


def write_listing(path, colliders, shapes):
    with open(path, 'w') as handle:
        json.dump(listing(colliders, shapes), handle, indent=2, sort_keys=True)
