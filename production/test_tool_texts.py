"""Short tools/list texts and tool_help (no Houdini)."""
import functools
import json
import re
import unittest
from unittest import mock

import tool_texts
from production_adapter import ProductionServer, startup_instructions, tools
from test_recipes import call, server
from tool_texts import SHORT, brief, first_sentence, full_from_env, short_catalog

FULL = tools()
LISTED = short_catalog(FULL)


@functools.lru_cache(None)
def shared():
    """One server for all questions: starting one hashes every file, which takes seconds on some PCs."""
    return server()


def ask(**args):
    return call(shared(), 'tool_help', args)


def answer(**args):
    return json.loads(ask(**args)['result']['content'][0]['text'])


class ShortListTests(unittest.TestCase):
    def test_the_list_stays_small(self):
        listed = server().handle({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/list'})['result']['tools']
        self.assertEqual([t['name'] for t in listed], [t['name'] for t in FULL])
        self.assertLess(len(json.dumps(listed)), 41000)
        for tool in listed:
            self.assertLessEqual(len(tool['description']), 300, tool['name'])
            self.assertLess(len(json.dumps(tool)), 3500, tool['name'])

    def test_a_long_list_of_keys_is_written_out_once(self):
        fields = dict(((t['name'], n), f.get('description', '')) for t in LISTED for n, f in t['inputSchema']['properties'].items())
        pointed = [d for d in fields.values() if d.startswith('as ')]
        self.assertTrue(pointed)
        for text in pointed:
            name, tool = text[3:].split(' of ')
            self.assertGreater(len(fields[(tool, name)]), tool_texts.REPEATED)
        inside = [re.search(r' x as (\w+) of (\w+)\]', d) for d in fields.values()]
        self.assertTrue(any(inside))
        for found in filter(None, inside):
            self.assertRegex(fields[found.group(2), found.group(1)], r'^\[\d+-\d+ x .{%d,}\]' % tool_texts.REPEATED)

    def test_lists_of_the_same_entries_keep_their_own_size(self):
        fields = dict(((t['name'], n), f.get('description', '')) for t in LISTED for n, f in t['inputSchema']['properties'].items())
        self.assertIn('{animation,', fields['cloth_motion_job', 'motions'])
        self.assertEqual(fields['clothes_check', 'motions'], '[1-8 x as motions of cloth_motion_job] =[walk,jump,squat]')
        self.assertFalse([d for d in fields.values() if 'text <=' in d])

    def test_every_field_keeps_its_name_and_type(self):
        for full, short in zip(FULL, LISTED):
            fields = full['inputSchema'].get('properties') or {}
            self.assertEqual(list(short['inputSchema']['properties']), list(fields), full['name'])
            for name, field in fields.items():
                kept = short['inputSchema']['properties'][name]
                self.assertEqual(kept.get('type'), field.get('type'), '%s.%s' % (full['name'], name))
                if field.get('type') == 'array':
                    self.assertIn('items', kept)
            self.assertEqual(short['inputSchema'].get('required'), full['inputSchema'].get('required') or None)

    def test_short_texts_name_only_tools_that_exist(self):
        self.assertEqual(set(SHORT) - set(t['name'] for t in FULL), set())

    def test_a_tool_without_a_short_text_gets_its_first_sentences(self):
        self.assertEqual(first_sentence('One thing. ' + 'x' * 400), 'One thing.')
        self.assertLessEqual(len(first_sentence('word ' * 200)), tool_texts.MAX_SHORT)

    def test_the_full_catalog_is_a_start_setting(self):
        self.assertFalse(full_from_env({}))
        self.assertTrue(full_from_env({tool_texts.SETTING: 'full'}))
        with self.assertRaises(SystemExit):
            full_from_env({tool_texts.SETTING: 'long'})
        with mock.patch.dict('os.environ', {tool_texts.SETTING: 'full'}):
            s = ProductionServer(lambda *a: {})
        self.assertGreater(len(json.dumps(s.listed_tools())), 500000)
        self.assertIn('Details (usage_guide', startup_instructions(True))
        self.assertNotIn('Details (usage_guide', startup_instructions())


class ToolHelpTests(unittest.TestCase):
    def test_every_node_type_of_every_tool_has_an_entry(self):
        for tool in FULL:
            for _, types in tool_texts._node_places(tool['inputSchema']):
                for one in types.values():
                    self.assertIn('params', tool_texts.node_help_entry(one))
        value = answer(tool='sop_graph_job', nodes=['box', 'cop_tile_noise', 'chop_wave'][:2])
        self.assertEqual(set(value['nodes']), {'box', 'cop_tile_noise'})
        self.assertIn('0.005..20', value['nodes']['box']['params']['size'])

    def test_one_block_and_a_nested_one(self):
        self.assertIn('resolution', answer(tool='sop_graph_job', block='render')['fields'])
        self.assertIn('focal', answer(tool='sop_graph_job', block='render.camera')['fields'])
        self.assertIn('part!', answer(tool='assembly_job', block='rig.chain_weights')['fields'][0])

    def test_find_lists_node_types_by_word(self):
        self.assertIn('sim_cloth', answer(tool='sop_graph_job', find='cloth')['found'])

    def test_replies_stay_small(self):
        for tool in FULL:
            self.assertLess(len(json.dumps(answer(tool=tool['name']))), 12000, tool['name'])
            for name in tool['inputSchema'].get('properties') or {}:
                self.assertLess(len(json.dumps(answer(tool=tool['name'], block=name))), 7500, '%s.%s' % (tool['name'], name))

    def test_refusals_name_the_field_and_a_near_name(self):
        error = ask(tool='sop_graph_job', nodes=['cop_tile_nois'])['error']
        self.assertEqual(error['data']['path'], 'nodes[0]')
        self.assertIn('cop_tile_noise', error['message'])
        self.assertIn('sop_graph_job', ask(tool='sop_graph_jobb')['error']['message'])
        self.assertEqual(ask(tool='sop_graph_job', block='rig.nope')['error']['data']['path'], 'block')
        self.assertIn('error', ask(tool='sop_graph_job', block='rig', find='cloth'))
        self.assertIn('error', ask())

    def test_brief_shows_ranges_menus_and_defaults(self):
        self.assertEqual(brief({'type': 'integer', 'minimum': 1, 'maximum': 4, 'default': 3}), 'int 1..4 =3')
        self.assertEqual(brief({'type': 'string', 'enum': ['a', 'b'], 'default': 'a'}), 'a|b =a')
        self.assertEqual(brief({'type': 'object', 'required': ['x'], 'properties': {'x': {'type': 'boolean'}}}), '{x!: true|false}')


if __name__ == '__main__':
    unittest.main()
