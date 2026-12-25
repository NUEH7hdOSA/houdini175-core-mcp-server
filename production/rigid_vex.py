"""Fixed VEX of the sim_rigid node (packed rigid bodies in a Solver SOP; Python 2.7 and 3, no Houdini imports).

The server writes every line; a request only chooses the literal numbers and group names substituted for the
$NAMES below, all validated first, so no request text becomes code.  Collision shapes are per-piece oriented
bounding boxes (or bounding spheres for the sphere group), the ground is y = 0, and an optional static collider
is any polygon surface tested by closest-point distance.  Contacts are solved with sequential impulses
(restitution and Coulomb friction) plus a mass-weighted positional correction, in fixed substeps per frame.
"""
from string import Template

MARK = r'''// fixed rigid-body pieces: primitive wrangle; rb_piece names each primitive's piece; static and sphere flags
function int member(string group; int prim) {
    if (group == "") return 0;
    if (inprimgroup(0, group, prim)) return 1;
    foreach (int pt; primpoints(0, prim)) if (inpointgroup(0, group, pt)) return 1;
    return 0;
}
$NAMING
i@rb_static = member("$STATIC_GROUP", @primnum);
i@rb_sphere = member("$SPHERE_GROUP", @primnum);
'''

# One oriented box per piece: the smallest of the world axes, the principal axes and the frames of the six largest faces.
SHAPE = r'''// fixed rigid-body shapes: detail wrangle over the named polygon pieces; one oriented box per piece
function float extent(vector pts[]; matrix3 m; vector lo; vector hi) {
    lo = 1e30; hi = -1e30;
    foreach (vector p; pts) { vector l = m * p; lo = min(lo, l); hi = max(hi, l); }
    vector s = max(hi - lo, set(1e-6, 1e-6, 1e-6));
    return s.x * s.y * s.z;
}
function matrix3 basis(vector a; vector b) {
    vector x = normalize(a);
    vector y = b - x * dot(b, x);
    if (length(y) < 1e-6) y = abs(x.y) < 0.9 ? {0, 1, 0} : {1, 0, 0};
    y = normalize(y - x * dot(y, x));
    return set(x, y, cross(x, y));
}
int pieces = nuniqueval(0, "prim", "rb_piece");
for (int k = 0; k < pieces; k++) {
    string name = uniqueval(0, "prim", "rb_piece", k);
    int prims[] = findattribval(0, "prim", "rb_piece", name);
    vector pts[]; vector mean = 0;
    foreach (int pr; prims) foreach (int pt; primpoints(0, pr)) { vector p = point(0, "P", pt); push(pts, p); mean += p; }
    mean /= max(len(pts), 1);
    matrix3 cov = 0;
    foreach (vector p; pts) { vector d = p - mean; cov += outerproduct(d, d); }
    vector e1 = {1, 0.6, 0.3};
    for (int it = 0; it < 32; it++) e1 = normalize(e1 * cov + e1 * 1e-12);
    matrix3 cov2 = cov - outerproduct(e1, e1) * dot(e1 * cov, e1);
    vector e2 = cross(e1, {0.3, 0.8, 0.5});
    for (int it = 0; it < 32; it++) e2 = normalize(e2 * cov2 + e2 * 1e-12);
    matrix3 one = ident();
    matrix3 cands[];
    push(cands, one); push(cands, basis(e1, e2));
    float areas[]; int order[];
    foreach (int pr; prims) { float ar = primintrinsic(0, "measuredarea", pr); push(areas, ar); }
    order = reverse(argsort(areas));
    for (int c = 0; c < min(6, len(order)); c++) {
        int pr = prims[order[c]];
        int pp[] = primpoints(0, pr);
        if (len(pp) < 3) continue;
        vector a = point(0, "P", pp[0]), b = point(0, "P", pp[1]);
        vector nn = prim_normal(0, pr, {0.5, 0.5, 0});
        push(cands, basis(nn, b - a));
    }
    float best = 1e30; matrix3 frame = one; vector blo = 0, bhi = 0;
    for (int c = 0; c < len(cands); c++) {
        matrix3 m = transpose(cands[c]);
        vector lo, hi;
        float vol = extent(pts, m, lo, hi);
        if (vol < best * 0.999) { best = vol; frame = cands[c]; blo = lo; bhi = hi; }
    }
    vector4 q0 = quaternion(frame);
    vector half = max((bhi - blo) * 0.5, set(0.001, 0.001, 0.001));
    vector center = ((blo + bhi) * 0.5) * frame;
    foreach (int pr; prims) {
        setprimattrib(0, "rb_frame", pr, q0); setprimattrib(0, "rb_half", pr, half);
        setprimattrib(0, "rb_boxcenter", pr, center);
    }
}
'''

NAME_PIECES = 's@name = s@rb_piece;\n'

# Mesh test at the end frame, independent of the solver's boxes: samples of each piece (its corners, edge midpoints and
# face centres) are tested against every other closed piece whose bounds they fall in, the ground and the collider.
# A sample inside another piece is as deep as its distance to that piece's surface, so faces that only touch give ~0.
END_CHECK = r'''// fixed rigid-body end check: detail wrangle, input 0 the unpacked pieces at the end frame, input 1 the collider
function void note(int keys[]; float depths[]; int key; float depth) {
    int at = find(keys, key);
    if (at < 0) { push(keys, key); push(depths, depth); } else depths[at] = max(depths[at], depth);
}
function string ranges(int prims[]) {
    string text = "";
    int start = 0;
    for (int i = 1; i <= len(prims); i++) {
        if (i < len(prims) && prims[i] == prims[i - 1] + 1) continue;
        text += prims[start] == prims[i - 1] ? sprintf("%d ", prims[start]) : sprintf("%d-%d ", prims[start], prims[i - 1]);
        start = i;
    }
    return text;
}
int n = nuniqueval(0, "prim", "name");
string groups[]; vector lo[], hi[]; float sgn[], reach[]; int solid[];
// convex pieces (fracture pieces, boxes) are tested against their face planes, others by closest-point distance
int convex[], first[], faces[]; vector pn[]; float po[];
for (int k = 0; k < n; k++) {
    string name = uniqueval(0, "prim", "name", k);
    int prims[] = findattribval(0, "prim", "name", name);
    vector l = 1e30, h = -1e30;
    foreach (int pr; prims) foreach (int pt; primpoints(0, pr)) { vector p = point(0, "P", pt); l = min(l, p); h = max(h, p); }
    vector c = (l + h) * 0.5;
    float vol = 0;
    foreach (int pr; prims) {
        int pp[] = primpoints(0, pr);
        if (len(pp) < 3) continue;
        float area = primintrinsic(0, "measuredarea", pr);
        vol += area * dot(vector(point(0, "P", pp[0])) - c, prim_normal(0, pr, {0.5, 0.5, 0})) / 3.0;
    }
    float size = max(h - l);
    push(groups, ranges(sort(prims))); push(lo, l); push(hi, h); push(sgn, vol < 0 ? -1.0 : 1.0);
    push(solid, abs(vol) > 1e-4 * size * size * size); push(reach, length(h - l));
    int pts[];
    foreach (int pr; prims) foreach (int pt; primpoints(0, pr)) push(pts, pt);
    int ok = len(prims) * len(pts) <= $CONVEX_WORK;
    push(first, len(pn));
    foreach (int pr; prims) {
        if (!ok) break;
        if (len(primpoints(0, pr)) < 3) continue;
        vector nn = normalize(prim_normal(0, pr, {0.5, 0.5, 0})) * sgn[k];
        float off = dot(nn, vector(point(0, "P", primpoint(0, pr, 0))));
        foreach (int pt; pts) if (dot(nn, vector(point(0, "P", pt))) - off > 1e-5 * size) { ok = 0; break; }
        push(pn, nn); push(po, off);
    }
    push(convex, ok); push(faces, len(pn) - first[k]);
}
int keys[]; float depths[];   // pairs lo * (n + 2) + hi, ground n, collider n + 1, with their deepest sample
int hascol = npoints(1) > 0;
for (int a = 0; a < n; a++) {
    int near[];
    for (int b = 0; b < n; b++)
        if (b != a && solid[b] && min(hi[a] - lo[b]) > 0 && min(hi[b] - lo[a]) > 0) push(near, b);
    if (!len(near) && !hascol && !$GROUND) continue;
    string name = uniqueval(0, "prim", "name", a);
    int prims[] = findattribval(0, "prim", "name", name);
    vector samples[];
    foreach (int pr; prims) {
        int pp[] = primpoints(0, pr);
        vector mid = 0;
        for (int v = 0; v < len(pp); v++) {
            vector p = point(0, "P", pp[v]), q = point(0, "P", pp[(v + 1) % len(pp)]);
            push(samples, p); push(samples, (p + q) * 0.5); mid += p;
        }
        if (len(pp) > 2) push(samples, mid / len(pp));
    }
    foreach (vector s; samples) {
        if ($GROUND && s.y < 0) note(keys, depths, a * (n + 2) + n, -s.y);
        int pr; vector uv;
        if (hascol) {
            float d = xyzdist(1, s, pr, uv);
            if (d > 0 && d <= reach[a] && dot(s - vector(primuv(1, "P", pr, uv)), prim_normal(1, pr, uv)) < 0)
                note(keys, depths, a * (n + 2) + n + 1, d);
        }
        foreach (int b; near) {
            if (min(s - lo[b]) <= 0 || min(hi[b] - s) <= 0) continue;
            if (convex[b]) {
                float depth = 1e30;
                for (int f = first[b]; f < first[b] + faces[b]; f++) {
                    depth = min(depth, po[f] - dot(pn[f], s));
                    if (depth <= 0) break;
                }
                if (depth > 0 && depth < 1e30) note(keys, depths, min(a, b) * (n + 2) + max(a, b), depth);
                continue;
            }
            float d = xyzdist(0, groups[b], s, pr, uv);
            if (d > 0 && dot(s - vector(primuv(0, "P", pr, uv)), prim_normal(0, pr, uv)) * sgn[b] < 0)
                note(keys, depths, min(a, b) * (n + 2) + max(a, b), d);
        }
    }
}
int count = 0; float deepest = 0;
for (int c = 0; c < len(keys); c++) { deepest = max(deepest, depths[c]); if (depths[c] > $TOLERANCE) count++; }
setdetailattrib(0, "rb_penetrating", count);
setdetailattrib(0, "rb_max_penetration", deepest);
'''

SETUP = r'''// fixed rigid-body set-up: detail wrangle over the packed pieces (one point per piece)
for (int i = 0; i < nprimitives(0); i++) {
    int pt = primpoint(0, i, 0);
    vector P = point(0, "P", pt);
    vector half = prim(0, "rb_half", i);
    int sphere = prim(0, "rb_sphere", i), fixed = prim(0, "rb_static", i);
    float r = sphere ? max(half.x, max(half.y, half.z)) : length(half);
    float mass = $DENSITY * (sphere ? 4.18879 * r * r * r : 8 * half.x * half.y * half.z);
    vector inertia = sphere ? set(1, 1, 1) * (0.4 * mass * r * r)
                            : set(half.y*half.y + half.z*half.z, half.x*half.x + half.z*half.z, half.x*half.x + half.y*half.y) * (mass / 3.0);
    vector4 frame = prim(0, "rb_frame", i);
    setpointattrib(0, "rb_frame", pt, frame);
    setpointattrib(0, "rb_center", pt, vector(prim(0, "rb_boxcenter", i)) - P);
    setpointattrib(0, "rb_half", pt, half);
    setpointattrib(0, "rb_radius", pt, r);
    setpointattrib(0, "rb_sphere", pt, sphere);
    setpointattrib(0, "rb_invmass", pt, fixed ? 0.0 : 1.0 / mass);
    setpointattrib(0, "rb_invinertia", pt, fixed ? set(0, 0, 0) : set(1 / inertia.x, 1 / inertia.y, 1 / inertia.z));
    setpointattrib(0, "v", pt, fixed ? set(0, 0, 0) : $INITIAL_VELOCITY);
    setpointattrib(0, "w", pt, set(0, 0, 0));
    setpointattrib(0, "orient", pt, {0, 0, 0, 1});
}
// pairs whose bounds overlap now start out ignored until they separate (touching fracture pieces)
int overlap[];
int n = npoints(0);
for (int i = 0; i < n; i++) for (int j = i + 1; j < n; j++) {
    vector ci = vector(prim(0, "rb_boxcenter", i));
    vector cj = vector(prim(0, "rb_boxcenter", j));
    float ri = prim(0, "rb_sphere", i) ? max(vector(prim(0, "rb_half", i))) : length(vector(prim(0, "rb_half", i)));
    float rj = prim(0, "rb_sphere", j) ? max(vector(prim(0, "rb_half", j))) : length(vector(prim(0, "rb_half", j)));
    if (length(ci - cj) < ri + rj) push(overlap, i * n + j);
}
setdetailattrib(0, "rb_ignore", overlap);
'''

STEP = r'''// fixed rigid-body step: detail wrangle, input 0 packed bodies, input 1 optional static collider
function vector iworld(vector4 q; vector ii; vector x) {
    return qrotate(q, qrotate(qinvert(q), x) * ii);
}
float dt = 1.0 / 24.0 / $SUBSTEPS;
int n = npoints(0);
vector pos[], vel[], w[], half[], cen[], ii[];
vector4 q[], q0[], qb[];
float im[], rad[];
int sph[];
int ignore[];   // flattened pairs i * n + j (i < j) that overlapped at the start and have not separated yet
int keep[];
for (int i = 0; i < n; i++) {
    pos[i] = point(0, "P", i); vel[i] = point(0, "v", i); w[i] = point(0, "w", i);
    q[i] = point(0, "orient", i); q0[i] = point(0, "rb_frame", i); half[i] = point(0, "rb_half", i); cen[i] = point(0, "rb_center", i);
    im[i] = point(0, "rb_invmass", i); ii[i] = point(0, "rb_invinertia", i);
    rad[i] = point(0, "rb_radius", i); sph[i] = point(0, "rb_sphere", i);
}
ignore = detail(0, "rb_ignore");
int hascol = npoints(1) > 0;
vector samples[];
int axis[] = {-1, 0, 1};
foreach (int a; axis) foreach (int b; axis) foreach (int c; axis)
    if (a != 0 || b != 0 || c != 0) push(samples, set(a, b, c));

string names[];
for (int i = 0; i < n; i++) { string piece = prim(0, "rb_piece", i); push(names, piece); }
// The extra last pass only reports what touches what, within $TOUCH m, at the end of the frame.
for (int step = 0; step <= $SUBSTEPS; step++) {
    int report = step == $SUBSTEPS;
    float margin = report ? $TOUCH : 0.0;
    // move first, then find and resolve contacts at the new positions, so every frame ends without overlaps
    for (int i = 0; i < n; i++) {
        if (im[i] > 0 && !report) {
            vel[i].y -= $GRAVITY * dt;
            pos[i] += vel[i] * dt;
            w[i] *= 1.0 - $ANGULAR_DAMPING * dt;
            vector4 wq = set(w[i].x, w[i].y, w[i].z, 0.0);
            q[i] = normalize(q[i] + qmultiply(wq, q[i]) * (0.5 * dt));
        }
        qb[i] = qmultiply(q[i], q0[i]);
    }
    int ca[], cb[]; vector cp[], cn[]; float cd[];
    for (int i = 0; i < n; i++) {
        if (im[i] <= 0 && !report) continue;
        vector bc = pos[i] + qrotate(q[i], cen[i]);
        vector pts[];
        if (sph[i]) push(pts, bc);
        else foreach (vector s; samples) push(pts, bc + qrotate(qb[i], half[i] * s));
        float r = sph[i] ? rad[i] : 0.0;
        foreach (vector p; pts) {
            if ($GROUND && p.y - r < margin) {
                push(ca, i); push(cb, -1); push(cp, p - set(0, r, 0)); push(cn, {0, 1, 0}); push(cd, r - p.y);
            }
            if (hascol) {
                int prim; vector uv;
                float d = xyzdist(1, p, prim, uv);
                if (d < rad[i] + r + margin) {
                    vector cpt = primuv(1, "P", prim, uv);
                    vector nn = normalize(prim_normal(1, prim, uv));
                    float side = dot(p - cpt, nn);
                    if (side < r + margin) {
                        push(ca, i); push(cb, -2); push(cp, cpt); push(cn, nn); push(cd, r - side);
                    }
                }
            }
        }
    }
    int cursor = 0;
    for (int i = 0; i < n; i++) for (int j = i + 1; j < n; j++) {
        if (im[i] <= 0 && im[j] <= 0) continue;
        vector ci = pos[i] + qrotate(q[i], cen[i]), cj = pos[j] + qrotate(q[j], cen[j]);
        if (length(ci - cj) >= rad[i] + rad[j] + margin) continue;
        while (cursor < len(ignore) && ignore[cursor] < i * n + j) cursor++;
        int skip = cursor < len(ignore) && ignore[cursor] == i * n + j;
        int first = len(ca);
        if (sph[i] && sph[j]) {
            vector d = ci - cj; float l = length(d);
            vector nn = l > 1e-6 ? d / l : {0, 1, 0};
            if (skip && !report) push(keep, i * n + j);
            else { push(ca, i); push(cb, j); push(cp, cj + nn * rad[j]); push(cn, nn); push(cd, rad[i] + rad[j] - l); }
            continue;
        }
        for (int side = 0; side < 2; side++) {
            int a = side ? j : i, b = side ? i : j;   // samples of a tested against box b
            if (sph[b]) continue;                      // box a against sphere b is handled from b's side
            vector cA = side ? cj : ci, cB = side ? ci : cj;
            vector pts[];
            if (sph[a]) push(pts, cA);
            else foreach (vector s; samples) push(pts, cA + qrotate(qb[a], half[a] * s));
            foreach (vector p; pts) {
                vector l = qrotate(qinvert(qb[b]), p - cB);
                vector hb = half[b];
                if (sph[a]) {
                    vector cl = set(clamp(l.x, -hb.x, hb.x), clamp(l.y, -hb.y, hb.y), clamp(l.z, -hb.z, hb.z));
                    vector d = l - cl; float dl = length(d);
                    if (dl >= rad[a] + margin) continue;
                    vector nl; float depth;
                    if (dl > 1e-6) { nl = d / dl; depth = rad[a] - dl; }
                    else {
                        vector pen = hb - abs(l);
                        int k = pen.x < pen.y ? (pen.x < pen.z ? 0 : 2) : (pen.y < pen.z ? 1 : 2);
                        nl = 0; setcomp(nl, getcomp(l, k) < 0 ? -1 : 1, k); depth = getcomp(pen, k) + rad[a];
                    }
                    push(ca, a); push(cb, b); push(cp, cB + qrotate(qb[b], cl)); push(cn, qrotate(qb[b], nl)); push(cd, depth);
                } else {
                    vector pen = hb - abs(l);
                    if (pen.x <= -margin || pen.y <= -margin || pen.z <= -margin) continue;
                    int k = pen.x < pen.y ? (pen.x < pen.z ? 0 : 2) : (pen.y < pen.z ? 1 : 2);
                    vector nl = 0; setcomp(nl, getcomp(l, k) < 0 ? -1 : 1, k);
                    push(ca, a); push(cb, b); push(cp, p); push(cn, qrotate(qb[b], nl)); push(cd, getcomp(pen, k));
                }
            }
        }
        if (skip && len(ca) > first && !report) {
            push(keep, i * n + j);
            resize(ca, first); resize(cb, first); resize(cp, first); resize(cn, first); resize(cd, first);
        }
    }
    if (report) {
        // per piece: sorted names of the pieces it touches, "ground" and "collider"
        for (int i = 0; i < n; i++) {
            string touching[];
            for (int c = 0; c < len(ca); c++) {
                int other = ca[c] == i ? cb[c] : (cb[c] == i ? ca[c] : -3);
                if (other == -3) continue;
                string label = other == -1 ? "ground" : (other == -2 ? "collider" : names[other]);
                if (find(touching, label) < 0) push(touching, label);
            }
            touching = sort(touching);
            setpointattrib(0, "contacts", i, touching);
            setpointattrib(0, "contact_count", i, len(touching));
        }
        // every pair that ever touched, coded lo * (n + 2) + hi with ground n and collider n + 1, and its first frame
        int keys[] = detail(0, "rb_touch_keys");
        int firsts[] = detail(0, "rb_touch_first");
        for (int c = 0; c < len(ca); c++) {
            int x = ca[c], y = cb[c] == -1 ? n : (cb[c] == -2 ? n + 1 : cb[c]);
            int key = min(x, y) * (n + 2) + max(x, y);
            if (find(keys, key) < 0) { push(keys, key); push(firsts, int(rint(@Frame))); }
        }
        setdetailattrib(0, "rb_touch_keys", keys);
        setdetailattrib(0, "rb_touch_first", firsts);
        break;
    }
    int nc = len(ca);
    float kn[], bias[], jn[];
    resize(kn, nc); resize(bias, nc); resize(jn, nc);
    for (int c = 0; c < nc; c++) {
        int a = ca[c], b = cb[c]; vector nn = cn[c];
        vector ra = cp[c] - pos[a];
        vector vr = vel[a] + cross(w[a], ra);
        float k = im[a] + dot(nn, cross(iworld(qb[a], ii[a], cross(ra, nn)), ra));
        if (b >= 0) {
            vector rb = cp[c] - pos[b];
            vr -= vel[b] + cross(w[b], rb);
            k += im[b] + dot(nn, cross(iworld(qb[b], ii[b], cross(rb, nn)), rb));
        }
        kn[c] = max(k, 1e-9);
        float vn = dot(vr, nn);
        bias[c] = vn < -1.0 ? -$BOUNCE * vn : 0.0;
    }
    for (int it = 0; it < $ITERATIONS; it++) for (int c = 0; c < nc; c++) {
        int a = ca[c], b = cb[c]; vector nn = cn[c];
        vector ra = cp[c] - pos[a], rb = 0;
        vector vr = vel[a] + cross(w[a], ra);
        if (b >= 0) { rb = cp[c] - pos[b]; vr -= vel[b] + cross(w[b], rb); }
        float vn = dot(vr, nn);
        float total = max(jn[c] + (bias[c] - vn) / kn[c], 0.0);
        float dj = total - jn[c]; jn[c] = total;
        vector J = nn * dj;
        vector vt = vr - nn * vn; float lt = length(vt);
        if (lt > 1e-6) {
            vector t = vt / lt;
            float kt = im[a] + dot(t, cross(iworld(qb[a], ii[a], cross(ra, t)), ra));
            if (b >= 0) kt += im[b] + dot(t, cross(iworld(qb[b], ii[b], cross(rb, t)), rb));
            J -= t * min(lt / max(kt, 1e-9), $FRICTION * total);
        }
        vel[a] += J * im[a]; w[a] += iworld(qb[a], ii[a], cross(ra, J));
        if (b >= 0) { vel[b] -= J * im[b]; w[b] -= iworld(qb[b], ii[b], cross(rb, J)); }
    }
    // positional correction: sequential passes over the contacts, each seeing the shifts made so far
    vector shift[];
    resize(shift, n);
    for (int pass = 0; pass < $ITERATIONS / 2; pass++) for (int c = 0; c < nc; c++) {
        int a = ca[c], b = cb[c];
        float total = im[a] + (b >= 0 ? im[b] : 0.0);
        float depth = cd[c] - dot(shift[a] - (b >= 0 ? shift[b] : set(0, 0, 0)), cn[c]);
        if (depth <= 0.001 || total <= 0) continue;
        float corr = (depth - 0.001) / total;
        shift[a] += cn[c] * corr * im[a];
        if (b >= 0) shift[b] -= cn[c] * corr * im[b];
    }
    for (int i = 0; i < n; i++) pos[i] += shift[i];
    ignore = keep; resize(keep, 0);
}
setdetailattrib(0, "rb_ignore", ignore);
for (int i = 0; i < n; i++) {
    setpointattrib(0, "P", i, pos[i]); setpointattrib(0, "v", i, vel[i]);
    setpointattrib(0, "w", i, w[i]); setpointattrib(0, "orient", i, q[i]);
    matrix3 m = qconvert(q[i]);
    setprimintrinsic(0, "transform", i, m);
}
'''
CONTACT_ITERATIONS = 8
TOUCH_DISTANCE = 0.01  # m: pieces this close count as touching in the contact report
# m: at the end frame a pair counts as intersecting only when a sample lies deeper than this inside the other part;
# resting contact settles within the solver's 0.001 m slop plus one substep of gravity.
PENETRATION_TOLERANCE = 0.005
# faces x corners up to which a piece is checked for convexity (then tested by its face planes, which is fast)
CONVEX_WORK = 400000
NAMING = {'connected': 's@rb_piece = sprintf("piece%d", i@class);',
          # name may be a string (assemble, name) or an integer (voronoifracture in 17.5)
          'name': ('string text = prim(0, "name", @primnum);\n'
                   'int number = prim(0, "name", @primnum);\n'
                   's@rb_piece = attribtype(0, "prim", "name") == 2 ? text : sprintf("piece%d", number);')}
ANGULAR_DAMPING = 0.5


def _number(value):
    return repr(float(value))


def mark_code(params):
    naming = NAMING[params['pieces']]
    return Template(MARK).substitute(NAMING=naming, STATIC_GROUP=params['static_group'],
                                     SPHERE_GROUP=params['sphere_group'])


def setup_code(params):
    velocity = 'set(%s, %s, %s)' % tuple(_number(v) for v in params['initial_velocity'])
    return Template(SETUP).substitute(DENSITY=_number(params['density']), INITIAL_VELOCITY=velocity)


def end_check_code(params):
    return Template(END_CHECK).substitute(GROUND=int(params['ground']), TOLERANCE=_number(PENETRATION_TOLERANCE),
                                          CONVEX_WORK=CONVEX_WORK)


def step_code(params):
    return Template(STEP).substitute(SUBSTEPS=int(params['substeps']), GRAVITY=_number(params['gravity']),
                                     GROUND=int(params['ground']), BOUNCE=_number(params['bounce']),
                                     FRICTION=_number(params['friction']), ITERATIONS=CONTACT_ITERATIONS,
                                     ANGULAR_DAMPING=_number(ANGULAR_DAMPING), TOUCH=_number(TOUCH_DISTANCE))
