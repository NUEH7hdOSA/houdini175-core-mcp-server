"""What clothes_check does beside its look at vertices: openings of a garment, faces that cross, distances, and only the part that changed.

  openings  faces that only close a hole of a garment (the disc over a neck, a sleeve or a hem).  The body goes through them rightly, so
            the garment is judged without them; where one is missing the cloth has a hem.
  measure   at every time the faces of garment and body that go through each other, against those that do so at rest, and the smallest
            distance between them.  This finds what lies between two vertices.
  since     an earlier version of the file: only what differs from it is looked at again.
Python 3 (parent).
"""
import math

import compare_skinned as cs
from compare_skinned import CompareRefused
from crossing_places import Region, changes, crossed, places

MAX_OPENINGS = 16
MAX_LISTED = 24
MAX_FACES = 200          # faces of one place whose depth is measured
SAMPLES = [(i / 4., k / 4., (4 - i - k) / 4.) for i in range(5) for k in range(5 - i)]


# ---- request --------------------------------------------------------------------------------------------------------

def openings_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_OPENINGS, 'description': 'faces that only close a hole the body goes through (neck, sleeve, hem): they are not judged', 'items': {
        'type': 'object', 'minProperties': 2, 'required': ['name'], 'additionalProperties': False, 'properties': {
            'name': {'type': 'string', 'minLength': 1, 'maxLength': 48},
            'materials': {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 32, 'description': 'the faces with these materials'},
            'box': {'type': 'object', 'required': ['low', 'high'], 'additionalProperties': False, 'properties': {'low': vec, 'high': vec}, 'description': 'faces that lie in it whole at rest (metres)'},
            'faces': {'type': 'array', 'minItems': 1, 'maxItems': 2000, 'description': 'ranges [first, last] of triangle numbers of the mesh',
                      'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}}}}}


def measure_schema():
    number = lambda text: {'type': 'number', 'minimum': 0, 'maximum': 1, 'description': text}
    return {'type': 'object', 'additionalProperties': False, 'description': 'also measure faces that cross and distances at every time; {} takes the defaults', 'properties': {
        'touch': number('metres a face may stick through and still only touch; default a tenth of tolerance'),
        'deeper': number('metres a crossing that is there at rest may get deeper; default tolerance')}}


def openings(value, where):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_OPENINGS:
        raise CompareRefused(where, 'needs 1 to %d openings' % MAX_OPENINGS)
    names = set()
    for n, item in enumerate(value):
        here = '%s[%d]' % (where, n)
        if not isinstance(item, dict) or set(item) - {'name', 'materials', 'box', 'faces'} or 'name' not in item or len(item) < 2:
            raise CompareRefused(here, 'needs a name and materials, box or faces')
        if not isinstance(item['name'], str) or not 1 <= len(item['name']) <= 48 or item['name'] in names:
            raise CompareRefused(here + '.name', 'needs a name of its own')
        names.add(item['name'])
        if 'materials' in item and (not isinstance(item['materials'], list) or not 1 <= len(item['materials']) <= 32 or not all(isinstance(m, str) for m in item['materials'])):
            raise CompareRefused(here + '.materials', 'needs 1 to 32 material names')
        if 'box' in item:
            box = item['box']
            if not isinstance(box, dict) or set(box) != {'low', 'high'} or not all(
                    isinstance(v, list) and len(v) == 3 and all(type(c) in (int, float) and math.isfinite(c) for c in v) for v in box.values()) or not all(a < b for a, b in zip(box['low'], box['high'])):
                raise CompareRefused(here + '.box', 'needs low and high, low below high on every axis')
        if 'faces' in item and (not isinstance(item['faces'], list) or not 1 <= len(item['faces']) <= 2000 or not all(
                isinstance(r, list) and len(r) == 2 and all(type(v) is int and v >= 0 for v in r) and r[0] <= r[1] for r in item['faces'])):
            raise CompareRefused(here + '.faces', 'needs ranges [first, last] of face numbers')
    return value


def measure(value, tolerance):
    if not isinstance(value, dict) or set(value) - {'touch', 'deeper'}:
        raise CompareRefused('measure', 'takes touch and deeper, both optional')
    return {'touch': cs._number(value.get('touch'), 0, 1, .1 * tolerance, 'measure.touch'), 'deeper': cs._number(value.get('deeper'), 0, 1, tolerance, 'measure.deeper')}


# ---- openings -------------------------------------------------------------------------------------------------------

def closing_faces(read, item, groups, where):
    """{name: set of triangle numbers of the mesh}; groups: those of clothes_check._primitives that belong to the garment."""
    out, mesh, taken = {}, read['meshes'][item['mesh']], set()
    flat = mesh.get('triangles', [])
    rest = None
    for n, opening in enumerate(item.get('openings') or ()):
        here = '%s.openings[%d]' % (where, n)
        if 'materials' in opening:
            lost = [m for m in opening['materials'] if m not in [g[1] for g in groups]]
            if lost:
                raise CompareRefused(here + '.materials', 'the garment has no material %s; it has: %s' % (lost[0], ', '.join(sorted(set(str(g[1]) for g in groups)))))
        faces = set(f for g in groups if 'materials' not in opening or g[1] in opening['materials'] for f in range(g[4], g[4] + g[5]))
        if 'faces' in opening:
            faces = set(f for first, last in opening['faces'] for f in range(first, min(last, len(flat) // 3) + 1) if f in faces)
        if 'box' in opening:
            if rest is None:
                values = cs._skinned(mesh, read['joints'])
                rest = [values[k:k + 3] for k in range(0, len(values), 3)]
            low, high = opening['box']['low'], opening['box']['high']
            faces = set(f for f in faces if all(a <= c <= b for v in flat[3 * f:3 * f + 3] for a, c, b in zip(low, rest[v], high)))
        if not faces:
            raise CompareRefused(here, 'no faces of the garment are there')
        if faces & taken:
            raise CompareRefused(here, 'shares faces with an opening before it')
        taken |= faces
        out[opening['name']] = faces
    if len(taken) == sum(g[5] for g in groups):
        raise CompareRefused(where + '.openings', 'take in the whole garment')
    return out


# ---- only what changed ----------------------------------------------------------------------------------------------

def _joints_differ(old, new):
    if set(old['joints']) != set(new['joints']):
        return True
    return any(old['joints'][n]['parent'] != j['parent'] or max(abs(a - b) for key in ('world', 'inverse_bind') for a, b in zip(old['joints'][n][key], j[key])) > 1e-6 for n, j in new['joints'].items())


def _changed(old, new, name):
    """Vertices of a mesh that differ from the old file, or None when all count: other faces, other vertices or a new mesh."""
    one, two = old['meshes'].get(name), new['meshes'][name]
    if one is None or one['skinned'] != two['skinned'] or len(one['P']) != len(two['P']) or one.get('triangles') != two.get('triangles') or one['world'] != two['world']:
        return None
    if one['P'] == two['P'] and one['influences'] == two['influences']:
        return set()
    return set(v for v in range(len(two['P']) // 3) if one['P'][3 * v:3 * v + 3] != two['P'][3 * v:3 * v + 3] or two['skinned'] and one['influences'][v] != two['influences'][v])


def _animations(read):
    from mesh_deform import _kept_of
    return _kept_of(read)['animations']


def narrow(old, read, body, clothes, spec):
    """Leaves in every garment only what has to be looked at again; [what that is]."""
    whole = 'the skeleton differs' if _joints_differ(old, read) else None
    if whole is None and any(m['kind'] == 'glb' and 'from' not in m for m in spec['motions']) and _animations(old) != _animations(read):
        whole = 'the animations of the file differ'
    differ = {}
    for name in set(body.names) | set(g.item['mesh'] for g in clothes):
        differ[name] = _changed(old, read, name)
    if whole is None and any(differ[name] is None for name in body.names):
        whole = 'the body has other faces'
    skin = [] if whole else [body.rest[v] for v in body.used if body.origin[v][1] in differ[body.origin[v][0]]]
    reach, cells = spec['reach'], {}
    for p in skin:
        cells.setdefault(tuple(math.floor(c / reach) for c in p), []).append(p)

    def beside(p):
        x, y, z = (math.floor(c / reach) for c in p)
        return any(math.dist(p, q) <= reach for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) for q in cells.get((x + a, y + b, z + c), ()))
    out = []
    for garment in clothes:
        name = garment.item['mesh']
        row = {'mesh': name, 'of': len(garment.used)}
        if whole or differ[name] is None:
            row.update(vertices=len(garment.used), all_because=whole or 'the garment has other faces or is new')
            garment.again = None
        else:
            weld = garment.surface.weld
            own = set(weld[v] for v in garment.used if garment.origin[v][1] in differ[name])
            again = set(own)
            for t in garment.surface.triangles:         # a face moves with each of its corners
                corners = [weld[v] for v in t]
                if any(c in own for c in corners):
                    again.update(corners)
            if cells:
                again.update(weld[v] for v in garment.used if beside(garment.rest[v]))
            garment.again = set(v for v in garment.used if weld[v] in again)
            garment.watched = [m for m in garment.watched if m[0] in garment.again]
            touched = set(t for t, corners in enumerate(garment.surface.triangles) if any(v in garment.again for v in corners))
            garment.covered = dict((v, held) for v, held in garment.covered.items() if any(t in touched for t in held[0]))
            row.update(vertices=len(garment.again), changed=sum(garment.origin[v][1] in differ[name] for v in garment.used))
        out.append(row)
    return out


# ---- faces and distances --------------------------------------------------------------------------------------------

class Measure(object):
    """One garment against the body, both in one list of points."""

    def __init__(self, body, garment, spec):
        import clothes_check as cc
        self.body, self.garment, self.spec, self.shift = body, garment, spec, len(garment.rows)
        rest = garment.rest + body.rest
        triangles = [tuple(t) for t in garment.surface.triangles] + [tuple(v + self.shift for v in t) for t in body.surface.triangles]
        count = len(garment.surface.triangles)
        own = [t for t in range(count) if garment.again is None or any(v in garment.again for v in triangles[t])]
        self.idle = not own
        self.rows, self.worst, self.first, self.smallest, self.near, self.hints = [], None, None, None, {}, {}
        self.openings = []
        if self.idle:
            return
        under = Region(rest, triangles, list(range(count, len(triangles))))
        self.a, self.b, self.count = Region(rest, triangles, own), under, count
        self.before = self._places(rest)
        for name, faces in garment.closing.items():
            flat = garment.read['meshes'][garment.item['mesh']]['triangles']
            corners = sorted(set(v for f in faces for v in flat[3 * f:3 * f + 3]))
            mesh, number = garment.read['meshes'][garment.item['mesh']], dict((v, k) for k, v in enumerate(corners))
            carrier = None if mesh['skinned'] else garment.rows[0][1][0]
            rows = [(tuple(mesh['P'][3 * v:3 * v + 3]), garment._pairs(mesh, garment.item['mesh'], v, carrier)) for v in corners]
            still = cc.rest_matrices(garment.read)
            P = [cc._place(p, pairs, still) for p, pairs in rows]
            joined = [tuple(number[v] for v in flat[3 * f:3 * f + 3]) for f in sorted(faces)] + [tuple(v + len(P) for v in tri) for tri in body.surface.triangles]
            P += body.rest
            self.openings.append({'name': name, 'faces': len(faces), 'body_goes_through_at_times': 0, 'rows': rows, 'a': Region(P, joined, list(range(len(faces)))),
                                  'b': Region(P, joined, list(range(len(faces), len(joined))))})

    def _places(self, P):
        """Places whose depth is how far the cloth lies under the skin there: large faces reach farther through each other than that."""
        found, cuts = crossed(P, self.a, self.b, self.spec['measure']['touch'])
        out = []
        for place in places(P, self.a, self.b, found, cuts) if found else ():
            faces = sorted(set(p[0] for p in place.pairs))
            place.depth = max(self._under(P, t) for t in faces[::-(-len(faces) // MAX_FACES)])
            if place.depth > self.spec['measure']['touch']:
                out.append(place)
        return out

    def _under(self, P, t):
        corners, deep = [P[v] for v in self.garment.surface.triangles[t]], 0.
        for shares in SAMPLES:
            got = self.body.surface.nearest([sum(s * c[k] for s, c in zip(shares, corners)) for k in range(3)], self.spec['reach'])
            if got and got[3] < 0:
                deep = max(deep, got[0])
        return deep

    def look(self, label, t, matrices, place):
        garment, body, spec = self.garment, self.body, self.spec
        posed, skin = garment.pose(matrices), body.surface.P
        now = self._places(posed + skin)
        new = deeper = 0
        deepest, faces = None, (set(), set())
        for was, there in changes(self.a, self.b, self.before, now) if self.before or now else ():
            if not there:
                continue
            worst = max(there, key=lambda p: p.depth)
            old = max([p.depth for p in was], default=None)
            if old is None:
                new += 1
            elif worst.depth - old > spec['measure']['deeper']:
                deeper += 1
            else:
                continue
            for one in there:
                for k in (0, 1):
                    faces[k].update(p[k] for p in one.pairs)
            if deepest is None or worst.depth > deepest.depth:
                deepest = worst
        if deepest:
            row = {'motion': label, 'time': round(t, 4), 'new': new, 'deeper': deeper, 'deepest': round(deepest.depth, 6), 'crossing_faces': [len(f) for f in faces]}
            self.first = self.first or row
            self.rows.append(row)
            if self.worst is None or deepest.depth > self.worst['depth']:
                one, two = deepest.pairs[len(deepest.pairs) // 2]
                corner = garment.surface.triangles[one][0]
                self.worst = {'depth': round(deepest.depth, 6), 'motion': label, 'time': round(t, 4), 'crossing_faces': row['crossing_faces'], 'at': [round(c, 5) for c in deepest.at],
                              'rest_position': [round(c, 4) for c in garment.rest[corner]], 'follows': max(garment.rows[corner][1], key=lambda p: p[1])[0],
                              'faces': [list(garment.faces[garment.surface.kept[one]]), list(body.faces[body.surface.kept[two - self.count]])]}
                if isinstance(self.worst['follows'], tuple):
                    self.worst['follows'] = self.worst['follows'][1]
        for members in garment.watched:
            v = members[0]
            if v in garment.open:
                continue
            got = body.surface.nearest(posed[v], spec['reach'], self.hints.get(v))
            self.hints[v] = got[1] if got else None
            if got is None or got[3] == 0:
                continue
            way = got[0] * got[3]
            if way < self.near.get(label, math.inf):
                self.near[label] = way
            if self.smallest is None or way < self.smallest['distance']:
                self.smallest = {'distance': way, 'motion': label, 'time': round(t, 4), 'vertex': garment.origin[v][1], 'rest_position': [round(c, 4) for c in garment.rest[v]]}
        for opening in self.openings:
            P = [place(p, pairs, matrices) for p, pairs in opening['rows']]
            found, _ = crossed(P + skin, opening['a'], opening['b'], spec['measure']['touch'])
            opening['body_goes_through_at_times'] += bool(found)

    def report(self):
        if self.idle:
            return {'mesh': self.garment.item['mesh'], 'ok': True, 'nothing_changed_here': True}
        out = {'mesh': self.garment.item['mesh'], 'ok': not self.rows, 'crossing_places_at_rest': len(self.before), 'times_with_new_or_deeper': len(self.rows)}
        if self.worst:
            out['worst'], out['first'] = self.worst, self.first
            out['times'] = sorted(self.rows, key=lambda r: -r['deepest'])[:MAX_LISTED]
        if self.smallest:
            out['smallest_distance'] = dict(self.smallest, distance=round(self.smallest['distance'], 6))
            out['smallest_by_motion'] = dict((m, round(d, 6)) for m, d in self.near.items())
        if self.openings:
            out['openings'] = [dict((k, o[k]) for k in ('name', 'faces', 'body_goes_through_at_times')) for o in self.openings]
        return out


def measured(read, body, clothes, times, spec, late):
    """([report of each garment], times that were not measured); late() is true when the time is up."""
    import clothes_check as cc
    cell = max(1.5 * body.surface.edge, spec['reach'] / 6.)
    body.surface.place(body.rest, cell)
    rows, left = [Measure(body, g, spec) for g in clothes], 0
    for n, (label, t, worlds) in enumerate(times):
        if late():
            left = len(times) - n
            break
        matrices = cc._Matrices(read, worlds)
        body.surface.place(body.pose(matrices), cell)
        for row in rows:
            if not row.idle:
                row.look(label, t, matrices, cc._place)
    return [row.report() for row in rows], left
