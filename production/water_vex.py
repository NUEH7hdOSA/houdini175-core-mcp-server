"""Fixed VEX of water_job: a hanging drop, a string of slime or a thread between two surfaces (Python 2.7 and 3, no Houdini imports).

One detail wrangle (SOLVE) computes the whole time at once, so the saved HIP needs no solver, cache or playback: every body of liquid
at every frame becomes one polyline (x radius, y height below the outlet).  MESH turns the polylines of a frame into one closed mesh
that has the same points at every frame.  The server writes every line; a request only chooses the numbers of $SETUP.

The model is a slender column of liquid (Eggers and Dupont 1994) cut into slices of fixed volume whose ends move (Fuchikami, Ishioka
and Kiyono 1999): surface tension is the gradient of the area of the surface, stretching meets three times the shear viscosity and,
for elastic liquids, the stress of the Oldroyd-B model.  A slice thinner than the breaking radius is cut in two.  The choice of this
model and the way it is set up follow the drip module of symplect3d (MIT, see LICENSE-NOTICE.md); the code here is a new one.
Limits: no contact angle, no air, no splash, no sideways motion.
"""

SOLVE = r'''// fixed drip solver: detail wrangle without input; metres, seconds, kilograms
$SETUP
#define PI_ 3.14159265

// The change of the free surface's area with the length of slice i, at a fixed volume.
function void tension(float d[]; float m[]; int top; int bottom; float r[]; float g[]) {
    int n = len(d);
    resize(r, n); resize(g, n);
    for (int i = 0; i < n; i++) { r[i] = sqrt(m[i] / (PI_ * d[i])); g[i] = 0.0; }
    for (int i = 0; i + 1 < n; i++) {
        float h = 0.5 * (d[i] + d[i + 1]), step = r[i] - r[i + 1], sum = r[i] + r[i + 1];
        float side = sqrt(step * step + h * h);
        float a = -0.5 * r[i] / d[i], b = -0.5 * r[i + 1] / d[i + 1];
        g[i] += PI_ * (side * a + sum * (step * a + 0.5 * h) / side);
        g[i + 1] += PI_ * (side * b + sum * (0.5 * h - step * b) / side);
    }
    for (int k = 0; k < 2; k++) {
        int i = k == 0 ? 0 : n - 1;
        int held = k == 0 ? top : bottom;
        float contact = k == 0 ? OUTLET : LOWER;
        float a = -0.5 * r[i] / d[i];
        if (held) {              // a cone from the contact line to the middle of the slice
            float step = contact - r[i], h = 0.5 * d[i];
            float side = sqrt(step * step + h * h);
            g[i] += PI_ * (side * a + (contact + r[i]) * (0.5 * h - step * a) / side);
        } else {                 // a round tip: a paraboloid as long as the slice
            float q = r[i], h = d[i];
            float s = sqrt(q * q + 4.0 * h * h);
            float body = s * s * s - q * q * q;
            g[i] += PI_ / (6.0 * h * h) * (body + 3.0 * q * q * (s - q)) * a + PI_ * q / (6.0 * h * h) * (12.0 * s * h) - PI_ * q * body / (3.0 * h * h * h);
        }
    }
}

// Longest step that stays stable: capillary waves of the shortest slice, stretching, falling.
function float longest(float d[]; float v[]; float r[]) {
    float dt = 1e9;
    float thick = 12.0 * (VISCOSITY - POLYMER) / DENSITY;
    for (int i = 0; i < len(d); i++) {
        float dd = d[i] * d[i];
        float w2 = 2.0 * TENSION / (DENSITY * dd) * (1.0 / max(r[i], PINCH) + 4.0 * r[i] / dd);
        dt = min(dt, max(0.4 / sqrt(w2), 0.2 * thick / dd / w2));
        float pull = abs(v[i + 1] - v[i]);
        if (pull > 0.0) dt = min(dt, 0.04 * d[i] / pull);
        dt = min(dt, 0.2 * sqrt(d[i] / GRAVITY));
    }
    return dt;
}

// One step of a column.  v has one speed more than there are slices; viscous and elastic pull are solved together.
function void advance(float d[]; float v[]; float m[]; float zz[]; float rr[]; float r[]; float g[]; int top; int bottom; float dt) {
    int n = len(d);
    float fade = RELAXATION > 0.0 ? exp(-dt / RELAXATION) : 0.0;
    float stiff[], pull[], diag[], right[];
    resize(stiff, n); resize(pull, n); resize(diag, n + 1); resize(right, n + 1);
    for (int i = 0; i < n; i++) {
        float section = m[i] / d[i];
        // a little extra resistance on the scale of a slice, so that short waves die out instead of tearing thin liquids apart
        float extra = CALM * d[i] * sqrt(DENSITY * TENSION / max(r[i], PINCH));
        float slow = 3.0 * (VISCOSITY - POLYMER + extra), stress = 0.0;
        if (RELAXATION > 0.0) {
            slow += POLYMER * (1.0 - fade) * (2.0 * zz[i] + rr[i]);
            stress = POLYMER / RELAXATION * fade * (zz[i] - rr[i]);
        }
        stiff[i] = section * slow / d[i];
        pull[i] = section * stress + TENSION * g[i];
    }
    for (int j = 0; j <= n; j++) {
        if ((j == 0 && top) || (j == n && bottom)) { diag[j] = 1.0; right[j] = v[j]; continue; }
        float a = j > 0 ? m[j - 1] : 0.0, b = j < n ? m[j] : 0.0;
        float mass = 0.5 * DENSITY * (a + b);
        diag[j] = mass / dt + (j > 0 ? stiff[j - 1] : 0.0) + (j < n ? stiff[j] : 0.0);
        right[j] = mass / dt * v[j] + mass * GRAVITY + (j < n ? pull[j] : 0.0) - (j > 0 ? pull[j - 1] : 0.0);
    }
    for (int j = 1; j <= n; j++) {
        float up = (j == 1 && top) ? 0.0 : -stiff[j - 1];
        float down = (j == n && bottom) ? 0.0 : -stiff[j - 1];
        float f = down / diag[j - 1];
        diag[j] -= f * up;
        right[j] -= f * right[j - 1];
    }
    v[n] = right[n] / diag[n];
    for (int j = n - 1; j >= 0; j--) {
        float up = (j == 0 && top) ? 0.0 : -stiff[j];
        v[j] = (right[j] - up * v[j + 1]) / diag[j];
    }
    for (int i = 0; i < n; i++) {
        float was = d[i];
        d[i] = max(was + (v[i + 1] - v[i]) * dt, 0.2 * was);
        if (RELAXATION > 0.0) {
            float s = d[i] / was;
            zz[i] = 1.0 + (zz[i] * s * s - 1.0) * fade;
            rr[i] = 1.0 + (rr[i] / s - 1.0) * fade;
        }
    }
}

// How long slice i should be: short where the radius changes, longer along an even thread.
function float wanted(float d[]; float m[]; int i) {
    float r = sqrt(m[i] / (PI_ * d[i]));
    int a = max(i - 1, 0), b = min(i + 1, len(d) - 1);
    float change = abs(sqrt(m[a] / (PI_ * d[a])) - sqrt(m[b] / (PI_ * d[b]))) / r;
    return clamp(r * lerp(1.2, 0.35, clamp(change / 0.1, 0.0, 1.0)), PINCH, FINEST);
}

// Cut slices that grew too long, join slices that are too short.
function void remesh(float d[]; float v[]; float m[]; float zz[]; float rr[]; int top; int bottom) {
    for (int i = 0; i < len(d); i++) {
        int n = len(d);
        float aim = wanted(d, m, i);
        if (d[i] > 1.6 * aim && n < MOST) {
            // the section leans towards its neighbours, so that a cut makes no stair
            float here = m[i] / d[i], lean = 0.0;
            if (i > 0 && i + 1 < n) {
                float a = here - m[i - 1] / d[i - 1], b = m[i + 1] / d[i + 1] - here;
                if (a * b > 0.0) lean = clamp(0.125 * (a + b) / here, -0.4, 0.4);
            }
            float half = 0.5 * d[i], whole = m[i];
            d[i] = half; insert(d, i, half);
            m[i] = 0.5 * whole * (1.0 + lean); insert(m, i, 0.5 * whole * (1.0 - lean));
            insert(zz, i, float(zz[i])); insert(rr, i, float(rr[i]));
            insert(v, i + 1, 0.5 * (v[i] + v[i + 1]));
            i++;
        } else if (n > 3 && d[i] < 0.45 * aim) {
            int a = i;           // joins the shorter neighbour
            if (i == n - 1 || (i > 0 && d[i - 1] < d[i + 1])) a = i - 1;
            float whole = m[a] + m[a + 1], share = m[a + 1] / whole;
            float before = m[a] * v[a] + whole * v[a + 1] + m[a + 1] * v[a + 2];
            float gain = (before - whole * (v[a] + v[a + 2])) / whole;    // keeps the momentum
            int first = a == 0 && top, last = a + 2 == n && bottom;
            if (!first && !last) {
                float all = 2.0 * whole + (a > 0 ? m[a - 1] : 0.0) + (a + 2 < n ? m[a + 2] : 0.0);
                v[a] += gain * whole / all; v[a + 2] += gain * whole / all;
            }
            zz[a] = lerp(float(zz[a]), float(zz[a + 1]), share); rr[a] = lerp(float(rr[a]), float(rr[a + 1]), share);
            d[a] = d[a] + d[a + 1]; m[a] = whole;
            removeindex(d, a + 1); removeindex(m, a + 1); removeindex(zz, a + 1); removeindex(rr, a + 1); removeindex(v, a + 1);
            i = max(a - 1, -1);
        }
    }
}

// Every body: where it starts in the lists of slices, how many it has, its upper end, and what holds it.
int first[], count[], tops[], bottoms[];
float high[];
float D[], V[], M[], Z[], R[];            // V: one more per body, so body k starts at first[k] + k
float ballz[], ballv[], ballm[];          // small drops are balls that only fall
float gap = GAP0;
int steps = 0, late = 0, frame = 0;
float lost = 0.0;

push(first, 0); push(tops, 1); push(high, 0.0);
if (BRIDGE) {
    int n = max(6, int(ceil(GAP0 / FINEST)));
    for (int i = 0; i < n; i++) {
        float s = (i + 0.5) / n;
        float q = lerp(OUTLET, LOWER, s) * (1.0 - 0.3 * s * (1.0 - s));
        push(D, GAP0 / n); push(M, PI_ * q * q * GAP0 / n);
    }
    push(count, n); push(bottoms, 1);
} else {
    int n = 5;
    for (int i = 0; i < n; i++) {
        float s = (i + 0.5) / n;
        push(D, 0.5 * OUTLET / n); push(M, PI_ * OUTLET * OUTLET * (1.0 - s) * 0.5 * OUTLET / n);
    }
    push(count, n); push(bottoms, 0);
}
foreach (float x; D) { push(Z, 1.0); push(R, 1.0); push(V, 0.0); }
push(V, 0.0);

for (frame = 0; frame <= FRAMES && !late; frame++) {
    if (frame > 0) {
        float span = 1.0 / FPS, clock = (frame - 1) * span, speed = 0.0;
        if (BRIDGE) {
            float s0 = clamp(clock / PULL, 0.0, 1.0), s1 = clamp((clock + span) / PULL, 0.0, 1.0);
            speed = (GAP1 - GAP0) * (s1 * s1 * (3.0 - 2.0 * s1) - s0 * s0 * (3.0 - 2.0 * s0)) / span;
        }
        for (int b = 0; b < len(ballz); b++) { ballz[b] += (ballv[b] + 0.5 * GRAVITY * span) * span; ballv[b] += GRAVITY * span; }
        float left[];
        resize(left, 0);
        foreach (int c; count) push(left, span);
        for (int k = 0; k < len(count); k++) {
            float d[] = D[first[k]:first[k] + count[k]], m[] = M[first[k]:first[k] + count[k]];
            float zz[] = Z[first[k]:first[k] + count[k]], rr[] = R[first[k]:first[k] + count[k]];
            float v[] = V[first[k] + k:first[k] + k + count[k] + 1];
            int top = tops[k], bottom = bottoms[k], old = count[k], cut = -1;
            float upper = high[k], r[], g[];
            if (bottom) v[len(d)] = speed;
            float tall = 0.0, whole = 0.0;
            foreach (float x; d) tall += x;
            foreach (float x; m) whole += x;
            if (top != bottom && tall < 0.12 * (top ? OUTLET : LOWER)) {
                // a film too thin to hang: it rests until enough liquid has come
                float grow = top ? 1.0 + FLOW * span / whole : 1.0;
                for (int i = 0; i < len(d); i++) { d[i] *= grow; m[i] *= grow; }
                for (int i = 0; i <= len(d); i++) v[i] = bottom ? speed : 0.0;
                left[k] = 0.0;
                if (bottom) upper = gap + speed * span - tall;
            }
            while (left[k] > 0.0 && cut < 0) {
                tension(d, m, top, bottom, r, g);
                float h = longest(d, v, r);
                h = h > left[k] ? left[k] : (1.5 * h > left[k] ? 0.5 * left[k] : h);
                if (top) m[0] += FLOW * h;
                float was = v[0];
                advance(d, v, m, zz, rr, r, g, top, bottom, h);
                if (!top) upper += v[0] * h;
                left[k] -= h;
                if (left[k] < 1e-9) left[k] = 0.0;
                remesh(d, v, m, zz, rr, top, bottom);
                int n = len(d);
                // the thinnest slice between thicker ones breaks
                float thin = PINCH;
                for (int i = 1; i + 1 < n; i++) {
                    float q = sqrt(m[i] / (PI_ * d[i]));
                    if (q < thin) { thin = q; cut = i; }
                }
                steps += n;
                if (steps > WORK) { late = 1; break; }
            }
            // back into the lists; a cut makes one body more
            int n = len(d), at = first[k], a = cut < 0 ? n : cut + 1;
            if (cut >= 0) {
                float half = 0.5 * d[cut], part = 0.5 * m[cut];
                d[cut] = half; m[cut] = part;
                insert(d, cut, half); insert(m, cut, part); insert(zz, cut, float(zz[cut])); insert(rr, cut, float(rr[cut]));
                float mid = 0.5 * (v[cut] + v[cut + 1]);
                insert(v, cut + 1, mid); insert(v, cut + 1, mid);
                n++;
            }
            float D2[] = D[0:at], M2[] = M[0:at], Z2[] = Z[0:at], R2[] = R[0:at], V2[] = V[0:at + k];
            append(D2, d); append(M2, m); append(Z2, zz); append(R2, rr); append(V2, v);
            append(D2, D[at + old:len(D)]); append(M2, M[at + old:len(M)]); append(Z2, Z[at + old:len(Z)]); append(R2, R[at + old:len(R)]);
            append(V2, V[at + k + old + 1:len(V)]);
            D = D2; M = M2; Z = Z2; R = R2; V = V2;
            high[k] = upper;
            count[k] = a;
            if (cut >= 0) {
                float down = upper;
                for (int i = 0; i < a; i++) down += d[i];
                insert(first, k + 1, at + a); insert(count, k + 1, n - a); insert(tops, k + 1, 0); insert(bottoms, k + 1, bottom);
                insert(high, k + 1, down); insert(left, k + 1, float(left[k]));
                bottoms[k] = 0;
                if (left[k] > 0.0) k--;
            }
            int run = 0;
            for (int q = 0; q < len(count); q++) { first[q] = run; run += count[q]; }
            if (late) break;
        }
        gap += speed * span;
        // bodies end at the floor; small free ones become balls; what falls on the liquid below joins it
        float below = 0.0;
        for (int k = len(count) - 1; k >= 0; k--) {
            int at = first[k], n = count[k], drop = 0;
            if (!bottoms[k]) {
                float z = high[k];
                int keep = 0;
                for (int i = 0; i < n; i++) { if (z < FALL) keep++; z += D[at + i]; }
                if (BRIDGE && !tops[k] && 0.5 * (high[k] + z) > high[len(high) - 1]) { for (int i = 0; i < n; i++) below += M[at + i]; drop = n; }
                else if (!tops[k] && keep < 3) { for (int i = 0; i < n; i++) lost += M[at + i]; drop = n; }
                else if (keep < n && keep >= 3) {
                    for (int i = keep; i < n; i++) lost += M[at + i];
                    for (int i = keep; i < n; i++) { removeindex(D, at + keep); removeindex(M, at + keep); removeindex(Z, at + keep); removeindex(R, at + keep); removeindex(V, at + k + keep + 1); }
                    count[k] = keep;
                } else if (!tops[k]) {
                    float whole = 0.0, middle = 0.0, move = 0.0;
                    z = high[k];
                    for (int i = 0; i < n; i++) { float q = M[at + i]; whole += q; middle += q * (z + 0.5 * D[at + i]); move += q * 0.5 * (V[at + k + i] + V[at + k + i + 1]); z += D[at + i]; }
                    if (whole < 4.19 * pow(SMALL, 3.0)) { push(ballz, middle / whole); push(ballv, move / whole); push(ballm, whole); drop = n; }
                }
            }
            if (drop) {
                for (int i = 0; i < n; i++) { removeindex(D, at); removeindex(M, at); removeindex(Z, at); removeindex(R, at); removeindex(V, at + k); }
                removeindex(V, at + k);
                removeindex(first, k); removeindex(count, k); removeindex(tops, k); removeindex(bottoms, k); removeindex(high, k);
            }
            int run = 0;
            for (int q = 0; q < len(count); q++) { first[q] = run; run += count[q]; }
        }
        // a ball that rises back into the liquid above, or reaches the floor
        for (int b = len(ballz) - 1; b >= 0; b--) {
            float tip = 0.0;
            for (int i = 0; i < count[0]; i++) tip += D[i];
            int back = ballz[b] < tip, under = BRIDGE && ballz[b] > high[len(high) - 1];
            if (under) below += ballm[b];
            if (back) M[0] = M[0] + ballm[b];
            else if (!under && ballz[b] > FALL) lost += ballm[b];
            if (back || under || ballz[b] > FALL) { removeindex(ballz, b); removeindex(ballv, b); removeindex(ballm, b); }
        }
        if (below > 0.0) {
            int n = count[len(count) - 1], at = len(M) - n;
            float whole = 0.0;
            for (int i = 0; i < n; i++) whole += M[at + i];
            for (int i = 0; i < n; i++) M[at + i] = M[at + i] * (1.0 + below / whole);
        }
    }
    // one polyline per body
    for (int k = 0; k < len(count) + len(ballz); k++) {
        int line = addprim(0, "polyline");
        if (k >= len(count)) {
            int b = k - len(count);
            float q = pow(ballm[b] / (PI_ * 4.0 / 3.0), 1.0 / 3.0);
            for (int i = 0; i <= 8; i++) { float s = PI_ * i / 8; addvertex(0, line, addpoint(0, set((i % 8) ? q * sin(s) : 0.0, q * cos(s) - ballz[b], 0))); }
            setprimattrib(0, "held", line, 0); setprimattrib(0, "volume", line, float(ballm[b]));
        } else {
            int at = first[k], n = count[k];
            float z = high[k], whole = 0.0;
            if (tops[k]) addvertex(0, line, addpoint(0, set(OUTLET, -z, 0)));
            else addvertex(0, line, addpoint(0, set(0, 0.5 * D[at] - z, 0)));
            for (int i = 0; i < n; i++) {
                addvertex(0, line, addpoint(0, set(sqrt(M[at + i] / (PI_ * D[at + i])), -z - 0.5 * D[at + i], 0)));
                z += D[at + i]; whole += M[at + i];
            }
            if (bottoms[k]) addvertex(0, line, addpoint(0, set(LOWER, -z, 0)));
            else addvertex(0, line, addpoint(0, set(0, -z - 0.5 * D[at + n - 1], 0)));
            setprimattrib(0, "held", line, tops[k] + 2 * bottoms[k]); setprimattrib(0, "volume", line, whole);
        }
        setprimattrib(0, "frame", line, frame);
    }
}
setdetailattrib(0, "late", late); setdetailattrib(0, "lost", lost); setdetailattrib(0, "work", steps);
'''

MESH = r'''// fixed drip mesh: detail wrangle over the polylines of all frames; always RINGS x SIDES points
$SETUP
#define PI_ 3.14159265
int base = -1;
int show = clamp(int(@Frame) - 1 + SHIFT, 0, FRAMES);
int lines[];
float size[];
for (int p = 0; p < nprimitives(0); p++) {
    int f = prim(0, "frame", p);
    if (f != show) continue;
    int held = prim(0, "held", p);
    float volume = prim(0, "volume", p);
    push(lines, p); push(size, held ? -1.0 : -volume);        // what is held comes first, then the largest
}
int order[] = argsort(size);
float X[], Y[], NX[], NY[];
int bodies = min(len(lines), RINGS / 8);
// how many rings each body gets: by its length along the outline
float length_[], total = 0.0;
int from[];
float x[], y[], way[];
for (int k = 0; k < bodies; k++) {
    int pts[] = primpoints(0, lines[order[k]]);
    int held = prim(0, "held", lines[order[k]]);
    int n = len(pts);
    float px[], q[], tilt[];
    resize(px, 0); resize(q, 0); resize(tilt, n);
    foreach (int pt; pts) { vector P = point(0, "P", pt); push(px, float(P.y)); push(q, float(P.x * P.x)); }
    // a smooth outline: a monotone cubic of the squared radius, which keeps tips round and necks thin
    for (int i = 0; i < n; i++) {
        float a = i > 0 ? (q[i] - q[i - 1]) / (px[i] - px[i - 1]) : 0.0, b = i + 1 < n ? (q[i + 1] - q[i]) / (px[i + 1] - px[i]) : 0.0;
        if (i == 0) tilt[i] = b; else if (i == n - 1) tilt[i] = a;
        else tilt[i] = a * b > 0.0 ? 2.0 * a * b / (a + b) : 0.0;
    }
    push(from, len(x));
    float far = 0.0;
    for (int i = 0; i + 1 < n; i++) {
        float h = px[i + 1] - px[i];
        int start = i == 0 && q[0] < 1e-14, end = i == n - 2 && q[n - 1] < 1e-14;
        int parts = start || end ? 12 : 4;
        for (int j = (i == 0 ? 0 : 1); j <= parts; j++) {
            float t = float(j) / parts;
            if (start) t = t * t; else if (end) t = 1.0 - (1.0 - t) * (1.0 - t);
            float t2 = t * t, t3 = t2 * t;
            float w = q[i] * (2.0 * t3 - 3.0 * t2 + 1.0) + h * tilt[i] * (t3 - 2.0 * t2 + t) + q[i + 1] * (3.0 * t2 - 2.0 * t3) + h * tilt[i + 1] * (t3 - t2);
            float nx = sqrt(max(w, 0.0)), ny = px[i] + h * t;
            if (len(x) > from[k]) far += sqrt((nx - x[len(x) - 1]) * (nx - x[len(x) - 1]) + (ny - y[len(y) - 1]) * (ny - y[len(y) - 1]));
            push(x, nx); push(y, ny); push(way, far);
        }
    }
    push(length_, far); total += far;
}
push(from, len(x));
int used = 0;
for (int k = 0; k < bodies; k++) {
    int rest = RINGS - used - 8 * (bodies - 1 - k);
    int n = k == bodies - 1 ? rest : clamp(int(RINGS * length_[k] / total), 8, rest);
    used += n;
    int at = from[k];
    for (int j = 0; j < n; j++) {
        float s = length_[k] * j / (n - 1);
        while (at + 2 < from[k + 1] && way[at + 1] < s) at++;
        float t = clamp((s - way[at]) / max(way[at + 1] - way[at], 1e-12), 0.0, 1.0);
        float dx = x[at + 1] - x[at], dy = y[at + 1] - y[at];
        float l = max(sqrt(dx * dx + dy * dy), 1e-12);
        push(X, x[at] + dx * t); push(Y, y[at] + dy * t); push(NX, -dy / l); push(NY, dx / l);
    }
    int first = used - n, last = used - 1;
    if (X[first] < 1e-7) { NX[first] = 0.0; NY[first] = 1.0; }
    if (X[last] < 1e-7) { NX[last] = 0.0; NY[last] = -1.0; }
}
for (int p = nprimitives(0) - 1; p >= 0; p--) removeprim(0, p, 1);
for (int j = 0; j < RINGS; j++) for (int i = 0; i < SIDES; i++) {
    float a = 2.0 * PI_ * i / SIDES;
    int pt = addpoint(0, set(X[j] * cos(a), Y[j], X[j] * sin(a)));
    if (base < 0) base = pt;
    setpointattrib(0, "N", pt, normalize(set(NX[j] * cos(a), NY[j], NX[j] * sin(a))));
}
for (int j = 0; j + 1 < RINGS; j++) for (int i = 0; i < SIDES; i++) {
    int n = (i + 1) % SIDES;
    addprim(0, "poly", base + j * SIDES + i, base + (j + 1) * SIDES + i, base + (j + 1) * SIDES + n, base + j * SIDES + n);
}
'''
