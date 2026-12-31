"""Texture-authoring COP2 nodes of the textures block: tileable patterns, masks and layer blending.

Each node is one VOP COP2 (a generator or a filter) with the fixed VEX below, in the same form as cop_vex: only validated
literals are filled in, never client text.  Patterns use whole cell counts, so every one of them tiles.  Lengths are
fractions of the image width, so a graph looks the same at every resolution.  Generators cook in 32 bits, which the filters
after them keep: the 17.5 default, 16-bit float, shows steps in a normal map.  Python 2.7 and 3, no Houdini imports.
"""
from sop_catalog import ENUM, FLOAT, INT, TOGGLE

CHANNELS = ('lum', 'red', 'green', 'blue', 'alpha')
GEN, FILTER = 'vopcop2gen', 'vopcop2filter'
CELLS = lambda default: ('i2', 1, 256, list(default))
SEED = INT(0, 9999, 1)
MAX_STOPS = 8
STOPS = ('stops', 0, 1, [[0., 0., 0., 0.], [1., 1., 1., 1.]])

# ---- VEX library: only the functions a node names in 'uses' are written into it ------------------------------------
LIBRARY = {
    'wrap': '''function int tx_wrap(int a; int n) { return ((a % n) + n) % n; }''',
    'hash': '''function float tx_hash(int x; int y; int s) {
    vector k = set(float(x) + 0.5, float(y) + 0.5, float(s) + 0.5);
    return rand(k);
}''',
    'step': '''function float tx_step(float a; float b; float v) {
    float t = clamp((v - a) / max(b - a, 0.000001), 0.0, 1.0);
    return t * t * (3.0 - 2.0 * t);
}''',
    'grad': '''function float tx_corner(int cx; int cy; int nx; int ny; int s; float dx; float dy) {
    float a = 6.2831853 * tx_hash(tx_wrap(cx, nx), tx_wrap(cy, ny), s);
    return cos(a) * dx + sin(a) * dy;
}
function float tx_grad(float x; float y; int nx; int ny; int s) {
    int cx = int(floor(x));
    int cy = int(floor(y));
    float fx = x - float(cx);
    float fy = y - float(cy);
    float wx = fx * fx * fx * (fx * (fx * 6.0 - 15.0) + 10.0);
    float wy = fy * fy * fy * (fy * (fy * 6.0 - 15.0) + 10.0);
    float low = lerp(tx_corner(cx, cy, nx, ny, s, fx, fy), tx_corner(cx + 1, cy, nx, ny, s, fx - 1.0, fy), wx);
    float high = lerp(tx_corner(cx, cy + 1, nx, ny, s, fx, fy - 1.0), tx_corner(cx + 1, cy + 1, nx, ny, s, fx - 1.0, fy - 1.0), wx);
    return 1.4142136 * lerp(low, high, wy);
}''',
    # Every octave has its own shift: gradient noise is 0 on its grid, which would show as straight lines.
    'fbm': '''function float tx_fbm(float u; float v; int nx; int ny; int octaves; float rough; int s; int kind) {
    float total = 0.0;
    float most = 0.0;
    float amp = 1.0;
    int mx = nx;
    int my = ny;
    for (int i = 0; i < octaves; i++) {
        float n = tx_grad(u * float(mx) + tx_hash(i, 5, s), v * float(my) + tx_hash(i, 6, s), mx, my, s + 31 * i);
        if (kind == 1) n = 1.0 - 2.0 * abs(n);
        if (kind == 2) n = 2.0 * abs(n) - 1.0;
        total += amp * n;
        most += amp;
        amp *= rough;
        mx *= 2;
        my *= 2;
    }
    return total / most;
}''',
}
ORDER = ('wrap', 'hash', 'step', 'grad', 'fbm')
NEEDS = {'hash': (), 'wrap': (), 'step': (), 'grad': ('wrap', 'hash'), 'fbm': ('wrap', 'hash', 'grad')}
UV = '''float u = (float(IX) + 0.5) / float(XRES);
float v = (float(IY) + 0.5) / float(YRES);
'''
GREY = 'R = tone;\nG = tone;\nB = tone;\nA = 1.0;'


def _pixel(slot):
    """Wrapped pixel readers of one input: a colour component (3 = luminance, 4 = alpha) and a bilinear one."""
    return '''function float tx_px{0}(int c; int x; int y; int w; int h) {{
    int px = ((x % w) + w) % w;
    int py = ((y % h) + h) % h;
    if (c == 4) return iplaneindex({0}, "A") < 0 ? 1.0 : cinput({0}, iplaneindex({0}, "A"), 0, 0, px, py, 1);
    if (c < 3) return cinput({0}, iplaneindex({0}, "C"), 0, c, px, py, 1);
    float r = cinput({0}, iplaneindex({0}, "C"), 0, 0, px, py, 1);
    float g = cinput({0}, iplaneindex({0}, "C"), 0, 1, px, py, 1);
    float b = cinput({0}, iplaneindex({0}, "C"), 0, 2, px, py, 1);
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}}
function float tx_at{0}(int c; float x; float y; int w; int h) {{
    int cx = int(floor(x));
    int cy = int(floor(y));
    float fx = x - float(cx);
    float fy = y - float(cy);
    float low = lerp(tx_px{0}(c, cx, cy, w, h), tx_px{0}(c, cx + 1, cy, w, h), fx);
    float high = lerp(tx_px{0}(c, cx, cy + 1, w, h), tx_px{0}(c, cx + 1, cy + 1, w, h), fx);
    return lerp(low, high, fy);
}}'''.format(slot)


COMPONENT = {'lum': 3, 'red': 0, 'green': 1, 'blue': 2, 'alpha': 4}
SIZE = 'int w = int(XRES);\nint h = int(YRES);\nint x = int(IX);\nint y = int(IY);\n'


def _gen(params, uses, body, description, **more):
    return dict({'op': GEN, 'inputs': 0, 'params': params, 'controls': [('depth', 'menu', 'float32')], 'uses': uses, 'body': UV + body + '\n' + GREY,
                 'description': description, 'data': True}, **more)


def _filter(inputs, params, body, description, data=False, min_inputs=None, uses=(), color=False):
    entry = {'op': FILTER, 'inputs': inputs, 'params': params, 'controls': [('maskinput', 'menu', 'off')], 'uses': uses,
             'body': SIZE + (body or '') + ('' if color else '\n' + GREY), 'description': description, 'data': data}
    if min_inputs is not None:
        entry['min_inputs'] = min_inputs
    return entry


ENTRIES = {
    'cop_tile_noise': _gen(
        {'style': ENUM(('smooth', 'ridged', 'billow', 'bands', 'veins', 'ripples'), 'smooth'), 'cells': CELLS([6, 6]), 'octaves': INT(1, 8, 5),
         'roughness': FLOAT(0, 1, .5), 'warp': FLOAT(0, 1, 0.), 'bands': FLOAT(1, 40, 6.), 'contrast': FLOAT(.1, 8, 1.3), 'seed': SEED},
        ('fbm',), '''int nx = p_cells_x;
int ny = p_cells_y;
if (p_warp > 0.0) {
    float du = tx_fbm(u, v, 4, 4, 3, 0.5, p_seed + 501, 0);
    float dv = tx_fbm(u, v, 4, 4, 3, 0.5, p_seed + 907, 0);
    u += 0.25 * p_warp * du;
    v += 0.25 * p_warp * dv;
}
float n = tx_fbm(u, v, nx, ny, p_octaves, p_roughness, p_seed, p_style == 3 || p_style == 5 ? 0 : (p_style == 4 ? 1 : p_style));
if (p_style == 3) n = sin(6.2831853 * p_bands * n);
if (p_style == 5) n = 0.9 * sin(6.2831853 * floor(p_bands + 0.5) * v + 1.5 * n) + 0.1 * n;
float tone = clamp(0.5 + 0.5 * p_contrast * n, 0.0, 1.0);
if (p_style == 4) tone = pow(clamp(0.5 + 0.5 * n, 0.0, 1.0), 9.0 / p_contrast);''',
        'Tileable fractal noise, 0-1 around 0.5. cells [across, up] are whole counts of the largest features (very different '
        'counts give streaks: wood grain, brushed metal). ridged makes veins and cracks, billow lumps, bands wood rings or marble '
        '(bands lines), veins thin bright lines on black, ripples bands (a whole number) waves across the image that part and join '
        '(sand, furrows, stripes of an animal; octaves 1 keeps them clean). warp bends it.'),
    'cop_cells': _gen(
        {'output': ENUM(('distance', 'border', 'random', 'stones', 'plates', 'rings', 'curls'), 'distance'), 'cells': CELLS([8, 8]), 'jitter': FLOAT(0, 1, 1.),
         'warp': FLOAT(0, 1, 0.), 'gap': FLOAT(0, 1, .12), 'bevel': FLOAT(.01, 1, .15), 'variation': FLOAT(0, 1, .3), 'seed': SEED},
        ('wrap', 'hash', 'step', 'fbm'), '''if (p_warp > 0.0) {
    float du = tx_fbm(u, v, p_cells_x, p_cells_y, 4, 0.6, p_seed + 501, 0);
    float dv = tx_fbm(u, v, p_cells_x, p_cells_y, 4, 0.6, p_seed + 907, 0);
    u += 0.8 * p_warp * du / float(p_cells_x);
    v += 0.8 * p_warp * dv / float(p_cells_y);
}
float gx = u * float(p_cells_x);
float gy = v * float(p_cells_y);
int cx = int(floor(gx));
int cy = int(floor(gy));
float best = 100.0;
float nearx = 0.0;
float neary = 0.0;
int bx = 0;
int by = 0;
for (int j = -1; j <= 1; j++) {
    for (int i = -1; i <= 1; i++) {
        int qx = tx_wrap(cx + i, p_cells_x);
        int qy = tx_wrap(cy + j, p_cells_y);
        float dx = float(cx + i) + 0.5 + p_jitter * (tx_hash(qx, qy, p_seed) - 0.5) - gx;
        float dy = float(cy + j) + 0.5 + p_jitter * (tx_hash(qx, qy, p_seed + 77) - 0.5) - gy;
        float d = dx * dx + dy * dy;
        if (d < best) {
            best = d;
            nearx = dx;
            neary = dy;
            bx = cx + i;
            by = cy + j;
        }
    }
}
float tone = clamp(sqrt(best), 0.0, 1.0);
if (p_output == 2) tone = tx_hash(tx_wrap(bx, p_cells_x), tx_wrap(by, p_cells_y), p_seed + 191);
if (p_output == 6) {
    float lie = tx_hash(tx_wrap(bx, p_cells_x), tx_wrap(by, p_cells_y), p_seed + 191);
    float wind = atan2(neary, nearx) * (lie > 0.5 ? 1.0 : -1.0) + 6.2831853 * (2.6 * sqrt(best) + lie);
    float lock = 0.5 + 0.5 * sin(wind);
    tone = clamp((0.25 + 0.75 * sqrt(lock)) * (1.0 - 0.75 * best) * (1.0 - p_variation * lie), 0.0, 1.0);
}
if (p_output == 1 || (p_output > 2 && p_output < 6)) {
    float edge = 100.0;
    for (int j = -2; j <= 2; j++) {
        for (int i = -2; i <= 2; i++) {
            if (i != 0 || j != 0) {
                int qx = tx_wrap(bx + i, p_cells_x);
                int qy = tx_wrap(by + j, p_cells_y);
                float dx = float(bx + i) + 0.5 + p_jitter * (tx_hash(qx, qy, p_seed) - 0.5) - gx;
                float dy = float(by + j) + 0.5 + p_jitter * (tx_hash(qx, qy, p_seed + 77) - 0.5) - gy;
                float ex = dx - nearx;
                float ey = dy - neary;
                float dist = max(sqrt(ex * ex + ey * ey), 0.00001);
                edge = min(edge, (0.5 * (nearx + dx) * ex + 0.5 * (neary + dy) * ey) / dist);
            }
        }
    }
    tone = clamp(2.0 * edge, 0.0, 1.0);
    if (p_output == 3) {
        float rise = 1.0 - min(1.8 * max(tone - 0.08, 0.0), 1.0);
        tone = sqrt(max(1.0 - rise * rise, 0.0)) * (1.0 - 0.3 * tx_hash(tx_wrap(bx, p_cells_x), tx_wrap(by, p_cells_y), p_seed + 191));
    }
    if (p_output == 4) tone = tx_step(p_gap, p_gap + p_bevel, tone) * (1.0 - p_variation * tx_hash(tx_wrap(bx, p_cells_x), tx_wrap(by, p_cells_y), p_seed + 191));
    if (p_output == 5) {
        float part = tx_fbm(u, v, p_cells_x * 2, p_cells_y * 2, 2, 0.5, p_seed + 333, 0);
        tone = tx_step(p_gap, p_gap + p_bevel, tone) * (1.0 - tx_step(p_gap + 2.0 * p_bevel, p_gap + 3.0 * p_bevel, tone));
        tone *= 1.0 - tx_step(0.1, 0.35, p_variation * 2.0 * part);
    }
}''',
        'Tileable cells (Voronoi), 0-1. distance: 0 at each cell point, brighter outwards. border: 0 on the lines between cells, '
        'brighter inwards (cracked mud, stone, scales, leather; cop_scan turns it into sharp lines). random: one grey per cell. stones: rounded stones of varied height over black gaps. '
        'plates: flat pieces of varied height (variation) over gaps (gap, bevel): dried mud, bark, hide, spots of a giraffe. rings: broken rings (rosettes of a leopard). curls: a spiral lock in every cell (fleece). '
        'Unequal cells stretch the pieces, warp makes their borders ragged.'),
    'cop_bricks': _gen(
        {'output': ENUM(('height', 'mask', 'random'), 'height'), 'cells': CELLS([4, 8]), 'shift': FLOAT(0, 1, .5), 'gap': FLOAT(0, .5, .08),
         'bevel': FLOAT(0, .5, .06), 'round': FLOAT(0, .5, .04), 'variation': FLOAT(0, 1, .25), 'seed': SEED},
        ('wrap', 'hash', 'step'), '''float gy = v * float(p_cells_y);
int cy = int(floor(gy));
float gx = u * float(p_cells_x) + (cy % 2 != 0 ? p_shift : 0.0);
int cx = int(floor(gx));
float unit = float(max(p_cells_x, p_cells_y));
float halfx = 0.5 * unit / float(p_cells_x);
float halfy = 0.5 * unit / float(p_cells_y);
float dx = abs(gx - float(cx) - 0.5) * 2.0 * halfx;
float dy = abs(gy - float(cy) - 0.5) * 2.0 * halfy;
float corner = p_round;
float qx = dx - (halfx - 0.5 * p_gap - corner);
float qy = dy - (halfy - 0.5 * p_gap - corner);
float ox = max(qx, 0.0);
float oy = max(qy, 0.0);
float inside = corner - sqrt(ox * ox + oy * oy) - min(max(qx, qy), 0.0);
float shade = tx_hash(tx_wrap(cx, p_cells_x), cy, p_seed);
float cover = tx_step(0.0, max(p_bevel, 0.01), inside);
float tone = cover;
if (p_output == 0) tone = cover * (1.0 - p_variation * shade);
if (p_output == 2) tone = shade;''',
        'Tileable bricks, tiles or planks, 0-1. cells [across, up]; shift moves every second row by that part of a brick (needs an '
        'even number of rows; 0 or 1 = a plain grid). gap, bevel and round are parts of the smaller brick side. height: beveled bricks '
        'of varied height over black gaps; mask: the same without variation; random: one grey per brick.'),
    'cop_weave': _gen(
        {'pattern': ENUM(('plain', 'twill', 'basket'), 'plain'), 'cells': CELLS([32, 32]), 'width': FLOAT(.2, 1, .85), 'fuzz': FLOAT(0, 1, .2),
         'seed': SEED},
        ('fbm',), '''float gx = u * float(p_cells_x);
float gy = v * float(p_cells_y);
int cx = int(floor(gx));
int cy = int(floor(gy));
float tone = 0.0;
for (int k = 0; k < 2; k++) {
    float across = k == 0 ? gx - float(cx) - 0.5 : gy - float(cy) - 0.5;
    float along = k == 0 ? gy - float(cy) : gx - float(cx);
    int up[];
    resize(up, 3);
    for (int i = -1; i <= 1; i++) {
        int ax = k == 0 ? cx : cx + i;
        int ay = k == 0 ? cy + i : cy;
        int over = 0;
        if (p_pattern == 0) over = (ax + ay + 8) % 2 == 0;
        if (p_pattern == 1) over = (ax + ay + 8) % 4 < 2;
        if (p_pattern == 2) over = ((ax + 8) / 2 + (ay + 8) / 2) % 2 == 0;
        up[i + 1] = k == 0 ? over : 1 - over;
    }
    float side = along < 0.5 ? float(up[0]) : float(up[2]);
    float mid = float(up[1]);
    float t = abs(along - 0.5);
    float level = lerp(mid, 0.5 * (mid + side), t * t * 4.0);
    float a = across * 2.0 / p_width;
    if (abs(a) < 1.0) tone = max(tone, 0.12 + (0.2 + 0.68 * level) * sqrt(1.0 - a * a));
}
if (p_fuzz > 0.0) tone *= 1.0 - 0.5 * p_fuzz * (0.5 + 0.5 * tx_fbm(u, v, p_cells_x * 4, p_cells_y * 4, 2, 0.6, p_seed, 0));
tone = clamp(tone, 0.0, 1.0);''',
        'Tileable woven cloth as a height, 0-1: threads crossing over and under. cells are threads across and up, a multiple of 2 for '
        'plain and of 4 for twill (denim) and basket. width is the thread width, fuzz breaks it up.'),
    'cop_scratches': _gen(
        {'cells': CELLS([3, 3]), 'layers': INT(1, 8, 6), 'density': FLOAT(0, 1, .6), 'length': FLOAT(.05, 1, 1.), 'width': FLOAT(.001, .2, .01),
         'angle': FLOAT(-360, 360, 0.), 'spread': FLOAT(0, 1, 1.), 'seed': SEED},
        ('wrap', 'hash', 'step'), '''float tone = 0.0;
for (int k = 0; k < p_layers; k++) {
    int s = p_seed + 211 * k;
    float gx = u * float(p_cells_x) + (k > 0 ? tx_hash(k, 11, p_seed) : 0.0);
    float gy = v * float(p_cells_y) + (k > 0 ? tx_hash(k, 12, p_seed) : 0.0);
    int cx = int(floor(gx));
    int cy = int(floor(gy));
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            int qx = tx_wrap(cx + i, p_cells_x);
            int qy = tx_wrap(cy + j, p_cells_y);
            if (tx_hash(qx, qy, s) < p_density) {
                float ox = gx - float(cx + i) - tx_hash(qx, qy, s + 1);
                float oy = gy - float(cy + j) - tx_hash(qx, qy, s + 2);
                float turn = radians(p_angle) + 3.1415927 * p_spread * (tx_hash(qx, qy, s + 3) - 0.5);
                float along = ox * cos(turn) + oy * sin(turn);
                float reach = p_length * (0.2 + 0.8 * tx_hash(qx, qy, s + 4));
                float across = oy * cos(turn) - ox * sin(turn) + 0.15 * (tx_hash(qx, qy, s + 5) - 0.5) * along * along;
                float thick = p_width * (0.4 + 0.6 * tx_hash(qx, qy, s + 6)) * (1.0 - tx_step(0.3 * reach, reach, abs(along)));
                if (thick > 0.0 && abs(along) < reach) {
                    float line = 1.0 - tx_step(0.35 * thick, thick, abs(across));
                    tone = max(tone, line * (0.35 + 0.65 * tx_hash(qx, qy, s + 7)));
                }
            }
        }
    }
}''',
        'Tileable fine scratches, white on black. Each layer puts at most one scratch in each cell; length and width are parts of a '
        'cell. angle (degrees) is their direction and spread how far they stray from it (1 = any direction).'),
    'cop_scatter': _gen(
        {'shape': ENUM(('disc', 'dome', 'square', 'hexagon', 'drop'), 'dome'), 'cells': CELLS([8, 8]), 'layers': INT(1, 6, 1), 'density': FLOAT(0, 1, 1.),
         'size': FLOAT(.02, 1, .4), 'size_variation': FLOAT(0, 1, .3), 'offset': FLOAT(0, 1, 1.), 'rotate': FLOAT(-360, 360, 0.),
         'rotate_variation': FLOAT(0, 1, 1.), 'stretch': FLOAT(.1, 1, 1.), 'softness': FLOAT(.001, 1, .1), 'value_variation': FLOAT(0, 1, .3), 'seed': SEED},
        ('wrap', 'hash', 'step'), '''float tone = 0.0;
for (int k = 0; k < p_layers; k++) {
    int s = p_seed + 211 * k;
    float gx = u * float(p_cells_x) + (k > 0 ? tx_hash(k, 11, p_seed) : 0.0);
    float gy = v * float(p_cells_y) + (k > 0 ? tx_hash(k, 12, p_seed) : 0.0);
    int cx = int(floor(gx));
    int cy = int(floor(gy));
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            int qx = tx_wrap(cx + i, p_cells_x);
            int qy = tx_wrap(cy + j, p_cells_y);
            if (tx_hash(qx, qy, s) < p_density) {
                float ox = gx - float(cx + i) - 0.5 - p_offset * (tx_hash(qx, qy, s + 1) - 0.5);
                float oy = gy - float(cy + j) - 0.5 - p_offset * (tx_hash(qx, qy, s + 2) - 0.5);
                float turn = radians(p_rotate) + 6.2831853 * p_rotate_variation * (tx_hash(qx, qy, s + 3) - 0.5);
                float size = p_size * (1.0 - p_size_variation * tx_hash(qx, qy, s + 4));
                float px = (ox * cos(turn) + oy * sin(turn)) / size;
                float py = (oy * cos(turn) - ox * sin(turn)) / (size * p_stretch);
                float d = sqrt(px * px + py * py);
                if (p_shape == 2) d = 1.4142136 * max(abs(px), abs(py));
                if (p_shape == 3) d = max(abs(px) * 0.8660254 + abs(py) * 0.5, abs(py)) * 1.1547005;
                if (p_shape == 4) d = sqrt(px * px + py * py / max((0.6 - 0.4 * px) * (0.6 - 0.4 * px), 0.01));
                float cover = 1.0 - tx_step(1.0 - p_softness, 1.0, d);
                if (p_shape == 1) cover *= sqrt(max(1.0 - d * d, 0.0));
                tone = max(tone, cover * (1.0 - p_value_variation * tx_hash(qx, qy, s + 5)));
            }
        }
    }
}''',
        'Tileable scattered shapes, white on black (rivets, pebbles, pores, spots, leaves): one per cell and layer. size is the radius '
        'in cells; offset 0 puts them on a regular grid, 1 anywhere in their cell; size, rotate and value variation make them irregular; stretch below 1 makes them narrow.'),
    'cop_scales': _gen(
        {'output': ENUM(('height', 'mask', 'random', 'along'), 'height'), 'shape': ENUM(('round', 'pointed', 'square'), 'round'), 'cells': CELLS([10, 14]),
         'shift': FLOAT(0, 1, .5), 'overlap': FLOAT(0, 1.5, .6), 'tip': FLOAT(.05, 1.5, .7), 'width': FLOAT(.3, 1.4, 1.), 'tilt': FLOAT(0, 1, .6),
         'bevel': FLOAT(.01, 1, .15), 'dome': FLOAT(0, 1, .3), 'keel': FLOAT(0, 1, 0.), 'barbs': FLOAT(0, 1, 0.), 'jitter': FLOAT(0, 1, .1),
         'variation': FLOAT(0, 1, .2), 'seed': SEED},
        ('wrap', 'hash', 'step'), '''float gx = u * float(p_cells_x);
float gy = v * float(p_cells_y);
int cy = int(floor(gy));
float full = 1.0 + p_overlap;
float straight = max(full - p_tip, 0.0);
float tone = 0.0;
int found = 0;
for (int j = 3; j >= 0; j--) {
    int row = cy + j;
    float sx = gx + (tx_wrap(row, 2) == 1 ? p_shift : 0.0);
    int cx = int(floor(sx));
    float most = 0.0;
    float got = 0.0;
    for (int i = -1; i <= 1; i++) {
        int qx = tx_wrap(cx + i, p_cells_x);
        int qy = tx_wrap(row, p_cells_y);
        float x = sx - float(cx + i) - 0.5 - 0.4 * p_jitter * (tx_hash(qx, qy, p_seed) - 0.5);
        float t = float(row + 1) - gy - 0.6 * p_jitter * tx_hash(qx, qy, p_seed + 1);
        float side = abs(x) * 2.0 / p_width;
        float past = max(t - straight, 0.0) / min(p_tip, full);
        float edge = sqrt(side * side + past * past);
        if (p_shape == 1) edge = side + past;
        if (p_shape == 2) edge = max(side, past);
        float inside = 1.0 - edge;
        if (t >= 0.0 && inside > most) {
            float along = clamp(t / full, 0.0, 1.0);
            float shade = tx_hash(qx, qy, p_seed + 191);
            most = inside;
            got = tx_step(0.0, p_bevel, inside);
            if (p_output == 0) {
                got = (0.3 + 0.7 * got) * lerp(1.0 - 0.8 * p_tilt, 1.0, along) * (1.0 - 0.5 * p_dome * side * side) * (1.0 - p_variation * shade);
                got *= 1.0 - 0.35 * p_keel * (1.0 - tx_step(0.3, 0.0, side));
                if (p_barbs > 0.0) {
                    float ray = 0.5 + 0.5 * sin(6.2831853 * (9.0 * t - 5.0 * side) + 4.0 * shade);
                    got *= 1.0 - 0.45 * p_barbs * ray * tx_step(0.05, 0.12, side);
                    got = max(got, 0.95 * (1.0 - tx_step(0.02, 0.08, side)) * p_barbs * (1.0 - p_variation * shade) * (0.4 + 0.6 * along));
                }
            }
            if (p_output == 2) got = shade;
            if (p_output == 3) got = along;
        }
    }
    if (!found && most > 0.0) {
        found = 1;
        tone = got;
    }
}
tone = clamp(tone, 0.0, 1.0);''',
        'Tileable rows of overlapping scales, 0-1, tips towards the bottom of the image, each row lying on the one below: fish and snake scales, '
        'feathers (barbs), roof tiles and shingles (square), petals. cells [across, up]; shift as in cop_bricks (needs an even number of rows). overlap is how far '
        'a scale reaches over the next row, tip the length of its shaped end (both in rows), width in cells. tilt lifts the tips, dome rounds it across, keel '
        'raises its middle line. height; mask: 0 on the rims; random: one grey per scale; along: 0 at the root to 1 at the tip.'),
    'cop_strands': _gen(
        {'output': ENUM(('height', 'random'), 'height'), 'cells': CELLS([48, 6]), 'layers': INT(1, 8, 5), 'length': FLOAT(.2, 1.5, 1.), 'width': FLOAT(.1, 2, .8),
         'spread': FLOAT(0, 3, 1.), 'clump': INT(1, 8, 1), 'clump_amount': FLOAT(0, 1, .7), 'curl': FLOAT(0, 2, 0.), 'flow': FLOAT(0, 1, .3),
         'variation': FLOAT(0, 1, .4), 'seed': SEED},
        ('wrap', 'hash', 'fbm'), '''if (p_flow > 0.0) {
    float du = tx_fbm(u, v, 3, 3, 2, 0.5, p_seed + 501, 0);
    float dv = tx_fbm(u, v, 3, 3, 2, 0.5, p_seed + 907, 0);
    u += 0.2 * p_flow * du;
    v += 0.1 * p_flow * dv;
}
float tone = 0.0;
float top = 0.0;
int reach = 1 + int(ceil(0.5 * p_spread + p_curl * 0.5 + 0.5 * p_width + (p_clump > 1 ? 0.5 * float(p_clump) * p_clump_amount : 0.0)));
for (int k = 0; k < p_layers; k++) {
    int s = p_seed + 211 * k;
    float gx = u * float(p_cells_x);
    float gy = v * float(p_cells_y) + (k > 0 ? tx_hash(k, 12, p_seed) : 0.0);
    int cx = int(floor(gx));
    int cy = int(floor(gy));
    for (int j = 0; j <= 2; j++) {
        for (int i = -reach; i <= reach; i++) {
            int qx = tx_wrap(cx + i, p_cells_x);
            int qy = tx_wrap(cy + j, p_cells_y);
            float size = p_length * (0.6 + 0.4 * tx_hash(qx, qy, s + 4));
            float t = (float(cy + j) + tx_hash(qx, qy, s + 2) - gy) / size;
            if (t > 0.0 && t < 1.0) {
                float root = float(cx + i) + tx_hash(qx, qy, s + 1);
                float mid = root + p_spread * (tx_hash(qx, qy, s + 3) - 0.5) * t * t;
                if (p_clump > 1) {
                    int bunch = int(floor(float(cx + i) / float(p_clump)));
                    int gq = tx_wrap(bunch, p_cells_x / p_clump);
                    float goal = (float(bunch) + 0.3 + 0.4 * tx_hash(gq, qy, s + 8)) * float(p_clump);
                    mid = lerp(mid, goal, p_clump_amount * t * sqrt(t));
                }
                if (p_curl > 0.0) mid += 0.5 * p_curl * sin(6.2831853 * (1.5 * t + tx_hash(qx, qy, s + 5))) * t;
                float thick = 0.5 * p_width * sqrt(1.0 - t) * min(8.0 * t, 1.0);
                float d = abs(gx - mid) / max(thick, 0.0001);
                if (d < 1.0) {
                    float shade = tx_hash(qx, qy, s + 6);
                    float rise = (0.25 + 0.75 * sqrt(t)) * (0.4 + 0.6 * sqrt(1.0 - d * d)) * (1.0 - 0.5 * p_variation * shade);
                    if (rise > top) {
                        top = rise;
                        tone = p_output == 0 ? rise : 0.05 + 0.95 * shade;
                    }
                }
            }
        }
    }
}
tone = clamp(tone, 0.0, 1.0);''',
        'Tileable overlapping hairs lying towards the bottom of the image, dark at the root and bright at the tip, 0-1: fur, mane, wool (curl), grass from the side, '
        'thatch, plant fibres. cells [hairs across, rows]; length in rows, width and spread in hairs. clump pulls that many neighbours together at the tips '
        '(shaggy or wet fur; cells[0] must be a multiple of it). flow bends the lie of the hair. random: one grey per hair.'),
    'cop_leaves': _gen(
        {'output': ENUM(('height', 'mask', 'veins', 'random', 'along'), 'height'), 'cells': CELLS([4, 4]), 'layers': INT(1, 6, 1), 'density': FLOAT(0, 1, 1.),
         'size': FLOAT(.05, 1, .45), 'size_variation': FLOAT(0, 1, .2), 'offset': FLOAT(0, 1, 1.), 'rotate': FLOAT(-360, 360, 90.), 'rotate_variation': FLOAT(0, 1, 1.),
         'width': FLOAT(.02, 1.5, .5), 'widest': FLOAT(.05, .95, .4), 'fullness': FLOAT(.3, 4, 1.4), 'lobes': INT(0, 12, 0), 'lobe_depth': FLOAT(0, 1, .4),
         'teeth': FLOAT(0, 1, 0.), 'vein_count': INT(0, 24, 7), 'vein_slant': FLOAT(-1, 2, .6), 'vein_width': FLOAT(.01, .5, .1), 'stem': FLOAT(0, .5, .15),
         'stand': TOGGLE(0), 'variation': FLOAT(0, 1, .2), 'seed': SEED},
        ('wrap', 'hash', 'step'), '''float tone = 0.0;
float top = -1.0;
float rise = max(p_fullness * p_widest, 0.05);
float fall = max(p_fullness * (1.0 - p_widest), 0.05);
float peak = pow(rise / (rise + fall), rise) * pow(fall / (rise + fall), fall);
for (int k = 0; k < p_layers; k++) {
    int s = p_seed + 211 * k;
    float gx = u * float(p_cells_x) + (k > 0 ? tx_hash(k, 11, p_seed) : 0.0);
    float gy = v * float(p_cells_y) + (k > 0 && !p_stand ? tx_hash(k, 12, p_seed) : 0.0);
    int cx = int(floor(gx));
    int cy = int(floor(gy));
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            int qx = tx_wrap(cx + i, p_cells_x);
            int qy = tx_wrap(cy + j, p_cells_y);
            float order = float(k) + tx_hash(qx, qy, s + 9);
            if (order > top && tx_hash(qx, qy, s) < p_density) {
                float ox = gx - float(cx + i) - 0.5 - p_offset * (tx_hash(qx, qy, s + 1) - 0.5);
                float oy = gy - float(cy + j) - 0.5 - p_offset * (tx_hash(qx, qy, s + 2) - 0.5);
                float turn = radians(p_rotate) + 6.2831853 * p_rotate_variation * (tx_hash(qx, qy, s + 3) - 0.5);
                float size = p_size * (1.0 - p_size_variation * tx_hash(qx, qy, s + 4));
                if (p_stand) oy = gy - float(cy + j) - size * (1.0 + 2.0 * p_stem);
                float along = 0.5 + 0.5 * (ox * cos(turn) + oy * sin(turn)) / size;
                float across = 0.5 * (oy * cos(turn) - ox * sin(turn)) / size;
                across += 0.12 * (tx_hash(qx, qy, s + 7) - 0.5) * sin(3.1415927 * along);
                float side = abs(across);
                float shade = tx_hash(qx, qy, s + 5);
                float extent = 0.0;
                if (along > 0.0 && along < 1.0) {
                    extent = 0.5 * p_width * pow(along, rise) * pow(1.0 - along, fall) / peak;
                    if (p_lobes > 0) extent *= 1.0 - p_lobe_depth * (0.5 + 0.5 * cos(6.2831853 * (float(p_lobes) * (along - 0.35 * side) + 0.5)));
                    if (p_teeth > 0.0) {
                        float saw = 24.0 * along;
                        extent *= 1.0 - 0.18 * p_teeth * (saw - floor(saw));
                    }
                }
                float rib = 0.5 * p_vein_width * 0.12 * (1.3 - along);
                int blade = side < extent;
                int stalk = along <= 0.03 && along > -p_stem && side < 0.012;
                if (blade || stalk) {
                    float inner = blade ? 1.0 - side / extent : 0.5;
                    float vein = max(1.0 - tx_step(0.4 * rib, 1.6 * rib + 0.002, side), stalk ? 1.0 : 0.0);
                    if (p_vein_count > 0 && blade) {
                        float q = (along - p_vein_slant * side) * float(p_vein_count) + (across > 0.0 ? 0.5 : 0.0);
                        float line = abs(q - floor(q) - 0.5) * 2.0;
                        vein = max(vein, 0.75 * (1.0 - tx_step(0.2 * p_vein_width, p_vein_width + 0.05, line)) * tx_step(0.0, 0.25, inner));
                    }
                    float lift = p_layers > 1 ? 0.45 + 0.55 * order / float(p_layers) : 1.0;
                    top = order;
                    tone = 1.0;
                    if (p_output == 0) tone = lift * (1.0 - 0.35 * vein) * (0.7 + 0.3 * tx_step(0.0, 0.3, inner)) * (1.0 - p_variation * shade);
                    if (p_output == 2) tone = vein;
                    if (p_output == 3) tone = 0.05 + 0.95 * shade;
                    if (p_output == 4) tone = clamp(along, 0.0, 1.0);
                }
            }
        }
    }
}
tone = clamp(tone, 0.0, 1.0);''',
        'Tileable leaves with veins on black, one per cell and layer, the later layers on top: leaf litter, ivy, clover, petals, needles, grass blades, and with cells [1, 1], offset 0 and '
        'rotate_variation 0 a single leaf pointing up (rotate 90). size is half the length in cells. The outline: width (part of the length), widest (0 at the stem, 1 at the '
        'tip), fullness (above 1.4 slimmer ends, below blunter), lobes with lobe_depth (oak, fern), teeth (serrated). vein_count per side, vein_slant towards the tip. '
        'stand 1 puts every stem on the bottom line of its cell (tufts of grass, a hedge row; with cells [n, 1] and size below 0.5 a card). height; mask: the outline; veins; random: one grey per leaf; along: 0 at the stem to 1 at the tip. The same seed gives the same leaves in every output.'),

    'cop_gradient_map': _filter(1, {'source': ENUM(CHANNELS, 'lum'), 'stops': STOPS}, None,
        'Colours a grey image: stops is 2-%d entries [position, r, g, b] (linear colours, positions 0-1 rising).' % MAX_STOPS, color=True),
    'cop_scan': _filter(1, {'source': ENUM(CHANNELS, 'lum'), 'amount': FLOAT(0, 1, .5), 'softness': FLOAT(.001, 1, .1), 'invert': TOGGLE(0)},
        '''float value = tx_px0(c_source, x, y, w, h);
if (p_invert) value = 1.0 - value;
float low = lerp(1.0, -p_softness, p_amount);
float tone = tx_step(low, low + p_softness, value);''',
        'Turns a grey image into a mask (histogram scan): amount 0 nothing, 1 everything; the brightest parts come first (invert 1: the '
        'darkest). softness is the width of the edge.', True, uses=('step',)),
    'cop_warp': _filter(2, {'mode': ENUM(('direction', 'slope'), 'slope'), 'source': ENUM(CHANNELS, 'lum'), 'amount': FLOAT(-.5, .5, .02),
                            'angle': FLOAT(-360, 360, 0.), 'samples': INT(1, 32, 1), 'combine': ENUM(('average', 'min', 'max'), 'average')},
        '''float dirx = cos(radians(p_angle));
float diry = sin(radians(p_angle));
float push = tx_px1(c_source, x, y, w, h) - 0.5;
if (p_mode == 1) {
    int far = max(w / 256, 1);
    dirx = tx_px1(c_source, x + far, y, w, h) - tx_px1(c_source, x - far, y, w, h);
    diry = tx_px1(c_source, x, y + far, w, h) - tx_px1(c_source, x, y - far, w, h);
    float dist = sqrt(dirx * dirx + diry * diry);
    push = clamp(dist * float(w) / float(far) / 16.0, 0.0, 1.0);
    dirx /= max(dist, 0.000001);
    diry /= max(dist, 0.000001);
}
float reach = p_amount * push * float(w);
float got[];
resize(got, 4);
for (int i = 0; i < p_samples; i++) {
    float t = reach * float(i + 1) / float(p_samples);
    for (int c = 0; c < 4; c++) {
        float value = tx_at0(c == 3 ? 4 : c, float(x) + dirx * t, float(y) + diry * t, w, h);
        if (i == 0) got[c] = value;
        else if (p_combine == 0) got[c] += value;
        else if (p_combine == 1) got[c] = min(got[c], value);
        else got[c] = max(got[c], value);
    }
}
float share = p_combine == 0 ? 1.0 / float(p_samples) : 1.0;
R = got[0] * share;
G = got[1] * share;
B = got[2] * share;
A = got[3] * share;''',
        'Bends input 0 by the grey image on input 1. direction pushes along angle by amount x (grey - 0.5); slope pushes along the '
        'slope of the grey image. With samples above 1 it blurs along that way (slope blur; min and max chip the edges off). amount is '
        'a part of the image width. Reads across the border, so tileable images stay tileable.', color=True),
    'cop_mask_mix': _filter(3, {'mode': ENUM(('normal', 'multiply', 'screen', 'overlay', 'soft_light', 'add', 'subtract', 'max', 'min'), 'normal'),
                                'opacity': FLOAT(0, 1, 1.), 'mask_source': ENUM(CHANNELS, 'lum')}, None,
        'Lays input 0 over input 1 where the mask on input 2 is white (no input 2: everywhere), with a Photoshop-like blend mode and opacity.',
        min_inputs=2, color=True),
    'cop_height_mix': _filter(3, {'output': ENUM(('mask', 'height'), 'mask'), 'offset': FLOAT(-1, 1, 0.), 'softness': FLOAT(.001, 1, .05),
                                  'source': ENUM(CHANNELS, 'lum')}, None,
        'Blends two materials by height: input 0 is the height of the upper one, input 1 of the lower one, and the higher shows. offset '
        'lifts the upper one, an optional input 2 mask lifts it locally (white + 0.5, black - 0.5). mask (for cop_mask_mix) or the joined '
        'height.', True, min_inputs=2, uses=('step',)),
    'cop_normal_mix': _filter(2, {'strength': FLOAT(0, 4, 1.)},
        '''float ax = 2.0 * tx_px1(0, x, y, w, h) - 1.0;
float ay = 2.0 * tx_px1(1, x, y, w, h) - 1.0;
float az = 2.0 * tx_px1(2, x, y, w, h);
float bx = p_strength * (1.0 - 2.0 * tx_px0(0, x, y, w, h));
float by = p_strength * (1.0 - 2.0 * tx_px0(1, x, y, w, h));
float bz = 2.0 * tx_px0(2, x, y, w, h) - 1.0;
float k = (ax * bx + ay * by + az * bz) / max(az, 0.0001);
vector n = set(ax * k - bx, ay * k - by, az * k - bz);
n = normalize(n);
R = 0.5 + 0.5 * n.x;
G = 0.5 + 0.5 * n.y;
B = 0.5 + 0.5 * n.z;
A = 1.0;''',
        'Puts the detail normal map on input 0 onto the base normal map on input 1 (reoriented normal mapping), both of the same green '
        'direction. strength scales the detail. Do not mix normal maps with cop_mask_mix.', True, color=True),
    'cop_height_ao': _filter(1, {'source': ENUM(CHANNELS, 'lum'), 'height_scale': FLOAT(0, 10, .05), 'radius': FLOAT(.001, .25, .03),
                                 'strength': FLOAT(0, 4, 1.), 'samples': INT(2, 16, 6)},
        '''float here = tx_px0(c_source, x, y, w, h);
float shut = 0.0;
for (int k = 0; k < 8; k++) {
    float a = 0.7853982 * (float(k) + 0.25);
    float steep = 0.0;
    for (int i = 1; i <= p_samples; i++) {
        float d = p_radius * float(i) / float(p_samples);
        float up = tx_at0(c_source, float(x) + d * cos(a) * float(w), float(y) + d * sin(a) * float(h), w, h) - here;
        steep = max(steep, up * p_height_scale / d);
    }
    shut += steep / sqrt(1.0 + steep * steep);
}
float tone = clamp(1.0 - p_strength * shut / 8.0, 0.0, 1.0);''',
        'Ambient occlusion of a height image: white open, black closed in. height_scale as in cop_height_to_normal; radius is a part '
        'of the image width.', True),
    'cop_height_curvature': _filter(1, {'source': ENUM(CHANNELS, 'lum'), 'radius': FLOAT(.001, .1, .006), 'gain': FLOAT(0, 50, 4.)},
        '''float here = tx_px0(c_source, x, y, w, h);
float around = 0.0;
for (int k = 0; k < 8; k++) {
    float a = 0.7853982 * float(k);
    around += tx_at0(c_source, float(x) + p_radius * cos(a) * float(w), float(y) + p_radius * sin(a) * float(h), w, h);
    around += tx_at0(c_source, float(x) + 0.5 * p_radius * cos(a) * float(w), float(y) + 0.5 * p_radius * sin(a) * float(h), w, h);
}
float tone = clamp(0.5 + 0.5 * p_gain * (here - around / 16.0), 0.0, 1.0);''',
        'Curvature of a height image, in the form of bake curvature: 0.5 flat, white raised edges, black hollows.', True),
    'cop_wear_mask': _filter(3, {'where': ENUM(('edges', 'hollows', 'high', 'low'), 'edges'), 'amount': FLOAT(0, 1, .5), 'softness': FLOAT(.001, 1, .2),
                                 'breakup': FLOAT(0, 1, .6), 'gain': FLOAT(0, 20, 1.5), 'source': ENUM(CHANNELS, 'lum')}, None,
        'Smart mask, white where the wear or dirt goes. Input 0 is a curvature image (bake/curvature or cop_height_curvature) for edges '
        'and hollows, or a height for high and low places. Optional input 1 is a noise that breaks the mask up by breakup, optional input 2 '
        'an ao image that adds closed-in places to hollows. gain strengthens a weak curvature, or stretches a height around 0.5. amount 0 nothing, 1 the most.',
        True, min_inputs=1, uses=('step',)),
    'cop_make_tile': _filter(1, {'border': FLOAT(.01, .5, .15)},
        '''float nearx = min(float(x) + 0.5, float(w) - float(x) - 0.5) / float(w);
float neary = min(float(y) + 0.5, float(h) - float(y) - 0.5) / float(h);
float sx = 1.0 - tx_step(0.0, p_border, nearx);
float sy = 1.0 - tx_step(0.0, p_border, neary);
float got[];
resize(got, 4);
for (int c = 0; c < 4; c++) {
    int k = c == 3 ? 4 : c;
    float low = lerp(tx_px0(k, x, y, w, h), tx_px0(k, x + w / 2, y, w, h), sx);
    float high = lerp(tx_px0(k, x, y + h / 2, w, h), tx_px0(k, x + w / 2, y + h / 2, w, h), sx);
    got[c] = lerp(low, high, sy);
}
R = got[0];
G = got[1];
B = got[2];
A = got[3];''',
        'Makes any image tile (a photo, plain cop_noise) by fading its other half in along the border; border is the width of the fade.',
        uses=('step',), color=True),
    # Built by the surface block only: colour + height, and roughness + metallic, of one layer over the layers below.
    'cop_layer_color': _filter(3, {'color': ('v3', 0, 1, [.5, .5, .5]), 'color2': ('v3', 0, 1, [.5, .5, .5]), 'relief': FLOAT(-1, 1, .1),
                                   'thickness': FLOAT(-1, 1, 0.), 'level': TOGGLE(0),
                                   'opacity': FLOAT(0, 1, 1.)}, None, 'internal', min_inputs=1, color=True),
    'cop_layer_data': _filter(3, {'roughness': FLOAT(0, 1, .5), 'roughness2': FLOAT(0, 1, .5), 'metallic': FLOAT(0, 1, 0.),
                                  'opacity': FLOAT(0, 1, 1.)}, None, 'internal',
                              True, min_inputs=1, color=True),
}
INTERNAL = ('cop_layer_color', 'cop_layer_data')
OPTIONAL = {'cop_mask_mix': ((0, 1), (0, 1, 2)), 'cop_height_mix': ((0, 1), (0, 1, 2)), 'cop_wear_mask': ((0,), (0, 1), (0, 2), (0, 1, 2)),
            'cop_layer_color': ((0,), (0, 1, 2)), 'cop_layer_data': ((0,), (0, 1, 2))}


def check_node(node, connected):
    """Rules between params and inputs that the plain ranges cannot say."""
    kind, p = node['type'], node['params']
    if kind in OPTIONAL and tuple(sorted(connected)) not in OPTIONAL[kind]:
        raise ValueError('%s %s: connect inputs %s' % (kind, node['id'], ' or '.join(str(list(o)) for o in OPTIONAL[kind])))
    if kind == 'cop_bricks' and p['shift'] not in (0., 1.) and p['cells'][1] % 2:
        raise ValueError('cop_bricks %s: shift needs an even number of rows (cells[1]) to tile' % node['id'])
    if kind == 'cop_scales' and p['shift'] not in (0., 1.) and p['cells'][1] % 2:
        raise ValueError('cop_scales %s: shift needs an even number of rows (cells[1]) to tile' % node['id'])
    if kind == 'cop_strands' and p['cells'][0] % p['clump']:
        raise ValueError('cop_strands %s: cells[0] must be a multiple of clump to tile' % node['id'])
    if kind == 'cop_weave' and any(c % (2 if p['pattern'] == 'plain' else 4) for c in p['cells']):
        raise ValueError('cop_weave %s: cells must be multiples of 2 for plain, of 4 for twill and basket' % node['id'])


def check_stops(value):
    from schema import number
    if type(value) is not list or not 2 <= len(value) <= MAX_STOPS or any(type(s) is not list or len(s) != 4 for s in value):
        raise ValueError('stops needs 2-%d entries [position, r, g, b]' % MAX_STOPS)
    out = [[number(c, 'float', 0, 1) for c in stop] for stop in value]
    if any(a[0] >= b[0] for a, b in zip(out, out[1:])):
        raise ValueError('stops positions must rise')
    return out


# ---- bodies that depend on the inputs or the stops -------------------------------------------------------------------

def _gradient(p, connected):
    lines = ['float value = clamp(tx_px0(c_source, x, y, w, h), 0.0, 1.0);', 'R = %r;\nG = %r;\nB = %r;' % tuple(p['stops'][0][1:])]
    for a, b in zip(p['stops'], p['stops'][1:]):
        lines += ['if (value > %r) {' % a[0], '    float t = min((value - %r) / %r, 1.0);' % (a[0], b[0] - a[0])]
        lines += ['    %s = lerp(%r, %r, t);' % (n, a[i + 1], b[i + 1]) for i, n in enumerate('RGB')] + ['}']
    return '\n'.join(lines + ['A = 1.0;'])


def _mask_mix(p, connected):
    formula = {'normal': 'a', 'multiply': 'a * b', 'screen': '1.0 - (1.0 - a) * (1.0 - b)', 'add': 'a + b', 'subtract': 'b - a',
               'max': 'max(a, b)', 'min': 'min(a, b)', 'overlay': 'b < 0.5 ? 2.0 * a * b : 1.0 - 2.0 * (1.0 - a) * (1.0 - b)',
               'soft_light': 'b * b * (1.0 - 2.0 * a) + 2.0 * a * b'}[p['mode']]
    mask = 'clamp(tx_px2(c_mask_source, x, y, w, h), 0.0, 1.0)' if 2 in connected else '1.0'
    lines = ['float share = p_opacity * %s;' % mask, 'float got[];', 'resize(got, 3);', 'for (int c = 0; c < 3; c++) {',
             '    float a = tx_px0(c, x, y, w, h);', '    float b = tx_px1(c, x, y, w, h);', '    float mixed = %s;' % formula,
             '    got[c] = lerp(b, mixed, share);', '}', 'R = got[0];', 'G = got[1];', 'B = got[2];',
             'A = lerp(tx_px1(4, x, y, w, h), 1.0, share);']
    return '\n'.join(lines)


def _height_mix(p, connected):
    lift = ' + tx_px2(3, x, y, w, h) - 0.5' if 2 in connected else ''
    return '''float top = tx_px0(c_source, x, y, w, h) + p_offset%s;
float under = tx_px1(c_source, x, y, w, h);
float share = tx_step(-0.5 * p_softness, 0.5 * p_softness, top - under);
float tone = p_output == 0 ? share : lerp(under, top, share);
''' % lift + GREY


def _wear(p, connected):
    lines = ['float value = tx_px0(c_source, x, y, w, h);']
    if p['where'] in ('edges', 'hollows'):
        lines.append('value = clamp(p_gain * 2.0 * %s, 0.0, 1.0);' % ('(value - 0.5)' if p['where'] == 'edges' else '(0.5 - value)'))
    else:
        lines.append('value = clamp(0.5 %s p_gain * (value - 0.5), 0.0, 1.0);' % ('+' if p['where'] == 'high' else '-'))
    if 2 in connected and p['where'] == 'hollows':
        lines.append('value = max(value, clamp(max(1.0, 0.4 * p_gain) * (1.0 - tx_px2(3, x, y, w, h)), 0.0, 1.0));')
    ends = '1.0 - p_amount, 1.0 - p_amount + p_softness' if p['where'] in ('edges', 'hollows') else \
        'lerp(1.0, -p_softness, p_amount), lerp(1.0, -p_softness, p_amount) + p_softness'
    if 1 in connected:
        noise = 'tx_px1(3, x, y, w, h)'
        lines.append('value *= lerp(1.0, clamp(2.0 * %s, 0.0, 2.0), p_breakup);' % noise if p['where'] in ('edges', 'hollows')
                     else 'value = clamp(value + p_breakup * (%s - 0.5), 0.0, 1.0);' % noise)
    return '\n'.join(lines + ['float tone = tx_step(%s, value);' % ends, GREY])


def _layer_color(p, connected):
    lines = ['float f = tx_px0(3, x, y, w, h);', 'float got[];', 'resize(got, 4);']
    lines += ['got[%d] = lerp(p_color_%s, p_color2_%s, f);' % (i, c, c) for i, c in enumerate('xyz')]
    if 1 not in connected:
        lines.append('got[3] = 0.5 + p_thickness + p_relief * (f - 0.5);')
    else:
        lines += ['float under = tx_px1(4, x, y, w, h);', 'float share = p_opacity * clamp(tx_px2(3, x, y, w, h), 0.0, 1.0);',
                  'got[3] = (p_level ? 0.5 : under) + p_thickness + p_relief * (f - 0.5);',
                  'for (int c = 0; c < 4; c++) got[c] = lerp(tx_px1(c == 3 ? 4 : c, x, y, w, h), got[c], share);']
    return '\n'.join(lines + ['R = got[0];', 'G = got[1];', 'B = got[2];', 'A = got[3];'])


def _layer_data(p, connected):
    lines = ['float rough = lerp(p_roughness, p_roughness2, tx_px0(3, x, y, w, h));', 'float metal = p_metallic;']
    if 1 in connected:
        lines += ['float share = p_opacity * clamp(tx_px2(3, x, y, w, h), 0.0, 1.0);', 'rough = lerp(tx_px1(0, x, y, w, h), rough, share);',
                  'metal = lerp(tx_px1(1, x, y, w, h), metal, share);']
    return '\n'.join(lines + ['R = rough;', 'G = metal;', 'B = 0.0;', 'A = 1.0;'])


BODIES = {'cop_gradient_map': _gradient, 'cop_mask_mix': _mask_mix, 'cop_height_mix': _height_mix, 'cop_wear_mask': _wear,
          'cop_layer_color': _layer_color, 'cop_layer_data': _layer_data}


def _literals(kind, params):
    lines = []
    for key in sorted(ENTRIES[kind]['params']):
        typ, lo, hi, default = ENTRIES[kind]['params'][key]
        value = params[key]
        if typ == 'enum' and set(lo) == set(CHANNELS):
            lines.append('int c_%s = %d;' % (key, COMPONENT[value]))
        elif typ == 'enum':
            lines.append('int p_%s = %d;' % (key, list(lo).index(value)))
        elif typ == 'int':
            lines.append('int p_%s = %d;' % (key, value))
        elif typ == 'float':
            lines.append('float p_%s = %r;' % (key, float(value)))
        elif typ == 'i2':
            lines += ['int p_%s_%s = %d;' % (key, axis, v) for axis, v in zip('xy', value)]
        elif typ == 'v3':
            lines += ['float p_%s_%s = %r;' % (key, axis, float(v)) for axis, v in zip('xyz', value)]
    return '\n'.join(lines) + '\n'


def snippet(node, connected=()):
    entry = ENTRIES[node['type']]
    used = set(entry['uses'])
    for name in tuple(used):
        used.update(NEEDS[name])
    library = [LIBRARY[name] for name in ORDER if name in used] + [_pixel(slot) for slot in sorted(connected)]
    body = SIZE + BODIES[node['type']](node['params'], set(connected)) if node['type'] in BODIES else entry['body']
    return '\n'.join(library + [_literals(node['type'], node['params']) + body])
