"""cop_height_to_normal and cop_channel_pack: request rules, generated VEX and the network they build (no Houdini)."""
import io
import json
import os
import re
import unittest

import cop_build
import cop_vex
from cop_spec import output_format, textures_schema, validate_textures
from schema import validate_sop_request

HERE = os.path.dirname(os.path.abspath(__file__))


def T(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


def pack(count=3, **params):
    names = 'abcd'[:count]
    return {'nodes': [T(n, 'cop_noise') for n in names] + [T('orm', 'cop_channel_pack', **params)],
            'connections': [L(n, 'orm', i) for i, n in enumerate(names)], 'outputs': ['orm']}


def normal(**params):
    return {'nodes': [T('h', 'cop_noise'), T('n', 'cop_height_to_normal', **params)], 'connections': [L('h', 'n')], 'outputs': ['n']}


def code(textures):
    return cop_vex.snippet(validate_textures(textures)['nodes'][-1])


class RequestTests(unittest.TestCase):
    def test_orm_defaults_and_other_layouts(self):
        for textures in (pack(), pack(2, blue='zero'), pack(4, alpha='3.lum'), pack(1, green='0.green', blue='0.alpha'),
                         pack(2, red='1.red', green='0.blue', blue='one')):
            validate_textures(textures)

    def test_inputs_must_match_the_channels(self):
        gap = pack(2, blue='zero')
        gap['connections'][1]['input'] = 2
        for textures in (pack(2), pack(4), pack(1, green='zero', blue='zero', red='zero'), gap, pack(3, red='4.lum'), pack(3, red='0.x'),
                         pack(3, red=1), {'nodes': [T('orm', 'cop_channel_pack')], 'outputs': ['orm']}):
            with self.subTest(textures=textures), self.assertRaises(ValueError):
                validate_textures(textures)

    def test_normal_params(self):
        for params in ({'height_scale': -1}, {'method': 'scharr'}, {'wrap': 'mirror'}, {'source': 'hue'}, {'flip_green': 2}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_textures(normal(**params))
        with self.assertRaises(ValueError):
            validate_textures(dict(normal(), connections=[]))

    def test_data_outputs_are_linear_unless_asked(self):
        checked = validate_textures(dict(normal(), outputs=['h', 'n']))
        self.assertEqual(output_format(checked, 'n'), ('linear', False))
        self.assertEqual(output_format(checked, 'h'), ('srgb', False))
        self.assertEqual(output_format(validate_textures(dict(normal(), output_options={'n': {'color_space': 'srgb'}})), 'n')[0], 'srgb')

    def test_schema_describes_them_and_allows_four_inputs(self):
        properties = textures_schema()['properties']
        self.assertEqual(properties['connections']['items']['properties']['input']['maximum'], 3)
        described = dict((v['properties']['type']['const'], v.get('description')) for v in properties['nodes']['items']['oneOf'])
        self.assertIn('OpenGL', described['cop_height_to_normal'])
        self.assertIn('ORM', described['cop_channel_pack'])

    def test_example_file(self):
        with io.open(os.path.join(HERE, 'example_pbr_textures.json'), encoding='utf-8') as handle:
            validate_sop_request(json.load(handle))


class VexTests(unittest.TestCase):
    def test_pack_reads_the_named_inputs(self):
        text = code(pack(4, red='1.red', green='0.lum', blue='2.alpha', alpha='3.blue'))
        self.assertIn('float packR = cinput(1, iplaneindex(1, "C"), 0, 0, int(IX), int(IY), 1);', text)
        self.assertIn('float packA = cinput(3, iplaneindex(3, "C"), 0, 2, int(IX), int(IY), 1);', text)
        self.assertIn('iplaneindex(2, "A")', text)
        self.assertIn('float packB = 0.0;', code(pack(2, blue='zero')))

    def test_normal_options_change_the_code(self):
        base = code(normal())
        self.assertIn('% int(XRES)', base)
        self.assertIn('clamp(', code(normal(wrap='clamp')))
        self.assertIn(', -slopev', base)
        self.assertNotIn(', -slopev', code(normal(flip_green=1)))
        self.assertEqual(len(set((base, code(normal(method='central')), code(normal(source='red')), code(normal(height_scale=1))))), 4)

    def test_no_int_on_the_left_of_a_float_product(self):
        for method in ('sobel', 'central'):
            for line in code(normal(method=method)).splitlines():
                self.assertFalse(re.search(r'\b(du|dv)\b\)* [*/] ', line) and 'float(' not in line, line)

    def test_nothing_houdini_would_expand(self):
        for text in (code(normal()), code(pack())):
            self.assertFalse(set('$`') & set(text))


class FakeParm(object):
    value = None

    def set(self, value):
        self.value = value

    def keyframes(self):
        return ()

    def unexpandedString(self):
        return self.value


class Link(object):
    def __init__(self, src, out, name):
        self.src, self.out, self.name = src, out, name

    def inputNode(self):
        return self.src

    def inputName(self):  # 17.5: the upstream output (see vop_graph.vop_links)
        return self.out

    def outputName(self):
        return self.name


class FakeVop(object):
    def __init__(self, kind='cop', name='cop'):
        self.kind, self._name, self.kids, self.links, self.code = kind, name, [], {}, FakeParm()

    def createNode(self, kind, name, run_init_scripts=True):
        self.kids.append(FakeVop(kind, name))
        return self.kids[-1]

    def children(self):
        return self.kids

    def node(self, name):
        return [k for k in self.kids if k._name == name][0]

    def name(self):
        return self._name

    def type(self):
        return FakeVop(self.kind, self.kind)

    def parm(self, name):
        return self.code

    def outputNames(self):
        if self.kind == 'global':
            return ('XRES', 'YRES', 'AR', 'R', 'G', 'B', 'A', 'IX', 'IY')
        return tuple('out' + self.links[i].out for i in sorted(self.links))

    def inputNames(self):
        return ('R', 'G', 'B', 'A', 'Cr')

    def setInput(self, slot, src, out):
        name = src.outputNames()[out]
        self.links[slot] = Link(src, name, name if self.kind == 'snippet' else self.inputNames()[slot])

    def inputConnections(self):
        return self.links.values()


class BuildTests(unittest.TestCase):
    def test_build_then_check_and_refuse_changes(self):
        node = validate_textures(pack())['nodes'][-1]
        cop = FakeVop()
        cop_vex.build(cop, node)
        cop_vex.check(cop, node)
        cop.node('snippet_vop').code.value += ' '
        with self.assertRaises(ValueError):
            cop_vex.check(cop, node)
        cop.node('snippet_vop').code.value = cop_vex.snippet(node)
        del cop.node('output_vop').links[3]
        with self.assertRaises(ValueError):
            cop_vex.check(cop, node)

    def test_mask_input_is_off(self):
        node = validate_textures(pack())['nodes'][-1]
        self.assertIn(('maskinput', 'menu', 'off'), cop_build._node_controls(node, 256))


if __name__ == '__main__':
    unittest.main()
