"""usage_guide and the parts of the server's texts that a client keeps when it cuts long ones (no Houdini)."""
import copy
import json
import os
import re
import unittest
from unittest import mock

from assembly_spec import validate_assembly
from production_adapter import ProductionServer, startup_instructions, tools
from test_recipes import call, server
from usage_guide import APPROVAL, ASSEMBLY_TEMPLATE, CLIENT_TEXT_LIMIT, START, STEPS, SUMMARIES, TOPICS

DESCRIPTIONS = dict((t['name'], t['description']) for t in tools())


def ask(args):
    reply = call(server(), 'usage_guide', args)
    return json.loads(reply['result']['content'][0]['text'])


class ShortClientTests(unittest.TestCase):
    def test_start_and_folder_states_fit_in_the_kept_part(self):
        # The longest state names every folder library can have.
        with mock.patch('server_status._state', return_value='directory_unset'):
            text, short = startup_instructions(True), startup_instructions()
        self.assertTrue(text.startswith(START))
        self.assertLess(text.index('Details (usage_guide'), CLIENT_TEXT_LIMIT)
        self.assertLess(len(short), CLIENT_TEXT_LIMIT)
        self.assertTrue(text.startswith(short))
        for name in ('server_status', 'usage_guide', 'tool_help', 'sop_graph_examples', 'job_result'):
            self.assertIn(name, START)

    def test_start_names_every_tool_but_the_soil_samples(self):
        for name in set(DESCRIPTIONS) - {'cop2_soil_job', 'textured_soil_job'}:
            self.assertIn(name, START)

    def test_every_long_description_begins_with_a_summary_that_fits(self):
        for name, text in DESCRIPTIONS.items():
            if len(text) > CLIENT_TEXT_LIMIT - 200:  # room for the folder state some descriptions end with
                self.assertIn(name, SUMMARIES)
        for name, summary in SUMMARIES.items():
            self.assertTrue(DESCRIPTIONS[name].startswith(summary))
            self.assertLess(len(summary), CLIENT_TEXT_LIMIT)
            self.assertIn('usage_guide', summary)

    def test_summaries_name_every_top_level_key(self):
        for tool in tools():
            if tool['name'] in SUMMARIES:
                for key in tool['inputSchema']['properties']:
                    self.assertRegex(SUMMARIES[tool['name']], r'\b%s\b' % key)


class UsageGuideTests(unittest.TestCase):
    def test_topics_are_listed_and_each_returns_its_text(self):
        listed = ask({})
        self.assertEqual(set(listed['topics']), set(TOPICS))
        self.assertEqual((listed['steps'], listed['approval']), (STEPS, APPROVAL))
        for name in TOPICS:
            self.assertEqual(ask({'topic': name})['text'], TOPICS[name][1])
            self.assertIn(name, DESCRIPTIONS['usage_guide'])
            self.assertIn(TOPICS[name][1], startup_instructions(True))

    def test_long_descriptions_come_back_whole(self):
        for name in SUMMARIES:
            self.assertEqual(ask({'topic': name})['text'], DESCRIPTIONS[name])

    def test_topics_name_only_tools_that_exist(self):
        for name, (_, text) in TOPICS.items():
            for tool in re.findall(r'\b[a-z][a-z0-9_]*_(?:job|estimate|files|status|result)\b', text):
                self.assertIn(tool, DESCRIPTIONS, name)

    def test_assembly_template_passes_the_validator(self):
        self.assertEqual(ask({'topic': 'assembly'})['request_template'], ASSEMBLY_TEMPLATE)
        spec = validate_assembly(copy.deepcopy(ASSEMBLY_TEMPLATE))
        self.assertEqual([p['id'] for p in spec['parts']], ['body', 'hat'])

    def test_no_job_is_used_and_wrong_arguments_are_refused(self):
        s = server()
        call(s, 'usage_guide', {})
        for args in ({'topic': 'nope'}, {'topic': 3}, {'subject': 'cloth'}, {'topic': ['cloth']}):
            self.assertEqual(call(s, 'usage_guide', args)['error']['data']['path'], 'topic')
        self.assertEqual(s.jobs, 0)


if __name__ == '__main__':
    unittest.main()
