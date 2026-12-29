"""run_batch: several calls in one, each able to use the ids of the earlier ones (no Houdini of its own).

With best it is a search: every candidate change of one base is run and measured, and only the winner is described.
Every step goes through the same checks, approvals, job budget and short replies as a call of its own.
Python 3 (parent).
"""
import itertools
import json
import math
import re
import time

from input_errors import InputError
from request_patch import pick

TOOL = 'run_batch'
MAX_STEPS = 12
MAX_THEN = 4            # steps run for each candidate
KEYS = ('steps', 'tool', 'base', 'patches', 'grid', 'then', 'best', 'keep_going')
START_LIMIT = 200       # seconds after which no further step starts: clients give up on a call after about 300
STEP = re.compile(r'^(ref:)?\$([1-9][0-9]?)(?=\.|\Z)')
DESCRIPTION = (
    'Several calls in one; only their short replies come back. steps [{tool, arguments}] run in order; "$1" in the arguments is '
    'the id of step 1, so {"base": "$1"} runs an estimated job and {"job": "$1"} uses its files, "ref:$1.chains" a part of its '
    'reply. Or one tool with several patches: {"tool", "base", "patches": [{path: value}, ...]} tries each on the same base; '
    '"grid": {path: [values]} makes the patches of all combinations. To get only the best one back: best {"path": "overlap.mean", '
    '"want": "max"} reads that number from the full reply of each candidate, or of the last step of then, [{tool, arguments}] run '
    'after each candidate with "$1" its id and "$2" the first of them; the reply has the best with its patch, value and whether '
    'it beats the base, and only the values of the others. A '
    'failed step ends the batch unless keep_going is true. Jobs, approvals and limits count as in single calls. After about '
    '200 seconds no further step is started: not_run says how many are left. Pictures are not returned, their files are named.')


def schema(names):
    step = {'type': 'object', 'required': ['tool', 'arguments'], 'additionalProperties': False,
            'properties': {'tool': {'type': 'string', 'enum': sorted(names)}, 'arguments': {'type': 'object'}}}
    then = dict(step, properties=dict(step['properties'], tool={'type': 'string'}))
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'steps': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STEPS, 'items': step},
        'tool': {'type': 'string', 'enum': sorted(names)}, 'base': {'type': 'string', 'maxLength': 40},
        'patches': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STEPS, 'items': {'type': 'object'}},
        'grid': {'type': 'object', 'minProperties': 1, 'additionalProperties': {'type': 'array', 'minItems': 1, 'maxItems': MAX_STEPS}},
        'then': {'type': 'array', 'minItems': 1, 'maxItems': MAX_THEN, 'items': then},
        'best': {'type': 'object', 'required': ['path', 'want'], 'additionalProperties': False, 'properties': {
            'path': {'type': 'string', 'maxLength': 200}, 'want': {'type': 'string', 'enum': ['max', 'min']}}},
        'keep_going': {'type': 'boolean', 'default': False}}}


def _patches(args):
    """The candidate changes: patches as sent, or every combination of the values of grid."""
    if 'grid' in args:
        grid = args['grid']
        if type(grid) is not dict or not grid or not all(type(v) is list and v for v in grid.values()):
            raise InputError('grid', 'needs an object of path to a list of values')
        count = math.prod(len(v) for v in grid.values())
        if count > MAX_STEPS:
            raise InputError('grid', 'makes %d combinations; at most %d' % (count, MAX_STEPS))
        patches = [dict(zip(grid, values)) for values in itertools.product(*grid.values())]
    else:
        patches = args['patches']
        if type(patches) is not list or not 1 <= len(patches) <= MAX_STEPS or not all(isinstance(p, dict) for p in patches):
            raise InputError('patches', 'needs 1 to %d objects of path to value' % MAX_STEPS)
    if not isinstance(args.get('base'), str) or not isinstance(args.get('tool'), str):
        raise InputError('base' if isinstance(args.get('tool'), str) else 'tool', 'patches and grid need tool and base')
    return patches


def _check_steps(steps, names, where, most):
    if type(steps) is not list or not 1 <= len(steps) <= most:
        raise InputError(where, 'needs 1 to %d steps' % most)
    for index, step in enumerate(steps):
        here = '%s[%d]' % (where, index)
        if type(step) is not dict or set(step) != {'tool', 'arguments'} or not isinstance(step['arguments'], dict):
            raise InputError(here, 'needs tool and arguments')
        _check_tool(step['tool'], names, here + '.tool')


def _check_tool(tool, names, where):
    if tool not in names or tool == TOOL:
        raise InputError(where, 'is not a tool a batch can call')


def _steps(args, names):
    """(steps, patches): patches is None for a plain list of steps."""
    if set(args) - set(KEYS):
        raise InputError(sorted(set(args) - set(KEYS))[0], 'run_batch takes ' + ', '.join(KEYS))
    if sum(key in args for key in ('steps', 'patches', 'grid')) != 1:
        raise InputError('', 'run_batch takes steps, or tool and base with patches or grid')
    if type(args.get('keep_going', False)) is not bool:
        raise InputError('keep_going', 'needs true or false')
    if 'steps' in args:
        for key in ('tool', 'base', 'then', 'best'):
            if key in args:
                raise InputError(key, 'goes with patches or grid, not with steps')
        _check_steps(args['steps'], names, 'steps', MAX_STEPS)
        return args['steps'], None
    patches = _patches(args)
    _check_tool(args['tool'], names, 'tool')
    if 'then' in args:
        if 'best' not in args:
            raise InputError('best', 'then needs best: the number that decides, such as {"path": "overlap.mean", "want": "max"}')
        _check_steps(args['then'], names, 'then', MAX_THEN)
    if 'best' in args:
        best = args['best']
        if type(best) is not dict or set(best) != {'path', 'want'} or best['want'] not in ('max', 'min') or not (
                isinstance(best['path'], str) and 1 <= len(best['path']) <= 200):
            raise InputError('best', 'needs path, a number in the full reply, and want: max or min')
    return [{'tool': args['tool'], 'arguments': dict({'base': args['base']}, **({'patch': p} if p else {}))} for p in patches], patches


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


def _one(call, step, ids, where):
    """(reply, id, worked) of one step."""
    try:
        answer = call(step['tool'], _fill(step['arguments'], ids, where + '.arguments'))
    except InputError as refused:
        answer = {'error': {'message': str(refused)}}
    if 'error' in answer:
        return {'ok': False, 'error': answer['error']['message']}, (answer['error'].get('data') or {}).get('base'), False
    text = answer['result']['content'][0]['text']
    try:
        reply = json.loads(text)
    except ValueError:
        reply = {'text': text}
    return reply, reply.get('id') if isinstance(reply, dict) else None, not answer['result'].get('isError')


def run(args, names, call, load=None, clock=time.monotonic):
    """call(tool, arguments) answers one step as a JSON-RPC message; load(id) is a kept entry. Returns the reply object."""
    steps, patches = _steps(args, names)
    if 'best' in args:
        return _search(args, steps, patches, call, load, clock)
    going, started, ids, replies = args.get('keep_going', False), clock(), [], []
    for index, step in enumerate(steps):
        if index and clock() - started > START_LIMIT:
            break
        reply, ident, good = _one(call, step, ids, 'steps[%d]' % index)
        ids.append(ident)
        replies.append(reply)
        if not good and not going:
            break
    out = {'ok': len(replies) == len(steps) and all(not isinstance(r, dict) or r.get('ok') is not False for r in replies), 'steps': replies}
    if len(replies) < len(steps):
        out['not_run'] = len(steps) - len(replies)
    return out


# --- the best of several candidates ------------------------------------------------------------------------------------

def _number(load, ident, path):
    if not ident:
        raise InputError('best.path', 'the last step has no id, so its reply cannot be read')
    value = pick(load(ident).get('reply'), path)
    if type(value) not in (int, float) or not math.isfinite(value):
        raise InputError('best.path', '%s is not a number' % path)
    return value


def _measure(args, ids, call, load, late):
    """(value, error, replies): runs then after the step whose id is in ids, and reads the number."""
    replies = []
    for index, step in enumerate(args.get('then', ())):
        if late():
            return None, 'not measured: out of time', replies
        reply, ident, good = _one(call, step, ids, 'then[%d]' % index)
        if not good:
            return None, 'then[%d]: %s' % (index, reply.get('error') if isinstance(reply, dict) else reply), replies
        ids = ids + [ident]
        replies.append(reply)
    try:
        return _number(load, ids[-1], args['best']['path']), None, replies
    except InputError as refused:
        return None, str(refused), replies


def _base_value(args, call, load, late):
    """What the unchanged base reaches, when it is an earlier reply of the same tool and measuring it takes no Houdini job."""
    if any(step['tool'].endswith('_job') for step in args.get('then', ())):
        return None
    try:
        entry = load(args['base'])
    except InputError:      # an example or a saved name: never run as it is
        return None
    if entry['tool'] != args['tool'] or entry['state'] != 'ok':
        return None
    return _measure(args, [args['base']], call, load, late)[0]


def _search(args, steps, patches, call, load, clock):
    started = clock()

    def late():
        return clock() - started > START_LIMIT
    sign = 1 if args['best']['want'] == 'max' else -1
    before = _base_value(args, call, load, late)
    tried, winner, errors = [], None, []
    for index, step in enumerate(steps):
        if index and late():
            break
        reply, ident, good = _one(call, step, [], 'patches[%d]' % index)
        row = {'n': index + 1}
        if 'grid' in args:
            row['patch'] = patches[index]
        if ident:
            row['id'] = ident
        value, error, replies = _measure(args, [ident], call, load, late) if good else (None, reply.get('error'), [])
        tried.append(row)
        if error is not None or value is None:
            row['error'] = error or 'failed'
            errors.append(row['error'])
            # Nothing else will work either: no jobs left, or the first two fail in the same way.
            if 'job_budget_exhausted' in row['error'] or (len(tried) == 2 and len(set(errors)) == 1 and len(errors) == 2
                                                         and not args.get('keep_going', False)):
                break
            continue
        row['value'] = value
        if winner is None or sign * value > sign * winner[0]['value']:
            winner = row, [reply] + replies
    out = {'ok': winner is not None}
    if winner:
        row, replies = winner
        out['best'] = dict(row, patch=patches[row['n'] - 1])
        if before is not None:
            out['best'].update(delta=_round(row['value'] - before), beats_base=sign * row['value'] > sign * before)
            out['base_value'] = before
        out['best']['replies'] = replies
        tried.remove(row)
    out['others'] = sorted(tried, key=lambda r: (0, -sign * r['value']) if 'value' in r else (1, r['n']))
    left = len(steps) - len(tried) - bool(winner)
    if left:
        out['not_run'] = left
    return out


def _round(value):
    return float('%.6g' % value)
