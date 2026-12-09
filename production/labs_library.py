"""Load the pinned SideFX Labs for Houdini 17.5 library into a Core worker (Python 2.7).

The library location comes from the trusted launcher environment, never from a request.
Only the exact Game Development Toolset 1.232 SOP library is accepted: it is copied into the
job's own run directory while hashing, and the hashed copy is what Houdini installs.
"""
import hashlib
import os

from sop_catalog import CATALOG

LABS_ENV = 'BOUNDED_MCP_LABS_HDA'
LABS_RELEASE = 'SideFX_GameDevToolset_Houdini17.5_1.232'
LABS_SHA256 = '50ccb3871fe97c3ccaccf6b00b0289e1668613f9f3671f11c5184b73d431888b'
LABS_MAX_BYTES = 64 * 1024 * 1024


def labs_kinds(graph):
    return sorted(set(n['type'] for n in graph['nodes'] if CATALOG.get(n['type'], {}).get('labs')))


def copy_verified(source, target):
    digest = hashlib.sha256()
    size = 0
    with open(source, 'rb') as src, open(target, 'xb' if str is not bytes else 'wb') as dst:
        while True:
            block = src.read(1 << 20)
            if not block:
                break
            size += len(block)
            if size > LABS_MAX_BYTES:
                raise ValueError('Labs library exceeds the size limit')
            digest.update(block)
            dst.write(block)
    if digest.hexdigest() != LABS_SHA256:
        raise ValueError('Labs library is not the pinned ' + LABS_RELEASE + ' release')
    return digest.hexdigest()


def install_labs(hou, graph, cwd):
    """Install the pinned library only when the validated graph uses a Labs SOP."""
    if not labs_kinds(graph):
        return None
    source = os.environ.get(LABS_ENV, '')
    if not source or not os.path.isabs(source) or not source.lower().endswith('.hda') or not os.path.isfile(source):
        raise ValueError('Labs SOP requested but the Labs 17.5 library is not configured')
    folder = os.path.join(cwd, 'labs')
    os.mkdir(folder)
    target = os.path.join(folder, 'SideFX_GameDevelopmentToolset.hda')
    if os.path.exists(target):
        raise ValueError('Labs library copy already exists')
    digest = copy_verified(source, target)
    hou.hda.installFile(target, change_oplibraries_file=False)
    return {'release': LABS_RELEASE, 'sha256': digest}
