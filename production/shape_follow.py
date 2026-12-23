"""sop_graph_job node shape_follow: carry detailed parts along with a light closed surface that was moved or simulated.

Input 0 the parts, input 1 the light surface at rest, input 2 the same surface (same points and faces) after it moved, for
example the input and the output of a sim_softbody of an earlier job. Every part point gets one smooth motion from the whole
surface (moving least squares: the rotation and shift that fit the surface points best, the near ones counting most), so
parts that touch stay together and points inside and outside the surface are both carried.

rigid_group keeps hard pieces hard: each piece of it takes only the one rotation and shift that fit its own points best.
pin_group holds ends where they are. Both can fade out into the soft points around them. Order: soft motion, then the rigid
pieces and their fade, then the pins; a rigid piece that holds a pinned point stays where it is.

The node is a subnet of fixed, server-written VEX. The worker then checks the cooked result in plain Python: the topology,
a sample of the soft motion, that the rigid pieces kept their inner distances and that pinned points did not move; and it
reports the gaps between parts and the stretch. Python 2.7 and 3; hou is only touched through objects passed in.
"""
import json
import math
import re
from string import Template

import cloth_report
import rigid_fit
from body_report import is_closed
from rigid_fit import length, sub
from sop_catalog import GROUP_MAKERS

KIND = 'shape_follow'
PARAMS = {KIND: {
    'locality': ('float', 1, 4, 2.),
    'rigid_group': ('groupref', GROUP_MAKERS, 'optional', ''),
    'rigid_pieces': ('enum', ('connected', 'whole', 'name'), None, 'connected'),
    'rigid_falloff': ('float', 0, 5, 0.),
    'pin_group': ('groupref', GROUP_MAKERS, 'optional', ''),
    'pin_falloff': ('float', 0, 5, 0.),
    'joint_distance': ('float', .00001, .05, .0005)}}
MAX_SURFACE = 5000
MAX_WORK = 40000000    # part points x surface points
MAX_PIECES = 200
MAX_LISTED = 64
SAMPLE_WORK = 400000   # part points x surface points of the soft motion computed again in Python
AGREE = 1e-4           # m, plus this share of the parts' size: VEX result against the Python one
NEAR = .0025           # (share of the mean point spacing)^2 below which a surface point stops gaining weight
ANCHORS = 8            # inner distances of a rigid piece are measured from this many of its points
SUMMARY_KEYS = ('id', 'type', 'points', 'surface_points', 'surface_closed', 'max_move', 'rigid', 'pins', 'joints', 'edges',
                'warnings', 'bounds_min', 'bounds_max')
RIGID_KEYS = ('count', 'max_distance_change', 'max_misfit', 'pieces', 'pieces_truncated')
PIECE_KEYS = ('name', 'points', 'fixed', 'turned_degrees', 'moved', 'max_distance_change', 'max_misfit')
PIN_KEYS = ('points', 'max_move')
JOINT_KEYS = ('count', 'pairs', 'max_gap_start', 'max_gap_end', 'joints', 'joints_truncated')
ONE_JOINT = ('parts', 'pairs', 'max_gap_start', 'max_gap_end')

# Which points are rigid and pinned; a primitive group gives its points.
MARK = r'''// fixed part marks: point wrangle; input 0 the parts
function int chosen(string group; int pt) {
    if (group == "") return 0;
    if (inpointgroup(0, group, pt)) return 1;
    foreach (int pr; pointprims(0, pt)) if (inprimgroup(0, group, pr)) return 1;
    return 0;
}
int rigid = chosen("$RIGID", @ptnum), pinned = chosen("$PINS", @ptnum);
i@rf_rigid = rigid; i@rf_pinned = pinned;
i@group_rf_rigid_points = rigid; i@group_rf_pinned_points = pinned;
'''

# The share of the surface each of its points stands for, and the mean spacing of its points.
WEIGH = r'''// fixed surface weights: detail wrangle; input 0 the light surface at rest
int n = npoints(0);
float share[], total = 0;
resize(share, n);
for (int i = 0; i < nprimitives(0); i++) {
    int pp[] = primpoints(0, i);
    vector a = point(0, "P", pp[0]);
    float area = 0;
    for (int k = 1; k < len(pp) - 1; k++) {
        vector b = point(0, "P", pp[k]), c = point(0, "P", pp[k + 1]);
        area += 0.5 * length(cross(b - a, c - a));
    }
    foreach (int p; pp) share[p] = share[p] + area / len(pp);
    total += area;
}
for (int i = 0; i < n; i++) setpointattrib(0, "rf_share", i, share[i] * n / max(total, 1e-30));
setdetailattrib(0, "rf_spacing", sqrt(total / max(n, 1)));
'''

FIELD = r'''// fixed soft motion: point wrangle; input 0 the parts, input 1 the surface at rest with its weights, input 2 moved
$TURN
vector x = @P, cp = 0, cq = 0, ax = 0, ay = 0, az = 0;
float spacing = detail(1, "rf_spacing"), total = 0;
float weight[];
int n = npoints(1);
resize(weight, n);
for (int i = 0; i < n; i++) {
    vector p = point(1, "P", i), q = point(2, "P", i);
    float share = point(1, "rf_share", i);
    p -= x; q -= x;
    float w = share / pow(dot(p, p) / (spacing * spacing) + $NEAR, $LOCALITY);
    weight[i] = w; total += w; cp += w * p; cq += w * q;
}
cp /= total; cq /= total;
for (int i = 0; i < n; i++) {
    vector p = point(1, "P", i), q = point(2, "P", i);
    p -= x + cp; q -= x + cq;
    q *= weight[i] / total;
    ax += p.x * q; ay += p.y * q; az += p.z * q;
}
v@rf_goal = x + cq + qrotate(rf_turn(ax, ay, az), -cp);
'''

PIECES = r'''// fixed rigid pieces, pins and fades: detail wrangle; input 0 the marked parts with their soft goal
$TURN
int n = npoints(0), count = 0, piece[];
int mode = $MODE;  // 0 connected, 1 whole, 2 name
string names[];
for (int i = 0; i < n; i++) push(piece, -1);
for (int i = 0; i < n; i++) {
    int rigid = point(0, "rf_rigid", i);
    if (!rigid || piece[i] >= 0) continue;
    if (mode == 1) { piece[i] = 0; count = 1; continue; }
    if (mode == 2) {
        int around[] = pointprims(0, i);
        string own = "";
        if (len(around)) own = prim(0, "name", around[0]);
        int at = find(names, own);
        if (at < 0) { at = len(names); push(names, own); count++; }
        piece[i] = at;
        continue;
    }
    int todo[] = array(i);
    piece[i] = count;
    while (len(todo)) {
        int at = pop(todo);
        foreach (int j; neighbours(0, at)) {
            int also = point(0, "rf_rigid", j);
            if (also && piece[j] < 0) { piece[j] = count; push(todo, j); }
        }
    }
    count++;
}
int size[], fixed[]; vector cp[], cq[], ax[], ay[], az[]; vector4 turn[];
resize(size, count); resize(fixed, count); resize(cp, count); resize(cq, count);
resize(ax, count); resize(ay, count); resize(az, count);
for (int i = 0; i < n; i++) {
    int k = piece[i];
    if (k < 0) continue;
    vector p = point(0, "P", i), q = point(0, "rf_goal", i);
    int pinned = point(0, "rf_pinned", i);
    size[k] = size[k] + 1; cp[k] = cp[k] + p; cq[k] = cq[k] + q;
    if (pinned) fixed[k] = 1;
}
for (int k = 0; k < count; k++) { cp[k] = cp[k] / size[k]; cq[k] = cq[k] / size[k]; }
for (int i = 0; i < n; i++) {
    int k = piece[i];
    if (k < 0) continue;
    vector p = point(0, "P", i), q = point(0, "rf_goal", i);
    p -= cp[k]; q -= cq[k];
    ax[k] = ax[k] + p.x * q; ay[k] = ay[k] + p.y * q; az[k] = az[k] + p.z * q;
}
for (int k = 0; k < count; k++) {
    vector4 q = {0, 0, 0, 1};
    if (fixed[k]) cq[k] = cp[k];
    else q = rf_turn(ax[k], ay[k], az[k]);
    push(turn, q);
}
for (int i = 0; i < n; i++) {
    vector p = point(0, "P", i), goal = point(0, "rf_goal", i);
    int k = piece[i], pinned = point(0, "rf_pinned", i);
    if (k >= 0) goal = cq[k] + qrotate(turn[k], p - cp[k]);
    else {
        if ($RIGID_FALLOFF > 0) {
            int near = nearpoint(0, "rf_rigid_points", p, $RIGID_FALLOFF);
            if (near >= 0) {
                vector there = point(0, "P", near);
                int o = piece[near];
                vector hard = cq[o] + qrotate(turn[o], p - cp[o]);
                goal = lerp(goal, hard, 1 - smooth(0, $RIGID_FALLOFF, distance(p, there)));
            }
        }
        if (pinned) goal = p;
        else if ($PIN_FALLOFF > 0) {
            int near = nearpoint(0, "rf_pinned_points", p, $PIN_FALLOFF);
            if (near >= 0) {
                vector there = point(0, "P", near);
                goal = lerp(goal, p, 1 - smooth(0, $PIN_FALLOFF, distance(p, there)));
            }
        }
    }
    setpointattrib(0, "rf_piece", i, k);
    setpointattrib(0, "P", i, goal);
}
'''


def check(params):
    for fade, group in (('rigid_falloff', 'rigid_group'), ('pin_falloff', 'pin_group')):
        if params[fade] > 0 and not params[group]:
            raise ValueError('%s fades out around %s: name an upstream group node there' % (fade, group))
    if params['rigid_pieces'] != 'connected' and not params['rigid_group']:
        raise ValueError('rigid_pieces needs rigid_group')


def check_inputs(parts, rest, moved):
    """Request side: projected points of the three inputs."""
    if rest != moved:
        raise ValueError('shape_follow inputs 1 and 2 are the same light surface before and after it moved: they project %d '
                         'and %d points' % (rest, moved))
    if rest > MAX_SURFACE:
        raise ValueError('shape_follow light surface has at most %d points; input 1 projects %d (declare a smaller max_points '
                         'or lighten it)' % (MAX_SURFACE, rest))
    if parts * rest > MAX_WORK:
        raise ValueError('shape_follow part points x surface points must stay within %d (%d x %d asked)' % (MAX_WORK, parts, rest))


def _fill(code, p):
    return Template(code).substitute(
        TURN=rigid_fit.VEX, NEAR=repr(NEAR), LOCALITY=repr(float(p['locality'])), RIGID=str(p['rigid_group']),
        PINS=str(p['pin_group']), MODE={'connected': 0, 'whole': 1, 'name': 2}[p['rigid_pieces']],
        RIGID_FALLOFF=repr(float(p['rigid_falloff'])), PIN_FALLOFF=repr(float(p['pin_falloff'])))


def inner_nodes(item):
    """The fixed subnet, in the form of sim_spec.inner_nodes()."""
    p = item['params']
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', _fill(code, p))],
                                               links)
    return [wrangle('mark', 'point', MARK, [(0, 'IN', 0)]),
            wrangle('weigh', 'detail', WEIGH, [(0, 'IN', 1)]),
            wrangle('field', 'point', FIELD, [(0, 'mark', 0), (1, 'weigh', 0), (2, 'IN', 2)]),
            wrangle('pieces', 'detail', PIECES, [(0, 'field', 0)]),
            ('ungroup', 'groupdelete', [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'),
                                        ('group1', 'text', 'rf_rigid_points rf_pinned_points'), ('removegrp', 'scalar', 0)],
             [(0, 'pieces', 0)]),
            ('clean', 'attribdelete', [('ptdel', 'text', 'N rf_*'), ('vtxdel', 'text', 'N'), ('primdel', 'text', ''),
                                       ('dtldel', 'text', '')], [(0, 'ungroup', 0)]),
            ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- the same motion in Python --------------------------------------------------------------------------------------

def shares(points, faces):
    """(weight of each surface point, mean spacing)."""
    out, total = [0.] * len(points), 0.
    for f in faces:
        area = sum(.5 * length(rigid_fit.cross(sub(points[f[k]], points[f[0]]), sub(points[f[k + 1]], points[f[0]])))
                   for k in range(1, len(f) - 1))
        for p in f:
            out[p] += area / len(f)
        total += area
    if total <= 1e-20:
        raise ValueError('the light surface on input 1 has no area')
    return [v * len(points) / total for v in out], math.sqrt(total / len(points))


def soft_goal(x, rest, moved, share, spacing, locality):
    weights = []
    for p, s in zip(rest, share):
        d = sub(p, x)
        weights.append(s / (rigid_fit.dot(d, d) / (spacing * spacing) + NEAR) ** locality)
    return rigid_fit.place(rigid_fit.fit(rest, moved, weights), x)


def distance_change(before, after):
    """Largest change of the distance between ANCHORS points of a piece and all of its points."""
    step = max(1, len(before) // ANCHORS)
    worst = 0.
    for a in range(0, len(before), step):
        for p, q in zip(before, after):
            worst = max(worst, abs(length(sub(p, before[a])) - length(sub(q, after[a]))))
    return worst


def rigid_report(pieces, names, pinned, before, goals, after):
    """pieces: piece number of each point (-1: soft)."""
    members = {}
    for i, k in enumerate(pieces):
        if k >= 0:
            members.setdefault(k, []).append(i)
    out = []
    for k in sorted(members):
        chosen = members[k]
        a, b = [before[i] for i in chosen], [after[i] for i in chosen]
        q, start, end = rigid_fit.fit(a, b)
        out.append({'name': names[chosen[0]][:64], 'points': len(chosen), 'fixed': any(pinned[i] for i in chosen),
                    'turned_degrees': round(rigid_fit.degrees(q), 4), 'moved': round(length(sub(end, start)), 6),
                    'max_distance_change': round(distance_change(a, b), 9),
                    'max_misfit': round(max(length(sub(goals[i], after[i])) for i in chosen), 6)})
    return {'count': len(out), 'max_distance_change': max([p['max_distance_change'] for p in out] or [0.]),
            'max_misfit': max([p['max_misfit'] for p in out] or [0.]), 'pieces': out[:MAX_LISTED],
            'pieces_truncated': len(out) > MAX_LISTED}


def joint_report(parts, names, before, after, distance):
    """The gaps, before and after, between points of two parts that began within distance of each other."""
    found, all_pairs = {}, cloth_report.seam_pairs(parts, before, distance)
    for a, b in all_pairs:
        found.setdefault(tuple(sorted((parts[a], parts[b]))), []).append((a, b))
    first = {}
    for i, part in enumerate(parts):
        first.setdefault(part, names[i] or 'part%d' % part)
    gap = lambda points, pairs: round(max(length(sub(points[a], points[b])) for a, b in pairs), 6)
    joints = [{'parts': [first[a][:64], first[b][:64]], 'pairs': len(pairs), 'max_gap_start': gap(before, pairs),
               'max_gap_end': gap(after, pairs)} for (a, b), pairs in sorted(found.items())]
    joints.sort(key=lambda j: j['max_gap_start'] - j['max_gap_end'])
    return {'count': len(joints), 'pairs': len(all_pairs), 'max_gap_start': max([j['max_gap_start'] for j in joints] or [0.]),
            'max_gap_end': max([j['max_gap_end'] for j in joints] or [0.]), 'joints': joints[:MAX_LISTED],
            'joints_truncated': len(joints) > MAX_LISTED}


def warnings(info, opened):
    """opened: m a joint may widen before it is named."""
    return [word for word, found in (
        ('surface_not_closed', not info['surface_closed']),
        ('joint_opened', any(j['max_gap_end'] - j['max_gap_start'] > opened for j in info['joints']['joints'])),
        ('edge_stretched_over_50_percent', info['edges']['max_stretch'] > cloth_report.TORN)) if found]


def opened_limit(params):
    return max(.001, 2 * params['joint_distance'])


# ---- worker (hou objects passed in) ---------------------------------------------------------------------------------

def _faces(hou, geo, label):
    faces = []
    for prim in geo.prims():
        if prim.type() != hou.primType.Polygon:
            raise ValueError('shape_follow %s must hold polygons only' % label)
        faces.append([v.point().number() for v in prim.vertices()])
    return faces


def _positions(geo):
    return cloth_report.triples(geo.pointFloatAttribValues('P'))


def _names(hou, geo, faces, count, wanted):
    """The primitive string name of each point's first face, '' without one."""
    names, attribute = [''] * count, geo.findPrimAttrib('name')
    if attribute is None or attribute.dataType() != hou.attribData.String:
        if wanted:
            raise ValueError('rigid_pieces name needs a primitive string attribute name on input 0 (a name node gives one)')
        return names
    values = geo.primStringAttribValues('name')
    for face, value in reversed(list(zip(faces, values))):
        for point in face:
            names[point] = value
    return names


def check_follow_cook(hou, item, subnet):
    """Check the inputs, cook the subnet, compare it with the motion computed here and measure."""
    p = item['params']
    parts, rest, moved = [n.geometry() for n in subnet.inputs()[:3]]
    if any(g is None for g in (parts, rest, moved)):
        raise ValueError('an input did not cook')
    before, cage, cage_after = _positions(parts), _positions(rest), _positions(moved)
    faces, shell = _faces(hou, parts, 'parts (input 0)'), _faces(hou, rest, 'surface (input 1)')
    if len(cage) != len(cage_after) or shell != _faces(hou, moved, 'moved surface (input 2)'):
        raise ValueError('inputs 1 and 2 need the same points and faces in the same order: the light surface before and after '
                         'it moved (%d and %d points)' % (len(cage), len(cage_after)))
    if not before or not faces or len(cage) < 4:
        raise ValueError('needs parts with faces on input 0 and a surface of at least 4 points on input 1')
    check_inputs(len(before), len(cage), len(cage_after))
    names = _names(hou, parts, faces, len(before), p['rigid_pieces'] == 'name')
    share, spacing = shares(cage, shell)
    try:
        subnet.cook(force=True)
    except hou.Error:
        pass  # the failing inner node is named below
    for node in subnet.children():
        if node.errors():
            raise ValueError('%s failed: %s' % (node.name(), node.errors()[0][:300]))
    raw, out = subnet.node('pieces').geometry(), subnet.geometry()
    after, goals = _positions(out), cloth_report.triples(raw.pointFloatAttribValues('rf_goal'))
    if len(after) != len(before) or _faces(hou, out, 'result') != faces:
        raise ValueError('changed the points or faces of the parts')
    if any(math.isnan(v) or math.isinf(v) for q in after for v in q):
        raise ValueError('gave points without a place: check that the light surface has no loose points')
    pieces, pinned = raw.pointIntAttribValues('rf_piece'), raw.pointIntAttribValues('rf_pinned')
    for group, held in (('rigid_group', max(pieces) >= 0), ('pin_group', any(pinned))):
        if p[group] and not held:
            raise ValueError('%s %s holds no points' % (group, p[group]))
    if len(set(pieces) - set((-1,))) > MAX_PIECES:
        raise ValueError('rigid_group makes %d pieces, more than %d' % (len(set(pieces) - set((-1,))), MAX_PIECES))
    size = max(max(q[k] for q in before) - min(q[k] for q in before) for k in range(3))
    agree = AGREE * (1 + size)
    step = max(1, len(before) * len(cage) // SAMPLE_WORK)
    for i in range(0, len(before), step):
        apart = length(sub(goals[i], soft_goal(before[i], cage, cage_after, share, spacing, p['locality'])))
        if apart > agree:
            raise ValueError('the soft motion of point %d differs by %.6g m from the check' % (i, apart))
    numbers = cloth_report.part_of_points(len(before), faces)
    rigid = rigid_report(pieces, names, pinned, before, goals, after)
    if rigid['max_distance_change'] > agree:
        raise ValueError('a rigid piece changed its inner distances by %.6g m' % rigid['max_distance_change'])
    held = [length(sub(before[i], after[i])) for i, v in enumerate(pinned) if v]
    if held and max(held) > agree:
        raise ValueError('a pinned point moved by %.6g m' % max(held))
    box = out.boundingBox()
    info = {'id': item['id'], 'type': KIND, 'points': len(after), 'surface_points': len(cage), 'surface_closed': is_closed(shell),
            'max_move': round(max(length(sub(a, b)) for a, b in zip(before, after)), 6), 'rigid': rigid,
            'pins': {'points': len(held), 'max_move': round(max(held or [0.]), 9)},
            'joints': joint_report(numbers, names, before, after, p['joint_distance']),
            'edges': cloth_report.edges(faces, before, after),
            'bounds_min': list(box.minvec()), 'bounds_max': list(box.maxvec())}
    info['warnings'] = warnings(info, opened_limit(p))
    return info


def checked_follow(hou, item, subnet):
    """check_follow_cook, with every refusal in the one-line form worker_follow_error() hands to the reply."""
    try:
        return check_follow_cook(hou, item, subnet)
    except ValueError as refused:
        raise ValueError('shape_follow node %s: %s' % (item['id'], ' '.join(str(refused).split())))


def worker_follow_error(stderr):
    """Parent: the worker's own shape_follow refusal (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (shape_follow node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


# ---- parent -------------------------------------------------------------------------------------------------------

def has_follow(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') == KIND for n in nodes)


def _valid(node, info):
    keys = lambda value, wanted: isinstance(value, dict) and set(value) == set(wanted)
    amount = lambda v: type(v) in (int, float) and 0 <= v <= 1e6
    if not keys(info, SUMMARY_KEYS) or info['id'] != node['id'] or info['type'] != KIND:
        return False
    p = dict((k, v[3]) for k, v in PARAMS[KIND].items())
    p.update(node.get('params', {}))
    rigid, pins, joints = info['rigid'], info['pins'], info['joints']
    return (type(info['points']) is int and info['points'] > 0 and type(info['surface_points']) is int
            and 4 <= info['surface_points'] <= MAX_SURFACE and type(info['surface_closed']) is bool and amount(info['max_move'])
            and keys(rigid, RIGID_KEYS) and (rigid['count'] > 0) == bool(p['rigid_group']) and rigid['count'] <= MAX_PIECES
            and len(rigid['pieces']) == min(rigid['count'], MAX_LISTED)
            and all(keys(r, PIECE_KEYS) and amount(r['max_distance_change']) and amount(r['max_misfit']) for r in rigid['pieces'])
            and amount(rigid['max_distance_change']) and amount(rigid['max_misfit'])
            and keys(pins, PIN_KEYS) and (pins['points'] > 0) == bool(p['pin_group']) and amount(pins['max_move'])
            and keys(joints, JOINT_KEYS) and len(joints['joints']) == min(joints['count'], MAX_LISTED)
            and all(keys(j, ONE_JOINT) and amount(j['max_gap_start']) and amount(j['max_gap_end']) for j in joints['joints'])
            and keys(info['edges'], cloth_report.EDGE_KEYS) and all(amount(v) for v in info['edges'].values())
            and info['warnings'] == warnings(info, opened_limit(p)))


def verified_follows(request, report):
    """The worker's summaries name exactly the requested shape_follow nodes and are consistent."""
    wanted = [n for n in json.loads(request).get('nodes', []) if n.get('type') == KIND]
    claimed = report.get('shape_follows')
    if not wanted:
        if claimed is not None:
            raise ValueError('Shape follow summary without a shape_follow node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing shape follow summary')
    for node, info in zip(wanted, claimed):
        if not _valid(node, info):
            raise ValueError('Shape follow summary differs from the request: ' + str(node.get('id')))
    return claimed
