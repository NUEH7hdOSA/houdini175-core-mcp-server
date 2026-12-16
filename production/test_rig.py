import hashlib
import json
import os
import shutil
import tempfile
import unittest

from production_adapter import input_schema
from rig_build import _compare_weights, _driver_controls, _skin_controls, fbx_mesh_order, skin_objects, verified_rig
from schema import validate_sop_request


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


BASE = {'nodes': [N('body', 'tube'), N('v', 'vdb_from_mesh'), N('m', 'vdb_to_mesh')],
        'connections': [{'src': 'body', 'dst': 'v', 'input': 0}, {'src': 'v', 'dst': 'm', 'input': 0}], 'output': 'm'}
BONES = [{'id': 'root', 'head': [0, 0, 0], 'tail': [0, .5, 0]},
         {'id': 'tip', 'parent': 'root', 'head': [0, .5, 0], 'tail': [0, 1, 0]}]


def job(**rig):
    return dict(BASE, rig=dict({'bones': BONES, 'skin': {'node': 'body'}}, **rig))


class RigValidationTests(unittest.TestCase):
    def test_defaults_and_controls(self):
        rig = validate_sop_request(job())[0]['rig']
        self.assertEqual(rig['name'], 'rig')
        self.assertEqual(rig['bones'][1], {'id': 'tip', 'parent': 'root', 'head': [0., .5, 0.], 'tail': [0., 1., 0.]})
        self.assertEqual(rig['skin'], {'parts': [{'node': 'body', 'bones': ['root', 'tip']}],
                                       'max_influences': 2, 'dropoff': 1.})
        (merge, capture), = _skin_controls(rig)
        capture = dict(capture)
        self.assertEqual((capture['rootpath'], capture['extraregions'], capture['maxinfluences']),
                         ('', '/obj/job_rig/root/cregion /obj/job_rig/tip/cregion', 2))
        self.assertEqual(dict(merge)['objpath1'], '/obj/job_geometry/body')

    def test_parts_limit_bones(self):
        skin = {'parts': [{'node': 'body', 'bones': ['root']}, {'node': 'm', 'bones': ['tip', 'root']}],
                'max_influences': 1}
        rig = validate_sop_request(job(skin=skin))[0]['rig']
        self.assertEqual([p['bones'] for p in rig['skin']['parts']], [['root'], ['tip', 'root']])
        controls = _skin_controls(rig)
        self.assertEqual(dict(controls[0][1])['extraregions'], '/obj/job_rig/root/cregion')
        self.assertEqual(dict(controls[1][0])['objpath1'], '/obj/job_geometry/m')
        driver = dict(_driver_controls(rig))
        self.assertEqual((driver['startnode'], driver['sopoutput'], driver['prerender']),
                         ('/obj/job_rig', '$HIP/rig/rig.fbx', ''))

    def test_refusals(self):
        root, tip = BONES
        bad = [dict(bones=[]), dict(bones=[root] * 65), dict(bones=[dict(root, parent='tip'), tip]),
               dict(bones=[root, dict(tip, parent='')]), dict(bones=[root, dict(tip, parent='ghost')]),
               dict(bones=[tip, root]), dict(bones=[root, dict(tip, id='root')]),
               dict(bones=[dict(root, tail=[0, 0, 0])]), dict(bones=[dict(root, head=[0, 0, 51])]),
               dict(bones=[dict(root, head=[0, 0])]), dict(bones=[dict(root, id='Root')]),
               dict(bones=[dict(root, path='/obj')]), dict(skin={'node': 'ghost'}), dict(skin={'node': 'v'}),
               dict(skin={'node': 'body', 'max_influences': 5}), dict(skin={'node': 'body', 'dropoff': 0}),
               dict(skin={'node': 'body', 'method': 'biharmonic'}),
               dict(skin={'node': 'body', 'parts': [{'node': 'm', 'bones': ['tip']}]}), dict(skin={'parts': []}),
               dict(skin={'parts': [{'node': 'm', 'bones': []}]}), dict(skin={'parts': [{'node': 'm', 'bones': ['ghost']}]}),
               dict(skin={'parts': [{'node': 'm', 'bones': ['tip', 'tip']}]}), dict(skin={'parts': [{'node': 'v', 'bones': ['tip']}]}),
               dict(skin={'parts': [{'node': 'm', 'bones': ['tip']}, {'node': 'm', 'bones': ['root']}]}),
               dict(skin={'parts': [{'node': 'm'}]}), dict(skin={'parts': [{'node': 'm', 'bones': ['tip']}] * 17}), dict(name='../x'), dict(extra=1)]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_sop_request(job(**change))
        with self.assertRaises(ValueError):
            validate_sop_request(dict(BASE, rig={'bones': BONES}))

    def test_one_mesh_per_part(self):
        skin = {'parts': [{'node': 'body', 'bones': ['root']}, {'node': 'm', 'bones': ['tip']}], 'meshes': 'parts'}
        rig = validate_sop_request(job(skin=skin))[0]['rig']
        self.assertEqual(rig['skin']['meshes'], 'parts')
        self.assertEqual(skin_objects(rig), [('body', [0]), ('m', [1])])
        one = validate_sop_request(job(skin=dict(skin, meshes='one')))[0]['rig']
        self.assertNotIn('meshes', one['skin'])
        self.assertEqual(skin_objects(one), [('skin', [0, 1])])
        self.assertEqual(skin_objects(validate_sop_request(job())[0]['rig']), [('skin', [0])])

    def test_one_mesh_per_part_refusals(self):
        parts = [{'node': 'body', 'bones': ['root']}]
        for skin in ({'parts': parts, 'meshes': 'names'}, {'parts': parts, 'meshes': 1}):
            with self.subTest(skin=skin), self.assertRaises(ValueError):
                validate_sop_request(job(skin=skin))
        clash = dict(BASE, nodes=[N('root', 'tube'), N('v', 'vdb_from_mesh'), N('m', 'vdb_to_mesh')],
                     connections=[{'src': 'root', 'dst': 'v', 'input': 0}, {'src': 'v', 'dst': 'm', 'input': 0}],
                     rig={'bones': BONES, 'skin': {'parts': [{'node': 'root', 'bones': ['root']}], 'meshes': 'parts'}})
        with self.assertRaisesRegex(ValueError, 'share a name with a bone'):
            validate_sop_request(clash)

    def test_fbx_mesh_order(self):
        self.assertEqual(fbx_mesh_order(['m', 'body'], ['body', 'm']), [1, 0])
        self.assertEqual(fbx_mesh_order(['skin'], ['skin']), [0])
        for found in (['body'], ['body', 'm', 'x'], ['skin']):
            with self.subTest(found=found), self.assertRaises(ValueError):
                fbx_mesh_order(found, ['body', 'm'])

    def test_schema(self):
        self.assertIn('rig', input_schema()['properties'])

    def test_weight_comparison(self):
        same = [{'root': .25, 'tip': .75}]
        self.assertEqual(_compare_weights(same, same), 0.)
        with self.assertRaises(ValueError):
            _compare_weights([{'root': 1.}], same)
        with self.assertRaises(ValueError):
            _compare_weights(same * 2, same)


class RigParentTests(unittest.TestCase):
    def setUp(self):
        self.job = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.job, 'artifacts', 'rig'))
        self.data = b'Kaydara FBX Binary  \x00'
        with open(os.path.join(self.job, 'artifacts', 'rig', 'rig.fbx'), 'wb') as handle:
            handle.write(self.data)
        self.report = {'rig': {'file': 'rig/rig.fbx', 'bytes': len(self.data),
                               'sha256': hashlib.sha256(self.data).hexdigest()}}

    def tearDown(self):
        shutil.rmtree(self.job)

    def test_accepts_matching_evidence(self):
        self.assertEqual(verified_rig(self.job, json.dumps(job()), self.report), self.report['rig'])

    def test_refuses_mismatches(self):
        request = json.dumps(job())
        with self.assertRaises(ValueError):
            verified_rig(self.job, request, {'rig': dict(self.report['rig'], sha256='0' * 64)})
        with self.assertRaises(ValueError):
            verified_rig(self.job, json.dumps(job(name='other')), self.report)
        with self.assertRaises(ValueError):
            verified_rig(self.job, json.dumps(BASE), self.report)
        open(os.path.join(self.job, 'artifacts', 'rig', 'extra.fbx'), 'wb').close()
        with self.assertRaises(ValueError):
            verified_rig(self.job, request, self.report)


if __name__ == '__main__':
    unittest.main()
