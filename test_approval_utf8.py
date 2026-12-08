import unittest
from pathlib import Path
class Tests(unittest.TestCase):
 def test_approval_is_exact_utf8_without_replacement_characters(self):
  raw=(Path(__file__).resolve().parent/'docs'/'LIVE_SESSION.md').read_bytes();text=raw.decode('utf-8')
  self.assertNotIn('\ufffd',text);self.assertNotIn('\ufeff',text)
  self.assertIn('対象のHoudini Core 17.5.460ウィンドウを表示・指定したうえで',text)
  self.assertIn('90秒以内',text);self.assertIn('最初は1箱、上限は8箱',text)
  self.assertEqual(text.encode('utf-8'),raw)
if __name__=='__main__':unittest.main()
