"""picture_fit: a finished model corrected until it agrees with reference pictures of it.  No Houdini.

Each round lays every picture over the model as picture_compare does, reads along the outline how far the drawn one is away, and
at marked places (corners of eyes and mouth, nose tip, chin) how far the drawn ones are.  Both say only how a place must move
across the view, so all pictures together are solved for a move in space that changes smoothly from place to place: wide
first, then finer.  A round stays only when the pictures agree better and no faces turn over.  The best state is written; uv,
materials, bones, weights and morphs stay (mesh_edit).  Python 3 (parent), no numpy.
"""
import math
import time

import look_mesh
import mesh_edit
import picture_compare as pc
import picture_marks as marks
import picture_views as pv
from compare_skinned import CompareRefused
from mesh_edit import cross, unit

ROWS = 360                  # pixels over the model while outlines are read
WIDTHS = .14, .09, .06, .04, .028, .02       # how far a pull reaches, as shares of the size of what may move
MAX_ROUNDS = 24
SECONDS = 150               # no new round after this: clients wait 300 s at most
LOOSE = .5                  # pull back to where a place is, against pulls of about 1 from each side
PIN = 5.                    # a marked place counts as so many outline places
TURNED = .001               # share of the faces that may turn over
LISTED = 6
KEYS = ('model', 'pictures', 'move', 'landmarks', 'symmetry', 'most', 'stretch', 'goal', 'rounds', 'tolerance', 'background_tolerance')


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    props = pv.request_schema()
    part = props['model']['properties']
    props.update(
        model=dict(props['model'], description='an upright .glb or .obj facing +z (import folder or an earlier job); meshes and box choose what is laid under the pictures: leave out what they do not show'),
        move={'type': 'object', 'additionalProperties': False, 'properties': {
            'meshes': dict(part['meshes'], description='only these meshes move; name all that sit on each other (face, eyes, brows), they move together'),
            'box': dict(part['box'], description='only inside this box (metres); the move fades out towards its sides')}, 'description': 'what may change; default the whole model'},
        landmarks=marks.schemas()['landmarks'],
        symmetry={'type': 'boolean', 'default': False, 'description': 'true: left and right (x and -x) change alike'},
        most={'type': 'number', 'exclusiveMinimum': 0, 'maximum': 100, 'description': 'no point moves farther than this (metres); default 6 % of the size of what may move'},
        stretch={'type': 'number', 'minimum': .02, 'maximum': 2, 'default': .15, 'description': 'stop before 5 % of the edges change their length by more than this share. More fits the outline closer, but bends faces and patterns; about .1 for a finished character, .3 or more for a rough form'},
        goal={'type': 'number', 'minimum': .5, 'maximum': 1, 'default': .985, 'description': 'overlap of the outlines in every view that is good enough to stop'},
        rounds={'type': 'integer', 'minimum': 1, 'maximum': MAX_ROUNDS, 'default': 12},
        tolerance={'type': 'number', 'minimum': .001, 'maximum': .2, 'default': .01, 'description': 'not_met lists outline differences thicker than this share of the model height'})
    return {'type': 'object', 'required': ['model', 'pictures'], 'additionalProperties': False, 'properties': props}


def validate(args):
    if not isinstance(args, dict) or set(args) - set(KEYS) or not {'model', 'pictures'} <= set(args):
        raise CompareRefused('', 'picture_fit takes model and pictures; optional ' + ', '.join(KEYS[2:]))
    spec = {'model': pv.model_request(args['model']), 'pictures': pv.pictures_request(args['pictures']), 'landmarks': [], 'move': {'meshes': None, 'box': None},
            'goal': pv.number(args.get('goal'), .5, 1, .985, 'goal'), 'stretch': pv.number(args.get('stretch'), .02, 2, .15, 'stretch'), 'most': pv.number(args.get('most'), 1e-6, 100, None, 'most'),
            'tolerance': pv.number(args.get('tolerance'), .001, .2, .01, 'tolerance'), 'background_tolerance': pv.number(args.get('background_tolerance'), .01, .4, .06, 'background_tolerance')}
    if 'move' in args:
        try:
            if not isinstance(args['move'], dict) or not args['move'] or set(args['move']) - {'meshes', 'box'}:
                raise CompareRefused('model', 'takes meshes, box or both')
            spec['move'] = pv.model_request(args['move'], sourced=False)
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('model', 'move', 1), str(refused))
    if 'landmarks' in args:
        spec['landmarks'] = marks.landmarks_request(args['landmarks'], [v for p in spec['pictures'] for v in p['views']])
    spec['symmetry'] = args.get('symmetry', False)
    if not isinstance(spec['symmetry'], bool):
        raise CompareRefused('symmetry', 'must be true or false')
    spec['rounds'] = args.get('rounds', 12)
    if type(spec['rounds']) is not int or not 1 <= spec['rounds'] <= MAX_ROUNDS:
        raise CompareRefused('rounds', 'must be a whole number from 1 to %d' % MAX_ROUNDS)
    return spec


# ---- what the pictures say ------------------------------------------------------------------------------------------

def _sums(rows, width):
    """Running sums of a mask, for means over squares."""
    out = [[0] * (width + 1)]
    for row in rows:
        line, total, above = [0], 0, out[-1]
        for x, bit in enumerate(row):
            total += bit
            line.append(total + above[x + 1])
        out.append(line)
    return out


def _slope(sums, x, y, reach, width, height):
    """The way out of a mask near a pixel (right, down), not of unit length."""
    def mean(x0, y0, x1, y1):
        x0, x1, y0, y1 = max(0, x0), min(width, x1), max(0, y0), min(height, y1)
        return sums[y1][x1] - sums[y0][x1] - sums[y1][x0] + sums[y0][x0] if x0 < x1 and y0 < y1 else 0
    return (mean(x - reach, y - reach, x, y + reach + 1) - mean(x + 1, y - reach, x + reach + 1, y + reach + 1),
            mean(x - reach, y - reach, x + reach + 1, y) - mean(x - reach, y + 1, x + reach + 1, y + reach + 1))


def pulls_of(fit, movable, reach):
    """[(place, way in space, how far)] along the outline of one view; reach: metres a difference may have to count."""
    left, bottom, right, top = fit.box
    left, right = min(left, fit.x), max(right, fit.x + fit.figure.width * fit.scale)
    top, bottom = max(top, fit.y), min(bottom, fit.y - fit.figure.height * fit.scale)
    step = max(right - left, top - bottom) / ROWS
    left, top = left - 4 * step, top + 4 * step
    width, height = int((right - left) / step) + 9, int((top - bottom) / step) + 9
    drawing = fit.draw(left, top, step, width, height)
    solid = pc._rows(pv._bits(drawing.face, width, height), width)
    drawn = pc._rows(fit.figure.bits(step / fit.scale, ((fit.x - left) / step, (top - fit.y) / step), width, height), width)
    mine, theirs, out, most, view = _sums(solid, width), _sums(drawn, width), [], reach / step, fit.view
    for y in range(1, height - 1):
        row, above, below = solid[y], solid[y - 1], solid[y + 1]
        x = row.find(1)
        while x >= 0:
            if not (row[x - 1] and row[x + 1] and above[x] and below[x]):
                t = drawing.face[y * width + x]
                if movable[t]:
                    dx, dy = _slope(mine, x, y, 4, width, height)
                    size = math.hypot(dx, dy)
                    if size > 8:
                        dx, dy = dx / size, dy / size
                        inside, far = drawn[y][x], None
                        for k in range(1, int(most) + 2):
                            s = k if inside else -k
                            c, r = int(x + .5 + s * dx), int(y + .5 + s * dy)
                            if not (0 <= c < width and 0 <= r < height):
                                break
                            if drawn[r][c] != inside:
                                far = (k - 1 if inside else -k), (c, r)
                                break
                        if far:
                            ox, oy = _slope(theirs, far[1][0], far[1][1], 4, width, height)
                            size = math.hypot(ox, oy)
                            if size > 8 and (ox * dx + oy * dy) / size > .6:       # the drawn edge runs the same way
                                near = drawing.near[y * width + x]
                                out.append((view.place(*drawing.metres(x + .5, y + .5), near), tuple(dx * a - dy * b for a, b in zip(view.right, view.up)), far[0] * step))
            x = row.find(1, x + 1)
    return out


class Field(object):
    """A smooth move in space from pulls along single directions: at every place the move that suits the pulls around it best."""

    def __init__(self, pulls, wide):
        """pulls: [(place, way, how far, weight, share of wide it reaches)]"""
        self.wide, self.cell, self.bins, self.known = wide, 2.6 * wide, {}, {}
        for pull in pulls:
            self.bins.setdefault(tuple(math.floor(c / self.cell) for c in pull[0]), []).append(pull)
        self.net = wide / 2.

    def solve(self, p):
        i, j, k = (math.floor(c / self.cell) for c in p)
        a, b, c, d, e, f, x, y, z, limit = LOOSE, 0., 0., LOOSE, 0., LOOSE, 0., 0., 0., self.cell ** 2
        px, py, pz = p
        exp, get, narrow = math.exp, self.bins.get, -.5 / self.wide ** 2
        for u in (i - 1, i, i + 1):
            for v in (j - 1, j, j + 1):
                for w in (k - 1, k, k + 1):
                    for (qx, qy, qz), (nx, ny, nz), far, weight, share in get((u, v, w), ()):
                        r = (qx - px) ** 2 + (qy - py) ** 2 + (qz - pz) ** 2
                        if r < limit:
                            g = weight * exp(narrow * r / (share * share))
                            gx, gy, gz, gf = g * nx, g * ny, g * nz, g * far
                            a, b, c, d, e, f = a + gx * nx, b + gx * ny, c + gx * nz, d + gy * ny, e + gy * nz, f + gz * nz
                            x, y, z = x + gf * nx, y + gf * ny, z + gf * nz
        if x == y == z == 0.:
            return 0., 0., 0.
        # symmetric 3 x 3 by its cofactors
        A, B, C = d * f - e * e, c * e - b * f, b * e - c * d
        whole = a * A + b * B + c * C
        return (A * x + B * y + C * z) / whole, (B * x + (a * f - c * c) * y + (b * c - a * e) * z) / whole, (C * x + (b * c - a * e) * y + (a * d - b * b) * z) / whole

    def at(self, p):
        """The move at a place, between the corners of a net."""
        s, known = self.net, self.known
        i, j, k = math.floor(p[0] / s), math.floor(p[1] / s), math.floor(p[2] / s)
        u, v, w = p[0] / s - i, p[1] / s - j, p[2] / s - k
        x = y = z = 0.
        for di, a in ((0, 1 - u), (1, u)):
            for dj, b in ((0, 1 - v), (1, v)):
                for dk, c in ((0, 1 - w), (1, w)):
                    key = i + di, j + dj, k + dk
                    m = known.get(key)
                    if m is None:
                        m = known[key] = self.solve((key[0] * s, key[1] * s, key[2] * s))
                    g = a * b * c
                    x, y, z = x + g * m[0], y + g * m[1], z + g * m[2]
        return x, y, z


def thinned(pulls, cell):
    """One pull for each small cube and direction: the middle one of those that fall together."""
    out = {}
    for pull in pulls:
        out.setdefault(tuple(round(c / cell) for c in pull[0]) + tuple(round(2 * c) for c in pull[1]), []).append(pull)
    return [sorted(row, key=lambda p: p[2])[len(row) // 2] for row in out.values()]


# ---- rounds ---------------------------------------------------------------------------------------------------------

class State(object):
    """The model at one moment, laid under the pictures."""

    def __init__(self, whole, points, spec, figures, spots, before=None):
        self.points, self.spots = points, spots
        self.model = whole if points is whole.points else _moved(whole, points)
        shown = self.model
        if spec['model']['meshes'] or spec['model']['box']:
            shown = _moved(spec['shown'], points)
        self.fits = [pv.Fit(f.figure, shown, f.turn, f.up_angle, f) for f in before.fits] if before else [pv.fit(f, shown) for f in figures]
        self.tall = shown.limits()[1][1] - shown.limits()[0][1]
        self.overlaps = [fit.overlap for fit in self.fits]
        self.off = []
        for mark, at in zip(spec['landmarks'], spots):
            place, _ = marks.target(mark, self.fits, at)
            self.off.append(math.dist(place, at))
        # what is not covered in the views, and how far marks are off, both as shares
        self.miss = sum(1 - v for v in self.overlaps) / len(self.overlaps) + (4 * sum(self.off) / len(self.off) / spec['size'] if self.off else 0.)


def _moved(model, points):
    out = look_mesh.Model.__new__(look_mesh.Model)
    out.__dict__.update(model.__dict__, points=points)
    return out


def fading(box, size):
    """How much of a move a place takes: 1 inside the box, down to 0 at its sides."""
    if not box:
        return lambda p: 1.
    low, high = box
    edge = [.2 * (b - a) for a, b in zip(low, high)]

    def share(p):
        t = min(min((c - a) / e, (b - c) / e) for c, a, b, e in zip(p, low, high, edge))
        t = min(1., max(0., t))
        return t * t * (3 - 2 * t)
    return share


def turned(model, before, points, triangles):
    """How many faces look the other way than at the start."""
    count = 0
    for t, n in zip(triangles, before):
        a, b, c = (points[v] for v in model.triangles[t])
        m = cross((b[0] - a[0], b[1] - a[1], b[2] - a[2]), (c[0] - a[0], c[1] - a[1], c[2] - a[2]))
        count += m[0] * n[0] + m[1] * n[1] + m[2] * n[2] < 0
    return count


def stretch(edges, points):
    """How much lengths on the surface changed: (what 95 % of the edges stay below, the mean), as shares."""
    off = sorted(abs(math.dist(points[a], points[b]) / size - 1) for a, b, size in edges)
    return off[int(.95 * (len(off) - 1))], sum(off) / len(off)


def improve(whole, spec, figures, report):
    """(first State, best State): rounds until the goal, no further gain, or the end of the time."""
    began = time.time()
    try:
        faces = whole.chosen(spec['move']['meshes'], *(spec['move']['box'] or (None, None)))
    except look_mesh.LookError as refused:
        raise CompareRefused('move', str(refused))
    free = sorted(set(v for t in faces for v in whole.triangles[t]))
    movable = bytearray(len(whole.triangles))
    for t in faces:
        movable[t] = 1
    if spec['shown'] is not whole:
        movable = bytes(movable[t] for t in spec['shown_faces'])
    low, high = ([f(whole.points[v][k] for v in free) for k in range(3)] for f in (min, max))
    size = spec['size'] = max(math.dist(low, high) / 1.5, 1e-9)
    most, share = spec['most'] or .06 * size, fading(spec['move']['box'], size)
    normals = [whole.normal(t) for t in faces]
    edges = [(t[k], t[k - 1], math.dist(whole.points[t[k]], whole.points[t[k - 1]])) for t in (whole.triangles[f] for f in faces[::max(1, len(faces) // 7000)]) for k in range(3)]
    middle = sorted(e[2] for e in edges)[len(edges) // 2]
    edges = [e for e in edges if e[2] > .2 * middle]
    first = best = State(whole, whole.points, spec, figures, [m['at'] for m in spec['landmarks']])
    level, step, used, reason = 0, 1., 0, 'no_further_gain'
    while used < spec['rounds'] and level < len(WIDTHS):
        if min(best.overlaps) >= spec['goal'] and max([0.] + best.off) <= .004 * size:
            reason = 'goal_reached'
            break
        if time.time() - began > SECONDS:
            reason = 'time'
            break
        used += 1
        wide = WIDTHS[level] * size
        pulls = []
        for fit in best.fits:
            pulls += thinned(pulls_of(fit, movable, min(1.5 * most, 2.5 * wide)), wide / 4)
        pulls = [(p, n, far, 1., 1.) for p, n, far in pulls]
        for mark, at in zip(spec['landmarks'], best.spots):
            _, off = marks.target(mark, best.fits, at)
            for fit in best.fits:
                if fit.figure.name in off:
                    pulls += [(at, axis, way, PIN, .8) for axis, way in zip((fit.view.right, fit.view.up), off[fit.figure.name])]
        if spec['symmetry']:
            pulls += [((-p[0], p[1], p[2]), (-n[0], n[1], n[2]), far, w, s) for p, n, far, w, s in pulls]
        if not pulls:
            reason = 'nothing_to_pull'
            break
        field, points = Field(pulls, wide), list(best.points)

        def shifted(p, start):
            part = share(start) * step
            if not part:
                return p
            m = field.at(p)
            q = p[0] + part * m[0], p[1] + part * m[1], p[2] + part * m[2]
            way = math.dist(q, start)
            return q if way <= most else tuple(s + (a - s) * most / way for a, s in zip(q, start))
        for v in free:
            points[v] = shifted(points[v], whole.points[v])
        spots = [shifted(at, mark['at']) for at, mark in zip(best.spots, spec['landmarks'])]
        flips = turned(whole, normals, points, faces)
        strain = stretch(edges, points)[0]
        if strain > spec['stretch']:
            if step == 1.:
                step, used = .4, used - 1
                continue
            reason = 'stretch'
            break
        new = State(whole, points, spec, figures, spots, best) if flips <= TURNED * len(faces) else None
        gain = best.miss - new.miss if new else 0.
        report.append({'reach': round(wide, 4), 'overlap': round(sum(new.overlaps) / len(new.overlaps), 4) if new else None, 'kept': gain > 0, 'stretch': round(strain, 4)})
        if gain > 0:
            best = new
        if gain < .12 * best.miss:       # little is left for a pull this wide
            if step == 1. and gain <= 0:
                step = .5
            else:
                level, step = level + 1, 1.
    else:
        reason = 'rounds' if level < len(WIDTHS) else reason
    if best is not first:
        best.stretch, best.flips = stretch(edges, best.points)[0], turned(whole, normals, best.points, faces)
    return first, best, reason, most, free


# ---- tool -----------------------------------------------------------------------------------------------------------

def compact(reply):
    """What an AI needs first of a reply."""
    out = dict((k, reply[k]) for k in ('job', 'file', 'sha256', 'delivered_to_export_folder', 'stopped', 'largest_move', 'stretch', 'warnings') if k in reply)
    out['overlap'] = dict((v['view'], v['overlap']) for v in reply['views'])
    if reply.get('landmarks'):
        out['landmarks_off'] = dict((m['name'], m['off']) for m in reply['landmarks'])
    out['not_met'] = [dict((k, p[k]) for k in ('view', 'only_in', 'thickness', 'at')) for p in reply['not_met'][:3]]
    return out


def run(args, runs, import_folder=None):
    """The picture_fit reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    spec = validate(args)
    data, label = _file_bytes(spec['model']['source'], 'model', runs, import_folder)
    whole, _ = pv.load_model(dict(spec['model'], meshes=None, box=None), runs, import_folder)
    spec['shown'] = whole
    if spec['model']['meshes'] or spec['model']['box']:
        spec['shown'], _ = pv.load_model(spec['model'], runs, import_folder)
        faces = whole.chosen(spec['model']['meshes'])
        spec['shown_faces'] = [faces[t] for t in _within(whole, faces, spec['model']['box'])]
    unknown = (spec['move']['meshes'] or set()) - set(whole.names)
    if unknown:
        raise CompareRefused('move.meshes', 'the model has no mesh %s; it has %s' % (', '.join(sorted(unknown)), ', '.join(whole.names[:40])))
    figures = pv.load_figures(spec['pictures'], spec['background_tolerance'], runs, import_folder)
    rounds, warnings = [], []
    first, best, reason, most, free = improve(whole, spec, figures, rounds)
    reply = {}
    if best is not first:
        written, notes = mesh_edit.write(data, whole, best.points)
        reply, warnings = mesh_edit.save(written, mesh_edit.stem(label), args, runs), notes
        way = [math.dist(best.points[v], whole.points[v]) for v in free]
        reply.update(largest_move=round(max(way), 5), moved_points=sum(w > 1e-6 for w in way), turned_faces=best.flips, stretch=round(best.stretch, 3))
        if max(way) > .98 * most:
            warnings.append('some places went as far as most allows (%.4g m): raise it, or see whether the pictures show another shape there' % most)
        if best.flips:
            warnings.append('%d faces turned over: look at them, or keep most smaller' % best.flips)
    else:
        warnings.append('no change made the pictures agree better, so no file was written: not_met says where they differ')
    limit, views, left = dict(spec, tall=best.tall, colour_tolerance=1.), [], []
    for old, new in zip(first.fits, best.fits):
        model, new.model = new.model, _plain(new.model)
        one = pc.compare_view(new, limit)
        new.model = model
        views.append({'view': one['view'], 'overlap': [round(old.overlap, 4), one['overlap']], 'mean_gap': one['mean_gap']})
        left += [dict(p, view=one['view']) for p in one['outline']]
    poor = [v['view'] for v in views if v['overlap'][0] < .75]
    if poor:
        warnings.append('the pictures of %s fit badly from the start: check their direction and pose, and that model.meshes leaves out what they do not show' % ', '.join(poor))
    worse = [v['view'] for v in views if v['overlap'][1] < v['overlap'][0] - .003]
    if worse:
        warnings.append('%s got worse while the others got better: these pictures do not show the same shape' % ', '.join(worse))
    reply.update(model=label, views=views, stopped=reason, rounds=rounds, not_met=sorted(left, key=lambda p: -p['thickness'])[:LISTED])
    if spec['landmarks']:
        reply['landmarks'] = [{'name': m['name'], 'off': [round(a, 4), round(b, 4)], 'at': [round(c, 4) for c in at]} for m, a, b, at in zip(spec['landmarks'], first.off, best.off, best.spots)]
    reply.update(warnings=warnings, started_houdini=False,
                 note='Each pair is before and after. The outlines cannot show hollows: look at the result with picture_compare show or close_up. {"job", "sha256"} is a model for the other tools.')
    return reply


def _plain(model):
    """The model without colours, which are not compared here."""
    out = _moved(model, model.points)
    out.materials, out.vertex_colours = [None] * len(model.materials), {}
    return out


def _within(model, faces, box):
    """Numbers into faces of those in the box."""
    if not box:
        return range(len(faces))
    low, high = box
    return [n for n, t in enumerate(faces) if all(low[k] <= sum(model.points[v][k] for v in model.triangles[t]) / 3. <= high[k] for k in range(3))]
