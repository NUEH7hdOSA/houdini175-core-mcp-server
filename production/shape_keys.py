"""sop_graph_job nodes shape_save and shape_apply: keep what a deformation changed, and put it on again at any strength.

  shape_save   input 0 the shape before, input 1 the same points after sculpting (or any node that only moves points).
               Returns input 0 with the difference in the point attribute morph_<name>; chain one node per shape.
  shape_apply  moves input 0 by its saved shapes, each times its weight (0 nothing, 0.5 half, 1 all of it), all added to
               the same start. The shapes come from input 0, or from input 1 when another mesh with the same points has them.
  shape_transfer (shape_transfer.py) carries saved shapes to a mesh with other polygons.
  shape_compare (shape_compare.py) colours a shape by where and how much it changed.

Point colours are kept the same way: when one of the two inputs of shape_save has a point colour Cd, their difference goes
into tint_<name> (a mesh without Cd counts as white), and shape_apply adds it to Cd with the same weight.

morph_<name> is the attribute skinned_import makes from blend shapes, and what assembly_job turns into GLB and FBX morph
targets with "morphs": {"prefix": "morph_"}. Every weight is a slider w_<name> on the node, so wedge, keys and references
can drive it. With every weight 0 the points and normals leave the node bit for bit as they came.

The nodes are subnets of fixed VEX. The worker compares the cooked result with the sum computed here and counts the faces
that turned over. Python 2.7 and 3; hou is only touched through objects passed in.
"""
import json
import math
import re

import body_report
import cloth_report
from rigid_fit import length, sub
from shape_compare import ATTRIBUTE as CHANGE, COMPARE, PARAMS as _COMPARE_PARAMS
from sop_catalog import GROUP_MAKERS

SAVE, APPLY, TRANSFER = 'shape_save', 'shape_apply', 'shape_transfer'
KINDS = (SAVE, APPLY, TRANSFER, COMPARE)
PREFIX = 'morph_'
TINT = 'tint_'     # not morph_*, so that no exporter takes a colour for a movement
SLIDER = 'w_'
MAX_SHAPES = 16
LOWEST, HIGHEST = -1., 2.
NAME = r'^[A-Za-z][A-Za-z0-9_]{0,23}$'
PARAMS = {SAVE: {'name': ('text', 24, NAME, '')},
          APPLY: {'weights': ('shapeweights', None, None, {}), 'keep_shapes': ('int', 0, 1, 0)},
          TRANSFER: {'align': ('enum', ('none', 'bounds'), None, 'none'), 'landmarks': ('landmarks', None, None, []),
                     'neighbours': ('int', 1, 64, 12), 'max_distance': ('float', 0, 50, 0.),
                     'same_side': ('int', 0, 1, 1), 'group': ('groupref', GROUP_MAKERS, 'optional', '')},
          COMPARE: _COMPARE_PARAMS}
AGREE = 1e-5    # m, plus this share of the size: cooked points against the sum computed in Python
MOVED = 1e-7    # m
TINTED = 1e-6   # colour value
STEPS = 10      # safe_share is searched in tenths of the asked weights
FACE_KEYS = ('count', 'turned', 'folded_edges', 'collapsed')
COMMON = ('id', 'type', 'points', 'max_move', 'moved_points', 'max_error', 'faces', 'color', 'warnings')
COLOR_KEYS = ('changed_points', 'max_change', 'mean_change')
KEYS = {SAVE: COMMON + ('name', 'attribute'), APPLY: COMMON + ('shapes', 'unchanged', 'safe_share')}
SHAPE_KEYS = ('name', 'weight', 'max_offset')

SAVE_CODE = r'''// fixed difference: point wrangle; input 0 the shape before, input 1 after
vector after = point(1, "P", @ptnum);
v@%(attribute)s = after - @P;
setattribtypeinfo(0, "point", "%(attribute)s", "vector");
if (haspointattrib(0, "Cd") || haspointattrib(1, "Cd")) {
    vector old = 1, new = 1;
    if (haspointattrib(0, "Cd")) old = point(0, "Cd", @ptnum);
    if (haspointattrib(1, "Cd")) new = point(1, "Cd", @ptnum);
    setpointattrib(0, "%(tint)s", @ptnum, new - old);
}
'''

# The normals turn with the surface around each point, so hard edges stay hard; untouched places keep their exact N.
TURN = r'''// fixed turn of the surface: point wrangle; input 0 the moved shape, input 1 the shape before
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
    return sum;
}
vector before = facing(1, @ptnum), after = facing(0, @ptnum);
vector4 turn = {0, 0, 0, 1};
if (length(before) > 0 && length(after) > 0 && distance(before, after) > 0)
    turn = dihedral(normalize(before), normalize(after));
p@sk_turn = turn;
if (haspointattrib(0, "N") && (turn.x != 0 || turn.y != 0 || turn.z != 0)) {
    vector n = point(0, "N", @ptnum);
    setpointattrib(0, "N", @ptnum, qrotate(turn, n));
}
'''

CORNERS = r'''// fixed turn of corner normals: primitive wrangle; input 0 the moved shape with its turns
if (hasvertexattrib(0, "N")) {
    int pp[] = primpoints(0, @primnum);
    for (int i = 0; i < len(pp); i++) {
        vector4 turn = point(0, "sk_turn", pp[i]);
        if (turn.x == 0 && turn.y == 0 && turn.z == 0) continue;
        vector n = vertex(0, "N", vertexindex(0, @primnum, i));
        setvertexattrib(0, "N", @primnum, i, qrotate(turn, n));
    }
}
'''


# ---- request --------------------------------------------------------------------------------------------------------

def check_weights(value):
    """{"name": weight}"""
    from input_errors import InputError
    from schema import number
    if not isinstance(value, dict) or not 1 <= len(value) <= MAX_SHAPES:
        raise ValueError('weights needs 1 to %d entries {"shape name": weight}' % MAX_SHAPES)
    out = {}
    for name in sorted(value):
        if not re.match(NAME[:-1] + r'\Z', name):
            raise ValueError('a shape name has 1-24 letters, digits or _ and starts with a letter (without morph_), got %r'
                             % str(name)[:40])
        try:
            out[str(name)] = number(value[name], 'float', LOWEST, HIGHEST)
        except ValueError as error:
            raise InputError('.' + str(name), str(error), allowed_min=LOWEST, allowed_max=HIGHEST)
    return out


def weights_schema():
    return {'type': 'object', 'minProperties': 1, 'maxProperties': MAX_SHAPES,
            'additionalProperties': {'type': 'number', 'minimum': LOWEST, 'maximum': HIGHEST},
            'description': 'saved shape name (without morph_) -> strength: 0 none, 0.5 half, 1 as saved, below 0 the opposite, '
                           'up to 2 exaggerated. Each is also a slider w_<name> that wedge and node_ops can drive'}


def check(kind, params):
    if kind == SAVE and (not params['name'] or params['name'].endswith('\n')):
        raise ValueError('shape_save needs a name for the shape, for example "face_wide"')


def controls(item):
    """The sliders on the subnet, in the form of sop_controls.settings()."""
    if item['type'] != APPLY:
        return []
    return [(SLIDER + name, 'scalar', weight) for name, weight in sorted(item['params']['weights'].items())]


def hints(index, node, above):
    """Estimate: weights for shapes that no upstream node saves, when every source of shapes is in this job."""
    if node['type'] != APPLY:
        return []
    outside = ('job_output', 'file_import', 'alembic_import', 'user_hda0', 'user_hda1', 'user_hda2', 'vex_wrangle', 'vex_wrangle2',
               'attrib_vop')
    if any(n['type'] in outside + (TRANSFER,) for n in above):
        return []
    saved = set(n['params']['name'] for n in above if n['type'] == SAVE)
    return [{'path': 'nodes[%d].params.weights.%s' % (index, name),
             'hint': 'no upstream shape_save has this name, so the job would stop; saved here: %s' % (', '.join(sorted(saved)) or 'none')}
            for name in sorted(node['params']['weights']) if name not in saved]


def apply_code(names, source):
    lines = ['// fixed sum of saved shapes: point wrangle; input %d has the shapes' % source, 'vector move = 0, tint = 0;',
             'int tinted = 0;']
    for name in names:
        lines += ['{', '    float weight = chf("../%s%s");' % (SLIDER, name),
                  '    vector shape = point(%d, "%s%s", @ptnum);' % (source, PREFIX, name),
                  '    if (weight != 0) move += weight * shape;',
                  '    if (weight != 0 && haspointattrib(%d, "%s%s")) {' % (source, TINT, name),
                  '        vector color = point(%d, "%s%s", @ptnum);' % (source, TINT, name),
                  '        tint += weight * color;', '        tinted = 1;', '    }', '}']
    return '\n'.join(lines + ['if (length(move) > 0) @P += move;', 'if (tinted) {', '    vector old = 1;',
                              '    if (haspointattrib(0, "Cd")) old = point(0, "Cd", @ptnum);',
                              '    if (length(tint) > 0 || !haspointattrib(0, "Cd")) setpointattrib(0, "Cd", @ptnum, max(old + tint, {0, 0, 0}));',
                              '}', ''])


def inner_nodes(item, second=False):
    """The fixed subnet, in the form of sim_spec.inner_nodes(); second: input 1 is connected."""
    p = item['params']
    if item['type'] == TRANSFER:
        from shape_transfer import inner_nodes as transfer_nodes
        return transfer_nodes(item)
    if item['type'] == COMPARE:
        from shape_compare import inner_nodes as compare_nodes
        return compare_nodes(item)
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)
    if item['type'] == SAVE:
        return [wrangle('difference', 'point', SAVE_CODE % {'attribute': PREFIX + p['name'], 'tint': TINT + p['name']}, [(0, 'IN', 0), (1, 'IN', 1)]),
                ('output0', 'output', [], [(0, 'difference', 0)])]
    names = sorted(p['weights'])
    away = 'sk_turn' if p['keep_shapes'] else 'sk_turn %s* %s*' % (PREFIX, TINT)
    return [wrangle('add', 'point', apply_code(names, 1 if second else 0), [(0, 'IN', 0)] + ([(1, 'IN', 1)] if second else [])),
            wrangle('turn', 'point', TURN, [(0, 'add', 0), (1, 'IN', 0)]),
            wrangle('corners', 'primitive', CORNERS, [(0, 'turn', 0)]),
            ('clean', 'attribdelete', [('ptdel', 'text', away), ('vtxdel', 'text', ''), ('primdel', 'text', ''),
                                       ('dtldel', 'text', '')], [(0, 'corners', 0)]),
            ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- measuring (plain lists) ----------------------------------------------------------------------------------------

def blend(points, shapes, share=1.):
    """points moved by shapes [(weight, offsets)], every weight times share."""
    out = []
    for i, p in enumerate(points):
        out.append(tuple(p[k] + share * sum(w * offsets[i][k] for w, offsets in shapes) for k in range(3)))
    return out


def face_check(faces, before, after, parts=None):
    """turned and folded_edges as in body_report; collapsed: faces that had an area and lost it."""
    if parts is None:
        parts = cloth_report.part_of_points(len(before), faces)
    found = body_report.face_changes(faces, before, after, parts)
    found['collapsed'] = sum(1 for a, b in zip(body_report._normals(faces, before), body_report._normals(faces, after)) if a and not b)
    return found


def sound(found):
    return not (found['turned'] or found['folded_edges'] or found['collapsed'])


def color_change(before, after):
    """How far the colours of the points went; None when neither side has any."""
    if before is None and after is None:
        return None
    white = [(1., 1., 1.)] * len(before or after)
    far = [max(abs(x - y) for x, y in zip(a, b)) for a, b in zip(before or white, after or white)]
    return {'changed_points': sum(1 for v in far if v > TINTED), 'max_change': round(max(far), 6),
            'mean_change': round(sum(far) / len(far), 6)}


def safe_share(faces, points, shapes, parts):
    """The largest tenth of the asked weights up to which no face turns, folds or collapses."""
    for step in range(1, STEPS):
        if not sound(face_check(faces, points, blend(points, shapes, step / float(STEPS)), parts)):
            return (step - 1) / float(STEPS)
    return (STEPS - 1) / float(STEPS)


def warnings(info):
    faces = info['faces']
    return [word for word, found in (('faces_turned_over', faces['turned']), ('faces_folded', faces['folded_edges']),
                                     ('faces_collapsed', faces['collapsed'])) if found]


def combinations(names):
    """Each morph alone, every two together, and all of them."""
    out = [(n,) for n in names] + [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    return out + ([tuple(names)] if len(names) > 2 else [])


def combination_report(faces, points, shapes, most):
    """assembly_job: do faces turn over when morphs are used alone, in pairs or all together at weight 1?
    shapes: [(name, offsets)]; at most `most` face checks (faces x combinations) are made, singles and pairs first."""
    parts = cloth_report.part_of_points(len(points), faces)
    wanted, by_name, bad, done = combinations([n for n, _ in shapes]), dict(shapes), [], 0
    for names in wanted:
        if done and (done + 1) * len(faces) > most:
            break
        found = face_check(faces, points, blend(points, [(1., by_name[n]) for n in names]), parts)
        done += 1
        if not sound(found):
            bad.append(dict(found, morphs=list(names)))
    return {'checked': done, 'combinations': len(wanted), 'bad_count': len(bad), 'bad': bad[:32]}


# ---- worker (hou objects passed in) ---------------------------------------------------------------------------------

def add_sliders(hou, node, item):
    """The weights as parameters of the subnet; sop_controls.apply_settings then sets them."""
    for name, _, _ in controls(item):
        node.addSpareParmTuple(hou.FloatParmTemplate(name, name[len(SLIDER):], 1, default_value=(0.,), min=0., max=1.))


def _faces(hou, geo, label):
    faces = []
    for prim in geo.prims():
        if prim.type() != hou.primType.Polygon:
            raise ValueError('%s must hold polygons only' % label)
        faces.append([v.point().number() for v in prim.vertices()])
    if not faces:
        raise ValueError('%s holds no faces' % label)
    return faces


def _positions(geo):
    return cloth_report.triples(geo.pointFloatAttribValues('P'))


def _saved(hou, geo, name, label):
    attribute = geo.findPointAttrib(PREFIX + name)
    if attribute is None:
        have = sorted(a.name()[len(PREFIX):] for a in geo.pointAttribs() if a.name().startswith(PREFIX))
        raise ValueError('%s has no saved shape %s; it has: %s' % (label, name, ', '.join(have[:MAX_SHAPES]) or 'none'))
    if attribute.size() != 3 or attribute.dataType() != hou.attribData.Float:
        raise ValueError('%s of %s is not a 3-float point attribute' % (PREFIX + name, label))
    return cloth_report.triples(geo.pointFloatAttribValues(PREFIX + name))


def _colors(geo, name='Cd'):
    attribute = geo.findPointAttrib(name)
    return None if attribute is None or attribute.size() != 3 else cloth_report.triples(geo.pointFloatAttribValues(name))


def _tinted(base, tints):
    """The colours shape_apply must give: tints [(weight, differences or None)]."""
    used = [(w, t) for w, t in tints if w and t is not None]
    if not used:
        return base
    return [tuple(max(0., v) for v in q) for q in blend(base or [(1., 1., 1.)] * len(used[0][1]), used)]


def _normals(geo):
    out = []
    if geo.findPointAttrib('N') is not None:
        out.append(tuple(geo.pointFloatAttribValues('N')))
    if geo.findVertexAttrib('N') is not None:
        out.append(tuple(geo.vertexFloatAttribValues('N')))
    return out


def _cook(hou, subnet):
    try:
        subnet.cook(force=True)
    except hou.Error:
        pass  # the failing inner node is named below
    for node in subnet.children():
        if node.errors():
            raise ValueError('%s failed: %s' % (node.name(), node.errors()[0][:300]))
    return subnet.geometry()


def _same_points(hou, first, second, faces, whole):
    """input 1 must be the same mesh; whole: compare the faces too."""
    if len(first.points()) != len(second.points()) or (whole and _faces(hou, second, 'input 1') != faces):
        raise ValueError('inputs 0 and 1 need the same points and faces in the same order (%d and %d points): sculpt, '
                         'sculpt_mirror and xform keep them; voxel_remesh, subdivide, polyreduce and fuse do not, so put those '
                         'before the place where the two inputs part, or carry the shape over with shape_transfer' % (len(first.points()), len(second.points())))


def check_shape_cook(hou, item, subnet):
    """Check the inputs, cook the subnet, compare it with the sum computed here and measure."""
    kind, p = item['type'], item['params']
    if kind == TRANSFER:
        from shape_transfer import check_transfer_cook
        return check_transfer_cook(hou, item, subnet)
    if kind == COMPARE:
        from shape_compare import check_compare_cook
        return check_compare_cook(hou, item, subnet)
    feeds = [n.geometry() for n in subnet.inputs() if n is not None]
    if any(g is None for g in feeds):
        raise ValueError('an input did not cook')
    base = feeds[0]
    points, faces = _positions(base), _faces(hou, base, 'input 0')
    if len(feeds) > 1:
        _same_points(hou, base, feeds[1], faces, True)
    if kind == SAVE:
        if base.findPointAttrib(PREFIX + p['name']) is not None:
            raise ValueError('input 0 already has a saved shape %s: give this one another name' % p['name'])
        goal = _positions(feeds[1])
        shapes = [(1., [sub(b, a) for a, b in zip(points, goal)])]
    else:
        source, label = feeds[-1], 'input %d' % (len(feeds) - 1)
        shapes = [(w, _saved(hou, source, name, label)) for name, w in sorted(p['weights'].items())]
        goal = blend(points, shapes)
    out = _cook(hou, subnet)
    if len(out.points()) != len(points) or _faces(hou, out, 'result') != faces:
        raise ValueError('changed the points or faces')
    after = _positions(out)
    if any(math.isnan(v) or math.isinf(v) for q in after for v in q):
        raise ValueError('gave points without a place')
    result = after if kind == APPLY else blend(after, [(1., _saved(hou, out, p['name'], 'the result'))])
    if kind == SAVE and after != points:
        raise ValueError('moved the shape it should only store the difference on')
    size = max(max(q[k] for q in points) - min(q[k] for q in points) for k in range(3))
    error = max(length(sub(a, b)) for a, b in zip(goal, result))
    if error > AGREE * (1 + size):
        raise ValueError('differs from the check by %.6g m' % error)
    moves = [length(sub(a, b)) for a, b in zip(points, result)]
    old = _colors(base)
    if kind == SAVE:
        new, tint = _colors(feeds[1]), _colors(out, TINT + p['name'])
        shown = color_change(old, new)
        wrong = color_change([sub(b, a) for a, b in zip(old or [(1., 1., 1.)] * len(points), new or [(1., 1., 1.)] * len(points))]
                             if shown else None, tint)
    else:
        new = _colors(out)
        shown = color_change(old, new)
        wrong = color_change(_tinted(old, [(w, _colors(source, TINT + name)) for name, w in sorted(p['weights'].items())]), new)
    if wrong and wrong['max_change'] > 1e-4:
        raise ValueError('the colours differ from the check by %.6g' % wrong['max_change'])
    if kind == SAVE and max(moves) <= MOVED and not (shown and shown['changed_points']):
        raise ValueError('inputs 0 and 1 have the same shape and point colours, so there is no difference to save as %s' % p['name'])
    parts = cloth_report.part_of_points(len(points), faces)
    info = {'id': item['id'], 'type': kind, 'points': len(points), 'max_move': round(max(moves), 9),
            'moved_points': sum(1 for m in moves if m > MOVED), 'max_error': round(error, 9),
            'faces': face_check(faces, points, result, parts), 'color': shown}
    if kind == SAVE:
        info.update(name=p['name'], attribute=PREFIX + p['name'])
    else:
        zero = not any(p['weights'].values())
        info['unchanged'] = after == points and _normals(base) == _normals(out) and old == new
        if zero and not info['unchanged']:
            raise ValueError('every weight is 0, but the shape is not exactly the one that came in')
        info['shapes'] = [{'name': name, 'weight': w, 'max_offset': round(max(length(o) for o in offsets), 9)}
                          for (name, w), (_, offsets) in zip(sorted(p['weights'].items()), shapes)]
        info['safe_share'] = 1. if sound(info['faces']) else safe_share(faces, points, shapes, parts)
    info['warnings'] = warnings(info)
    return info


def checked_shape(hou, item, subnet):
    """check_shape_cook, with every refusal in the one-line form worker_shape_error() hands to the reply."""
    try:
        return check_shape_cook(hou, item, subnet)
    except ValueError as refused:
        raise ValueError('%s node %s: %s' % (item['type'], item['id'], ' '.join(str(refused).split())))


def shape_attributes(geometry):
    """Names of the saved shapes on hou.Geometry; the static GLB of sop_graph_job leaves them out."""
    return sorted(a.name() for a in geometry.pointAttribs() if a.name().startswith(PREFIX))


def tint_attributes(geometry):
    return sorted(a.name() for a in geometry.pointAttribs() if a.name().startswith(TINT) or a.name() == CHANGE)


# ---- parent ---------------------------------------------------------------------------------------------------------

def worker_shape_error(stderr):
    """The worker's own refusal (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: ((?:shape_save|shape_apply|shape_transfer|shape_compare) node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def has_shapes(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') in KINDS for n in nodes)


def _valid_color(value, points):
    return value is None or (isinstance(value, dict) and set(value) == set(COLOR_KEYS) and type(value['changed_points']) is int
                             and 0 <= value['changed_points'] <= points
                             and all(type(value[k]) in (int, float) and 0 <= value[k] <= 1e6 for k in ('max_change', 'mean_change')))


def _valid(node, info):
    keys = lambda value, wanted: isinstance(value, dict) and set(value) == set(wanted)
    amount = lambda v: type(v) in (int, float) and 0 <= v <= 1e6
    count = lambda v: type(v) is int and v >= 0
    kind = node['type']
    if kind == TRANSFER:
        from shape_transfer import valid as valid_transfer
        return valid_transfer(node, info)
    if kind == COMPARE:
        from shape_compare import valid as valid_compare
        return valid_compare(node, info)
    if not keys(info, KEYS[kind]) or info['id'] != node['id'] or info['type'] != kind:
        return False
    if not (count(info['points']) and count(info['moved_points']) and info['moved_points'] <= info['points']
            and amount(info['max_move']) and amount(info['max_error']) and keys(info['faces'], FACE_KEYS)
            and all(count(v) for v in info['faces'].values()) and _valid_color(info['color'], info['points']) and info['warnings'] == warnings(info)):
        return False
    if kind == SAVE:
        return info['name'] == node['params']['name'] and info['attribute'] == PREFIX + info['name'] \
            and (info['moved_points'] > 0 or bool(info['color'] and info['color']['changed_points']))
    wanted = sorted(node['params']['weights'].items())
    return (type(info['unchanged']) is bool and (info['unchanged'] or any(w for _, w in wanted))
            and isinstance(info['shapes'], list) and all(keys(s, SHAPE_KEYS) and amount(s['max_offset']) for s in info['shapes'])
            and [(s['name'], s['weight']) for s in info['shapes']] == wanted
            and amount(info['safe_share']) and (info['safe_share'] == 1.) == sound(info['faces']))


def verified_shapes(request, report):
    """The worker's summaries name exactly the requested nodes and are consistent."""
    wanted = [n for n in json.loads(request).get('nodes', []) if n.get('type') in KINDS]
    claimed = report.get('shape_keys')
    if not wanted:
        if claimed is not None:
            raise ValueError('Shape key summary without a shape_* node of shape_keys')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing shape key summary')
    for node, info in zip(wanted, claimed):
        if not _valid(node, info):
            raise ValueError('Shape key summary differs from the request: ' + str(node.get('id')))
    return claimed
