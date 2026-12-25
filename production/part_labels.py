"""sop_graph_job nodes part_group and part_names: the named parts of a model review as groups and names in Houdini.

A review (review_store.py) keeps which face of the model belongs to which part. part_group makes the primitive group of one
part, used by later nodes through its node id like any group_* node; part_names writes the part of every face into the
primitive attribute name, which keep_names, pack, sim_rigid, assembly parts and GLB mesh names use.

The mesh on input 0 need not be the one that was marked. When it has the same points and faces in the same order, faces are
matched by number, however far the points moved. Otherwise each face takes the part of the nearest marked face that looks
the same way (review_mesh.py has the rule), up to reach.

The request names the review and the SHA-256 of its parts file, which review_open, review_read and review_edit return; the
file is copied into artifacts/imports, so the saved HIP keeps working. A subnet of fixed VEX, compared with a sample
computed here. Python 2.7 (worker) and 3 (parent); hou only comes in through objects.
"""
import hashlib
import json
import os
import re

import review_mesh

GROUP, NAMES = 'part_group', 'part_names'
KINDS = (GROUP, NAMES)
KEY = r'^(?!pl_)[A-Za-z_][A-Za-z0-9_]{0,31}$'
_REVIEW = {'review': ('text', 32, r'^[0-9a-f]{32}$', ''), 'sha256': ('text', 64, r'^[0-9a-f]{64}$', ''),
           'reach': ('float', 0, 50, 0.)}
PARAMS = {
    GROUP: dict(_REVIEW, part=('text', 32, KEY, ''), group_name=('text', 48, r'^$|^(?!pl_)[A-Za-z_][A-Za-z0-9_]{0,47}$', '')),
    NAMES: dict(_REVIEW, rest=('text', 48, r'^$|^[A-Za-z_][A-Za-z0-9_]{0,47}$', ''))}
COPY = re.compile(r'^review_[0-9a-f]{64}\.obj\Z')
SAMPLES = 64
KEYS = ('id', 'type', 'faces', 'matched_by', 'parts', 'without_part', 'max_distance', 'warnings')

FACING = r'''function vector facing(int geo; int pr) {
    vector sum = 0;
    int pp[] = primpoints(geo, pr);
    vector a = point(geo, "P", pp[0]);
    for (int k = 1; k < len(pp) - 1; k++) {
        vector b = point(geo, "P", pp[k]), c = point(geo, "P", pp[k + 1]);
        sum += cross(b - a, c - a);
    }
    return length(sum) > 0 ? normalize(sum) : sum;
}
'''
SIDES = '// fixed sides of the marked faces: primitive wrangle; input 0 the marked model\n' + FACING + r'''vector n = facing(0, @primnum);
for (int k = 0; k < 3; k++) {
    if (n[k] > 0) setprimgroup(0, "pl_side_" + itoa(2 * k), @primnum, 1);
    if (n[k] < 0) setprimgroup(0, "pl_side_" + itoa(2 * k + 1), @primnum, 1);
}
'''
SAME = r'''// fixed comparison: detail wrangle; input 0 the mesh, input 1 the marked model
int same = npoints(0) == npoints(1) && nprimitives(0) == nprimitives(1);
for (int i = 0; same && i < nprimitives(0); i++) {
    int a[] = sort(primpoints(0, i));
    int b[] = sort(primpoints(1, i));
    if (len(a) != len(b)) { same = 0; break; }
    for (int k = 0; k < len(a); k++) if (a[k] != b[k]) same = 0;
}
i@pl_same = same;
'''
PICK = '// fixed choice of the part: primitive wrangle; input 0 the mesh, input 1 the marked model\n' + FACING + r'''int from = -1;
float far = 0, reach = %(reach).9g;
if (reach <= 0) reach = %(lost).9g * length(getbbox_size(1));
if (detail(0, "pl_same", 0) == 1) from = @primnum;
else {
    int pp[] = primpoints(0, @primnum);
    vector centre = 0, n = facing(0, @primnum), uv;
    foreach (int pt; pp) {
        vector at = point(0, "P", pt);
        centre += at / len(pp);
    }
    int axis = 0, found = -1;
    if (abs(n.y) > abs(n[axis])) axis = 1;
    if (abs(n.z) > abs(n[axis])) axis = 2;
    if (length(n) > 0) far = xyzdist(1, "pl_side_" + itoa(2 * axis + (n[axis] < 0)), centre, found, uv);
    else far = xyzdist(1, centre, found, uv);
    if (found >= 0 && far <= reach) from = found;
    else far = -1;
}
f@pl_far = far;
'''
IN_PART = r'''if (from >= 0 && inprimgroup(1, "%(part)s", from)) setprimgroup(0, "%(group)s", @primnum, 1);
'''
NAME = r'''string part = "";
if (from >= 0) {
    string groups[] = detailintrinsic(1, "primitivegroups");
    foreach (string key; groups) if (!startswith(key, "pl_") && inprimgroup(1, key, from)) part = key;
}
s@pl_part = part;
if (part == "") part = "%(rest)s";
if (part != "") s@name = part;
'''


# ---- request --------------------------------------------------------------------------------------------------------

def check(kind, params):
    for key in ('review', 'sha256') + (('part',) if kind == GROUP else ()):
        if params[key].endswith('\n'):
            raise ValueError('%s needs plain characters' % key)


def copy_name(params):
    return 'review_%s.obj' % params['sha256']


def files(nodes):
    """Names below artifacts/imports of the parts files the nodes read."""
    out = []
    for node in nodes:
        if node['type'] in KINDS and copy_name(node['params']) not in out:
            out.append(copy_name(node['params']))
    return out


def source_path(base, params):
    """The parts file in the server folder base."""
    return os.path.join(base, 'reviews', params['review'], 'parts_%s.obj' % params['sha256'])


def _group(item):
    return item['params']['group_name'] or item['id']


def inner_nodes(item):
    p = item['params']
    wrangle = lambda name, over, code, links: (name, 'attribwrangle', [('class', 'menu', over), ('snippet', 'text', code)], links)
    end = IN_PART % {'part': p['part'], 'group': _group(item)} if item['type'] == GROUP else NAME % {'rest': p['rest']}
    return [('marked', 'file', [('filemode', 'menu', 'read'), ('file', 'text', '$HIP/imports/' + copy_name(p))], []),
            wrangle('sides', 'primitive', SIDES, [(0, 'marked', 0)]),
            wrangle('same', 'detail', SAME, [(0, 'IN', 0), (1, 'sides', 0)]),
            wrangle('pick', 'primitive', PICK % {'reach': p['reach'], 'lost': review_mesh.LOST} + end, [(0, 'same', 0), (1, 'sides', 0)]),
            ('clean', 'attribdelete', [('ptdel', 'text', ''), ('vtxdel', 'text', ''), ('primdel', 'text', 'pl_far' + (' pl_part' if item['type'] == NAMES else '')), ('dtldel', 'text', 'pl_same')],
             [(0, 'pick', 0)]),
            ('output0', 'output', [], [(0, 'clean', 0)])]


# ---- parent and worker: the file ------------------------------------------------------------------------------------

def check_sources(graph, base):
    """Parent, before a worker starts: every parts file exists, is unchanged and has the part that is asked for."""
    from input_errors import InputError
    for index, node in enumerate(graph['nodes']):
        if node['type'] not in KINDS:
            continue
        p, where = node['params'], 'nodes[%d].params.' % index
        try:
            with open(source_path(base, p), 'rb') as handle:
                data = handle.read()
        except (IOError, OSError):
            raise InputError(where + 'sha256', 'review %s has no parts file with that SHA-256: take review and parts.sha256 from a '
                             'new review_read reply' % p['review'])
        if hashlib.sha256(data).hexdigest() != p['sha256']:
            raise InputError(where + 'sha256', 'the parts file was changed')
        keys = sorted(set(line[2:].decode('ascii') for line in data.splitlines() if line.startswith(b'g ')) - set((review_mesh.NO_PART,)))
        if node['type'] == GROUP and p['part'] not in keys:
            raise InputError(where + 'part', 'no painted part %s; painted parts: %s' % (p['part'], ', '.join(keys)))


# ---- worker ---------------------------------------------------------------------------------------------------------

def compare(mesh, marked, labels, got, reach):
    """True when faces are matched by number, False by surface; ValueError when Houdini chose something else.
    got: the part of every face of mesh as Houdini chose it."""
    same = len(mesh.points) == len(marked.points) and [sorted(f) for f in mesh.faces] == [sorted(f) for f in marked.faces]
    if same:
        if got != labels:
            raise ValueError('the parts differ from the review on %d faces' % sum(1 for a, b in zip(got, labels) if a != b))
        return True
    reach, slack = reach or review_mesh.LOST * marked.size, 1e-3 * marked.size
    count = len(mesh.faces)
    for n in sorted(set(i * count // SAMPLES for i in range(SAMPLES))):
        found = marked.nearest(mesh.centres[n], mesh.normals[n])
        nearest = found['distance'] if found else 1e30
        good = found is not None and nearest <= reach + slack and labels[found['face']] == got[n]
        if not good and nearest <= reach + slack:  # on a border another part may be just as near
            look = review_mesh.strongest(mesh.normals[n]) if any(mesh.normals[n]) else None
            for f, label in enumerate(labels):
                if label == got[n] and not good and (look is None or marked.normals[f][look[0]] * look[1] > 0):
                    good = any(review_mesh.distance(review_mesh.on_triangle(mesh.centres[n], *marked.corners(f, k))[0], mesh.centres[n])
                               <= nearest + slack for k in range(len(marked.faces[f]) - 2))
        if not good and not (got[n] is None and nearest >= reach - slack):
            raise ValueError('face %d differs from the check: Houdini chose %s' % (n, got[n]))
    return False


def _strings(geo, name):
    return list(geo.primStringAttribValues(name)) if geo.findPrimAttrib(name) is not None else [''] * len(geo.prims())


def checked_labels(hou, item, subnet):
    """Cook the node, compare it with the review and measure; refusals in the one-line form for worker_label_error()."""
    try:
        return _check(hou, item, subnet)
    except ValueError as refused:
        raise ValueError('%s node %s: %s' % (item['type'], item['id'], ' '.join(str(refused).split())))


def _check(hou, item, subnet):
    from shape_keys import _cook, _faces, _positions
    p, feed = item['params'], subnet.inputs()[0].geometry()
    if feed is None:
        raise ValueError('the input did not cook')
    before, faces = _positions(feed), _faces(hou, feed, 'input 0')
    path = os.path.join(hou.expandString('$HIP'), 'imports', copy_name(p))
    with open(path, 'rb') as handle:
        marked, labels = review_mesh.read_reference(handle.read())
    if len(subnet.node('marked').geometry().prims()) != len(marked.faces):
        raise ValueError('Houdini read another number of faces from the parts file')
    out = _cook(hou, subnet)
    if _positions(out) != before or _faces(hou, out, 'result') != faces:
        raise ValueError('changed the shape it should only mark')
    # Houdini winds faces the other way round than OBJ
    mesh = review_mesh.Mesh(before, [tuple(reversed(f)) for f in faces])
    if item['type'] == GROUP:
        group = out.findPrimGroup(_group(item))
        chosen = set(prim.number() for prim in group.prims()) if group is not None else set()
        got = [p['part'] if n in chosen else None for n in range(len(faces))]
        labels = [label if label == p['part'] else None for label in labels]
        if not chosen:
            raise ValueError('part %s has no face on this mesh: it lies more than reach away from the model that was marked, or looks '
                             'another way. Carry the review to this mesh first (review_carry)' % p['part'])
    else:
        got = [name or None for name in _strings(subnet.node('pick').geometry(), 'pl_part')]
        if any(name != (g or p['rest'] or old) for g, name, old in zip(got, _strings(out, 'name'), _strings(feed, 'name'))):
            raise ValueError('wrote another name than the part')
    by_number = compare(mesh, marked, labels, got, p['reach'])
    distances = [d for d in subnet.node('pick').geometry().primFloatAttribValues('pl_far') if d >= 0]
    counted = {}
    for key in got:
        if key is not None:
            counted[key] = counted.get(key, 0) + 1
    info = {'id': item['id'], 'type': item['type'], 'faces': len(faces), 'matched_by': 'number' if by_number else 'surface',
            'parts': counted, 'without_part': got.count(None), 'max_distance': round(max(distances + [0.]), 6)}
    if item['type'] == NAMES:
        info['missing_parts'] = sorted(set(k for k in labels if k is not None) - set(counted))
    return dict(info, warnings=warnings(info, marked.size))


def warnings(info, size=None):
    out = []
    if info.get('missing_parts'):
        out.append('parts_without_faces')
    if size is not None and info['max_distance'] > review_mesh.CHECK * size:
        out.append('marked_model_is_not_close')
    return out


# ---- parent ---------------------------------------------------------------------------------------------------------

def worker_label_error(stderr):
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: ((?:part_group|part_names) node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


def _valid(node, info):
    count = lambda v: type(v) is int and v >= 0
    keys = KEYS + (('missing_parts',) if node['type'] == NAMES else ())
    if not isinstance(info, dict) or set(info) != set(keys) or info['id'] != node['id'] or info['type'] != node['type']:
        return False
    parts = info['parts']
    return (isinstance(parts, dict) and all(re.match(KEY, k) and count(v) for k, v in parts.items()) and count(info['faces'])
            and count(info['without_part']) and sum(parts.values()) + info['without_part'] == info['faces']
            and info['matched_by'] in ('number', 'surface') and type(info['max_distance']) in (int, float) and 0 <= info['max_distance'] <= 1e6
            and (node['type'] == NAMES or list(parts) == [node['params']['part']])
            and isinstance(info['warnings'], list) and set(warnings(info)) <= set(info['warnings']) <= set(('parts_without_faces', 'marked_model_is_not_close')))


def verified_labels(request, report):
    """The worker's summaries name exactly the requested nodes and are consistent."""
    wanted = [n for n in json.loads(request).get('nodes', []) if n.get('type') in KINDS]
    claimed = report.get('part_labels')
    if not wanted:
        if claimed is not None:
            raise ValueError('Part summary without a part_* node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing part summary')
    for node, info in zip(wanted, claimed):
        if not _valid(node, info):
            raise ValueError('Part summary differs from the request: ' + str(node.get('id')))
    return claimed


def has_labels(args):
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') in KINDS for n in nodes)
