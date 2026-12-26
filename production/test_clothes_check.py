"""clothes_check on two small legs with trousers, a loose skirt and an ornament: found, corrected, written and read back."""
import copy
import json
import math
import os
import shutil
import tempfile
import unittest

import clothes_check
import glb_io
import motion_presets
from compare_skinned import CompareRefused, read_skinned, source_bytes
from compare_skinned import run as compare
from motion_check import run as motion_check
from surface_query import Surface
from test_compare_skinned import write
from test_glb_io import chunks

NAMES = ['Hips', 'LeftUpLeg', 'LeftLeg', 'RightUpLeg', 'RightLeg']
HEADS = [(0., 1., 0.), (.1, .9, 0.), (.1, .5, 0.), (-.1, .9, 0.), (-.1, .5, 0.)]


def tube(x, radii, heights, seg=10, caps=True):
    """Rings around a vertical line, outward faces; capped ends when closed."""
    P, T = [], []
    for y, r in zip(heights, radii):
        P += [(x + r * math.cos(2 * math.pi * s / seg), y, r * math.sin(2 * math.pi * s / seg)) for s in range(seg)]
    for k in range(len(heights) - 1):  # heights go down
        for s in range(seg):
            a, b = k * seg + s, k * seg + (s + 1) % seg
            T += [(a, b, b + seg), (a, b + seg, a + seg)]
    if caps:
        for ring, turn in ((0, 1), (len(heights) - 1, -1)):
            centre = len(P)
            P.append((x, heights[ring], 0.))
            T += [(centre, ring * seg + (s + 1) % seg, ring * seg + s)[::turn] for s in range(seg)]
    return P, T


def mesh(name, P, T, follow):
    joints, weights = [], []
    for p in P:
        pairs = follow(p)
        joints += [j for j, _ in pairs] + [0] * (4 - len(pairs))
        weights += [w for _, w in pairs] + [0.] * (4 - len(pairs))
    return {'name': name, 'world': None, 'skinned': True, 'positions': [c for p in P for c in p], 'normals': None, 'uvs': None,
            'indices': [v for t in T for v in t], 'joints': joints, 'weights': weights, 'targets': []}


def leg(p):
    """Thigh above the knee, shin below, blended over 10 cm."""
    first = 1 if p[0] > 0 else 3
    s = min(1., max(0., (.55 - p[1]) / .1))
    return [(first, 1. - s), (first + 1, s)]


STEPS = [.88 - .04 * k for k in range(19)]


def scene(names=NAMES):
    P, T = [], []
    for x in (.1, -.1):
        p, t = tube(x, [.07] * 19, STEPS)
        T += [tuple(v + len(P) for v in f) for f in t]
        P += p
    trousers = tube(.1, [.08] * 14, STEPS[2:16], caps=False)
    skirt = tube(0., [.24] * 10, [.94 - .05 * k for k in range(10)], seg=16, caps=False)
    x, y, z = .1, .7, .09
    box = [(x + a * .02, y + b * .03, z + c * .01) for c in (-1, 1) for b in (-1, 1) for a in (-1, 1)]
    faces = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4), (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
    joints = [{'name': n, 'parent': up, 'world': glb_io.IDENTITY[:12] + h + (1.,)} for n, up, h in zip(names, (None, 0, 1, 0, 3), HEADS)]
    return {'joints': joints, 'meshes': [
        mesh('body', P, T, leg), mesh('trousers', *trousers, follow=lambda p: [(1, 1.)]), mesh('skirt', *skirt, follow=lambda p: [(0, 1.)]),
        mesh('charm', box, faces, lambda p: [(0, 1.)])]}


class ClothesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder, cls.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        cls.data = glb_io.write_glb(scene())
        cls.skin = write(cls.folder, 'legs.glb', cls.data)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)
        shutil.rmtree(cls.runs)

    def check(self, *clothes, **extra):
        return clothes_check.run(dict({'skin': self.skin, 'body': ['body'], 'clothes': list(clothes), 'motions': ['walk'], 'fps': 8}, **extra),
                                 self.runs, self.folder)

    def refused(self, path, *clothes, **extra):
        with self.assertRaises(CompareRefused) as caught:
            self.check(*clothes, **extra)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def test_skin_beside_the_hem_is_no_finding(self):
        flat = lambda p: clothes_check._beyond(p, (0., 0., 0.), (0., 0., 1.))
        self.assertFalse(flat((0., 0., -.01)))
        self.assertFalse(flat((.004, 0., .01)))
        self.assertTrue(flat((0., -.01, .002)))
        P, T = tube(0., [.1, .1, .1], [.2, .1, 0.], caps=False)       # open cloth: its two rings are hems, the middle one is not
        surface = Surface(P, T)
        surface.place(P)
        self.assertEqual(clothes_check._hem(surface)[1], set(surface.weld[v] for v in list(range(10)) + list(range(20, 30))))
        P, T = tube(0., [.1, .1, .1], [.2, .1, 0.])                   # closed: the same rings are its sharp edges
        surface = Surface(P, T)
        surface.place(P)
        edges, corners = clothes_check._hem(surface)
        self.assertEqual(corners, set(surface.weld[v] for v in list(range(10)) + list(range(20, 30))))
        face = next(t for t, ring in enumerate(surface.triangles) if sum(surface.weld[v] in corners for v in ring) == 1)
        shares = [float(surface.weld[v] in corners) for v in surface.triangles[face]]
        self.assertTrue(clothes_check._on_hem(surface, face, shares, (edges, corners)))
        self.assertFalse(clothes_check._on_hem(surface, face, [1. - s for s in shares], (edges, corners)))
        self.assertFalse(clothes_check._on_hem(surface, face, (.4, .3, .3), (edges, corners)))

    def test_heavy_meshes_lower_the_usual_fps(self):
        times = lambda **extra: self.check('trousers', **extra)
        usual = times(fps=None)
        limit = clothes_check.MAX_WORK
        try:
            vertices = 19 * 10 * 2 + 4 + 14 * 10
            clothes_check.MAX_WORK = vertices * (usual['times_checked'] - 1)
            lowered = times(fps=None)
            self.assertLess(lowered['settings']['fps'], usual['settings']['fps'])
            self.assertIn('fps was lowered', lowered['note'])
            self.refused('', 'trousers', fps=12)
        finally:
            clothes_check.MAX_WORK = limit

    def test_trousers_are_found_corrected_and_checked_again(self):
        report = self.check('trousers', fix={'name': 'new', 'hide': 'none'})
        self.assertFalse(report['ok'])
        found, fix = report['clothes'][0], report['fix']
        self.assertGreater(found['inside_body']['vertices'] + found['body_showing']['vertices'], 10)
        self.assertGreater(max(found['inside_body']['deepest']['value'], found['body_showing']['largest']['value']), .02)
        self.assertEqual(found['under_the_body_at_rest'], 0)
        self.assertTrue(report['times_with_findings'])
        self.assertTrue(fix['written'] and fix['ok'], fix)
        self.assertEqual((fix['after']['inside_body'], fix['after']['body_showing'], fix['hidden_body_faces']), (0, 0, {}))
        self.assertLess(fix['largest_move_at_rest'], 1e-6)
        # the new file is a source for the other checks; only weights of the trousers differ, and not those near the hip
        new = {'job': fix['job'], 'sha256': fix['sha256']}
        self.assertTrue(clothes_check.run({'skin': new, 'body': ['body'], 'clothes': ['trousers'], 'motions': ['walk'], 'fps': 8}, self.runs)['ok'])
        self.assertEqual(motion_check({'skin': new, 'motion': {'joints': ['Hips'], 'times': [0], 'matrices': [list(glb_io.IDENTITY)]}},
                                      self.runs)['motion']['times'], 1)
        differ = compare({'base': self.skin, 'target': new}, self.runs, self.folder)
        self.assertEqual(differ['meshes_over_tolerance'], ['trousers'])
        old, now = read_skinned(self.data), read_skinned(source_bytes(new, 'skin', self.runs)[0])
        self.assertEqual(old['meshes']['trousers']['influences'][0], now['meshes']['trousers']['influences'][0])
        self.assertEqual(old['meshes']['trousers']['P'], now['meshes']['trousers']['P'])
        for pairs in now['meshes']['trousers']['influences']:
            self.assertAlmostEqual(sum(pairs.values()), 1., places=6)
        with self.assertRaises(CompareRefused):
            source_bytes(dict(new, sha256='0' * 64), 'skin', self.runs)

    def test_covered_faces_are_taken_out_and_nothing_else(self):
        report = self.check('trousers', fix={'weights': False, 'margin': .03})
        fix = report['fix']
        self.assertTrue(fix['written'], fix)
        self.assertGreater(fix['hidden_body_faces']['body'], 10)
        self.assertLess(fix['after']['body_showing'], fix['before']['body_showing'])
        old = read_skinned(self.data, True)['meshes']
        new = read_skinned(source_bytes({'job': fix['job'], 'sha256': fix['sha256']}, 'skin', self.runs)[0], True)['meshes']
        faces = lambda m: [tuple(m['triangles'][k:k + 3]) for k in range(0, len(m['triangles']), 3)]
        gone = set(faces(old['body'])) - set(faces(new['body']))
        self.assertEqual(len(gone), fix['hidden_body_faces']['body'])
        self.assertFalse(set(faces(new['body'])) - set(faces(old['body'])))
        for y in [old['body']['P'][3 * v + 1] for f in gone for v in f]:  # never outside the trousers or at a hem
            self.assertTrue(STEPS[15] + .03 <= y <= STEPS[2] - .03, y)
        self.assertTrue(all(old['body']['P'][3 * v] > 0 for f in gone for v in f))
        self.assertEqual(old['trousers']['influences'], new['trousers']['influences'])

    def test_a_leg_that_went_through_loose_cloth_is_noticed(self):
        report = self.check('skirt', motions=['squat'])
        self.assertGreater(report['clothes'][0]['inside_body']['passed_through'], 5)
        fixed = self.check('skirt', motions=['walk'], fix={})
        before, after = fixed['fix']['before'], fixed['fix']['after']
        self.assertLess(after['inside_body'], before['inside_body'] / 2.)

    def test_worse_is_a_motion_that_passed_or_a_deeper_place(self):
        row = lambda motion, deepest, mesh='skirt': {'motion': motion, 'time': 0., 'clothes': [
            {'mesh': mesh, 'inside_body': 1, 'deepest': deepest, 'body_showing': 0, 'largest': 0.}]}
        before = [row('squat', .076), {'motion': 'walk', 'time': 0.}]
        judge = lambda *after: [w['motion'] for w in clothes_check._worse(before, list(after), 'skirt', .002)]
        self.assertEqual(judge(row('squat', .05), row('squat', .0761)), [])
        self.assertEqual(judge(row('squat', .05), row('squat', .080)), ['squat'])
        self.assertEqual(judge(row('squat', .05), row('walk', .003)), ['walk'])
        self.assertEqual(judge(row('walk', .003, 'trousers')), [])

    def test_a_fix_that_would_break_a_passing_motion_is_not_used(self):
        judged = clothes_check._worse
        try:  # the skirt's changes are said to break walking; the trousers' are not
            clothes_check._worse = lambda before, after, mesh, tolerance: [
                {'mesh': mesh, 'motion': 'walk', 'passed_before': True, 'deepest_before': 0., 'deepest_after': .026}] if (
                    mesh == 'skirt' and clothes_check._by_motion(before, mesh) != clothes_check._by_motion(after, mesh)) else []
            alone = self.check('skirt', fix={'hide': 'none'})['fix']
            both = self.check('trousers', 'skirt', fix={'hide': 'none'})['fix']
        finally:
            clothes_check._worse = judged
        self.assertFalse(alone['written'])
        self.assertEqual([w['motion'] for w in alone['not_used']['motions']], ['walk'])
        self.assertTrue(both['written'], both)
        self.assertEqual([w['changed_vertices'] > 0 for w in both['weights']], [True, False])
        self.assertNotIn('not_used', self.check('trousers', fix={'hide': 'none'})['fix'])

    def test_two_small_cuts_are_not_one_wide_cut(self):
        left, right = [(-.07 + .01 * k, 0., 0.) for k in range(3)], [(.05 + .01 * k, 0., 0.) for k in range(3)]
        self.assertEqual(clothes_check._cuts(left + right, .02), [0, 0, 0, 3, 3, 3])
        self.assertEqual(clothes_check._cuts(left + right, .11), [0] * 6)
        self.assertEqual(clothes_check._cuts([], .02), [])

    def test_hard_ornament_keeps_its_shape(self):
        fix = self.check({'mesh': 'charm', 'rigid': True}, fix={'hide': 'none'})['fix']
        self.assertTrue(fix['written'] and fix['ok'], fix)
        self.assertAlmostEqual(fix['after']['largest_stretch'], 1., places=5)
        charm = read_skinned(source_bytes({'job': fix['job'], 'sha256': fix['sha256']}, 'skin', self.runs)[0])['meshes']['charm']
        self.assertTrue(all(p == charm['influences'][0] for p in charm['influences']))
        self.assertGreater(charm['influences'][0]['LeftUpLeg'], .5)

    def test_nothing_is_written_when_nothing_fails(self):
        before = set(os.listdir(self.runs))
        still = {'joints': NAMES, 'times': [0], 'matrices': [[list(glb_io.IDENTITY[:12] + h + (1.,)) for h in HEADS]]}
        report = self.check('trousers', motions=[still], fix={})
        self.assertTrue(report['ok'])
        self.assertFalse(report['fix']['written'])
        self.assertEqual(set(os.listdir(self.runs)), before)

    def test_clothes_that_were_not_judged_do_not_pass(self):
        sunk = scene()
        sunk['meshes'][3]['positions'] = [c - .09 * (k % 3 == 2) for k, c in enumerate(sunk['meshes'][3]['positions'])]
        report = self.check('charm', skin=write(self.folder, 'sunk.glb', glb_io.write_glb(sunk)), fix={})
        self.assertEqual((report['ok'], report['clothes'][0]['judged_vertices']), (False, 0))
        self.assertEqual(report['clothes'][0]['inside_body']['vertices'], 0)
        self.assertIn('mostly_not_judged', report['findings'])
        self.assertIn('at rest first', report['fix']['reason'])

    def test_bones_of_its_own_are_left_alone(self):
        chained = scene()
        chained['joints'].append({'name': 'swing', 'parent': 0, 'world': glb_io.IDENTITY})
        trousers = chained['meshes'][1]
        trousers['joints'] = [5 if k % 4 == 0 else j for k, j in enumerate(trousers['joints'])]
        skin = write(self.folder, 'chain.glb', glb_io.write_glb(chained))
        report = self.check('trousers', skin=skin, fix={'hide': 'none'})
        self.assertIn('clothes_with_own_bones', report['findings'])
        self.assertFalse(report['fix']['written'])
        self.assertTrue(self.check({'mesh': 'trousers', 'change_own_bones': True}, skin=skin, fix={'hide': 'none'})['fix']['written'])

    def test_static_mesh_below_a_joint(self):
        hung = scene()
        charm = hung['meshes'][3]
        charm.update(skinned=False, world=glb_io.IDENTITY)
        document, rest = chunks(glb_io.write_glb(hung))
        index = next(k for k, n in enumerate(document['nodes']) if 'mesh' in n and document['meshes'][n['mesh']]['name'] == 'charm')
        self.refused('clothes[0].mesh', 'charm', skin=write(self.folder, 'loose.glb', glb_io.write_glb(hung)))
        hips = next(k for k, n in enumerate(document['nodes']) if n.get('name') == 'Hips')
        for node in document['nodes'] + document['scenes']:
            for key in ('children', 'nodes'):
                if index in node.get(key, []):
                    node[key].remove(index)
        document['nodes'][hips]['children'].append(index)
        document['nodes'][index].pop('matrix', None)
        document['nodes'][index]['translation'] = [-c for c in HEADS[0]]
        from test_glb_io import rebuild
        report = self.check('charm', skin=write(self.folder, 'hung.glb', rebuild(document, rest)), fix={'hide': 'none'})
        self.assertFalse(report['ok'])
        self.assertFalse(report['fix']['written'])
        self.assertIn('hangs below one joint', report['fix']['warnings'][0])

    def test_refusals(self):
        self.assertIn('trousers', self.refused('clothes[0].mesh', 'coat'))
        self.refused('clothes[0]', 'body')
        self.refused('clothes[0].materials', {'mesh': 'trousers', 'materials': ['red']})
        self.refused('motions[1]', 'trousers', motions=['walk', 'fly'])
        self.refused('motions[0].animation', 'trousers', motions=[{'animation': 'none'}])
        self.refused('motions', 'trousers', motions=['walk', 'jump', 'squat', 'bend'], fps=60)
        self.refused('fix.hide', 'trousers', fix={'hide': 'all'})
        self.refused('fix.name', 'trousers', fix={'name': '../x'})
        self.refused('joints.thigh_l', 'trousers', joints={'thigh_l': 'Nope'})
        self.refused('tolerance', 'trousers', tolerance=5)


class MotionPresetTests(unittest.TestCase):
    def read(self, names):
        return read_skinned(glb_io.write_glb(scene(names)))

    def test_usual_names_of_several_tools_are_found(self):
        for names in (NAMES, ['mixamorig:' + n for n in NAMES], ['pelvis', 'thigh_l', 'calf_l', 'thigh_r', 'calf_r'],
                      ['hips', 'thigh.L', 'shin.L', 'thigh.R', 'shin.R'],
                      ['J_Bip_C_Hips', 'J_Bip_L_UpperLeg', 'J_Bip_L_LowerLeg', 'J_Bip_R_UpperLeg', 'J_Bip_R_LowerLeg'],
                      ['Bip001 Pelvis', 'Bip001 L Thigh', 'Bip001 L Calf', 'Bip001 R Thigh', 'Bip001 R Calf']):
            got = motion_presets.roles(self.read(names))
            self.assertEqual([got[r] for r in ('thigh_l', 'shin_l', 'thigh_r', 'shin_r')], names[1:], names)

    def test_unknown_names_are_asked_for(self):
        read = self.read(['a', 'b', 'c', 'd', 'e'])
        with self.assertRaises(CompareRefused) as caught:
            motion_presets.roles(read)
        self.assertEqual(caught.exception.path, 'joints')
        given = {'thigh_l': 'b', 'shin_l': 'c', 'thigh_r': 'd', 'shin_r': 'e'}
        self.assertEqual(motion_presets.roles(read, given), given)
        with self.assertRaises(CompareRefused):
            motion_presets.roles(read, dict(given, shin_l='e'))

    def test_knee_goes_forward_and_shin_back_whichever_way_the_model_faces(self):
        for turn in (1., -1.):
            legs = scene()
            for joint in legs['joints']:  # facing -Z: left is at -X
                x, y, z = joint['world'][12:15]
                joint['world'] = joint['world'][:12] + (turn * x, y, turn * z, 1.)
            read = read_skinned(glb_io.write_glb(legs))
            times, frames = motion_presets.sample(read, 'squat', motion_presets.roles(read), 10)
            self.assertEqual((len(times), times[-1]), (15, 1.4))
            low = frames[7]
            hip, knee = low['LeftUpLeg'][12:15], low['LeftLeg'][12:15]
            self.assertGreater(turn * (knee[2] - hip[2]), .35)
            self.assertAlmostEqual(math.dist(hip, knee), .4, places=6)
            for name, world in frames[0].items():
                self.assertTrue(all(abs(a - b) < 1e-9 for a, b in zip(world, read['joints'][name]['world'])), name)


class SurfaceTests(unittest.TestCase):
    def test_sides_and_distances_of_a_box(self):
        P = [(float(x), float(y), float(z)) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
        T = [(0, 2, 3), (0, 3, 1), (4, 5, 7), (4, 7, 6), (0, 1, 5), (0, 5, 4), (2, 6, 7), (2, 7, 3), (0, 4, 6), (0, 6, 2), (1, 3, 7), (1, 7, 5)]
        box = Surface(P, T)
        box.place(P, .3)
        for p, distance, side in (((.5, .5, .9), .1, -1), ((.5, .5, 1.2), .2, 1), ((1.1, 1.1, 1.1), .1 * math.sqrt(3), 1),
                                  ((.95, .95, .95), .05, -1), ((1.1, .5, 1.1), .1 * math.sqrt(2), 1), ((-.2, .5, .5), .2, 1)):
            got = box.nearest(p, 5.)
            self.assertAlmostEqual(got[0], distance)
            self.assertEqual(got[3], side, p)
        self.assertIsNone(box.nearest((3., 3., 3.), .5))
        lid = Surface(P, T[:2])
        lid.place(P, .3)
        self.assertEqual(lid.nearest((-.5, .5, .1), 5.)[3], 0)


if __name__ == '__main__':
    unittest.main()
