"""picture_trace: lines drawn over reference pictures become paths in space on or beside the model.  No Houdini, no job budget.

A line in one picture is laid on the surface of the model as seen in that view; where it leaves the model it keeps the
depth it had last.  The same line given in a second view needs no surface: each place is where the two lines of sight
meet.  The paths go straight into sculpt strokes, curve nodes and hair locks.  Python 3 (parent).
"""
import math

import look_mesh
import picture_views as pv
from compare_skinned import CompareRefused
from picture_compare import CLOSE, close_frame, close_request, close_schema, surface_near

ROWS = 640          # pixels over the model while the surface is looked up
MAX_LINES = 40
MAX_POINTS = 64     # given per line
MAX_COUNT = 32      # returned per line: what a sculpt stroke or a curve node takes
FINE = 160          # places tried on the second line
KEYS = {'model', 'pictures', 'lines', 'background_tolerance'}
LINE = {'name', 'view', 'points', 'close_up', 'also', 'count', 'lift'}


def _points(item, names, where):
    view = item.get('view')
    if view not in names:
        raise CompareRefused(where + '.view', 'needs a view of pictures: ' + ', '.join(names))
    points = item.get('points')
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
        raise CompareRefused(where + '.points', 'needs 1 to %d places [x, y], shares 0-1 from the left upper corner of the picture (or of the close_up square)' % MAX_POINTS)
    out = {'view': view, 'points': [pv.vector(p, 2, 0, 1, '%s.points[%d]' % (where, k)) for k, p in enumerate(points)], 'close_up': None}
    if 'close_up' in item:
        value = item['close_up']
        if not isinstance(value, dict) or set(value) != {'center', 'size'}:
            raise CompareRefused(where + '.close_up', 'needs {"center", "size"} as given to picture_compare')
        out['close_up'] = close_request(dict(value, view=view), names, where + '.close_up')
    return out


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or not {'model', 'pictures', 'lines'} <= set(args):
        raise CompareRefused('', 'picture_trace takes model, pictures and lines; optional background_tolerance')
    spec = {'model': pv.model_request(args['model']), 'pictures': pv.pictures_request(args['pictures']), 'lines': [],
            'background_tolerance': pv.number(args.get('background_tolerance'), .01, .4, .06, 'background_tolerance')}
    names = [v for p in spec['pictures'] for v in p['views']]
    lines = args['lines']
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_LINES:
        raise CompareRefused('lines', 'needs 1 to %d lines' % MAX_LINES)
    for n, item in enumerate(lines):
        where = 'lines[%d]' % n
        if not isinstance(item, dict) or set(item) - LINE:
            raise CompareRefused(where, 'takes view and points; optional name, close_up, also, count, lift')
        line = _points(item, names, where)
        name = item.get('name', 'line%d' % n)
        if not isinstance(name, str) or not 1 <= len(name) <= 64:
            raise CompareRefused(where + '.name', 'needs 1 to 64 characters')
        count = item.get('count', min(MAX_COUNT, max(8, len(line['points']))) if len(line['points']) > 1 else 1)
        if type(count) is not int or not 1 <= count <= MAX_COUNT or (count == 1) != (len(line['points']) == 1):
            raise CompareRefused(where + '.count', 'needs 2 to %d places for a line; a single point gives one' % MAX_COUNT)
        line.update(name=name, count=count, lift=pv.number(item.get('lift'), -10, 10, 0., where + '.lift'), also=None)
        if 'also' in item:
            if not isinstance(item['also'], dict) or set(item['also']) - {'view', 'points', 'close_up'}:
                raise CompareRefused(where + '.also', 'takes view and points; optional close_up')
            line['also'] = _points(item['also'], names, where + '.also')
            if line['also']['view'] == line['view'] or (len(line['also']['points']) == 1) != (len(line['points']) == 1):
                raise CompareRefused(where + '.also', 'needs the same line in another view')
        spec['lines'].append(line)
    return spec


def tool_schema():
    props = pv.request_schema()
    points = {'type': 'array', 'minItems': 1, 'maxItems': MAX_POINTS, 'items': {'type': 'array', 'items': {'type': 'number', 'minimum': 0, 'maximum': 1}, 'minItems': 2, 'maxItems': 2},
              'description': 'places along the line [x, y], shares 0-1 from the left upper corner of the whole picture file, or of the close_up square'}
    close = close_schema()
    close = dict(close, required=['center', 'size'], properties=dict((k, v) for k, v in close['properties'].items() if k != 'view'),
                 description='points count inside this square of a picture_compare close_up instead (same center and size): more exact than the whole picture')
    view = {'type': 'string', 'maxLength': 24, 'description': 'the view of pictures it is drawn in'}
    line = {'view': view, 'points': points, 'close_up': close}
    props['lines'] = {'type': 'array', 'minItems': 1, 'maxItems': MAX_LINES, 'items': {
        'type': 'object', 'required': ['view', 'points'], 'additionalProperties': False, 'properties': dict(
            line, name={'type': 'string', 'maxLength': 64},
            also={'type': 'object', 'required': ['view', 'points'], 'additionalProperties': False, 'properties': line,
                  'description': 'the same line, in the same direction, in a second view at least 20 degrees away: gives its true depth also away from the '
                                 'surface (loose hair, a ribbon)'},
            count={'type': 'integer', 'minimum': 1, 'maximum': MAX_COUNT, 'description': 'places to return, evenly spaced; default: at least 8'},
            lift={'type': 'number', 'minimum': -10, 'maximum': 10, 'default': 0, 'description': 'metres off the surface, outward; only without also'})}}
    return {'type': 'object', 'required': ['model', 'pictures', 'lines'], 'additionalProperties': False, 'properties': props}


# ---- lines ----------------------------------------------------------------------------------------------------------

def spaced(points, count):
    """count places evenly spaced along a line of points of any dimension."""
    if count == 1:
        return [tuple(points[0])]
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    total, out, k, done = sum(lengths), [], 0, 0.
    for n in range(count):
        goal = total * n / (count - 1)
        while k < len(lengths) - 1 and done + lengths[k] < goal:
            done += lengths[k]
            k += 1
        t = (goal - done) / lengths[k] if lengths[k] else 0.
        out.append(tuple(a + min(1., t) * (b - a) for a, b in zip(points[k], points[k + 1])))
    return out


def _flat(line, fit):
    """The given places in view coordinates (metres)."""
    if line['close_up']:
        left, top, step = close_frame(fit, line['close_up'])
        return [(left + x * step * CLOSE, top - y * step * CLOSE) for x, y in line['points']]
    picture = fit.figure.picture
    return [fit.from_picture(x * picture.width, y * picture.height) for x, y in line['points']]


def _on_surface(line, fit, drawing):
    """(places, normals, number of places beside the model) of a line laid on the surface."""
    places = spaced(_flat(line, fit), max(line['count'], 4 * line['count'] if line['count'] > 1 else 1))
    found = [drawing.depth_at(x, y) for x, y in places]
    hits = [k for k, f in enumerate(found) if f]
    out, normals = [], []
    for k, ((x, y), f) in enumerate(zip(places, found)):
        if f is None:
            if hits:
                before, after = [h for h in hits if h < k], [h for h in hits if h > k]
                a, b = (before or after)[-1 if before else 0], (after or before)[0 if after else -1]
                t = (k - a) / (b - a) if b != a else 0.
                near, owner = found[a][0] * (1 - t) + found[b][0] * t, found[a][1]
            else:
                column, row = drawing.pixel(x, y)
                near, owner = surface_near(drawing, min(drawing.height - 1, max(0, int(row))), min(drawing.width - 1, max(0, int(column))))
        else:
            near, owner = f
        n = drawing.model.normal(owner)
        if sum(p * q for p, q in zip(n, drawing.view.towards)) < 0:
            n = tuple(-v for v in n)
        out.append(drawing.view.place(x, y, near))
        normals.append(n)
    return out, normals, len(places) - len(hits)


def _meeting(a, view_a, b, view_b):
    """(place, distance) where the line of sight through a in one view and through b in the other come closest."""
    p, q = view_a.place(a[0], a[1], 0.), view_b.place(b[0], b[1], 0.)
    d, e = view_a.towards, view_b.towards
    w = [m - n for m, n in zip(p, q)]
    de, dw, ew = (sum(m * n for m, n in zip(u, v)) for u, v in ((d, e), (d, w), (e, w)))
    under = 1. - de * de
    s, t = (de * ew - dw) / under, (ew - de * dw) / under
    one, two = [m + s * n for m, n in zip(p, d)], [m + t * n for m, n in zip(q, e)]
    return tuple((m + n) / 2. for m, n in zip(one, two)), math.dist(one, two)


def _two_views(line, fit, other):
    """(places, distances between the lines of sight): the second line is walked in step with the first, never backwards."""
    count = line['count'] if line['count'] == 1 else 4 * line['count']
    first = spaced(_flat(line, fit), count)
    second = spaced(_flat(line['also'], other), 1 if count == 1 else FINE)
    if count == 1:
        place, gap = _meeting(first[0], fit.view, second[0], other.view)
        return [place], [gap]
    size = max(sum(math.dist(a, b) for a, b in zip(first, first[1:])), 1e-9)
    cost, came = [], []
    for i, a in enumerate(first):
        here = []
        for j, b in enumerate(second):
            gap = _meeting(a, fit.view, b, other.view)[1]
            here.append(gap * gap + (.05 * size * (i / (count - 1.) - j / (FINE - 1.))) ** 2)  # level stretches: keep an even pace
        if not i:
            cost, back = [c + 1e6 * (j > FINE // 10) for j, c in enumerate(here)], []
        else:
            back, best, run = [], 0, []
            for j in range(FINE):
                if cost[j] < cost[best]:
                    best = j
                back.append(best)
                run.append(cost[best] + here[j])
            cost = run
        came.append(back)
    j = min(range(FINE - FINE // 10, FINE), key=lambda k: cost[k])
    picks = [j]
    for i in range(count - 1, 0, -1):
        j = came[i][j]
        picks.append(j)
    found = [_meeting(a, fit.view, second[j], other.view) for a, j in zip(first, reversed(picks))]
    return [p for p, _ in found], [g for _, g in found]


def _smooth(points):
    return [points[0]] + [tuple((a + 2 * b + c) / 4. for a, b, c in zip(*three)) for three in zip(points, points[1:], points[2:])] + [points[-1]]


# ---- tool -----------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The picture_trace reply (CompareRefused for a request or file refusal)."""
    spec = validate(args)
    model, label = pv.load_model(spec['model'], runs, import_folder)
    wanted = set(v['view'] for line in spec['lines'] for v in (line, line['also']) if v)
    pictures = [p for p in spec['pictures'] if wanted & set(p['views'])]
    figures = dict((f.name, f) for f in pv.load_figures(pictures, spec['background_tolerance'], runs, import_folder))
    fits, drawings, out, warnings = {}, {}, [], list(model.warnings)
    for name in sorted(wanted):
        fits[name] = pv.fit(figures[name], model)
        if fits[name].overlap < .6:
            warnings.append('%s: the outlines of picture and model cover each other badly (%.2f), so the places are rough' % (name, fits[name].overlap))
    for line in spec['lines']:
        fit = fits[line['view']]
        entry = {'name': line['name']}
        if line['also']:
            other = fits[line['also']['view']]
            if abs(sum(p * q for p, q in zip(fit.view.towards, other.view.towards))) > .94:
                raise CompareRefused('lines[%d].also.view' % len(out), '%s and %s look along nearly the same line: use views at least 20 degrees apart' % (line['view'], line['also']['view']))
            places, gaps = _two_views(line, fit, other)
            if len(places) > 2:
                places = _smooth(_smooth(places))
            entry['lines_miss_by'] = round(max(gaps), 4)
            if max(gaps) > .03 * fit.size:
                warnings.append('%s: the two views do not show the same line (up to %.3g m apart): check the direction of the points and the ends' % (line['name'], max(gaps)))
        else:
            if line['view'] not in drawings:
                left, bottom, right, top = fit.box
                step = max(right - left, top - bottom) / ROWS
                drawings[line['view']] = look_mesh.Drawing(model, fit.view, left - step, top + step, step, int((right - left) / step) + 3, int((top - bottom) / step) + 3)
            places, normals, beside = _on_surface(line, fit, drawings[line['view']])
            jump = max([0.] + [math.dist(a, b) for a, b in zip(places, places[1:])])
            length = sum(math.dist(a, b) for a, b in zip(_flat(line, fit), _flat(line, fit)[1:]))
            if len(places) > 2 and jump > max(.25 * length, 3 * length / (len(places) - 1)):
                warnings.append('%s: the depth jumps by %.3g m, so it crosses from one part to another behind it: split it there or give also' % (line['name'], jump))
            places = [tuple(p + line['lift'] * n for p, n in zip(place, normal)) for place, normal in zip(places, normals)]
            entry['beside_the_model'] = round(beside / len(places), 3)
        path = spaced(places, line['count'])
        entry.update(path=[[round(v, 5) + 0. for v in p] for p in path], length=round(sum(math.dist(a, b) for a, b in zip(path, path[1:])), 4))
        out.append(entry)
    return {'model': label, 'lines': out, 'overlap': dict((n, round(f.overlap, 4)) for n, f in fits.items()), 'warnings': warnings, 'started_houdini': False,
            'note': 'path: metres, ready as path of a sculpt stroke, points of a curve node or path of a hair lock. beside_the_model: share of the line outside '
                    'the outline of the model, where the depth is carried on from the nearest place on it. lines_miss_by: largest distance between the lines of sight of both views.'}
