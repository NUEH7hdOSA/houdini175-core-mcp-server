"""keep_names / keep_groups and large file_import reads (no Houdini; generic names)."""
import unittest

from schema import validate_graph
from sop_catalog import CATALOG, resolve


def graph(read=200000, keep='keep_names', names='Floor Crate', limit=3000, output=None):
    nodes = [{'id': 'f', 'type': 'file_import', 'params': {'file': 'big.bgeo.sc', 'max_points': read}},
             {'id': 'k', 'type': keep, 'params': {'names': names, 'max_points': limit}}]
    return {'nodes': nodes, 'connections': [{'src': 'f', 'dst': 'k', 'input': 0}], 'output': output or 'k'}


class SelectionTests(unittest.TestCase):
    def test_a_large_read_is_allowed_when_it_feeds_only_selections(self):
        result = validate_graph(graph())
        self.assertEqual(result['node_points'], {'f': 200000, 'k': 3000})

    def test_a_large_read_feeding_anything_else_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'keep_names / keep_groups'):
            validate_graph({'nodes': graph()['nodes'][:1], 'connections': [], 'output': 'f'})
        bad = graph()
        bad['nodes'].append({'id': 'm', 'type': 'merge', 'params': {}})
        bad['connections'] += [{'src': 'k', 'dst': 'm', 'input': 0}, {'src': 'f', 'dst': 'm', 'input': 1}]
        bad['output'] = 'm'
        with self.assertRaisesRegex(ValueError, 'keep_names / keep_groups'):
            validate_graph(bad)

    def test_limits(self):
        with self.assertRaises(ValueError):
            validate_graph(graph(read=300001))
        with self.assertRaises(ValueError):
            validate_graph(graph(limit=20001))
        self.assertEqual(validate_graph(graph(read=20000, limit=20000))['node_points']['f'], 20000)

    def test_names_are_plain_identifiers(self):
        for names in ('', 'Floor  Crate', 'Fl*', '`ls`', '@name=x', 'a' * 49, ' '.join('n%d' % i for i in range(17))):
            with self.subTest(names=names), self.assertRaises(ValueError):
                validate_graph(graph(names=names))

    def test_blast_patterns(self):
        params = validate_graph(graph(names='Floor Crate'))['nodes'][1]['params']
        group = [c for c in CATALOG['keep_names']['controls'] if c[0] == 'group'][0][2]
        self.assertEqual(resolve(group, params), '@name=Floor @name=Crate')
        params = validate_graph(graph(keep='keep_groups', names='lid base'))['nodes'][1]['params']
        group = [c for c in CATALOG['keep_groups']['controls'] if c[0] == 'group'][0][2]
        self.assertEqual(resolve(group, params), 'lid base')


if __name__ == '__main__':
    unittest.main()
