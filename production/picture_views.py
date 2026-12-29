"""Drawings or photos of a model from named directions, laid over the model: shared by picture_compare and picture_trace.

  request     how pictures and the model are named, and what may be said about them
  Figure      one figure cut out of a picture, with its size and place there
  Fit         a figure laid over the model: from picture pixels to metres and back

A figure is scaled to the height the model has in the same view and moved a little until the outlines cover each other
best.  Pictures are taken as parallel projections.  No Houdini, no numpy.  Python 3 (parent).
"""
import operator
import re

import compare_skinned as cs
import look_mesh
from compare_skinned import CompareRefused

FILE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,91}\.(?:glb|obj)\Z', re.IGNORECASE)
PNG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,91}\.png\Z', re.IGNORECASE)
NAMED = {'front': (0, 0), 'left': (90, 0), 'back': (180, 0), 'right': (270, 0), 'top': (0, 90), 'bottom': (0, -90)}
VIEW = r'(?:front|side|left|back|right|top|bottom|turn(?:[0-9]|[1-9][0-9]|[12][0-9]{2}|3[0-5][0-9])(?:(?:up|down)(?:[1-9]|[1-7][0-9]|80))?)'
VIEWS = re.compile(r'^%s(?:_%s){0,11}\Z' % (VIEW, VIEW))
MAX_VIEWS = 12
MASK_SIDE = 768       # a picture is thinned to at most this many pixels per side before the figure is cut out
LINE_SHARE, LINE_ROWS = .6, .012     # a floor line: runs over this share of the width, at most this share of the height thick
FIT_ROWS = 160        # height of the outlines while they are laid over each other
FINE_ROWS = 640       # and once they are nearly there
VIEW_NOTE = ('Views are named by where the viewer stands: front, left, back, right (the own sides of the character: left shows its left '
             'side), side (either one, found by the outline), top, bottom, turn<degrees> from the front towards its left hand (turn30, turn330), '
             'also with up or down (turn30up20).')


def direction(name):
    """(turn, up) in degrees; None for side."""
    if name == 'side':
        return None
    if name in NAMED:
        return NAMED[name]
    turn, sign, up = re.match(r'^turn(\d+)(?:(up|down)(\d+))?\Z', name).groups()
    return int(turn), int(up or 0) * (-1 if sign == 'down' else 1)


# ---- request --------------------------------------------------------------------------------------------------------

def source(value, where, names, kinds):
    if isinstance(value, dict) and len(value) == 2 and isinstance(value.get('sha256'), str) and cs.HEX.match(value['sha256']):
        if isinstance(value.get('file'), str) and names.match(value['file']):
            return dict(value)
        if isinstance(value.get('job'), str) and cs.JOB.match(value['job']):
            return dict(value)
    raise CompareRefused(where, 'needs {"file": a %s name from list_import_files, "sha256"} or {"job": the ID of an earlier verified job, '
                                '"sha256": that of a %s its reply listed}' % (kinds, kinds))


def number(value, low, high, default, where):
    if value is None:
        return default
    if type(value) not in (int, float) or value != value or not low <= value <= high:
        raise CompareRefused(where, 'needs a number from %g to %g' % (low, high))
    return float(value)


def vector(value, size, low, high, where):
    if not isinstance(value, list) or len(value) != size:
        raise CompareRefused(where, 'needs %d numbers' % size)
    return tuple(number(v, low, high, None, '%s[%d]' % (where, k)) if v is not None else _missing(where) for k, v in enumerate(value))


def _missing(where):
    raise CompareRefused(where, 'needs numbers')


def model_request(value, sourced=True):
    """{'source', 'meshes', 'box'} of the model argument; sourced False: only meshes and box, for a part of a model."""
    if not isinstance(value, dict) or set(value) - {'file', 'job', 'sha256', 'meshes', 'box'}:
        raise CompareRefused('model', 'takes file or job, with sha256; optional meshes and box')
    out = {'source': source(dict((k, value[k]) for k in ('file', 'job', 'sha256') if k in value), 'model', FILE, '.glb or .obj') if sourced else None,
           'meshes': None, 'box': None}
    if 'meshes' in value:
        names = value['meshes']
        if not isinstance(names, list) or not 1 <= len(names) <= 64 or not all(isinstance(n, str) and cs.MESH_NAME.match(n) for n in names):
            raise CompareRefused('model.meshes', 'needs 1 to 64 mesh names')
        out['meshes'] = set(names)
    if 'box' in value:
        if not isinstance(value['box'], dict) or set(value['box']) != {'low', 'high'}:
            raise CompareRefused('model.box', 'needs {"low": [x, y, z], "high": [x, y, z]} in metres')
        low, high = (vector(value['box'][k], 3, -1e6, 1e6, 'model.box.' + k) for k in ('low', 'high'))
        if not all(a < b for a, b in zip(low, high)):
            raise CompareRefused('model.box', 'low must lie below high on every axis')
        out['box'] = (low, high)
    return out


def pictures_request(value):
    """[{'source', 'views', 'area'}] of the pictures argument."""
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_VIEWS:
        raise CompareRefused('pictures', 'needs 1 to %d pictures' % MAX_VIEWS)
    out, seen = [], []
    for n, item in enumerate(value):
        where = 'pictures[%d]' % n
        if not isinstance(item, dict) or set(item) - {'file', 'job', 'sha256', 'views', 'area'} or 'views' not in item:
            raise CompareRefused(where, 'takes file or job, sha256 and views; optional area')
        views = item['views']
        if not isinstance(views, str) or not VIEWS.match(views):
            raise CompareRefused(where + '.views', 'needs what the picture shows, joined by _ in reading order, such as front or front_left_back_right. ' + VIEW_NOTE)
        area = vector(item['area'], 4, 0, 1, where + '.area') if 'area' in item else (0., 0., 1., 1.)
        if not (area[0] < area[2] and area[1] < area[3]):
            raise CompareRefused(where + '.area', 'needs [left, top, right, bottom] as shares of the picture, 0 to 1')
        names = views.split('_')
        seen += names
        out.append({'source': source(dict((k, item[k]) for k in ('file', 'job', 'sha256') if k in item), where, PNG, '.png'),
                    'views': names, 'area': area})
    if len(set(seen)) != len(seen) or len(seen) > MAX_VIEWS:
        raise CompareRefused('pictures', 'name each view once, at most %d in all: %s' % (MAX_VIEWS, ', '.join(seen)))
    return out


def request_schema():
    sha = {'type': 'string', 'pattern': cs.HEX.pattern}
    job = {'type': 'string', 'pattern': cs.JOB.pattern}
    vec = lambda n: {'type': 'array', 'items': {'type': 'number'}, 'minItems': n, 'maxItems': n}
    return {
        'model': {'type': 'object', 'required': ['sha256'], 'additionalProperties': False,
                  'description': 'The model, standing upright (+y) and facing +z: a .glb or .obj of list_import_files (file), or of an earlier verified job (job); sha256 as listed',
                  'properties': {'file': {'type': 'string', 'maxLength': 96}, 'job': job, 'sha256': sha,
                                 'meshes': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 64,
                                            'description': 'only these meshes, for a picture that shows only the hair, say'},
                                 'box': {'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False,
                                         'description': 'only faces inside this box (metres), for a picture that shows only the head, say',
                                         'properties': {'low': vec(3), 'high': vec(3)}}}},
        'pictures': {'type': 'array', 'minItems': 1, 'maxItems': MAX_VIEWS, 'description': 'PNG pictures with a plain or transparent background',
                     'items': {'type': 'object', 'required': ['sha256', 'views'], 'additionalProperties': False,
                               'properties': {'file': {'type': 'string', 'maxLength': 96}, 'job': job, 'sha256': sha,
                                              'views': {'type': 'string', 'pattern': VIEWS.pattern.replace(r'\Z', '$'), 'maxLength': 200,
                                                        'description': 'what the picture shows; several figures joined by _ in reading order (front_left_back_right). ' + VIEW_NOTE},
                                              'area': dict(vec(4), description='only this part of the picture: [left, top, right, bottom] as shares 0-1')}}},
        'background_tolerance': {'type': 'number', 'minimum': .01, 'maximum': .4, 'default': .06}}


# ---- files ----------------------------------------------------------------------------------------------------------

def load_model(spec, runs, folder=None):
    from measurement_report import _file_bytes
    data, label = _file_bytes(spec['source'], 'model', runs, folder)
    try:
        model = look_mesh.load(data, label)
        if spec['meshes']:
            unknown = sorted(spec['meshes'] - set(model.names))
            if unknown:
                raise CompareRefused('model.meshes', 'the model has no mesh %s; it has %s' % (', '.join(unknown), ', '.join(model.names[:40])))
            model = model.only(names=spec['meshes'])
        if spec['box']:
            model = model.only(low=spec['box'][0], high=spec['box'][1])
    except look_mesh.LookError as refused:
        raise CompareRefused('model', str(refused))
    return model, label


def load_figures(pictures, tolerance, runs, folder=None):
    """[Figure], one per named view."""
    from measurement_report import _file_bytes
    out = []
    for n, item in enumerate(pictures):
        where = 'pictures[%d]' % n
        data, label = _file_bytes(item['source'], where, runs, folder)
        try:
            picture = look_mesh.Picture(data)
            boxes = figures(picture, len(item['views']), item['area'], tolerance)
        except look_mesh.LookError as refused:
            raise CompareRefused(where, '%s: %s' % (label, refused))
        out += [Figure(name, picture, label, n, *box) for name, box in zip(item['views'], boxes)]
    return out


# ---- cutting out ----------------------------------------------------------------------------------------------------

def regions(rows):
    """Connected regions (4 neighbours) of the ones in rows of bytes: a list of lists of (row, start, end)."""
    pattern, parent, runs, before = re.compile(b'\x01+'), [], [], []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for y, row in enumerate(rows):
        here = []
        for found in pattern.finditer(bytes(row)):
            here.append((found.start(), found.end(), len(runs)))
            parent.append(len(runs))
            runs.append((y, found.start(), found.end()))
        i = j = 0
        while i < len(before) and j < len(here):
            a, b = before[i], here[j]
            if a[0] < b[1] and b[0] < a[1]:
                p, q = root(a[2]), root(b[2])
                if p != q:
                    parent[max(p, q)] = min(p, q)
            if a[1] < b[1]:
                i += 1
            else:
                j += 1
        before = here
    groups = {}
    for n, run in enumerate(runs):
        groups.setdefault(root(n), []).append(run)
    return list(groups.values())


def _size(region):
    return sum(end - start for _, start, end in region)


def _median(values):
    return sorted(values)[len(values) // 2]


def cut_out(picture, area, tolerance):
    """(rows of bytes with 1 on the figures, step, left, top): one mask pixel stands for step picture pixels."""
    left, top = int(area[0] * picture.width), int(area[1] * picture.height)
    right, bottom = max(left + 1, int(area[2] * picture.width + .5)), max(top + 1, int(area[3] * picture.height + .5))
    step = max(1, -(-max(right - left, bottom - top) // MASK_SIDE))
    planes = [[row[left + step // 2:right:step] for row in plane[top + step // 2:bottom:step]] for plane in picture.planes]
    if not planes[0] or not planes[0][0]:
        raise look_mesh.LookError('the area is too small')
    width, height = len(planes[0][0]), len(planes[0])
    alpha = planes[3]
    if sum(v < 128 for row in alpha for v in row) > .02 * width * height:
        table = bytes(int(v >= 128) for v in range(256))
        return [bytearray(row.translate(table)) for row in alpha], step, left, top
    ground = []
    for plane in planes[:3]:
        ground.append(_median(list(plane[0]) + list(plane[-1]) + [row[0] for row in plane] + [row[-1] for row in plane]))

    def empty(limit):
        tables = [bytes(int(abs(v - g) < limit * 255) for v in range(256)) for g in ground]
        rows = [[row.translate(table) for row in plane] for plane, table in zip(planes, tables)]
        return [(int.from_bytes(r, 'big') & int.from_bytes(g, 'big') & int.from_bytes(b, 'big')).to_bytes(width, 'big') for r, g, b in zip(*rows)]
    free = empty(tolerance)
    lines = _ground_lines(free, width)
    free = _without_lines(free, lines, width)
    near = sum(free[0]) + sum(free[-1]) + sum(row[0] + row[-1] for row in free)
    if near < .6 * 2 * (width + height):
        raise look_mesh.LookError('the background is not one flat colour: use a plain background or a transparent PNG')
    mask = [bytearray(b'\x01' * width) for _ in range(height)]
    for region in regions(free):
        if any(y in (0, height - 1) or start == 0 or end == width for y, start, end in region):
            _clear(mask, region)
    # gaps the figure closes off, such as between an arm and the waist: patches of exactly the background colour
    strict = _without_lines(empty(min(tolerance, .02)), lines, width)
    for region in regions(strict):
        if _size(region) >= max(30, 1e-4 * width * height) and mask[region[0][0]][region[0][1]]:
            _clear(mask, region)
    return mask, step, left, top


def _ground_lines(rows, width):
    """[(first row, row after the last)] of thin lines across most of the picture, such as the floor the figures stand on;
    rows hold 1 where the picture is empty."""
    out, long_run = [], re.compile(b'\x00{%d,}' % max(1, int(LINE_SHARE * width)))
    for y, row in enumerate(rows):
        if long_run.search(bytes(row)):
            if out and out[-1][1] == y:
                out[-1][1] = y + 1
            else:
                out.append([y, y + 1])
    return [(max(a - 1, 0), min(b + 1, len(rows))) for a, b in out if b - a <= max(3, LINE_ROWS * len(rows))]


def _without_lines(rows, lines, width):
    """The lines are empty too, but for what stands on them."""
    out = list(rows)
    for a, b in lines:
        above = int.from_bytes(rows[max(a - 1, 0)], 'big')
        for y in range(a, b):
            out[y] = (int.from_bytes(rows[y], 'big') | above).to_bytes(width, 'big')
    return out


def _clear(mask, region):
    for y, start, end in region:
        mask[y][start:end] = bytes(end - start)


def figures(picture, count, area=(0., 0., 1., 1.), tolerance=.06):
    """[(mask rows, step, left, top)] of the figures of a picture in reading order."""
    mask, step, left, top = cut_out(picture, area, tolerance)
    found = regions(mask)
    if not found:
        raise look_mesh.LookError('no figure was found on the background')
    largest = max(_size(r) for r in found)
    if largest < 200:
        raise look_mesh.LookError('the figure is too small')
    for region in found:
        if _size(region) < .001 * largest:
            _clear(mask, region)
    big = [r for r in found if _size(r) >= .05 * largest]
    height, width = len(mask), len(mask[0])
    if count == 1:
        return [_cut(mask, 0, height, 0, width, step, left, top)]

    def spans(used, gap):
        out = []
        for a, b in sorted(used):
            if out and a - out[-1][1] < gap:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out
    boxes = [(min(y for y, _, _ in r), max(y for y, _, _ in r) + 1, min(a for _, a, _ in r), max(b for _, _, b in r)) for r in big]
    gap = max(1, .004 * max(width, height))
    columns = [(0, height, a, b) for a, b in spans([box[2:] for box in boxes], gap)]
    if len(columns) != count:
        rows = [(a, b, c, d) for a, b in spans([box[:2] for box in boxes], gap)
                for c, d in spans([box[2:] for box in boxes if a <= box[0] < b], gap)]
        columns = rows if len(rows) == count else columns
    if len(columns) != count:
        raise look_mesh.LookError('it shows %d separate figures but views names %d: leave empty background between the figures, or give one '
                                  'entry per figure with area' % (len(columns), count))
    # small loose parts (an ornament, a tip of hair) go to the figure whose box they touch
    return [_cut(mask, a, b, max(0, int(c - gap / 2)), min(width, int(d + gap / 2) + 1), step, left, top) for a, b, c, d in columns]


def _cut(mask, a, b, c, d, step, left, top):
    rows = [row[c:d] for row in mask[a:b]]
    used = [n for n, row in enumerate(rows) if any(row)]
    rows, a = rows[used[0]:used[-1] + 1], a + used[0]
    first = min(row.find(1) for row in rows if any(row))
    last = max(row.rfind(1) for row in rows) + 1
    return [row[first:last] for row in rows], step, left + (c + first) * step, top + a * step


# ---- laying over ----------------------------------------------------------------------------------------------------

DIGITS = b'0' + b'1' * 255


class Figure(object):
    """One view of a picture.  left, top: picture pixel of the mask corner; step: picture pixels per mask pixel."""

    def __init__(self, name, picture, label, index, mask, step, left, top):
        self.name, self.picture, self.label, self.index = name, picture, label, index
        self.mask, self.step, self.left, self.top = mask, step, left, top
        self.height, self.width = len(mask) * step, len(mask[0]) * step   # picture pixels

    def bits(self, step, shift, width, height):
        """The outline as one whole number per row; step: picture pixels per target pixel, shift: the figure's corner in target pixels."""
        dx, dy, out = shift[0], shift[1], []
        columns = [int(((x + .5 - dx) * step) // self.step) for x in range(width)]
        inside = [(x, c) for x, c in enumerate(columns) if 0 <= c < len(self.mask[0])]
        if not inside:
            return [0] * height
        last = inside[-1]
        pick, known = operator.itemgetter(*[c for _, c in inside] + [last[1]]), {}
        for y in range(height):
            r = int(((y + .5 - dy) * step) // self.step)
            if not 0 <= r < len(self.mask):
                out.append(0)
                continue
            if r not in known:          # the last column is taken twice, so that there are always several, and dropped again
                known[r] = int(bytes(pick(self.mask[r])).translate(DIGITS), 2) >> 1 << (width - 1 - last[0])
            out.append(known[r])
        return out


def _bits(face, width, height):
    whole = ''.join(['1' if t >= 0 else '0' for t in face])
    return [int(whole[y * width:(y + 1) * width], 2) for y in range(height)]


def _ends(rows):
    """(per row (first, last) column of the outline or None, the same per column)."""
    width = FINE_ROWS
    level = [(width - r.bit_length(), width - (r & -r).bit_length()) if r else None for r in rows]
    first, last, seen = [None] * width, [None] * width, 0
    for order, out in ((range(len(rows)), first), (range(len(rows) - 1, -1, -1), last)):
        seen = 0
        for y in order:
            new = rows[y] & ~seen
            seen |= new
            while new:
                low = new & -new
                out[width - low.bit_length()] = y
                new ^= low
    return level, [None if a is None else (a, b) for a, b in zip(first, last)]


def overlap(a, b):
    both = sum((p & q).bit_count() for p, q in zip(a, b))
    either = sum((p | q).bit_count() for p, q in zip(a, b))
    return both / either if either else 0.


class Fit(object):
    """A figure over the model.  scale: metres per picture pixel; x, y: view coordinates (metres) of the figure's corner."""

    def __init__(self, figure, model, turn, up, near=None):
        """near: the Fit of the same figure over a model that is almost the same; only small corrections are looked for then."""
        self.figure, self.model, self.turn, self.up_angle = figure, model, turn, up
        self.view = look_mesh.View(turn, up)
        self.box = left, bottom, right, top = look_mesh.bounds(model, self.view)
        tall, wide = max(top - bottom, 1e-9), max(right - left, 1e-9)
        flat = up in (90, -90)
        base = wide / figure.width if flat else tall / figure.height
        size = max(tall, wide, base * figure.height, base * figure.width) * 1.1
        step = size / FIT_ROWS
        middle, centre = (left + right) / 2., (bottom + top) / 2.
        corner = middle - size / 2., centre + size / 2.
        self.fine = look_mesh.Fine(model, self.view, self.box) if len(model.triangles) > look_mesh.LARGE else None
        self.size = max(tall, wide)
        if near:
            self.overlap, self.scale, self.x, self.y = 0., near.scale, near.x, near.y
            self._settle(corner, size)
            return
        drawing = self.draw(corner[0], corner[1], step, FIT_ROWS, FIT_ROWS)
        solid = _bits(drawing.face, FIT_ROWS, FIT_ROWS)
        best = None
        x, y = middle - base * figure.width / 2., (centre + base * figure.height / 2.) if flat else top
        for part, sizes in ((.025, 5), (.01, 2), (.004, 2)):     # coarse to fine: size and place, by the shared area of the outlines
            tries = [(s, i, j) for s in range(-sizes, sizes + 1) for i in (-3, -2, -1, 0, 1, 2, 3) for j in (-1, 0, 1)]
            start = best or (None, base, x, y)
            for s, i, j in tries:
                scale = start[1] * (1 + s * part)
                px = start[2] + i * part * tall - (scale - start[1]) * figure.width / 2.
                py = start[3] + j * part * tall + (scale - start[1]) * figure.height / 2.
                rows = figure.bits(step / scale, ((px - corner[0]) / step, (corner[1] - py) / step), FIT_ROWS, FIT_ROWS)
                value = overlap(rows, solid)
                if best is None or value > best[0] + 1e-9:
                    best = value, scale, px, py
        self.overlap, self.scale, self.x, self.y = best
        self._settle(corner, size)

    def _settle(self, corner, size):
        """Size and place to a fraction of a step: row by row and column by column the ends of both outlines agree on the whole."""
        step, figure = size / FINE_ROWS, self.figure
        solid = _bits(self.draw(corner[0], corner[1], step, FINE_ROWS, FINE_ROWS).face, FINE_ROWS, FINE_ROWS)
        mine = _ends(solid)
        rows = lambda s, x, y: figure.bits(step / s, ((x - corner[0]) / step, (corner[1] - y) / step), FINE_ROWS, FINE_ROWS)
        now = rows(self.scale, self.x, self.y)
        kept = overlap(now, solid)
        self.overlap = self.overlap or kept
        for _ in range(3):
            seen = [(side, a - b, b) for side, (one, two) in enumerate(zip(mine, _ends(now))) for p, q in zip(one, two) if p and q for a, b in zip(p, q)]
            if len(seen) < 40:
                break
            limit = 2.5 * sorted(abs(d) for _, d, _ in seen)[len(seen) // 2] + 1
            middle = (self.x + figure.width * self.scale / 2. - corner[0]) / step, (corner[1] - self.y + figure.height * self.scale / 2.) / step
            # off = shift of its axis + growth * distance from the middle
            seen = [(side, d, at - middle[side]) for side, d, at in seen if abs(d) <= limit]
            count = [sum(side == k for side, _, _ in seen) + 1e-6 for k in (0, 1)]
            mean = [[sum(v[n] for v in seen if v[0] == k) / count[k] for n in (1, 2)] for k in (0, 1)]
            growth = sum((d - mean[k][0]) * (f - mean[k][1]) for k, d, f in seen) / max(sum((f - mean[k][1]) ** 2 for k, _, f in seen), 1e-6)
            shift = [mean[k][0] - growth * mean[k][1] for k in (0, 1)]
            scale = self.scale * (1 + growth)
            x = self.x + shift[0] * step - (scale - self.scale) * figure.width / 2.
            y = self.y - shift[1] * step + (scale - self.scale) * figure.height / 2.
            now = rows(scale, x, y)
            found = overlap(now, solid)
            if found <= kept:
                break
            kept, self.scale, self.x, self.y, self.overlap = found, scale, x, y, found

    def draw(self, left, top, step, width, height):
        """The model in this view."""
        return (self.fine.draw if self.fine else look_mesh.Drawing)(*(() if self.fine else (self.model, self.view)) + (left, top, step, width, height))

    def from_picture(self, px, py):
        """View coordinates (metres) of a place in the picture (pixels)."""
        return self.x + (px - self.figure.left) * self.scale, self.y - (py - self.figure.top) * self.scale

    def to_picture(self, x, y):
        return self.figure.left + (x - self.x) / self.scale, self.figure.top + (self.y - y) / self.scale

    def shows(self, x, y):
        """True where the figure of the picture covers the view coordinates."""
        px, py = self.to_picture(x, y)
        c, r = int((px - self.figure.left) // self.figure.step), int((py - self.figure.top) // self.figure.step)
        return 0 <= r < len(self.figure.mask) and 0 <= c < len(self.figure.mask[0]) and self.figure.mask[r][c] == 1

    def colour(self, x, y):
        px, py = self.to_picture(x, y)
        return self.figure.picture.at(px, py) if 0 <= px < self.figure.picture.width and 0 <= py < self.figure.picture.height else None


def fit(figure, model):
    """Fit of a figure; a side view takes the flank whose outline fits better."""
    angles = direction(figure.name)
    if angles is not None:
        return Fit(figure, model, *angles)
    left, right = Fit(figure, model, 90, 0), Fit(figure, model, 270, 0)
    return left if left.overlap >= right.overlap else right
