"""Fixed VEX of the sculpting nodes (sculpt, sculpt_mirror, voxel_build, sculpt_detail) and of the bake (bake_vex.py).

The server writes every line; a request only fills validated numbers and names in for the $NAMES.  Python 2.7 and 3, no
Houdini imports.
"""
from string import Template

# uv_auto: a smooth bend of the whole mesh while the seams are looked for, and back again
WOBBLE = '''vector low, high;
getbbox(0, low, high);
float size = max(high - low);
v@P += (vector(noise((v@P - low) / (.3 * size) + set(%(seed)d * 17.31, %(seed)d * 5.77, %(seed)d * 11.13))) - .5) * %(amount).9g * size;
'''
BACK = 'v@P = point(1, "P", @ptnum);\n'


def wobble_code(amount, seed):
    return WOBBLE % {'amount': amount, 'seed': seed}


MASK = 'sculpt_mask'   # point attribute 0-1: the painted area
PASSES = 8             # most passes of one clay_buildup stroke that add up
CORES = 96             # most samples of one stroke path

# The outward normal of a point: its faces weighted by area.
NORMAL = r'''function vector st_normal(int geo; int pt) {
    vector n = 0;
    foreach (int pr; pointprims(geo, pt)) { float a = primintrinsic(geo, "measuredarea", pr); n += prim_normal(geo, pr, {0.5, 0.5, 0}) * max(a, 1e-12); }
    return normalize(n);
}
'''

CHOSEN = r'''// fixed mask group: point wrangle; a primitive group gives its points
int chosen = inpointgroup(0, "$GROUP", @ptnum);
foreach (int pr; pointprims(0, @ptnum)) if (inprimgroup(0, "$GROUP", pr)) chosen = 1;
i@group_sc_chosen = chosen;
'''
START_MASK = r'''// fixed start of the mask: point wrangle
float value = 0;
if (haspointattrib(0, "sculpt_mask")) value = point(0, "sculpt_mask", @ptnum);
if ($GROUPED) {
    if (inpointgroup(0, "sc_chosen", @ptnum)) value = 1;
    else if ($FALLOFF > 0) {
        int near = nearpoint(0, "sc_chosen", @P, $FALLOFF);
        if (near >= 0) { vector q = point(0, "P", near); value = max(value, 1 - smooth(0, $FALLOFF, distance(@P, q))); }
    }
}
f@sculpt_mask = clamp(value, 0, 1);
'''

# The stroke's path, resampled as a smooth curve and laid on the surface, with the outward direction at each sample.
PATH = NORMAL + r'''// fixed stroke path: detail wrangle; side 1 is side 0 mirrored
vector want[], path[], dirs[], ends[];
float levels[];
$POINTS
float far = 0;
int count = 0;
for (int s = 0; s < $SIDES; s++) {
    vector line[] = {}, curve[] = {}, out[] = {};   // VEX keeps an array of the round before unless it is emptied
    float raised[] = {};
    foreach (vector w; want) {
        vector q = w;
        if (s) q[$AXIS] = 2 * $ORIGIN - w[$AXIS];
        if ($SNAP) {
            int pr; vector uv;
            float d = xyzdist(0, q, pr, uv);
            if (pr >= 0) { q = primuv(0, "P", pr, uv); far = max(far, d); }
        }
        push(line, q);
        push(ends, q);
    }
    int last = len(line) - 1, each = max($SAMPLES / max(last, 1), 1);
    push(curve, line[0]);
    for (int i = 0; i < last; i++) {
        vector b = line[i], c = line[i + 1], a = i > 0 ? line[i - 1] : 2 * b - c, d = i + 1 < last ? line[i + 2] : 2 * c - b;
        int steps = clamp(int(ceil(distance(b, c) / (0.5 * $RADIUS))), 1, each);
        for (int k = 1; k <= steps; k++) {
            float t = float(k) / steps;
            push(curve, 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t * t * t));
        }
    }
    foreach (vector q; curve) {
        vector dir = 0, face = 0, place = q;
        int pr; vector uv;
        float d = xyzdist(0, q, pr, uv);
        if (pr >= 0) { face = prim_normal(0, pr, uv); if ($SNAP) place = primuv(0, "P", pr, uv); }
        foreach (int pt; nearpoints(0, place, $RADIUS, 64)) {
            vector n = st_normal(0, pt), at = point(0, "P", pt);
            if (dot(n, face) > 0) dir += n * (1.001 - distance(at, place) / $RADIUS);
        }
        dir = length(dir) > 1e-6 ? normalize(dir) : face;
        float level = 0, share = 0;
        if ($CLAY) foreach (int pt; nearpoints(0, place, $RADIUS, 2000)) {
            // how far the surface around lies above this place: clay is laid from there, so hollows fill first
            vector at = point(0, "P", pt);
            if (dot(st_normal(0, pt), dir) <= 0) continue;
            float w = 1.001 - distance(at, place) / $RADIUS;
            level += w * dot(at - place, dir); share += w;
        }
        push(path, place);
        push(out, dir);
        push(raised, share > 0 ? max(level / share, 0) : 0);
    }
    count = len(curve);
    for (int i = 0; i < count; i++) {
        int before = max(i - 1, 0), after = min(i + 1, count - 1);
        push(dirs, normalize(out[before] + 2 * out[i] + out[after]));
        push(levels, (raised[before] + 2 * raised[i] + raised[after]) / 4);
    }
}
setdetailattrib(0, "sc_path", path);
setdetailattrib(0, "sc_dir", dirs);
setdetailattrib(0, "sc_level", levels);
setdetailattrib(0, "sc_count", count);
setdetailattrib(0, "sc_snap", far);
'''

STROKE = NORMAL + r'''// fixed stroke: point wrangle; how strongly each point is touched, and the brush
function float st_weight(vector p; vector n; vector path[]; vector dirs[]; float levels[]; int from; int count; vector foot; vector dir; float level) {
    float best = 1e30, at = 0, weight = 0, blend_level = 0;
    vector blend_foot = 0, blend_dir = 0;
    for (int i = 0; i < max(count - 1, 1); i++) {
        int j = from + i, k = from + min(i + 1, count - 1);
        vector a = path[j], ab = path[k] - path[j];
        float t = dot(ab, ab) > 1e-20 ? clamp(dot(p - a, ab) / dot(ab, ab), 0, 1) : 0;
        float d = distance(p, a + ab * t);
        if (d < best) { best = d; foot = a + ab * t; dir = normalize(lerp(dirs[j], dirs[k], t)); level = lerp(levels[j], levels[k], t); at = (i + t) / max(count - 1, 1); }
        if ($CLAY && d < $RADIUS) {
            float near = pow(1.001 - d / $RADIUS, 2);
            weight += near; blend_foot += near * (a + ab * t); blend_dir += near * lerp(dirs[j], dirs[k], t);
            blend_level += near * lerp(levels[j], levels[k], t);
        }
    }
    float t = best / $RADIUS;
    if (t >= 1) return 0;
    if (weight > 0 && length(blend_dir) > 1e-6 * weight) {
        // one common plane where parts of the stroke lie side by side, or neighbours would be pushed into each other
        foot = blend_foot / weight; dir = normalize(blend_dir); level = blend_level / weight;
    }
    float w = $PROFILE;
    if ($TAPER > 0 && count > 1) w *= smooth(0, $TAPER, at) * smooth(0, $TAPER, 1 - at);
    if (!$THROUGH) w *= smooth(-0.1, 0.4, dot(n, dir));
    return w;
}
// How often the stroke passes over p: 1 on the middle line of a straight stroke, more where it runs back over itself.
function float st_passes(vector p; vector path[]; int from; int count) {
    float over = 0, whole = 0;
    for (int i = 0; i < count - 1; i++) {
        vector a = path[from + i], ab = path[from + i + 1] - a;
        float size = length(ab);
        if (size < 1e-9) continue;
        float mid = dot(p - a, ab / size), half = $RADIUS * $RADIUS - length2(p - a - ab / size * mid);
        whole += size;
        if (half > 0) { half = sqrt(half); over += max(min(size, mid + half) - max(0, mid - half), 0); }
    }
    return whole > 0 ? min(over / min(2 * $RADIUS, whole), $PASSES) : 1;
}
vector path[] = detail(0, "sc_path"), dirs[] = detail(0, "sc_dir");
float levels[] = detail(0, "sc_level"), level = 0;
int count = detail(0, "sc_count");
vector p = @P, n = st_normal(0, @ptnum), moved = 0, foot = 0, dir = 0;
float most = 0, total = 0;
for (int s = 0; s < $SIDES; s++) {
    float w = st_weight(p, n, path, dirs, levels, s * count, count, foot, dir, level);
    vector pull = foot - p, step = 0;
    pull -= dir * dot(pull, dir);
    $STEP
    moved += w * step; total += w; most = max(most, w);
}
if (total > 0) moved *= most / total;
$MASKED
f@sc_weight = most;
$APPLY
'''
PROFILES = {'smooth': '(1 - t * t) * (1 - t * t)', 'sharp': '(1 - t) * (1 - t)', 'flat': '1 - smooth(0.6, 1, t)'}
SOFT_FLAT = '1 - smooth(0.3, 1, t)'   # passes side by side blend into one mass
# clay fills up to a plane laid over the surface; clay_buildup lays the amount again with every pass and only leans to that plane
STEPS = {'move': 'step = $DRAG * $S; if (s) step[$AXIS] = -step[$AXIS];',
         'clay': 'step = dir * clamp($S + level - dot(p - foot, dir), 0, 2 * $S);',
         'clay_buildup': 'float lay = $S * st_passes(p, path, s * count, count);\n'
                         '    step = dir * clamp(lay + 0.4 * (level - dot(p - foot, dir)), 0, 2 * lay);',
         'raise': 'step = dir * $S;', 'dig': 'step = -dir * $S;', 'inflate': 'step = n * $S;', 'pinch': 'step = pull * $S;',
         'groove': 'step = pull * 0.5 - dir * $S;', 'smooth': '', 'mask': '', 'unmask': ''}
MASKED = {'off': '', 'inside': 'float mask = f@sculpt_mask; most *= mask; moved *= mask;',
          'outside': 'float mask = 1 - f@sculpt_mask; most *= mask; moved *= mask;'}

# Each round moves a point towards the middle of its neighbours; points on an open border stay.
SMOOTH = r'''// fixed smoothing: detail wrangle
int n = npoints(0), some[];
vector p[]; float w[];
for (int i = 0; i < n; i++) {
    vector at = point(0, "P", i); float touched = point(0, "sc_weight", i);
    push(p, at); push(w, touched * $S);
    if (touched > 0 && neighbourcount(0, i) == len(pointprims(0, i))) push(some, i);
}
int near[], start[];
foreach (int i; some) { push(start, len(near)); foreach (int j; neighbours(0, i)) push(near, j); }
push(start, len(near));
for (int it = 0; it < $ITERATIONS; it++) {
    vector next[] = p;
    foreach (int k; int i; some) {
        vector mid = 0;
        for (int a = start[k]; a < start[k + 1]; a++) mid += p[near[a]];
        next[i] = lerp(p[i], mid / max(start[k + 1] - start[k], 1), w[i]);
    }
    p = next;
}
foreach (int i; some) setpointattrib(0, "P", i, p[i]);
'''

MIRROR = r'''// fixed side copy: point wrangle; input 0 the changed shape, input 1 the same points before
vector rest = point(1, "P", @ptnum);
float side = (rest[$AXIS] - $ORIGIN) * $SIGN, tol = $TOLERANCE;
f@sc_miss = 0;
if (side < -tol) {
    vector across = rest;
    across[$AXIS] = 2 * $ORIGIN - rest[$AXIS];
    int pr; vector uv;
    f@sc_miss = xyzdist(1, across, pr, uv);
    vector was = primuv(1, "P", pr, uv), now = primuv(0, "P", pr, uv), step = now - was;
    step[$AXIS] = -step[$AXIS];
    @P = rest + step;
} else if (side <= tol) {
    vector on = @P;
    on[$AXIS] = rest[$AXIS];
    @P = on;
}
'''

# Rounded union, intersection or difference of two distance fields: k metres wide, so at most k / 4 is added or taken.
BLEND = r'''// fixed smooth blend: volume wrangle; input 0 the plain result, 1 and 2 the two shapes
float a = $A volumesample(1, 0, @P), b = $B volumesample(2, 0, @P);
float h = max($K - abs(a - b), 0) / $K;
f@surface = $OUT (min(a, b) - h * h * $K * 0.25);
'''

# ---- detail patterns: float sd_height<k>(position, outward normal, uv), about -1 to 1, 0 or -1 where nothing is ------------
PERLIN = r'''function float sd_noise(vector q) { float v = noise(q); return clamp(2 * v - 1, -1, 1); }
'''
PATTERNS = {
    'noise': r'''
    float v = 0, a = 0.55;
    vector q = p / $SIZE + $SEED;
    for (int o = 0; o < 4; o++) { v += a * sd_noise(q); q = q * 2.03 + 7.1; a *= 0.5; }
    return clamp(v * 1.6, -1, 1);''',
    'wrinkles': r'''
    vector q = p / $SIZE, along = $DIR;
    q -= along * dot(q, along) * 0.85;
    vector bend = set(sd_noise(q * 0.5 + 3.3), sd_noise(q * 0.5 + 17.7), sd_noise(q * 0.5 + 31.1));
    q += bend * 0.5 + $SEED;
    float a = 1 - abs(sd_noise(q)), b = 1 - abs(sd_noise(q * 2.17 + 5.5));
    return -clamp(pow(a, 8) + 0.4 * pow(b, 8), 0, 1);''',
    'pores': r'''
    vector q = p / $SIZE + $SEED, cell = floor(q);
    float near = 1e9;
    for (int i = -1; i < 2; i++) for (int j = -1; j < 2; j++) for (int k = -1; k < 2; k++) {
        vector c = cell + set(i, j, k), r = random(c);
        near = min(near, distance(q, c + 0.2 + 0.6 * r));
    }
    return smooth(0.05, 0.45, near) - 1;'''}
FLAT_PATTERNS = {
    'weave': r'''
    float u = s / $SIZE, v = t / $SIZE, pi = 3.14159265;
    float over = floor(u) % 2 == 0 ? 1 : -1, under = floor(v) % 2 == 0 ? 1 : -1;
    float warp = abs(sin(pi * u)) * (0.6 + 0.4 * sin(pi * v) * over), weft = abs(sin(pi * v)) * (0.6 - 0.4 * sin(pi * u) * under);
    return 2 * max(warp, weft) - 1;''',
    'image': r'''
    vector c = texture("$FILE", s / $SIZE, t / $SIZE, "wrap", "repeat", "srccolorspace", "linear");
    return 2 * dot(c, {0.2126, 0.7152, 0.0722}) - 1;'''}


def fill(code, **values):
    # Only numbers go through repr: in the worker (Python 2.7) text can be unicode, whose repr starts with u.
    return Template(code).safe_substitute(dict((k, repr(v) if isinstance(v, (int, float)) else '%s' % v) for k, v in values.items()))


def vector(v):
    return 'set(%s)' % ', '.join(repr(float(c)) for c in v)


def unit(v):
    size = sum(c * c for c in v) ** .5
    return [c / size for c in v]


def height_code(k, p):
    """The VEX functions of one sculpt_detail pattern; its height is sd_height<k>, depth not yet applied."""
    seed = [p['seed'] * f for f in (1.37, 2.71, 3.19)]
    values = dict(SIZE=float(p['size']), SEED=vector(seed), DIR=vector(unit(p['direction'])))
    if p['pattern'] in PATTERNS:
        return 'function float sd_height%d(vector p; vector n; vector uv) {%s\n}\n' % (k, fill(PATTERNS[p['pattern']], **values))
    from file_io import import_path
    flat = 'function float sd_flat%d(float s; float t) {%s\n}\n' % (
        k, fill(FLAT_PATTERNS[p['pattern']], FILE=import_path(p['image']) if p['image'] else '', **values))
    head = 'function float sd_height%d(vector p; vector n; vector uv) {\n' % k
    if p['coords'] == 'uv':
        return flat + head + '    return sd_flat%d(uv.x, uv.y);\n}\n' % k
    # Seen along the three axes and blended by the direction the surface faces.
    return flat + head + ('    vector w = pow(abs(n), 10);\n    w /= max(w.x + w.y + w.z, 1e-9);\n'
                          '    return w.x * sd_flat{0}(p.z, p.y) + w.y * sd_flat{0}(p.x, p.z) + w.z * sd_flat{0}(p.x, p.y);\n}}\n').format(k)


DETAIL = r'''// fixed detail: point wrangle
vector n = st_normal(0, @ptnum);
float h = 0;
if ($UV) {
    int corners[] = pointvertices(0, @ptnum);
    foreach (int c; corners) { vector uv = $READ_UV; h += sd_height0(@P, n, uv) / len(corners); }
} else h = sd_height0(@P, n, 0);
float mask = $MASK_VALUE;
@P += n * h * mask * $DEPTH;
'''


def detail_code(p):
    # uv may be on vertices or on points: attrib() with "vertex" would miss the second.
    return PERLIN + NORMAL + height_code(0, p) + fill(
        DETAIL, UV=int(p['coords'] == 'uv'), DEPTH=float(p['depth']), MASK_VALUE=mask_value(p, 'point(0, "%s", @ptnum)' % MASK),
        READ_UV='hasvertexattrib(0, "uv") ? vector(vertex(0, "uv", c)) : vector(point(0, "uv", @ptnum))')


def mask_value(p, read):
    return {'off': '1', 'inside': read, 'outside': '1 - float(%s)' % read}[p['mask']]


def path_code(stroke, axis, origin):
    points = '\n'.join('push(want, %s);' % vector(q) for q in stroke['path'][:1 if stroke['brush'] == 'move' else None])
    return fill(PATH, POINTS=points, SIDES=1 if axis is None else 2, AXIS=axis or 0, ORIGIN=float(origin), SNAP=int(stroke['snap']),
                RADIUS=float(stroke['radius']), SAMPLES=CORES, CLAY=int(stroke['brush'] in ('clay', 'clay_buildup')))


def stroke_code(stroke, axis):
    s, brush = float(stroke['strength']), stroke['brush']
    apply = '@P += moved;'
    drag = [b - a for a, b in zip(stroke['path'][0], stroke['path'][-1])]
    if brush == 'smooth':
        apply = ''
    elif brush == 'mask':
        apply = 'f@sculpt_mask = max(f@sculpt_mask, most * %r);' % s
    elif brush == 'unmask':
        apply = 'f@sculpt_mask *= 1 - most * %r;' % s
    profile = SOFT_FLAT if brush == 'clay_buildup' and stroke['falloff'] == 'flat' else PROFILES[stroke['falloff']]
    return fill(STROKE, RADIUS=float(stroke['radius']), PROFILE=profile, CLAY=int(brush in ('clay', 'clay_buildup')), TAPER=.5 * float(stroke['taper']),
                THROUGH=int(stroke['through'] or brush == 'move'), SIDES=1 if axis is None else 2, PASSES=float(PASSES),
                STEP=fill(STEPS[brush], S=s, DRAG=vector(drag), AXIS=axis or 0),
                MASKED=MASKED[stroke['mask']], APPLY=apply)


def smooth_code(stroke):
    return fill(SMOOTH, S=float(stroke['strength']), ITERATIONS=int(stroke['iterations']))


def mirror_code(p, tolerance=1e-5):
    return fill(MIRROR, AXIS='xyz'.index(p['axis']), ORIGIN=float(p['origin']), SIGN=1 if p['from_side'] == 'positive' else -1,
                TOLERANCE=float(tolerance))


def blend_code(p):
    signs = {'add': ('', '', ''), 'subtract': ('-', '', '-'), 'intersect': ('-', '-', '-')}[p['operation']]
    return fill(BLEND, A=signs[0], B=signs[1], OUT=signs[2], K=float(p['blend']))
