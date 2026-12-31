"""Short tools/list texts, and tool_help, which gives the rest one piece at a time (no Houdini).

A client puts every tool description and input schema in front of its model on every turn.  The full catalog of this
server is several hundred thousand characters, most of it the parameters of node types a request never uses.  So
tools/list carries a short description and the shape of each request, and tool_help returns the exact parameters of
the node types, or of the one block, that a request does use.  Requests are checked by the validators either way.
Starting the server with BOUNDED_MCP_TOOL_TEXT=full lists the full catalog instead.
Python 3 (parent).
"""
import copy
import difflib
import json
import os
import re

SETTING = 'BOUNDED_MCP_TOOL_TEXT'
MAX_SHORT = 240         # characters of one short description
MAX_NODES_ASKED = 24    # node types per tool_help call
MAX_FOUND = 40
MAX_BLOCK = 6000        # characters of one block reply; a longer one gives the names of its deeper fields only
REPEATED = 50       # characters from which a text that another tool of the list has already is only pointed to
UNSAID = {'readOnlyHint': False, 'destructiveHint': True, 'idempotentHint': False, 'openWorldHint': True}     # what the protocol assumes
INLINE = 60             # characters a nested field may take in tools/list
TOOL = 'tool_help'

SHORT = {
    TOOL: 'Exact parameters, only for what you ask: {"tool"} its fields and node types, {"tool","nodes":[types]} those node '
          'types, {"tool","block":"render"} one field, {"tool","find":"cloth"} node types by word.',
    'run_batch': 'Several calls in one: steps [{tool,arguments}], where "$1" is the id of step 1 ({"base":"$1"}); or '
                 'tool, base and patches (or grid) to try several changes; with best {path,want}, and then steps to measure, only the best '
                 'one comes back.',
    'server_status': 'Folders ready or not, limits, Houdini jobs left, last job.',
    'usage_guide': 'Call order and advice for one goal (topic); without topic, the list of topics.',
    'sop_graph_examples': 'Ready sop_graph_job requests for common goals; without name, the list.',
    'job_result': '{"id"} an earlier reply again, {"id","path"} one part of the full reply (path from more, files, request, *), {} '
                  'the newest ids. After a lost reply use this, do not send the job again.',
    'sop_graph_estimate': 'Check a sop_graph_job request without Houdini: point counts, limits, hints, or the field to fix.',
    'sop_graph_job': 'Build geometry, textures, simulations, renders and exports from nodes in one Houdini job. nodes '
                     '[{id,type,params}], connections [{src,dst,input}] forward only, output = id of the node to deliver. Node '
                     'types and params: tool_help. Estimate first.',
    'assembly_estimate': 'Check an assembly_job request without Houdini.',
    'assembly_job': 'Put finished parts into one HIP with optional bones, weights and morphs; export a checked game GLB/FBX. '
                    'Fields: tool_help. Estimate first.',
    'assembly_controls_job': 'Re-proportion a rigged model by named controls; one result per condition.',
    'inspect_assembly': 'What an earlier assembly_job HIP depends on and where it can be edited.',
    'list_import_files': 'Files of the user import folder with their SHA-256.',
    'list_hip_files': 'The .hip files of the user HIP folder and which need approval.',
    'hda_library_job': "The user's HDAs and the parms a job may set.",
    'hip_inspect_job': 'Node tree and changed parms of a copy of one .hip.',
    'hip_edit_job': 'Change parms in a copy of one .hip and check them.',
    'hip_rig_job': 'Add bone chains and weights to the rig in a copy of one .hip.',
    'cloth_motion_job': 'Simulate a skirt or cape over the moving body; gives a GLB with cloth bones. Fields as clothes_check.',
    'compare_skinned': 'Compare two skinned GLBs: shape, joints, weights.',
    'compare_rebind': 'Check that a skin was only bound again to moved bones.',
    'motion_check': 'Pose a skinned GLB through a motion: ground contact, turned faces, joint limits.',
    'measurement_report': 'Tie outside measurements to files; count pixel differences of PNG pairs.',
    'clothes_check': 'Find where clothes break through the moving body of a skinned GLB, and fix it; also openings, crossing faces, distances.',
    'clothes_fit': 'Reshape clothes so that they stay outside the body, at rest and in motion. body, motions as clothes_check.',
    'weights_check': 'Find skin weights that tear or drag a moving skinned GLB, and repair the certain ones.',
    'section_loft': 'Closed surface with uv through a series of cross-sections (torso, sleeve, horn, petal).',
    'parts_check': 'Check many .obj/.stl files at once and split them into jobs that fit.',
    'expression_morphs': 'Give a finished face blinking, mouth shapes and moods as morph targets.',
    'picture_compare': 'Where a model differs from reference pictures.',
    'picture_trace': 'Turn lines seen in reference pictures into paths in space on the model.',
    'picture_generate': 'From one picture: more views, normals, layers (hair, face, clothes) or a 3D model. Slow: ask again with {job}.',
    'picture_fit': 'Correct a model until its outlines and marked places agree with reference pictures.',
    'character_rig': 'Give a character bones and weights; joins its parts into one skinned GLB.',
    'character_swap': 'Exchange meshes of a finished skinned GLB; bones, animations and other meshes stay.',
    'hair_locks': 'Make hair from paths: each lock a closed strand with uv, as GLB.',
    'mesh_deform': 'Move only a part of a large model; point order, weights, uv and morphs stay.',
    'mesh_untangle': 'Find where a mesh goes through itself, and push the sides apart.',
    'variation_check': 'Compare shapes and expressions of one model with its base: new, continued, resolved crossings, fixed faces, '
                       'attached parts, eyes that must close, spring-bone colliders.',
    'array_changes': 'Rows of arrays that differ between two versions of a .glb or .obj; is all else the same?',
    'skeleton_check': 'Joints of clothes whose name, parent or rest place does not fit the body skeleton, and the meshes hit.',
    'motion_contacts': 'Parts of a moving character that go through each other: worst moment, depth, faces. motions, joints as clothes_check.',
    'skin_update': 'Change only weights or joint places of a skinned GLB; refused when anything else would differ.',
    'motion_sound': 'WAV of bells, tags and charms that hang on a moving character (or of given hits), by material and size; page with sliders for the user. motions, joints as clothes_check.',
    'model_look': 'Draw a model in plain colours and as clay: is the form wrong or the texture? page: for the user.',
    'motion_view': 'Page for the user: plays motions, colours clothes that go through the body, takes notes. Fields as clothes_check.',
    'cord_motion': 'Swing cords, ribbons, braids or bone chains over the moving body; gives an animated GLB. Fields as clothes_check.',
    'projection_check': 'What laying faces onto a surface did to their tilt, gap and area.',
    'uv_view': 'Show a uv layout beside the 3D model in the user\'s browser.',
    'session_library': 'Switch a folder library to another folder the user listed at start (user approves).',
    'review_open': 'Open a 3D model in a page where the person marks places and names parts.',
    'review_read': 'Read the notes and named parts of a review.',
    'review_edit': 'Change notes and parts of a review; ops run all or none.',
    'review_carry': 'Put a review on a new version of its model.',
    'review_export': 'Write a review as JSON; page: also as HTML for other computers.',
    'review_import': 'Read back an edited review JSON or notes of motion_view.',
    'cop2_soil_job': 'Fixed 128 px COP2 soil texture sample.',
    'textured_soil_job': 'Fixed UV box or ground with the soil texture sample.',
}


def full_from_env(environ=None):
    """True when the user asked for the full catalog at start; other values than full and short are refused."""
    raw = (os.environ if environ is None else environ).get(SETTING, '').strip().lower()
    if raw not in ('', 'short', 'full'):
        raise SystemExit('%s must be short or full' % SETTING)
    return raw == 'full'


def first_sentence(text, limit=MAX_SHORT):
    """The start of a description for a tool without a written short text: whole sentences, else whole words."""
    text = ' '.join(text.split())
    if len(text) <= limit:
        return text
    kept = ''
    for part in re.split(r'(?<=[.;]) ', text):
        if len(kept) + len(part) + 1 > limit:
            break
        kept = (kept + ' ' + part).strip()
    return kept or text[:limit].rsplit(' ', 1)[0]


# --- one schema as short text ---------------------------------------------------------------------------------------

def _value(value):
    if isinstance(value, bool) or value is None:
        return {True: 'true', False: 'false', None: 'null'}[value]
    if isinstance(value, float) and value == int(value) and abs(value) < 1e9:
        return str(int(value))
    if isinstance(value, (list, tuple)):
        return '[' + ','.join(_value(v) for v in value) + ']'
    return '""' if value == '' else str(value)


def node_types(schema):
    """{type token: schema} of a oneOf whose alternatives are told apart by a fixed type, else None."""
    found = {}
    for one in schema.get('oneOf') or ():
        kind = (one.get('properties') or {}).get('type') or {}
        token = kind.get('enum') or ([kind['const']] if 'const' in kind else None)
        if not token or len(token) != 1:
            return None
        found[token[0]] = one
    return found or None


def brief(schema, notes=True, depth=99):
    """A schema as one line: ranges as 0..1, menus as a|b, ! for a required field, =x for a default, (notes)."""
    kinds = schema.get('type')
    kinds = kinds if isinstance(kinds, list) else [kinds]
    types = node_types(schema)
    if types:
        text = 'node, type one of ' + ','.join(types)
    elif 'enum' in schema:
        text = '|'.join(_value(v) for v in schema['enum'])
    elif 'const' in schema:
        text = _value(schema['const'])
    elif 'oneOf' in schema or 'anyOf' in schema:
        text = ' or '.join(brief(one, notes, depth) for one in schema.get('oneOf') or schema['anyOf'])
    elif 'object' in kinds:
        text = _object(schema, notes, depth)
    elif 'array' in kinds:
        low, high = schema.get('minItems'), schema.get('maxItems')
        size = str(high) + ' x ' if high is not None and low == high else (
            '%s-%s x ' % (low or 0, high) if high is not None else '')
        items = schema.get('items')
        text = ('text or ' if 'string' in kinds else '') + '[' + size + (brief(items, notes, depth - 1) if isinstance(items, dict) else 'any') + ']'
    elif 'integer' in kinds or 'number' in kinds:
        low, high = schema.get('minimum'), schema.get('maximum')
        text = 'int' if 'number' not in kinds else 'number' if low is None and high is None else ''
        if low is not None or high is not None:
            text = (text + ' ' + ('' if low is None else _value(low)) + '..' + ('' if high is None else _value(high))).strip()
    elif 'boolean' in kinds:
        text = 'true|false'
    elif 'string' in kinds:
        text = 'text' + (' <=%d' % schema['maxLength'] if notes and 'maxLength' in schema else '')       # in the list a name is a name
        if schema.get('pattern', '').startswith('^[0-9a-f]{'):
            text = re.findall(r'\{(\d+)', schema['pattern'])[0] + ' hex'
    else:
        text = 'any'
    if 'null' in kinds:
        text += ' or null'
    if 'default' in schema and schema['default'] not in ({}, []):
        text += ' =' + _value(schema['default'])
    if notes and schema.get('description'):
        text += ' (' + schema['description'].strip() + ')'
    return text


def _object(schema, notes, depth):
    fields, required = schema.get('properties') or {}, schema.get('required') or ()
    if not fields:
        more = schema.get('additionalProperties')
        return '{name: %s}' % brief(more, notes, depth - 1) if isinstance(more, dict) else '{}'
    if depth <= 0:
        return '{' + ','.join(name + ('!' if name in required else '') for name in fields) + '}'
    return '{' + ', '.join(name + ('!' if name in required else '') + ': ' + brief(field, notes, depth - 1)
                           for name, field in fields.items()) + '}'


# --- tools/list -----------------------------------------------------------------------------------------------------

SAME_FIELDS = dict(dict.fromkeys(('motion_view', 'motion_contacts', 'clothes_fit', 'cloth_motion_job', 'cord_motion', 'motion_sound'), 'clothes_check'), assembly_estimate='assembly_job', sop_graph_estimate='sop_graph_job')     # their short texts say so


def _short_field(schema):
    """One top-level field for tools/list: its type, small menus, ranges of whole numbers, and the names inside a nested one."""
    kind = schema.get('type')
    if kind in ('number', 'integer', 'boolean', 'string') or 'enum' in schema:
        # the range of a number is in tool_help and in the refusal; that of a count is worth its place here
        kept = dict((key, schema[key]) for key in ('type', 'enum') + (() if kind == 'number' else ('minimum', 'maximum')) if key in schema)
        if kept.get('maximum', 0) >= 2 ** 31 - 1:         # any number: nothing to guess wrong
            kept.pop('maximum')
        if kept.get('minimum') in (0, 1):      # goes without saying for a count
            kept.pop('minimum')
        if len(str(schema.get('enum', ''))) > 400:
            kept.pop('enum')
        return kept
    text = brief(schema, notes=False, depth=0 if kind == 'object' else 1)
    if len(text) > INLINE and kind == 'array':
        text = brief(schema, notes=False, depth=0)
    out = {'type': kind} if kind else {}
    if kind == 'array':
        items = schema.get('items') or {}
        out['items'] = {'type': items['type']} if isinstance(items.get('type'), str) else {'type': 'object'} if node_types(items) else {}
        if out['items'].get('type') == 'array':  # some clients refuse an array without items
            out['items']['items'] = {}
    if text not in ('{}', 'any') and len(text) <= 4 * INLINE:
        out['description'] = text
    return out


def short_schema(schema):
    fields = dict((name, _short_field(field)) for name, field in (schema.get('properties') or {}).items())
    out = {'type': 'object', 'properties': fields}
    if schema.get('required'):
        out['required'] = list(schema['required'])
    return out


def _without_repeats(schema, other):
    """The same fields of another tool of the list are explained there: here only their types."""
    return dict(schema, properties=dict((name, dict((k, v) for k, v in field.items() if k != 'description') if field == other['properties'].get(name) else field)
                                        for name, field in schema['properties'].items()))


def short_catalog(catalog):
    """The tools/list entries with short texts; names stay, and annotations that say more than the default of the protocol."""
    out, said = [], {}
    known = dict((tool['name'], short_schema(tool['inputSchema'])) for tool in catalog if tool['name'] in SAME_FIELDS.values())
    for tool in catalog:
        text = SHORT.get(tool['name']) or first_sentence(tool['description'])
        entry = dict(tool, description=text, inputSchema=short_schema(tool['inputSchema']))
        if SAME_FIELDS.get(tool['name']) in known:
            entry['inputSchema'] = _without_repeats(entry['inputSchema'], known[SAME_FIELDS[tool['name']]])
        if 'annotations' in tool:
            entry['annotations'] = dict((k, v) for k, v in tool['annotations'].items() if UNSAID.get(k) is not v)
        for name, field in entry['inputSchema']['properties'].items():      # the same long list of keys is written out once
            note = re.sub(r'text <=\d+', 'text', field.get('description', ''))     # lengths: tool_help and the refusal
            if note:
                field['description'] = note
            if len(note) > REPEATED:
                if note in said:
                    field['description'] = 'as %s of %s' % (said[note][1], said[note][0])
                    continue
                said[note] = tool['name'], name
                parts = re.match(r'(\[\S+ x )(.+?)(\](?: =.*)?)$', note)      # the same entries in a list of another size
                if parts and len(parts[2]) > REPEATED:
                    if parts[2] in said:
                        field['description'] = '%sas %s of %s%s' % (parts[1], said[parts[2]][1], said[parts[2]][0], parts[3])
                    else:
                        said[parts[2]] = tool['name'], name
        out.append(entry)
    return out


# --- tool_help ------------------------------------------------------------------------------------------------------

def help_schema(names):
    return {'type': 'object', 'required': ['tool'], 'additionalProperties': False, 'properties': {
        'tool': {'type': 'string', 'enum': sorted(names)},
        'nodes': {'type': 'array', 'minItems': 1, 'maxItems': MAX_NODES_ASKED, 'items': {'type': 'string', 'maxLength': 64}},
        'block': {'type': 'string', 'maxLength': 96},
        'find': {'type': 'string', 'minLength': 2, 'maxLength': 40}}}


HELP_DESCRIPTION = (
    'The exact parameters of a tool, only as much as you ask for; starts no Houdini and uses no job budget. {"tool"}: its '
    'fields and the names of its node types. {"tool", "nodes": ["box", "cop_tile_noise"]}: inputs, parameters, ranges, '
    'defaults and meaning of up to 24 node types (SOP, COP and CHOP). {"tool", "block": "render"} or a deeper one such as '
    '"rig.skin": every field inside. {"tool", "find": "cloth"}: node types whose name or description has the word. '
    'Notation: 0..1 a range, a|b a menu, ! required, =x the default, (...) a note.')


def _node_places(schema, path=''):
    """[(path, {type: schema})] of every node list in a request schema."""
    found = []
    types = node_types(schema)
    if types:
        return [(path, types)]
    for name, field in (schema.get('properties') or {}).items():
        found += _node_places(field, (path + '.' if path else '') + name)
    if isinstance(schema.get('items'), dict):
        found += _node_places(schema['items'], path)
    return found


def node_help_entry(schema):
    params = (schema['properties'].get('params') or {})
    required = params.get('required') or ()
    out = {}
    if schema.get('description'):
        out['about'] = schema['description']
    out['params'] = dict((name + ('!' if name in required else ''), brief(field))
                         for name, field in (params.get('properties') or {}).items())
    for name, field in schema['properties'].items():  # fields beside id, type and params, such as chop inputs
        if name not in ('id', 'type', 'params'):
            out[name] = brief(field)
    return out


def _at(schema, block):
    from input_errors import InputError
    here = schema
    for name in block.replace('[]', '').split('.'):
        while here.get('type') == 'array' and isinstance(here.get('items'), dict):
            here = here['items']
        if name not in (here.get('properties') or {}):
            raise InputError('block', 'no field %s; fields here: %s' % (name, ', '.join(here.get('properties') or ()) or 'none'))
        here = here['properties'][name]
    return here


def _fields(schema, depth=99):
    inner = schema
    while inner.get('type') == 'array' and isinstance(inner.get('items'), dict) and not node_types(inner['items']):
        inner = inner['items']
    if inner.get('properties'):
        required = inner.get('required') or ()
        out = dict((name + ('!' if name in required else ''), brief(field, True, depth))
                   for name, field in inner['properties'].items())
        return [out] if inner is not schema else out
    return brief(schema, True, depth)


def tool_help(args, catalog):
    """The reply of tool_help; catalog is the full tools list."""
    from input_errors import InputError
    tools = dict((t['name'], t) for t in catalog)
    if not isinstance(args, dict) or set(args) - {'tool', 'nodes', 'block', 'find'}:
        raise InputError('', 'tool_help takes tool and at most one of nodes, block, find')
    name = args.get('tool')
    if not isinstance(name, str) or name not in tools:
        near = difflib.get_close_matches(str(name), tools, 3, .5)
        raise InputError('tool', 'unknown tool' + ('; did you mean ' + ', '.join(near) if near else ''))
    asked = [key for key in ('nodes', 'block', 'find') if key in args]
    if len(asked) > 1:
        raise InputError(asked[1], 'give only one of nodes, block, find')
    schema = tools[name]['inputSchema']
    places = _node_places(schema)
    known = {}
    for _, types in places:
        for token, one in types.items():
            known.setdefault(token, one)
    if 'nodes' in args:
        wanted = args['nodes']
        if type(wanted) is not list or not 1 <= len(wanted) <= MAX_NODES_ASKED or not all(isinstance(n, str) for n in wanted):
            raise InputError('nodes', 'needs a list of 1 to %d node type names' % MAX_NODES_ASKED)
        for index, token in enumerate(wanted):
            if token not in known:
                near = difflib.get_close_matches(token, known, 4, .5)
                raise InputError('nodes[%d]' % index, '%s has no node type %s%s' % (
                    name, token[:64], '; did you mean ' + ', '.join(near) if near else '; use find with a word'))
        return {'nodes': dict((token, node_help_entry(known[token])) for token in wanted)}
    if 'find' in args:
        word = args['find']
        if not isinstance(word, str) or not 2 <= len(word) <= 40:
            raise InputError('find', 'needs a word of 2 to 40 characters')
        low = word.lower()
        hits = [token for token in known if low in token]
        hits += [token for token in known if token not in hits and low in known[token].get('description', '').lower()]
        return {'found': dict((token, first_sentence(known[token].get('description', ''), 160)) for token in hits[:MAX_FOUND]),
                'more': max(0, len(hits) - MAX_FOUND)}
    if 'block' in args:
        if not isinstance(args['block'], str):
            raise InputError('block', 'needs a field name such as render or rig.skin')
        here = _at(schema, args['block'])
        for depth in (99, 3, 2, 1, 0):
            fields = _fields(here, depth)
            if len(json.dumps(fields, ensure_ascii=False)) <= MAX_BLOCK:
                break
        out = {'block': args['block'], 'fields': fields}
        if depth != 99:
            out['next'] = 'A {} with names only has more inside: ask for that deeper block, %s.<field>.' % args['block']
        return out
    out = {'tool': name}
    long_text = len(tools[name]['description']) > 2000
    out['about'] = tools[name]['description'].split('\nDetails: ')[0] if long_text else tools[name]['description']
    out['fields'] = dict((key, brief(field, notes=False, depth=1)) for key, field in (schema.get('properties') or {}).items())
    for path, types in places:
        out['fields'][path.split('.')[0]] = 'see node_types'
    if places:
        out['node_types'] = dict((path, ' '.join(types)) for path, types in places)
        out['next'] = 'nodes gives the params of node types, block the fields of one field.'
    elif long_text:
        out['next'] = 'block gives the fields of one field; usage_guide {"topic": "%s"} the whole description.' % name
    if schema.get('required'):
        out['required'] = list(schema['required'])
    return copy.deepcopy(out)
