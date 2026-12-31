"""Worked sop_graph_job requests for common goals, served by the sop_graph_examples tool (no Houdini).

Each example is a complete request that passes sop_graph_estimate (test_recipes checks every one), with the steps
it follows and what to change for your own model.  Generic shapes only: a box stands in for a body.
Python 2.7 and 3 compatible, no Houdini imports.
"""
import copy
import io
import json
import os


def _link(src, dst, slot=0):
    return {'src': src, 'dst': dst, 'input': slot}


def _chain(*ids):
    return [_link(a, b) for a, b in zip(ids, ids[1:])]


CLOTH_DRAPE = {
    'goal': 'Drape a cloth over a body, let it settle, clean it and deliver a GLB.',
    'steps': [
        'A flat grid (XZ plane, normal +Y) raised above the body; remesh gives even triangles that drape without '
        'grid artefacts (declare max_points).',
        'The body is input 1 of sim_cloth: a static collider (<=5000 points; here a box standing in for a torso).',
        'drape 1 settles the cloth gently (Vellum Drape).',
        'A second sim_cloth after the first starts from the settled shape (it becomes the rest shape), so it only '
        'relaxes leftover stretch (give it the same body on input 1, or the cloth falls off); at most 2 simulation nodes per job. Post-Process (smooth, thicken, subdivide) '
        'goes on the last one, because thicken triples and subdivide multiplies the points a next sim would get.',
        'fuse + clean tidy the result; delivery hip_bgeo_glb adds a verified static GLB of the output node.',
    ],
    'adapt': 'Replace the box with your body (file_import or job_output, <=5000 points); keep the cloth <=4000 '
             'points; carry skin weights through the solve with keep_attributes boneCapture.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'sheet', 'type': 'grid', 'params': {'size': [1.4, 1.4], 'rows': 20, 'cols': 20}},
            {'id': 'raise', 'type': 'xform', 'params': {'translate': [0, 1.75, 0]}},
            {'id': 'even', 'type': 'remesh', 'params': {'target_edge': 0.06, 'iterations': 2, 'max_points': 2000}},
            {'id': 'body', 'type': 'box', 'params': {'size': [0.5, 1.5, 0.3], 'center': [0, 0.75, 0]}},
            {'id': 'drape', 'type': 'sim_cloth', 'params': {'frame': 72, 'drape': 1, 'self_collisions': 0,
                                                            'thickness': 0.005, 'bend_stiffness': 0.05}},
            {'id': 'settle', 'type': 'sim_cloth', 'params': {'frame': 24, 'self_collisions': 0, 'thickness': 0.005,
                                                             'bend_stiffness': 0.05, 'smooth': 0.5, 'thicken': 1}},
            {'id': 'weld', 'type': 'fuse', 'params': {'distance': 0.001}},
            {'id': 'tidy', 'type': 'clean', 'params': {}},
        ],
        'connections': _chain('sheet', 'raise', 'even', 'drape') + [_link('body', 'drape', 1)]
                       + _chain('drape', 'settle', 'weld', 'tidy') + [_link('body', 'settle', 1)],
        'output': 'tidy',
    },
}

CLOTH_PINNED = {
    'goal': 'Lay a cloth over a shoulder or edge with one end pinned so the rest falls over the body (a cape or '
            'apron), GLB.',
    'steps': [
        'The grid (XZ plane) lies just above the top of the body and reaches out past its front face.',
        'group_box catches the back row of points (element point; make the box a little larger than the row). '
        'sim_cloth pin_group is that group_box node id; pinned cloth needs self_collisions 0.',
        'The body is input 1; the free part falls over its front edge and hangs against it. ground 0 because '
        'nothing should fall to the floor.',
        'An empty pin group stops the job (it still uses a job), so check the box against the grid: here the '
        'back row is at z = 0.45 - 0.6 = -0.15, y = 2.03.',
    ],
    'adapt': 'Use attach_group instead of pin_group to hold points to the body itself (needs input 1, see '
             'cloth_attach); use stitch_group + stitch_target to sew two edges (see cloth_stitch).',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'panel', 'type': 'grid', 'params': {'size': [0.6, 1.2], 'rows': 30, 'cols': 16}},
            {'id': 'place', 'type': 'xform', 'params': {'translate': [0, 2.03, 0.45]}},
            {'id': 'back_edge', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 2.03, -0.15],
                                                                 'size': [1, 0.1, 0.04]}},
            {'id': 'body', 'type': 'box', 'params': {'size': [0.5, 1.5, 0.3], 'center': [0, 1.25, 0]}},
            {'id': 'hang', 'type': 'sim_cloth', 'params': {'frame': 48, 'ground': 0, 'self_collisions': 0,
                                                           'pin_group': 'back_edge', 'thickness': 0.005}},
        ],
        'connections': _chain('panel', 'place', 'back_edge', 'hang') + [_link('body', 'hang', 1)],
        'output': 'hang',
    },
}

CLOTH_ATTACH = {
    'goal': 'Hold a skirt-like tube of cloth to a body at its top ring, let it settle and thicken it, GLB.',
    'steps': [
        'An open tube (caps 0) a little larger than the body; remesh for even triangles.',
        'group_box catches the top ring (element point); attach_group holds those points to the nearest place '
        'of the input-1 body, keeping their starting gap (they move with the body, unlike pin_group).',
        'One sim_cloth with drape 1 is enough for attached or stitched cloth: a settle pass would need its groups '
        'again, so keep Post-Process (thicken, smooth) on this one.',
        'Input points x frame <= 150000: with remesh the declared max_points counts (sop_graph_estimate shows '
        'max_frame).',
    ],
    'adapt': 'Use your body mesh (<=5000 points) on input 1 and your garment on input 0; keep_attributes '
             'boneCapture keeps skin weights.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'skirt', 'type': 'tube', 'params': {'radius': [0.24, 0.24], 'height': 0.5, 'center': [0, 0.9, 0],
                                                       'rows': 12, 'cols': 40, 'caps': 0}},
            {'id': 'even', 'type': 'remesh', 'params': {'target_edge': 0.04, 'iterations': 2, 'max_points': 1500}},
            {'id': 'waist', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 1.15, 0],
                                                            'size': [0.6, 0.04, 0.6]}},
            {'id': 'body', 'type': 'tube', 'params': {'radius': [0.2, 0.2], 'height': 1.2, 'center': [0, 0.6, 0],
                                                      'rows': 2, 'cols': 32, 'caps': 1}},
            {'id': 'drape', 'type': 'sim_cloth', 'params': {'frame': 72, 'drape': 1, 'thickness': 0.005,
                                                            'bend_stiffness': 0.05, 'attach_group': 'waist',
                                                            'thicken': 1, 'smooth': 0.5}},
            {'id': 'weld', 'type': 'fuse', 'params': {'distance': 0.001}},
            {'id': 'tidy', 'type': 'clean', 'params': {}},
        ],
        'connections': _chain('skirt', 'even', 'waist', 'drape') + [_link('body', 'drape', 1)]
                       + _chain('drape', 'weld', 'tidy'),
        'output': 'tidy',
    },
}

CLOTH_STITCH = {
    'goal': 'Sew two cloth panels together along one edge (a pouch or bag seam) and let it fall onto the ground.',
    'steps': [
        'Two grids a little apart, merged and remeshed; one group_box per edge to sew (element point).',
        'stitch_group ties each of its points to the nearest stitch_target point; stitch_rest_scale 0 pulls the '
        'seam shut (it stops at about 2 x thickness). With no body on input 1 the sewn pair falls and lies flat '
        'on the ground.',
        'Both groups must be upstream of sim_cloth, so chain the two group_box nodes one after the other.',
    ],
    'adapt': 'Sew more edges with group_combine (or) of several group_box nodes; add a body on input 1 to sew '
             'around it.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'panel_a', 'type': 'grid', 'params': {'size': [0.4, 0.4], 'rows': 20, 'cols': 20}},
            {'id': 'lift_a', 'type': 'xform', 'params': {'translate': [0, 0.5, 0]}},
            {'id': 'panel_b', 'type': 'grid', 'params': {'size': [0.4, 0.4], 'rows': 20, 'cols': 20}},
            {'id': 'lift_b', 'type': 'xform', 'params': {'translate': [0, 0.56, 0]}},
            {'id': 'both', 'type': 'merge', 'params': {}},
            {'id': 'even', 'type': 'remesh', 'params': {'target_edge': 0.03, 'iterations': 2, 'max_points': 1200}},
            {'id': 'edge_a', 'type': 'group_box', 'params': {'element': 'point', 'center': [0.2, 0.5, 0],
                                                             'size': [0.03, 0.02, 0.44]}},
            {'id': 'edge_b', 'type': 'group_box', 'params': {'element': 'point', 'center': [0.2, 0.56, 0],
                                                             'size': [0.03, 0.02, 0.44]}},
            {'id': 'sew', 'type': 'sim_cloth', 'params': {'frame': 48, 'thickness': 0.005, 'stitch_group': 'edge_a',
                                                          'stitch_target': 'edge_b', 'stitch_rest_scale': 0}},
            {'id': 'weld', 'type': 'fuse', 'params': {'distance': 0.001}},
            {'id': 'tidy', 'type': 'clean', 'params': {}},
        ],
        'connections': _chain('panel_a', 'lift_a') + _chain('panel_b', 'lift_b')
                       + [_link('lift_a', 'both', 0), _link('lift_b', 'both', 1)]
                       + _chain('both', 'even', 'edge_a', 'edge_b', 'sew', 'weld', 'tidy'),
        'output': 'tidy',
    },
}

CLOTH_LAYER = {
    'goal': 'Settle a finely meshed outer garment over a body or an inner layer, holding its top softly, then take out the '
            'stretch without cutting into the layer below.',
    'steps': [
        'group_box catches the top ring; pin_falloff lets the hold fade out over 0.08 m below it instead of ending at once '
        '(or name your own 0-1 point attribute in pin_strength).',
        'proxy_points 800 solves a light copy of the 1536-point cloth and carries every input point along; the parts of a '
        'merged outfit share the light points, and seams in the reply gives the gap where two parts touched at the start.',
        'sim_solver then restores the edge lengths of the original cloth (input 2, the cloth before the drape) and keeps '
        'every point collide_gap outside the lower layer (input 1), frame by frame.',
        'Read cloth in the reply: pins (fixed, partial, free, how far they moved), edges.max_stretch, motion.settled, '
        'contacts.crossings and points_inside (0 when nothing cuts into the lower layer).',
    ],
    'adapt': 'Do one layer per job from the inside out: merge the body and the finished inner layer (job_output) into the '
             'lower layer of the next (<=5000 points, faces outward). keep_attributes boneCapture keeps skin weights. If '
             'edges.over_5_percent (a 0-1 share) stays high near folds, raise proxy_points or stretch_iterations.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'skirt', 'type': 'tube', 'params': {'radius': [0.24, 0.3], 'height': 0.6, 'center': [0, 0.85, 0],
                                                       'rows': 32, 'cols': 48, 'caps': 0}},
            {'id': 'fine', 'type': 'triangulate', 'params': {}},
            {'id': 'waist', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 1.15, 0],
                                                            'size': [0.8, 0.02, 0.8]}},
            {'id': 'body', 'type': 'tube', 'params': {'radius': [0.2, 0.26], 'height': 1.2, 'center': [0, 0.6, 0],
                                                      'rows': 12, 'cols': 40, 'caps': 1}},
            {'id': 'drape', 'type': 'sim_cloth', 'params': {'frame': 48, 'ground': 0, 'self_collisions': 0,
                                                            'thickness': 0.005, 'pin_group': 'waist', 'pin_falloff': 0.08,
                                                            'proxy_points': 800}},
            {'id': 'settle', 'type': 'sim_solver', 'params': {'frame': 6, 'pin_group': 'waist', 'pin_falloff': 0.08,
                                                              'collide_gap': 0.004, 'stretch_iterations': 10}},
        ],
        'connections': _chain('skirt', 'fine', 'waist', 'drape', 'settle')
                       + [_link('body', 'drape', 1), _link('body', 'settle', 1), _link('waist', 'settle', 2)],
        'output': 'settle',
    },
}

BODY_HANG = {
    'goal': 'Hang a filled closed shape (cushion, bag) by its top, and let a detailed strap with a hard buckle follow it, GLB.',
    'steps': [
        'group_box catches the top of the closed shape; sim_softbody interior struts fills it, pin_group holds the top '
        '(self_collisions 0), ground 0 lets it hang.',
        'Read body in the reply: pins.fixed and fixed_max_move (0), struts, volume.ratio, faces.folded_edges, self_intersections, '
        'motion.settled. Raise strut_stiffness or struts_per_point when it loses volume or folds.',
        'shape_follow carries the strap (input 0) from the shape before (input 1) to the shape after (input 2). rigid_group is '
        'the buckle, which only turns and moves; pin_group holds the upper end; the falloffs blend the strap into both.',
        'Read shape_follows: rigid.max_distance_change (0), joints (gap between strap and buckle before and after), '
        'edges.max_stretch.',
    ],
    'adapt': 'Use a light closed copy of your model (<=4000 points, faces outward) for the simulation and your detailed parts on '
             'input 0. Parts of an earlier job come in with job_output. Separate hard pieces: rigid_pieces connected or name.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'bag', 'type': 'sphere', 'params': {'radius': 0.4, 'center': [0, 2, 0], 'rows': 20, 'cols': 24}},
            {'id': 'top', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 2.4, 0], 'size': [1, 0.16, 1]}},
            {'id': 'hang', 'type': 'sim_softbody', 'params': {'frame': 48, 'ground': 0, 'self_collisions': 0, 'thickness': 0.005,
                                                              'interior': 'struts', 'strut_stiffness': 300,
                                                              'pin_group': 'top'}},
            {'id': 'strap', 'type': 'box', 'params': {'size': [0.08, 0.7, 0.01], 'center': [0, 2, 0.42]}},
            {'id': 'fine', 'type': 'remesh', 'params': {'target_edge': 0.03, 'max_points': 2000}},
            {'id': 'buckle', 'type': 'box', 'params': {'size': [0.12, 0.08, 0.03], 'center': [0, 1.9, 0.42]}},
            {'id': 'parts', 'type': 'merge', 'params': {}},
            {'id': 'hard', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 1.9, 0.42], 'size': [0.14, 0.1, 0.1]}},
            {'id': 'upper', 'type': 'group_box', 'params': {'element': 'point', 'center': [0, 2.35, 0.42],
                                                            'size': [0.14, 0.04, 0.1]}},
            {'id': 'follow', 'type': 'shape_follow', 'params': {'rigid_group': 'hard', 'rigid_pieces': 'whole',
                                                                'rigid_falloff': 0.08, 'pin_group': 'upper',
                                                                'pin_falloff': 0.05, 'joint_distance': 0.04}},
            {'id': 'all', 'type': 'merge', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {}},
        ],
        'connections': _chain('bag', 'top', 'hang') + _chain('strap', 'fine')
                       + [_link('fine', 'parts', 0), _link('buckle', 'parts', 1)] + _chain('parts', 'hard', 'upper', 'follow')
                       + [_link('bag', 'follow', 1), _link('hang', 'follow', 2), _link('hang', 'all', 0), _link('follow', 'all', 1),
                          _link('all', 'shade')],
        'output': 'shade',
    },
}

SCULPT_FORM = {
    'goal': 'Build a creature-like head from volumes, then sculpt it with symmetric brush strokes and a mask, with pictures.',
    'steps': [
        'voxel_build melts two rough shapes together (blend) into one even mesh; voxel_remesh can do it again after big changes.',
        'sculpt runs its strokes in order: dig the eye sockets, raise a brow, cut a groove for the mouth, mask the top and inflate '
        'the rest a little, smooth. symmetry x repeats each stroke on the other side; a path that starts a little across the '
        'mirror plane (the mouth) leaves no gap in the middle.',
        'Read sculpts: warnings first, then for each stroke touched (points) and max_move (m).',
        'turntable gives contact_sheet.png with the shape from several sides: look at it, change the strokes, send it again.',
    ],
    'adapt': 'Start from your own mesh with job_output or file_import and voxel_remesh. Keep radius above 3 edges of the mesh. For '
             'more than 40 strokes chain another sculpt node.',
    'request': {
        'nodes': [
            {'id': 'skull', 'type': 'sphere', 'params': {'radius': 0.5, 'center': [0, 0.2, 0], 'rows': 24, 'cols': 32}},
            {'id': 'jaw', 'type': 'sphere', 'params': {'radius': 0.32, 'center': [0, -0.2, 0.2], 'rows': 24, 'cols': 32}},
            {'id': 'head', 'type': 'voxel_build', 'params': {'operation': 'add', 'blend': 0.12, 'voxel_size': 0.02, 'smooth': 4}},
            {'id': 'form', 'type': 'sculpt', 'params': {'symmetry': 'x', 'strokes': [
                {'brush': 'dig', 'path': [[0.18, 0.18, 0.48]], 'radius': 0.14, 'strength': 0.08},
                {'brush': 'raise', 'path': [[0.05, 0.3, 0.5], [0.2, 0.36, 0.45], [0.33, 0.28, 0.36]], 'radius': 0.08,
                 'strength': 0.05, 'taper': 0.5},
                {'brush': 'raise', 'path': [[0, 0.26, 0.52], [0, 0.0, 0.56]], 'radius': 0.12, 'strength': 0.07, 'taper': 0.8},
                {'brush': 'groove', 'path': [[-0.1, -0.19, 0.52], [0, -0.2, 0.55], [0.12, -0.19, 0.5], [0.2, -0.15, 0.42]], 'radius': 0.07,
                 'strength': 0.04, 'falloff': 'sharp', 'taper': 0.4},
                {'brush': 'mask', 'path': [[0, 0.75, 0]], 'radius': 0.6, 'strength': 1},
                {'brush': 'inflate', 'path': [[0.3, -0.05, 0.35]], 'radius': 0.16, 'strength': 0.04, 'mask': 'outside'},
                {'brush': 'smooth', 'path': [[0, 0, 0]], 'radius': 2, 'strength': 0.4, 'snap': 0, 'through': 1, 'iterations': 2},
            ]}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
        ],
        'connections': [_link('skull', 'head', 0), _link('jaw', 'head', 1)] + _chain('head', 'form', 'shade'),
        'output': 'shade',
        'render': {'camera': {'position': [0.35, 0.3, 2.4], 'look_at': [0, 0.05, 0]}, 'light': {'position': [1, 3, 5]},
                   'resolution': [320, 320], 'turntable': 4},
    },
}

SHAPE_KEYS = {
    'goal': 'Keep two sculpted changes of a head (width, chin) as named shapes and apply them at any strength, at 0, 50 and 100 % '
            'in one job; the shapes can become GLB shape keys.',
    'steps': [
        'One base mesh, then one branch per change; sculpt keeps points and faces, which shape_save needs.',
        'The shape_save nodes form a chain: input 0 the one before, input 1 the end of the branch.',
        'shape_apply adds the shapes times weights. wedge moves the slider w_face_wide through 0, 0.5 and 1.',
        'Read shape_keys: warnings (faces turned over, folded, collapsed) and safe_share, the share of the weights without them.',
    ],
    'adapt': 'Use your own mesh with job_output or file_import. To see where a change is, end a job with shape_compare (input 0 '
             'before, input 1 after) and render. For GLB shape keys send this output to assembly_job with '
             'morphs {"prefix": "morph_"}, or a rigged part with morphs {"from": {"job", "sha256"}}.',
    'request': {
        'delivery': 'hip_bgeo',
        'nodes': [
            {'id': 'head', 'type': 'sphere', 'params': {'radius': 0.5, 'rows': 24, 'cols': 32}},
            {'id': 'wide', 'type': 'sculpt', 'params': {'symmetry': 'x', 'strokes': [
                {'brush': 'raise', 'path': [[0.48, 0, 0.1]], 'radius': 0.35, 'strength': 0.08}]}},
            {'id': 'chin', 'type': 'sculpt', 'params': {'strokes': [
                {'brush': 'raise', 'path': [[0, -0.4, 0.3]], 'radius': 0.25, 'strength': 0.07}]}},
            {'id': 'save_wide', 'type': 'shape_save', 'params': {'name': 'face_wide'}},
            {'id': 'save_chin', 'type': 'shape_save', 'params': {'name': 'chin_long'}},
            {'id': 'person', 'type': 'shape_apply', 'params': {'weights': {'face_wide': 0.5, 'chin_long': 1}, 'keep_shapes': 1}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
        ],
        'connections': [_link('head', 'wide'), _link('head', 'chin'), _link('head', 'save_wide', 0), _link('wide', 'save_wide', 1),
                        _link('save_wide', 'save_chin', 0), _link('chin', 'save_chin', 1)]
                       + _chain('save_chin', 'person', 'shade'),
        'output': 'shade',
        'wedge': {'node': 'person', 'parm': 'w_face_wide', 'start': 0, 'end': 1, 'count': 3},
    },
}

BAKE_DETAIL = {
    'goal': 'Give a light mesh automatic uv and the pores, folds, shading and worn edges of a detailed one as normal, AO and '
            'colour maps, GLB.',
    'steps': [
        'The high branch (form, folds, pores) need not feed the output: bake.high names its end. sculpt_detail nodes at that end '
        'are drawn per texel, so the pores are far finer than the mesh.',
        'The light branch from the same shape: polyreduce, uv_auto, normal. It is the output and bake.low.',
        'bake writes artifacts/bake/<map>.png. color, roughness and metallic follow the shape: bare metal where edges are worn, '
        'dirt in the hollows (bake.wear).',
        'Read bake in the reply: warnings, texel_size (details want 4 texels or more), missed (0), uv_overlap (0; lower merge_threshold of uv_auto otherwise).',
        'The material uses the maps as bake_<map>, so the picture and the HIP show them.',
    ],
    'adapt': 'Put your sculpted or remeshed shape in place of block and cut. For a DirectX normal map set flip_green 1. Final maps: '
             'resolution 1024. Without wear leave color, roughness and metallic out of maps.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'block', 'type': 'box', 'params': {'size': [0.8, 0.8, 0.8]}},
            {'id': 'ball', 'type': 'sphere', 'params': {'radius': 0.42, 'center': [0.4, 0.4, 0.4], 'rows': 24, 'cols': 32}},
            {'id': 'cut', 'type': 'voxel_build', 'params': {'operation': 'subtract', 'voxel_size': 0.025, 'blend': 0.03}},
            {'id': 'dents', 'type': 'sculpt_detail', 'params': {'pattern': 'noise', 'size': 0.15, 'depth': 0.008}},
            {'id': 'pores', 'type': 'sculpt_detail', 'params': {'pattern': 'pores', 'size': 0.03, 'depth': 0.003}},
            {'id': 'light', 'type': 'polyreduce', 'params': {'percentage': 15}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
        ],
        'connections': [_link('block', 'cut', 0), _link('ball', 'cut', 1)] + _chain('cut', 'dents', 'pores')
                       + _chain('cut', 'light', 'uv', 'shade'),
        'output': 'shade',
        'bake': {'high': 'pores', 'resolution': 512, 'maps': ['normal', 'ao', 'curvature', 'color', 'roughness', 'metallic'],
                 'edge_width': 0.05, 'wear': {'base_color': [0.05, 0.12, 0.16], 'edge_color': [0.7, 0.68, 0.65], 'edge_metallic': 1}},
        'materials': [{'id': 'painted', 'base_color_texture': 'bake_color', 'roughness_texture': 'bake_roughness',
                       'metallic_texture': 'bake_metallic', 'normal_texture': 'bake_normal'}],
        'output_material': 'painted',
        'render': {'camera': {'position': [1.6, 1.3, 1.9], 'look_at': [0, 0, 0]}, 'resolution': [480, 480]},
    },
}

UV_LAYOUTS = {
    'goal': 'Automatic uv for a shape: seams, islands and packing, several patterns, the best one kept, and a page to compare them.',
    'steps': [
        'A smooth shape is welded into one mesh by voxel_remesh; polyreduce makes it light. Put uv_auto after the last node that changes the shape, normal after it.',
        'tries 6 makes the patterns of seed 0 to 5 and keeps the one with the best score.',
        'Read sculpts (the uv_auto entry): usage, overlap, stretched, islands, patterns, warnings.',
        'Then uv_view {"job": the job id, "node": "uv"} opens the page for the user: 2D map and 3D model, click to find a place in both, reroll.',
        'When the user chose a pattern, send the job again with its seed and tries 1.',
    ],
    'adapt': 'Put your own shape in place of body, arm and whole. Fewer islands: merge_threshold 0.4 to 0.5. Hard-edged parts: leave voxel_remesh and polyreduce out.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'body', 'type': 'sphere', 'params': {'radius': 0.5, 'rows': 24, 'cols': 32}},
            {'id': 'arm', 'type': 'sphere', 'params': {'radius': 0.28, 'center': [0.5, 0.3, 0.1], 'rows': 20, 'cols': 24}},
            {'id': 'whole', 'type': 'voxel_build', 'params': {'voxel_size': 0.03, 'blend': 0.08}},
            {'id': 'light', 'type': 'polyreduce', 'params': {'percentage': 40}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {'tries': 6}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
        ],
        'connections': [_link('body', 'whole', 0), _link('arm', 'whole', 1)] + _chain('whole', 'light', 'uv', 'shade'),
        'output': 'shade',
    },
}

RIGID_DROP = {
    'goal': 'Drop boxes and balls onto the ground so they collide and come to rest, with a contact report.',
    'steps': [
        'Give every piece its own name (name node) before the merge, so sim_rigid pieces name reports contacts '
        'by those names (pieces connected names them piece0, piece1...).',
        'group_box around the balls (element primitive) is sphere_group: those pieces collide as spheres.',
        'sim_rigid: ground at y=0, frame is the end frame at 24 fps, substeps 4-10 for fewer pieces sinking '
        'into each other; pieces x frame x substeps <= 120000 (sop_graph_estimate shows max_pieces).',
        'The reply adds pieces, moving, contacts (pairs that came within 0.01 m), first_contact_frames, '
        'end_intersections (pairs still overlapping > 0.005 m at the end) and max_penetration (m).',
    ],
    'adapt': 'For fracture pieces: box -> scatter (cell points) -> voronoifracture (input 1 the points; it names '
             'the pieces, reported as piece<n>) -> sim_rigid pieces name. A static_group keeps walls still; input 1 '
             'adds a static collider (its own polygons, e.g. a tilted box as a ramp; reported as collider).',
    'request': {
        'nodes': [
            {'id': 'crate_a', 'type': 'box', 'params': {'size': [0.4, 0.4, 0.4], 'center': [0, 1, 0]}},
            {'id': 'name_a', 'type': 'name', 'params': {'name': 'crate_a'}},
            {'id': 'crate_b', 'type': 'box', 'params': {'size': [0.3, 0.3, 0.3], 'center': [0.1, 1.8, 0.05]}},
            {'id': 'name_b', 'type': 'name', 'params': {'name': 'crate_b'}},
            {'id': 'ball', 'type': 'sphere', 'params': {'radius': 0.2, 'center': [1.5, 1.2, 0], 'rows': 12,
                                                        'cols': 16}},
            {'id': 'name_ball', 'type': 'name', 'params': {'name': 'ball'}},
            {'id': 'all', 'type': 'merge', 'params': {}},
            {'id': 'balls', 'type': 'group_box', 'params': {'element': 'primitive', 'center': [1.5, 1.2, 0],
                                                            'size': [0.6, 0.6, 0.6], 'partial': 0}},
            {'id': 'drop', 'type': 'sim_rigid', 'params': {'frame': 72, 'substeps': 6, 'pieces': 'name',
                                                           'sphere_group': 'balls', 'bounce': 0.2}},
        ],
        'connections': _chain('crate_a', 'name_a') + _chain('crate_b', 'name_b') + _chain('ball', 'name_ball')
                       + [_link('name_a', 'all', 0), _link('name_b', 'all', 1), _link('name_ball', 'all', 2)]
                       + _chain('all', 'balls', 'drop'),
        'output': 'drop',
    },
}

LOD = {
    'goal': 'Make levels of detail (LOD) with PolyReduce and export each one.',
    'steps': [
        'Chain polyreduce nodes: each keeps a percentage of its input (50 then 50 = 25% of the original). Every '
        'node must feed the output, so chain them rather than branch.',
        'preserve_quads 1 keeps quads where it can; target poly_count / pt_count with count instead of '
        'percentage for an exact budget.',
        'exports writes the intermediate LOD as its own file (ROP Geometry, read back); the output node goes to '
        'HIP/BGEO/GLB with delivery hip_bgeo_glb.',
    ],
    'adapt': 'Start from file_import or job_output for your own model; boundary_weight and seam_weight keep '
             'borders and UV seams.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'model', 'type': 'test_rubbertoy', 'params': {}},
            {'id': 'lod1', 'type': 'polyreduce', 'params': {'target': 'poly_percent', 'percentage': 50,
                                                            'preserve_quads': 1}},
            {'id': 'lod2', 'type': 'polyreduce', 'params': {'target': 'poly_percent', 'percentage': 50,
                                                            'preserve_quads': 1}},
        ],
        'connections': _chain('model', 'lod1', 'lod2'),
        'output': 'lod2',
        'exports': [{'name': 'lod1', 'node': 'lod1', 'format': 'obj'}],
    },
}

QUAD_LIGHT = {
    'goal': 'Take polygons away without changing the look: still quads, same outline, uv, materials and shading.',
    'steps': [
        'Model or load the shape first; uv_auto and normal before quad_reduce, because it carries uv and normals over.',
        'quad_reduce goal look finds the smallest number of faces within max_deviation (percent of the longest side) by itself; '
        'goal count with count asks for a number instead.',
        'Read quad_reduces in the reply: warnings, faces before and after, after.quad_share, deviation.max_percent and uv_shift.',
    ],
    'adapt': 'Replace the first nodes with file_import or job_output of your model (at most 20000 points; a triangulated GLB or FBX is put '
             'back into quads). Lower max_deviation for close-ups, raise it for models seen from afar, and name a group of points as '
             'detail_group to keep more faces there.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'rough', 'type': 'box', 'params': {'size': [1.0, 1.4, 0.8]}},
            {'id': 'round', 'type': 'subdivide', 'params': {'iterations': 3}},
            {'id': 'finer', 'type': 'subdivide', 'params': {'iterations': 1}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {}},
            {'id': 'light', 'type': 'quad_reduce', 'params': {'max_deviation': 0.5}},
        ],
        'connections': _chain('rough', 'round', 'finer', 'uv', 'shade', 'light'),
        'output': 'light',
    },
}

SURFACE_FIT = {
    'goal': 'Fit a ring (bracelet, belt, collar) modelled at the origin around a limb, keeping its cross section, and read '
            'the gap all around, GLB.',
    'steps': [
        'Model the ring around the origin, its axis along Y; the guide is a circle through the middle of its cross '
        'sections, with one point per section of the ring.',
        'surface_fit input 0 the ring, input 1 the body, input 2 the guide. origin and orient place the ring: the '
        'position and quaternion of an attachment point; the frame axis (axis y) must run inside the limb.',
        'surface_fits in the reply has gap_min / gap_max around the ring, the gap at each guide point and the contacts.',
        'surface_fit drops normals, so normal follows it.',
    ],
    'adapt': 'Replace limb with your body (file_import or job_output) and origin / orient with your attachment point; '
             'follow_skin 1 also copies boneCapture when the body has it. A strip lying on a surface: an open curve as '
             'the guide and method nearest.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'ring', 'type': 'torus', 'params': {'radius': [0.1, 0.006], 'rows': 8, 'cols': 48}},
            {'id': 'limb', 'type': 'sphere', 'params': {'radius': 0.5, 'rows': 24, 'cols': 32, 'scale': [0.14, 1, 0.1],
                                                        'center': [0, 1, 0]}},
            {'id': 'guide', 'type': 'circle', 'params': {'radius': [0.1, 0.1], 'divisions': 48}},
            {'id': 'fit', 'type': 'surface_fit', 'params': {'origin': [0, 1.1, 0], 'clearance': 0.002}},
            {'id': 'shade', 'type': 'normal', 'params': {}},
        ],
        'connections': [_link('ring', 'fit'), _link('limb', 'fit', 1), _link('guide', 'fit', 2), _link('fit', 'shade')],
        'output': 'shade',
    },
}

GROUP_TRANSFER = {
    'goal': 'Mark the part of one mesh that touches another (contact or overlap area) as a group.',
    'steps': [
        'Make the group on the other mesh (input 1 side) with a group node, then group_transfer copies it onto '
        'the input-0 elements within distance m.',
        'Later nodes refer to the transferred group by the id of the node that made it (here near), not by '
        'group_transfer; group_name sets the Houdini name shown in the output.',
        'ray with hit_group 1 is another way: points of input 0 that hit input 1 become a group named by '
        'the ray node id.',
    ],
    'adapt': 'Feed the group to blast (delete or keep it), smooth or sim_cloth pin_group / attach_group.',
    'request': {
        'nodes': [
            {'id': 'skin', 'type': 'sphere', 'params': {'radius': 0.5, 'rows': 24, 'cols': 32}},
            {'id': 'band', 'type': 'tube', 'params': {'radius': [0.52, 0.52], 'height': 0.2, 'rows': 2,
                                                      'cols': 32}},
            {'id': 'near', 'type': 'group_box', 'params': {'element': 'point', 'size': [2, 0.3, 2],
                                                           'group_name': 'contact'}},
            {'id': 'copy_group', 'type': 'group_transfer', 'params': {'group': 'near', 'distance': 0.05}},
            {'id': 'cut', 'type': 'blast', 'params': {'group': 'near'}},
        ],
        'connections': [_link('band', 'near'), _link('skin', 'copy_group', 0), _link('near', 'copy_group', 1),
                        _link('copy_group', 'cut')],
        'output': 'cut',
    },
}

with io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'example_pbr_textures.json'), encoding='utf-8') as _file:
    _PBR_REQUEST = json.load(_file)

PBR_TEXTURES = {
    'goal': 'Make a tileable albedo, normal and ORM (occlusion, roughness, metallic) texture set as PNGs.',
    'steps': [
        'textures is a graph of its own next to the SOP nodes; a job still needs some geometry, here a plain box.',
        'cop_tile_noise tiles by itself. This older way shows how to do it with plain cop_noise, which does not: blending it with its cop_flip copies (left-right, then up-down, factor 0.5) gives a '
        'height image whose edges meet.',
        'cop_height_to_normal turns the height into a normal map (green +V; flip_green 1 for DirectX).',
        'cop_levels makes occlusion and roughness from the same height; cop_channel_pack puts them into one ORM image '
        '(blue "zero": not metallic).',
        'opaque true writes alpha 255. The normal and ORM outputs are written linear, the albedo sRGB; '
        'textures.<id> in the reply has has_srgb_chunk, min_alpha and mean_rgba.',
    ],
    'adapt': 'Change frequency, seed, the tint color and height_scale; resolution up to 1024 with at most 6 nodes. Name '
             'the outputs in a materials entry (base_color_texture, roughness_texture) to shade geometry that has uv.',
    'request': _PBR_REQUEST,
}

LAYERED_SURFACE = {
    'goal': 'Paint over steel, chipped, with rust in the chips and dust in the hollows: a tiling PBR set on a panel.',
    'steps': [
        'surface.layers is a stack, the lowest first. The first layer covers everything; each later one shows where its mask is white.',
        'The rust lies on the steel in noise patches; the paint covers 72 % of both with a sharp edge and is a little thicker '
        '(thickness), so the chips get a rim in the normal map; the dust goes into the hollows of all that.',
        'apply 1 makes the material from the maps and puts it on the output, which has a uv (grid -> texture).',
        'textures.<map> in the reply has the sha256 and mean_rgba of each cop/<map>.png.',
    ],
    'adapt': 'Change material, color, mask.amount and mask.seed; scale 2 makes a pattern finer. Any material of the schema works as any '
             'layer. Leave out apply and render to get the maps alone.',
    'request': {
        'delivery': 'hip_bgeo',
        'nodes': [
            {'id': 'panel', 'type': 'grid', 'params': {'size': [1, 1], 'rows': 2, 'cols': 2}},
            {'id': 'mapped', 'type': 'uvunwrap', 'params': {}},
        ],
        'connections': [_link('panel', 'mapped')],
        'output': 'mapped',
        'surface': {
            'resolution': 512, 'apply': 1, 'outputs': ['base_color', 'normal', 'orm'],
            'layers': [
                {'material': 'steel'},
                {'material': 'rust', 'mask': {'where': 'noise', 'amount': 0.55}},
                {'material': 'paint', 'color': [0.5, 0.05, 0.03], 'thickness': 0.1,
                 'mask': {'where': 'noise', 'amount': 0.72, 'softness': 0.03, 'cells': [4, 4]}},
                {'material': 'dust', 'opacity': 0.8, 'mask': {'where': 'hollows', 'amount': 0.7, 'width': 0.02}},
            ],
        },
    },
}

NATURAL_SURFACE = {
    'goal': 'A mossy tree trunk from a ready look: the same few lines give fur, scales, leaves, brick walls, roofs and soil.',
    'steps': [
        'surface.look names a ready stack of layers; the schema of surface.look lists all of them with their layer names and the width of one tile in metres.',
        'changes reaches the layers by name: here more moss, and no lichen (0). layers would add layers of your own on top.',
        'The panel stands for the trunk. Bark, hair, scales and roof tiles run up and down the image, so on a real trunk v must run up; uvtransform repeats the tile.',
        'textures.<map> in the reply has the sha256 of each cop/<map>.png: take those into the game engine.',
    ],
    'adapt': 'Another look, e.g. zebra with changes {"stripes": {"mask": {"amount": 0.4}}}. scale 2 halves the size of everything, seed moves all of it. '
             'For leaf, fern and grass_card turn on alpha cutout in the game engine.',
    'request': {
        'delivery': 'hip_bgeo',
        'nodes': [
            {'id': 'panel', 'type': 'grid', 'params': {'size': [1, 1], 'rows': 2, 'cols': 2}},
            {'id': 'mapped', 'type': 'uvunwrap', 'params': {}},
        ],
        'connections': [_link('panel', 'mapped')],
        'output': 'mapped',
        'surface': {'resolution': 512, 'apply': 1, 'look': 'old_tree', 'changes': {'moss': {'mask': {'amount': 0.5}}, 'lichen': 0}},
    },
}

WORN_PROP = {
    'goal': 'A painted metal prop: bare metal on its real edges and dirt in its real corners, from baked maps of the model.',
    'steps': [
        'Two boxes are joined by voxel_build with a soft blend: rounded outer edges and a hollow where they meet. polyreduce, uv_auto and '
        'normal make the light mesh; bake reads curvature, ao and normal from the detailed one.',
        'surface.bake 1 takes those maps: where edges is then the edges of the model and where hollows its hollows, and the normal and ao '
        'maps join the baked ones with the relief of the layers.',
        'surface.resolution must equal bake.resolution.',
        'If no wear shows, the edges are very soft: raise mask.gain, or bake.edge_width to about the radius of the edges.',
    ],
    'adapt': 'Put your model in place of the boxes. A bake is slow, so for trying layers send it once and then use surface.bake {"job", '
             '"curvature": sha256, "ao": sha256, "normal": sha256} from bake.files of its reply, with the same light mesh as job_output.',
    'request': {
        'delivery': 'hip_bgeo',
        'nodes': [
            {'id': 'base', 'type': 'box', 'params': {'size': [0.9, 0.4, 0.6]}},
            {'id': 'lid', 'type': 'box', 'params': {'size': [0.5, 0.4, 0.35], 'center': [0, 0.3, 0]}},
            {'id': 'body', 'type': 'voxel_build', 'params': {'voxel_size': 0.02, 'blend': 0.04}},
            {'id': 'light', 'type': 'polyreduce', 'params': {'percentage': 25}},
            {'id': 'mapped', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
        ],
        'connections': [_link('base', 'body'), _link('lid', 'body', 1), _link('body', 'light'), _link('light', 'mapped'),
                        _link('mapped', 'shade')],
        'output': 'shade',
        'bake': {'high': 'body', 'resolution': 512, 'maps': ['normal', 'ao', 'curvature'], 'edge_width': 0.04},
        'surface': {
            'resolution': 512, 'apply': 1, 'bake': 1,
            'layers': [
                {'material': 'paint', 'color': [0.04, 0.16, 0.2]},
                {'material': 'steel', 'thickness': -0.05, 'mask': {'where': 'edges', 'amount': 0.65, 'breakup': 0.8, 'cells': [12, 12]}},
                {'material': 'rust', 'opacity': 0.9, 'mask': {'where': 'hollows', 'amount': 0.8}},
            ],
        },
    },
}

HEAD_ON_BODY = {
    'goal': 'Put a head made on its own (turnaround_body form head) on a figure: the old head goes, a neck runs up into the new one, no hole shows.',
    'steps': [
        'body_cut takes the old head off with a slanted plane, higher at the nape than under the chin (dir up and forward), about two centimetres above the collar or the shoulders.',
        'place brings the new head to size (its crown and chin where picture_compare shows those of the picture) and moves it to the top of the body.',
        'neck is a tube as wide as the cut, a taper to fit both ends, that starts below the cut and ends inside the skull: it reaches at least two centimetres into both. Open ends (caps 0) stay inside.',
        'trunk joins body and neck, uv_auto once for both, so that the neck shares the texture of the body; the head keeps its own uv for the face.',
        'Send the request twice as in head_split: part with keep_selected 1 gives the head, 0 the body with the neck. Look at it from the front, the side, slanted from below: '
        'picture_compare with close_up.',
        'Colours of the face: paint in the job of the head, with mesh shade, group skull, sheet = the coloured head, lines = the normals the head was made from, resolution 2048. '
        'Hair must be part of that mesh when the coloured pictures show hair: merge it before shade. The warning much_is_not_shown is normal then; read line_match and look at brows and eye corners.',
        'character_rig afterwards: bind body for trunk and rigid on the head bone for the head; the neck then bends with the body inside the head.',
    ],
    'adapt': 'Replace old with file_import or job_output of the figure and new_head with that of the head; measure the neck of the figure at the cut (inspect_assembly or measure in the review page) for radius and center.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'old', 'type': 'tube', 'params': {'radius': [0.05, 0.16], 'height': 0.7, 'rows': 10, 'cols': 24, 'caps': 1, 'center': [0, 1.1, 0]}},
            {'id': 'body_cut', 'type': 'clip', 'params': {'keep': 'below', 'origin': [0, 1.4, 0], 'dir': [0, 0.85, 0.527]}},
            {'id': 'new_head', 'type': 'sphere', 'params': {'radius': 0.12, 'center': [0, 0.12, 0], 'rows': 16, 'cols': 24}},
            {'id': 'place', 'type': 'xform', 'params': {'scale': [0.98, 0.98, 0.98], 'translate': [0, 1.42, 0.01]}},
            {'id': 'neck', 'type': 'tube', 'params': {'radius': [0.046, 0.05], 'height': 0.16, 'rows': 5, 'cols': 20, 'caps': 0, 'center': [0, 1.42, 0]}},
            {'id': 'trunk', 'type': 'merge', 'params': {}},
            {'id': 'trunk_uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'head_uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'skull', 'type': 'group_box', 'params': {'element': 'primitive', 'center': [0, 1.5, 0], 'size': [2, 2, 2]}},
            {'id': 'both', 'type': 'merge', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 70}},
            {'id': 'part', 'type': 'blast', 'params': {'group': 'skull', 'keep_selected': 1}},
        ],
        'connections': [
            {'src': 'old', 'dst': 'body_cut', 'input': 0}, {'src': 'new_head', 'dst': 'place', 'input': 0},
            {'src': 'body_cut', 'dst': 'trunk', 'input': 0}, {'src': 'neck', 'dst': 'trunk', 'input': 1}, {'src': 'trunk', 'dst': 'trunk_uv', 'input': 0},
            {'src': 'place', 'dst': 'head_uv', 'input': 0}, {'src': 'head_uv', 'dst': 'skull', 'input': 0},
            {'src': 'trunk_uv', 'dst': 'both', 'input': 0}, {'src': 'skull', 'dst': 'both', 'input': 1},
            {'src': 'both', 'dst': 'shade', 'input': 0}, {'src': 'shade', 'dst': 'part', 'input': 0},
        ],
        'output': 'part',
    },
}

HEAD_SPLIT = {
    'goal': 'Cut a figure at the neck, give head and body their own uv, and deliver them as two files that meet without a gap or a line.',
    'steps': [
        'group_box marks the faces of the head with its lower side at the neck; two blast nodes with the same group take the head (keep_selected 1) and '
        'the body (keep_selected 0). Both cut edges have the same points.',
        'Give head and body their own uv_auto, so each can have a texture of its own.',
        'Change what you like on either branch, but no point of the cut edge: keep brushes and smooth groups away from it, and use the same '
        'subdivide on both.',
        'merge, then fuse with a tiny distance closes the cut (its points lie in the same places; a larger distance would also eat short edges and their uv), and normal shades across it, so no line shows at the neck later.',
        'The last blast takes one part out again, with these normals: send the request once with keep_selected 1 in part (head) and once with 0 (body). '
        'The two uv both fill the whole texture, so each file gets its own material: two parts with bind body in character_rig, each with its textures.',
        'Colours from pictures: paint in the same two jobs with mesh shade, group above_neck and group_side inside (head) or outside (body). Never paint the '
        'head alone: the pictures of the whole figure would be laid over it.',
        'Need one closed mesh instead: leave part out and make shade the output.',
    ],
    'adapt': 'Replace trunk, skull and whole with file_import or job_output of your model; put the lower side of the box at the middle of the neck. tidy takes out the tiny edges voxel_build can '
             'leave; other models do not need it.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'trunk', 'type': 'tube', 'params': {'radius': [0.16, 0.14], 'height': 0.6, 'rows': 10, 'cols': 24, 'caps': 1, 'center': [0, 1.2, 0]}},
            {'id': 'skull', 'type': 'sphere', 'params': {'radius': 0.12, 'center': [0, 1.62, 0], 'rows': 16, 'cols': 24}},
            {'id': 'whole', 'type': 'voxel_build', 'params': {'operation': 'add', 'voxel_size': 0.02, 'blend': 0.04, 'max_points': 6000}},
            {'id': 'tidy', 'type': 'fuse', 'params': {'distance': 0.0005}},
            {'id': 'above_neck', 'type': 'group_box', 'params': {'element': 'primitive', 'center': [0, 1.77, 0], 'size': [0.6, 0.5, 0.6]}},
            {'id': 'head', 'type': 'blast', 'params': {'group': 'above_neck', 'keep_selected': 1}},
            {'id': 'body', 'type': 'blast', 'params': {'group': 'above_neck', 'keep_selected': 0}},
            {'id': 'head_uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'body_uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'both', 'type': 'merge', 'params': {}},
            {'id': 'closed', 'type': 'fuse', 'params': {'distance': 0.00001}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 180}},
            {'id': 'part', 'type': 'blast', 'params': {'group': 'above_neck', 'keep_selected': 1}},
        ],
        'connections': [_link('trunk', 'whole', 0), _link('skull', 'whole', 1)] + _chain('whole', 'tidy', 'above_neck', 'head', 'head_uv')
                       + _chain('above_neck', 'body', 'body_uv') + [_link('head_uv', 'both', 0), _link('body_uv', 'both', 1)]
                       + _chain('both', 'closed', 'shade', 'part'),
        'output': 'part',
    },
}

CLOTHES_FROM_BODY = {
    'goal': 'Make a fitted garment (top, trousers, gloves, boots) out of the faces of the body it is worn on, with thickness and folds.',
    'steps': [
        'group_box marks the faces the garment covers and keep_groups keeps them; several boxes join with group_combine. max_points of keep_groups states how many points the garment has: the later nodes are estimated from it and not from the whole body (up to about 1600 with two clips and polyextrude; reduce a denser body first). The garment has the edge flow of the body and '
        'later takes its weights well.',
        'The box is a little larger than the garment; two clip nodes cut the hems straight after the cloth has its form, and a small fuse takes out the slivers they leave. '
        'Without clip the hems follow the faces of the body in zigzags.',
        'peak lifts it off the skin (3 to 8 mm for tight cloth, more for loose). sculpt adds folds and looser places along paths, such as those '
        'of picture_trace.',
        'polyextrude with output_back 1 gives it thickness, so the hems are closed.',
        'Deliver the garment alone: it stands where it is worn, ready as a part with bind follow of character_rig; then clothes_check.',
    ],
    'adapt': 'Replace body with file_import or job_output of your body and set box and clips to what the garment covers, without arms and head. Do not end a hem at '
             'the hip joint, where the body folds: end it some centimetres above or below, or lift it more. Wide skirts, capes and coats: draw them with cloth_attach or a tube, not from the body.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'body', 'type': 'tube', 'params': {'radius': [0.16, 0.14], 'height': 0.8, 'rows': 32, 'cols': 48, 'caps': 0, 'center': [0, 1.2, 0]}},
            {'id': 'covered', 'type': 'group_box', 'params': {'element': 'primitive', 'center': [0, 1.2, 0], 'size': [1, 0.6, 1]}},
            {'id': 'cloth', 'type': 'keep_groups', 'params': {'names': 'covered', 'max_points': 1600}},
            {'id': 'lifted', 'type': 'peak', 'params': {'distance': 0.006}},
            {'id': 'folds', 'type': 'sculpt', 'params': {'symmetry': 'x', 'strokes': [
                {'brush': 'raise', 'path': [[0.05, 1.05, 0.16], [0.12, 1.1, 0.1]], 'radius': 0.05, 'strength': 0.006}]}},
            {'id': 'lower_hem', 'type': 'clip', 'params': {'keep': 'above', 'origin': [0, 0.95, 0], 'dir': [0, 1, 0]}},
            {'id': 'upper_hem', 'type': 'clip', 'params': {'keep': 'below', 'origin': [0, 1.45, 0], 'dir': [0, 1, 0]}},
            {'id': 'no_slivers', 'type': 'fuse', 'params': {'distance': 0.0003}},
            {'id': 'thick', 'type': 'polyextrude', 'params': {'distance': 0.003, 'output_back': 1}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {'cusp_angle': 60}},
        ],
        'connections': _chain('body', 'covered', 'cloth', 'lifted', 'folds', 'lower_hem', 'upper_hem', 'no_slivers', 'thick', 'uv', 'shade'),
        'output': 'shade',
    },
}

TURNAROUND = {
    'goal': 'Make a quad base body with a colour texture from front, side and back pictures, in one job.',
    'steps': [
        'Two sheets in the import folder, each with front, side and back next to each other on a plain background: body_normals.png '
        'shows the body with its normal map drawn on, body_colors.png the same views in colour.',
        'turnaround_body makes the mesh: quads only, edges around the limbs, about target_quads faces, closer where the shape bends.',
        'uv_auto lays out the uv, normal smooths the shading, and paint joins the coloured views into paint/color.png without '
        'borders; remove_lighting 1 takes the painted shade out of the colours.',
        'Read turnarounds and paint: warnings first. turntable shows the result from several sides.',
    ],
    'adapt': 'Set sheet to your file names (list_import_files), order to what the sheet shows and height in metres. Without coloured '
             'pictures leave out paint, materials and output_material. '
             'Further views (extra: "turn30=a.png,top=b.png") make the shape more exact. To change a part afterwards put sculpt between body and uv.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'body', 'type': 'turnaround_body', 'params': {'sheet': 'body_normals.png', 'order': 'front_side_back',
                                                                 'height': 1.7, 'target_quads': 8000, 'adaptivity': 0.5}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {}},
        ],
        'connections': _chain('body', 'uv', 'shade'),
        'output': 'shade',
        'paint': {'sheet': 'body_colors.png', 'order': 'front_side_back', 'resolution': 1024, 'remove_lighting': 1},
        'materials': [{'id': 'skin', 'base_color_texture': 'paint_color', 'roughness': 0.6}],
        'output_material': 'skin',
        'render': {'camera': {'position': [0, 1.0, 5.0], 'look_at': [0, 0.85, 0]}, 'turntable': 6},
    },
}

PAINT_MESH = {
    'goal': 'Colour a base body you already have from its front, left, back and right pictures.',
    'steps': [
        'body.obj (upright, facing +z) and body_4views.png, the four views in colour, lie in the import folder.',
        'uv_auto lays out a uv; leave it out when the mesh already has a good one inside the 0-1 square.',
        'paint lays every picture over the outline of the mesh, so the pictures and the mesh need the same pose, not the same size.',
        'Read paint: warnings, outline_match for each view (1 is a perfect fit) and unseen (share no picture shows).',
    ],
    'adapt': 'Use job_output instead of file_import for the result of an earlier job. If the body faces another way, turn it with xform '
             'before paint and back after it in a new job. order says what the sheet shows, row by row; or give front, back, left and right as single files.',
    'request': {
        'delivery': 'hip_bgeo_glb',
        'nodes': [
            {'id': 'body', 'type': 'file_import', 'params': {'file': 'body.obj', 'max_points': 15000}},
            {'id': 'uv', 'type': 'uv_auto', 'params': {}},
            {'id': 'shade', 'type': 'normal', 'params': {}},
        ],
        'connections': _chain('body', 'uv', 'shade'),
        'output': 'shade',
        'paint': {'sheet': 'body_4views.png', 'order': 'front_left_back_right', 'resolution': 1024, 'remove_lighting': 1},
        'materials': [{'id': 'skin', 'base_color_texture': 'paint_color', 'roughness': 0.6}],
        'output_material': 'skin',
        'render': {'camera': {'position': [0, 1.0, 5.0], 'look_at': [0, 0.85, 0]}, 'turntable': 6},
    },
}

EXAMPLES = {'head_on_body': HEAD_ON_BODY, 'head_split': HEAD_SPLIT, 'clothes_from_body': CLOTHES_FROM_BODY, 'turnaround': TURNAROUND, 'paint_mesh': PAINT_MESH, 'layered_surface': LAYERED_SURFACE, 'natural_surface': NATURAL_SURFACE, 'worn_prop': WORN_PROP, 'cloth_drape': CLOTH_DRAPE, 'cloth_pinned': CLOTH_PINNED, 'cloth_attach': CLOTH_ATTACH,
            'cloth_stitch': CLOTH_STITCH, 'cloth_layer': CLOTH_LAYER, 'body_hang': BODY_HANG,
            'sculpt_form': SCULPT_FORM, 'shape_keys': SHAPE_KEYS, 'bake_detail': BAKE_DETAIL, 'uv_layouts': UV_LAYOUTS, 'rigid_drop': RIGID_DROP, 'lod': LOD, 'quad_light': QUAD_LIGHT,
            'group_transfer': GROUP_TRANSFER, 'surface_fit': SURFACE_FIT, 'pbr_textures': PBR_TEXTURES}


def examples_call(args):
    """{} lists the examples; {"name": n} gives one with its full request."""
    if not isinstance(args, dict) or set(args) - {'name'}:
        raise ValueError('sop_graph_examples takes only name (optional)')
    if 'name' not in args:
        return {'examples': [{'name': n, 'goal': e['goal']} for n, e in sorted(EXAMPLES.items())],
                'next': 'Call again with {"name": ...} for the steps and a full request that passes sop_graph_estimate.'}
    if args['name'] not in EXAMPLES:
        raise ValueError('unknown example %r; one of %s' % (args['name'], ', '.join(sorted(EXAMPLES))))
    value = copy.deepcopy(EXAMPLES[args['name']])
    value.update(name=args['name'], tool='sop_graph_job',
                 next='Send request as the arguments of sop_graph_estimate, change what adapt says, estimate again, '
                      'then send it once to sop_graph_job.')
    return value


def examples_schema():
    return {'type': 'object', 'properties': {'name': {'type': 'string', 'enum': sorted(EXAMPLES)}},
            'additionalProperties': False}
