import unittest,os
from unittest import mock
from worker_boundary import validate_working_directory
class Tests(unittest.TestCase):
 def test_wrong_directory_rejected_without_filesystem_checks(self):
  base=os.path.abspath(os.path.dirname(__file__))
  with mock.patch('worker_boundary.check_path') as check:
   for cwd in (base,os.path.join(base,'elsewhere','a'*32),os.path.join(base,'runs','not-a-job')):
    with self.assertRaises(ValueError):validate_working_directory(base,cwd)
   check.assert_not_called()

class WorkerEnvironmentTests(unittest.TestCase):
    def test_bundled_bin_precedes_parent_path_only_for_worker(self):
        import pathlib
        import job_runner
        from job_runner import worker_environment
        HFS = pathlib.Path('installation').resolve()   # without the drive letter's colon on other systems
        fixed = mock.patch.object(job_runner, 'HFS', HFS)
        fixed.start()
        self.addCleanup(fixed.stop)
        run = pathlib.Path('job')
        client = 'client tools'
        for existing in ('', client, str(HFS / 'bin') + os.pathsep + client):
            with self.subTest(existing=existing), mock.patch.dict(os.environ, {'PATH': existing}):
                child = worker_environment(run)
                self.assertEqual(child['PATH'].split(os.pathsep)[0], str(HFS / 'bin'))
                self.assertEqual(child['PATH'].split(os.pathsep).count(str(HFS / 'bin')), 1)
                if existing:
                    self.assertEqual(child['PATH'].split(os.pathsep)[-1], client)
                self.assertEqual(child['HOUDINI_TEMP_DIR'], str(run / 'temp'))
                self.assertEqual(child['HOUDINI_SCRIPT_LICENSE'], 'hescape')
                self.assertEqual(os.environ['PATH'], existing)

    def test_opencl_device_comes_only_from_the_server_setting(self):
        import pathlib
        from job_runner import OCL_DEVICE_ENV, ocl_device_type, worker_environment
        for value, expected in (('', 'CPU'), ('cpu', 'CPU'), (' GPU ', 'GPU')):
            with self.subTest(value=value), mock.patch.dict(os.environ, {OCL_DEVICE_ENV: value, 'HOUDINI_OCL_DEVICETYPE': 'X'}):
                self.assertEqual(worker_environment(pathlib.Path('job'))['HOUDINI_OCL_DEVICETYPE'], expected)
        self.assertEqual(ocl_device_type({}), 'CPU')
        for value in ('ACCELERATOR', 'gpu1'):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                ocl_device_type({OCL_DEVICE_ENV: value})

if __name__=='__main__':unittest.main()


@unittest.skipUnless(os.name == 'nt', 'measures Windows paths')
class WorkerPathLengthTests(unittest.TestCase):
    def test_full_path_or_shortened_base_keeps_full_job_id(self):
        from pathlib import Path
        from windows_worker import worker_base_path, utf16_length
        job_id = 'a' * 32
        base = Path('C:/') / ('x' * 218)
        self.assertEqual(utf16_length(base / 'runs' / job_id), 259)
        short = Path('C:/BASE~1')
        with mock.patch('windows_worker.short_directory', return_value=short) as lookup:
            self.assertEqual(worker_base_path(base, job_id), short)
            lookup.assert_called_once_with(base)
        normal = Path('C:/') / ('x' * 217)
        with mock.patch('windows_worker.short_directory', side_effect=AssertionError):
            self.assertEqual(worker_base_path(normal, job_id), normal)

    def test_unusable_short_form_stops_before_job_creation(self):
        from pathlib import Path
        from windows_worker import WorkerDirectoryTooLong, worker_base_path
        base = Path('C:/') / ('x' * 230)
        with mock.patch('windows_worker.short_directory', return_value=base):
            with self.assertRaises(WorkerDirectoryTooLong):
                worker_base_path(base, '0' * 32)
        with mock.patch('windows_worker.short_directory', side_effect=OSError('lookup failed')):
            with self.assertRaises(WorkerDirectoryTooLong):
                worker_base_path(base, '0' * 32)

    def test_windows_length_counts_utf16_code_units(self):
        from windows_worker import utf16_length
        self.assertEqual(utf16_length('A\U0001f6d2B'), 4)

@unittest.skipUnless(os.name == 'nt', 'measures Windows paths')
class WorkerDirectoryEncodingTests(unittest.TestCase):
    def test_uses_verified_alias_for_unrepresentable_script_path(self):
        from pathlib import Path
        from windows_worker import worker_base_path
        base, alias = Path('C:/wide-root'), Path('C:/ROOT~1')
        with mock.patch('windows_worker.worker_path_encodable', side_effect=[False, True]), mock.patch(
                'windows_worker.short_directory', return_value=alias) as lookup:
            self.assertEqual(worker_base_path(base, 'a' * 32), alias)
            lookup.assert_called_once_with(base)

    def test_missing_or_unencodable_alias_stops_before_job_creation(self):
        from pathlib import Path
        from windows_worker import WorkerDirectoryEncodingError, worker_base_path
        base = Path('C:/wide-root')
        for options in ({'side_effect': OSError('missing')}, {'return_value': base}):
            with self.subTest(options=options), mock.patch('windows_worker.worker_path_encodable', return_value=False), mock.patch(
                    'windows_worker.short_directory', **options):
                with self.assertRaises(WorkerDirectoryEncodingError):
                    worker_base_path(base, 'b' * 32)

    def test_unicode_ancestors_are_checked_including_dbcs_trailing_backslash(self):
        import pathlib
        from file_security import check_path, SecurityError
        root = pathlib.Path('C:/') / '\u8868'
        leaf = root / 'runs'
        try:
            root_bytes, leaf_bytes = (str(p).encode('mbcs') for p in (root, leaf))
        except UnicodeError:
            self.skipTest('test character is not encodable in the local Windows code page')
        if root_bytes.decode('mbcs') != str(root):
            self.skipTest('test character has no exact code page round trip')
        with mock.patch('file_security.is_reparse', side_effect=lambda p: p == str(root)) as inspect:
            with self.assertRaises(SecurityError):
                check_path(root_bytes, leaf_bytes)
            self.assertEqual(inspect.call_args_list, [mock.call(str(leaf)), mock.call(str(root))])

    def test_houdini_separator_must_not_occur_inside_a_component(self):
        from pathlib import Path
        from windows_worker import worker_path_encodable
        panel = '\u8868'
        if panel.encode('mbcs', 'replace') != bytes.fromhex('955c'):
            self.skipTest('CP932 double-byte separator case')
        self.assertFalse(worker_path_encodable(Path('C:/') / panel / 'runs'))
        self.assertFalse(worker_path_encodable(Path('C:/') / '\u5c0f\u6728\u6a4b' / 'runs'))
        self.assertTrue(worker_path_encodable(Path('C:/') / 'D424~1' / 'runs'))

class ObjExceptionStatusTests(unittest.TestCase):
    def test_recorded_exception_and_process_outcome_are_independent(self):
        from worker_boundary import OBJ_BEFORE, OBJ_PYTHON_ERROR, obj_exception_status
        record = {'checkpoint': OBJ_PYTHON_ERROR}
        self.assertEqual(obj_exception_status(record, OBJ_PYTHON_ERROR, 'markers', 'unavailable'), 'matches_checkpoint')
        self.assertEqual(obj_exception_status(record, OBJ_BEFORE, 'markers', 'unavailable'), 'receipt_only')
        self.assertEqual(obj_exception_status(record, None, '', 'unavailable'), 'receipt_only')
        self.assertEqual(obj_exception_status(None, OBJ_BEFORE, 'markers', 'unavailable'), 'absent')

    def test_mismatched_or_malformed_observations_stay_separate(self):
        from worker_boundary import OBJ_RAISED, OBJ_PYTHON_ERROR, OBJ_RETURNED, obj_exception_status
        record = {'checkpoint': OBJ_PYTHON_ERROR}
        self.assertEqual(obj_exception_status(record, OBJ_RETURNED, 'markers', 'unavailable'), 'conflicting_return')
        self.assertEqual(obj_exception_status(record, OBJ_RAISED, 'markers', 'unavailable'), 'different_exception')
        self.assertEqual(obj_exception_status(record, None, 'broken', 'unavailable'), 'invalid_markers')
        for status in ('recorded','matched_mesh_only'):
            self.assertEqual(obj_exception_status(record, None, '', status), 'conflicting_return')
