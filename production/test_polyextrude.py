import copy
import unittest

from production_adapter import input_schema
from schema import validate_graph
from sop_controls import houdini_type, require_matches, settings


def job(params=None, rows=4, cols=4):
    return {'nodes': [{'id': 'g', 'type': 'grid', 'params': {'rows': rows, 'cols': cols}},
                      {'id': 'e', 'type': 'polyextrude', 'params': params or {}}],
            'connections': [{'src': 'g', 'dst': 'e', 'input': 0}], 'output': 'e'}


class PolyExtrudeTests(unittest.TestCase):
    def test_defaults_are_literal_and_bounded(self):
        node = validate_graph(job())['nodes'][1]
        self.assertEqual(node['params'], {'distance': .25, 'inset': 0., 'divisions': 1, 'output_back': 0})

    def test_projected_points_count_every_division_ring(self):
        self.assertEqual(validate_graph(job())['projected_points'], 16 * 2)
        self.assertEqual(validate_graph(job({'divisions': 8}))['projected_points'], 16 * 9)
        self.assertEqual(validate_graph(job({'divisions': 2, 'output_back': 1}))['projected_points'], 16 * 4)
        with self.assertRaisesRegex(ValueError, 'Projected point budget'):
            validate_graph(job({'divisions': 8}, rows=64, cols=64))

    def test_out_of_range_or_unknown_values_are_refused(self):
        for params in ({'distance': 10.01}, {'distance': -10.01}, {'inset': -.1}, {'inset': 5.01},
                       {'divisions': 0}, {'divisions': 9}, {'divisions': 1.5}, {'output_back': 2},
                       {'output_back': True}, {'distance': float('nan')}, {'group': '0-3'},
                       {'splittype': 'elements'}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(job(params))

    def test_exactly_one_input_is_required(self):
        lone = {'nodes': [{'id': 'e', 'type': 'polyextrude', 'params': {}}], 'connections': [], 'output': 'e'}
        with self.assertRaises(ValueError):
            validate_graph(lone)
        extra = job()
        extra['connections'].append({'src': 'g', 'dst': 'e', 'input': 1})
        with self.assertRaises(ValueError):
            validate_graph(extra)

    def test_controls_fix_component_mode_and_all_faces(self):
        node = validate_graph(job({'distance': -1.5, 'inset': .2, 'divisions': 3, 'output_back': 1}))['nodes'][1]
        controls = {key: value for key, _, value in settings(node)}
        self.assertEqual(controls, {'splittype': 'components', 'extrusionmode': 'primnormal', 'group': '',
                                    'dist': -1.5, 'inset': .2, 'divs': 3, 'outputfront': 1,
                                    'outputback': 1, 'outputside': 1})

    def test_houdini_type_is_the_pinned_version(self):
        self.assertEqual(houdini_type('polyextrude'), 'polyextrude::2.0')
        self.assertEqual(houdini_type('box'), 'box')

    def test_saved_hip_must_keep_requested_extrusion(self):
        graph = validate_graph(job({'distance': .5, 'divisions': 2}))
        observed = {'nodes': {n['id']: {'type': n['type'], 'controls': {k: v for k, _, v in settings(n)}}
                              for n in graph['nodes']},
                    'links': [['e', 0, 'g']], 'display': 'e', 'render': 'e',
                    'literal_controls_unlocked': True, 'active_sops_unlocked': True}
        require_matches(graph, observed)
        for key, value in (('dist', .4), ('divs', 1), ('splittype', 'elements'), ('outputside', 0)):
            corrupted = copy.deepcopy(observed)
            corrupted['nodes']['e']['controls'][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'control differs'):
                require_matches(graph, corrupted)

    def test_tool_schema_offers_polyextrude(self):
        options = input_schema()['properties']['nodes']['items']['oneOf']
        spec = [o for o in options if o['properties']['type']['enum'] == ['polyextrude']]
        self.assertEqual(len(spec), 1)
        props = spec[0]['properties']['params']['properties']
        self.assertEqual(props['divisions'], {'type': 'integer', 'minimum': 1, 'maximum': 8, 'default': 1})
        self.assertFalse(spec[0]['properties']['params']['additionalProperties'])


if __name__ == '__main__':
    unittest.main()
