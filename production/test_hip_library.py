import os
import shutil
import tempfile
import unittest

import hip_library
from hip_library import approve_hip, cpio_entries, scan_hip, validate_inspect
from vex_approval import VexNotApproved

START = (b"fplayback -i on -r off -f 1 -e on -h on -t on -a on -k on -s 1\ntcur 0\nfps 24\ntset 0 10\nfrange 1 240\n"
         b"unitlength 1\nunitmass 1\nprompt '`strcat(oppwf(), \" -> \")`'\n")
VARIABLES = b"set -g HIP = 'C:/hips'\nset -g HIPNAME = 'plain'\nset -g _HIP_SAVEVERSION = '17.5.460'\n"
ALIASES = b"alias cd 'opcf'\nalias ls 'opls'\n"


def entry(name, data):
    name = name.encode('latin-1') + b'\x00'
    header = b'070707' + b'0' * 53 + ('%06o' % len(name)).encode() + ('%011o' % len(data)).encode()
    return header + name + data


def hip(*extra, **replace):
    sections = [('.start', START), ('.variables', VARIABLES), ('.aliases', ALIASES), ('.takeconfig', b'takename -g take\n'),
                ('.hou.session', b''), ('.OPlibraries', b''), ('.OPpreferences', b''),
                ('.OPfallbacks', b'Sop/mountain::2.0 otls/OPlibSop.hda\n'), ('.OPdummydefs', b'')]
    sections += [('expression.func', b'# 0 bytes\n'), ('obj/rock.init', b'type = geo\nmatchesdef = 0\n'),
                 ('obj/rock/noise.parm', b'{\nheight\t[ 0\tlocks=0 ]\t(\t1\t)\n}\n')]
    sections = [(n, replace.get(n.strip('.').replace('.', '_'), d)) for n, d in sections] + list(extra)
    return b''.join(entry(n, d) for n, d in sections) + entry('TRAILER!!!', b'')


class ScanTests(unittest.TestCase):
    def test_plain_file_is_clean(self):
        self.assertEqual(scan_hip(hip()), [])
        self.assertEqual(cpio_entries(hip())[-1][0], 'TRAILER!!!')

    def test_each_risk_is_reported(self):
        cases = [
            (hip(hou_session=b'print("hi")\n'), 'session_module'),
            (hip(start=START + b'unix echo hi\n'), 'startup_commands'),
            (hip(variables=VARIABLES + b"set -g X = '`system(\"echo\")`'\n"), 'startup_commands'),
            (hip(aliases=ALIASES + b"alias ls 'unix echo'\n"), 'hscript_aliases'),
            (hip(takeconfig=b'takename -g take\nopparm /obj x 1\n'), 'take_commands'),
            (hip(OPlibraries=b'C:/elsewhere/tools.hda\n'), 'asset_libraries'),
            (hip(OPfallbacks=b'Sop/thing D:/assets/thing.hda\n'), 'asset_libraries'),
            (hip(('.defotl', b'INDX...')), 'embedded_assets'),
            (hip(expression_func=b'float f() { return 1; }\n'), 'custom_functions'),
            (hip(('obj/rock/py.init', b'type = python\n')), 'python_node'),
            (hip(('out/sh.init', b'type = shell\n')), 'command_node'),
            (hip(('obj/rock/noise.chn', b'expr = hou.frame() language = python }')), 'python_expression'),
            (hip(('obj/rock/noise.chn', b'expr = "system(\\"echo hi\\")" }')), 'command_functions'),
            (hip(('obj/rock/a.parm', b'file\t[ 0 ]\t(\t"`run(\\"x\\")`"\t)\n')), 'command_functions'),
            (hip(('.extra', b'x')), 'unknown_section'),
            (hip(OPdummydefs=b'\x00\x00\x00\x0aSop/custom\x00'), 'asset_definitions'),
        ]
        for data, reason in cases:
            self.assertIn(reason, scan_hip(data), reason)

    def test_stored_fallback_definitions_are_fine(self):
        self.assertEqual(scan_hip(hip(OPdummydefs=b'\x00\x00\x00\x12Sop/mountain::2.0\x00')), [])

    def test_plain_strings_are_not_commands(self):
        self.assertEqual(scan_hip(hip(('obj/rock/a.parm', b'label\t[ 0 ]\t(\t"run fast"\t)\n'))), [])

    def test_malformed_archives_are_refused(self):
        for data in (b'', b'not a hip', hip()[:100], b'\x1f\x8b' + hip()):
            with self.assertRaises(ValueError):
                scan_hip(data)


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.saved = os.environ.get(hip_library.HIP_DIR_ENV)
        os.environ[hip_library.HIP_DIR_ENV] = self.folder
        for name, data in (('plain.hip', hip()), ('risky.hip', hip(hou_session=b'x=1\n')), ('notes.txt', b'x')):
            with open(os.path.join(self.folder, name), 'wb') as handle:
                handle.write(data)

    def tearDown(self):
        shutil.rmtree(self.folder)
        if self.saved is None:
            del os.environ[hip_library.HIP_DIR_ENV]
        else:
            os.environ[hip_library.HIP_DIR_ENV] = self.saved

    def test_listing(self):
        files = hip_library.hip_listing()['hip_files']
        self.assertEqual([f['file'] for f in files], ['plain.hip', 'risky.hip'])
        self.assertFalse(files[0]['needs_approval'])
        self.assertEqual(files[1]['reasons'], ['session_module'])

    def test_names_must_be_plain_files_in_the_folder(self):
        for name in ('../plain.hip', 'missing.hip', 'notes.txt', '', 5, 'sub/plain.hip', 'x:' + 'plain.hip'):
            with self.assertRaises((ValueError, TypeError)):
                hip_library.hip_path(name)
        for args in ({}, {'file': 'plain.hip', 'x': 1}, {'file': '..' + chr(92) + 'plain.hip'}, {'file': 'a.hipnc'}):
            with self.assertRaises(ValueError):
                validate_inspect(args)
        self.assertEqual(validate_inspect({'file': 'plain.hip'}), {'file': 'plain.hip'})

    def test_clean_file_needs_no_approval(self):
        self.assertIsNone(approve_hip({'file': 'plain.hip'}, False, False, None))

    def test_risky_file_approval(self):
        with self.assertRaises(VexNotApproved):
            approve_hip({'file': 'risky.hip'}, False, False, None)
        record = approve_hip({'file': 'risky.hip'}, True, False, None)
        self.assertEqual(record['mode'], 'auto_approved_by_server_setting')
        asked = []

        def accept(method, params):
            asked.append(params)
            return {'result': {'action': 'accept', 'content': {'approve': True}}}
        record = approve_hip({'file': 'risky.hip'}, False, True, accept)
        self.assertEqual(record['mode'], 'approved_by_user')
        self.assertIn('risky.hip', asked[0]['message'])
        self.assertIn('session_module', asked[0]['message'])
        with self.assertRaises(VexNotApproved):
            approve_hip({'file': 'risky.hip'}, False, True, lambda m, p: {'result': {'action': 'decline'}})

    def test_worker_copy_needs_the_approved_hash(self):
        run = tempfile.mkdtemp()
        try:
            with self.assertRaises(ValueError):
                hip_library.copy_checked(run, {'file': 'risky.hip', 'approved_sha256': None})
            shutil.rmtree(os.path.join(run, 'hip'))
            digest = approve_hip({'file': 'risky.hip'}, True, False, None)['hip_sha256']
            path, got, reasons = hip_library.copy_checked(run, {'file': 'risky.hip', 'approved_sha256': digest})
            self.assertEqual((got, reasons), (digest, ['session_module']))
            self.assertTrue(path.endswith('source.hip'))
        finally:
            shutil.rmtree(run)


if __name__ == '__main__':
    unittest.main()


class HoudiniSectionTests(unittest.TestCase):
    def test_sections_houdini_writes_are_clean(self):
        takes = b'HoudiniTakeFile 1.0\ntake name Main kids 0\n' + b'\x00\x00\x00\x02e\n'
        data = hip(('.application', b'compproject -r 1920 1080 -a 1\ntexcache  -a off -m 10000\n'),
                   ('.takes', takes), ('.styles', b'NSJb{}'), ('.contextoptions', b'[]'))
        self.assertEqual(scan_hip(data), [])
        mantra = hip_library.HOUDINI_STRINGS[0].encode('latin-1')
        self.assertEqual(scan_hip(hip(('.cwd', b'opcf /\ntakeset Main\n'), ('out/m.parm', mantra))), [])

    def test_changed_sections_need_approval(self):
        self.assertIn('startup_commands', scan_hip(hip(('.application', b'unix echo\n'))))
        self.assertIn('startup_commands', scan_hip(hip(('.cwd', b'opcf /\nopparm /obj/a x 1\n'))))
        self.assertIn('take_overrides', scan_hip(hip(('.takes', b'HoudiniTakeFile 1.0\ntake name Main kids 1\n'))))
        callback = b'parmtag { "script_callback" "print(1)" }\nparmtag { "script_callback_language" "python" }\n'
        self.assertEqual(scan_hip(hip(('obj/rock/noise.spareparmdef', callback))), ['python_callbacks'])


BT = b'\x60'


class GuiSaveTests(unittest.TestCase):
    def test_window_layout_and_autosave_are_clean(self):
        layout = b'viewtype -t perspective B.p1.world.' + BT + b'vpname("B.p1.world", 2)' + BT + b'\n'
        layout += b"vieweroption -a 2 -h 0 -m 1 -r 'View: Mantra' B.p1.world\n"
        data = hip(('.application', layout), hou_session=b'hou.hscript("autosave on")\n')
        self.assertEqual(scan_hip(data), [])

    def test_other_layout_commands_need_approval(self):
        bad = [b'viewtype -t ortho B.' + BT + b'foo()' + BT]
        bad += [b'viewname -l on a' + b'\x3b' + b' opadd x', b'opadd geo']
        bad += [b'desk a ' + b'\x5c']
        for line in bad:
            self.assertIn('startup_commands', scan_hip(hip(('.application', line + b'\n'))))
        session = b'hou.hscript("autosave on")\nprint(1)\n'
        self.assertIn('session_module', scan_hip(hip(hou_session=session)))


LC_END = hip_library.LC_CONTINUE.encode('latin-1')


def lc_entry(name, data, header=b'0' * 28):
    return hip_library.LC_MARK + header + name + b'\x00' + data


def lc(data):
    entries = [e for e in cpio_entries(data) if not e[0].startswith('TRAILER')]
    body = b''.join(lc_entry(n.encode('latin-1'), d) for n, d in entries)
    return body + lc_entry(LC_END, b'')


class LimitedCommercialTests(unittest.TestCase):
    def test_hiplc_is_scanned_like_hip(self):
        self.assertEqual(scan_hip(lc(hip())), [])
        code = lc(hip(hou_session=b'print(1)\n'))
        self.assertEqual(scan_hip(code), ['session_module'])

    def test_nested_marks_stay_in_their_entry(self):
        data = lc_entry(b'.start', START) + lc_entry(b'.OPdummydefs', b'INDX')
        data += lc_entry(LC_END, b'inner') + lc_entry(b'.cwd', b'opcf /\n')
        data += lc_entry(LC_END, b'')
        entries = hip_library.archive_entries(data)
        names = [n for n, _ in entries]
        self.assertEqual(names, ['.start', '.OPdummydefs', '.cwd'])
        self.assertTrue(entries[1][1].endswith(b'inner'))
        self.assertEqual(scan_hip(data), [])

    def test_damaged_hiplc_is_refused(self):
        broken = lc_entry(b'.start', START, header=b'z' * 28)
        with self.assertRaises(ValueError):
            scan_hip(broken)

    def test_names(self):
        self.assertTrue(hip_library.FILE_RE.match('shot 1.hiplc'))
        self.assertFalse(hip_library.FILE_RE.match('shot.hipnc'))
        self.assertEqual(hip_library.source_name('a.hiplc'), 'source.hiplc')
