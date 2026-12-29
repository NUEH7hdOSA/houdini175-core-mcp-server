"""The guide in initialize, the tool descriptions and the schemas name every feature the validators accept (no Houdini)."""
import json
import os
import re
import unittest

from code_revision import features
from production_adapter import GUIDE, startup_instructions, tools

CATALOG = dict((t['name'], t) for t in tools())


def schema_at(schema, *path):
    """The schema of a nested property: path items are property names; '[]' steps into array items."""
    for step in path:
        schema = schema['items'] if step == '[]' else schema['properties'][step]
    return schema


class ToolGuideTests(unittest.TestCase):
    def test_guide_names_only_tools_that_exist(self):
        named = set(re.findall(r'\b([a-z][a-z0-9]*(?:_[a-z0-9]+)*_(?:job|estimate|files|status|result))\b', GUIDE))
        self.assertTrue(named)
        self.assertEqual(named - set(CATALOG), set())
        for tool in ('server_status', 'job_result', 'sop_graph_estimate', 'sop_graph_job', 'assembly_estimate',
                     'assembly_job', 'list_import_files', 'list_hip_files', 'hip_inspect_job', 'hip_edit_job',
                     'hda_library_job'):
            self.assertIn(tool, GUIDE)
        self.assertIn(GUIDE, startup_instructions(True))

    def test_assembly_schema_and_description_name_every_accepted_key(self):
        assembly = CATALOG['assembly_job']
        schema = assembly['inputSchema']
        places = {'assembly_job': (), 'assembly_job.parts': ('parts', '[]'), 'assembly_job.export': ('export',),
                  'assembly_job.rig.chain_weights': ('rig', 'chain_weights', '[]')}
        for feature, path in places.items():
            properties = schema_at(schema, *path)['properties']
            for key in features()[feature]:
                self.assertIn(key, properties, '%s.%s is accepted but not in the schema' % (feature, key))
                if feature != 'assembly_job':
                    self.assertIn(key, assembly['description'], '%s.%s is not described' % (feature, key))
        self.assertIn('add_chains', schema_at(schema, 'rig')['properties'])

    def test_rig_skin_schema_names_every_accepted_key(self):
        properties = schema_at(CATALOG['sop_graph_job']['inputSchema'], 'rig', 'skin')['properties']
        for key in features()['sop_graph_job.rig.skin']:
            self.assertIn(key, properties, 'rig.skin.%s is accepted but not in the schema' % key)

    def test_simulation_options_are_described(self):
        text = CATALOG['sop_graph_job']['description']
        for kind, keys in features()['sop_graph_job.simulations'].items():
            self.assertIn(kind, text)
        for key in ('pin_group', 'keep_attributes', 'self_collisions', 'attach_group', 'stitch_group', 'stitch_target',
                    'stitch_rest_scale', 'drape', 'subdivide', 'smooth', 'thicken'):
            self.assertIn(key, text)

    def test_estimates_take_the_same_arguments_as_their_jobs(self):
        for job, estimate in (('sop_graph_job', 'sop_graph_estimate'), ('assembly_job', 'assembly_estimate')):
            self.assertEqual(json.dumps(CATALOG[job]['inputSchema'], sort_keys=True),
                             json.dumps(CATALOG[estimate]['inputSchema'], sort_keys=True))


if __name__ == '__main__':
    unittest.main()


class EstimateNamesTests(unittest.TestCase):
    """assembly_estimate refuses names, groups and bones a .glb part cannot meet, before any worker."""

    def setUp(self):
        import hashlib, shutil, tempfile
        import glb_io
        from test_skinned_files import plain_scene
        self.runs, self.imports = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)
        self.addCleanup(shutil.rmtree, self.imports)
        data = glb_io.write_glb(plain_scene())
        with open(os.path.join(self.imports, 'arm.glb'), 'wb') as handle:
            handle.write(data)
        self.source = {'file': 'arm.glb', 'sha256': hashlib.sha256(data).hexdigest()}

    def run_estimate(self, rig=None, export=None, **part):
        from assembly_spec import estimate, resolve_sources, validate_assembly
        request = {'parts': [dict({'id': 'arm', 'source': self.source, 'max_points': 100, 'skin': True}, **part)],
                   'rig': dict({'skeleton': self.source}, **(rig or {}))}
        if export:
            request['export'] = export
        spec = validate_assembly(request)
        return estimate(spec, resolve_sources(spec, self.runs, self.imports))

    def refused(self, **kw):
        from input_errors import InputError
        with self.assertRaises(InputError) as caught:
            self.run_estimate(**kw)
        return caught.exception

    def test_selectors_are_checked_against_the_meshes(self):
        chains = {'add_chains': [{'parent': 'b1', 'bones': [{'name': 'c1', 'head': [1., 1., 0.], 'tail': [1., .5, 0.]}]}]}
        self.assertTrue(self.run_estimate(rig=dict(chains, chain_weights=[{'part': 'arm', 'names': ['part_tube']}]))['valid'])
        error = self.refused(rig=dict(chains, chain_weights=[{'part': 'arm', 'group': 'tip'}]))
        self.assertEqual(error.path, 'rig.chain_weights[0].group')
        self.assertIn('part_tube', str(error))
        self.assertEqual(self.refused(rig=dict(chains, chain_weights=[{'part': 'arm', 'names': ['forearm']}])).path,
                         'rig.chain_weights[0].names')
        self.assertEqual(self.refused(names=['part_hat']).path, 'parts[0].names')
        self.assertEqual(self.refused(groups=['tip']).path, 'parts[0].groups')

    def test_collider_and_pose_bones_are_checked(self):
        collider = {'bone': 'nobone', 'shape': 'sphere', 'radius': .1, 'center': [0., 0., 0.]}
        error = self.refused(export={'format': 'glb', 'colliders': [collider]})
        self.assertEqual(error.path, 'export.colliders[0].bone')
        self.assertIn('b0, b1', str(error))
        value = self.run_estimate(export={'format': 'glb', 'colliders': [dict(collider, bone='b1')]})
        self.assertEqual(value['export']['colliders'][0]['bone'], 'b1')
