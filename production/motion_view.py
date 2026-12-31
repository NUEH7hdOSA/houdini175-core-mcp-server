"""motion_view: a page that plays a character's motions and colours where clothes and body go through each other.

The findings are those of clothes_check (the same request, the same rules, looked at once more), so the page shows a person
what the numbers mean: a strip of all times with the depth at each, the places sorted by depth, and one click to the
worst moment with the camera on the place.  There the person marks what to repair and what is fine; the page makes the
text for the AI.  One HTML file without network access (view_page.py).  Nothing is changed and no Houdini starts.
Python 3 (parent).
"""
import hashlib
import json
import os

import clothes_check as cc
import review_store
from compare_skinned import CompareRefused
from number_arrays import packed
from surface_query import _normal
from uv_view import PAGES, show
from view_page import page, read_asset

KEYS = {'skin', 'body', 'clothes', 'motions', 'joints', 'fps', 'tolerance', 'cover', 'reach', 'open'}
MAX_PLACES = 60    # on the page
TOLD = 8           # in the reply
UNJUDGED = ('mostly_not_judged', 'under_the_body_at_rest', 'clothes_with_own_bones')


def tool_schema():
    schema = cc.tool_schema()
    return dict(schema, properties=dict(
        dict((k, v) for k, v in schema['properties'].items() if k in KEYS),
        open={'type': 'boolean', 'default': True, 'description': "show the page in the user's default browser"}))


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'skin', 'body', 'clothes'} <= set(args):
        raise CompareRefused('', 'motion_view takes skin, body, clothes and optional ' + ', '.join(sorted(KEYS - {'skin', 'body', 'clothes'})))
    if type(args.get('open', True)) is not bool:
        raise CompareRefused('open', 'needs true or false')
    return cc.validate(dict((k, v) for k, v in args.items() if k != 'open'))


class Record(object):
    """Every finding of a scan: how deep each triangle is at each time, and the deepest moment of each place.

    A place is one garment at one joint of the body in one motion; loose cloth that a limb went through has no joint."""

    def __init__(self, body, clothes, times):
        self.body, self.clothes, self.times = body, clothes, times
        self.parts = [body] + clothes
        self.near = []
        for part in self.parts:
            near = {}
            for t, corners in enumerate(part.surface.triangles):
                for v in corners:
                    near.setdefault(v, []).append(t)
            self.near.append(near)
        self.depth = [{} for _ in self.parts]       # part -> {(time, triangle): depth}
        self.places = {}

    def _paint(self, part, n, triangles, depth):
        own = self.depth[part]
        for t in triangles:
            if depth > own.get((n, t), 0.):
                own[(n, t)] = depth

    def _joint(self, face):
        return cc._joint_of(self.body.rows[self.body.surface.triangles[face][0]][1])

    def _place(self, n, k, joint, depth, kind, where):
        place = self.places.setdefault((k, self.times[n][0], joint), {'depth': 0., 'times': set()})
        place['times'].add(n)
        if depth > place['depth']:
            at, normal, rest = where()
            place.update(depth=depth, sample=n, kind=kind, at=at, normal=normal, rest=rest)

    def inside(self, n, k, members, face, bary, depth):
        for v in members:
            self._paint(k + 1, n, self.near[k + 1].get(v, ()), depth)
        self._paint(0, n, (face,), depth)      # the garment is out of sight there: the skin over it shows the place
        surface = self.body.surface
        self._place(n, k, self._joint(face), depth, 'inside', lambda: (surface.point(face, bary), surface.normal(face), surface.point(face, bary, self.body.rest)))

    def through(self, n, k, members, posed, depth):
        """Loose cloth on the wrong side of a limb: one place for the garment, since the whole cloth is off there."""
        garment, v = self.clothes[k], members[0]
        for m in members:
            self._paint(k + 1, n, self.near[k + 1].get(m, ()), depth)
        corners = garment.surface.triangles[self.near[k + 1][v][0]]
        self._place(n, k, None, depth, 'through', lambda: (posed[v], _normal(*[posed[c] for c in corners]) or (0., 0., 1.), garment.rest[v]))

    def showing(self, n, k, v, face, depth):
        faces = self.near[0][v]
        self._paint(0, n, faces, depth)
        garment = self.clothes[k]
        turn = -1. if garment.flipped else 1.
        self._place(n, k, self._joint(faces[0]), depth, 'showing', lambda: (
            self.body.surface.P[v], tuple(turn * c for c in garment.surface.normal(face)), self.body.rest[v]))

    def listed(self):
        """The places, the deepest first."""
        out = []
        for (k, motion, joint), p in self.places.items():
            t = self.times[p['sample']][1]
            out.append({'mesh': self.clothes[k].item['mesh'], 'garment': k, 'motion': motion, 'joint': joint, 'kind': p['kind'], 'depth': round(p['depth'], 6),
                        'time': round(t, 4), 'sample': p['sample'], 'times': len(p['times']), 'at': [round(c, 5) for c in p['at']],
                        'normal': [round(c, 4) for c in p['normal']], 'at_rest': [round(c, 5) for c in p['rest']]})
        return sorted(out, key=lambda p: (-p['depth'], p['sample'], p['garment'], p['joint'] or ''))


def _shape(part, name, joints, depth, count):
    """One part as the page reads it.  joints collects the matrices that are asked for."""
    held, which, share = [], [], []
    for _, pairs in part.rows:
        held.append(len(pairs))
        for j, w in pairs:
            which.append(joints.setdefault(j, len(joints)))
            share.append(w)
    starts, triangles, depths = [0] * (count + 1), [], []
    for (n, t), d in sorted(depth.items()):
        starts[n + 1] += 1
        triangles.append(t)
        depths.append(d)
    for n in range(count):
        starts[n + 1] += starts[n]
    return {'name': name, 'points': packed('f', [c for p, _ in part.rows for c in p]), 'held': packed('H', held), 'joints': packed('H', which), 'shares': packed('f', share),
            'triangles': packed('I', [v for t in part.surface.triangles for v in t]),
            'found': {'starts': packed('I', starts), 'triangles': packed('I', triangles), 'depths': packed('f', depths)}}


def page_data(title, got, record, listed, findings, source):
    joints, count = {}, len(got.times)
    parts = [_shape(part, name, joints, depth, count) for part, name, depth in zip(
        record.parts, [', '.join(dict.fromkeys(got.body.names))] + [g.item['mesh'] for g in got.clothes], record.depth)]
    matrices = []       # of every time, and of the pose at rest
    for row in [cc._Matrices(got.read, worlds) for _, _, worlds in got.times] + [cc.rest_matrices(got.read)]:
        for joint in joints:       # in the order of their numbers
            m = row[joint]
            matrices += [m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10], m[12], m[13], m[14]]
    return {'title': title, 'about': review_store.ABOUT, 'source': source, 'parts': parts, 'joints': len(joints), 'matrices': packed('f', matrices), 'times': [round(t, 4) for _, t, _ in got.times],
            'motions': [{'name': m['label'], 'ready': 'ready' in m, 'count': m['times']} for m in got.came], 'places': listed[:MAX_PLACES], 'more_places': max(0, len(listed) - MAX_PLACES),
            'tolerance': got.ready['tolerance'], 'tall': got.ready['tall'], 'reach': got.ready['reach'], 'unjudged': [f for f in findings if f in UNJUDGED]}


def build_page(data):
    return page(data['title'], read_asset('motion_view.html'), [read_asset('view3d.js'), read_asset('motion_view.js')],
                read_asset('uv_view.css') + read_asset('motion_view.css'), {'motion': data})


def run(args, runs, import_folder=None):
    """The motion_view reply (CompareRefused for a request or file refusal)."""
    spec = validate(args)
    asked = dict((k, v) for k, v in args.items() if k != 'open')
    got = cc.Prepared(asked, spec, runs, import_folder)
    record = Record(got.body, got.clothes, got.times)
    found, _ = cc._scan(got.read, got.body, got.clothes, got.times, got.ready, watch=record)
    listed, findings = cc._report(got.body, got.clothes, found, spec['tolerance'])
    places = record.listed()
    text = build_page(page_data(got.skin['source'], got, record, places, findings, dict(spec['skin']))).encode('utf-8')
    folder = os.path.join(runs, PAGES)
    os.makedirs(folder, exist_ok=True)
    name = 'motion_%s.html' % hashlib.sha256(json.dumps(asked, sort_keys=True).encode('utf-8')).hexdigest()[:32]
    path = os.path.join(folder, name)
    with open(path, 'wb') as stream:
        stream.write(text)
    reply = {'ok': cc._passed(got.clothes, found, spec['tolerance']), 'page': 'runs/%s/%s' % (PAGES, name), 'opened': show(path, args.get('open', True)), 'findings': findings,
             'places_found': len(places), 'places': [dict((k, p[k]) for k in ('mesh', 'joint', 'kind', 'depth', 'motion', 'time', 'at_rest')) for p in places[:TOLD]],
             'not_judged': [{'mesh': c['mesh'], 'judged_vertices': c['judged_vertices'], 'vertices': c['vertices']} for c in listed if 2 * c['judged_vertices'] < c['vertices']],
             'times_checked': len(got.times), 'motions': got.came, 'skin': got.skin, 'settings': dict((k, round(got.ready[k], 5)) for k in ('tolerance', 'cover', 'reach', 'fps')),
             'page_sha256': hashlib.sha256(text).hexdigest(), 'page_bytes': len(text), 'started_houdini': False, 'warnings': [],
             'note': 'Metres and seconds. places: a garment at a joint of the body in one motion, at its deepest moment, the deepest first; kind inside: the garment is in the body, '
                     'showing: the body came out in front of it, through: a limb went through loose cloth (depth is at most reach there). The rules are those of clothes_check. '
                     'The page is one file that also opens on another computer. The user marks places and writes notes on it, and gives back a text, or a JSON file that review_import reads without a review id.'}
    if spec['fps'] != got.asked:
        reply['warnings'].append('the meshes are heavy, so fps was lowered from %g to %g: fast motions may hide something between two times' % (got.asked, spec['fps']))
    if not reply['opened'] and args.get('open', True):
        reply['warnings'].append('no browser took the page: tell the user the file, below the production folder of this server')
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('skin', 'settings', 'motions', 'note', 'page_bytes'))
