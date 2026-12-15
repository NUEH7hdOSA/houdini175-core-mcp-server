"""assembly_job export materials (validation in the parent; Houdini side in the Python 2.7 worker).

export.materials: [{name, base_color [r, g, b], opacity, roughness, metallic, emission [r, g, b], emission_intensity,
double_sided, base_color_texture / emission_texture: {file, sha256}}] become Principled Shader 2.0 nodes in /mat of the
reopened scene; export.material_assign: [{part, names?, material}] puts them on a part (or only the primitives with
those name values) with a Material SOP, later entries winning. PNG textures come from the import folder and are copied
next to the export files, where the FBX and a GLB with textures "file" refer to them; the GLB embeds them by default.

The GLB side (MaterialTable) reads each primitive's shop_materialpath (or material) attribute, whatever set it, and maps
a Principled Shader (or a Material Builder holding one named shader) to pbrMetallicRoughness: base color and opacity
(alpha, BLEND below 1), roughness, metallic, emission color times intensity, base color and emission PNGs. Values glTF
core cannot hold are listed per material (coat, sheen, transparency, roughness or metallic textures, normal maps,
emission above 1, a texture that is not a PNG next to the export). Primitives without a material share one default.
"""
import os
import re

try:
    TEXT = basestring  # Python 2.7 worker: JSON strings are unicode
except NameError:
    TEXT = str

MAX_MATERIALS = 32
MAX_ASSIGN = 64
NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,31}\Z')
PNG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.png\Z')
HEX = re.compile(r'^[0-9a-f]{64}\Z')
DEFAULT = {'name': 'default', 'base_color': [.8, .8, .8], 'opacity': 1., 'roughness': .5, 'metallic': 0.,
           'emission': [0., 0., 0.], 'emission_intensity': 1., 'double_sided': False}
NUMBERS = {'opacity': (0., 1.), 'roughness': (0., 1.), 'metallic': (0., 1.), 'emission_intensity': (0., 100.)}
COLORS = ('base_color', 'emission')
TEXTURES = ('base_color_texture', 'emission_texture')
KEYS = set(DEFAULT) | set(TEXTURES)
TEXTURE_MODES = ('embed', 'file')
PRINCIPLED = 'principledshader::2.0'
# request key -> Principled Shader parm
PARMS = {'base_color': 'basecolor', 'opacity': 'opac', 'roughness': 'rough', 'metallic': 'metallic',
         'emission': 'emitcolor', 'emission_intensity': 'emitint'}
TEXTURE_PARMS = {'base_color_texture': 'basecolor', 'emission_texture': 'emitcolor'}


def _error(where, message):
    from input_errors import InputError
    return InputError(where, message)


def _number(value):
    return type(value) in (int, float) and value == value


def _file(value, where):
    if not isinstance(value, dict) or set(value) != set(('file', 'sha256')) or not isinstance(value['file'], TEXT) \
            or not PNG.match(value['file']) or not isinstance(value['sha256'], TEXT) or not HEX.match(value['sha256']):
        raise _error(where, 'needs {"file": a .png name in the import folder, "sha256": its lowercase hex SHA-256}')
    return {'file': str(value['file']), 'sha256': str(value['sha256'])}


def validate_materials(materials, assign, part_ids):
    """(materials, assignments) checked; InputError says where."""
    if not isinstance(materials, list) or not 1 <= len(materials) <= MAX_MATERIALS:
        raise _error('export.materials', 'needs 1-%d materials' % MAX_MATERIALS)
    result, seen = [], set()
    for index, item in enumerate(materials):
        where = 'export.materials[%d]' % index
        if not isinstance(item, dict) or 'name' not in item or set(item) - KEYS:
            raise _error(where, 'takes name and optional %s' % ', '.join(sorted(KEYS - set(('name',)))))
        if not isinstance(item['name'], TEXT) or not NAME.match(item['name']) or item['name'] in seen \
                or item['name'] == DEFAULT['name']:
            raise _error(where + '.name', 'needs a unique name of 1-32 letters, digits or _ starting with a letter '
                                          '(not "default")')
        seen.add(item['name'])
        entry = dict(DEFAULT, name=str(item['name']))
        for key in COLORS:
            if key in item:
                value = item[key]
                if not isinstance(value, list) or len(value) != 3 or not all(_number(v) and 0 <= v <= 1 for v in value):
                    raise _error('%s.%s' % (where, key), 'needs 3 numbers from 0 to 1 (linear)')
                entry[key] = [float(v) for v in value]
        for key, (lo, hi) in NUMBERS.items():
            if key in item:
                if not _number(item[key]) or not lo <= item[key] <= hi:
                    raise _error('%s.%s' % (where, key), 'needs a number from %g to %g' % (lo, hi))
                entry[key] = float(item[key])
        if 'double_sided' in item:
            if not isinstance(item['double_sided'], bool):
                raise _error(where + '.double_sided', 'needs true or false')
            entry['double_sided'] = item['double_sided']
        for key in TEXTURES:
            if key in item:
                entry[key] = _file(item[key], '%s.%s' % (where, key))
        result.append(entry)
    if not isinstance(assign, list) or not 1 <= len(assign) <= MAX_ASSIGN:
        raise _error('export.material_assign', 'needs 1-%d entries {part, material, optional names}' % MAX_ASSIGN)
    rules = []
    for index, item in enumerate(assign):
        where = 'export.material_assign[%d]' % index
        if not isinstance(item, dict) or set(item) - set(('part', 'names', 'material')) or 'part' not in item or 'material' not in item:
            raise _error(where, 'takes part, material and optional names')
        if item['part'] not in part_ids:
            raise _error(where + '.part', 'no part %s' % item['part'])
        if item['material'] not in seen:
            raise _error(where + '.material', 'no material %s in export.materials' % item['material'])
        names = item.get('names')
        if names is not None and (not isinstance(names, list) or not 1 <= len(names) <= 64 or len(set(names)) != len(names)
                                  or not all(isinstance(n, TEXT) and NAME.match(n) for n in names)):
            raise _error(where + '.names', 'needs 1-64 distinct name values (letters, digits, _)')
        rules.append({'part': str(item['part']), 'material': str(item['material']),
                      'names': None if names is None else [str(n) for n in names]})
    return result, rules


def texture_files(spec):
    """{png name: sha256} the export needs from the import folder; ValueError when one name has two hashes."""
    found = {}
    for material in (spec.get('export') or {}).get('materials') or []:
        for key in TEXTURES:
            if key in material:
                name, digest = material[key]['file'], material[key]['sha256']
                if found.get(name, digest) != digest:
                    raise _error('export.materials', '%s is given with two different SHA-256' % name)
                found[name] = digest
    return found


def build_materials(hou, materials, folder, import_folder):
    """Worker: the requested materials as Principled Shaders in /mat, their PNGs copied into the export folder."""
    import hashlib
    import shutil
    from assembly_fbx import import_input
    made = {}
    for material in materials:
        if hou.node('/mat/' + material['name']) is not None:
            raise ValueError('export.materials: /mat/%s already exists in the scene' % material['name'])
        node = hou.node('/mat').createNode(PRINCIPLED, material['name'], run_init_scripts=False)
        if node.type().name() != PRINCIPLED or node.name() != material['name']:
            raise ValueError('Unexpected material node: ' + node.path())
        for key, parm in PARMS.items():
            value = material[key]
            (node.parmTuple(parm).set(value) if key in COLORS else node.parm(parm).set(value))
        node.parm('basecolor_usePointColor').set(0)
        for key, prefix in TEXTURE_PARMS.items():
            if key not in material:
                continue
            name = material[key]['file']
            source = import_input(import_folder, name)
            if source is None:
                raise ValueError('texture %s is not in the import folder' % name)
            with open(source, 'rb') as handle:
                data = handle.read()
            if hashlib.sha256(data).hexdigest() != material[key]['sha256'] or data[:8] != b'\x89PNG\r\n\x1a\n':
                raise ValueError('texture %s is not the given PNG' % name)
            target = os.path.join(folder, name)
            if not os.path.exists(target):
                shutil.copyfile(source, target)
            node.parm(prefix + '_useTexture').set(1)
            node.parm(prefix + '_texture').set(target.replace('\\', '/'))
        made[material['name']] = node
    return made


def assign_materials(hou, obj, source, part_id, rules, made, piece=False):
    """Worker: a Material SOP after source (its users rewired to it); returns the new source node. piece: a split_names
    piece holding some of the part's names, so rules for its other names are left out."""
    source.cook(force=True)
    present = set(source.geometry().primStringAttribValues('name')) if source.geometry().findPrimAttrib('name') else set()
    mine = [r for r in rules if r['part'] == part_id and (not piece or r['names'] is None or set(r['names']) & present)]
    if not mine:
        return source
    node = obj.createNode('material', 'export_materials')
    users = [(c.outputNode(), c.inputIndex()) for c in source.outputConnections()]
    node.setFirstInput(source)
    for user, index in users:
        user.setInput(index, node)
    node.parm('num_materials').set(len(mine))
    for k, rule in enumerate(mine, 1):
        if rule['names'] is not None and not piece:
            absent = sorted(set(rule['names']) - present)
            if absent:
                raise ValueError('export.material_assign: part %s has no primitives named %s' % (part_id, ', '.join(absent[:8])))
        node.parm('group%d' % k).set('' if rule['names'] is None else ' '.join('@name=' + n for n in rule['names']))
        node.parm('shop_materialpath%d' % k).set(made[rule['material']].path())
    node.cook(force=True)
    if node.errors():
        raise ValueError('materials of part %s could not be assigned: %s' % (part_id, ' '.join(node.errors())[:300]))
    if source.isDisplayFlagSet():
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return node


class MaterialTable(object):
    """Worker: glTF materials and images for the material paths the GLB meshes use."""

    def __init__(self, hou, folder, requested, textures='embed'):
        self.hou, self.folder, self.textures = hou, os.path.realpath(folder), textures
        self.requested = dict((m['name'], m) for m in requested or [])
        self.materials, self.images, self.report, self._index, self._images = [], [], [], {}, {}
        for material in requested or []:
            # the requested materials come first, in the request's order, whether or not a primitive uses them
            self.index('/mat/' + material['name'])

    def index(self, path):
        if path not in self._index:
            self._index[path] = len(self.materials)
            item, report = self._map(path)
            self.materials.append(item)
            self.report.append(report)
        return self._index[path]

    def _image(self, parm, unmapped, label):
        path = os.path.realpath(parm.evalAsString())
        if os.path.dirname(path) != self.folder or not path.lower().endswith('.png') or not os.path.isfile(path):
            unmapped.append('%s texture %s is not a PNG copied next to the export' % (label, os.path.basename(path)))
            return None
        with open(path, 'rb') as handle:
            data = handle.read()
        if data[:8] != b'\x89PNG\r\n\x1a\n':
            unmapped.append('%s texture %s is not a PNG' % (label, os.path.basename(path)))
            return None
        if path not in self._images:
            self._images[path] = len(self.images)
            image = {'name': os.path.splitext(os.path.basename(path))[0], 'file': os.path.basename(path)}
            image['data' if self.textures == 'embed' else 'uri'] = data if self.textures == 'embed' else os.path.basename(path)
            self.images.append(image)
        return self._images[path]

    def _map(self, path):
        hou = self.hou
        node = hou.node(path) if path else None
        name = node.name() if node is not None else (path.rstrip('/').split('/')[-1] if path else 'default')
        report = {'name': name, 'path': path or None, 'unmapped': []}
        if node is not None and node.type().name() != PRINCIPLED and node.node('shader') is not None \
                and node.node('shader').type().name() == PRINCIPLED:
            node = node.node('shader')
        if node is None or node.type().name() != PRINCIPLED:
            report['unmapped'].append('no Principled Shader 2.0 at %s: default values written' % path if path else
                                      'no material assigned: default values written')
            values = DEFAULT
            item = {'name': name, 'base_color': values['base_color'] + [1.],
                    'roughness': values['roughness'], 'metallic': values['metallic']}
            report['from'] = 'default'
            return item, report
        value = lambda p: node.parm(p).eval() if node.parm(p) is not None else None
        base = list(node.parmTuple('basecolor').eval())
        opacity = value('opac')
        emit = [c * (value('emitint') or 0.) for c in node.parmTuple('emitcolor').eval()]
        if max(emit) > 1.:
            report['unmapped'].append('emission above 1 (%.4g) clamped' % max(emit))
            emit = [min(c, 1.) for c in emit]
        requested = self.requested.get(node.name()) or self.requested.get(node.parent().name()) or {}
        item = {'name': name, 'base_color': base + [opacity], 'roughness': value('rough'),
                'metallic': value('metallic'), 'emissive': emit, 'double_sided': requested.get('double_sided', False),
                'alpha_mode': 'BLEND' if opacity < 1. else 'OPAQUE'}
        for parm, label in (('coat', 'coat'), ('sheen', 'sheen'), ('transparency', 'transparency')):
            if (value(parm) or 0.) > 0.:
                report['unmapped'].append('%s %.4g' % (label, value(parm)))
        for prefix, label in (('rough', 'roughness'), ('metallic', 'metallic'), ('opac', 'opacity'), ('reflect', 'reflectivity')):
            if value(prefix + '_useTexture'):
                report['unmapped'].append(label + ' texture')
        if value('baseBumpAndNormal_enable'):
            report['unmapped'].append('bump or normal map')
        if value('basecolor_usePointColor'):
            report['unmapped'].append('point color multiplies the base color in Houdini (not in the GLB)')
        for prefix, key, label in (('basecolor', 'base_color_image', 'base color'), ('emitcolor', 'emissive_image', 'emission')):
            if value(prefix + '_useTexture'):
                item[key] = self._image(node.parm(prefix + '_texture'), report['unmapped'], label)
        report.update({'from': node.path(), 'textures': self.textures if any(item.get(k) is not None for k in
                                                                              ('base_color_image', 'emissive_image')) else None})
        return item, report


def materials_schema(sha):
    color = {'type': 'array', 'minItems': 3, 'maxItems': 3, 'items': {'type': 'number', 'minimum': 0, 'maximum': 1}}
    texture = {'type': 'object', 'additionalProperties': False, 'required': ['file', 'sha256'],
               'properties': {'file': {'type': 'string', 'pattern': PNG.pattern.replace('\\Z', '$')}, 'sha256': sha}}
    props = {'name': {'type': 'string', 'pattern': NAME.pattern.replace('\\Z', '$')}, 'base_color': color, 'emission': color,
             'double_sided': {'type': 'boolean'}, 'base_color_texture': texture, 'emission_texture': texture}
    for key, (lo, hi) in NUMBERS.items():
        props[key] = {'type': 'number', 'minimum': lo, 'maximum': hi}
    return {'type': 'array', 'minItems': 1, 'maxItems': MAX_MATERIALS,
            'description': 'export materials, made as Principled Shader 2.0 nodes /mat/<name> (linear colors; defaults: '
                           'base_color 0.8, roughness 0.5, metallic 0, opacity 1, emission 0); textures are PNGs from the '
                           'import folder, copied next to the export files',
            'items': {'type': 'object', 'additionalProperties': False, 'required': ['name'], 'properties': props}}
