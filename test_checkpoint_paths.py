import unittest,ast,os
from pathlib import Path
from unittest import mock
from verify_transport import codex_command
class Tests(unittest.TestCase):
 def test_paths_resolve_without_installed_apps_or_embedded_profile(self):
  with mock.patch.dict(os.environ,{'ProgramFiles':'vendor-root','APPDATA':'profile-root'},clear=True):
   command=codex_command()
   self.assertEqual(command[-2:],['app-server','--stdio'])
   self.assertEqual(Path(command[1]),Path('profile-root')/'npm'/'node_modules'/'@openai'/'codex'/'bin'/'codex.js')
  source=(Path(__file__).resolve().parent/'verify_transport.py').read_text(encoding='utf-8')
  self.assertNotIn('Users'+chr(92),source);ast.parse(source)
if __name__=='__main__':unittest.main()
