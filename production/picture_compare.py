"""picture_compare: a model beside reference pictures of it, view by view.  No Houdini, no job budget.

Each picture is laid over the model seen from the same direction (picture_views.py).  The reply names the places where
the outlines differ, how thick the difference is and where that is on the model, and places whose colour differs; on request
how much is seen of parts, how far marked places are off (picture_marks.py), and an image with picture, model and difference
side by side, or one place from near by.  Python 3 (parent).
"""
import hashlib
import math
import os
import struct
import zlib

import look_mesh
import picture_marks as marks
import picture_views as pv
from compare_skinned import CompareRefused

ROWS = 300            # pixels over the height of the model while outlines and colours are compared
PANEL = 400           # height of one figure in the reply's image
CLOSE = 480           # side of a close-up panel
SHOWN = 4
LISTED = 6            # places listed per view
CELL = 10             # pixels: colours are compared as means of such squares
LIGHT = .35           # how much faces turned away are darkened in the image
WHITE, GRID, HALF = (255, 255, 255), (208, 214, 224), (150, 160, 180)
PICTURE_ONLY, MODEL_ONLY, BOTH = (226, 60, 50), (40, 100, 230), (205, 205, 205)
KEYS = {'model', 'pictures', 'tolerance', 'colour_tolerance', 'background_tolerance', 'show', 'close_up', 'parts', 'landmarks'}


# ---- request --------------------------------------------------------------------------------------------------------

def close_request(value, names, where='close_up'):
    if not isinstance(value, dict) or set(value) != {'view', 'center', 'size'}:
        raise CompareRefused(where, 'needs {"view", "center": [x, y, z], "size"} in metres')
    if value['view'] not in names:
        raise CompareRefused(where + '.view', 'needs a view of pictures: ' + ', '.join(names))
    size = pv.number(value['size'], 1e-4, 1e4, None, where + '.size')
    if size is None:
        raise CompareRefused(where + '.size', 'needs the side of the square to show, in metres')
    return {'view': value['view'], 'center': pv.vector(value['center'], 3, -1e6, 1e6, where + '.center'), 'size': size}


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or not {'model', 'pictures'} <= set(args):
        raise CompareRefused('', 'picture_compare takes model and pictures; optional ' + ', '.join(sorted(KEYS - {'model', 'pictures'})))
    spec = {'model': pv.model_request(args['model']), 'pictures': pv.pictures_request(args['pictures']),
            'tolerance': pv.number(args.get('tolerance'), .001, .2, .01, 'tolerance'),
            'colour_tolerance': pv.number(args.get('colour_tolerance'), .02, 1, .15, 'colour_tolerance'),
            'background_tolerance': pv.number(args.get('background_tolerance'), .01, .4, .06, 'background_tolerance'), 'show': [], 'close_up': None, 'parts': [], 'landmarks': []}
    names = [v for p in spec['pictures'] for v in p['views']]
    if 'show' in args:
        show = args['show']
        if not isinstance(show, list) or len(show) > SHOWN or any(v not in names for v in show) or len(set(show)) != len(show):
            raise CompareRefused('show', 'needs up to %d different views of pictures: %s' % (SHOWN, ', '.join(names)))
        spec['show'] = show
    if 'parts' in args:
        spec['parts'] = marks.parts_request(args['parts'], names)
    if 'landmarks' in args:
        spec['landmarks'] = marks.landmarks_request(args['landmarks'], names)
    if 'close_up' in args:
        spec['close_up'] = close_request(args['close_up'], names)
    return spec


def close_schema():
    return {'type': 'object', 'required': ['view', 'center', 'size'], 'additionalProperties': False,
            'description': 'look at one place in one view instead: picture, model and difference of a square with side size (metres) around center '
                           '(a place on the model, such as at of a difference), with a line every tenth of the side',
            'properties': {'view': {'type': 'string', 'maxLength': 24}, 'center': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3},
                           'size': {'type': 'number', 'minimum': 1e-4, 'maximum': 1e4}}}


def tool_schema():
    props = pv.request_schema()
    props.update(
        tolerance={'type': 'number', 'minimum': .001, 'maximum': .2, 'default': .01,
                   'description': 'outline differences thinner than this share of the model height are left out (0.01: 1.7 cm on 1.7 m)'},
        colour_tolerance={'type': 'number', 'minimum': .02, 'maximum': 1, 'default': .15, 'description': 'colour differences below this share are left out'},
        show={'type': 'array', 'items': {'type': 'string', 'maxLength': 24}, 'maxItems': SHOWN,
              'description': 'views to see as an image (picture, model, difference), up to %d. Without it the reply holds numbers only: look at one place with close_up, or at the views that differ' % SHOWN},
        close_up=close_schema(), **marks.schemas())
    return {'type': 'object', 'required': ['model', 'pictures'], 'additionalProperties': False, 'properties': props}


# ---- outlines -------------------------------------------------------------------------------------------------------

def _shrunk(rows, width):
    """Without the outermost pixels of every region."""
    full = (1 << width) - 1
    out = []
    for y, row in enumerate(rows):
        above, below = rows[y - 1] if y else 0, rows[y + 1] if y + 1 < len(rows) else 0
        out.append(row & (row << 1) & (row >> 1) & above & below & full)
    return out


def _rows(bits, width):
    table = {48: 0, 49: 1}
    return [format(row, '0%db' % width).translate(table).encode('latin-1') for row in bits]


def _thick(bits, width):
    """[(thickness in pixels, area in pixels, (row, column) of its thickest place)] of the regions, thickest first."""
    level, peak, rest = 0, {}, bits
    while any(rest):
        level += 1
        for y, row in enumerate(_rows(rest, width)):
            x = row.find(1)
            while x >= 0:
                peak[y, x] = level
                x = row.find(1, x + 1)
        rest = _shrunk(rest, width)
    out = []
    for region in pv.regions(_rows(bits, width)):
        best = max(peak[y, x] for y, start, end in region for x in range(start, end))
        spots = [(y, x) for y, start, end in region for x in range(start, end) if peak[y, x] == best]
        out.append((2 * best - 1, sum(e - s for _, s, e in region), spots[len(spots) // 2]))
    return sorted(out, reverse=True)


def surface_near(drawing, row, column):
    """(near, triangle) of the pixel, or of the closest pixel that shows the model."""
    width, height = drawing.width, drawing.height
    best = None
    for ring in range(max(width, height)):
        if best is not None and ring * ring > best[0]:
            break
        cells = [(row, column)] if not ring else \
            [(y, x) for y in (row - ring, row + ring) for x in range(column - ring, column + ring + 1)] + \
            [(y, x) for x in (column - ring, column + ring) for y in range(row - ring + 1, row + ring)]
        for y, x in cells:
            if 0 <= y < height and 0 <= x < width and drawing.face[y * width + x] >= 0:
                far = (y - row) ** 2 + (x - column) ** 2
                if best is None or far < best[0]:
                    best = far, drawing.near[y * width + x], drawing.face[y * width + x]
    return best and best[1:]


def _place(drawing, row, column):
    """What a pixel is on the model: its place (for one beside the model, as deep as the nearest part) and mesh."""
    found = surface_near(drawing, row, column)
    x, y = drawing.metres(column + .5, row + .5)
    model = drawing.model
    return [round(v, 4) + 0. for v in drawing.view.place(x, y, found[0])], model.names[model.mesh_of[found[1]]]


def compare_view(fit, spec):
    """The report of one view."""
    left, bottom, right, top = fit.box
    figure = fit.figure
    f_left, f_top = fit.x, fit.y
    f_right, f_bottom = fit.x + figure.width * fit.scale, fit.y - figure.height * fit.scale
    left, right, bottom, top = min(left, f_left), max(right, f_right), min(bottom, f_bottom), max(top, f_top)
    step = max(right - left, top - bottom) / ROWS
    left, top = left - 3 * step, top + 3 * step
    width, height = int((right - left) / step) + 5, int((top - bottom) / step) + 5
    drawing = fit.draw(left, top, step, width, height)
    solid = pv._bits(drawing.face, width, height)
    drawn = figure.bits(step / fit.scale, ((fit.x - left) / step, (top - fit.y) / step), width, height)
    limit = spec['tolerance'] * spec['tall']
    places, area = [], 0
    for only_in, bits in (('picture', [p & ~m for p, m in zip(drawn, solid)]), ('model', [m & ~p for p, m in zip(drawn, solid)])):
        area += sum(row.bit_count() for row in bits)
        for thickness, size, (row, column) in _thick(bits, width):
            if thickness * step < limit:
                break
            at, mesh = _place(drawing, row, column)
            places.append({'only_in': only_in, 'thickness': round(thickness * step, 4), 'area': round(size * step * step, 6), 'at': at, 'mesh': mesh})
    places.sort(key=lambda p: -p['thickness'] * p['area'])
    edge = sum(row.bit_count() for row in solid) - sum(row.bit_count() for row in _shrunk(solid, width))
    report = {'view': figure.name, 'picture': figure.label, 'seen_from': {'turn': fit.turn, 'up': fit.up_angle},
              'overlap': round(pv.overlap(drawn, solid), 4), 'mean_gap': round(area * step / max(edge, 1), 4),
              'outline': places[:LISTED], 'outline_more': max(0, len(places) - LISTED)}
    if fit.model.coloured:
        both = [p & m for p, m in zip(drawn, solid)]
        report['colour'] = _colours(fit, drawing, _shrunk(_shrunk(both, width), width), spec['colour_tolerance'])
    return report


def _colours(fit, drawing, bits, tolerance):
    width, cells = drawing.width, {}
    seen = look_mesh.colours(drawing)
    for y, row in enumerate(_rows(bits, width)):
        x = row.find(1)
        while x >= 0:
            here = fit.colour(*drawing.metres(x + .5, y + .5))
            if here:
                cell = cells.setdefault((y // CELL, x // CELL), [0] * 7)
                for k, v in enumerate(here + seen[y * width + x]):
                    cell[k] += v
                cell[6] += 1
            x = row.find(1, x + 1)
    means = dict((k, ([v / c[6] for v in c[:3]], [v / c[6] for v in c[3:6]])) for k, c in cells.items() if c[6] >= CELL * CELL / 4)
    if not means:
        return {'mean_difference': None, 'places': []}
    apart = dict((k, math.dist(a, b) / 441.673) for k, (a, b) in means.items())
    high, wide = drawing.height // CELL + 1, width // CELL + 1
    grid = [bytes(int(apart.get((y, x), 0) > tolerance) for x in range(wide)) for y in range(high)]
    places = []
    for region in pv.regions(grid):
        keys = [(y, x) for y, a, b in region for x in range(a, b)]
        worst = max(keys, key=lambda k: apart[k])
        at, mesh = _place(drawing, min(drawing.height - 1, worst[0] * CELL + CELL // 2), min(width - 1, worst[1] * CELL + CELL // 2))
        places.append({'difference': round(apart[worst], 3), 'area': round(len(keys) * (CELL * drawing.step) ** 2, 6), 'at': at, 'mesh': mesh,
                       'picture': '#%02x%02x%02x' % tuple(int(v) for v in means[worst][0]), 'model': '#%02x%02x%02x' % tuple(int(v) for v in means[worst][1])})
    places.sort(key=lambda p: -p['difference'] * p['area'])
    return {'mean_difference': round(sum(apart.values()) / len(apart), 3), 'places': places[:LISTED]}


# ---- the image ------------------------------------------------------------------------------------------------------

def encode(width, rows):
    """PNG bytes of rows of RGB bytes."""
    chunk = lambda tag, data: struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, len(rows), 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(b'\x00' + bytes(r) for r in rows), 6)) + chunk(b'IEND', b''))


def _panels(fit, left, top, step, width, height, lines=False):
    """(picture, model, difference) of a part of a view: each a list of rows of RGB bytes."""
    drawing = fit.draw(left, top, step, width, height)
    seen = look_mesh.colours(drawing, LIGHT)
    out = [], [], []
    marks = set(int(k * width / 10) for k in range(1, 10)) if lines else ()
    middle = int(width / 2)
    for y in range(height):
        rows = [], [], []
        for x in range(width):
            place = drawing.metres(x + .5, y + .5)
            model, inside = seen[y * width + x], fit.shows(*place)
            drawn = (fit.colour(*place) or WHITE) if inside or lines else WHITE
            both = (BOTH if inside else MODEL_ONLY) if model else (PICTURE_ONLY if inside else WHITE)
            colours = [drawn, model or WHITE, both]
            if x in marks or y in marks:
                line = HALF if x == middle or y == middle else GRID
                colours = [tuple((c + 2 * g) // 3 for c, g in zip(colour, line)) if (x + y) % 4 < 2 else colour for colour in colours]
            for row, colour in zip(rows, colours):
                row.extend(colour)
        for panel, row in zip(out, rows):
            panel.append(bytes(row))
    return out


def _beside(blocks, gap=8):
    """Blocks of rows of equal height next to each other."""
    blank = b'\xff' * (3 * gap)
    return [blank.join(rows) for rows in zip(*blocks)]


def overview(fits):
    """PNG: a column per view with the picture, the model and the difference from top to bottom."""
    columns, gap = [], b''
    for fit in fits:
        left, bottom, right, top = fit.box
        left, top = min(left, fit.x), max(top, fit.y)
        right, bottom = max(right, fit.x + fit.figure.width * fit.scale), min(bottom, fit.y - fit.figure.height * fit.scale)
        columns.append((fit, left, bottom, right, top))
    step = max(max(top - bottom for _, _, bottom, _, top in columns) / PANEL, sum(r - l for _, l, _, r, _ in columns) / 1500.)
    blocks = []
    for fit, left, bottom, right, top in columns:
        height = max(1, int(max(t - b for _, _, b, _, t in columns) / step) + 1)
        width = max(1, int((right - left) / step) + 1)
        panels = _panels(fit, left, top, step, width, height)
        gap = [b'\xff' * (3 * width)] * 10
        blocks.append(panels[0] + gap + panels[1] + gap + panels[2])
    rows = _beside(blocks, 16)
    return encode(len(rows[0]) // 3, rows)


def close_frame(fit, close):
    """(left, top, step) of the square of a close-up in view coordinates."""
    x, y, _ = fit.view.flat(close['center'])
    return x - close['size'] / 2., y + close['size'] / 2., close['size'] / CLOSE


def close_up(fit, close):
    left, top, step = close_frame(fit, close)
    rows = _beside(_panels(fit, left, top, step, CLOSE, CLOSE, True))
    return encode(len(rows[0]) // 3, rows)


PARTS_NOTE = (' parts: visible is the share of the part this view would show with nothing in front of it, hidden_by which meshes cover how much; views that see '
              'the part edge-on are left out. drawn_visible: the drawn area in the same measure; drawn_overlap: shared share of the drawn and the visible area.')
LANDMARKS_NOTE = (' landmarks: move takes the place on the model to where the pictures draw it, off is its length, views the way to the right and up in each picture; '
                  'views_disagree is what no place can meet: a wrong point, or pictures that do not show the same shape. With one view the depth stays.')


def compact(reply):
    """What an AI needs first of a reply: how good, the worst places, what is off."""
    if 'views' not in reply:
        return reply
    places = []
    for view in reply['views']:
        places += [dict([('view', view['view'])] + [(k, p[k]) for k in ('only_in', 'thickness', 'at', 'mesh')]) for p in view['outline']]
    places.sort(key=lambda p: -p['thickness'])
    out = {'ok': reply['within_tolerance'], 'overlap': dict((v['view'], v['overlap']) for v in reply['views']), 'worst': places[:LISTED]}
    colours = [dict([('view', v['view'])] + [(k, p[k]) for k in ('difference', 'at', 'mesh', 'picture', 'model')]) for v in reply['views'] for p in v.get('colour', {}).get('places', ())]
    if colours:
        out['colour'] = sorted(colours, key=lambda p: -p['difference'])[:3]
    if 'parts' in reply:
        out['parts'] = dict((p['name'], dict((v['view'], v['visible']) for v in p['views'])) for p in reply['parts'])
    if 'landmarks' in reply:
        out['landmarks'] = dict((m['name'], m['move']) for m in reply['landmarks'])
    out['warnings'] = reply['warnings']
    if 'image' in reply:
        out['image'] = reply['image']
    return out


# ---- tool -----------------------------------------------------------------------------------------------------------

def save(blob, runs, stem):
    """The image as a file below runs/pages, for the user."""
    from uv_view import PAGES
    folder = os.path.join(runs, PAGES)
    os.makedirs(folder, exist_ok=True)
    name = '%s_%s.png' % (stem, hashlib.sha256(blob).hexdigest()[:16])
    with open(os.path.join(folder, name), 'wb') as stream:
        stream.write(blob)
    return 'runs/%s/%s' % (PAGES, name)


def run(args, runs, import_folder=None):
    """The picture_compare reply; the PNG is under _picture.  CompareRefused for a request or file refusal."""
    spec = validate(args)
    model, label = pv.load_model(spec['model'], runs, import_folder)
    figures = pv.load_figures(spec['pictures'], spec['background_tolerance'], runs, import_folder)
    if spec['close_up']:
        figure = next(f for f in figures if f.name == spec['close_up']['view'])
        fit = pv.fit(figure, model)
        blob = close_up(fit, spec['close_up'])
        return {'model': label, 'close_up': dict(spec['close_up'], center=list(spec['close_up']['center'])), 'overlap': round(fit.overlap, 4),
                'image': save(blob, runs, 'compare'), 'started_houdini': False, '_picture': blob,
                'image_shows': 'left: the picture, middle: the model, right: grey both, red only the picture, blue only the model. Faint lines every tenth of '
                               'the side, stronger in the middle: picture_trace takes places in this square as shares from its left upper corner'}
    low, high = model.limits()
    spec['tall'] = max(high[1] - low[1], 1e-9)
    fits = [pv.fit(figure, model) for figure in figures]
    views = [compare_view(fit, spec) for fit in fits]
    warnings = list(model.warnings)
    for view in views:
        if view['overlap'] < .6:
            warnings.append('%s: the outlines cover each other badly (%g): check views, meshes and box, and that the model faces +z' % (view['view'], view['overlap']))
    order = sorted(range(len(fits)), key=lambda k: views[k]['overlap'])
    chosen = [k for k in range(len(fits)) if views[k]['view'] in spec['show']]
    reply = {'model': label, 'height': round(spec['tall'], 4), 'within_tolerance': not any(v['outline'] or v.get('colour', {}).get('places') for v in views),
             'overlap': {'mean': round(sum(v['overlap'] for v in views) / len(views), 4), 'lowest': views[order[0]]['overlap'], 'lowest_view': views[order[0]]['view']},
             'views': views, 'warnings': warnings, 'started_houdini': False,
             'note': 'Metres. overlap: shared share of both outlines (1 = the same). mean_gap: mean distance between them. outline: places only the picture or only the '
                     'model covers, the largest first; at is there on the model (beside it, as deep as its nearest part). Each picture is scaled and moved to cover '
                     'the model best, so a wrong overall size does not show. colour compares plain colours without lighting; light and shade drawn in '
                     'the pictures count as a difference.'}
    if spec['parts']:
        reply['parts'] = marks.parts_report(fits, spec['parts'])
        reply['note'] += PARTS_NOTE
    if spec['landmarks']:
        reply['landmarks'] = marks.landmarks_report(fits, spec['landmarks'])
        reply['note'] += LANDMARKS_NOTE
    if chosen:
        blob = overview([fits[k] for k in chosen])
        reply.update(image=save(blob, runs, 'compare'), image_views=[views[k]['view'] for k in chosen], _picture=blob,
                     image_shows='columns: image_views; from top: the picture, the model, the difference (grey both, red only the picture, blue only the model)')
    return reply
