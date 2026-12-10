"""Bounded Mantra render request for sop_graph_job: literal camera, one light, optional ambient light.

Python 2.7 and 3 compatible, no Houdini imports.  The worker builds the nodes from render_controls()
and checks the reopened HIP against the same list.
"""
import copy
import math

NUMBER = (int, float)
SPEC = {
    'camera': {'position': ('v3', -200, 200, [0., 2., 6.]), 'look_at': ('v3', -200, 200, [0., 0., 0.]),
               'focal': ('float', 10, 200, 50.)},
    'light': {'type': ('enum', ('point', 'distant', 'area'), None, 'distant'),
              'position': ('v3', -200, 200, [4., 6., 4.]), 'look_at': ('v3', -200, 200, [0., 0., 0.]),
              'intensity': ('float', 0, 200, 1.), 'color': ('v3', 0, 1, [1., 1., 1.])},
    'environment': ('float', 0, 2, .3),
    'resolution': ('v2i', 16, 640, [320, 240]),
    'samples': ('int', 1, 4, 3),
    'engine': ('enum', ('raytrace', 'pbrraytrace'), None, 'raytrace'),
}
MAX_HEIGHT = 480
LIGHT_TYPES = {'point': 'point', 'distant': 'distant', 'area': 'grid'}
NODES = {'camera': ('Object', 'cam', 'job_camera'), 'light': ('Object', 'hlight::2.0', 'job_light'),
         'environment': ('Object', 'envlight', 'job_environment'), 'render': ('Driver', 'ifd', 'job_render')}
PICTURE = '$HIP/render.png'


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
    if typ in ('v2i', 'v3'):
        size = 2 if typ == 'v2i' else 3
        if type(value) is not list or len(value) != size:
            raise ValueError('Fixed render vector required')
        return [_number(v, 'int' if typ == 'v2i' else 'float', lo, hi) for v in value]
    return _number(value, typ, lo, hi)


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


def validate_render(value):
    if not isinstance(value, dict) or set(value) - set(SPEC):
        raise ValueError('Unknown render setting')
    result = {}
    for key, spec in SPEC.items():
        result[key] = _section(spec, value.get(key)) if isinstance(spec, dict) else _value(spec, value.get(key))
    if result['resolution'][1] > MAX_HEIGHT:
        raise ValueError('Render height is limited to %d pixels' % MAX_HEIGHT)
    for part in ('camera', 'light'):
        result[part]['rotate'] = aim(result[part]['position'], result[part]['look_at'])
    return result


def render_controls(render):
    """(node key, parm, mode, value) in the order the worker sets them."""
    camera, light = render['camera'], render['light']
    controls = [('camera', 'projection', 'menu', 'perspective'), ('camera', 't', 'tuple', camera['position']),
                ('camera', 'r', 'tuple', camera['rotate']), ('camera', 'res', 'tuple', render['resolution']),
                ('camera', 'focal', 'scalar', camera['focal']), ('camera', 'aspect', 'scalar', 1.),
                ('light', 'light_enable', 'scalar', 1), ('light', 'light_type', 'menu', LIGHT_TYPES[light['type']]),
                ('light', 't', 'tuple', light['position']), ('light', 'r', 'tuple', light['rotate']),
                ('light', 'light_color', 'tuple', light['color']),
                ('light', 'light_intensity', 'scalar', light['intensity']), ('light', 'light_exposure', 'scalar', 0.),
                ('light', 'shadow_type', 'menu', 'raytrace')]
    if render['environment'] > 0:
        controls += [('environment', 'light_enable', 'scalar', 1), ('environment', 'env_map', 'text', ''),
                     ('environment', 'light_color', 'tuple', [1., 1., 1.]),
                     ('environment', 'light_intensity', 'scalar', render['environment']),
                     ('environment', 'shadow_type', 'menu', 'raytrace')]
    controls += [('render', 'trange', 'menu', 'off'), ('render', 'camera', 'text', '/obj/job_camera'),
                 ('render', 'override_camerares', 'scalar', 0), ('render', 'vm_picture', 'text', PICTURE),
                 ('render', 'vm_renderengine', 'text', render['engine']),
                 ('render', 'vm_samples', 'tuple', [render['samples'], render['samples']]),
                 ('render', 'vm_verbose', 'scalar', 0), ('render', 'vm_alfprogress', 'scalar', 0),
                 ('render', 'soho_outputmode', 'scalar', 0)]
    return controls


def render_nodes(render):
    keys = ['camera', 'light'] + (['environment'] if render['environment'] > 0 else []) + ['render']
    return [(key,) + NODES[key] for key in keys]


def render_schema():
    def prop(spec):
        typ, lo, hi, default = spec
        if typ == 'enum':
            return {'type': 'string', 'enum': list(lo), 'default': default}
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
    return {'type': 'object', 'additionalProperties': False, 'properties': properties,
            'description': 'Optional Mantra render of the job output to render.png (<=640x480, <=4x4 pixel samples). Camera and light aim at look_at. distant light has no falloff; point and area lights fade with distance squared, so raise intensity with distance. Result render.coverage is the share of pixels the geometry covers.'}
