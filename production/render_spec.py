"""Bounded Mantra render request for sop_graph_job: literal camera, up to 4 lights, optional ambient light.

Python 2.7 and 3 compatible, no Houdini imports.  The worker builds the nodes from render_controls()
and checks the reopened HIP against the same list.
"""
import copy
import math

NUMBER = (int, float)
SPEC = {
    'camera': {'position': ('v3', -200, 200, [0., 2., 6.]), 'look_at': ('v3', -200, 200, [0., 0., 0.]),
               'focal': ('float', 10, 200, 50.), 'projection': ('enum', ('perspective', 'ortho'), None, 'perspective'),
               'ortho_width': ('float', .1, 400, 10.)},
    'light': {'type': ('enum', ('point', 'distant', 'area', 'spot'), None, 'distant'), 'cone_angle': ('float', 1, 170, 45.),
              'position': ('v3', -200, 200, [4., 6., 4.]), 'look_at': ('v3', -200, 200, [0., 0., 0.]),
              'intensity': ('float', 0, 200, 1.), 'color': ('v3', 0, 1, [1., 1., 1.])},
    'environment': ('float', 0, 2, .3),
    'resolution': ('v2i', 16, 640, [320, 240]),
    'samples': ('int', 1, 4, 3),
    'engine': ('enum', ('raytrace', 'pbrraytrace', 'opengl'), None, 'raytrace'),
    # 0 = off; 2-12 extra views orbiting look_at, tiled into contact_sheet.png.
    'turntable': ('int', 0, 12, 0),
    # Image on the environment light: a stock HDRI name below, or an image file name in the import folder.
    'environment_map': ('map', None, None, ''),
    'environment_rotate': ('float', -360, 360, 0.),
    # 1 = the camera also sees the map as the background (Render Light Geometry); coverage then counts every pixel.
    'environment_background': ('int', 0, 1, 0),
}
# The 2k HDRIs that ship with Houdini 17.5 in $HFS/houdini/pic/hdri.
STOCK_HDRI = {'kiara_noon': 'HDRIHaven_kiara_5_noon_2k.rat', 'lenong': 'HDRIHaven_lenong_1_2k.rat',
              'skylit_garage': 'HDRIHaven_skylit_garage_2k.rat'}
MAP_EXTENSIONS = ('.hdr', '.exr', '.rat', '.pic', '.tif', '.tiff', '.png', '.jpg', '.jpeg')
# Extra image planes, each written by Mantra to $HIP/aov/<name>.exr (float, uncompressed): (VEX variable, type, pixel filter).
# depth, normal and position are in camera space, as Mantra exports them.
AOVS = {'depth': ('Pz', 'float', 'minmax min'), 'normal': ('N', 'vector', ''), 'position': ('P', 'vector', ''),
        'diffuse': ('direct_diffuse', 'vector', ''), 'specular': ('direct_reflect', 'vector', ''),
        'object_id': ('Op_Id', 'float', 'minmax idcover')}
AOV_FOLDER = 'aov'
MAX_HEIGHT = 480
MAX_EXTRA_LIGHTS = 3
LIGHT_TYPES = {'point': 'point', 'distant': 'distant', 'area': 'grid', 'spot': 'point'}
NODES = {'camera': ('Object', 'cam', 'job_camera'), 'light': ('Object', 'hlight::2.0', 'job_light'),
         'environment': ('Object', 'envlight', 'job_environment'), 'render': ('Driver', 'ifd', 'job_render')}
PICTURE = '$HIP/render.png'
# engine 'opengl' swaps the Mantra driver for an OpenGL ROP (viewport-quality image, fast); samples are unused.
OPENGL = ('Driver', 'opengl', 'job_render')
SCRIPTS = ('prerender', 'preframe', 'postframe', 'postrender')


def _number(value, typ, lo, hi):
    if type(value) is bool or not isinstance(value, NUMBER) or (typ == 'int' and not isinstance(value, int)):
        raise ValueError('Render values must be literal numbers')
    if not (lo <= value <= hi) or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        raise ValueError('Render value out of range')
    return int(value) if typ == 'int' else float(value)


def _value(spec, value):
    typ, lo, hi, default = spec
    if value is None:
        value = copy.deepcopy(default)
    if typ == 'enum':
        if value not in lo:
            raise ValueError('Approved render token required')
        return str(value)
    if typ == 'map':
        return _map(value)
    if typ in ('v2i', 'v3'):
        size = 2 if typ == 'v2i' else 3
        if type(value) is not list or len(value) != size:
            raise ValueError('Fixed render vector required')
        return [_number(v, 'int' if typ == 'v2i' else 'float', lo, hi) for v in value]
    return _number(value, typ, lo, hi)


def _map(value):
    from file_io import FILE_RE
    if not isinstance(value, str if str is not bytes else basestring):  # noqa: F821 (Python 2 worker)
        raise ValueError('environment_map is a stock HDRI name or an image file name')
    value = str(value)
    if value == '' or value in STOCK_HDRI:
        return value
    if '..' in value or not FILE_RE.match(value) or not value.lower().endswith(MAP_EXTENSIONS) or value.lower().startswith('job_'):
        raise ValueError('environment_map is one of %s or an image (%s) in the import folder'
                         % (', '.join(sorted(STOCK_HDRI)), ', '.join(MAP_EXTENSIONS)))
    return value


def map_import(render):
    """The import-folder file the environment light reads, or None."""
    name = (render or {}).get('environment_map') or ''
    return name if name and name not in STOCK_HDRI else None


def map_path(name):
    if name in STOCK_HDRI:
        return '$HFS/houdini/pic/hdri/' + STOCK_HDRI[name]
    from file_io import import_path
    return import_path(name)


def _section(spec, value):
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - set(spec):
        raise ValueError('Unknown render setting')
    return dict((key, _value(spec[key], value.get(key))) for key in spec)


def aim(position, target):
    """Houdini rotation (xyz order) that points an object's -Z axis from position to target."""
    dx, dy, dz = [t - p for p, t in zip(position, target)]
    flat = math.sqrt(dx * dx + dz * dz)
    if flat + abs(dy) < 1e-6:
        raise ValueError('Camera and light must look at a different point')
    return [math.degrees(math.atan2(dy, flat)), math.degrees(math.atan2(-dx, -dz)), 0.]


def light_keys(render):
    return ['light'] + ['light%d' % (i + 2) for i in range(len(render['extra_lights']))]


def _light(render, key):
    return render['light'] if key == 'light' else render['extra_lights'][int(key[5:]) - 2]


def _aovs(value, engine):
    if type(value) is not list or len(value) > len(AOVS) \
            or any(not isinstance(name, (str, type(u''))) or name not in AOVS for name in value) \
            or len(set(value)) != len(value):
        raise ValueError('aovs lists distinct names from: ' + ', '.join(sorted(AOVS)))
    if value and engine == 'opengl':
        raise ValueError('aovs need a Mantra engine (raytrace or pbrraytrace)')
    return [str(name) for name in value]


def aov_file(name):
    return name + '.exr'


def validate_render(value):
    if not isinstance(value, dict) or set(value) - set(SPEC) - {'extra_lights', 'aovs'}:
        raise ValueError('Unknown render setting')
    extra = value.get('extra_lights', [])
    if type(extra) is not list or len(extra) > MAX_EXTRA_LIGHTS:
        raise ValueError('extra_lights takes up to %d lights' % MAX_EXTRA_LIGHTS)
    result = {'extra_lights': [_section(SPEC['light'], item if isinstance(item, dict) else 0) for item in extra]}
    for key, spec in SPEC.items():
        result[key] = _section(spec, value.get(key)) if isinstance(spec, dict) else _value(spec, value.get(key))
    result['aovs'] = _aovs(value.get('aovs', []), result['engine'])
    if (result['environment_map'] or result['environment_background']) and result['environment'] <= 0:
        raise ValueError('environment_map and environment_background need environment above 0 (its intensity)')
    if result['resolution'][1] > MAX_HEIGHT:
        raise ValueError('Render height is limited to %d pixels' % MAX_HEIGHT)
    for part in [result['camera'], result['light']] + result['extra_lights']:
        part['rotate'] = aim(part['position'], part['look_at'])
    if result['turntable']:
        from contact_sheet import MAX_PIXELS, orbit
        width, height = result['resolution']
        if result['turntable'] < 2 or result['turntable'] * width * height > MAX_PIXELS:
            raise ValueError('turntable takes 2-12 views and at most %d pixels in all' % MAX_PIXELS)
        result['turntable_views'] = [{'position': p, 'rotate': aim(p, look)}
                                     for p, look in orbit(result['camera'], result['turntable'])]
    return result


def render_controls(render):
    """(node key, parm, mode, value) in the order the worker sets them."""
    camera = render['camera']
    controls = [('camera', 'projection', 'menu', camera['projection']), ('camera', 't', 'tuple', camera['position']),
                ('camera', 'r', 'tuple', camera['rotate']), ('camera', 'res', 'tuple', render['resolution']),
                ('camera', 'focal', 'scalar', camera['focal']), ('camera', 'orthowidth', 'scalar', camera['ortho_width']),
                ('camera', 'aspect', 'scalar', 1.)]
    for key in light_keys(render):
        light = _light(render, key)
        controls += [(key, 'light_enable', 'scalar', 1), (key, 'light_type', 'menu', LIGHT_TYPES[light['type']]),
                     (key, 't', 'tuple', light['position']), (key, 'r', 'tuple', light['rotate']),
                     (key, 'light_color', 'tuple', light['color']),
                     (key, 'light_intensity', 'scalar', light['intensity']), (key, 'light_exposure', 'scalar', 0.),
                     (key, 'shadow_type', 'menu', 'raytrace'), (key, 'coneenable', 'scalar', int(light['type'] == 'spot'))]
        if light['type'] == 'spot':
            controls += [(key, 'coneangle', 'scalar', light['cone_angle'])]
    if render['environment'] > 0:
        env_map = map_path(render['environment_map']) if render.get('environment_map') else ''
        controls += [('environment', 'light_enable', 'scalar', 1), ('environment', 'env_map', 'text', env_map),
                     ('environment', 'r', 'tuple', [0., render.get('environment_rotate', 0.), 0.]),
                     ('environment', 'light_contribprimary', 'scalar', render.get('environment_background', 0)),
                     ('environment', 'light_color', 'tuple', [1., 1., 1.]),
                     ('environment', 'light_intensity', 'scalar', render['environment']),
                     ('environment', 'shadow_type', 'menu', 'raytrace')]
    if render['engine'] == 'opengl':
        return controls + [('render', 'trange', 'menu', 'off'), ('render', 'camera', 'text', '/obj/job_camera'),
                           ('render', 'tres', 'scalar', 0), ('render', 'picture', 'text', PICTURE),
                           ('render', 'mkpath', 'scalar', 1), ('render', 'aamode', 'menu', 'aa4'),
                           ('render', 'vobjects', 'text', '*'), ('render', 'alights', 'text', '*'),
                           ('render', 'bgimage', 'text', '')] + [('render', name, 'text', '') for name in SCRIPTS]
    controls += [('render', 'trange', 'menu', 'off'), ('render', 'camera', 'text', '/obj/job_camera'),
                 ('render', 'override_camerares', 'scalar', 0), ('render', 'vm_picture', 'text', PICTURE),
                 ('render', 'vm_renderengine', 'text', render['engine']),
                 ('render', 'vm_samples', 'tuple', [render['samples'], render['samples']]),
                 ('render', 'vm_verbose', 'scalar', 0), ('render', 'vm_alfprogress', 'scalar', 0),
                 ('render', 'soho_outputmode', 'scalar', 0)]
    if render.get('aovs'):
        controls += [('render', 'vm_image_exr_compression', 'menu', 'none'),
                     ('render', 'vm_numaux', 'scalar', len(render['aovs']))]
        for index, name in enumerate(render['aovs']):
            variable, kind, pixel_filter = AOVS[name]
            plane = 'plane%d' % (index + 1)
            controls += [('render', 'vm_disable_' + plane, 'scalar', 0),
                         ('render', 'vm_variable_' + plane, 'text', variable),
                         ('render', 'vm_vextype_' + plane, 'menu', kind),
                         ('render', 'vm_channel_' + plane, 'text', ''),
                         ('render', 'vm_usefile_' + plane, 'scalar', 1),
                         ('render', 'vm_filename_' + plane, 'text', '$HIP/%s/%s' % (AOV_FOLDER, aov_file(name))),
                         ('render', 'vm_quantize_' + plane, 'menu', 'float'),
                         ('render', 'vm_pfilter_' + plane, 'text', pixel_filter)]
    return controls


def render_nodes(render):
    nodes = [('camera',) + NODES['camera']]
    nodes += [(key, 'Object', 'hlight::2.0', 'job_' + key) for key in light_keys(render)]
    nodes += [('environment',) + NODES['environment']] if render['environment'] > 0 else []
    return nodes + [('render',) + (OPENGL if render['engine'] == 'opengl' else NODES['render'])]


def render_schema():
    def prop(spec):
        typ, lo, hi, default = spec
        if typ == 'enum':
            return {'type': 'string', 'enum': list(lo), 'default': default}
        if typ == 'map':
            return {'type': 'string', 'default': default, 'maxLength': 96,
                    'description': 'Image on the environment light (needs environment > 0): a stock HDRI that ships with '
                                   'Houdini (%s) or an image file name in the import folder (%s)'
                                   % (', '.join(sorted(STOCK_HDRI)), ', '.join(MAP_EXTENSIONS))}
        if typ in ('v2i', 'v3'):
            item = {'type': 'integer' if typ == 'v2i' else 'number', 'minimum': lo, 'maximum': hi}
            size = 2 if typ == 'v2i' else 3
            return {'type': 'array', 'items': item, 'minItems': size, 'maxItems': size, 'default': default}
        return {'type': 'integer' if typ == 'int' else 'number', 'minimum': lo, 'maximum': hi, 'default': default}
    properties = {}
    for key, spec in SPEC.items():
        if isinstance(spec, dict):
            properties[key] = {'type': 'object', 'additionalProperties': False,
                               'properties': dict((k, prop(s)) for k, s in spec.items())}
        else:
            properties[key] = prop(spec)
    properties['aovs'] = {'type': 'array', 'maxItems': len(AOVS), 'uniqueItems': True,
                          'items': {'type': 'string', 'enum': sorted(AOVS)},
                          'description': 'Extra Mantra image planes, each saved as aov/<name>.exr (32-bit float, '
                                         'uncompressed): depth (camera-space Pz), normal and position (camera space), '
                                         'diffuse and specular (direct lighting), object_id. Not with engine opengl.'}
    properties['extra_lights'] = {'type': 'array', 'maxItems': MAX_EXTRA_LIGHTS, 'items': properties['light'],
                                  'description': 'Up to 3 more lights with the same fields as light'}
    return {'type': 'object', 'additionalProperties': False, 'properties': properties,
            'description': 'Optional Mantra render of the job output to render.png (<=640x480, <=4x4 pixel samples). Camera and lights aim at look_at; camera projection perspective (focal mm) or ortho (ortho_width). distant light has no falloff; point and area lights fade with distance squared, so raise intensity with distance. Result render.coverage is the share of pixels the geometry covers. turntable N (2-12, N x width x height <= 921600) also renders N views orbiting look_at at the camera height and distance to turntable/view_NN.png and tiles them into contact_sheet.png.'}
