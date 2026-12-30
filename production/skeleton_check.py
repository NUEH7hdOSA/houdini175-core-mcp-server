"""skeleton_check: do the bones that equipment brings along fit the skeleton of the body, and which parts suffer where they do not?  No Houdini.

Clothes and ornaments made apart from the body carry copies of its joints.  A game puts the equipment on the joints of the body by name,
so three things must agree: the name, the joint above it, and the place at rest together with the inverse bind.  For every skin (of other
files, or further skins of the body file) this lists the joints that do not agree and how far each mesh would jump when it is put on the
body: sum of weight x (body joint world x own inverse bind) against its own rest shape.  Python 3 (parent).
"""
import math
import re

import compare_skinned as cs
from compare_rebind import _turn
from compare_skinned import CompareRefused, _apply
from glb_io import _accessor, inverse, multiply

KEYS = {'body', 'body_mesh', 'equipment', 'tolerance', 'angle', 'rename'}
MAX_EQUIPMENT = 24
MAX_RENAMES = 512
MAX_LISTED = 100
CORNERS = ((0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.))
WORST = ('missing_in_the_body', 'two_joints_with_this_name', 'other_parent', 'other_place', 'other_turn_or_size', 'other_bind')


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    source = cs.tool_schema()['properties']['base']
    name = {'type': 'string', 'maxLength': 128}
    return {'type': 'object', 'required': ['body'], 'additionalProperties': False, 'properties': {
        'body': dict(source, description='the .glb with the skeleton everything must fit; its other skins are checked as equipment too'),
        'body_mesh': dict(name, description='a mesh on the skeleton that counts, when the file has several; default the skin with the most joints'),
        'equipment': {'type': 'array', 'minItems': 1, 'maxItems': MAX_EQUIPMENT, 'items': source, 'description': 'other skinned .glb files that are put on this body'},
        'tolerance': {'type': 'number', 'minimum': 1e-9, 'maximum': 1, 'default': 1e-4, 'description': 'metres a joint may lie elsewhere, or a vertex jump'},
        'angle': {'type': 'number', 'minimum': 0, 'maximum': 180, 'default': .1, 'description': 'degrees a joint may be turned'},
        'rename': {'type': 'object', 'maxProperties': MAX_RENAMES, 'additionalProperties': name, 'description': 'joint of the equipment: joint of the body it is meant to be, when names differ on purpose'}}}


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'body' not in args:
        raise CompareRefused('', 'skeleton_check takes body and optional ' + ', '.join(sorted(KEYS - {'body'})))
    spec = {'body': cs._source(args['body'], 'body'), 'equipment': [], 'body_mesh': args.get('body_mesh'),
            'tolerance': cs._number(args.get('tolerance'), 1e-9, 1, 1e-4, 'tolerance'), 'angle': cs._number(args.get('angle'), 0, 180, .1, 'angle'), 'rename': args.get('rename', {})}
    named = lambda v: isinstance(v, str) and cs.MESH_NAME.match(v)
    if 'body_mesh' in args and not named(spec['body_mesh']):
        raise CompareRefused('body_mesh', 'needs the name of a mesh')
    if 'equipment' in args:
        if not isinstance(args['equipment'], list) or not 1 <= len(args['equipment']) <= MAX_EQUIPMENT:
            raise CompareRefused('equipment', 'needs 1 to %d files' % MAX_EQUIPMENT)
        spec['equipment'] = [cs._source(v, 'equipment[%d]' % n) for n, v in enumerate(args['equipment'])]
    if not isinstance(spec['rename'], dict) or len(spec['rename']) > MAX_RENAMES or not all(named(k) and named(v) for k, v in spec['rename'].items()):
        raise CompareRefused('rename', 'needs {joint of the equipment: joint of the body}')
    return spec


# ---- files ----------------------------------------------------------------------------------------------------------

class Skin(object):
    """The joints of one skin, read by node: a file may hold several joints of the same name."""

    def __init__(self, read, index, label):
        document = read['document']
        skin, nodes = document['skins'][index], read['nodes']
        self.label, self.index, self.nodes = label, index, tuple(skin['joints'])
        self.name = lambda i: nodes[i].get('name', 'node_%d' % i)
        values = _accessor(document, read['blob'], skin['inverseBindMatrices'], read['cache'])[0] if 'inverseBindMatrices' in skin else None
        self.binds = tuple(tuple(values[16 * k:16 * k + 16]) if values else cs.IDENTITY for k in range(len(self.nodes)))
        self.names = [self.name(i) for i in self.nodes]
        self.worlds = [read['worlds'][i] for i in self.nodes]
        self.up = []                                  # the joint above, over nodes that are no joints
        for i in self.nodes:
            above = read['parents'].get(i)
            while above is not None and above not in self.nodes:
                above = read['parents'].get(above)
            self.up.append(None if above is None else self.nodes.index(above))
        self.meshes, self.used = [], {}
        for node in nodes:
            if node.get('skin') == index and 'mesh' in node:
                mesh = document['meshes'][node['mesh']]
                self.meshes.append((mesh.get('name') or node.get('name') or 'mesh_%d' % node['mesh'], self._points(read, mesh)))
        for _, points in self.meshes:
            for _, pairs in points:
                for k, _ in pairs:
                    self.used[k] = self.used.get(k, 0) + 1

    def _points(self, read, mesh):
        """[(place as stored, ((joint number, share), ...))]"""
        out, seen = [], set()
        numbers = lambda i: _accessor(read['document'], read['blob'], i, read['cache'])[0]
        for primitive in mesh.get('primitives', []):
            keys = primitive['attributes']
            if primitive.get('mode', 4) != 4 or keys['POSITION'] in seen:
                continue
            seen.add(keys['POSITION'])
            P, sets = numbers(keys['POSITION']), [(numbers(keys['JOINTS_%d' % s]), numbers(keys['WEIGHTS_%d' % s])) for s in range(4) if 'JOINTS_%d' % s in keys and 'WEIGHTS_%d' % s in keys]
            for v in range(len(P) // 3):
                pairs = {}
                for J, W in sets:
                    for j, w in zip(J[4 * v:4 * v + 4], W[4 * v:4 * v + 4]):
                        if w > 0:
                            if j >= len(self.nodes):
                                raise ValueError('a vertex follows joint %d, which the skin does not have' % j)
                            pairs[j] = pairs.get(j, 0.) + w
                total = sum(pairs.values()) or 1.
                out.append((P[3 * v:3 * v + 3], tuple((j, w / total) for j, w in pairs.items())))
        return out


def _plain(name):
    """A name without what programs add to it: prefixes with a colon, .001, _1, case and separators."""
    name = re.sub(r'(?:[._ ]\d{1,3})+\Z', '', name.rsplit(':', 1)[-1])
    return re.sub(r'[^a-z0-9]', '', re.sub(r'(?i)^(mixamorig|bip\d*|def|j_bip)[_ .-]', '', name).lower())


def _size(world):
    return [math.sqrt(sum(world[4 * k + n] ** 2 for n in range(3))) for k in range(3)]


def against(body, skin, spec):
    """The report of one skin: its joints that do not fit, and its meshes with how far they would jump."""
    known, partner = {}, {}
    for k, name in enumerate(body.names):
        known.setdefault(name, k)
    plain = {}
    for name in known:
        plain.setdefault(_plain(name), []).append(name)
    meant = [spec['rename'].get(n, n) for n in skin.names]
    # own rest matrix x bind against that of the body: the same for all joints when only the space the mesh is stored in differs
    spaces, space = {}, None
    for k in sorted(skin.used, key=lambda k: -skin.used[k]):
        b = known.get(meant[k])
        if b is not None:
            spaces[k] = multiply(inverse(multiply(body.worlds[b], body.binds[b])), multiply(skin.worlds[k], skin.binds[k]))
            space = space or spaces[k]
    rows = []
    above_used = set()
    for k in skin.used:
        while k is not None and k not in above_used:
            above_used.add(k)
            k = skin.up[k]
    for k, name in enumerate(skin.names):
        problems, row = [], {'joint': name, 'vertices': skin.used.get(k, 0)}
        if meant.count(meant[k]) > 1:
            problems.append('two_joints_with_this_name')
        if meant[k] not in known:
            problems.append('missing_in_the_body')
            head = skin.worlds[k][12:15]
            like = sorted(((math.dist(head, body.worlds[known[n]][12:15]), n) for n in plain.get(_plain(name), [])))
            place = min(((math.dist(head, w[12:15]), n) for w, n in zip(body.worlds, body.names)), default=None)
            if like:
                row['probably'] = like[0][1]
            elif place and place[0] <= spec['tolerance']:
                row['same_place_as'] = place[1]
        else:
            b = partner[k] = known[meant[k]]
            # equipment may leave joints out, and joints the body lacks are named on their own: the next one both have counts
            up, body_up = skin.up[k], body.up[b]
            while up is not None and meant[up] not in known:
                up = skin.up[up]
            while body_up is not None and body.names[body_up] not in meant:
                body_up = body.up[body_up]
            row_up, body_up = None if up is None else meant[up], None if body_up is None else body.names[body_up]
            if row_up != body_up:
                problems.append('other_parent')
                row.update(parent=row_up, parent_in_the_body=body_up)
            one, two = skin.worlds[k], body.worlds[b]
            moved, turned = math.dist(one[12:15], two[12:15]), _turn(one, two)
            sizes = max(abs(p - q) for p, q in zip(_size(one), _size(two)))
            if moved > spec['tolerance']:
                problems.append('other_place')
                row.update(moved=round(moved, 6), at=[round(v, 6) for v in one[12:15]], in_the_body_at=[round(v, 6) for v in two[12:15]])
            if turned > spec['angle'] or sizes > 1e-3:
                problems.append('other_turn_or_size')
                row['turned'] = round(turned, 4)
                if sizes > 1e-3:
                    row['size'], row['size_in_the_body'] = ([round(v, 4) for v in _size(w)] for w in (one, two))
            if space is not None and k in spaces and max(math.dist(_apply(spaces[k], p), _apply(space, p)) for p in CORNERS) > max(10. * spec['tolerance'], 1e-3):
                problems.append('other_bind')
        if problems:
            rows.append(dict(row, problems=problems, carries_weight=k in above_used))
    meshes, bad = [], set(row['joint'] for row in rows)
    own = [multiply(w, b) for w, b in zip(skin.worlds, skin.binds)]
    new = dict((k, multiply(body.worlds[b], skin.binds[k])) for k, b in partner.items())
    still = set(k for k in new if max(abs(p - q) for p, q in zip(own[k], new[k])) < 1e-9)
    for name, points in skin.meshes:
        entry, follow, lost, most, count = {'mesh': name, 'vertices': len(points)}, {}, 0, (0., None), 0
        for v, (p, pairs) in enumerate(points):
            for k, _ in pairs:
                if skin.names[k] in bad:
                    follow[skin.names[k]] = follow.get(skin.names[k], 0) + 1
            if any(k not in new for k, _ in pairs):
                lost += 1
                continue
            if all(k in still for k, _ in pairs):
                continue
            before, after = ([sum(w * c for w, c in zip((w for _, w in pairs), column)) for column in zip(*[_apply(m[k], p) for k, _ in pairs])] or [0., 0., 0.] for m in (own, new))
            way = math.dist(before, after)
            count += way > spec['tolerance']
            if way > most[0]:
                most = way, v
        if count:
            entry.update(vertices_that_jump=count, largest_jump=round(most[0], 6), vertex=most[1])
        if lost:
            entry['vertices_without_a_joint'] = lost
        if follow:
            entry['joints'] = [n for n, _ in sorted(follow.items(), key=lambda i: -i[1])][:16]
        entry['ok'] = not (count or lost or follow)
        meshes.append(entry)
    rows.sort(key=lambda r: (not r['carries_weight'], min(WORST.index(p) for p in r['problems']), -r['vertices']))
    counts = {}
    for row in rows:
        for problem in row['problems']:
            counts[problem] = counts.get(problem, 0) + 1
    out = {'source': skin.label, 'skin': skin.index, 'ok': all(m['ok'] for m in meshes) and not any(r['carries_weight'] for r in rows), 'joints': len(skin.nodes),
           'problems': counts, 'meshes': meshes, 'differences': rows[:MAX_LISTED]}
    if space is not None and max(math.dist(_apply(space, p), p) for p in CORNERS) > 1e-3:
        out['own_binds_needed'] = True
    if len(rows) > MAX_LISTED:
        out['differences_not_listed'] = len(rows) - MAX_LISTED
    return out


def compact(reply):
    """The skins that do not fit: what is wrong, the joints, and the meshes that suffer."""
    out = dict((k, v) for k, v in reply.items() if k not in ('skins',))
    out['fit'] = [s['source'] for s in reply['skins'] if s['ok']]
    out['do_not_fit'] = []
    for k, skin in enumerate(reply['skins']):
        if skin['ok']:
            continue
        joints = {}
        for row in skin['differences']:
            if row['carries_weight']:
                for problem in row['problems']:
                    joints.setdefault(problem, []).append(row['joint'] + (' -> ' + row['probably'] if 'probably' in row else ''))
        out['do_not_fit'].append({'source': skin['source'], 'at': 'skins[%d]' % k, 'joints': dict((p, ', '.join(n[:8]) + (', +%d more' % (len(n) - 8) if len(n) > 8 else '')) for p, n in joints.items()),
                                  'meshes': dict((m['mesh'], dict((q, m[q]) for q in ('largest_jump', 'vertices_that_jump', 'vertices_without_a_joint') if q in m)) for m in skin['meshes'] if not m['ok'])})
    return out


def run(args, runs, import_folder=None):
    """The skeleton_check reply (CompareRefused for a request or file refusal)."""
    from look_mesh import MAX_VERTICES
    spec, skins, warnings = validate(args), [], []
    body = None
    for n, source in enumerate([spec['body']] + spec['equipment']):
        where = 'equipment[%d]' % (n - 1) if n else 'body'
        data, label = cs.source_bytes(source, where, runs, import_folder)
        try:
            read = cs.read_skinned(data, most=MAX_VERTICES)
            mine = [Skin(read, k, label) for k in range(len(read['document'].get('skins', [])))]
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise CompareRefused(where, '%s cannot be read as a skinned GLB: %s' % (label, str(error)[:200]))
        if not mine:
            raise CompareRefused(where, '%s has no skin' % label)
        loose = [name for name, mesh in read['meshes'].items() if not mesh['skinned']]
        if loose:
            warnings.append('%s: without a skin and not checked: %s' % (label, ', '.join(loose[:8])))
        if body is None:
            if spec['body_mesh'] is not None:
                named = [s for s in mine if any(m == spec['body_mesh'] for m, _ in s.meshes)]
                if not named:
                    raise CompareRefused('body_mesh', 'no skinned mesh %s; there are %s' % (spec['body_mesh'], ', '.join(m for s in mine for m, _ in s.meshes)[:400]))
                body = named[0]
            else:
                body = max(mine, key=lambda s: len(s.nodes))
            mine = [s for s in mine if s is not body]
            twice = sorted(set(n for n in body.names if body.names.count(n) > 1))
            if twice:
                warnings.append('the skeleton of the body has joints of the same name, the first counts: ' + ', '.join(twice[:8]))
        skins += mine
    if not skins:
        raise CompareRefused('equipment', 'nothing to compare: the body file has one skin only, so name other files')
    unknown = sorted(set(spec['rename']) - set(n for s in skins for n in s.names))
    if unknown:
        raise CompareRefused('rename', 'no equipment has the joint ' + ', '.join(unknown[:8]))
    rows = [against(body, skin, spec) for skin in skins]
    return {'ok': all(r['ok'] for r in rows), 'body': {'source': body.label, 'skin': body.index, 'joints': len(body.nodes), 'meshes': [m for m, _ in body.meshes]}, 'skins': rows,
            'warnings': warnings, 'started_houdini': False,
            'note': 'Metres and degrees, at rest. jump: how far a vertex moves when its mesh is put on the joints of the body by name and keeps its own inverse binds. '
                    'own_binds_needed: its meshes are stored in another space than those of the body, so it cannot share the inverse binds of the body. '
                    'carries_weight false: no vertex follows this joint or one below it.'}
