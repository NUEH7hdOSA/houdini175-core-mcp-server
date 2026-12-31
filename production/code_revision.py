"""Which code this server process runs, and which optional features it has: for server_status.

The digest covers the files named in FILELIST.txt next to this module, so a client can tell an old
server process (started before the files changed) from a fresh one.  The Git commit is read from the
repository's own files when the folder is a Git checkout; no command runs and no path is returned.
Python 3 (parent).
"""
import hashlib
import os

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_FILES = 1000
MAX_BYTES = 64 * 1024 * 1024


def code_digest(root=HERE):
    """SHA-256 over (name, SHA-256 of bytes) of every FILELIST.txt entry; missing files count as missing."""
    try:
        with open(os.path.join(root, 'FILELIST.txt'), encoding='utf-8') as listing:
            names = sorted(set(line.strip() for line in listing if line.strip()))[:MAX_FILES]
    except OSError:
        return {'sha256': None, 'files': 0, 'missing': None}
    total, missing, budget = hashlib.sha256(), 0, MAX_BYTES
    for name in names:
        if '/' in name or '\\' in name or name.startswith('.'):
            continue
        try:
            with open(os.path.join(root, name), 'rb') as handle:
                data = handle.read(budget + 1)
        except OSError:
            missing += 1
            total.update(('%s missing\n' % name).encode('utf-8'))
            continue
        budget -= len(data)
        if budget < 0:
            return {'sha256': None, 'files': len(names), 'missing': missing}
        total.update(('%s %s\n' % (name, hashlib.sha256(data).hexdigest())).encode('utf-8'))
    return {'sha256': total.hexdigest(), 'files': len(names), 'missing': missing}


def _read(path, limit=4096):
    try:
        with open(path, encoding='utf-8') as handle:
            return handle.read(limit).strip()
    except (OSError, UnicodeDecodeError):
        return None


def _hex40(text):
    return text if text and len(text) == 40 and not set(text) - set('0123456789abcdef') else None


def git_commit(root=HERE):
    """The commit HEAD names in the Git checkout above root, or None (not a checkout, or unreadable)."""
    folder = os.path.join(os.path.dirname(root), '.git')
    if os.path.isfile(folder):
        pointer = _read(folder) or ''
        if not pointer.startswith('gitdir:'):
            return None
        folder = os.path.normpath(os.path.join(os.path.dirname(root), pointer[7:].strip()))
    head = _read(os.path.join(folder, 'HEAD'))
    if not head:
        return None
    if not head.startswith('ref:'):
        return _hex40(head)
    ref = head[4:].strip()
    if not ref.startswith('refs/') or '..' in ref:
        return None
    common = _read(os.path.join(folder, 'commondir'))
    places = [folder] + ([os.path.normpath(os.path.join(folder, common))] if common else [])
    for place in places:
        found = _hex40(_read(os.path.join(place, *ref.split('/'))))
        if found:
            return found
        packed = _read(os.path.join(place, 'packed-refs'), 4 * 1024 * 1024) or ''
        for line in packed.splitlines():
            parts = line.split(' ')
            if len(parts) == 2 and parts[1] == ref and _hex40(parts[0]):
                return parts[0]
    return None


def features():
    """Optional keys each feature accepts, from the validators themselves, so the list cannot drift."""
    from assembly_spec import KEYS as ASSEMBLY, PART_KEYS
    from assembly_fbx import KEYS as EXPORT
    from assembly_chains import RANGE_KEYS
    from sim_spec import PARAMS
    from surface_fit import PARAMS as FIT
    from shape_follow import PARAMS as FOLLOW
    from sculpt_spec import PARAMS as SCULPT, STROKE
    from shape_keys import PARAMS as SHAPES
    from part_labels import PARAMS as LABELS
    from review_store import OPS
    from quad_reduce import PARAMS as REDUCE
    from bake_spec import KEYS as BAKE
    from turnaround_spec import PARAMS as TURNAROUND, PAINT
    from rig_spec import SKIN_KEYS
    from final_scale import KEYS as FINAL
    from cop_catalog import CATALOG as COPS
    from cop_patterns import INTERNAL
    from surface_looks import LOOKS
    from surface_presets import MATERIALS
    from surface_spec import OUTPUTS, WHERE
    return {
        'assembly_job': sorted(ASSEMBLY),
        'assembly_job.parts': sorted(PART_KEYS),
        'assembly_job.export': sorted(EXPORT),
        'assembly_job.rig.chain_weights': sorted(RANGE_KEYS),
        'sop_graph_job.rig.skin': sorted(SKIN_KEYS),
        'sop_graph_job.final_check': sorted(FINAL),
        'sop_graph_job.surface_fit': sorted(FIT['surface_fit']),
        'sop_graph_job.shape_follow': sorted(FOLLOW['shape_follow']),
        'sop_graph_job.sculpting': dict((kind, sorted(params)) for kind, params in sorted(SCULPT.items())),
        'sop_graph_job.sculpt.strokes': sorted(tuple(STROKE) + ('path',)),
        'sop_graph_job.quad_reduce': sorted(REDUCE['quad_reduce']),
        'sop_graph_job.shape_keys': dict((kind, sorted(params)) for kind, params in sorted(SHAPES.items())),
        'sop_graph_job.part_labels': dict((kind, sorted(params)) for kind, params in sorted(LABELS.items())),
        'review_edit.ops': sorted(OPS),
        'sop_graph_job.bake': sorted(BAKE),
        'sop_graph_job.turnaround_body': sorted(TURNAROUND['turnaround_body']),
        'sop_graph_job.paint': sorted(PAINT),
        'sop_graph_job.textures': sorted(set(COPS) - set(INTERNAL)),
        'sop_graph_job.surface.materials': sorted(MATERIALS),
        'sop_graph_job.surface.looks': sorted(LOOKS),
        'sop_graph_job.surface.masks': sorted(WHERE),
        'sop_graph_job.surface.outputs': sorted(OUTPUTS),
        'sop_graph_job.simulations': dict((kind, sorted(params)) for kind, params in sorted(PARAMS.items())),
    }
