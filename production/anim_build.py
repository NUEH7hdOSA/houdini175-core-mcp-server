"""Worker side of the optional animation block (Python 2.7, runs inside hython 17.5)."""
from anim_spec import CHOPS, FPS, chop_controls, object_node_name
from scene_build import _apply, _check

NETWORK = '/ch/job_motion'
TOLERANCE = 1e-5


def _parm(hou, object_id, channel):
    return hou.node('/obj/' + object_node_name(object_id)).parm(channel)


def _sample_frames(anim):
    start, end = anim['frame_range']
    frames = set([start, end, anim['render_frame']])
    frames.update(int(round(start + (end - start) * i / 8.)) for i in range(9))
    return sorted(frames)


def build_animation(hou, anim):
    """Key the channels and build the CHOP network after the scene objects exist, before the HIP is saved."""
    hou.setFps(FPS)
    hou.playbar.setFrameRange(*anim['frame_range'])
    hou.playbar.setPlaybackRange(*anim['frame_range'])
    for item in anim['keys']:
        parm = _parm(hou, item['object'], item['channel'])
        parm.deleteAllKeyframes()
        for key in item['keys']:
            frame = hou.Keyframe()
            frame.setFrame(key['frame'])
            frame.setValue(key['value'])
            frame.setExpression(item['interpolation'] + '()', hou.exprLanguage.Hscript)
            if item['interpolation'] == 'bezier':
                frame.setSlopeAuto(True)
            parm.setKeyframe(frame)
    if anim['chops'] is not None:
        network = hou.node('/ch').createNode('ch', 'job_motion', run_init_scripts=False)
        made = {}
        for node in anim['chops']['nodes']:
            chop = network.createNode(CHOPS[node['type']]['op'], node['id'], run_init_scripts=False)
            if chop.type().name() != CHOPS[node['type']]['op']:
                raise ValueError('Unexpected CHOP type: ' + chop.type().name())
            _apply(chop, chop_controls(node, anim['frame_range']) + [('export', 'text', '/obj')])
            made[node['id']] = chop
        for link in anim['chops']['connections']:
            made[link['dst']].setInput(link['input'], made[link['src']])
        for node_id in anim['chops']['exports']:
            made[node_id].setExportFlag(True)
    return sample(hou, anim)


def sample(hou, anim):
    keyed = set((k['object'], k['channel']) for k in anim['keys'])
    result = []
    for object_id, channel in anim['channels']:
        parm = _parm(hou, object_id, channel)
        result.append({'object': object_id, 'channel': channel, 'driver': 'keys' if (object_id, channel) in keyed else 'chops',
                       'values': [[f, parm.evalAtFrame(f)] for f in _sample_frames(anim)]})
    return result


def verify_animation(hou, anim, before):
    """After reopening the saved HIP: same keys, CHOP controls, wiring and export flags, and the same sampled values."""
    for item in anim['keys']:
        keys = _parm(hou, item['object'], item['channel']).keyframes()
        if [(round(k.frame()), k.value(), k.expression()) for k in keys] != \
                [(key['frame'], key['value'], item['interpolation'] + '()') for key in item['keys']]:
            raise ValueError('Saved keyframes changed: %s/%s' % (item['object'], item['channel']))
    if anim['chops'] is not None:
        network = hou.node(NETWORK)
        if network is None or set(c.name() for c in network.children()) != set(n['id'] for n in anim['chops']['nodes']):
            raise ValueError('Saved CHOP network changed')
        for node in anim['chops']['nodes']:
            chop = network.node(node['id'])
            if chop.type().name() != CHOPS[node['type']]['op']:
                raise ValueError('Saved CHOP type changed: ' + node['id'])
            _check(chop, chop_controls(node, anim['frame_range']) + [('export', 'text', '/obj')], node['id'])
            wired = dict((i, n.name()) for i, n in enumerate(chop.inputs()) if n is not None)
            if wired != dict((l['input'], l['src']) for l in anim['chops']['connections'] if l['dst'] == node['id']):
                raise ValueError('Saved CHOP wiring changed: ' + node['id'])
            if chop.isExportFlagSet() != (node['id'] in anim['chops']['exports']):
                raise ValueError('Saved CHOP export flag changed: ' + node['id'])
    after = sample(hou, anim)
    for old, new in zip(before, after):
        if old['values'] and any(abs(a[1] - b[1]) > TOLERANCE * max(1., abs(a[1])) for a, b in zip(old['values'], new['values'])):
            raise ValueError('Reopened animation differs: %s/%s' % (old['object'], old['channel']))
    for entry in after:
        moving = len(set(round(v, 6) for _, v in entry['values'])) > 1
        entry['changes_over_time'] = moving
    return {'frame_range': anim['frame_range'], 'render_frame': anim['render_frame'], 'fps': FPS, 'channels': after}
