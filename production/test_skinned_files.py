"""Skinned .fbx/.glb part sources read without Houdini: the binary FBX reader, the summaries and the assembly_job
checks made before any worker starts (generic shapes only)."""
import hashlib
import os
import shutil
import struct
import tempfile
import unittest
import zlib

import fbx_ascii
import fbx_binary
import glb_io
import skinned_files
from assembly_spec import MAX_PART_POINTS, estimate, resolve_sources, validate_assembly
from input_errors import InputError
from test_assembly_fbx import FAKE
from test_glb_io import ROLL, scene

KEYS = ('Vertices', 'PolygonVertexIndex', 'Indexes', 'Weights', 'TransformLink')


def _prop(value):
    if isinstance(value, int):
        return b'L' + struct.pack('<q', value)
    if isinstance(value, str):
        raw = value.encode('utf-8')
        return b'S' + struct.pack('<I', len(raw)) + raw
    kind, items, packed = value
    raw = struct.pack('<%d%s' % (len(items), {b'd': 'd', b'i': 'i'}[kind]), *items)
    data = zlib.compress(raw) if packed else raw
    return kind + struct.pack('<III', len(items), 1 if packed else 0, len(data)) + data


def _node(name, props, kids, start):
    """One FBX 7.4 node record (32-bit offsets) written at byte offset start."""
    body = b''.join(_prop(p) for p in props)
    head = 13 + len(name)
    nested, pos = b'', start + head + len(body)
    for kid in kids:
        record = _node(kid[0], kid[1], kid[2], pos)
        nested += record
        pos += len(record)
    if kids:
        nested += b'\0' * 13
    end = start + head + len(body) + len(nested)
    return struct.pack('<IIIB', end, len(props), len(body), len(name)) + name.encode('ascii') + body + nested


def binary_fake():
    """The ASCII test FBX written again as a binary FBX 7.4 (the vertex arrays zlib-compressed)."""
    tree = fbx_ascii.parse(FAKE)
    objects = []
    for oid, (kind, name, kind_type, body) in sorted(tree['objects'].items()):
        arrays = []
        for key in KEYS:
            values = fbx_ascii.array(body, key)
            if values:
                code = b'i' if key in ('Indexes', 'PolygonVertexIndex') else b'd'
                items = [int(v) for v in values] if code == b'i' else values
                arrays.append((key, [(code, items, key == 'Vertices')], ()))
        objects.append((kind, [int(oid), '%s\x00\x01%s' % (name, kind), kind_type], arrays))
    links = [('C', ['OO', int(kid), int(parent)], ()) for parent, kids in sorted(tree['children'].items()) for kid in kids]
    out = b'Kaydara FBX Binary  \x00\x1a\x00' + struct.pack('<I', 7400)
    for name, kids in (('Objects', objects), ('Connections', links)):
        out += _node(name, (), kids, len(out))
    return out + b'\0' * 13


def write(path, data):
    with open(path, 'wb') as handle:
        handle.write(data)


def plain_scene():
    value = scene()
    value['meshes'][0]['targets'] = []
    return value


class BinaryReaderTests(unittest.TestCase):
    def test_binary_and_ascii_give_the_same_meshes_and_bones(self):
        data = binary_fake()
        self.assertTrue(fbx_binary.is_binary(data))
        binary, text = fbx_binary.parse(data), fbx_ascii.parse(FAKE)
        self.assertEqual(fbx_ascii.meshes(binary), fbx_ascii.meshes(text))
        self.assertEqual(sorted(fbx_ascii.bones(binary)), ['b0', 'b1'])

    def test_broken_files_are_refused(self):
        with self.assertRaises(ValueError):
            fbx_binary.parse(b'not an fbx file at all, not at all')
        data = binary_fake()
        with self.assertRaises(ValueError):
            fbx_binary.parse(data[:27] + struct.pack('<I', len(data) * 2) + data[31:])


class SummaryTests(unittest.TestCase):
    def test_fbx_summary(self):
        for data in (FAKE.encode('utf-8'), binary_fake()):
            found = skinned_files.summary('arm.fbx', data)
            self.assertEqual(found['format'], 'fbx')
            self.assertEqual(found['joints'], [{'name': 'b0', 'parent': None}, {'name': 'b1', 'parent': 'b0'}])
            self.assertEqual(found['weighted_joints'], ['b0', 'b1'])
            self.assertEqual((found['points'], found['skinned_points'], found['max_influences']), (3, 3, 2))
            self.assertEqual(found['morphs'], {'part_tube': ['open_channel']})
            self.assertEqual(tuple(found['bind']['b1'][12:15]), (0., 1., 0.))
            self.assertEqual(skinned_files.public(found)['loaded_points'], 3)

    def test_glb_summary(self):
        found = skinned_files.summary('arm.GLB', glb_io.write_glb(scene()))
        self.assertEqual([(j['name'], j['parent'], j['head']) for j in found['joints']],
                         [('b0', None, [0., 0., 0.]), ('b1', 'b0', [round(v, 6) for v in ROLL[12:15]])])
        tube = [m for m in found['meshes'] if m['name'] == 'part_tube'][0]
        self.assertEqual(tube['bounds'], [[0., 0., 0.], [1., 1., 0.]])
        self.assertEqual((found['points'], found['skinned_points'], found['max_influences']), (7, 4, 2))
        self.assertEqual(found['morphs'], {'part_tube': ['open']})
        self.assertLess(found['rest_bind_max_difference'], 1e-12)
        public = skinned_files.public(found, skin=False)
        self.assertEqual((public['loaded_points'], public['joint_count']), (7, 2))
        self.assertNotIn('bind', public)

    def test_other_files_are_refused(self):
        with self.assertRaises(ValueError):
            skinned_files.summary('arm.obj', b'')


class AssemblySourceTests(unittest.TestCase):
    def setUp(self):
        self.runs, self.imports = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.addCleanup(shutil.rmtree, self.imports)

    def put(self, name, data):
        write(os.path.join(self.imports, name), data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def request(self, source, skeleton=None, **part):
        part = dict({'id': 'arm', 'source': source, 'max_points': 100, 'skin': True}, **part)
        return {'delivery': 'hip_bgeo', 'parts': [part], 'rig': {'skeleton': skeleton or source}}

    def test_glb_source_and_skeleton_are_counted_before_houdini(self):
        source = self.put('arm.glb', glb_io.write_glb(plain_scene()))
        spec = validate_assembly(self.request(source))
        value = estimate(spec, resolve_sources(spec, self.runs, self.imports))
        part = value['parts'][0]
        self.assertFalse(value['started_houdini'])
        self.assertEqual((part['points'], part['part_limit']), (4, MAX_PART_POINTS))
        self.assertEqual(part['skinned_file']['weighted_joints'], ['b0', 'b1'])
        self.assertEqual(part['skinned_file']['sha256'], source['sha256'])

    def test_too_many_points_are_refused_before_houdini(self):
        spec = validate_assembly(self.request(self.put('arm.glb', glb_io.write_glb(plain_scene())), max_points=3))
        with self.assertRaises(InputError) as caught:
            resolve_sources(spec, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'parts[0].max_points')
        self.assertEqual(caught.exception.detail['projected_points'], 4)

    def test_blend_shapes_need_a_morph_request(self):
        source = self.put('arm.fbx', binary_fake())
        spec = validate_assembly(self.request(source))
        with self.assertRaises(InputError) as caught:
            resolve_sources(spec, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'parts[0].morphs')
        self.assertIn('open_channel', str(caught.exception))
        spec = validate_assembly(self.request(source, morphs={'prefix': 'morph_'}))
        self.assertEqual(resolve_sources(spec, self.runs, self.imports)[0]['points'], 3)

    def test_unreadable_file_and_unit_are_refused(self):
        spec = validate_assembly(self.request(self.put('arm.glb', b'glTF but broken')))
        with self.assertRaises(InputError) as caught:
            resolve_sources(spec, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'parts[0].source')
        request = self.request(self.put('ok.glb', glb_io.write_glb(plain_scene())))
        request['rig']['unit'] = 'cm'
        spec = validate_assembly(request)
        with self.assertRaises(InputError) as caught:
            resolve_sources(spec, self.runs, self.imports)
        self.assertEqual(caught.exception.path, 'rig.unit')

    def test_names_are_checked(self):
        with self.assertRaises(InputError):
            validate_assembly(self.request({'file': 'arm.obj', 'sha256': '0' * 64}))
        with self.assertRaises(InputError):
            validate_assembly(self.request({'file': 'arm.fbx', 'sha256': '0' * 64}, skeleton={'file': 'arm.png', 'sha256': '0' * 64}))


if __name__ == '__main__':
    unittest.main()
