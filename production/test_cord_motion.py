"""cord_motion: the solver against theory, the middle line of cords and braids, and a figure whose cords swing while it walks."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import clothes_check
import cord_motion
import cord_shape
import cord_solver
import glb_io
from compare_skinned import CompareRefused, read_skinned, source_bytes
from test_clothes_check import mesh, scene
from test_compare_skinned import write

STILL = (0., 0., 0., 1.)


def rope(place, count, radius, seg=6, flat=None, start=0):
    """A closed tube around place(0..1), its rings across the y axis or whatever way it goes."""
    centres, P, T = [place(k / count) for k in range(count + 1)], [], []
    for k, c in enumerate(centres):
        a, b = centres[max(k - 1, 0)], centres[min(k + 1, count)]
        t = [y - x for x, y in zip(a, b)]
        size = math.sqrt(sum(v * v for v in t))
        t = [v / size for v in t]
        u = [-t[1], t[0], 0.] if abs(t[2]) < .9 else [1., 0., 0.]
        size = math.sqrt(sum(v * v for v in u))
        u = [v / size for v in u]
        w = [t[1] * u[2] - t[2] * u[1], t[2] * u[0] - t[0] * u[2], t[0] * u[1] - t[1] * u[0]]
        for s in range(seg):
            f, g = radius * math.cos(2 * math.pi * s / seg), (flat or radius) * math.sin(2 * math.pi * s / seg)
            P.append(tuple(c[n] + f * u[n] + g * w[n] for n in range(3)))
    for k in range(count):
        for s in range(seg):
            a, b = k * seg + s, k * seg + (s + 1) % seg
            T += [(a, b, b + seg), (a, b + seg, a + seg)]
    for ring, turn in ((0, -1), (count, 1)):
        P.append(centres[ring])
        T += [(len(P) - 1, ring * seg + s, ring * seg + (s + 1) % seg)[::turn] for s in range(seg)]
    return P, [tuple(v + start for v in t) for t in T]


def joined(*things):
    P, T = [], []
    for thing in things:
        p, t = rope(*thing[0], **dict(thing[1], start=len(P)))
        P, T = P + p, T + t
    return P, T


def braid(top, length, radius, turns=3.5):
    strand = lambda n: lambda s: (top[0] + 1.15 * radius * math.sin(2 * math.pi * (s * turns + n / 3)), top[1] - s * length, top[2] + .6 * radius * math.sin(4 * math.pi * (s * turns + n / 3)))
    return joined(*[((strand(n), 40, .55 * radius), {}) for n in range(3)])


def figure():
    """The legs of test_clothes_check with two cords, one with a bead, in front of the thighs, a braid behind them and a ribbon."""
    value = scene()
    down = lambda x, z, top, length: lambda s: (x, top - s * length, z)
    cords = joined(((down(.09, .085, .95, .3), 16, .004), {}), ((down(.09, .085, .647, .02), 2, .009), {}), ((down(-.1, .085, .95, .3), 16, .004), {}))
    value['meshes'] = [value['meshes'][0], mesh('cords', *cords, follow=lambda p: [(0, 1.)]), mesh('braid', *braid((.1, .95, -.11), .4, .012), follow=lambda p: [(0, 1.)]),
                       mesh('ribbon', *joined(((down(-.1, -.08, .95, .35), 14, .012), {'flat': .0005})), follow=lambda p: [(0, 1.)])]
    return value


class SolverTests(unittest.TestCase):
    def world(self, *cords, **more):
        return cord_solver.World(list(cords), lambda t: [(c.rest[0], STILL, c.rest[-1] if c.both else None) for c in cords], **more)

    def test_a_level_cord_sags_as_a_beam(self):
        for stiffness, long in ((.2, .1), (.1, .06)):
            cord = cord_solver.Cord([(long * k / 6, 0., 0.) for k in range(7)], [.002] * 7, stiffness)
            self.world(cord, damping=8.).run(0., 2.5, 60, 5)
            self.assertAlmostEqual(-cord.Y[-1] / (long ** 4 / (8 * stiffness ** 3)), 1., delta=.06)

    def test_a_limp_cord_swings_as_a_hanging_chain_and_keeps_its_length(self):
        bessel = lambda x: sum((-1) ** k * (x / 2) ** (2 * k) / math.factorial(k) ** 2 for k in range(15))
        long, count = .4, 8
        points = [(.04 * bessel(2.4048 * math.sqrt(1 - k / count)), -long * k / count, 0.) for k in range(count + 1)]
        cord = cord_solver.Cord(points, [.002] * (count + 1), .0001)
        world, last, zero = self.world(cord, damping=0.), cord.X[-1], []
        for n in range(720):
            world.run(n / 240, (n + 1) / 240, 1, 2)
            if last * cord.X[-1] < 0:
                zero.append(n / 240)
            last = cord.X[-1]
        period = 2 * (zero[-1] - zero[0]) / (len(zero) - 1)
        self.assertAlmostEqual(period / (2 * math.pi / (1.2024 * math.sqrt(9.81 / long))), 1., delta=.03)
        for k, l in enumerate(cord.length):
            self.assertAlmostEqual(math.dist((cord.X[k], cord.Y[k], cord.Z[k]), (cord.X[k + 1], cord.Y[k + 1], cord.Z[k + 1])) / l, 1., places=5)

    def test_a_bent_cord_turns_with_its_root_and_keeps_its_bend(self):
        points = [(.1 * math.sin(k * .25), -.1 * (1 - math.cos(k * .25)), 0.) for k in range(7)]
        cord = cord_solver.Cord(points, [.002] * 7, .3)
        half = math.radians(45)
        turn = (0., math.sin(half), 0., math.cos(half))                # a quarter turn about y
        world = cord_solver.World([cord], lambda t: [(points[0], cord_solver.between(STILL, turn, min(t, 1.)), None)], gravity=0., damping=6.)
        world.run(0., 3., 60, 4)
        for k, p in enumerate(points):
            self.assertLess(math.dist((cord.X[k], cord.Y[k], cord.Z[k]), cord_solver.turned(turn, p)), .003)

    def test_cords_stay_apart(self):
        one = cord_solver.Cord([(0., -.05 * k, 0.) for k in range(6)], [.01] * 6, .02)
        other = cord_solver.Cord([(.05, -.05 * k, .001) for k in range(6)], [.01] * 6, .02)
        world = cord_solver.World([one, other], lambda t: [((0., 0., 0.), STILL, None), ((.05 - .05 * min(t, 1.) + .0205 * min(t, 1.), 0., .001), STILL, None)])
        world.run(0., 1.5, 90, 5)
        self.assertGreater(min(cord_solver.gap(one, k, other, m)[0] for k in range(5) for m in range(5)), .0185)


class ShapeTests(unittest.TestCase):
    def found(self, P, T, together=False):
        places, triangles, _ = cord_shape.welded(P, T)
        groups = cord_shape.pieces(len(places), triangles)
        members = sorted(k for g in groups for k in g) if together else groups[0]
        return places, triangles, cord_shape.middle(places, triangles, members, together, None)

    def test_the_middle_of_a_tube_a_braid_and_a_ribbon(self):
        bent = lambda s: (.1 * (1 - math.cos(1.5 * s)), 1 - .3 * s, 0.)
        places, _, (line, along, width) = self.found(*rope(bent, 20, .01, seg=8))
        self.assertAlmostEqual(line.length, .3215, delta=.004)
        self.assertLess(math.dist(line.place(0.), bent(0.)), .003)
        self.assertLess(math.dist(line.place(line.length), bent(1.)), .003)
        self.assertAlmostEqual(width, .02, delta=.001)
        radius, sides = cord_shape.thickness(places, along, line, 6)
        self.assertIsNone(sides)
        self.assertAlmostEqual(radius[3], .01, delta=.001)
        _, _, (line, _, _) = self.found(*braid((0., 1., 0.), .4, .012), together=True)
        self.assertAlmostEqual(line.length, .4, delta=.01)
        self.assertLess(max(math.hypot(p[0], p[2]) for p in line.places), .003)
        places, _, (line, along, _) = self.found(*rope(lambda s: (0., 1 - .3 * s, 0.), 12, .015, flat=.0005))
        radius, sides = cord_shape.thickness(places, along, line, 6)
        self.assertLess(max(radius), .001)
        self.assertAlmostEqual(math.hypot(*sides[3]), .015, delta=.001)

    def test_a_bead_is_no_cord(self):
        self.assertIsNone(self.found(*rope(lambda s: (0., 1 - .02 * s, 0.), 3, .009))[2])

    def test_shares_add_up(self):
        for k in range(41):
            row = cord_shape.shares(k / 40, 1., 5)
            self.assertAlmostEqual(sum(w for _, w in row), 1.)
            self.assertTrue(all(-1 <= b < 5 for b, _ in row))
        self.assertEqual(cord_shape.shares(1., 1., 5), [(4, 1.)])


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder, cls.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.addClassCleanup(shutil.rmtree, cls.runs)
        cls.data = glb_io.write_glb(figure())
        cls.skin = write(cls.folder, 'legs.glb', cls.data)
        cls.args = {'skin': cls.skin, 'body': ['body'], 'cords': ['cords', {'mesh': 'braid', 'together': True, 'stiffness': .1}, {'mesh': 'ribbon', 'links': 6}], 'motions': ['walk', 'squat'], 'after': .5}
        cls.reply = cord_motion.run(cls.args, cls.runs, cls.folder)
        cls.made = {'job': cls.reply['job'], 'sha256': cls.reply['sha256']}
        cls.new, _ = source_bytes(cls.made, 'skin', cls.runs)

    def refused(self, path, **more):
        with self.assertRaises(CompareRefused) as caught:
            cord_motion.run(dict(self.args, **more), self.runs, self.folder)
        self.assertEqual(caught.exception.path, path, str(caught.exception))
        return str(caught.exception)

    def test_cords_leave_the_body_and_swing(self):
        reply = self.reply
        self.assertGreater(reply['before']['inside_body'], 40)
        self.assertLess(reply['after']['inside_body'], .3 * reply['before']['inside_body'])
        self.assertGreater(reply['cords'][0]['held_end_in_body'], 3)        # the raised thighs swallow the place it hangs from
        self.assertNotIn('held_end_in_body', reply['cords'][2])
        self.assertEqual([c['cord'] for c in reply['cords']], ['cord_1', 'cord_2', 'cord_3', 'cord_4'])
        self.assertEqual(reply['pieces_carried'], 1)
        self.assertEqual([c.get('flat', False) for c in reply['cords']], [False, False, False, True])
        self.assertTrue(all(c['touches_body'] and c['tip_moves'] > .01 for c in reply['cords'][:2]))
        self.assertEqual([(m['label'], m['loop']) for m in reply['motions']], [('walk', True), ('squat', False)])
        self.assertEqual(reply['animations'], ['walk_cord', 'squat_cord'])
        again = clothes_check.run(dict(reply['look'], clothes=['cords'], motions=[{'animation': 'walk_cord'}]), self.runs, self.folder)
        self.assertEqual(again['ok'], True, again['clothes'])

    def test_the_file_keeps_everything_else(self):
        old, new = clothes_check._load(self.data), clothes_check._load(self.new)
        for name, was in old['meshes'].items():
            self.assertEqual((was['P'], was['triangles']), (new['meshes'][name]['P'], new['meshes'][name]['triangles']))
        self.assertEqual(old['meshes']['body']['influences'], new['meshes']['body']['influences'])
        for name in ('cords', 'braid', 'ribbon'):                      # at rest nothing has moved
            part = clothes_check.Part(new, [{'mesh': name, 'materials': None}], 'body')
            self.assertLess(max(math.dist(a, row[0]) for a, row in zip(part.rest, part.rows)), 1e-5)
        added = [j for j in new['joints'] if j not in old['joints']]
        self.assertEqual(len(added), sum(c['bones'] for c in self.reply['cords']))
        self.assertEqual(new['joints']['cord_1_1']['parent'], 'Hips')

    def test_a_loop_closes_and_a_motion_that_ends_is_held(self):
        import motion_check
        read = read_skinned(self.new)
        times, frames, _ = motion_check._animated(read, {'motion': {'animation': 'walk_cord'}, 'fps': 30}, read)
        for joint in frames[0]:
            self.assertLess(max(abs(a - b) for a, b in zip(frames[0][joint], frames[-1][joint])), 1e-4, joint)
        times, frames, _ = motion_check._animated(read, {'motion': {'animation': 'squat_cord'}, 'fps': 30}, read)
        self.assertAlmostEqual(times[-1], 1.4 + .5, delta=.04)
        self.assertLess(max(abs(a - b) for a, b in zip(frames[-1]['LeftLeg'], frames[-10]['LeftLeg'])), 1e-6)

    def test_joints_the_file_has_already(self):
        reply = cord_motion.run({'skin': self.made, 'body': ['body'], 'chains': ['cord_1_1', {'joint': 'cord_3_1', 'radius': .014}], 'motions': ['walk'], 'prefix': 'again'}, self.runs, self.folder)
        self.assertEqual([(c['cord'], c['parent']) for c in reply['cords']], [('cord_1_1', 'Hips'), ('cord_3_1', 'Hips')])
        self.assertEqual(reply['animations'], ['walk_again'])
        self.assertEqual(reply['cords'][0]['bones'], self.reply['cords'][0]['bones'])
        self.assertLess(abs(reply['cords'][0]['length'] - self.reply['cords'][0]['length']), .035)       # with the bead
        new, old = clothes_check._load(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'skin', self.runs)[0]), clothes_check._load(self.new)
        self.assertEqual(set(new['joints']), set(old['joints']))
        self.assertEqual(new['meshes']['cords']['influences'], old['meshes']['cords']['influences'])

    def test_both_ends_held(self):
        reply = cord_motion.run({'skin': self.skin, 'body': ['body'], 'cords': [{'mesh': 'ribbon', 'held': 'both'}], 'motions': ['walk']}, self.runs, self.folder)
        self.assertEqual(reply['cords'][0]['end'], 'Hips')
        self.assertLess(reply['cords'][0]['tip_moves'], 1e-3)

    def test_strands_and_refusals(self):
        reply = cord_motion.run(dict(self.args, cords=['braid'], motions=['walk']), self.runs, self.folder)
        self.assertIn('together', ' '.join(reply['warnings']))
        for path, more in (('cords[0].mesh', {'cords': ['tail']}), ('cords[0].links', {'cords': [{'mesh': 'cords', 'links': 1}]}), ('cords[0].parent', {'cords': [{'mesh': 'cords', 'parent': 'Tail'}]}),
                           ('chains[0].joint', {'chains': ['Tail']}), ('chains[0].joint', {'chains': ['Hips']}), ('cords', {'cords': []}), ('motions', {'motions': ['walk'] * 5}), ('prefix', {'prefix': '1'}),
                           ('name', {'name': '../x'}), ('after', {'after': 9}), ('loop', {'loop': 1}), ('', {'wind': 1}), ('cords[1]', {'cords': ['cords', 'cords']}),
                           ('cords[0].stiffness', {'cords': [{'mesh': 'cords', 'stiffness': -1}]})):
            self.refused(path, **more)
        value = scene()
        skin = write(self.folder, 'skirt.glb', glb_io.write_glb(value))
        self.assertIn('cloth_motion_job', self.refused('cords[0]', skin=skin, cords=['skirt']))

    def test_the_record(self):
        with open(os.path.join(self.runs, self.reply['job'], cord_motion.RECORD), encoding='utf-8') as handle:
            record = json.load(handle)
        self.assertEqual((record['sha256'], record['request']), (hashlib.sha256(self.new).hexdigest(), self.args))


if __name__ == '__main__':
    unittest.main()
