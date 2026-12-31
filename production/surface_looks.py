"""Ready stacks of the surface block for animals, plants, buildings and ground.  Data only.

Every layer has a name, by which surface.changes reaches it.  tile is the width in metres that one repeat stands for.
Layers that must share a pattern (a marking on fur, a second colour of bricks) have the same fixed seed; surface.seed moves
all of them together.
"""


def _look(about, tile, layers, **more):
    return dict({'about': about, 'tile': tile, 'layers': [dict(layer, name=name) for name, layer in layers]}, **more)


def _on(kind, amount=.5, softness=.08, **pattern):
    return {'where': 'pattern', 'pattern': dict({'type': kind}, **pattern), 'amount': amount, 'softness': softness}


def _mark(material, color, color2, mask, **more):
    """The same hair or scales in another colour: nothing is added to the relief."""
    return dict({'material': material, 'color': color, 'color2': color2, 'relief': 0., 'seed': 5, 'mask': mask}, **more)


def _noise(amount, cells, softness=.1, **more):
    return dict({'where': 'noise', 'amount': amount, 'cells': [cells, cells], 'softness': softness}, **more)


def _single(about, tile, color, color2, layers=(), **leaf):
    pattern = dict({'type': 'leaves', 'cells': [1, 1], 'offset': 0., 'rotate_variation': 0., 'size_variation': 0., 'variation': 0., 'size': .42, 'stem': .08, 'seed': 5}, **leaf)
    veins = dict(pattern, output='veins')
    along = dict(pattern, output='along')
    return _look(about, tile, [
        ('leaf', {'material': 'leaves', 'color': color, 'color2': color2, 'pattern': pattern, 'detail': {'type': 'tile_noise', 'cells': [40, 40], 'octaves': 4, 'amount': .12}}),
        ('tip', {'color': [c * .55 for c in color2], 'color2': [c * .8 for c in color2], 'roughness': [.6, .5], 'opacity': .45, 'mask': _on('leaves', .45, .6, **dict((k, v) for k, v in along.items() if k != 'type'))}),
        ('veins', {'color': [min(1., c * 1.5 + .04) for c in color2], 'roughness': [.6, .6], 'opacity': .7,
                   'mask': {'where': 'pattern', 'pattern': veins}})] + list(layers), cutout=1, height_scale=.006)


LOOKS = {
    # ---- animals
    'cow': _look('short white coat with black patches', 1., [
        ('coat', {'material': 'fur', 'color': [.3, .25, .2], 'color2': [.82, .77, .7], 'seed': 5}),
        ('patches', _mark('fur', [.004, .003, .003], [.05, .04, .035], _on('tile_noise', .47, .05, cells=[2, 2], octaves=4, roughness=.4, warp=.5, contrast=2., seed=3)))],
        height_scale=.006),
    'zebra': _look('black stripes on a white coat', 1., [
        ('coat', {'material': 'fur', 'color': [.32, .27, .21], 'color2': [.8, .76, .68], 'seed': 5}),
        ('stripes', _mark('fur', [.004, .003, .003], [.04, .033, .03], _on('tile_noise', .53, .06, style='ripples', cells=[2, 3], octaves=2, bands=8., warp=.7, contrast=2., seed=9)))],
        height_scale=.006),
    'tiger': _look('orange coat with broken dark stripes', 1., [
        ('coat', {'material': 'fur', 'color': [.14, .035, .008], 'color2': [.72, .27, .06], 'seed': 5}),
        ('pale', _mark('fur', [.3, .2, .11], [.85, .7, .5], _noise(.3, 2, .3, seed=8), opacity=.7)),
        ('stripes', _mark('fur', [.004, .003, .002], [.035, .022, .014], _on('tile_noise', .42, .05, style='ripples', cells=[3, 3], octaves=3, bands=8., warp=.8, contrast=1.1, seed=4)))],
        height_scale=.006),
    'leopard': _look('yellow coat with rosettes', .8, [
        ('coat', {'material': 'fur', 'color': [.16, .07, .02], 'color2': [.7, .43, .18], 'seed': 5}),
        ('centres', _mark('fur', [.1, .035, .009], [.42, .19, .06], _on('cells', .5, .1, output='plates', cells=[9, 9], warp=.25, gap=.3, bevel=.15, variation=0., seed=6))),
        ('rosettes', _mark('fur', [.004, .003, .002], [.035, .022, .014],
                           _on('cells', .5, .15, output='rings', cells=[9, 9], warp=.25, gap=.22, bevel=.13, variation=.6, seed=6)))], height_scale=.006),
    'giraffe': _look('brown plates between pale lines', 1.2, [
        ('coat', {'material': 'fur', 'color': [.35, .24, .13], 'color2': [.82, .68, .46], 'seed': 5}),
        ('plates', _mark('fur', [.05, .016, .005], [.36, .14, .045], _on('cells', .5, .1, output='plates', cells=[5, 5], warp=.25, gap=.16, bevel=.08, variation=0., seed=2)))],
        height_scale=.006),
    'tabby': _look('grey brown cat with soft stripes', .5, [
        ('coat', {'material': 'fur', 'color': [.07, .045, .028], 'color2': [.48, .36, .25], 'seed': 5}),
        ('stripes', _mark('fur', [.01, .007, .005], [.12, .08, .055], _on('tile_noise', .5, .25, style='ripples', cells=[3, 3], octaves=3, bands=9., warp=.5, contrast=1., seed=7), opacity=.9))],
        height_scale=.008),
    'wolf': _look('shaggy grey fur, darker in places', .5, [
        ('coat', {'material': 'long_fur', 'color': [.05, .042, .035], 'color2': [.52, .47, .4], 'seed': 5}),
        ('dark', _mark('long_fur', [.01, .008, .007], [.14, .11, .09], _noise(.45, 3, .4, seed=8), opacity=.85))], height_scale=.02),
    'sheep': _look('thick curly fleece, a little dirty', .4, [
        ('fleece', {'material': 'wool', 'seed': 5}), ('dirt', {'material': 'dirt', 'color': [.12, .08, .045], 'opacity': .45, 'mask': {'where': 'low', 'amount': .35}})], height_scale=.03),
    'fish': _look('silver scales with a coloured sheen and a dark net', .2, [
        ('scales', {'material': 'scales', 'seed': 5}),
        ('sheen', _mark('scales', [.1, .035, .02], [.75, .3, .16], _noise(.45, 2, .5, seed=8), opacity=.7, roughness=[.5, .18])),
        ('wet', {'color': [.02, .03, .03], 'roughness': [.1, .1], 'opacity': .25})], height_scale=.012),
    'snake': _look('keeled scales with dark saddles', .15, [
        ('scales', {'material': 'reptile', 'color': [.05, .035, .014], 'color2': [.42, .32, .15], 'seed': 5}),
        ('saddles', _mark('reptile', [.01, .006, .004], [.12, .06, .025], _on('cells', .55, .06, output='plates', cells=[3, 4], jitter=.9, warp=.25, gap=.22, bevel=.1, variation=0., seed=3))),
        ('rims', _mark('reptile', [.005, .004, .003], [.03, .02, .012], _on('cells', .5, .15, output='rings', cells=[3, 4], jitter=.9, warp=.25, gap=.14, bevel=.06, variation=.2, seed=3)))],
        height_scale=.014),
    'lizard': _look('green beaded scales with yellow spots', .15, [
        ('scales', {'material': 'reptile', 'color': [.008, .03, .008], 'color2': [.09, .28, .05], 'seed': 5,
                    'pattern': {'type': 'cells', 'output': 'stones', 'cells': [34, 34], 'jitter': .55}}),
        ('spots', _mark('reptile', [.16, .12, .01], [.62, .55, .08], _noise(.35, 7, .06, seed=8), pattern={'type': 'cells', 'output': 'stones', 'cells': [34, 34], 'jitter': .55}))], height_scale=.012),
    'crocodile': _look('large horny plates with dirt between', .5, [
        ('plates', {'material': 'hide', 'color': [.015, .015, .008], 'color2': [.15, .14, .075], 'seed': 5,
                    'pattern': {'type': 'cells', 'output': 'stones', 'cells': [9, 12], 'jitter': .45, 'warp': .15}}),
        ('mud', {'material': 'dirt', 'color': [.05, .04, .022], 'mask': {'where': 'hollows', 'amount': .6, 'width': .02}})], height_scale=.035),
    'elephant': _look('grey wrinkled skin with dust', .6, [
        ('skin', {'material': 'hide', 'seed': 5}), ('dust', {'material': 'dust', 'color': [.24, .17, .11], 'opacity': .5, 'mask': {'where': 'noise', 'amount': .5, 'softness': .5, 'cells': [3, 3]}})],
        height_scale=.025),
    'bird': _look('brown feathers with pale rims', .4, [
        ('feathers', {'material': 'feathers', 'color': [.03, .016, .008], 'color2': [.36, .21, .11], 'seed': 5}),
        ('tips', _mark('feathers', [.2, .14, .08], [.75, .62, .45],
                       _on('scales', .3, .25, output='along', cells=[8, 10], overlap=1.2, tip=1.2, width=1.1, jitter=.6, seed=5), opacity=.8))], height_scale=.015),
    # ---- plants
    'old_tree': _look('furrowed bark with moss and lichen', .8, [
        ('bark', {'material': 'bark', 'seed': 5}),
        ('lichen', {'material': 'plaster', 'color': [.22, .26, .17], 'color2': [.45, .5, .36], 'relief': .05, 'thickness': .01, 'mask': _noise(.28, 7, .06, seed=8), 'opacity': .8}),
        ('moss', {'material': 'moss', 'scale': 2., 'relief': .25, 'mask': {'where': 'noise', 'amount': .36, 'cells': [2, 2], 'softness': .15, 'seed': 6}})], height_scale=.06),
    'pine': _look('reddish bark in flat plates', .6, [
        ('bark', {'material': 'bark', 'color': [.02, .008, .004], 'color2': [.32, .15, .075], 'seed': 5,
                  'pattern': {'type': 'cells', 'cells': [6, 3], 'output': 'plates', 'warp': .6, 'gap': .08, 'bevel': .25, 'variation': .4},
                  'detail': {'type': 'tile_noise', 'cells': [10, 12], 'octaves': 6, 'style': 'ridged', 'warp': .5, 'roughness': .6, 'amount': .35}}),
        ('grey', {'material': 'dust', 'color': [.2, .16, .13], 'opacity': .55, 'mask': {'where': 'high', 'amount': .4}})], height_scale=.05),
    'birch': _look('white bark with dark bands and scars', .6, [
        ('bark', {'material': 'smooth_bark', 'color': [.5, .46, .39], 'color2': [.8, .77, .7], 'seed': 5}),
        ('bands', {'material': 'bark', 'color': [.01, .008, .006], 'color2': [.06, .045, .035], 'relief': .1, 'thickness': -.08,
                   'mask': _on('leaves', .5, .1, output='mask', cells=[5, 16], layers=3, density=.55, size=.7, size_variation=.7, width=.13, vein_count=0, stem=0., rotate=0., rotate_variation=.01, seed=4)}),
        ('scars', {'material': 'bark', 'color': [.008, .006, .005], 'color2': [.05, .035, .025], 'relief': .4,
                   'mask': _on('leaves', .5, .1, output='mask', cells=[2, 3], density=.5, size=.32, width=.4, widest=.5, teeth=.25, vein_count=0, stem=0., rotate=0., rotate_variation=.04, seed=12)})],
        height_scale=.02),
    'leaf': _single('one green leaf with veins, cut out', .1, [.015, .04, .006], [.1, .25, .035]),
    'autumn_leaf': _single('one lobed leaf in autumn colours, cut out', .12, [.14, .03, .006], [.68, .24, .03], [
        ('brown', {'material': 'dirt', 'color': [.07, .025, .008], 'color2': [.16, .06, .02], 'opacity': .8, 'mask': _noise(.35, 5, .12, seed=8)})],
        lobes=4, lobe_depth=.5, width=.75, widest=.55, fullness=1.1, vein_count=4),
    'fern': _single('one frond of a fern, cut out', .3, [.015, .045, .006], [.1, .27, .04], lobes=12, lobe_depth=.88, width=.5, widest=.3, fullness=1.1, vein_count=12, vein_slant=.35),
    'foliage': _look('a dense wall of leaves (hedge, ivy, tree crown)', .8, [
        ('shade', {'material': 'soil', 'color': [.004, .007, .002], 'color2': [.012, .02, .005]}),
        ('leaves', {'material': 'leaves', 'seed': 5, 'level': 1, 'thickness': .1}),
        ('young', _mark('leaves', [.05, .1, .01], [.28, .42, .07], _on('leaves', .3, .1, output='random', cells=[5, 5], layers=5, size=.55, seed=5))) ], height_scale=.05),
    'grass_card': _look('a tuft of grass blades, cut out, for crossed cards', .5, [
        ('blades', {'material': 'grass', 'seed': 5, 'pattern': {'type': 'leaves', 'cells': [18, 1], 'layers': 4, 'size': .47, 'size_variation': .65, 'stand': 1, 'width': .7, 'widest': .2, 'fullness': 1.,
                                                                'vein_count': 0, 'stem': 0., 'rotate_variation': .012, 'variation': .6}})], cutout=1, height_scale=.01),
    # ---- buildings
    'old_brick_wall': _look('bricks of uneven colour, stained, with moss in the joints', 1.6, [
        ('bricks', {'material': 'brick', 'seed': 5, 'pattern': {'type': 'bricks', 'cells': [6, 16], 'gap': .12, 'bevel': .12, 'round': .1, 'variation': .4}}),
        ('burnt', _mark('brick', [.3, .28, .25], [.13, .035, .025], _on('bricks', .3, .02, output='random', cells=[6, 16], seed=5),
                        pattern={'type': 'bricks', 'cells': [6, 16], 'gap': .12, 'bevel': .12, 'round': .1, 'variation': .4})),
        ('salt', {'material': 'plaster', 'opacity': .45, 'relief': .05, 'mask': _noise(.32, 3, .35, seed=8)}),
        ('moss', {'material': 'moss', 'scale': 2., 'relief': .15, 'mask': {'where': 'hollows', 'amount': .5, 'width': .012, 'cells': [3, 3], 'breakup': 1.}})], height_scale=.03),
    'plastered_brick': _look('wall whose plaster has fallen off over bricks', 2., [
        ('bricks', {'material': 'brick', 'seed': 5}),
        ('plaster', {'material': 'plaster', 'thickness': .55, 'relief': .12, 'level': 1, 'mask': _noise(.58, 2, .03, seed=8)}),
        ('dirt', {'material': 'dirt', 'opacity': .5, 'mask': {'where': 'hollows', 'amount': .6, 'width': .02}})], height_scale=.03),
    'castle_wall': _look('large weathered stone blocks', 3., [
        ('blocks', {'material': 'stone', 'color': [.06, .055, .048], 'color2': [.34, .31, .26], 'relief': 1., 'seed': 5,
                    'pattern': {'type': 'bricks', 'cells': [4, 8], 'gap': .07, 'bevel': .2, 'round': .12, 'variation': .4},
                    'detail': {'type': 'tile_noise', 'cells': [9, 9], 'octaves': 7, 'style': 'ridged', 'warp': .3, 'roughness': .6, 'amount': .35}}),
        ('stains', {'material': 'dirt', 'color': [.02, .02, .015], 'opacity': .6, 'mask': {'where': 'noise', 'amount': .42, 'softness': .4, 'cells': [8, 2]}}),
        ('moss', {'material': 'moss', 'scale': 2., 'relief': .15, 'mask': {'where': 'hollows', 'amount': .5, 'width': .015, 'cells': [3, 3], 'breakup': 1.}})], height_scale=.04),
    'clay_roof': _look('clay tiles with a few darker ones and lichen', 2., [
        ('tiles', {'material': 'roof_tiles', 'seed': 5}),
        ('dark', _mark('roof_tiles', [.03, .012, .008], [.2, .06, .035], _on('scales', .35, .02, output='random', shape='square', cells=[8, 8], overlap=.3, tip=.3, width=.97, jitter=.08, seed=5))),
        ('lichen', {'material': 'plaster', 'color': [.25, .27, .17], 'color2': [.45, .46, .32], 'relief': .05, 'opacity': .75, 'mask': _noise(.25, 9, .08, seed=8)})], height_scale=.05),
    'slate_roof': _look('grey slates of uneven length', 2., [
        ('slates', {'material': 'shingles', 'color': [.02, .023, .027], 'color2': [.17, .19, .215], 'roughness': [.85, .5], 'seed': 5}),
        ('moss', {'material': 'moss', 'scale': 2., 'relief': .2, 'mask': {'where': 'hollows', 'amount': .45, 'width': .015, 'cells': [3, 3], 'breakup': 1.}})], height_scale=.035),
    'thatched_roof': _look('straw roof, greyed by rain', 1.5, [
        ('straw', {'material': 'thatch', 'seed': 5}),
        ('grey', _mark('thatch', [.03, .026, .02], [.27, .24, .19], _noise(.5, 3, .5, seed=8), opacity=.8))], height_scale=.04),
    'peeling_boards': _look('boards with old peeling paint', 1.5, [
        ('boards', {'material': 'planks', 'color': [.02, .014, .01], 'color2': [.27, .21, .155], 'seed': 5}),
        ('paint', {'material': 'paint', 'color': [.13, .27, .27], 'color2': [.24, .4, .38], 'roughness': [.8, .6], 'thickness': .05, 'mask': {'where': 'noise', 'amount': .56, 'softness': .03, 'cells': [3, 9]}}),
        ('dirt', {'material': 'dirt', 'opacity': .6, 'mask': {'where': 'hollows', 'amount': .6, 'width': .012}})], height_scale=.02),
    'stained_concrete': _look('concrete with cracks, stains and formwork joints', 2.5, [
        ('concrete', {'material': 'concrete', 'seed': 5}),
        ('joints', {'material': 'concrete', 'color': [.1, .097, .09], 'color2': [.2, .195, .185], 'thickness': -.12, 'mask': dict(_on('bricks', .5, .3, output='mask', cells=[2, 4], gap=.012, bevel=.01, shift=0., seed=5), invert=1)}),
        ('cracks', {'material': 'dirt', 'thickness': -.2, 'mask': dict(_on('cells', .025, .02, output='border', cells=[3, 3], warp=.8, seed=9), invert=1), 'opacity': .75}),
        ('stains', {'material': 'dirt', 'color': [.05, .042, .032], 'opacity': .45, 'mask': {'where': 'noise', 'amount': .42, 'softness': .4, 'cells': [9, 2]}})], height_scale=.015),
    'rusty_sheet': _look('corrugated sheet metal, rusting', 1.5, [
        ('sheet', {'material': 'corrugated', 'seed': 5}),
        ('rust', {'material': 'rust', 'relief': .05, 'mask': _noise(.5, 4, .15, seed=8)}),
        ('dirt', {'material': 'dirt', 'opacity': .5, 'mask': {'where': 'low', 'amount': .35}})], height_scale=.025),
    'mossy_paving': _look('cobblestones with sand and moss between', 1.5, [
        ('stones', {'material': 'cobblestone', 'seed': 5}),
        ('sand', {'material': 'sand', 'color': [.1, .08, .055], 'color2': [.2, .16, .115], 'relief': .05, 'mask': {'where': 'low', 'amount': .3, 'softness': .15}}),
        ('moss', {'material': 'moss', 'scale': 2., 'relief': .2, 'mask': {'where': 'low', 'amount': .36, 'softness': .2, 'cells': [2, 2], 'breakup': 1.}})], height_scale=.05),
    # ---- ground
    'forest_floor': _look('dark soil under fallen leaves and needles', 1., [
        ('soil', {'material': 'soil', 'color': [.015, .009, .005], 'color2': [.09, .055, .03]}),
        ('needles', {'material': 'needles', 'relief': .15, 'seed': 6, 'mask': {'where': 'own'}}),
        ('leaves', {'material': 'leaves', 'color': [.05, .018, .006], 'color2': [.36, .16, .055], 'level': 1, 'thickness': .15, 'relief': .25, 'seed': 5,
                    'pattern': {'type': 'leaves', 'cells': [5, 5], 'layers': 4, 'density': .75, 'size': .5, 'variation': .55}}),
        ('yellow', _mark('leaves', [.12, .06, .008], [.62, .36, .06],
                         _on('leaves', .25, .05, output='random', cells=[5, 5], layers=4, density=.75, size=.5, seed=5), pattern={'type': 'leaves', 'cells': [5, 5], 'layers': 4, 'density': .75, 'size': .5, 'variation': .55}))],
        height_scale=.04),
    'meadow': _look('grass with bare soil showing', 1., [
        ('soil', {'material': 'soil'}),
        ('grass', {'material': 'grass', 'seed': 5, 'thickness': .2, 'pattern': {'type': 'leaves', 'cells': [10, 10], 'layers': 6, 'size': .8, 'size_variation': .5, 'width': .08, 'widest': .3, 'fullness': 1., 'vein_count': 0,
                                                                              'stem': 0., 'variation': .7}, 'mask': {'where': 'own'}}),
        ('dry', _mark('grass', [.09, .06, .015], [.42, .34, .12], _on('leaves', .22, .05, output='random', cells=[10, 10], layers=6, size=.8, size_variation=.5, width=.08, widest=.3, fullness=1., vein_count=0, stem=0., seed=5),
                      pattern={'type': 'leaves', 'cells': [10, 10], 'layers': 6, 'size': .8, 'size_variation': .5, 'width': .08, 'widest': .3, 'fullness': 1., 'vein_count': 0, 'stem': 0., 'variation': .7}))],
        height_scale=.05),
    'dry_lake': _look('cracked mud with dust', 1.5, [
        ('mud', {'material': 'cracked_mud', 'seed': 5}),
        ('fine', {'material': 'cracked_mud', 'color': [.05, .035, .022], 'thickness': -.06, 'relief': 0., 'mask': dict(_on('cells', .07, .05, output='border', cells=[17, 17], warp=.4, seed=9), invert=1), 'opacity': .7}),
        ('dust', {'material': 'dust', 'color': [.3, .23, .155], 'color2': [.4, .32, .22], 'opacity': .6, 'mask': _noise(.45, 3, .4, seed=8)})], height_scale=.035),
    'puddles': _look('wet mud with standing water', 2., [
        ('mud', {'material': 'wet_mud', 'roughness': [.45, .9], 'relief': .8, 'seed': 5}),
        ('stones', {'material': 'gravel', 'relief': .3, 'mask': {'where': 'own'},
                    'pattern': {'type': 'scatter', 'cells': [9, 9], 'layers': 2, 'density': .25, 'size': .35, 'size_variation': .7, 'stretch': .75, 'value_variation': .6}}),
        ('water', {'color': [.012, .01, .007], 'roughness': [.04, .04], 'level': 1, 'thickness': -.25, 'mask': {'where': 'low', 'amount': .38, 'softness': .05, 'breakup': 0.}})], height_scale=.03),
    'gravel_path': _look('loose stones over soil', 1., [
        ('stones', {'material': 'gravel', 'seed': 5}),
        ('big', {'material': 'gravel', 'thickness': .2, 'relief': .5, 'level': 1, 'seed': 7, 'mask': {'where': 'own'},
                 'pattern': {'type': 'scatter', 'cells': [7, 7], 'layers': 2, 'density': .45, 'size': .5, 'size_variation': .6, 'stretch': .75, 'value_variation': .5}, 'detail': {'type': 'tile_noise', 'cells': [26, 26], 'amount': .15}}),
        ('dust', {'material': 'dust', 'opacity': .5, 'mask': {'where': 'low', 'amount': .4}})], height_scale=.045),
    'field': _look('ploughed furrows of dark earth', 2.5, [
        ('furrows', {'material': 'soil', 'color': [.02, .012, .007], 'color2': [.15, .095, .055], 'relief': 1., 'seed': 5,
                     'pattern': {'type': 'tile_noise', 'style': 'ripples', 'bands': 5., 'cells': [6, 6], 'octaves': 6, 'roughness': .6, 'contrast': .8},
                     'detail': {'type': 'tile_noise', 'style': 'billow', 'cells': [14, 14], 'octaves': 6, 'roughness': .65, 'warp': .4, 'contrast': 2., 'amount': .4}}),
        ('straw', {'material': 'needles', 'color': [.12, .08, .03], 'color2': [.45, .33, .15], 'relief': .1, 'mask': {'where': 'own'},
                   'pattern': {'type': 'leaves', 'cells': [10, 10], 'layers': 2, 'density': .3, 'size': .5, 'width': .05, 'vein_count': 0, 'stem': 0., 'variation': .5}})], height_scale=.06),
    'beach': _look('rippled sand with pebbles and shells', 1.5, [
        ('sand', {'material': 'sand', 'seed': 5}),
        ('damp', {'material': 'sand', 'color': [.2, .135, .075], 'color2': [.33, .24, .15], 'roughness': [.6, .5], 'relief': 0., 'seed': 5, 'mask': _noise(.4, 2, .4, seed=8)}),
        ('pebbles', {'material': 'gravel', 'color': [.12, .11, .1], 'color2': [.7, .66, .6], 'relief': .3, 'mask': {'where': 'own'},
                     'pattern': {'type': 'scatter', 'cells': [12, 12], 'density': .25, 'size': .3, 'size_variation': .7, 'stretch': .7, 'value_variation': .6}})], height_scale=.02),
}
