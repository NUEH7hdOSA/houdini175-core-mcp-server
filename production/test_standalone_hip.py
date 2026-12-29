"""export.standalone_hip: request, order of work on a made-up scene, and the parent's check (no Houdini)."""
import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import assembly_standalone
from assembly_fbx import check_report, expected_files, validate_export
from assembly_spec import validate_assembly
from input_errors import InputError
from usage_guide import LOOK_TEMPLATE


class Named(object):
    def __init__(self, name, category=None):
        self._name, self._category = name, category

    def name(self):
        return self._name

    def category(self):
        return self._category


class Node(object):
    """One node of a saved scene: a File SOP reads scene.disk below $HIP unless it is locked."""

    def __init__(self, scene, path, kind, category, source=None):
        self.scene, self._path, self.kind, self._category, self.source = scene, path, kind, category, source
        self.lock, self.parms, self.kept = False, {}, None

    def path(self):
        return self._path

    def name(self):
        return self._path.rsplit('/', 1)[-1]

    def parent(self):
        return self.scene.nodes[self._path.rsplit('/', 1)[0]]

    def type(self):
        return Named(self.kind, Named(self._category))

    def isDisplayFlagSet(self):
        return self.name() != 'hidden'

    def displayNode(self):
        return [n for n in self.scene.nodes.values() if n.parent_path() == self._path and not n.outputs()][0]

    def parent_path(self):
        return self._path.rsplit('/', 1)[0]

    def outputs(self):
        return tuple(n for n in self.scene.nodes.values() if n.source == self._path)

    def allSubChildren(self):
        return tuple(n for k, n in sorted(self.scene.nodes.items()) if k.startswith(self._path + '/'))

    def geometry(self):
        if self.lock:
            return self.kept
        if self.kind == 'file':
            return self.scene.disk.get(os.path.join(self.scene.hip, self.parms['file'].value.replace('$HIP/', '')))
        return self.scene.nodes[self.source].geometry() if self.source in self.scene.nodes else None

    def isInsideLockedHDA(self):
        return self._path.startswith('/obj/light1/')

    def setHardLocked(self, on):
        if self.isInsideLockedHDA():
            raise RuntimeError('permission error')
        self.kept, self.lock = self.geometry(), on

    def isHardLocked(self):
        return self.lock

    def destroy(self):
        del self.scene.nodes[self._path]

    def parm(self, name):
        return self.parms.setdefault(name, Parm())


class Parm(object):
    value = ''

    def set(self, value):
        self.value = value

    def unexpandedString(self):
        return self.value


class Scene(object):
    """hou with one object per part: load -> (keep_names) -> skin."""

    def __init__(self, folder):
        self.hipFile, self.hip, self.saved, self.forget = self, folder, {}, None
        self.disk = {os.path.join(folder, 'parts/a'): 'geometry a', os.path.join(folder, 'parts/b'): 'geometry b'}
        self.nodes = {}
        for path, kind, category, source in (
                ('/obj', 'obj', 'Manager', None), ('/obj/a', 'geo', 'Object', None), ('/obj/a/load', 'file', 'Sop', None),
                ('/obj/a/skin', 'bonedeform', 'Sop', '/obj/a/load'), ('/obj/Rig', 'subnet', 'Object', None),
                ('/obj/Rig/b', 'geo', 'Object', None), ('/obj/Rig/b/load', 'file', 'Sop', None),
                ('/obj/Rig/b/keep_names', 'blast', 'Sop', '/obj/Rig/b/load'), ('/obj/Rig/b/skin', 'bonedeform', 'Sop', '/obj/Rig/b/keep_names'),
                ('/obj/light1', 'hlight::2.0', 'Object', None), ('/obj/light1/shape', 'file', 'Sop', None),
                ('/obj/cam', 'cam', 'Object', None), ('/obj/cam/icon', 'file', 'Sop', None),
                ('/mat', 'mat', 'Manager', None), ('/mat/skin', 'principledshader::2.0', 'Vop', None)):
            self.nodes[path] = Node(self, path, kind, category, source)
        self.nodes['/obj/a/load'].parm('file').set('$HIP/parts/a')
        self.nodes['/obj/Rig/b/load'].parm('file').set('$HIP/parts/b')
        self.nodes['/obj/light1/shape'].parm('file').set('$HIP/parts/b')
        self.nodes['/obj/cam/icon'].parm('file').set('defcam.bgeo')

    def node(self, path):
        return self.nodes.get(path)

    def save(self, path, save_to_recent_files=True):
        self.saved[path] = dict((k, copy.copy(n)) for k, n in self.nodes.items())
        with open(path, 'wb') as handle:
            handle.write(b'hip')

    def clear(self, suppress_save_prompt=False):
        self.nodes = {}

    def load(self, path, suppress_save_prompt=False, ignore_load_warnings=False):
        self.nodes, self.hip = self.saved[path], os.path.dirname(path)
        if self.forget:
            self.nodes[self.forget].lock = False


def cook(node, label):
    geo = node.geometry()
    if geo is None:
        raise ValueError('%s could not cook' % label)
    return geo


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out)
        self.folder = os.path.join(self.out, 'export')
        os.mkdir(self.folder)
        self.scene = Scene(self.out)
        self.spec = {'export': {'materials': [{'name': 'skin', 'base_color_texture': {'file': 'skin.png', 'sha256': 'a' * 64}}]}}

    def write(self):
        with mock.patch('assembly_spec.geometry_digest', lambda geo: geo):
            return assembly_standalone.write_standalone(self.scene, self.spec, self.folder, cook)

    def test_the_file_opens_without_the_parts_folder(self):
        report, path = self.write()
        self.assertEqual(report, {'file': 'standalone.hip', 'opened_alone': True, 'objects': 2, 'locked': 2, 'textures_next_to_it': ['skin.png']})
        self.assertEqual(path, os.path.join(self.folder, 'standalone.hip'))
        self.assertEqual(os.path.normpath(self.scene.hip), os.path.normpath(self.folder))                       # opened where no parts/ is
        self.assertNotIn('/obj/Rig/b/load', self.scene.nodes)               # only the kept names are stored
        self.assertTrue(self.scene.nodes['/obj/a/load'].isHardLocked() and self.scene.nodes['/obj/Rig/b/keep_names'].isHardLocked())
        self.assertFalse(self.scene.nodes['/obj/cam/icon'].isHardLocked())  # what lights and cameras are made of is left alone
        self.assertFalse(self.scene.nodes['/obj/a/skin'].isHardLocked())    # the skin stays live
        self.assertEqual(self.scene.nodes['/mat/skin'].parm('basecolor_texture').value, '$HIP/skin.png')

    def test_a_lock_that_was_not_saved_is_found(self):
        self.scene.forget = '/obj/a/load'
        with self.assertRaisesRegex(ValueError, 'was not saved with its geometry'):
            self.write()


class RequestTests(unittest.TestCase):
    def test_option(self):
        value = validate_export({'format': 'glb', 'standalone_hip': True})
        self.assertIn('standalone.hip', expected_files({'export': value}))
        for off in ({}, {'standalone_hip': False}):
            self.assertNotIn('standalone.hip', expected_files({'export': validate_export(dict({'format': 'glb'}, **off))}))
        with self.assertRaises(InputError) as caught:
            validate_export({'format': 'glb', 'standalone_hip': 'yes'})
        self.assertEqual(caught.exception.path, 'export.standalone_hip')

    def test_parent_wants_the_opening_on_its_own(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        files = {}
        for name in ('assembly.fbx', 'standalone.hip'):
            with open(os.path.join(folder, name), 'wb') as handle:
                handle.write(b'x')
            files[name] = {'bytes': 1, 'sha256': hashlib.sha256(b'x').hexdigest()}
        spec = {'export': {'formats': ['fbx'], 'standalone_hip': True}}
        export = {'checked': True, 'fbx': {'meshes': [{'vertex_max_error': 0.}]}, 'files': files, 'standalone_hip': {'opened_alone': True}}
        self.assertTrue(check_report(spec, {'export': export}, folder))
        with self.assertRaisesRegex(ValueError, 'opened on its own'):
            check_report(spec, {'export': dict(export, standalone_hip=None)}, folder)

    def test_the_template_with_materials_lights_and_camera_is_valid(self):
        spec = validate_assembly(json.loads(json.dumps(LOOK_TEMPLATE)))
        parts = set(p['id'] for p in spec['parts'])
        self.assertEqual(set(r['part'] for r in spec['export']['material_assign']), parts)
        self.assertEqual(len(spec['export']['render']['settings']['extra_lights']), 2)
        self.assertTrue(spec['export']['standalone_hip'])


if __name__ == '__main__':
    unittest.main()
