"""projection_check: what did laying a shape onto a surface do to it: tilt and gap of the same faces before and after.  No Houdini.

before and after are the same mesh (points and faces in the same order) before and after it was projected, wrapped or fitted.  For each
region the faces are measured in both: how far each face turned, how far it leans against the surface under it, how large the gap to the
surface is.  What was so in the source already is told apart from what the projection did.  Python 3 (parent).
"""
import hashlib
import math

import picture_views as pv
import variation_check as vc
from compare_skinned import CompareRefused
from surface_query import Surface

KEYS = {'before', 'after', 'surface', 'regions', 'reach', 'max_tilt', 'gap'}
MAX_REGIONS, MAX_FACES, LISTED = 32, 60000, 3
TINY = 1e-14        # square metres (twice the area) of a face without a direction


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    part = vc.tool_schema()['properties']['fixed']['items']['properties']['region']
    source = lambda text: {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'description': text, 'properties': {
        'file': {'type': 'string', 'maxLength': 96}, 'job': {'type': 'string', 'pattern': vc.cs.JOB.pattern}, 'sha256': {'type': 'string', 'pattern': vc.cs.HEX.pattern},
        'morphs': {'type': 'object', 'additionalProperties': {'type': 'number'}, 'description': '{morph: strength} set in this file'}}}
    return {'type': 'object', 'required': ['before', 'after', 'regions'], 'additionalProperties': False, 'properties': {
        'before': source('the .glb or .obj before the projection'), 'after': source('the same mesh after it, points and faces in the same order'),
        'surface': source('file that holds the surface; default after'),
        'regions': {'type': 'array', 'minItems': 1, 'maxItems': MAX_REGIONS, 'items': {'type': 'object', 'required': ['name', 'part', 'on'], 'additionalProperties': False, 'properties': {
            'name': {'type': 'string', 'minLength': 1, 'maxLength': 64}, 'part': dict(part, description='the projected faces, chosen in before: meshes, box, faces'),
            'on': dict(part, description='the surface they were laid on, chosen in surface')}}},
        'reach': {'type': 'number', 'exclusiveMinimum': 0, 'maximum': 100, 'description': 'metres searched for the surface; default a tenth of the size of all parts, at least 2 cm'},
        'max_tilt': {'type': 'number', 'minimum': 0, 'maximum': 180, 'default': 30, 'description': 'degrees a face may turn against the surface through the projection'},
        'gap': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2, 'description': '[smallest, largest] distance from the surface that is right afterwards, metres; below 0 inside'}}}


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or not {'before', 'after', 'regions'} <= set(args):
        raise CompareRefused('', 'projection_check takes before, after, regions and optional surface, reach, max_tilt, gap')
    spec = {}
    for side in ('before', 'after', 'surface'):
        if side in args:
            vc._object(args[side], side, ('sha256',), ('file', 'job', 'morphs'))
            spec[side] = vc._model(args[side], side)
    rows, seen = args['regions'], set()
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_REGIONS:
        raise CompareRefused('regions', 'needs 1 to %d regions' % MAX_REGIONS)
    spec['regions'] = []
    for n, row in enumerate(rows):
        where = 'regions[%d]' % n
        vc._object(row, where, ('name', 'part', 'on'))
        spec['regions'].append({'name': vc._name(row['name'], where + '.name', seen), 'where': where, 'part': vc._region(row['part'], where + '.part'), 'on': vc._region(row['on'], where + '.on')})
    spec['reach'] = pv.number(args.get('reach'), 1e-6, 100, None, 'reach')
    spec['max_tilt'] = pv.number(args.get('max_tilt'), 0, 180, 30., 'max_tilt')
    spec['gap'] = None
    if 'gap' in args:
        spec['gap'] = pv.vector(args['gap'], 2, -100, 100, 'gap')
        if spec['gap'][0] > spec['gap'][1]:
            raise CompareRefused('gap', 'needs the smallest distance first')
    return spec


# ---- measuring ------------------------------------------------------------------------------------------------------

def _normal(P, corners):
    a, b, c = (P[v] for v in corners)
    u, v = [q - p for p, q in zip(a, b)], [q - p for p, q in zip(a, c)]
    n = u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]
    size = math.hypot(*n)
    return (tuple(c / size for c in n) if size > TINY else None), size / 2.


def _angle(a, b):
    return math.degrees(math.acos(max(-1., min(1., sum(p * q for p, q in zip(a, b))))))


class _Side(object):
    """The part in one state over the surface: for each face (normal, area, lean, gap) and the gap of each point."""

    def __init__(self, P, faces, triangles, surface, reach):
        self.faces, self.away = [], 0
        self.points = {}
        for v in sorted(set(v for t in faces for v in triangles[t])):
            self.points[v] = self._gap(surface.nearest(P[v], reach))
        for t in faces:
            corners = triangles[t]
            normal, area = _normal(P, corners)
            middle = [sum(P[v][k] for v in corners) / 3. for k in range(3)]
            got = surface.nearest(middle, reach)
            gaps = [g for g in [self._gap(got)] + [self.points[v] for v in corners] if g is not None]
            self.away += got is None
            self.faces.append((normal, area, _angle(normal, surface.normal(got[1])) if normal and got else None, min(gaps, default=None), max(gaps, default=None), middle))

    @staticmethod
    def _gap(got):
        return None if got is None else got[0] * (got[3] or 1)          # beside the border of the surface there is no inside

    def summary(self):
        leans, gaps = [f[2] for f in self.faces if f[2] is not None], [f[k] for f in self.faces for k in (3, 4) if f[k] is not None]
        middle = [g for g in self.points.values() if g is not None]
        out = {}
        if leans:
            out['lean'] = {'mean': round(sum(leans) / len(leans), 2), 'largest': round(max(leans), 2)}
        if gaps:
            out['gap'] = {'smallest': round(min(gaps), 6), 'mean': round(sum(middle) / len(middle), 6) if middle else None, 'largest': round(max(gaps), 6)}
        if self.away:
            out['faces_beyond_reach'] = self.away
        return out


def _region(files, places, row, spec, reach):
    before, after, ground = files
    part = vc._faces(before, places[0], row['part'])
    on = vc._faces(ground, places[2], row['on'])
    if ground is after and set(part) & set(on):
        raise CompareRefused(row['where'], 'part and on share faces')
    if len(part) > MAX_FACES:
        raise CompareRefused(row['where'] + '.part', 'has %d faces, more than %d: take a smaller region' % (len(part), MAX_FACES))
    numbers = sorted(set(v for t in on for v in ground.triangles[t]))
    index = dict((v, k) for k, v in enumerate(numbers))
    P = [places[2][v] for v in numbers]
    surface = Surface(P, [tuple(index[v] for v in ground.triangles[t]) for t in on])
    if not surface.triangles:
        raise CompareRefused(row['where'] + '.on', 'has no face with area')
    surface.place(P, max(2. * surface.edge, reach / 10., 1e-9))
    one, two = (_Side(p, part, before.triangles, surface, reach) for p in places[:2])
    if two.away == len(part):
        raise CompareRefused(row['where'], 'after the projection no face lies within %g m of the surface: raise reach or look at on' % reach)
    kinds, worst, turns, spread = {}, {}, [], [math.inf, 0.]
    low, high = spec['gap'] or (-math.inf, math.inf)

    def note(kind, k, size, **values):
        kinds[kind] = kinds.get(kind, 0) + 1
        worst.setdefault(kind, []).append((-size, k, values))
    for k, (old, new) in enumerate(zip(one.faces, two.faces)):
        if old[0] and not new[0]:
            note('lost_its_area', k, old[1])
        elif old[0]:
            turn = _angle(old[0], new[0])
            turns.append(turn)
            spread = [min(spread[0], new[1] / old[1]), max(spread[1], new[1] / old[1])]
            if new[2] is not None and new[2] > spec['max_tilt']:
                if old[2] is None:
                    if turn > spec['max_tilt']:
                        note('tilted_by_projection', k, new[2], lean=[None, round(new[2], 1)], turned=round(turn, 1))
                    else:
                        note('tilted_already', k, new[2], lean=[None, round(new[2], 1)], turned=round(turn, 1))
                else:
                    kind = 'tilted_by_projection' if new[2] - old[2] > spec['max_tilt'] else 'tilted_already'
                    note(kind, k, new[2], lean=[round(old[2], 1), round(new[2], 1)], turned=round(turn, 1))
        if spec['gap'] and new[3] is not None:
            wrong = lambda f: f[3] is not None and (f[3] < low or f[4] > high)
            if wrong(new):
                near = low - new[3] > new[4] - high
                note('%s_%s' % ('too_near' if near else 'too_far', 'already' if wrong(old) else 'by_projection'), k, max(low - new[3], new[4] - high),
                     gap=[None if old[3] is None else round(old[3 if near else 4], 6), round(new[3 if near else 4], 6)])
    bad = [k for k in kinds if k == 'lost_its_area' or k.endswith('by_projection') or k.startswith('too_')]
    out = {'name': row['name'], 'ok': not bad and not two.away, 'faces': len(part), 'before': one.summary(), 'after': two.summary()}
    if turns:
        out['turned'] = {'mean': round(sum(turns) / len(turns), 2), 'largest': round(max(turns), 2)}
        out['area'] = [round(spread[0], 4), round(spread[1], 4)]
    if kinds:
        out['found'] = kinds
        out['worst'] = {}
        for kind, rows in worst.items():
            out['worst'][kind] = [dict({'face': [before.names[before.mesh_of[part[k]]], before.face_of[part[k]]], 'at': [round(c, 5) for c in two.faces[k][5]]}, **values)
                                  for _, k, values in sorted(rows, key=lambda r: r[:2])[:LISTED]]
    return out


# ---- the tool -------------------------------------------------------------------------------------------------------

def run(args, runs, import_folder=None):
    """The projection_check reply (CompareRefused for a request or file refusal)."""
    from measurement_report import _file_bytes
    spec, files, places, inputs, warnings = validate(args), [], [], {}, []
    for side in ('before', 'after', 'surface'):
        if side not in spec:
            files.append(files[1])
            places.append(places[1])
            continue
        data, label = _file_bytes(spec[side]['source'], side, runs, import_folder)
        model = vc.File(data, label, side)
        missing = model.missing(spec[side]['morphs'])
        if missing:
            raise CompareRefused(side + '.morphs', 'the file has no morph %s; it has %s' % (missing[0], ', '.join(sorted(model.targets)[:40]) or 'none'))
        files.append(model)
        places.append(model.placed(spec[side]['morphs']))
        inputs[side] = {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}
    other = files[0].same_faces(files[1])
    if other:
        raise CompareRefused('after', other + ': the same faces can only be compared in files with the same points and faces in the same order')
    reach = spec['reach']
    if reach is None:
        chosen = set(v for row in spec['regions'] for t in vc._faces(files[0], places[0], row['part']) for v in files[0].triangles[t])
        box = list(zip(*[places[0][v] for v in chosen]))
        reach = max(.02, .1 * math.dist([min(c) for c in box], [max(c) for c in box]))
    rows = [_region(files, places, row, spec, reach) for row in spec['regions']]
    for row in rows:
        if row['before'].get('faces_beyond_reach'):
            warnings.append('%s: before the projection %d faces lay farther than reach (%.3g m) from the surface, so their lean and gap there are not known' % (row['name'], row['before']['faces_beyond_reach'], reach))
        if row['after'].get('faces_beyond_reach'):
            warnings.append('%s: %d faces still lie farther than reach (%.3g m) from the surface' % (row['name'], row['after']['faces_beyond_reach'], reach))
    return {'ok': all(r['ok'] for r in rows), 'regions': rows, 'inputs': inputs, 'settings': {'reach': round(reach, 6), 'max_tilt': spec['max_tilt'], 'gap': spec['gap']}, 'warnings': warnings, 'started_houdini': False,
            'note': 'Metres and degrees. lean: angle between a face and the surface under its middle; turned: how far a face turned from before to after; area: [smallest, largest] share of its old area a face has; '
                    'gap: signed distance of corners and middles of the faces, below 0 inside the surface. Two values are [before, after]. *_already: the source was so before; *_by_projection: '
                    'it came with the projection. Steep walls of a raised part lean in the source too and are no fault.'}


def compact(reply):
    out = dict((k, v) for k, v in reply.items() if k in ('ok', 'warnings', 'inputs'))
    out['good'] = [r['name'] for r in reply['regions'] if r['ok']]
    out['bad'] = [dict((k, v) for k, v in dict(r, worst=dict((k, v[0]) for k, v in r.get('worst', {}).items())).items() if k != 'ok') for r in reply['regions'] if not r['ok']]
    return out
