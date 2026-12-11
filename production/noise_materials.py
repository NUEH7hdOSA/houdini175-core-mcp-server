"""Job-local procedural materials: a COP2 noise driven by bounded literal parameters, written as a grey PNG
detail map with the tint baked in, bound to a PrincipledShader 2.0 named after the requesting `noise_material` SOP.
The tint lives in the texture, not the shader colour, so engines that ignore a material colour once a texture is
attached (FBX importers commonly do) still show it; the shader base colour stays white so glTF does not tint twice.
Python 2.7 and 3 compatible."""
import math
import os

SIZE = 128
WEAVE_MIX = .35


def detail_values(noise, params):
    """Normalise raw COP noise (one value per pixel) into [1 - contrast, 1], with an optional sine weave."""
    low, high = min(noise), max(noise)
    span = (high - low) or 1.
    weave = params['weave']
    floor = 1. - params['contrast']
    values = []
    for index, value in enumerate(noise):
        level = (value - low) / span
        if weave:
            x, y = index % SIZE, index // SIZE
            pattern = .5 + .5 * math.sin(2 * math.pi * weave * x / SIZE) * math.sin(2 * math.pi * weave * y / SIZE)
            level = (1. - WEAVE_MIX) * level + WEAVE_MIX * pattern
        values.append(floor + (1. - floor) * max(0., min(1., level)))
    return values


def _to_linear(value):
    return value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4


def _to_srgb(value):
    return value * 12.92 if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055


def baked_pixels(values, tint):
    """RGBA bytes of the sRGB texture whose decoded colour is tint (linear) times the decoded detail level."""
    rgba = []
    for value in values:
        level = _to_linear(value)
        rgba.extend([int(round(255 * max(0., min(1., _to_srgb(c * level))))) for c in tint] + [255])
    return rgba


def _noise_pixels(cops, name, params):
    noise = cops.createNode('noise', name, run_init_scripts=False)
    noise.parm('overridesize').set(1)
    noise.parmTuple('size').set((SIZE, SIZE))
    noise.parm('percomp').set(0)
    noise.parm('seed').set(params['seed'])
    noise.parm('turb').set(params['turbulence'])
    noise.parmTuple('sfreq').set(tuple(params['frequency']))
    pixels = noise.allPixels('C')
    if len(pixels) != SIZE * SIZE * 3 or any(math.isnan(v) or math.isinf(v) for v in pixels):
        raise ValueError('Invalid noise_material noise')
    return [pixels[i * 3] for i in range(SIZE * SIZE)]


def build_noise_materials(hou, graph, out):
    """Create one texture, COP source and shader per noise_material node; return the file report by node id."""
    from file_security import check_path
    from material_pack import write_png
    import hashlib
    items = [n for n in graph['nodes'] if n['type'] == 'noise_material']
    if not items:
        return {}
    folder = os.path.join(out, 'textures')
    os.mkdir(folder)
    check_path(os.path.dirname(out), folder)
    cops = hou.node('/img').createNode('img', 'noise_sources', run_init_scripts=False)
    report = {}
    for item in items:
        name, params = item['id'], item['params']
        rgba = baked_pixels(detail_values(_noise_pixels(cops, name, params), params), params['tint'])
        path = os.path.join(folder, name + '.png')
        write_png(path, rgba, SIZE, True)
        with open(path, 'rb') as stream:
            data = stream.read()
        shader = hou.node('/mat').createNode('principledshader::2.0', name, run_init_scripts=False)
        shader.parmTuple('basecolor').set((1., 1., 1.))
        shader.parm('basecolor_useTexture').set(1)
        shader.parm('basecolor_texture').set(path.replace(os.sep, '/'))
        shader.parm('rough').set(params['roughness'])
        shader.parm('metallic').set(params['metallic'])
        report[name] = {'texture': 'textures/' + name + '.png', 'bytes': len(data),
                        'sha256': hashlib.sha256(data).hexdigest()}
    return report
