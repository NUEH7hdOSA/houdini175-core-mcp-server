"""GLB primitives with their own vertices, and export.glb_patch (no Houdini; a small tube-like strip and a board)."""
import json
import struct
import unittest

from assembly_glb_patch import patch_glb, validate_glb_patch
from glb_io import BIN_CHUNK, FLOAT, JSON_CHUNK, MAGIC, UINT, USHORT, _Builder, inverse, read_glb
from input_errors import InputError

JOINT_WORLDS = [(1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., float(x), 0., 0., 1.) for x in (0, 1)]


def _strip(x0, x1, z):
    P = [x0, 0., -z, x0, 0., z, x1, 0., -z, x1, 0., z]
    return P, [0, 1, 2, 2, 1, 3]


def scene(own_vertices=True):
    """GLB bytes: mesh Body with two primitives (own vertex arrays, or one shared array), uv0/uv1, a morph."""
    b = _Builder()
    pieces = [_strip(0., 1., .1), _strip(1., 2., .2)]
    if not own_vertices:
        pieces = [(pieces[0][0] + pieces[1][0], pieces[0][1]), (None, [i + 4 for i in pieces[1][1]])]
    prims, shared = [], None
    for k, (P, idx) in enumerate(pieces):
        if P is not None:
            count = len(P) // 3
            joints, weights = [], []
            for v in range(count):
                x = P[3 * v]
                joints += [0, 1, 0, 0]
                weights += [1. - min(x, 1.), min(x, 1.), 0., 0.]
            attributes = {'POSITION': b.add(FLOAT, 'VEC3', P, 34962, bounds=True),
                          'TEXCOORD_0': b.add(FLOAT, 'VEC2', [.25 * v for v in range(2 * count)], 34962),
                          'TEXCOORD_1': b.add(FLOAT, 'VEC2', [.5] * (2 * count), 34962),
                          'JOINTS_0': b.add(USHORT, 'VEC4', joints, 34962), 'WEIGHTS_0': b.add(FLOAT, 'VEC4', weights, 34962)}
            targets = [{'POSITION': b.add(FLOAT, 'VEC3', [0., .1, 0.] * count, 34962, bounds=True)}]
            shared = (attributes, targets)
        prims.append({'attributes': dict(shared[0]), 'targets': list(shared[1]), 'material': k,
                      'indices': b.add(UINT, 'SCALAR', idx, 34963)})
    bind = b.add(FLOAT, 'MAT4', [v for m in JOINT_WORLDS for v in inverse(m)])
    b.blob.extend(b'\0' * (-len(b.blob) % 4))
    document = {'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0, 2]}],
                'nodes': [{'name': 'root', 'children': [1]}, {'name': 'tip', 'translation': [1., 0., 0.]},
                          {'name': 'Body', 'mesh': 0, 'skin': 0}],
                'skins': [{'joints': [0, 1], 'inverseBindMatrices': bind}],
                'meshes': [{'name': 'Body', 'primitives': prims, 'weights': [0.], 'extras': {'targetNames': ['lift']}}],
                'materials': [{'name': 'a'}, {'name': 'b'}],
                'accessors': b.accessors, 'bufferViews': b.views, 'buffers': [{'byteLength': len(b.blob)}]}
    text = json.dumps(document).encode('utf-8')
    text += b' ' * (-len(text) % 4)
    return struct.pack('<III', MAGIC, 2, 28 + len(text) + len(b.blob)) + struct.pack('<II', len(text), JSON_CHUNK) + text \
        + struct.pack('<II', len(b.blob), BIN_CHUNK) + bytes(b.blob)


class Bone(object):
    def __init__(self, matrix):
        self.matrix = matrix

    def worldTransform(self):
        return self

    def asTuple(self):
        return self.matrix


SKELETON = [{'id': 'root', 'name': 'root', 'parent': None}, {'id': 'tip', 'name': 'tip', 'parent': 'root'}]
BONES = {'root': Bone(JOINT_WORLDS[0]), 'tip': Bone(JOINT_WORLDS[1])}


def found_from(data, weights=None):
    """{(mesh, primitive, vertex): (weights, position)} as the parts would give it."""
    mesh = read_glb(data)['meshes']['Body']
    starts = mesh['vertex_starts'] + [len(mesh['POSITION']) // 3]
    out = {}
    for slot in range(len(starts) - 1):
        for v in range(starts[slot + 1] - starts[slot]):
            g = starts[slot] + v
            entry = weights(mesh['POSITION'][3 * g]) if weights else {'root': .5, 'tip': .5}
            out[(0, slot, v)] = (entry, tuple(mesh['POSITION'][3 * g:3 * g + 3]))
    return out


class JoinedPrimitivesTests(unittest.TestCase):
    def test_own_vertex_arrays_are_joined_in_order(self):
        mesh = read_glb(scene())['meshes']['Body']
        self.assertFalse(mesh['shared_vertices'])
        self.assertEqual(mesh['vertex_starts'], [0, 4])
        self.assertEqual(len(mesh['POSITION']), 24)
        self.assertEqual(mesh['primitives'][1]['indices'], [4, 5, 6, 6, 5, 7])
        self.assertEqual(len(mesh['targets'][0][1]), 24)
        self.assertEqual(len(mesh['TEXCOORD_1']), 16)

    def test_a_shared_vertex_array_reads_as_before(self):
        mesh = read_glb(scene(False))['meshes']['Body']
        self.assertTrue(mesh['shared_vertices'])
        self.assertEqual(mesh['vertex_starts'], [0])
        self.assertEqual(mesh['primitives'][1]['indices'], [4, 5, 6, 6, 5, 7])

    def test_primitives_with_different_attributes_are_refused(self):
        data = bytearray(scene())
        length = struct.unpack_from('<I', data, 12)[0]
        document = json.loads(bytes(data[20:20 + length]).decode('utf-8'))
        del document['meshes'][0]['primitives'][1]['attributes']['TEXCOORD_1']
        text = json.dumps(document).encode('utf-8')
        text += b' ' * (length - len(text))
        data[20:20 + length] = text
        with self.assertRaisesRegex(ValueError, 'different attributes'):
            read_glb(bytes(data))


class PatchTests(unittest.TestCase):
    def check(self, own):
        data = scene(own)
        out, report = patch_glb(data, BONES, SKELETON, found_from(data))
        self.assertTrue(report['checked'])
        self.assertEqual(out[28 + struct.unpack_from('<I', out, 12)[0]:][:report['kept_bytes']],
                         data[28 + struct.unpack_from('<I', data, 12)[0]:])
        before, after = read_glb(data)['meshes']['Body'], read_glb(out)['meshes']['Body']
        for key in ('POSITION', 'TEXCOORD_0', 'TEXCOORD_1', 'indices', 'targets'):
            self.assertEqual(before[key], after[key])
        self.assertEqual(after['WEIGHTS_0'][:4], [.5, .5, 0., 0.])

    def test_patch_keeps_everything_but_the_skin(self):
        self.check(True)
        self.check(False)

    def test_an_added_bone_becomes_a_joint_under_its_parent(self):
        data = scene()
        world = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 1.5, 0., 0., 1.)
        bones = dict(BONES, flap=Bone(world))
        skeleton = SKELETON + [{'id': 'flap', 'name': 'flap', 'parent': 'tip'}]
        out, report = patch_glb(data, bones, skeleton, found_from(data, lambda x: {'flap': 1.} if x > 1 else {'root': 1.}))
        self.assertEqual(report['added_joints'], ['flap'])
        read = read_glb(out)
        for a, b in zip(read['joints']['flap'], world):
            self.assertAlmostEqual(a, b)
        nodes = read['document']['nodes']
        self.assertIn(len(nodes) - 1, nodes[1]['children'])

    def test_refusals(self):
        data = scene()
        found = found_from(data)
        missing = dict(found)
        del missing[(0, 1, 3)]
        moved = dict(found)
        moved[(0, 0, 0)] = (moved[(0, 0, 0)][0], (9., 9., 9.))
        far = dict(BONES, tip=Bone(JOINT_WORLDS[0]))
        clash = SKELETON + [{'id': 'Body', 'name': 'Body', 'parent': 'tip'}]
        for bones, skeleton, given, text in ((BONES, SKELETON, missing, 'not in the parts'),
                                             (BONES, SKELETON, moved, 'moved'),
                                             (far, SKELETON, found, 'lies'),
                                             (dict(BONES, Body=Bone(JOINT_WORLDS[1])), clash, found, 'name of a node')):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                patch_glb(data, bones, skeleton, given)

    def test_validation(self):
        part = {'id': 'p', 'skin': True, 'source': {'file': 'body.glb', 'sha256': 'a' * 64}}
        ok = {'reference': {'file': 'body.glb', 'sha256': 'a' * 64}}
        self.assertEqual(validate_glb_patch(ok, [part], {'skeleton': {}}), ok)
        for value, parts, rig in ((ok, [part], None), ({'reference': {'file': 'other.glb', 'sha256': 'a' * 64}}, [part], {'x': 1}),
                                  ({'reference': {'file': 'body.fbx', 'sha256': 'a' * 64}}, [part], {'x': 1}),
                                  (ok, [dict(part, skin=False)], {'x': 1}), ('body.glb', [part], {'x': 1})):
            with self.subTest(value=value), self.assertRaises(InputError):
                validate_glb_patch(value, parts, rig)


if __name__ == '__main__':
    unittest.main()
