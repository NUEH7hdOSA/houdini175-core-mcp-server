"""Worker side of the optional COP2 textures block (Python 2.7, runs inside hython 17.5)."""
import hashlib
import os

import cop_vex
from cop_catalog import CATALOG, controls
from cop_spec import FOLDER
from scene_build import _apply, _check

NETWORK = '/img/job_textures'
LUT_SIZE = 4096


def _srgb_lut():
    table = []
    for i in range(LUT_SIZE + 1):
        v = float(i) / LUT_SIZE
        v = 12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055
        table.append(int(round(255 * v)))
    return table


def _node_controls(node, resolution):
    extra = [('overridesize', 'scalar', 1), ('size', 'tuple', [resolution, resolution])] \
        if CATALOG[node['type']]['inputs'] == 0 else []
    if node['type'] == 'cop_image':  # a File COP: overridesize is a menu
        extra[0] = ('overridesize', 'menu', 'size')
    return extra + controls(node['type'], node['params'])


def _plane(numpy, node, plane, count):
    # Values are 32-bit floats whatever the depth of the plane; anything else is read the slow way.
    data = node.allPixelsAsString(plane)
    values = numpy.frombuffer(data, numpy.float32) if len(data) == 4 * count else numpy.array(node.allPixels(plane), numpy.float32)
    if values.size != count:
        raise ValueError('Unexpected texture plane size: ' + node.name())
    return numpy.clip(numpy.where(numpy.isnan(values), 0, values).astype(numpy.float64), 0, 1)


def _fast_pixels(node, resolution, color_space, opaque):
    """The same bytes as the loop in _pixels, by the numpy that ships with hython; None without it."""
    try:
        import numpy
    except ImportError:
        return None
    count = resolution * resolution
    out = numpy.full((count, 4), 255, numpy.uint8)
    color = _plane(numpy, node, 'C', 3 * count).reshape(count, 3)
    if color_space == 'linear':
        out[:, :3] = numpy.floor(255 * color + .5)
    else:
        out[:, :3] = numpy.array(_srgb_lut(), numpy.uint8)[(color * LUT_SIZE).astype(numpy.int64)]
    if not opaque and 'A' in node.planes():
        out[:, 3] = numpy.floor(255 * _plane(numpy, node, 'A', count) + .5)
    return bytearray(out.tobytes())


def _pixels(node, resolution, color_space='srgb', opaque=False):
    """8-bit RGBA, COP row order (bottom-up), sRGB-encoded color (or linear when asked) and linear alpha."""
    node.cook(force=True)
    if node.xRes() != resolution or node.yRes() != resolution:
        raise ValueError('Texture node changed resolution: ' + node.name())
    rgba = _fast_pixels(node, resolution, color_space, opaque)
    if rgba is not None:
        return rgba
    color = node.allPixels('C')
    alpha = node.allPixels('A') if 'A' in node.planes() else None
    lut = _srgb_lut()
    rgba = []
    for i in range(resolution * resolution):
        for c in color[i * 3:i * 3 + 3]:
            if color_space == 'linear':
                rgba.append(int(round(255 * min(max(c, 0.), 1.))) if c == c else 0)  # NaN -> 0
            else:
                rgba.append(lut[int(min(max(c, 0.), 1.) * LUT_SIZE)] if c == c else 0)  # NaN -> 0
        a = alpha[i] if alpha is not None else 1.
        if opaque:
            rgba.append(255)
        else:
            rgba.append(int(round(255 * min(max(a, 0.), 1.))) if a == a else 0)
    return rgba


def _connected(textures, node):
    return sorted(l['input'] for l in textures['connections'] if l['dst'] == node['id'])


def build_textures(hou, textures):
    network = hou.node('/img').createNode('img', 'job_textures', run_init_scripts=False)
    made = {}
    for node in textures['nodes']:
        cop = network.createNode(CATALOG[node['type']]['op'], node['id'], run_init_scripts=False)
        if cop.type().name() != CATALOG[node['type']]['op']:
            raise ValueError('Unexpected COP2 type: ' + cop.type().name())
        _apply(cop, _node_controls(node, textures['resolution']))
        if cop_vex.is_vex(node['type']):
            cop_vex.build(cop, node, _connected(textures, node))
        made[node['id']] = cop
    for link in textures['connections']:
        made[link['dst']].setInput(link['input'], made[link['src']])
    return made


def write_textures(hou, textures, out):
    """Cook every output and write artifacts/cop/<id>.png; return digests of the pixels and files."""
    from file_security import check_path
    from cop_spec import output_format
    from material_pack import write_png
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    check_path(os.path.dirname(out), folder)
    report = {}
    for node in textures['nodes']:
        if cop_vex.is_vex(node['type']) or node['type'] == 'cop_image':
            cop = hou.node(NETWORK + '/' + node['id'])
            cop.cook(force=True)
            cop_vex.require_cooked(cop, node['id'])
    for output in textures['outputs']:
        color_space, opaque = output_format(textures, output)
        rgba = _pixels(hou.node(NETWORK + '/' + output), textures['resolution'], color_space, opaque)
        path = os.path.join(folder, output + '.png')
        write_png(path, rgba, textures['resolution'], color_space != 'linear')
        with open(path, 'rb') as stream:
            data = stream.read()
        report[output] = {'file': FOLDER + '/' + output + '.png', 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                          'pixels_sha256': hashlib.sha256(bytearray(rgba)).hexdigest(),
                          'resolution': textures['resolution'], 'mean': sum(rgba) / (255. * len(rgba))}
    return report


def verify_textures(hou, textures, written):
    """After reopening the saved HIP: same nodes, controls and wiring, and recooked outputs give the same pixels."""
    network = hou.node(NETWORK)
    if network is None or set(c.name() for c in network.children()) != set(n['id'] for n in textures['nodes']):
        raise ValueError('Saved texture network changed')
    for node in textures['nodes']:
        cop = network.node(node['id'])
        if cop.type().name() != CATALOG[node['type']]['op']:
            raise ValueError('Saved texture node type changed: ' + node['id'])
        _check(cop, _node_controls(node, textures['resolution']), node['id'])
        if cop_vex.is_vex(node['type']):
            cop_vex.check(cop, node, _connected(textures, node))
        wired = dict((i, n.name()) for i, n in enumerate(cop.inputs()) if n is not None)
        expected = dict((l['input'], l['src']) for l in textures['connections'] if l['dst'] == node['id'])
        if wired != expected:
            raise ValueError('Saved texture wiring changed: ' + node['id'])
    for output in textures['outputs']:
        from cop_spec import output_format
        color_space, opaque = output_format(textures, output)
        rgba = _pixels(network.node(output), textures['resolution'], color_space, opaque)
        if hashlib.sha256(bytearray(rgba)).hexdigest() != written[output]['pixels_sha256']:
            raise ValueError('Reopened texture differs: ' + output)
    return written
