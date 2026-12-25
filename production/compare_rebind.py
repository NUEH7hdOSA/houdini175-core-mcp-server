"""compare_rebind: was a skin only bound again to moved bones?  Two skinned .glb files, without Houdini.

A re-bind moves joints and keeps everything else: the vertices at rest, which joints each vertex follows, and how
much.  compare_skinned reports a moved joint as a difference; this tool expects it.  It returns, together,
  - whether the rest positions, as stored and as skinned at rest, stayed (largest difference and its vertex),
  - every joint whose world rest matrix changed: both matrices, how far its head moved and how much it turned,
  - whether each joint still leaves its vertices in place (joint world x inverse bind the same in both files); a
    joint that moved while its inverse bind stayed is a stale bind and pulls the skin along,
  - the non-zero influences: vertices whose joints or shares changed, and rows with the original position and the
    influences of both files for chosen vertices (or those that follow the moved joints most).
Python 3 (parent).
"""
import hashlib
import math
import struct

import compare_skinned as cs
from compare_skinned import CompareRefused, Worst, multiply

MAX_ROWS = 256
DEFAULT_ROWS = 16
KEYS = {'base', 'target', 'tolerance', 'weight_tolerance', 'match', 'match_tolerance', 'meshes', 'vertices'}


def validate(args):
    if type(args) is not dict or set(args) - KEYS or not {'base', 'target'} <= set(args):
        raise CompareRefused('', 'compare_rebind takes base, target and optional ' + ', '.join(sorted(KEYS - {'base', 'target'})))
    spec = cs.validate(dict((k, v) for k, v in args.items() if k not in ('weight_tolerance', 'vertices')))
    spec['weight_tolerance'] = cs._number(args.get('weight_tolerance'), 1e-9, .1, 1e-6, 'weight_tolerance')
    rows = args.get('vertices')
    if rows is not None:
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
            raise CompareRefused('vertices', 'needs 1 to %d entries {"mesh": base mesh name, "vertex": index}' % MAX_ROWS)
        for k, row in enumerate(rows):
            if not isinstance(row, dict) or set(row) != {'mesh', 'vertex'} or not isinstance(row['mesh'], str) \
                    or type(row['vertex']) is not int or row['vertex'] < 0:
                raise CompareRefused('vertices[%d]' % k, 'needs {"mesh": base mesh name, "vertex": index in that mesh}')
        spec['vertices'] = [dict(row) for row in rows]
    return spec


def tool_schema():
    schema = cs.tool_schema()
    props = schema['properties']
    del props['pose']
    props['weight_tolerance'] = {'type': 'number', 'minimum': 1e-9, 'maximum': 0.1, 'default': 1e-6,
                                 'description': 'a share of a vertex above this is a non-zero influence, and a larger '
                                                'change of a share counts'}
    props['vertices'] = {'type': 'array', 'minItems': 1, 'maxItems': MAX_ROWS, 'items': {
        'type': 'object', 'required': ['mesh', 'vertex'], 'additionalProperties': False,
        'properties': {'mesh': {'type': 'string', 'maxLength': 128}, 'vertex': {'type': 'integer', 'minimum': 0}}},
        'description': 'vertices (base mesh name and index) to return with position and influences; default: the %d '
                       'that follow the moved joints most' % DEFAULT_ROWS}
    return schema


def _turn(a, b):
    """Degrees between the orientations of two joint matrices (axes normalised, so scale does not count)."""
    trace = 0.
    for col in range(3):
        u, v = a[4 * col:4 * col + 3], b[4 * col:4 * col + 3]
        size = math.sqrt(sum(x * x for x in u) * sum(x * x for x in v)) or 1.
        trace += sum(x * y for x, y in zip(u, v)) / size
    return math.degrees(math.acos(max(-1., min(1., (trace - 1.) / 2.))))


def _largest(a, b):
    return max(abs(x - y) for x, y in zip(a, b))


def _joints(base, target, tolerance):
    changed, same, stale = [], 0, []
    for name in sorted(set(base['joints']) & set(target['joints'])):
        a, b = base['joints'][name], target['joints'][name]
        skin = _largest(multiply(a['world'], a['inverse_bind']), multiply(b['world'], b['inverse_bind']))
        if skin > tolerance:
            stale.append({'joint': name, 'difference': round(skin, 9)})
        if _largest(a['world'], b['world']) <= tolerance:
            same += 1
            continue
        changed.append({'joint': name, 'parent': b['parent'], 'head_moved': round(math.dist(a['world'][12:15], b['world'][12:15]), 9),
                        'turned_degrees': round(_turn(a['world'], b['world']), 6),
                        'world_base': [round(v, 9) for v in a['world']], 'world_target': [round(v, 9) for v in b['world']]})
    return changed, same, stale


def _shares(pairs, floor):
    total = sum(pairs.values()) or 1.
    return dict((joint, weight / total) for joint, weight in pairs.items() if weight / total > floor)


def compare(base, target, spec):
    tol, floor = spec['tolerance'], spec['weight_tolerance']
    changed, same, stale = _joints(base, target, tol)
    moved = set(j['joint'] for j in changed)
    only = (sorted(set(base['joints']) - set(target['joints'])), sorted(set(target['joints']) - set(base['joints'])))
    parents = sorted(n for n in set(base['joints']) & set(target['joints'])
                     if base['joints'][n]['parent'] != target['joints'][n]['parent'])
    pairs = spec.get('meshes') or [{'base': n, 'target': n} for n in sorted(set(base['meshes']) & set(target['meshes']))]
    if not pairs:
        raise CompareRefused('meshes', 'the files share no mesh name; pair them with meshes [{"base", "target"}]')
    wanted = {}
    for k, row in enumerate(spec.get('vertices') or []):
        if row['mesh'] not in [p['base'] for p in pairs]:
            raise CompareRefused('vertices[%d].mesh' % k, 'mesh %s is not compared' % row['mesh'])
        wanted.setdefault(row['mesh'], {})[row['vertex']] = k
    meshes, rows, unmatched, followers = [], [], 0, dict((name, 0) for name in moved)
    for pair in pairs:
        if pair['base'] not in base['meshes'] or pair['target'] not in target['meshes']:
            raise CompareRefused('meshes', 'mesh %s or %s is missing' % (pair['base'], pair['target']))
        a, b = base['meshes'][pair['base']], target['meshes'][pair['target']]
        if not a['skinned'] or not b['skinned']:
            meshes.append({'base': pair['base'], 'target': pair['target'], 'compared': False, 'reason': 'not skinned in both files'})
            continue
        matched, missing = cs._pairing(a, b, spec['match'], spec['match_tolerance'])
        unmatched += missing
        sa, sb = cs._skinned(a, base['joints']), cs._skinned(b, target['joints'])
        stored, skinned, share = Worst(tol), Worst(tol), Worst(floor)
        other_joints, picked = 0, []
        for i, j in matched:
            at = {'base': i, 'target': j}
            stored.add(cs._distance(a['P'], b['P'], i, j), at)
            skinned.add(cs._distance(sa, sb, i, j), at)
            wa, wb = _shares(a['influences'][i], floor), _shares(b['influences'][j], floor)
            other_joints += set(wa) != set(wb)
            for joint in set(wa) | set(wb):
                share.add(abs(wa.get(joint, 0.) - wb.get(joint, 0.)), dict(at, joint=joint))
                if joint in followers:
                    followers[joint] += 1
            follow = sum(w for joint, w in wa.items() if joint in moved)
            if pair['base'] in wanted and i in wanted[pair['base']]:
                picked.append((wanted[pair['base']].pop(i), i, j, wa, wb))
            elif not spec.get('vertices') and follow > floor:
                picked.append((-follow, i, j, wa, wb))
                if len(picked) > 4096:
                    picked = sorted(picked, key=lambda p: p[:3])[:DEFAULT_ROWS]
        rows += [(rank, pair['base'], i, j, a['P'][3 * i:3 * i + 3], sb[3 * j:3 * j + 3], wa, wb) for rank, i, j, wa, wb in picked]
        meshes.append({'base': pair['base'], 'target': pair['target'], 'compared': True, 'vertices': [len(a['P']) // 3, len(b['P']) // 3],
                       'paired': len(matched), 'unpaired': missing, 'position': stored.report(), 'rest_skinned': skinned.report(),
                       'share': share.report(), 'vertices_with_other_joints': other_joints})
    if any(left for left in wanted.values()):
        mesh, left = next((m, l) for m, l in wanted.items() if l)
        raise CompareRefused('vertices[%d]' % min(left.values()), 'mesh %s has no paired vertex %d' % (mesh, min(left)))
    rows.sort(key=lambda row: row[:3])
    compared = [m for m in meshes if m['compared']]
    if not compared:
        raise CompareRefused('meshes', 'no pair is skinned in both files')
    kept = all(not m['position']['over_tolerance'] and not m['rest_skinned']['over_tolerance'] for m in compared) and not unmatched
    weights = all(not m['share']['over_tolerance'] and not m['vertices_with_other_joints'] for m in compared)
    tree = not only[0] and not only[1] and not parents
    for joint in changed:
        joint['vertices'] = followers[joint['joint']]
    return {'only_bones_moved': bool(changed) and kept and weights and tree and not stale,
            'positions_unchanged': kept, 'influences_unchanged': weights, 'joint_tree_unchanged': tree,
            'binds_follow_the_joints': not stale,
            'joints': {'changed': changed[:cs.MAX_LISTED], 'changed_count': len(changed), 'unchanged_count': same,
                       'stale_binds': stale[:64], 'only_in_base': only[0][:64], 'only_in_target': only[1][:64],
                       'parents_differ': parents[:64]},
            'meshes': meshes,
            'vertices': [{'mesh': mesh, 'base': i, 'target': j, 'position': [round(v, 9) for v in p],
                          'position_in_target': [round(v, 9) for v in q],
                          'influences_base': dict((k, round(v, 9)) for k, v in sorted(wa.items())),
                          'influences_target': dict((k, round(v, 9)) for k, v in sorted(wb.items()))}
                         for _, mesh, i, j, p, q, wa, wb in (rows if spec.get('vertices') else rows[:DEFAULT_ROWS])],
            'tolerance': tol, 'weight_tolerance': floor, 'match': spec['match'],
            'note': 'Matrices are column-major world rest matrices (glTF, metres). position is the stored base position, '
                    'position_in_target the rest position the target skin gives that vertex. A stale bind is a joint whose '
                    'world matrix x inverse bind differs between the files: its vertices leave their place at rest.'}


def run(args, runs, import_folder=None):
    """The compare_rebind reply (CompareRefused for a request or source refusal)."""
    spec = validate(args)
    reads = []
    for side in ('base', 'target'):
        data, label = cs.source_bytes(spec[side], side, runs, import_folder)
        try:
            reads.append((cs.read_skinned(data), {'source': label, 'sha256': hashlib.sha256(data).hexdigest()}))
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise CompareRefused(side, '%s cannot be read as a GLB: %s' % (label, error))
    report = compare(reads[0][0], reads[1][0], spec)
    report.update(base=reads[0][1], target=reads[1][1], started_houdini=False)
    return report
