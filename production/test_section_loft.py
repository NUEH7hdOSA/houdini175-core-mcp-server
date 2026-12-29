import json
import math
import os
import shutil
import tempfile
import unittest

import compare_skinned as cs
import file_io
import section_loft as sl
from job_outputs import check_job_outputs, worker_source


def oval(x, y, z, w, d, **more):
    return dict({'at': [x, y, z], 'width': w, 'depth': d}, **more)


TUBE = [oval(0, 0, 0, .2, .1), oval(0, .2, 0, .1, .1), oval(0, .5, 0, .3, .2)]


class Loft(unittest.TestCase):
    def setUp(self):
        self.runs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.runs)

    def run_parts(self, *parts, **more):
        return sl.run(dict({'parts': [dict({'name': 'p%d' % k}, **p) for k, p in enumerate(parts)]}, **more), self.runs)

    def mesh(self, **part):
        spec = sl.validate({'parts': [dict({'name': 'a'}, **part)]})['parts'][0]
        return sl.build(spec)

    def refused(self, path, **part):
        with self.assertRaises(sl.CompareRefused) as caught:
            sl.validate({'parts': [dict({'name': 'a', 'sections': TUBE}, **part)]})
        self.assertEqual(caught.exception.path, path)

    def test_passes_through_every_section_with_the_front_at_z(self):
        mesh, notes = self.mesh(sections=TUBE, sides=16, rows=12)
        self.assertEqual(notes, [])
        for section in TUBE:
            ring = [p for p in mesh.points if abs(p[1] - section['at'][1]) < 1e-9]
            self.assertGreaterEqual(len(ring), 16)
            self.assertAlmostEqual(max(p[0] for p in ring), section['width'] / 2., places=3)
            self.assertAlmostEqual(max(p[2] for p in ring), section['depth'] / 2., places=6)
        self.assertAlmostEqual(mesh.points[0][2], .05)          # the first place is the middle of the front
        self.assertGreater(min(math.hypot(p[0], p[2]) for p in mesh.points[:16 * 13]), .04)     # never narrower than the waist

    def test_closed_quads_facing_outwards_for_every_kind_of_end(self):
        for ends in (['flat', 'flat'], ['round', 'point'], ['point', 'round']):
            for way in (1, -1):
                mesh, _ = self.mesh(sections=[dict(s, at=[c * way for c in s['at']]) for s in TUBE], ends=ends)
                self.assertEqual(sl.state(mesh), {'closed': True, 'wrong_edges': 0})
                self.assertGreater(sl.volume(mesh), 0)
        box, _ = self.mesh(sections=[oval(0, 0, 0, 2, 1, power=20), oval(0, 3, 0, 2, 1, power=20)], sides=64)
        self.assertAlmostEqual(sl.volume(box), 6, delta=.2)

    def test_front_and_back_apart_and_a_drawn_outline_in_either_direction(self):
        mesh, _ = self.mesh(sections=[{'at': [0, y, 0], 'width': .2, 'front': .05, 'back': .15} for y in (0, 1)])
        self.assertAlmostEqual(max(p[2] for p in mesh.points), .05)
        self.assertAlmostEqual(min(p[2] for p in mesh.points), -.15)
        square = [[-.1, -.1], [.1, -.1], [.1, .1], [-.1, .1]]
        for line in (square, square[::-1]):
            mesh, _ = self.mesh(sections=[{'at': [0, y, 0], 'outline': line} for y in (0, 1)])
            self.assertTrue(sl.state(mesh)['closed'])
            self.assertGreater(sl.volume(mesh), .03)

    def test_thickness_closes_a_sleeve_and_a_sheet(self):
        sleeve, _ = self.mesh(sections=TUBE, ends=['open', 'open'], thickness=.005)
        self.assertEqual(sl.state(sleeve), {'closed': True, 'wrong_edges': 0})
        self.assertGreater(sl.volume(sleeve), 0)
        cup, _ = self.mesh(sections=TUBE, ends=['flat', 'open'], thickness=.005)
        self.assertEqual(sl.state(cup), {'closed': True, 'wrong_edges': 0})
        petal = [{'at': [0, y, 0], 'outline': [[-w, 0], [0, .01], [w, 0]]} for y, w in ((0, .01), (.1, .05), (.2, .01))]
        thin, _ = self.mesh(sections=petal, open=True, sides=6)
        self.assertEqual(sl.state(thin), {'closed': False, 'wrong_edges': 0})
        self.assertTrue(all(len(f) == 4 for f in thin.faces))
        thick, _ = self.mesh(sections=petal, open=True, sides=6, thickness=.002)
        self.assertEqual(sl.state(thick), {'closed': True, 'wrong_edges': 0})
        self.assertGreater(sl.volume(thick), 0)

    def test_a_sharp_bend_is_named_and_direction_cures_it(self):
        bent = [oval(0, 0, 0, .3, .3), oval(0, .1, 0, .3, .3), oval(0, .12, .1, .3, .3)]
        _, notes = self.mesh(sections=bent)
        self.assertEqual(len(notes), 1)
        self.assertIn('folds back between sections', notes[0])
        self.assertEqual(self.mesh(sections=bent, direction=[0, 1, 0])[1], [])

    def test_crease_keeps_a_step_sharp(self):
        steps = [oval(0, 0, 0, .1, .1), oval(0, .1, 0, .3, .3, crease=True), oval(0, .2, 0, .1, .1)]
        mesh, _ = self.mesh(sections=steps, rows=8)
        halfway = [p for p in mesh.points if abs(p[1] - .05) < 1e-9]
        self.assertAlmostEqual(max(p[2] for p in halfway), .1, places=6)       # straight lines between two sections

    def test_files_read_back_and_reach_sop_graph_job(self):
        reply = self.run_parts({'sections': TUBE}, {'sections': [dict(s, at=[.5] + s['at'][1:]) for s in TUBE], 'mirror': True}, picture=True)
        self.assertEqual([p['name'] for p in reply['parts']], ['p0', 'p1', 'p1_m'])
        self.assertTrue(all(p['closed'] and p['volume'] > 0 for p in reply['parts']))
        self.assertAlmostEqual(reply['parts'][2]['low'][0], -reply['parts'][1]['high'][0])
        self.assertTrue(reply['_picture'].startswith(b'\x89PNG'))
        glb, obj = reply['files']
        source = {'job': reply['job'], 'sha256': glb['sha256']}
        meshes = cs.read_skinned(cs.source_bytes(source, 'model', self.runs, None)[0])['meshes']
        self.assertEqual(sorted(meshes), ['p0', 'p1', 'p1_m'])
        for m in meshes.values():
            self.assertTrue(all(-1e-6 <= v <= 1 + 1e-6 for v in m['UV']))
        with open(os.path.join(self.runs, reply['job'], 'artifacts', 'export', obj['file'])) as handle:
            text = handle.read().splitlines()
        self.assertEqual([l for l in text if l.startswith('g ')], ['g p0', 'g p1', 'g p1_m'])
        self.assertEqual(sum(l.startswith('v ') for l in text), reply['points'])
        params = {'job': reply['job'], 'sha256': obj['sha256'], 'format': 'obj', 'part': '', 'max_points': 5000}
        node = {'id': 'loft', 'type': 'job_output', 'params': params}
        self.assertEqual(check_job_outputs({'nodes': [node]}, self.runs)[0]['points'], reply['points'])
        self.assertEqual(file_io.display_name(node), 'job_%s.obj' % reply['job'])
        out = os.path.join(self.runs, 'c' * 32, 'artifacts')
        self.assertTrue(os.path.samefile(worker_source(out, reply['job'], obj['sha256'], '', 'obj'), os.path.join(self.runs, reply['job'], 'artifacts', 'export', 'loft.obj')))
        for change in ({'max_points': 10}, {'sha256': 'a' * 64}, {'part': 'x'}, {'format': 'bgeo'}, {'job': 'b' * 32}):
            with self.assertRaises(ValueError):
                check_job_outputs({'nodes': [dict(node, params=dict(params, **change))]}, self.runs)
        with open(os.path.join(self.runs, reply['job'], 'artifacts', 'export', obj['file']), 'a') as handle:
            handle.write('#\n')
        with self.assertRaisesRegex(ValueError, 'changed since'):
            check_job_outputs({'nodes': [node]}, self.runs)

    def test_refusals_name_the_place(self):
        self.refused('parts[0].sides', sides=7)
        self.refused('parts[0].rows', rows=1)
        self.refused('parts[0].thickness', thickness=.01)
        self.refused('parts[0].ends', ends=['flat'])
        self.refused('parts[0].sections[1].at', sections=[TUBE[0], TUBE[0]])
        self.refused('parts[0].sections[0]', sections=[{'at': [0, 0, 0], 'width': 1}, TUBE[1]])
        self.refused('parts[0].sections[0]', open=True)
        self.refused('parts[0].direction', direction=[0, 0, 0])
        with self.assertRaises(sl.CompareRefused):
            sl.validate({'parts': [{'name': 'p%d' % k, 'sections': TUBE, 'sides': 128, 'rows': 128} for k in range(5)]})
        json.dumps(sl.tool_schema())


if __name__ == '__main__':
    unittest.main()
