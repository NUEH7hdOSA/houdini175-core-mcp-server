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
# Light under the skin: set on the node only when the request names them, so other materials stay as they were.
SUBSURFACE = (
    ('subsurface', 'sss', 'float', 0, 1, 0.),
    ('subsurface_color', 'ssscolor', 'color', 0, 1, [1., 1., 1.]),
    ('subsurface_distance', 'sssdist', 'float', 0, 10, .1),
)
# request key: (texture parm prefix) -- each names a textures output id; the PNG multiplies the value above.
TEXTURES = (('base_color_texture', 'basecolor'), ('roughness_texture', 'rough'), ('metallic_texture', 'metallic'),
            ('emission_texture', 'emitcolor'))
NORMAL = 'normal_texture'   # a tangent-space normal map (bake_normal, or a textures output of cop_height_to_normal)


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


def validate_materials(materials, texture_ids=(), linear_ids=()):
    """linear_ids: the textures whose PNG is stored linear, which the shader must not take for sRGB."""
    if type(materials) is not list or not 1 <= len(materials) <= MAX_MATERIALS:
        raise ValueError('materials needs 1-%d entries' % MAX_MATERIALS)
    keys = set(f[0] for f in FIELDS) | set(t[0] for t in TEXTURES) | set(f[0] for f in SUBSURFACE) | {'id', 'vop', 'kind', 'params', NORMAL}
    seen, result = set(), []
    for item in materials:
        if not isinstance(item, dict) or set(item) - keys or 'id' not in item:
            raise ValueError('Materials need an id and take only known fields')
        if not isinstance(item['id'], STRING) or not IDENT.match(item['id']) or item['id'] in seen:
            raise ValueError('Material ids must be unique lowercase names')
        seen.add(item['id'])
        if item.get('kind', 'principled') != 'principled':
            from mat_standard import check_standard
            result.append(check_standard(item, texture_ids))
            continue
        if 'params' in item:
            raise ValueError('params is for non-principled kinds; principled uses the named fields')
        entry = {'id': str(item['id'])}
        for key, _, kind, lo, hi, default in FIELDS:
            # The shader multiplies the number by the texture.  A baked map holds the finished value, so it counts in full.
            if str(item.get(key + '_texture', '')).startswith(('bake_', 'paint_color')):
                default = [1., 1., 1.] if kind == 'color' else 1.
            entry[key] = _value(kind, item[key], lo, hi) if key in item else (list(default) if kind == 'color' else default)
        given = [key for key, _, _, _, _, _ in SUBSURFACE if key in item]
        if given and 'subsurface' not in item:
            raise ValueError('subsurface_color and subsurface_distance need subsurface')
        for key, _, kind, lo, hi, _ in SUBSURFACE:
            if key in item:
                entry[key] = _value(kind, item[key], lo, hi)
        for key in [t[0] for t in TEXTURES] + [NORMAL]:
            value = item.get(key, '')
            if value != '' and (not isinstance(value, STRING) or value not in texture_ids):
                raise ValueError('Material textures must name an output of the job textures block')
            if key != NORMAL or value:
                entry[key] = str(value)
        linear = [key for key, _ in TEXTURES if entry[key] in linear_ids and entry[key]]
        if linear:
            entry['linear_textures'] = linear
        if 'vop' in item:
            from vop_graph import check_vop
            entry['vop'] = check_vop(item['vop'], 'shader', texture_ids)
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
    from cop_spec import texture_file
    controls = [(parm, 'tuple' if kind == 'color' else 'scalar', material[key]) for key, parm, kind, _, _, _ in FIELDS + SUBSURFACE
                if key in material]
    for key, prefix in TEXTURES:
        used = material[key] != ''
        controls += [(prefix + '_useTexture', 'scalar', int(used)),
                     (prefix + '_texture', 'text', '$HIP/' + texture_file(material[key]) if used else '')]
        if used:
            controls += [(prefix + '_textureColorSpace', 'text', 'linear' if key in material.get('linear_textures', ()) else 'auto'), (prefix + '_textureWrap', 'text', 'repeat')]
    if material.get(NORMAL):
        controls += [('baseBumpAndNormal_enable', 'scalar', 1), ('baseBumpAndNormal_type', 'text', 'normal'),
                     ('baseNormal_useTexture', 'scalar', 1), ('baseNormal_texture', 'text', '$HIP/' + texture_file(material[NORMAL])),
                     ('baseNormal_colorspace', 'text', 'linear'), ('baseNormal_wrap', 'text', 'repeat')]
    return controls


def material_schema():
    props = {'id': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}}
    for key, _, kind, lo, hi, default in FIELDS + SUBSURFACE:
        if kind == 'color':
            props[key] = {'type': 'array', 'items': {'type': 'number', 'minimum': lo, 'maximum': hi},
                          'minItems': 3, 'maxItems': 3, 'default': default}
        elif kind == 'toggle':
            props[key] = {'type': 'integer', 'enum': [0, 1], 'default': default}
        else:
            props[key] = {'type': 'number', 'minimum': lo, 'maximum': hi, 'default': default}
    props['subsurface']['description'] = 'share of light that enters and spreads under the surface (skin, wax, leaves); Mantra only'
    props['subsurface_distance']['description'] = 'how far it spreads, in scene units'
    for key in [t[0] for t in TEXTURES] + [NORMAL]:
        props[key] = {'type': 'string', 'pattern': '^$|^[a-z][a-z0-9_]{0,23}$',
                      'description': 'id of a textures output, bake_<map> of the bake block, or paint_color of the paint block'}
    props[NORMAL]['description'] += ': a tangent-space normal map with green = +V'
    from vop_graph import vop_schema
    from mat_standard import standard_schema_properties
    props['vop'] = vop_schema('shader')
    props.update(standard_schema_properties())
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_MATERIALS,
            'items': {'type': 'object', 'additionalProperties': False, 'required': ['id'], 'properties': props},
            'description': 'Optional Principled Shader 2.0 materials (linear colors). Assign with output_material '
                           '(the job_geometry object) or a scene object\'s material. use_point_color multiplies '
                           'base_color by the geometry Cd attribute (Houdini default 1). With vop the material is a Material Builder '
                           'holding a Principled Shader VOP set from these fields, with listed inputs driven by the VOP network.'}
