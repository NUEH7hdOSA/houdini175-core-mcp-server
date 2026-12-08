import unittest
from runtime_adapter import selection
class Tests(unittest.TestCase):
 def test_real_entry_is_disabled_and_test_paths_bounded(self):
  for args in (['--approved-session','1'*32],['--fixed-bootstrap-test','../bad','1'*32],['--fixed-bootstrap-test','1'*32,'../../x']):
   with self.assertRaises(ValueError):selection(args)
  root,sid,enabled=selection(['--fixed-bootstrap-test','2'*32,'1'*32])
  self.assertFalse(enabled);self.assertEqual(root.name,'1'*32);self.assertEqual(root.parent.name,'case-'+'2'*32)
if __name__=='__main__':unittest.main()
