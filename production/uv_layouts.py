"""The uv patterns of every uv_auto node: the worker writes them to artifacts/uv/<node>.json, the parent checks them and
makes the page artifacts/uv/<node>.html from them (uv_view.py).

Python 2.7 (worker) and 3 (parent), no Houdini imports.
"""
import hashlib
import json
import os

from number_arrays import packed, unpacked

FOLDER = 'uv'
KIND = 'uv_auto'
MAX_BYTES = 40000000
CLOSE = 1e-4           # the same measuring in another Python may round the last digits differently


def write_layouts(out, graph):
    """Worker: one file per uv_auto node, from what check_sculpt_cook() left on the item."""
    from file_security import check_path
    found = []
    for item in graph['nodes']:
        if item['type'] != KIND:
            continue
        faces, points, pick, layouts = item.pop('layouts')
        folder = os.path.join(out, FOLDER)
        if not found:
            os.mkdir(folder)
            check_path(out, folder)
        picked = [seed for seed, _ in layouts].index(item['params']['seed'] + pick)
        value = {'sizes': packed('I', [len(f) for f in faces]), 'corners': packed('I', [p for f in faces for p in f]),
                 'points': packed('f', [v for p in points for v in p]), 'picked': picked,
                 'patterns': [{'seed': seed, 'uv': packed('f', [v for ring in rings for c in ring for v in c])} for seed, rings in layouts]}
        data = json.dumps(value, sort_keys=True).encode('ascii')
        if len(data) > MAX_BYTES:
            raise ValueError('sculpting node %s: the uv patterns take %d bytes, more than %d: lower tries' % (item['id'], len(data), MAX_BYTES))
        with open(os.path.join(folder, item['id'] + '.json'), 'wb') as stream:
            stream.write(data)
        found.append({'node': item['id'], 'file': '%s/%s.json' % (FOLDER, item['id']), 'bytes': len(data),
                      'sha256': hashlib.sha256(data).hexdigest()})
    return found


def read_layouts(data):
    """(faces, points, picked, [(seed, rings)]) of a file of write_layouts()."""
    value = json.loads(data.decode('ascii'))
    sizes, corners, numbers = unpacked(value['sizes'], 'I'), unpacked(value['corners'], 'I'), unpacked(value['points'], 'f')
    points = [tuple(numbers[i:i + 3]) for i in range(0, len(numbers), 3)]
    if not sizes or min(sizes) < 3 or sum(sizes) != len(corners) or len(numbers) % 3 or max(corners) >= len(points):
        raise ValueError('uv pattern file: points and faces do not fit together')

    def split(values):
        out, start = [], 0
        for size in sizes:
            out.append(values[start:start + size])
            start += size
        return out
    patterns = []
    for entry in value['patterns']:
        uv = unpacked(entry['uv'], 'f')
        if len(uv) != 2 * len(corners):
            raise ValueError('uv pattern file: the uv does not fit the faces')
        patterns.append((entry['seed'], split([(uv[2 * k], uv[2 * k + 1]) for k in range(len(corners))])))
    if type(value['picked']) is not int or not 0 <= value['picked'] < len(patterns):
        raise ValueError('uv pattern file: no picked pattern')
    return split(corners), points, value['picked'], patterns


def _same(measured, said):
    return all(abs(measured[k] - said[k]) <= CLOSE * max(1., abs(said[k])) if type(said[k]) is float or type(measured[k]) is float
               else measured[k] == said[k] for k in measured)


def verified_layouts(job, request, report):
    """Parent: measure every pattern again outside Houdini, compare with the summary, and write the pages."""
    from file_security import check_path
    from schema import validate_sop_request
    from uv_view import build_page, part, pattern
    folder, claimed = os.path.join(job, 'artifacts', FOLDER), report.get('uv_layouts')
    nodes = [n for n in validate_sop_request(json.loads(request))[0]['nodes'] if n['type'] == KIND]
    if not nodes:
        if claimed is not None or os.path.exists(folder):
            raise ValueError('Unrequested uv patterns')
        return None
    if (not isinstance(claimed, list) or [c.get('node') for c in claimed] != [n['id'] for n in nodes]
            or set(os.listdir(folder)) != set(n['id'] + '.json' for n in nodes)):
        raise ValueError('uv pattern evidence is missing or inconsistent')
    summaries = dict((s['id'], s) for s in report['sculpts'])
    out = []
    for node, entry in zip(nodes, claimed):
        path = os.path.join(folder, node['id'] + '.json')
        check_path(job, path)
        if os.path.getsize(path) > MAX_BYTES:
            raise ValueError('uv pattern file is too large')
        with open(path, 'rb') as stream:
            data = stream.read()
        if entry != {'node': node['id'], 'file': '%s/%s.json' % (FOLDER, node['id']), 'bytes': len(data),
                     'sha256': hashlib.sha256(data).hexdigest()}:
            raise ValueError('uv pattern evidence differs from ' + node['id'] + '.json')
        faces, points, picked, patterns = read_layouts(data)
        summary = summaries[node['id']]
        said = [q for q in summary['patterns'] if q['same_as'] is None]
        if ([seed for seed, _ in patterns] != [q['seed'] for q in said] or patterns[picked][0] != summary['seed']
                or [len(points), len(faces)] != [summary['points'], summary['faces']]):
            raise ValueError('uv patterns differ from the summary of ' + node['id'])
        drawn = [pattern(faces, rings, points, seed) for seed, rings in patterns]
        for mine, theirs in zip(drawn, said):
            if not _same(mine['measure'], theirs):
                raise ValueError('uv pattern %d of %s does not measure as reported' % (theirs['seed'], node['id']))
        settings = dict((k, v) for k, v in node['params'].items() if k not in ('seed', 'tries'))
        text = build_page('UV: ' + node['id'], [part(node['id'], faces, points, drawn, picked, node['id'], settings,
                                                     (node['params']['seed'], node['params']['tries']))]).encode('utf-8')
        page = node['id'] + '.html'
        with open(os.path.join(folder, page), 'xb') as stream:
            stream.write(text)
        out.append(dict(entry, seed=summary['seed'], usage=summary['usage'], different_patterns=len(patterns),
                        page='artifacts/%s/%s' % (FOLDER, page), page_sha256=hashlib.sha256(text).hexdigest(), verified_outside_houdini=True))
    return out
