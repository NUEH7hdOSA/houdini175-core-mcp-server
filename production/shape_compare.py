"""sop_graph_job node shape_compare: colour a shape by where and how much it changed.

Input 0 the shape before, input 1 the same points after. The result is the shape after, with a point colour Cd that a
render (Mantra, opengl) or a GLB shows, and the amount itself in the point attribute shape_change:

  amount   how far each point went, in metres: grey nothing, yellow half of the range, red all of it
  in_out   how far along the surface normal: grey to yellow to red outwards, grey to light blue to blue inwards
  color    how much the point colour Cd changed (largest channel, 0-1; a shape without Cd counts as white), as amount

range is the change that gets the full colour; 0 takes the largest change. Give the same range to compare several shapes.
Colours the shape had are replaced, so use it at the end of a look, not before a delivery that needs them.

A subnet of fixed VEX, compared with the values computed here. Python 2.7 and 3; hou only comes in through objects.
"""
import cloth_report
from rigid_fit import dot, length, sub

COMPARE = 'shape_compare'
ATTRIBUTE = 'shape_change'
MODES = ('amount', 'in_out', 'color')
PARAMS = {'mode': ('enum', MODES, None, 'amount'), 'range': ('float', 0, 50, 0.)}
KEYS = ('id', 'type', 'points', 'mode', 'range', 'changed_points', 'max_change', 'min_change', 'mean_change', 'peak', 'bounds',
        'warnings')
NOTHING = {'amount': 1e-7, 'in_out': 1e-7, 'color': 1e-6}
AGREE = 1e-5    # plus this share of the size
SHOWN = 2e-3    # colour value
GREY = (.7, .7, .7)
OUT = ((1., .85, .15), (.85, .03, .03))
IN = ((.35, .75, 1.), (.05, .1, .75))

_vector = lambda c: '{%g, %g, %g}' % tuple(c)

CHANGE = r'''// fixed amount of change: point wrangle; input 0 the shape after, input 1 before
function vector facing(int geo; int pt) {
    vector sum = 0;
    foreach (int pr; pointprims(geo, pt)) {
        int pp[] = primpoints(geo, pr);
        vector a = point(geo, "P", pp[0]);
        for (int k = 1; k < len(pp) - 1; k++) {
            vector b = point(geo, "P", pp[k]), c = point(geo, "P", pp[k + 1]);
            sum += cross(c - a, b - a);
        }
    }
    return length(sum) > 0 ? normalize(sum) : sum;
}
int mode = %(mode)d;
vector old = point(1, "P", @ptnum);
vector move = @P - old;
float change = length(move);
if (mode == 1) change = dot(move, facing(1, @ptnum));
if (mode == 2) {
    vector was = 1, now = 1;
    if (haspointattrib(1, "Cd")) was = point(1, "Cd", @ptnum);
    if (haspointattrib(0, "Cd")) now = point(0, "Cd", @ptnum);
    vector far = abs(now - was);
    change = max(far.x, far.y, far.z);
}
f@shape_change = change;
'''

RANGE = r'''// fixed range: detail wrangle; input 0 the shape with its changes
float most = %(range).9g;
if (most <= 0) {
    for (int i = 0; i < npoints(0); i++) {
        float change = point(0, "shape_change", i);
        most = max(most, abs(change));
    }
}
f@sk_range = most;
'''

PAINT = r'''// fixed colours: point wrangle; input 0 the shape with its changes and their range
float most = detail(0, "sk_range", 0);
float change = f@shape_change;
float t = 0;
if (most > 0) t = clamp(abs(change) / most, 0, 1);
vector grey = %(grey)s, half = %(out0)s, full = %(out1)s;
if (change < 0) {
    half = %(in0)s;
    full = %(in1)s;
}
vector shown = t < 0.5 ? lerp(grey, half, 2 * t) : lerp(half, full, 2 * t - 1);
setpointattrib(0, "Cd", @ptnum, shown);
setattribtypeinfo(0, "point", "Cd", "color");
''' % {'grey': _vector(GREY), 'out0': _vector(OUT[0]), 'out1': _vector(OUT[1]), 'in0': _vector(IN[0]), 'in1': _vector(IN[1])}


def inner_nodes(item):
    p = item['params']
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)
    drop = lambda name, points, corners, faces, whole, above: (
        name, 'attribdelete', [('ptdel', 'text', points), ('vtxdel', 'text', corners), ('primdel', 'text', faces),
                               ('dtldel', 'text', whole)], [(0, above, 0)])
    return [wrangle('change', 'point', CHANGE % {'mode': MODES.index(p['mode'])}, [(0, 'IN', 1), (1, 'IN', 0)]),
            wrangle('range', 'detail', RANGE % {'range': p['range']}, [(0, 'change', 0)]),
            drop('plain', '', 'Cd', 'Cd', 'Cd', 'range'),
            wrangle('paint', 'point', PAINT, [(0, 'plain', 0)]),
            drop('clean', '', '', '', 'sk_range', 'paint'),
            ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- measuring (plain lists) ----------------------------------------------------------------------------------------

def changes(mode, faces, before, after, old=None, new=None):
    """The amount of each point, as the subnet gives it."""
    if mode == 'color':
        white = [(1., 1., 1.)] * len(before)
        return [max(abs(x - y) for x, y in zip(a, b)) for a, b in zip(old or white, new or white)]
    moves = [sub(b, a) for a, b in zip(before, after)]
    if mode == 'amount':
        return [length(m) for m in moves]
    from shape_transfer import facings
    return [dot(m, n) for m, n in zip(moves, facings(before, faces))]


def paint(change, most):
    t = min(1., abs(change) / most) if most > 0 else 0.
    half, full = IN if change < 0 else OUT
    a, b, s = (GREY, half, 2 * t) if t < .5 else (half, full, 2 * t - 1)
    return tuple(x + s * (y - x) for x, y in zip(a, b))


def summary(mode, points, values, wanted):
    """What the reply says: how much, how many points, where the largest change is."""
    sizes = [abs(v) for v in values]
    changed = [i for i, v in enumerate(sizes) if v > NOTHING[mode]]
    most = wanted or max(sizes)
    peak = max(range(len(sizes)), key=lambda i: sizes[i])
    out = {'points': len(points), 'mode': mode, 'range': round(most, 9), 'changed_points': len(changed),
           'max_change': round(max(values), 9), 'min_change': round(min(values), 9),
           'mean_change': round(sum(sizes) / len(sizes), 9), 'peak': None, 'bounds': None}
    if changed:
        out['peak'] = [round(v, 6) for v in points[peak]]
        out['bounds'] = [[round(pick(points[i][k] for i in changed), 6) for k in range(3)] for pick in (min, max)]
    out['warnings'] = warnings(out)
    return out


def warnings(info):
    out = [] if info['changed_points'] else ['nothing_changed']
    largest = max(abs(info['max_change']), abs(info['min_change']))
    if info['changed_points'] and largest > info['range'] * 1.001:
        out.append('changes_beyond_range')
    if info['changed_points'] and largest < info['range'] * .1:
        out.append('range_too_wide')
    return out


# ---- worker ---------------------------------------------------------------------------------------------------------

def check_compare_cook(hou, item, subnet):
    from shape_keys import _colors, _cook, _faces, _positions, _same_points
    feeds = [n.geometry() for n in subnet.inputs() if n is not None]
    if len(feeds) != 2 or any(g is None for g in feeds):
        raise ValueError('an input did not cook')
    p, before = item['params'], _positions(feeds[0])
    faces, after = _faces(hou, feeds[0], 'input 0'), _positions(feeds[1])
    _same_points(hou, feeds[0], feeds[1], faces, True)
    if p['mode'] == 'color' and all(_colors(g) is None for g in feeds):
        raise ValueError('mode color needs a point colour Cd on input 0 or input 1')
    values = changes(p['mode'], faces, before, after, _colors(feeds[0]), _colors(feeds[1]))
    out = _cook(hou, subnet)
    if _positions(out) != after or _faces(hou, out, 'result') != faces:
        raise ValueError('changed the shape it should only colour')
    size = max(max(q[k] for q in before + after) - min(q[k] for q in before + after) for k in range(3))
    got = out.pointFloatAttribValues(ATTRIBUTE)
    error = max(abs(a - b) for a, b in zip(values, got))
    if not error <= AGREE * (1 + size):
        raise ValueError('differs from the check by %.6g' % error)
    info = summary(p['mode'], after, values, p['range'])
    if info['changed_points']:
        shown = [paint(v, info['range']) for v in got]
        wrong = max(abs(x - y) for a, b in zip(shown, _colors(out)) for x, y in zip(a, b))
        if not wrong <= SHOWN:
            raise ValueError('the colours differ from the check by %.6g' % wrong)
    return dict(info, id=item['id'], type=COMPARE)


# ---- parent ---------------------------------------------------------------------------------------------------------

def valid(node, info):
    number = lambda v: type(v) in (int, float) and abs(v) <= 1e6
    place = lambda v: isinstance(v, list) and len(v) == 3 and all(number(x) for x in v)
    if not isinstance(info, dict) or set(info) != set(KEYS) or info['id'] != node['id'] or info['type'] != COMPARE:
        return False
    if not (all(type(info[k]) is int and info[k] >= 0 for k in ('points', 'changed_points'))
            and all(number(info[k]) for k in ('range', 'max_change', 'min_change', 'mean_change'))
            and info['changed_points'] <= info['points'] and info['mode'] == node['params'].get('mode', 'amount')):
        return False
    if info['changed_points']:
        return (place(info['peak']) and isinstance(info['bounds'], list) and len(info['bounds']) == 2
                and all(place(v) for v in info['bounds']) and info['warnings'] == warnings(info))
    return info['peak'] is None and info['bounds'] is None and info['warnings'] == warnings(info)
