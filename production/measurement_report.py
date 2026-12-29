"""measurement_report: tie measurements made elsewhere to the files they are about, and count pixel differences.

A game engine, a scanner or another program measured something about a file this server made or read.  The report
checks that each named file still has its SHA-256, compares every value with what was expected, and for pairs of
PNG images counts the differing pixels and how two silhouettes overlap.  Nothing is written and no Houdini starts:
the reply is the report, and report_sha256 identifies it.
Python 3 (parent).
"""
import hashlib
import json
import math
import os
import re

import compare_skinned as cs
from compare_skinned import CompareRefused

MAX_FILES = 16
MAX_IMAGES = 8
MAX_MEASUREMENTS = 64
MAX_PIXELS = 2100000        # one image: 1920 x 1080 fits
MAX_TOTAL_PIXELS = 8400000  # all images of one call
MAX_ARTIFACTS = 2000
FILE_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,95}\Z')
LABEL = re.compile(r'^[A-Za-z0-9_][A-Za-z0-9 _.-]{0,63}\Z')
UNIT = re.compile(r'^[A-Za-z0-9%/^. -]{1,16}\Z')
LUMA = (.2126, .7152, .0722)


# ---- request ---------------------------------------------------------------------------------------------------

def _keys(item, where, required, optional):
    if not isinstance(item, dict) or set(item) - set(required) - set(optional) or not set(required) <= set(item):
        raise CompareRefused(where, 'needs ' + ', '.join(required) + ('; optional ' + ', '.join(optional) if optional else ''))


def _label(value, where):
    if not isinstance(value, str) or not LABEL.match(value):
        raise CompareRefused(where, 'needs 1 to 64 letters, digits, spaces or _.-')
    return value


def _source(item, where):
    named = 'file' if 'file' in item else 'job'
    value, digest = item.get(named), item.get('sha256')
    if ('file' in item) == ('job' in item) or not isinstance(value, str) or not isinstance(digest, str) or not cs.HEX.match(digest) \
            or not (FILE_RE if named == 'file' else cs.JOB).match(value) or '..' in value:
        raise CompareRefused(where, 'needs {"file": a name from list_import_files, "sha256"} or {"job": a 32-hex job ID, '
                                    '"sha256": the SHA-256 of a file that job made}')
    return {named: value, 'sha256': digest}


def _list(args, key, limit):
    items = args.get(key, [])
    if not isinstance(items, list) or len(items) > limit:
        raise CompareRefused(key, 'needs a list of at most %d entries' % limit)
    return items


def _value(value, where):
    """A finite number, or a point of 2 or 3 of them."""
    parts = value if isinstance(value, list) else [value]
    if not (1 if not isinstance(value, list) else 2) <= len(parts) <= 3 or \
            any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 1e15 for v in parts):
        raise CompareRefused(where, 'needs a number, or a list of 2 or 3 numbers')
    return [float(v) for v in parts] if isinstance(value, list) else float(value)


def _mask(value, where):
    if value is None:
        return {'by': 'alpha', 'threshold': .5}
    if not isinstance(value, dict) or value.get('by') not in ('alpha', 'brightness', 'background'):
        raise CompareRefused(where + '.by', 'needs "alpha", "brightness" or "background"')
    if value['by'] == 'background':
        _keys(value, where, ('by', 'color'), ('distance',))
        color = value['color']
        if not isinstance(color, list) or len(color) != 3 or any(type(c) is not int or not 0 <= c <= 255 for c in color):
            raise CompareRefused(where + '.color', 'needs [red, green, blue] from 0 to 255')
        distance = value.get('distance', 8)
        if type(distance) is not int or not 0 <= distance <= 254:
            raise CompareRefused(where + '.distance', 'needs a whole number from 0 to 254')
        return {'by': 'background', 'color': list(color), 'distance': distance}
    _keys(value, where, ('by',), ('threshold', 'dark'))
    dark = value.get('dark', False)
    if type(dark) is not bool or (dark and value['by'] == 'alpha'):
        raise CompareRefused(where + '.dark', 'needs true or false, with by "brightness" only')
    return {'by': value['by'], 'dark': dark, 'threshold': cs._number(value.get('threshold'), 0., 1., .5, where + '.threshold')}


def validate(args):
    if type(args) is not dict or set(args) - {'files', 'images', 'measurements'} or not (args.get('images') or args.get('measurements')):
        raise CompareRefused('', 'measurement_report takes files, images and measurements, with at least one image pair or measurement')
    spec = {'files': [], 'images': [], 'measurements': []}
    names = {}
    for k, item in enumerate(_list(args, 'files', MAX_FILES)):
        where = 'files[%d]' % k
        _keys(item, where, ('name', 'sha256'), ('file', 'job'))
        name = _label(item['name'], where + '.name')
        if name in names:
            raise CompareRefused(where + '.name', '%s names an earlier file' % name)
        names[name] = k
        spec['files'].append(dict(_source(item, where), name=name))
    seen = set()
    for k, item in enumerate(_list(args, 'images', MAX_IMAGES)):
        where = 'images[%d]' % k
        _keys(item, where, ('name', 'base', 'target'), ('mask', 'tolerance', 'region', 'max_different_share', 'min_overlap'))
        name = _label(item['name'], where + '.name')
        out = {'name': name, 'mask': _mask(item.get('mask'), where + '.mask')}
        for side in ('base', 'target'):
            if not isinstance(item[side], str) or item[side] not in names:
                raise CompareRefused('%s.%s' % (where, side), 'needs the name of an entry of files')
            out[side] = item[side]
        tolerance = item.get('tolerance', 2)
        if type(tolerance) is not int or not 0 <= tolerance <= 254:
            raise CompareRefused(where + '.tolerance', 'needs a whole number from 0 to 254 (steps of an 8-bit channel)')
        out['tolerance'] = tolerance
        region = item.get('region')
        if region is not None:
            if not isinstance(region, list) or len(region) != 4 or any(type(v) is not int or v < 0 for v in region) or not region[2] or not region[3]:
                raise CompareRefused(where + '.region', 'needs [left, top, width, height] in pixels')
            out['region'] = list(region)
        for key in ('max_different_share', 'min_overlap'):
            if key in item:
                out[key] = cs._number(item[key], 0., 1., None, '%s.%s' % (where, key))
        if name in seen:
            raise CompareRefused(where + '.name', '%s names an earlier entry' % name)
        seen.add(name)
        spec['images'].append(out)
    for k, item in enumerate(_list(args, 'measurements', MAX_MEASUREMENTS)):
        where = 'measurements[%d]' % k
        _keys(item, where, ('name', 'value'), ('unit', 'expected', 'tolerance', 'min', 'max', 'about', 'measured_by'))
        name = _label(item['name'], where + '.name')
        if name in seen:
            raise CompareRefused(where + '.name', '%s names an earlier entry' % name)
        seen.add(name)
        out = {'name': name, 'value': _value(item['value'], where + '.value')}
        if ('expected' in item) != ('tolerance' in item):
            raise CompareRefused(where, 'expected and tolerance go together')
        if 'expected' in item:
            out['expected'] = _value(item['expected'], where + '.expected')
            if isinstance(out['value'], list) != isinstance(out['expected'], list) or \
                    (isinstance(out['value'], list) and len(out['value']) != len(out['expected'])):
                raise CompareRefused(where + '.expected', 'needs the same shape as value')
            out['tolerance'] = cs._number(item['tolerance'], 0., 1e15, None, where + '.tolerance')
        for key in ('min', 'max'):
            if key in item:
                if isinstance(out['value'], list):
                    raise CompareRefused('%s.%s' % (where, key), 'fits a single number; use expected and tolerance for a point')
                out[key] = cs._number(item[key], -1e15, 1e15, None, '%s.%s' % (where, key))
        if out.get('min', -math.inf) > out.get('max', math.inf):
            raise CompareRefused(where + '.min', 'must not be above max')
        if 'unit' in item:
            if not isinstance(item['unit'], str) or not UNIT.match(item['unit']):
                raise CompareRefused(where + '.unit', 'needs 1 to 16 characters such as m, px or deg/s')
            out['unit'] = item['unit']
        if 'measured_by' in item:
            out['measured_by'] = _label(item['measured_by'], where + '.measured_by')
        about = item.get('about', [])
        if not isinstance(about, list) or len(about) > MAX_FILES or not all(isinstance(a, str) and a in names for a in about):
            raise CompareRefused(where + '.about', 'lists names of entries of files')
        out['about'] = list(about)
        spec['measurements'].append(out)
    return spec


def tool_schema():
    label = {'type': 'string', 'pattern': LABEL.pattern}
    number = {'type': 'number'}
    value = {'anyOf': [number, {'type': 'array', 'items': number, 'minItems': 2, 'maxItems': 3}]}
    whole = {'type': 'integer', 'minimum': 0, 'maximum': 254}
    item = lambda required, props: {'type': 'object', 'additionalProperties': False, 'required': required, 'properties': props}
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'files': {'type': 'array', 'maxItems': MAX_FILES, 'items': item(['name', 'sha256'], {
            'name': label, 'file': {'type': 'string', 'maxLength': 96}, 'job': {'type': 'string', 'pattern': cs.JOB.pattern},
            'sha256': {'type': 'string', 'pattern': cs.HEX.pattern}}),
            'description': 'the files the report is about: {"file", "sha256"} of the import folder or {"job", "sha256"} of a file '
                           'an earlier verified job made (a render.png, an export, geometry), each under a name'},
        'images': {'type': 'array', 'maxItems': MAX_IMAGES, 'items': item(['name', 'base', 'target'], {
            'name': label, 'base': label, 'target': label,
            'mask': item(['by'], {
                'by': {'type': 'string', 'enum': ['alpha', 'brightness', 'background']},
                'threshold': {'type': 'number', 'minimum': 0, 'maximum': 1, 'default': .5},
                'dark': {'type': 'boolean', 'default': False, 'description': 'by brightness: the subject is darker than threshold'},
                'color': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0, 'maximum': 255}, 'minItems': 3, 'maxItems': 3},
                'distance': dict(whole, default=8, description='by background: channel steps from color that still are background')}),
            'tolerance': dict(whole, default=2, description='channel steps (of 255) that do not count as a difference'),
            'region': {'type': 'array', 'items': {'type': 'integer', 'minimum': 0}, 'minItems': 4, 'maxItems': 4,
                       'description': 'only [left, top, width, height]'},
            'max_different_share': {'type': 'number', 'minimum': 0, 'maximum': 1},
            'min_overlap': {'type': 'number', 'minimum': 0, 'maximum': 1}}),
            'description': 'pairs of PNG files (names of files entries, same size); mask says what the silhouette is, default '
                           'alpha of .5 or more'},
        'measurements': {'type': 'array', 'maxItems': MAX_MEASUREMENTS, 'items': item(['name', 'value'], {
            'name': label, 'value': value, 'unit': {'type': 'string', 'pattern': UNIT.pattern}, 'expected': value,
            'tolerance': {'type': 'number', 'minimum': 0}, 'min': number, 'max': number,
            'about': {'type': 'array', 'items': label, 'maxItems': MAX_FILES, 'description': 'names of files entries'},
            'measured_by': dict(label, description='the program that measured it')}),
            'description': 'values measured outside this server: a number or a 2D/3D point, with expected and tolerance (distance '
                           'for a point) or min and max'}}}


# ---- files -----------------------------------------------------------------------------------------------------

def _file_bytes(source, where, runs, import_folder):
    """(bytes, label) of a file, checked against its SHA-256."""
    if 'file' in source:
        from file_io import _allowed
        if not _allowed(source['file']):
            raise CompareRefused(where + '.file', '%s is not a kind of file list_import_files shows' % source['file'])
        return cs.source_bytes(source, where, runs, import_folder)
    run = os.path.join(runs, source['job'])
    if cs.written_record(run):
        return cs.source_bytes(source, where, runs, import_folder)
    try:
        process = cs._read_json(os.path.join(run, 'PROCESS.json'))
    except (IOError, OSError, ValueError):
        raise CompareRefused(where + '.job', 'no finished job %s in this server folder' % source['job'])
    if not isinstance(process, dict) or not any(k.endswith('_verified') and v is True for k, v in process.items()):
        raise CompareRefused(where + '.job', 'job %s was not verified' % source['job'])
    count = 0
    for folder, folders, names in os.walk(os.path.join(run, 'artifacts')):
        folders.sort()
        for name in sorted(names):
            path = os.path.join(folder, name)
            count += 1
            if count > MAX_ARTIFACTS:
                break
            if os.path.islink(path) or os.path.getsize(path) > cs.MAX_BYTES:
                continue
            with open(path, 'rb') as handle:
                data = handle.read()
            if hashlib.sha256(data).hexdigest() == source['sha256']:
                return data, 'job %s %s' % (source['job'], name)
    raise CompareRefused(where + '.sha256', 'job %s has no file with that SHA-256' % source['job'])


# ---- images ----------------------------------------------------------------------------------------------------

def decode(blob, where, most=None):
    """(width, height, [R, G, B, A] each a list of rows of bytes), 16-bit files by their high byte."""
    import zlib
    from contact_sheet import _chunks
    from render_png import CHANNELS, SIGNATURE, _unfilter
    if blob[:8] != SIGNATURE:
        raise CompareRefused(where, 'is not a PNG')
    try:
        header, idat = _chunks(blob)
        width, height, depth, colour, _, _, interlace = header
        if depth not in (8, 16) or colour not in CHANNELS or interlace:
            raise CompareRefused(where, 'needs an 8 or 16-bit grey, RGB or RGBA PNG without a palette or interlacing')
        if not 0 < width * height <= (most or MAX_PIXELS):
            raise CompareRefused(where, '%d x %d is more than %d pixels' % (width, height, most or MAX_PIXELS))
        size, channels = depth // 8, CHANNELS[colour]
        wanted = height * (1 + width * channels * size)
        data = zlib.decompressobj().decompress(bytes(idat), wanted)
        if len(data) != wanted:
            raise ValueError('short')
        rows = _unfilter(data, width, height, channels * size)
    except (ValueError, IndexError, TypeError, zlib.error) as error:
        if isinstance(error, CompareRefused):
            raise
        raise CompareRefused(where, 'cannot be read as a PNG')
    step = channels * size
    planes = [[bytes(row[c * size::step]) for row in rows] for c in range(channels)]
    alpha = planes.pop() if colour in (4, 6) else [b'\xff' * width] * height
    return width, height, (planes if len(planes) == 3 else planes * 3) + [alpha]


def _silhouette(planes, mask, rows, left, right):
    """Rows of 0/1 bytes: 1 where the subject is."""
    if mask['by'] == 'alpha':
        table = bytes(int(v / 255. >= mask['threshold']) for v in range(256))
        return [planes[3][y][left:right].translate(table) for y in rows]
    if mask['by'] == 'background':
        tables = [bytes(int(abs(v - c) > mask['distance']) for v in range(256)) for c in mask['color']]
        out = []
        for y in rows:
            r, g, b = (int.from_bytes(planes[c][y][left:right].translate(tables[c]), 'big') for c in range(3))
            out.append((r | g | b).to_bytes(right - left, 'big'))
        return out
    limit, dark = mask['threshold'] * 255., mask['dark']
    r0, g0, b0 = LUMA
    return [bytes(((r0 * r + g0 * g + b0 * b) >= limit) != dark for r, g, b in
                  zip(planes[0][y][left:right], planes[1][y][left:right], planes[2][y][left:right])) for y in rows]


def _extent(rows, left, top):
    """Pixel count, bounding box [left, top, right, bottom] (inclusive) and centroid of a silhouette."""
    count, sx, sy, box = 0, 0, 0, None
    for y, row in enumerate(rows):
        n = row.count(1)
        if not n:
            continue
        first, last = row.index(1), row.rindex(1)
        box = [first, y, last, y] if box is None else [min(box[0], first), box[1], max(box[2], last), y]
        count += n
        sy += n * y
        sx += sum(x for x in range(first, last + 1) if row[x]) if n < last - first + 1 else (first + last) * n // 2
    if not count:
        return {'pixels': 0, 'box': None, 'centroid': None}
    return {'pixels': count, 'box': [box[0] + left, box[1] + top, box[2] + left, box[3] + top],
            'centroid': [round(sx / count + left, 4), round(sy / count + top, 4)]}


def compare_images(base, target, item, where):
    """The pixel tally of two decoded images."""
    if base[:2] != target[:2]:
        raise CompareRefused(where, 'the images differ in size: %d x %d and %d x %d' % (base[:2] + target[:2]))
    width, height = base[:2]
    left, top, across, down = item.get('region', [0, 0, width, height])
    if left + across > width or top + down > height:
        raise CompareRefused(where + '.region', 'reaches outside the %d x %d image' % (width, height))
    right, rows = left + across, range(top, top + down)
    different, total, worst = 0, 0, (0, None)
    for y in rows:
        a, b = [p[y][left:right] for p in base[2]], [p[y][left:right] for p in target[2]]
        if a == b:
            continue
        gaps = [bytes(abs(u - v) for u, v in zip(p, q)) for p, q in zip(a, b)]
        largest = [max(g) for g in zip(*gaps)]
        total += sum(sum(g) for g in gaps)
        different += sum(g > item['tolerance'] for g in largest)
        peak = max(largest)
        if peak > worst[0]:
            worst = (peak, [largest.index(peak) + left, y])
    masks = [_silhouette(image[2], item['mask'], rows, left, right) for image in (base, target)]
    both = only_base = only_target = 0
    first = None
    for y, (a, b) in enumerate(zip(*masks)):
        if a == b:
            both += a.count(1)
            continue
        shared = (int.from_bytes(a, 'big') & int.from_bytes(b, 'big')).to_bytes(across, 'big').count(1)
        both += shared
        only_base += a.count(1) - shared
        only_target += b.count(1) - shared
        if first is None:
            first = [next(x for x in range(across) if a[x] != b[x]) + left, y + top]
    pixels, union = across * down, both + only_base + only_target
    extents = [_extent(m, left, top) for m in masks]
    boxes = [e['box'] for e in extents]
    centres = [e['centroid'] for e in extents]
    return {'size': [width, height], 'region': [left, top, across, down], 'pixels': pixels, 'tolerance': item['tolerance'],
            'different_pixels': different, 'different_share': round(different / pixels, 9),
            'mean_difference': round(total / 4. / pixels, 9), 'largest_difference': {'steps': worst[0], 'pixel': worst[1]},
            'silhouette': {'mask': item['mask'], 'base': extents[0], 'target': extents[1], 'in_both': both, 'only_in_base': only_base,
                           'only_in_target': only_target, 'overlap': round(both / union, 9) if union else None,
                           'first_difference': first,
                           'box_shift': [b - a for a, b in zip(*boxes)] if all(boxes) else None,
                           'centroid_shift': [round(b - a, 4) for a, b in zip(*centres)] if all(centres) else None}}


# ---- report ----------------------------------------------------------------------------------------------------

def _judge(item):
    """A measurement with its deviation and whether it is within its limits (None without limits)."""
    out, checks = dict(item), []
    if 'expected' in item:
        a, b = item['value'], item['expected']
        out['deviation'] = round(math.dist(a, b) if isinstance(a, list) else a - b, 12)
        checks.append(abs(out['deviation']) <= item['tolerance'] * (1. + 1e-12))
    if 'min' in item:
        checks.append(item['value'] >= item['min'])
    if 'max' in item:
        checks.append(item['value'] <= item['max'])
    out['within_limits'] = all(checks) if checks else None
    return out


def run(args, runs, import_folder=None):
    """The measurement_report reply (CompareRefused for a request or file refusal)."""
    spec = validate(args)
    used = set(item[side] for item in spec['images'] for side in ('base', 'target'))
    files, images, pixels = [], {}, 0
    for k, item in enumerate(spec['files']):
        data, label = _file_bytes(item, 'files[%d]' % k, runs, import_folder)
        files.append({'name': item['name'], 'source': label, 'sha256': item['sha256'], 'bytes': len(data)})
        if item['name'] in used:
            images[item['name']] = decode(data, 'files[%d]' % k)
            pixels += images[item['name']][0] * images[item['name']][1]
            if pixels > MAX_TOTAL_PIXELS:
                raise CompareRefused('files[%d]' % k, 'the images together have more than %d pixels; split the call' % MAX_TOTAL_PIXELS)
    compared = []
    for k, item in enumerate(spec['images']):
        entry = dict(compare_images(images[item['base']], images[item['target']], item, 'images[%d]' % k),
                     name=item['name'], base=item['base'], target=item['target'])
        checks = []
        if 'max_different_share' in item:
            entry['max_different_share'] = item['max_different_share']
            checks.append(entry['different_share'] <= item['max_different_share'])
        if 'min_overlap' in item:
            entry['min_overlap'] = item['min_overlap']
            checks.append(entry['silhouette']['overlap'] is not None and entry['silhouette']['overlap'] >= item['min_overlap'])
        entry['within_limits'] = all(checks) if checks else None
        compared.append(entry)
    judged = [_judge(item) for item in spec['measurements']]
    everything = compared + judged
    report = {'files': files, 'images': compared, 'measurements': judged,
              'within_limits': all(e['within_limits'] is not False for e in everything),
              'outside_limits': [e['name'] for e in everything if e['within_limits'] is False],
              'without_limits': [e['name'] for e in everything if e['within_limits'] is None]}
    canonical = json.dumps(report, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return dict(report, report_sha256=hashlib.sha256(canonical.encode('utf-8')).hexdigest(), started_houdini=False,
                note='The values under measurements are what the caller sent; this server checked only the files, the image '
                     'counts and the comparison with the limits. overlap is pixels in both silhouettes / pixels in either. '
                     'Pixels count from the top left; boxes include their last pixel. Channel steps are of 255 (16-bit '
                     'files by their high byte).')
