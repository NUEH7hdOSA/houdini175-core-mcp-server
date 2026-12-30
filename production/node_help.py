"""What a first-time client needs to wire a sop_graph_job node: its inputs, what it does, and what its
parameters mean.  Data only: production_adapter puts it into the sop_graph_job input schema (a description on
every node type and on the parameters listed here, plus the default the server uses when a parameter is left out).

Conventions every note follows: lengths in metres, Y up, angles in degrees, frames at 24 fps.
Python 2.7 and 3 compatible, no Houdini imports.
"""

# Input roles of nodes that take more than one input, or whose single input is easy to misread.
INPUTS = {
    'merge': 'inputs 0-7, contiguous from 0',
    'boolean': 'input 0 A, input 1 B',
    'copytopoints': 'input 0 the geometry to copy, input 1 the target points',
    'sweep': 'input 0 the cross section, input 1 the backbone curve',
    'voronoifracture': 'input 0 the closed mesh to fracture, input 1 the cell points (e.g. scatter)',
    'boolean_fracture': 'input 0 the closed mesh, input 1 the cutting surfaces',
    'attribtransfer': 'input 0 receives the attribute, input 1 the source that has it',
    'attribcopy': 'input 0 receives the attribute, input 1 the source with the same element count',
    'group_transfer': 'input 0 receives the group, input 1 the source that has it',
    'ray': 'input 0 the points that move or are tested, input 1 the surface the rays hit',
    'windingnumber': 'input 0 the query points, input 1 a closed mesh',
    'blend_shape': 'input 0 the base shape, input 1 a target with the same points',
    'shape_blend': 'input 0 the first shape, input 1 the second with the same points',
    'point_deform': 'input 0 the shape to deform, input 1 the rest points, input 2 the same points deformed',
    'attrib_from_volume': 'input 0 the polygons, input 1 an SDF volume',
    'switch': 'inputs 0 and 1; param input picks one',
    'bulge': 'input 0 the geometry, input 1 the shape of the push',
    'magnet': 'input 0 the geometry, input 1 the shape of the pull',
    'vdb_combine': 'input 0 VDB A, input 1 VDB B',
    'vex_wrangle2': 'input 0 the geometry run over, input 1 read with point(1, ...) etc.',
    'detangle_collider': 'input 0 the shape with prevpos (from attribcopy), input 1 a static collider',
    'surface_fit': 'input 0 the accessory, input 1 the surface (body) it lies on, input 2 the guide: one polyline or '
                   'closed polygon along the middle of the accessory (circle, curve, resample; at most 256 points)',
    'shape_follow': 'input 0 the parts to carry (polygons), input 1 the light closed surface at rest (<=5000 points), input 2 '
                    'the same surface, same points and faces, after it was simulated or moved',
    'sculpt': 'input 0 the mesh to shape (polygons; its points move, the faces stay)',
    'sculpt_mirror': 'input 0 the shape after one side was changed, input 1 the same points before the change',
    'voxel_build': 'inputs 0 and 1: two closed shapes; subtract takes input 1 away from input 0',
    'voxel_remesh': 'input 0 any polygons: overlapping parts are welded, holes are closed',
    'sculpt_detail': 'input 0 the detailed mesh (polygons); usually the end of the bake.high branch',
    'uv_auto': 'input 0 the light mesh (polygons)',
    'quad_reduce': 'input 0 the finished model (polygons, at most 20000 points): quads, or triangles from a GLB or FBX',
    'shape_save': 'input 0 the shape before (or the shape_save before this one), input 1 the same points and faces after the change',
    'shape_apply': 'input 0 the mesh to move; optional input 1 another mesh with the same points that has the saved shapes',
    'shape_transfer': 'input 0 the mesh that gets the shapes, input 1 the mesh that has them; their polygons may differ',
    'shape_compare': 'input 0 the shape before, input 1 the same points and faces after; the result is the shape after, coloured',
    'intersection_stitch': 'inputs 0 and 1 are cut along their intersection and stitched',
    'labs_uv_transfer': 'input 0 receives uv, input 1 the source with uv',
}
for _sim in ('sim_cloth', 'sim_softbody', 'sim_grains', 'sim_rigid'):
    INPUTS[_sim] = 'input 0 what is simulated, optional input 1 a static collider (<=5000 points)'
INPUTS['sim_solver'] = ('input 0 the shape the fixed per-frame steps act on, optional input 1 the lower layer it stays '
                        'outside of (body or inner cloth, <=5000 points, normals outward), optional input 2 its rest shape '
                        '(same points and faces) for stretch_iterations')

# One line on what a node is for, where the name alone does not say it or where it is easy to misuse.
SUMMARY = {
    'box': 'Box; size [x, y, z] m around center.',
    'sphere': 'Polygon sphere; radius m around center.',
    'grid': 'Flat polygon grid in the XZ plane (normal +Y) centred at the origin: size [x, z] m, rows x cols points. '
            'Move or tilt it with xform.',
    'tube': 'Tube along Y centred at center; radius m (two values for a taper).',
    'xform': 'Transform about the origin: scale, then rotate (degrees), then translate (Houdini default order).',
    'merge': 'Merges its inputs into one geometry.',
    'name': 'Writes a string attribute name on every primitive (or point): used by sim_rigid pieces name, keep_names, '
            'pack by_name and assembly names.',
    'polyreduce': 'PolyReduce 2.0 (LOD): keeps a percentage or a count of polygons or points. Projected points are '
                  'an upper bound (the input count); the reply reports the real counts.',
    'quad_reduce': 'Fewer polygons, still quads, and the same look: outline, uv seams, material borders, sharp edges, normals and point '
                   'attributes (weights, saved shapes) stay. goal look finds the smallest number of faces within max_deviation by itself; '
                   'goal count gives about count faces. Triangulated models are first put back into quads. The reply (quad_reduces) has '
                   'the faces before and after, the share of quads, the largest distance from the input in both directions, the uv shift '
                   'and warnings. Relief that is lost can go into a normal map: topic bake.',
    'remesh': 'Even triangles of about target_edge m; declare max_points (points it may make).',
    'fuse': 'Merges points closer than distance m (closes seams after cloth or mirror).',
    'clean': 'Removes degenerate primitives and, by default, unused points.',
    'group_box': 'Makes a group of the elements inside a box (center, size m). Later nodes refer to it by this '
                 'node id. element point or primitive.',
    'group_normal': 'Makes a group of primitives facing dir within angle degrees.',
    'group_every': 'Makes a group of every Nth element (take, every, offset).',
    'group_expression': 'Makes a group from one VEX expression such as @P.y > 0.5 (user-approved like VEX).',
    'group_combine': 'Makes a group from groups a and b (or, and, xor, sub).',
    'group_transfer': 'Copies the group of input 1 named by group onto input-0 elements within distance m. Later '
                      'nodes still refer to that group by the id of the node that made it.',
    'group_delete': 'Removes an upstream group; later nodes may not refer to it.',
    'group_rename': 'Renames an upstream group to group_name; later nodes refer to this node id instead.',
    'group_promote': 'Converts an upstream group between points and primitives.',
    'blast': 'Deletes (or keeps, keep_selected 1) the elements of an upstream group.',
    'ray': 'Projects input-0 points onto input 1 (method minimum: closest point; project: along dir or N). '
           'hit_group 1 makes a group of the points that hit, so later nodes can refer to this node id.',
    'surface_fit': 'Lays a ring, band, strip or chain along a surface: each cross section moves rigidly to its place on the '
                   'surface, so it keeps its shape. The reply (surface_fits) has the gap around the whole guide '
                   '(gap_min, gap_max, one entry per guide point), the contact places and any penetration. Drops N: put a '
                   'normal node after it.',
    'shape_follow': 'Carries detailed parts along with a light closed surface that a simulation (sim_softbody, sim_cloth) or any '
                    'node moved. One smooth motion for all parts, so touching parts stay together; rigid_group keeps hard '
                    'pieces undistorted; pin_group holds ends still. The reply (shape_follows) has the inner distance change '
                    'of each rigid piece, the gaps between parts and the stretch. Drops N: put a normal node after it.',
    'sculpt': 'Brush strokes on a mesh: raise, clay, clay_buildup, move, dig, smooth, pinch, inflate, groove and mask, each with a path near the surface, '
              'a radius and a strength; symmetry does both sides. Points move, none are added: use an even mesh whose edges are '
              'at most a third of the radius (voxel_remesh or subdivide first). The reply (sculpts) says per stroke what it '
              'touched and how far it moved, with warnings. Drops N: put a normal node after it.',
    'sculpt_mirror': 'Copies the change made on one side of a symmetric shape to the other side, whatever node made it. The '
                     'reply (sculpts) counts points without a partner.',
    'voxel_build': 'Adds, subtracts or intersects two shapes as volumes, so overlaps do not matter; blend rounds the joint, '
                   'grow thickens (minus: thins). One even new mesh without uv or groups.',
    'voxel_remesh': 'Like DynaMesh: welds everything into one even closed mesh of about voxel_size m edges, so stretched places '
                    'can be sculpted on. Parts thinner than two voxels are lost.',
    'sculpt_detail': 'Fine relief along the normals: wrinkles, pores, weave, noise or an imported image. As bake.high it is drawn '
                     'per texel, so size may be far smaller than the edges of the mesh; on the mesh itself it needs edges of at '
                     'most a third of size.',
    'uv_auto': 'Finds seams, unfolds and packs uv in one step. Put it after the last node that changes the shape and before '
               'normal. tries makes several patterns and keeps the best (texture use, less stretch, overlap and seams); the reply (sculpts) '
               'has usage (share of the texture in use), islands, overlap, stretched and all patterns, and uv_layouts names a page '
               'where the user compares them (tool uv_view).',
    'shape_save': 'Keeps the difference between two states of a mesh as the named shape (point attribute morph_<name>; the '
                  'difference of point colours too, as tint_<name>) and returns input 0 unmoved. Chain one node per shape. '
                  'assembly_job turns the shapes into GLB and FBX shape keys with morphs {"prefix": "morph_"}.',
    'shape_apply': 'Adds saved shapes, each times its weight; with every weight 0 the mesh is exactly the one that came in. The '
                   'reply (shape_keys) counts faces that turn over and says up to which share of the weights none does '
                   '(safe_share). Normals turn with the surface.',
    'shape_transfer': 'Carries every saved shape to a mesh with other polygons by nearest points, exact where points coincide. The '
                      'two should lie on each other: align bounds and landmarks help. To follow a target of other polygons '
                      'instead: ray (method minimum) onto it, then shape_save.',
    'shape_compare': 'Shows where and how much a shape changed as colours (Cd) for a render or GLB: grey nothing, yellow to red more; '
                     'in_out adds light blue to blue for inwards. The reply (shape_keys) has the largest change and its place. '
                     'Replaces the colours, so use it to look, not in a delivery.',
    'pack': 'Packs each connected piece (or each name value) into a packed primitive; only unpack or sim_rigid read it.',
    'attribcopy': 'Copies one attribute from input 1 by element number; attribute P with new_name prevpos or rest '
                  'stores input-1 positions under that name (detangle needs prevpos).',
    'detangle': 'Pushes points out of self collisions, relative to prevpos (needs an upstream attribcopy P new_name '
                'prevpos).',
    'detangle_collider': 'Pushes points out of the input-1 collider, relative to prevpos (needs an upstream attribcopy '
                         'P new_name prevpos).',
    'deltamush': 'Smooths away small bumps while keeping the overall shape.',
    'smooth': 'Smooths point positions (strength); optional group limits it.',
    'relax': 'Point Relax: spreads points apart (not a smoother; use smooth).',
    'subdivide': 'Subdivides polygons (iterations 1-2; points grow about 4x per iteration).',
    'normal': 'Rebuilds vertex normals with a cusp angle.',
    'mirror': 'Mirrors across the plane through origin with normal dir; keep_original 1 keeps both halves.',
    'sim_cloth': 'Vellum cloth (<=4000 points) solved to the end frame and returned at it. Pins, attach, stitch, '
                 'drape and Post-Process are params; see each param.',
    'sim_softbody': 'Vellum soft body: interior pressure (hollow, bouncy) or struts (filled, like a gummy; needs a '
                    'closed surface with outward normals). pin_group holds part of the skin while the rest hangs or is '
                    'pressed. Returned at the end frame; the reply (body) has pins, struts, volume ratio, folded faces and '
                    'self intersections.',
    'sim_grains': 'Vellum grains (grain_size m), returned at the end frame.',
    'sim_solver': 'Solver SOP that applies the same small steps every frame up to frame, then (with input 1, stretch_iterations '
                  'or pins) restores edge lengths and pushes points out of the lower layer. Use it after sim_cloth to take out '
                  'stretch without cutting into the layer below. The reply reports stretch and crossings.',
    'sim_rigid': 'Packed rigid bodies in a Solver SOP (no DOP): each piece falls, bounces and collides as an '
                 'oriented box (or a sphere in sphere_group) on a y=0 ground and the optional input-1 collider '
                 '(its own polygons, any shape, reported as collider). '
                 'Returns the pieces at the end frame and a contact report.',
    'scatter': 'Scatters count points on the surface of input 0 (cell points for voronoifracture).',
    'voronoifracture': 'Cuts the closed mesh of input 0 into one piece per input-1 point (scatter them inside or on '
                       'it); writes an integer primitive name per piece (sim_rigid reports piece<n>).',
    'rbd_fracture': 'Fractures a closed mesh into about pieces pieces with a primitive name per piece.',
    'file_import': 'Reads a file the list_import_files tool lists; declare max_points.',
    'part_group': 'Makes the primitive group of one named part of a model review ({review, sha256} from parts in a review_* reply, part its key). '
                  'Later nodes refer to it by this node id. Works on the marked model after its points moved, and on another mesh by the nearest surface. '
                  'The reply (part_labels) says how many faces it holds and how they were matched.',
    'part_names': 'Writes the part of every face of a model review into the primitive attribute name (keep_names, pack, sim_rigid, assembly names, '
                  'GLB meshes); rest names the faces without a part, empty leaves theirs as it is.',
    'turnaround_body': 'Makes a closed all-quad base body from pictures of its front, side and back that show it with its normal '
                       'map drawn on (each view coloured as its viewer sees it: red right, green up, blue towards the viewer), on a '
                       'plain or transparent background; slanted and top views may be added. Edges run around the limbs and are closer together where the shape bends more. '
                       'Feet at y 0, facing +z. The reply (turnarounds) says how well the views fit together.',
    'job_output': 'Reads the verified geometry.bgeo.sc of an earlier job of this server ({job, sha256} from its reply). '
                  'With part it reads one part of an earlier assembly_job, bone weights included: so a skinned .glb or .fbx gets here. '
                  'With format obj it reads the .obj of section_loft (quads, uv and a primitive group per part) or picture_generate (triangles), or a part mesh_deform took.',
    'test_rubbertoy': 'Built-in rubber toy test model (about 13000 points).',
}

# Parameter notes, by (node type, parameter).  A parameter not listed here keeps its schema range and default.
from turnaround_spec import EXTRA_NOTE as _E, MISFIT_NOTE as _M, ORDER_NOTE as _O
_TURNAROUND_NOTES = _O, _E, _M
_REACH = 'm; how far a face may be from the marked model on another mesh. 0 (default): 5 % of its size'
_GROUP_NONE = ('id of an upstream group node (group_box, group_normal, group_every, group_expression, '
               'group_combine, group_rename, part_group, or ray with hit_group 1). Empty (default) = none.')
PARAMETERS = {
    ('turnaround_body', 'sheet'): 'one picture with all views next to each other or in rows: a file of the import folder, as list_import_files names it',
    ('turnaround_body', 'front'): 'front view as a picture of its own, instead of sheet',
    ('turnaround_body', 'side'): 'side view as a picture of its own (or left / right)',
    ('turnaround_body', 'left'): 'view of the left side of the body; one of left and right sets the depth, both correct the shape',
    ('turnaround_body', 'right'): 'view of the right side of the body; one of left and right sets the depth, both correct the shape',
    ('turnaround_body', 'back'): 'back view as a picture of its own; without it the back is a smooth copy of the front',
    ('turnaround_body', 'order'): _TURNAROUND_NOTES[0],
    ('turnaround_body', 'extra'): _TURNAROUND_NOTES[1] + '. Every view that fits corrects the shape with its normals and its outline',
    ('turnaround_body', 'misfits'): _TURNAROUND_NOTES[2],
    ('turnaround_body', 'side_faces'): 'where the body looks in the side view; auto finds it from the other views',
    ('turnaround_body', 'normal_format'): 'opengl: green is up; directx: green is down; auto finds it from the outline',
    ('turnaround_body', 'height'): 'm from the feet to the top',
    ('turnaround_body', 'target_quads'): 'about how many faces; the result is usually within 10 %',
    ('turnaround_body', 'adaptivity'): '0 even faces; 1 much smaller faces where the shape bends (fingers, face), larger ones on flat places',
    ('turnaround_body', 'start'): 'job_<job>_<name>.obj of picture_generate (its turnaround names it): this mesh becomes one closed quad skin and moves until it agrees with the views, instead of a body built from the views alone. '
        'Best for hair, clothes and whatever hides behind itself. Size and place stay those of the mesh, height is not used; name the flanks left and right',
    ('turnaround_body', 'form'): 'head: the pictures show a head alone, large and without hair: its outlines give the form, nose and lips come from the side view, and '
                                 'drawn lashes and brows leave no slits; add frontleft and frontright, their eyes and lips are matched with those of the front view; height is then from crown to chin',
    ('turnaround_body', 'symmetry'): '1 makes the left and the right half of the shape alike (the edges are not mirrored)',
    ('turnaround_body', 'background_tolerance'): 'how far a colour may be from the background and still count as background (0-1)',
    ('grid', 'size'): '[x, z] m',
    ('grid', 'rows'): 'points along one side (rows x cols points in all)',
    ('box', 'size'): '[x, y, z] m',
    ('xform', 'rotate'): 'degrees about X, Y, Z',
    ('part_group', 'review'): 'the 32-hex id of the review',
    ('part_group', 'sha256'): 'parts.sha256 of a review_open, review_read, review_edit or review_carry reply',
    ('part_group', 'part'): 'the key of the part, for example left_sleeve',
    ('part_group', 'group_name'): 'optional Houdini group name; later nodes still use the node id',
    ('part_group', 'reach'): _REACH,
    ('part_names', 'review'): 'the 32-hex id of the review',
    ('part_names', 'sha256'): 'parts.sha256 of a review_open, review_read, review_edit or review_carry reply',
    ('part_names', 'rest'): 'name of the faces without a part; empty (default) leaves their name as it is',
    ('part_names', 'reach'): _REACH,
    ('group_box', 'element'): 'point or primitive; a primitive group used as pins gives the points of its primitives',
    ('group_box', 'center'): 'box centre, m, in the space of this node\'s input',
    ('group_box', 'size'): 'box size [x, y, z] m; make it a little larger than the elements you want',
    ('group_box', 'partial'): 'primitive groups: 1 takes primitives partly inside, 0 only fully inside',
    ('group_box', 'group_name'): 'optional Houdini group name (shown in the output); later nodes still use the node id',
    ('quad_reduce', 'goal'): 'look: as few faces as max_deviation and max_uv_shift allow; count: about count faces, whatever the deviation '
                             '(it is reported)',
    ('quad_reduce', 'max_deviation'): 'percent of the longest side of the model: the farthest the surface may move, both ways. .1 close-ups, '
                                      '.3 hardly visible, .5 to 1 for models seen from afar',
    ('quad_reduce', 'max_uv_shift'): 'percent of the texture: how far the picture may slide on the surface (goal look)',
    ('quad_reduce', 'count'): 'faces to keep, only with goal count; a few more when the exact number would need triangles',
    ('quad_reduce', 'weld'): '1 joins points that lie in one place on open edges first (uv seams of a GLB), so no crack opens there; 0 when '
                             'loose pieces that touch must stay apart',
    ('quad_reduce', 'join_triangles'): '1 pairs triangles into quads first, never across a uv seam, a material border or a sharp edge',
    ('quad_reduce', 'crease_angle'): 'degrees; edges sharper than this hold on to their place (180: none)',
    ('quad_reduce', 'detail_group'): 'points that keep more faces (face, hands, joints that bend). ' + _GROUP_NONE,
    ('quad_reduce', 'detail_weight'): 'how much more detail_group holds on to its faces; with goal count stay at 1 to 2, more distorts the rest',
    ('quad_reduce', 'keep_normals'): '1 shades like the input (its normals are carried over); 0 drops N: put a normal node after it',
    ('polyreduce', 'target'): 'poly_percent / pt_percent use percentage; poly_count / pt_count use count',
    ('polyreduce', 'percentage'): 'percent to keep, 1-100 (25 = a quarter); only with a *_percent target',
    ('polyreduce', 'count'): 'polygons or points to keep; only with a *_count target',
    ('polyreduce', 'preserve_quads'): '1 keeps quads where it can',
    ('polyreduce', 'original_points'): '1 keeps only original point positions (no new ones)',
    ('ray', 'max_distance'): 'm; 0 = no limit',
    ('ray', 'dir_from'): 'vector uses dir; normal uses each point N',
    ('ray', 'group'): 'id of an upstream group node; empty = all points',
    ('ray', 'hit_group'): '1 makes a point group of the hits (named group_name, else this node id)',
    ('surface_fit', 'space'): 'attachment: accessory and guide are modelled around the frame origin/orient and placed by it; '
                              'world: they are already in place',
    ('surface_fit', 'origin'): 'attachment point, world m (e.g. world.position in export/attachments.json)',
    ('surface_fit', 'orient'): 'attachment frame, unit quaternion [x, y, z, w] (e.g. world.quaternion there)',
    ('surface_fit', 'method'): 'around: each guide point goes to the surface along the ray from the frame axis through it '
                               '(rings, belts, collars; the axis must run inside the body); nearest: to the closest '
                               'surface point, the frame Y being the up side of the accessory (strips)',
    ('surface_fit', 'axis'): 'around only: the frame axis the ring goes around',
    ('surface_fit', 'clearance'): 'm between the surface and the lowest side of the cross sections, at each guide point',
    ('surface_fit', 'max_distance'): 'm; a guide point that finds no surface within it stops the job',
    ('surface_fit', 'smooth_normals'): 'times the surface normals are averaged along the guide (less twist on coarse surfaces)',
    ('surface_fit', 'contact_distance'): 'm; guide points whose gap is at most this are listed as contacts',
    ('surface_fit', 'follow_skin'): '1 copies boneCapture from the surface, one set of weights per cross section, so a rig '
                                    'moves each section as a whole with the skin under it',
    ('fuse', 'distance'): 'm',
    ('remesh', 'target_edge'): 'edge length m',
    ('job_output', 'format'): 'obj: the .obj of an earlier section_loft, mesh_deform or picture_generate (sha256 of that file in its reply)',
    ('job_output', 'part'): 'id of a part of an earlier assembly_job, in its own place before translate, rotate and scale; all of its file is read, also when the part was given names: keep_names after it picks them. sha256 is then '
                            'parts[].copy.converted.sha256 of that reply (parts[].copy.sha256 for a .bgeo). Empty: the output of a sop_graph_job',
    ('remesh', 'max_points'): 'declared upper bound of the points remesh makes (about 1.2 x surface area / '
                              'target_edge^2, plus some margin); later limits use it, and a job whose remesh makes '
                              'more stops',
    ('name', 'name'): 'the value written; give each piece its own name before a merge',
    ('sim_cloth', 'frame'): 'end frame at 24 fps (48 = 2 s); the result is the shape at this frame. Input points x '
                            'frame <= 150000 (declared max_points count for remesh; the estimate gives max_frame)',
    ('sim_cloth', 'ground'): '1 adds a ground plane at y=0',
    ('sim_cloth', 'substeps'): 'solver substeps per frame; more for fast motion or thin colliders',
    ('sim_cloth', 'thickness'): 'collision thickness m (also the thicken unit)',
    ('sim_cloth', 'bend_stiffness'): 'resistance to bending: low drapes softly (silk), high stays stiff (leather)',
    ('sim_cloth', 'self_collisions'): '1 (default) collides the cloth with itself; must be 0 with pin_group or pin_strength',
    ('sim_cloth', 'pin_group'): 'points held where they start. ' + _GROUP_NONE + ' Needs self_collisions 0. A group '
                                'that holds no points stops the job.',
    ('sim_cloth', 'pin_strength'): 'name of a number attribute (0-1) on the input points: 1 never moves, 0 is free, between is '
                                   'pulled back to its start with that strength. Needs self_collisions 0',
    ('sim_cloth', 'pin_falloff'): 'm; the hold fades from 1 at pin_group to 0 at this distance (0 = only the group is held)',
    ('sim_cloth', 'proxy_points'): '0 = solve the input itself (<=4000 points); 50-4000 = solve a light copy of at most that '
                                   'many points, shared out over the connected parts, and carry every input point (<=20000) '
                                   'along; points x frame then counts the light points. Not with subdivide, smooth, thicken',
    ('sim_cloth', 'seam_distance'): 'm; points of two connected parts this close at the start are a seam; the reply gives '
                                    'its gap at the end (seams)',
    ('sim_solver', 'pin_group'): 'points held where they start. ' + _GROUP_NONE,
    ('sim_solver', 'pin_strength'): 'name of a number attribute (0-1) on the input points: 1 never moves, between moves by '
                                    'that much less',
    ('sim_solver', 'pin_falloff'): 'm; the hold fades from 1 at pin_group to 0 at this distance',
    ('sim_solver', 'keep_attributes'): 'up to 8 point attribute names kept in the output, space separated (e.g. boneCapture)',
    ('sim_solver', 'collide_gap'): 'm kept between the points and the lower layer on input 1',
    ('sim_solver', 'collide_depth'): 'm; points deeper than this behind the lower layer are left alone (they belong to another '
                                     'side of it)',
    ('sim_solver', 'stretch_iterations'): 'rounds of edge-length correction per frame (0 = off, 5-20 is usual); points x frame x '
                                          'rounds <= 1500000',
    ('sim_solver', 'stretch_strength'): 'share of the length error corrected in each round',
    ('sim_cloth', 'attach_group'): 'points held to the nearest place on the input-1 collider at their starting '
                                   'gap (needs input 1). '
                                   + _GROUP_NONE + ' A group that holds no points stops the job.',
    ('sim_cloth', 'stitch_group'): 'points sewn to the nearest stitch_target points (give both). ' + _GROUP_NONE,
    ('sim_cloth', 'stitch_target'): 'the other edge of a stitch_group seam. ' + _GROUP_NONE,
    ('sim_cloth', 'stitch_rest_scale'): 'seam length as a fraction of the starting gap: 0 pulls the seam shut, 1 keeps it',
    ('sim_cloth', 'drape'): '1 uses Vellum Drape: a slowed solve (time scale .2) that settles cloth gently onto a body',
    ('sim_cloth', 'keep_attributes'): 'up to 8 point attribute names carried through the solve, space separated '
                                      '(e.g. boneCapture to keep skin weights, name)',
    ('sim_cloth', 'subdivide'): 'Post-Process at the end frame: none, catmull or loop (up to 6x points per level)',
    ('sim_cloth', 'smooth'): 'Post-Process spatial blur 0-2 (0 = off)',
    ('sim_cloth', 'thicken'): 'Post-Process extrusion by thickness x thicken (0 = off; up to 3x points)',
    ('sim_softbody', 'frame'): 'end frame at 24 fps; input points x frame <= 150000',
    ('sim_softbody', 'interior'): 'pressure (hollow, bouncy) or struts (filled, gummy)',
    ('sim_softbody', 'pressure'): 'interior pressure only: 1 keeps the volume, >1 inflates, <1 sags',
    ('sim_softbody', 'strut_stiffness'): 'interior struts only: 1-10 stays squashed, 30 like a gummy, 1000 barely deforms. Compare '
                                         'body.volume and body.faces of a few values',
    ('sim_softbody', 'struts_per_point'): 'interior struts only: more hold the inside better and take longer',
    ('sim_softbody', 'self_collisions'): '1 (default) collides the skin with itself; must be 0 with pin_group or pin_strength',
    ('sim_softbody', 'pin_group'): 'points of the skin held where they start, with struts or pressure. ' + _GROUP_NONE
                                   + ' Needs self_collisions 0. A group without points stops the job.',
    ('sim_softbody', 'pin_strength'): 'name of a number attribute (0-1) on the input points: 1 never moves, 0 is free, between is '
                                      'held softly',
    ('sim_softbody', 'pin_falloff'): 'm; the hold fades from 1 at pin_group to 0 at this distance (0 = only the group is held)',
    ('sim_softbody', 'keep_attributes'): 'up to 8 point attribute names carried through the solve, space separated',
    ('shape_follow', 'rigid_group'): 'hard pieces (buckles, bolts): each takes one rotation and shift only. ' + _GROUP_NONE,
    ('shape_follow', 'rigid_pieces'): 'connected: each connected part of rigid_group is a piece; whole: the group is one piece; '
                                      'name: one piece per primitive name value',
    ('shape_follow', 'rigid_falloff'): 'm; soft points this near a rigid piece blend into its motion, so the border does not tear',
    ('shape_follow', 'pin_group'): 'ends that stay where they are; a rigid piece with a pinned point stays as a whole. ' + _GROUP_NONE,
    ('shape_follow', 'pin_falloff'): 'm; the hold fades from 1 at pin_group to 0 at this distance',
    ('shape_follow', 'locality'): 'how much the nearest surface points count: 1 smooth and wide, 4 follows the surface closely',
    ('shape_follow', 'joint_distance'): 'm; points of two parts this close at the start are a joint, whose gap before and after is '
                                        'reported',
    ('sculpt', 'symmetry'): 'axis across which every stroke is repeated on the other side',
    ('sculpt', 'symmetry_origin'): 'm; place of the mirror plane on that axis',
    ('sculpt', 'mask_group'): 'points that start masked, for strokes with mask inside or outside. ' + _GROUP_NONE,
    ('sculpt', 'mask_falloff'): 'm; the mask fades from 1 at mask_group to 0 at this distance',
    ('sculpt_mirror', 'origin'): 'm; place of the mirror plane on axis',
    ('sculpt_mirror', 'from_side'): 'the side that is copied',
    ('voxel_build', 'blend'): 'm; how wide the two shapes melt into each other where they meet (0: a sharp edge)',
    ('voxel_build', 'grow'): 'm; thicker, or thinner when negative',
    ('voxel_build', 'voxel_size'): 'm; edge length of the new mesh, at most 100 voxels across the shape',
    ('voxel_build', 'smooth'): 'rounds of evening out the volume',
    ('voxel_build', 'close_holes'): '1 closes open edges first; an open shape has no inside without it',
    ('voxel_build', 'adaptivity'): '0 even quads (best to sculpt on); more merges flat places into large faces',
    ('voxel_remesh', 'grow'): 'm; thicker, or thinner when negative',
    ('voxel_remesh', 'voxel_size'): 'm; edge length of the new mesh, at most 100 voxels across the shape',
    ('voxel_remesh', 'smooth'): 'rounds of evening out the volume',
    ('voxel_remesh', 'close_holes'): '1 closes open edges first; an open shape has no inside without it',
    ('voxel_remesh', 'adaptivity'): '0 even quads (best to sculpt on); more merges flat places into large faces',
    ('sculpt_detail', 'size'): 'm of one wrinkle, pore, thread or image tile (coords uv: a share of the uv square)',
    ('sculpt_detail', 'depth'): 'm; minus turns it inside out. A tenth to a quarter of size looks natural',
    ('sculpt_detail', 'direction'): 'the way wrinkles and threads run',
    ('sculpt_detail', 'coords'): 'position: no seams, no uv needed; uv: weave and image follow the uv of this mesh',
    ('sculpt_detail', 'image'): 'pattern image: a file of the import folder, as list_import_files names it; white is high',
    ('sculpt_detail', 'mask'): 'inside or outside of the mask painted by an upstream sculpt node',
    ('shape_save', 'name'): 'name of the shape and later of the shape key, for example face_wide',
    ('shape_apply', 'keep_shapes'): '1 leaves the saved shapes on the result, for a later job or shape keys',
    ('shape_transfer', 'align'): 'bounds: fit the box around input 1 to the box around input 0 first, and scale the differences alike',
    ('shape_transfer', 'neighbours'): 'nearest points that are mixed; more is smoother',
    ('shape_transfer', 'max_distance'): 'm; the effect fades out towards this distance from the source (0: no limit)',
    ('shape_transfer', 'same_side'): '1 only uses points that face the same way, so close layers such as lips stay apart',
    ('shape_transfer', 'group'): 'only these points of input 0 get the shapes. ' + _GROUP_NONE,
    ('shape_compare', 'mode'): 'amount: distance moved; in_out: along the normal, with its side; color: change of the point colour',
    ('shape_compare', 'range'): 'change with the full colour (m; 0-1 for color); 0 the largest one. Same value to compare shapes',
    ('uv_auto', 'merge_threshold'): '0 many small islands, 1 few large ones with more stretch, which may fold over themselves: lower it when bake warns of uv_overlap',
    ('uv_auto', 'method'): 'scp or abf: two ways to unfold; try the other when the reply names stretched or empty islands',
    ('uv_auto', 'padding'): 'texels between islands (of a 1024 image)',
    ('uv_auto', 'seed'): '0 the settings as given; every other number another pattern around them, always the same one (a reroll)',
    ('uv_auto', 'tries'): 'how many patterns, seed, seed + 1, ...; the best is kept, the others stay in the page. 6 when the user may choose; 1 repeats one seed',
    ('sim_rigid', 'frame'): 'end frame at 24 fps; pieces x frame x substeps <= 120000',
    ('sim_rigid', 'substeps'): 'collision substeps per frame (more = fewer pieces sinking into each other)',
    ('sim_rigid', 'pieces'): 'connected: each connected part is a piece (named piece0, piece1...); name: one piece per '
                             'value of a primitive name attribute (from name, assemble, voronoifracture...); the '
                             'report uses the string value, or piece<n> for an integer name',
    ('sim_rigid', 'density'): 'kg per cubic metre (1000 = water)',
    ('sim_rigid', 'bounce'): '0 = no bounce, 1 = elastic',
    ('sim_rigid', 'gravity'): 'm/s^2 downward (-Y)',
    ('sim_rigid', 'initial_velocity'): 'm/s for every moving piece at the first frame',
    ('sim_rigid', 'static_group'): 'pieces that never move (walls, shelves). ' + _GROUP_NONE,
    ('sim_rigid', 'sphere_group'): 'pieces that collide as bounding spheres (balls); the rest as oriented boxes. '
                                   + _GROUP_NONE,
}


def node_description(kind, inputs):
    """The description of node type kind with the given input count (0-3, or -1 for merge)."""
    summary = SUMMARY.get(kind, '')
    role = INPUTS.get(kind)
    if role is None:
        role = {0: 'no inputs', 1: 'input 0', 2: 'inputs 0 and 1', 3: 'inputs 0, 1 and 2'}.get(inputs, '')
    text = (summary + ' ' if summary else '') + 'Inputs: ' + role + '.'
    return text


def parameter_description(kind, key):
    return PARAMETERS.get((kind, key))
