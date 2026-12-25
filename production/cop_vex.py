"""The textures nodes that Houdini 17.5 has no single standard COP2 for: height to normal, channel packing, and the
patterns, masks and blends of cop_patterns.

Each becomes one VOP COP2 (Filter, or Generator for a pattern) holding exactly a global, an output and a snippet VOP.  The snippet is the fixed
VEX below with validated literals filled in, never client text.  Python 2.7 and 3; build and check need hython.
"""
import cop_patterns
from sop_catalog import ENUM, FLOAT, TOGGLE
from vop_graph import vop_links

SOURCES = ('lum', 'red', 'green', 'blue', 'alpha')
LUM = (.2126, .7152, .0722)  # Rec. 709; a grey image keeps its value
PACK_INPUTS = 4
PACK_TOKENS = tuple('%d.%s' % (i, s) for i in range(PACK_INPUTS) for s in SOURCES) + ('zero', 'one')
PACK_CHANNELS = ('red', 'green', 'blue', 'alpha')
GLOBALS = ('IX', 'IY', 'XRES', 'YRES', 'R', 'G', 'B', 'A')
WRITTEN = ('R', 'G', 'B', 'A')
# maskinput off: otherwise 17.5 treats input 3 as a mask and blends the result with input 0.
_CONTROLS = [('maskinput', 'menu', 'off')]

ENTRIES = {
    'cop_height_to_normal': {
        'op': 'vopcop2filter', 'inputs': 1,
        'params': {'source': ENUM(SOURCES, 'lum'), 'method': ENUM(('sobel', 'central'), 'sobel'), 'height_scale': FLOAT(0, 10, .05),
                   'wrap': ENUM(('repeat', 'clamp'), 'repeat'), 'flip_green': TOGGLE(0)},
        'controls': _CONTROLS,
        'description': 'Tangent-space normal map of a height image, normalized and encoded 0.5 + 0.5 n (flat = 0.5, 0.5, 1; alpha 1). '
                       'height_scale is the height of value 1 as a fraction of the image width, so the slope does not '
                       'depend on resolution (a per-pixel strength s equals s / resolution). source is the height channel. '
                       'wrap repeat reads across the border (tileable height; one that does not tile, such as '
                       'plain cop_noise, gets a line along the border), clamp repeats the border pixel. Green is +V '
                       '(OpenGL, glTF); flip_green 1 gives -V (DirectX). An output of this node is written linear by default.'},
    'cop_channel_pack': {
        'op': 'vopcop2filter', 'inputs': PACK_INPUTS, 'min_inputs': 1,
        'params': {'red': ENUM(PACK_TOKENS, '0.lum'), 'green': ENUM(PACK_TOKENS, '1.lum'), 'blue': ENUM(PACK_TOKENS, '2.lum'),
                   'alpha': ENUM(PACK_TOKENS, 'one')},
        'controls': _CONTROLS,
        'description': 'Packs channels of 1-4 images into one RGBA image. red, green, blue and alpha each take '
                       '"<input>.<lum|red|green|blue|alpha>", "zero" or "one". The defaults pack ORM: occlusion on input 0, '
                       'roughness on input 1, metallic on input 2, alpha one (with no metallic image: blue "zero" and two '
                       'inputs). Connect inputs in order from 0; every connected input must be used. An output of this node '
                       'is written linear by default.'},
}


for _entry in ENTRIES.values():
    _entry['data'] = True
ENTRIES.update(cop_patterns.ENTRIES)


def is_vex(kind):
    return kind in ENTRIES


def is_data(kind):
    """Holds values rather than colours, so its PNG is written linear unless asked otherwise."""
    return kind in ENTRIES and ENTRIES[kind]['data']


def check_inputs(node, connected):
    """cop_channel_pack: inputs contiguous from 0, and exactly those the channels read.  Others: cop_patterns.check_node."""
    if node['type'] != 'cop_channel_pack':
        return cop_patterns.check_node(node, connected)
    used = set(int(node['params'][c][0]) for c in PACK_CHANNELS if '.' in node['params'][c])
    if set(connected) != used or used != set(range(len(used))) or not used:
        raise ValueError('cop_channel_pack %s: its channels read inputs %s but inputs %s are connected; connect 1-4 inputs '
                         'in order from 0 and read each of them (unused channels take "zero" or "one")'
                         % (node['id'], sorted(used), sorted(connected)))


def _read(index, source, u, v):
    """VEX expression for one pixel of an input (frame 1; a missing alpha plane reads as 1)."""
    def plane(name, component):
        return 'cinput(%d, iplaneindex(%d, "%s"), 0, %d, %s, %s, 1)' % (index, index, name, component, u, v)
    if source == 'alpha':
        return '(iplaneindex(%d, "A") < 0 ? 1.0 : %s)' % (index, plane('A', 0))
    if source == 'lum':
        return '(' + ' + '.join('%r * %s' % (w, plane('C', i)) for i, w in enumerate(LUM)) + ')'
    return plane('C', SOURCES.index(source) - 1)


def snippet(node, connected=()):
    """The VEX of one node; connected lists its connected inputs."""
    if node['type'] in cop_patterns.ENTRIES:
        return cop_patterns.snippet(node, connected)
    params = node['params']
    if node['type'] == 'cop_channel_pack':
        lines = []
        for name, channel in zip(WRITTEN, PACK_CHANNELS):
            token = params[channel]
            value = {'zero': '0.0', 'one': '1.0'}.get(token) or _read(int(token[0]), token[2:], 'int(IX)', 'int(IY)')
            lines.append('float pack%s = %s;' % (name, value))
        return '\n'.join(lines + ['%s = pack%s;' % (n, n) for n in WRITTEN])
    edge = '(int({0}) + {1} + int({2})) % int({2})' if params['wrap'] == 'repeat' else 'clamp(int({0}) + {1}, 0, int({2}) - 1)'
    # VEX gives a mixed int/float product the type of its left operand, so every factor here is a float.
    weight = '(2.0 - abs(dv)) * 0.125', '(2.0 - abs(du)) * 0.125'
    if params['method'] == 'central':
        weight = '(dv == 0 ? 0.5 : 0.0)', '(du == 0 ? 0.5 : 0.0)'
    return '\n'.join([
        'float slopeu = 0, slopev = 0;',
        'for (int dv = -1; dv <= 1; dv++) {',
        '    for (int du = -1; du <= 1; du++) {',
        '        int pu = %s;' % edge.format('IX', 'du', 'XRES'),
        '        int pv = %s;' % edge.format('IY', 'dv', 'YRES'),
        '        float h = %s;' % _read(0, params['source'], 'pu', 'pv'),
        '        slopeu += float(du) * %s * h;' % weight[0],
        '        slopev += float(dv) * %s * h;' % weight[1],
        '    }',
        '}',
        'vector n = set(-slopeu * XRES * %r, %sslopev * YRES * %r, 1.0);'
        % (params['height_scale'], '' if params['flip_green'] else '-', params['height_scale']),
        'n = normalize(n);', 'R = 0.5 + 0.5 * n.x;', 'G = 0.5 + 0.5 * n.y;', 'B = 0.5 + 0.5 * n.z;', 'A = 1.0;'])


def build(cop, node, connected=()):
    made = dict((k, cop.createNode(k, k + '_vop', run_init_scripts=False)) for k in ('global', 'output', 'snippet'))
    names = list(made['global'].outputNames())
    for slot, name in enumerate(GLOBALS):
        made['snippet'].setInput(slot, made['global'], names.index(name))
    made['snippet'].parm('code').set(snippet(node, connected))
    targets, sources = list(made['output'].inputNames()), list(made['snippet'].outputNames())
    for name in WRITTEN:
        made['output'].setInput(targets.index(name), made['snippet'], sources.index('out' + name))


def check(cop, node, connected=()):
    """After reopening: the same three VOPs, code and wiring."""
    if dict((c.name(), c.type().name()) for c in cop.children()) != dict((k + '_vop', k) for k in ('global', 'output', 'snippet')):
        raise ValueError('Saved texture VOPs changed: ' + node['id'])
    code = cop.node('snippet_vop').parm('code')
    if code.keyframes() or code.unexpandedString() != snippet(node, connected):
        raise ValueError('Saved texture VEX changed: ' + node['id'])
    wanted = set(('global_vop', n, 'snippet_vop', n) for n in GLOBALS)
    wanted.update(('snippet_vop', 'out' + n, 'output_vop', n) for n in WRITTEN)
    if vop_links(cop) != wanted:
        raise ValueError('Saved texture VOP wiring changed: ' + node['id'])


def require_cooked(cop, node_id):
    errors = cop.errors()
    if errors:
        raise ValueError('Texture node %s failed to compile or cook: %s' % (node_id, ' | '.join(' '.join(e.split()) for e in errors)[:800]))
