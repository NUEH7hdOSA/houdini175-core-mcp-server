"""Ready places and ready motions of soft_motion, found from the skeleton of any two-legged character.  No Houdini.  Needs numpy.

The motions differ from those of motion_presets where it matters for something soft: the curves are smooth, the feet stay on the
ground, a jump really flies and lands.  Python 3 (parent).
"""
import numpy as np

import motion_presets as presets
from compare_skinned import CompareRefused
from soft_shapes import GRAVITY

# stiffness (pascal) of what lies under the skin there: more muscle in the calves, mostly fat on the arms.  With it the lattice
# of soft_shapes says how fast a place swings, so a thick layer swings slower and farther than a thin one.
PLACES = {'belly': 3500., 'thighs': 3100., 'calves': 4750., 'upper_arms': 1350.}
OTHERS = 1350.          # any other place: mostly fat
FATTER = 1.3        # a layer grows by so much at the most, or nothing firm is left inside
MUSCLE = 15000., 90000.     # of a slack and of a tensed muscle
TENSION = .3        # of somebody who moves about
DEEP = 1.6          # muscle and fat together reach so much deeper than the soft tissue of a place without muscle


def layers(depth, firm, fat, share=None, tension=TENSION):
    """What Tissue needs, in metres and pascal: {depth, firm}, with muscle also {layer, muscle}.

    Without muscle the tissue is one mixture as deep as the place says: fat times as much fat is a thicker layer with less muscle in
    it.  With muscle there are two layers down to the bone: fat, and under it that share of the whole."""
    if not share:
        return {'depth': depth * min(fat, FATTER), 'firm': firm / fat}
    whole = depth * DEEP
    return {'depth': whole, 'firm': OTHERS, 'layer': whole * (1 - share) * fat / (share + (1 - share) * fat), 'muscle': tense(tension)}


def tense(tension):
    """Stiffness of a muscle from slack (0) to tensed (1)."""
    return MUSCLE[0] * (MUSCLE[1] / MUSCLE[0]) ** tension


def farthest(made):
    """The move a place may make at the most: most of its fat, little of its muscle."""
    layer = made.get('layer', made['depth'])
    return .8 * layer + .25 * (made['depth'] - layer)


_L = (38, -8), (18, 60), (-40, 35)
MOTIONS = {
    'jump': {'seconds': 3., 'flights': [(.82, 1.27)], 'keys': [
        (0., {}), (.3, {}), (.6, {'hip': 62, 'knee': 92, 'lean': 26, 'arm': -45, 'elbow': 15}), (.82, {'hip': 0, 'knee': 4, 'arm': 120, 'out': 20, 'elbow': 10}),
        (1.05, {'hip': 22, 'knee': 32, 'arm': 100, 'out': 40, 'elbow': 20, 'lean': 5}), (1.27, {'hip': 16, 'knee': 18, 'arm': 45, 'out': 40, 'elbow': 20, 'lean': 6}),
        (1.46, {'hip': 58, 'knee': 82, 'lean': 24, 'arm': 10, 'out': 30, 'elbow': 20}), (1.95, {}), (3., {})]},
    'walk': {'seconds': 1., 'loop': True, 'flights': [], 'keys': presets.MOTIONS['walk']},
    'run': {'seconds': .7, 'loop': True, 'flights': [(.24, .35), (.59, .7)], 'keys': [
        (0., {'hip': _L[0], 'knee': _L[1], 'arm': _L[2], 'elbow': 85, 'lean': 8, 'twist': -9}), (.1, {'hip': (28, 18), 'knee': (38, 105), 'arm': (-22, 18), 'elbow': 82, 'lean': 9}),
        (.24, {'hip': (-14, 55), 'knee': (14, 85), 'arm': (28, -32), 'elbow': 82, 'lean': 8, 'twist': 8}), (.35, {'hip': _L[0][::-1], 'knee': _L[1][::-1], 'arm': _L[2][::-1], 'elbow': 85, 'lean': 8, 'twist': 9}),
        (.45, {'hip': (18, 28), 'knee': (105, 38), 'arm': (18, -22), 'elbow': 82, 'lean': 9}), (.59, {'hip': (55, -14), 'knee': (85, 14), 'arm': (-32, 28), 'elbow': 82, 'lean': 8, 'twist': -8}),
        (.7, {'hip': _L[0], 'knee': _L[1], 'arm': _L[2], 'elbow': 85, 'lean': 8, 'twist': -9})]},
    'twist': {'seconds': 3.2, 'flights': [], 'keys': [
        (0., {}), (.25, {}), (.55, {'twist': 38, 'out': 55, 'arm': (35, -35), 'elbow': 25, 'yaw': 30}), (.8, {'twist': -38, 'out': 60, 'arm': (-35, 35), 'elbow': 25, 'yaw': -30}),
        (1.05, {'twist': 38, 'out': 60, 'arm': (35, -35), 'elbow': 25, 'yaw': 30}), (1.25, {'out': 50, 'elbow': 15}), (2.4, {'out': 50, 'elbow': 15}), (2.9, {}), (3.2, {})]},
}
NAMES = ('hip', 'knee', 'arm', 'out', 'elbow', 'lean', 'twist', 'yaw')


def _curve(times, values, at, loop):
    """A smooth curve through the keys that does not swing past them (Fritsch-Carlson); a loop goes on over its ends."""
    if loop:
        long = times[-1]
        times, values = np.concatenate([times[:-1] - long, times, times[1:] + long]), np.concatenate([values[:-1], values, values[1:]])
    h = np.diff(times)[:, None]
    slope = np.diff(values, axis=0) / h
    tangent = np.zeros_like(values)
    a, b = slope[:-1], slope[1:]
    w1, w2 = 2 * h[1:] + h[:-1], h[1:] + 2 * h[:-1]
    same = a * b > 0
    tangent[1:-1] = np.where(same, (w1 + w2) / (w1 / np.where(same, a, 1) + w2 / np.where(same, b, 1)), 0)
    k = np.clip(np.searchsorted(times, at, 'right') - 1, 0, len(times) - 2)
    s, span = ((at - times[k]) / h[k, 0])[:, None], h[k]
    return ((2 * s ** 3 - 3 * s ** 2 + 1) * values[k] + span * (s ** 3 - 2 * s ** 2 + s) * tangent[k]
            + (3 * s ** 2 - 2 * s ** 3) * values[k + 1] + span * (s ** 3 - s ** 2) * tangent[k + 1])


def _smooth(rows, sigma, loop):
    reach = int(np.ceil(3 * sigma))
    weight = np.exp(-.5 * (np.arange(-reach, reach + 1) / max(sigma, 1e-6)) ** 2)
    ring = np.pad(rows, [(reach, reach)] + [(0, 0)] * (rows.ndim - 1), 'wrap' if loop else 'edge')
    out = sum(w * ring[n:n + len(rows)] for n, w in enumerate(weight / weight.sum()))
    return out


def sample(read, name, parts, fps):
    """(times, [{joint: world}], whether it is a loop) of a ready motion, the feet on the ground."""
    motion, fine = MOTIONS[name], 4
    loop, rate = motion.get('loop', False), fps * fine
    count = int(round(motion['seconds'] * rate))
    at = np.arange(count + 1) / rate

    def both(pose, n):
        value = pose.get(n, {'out': 12}.get(n, 0))
        return value if isinstance(value, tuple) else (value, value)
    values = np.array([[both(pose, n) for n in NAMES] for _, pose in motion['keys']], float).reshape(len(motion['keys']), -1)
    curves = _curve(np.array([t for t, _ in motion['keys']]), values, at, loop)
    if loop:
        curves[-1] = curves[0]
    else:
        curves = _smooth(curves, .02 * rate, False)
    angles = lambda t: dict((n, tuple(curves[int(round(t * rate))][2 * k:2 * k + 2])) for k, n in enumerate(NAMES))
    times, frames = presets.sample(read, name, parts, rate, angles, motion['seconds'])
    feet = [j for j in read['joints'] if set(presets.above(read, j)) & {parts['shin_l'], parts['shin_r']}] or [parts['shin_l'], parts['shin_r']]
    low = np.array([min(f[j][13] for j in feet) for f in frames])
    root = min(read['joints'][j]['world'][13] for j in feet) - low
    size = len(root) - 1 if loop else len(root)
    tall = max(j['world'][13] for j in read['joints'].values()) - min(j['world'][13] for j in read['joints'].values())
    ground = root[:size].copy()
    for start, end in motion['flights']:
        i, j = int(round(start * rate)), int(round(end * rate))
        k = np.arange(i, j + 1)
        ground[k % size] = root[i] + (root[j % size] - root[i]) * (k - i) / float(j - i) + .5 * GRAVITY * (k / rate - start) * (end - k / rate)
    ground = _smooth(ground[:, None], (.012 if motion['flights'] else .03) * rate, loop)[:, 0]
    middle = [(p + q) / 2 for p, q in zip(*(read['joints'][parts['thigh_' + s]]['world'][12:15] for s in 'lr'))]
    out = []
    for n in range(0, len(frames), fine):
        yaw = np.radians(curves[n][2 * NAMES.index('yaw')])
        c, s, y = float(np.cos(yaw)), float(np.sin(yaw)), float(ground[n % size])
        turn = (c, 0., -s, 0., 0., 1., 0., 0., s, 0., c, 0., middle[0] - c * middle[0] - s * middle[2], y, middle[2] + s * middle[0] - c * middle[2], 1.)
        out.append(dict((j, presets.multiply(turn, m)) for j, m in frames[n].items()))
    return [float(t) for t in at[::fine]], out, loop


def places(read, name, parts, points):
    """[{name, from, to, reach, depth}] of a ready place; points: the skin at rest."""
    head = lambda role: np.array(read['joints'][parts[role]]['world'][12:15])
    left = head('thigh_l') - head('thigh_r')
    left = np.array([left[0], 0., left[2]]) / max(np.hypot(left[0], left[2]), 1e-9)
    up = np.array([0., 1., 0.])
    front = np.cross(left, up)
    if name == 'belly':
        hips = (head('thigh_l') + head('thigh_r')) / 2
        if 'upper_arm_l' not in parts or 'upper_arm_r' not in parts:
            raise CompareRefused('places', 'belly is found between the arms and the legs: name upper_arm_l and upper_arm_r in joints, or give the place yourself')
        chest = (head('upper_arm_l') + head('upper_arm_r')) / 2
        middle = hips + .3 * (chest - hips)
        q = points - middle
        ring = q[(np.abs(q @ left) < .25 * abs((head('thigh_l') - head('thigh_r')) @ left)) & (np.abs(q @ up) < .06 * np.linalg.norm(chest - hips))]
        ahead = float((ring @ front).max()) if len(ring) else 0.
        if ahead <= 0:
            raise CompareRefused('places', 'no skin was found in front of the hips for belly: give the place yourself with from, to and reach')
        centre = middle + .65 * ahead * front
        return [{'name': 'belly', 'from': centre - .22 * ahead * left, 'to': centre + .22 * ahead * left, 'reach': .8 * ahead, 'depth': .5 * ahead}]
    upper, lower, a, b, back = {'thighs': ('thigh_', 'shin_', .35, .72, 0.), 'calves': ('shin_', None, .28, .48, .3), 'upper_arms': ('upper_arm_', 'forearm_', .42, .6, 0.)}[name]
    out = []
    for side in 'lr':
        if upper + side not in parts or lower and lower + side not in parts:
            raise CompareRefused('places', '%s needs the joints %s; name them in joints' % (name, upper + side))
        start = head(upper + side)
        if lower:
            end = head(lower + side)
        else:
            shin = read['joints'][parts[upper + side]]['node']
            below = [np.array(j['world'][12:15]) for j in read['joints'].values() if read['parents'].get(j['node']) == shin]
            end = max(below, key=lambda p: np.linalg.norm(p - start)) if below else start * [1, 0, 1] + [0, points[:, 1].min(), 0]
        way = end - start
        t = (points - start) @ way / (way @ way)
        off = np.linalg.norm(points - start - t[:, None] * way, axis=1)
        near = off[(t > a) & (t < b) & (off < .45 * np.linalg.norm(way))]
        if len(near) < 6:
            raise CompareRefused('places', 'almost no skin lies around %s: give the place yourself with from, to and reach' % (upper + side))
        thick = float(np.median(near))
        shift = -back * thick * front
        out.append({'name': {'thighs': 'thigh', 'calves': 'calf', 'upper_arms': 'arm'}[name] + '_' + side, 'from': start + a * way + shift, 'to': start + b * way + shift,
                    'reach': 1.45 * thick, 'depth': .5 * thick})
    return out
