import copy
import io
import json
import os
import unittest

from anim_spec import CHOPS, INTERPOLATIONS, MAX_FRAME, chop_controls, validate_animation
from production_adapter import input_schema
from schema import validate_sop_request

HERE = os.path.dirname(os.path.abspath(__file__))
with io.open(os.path.join(HERE, 'chop_catalog_parms_175.json'), encoding='utf-8') as handle:
    FIXTURE = json.load(handle)


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


def L(s, d, k=0):
    return {'src': s, 'dst': d, 'input': k}


def K(o, c, *pairs, **extra):
    return dict({'object': o, 'channel': c, 'keys': [{'frame': f, 'value': v} for f, v in pairs]}, **extra)


OBJECTS = ('a', 'b')
WAVE = N('w', 'chop_wave', object='a', channel='ty')


def chops(nodes, links=(), exports=('w',)):
    return {'nodes': nodes, 'connections': list(links), 'exports': list(exports)}


class ChopFixtureTests(unittest.TestCase):
    def test_every_control_exists_in_houdini_17_5(self):
        for kind, entry in CHOPS.items():
            parms = FIXTURE['types'][entry['op']]['parms']
            params = dict((k, s[3] if s[0] != 'ident' else 'a') for k, s in entry['params'].items())
            node = {'id': 'x', 'type': kind, 'params': params}
            for name, mode, value in chop_controls(node, [1, 48]) + [('export', 'text', '/obj')]:
                with self.subTest(kind=kind, parm=name):
                    self.assertIn(name, parms)
                    if mode == 'menu':
                        self.assertIn(value, parms[name]['menu'])
                    if mode == 'tuple':
                        self.assertEqual(len(value), parms[name]['n'])

    def test_menu_params_use_houdini_tokens(self):
        for kind, entry in CHOPS.items():
            for key, (typ, tokens, _, _) in entry['params'].items():
                if typ != 'enum':
                    continue
                for token in tokens:
                    params = dict((k, s[3] if s[0] != 'ident' else 'a') for k, s in entry['params'].items())
                    params[key] = token
                    controls = chop_controls({'id': 'x', 'type': kind, 'params': params}, [1, 48])
                    for name, mode, value in controls:
                        if mode == 'menu':
                            self.assertIn(value, FIXTURE['types'][entry['op']]['parms'][name]['menu'], (kind, name))

    def test_input_counts_match_houdini(self):
        for kind, entry in CHOPS.items():
            lo, hi = FIXTURE['types'][entry['op']]['inputs']
            self.assertTrue(lo <= entry['inputs'] <= hi, kind)


class AnimationValidationTests(unittest.TestCase):
    def test_keys_sorted_and_channels_listed(self):
        anim = validate_animation({'keys': [K('a', 'tx', (48, 1.), (1, 0.), interpolation='ease')],
                                   'chops': chops([WAVE, N('l', 'chop_lag', lag=3.)], [L('w', 'l')], ['l'])}, OBJECTS)
        self.assertEqual([k['frame'] for k in anim['keys'][0]['keys']], [1, 48])
        self.assertEqual(anim['channels'], [['a', 'tx'], ['a', 'ty']])
        self.assertEqual(anim['frame_range'], [1, 48])
        self.assertEqual(anim['render_frame'], 1)

    def test_wave_controls_name_the_object_channel(self):
        anim = validate_animation({'chops': chops([WAVE])}, OBJECTS)
        controls = dict((n, v) for n, _, v in chop_controls(anim['chops']['nodes'][0], anim['frame_range']))
        self.assertEqual(controls['channelname'], 'scene_a:ty')
        self.assertEqual((controls['start'], controls['end'], controls['rate']), (1., 48., 24.))

    def test_merge_and_combine_channels(self):
        nodes = [WAVE, N('v', 'chop_wave', object='b', channel='ty'), N('m', 'chop_merge')]
        anim = validate_animation({'chops': chops(nodes, [L('w', 'm'), L('v', 'm', 1)], ['m'])}, OBJECTS)
        self.assertEqual(anim['channels'], [['a', 'ty'], ['b', 'ty']])
        nodes[2] = N('m', 'chop_combine', operation='mul')
        anim = validate_animation({'chops': chops(nodes, [L('w', 'm'), L('v', 'm', 1)], ['m'])}, OBJECTS)
        self.assertEqual(anim['channels'], [['a', 'ty']])

    def test_export_chop_redirects_one_channel(self):
        nodes = [WAVE, N('e', 'chop_export', object='b', channel='rz')]
        anim = validate_animation({'chops': chops(nodes, [L('w', 'e')], ['e'])}, OBJECTS)
        self.assertEqual(anim['channels'], [['b', 'rz']])
        controls = dict((n, v) for n, _, v in chop_controls(anim['chops']['nodes'][1], anim['frame_range']))
        self.assertEqual((controls['nodepath'], controls['path'], controls['channels']), ('/obj/scene_b', 'rz', '*'))
        merged = [WAVE, N('v', 'chop_wave', object='b', channel='ty'), N('m', 'chop_merge'), N('e', 'chop_export', object='a')]
        bad = [
            chops(merged, [L('w', 'm'), L('v', 'm', 1), L('m', 'e')], ['e']),  # two channels into one export
            chops(nodes, [L('w', 'e')], ['w']),  # export node not exported
            chops(nodes + [N('f', 'chop_math')], [L('w', 'e'), L('e', 'f')], ['e', 'f']),  # export feeds another CHOP
            chops([WAVE, N('e', 'chop_export', object='zz', channel='tx')], [L('w', 'e')], ['e']),
        ]
        for graph in bad:
            with self.subTest(graph=graph), self.assertRaises(ValueError):
                validate_animation({'chops': graph}, OBJECTS)

    def test_refusals(self):
        twice = [WAVE, N('v', 'chop_wave', object='a', channel='ty')]
        bad = [
            {}, {'keys': []}, {'keys': [K('z', 'tx', (1, 0.))]}, {'keys': [K('a', 'px', (1, 0.))]},
            {'keys': [K('a', 'tx', (1, 0.), (1, 2.))]}, {'keys': [K('a', 'tx', (0, 0.))]},
            {'keys': [K('a', 'tx', (MAX_FRAME + 1, 0.))]}, {'keys': [K('a', 'sx', (1, 0.))]},
            {'keys': [K('a', 'tx', (1, 0.), interpolation='cubic()')]},
            {'keys': [K('a', 'tx', (1, '$F'))]}, {'keys': [K('a', 'tx', (1, 0.)), K('a', 'tx', (2, 0.))]},
            {'keys': [K('a', 'ty', (1, 0.))], 'chops': chops([WAVE])},
            {'frame_range': [10, 5], 'chops': chops([WAVE])}, {'render_frame': 99, 'chops': chops([WAVE])},
            {'chops': chops([N('w', 'chop_wave', object='a', channel='ty', expression='$T')])},
            {'chops': chops([N('w', 'chop_export', object='a')])},
            {'chops': chops([N('w', 'chop_wave', object='/obj/cam', channel='ty')])},
            {'chops': chops([WAVE, N('l', 'chop_lag')], [], ['w'])},
            {'chops': chops([WAVE, N('l', 'chop_lag')], [L('w', 'l')], ['w'])},
            {'chops': chops(twice, [], ['w', 'v'])},
            {'chops': chops(twice + [N('m', 'chop_merge')], [L('w', 'm'), L('v', 'm', 1)], ['m'])},
            {'chops': chops([WAVE, N('c', 'chop_limit', min=1., max=1.)], [L('w', 'c')], ['c'])},
            {'chops': chops([N('l', 'chop_lag'), WAVE], [L('w', 'l')], ['l'])},
            {'expression': 'ch("x")', 'chops': chops([WAVE])},
        ]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_animation(copy.deepcopy(value), OBJECTS)
        with self.assertRaises(ValueError):
            validate_animation({'chops': chops([WAVE])}, ())

    def test_interpolations(self):
        for interpolation in INTERPOLATIONS:
            anim = validate_animation({'keys': [K('a', 'tx', (1, 0.), interpolation=interpolation)]}, OBJECTS)
            self.assertEqual(anim['keys'][0]['interpolation'], interpolation)


class AnimationRequestTests(unittest.TestCase):
    def test_request_needs_scene(self):
        request = {'nodes': [{'id': 'g', 'type': 'sphere', 'params': {}}], 'connections': [], 'output': 'g',
                   'animation': {'chops': chops([WAVE])}}
        with self.assertRaises(ValueError):
            validate_sop_request(copy.deepcopy(request))
        request['scene'] = {'objects': [{'id': 'a', 'source': 'g'}]}
        graph, _ = validate_sop_request(request)
        self.assertEqual(graph['animation']['channels'], [['a', 'ty']])

    def test_schema(self):
        schema = input_schema()['properties']['animation']
        self.assertEqual(len(schema['properties']['chops']['properties']['nodes']['items']['oneOf']), len(CHOPS))


if __name__ == '__main__':
    unittest.main()
