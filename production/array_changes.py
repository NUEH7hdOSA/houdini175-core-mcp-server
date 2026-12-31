"""array_changes: which arrays of a new .glb or .obj differ from the old file, only the rows that changed, and whether all else stayed.  No Houdini.

Every array is compared number by number (no tolerance unless asked for): points, normals, uv, colours, joints, weights, faces and morph
targets of each mesh, inverse binds, animation times and values.  What is no array (nodes, materials with their pictures, extras) is
compared too.  expected names what was meant to change; anything else that changed makes ok false.  Python 3 (parent).
"""
import json
import math
import os
import re
import uuid

import compare_skinned as cs
import picture_views as pv
from compare_skinned import CompareRefused
from glb_io import WIDTH, _accessor

KEYS = {'pairs', 'base', 'target', 'expected', 'tolerance', 'give', 'rows', 'write'}
GIVE = ('target', 'difference', 'none')
MAX_EXPECTED = 64
MAX_PAIRS = 32
MAX_ROWS = 20000          # rows of values in one reply
MAX_FILE_NUMBERS = 6000000
MAX_RANGES = 200
FILE = 'changes.json'


# ---- request --------------------------------------------------------------------------------------------------------

def tool_schema():
    source = lambda text: {'type': 'object', 'required': ['sha256'], 'additionalProperties': False, 'description': text, 'properties': {
        'file': {'type': 'string', 'maxLength': 96}, 'job': {'type': 'string', 'pattern': cs.JOB.pattern}, 'sha256': {'type': 'string', 'pattern': cs.HEX.pattern}}}
    pattern = {'type': 'string', 'minLength': 1, 'maxLength': 256}
    base, target = source('the .glb or .obj before (import folder or an earlier job)'), source('the same kind of file after the change')
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'base': base, 'target': target,
        'pairs': {'type': 'array', 'minItems': 1, 'maxItems': MAX_PAIRS, 'description': 'instead of base and target: many files at once; the reply names only the parts that changed', 'items': {
            'type': 'object', 'required': ['base', 'target'], 'additionalProperties': False, 'properties': {'base': base, 'target': target}}},
        'expected': {'type': 'array', 'maxItems': MAX_EXPECTED, 'description': 'what was meant to change; [] = nothing. Without it the changes are only listed', 'items': {'oneOf': [
            dict(pattern, description='name of an array as the reply gives it, * for any text: "face.POSITION", "face.morph.blink*"'),
            {'type': 'object', 'required': ['array', 'rows'], 'additionalProperties': False, 'properties': {
                'array': pattern, 'rows': {'type': 'array', 'minItems': 1, 'maxItems': 2000, 'description': 'only these rows: ranges [first, last]',
                                           'items': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 2, 'maxItems': 2}}}}]}},
        'tolerance': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': 0, 'description': 'a number that differs by at most this counts as the same'},
        'give': {'type': 'string', 'enum': list(GIVE), 'default': 'target', 'description': 'values of the changed rows: those of target, target minus base, or none'},
        'rows': {'type': 'integer', 'minimum': 0, 'maximum': MAX_ROWS, 'default': 200, 'description': 'rows of values in the reply, all arrays together'},
        'write': {'type': 'boolean', 'default': False, 'description': 'also write every changed row to %s' % FILE}}}


def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or not {'base', 'target'} <= set(args):
        raise CompareRefused('', 'array_changes takes base and target, or pairs of them, and optional ' + ', '.join(sorted(KEYS - {'pairs', 'base', 'target'})))
    spec = dict((k, pv.source(args[k], k, pv.FILE, '.glb or .obj')) for k in ('base', 'target'))
    spec['tolerance'] = cs._number(args.get('tolerance'), 0, 1, 0., 'tolerance')
    spec['give'], spec['write'], spec['rows'] = args.get('give', 'target'), args.get('write', False), args.get('rows', 200)
    if spec['give'] not in GIVE:
        raise CompareRefused('give', 'needs one of ' + ', '.join(GIVE))
    if type(spec['write']) is not bool:
        raise CompareRefused('write', 'needs true or false')
    if type(spec['rows']) is not int or not 0 <= spec['rows'] <= MAX_ROWS:
        raise CompareRefused('rows', 'needs a whole number from 0 to %d' % MAX_ROWS)
    spec['expected'] = None
    if 'expected' in args:
        if not isinstance(args['expected'], list) or len(args['expected']) > MAX_EXPECTED:
            raise CompareRefused('expected', 'needs a list of up to %d names' % MAX_EXPECTED)
        spec['expected'] = []
        for n, item in enumerate(args['expected']):
            where, rows = 'expected[%d]' % n, None
            if isinstance(item, dict):
                rows = item.get('rows')
                if set(item) != {'array', 'rows'} or not isinstance(rows, list) or not 1 <= len(rows) <= 2000 or not all(
                        isinstance(r, list) and len(r) == 2 and all(type(v) is int and v >= 0 for v in r) and r[0] <= r[1] for r in rows):
                    raise CompareRefused(where, 'needs {"array": name, "rows": [[first, last], ...]}')
                item = item['array']
            if not isinstance(item, str) or not 1 <= len(item) <= 256:
                raise CompareRefused(where, 'needs the name of an array')
            spec['expected'].append((item, re.compile('.*'.join(re.escape(p) for p in item.split('*')) + r'\Z', re.S), rows))
    return spec


# ---- files ----------------------------------------------------------------------------------------------------------

class Contents(object):
    """arrays {name: (numbers per row, key, function that reads the numbers)}; equal keys mean equal numbers.  others {name: value}."""

    def __init__(self, data):
        self.arrays, self.others = {}, {}
        (self._glb if data[:4] == b'glTF' else self._obj)(data)

    def _name(self, name):
        n, whole = 1, name
        while whole in self.arrays or whole in self.others:
            n += 1
            whole = '%s#%d' % (name, n)
        return whole

    def _array(self, name, width, key, load):
        self.arrays[self._name(name)] = width, key, load

    def _obj(self, data):
        rows, others, faces = {b'v': [], b'vt': [], b'vn': []}, [], [[], [], [], []]
        for line in data.splitlines():
            fields = line.split(b'#')[0].split()
            if not fields:
                continue
            if fields[0] in rows:
                rows[fields[0]].append(tuple(float(v) for v in fields[1:]))
            elif fields[0] == b'f':
                counts = [len(rows[k]) for k in (b'v', b'vt', b'vn')]
                corners = [(c.split(b'/') + [b'', b''])[:3] for c in fields[1:]]
                for k in range(3):          # numbers from 0, -1 where a corner has none
                    ids = [int(c[k]) if c[k] else 0 for c in corners]
                    faces[k].append(tuple(i - 1 if i > 0 else counts[k] + i if i else -1 for i in ids))
            else:
                others.append((len(faces[0]), b' '.join(fields).decode('utf-8', 'replace')))
        for name, values in (('points', rows[b'v']), ('uv', rows[b'vt']), ('normals', rows[b'vn']), ('faces', faces[0]), ('faces.uv', faces[1]), ('faces.normals', faces[2])):
            self._array(name, None, None, lambda values=values: values)
        self.others['objects, groups and materials'] = others

    def _glb(self, data):
        from mesh_deform import _digest, _plain, _raw
        read = cs.read_skinned(data, triangles=False, most=pv_vertices())
        document, blob, cache = read['document'], read['blob'], {}
        nodes = document.get('nodes', [])
        node_name = lambda i: nodes[i].get('name', 'node_%d' % i)

        def add(name, index, width=None):
            if 'sparse' in document['accessors'][index]:
                raise CompareRefused('', 'array %s is stored sparse, which this check does not read' % name)
            self._array(name, width or WIDTH[document['accessors'][index]['type']], _raw(read, index), lambda: _accessor(document, blob, index, cache)[0])
        mesh_names = []
        for m, mesh in enumerate(document.get('meshes', [])):
            name = mesh.get('name') or 'mesh_%d' % m
            name = name if name not in mesh_names else '%s#%d' % (name, m)
            mesh_names.append(name)
            primitives = mesh.get('primitives', [])
            for p, primitive in enumerate(primitives):
                here = name if len(primitives) == 1 else '%s.%d' % (name, p)
                for key, index in primitive['attributes'].items():
                    add('%s.%s' % (here, key), index)
                if 'indices' in primitive:
                    add(here + '.faces', primitive['indices'], 3 if primitive.get('mode', 4) == 4 else 1)
                labels = (mesh.get('extras') or {}).get('targetNames') or (primitive.get('extras') or {}).get('targetNames') or []
                for t, target in enumerate(primitive.get('targets', [])):
                    for key, index in target.items():
                        add('%s.morph.%s.%s' % (here, labels[t] if t < len(labels) else 'target_%d' % t, key), index)
                self.others[self._name(here + '.material')] = _plain(read, document['materials'][primitive['material']]) if 'material' in primitive else None
                self.others[self._name(here + '.settings')] = dict((k, v) for k, v in primitive.items() if k not in ('attributes', 'indices', 'targets', 'material'))
            self.others[self._name(name + '.settings')] = dict((k, v) for k, v in mesh.items() if k not in ('primitives', 'name'))
        for s, skin in enumerate(document.get('skins', [])):
            name = 'skin.' + (skin.get('name') or str(s))
            self.others[self._name(name + '.joints')] = [node_name(i) for i in skin['joints']]
            if 'inverseBindMatrices' in skin:
                add(name + '.inverse_binds', skin['inverseBindMatrices'])
        for a, animation in enumerate(document.get('animations', [])):
            for channel in animation['channels']:
                sampler, aim = animation['samplers'][channel['sampler']], channel['target']
                name = 'animation.%s.%s.%s' % (animation.get('name') or a, node_name(aim['node']) if 'node' in aim else 'none', aim['path'])
                add(name + '.times', sampler['input'])
                add(name + '.values', sampler['output'])
                self.others[self._name(name + '.interpolation')] = sampler.get('interpolation', 'LINEAR')
        for i, node in enumerate(nodes):
            value = dict((k, v) for k, v in node.items() if k not in ('children', 'mesh', 'skin'))
            value['parent'] = node_name(read['parents'][i]) if i in read['parents'] else None
            if 'mesh' in node:
                value['mesh'] = mesh_names[node['mesh']]
            if 'skin' in node:
                value['skin'] = document['skins'][node['skin']].get('name') or node['skin']
            self.others[self._name('node.' + node_name(i))] = value
        self.others['images'] = [_digest(read, image['bufferView']) if 'bufferView' in image else image.get('uri') for image in document.get('images', [])]
        self.others['file extensions and extras'] = dict((k, document.get(k)) for k in ('extensions', 'extras', 'extensionsUsed'))


def pv_vertices():
    from look_mesh import MAX_VERTICES
    return MAX_VERTICES


# ---- comparison -----------------------------------------------------------------------------------------------------

def _rows(width, values):
    return values if width is None else [tuple(values[k:k + width]) for k in range(0, len(values), width)]


def _ranges(rows):
    out = []
    for r in rows:
        if out and out[-1][1] == r - 1:
            out[-1][1] = r
        else:
            out.append([r, r])
    return out


def _far(one, two, tolerance):
    return len(one) != len(two) or any(p != q and not abs(p - q) <= tolerance for p, q in zip(one, two))


def difference(one, two, tolerance):
    """(rows of the target that changed or are new, summary) of two arrays, or None when they agree."""
    if one[1] is not None and one[1] == two[1]:
        return None
    before, after = _rows(one[0], one[2]()), _rows(two[0], two[2]())
    if before == after:
        return None
    shared = min(len(before), len(after))
    changed = [r for r in range(shared) if before[r] != after[r] and _far(before[r], after[r], tolerance)]
    if not changed and len(before) == len(after):
        return None
    entry = {'changed_rows': len(changed), 'of': len(after)}
    if len(before) != len(after):
        entry['rows_before'] = len(before)
        entry['new_rows' if len(after) > len(before) else 'removed_rows'] = abs(len(after) - len(before))
    sizes = [(max(abs(p - q) for p, q in zip(before[r], after[r])), r) for r in changed if len(before[r]) == len(after[r]) and before[r]]
    if sizes:
        size, row = max(sizes, key=lambda s: (s[0] if math.isfinite(s[0]) else math.inf, -s[1]))
        entry.update(largest=size if math.isfinite(size) else None, largest_row=row)
    return before, after, changed + list(range(shared, len(after))), entry


def _wrong(name, rows, whole, expected):
    """Rows of a changed array nobody expected; whole: the number of rows changed, so ranges of rows cannot cover it."""
    left = set(rows)
    for _, pattern, ranges in expected:
        if pattern.match(name):
            if ranges is None:
                return None
            if not whole:
                left = set(r for r in left if not any(a <= r <= b for a, b in ranges))
    return sorted(left) if left or whole else None


def _same(one, two, tolerance):
    if tolerance and type(one) in (int, float) and type(two) in (int, float):
        return abs(one - two) <= tolerance
    if isinstance(one, dict) and isinstance(two, dict):
        return set(one) == set(two) and all(_same(one[k], two[k], tolerance) for k in one)
    if isinstance(one, (list, tuple)) and isinstance(two, (list, tuple)):
        return len(one) == len(two) and all(_same(p, q, tolerance) for p, q in zip(one, two))
    return one == two


def compact(reply):
    if 'files' in reply:
        return dict((k, v) for k, v in dict(reply, **_short(reply['files'])).items() if k in ('ok', 'changed_files', 'same_files', 'warnings'))
    line = lambda e: dict((k, v) for k, v in e.items() if k in ('array', 'changed_rows', 'of', 'new_rows', 'removed_rows', 'largest', 'unexpected_rows'))
    changed = sorted(reply['changed'], key=lambda e: 'unexpected_rows' not in e)
    out = dict((k, v) for k, v in reply.items() if k not in ('changed', 'same', 'other_changes'))
    out.update(changed=[line(e) for e in changed], same_arrays=len(reply['same']))
    if any('values' in e for e in changed):
        out['values_at'] = 'job_result path changed[n].values'
    if reply['other_changes']:
        out['other_changes'] = [e['what'] for e in reply['other_changes']]
    return out


def _many(args, runs, import_folder):
    """The short list for many files: what each is (name and hash) and which parts of it changed."""
    if {'base', 'target', 'give', 'rows', 'write'} & set(args):
        raise CompareRefused('pairs', 'goes with expected and tolerance only; for the values ask again with base and target of one file')
    pairs = args['pairs']
    if not isinstance(pairs, list) or not 1 <= len(pairs) <= MAX_PAIRS or not all(isinstance(p, dict) and set(p) == {'base', 'target'} for p in pairs):
        raise CompareRefused('pairs', 'needs 1 to %d entries {"base", "target"}' % MAX_PAIRS)
    rest, files, met = dict((k, args[k]) for k in ('expected', 'tolerance') if k in args), [], set()
    for n, pair in enumerate(pairs):
        validate(dict(rest, **pair))
    for n, pair in enumerate(pairs):
        try:
            one = _pair(dict(rest, give='none', **pair), runs, import_folder, met)
        except CompareRefused as refused:
            path = str(refused.path)
            raise CompareRefused('pairs[%d].%s' % (n, path) if path.startswith(('base', 'target')) else path or 'pairs[%d]' % n, str(refused))
        parts, wrong = {}, []
        for entry in one['changed'] + one['other_changes']:
            name = entry.get('array') or entry['what']
            part, _, what = name.rpartition('.morph.') if '.morph.' in name else name.partition('.') if name.startswith(('node.', 'skin.', 'animation.')) else name.rpartition('.')
            parts.setdefault(part or 'file', []).append('morph.' + what if '.morph.' in name else what)
            if 'unexpected_rows' in entry or 'unexpected' in entry:
                wrong.append(name)
        row = {'file': one['target'], 'base_sha256': pair['base']['sha256'], 'target_sha256': pair['target']['sha256'], 'ok': one['ok'], 'identical': one['identical'], 'changed': parts}
        if one['base'] != one['target']:
            row['base'] = one['base']
        if wrong:
            row['unexpected'] = wrong
        files.append(row)
    idle = [t for k, t in enumerate(e if isinstance(e, str) else e['array'] for e in args.get('expected', ())) if k not in met]
    return {'ok': all(f['ok'] for f in files), 'identical': all(f['identical'] for f in files), 'files': files, 'warnings': ['no file has an array called ' + ', '.join(idle[:12])] if idle else [],
            'started_houdini': False}


def _short(files):
    """The short list: one line per file that changed, names and hashes of the others."""
    ident = lambda f: '%s %s' % (f['file'], f['target_sha256'][:8])
    changed = []
    for f in files:
        if f['identical']:
            continue
        kinds = dict((part, sorted(set('morph' if w.startswith('morph.') else w for w in what))) for part, what in f['changed'].items())
        entry = {'file': ident(f), 'was': f['base_sha256'][:8], 'changed': dict((p, w if len(w) <= 8 else '%d kinds' % len(w)) for p, w in list(kinds.items())[:12])}
        if len(kinds) > 12:
            entry['more_parts'] = len(kinds) - 12
        if 'unexpected' in f:
            entry['unexpected'] = f['unexpected'][:6]
        changed.append(entry)
    return {'changed_files': changed, 'same_files': [ident(f) for f in files if f['identical']]}


def run(args, runs, import_folder=None):
    """The array_changes reply (CompareRefused for a request or file refusal)."""
    if isinstance(args, dict) and 'pairs' in args:
        if set(args) - KEYS:
            raise CompareRefused('', 'array_changes takes pairs, and optional expected, tolerance')
        return _many(args, runs, import_folder)
    return _pair(args, runs, import_folder)


def _pair(args, runs, import_folder, met=None):
    """One file against its base; met: numbers of the expected names that some file has (then a name may be absent here)."""
    from measurement_report import _file_bytes
    spec, files, labels = validate(args), [], []
    for side in ('base', 'target'):
        data, label = _file_bytes(spec[side], side, runs, import_folder)
        labels.append((label, data[:4] == b'glTF'))
        try:
            files.append(Contents(data))
        except CompareRefused:
            raise
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
            raise CompareRefused(side, 'the file cannot be read: %s' % (str(error)[:200] or type(error).__name__))
    if labels[0][1] != labels[1][1]:
        raise CompareRefused('target', 'needs the same kind of file as base (.glb or .obj)')
    base, target = files
    names = list(base.arrays) + [n for n in target.arrays if n not in base.arrays]
    others = list(base.others) + [n for n in target.others if n not in base.others]
    expected = spec['expected']
    for n, (text, pattern, _) in enumerate(expected or ()):
        if any(pattern.match(k) for k in names + others):
            if met is not None:
                met.add(n)
        elif met is None:
            raise CompareRefused('expected[%d]' % n, 'no array is called %s; there are %s' % (text, ', '.join(names[:40])))
    changed, same, whole_file, room, numbers = [], [], [], spec['rows'], 0
    for name in names:
        if name not in base.arrays or name not in target.arrays:
            only = 'base' if name in base.arrays else 'target'
            width, _, load = files[only == 'target'].arrays[name]
            after = _rows(width, load()) if only == 'target' else []
            rows, entry = list(range(len(after))), {'array': name, 'only_in': only}
            before, whole = [], True
        else:
            try:
                got = difference(base.arrays[name], target.arrays[name], spec['tolerance'])
            except (ValueError, KeyError, IndexError, TypeError) as error:
                raise CompareRefused('target', '%s cannot be read: %s' % (name, str(error)[:200]))
            if got is None:
                same.append(name)
                continue
            before, after, rows, entry = got
            whole = len(before) != len(after)
            entry = dict({'array': name}, **entry)
        if expected is not None:
            wrong = _wrong(name, rows, whole, expected)
            if wrong is not None:
                entry['unexpected_rows'] = len(wrong)
                entry['unexpected'] = _ranges(wrong)[:MAX_RANGES]
        ranges = _ranges(rows)
        entry['ranges'] = ranges[:MAX_RANGES]
        if len(ranges) > MAX_RANGES:
            entry['ranges_not_listed'] = len(ranges) - MAX_RANGES

        def value(r):
            new = after[r]
            if spec['give'] == 'difference' and r < len(before) and len(before[r]) == len(new):
                new = [q - p for p, q in zip(before[r], new)]
            return [r] + [v if math.isfinite(v) else None for v in new]
        if spec['give'] != 'none':
            shown = rows[:room]
            room -= len(shown)
            if shown:
                entry['values'] = [value(r) for r in shown]
            if len(shown) < len(rows):
                entry['values_not_listed'] = len(rows) - len(shown)
        if spec['write']:
            numbers += sum(len(after[r]) + 1 for r in rows)
            if numbers > MAX_FILE_NUMBERS:
                raise CompareRefused('write', 'more than %d numbers changed: the target file itself is the shorter way' % MAX_FILE_NUMBERS)
            whole_file.append(dict((k, entry[k]) for k in ('array', 'only_in', 'of', 'rows_before') if k in entry))
            whole_file[-1]['values'] = [value(r) for r in rows]
        changed.append(entry)
    other = []
    for name in others:
        one, two = base.others.get(name), target.others.get(name)
        if (name in base.others) == (name in target.others) and _same(one, two, spec['tolerance']):
            continue
        entry = {'what': name}
        if name not in base.others or name not in target.others:
            entry['only_in'] = 'base' if name in base.others else 'target'
        elif isinstance(one, dict) and isinstance(two, dict):
            entry['fields'] = sorted(k for k in set(one) | set(two) if k not in one or k not in two or not _same(one[k], two[k], spec['tolerance']))
        if expected is not None and not any(pattern.match(name) and rows is None for _, pattern, rows in expected):
            entry['unexpected'] = True
        other.append(entry)
    reply = {'ok': not any('unexpected' in e for e in changed + other), 'identical': not changed and not other, 'base': labels[0][0], 'target': labels[1][0],
             'changed': changed, 'other_changes': other, 'same': same, 'warnings': [], 'started_houdini': False}
    if expected is not None:
        idle = [text for text, pattern, _ in expected if not any(pattern.match(e.get('array') or e.get('what')) for e in changed + other)]
        if idle:
            reply['warnings'].append('expected to change, but the same in both files: ' + ', '.join(idle[:12]))
    if spec['give'] != 'none':
        reply['a_row_of_values'] = '[row, numbers of %s]; rows count from 0' % ('target' if spec['give'] == 'target' else 'target minus base (new rows as they are)')
    if spec['write'] and changed:
        from file_export import deliver_exports
        job = uuid.uuid4().hex
        folder = os.path.join(runs, job, 'artifacts', 'export')
        os.makedirs(folder)
        with open(os.path.join(folder, FILE), 'x', encoding='utf-8') as out:
            json.dump({'base': spec['base'], 'target': spec['target'], 'give': spec['give'] if spec['give'] != 'none' else 'target', 'arrays': whole_file}, out, allow_nan=False)
        delivered = deliver_exports(os.path.join(runs, job), job, folder='export')
        reply.update(job=job, file=FILE, artifact_directory=folder, delivered_to_export_folder=bool(delivered))
    return reply
