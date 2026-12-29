"""The short replies of weights_check and parts_check keep what the AI has to act on."""
import json
import os
import shutil
import tempfile
import unittest

import parts_check
import weights_check
from reply_text import compact


class ShortReplyTests(unittest.TestCase):
    def test_parts_check_names_the_problems_and_where_the_requests_are(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        for k in range(12):
            with open(os.path.join(folder, 'p%d.obj' % k), 'w') as handle:
                handle.write('v 0 0 0\nv 1 0 0\nv 1 1 0\nf 1 2 3\n')
        reply = parts_check.run({'requests': True}, folder, folder)
        short = compact(reply, parts_check.compact)
        self.assertEqual(short['parts'], 12)
        self.assertEqual(len(short['problems']['same_file_as'].split(', ')), 11)
        self.assertEqual(short['jobs'], [{'parts': 12, 'points': 36, 'request_at': 'job_result path jobs[0].request'}])
        self.assertIn('nodes', reply['jobs'][0]['request'])
        self.assertLess(len(json.dumps(short)), 400)

    def test_weights_check_keeps_the_places(self):
        reply = {'ok': False, 'meshes': [{'mesh': 'a', 'bad_edges': 0}, {'mesh': 'b', 'bad_edges': 5}], 'areas_found': 1, 'settings': {'fps': 12},
                 'skin': {'source': 'x.glb'}, 'fix': {'written': False, 'reason': 'no change made it better'},
                 'areas': [{'mesh': 'b', 'bad_edges': 5, 'points': 6, 'centre': [0., 1., 0.], 'radius': .1,
                            'worst': {'vertices': [1, 2], 'stretch': 3.5}, 'pulled_apart_by': [{'joint': 'hip', 'difference': 1.}, {'joint': 'leg', 'difference': 1.}]}]}
        short = compact(reply, weights_check.compact)
        self.assertEqual(short['meshes'], {'b': 5})
        self.assertEqual(short['areas'], [{'mesh': 'b', 'bad_edges': 5, 'centre': [0, 1, 0], 'stretch': 3.5, 'between': ['hip', 'leg']}])
        self.assertEqual(short['fix']['reason'], 'no change made it better')


if __name__ == '__main__':
    unittest.main()
