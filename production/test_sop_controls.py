import copy
import json
import unittest

from schema import validate_sop_request
from sop_controls import require_matches, same_value


class SavedControlsTests(unittest.TestCase):
    def setUp(self):
        self.graph, _ = validate_sop_request({
            'nodes': [{'id': 'first', 'type': 'box', 'params': {}},
                      {'id': 'second', 'type': 'box', 'params': {}},
                      {'id': 'assembled', 'type': 'merge', 'params': {}}],
            'connections': [{'src': 'first', 'dst': 'assembled', 'input': 0},
                            {'src': 'second', 'dst': 'assembled', 'input': 1}],
            'output':'assembled'})
        box = {'type':'box','controls':{'type':'poly','size':[1,1,1],'t':[0,0,0]}}
        self.observed = {'nodes':{'first':box,'second':copy.deepcopy(box),
                                  'assembled':{'type':'merge','controls':{}}},
                         'links':[['assembled',0,'first'],['assembled',1,'second']],
                         'display':'assembled','render':'assembled',
                         'active_sops_unlocked':True,'literal_controls_unlocked':True}

    def test_identical_shapes_still_preserve_input_slots(self):
        require_matches(self.graph, self.observed)
        self.observed['links'][0][2], self.observed['links'][1][2] = 'second','first'
        with self.assertRaisesRegex(ValueError, 'slots'):
            require_matches(self.graph, self.observed)

    def test_checks_actual_tuple_components_and_menu_token(self):
        for name, value in [('t',[0,1,0]), ('t',[0,0]), ('size',[1,1,False]), ('type','mesh')]:
            with self.subTest(name=name,value=value):
                snapshot=copy.deepcopy(self.observed)
                snapshot['nodes']['first']['controls'][name]=value
                with self.assertRaises(ValueError):
                    require_matches(self.graph, snapshot)

    def test_wrong_output_and_incomplete_observations(self):
        for key,val in [('display','first'),('render',None),('active_sops_unlocked',0),
                        ('literal_controls_unlocked',None),('nodes',{}),('links',[])]:
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    require_matches(self.graph, dict(self.observed, **{key:val}))
        with self.assertRaises(ValueError):
            require_matches(self.graph,None)

    def test_numeric_tolerance_and_nonfinite_values(self):
        for value in (0.300000012,0.3):
            self.assertTrue(same_value(value,0.3))
        for value in (0.30001,float('nan'),float('inf'),True,'0.3'):
            self.assertFalse(same_value(value,0.3))
        self.assertFalse(same_value(1.2,1))
