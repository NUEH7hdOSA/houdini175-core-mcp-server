"""The rotation that brings one set of points closest to another (least squares), in plain Python and as fixed VEX.

Both follow Mueller et al. 2016, "A Robust Method to Extract the Rotational Part of Deformations": the rotation is turned step
by step towards the covariance, so it never mirrors and copes with flat sets.  Turns near 180 degrees are found by also
starting from half turns about the axes.  Python 2.7 and 3, no Houdini imports.
"""
import math

STEPS = 40
STARTS = ((0., 0., 0., 1.), (1., 0., 0., 0.), (0., 1., 0., 0.), (0., 0., 1., 0.))
BETTER = 1e-5   # a later start must fit this share better, so sets without a clear rotation keep the first one

# cov[k]: the sum of weight x (rest offset's component k) x (moved offset).
VEX = r'''function vector4 rf_mul(vector4 a; vector4 b) {
    vector u = set(a.x, a.y, a.z), v = set(b.x, b.y, b.z);
    vector w = u * b.w + v * a.w + cross(u, v);
    return set(w.x, w.y, w.z, a.w * b.w - dot(u, v));
}
function vector4 rf_turn(vector ax; vector ay; vector az) {
    vector4 found = {0, 0, 0, 1};
    float size = length(ax) + length(ay) + length(az), most = -1e30;
    if (size < 1e-30) return found;
    vector a = ax / size, b = ay / size, c = az / size;
    vector4 starts[] = { {0, 0, 0, 1}, {1, 0, 0, 0}, {0, 1, 0, 0}, {0, 0, 1, 0} };
    foreach (vector4 start; starts) {
        vector4 q = start;
        for (int s = 0; s < $STEPS; s++) {
            vector x = qrotate(q, {1, 0, 0}), y = qrotate(q, {0, 1, 0}), z = qrotate(q, {0, 0, 1});
            vector o = (cross(x, a) + cross(y, b) + cross(z, c)) / (abs(dot(x, a) + dot(y, b) + dot(z, c)) + 1e-9);
            float angle = length(o);
            if (angle < 1e-7) break;
            o *= sin(angle * 0.5) / angle;
            q = normalize(rf_mul(set(o.x, o.y, o.z, cos(angle * 0.5)), q));
        }
        float fits = dot(qrotate(q, {1, 0, 0}), a) + dot(qrotate(q, {0, 1, 0}), b) + dot(qrotate(q, {0, 0, 1}), c);
        if (fits > most + $BETTER) { most = fits; found = q; }
    }
    return found;
}
'''.replace('$STEPS', str(STEPS)).replace('$BETTER', repr(BETTER))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def length(a):
    return math.sqrt(dot(a, a))


def rotate(q, v):
    t = cross(q[:3], v)
    t = (2 * t[0], 2 * t[1], 2 * t[2])
    s = cross(q[:3], t)
    return (v[0] + q[3] * t[0] + s[0], v[1] + q[3] * t[1] + s[1], v[2] + q[3] * t[2] + s[2])


def _mul(a, b):
    s = cross(a, b)
    return (a[0] * b[3] + b[0] * a[3] + s[0], a[1] * b[3] + b[1] * a[3] + s[1], a[2] * b[3] + b[2] * a[3] + s[2],
            a[3] * b[3] - dot(a, b))


def _turn(cov):
    size = sum(length(c) for c in cov)
    if size < 1e-30:
        return STARTS[0]
    a, b, c = [tuple(v / size for v in column) for column in cov]
    most, found = -1e30, STARTS[0]
    for q in STARTS:
        for _ in range(STEPS):
            x, y, z = rotate(q, (1., 0., 0.)), rotate(q, (0., 1., 0.)), rotate(q, (0., 0., 1.))
            o = [sum(v) for v in zip(cross(x, a), cross(y, b), cross(z, c))]
            scale = abs(dot(x, a) + dot(y, b) + dot(z, c)) + 1e-9
            o = [v / scale for v in o]
            angle = length(o)
            if angle < 1e-7:
                break
            s = math.sin(angle * .5) / angle
            q = _mul((o[0] * s, o[1] * s, o[2] * s, math.cos(angle * .5)), q)
            norm = math.sqrt(sum(v * v for v in q))
            q = tuple(v / norm for v in q)
        fits = dot(rotate(q, (1., 0., 0.)), a) + dot(rotate(q, (0., 1., 0.)), b) + dot(rotate(q, (0., 0., 1.)), c)
        if fits > most + BETTER:
            most, found = fits, q
    return found


def fit(rest, moved, weights=None):
    """(rotation quaternion, rest centre, moved centre) of the rigid motion that takes rest closest to moved."""
    weights = weights or [1.] * len(rest)
    total = sum(weights)
    centre = lambda points: tuple(sum(w * p[k] for w, p in zip(weights, points)) / total for k in range(3))
    before, after = centre(rest), centre(moved)
    cov = [[0.] * 3 for _ in range(3)]
    for w, p, q in zip(weights, rest, moved):
        p, q = sub(p, before), sub(q, after)
        for k in range(3):
            for j in range(3):
                cov[k][j] += w * p[k] * q[j]
    return _turn(cov), before, after


def place(motion, p):
    q, before, after = motion
    r = rotate(q, sub(p, before))
    return (r[0] + after[0], r[1] + after[1], r[2] + after[2])


def degrees(q):
    return math.degrees(2 * math.atan2(length(q[:3]), abs(q[3])))
