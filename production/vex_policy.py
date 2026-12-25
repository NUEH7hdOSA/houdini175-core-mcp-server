"""Literal VEX snippets for the vex_wrangle SOPs (Python 2.7 and 3, no Houdini imports).

The user approves every snippet before cook (or turns on auto-approval when starting the server).
These rules only remove the paths a snippet could use to leave VEX:
- backticks and $ trigger HScript expansion in Houdini string parameters (HScript can run commands);
- #include/#pragma read other files or change the compiler; only two standard headers are allowed;
- pcwrite writes point-cloud files;
- string literals that look like file paths or node paths (/, \\, :) are refused.
"""
import hashlib
import re

try:
    STRING = (basestring,)  # noqa: F821 (Python 2.7 worker)
except NameError:
    STRING = (str,)

MAX_CHARS = 4000
MAX_TOTAL_CHARS = 8000
MAX_VEX_NODES = 4
INCLUDES = ('math.h', 'voplib.h')
FORBIDDEN_CALLS = ('pcwrite',)
_CHARS = re.compile(r'^[\x20-\x7e\t\n]*\Z')
_DIRECTIVE = re.compile(r'^\s*#\s*(\w+)(.*)$')
_STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"')
_COMMENT = re.compile(r'//[^\n]*|/\*.*?\*/', re.S)


def check_vex(code):
    if not isinstance(code, STRING) or not 1 <= len(code) <= MAX_CHARS:
        raise ValueError('VEX code must be 1-%d characters' % MAX_CHARS)
    if not _CHARS.match(code):
        raise ValueError('VEX code must be plain ASCII text')
    if '`' in code or '$' in code:
        raise ValueError('VEX code may not contain ` or $ (Houdini would expand them as HScript)')
    plain = _COMMENT.sub(' ', code)
    for line in plain.split('\n'):
        match = _DIRECTIVE.match(line)
        if not match:
            continue
        name, rest = match.group(1), match.group(2).strip()
        if name == 'include':
            if rest not in ['<%s>' % header for header in INCLUDES]:
                raise ValueError('VEX may only include ' + ', '.join('<%s>' % h for h in INCLUDES))
        elif name not in ('define', 'undef', 'if', 'ifdef', 'ifndef', 'elif', 'else', 'endif'):
            raise ValueError('VEX directive not allowed: #' + name)
    for literal in _STRING.findall(plain):
        if re.search(r'[/\\:]', literal[1:-1]):
            raise ValueError('VEX strings may not contain / \\ or : (no file or node paths)')
    without_strings = _STRING.sub('""', plain)
    for name in FORBIDDEN_CALLS:
        if re.search(r'\b%s\b' % name, without_strings):
            raise ValueError('VEX function not allowed: ' + name)
    return str(code)


VEX_KINDS = ('vex_wrangle', 'vex_wrangle2', 'group_expression')


def vex_nodes(graph):
    return [node for node in graph['nodes'] if node['type'] in VEX_KINDS]


def _over(params):
    # Wrangles run over run_over; a group_expression picks elements of its element class.
    return params['run_over'] if 'run_over' in params else params['element']


def check_vex_totals(graph):
    nodes = vex_nodes(graph)
    if len(nodes) > MAX_VEX_NODES:
        raise ValueError('At most %d VEX nodes per job' % MAX_VEX_NODES)
    if sum(len(node['params']['code']) for node in nodes) > MAX_TOTAL_CHARS:
        raise ValueError('At most %d VEX characters per job' % MAX_TOTAL_CHARS)


def vex_digest(graph):
    """SHA-256 over every VEX node's id, run_over (element), max_points and code, in graph order."""
    digest = hashlib.sha256()
    for node in vex_nodes(graph):
        params = node['params']
        for part in (node['id'], _over(params), str(params.get('max_points', '')), params['code']):
            data = part.encode('utf-8')
            digest.update(str(len(data)).encode('ascii') + b':' + data)
    return digest.hexdigest()


def approval_message(graph):
    parts = ['The AI asks to run its own VEX code in a new isolated Houdini 17.5 job.',
             'Approve only if you have read the code. VEX can change, add and delete geometry, read',
             'attributes and other nodes in the job, and a bad loop can use a lot of memory until the',
             'job is stopped after its time limit. File paths, HScript and pcwrite are already refused.', '']
    for node in vex_nodes(graph):
        params = node['params']
        if node['type'] == 'group_expression':
            parts.append('--- node %s: group expression over each %s ---' % (node['id'], params['element']))
        else:
            parts.append('--- node %s: runs over %s, at most %d points ---' % (node['id'], params['run_over'], params['max_points']))
        parts.append(params['code'])
        parts.append('')
    parts.append('SHA-256 of the VEX above: ' + vex_digest(graph))
    return '\n'.join(parts)
