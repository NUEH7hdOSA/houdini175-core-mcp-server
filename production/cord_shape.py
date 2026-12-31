"""Where the middle line of a cord, ribbon or braid runs in a mesh, how thick it is, and which bone each vertex follows.  No Houdini.

The line is found from the distance along the surface: from one end of a long thin piece all vertices at the same distance
lie around one place of its middle.  The strands of a braid are taken as one cord by also stepping from strand to strand.
Python 3 (parent), no numpy.
"""
import heapq
import math

STATIONS = 48
ROUNDS = 5
ENDS = 8                # places of either end from which distances are taken
THIN = 3.               # a piece longer than this many times its width is a cord
FLAT = 2.5              # wider than this many times its thickness: a ribbon, which lies flat on the body
LEAST = .0005           # m: a ribbon without thickness


def welded(points, triangles):
    """(places, triangles by place, place of every vertex)"""
    number, places, of = {}, [], []
    for p in points:
        key = tuple(round(v * 1e5) for v in p)
        if key not in number:
            number[key] = len(places)
            places.append(tuple(p))
        of.append(number[key])
    faces = [tuple(of[v] for v in t) for t in triangles]
    return places, [t for t in faces if len(set(t)) == 3], of


def pieces(count, triangles):
    """The connected pieces, each a sorted list of places; the piece with the lowest place first."""
    up = list(range(count))

    def top(k):
        while up[k] != k:
            up[k] = up[up[k]]
            k = up[k]
        return k
    used = set()
    for t in triangles:
        used.update(t)
        a = top(t[0])
        for v in t[1:]:
            b = top(v)
            if a != b:
                a, b = min(a, b), max(a, b)
                up[b] = a
    out = {}
    for k in sorted(used):
        out.setdefault(top(k), []).append(k)
    return [out[k] for k in sorted(out)]


def _links(places, triangles, members, together):
    """{place: {place: distance}} along the edges; with together also from piece to piece where they lie side by side."""
    inside, near, length, edges = set(members), dict((k, {}) for k in members), 0., 0
    for t in triangles:
        if t[0] in inside:
            for a, b in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0])):
                d = math.dist(places[a], places[b])
                near[a][b] = near[b][a] = d
                length, edges = length + d, edges + 1
    if not together:
        return near
    own = pieces(len(places), [t for t in triangles if t[0] in inside])
    piece = dict((k, n) for n, row in enumerate(own) for k in row)
    reach = length / max(edges, 1)
    for _ in range(6):                      # wider until every piece is reached
        grid = {}
        for k in members:
            grid.setdefault(tuple(math.floor(v / reach) for v in places[k]), []).append(k)
        met = list(range(len(own)))
        for k in members:
            x, y, z = (math.floor(v / reach) for v in places[k])
            for a in (x - 1, x, x + 1):
                for b in (y - 1, y, y + 1):
                    for c in (z - 1, z, z + 1):
                        for o in grid.get((a, b, c), ()):
                            if piece[o] > piece[k]:
                                d = math.dist(places[k], places[o])
                                if d <= reach:
                                    near[k][o] = near[o][k] = d
                                    one, other = met[piece[k]], met[piece[o]]
                                    if one != other:
                                        met = [one if m == other else m for m in met]
        if len(set(met)) == 1:
            return near
        reach *= 1.6
    return None


def _distances(near, start):
    found, queue = {start: 0.}, [(0., start)]
    while queue:
        d, k = heapq.heappop(queue)
        if d > found[k]:
            continue
        for o, step in near[k].items():
            if d + step < found.get(o, math.inf):
                found[o] = d + step
                heapq.heappush(queue, (d + step, o))
    return found


def _smooth(points, along, count, wide):
    """count places along the line: at each one a straight line is laid through the points around it."""
    low, high = min(along), max(along)
    rows = sorted(zip(along, points))
    out = []
    for n in range(count):
        t = low + (high - low) * n / (count - 1)
        reach = wide
        while True:
            some = [(1. - abs(a - t) / reach, a - t, p) for a, p in rows if abs(a - t) < reach]
            if len(some) >= 3 and max(d for _, d, _ in some) - min(d for _, d, _ in some) > .3 * reach:
                break
            reach *= 1.5
        w = sum(s for s, _, _ in some)
        m = sum(s * d for s, d, _ in some) / w
        spread = sum(s * (d - m) ** 2 for s, d, _ in some)
        place = []
        for k in range(3):
            c = sum(s * p[k] for s, _, p in some) / w
            slope = sum(s * (d - m) * (p[k] - c) for s, d, p in some) / spread if spread > 1e-18 else 0.
            place.append(c - slope * m)
        out.append(tuple(place))
    return out


class Line(object):
    """A line through places, measured from its start; projecting continues past its ends."""

    def __init__(self, places):
        self.places, self.at = places, [0.]
        for a, b in zip(places, places[1:]):
            self.at.append(self.at[-1] + math.dist(a, b))
        self.length = self.at[-1]

    def along(self, p, low=-math.inf, high=math.inf):
        """(distance along the line, distance from it), looked for between two distances along it."""
        best, last = None, len(self.places) - 2
        for k in range(last + 1):
            if self.at[k + 1] < low or self.at[k] > high:
                continue
            a, b = self.places[k], self.places[k + 1]
            d = [y - x for x, y in zip(a, b)]
            size = sum(v * v for v in d)
            t = sum((x - y) * v for x, y, v in zip(p, a, d)) / (size or 1.)
            t = min(t, 1.) if k < last else t
            t = max(t, 0.) if k else t
            far = math.sqrt(sum((x - y - t * v) ** 2 for x, y, v in zip(p, a, d)))
            if best is None or far < best[1]:
                best = self.at[k] + t * math.sqrt(size), far
        return best

    def place(self, s):
        k = next((k for k in range(len(self.at) - 2) if s < self.at[k + 1]), len(self.at) - 2)
        t = (s - self.at[k]) / ((self.at[k + 1] - self.at[k]) or 1.)
        return tuple(a + t * (b - a) for a, b in zip(self.places[k], self.places[k + 1]))


def _line(points, along):
    """A line through points whose order along it is roughly known, and their places along it."""
    for _ in range(ROUNDS):
        low, total = min(along), max(along) - min(along)
        line = Line(_smooth(points, along, STATIONS, max(total / 12., 1e-6)))
        slack, scale = max(total / 6., 1e-6), line.length / (total or 1.)
        along = [line.along(p, (a - low) * scale - slack, (a - low) * scale + slack)[0] for p, a in zip(points, along)]
    return line, along


def _thin(points, along):
    """Whether a piece is long and thin at all: the middles of four slices against how wide the slices are."""
    total, slices = max(along) or 1., {}
    for a, p in zip(along, points):
        slices.setdefault(min(3, int(4 * a / total)), []).append(p)
    rows = [slices[k] for k in sorted(slices)]
    middles = [[sum(p[n] for p in row) / len(row) for n in range(3)] for row in rows]
    wide = 2 * sorted(math.dist(p, m) for row, m in zip(rows, middles) for p in row)[len(points) // 2]
    return sum(math.dist(a, b) for a, b in zip(middles, middles[1:])) * 4 / 3 > THIN * wide


def middle(places, triangles, members, together, root):
    """(Line from the root to the tip, {place: distance along it}, width) of one piece, or None when it is not longer than THIN times its width.
    root: a place near the end that is held, or None for the higher end."""
    near = _links(places, triangles, members, together)
    if near is None or len(members) < 6:
        return None
    first = _distances(near, members[0])
    one = max(sorted(first), key=first.get)
    from_one = _distances(near, one)
    if len(from_one) != len(members):
        return None
    other = max(sorted(from_one), key=from_one.get)
    held = (lambda k: math.dist(places[k], root)) if root else (lambda k: -places[k][1])
    from_other = _distances(near, other)
    if held(other) < held(one):
        from_one, from_other = from_other, from_one
    points = [places[k] for k in members]
    if not _thin(points, [from_one[k] for k in members]):
        return None
    line, along = _line(points, [from_one[k] for k in members])
    wide = 2 * sorted(math.dist(p, line.place(min(max(a, 0.), line.length))) for p, a in zip(points, along))[int(.9 * (len(points) - 1))]
    # the distance from one corner of an end runs slantwise over it: take the mean over many places of either end
    fields = []
    for field in (from_one, from_other):
        end = [k for k in members if field[k] <= 1.2 * wide]
        starts = end[::max(1, len(end) // ENDS)][:2 * ENDS]
        some = [_distances(near, k) for k in starts]
        fields.append([sum(f[k] for f in some) / len(some) for k in members])
    line, along = _line(points, [(a - b) / 2 for a, b in zip(*fields)])
    cut = min(1.2 * wide, line.length / 4)         # an end has no more places on its far side to hold the line in the middle: go straight on there
    core = [line.place(cut + (line.length - 2 * cut) * n / (STATIONS - 1)) for n in range(STATIONS)]
    reach = max(1, round(cut / (line.length - 2 * cut) * STATIONS))
    for here, there, at in ((core[0], core[reach], 0), (core[-1], core[-1 - reach], STATIONS + 1)):
        core.insert(at, tuple(2 * a - b for a, b in zip(here, there)))
    line = Line(core)
    along = [line.along(p, a - cut - 2 * wide, a + 2 * wide)[0] for p, a in zip(points, along)]
    start, end = min(along), max(along)
    line = Line([line.place(start + (end - start) * n / (STATIONS - 1)) for n in range(STATIONS)])
    along = [a - start for a in along]
    off = sorted(math.dist(p, line.place(min(max(a, 0.), line.length))) for p, a in zip(points, along))
    return line, dict(zip(members, along)), 2 * off[int(.9 * (len(off) - 1))]


def thickness(places, along, line, count):
    """([radius at each of count + 1 places], sides): half the width, and sides None; for a flat ribbon half its thickness, and sides
    the way from the middle to its edge at each place."""
    rows = [[] for _ in range(count + 1)]
    for k, a in along.items():
        rows[min(count, max(0, round(a / line.length * count)))].append((a, places[k]))
    widths = []
    for n, row in enumerate(rows):
        if len(row) < 3:
            widths.append(None)
            continue
        s = line.length * n / count
        a, b = line.place(max(0., s - line.length / count / 2)), line.place(min(line.length, s + line.length / count / 2))
        way = [q - p for p, q in zip(a, b)]
        size = math.sqrt(sum(v * v for v in way)) or 1.
        way = [v / size for v in way]
        across = []
        for d, p in row:
            c = [x - y for x, y in zip(p, line.place(min(max(d, 0.), line.length)))]
            f = sum(x * y for x, y in zip(c, way))
            across.append([x - f * y for x, y in zip(c, way)])
        far = max(across, key=lambda c: sum(v * v for v in c))
        big = math.sqrt(sum(v * v for v in far))
        if big < 1e-9:
            widths.append((LEAST, LEAST, (0., 0., 0.)))
            continue
        side = [v / big for v in far]
        up = [way[1] * side[2] - way[2] * side[1], way[2] * side[0] - way[0] * side[2], way[0] * side[1] - way[1] * side[0]]
        widths.append((big, max(max(abs(sum(x * y for x, y in zip(c, up))) for c in across), LEAST), far))
    known = [k for k, w in enumerate(widths) if w]
    if not known:
        return None
    widths = [w or widths[min(known, key=lambda k: abs(k - n))] for n, w in enumerate(widths)]
    middle_one = sorted(w[0] / w[1] for w in widths)[len(widths) // 2]
    if middle_one > FLAT:
        return [w[1] for w in widths], [tuple(w[2]) for w in widths]
    return [w[0] for w in widths], None


def shares(along, length, links):
    """[(bone, share)] of a vertex; bone -1 is the joint the cord hangs from.  Each bone takes over softly around its head."""
    s = min(max(along / length * links, 0.), links - 1e-6)
    k = int(s)
    t = s - k
    if t < .5:
        pair = ((k - 1, .5 - t), (k, .5 + t))
    else:
        pair = ((k, 1.5 - t), (min(k + 1, links - 1), t - .5))
    out = {}
    for bone, share in pair:
        if share > 1e-6:
            out[bone] = out.get(bone, 0.) + share
    return sorted(out.items())
