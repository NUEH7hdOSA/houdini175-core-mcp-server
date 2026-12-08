import os, unittest
from pathlib import Path
from unittest import mock
from public_configuration import houdini_installation, codex_command, file_fingerprint
class Tests(unittest.TestCase):
 def test_paths_resolve_from_synthetic_environment_without_installed_apps(self):
  with mock.patch.dict(os.environ, {'ProgramFiles':'vendor-root','APPDATA':'profile-root'},clear=True):
   self.assertEqual(houdini_installation(),Path('vendor-root')/'Side Effects Software'/'Houdini 17.5.460')
   command=codex_command()
   self.assertEqual(Path(command[0]),Path('vendor-root')/'nodejs'/'node.exe')
   self.assertEqual(Path(command[1]),Path('profile-root')/'npm'/'node_modules'/'@openai'/'codex'/'bin'/'codex.js')
   self.assertEqual(command[-2:],['app-server','--stdio'])
 def test_operator_overrides_are_local_launch_configuration(self):
  values={'HOUDINI_MCP_HFS':'hfs-root','HOUDINI_MCP_NODE':'node-executable','HOUDINI_MCP_CODEX_JS':'codex-entry'}
  with mock.patch.dict(os.environ,values,clear=True):
   self.assertEqual(houdini_installation(),Path('hfs-root'));self.assertEqual(codex_command()[:2],['node-executable','codex-entry'])
 def test_missing_optional_config_has_no_fingerprint(self):
  self.assertIsNone(file_fingerprint(Path(__file__).resolve().parent/'not-created.optional-config'))
if __name__=='__main__':unittest.main()
