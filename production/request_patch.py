"""Changing an earlier request instead of sending it again: base, patch and references (no Houdini, no files).

A patch is {"path": value}.  A path has names split by dots; [n] or a number picks a list item by position, another name
picks the item whose id or name it is ("a>b" the connection from a to b).  The first name may also be the id or name of
an item of any top-level list, and a name that a node itself does not have means its params, so
{"wing.size": [1, 1, 1]} is nodes[...id wing].params.size.
A path may end in * (multiply), + (add to a number, append to a list) or = (replace an object instead of merging into it).
null removes the field or item; removing a node also removes its connections.
Python 3 (parent).
"""
import copy
import re

from input_errors import InputError

NAMES = ('id', 'name', 'view')
STEP = re.compile(r'\[(\d+)\]|([^.\[\]]+)')
MAX_CHANGES = 256


def steps(path):
    """['nodes', 3, 'params'] for nodes[3].params."""
    out, at = [], 0
    while at < len(path):
        if path[at] == '.' and out and at + 1 < len(path):
            at += 1
        found = STEP.match(path, at)
        if not found:
            raise InputError('patch', 'cannot read the path %s: names split by dots, [n] for a position' % path[:80])
        out.append(int(found.group(1)) if found.group(1) is not None else found.group(2))
        at = found.end()
        if at < len(path) and path[at] not in '.[':
            raise InputError('patch', 'cannot read the path %s' % path[:80])
    if not out:
        raise InputError('patch', 'a path is empty')
    return out


def _is_named(item, name):
    if not isinstance(item, dict):
        return False
    return any(item.get(key) == name for key in NAMES) or ('src' in item and '%s>%s' % (item['src'], item.get('dst')) == name)


def _find(items, step, where):
    if isinstance(step, int):
        if not 0 <= step < len(items):
            raise InputError(where, 'has no item %d; it has %d' % (step, len(items)))
        return step
    hits = [index for index, item in enumerate(items) if _is_named(item, step)]
    if len(hits) == 1:
        return hits[0]
    if not hits and step.isdigit():
        return _find(items, int(step), where)
    named = [next((str(item[key]) for key in NAMES if key in item), None) for item in items if isinstance(item, dict)]
    raise InputError(where, '%s item named %s%s' % ('more than one' if hits else 'no', step, '' if hits else '; it has ' + (
        ', '.join(n for n in named if n)[:300] or 'no named items')))


def _enter(here, step, where):
    """(container, key) of one step below here."""
    if isinstance(here, list):
        return here, _find(here, step, where)
    if not isinstance(here, dict):
        raise InputError(where, 'is a plain value, so it has no %s' % step)
    if step not in here and isinstance(here.get('params'), dict) and 'type' in here:
        here = here['params']
    return here, str(step)


def _start(request, path, fields, where):
    """The first step: a field of the request, else the one item with that id or name in its top-level lists."""
    first = path[0]
    lists = [key for key, value in request.items() if isinstance(value, list) and isinstance(first, str)
             and any(_is_named(item, first) for item in value)]
    if first in request or first in fields:
        if lists:
            raise InputError(where, '%s is both a field and an item of %s: write %s.%s' % (first, lists[0], lists[0], first))
        return path
    if len(lists) == 1:
        return [lists[0]] + path
    if lists:
        raise InputError(where, '%s is an item of %s: write the list first' % (first, ' and '.join(lists)))
    names = [str(item[key]) for value in request.values() if isinstance(value, list) for item in value if isinstance(item, dict)
             for key in NAMES if key in item]
    raise InputError(where, 'no field or item named %s; fields: %s; items: %s' % (
        first, ', '.join(sorted(set(request) | set(fields)))[:300], ', '.join(names)[:300] or 'none'))


def _scaled(old, by, where):
    if isinstance(old, list):
        parts = by if isinstance(by, list) else [by] * len(old)
        if len(parts) != len(old):
            raise InputError(where, 'needs one factor, or %d of them' % len(old))
        return [_scaled(a, b, where) for a, b in zip(old, parts)]
    if type(old) not in (int, float) or type(by) not in (int, float):
        raise InputError(where, '* needs a number to multiply')
    value = float('%.12g' % (old * by))
    return int(value) if value == int(value) and type(old) is int else value


def _remove(request, box, key, where):
    gone = box.pop(key)
    if isinstance(box, list) and isinstance(gone, dict) and 'id' in gone:
        for owner in [request] + [v for v in request.values() if isinstance(v, dict)]:
            if owner.get('nodes') is box and isinstance(owner.get('connections'), list):
                owner['connections'][:] = [c for c in owner['connections'] if not (
                    isinstance(c, dict) and gone['id'] in (c.get('src'), c.get('dst')))]


def _put(request, box, key, value, how, where, default):
    exists = key < len(box) if isinstance(box, list) else key in box
    if value is None and how == '':
        if not exists:
            raise InputError(where, 'is not there, so it cannot be removed')
        return _remove(request, box, key, where)
    if how in '*+' and how:
        old = box[key] if exists else default(box, key, request)
        if how == '+' and (isinstance(old, list) or old is None) and not (
                isinstance(old, list) and old and type(old[0]) in (int, float) and type(value) in (int, float)):
            box[key] = (old or []) + (value if isinstance(value, list) else [value])
        elif old is None:
            raise InputError(where, 'is not set in the base request, so there is nothing to change; give the value itself')
        elif how == '+':
            if type(old) not in (int, float) or type(value) not in (int, float):
                raise InputError(where, '+ needs a list to append to, or two numbers')
            box[key] = float('%.12g' % (old + value)) if isinstance(old + value, float) else old + value
        else:
            box[key] = _scaled(old, value, where)
        return None
    if how == '' and exists and isinstance(box[key], (dict, list)) and isinstance(value, dict):     # in a list by id or name
        for name, inner in value.items():
            _change(request, box[key], name, inner, where, default)
        return None
    box[key] = value
    return None


def _split(name):
    return (name[:-1], name[-1]) if name[-1:] in ('*', '+', '=') else (name, '')


def _change(request, here, name, value, where, default):
    """One name of a nested object value: merged into what is there."""
    name, how = _split(name)
    where = where + '.' + name
    box, key = _enter(here, name, where)
    _put(request, box, key, value, how, where, default)


def apply(request, patch, fields=(), default=lambda box, key, request: None):
    """A copy of request with the patch applied; fields are the names the tool knows at the top level."""
    if type(patch) is not dict or not patch or len(patch) > MAX_CHANGES:
        raise InputError('patch', 'needs an object of 1 to %d changes, path to value' % MAX_CHANGES)
    out = copy.deepcopy(request)
    for text, value in patch.items():
        bare, how = _split(text)
        where = 'patch.' + bare
        path = _start(out, steps(bare), fields, where)
        here = out
        for step in path[:-1]:
            box, key = _enter(here, step, where)
            if isinstance(box, dict) and key not in box:
                if value is None:
                    raise InputError(where, 'is not there, so it cannot be removed')
                box[key] = {}
            here = box[key]
        box, key = _enter(here, path[-1], where)
        _put(out, box, key, copy.deepcopy(value), how, where, default)
    return out


def pick(value, path):
    """The part of a reply at a path (same rules as a patch path)."""
    here = value
    for step in steps(path):
        if isinstance(here, list):
            here = here[_find(here, step, 'path')]
        elif isinstance(here, dict) and step in here:
            here = here[step]
        else:
            raise InputError('path', 'nothing at %s; here: %s' % (
                step, ', '.join(map(str, here))[:400] if isinstance(here, dict) else 'a plain value'))
    return here
