import unittest

from production_adapter import input_schema
from schema import validate_sop_request
from sop_controls import houdini_type, settings
from vop_graph import KINDS, check_vop


def C(s, o, d, i):
    return {'src': s, 'output': o, 'dst': d, 'input': i}


def V(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


GOOD = {'nodes': [V('n', 'turbnoise', freq=[2, 2, 2], type='snoise'), V('up', 'constant', consttype='vector', vectordef=[0, .3, 0]),
                  V('m', 'multiply'), V('a', 'add')],
        'connections': [C('globals', 'P', 'n', 'pos'), C('n', 'noise', 'm', 'input1'), C('up', 'Value', 'm', 'input2'),
                        C('globals', 'P', 'a', 'input1'), C('m', 'product', 'a', 'input2'), C('a', 'sum', 'output', 'P')]}


def job(vop, **params):
    params['vop'] = vop
    return {'nodes': [{'id': 'g', 'type': 'grid', 'params': {}}, {'id': 'v', 'type': 'attrib_vop', 'params': params}],
            'connections': [{'src': 'g', 'dst': 'v', 'input': 0}], 'output': 'v'}


class VopTests(unittest.TestCase):
    def test_normalizes(self):
        graph, _ = validate_sop_request(job(GOOD, run_over='primitive'))
        item = graph['nodes'][1]
        self.assertEqual(item['params']['vop']['nodes'][0]['params'], {'freq': [2., 2., 2.], 'type': 'snoise'})
        self.assertEqual(houdini_type('attrib_vop'), 'attribvop')
        self.assertEqual(settings(item)[:2], [('bindclass', 'menu', 'primitive'), ('vexsrc', 'menu', 'myself')])
        self.assertIn('turbnoise', KINDS)
        self.assertNotIn('geometryvopoutput', KINDS)

    def test_refusals(self):
        nodes, links = GOOD['nodes'], GOOD['connections']
        bad = [
            {'nodes': [V('b', 'bind', filedef='x')], 'connections': [C('b', 'parm', 'output', 'P')]},
            {'nodes': [V('b', 'bind', parmname='a b')], 'connections': [C('b', 'parm', 'output', 'P')]},
            {'nodes': [V('c', 'constant', consttype='string')], 'connections': [C('c', 'Value', 'output', 'P')]},
            {'nodes': [V('s', 'snippet')], 'connections': [C('s', 'x', 'output', 'P')]},
            {'nodes': [V('n', 'turbnoise', signature='default')], 'connections': [C('n', 'noise', 'output', 'P')]},
            {'nodes': [V('n', 'turbnoise', type='bogus')], 'connections': [C('n', 'noise', 'output', 'P')]},
            {'nodes': nodes, 'connections': links[:-1]},
            {'nodes': nodes + [V('z', 'abs')], 'connections': links},
            {'nodes': nodes, 'connections': links + [C('a', 'sum', 'output', 'P')]},
            {'nodes': nodes, 'connections': [C('a', 'sum', 'n', 'pos')] + links[1:]},
            {'nodes': [V('m', 'multiply')], 'connections': [C('globals', 'P', 'm', 'input2'), C('m', 'product', 'output', 'P')]},
            {'nodes': [V('output', 'abs')], 'connections': [C('globals', 'P', 'output', 'P')]},
            {'nodes': [], 'connections': [C('globals', 'P', 'output', 'nope')]},
            {'nodes': [], 'connections': []},
        ]
        for vop in bad:
            with self.subTest(vop=vop), self.assertRaises(ValueError):
                check_vop(vop)

    def test_shader_context(self):
        tex = {'nodes': [V('uv', 'bind', parmname='uv', parmtype='vector'), V('tx', 'texture', texture='label', wrap='decal')],
               'connections': [C('uv', 'uv', 'tx', 'uv'), C('tx', 'clr', 'output', 'basecolor')]}
        spec = check_vop(tex, 'shader', ('label',))
        self.assertEqual(spec['nodes'][1]['params'], {'texture': 'label', 'wrap': 'decal'})
        bad = [(tex, ()),
               ({'nodes': [V('tx', 'texture', map='C:/x.png')], 'connections': [C('tx', 'clr', 'output', 'basecolor')]}, ('label',)),
               ({'nodes': [V('tx', 'texture')], 'connections': [C('tx', 'clr', 'output', 'basecolor')]}, ('label',)),
               ({'nodes': [], 'connections': [C('globals', 'N', 'output', 'basecolor_texture')]}, ()),
               ({'nodes': [V('principled', 'abs')], 'connections': [C('globals', 'P', 'principled', 'val')]}, ())]
        for vop, ids in bad:
            with self.subTest(vop=vop), self.assertRaises(ValueError):
                check_vop(vop, 'shader', ids)
        with self.assertRaises(ValueError):
            check_vop(tex, 'geometry', ('label',))

    def test_material_vop(self):
        from material_spec import validate_materials
        vop = {'nodes': [], 'connections': [C('globals', 'N', 'output', 'basecolor')]}
        entry = validate_materials([{'id': 'm', 'vop': vop}])[0]
        self.assertEqual(entry['vop']['connections'][0]['input'], 'basecolor')
        self.assertNotIn('vop', validate_materials([{'id': 'm'}])[0])

    def test_schema(self):
        alternatives = input_schema()['properties']['nodes']['items']['anyOf'] \
            if 'anyOf' in input_schema()['properties']['nodes']['items'] else None
        text = str(input_schema())
        self.assertIn('attrib_vop', text)
        self.assertIn('turbnoise', text)


if __name__ == '__main__':
    unittest.main()
