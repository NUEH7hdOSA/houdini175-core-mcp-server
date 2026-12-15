"""Read back an ASCII FBX written by Houdini 17.5's ROP FBX: objects, connections, meshes, skins and blend shapes.

Only what assembly_job checks is read: Model, Geometry and Deformer objects (top-level blocks of Objects), the "OO"
connections, and the numeric arrays inside them (Vertices, Indexes, Weights, TransformLink). Python 2.7 and 3.
"""
import re

OBJECT = re.compile(r'^\t(Model|Geometry|Deformer): (-?\d+), "([^"]*)", "([^"]*)" \{', re.M)
CONNECTION = re.compile(r'^\tC: "OO",(-?\d+),(-?\d+)', re.M)
BONE_TYPES = ('LimbNode', 'Root')


def _label(name):
    """"Model::b0" -> "b0"."""
    return name.split('::', 1)[1] if '::' in name else name


def array(body, key):
    """The numbers of `key: *N { a: ... }` in an object body ([] when absent); a binary FBX node (fbx_binary) too."""
    if isinstance(body, dict):
        from fbx_binary import array as binary_array
        return binary_array(body, key)
    match = re.search(r'\n\t+%s: \*(\d+) \{\s*a: ([^}]*)\}' % re.escape(key), body)
    if not match:
        return []
    text = match.group(2).replace('\n', '').replace('\t', '').replace(' ', '')
    values = [float(v) for v in text.split(',') if v]
    if len(values) != int(match.group(1)):
        raise ValueError('FBX array %s holds %d values, declares %s' % (key, len(values), match.group(1)))
    return values


def parse(text):
    """{'objects': {id: (kind, name, type, body)}, 'children': {parent id: [child ids]}}."""
    objects = {}
    for match in OBJECT.finditer(text):
        end = text.find('\n\t}', match.end())
        if end < 0:
            raise ValueError('FBX object %s is not closed' % match.group(3))
        objects[match.group(2)] = (match.group(1), _label(match.group(3)), match.group(4), text[match.end():end])
    children = {}
    for child, parent in CONNECTION.findall(text):
        children.setdefault(parent, []).append(child)
    return {'objects': objects, 'children': children}


def _kids(fbx, parent, kind, kind_type):
    return [c for c in fbx['children'].get(parent, ()) if c in fbx['objects']
            and fbx['objects'][c][0] == kind and fbx['objects'][c][2] == kind_type]


def bones(fbx):
    """{bone name: model id} of the joint models (and any end effectors the file holds)."""
    return dict((o[1], i) for i, o in fbx['objects'].items() if o[0] == 'Model' and o[2] in BONE_TYPES)


def meshes(fbx):
    """{mesh model name: {'vertices', 'clusters': [{'bone', 'indexes', 'weights', 'link'}],
    'channels': [{'name', 'shape', 'indexes', 'deltas'}]}}; ValueError for a mesh name used twice."""
    names = dict((i, o[1]) for i, o in fbx['objects'].items() if o[0] == 'Model')
    out = {}
    for model, (kind, name, kind_type, _) in fbx['objects'].items():
        if kind != 'Model' or kind_type != 'Mesh':
            continue
        if name in out:
            raise ValueError('the FBX has two meshes named %s' % name)
        geometry = _kids(fbx, model, 'Geometry', 'Mesh')
        if len(geometry) != 1:
            raise ValueError('FBX mesh %s has %d geometries' % (name, len(geometry)))
        body = fbx['objects'][geometry[0]][3]
        mesh = {'vertices': array(body, 'Vertices'), 'clusters': [], 'channels': []}
        for skin in _kids(fbx, geometry[0], 'Deformer', 'Skin'):
            for cluster in _kids(fbx, skin, 'Deformer', 'Cluster'):
                linked = [names[c] for c in fbx['children'].get(cluster, ()) if c in names]
                if len(linked) != 1:
                    raise ValueError('an FBX cluster of mesh %s links %d bones' % (name, len(linked)))
                cbody = fbx['objects'][cluster][3]
                mesh['clusters'].append({'bone': linked[0], 'indexes': [int(v) for v in array(cbody, 'Indexes')],
                                         'weights': array(cbody, 'Weights'), 'link': array(cbody, 'TransformLink')})
        for blend in _kids(fbx, geometry[0], 'Deformer', 'BlendShape'):
            for channel in _kids(fbx, blend, 'Deformer', 'BlendShapeChannel'):
                shapes = _kids(fbx, channel, 'Geometry', 'Shape')
                if len(shapes) != 1:
                    raise ValueError('FBX blend shape channel %s has %d shapes' % (fbx['objects'][channel][1], len(shapes)))
                sbody = fbx['objects'][shapes[0]][3]
                mesh['channels'].append({'name': fbx['objects'][channel][1], 'shape': fbx['objects'][shapes[0]][1],
                                         'indexes': [int(v) for v in array(sbody, 'Indexes')],
                                         'deltas': array(sbody, 'Vertices')})
        out[name] = mesh
    return out
