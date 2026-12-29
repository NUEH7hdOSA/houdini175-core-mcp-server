"""run_batch: several calls in one, each able to use the ids of the earlier ones (no Houdini of its own).

Every step goes through the same checks, approvals, job budget and short replies as a call of its own.
Python 3 (parent).
"""
import json
import re
import time

from input_errors import InputError

TOOL = 'run_batch'
MAX_STEPS = 12
START_LIMIT = 200       # seconds after which no further step starts: clients give up on a call after about 300
STEP = re.compile(r'^(ref:)?\$([1-9][0-9]?)(?=\.|\Z)')
DESCRIPTION = (
    'Several calls in one; only their short replies come back. steps [{tool, arguments}] run in order; "$1" in the arguments is '
    'the id of step 1, so {"base": "$1"} runs an estimated job and {"job": "$1"} uses its files, "ref:$1.chains" a part of its '
    'reply. Or one tool with several patches: {"tool", "base", "patches": [{path: value}, ...]} tries each on the same base. A '
    'failed step ends the batch unless keep_going is true. Jobs, approvals and limits count as in single calls. After about '
    '200 seconds no further step is started: not_run says how many are left. Pictures are not returned, their files are named.')


def schema(names):
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'steps': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STEPS, 'items': {
            'type': 'object', 'required': ['tool', 'arguments'], 'additionalProperties': False,
            'properties': {'tool': {'type': 'string', 'enum': sorted(names)}, 'arguments': {'type': 'object'}}}},
        'tool': {'type': 'string', 'enum': sorted(names)}, 'base': {'type': 'string', 'maxLength': 40},
        'patches': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STEPS, 'items': {'type': 'object'}},
        'keep_going': {'type': 'boolean', 'default': False}}}


def _steps(args, names):
    if set(args) - {'steps', 'tool', 'base', 'patches', 'keep_going'} or ('steps' in args) == ('patches' in args):
        raise InputError('', 'run_batch takes steps, or tool, base and patches; and keep_going')
    if type(args.get('keep_going', False)) is not bool:
        raise InputError('keep_going', 'needs true or false')
    if 'patches' in args:
        patches = args['patches']
        if type(patches) is not list or not 1 <= len(patches) <= MAX_STEPS or not all(isinstance(p, dict) for p in patches):
            raise InputError('patches', 'needs 1 to %d objects of path to value' % MAX_STEPS)
        if not isinstance(args.get('base'), str) or not isinstance(args.get('tool'), str):
            raise InputError('', 'patches needs tool and base')
        steps = [{'tool': args['tool'], 'arguments': {'base': args['base'], 'patch': p} if p else {'base': args['base']}} for p in patches]
    else:
        steps = args['steps']
        if 'tool' in args or 'base' in args:
            raise InputError('steps', 'names the tool in each step')
    if type(steps) is not list or not 1 <= len(steps) <= MAX_STEPS:
        raise InputError('steps', 'needs 1 to %d steps' % MAX_STEPS)
    for index, step in enumerate(steps):
        where = 'steps[%d]' % index
        if type(step) is not dict or set(step) != {'tool', 'arguments'} or not isinstance(step['arguments'], dict):
            raise InputError(where, 'needs tool and arguments')
        if step['tool'] not in names or step['tool'] == TOOL:
            raise InputError(where + '.tool', 'is not a tool a batch can call')
    return steps


def _fill(value, ids, where):
    if isinstance(value, str):
        found = STEP.match(value)
        if not found:
            return value
        number = int(found.group(2))
        if number > len(ids) or not ids[number - 1]:
            raise InputError(where, 'step %d has no id yet' % number)
        return (found.group(1) or '') + ids[number - 1] + value[found.end():]
    if isinstance(value, list):
        return [_fill(v, ids, '%s[%d]' % (where, i)) for i, v in enumerate(value)]
    if isinstance(value, dict):
        return dict((k, _fill(v, ids, where + '.' + k)) for k, v in value.items())
    return value


def run(args, names, call, clock=time.monotonic):
    """call(tool, arguments) answers one step as a JSON-RPC message; returns the reply object."""
    steps = _steps(args, names)
    going, started, ids, replies = args.get('keep_going', False), clock(), [], []
    for index, step in enumerate(steps):
        if index and clock() - started > START_LIMIT:
            break
        try:
            answer = call(step['tool'], _fill(step['arguments'], ids, 'steps[%d].arguments' % index))
        except InputError as refused:
            answer = {'error': {'message': str(refused)}}
        if 'error' in answer:
            reply = {'ok': False, 'error': answer['error']['message']}
            ids.append((answer['error'].get('data') or {}).get('base'))
            good = False
        else:
            text = answer['result']['content'][0]['text']
            try:
                reply = json.loads(text)
            except ValueError:
                reply = {'text': text}
            ids.append(reply.get('id') if isinstance(reply, dict) else None)
            good = not answer['result'].get('isError')
        replies.append(reply)
        if not good and not going:
            break
    out = {'ok': len(replies) == len(steps) and all(not isinstance(r, dict) or r.get('ok') is not False for r in replies), 'steps': replies}
    if len(replies) < len(steps):
        out['not_run'] = len(steps) - len(replies)
    return out
