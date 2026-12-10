import os
import unittest

from production_adapter import input_schema
from schema import validate_sop_request
from top_wedge import top_controls, wedge_files


def N(i, t, **p):
    return {'id': i, 'type': t, 'params': p}


BASE = {'nodes': [N('b', 'box'), N('t', 'twist', strength=20.)], 'connections': [{'src': 'b', 'dst': 't', 'input': 0}],
        'output': 't'}
RENDER = {'resolution': [160, 120], 'camera': {'position': [0., 2., 6.], 'look_at': [0., 0., 0.]}}


def job(wedge, **extra):
    return dict(BASE, wedge=wedge, **extra)


class WedgeTests(unittest.TestCase):
    def test_values_files_and_controls(self):
        graph, _ = validate_sop_request(job({'node': 'b', 'parm': 'sizey', 'start': 1, 'end': 3, 'count': 3}))
        spec = graph['wedge']
        self.assertEqual((spec['values'], spec['render'], spec['max_processes']), ([1., 2., 3.], False, 1))
        self.assertEqual(wedge_files(spec), ['geo_0.bgeo.sc', 'geo_1.bgeo.sc', 'geo_2.bgeo.sc'])
        controls = dict(((n, p), v) for n, p, v in top_controls(spec, graph, os.path.abspath('job')))
        self.assertEqual(controls[('w', 'channel1')], '/obj/job_geometry/b/sizey')
        self.assertEqual(controls[('geometry', 'soppath')], '/obj/job_geometry/t')
        self.assertEqual(controls[('localscheduler', 'maxprocs')], 1)
        self.assertNotIn(('render', 'camera'), controls)
        graph, _ = validate_sop_request(job({'node': 't', 'parm': 'strength', 'start': 0, 'end': 90, 'count': 4,
                                             'render': True, 'max_processes': 2}, render=RENDER))
        self.assertEqual(len(wedge_files(graph['wedge'])), 8)
        controls = dict(((n, p), v) for n, p, v in top_controls(graph['wedge'], graph, os.path.abspath('job')))
        self.assertEqual(controls[('render', 'vm_picture')], '$HIP/wedge/render_`@wedgeindex`.png')

    def test_refusals(self):
        ok = {'node': 'b', 'parm': 'sizey', 'start': 1., 'end': 3., 'count': 3}
        bad = [dict(ok, node='zz'), dict(ok, parm='nope'), dict(ok, parm='divrate1'), dict(ok, count=1), dict(ok, count=7),
               dict(ok, end=1.), dict(ok, render=True), dict(ok, max_processes=3), dict(ok, script='x'), dict(ok, start='1')]
        for wedge in bad:
            with self.subTest(wedge=wedge), self.assertRaises(ValueError):
                validate_sop_request(job(wedge))
        keyed = {'keys': [{'node': 'b', 'parm': 'sizey', 'frame': 1}]}
        with self.assertRaises(ValueError):
            validate_sop_request(job(ok, node_ops=keyed))

    def test_schema(self):
        self.assertIn('wedge', input_schema()['properties'])


if __name__ == '__main__':
    unittest.main()
