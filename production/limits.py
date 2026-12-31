"""The limits of each tool in one table for server_status, read from the validators so that they cannot drift.

Also the time limit of a job, which job_runner uses. Python 3 (parent), no Houdini imports.
"""
from sim_spec import has_simulation
from sculpt_spec import has_sculpt
from shape_follow import has_follow
from quad_reduce import has_reduce
from shape_keys import has_shapes
from surface_fit import has_fit
from turnaround_spec import has_turnaround
from part_labels import has_labels

SHORT_SECONDS, LONG_SECONDS, LONGEST_SECONDS = 45, 105, 240
LONG_JOBS = ('hip_inspect_job', 'hip_edit_job', 'hip_rig_job', 'assembly_job', 'inspect_assembly')
MAX_MESSAGE_BYTES = 32768


def job_seconds(name, args):
    """Seconds the worker of this request may run before it is stopped."""
    if has_simulation(args) or has_fit(args) or has_follow(args) or has_sculpt(args) or has_shapes(args) or has_reduce(args) or has_labels(args) or has_turnaround(args):
        return LONGEST_SECONDS
    if not isinstance(args, dict):
        return SHORT_SECONDS
    if name in ('cloth_motion_job', 'water_job'):
        return LONGEST_SECONDS
    render = args.get('render')
    if 'wedge' in args or 'bake' in args or (name == 'assembly_job' and 'rig' in args) or (isinstance(render, dict) and render.get('turntable')):
        return LONGEST_SECONDS
    if name in LONG_JOBS or any(key in args for key in ('render', 'textures', 'surface', 'rig')):
        return LONG_SECONDS
    return SHORT_SECONDS


def limits():
    """{tool or area: {limit name: value}}."""
    import assembly_accessory
    import assembly_attachments
    import assembly_chains
    import assembly_colliders
    import assembly_controls
    import assembly_inspect
    import assembly_hierarchy
    import assembly_morphs
    import assembly_morph_source
    import assembly_spec
    import assembly_variants
    import compare_skinned
    import cop_spec
    import file_export
    import file_io
    import hip_edit
    import hip_library
    import hip_rig
    import make_hda
    import material_spec
    import measurement_report
    import motion_check
    import rig_spec
    import scene_spec
    import schema
    import sim_spec
    import sculpt_spec
    import bake_spec
    import cloth_motion
    import water
    import clothes_check
    import weights_check
    import character_rig
    import hair_locks
    import section_loft
    import expression_morphs
    import parts_check
    import hair_refine
    import look_mesh
    import mesh_deform
    import mesh_untangle
    import picture_fit
    import picture_marks
    import picture_trace
    import picture_views
    import surface_spec
    import shape_follow
    import shape_keys
    import surface_fit
    import turnaround_spec
    import uv_view
    import variation_check
    import array_changes
    import skeleton_check
    import motion_contacts
    import motion_view
    import cord_motion
    import model_look
    import motion_sound
    import skin_update
    import projection_check
    import clothes_exact
    import vex_policy
    import review_mesh
    import review_store
    return {
        'request': {'message_bytes': MAX_MESSAGE_BYTES},
        'sop_graph_job': {
            'nodes': schema.MAX_NODES, 'connections': schema.MAX_LINKS,
            'points_per_node': schema.MAX_NODE_POINTS, 'points_all_nodes': schema.MAX_TOTAL_POINTS,
            'file_import_points_into_keep_nodes': schema.MAX_IMPORT_POINTS,
            'simulation_nodes': sim_spec.MAX_SIMS, 'simulation_collider_points': sim_spec.MAX_COLLIDER_POINTS,
            'surface_fit_guide_points': surface_fit.MAX_GUIDES, 'surface_fit_accessory_points_times_guide_points': surface_fit.MAX_WORK,
            'shape_follow_surface_points': shape_follow.MAX_SURFACE, 'shape_follow_part_points_times_surface_points': shape_follow.MAX_WORK,
            'shape_follow_rigid_pieces': shape_follow.MAX_PIECES,
            'shape_apply_weights': shape_keys.MAX_SHAPES,
            'sculpt_strokes_per_node': sculpt_spec.MAX_STROKES, 'sculpt_path_points_per_stroke': sculpt_spec.MAX_PATH,
            'voxels_across': sculpt_spec.VOXEL_LIMIT, 'uv_auto_tries': sculpt_spec.PARAMS['uv_auto']['tries'][2], 'bake_resolution': max(bake_spec.RESOLUTIONS),
            'bake_texels_times_samples': bake_spec.MAX_WORK,
            'turnaround_quads': turnaround_spec.MAX_QUADS, 'paint_resolution': max(turnaround_spec.RESOLUTIONS),
            'vex_nodes': vex_policy.MAX_VEX_NODES, 'texture_nodes': cop_spec.MAX_NODES, 'surface_layers': surface_spec.MAX_LAYERS, 'texture_resolution': max(cop_spec.RESOLUTIONS),
            'materials': material_spec.MAX_MATERIALS, 'scene_objects': scene_spec.MAX_OBJECTS,
            'rig_bones': rig_spec.MAX_BONES, 'exports': file_export.MAX_EXPORTS,
            'make_hda_promoted_parms': make_hda.MAX_PROMOTED,
            'seconds': {'plain': SHORT_SECONDS, 'render_textures_surface_or_rig': LONG_SECONDS,
                        'simulation_surface_fit_sculpting_bake_wedge_or_turntable': LONGEST_SECONDS}},
        'assembly_job': {
            'parts': assembly_spec.MAX_PARTS, 'points_per_part': assembly_spec.MAX_PART_POINTS,
            'points_all_parts': assembly_spec.MAX_SCENE_POINTS, 'skeleton_bones': assembly_spec.MAX_BONES,
            'added_bones': assembly_chains.MAX_ADDED_BONES, 'added_chains': assembly_chains.MAX_CHAINS,
            'chain_weight_ranges': assembly_chains.MAX_RANGES, 'morphs_per_part': assembly_morphs.MAX_MORPHS, 'morphs_from_part_points': assembly_morph_source.MAX_POINTS,
            'variants': assembly_variants.MAX_VARIANTS, 'rules': assembly_variants.MAX_RULES,
            'attachments': assembly_attachments.MAX_ATTACHMENTS, 'colliders': assembly_colliders.MAX_COLLIDERS,
            'accessories': assembly_accessory.MAX_ACCESSORIES, 'hierarchy_entries': assembly_hierarchy.MAX_ENTRIES,
            'seconds': {'without_rig': LONG_SECONDS, 'with_rig': LONGEST_SECONDS}},
        'assembly_controls_job': {'controls': assembly_controls.MAX_CONTROLS, 'conditions': assembly_controls.MAX_CONDITIONS,
                                  'seconds_per_condition': LONGEST_SECONDS},
        'inspect_assembly': {'files': assembly_inspect.MAX_FILES, 'bones_listed': assembly_inspect.MAX_BONES,
                             'seconds': LONG_SECONDS},
        'compare_skinned': {'vertices_per_file': compare_skinned.MAX_VERTICES, 'bytes_per_file': compare_skinned.MAX_BYTES},
        'motion_check': {'times': motion_check.MAX_FRAMES, 'sets': motion_check.MAX_SETS,
                         'vertices_and_faces_x_times': motion_check.MAX_WORK, 'motion_file_bytes': motion_check.MAX_MOTION_BYTES},
        'cloth_motion_job': {'motions': cloth_motion.MAX_MOTIONS, 'garment_points': cloth_motion.MAX_POINTS, 'body_points_near_the_garment': cloth_motion.MAX_COLLIDER,
                             'simulated_frames': cloth_motion.MAX_FRAMES, 'points_x_frames': cloth_motion.MAX_WORK, 'bones': cloth_motion.MAX_INFLUENCE_BONES,
                             'seconds': LONGEST_SECONDS},
        'water_job': {'frames': water.MAX_FRAMES, 'light_pixels_x_frames': water.MAX_PIXELS, 'light_size': max(water.SIZES), 'solved_frames': water.MAX_SOLVED,
                      'mesh_points': water.MESH_POINTS, 'seconds': LONGEST_SECONDS},
        'weights_check': {'vertices_x_times': weights_check.MAX_WORK, 'rules': weights_check.MAX_RULES},
        'clothes_fit': {'meshes': clothes_check.MAX_MESHES, 'motions': clothes_check.MAX_MOTIONS, 'times': clothes_check.MAX_TIMES,
                        'vertices_x_times': clothes_check.MAX_WORK},
        'clothes_check': {'meshes': clothes_check.MAX_MESHES, 'motions': clothes_check.MAX_MOTIONS, 'times': clothes_check.MAX_TIMES, 'openings_per_garment': clothes_exact.MAX_OPENINGS,
                          'vertices_x_times': clothes_check.MAX_WORK},
        'picture_compare': {'views': picture_views.MAX_VIEWS, 'triangles': look_mesh.MAX_TRIANGLES, 'pixels_per_picture': look_mesh.MAX_PIXELS,
                            'parts': picture_marks.MAX_PARTS, 'landmarks': picture_marks.MAX_LANDMARKS},
        'picture_trace': {'lines': picture_trace.MAX_LINES, 'points_per_line': picture_trace.MAX_POINTS, 'points_returned_per_line': picture_trace.MAX_COUNT},
        'character_rig': {'parts': character_rig.MAX_PARTS, 'vertices': character_rig.MAX_VERTICES, 'chains': character_rig.MAX_CHAINS,
                          'bones_per_chain': character_rig.MAX_LINKS, 'bones': character_rig.MAX_BONES},
        'parts_check': {'parts': parts_check.MAX_PARTS, 'faces_per_file': review_mesh.MAX_FACES, 'faces_all_parts': parts_check.MAX_ALL_FACES},
        'expression_morphs': {'expressions': expression_morphs.MAX_EXPRESSIONS, 'meshes': 8},
        'section_loft': {'parts': section_loft.MAX_PARTS, 'sections_per_part': section_loft.MAX_SECTIONS, 'places_per_outline': section_loft.MAX_OUTLINE,
                         'faces': section_loft.MAX_QUADS},
        'hair_locks': {'locks': hair_locks.MAX_LOCKS, 'locks_with_fill': hair_locks.MAX_ALL, 'triangles': hair_locks.MAX_TRIANGLES,
                       'points_per_path': hair_locks.MAX_PATH, 'sections_per_lock': hair_locks.MAX_SECTIONS, 'refine_rounds': hair_refine.MAX_ROUNDS},
        'picture_fit': {'rounds': picture_fit.MAX_ROUNDS, 'seconds_until_last_round': picture_fit.SECONDS},
        'mesh_deform': {'points': look_mesh.MAX_VERTICES, 'triangles': look_mesh.MAX_TRIANGLES, 'bytes_per_file': compare_skinned.MAX_BYTES, 'edits': mesh_deform.MAX_EDITS,
                        'points_of_a_part_for_houdini': mesh_deform.HOUDINI_POINTS},
        'mesh_untangle': {'triangles': mesh_untangle.MAX_TRIANGLES, 'rounds': mesh_untangle.MAX_ROUNDS},
        'variation_check': {'states': variation_check.MAX_STATES, 'expressions': variation_check.MAX_EXPRESSIONS, 'states_x_expressions': variation_check.MAX_ROWS,
                            'triangles_per_file': variation_check.MAX_TRIANGLES, 'triangles_per_crossings_check': variation_check.MAX_REGION, 'seconds_until_last_row': variation_check.SECONDS},
        'array_changes': {'rows_of_values': array_changes.MAX_ROWS, 'numbers_in_the_file': array_changes.MAX_FILE_NUMBERS, 'expected': array_changes.MAX_EXPECTED},
        'skeleton_check': {'equipment': skeleton_check.MAX_EQUIPMENT, 'renames': skeleton_check.MAX_RENAMES},
        'motion_contacts': {'parts': motion_contacts.MAX_PARTS, 'pairs': motion_contacts.MAX_PAIRS},
        'projection_check': {'regions': projection_check.MAX_REGIONS, 'faces_per_region': projection_check.MAX_FACES},
        'skin_update': {'rows': skin_update.MAX_ROWS, 'joints': skin_update.MAX_JOINTS},
        'measurement_report': {'files': measurement_report.MAX_FILES, 'image_pairs': measurement_report.MAX_IMAGES,
                               'measurements': measurement_report.MAX_MEASUREMENTS, 'pixels_per_image': measurement_report.MAX_PIXELS,
                               'pixels_all_images': measurement_report.MAX_TOTAL_PIXELS},
        'review_open': {'faces': review_mesh.MAX_FACES, 'points': review_mesh.MAX_POINTS, 'model_bytes': review_store.MAX_MODEL,
                         'parts': review_store.MAX_PARTS, 'notes': review_store.MAX_NOTES, 'note_characters': review_store.MAX_TEXT,
                         'operations_per_call': review_store.MAX_OPS, 'reviews': review_store.MAX_REVIEWS},
        'model_look': {'views': model_look.MAX_VIEWS, 'triangles': look_mesh.MAX_TRIANGLES, 'triangles_on_the_page': model_look.MAX_PAGE_FACES, 'pixels_per_texture': look_mesh.MAX_PIXELS},
        'motion_sound': {'items': motion_sound.MAX_ITEMS, 'pieces': motion_sound.MAX_PIECES, 'motions': motion_sound.MAX_MOTIONS, 'seconds': motion_sound.MAX_SECONDS, 'things_x_seconds': motion_sound.MAX_WORK, 'hits_per_item': motion_sound.MAX_HITS},
        'motion_view': {'places_on_the_page': motion_view.MAX_PLACES},
        'cord_motion': {'entries': cord_motion.MAX_ITEMS, 'cords': cord_motion.MAX_CORDS, 'bones_per_cord': cord_motion.MAX_LINKS, 'bones': cord_motion.MAX_BONES,
                        'motions': cord_motion.MAX_MOTIONS, 'times': clothes_check.MAX_TIMES, 'seconds_until_last_motion': cord_motion.SECONDS},
        'uv_view': {'triangles': uv_view.MAX_FACES, 'meshes': uv_view.MAX_PARTS},
        'hip_edit_job': {'edits': hip_edit.MAX_EDITS, 'seconds': LONG_SECONDS},
        'hip_rig_job': {'chains': assembly_chains.MAX_CHAINS, 'bones': assembly_chains.MAX_ADDED_BONES,
                        'weight_ranges': assembly_chains.MAX_RANGES, 'points': hip_rig.MAX_POINTS, 'seconds': LONG_SECONDS},
        'hip_inspect_job': {'nodes_listed': hip_library.MAX_NODES, 'bytes_per_file': hip_library.MAX_BYTES,
                            'seconds': LONG_SECONDS},
        'list_import_files': {'files_listed': file_io.MAX_FILES, 'bytes_per_file': file_io.MAX_BYTES},
    }
