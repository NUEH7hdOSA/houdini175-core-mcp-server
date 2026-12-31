"""Worker side of turnaround_body and the paint block, and the parent's check of what they report.

numpy and the solvers are imported inside the worker functions only.  Python 2.7 and 3; hou is passed in.
"""
import hashlib
import json
import os
import re

from turnaround_spec import FILE, FOLDER, KIND, SIDES, SPARE, VIEWS, direction, extras, lines_of, mesh_file, nodes_of, sheet_views, slack, views_of

MAX_PIXELS = 40000000
KEYS = ('id', 'type', 'quads', 'points', 'closed', 'handles', 'regular_points', 'corner_angles', 'edge_lengths', 'size', 'views',
        'side_faces', 'side_sure', 'front_back_overlap', 'normal_miss', 'dropped_parts', 'colour_lean', 'straightened', 'seconds', 'warnings')
LINES_MATCH = .35       # coloured and drawn lines that agree less than this may lie wrong
PAINT_KEYS = ('mesh', 'group', 'group_side', 'own_colors', 'foreign_colors', 'lines', 'line_match', 'faces', 'resolution', 'remove_lighting', 'covered', 'unseen', 'outline_match', 'side_faces', 'file', 'bytes', 'sha256',
              'mean_rgb', 'left_out', 'directions', 'uv_overlap', 'without_uv', 'turned_faces', 'seconds', 'warnings')
VIEW_KEYS = ('box', 'flips', 'rim_match', 'normal_share', 'turn', 'up', 'roll', 'overlap', 'used', 'looks_like')


TRUSTED = 10.            # degrees between the normals of a picture and of a finished mesh at which the picture counts half


def _need(ok, where, message):
    if not ok:
        raise ValueError('%s: %s' % (where, message))


def _place():
    """Where the ValueError being handled came from, unless one of our own checks raised it to say what is wrong with the request."""
    import sys
    import traceback
    ours = os.path.dirname(os.path.abspath(__file__))
    steps = [step[:4] for step in traceback.extract_tb(sys.exc_info()[2])]
    mine = [step for step in steps if os.path.dirname(os.path.abspath(step[0])) == ours]
    if not mine or (steps[-1] == mine[-1] and (mine[-1][3] or '').startswith('raise ')):
        return ''
    return ' (fault inside the server, not in the request: %s line %d, %s)' % (os.path.basename(mine[-1][0]), mine[-1][1], mine[-1][2])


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
    out, single = {}, [((view,), p[view]) for view in VIEWS if p[view]] + extras(p)
    if p['sheet']:
        rgb, alpha = read(p['sheet'])
        mask = cut_out(rgb, alpha, p['background_tolerance'])
        views = sheet_views(p)
        for view, (top, bottom, left, right) in zip(views, panels(mask, len(views))):
            out[view] = (rgb[top:bottom, left:right], mask[top:bottom, left:right])
    for names, name in single:
        rgb, alpha = read(name)
        try:
            mask = cut_out(rgb, alpha, p['background_tolerance'])
            for view, (top, bottom, left, right) in zip(names, panels(mask, len(names)) if len(names) > 1 else [(0, None, 0, None)]):
                out[view] = (rgb[top:bottom, left:right], mask[top:bottom, left:right])
        except ValueError as error:
            raise ValueError('%s: %s' % ('_'.join(names), error))
    return out


# ---- body ---------------------------------------------------------------------------------------------------------

def warnings(info, p):
    target, most_miss = p['target_quads'], 40 if p['form'] == 'head' else 30        # the lines on a face count as misses
    miss = dict((k, v) for k, v in info['normal_miss'].items() if k in VIEWS)
    return [word for word, found in (
        ('no_back_view', 'back' not in info['views']),
        ('not_a_normal_picture', any(v['normal_share'] < .7 for v in info['views'].values())),
        ('normals_do_not_fit_the_outline', any(v['rim_match'] < .25 for v in info['views'].values())),
        ('front_and_back_differ', info['front_back_overlap'] < .85),
        ('normals_straightened', info['straightened']),
        ('side_direction_unsure', info['side_sure'] < .15),
        ('views_do_not_fit_together', max(miss.values()) > most_miss),
        ('view_left_out', not all(v['used'] for v in info['views'].values())),
        ('parts_dropped', info['dropped_parts'] > 0), ('has_handles', info['handles'] > 0),
        ('quad_count_off', abs(info['quads'] - target) > .15 * target)) if found]


def view_rows(mask):
    """Rows a view is brought to: its longer side counts, so that a flat top view is not blown up."""
    import numpy as np
    from turnaround_solve import ROWS
    ys, xs = np.nonzero(mask)
    return int(ROWS * min(1., 1.6 * (ys.max() + 1 - ys.min()) / max(xs.max() + 1. - xs.min(), 1.))) if len(ys) else ROWS


def other_side(name):
    """The view from the mirrored place: turn30 -> turn330, frontleft -> frontright."""
    if name.startswith('turn'):
        return re.sub(r'\d+', lambda m: str(360 - int(m.group())), name, count=1)
    return name.replace('left', 'RIGHT').replace('right', 'left').replace('RIGHT', 'right')


def fitted(points, quads, views, facing, p, room=None):
    """The mesh moved (a head stays as it is) to agree with all views, {view: how it lies} and {view: degrees between drawn and real normals}."""
    import quad_mesh
    import view_fit
    said, miss = {}, {}
    # a rough mesh is there to be corrected: it may lie further from the pictures than a body made from them
    alike, near = (.65, 60.) if p.get('start') else (view_fit.POOR_OVERLAP, view_fit.POOR_NORMALS)

    def lay(names, points, most):
        samples = view_fit.cloud(points, quads)
        normals = quad_mesh.point_normals(points, quad_mesh.triangles_of(points, quads))

        def attempt(name, turn, up, free=False):
            view = views[name]
            shot = view_fit.Shot(name, view.inside, turn, up, tilted=name not in VIEWS, slack=3. if name in facing else slack(name))
            shot.free = free
            shot.fit(samples)
            view_fit.settle(shot, view.cover, points, quads)
            shot.overlap = shot.match(samples)
            angle = round(view_fit.miss_of(shot, view.n, view_fit.DepthMap(shot, samples), points, normals), 2)
            return shot, angle, shot.overlap >= alike and angle <= most
        for name in names:
            hints[name] = ''
            where = facing.get(name) or direction(name)
            if where is None:                      # auto: of the likely directions the one whose normals agree best
                tries = [attempt(name, turn, up, True) for turn, up in view_fit.Shot(name, views[name].inside, 0, 0).likely(samples)]
                shot, miss[name], good = min(tries, key=lambda t: t[1] + 200 * max(0, view_fit.POOR_OVERLAP + .05 - t[0].overlap))
                shots[name] = shot, good or p['misfits'] == 'use'
                continue
            turn, up = where
            shot, miss[name], good = attempt(name, turn, up)
            if not good and name not in VIEWS and turn % 180 and attempt(name, 360 - turn, up)[2]:
                hints[name] = other_side(name)       # left and right mixed up
            shots[name] = shot, good or (p['misfits'] == 'use' and name not in VIEWS)

    def drawn():
        out = []
        for name in sorted(shots):
            shot, used = shots[name]
            if used:
                view = views[name]
                # a finished mesh has a form of its own: a picture that shows another one bends it less
                weight = 1. / (1 + (miss[name] / TRUSTED) ** 2) if p.get('start') else 1.
                out.append((shot, view.n, view.cover, weight))
                if p['symmetry']:
                    other, normals = shot.mirrored(view.n)
                    out.append((other, normals, view.cover[:, ::-1], weight))
        return out
    def look_again():
        samples = view_fit.cloud(points, quads)
        normals = quad_mesh.point_normals(points, quad_mesh.triangles_of(points, quads))
        for name, (shot, used) in shots.items():
            if used:
                miss[name] = round(view_fit.miss_of(shot, views[name].n, view_fit.DepthMap(shot, samples), points, normals), 2)

    shots, hints = {}, {}
    base = [name for name in views if name in VIEWS]
    lay(base, points, near)
    if drawn() and p['form'] == 'body':
        points = view_fit.improve(points, quads, drawn(), room=room)
    more = [name for name in views if name not in VIEWS]
    if more:
        look_again()
        # pictures painted by hand agree less well; the first views say how well these do
        lay(more, points, near if p.get('start') else min(near, max(15., 2 * max(miss.values()))))
        if any(shots[name][1] for name in more) and p['form'] == 'body':
            points = view_fit.improve(points, quads, drawn(), room=room)
    look_again()
    for name, (shot, used) in shots.items():
        said[name] = {'turn': round(float(shot.turn) % 360, 1), 'up': round(float(shot.up), 1), 'roll': shot.roll, 'overlap': round(float(shot.overlap), 3),
                      'used': bool(used), 'looks_like': hints[name]}
    return points, said, miss


def body_from_start(mesh, cut, p):
    """As body_from_views, from a finished mesh (points, triangles): quads over it, moved until they agree with the views, at its size and place."""
    import rough_mesh
    import turnaround_solve as solve
    flips = {'auto': None, 'opengl': (1, 1, 1), 'directx': (1, -1, 1)}[p['normal_format']]
    views = dict((name, solve.View(name, rgb, mask, view_rows(mask), flips, False)) for name, (rgb, mask) in cut.items())
    said = dict((name, {'box': list(v.box), 'flips': list(v.flips), 'rim_match': round(v.rim_match, 3), 'normal_share': round(v.unit_share, 3)}) for name, v in views.items())
    points, quads, facts = rough_mesh.started(mesh[0], mesh[1], p['target_quads'], p['adaptivity'],
                                               [direction(name) + (view,) for name, view in sorted(views.items()) if direction(name)])
    out, laid, miss = fitted(points, quads, views, {}, p, facts['room'])
    for name in said:
        said[name].update(laid[name])
    return out, quads, summary(out, quads, said, miss, facts, p, {'side_faces': 'left', 'side_sure': 1., 'front_back_overlap': 1., 'colour_lean': 0., 'straightened': False})


def summary(out, quads, said, miss, facts, p, more):
    import quad_mesh
    shape = quad_mesh.quality(out, quads)
    info = {'quads': len(quads), 'points': len(out), 'closed': shape['closed'], 'handles': shape['handles'],
            'regular_points': round(shape['regular_points'], 3),
            'corner_angles': [round(shape['corner_angle_p5'], 1), round(shape['corner_angle_p95'], 1)],
            'edge_lengths': [round(shape[k], 6) for k in ('edge_min', 'edge_max')],
            'size': [round(float(v), 6) for v in out.max(axis=0) - out.min(axis=0)], 'views': said,
            'normal_miss': miss, 'dropped_parts': int(facts['parts_dropped'])}
    info.update(more)
    info['warnings'] = warnings(info, p)
    return info


def body_from_views(cut, p):
    """Points in metres (feet at y 0, middle at x 0, facing +z), outward quads and facts.  cut: {view: (rgb, mask)}."""
    import numpy as np
    import quad_mesh
    import turnaround_solve as solve
    flips = {'auto': None, 'opengl': (1, 1, 1), 'directx': (1, -1, 1)}[p['normal_format']]
    views = dict((name, solve.View(name, rgb, mask, view_rows(mask), flips, p['form'] == 'head')) for name, (rgb, mask) in cut.items())
    sheets = [names for names, _ in extras(p) if len(names) > 1]             # a further sheet has a tint of its own
    apart = [name for names in sheets for name in names]
    lean, straightened = solve.straighten([view for name, view in views.items() if name in VIEWS], [view for name, view in views.items() if name not in apart])
    for names in sheets:
        solve.straighten([views[name] for name in names], [views[name] for name in names])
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
    if p['form'] == 'head':
        from head_solve import solve_head
        ahead, behind, finish, turns = solve_head(front, turned, [view for name, view in sorted(views.items()) if name in ('frontleft', 'frontright')])
    else:
        (ahead, behind), finish = solve.solve_depth(front, back, turned), None
        turns = {}
    if p['symmetry']:
        ahead, behind = (ahead + ahead[:, ::-1]) / 2, (behind + behind[:, ::-1]) / 2
    middle, square, known = solve.sheets(front, ahead, behind)
    area = 2.6 * front.inside.sum()
    cell = float(np.clip(np.sqrt(area / (p['target_quads'] / 4.)) / 3.2, 1., 2.5))
    field, corner = solve.field_of(middle, square, known, cell)
    if finish:
        field = finish(field, corner, cell)
    points, quads, facts = quad_mesh.remesh(field, p['target_quads'], p['adaptivity'])
    pixels = points * cell
    width = front.cover.shape[1]
    out = np.stack([pixels[:, 0] + .5 - width / 2., pixels[:, 1], pixels[:, 2] + corner[2]], 1)
    low, high = out.min(axis=0), out.max(axis=0)
    scale = p['height'] / float(high[1] - low[1])
    shift = np.array([0., -low[1], -(low[2] + high[2]) / 2])
    if not p['symmetry']:
        shift[0] = -(low[0] + high[0]) / 2
    out = (out + shift) * scale
    facing = dict((name, (turn, 0)) for name, turn in turns.items())
    facing[flank] = (270 if right else 90, 0)
    for name in ('left', 'right'):         # the other flank looks the other way, whatever it is called
        if name in views and name != flank:
            facing[name] = (90 if right else 270, 0)
    out, laid, miss = fitted(out, quads, views, facing, p)
    for name in said:
        said[name].update(laid[name])
    low, high = out.min(axis=0), out.max(axis=0)
    ratio = p['height'] / float(high[1] - low[1])
    out = (out - np.array([0. if p['symmetry'] else (low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2])) * ratio
    return out, quads, summary(out, quads, said, miss, facts, p, {
        'side_faces': 'right' if right else 'left', 'side_sure': round(float(min(sure, 1)), 3), 'front_back_overlap': round(float(match), 3),
        'colour_lean': round(lean, 3), 'straightened': straightened})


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
            if p['start']:
                from rough_mesh import read_obj
                points, quads, info = body_from_start(read_obj(os.path.join(folder, p['start'])), cut, p)
            else:
                points, quads, info = body_from_views(cut, p)
        except ValueError as error:
            raise ValueError('%s: %s%s' % (where, error, _place()))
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
    match = [v for k, v in info['outline_match'].items() if k in VIEWS]
    return [word for word, found in (
        ('picture_does_not_fit_the_mesh', min(match) < .75), ('view_left_out', bool(info['left_out'])), ('no_side_view', not set(SIDES) & set(info['outline_match'])),
        ('lines_do_not_match', bool(info['lines']) and ('front' not in info['line_match'] or min(info['line_match'].values()) < LINES_MATCH)),
        ('no_back_view', 'back' not in info['outline_match']), ('much_is_not_shown', info['unseen'] > .15), ('uv_overlaps', info['uv_overlap'] > 1.4), ('uv_missing', info['without_uv'] > .01),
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
    chosen = None
    if p['group']:
        group = geo.findPrimGroup(str(p['group']))
        numbers = set(prim.number() for prim in group.prims()) if group is not None else set()
        chosen = [(k in numbers) == (p['group_side'] == 'inside') for k in range(len(faces))]
        _need(numbers and any(chosen), 'paint', 'group %s (%s) holds no faces of %s: it must be a primitive group that reaches this node' % (p['group'], p['group_side'], p['mesh']))
    points = np.array(geo.pointFloatAttribValues('P')).reshape(-1, 3)
    uv = np.array(corners, float)
    _need(uv.min() > -1e-3 and uv.max() < 1.001, 'paint', 'the uv of %s leaves the 0-1 square' % p['mesh'])
    folder = os.path.join(out, 'imports')
    try:
        pictures = cut_views(p, lambda name: read_picture(hou, os.path.join(folder, name)))
        image, facts = paint(points, faces, uv, pictures, p['resolution'], p['remove_lighting'], p['padding'], p['side_faces'],
                             dict((k, (direction(k), slack(k))) for k in pictures if k not in VIEWS), p['misfits'] == 'use', chosen, bool(p['own_colors']),
                             cut_views(lines_of(p), lambda name: read_picture(hou, os.path.join(folder, name))) if p['lines'] else None)
    except ValueError as error:
        raise ValueError('paint: %s%s' % (error, _place()))
    rgba = np.full((p['resolution'], p['resolution'], 4), 255, np.uint8)
    rgba[:, :, :3] = np.floor(image * 255 + .5)
    target = os.path.join(out, FOLDER)
    os.mkdir(target)
    check_path(os.path.dirname(out), target)
    path = os.path.join(out, *FILE.split('/'))
    write_png(path, bytearray(rgba.tobytes()), p['resolution'], True)
    with open(path, 'rb') as stream:
        data = stream.read()
    # Houdini lists the corners of a face clockwise seen from outside, so the faces that were turned are the ones that lay right
    info = {'mesh': p['mesh'], 'group': p['group'], 'group_side': p['group_side'], 'faces': len(faces) if chosen is None else sum(chosen), 'resolution': p['resolution'], 'remove_lighting': p['remove_lighting'], 'own_colors': p['own_colors'], 'foreign_colors': round(facts['foreign_colors'], 4), 'lines': p['lines'], 'line_match': facts['line_match'], 'covered': round(facts['covered'], 4),
            'unseen': round(facts['unseen'], 4), 'outline_match': dict((k, round(v, 3)) for k, v in facts['outline_match'].items()),
            'side_faces': facts['side_faces'], 'file': FILE, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest(),
            'uv_overlap': round(facts['uv_overlap'], 2), 'without_uv': round(facts['without_uv'], 4), 'turned_faces': facts['kept_faces'], 'left_out': facts['left_out'], 'directions': facts['directions'], 'mean_rgb': [round(float(v), 4) for v in image.reshape(-1, 3).mean(axis=0)], 'seconds': round(time.time() - began, 3)}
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
                or any(set(v) != set(VIEW_KEYS) for v in info['views'].values()) or info['warnings'] != warnings(info, p)):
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
            or any(claimed[k] != p[k] for k in ('mesh', 'group', 'group_side', 'own_colors', 'lines', 'resolution', 'remove_lighting')) or claimed['file'] != FILE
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
