"""Worker side of turnaround_body and the paint block, and the parent's check of what they report.

numpy and the solvers are imported inside the worker functions only.  Python 2.7 and 3; hou is passed in.
"""
import hashlib
import json
import os
import re

from turnaround_spec import FILE, FOLDER, KIND, SIDES, SPARE, mesh_file, nodes_of, views_of

MAX_PIXELS = 40000000
KEYS = ('id', 'type', 'quads', 'points', 'closed', 'handles', 'regular_points', 'corner_angles', 'edge_lengths', 'size', 'views',
        'side_faces', 'side_sure', 'front_back_overlap', 'normal_miss', 'dropped_parts', 'seconds', 'warnings')
PAINT_KEYS = ('mesh', 'resolution', 'remove_lighting', 'covered', 'unseen', 'outline_match', 'side_faces', 'file', 'bytes', 'sha256',
              'mean_rgb', 'seconds', 'warnings')
VIEW_KEYS = ('box', 'flips', 'rim_match', 'normal_share')


def _need(ok, where, message):
    if not ok:
        raise ValueError('%s: %s' % (where, message))


# ---- pictures -----------------------------------------------------------------------------------------------------

def read_picture(hou, path):
    """(rgb 0-1 as stored in the file, alpha or None), row 0 at the top."""
    import numpy
    from cop_build import _plane
    net = hou.node('/img').createNode('img', 'turnaround_reader', run_init_scripts=False)
    try:
        node = net.createNode('file', 'picture', run_init_scripts=False)
        node.parm('filename1').set(path.replace('\\', '/'))
        node.parm('linearize').set(0)
        node.cook(force=True)
        name = os.path.basename(path)
        _need(not node.errors(), name, 'the picture could not be read')
        wide, tall = node.xRes(), node.yRes()
        _need(0 < wide * tall <= MAX_PIXELS, name, 'the picture has %d x %d pixels; at most %d megapixels are read' % (wide, tall, MAX_PIXELS // 1000000))
        count = wide * tall
        rgb = _plane(numpy, node, 'C', 3 * count).reshape(tall, wide, 3)[::-1]
        alpha = _plane(numpy, node, 'A', count).reshape(tall, wide)[::-1] if 'A' in node.planes() else None
        return rgb, alpha
    finally:
        net.destroy()


def cut_views(p, read):
    """{view: (rgb, mask)}; read(file name) gives rgb, alpha."""
    from turnaround_solve import cut_out, panels
    views = views_of(p)
    if not p['sheet']:
        out = {}
        for view in views:
            rgb, alpha = read(p[view])
            out[view] = (rgb, cut_out(rgb, alpha, p['background_tolerance']))
        return out
    rgb, alpha = read(p['sheet'])
    mask = cut_out(rgb, alpha, p['background_tolerance'])
    out = {}
    for view, (top, bottom, left, right) in zip(views, panels(mask, len(views))):
        out[view] = (rgb[top:bottom, left:right], mask[top:bottom, left:right])
    return out


# ---- body ---------------------------------------------------------------------------------------------------------

def warnings(info, target):
    miss = info['normal_miss']
    return [word for word, found in (
        ('no_back_view', 'back' not in info['views']),
        ('not_a_normal_picture', any(v['normal_share'] < .7 for v in info['views'].values())),
        ('normals_do_not_fit_the_outline', any(v['rim_match'] < .25 for v in info['views'].values())),
        ('front_and_back_differ', info['front_back_overlap'] < .85),
        ('side_direction_unsure', info['side_sure'] < .15),
        ('views_do_not_fit_together', max(miss.values()) > 30),
        ('parts_dropped', info['dropped_parts'] > 0), ('has_handles', info['handles'] > 0),
        ('quad_count_off', abs(info['quads'] - target) > .15 * target)) if found]


def normal_miss(points, quads, views, zero, scale):
    """Mean angle between the normals of the mesh and of each picture, where that view sees the mesh."""
    import numpy as np
    from quad_mesh import point_normals
    n, out = point_normals(points, quads), {}
    for name, view, axis, right, axis_view, sign in views:
        size = view.inside.shape
        x = right * points[:, axis] / scale + zero[name]
        col = np.clip(np.round(x + size[1] / 2. - .5).astype(int), 0, size[1] - 1)
        row = np.clip(np.round(size[0] - 4 - points[:, 1] / scale + 2 - .5).astype(int), 0, size[0] - 1)
        depth, cell = np.full(size, -np.inf), (row // 4, col // 4)
        np.maximum.at(depth, cell, sign * points[:, axis_view])
        seen = (sign * points[:, axis_view] > depth[cell] - 6 * scale) & (sign * n[:, axis_view] > .3) & view.inside[row, col]
        if seen.any():
            shown = np.stack([right * n[:, axis], n[:, 1], sign * n[:, axis_view]], 1)[seen]
            cosine = (shown * view.n[row, col][seen]).sum(axis=1)
            out[name] = round(float(np.degrees(np.arccos(np.clip(cosine, -1, 1))).mean()), 2)
    return out


def body_from_views(cut, p):
    """Points in metres (feet at y 0, middle at x 0, facing +z), outward quads and facts.  cut: {view: (rgb, mask)}."""
    import numpy as np
    import quad_mesh
    import turnaround_solve as solve
    flips = {'auto': None, 'opengl': (1, 1, 1), 'directx': (1, -1, 1)}[p['normal_format']]
    views = dict((name, solve.View(name, rgb, mask, flips=flips)) for name, (rgb, mask) in cut.items())
    said = dict((name, {'box': list(v.box), 'flips': list(v.flips), 'rim_match': round(v.rim_match, 3),
                        'normal_share': round(v.unit_share, 3)}) for name, v in views.items())
    flank = [name for name in SIDES if name in views][0]       # of two side views one sets the depth
    front, side = views['front'], views[flank]
    if p['symmetry']:
        front = solve.symmetric(front)
    if 'back' in views:
        back = views['back'].mirrored().widened(front.cover.shape[1] // 2)
        back = solve.symmetric(back) if p['symmetry'] else back
        back = solve.register(front, back)
        match = solve.overlap(front.inside, back.inside)
        both = back.inside & front.inside
        back.n = solve.fill_from_inside(back.n, both, front.inside)
        back.inside = front.inside
        lonely = front.inside & (np.abs(back.n).sum(axis=2) < 1e-6)
        back.n[lonely] = front.n[lonely]
    else:                              # a smooth back: the front without its relief
        back, match = solve.shifted(front, 0), 1.
        smooth = front.n.copy()
        for _ in range(12):
            for axis in (0, 1):
                smooth = (np.roll(smooth, 1, axis) + 2 * smooth + np.roll(smooth, -1, axis)) / 4.
        rim = front.inside & ~solve.shrink(front.inside, 3)
        back.n = np.where(rim[:, :, None], front.n, solve.unit(smooth + 1e-9)) * front.inside[:, :, None]
    right, sure = solve.faces_right(front, back, side)
    if p['side_faces'] != 'auto':
        right, sure = p['side_faces'] == 'right', 1.
    turned = side if right else side.mirrored()
    ahead, behind = solve.solve_depth(front, back, turned)
    if p['symmetry']:
        ahead, behind = (ahead + ahead[:, ::-1]) / 2, (behind + behind[:, ::-1]) / 2
    middle, square, known = solve.sheets(front, ahead, behind)
    area = 2.6 * front.inside.sum()
    cell = float(np.clip(np.sqrt(area / (p['target_quads'] / 4.)) / 3.2, 1., 2.5))
    field, corner = solve.field_of(middle, square, known, cell)
    points, quads, facts = quad_mesh.remesh(field, p['target_quads'], p['adaptivity'])
    shape = quad_mesh.quality(points, quads)
    pixels = points * cell
    width = front.cover.shape[1]
    out = np.stack([pixels[:, 0] + .5 - width / 2., pixels[:, 1], pixels[:, 2] + corner[2]], 1)
    low, high = out.min(axis=0), out.max(axis=0)
    scale = p['height'] / float(high[1] - low[1])
    shift = np.array([0., -low[1], -(low[2] + high[2]) / 2])
    if not p['symmetry']:
        shift[0] = -(low[0] + high[0]) / 2
    out = (out + shift) * scale
    looks = [('front', front, 0, 1, 2, 1)] + ([('back', views['back'], 0, -1, 2, -1)] if 'back' in views else []) + \
        [(flank, side, 2, 1 if right else -1, 0, -1 if right else 1)]
    zero = {'front': -shift[0], 'back': shift[0], flank: -shift[2] if right else shift[2]}
    info = {'quads': len(quads), 'points': len(out), 'closed': shape['closed'], 'handles': shape['handles'],
            'regular_points': round(shape['regular_points'], 3),
            'corner_angles': [round(shape['corner_angle_p5'], 1), round(shape['corner_angle_p95'], 1)],
            'edge_lengths': [round(shape[k] * cell * scale, 6) for k in ('edge_min', 'edge_max')],
            'size': [round(float(v), 6) for v in out.max(axis=0) - out.min(axis=0)], 'views': said,
            'side_faces': 'right' if right else 'left', 'side_sure': round(float(min(sure, 1)), 3), 'front_back_overlap': round(float(match), 3),
            'normal_miss': normal_miss(out, quads, looks, zero, scale), 'dropped_parts': int(facts['parts_dropped'])}
    info['warnings'] = warnings(info, p['target_quads'])
    return out, quads, info


def obj_text(points, quads):
    """Counter-clockwise seen from outside, as OBJ files are; the File SOP turns the faces into Houdini's order."""
    lines = ['v %.7f %.7f %.7f' % tuple(p) for p in points.tolist()]
    lines += ['f %d %d %d %d' % tuple(i + 1 for i in q) for q in quads.tolist()]
    return ('\n'.join(lines) + '\n').encode('ascii')


def build_turnarounds(hou, graph, folder):
    """Make artifacts/imports/turnaround_<id>.obj of every node; returns the copy records.  The report waits in graph."""
    import time
    records, said = [], []
    for item in nodes_of(graph):
        where, p, began = 'turnaround_body ' + item['id'], item['params'], time.time()
        try:
            cut = cut_views(p, lambda name: read_picture(hou, os.path.join(folder, name)))
            points, quads, info = body_from_views(cut, p)
        except ValueError as error:
            raise ValueError('%s: %s' % (where, error))
        _need(info['closed'] and len(points) <= p['target_quads'] * SPARE, where, 'the mesh came out with %d points (closed: %s); lower '
              'target_quads or adaptivity' % (len(points), info['closed']))
        data = obj_text(points, quads)
        with open(os.path.join(folder, mesh_file(item['id'])), 'wb') as stream:
            stream.write(data)
        records.append({'file': mesh_file(item['id']), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()})
        said.append(dict(info, id=item['id'], type=KIND, seconds=round(time.time() - began, 3)))
    graph['turnaround_reports'] = said
    return records


# ---- paint --------------------------------------------------------------------------------------------------------

def paint_warnings(info):
    match = info['outline_match'].values()
    return [word for word, found in (
        ('picture_does_not_fit_the_mesh', min(match) < .75), ('no_side_view', not set(SIDES) & set(info['outline_match'])),
        ('no_back_view', 'back' not in info['outline_match']), ('much_is_not_shown', info['unseen'] > .15),
        ('little_of_the_image_is_used', info['covered'] < .25)) if found]


def build_paint(hou, graph, out):
    """Write artifacts/paint/color.png and return the report."""
    import time
    import numpy as np
    from file_security import check_path
    from material_pack import write_png
    from paint_solve import paint
    began, p = time.time(), graph['paint']
    geo = hou.node('/obj/job_geometry/' + p['mesh']).geometry()
    by_vertex, by_point = geo.findVertexAttrib('uv'), geo.findPointAttrib('uv')
    _need(by_vertex is not None or by_point is not None, 'paint', 'mesh %s has no uv: put uv_auto before it' % p['mesh'])
    faces, corners = [], []
    for prim in geo.prims():
        _need(prim.type() == hou.primType.Polygon and prim.isClosed(), 'paint', '%s must hold closed polygons only' % p['mesh'])
        vertices = prim.vertices()
        faces.append([v.point().number() for v in vertices])
        corners += [(v.attribValue(by_vertex) if by_vertex is not None else v.point().attribValue(by_point))[:2] for v in vertices]
    points = np.array(geo.pointFloatAttribValues('P')).reshape(-1, 3)
    uv = np.array(corners, float)
    _need(uv.min() > -1e-3 and uv.max() < 1.001, 'paint', 'the uv of %s leaves the 0-1 square' % p['mesh'])
    folder = os.path.join(out, 'imports')
    try:
        pictures = cut_views(p, lambda name: read_picture(hou, os.path.join(folder, name)))
        image, facts = paint(points, faces, uv, pictures, p['resolution'], p['remove_lighting'], p['padding'], p['side_faces'])
    except ValueError as error:
        raise ValueError('paint: %s' % error)
    rgba = np.full((p['resolution'], p['resolution'], 4), 255, np.uint8)
    rgba[:, :, :3] = np.floor(image * 255 + .5)
    target = os.path.join(out, FOLDER)
    os.mkdir(target)
    check_path(os.path.dirname(out), target)
    path = os.path.join(out, *FILE.split('/'))
    write_png(path, bytearray(rgba.tobytes()), p['resolution'], True)
    with open(path, 'rb') as stream:
        data = stream.read()
    info = {'mesh': p['mesh'], 'resolution': p['resolution'], 'remove_lighting': p['remove_lighting'], 'covered': round(facts['covered'], 4),
            'unseen': round(facts['unseen'], 4), 'outline_match': dict((k, round(v, 3)) for k, v in facts['outline_match'].items()),
            'side_faces': facts['side_faces'], 'file': FILE, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'mean_rgb': [round(float(v), 4) for v in image.reshape(-1, 3).mean(axis=0)], 'seconds': round(time.time() - began, 3)}
    info['warnings'] = paint_warnings(info)
    return info


# ---- parent -------------------------------------------------------------------------------------------------------

def worker_turnaround_error(stderr):
    """The worker's own refusal (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: ((?:turnaround_body [a-z][a-z0-9_]{0,23}|paint): .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def verified_turnarounds(request, report):
    from schema import validate_sop_request
    raw, claimed = json.loads(request), report.get('turnarounds')
    wanted = []
    if any(isinstance(n, dict) and n.get('type') == KIND for n in raw.get('nodes', [])):
        wanted = nodes_of(validate_sop_request(raw)[0])
    if not wanted:
        if claimed is not None:
            raise ValueError('Turnaround summary without such a node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing turnaround summary')
    for node, info in zip(wanted, claimed):
        p = node['params']
        if (not isinstance(info, dict) or set(info) != set(KEYS) or info['id'] != node['id'] or info['type'] != KIND or info['closed'] is not True
                or type(info['points']) is not int or not 0 < info['points'] <= p['target_quads'] * SPARE
                or info['points'] - info['quads'] != 2 - 2 * info['handles'] or set(info['views']) != set(views_of(p))
                or any(set(v) != set(VIEW_KEYS) for v in info['views'].values()) or info['warnings'] != warnings(info, p['target_quads'])):
            raise ValueError('Turnaround summary differs from the request: ' + node['id'])
    return claimed


def verified_paint(job, request, report):
    """Read artifacts/paint/color.png again outside Houdini and tie it to the report and the request."""
    import stat
    from file_security import check_path
    from native_readback import MAX_BYTES
    from render_png import read_png
    from schema import validate_sop_request
    folder, claimed = os.path.join(job, 'artifacts', FOLDER), report.get('paint')
    if 'paint' not in json.loads(request):
        if os.path.exists(folder) or claimed is not None:
            raise ValueError('Unrequested paint output')
        return None
    p = validate_sop_request(json.loads(request))[0]['paint']
    if (not isinstance(claimed, dict) or set(claimed) != set(PAINT_KEYS) or os.listdir(folder) != ['color.png']
            or any(claimed[k] != p[k] for k in ('mesh', 'resolution', 'remove_lighting')) or claimed['file'] != FILE
            or set(claimed['outline_match']) != set(views_of(p)) or claimed['warnings'] != paint_warnings(claimed)):
        raise ValueError('Paint evidence is missing or inconsistent')
    path = os.path.join(folder, 'color.png')
    check_path(job, path)
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not 0 < info.st_size <= MAX_BYTES:
        raise ValueError('Invalid paint file')
    with open(path, 'rb') as stream:
        data = stream.read()
    png = read_png(data, statistics=True)
    if (claimed['bytes'] != len(data) or claimed['sha256'] != hashlib.sha256(data).hexdigest() or not png['has_srgb_chunk']
            or [png['width'], png['height']] != [p['resolution']] * 2 or png['channels'] != 4 or png['min_alpha'] != 255):
        raise ValueError('Paint evidence differs from color.png')
    return dict(claimed, verified_outside_houdini=True)
