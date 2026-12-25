"""Fixed VEX of the bake block: every texel of the light mesh looks up the detailed one (no Houdini imports).

flat     the light mesh laid out by its uv, carrying position, normal and tangent
hit      where each texel lies on the detailed mesh
maps     the values of the maps, as point attributes of one point per texel
"""
from sculpt_vex import MASK, NORMAL, PERLIN, fill, height_code, mask_value, vector

# Tangents: the uv directions of the triangles that share a corner, averaged as the usual engines do.
FLAT = NORMAL + r'''// fixed uv layout: detail wrangle; input 0 the light mesh in triangles
function vector fl_uv(int vtx) { return hasvertexattrib(0, "uv") ? vector(vertex(0, "uv", vtx)) : vector(point(0, "uv", vertexpoint(0, vtx))); }
int count = nprimitives(0), corners = count * 3;
vector uv[], n[], tu[], tv[]; int pt[];
float space = 0, area = 0, folded = 0;
for (int i = 0; i < count; i++) {
    vector q[] = {}, p[] = {};
    for (int k = 0; k < 3; k++) {
        int v = vertexindex(0, i, k), at = vertexpoint(0, v);
        vector u = fl_uv(v), place = point(0, "P", at), m;
        u.z = 0;
        if (hasvertexattrib(0, "N")) m = vertex(0, "N", v);
        else if (haspointattrib(0, "N")) m = point(0, "N", at);
        else m = st_normal(0, at);
        push(q, u); push(p, place); push(uv, u); push(n, normalize(m)); push(pt, at);
    }
    vector a = q[1] - q[0], b = q[2] - q[0], e = p[1] - p[0], f = p[2] - p[0], du = 0, dv = 0;
    float det = a.x * b.y - a.y * b.x;
    if (abs(det) > 1e-14) { du = (e * b.y - f * a.y) / det; dv = (f * a.x - e * b.x) / det; }
    space += length(cross(e, f)) * 0.5; area += abs(det) * 0.5;
    for (int k = 0; k < 3; k++) { push(tu, du); push(tv, dv); }
}
for (int i = 0; i < count; i++) {
    int made[] = {};
    for (int k = 0; k < 3; k++) {
        int c = 3 * i + k;
        vector sum = 0, across = 0;
        float side = dot(cross(tu[c], tv[c]), n[c]);
        foreach (int v; pointvertices(0, pt[c])) {
            int o = 3 * vertexprim(0, v) + vertexprimindex(0, v);
            if (distance(uv[o], uv[c]) > 1e-5 || dot(n[o], n[c]) < 0.999 || dot(cross(tu[o], tv[o]), n[o]) * side < 0) continue;
            vector p0 = point(0, "P", pt[o]), p1 = point(0, "P", pt[o - o % 3 + (o + 1) % 3]), p2 = point(0, "P", pt[o - o % 3 + (o + 2) % 3]);
            float angle = acos(clamp(dot(normalize(p1 - p0), normalize(p2 - p0)), -1, 1));
            sum += normalize(tu[o] - n[c] * dot(tu[o], n[c])) * angle;
        }
        vector place = point(0, "P", pt[c]);
        int id = addpoint(0, uv[c]);
        setpointattrib(0, "fl_p", id, place);
        setpointattrib(0, "fl_n", id, n[c]);
        setpointattrib(0, "fl_t", id, normalize(sum));
        setpointattrib(0, "fl_s", id, side < 0 ? -1.0 : 1.0);
        push(made, id);
    }
    addprim(0, "poly", made);
    removeprim(0, i, 1);
}
setdetailattrib(0, "fl_space", space);
setdetailattrib(0, "fl_area", area);
'''

HIT = r'''// fixed texel lookup: point wrangle; input 0 the texels, input 1 the uv layout, input 2 the detailed mesh
int col = @ptnum % $RES, row = @ptnum / $RES, pr;
vector uv, at = set((col + 0.5) / $RES, (row + 0.5) / $RES, 0);
float off = xyzdist(1, at, pr, uv, $PADDING);
@P = at;
i@bk_in = pr < 0 || off > $PADDING ? 0 : off < 1e-5 ? 2 : 1;
i@bk_prim = -1; i@bk_miss = 0; v@bk_uv = 0; v@bk_lp = 0; v@bk_ln = 0; v@bk_lt = 0; f@bk_ls = 1; v@bk_hp = 0; v@bk_hn = 0;
if (i@bk_in) {
    // Padding repeats the texel just inside the border, and no texel is taken right on an edge, where the detailed mesh
    // has two faces to choose from.
    if (i@bk_in == 1) {
        vector border = primuv(1, "P", pr, uv);
        xyzdist(1, border + normalize(border - at) * (0.75 / $RES), pr, uv);
    }
    uv = lerp(uv, {0.3333333, 0.3333333, 0}, 0.002);
    vector p = primuv(1, "fl_p", pr, uv), n = primuv(1, "fl_n", pr, uv), t = primuv(1, "fl_t", pr, uv);
    n = normalize(n);
    v@bk_lp = p; v@bk_ln = n; v@bk_lt = normalize(t - n * dot(t, n));
    f@bk_ls = primuv(1, "fl_s", pr, uv);
    int found; vector where;
    float near = xyzdist(2, p, found, where);
    if (near > $TOUCH) {
        // The nearer of the two surfaces met outwards and inwards along the normal, if it faces the same way.
        float best = 1e30; int kept = -1; vector spot;
        for (int s = -1; s < 2; s += 2) {
            vector hit, huv;
            int h = intersect(2, p - s * n * $TOUCH, s * n * $REACH, hit, huv);
            if (h < 0 || dot(prim_normal(2, h, huv), n) <= 0 || distance(hit, p) >= best) continue;
            best = distance(hit, p); kept = h; spot = huv;
        }
        if (kept >= 0) { found = kept; where = spot; }
        else if (near > $REACH) i@bk_miss = 1;
    }
    i@bk_prim = found; v@bk_uv = where;
    v@bk_hp = primuv(2, "P", found, where);
    vector hn = primuv(2, "N", found, where);
    v@bk_hn = i@bk_miss ? n : normalize(hn);
}
'''

MAPS = r'''
// fixed map values: point wrangle; input 0 the texels with their hits, input 1 the detailed mesh
function float bk_open(vector p; vector n; vector a; vector b; vector face; float reach; float bias; int rays; int id) {
    // The share of rays over the half sphere around n that meet nothing within reach, far hits counting less.  Rays that
    // a smooth normal sends below the face itself are left out.  Golden-angle turns spread the rays evenly.
    float shut = 0; int sent = 0;
    vector r = random(set(id, 7, 11));
    for (int i = 0; i < rays; i++) {
        vector hit, uv;
        float turn = 6.2831853 * frac(r.x + i * 0.61803399), out = sqrt((i + r.y) / rays);
        vector dir = a * cos(turn) * out + b * sin(turn) * out + n * sqrt(max(1 - out * out, 0));
        if (dot(dir, face) <= 0) continue;
        sent++;
        int h = intersect(1, p + face * bias, dir * reach, hit, uv);
        if (h >= 0) shut += 1 - distance(hit, p) / reach;
    }
    return 1 - clamp(shut / max(sent, 1), 0, 1);
}
v@bk_normal = {0, 0, 1}; f@bk_height = 0; f@bk_ao = 1; f@bk_curve = 0; v@bk_color = 0; f@bk_rough = 0; f@bk_metal = 0;
if (i@bk_in) {
    vector n = v@bk_hn, p = v@bk_hp;
    vector a = normalize(cross(n, abs(n.y) < 0.9 ? {0, 1, 0} : {1, 0, 0})), b = cross(n, a), face = prim_normal(1, i@bk_prim, v@bk_uv);
    if (dot(face, n) < 0) face = -face;
    vector uv = 0, ua = 0, ub = 0;
    if ($UV) {
        // uv, and how it changes along a and b, from the face that was hit
        int f = i@bk_prim, corner[] = primpoints(1, f);
        vector q[], w[];
        for (int k = 0; k < 3; k++) {
            vector place = point(1, "P", corner[k]);
            push(q, place);
            push(w, hasvertexattrib(1, "uv") ? vector(vertex(1, "uv", f, k)) : vector(point(1, "uv", corner[k])));
        }
        uv = primuv(1, "uv", f, v@bk_uv);
        vector e = q[1] - q[0], g = q[2] - q[0];
        float ea = dot(e, a), eb = dot(e, b), ga = dot(g, a), gb = dot(g, b), det = ea * gb - eb * ga;
        if (abs(det) > 1e-20) { ua = ((w[1] - w[0]) * gb - (w[2] - w[0]) * eb) / det; ub = ((w[2] - w[0]) * ea - (w[1] - w[0]) * ga) / det; }
    }
    float h = 0, ha = 0, hb = 0, low = 0, step = $TEXEL * 0.5;
    if (!i@bk_miss) {
$DETAILS
    }
    vector fine = normalize(n - a * ha - b * hb), ln = v@bk_ln, lt = v@bk_lt;
    v@bk_normal = set(dot(fine, lt), dot(fine, cross(ln, lt)) * f@bk_ls, dot(fine, ln));
    f@bk_height = i@bk_miss ? 0 : dot(p + n * h - v@bk_lp, ln);
    float pit = clamp(-low, 0, 1);
    if ($AO) f@bk_ao = bk_open(p, n, a, b, face, $AO_REACH, $BIAS, $RAYS, @ptnum) * (1 - 0.5 * pit);
    if ($CURVE) {
        float convex = 2 * (1 - bk_open(p, -n, a, b, -face, $EDGE, $BIAS, $RAYS, @ptnum));
        float concave = 2 * (1 - bk_open(p, n, a, b, face, $EDGE, $BIAS, $RAYS, @ptnum));
        f@bk_curve = clamp(convex - concave - 0.5 * pit, -1, 1);
        if ($WEAR) {
            float k = 0, amp = 0.6;
            vector q = p / $NOISE + $SEED;
            for (int o = 0; o < 4; o++) { k += amp * sd_noise(q); q = q * 2.03 + 7.1; amp *= 0.5; }
            float edge = clamp($EDGE_AMOUNT * 4 * max(f@bk_curve, 0) * clamp(1 + 1.3 * k, 0, 2), 0, 1);
            float dirt = clamp($DIRT_AMOUNT * (3 * max(-f@bk_curve, 0) + 1.6 * (1 - f@bk_ao)) * clamp(1 - 0.8 * k, 0, 2), 0, 1);
            v@bk_color = lerp(lerp($BASE_COLOR, $EDGE_COLOR, edge), $DIRT_COLOR, dirt);
            f@bk_rough = lerp(lerp($BASE_ROUGHNESS, $EDGE_ROUGHNESS, edge), $DIRT_ROUGHNESS, dirt);
            f@bk_metal = lerp(lerp($BASE_METALLIC, $EDGE_METALLIC, edge), $DIRT_METALLIC, dirt);
        }
    }
}
'''
ONE_DETAIL = r'''        {
            float mask = $MASK_VALUE, depth = $DEPTH * mask;
            float mid = sd_height$K(p, n, uv);
            h += mid * depth; low += mid * depth / $DEEPEST;
            ha += (sd_height$K(p + a * step, n, uv + ua * step) - sd_height$K(p - a * step, n, uv - ua * step)) * depth / (2 * step);
            hb += (sd_height$K(p + b * step, n, uv + ub * step) - sd_height$K(p - b * step, n, uv - ub * step)) * depth / (2 * step);
        }
'''


def hit_code(bake, sizes):
    """sizes: reach and touch in metres, from the size of the light mesh."""
    return fill(HIT, RES=bake['resolution'], PADDING=float(bake['padding'] + .5) / bake['resolution'], TOUCH=float(sizes['touch']),
                REACH=float(sizes['reach']))


def maps_code(bake, details, sizes):
    wear, wanted = bake['wear'], bake['maps']
    wears = any(m in wanted for m in ('color', 'roughness', 'metallic'))
    deepest = max([abs(d['depth']) for d in details] or [1.])
    body = ''.join(fill(ONE_DETAIL, K=k, DEPTH=float(d['depth']), DEEPEST=float(deepest),
                        MASK_VALUE=mask_value(d, 'primuv(1, "%s", i@bk_prim, v@bk_uv)' % MASK)) for k, d in enumerate(details))
    values = dict((k.upper(), vector(v) if isinstance(v, list) else float(v)) for k, v in wear.items())
    values.update(EDGE=float(sizes['edge']), NOISE=float(sizes['noise']), SEED=vector([wear['seed'] * f for f in (1.37, 2.71, 3.19)]))
    return PERLIN + ''.join(height_code(k, d) for k, d in enumerate(details)) + fill(
        MAPS, UV=int(any(d['coords'] == 'uv' for d in details)), TEXEL=float(sizes['texel']), DETAILS=body,
        AO=int('ao' in wanted or wears), CURVE=int('curvature' in wanted or wears), WEAR=int(wears), AO_REACH=float(sizes['ao']),
        BIAS=float(sizes['bias']), RAYS=bake['samples'], **values)
