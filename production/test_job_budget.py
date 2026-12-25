"""BOUNDED_MCP_JOB_BUDGET, and tools whose reply carries an image."""
import base64
import json
import os
import unittest
from unittest import mock

import production_adapter
from production_adapter import DEFAULT_JOB_BUDGET, JOB_BUDGET_ENV, ProductionServer, job_budget_from_env


class BudgetTests(unittest.TestCase):
    def test_default(self):
        self.assertEqual(DEFAULT_JOB_BUDGET, 6)
        self.assertEqual(job_budget_from_env({}), 6)
        self.assertEqual(job_budget_from_env({JOB_BUDGET_ENV: ' '}), 6)

    def test_the_user_sets_it_at_start(self):
        with mock.patch.dict(os.environ, {JOB_BUDGET_ENV: '40'}):
            server = ProductionServer(None)
        self.assertEqual(server.job_budget, 40)

    def test_bad_values_refuse_to_start(self):
        for value in ('0', '-1', '1001', '6.5', 'many', '\u0664'):
            with self.assertRaises(SystemExit, msg=value):
                job_budget_from_env({JOB_BUDGET_ENV: value})


class ImageTests(unittest.TestCase):
    def test_the_picture_is_its_own_content(self):
        with mock.patch('picture_compare.run', return_value={'views': [], '_picture': b'png'}):
            reply = ProductionServer(None).compare_call(1, 'picture_compare', {})
        text, image = reply['result']['content']
        self.assertEqual(json.loads(text['text']), {'views': []})
        self.assertEqual((image['type'], image['mimeType'], base64.b64decode(image['data'])), ('image', 'image/png', b'png'))

    def test_a_refusal_names_the_field(self):
        for name in ('picture_compare', 'picture_trace', 'character_rig'):
            self.assertIn(name, production_adapter.FILE_TOOLS)
            self.assertEqual(ProductionServer(None).compare_call(1, name, {'colour': 1})['error']['code'], -32602)


if __name__ == '__main__':
    unittest.main()
