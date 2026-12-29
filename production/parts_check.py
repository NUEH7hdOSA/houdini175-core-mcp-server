"""parts_check: many part files at once, before any job: are they there, how large, closed, facing outwards, and how to split them into jobs.
No Houdini, no job budget.

Every problem of every file comes back together, so one reply is enough to correct a whole set.  The plan fills sop_graph_job
requests up to the limits of schema.py; a file that is too large for one node is split along its own groups.
Python 3 (parent).
"""
import os
import re
import struct

import compare_skinned as cs
import file_io
import review_mesh as rm
from compare_skinned import CompareRefused
from schema import MAX_IMPORT_POINTS, MAX_NODE_POINTS, MAX_NODES

MAX_PARTS = 64
MAX_ALL_FACES = 1000000
MEASURED = ('.obj', '.stl', '.glb')
MERGE_INPUTS = 8
GROUP = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,47}\Z')
GROUPS_PER_NODE, GROUP_TEXT = 16, 800
THIN = .02        # share of area ** 1.5: an open part with less volume than this has no inside to speak of


# ---- request ----------------------------------------------------------------------------------------------------------

def tool_schema():
    source = {'type': 'object', 'additionalProperties': False, 'properties': {
        'file': {'type': 'string', 'pattern': file_io.FILE}, 'job': {'type': 'string', 'pattern': '^[0-9a-f]{32}$'}, 'sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
        'name': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,17}$', 'description': 'name of the part in the plan; default from the file name'}}}
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'parts': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PARTS, 'items': source,
                  'description': '{file} of the import folder (sha256 optional: checked when given) or {job, sha256} of an earlier sop_graph_job or section_loft; default every .obj and .stl of the import folder'},
        'requests': {'type': 'boolean', 'default': False, 'description': 'also write the sop_graph_job request of each planned job, ready to send'}}}


def validate(args):
    if not isinstance(args, dict) or set(args) - {'parts', 'requests'}:
        raise CompareRefused('', 'parts_check takes parts and requests, both optional')
    if type(args.get('requests', False)) is not bool:
        raise CompareRefused('requests', 'needs true or false')
    parts = args.get('parts')
    if parts is None:
        return None
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise CompareRefused('parts', 'needs 1 to %d parts' % MAX_PARTS)
    patterns = tool_schema()['properties']['parts']['items']['properties']
    for n, part in enumerate(parts):
        where = 'parts[%d]' % n
        if not isinstance(part, dict) or set(part) - set(patterns) or ('file' in part) == ('job' in part) or 'job' in part and 'sha256' not in part:
            raise CompareRefused(where, 'takes file, or job with sha256; optional name')
        for key, value in part.items():
            if not isinstance(value, str) or not re.match(patterns[key]['pattern'].replace('$', r'\Z'), value) or key == 'file' and '..' in value:
                raise CompareRefused('%s.%s' % (where, key), 'needs the form %s' % patterns[key]['pattern'])
    return parts


# ---- reading ------------------------------------------------------------------------------------------------------------

def read_stl(data):
    points, faces, known = [], [], {}
    count = struct.unpack_from('<I', data, 80)[0] if len(data) >= 84 else -1
    if count >= 0 and len(data) == 84 + 50 * count:
        if count > rm.MAX_FACES:
            raise rm.MeshError('more than %d faces' % rm.MAX_FACES)
        rows = [row[3 * k:3 * k + 3] for row in struct.iter_unpack('<12fH', data[84:]) for k in (1, 2, 3)]
    else:
        try:
            rows = [tuple(float(v) for v in line.split()[1:4]) for line in data.splitlines() if line.split()[:1] == [b'vertex']]
        except ValueError:
            rows = []
        if not rows or len(rows) % 3 or any(len(r) != 3 for r in rows):
            raise rm.MeshError('not a readable STL')
        if len(rows) > 3 * rm.MAX_FACES:
            raise rm.MeshError('more than %d faces' % rm.MAX_FACES)
    for row in rows:
        if row not in known:
            known[row] = len(points)
            points.append(row)
    ids = [known[r] for r in rows]
    return rm.Mesh(points, [tuple(ids[k:k + 3]) for k in range(0, len(ids), 3)], [], [])


def obj_groups(data, faces):
    """{group: set of point numbers} of the g lines, for a file whose faces are read already."""
    groups, current, n = {}, [], 0
    for line in data.splitlines():
        fields = line.split(b'#')[0].split()
        if fields[:1] == [b'g']:
            current = [f.decode('utf-8', 'replace') for f in fields[1:]]
        elif fields[:1] == [b'f']:
            for name in current:
                groups.setdefault(name, set()).update(faces[n])
            n += 1
    return groups


# ---- measuring ----------------------------------------------------------------------------------------------------------

def _shells(faces, weld):
    """Faces that hang together over welded points."""
    parent = {}

    def top(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for face in faces:
        first = top(weld[face[0]])
        for p in face[1:]:
            parent[top(weld[p])] = first
    out = {}
    for n, face in enumerate(faces):
        out.setdefault(top(weld[face[0]]), []).append(n)
    return list(out.values())


def measure(points, faces):
    """Counts, size and the state of every shell: closed, turned inside out, faces turned against their neighbours."""
    used = sorted(set(p for f in faces for p in f))
    if not used or any(not abs(v) < 1e12 for p in used for v in points[p]):
        raise rm.MeshError('no faces, or places that are not numbers')
    low, high = ([f(points[p][k] for p in used) for k in range(3)] for f in (min, max))
    size = max(b - a for a, b in zip(low, high))
    grid, known, weld = max(size * 1e-6, 1e-12), {}, {}
    for p in used:
        weld[p] = known.setdefault(tuple(int(round(v / grid)) for v in points[p]), p)
    entry = {'points': len(points), 'faces': len(faces), 'low': [round(v, 4) for v in low], 'high': [round(v, 4) for v in high]}
    quads = sum(len(f) == 4 for f in faces)
    if quads:
        entry['quads'] = quads
    areas, volumes, boxes, flat = [], [], [], 0
    shells = _shells(faces, weld)
    inward, unsure, turned, closed, middle = [], 0, 0, 0, [(a + b) / 2. for a, b in zip(low, high)]
    for shell in shells:
        edges, area, volume, rim = {}, 0., 0., [0, 0., 0., 0.]
        for n in shell:
            ring = [weld[p] for p in faces[n]]
            for a, b in zip(ring, ring[1:] + ring[:1]):
                if a != b:
                    edges[(a, b)] = edges.get((a, b), 0) + 1
        for (a, b), times in edges.items():
            if edges.get((b, a), 0) != times:
                for k in range(3):
                    rim[k + 1] += points[a][k]
                rim[0] += 1
        base = [v / rim[0] for v in rim[1:]] if rim[0] else middle     # an open part is closed with a cone from the middle of its rim
        box = [[float('inf')] * 3, [-float('inf')] * 3]
        for n in shell:
            corners = [[v - c for v, c in zip(points[p], base)] for p in faces[n]]
            normal = [0., 0., 0.]
            for p, q in zip(corners[1:], corners[2:]):
                c = rm.cross([u - v for u, v in zip(p, corners[0])], [u - v for u, v in zip(q, corners[0])])
                normal = [u + v for u, v in zip(normal, c)]
                volume += rm.dot(corners[0], rm.cross(p, q)) / 6.
            amount = rm.dot(normal, normal) ** .5 / 2.
            flat += amount <= 1e-12 * size * size
            area += amount
            for p in faces[n]:
                for k in range(3):
                    box[0][k] = min(box[0][k], points[p][k])
                    box[1][k] = max(box[1][k], points[p][k])
        against = sum(times > 1 and (b, a) not in edges for (a, b), times in edges.items())
        turned += against
        closed += not rim[0]
        areas.append(area)
        volumes.append(volume if not rim[0] or not against and abs(volume) > THIN * area ** 1.5 else 0.)
        boxes.append((box, not rim[0]))
    for n, volume in enumerate(volumes):
        box, whole = boxes[n]
        if volume < 0:
            inside = any(m != n and all(a < b and c > d for a, b, c, d in zip(other[0], box[0], other[1], box[1])) for m, (other, _) in enumerate(boxes))
            if not inside:                      # the inner wall of a hollow part looks inwards rightly
                inward.append(n)
                unsure += not whole
    entry['shells'] = len(shells)
    entry['closed'] = closed == len(shells)
    problems = []
    if inward:
        everything = sum(volumes[n] < 0 for n in range(len(shells))) == len(shells) or sum(areas[n] for n in inward) > .999 * sum(areas)
        problems.append({'problem': 'inside_out', 'shells': len(inward), 'whole_file': everything, 'certain': not unsure})
    if turned:
        problems.append({'problem': 'faces_turned_against_neighbours', 'edges': turned})
    if flat:
        problems.append({'problem': 'faces_without_area', 'faces': flat})
    if len(points) > len(used) and len(points) - len(used) > .01 * len(points):
        problems.append({'problem': 'points_without_faces', 'points': len(points) - len(used)})
    return entry, problems, size


# ---- the plan -----------------------------------------------------------------------------------------------------------

def _merges(count):
    """Merge nodes that bring count parts together, MERGE_INPUTS at a time."""
    total = 0
    while count > 1:
        count = -(-count // MERGE_INPUTS)
        total += count
    return total


def fill(parts):
    """Parts put into jobs in their order, each into the first job with room: [(points, [part])]."""
    jobs = []
    for part in parts:
        for job in jobs:
            nodes = sum(p['nodes'] for p in job) + part['nodes']
            if sum(p['points'] for p in job) + part['points'] <= MAX_NODE_POINTS and nodes + _merges(len(job) + 1) <= MAX_NODES:
                job.append(part)
                break
        else:
            jobs.append([part])
    return jobs


def request(job):
    nodes, links, ends = [], [], []

    def add(ident, kind, params, *inputs):
        nodes.append({'id': ident, 'type': kind, 'params': params})
        links.extend({'src': s, 'dst': ident, 'input': k} for k, s in enumerate(inputs))
        return ident
    for part in job:
        last = add(part['name'], part['type'], part['params'])
        if part.get('keep'):
            last = add(part['name'] + '_k', 'keep_groups', {'names': ' '.join(part['keep']), 'max_points': part['points']}, last)
        if part['reverse']:
            last = add(part['name'] + '_r', 'reverse', {}, last)
        if part['label']:
            last = add(part['name'] + '_n', 'name', {'name': part['label']}, last)
        ends.append(last)
    level = 0
    while len(ends) > 1:
        level += 1
        ends = [add('all%d_%d' % (level, k // MERGE_INPUTS), 'merge', {}, *ends[k:k + MERGE_INPUTS]) for k in range(0, len(ends), MERGE_INPUTS)]
    return {'nodes': nodes, 'connections': links, 'output': ends[0], 'delivery': 'hip_bgeo'}


def split_groups(groups, points):
    """[(names, points)] of a file too large for one node, or None when its groups do not divide it."""
    if not groups or any(not GROUP.match(g) for g in groups) or len(set().union(*groups.values())) < .99 * points:
        return None
    out = []
    for name, own in groups.items():
        if len(own) > MAX_NODE_POINTS:
            return None
        for names, total in out:
            if len(total | own) <= MAX_NODE_POINTS and len(names) < GROUPS_PER_NODE and len(' '.join(names + [name])) <= GROUP_TEXT:
                names.append(name)
                total |= own
                break
        else:
            out.append(([name], set(own)))
    return [(names, len(total)) for names, total in out]


# ---- the reply ----------------------------------------------------------------------------------------------------------

def _short(text, taken):
    base = re.sub(r'[^a-z0-9]+', '_', text.rsplit('.', 1)[0].lower().replace('.bgeo', '')).strip('_')
    base = (base if base[:1].isalpha() else 'p_' + base)[:18].rstrip('_') or 'part'
    name, n = base, 1
    while name in taken:
        n += 1
        name = '%s_%d' % (base[:17], n)
    return name


def _look(part, runs, folder):
    """(entry, problems, size, groups, node) of one part; a missing or changed file is a problem, not a refusal."""
    import hashlib
    if 'job' in part:
        import job_outputs as jo
        params = {'job': part['job'], 'sha256': part['sha256']}
        if os.path.isfile(os.path.join(runs, part['job'], 'LOFT.json')):
            record = jo.obj_record(runs, part['job'], part['sha256'])
            params['format'] = 'obj'
        else:
            record = jo.source_record(runs, part['job'], part['sha256'])
        node, path, name = ('job_output', params), record['path'], os.path.basename(record['path'])
        entry = {'job': part['job'], 'sha256': part['sha256']}
        if record.get('points'):
            entry['points'] = record['points']
    else:
        name, path = part['file'], os.path.join(folder, part['file'])
        if not os.path.isfile(path) or os.path.islink(path):
            close = [f for f in sorted(os.listdir(folder)) if f.lower() == name.lower() or f.rsplit('.', 1)[0].lower() == name.rsplit('.', 1)[0].lower()]
            return {'file': name}, [dict({'problem': 'not_in_the_import_folder'}, **({'similar': close[:4]} if close else {}))], None, None, None
        if os.path.getsize(path) > file_io.MAX_BYTES:
            return {'file': name}, [{'problem': 'file_too_large', 'bytes': os.path.getsize(path), 'limit': file_io.MAX_BYTES}], None, None, None
        node, entry = ('file_import', {'file': name}), {'file': name, 'sha256': file_io._file_sha256(path)}
        if part.get('sha256', entry['sha256']) != entry['sha256']:
            return entry, [{'problem': 'another_sha256_than_given'}], None, None, None
    ending = os.path.splitext(name)[1].lower()
    if ending not in MEASURED:
        if 'points' in entry:
            return entry, [], None, None, node
        kind = 'only Houdini reads this format' if name.lower().endswith(file_io.GEOMETRY_EXTENSIONS + file_io.ALEMBIC_EXTENSIONS) else 'not a mesh file'
        return entry, [{'problem': 'not_measured', 'why': kind}], None, None, None
    with open(path, 'rb') as handle:
        data = handle.read()
    if hashlib.sha256(data).hexdigest() != entry['sha256']:
        return entry, [{'problem': 'changed_while_reading'}], None, None, None
    mesh = {'.obj': rm.read_obj, '.stl': read_stl, '.glb': rm.read_glb}[ending](data)
    found, problems, size = measure(mesh.points, mesh.faces)
    entry.update(found)
    if ending == '.stl':                        # Houdini may keep the corners of every triangle apart
        found['points'] = 3 * len(mesh.faces)
        entry['points'] = found['points']
    groups = obj_groups(data, mesh.faces) if ending == '.obj' else None
    return entry, problems, size, groups, None if ending == '.glb' else node


def compact(value):
    """For the short reply: the parts of every problem, and where the request of each job is."""
    problems = {}
    for part in value['parts']:
        for one in part.get('problems') or ():
            problems.setdefault(one['problem'], []).append(part['name'])
    out = dict((k, v) for k, v in value.items() if k not in ('parts', 'with_problems', 'jobs'))
    out.update(parts=len(value['parts']), problems=dict((k, ', '.join(names[:12]) + (', +%d more' % (len(names) - 12) if len(names) > 12 else ''))
                                                        for k, names in problems.items()), jobs=[])
    for k, job in enumerate(value['jobs']):
        one = {'parts': len(job['parts']), 'points': job['points']}
        if 'request' in job:
            one['request_at'] = 'job_result path jobs[%d].request' % k
        out['jobs'].append(one)
    return out


def run(args, runs, import_folder=None):
    """The parts_check reply (CompareRefused for a refused request)."""
    parts = validate(args)
    folder = None
    if parts is None or any('file' in p for p in parts):
        folder = import_folder or file_io.import_dir()
    left_out = 0
    if parts is None:
        parts = [{'file': name} for name, _ in file_io.import_files(folder) if name.lower().endswith(('.obj', '.stl'))]
        if not parts:
            raise CompareRefused('parts', 'the import folder has no .obj or .stl; name the parts')
        parts, left_out = parts[:MAX_PARTS], max(0, len(parts) - MAX_PARTS)
    taken, entries, usable, sizes, seen, faces = set(), [], [], {}, {}, 0
    for n, part in enumerate(parts):
        name = _short(part.get('name') or part.get('file') or 'job_' + part['job'][:6], taken)
        taken.add(name)
        try:
            entry, problems, size, groups, node = _look(part, runs, folder)
        except ValueError as error:             # an unreadable file or job
            entry, problems, size, groups, node = dict((k, part[k]) for k in ('file', 'job') if k in part), [{'problem': 'not_readable', 'why': str(error)}], None, None, None
        faces += entry.get('faces', 0)
        if faces > MAX_ALL_FACES:
            raise CompareRefused('parts[%d]' % n, 'the parts hold more than %d faces together: check them in two calls' % MAX_ALL_FACES)
        entry = dict({'name': name}, **entry)
        if entry.get('sha256') in seen:
            problems.append({'problem': 'same_file_as', 'name': seen[entry['sha256']]})
        elif 'sha256' in entry:
            seen[entry['sha256']] = name
        if size:
            sizes[name] = size
        entries.append(entry)
        if problems:
            entry['problems'] = problems
        if node:
            whole = any(p['problem'] == 'inside_out' and p['whole_file'] and p['certain'] for p in problems)
            usable.append({'name': name, 'type': node[0], 'params': node[1], 'points': entry['points'], 'reverse': whole, 'groups': groups,
                           'label': name if node[0] == 'file_import' or node[1].get('format') == 'obj' else None})
    if len(sizes) > 2:
        usual = sorted(sizes.values())[len(sizes) // 2]
        for entry in entries:
            ratio = sizes.get(entry['name'], usual) / usual if usual else 1.
            if not .01 < ratio < 100:
                entry.setdefault('problems', []).append({'problem': 'size_far_from_the_others', 'times_the_usual': float('%.3g' % ratio), 'hint': 'other units? file_import then xform scale'})
    planned, alone, too_large = [], [], []
    for part in usable:
        part['params'] = dict(part['params'], max_points=max(1, part['points']))
        part['nodes'] = 1 + part['reverse'] + bool(part['label'])
        if part['points'] <= MAX_NODE_POINTS:
            planned.append(part)
            continue
        pieces = split_groups(part['groups'], part['points']) if part['points'] <= MAX_IMPORT_POINTS else None
        if pieces:
            alone += [dict(part, name=(part['name'][:18] + '_%d' % k), keep=names, points=count, label=None) for k, (names, count) in enumerate(pieces)]
        else:
            too_large.append({'name': part['name'], 'points': part['points'], 'limit': MAX_NODE_POINTS,
                              'do': 'save it as .obj: this .stl may arrive with three points per triangle' if part['params'].get('file', '').lower().endswith('.stl') else 'export it as several files or with a group (g line) of at most %d points per piece, or lighten it before' % MAX_NODE_POINTS})
    jobs = fill(planned) + [[p] for p in alone]
    listed = []
    for job in jobs:
        one = {'parts': [p['name'] for p in job], 'points': sum(p['points'] for p in job)}
        if job[0].get('keep'):
            one['groups'] = job[0]['keep']
        turned = [p['name'] for p in job if p['reverse']]
        if turned:
            one['reversed'] = turned
        wanted = request(job)
        from schema import validate_sop_request
        validate_sop_request(wanted)            # a plan that the server would refuse is a fault here, not the client's
        if args.get('requests', False):
            one['request'] = wanted
        listed.append(one)
    bad = [e['name'] for e in entries if e.get('problems')]
    reply = {'parts': entries, 'with_problems': bad, 'points': sum(e.get('points', 0) for e in entries), 'jobs': listed, 'started_houdini': False}
    if too_large:
        reply['too_large'] = too_large
    if left_out:
        reply['files_left_out'] = left_out
    if len(jobs) > 1:
        reply['then'] = 'join the results with assembly_job: parts [{id, source {job, sha256}, max_points}], up to 300000 points in all'
    if jobs and not args.get('requests', False):
        reply['use'] = 'the same call with requests true writes each job as a sop_graph_job request; every part keeps its name in the primitive attribute name'
    return reply
