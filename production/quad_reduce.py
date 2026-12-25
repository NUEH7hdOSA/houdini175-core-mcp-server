"""sop_graph_job node quad_reduce: fewer polygons, still quads, and the same look.

PolyReduce 2.0 in its quad mode does the collapsing. This node puts around it what keeps the look and proves it:

  side     where the material, the name or a primitive group changes, the border counts as a seam (so do uv seams)
  join     a triangulated model (GLB, FBX) is first put back into quads: two triangles that make a good convex quad
  crease   edges sharper than crease_angle hold on to their place
  reduce   goal look: the worker looks for the smallest count of faces that stays within max_deviation (and max_uv_shift);
           goal count: about the asked number of faces
  shade    every corner takes the normal of the old surface at its place, so light falls on it as before

The worker measures the result against the input in both directions (quad_measure.py).  The number of faces it chose is the
parameter finalcount of the inner node reduce, and is in the report.  Python 2.7 and 3; hou is only touched through objects
passed in.
"""
import json
import math
import re

import quad_measure as measure
from sop_catalog import GROUP_MAKERS

KIND = 'quad_reduce'
PARAMS = {KIND: {'goal': ('enum', ('look', 'count'), None, 'look'), 'max_deviation': ('float', .001, 20, .2),
                 'max_uv_shift': ('float', .01, 100, 1.), 'count': ('int', 4, 40000, 1000),
                 'join_triangles': ('int', 0, 1, 1), 'crease_angle': ('float', 1, 180, 40.),
                 'detail_group': ('groupref', GROUP_MAKERS, 'optional', ''), 'detail_weight': ('float', .1, 100, 10.),
                 'keep_normals': ('int', 0, 1, 1)}}
KEYS = ('id', 'type', 'points_before', 'faces_before', 'before', 'joined_triangles', 'before_joined', 'points', 'faces', 'after', 'kept_percent',
        'deviation', 'uv_shift', 'flipped_faces', 'material_mismatch', 'lost_attributes', 'tries', 'warnings')
SIDES = ('quads', 'triangles', 'others', 'quad_share')
MIN_FACES = 4
SEARCH = 12           # cooks of the search
STEP = 1.06           # goal count: how much more to ask for when the exact number brings triangles or turned faces
SAMPLES = 2500        # places compared during the search; the final check takes FINAL
FINAL = 20000
JOIN_ANGLE = 30       # degrees two triangles may bend and still become one quad
CREASE_WEIGHT = 5.
MISMATCH = .02        # share of faces on another material than the surface under them

SIDE = r'''// fixed borders to keep: vertex wrangle
string key = "";
foreach (string name; {"shop_materialpath", "name", "path"})
    if (hasprimattrib(0, name)) { string value = prim(0, name, @primnum); key += value + "|"; }
string groups[] = detailintrinsic(0, "primitivegroups");
foreach (string name; groups) key += inprimgroup(0, name, @primnum) ? "1" : "0";
i@qr_side = random_shash(key) % 1000003;
'''
JOIN = r'''// fixed pairing of triangles: detail wrangle; marks the edges to take away as qr_join
int n = nprimitives(0), uvs = hasvertexattrib(0, "uv");
int mate[], beside[], seen[], via[];
resize(mate, n); resize(beside, 3 * n); resize(seen, n); resize(via, n);
for (int i = 0; i < n; i++) { mate[i] = -1; seen[i] = -1; via[i] = -1; }
for (int i = 0; i < 3 * n; i++) beside[i] = -1;
float costs[];
int firsts[], seconds[];
if (npoints(0) > 1) setedgegroup(0, "qr_join", 0, 1, 0);
for (int pr = 0; pr < n; pr++) {
    if (primvertexcount(0, pr) != 3) continue;
    int h = primhedge(0, pr);
    for (int k = 0; k < 3; k++) {
        int here = h;
        h = hedge_next(0, h);
        if (hedge_equivcount(0, here) != 2) continue;
        int there = hedge_nextequiv(0, here), other = hedge_prim(0, there);
        if (other <= pr || primvertexcount(0, other) != 3) continue;
        int a = hedge_srcpoint(0, here), b = hedge_dstpoint(0, here);
        if (hedge_srcpoint(0, there) != b) continue;
        int va = hedge_srcvertex(0, here), vb = hedge_dstvertex(0, here), wb = hedge_srcvertex(0, there), wa = hedge_dstvertex(0, there);
        if (vertex(0, "qr_side", va) != vertex(0, "qr_side", wa)) continue;
        if (uvs) {
            vector ua = vertex(0, "uv", va), ub = vertex(0, "uv", vb), ta = vertex(0, "uv", wa), tb = vertex(0, "uv", wb);
            if (distance(ua, ta) > 1e-5 || distance(ub, tb) > 1e-5) continue;
        }
        vector q[];
        resize(q, 4);
        q[0] = point(0, "P", a); q[1] = point(0, "P", hedge_presrcpoint(0, there));
        q[2] = point(0, "P", b); q[3] = point(0, "P", hedge_presrcpoint(0, here));
        vector one = normalize(cross(q[2] - q[0], q[3] - q[0])), two = normalize(cross(q[1] - q[0], q[2] - q[0]));
        if (dot(one, two) < %(join)s) continue;
        vector up = normalize(one + two);
        float worst = 0;
        int good = 1;
        for (int c = 0; c < 4; c++) {
            vector back = normalize(q[(c + 3) %% 4] - q[c]), on = normalize(q[(c + 1) %% 4] - q[c]);
            worst = max(worst, abs(dot(back, on)));
            if (dot(cross(on, back), up) < .15) good = 0;
        }
        if (!good) continue;
        push(costs, worst + 1 - dot(one, two));
        push(firsts, pr);
        push(seconds, other);
        for (int s = 0; s < 3; s++) if (beside[3 * pr + s] < 0) { beside[3 * pr + s] = other; break; }
        for (int s = 0; s < 3; s++) if (beside[3 * other + s] < 0) { beside[3 * other + s] = pr; break; }
    }
}
int order[] = argsort(costs);
foreach (int i; order) {
    int a = firsts[i], b = seconds[i];
    if (mate[a] < 0 && mate[b] < 0) { mate[a] = b; mate[b] = a; }
}
// a triangle left alone looks for another one along a chain of pairs, which then all change partners
for (int start = 0; start < n; start++) {
    if (mate[start] >= 0 || beside[3 * start] < 0) continue;
    int line[], found = -1;
    line = {};
    push(line, start);
    seen[start] = start;
    for (int at = 0; at < len(line) && at < 400 && found < 0; at++) {
        int x = line[at];
        for (int s = 0; s < 3; s++) {
            int y = beside[3 * x + s];
            if (y < 0) break;
            if (seen[y] == start) continue;
            seen[y] = start;
            via[y] = x;
            if (mate[y] < 0) { found = y; break; }
            seen[mate[y]] = start;
            push(line, mate[y]);
        }
    }
    while (found >= 0) {
        int x = via[found], next = mate[x];
        mate[x] = found;
        mate[found] = x;
        found = x == start ? -1 : next;
    }
}
int joined = 0;
for (int pr = 0; pr < n; pr++) {
    if (mate[pr] < pr) continue;
    int h = primhedge(0, pr);
    for (int k = 0; k < 3; k++) {
        if (hedge_equivcount(0, h) == 2 && hedge_prim(0, hedge_nextequiv(0, h)) == mate[pr]) {
            setedgegroup(0, "qr_join", hedge_srcpoint(0, h), hedge_dstpoint(0, h), 1);
            joined++;
            break;
        }
        h = hedge_next(0, h);
    }
}
i@qr_joined = joined;
'''
CREASE = r'''// fixed sharp edges: detail wrangle; marks them as qr_crease
if (npoints(0) > 1) setedgegroup(0, "qr_crease", 0, 1, 0);
for (int pr = 0; pr < nprimitives(0); pr++) {
    int h = primhedge(0, pr);
    vector own = prim_normal(0, pr, {.5, .5, 0});
    for (int k = 0; k < primvertexcount(0, pr); k++) {
        if (hedge_equivcount(0, h) == 2) {
            int other = hedge_prim(0, hedge_nextequiv(0, h));
            if (other > pr && dot(own, prim_normal(0, other, {.5, .5, 0})) < %(crease)s)
                setedgegroup(0, "qr_crease", hedge_srcpoint(0, h), hedge_dstpoint(0, h), 1);
        }
        h = hedge_next(0, h);
    }
}
'''
DETAIL = r'''// fixed density: point wrangle
f@qr_detail = %(chosen)s;
'''
SHADE = r'''// fixed normals of the old surface: vertex wrangle; input 1 the mesh before
if (haspointattrib(1, "N") || hasvertexattrib(1, "N")) {
    vector middle = 0;
    int around[] = primpoints(0, @primnum);
    foreach (int pt; around) middle += point(0, "P", pt) / len(around);
    int face;
    vector where, own = prim_normal(0, @primnum, {.5, .5, 0});
    xyzdist(1, lerp(@P, middle, .02), face, where);
    vector normal = primuv(1, "N", face, where);
    if (length(normal) < 1e-6 || dot(normal, own) < 0) normal = own;
    setvertexattrib(0, "N", @primnum, @vtxnum - primvertex(0, @primnum, 0), normalize(normal));
    setattribtypeinfo(0, "vertex", "N", "normal");
}
'''


# ---- request --------------------------------------------------------------------------------------------------------

def check(p):
    if p['goal'] == 'count' and p['count'] < MIN_FACES:
        raise ValueError('count needs at least %d faces' % MIN_FACES)


def hints(index, node, given):
    p, out = node['params'], []
    say = lambda key, text: out.append({'path': 'nodes[%d].params.%s' % (index, key), 'hint': text})
    if p['goal'] == 'look' and 'count' in given:
        say('count', 'count is ignored with goal look, which finds the number itself; set goal count for a number of your own')
    if 'detail_weight' in given and not p['detail_group']:
        say('detail_weight', 'detail_weight only works with a detail_group')
    return out


def inner_nodes(item):
    """The fixed subnet, in the form of sim_spec.inner_nodes(). finalcount is left out: the worker sets it."""
    p = item['params']
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)
    cosine = lambda degrees: '%.9f' % math.cos(math.radians(degrees))
    nodes, last = [wrangle('side', 'vertex', SIDE, [(0, 'IN', 0)])], 'side'
    if p['join_triangles']:
        nodes += [wrangle('pairs', 'detail', JOIN % {'join': cosine(min(JOIN_ANGLE, p['crease_angle']))}, [(0, 'side', 0)]),
                  ('join', 'dissolve::2.0', [('group', 'text', 'qr_join'), ('invertsel', 'menu', 'delete'), ('reminlinepts', 'scalar', 0),
                                             ('remunusedpts', 'scalar', 0), ('bridge', 'menu', 'bridge')], [(0, 'pairs', 0)])]
        last = 'join'
    nodes.append(wrangle('crease', 'detail', CREASE % {'crease': cosine(p['crease_angle'])}, [(0, last, 0)]))
    chosen = 'inpointgroup(0, "%s", @ptnum)' % p['detail_group'] if p['detail_group'] else '0'
    nodes += [wrangle('detail', 'point', DETAIL % {'chosen': chosen}, [(0, 'crease', 0)]),
              ('reduce', 'polyreduce::2.0', [
                  ('group', 'text', ''), ('target', 'menu', 'poly_count'), ('reducepassedtarget', 'scalar', 0),
                  ('originalpoints', 'scalar', 0), ('preservequads', 'scalar', 1), ('seamattribs', 'text', '* ^N'),
                  ('softfeatureedges', 'text', 'qr_crease'), ('softfeatureedgeweight', 'scalar', CREASE_WEIGHT),
                  ('useretainattrib', 'scalar', int(bool(p['detail_group']))), ('retainattrib', 'text', 'qr_detail'),
                  ('retainattribweight', 'scalar', float(p['detail_weight']))], [(0, 'detail', 0)]),
              ('bare', 'attribdelete', [('ptdel', 'text', 'N qr_*'), ('vtxdel', 'text', 'N qr_*'), ('primdel', 'text', 'qr_*'),
                                        ('dtldel', 'text', 'qr_*')], [(0, 'reduce', 0)])]
    last = 'bare'
    if p['keep_normals']:
        nodes.append(wrangle('shade', 'vertex', SHADE, [(0, 'bare', 0), (1, 'IN', 0)]))
        last = 'shade'
    return nodes + [('clean', 'groupdelete', [('enable1', 'scalar', 1), ('grouptype1', 'menu', 'any'), ('group1', 'text', 'qr_*'),
                                              ('removegrp', 'scalar', 0)], [(0, last, 0)]),
                    ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- search ---------------------------------------------------------------------------------------------------------

def passes(p, start, found):
    """found: a measured try. No new triangles, nothing turned over; goal look also asks for the deviation and the uv."""
    if found['after']['triangles'] + found['after']['others'] > start['triangles'] + start['others'] or found['flipped_faces']:
        return False
    if p['goal'] == 'count':
        return True
    shift = found['uv_shift']
    return found['deviation']['max_percent'] <= p['max_deviation'] and (shift is None or 100 * shift['p95'] <= p['max_uv_shift'])


def search(p, start, attempt):
    """attempt(count) -> a measured try. Returns (count, tries); goal look: the smallest count that passes."""
    whole = start['quads'] + start['triangles'] + start['others']
    if p['goal'] == 'count':
        count = asked = min(whole, p['count'])
        for tries in range(1, SEARCH + 1):
            if count >= whole or passes(p, start, attempt(count)):
                return count, tries
            count = min(whole, max(count + 1, int(asked * STEP ** tries)))
        return asked, SEARCH
    low, high = MIN_FACES - 1, whole     # low fails or was not tried, high passes
    tries = 0
    while tries < SEARCH and high - low > max(1, high // 100):
        middle = int(round((max(1, low) * high) ** .5))
        middle = min(high - 1, max(low + 1, middle))
        tries += 1
        if passes(p, start, attempt(middle)):
            high = middle
        else:
            low = middle
    return high, tries


# ---- worker ---------------------------------------------------------------------------------------------------------

def warnings(p, info):
    out = []
    if info['faces'] >= .98 * info['before_joined']:
        out.append('hardly_reduced')
    if info['after']['quad_share'] < .995:
        out.append('not_all_quads')
    if p['goal'] == 'count' and info['deviation']['max_percent'] > p['max_deviation']:
        out.append('over_max_deviation')
    if p['goal'] == 'count' and abs(info['faces'] - min(p['count'], info['before_joined'])) > .1 * p['count']:
        out.append('far_from_count')
    if info['uv_shift'] and 100 * info['uv_shift']['p95'] > p['max_uv_shift']:
        out.append('uv_moved')
    if info['flipped_faces']:
        out.append('flipped_faces')
    if info['material_mismatch'] > MISMATCH:
        out.append('material_border_moved')
    if info['lost_attributes']:
        out.append('lost_attributes')
    return out


def _names(geo):
    found = [kind + ' ' + a.name() for kind, attribs in (('point', geo.pointAttribs()), ('vertex', geo.vertexAttribs()),
                                                         ('primitive', geo.primAttribs())) for a in attribs]
    return set(found + ['point group ' + g.name() for g in geo.pointGroups()] + ['primitive group ' + g.name() for g in geo.primGroups()])


def _nearest(geo, attribute=None):
    def nearest(place):
        prim, u, v, far = geo.nearestPrim(place)
        return prim.number(), far, prim.attribValueAtInterior(attribute, u, v) if attribute else None
    return nearest


def _uvs(geo, faces):
    """The mean uv of every face, or None."""
    if geo.findVertexAttrib('uv') is None:
        return None
    flat, out, at = geo.vertexFloatAttribValues('uv'), [], 0
    size = geo.findVertexAttrib('uv').size()
    for f in faces:
        ring = [flat[(at + k) * size:(at + k) * size + 2] for k in range(len(f))]
        at += len(f)
        out.append((sum(c[0] for c in ring) / len(f), sum(c[1] for c in ring) / len(f)))
    return out


def check_reduce_cook(hou, item, subnet):
    from sculpt_build import _faces, _positions
    p = item['params']
    old = subnet.inputs()[0].geometry()
    if old is None:
        raise ValueError('the input did not cook')
    before = _faces(hou, old, 'input 0'), _positions(old)
    if p['detail_group'] and not (old.findPointGroup(p['detail_group']) and old.findPointGroup(p['detail_group']).points()):
        raise ValueError('detail_group %s holds no points of the input (it must be a point group)' % p['detail_group'])
    has_uv = old.findVertexAttrib('uv') is not None
    near_old = _nearest(old, 'uv' if has_uv else None)
    reduce_node, target = subnet.node('reduce'), subnet.node('reduce').parm('finalcount')

    def cooked(node):
        try:
            node.cook(force=True)
        except hou.Error:
            pass  # the failing inner node is named below
        for inner in subnet.children():
            if inner.errors():
                raise ValueError('%s failed: %s' % (inner.name(), ' | '.join(' '.join(e.split()) for e in inner.errors())[:500]))
        return node.geometry()

    ready = cooked(subnet.node('detail'))
    joined = _faces(hou, ready, 'the joined mesh')
    start = measure.sides(joined)

    def attempt(count, node=reduce_node, most=SAMPLES):
        target.set(count)
        geo = cooked(node)
        if not geo.prims():
            raise ValueError('PolyReduce gave no faces for %d' % count)
        faces, points = _faces(hou, geo, 'the result'), _positions(geo)
        if any(math.isnan(v) or math.isinf(v) for q in points for v in q):
            raise ValueError('gave points without a place')
        found, under = measure.compare(before, (faces, points), near_old, _nearest(geo), _uvs(geo, faces) if has_uv else None, most)
        found.update(after=measure.sides(faces), points=len(points), faces=len(faces), under=under)
        return found

    count, tries = search(p, start, attempt)
    whole = len(joined)
    while True:   # the closer look of the final check may find a little more than the search did
        found = attempt(count, subnet, FINAL)
        if passes(p, start, found) or p['goal'] == 'count' or count >= whole:
            break
        count, tries = min(whole, int(count * STEP) + 1), tries + 1
    out = subnet.geometry()
    under, wrong = found.pop('under'), 0
    if old.findPrimAttrib('shop_materialpath') and out.findPrimAttrib('shop_materialpath'):
        old_names, new_names = old.primStringAttribValues('shop_materialpath'), out.primStringAttribValues('shop_materialpath')
        wrong = sum(1 for i, face in under.items() if old_names[face] != new_names[i]) / float(len(under))
    lost = _names(old) - _names(out) - set(('point N', 'vertex N'))
    if p['keep_normals'] and (old.findPointAttrib('N') or old.findVertexAttrib('N')) and not out.findVertexAttrib('N'):
        lost.add('vertex N')
    info = {'id': item['id'], 'type': KIND, 'points_before': len(before[1]), 'faces_before': len(before[0]),
            'before': measure.sides(before[0]), 'joined_triangles': 2 * (len(before[0]) - whole), 'before_joined': whole,
            'kept_percent': round(100. * found['faces'] / whole, 2), 'material_mismatch': round(wrong, 6),
            'lost_attributes': sorted(lost), 'tries': tries}
    info.update(found)
    info['warnings'] = warnings(p, info)
    return info


def checked_reduce(hou, item, subnet):
    """check_reduce_cook, with every refusal in the one-line form worker_reduce_error() hands to the reply."""
    try:
        return check_reduce_cook(hou, item, subnet)
    except ValueError as refused:
        raise ValueError('quad_reduce node %s: %s' % (item['id'], ' '.join(str(refused).split())))


# ---- parent ---------------------------------------------------------------------------------------------------------

def worker_reduce_error(stderr):
    """The worker's own refusal (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (quad_reduce node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def has_reduce(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') == KIND for n in nodes)


def _valid(node, info):
    keys = lambda value, wanted: isinstance(value, dict) and set(value) == set(wanted)
    amount = lambda v: type(v) in (int, float) and 0 <= v <= 1e6
    count = lambda v: type(v) is int and 0 <= v <= 1000000
    if not keys(info, KEYS) or info['id'] != node['id'] or info['type'] != KIND:
        return False
    if not all(count(info[k]) for k in ('points_before', 'faces_before', 'before_joined', 'joined_triangles', 'points', 'faces',
                                        'flipped_faces', 'tries')) or info['faces'] < 1:
        return False
    for key, faces in (('before', info['faces_before']), ('after', info['faces'])):
        if not keys(info[key], SIDES) or not all(count(info[key][k]) for k in SIDES[:3]) or sum(info[key][k] for k in SIDES[:3]) != faces \
                or not amount(info[key]['quad_share']):
            return False
    return (keys(info['deviation'], measure.DEVIATION) and all(amount(v) for v in info['deviation'].values())
            and (info['uv_shift'] is None or (keys(info['uv_shift'], measure.SHIFT) and all(amount(v) for v in info['uv_shift'].values())))
            and amount(info['kept_percent']) and amount(info['material_mismatch']) and isinstance(info['lost_attributes'], list)
            and all(isinstance(n, type(u'')) or isinstance(n, str) for n in info['lost_attributes'])
            and info['warnings'] == warnings(node['params'], info)
            and (node['params']['goal'] == 'count' or info['faces'] >= .98 * info['before_joined'] or passes(node['params'], info['before'], info)))


def verified_reduces(request, report):
    """The worker's summaries name exactly the requested quad_reduce nodes and are consistent."""
    claimed = report.get('quad_reduces')
    if not has_reduce(json.loads(request)):
        if claimed is not None:
            raise ValueError('Quad reduce summary without a quad_reduce node')
        return None
    from schema import validate_sop_request
    wanted = [n for n in validate_sop_request(json.loads(request))[0]['nodes'] if n['type'] == KIND]
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing quad reduce summary')
    for node, info in zip(wanted, claimed):
        if not _valid(node, info):
            raise ValueError('Quad reduce summary differs from the request: ' + node['id'])
    return claimed
