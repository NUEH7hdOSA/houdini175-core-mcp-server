import os
import shutil
import tempfile
import unittest

import file_io
from file_io import check_imports_exist, import_controls, import_listing
from production_adapter import input_schema
from schema import validate_sop_request


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def job(node):
    return {'nodes': [node], 'connections': [], 'output': node['id']}


class ImportValidationTests(unittest.TestCase):
    def test_nodes_and_controls(self):
        graph, _ = validate_sop_request(job(N('f', 'file_import', file='torus.obj', max_points=300)))
        self.assertEqual(graph['imports'], ['torus.obj'])
        self.assertEqual(graph['projected_points'], 300)
        self.assertEqual(import_controls(graph['nodes'][0]), [('filemode', 'menu', 'read'), ('file', 'text', '$HIP/imports/torus.obj')])
        graph, _ = validate_sop_request(job(N('a', 'alembic_import', file='Shot 01.abc', frame=12)))
        self.assertEqual(dict((k, v) for k, _, v in import_controls(graph['nodes'][0]))['frame'], 12.)
        graph, _ = validate_sop_request(job(N('f', 'file_import', file='Rig 2.FBX')))
        self.assertEqual(graph['imports'], ['Rig 2.FBX'])

    def test_refusals(self):
        for node in (N('f', 'file_import', file='../x.obj'), N('f', 'file_import', file='a/b.obj'), N('f', 'file_import', file='C:x.obj'),
                     N('f', 'file_import', file='$HOME.obj'), N('f', 'file_import', file='`x`.obj'), N('f', 'file_import', file='a.abc'),
                     N('f', 'alembic_import', file='a.fbx'), N('f', 'alembic_import', file='a.obj'), N('f', 'file_import', file=''),
                     N('f', 'alembic_import', file='a.abc', frame=0), N('f', 'file_import', file='a..obj')):
            with self.subTest(node=node), self.assertRaises(ValueError):
                validate_sop_request(job(node))

    def test_schema(self):
        self.assertIn('file_import', str(input_schema()))


class ImportFolderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        for name in ('a.obj', 'b.abc', 'notes.txt', 'bad name!.obj'):
            with open(os.path.join(self.folder, name), 'wb') as handle:
                handle.write(b'x' * 10)
        os.mkdir(os.path.join(self.folder, 'sub.obj'))
        os.environ[file_io.IMPORT_DIR_ENV] = self.folder

    def tearDown(self):
        os.environ.pop(file_io.IMPORT_DIR_ENV, None)
        shutil.rmtree(self.folder)

    def test_listing_only_shows_readable_plain_files(self):
        files = import_listing()['import_files']
        self.assertEqual([(f['file'], f['node']) for f in files], [('a.obj', 'file_import'), ('b.abc', 'alembic_import')])
        import hashlib
        self.assertEqual(files[0]['sha256'], hashlib.sha256(b'x' * 10).hexdigest())

    def test_existence_is_checked_before_the_worker(self):
        check_imports_exist({'imports': ['a.obj']})
        with self.assertRaises(ValueError):
            check_imports_exist({'imports': ['missing.obj']})

    def test_unconfigured(self):
        os.environ.pop(file_io.IMPORT_DIR_ENV)
        with self.assertRaises(ValueError):
            import_listing()


if __name__ == '__main__':
    unittest.main()
