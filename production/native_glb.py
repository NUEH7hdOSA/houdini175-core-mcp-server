"""Export a verified, job-local SOP with Houdini Core 17.5's built-in glTF ROP."""
import hashlib
import json
import math
import os


def unit_normal(normal):
    """The direction glTF stores: the ROP writes every NORMAL at length 1, while SOPs such as PolyReduce leave N
    at other lengths (0.7-2.1 seen), so the reference is compared by direction. A zero N stays as it is."""
    if normal is None:
        return None
    length = math.sqrt(sum(c * c for c in normal))
    return [c / length for c in normal] if length > 0 else list(normal)


def export_glb(hou, node, job, geometry, materials=False):
    from file_security import check_path
    from sculpt_vex import MASK
    from shape_keys import shape_attributes, tint_attributes

    path = os.path.join(job, 'artifacts', 'geometry.glb')
    if os.path.lexists(path):
        raise ValueError('GLB destination already exists')
    check_path(job, os.path.dirname(path))
    # The sculpting mask and saved shapes are not part of a static GLB; the saved HIP and BGEO keep them.
    extra = ([MASK] if geometry.findPointAttrib(MASK) is not None else []) + shape_attributes(geometry) + tint_attributes(geometry)
    # Bookkeeping of other nodes (uvlayout writes detail attributes, an imported GLB carries its vertex numbers) would be
    # written as custom attributes, which the readback refuses.
    keep = ('P', 'Pw', 'N', 'uv', 'Cd')
    extra += [a.name() for a in geometry.pointAttribs() if a.name() not in keep and a.name() not in extra]
    corners = [a.name() for a in geometry.vertexAttribs() if a.name() not in keep]
    whole = [a.name() for a in geometry.globalAttribs()]
    if extra or corners or whole:
        plain = node.parent().createNode('attribdelete', 'glb_plain', run_init_scripts=False)
        plain.setInput(0, node)
        plain.parm('ptdel').set(' '.join(extra))
        plain.parm('vtxdel').set(' '.join(corners))
        plain.parm('dtldel').set(' '.join(whole))
        node = plain
    driver = hou.node('/out').createNode('gltf', 'sop_glb', exact_type_name=True)
    if driver.type().nameWithCategory() != 'Driver/gltf':
        raise ValueError('Expected built-in glTF driver')
    driver.parm('usesoppath').set(1)
    driver.parm('soppath').set(node.path())
    driver.parm('file').set(path)
    driver.parm('exportmaterials').set(1 if materials else 0)
    menu = driver.parm('exporttype')
    menu.set(list(menu.menuItems()).index('glb'))
    driver.render()
    if driver.errors() or driver.warnings():
        raise ValueError('GLB driver: ' + ' / '.join(driver.errors() + driver.warnings()))

    def layer(name):
        vertex = geometry.findVertexAttrib(name)
        return (vertex, True) if vertex is not None else (geometry.findPointAttrib(name), False)

    uv_attr, vertex_uv = layer('uv')
    normal_attr, vertex_normal = layer('N')
    color_attr, vertex_color = layer('Cd')
    material_attr = geometry.findPrimAttrib('shop_materialpath') if materials else None
    faces = []
    for face in geometry.prims():
        corners = []
        material = face.attribValue(material_attr).rsplit('/', 1)[-1] if material_attr is not None else None
        for vertex in face.vertices():
            point = vertex.point()
            uv = (vertex if vertex_uv else point).attribValue(uv_attr) if uv_attr is not None else None
            normal = (vertex if vertex_normal else point).attribValue(normal_attr) if normal_attr is not None else None
            color = (vertex if vertex_color else point).attribValue(color_attr) if color_attr is not None else None
            corners.append([list(point.position()), [uv[0], 1.0-uv[1]] if uv is not None else None, unit_normal(normal),
                            list(color) if color is not None else None, material or None])
        faces.append(corners)
    record = {'schema': 1, 'job': os.path.basename(job), 'pid': os.getpid(), 'faces': faces}
    raw = json.dumps(record, separators=(',', ':'), allow_nan=False).encode('ascii')
    if len(raw) > 32*1024*1024:
        raise ValueError('GLB reference exceeds the geometry budget')
    fd = os.open(os.path.join(job, 'glb-source.json'), os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_BINARY, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
    return hashlib.sha256(raw).hexdigest()
