"""assembly_job export.standalone_hip: the exported scene as one .hip that needs no file for its geometry.

artifacts/assembly.hip reads its parts from the folder parts/ next to it, so it only works together with that folder.
export/standalone.hip holds them itself: the node of every object that reads a part is hard locked (a locked SOP is saved
with its geometry), the objects, bones, morphs, materials and, with export.render, the camera, lights and Mantra ROP stay
live. The PNGs of export.materials cannot live inside a .hip: they lie next to it in the export folder. The check
is the opening itself: from the export folder no parts/ exists, and every shown object has to cook to the same geometry.
Worker side is Python 2.7.
"""
import os

FILE = 'standalone.hip'
NARROWED = 'keep_names'  # the blast after a part's File SOP that keeps only its names or groups


def _files(hou):
    """The File SOPs that read next to the HIP. Lights and cameras hold File SOPs of their own, some in locked assets."""
    return [n for n in hou.node('/obj').allSubChildren()
            if n.type().name() == 'file' and n.type().category().name() == 'Sop' and not n.isInsideLockedHDA()
            and n.parm('file').unexpandedString().startswith('$HIP/')]


def _shown(hou, cook):
    """{object path: digest of what it shows} of every displayed geometry object."""
    from assembly_spec import geometry_digest
    found = {}
    for node in hou.node('/obj').allSubChildren():
        if node.type().category().name() == 'Object' and node.type().name() == 'geo' and node.isDisplayFlagSet() \
                and node.displayNode() is not None:
            found[node.path()] = geometry_digest(cook(node.displayNode(), node.name()))
    return found


def embed(hou, cook):
    """Lock what reads a file, as late as the kept names allow; the File SOPs before such a lock are not needed any more."""
    locked, spare = [], []
    for load in _files(hou):
        after = [n for n in load.outputs()]
        keep = after[0] if len(after) == 1 and after[0].name() == NARROWED else load
        cook(keep, keep.parent().name())
        keep.setHardLocked(True)
        locked.append(keep.path())
        if keep is not load:
            spare.append(load)
    for load in spare:
        load.destroy()
    return locked


def local_textures(hou, materials, texture_parms):
    """Point the texture parms at $HIP: the PNGs lie next to the standalone file."""
    names = []
    for material in materials or []:
        for key, prefix in texture_parms.items():
            if key in material:
                parm = hou.node('/mat/' + material['name']).parm(prefix + '_texture')
                parm.set('$HIP/' + material[key]['file'])
                names.append(material[key]['file'])
    return sorted(set(names))


def write_standalone(hou, spec, folder, cook):
    """Worker, the last use of the scene: save, open again from the export folder and compare. Returns (report, path)."""
    from assembly_materials import TEXTURE_PARMS
    before = _shown(hou, cook)
    locked = embed(hou, cook)
    textures = local_textures(hou, spec['export'].get('materials'), TEXTURE_PARMS)
    path = os.path.join(folder, FILE)
    hou.hipFile.save(path.replace('\\', '/'), save_to_recent_files=False)
    hou.hipFile.clear(suppress_save_prompt=True)
    hou.hipFile.load(path.replace('\\', '/'), suppress_save_prompt=True, ignore_load_warnings=True)
    for name in locked:
        node = hou.node(name)
        if node is None or not node.isHardLocked():
            raise ValueError('export.standalone_hip: %s was not saved with its geometry' % name)
    after = _shown(hou, cook)
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if changed:
        raise ValueError('export.standalone_hip: %s differ after opening the file on its own' % ', '.join(changed[:8]))
    return {'file': FILE, 'opened_alone': True, 'objects': len(after), 'locked': len(locked), 'textures_next_to_it': textures}, path
