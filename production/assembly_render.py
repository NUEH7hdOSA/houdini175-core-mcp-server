"""assembly_job export.render: one Mantra image of the assembled scene in a pose, next to the exported files.

export.render takes the sop_graph_job render settings (camera, light, extra_lights, environment, resolution up to
640x480, samples up to 4, engine raytrace or pbrraytrace) and "pose": up to 16 {"bone", "rotate": [x, y, z]} added
to the bones' rest rotations. Turntables, image planes and environment maps are not taken here. The worker renders
after the export files were written and read back (they stay in the rest pose), puts render.png in the export folder
and sets the bones back.
"""
import os

TEXT = (str, type(u''))
MAX_POSED = 16
FILE = 'render.png'
REFUSED = ('turntable', 'aovs', 'environment_map', 'environment_background', 'environment_rotate')


def validate_assembly_render(value, rig=None):
    from input_errors import InputError
    from assembly_spec import NAME
    from render_spec import validate_render
    if not isinstance(value, dict):
        raise InputError('export.render', 'takes render settings (camera, light, extra_lights, environment, resolution, '
                                          'samples, engine) and an optional pose')
    refused = sorted(k for k in value if k in REFUSED)
    if refused:
        raise InputError('export.render', '%s is not taken by an assembly render' % ', '.join(refused))
    pose = value.get('pose', [])
    if not isinstance(pose, list) or len(pose) > MAX_POSED:
        raise InputError('export.render.pose', 'needs up to %d {"bone", "rotate": [x, y, z]}' % MAX_POSED)
    if pose and not rig:
        raise InputError('export.render.pose', 'needs a rig')
    posed = []
    for i, item in enumerate(pose):
        here = 'export.render.pose[%d]' % i
        if not isinstance(item, dict) or set(item) != set(('bone', 'rotate')):
            raise InputError(here, 'takes bone and rotate')
        if not isinstance(item['bone'], TEXT) or not NAME.match(item['bone']):
            raise InputError(here + '.bone', 'needs a bone id of the rig')
        rotate = item['rotate']
        if not isinstance(rotate, list) or len(rotate) != 3 or any(type(v) not in (int, float) or abs(v) > 360 for v in rotate):
            raise InputError(here + '.rotate', 'needs [x, y, z] degrees, each within 360')
        posed.append({'bone': str(item['bone']), 'rotate': [float(v) for v in rotate]})
    if len(set(p['bone'] for p in posed)) != len(posed):
        raise InputError('export.render.pose', 'names a bone twice')
    try:
        settings = validate_render(dict((k, v) for k, v in value.items() if k != 'pose'))
    except ValueError as error:
        raise InputError('export.render', str(error))
    if settings['engine'] not in ('raytrace', 'pbrraytrace'):
        raise InputError('export.render.engine', 'needs raytrace or pbrraytrace')
    return {'pose': posed, 'settings': settings}


def render_assembly(hou, render, bones, out, folder):
    """Pose the bones, render with the job HIP open (out is its folder), move render.png to folder, set them back."""
    from assembly_spec import node_name
    from render_scene import build_render_scene, run_render, verify_render_scene
    unknown = sorted(p['bone'] for p in render['pose'] if node_name(p['bone']) not in (bones or {}))
    if unknown:
        raise ValueError('export.render.pose: %s are not bones of the rig' % ', '.join(unknown[:8]))
    rest = {}
    try:
        for p in render['pose']:
            bone = bones[node_name(p['bone'])]
            rest[p['bone']] = bone.parmTuple('r').eval()
            bone.parmTuple('r').set([a + b for a, b in zip(rest[p['bone']], p['rotate'])])
        build_render_scene(hou, render['settings'])
        info = run_render(hou, render['settings'], verify_render_scene(hou, render['settings']), out)
    finally:
        for p in render['pose']:
            if p['bone'] in rest:
                bones[node_name(p['bone'])].parmTuple('r').set(rest[p['bone']])
    os.rename(os.path.join(out, FILE), os.path.join(folder, FILE))
    info['posed_bones'] = [p['bone'] for p in render['pose']]
    return info
