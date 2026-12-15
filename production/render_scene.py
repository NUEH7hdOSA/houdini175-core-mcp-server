"""Worker side of the optional Mantra render (Python 2.7, runs inside hython 17.5)."""
import os

from render_png import read_png
from render_spec import AOV_FOLDER, aov_file, render_controls, render_nodes

PARENTS = {'Object': '/obj', 'Driver': '/out'}


def _parm(node, name, mode):
    return node.parmTuple(name) if mode == 'tuple' else node.parm(name)


def _string_menu(hou, parm):
    """Mantra's plane and image-format menus store the token itself, not its index."""
    return parm.parmTemplate().dataType() == hou.parmData.String


def build_render_scene(hou, render):
    """Create the camera, light(s) and Mantra ROP before the job HIP is saved."""
    nodes = {}
    for key, category, kind, name in render_nodes(render):
        # Stock creation scripts add Mantra's render properties; the job environment has no user scripts.
        node = hou.node(PARENTS[category]).createNode(kind, name, run_init_scripts=True)
        if node.type().name() != kind:
            raise ValueError('Unexpected render node type: ' + node.type().name())
        nodes[key] = node
    for key, name, mode, value in render_controls(render):
        parm = _parm(nodes[key], name, mode)
        for channel in (parm if mode == 'tuple' else [parm]):
            channel.deleteAllKeyframes()
        if mode == 'menu' and not _string_menu(hou, parm):
            value = parm.parmTemplate().menuItems().index(value)
        parm.set(value)
    return nodes


def _same(a, b):
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        return abs(float(a) - float(b)) <= 1e-4 * max(1.0, abs(float(b)))
    return a == b


def verify_render_scene(hou, render):
    """After reopening the saved HIP, every render control must still hold the requested literal."""
    nodes = dict((key, hou.node(PARENTS[category] + '/' + name)) for key, category, kind, name in render_nodes(render))
    for key, name, mode, expected in render_controls(render):
        node = nodes[key]
        if node is None:
            raise ValueError('Saved render node missing: ' + key)
        parm = _parm(node, name, mode)
        channels = parm if mode == 'tuple' else [parm]
        if any(p.isLocked() or p.keyframes() for p in channels):
            raise ValueError('Saved render control is locked or animated: %s/%s' % (key, name))
        if mode == 'tuple':
            actual = list(parm.eval())
        elif mode == 'menu' and _string_menu(hou, parm):
            actual = parm.unexpandedString()
        elif mode == 'menu':
            actual = parm.parmTemplate().menuItems()[parm.evalAsInt()]
        elif mode == 'text':
            actual = parm.unexpandedString()
        else:
            actual = parm.eval()
        if not _same(actual, expected):
            raise ValueError('Saved render control changed: %s/%s' % (key, name))
    return nodes


def run_render(hou, render, nodes, out):
    """Render the reopened HIP; $HIP is the job's artifacts folder, so render.png lands there."""
    path = os.path.join(out, 'render.png')
    if os.path.exists(path):
        raise ValueError('Render output already exists')
    if os.path.normcase(os.path.dirname(hou.hipFile.path()).replace('/', os.sep)) != os.path.normcase(out):
        raise ValueError('Render must run from the job HIP')
    if render.get('aovs'):
        os.mkdir(os.path.join(out, AOV_FOLDER))
    nodes['render'].render(verbose=False, output_progress=False)
    with open(path, 'rb') as handle:
        info = read_png(handle.read())
    if render.get('aovs'):
        info['aovs'] = aov_evidence(render, out)
        # Turntable views write only their beauty image.
        nodes['render'].parm('vm_numaux').set(0)
    width, height = render['resolution']
    if (info['width'], info['height']) != (width, height):
        raise ValueError('Render resolution mismatch')
    if info['max'] <= 0:
        raise ValueError('Render is entirely black')
    info['engine'] = render['engine']
    info['samples'] = render['samples']
    if render.get('turntable'):
        info['turntable'] = run_turntable(render, nodes, out)
    return info


def aov_evidence(render, out):
    """Name, size, SHA-256 and header layout of each AOV file; the parent decodes every pixel again."""
    import hashlib
    from exr_read import read_header
    folder = os.path.join(out, AOV_FOLDER)
    if sorted(os.listdir(folder)) != sorted(aov_file(name) for name in render['aovs']):
        raise ValueError('Mantra did not write exactly the requested AOV files')
    evidence = []
    for name in render['aovs']:
        with open(os.path.join(folder, aov_file(name)), 'rb') as handle:
            blob = handle.read()
        header = read_header(blob)
        if (header['width'], header['height']) != tuple(render['resolution']) or header['compression'] != 0:
            raise ValueError('AOV %s has the wrong size or compression' % name)
        evidence.append({'aov': name, 'file': AOV_FOLDER + '/' + aov_file(name), 'bytes': len(blob),
                         'sha256': hashlib.sha256(blob).hexdigest(), 'channels': [c for c, _ in header['channels']]})
    return evidence


def run_turntable(render, nodes, out):
    """After render.png: move the job camera around look_at, render each view, then tile the contact sheet.
    The HIP is already saved, so these camera moves are not kept in it."""
    from contact_sheet import FOLDER, SHEET, make_sheet, sha256, view_name
    folder = os.path.join(out, FOLDER)
    os.mkdir(folder)
    picture = nodes['render'].parm('picture' if render['engine'] == 'opengl' else 'vm_picture')
    camera = nodes['camera']
    blobs, views = [], []
    for index, view in enumerate(render['turntable_views']):
        camera.parmTuple('t').set(view['position'])
        camera.parmTuple('r').set(view['rotate'])
        picture.set('$HIP/' + FOLDER + '/' + view_name(index))
        nodes['render'].render(verbose=False, output_progress=False)
        with open(os.path.join(folder, view_name(index)), 'rb') as handle:
            blob = handle.read()
        stats = read_png(blob)
        if (stats['width'], stats['height']) != tuple(render['resolution']) or stats['max'] <= 0:
            raise ValueError('Turntable view %d is the wrong size or entirely black' % index)
        blobs.append(blob)
        views.append({'file': view_name(index), 'sha256': sha256(blob), 'position': view['position'],
                      'coverage': stats['coverage']})
    sheet = make_sheet(blobs)
    with open(os.path.join(out, SHEET), 'wb') as handle:
        handle.write(sheet)
    return {'views': views, 'sheet': {'file': SHEET, 'sha256': sha256(sheet)}}
