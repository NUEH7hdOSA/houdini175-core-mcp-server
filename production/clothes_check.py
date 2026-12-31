"""clothes_check: do clothes and ornaments stay outside the body while the character moves, and can that be fixed?  No Houdini.

A skinned .glb is posed through motions (ready ones, animations, or sampled matrices) and at every time
  - each vertex of the clothes is looked up against the body: deeper than tolerance under its surface = inside_body,
  - each body vertex the clothes cover at rest is looked up against them: in front of them = body_showing.
With fix, the vertices that fail take over the weights of the body under them (only as much as needed, fading out around
them), body faces that still touch and that the clothes cover are taken out, and the new .glb is checked again from the
written file.  Skinning is linear blend, as in motion_check; morph targets are not applied.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import struct
import time as clock
import uuid

import clothes_exact as exact
import compare_skinned as cs
import motion_check as mc
import motion_presets as presets
from compare_skinned import CompareRefused
from glb_io import inverse, multiply
from surface_query import Surface, _normal, closest, crossings

MAX_MESHES = 8
MAX_MOTIONS = 8
MAX_TIMES = 240
MAX_WORK = 1500000  # (body + clothes vertices) x times
LOWER_FPS = (10., 8., 6.)
SEEN = .1  # a covered body vertex shows as soon as it is in front of the cloth, so far less than tolerance counts there
MEASURE_SECONDS = 200.  # no further time is measured after this: clients wait 300 s at most
FIX_SECONDS = 110.  # no new correction round is started after this
LEVELS = (.25, .5, .75, 1.)
ROUNDS = 4
KEYS = {'skin', 'body', 'clothes', 'motions', 'joints', 'fps', 'tolerance', 'cover', 'reach', 'fix', 'measure', 'since'}
FIX_KEYS = {'weights', 'hide', 'blend', 'margin', 'name'}
HIDE = ('touched', 'covered', 'none')
RECORD = 'CLOTHES.json'


# ---- request ---------------------------------------------------------------------------------------------------

def _meshes(value, where, flags=(), openings=False):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_MESHES:
        raise CompareRefused(where, 'needs 1 to %d meshes: names or {"mesh": name, "materials": [names]}' % MAX_MESHES)
    out = []
    for k, item in enumerate(value):
        here = '%s[%d]' % (where, k)
        item = {'mesh': item} if isinstance(item, str) else item
        if not isinstance(item, dict) or 'mesh' not in item or set(item) - {'mesh', 'materials'} - set(flags) - ({'openings'} if openings else set()):
            raise CompareRefused(here, 'needs a mesh name or {"mesh"} with optional %s' % ', '.join(('materials',) + tuple(flags) + (('openings',) if openings else ())))
        if not isinstance(item['mesh'], str) or not cs.MESH_NAME.match(item['mesh']):
            raise CompareRefused(here + '.mesh', 'needs the name of a mesh of the file')
        materials = item.get('materials')
        if materials is not None and (not isinstance(materials, list) or not 1 <= len(materials) <= 32 or not all(
                isinstance(m, str) and cs.MESH_NAME.match(m) for m in materials)):
            raise CompareRefused(here + '.materials', 'needs 1 to 32 material names')
        for flag in flags:
            if type(item.get(flag, False)) is not bool:
                raise CompareRefused('%s.%s' % (here, flag), 'needs true or false')
        out.append(dict({'mesh': item['mesh'], 'materials': materials}, **dict((f, item.get(f, False)) for f in flags)))
        if 'openings' in item:
            out[-1]['openings'] = exact.openings(item['openings'], here + '.openings')
    return out


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'body', 'clothes'} <= set(args):
        raise CompareRefused('', 'clothes_check takes skin, body, clothes and optional ' + ', '.join(sorted(KEYS - {'skin', 'body', 'clothes'})))
    spec = {'skin': cs._source(args['skin'], 'skin'), 'body': _meshes(args['body'], 'body'),
            'clothes': _meshes(args['clothes'], 'clothes', ('rigid', 'change_own_bones'), openings=True),
            'fps': cs._number(args.get('fps'), 1., 60., 12., 'fps'),
            'tolerance': cs._number(args.get('tolerance'), 1e-5, .1, .002, 'tolerance'),
            'cover': cs._number(args.get('cover'), 1e-4, .5, .03, 'cover'),
            'reach': cs._number(args.get('reach'), 1e-3, 1., None, 'reach')}
    if 'reach' in args and args['reach'] is None:
        raise CompareRefused('reach', 'needs a number, or leave it out')
    if 'measure' in args:
        if args.get('fix') is not None:
            raise CompareRefused('measure', 'goes with a check only: fix first, then measure the file it wrote')
        spec['measure'] = exact.measure(args['measure'], spec['tolerance'])
    if 'since' in args:
        if args.get('fix') is not None:
            raise CompareRefused('since', 'goes with a check only: a fix has to look at everything')
        spec['since'] = cs._source(args['since'], 'since')
    motions = args.get('motions', list(presets.DEFAULT))
    if not isinstance(motions, list) or not 1 <= len(motions) <= MAX_MOTIONS:
        raise CompareRefused('motions', 'needs 1 to %d motions' % MAX_MOTIONS)
    spec['motions'] = []
    for k, motion in enumerate(motions):
        here = 'motions[%d]' % k
        if isinstance(motion, str):
            if motion not in presets.MOTIONS:
                raise CompareRefused(here, 'a ready motion is one of %s; an animation of the file is {"animation": name}' % ', '.join(presets.MOTIONS))
            spec['motions'].append({'kind': 'ready', 'name': motion})
            continue
        try:
            spec['motions'].append(mc._motion(motion if motion is not None else 0))
        except CompareRefused as refused:
            raise CompareRefused(refused.path.replace('motion', here, 1), str(refused))
    joints = args.get('joints', {})
    if not isinstance(joints, dict) or set(joints) - set(presets.ROLES) or not all(
            isinstance(j, str) and cs.MESH_NAME.match(j) for j in joints.values()):
        raise CompareRefused('joints', 'takes joint names under ' + ', '.join(presets.ROLES))
    spec['joints'] = dict(joints)
    fix = args.get('fix')
    if fix is not None:
        if not isinstance(fix, dict) or set(fix) - FIX_KEYS:
            raise CompareRefused('fix', 'takes ' + ', '.join(sorted(FIX_KEYS)))
        if type(fix.get('weights', True)) is not bool:
            raise CompareRefused('fix.weights', 'needs true or false')
        if fix.get('hide', 'touched') not in HIDE:
            raise CompareRefused('fix.hide', 'needs one of ' + ', '.join(HIDE))
        name = fix.get('name', 'clothes_fixed')
        if not isinstance(name, str) or not cs.FILE_RE.match(name + '.glb') or '..' in name or len(name) > 64:
            raise CompareRefused('fix.name', 'needs 1 to 64 letters, digits, spaces or _.()- (without .glb)')
        spec['fix'] = {'weights': fix.get('weights', True), 'hide': fix.get('hide', 'touched'), 'name': name,
                       'blend': cs._number(fix.get('blend'), 0., .5, .04, 'fix.blend'),
                       'margin': cs._number(fix.get('margin'), 0., .5, .015, 'fix.margin')}
    return spec


def tool_schema():
    source = cs.tool_schema()['properties']['base']
    motion = dict(mc.tool_schema()['properties']['motion'], description='as motion of motion_check')
    name = {'type': 'string', 'maxLength': 128}
    materials = {'type': 'array', 'items': name, 'minItems': 1, 'maxItems': 32,
                 'description': 'only the faces with these materials (body and clothes in one mesh)'}

    def meshes(**extra):
        return {'type': 'array', 'minItems': 1, 'maxItems': MAX_MESHES, 'items': {'oneOf': [name, {
            'type': 'object', 'required': ['mesh'], 'additionalProperties': False,
            'properties': dict({'mesh': name, 'materials': materials}, **extra)}]}}

    def number(low, high, default, text):
        out = {'type': 'number', 'minimum': low, 'maximum': high, 'description': text}
        return out if default is None else dict(out, default=default)
    flag = lambda text: {'type': 'boolean', 'default': False, 'description': text}
    return {'type': 'object', 'required': ['skin', 'body', 'clothes'], 'additionalProperties': False, 'properties': {
        'skin': source,
        'body': dict(meshes(), description='what must stay underneath: the body, and for an outer layer the clothes below it too'),
        'clothes': dict(meshes(rigid=flag('hard ornaments: every connected piece keeps one set of weights, so it is not bent'),
                               change_own_bones=flag('also change vertices that follow bones the body does not use (swinging chains)'), openings=exact.openings_schema()),
                        description='clothes and ornaments to check; a mesh without skin counts when it hangs below a joint'),
        'motions': {'type': 'array', 'minItems': 1, 'maxItems': MAX_MOTIONS, 'default': list(presets.DEFAULT),
                    'items': {'oneOf': [{'type': 'string', 'enum': list(presets.MOTIONS)}, motion]},
                    'description': 'ready motions made from the skeleton (two legs), and motions as in motion_check'},
        'joints': {'type': 'object', 'additionalProperties': False, 'properties': dict((r, name) for r in presets.ROLES),
                   'description': 'joints of the ready motions, when the usual names are not found'},
        'fps': number(1, 60, 12, 'times per second that are looked at'),
        'tolerance': number(1e-5, .1, .002, 'metres; clothes deeper than this in the body count, body in front of clothes from a tenth of it on'),
        'cover': number(1e-4, .5, .03, 'metres; a body vertex at most this far under the clothes at rest is covered by them'),
        'reach': number(1e-3, 1, None, 'metres looked around each point; default 6 % of the body height'),
        'measure': exact.measure_schema(),
        'since': dict(source, description='an earlier version of skin, checked before with the same motions: only what differs from it is looked at again'),
        'fix': {'type': 'object', 'additionalProperties': False, 'description': 'write a corrected .glb; {} takes the defaults',
                'properties': {
                    'weights': {'type': 'boolean', 'default': True, 'description': 'take over the weights of the body where clothes fail'},
                    'hide': {'type': 'string', 'enum': list(HIDE), 'default': 'touched',
                             'description': 'body faces to take out: those that still touch, all that are safely covered, or none'},
                    'blend': number(0, .5, .04, 'metres over which changed weights fade out'),
                    'margin': number(0, .5, .015, 'metres from a hem in which no body face is taken out'),
                    'name': {'type': 'string', 'maxLength': 64, 'default': 'clothes_fixed', 'description': 'file name without .glb'}}}}}


# ---- the model -------------------------------------------------------------------------------------------------

def _load(data):
    read = cs.read_skinned(data, True)
    document, blob, cache = read['document'], read['blob'], read['cache']
    binds = {}
    for skin in document.get('skins', []):
        values = cs._accessor(document, blob, skin['inverseBindMatrices'], cache)[0] if 'inverseBindMatrices' in skin else None
        for k, node in enumerate(skin['joints']):
            bind = values[16 * k:16 * k + 16] if values else cs.IDENTITY
            if max(abs(a - b) for a, b in zip(binds.setdefault(node, bind), bind)) > 1e-5:
                raise CompareRefused('skin', 'joint %s has different inverse binds in two skins of the file, which this check does '
                                             'not read' % read['nodes'][node].get('name', node))
    return read


def _places(read):
    """{mesh name as read_skinned gives it: (node index, mesh index)}"""
    out = {}
    for index, node in enumerate(read['nodes']):
        if 'mesh' in node:
            name = read['document']['meshes'][node['mesh']].get('name') or node.get('name') or 'mesh_%d' % node['mesh']
            out['%s#%d' % (name, index) if name in out else name] = (index, node['mesh'])
    return out


def _primitives(read, name):
    """[(primitive index, material name, first vertex, vertex count, first triangle, triangle count)] in read_skinned's order."""
    document = read['document']
    out, seen, vertices, faces = [], {}, 0, 0
    for p, primitive in enumerate(document['meshes'][_places(read)[name][1]].get('primitives', [])):
        if primitive.get('mode', 4) != 4:
            continue
        key = primitive['attributes'].get('POSITION')
        count = document['accessors'][key]['count']
        if key not in seen:
            seen[key], vertices = vertices, vertices + count
        size = (document['accessors'][primitive['indices']]['count'] if 'indices' in primitive else count) // 3
        material = document['materials'][primitive['material']].get('name', 'material_%d' % primitive['material']) if 'material' in primitive else None
        out.append((p, material, seen[key], count, faces, size))
        faces += size
    return out


class Part:
    """Chosen faces of one or more meshes, with what their vertices follow."""

    def __init__(self, read, items, where):
        self.read, self.names, self.rows, self.origin, self.faces, triangles = read, [], [], [], [], []
        for k, item in enumerate(items):
            here = where if where.endswith(']') else '%s[%d]' % (where, k)
            mesh = read['meshes'].get(item['mesh'])
            if mesh is None:
                raise CompareRefused(here + '.mesh', 'the file has no mesh %s; it has: %s' % (item['mesh'], ', '.join(sorted(read['meshes'])[:32])))
            groups = _primitives(read, item['mesh'])
            if item['materials']:
                missing = [m for m in item['materials'] if m not in [g[1] for g in groups]]
                if missing:
                    raise CompareRefused(here + '.materials', 'mesh %s has no material %s; it has: %s' % (
                        item['mesh'], missing[0], ', '.join(sorted(set(str(g[1]) for g in groups)))))
                groups = [g for g in groups if g[1] in item['materials']]
            flat, local = mesh.get('triangles', []), {}
            self.closing = exact.closing_faces(read, item, groups, here) if item.get('openings') else {}
            closing = set().union(*self.closing.values())
            carrier = None if mesh['skinned'] else self._carrier(item['mesh'], here)
            for _, _, _, _, first, count in groups:
                for f in range(first, first + count):
                    if f in closing:
                        continue
                    corners = []
                    for v in flat[3 * f:3 * f + 3]:
                        if v not in local:
                            local[v] = len(self.rows)
                            self.origin.append((item['mesh'], v))
                            self.rows.append((tuple(mesh['P'][3 * v:3 * v + 3]), self._pairs(mesh, item['mesh'], v, carrier)))
                        corners.append(local[v])
                    triangles.append(tuple(corners))
                    self.faces.append((item['mesh'], f))
            self.names.append(item['mesh'])
        if not triangles:
            raise CompareRefused(where, 'has no triangles')
        self.rest = self.pose(rest_matrices(read))
        self.surface = Surface(self.rest, triangles)
        if not self.surface.triangles:
            raise CompareRefused(where, 'has no face with area at rest')
        self.used = sorted(set(v for t in self.surface.triangles for v in t))
        self.hidden = set()  # faces of the surface that a fix took out: they are still there to tell inside from outside

    def _carrier(self, name, here):
        node = _places(self.read)[name][0]
        by_node = dict((j['node'], n) for n, j in self.read['joints'].items())
        while node is not None and node not in by_node:
            node = self.read['parents'].get(node)
        if node is None:
            raise CompareRefused(here + '.mesh', 'mesh %s has no skin and hangs below no joint, so it does not move with the body' % name)
        return ((name, by_node[node]), 1.)

    @staticmethod
    def _pairs(mesh, name, v, carrier):
        if carrier:
            return (carrier,)
        pairs = mesh['influences'][v]
        total = sum(pairs.values())
        if not total:
            raise CompareRefused('skin', 'vertex %d of mesh %s has no weights' % (v, name))
        return tuple((j, w / total) for j, w in pairs.items())

    def needs(self):
        return set(j if isinstance(j, str) else j[1] for _, pairs in self.rows for j, _ in pairs)

    def pose(self, matrices):
        return [_place(p, pairs, matrices) for p, pairs in self.rows]


def _place(point, pairs, matrices):
    px, py, pz = point
    x = y = z = 0.
    for j, w in pairs:
        m = matrices[j]
        x += w * (m[0] * px + m[4] * py + m[8] * pz + m[12])
        y += w * (m[1] * px + m[5] * py + m[9] * pz + m[13])
        z += w * (m[2] * px + m[6] * py + m[10] * pz + m[14])
    return x, y, z


class _Matrices(dict):
    """joint -> skin matrix of one time, and (mesh, joint) -> matrix of a mesh hanging below the joint; made when asked for."""

    def __init__(self, read, worlds):
        dict.__init__(self)
        self.read, self.worlds = read, worlds

    def __missing__(self, key):
        if isinstance(key, str):
            m = multiply(self.worlds[key], self.read['joints'][key]['inverse_bind'])
        else:
            name, joint = key
            m = multiply(multiply(self.worlds[joint], inverse(self.read['joints'][joint]['world'])), self.read['meshes'][name]['world'])
        self[key] = m
        return m


def rest_matrices(read):
    return _Matrices(read, dict((n, j['world']) for n, j in read['joints'].items()))


def _name(joint):
    return joint if isinstance(joint, str) else joint[1]


class Garment(Part):
    def __init__(self, read, item, k):
        Part.__init__(self, read, [item], 'clothes[%d]' % k)
        self.item, self.index, self.again = item, k, None  # again: the vertices to look at, None for all
        self.weights = read['meshes'][item['mesh']]['skinned']
        # Vertices that files repeat for uv or normals move alike: only one of each is looked at.
        self.alike = {}
        for v in self.used:
            self.alike.setdefault((self.surface.weld[v], self.rows[v][1]), []).append(v)

    def fit(self, body, cover, reach, tall):
        """What the garment is to the body at rest: the body point under each vertex, its lining, and what it covers."""
        surface = self.surface
        self.anchor, self.gap, self.deep, self.open = {}, {}, {}, set()
        far = 2. * tall
        for members in self.alike.values():
            distance, t, bary, side = body.surface.nearest(self.rest[members[0]], far) or (far, None, None, 1)
            for v in members:
                self.anchor[v], self.gap[v] = (t, bary) if t is not None else None, distance
                self.deep[v] = distance if side < 0 else 0.
                if side == 0:
                    self.open.add(v)  # beyond a border of the body mesh (a neck, a hole under clothes): nothing to compare with
        surface.place(self.rest, max(1.5 * surface.edge, cover / 2.))
        outer = []
        for t, corners in enumerate(surface.triangles):
            middle = surface.point(t, (1 / 3., 1 / 3., 1 / 3.))
            near = body.surface.nearest(middle, far)
            if near is None:
                continue
            q = body.surface.point(near[1], near[2])
            if sum((a - b) * n for a, b, n in zip(middle, q, surface.normal(t))) * (near[3] or 1) >= 0.:
                outer.append(t)
        # Cloth with a lining: only the outer faces hide the body.  Faces that all look inwards are turned around instead.
        self.flipped = len(outer) < .1 * len(surface.triangles)
        self.outer = set(range(len(surface.triangles)) if self.flipped else outer)
        shown = set(v for t in self.outer for v in surface.triangles[t])
        self.watched = [m for m in self.alike.values() if any(v in shown for v in m)]
        self._cover(body, cover)

    def _cover(self, body, cover):
        surface = self.surface
        self.hem = _hem(surface)
        spots, step = {}, cover
        ends = {}
        for v in self.used:
            ends.setdefault(surface.weld[v], self.rest[v])
        for a, b in surface.lone_edges:  # the hem, as points close together
            p, q = ends[a], ends[b]
            parts = max(1, int(math.ceil(math.dist(p, q) / (step / 4.))))
            for n in range(parts + 1):
                s = tuple(x + n / parts * (y - x) for x, y in zip(p, q))
                spots.setdefault(tuple(math.floor(c / step) for c in s), []).append(s)
        self.covered = {}  # body vertex -> (faces near it, distance to the hem, at most step)
        local = max(2. * surface.edge, cover / 2.)
        for v in body.used:
            p = body.rest[v]
            got = surface.nearest(p, cover)
            if got is None:
                continue
            around = set(t for x in range(math.floor((p[0] - cover - local) / surface.cell), math.floor((p[0] + cover + local) / surface.cell) + 1)
                         for y in range(math.floor((p[1] - cover - local) / surface.cell), math.floor((p[1] + cover + local) / surface.cell) + 1)
                         for z in range(math.floor((p[2] - cover - local) / surface.cell), math.floor((p[2] + cover + local) / surface.cell) + 1)
                         for t in surface.grid.get((x, y, z), ()))
            near = sorted((surface.distance(p, t), t) for t in around & self.outer)
            near = [t for d, t in near if d <= near[0][0] + local][:48]
            best = surface.among(p, near, cover) if near else None
            if best is None or best[3] * (-1 if self.flipped else 1) >= 0:
                continue
            q = surface.point(best[1], best[2])
            if _on_hem(surface, best[1], best[2], self.hem) and _beyond(p, q, surface.normal(best[1])):
                continue  # skin beside the hem, seen at rest already
            cell = tuple(math.floor(c / step) for c in q)
            hem = min([math.dist(q, s) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)
                       for s in spots.get((cell[0] + x, cell[1] + y, cell[2] + z), ())] + [step])
            self.covered[v] = (near, hem)


def _still(surface, p, face, limit, side):
    """The usual case, answered fast: p lies close over the middle of the face it lay over before, on its right side."""
    a, b, c = surface.triangles[face]
    P = surface.P
    square, _, feature = closest(p, P[a], P[b], P[c])
    if feature or square > limit * limit:
        return False
    n, q = surface.normal(face), P[a]
    return side * ((p[0] - q[0]) * n[0] + (p[1] - q[1]) * n[1] + (p[2] - q[2]) * n[2]) > 0.


def _hem(surface):
    """(edges, corners) where the cloth ends, by weld number: open edges, and the sharp ones around the rim of cloth with
    a thickness.  surface stands at rest."""
    edges = set(surface.lone_edges)
    for t, row in enumerate(surface.across):
        for k, other in enumerate(row):
            if other > t and sum(a * b for a, b in zip(surface.normal(t), surface.normal(other))) < .5:
                a, b = (surface.weld[surface.triangles[t][n % 3]] for n in (k, k + 1))
                edges.add((min(a, b), max(a, b)))
    return edges, set(v for pair in edges for v in pair)


def _on_hem(surface, t, bary, hem):
    held = [surface.weld[v] for v, share in zip(surface.triangles[t], bary) if share > 1e-9]
    return held[0] in hem[1] if len(held) == 1 else len(held) == 2 and (min(held), max(held)) in hem[0]


def _beyond(p, q, normal):
    """Whether p lies past the edge of the cloth and not straight in front of or behind it; q is the nearest place of the cloth, on its hem."""
    way = [a - b for a, b in zip(p, q)]
    across = abs(sum(a * b for a, b in zip(way, normal)))
    return across < .9 * math.sqrt(sum(c * c for c in way))


def _depth(p, got, tolerance):
    """How far p is under the body surface (got: nearest() there), 0 up to tolerance or outside."""
    return got[0] if got and got[3] < 0 and got[0] > tolerance else 0.


def _through(body, garment, v, p, spec):
    """How far a limb has gone through loose cloth: the vertex is outside the body again, but on the far side of the place
    it lay over at rest.  0 when it has not."""
    if garment.gap[v] <= spec['cover'] or not garment.anchor[v]:
        return 0.
    face, bary = garment.anchor[v]
    q, n = body.surface.point(face, bary), body.surface.normal(face)
    behind = sum((a - b) * c for a, b, c in zip(q, p, n))
    return min(behind, spec['reach']) if behind > max(spec['tolerance'], .3 * math.dist(p, q)) else 0.


class _Crossed:
    """Where a garment and the body go through each other at one time, found when first asked for.  Loose cloth can slide along the
    body and come to lie over another place than at rest; only near a crossing has anything gone through it."""

    def __init__(self, body, garment, posed, cell):
        self.body, self.garment, self.posed, self.cell, self.cells = body, garment, posed, cell, None

    def near(self, p, distance):
        size = max(self.cell, 1e-6)
        if self.cells is None:
            self.cells = {}
            self.garment.surface.place(self.posed, size)
            found = list(crossings(self.garment.surface, self.body.surface))
            for cut, q in zip(_cuts(found, self.garment.surface.edge + self.body.surface.edge), found):
                self.cells.setdefault(tuple(math.floor(c / size) for c in q), []).append((cut, q))
        reach = 1.5 * distance + 2. * max(self.garment.surface.edge, self.body.surface.edge)
        low, high = ([math.floor((c + s * reach) / size) for c in p] for s in (-1, 1))
        there = {}
        for x in range(low[0], high[0] + 1):
            for y in range(low[1], high[1] + 1):
                for z in range(low[2], high[2] + 1):
                    for cut, q in self.cells.get((x, y, z), ()):
                        if math.dist(p, q) <= reach:
                            there.setdefault(cut, []).append(q)
        # what came out by a distance leaves one cut at least that wide; tiny crossings beside it, also several, mean nothing
        return any(math.dist([min(c) for c in zip(*cut)], [max(c) for c in zip(*cut)]) + self.garment.surface.edge >= distance for cut in there.values())


def _cuts(places, gap):
    """The number of the cut each crossing belongs to: crossings up to gap apart are one cut."""
    gap, cells, out = max(gap, 1e-6), {}, [None] * len(places)
    cell = lambda q: tuple(math.floor(c / gap) for c in q)
    for k, q in enumerate(places):
        cells.setdefault(cell(q), []).append(k)
    for k in range(len(places)):
        if out[k] is not None:
            continue
        out[k], todo = k, [k]
        while todo:
            q = places[todo.pop()]
            x, y, z = cell(q)
            for other in [o for a in (-1, 0, 1) for b in (-1, 0, 1) for c in (-1, 0, 1) for o in cells.get((x + a, y + b, z + c), ())]:
                if out[other] is None and math.dist(q, places[other]) <= gap:
                    out[other] = k
                    todo.append(other)
    return out


# ---- one look through all motions --------------------------------------------------------------------------------

def _scan(read, body, clothes, times, spec, targets=None, watch=None):
    """What fails at each time.  targets {garment index: {vertex: its weights when it follows the body}} also asks how much
    of them each failing vertex needs.  watch is told every single finding (motion_view.Record)."""
    tolerance, reach = spec['tolerance'], spec['reach']
    cell = max(1.5 * body.surface.edge, reach / 6.)
    rows, hints = [], [{} for _ in clothes]
    out = [{'inside': {}, 'showing': {}, 'inside_times': 0, 'showing_times': 0, 'folds': set(), 'through': set(), 'need': {}, 'touch': set(), 'poke': set(),
            'deepest': None, 'largest': None, 'stretch': (0., None)} for _ in clothes]
    lengths = []
    for garment in clothes:
        pick = {}
        for v in garment.used:
            pick.setdefault(garment.surface.weld[v], v)
        pairs = [(pick[a], pick[b]) for a, b in garment.surface.edges]
        lengths.append([(a, b, 1. / math.dist(garment.rest[a], garment.rest[b])) for a, b in pairs])
    for label, t, worlds in times:
        matrices = _Matrices(read, worlds)
        body.surface.place(body.pose(matrices), cell)
        row = {'motion': label, 'time': round(t, 4)}
        for k, garment in enumerate(clothes):
            posed, found, hint = garment.pose(matrices), out[k], hints[k]
            inside = showing = 0
            deep = big = 0.
            crossed = _Crossed(body, garment, posed, cell)
            aims = (targets or {}).get(garment.index)

            def moved(v, s):
                point, pairs = garment.origin_rows[v]
                p, q = _place(point, pairs, matrices), _place(point, aims[v], matrices)
                return tuple(a + s * (b - a) for a, b in zip(p, q))
            for members in garment.watched:
                v = members[0]
                if hint.get(v) is not None and _still(body.surface, posed[v], hint[v], 1.5 * max(garment.gap[v], tolerance), 1.):
                    continue
                got = body.surface.nearest(posed[v], reach, hint.get(v))
                hint[v] = got[1] if got else None
                if garment.deep[v] > tolerance or v in garment.open:
                    continue
                distance, through = _depth(posed[v], got, tolerance), _through(body, garment, v, posed[v], spec)
                if distance and got[1] in body.hidden:
                    distance = 0.
                if through and not crossed.near(posed[v], through):
                    through = 0.
                if not distance and not through:
                    continue
                face = got[1] if distance else garment.anchor[v][0]
                if distance and garment.gap[v] <= spec['cover'] and garment.anchor[v]:
                    touched, own = body.surface.point(face, got[2], body.rest), body.surface.point(*garment.anchor[v], positions=body.rest)
                    if math.dist(touched, own) > reach + garment.gap[v]:
                        found['folds'].add(v)  # another limb pressed into this one: the body does that without clothes too
                        continue
                inside += len(members)
                worst = max(distance, through)
                if watch:
                    if distance >= through:
                        watch.inside(len(rows), k, members, face, got[2], worst)
                    else:
                        watch.through(len(rows), k, members, posed, worst)
                deep = max(deep, worst)
                found['touch'].add(face)
                if through:
                    found['through'].update(members)
                for m in members:
                    if worst > found['inside'].get(m, (0.,))[0]:
                        found['inside'][m] = (worst, label, t)
                if found['deepest'] is None or worst > found['deepest'][0]:
                    found['deepest'] = (worst, label, t, v, face)
                if aims is not None and v in aims:
                    need = 1.
                    for s in reversed(LEVELS):  # the smallest share from which on every larger one is enough
                        p = moved(v, s)
                        if _depth(p, body.surface.nearest(p, reach, face), tolerance) or _through(body, garment, v, p, spec):
                            break
                        need = s
                    for m in members:
                        found['need'][m] = max(found['need'].get(m, 0.), need)
            if crossed.cells is None:
                garment.surface.place(posed)
            for v, (near, _) in garment.covered.items():
                if _still(garment.surface, body.surface.P[v], near[0], spec['cover'], 1. if garment.flipped else -1.):
                    continue
                got = garment.surface.among(body.surface.P[v], near, reach)
                if got is None or got[3] * (-1 if garment.flipped else 1) <= 0 or got[0] <= SEEN * tolerance:
                    continue
                if _on_hem(garment.surface, got[1], got[2], garment.hem) and _beyond(body.surface.P[v], garment.surface.point(got[1], got[2]), garment.surface.normal(got[1])):
                    continue  # it slid out past the hem, not through the cloth
                if not crossed.near(body.surface.P[v], got[0]):
                    continue  # the cloth slid along the body
                showing += 1
                big = max(big, got[0])
                if watch:
                    watch.showing(len(rows), k, v, got[1], got[0])
                found['poke'].add(v)
                if got[0] > found['showing'].get(v, (0.,))[0]:
                    found['showing'][v] = (got[0], label, t)
                if found['largest'] is None or got[0] > found['largest'][0]:
                    found['largest'] = (got[0], label, t, v, got[1])
                if aims is not None:
                    corners = garment.surface.triangles[got[1]]
                    if all(c in aims for c in corners):
                        need, turn = 1., -1. if garment.flipped else 1.
                        for s in reversed(LEVELS):
                            a, b, c = (moved(c, s) for c in corners)
                            n = _normal(a, b, c)
                            if not n or turn * sum(w * (x - y) for w, x, y in zip(n, body.surface.P[v], a)) > SEEN * tolerance:
                                break
                            need = s
                        for c in corners:
                            found['need'][c] = max(found['need'].get(c, 0.), need)
            found['inside_times'] += inside > 0
            found['showing_times'] += showing > 0
            for a, b, scale in lengths[k]:
                ratio = math.dist(posed[a], posed[b]) * scale
                if ratio > found['stretch'][0]:
                    found['stretch'] = (ratio, (label, t))
            if inside or showing:
                row.setdefault('clothes', []).append({'mesh': garment.item['mesh'], 'inside_body': inside, 'deepest': round(deep, 5),
                                                      'body_showing': showing, 'largest': round(big, 5)})
        rows.append(row)
    return out, rows


def _judged(garment, tolerance):
    """How many vertices of a garment were compared with the body at all."""
    return sum(garment.deep[v] <= tolerance and v not in garment.open for v in garment.used)


def _passed(clothes, found, tolerance):
    """Nothing fails, and at least half of every garment was judged: a check that looked at nothing is no pass."""
    return not any(f['inside'] or f['showing'] for f in found) and all(2 * _judged(g, tolerance) >= len(g.used) for g in clothes)


def _score(found):
    return sum(sum(v[0] for v in f['inside'].values()) + sum(v[0] for v in f['showing'].values()) for f in found), \
        sum(len(f['inside']) + len(f['showing']) for f in found)


def _by_motion(rows, mesh):
    """{motion: (vertices that fail summed over its times, deepest)} of one garment; motions without a finding are left out."""
    out = {}
    for row in rows:
        for part in row.get('clothes', ()):
            if part['mesh'] == mesh:
                count, deep = out.get(row['motion'], (0, 0.))
                out[row['motion']] = (count + part['inside_body'] + part['body_showing'], max(deep, part['deepest'], part['largest']))
    return out


def _worse(before, after, mesh, tolerance):
    """The motions a correction makes worse for a garment: one that passed fails now, or the deepest place got deeper."""
    old, new = _by_motion(before, mesh), _by_motion(after, mesh)
    return [{'mesh': mesh, 'motion': m, 'passed_before': m not in old, 'deepest_before': old.get(m, (0, 0.))[1], 'deepest_after': deep}
            for m, (_, deep) in sorted(new.items()) if m not in old or deep > old[m][1] + SEEN * tolerance]


def _joint_of(pairs):
    return _name(max(pairs, key=lambda p: p[1])[0])


def _report(body, clothes, found, tolerance):
    out, findings = [], set()
    for garment, f in zip(clothes, found):
        where = {}
        for v, (depth, _, _) in f['inside'].items():
            entry = where.setdefault(_joint_of(garment.rows[v][1]), [0, 0, 0.])
            entry[0], entry[2] = entry[0] + 1, max(entry[2], depth)
        for v, (depth, _, _) in f['showing'].items():
            entry = where.setdefault(_joint_of(body.rows[v][1]), [0, 0, 0.])
            entry[1], entry[2] = entry[1] + 1, max(entry[2], depth)
        spot = lambda part, value: None if value is None else {
            'value': round(value[0], 5), 'motion': value[1], 'time': round(value[2], 4), 'mesh': part.origin[value[3]][0],
            'vertex': part.origin[value[3]][1], 'rest_position': [round(c, 4) for c in part.rest[value[3]]]}
        tucked = sum(garment.deep[v] > tolerance for v in garment.used)
        own = garment.own_bones
        out.append({'mesh': garment.item['mesh'], 'vertices': len(garment.used), 'judged_vertices': _judged(garment, tolerance), 'covers_body_vertices': len(garment.covered),
                    'inside_body': {'vertices': len(f['inside']), 'passed_through': len(f['through']), 'times': f['inside_times'],
                                    'deepest': spot(garment, f['deepest'])},
                    'body_showing': {'vertices': len(f['showing']), 'times': f['showing_times'], 'largest': spot(body, f['largest'])},
                    'where': [{'joint': j, 'inside_body': a, 'body_showing': b, 'deepest': round(d, 5)}
                              for j, (a, b, d) in sorted(where.items(), key=lambda i: -i[1][0] - i[1][1])[:12]],
                    'under_the_body_at_rest': tucked, 'over_open_places': len(garment.open),
                    'pressed_between_body_parts': len(f['folds']), 'own_bones': own,
                    'largest_stretch': {'ratio': round(f['stretch'][0], 3)} if f['stretch'][1] is None else
                    {'ratio': round(f['stretch'][0], 3), 'motion': f['stretch'][1][0], 'time': round(f['stretch'][1][1], 4)}})
        findings |= {'clothes_inside_body'} if f['inside'] else set()
        findings |= {'body_showing_through'} if f['showing'] else set()
        findings |= {'mostly_not_judged'} if 2 * _judged(garment, tolerance) < len(garment.used) else set()
        findings |= {'under_the_body_at_rest'} if tucked else set()
        findings |= {'clothes_with_own_bones'} if own else set()
    return out, sorted(findings)


# ---- motions ---------------------------------------------------------------------------------------------------

def _times(read, skin, spec, load):
    """([(label, time, {joint: world})], what each motion was, joints of the ready motions or None)"""
    out, came, parts = [], [], None
    for k, motion in enumerate(spec['motions']):
        here = 'motions[%d]' % k
        try:
            if motion['kind'] == 'ready':
                parts = parts or presets.roles(read, spec['joints'])
                label, (times, frames), info = motion['name'], presets.sample(read, motion['name'], parts, spec['fps']), {'ready': motion['name']}
            elif motion['kind'] == 'glb':
                source, info = (read, skin) if 'from' not in motion else load(motion['from'], here + '.from', False)
                times, frames, name = mc._animated(source, {'motion': motion, 'fps': spec['fps']}, read)
                label, info = name, dict(info, animation=name)
            else:
                data, info = motion.get('data'), {'source': 'inline'}
                if motion['kind'] == 'file':
                    data, info = mc_file(motion['source'], here, load.runs, load.folder)
                times, frames = mc._sampled(data, {'motion': motion}, read)
                label = info['source']
        except CompareRefused as refused:
            path = refused.path
            raise CompareRefused(path.replace('motion', here, 1) if path.startswith('motion') and not path.startswith('motions') else
                                 here if path == 'range' else path, str(refused))
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise CompareRefused(here, 'the motion cannot be read: %s' % error)
        label = label if label not in [c['label'] for c in came] else '%s #%d' % (label, k)
        came.append(dict(info, label=label, times=len(times), first=round(times[0], 4), last=round(times[-1], 4)))
        out += [(label, t, worlds) for t, worlds in zip(times, frames)]
    if len(out) > MAX_TIMES:
        raise CompareRefused('motions', 'gives %d times, more than %d: use fewer motions or a lower fps' % (len(out), MAX_TIMES))
    return out, came, parts


def mc_file(source, where, runs, folder):
    raw, label = cs.source_bytes(source, where, runs, folder)
    if len(raw) > mc.MAX_MOTION_BYTES:
        raise CompareRefused(where + '.file', 'is larger than %d bytes' % mc.MAX_MOTION_BYTES)
    try:
        return json.loads(raw.decode('utf-8')), {'source': label, 'sha256': source['sha256']}
    except (ValueError, RecursionError):
        raise CompareRefused(where + '.file', '%s is not JSON text' % label)


# ---- the tool --------------------------------------------------------------------------------------------------

def _model(read, spec):
    body = Part(read, spec['body'], 'body')
    clothes = [Garment(read, item, k) for k, item in enumerate(spec['clothes'])]
    taken = dict((face, 'body') for face in body.faces)
    for k, garment in enumerate(clothes):
        for face in garment.faces:
            if face in taken:
                raise CompareRefused('clothes[%d]' % k, 'shares faces of mesh %s with %s; choose parts of one mesh by materials' % (face[0], taken[face]))
        taken.update((face, 'clothes[%d]' % k) for face in garment.faces)
    tall = max(max(p[n] for p in body.rest) - min(p[n] for p in body.rest) for n in range(3)) or 1.
    spec = dict(spec, reach=spec['reach'] or .06 * tall, tall=tall)
    far = tall + max([math.dist(p, body.rest[body.used[0]]) for g in clothes for p in g.rest])
    body.surface.place(body.rest, max(1.5 * body.surface.edge, tall / 25.))
    body.skeleton = set(up for j in body.needs() for up in [j] + presets.above(read, j))
    for garment in clothes:
        garment.fit(body, spec['cover'], spec['reach'], far)
        garment.origin_rows = garment.rows
        garment.own_bones = sum(sum(w for j, w in garment.rows[v][1] if _name(j) not in body.skeleton) > .05 for v in garment.used)
    return body, clothes, spec


def _work(body, clothes, times):
    return (len(body.rows) + sum(len(g.rows) for g in clothes)) * len(times)


def _fits(body, clothes, times):
    work = _work(body, clothes, times)
    if work > MAX_WORK:
        raise CompareRefused('', '%d vertices x times are more than %d: use fewer motions, a lower fps, a lighter mesh, or one '
                                 'garment per call' % (work, MAX_WORK))


class Prepared(object):
    """A request made ready to be looked at: the file, its surfaces at rest and the poses of all times."""

    def __init__(self, args, spec, runs, import_folder):
        def load(source, where, triangles=True):
            data, label = cs.source_bytes(source, where, runs, import_folder)
            try:
                value = _load(data) if triangles else cs.read_skinned(data)
            except CompareRefused:
                raise
            except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
                raise CompareRefused(where, '%s cannot be read as a GLB: %s' % (label, error))
            load.data = data
            return value, {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
        load.runs, load.folder = runs, import_folder
        read, self.skin = load(spec['skin'], 'skin')
        self.read, self.data, self.load = read, load.data, load
        if not read['joints']:
            raise CompareRefused('skin', 'the .glb has no skin')
        body, clothes, ready = self.body, self.clothes, self.ready = _model(read, spec)
        times, self.came, self.parts = _times(read, self.skin, spec, load)
        self.asked = spec['fps']
        if args.get('fps') is None:
            for fps in LOWER_FPS:      # nobody asked for the usual fps: look a little less often instead of refusing
                if _work(body, clothes, times) <= MAX_WORK:
                    break
                spec['fps'] = ready['fps'] = fps
                times, self.came, self.parts = _times(read, self.skin, spec, load)
        _fits(body, clothes, times)
        self.times = times
        needed = set().union(body.needs(), *[g.needs() for g in clothes])
        missing = next((m for m in (sorted(needed - set(worlds)) for _, _, worlds in times) if m), None)
        if missing:
            raise CompareRefused('motions', 'a motion lacks joints these meshes follow: ' + ', '.join(missing[:16]))


def run(args, runs, import_folder=None):
    """The clothes_check reply (CompareRefused for a request or source refusal)."""
    spec, began = validate(args), clock.monotonic()
    got = Prepared(args, spec, runs, import_folder)
    read, skin, data, body, clothes, ready = got.read, got.skin, got.data, got.body, got.clothes, got.ready
    times, came, parts, asked = got.times, got.came, got.parts, got.asked
    rechecked = None
    if 'since' in spec:
        old, before = got.load(spec['since'], 'since')
        rechecked = exact.narrow(old, read, body, clothes, ready)
    fixer = None
    if 'fix' in spec:
        from clothes_fix import Fixer
        fixer = Fixer(read, body, clothes, ready)
    found, rows = _scan(read, body, clothes, times, ready, fixer and fixer.targets)
    listed, findings = _report(body, clothes, found, spec['tolerance'])
    reply = {'ok': _passed(clothes, found, spec['tolerance']), 'findings': findings, 'clothes': listed,
             'times_with_findings': [r for r in rows if 'clothes' in r], 'times_checked': len(times), 'motions': came,
             'ready_motion_joints': parts, 'skin': skin,
             'settings': dict((k, round(ready[k], 5)) for k in ('tolerance', 'cover', 'reach', 'fps')), 'started_houdini': False,
             'note': 'Metres and seconds. inside_body: vertices of the clothes deeper than tolerance under the body surface at some time; '
                     'passed_through of them are loose cloth a limb went through, so it lies on the wrong side (deepest is at most reach there); '
                     'body_showing: body vertices the clothes cover at rest that come out in front of them (from a tenth of tolerance on, since they are seen at once). where groups both by the '
                     'joint the vertex follows most. under_the_body_at_rest vertices (tucked in, or a bad fit) and over_open_places vertices (past the edge of a hole '
                     'in the body mesh) are not judged; ok is false when that is more than half of a garment (mostly_not_judged). '
                     'pressed_between_body_parts: one limb pushed into another, which happens without clothes too. own_bones: '
                     'vertices on bones that carry no part of the body; a game moves those by physics, so check them with a recorded motion.'}
    if rechecked is not None:
        reply['rechecked'] = {'since': before, 'clothes': rechecked}
        reply['note'] += (' rechecked: only vertices that differ from since, with their neighbours and those within reach of changed skin, were looked at; everything else keeps '
                          'the result of the check of that file, if that had the same motions and settings.')
        if not any(r['vertices'] for r in rechecked) and not any(g.covered for g in clothes):
            reply.update(ok=False, findings=reply['findings'] + ['nothing_changed'], warnings=['nothing differs from since, so nothing was checked: keep the result of that file'])
    if 'measure' in spec:
        rows, left = exact.measured(read, body, clothes, times, ready, lambda: clock.monotonic() - began > MEASURE_SECONDS)
        reply['measured'] = rows
        reply['note'] += (' measured: faces of garment and body that go through each other, against those that do so at rest (faces: [mesh, triangle] of both; crossing_faces: how many faces of garment and body cross at that time; first: the first such time), and the smallest distance '
                          '(below 0: inside the body).')
        if not all(r['ok'] for r in rows):
            reply.update(ok=False, findings=reply['findings'] + ['faces_cross'])
        if left:
            reply.update(ok=False, times_not_measured=left)
            reply.setdefault('warnings', []).append('%d times were not measured within %d s: fewer motions, a lower fps or one garment per call' % (left, MEASURE_SECONDS))
    if spec['fps'] != asked:
        reply['note'] += ' The meshes are heavy, so fps was lowered from %g to %g; give fps to choose it yourself.' % (asked, spec['fps'])
    if fixer:
        if any(g.closing for g in clothes):
            reply.setdefault('warnings', []).append('faces named as openings are left as they are: points that only they use keep their weights, so look at them after the fix')
        reply['fix'] = _fixed(fixer, found, rows, times, spec, ready, data, runs, began, args)
        reply['note'] += ' The top level describes the file as it was; fix.after describes the written file, read back.'
    return reply


def _fixed(fixer, found, was, times, spec, ready, data, runs, began, args):
    from clothes_fix import write
    changes = fixer.solve(found, was, times, lambda: clock.monotonic() - began > FIX_SECONDS)
    if not changes['weights'] and not changes['hidden']:
        done = not any(f['inside'] or f['showing'] for f in found)
        reason = 'no change made it better' if not done else 'nothing fails, so nothing was changed' if _passed(
            fixer.clothes, found, spec['tolerance']) else ('most of a garment lies in the body at rest or past an edge of the body mesh, so it '
                                                           'could not be judged: correct the shape at rest first')
        return dict({'written': False, 'reason': reason, 'warnings': fixer.warnings}, **_refusals(changes['refused']))
    new = write(data, fixer.read, changes)
    again = _load(new)
    for mesh, faces in changes['hidden'].items():
        whole, left = fixer.read['meshes'][mesh]['triangles'], again['meshes'][mesh]['triangles']
        kept = [v for f in range(len(whole) // 3) if f not in faces for v in whole[3 * f:3 * f + 3]]
        if left != kept and kept:
            raise ValueError('the written file does not hold the expected faces of mesh ' + mesh)
        again['meshes'][mesh]['triangles'] = whole  # the shape of the body still decides what is inside it
    body, clothes, after = _model(again, spec)
    body.hidden = set(t for t, k in enumerate(body.surface.kept) if body.faces[k][1] in changes['hidden'].get(body.faces[k][0], ()))
    seen = set(v for t, corners in enumerate(body.surface.triangles) if t not in body.hidden for v in corners)
    for garment in clothes:
        garment.covered = dict((v, near) for v, near in garment.covered.items() if v in seen)
    result, rows = _scan(again, body, clothes, times, dict(after, reach=ready['reach']))
    worse = [w for g in clothes for w in _worse(was, rows, g.item['mesh'], spec['tolerance'])]
    if worse or _score(result) >= _score(found):
        return dict({'written': False, 'reason': 'no change made it better' + (' without making a motion worse' if worse else ''),
                     'warnings': fixer.warnings}, **_refusals(changes['refused'] + worse))
    listed, findings = _report(body, clothes, result, spec['tolerance'])
    job = uuid.uuid4().hex
    folder = os.path.join(runs, job, 'artifacts', 'export')
    os.makedirs(folder)
    name = spec['fix']['name'] + '.glb'
    with open(os.path.join(folder, name), 'xb') as out:
        out.write(new)
    digest = hashlib.sha256(new).hexdigest()
    with open(os.path.join(runs, job, RECORD), 'x', encoding='utf-8') as out:
        json.dump({'file': name, 'sha256': digest, 'bytes': len(new), 'request': args}, out, indent=2)
    from file_export import deliver_exports
    delivered = deliver_exports(os.path.join(runs, job), job, folder='export')
    remaining = sum(len(f['inside']) + len(f['showing']) for f in result)
    warnings = fixer.warnings + fixer.compare(found, result)
    if remaining:
        warnings.append('%d vertices still fail: see after.where. Places near a hem, on loose cloth or where the body folds into itself are '
                        'not hidden; try a larger fix.blend or cover, a smaller fix.margin, or change the shape there' % remaining)
    reply = {'written': True, 'ok': _passed(clothes, result, spec['tolerance']), 'job': job, 'file': name, 'sha256': digest, 'bytes': len(new),
             'weights': changes['report'], 'hidden_body_faces': dict((m, len(f)) for m, f in changes['hidden'].items()),
             'largest_move_at_rest': round(fixer.rest_move(), 6), 'before': _count(found), 'after': dict(_count(result), clothes=listed, findings=findings,
             times_with_findings=[r for r in rows if 'clothes' in r]), 'warnings': warnings,
             'use': '{"job", "sha256"} of this reply is a source for clothes_check, motion_check and compare_skinned'}
    reply.update(_refusals(changes['refused']))
    if delivered:
        reply['delivered_to_export_folder'] = True
    return reply


def _refusals(worse):
    """What the reply says about weight changes that were tried and not used."""
    return {'not_used': {'why': 'these weight changes made a motion worse (a motion that passed would fail, or the deepest place would get '
                                'deeper), so the garment keeps its weights from before them. Loose cloth such as a skirt needs bones of its own '
                                '(character_rig chains) or a wider shape; or fix with fewer motions or a smaller fix.blend',
                         'motions': worse}} if worse else {}


def _count(found):
    return {'inside_body': sum(len(f['inside']) for f in found), 'body_showing': sum(len(f['showing']) for f in found),
            'deepest': round(max([v[0] for f in found for g in ('inside', 'showing') for v in f[g].values()] or [0.]), 5),
            'largest_stretch': round(max(f['stretch'][0] for f in found), 3)}
