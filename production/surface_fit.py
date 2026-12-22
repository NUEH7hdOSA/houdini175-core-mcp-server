"""sop_graph_job node surface_fit: lay an accessory along a surface, section by section, and report the gap.

Input 0 the accessory (a ring, band, strip, chain...), input 1 the surface (a body), input 2 the guide: one polyline or
closed polygon that runs along the accessory, through the middle of its cross sections. The accessory and its guide are
modelled in the attachment frame (origin, orient) or in world space. Each guide point is brought onto the surface: along
the ray from the frame's axis through it (method around: rings, belts, collars) or to the closest surface point (method
nearest: strips that lie on a surface; the frame's Y is the accessory's up). Every accessory point belongs to one
position along the guide and keeps its place inside that cross section, which moves and turns as a rigid whole, so
sections keep their shape and only the length between them changes.

The node is a subnet of fixed, server-written VEX (a request only gives validated numbers and menu tokens). The worker
then checks the cooked result in plain Python: the hits lie on the surface, the positions agree with the same fit
computed here, the sections kept their edge lengths; and measures the distance of the accessory's points and face
centres from the surface around the whole guide. Python 2.7 and 3; hou is only touched through objects passed in.
"""
import json
import math
import re
from string import Template

KIND = 'surface_fit'
PARAMS = {KIND: {
    'space': ('enum', ('attachment', 'world'), None, 'attachment'),
    'origin': ('v3', -50, 50, [0., 0., 0.]),
    'orient': ('v4', -1, 1, [0., 0., 0., 1.]),
    'method': ('enum', ('around', 'nearest'), None, 'around'),
    'axis': ('enum', ('x', 'y', 'z'), None, 'y'),
    'clearance': ('float', 0, 1, .002),
    'max_distance': ('float', .001, 50, 1.),
    'smooth_normals': ('int', 0, 20, 2),
    'contact_distance': ('float', 0, .1, .001),
    'follow_skin': ('int', 0, 1, 0)}}
MAX_GUIDES = 256
MAX_WORK = 1000000  # accessory points x guide points
MAX_CONTACTS = 64
AGREE = 1e-4        # m: VEX result against the Python one, and hits against the surface
SECTION_KEY = 1e-3  # guide steps within which two points belong to the same cross section
SUMMARY_KEYS = ('id', 'type', 'points', 'guides', 'closed', 'gap_min', 'gap_max', 'gap_mean', 'widest', 'sections', 'contacts',
                'contact_count', 'penetrating_samples', 'deepest', 'samples', 'section_edges', 'section_max_change',
                'inward_hits', 'follow_skin', 'bounds_min', 'bounds_max')

FIT = r'''// fixed surface fit: detail wrangle; input 0 the accessory, input 1 the surface, input 2 the guide
function void frames(vector g[]; vector up[]; int closed; vector t[]; vector n[]; int bad) {
    int c = len(g);
    resize(t, c); resize(n, c);
    for (int i = 0; i < c; i++) {
        int a = closed ? (i + c - 1) % c : max(i - 1, 0);
        int b = closed ? (i + 1) % c : min(i + 1, c - 1);
        vector d = normalize(g[b] - g[i]) + normalize(g[i] - g[a]);
        if (length(d) < 1e-4) bad = i;
        t[i] = normalize(d);
        vector e = up[i] - t[i] * dot(up[i], t[i]);
        if (length(e) < 1e-4) bad = i;
        n[i] = normalize(e);
    }
}
vector4 q = $ORIENT;
vector origin = $ORIGIN;
vector axis = qrotate(q, $AXIS);
vector above = qrotate(q, {0, 1, 0});
int placed = $LOCAL, around = $AROUND;
int gp[] = primpoints(2, 0);
int closed = primintrinsic(2, "closed", 0);
int c = len(gp);
vector g[], up[], hit[], nn[], raw[];
int status = 0, where = -1, inward = 0;
int hitprims[];
for (int i = 0; i < c; i++) {
    vector p = point(2, "P", gp[i]);
    if (placed) p = qrotate(q, p) + origin;
    push(g, p);
    vector h = p, nrm = {0, 1, 0}, uvw = 0, dir = above;
    int prim = -1;
    if (around) {
        vector foot = origin + axis * dot(p - origin, axis);
        dir = p - foot;
        if (length(dir) < 1e-6) { status = 1; where = i; dir = above; }
        dir = normalize(dir);
        prim = intersect(1, foot, dir * $MAX_DISTANCE, h, uvw);
    } else {
        float d = xyzdist(1, p, prim, uvw);
        if (prim >= 0) h = primuv(1, "P", prim, uvw);
        if (d > $MAX_DISTANCE) prim = -1;
    }
    if (prim < 0) { status = 2; where = i; }
    else nrm = normalize(prim_normal(1, prim, uvw));
    if (around && dot(nrm, dir) < 0) { nrm = -nrm; inward++; }
    push(up, dir); push(hit, h); push(raw, nrm); push(hitprims, prim);
}
nn = raw;
for (int it = 0; it < $SMOOTH; it++) {
    vector was[] = nn;
    for (int i = 0; i < c; i++) {
        int a = closed ? (i + c - 1) % c : max(i - 1, 0);
        int b = closed ? (i + 1) % c : min(i + 1, c - 1);
        nn[i] = normalize(was[a] + 2 * was[i] + was[b]);
    }
}
vector t0[], n0[], t1[], n1[], g1[];
int bad = -1;
frames(g, up, closed, t0, n0, bad);
if (bad >= 0 && status == 0) { status = 3; where = bad; }
int n = npoints(0);
int segs = closed ? c : c - 1;
int seg[]; float along[]; vector inside[];
resize(seg, n); resize(along, n); resize(inside, n);
float depth = -1e30;
for (int k = 0; k < n; k++) {
    vector p = point(0, "P", k);
    if (placed) p = qrotate(q, p) + origin;
    float best = 1e30, u = 0; int s = -1;
    for (int i = 0; i < segs; i++) {
        int j = (i + 1) % c;
        float d0 = dot(p - g[i], t0[i]), d1 = dot(p - g[j], t0[j]);
        int before = !closed && i == 0 && d0 < 0, after = !closed && i == segs - 1 && d1 > 0;
        if (!before && !after && (d0 < -2e-5 || d1 > 2e-5)) continue;
        float w = before ? 0.0 : after ? 1.0 : d0 - d1 > 1e-12 ? clamp(d0 / (d0 - d1), 0.0, 1.0) : 0.0;
        float d = distance(p, lerp(g[i], g[j], w));
        if (d < best - 1e-7) { best = d; s = i; u = w; }
    }
    if (s < 0) {
        for (int i = 0; i < c; i++) {
            float d = distance(p, g[i]);
            if (d < best) { best = d; s = i; }
        }
        u = 0;
        if (s == segs) { s = segs - 1; u = 1; }
    }
    int j = (s + 1) % c;
    vector o = p - lerp(g[s], g[j], u);
    vector T = normalize(lerp(t0[s], t0[j], u)), N = lerp(n0[s], n0[j], u);
    N = normalize(N - T * dot(N, T));
    vector l = set(dot(o, T), dot(o, N), dot(o, cross(T, N)));
    seg[k] = s; along[k] = u; inside[k] = l;
    depth = max(depth, -l.y);
}
for (int i = 0; i < c; i++) push(g1, hit[i] + nn[i] * ($CLEARANCE + depth));
bad = -1;
frames(g1, nn, closed, t1, n1, bad);
if (bad >= 0 && status == 0) { status = 4; where = bad; }
for (int k = 0; k < n; k++) {
    int s = seg[k], j = (s + 1) % c; float u = along[k]; vector l = inside[k];
    vector T = normalize(lerp(t1[s], t1[j], u)), N = lerp(n1[s], n1[j], u);
    N = normalize(N - T * dot(N, T));
    vector p = lerp(g1[s], g1[j], u) + T * l.x + N * l.y + cross(T, N) * l.z;
    setpointattrib(0, "P", k, p);
    vector anchor = hit[int(floor(s + u + 0.501)) % c];
    setpointattrib(0, "sf_anchor", k, anchor);
}
float hits[], normals[];
for (int i = 0; i < c; i++) {
    vector h = hit[i], m = raw[i];
    push(hits, h.x); push(hits, h.y); push(hits, h.z); push(normals, m.x); push(normals, m.y); push(normals, m.z);
}
setdetailattrib(0, "sf_status", status); setdetailattrib(0, "sf_where", where); setdetailattrib(0, "sf_inward", inward);
setdetailattrib(0, "sf_hits", hits); setdetailattrib(0, "sf_normals", normals); setdetailattrib(0, "sf_prims", hitprims);
'''
TO_ANCHOR = 'v@sf_fitted = @P;\n@P = v@sf_anchor;\n'
BACK = '@P = v@sf_fitted;\n'
STATUS = {1: 'guide point %d lies on the axis: move the guide off the axis line, or turn axis/orient',
          2: 'guide point %d found no surface within max_distance: check origin, orient, axis and max_distance (method '
             'around casts from the axis outward through the guide point)',
          3: 'the guide folds back on itself, or its direction meets the up direction, at guide point %d',
          4: 'the fitted guide folds back on itself at guide point %d: use fewer guide points or a smoother surface'}


def check(params):
    """Request side: a unit quaternion."""
    if abs(math.sqrt(sum(v * v for v in params['orient'])) - 1.) > 1e-3:
        raise ValueError('orient must be a unit quaternion [x, y, z, w]')


def _unit_orient(params):
    size = math.sqrt(sum(v * v for v in params['orient']))
    return [v / size for v in params['orient']]


def fit_code(p):
    num = lambda v: repr(float(v))
    vec = lambda values: 'set(%s)' % ', '.join(num(v) for v in values)
    return Template(FIT).substitute(
        ORIENT=vec(_unit_orient(p)), ORIGIN=vec(p['origin']), AXIS=vec(1. if a == p['axis'] else 0. for a in 'xyz'),
        LOCAL=int(p['space'] == 'attachment'), AROUND=int(p['method'] == 'around'), MAX_DISTANCE=num(p['max_distance']),
        SMOOTH=int(p['smooth_normals']), CLEARANCE=num(p['clearance']))


def inner_nodes(item):
    """The fixed subnet, in the form of sim_spec.inner_nodes()."""
    p = item['params']
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)
    nodes = [wrangle('fit', 'detail', fit_code(p), [(0, 'IN', 0), (1, 'IN', 1), (2, 'IN', 2)])]
    last = 'fit'
    if p['follow_skin']:
        # Every point of a section sits on one place of the surface while the weights are transferred, so a section
        # gets one set of weights and a later Bone Deform moves it as a whole.
        nodes += [wrangle('to_anchor', 'point', TO_ANCHOR, [(0, 'fit', 0)]),
                  ('skin', 'attribtransfer', [('detailattribs', 'scalar', 0), ('primitiveattribs', 'scalar', 0),
                                              ('pointattribs', 'scalar', 1), ('pointattriblist', 'text', 'boneCapture'),
                                              ('vertexattribs', 'scalar', 0), ('threshold', 'scalar', 0)],
                   [(0, 'to_anchor', 0), (1, 'IN', 1)]),
                  wrangle('back', 'point', BACK, [(0, 'skin', 0)])]
        last = 'back'
    return nodes + [('clean', 'attribdelete', [('ptdel', 'text', 'N sf_anchor sf_fitted'), ('vtxdel', 'text', 'N'),
                                               ('primdel', 'text', ''), ('dtldel', 'text', 'sf_*')], [(0, last, 0)]),
                    ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- the same fit in Python ---------------------------------------------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b, s=1.):
    return (a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _len(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _len(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 0 else (0., 0., 0.)


def _lerp(a, b, u):
    return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u)


def rotate(q, v):
    u = q[:3]
    t = _cross(u, v)
    t = (2 * t[0], 2 * t[1], 2 * t[2])
    return _add(_add(v, t, q[3]), _cross(u, t))


def to_local(params, p):
    q = _unit_orient(params)
    return rotate([-q[0], -q[1], -q[2], q[3]], _sub(p, params['origin']))


def _neighbours(i, c, closed):
    return ((i - 1) % c, (i + 1) % c) if closed else (max(i - 1, 0), min(i + 1, c - 1))


def _frames(g, up, closed):
    t, n = [], []
    for i in range(len(g)):
        a, b = _neighbours(i, len(g), closed)
        t.append(_unit(_add(_unit(_sub(g[b], g[i])), _unit(_sub(g[i], g[a])))))
        n.append(_unit(_add(up[i], t[i], -_dot(up[i], t[i]))))
    return t, n


def _axes(t, n, s, j, u):
    T = _unit(_lerp(t[s], t[j], u))
    N = _lerp(n[s], n[j], u)
    N = _unit(_add(N, T, -_dot(N, T)))
    return T, N, _cross(T, N)


def bind(p, g, t, closed):
    """(segment, 0-1 along it) of the cross section p lies in: the bisector planes of the guide points bound the
    segments, so every point of a section across the guide gets the same position along it."""
    c = len(g)
    segs = c if closed else c - 1
    best, s, u = 1e30, -1, 0.
    for i in range(segs):
        j = (i + 1) % c
        gi, gj, ti, tj = g[i], g[j], t[i], t[j]
        d0 = (p[0] - gi[0]) * ti[0] + (p[1] - gi[1]) * ti[1] + (p[2] - gi[2]) * ti[2]
        d1 = (p[0] - gj[0]) * tj[0] + (p[1] - gj[1]) * tj[1] + (p[2] - gj[2]) * tj[2]
        before, after = not closed and i == 0 and d0 < 0, not closed and i == segs - 1 and d1 > 0
        if not before and not after and (d0 < -2e-5 or d1 > 2e-5):
            continue
        w = 0. if before else 1. if after else max(0., min(1., d0 / (d0 - d1))) if d0 - d1 > 1e-12 else 0.
        d = _len(_sub(p, _lerp(gi, gj, w)))
        if d < best - 1e-7:
            best, s, u = d, i, w
    if s < 0:
        s = min(range(c), key=lambda i: _len(_sub(p, g[i])))
        if s == segs:
            return segs - 1, 1.
        return s, 0.
    return s, u


def fit(points, guide, closed, params, hits, normals):
    """(fitted points, [guide position of each point], fitted guide) from the surface hits and their normals."""
    q, origin = _unit_orient(params), params['origin']
    if params['space'] == 'attachment':
        points = [_add(rotate(q, p), origin) for p in points]
        guide = [_add(rotate(q, p), origin) for p in guide]
    axis = rotate(q, tuple(1. if a == params['axis'] else 0. for a in 'xyz'))
    if params['method'] == 'around':
        up = [_unit(_sub(g, _add(origin, axis, _dot(_sub(g, origin), axis)))) for g in guide]
    else:
        up = [rotate(q, (0., 1., 0.))] * len(guide)
    c, nn = len(guide), list(normals)
    for _ in range(params['smooth_normals']):
        nn = [_unit(_add(_add(nn[_neighbours(i, c, closed)[0]], nn[i], 2.), nn[_neighbours(i, c, closed)[1]])) for i in range(c)]
    t0, n0 = _frames(guide, up, closed)
    bound, depth = [], -1e30
    for p in points:
        s, u = bind(p, guide, t0, closed)
        j = (s + 1) % c
        o = _sub(p, _lerp(guide[s], guide[j], u))
        l = tuple(_dot(o, a) for a in _axes(t0, n0, s, j, u))
        bound.append((s, u, l))
        depth = max(depth, -l[1])
    g1 = [_add(h, m, params['clearance'] + depth) for h, m in zip(hits, nn)]
    t1, n1 = _frames(g1, nn, closed)
    out = []
    for s, u, l in bound:
        j = (s + 1) % c
        T, N, B = _axes(t1, n1, s, j, u)
        out.append(_add(_add(_add(_lerp(g1[s], g1[j], u), T, l[0]), N, l[1]), B, l[2]))
    return out, [s + u for s, u, _ in bound], g1


# ---- measurement --------------------------------------------------------------------------------------------------

def _closest(p, a, b, c):
    """Closest point of triangle abc to p."""
    ab, ac, ap = _sub(b, a), _sub(c, a), _sub(p, a)
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = _sub(p, b)
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0:
        return _add(a, ab, d1 / (d1 - d3))
    cp = _sub(p, c)
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0:
        return _add(a, ac, d2 / (d2 - d6))
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0:
        return _add(b, _sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6)))
    scale = 1. / (va + vb + vc)
    return _add(_add(a, ab, vb * scale), ac, vc * scale)


class Surface(object):
    """Signed distance to polygons given with Houdini's winding (clockwise seen from the normal side)."""

    def __init__(self, polygons):
        """polygons: [corner positions]; the index in the list is the primitive number."""
        self.tris = []
        for prim, corners in enumerate(polygons):
            for k in range(1, len(corners) - 1):
                a, b, c = corners[0], corners[k], corners[k + 1]
                n = _cross(_sub(c, a), _sub(b, a))
                if _len(n) > 1e-14:
                    self.tris.append((a, b, c, _unit(n), prim))
        if not self.tris:
            raise ValueError('the surface has no faces with an area')
        flat = [v for t in self.tris for v in t[:3]]
        self.lo = [min(v[a] for v in flat) for a in range(3)]
        size = max(max(v[a] for v in flat) - self.lo[a] for a in range(3))
        self.n = max(1, min(48, int(math.sqrt(len(self.tris) / 3.))))
        self.cell = max(size / self.n, 1e-9)
        self.cells = {}
        for index, tri in enumerate(self.tris):
            spans = []
            for a in range(3):
                values = [v[a] for v in tri[:3]]
                spans.append(range(self._at(min(values), a), self._at(max(values), a) + 1))
            for x in spans[0]:
                for y in spans[1]:
                    for z in spans[2]:
                        self.cells.setdefault((x, y, z), []).append(index)

    def _at(self, value, a):
        return max(0, min(self.n - 1, int((value - self.lo[a]) / self.cell)))

    def _shell(self, at, r):
        if r == 0:
            yield at
            return
        x, y, z = at
        for i in range(max(0, x - r), min(self.n - 1, x + r) + 1):
            for j in range(max(0, y - r), min(self.n - 1, y + r) + 1):
                if abs(i - x) == r or abs(j - y) == r:
                    for k in range(max(0, z - r), min(self.n - 1, z + r) + 1):
                        yield (i, j, k)
                else:
                    for k in (z - r, z + r):
                        if 0 <= k < self.n:
                            yield (i, j, k)

    def distance(self, p):
        """(signed distance, closest point, primitive number); negative behind the face. Where faces meet, the face
        that p is most in front of or behind decides the side."""
        at = tuple(self._at(p[a], a) for a in range(3))
        best, found, seen = 1e30, [], set()
        for r in range(self.n + 1):
            if best <= (r - 1) * self.cell:
                break
            for cell in self._shell(at, r):
                for index in self.cells.get(cell, ()):
                    if index in seen:
                        continue
                    seen.add(index)
                    tri = self.tris[index]
                    q = _closest(p, tri[0], tri[1], tri[2])
                    d = _len(_sub(p, q))
                    if d < best + 1e-7:
                        found.append((d, q, index))
                        best = min(best, d)
        ties = [f for f in found if f[0] <= best + 1e-7]
        side = max(ties, key=lambda f: abs(_dot(_sub(p, f[1]), self.tris[f[2]][3])))
        nearest = min(ties, key=lambda f: (f[0], f[2]))
        sign = -1. if _dot(_sub(p, side[1]), self.tris[side[2]][3]) < -1e-9 else 1.
        return sign * best, nearest[1], self.tris[nearest[2]][4]


def _section(position, count):
    return int(math.floor(position + .501)) % count


def _cross_sections(along, count, closed):
    """The accessory's own cross sections: lists of 3 or more points at one place along the guide."""
    order, groups = sorted(range(len(along)), key=lambda k: along[k]), []
    for k in order:
        if groups and along[k] - along[groups[-1][-1]] < SECTION_KEY:
            groups[-1].append(k)
        else:
            groups.append([k])
    if closed and len(groups) > 1 and along[groups[0][0]] + count - along[groups[-1][-1]] < SECTION_KEY:
        groups[0] = groups.pop() + groups[0]
    return [g for g in groups if len(g) > 2]


def measure(surface, points, polygons, along, count, closed, params, hits):
    """The distance part of the summary. polygons: the accessory's point numbers per face (their centres are sampled)."""
    samples = [(p, _section(s, count)) for p, s in zip(points, along)]
    for face in polygons:
        if len(face) > 2:
            centre = (0., 0., 0.)
            for k in face:
                centre = _add(centre, points[k], 1. / len(face))
            samples.append((centre, _section(along[face[0]], count)))
    gaps, inside, deepest, found = {}, 0, 0., []
    for p, section in samples:
        d, q, prim = surface.distance(p)
        found.append(d)
        if d < -1e-6:
            inside += 1
            deepest = max(deepest, -d)
        if section not in gaps or d < gaps[section][0]:
            gaps[section] = (d, q, prim)
    r = lambda values: [round(v, 6) for v in values]
    sections = [{'guide': i, 'gap': round(gaps[i][0], 6), 'surface_local': r(to_local(params, hits[i]))} for i in sorted(gaps)]
    touching = [i for i in sorted(gaps) if gaps[i][0] <= params['contact_distance']]
    runs = []
    for i in touching:
        if runs and runs[-1][-1] == i - 1:
            runs[-1].append(i)
        else:
            runs.append([i])
    if closed and len(runs) > 1 and runs[0][0] == 0 and runs[-1][-1] == count - 1:
        runs[0] = runs.pop() + runs[0]
    contacts = []
    for run in runs:
        at = min(run, key=lambda i: gaps[i][0])
        d, q, prim = gaps[at]
        contacts.append({'from_guide': run[0], 'to_guide': run[-1], 'closest_guide': at, 'gap': round(d, 6),
                         'position': r(q), 'position_local': r(to_local(params, q)), 'surface_primitive': prim})
    values = [g[0] for g in gaps.values()]
    # Between sparse guide points the accessory can stand off further than at any of them: look at its own cross sections.
    far = max(gaps, key=lambda i: gaps[i][0])
    widest = {'along': float(far), 'gap': round(gaps[far][0], 6)}
    for group in _cross_sections(along, count, closed):
        gap = round(min(found[k] for k in group), 6)
        if gap > widest['gap']:
            widest = {'along': round(along[group[0]], 6), 'gap': gap}
    return {'gap_min': round(min(values), 6), 'gap_max': widest['gap'], 'widest': widest, 'gap_mean': round(sum(values) / len(values), 6),
            'sections': sections, 'contacts': contacts[:MAX_CONTACTS], 'contact_count': len(contacts),
            'penetrating_samples': inside, 'deepest': round(deepest, 6), 'samples': len(samples)}


def section_change(before, after, polygons, along, count):
    """(edges inside one cross section, largest change of their length)."""
    edges, worst = set(), 0.
    for face in polygons:
        for a, b in zip(face, face[1:] + face[:1]):
            gap = abs(along[a] - along[b])
            if a != b and min(gap, abs(count - gap)) < SECTION_KEY:
                edges.add((min(a, b), max(a, b)))
    for a, b in edges:
        worst = max(worst, abs(_len(_sub(before[a], before[b])) - _len(_sub(after[a], after[b]))))
    return len(edges), worst


# ---- worker (hou objects passed in) -------------------------------------------------------------------------------

def _positions(geo):
    flat = geo.pointFloatAttribValues('P')
    return [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]


def _faces(hou, geo, label):
    faces = []
    for prim in geo.prims():
        if prim.type() != hou.primType.Polygon:
            raise ValueError('surface_fit %s must hold polygons only' % label)
        faces.append([v.point().number() for v in prim.vertices()])
    return faces


def check_fit_cook(hou, item, subnet):
    """Check the inputs, cook the subnet, compare it with the fit computed here and measure the gap."""
    name, p = item['id'], item['params']
    accessory, surface, guide = [n.geometry() for n in subnet.inputs()[:3]]
    if any(g is None for g in (accessory, surface, guide)):
        raise ValueError('%s: an input did not cook' % name)
    line = guide.prims()
    if len(line) != 1 or line[0].type() != hou.primType.Polygon:
        raise ValueError('%s guide (input 2) must be one polyline or polygon, it has %d primitives' % (name, len(line)))
    closed = bool(line[0].isClosed())
    guides = [tuple(v.point().position()) for v in line[0].vertices()]
    count, before = len(guides), _positions(accessory)
    if not (3 if closed else 2) <= count <= MAX_GUIDES:
        raise ValueError('%s guide has %d points; it needs %d to %d' % (name, count, 3 if closed else 2, MAX_GUIDES))
    for i in range(count if closed else count - 1):
        if _len(_sub(guides[i], guides[(i + 1) % count])) < 1e-6:
            raise ValueError('%s guide points %d and %d are at the same place (fuse the guide)' % (name, i, (i + 1) % count))
    if not before or len(before) * count > MAX_WORK:
        raise ValueError('%s accessory points x guide points must be 1 to %d (%d x %d asked)' % (name, MAX_WORK, len(before), count))
    if p['follow_skin']:
        if surface.findPointAttrib('boneCapture') is None:
            raise ValueError('%s follow_skin 1 needs the point attribute boneCapture on the surface (input 1)' % name)
        if accessory.findPointAttrib('boneCapture') is not None:
            raise ValueError('%s follow_skin 1 writes boneCapture, but the accessory already has it' % name)
    faces = _faces(hou, accessory, 'accessory (input 0)')
    shell = Surface([[tuple(v) for v in corners] for corners in _corners(_positions(surface), _faces(hou, surface, 'surface (input 1)'))])
    try:
        subnet.cook(force=True)
    except hou.Error:
        pass  # the failing inner node is named below
    for node in subnet.children():
        if node.errors():
            raise ValueError('%s/%s failed: %s' % (name, node.name(), node.errors()[0][:300]))
    raw, out = subnet.node('fit').geometry(), subnet.geometry()
    status = raw.intAttribValue('sf_status')
    if status:
        raise ValueError('%s: %s' % (name, STATUS[status] % raw.intAttribValue('sf_where')))
    triples = lambda key: [tuple(v[i:i + 3]) for v in [raw.floatListAttribValue(key)] for i in range(0, len(v), 3)]
    hits, normals = triples('sf_hits'), triples('sf_normals')
    after = _positions(out)
    if len(hits) != count or len(normals) != count or len(after) != len(before) or _faces(hou, out, 'result') != faces:
        raise ValueError('%s changed the points or faces of the accessory' % name)
    off = max(abs(shell.distance(h)[0]) for h in hits)
    if off > AGREE:
        raise ValueError('%s: a guide hit lies %.6g m off the surface' % (name, off))
    wanted, along, _ = fit(before, guides, closed, p, hits, normals)
    apart = max(_len(_sub(a, b)) for a, b in zip(wanted, after))
    if apart > AGREE:
        raise ValueError('%s: the fitted points differ by %.6g m from the check' % (name, apart))
    edges, change = section_change(before, after, faces, along, count)
    if change > AGREE:
        raise ValueError('%s: a cross section changed by %.6g m' % (name, change))
    box = out.boundingBox()
    info = {'id': name, 'type': KIND, 'points': len(after), 'guides': count, 'closed': closed,
            'section_edges': edges, 'section_max_change': round(change, 9), 'inward_hits': raw.intAttribValue('sf_inward'),
            'follow_skin': _followed(out, along, count) if p['follow_skin'] else None,
            'bounds_min': list(box.minvec()), 'bounds_max': list(box.maxvec())}
    info.update(measure(shell, after, faces, along, count, closed, p, hits))
    return info


def checked_fit(hou, item, subnet):
    """check_fit_cook, with every refusal in the one-line form worker_fit_error() hands to the reply."""
    try:
        return check_fit_cook(hou, item, subnet)
    except ValueError as refused:
        text, name = str(refused), item['id']
        if text.startswith((name + ':', name + ' ', name + '/')):
            text = text[len(name):].lstrip(': ')
        raise ValueError('surface_fit node %s: %s' % (name, ' '.join(text.split())))


def worker_fit_error(stderr):
    """Parent: the worker's own surface_fit refusal (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (surface_fit node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def _corners(positions, faces):
    return [[positions[k] for k in face] for face in faces]


def weight_spread(pairs, along, count):
    """Largest weight difference between two points of one cross section."""
    first, worst = {}, 0.
    for entry, s in zip(pairs, along):
        entry, key = dict(entry), _section(s, count)
        base = first.setdefault(key, entry)
        for region in set(entry) | set(base):
            worst = max(worst, abs(entry.get(region, 0.) - base.get(region, 0.)))
    return worst


def _followed(geo, along, count):
    from assembly_rig import capture_regions, weights
    if geo.findPointAttrib('boneCapture') is None:
        raise ValueError('surface_fit follow_skin wrote no boneCapture')
    regions = capture_regions(geo)
    pairs, summary = weights(geo, len(regions))
    spread = weight_spread(pairs, along, count)
    if summary['min_sum'] < .99 or spread > 1e-5:
        raise ValueError('surface_fit follow_skin: weights of a section differ by %.6g (smallest sum %.6g)' % (spread, summary['min_sum']))
    return {'bones': sorted(set(regions[r][0] for entry in pairs for r, _ in entry)), 'max_influences': summary['max_influences'],
            'section_weight_spread': spread}


# ---- parent -------------------------------------------------------------------------------------------------------

def has_fit(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') == KIND for n in nodes)


def verified_fits(request, report):
    """The worker's summaries name exactly the requested surface_fit nodes and are consistent."""
    wanted = [n for n in json.loads(request).get('nodes', []) if n.get('type') == KIND]
    claimed = report.get('surface_fits')
    if not wanted:
        if claimed is not None:
            raise ValueError('Surface fit summary without a surface_fit node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing surface fit summary')
    for node, info in zip(wanted, claimed):
        if (not isinstance(info, dict) or set(info) != set(SUMMARY_KEYS) or info['id'] != node['id'] or info['type'] != KIND
                or type(info['guides']) is not int or not 2 <= info['guides'] <= MAX_GUIDES
                or not isinstance(info['sections'], list) or not 1 <= len(info['sections']) <= info['guides']
                or not isinstance(info['contacts'], list) or len(info['contacts']) != min(info['contact_count'], MAX_CONTACTS)
                or not info['gap_min'] <= info['gap_mean'] <= info['gap_max']
                or info['gap_min'] != min(s['gap'] for s in info['sections'])
                or info['gap_max'] < max(s['gap'] for s in info['sections'])
                or info['gap_max'] != info['widest']['gap']
                or not 0 <= info['section_max_change'] <= AGREE
                or (info['follow_skin'] is not None) != bool(node.get('params', {}).get('follow_skin', 0))):
            raise ValueError('Surface fit summary differs from the request: ' + str(node.get('id')))
    return claimed
