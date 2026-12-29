"""What every tools/call goes through before and after its tool: base and patch, references, ids, short replies.

    {"base": "r12"}                                   the request of r12 again (an estimate as the job)
    {"base": "r12", "patch": {"wing.size*": 1.05}}    the same with one value changed (request_patch)
    {"base": "cloth_drape", ...}                      an example of sop_graph_examples as the start
    {"job": "r12"}                                    a file of that job, anywhere a job and sha256 are asked for
    "ref:r12.chains"                                  a part of that reply as the value of an argument
    {"save_as": "small_wing"}                         keeps this request under a name, for base
    {"response": "full"}                              the whole reply instead of the short one

Validators, approvals and jobs always see the whole request, exactly as if the client had sent it.
Python 3 (parent).
"""
import copy
import datetime
import json
import os
import re

import batch
from input_errors import InputError
from request_book import ID, NAME
from request_patch import apply, pick

SETTING = 'BOUNDED_MCP_REPLY'
FAMILIES = (('sop_graph_job', 'sop_graph_estimate'), ('assembly_job', 'assembly_estimate'))
# Answers that are texts or live state: neither shortened nor kept.
TEXTS = frozenset(('run_batch', 'tool_help', 'usage_guide', 'sop_graph_examples', 'job_result', 'review_open', 'review_read', 'review_edit',
                   'review_carry', 'review_export', 'review_import'))
NOT_KEPT = TEXTS | {'server_status', 'list_import_files', 'list_hip_files', 'session_library'}
SAMPLES = frozenset(('cop2_soil_job', 'textured_soil_job'))


def compact_from_env(environ=None):
    raw = (os.environ if environ is None else environ).get(SETTING, '').strip().lower()
    if raw not in ('', 'compact', 'full'):
        raise SystemExit('%s must be compact or full' % SETTING)
    return raw != 'full'


def takes_base(name, schema):
    """Tools whose requests are worth changing instead of sending again."""
    return name not in NOT_KEPT | SAMPLES and bool(schema.get('required')) and (len(schema['properties']) > 3)


def with_base(catalog):
    """The tools/list entries with base and patch where they help; then no field is required, since base brings them."""
    out = []
    for tool in catalog:
        schema = tool['inputSchema']
        if takes_base(tool['name'], schema):
            schema = dict(schema, properties=dict(schema['properties']))
            needed = schema.pop('required')
            if 'base' not in schema['properties']:      # the two compare tools have a base of their own
                schema['properties']['base'] = {'type': 'string', 'description': 'earlier id instead of ' + ', '.join(needed)}
            schema['properties']['patch'] = {'type': 'object'}
            tool = dict(tool, inputSchema=schema)
        out.append(tool)
    return out


def family(name):
    return next((f for f in FAMILIES if name in f), (name,))


def base_request(server, name, base):
    """The full arguments base stands for: an earlier request of the same tool (or its estimate), or an example."""
    if not ID.match(base):
        from recipes import EXAMPLES
        if name in FAMILIES[0] and base in EXAMPLES:
            return copy.deepcopy(EXAMPLES[base]['request'])
        entry = server.requests.named(base)
        if entry is None:
            raise InputError('base', 'needs an id of an earlier reply such as r12, a name given with save_as (%s)%s' % (
                ', '.join(server.requests.names()) or 'none yet', ' or an example of sop_graph_examples' if name in FAMILIES[0] else ''))
    else:
        entry = server.requests.load(base)
    if entry['tool'] not in family(name):
        raise InputError('base', '%s is a request of %s, not of %s' % (base, entry['tool'], name))
    return entry['arguments']


def written_out(server, name, args, schema):
    """The whole request for a call with base, patch and references."""
    args = dict(args)
    patch = args.pop('patch', None)
    if isinstance(args.get('base'), str):
        whole = base_request(server, name, args.pop('base'))
        whole.update(args)
        args = whole
    elif patch is not None and 'base' not in (schema.get('properties') or {}):
        raise InputError('patch', 'needs base: the id of the request it changes')
    if patch is not None:
        args = apply(args, patch, tuple(schema.get('properties') or ()), default_of(schema))
    own_sha = 'sha256' in (schema.get('properties') or {}) and 'node' not in args     # uv_view
    return server.requests.expand(args, top_sha=own_sha)


def default_of(schema):
    """How * and + in a patch find a value the base leaves out: the default of the node type or of the schema."""
    from schema import PARAMS

    def search(here, spec, box, key):
        if here is box:
            found = ((spec.get('properties') or {}).get(key) or {}).get('default')
            return copy.deepcopy(found)
        inner = [(v, (spec.get('properties') or {}).get(k)) for k, v in here.items()] if isinstance(here, dict) else \
            [(v, spec.get('items')) for v in here] if isinstance(here, list) else []
        for value, one in inner:
            if isinstance(value, (dict, list)) and isinstance(one, dict):
                found = search(value, one, box, key)
                if found is not None:
                    return found
        return None

    def default(box, key, request):
        for node in request.get('nodes') or ():
            if isinstance(node, dict) and node.get('params') is box:
                spec = PARAMS.get(node.get('type'), {}).get(key)
                return copy.deepcopy(spec[3]) if spec else None
        return search(request, schema, box, key)
    return default


def _refused(server, ident, refused):
    from production_adapter import validation_refusal
    answer = {'jsonrpc': '2.0', 'id': ident, 'error': validation_refusal(server.validation_error, refused)}
    return _short_error(server, answer) if server.compact else answer


def _short_error(server, answer, base=None):
    """The reason once, where it is and what is allowed there; base is the kept request to change."""
    error = answer['error']
    data = dict((k, v) for k, v in (error.get('data') or {}).items() if k not in ('reason', 'retry') and v != '')
    text = error['message']
    for start in (server.validation_error + '. ', 'tool_help. ', 'job_result. '):
        if text.startswith(start):
            text = text[len(start):]
    if base:
        data['base'] = base
        change = '"%s":...' % data['path'] if data.get('path') else '...'
        text += '%s Send {"base":"%s","patch":{%s}}' % ('' if text.endswith('.') else '.', base, change)
    answer['error'] = {'code': error['code'], 'message': text}
    if data:
        answer['error']['data'] = data
    return answer


def _dump(value):
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(',', ':'))


def _job_of(value):
    if not isinstance(value, dict):
        return None
    for job in (value.get('job_id'), value.get('job'), (value.get('fix') or {}).get('job') if isinstance(value.get('fix'), dict) else None):
        if isinstance(job, str) and len(job) == 32:
            return job
    return None


def short_call(server, message):
    """One tools/call: writes the request out, runs it, keeps it, and shortens the answer unless full was asked for."""
    params = message.get('params')
    name = params.get('name') if isinstance(params, dict) else None
    args = params.get('arguments', {}) if isinstance(params, dict) else None
    tools = dict((t['name'], t) for t in server.tool_catalog())
    if name not in tools or not isinstance(args, dict):
        return server._dispatch(message)
    schema = tools[name]['inputSchema']
    args = dict(args)
    response = args.pop('response', 'compact' if server.compact else 'full')
    if response not in ('compact', 'full'):
        return _refused(server, message['id'], InputError('response', 'needs compact or full'))
    if name == batch.TOOL:
        return _batch(server, message, args, list(tools), response)
    keep = name not in NOT_KEPT
    save_as = args.pop('save_as', None)
    if save_as is not None and not (keep and isinstance(save_as, str) and NAME.match(save_as)
                                    and not ID.match(save_as) and not _example(save_as)):
        return _refused(server, message['id'], InputError('save_as', 'needs a new name of 3 to 32 lowercase letters, digits or _ (not of an '
                                                          'example), on a tool whose requests get an id'))
    try:
        whole = written_out(server, name, args, schema) if name not in TEXTS or name.startswith('review_') else args
    except InputError as refused:
        return _refused(server, message['id'], refused)
    answer = server._dispatch(dict(message, params=dict(params, arguments=whole)))
    if answer is None:
        return None
    if 'error' in answer:
        return _refusal(server, name, whole, answer, keep, response, schema)
    if name in TEXTS:
        return answer
    if save_as is not None and not answer['result'].get('isError'):
        server.requests.save_named(save_as, _entry(name, whole, 'ok', None, None))
    return _answer(server, name, whole, answer, keep, response, args.get('base') if 'patch' in args else None)


def _example(name):
    from recipes import EXAMPLES
    return name in EXAMPLES


def _batch(server, message, args, names, response):
    params = message['params']

    def call(tool, arguments):
        inner = dict(params, name=tool, arguments=dict({'response': response}, **arguments))
        return short_call(server, dict(message, params=inner))
    try:
        value = batch.run(args, names, call, server.requests.load)
    except InputError as refused:
        return _refused(server, message['id'], refused)
    return {'jsonrpc': '2.0', 'id': message['id'], 'result': {'content': [{'type': 'text', 'text': _dump(value)}], 'isError': False}}


def _entry(name, whole, state, reply, job):
    return {'tool': name, 'arguments': whole, 'state': state, 'reply': reply, 'job': job,
            'at': datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}


def _explain(error, whole, schema):
    """Adds the places where the request departs from the schema, when the refusal names none or there are more."""
    from request_check import problems
    found = problems(whole, schema)
    if not found:
        return
    data = error.setdefault('data', {})
    if not data.get('path'):
        data['path'], reason = found[0]
        error['message'] = ('%s: %s' % found[0]).lstrip(': ')
        data.setdefault('reason', reason)
        found = found[1:]
    also = ['%s: %s' % (path, reason) for path, reason in found if path != data['path']
            and not str(data['path']).startswith(path + '.') and not path.startswith(str(data['path']))]
    if also:
        data['also'] = also


def _refusal(server, name, whole, answer, keep, response, schema):
    """A refused request is kept too, so the client sends only the field to change."""
    error = answer['error']
    ident = None
    if keep and error.get('code') == -32602:
        try:
            ident = server.requests.save(_entry(name, whole, 'refused', {'error': error}, None))
        except ValueError:      # not JSON-safe, such as NaN: nothing worth keeping
            ident = None
    if error.get('code') == -32602:
        _explain(error, whole, schema)
    if response == 'full':
        if ident:
            error.setdefault('data', {}).update(base=ident)
        return answer
    return _short_error(server, answer, ident)


def _special(name):
    from reply_text import SPECIAL
    if name in SPECIAL:
        return SPECIAL[name]
    from production_adapter import FILE_TOOLS
    if name in FILE_TOOLS:
        import importlib
        return getattr(importlib.import_module(name), 'compact', None)
    return None


def shorten(name, reply, ok, ident=None):
    """The short reply object of a kept entry."""
    from reply_text import compact, failure, WHOLE
    if not ok:
        body = failure(reply if isinstance(reply, str) else _dump(reply))
    elif not isinstance(reply, dict):
        body = {'text': reply}
    elif name in WHOLE:
        return WHOLE[name](reply)
    else:
        body = compact(reply, _special(name))
    head = {'id': ident} if ident else {}
    # Checks such as clothes_check have an ok of their own: that the call worked is then clear anyway.
    return dict(head, **dict({'ok': ok}, **body))


def only_changes(server, name, short, base):
    """The short reply of a patched request without what is the same as in the reply of its base."""
    entry = server.requests.load(base) if isinstance(base, str) and ID.match(base) else None
    if not entry or entry['tool'] != name or entry['state'] != 'ok' or not short.get('ok', True):
        return short
    before = shorten(name, entry['reply'], True)
    same = [k for k in short if k not in ('id', 'ok', 'warnings', 'more', 'dir') and before.get(k) == short[k]]
    if not same:
        return short
    short = dict((k, v) for k, v in short.items() if k not in same)
    short['same_as_' + base] = same
    return short


def _answer(server, name, whole, answer, keep, response, base=None):
    result = answer['result']
    text = result['content'][0]['text']
    try:
        reply = json.loads(text)
    except ValueError:
        reply = text
    ok = not result.get('isError')
    ident = None
    if keep:
        job = _job_of(reply)
        if job is None and not ok:
            found = re.search(r'\bJob ID: ([0-9a-f]{32})\b', text)
            job = found.group(1) if found else None
        try:
            ident = server.requests.save(_entry(name, whole, 'ok' if ok else 'failed', reply, job))
        except ValueError:
            ident = None
    if response == 'full':
        if ident and isinstance(reply, dict):
            reply.setdefault('id', ident)
            result['content'][0]['text'] = json.dumps(reply, allow_nan=False)
        elif ident:
            result['content'][0]['text'] = text + '\nid: ' + ident
        return answer
    try:
        short = shorten(name, reply, ok, ident)
        result['content'][0]['text'] = _dump(only_changes(server, name, short, base) if base else short)
    except Exception:       # a job is done and paid for: rather its long reply than none
        result['content'][0]['text'] = text + ('\nid: ' + ident if ident and not isinstance(reply, dict) else '')
    return answer


def kept_result(server, args):
    """job_result by id: the newest ids, one short reply, or a part of a full one."""
    if set(args) - {'id', 'path'}:
        raise InputError('', 'job_result takes id and path, or request_sha256, or nothing')
    if 'id' not in args:
        if 'path' in args:
            raise InputError('id', 'path needs the id of a reply')
        return dict({'newest': server.requests.recent()}, **({'saved_as': server.requests.names()} if server.requests.names() else {}))
    entry = server.requests.load(args['id'], 'id')
    ok, path = entry['state'] == 'ok', args.get('path')
    if path is None:
        if entry['state'] == 'refused':
            return {'id': args['id'], 'ok': False, 'error': entry['reply']['error']['message']}
        return dict(shorten(entry['tool'], entry['reply'], ok, args['id']), tool=entry['tool'])
    if not isinstance(path, str) or not 1 <= len(path) <= 200:
        raise InputError('path', 'needs a path such as files or simulations[0].cloth, * or request')
    if path == '*':
        return {'id': args['id'], 'tool': entry['tool'], 'state': entry['state'], 'reply': entry['reply']}
    if path == 'request' or path.startswith(('request.', 'request[')):
        return {'request': pick({'request': entry['arguments']}, path)}
    return {path: pick(entry['reply'], path)}
