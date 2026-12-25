"""sop_graph_job node shape_transfer: carry saved shapes (shape_keys.py) to a mesh with other polygons.

Input 0 the mesh that should get the shapes, input 1 the mesh that has them (morph_<name>, from shape_save or a file). The
source is read as a cloud of points: each point of input 0 takes a weighted mean of the differences of its nearest source
points (modified Shepard weights: exact where two points coincide, smooth between), corrected by the slope of the
differences along the surface, so that a coarse source leaves no ripples. Only points that face the same way
count (same_side), so the upper lip does not take the motion of the lower one.

Saved point colours (tint_<name>) come along in the same way.

The two shapes should lie on each other. align bounds first fits the boxes around them (and scales the differences by the
same share); landmarks, pairs of matching places, then pull the rest together. max_distance fades the effect out where the
source is far, group limits it. The nearest points come from a search tree, so the cost follows the points of input 0, not
the product of both meshes.

The worker computes a sample again in Python. Python 2.7 and 3; hou is only touched through objects passed in.
"""
import math

import cloth_report
from rigid_fit import cross, dot, length, sub
from shape_keys import PREFIX, MAX_SHAPES, TRANSFER, blend, face_check, sound

MAX_LANDMARKS = 32
SPREAD = 4        # candidates looked at per wanted neighbour, so that enough remain on the same side
SAMPLES = 48
EDGE = 1.001      # the farthest neighbour keeps almost no weight, so the choice among equals does not matter
RIDGE = .01       # keeps the slope calm where the nearest points lie on a line
AGREE = .02       # share of the largest difference by which a sampled point may differ from the check
KEYS = ('id', 'type', 'points', 'source_points', 'missed_points', 'mean_distance', 'max_distance', 'shapes', 'warnings')
SHAPE = ('name', 'max_offset', 'source_max_offset', 'moved_points', 'faces')
LOST = .5         # share of the source's largest difference below which the target did not take the shape
FAR = .05         # mean distance to the source, as a share of the size

FACING = r'''function vector facing(int geo; int pt) {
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
'''
MARK = '// fixed directions of the source: point wrangle; input 0 the mesh with the shapes\n' + FACING \
    + 'v@sk_facing = facing(0, @ptnum);\n'
MOVE = r'''// fixed transfer: point wrangle; input 0 the mesh to give the shapes, input 1 the marked source
''' + FACING + r'''vector place = @P, ratio = 1;
if (%(bounds)d) {
    vector low = getbbox_min(0), size = getbbox_size(0), from = getbbox_min(1), wide = getbbox_size(1);
    for (int k = 0; k < 3; k++) {
        float share = 1;
        if (size[k] > 1e-9 && wide[k] > 1e-9) share = size[k] / wide[k];
        ratio[k] = share;
        place[k] = from[k] + 0.5 * wide[k] + (place[k] - low[k] - 0.5 * size[k]) / share;
    }
}
vector pull = 0;
float pulls = 0;
%(landmarks)s
if (pulls > 0) place += pull / pulls;
vector own = facing(0, @ptnum);
int near[];
int found[] = nearpoints(1, place, 1e6, %(candidates)d);
float far[];
foreach (int pt; found) {
    if (len(near) >= %(neighbours)d) break;
    vector other = point(1, "sk_facing", pt), at = point(1, "P", pt);
    if (%(same_side)d && dot(own, other) < 0) continue;
    push(near, pt);
    push(far, distance(place, at));
}
int count = len(near);
float weight[];
float effect = %(effect)s, total = 0;
if (count > 0) {
    float reach = far[count - 1] * %(edge)s + 1e-9;
    for (int i = 0; i < count; i++) {
        float w = pow((reach - far[i]) / (far[i] + 1e-6 * reach), 2);
        push(weight, w);
        total += w;
    }
    // the slope along the surface (weighted linear fit) as a change of the weights, whose sum stays the same
    vector middle = 0;
    for (int i = 0; i < count; i++) {
        vector at = point(1, "P", near[i]);
        weight[i] /= total;
        middle += weight[i] * (at - place) / reach;
    }
    matrix3 spread = 0, one = ident();
    for (int i = 0; i < count; i++) {
        vector at = point(1, "P", near[i]);
        vector away = (at - place) / reach - middle;
        spread += weight[i] * outerproduct(away, away);
    }
    float size = getcomp(spread, 0, 0) + getcomp(spread, 1, 1) + getcomp(spread, 2, 2);
    spread += one * (%(ridge)s * size + 1e-6);
    vector lean = 0;
    if (length(own) > 0) lean = (dot(middle, own) * own - middle) * invert(spread);
    for (int i = 0; i < count; i++) {
        vector at = point(1, "P", near[i]);
        weight[i] *= 1 + dot(lean, (at - place) / reach - middle);
    }
    if (%(max_distance)s > 0) effect *= 1 - smooth(0.5 * %(max_distance)s, %(max_distance)s, far[0]);
}
f@sk_distance = count > 0 ? far[0] : -1;
string names[] = detailintrinsic(1, "pointattributes");
foreach (string name; names) {
    int moves = startswith(name, "morph_");
    if (!moves && !startswith(name, "tint_")) continue;
    vector sum = 0;
    for (int i = 0; i < count; i++) {
        vector shape = point(1, name, near[i]);
        sum += weight[i] * shape;
    }
    if (moves) sum *= ratio;
    setpointattrib(0, name, @ptnum, effect * sum);
    if (moves) setattribtypeinfo(0, "point", name, "vector");
}
'''


# ---- request --------------------------------------------------------------------------------------------------------

def check_landmarks(value):
    from input_errors import InputError, at
    from schema import number
    if type(value) is not list or len(value) > MAX_LANDMARKS:
        raise ValueError('landmarks needs a list of at most %d pairs {"from", "to"}' % MAX_LANDMARKS)
    out = []
    for i, pair in enumerate(value):
        if not isinstance(pair, dict) or set(pair) != set(('from', 'to')):
            raise InputError('[%d]' % i, 'a landmark needs exactly from (a place on input 1) and to (the matching place on input 0)')
        kept = {}
        for key in ('from', 'to'):
            if type(pair[key]) is not list or len(pair[key]) != 3:
                raise InputError('[%d].%s' % (i, key), 'needs [x, y, z] in metres')
            try:
                kept[key] = [number(c, 'float', -1000, 1000) for c in pair[key]]
            except ValueError as error:
                raise at('[%d].%s' % (i, key), error)
        out.append(kept)
    return out


def landmarks_schema():
    place = {'type': 'array', 'items': {'type': 'number', 'minimum': -1000, 'maximum': 1000}, 'minItems': 3, 'maxItems': 3}
    return {'type': 'array', 'maxItems': MAX_LANDMARKS, 'default': [],
            'items': {'type': 'object', 'required': ['from', 'to'], 'additionalProperties': False,
                      'properties': {'from': place, 'to': place}},
            'description': 'matching places in metres, from on input 1 and to on input 0 (eye corners, mouth corners, chin): the '
                           'space between them is pulled along'}


def _code(p):
    lines = []
    for pair in p['landmarks']:
        f, t = [', '.join(repr(float(c)) for c in pair[key]) for key in ('from', 'to')]
        lines.append('''{
    vector to = set(%s), goal = set(%s);
    float w = 1 / (length2(@P - to) + 1e-10);
    if (%d) {
        vector low = getbbox_min(0), size = getbbox_size(0), from = getbbox_min(1), wide = getbbox_size(1);
        for (int k = 0; k < 3; k++) to[k] = from[k] + 0.5 * wide[k] + (to[k] - low[k] - 0.5 * size[k]) / ratio[k];
    }
    pull += w * (goal - to);
    pulls += w;
}''' % (t, f, p['align'] == 'bounds'))
    return MOVE % {'bounds': p['align'] == 'bounds', 'landmarks': '\n'.join(lines), 'candidates': p['neighbours'] * SPREAD,
                   'neighbours': p['neighbours'], 'same_side': p['same_side'], 'ridge': RIDGE, 'edge': repr(EDGE),
                   'max_distance': repr(float(p['max_distance'])),
                   'effect': 'inpointgroup(0, "%s", @ptnum)' % p['group'] if p['group'] else '1'}


def inner_nodes(item):
    """The fixed subnet, in the form of sim_spec.inner_nodes()."""
    wrangle = lambda name, code, links: (name, 'attribwrangle', [('class', 'menu', 'point'), ('snippet', 'text', code)], links)
    return [wrangle('mark', MARK, [(0, 'IN', 1)]),
            wrangle('move', _code(item['params']), [(0, 'IN', 0), (1, 'mark', 0)]),
            ('clean', 'attribdelete', [('ptdel', 'text', 'sk_*'), ('vtxdel', 'text', ''), ('primdel', 'text', ''),
                                       ('dtldel', 'text', '')], [(0, 'move', 0)]),
            ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- the same transfer in Python ------------------------------------------------------------------------------------

def box(points):
    low = [min(p[k] for p in points) for k in range(3)]
    return low, [max(p[k] for p in points) - low[k] for k in range(3)]


def facings(points, faces):
    """Unit normal of each point (area weighted), (0, 0, 0) without faces."""
    from sculpt_build import normals
    out = [(0., 0., 0.)] * len(points)
    for f, n in zip(faces, normals(faces, points)):
        for i in f:
            out[i] = tuple(a + b for a, b in zip(out[i], n))
    return [tuple(c / length(n) for c in n) if length(n) > 0 else n for n in out]


def placed(x, p, target_box, source_box):
    """(where x lies on the source, the scale of the differences)."""
    ratio, (low, size), (start, wide) = [1.] * 3, target_box, source_box
    fit = lambda q: q
    if p['align'] == 'bounds':
        ratio = [size[k] / wide[k] if size[k] > 1e-9 and wide[k] > 1e-9 else 1. for k in range(3)]
        fit = lambda q: [start[k] + .5 * wide[k] + (q[k] - low[k] - .5 * size[k]) / ratio[k] for k in range(3)]
    at, pull, pulls = fit(x), [0.] * 3, 0.
    for pair in p['landmarks']:
        d = sub(x, pair['to'])
        w, to = 1. / (dot(d, d) + 1e-10), fit(pair['to'])
        pull = [a + w * (g - t) for a, g, t in zip(pull, pair['from'], to)]
        pulls += w
    return ([a + b / pulls for a, b in zip(at, pull)] if pulls else at), ratio


def neighbours(at, own, points, turned, p):
    """[(distance, point)] nearest first, and whether another point at the rim could have been taken instead."""
    order = sorted((length(sub(at, q)), i) for i, q in enumerate(points))[:p['neighbours'] * SPREAD + 1]
    looked = order[:p['neighbours'] * SPREAD]
    good = [(d, i) for d, i in looked if not p['same_side'] or dot(own, turned[i]) >= 0]
    kept = good[:p['neighbours']]
    after = good[p['neighbours']:] or order[len(looked):]
    tie = bool(kept and after) and after[0][0] - kept[-1][0] <= 1e-5 * (1 + kept[-1][0])
    return kept, tie or any(abs(dot(own, turned[i])) < 1e-3 for _, i in looked)


def fitted(kept, points, at, own):
    """The weight of each kept point; their sum is 1."""
    reach = kept[-1][0] * EDGE + 1e-9
    weights = [((reach - d) / (d + 1e-6 * reach)) ** 2 for d, _ in kept]
    total = sum(weights)
    weights = [w / total for w in weights]
    away = [tuple(c / reach for c in sub(points[i], at)) for _, i in kept]
    middle = tuple(sum(w * a[k] for w, a in zip(weights, away)) for k in range(3))
    if not length(own):
        return weights
    away = [sub(a, middle) for a in away]
    spread = [[sum(w * a[r] * a[c] for w, a in zip(weights, away)) for c in range(3)] for r in range(3)]
    calm = RIDGE * sum(spread[k][k] for k in range(3)) + 1e-6
    x, y, z = [tuple(v + (calm if r == c else 0.) for c, v in enumerate(row)) for r, row in enumerate(spread)]
    along = dot(middle, own)
    to = tuple(along * n - m for m, n in zip(middle, own))
    yz, zx, xy = cross(y, z), cross(z, x), cross(x, y)
    step = tuple(v / dot(x, yz) for v in (dot(to, yz), dot(to, zx), dot(to, xy)))
    return [w * (1 + dot(step, a)) for w, a in zip(weights, away)]


def carried(kept, points, at, own, offsets, ratio, limit):
    if not kept:
        return (0., 0., 0.)
    effect = 1.
    if limit > 0:
        t = min(1., max(0., (kept[0][0] - .5 * limit) / (.5 * limit)))
        effect = 1 - t * t * (3 - 2 * t)
    weights = fitted(kept, points, at, own)
    return tuple(effect * ratio[k] * sum(w * offsets[i][k] for w, (_, i) in zip(weights, kept)) for k in range(3))


# ---- worker ---------------------------------------------------------------------------------------------------------

def warnings(info, size):
    out = []
    if info['missed_points']:
        out.append('points_without_a_source')
    if info['mean_distance'] > FAR * size:
        out.append('far_from_the_source')
    for shape in info['shapes']:
        if shape['max_offset'] < LOST * shape['source_max_offset']:
            out.append(shape['name'] + '_weaker_than_the_source')
        if not sound(shape['faces']):
            out.append(shape['name'] + '_turns_faces_over')
    return out


def check_transfer_cook(hou, item, subnet):
    from shape_keys import _cook, _faces, _positions, _saved, shape_attributes
    p = item['params']
    target, source = [n.geometry() for n in subnet.inputs()[:2]]
    if target is None or source is None:
        raise ValueError('an input did not cook')
    points, cloud = _positions(target), _positions(source)
    faces, source_faces = _faces(hou, target, 'input 0'), _faces(hou, source, 'input 1')
    names = [n[len(PREFIX):] for n in shape_attributes(source)]
    if not 1 <= len(names) <= MAX_SHAPES:
        raise ValueError('input 1 needs 1 to %d saved shapes (morph_<name> from shape_save); it has %d' % (MAX_SHAPES, len(names)))
    both = sorted(set(names) & set(n[len(PREFIX):] for n in shape_attributes(target)))
    if both:
        raise ValueError('both inputs have the saved shape %s: remove or rename one' % ', '.join(both))
    given = dict((name, _saved(hou, source, name, 'input 1')) for name in names)
    if p['group'] and not (target.findPointGroup(p['group']) and target.findPointGroup(p['group']).points()):
        raise ValueError('group %s holds no points of input 0 (it must be a point group)' % p['group'])
    out = _cook(hou, subnet)
    if _positions(out) != points or _faces(hou, out, 'result') != faces:
        raise ValueError('changed the mesh it should only store shapes on')
    got = dict((name, _saved(hou, out, name, 'the result')) for name in names)
    if any(math.isnan(v) or math.isinf(v) for shape in got.values() for q in shape for v in q):
        raise ValueError('gave differences that are not numbers')
    distances = subnet.node('move').geometry().pointFloatAttribValues('sk_distance')
    turned, own = facings(cloud, source_faces), facings(points, faces)
    member = set(q.number() for q in target.findPointGroup(p['group']).points()) if p['group'] else None
    boxes = box(points), box(cloud)
    for i in range(0, len(points), max(1, len(points) // SAMPLES)):
        at, ratio = placed(points[i], p, *boxes)
        kept, unsure = neighbours(at, own[i], cloud, turned, p)
        if unsure:
            continue
        for name in names:
            want = carried(kept, cloud, at, own[i], given[name], ratio, p['max_distance']) if member is None or i in member else (0., 0., 0.)
            most = max(length(o) for o in given[name]) * max(ratio)
            if length(sub(want, got[name][i])) > AGREE * most + 1e-6:
                raise ValueError('shape %s of point %d differs by %.6g m from the check' % (name, i, length(sub(want, got[name][i]))))
    met, parts = [d for d in distances if d >= 0], cloth_report.part_of_points(len(points), faces)
    shapes = [{'name': name, 'max_offset': round(max(length(o) for o in got[name]), 9),
               'source_max_offset': round(max(length(o) for o in given[name]), 9),
               'moved_points': sum(1 for o in got[name] if length(o) > 1e-7),
               'faces': face_check(faces, points, blend(points, [(1., got[name])]), parts)} for name in names]
    info = {'id': item['id'], 'type': TRANSFER, 'points': len(points), 'source_points': len(cloud),
            'missed_points': len(distances) - len(met), 'mean_distance': round(sum(met) / max(1, len(met)), 9),
            'max_distance': round(max(met or [0.]), 9), 'shapes': shapes}
    info['warnings'] = warnings(info, max(boxes[1][1]))
    return info


# ---- parent ---------------------------------------------------------------------------------------------------------

def valid(node, info):
    from shape_keys import FACE_KEYS
    amount = lambda v: type(v) in (int, float) and 0 <= v <= 1e6
    count = lambda v: type(v) is int and v >= 0
    if not isinstance(info, dict) or set(info) != set(KEYS) or info['id'] != node['id'] or info['type'] != TRANSFER:
        return False
    shapes = info['shapes']
    return (count(info['points']) and count(info['source_points']) and count(info['missed_points'])
            and info['missed_points'] <= info['points'] and amount(info['mean_distance']) and amount(info['max_distance'])
            and isinstance(shapes, list) and 1 <= len(shapes) <= MAX_SHAPES
            and all(isinstance(s, dict) and set(s) == set(SHAPE) and amount(s['max_offset']) and amount(s['source_max_offset'])
                    and count(s['moved_points']) and isinstance(s['faces'], dict) and set(s['faces']) == set(FACE_KEYS)
                    and all(count(v) for v in s['faces'].values()) for s in shapes)
            and isinstance(info['warnings'], list)
            and all(s['name'] + '_turns_faces_over' in info['warnings'] for s in shapes if not sound(s['faces'])))
