"""Fixed VEX of sim_cloth's pin strength and light proxy, and of sim_solver's layer steps (no Houdini imports).

The server writes every line; a request only chooses validated numbers, group names and attribute names for the $NAMES
below.  Python 2.7 and 3.
"""
from string import Template

HOLD = 'sim_hold'            # point attribute 0-1: how strongly a point is held (1 = it never moves)
FULL = .999                  # a strength from here on counts as fully held
FREE = .001                  # a strength up to here counts as free
SOURCE, WEIGHT = 'cloth_src', 'cloth_weight'  # the delivered correspondence: three input points and their weights

STRENGTH = r'''// fixed pin strength: point wrangle; 1 = held still, 0 = free
float hold = 0;
$FROM_ATTRIBUTE
if ("$GROUP" != "") {
    if (inpointgroup(0, "$GROUP", @ptnum)) hold = 1;
    else if ($FALLOFF > 0) {
        int near = nearpoint(0, "$GROUP", @P, $FALLOFF);
        if (near >= 0) { vector q = point(0, "P", near); hold = max(hold, 1 - smooth(0, $FALLOFF, distance(@P, q))); }
    }
}
f@sim_hold = hold <= $FREE ? 0 : hold >= $FULL ? 1 : hold;
i@stopped = f@sim_hold == 1;
'''

IDS = 'i@cloth_id = @ptnum;\n'

# How each proxy point turned between the rest and the simulated proxy: the mean of its triangles' rotations.
# PolyReduce does not carry point values and groups over reliably (17.5.460: held points came out free): each proxy point
# becomes the nearest input point of its part again, with that point's hold and groups.
SNAP = r'''// fixed proxy points: point wrangle; input 0 the reduced cloth, input 1 the input cloth with ids and parts
int mine = -1, own[] = pointprims(0, @ptnum);
if (len(own)) mine = prim(0, "cloth_part", own[0]);
i@cloth_id = -1;
foreach (int near; nearpoints(1, @P, 1e6, 64)) {
    int other = -1, theirs[] = pointprims(1, near);
    if (len(theirs)) other = prim(1, "cloth_part", theirs[0]);
    if (other == mine) {
        vector place = point(1, "P", near);
        i@cloth_id = near;
        @P = place;
        $CARRY
        break;
    }
}
'''
# PolyReduce leaves needles on flat cloth (17.5.460): three points in a row fold while solving and tear the input points
# along.  Edges are swapped to the better diagonal of their two triangles until none improves.  A half edge h runs from
# T[h] to the next corner of its triangle h / 3; twin[h] is the same edge in the neighbour, -1 at a border.
FLIP = r'''// fixed proxy edge swaps: detail wrangle over triangles
function int after(int h) { return h - h % 3 + (h % 3 + 1) % 3; }
function int before(int h) { return h - h % 3 + (h % 3 + 2) % 3; }
function int joined(int T[]; int twin[]; int start; int d) {
    int g = start;
    for (int s = 0; s < 64; s++) {
        if (T[after(g)] == d || T[before(g)] == d) return 1;
        g = twin[before(g)];
        if (g < 0) break;
        if (g == start) return 0;
    }
    g = start;
    for (int s = 0; s < 64; s++) {
        g = twin[g];
        if (g < 0) return 0;
        g = after(g);
        if (g == start) return 0;
        if (T[after(g)] == d || T[before(g)] == d) return 1;
    }
    return 1;
}
int T[], twin[], part[];
int tris = nprimitives(0);
for (int i = 0; i < tris; i++) {
    int pp[] = primpoints(0, i);
    int piece = prim(0, "cloth_part", i);
    push(part, piece);
    for (int e = 0; e < 3; e++) push(T, pp[e]);
}
for (int h = 0; h < 3 * tris; h++) {
    int a = T[h], b = T[after(h)], found = -1, same = 0, count = 0;
    int around[] = pointprims(0, a);
    foreach (int u; around) for (int e = 0; e < 3; e++) {
        int k = 3 * u + e;
        if (T[k] == b && T[after(k)] == a) { found = k; count++; }
        if (T[k] == a && T[after(k)] == b) same++;
    }
    push(twin, count == 1 && same == 1 ? found : -1);
}
for (int pass = 0; pass < 10; pass++) {
    int swapped = 0;
    for (int h = 0; h < 3 * tris; h++) {
        int k = twin[h];
        if (k < 0) continue;
        int a = T[h], b = T[after(h)], c = T[before(h)], d = T[before(k)];
        vector pa = point(0, "P", a), pb = point(0, "P", b), pc = point(0, "P", c), pd = point(0, "P", d);
        vector nt = cross(pb - pa, pc - pa), nu = cross(pa - pb, pd - pb), N = nt + nu;
        float sc = length(nt), sd = length(nu), ab = length(pb - pa);
        float cc = dot(pa - pc, pb - pc), cd = dot(pa - pd, pb - pd);
        if (dot(nt, nu) < 0.8 * sc * sd && min(sc, sd) > 1e-4 * ab * ab) continue;  // a crease of the shape
        float size = sqrt((sc * sc + cc * cc) * (sd * sd + cd * cd));
        if (sc + sd < 1e-4 * ab * ab) { if (length(pd - pc) > 0.999 * ab) continue; }
        else if (sc * cd + cc * sd >= -1e-3 * size) continue;
        vector n1 = cross(pa - pc, pd - pc), n2 = cross(pb - pd, pc - pd);
        if (dot(n1, N) < -1e-6 * size || dot(n2, N) < -1e-6 * size || dot(n1, n2) < -1e-6 * size) continue;
        if (joined(T, twin, before(h), d)) continue;
        int t = h - h % 3, u = k - k % 3;
        int ca = twin[before(h)], bc = twin[after(h)], ad = twin[after(k)], db = twin[before(k)];
        T[t] = c; T[t + 1] = a; T[t + 2] = d;
        T[u] = d; T[u + 1] = b; T[u + 2] = c;
        twin[t] = ca; twin[t + 1] = ad; twin[t + 2] = u + 2;
        twin[u] = db; twin[u + 1] = bc; twin[u + 2] = t + 2;
        if (ca >= 0) twin[ca] = t;
        if (ad >= 0) twin[ad] = t + 1;
        if (db >= 0) twin[db] = u;
        if (bc >= 0) twin[bc] = u + 1;
        swapped++;
    }
    if (swapped == 0) break;
}
for (int i = 0; i < tris; i++) {
    removeprim(0, i, 0);
    int made = addprim(0, "poly", T[3 * i], T[3 * i + 1], T[3 * i + 2]);
    setprimattrib(0, "cloth_part", made, part[i]);
}
'''
SPLIT = 'setprimgroup(0, sprintf("cloth_part_%d", i@cloth_part), @primnum, 1);\n'

# Vellum's soft pins get their point's strength: 1000 just below fixed, a tenth as stiff for each quarter less.  In Core
# 17.5.460 a held cloth edge moved .001 m at strength near 1 and .18 m at .4 after 36 frames.
PIN_STIFFNESS = 1000.
SOFTEN = r'''// fixed pin stiffness: primitive wrangle; input 0 the constraints, input 1 the cloth points
if (s@type == "pin") {
    float hold = point(1, "sim_hold", primpoint(0, @primnum, 0));
    f@stiffness *= pow(10, fit01(hold, -4, 0));
}
'''
SOFT_GROUP = 'sim_soft'
MARK_SOFT = 'i@group_sim_soft = f@sim_hold > 0 && f@sim_hold < 1;\n'

TURN = r'''// fixed proxy rotations: point wrangle; input 0 the simulated proxy, input 1 the same proxy at rest
function int axes(vector a; vector b; vector c; matrix3 m) {
    vector x = b - a, n = cross(b - a, c - a);
    if (length(x) < 1e-9 || length(n) < 1e-4 * dot(x, x)) return 0;
    x = normalize(x); n = normalize(n);
    m = set(x, cross(n, x), n);
    return 1;
}
vector4 total = 0;
foreach (int pr; pointprims(0, @ptnum)) {
    int pp[] = primpoints(0, pr);
    matrix3 rest, now;
    vector r0 = point(1, "P", pp[0]), r1 = point(1, "P", pp[1]), r2 = point(1, "P", pp[2]);
    vector n0 = point(0, "P", pp[0]), n1 = point(0, "P", pp[1]), n2 = point(0, "P", pp[2]);
    if (!axes(r0, r1, r2, rest) || !axes(n0, n1, n2, now)) continue;
    vector4 q = quaternion(transpose(rest) * now);
    total += dot(total, q) < 0 ? -q : q;
}
p@cloth_turn = length(total) > 1e-6 ? normalize(total) : {0, 0, 0, 1};
'''

# Every input point follows the nearest proxy triangle of its own part and keeps its offset from it.
SPREAD = r'''// fixed proxy transfer: point wrangle; input 0 the input cloth, 1 the proxy at rest, 2 the simulated proxy
int prims[] = pointprims(0, @ptnum);
int found = -1; vector uv;
if (len(prims)) {
    int part = prim(0, "cloth_part", prims[0]);
    float far = xyzdist(1, sprintf("cloth_part_%d", part), @P, found, uv);
}
i@cloth_lost = found < 0;
if (found >= 0) {
    int pp[] = primpoints(1, found);
    vector a = point(1, "P", pp[0]), b = point(1, "P", pp[1]), c = point(1, "P", pp[2]);
    vector foot = primuv(1, "P", found, uv);
    vector n = cross(b - a, c - a);
    float ab = distance(a, b), bc = distance(b, c), ca = distance(c, a), most = max(ab, bc, ca), t;
    vector w;
    if (length(n) < 1e-4 * most * most) {  // three points in a row: weights along the longest side
        if (ab == most) { t = clamp(dot(foot - a, b - a) / max(ab * ab, 1e-30), 0, 1); w = set(1 - t, t, 0); }
        else if (bc == most) { t = clamp(dot(foot - b, c - b) / max(bc * bc, 1e-30), 0, 1); w = set(0, 1 - t, t); }
        else { t = clamp(dot(foot - c, a - c) / max(ca * ca, 1e-30), 0, 1); w = set(t, 0, 1 - t); }
    } else {
        w = set(dot(cross(c - b, foot - b), n), dot(cross(a - c, foot - c), n), dot(cross(b - a, foot - a), n)) / dot(n, n);
        w = max(w, 0);
    }
    w /= max(w.x + w.y + w.z, 1e-30);
    vector4 q0 = point(2, "cloth_turn", pp[0]), q1 = point(2, "cloth_turn", pp[1]), q2 = point(2, "cloth_turn", pp[2]);
    if (dot(q0, q1) < 0) q1 = -q1;
    if (dot(q0, q2) < 0) q2 = -q2;
    vector4 q = normalize(q0 * w.x + q1 * w.y + q2 * w.z);
    vector offset = @P - foot;
    f@cloth_offset = length(offset);
    int id0 = point(1, "cloth_id", pp[0]), id1 = point(1, "cloth_id", pp[1]), id2 = point(1, "cloth_id", pp[2]);
    v@cloth_src = set(float(id0), float(id1), float(id2));
    v@cloth_weight = w;
    vector m0 = point(2, "P", pp[0]), m1 = point(2, "P", pp[1]), m2 = point(2, "P", pp[2]);
    int held = $HELD;
    if (!held) @P = m0 * w.x + m1 * w.y + m2 * w.z + qrotate(q, offset);
}
'''

# Outward direction of the lower layer at its points; interpolated, it tells the two sides apart also at edges.
LOWER = r'''// fixed lower-layer directions: point wrangle
vector n = 0;
foreach (int pr; pointprims(0, @ptnum)) { float a = primintrinsic(0, "measuredarea", pr); n += prim_normal(0, pr, {0.5, 0.5, 0}) * max(a, 1e-12); }
v@sim_out = normalize(n);
'''

REST = 'v@sim_rest = $FROM;\n'

LAYER = r'''// fixed layer step: detail wrangle; input 0 this frame, input 1 the previous frame, input 2 the lower layer
function vector clear(vector p) {
    int pr; vector uv;
    float d = xyzdist(2, p, pr, uv, $REACH);
    if (pr < 0 || d > $REACH) return p;
    vector h = primuv(2, "P", pr, uv), n = primuv(2, "sim_out", pr, uv);
    n = normalize(n);
    if (dot(p - h, n) < 0) return d < $DEPTH ? h + n * $GAP : p;
    if (d >= $GAP) return p;
    return h + (d > 1e-6 ? (p - h) / d : n) * $GAP;
}
int n = npoints(0);
vector p[]; float w[]; int ea[], eb[]; float el[];
for (int i = 0; i < n; i++) {
    float hold = point(0, "sim_hold", i);
    vector before = point(1, "P", i), now = point(0, "P", i);
    push(w, 1 - hold);
    push(p, lerp(before, now, 1 - hold));
    if ($ITERATIONS) foreach (int j; neighbours(0, i)) if (j > i) {
        vector ri = point(0, "sim_rest", i), rj = point(0, "sim_rest", j);
        push(ea, i); push(eb, j); push(el, distance(ri, rj));
    }
}
int edges = len(ea);
for (int it = 0; it < max($ITERATIONS, 1); it++) {
    for (int e = 0; e < edges; e++) {
        int a = ea[e], b = eb[e];
        float wa = w[a], wb = w[b], both = wa + wb;
        vector d = p[b] - p[a];
        float l = length(d);
        if (both < 1e-6 || l < 1e-9) continue;
        d *= $STRENGTH * (l - el[e]) / (l * max(both, 1e-6));
        p[a] = p[a] + d * wa;
        p[b] = p[b] - d * wb;
    }
    if ($COLLIDE) for (int i = 0; i < n; i++) if (w[i] > 0) p[i] = lerp(p[i], clear(p[i]), w[i]);
}
for (int i = 0; i < n; i++) setpointattrib(0, "P", i, p[i]);
'''

# Contacts and crossings of the end shape with the collider (the lower layer), both ways round.
CHECK = r'''// fixed end check: detail wrangle; input 0 the end shape, input 1 the collider with sim_out
int touching = 0, inside = 0, crossing = 0;
float gap = 1e30;
for (int i = 0; i < npoints(0); i++) {
    vector p = point(0, "P", i), uv; int pr;
    float d = xyzdist(1, p, pr, uv);
    if (pr < 0) continue;
    vector h = primuv(1, "P", pr, uv), n = primuv(1, "sim_out", pr, uv);
    int behind = dot(p - h, n) < 0 && d > 1e-5 && d < $DEPTH;
    inside += behind;
    touching += d <= $REACH;
    gap = min(gap, behind ? -d : d);
}
for (int g = 0; g < 2; g++) for (int i = 0; i < npoints(g); i++) foreach (int j; neighbours(g, i)) if (j > i) {
    vector a = point(g, "P", i), b = point(g, "P", j), hit, uv;
    if (intersect(1 - g, a, b - a, hit, uv) >= 0) crossing++;
}
setdetailattrib(0, "ck_touching", touching); setdetailattrib(0, "ck_inside", inside);
setdetailattrib(0, "ck_crossing", crossing); setdetailattrib(0, "ck_gap", gap);
'''


def _fill(code, **values):
    # Only numbers go through repr: in the worker (Python 2.7) text can be unicode, and its repr would put u'...' into the VEX.
    return Template(code).substitute(dict((k, repr(v) if isinstance(v, (int, float)) else '%s' % v) for k, v in values.items()))


def strength_code(p):
    name = p.get('pin_strength')
    read = 'float given = point(0, "%s", @ptnum); hold = clamp(given, 0, 1);' % name if name else ''
    return _fill(STRENGTH, FROM_ATTRIBUTE=read, GROUP=str(p.get('pin_group') or ''), FALLOFF=float(p.get('pin_falloff', 0)),
                 FREE=FREE, FULL=FULL)


def snap_code(p):
    """The proxy points with the values and the point groups the constraints after them read."""
    lines = []
    for name, kind, wanted in ((HOLD, 'f', p.get('pin_strength') or p.get('pin_falloff', 0) > 0),
                               ('stopped', 'i', p.get('pin_group') or p.get('pin_strength'))):
        if wanted:
            lines.append('%s@%s = point(1, "%s", near);' % (kind, name, name))
    for key in ('attach_group', 'stitch_group', 'stitch_target'):
        if p.get(key):
            lines.append('i@group_%s = inpointgroup(1, "%s", near);' % (p[key], p[key]))
    return _fill(SNAP, CARRY='\n        '.join(lines))


def spread_code(held):
    return _fill(SPREAD, HELD='point(0, "stopped", @ptnum)' if held else '0')


def rest_code(own):
    """The rest shape is the solver's input 0 (own) or the shape on input 1 of this wrangle, point by point."""
    return _fill(REST, FROM='@P' if own else 'point(1, "P", @ptnum)')


def layer_code(p, collide):
    return _fill(LAYER, ITERATIONS=int(p['stretch_iterations']), STRENGTH=float(p['stretch_strength']), COLLIDE=int(collide),
                 GAP=float(p['collide_gap']), DEPTH=float(p['collide_depth']),
                 REACH=float(max(p['collide_gap'], p['collide_depth'])))


def check_code(reach, depth):
    return _fill(CHECK, REACH=float(reach), DEPTH=float(depth))
