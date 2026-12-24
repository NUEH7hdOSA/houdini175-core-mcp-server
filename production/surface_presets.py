"""Ready materials of the surface block: linear colours, roughness, metalness, relief and a pattern.  Data only."""


def _m(about, color, color2, roughness, metallic, relief, pattern, detail=None):
    return {'about': about, 'color': color, 'color2': color2, 'roughness': roughness, 'metallic': metallic, 'relief': relief,
            'pattern': pattern, 'detail': detail}


def _noise(cells, octaves=5, **more):
    return dict({'type': 'tile_noise', 'cells': [cells, cells], 'octaves': octaves}, **more)


# color belongs to the dark (low) parts of the pattern, color2 and the second roughness to the bright (high) ones.
MATERIALS = {
    'steel': _m('clean grey steel', [.42, .43, .45], [.56, .57, .58], [.38, .28], 1., .02, _noise(8)),
    'brushed_metal': _m('metal with fine brushed lines', [.45, .45, .46], [.62, .62, .63], [.42, .26], 1., .04,
                        {'type': 'tile_noise', 'cells': [2, 128], 'octaves': 3, 'roughness': .7}),
    'iron': _m('dark cast iron', [.1, .1, .105], [.2, .2, .2], [.7, .5], 1., .12, _noise(24, roughness=.65)),
    'gold': _m('worn gold', [.75, .43, .12], [1., .74, .32], [.4, .2], 1., .03, _noise(6)),
    'copper': _m('copper', [.62, .24, .13], [.95, .5, .35], [.42, .24], 1., .03, _noise(6)),
    'rust': _m('orange brown rust', [.055, .014, .005], [.36, .11, .022], [.95, .8], 0., .3, _noise(12, 7, roughness=.65, warp=.3),
               {'type': 'cells', 'cells': [40, 40], 'amount': .25}),
    'verdigris': _m('green copper rust', [.05, .19, .15], [.24, .5, .4], [.95, .8], 0., .2, _noise(14, 6, roughness=.6)),
    'paint': _m('painted coat, set color and color2', [.05, .13, .3], [.065, .16, .35], [.45, .35], 0., .03, _noise(10)),
    'plastic': _m('smooth plastic', [.1, .1, .11], [.12, .12, .13], [.45, .38], 0., .03, _noise(64, 2)),
    'rubber': _m('dull black rubber', [.015, .015, .016], [.032, .032, .033], [.95, .82], 0., .1, _noise(48, 3)),
    'concrete': _m('grey concrete with pores', [.17, .165, .155], [.36, .35, .33], [.95, .82], 0., .25, _noise(5, 8, roughness=.6),
                   {'type': 'scatter', 'cells': [28, 28], 'density': .5, 'size': .25, 'amount': -.35}),
    'plaster': _m('light wall plaster', [.56, .53, .47], [.74, .71, .65], [.95, .88], 0., .2, _noise(14, 6, roughness=.55, warp=.2)),
    'stone': _m('rough grey rock', [.085, .08, .075], [.36, .34, .31], [.95, .78], 0., .7, _noise(4, 8, style='ridged', roughness=.55, warp=.4),
                _noise(20, 5, amount=.3)),
    'cobblestone': _m('rounded paving stones', [.045, .04, .035], [.33, .31, .28], [.98, .72], 0., .8,
                      {'type': 'cells', 'cells': [8, 8], 'output': 'stones', 'jitter': .8}, _noise(24, 5, amount=.15)),
    'marble': _m('polished marble with veins', [.8, .79, .77], [.13, .13, .14], [.12, .2], 0., .01,
                 _noise(2, 4, style='ridged', roughness=.35, warp=.8, contrast=1.)),
    'brick': _m('red bricks with mortar', [.3, .28, .25], [.36, .09, .045], [.96, .84], 0., .7,
                {'type': 'bricks', 'cells': [6, 16]}, _noise(32, 5, amount=.2)),
    'tiles': _m('glazed square tiles', [.13, .125, .115], [.62, .65, .64], [.85, .12], 0., .5,
                {'type': 'bricks', 'cells': [6, 6], 'shift': 0., 'gap': .05, 'bevel': .05, 'variation': .06}),
    'wood': _m('wood grain running up the image', [.11, .045, .016], [.37, .19, .08], [.75, .5], 0., .15,
               {'type': 'tile_noise', 'cells': [10, 1], 'octaves': 4, 'warp': .12, 'bands': 3., 'style': 'bands', 'contrast': .9},
               {'type': 'tile_noise', 'cells': [128, 4], 'octaves': 3, 'amount': .45}),
    'planks': _m('wooden boards', [.035, .015, .006], [.36, .185, .08], [.85, .55], 0., .45,
                 {'type': 'bricks', 'cells': [2, 8], 'gap': .03, 'bevel': .03, 'round': .01, 'variation': .5},
                 {'type': 'tile_noise', 'cells': [4, 128], 'octaves': 4, 'amount': .4}),
    'fabric': _m('plain woven cloth', [.035, .05, .1], [.17, .22, .36], [1., .9], 0., .5, {'type': 'weave', 'cells': [48, 48]}),
    'denim': _m('blue twill', [.012, .022, .06], [.11, .19, .38], [1., .9], 0., .5,
                {'type': 'weave', 'cells': [64, 64], 'pattern': 'twill', 'fuzz': .5}),
    'leather': _m('brown grained leather', [.045, .016, .007], [.2, .08, .035], [.75, .45], 0., .35,
                  {'type': 'cells', 'cells': [36, 36], 'output': 'stones'}, _noise(10, 5, amount=.35)),
    'soil': _m('dry earth', [.035, .02, .011], [.2, .125, .07], [1., .92], 0., .6, _noise(10, 8, roughness=.7),
               {'type': 'scatter', 'cells': [24, 24], 'layers': 3, 'size': .35, 'amount': .3}),
    'sand': _m('fine sand with ripples', [.4, .29, .17], [.66, .52, .34], [1., .92], 0., .3,
               {'type': 'tile_noise', 'cells': [1, 3], 'octaves': 2, 'style': 'bands', 'bands': 5., 'warp': .15, 'contrast': .8},
               _noise(100, 2, amount=.3)),
    'snow': _m('soft snow', [.72, .78, .87], [.92, .94, .97], [.85, .7], 0., .3, _noise(5, 6, roughness=.4)),
    'moss': _m('green moss', [.012, .025, .004], [.11, .19, .03], [1., .95], 0., .5, _noise(40, 5, style='billow', roughness=.7, contrast=2.)),
    'dust': _m('grey brown dust', [.22, .19, .15], [.33, .29, .24], [1., .95], 0., .04, _noise(40, 4, roughness=.7)),
    'dirt': _m('dark grime', [.012, .009, .006], [.055, .04, .026], [.98, .85], 0., .06, _noise(20, 6, roughness=.65)),
}
