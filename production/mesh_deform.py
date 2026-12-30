"""mesh_deform: move only a chosen part of a finished .glb or .obj, however large the rest is.  No Houdini.

Only the points of the region are worked on; they go back to their own numbers, so faces, uv, materials, bones, weights, morphs and
animations stay, and the new file is read again and compared with the old one before it is kept.  What the simple edits here cannot
do is done in Houdini: take writes the region as a small .obj, a sop_graph_job shapes it, put_back lays the result onto the large
model.  Points that share a place within a mesh (uv seams, hard edges) always move together.  Python 3 (parent), no numpy.
"""
import array
import hashlib
import heapq
import json
import math
import os
from collections import Counter

import compare_skinned as cs
import look_mesh
import mesh_edit
import picture_views as pv
from compare_skinned import CompareRefused
from mesh_edit import cross, unit
from review_mesh import MeshError, obj_parts
from surface_query import WELD

PART = 'PART.json'
MAX_EDITS = 16
MAX_HOLDS = 8
MAX_PATH = 64
MAX_RANGES = 256
MAX_TIMES = 100
HOUDINI_POINTS = 20000    # schema.MAX_NODE_POINTS; test_mesh_deform compares them
NOISE = 1e-5              # of the largest coordinate: what an .obj from Houdini may round
STEEP = .3                # metres a point moves per metre along the surface: more shows as a step at the border
LISTED = 64
WHERE = ('meshes', 'box', 'sphere', 'path', 'points', 'bones', 'seed')
FIELDS = {'move': (('by',), ()), 'rotate': (('axis', 'angle'), ('pivot',)), 'scale': (('by',), ('pivot',)), 'inflate': (('by',), ()), 'smooth': ((), ('times',)), 'put_back': (('part', 'result'), ())}


# ---- request --------------------------------------------------------------------------------------------------------

def _region_schema(description, fade=True):
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    metres = {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 1e6}
    part = pv.request_schema()['model']['properties']
    names = {'type': 'array', 'items': {'type': 'string', 'maxLength': 128}, 'minItems': 1, 'maxItems': 64}
    props = {
        'meshes': dict(part['meshes'], description='only these meshes'),
        'box': dict(part['box'], description='points inside this box'),
        'sphere': {'type': 'object', 'required': ['center', 'radius'], 'additionalProperties': False, 'properties': {'center': vec, 'radius': metres}},
        'path': {'type': 'object', 'required': ['points', 'radius'], 'additionalProperties': False, 'description': 'points within radius of this line',
                 'properties': {'points': {'type': 'array', 'items': vec, 'minItems': 2, 'maxItems': MAX_PATH}, 'radius': metres}},
        'points': {'type': 'object', 'minProperties': 1, 'maxProperties': 64, 'additionalProperties': {
            'type': 'array', 'minItems': 1, 'maxItems': MAX_RANGES, 'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}},
            'description': '{mesh: [[first, last], ...]} point numbers from 0: in a .glb those of the mesh (as compare_skinned and weights_check report them), in an .obj the number of the v line in the file'},
        'bones': dict(names, description='points that follow these joints, each as much as its weights to them'),
        'seed': dict(vec, description='only the surface that is connected, inside the region, with the point nearest to this place: one finger, not its neighbours')}
    if fade:
        props['fade'] = {'type': 'number', 'minimum': 0, 'maximum': 1e6, 'description': 'metres over which the change grows from nothing at the border of the region to full. '
                         'Default: a quarter of the shortest side of box, half of a radius; 0 when the region cuts no face, and for meshes, points and bones'}
    return {'type': 'object', 'additionalProperties': False, 'minProperties': 1, 'properties': props, 'description': description}


def tool_schema():
    vec = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    file = {'type': 'object', 'required': ['job', 'sha256'], 'additionalProperties': False,
            'properties': {'job': {'type': 'string', 'pattern': cs.JOB.pattern}, 'sha256': {'type': 'string', 'pattern': cs.HEX.pattern}}}
    model = pv.request_schema()['model']
    model = dict(model, description='a .glb or .obj of the import folder (file) or of an earlier job (job)', properties=dict((k, v) for k, v in model['properties'].items() if k not in ('meshes', 'box')))
    edit = {'type': 'object', 'required': ['do'], 'additionalProperties': False, 'properties': {
        'do': {'type': 'string', 'enum': sorted(FIELDS), 'description': 'move {by}, rotate {axis, angle, pivot}, scale {by, pivot}, inflate {by}, smooth {times}, put_back {part, result}'},
        'region': _region_schema('what changes, in metres of the model at rest; several conditions must all hold. Not with put_back, which knows its region'),
        'by': {'description': 'move: [x, y, z] metres. scale: a factor or [x, y, z] factors. inflate: metres outwards, negative inwards', 'anyOf': [{'type': 'number'}, vec]},
        'axis': {'description': 'rotate: x, y, z or a direction', 'anyOf': [{'type': 'string', 'enum': ['x', 'y', 'z']}, vec]},
        'angle': {'type': 'number', 'minimum': -360, 'maximum': 360, 'description': 'degrees, counter-clockwise seen against the axis'},
        'pivot': dict(vec, description='what stays in place; default the middle of the region'),
        'times': {'type': 'integer', 'minimum': 1, 'maximum': MAX_TIMES, 'default': 10},
        'part': dict(file, description='put_back: job and sha256 of the earlier reply to take'),
        'result': dict(file, description='put_back: job and sha256 of the .obj Houdini made of it (files geometry.obj of the sop_graph_job reply); same points and faces'),
        'fade': {'type': 'number', 'minimum': 0, 'maximum': 1e6, 'default': 0, 'description': 'put_back only: metres along the surface, from the border of the part, over which the change grows to full'}}}
    return {'type': 'object', 'required': ['model'], 'additionalProperties': False, 'properties': {
        'model': model,
        'edits': {'type': 'array', 'minItems': 1, 'maxItems': MAX_EDITS, 'items': edit, 'description': 'one after the other; every region is read from the model as it came. Without edits and take: the meshes, their sizes and the joints'},
        'hold': {'type': 'array', 'minItems': 1, 'maxItems': MAX_HOLDS, 'items': _region_schema('a region', False), 'description': 'regions that must not move at all, whatever the edits say'},
        'take': _region_schema('instead of edits: write this region as a small .obj for sop_graph_job (node job_output, format obj, at most %d points)' % HOUDINI_POINTS, False)}}


def _region(value, where, fade=True):
    allowed = WHERE + (('fade',) if fade else ())
    if not isinstance(value, dict) or set(value) - set(allowed) or not set(value) & set(WHERE[:-1]):
        raise CompareRefused(where, 'takes %s, and needs one of the first six' % ', '.join(allowed))
    try:
        out = pv.model_request(dict((k, value[k]) for k in ('meshes', 'box') if k in value), sourced=False)
    except CompareRefused as refused:
        raise CompareRefused(refused.path.replace('model', where, 1), str(refused))
    out.pop('source')
    out['sphere'], out['path'], out['points'], out['bones'], out['seed'] = None, None, None, None, None
    big = 1e6
    if 'sphere' in value:
        one = value['sphere']
        if not isinstance(one, dict) or set(one) != {'center', 'radius'}:
            raise CompareRefused(where + '.sphere', 'needs center and radius')
        out['sphere'] = [pv.vector(one['center'], 3, -big, big, where + '.sphere.center')], _need(one['radius'], 1e-9, big, where + '.sphere.radius')
    if 'path' in value:
        one = value['path']
        if not isinstance(one, dict) or set(one) != {'points', 'radius'} or not isinstance(one['points'], list) or not 2 <= len(one['points']) <= MAX_PATH:
            raise CompareRefused(where + '.path', 'needs points (2 to %d places) and radius' % MAX_PATH)
        out['path'] = [pv.vector(p, 3, -big, big, '%s.path.points[%d]' % (where, n)) for n, p in enumerate(one['points'])], _need(one['radius'], 1e-9, big, where + '.path.radius')
    if 'points' in value:
        one = value['points']
        if not isinstance(one, dict) or not 1 <= len(one) <= 64:
            raise CompareRefused(where + '.points', 'needs {mesh: [[first, last], ...]}')
        for name, rows in one.items():
            if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_RANGES or not all(
                    isinstance(r, list) and len(r) == 2 and all(type(v) is int for v in r) and 0 <= r[0] <= r[1] for r in rows):
                raise CompareRefused('%s.points.%s' % (where, name), 'needs 1 to %d pairs [first, last] of point numbers' % MAX_RANGES)
        out['points'] = one
    if 'bones' in value:
        one = value['bones']
        if not isinstance(one, list) or not 1 <= len(one) <= 64 or not all(isinstance(n, str) for n in one):
            raise CompareRefused(where + '.bones', 'needs 1 to 64 joint names')
        out['bones'] = one
    if 'seed' in value:
        out['seed'] = pv.vector(value['seed'], 3, -big, big, where + '.seed')
    out['fade'] = pv.number(value.get('fade'), 0, big, None, where + '.fade') if fade else 0.
    return out


def _need(value, low, high, where):
    if value is None:
        raise CompareRefused(where, 'needs a number')
    return pv.number(value, low, high, None, where)


def _file(value, where):
    if not isinstance(value, dict) or set(value) != {'job', 'sha256'}:
        raise CompareRefused(where, 'needs job and sha256')
    return pv.source(value, where, pv.FILE, '.obj')


def _edit(value, where):
    if not isinstance(value, dict) or value.get('do') not in FIELDS:
        raise CompareRefused(where + '.do', 'needs one of ' + ', '.join(sorted(FIELDS)))
    do = value['do']
    needed, optional = FIELDS[do]
    needed, optional = (needed, optional + ('fade',)) if do == 'put_back' else (('region',) + needed, optional)
    if set(value) - {'do'} - set(needed + optional) or not set(needed) <= set(value):
        raise CompareRefused(where, '%s needs %s%s' % (do, ', '.join(needed), '; optional ' + ', '.join(optional) if optional else ''))
    out = {'do': do}
    if do == 'put_back':
        return dict(out, part=_file(value['part'], where + '.part'), result=_file(value['result'], where + '.result'), fade=pv.number(value.get('fade'), 0, 1e6, 0., where + '.fade'))
    out['region'] = _region(value['region'], where + '.region')
    if do == 'move':
        out['by'] = pv.vector(value['by'], 3, -1e6, 1e6, where + '.by')
    elif do == 'inflate':
        out['by'] = _need(value['by'], -1e6, 1e6, where + '.by')
    elif do == 'scale':
        out['by'] = pv.vector(value['by'], 3, .001, 1000, where + '.by') if isinstance(value['by'], list) else (_need(value['by'], .001, 1000, where + '.by'),) * 3
    elif do == 'rotate':
        axis = value['axis']
        out['axis'] = {'x': (1., 0., 0.), 'y': (0., 1., 0.), 'z': (0., 0., 1.)}[axis] if axis in ('x', 'y', 'z') else unit(pv.vector(axis, 3, -1e6, 1e6, where + '.axis'))
        if not any(out['axis']):
            raise CompareRefused(where + '.axis', 'needs a direction')
        out['angle'] = math.radians(_need(value['angle'], -360, 360, where + '.angle'))
    elif do == 'smooth':
        out['times'] = value.get('times', 10)
        if type(out['times']) is not int or not 1 <= out['times'] <= MAX_TIMES:
            raise CompareRefused(where + '.times', 'must be a whole number from 1 to %d' % MAX_TIMES)
    out['pivot'] = pv.vector(value['pivot'], 3, -1e6, 1e6, where + '.pivot') if 'pivot' in value else None
    return out


def validate(args):
    if not isinstance(args, dict) or 'model' not in args or set(args) - {'model', 'edits', 'hold', 'take'}:
        raise CompareRefused('', 'mesh_deform takes model and edits or take; optional hold')
    if 'take' in args and ('edits' in args or 'hold' in args):
        raise CompareRefused('take', 'goes alone: take a part, shape it in Houdini, then call again with an edit put_back')
    if not isinstance(args['model'], dict) or set(args['model']) - {'file', 'job', 'sha256'}:
        raise CompareRefused('model', 'takes file or job, with sha256; say what changes with the regions of edits')
    out = {'model': pv.model_request(args['model'])['source'], 'edits': [], 'hold': [], 'take': None}
    for key, most in (('edits', MAX_EDITS), ('hold', MAX_HOLDS)):
        if key in args:
            if not isinstance(args[key], list) or not 1 <= len(args[key]) <= most:
                raise CompareRefused(key, 'needs 1 to %d entries' % most)
            out[key] = [_edit(e, 'edits[%d]' % n) if key == 'edits' else _region(e, 'hold[%d]' % n, False) for n, e in enumerate(args[key])]
    if 'hold' in args and 'edits' not in args:
        raise CompareRefused('hold', 'goes with edits')
    if 'take' in args:
        out['take'] = _region(args['take'], 'take', False)
    return out


# ---- the surface ----------------------------------------------------------------------------------------------------

def _within(p, line, radius):
    """How deep a place lies inside a tube around a line (metres), below 0 outside."""
    best = math.dist(p, line[0])
    for a, b in zip(line, line[1:]):
        w = [y - x for x, y in zip(a, b)]
        size = sum(k * k for k in w)
        t = min(1., max(0., sum((c - x) * k for c, x, k in zip(p, a, w)) / size)) if size else 0.
        best = min(best, math.dist(p, [x + t * k for x, k in zip(a, w)]))
    return radius - best


def _eased(t):
    t = min(1., max(0., t))
    return t * t * (3 - 2 * t)


class Body(object):
    """The model by places: points of one mesh at the same spot are one place, so seams stay closed."""

    def __init__(self, model, read):
        self.model, self.read = model, read
        self.starts, total = {}, 0
        for name, mesh in (read['meshes'] if read else {}).items():
            self.starts[name] = total, len(mesh['P']) // 3
            total += self.starts[name][1]
        self.place_of, self.points_at, self.mesh_at, self.P, ids = [-1] * len(model.points), [], [], [], {}
        for t, mesh in zip(model.triangles, model.mesh_of):
            for v in t:
                if self.place_of[v] < 0:
                    p = model.points[v]
                    key = mesh, round(p[0], WELD), round(p[1], WELD), round(p[2], WELD)
                    k = ids.get(key)
                    if k is None:
                        k = ids[key] = len(self.P)
                        self.P.append(p)
                        self.points_at.append([])
                        self.mesh_at.append(mesh)
                    self.place_of[v] = k
                    self.points_at[k].append(v)
        at = self.place_of
        self.F = [(at[a], at[b], at[c]) for a, b, c in model.triangles]

    def net(self, places):
        """(faces that touch the places, {place: its neighbours} for the places)."""
        faces, near = [], dict((k, set()) for k in places)
        for f in self.F:
            a, b, c = f
            if a in near or b in near or c in near:
                faces.append(f)
                for u, v, w in ((a, b, c), (b, c, a), (c, a, b)):
                    if u in near:
                        near[u].add(v)
                        near[u].add(w)
        for k, row in near.items():
            row.discard(k)
        return faces, near

    def _named(self, region, where):
        """{place: share} of points and bones, None when the region names none."""
        names, out = self.model.names, None
        if region['points'] is not None:
            out = {}
            for name, rows in region['points'].items():
                if name not in names:
                    raise CompareRefused(where + '.points', 'the model has no mesh %s; it has %s' % (name, ', '.join(names[:40])))
                start, count = self.starts.get(name, (0, len(self.model.points)))
                for first, last in rows:
                    if last >= count:
                        raise CompareRefused('%s.points.%s' % (where, name), 'has points 0 to %d' % (count - 1))
                    for v in range(start + first, start + last + 1):
                        k = self.place_of[v]
                        if k >= 0 and names[self.mesh_at[k]] == name:
                            out[k] = 1.
        if region['bones'] is not None:
            if not self.read or not self.read['joints']:
                raise CompareRefused(where + '.bones', 'the model has no bones')
            unknown = sorted(set(region['bones']) - set(self.read['joints']))
            if unknown:
                raise CompareRefused(where + '.bones', 'the model has no joint %s; it has %s' % (', '.join(unknown[:8]), ', '.join(list(self.read['joints'])[:80])))
            share, bones = {}, set(region['bones'])
            for name, mesh in self.read['meshes'].items():
                for v, pairs in enumerate(mesh['influences']):
                    w = sum(x for joint, x in pairs.items() if joint in bones)
                    k = self.place_of[self.starts[name][0] + v]
                    if w > 1e-6 and k >= 0:
                        share[k] = max(share.get(k, 0.), w / (sum(pairs.values()) or 1.))
            out = share if out is None else dict((k, min(w, share[k])) for k, w in out.items() if k in share)
        return out

    def chosen(self, region, where):
        """{place: share of a change it takes}."""
        names = self.model.names
        unknown = (region['meshes'] or set()) - set(names)
        if unknown:
            raise CompareRefused(where + '.meshes', 'the model has no mesh %s; it has %s' % (', '.join(sorted(unknown)), ', '.join(names[:40])))
        meshes = None if region['meshes'] is None else set(n for n, name in enumerate(names) if name in region['meshes'])
        named, low_high, tubes = self._named(region, where), region['box'], [t for t in (region['sphere'], region['path']) if t]
        depth, places = {}, range(len(self.P)) if named is None else named
        for k in places:
            if meshes is not None and self.mesh_at[k] not in meshes:
                continue
            p, row = self.P[k], ()
            if low_high:
                row = (min(min(c - a, b - c) for c, a, b in zip(p, *low_high)),)
                if row[0] < 0:
                    continue
            if tubes:
                row += tuple(_within(p, *t) for t in tubes)
                if min(row) < 0:
                    continue
            depth[k] = row
        if not depth:
            raise CompareRefused(where, 'no points of the model lie there; without edits the reply lists meshes and their sizes')
        fade = region['fade']
        faces = near = None
        if region['seed'] or (fade is None and (low_high or tubes)) or (fade and named is not None):
            faces, near = self.net(depth)
        if region['seed']:
            first = min(depth, key=lambda k: math.dist(self.P[k], region['seed']))
            found, stack = {first}, [first]
            while stack:
                for k in near[stack.pop()]:
                    if k in depth and k not in found:
                        found.add(k)
                        stack.append(k)
            depth = dict((k, depth[k]) for k in found)
        fades = [fade] * 3
        if fade is None:
            cut = near is not None and any(u not in depth for k in depth for u in near[k])
            fades = [f if cut else 0. for f in ([min(b - a for a, b in zip(*low_high)) / 4.] if low_high else []) + [t[1] / 2. for t in tubes]]
        out = {}
        for k, row in depth.items():
            share = min([1.] + [_eased(d / f) for d, f in zip(row, fades) if f])
            out[k] = share if named is None else min(share, named[k])
        if fade and named is not None:
            out = self.faded(out, [k for k in out if any(u not in out for u in near[k])], near, fade)
        return dict((k, w) for k, w in out.items() if w > 0) if any(out.values()) else out

    def faded(self, shares, still, near, fade):
        """Shares that grow from 0 at the still places to full after fade metres along the surface."""
        far, heap = dict((k, 0.) for k in still), [(0., k) for k in still]
        heapq.heapify(heap)
        while heap:
            d, k = heapq.heappop(heap)
            if d > far[k]:
                continue
            for u in near.get(k, ()):
                if u in shares:
                    e = d + math.dist(self.P[k], self.P[u])
                    if e < fade and e < far.get(u, fade):
                        far[u] = e
                        heapq.heappush(heap, (e, u))
        return dict((k, w * _eased(far[k] / fade) if k in far else w) for k, w in shares.items())


def _normals(places, faces, now):
    out = dict((k, (0., 0., 0.)) for k in places)
    for f in faces:
        n = _slope(f, now)
        for k in f:
            if k in out:
                o = out[k]
                out[k] = o[0] + n[0], o[1] + n[1], o[2] + n[2]
    return dict((k, unit(n)) for k, n in out.items())


def _slope(f, now):
    a, b, c = now[f[0]], now[f[1]], now[f[2]]
    return cross((b[0] - a[0], b[1] - a[1], b[2] - a[2]), (c[0] - a[0], c[1] - a[1], c[2] - a[2]))


# ---- edits ----------------------------------------------------------------------------------------------------------

def _apply(edit, shares, body, now):
    """Moves the places of now (a list of all places)."""
    do, by = edit['do'], edit.get('by')
    if do == 'move':
        for k, w in shares.items():
            now[k] = tuple(p + w * m for p, m in zip(now[k], by))
    elif do == 'inflate':
        for k, n in _normals(shares, body.net(shares)[0], now).items():
            now[k] = tuple(p + shares[k] * by * m for p, m in zip(now[k], n))
    elif do == 'smooth':
        near = body.net(shares)[1]
        for _ in range(edit['times']):
            new = {}
            for k, w in shares.items():
                ring = near[k]
                if ring:
                    x, y, z = zip(*[now[u] for u in ring])
                    p, share = now[k], .5 * w
                    new[k] = tuple(a + share * (sum(row) / len(ring) - a) for a, row in zip(p, (x, y, z)))
            for k, p in new.items():
                now[k] = p
    else:
        rows = list(zip(*[now[k] for k in shares]))
        pivot = edit['pivot'] or [(min(r) + max(r)) / 2. for r in rows]
        for k, w in shares.items():
            q = [p - c for p, c in zip(now[k], pivot)]
            if do == 'scale':
                q = [a * (1 + w * (f - 1)) for a, f in zip(q, by)]
            else:
                axis, c, s = edit['axis'], math.cos(w * edit['angle']), math.sin(w * edit['angle'])
                along, side = sum(a * b for a, b in zip(axis, q)) * (1 - c), cross(axis, q)
                q = [a * c + b * s + n * along for a, b, n in zip(q, side, axis)]
            now[k] = tuple(a + b for a, b in zip(q, pivot))


def _order(model):
    """What says that two models have the same points in the same order."""
    flat = array.array('q', (v for t in model.triangles for v in t))
    return hashlib.sha256(b'%d ' % len(model.points) + flat.tobytes()).hexdigest()


def _obj(data, where):
    try:
        points, faces, _, _ = obj_parts(data, look_mesh.MAX_TRIANGLES, look_mesh.MAX_VERTICES)
    except MeshError as refused:
        raise CompareRefused(where, str(refused))
    if any(not math.isfinite(c) for p in points for c in p):
        raise CompareRefused(where, 'has points without a usable place')
    return points, faces


def _put_back(edit, where, body, runs):
    """({place: way}, shares) of a part that was shaped elsewhere."""
    from measurement_report import _file_bytes
    record = os.path.join(runs, edit['part']['job'], PART)
    if not os.path.isfile(record) or os.path.islink(record):
        raise CompareRefused(where + '.part', 'job %s took no part of a model: call mesh_deform with take first' % edit['part']['job'])
    part = cs._read_json(record)
    if part['order'] != _order(body.model):
        raise CompareRefused(where + '.part', 'was taken from a model with other points or faces')
    old, faces = _obj(_file_bytes(edit['part'], where + '.part', runs, None)[0], where + '.part')
    data, label = _file_bytes(edit['result'], where + '.result', runs, None)
    if not label.lower().endswith('.obj'):
        raise CompareRefused(where + '.result', 'needs the .obj of that job: other formats may split or reorder points')
    new, others = _obj(data, where + '.result')
    if len(new) != len(old) or Counter(tuple(sorted(f)) for f in faces) != Counter(tuple(sorted(f)) for f in others):
        raise CompareRefused(where + '.result', 'has %d points and %d faces, the part %d and %d, or other faces: use nodes that keep points and faces (sculpt, xform, bend, smooth ...), no remesh, subdivide, fuse or delete'
                             % (len(new), len(others), len(old), len(faces)))
    noise = NOISE * max(abs(c) for p in old for c in p)
    ways, shares = {}, {}
    for points, p, q in zip(part['points'], old, new):
        k = body.place_of[points[0]]
        shares[k], ways[k] = 1., tuple(b - a for a, b in zip(p, q)) if math.dist(p, q) > noise else (0., 0., 0.)
    near = body.net(shares)[1]
    border = [k for k in shares if any(u not in shares for u in near[k])]
    if edit['fade']:
        shares = body.faded(shares, border, near, edit['fade'])
    return ways, shares


# ---- proof ----------------------------------------------------------------------------------------------------------

def _digest(read, index):
    known = read.setdefault('digests', {})
    if index not in known:
        view = read['document']['bufferViews'][index]
        first = view.get('byteOffset', 0)
        known[index] = hashlib.sha256(memoryview(read['blob'])[first:first + view['byteLength']]).hexdigest()
    return known[index]


def _raw(read, index):
    """The bytes of an accessor and what they mean."""
    document, accessor = read['document'], read['document']['accessors'][index]
    parts = [accessor.get(k) for k in ('componentType', 'type', 'count', 'normalized')]
    for holder in [accessor] + [accessor.get('sparse', {}).get(k, {}) for k in ('indices', 'values')]:
        if 'bufferView' in holder:
            parts += [holder.get('byteOffset', 0), document['bufferViews'][holder['bufferView']].get('byteStride'), _digest(read, holder['bufferView'])]
    return parts


def _plain(read, value):
    """A material with its pictures in place of their numbers."""
    document = read['document']
    if isinstance(value, list):
        return [_plain(read, v) for v in value]
    if not isinstance(value, dict):
        return value
    out = dict((k, _plain(read, v)) for k, v in value.items())
    if type(value.get('index')) is int and value['index'] < len(document.get('textures', [])):
        texture = document['textures'][value['index']]
        image = dict(document['images'][texture['source']]) if 'source' in texture else {}
        if 'bufferView' in image:
            image['sha256'] = _digest(read, image.pop('bufferView'))
        out['index'] = image, document['samplers'][texture['sampler']] if 'sampler' in texture else None
    return out


def _kept_of(read):
    """Everything of a .glb that must be the same afterwards, by what it is."""
    document = read['document']
    out = {'faces': [], 'uv_colours_and_weights': [], 'morphs': [], 'materials': [], 'animations': [], 'bones': (read['joints'], read['worlds'], read['parents'])}
    for node in document['nodes']:
        for p in document['meshes'][node['mesh']]['primitives'] if 'mesh' in node else ():
            out['faces'].append((p.get('mode', 4), _raw(read, p['indices']) if 'indices' in p else None))
            out['uv_colours_and_weights'].append(dict((k, _raw(read, i)) for k, i in p['attributes'].items() if k not in ('POSITION', 'NORMAL')))
            out['morphs'].append([dict((k, _raw(read, i)) for k, i in t.items()) for t in p.get('targets', [])])
            out['materials'].append(_plain(read, document['materials'][p['material']]) if 'material' in p else None)
        out['morphs'].append(document['meshes'][node['mesh']].get('extras') if 'mesh' in node else None)
    for a in document.get('animations', []):
        out['animations'].append((a.get('name'), a['channels'], [(s.get('interpolation'), _raw(read, s['input']), _raw(read, s['output'])) for s in a['samplers']]))
    return out


def _lines(data):
    """The lines of an .obj without its normals, faces as numbers of points and uv."""
    out, counts = [], [0, 0, 0]
    for line in data.splitlines():
        fields = line.split(b'#')[0].split()
        head = fields[0] if fields else b''
        if head == b'vn':
            counts[2] += 1
        elif head == b'f':
            out.append(tuple(tuple(mesh_edit._numbers(c, counts)[:2]) for c in fields[1:]))
        elif head == b'v':
            counts[0] += 1
            out.append((b'v',) + tuple(fields[4:]))
        else:
            counts[1] += head == b'vt'
            out.append(line)
    return out


def proof(data, new, model, points, moving):
    """Reads the new file again: what stayed the same, and that every point is where it should be; CompareRefused when not."""
    if data[:4] == b'glTF':
        one, two = (cs.read_skinned(d, triangles=False, most=look_mesh.MAX_VERTICES) for d in (data, new))
        before, after = _kept_of(one), _kept_of(two)
        one['cache'] = two['cache'] = None
        kept = [k for k in before if before[k] == after[k]]
        lost = [k for k in before if k not in kept]
        # as stored: the points that do not move must not differ by a single bit
        still, at = 0, 0
        for name, mesh in one['meshes'].items():
            P, Q = mesh['P'], two['meshes'][name]['P']
            for v in range(len(P) // 3):
                still += (at + v) not in moving and P[3 * v:3 * v + 3] != Q[3 * v:3 * v + 3]
            at += len(P) // 3
        there = [p for mesh in two['meshes'].values() for f in (cs._skinned(mesh, two['joints']),) for p in zip(f[::3], f[1::3], f[2::3])]
    else:
        lost = [] if _lines(data) == _lines(new) else ['faces, uv or other lines']
        kept = ['faces', 'uv', 'all_other_lines']
        there = look_mesh.load(new, 'new.obj').points
        still = sum(v not in moving and p != q for v, (p, q) in enumerate(zip(model.points, there)))
    size = max(1e-3, max(abs(c) for p in points for c in p))
    miss = max(math.dist(p, q) for p, q in zip(points, there)) if len(there) == len(points) else math.inf
    if lost or still or miss > 2e-6 * size:
        raise CompareRefused('model', 'the new file did not pass its check, so it was not kept: changed %s; %d points outside the region moved; a point is %.3g m off' % (', '.join(lost) or 'nothing else', still, miss))
    return {'same': kept, 'points_that_stayed': len(points) - len(moving), 'of_these_moved': 0, 'largest_miss': float('%.2g' % miss)}


# ---- tool -----------------------------------------------------------------------------------------------------------

def compact(reply):
    """What an AI needs first of a reply."""
    out = dict((k, reply[k]) for k in ('job', 'file', 'sha256', 'delivered_to_export_folder', 'points', 'part_points', 'part_faces', 'moved_points', 'largest_move', 'turned_faces', 'next', 'warnings') if k in reply)
    if 'checked' in reply:
        out['checked'] = 'all else the same: ' + ', '.join(reply['checked']['same'])
    if 'meshes' in reply:
        out['meshes'], out['bones'] = reply['meshes'][:24], reply['bones'][:40]
    return out


def _listing(body):
    rows = {}
    for k, p in enumerate(body.P):
        row = rows.setdefault(body.mesh_at[k], [0, list(p), list(p)])
        row[0] += len(body.points_at[k])
        for n in range(3):
            row[1][n], row[2][n] = min(row[1][n], p[n]), max(row[2][n], p[n])
    faces = Counter(body.model.mesh_of)
    joints = list(body.read['joints']) if body.read else []
    return {'triangles': len(body.model.triangles), 'mesh_count': len(rows), 'bone_count': len(joints), 'bones': joints[:LISTED * 4],
            'meshes': [{'name': body.model.names[m], 'points': n, 'triangles': faces[m], 'low': [round(c, 4) for c in low], 'high': [round(c, 4) for c in high]} for m, (n, low, high) in list(rows.items())[:LISTED]]}


def _take(body, region, args, label, runs):
    shares = body.chosen(region, 'take')
    faces = [f for f in body.F if f[0] in shares and f[1] in shares and f[2] in shares and len(set(f)) == 3]
    if not faces:
        raise CompareRefused('take', 'holds no whole face')
    places = sorted(set(k for f in faces for k in f))
    number = dict((k, n + 1) for n, k in enumerate(places))
    data = ('\n'.join(['v %.9g %.9g %.9g' % tuple(body.P[k]) for k in places] + ['f %d %d %d' % tuple(number[k] for k in f) for f in faces]) + '\n').encode()
    reply = mesh_edit.save(data, 'part', args, runs, {'points': len(places)})
    with open(os.path.join(runs, reply['job'], PART), 'x', encoding='utf-8') as out:
        json.dump({'order': _order(body.model), 'points': [body.points_at[k] for k in places]}, out)
    reply.update(model=label, part_points=len(places), part_faces=len(faces), warnings=[],
                 next='sop_graph_job: job_output {job, sha256, format obj, max_points %d}, then nodes that keep points and faces, delivery hip_bgeo_obj; then mesh_deform on the same model with the edit put_back {part: this job and sha256, result: its job and the sha256 of geometry.obj}' % len(places))
    if len(places) > HOUDINI_POINTS:
        reply['warnings'].append('%d points are more than a node of sop_graph_job takes (%d): take a smaller region, or several one after the other' % (len(places), HOUDINI_POINTS))
    return reply


def run(args, runs, import_folder=None):
    """The mesh_deform reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    spec = validate(args)
    data, label = _file_bytes(spec['model'], 'model', runs, import_folder)
    try:
        model = look_mesh.load(data, label, textures_of=())
        read = cs.read_skinned(data, triangles=False, most=look_mesh.MAX_VERTICES) if data[:4] == b'glTF' else None
    except look_mesh.LookError as refused:
        raise CompareRefused('model', str(refused))
    body = Body(model, read)
    if spec['take']:
        return dict(_take(body, spec['take'], args, label, runs), points=len(model.points), started_houdini=False)
    if not spec['edits']:
        return dict(_listing(body), model=label, points=len(model.points), warnings=[], started_houdini=False)
    now, touched, report, warnings = list(body.P), {}, [], []
    held = set()
    for n, region in enumerate(spec['hold']):
        held |= set(body.chosen(region, 'hold[%d]' % n))
    for n, edit in enumerate(spec['edits']):
        where, before = 'edits[%d]' % n, None
        if edit['do'] == 'put_back':
            ways, shares = _put_back(edit, where, body, runs)
        else:
            shares = body.chosen(edit['region'], where + '.region')
        shares = dict((k, w) for k, w in shares.items() if k not in held)
        if not any(shares.values()):
            raise CompareRefused(where, 'moves nothing: hold covers its whole region, or fade is too long')
        before = dict((k, now[k]) for k in shares)
        if edit['do'] == 'put_back':
            for k, w in shares.items():
                now[k] = tuple(p + w * m for p, m in zip(now[k], ways[k]))
        else:
            _apply(edit, shares, body, now)
        report.append({'do': edit['do'], 'points': sum(len(body.points_at[k]) for k in shares), 'full': sum(len(body.points_at[k]) for k, w in shares.items() if w > .999),
                       'largest_move': round(max(math.dist(now[k], p) for k, p in before.items()), 6)})
        touched.update(before)
    gone = [k for k in touched if math.dist(now[k], body.P[k]) > mesh_edit.STILL]
    if not gone:
        warnings.append('nothing moved, so no file was written')
        return {'model': label, 'points': len(model.points), 'edits': report, 'warnings': warnings, 'started_houdini': False}
    if any(not math.isfinite(c) or abs(c) > 1e7 for k in gone for c in now[k]):
        raise CompareRefused('edits', 'send points farther than 1e7 m away')
    points, moving = list(model.points), set()
    for k in touched:
        if now[k] == body.P[k]:
            continue
        way = [b - a for a, b in zip(body.P[k], now[k])]
        for v in body.points_at[k]:           # by the way, not to one place: points at a place may differ in the last digits
            points[v] = tuple(p + w for p, w in zip(points[v], way))
            moving.add(v)
    tangents = data[:4] == b'glTF' and any('TANGENT' in p['attributes'] for m in read['document']['meshes'] for p in m['primitives'])
    read = body.read = model.uv = None             # the file is read again below: large ones need the memory
    written, notes = mesh_edit.write(data, model, points)
    checked = proof(data, written, model, points, moving)
    warnings += notes + _look(body, gone, now)
    if tangents:
        warnings.append('the file has stored tangents, which stay as they were: when a normal map looks wrong there, let the engine make new ones')
    reply = dict(mesh_edit.save(written, mesh_edit.stem(label), args, runs), model=label, points=len(model.points), moved_points=sum(len(body.points_at[k]) for k in gone),
                 largest_move=round(max(math.dist(now[k], body.P[k]) for k in gone), 6), edits=report, checked=checked)
    reply['turned_faces'] = turned = _turned(body, gone, now)
    if turned:
        warnings.append('%d faces fold over: use a longer fade, a smaller change, or smooth' % turned)
    reply.update(warnings=warnings, started_houdini=False)
    return reply


def _look(body, gone, now):
    """Warnings about a step where the change ends."""
    gone, near = set(gone), body.net(gone)[1]
    steep = 0
    for k in gone:
        way = math.dist(now[k], body.P[k])
        steep += any(u not in gone and way > STEEP * max(math.dist(body.P[k], body.P[u]), 1e-12) for u in near[k])
    return ['the change ends in a step at %d places at the border of the region: give a longer fade' % steep] if steep else []


def _turned(body, gone, now):
    """Faces that look against the surface around them, and did not before."""
    faces, _ = body.net(gone)
    places = set(k for f in faces for k in f)
    one, two = _normals(places, faces, body.P), _normals(places, faces, now)

    def against(f, at, normals):
        n = _slope(f, at)
        return sum(a * sum(normals[k][i] for k in f) for i, a in enumerate(n)) < 0
    return sum(against(f, now, two) and not against(f, body.P, one) for f in faces)
