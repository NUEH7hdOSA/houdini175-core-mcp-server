"""Job-local fabric materials: fixed COP2 noise recipes, written as grey PNG detail maps and bound to
PrincipledShader 2.0 nodes named after the requesting `fabric` SOP. Python 2.7 and 3 compatible."""
import math
import os

RECIPES = ('cloth', 'leather', 'skin', 'hair')
SIZE = 128
_SETTINGS = {
    'cloth': {'low': .72, 'high': 1., 'roughness': .85, 'sfreq': (18., 18.), 'turb': 3, 'seed': 11, 'weave': 16},
    'leather': {'low': .62, 'high': 1., 'roughness': .55, 'sfreq': (6., 6.), 'turb': 4, 'seed': 23, 'weave': 0},
    'skin': {'low': .9, 'high': 1., 'roughness': .6, 'sfreq': (4., 4.), 'turb': 2, 'seed': 37, 'weave': 0},
    'hair': {'low': .55, 'high': 1., 'roughness': .45, 'sfreq': (3., 30.), 'turb': 2, 'seed': 41, 'weave': 0},
}


def recipe_settings(index):
    if type(index) is not int or not 0 <= index < len(RECIPES):
        raise ValueError('Unknown fabric recipe')
    return dict(_SETTINGS[RECIPES[index]])


def detail_values(noise, spec):
    """Map raw COP noise (one value per pixel) to the recipe's grey range, plus an optional weave."""
    low, high = min(noise), max(noise)
    span = (high - low) or 1.
    values = []
    for index, value in enumerate(noise):
        level = (value - low) / span
        if spec['weave']:
            x, y = index % SIZE, index // SIZE
            level = .65 * level + .35 * (.5 + .5 * math.sin(2 * math.pi * spec['weave'] * x / SIZE)
                                         * math.sin(2 * math.pi * spec['weave'] * y / SIZE))
        values.append(spec['low'] + (spec['high'] - spec['low']) * max(0., min(1., level)))
    return values


def build_fabrics(hou, graph, out):
    """Create one texture, COP source and shader per fabric node; return the file report by fabric id."""
    from file_security import check_path
    from material_pack import write_png
    import hashlib
    fabrics = [n for n in graph['nodes'] if n['type'] == 'fabric']
    if not fabrics:
        return {}
    folder = os.path.join(out, 'textures')
    os.mkdir(folder)
    check_path(os.path.dirname(out), folder)
    cops = hou.node('/img').createNode('img', 'fabric_sources', run_init_scripts=False)
    report = {}
    for item in fabrics:
        name = item['id']
        spec = recipe_settings(item['params']['recipe'])
        noise = cops.createNode('noise', name, run_init_scripts=False)
        noise.parm('overridesize').set(1)
        noise.parmTuple('size').set((SIZE, SIZE))
        noise.parm('percomp').set(0)
        noise.parm('seed').set(spec['seed'])
        noise.parm('turb').set(spec['turb'])
        noise.parmTuple('sfreq').set(spec['sfreq'])
        pixels = noise.allPixels('C')
        if len(pixels) != SIZE * SIZE * 3 or any(math.isnan(v) or math.isinf(v) for v in pixels):
            raise ValueError('Invalid fabric noise')
        grey = detail_values([pixels[i * 3] for i in range(SIZE * SIZE)], spec)
        rgba = []
        for value in grey:
            level = int(round(255 * value))
            rgba.extend((level, level, level, 255))
        path = os.path.join(folder, name + '.png')
        write_png(path, rgba, SIZE, True)
        with open(path, 'rb') as stream:
            data = stream.read()
        shader = hou.node('/mat').createNode('principledshader::2.0', name, run_init_scripts=False)
        shader.parmTuple('basecolor').set(tuple(item['params']['tint']))
        shader.parm('basecolor_useTexture').set(1)
        shader.parm('basecolor_texture').set(path.replace('\\', '/'))
        shader.parm('rough').set(spec['roughness'])
        shader.parm('metallic').set(0.)
        report[name] = {'recipe': RECIPES[item['params']['recipe']], 'texture': 'textures/' + name + '.png',
                        'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    return report
