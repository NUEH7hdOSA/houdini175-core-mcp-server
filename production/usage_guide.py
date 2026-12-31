"""How a client works with this server, by goal: initialize instructions and the usage_guide tool (no Houdini).

Some clients cut what a server says about itself: Claude Code keeps about the first 2048 characters of the initialize
instructions and of each tool description.  So START and SUMMARIES hold what is needed first and fit in that
(test_usage_guide checks the sizes), and usage_guide returns the full text, which is a tool result and not cut there.
Python 3 (parent).
"""
CLIENT_TEXT_LIMIT = 2048  # characters a client may keep of the instructions or of one tool description

START = (
        'Start here. This server runs fixed, checked Houdini Core 17.5 jobs; you send JSON, never file paths.\n'
        '1. server_status: folders, limits, jobs left.\n'
        '2. usage_guide topic: call order; sop_graph_examples: requests.\n'
        '3. tool_help: exact parameters of what you use.\n'
        '4. Estimate first, fix what it names, then run it by that id: sop_graph_job {"base":"r12"}.\n'
        '5. To change a request send only: {"base":"r12","patch":{"wing.size*":1.05}}. A file of a job: '
        '{"job":"r12"}. Several calls: run_batch.\n'
        '6. Rest of a short reply: job_result {"id","path"}. Lost reply: job_result {}.\n'
        'Which tool:\n'
        '- shapes, body from pictures, sculpt, shape keys, uv, bake, cloth, rigid bodies, fitting, LOD, textures, '
        'materials, render, HDA: sop_graph_estimate -> sop_graph_job\n'
        '- join parts, bones, weights, morphs, game FBX/GLB: assembly_estimate -> assembly_job; look inside: '
        'inspect_assembly; proportions: assembly_controls_job\n'
        '- check: compare_skinned, compare_rebind, motion_check, measurement_report; weights: '
        'weights_check; diff: array_changes; edit skin: skin_update; joints: skeleton_check; contact: motion_contacts, projection_check; self-cut: mesh_untangle; big mesh: mesh_deform; pages: uv_view, motion_view; variants: variation_check; clothes_check, clothes_fit; skirts: cloth_motion_job; cords: cord_motion; sound: motion_sound\n'
        '- pictures: model_look, picture_compare, picture_fit, picture_trace; 1 picture to 3D: picture_generate; hair_locks; section_loft; parts_check; bones: character_rig; swap mesh: '
        'character_swap; blink, moods: expression_morphs; character: topic character\n'
        '- .hip: list_hip_files -> hip_inspect_job -> hip_edit_job, hip_rig_job\n'
        '- files: list_import_files; HDAs: hda_library_job; other folder: session_library\n'
        '- notes: review_open -> review_read, review_edit, review_carry; JSON: review_export, '
        'review_import\n'
        "Units: metres, Y up, degrees, 24 fps. VEX, HScript, HDA or .hip files with code need the user's approval: say "
        'so.\n')

STEPS = (
        '1. First call server_status: it shows the folder libraries (import, hip, hda, export, labs) and '
        'what the user must do for one that is not ready, limits (the largest accepted counts and job '
        'seconds of each tool), the Houdini job budget left (6 per server process, or what the user set at start; list, estimate, examples, '
        'usage_guide, status and job_result calls do not count), the tools and feature keys this process '
        'has, and code.changed_on_disk_since_start (true: the user restarts the MCP server before you use '
        'new features).\n2. For a pipeline you have not built before, read a worked request from '
        'sop_graph_examples (cloth_drape, cloth_pinned, cloth_attach, cloth_stitch, cloth_layer, body_hang, rigid_drop, lod, '
        'turnaround, paint_mesh, head_on_body, head_split, clothes_from_body, sculpt_form, shape_keys, bake_detail, uv_layouts, quad_light, '
        'layered_surface, worn_prop, group_transfer, surface_fit, pbr_textures) and adapt it.\n3. Before every job, send the same '
        'arguments to its estimate tool (sop_graph_estimate, assembly_estimate): it starts no Houdini, uses '
        'no budget and gives the located refusal (error.data.path, with what is allowed there) or the '
        'projected point counts, a simulations summary and hints (requests that pass but probably do not do '
        'what you meant). Fix and estimate again until it passes with no hints you did not intend, then send '
        'the job once.\n4. If a job reply is lost, call job_result with its request_sha256 instead of sending '
        'it again.\nConventions: metres, Y up, degrees; simulation frame is the end frame at 24 fps (48 = 2 '
        's) and the node returns the shape at that frame. A left-out param takes the default that '
        'tool_help shows. Every node type has a description there with its inputs (e.g. sim_* '
        'input 0 is simulated, optional input 1 a static collider; ray input 1 is the surface hit; '
        'group_transfer input 1 has the group).')

RULES = (
        'sop_graph_job rules that are easy to miss: connections run forward only (src must come before dst '
        'in the nodes list); every node must feed the output (no side branches, except the one bake.high names); grid lies in the XZ plane '
        'at the origin (turn it with an xform); at most 2 simulation nodes per job.')

APPROVAL = (
        'VEX wrangles, group_expression, HScript expressions in node_ops, HDAs with code and .hip files with '
        'code run only after the MCP user approves them (a prompt from the client, or an auto-approve '
        'setting the user chose at server start; server_status client_can_show_approval_prompts false and no '
        'auto-approve means such a job is refused before Houdini starts); say so before you send such a job. '
        'Never ask for paths: files are named only as the list tools show them, and outputs go to the job '
        'folder and the export folder the user configured. Limits are in each tool description and schema; a '
        'refusal names the field and its allowed range.')

# topic -> (what it is for, how to do it)
TOPICS = {
    'geometry': ('make, import or change geometry, GLB and file exports, final-size check',
        'Make or change geometry: (list_import_files for file_import) -> sop_graph_estimate -> '
        'sop_graph_job. Its reply gives job_id and the sha256 of geometry.bgeo.sc; later jobs reuse it as '
        '{"job","sha256"} (job_output node or an assembly part). delivery hip_bgeo_glb adds a verified '
        'static GLB of the output node; exports writes other nodes as bgeo.sc/obj/ply/stl/abc/fbx files. '
        'Small pieces modelled larger and scaled down later: add final_check {scale} and read whether faces '
        'survive at that size.'),
    'parts': ('bring in many part files at once: check them all, split them into jobs, join them',
        'Many parts: parts_check (every .obj and .stl of the import folder, or name them) -> correct with_problems: inside_out with certain true is reversed by the plan, '
        'otherwise look at it (picture_compare or review_open) and reverse it yourself; a size far from the others means other units -> parts_check with requests true -> send jobs[].request '
        'one by one -> assembly_job with the {job, sha256} of each. One part changed later: send only the job that holds it again, then assembly_job with its new sha256.'),
    'expressions': ('blinking, mouth shapes and moods for a face, as morph targets for a game',
        'Expressions: work on the finished character .glb. Find the places in a front view of the head alone (picture_compare with close_up, or picture_trace: x and y of its points) -> '
        'expression_morphs with eyes, mouth, brows and cut_mouth true when the lips are not apart -> look at the picture: eye colour that stays visible means that inner, outer or bottom lie too far '
        'in; give both eyes when the face is not exactly symmetric -> change single expressions by their sliders and send the call again for the same model. Do this last: character_swap '
        'of the head takes the morphs away. The game plays them by name, 0 to 1.'),
    'one_picture': ('one picture to a 3D model, to pictures from more directions, and to a coloured model',
        'One picture: server_status generator must be ready, else tell the user what its action says. The picture: PNG, the whole subject once, from the front, plain or transparent background, '
        'no shadow; a character with the arms away from the body. (1) picture_generate {make: "model", picture, height}; it takes minutes: ask again with {job, wait: 240}. Look at the picture of the reply; '
        'try two or three seeds and keep the best, picture_compare against the drawing tells which. (2) sop_graph_job: job_output {job, sha256 of the .obj, format obj, max_points} -> optional sculpt, or voxel_remesh -> quad_reduce '
        'for quads -> uv_auto -> normal, delivery hip_bgeo_glb. (3) picture_generate {make: "views", picture, model: the .glb of step 2, about: a short description}: six pictures that fit the mesh. '
        '(4) sop_graph_job: job_output of step 2 -> paint = the paint of the reply as it is (its front is the picture of the user, whose face is better than a drawn one), material with base_color_texture paint_color. (5) picture_compare, then review_open for the user; character_rig for bones. '
        'A head, hand or shoe in full detail: make model again with region around it; clothes, hair or accessories as pieces of their own: make layers takes a drawn character apart (normals true: with normal maps), then one make model per layer {job, sha256}; with layers of the artist (transparent PNG, same canvas) give whole = the full drawing instead. Same height in all calls: the pieces then fit in x and y, their depth is yours to set. Only pictures wanted: make views without model; read them as a proposal for the back and sides. A character whose face and fingers have to be right: topic character, since a body from normal maps '
        'is cleaner than a generated one; the generated pictures and model then serve as references. turnaround_body needs pictures of normals: make views with normals true returns them and its turnaround (sheet, order) goes there as it is, for a clean quad body; make normals gives the normal map of one picture. Best form for few tokens: rough make model -> make views with views ten, or the preset of the part (eye, face, hair, clothes; quaternions for any other angle), own = the pictures the user has of other sides, normals true -> turnaround_body with its turnaround, which makes the rough mesh (start) one closed quad skin and moves it to all ten -> sculpt only what is left. '
        'The back and all hidden places are invented: show them to the user before you build on them.'),
    'sections': ('make a part from a series of cross-sections: torso, sleeve, horn, handle, petal, cape',
        'Parts through sections: list the cuts you can see or measure along the part, 4 to 8 are usually enough (more where the shape changes quickly, crease true at a sharp step) -> '
        'section_loft with picture true, several parts in one call -> read warnings (a surface that folds back: give direction [0, 1, 0] to keep the cuts of a torso or skirt level) and closed -> '
        'picture_compare against your pictures, then change only the sections where it says the outline differs. Sleeve or skirt: ends open, thickness .002 to .005. '
        'Petal, wing, cape: open true with an outline from edge to edge. To go on in Houdini (sculpt, booleans, bake, HIP): node job_output '
        '{job, sha256 of the .obj, format obj}; each part is a primitive group. To move with a character: the .glb is a part of character_rig (follow, rigid or chains).'),
    'cloth': ('drape, pin, attach or sew cloth on a body',
        'Drape cloth or a bag on a body: cloth (grid, or your mesh) -> remesh (even triangles, declare '
        'max_points) -> group_box on the points to hold -> sim_cloth with the body on input 1 (<=5000 '
        'points), drape 1, and pin_group (held where they start; self_collisions 0) or attach_group (held to '
        'the body) or stitch_group + stitch_target (sew two edges) -> a second sim_cloth with the same body '
        'on input 1 to settle (the first result becomes its rest shape) with Post-Process '
        'smooth/thicken/subdivide on this last one -> fuse + clean -> delivery hip_bgeo_glb (for pinned, '
        'attached or stitched cloth one sim_cloth is usually enough). Input points x frame <= 150000. '
        'keep_attributes boneCapture carries existing skin weights through both solves. To push points back '
        'out of the body afterwards: attribcopy (attribute P, new_name prevpos, input 1 the shape before the '
        'sim, same points) -> detangle_collider (input 1 the body). An empty pin/attach/stitch group stops '
        'the job after it started, so make each group_box a little larger than the edge it should catch '
        '(sop_graph_estimate counts the group where it can: simulations[].group_points). Fine or layered clothes: proxy_points '
        'solves a light copy of up to 20000 points and carries them along; pin_strength (a 0-1 point attribute) or '
        'pin_falloff holds points softly; then sim_solver with the layer below on input 1 and the cloth before the drape on '
        'input 2 restores edge lengths (stretch_iterations) without cutting into it. Work from the inside out, one layer per '
        'job. The reply gives simulations[].cloth: pins, edges, motion.settled, contacts, seams, proxy; read its warnings first. '
        'Two limits: with proxy_points, edges across a fold of the light cloth can change length a lot (read '
        'edges.over_5_percent, a 0-1 share, next to max_stretch; finish with sim_solver or raise proxy_points); and seams '
        'counts only points within seam_distance at the start, so the gap left by stitch_group between panels that began '
        'apart is not reported: seams.pairs 0 does not mean closed, measure it in the saved HIP or BGEO.'),
    'softbody': ('filled or inflated closed shapes, partly held, and parts carried along',
        'Closed soft shape (cushion, bag, gummy) that hangs or is pressed: closed mesh with outward faces -> group_box on the '
        'points to hold -> sim_softbody (<=4000 points) with interior struts (filled) or pressure (inflated), pin_group, '
        'self_collisions 0, ground 0 when it hangs, input 1 an optional collider. pin_falloff or pin_strength hold softly. The '
        'reply gives simulations[].body: read warnings first, then pins (fixed, fixed_max_move), struts, volume.ratio, '
        'faces.folded_edges, self_intersections (start, end), motion of the points that are not fixed, contacts; and '
        'reload_difference. Compare strut_stiffness values by volume.ratio and folds, not by speed alone. Detailed parts on or in '
        'that shape: simulate a light closed copy, then shape_follow with the parts on input 0, the light shape before on input '
        '1 and after on input 2 (same points), rigid_group for hard pieces and pin_group for fixed ends; the reply '
        '(shape_follows) has rigid.max_distance_change, joints (gaps between parts before and after) and edges -> normal. '
        'The example body_hang does both in one job.'),
    'turnaround': ('a quad base body and its colour texture from front, side and back pictures',
        'Base body from pictures: the user puts a sheet with front, side and back views next to each other (or one picture per view) '
        'into the import folder; the body is drawn with its normal map (red right, green up, blue towards the viewer) on a plain or '
        'transparent background, all views in the same pose, best an A or T pose with the arms away from the body and the fingers apart. '
        'list_import_files -> turnaround_body {sheet, order, height, target_quads} -> uv_auto -> normal. The mesh has quads only, edges '
        'around the limbs, smaller faces where the shape bends (adaptivity), feet at y 0 and faces +z. Read turnarounds: '
        'warnings, then quads, normal_miss (degrees between mesh and picture for each view) and front_back_overlap. '
        'not_a_normal_picture: the picture is not a normal map; normals_do_not_fit_the_outline: wrong normal_format or order; '
        'views_do_not_fit_together: the views show different poses or proportions; normals_straightened: every picture had the same tint, as AI pictures do; it was taken out, check the shape; side_direction_unsure: set side_faces; '
        'has_handles: parts that touch in the picture grew together. Hidden places (between arm and chest, behind the ears) are '
        'only guessed. More views make shape and colour better: add top or slanted ones named by where the viewer stands (turn30: 30 '
        'degrees from the front towards the left hand of the body, turn330 the same on the right, turn30up20 also from above) to order, '
        'or as files in extra {"turn30=a.png,top=b.png"}; frontleft, frontright, backleft, backright are diagonals whose angle is found, auto1 to auto4 '
        'views of unknown direction; one to three of them bring most of the gain. view_left_out: a view did not fit and '
        'was not used; views[].looks_like names the direction it does show. Colour: paint {sheet of the same views in colour, remove_lighting 1 or 0} writes paint/color.png; use it as '
        'base_color_texture paint_color. A mesh that is already there works too: file_import or job_output (upright, facing +z) -> uv_auto '
        'unless it has a uv -> paint {sheet, order front_left_back_right}; four views may also stand in two rows. Example paint_mesh. '
        'A face needs pictures of its own: the bald head alone as normal maps (front, side, back, and best frontleft_frontright on a second sheet in extra) with form head, target_quads 12000, adaptivity 1, height from crown to chin; it gives eyes, nose, mouth and ears that agree in all views; its colours: paint with the coloured head as sheet and the normals as lines, group = the head, mesh = head and hair. picture_does_not_fit_the_mesh: another pose, or the mesh faces another way (xform first). Changes afterwards: sculpt between turnaround_body and uv_auto, or job_output in a new job; '
        'exports writes obj, fbx, stl; bake adds normal and AO maps. The example turnaround does it in one job.'),
    'sculpt': ('shape a mesh with brushes, masks, symmetry and voxels',
        'Sculpt: rough shapes (sphere, tube, sweep, box) -> voxel_build (add, subtract, intersect; blend melts them together) or '
        'merge -> voxel_remesh (one even mesh) -> sculpt with strokes [{brush, path, radius, strength}] -> normal. Paths only need '
        'to be near the surface (snap 1); one point is a dab. Rough volume: move (path: from, to) for proportions, clay_buildup scribbled over a place to add mass, clay to fill and flatten '
        '(both with a radius of 5 or more edges), then a weak smooth over their borders; raise and groove for forms on top. Radius: at least 3 edges of the mesh, strength a tenth to a half of '
        'it, in metres (smooth, pinch and mask: a share 0-1). Work from large to small, a smooth stroke over rough places, and '
        'voxel_remesh again before sculpting on a stretched place. symmetry x repeats every stroke on the other side; '
        'sculpt_mirror copies a one-sided change (input 0 after, input 1 before). A stroke across the mirror plane (a mouth) starts a '
        'little on the other side, or taper leaves a gap in the middle. '
        'A face: keep symmetry x on for sockets, cheeks, nose, lips and jaw, in that order, and check it from the front and the side with picture_compare close_up. When only one side came '
        'out well, sculpt_mirror carries it over; leave wanted differences (a parting, a scar) for the last strokes without symmetry. '
        'Only a part: brush mask (or mask_group) first, '
        'then strokes with mask inside or outside. Read sculpts in the reply: warnings, then strokes (touched, max_move): touched_nothing = the path is far off or masked, '
        'finer_than_the_mesh = larger radius or smaller voxel_size, folded_faces = less strength in more strokes. '
        'To judge '
        'the look add render with turntable 4-6, change the strokes and send the job again. Finer than the mesh can carry: '
        'topic bake. The example sculpt_form does it in one job.'),
    'shape_keys': ('keep a deformation, apply it at any strength, GLB shape keys, see what changed',
        'Shape keys: from one base mesh make a branch per change (sculpt, or any node that keeps points and faces), then a chain '
        'of shape_save nodes (input 0 the previous one, input 1 the end of the branch, name). shape_apply weights {name: 0-1} '
        'puts them on; each weight is a slider w_<name> for wedge (0, 0.5, 1 in one job). Remesh before the branches part. Per '
        'person: keep the shapes on the output (keep_shapes 1), read it with job_output and change only the weights. Other '
        'polygons: shape_transfer (nearest points, align bounds, landmarks); to follow a target mesh: ray (minimum) onto it, then '
        'shape_save. See the change: shape_compare (before, after) colours it, with render or a GLB; mode in_out shows the side. '
        'Point colours are saved and applied along, but a GLB shape key only has positions and normals. For a game: '
        'assembly_job part with morphs {"prefix": "morph_"}, or on a rigged part morphs {"from": {"job", "sha256"}} to take them '
        'from the sculpted job, and export {"format": "glb", "morph_normals": "turn"}. Read shape_keys (warnings, safe_share) and parts[].morph_faces (bad: '
        'combinations that turn faces over). The example shape_keys does save, apply and wedge in one job.'),
    'review': ('let the person mark places on a model, name its parts, and work through the notes',
        'Notes and named parts on a model: a finished job (delivery hip_bgeo_obj or hip_bgeo_glb) or an .obj/.glb of the import folder -> '
        'review_open {model} -> give page.url to the user, who marks and writes in the browser -> when they say so, review_read (open notes; '
        '{note: n} for one with its picture) -> change the model: at and radius for a sculpt dab, path as a sculpt stroke, part_group for a '
        'named part -> review_carry to the new job output -> review_edit note_edit {status fixed, reply what changed}. Set closed only when the '
        'person says so. Parts for segmentation: review_edit part_add with where (piece_at, smooth_at, box, mesh), or one seed per '
        'part and spread; the person can correct them on the page. In sop_graph_job, part_group {review, sha256 = parts.sha256, part} is a '
        'group node that later nodes name by its id (sculpt mask_group, group_expression ...), and part_names writes all parts into name for '
        'keep_names, assembly parts and rigid pieces. Both work after the points moved, and on a remeshed shape by the nearest surface. '
        'Your own findings go in as notes too (note_add at [x, y, z]). Another program or AI without this server: review_export, let it edit the '
        'JSON, review_import merges it with what changed meanwhile. A person at another computer: review_export with page true gives one HTML file to send; they save a JSON there, '
        'and review_import reads that from the import folder.'),
    'bake': ('auto uv, and normal, AO and wear maps from a detailed mesh',
        'Bake a detailed shape onto a light mesh: the shape -> sculpt_detail (wrinkles, pores, weave, noise, image; up to 4 in a '
        'row) is the high branch, which need not feed the output; the same shape -> polyreduce -> uv_auto -> normal is the light '
        'mesh and the output. bake {high, resolution, maps} writes artifacts/bake/<map>.png: normal (green +V, flip_green 1 for '
        'DirectX), ao, height (0.5 is the light surface), curvature (0.5 flat, bright edges, dark hollows) and, from the shape '
        'itself, color, roughness and metallic with worn edges and dirty hollows (bake.wear; edge_width sets how wide in m, edge_amount and dirt_amount how much). '
        'sculpt_detail is computed per texel, '
        'so size may be a few texels wide without a dense mesh. Use the maps in a materials entry as bake_normal, bake_color, '
        'bake_roughness, bake_metallic (normal_texture, base_color_texture ...); leave base_color, roughness and metallic out '
        'there, because a number is multiplied with the map. '
        'Read bake in the reply: warnings, texel_size '
        '(keep details at least 4 texels wide), missed (raise max_distance), covered, uv_overlap (lower merge_threshold of uv_auto). The example bake_detail does it '
        'in one job.'),
    'uv': ('automatic seams, uv islands and packing, compare layouts in a page',
        'Unfold a mesh automatically: shape -> uv_auto -> normal as output, delivery hip_bgeo_glb. uv_auto finds the seams, cuts '
        'the islands and packs them; with tries 6 it makes six patterns and keeps the best. Read sculpts in the reply: usage '
        '(share of the texture in use, 0.65 = 65%), islands, overlap (0), stretched, seam_length, patterns (the same for every seed; same_as: '
        'no different from that seed, common on simple boxes) and warnings. Then call uv_view {"job", "node"}: it opens a page in the browser of the user, '
        '2D map and 3D model side by side, where they compare the patterns and click islands and faces. To use a pattern they '
        'chose, or for more: run the job again with that seed and tries 1, or with a higher seed. Fewer, larger islands: raise '
        'merge_threshold (0.4-0.5); overlap or stretch: lower it. uv_view also shows the uv of any .glb of the import folder. The example uv_layouts does it.'),
    'rigid': ('falling and colliding pieces with a contact report',
        'Rigid bodies (falling, stacking, colliding boxes, balls, fracture pieces): name each piece (name '
        'node, or box -> scatter -> voronoifracture, whose pieces report as piece<n>) -> merge -> sim_rigid '
        'pieces name (or pieces connected), sphere_group for balls, static_group for walls, input 1 a static '
        'collider; the reply has the contact report (contacts, first_contact_frames, end_intersections, '
        'max_penetration).'),
    'fit': ('lay a ring, belt or strip on a body and read the gap',
        'Fit a ring, belt or strip to a body: model it around the origin with a guide curve along it -> '
        'surface_fit (input 1 the body, input 2 the guide, origin and orient from an attachment point) -> '
        'normal; the reply lists the gap around the whole guide and the contact places.'),
    'lod': ('fewer polygons with the same look, levels of detail',
        'Fewer polygons, still quads, same look: quad_reduce (goal look; max_deviation in percent of the size, .3 is hardly visible; '
        'goal count for a number). It keeps uv seams, materials, normals, weights and saved shapes, and puts triangulated GLB/FBX '
        'models back into quads. A skinned model: assembly_job with the .glb or .fbx (skin true) -> job_output with part and '
        'parts[].copy.converted.sha256 -> quad_reduce -> assembly_job again (skin true, the same skeleton); weights are carried bone by bone. Read quad_reduces in the reply: warnings (hardly_reduced: try_deviation is the value that would work), after.quad_share, deviation.max_percent, uv_shift. '
        'detail_group keeps more faces where a character bends. For even fewer faces bake the lost relief into a normal map: '
        'topic bake, with quad_reduce instead of polyreduce. The example quad_light does it. '
        'Levels of detail: chain polyreduce nodes (percentage of their input, or target poly_count with '
        'count), preserve_quads 1; exports writes the intermediate levels, the output node is the last level.'),
    'groups': ('select parts by group ids',
        'Groups: group_box, group_normal, group_every, group_expression (VEX, approval), group_combine, '
        'group_rename and ray with hit_group 1 make a group; later nodes name it by that node id (never by a '
        'pattern), group_name only sets the Houdini name. group_transfer copies a group of input 1 onto '
        'input 0 (still named by the maker id); group_delete removes it.'),
    'textures': ('normal, ORM and other maps as PNG, materials',
        'Textures and materials: for a ready look use the surface block (topic surface). The textures block of sop_graph_job is its own COP2 graph (nodes, '
        'connections, outputs; no input files needed) and saves each output as a PNG. Normal map: a tileable '
        'height image -> cop_height_to_normal (cop_tile_noise, cop_cells, cop_bricks tile by themselves; height_scale is the height of white as a fraction of the '
        'image width; green is +V, flip_green 1 for DirectX). ORM map: cop_channel_pack (occlusion, '
        'roughness, metallic on inputs 0-2; with no metallic image set blue "zero"). cop_emboss is a lit '
        'relief picture, not a normal map. The reply gives has_srgb_chunk, min_alpha and mean_rgba of each '
        'PNG, so you need not open it. To use an output, name it in a materials entry (base_color_texture, '
        'roughness_texture, metallic_texture, emission_texture), give the geometry a uv (uv_auto) and assign the '
        'material with output_material. The shader multiplies base_color, roughness and metallic by the texture: set them to 1 '
        'when the image holds the final values (metallic defaults to 0). The example pbr_textures makes a tileable albedo, normal and ORM set.'),
    'surface': ('layered materials with wear, dirt, rust, paint (Substance-like)',
        'Layered material as a PBR set: the surface block of sop_graph_job. layers, the lowest first: each takes a material '
        '(steel, rust, paint, wood, brick, fabric, dust, ... all listed in the schema) and may change color, roughness, relief, '
        'scale or pattern; every layer after the first has a mask: where noise (patches), edges (worn corners), hollows (dirt, '
        'rust), high, low (moss, snow, water between stones), pattern (e.g. scratches) or image. outputs are base_color, normal, '
        'orm, roughness, metallic, ao, height as cop/<map>.png, all tiling unless a bake or an image is used. apply 1 also puts the '
        'material on the output, which needs a uv (uv_auto). For wear that follows the shape of a model: first a job with bake '
        '(maps normal, ao, curvature), then try layers in cheap jobs with surface.bake {"job", "curvature": sha256, "ao": sha256, '
        '"normal": sha256} from bake.files of that reply; or bake and surface.bake 1 in one job. Patterns run in uv space, so they '
        'break at uv seams. Tune: amount and softness of a mask first, then relief and height_scale (0.005 fine, 0.05 deep). For '
        'anything the layers cannot do, build the textures graph yourself: cop_tile_noise, cop_cells, cop_bricks, cop_weave, '
        'cop_scratches, cop_scatter -> cop_warp, cop_scan, cop_height_mix -> cop_gradient_map, cop_mask_mix -> outputs. The examples '
        'layered_surface and worn_prop are ready to adapt.'),
    'render': ('pictures, placement, animation, variations, new HDAs',
        'See, place and vary the result: render draws one Mantra PNG (camera, light, up to 640x480; aovs for '
        'depth and normals, turntable for a contact sheet); scene places up to 16 objects with parents; '
        'animation adds keyframes or CHOPs on them; wedge varies one number of one node over 2-6 values and '
        'writes each result; node_ops links parms with channel references or HScript (approval); make_hda '
        'saves job nodes as a new HDA with chosen parms on top. All are optional blocks of sop_graph_job and '
        'can be combined with the same nodes.'),
    'assembly': ('put parts together, bones, weights, morphs, spring chains, game FBX/GLB',
        'Assemble a model, rig it and export for a game: list_import_files (sha256 of each file) -> '
        'assembly_estimate -> assembly_job with parts (job outputs or .bgeo/.fbx/.glb files; names or groups '
        'pick pieces; skin true keeps weights), rig.skeleton (a skeleton .json or the skinned file itself), '
        'optional morphs, variants and rules, and export (fbx and/or glb with skin weights and morphs, '
        'colliders, render; hierarchy gives separate static pieces their own pivot and parent in the GLB; '
        'accessories writes parts that swing on added chains as GLBs with their own skeleton and keeps the '
        'body skeleton as it was). Spring bones on an existing skin: rig.add_chains then rig.chain_weights '
        'on a point group or name values (radius limits the reach, weights_from copies weights from another '
        'geometry with the same points); every point outside them keeps its weights to the bit. '
        'rig.test_pose checks a swing in Houdini and in the GLB/FBX. inspect_assembly with the job_id lists '
        'the file dependencies of the assembled HIP and the parms to edit in it. A new bone tree for one '
        'mesh: sop_graph_job rig (Capture Proximity). A .hip to hand over as one file (geometry inside, materials, camera and '
        'lights): export.standalone_hip true with export.materials and export.render; look_template of this topic is a start.'),
    'proportions': ('change body proportions of a rigged model',
        'Change the proportions of a rigged model: rig.parametric in assembly_job takes one table of joint '
        'positions and section scales and carries weights, morphs and binds along. assembly_controls_job '
        'takes named controls and up to 3 sets of values, runs the assembly for each (up to 5 Houdini runs, '
        'one budget job, several minutes) and compares every GLB with the defaults. If only the bones were '
        'moved, check the result with compare_rebind.'),
    'check_files': ('compare GLBs, check motion, measure images, without Houdini',
        'Check finished files without Houdini or budget: compare_skinned (two skinned .glb, every '
        'difference), compare_rebind (only the bones should have moved), motion_check (ground contact, '
        'turned or folded faces and joint determinants through an animation), measurement_report (PNG '
        'silhouettes and values measured in another program, tied to file hashes). '
        'Did a change touch only what it should: array_changes with base (before), target (after) and expected (the arrays meant to change, such as "face.morph.*") -> ok false names what else changed; '
        'only the changed rows come back (job_result path changed[0].values), or all of them in a file with write true. A whole delivery: pairs [{base, target}, ...] -> one short list with name and hash of every file and only the parts that changed.'),
    'contacts': ('do parts of a character go through each other while it moves',
        'motion_contacts with skin and parts (whole meshes, or faces of one mesh by follows, materials, box or faces); the default tries every two parts, pairs names the ones that matter. Take the motions of the game: '
        'an animation of a .glb, or matrices recorded there in a .json of the import folder ({joints, times, matrices}). contacts: the worst moment of each pair with face numbers of both meshes; crossing_at_rest was built that way. '
        'Then correct: clothes_check fix for a garment on a body, skin_update for weights of named points, mesh_deform with the face region for the shape; and motion_contacts again with the same parts and before = the old file: only the pairs that changed come back. A short motion needs a higher fps. '
        'Only weights or places of joints may change: skin_update (rows, or from = the file edited elsewhere) writes a file in which all else is proved to be the same; array_changes proves it for a file made elsewhere, with expected ["*.JOINTS_0", "*.WEIGHTS_0"].'),
    'projection': ('did laying a shape onto a surface tilt it, sink it or lift it',
        'projection_check with before and after (the same mesh in the same order), regions [{name, part, on}] and the gap that is right -> found names the cause: *_already means the source was so (correct the source), *_by_projection means the '
        'projection did it (another direction, less smoothing, or a rigid move of that piece: surface_fit keeps cross sections, shape_follow rigid_group keeps hard pieces). worst gives face numbers for mesh_deform. Then variation_check crossings.'),
    'equipment': ('do clothes and ornaments made apart fit the bones of the body',
        'Equipment with bones of its own: skeleton_check with body and all equipment files at once -> read do_not_fit: joints by kind of fault, meshes with largest_jump (how far they move on the body skeleton). '
        'missing with a name after -> is only called differently: rename there, or give rename when that is meant. other_place on several joints: the equipment was made for another version of the body. '
        'Correct it where the equipment is made: take the skeleton file of the body and bind again (character_rig follow with the body, character_swap, or assembly_job with rig.skeleton), then skeleton_check again, '
        'compare_rebind for shape and weights, clothes_check for motion.'),
    'variations': ('check body types, expressions and attached parts against a base: crossings, fixed faces, spring-bone colliders',
        'Several shapes of one model: variation_check with base, states (files with the same points, or morph values: 0, 50, 100 %) and expressions -> mark strength 0 as identical; name '
        'in fixed what must stay, in attachments each part and the surface it sits on, in crossings the two sides (or one, against itself) with joints as boxes around overlaps that are '
        'meant (a neck in a body, a horn in a head). Read bad: the rows with a problem; job_result path rows[n].crossings gives every place with depth before and after, and face_pairs the '
        'face numbers of the file. new and deeper surfaces are faults of the state; continued ones were in the base (base_crossings). sway compares the collision shapes of spring bones: '
        'export them with assembly_job export.colliders or give them per state as colliders. Correct: sculpt or change the morph there, mesh_untangle to push faces apart, then the same call again. '
        'Eyes: in eyes name each eye (eye, skin, iris) with closed_by = every morph that closes it, and use combine {each: [blinkLeft, blinkRight], with: [happy, angry]}: still_open, lid_too_far_forward or back '
        '(against the closing morph alone), iris_deformed. closed_more_than_once: two morphs close the same eye, so the game must lower one of them (weight 1 minus the other) or the mood needs a version without its lids. '
        'It looks at the rest pose only; for motion clothes_check and motion_check.'),
    'large_mesh': ('change a part of a model that is too large for the Houdini jobs, with the same point order',
        'A part of a large finished .glb or .obj: mesh_deform {model} lists meshes, sizes and joints -> mesh_deform with edits: move, rotate, scale, inflate, smooth, each with a region '
        '(meshes, box, sphere, path, points, bones, seed) and fade; hold for places that must stay -> read turned_faces, warnings, checked (all else compared with the old file) -> picture_compare. '
        'Freer shapes: mesh_deform with take (a region of at most 20000 points) -> sop_graph_job: job_output {job, sha256, format obj, max_points} -> sculpt, bend or other nodes that keep points and faces '
        '(no remesh, fuse, subdivide), delivery hip_bgeo_obj -> mesh_deform on the same model with edits [{do: put_back, part: {job, sha256} of the take, result: {job, sha256} of geometry.obj, fade}]. '
        'Several parts: take each from the same model, put all back in one call. Points at the border of the part keep the surface closed; fade makes the change run out before it.'),
    'weights': ('find and correct skin weights that tear or drag the mesh when the character moves',
        'Bad weights: weights_check {skin} -> read meshes[].bad_edges and areas[]: where (centre, radius at rest), the two vertices of the worst edge '
        'with their weights, pulled_apart_by, stray_patch (this joint does not belong there); picture true shows it, colours writes a .glb coloured by '
        'stretch or by one joint. Then the same call with fix {}: stray patches go, weights are evened out around bad edges only. Where that is not '
        'enough or takes the wrong joint, fix.rules with near and radius of the area: never or only for joints (a sleeve near a hand: never the hand), '
        'follow for hard parts, hold for places that must stay. Read fix.bad_edges [before, after] and areas_left. A sharp bend with few faces needs more '
        'edge loops, not other weights. Clothes and body changed: clothes_check again, because they now move differently.'),
    'clothes_motion': ('keep clothes and ornaments from breaking through the body when the character walks, jumps, squats',
        'Clothes that cut into the body already at rest or are too tight: clothes_fit first (motions ["walk"] also makes room for the stride); it changes their shape. '
        'Clothes that hold in motion: (assembly_job export glb with body and clothes skinned, or a .glb of the import folder) -> '
        'clothes_check with body, clothes and motions, one garment per call -> read clothes[].where and the worst place -> the same '
        'call with fix {} -> read fix.before, fix.after and fix.warnings -> use {"job": fix.job, "sha256": fix.sha256} as skin for '
        'the next garment, for motion_check or for compare_skinned. body is what stays underneath: for a jacket name the shirt '
        'there too. Hard ornaments: rigid true, so a buckle is not bent. If the body mesh ends at the neck or hands, name the head '
        'and hand meshes in body as well. Fits that are wrong at rest (under_the_body_at_rest) are not judged: correct the shape first '
        '(shrinkwrap, detangle_collider, sim_solver). Faces are taken out of the body only under cloth that covers them; keep the '
        'source file for other outfits, or use hide none. Faces that only close a neck, sleeve or hem: name them in openings. For the last check add measure {} (crossing faces between the vertices, smallest distance); after a small change give since = the version checked before. fix.after not ok: with a tight garment try blend 0.08 or cover 0.05; '
        'where a limb folds sharply some touching stays. Skirts, coat tails and capes that hang loose: '
        'cloth_motion_job {skin, body, garment, motions}, with character_rig bind follow before it, a belt on top goes into over (cloth still breaks through: slow 3); it simulates the cloth over the moving body and gives the garment bones and animations. '
        'Cords, ribbons, tassels, braids and pony tails: cord_motion {skin, body, cords, motions} (chains instead of cords when they have bones already); a braid of several strands needs together true; name in body the clothes they lie on; '
        'keeps its modelled shape too little: raise stiffness; run it after cloth_motion_job and with its animations as motions, so that both move together. '
        'For swinging by the game alone: assembly_job rig.add_chains with colliders, and check a motion recorded in the game. The ready '
        'motions are tests, no animations to deliver. '
        'When a person should judge, or to show them the result: motion_view with the same skin, body, clothes and motions opens a page that plays the motion, colours the places and goes to the worst moment. '
        'They mark places as repair or fine and write notes, then paste the text of the page, or save a JSON file: review_import {file} without review reads it, moment says which motion and time a note is about.'),
    'sound': ('sound of bells, tags and charms that fits a motion, as WAV',
        'motion_sound: skin = the finished .glb, motions as in clothes_check, clothes = the meshes the ornaments lie on, items = what hangs where: {name, joint, at [x, y, z] of the fastening on the surface of the clothes at rest, '
        'kind bell or pieces, cord, sound {preset}}. Ornaments need not be in the file. Take at from inspect_assembly or model_look (low, high). Read the hits of each item: none means nothing struck, see warnings; hardest should fall where the '
        'motion is hardest. You cannot hear it: the page is for the user, who changes material, size, ringing and beating by sliders and gives back a text with items; put its sound, volume and pan into the items by name and run again. '
        'Hits known from elsewhere (rigid bodies, foot contacts of a game): items [{name, hits [[second, speed in m/s]], sound}] and seconds, without skin.'),
    'character': ('a whole character from drawn pictures: body, hair, clothes, textures, bones',
        'A character from pictures. The pictures come from the user or an image AI; everything in 3D is done here. Tell the user which pictures are missing and wait for them. '
        '(1) Pictures, PNG, one plain background, no shadow, text or perspective, always the same pose (arms held away from the body) and size: the finished character from '
        'front, left, back, right, better every 30 degrees; the bare body (in underwear, without hair) as normal maps from front, side, back; hair alone and head alone from four sides; each '
        'large garment alone. (2) Body: node turnaround_body (topic turnaround), then sculpt where it differs; or a body file of the user. picture_compare until the outlines '
        'fit, about 0.95. (3) Joints early: character_rig with the body and write false; correct the pictures or joints now, not at the end. (4) Hair: picture_compare close_up '
        'on the head with the pictures of the finished character (a picture of the hair alone does not fit over a bald body), picture_trace for the 6 to 20 largest locks (with also, a second view), '
        'hair_locks with fill, head and cap (the scalp takes the colour of the hair) and fit = the pictures of the finished head from front, left, back, right: it moves the locks to the drawn outline and returns the paths; add fit.color (the hair in light and shade) so that fringes are fitted too, and covers for eyes and brows; read check: thin strands that sink into others, locks through each other (separate true); keep names a parting or a strand that stands up. Then compare that .glb with the hair picture; send again with other numbers. Lines read along an outline are the outside of the hair: move them about '
        '1 cm inwards, belly about 0.4. '
        'A face that has to look right: a head of its own from pictures of the bald head (turnaround_body form head, topic turnaround), its seam under collar or hair. A picture called 45 degrees is often drawn at 25 to 35: name such views frontleft, frontright, the angle is searched.'
        ' (5) Clothes from the inside out: fitted ones as in the example clothes_from_body, loose ones as cloth_attach, hard ornaments from boxes, tubes, curves and '
        'polybevel; fuse (.003) between clip and polyextrude; compare each with its picture before the next. (6) uv and textures: uv_auto, then the paint block (topic turnaround), or bake and surface; head and body with '
        'textures of their own: merge the parts that share one image, then one uv_auto (uv_overlaps, uv_missing: a part brought its own uv or none); arms that hang elsewhere in the picture put their colours on the skirt: '
        'move a copy of the mesh to the pose of the picture for paint, the image fits the original; example head_split with paint.group, never paint a head alone; hair with uv packed; hair and clothes with paint.own_colors 1, so that no eye or hand lands on them; a head of its own with paint.lines = its sheet of normals: eyes, brows and mouth then land on the drawn ones; resolution 2048 keeps thin lines whole; line_match of .5 to .6 is a good fit and much_is_not_shown is normal there (hair hides the scalp), but look at the painted head from close up for steps at the outer ends of the brows and scraps of lashes (cure: ask for the same head in colour with the fringe combed back, paint the face from it with the fringe and side locks left out of the mesh, the hair from the first picture); a light head: turnaround_body again with target_quads 3000 to 4000, as quad_reduce stops early on a face; put it on the body as in the example head_on_body. The .glb of that job shows no texture: character_rig puts paint/color.png on with material.base_color_texture. (7) Faces: quad_reduce, body and clothes first, 10000 to 20000 for the whole figure is common in games. (8) character_rig '
        'with all parts: body, follow for clothes, rigid for eyes and buckles, chains for long hair and capes. Changing one part of the finished .glb later (new face, other hair, new colours): character_swap; bones, animations and simulated cloth stay. (9) weights_check, fix {} where edges tear; then clothes_check per garment with walk, jump and squat, fix '
        '{} where it breaks; a loose skirt or cape: cloth_motion_job. (10) model_look of the finished .glb: wrong in clay is the form, wrong only in colour the texture; picture_compare in all views and close_up of the face, then review_open so that the user can mark what to change. A figure takes '
        'more Houdini jobs than 6: before step 2 ask the user to start the server with BOUNDED_MCP_JOB_BUDGET, such as 60. Report the numbers of picture_compare and the '
        'open warnings; do not call it finished because a tool ran.'),
    'pictures': ('make a model match reference pictures, trace lines from them, give a new character bones and weights',
        'Work from pictures: put PNGs with a plain background into the import folder (one picture per view, or a sheet) -> list_import_files -> '
        'picture_compare {model, pictures} -> read views[].outline (where, how thick, on which side: only_in picture = the model is too thin there); close_up at the worst place, or show [view], for an image -> '
        'small and middling differences of proportion: picture_fit corrects them by itself (move without the face, or with landmarks for it) and returns the best state; new form: sculpt move or clay_buildup at those places, other nodes for size -> picture_compare again with the new job. Work from the large '
        'differences to the small ones; look at the face with close_up. The outlines cannot show hollows: compare an image too, and give landmarks (corners of eyes and mouth, nose tip, chin) for a face; parts tells how much of an ear or a hand every view shows. Lines (a hem, a belt, a lock of hair, a '
        'seam): picture_compare close_up for the square, then picture_trace with points in that square -> path for sculpt strokes, curve -> sweep, or chains. '
        'Bones: character_rig with the body alone and write false -> look at the image, correct with joints -> then all parts with bind -> clothes_check, one garment per '
        'call -> picture_compare of the finished .glb. mesh_untangle with fix parts thighs, armpits or folds that go through themselves, before the bones. Raise all parts to their final place first; character_rig moves nothing. Materials: textures of earlier jobs '
        '(paint, bake, surface) go into parts[].material.'),
    'hip': ('read or edit an existing .hip, add bones to its rig',
        'Look at or change an existing .hip: list_hip_files -> hip_inspect_job (node paths and parms) -> '
        'hip_edit_job (numeric/menu parms only, saved as a new file, optional render) or hip_rig_job (new '
        'bone chains under existing bones, and weights for chosen points only).'),
    'hda': ("use the user's own HDAs",
        "Use the user's HDAs: hda_library_job (assets, parms and ranges) -> user_hda0..2 nodes in "
        'sop_graph_job.'),
    'requests': ('send and read less: base, patch, ids, short replies',
        'Every reply of a tool that takes a real request has an id such as r12; ids stay valid after a restart of the server. '
        'base: {"base": "r12"} is that request again; an estimate id runs the job, a job id can be estimated. sop_graph_job '
        'also takes the name of an example: {"base": "cloth_drape"}. Fields sent beside base replace those of the base. '
        'patch changes single values, path to value: "wing.size" is the param of the node (or lock, part, texture node) with '
        'that id or name; "nodes[3].params.size" and "render.camera.focal" work too. A path ending in * multiplies '
        '("wing.size*": 1.05 or [1, 1.05, 1]; a left-out value counts as its default), in + adds to a number or appends to a '
        'list ("nodes+": {...}, "connections+": [...]), in = replaces an object that would else be merged. null removes; '
        'a removed node takes its connections along. "connections.a>b" is the connection from a to b. A refused request also '
        'has an id (error.data.base): send only the corrected field. '
        'Files: {"job": "r12"} stands for job and sha256 of an earlier job in job_output, assembly sources, model, skin and '
        'so on; add "file" when several fit. For import files the first 8 digits of the SHA-256 are enough. "ref:r12.chains" '
        'as a value puts in that part of a reply. '
        'save_as with a request that works keeps it under a name for later bases, for your own '
        'templates. Several calls in one: run_batch, e.g. steps estimate, job {"base": "$1"}, picture_compare with model '
        '{"job": "$2"}. Looking for the best value of something: run_batch {"tool": "sop_graph_job", "base": "r12", "grid": '
        '{"wing.size*": [0.95, 1, 1.05]}, "then": [{"tool": "picture_compare", "arguments": {"base": "r13", "model": {"job": "$1"}}}], '
        '"best": {"path": "overlap.mean", "want": "max"}} runs and measures each inside the server and returns the winner, its '
        'gain over the base, and one number for each other; repeat around the winner while beats_base is true. Each candidate of a '
        'job tool uses one Houdini job. '
        'Replies: id, ok, warnings, the main numbers; after a patch only what differs from the base (same_as_r12). more lists '
        'what was shortened: job_result {"id": "r12", "path": "simulations[0].cloth"}; path files gives the SHA-256s, * all, '
        'request what was sent. "response": "full" with any call returns everything at once.'),
    'folders': ('input and output folders, job budget, restart',
        'Folders: the user sets them when the server starts. When a library in server_status is not ready, '
        'tell the user its action. When the user listed several folders (libraries.<name>.choices), '
        'session_library switches to one of them by name for this server process after the user approves it. '
        'Never ask for or send a path. When the Houdini jobs (6, or BOUNDED_MCP_JOB_BUDGET) are used up, the user restarts the server (or '
        'reconnects it in the client); before long work ask them to start it with a higher number; files of earlier jobs stay usable by job_id and sha256. '
        'Files attached to the chat are not in the import folder, and the server cannot fetch them: ask the user to put them there, or, when you '
        'can write files and they agree, copy them yourself under new names that start with temp_, then list_import_files. Jobs keep their own copy '
        'of what they read, so afterwards delete those temp_ copies, and nothing else in the folder.'),
}

# The first part of a tool description that is longer than CLIENT_TEXT_LIMIT.
SUMMARIES = {
    'sop_graph_job': (
        'Build geometry from a list of nodes in a NEW isolated Houdini job and get checked files (HIP, BGEO, '
        'OBJ or GLB). Call sop_graph_estimate with the same arguments first. Request: nodes [{id, type, '
        'params}] (up to 64), connections [{src, dst, input}] running forward only, output (the node to '
        'deliver); every node must feed the output. tool_help {"tool", "nodes": [types]} gives the '
        'inputs, params and defaults of a type: modelling, UV, groups, VDB, heightfields, fracture, simulation '
        '(sim_cloth, sim_softbody, sim_grains, sim_solver, sim_rigid), surface_fit (lay a ring or belt on a '
        'body), shape_follow (parts follow a simulated light shape), sculpt / sculpt_mirror / voxel_build / voxel_remesh / sculpt_detail (brushes, masks, voxels, fine relief), uv_auto, turnaround_body (quad base body from front, side and back pictures), part_group / part_names (named parts of a review), quad_reduce (fewer quads, same look), shape_save / shape_apply / shape_transfer / shape_compare (shape keys), file_import / alembic_import (files as list_import_files shows them), job_output (an earlier '
        'job by job_id and sha256), user_hda0-2, labs_*, vex_wrangle (user approval).\nOptional blocks: '
        'delivery (hip_bgeo_glb adds a GLB), final_check (do faces survive when the piece is scaled down '
        'later), surface (stack of ready materials with masks -> PBR maps), textures (own COP2 graph -> PNG: patterns, masks, normal, ORM), '
        'bake (normal, AO, height, curvature and wear maps from a detailed mesh), paint (colour texture from front, side and back pictures), materials + output_material, render (Mantra PNG), scene (objects and parents), animation, exports '
        '(bgeo.sc/obj/ply/stl/abc/fbx), wedge (vary one number), make_hda, node_ops (channel links, HScript, '
        'keys), rig (new bones for one mesh, skinned FBX).\nReply: job_id, files with sha256 (pass them to '
        'later jobs) and a report per block. Ready requests: sop_graph_examples. Call order per goal and the '
        'full text of this description: usage_guide {"topic": "sop_graph_job"}.\nDetails: '),
    'assembly_job': (
        'Put finished parts into one NEW HIP, optionally with bones, skin weights and morphs, and export a '
        'game FBX/GLB that is read back and checked. Call assembly_estimate with the same arguments first. '
        'parts (up to 32): [{id, source, max_points}], source {"job","sha256"} (an earlier job output) or '
        '{"file","sha256"} (.bgeo, .bgeo.sc, skinned .fbx/.glb from list_import_files); optional '
        'names/groups (pick pieces), translate/rotate/scale, skin true (keep its weights), morphs, min_size.\n'
        'Optional rig: skeleton (a skeleton .json or the skinned file itself), add_chains + chain_weights '
        '(new swinging bones, weights only on chosen points), parametric (new proportions), basis, '
        'test_pose. Optional variants and rules (which parts show together).\nOptional export: format fbx/glb '
        'or formats, split_names, joint_axes, materials + material_assign, colliders, attachments (points on '
        'the surface tied to a bone), hierarchy (own pivot and parent for static pieces), accessories '
        '(swinging parts as GLBs with their own skeleton), render with a pose, standalone_hip (one .hip without a parts folder).\ndelivery is always hip_bgeo. Reply: job_id, export.files '
        'with sha256, stages with seconds, and one check per block; a failed job names its stage. '
        'inspect_assembly opens the result again and lists what can be edited; compare_skinned compares its '
        'GLB with another.\nA request template and the full text of this description: usage_guide {"topic": '
        '"assembly_job"}.\nDetails: '),
}

ASSEMBLY_TEMPLATE = {
    'parts': [{'id': 'body', 'source': {'file': 'character.glb', 'sha256': '0' * 64}, 'max_points': 20000, 'skin': True},
              {'id': 'hat', 'source': {'job': '0' * 32, 'sha256': '0' * 64}, 'max_points': 5000,
               'translate': [0, 1.6, 0]}],
    'rig': {'skeleton': {'file': 'character.glb', 'sha256': '0' * 64}},
    'export': {'format': 'glb', 'hierarchy': [{'mesh': 'hat', 'parent_bone': 'Head'}]},
}

LOOK_TEMPLATE = {
    'parts': [{'id': 'body', 'source': {'job': '0' * 32, 'sha256': '0' * 64}, 'max_points': 20000},
              {'id': 'trim', 'source': {'job': '1' * 32, 'sha256': '0' * 64}, 'max_points': 5000, 'translate': [0, 0.5, 0]}],
    'export': {'format': 'glb', 'standalone_hip': True,
               'materials': [{'name': 'paint', 'base_color': [0.6, 0.05, 0.04], 'roughness': 0.35},
                             {'name': 'steel', 'base_color': [0.55, 0.56, 0.58], 'metallic': 1, 'roughness': 0.5}],
               'material_assign': [{'part': 'body', 'material': 'paint'}, {'part': 'trim', 'material': 'steel'}],
               'render': {'camera': {'position': [2.2, 1.6, 3.2], 'look_at': [0, 0.5, 0], 'focal': 50},
                          'light': {'type': 'area', 'position': [2.5, 3, 2.5], 'look_at': [0, 0.5, 0], 'intensity': 25},
                          'extra_lights': [{'type': 'area', 'position': [-3, 1.5, 2], 'look_at': [0, 0.5, 0], 'intensity': 4},
                                           {'type': 'area', 'position': [0, 2.5, -3], 'look_at': [0, 0.5, 0], 'intensity': 6}],
                          'environment': 0.3, 'resolution': [640, 480], 'samples': 4, 'engine': 'pbrraytrace'}},
}


def guide():
    """The whole guide: what initialize carries after START, for clients that read all of it."""
    lines = ['Details (usage_guide returns the same by topic).', STEPS, 'Goals and their call order:']
    lines += ['- ' + TOPICS[name][1] for name in TOPICS]
    return '\n'.join(lines + [RULES, 'Approval: ' + APPROVAL])


def usage_call(args, descriptions):
    """{} lists the topics; {"topic": name} gives one; a long tool name gives its full description."""
    if not isinstance(args, dict) or set(args) - {'topic'}:
        raise ValueError('usage_guide takes only topic (optional)')
    if 'topic' not in args:
        return {'steps': STEPS, 'topics': dict((name, TOPICS[name][0]) for name in TOPICS),
                'full_tool_descriptions': sorted(SUMMARIES), 'rules': RULES, 'approval': APPROVAL,
                'next': 'Call again with {"topic": one of topics or full_tool_descriptions}.'}
    topic = args['topic']
    if not isinstance(topic, str):
        raise ValueError('topic must be text')
    if topic in SUMMARIES:
        value = {'topic': topic, 'text': descriptions[topic]}
    elif topic in TOPICS:
        value = {'topic': topic, 'text': TOPICS[topic][1], 'rules': RULES}
    else:
        raise ValueError('unknown topic %r; one of %s' % (topic, ', '.join(list(TOPICS) + sorted(SUMMARIES))))
    if topic in ('assembly', 'assembly_job'):
        value['request_template'] = ASSEMBLY_TEMPLATE
        value['look_template'] = LOOK_TEMPLATE
        value['template_note'] = ('The shape of an assembly_job request, not a runnable one: a skinned GLB of the import '
                                  'folder with a hat from an earlier job on its Head bone. Put in your own files, '
                                  'hashes, job id and bone name, then call assembly_estimate. look_template: a material '
                                  'per part, key, fill and rim light, camera, and one .hip with all of it.')
    return value


def usage_schema():
    return {'type': 'object', 'additionalProperties': False,
            'properties': {'topic': {'type': 'string', 'enum': list(TOPICS) + sorted(SUMMARIES)}}}
