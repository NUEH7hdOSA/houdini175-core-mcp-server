"""hair_locks: closed locks that point outwards, blended around the head, kept out of it, and usable by the other tools."""
import collections
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest

import character_rig
import hair_check
import hair_fit
import hair_locks
import look_mesh
import picture_compare
import reply_text
import request_patch
from compare_skinned import CompareRefused, read_skinned, source_bytes
from test_character_rig import figure, glb

CENTER = (0., 1.65, .01)
SHORT = {'name': 'short', 'path': [[.02, 1.76, .02], [.06, 1.74, .05], [.1, 1.62, .07]], 'width': .04, 'thickness': .012}


def volume(points, triangles):
    total = 0.
    for t in triangles:
        a, b, c = (points[v] for v in t)
        total += sum(p * q for p, q in zip(a, hair_locks._cross(b, c))) / 6.
    return total


class LockTests(unittest.TestCase):
    def lock(self, **extra):
        path = [tuple(p) for p in SHORT['path']]
        return dict(dict((k, d) for k, (_, _, d) in hair_locks.SHAPE.items()), path=path, **extra)

    def test_closed_and_facing_out(self):
        for tip in (0., .5):
            for sides in (3, 6, 9):
                lock = self.lock(tip=tip, twist=90.) if tip else self.lock(tip=tip)
                path = hair_locks.smooth_path(lock['path'], 9)
                points, uv, triangles, twin = hair_locks.tube(lock, path, CENTER, sides, 8)
                self.assertEqual(len(points), len(uv))
                edges = collections.Counter()
                for t in triangles:
                    t = [twin.get(v, v) for v in t]
                    edges.update(zip(t, t[1:] + t[:1]))
                self.assertTrue(all(n == 1 and edges[b, a] == 1 for (a, b), n in edges.items()))
                self.assertGreater(volume(points, triangles), 0)
                self.assertTrue(all(0 <= u <= 1 and 0 <= v <= 1 for u, v in uv))

    def test_the_flat_side_turns_away_from_the_head(self):
        path = hair_locks.smooth_path([(0., 1.76, .05), (0., 1.65, .12), (0., 1.4, .13), (0., 1.2, .13)], 12)
        for p, across, outward in hair_locks.frames(path, CENTER)[4:]:
            self.assertGreater(outward[2], .8)
            self.assertLess(abs(across[2]), .2)

    def test_blended_locks_go_around_the_head(self):
        one, two = self.lock(), self.lock()
        one['path'], two['path'] = [(.1, 1.65, .01), (.1, 1.4, .01)], [(0., 1.65, -.09), (0., 1.4, -.09)]
        middle = hair_locks.blend(one, two, .5, CENTER)['path']
        for p in middle:
            self.assertAlmostEqual(math.hypot(p[0], p[2] - .01), .1, places=4)
        self.assertAlmostEqual(middle[-1][1], 1.4, places=4)


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.body = figure('a')

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.folder, self.runs = os.path.join(self.root, 'in'), os.path.join(self.root, 'runs')
        os.makedirs(self.folder)
        os.makedirs(self.runs)
        data = glb({'body': self.body})
        with open(os.path.join(self.folder, 'body.glb'), 'wb') as out:
            out.write(data)
        self.head = {'file': 'body.glb', 'sha256': hashlib.sha256(data).hexdigest()}

    def make(self, **args):
        return hair_locks.run(json.loads(json.dumps(dict({'center': CENTER, 'locks': [SHORT]}, **args))), self.runs, self.folder)

    def refused(self, path, **args):
        with self.assertRaises(CompareRefused) as caught:
            self.make(**args)
        self.assertEqual(caught.exception.path, path)

    def test_a_head_of_hair_and_its_bones(self):
        locks = [dict(SHORT, mirror=True), {'name': 'long', 'path': [[0, 1.77, 0], [0, 1.72, -.09], [0, 1.5, -.12], [0, 1.3, -.14]], 'width': .06}]
        reply = self.make(locks=locks, fill=[{'from': 'short', 'to': 'long', 'count': 3, 'vary': .2}, {'from': 'long', 'to': 'short_m', 'count': 3}],
                          head=self.head, cap={'low': [-.2, 1.68, -.2], 'high': [.2, 2, .03]})
        self.assertEqual(reply['locks_in_all'], 9)
        self.assertEqual([m['name'] for m in reply['meshes']], ['hair', 'cap'])
        self.assertEqual(reply['meshes'][0]['triangles'], 9 * (2 * 6 * 7 + 6 + 4))
        self.assertEqual([c['name'] for c in reply['chains']], ['short', 'short_m', 'long'])
        source = {'job': reply['job'], 'sha256': reply['sha256']}
        self.assertEqual(look_mesh.load(source_bytes(source, 'x', self.runs, None)[0], 'h.glb').names, ['hair', 'cap'])
        rigged = character_rig.run({'parts': [dict(self.head, name='body', bind='body'), dict(source, name='hair', meshes=['hair'], bind='chains', chains=reply['chains']),
                                              dict(source, name='cap', meshes=['cap'], bind='rigid', bone='head')]}, self.runs, self.folder)
        self.assertEqual(rigged['bones'], 21 + 9)
        self.assertLess(rigged['largest_move_at_rest'], 1e-5)

    def test_locks_are_pushed_out_of_the_head(self):
        inside = {'name': 'inside', 'path': [[.0, 1.77, .02], [.05, 1.68, .05], [.05, 1.6, .06]], 'width': .02, 'thickness': .01, 'tip': .5}
        self.assertGreater(self.make(locks=[inside], head=self.head)['pushed_out_of_the_head'], 0)
        head = hair_locks.Head(look_mesh.load(glb({'body': self.body}), 'b.glb'))
        path, most = head.outside(hair_locks.smooth_path([tuple(p) for p in inside['path']], 30), .01, .002, .3)
        self.assertGreater(most, .01)
        for p in path[9:]:
            distance, _, _, side = head.surface.nearest(p, .3)
            self.assertTrue(side > 0 and distance > .003, (p, distance, side))

    def drawn(self, locks, turns, hair_colour=b'\x50\x30\x20'):
        """Pictures of the body with this hair."""
        reply = self.make(locks=locks, head=self.head)
        hair = look_mesh.load(source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)[0], 'h.glb')
        points = list(self.body[0]) + list(hair.points)
        model, out = look_mesh.Model(points, list(self.body[1]) + [tuple(len(self.body[0]) + v for v in t) for t in hair.triangles]), []
        for view, turn in turns.items():
            drawing = look_mesh.Drawing(model, look_mesh.View(turn), -1., 1.95, .0035, 572, 572)
            data = picture_compare.encode(572, [b''.join((hair_colour if t >= len(self.body[1]) else b'\x50\x30\x20') if t >= 0 else b'\xff\xff\xff' for t in drawing.face[r * 572:(r + 1) * 572]) for r in range(572)])
            with open(os.path.join(self.folder, view + '.png'), 'wb') as target:
                target.write(data)
            out.append({'file': view + '.png', 'sha256': hashlib.sha256(data).hexdigest(), 'views': view})
        return out

    def test_locks_move_to_the_drawn_outline(self):
        def locks(wide, back):
            side = [[.03, 1.78, 0], [wide * .8, 1.73, 0], [wide, 1.6, 0], [wide, 1.42, 0]]
            behind = [[0, 1.78, -.02], [0, 1.74, -back * .8], [0, 1.6, -back], [0, 1.42, -back]]
            return [{'name': 'side', 'path': side, 'width': .1, 'mirror': True}, {'name': 'back', 'path': behind, 'width': .12}]
        pictures = self.drawn(locks(.16, .18), {'front': 0, 'left': 90})
        reply = self.make(locks=locks(.135, .15), head=self.head, fit={'pictures': pictures})
        for view in reply['fit']['views']:
            self.assertLess(view['mean_gap'][1], .5 * view['mean_gap'][0], view)
        found = dict((lock['name'], lock['path']) for lock in reply['fit']['locks'])
        self.assertAlmostEqual(found['side'][2][0], .16, delta=.012)
        self.assertAlmostEqual(found['side_m'][2][0], -.16, delta=.012)
        self.assertAlmostEqual(found['back'][2][2], -.18, delta=.012)
        self.assertEqual(found['back'][0], [0, 1.78, -.02])         # the root stays
        still = self.make(locks=locks(.135, .15), head=self.head, fit={'pictures': pictures, 'keep': ['back']})
        self.assertEqual(dict((lock['name'], lock['path']) for lock in still['fit']['locks'])['back'][3], [0, 1.42, -.15])
        self.refused('fit.pictures[0].views', fit={'pictures': [dict(pictures[0], views='top')]})
        self.refused('fit.keep', fit={'pictures': pictures, 'keep': ['nobody']})
        self.refused('fit.shows', fit={'pictures': pictures, 'shows': 'head_and_hair'})

    def test_a_fringe_meets_the_drawn_hair(self):
        def locks(low, wide, aside):
            fringe = [[0, 1.78, .03], [aside, 1.765, .08], [aside, 1.72, .125], [aside, low, .13]]
            return [{'name': 'fringe', 'path': fringe, 'width': wide}, {'name': 'side', 'path': [[.03, 1.78, 0], [.1, 1.74, 0], [.12, 1.6, 0], [.12, 1.45, 0]], 'width': .05, 'mirror': True}]
        pictures = self.drawn(locks(1.69, .05, .0), {'front': 0, 'turn40': 40, 'left': 90}, b'\xd0\x40\x10')
        reply = self.make(locks=locks(1.63, .04, .015), head=self.head, fit={'pictures': pictures, 'color': ['#d04010'], 'steps': 0, 'keep': ['side', 'side_m']})
        refined = reply['fit']['refined']
        self.assertEqual(refined['by'], 'color')
        for view in refined['hair_overlap'][:2]:
            self.assertGreater(view['after'], view['before'] + .1, refined)
            self.assertGreater(view['after'], .77, refined)        # the hair drawn here itself reaches .84: it is only 7 pixels wide
        found = reply['fit']['locks'][0]
        self.assertAlmostEqual(found['path'][-1][1], 1.69, delta=.02)
        self.assertAlmostEqual(found['path'][-1][0], 0, delta=.01)
        self.refused('fit.color', locks=locks(1.63, .04, 0), head=self.head, fit={'pictures': pictures, 'color': ['#10ff20']})
        self.refused('fit.color', fit={'pictures': pictures, 'color': ['red']})

    def test_sections_shape_a_lock(self):
        path = [tuple(p) for p in ((0, 1.6, .2), (0, 1.4, .2), (0, 1.2, .2))]
        lock = dict((k, d) for k, (_, _, d) in hair_locks.SHAPE.items())
        lock.update(name='a', path=path, width=.1, thickness=.02, sections=[(0., .4, None, None), (.5, 1., .5, 0.), (.8, .3, None, 90.), (1., .6, None, None)])
        rings = hair_locks.rings(lock, hair_locks.smooth_path(path, 11), CENTER)
        for k, half in ((0, .02), (5, .05), (8, .015), (10, .03)):
            self.assertAlmostEqual(rings[k][3], half, places=6)
        self.assertTrue(all(.0149 <= r[3] <= .0501 for r in rings))          # smooth without swinging over
        self.assertLess(abs(rings[5][1][2]), .1)
        self.assertGreater(abs(rings[8][1][2]), .9)                          # turned a quarter
        curl = [{'at': 0, 'width': .4}, {'at': .7, 'width': 1.2, 'twist': 20}, {'at': 1, 'width': 0}]
        reply = self.make(locks=[dict(SHORT, sections=curl, mirror=True), dict(SHORT, name='plain', path=[[0, 1.76, -.05], [0, 1.6, -.12], [0, 1.5, -.12]])], fill=[{'from': f, 'to': 'plain', 'count': 1} for f in ('short', 'short_m')])
        self.assertEqual(reply['locks_in_all'], 5)
        self.assertAlmostEqual(reply['bounds']['high'][0] + reply['bounds']['low'][0], 0, places=2)
        self.refused('locks[0].sections[1].at', locks=[dict(SHORT, sections=[{'at': .5, 'width': 1}, {'at': .5, 'width': 1}])])
        self.refused('locks[0].sections[0]', locks=[dict(SHORT, sections=[{'at': .5}])])

    def test_locks_through_each_other_are_named_and_laid_apart(self):
        under = {'name': 'under', 'path': [[0, 1.78, .05], [0, 1.7, .15], [0, 1.55, .15], [0, 1.4, .15]], 'width': .06, 'thickness': .012}
        cross = {'name': 'cross', 'path': [[.01, 1.78, .05], [.01, 1.7, .165], [.0, 1.55, .15], [0, 1.4, .135]], 'width': .05, 'thickness': .012}
        found = self.make(locks=[under, cross])['check']
        self.assertEqual(found['through_in_all'], 1)
        self.assertEqual(set(found['through'][0]['locks']), {'under', 'cross'})
        self.assertAlmostEqual(found['through'][0]['at'][1], 1.55, delta=.05)
        self.assertEqual(self.make(locks=[under, cross], separate=True)['check']['through_in_all'], 0)
        thin = dict(cross, name='thin', path=[[0, 1.78, .05], [0, 1.7, .149], [0, 1.55, .149], [0, 1.4, .149]], width=.01, thickness=.004)
        self.assertEqual([s['name'] for s in self.make(locks=[under, thin])['check']['sunk']], ['thin'])
        self.assertEqual(self.make(locks=[under, dict(thin, path=[[0, 1.78, .06], [0, 1.7, .17], [0, 1.55, .17], [0, 1.4, .17]])])['check'],
                         {'sunk': [], 'sunk_in_all': 0, 'through': [], 'through_in_all': 0})

    def test_a_group_is_changed_by_factors(self):
        straight = {'name': 'bang', 'path': [[0, 1.7, .1], [0, 1.6, .1], [0, 1.5, .1]], 'width': .04, 'mirror': True}
        reply = lambda **more: dict((lock['name'], lock) for lock in self.make(locks=[straight, dict(SHORT)], **more)['locks'])
        self.assertAlmostEqual(reply()['bang']['length'], .2, places=4)
        changed = reply(groups=[{'name': 'bangs', 'locks': ['bang'], 'length': 1.5, 'width': .5}])
        self.assertEqual([round(changed[k]['length'], 3) for k in ('bang', 'bang_m')], [.3, .3])
        self.assertAlmostEqual(self.make(locks=[dict(straight, length=.6)])['locks'][0]['length'], .12, places=4)
        self.assertEqual(changed['short'], reply()['short'])
        self.refused('groups[0].locks', groups=[{'name': 'bangs', 'locks': ['nobody']}])
        self.refused('groups[0].length', groups=[{'name': 'bangs', 'locks': ['short'], 'length': 9}])

    def test_how_far_hair_lies_off_the_head(self):
        near = self.make(head=self.head)['check']['off_head']
        lifted = dict(SHORT, path=[[p[0], p[1] + .05, p[2]] for p in SHORT['path']])
        reply = self.make(locks=[lifted], head=self.head)
        self.assertGreater(reply['check']['off_head']['roots']['most'], near['roots']['most'] + .02)
        short = reply_text.compact(reply, hair_locks.compact)
        self.assertEqual(short['check']['off_head']['roots'], reply_text.number(reply['check']['off_head']['roots']['most']))
        self.assertLess(len(json.dumps(short)), 500)

    def test_a_patch_reaches_a_group_by_name(self):
        base = {'center': CENTER, 'locks': [SHORT], 'groups': [{'name': 'bangs', 'locks': ['short'], 'width': 1.1}]}
        nested, dotted = (request_patch.apply(base, patch, hair_locks.tool_schema()['properties']) for patch in ({'groups': {'bangs': {'length': .8}}}, {'groups.bangs.length': .8}))
        self.assertEqual(nested, dotted)
        self.assertEqual(nested['groups'], [{'name': 'bangs', 'locks': ['short'], 'width': 1.1, 'length': .8}])
        long, short = (self.make(**request)['locks'][0]['length'] for request in (base, nested))
        self.assertAlmostEqual(short / long, .8, delta=.03)

    def test_what_the_hair_covers(self):
        top = max(p[1] for p in self.body[0])
        eye = {'name': 'eye', 'box': {'low': [.01, top - .13, .05], 'high': [.06, top - .1, .3]}, 'views': ['front', 'back']}
        plate = {'name': 'plate', 'path': [[.035, top, .06], [.035, top - .05, .16], [.035, top - .3, .16]], 'width': .12, 'thickness': .01}
        found = self.make(locks=[plate], head=self.head, covers=[eye])['check']['covers']
        self.assertEqual(found, [{'name': 'eye', 'covered': {'front': 1.}}])
        self.assertEqual(self.make(locks=[dict(plate, path=[[-.1, top, 0], [-.2, top - .1, 0]], width=.02)], head=self.head, covers=[eye])['check']['covers'][0]['covered'], {'front': 0.})
        self.refused('covers', covers=[eye])
        self.refused('covers[0]', head=self.head, covers=[dict(eye, views=['side'])])

    def test_packed_uv_shares_no_place(self):
        reply = self.make(locks=[dict(SHORT, mirror=True), dict(SHORT, name='wide', width=.09, tip=.4)], uv='packed', head=self.head, cap={'low': [-.2, 1.68, -.2], 'high': [.2, 2, .03]})
        data = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)[0]
        meshes, boxes = read_skinned(data)['meshes'], []
        flat, at = [tuple(meshes['hair']['UV'][k:k + 2]) for k in range(0, len(meshes['hair']['UV']), 2)], 0
        for count in (7 * 8 + 1, 7 * 8 + 1, 7 * 9):
            boxes.append(flat[at:at + count])
            at += count
        self.assertEqual(at, len(flat))
        boxes.append([tuple(meshes['cap']['UV'][k:k + 2]) for k in range(0, len(meshes['cap']['UV']), 2)])
        boxes = [[f(p[k] for p in b) for f in (min, max) for k in (0, 1)] for b in boxes]
        self.assertTrue(all(0 <= v <= 1 for b in boxes for v in b))
        for k, a in enumerate(boxes):
            for b in boxes[:k]:
                self.assertTrue(a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])

    def test_the_same_request_gives_the_same_file(self):
        fill = {'locks': [dict(SHORT, mirror=True)], 'fill': [{'from': 'short', 'to': 'short_m', 'count': 4, 'vary': .3}]}
        self.assertEqual(self.make(**fill)['sha256'], self.make(**fill)['sha256'])
        self.assertNotEqual(self.make(**fill)['sha256'], self.make(seed=1, **fill)['sha256'])

    def test_refusals(self):
        self.refused('locks[0].path', locks=[dict(SHORT, path=[[0, 1, 0]])])
        self.refused('locks[0].width', locks=[dict(SHORT, width=0)])
        self.refused('locks[1].name', locks=[SHORT, SHORT])
        self.refused('fill[0].to', fill=[{'from': 'short', 'to': 'other', 'count': 1}])
        self.refused('cap', cap={'low': [0, 0, 0], 'high': [1, 1, 1]})
        self.refused('head.meshes', head=dict(self.head, meshes=['hat']))
        self.refused('locks', locks=[dict(SHORT, name='l%d' % n) for n in range(120)], sides=16, segments=32)


if __name__ == '__main__':
    unittest.main()
