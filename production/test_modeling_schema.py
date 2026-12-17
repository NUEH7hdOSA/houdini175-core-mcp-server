import unittest

from schema import validate_graph, MAX_NODES, MAX_LINKS
from sop_controls import settings


def tube(name='t', **params):
    return {'id': name, 'type': 'tube', 'params': params}


def chain(kind, params=None):
    return {'nodes': [tube(), {'id': 'op', 'type': kind, 'params': params or {}}],
            'connections': [{'src': 't', 'dst': 'op', 'input': 0}], 'output': 'op'}


class ModelingVocabularyTests(unittest.TestCase):
    def test_tube_defaults_and_cost(self):
        graph = validate_graph({'nodes': [tube(rows=4, cols=12)], 'connections': [], 'output': 't'})
        params = graph['nodes'][0]['params']
        self.assertEqual(params['radius'], [.5, .5])
        self.assertEqual(params['caps'], 1)
        self.assertEqual(graph['projected_points'], 48)

    def test_tube_is_a_generator(self):
        v = {'nodes': [tube('a'), tube('b')], 'connections': [{'src': 'a', 'dst': 'b', 'input': 0}], 'output': 'b'}
        with self.assertRaises(ValueError):
            validate_graph(v)

    def test_tube_rejects_out_of_range_and_unknown(self):
        for params in ({'radius': [0, 1]}, {'height': 0}, {'cols': 2}, {'caps': 2}, {'orient': 'x'}):
            with self.assertRaises(ValueError):
                validate_graph({'nodes': [tube(**params)], 'connections': [], 'output': 't'})

    def test_one_input_modifiers_and_costs(self):
        base = 2 * 12
        self.assertEqual(validate_graph(chain('mirror'))['projected_points'], base * 2)
        self.assertEqual(validate_graph(chain('subdivide', {'iterations': 2}))['projected_points'], base * 16)
        self.assertEqual(validate_graph(chain('color', {'color': [.2, .3, .4]}))['projected_points'], base)
        for kind in ('mirror', 'subdivide', 'color'):
            v = chain(kind)
            v['connections'] = []
            v['nodes'] = [v['nodes'][1]]
            with self.assertRaises(ValueError):
                validate_graph(v)

    def test_color_subdivide_mirror_bounds(self):
        for kind, params in (('color', {'color': [1.1, 0, 0]}), ('subdivide', {'iterations': 4}), ('subdivide', {'algorithm': 'mantra'}),
                             ('normal', {'cusp_angle': 181.}), ('normal', {'weighting': 'none'}), ('mirror', {'tolerance': 2.}),
                             ('mirror', {'dir': [0, 0, 0]})):
            with self.assertRaises(ValueError):
                validate_graph(chain(kind, params))

    def test_raised_node_limit(self):
        self.assertEqual((MAX_NODES, MAX_LINKS), (64, 96))
        nodes = [tube('p%d' % i, rows=2, cols=6) for i in range(56)]
        merges, links = [], []
        for m in range(7):
            merges.append({'id': 'm%d' % m, 'type': 'merge', 'params': {}})
            links += [{'src': 'p%d' % (m * 8 + i), 'dst': 'm%d' % m, 'input': i} for i in range(8)]
        final = {'id': 'all', 'type': 'merge', 'params': {}}
        links += [{'src': 'm%d' % m, 'dst': 'all', 'input': m} for m in range(7)]
        graph = validate_graph({'nodes': nodes + merges + [final], 'connections': links, 'output': 'all'})
        self.assertEqual(len(graph['nodes']), 64)
        too_many = {'nodes': nodes + merges + [final, {'id': 'x', 'type': 'box', 'params': {}}],
                    'connections': links, 'output': 'all'}
        with self.assertRaises(ValueError):
            validate_graph(too_many)

    def test_small_parts_and_ellipsoid_sphere(self):
        graph = validate_graph({'nodes': [{'id': 's', 'type': 'sphere',
                                           'params': {'radius': .05, 'scale': [1., 2., .5]}}],
                                'connections': [], 'output': 's'})
        self.assertEqual(settings(graph['nodes'][0])[1], ('rad', 'tuple', [.05, .1, .025]))
        legacy = validate_graph({'nodes': [{'id': 's', 'type': 'sphere', 'params': {'radius': .5}}],
                                 'connections': [], 'output': 's'})
        self.assertEqual(settings(legacy['nodes'][0])[1], ('rad', 'tuple', [.5, .5, .5]))
        validate_graph({'nodes': [{'id': 'b', 'type': 'box', 'params': {'size': [.02, .5, .02]}}],
                        'connections': [], 'output': 'b'})

    def test_houdini_controls(self):
        graph = validate_graph({'nodes': [tube(radius=[.2, .4], height=1.5, center=[0, 1, 0], rows=3, cols=8, caps=0)],
                                'connections': [], 'output': 't'})
        self.assertEqual(settings(graph['nodes'][0]), [
            ('type', 'menu', 'poly'), ('orient', 'menu', 'y'), ('rad', 'tuple', [.2, .4]),
            ('radscale', 'scalar', 1.), ('height', 'scalar', 1.5), ('t', 'tuple', [0., 1., 0.]),
            ('rows', 'scalar', 3), ('cols', 'scalar', 8), ('cap', 'scalar', 0)])
        mirror = validate_graph(chain('mirror', {'dir': [1, 0, 0], 'consolidate': 1}))['nodes'][1]
        self.assertEqual(settings(mirror), [('origin', 'tuple', [0., 0., 0.]), ('dir', 'tuple', [1., 0., 0.]),
                                            ('dist', 'scalar', 0.), ('keepOriginal', 'scalar', 1),
                                            ('consolidatepts', 'scalar', 1), ('consolidatetol', 'scalar', .0001)])
        subd = validate_graph(chain('subdivide'))['nodes'][1]
        self.assertEqual(settings(subd), [('algorithm', 'menu', 'osdcc'), ('iterations', 'scalar', 1),
                                          ('vtxboundary', 'menu', 'corner'), ('fvarlinear', 'menu', 'corner1')])
        subd = validate_graph(chain('subdivide', {'algorithm': 'osdloop', 'iterations': 3, 'uv_interpolation': 'none'}))['nodes'][1]
        self.assertIn(('fvarlinear', 'menu', 'none'), settings(subd))
        normal = validate_graph(chain('normal', {'cusp_angle': 30., 'weighting': 'area', 'reverse': 1}))['nodes'][1]
        self.assertEqual(settings(normal), [('type', 'menu', 'typevertex'), ('docompute', 'scalar', 1),
                                            ('cuspangle', 'scalar', 30.), ('method', 'menu', 'area'), ('reverse', 'scalar', 1)])
        mirror = validate_graph(chain('mirror', {'keep_original': 0}))['nodes'][1]
        self.assertIn(('keepOriginal', 'scalar', 0), settings(mirror))
        color = validate_graph(chain('color', {'color': [.1, .2, .3]}))['nodes'][1]
        self.assertEqual(settings(color), [('class', 'menu', 'point'), ('colortype', 'menu', '0'),
                                           ('group', 'text', ''), ('color', 'tuple', [.1, .2, .3])])


if __name__ == '__main__':
    unittest.main()
