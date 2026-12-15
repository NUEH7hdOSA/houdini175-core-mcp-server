"""assembly_job variants: which parts (or named primitives of parts) are visible together, with simple rules.

A selector is "part" (the whole part) or "part:Name" (the primitives whose name attribute is Name). A variant shows a
list of selectors; rules then hide selectors, each rule applied once in the listed order: hide when any "when" selector
is visible, unless any "unless" selector is visible (an empty when means always). The parent resolves every variant to
per-part visibility before any worker; the worker builds one hidden /obj object per variant from the parts' final
(skinned, morphed) outputs and checks its primitive count against the part counts. Worker side is Python 2.7.
"""
import re

MAX_VARIANTS = 32
MAX_RULES = 64
MAX_SELECTORS = 64
IDENT = re.compile(r'^[a-z][a-z0-9_]{0,23}\Z')
SELECTOR = re.compile(r'^([a-z][a-z0-9_]{0,23})(?::([A-Za-z][A-Za-z0-9_]{0,47}))?\Z')
TEXT = (str, type(u''))


def _selectors(value, where, parts, allow_empty=False):
    from input_errors import InputError
    if not isinstance(value, list) or len(value) > MAX_SELECTORS or (not value and not allow_empty):
        raise InputError(where, 'needs %s%d selectors "part" or "part:Name"' % ('0-' if allow_empty else '1-', MAX_SELECTORS))
    out = []
    for index, item in enumerate(value):
        match = SELECTOR.match(item) if isinstance(item, TEXT) else None
        if not match or match.group(1) not in parts:
            raise InputError('%s[%d]' % (where, index), 'needs "part" or "part:Name" naming a part id of this request')
        out.append((match.group(1), match.group(2)))
    return out


def validate_variants(variants, rules, part_ids):
    """(variants, rules) checked; InputError names the field."""
    from input_errors import InputError
    if not isinstance(variants, list) or not 1 <= len(variants) <= MAX_VARIANTS:
        raise InputError('variants', 'needs 1 to %d variants' % MAX_VARIANTS)
    seen, out = set(), []
    for index, variant in enumerate(variants):
        here = 'variants[%d]' % index
        if not isinstance(variant, dict) or set(variant) != set(('id', 'show')):
            raise InputError(here, 'a variant takes id and show')
        if not isinstance(variant['id'], TEXT) or not IDENT.match(variant['id']) or variant['id'] in seen:
            raise InputError(here + '.id', 'needs a new lowercase id of 1-24 letters, digits or _')
        seen.add(variant['id'])
        out.append({'id': str(variant['id']), 'show': _selectors(variant['show'], here + '.show', part_ids)})
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise InputError('rules', 'needs at most %d rules' % MAX_RULES)
    checked = []
    for index, rule in enumerate(rules):
        here = 'rules[%d]' % index
        if not isinstance(rule, dict) or 'hide' not in rule or set(rule) - set(('hide', 'when', 'unless')):
            raise InputError(here, 'a rule takes hide and optional when, unless')
        checked.append({'hide': _selectors(rule['hide'], here + '.hide', part_ids),
                        'when': _selectors(rule.get('when', []), here + '.when', part_ids, True),
                        'unless': _selectors(rule.get('unless', []), here + '.unless', part_ids, True)})
    return out, checked


def _visible(state, selector, present=None):
    part, name = selector
    entry = state.get(part)
    if entry is None:
        return False
    mode, names = entry
    if name is None:
        return mode == 'all' or bool(names)
    if mode == 'all':
        return name not in names and (present is None or name in present.get(part, ()))
    return name in names


def _show(state, selector):
    part, name = selector
    entry = state.get(part)
    if name is None:
        state[part] = ('all', set())
    elif entry is None:
        state[part] = ('only', set([name]))
    elif entry[0] == 'all':
        entry[1].discard(name)
    else:
        entry[1].add(name)


def _hide(state, selector):
    part, name = selector
    entry = state.get(part)
    if entry is None:
        return
    if name is None:
        del state[part]
    elif entry[0] == 'all':
        entry[1].add(name)
    else:
        entry[1].discard(name)
        if not entry[1]:
            del state[part]


def resolve(variants, rules, present=None):
    """Per variant: {part: ("all", hidden names) or ("only", shown names)} and the rules that hid something.

    present ({part: names the geometry has}) decides whether "part:Name" counts as visible when the whole part is
    shown; without it (the parent, before any worker) every named primitive is assumed present."""
    out = []
    for variant in variants:
        state = {}
        for selector in variant['show']:
            _show(state, selector)
        fired = []
        for index, rule in enumerate(rules):
            when = not rule['when'] or any(_visible(state, s, present) for s in rule['when'])
            if when and not any(_visible(state, s, present) for s in rule['unless']):
                before = dict((k, (v[0], set(v[1]))) for k, v in state.items())
                for selector in rule['hide']:
                    _hide(state, selector)
                if state != before:
                    fired.append(index)
        out.append({'id': variant['id'], 'parts': dict((k, (v[0], sorted(v[1]))) for k, v in sorted(state.items())),
                    'rules_applied': fired})
    return out


def referenced_names(variants, rules):
    """{part: set of names} every selector names, so the worker can refuse names the geometry does not have."""
    names = {}
    for item in [s for v in variants for s in v['show']] + [s for r in rules for k in ('hide', 'when', 'unless') for s in r[k]]:
        if item[1] is not None:
            names.setdefault(item[0], set()).add(item[1])
    return names


def expected_prims(visibility, counts):
    """Primitive count of a variant from per-part {name: count} (key None: primitives without a listed name)."""
    total = 0
    for part, (mode, names) in visibility.items():
        per = counts[part]
        if mode == 'all':
            total += sum(per.values()) - sum(per.get(n, 0) for n in names)
        else:
            total += sum(per.get(n, 0) for n in names)
    return total


def build_variant(hou, variant, outputs):
    """Worker: hidden /obj/variant_<id> merging each visible part's final output, blasted to its visible names."""
    obj = hou.node('/obj').createNode('geo', 'variant_' + variant['id'], run_init_scripts=False)
    merge = obj.createNode('merge', 'variant')
    for index, (part, (mode, names)) in enumerate(sorted(variant['parts'].items())):
        fetch = obj.createNode('object_merge', 'from_' + part)
        fetch.parm('objpath1').set(outputs[part].path())
        fetch.parm('xformtype').set(1)
        last = fetch
        if names or mode == 'only':
            keep = obj.createNode('blast', 'names_' + part)
            keep.setFirstInput(fetch)
            keep.parm('group').set(' '.join('@name=%s' % n for n in names))
            keep.parm('grouptype').set('prims')
            keep.parm('negate').set(1 if mode == 'only' else 0)
            last = keep
        merge.setInput(index, last)
    merge.setDisplayFlag(True)
    merge.setRenderFlag(True)
    obj.setDisplayFlag(False)
    return obj, merge
