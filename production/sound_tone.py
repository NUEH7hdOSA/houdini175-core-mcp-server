"""The sound of a struck thing, from its shape, size and material, and its samples.  Standard library only, no recordings.

A struck body rings at a few pitches that die away one by one.  The pitches follow from form, size and speed of sound (free thin bar,
free round plate; a small bell is scaled from one of 32 mm and .6 mm brass at 3600 Hz).  How long a material rings is a round figure:
ring corrects it by ear.  A hit is a push that rises and falls as Hertz found for two bodies that touch.  Python 3 (parent).
"""
import array
import math
import sys

from compare_skinned import CompareRefused

RATE = 48000
# speed of sound in metres per second, swings until the sound has faded (quality)
MATERIALS = {'steel': (5050., 2500.), 'brass': (3480., 1500.), 'bronze': (3500., 2500.), 'silver': (2800., 1500.), 'glass': (5300., 900.),
             'clay': (3300., 90.), 'wood': (4000., 60.), 'bamboo': (4500., 45.)}
# factor of the lowest pitch, pitches as multiples of it
SHAPES = {'bar': (1.028, (1., 2.756, 5.404, 8.933)), 'plate': (1.012, (1., 1.73, 2.33, 3.91)), 'bell': (1.766, (1., 1.71, 2.44, 3.37))}
DEFAULT = {'shape': 'bell', 'material': 'brass', 'size': 32., 'thickness': .6, 'pitch': 1., 'ring': 1., 'beat': 0., 'bright': .5, 'hard': .7}
PRESETS = {
    'clear_bell': {'shape': 'bell', 'material': 'brass', 'size': 32., 'thickness': .6, 'ring': .55, 'hard': .83, 'beat': 47.},
    'gamelan': {'shape': 'bar', 'material': 'bronze', 'size': 110., 'thickness': 5., 'ring': .6, 'bright': .45, 'hard': .55, 'beat': 7.},
    'wood_tag': {'shape': 'bar', 'material': 'wood', 'size': 62., 'thickness': 1., 'ring': .5, 'bright': .6, 'hard': .5},
    'clappers': {'shape': 'bar', 'material': 'wood', 'size': 200., 'thickness': 25., 'ring': .9, 'bright': .6, 'hard': .6},
    'glass_chime': {'shape': 'bell', 'material': 'glass', 'size': 60., 'thickness': 1., 'bright': .6, 'hard': .75, 'beat': 3.},
    'clay_bell': {'shape': 'bell', 'material': 'clay', 'size': 45., 'thickness': 1., 'hard': .5},
    'metal_charm': {'shape': 'plate', 'material': 'steel', 'size': 22., 'thickness': .4, 'ring': .5, 'bright': .6, 'hard': .85, 'beat': 12.}}
LIMITS = {'size': (5., 600.), 'thickness': (.2, 40.), 'pitch': (.25, 4.), 'ring': (.05, 4.), 'beat': (0., 60.), 'bright': (0., 1.), 'hard': (0., 1.)}
WORDS = {'size': 'mm: length of a bar, width of a plate or bell', 'thickness': 'mm of the wall or plate', 'pitch': 'times the pitch that follows from form and material',
         'ring': 'times how long the material rings', 'beat': 'swells per second from a second sound tuned slightly apart (gamelan 5 to 8); 0: none',
         'bright': 'share of the high parts', 'hard': 'what strikes it: 0 felt, 1 steel'}
LOWEST, HIGHEST, LONGEST = 20., 20000., 12.


def schema():
    fields = {'preset': {'type': 'string', 'enum': sorted(PRESETS), 'description': 'start from this; the other fields change it'},
              'shape': {'type': 'string', 'enum': sorted(SHAPES)}, 'material': {'type': 'string', 'enum': sorted(MATERIALS)}}
    for key, (low, high) in LIMITS.items():
        fields[key] = {'type': 'number', 'minimum': low, 'maximum': high, 'description': WORDS[key]}
    return {'type': 'object', 'additionalProperties': False, 'properties': fields}


def settings(value, where, default='clear_bell'):
    """Every field of a sound; the refusal names the field."""
    if not isinstance(value, dict) or set(value) - set(DEFAULT) - {'preset'}:
        raise CompareRefused(where, 'takes preset, ' + ', '.join(DEFAULT))
    preset = value.get('preset', None if {'shape', 'material'} <= set(value) else default)
    if preset is not None and (not isinstance(preset, str) or preset not in PRESETS):
        raise CompareRefused(where + '.preset', 'needs one of ' + ', '.join(sorted(PRESETS)))
    out = dict(DEFAULT, **dict(PRESETS.get(preset, {}), **dict((k, v) for k, v in value.items() if k != 'preset')))
    for key, names in (('shape', SHAPES), ('material', MATERIALS)):
        if not isinstance(out[key], str) or out[key] not in names:
            raise CompareRefused('%s.%s' % (where, key), 'needs one of ' + ', '.join(sorted(names)))
    for key, (low, high) in LIMITS.items():
        v = out[key]
        if type(v) not in (int, float) or not low <= v <= high:
            raise CompareRefused('%s.%s' % (where, key), 'needs a number from %g to %g' % (low, high))
        out[key] = float(v)
    if not tone(out)[0]:
        raise CompareRefused(where, 'would sound at %.0f Hz, which nobody hears: change size, thickness or pitch' % pitch(out))
    return out


def pitch(s):
    """The lowest pitch in Hz."""
    return SHAPES[s['shape']][0] * MATERIALS[s['material']][0] * (s['thickness'] / 1e3) / (s['size'] / 1e3) ** 2 * s['pitch']


def tone(s):
    """([(Hz, seconds until it has fallen by 60 dB, share)], seconds of contact at 1 m/s)"""
    modes, lowest = [], pitch(s)
    for r in SHAPES[s['shape']][1]:
        for f, g in [(lowest * r, 1.), (lowest * r + s['beat'], .8)][:2 if s['beat'] else 1]:
            if LOWEST <= f <= HIGHEST:
                modes.append((f, min(LONGEST, max(.005, 2.2 * MATERIALS[s['material']][1] * s['ring'] / f)), g * r ** (2. * s['bright'] - 2.)))
    return modes, 3e-3 * 60. ** -s['hard']


def blows(s, hits, even, volume=1.):
    """[(second, push, seconds of contact)] of [(second, speed in m/s)].  Every sound is about as loud at the same speed."""
    modes, contact = tone(s)
    level = volume / math.sqrt(sum(g * g for _, _, g in modes))
    return [(t, level * v ** (1. - even), min(.02, contact * max(v, .02) ** -.2)) for t, v in hits]


def ring(modes, pushes, count):
    """count samples of the modes under these pushes, as an array of doubles."""
    force = {}
    for t, push, contact in pushes:
        start, length = t * RATE, contact * RATE
        first, shape = math.ceil(start), []
        while first + len(shape) < start + length:
            shape.append(max(0., math.cos(((first + len(shape) - start) / length - .5) * math.pi)) ** 1.5)
        whole = sum(shape)
        if not whole:       # shorter than one sample
            shape, whole = [1.], 1.
        for i, share in enumerate(shape):
            force[first + i] = force.get(first + i, 0.) + push * share / whole
    struck = sorted(i for i in force if 0 <= i < count)
    out = array.array('d', bytes(8 * count))
    for f, seconds, share in modes:
        fall, turn = 10. ** (-3. / seconds / RATE), 2. * math.pi * f / RATE
        a, b, gain = 2. * fall * math.cos(turn), fall * fall, share * fall * math.sin(turn)
        now = before = 0.                      # the sample to come and the one before it
        for n, i in enumerate(struck):
            until = struck[n + 1] if n + 1 < len(struck) else count - 1
            now, before = now + gain * force[i], before
            for k in range(i + 1, until + 1):
                out[k] += now
                now, before = a * now - b * before, now
                if now * now + before * before < 1e-24:
                    now = before = 0.
                    break
    return out


def wav(left, right, gain):
    """A 16-bit stereo WAV file."""
    data = array.array('h', bytes(4 * len(left)))
    for at, side in ((0, left), (1, right)):
        data[at::2] = array.array('h', [max(-32767, min(32767, round(v * gain * 32767.))) for v in side])
    if sys.byteorder == 'big':
        data.byteswap()
    raw = data.tobytes()
    size = lambda n: n.to_bytes(4, 'little')
    return b''.join([b'RIFF', size(36 + len(raw)), b'WAVEfmt ', size(16), b'\1\0\2\0', size(RATE), size(4 * RATE), b'\4\0\20\0data', size(len(raw)), raw])
