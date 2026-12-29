"""section_loft: surfaces through a series of cross-sections, written as quads (.obj) and as a .glb.  No Houdini, no job budget.

Each part is a tube or an open sheet through sections given along a path: an oval or rounded box by its size, or a drawn
outline.  The surface passes through every section and runs smoothly between them.  Ends are open, flat, round or a point; a
thickness gives cloth its inner side.  The faces look outwards, which is checked on the finished mesh.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import uuid

import character_rig as cr
import compare_skinned as cs
import glb_io
import hair_fit
import picture_views as pv
from compare_skinned import CompareRefused
from hair_locks import _cross, _dot, _name, _sub, _unit, _whole

RECORD = 'LOFT.json'
MAX_PARTS, MAX_SECTIONS, MAX_OUTLINE, MAX_QUADS = 64, 64, 128, 60000
KEYS = {'parts', 'name', 'picture'}
SHAPE = {'at', 'width', 'depth', 'front', 'back', 'power', 'outline', 'turn', 'direction', 'crease'}
PART = {'name', 'sections', 'sides', 'rows', 'facing', 'direction', 'ends', 'round', 'thickness', 'open', 'straight', 'mirror', 'material'}
ENDS = ('flat', 'round', 'point', 'open')
SHARP = math.cos(math.radians(50.))


# ---- request ----------------------------------------------------------------------------------------------------------

def _section(item, where, sheet):
    if not isinstance(item, dict) or set(item) - SHAPE or 'at' not in item:
        raise CompareRefused(where, 'takes at [x, y, z]; width with depth (or front and back), or outline; optional power, turn, direction, crease')
    out = {'at': pv.vector(item['at'], 3, -1e4, 1e4, where + '.at'), 'turn': pv.number(item.get('turn'), -1080, 1080, 0., where + '.turn'),
           'direction': None, 'crease': item.get('crease', False)}
    if type(out['crease']) is not bool:
        raise CompareRefused(where + '.crease', 'needs true or false')
    if 'direction' in item:
        out['direction'] = _unit(pv.vector(item['direction'], 3, -1e4, 1e4, where + '.direction'))
        if out['direction'] is None:
            raise CompareRefused(where + '.direction', 'needs a direction, not [0, 0, 0]')
    if 'outline' in item:
        if set(item) & {'width', 'depth', 'front', 'back', 'power'}:
            raise CompareRefused(where, 'takes outline or width with depth, not both')
        points = item['outline']
        if not isinstance(points, list) or not (2 if sheet else 3) <= len(points) <= MAX_OUTLINE:
            raise CompareRefused(where + '.outline', 'needs %d to %d places [x, y]' % (2 if sheet else 3, MAX_OUTLINE))
        points = [pv.vector(p, 2, -1e4, 1e4, '%s.outline[%d]' % (where, k)) for k, p in enumerate(points)]
        if not sheet and math.dist(points[0], points[-1]) < 1e-9:
            points.pop()
        if any(math.dist(a, b) < 1e-9 for a, b in zip(points, points[1:])):
            raise CompareRefused(where + '.outline', 'two places in a row are the same')
        if not sheet:
            area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
            if abs(area) < 1e-12:
                raise CompareRefused(where + '.outline', 'encloses no area; a sheet needs open true on the part')
            points = points if area > 0 else points[::-1]
        out['outline'] = points
        return out
    if sheet:
        raise CompareRefused(where, 'needs outline: the line of the sheet from one edge to the other')
    if 'width' not in item or ('depth' in item) == ('front' in item or 'back' in item) or ('front' in item) != ('back' in item):
        raise CompareRefused(where, 'needs width and depth, or width with front and back')
    out['half'] = pv.number(item['width'], 1e-6, 1e4, None, where + '.width') / 2.
    if 'depth' in item:
        out['front'] = out['back'] = pv.number(item['depth'], 1e-6, 1e4, None, where + '.depth') / 2.
    else:
        out['front'], out['back'] = (pv.number(item[k], 1e-6, 1e4, None, '%s.%s' % (where, k)) for k in ('front', 'back'))
    out['power'] = pv.number(item.get('power'), .5, 20, 2., where + '.power')
    return out


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'parts' not in args:
        raise CompareRefused('', 'section_loft takes parts; optional name, picture')
    spec = {'parts': [], 'name': args.get('name', 'loft'), 'picture': args.get('picture', False)}
    if not isinstance(spec['name'], str) or not cr.NAME.match(spec['name']):
        raise CompareRefused('name', 'needs small letters, digits and _, starting with a letter')
    if type(spec['picture']) is not bool:
        raise CompareRefused('picture', 'needs true or false')
    parts, taken, quads = args['parts'], set(), 0
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise CompareRefused('parts', 'needs 1 to %d parts' % MAX_PARTS)
    for n, item in enumerate(parts):
        where = 'parts[%d]' % n
        if not isinstance(item, dict) or set(item) - PART or not {'name', 'sections'} <= set(item):
            raise CompareRefused(where, 'takes name and sections; optional ' + ', '.join(sorted(PART - {'name', 'sections'})))
        part = {'name': _name(item['name'], where + '.name', taken), 'sections': []}
        for key in ('open', 'straight', 'mirror'):
            part[key] = item.get(key, False)
            if type(part[key]) is not bool:
                raise CompareRefused('%s.%s' % (where, key), 'needs true or false')
        if part['mirror']:
            _name(item['name'] + '_m', where + '.name', taken)
        sections = item['sections']
        if not isinstance(sections, list) or not 2 <= len(sections) <= MAX_SECTIONS:
            raise CompareRefused(where + '.sections', 'needs 2 to %d sections' % MAX_SECTIONS)
        part['sections'] = [_section(s, '%s.sections[%d]' % (where, k), part['open']) for k, s in enumerate(sections)]
        for k, (a, b) in enumerate(zip(part['sections'], part['sections'][1:])):
            if math.dist(a['at'], b['at']) < 1e-7:
                raise CompareRefused('%s.sections[%d].at' % (where, k + 1), 'is the place of the section before it')
        part['sides'] = _whole(item.get('sides'), 3, 256, 16, where + '.sides')
        if not part['open'] and part['sides'] % 2:
            raise CompareRefused(where + '.sides', 'needs an even number, so that the ends close with quads')
        part['rows'] = _whole(item.get('rows'), 1, 512, max(len(sections) - 1, 12), where + '.rows')
        if part['rows'] < len(sections) - 1:
            raise CompareRefused(where + '.rows', 'needs at least %d, one row of faces between two sections' % (len(sections) - 1))
        part['facing'] = _unit(pv.vector(item.get('facing', [0, 0, 1]), 3, -1e4, 1e4, where + '.facing'))
        if part['facing'] is None:
            raise CompareRefused(where + '.facing', 'needs a direction, not [0, 0, 0]')
        part['direction'] = _unit(pv.vector(item['direction'], 3, -1e4, 1e4, where + '.direction')) if 'direction' in item else None
        if 'direction' in item and part['direction'] is None:
            raise CompareRefused(where + '.direction', 'needs a direction, not [0, 0, 0]')
        ends = item.get('ends', ['open', 'open'] if part['open'] else ['flat', 'flat'])
        if not isinstance(ends, list) or len(ends) != 2 or any(e not in ENDS for e in ends) or part['open'] and ends != ['open', 'open']:
            raise CompareRefused(where + '.ends', 'needs [first, last], each one of %s; a sheet (open true) has none' % ', '.join(ENDS))
        part['ends'] = ends
        part['round'] = pv.number(item.get('round'), .01, 10, 1., where + '.round')
        part['thickness'] = pv.number(item.get('thickness'), 0, 1e3, 0., where + '.thickness')
        if part['thickness'] and not part['open'] and 'open' not in ends:
            raise CompareRefused(where + '.thickness', 'needs an open end: nobody sees the inside of a closed part')
        part['material'] = cr._material(item.get('material', {}), where + '.material')
        spec['parts'].append(part)
        quads += (part['sides'] * (part['rows'] + 10)) * (2 if part['thickness'] else 1) * (2 if part['mirror'] else 1)
    if quads > MAX_QUADS:
        raise CompareRefused('parts', 'about %d faces are more than %d: lower sides or rows, or send the parts in two calls' % (quads, MAX_QUADS))
    return spec


def tool_schema():
    vec = lambda n, text: {'type': 'array', 'items': {'type': 'number'}, 'minItems': n, 'maxItems': n, 'description': text}
    size = lambda text: {'type': 'number', 'exclusiveMinimum': 0, 'description': text}
    flag = lambda text: {'type': 'boolean', 'default': False, 'description': text}
    name = {'type': 'string', 'pattern': cr.NAME.pattern.replace(r'\Z', '$')}
    section = {'type': 'object', 'required': ['at'], 'additionalProperties': False, 'properties': {
        'at': vec(3, 'middle of the section, metres; the middles make the path'), 'width': size('metres across (x of the section)'),
        'depth': size('metres from back to front (y of the section)'), 'front': size('metres from the middle to the front, with back instead of depth'), 'back': size('metres from the middle to the back'),
        'power': {'type': 'number', 'minimum': .5, 'maximum': 20, 'default': 2, 'description': '2 oval, 4 rounded box, 10 almost a box, 1 diamond'},
        'outline': {'type': 'array', 'items': vec(2, '[x, y]'), 'minItems': 2, 'maxItems': MAX_OUTLINE,
                    'description': 'a drawn section instead of width and depth: places [x, y] in metres from at, a smooth curve runs through them; for a sheet from edge to edge'},
        'turn': {'type': 'number', 'minimum': -1080, 'maximum': 1080, 'default': 0, 'description': 'degrees around the path'},
        'direction': vec(3, 'which way the section looks; default along the path. Give it where a cut must stay level'),
        'crease': flag('the surface may bend sharply here')}}
    part = {'type': 'object', 'required': ['name', 'sections'], 'additionalProperties': False, 'properties': {
        'name': name, 'sections': {'type': 'array', 'items': section, 'minItems': 2, 'maxItems': MAX_SECTIONS, 'description': 'in order along the path; the surface passes through each'},
        'sides': {'type': 'integer', 'minimum': 3, 'maximum': 256, 'default': 16, 'description': 'faces around (even), or across a sheet'},
        'rows': {'type': 'integer', 'minimum': 1, 'maximum': 512, 'description': 'faces along the path in all; default 12 or one per gap'},
        'facing': dict(vec(3, 'where y of the sections (the front) points; x is path direction x front, so with a path upwards and front +z it is +x'), default=[0, 0, 1]),
        'direction': vec(3, 'all sections look this way instead of along the path: [0, 1, 0] keeps them level (torso, skirt, bottle), so a bent path cannot fold them into each other'),
        'ends': {'type': 'array', 'items': {'type': 'string', 'enum': list(ENDS)}, 'minItems': 2, 'maxItems': 2, 'default': ['flat', 'flat'], 'description': '[first, last]'},
        'round': {'type': 'number', 'minimum': .01, 'maximum': 10, 'default': 1, 'description': 'height of round and point ends, as a share of the smaller half size of the section'},
        'thickness': {'type': 'number', 'minimum': 0, 'default': 0, 'description': 'metres inwards; gives an open tube or a sheet two sides and rims'},
        'open': flag('a sheet: the outlines are open lines (petal, wing, cape, collar)'), 'straight': flag('straight between sections instead of smooth'),
        'mirror': flag('also make it on the other side (x to -x), called <name>_m'), 'material': cr.tool_schema()['properties']['parts']['items']['properties']['material']}}
    return {'type': 'object', 'required': ['parts'], 'additionalProperties': False, 'properties': {
        'parts': {'type': 'array', 'items': part, 'minItems': 1, 'maxItems': MAX_PARTS},
        'name': dict(name, default='loft', description='file name without ending'),
        'picture': flag('add a picture from the front, the side and above')}}


# ---- sections -----------------------------------------------------------------------------------------------------------

def _along(line, count, closed):
    """count places evenly spaced by length on a line of places (closed: the way back to the first one counts)."""
    line = line + line[:1] if closed else line
    steps = [0.]
    for a, b in zip(line, line[1:]):
        steps.append(steps[-1] + math.dist(a, b))
    out, k = [], 0
    for i in range(count):
        s = steps[-1] * i / (count if closed else count - 1)
        while k < len(line) - 2 and steps[k + 1] < s:
            k += 1
        t = (s - steps[k]) / max(steps[k + 1] - steps[k], 1e-30)
        out.append(tuple(a + min(1., t) * (b - a) for a, b in zip(line[k], line[k + 1])))
    return out


def _smooth(points, closed, fine=12):
    """A curve through places (centripetal, so it makes no loops)."""
    if len(points) < 3:
        return list(points)
    ends = [points[-1]] + points + points[:2] if closed else [tuple(2 * a - b for a, b in zip(points[0], points[1]))] + points + [
        tuple(2 * a - b for a, b in zip(points[-1], points[-2]))]
    out = []
    for p, a, b, q in zip(ends, ends[1:], ends[2:], ends[3:]):
        out += [_curve(p, a, b, q, k / float(fine)) for k in range(fine)]
    return out if closed else out + [points[-1]]


def _curve(p, a, b, q, t):
    d1, d2, d3 = (max(math.sqrt(math.dist(u, v)), 1e-9) for u, v in ((p, a), (a, b), (b, q)))
    out = []
    for i in range(len(a)):
        m1 = (a[i] - p[i]) / d1 - (b[i] - p[i]) / (d1 + d2) + (b[i] - a[i]) / d2
        m2 = (b[i] - a[i]) / d2 - (q[i] - a[i]) / (d2 + d3) + (q[i] - b[i]) / d3
        m1, m2, c = m1 * d2, m2 * d2, a[i] - b[i]
        out.append(((2 * c + m1 + m2) * t + (-3 * c - 2 * m1 - m2)) * t * t + m1 * t + a[i])
    return tuple(out)


def outline(section, sides, sheet):
    """The places of a section in its own plane: around from the middle of the front, or across a sheet."""
    if 'outline' in section:
        line = _smooth(section['outline'], not sheet)
        if sheet:
            return _along(line, sides + 1, False)
        middle = [(min(p[k] for p in line) + max(p[k] for p in line)) / 2. for k in (0, 1)]
        best = None
        for k, (a, b) in enumerate(zip(line, line[1:] + line[:1])):   # where the line crosses the middle of the front
            if (a[0] - middle[0]) * (b[0] - middle[0]) <= 0 and a[0] != b[0]:
                t = (middle[0] - a[0]) / (b[0] - a[0])
                y = a[1] + t * (b[1] - a[1])
                if best is None or y > best[0]:
                    best = y, k, (middle[0], y)
        if best is None:
            return _along(line, sides, True)
        k = best[1]
        return _along([best[2]] + [p for p in line[k + 1:] + line[:k + 1] if math.dist(p, best[2]) > 1e-9], sides, True)
    line = []
    for k in range(256):
        angle = math.pi / 2 + 2 * math.pi * k / 256
        c, s = math.cos(angle), math.sin(angle)
        c, s = (math.copysign(abs(v) ** (2. / section['power']), v) if abs(v) > 1e-12 else 0. for v in (c, s))
        line.append((section['half'] * c, (section['front'] if s > 0 else section['back']) * s))
    return _along(line, sides, True)


def _slopes(x, y):
    """Slopes of a curve through (x, y) that never swings past its places."""
    step = [(b - a) / (q - p) for a, b, p, q in zip(y, y[1:], x, x[1:])]
    if len(step) == 1:
        return [step[0], step[0]]
    out = [0.] * len(x)
    for k in range(1, len(x) - 1):
        if step[k - 1] * step[k] > 0:
            a, b = x[k] - x[k - 1], x[k + 1] - x[k]
            out[k] = 3 * (a + b) / ((2 * b + a) / step[k - 1] + (b + 2 * a) / step[k])
    for k, near, far, a, b in ((0, step[0], step[1], x[1] - x[0], x[2] - x[1]), (-1, step[-1], step[-2], x[-1] - x[-2], x[-2] - x[-3])):
        slope = ((2 * a + b) * near - a * far) / (a + b)
        out[k] = 0. if slope * near <= 0 else 3 * near if near * far <= 0 and abs(slope) > 3 * abs(near) else slope
    return out


def _between(x, rows, t, slopes):
    """Values at t of many curves at once: rows[k] holds the values at x[k]."""
    k = max(0, min(len(x) - 2, next((i for i in range(len(x) - 1) if t <= x[i + 1]), len(x) - 2)))
    h = x[k + 1] - x[k]
    s = (t - x[k]) / h
    if slopes is None:
        return [a + s * (b - a) for a, b in zip(rows[k], rows[k + 1])]
    a, b, c, d = 2 * s ** 3 - 3 * s * s + 1, (s ** 3 - 2 * s * s + s) * h, 3 * s * s - 2 * s ** 3, (s ** 3 - s * s) * h
    return [a * p + b * m + c * q + d * n for p, m, q, n in zip(rows[k], slopes[k], rows[k + 1], slopes[k + 1])]


def rings(part):
    """(rings of places, the path direction of each, number of the ring of each section)"""
    sections, sheet, straight = part['sections'], part['open'], part['straight']
    flat = [outline(s, part['sides'], sheet) for s in sections]
    centres = [s['at'] for s in sections]
    lengths = [math.dist(a, b) for a, b in zip(centres, centres[1:])]
    x = [0.]
    for l in lengths:
        x.append(x[-1] + l)
    # faces along: every gap gets one, the others go to the longest steps
    counts = [1] * len(lengths)
    for _ in range(part['rows'] - len(counts)):
        counts[max(range(len(counts)), key=lambda k: lengths[k] / counts[k])] += 1
    pieces, first = [], 0                       # between creases
    for k in range(1, len(sections)):
        if sections[k]['crease'] or k == len(sections) - 1:
            pieces.append((first, k))
            first = k
    places, values, marks = [], [], [0]
    for low, high in pieces:
        xs = x[low:high + 1]
        rows = [[c for p in flat[k] for c in p] + [sections[k]['turn']] for k in range(low, high + 1)]
        slopes = None if straight else list(zip(*[_slopes(xs, column) for column in zip(*rows)]))
        middle = centres[low:high + 1]
        ends = [tuple(2 * a - b for a, b in zip(middle[0], middle[1]))] + middle + [tuple(2 * a - b for a, b in zip(middle[-1], middle[-2]))]
        for k in range(low, high):
            for i in range(counts[k]):
                if places and k == low and i == 0:
                    continue                    # the ring at a crease belongs to both pieces
                t = i / float(counts[k])
                places.append(tuple(a + t * (b - a) for a, b in zip(centres[k], centres[k + 1])) if straight else _curve(*ends[k - low:k - low + 4], t))
                values.append(_between(xs, rows, x[k] + t * lengths[k], slopes))
            marks.append(marks[-1] + counts[k])
        places.append(tuple(centres[high]))
        values.append(rows[-1])
    along = []
    for k in range(len(places)):
        a, b = places[max(k - 1, 0)], places[min(k + 1, len(places) - 1)]
        along.append(_unit(_sub(b, a)) or (0., 1., 0.))
    ways = [s['direction'] or part['direction'] for s in sections]
    for n, (low, high) in enumerate(zip(marks, marks[1:])):   # a given direction holds at its section and fades out to the next one
        a, b = ways[n], ways[n + 1]
        for k in range(low + (n > 0), high + 1):
            t = (k - low) / float(high - low)
            t = t * t * (3 - 2 * t)
            turned = lambda w: along[k] if w is None else w if _dot(w, along[k]) >= 0 else tuple(-v for v in w)
            along[k] = _unit(tuple((1 - t) * u + t * v for u, v in zip(turned(a), turned(b)))) or along[k]
    out, before = [], None
    for place, value, way in zip(places, values, along):
        level = lambda v: tuple(a - _dot(v, way) * b for a, b in zip(v, way))
        front = level(part['facing'])
        strong = math.sqrt(_dot(front, front))
        if strong < .3:                         # the path runs where the front points: keep turning with it instead
            kept = level(before) if before else level((0., 1., 0.)) if abs(way[1]) < .9 else level((0., 0., -1.) if way[1] > 0 else (0., 0., 1.))
            share = strong / .3
            front = tuple(share * a + (1 - share) * b for a, b in zip(front, _unit(kept) or kept)) if before is None or _dot(front, kept) > 0 else kept
        front = _unit(front) or _unit(level((1., 0., 0.))) or (0., 0., 1.)
        before, side = front, _cross(way, front)
        c, s = math.cos(math.radians(value[-1])), math.sin(math.radians(value[-1]))
        out.append([tuple(place[a] + (c * u - s * v) * side[a] + (s * u + c * v) * front[a] for a in range(3)) for u, v in zip(value[:-1:2], value[1:-1:2])])
    return out, along, marks


# ---- the mesh ------------------------------------------------------------------------------------------------------------

class Mesh(object):
    def __init__(self):
        self.points, self.uv, self.faces = [], [], []     # faces [(point, uv), ...]

    def add(self, points):
        first = len(self.points)
        self.points += [tuple(p) for p in points]
        return list(range(first, len(self.points)))

    def face(self, corners):
        kept = [c for k, c in enumerate(corners) if c[0] != corners[k - 1][0]]
        if len(kept) > 2:
            self.faces.append(kept)


def _end(mesh, ring, points, way, kind, height, spread, at_start, v0, sides):
    """Closes a tube: ring are its point numbers, way points outwards."""
    centre = tuple(sum(p[k] for p in points) / len(points) for k in range(3))
    rows, levels = [ring], []
    if kind == 'point':
        tip = mesh.add([tuple(c + height * w for c, w in zip(centre, way))])[0]
        for i in range(sides):
            a, b = ring[i], ring[(i + 1) % sides]
            corners = [(a, (i / sides, v0)), (b, ((i + 1.) / sides, v0)), (tip, ((i + .5) / sides, v0 + spread))]
            mesh.face(corners[::-1] if at_start else corners)
        return
    if kind == 'round':
        steps = 4
        for k in range(1, steps):
            angle = .5 * math.pi * k / steps
            levels.append((math.cos(angle), math.sin(angle)))
        for scale, up in levels:
            rows.append(mesh.add([tuple(c + scale * (p - c) + height * up * w for p, c, w in zip(q, centre, way)) for q in points]))
        for n, (low, high) in enumerate(zip(rows, rows[1:])):
            for i in range(sides):
                j = (i + 1) % sides
                v = [v0 + spread * (n + s) / steps for s in (0, 1)]
                corners = [(low[i], (i / sides, v[0])), (low[j], ((i + 1.) / sides, v[0])), (high[j], ((i + 1.) / sides, v[1])), (high[i], (i / sides, v[1]))]
                mesh.face(corners[::-1] if at_start else corners)
    last = rows[-1]
    shape = [mesh.points[n] for n in last]
    side = _unit(_sub(shape[0], shape[sides // 2])) or (1., 0., 0.)
    other = _cross(way, side)
    size = max(max(abs(_dot(_sub(p, centre), d)) for p in shape) for d in (side, other)) or 1.
    place = lambda n: (.5 + .5 * _dot(_sub(mesh.points[n], centre), side) / size, .5 + .5 * _dot(_sub(mesh.points[n], centre), other) / size)
    for i in range(sides // 2):                 # strips of quads across; the first and the last are triangles or quads
        corners = [last[i], last[i + 1], last[sides - 1 - i], last[(sides - i) % sides]]
        corners = [(n, ('cap', at_start) + place(n)) for n in corners]
        mesh.face(corners[::-1] if at_start else corners)


def build(part):
    """(Mesh, notes about sections that cut into each other)"""
    circles, along, marks = rings(part)
    sides, sheet, mesh = part['sides'], part['open'], Mesh()
    numbers = [mesh.add(c) for c in circles]
    notes, crossed = [], set()
    for k in range(len(circles) - 1):
        way = _unit(tuple(a + b for a, b in zip(along[k], along[k + 1]))) or along[k]
        if any(_dot(_sub(q, p), way) <= 0 for p, q in zip(circles[k], circles[k + 1])):
            crossed.add(max(i for i, m in enumerate(marks[:-1]) if m <= k))
    if crossed:
        notes.append('%s: the surface folds back between sections %s: the path bends more sharply than the sections are wide; give the part or these sections a '
                     'direction, or use larger steps' % (part['name'], ', '.join('%d and %d' % (n, n + 1) for n in sorted(crossed))))
    lengths = [0.]
    for a, b in zip(circles, circles[1:]):
        lengths.append(lengths[-1] + sum(math.dist(p, q) for p, q in zip(a, b)) / len(a))
    total = lengths[-1] or 1.
    for k in range(len(circles) - 1):
        v = [lengths[k] / total, lengths[k + 1] / total]
        for i in range(sides):
            j = i + 1 if sheet else (i + 1) % sides
            a, b = numbers[k], numbers[k + 1]
            mesh.face([(a[i], (i / sides, v[0])), (a[j], ((i + 1.) / sides, v[0])), (b[j], ((i + 1.) / sides, v[1])), (b[i], (i / sides, v[1]))])
    if part['thickness']:
        _shell(mesh, part, numbers, sheet)
    size = lambda c: min(math.dist(c[k], c[k + sides // 2]) for k in range(sides // 2)) / 2.
    for number, (k, sign, kind) in enumerate(((0, -1, part['ends'][0]), (-1, 1, part['ends'][1]))):
        if kind != 'open':
            height = part['round'] * size(circles[k])
            _end(mesh, numbers[k], circles[k], tuple(sign * c for c in along[k]), kind, height, sign * height / total, number == 0, float(number), sides)
    if not sheet and 'open' not in part['ends'] and volume(mesh) < 0:
        mesh.faces = [f[::-1] for f in mesh.faces]
    return mesh, notes


def _shell(mesh, part, numbers, sheet):
    """The inner side, thickness away, and the rims at open ends."""
    outer, sides = list(mesh.faces), part['sides']
    total = {}
    for face in outer:
        n = _newell([mesh.points[c[0]] for c in face])
        for c in face:
            row = total.setdefault(c[0], [0., 0., 0.])
            for a in range(3):
                row[a] += n[a]
    inner = [mesh.add([tuple(c - part['thickness'] * n for c, n in zip(mesh.points[p], _unit(total[p]) or (0., 0., 0.))) for p in row]) for row in numbers]
    twin = dict((a, b) for p, q in zip(numbers, inner) for a, b in zip(p, q))
    for face in outer:
        mesh.face([(twin[c], (1. + u, v)) for c, (u, v) in face[::-1]])   # beside the outer side in the uv
    rims = []
    count = len(numbers[0])
    for number, k, turned in ((0, 0, True), (1, -1, False)):
        if part['ends'][number] == 'open':
            rims.append(([numbers[k][i % count] for i in range(count + (not sheet))], turned))
        else:                                   # the inner side needs an end too
            ring = [inner[k][i] for i in range(sides)]
            for i in range(sides // 2):
                corners = [ring[i], ring[i + 1], ring[sides - 1 - i], ring[(sides - i) % sides]]
                corners = [(n, ('cap', 2 + number, i / sides, 0.)) for n in corners]
                mesh.face(corners if number == 0 else corners[::-1])
    if sheet:
        rims += [([row[0] for row in numbers], False), ([row[-1] for row in numbers], True)]
    for line, turned in rims:
        for n, (a, b) in enumerate(zip(line, line[1:])):
            u = n / float(len(line) - 1)
            corners = [(a, ('rim', u, 0.)), (b, ('rim', u, 0.)), (twin[b], ('rim', u, 1.)), (twin[a], ('rim', u, 1.))]
            mesh.face(corners[::-1] if turned else corners)


def _newell(points):
    n = [0., 0., 0.]
    for (ax, ay, az), (bx, by, bz) in zip(points, points[1:] + points[:1]):
        n[0] += (ay - by) * (az + bz)
        n[1] += (az - bz) * (ax + bx)
        n[2] += (ax - bx) * (ay + by)
    return n


def volume(mesh):
    out = 0.
    for face in mesh.faces:
        a = mesh.points[face[0][0]]
        for p, q in zip(face[1:], face[2:]):
            out += _dot(a, _cross(mesh.points[p[0]], mesh.points[q[0]])) / 6.
    return out


def state(mesh):
    """{'closed', 'wrong_edges'}: an edge belongs to one face each way in a closed mesh; wrong edges are run through twice the same way."""
    seen = {}
    for face in mesh.faces:
        for a, b in zip(face, face[1:] + face[:1]):
            seen[(a[0], b[0])] = seen.get((a[0], b[0]), 0) + 1
    return {'closed': all((b, a) in seen for a, b in seen), 'wrong_edges': sum(n > 1 for n in seen.values())}


# ---- files ---------------------------------------------------------------------------------------------------------------

def _corners(mesh, area):
    """Uv of every corner inside area (x, y, width, height of the part's place in the picture)."""
    x, y, w, h = area
    out = []
    for face in mesh.faces:
        row = []
        for _, uv in face:
            if uv[0] == 'cap':                  # small squares below the sides
                n = float(uv[1])
                u, v = (n + .04 + .92 * uv[2]) / 4., .15 * (.05 + .9 * uv[3])
            elif uv[0] == 'rim':
                u, v = uv[1], .155 + .01 * uv[2]
            else:
                u, v = uv[0] / mesh.wide, .18 + .8 * (.1 + .8 * uv[1])
            row.append((x + w * min(1., max(0., u)), y + h * min(1., max(0., v))))
        out.append(row)
    return out


def _render(mesh, uv):
    """(points, normals, uv, triangles) for the .glb: corners are shared where neither uv nor a sharp edge parts them."""
    normals = [_unit(_newell([mesh.points[c[0]] for c in f])) or (0., 0., 1.) for f in mesh.faces]
    around = {}
    for n, face in enumerate(mesh.faces):
        for c in face:
            around.setdefault(c[0], []).append(n)
    areas = [_newell([mesh.points[c[0]] for c in f]) for f in mesh.faces]
    known, points, out, places, triangles = {}, [], [], [], []
    for n, face in enumerate(mesh.faces):
        row = []
        for (p, _), place in zip(face, uv[n]):
            same = [m for m in around[p] if _dot(normals[m], normals[n]) > SHARP]
            normal = _unit([sum(areas[m][a] for m in same) for a in range(3)]) or normals[n]
            key = (p, tuple(round(v, 6) for v in place), tuple(round(v, 4) for v in normal))
            if key not in known:
                known[key] = len(points)
                points.append(mesh.points[p])
                out += [float(v) for v in normal]
                places.append(place)
            row.append(known[key])
        triangles += [(row[0], a, b) for a, b in zip(row[1:], row[2:])]
    return points, out, places, triangles


def obj_text(items):
    """[(name, Mesh, uv)] as .obj with quads, uv and a group per part."""
    lines, first, texture = ['# section_loft'], 1, 1
    for name, mesh, uv in items:
        lines.append('g ' + name)
        lines += ['v %.9g %.9g %.9g' % p for p in mesh.points]
        lines += ['vt %.6f %.6f' % c for row in uv for c in row]
        for face, row in zip(mesh.faces, uv):
            lines.append('f ' + ' '.join('%d/%d' % (first + c[0], texture + k) for k, c in enumerate(face)))
            texture += len(row)
        first += len(mesh.points)
    return '\n'.join(lines) + '\n'


def _mirrored(mesh):
    out = Mesh()
    out.points = [(-x, y, z) for x, y, z in mesh.points]
    out.faces = [f[::-1] for f in mesh.faces]
    return out


def picture(points, triangles):
    """PNG from the front, the left and above."""
    import look_mesh as lm
    from picture_compare import _beside, encode
    model, blocks = lm.Model(points, triangles), []
    views = [lm.View(*v) for v in ((0, 0), (90, 0), (0, 89))]
    areas = [lm.bounds(model, view) for view in views]
    step = max(max(right - left, top - bottom) for left, bottom, right, top in areas) / 480. or 1e-9      # one scale for all
    height = int(max(top - bottom for _, bottom, _, top in areas) / step) + 18
    for view, (left, bottom, right, top) in zip(views, areas):
        width = int((right - left) / step) + 18
        values = lm.colours(lm.Drawing(model, view, left - 8 * step, top + 8 * step, step, width, height), .7)
        blocks.append([b''.join(bytes(p) if p else b'\xff\xff\xff' for p in values[k:k + width]) for k in range(0, len(values), width)])
    rows = _beside(blocks)
    return encode(len(rows[0]) // 3, rows)


def run(args, runs, import_folder=None):
    """The section_loft reply (CompareRefused for a refused request)."""
    spec, warnings, images = validate(args), [], cr.Images()
    items, materials, sizes, listed = [], [], [], []
    for part in spec['parts']:
        mesh, notes = build(part)
        warnings += notes
        mesh.wide = 2. if part['thickness'] else 1.
        found = state(mesh)
        if found['wrong_edges']:
            raise ValueError('part %s was not built as one clean surface' % part['name'])
        circles = [mesh.points[k:k + part['sides']] for k in range(0, (part['rows'] + 1) * (part['sides'] + part['open']), part['sides'] + part['open'])]
        girth = max(sum(math.dist(a, b) for a, b in zip(c, c[1:])) for c in circles) * mesh.wide
        height = sum(math.dist(a[0], b[0]) for a, b in zip(circles, circles[1:])) * 1.4
        material = cr._given_material(part, 'parts[%d]' % len(materials), images, runs, import_folder)
        if part['open'] and not part['thickness'] and 'double_sided' not in part['material']:
            material['double_sided'] = True
        for name, one in [(part['name'], mesh)] + ([(part['name'] + '_m', _mirrored(mesh))] if part['mirror'] else []):
            one.wide = mesh.wide
            items.append((name, one, len(materials)))
            sizes.append((max(girth, 1e-6), max(height, 1e-6)))
            low, high = ([f(p[k] for p in one.points) for k in range(3)] for f in (min, max))
            entry = {'name': name, 'points': len(one.points), 'faces': len(one.faces), 'quads': sum(len(f) == 4 for f in one.faces), 'closed': found['closed'],
                     'low': [round(v, 4) for v in low], 'high': [round(v, 4) for v in high]}
            if found['closed']:
                entry['volume'] = round(volume(one), 9)
            listed.append(entry)
        materials.append(material)
    corners, scale = hair_fit.packed(sizes)
    uvs = [_corners(mesh, (corner[0], corner[1], size[0] * scale, size[1] * scale)) for (_, mesh, _), corner, size in zip(items, corners, sizes)]
    meshes, everything, triangles = [], [], []
    for (name, mesh, material), uv in zip(items, uvs):
        P, N, U, T = _render(mesh, uv)
        triangles += [tuple(len(everything) + v for v in t) for t in T]
        everything += P
        meshes.append({'name': name, 'world': None, 'skinned': False, 'positions': [float(v) for p in P for v in p], 'normals': N, 'uvs': [float(v) for p in U for v in p],
                       'primitives': [{'indices': [v for t in T for v in t], 'material': material}], 'joints': None, 'weights': None, 'targets': []})
    data = glb_io.write_glb({'joints': [], 'meshes': meshes, 'materials': materials, 'images': images.items})
    if len(data) > cs.MAX_BYTES:
        raise CompareRefused('parts', 'the file would be larger than %d bytes' % cs.MAX_BYTES)
    read = cs.read_skinned(data, triangles=True)
    if any(len(read['meshes'][m['name']]['triangles']) != len(m['primitives'][0]['indices']) for m in meshes):
        raise ValueError('the written file does not hold the expected faces')
    text = obj_text([(name, mesh, uv) for (name, mesh, _), uv in zip(items, uvs)]).encode('ascii')
    job, files = uuid.uuid4().hex, []
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    points = sum(e['points'] for e in listed)
    for name, blob in ((spec['name'] + '.glb', data), (spec['name'] + '.obj', text)):
        with open(os.path.join(folder, name), 'xb') as out:
            out.write(blob)
        files.append({'file': name, 'sha256': hashlib.sha256(blob).hexdigest(), 'bytes': len(blob)})
    files[1]['points'] = points
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump(dict(files[0], files=files, request=args), out, indent=2)
    from file_export import deliver_exports
    reply = {'job': job, 'files': files, 'parts': listed, 'points': points, 'warnings': warnings, 'started_houdini': False,
             'use': 'the .glb {"job", "sha256"} is a model for picture_compare and review_open and a part for character_rig; the .obj keeps the quads: node job_output '
                    '{job, sha256, format "obj", max_points %d} of sop_graph_job, with a primitive group per part. To change a part send the call again with other sections.' % points}
    if spec['picture']:
        reply['_picture'] = picture(everything, triangles)
    if deliver_exports(os.path.join(runs, job), job, folder='export'):
        reply['delivered_to_export_folder'] = True
    return reply
