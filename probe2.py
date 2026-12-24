# hython probe2.py <production folder> <new output folder>: every pattern, mask, blend node and many surface stacks in ONE hython start.
import json, os, sys, time, traceback
code, out = sys.argv[1:3]
sys.path.insert(0, code)
import hou
from cop_build import build_textures, write_textures, verify_textures
from cop_spec import validate_textures
from cop_patterns import ENTRIES, INTERNAL
from cop_catalog import CATALOG
from surface_presets import MATERIALS
from surface_spec import compile_surface, validate_surface
def T(i, t, **p): return {'id': i, 'type': t, 'params': p}
def L(s, d, k=0): return {'src': s, 'dst': d, 'input': k}
C = {}
def add(name, kind, inputs=(), **p):
    C[name] = validate_textures({'resolution': 256, 'nodes': [T(i, k, **q) for i, k, q in inputs] + [T('x', kind, **p)],
                                 'connections': [L(i[0], 'x', s) for s, i in enumerate(inputs)], 'outputs': ['x']})
for s in ('smooth', 'ridged', 'billow', 'bands', 'veins'): add('noise_' + s, 'cop_tile_noise', style=s, warp=.3 if s == 'bands' else 0.)
for s in ('distance', 'border', 'random'): add('cells_' + s, 'cop_cells', output=s)
for s in ('height', 'mask', 'random'): add('bricks_' + s, 'cop_bricks', output=s)
for s in ('plain', 'twill', 'basket'): add('weave_' + s, 'cop_weave', pattern=s, cells=[12, 12])
for s in ('disc', 'dome', 'square', 'hexagon', 'drop'): add('scatter_' + s, 'cop_scatter', shape=s, layers=2)
add('scratches', 'cop_scratches')
N, B, D = ('n', 'cop_tile_noise', {}), ('b', 'cop_bricks', {}), ('c', 'cop_cells', {'output': 'border'})
add('gradient', 'cop_gradient_map', [N], stops=[[0, .05, .01, 0], [.5, .5, .2, .05], [1, .9, .8, .6]])
add('scan', 'cop_scan', [N], amount=.4)
add('warp', 'cop_warp', [B, N]); add('slope_blur', 'cop_warp', [B, N], samples=12, combine='min', amount=.05)
add('warp_dir', 'cop_warp', [B, N], mode='direction', angle=30., amount=.1)
for m in ('normal', 'multiply', 'screen', 'overlay', 'soft_light', 'add', 'subtract', 'max', 'min'): add('mix_' + m, 'cop_mask_mix', [D, B, N], mode=m)
add('mix_two', 'cop_mask_mix', [D, B], opacity=.5)
add('height_mix', 'cop_height_mix', [N, B]); add('height_mix_masked', 'cop_height_mix', [N, B, D], output='height')
add('ao', 'cop_height_ao', [B]); add('curvature', 'cop_height_curvature', [B]); add('make_tile', 'cop_make_tile', [('p', 'cop_noise', {})])
add('wear', 'cop_wear_mask', [B, N], where='low')
SURF = dict(('m_' + m, [{'material': m}]) for m in MATERIALS)
SURF.update(
    z_paint=[{'material': 'steel'}, {'material': 'rust', 'mask': {'where': 'noise', 'amount': .35}}, {'material': 'paint', 'color': [.5, .05, .03], 'thickness': .1, 'mask': {'where': 'noise', 'amount': .72, 'softness': .03, 'cells': [4, 4]}}, {'material': 'dust', 'mask': {'where': 'hollows'}}],
    z_brick=[{'material': 'brick'}, {'material': 'moss', 'mask': {'where': 'low', 'amount': .45}}, {'material': 'dirt', 'opacity': .7, 'mask': {'where': 'noise', 'amount': .3}}],
    z_snow=[{'material': 'cobblestone'}, {'material': 'snow', 'level': 1, 'thickness': .25, 'mask': {'where': 'low', 'amount': .5}}],
    z_rivets=[{'material': 'iron'}, {'material': 'steel', 'thickness': .5, 'mask': {'pattern': {'type': 'scatter', 'cells': [6, 6], 'offset': 0, 'size': .2, 'size_variation': 0, 'value_variation': 0}}}, {'material': 'rust', 'mask': {'where': 'hollows', 'amount': .8, 'width': .02}}])
for name, layers in SURF.items():
    size = 256 if name[0] == 'm' else 1024 if name == 'z_paint' else 512
    C[name] = validate_textures(compile_surface(validate_surface({'layers': layers, 'resolution': size, 'outputs': ['base_color', 'normal', 'roughness', 'metallic', 'ao', 'height', 'orm'] if size > 256 else ['base_color', 'normal', 'orm']})), True)
result = {}
for name in sorted(C):
    said = {}
    try:
        hou.hipFile.clear(suppress_save_prompt=True)
        folder = os.path.join(out, name); os.makedirs(folder)
        t = time.time(); made = build_textures(hou, C[name]); said['build'] = round(time.time() - t, 2)
        t = time.time(); report = write_textures(hou, C[name], folder); said['write'] = round(time.time() - t, 2)
        said['mean'] = dict((k, round(v['mean'], 3)) for k, v in report.items()); said['depth'] = str(made[C[name]['nodes'][0]['id']].depth('C'))
        hip = os.path.join(folder, 'g.hip').replace('\\', '/'); hou.hipFile.save(hip); hou.hipFile.load(hip, suppress_save_prompt=True, ignore_load_warnings=True)
        t = time.time(); verify_textures(hou, C[name], report); said['verify'] = round(time.time() - t, 2)
    except: said['error'] = ' / '.join(traceback.format_exc().splitlines()[-3:])[-1200:]
    result[name] = said
    with open(os.path.join(out, 'result.json'), 'w') as f: json.dump(result, f, indent=1, sort_keys=True)
    print(name + ' ' + json.dumps(said, sort_keys=True)); sys.stdout.flush()
