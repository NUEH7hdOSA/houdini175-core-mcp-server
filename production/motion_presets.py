"""Ready test motions (walk, run, jump, squat, raise_arms, bend) for any two-legged skeleton of a skinned GLB.  No Houdini.

The motions are made from the skeleton itself: the joints that play each role (thigh_l, shin_l, upper_arm_l ...) are
found by their usual names or named by the caller, left and right tell where the front is, and every pose turns the
joints about their heads, starting from the rest pose of the file.  They bend a skin the way such a movement does;
they are no finished animation (the hips keep their place, feet do not plant, and hands and feet follow rigidly).
Python 3 (parent).
"""
import math
import re

from compare_skinned import CompareRefused
from glb_io import IDENTITY, multiply

SIDED = ('thigh', 'shin', 'upper_arm', 'forearm')
ROLES = tuple('%s_%s' % (part, side) for part in SIDED for side in 'lr') + ('spine',)
NEEDED = ('thigh_l', 'thigh_r', 'shin_l', 'shin_r')
ARMS = ('upper_arm_l', 'upper_arm_r', 'forearm_l', 'forearm_r')

# seconds -> angles in degrees.  hip/knee: bend of the thigh forward and of the shin back; lean/twist: spine;
# arm: swing of the hanging upper arm forward (180: overhead); out: upper arm away from the body; elbow: forearm forward.
# A pair is (left, right).  A left-out angle is 0 (out: 12).
MOTIONS = {
    'walk': [(0., {'hip': (30, -20), 'knee': (5, 15), 'arm': (-25, 25), 'elbow': (10, 25), 'twist': -5}),
             (.25, {'hip': (5, 15), 'knee': (10, 60), 'arm': (0, 0), 'elbow': 15}),
             (.5, {'hip': (-20, 30), 'knee': (15, 5), 'arm': (25, -25), 'elbow': (25, 10), 'twist': 5}),
             (.75, {'hip': (15, 5), 'knee': (60, 10), 'arm': (0, 0), 'elbow': 15}),
             (1., {'hip': (30, -20), 'knee': (5, 15), 'arm': (-25, 25), 'elbow': (10, 25), 'twist': -5})],
    'run': [(0., {'hip': (60, -25), 'knee': (70, 30), 'arm': (-45, 40), 'elbow': 85, 'lean': 10, 'twist': -10}),
            (.175, {'hip': (20, 25), 'knee': (25, 110), 'arm': (0, 0), 'elbow': 80, 'lean': 10}),
            (.35, {'hip': (-25, 60), 'knee': (30, 70), 'arm': (40, -45), 'elbow': 85, 'lean': 10, 'twist': 10}),
            (.525, {'hip': (25, 20), 'knee': (110, 25), 'arm': (0, 0), 'elbow': 80, 'lean': 10}),
            (.7, {'hip': (60, -25), 'knee': (70, 30), 'arm': (-45, 40), 'elbow': 85, 'lean': 10, 'twist': -10})],
    'jump': [(0., {}), (.3, {'hip': 65, 'knee': 95, 'lean': 25, 'arm': -40, 'elbow': 20}),
             (.5, {'hip': -5, 'knee': 5, 'arm': 150, 'elbow': 10, 'out': 20}),
             (.75, {'hip': 50, 'knee': 85, 'arm': 80, 'out': 60, 'elbow': 25, 'lean': 10}),
             (1., {'hip': 15, 'knee': 15, 'arm': 40, 'out': 50}), (1.2, {'hip': 75, 'knee': 100, 'lean': 25, 'arm': 20, 'out': 30}),
             (1.5, {})],
    'squat': [(0., {}), (.6, {'hip': 100, 'knee': 120, 'lean': 25, 'arm': 85, 'elbow': 5}), (.8, {'hip': 100, 'knee': 120, 'lean': 25, 'arm': 85}),
              (1.4, {})],
    'raise_arms': [(0., {}), (.5, {'out': 90}), (1., {'out': 165}), (1.5, {'arm': 90, 'elbow': 100}), (2., {})],
    'bend': [(0., {}), (.6, {'lean': 70, 'arm': 40}), (1.1, {'twist': 40, 'arm': (30, -30), 'elbow': 40}),
             (1.6, {'twist': -40, 'arm': (-30, 30), 'elbow': 40}), (2., {})],
}
DEFAULT = ('walk', 'jump', 'squat')


# ---- which joint plays which role ------------------------------------------------------------------------------

def _words(name):
    name = re.sub(r'^.*[:|]', '', name)
    name = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', name)
    return [w for w in re.split(r'[^a-z]+', name.lower()) if w]


def _role(name):
    """'thigh_l' and so on for a usual joint name (Mixamo, Unreal, VRM, Blender and Rigify, 3ds Max), else None."""
    words = _words(name)
    text = ''.join(words)
    side = None
    for word, letter in (('left', 'l'), ('right', 'r')):
        if word in text:
            side, text = letter, text.replace(word, '', 1)
    if side is None:
        for letter in 'lr':
            if letter in words:
                words = list(words)
                words.remove(letter)
                side, text = letter, ''.join(words)
                break
    if side is None or any(w in text for w in ('twist', 'roll', 'ik', 'pole', 'target', 'end', 'nub', 'helper')):
        return None
    for part, names in (('thigh', ('thigh', 'upleg', 'upperleg', 'legupper')), ('shin', ('shin', 'calf', 'lowerleg', 'leglower', 'knee')),
                        ('upper_arm', ('upperarm', 'armupper', 'uparm')), ('forearm', ('forearm', 'lowerarm', 'armlower', 'elbow'))):
        if any(text.endswith(n) for n in names):
            return '%s_%s' % (part, side)
    if text.endswith('leg'):
        return 'leg_' + side
    if text.endswith('arm'):
        return 'arm_' + side
    return None


def roles(read, given=None):
    """{role: joint name}; CompareRefused names the roles that must be given."""
    joints, given = read['joints'], given or {}
    for role, joint in given.items():
        if joint not in joints:
            raise CompareRefused('joints.' + role, 'the skin has no joint %s' % joint)
    chains = dict((name, above(read, name)) for name in joints)
    found = {}
    for name in sorted(joints, key=lambda n: (len(chains[n]), n)):  # nearest to the root wins
        role = _role(name)
        if role:
            found.setdefault(role, name)
    for side in 'lr':  # Mixamo: LeftUpLeg, LeftLeg / LeftArm, LeftForeArm
        for short, upper, lower in (('leg_', 'thigh_', 'shin_'), ('arm_', 'upper_arm_', 'forearm_')):
            plain = found.pop(short + side, None)
            if plain:
                found.setdefault(lower + side if upper + side in found else upper + side, plain)
    found.update(given)
    missing = [r for r in NEEDED if r not in found]
    if missing:
        raise CompareRefused('joints', 'the ready motions need to know the joints of %s; name them, e.g. joints {"%s": joint name}. '
                                       'The skin has: %s' % (', '.join(missing), missing[0], ', '.join(sorted(joints)[:80])))
    if 'spine' not in found:
        up = set(chains[found['thigh_l']]) & set(chains[found['thigh_r']])
        arms = [a for a in ('upper_arm_l', 'upper_arm_r') if a in found]
        shared = [j for j in chains[found[arms[0]]] if j not in up and all(j in chains[found[a]] for a in arms)] if arms else []
        if shared:
            found['spine'] = shared[-1]  # the lowest joint that carries both arms and no leg
    for side in 'lr':
        for upper, lower in (('thigh_', 'shin_'), ('upper_arm_', 'forearm_')):
            if lower + side in found and upper + side in found and found[upper + side] not in chains[found[lower + side]]:
                raise CompareRefused('joints', '%s (%s) is not below %s (%s); name both in joints'
                                     % (found[lower + side], lower + side, found[upper + side], upper + side))
    return dict((r, found[r]) for r in ROLES if r in found)


def above(read, name):
    """Names of the joints above one, the nearest first."""
    out, by_node, node = [], dict((j['node'], n) for n, j in read['joints'].items()), read['joints'][name]['node']
    while node in read['parents']:
        node = read['parents'][node]
        if node in by_node:
            out.append(by_node[node])
    return out


# ---- poses -----------------------------------------------------------------------------------------------------

def _turn(axis, degrees):
    """Column-major 4x4 rotation about a unit axis."""
    x, y, z = axis
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    t = 1. - c
    return (t * x * x + c, t * x * y + s * z, t * x * z - s * y, 0., t * x * y - s * z, t * y * y + c, t * y * z + s * x, 0.,
            t * x * z + s * y, t * y * z - s * x, t * z * z + c, 0., 0., 0., 0., 1.)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    size = math.sqrt(sum(c * c for c in v))
    return tuple(c / size for c in v) if size > 1e-9 else None


def _aim(a, b, spare):
    """The shortest rotation that takes direction a to b (about spare when they are opposite)."""
    dot = max(-1., min(1., sum(p * q for p, q in zip(a, b))))
    axis = _unit(_cross(a, b))
    return _turn(axis or spare, math.degrees(math.acos(dot)))


def _angles(keys, t):
    def pair(pose, name):
        value = pose.get(name, 12 if name == 'out' else 0)
        return value if isinstance(value, tuple) else (value, value)
    names = ('hip', 'knee', 'arm', 'out', 'elbow', 'lean', 'twist')
    for (t0, a), (t1, b) in zip(keys, keys[1:]):
        if t <= t1:
            s = max(0., (t - t0) / (t1 - t0))
            s = .5 - .5 * math.cos(math.pi * s)
            return dict((n, tuple(p + s * (q - p) for p, q in zip(pair(a, n), pair(b, n)))) for n in names)
    return dict((n, pair(keys[-1][1], n)) for n in names)


def sample(read, name, parts, fps, angles=None, seconds=None):
    """(times, [{joint: world}]) of one ready motion; parts from roles().  With angles, a function of the time that gives what
    _angles gives, and seconds the caller brings a motion of its own."""
    joints = read['joints']
    head = lambda role: joints[parts[role]]['world'][12:15]
    left = [p - q for p, q in zip(head('thigh_l'), head('thigh_r'))]
    left = _unit((left[0], 0., left[2]))
    if left is None:
        raise CompareRefused('joints', 'thigh_l and thigh_r lie above each other, so left and front are not known (Y must be up)')
    up = (0., 1., 0.)
    keys = MOTIONS[name] if angles is None else [(seconds, {})]
    count = int(round(keys[-1][0] * fps)) + 1
    times, frames = [], []
    for k in range(count):
        t = min(k / fps, keys[-1][0])
        angle = _angles(keys, t) if angles is None else angles(t)
        turns = {}
        if 'spine' in parts:
            turns[parts['spine']] = multiply(_turn(left, angle['lean'][0]), _turn(up, angle['twist'][0]))
        for n, side in enumerate('lr'):
            turns[parts['thigh_' + side]] = _turn(left, -angle['hip'][n])
            turns[parts['shin_' + side]] = _turn(left, angle['knee'][n])
            if 'upper_arm_' + side in parts and 'forearm_' + side in parts:
                rest = _unit([q - p for p, q in zip(head('upper_arm_' + side), head('forearm_' + side))])
                if rest is None:
                    continue
                out, sign = math.radians(angle['out'][n]), 1. if side == 'l' else -1.
                hang = (sign * math.sin(out) * left[0], -math.cos(out), sign * math.sin(out) * left[2])
                aim = _aim(rest, hang, _cross(left, up))
                turns[parts['upper_arm_' + side]] = multiply(_turn(left, -angle['arm'][n]), aim)
                # the elbow bends about the left axis of the hanging arm: carried back to the rest pose
                back = tuple(aim[4 * r + c] for c in range(4) for r in range(4))
                turns[parts['forearm_' + side]] = multiply(back, multiply(_turn(left, -angle['elbow'][n]), aim))
        times.append(t)
        frames.append(_posed(read, turns))
    return times, frames


def _posed(read, turns):
    """{joint: world}: joints turned about their heads in the world axes of the rest pose, then carried by the joints above."""
    by_node = dict((read['joints'][j]['node'], m) for j, m in turns.items())
    moves = {None: IDENTITY}

    def move(i):
        if i not in moves:
            m = move(read['parents'].get(i))
            if i in by_node:
                turn, head = by_node[i], read['worlds'][i][12:15]
                shift = tuple(h - sum(turn[4 * c + r] * head[c] for c in range(3)) for r, h in enumerate(head))
                m = multiply(m, turn[:12] + shift + (1.,))
            moves[i] = m
        return moves[i]
    return dict((name, multiply(move(joint['node']), joint['world'])) for name, joint in read['joints'].items())
