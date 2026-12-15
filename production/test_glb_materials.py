"""GLB joint rest frames (skeleton file, reference GLB), materials, primitives, second uv set and the export
request fields for them (no Houdini)."""
import json
import math
import struct
import unittest

import glb_io
from assembly_fbx import export_inputs, expected_files, naming, variant_meshes
from assembly_joints import glb_document, quaternion_rows, reference_frames, skeleton_frames
from assembly_spec import validate_assembly
from input_errors import InputError

PNG = b'\x89PNG\r\n\x1a\n' + b'\0' * 9
HASH = 'a' * 64


def rolled(angle):
    """Rows of a rotation whose +Y column follows +X (a bone along +X) rolled by angle degrees about it."""
    a = math.radians(angle)
    y = [1., 0., 0.]
    x = [0., math.cos(a), math.sin(a)]
    z = [x[1] * y[2] - x[2] * y[1], x[2] * y[0] - x[0] * y[2], x[0] * y[1] - x[1] * y[0]]
    return [[x[i], y[i], z[i]] for i in range(3)]


def chain(basis_of):
    return [{'id': 'b%d' % k, 'head': [k * 1., 0., 0.], 'tail': [k + 1., 0., 0.], 'basis': basis_of(k)} for k in range(3)]


class SkeletonFrameTests(unittest.TestCase):
    def test_rows_and_columns_are_told_apart(self):
        frames, report = skeleton_frames(chain(lambda k: rolled(30 * k + 10)))
        self.assertEqual((report['read_as'], report['along_bone']), ('rows', '+Y'))
        self.assertAlmostEqual(frames['b1'][1][0], math.cos(math.radians(40)))
        transposed = chain(lambda k: [list(r) for r in zip(*rolled(30 * k + 10))])
        frames2, report2 = skeleton_frames(transposed)
        self.assertEqual(report2['read_as'], 'columns')
        self.assertEqual([[round(v, 12) for v in r] for r in frames2['b2']], [[round(v, 12) for v in r] for r in frames['b2']])

    def test_quaternion_and_refusals(self):
        bones = chain(lambda k: rolled(30 * k + 40))
        bones[1] = dict(bones[1], basis=None, quaternion=[0., 0., math.sin(math.radians(45)), math.cos(math.radians(45))])
        frames, _ = skeleton_frames(bones)
        self.assertEqual([[round(v, 12) for v in r] for r in frames['b1']], [[round(v, 12) for v in r] for r in quaternion_rows(bones[1]['quaternion'])])
        with self.assertRaisesRegex(ValueError, 'no basis'):
            skeleton_frames([dict(b, basis=None) for b in chain(lambda k: None)])
        # each bone's basis points along another axis: no single reading fits every bone
        mixed = chain(lambda k: rolled(0) if k != 1 else [[0., 0., 1.], [0., 1., 0.], [-1., 0., 0.]])
        with self.assertRaisesRegex(ValueError, 'unclear'):
            skeleton_frames(mixed)
        with self.assertRaisesRegex(ValueError, 'not a rotation'):
            skeleton_frames(chain(lambda k: [[2., 0., 0.], [0., 1., 0.], [0., 0., 1.]]))


def reference_document():
    """A reference with a parent node above its root joint and an extra joint the export lacks."""
    q = [0., 0., math.sin(math.radians(45)), math.cos(math.radians(45))]
    return {'asset': {'version': '2.0'}, 'scenes': [{'nodes': [0]}],
            'nodes': [{'name': 'Wrapper', 'translation': [0., 0., 1.], 'children': [1]},
                      {'name': 'b0', 'translation': [0., 0., -1.], 'rotation': q, 'children': [2, 3]},
                      {'name': 'b1', 'translation': [1., 0., 0.]}, {'name': 'only_here'}],
            'skins': [{'joints': [1, 2, 3]}]}


class ReferenceFrameTests(unittest.TestCase):
    def test_frames_wrappers_and_report(self):
        frames, wrappers, report = reference_frames(reference_document(), {'b0': [0., 0., 0.], 'b1': [0., 1.5, 0.], 'b9': [0.] * 3})
        self.assertEqual(sorted(frames), ['b0', 'b1'])
        self.assertAlmostEqual(frames['b1'][1][0], 1.)  # the child inherits the 90 degree turn
        self.assertEqual([n for n, _ in wrappers], ['Wrapper'])
        self.assertEqual(report['unmatched_bones'], ['b9'])
        self.assertEqual(report['reference_only_joints'], ['only_here'])
        self.assertAlmostEqual(report['position_max_difference'], .5)
        self.assertEqual(report['bones_over_tolerance'], ['b1'])

    def test_document_header(self):
        text = json.dumps({'asset': {'version': '2.0'}}).encode('utf-8') + b'  '
        data = struct.pack('<III', glb_io.MAGIC, 2, 20 + len(text)) + struct.pack('<II', len(text), glb_io.JSON_CHUNK) + text
        self.assertEqual(glb_document(data)['asset']['version'], '2.0')
        with self.assertRaises(ValueError):
            glb_document(b'glTF' + b'\0' * 30)


def material_scene(images):
    joints = [{'name': 'b0', 'parent': 1, 'world': glb_io.IDENTITY}, {'name': 'Wrapper', 'parent': None, 'skin': False,
                                                                       'world': (1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, 0, 0, 2., 1.)}]
    mesh = {'name': 'panel', 'world': None, 'skinned': True, 'positions': [0., 0., 0., 1., 0., 0., 1., 1., 0., 0., 1., 0.],
            'normals': None, 'uvs': [0., 1., 1., 1., 1., 0., 0., 0.], 'uvs2': [0., 0., .5, 0., .5, .5, 0., .5],
            'indices': [0, 1, 2, 0, 2, 3], 'primitives': [{'indices': [0, 1, 2], 'material': 0}, {'indices': [0, 2, 3], 'material': 1}],
            'joints': [0] * 16, 'weights': [1., 0, 0, 0] * 4, 'targets': []}
    static = {'name': 'pin', 'world': (1., 0, 0, 0, 0, 1., 0, 0, 0, 0, 1., 0, 3., 0, 2., 1.), 'skinned': False,
              'positions': [0., 0., 0., 1., 0., 0., 0., 0., 1.], 'normals': None, 'uvs': None, 'indices': [0, 2, 1], 'targets': []}
    materials = [{'name': 'paint', 'base_color': [.8, .2, .1, 1.], 'roughness': .4, 'metallic': 0., 'base_color_image': 0},
                 {'name': 'glass', 'base_color': [1., 1., 1., .5], 'roughness': .1, 'metallic': 0., 'emissive': [.1, .2, .3],
                  'double_sided': True, 'alpha_mode': 'BLEND'}]
    return {'joints': joints, 'meshes': [mesh, static], 'materials': materials, 'images': images, 'mesh_parent': 1}


class MaterialGlbTests(unittest.TestCase):
    def test_round_trip(self):
        read = glb_io.read_glb(glb_io.write_glb(material_scene([{'name': 'checker', 'data': PNG}])))
        document = read['document']
        self.assertEqual([m['name'] for m in document['materials']], ['paint', 'glass'])
        self.assertEqual(document['materials'][0]['pbrMetallicRoughness']['baseColorTexture'], {'index': 0})
        self.assertEqual((document['materials'][1]['alphaMode'], document['materials'][1]['doubleSided']), ('BLEND', True))
        self.assertEqual(read['images'], [PNG])
        panel = read['meshes']['panel']
        self.assertEqual([p['material'] for p in panel['primitives']], [0, 1])
        self.assertEqual(panel['TEXCOORD_1'][2], .5)
        self.assertEqual(document['skins'][0]['joints'], [0])
        self.assertEqual(read['node_worlds']['Wrapper'][14], 2.)
        self.assertEqual(read['joints']['b0'], glb_io.IDENTITY)
        self.assertEqual(read['meshes']['pin']['world'][12:15], (3., 0., 2.))  # placed under the wrapper, same world
        self.assertEqual([document['nodes'][i]['name'] for i in document['scenes'][0]['nodes']], ['Wrapper'])

    def test_texture_file_and_refusals(self):
        read = glb_io.read_glb(glb_io.write_glb(material_scene([{'name': 'checker', 'uri': 'checker.png'}])))
        self.assertEqual(read['images'], ['checker.png'])
        for images in ([{'name': 'x', 'uri': '../x.png'}], [{'name': 'x', 'data': b'GIF89a'}]):
            with self.assertRaises(ValueError):
                glb_io.write_glb(material_scene(images))
        bad = material_scene([{'name': 'checker', 'data': PNG}])
        bad['meshes'][0]['primitives'][1]['material'] = 5
        with self.assertRaises(ValueError):
            glb_io.write_glb(bad)
        joints = material_scene([])['joints']
        with self.assertRaises(ValueError):
            glb_io.write_glb(dict(material_scene([{'name': 'checker', 'data': PNG}]), joints=[joints[1], dict(joints[0], parent=0)]))


class ExportRequestTests(unittest.TestCase):
    def request(self, export, rig=None):
        args = {'parts': [{'id': 'panel', 'source': {'file': 'panel.bgeo.sc', 'sha256': 'd' * 64}, 'max_points': 10}], 'export': export}
        if rig:
            args['rig'] = rig
        return args

    def refused(self, export, path, rig=None):
        with self.assertRaises(InputError) as caught:
            validate_assembly(self.request(export, rig))
        self.assertEqual(caught.exception.path, path)

    def test_joint_axes_and_names(self):
        ref = {'reference': {'file': 'old.glb', 'sha256': HASH}}
        spec = validate_assembly(self.request({'format': 'glb', 'joint_axes': ref, 'mesh_names': 'name'}))
        self.assertEqual((spec['export']['joint_axes'], spec['export']['mesh_names']), (ref, 'name'))
        self.assertEqual(export_inputs(spec), {'old.glb': HASH})
        self.refused({'format': 'glb', 'joint_axes': 'skeleton'}, 'export.joint_axes')
        self.refused({'format': 'glb', 'joint_axes': {'reference': {'file': '../old.glb', 'sha256': HASH}}}, 'export.joint_axes')
        self.refused({'format': 'fbx', 'joint_axes': ref}, 'export.joint_axes')
        self.refused({'format': 'glb', 'mesh_names': 'id'}, 'export.mesh_names')
        self.refused({'format': 'fbx', 'textures': 'file'}, 'export.textures')
        self.assertEqual(naming('name')('panel'), 'panel')
        self.assertEqual(naming('name')('panel', 'Left'), 'Left')
        self.assertEqual(naming('part')('panel', 'Left'), 'part_panel__Left')
        listing = variant_meshes([{'id': 'a', 'visible': {'panel': {'mode': 'all', 'names': []}}}], True, {'panel': ['Left']},
                                 name_of=naming('name'))
        self.assertEqual(listing['variants'][0]['meshes'], ['Left'])

    def test_materials(self):
        tex = {'file': 'checker.png', 'sha256': HASH}
        export = {'formats': ['fbx', 'glb'], 'textures': 'file',
                  'materials': [{'name': 'paint', 'base_color': [.8, .2, .1], 'base_color_texture': tex}, {'name': 'metal', 'metallic': 1}],
                  'material_assign': [{'part': 'panel', 'material': 'metal'}, {'part': 'panel', 'names': ['Left'], 'material': 'paint'}]}
        spec = validate_assembly(self.request(export))
        paint = spec['export']['materials'][0]
        self.assertEqual((paint['roughness'], paint['opacity'], paint['base_color_texture']), (.5, 1., tex))
        self.assertEqual(spec['export']['material_assign'][1], {'part': 'panel', 'names': ['Left'], 'material': 'paint'})
        self.assertEqual(export_inputs(spec), {'checker.png': HASH})
        self.assertEqual(expected_files(spec), ['assembly.fbx', 'assembly.glb', 'checker.png'])
        for change, path in (({'materials': [{'name': 'default'}]}, 'export.materials[0].name'),
                             ({'materials': [{'name': 'paint', 'roughness': 2}]}, 'export.materials[0].roughness'),
                             ({'materials': [{'name': 'paint', 'base_color': [1, 1]}]}, 'export.materials[0].base_color'),
                             ({'materials': [{'name': 'paint', 'base_color_texture': {'file': 'x.jpg', 'sha256': HASH}}]},
                              'export.materials[0].base_color_texture'),
                             ({'materials': [{'name': 'paint', 'shader': 'x'}]}, 'export.materials[0]'),
                             ({'material_assign': [{'part': 'hat', 'material': 'paint'}]}, 'export.material_assign[0].part'),
                             ({'material_assign': [{'part': 'panel', 'material': 'gold'}]}, 'export.material_assign[0].material'),
                             ({'material_assign': [{'part': 'panel', 'material': 'paint', 'names': []}]}, 'export.material_assign[0].names')):
            self.refused(dict(export, **change), path)
        self.refused({'format': 'glb', 'materials': export['materials']}, 'export.materials')


if __name__ == '__main__':
    unittest.main()
