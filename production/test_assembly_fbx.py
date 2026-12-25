"""assembly_job FBX export: the ASCII FBX reader, the read-back comparison and the parent's file check (no Houdini)."""
import hashlib
import json
import os
import shutil
import tempfile
import unittest

import fbx_ascii
from assembly_fbx import check_report, compare_mesh, validate_export, variant_meshes
from assembly_spec import assembly_schema, validate_assembly
from file_export import deliver_exports
from input_errors import InputError

# A two-bone, one-mesh file in the layout ROP FBX writes: a skin with a cluster per bone and one blend shape channel.
FAKE = '''Objects:  {
\tGeometry: 11, "Geometry::part_tube", "Mesh" {
\t\tVertices: *9 {
\t\t\ta: 0,0,0,1,0,0,
0,1,0
\t\t} 
\t}
\tGeometry: 12, "Geometry::open", "Shape" {
\t\tIndexes: *1 {
\t\t\ta: 2
\t\t} 
\t\tVertices: *3 {
\t\t\ta: 0,0.5,0
\t\t} 
\t}
\tModel: 21, "Model::b0", "Root" {
\t}
\tModel: 22, "Model::b1", "LimbNode" {
\t}
\tModel: 23, "Model::part_tube", "Mesh" {
\t}
\tDeformer: 31, "Deformer::", "Skin" {
\t}
\tDeformer: 32, "SubDeformer::", "Cluster" {
\t\tIndexes: *2 {
\t\t\ta: 0,1
\t\t} 
\t\tWeights: *2 {
\t\t\ta: 1,0.25
\t\t} 
\t\tTransformLink: *16 {
\t\t\ta: 1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1
\t\t} 
\t}
\tDeformer: 33, "SubDeformer::", "Cluster" {
\t\tIndexes: *2 {
\t\t\ta: 1,2
\t\t} 
\t\tWeights: *2 {
\t\t\ta: 0.75,1
\t\t} 
\t\tTransformLink: *16 {
\t\t\ta: 1,0,0,0,0,1,0,0,0,0,1,0,0,1,0,1
\t\t} 
\t}
\tDeformer: 34, "Deformer::part_tube", "BlendShape" {
\t}
\tDeformer: 35, "SubDeformer::open_channel", "BlendShapeChannel" {
\t}
}
Connections:  {
\tC: "OO",22,21
\tC: "OO",11,23
\tC: "OO",31,11
\tC: "OO",32,31
\tC: "OO",33,31
\tC: "OO",21,32
\tC: "OO",22,33
\tC: "OO",34,11
\tC: "OO",35,34
\tC: "OO",12,35
}
'''

EXPECTED = {'P': [0., 0., 0., 1., 0., 0., 0., 1., 0.],
            'weights': [{'b0': 1.}, {'b0': .25, 'b1': .75}, {'b1': 1.}],
            'morphs': [('open', [0., 0., 0., 0., 0., 0., 0., .5, 0.])]}


class ReaderTests(unittest.TestCase):
    def test_reads_bones_meshes_clusters_and_channels(self):
        fbx = fbx_ascii.parse(FAKE)
        self.assertEqual(sorted(fbx_ascii.bones(fbx)), ['b0', 'b1'])
        mesh = fbx_ascii.meshes(fbx)['part_tube']
        self.assertEqual(len(mesh['vertices']), 9)
        self.assertEqual([c['bone'] for c in mesh['clusters']], ['b0', 'b1'])
        self.assertEqual(mesh['clusters'][1]['link'][13], 1.)
        self.assertEqual(mesh['channels'][0]['name'], 'open_channel')
        self.assertEqual(mesh['channels'][0]['indexes'], [2])

    def test_declared_count_is_checked(self):
        with self.assertRaisesRegex(ValueError, 'declares'):
            fbx_ascii.meshes(fbx_ascii.parse(FAKE.replace('Vertices: *9', 'Vertices: *12')))

    def test_two_meshes_with_one_name_are_refused(self):
        twice = FAKE.replace('\tDeformer: 31,', '\tModel: 24, "Model::part_tube", "Mesh" {\n\t}\n\tDeformer: 31,')
        with self.assertRaisesRegex(ValueError, 'two meshes'):
            fbx_ascii.meshes(fbx_ascii.parse(twice))


class CompareTests(unittest.TestCase):
    def mesh(self, text=FAKE):
        return fbx_ascii.meshes(fbx_ascii.parse(text))['part_tube']

    def test_matching_mesh(self):
        result = compare_mesh(self.mesh(), EXPECTED)
        self.assertEqual((result['points'], result['clusters'], result['weight_max_error']), (3, 2, 0.))
        self.assertEqual(result['morphs'][0]['dropped_points'], 0)

    def test_small_left_out_offsets_are_counted(self):
        expected = dict(EXPECTED, morphs=[('open', [0., 5e-7, 0., 0., 0., 0., 0., .5, 0.])])
        item = compare_mesh(self.mesh(), expected)['morphs'][0]
        self.assertEqual((item['dropped_points'], item['largest_dropped']), (1, 5e-7))

    def test_differences_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'weights differ'):
            compare_mesh(self.mesh(), dict(EXPECTED, weights=[{'b0': 1.}, {'b0': .5, 'b1': .5}, {'b1': 1.}]))
        with self.assertRaisesRegex(ValueError, 'blend shape open differs'):
            compare_mesh(self.mesh(), dict(EXPECTED, morphs=[('open', [0.] * 7 + [.4, 0.])]))
        with self.assertRaisesRegex(ValueError, 'largest left-out'):
            compare_mesh(self.mesh(), dict(EXPECTED, morphs=[('open', [.1] + [0.] * 6 + [.5, 0.])]))
        with self.assertRaisesRegex(ValueError, 'channels'):
            compare_mesh(self.mesh(), dict(EXPECTED, morphs=[]))
        with self.assertRaisesRegex(ValueError, 'vertices'):
            compare_mesh(self.mesh(), dict(EXPECTED, P=EXPECTED['P'][:6]))
        with self.assertRaisesRegex(ValueError, 'skinned in the FBX'):
            compare_mesh(self.mesh(), dict(EXPECTED, weights=None))


class RequestTests(unittest.TestCase):
    def request(self, export):
        return {'parts': [{'id': 'hat', 'source': {'file': 'hat.bgeo.sc', 'sha256': 'd' * 64}, 'max_points': 10}],
                'export': export}

    def test_validation(self):
        self.assertEqual(validate_assembly(self.request({'format': 'fbx'}))['export'],
                         {'formats': ['fbx'], 'split_names': False, 'joint_axes': 'bone', 'mesh_names': 'part', 'textures': 'embed'})
        both = validate_assembly(self.request({'formats': ['glb', 'fbx'], 'joint_axes': 'world'}))['export']
        self.assertEqual((both['formats'], both['joint_axes']), (['fbx', 'glb'], 'world'))
        for bad, path in (({'format': 'obj'}, 'export.format'), ({'format': 'fbx', 'split_names': 1}, 'export.split_names'),
                          ({'format': 'fbx', 'path': 'x'}, 'export'), ({'format': 'fbx', 'formats': ['glb']}, 'export'),
                          ({'formats': ['glb', 'glb']}, 'export.formats'), ({'formats': []}, 'export.formats'),
                          ({'format': 'glb', 'joint_axes': 'up'}, 'export.joint_axes'),
                          ({'format': 'fbx', 'joint_axes': 'world'}, 'export.joint_axes')):
            with self.assertRaises(InputError) as caught:
                validate_assembly(self.request(bad))
            self.assertEqual(caught.exception.path, path)
        self.assertEqual(assembly_schema()['properties']['export']['properties']['format']['enum'], ['fbx', 'glb'])

    def test_variant_meshes(self):
        variants = [{'id': 'coat', 'visible': {'body': {'mode': 'all', 'names': ['Arms']}, 'coat': {'mode': 'all', 'names': []},
                                              'tube': {'mode': 'all', 'names': []}}}]
        names = {'body': ['Arms', 'Legs'], 'coat': ['Coat'], 'tube': []}
        split = variant_meshes(variants, True, names)['variants'][0]
        self.assertEqual(split, {'id': 'coat', 'meshes': ['part_body__Legs', 'part_coat__Coat', 'part_tube']})
        whole = variant_meshes(variants, False, names)['variants'][0]
        self.assertEqual(whole['meshes'], ['part_body', 'part_coat', 'part_tube'])
        self.assertEqual(whole['not_hideable_by_mesh'], {'part_body': {'hidden_names': ['Arms']}})
        only = variant_meshes([{'id': 'v', 'visible': {'body': {'mode': 'only', 'names': ['Legs']}}}], True, names)
        self.assertEqual(only['variants'][0]['meshes'], ['part_body__Legs'])


class ParentTests(unittest.TestCase):
    def setUp(self):
        self.run = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.run)
        self.folder = os.path.join(self.run, 'artifacts', 'export')
        os.makedirs(self.folder)
        with open(os.path.join(self.folder, 'assembly.fbx'), 'wb') as handle:
            handle.write(b'fbx')

    def report(self):
        return {'export': {'checked': True, 'fbx': {'meshes': [{'vertex_max_error': 0.}]},
                           'files': {'assembly.fbx': {'bytes': 3, 'sha256': hashlib.sha256(b'fbx').hexdigest()}}}}

    def test_files_and_hashes(self):
        fbx = {'export': {'formats': ['fbx']}}
        self.assertTrue(check_report(fbx, self.report(), self.folder)['checked'])
        with self.assertRaisesRegex(ValueError, 'differ from the request'):
            check_report(dict(fbx, variants=[]), self.report(), self.folder)
        with self.assertRaisesRegex(ValueError, 'differ from the request'):
            check_report({'export': {'formats': ['fbx', 'glb']}}, self.report(), self.folder)
        with open(os.path.join(self.folder, 'assembly.fbx'), 'wb') as handle:
            handle.write(b'fbX')
        with self.assertRaisesRegex(ValueError, 'differs from the report'):
            check_report(fbx, self.report(), self.folder)
        unread = self.report()
        unread['export']['checked'] = False
        with self.assertRaisesRegex(ValueError, 'not read back'):
            check_report(fbx, unread, self.folder)

    def test_parent_reads_the_glb_again(self):
        from test_glb_io import scene
        import glb_io
        os.remove(os.path.join(self.folder, 'assembly.fbx'))
        data = glb_io.write_glb(scene())
        with open(os.path.join(self.folder, 'assembly.glb'), 'wb') as handle:
            handle.write(data)
        report = {'export': {'checked': True, 'files': {'assembly.glb': {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}},
                             'glb': {'meshes': [{'name': 'part_tube', 'position_max_error': 0.}, {'name': 'part_hat', 'position_max_error': 0.}]}}}
        glb = {'export': {'formats': ['glb']}}
        self.assertTrue(check_report(glb, report, self.folder)['checked'])
        report['export']['glb']['meshes'].pop()
        with self.assertRaisesRegex(ValueError, 'GLB meshes differ'):
            check_report(glb, report, self.folder)

    def test_delivery_copies_the_export_folder(self):
        target = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, target)
        out = deliver_exports(self.run, 'b' * 32, {'BOUNDED_MCP_EXPORT_DIR': target}, folder='export')
        self.assertEqual(os.listdir(out), ['assembly.fbx'])
        self.assertIsNone(deliver_exports(self.run, 'c' * 32, {}, folder='export'))




class MorphNormalsOptionTests(unittest.TestCase):
    def test_morph_normals_option(self):
        self.assertNotIn('morph_normals', validate_export({'format': 'glb'}))
        self.assertTrue(validate_export({'format': 'glb', 'morph_normals': True})['morph_normals'])
        self.assertFalse(validate_export({'formats': ['fbx', 'glb'], 'morph_normals': False})['morph_normals'])
        self.assertFalse(validate_export({'format': 'fbx', 'morph_normals': False})['morph_normals'])
        for value in ({'format': 'glb', 'morph_normals': 1}, {'format': 'glb', 'morph_normals': 'yes'},
                      {'format': 'fbx', 'morph_normals': True}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_export(value)
        self.assertIn('morph_normals', assembly_schema()['properties']['export']['properties'])
        given = validate_export({'format': 'glb', 'morph_normals': {'cusp_angle': 25}})['morph_normals']
        self.assertEqual(given, {'add_normals_to': 'vertices', 'cusp_angle': 25., 'weighting': 'angle'})
        self.assertEqual(validate_export({'format': 'glb', 'morph_normals': {'add_normals_to': 'points', 'weighting': 'area'}})['morph_normals'],
                         {'add_normals_to': 'points', 'cusp_angle': 60., 'weighting': 'area'})
        for bad in ({'add_normals_to': 'edges'}, {'cusp_angle': 181}, {'cusp_angle': True}, {'cusp_angle': 'x'},
                    {'weighting': 'max'}, {'type': 'vertices'}, []):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_export({'format': 'glb', 'morph_normals': bad})
        with self.assertRaises(ValueError):
            validate_export({'format': 'fbx', 'morph_normals': {'cusp_angle': 25}})

if __name__ == '__main__':
    unittest.main()
