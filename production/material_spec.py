"""Bounded Principled Shader 2.0 materials for sop_graph_job (Python 2.7 and 3, no Houdini imports).

Up to 8 materials, each a new /mat/job_mat_<id> node set only from the literal values below, assigned
to scene objects (scene object `material`) or to the job_geometry object (`output_material`).
"""
import math
import re

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

MAX_MATERIALS = 8
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
# request key: (houdini parm, kind, lo, hi, default)
FIELDS = (
    ('base_color', 'basecolor', 'color', 0, 1, [.2, .2, .2]),
    ('use_point_color', 'basecolor_usePointColor', 'toggle', 0, 1, 1),
    ('roughness', 'rough', 'float', 0, 1, .3),
    ('metallic', 'metallic', 'float', 0, 1, 0.),
    ('reflectivity', 'reflect', 'float', 0, 1, 1.),
    ('ior', 'ior', 'float', 1, 3, 1.5),
    ('coat', 'coat', 'float', 0, 1, 0.),
    ('coat_roughness', 'coatrough', 'float', 0, 1, 0.),
    ('sheen', 'sheen', 'float', 0, 1, 0.),
    ('transparency', 'transparency', 'float', 0, 1, 0.),
    ('opacity', 'opac', 'float', 0, 1, 1.),
    ('emission_color', 'emitcolor', 'color', 0, 1, [0., 0., 0.]),
    ('emission_intensity', 'emitint', 'float', 0, 10, 1.),
)


def _number(value, lo, hi):
    if type(value) is bool or not isinstance(value, (int, float)) or not lo <= value <= hi \
            or (isinstance(value, float) and (math.isnan(value) or math.isinf(value))):
        raise ValueError('Material value out of range')
    return float(value)


def _value(kind, value, lo, hi):
    if kind == 'color':
        if type(value) is not list or len(value) != 3:
            raise ValueError('Material colors are 3-number lists')
        return [_number(v, lo, hi) for v in value]
    if kind == 'toggle':
        if value not in (0, 1) or type(value) is bool:
            raise ValueError('Material toggles are 0 or 1')
        return value
    return _number(value, lo, hi)


def validate_materials(materials):
    if type(materials) is not list or not 1 <= len(materials) <= MAX_MATERIALS:
        raise ValueError('materials needs 1-%d entries' % MAX_MATERIALS)
    keys = set(f[0] for f in FIELDS) | {'id'}
    seen, result = set(), []
    for item in materials:
        if not isinstance(item, dict) or set(item) - keys or 'id' not in item:
            raise ValueError('Materials need an id and take only known fields')
        if not isinstance(item['id'], STRING) or not IDENT.match(item['id']) or item['id'] in seen:
            raise ValueError('Material ids must be unique lowercase names')
        seen.add(item['id'])
        entry = {'id': str(item['id'])}
        for key, _, kind, lo, hi, default in FIELDS:
            entry[key] = _value(kind, item[key], lo, hi) if key in item else (list(default) if kind == 'color' else default)
        result.append(entry)
    return result


def material_ref(value, ids):
    if value == '' :
        return ''
    if not isinstance(value, STRING) or value not in ids:
        raise ValueError('Material references must name a material of this job')
    return str(value)


def material_node_name(material_id):
    return 'job_mat_' + material_id


def material_controls(material):
    return [(parm, 'tuple' if kind == 'color' else 'scalar', material[key]) for key, parm, kind, _, _, _ in FIELDS]


def material_schema():
    props = {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}}
    for key, _, kind, lo, hi, default in FIELDS:
        if kind == 'color':
            props[key] = {'type': 'array', 'items': {'type': 'number', 'minimum': lo, 'maximum': hi},
                          'minItems': 3, 'maxItems': 3, 'default': default}
        elif kind == 'toggle':
            props[key] = {'type': 'integer', 'enum': [0, 1], 'default': default}
        else:
            props[key] = {'type': 'number', 'minimum': lo, 'maximum': hi, 'default': default}
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_MATERIALS,
            'items': {'type': 'object', 'additionalProperties': False, 'required': ['id'], 'properties': props},
            'description': 'Optional Principled Shader 2.0 materials (linear colors). Assign with output_material '
                           '(the job_geometry object) or a scene object\'s material. use_point_color multiplies '
                           'base_color by the geometry Cd attribute (Houdini default 1).'}
