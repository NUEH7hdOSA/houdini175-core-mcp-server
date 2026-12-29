"""Parts and marked places of a model as pictures show them: shared by picture_compare and picture_fit.

  parts       an ear, a hand, a buckle: which share of it every view shows, what hides the rest, and, where the visible part is drawn
              around in the picture, how well the two agree
  landmarks   the tip of the nose, a corner of an eye: a place on the model and where the pictures draw it, so the two can be told
              apart and the place found that agrees with all pictures

No Houdini, no numpy.  Python 3 (parent).
"""
import math

import look_mesh
import picture_views as pv
from compare_skinned import CompareRefused, MESH_NAME

MAX_PARTS, MAX_LANDMARKS, MAX_OUTLINE = 12, 40, 64
PART_ROWS = 300         # pixels over the longer side of a part
SMALL = 40              # a part that covers fewer pixels is seen edge-on
BLOCKERS = 3
LOOSE = 1e-3            # how weakly a landmark is held to its depth when only one view shows it


# ---- request --------------------------------------------------------------------------------------------------------

def _name(value, where, taken):
    if not isinstance(value, str) or not MESH_NAME.match(value) or value in taken:
        raise CompareRefused(where + '.name', 'needs a name of its own')
    taken.add(value)
    return value


def _drawn(value, where, views, kind):
    if not isinstance(value, dict) or not value or any(v not in views for v in value):
        raise CompareRefused(where, 'needs {view: %s} with views of pictures: %s' % (kind, ', '.join(views)))
    return value


def _spot(value, where):
    return pv.vector(value, 2, 0, 1, where)


def parts_request(value, views, where='parts'):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_PARTS:
        raise CompareRefused(where, 'needs 1 to %d parts' % MAX_PARTS)
    out, taken = [], set()
    for n, item in enumerate(value):
        at = '%s[%d]' % (where, n)
        if not isinstance(item, dict) or 'name' not in item or set(item) - {'name', 'meshes', 'box', 'drawn'} or not set(item) & {'meshes', 'box'}:
            raise CompareRefused(at, 'needs name and meshes or box (or both); optional drawn')
        try:
            chosen = pv.model_request(dict((k, item[k]) for k in ('meshes', 'box') if k in item), False)
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('model', at, 1), str(refused))
        part = {'name': _name(item['name'], at, taken), 'meshes': chosen['meshes'], 'box': chosen['box'], 'drawn': {}}
        for view, line in _drawn(item['drawn'], at + '.drawn', views, '[[x, y], ...]').items() if 'drawn' in item else ():
            if not isinstance(line, list) or not 3 <= len(line) <= MAX_OUTLINE:
                raise CompareRefused('%s.drawn.%s' % (at, view), 'needs 3 to %d points [x, y] around the visible part' % MAX_OUTLINE)
            part['drawn'][view] = [_spot(p, '%s.drawn.%s[%d]' % (at, view, k)) for k, p in enumerate(line)]
        out.append(part)
    return out


def landmarks_request(value, views, where='landmarks'):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_LANDMARKS:
        raise CompareRefused(where, 'needs 1 to %d landmarks' % MAX_LANDMARKS)
    out, taken = [], set()
    for n, item in enumerate(value):
        at = '%s[%d]' % (where, n)
        if not isinstance(item, dict) or set(item) != {'name', 'at', 'drawn'}:
            raise CompareRefused(at, 'needs name, at (its place on the model) and drawn ({view: [x, y]})')
        out.append({'name': _name(item['name'], at, taken), 'at': pv.vector(item['at'], 3, -1e6, 1e6, at + '.at'),
                    'drawn': dict((v, _spot(p, '%s.drawn.%s' % (at, v))) for v, p in _drawn(item['drawn'], at + '.drawn', views, '[x, y]').items())})
    return out


def schemas():
    """{'parts', 'landmarks'} for a tool schema."""
    pair = {'type': 'array', 'items': {'type': 'number', 'minimum': 0, 'maximum': 1}, 'minItems': 2, 'maxItems': 2}
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    model, name = pv.request_schema()['model']['properties'], {'type': 'string', 'maxLength': 64}
    return {
        'parts': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PARTS, 'description': 'parts whose visible share is measured in every view, such as an ear under hair',
                  'items': {'type': 'object', 'required': ['name'], 'additionalProperties': False, 'properties': {
                      'name': name, 'meshes': dict(model['meshes'], description='the meshes of the part'), 'box': dict(model['box'], description='or its faces inside this box (metres)'),
                      'drawn': {'type': 'object', 'description': '{view: [[x, y], ...]}: a line around what the picture shows of the part, as shares 0-1 of the whole picture; the '
                                                                 'reply then says how well the visible parts agree',
                                'additionalProperties': {'type': 'array', 'items': pair, 'minItems': 3, 'maxItems': MAX_OUTLINE}}}}},
        'landmarks': {'type': 'array', 'minItems': 1, 'maxItems': MAX_LANDMARKS, 'description': 'marked places such as corners of eyes and mouth, nose tip, chin',
                      'items': {'type': 'object', 'required': ['name', 'at', 'drawn'], 'additionalProperties': False, 'properties': {
                          'name': name, 'at': dict(vec, description='the place on the model, in metres'),
                          'drawn': {'type': 'object', 'additionalProperties': pair, 'description': '{view: [x, y]}: where the pictures draw it, as shares 0-1 of the whole picture; '
                                                                                                   'two views from different sides also give its depth'}}}}}


# ---- parts ----------------------------------------------------------------------------------------------------------

def chosen(model, part, where='parts'):
    """Numbers of the triangles of a part."""
    try:
        return model.chosen(part['meshes'], *(part['box'] or (None, None)))
    except look_mesh.LookError as refused:
        raise CompareRefused(where, '%s: %s' % (part['name'], refused))


def inside(line, x, y):
    """True inside a closed line."""
    odd = False
    for (ax, ay), (bx, by) in zip(line, line[1:] + line[:1]):
        if (ay > y) != (by > y) and x < ax + (bx - ax) * (y - ay) / (by - ay):
            odd = not odd
    return odd


def seen(fit, part, triangles):
    """What one view shows of a part, or None where it is edge-on."""
    model, own = fit.model, set(triangles)
    flat = fit.view.flat_all([model.points[v] for v in set(v for t in triangles for v in model.triangles[t])])
    left, right, bottom, top = min(p[0] for p in flat), max(p[0] for p in flat), min(p[1] for p in flat), max(p[1] for p in flat)
    line = part['drawn'].get(fit.figure.name)
    if line:
        picture = fit.figure.picture
        line = [fit.from_picture(x * picture.width, y * picture.height) for x, y in line]
        left, right = min([left] + [p[0] for p in line]), max([right] + [p[0] for p in line])
        bottom, top = min([bottom] + [p[1] for p in line]), max([top] + [p[1] for p in line])
    step = max(right - left, top - bottom, 1e-9) / PART_ROWS
    frame = left - step, top + step, step, int((right - left) / step) + 3, int((top - bottom) / step) + 3
    full = look_mesh.Drawing(model, fit.view, *frame, flat=fit.fine and fit.fine.flat)
    alone = look_mesh.Drawing(model, fit.view, *frame, flat=full.flat, chosen=triangles)
    whole = visible = drawn = both = 0
    hiding = {}
    for i, (t, front) in enumerate(zip(alone.face, full.face)):
        shown = front in own
        if t >= 0:
            whole += 1
            visible += shown
            if not shown:
                name = model.names[model.mesh_of[front]]
                hiding[name] = hiding.get(name, 0) + 1
        if line:
            here = inside(line, *alone.metres(i % full.width + .5, i // full.width + .5))
            drawn += here
            both += here and shown
    if whole < SMALL:
        return None
    out = {'view': fit.figure.name, 'visible': round(visible / whole, 3), 'hidden_by': dict((k, round(v / whole, 3)) for k, v in sorted(hiding.items(), key=lambda h: -h[1])[:BLOCKERS])}
    if line:
        out.update(drawn_visible=round(drawn / whole, 3), drawn_overlap=round(both / max(1, visible + drawn - both), 3))
    return out


def parts_report(fits, parts):
    out = []
    for n, part in enumerate(parts):
        triangles = chosen(fits[0].model, part, 'parts[%d]' % n)
        out.append({'name': part['name'], 'views': [v for v in (seen(fit, part, triangles) for fit in fits) if v]})
    return out


# ---- landmarks ------------------------------------------------------------------------------------------------------

def solve3(a, b):
    """x of the symmetric positive 3 x 3 system a x = b."""
    a = [list(row) + [v] for row, v in zip(a, b)]
    for k in range(3):
        p = max(range(k, 3), key=lambda r: abs(a[r][k]))
        a[k], a[p] = a[p], a[k]
        for r in range(3):
            if r != k:
                f = a[r][k] / a[k][k]
                a[r] = [u - f * v for u, v in zip(a[r], a[k])]
    return [a[k][3] / a[k][k] for k in range(3)]


def target(mark, fits, at=None):
    """(the place that agrees best with every view that draws the mark, {view: (to the right, up) from at to the drawn place})."""
    at, off = at or mark['at'], {}
    matrix, right = [[LOOSE * (i == j) for j in range(3)] for i in range(3)], [0.] * 3
    for fit in fits:
        spot = mark['drawn'].get(fit.figure.name)
        if spot is None:
            continue
        picture, flat = fit.figure.picture, fit.view.flat(at)
        x, y = fit.from_picture(spot[0] * picture.width, spot[1] * picture.height)
        off[fit.figure.name] = x - flat[0], y - flat[1]
        for axis, way in zip((fit.view.right, fit.view.up), off[fit.figure.name]):
            for i in range(3):
                right[i] += axis[i] * way
                for j in range(3):
                    matrix[i][j] += axis[i] * axis[j]
    move = solve3(matrix, right)
    return tuple(a + b for a, b in zip(at, move)), off


def landmarks_report(fits, marks):
    out = []
    for mark in marks:
        place, off = target(mark, fits)
        left = [math.hypot(*(o - w for o, w in zip(off[fit.figure.name], fit.view.flat([p - a for p, a in zip(place, mark['at'])])))) for fit in fits if fit.figure.name in off]
        out.append({'name': mark['name'], 'off': round(math.dist(place, mark['at']), 4), 'move': [round(p - a, 4) + 0. for p, a in zip(place, mark['at'])],
                    'views': dict((k, [round(v, 4) + 0. for v in o]) for k, o in off.items()), 'views_disagree': round(max(left), 4)})
    return out
