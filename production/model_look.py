"""model_look: pictures of a finished model without Houdini: its plain colours and the same form as grey clay, seen the same way.

What is visible is worked out once per direction and painted once per look, so every pixel of the pictures of one direction shows
the same place.  Wrong in the clay: the form.  Right in the clay and wrong in colour: the texture, its uv or the material.
On request also a page in which a person turns both at once and marks what is wrong (view_page.py, view3d.js).
Nothing is changed.  No Houdini, no numpy.  Python 3 (parent).
"""
import base64
import hashlib
import json
import math
import os

import compare_skinned as cs
import look_mesh
import picture_views as pv
import review_store
from compare_skinned import CompareRefused
from number_arrays import packed
from picture_compare import _beside, encode, save
from uv_view import PAGES, show
from view_page import page, read_asset

KEYS = {'model', 'views', 'looks', 'close_up', 'height', 'page', 'open'}
LOOKS = ('colour', 'clay', 'facets', 'lit')
MAX_VIEWS = 8
MAX_PAGE_FACES = 400000
WIDEST = 2000              # pixels of the whole picture
FINER = 2                  # a pixel is the mean of so many squared
CLAY = (214, 208, 200)
KEY_LIGHT = (-.45, .6, .66)       # to the right, upward, towards the viewer; the page uses the same numbers
BACK = (255, 255, 255)


# ---- request --------------------------------------------------------------------------------------------------------

def validate(args):
    if not isinstance(args, dict) or set(args) - KEYS or 'model' not in args:
        raise CompareRefused('', 'model_look takes model; optional ' + ', '.join(sorted(KEYS - {'model'})))
    out = {'model': pv.model_request(args['model']), 'close_up': None}
    views = args.get('views', ['front', 'turn45', 'left', 'back'])
    if not isinstance(views, list) or not 1 <= len(views) <= MAX_VIEWS or len(set(map(str, views))) != len(views) \
            or not all(isinstance(v, str) and pv.VIEWS.match(v) and '_' not in v and v != 'side' for v in views):
        raise CompareRefused('views', 'needs 1 to %d different views: front, left, back, right, top, bottom or turn<degrees> such as turn30 or turn30up20' % MAX_VIEWS)
    looks = args.get('looks', ['colour', 'clay'])
    if not isinstance(looks, list) or not looks or len(set(map(str, looks))) != len(looks) or not all(k in LOOKS for k in looks):
        raise CompareRefused('looks', 'needs different names of ' + ', '.join(LOOKS))
    if 'close_up' in args:
        close = args['close_up']
        if not isinstance(close, dict) or set(close) != {'center', 'size'}:
            raise CompareRefused('close_up', 'needs {"center": [x, y, z], "size"} in metres')
        size = pv.number(close['size'], 1e-4, 1e4, None, 'close_up.size')
        if size is None:
            raise CompareRefused('close_up.size', 'needs the side of the square to show, in metres')
        out['close_up'] = {'center': pv.vector(close['center'], 3, -1e6, 1e6, 'close_up.center'), 'size': size}
    for key, default in (('page', False), ('open', True)):
        out[key] = args.get(key, default)
        if type(out[key]) is not bool:
            raise CompareRefused(key, 'needs true or false')
    return dict(out, views=views, looks=looks, height=int(pv.number(args.get('height'), 120, 1000, 420, 'height')))


def tool_schema():
    return {'type': 'object', 'required': ['model'], 'additionalProperties': False, 'properties': {
        'model': dict(pv.request_schema()['model']),
        'views': {'type': 'array', 'items': {'type': 'string', 'maxLength': 16}, 'minItems': 1, 'maxItems': MAX_VIEWS, 'default': ['front', 'turn45', 'left', 'back'],
                  'description': 'the columns. Named by where the viewer stands: front, left, back, right (own sides of the character), top, bottom, turn<degrees> '
                                 'from the front towards its left hand, also with up or down: turn30, turn330up20'},
        'looks': {'type': 'array', 'items': {'type': 'string', 'enum': list(LOOKS)}, 'minItems': 1, 'maxItems': len(LOOKS), 'default': ['colour', 'clay'],
                  'description': 'the rows. colour: textures and colours without any light; clay: one grey, light from the upper left, smooth as the normals of the file; '
                                 'facets: clay with every face flat; lit: the colours in the light of clay'},
        'close_up': {'type': 'object', 'required': ['center', 'size'], 'additionalProperties': False, 'description': 'only a square around a place, in every view',
                     'properties': {'center': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}, 'size': {'type': 'number', 'description': 'metres'}}},
        'height': {'type': 'number', 'minimum': 120, 'maximum': 1000, 'default': 420, 'description': 'pixels of one row; less where the picture would get too wide'},
        'page': {'type': 'boolean', 'default': False, 'description': 'also make a page for the user: colour and clay side by side, turning together'},
        'open': {'type': 'boolean', 'default': True, 'description': "show that page in the user's default browser"}}}


# ---- pictures -------------------------------------------------------------------------------------------------------

def shades(drawing, flat=False):
    """How bright the clay is at each pixel, or None beside the model."""
    model, view, width = drawing.model, drawing.view, drawing.width
    size = math.sqrt(sum(c * c for c in KEY_LIGHT))
    light = [sum(k / size * axis[n] for k, axis in zip(KEY_LIGHT, (view.right, view.up, view.towards))) for n in range(3)]
    normals, known, out = None if flat else model.normals, {}, [None] * len(drawing.face)
    for i, t in enumerate(drawing.face):
        if t < 0:
            continue
        n = None
        if normals:
            corners = [normals[v] for v in model.triangles[t]]
            u, v, w = drawing.weights(t, *drawing.metres(i % width + .5, i // width + .5))
            n = [u * a + v * b + w * c for a, b, c in zip(*corners)]
            long = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
            n = [c / long for c in n] if long > 1e-6 else None
        if n is None:
            if t in known:
                out[i] = known[t]
                continue
            n = model.normal(t)
        if n[0] * view.towards[0] + n[1] * view.towards[1] + n[2] * view.towards[2] < 0:
            n = [-c for c in n]
        out[i] = .34 + .1 * (n[0] * view.up[0] + n[1] * view.up[1] + n[2] * view.up[2]) + .62 * max(0., n[0] * light[0] + n[1] * light[1] + n[2] * light[2])
        if not normals:
            known[t] = out[i]
    return out


def painted(drawing, look, plain=None):
    """[(r, g, b) or None] of each pixel; plain: the colours without light, when known."""
    if look == 'colour':
        return plain or look_mesh.colours(drawing)
    light = shades(drawing, look == 'facets')
    base = (plain or look_mesh.colours(drawing)) if look == 'lit' else None
    return [None if s is None else tuple(min(255, int(s * c + .5)) for c in (base[i] if base else CLAY)) for i, s in enumerate(light)]


def _smaller(pixels, width, height):
    """Rows of RGB bytes, each pixel the mean of FINER x FINER."""
    rows, n, many = [], FINER, FINER * FINER
    for y in range(0, height * n, n):
        row = bytearray()
        for x in range(0, width * n, n):
            found = [pixels[(y + j) * width * n + x + i] or BACK for j in range(n) for i in range(n)]
            row.extend([(sum(c) + many // 2) // many for c in zip(*found)])
        rows.append(bytes(row))
    return rows


def frames(model, spec):
    """[(View, left, top, width, height)] in pixels of one size, and metres per pixel."""
    views = [look_mesh.View(*pv.direction(name)) for name in spec['views']]
    if spec['close_up']:
        size, centre = spec['close_up']['size'], [view.flat(spec['close_up']['center']) for view in views]
        boxes = [(x - size / 2., y - size / 2., x + size / 2., y + size / 2.) for x, y, _ in centre]
        edge = 0
    else:
        boxes, edge = [look_mesh.bounds(model, view) for view in views], 4
    high, wide = max(b[3] - b[1] for b in boxes), sum(b[2] - b[0] for b in boxes)
    step = max(high / (spec['height'] - 2. * edge), wide / (WIDEST - 24. * len(boxes)), 1e-9)
    height = max(1, int(round(high / step)) + 2 * edge)
    out = []
    for view, (left, bottom, right, top) in zip(views, boxes):
        width = max(1, int(round((right - left) / step)) + 2 * edge)
        out.append((view, (left + right) / 2. - width * step / 2., (bottom + top) / 2. + height * step / 2., width, height))
    return out, step


def pictures(model, spec):
    """(PNG: a column per view, a row per look; the frames; metres per pixel)"""
    columns, (placed, step) = [], frames(model, spec)
    for view, left, top, width, height in placed:
        drawing = look_mesh.Drawing(model, view, left, top, step / FINER, width * FINER, height * FINER)
        plain = look_mesh.colours(drawing) if {'colour', 'lit'} & set(spec['looks']) else None
        rows = []
        for look in spec['looks']:
            rows += ([b'\xff' * (3 * width)] * 10 if rows else []) + _smaller(painted(drawing, look, plain), width, height)
        columns.append(rows)
    rows = _beside(columns, 12)
    return encode(len(rows[0]) // 3, rows), placed, step


# ---- page -----------------------------------------------------------------------------------------------------------

def _kind(blob):
    return 'image/jpeg' if blob[:2] == b'\xff\xd8' else 'image/png' if blob[:4] == b'\x89PNG' else None


def page_data(title, model, source):
    """The model as the page reads it: one block of points, triangles sorted by mesh and material."""
    order = sorted(range(len(model.triangles)), key=lambda t: (model.mesh_of[t], model.material_of[t]))
    used = model.used
    new = dict((v, n) for n, v in enumerate(used))
    groups, images, materials = [], [], {}
    for n, t in enumerate(order):
        key = model.mesh_of[t], model.material_of[t]
        if not groups or groups[-1]['key'] != key:
            groups.append({'key': key, 'mesh': key[0], 'start': n, 'count': 0})
        groups[-1]['count'] += 1
    for group in groups:
        index = group.pop('key')[1]
        if index not in materials:
            material = model.materials[index]
            stored = material.get('stored') if material and model.uv else None
            kind, found = _kind(stored) if stored else None, None
            if kind:
                url = 'data:%s;base64,%s' % (kind, base64.b64encode(stored).decode('ascii'))
                if url not in images:
                    images.append(url)
                found = images.index(url)
            grey = [c / 255. for c in look_mesh.GREY] if not model.coloured and found is None else [1., 1., 1.]
            materials[index] = {'image': found, 'colour': [round(c, 4) for c in material['colour']] if material and model.coloured else grey,
                                'cut': (material.get('cut') or 0) / 255. if material and found is not None else 0}
        group.update(materials[index])
    colours = [int(round(255 * c)) for v in used for c in model.vertex_colours.get(v, (1., 1., 1.))] if model.vertex_colours else None
    low, high = model.limits()
    return {'title': title, 'about': review_store.ABOUT, 'source': source, 'names': model.names, 'groups': groups, 'images': images, 'low': low, 'high': high,
            'points': packed('f', [c for v in used for c in model.points[v]]),
            'normals': packed('f', [c for v in used for c in model.normals[v]]) if model.normals else None,
            'uv': packed('f', [c for v in used for c in model.uv[v]]) if images else None,
            'colours': packed('B', colours) if colours else None,
            'triangles': packed('I', [new[v] for t in order for v in model.triangles[t]]), 'clay': CLAY, 'light': KEY_LIGHT}


def build_page(data):
    return page(data['title'], read_asset('model_look.html'), [read_asset('view3d.js'), read_asset('model_look.js')],
                read_asset('uv_view.css') + read_asset('model_look.css'), {'look': data})


def write_page(model, label, source, runs, asked):
    if len(model.triangles) > MAX_PAGE_FACES:
        raise CompareRefused('page', 'the page takes at most %d triangles and these are %d: choose model.meshes or model.box' % (MAX_PAGE_FACES, len(model.triangles)))
    text = build_page(page_data(label, model, source)).encode('utf-8')
    folder = os.path.join(runs, PAGES)
    os.makedirs(folder, exist_ok=True)
    name = 'look_%s.html' % hashlib.sha256(json.dumps(asked, sort_keys=True).encode('utf-8')).hexdigest()[:32]
    path = os.path.join(folder, name)
    with open(path, 'wb') as stream:
        stream.write(text)
    return path, 'runs/%s/%s' % (PAGES, name), len(text)


# ---- tool -----------------------------------------------------------------------------------------------------------

def load(spec, runs, folder=None):
    """picture_views.load_model with the normals of the file."""
    from measurement_report import _file_bytes
    data, label = _file_bytes(spec['source'], 'model', runs, folder)
    try:
        model = look_mesh.load(data, label, normals=True)
        unknown = sorted((spec['meshes'] or set()) - set(model.names))
        if unknown:
            raise CompareRefused('model.meshes', 'the model has no mesh %s; it has %s' % (', '.join(unknown), ', '.join(model.names[:40])))
        if spec['meshes']:
            model = model.only(names=spec['meshes'])
        if spec['box']:
            model = model.only(low=spec['box'][0], high=spec['box'][1])
    except look_mesh.LookError as refused:
        raise CompareRefused('model', str(refused))
    return model, label


def run(args, runs, import_folder=None):
    """The model_look reply; the PNG is under _picture.  CompareRefused for a request or file refusal."""
    spec = validate(args)
    model, label = load(spec['model'], runs, import_folder)
    made = write_page(model, label, dict(spec['model']['source']), runs, args['model']) if spec['page'] else None
    blob, placed, step = pictures(model, spec)
    warnings = list(model.warnings)
    if not model.coloured and {'colour', 'lit'} & set(spec['looks']):
        warnings.append('the model has no colours or textures that can be shown, so colour is one grey')
    if spec['close_up'] and all(f < 0 for view, left, top, width, height in placed[:1] for f in look_mesh.Drawing(model, view, left, top, step * 8, width // 8 + 1, height // 8 + 1).face):
        warnings.append('close_up shows nothing of the model in the first view: check center and size')
    low, high = model.limits()
    seen = sorted(set(model.mesh_of))
    reply = {'model': label, 'image': save(blob, runs, 'look'), 'columns': spec['views'], 'rows': spec['looks'], 'low': [round(c, 4) for c in low], 'high': [round(c, 4) for c in high],
             'meshes': [model.names[k] for k in seen], 'triangles': len(model.triangles), 'warnings': warnings, 'started_houdini': False, '_picture': blob,
             'note': 'The rows of a column show the same places at the same pixels, in the rest pose, all columns at one size. Wrong in clay: the form (or the normals: compare facets). '
                     'Right in clay, wrong in colour: texture, uv or material. low, high: corners of what is shown, metres; close_up takes a center between them.'}
    if made:
        reply.update(page=made[1], page_bytes=made[2], opened=show(made[0], spec['open']))
        if spec['open'] and not reply['opened']:
            warnings.append('no browser took the page: tell the user the file, below the production folder of this server')
    return reply


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('columns', 'rows', 'page_bytes'))
