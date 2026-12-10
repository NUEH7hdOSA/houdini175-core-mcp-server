"""Bounded OBJ-level scene for sop_graph_job: up to 16 objects placed from SOP nodes of the same job.

Python 2.7 and 3 compatible, no Houdini imports.  Each object is a new /obj geo node holding one
Object Merge of a SOP node in /obj/job_geometry (a path the worker builds, never the caller), with a
literal transform and an optional parent among the earlier objects.
"""
import math
import re

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

MAX_OBJECTS = 16
NUMBER = (int, float)
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
FIELDS = {'id', 'source', 'translate', 'rotate', 'scale', 'parent', 'visible', 'material'}


def _vector(value, lo, hi, default):
    if value is None:
        return list(default)
    if type(value) is not list or len(value) != 3:
        raise ValueError('Scene transforms are 3-number lists')
    result = []
    for item in value:
        if type(item) is bool or not isinstance(item, NUMBER) or not lo <= item <= hi \
                or (isinstance(item, float) and (math.isnan(item) or math.isinf(item))):
            raise ValueError('Scene transform value out of range')
        result.append(float(item))
    return result


def object_node_name(object_id):
    return 'scene_' + object_id


def validate_scene(scene, graph, geometry_class, material_ids=()):
    """graph is the validated SOP graph; geometry_class(kind) returns the class the node yields."""
    if not isinstance(scene, dict) or set(scene) - {'objects'}:
        raise ValueError('Scene takes only objects')
    objects = scene.get('objects')
    if type(objects) is not list or not 1 <= len(objects) <= MAX_OBJECTS:
        raise ValueError('Scene needs 1-%d objects' % MAX_OBJECTS)
    kinds = dict((node['id'], node['type']) for node in graph['nodes'])
    seen, result = set(), []
    for item in objects:
        if not isinstance(item, dict) or set(item) - FIELDS or 'id' not in item:
            raise ValueError('Scene objects need an id and take only known fields')
        object_id, source, parent = item['id'], item.get('source', ''), item.get('parent', '')
        if not isinstance(object_id, STRING) or not IDENT.match(object_id) or object_id in seen:
            raise ValueError('Scene object ids must be unique lowercase names')
        if source == '' and item.get('material', '') != '':
            raise ValueError('A null object (no source) takes no material')
        if source != '' and (source not in kinds or geometry_class(kinds[source]) != 'mesh'):
            raise ValueError('Scene object source must be a polygon SOP node of this job, or empty for a null')
        if not isinstance(parent, STRING) or (parent != '' and parent not in seen):
            raise ValueError('Scene parent must be an earlier object')
        visible = item.get('visible', 1)
        if visible not in (0, 1) or type(visible) is bool:
            raise ValueError('Scene visible is 0 or 1')
        seen.add(object_id)
        from material_spec import material_ref
        result.append({'id': str(object_id), 'source': str(source), 'parent': str(parent), 'visible': visible,
                       'material': material_ref(item.get('material', ''), material_ids),
                       'translate': _vector(item.get('translate'), -1000, 1000, [0., 0., 0.]),
                       'rotate': _vector(item.get('rotate'), -360, 360, [0., 0., 0.]),
                       'scale': _vector(item.get('scale'), .001, 1000, [1., 1., 1.])})
    return {'objects': result}


def scene_controls(obj):
    """(parm, mode, value) on the object node, then on its Object Merge (none for a null)."""
    node = [('xOrd', 'menu', 'srt'), ('rOrd', 'menu', 'xyz'), ('t', 'tuple', obj['translate']),
            ('r', 'tuple', obj['rotate']), ('s', 'tuple', obj['scale']), ('scale', 'scalar', 1.),
            ('p', 'tuple', [0., 0., 0.]), ('pr', 'tuple', [0., 0., 0.]), ('display', 'scalar', obj['visible'])]
    if not obj['source']:
        return node, []
    merge = [('numobj', 'scalar', 1), ('enable1', 'scalar', 1), ('objpath1', 'text', '/obj/job_geometry/' + obj['source']),
             ('group1', 'text', ''), ('xformtype', 'menu', 'none'), ('pack', 'scalar', 0)]
    return node, merge


def scene_schema():
    vector = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 3, 'maxItems': 3}
    ident = {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,23}$'}
    item = {'type': 'object', 'additionalProperties': False, 'required': ['id'],
            'properties': {'id': ident, 'source': dict(ident, pattern='^$|^[a-z][a-z0-9_]{0,23}$',
                                                       description='id of a polygon SOP node in this job; empty or omitted '
                                                                   'makes a Null object (transform only, e.g. a parent)'),
                           'parent': dict(ident, pattern='^$|^[a-z][a-z0-9_]{0,23}$',
                                          description='id of an earlier object; empty for none'),
                           'translate': vector, 'rotate': vector, 'scale': vector,
                           'visible': {'type': 'integer', 'enum': [0, 1], 'default': 1},
                           'material': dict(ident, pattern='^$|^[a-z][a-z0-9_]{0,23}$',
                                            description='id of a job material; empty for none')}}
    return {'type': 'object', 'additionalProperties': False, 'required': ['objects'],
            'properties': {'objects': {'type': 'array', 'items': item, 'minItems': 1, 'maxItems': MAX_OBJECTS}},
            'description': 'Optional OBJ-level scene: each object is a new geo object showing one SOP node of this job, '
                           'with its own transform and an optional parent (an earlier object). With a scene, the '
                           'job_geometry object is hidden so renders show only the scene objects.'}
