"""hair_locks fit: move the paths of the locks until the outline of the hair meets the drawn outline, and lay uv patterns side by side.

Every picture is laid over head and hair.  Row by row the left and the right end of the drawing are compared with those of the
model, where the end of the model is hair.  What a view says about its own width is spread over the locks, and views from
different sides together move them in both directions.  Python 3 (parent), no numpy.
"""
import math
import re

import look_mesh as lm
import picture_views as pv
from compare_skinned import CompareRefused

ROWS = 360              # rows of the drawings that are compared
GAIN = .7               # share of the difference made up in one step
CALM = .035             # height over which differences are averaged, as a share of the picture
FAR = .2                # an end that is farther off than this share of the width of the hair belongs to something else (an arm)
ROOT = .15              # the first part of a lock moves less, its root not at all
STEPS = (0, 10, 5)
FIT = {'pictures', 'background_tolerance', 'steps', 'keep', 'shows', 'color', 'color_tolerance', 'refine'}
COLOUR = re.compile(r'^#[0-9a-fA-F]{6}\Z')


def validate(value, names, headed):
    if not isinstance(value, dict) or set(value) - FIT or 'pictures' not in value:
        raise CompareRefused('fit', 'takes pictures; optional ' + ', '.join(sorted(FIT - {'pictures'})))
    try:
        pictures = pv.pictures_request(value['pictures'])
    except CompareRefused as refused:
        raise CompareRefused('fit.' + refused.path, str(refused))
    out = {'pictures': pictures, 'tolerance': pv.number(value.get('background_tolerance'), .01, .4, .06, 'fit.background_tolerance'),
           'steps': value.get('steps', STEPS[2]), 'keep': value.get('keep', []), 'shows': value.get('shows', 'head_and_hair' if headed else 'hair')}
    if type(out['steps']) is not int or not STEPS[0] <= out['steps'] <= STEPS[1]:
        raise CompareRefused('fit.steps', 'needs a whole number from %d to %d' % STEPS[:2])
    if not isinstance(out['keep'], list) or any(k not in names for k in out['keep']):
        raise CompareRefused('fit.keep', 'needs names of locks (a mirrored one is called <name>_m)')
    if out['shows'] not in ('hair', 'head_and_hair') or out['shows'] == 'head_and_hair' and not headed:
        raise CompareRefused('fit.shows', 'needs hair or head_and_hair, the second with head')
    colours = value.get('color', [])
    if not isinstance(colours, list) or len(colours) > 6 or 'color' in value and not colours or any(not isinstance(c, str) or not COLOUR.match(c) for c in colours):
        raise CompareRefused('fit.color', 'needs 1 to 6 colours such as "#6b3a22": the hair in light and in shade')
    out['color'] = [tuple(int(c[k:k + 2], 16) for k in (1, 3, 5)) for c in colours]
    out['color_tolerance'] = pv.number(value.get('color_tolerance'), .02, .5, .1, 'fit.color_tolerance')
    out['refine'] = value.get('refine', 3 if colours else 0)
    if type(out['refine']) is not int or not 0 <= out['refine'] <= 6:
        raise CompareRefused('fit.refine', 'needs a whole number from 0 to 6')
    for n, item in enumerate(out['pictures']):
        for name in item['views']:
            angles = pv.direction(name)
            if angles is None or angles[1]:
                raise CompareRefused('fit.pictures[%d].views' % n, 'takes views around the figure: front, left, back, right or turn<degrees>')
    return out


def schema(name):
    pictures = pv.request_schema()
    return {'type': 'object', 'required': ['pictures'], 'additionalProperties': False,
            'description': 'move the locks until the outline of the hair meets the drawn one; the paths then used come back in fit.locks', 'properties': {
                'pictures': dict(pictures['pictures'], description='PNG pictures of the figure with its hair, front, left, back, right or turn<degrees>; a front and a side view place the hair in depth too'),
                'background_tolerance': pictures['background_tolerance'],
                'shows': {'type': 'string', 'enum': ['head_and_hair', 'hair'], 'description': 'what the pictures show; head_and_hair (default with head): the same part of the figure as '
                          'head, so for pictures of the whole figure give head without box; hair: only the hair'},
                'steps': {'type': 'integer', 'minimum': STEPS[0], 'maximum': STEPS[1], 'default': STEPS[2], 'description': '0 only measures'},
                'color': {'type': 'array', 'minItems': 1, 'maxItems': 6, 'items': {'type': 'string', 'pattern': '^#[0-9a-fA-F]{6}$'}, 'description': 'colours of the drawn hair, in light and in shade, unlike skin and clothes: '
                          'then what lies in front of the face counts too, and refine is on'},
                'color_tolerance': {'type': 'number', 'minimum': .02, 'maximum': .5, 'default': .1},
                'refine': {'type': 'integer', 'minimum': 0, 'maximum': 6, 'description': 'rounds in which every lock alone is tried with another tip, middle, length and width and keeps what agrees better in all pictures; default 3 with color, else 0'},
                'keep': {'type': 'array', 'items': name, 'description': 'locks that stay as given, such as a parting or a strand that stands up'}}}


# ---- outlines -------------------------------------------------------------------------------------------------------

class Row(object):
    """One view: per row the ends of the hair in the drawing and in the model (view coordinates, metres)."""

    def __init__(self, fit, points, triangles, skin):
        """skin: so many triangles at the beginning are the head."""
        model = lm.Model(points, triangles)
        self.view, self.name, self.overlap = fit.view, fit.figure.name, 0.
        left, bottom, right, top = lm.bounds(model, self.view)
        w, h = fit.figure.width * fit.scale, fit.figure.height * fit.scale
        left, right, top, bottom = min(left, fit.x), max(right, fit.x + w), max(top, fit.y), min(bottom, fit.y - h)
        hair = [self.view.flat(points[v]) for t in triangles[skin:] for v in t]
        self.low, self.high = min(p[1] for p in hair), max(p[1] for p in hair)
        self.wide = max(p[0] for p in hair) - min(p[0] for p in hair)
        self.step = step = (self.high - self.low) / ROWS * 1.1
        middle = (self.high - self.low) * .05
        self.top, self.left = self.high + middle, left - 2 * step
        width = int((right - left) / step) + 5
        drawing = lm.Drawing(model, self.view, self.left, self.top, step, width, ROWS)
        drawn = fit.figure.bits(step / fit.scale, ((fit.x - self.left) / step, (self.top - fit.y) / step), width, ROWS)
        solid = pv._bits(drawing.face, width, ROWS)
        self.overlap = pv.overlap(drawn, solid)
        self.ends, self.off = [], [[], []]
        far, gaps = FAR * self.wide, []
        for r in range(ROWS):
            if not solid[r]:
                self.ends.append(None)
                for side in (0, 1):
                    self.off[side].append(None)
                continue
            first, last = width - solid[r].bit_length(), width - (solid[r] & -solid[r]).bit_length()
            self.ends.append((self.left + first * step, self.left + (last + 1) * step))
            there = (width - drawn[r].bit_length(), width - (drawn[r] & -drawn[r]).bit_length()) if drawn[r] else None
            for side, column in enumerate((first, last)):
                if there is None or drawing.face[r * width + column] < skin:
                    self.off[side].append(None)
                    continue
                off = (there[side] - column) * step
                self.off[side].append(off if abs(off) <= far else None)
                gaps.append(min(abs(off), far))
        self.gap = sum(gaps) / len(gaps) if gaps else None
        self.calm = [self._calmed(values) for values in self.off]

    @staticmethod
    def _calmed(values):
        """Averages over the neighbourhood; where little is known the difference fades to nothing."""
        reach = max(1, int(CALM * len(values)))
        for _ in range(2):
            total, count = [0.], [0]
            for v in values:
                total.append(total[-1] + (v or 0.))
                count.append(count[-1] + (v is not None))
            out = []
            for k in range(len(values)):
                a, b = max(0, k - reach), min(len(values), k + reach + 1)
                out.append((total[b] - total[a]) / (count[b] - count[a] + .15 * (b - a)))
            values = out
        return values

    def says(self, p):
        """How far p should move to the right of this view."""
        x, y, _ = self.view.flat(p)
        r = min(ROWS - 1, max(0, int((self.top - y) / self.step)))
        if self.ends[r] is None:
            return 0.
        left, right = self.ends[r]
        t = min(1., max(0., (x - left) / max(right - left, 1e-9)))
        return (1 - t) * self.calm[0][r] + t * self.calm[1][r]


def moved(path, rows):
    """The path after one step: least squares over what the views say, level only."""
    a = b = c = 0.
    for row in rows:
        x, _, z = row.view.right
        a, b, c = a + x * x, b + x * z, c + z * z
    a, c = a + .05, c + .05                 # a direction no view shows stays
    area, out = a * c - b * b, []
    length = [0.]
    for p, q in zip(path, path[1:]):
        length.append(length[-1] + math.dist(p, q))
    for p, along in zip(path, length):
        u = v = 0.
        for row in rows:
            said = row.says(p)
            u, v = u + said * row.view.right[0], v + said * row.view.right[2]
        share = GAIN * min(1., along / max(ROOT * length[-1], 1e-9))
        out.append((p[0] + share * (c * u - b * v) / area, p[1], p[2] + share * (a * v - b * u) / area))
    return out


def run(spec, locks, build, head, figures, whole=None):
    """(locks with their new paths, report).  build(locks) -> {'points', 'triangles'} of the hair; head: (points, triangles) or None."""
    skin_points, skin = head if head and spec['shows'] == 'head_and_hair' else ([], [])

    def look(locks):
        hair = build(locks)
        points, triangles = list(skin_points) + hair['points'], list(skin) + [tuple(len(skin_points) + v for v in t) for t in hair['triangles']]
        model = lm.Model(points, triangles)
        return [Row(pv.fit(f, model), points, triangles, len(skin)) for f in figures]
    rows = first = look(locks)
    score = lambda rows: sum(r.gap if r.gap is not None else FAR * r.wide for r in rows)
    best, step_used, now = (score(rows), locks, rows), 0, locks
    for step in range(spec['steps']):
        now = [lock if lock['name'] in spec['keep'] else dict(lock, path=moved(lock['path'], rows)) for lock in now]
        rows = look(now)
        if score(rows) < best[0]:
            best, step_used = (score(rows), now, rows), step + 1
    number = lambda v: None if v is None else round(v, 5)
    views = [{'view': a.name, 'overlap': [round(a.overlap, 4), round(b.overlap, 4)], 'mean_gap': [number(a.gap), number(b.gap)]} for a, b in zip(first, best[2])]
    report = {'views': views, 'steps_used': step_used, 'note': 'Each pair is before and after. mean_gap (metres) counts only rows whose outermost part is hair.'}
    if not spec['refine']:
        return best[1], report
    locks, report['refined'] = refined(spec, best[1], build, (skin_points, skin) if skin else None, figures, whole)
    return locks, report


def refined(spec, locks, build, head, figures, whole):
    """hair_refine.run on these pictures: (locks, report)."""
    import hair_refine as hr
    from hair_locks import smooth_path, tube
    from picture_trace import spaced
    hair = build(locks)
    start = len(head[0]) if head else 0
    model = lm.Model((list(head[0]) if head else []) + hair['points'], (list(head[1]) if head else []) + [tuple(start + v for v in t) for t in hair['triangles']])
    low, high = [min(p[k] for p in hair['points']) for k in range(3)], [max(p[k] for p in hair['points']) for k in range(3)]
    test = hr.near(spec['color'], spec['color_tolerance']) if spec['color'] else None
    sheets = [hr.Sheet(pv.fit(f, model), low, high, head, test) for f in figures]
    for sheet in sheets if whole['cap_mesh'] else ():                 # the layer over the skull has the colour of the hair
        sheet.base = hr._with(sheet.base, sheet.mask(*whole['cap_mesh']))
    blank = [s.name for s in sheets if not any(s.drawn)]
    if blank:
        raise CompareRefused('fit.color', 'no such colour is drawn in %s: pick it from the picture, or raise color_tolerance' % ', '.join(blank))
    tall = max(high[1] - low[1], 1e-6)

    def mesh_of(lock):
        points, _, triangles, _ = tube(lock, smooth_path(lock['path'], whole['segments'] + 1), whole['center'], whole['sides'], whole['segments'])
        return points, triangles
    locks, before, _, used = hr.run(locks, mesh_of, sheets, spec['keep'], spec['refine'], tall, spaced, smooth_path)
    # the reply speaks of the hair as it is written, after the head has pushed locks out
    hair, after, left = build(locks), [], []
    for sheet in sheets:
        rows = hr._with(sheet.base, sheet.mask(hair['points'], hair['triangles']))
        after.append(sheet.score(rows))
        left += hr.left_over(sheet, rows)
    left.sort(key=lambda p: -p['thickness'])
    return locks, {'by': 'color' if test else 'outline', 'rounds': used, 'hair_overlap': [{'view': s.name, 'before': round(a, 4), 'after': round(b, 4)} for s, a, b in zip(sheets, before, after)],
                   'not_met': left[:hr.LISTED], 'note': 'not_met: the thickest places where only the picture or only the model has hair; add, move or remove a lock there.'}


# ---- uv side by side ------------------------------------------------------------------------------------------------

def _shelves(sizes, scale, pad):
    places, x, y, high = [None] * len(sizes), pad, pad, 0.
    for k in sorted(range(len(sizes)), key=lambda k: (-sizes[k][1], k)):
        w, h = sizes[k][0] * scale + pad, sizes[k][1] * scale + pad
        if x + w > 1:
            x, y, high = pad, y + high, 0.
        if x + w > 1 or y + h > 1:
            return None
        places[k] = x, y
        x, high = x + w, max(high, h)
    return places


def packed(sizes, pad=.004):
    """(places, scale) of rectangles (width, height in metres) in the unit square, all at one scale as large as this order allows."""
    low, high = 0., 1. / max(max(s) for s in sizes)
    for _ in range(40):
        middle = (low + high) / 2.
        low, high = (middle, high) if _shelves(sizes, middle, pad) else (low, middle)
    return _shelves(sizes, low, pad), low
