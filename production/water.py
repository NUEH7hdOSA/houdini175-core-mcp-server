"""water_job: light that waves throw on the floor of clear water (caustics), drops that hang, neck and fall, and sticky threads.

Parent (Python 3): validate -> the worker -> finish (checks the worker's files, writes the .glb of a drop and the page).
Worker (Python 2.7): simulate.  light uses water_light.py (numpy) and puts the same waves into the HIP; drip and thread run the fixed
VEX of water_vex.py and read the mesh back at every frame.
"""
import hashlib
import json
import math
import os
import re
import struct

REPORT, RECORD, HIP = 'water.json', 'WATER.json', 'water.hip'
SOLVE_SECONDS = 200.
KINDS = ('light', 'drip', 'thread')
MAX_FRAMES, MAX_SOLVED = 240, 1200          # frames given back; frames solved to reach a steady rhythm
MAX_PIXELS = 1024 * 1024 * 48               # size x size x frames of light
WORK = 60000000                             # slices x steps before the VEX gives up
MESH_POINTS = 6000
NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9 _-]{0,63}\Z')

LIQUID_KEYS = ('density', 'viscosity', 'tension', 'stretch', 'relaxation', 'breaks_at')
# kg/m3, Pa s, N/m, share of the viscosity that comes from long molecules, s, share of the outlet's radius at which a thread breaks
LIQUIDS = {
    'water': (993., .00068, .07, 0., 0., .03),
    'blood': (1055., .004, .058, 0., 0., .03),
    'oil': (920., .08, .032, 0., 0., .05),
    'syrup': (1300., .8, .06, 0., 0., .08),
    'honey': (1400., 6., .06, 0., 0., .05),
    'saliva': (1005., .12, .058, .83, .04, .06),
    'slime': (1050., 8., .05, .5, .1, .04),
}
LIMITS = {'density': (300., 5000.), 'viscosity': (.0002, 50.), 'tension': (.005, .6), 'stretch': (0., .95), 'relaxation': (0., 2.), 'breaks_at': (.02, .2)}
FIELDS = {      # low, high, default (None: worked out), whole number
    'light': {'tile': (.1, 100., 2., 0), 'depth': (.02, 50., 1., 0), 'strength': (.005, .3, .12, 0), 'sun_height': (15., 90., 68., 0), 'sun_turn': (-360., 360., 30., 0),
              'seconds': (1., 12., 3., 0), 'fps': (8, 60, 24, 1), 'size': (64, 1024, 256, 1), 'seed': (0, 65535, 7, 1)},
    'drip': {'outlet': (.0005, .03, .002, 0), 'every': (.05, 20., None, 0), 'flow': (1e-10, 1e-4, None, 0), 'fall': (.02, 1., .3, 0), 'seconds': (.5, 40., None, 0),
             'fps': (12, 60, 60, 1), 'rings': (40, 200, 72, 1), 'sides': (6, 32, 16, 1), 'gravity': (.5, 30., 9.81, 0)},
    'thread': {'upper': (.0005, .03, .004, 0), 'lower': (.0005, .03, None, 0), 'start': (.0005, .1, None, 0), 'end': (.002, .5, .08, 0), 'pull': (.05, 10., .9, 0),
               'seconds': (.2, 10., None, 0), 'fps': (12, 60, 60, 1), 'rings': (40, 200, 72, 1), 'sides': (6, 32, 16, 1), 'gravity': (.5, 30., 9.81, 0)},
}
SIZES = (64, 128, 256, 512, 1024)


# ---- request ---------------------------------------------------------------------------------------------------------

def _refused(where, reason):
    from input_errors import InputError
    return InputError(where, reason)


def _number(value, low, high, where, whole=False):
    if type(value) not in ((int,) if whole else (int, float)) or value != value or not low <= value <= high:
        raise _refused(where, 'needs a %snumber from %g to %g' % ('whole ' if whole else '', low, high))
    return value if whole else float(value)


def _liquid(value, where):
    if isinstance(value, str) and value in LIQUIDS:
        return dict(zip(LIQUID_KEYS, LIQUIDS[value]))
    if not isinstance(value, dict) or set(value) - set(LIQUID_KEYS) - {'like'} or value.get('like', 'water') not in LIQUIDS:
        raise _refused(where, 'needs one of %s, or {"like": one of them, and changed values of %s}' % (', '.join(sorted(LIQUIDS)), ', '.join(LIQUID_KEYS)))
    out = dict(zip(LIQUID_KEYS, LIQUIDS[value.get('like', 'water')]))
    for key in LIQUID_KEYS:
        if key in value:
            out[key] = _number(value[key], LIMITS[key][0], LIMITS[key][1], where + '.' + key)
    return out


def validate(args):
    """The checked request with every value filled in: {kind, name, <values>}."""
    if not isinstance(args, dict) or set(args) - set(KINDS) - {'name', 'open'} or sum(k in args for k in KINDS) != 1:
        raise _refused('', 'water_job takes exactly one of light, drip or thread, and optional name and open')
    kind = next(k for k in KINDS if k in args)
    asked, fields = args[kind], FIELDS[kind]
    extra = {'normals'} if kind == 'light' else {'liquid'}
    if not isinstance(asked, dict) or set(asked) - set(fields) - extra:
        raise _refused(kind, 'takes ' + ', '.join(sorted(set(fields) | extra)))
    if not isinstance(args.get('name', 'water'), str) or not NAME.match(args.get('name', 'water')):
        raise _refused('name', 'needs 1 to 64 letters, digits, spaces, _ or -')
    if type(args.get('open', True)) is not bool:
        raise _refused('open', 'needs true or false')
    spec = {'kind': kind, 'name': args.get('name', 'water')}
    for key, (low, high, default, whole) in fields.items():
        spec[key] = _number(asked[key], low, high, '%s.%s' % (kind, key), bool(whole)) if key in asked else default
    return (_light if kind == 'light' else _drop)(spec, asked)


def _light(spec, asked):
    if spec['size'] not in SIZES:
        raise _refused('light.size', 'needs one of ' + ', '.join(map(str, SIZES)))
    if type(asked.get('normals', True)) is not bool:
        raise _refused('light.normals', 'needs true or false')
    spec['normals'] = asked.get('normals', True)
    spec['frames'] = int(round(spec['seconds'] * spec['fps']))
    if spec['frames'] > MAX_FRAMES or spec['frames'] * spec['size'] ** 2 > MAX_PIXELS:
        raise _refused('light.seconds', '%d frames of %d pixels are too many: at most %d frames, and %d at this size'
                       % (spec['frames'], spec['size'], MAX_FRAMES, min(MAX_FRAMES, MAX_PIXELS // spec['size'] ** 2)))
    return spec


def _drop(spec, asked):
    kind = spec['kind']
    spec['liquid'] = liquid = _liquid(asked.get('liquid', 'water' if kind == 'drip' else 'slime'), kind + '.liquid')
    if (spec['rings'] * spec['sides']) > MESH_POINTS:
        raise _refused(kind + '.rings', 'rings x sides must stay within %d points' % MESH_POINTS)
    if kind == 'drip':
        if 'every' in asked and 'flow' in asked:
            raise _refused('drip.flow', 'give every (seconds from drop to drop) or flow (m3 per second), not both')
        drop = 2 * math.pi * spec['outlet'] * liquid['tension'] * .68 / (liquid['density'] * spec['gravity'])        # the weight that surface tension holds
        if spec['flow'] is None:
            spec['every'] = spec['every'] or 1.5
            spec['flow'] = drop / spec['every']
        else:
            spec['every'] = drop / spec['flow']
        jet = 2 * liquid['density'] * spec['flow'] ** 2 / (math.pi ** 2 * liquid['tension'] * spec['outlet'] ** 3)
        if jet > 3:
            raise _refused('drip.' + ('flow' if 'flow' in asked else 'every'), 'so much liquid leaves the outlet as a jet, which this does not compute: less flow or a wider outlet')
        if spec['outlet'] > 3.8 * math.sqrt(liquid['tension'] / (liquid['density'] * spec['gravity'])):
            raise _refused('drip.outlet', 'no drop hangs from an edge this wide: at most %.4f m for this liquid' % (3.8 * math.sqrt(liquid['tension'] / (liquid['density'] * spec['gravity']))))
        if spec['seconds'] is None:
            spec['seconds'] = min(40., max(2., 3.6 * spec['every'] + .5))
    else:
        spec['lower'] = spec['lower'] or spec['upper']
        spec['start'] = spec['start'] or 1.5 * min(spec['upper'], spec['lower'])
        if spec['end'] <= spec['start']:
            raise _refused('thread.end', 'needs more than start (%g m)' % spec['start'])
        spec['seconds'] = spec['seconds'] or spec['pull'] + 1.
    spec['solved'] = int(round(spec['seconds'] * spec['fps']))
    most = MAX_SOLVED if kind == 'drip' else MAX_FRAMES
    if spec['solved'] > most:
        raise _refused(kind + '.seconds', '%d frames are too many (at most %d): fewer seconds%s or a lower fps' % (spec['solved'], most, ', a smaller every' if kind == 'drip' else ''))
    return spec


def tool_schema():
    def fields(kind, texts):
        out = {}
        for key, (low, high, default, whole) in FIELDS[kind].items():
            out[key] = {'type': 'integer' if whole else 'number', 'minimum': low, 'maximum': high, 'description': texts[key]}
            if default is not None:
                out[key]['default'] = default
        return out
    liquid = {'description': 'a name, or {"like": name, and changed values}: density kg/m3, viscosity Pa s, tension N/m, stretch 0 to .95 (share of the viscosity that comes from long '
                             'molecules: how stringy it is), relaxation s (how long they stay stretched), breaks_at (radius at which a thread breaks, as a share of the outlet)',
              'oneOf': [{'enum': sorted(LIQUIDS)},
                        {'type': 'object', 'additionalProperties': False,
                         'properties': dict({'like': {'enum': sorted(LIQUIDS)}}, **dict((k, {'type': 'number', 'minimum': v[0], 'maximum': v[1]}) for k, v in LIMITS.items()))}]}
    same = {'fps': 'frames per second of the animation', 'rings': 'points of the mesh from top to bottom', 'sides': 'points around it', 'gravity': 'm/s2; less looks like slow motion of a large drop'}
    light = fields('light', {
        'tile': 'm of floor the picture covers; it repeats without a seam', 'depth': 'm of water over the floor', 'strength': 'usual slope of the waves: .06 calm, .12 lively, .2 rough. '
        'The net is sharpest near strength x depth / tile = .06; far above it the lines cross and dissolve', 'sun_height': 'degrees above the horizon', 'sun_turn': 'degrees from +x towards +z',
        'seconds': 'length of the loop', 'fps': 'frames per second', 'size': 'pixels: 64, 128, 256, 512 or 1024', 'seed': 'another number gives other waves'})
    light['normals'] = {'type': 'boolean', 'default': True, 'description': 'also the normal maps of the water surface that throws this light, in step with it'}
    drip = dict(fields('drip', dict(same, outlet='radius in m of the edge the liquid hangs from', every='rough seconds from drop to drop (default 1.5); or flow', flow='m3 per second',
                                    fall='m from the outlet to where the liquid disappears (the floor)', seconds='time to compute; the default finds a steady rhythm')), liquid=liquid)
    thread = dict(fields('thread', dict(same, upper='radius in m on the upper surface', lower='radius on the lower surface (default as upper)', start='m between the surfaces at first',
                                        end='m between them after the pull', pull='seconds of the pull, with a soft start and end', seconds='length of the animation (default pull + 1)')), liquid=liquid)
    kind = lambda properties, text: {'type': 'object', 'additionalProperties': False, 'properties': properties, 'description': text}
    return {'type': 'object', 'additionalProperties': False, 'properties': {
        'light': kind(light, 'moving net of light on the floor of clear water, as looping pictures'),
        'drip': kind(drip, 'drops or strings that hang from an edge, neck and fall, as an animated mesh that loops from drop to drop'),
        'thread': kind(thread, 'liquid between two surfaces that move apart: it stretches to a thread and breaks'),
        'name': {'type': 'string', 'maxLength': 64, 'default': 'water', 'description': 'start of the file names'},
        'open': {'type': 'boolean', 'default': True, 'description': "show the page in the user's default browser"}}}


# ---- worker ----------------------------------------------------------------------------------------------------------------

def _literal(value):
    text = '%.9g' % value if isinstance(value, float) else str(value)
    return text if not isinstance(value, float) or '.' in text or 'e' in text else text + '.0'


def setup(spec, frames, shift=0):
    """The numbers of the fixed VEX."""
    liquid, drip = spec['liquid'], spec['kind'] == 'drip'
    upper = spec['outlet'] if drip else spec['upper']
    lower = upper if drip else spec['lower']
    narrow = min(upper, lower)
    values = [('DENSITY', liquid['density']), ('VISCOSITY', liquid['viscosity']), ('POLYMER', liquid['viscosity'] * liquid['stretch'] if liquid['relaxation'] > 0 else 0.),
              ('RELAXATION', liquid['relaxation'] if liquid['stretch'] > 0 else 0.), ('TENSION', liquid['tension']), ('OUTLET', upper), ('LOWER', lower),
              ('PINCH', liquid['breaks_at'] * narrow), ('FINEST', narrow / 6), ('SMALL', .25 * upper), ('FLOW', spec['flow'] if drip else 0.), ('CALM', .2),
              ('GRAVITY', spec['gravity']), ('FALL', spec['fall'] if drip else 10.), ('BRIDGE', int(not drip)), ('GAP0', 0. if drip else spec['start']),
              ('GAP1', 0. if drip else spec['end']), ('PULL', 1. if drip else spec['pull']), ('FPS', float(spec['fps'])), ('FRAMES', frames), ('MOST', 2000), ('WORK', WORK),
              ('RINGS', spec['rings']), ('SIDES', spec['sides']), ('SHIFT', shift)]
    return ''.join('#define %s %s\n' % (k, _literal(v)) for k, v in values)


def rhythm(held, solved, drip=True):
    """(first frame, number of frames, whether it loops) to give back.  held: volume that hangs from the outlet at every solved frame."""
    if not drip:
        return 0, min(solved + 1, MAX_FRAMES), False
    # the liquid at the outlet grows until a drop leaves, or until a string reaches the floor: its largest moments
    peaks, best, low, falling = [], 0, 0, False
    for f, volume in enumerate(held):
        if falling:
            low = f if volume < held[low] else low
            if volume > 1.15 * held[low]:
                best, falling = f, False
        elif volume > held[best]:
            best = f
        elif volume < .87 * held[best]:
            peaks.append(best + 1)
            low, falling = f, True
    if len(peaks) >= 3 and 2 <= peaks[-1] - peaks[-2] <= MAX_FRAMES:
        return peaks[-2], peaks[-1] - peaks[-2], True
    count = min(solved + 1, MAX_FRAMES)
    return solved + 1 - count, count, False


def _wrangle(parent, name, code, source=None):
    node = parent.createNode('attribwrangle', name, run_init_scripts=False)
    node.parm('class').set('detail')
    node.parm('snippet').set(code)
    if source is not None:
        node.setInput(0, source)
    return node


def _drop_job(hou, out, spec, root):
    import array
    from water_vex import MESH, SOLVE
    solve = _wrangle(root, 'solve', SOLVE.replace('$SETUP', setup(spec, spec['solved'])))
    geo = solve.geometry()
    if solve.errors() or geo is None or not geo.prims():
        raise ValueError('the liquid could not be computed: ' + ' '.join(solve.errors())[:300])
    if geo.attribValue('late'):
        raise ValueError('the liquid needs too many steps: a larger liquid.breaks_at or outlet, less fall, or fewer seconds')
    frames, holds, volumes = geo.primIntAttribValues('frame'), geo.primIntAttribValues('held'), geo.primFloatAttribValues('volume')
    held = [0.] * (spec['solved'] + 1)
    for f, h, v in zip(frames, holds, volumes):
        if h & 1:
            held[f] += v
    first, count, loops = rhythm(held, spec['solved'], spec['kind'] == 'drip')
    shown = [k for k, f in enumerate(frames) if first <= f < first + count]
    there = {}
    for k in shown:
        there[frames[k]] = there.get(frames[k], 0) + 1
    fallen = max([volumes[k] for k in shown if not holds[k]] or [0.])
    mesh = _wrangle(root, 'mesh', MESH.replace('$SETUP', setup(spec, spec['solved'], first)), solve)
    mesh.setDisplayFlag(True)
    mesh.setRenderFlag(True)
    hou.playbar.setFrameRange(1, count)
    hou.playbar.setPlaybackRange(1, count)
    values, points = array.array('f'), spec['rings'] * spec['sides']
    for f in range(count):
        hou.setFrame(1 + f)
        made = mesh.geometry()
        if mesh.errors() or made is None or len(made.points()) != points:
            raise ValueError('the mesh of the liquid could not be made at frame %d: %s' % (f, ' '.join(mesh.errors())[:300]))
        for name in ('P', 'N'):
            values.extend(made.pointFloatAttribValues(name))
    with open(os.path.join(out, 'mesh.f32'), 'wb') as handle:
        handle.write(values.tostring())
    return {'first': first, 'frames': count, 'loops': loops, 'largest_drop_m3': fallen, 'bodies': max(there.values()),
            'work': int(geo.attribValue('work'))}


WAVES = r'''// fixed water surface: point wrangle over a flat grid; the waves of the light pictures, in step with them
float part = (@Frame - 1.0) / $FRAMES;
int m[] = {$M}; int n[] = {$N}; int turns[] = {$TURNS}; float h[] = {$H}; float phase[] = {$PHASE};
float x = @P.x * 6.283185307 / $TILE, z = @P.z * 6.283185307 / $TILE, up = 0.0, dx = 0.0, dz = 0.0;
for (int i = 0; i < len(m); i++) {
    float a = m[i] * x + n[i] * z - 6.283185307 * turns[i] * part + phase[i];
    up += h[i] * cos(a);
    dx -= h[i] * m[i] * sin(a); dz -= h[i] * n[i] * sin(a);
}
@P.y += up;
@N = normalize(set(-dx * 6.283185307 / $TILE, 1.0, -dz * 6.283185307 / $TILE));
'''
FLOOR = r'''// fixed floor: point wrangle; the light of the pictures on it as point colour
float u = @P.x / $TILE, v = @P.z / $TILE;
string file = sprintf("%s/%s_light_%03d.png", chs("folder"), "$NAME", (int(@Frame) - 1) % $FRAMES);
vector c = colormap(file, frac(u), 1.0 - frac(v), "wrap", "repeat", "srccolorspace", "linear");
@Cd = $WHITE * c.x * c.x * 0.35;
'''


def _light_scene(hou, spec, root, facts):
    waves = facts['waves']
    row = lambda k: ', '.join(_literal(float(w[k])) if k > 2 else str(w[k]) for w in waves)
    code = WAVES
    for key, value in (('$FRAMES', str(spec['frames'])), ('$TILE', _literal(spec['tile'])), ('$TURNS', row(2)), ('$PHASE', row(4)), ('$M', row(0)), ('$N', row(1)), ('$H', row(3))):
        code = code.replace(key, value)

    def grid(name, y, points):
        node = root.createNode('grid', name, run_init_scripts=False)
        for key, value in (('sizex', spec['tile']), ('sizey', spec['tile']), ('rows', points), ('cols', points), ('tx', spec['tile'] / 2), ('ty', y), ('tz', spec['tile'] / 2)):
            node.parm(key).set(value)
        return node
    surface = root.createNode('attribwrangle', 'waves', run_init_scripts=False)
    surface.parm('class').set('point')
    surface.parm('snippet').set(code)
    surface.setInput(0, grid('still_water', 0., 129))
    floor = root.createNode('attribwrangle', 'lit_floor', run_init_scripts=False)
    floor.parm('class').set('point')
    group = floor.parmTemplateGroup()
    group.append(hou.StringParmTemplate('folder', 'Folder of the pictures', 1, default_value=('$HIP/export',)))
    floor.setParmTemplateGroup(group)
    code = FLOOR
    for key, value in (('$FRAMES', str(spec['frames'])), ('$TILE', _literal(spec['tile'])), ('$NAME', spec['name']), ('$WHITE', _literal(facts['white']))):
        code = code.replace(key, value)
    floor.parm('snippet').set(code)
    floor.setInput(0, grid('floor', -spec['depth'], 257))
    both = root.createNode('merge', 'water_and_floor', run_init_scripts=False)
    both.setInput(0, surface)
    both.setInput(1, floor)
    both.setDisplayFlag(True)
    both.setRenderFlag(True)
    hou.playbar.setFrameRange(1, spec['frames'])
    hou.playbar.setPlaybackRange(1, spec['frames'])
    hou.setFrame(1)
    for node in (surface, floor):
        node.geometry()
        if node.errors():
            raise ValueError('the scene of the water could not be made: ' + ' '.join(node.errors())[:300])
    return scene_facts(floor.geometry(), surface.geometry())


def scene_facts(floor, surface):
    """What the reopened scene shows, for the report: brightness of the floor and the usual slope of the waves."""
    colours, normals = floor.pointFloatAttribValues('Cd'), surface.pointFloatAttribValues('N')
    slope = [(normals[k] ** 2 + normals[k + 2] ** 2) / max(normals[k + 1] ** 2, 1e-9) for k in range(0, len(normals), 3)]
    return {'floor_brightness': round(sum(colours[::3]) / max(1, len(colours) // 3) / .35, 4), 'surface_slope': round(math.sqrt(sum(slope) / len(slope)), 5)}


def simulate(hou, out, spec):
    """Worker: compute, save the pictures or the mesh, the HIP and the report."""
    import time
    began = time.time()
    hou.hscript('set -g HIP = "%s"' % out.replace('\\', '/'))
    hou.setFps(spec['fps'])
    root = hou.node('/obj').createNode('geo', 'water', run_init_scripts=False)
    if spec['kind'] == 'light':
        import water_light
        folder = os.path.join(out, 'export')
        os.mkdir(folder)

        def save(name, data):
            with open(os.path.join(folder, '%s_%s' % (spec['name'], name)), 'wb') as handle:
                handle.write(data)
        facts = water_light.make(spec, save, late=lambda: time.time() - began > SOLVE_SECONDS)
        facts['white'] = water_light.BRIGHTEST
        solved = time.time() - began
        facts['scene'] = _light_scene(hou, spec, root, facts)
    else:
        facts = _drop_job(hou, out, spec, root)
        solved = time.time() - began
    hou.setFrame(1)
    hou.hipFile.save(os.path.join(out, HIP))
    facts.update(version=1, solve_seconds=round(solved, 2), seconds=round(time.time() - began, 2))
    with open(os.path.join(out, REPORT), 'wb') as handle:
        handle.write(json.dumps(facts, allow_nan=False).encode('ascii'))


# ---- parent, after the worker ---------------------------------------------------------------------------------------------

def faces(rings, sides):
    """Triangles with their front outside, for points in rows from the top to the bottom, each row from +x towards +z."""
    out = []
    for j in range(rings - 1):
        for i in range(sides):
            n, a, b = (i + 1) % sides, j * sides, (j + 1) * sides
            out += [a + i, a + n, b + i, a + n, b + n, b + i]
    return out


def drop_glb(places, normals, rings, sides, fps, name, loops):
    """One mesh with a morph target per frame, shown one after the other by a STEP animation."""
    from glb_io import ARRAY_BUFFER, BIN_CHUNK, ELEMENT_ARRAY_BUFFER, FLOAT, JSON_CHUNK, MAGIC, USHORT, _Builder
    b = _Builder()
    away = lambda now, first: [x - y for x, y in zip(now, first)]
    attributes = {'POSITION': b.add(FLOAT, 'VEC3', places[0], ARRAY_BUFFER, bounds=True), 'NORMAL': b.add(FLOAT, 'VEC3', normals[0], ARRAY_BUFFER)}
    targets = [{'POSITION': b.add(FLOAT, 'VEC3', away(p, places[0]), ARRAY_BUFFER, bounds=True), 'NORMAL': b.add(FLOAT, 'VEC3', away(n, normals[0]), ARRAY_BUFFER)}
               for p, n in zip(places[1:], normals[1:])]
    primitive = {'attributes': attributes, 'indices': b.add(USHORT, 'SCALAR', faces(rings, sides), ELEMENT_ARRAY_BUFFER), 'mode': 4, 'material': 0, 'targets': targets}
    count = len(places)
    times = [f / float(fps) for f in range(count + 1)]           # the last key is the first frame again, so that a loop closes
    weights = []
    for f in range(count + 1):
        shown = f if f < count else (0 if loops else count - 1)
        weights += [1. if k + 1 == shown else 0. for k in range(count - 1)]
    sampler = {'input': b.add(FLOAT, 'SCALAR', times, bounds=True), 'output': b.add(FLOAT, 'SCALAR', weights), 'interpolation': 'STEP'}
    b.blob.extend(b'\0' * (-len(b.blob) % 4))
    document = {'asset': {'version': '2.0', 'generator': 'houdini175 water_job'}, 'scene': 0, 'scenes': [{'nodes': [0]}], 'nodes': [{'name': name, 'mesh': 0}],
                'meshes': [{'name': name, 'primitives': [primitive], 'weights': [0.] * (count - 1), 'extras': {'targetNames': ['frame_%03d' % (k + 1) for k in range(count - 1)]}}],
                'materials': [{'name': 'liquid', 'doubleSided': True, 'pbrMetallicRoughness': {'baseColorFactor': [.8, .9, 1., 1.], 'metallicFactor': 0., 'roughnessFactor': .03}}],
                'animations': [{'name': name, 'samplers': [sampler], 'channels': [{'sampler': 0, 'target': {'node': 0, 'path': 'weights'}}]}],
                'accessors': b.accessors, 'bufferViews': b.views, 'buffers': [{'byteLength': len(b.blob)}]}
    text = json.dumps(document, separators=(',', ':'), sort_keys=True).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return struct.pack('<III', MAGIC, 2, 28 + len(text) + len(b.blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text + struct.pack('<II', len(b.blob), BIN_CHUNK) + bytes(b.blob)


def _mesh(out, report, spec):
    """[[x, y, z, ...]] places and normals of every frame, checked."""
    import array
    points, count = spec['rings'] * spec['sides'], report['frames']
    if type(count) is not int or not 2 <= count <= MAX_FRAMES:
        raise ValueError('the water report has no frames')
    values = array.array('f')
    with open(os.path.join(out, 'mesh.f32'), 'rb') as handle:
        data = handle.read(count * points * 24 + 1)
    if len(data) == count * points * 24:
        values.frombytes(data)
    if len(values) != count * points * 6 or not all(map(math.isfinite, values)):
        raise ValueError('the mesh of the liquid is not complete')
    values, row = values.tolist(), points * 3
    return [values[2 * f * row:(2 * f + 1) * row] for f in range(count)], [values[(2 * f + 1) * row:(2 * f + 2) * row] for f in range(count)]


def _step(a, b):
    return max(math.dist(a[k:k + 3], b[k:k + 3]) for k in range(0, len(a), 3))


def _written(folder, name, data):
    path = os.path.join(folder, name)
    with open(path, 'xb') as handle:
        handle.write(data)
    return {'file': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}


def finish(run, args, runs, import_folder=None):
    """Check the worker's files, write the rest and give the reply."""
    spec, out = validate(args), os.path.join(str(run), 'artifacts')
    folder = os.path.join(out, 'export')
    with open(os.path.join(out, REPORT), 'rb') as handle:
        report = json.loads(handle.read(4 * 1024 * 1024).decode('ascii'))
    if report.get('version') != 1:
        raise ValueError('the water report is not valid')
    reply = {'job': run.name, 'kind': spec['kind'], 'fps': spec['fps'], 'hip': 'artifacts/' + HIP, 'solve_seconds': report['solve_seconds'], 'warnings': []}
    (_finish_light if spec['kind'] == 'light' else _finish_drop)(reply, spec, report, out, folder)
    page = _page(spec, reply, out, folder)
    from uv_view import PAGES, show
    pages = os.path.join(str(runs), PAGES)
    os.makedirs(pages, exist_ok=True)
    name = 'water_%s.html' % run.name
    reply.update(page='runs/%s/%s' % (PAGES, name), page_sha256=_written(pages, name, page)['sha256'])
    reply['opened'] = show(os.path.join(pages, name), args.get('open', True))
    if args.get('open', True) and not reply['opened']:
        reply['warnings'].append('no browser took the page: tell the user the file, below the production folder of this server')
    from file_export import deliver_exports
    if deliver_exports(str(run), run.name, folder='export'):
        reply['delivered_to_export_folder'] = True
    with open(os.path.join(str(run), RECORD), 'x', encoding='utf-8') as handle:
        json.dump(dict(reply, request=args), handle, indent=2)
    return reply


def _finish_light(reply, spec, report, out, folder):
    from render_png import read_png
    names = ['light_%03d.png' % f for f in range(spec['frames'])] + (['normal_%03d.png' % f for f in range(spec['frames'])] if spec['normals'] else []) + ['light_sheet.png']
    names = [spec['name'] + '_' + n for n in names]
    if sorted(os.listdir(folder)) != sorted(names):
        raise ValueError('the pictures of the light are not complete')
    size, columns, rows = spec['size'], report['columns'], report['rows']
    for name, shape in ((names[0], (size, size)), (names[-1], (columns * size, rows * size))):
        with open(os.path.join(folder, name), 'rb') as handle:
            head = handle.read(24)
        if head[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II', head[16:24]) != shape:
            raise ValueError('%s is not the picture it should be' % name)
    sheet = os.path.join(folder, names[-1])
    with open(sheet, 'rb') as handle:
        sha = hashlib.sha256(handle.read()).hexdigest()
    scene = report['scene']
    if abs(scene['surface_slope'] / spec['strength'] - 1) > .25 or not .5 < scene['floor_brightness'] < 1.5:
        raise ValueError('the scene does not show the water that was asked for: ' + json.dumps(scene))
    sharp = spec['strength'] * spec['depth'] / spec['tile']
    if not .02 <= sharp <= .14:
        reply['warnings'].append('the net is %s: strength x depth / tile is %.3f, and .06 is sharpest' % ('faint' if sharp < .02 else 'dissolved', sharp))
    if report['pixels_over_white'] > .01 * spec['frames'] * size * size:
        reply['warnings'].append('%d pixels are brighter than white can say' % report['pixels_over_white'])
    reply.update(frames=spec['frames'], loops=True, files={'frames': names[0].replace('000', 'NNN'), 'sheet': names[-1]}, sheet={'columns': columns, 'rows': rows, 'sha256': sha},
                 light={'white_is': report['white'], 'brightest': report['brightest'], 'darkest': report['darkest'], 'mean': report['mean']}, tile_m=spec['tile'], scene=scene,
                 use='light = %g * value * value, with the pictures read as raw numbers (not sRGB): 1 is the light below still water; multiply the direct sunlight on the floor with it. '
                     'One picture covers tile_m metres and repeats; its columns are +x and its rows, from the top, +z. The sheet holds the frames row by row from the top left. '
                     'normal_NNN: the water surface in step, OpenGL. The files are in artifacts/export' % report['white'])


def _finish_drop(reply, spec, report, out, folder):
    places, normals = _mesh(out, report, spec)
    os.makedirs(folder)
    name = spec['name'] + '.glb'
    made = _written(folder, name, drop_glb(places, normals, spec['rings'], spec['sides'], spec['fps'], spec['name'], report['loops']))
    count = report['frames']
    reply.update(frames=count, seconds=round(count / float(spec['fps']), 3), loops=report['loops'], file=name, sha256=made['sha256'], bytes=made['bytes'], points=spec['rings'] * spec['sides'],
                 size_m=[round(2 * max(max(p[0::3]) for p in places), 5), round(-min(min(p[1::3]) for p in places), 5)],
                 use='metres; the origin is the middle of the outlet and the liquid hangs along -y. One morph target per frame with a STEP animation, so play it as it is. '
                     'Give it a clear, refracting material. The HIP holds the solver as one wrangle: every number at its top can be changed there. The file is artifacts/export/' + name)
    if spec['kind'] == 'drip':
        if report['largest_drop_m3']:
            reply['drop_mm3'] = round(report['largest_drop_m3'] * 1e9, 2)
        if not report['loops']:
            reply['warnings'].append('no steady rhythm of drops was found, so the animation does not loop: it is a string that runs on (a thick liquid), or needs more seconds')
    reply['_frames'] = (places, normals)


def _page(spec, reply, out, folder):
    import base64
    from number_arrays import packed
    from view_page import page, read_asset
    data = dict((k, reply[k]) for k in ('kind', 'fps', 'frames', 'loops'))
    data.update(title=spec['name'])
    if spec['kind'] == 'light':
        with open(os.path.join(folder, reply['files']['sheet']), 'rb') as handle:
            data['sheet'] = 'data:image/png;base64,' + base64.b64encode(handle.read()).decode('ascii')
        data.update(size=spec['size'], columns=reply['sheet']['columns'], tile=spec['tile'], depth=spec['depth'], white=reply['light']['white_is'])
    else:
        places, normals = reply.pop('_frames')
        side = 3 * spec['sides']
        line = [v for p, n in zip(places, normals) for k in range(0, len(p), side) for v in (p[k], p[k + 1], n[k], n[k + 1])]
        data.update(rings=spec['rings'], line=packed('f', line), outlet=spec.get('outlet', spec.get('upper')), lower=spec.get('lower') or 0, fall=spec.get('fall') or 0,
                    gap=[] if spec['kind'] == 'drip' else [gap_at(spec, f / float(spec['fps'])) for f in range(reply['frames'])])
    return page(data['title'], read_asset('water_view.html'), [read_asset('water_view.js')], read_asset('uv_view.css') + read_asset('water_view.css'), {'water': data}).encode('utf-8')


def gap_at(spec, t):
    s = min(1., t / spec['pull'])
    return round(spec['start'] + (spec['end'] - spec['start']) * s * s * (3 - 2 * s), 6)


def compact(reply):
    return dict((k, v) for k, v in reply.items() if k not in ('scene', 'solve_seconds', 'page_sha256'))
