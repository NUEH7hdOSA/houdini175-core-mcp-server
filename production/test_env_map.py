import os
import shutil
import tempfile
import unittest

import file_io
from render_spec import map_import, render_controls, render_schema, validate_render
from schema import validate_sop_request


def job(render):
    return {'nodes': [{'id': 'b', 'type': 'box', 'params': {}}], 'connections': [], 'output': 'b', 'render': render}


def env_controls(render):
    return dict((name, value) for key, name, _, value in render_controls(render) if key == 'environment')


class EnvironmentMapTests(unittest.TestCase):
    def test_default_is_a_plain_environment(self):
        controls = env_controls(validate_render({}))
        self.assertEqual(controls['env_map'], '')
        self.assertEqual(controls['light_contribprimary'], 0)
        self.assertEqual(controls['r'], [0., 0., 0.])

    def test_stock_hdri_reads_from_houdini_and_is_not_an_import(self):
        render = validate_render({'environment': 1, 'environment_map': 'kiara_noon', 'environment_rotate': 45,
                                  'environment_background': 1})
        controls = env_controls(render)
        self.assertEqual(controls['env_map'], '$HFS/houdini/pic/hdri/HDRIHaven_kiara_5_noon_2k.rat')
        self.assertEqual(controls['r'], [0., 45., 0.])
        self.assertEqual(controls['light_contribprimary'], 1)
        self.assertIsNone(map_import(render))
        graph, _ = validate_sop_request(job({'environment': 1, 'environment_map': 'kiara_noon'}))
        self.assertNotIn('imports', graph)

    def test_import_folder_image_joins_the_job_imports(self):
        graph, _ = validate_sop_request(job({'environment': 1, 'environment_map': 'Studio 2.HDR'}))
        self.assertEqual(graph['imports'], ['Studio 2.HDR'])
        self.assertEqual(env_controls(graph['render'])['env_map'], '$HIP/imports/Studio 2.HDR')

    def test_refusals(self):
        for value in ({'environment_map': 'kiara_noon', 'environment': 0}, {'environment_background': 1, 'environment': 0},
                      {'environment_map': '../x.hdr'}, {'environment_map': 'a/b.hdr'}, {'environment_map': 'C:x.hdr'},
                      {'environment_map': '$HFS/x.hdr'}, {'environment_map': 'x.obj'}, {'environment_map': 'job_x.hdr'},
                      {'environment_map': 3}, {'environment_rotate': 400}, {'environment_background': 2},
                      {'environment_background': True}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_render(value)

    def test_image_cannot_be_read_as_geometry(self):
        with self.assertRaises(ValueError):
            validate_sop_request({'nodes': [{'id': 'f', 'type': 'file_import', 'params': {'file': 'sky.hdr', 'max_points': 10}}],
                                  'connections': [], 'output': 'f'})

    def test_schema_describes_the_stock_names(self):
        prop = render_schema()['properties']['environment_map']
        self.assertEqual(prop['type'], 'string')
        self.assertIn('kiara_noon', prop['description'])


class ImportListingTests(unittest.TestCase):
    def test_images_are_listed_for_the_environment_map(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for name in ('sky.hdr', 'mesh.obj', 'notes.txt'):
            with open(os.path.join(folder, name), 'wb') as out:
                out.write(b'x')
        old = os.environ.get(file_io.IMPORT_DIR_ENV)
        os.environ[file_io.IMPORT_DIR_ENV] = folder
        try:
            listing = dict((f['file'], f['node']) for f in file_io.import_listing()['import_files'])
        finally:
            if old is None:
                del os.environ[file_io.IMPORT_DIR_ENV]
            else:
                os.environ[file_io.IMPORT_DIR_ENV] = old
        self.assertEqual(listing, {'sky.hdr': 'render.environment_map', 'mesh.obj': 'file_import'})


if __name__ == '__main__':
    unittest.main()
