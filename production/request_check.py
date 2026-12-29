"""Where a refused request departs from the schema: every place at once, with what is allowed and the nearest name.

The validators decide what runs and stop at the first problem, some of them without saying where.  This check only
explains: it walks the same request along the tool's input schema and lists the fields that do not fit, so a client can
correct them in one patch.  Python 3 (parent).
"""
import difflib
import re

MOST = 6
NAMES = 24


def _shown(value):
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + '...'


def _near(word, words):
    found = difflib.get_close_matches(str(word), [str(w) for w in words], 3, .5)
    return '; did you mean ' + ' or '.join(found) if found else ''


def _choices(words, word):
    words = [str(w) for w in words]
    if len(words) <= NAMES:
        return ', '.join(words) + _near(word, words)
    return '%d names%s' % (len(words), _near(word, words) or '; see tool_help')


def _is(kind, value):
    return {'object': isinstance(value, dict), 'array': isinstance(value, list), 'string': isinstance(value, str),
            'boolean': isinstance(value, bool), 'null': value is None, 'integer': type(value) is int,
            'number': type(value) in (int, float)}.get(kind, True)


WORDS = {'object': 'an object', 'array': 'a list', 'string': 'text', 'boolean': 'true or false', 'null': 'null', 'integer': 'a whole number', 'number': 'a number'}


def _range(schema):
    low, high = schema.get('minimum'), schema.get('maximum')
    return ('' if low is None and high is None else ' from %s to %s' % (low, high) if None not in (low, high)
            else ' of at least %s' % low if high is None else ' of at most %s' % high)


def _alternatives(value, schema, path, found):
    """oneOf: the alternative with the type the value names, else no complaint when one fits."""
    from tool_texts import node_types
    options = schema.get('oneOf') or schema['anyOf']
    types = node_types({'oneOf': options})
    if types and isinstance(value, dict):
        kind = value.get('type')
        if kind not in types:
            found.append((path + '.type', 'no type %s: %s' % (_shown(kind), _choices(types, kind))))
        else:
            _walk(value, types[kind], path, found)
        return
    tries = []
    for option in options:
        inner = []
        _walk(value, option, path, inner)
        if not inner:
            return
        tries.append(inner)
    found += min(tries, key=len)


def _walk(value, schema, path, found):
    if len(found) >= MOST or not isinstance(schema, dict):
        return
    if 'oneOf' in schema or 'anyOf' in schema:
        return _alternatives(value, schema, path, found)
    kinds = schema.get('type')
    kinds = kinds if isinstance(kinds, list) else [kinds] if kinds else []
    if kinds and not any(_is(k, value) for k in kinds):
        found.append((path, 'needs %s%s, got %s' % (' or '.join(WORDS.get(k, k) for k in kinds), _range(schema), _shown(value))))
    elif 'enum' in schema and value not in schema['enum']:
        found.append((path, 'needs one of %s; got %s' % (_choices(schema['enum'], value), _shown(value))))
    elif 'const' in schema and value != schema['const']:
        found.append((path, 'needs %s' % _shown(schema['const'])))
    elif type(value) in (int, float):
        if not schema.get('minimum', value) <= value <= schema.get('maximum', value):
            found.append((path, 'needs a value%s, got %s' % (_range(schema), _shown(value))))
    elif isinstance(value, str):
        if len(value) > schema.get('maxLength', len(value)) or len(value) < schema.get('minLength', 0):
            found.append((path, 'needs %s to %s characters, got %d' % (schema.get('minLength', 0), schema.get('maxLength', 'any number of'), len(value))))
        elif 'pattern' in schema and not re.search(schema['pattern'], value):
            found.append((path, 'needs text matching %s, got %s' % (schema['pattern'], _shown(value))))
    elif isinstance(value, list):
        low, high = schema.get('minItems', 0), schema.get('maxItems', len(value))
        if not low <= len(value) <= high:
            found.append((path, 'needs %s, got %d' % ('%d values' % low if low == high else '%d to %s entries' % (low, schema.get('maxItems', 'any number of')), len(value))))
        for index, item in enumerate(value):
            _walk(item, schema.get('items'), '%s[%d]' % (path, index), found)
    elif isinstance(value, dict):
        fields = schema.get('properties') or {}
        more = schema.get('additionalProperties')
        for name in value:
            here = (path + '.' if path else '') + str(name)
            if name in fields:
                _walk(value[name], fields[name], here, found)
            elif more is False:
                found.append((here, 'no field %s here: %s' % (name, _choices(fields, name) or 'none')))
            elif isinstance(more, dict):
                _walk(value[name], more, here, found)
        missing = [name for name in schema.get('required') or () if name not in value]
        if missing:
            found.append((path, 'needs ' + ', '.join(missing)))


def problems(value, schema):
    """[(path, reason)], at most MOST."""
    found = []
    _walk(value, schema, '', found)
    return found[:MOST]
