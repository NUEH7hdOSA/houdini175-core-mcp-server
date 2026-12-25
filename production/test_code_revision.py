"""code_revision: the code digest, the Git commit read from files, and the feature lists (no Houdini)."""
import json
import os
import shutil
import tempfile
import unittest

from code_revision import code_digest, features, git_commit
from production_adapter import ProductionServer

COMMIT = 'a' * 40


class CodeRevisionTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.code = os.path.join(self.root, 'production')
        os.mkdir(self.code)
        self.write('FILELIST.txt', 'FILELIST.txt\none.py\n')
        self.write('one.py', 'x = 1\n')

    def tearDown(self):
        shutil.rmtree(self.root)

    def write(self, name, text, folder=None):
        with open(os.path.join(folder or self.code, name), 'w', encoding='utf-8') as handle:
            handle.write(text)

    def test_digest_changes_with_a_listed_file_only(self):
        first = code_digest(self.code)
        self.assertEqual((first['files'], first['missing']), (2, 0))
        self.write('other.py', 'unlisted\n')
        self.assertEqual(code_digest(self.code)['sha256'], first['sha256'])
        self.write('one.py', 'x = 2\n')
        self.assertNotEqual(code_digest(self.code)['sha256'], first['sha256'])
        os.remove(os.path.join(self.code, 'one.py'))
        self.assertEqual(code_digest(self.code)['missing'], 1)

    def test_the_listing_names_every_module_and_example(self):
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, 'FILELIST.txt'), encoding='utf-8') as listing:
            named = set(line.strip() for line in listing)
        files = set(n for n in os.listdir(here) if n.endswith(('.py', '.json')) and (n.endswith('.py') or n.startswith('example_')))
        self.assertEqual(files - named, set())

    def test_no_listing_gives_no_digest(self):
        os.remove(os.path.join(self.code, 'FILELIST.txt'))
        self.assertIsNone(code_digest(self.code)['sha256'])

    def test_git_commit_from_loose_and_packed_refs(self):
        self.assertIsNone(git_commit(self.code))
        git = os.path.join(self.root, '.git')
        os.makedirs(os.path.join(git, 'refs', 'heads'))
        self.write('HEAD', 'ref: refs/heads/main\n', git)
        self.assertIsNone(git_commit(self.code))
        self.write('packed-refs', '# pack-refs\n%s refs/heads/main\n' % COMMIT, git)
        self.assertEqual(git_commit(self.code), COMMIT)
        self.write('main', 'b' * 40 + '\n', os.path.join(git, 'refs', 'heads'))
        self.assertEqual(git_commit(self.code), 'b' * 40)
        self.write('HEAD', 'c' * 40 + '\n', git)
        self.assertEqual(git_commit(self.code), 'c' * 40)
        self.write('HEAD', 'ref: ../../outside\n', git)
        self.assertIsNone(git_commit(self.code))

    def test_features_come_from_the_validators(self):
        value = features()
        self.assertIn('colliders', value['assembly_job.export'])
        self.assertIn('groups', value['assembly_job.parts'])
        self.assertIn('radius', value['assembly_job.rig.chain_weights'])
        self.assertIn('cop_channel_pack', value['sop_graph_job.textures'])
        self.assertIn('pin_group', value['sop_graph_job.simulations']['sim_cloth'])

    def test_server_status_reports_code_tools_and_features(self):
        server = ProductionServer(lambda name, args, **kw: {'job_id': 'x'})
        server.handle({'jsonrpc': '2.0', 'id': 0, 'method': 'initialize', 'params': {'protocolVersion': '2025-03-26'}})
        server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        reply = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                               'params': {'name': 'server_status', 'arguments': {}}})
        status = json.loads(reply['result']['content'][0]['text'])
        self.assertIs(status['code']['changed_on_disk_since_start'], False)
        self.assertEqual(len(status['code']['sha256_at_start']), 64)
        self.assertIn('assembly_job', status['tools'])
        self.assertIn('server_status', status['tools'])
        self.assertIn('assembly_job.export', status['features'])
        self.assertNotIn(os.path.dirname(os.path.abspath(__file__)), json.dumps(status))


if __name__ == '__main__':
    unittest.main()
