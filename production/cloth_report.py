"""What sim_cloth and sim_solver report about the end shape: pins, edge lengths, motion, contacts, proxy and seams.

Plain Python on lists of positions and faces (2.7 and 3, no Houdini imports); sim_build reads them from the cooked nodes
and the parent checks the finished report with valid_report().
"""
import math

from cloth_vex import FREE, FULL

BINS = 10
MAX_PARTS_LISTED = 64
SETTLED_SPEED = .05   # m/s: the fastest point of the last frame at most this fast counts as settled
FPS = 24.
PIN_KEYS = ('fixed', 'partial', 'free', 'strength_histogram', 'fixed_max_move', 'partial_max_move', 'partial_mean_move')
EDGE_KEYS = ('count', 'max_stretch', 'max_shrink', 'mean_change', 'over_5_percent')
MOTION_KEYS = ('frames', 'max_speed', 'mean_speed', 'settled', 'free_points')
CONTACT_KEYS = ('collider_points', 'ground_points', 'points_inside', 'crossings', 'min_gap')
SEAM_KEYS = ('parts', 'pairs', 'max_gap', 'mean_gap', 'opened')
PROXY_KEYS = ('points', 'max_offset', 'parts', 'parts_truncated')
REPORT_KEYS = ('pins', 'edges', 'motion', 'contacts', 'seams', 'proxy', 'warnings')
TORN = .5   # an edge half as long again as at rest: the shape is most likely broken
SECOND_KEYS = ('setup', 'solve', 'reload')


def _far(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _r(value):
    return round(float(value), 6)


def triples(flat):
    return [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]


def pins(strengths, start, end):
    """Counts and the strength distribution; bins are tenths of the strength, 1 in the last one."""
    fixed = [i for i, s in enumerate(strengths) if s >= FULL]
    partial = [i for i, s in enumerate(strengths) if FREE < s < FULL]
    bins = [0] * BINS
    for s in strengths:
        bins[max(0, min(BINS - 1, int(s * BINS)))] += 1
    move = lambda chosen: [_far(start[i], end[i]) for i in chosen]
    soft = move(partial)
    return {'fixed': len(fixed), 'partial': len(partial), 'free': len(strengths) - len(fixed) - len(partial),
            'strength_histogram': bins, 'fixed_max_move': _r(max(move(fixed) or [0])),
            'partial_max_move': _r(max(soft or [0])), 'partial_mean_move': _r(sum(soft) / len(soft) if soft else 0)}


def edge_pairs(faces):
    pairs = set()
    for face in faces:
        for a, b in zip(face, face[1:] + face[:1]):
            if a != b:
                pairs.add((min(a, b), max(a, b)))
    return pairs


def edges(faces, rest, end):
    """Relative length changes against the rest shape: .05 is 5 % longer."""
    changes = []
    for a, b in edge_pairs(faces):
        length = _far(rest[a], rest[b])
        if length > 1e-9:
            changes.append(_far(end[a], end[b]) / length - 1)
    return {'count': len(changes), 'max_stretch': _r(max([0] + changes)), 'max_shrink': _r(max([0] + [-c for c in changes])),
            'mean_change': _r(sum(abs(c) for c in changes) / len(changes) if changes else 0),
            'over_5_percent': _r(sum(1 for c in changes if abs(c) > .05) / float(len(changes)) if changes else 0)}


def motion(shapes, strengths=None):
    """shapes: [(frame, positions)] of consecutive frames up to the end frame; speeds in m/s at 24 fps of the points that
    are not fixed (strengths: how strongly each point is held)."""
    free = [i for i in range(len(shapes[0][1])) if not strengths or strengths[i] < FULL]
    frames, fastest, mean = [], [], []
    for (_, before), (frame, after) in zip(shapes, shapes[1:]):
        speeds = [_far(before[i], after[i]) * FPS for i in free] or [0.]
        frames.append(frame)
        fastest.append(_r(max(speeds)))
        mean.append(_r(sum(speeds) / len(speeds)))
    return {'frames': frames, 'max_speed': fastest, 'mean_speed': mean, 'settled': fastest[-1] <= SETTLED_SPEED,
            'free_points': len(free)}


def part_of_points(count, faces):
    """The connected part of every point (parts numbered by their lowest point); -1 for points of no face."""
    parent = list(range(count))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    used = set()
    for face in faces:
        used.update(face)
        root = find(face[0])
        for other in face[1:]:
            a, b = find(other), root
            parent[max(a, b)] = min(a, b)
            root = min(a, b)
    numbers, out = {}, []
    for i in range(count):
        out.append(numbers.setdefault(find(i), len(numbers)) if i in used else -1)
    return out


def seam_pairs(parts, rest, distance):
    """Each point with its nearest point of another part within distance at rest."""
    cell = max(distance, 1e-6)
    grid = {}
    key = lambda p: tuple(int(math.floor(v / cell)) for v in p)
    for i, p in enumerate(rest):
        if parts[i] >= 0:
            grid.setdefault(key(p), []).append(i)
    pairs = set()
    for i, p in enumerate(rest):
        if parts[i] < 0:
            continue
        x, y, z = key(p)
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((x + dx, y + dy, z + dz), ()):
                        if parts[j] != parts[i]:
                            d = _far(p, rest[j])
                            if d <= distance and (best is None or (d, j) < best):
                                best = (d, j)
        if best:
            pairs.add((min(i, best[1]), max(i, best[1])))
    return pairs


def seams(parts, rest, end, distance, tolerance):
    """The gaps at the end between the points that touched another part at rest."""
    gaps = [_far(end[a], end[b]) for a, b in seam_pairs(parts, rest, distance)]
    return {'parts': max(parts) + 1 if parts else 0, 'pairs': len(gaps), 'max_gap': _r(max(gaps or [0])),
            'mean_gap': _r(sum(gaps) / len(gaps) if gaps else 0), 'opened': sum(1 for g in gaps if g > tolerance)}


def proxy(full_parts, proxy_ids, offsets):
    """Points of each part in the input cloth and in the proxy (proxy_ids: the input point of every proxy point)."""
    count = max(full_parts) + 1
    full, light = [0] * count, [0] * count
    for part in full_parts:
        if part >= 0:
            full[part] += 1
    for index in proxy_ids:
        if full_parts[index] >= 0:
            light[full_parts[index]] += 1
    return {'points': len(proxy_ids), 'max_offset': _r(max(offsets or [0])),
            'parts': [{'points': a, 'proxy_points': b} for a, b in zip(full, light)][:MAX_PARTS_LISTED],
            'parts_truncated': count > MAX_PARTS_LISTED}


def warnings(report):
    """What a reader should look at before using the shape, as fixed words."""
    contacts = report['contacts']
    return [word for word, found in (
        ('edge_stretched_over_50_percent', report['edges']['max_stretch'] > TORN),
        ('cuts_into_collider', bool(contacts['crossings'] or contacts['points_inside'])),
        ('seam_opened', report['seams']['opened'] > 0),
        ('still_moving', not report['motion']['settled'])) if found]


def _count(value):
    return type(value) is int and value >= 0


def _amount(value, low=0.):
    return type(value) in (int, float) and not math.isnan(value) and low <= value <= 1e6


def _keys(value, keys):
    return isinstance(value, dict) and set(value) == set(keys)


def valid_seconds(value):
    return _keys(value, SECOND_KEYS) and all(_amount(v) for v in value.values())


def valid_shared(value, frame):
    """The pins, edges, motion and contacts that sim_softbody (body_report.py) reports too."""
    pin, edge, move, contact = [value[k] for k in ('pins', 'edges', 'motion', 'contacts')]
    if not (_keys(pin, PIN_KEYS) and all(_count(pin[k]) for k in ('fixed', 'partial', 'free'))
            and isinstance(pin['strength_histogram'], list) and len(pin['strength_histogram']) == BINS
            and all(_count(v) for v in pin['strength_histogram'])
            and sum(pin['strength_histogram']) == pin['fixed'] + pin['partial'] + pin['free']
            and all(_amount(pin[k]) for k in PIN_KEYS[4:])):
        return False
    if not (_keys(edge, EDGE_KEYS) and _count(edge['count']) and all(_amount(edge[k]) for k in EDGE_KEYS[1:])):
        return False
    if not (_keys(move, MOTION_KEYS) and type(move['settled']) is bool and _count(move['free_points'])
            and move['free_points'] <= pin['partial'] + pin['free']
            and all(isinstance(move[k], list) for k in MOTION_KEYS[:3])
            and 1 <= len(move['frames']) == len(move['max_speed']) == len(move['mean_speed'])
            and all(type(f) is int for f in move['frames']) and move['frames'][-1] == frame
            and all(_amount(v) for v in move['max_speed'] + move['mean_speed'])):
        return False
    if not (_keys(contact, CONTACT_KEYS) and _count(contact['ground_points'])):
        return False
    against = [contact[k] for k in ('collider_points', 'points_inside', 'crossings')]
    if contact['min_gap'] is None:
        if against != [None] * 3:
            return False
    elif not (all(_count(v) for v in against) and _amount(contact['min_gap'], -1e6)):
        return False
    return True


def valid_report(value, frame):
    """The shape and the sanity of one node's cloth report."""
    if not _keys(value, REPORT_KEYS) or not valid_shared(value, frame):
        return False
    seam, light = value['seams'], value['proxy']
    if not (_keys(seam, SEAM_KEYS) and all(_count(seam[k]) for k in ('parts', 'pairs', 'opened'))
            and seam['opened'] <= seam['pairs'] and _amount(seam['max_gap']) and _amount(seam['mean_gap'])):
        return False
    if value['warnings'] != warnings(value):
        return False
    return light is None or (
        _keys(light, PROXY_KEYS) and _count(light['points']) and light['points'] > 0 and _amount(light['max_offset'])
        and type(light['parts_truncated']) is bool and isinstance(light['parts'], list)
        and 0 < len(light['parts']) <= MAX_PARTS_LISTED
        and all(_keys(p, ('points', 'proxy_points')) and _count(p['points']) and _count(p['proxy_points'])
                for p in light['parts']))
