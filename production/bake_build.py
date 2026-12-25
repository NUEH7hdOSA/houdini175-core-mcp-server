"""Worker side of the bake block, and the parent's check of its files.  Python 2.7 and 3; hou is passed in."""
import array
import hashlib
import json
import math
import os

import bake_vex
from bake_spec import FOLDER, details_of, is_color, map_file

ROOT = '/obj/job_bake'
ATTRIBUTES = {'normal': ('bk_normal', 3), 'ao': ('bk_ao', 1), 'height': ('bk_height', 1), 'curvature': ('bk_curve', 1),
              'color': ('bk_color', 3), 'roughness': ('bk_rough', 1), 'metallic': ('bk_metal', 1)}
FLAT_VALUE = {'normal': (128, 128, 255), 'ao': (255,) * 3, 'height': (128,) * 3, 'curvature': (128,) * 3}  # texels off the uv
REPORT_KEYS = ('low', 'high', 'surface', 'details', 'resolution', 'texel_size', 'covered', 'missed', 'uv_overlap', 'low_normals',
               'max_height', 'height_range', 'distances', 'files', 'seconds', 'warnings')
FILE_KEYS = ('file', 'bytes', 'sha256', 'mean_rgb')


def network(bake, base, details, sizes, has_n):
    """[(name, type, controls, links)] in the form of sim_spec.inner_nodes(); links name nodes of this network."""
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)],
                                               [(slot, src, 0) for slot, src in enumerate(links)])
    fetch = lambda name, source: (name, 'object_merge', [('objpath1', 'text', '/obj/job_geometry/' + source), ('xformtype', 'menu', 'none')], [])
    return [fetch('low', bake['low']),
            ('triangles', 'divide', [('group', 'text', ''), ('convex', 'scalar', 1), ('usemaxsides', 'scalar', 1), ('numsides', 'scalar', 3)],
             [(0, 'low', 0)]),
            wrangle('flat', 'detail', bake_vex.FLAT, ['triangles']),
            fetch('high', base), # without normals of its own: smooth, with hard edges from 60 degrees on
            ('high_n', 'normal', [('type', 'menu', 'typevertex'), ('docompute', 'scalar', int(not has_n)), ('cuspangle', 'scalar', 60.)], [(0, 'high', 0)]),
            ('texels', 'pointgenerate', [('keep', 'scalar', 0), ('ptsperpt', 'scalar', 0), ('npts', 'scalar', bake['resolution'] ** 2)], []),
            wrangle('hit', 'point', bake_vex.hit_code(bake, sizes), ['texels', 'flat', 'high_n']),
            wrangle('maps', 'point', bake_vex.maps_code(bake, details, sizes), ['hit', 'high_n'])]


def sizes_of(bake, low_size, high_size):
    size = max(low_size, high_size)
    return {'reach': bake['max_distance'] or .02 * size, 'touch': 1e-5 * size, 'edge': bake['edge_width'] or .02 * size,
            'ao': bake['ao_distance'] or .2 * size, 'bias': 1e-4 * size, 'noise': bake['wear']['noise_size'] or .1 * size}


def _need(ok, message):
    if not ok:
        raise ValueError('bake: ' + message)


def _polygons(hou, geo, name):
    _need(geo is not None and geo.prims(), '%s holds no faces' % name)
    _need(all(p.type() == hou.primType.Polygon and p.isClosed() for p in geo.prims()), '%s must hold closed polygons only' % name)


def _cooked(hou, node):
    try:
        node.cook(force=True)
    except hou.Error:
        pass
    for each in node.parent().children():
        _need(not each.errors(), '%s failed: %s' % (each.name(), ' | '.join(' '.join(e.split()) for e in each.errors())[:500]))
    return node.geometry()


def _floats(hou, geo, name):
    values = array.array('f')
    data = geo.pointFloatAttribValuesAsString(name)
    (values.frombytes if hasattr(values, 'frombytes') else values.fromstring)(data)
    return values


def _byte(value):
    return int(round(255 * min(max(value, 0.), 1.))) if value == value else 0


def pixels(name, values, inside, flip_green=0, height_range=1., lut=None):
    """8-bit RGBA of one map, row 0 at the bottom (v = 0)."""
    size, out = ATTRIBUTES[name][1], []
    blank = FLAT_VALUE.get(name, (0, 0, 0)) + (255,)
    for i, used in enumerate(inside):
        if not used:
            out.extend(blank)
        elif name == 'normal':
            x, y, z = values[3 * i:3 * i + 3]
            out.extend((_byte(.5 + .5 * x), _byte(.5 - .5 * y if flip_green else .5 + .5 * y), _byte(.5 + .5 * z), 255))
        elif size == 3:
            out.extend([lut[int(min(max(c, 0.), 1.) * (len(lut) - 1))] if c == c else 0 for c in values[3 * i:3 * i + 3]] + [255])
        else:
            v = values[i]
            v = .5 + .5 * v / height_range if name == 'height' else .5 + .5 * v if name == 'curvature' else v
            out.extend([_byte(v)] * 3 + [255])
    return out


def warnings(info):
    return [word for word, found in (
        ('uv_overlap', info['uv_overlap'] > .02), ('texels_missed_the_high_mesh', info['missed'] > .001),
        ('little_of_the_image_is_used', info['covered'] < .25),
        ('low_has_no_normals', not info['low_normals']),
        ('height_clipped', info['max_height'] > info['height_range'] * 1.0001)) if found]


def build_bake(hou, graph, out):
    """Build /obj/job_bake, write artifacts/bake/<map>.png and return the report (before the HIP is saved)."""
    import time
    from cop_build import _srgb_lut
    from file_security import check_path
    from material_pack import write_png
    from sim_build import _set
    began, bake = time.time(), graph['bake']
    base, details = details_of(graph, bake['high'])
    shapes = [hou.node('/obj/job_geometry/' + name).geometry() for name in (bake['low'], base)]
    for name, geo in zip((bake['low'], base), shapes):
        _polygons(hou, geo, name)
    low, high = shapes
    has = lambda geo, name: geo.findVertexAttrib(name) is not None or geo.findPointAttrib(name) is not None
    _need(has(low, 'uv'), 'low %s has no uv: put uv_auto before it' % bake['low'])
    _need(has(high, 'uv') or not any(d['coords'] == 'uv' for d in details), 'a sculpt_detail with coords uv needs a uv on %s' % base)
    _need(high.findPointAttrib(bake_vex.MASK) is not None or all(d['mask'] == 'off' for d in details),
          'a sculpt_detail with a mask needs a painted mask on %s' % base)
    sizes = sizes_of(bake, *[max(g.boundingBox().sizevec()) for g in shapes])
    root = hou.node('/obj').createNode('geo', 'job_bake', run_init_scripts=False)
    root.setDisplayFlag(False)
    sizes['texel'] = 1.
    specs = network(bake, base, details, sizes, has(high, 'N'))
    for name, kind, controls, links in specs:
        node = root.createNode(kind, name, run_init_scripts=False)
        _set(node, controls)
        for slot, source, output in links:
            node.setInput(slot, root.node(source), output)
        if name == 'flat':
            flat = _cooked(hou, node)
            area, space = flat.floatAttribValue('fl_area'), flat.floatAttribValue('fl_space')
            _need(area > 1e-9 and space > 0, 'the uv of %s has no area' % bake['low'])
            box = flat.boundingBox()
            _need(min(tuple(box.minvec())[:2]) > -1e-3 and max(tuple(box.maxvec())[:2]) < 1.001, 'the uv of %s leaves the 0-1 square' % bake['low'])
            sizes['texel'] = math.sqrt(space / area) / bake['resolution']
            sizes['edge'] = max(sizes['edge'], 2.5 * sizes['texel'])  # a narrower edge would come out as a dotted line
            specs = network(bake, base, details, sizes, has(high, 'N'))
    # the texel size is known only now
    for name, kind, controls, links in specs:
        if name in ('hit', 'maps'):
            _set(root.node(name), controls)
    root.node('maps').setDisplayFlag(True)
    root.node('maps').setRenderFlag(True)
    geo = _cooked(hou, root.node('maps'))
    inside, missed = geo.pointIntAttribValues('bk_in'), geo.pointIntAttribValues('bk_miss')
    used = sum(1 for v in inside if v == 2)
    _need(used > 0, 'no texel lies on the uv of %s' % bake['low'])
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    check_path(os.path.dirname(out), folder)
    heights = _floats(hou, geo, 'bk_height')
    top = max(abs(v) for v, k in zip(heights, inside) if k)
    span = bake['height_range'] or max(top, 1e-9)
    lut, files = _srgb_lut(), {}
    for name in bake['maps']:
        rgba = pixels(name, heights if name == 'height' else _floats(hou, geo, ATTRIBUTES[name][0]), inside, bake['flip_green'], span, lut)
        path = os.path.join(folder, name + '.png')
        write_png(path, rgba, bake['resolution'], is_color(name))
        with open(path, 'rb') as stream:
            data = stream.read()
        on = [i for i, v in enumerate(inside) if v == 2]
        files[name] = {'file': map_file(name), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
                       'mean_rgb': [round(sum(rgba[4 * i + c] for i in on) / (255. * len(on)), 4) for c in range(3)]}
    texels = float(len(inside))
    info = {'low': bake['low'], 'high': bake['high'], 'surface': base, 'details': len(details), 'resolution': bake['resolution'],
            'texel_size': round(sizes['texel'], 9), 'covered': round(used / texels, 4),
            'missed': round(sum(1 for m, v in zip(missed, inside) if m and v == 2) / float(used), 4),
            'uv_overlap': round(max(0., area - used / texels) / area, 4), 'low_normals': has(low, 'N'),
            'max_height': round(top, 9), 'height_range': round(span, 9),
            'distances': dict((k, round(sizes[k], 6)) for k in ('reach', 'edge', 'ao', 'noise')), 'files': files,
            'seconds': round(time.time() - began, 3)}
    info['warnings'] = warnings(info)
    graph['bake_network'] = specs
    return info


def verify_bake(hou, graph):
    """After reopening the HIP: exactly the same network with the same values, unlocked.  It is not baked again."""
    from sim_build import _same, _value
    root, specs = hou.node(ROOT), graph['bake_network']
    _need(root is not None and set(c.name() for c in root.children()) == set(s[0] for s in specs), 'saved network changed')
    for name, kind, controls, links in specs:
        node = root.node(name)
        _need(node.type().name() == kind and not node.isBypassed() and not node.isHardLocked(), 'saved node changed: ' + name)
        for key, mode, expected in controls:
            parm = node.parm(key)
            _need(not parm.isLocked() and not parm.keyframes() and _same(_value(parm, mode), expected), 'saved control changed: %s/%s' % (name, key))
        wired = sorted((w.inputIndex(), w.inputNode().name(), w.outputIndex()) for w in node.inputConnections())
        _need(wired == sorted(links), 'saved wiring changed: ' + name)


# ---- parent -------------------------------------------------------------------------------------------------------

def verified_bake(job, request, report):
    """Read every artifacts/bake/<map>.png again outside Houdini and tie it to the report and the request."""
    import stat
    from file_security import check_path
    from native_readback import MAX_BYTES
    from render_png import read_png
    from schema import validate_sop_request
    folder, claimed = os.path.join(job, 'artifacts', FOLDER), report.get('bake')
    if 'bake' not in json.loads(request):
        if os.path.exists(folder) or claimed is not None:
            raise ValueError('Unrequested bake output')
        return None
    graph = validate_sop_request(json.loads(request))[0]
    bake = graph['bake']
    base, details = details_of(graph, bake['high'])
    if (not isinstance(claimed, dict) or set(claimed) != set(REPORT_KEYS) or set(claimed['files']) != set(bake['maps'])
            or [claimed['low'], claimed['high'], claimed['surface'], claimed['details'], claimed['resolution']]
            != [bake['low'], bake['high'], base, len(details), bake['resolution']]
            or set(os.listdir(folder)) != set(m + '.png' for m in bake['maps']) or claimed['warnings'] != warnings(claimed)
            or any(not 0 <= claimed[k] <= 1 for k in ('covered', 'missed', 'uv_overlap'))):
        raise ValueError('Bake evidence is missing or inconsistent')
    files = {}
    for name in bake['maps']:
        path = os.path.join(folder, name + '.png')
        check_path(job, path)
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_BYTES:
            raise ValueError('Invalid bake file')
        with open(path, 'rb') as stream:
            data = stream.read()
        png, entry = read_png(data, statistics=True), claimed['files'][name]
        if (not isinstance(entry, dict) or set(entry) != set(FILE_KEYS) or entry['file'] != map_file(name) or entry['bytes'] != len(data)
                or entry['sha256'] != hashlib.sha256(data).hexdigest() or [png['width'], png['height']] != [bake['resolution']] * 2
                or png['channels'] != 4 or png['has_srgb_chunk'] != is_color(name) or png['min_alpha'] != 255):
            raise ValueError('Bake evidence differs from %s.png' % name)
        files[name] = dict(entry, has_srgb_chunk=png['has_srgb_chunk'], verified_outside_houdini=True)
    return dict(claimed, files=files)
