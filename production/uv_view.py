"""uv_view: a page that shows a uv layout as a 2D map beside the 3D model, with both tied by island and face.

The page is one HTML file without network access (view_page.py).  A sop_graph_job with a uv_auto node writes it as
artifacts/uv/<node>.html from what the worker measured; the uv_view tool opens that page, or makes one for any
triangle GLB of the import folder or of an earlier verified job.  Nothing is changed and no Houdini starts.
Python 3 (parent).
"""
import hashlib
import math
import os
import re
import webbrowser

import compare_skinned as cs
import uv_measure
from compare_skinned import CompareRefused
from number_arrays import packed
from view_page import page, read_asset

PAGES = 'pages'            # below runs/: pages of files that are not from a uv_auto job
MAX_FACES = 200000
MAX_PARTS = 64
NODE = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')


def pattern(faces, rings, points, seed, measured=None):
    """One layout as the page reads it."""
    flat = [v for ring in rings for c in ring for v in c[:2]]
    inside = min(flat) >= 0 and max(flat) <= 1
    return {'seed': seed, 'measure': measured or uv_measure.measure(faces, rings, points),
            'uv': packed('H', [int(round(v * 65535)) for v in flat]) if inside else packed('f', flat),
            'islands': packed('I', uv_measure.islands(faces, rings)),
            'stretch': packed('f', uv_measure.stretch(faces, rings, points)),
            'borders': packed('I', [v for pair in uv_measure.borders(faces, rings) for v in pair])}


def part(name, faces, points, patterns, chosen=0, node='', settings=None, tried=(0, 1)):
    """tried: seed and tries of the node; the seeds after them are new, also when the last ones only repeated others."""
    return {'next': min(9999, sum(tried)), 'tries': max(4, tried[1]), 'name': name, 'node': node, 'settings': settings or {}, 'chosen': chosen, 'patterns': patterns,
            'sizes': packed('I', [len(f) for f in faces]), 'corners': packed('I', [p for f in faces for p in f]),
            'points': packed('f', [v for p in points for v in p])}


def build_page(title, parts):
    return page(title, read_asset('uv_view.html'), [read_asset('view3d.js'), read_asset('uv_view.js')],
                read_asset('uv_view.css'), {'uv': {'title': title, 'parts': parts}})


# ---- GLB --------------------------------------------------------------------------------------------------------

def glb_parts(data):
    """[part] of the meshes of a GLB that carry a uv, with their node transforms, and the names of those without."""
    try:
        read = cs.read_skinned(data, triangles=True)
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise ValueError('cannot read this GLB: %s' % error)
    parts, bare, total = [], [], 0
    for name in sorted(read['meshes']):
        mesh = read['meshes'][name]
        index, P, UV, m = mesh.get('triangles', []), mesh['P'], mesh['UV'], mesh['world']
        if not index:
            continue
        if not any(UV):
            bare.append(name)
            continue
        total += len(index) // 3
        if total > MAX_FACES or len(parts) == MAX_PARTS:
            raise ValueError('more than %d triangles or %d meshes' % (MAX_FACES, MAX_PARTS))
        if not all(math.isfinite(v) for v in UV) or not all(math.isfinite(v) for v in P):
            raise ValueError('mesh %s holds numbers that are not finite' % name)
        # an exporter splits vertices at seams and hard edges; one place is one point here, so that seams show
        points, seen, where = [], {}, []
        for v in range(len(P) // 3):
            p = tuple(P[3 * v:3 * v + 3])
            if p not in seen:
                seen[p] = len(points)
                x, y, z = p
                points.append(tuple(m[k] * x + m[4 + k] * y + m[8 + k] * z + m[12 + k] for k in range(3)))
            where.append(seen[p])
        corners = [index[i:i + 3] for i in range(0, len(index), 3)]
        faces = [[where[v] for v in t] for t in corners]
        rings = [[(UV[2 * v], 1. - UV[2 * v + 1]) for v in t] for t in corners]  # glTF counts v from the top
        parts.append(part(name, faces, points, [pattern(faces, rings, points, 0)]))
    if not parts:
        raise ValueError('no mesh of this GLB has a uv' + (' (%s)' % ', '.join(bare)[:200] if bare else ''))
    return parts, bare


# ---- tool -------------------------------------------------------------------------------------------------------

def tool_schema():
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'job': {'type': 'string', 'pattern': cs.JOB.pattern, 'description': 'job ID of an earlier verified job'},
        'node': {'type': 'string', 'pattern': NODE.pattern, 'description': 'with job: the uv_auto node whose page to show'},
        'file': {'type': 'string', 'maxLength': 96, 'description': 'a .glb of list_import_files, instead of job'},
        'sha256': {'type': 'string', 'pattern': cs.HEX.pattern, 'description': 'of the .glb: with file, or with job for a .glb that job made'},
        'open': {'type': 'boolean', 'default': True, 'description': "show the page in the user's default browser"}}}


def validate(args):
    if not isinstance(args, dict) or set(args) - set(('job', 'node', 'file', 'sha256', 'open')):
        raise CompareRefused('', 'uv_view takes job with node, job with sha256, or file with sha256; optional open')
    if type(args.get('open', True)) is not bool:
        raise CompareRefused('open', 'needs true or false')
    named = set(args) - set(('open',))
    for key, rule in (('job', cs.JOB), ('node', NODE), ('sha256', cs.HEX)):
        if key in args and not (isinstance(args[key], str) and rule.match(args[key])):
            raise CompareRefused(key, 'does not have the form of a ' + key)
    if named not in (set(('job', 'node')), set(('job', 'sha256')), set(('file', 'sha256'))):
        raise CompareRefused('', 'needs job with node (a uv_auto node), job with sha256, or file with sha256')
    if 'file' in args and not (isinstance(args['file'], str) and args['file'].lower().endswith('.glb')):
        raise CompareRefused('file', 'needs a .glb name from list_import_files')
    return args


def show(path, wanted):
    """True when a browser took the page."""
    if not wanted:
        return False
    try:
        return bool(webbrowser.open('file:///' + path.replace('\\', '/').lstrip('/')))
    except (OSError, webbrowser.Error):
        return False


def _job_page(args, runs):
    run = os.path.join(runs, args['job'])
    try:
        process = cs._read_json(os.path.join(run, 'PROCESS.json'))
    except (IOError, OSError, ValueError):
        raise CompareRefused('job', 'no finished job %s in this server folder' % args['job'])
    listed = process.get('uv_layouts') if isinstance(process, dict) and process.get('sop_readback_verified') is True else None
    entry = dict((e['node'], e) for e in listed or []).get(args['node'])
    if entry is None:
        raise CompareRefused('node', 'job %s is not verified or has no uv_auto node %s%s' % (
            args['job'], args['node'], '; it has ' + ', '.join(e['node'] for e in listed) if listed else ''))
    path = os.path.join(run, 'artifacts', *entry['page'].split('/')[1:])
    with open(path, 'rb') as stream:
        if hashlib.sha256(stream.read()).hexdigest() != entry['page_sha256']:
            raise CompareRefused('job', 'the page of this job changed since it was made')
    return path, entry


def run(args, runs, import_folder=None):
    """The uv_view reply (CompareRefused for a request or file refusal)."""
    args = validate(args)
    if 'node' in args:
        path, entry = _job_page(args, runs)
        return dict(entry, job=args['job'], opened=show(path, args.get('open', True)), started_houdini=False)
    from measurement_report import _file_bytes
    try:
        data, label = _file_bytes(dict((k, args[k]) for k in ('file', 'job', 'sha256') if k in args), '', runs, import_folder)
    except CompareRefused as refused:
        raise CompareRefused(refused.path.lstrip('.'), str(refused))
    try:
        parts, bare = glb_parts(data)
    except ValueError as error:
        raise CompareRefused('sha256', str(error))
    text = build_page(label, parts).encode('utf-8')
    folder = os.path.join(runs, PAGES)
    os.makedirs(folder, exist_ok=True)
    name = 'uv_%s.html' % args['sha256'][:32]
    path = os.path.join(folder, name)
    with open(path, 'wb') as stream:
        stream.write(text)
    return {'source': label, 'page': 'runs/%s/%s' % (PAGES, name), 'page_sha256': hashlib.sha256(text).hexdigest(),
            'meshes': [dict(p['patterns'][0]['measure'], mesh=p['name']) for p in parts], 'meshes_without_uv': bare,
            'opened': show(path, args.get('open', True)), 'started_houdini': False}
