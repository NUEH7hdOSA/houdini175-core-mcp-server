"""variation_check: identical, fixed, attachments, crossings (new, continued, resolved, joint or surface) and sway."""
import hashlib
import json
import math
import os
import shutil
import tempfile
import unittest
from unittest import mock

import glb_io
import variation_check as vc
from compare_skinned import CompareRefused


def ball(middle, radius, rings=16, around=24):
    P = [(middle[0], middle[1] + radius, middle[2]), (middle[0], middle[1] - radius, middle[2])]
    for k in range(1, rings):
        a = math.pi * k / rings
        P += [(middle[0] + radius * math.sin(a) * math.sin(b), middle[1] + radius * math.cos(a), middle[2] + radius * math.sin(a) * math.cos(b))
              for b in (2 * math.pi * (s + .37) / around for s in range(around))]
    at = lambda k, s: 2 + (k - 1) * around + s % around
    T = [(0, at(1, s), at(1, s + 1)) for s in range(around)] + [(1, at(rings - 1, s + 1), at(rings - 1, s)) for s in range(around)]
    for k in range(1, rings - 1):
        for s in range(around):
            T += [(at(k, s), at(k + 1, s), at(k + 1, s + 1)), (at(k, s), at(k + 1, s + 1), at(k, s + 1))]
    return P, T


def mesh(name, P, T, targets=(), joint=0):
    return {'name': name, 'world': None, 'skinned': True, 'positions': [c for p in P for c in p], 'normals': [0., 1., 0.] * len(P), 'uvs': [0., 0.] * len(P),
            'indices': [v for t in T for v in t], 'joints': [joint, 0, 0, 0] * len(P), 'weights': [1., 0., 0., 0.] * len(P), 'targets': list(targets)}


def obj(points, faces):
    return '\n'.join(['v %r %r %r' % tuple(p) for p in points] + ['f %d %d %d' % tuple(v + 1 for v in f) for f in faces]).encode()


def moved(count, offset):
    return list(offset) * count


def model(peg_y=.0, extras=None):
    """A body (ball of .1 at the origin), a peg (ball of .03) set into its top, and a bead (.02) beside it.
    Morphs: down sinks the bead into the body from the right; slide moves the peg; wide widens the body."""
    body, bt = ball((0, 0, 0), .1)
    peg, pt = ball((0, .11 + peg_y, 0), .03)
    bead, dt = ball((.14, 0, 0), .02)
    joints = [{'name': n, 'parent': up, 'world': glb_io.IDENTITY[:12] + p + (1.,)} for n, up, p in (('root', None, (0., 0., 0.)), ('tail', 0, (0., 0., .15)))]
    if extras:
        joints[0]['extras'] = extras
    wide = [c for p in body for c in (p[0] * .3, 0., 0.)]
    return glb_io.write_glb({'joints': joints, 'meshes': [
        mesh('body', body, bt, [('wide', wide)]),
        mesh('peg', peg, pt, [('slide', moved(len(peg), (.02, 0., 0.)))]),
        mesh('bead', bead, dt, [('press', moved(len(bead), (-.035, 0., 0.))), ('away', moved(len(bead), (.1, 0., 0.)))])]})


CROSS = {'name': 'peg', 'a': {'meshes': ['peg']}, 'b': {'meshes': ['body']}}
BEAD = {'name': 'bead', 'a': {'meshes': ['bead']}, 'b': {'meshes': ['body']}}


class VariationTests(unittest.TestCase):
    def setUp(self):
        self.folder, self.runs = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.addCleanup(shutil.rmtree, self.runs)
        self.base = self.file('base.glb', model())

    def file(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def run_it(self, base=None, **args):
        reply = vc.run(json.loads(json.dumps(dict({'base': base or self.base}, **args))), self.runs, self.folder)
        json.dumps(reply, allow_nan=False)
        self.assertLess(len(json.dumps(vc.compact(reply))), 2500)
        return reply

    # ---- crossings

    def test_new_continued_and_resolved_places_with_the_depth(self):
        reply = self.run_it(states=[{'name': 'pressed', 'morphs': {'press': 1}}, {'name': 'same', 'morphs': {'press': 0}}], crossings=[CROSS, BEAD])
        self.assertEqual(reply['base_crossings'][0]['places']['surface'], {'new': 0, 'continued': 1, 'resolved': 0})
        self.assertEqual(reply['base_crossings'][1]['places']['surface'], {'new': 0, 'continued': 0, 'resolved': 0})
        pressed, same = reply['rows']
        peg, bead = pressed['crossings']
        self.assertTrue(peg['ok'])                                     # it was in the base already
        self.assertEqual((bead['ok'], bead['problems']), (False, {'new_surface': 1}))
        self.assertAlmostEqual(bead['list'][0]['depth'], .015, delta=.002)      # .02 - (.105 - .1)
        self.assertAlmostEqual(bead['list'][0]['at'][0], .098, delta=.01)
        self.assertEqual((same['ok'], reply['ok']), (True, False))
        self.assertEqual([b['state'] for b in vc.compact(reply)['bad']], ['pressed'])
        back = self.run_it(base=dict(self.base, morphs={'press': 1}), states=[{'name': 'off', 'morphs': {'away': 1}}], crossings=[BEAD])
        self.assertEqual(back['rows'][0]['crossings'][0]['places']['surface'], {'new': 0, 'continued': 0, 'resolved': 1})
        self.assertTrue(back['ok'])

    def test_a_place_whose_faces_all_changed_is_still_the_same_place(self):
        base = dict(self.base, morphs={'press': .75})
        reply = self.run_it(base=base, states=[{'name': 'deeper', 'morphs': {'press': 1.1}}], crossings=[BEAD])
        row = reply['rows'][0]['crossings'][0]
        self.assertEqual(row['places']['surface'], {'new': 0, 'continued': 1, 'resolved': 0})
        self.assertEqual(row['problems'], {'deeper_surface': 1})
        self.assertGreater(row['list'][0]['depth'], row['list'][0]['depth_before'] + .008)
        self.assertGreater(row['pairs']['surface']['new'], 0)
        self.assertTrue(self.run_it(base=base, states=[{'name': 'deeper', 'morphs': {'press': 1.1}}], crossings=[dict(BEAD, deeper=.05)])['ok'])

    def test_face_numbers_are_those_of_the_file_and_the_faces_do_cross(self):
        reply = self.run_it(states=[{'name': 'pressed', 'morphs': {'press': 1}}], crossings=[BEAD], pairs=5000)
        row = reply['rows'][0]['crossings'][0]
        group, = row['face_pairs']['surface']['new']
        self.assertEqual((group['meshes'], len(group['faces'])), (['bead', 'body'], row['pairs']['surface']['new']))
        (bead, bt), (body, dt) = ball((.105, 0, 0), .02), ball((0, 0, 0), .1)
        from surface_query import _pierced
        for a, b in group['faces']:
            one, two = [bead[v] for v in bt[a]], [body[v] for v in dt[b]]
            self.assertTrue(any(_pierced(p[k], p[(k + 1) % 3], *q) for p, q in ((one, two), (two, one)) for k in range(3)))
        # every pair of faces that cross is found
        every = sum(any(_pierced(p[k], p[(k + 1) % 3], *q) for p, q in ((one, two), (two, one)) for k in range(3))
                    for one in ([bead[v] for v in t] for t in bt) for two in ([body[v] for v in t] for t in dt) if min(p[0] for p in one) < .1 and max(p[0] for p in two) > .08)
        self.assertLessEqual(abs(every - len(group['faces'])), 1)
        few = self.run_it(states=[{'name': 'pressed', 'morphs': {'press': 1}}], crossings=[BEAD], pairs=3)['rows'][0]['crossings'][0]
        self.assertEqual((sum(len(g['faces']) for g in few['face_pairs']['surface']['new']), few['pairs_not_listed']), (3, row['pairs']['surface']['new'] - 3))

    def test_an_overlap_in_a_joint_is_told_apart_from_a_pierced_surface(self):
        joint = {'low': [-.04, .06, -.04], 'high': [.04, .15, .04]}
        whole = dict(CROSS, a={'meshes': ['peg', 'bead']}, joints=[joint])
        row = self.run_it(states=[{'name': 's', 'morphs': {'press': 1}}], crossings=[whole])['rows'][0]['crossings'][0]
        self.assertEqual((row['places']['joint'], row['places']['surface']), ({'new': 0, 'continued': 1, 'resolved': 0}, {'new': 1, 'continued': 0, 'resolved': 0}))
        self.assertEqual(set(row['face_pairs']), {'joint', 'surface'})
        deep = self.run_it(states=[{'name': 's', 'morphs': {'slide': .1}}], crossings=[dict(CROSS, joints=[dict(joint, depth=.005)])])
        self.assertEqual(deep['rows'][0]['crossings'][0]['problems'], {'too_deep_in_joint': 1})
        self.assertIn('the base itself goes deeper', deep['warnings'][0])

    def test_touching_faces_and_a_shared_border_do_not_cross(self):
        text = b'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv 1 0 1\nv 1 1 1\nv .5 .5 0\nv .5 .2 1\nv .5 .8 1\no floor\nf 1 2 3 4\no wall\nf 2 5 6 3\no tip\nf 7 8 9\n'
        source = self.file('touch.obj', text)
        reply = self.run_it(base=source, crossings=[{'name': 'all', 'a': {'meshes': ['wall', 'tip']}, 'b': {'meshes': ['floor']}}, {'name': 'self', 'a': {'meshes': ['wall', 'tip', 'floor']}}])
        self.assertEqual([c['pairs'] for c in reply['base_crossings']], [{}, {}])

    def test_obj_faces_count_as_polygons_and_a_mesh_against_itself(self):
        flat = 'v 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nv .5 .5 %s\nv .5 .4 1\nv .5 .6 1\nf 1 2 3 4\nf 5 6 7\n'
        base, state = self.file('a.obj', (flat % '.1').encode()), self.file('b.obj', (flat % '-.1').encode())
        reply = self.run_it(base=base, states=[dict(state, name='through')], crossings=[{'name': 'self', 'a': {'faces': [[0, 1]]}}])
        row = reply['rows'][0]['crossings'][0]
        self.assertEqual(row['face_pairs'], {'surface': {'new': [{'meshes': ['model', 'model'], 'faces': [[0, 1]]}]}})
        self.assertEqual((row['list'][0]['depth'], 'depth_is' in row['list'][0], row['ok']), (.1, False, False))

    def test_a_fine_mesh_against_itself(self):
        """The line of crossings wanders over many faces: still the same place.  Within one connected surface the depth is a lower bound."""
        body, bt = ball((0, 0, 0), .1, 40, 60)
        peg, pt = ball((.1, .003, .002), .04, 40, 60)
        base = self.file('fine.glb', glb_io.write_glb({'joints': [{'name': 'root', 'parent': None, 'world': glb_io.IDENTITY}], 'meshes': [
            mesh('all', body + peg, bt + [tuple(v + len(body) for v in t) for t in pt], [('in', moved(len(body), (0, 0, 0)) + moved(len(peg), (-.02, 0, 0)))])]}))
        row = self.run_it(base=base, states=[{'name': 's', 'morphs': {'in': 1}}], crossings=[{'name': 'self', 'a': {'meshes': ['all']}}])['rows'][0]['crossings'][0]
        self.assertEqual(row['places']['surface'], {'new': 0, 'continued': 1, 'resolved': 0})
        self.assertAlmostEqual(row['list'][0]['depth_before'], .04, delta=.002)
        self.assertAlmostEqual(row['list'][0]['depth'], .06, delta=.002)
        from test_mesh_untangle import legs
        reply = self.run_it(base=self.file('legs.obj', obj(*legs(.14))), states=[dict(self.file('in.obj', obj(*legs(.085))), name='closed')], crossings=[{'name': 'self', 'a': {'box': {'low': [-9] * 3, 'high': [9] * 3}}}])
        first = reply['rows'][0]['crossings'][0]['list'][0]
        self.assertEqual((first['status'], first['depth_is'], first['depth'] > 0), ('new', 'at_least', True))

    def test_an_expression_of_a_state_is_set_against_the_same_expression_of_the_base(self):
        reply = self.run_it(states=[{'name': 'w0', 'morphs': {'wide': 0}, 'identical': True}, {'name': 'w50', 'morphs': {'wide': .1}}], expressions={'press': True}, crossings=[BEAD])
        rows = dict(((r['state'], r.get('expression')), r) for r in reply['rows'])
        self.assertEqual(rows['base', 'press']['crossings'][0]['problems'], {'new_surface': 1})
        self.assertEqual(rows['w0', 'press']['crossings_against'], 'base + press')
        self.assertTrue(rows['w0', 'press']['ok'] and rows['w0', None]['identical'])
        self.assertEqual(rows['w50', 'press']['crossings'][0]['places']['surface'], {'new': 0, 'continued': 1, 'resolved': 0})

    # ---- identical, fixed, attachments

    def test_identical_says_what_differs(self):
        other = self.file('other.glb', model(peg_y=1e-6))
        reply = self.run_it(states=[dict(self.base, name='copy', identical=True), dict(other, name='near', identical=True)])
        copy, near = reply['rows']
        self.assertEqual((copy['ok'], near['ok']), (True, False))
        self.assertEqual([d['what'] for d in near['differences']], ['points of peg'])
        self.assertAlmostEqual(near['differences'][0]['largest'], 1e-6, delta=1e-7)
        moved = self.run_it(states=[{'name': 'm', 'morphs': {'press': .001}, 'identical': True}])
        self.assertFalse(moved['rows'][0]['identical'])

    def test_fixed_faces(self):
        region = lambda name: {'name': name, 'region': {'meshes': [name]}}
        row = self.run_it(states=[{'name': 's', 'morphs': {'slide': .5}}], fixed=[region('body'), region('peg')])['rows'][0]
        self.assertEqual([c['ok'] for c in row['fixed']], [True, False])
        self.assertAlmostEqual(row['fixed'][1]['largest_move'], .01, places=6)
        self.assertEqual(row['fixed'][1]['at']['mesh'], 'peg')

    def test_a_part_that_follows_its_surface_is_held_and_one_that_slides_is_not(self):
        held = {'name': 'peg', 'part': {'meshes': ['peg']}, 'on': {'meshes': ['body']}, 'reach': .02}
        row = self.run_it(states=[{'name': 's', 'morphs': {'slide': 1}}, {'name': 'w', 'morphs': {'wide': .02}}], attachments=[held])['rows']
        self.assertEqual([r['ok'] for r in row], [False, True])
        self.assertAlmostEqual(row[0]['attachments'][0]['largest_shift'], .02, delta=1e-4)
        self.assertGreater(row[0]['attachments'][0]['slid'], .015)

    # ---- sway

    def test_colliders_of_the_file_and_of_a_state(self):
        base = self.file('sway.glb', model(extras={'colliders': [{'shape': 'sphere', 'radius': .09, 'offset': [0., 0., 0.]}]}))
        ball = lambda r: [{'bone': 'root', 'shape': 'sphere', 'radius': r, 'center': [0, 0, 0]}]
        sway = {'on': {'meshes': ['body']}, 'chains': [{'joints': ['tail'], 'radius': .01}]}
        rows = self.run_it(base=base, states=[{'name': 'same', 'morphs': {'press': 1}}, {'name': 'large', 'colliders': ball(.16)}, {'name': 'small', 'colliders': ball(.02)},
                                              {'name': 'two', 'colliders': ball(.09) * 2}], sway=sway)['rows']
        problems = [[p['problem'] for p in r['sway'].get('problems', ())] for r in rows]
        self.assertEqual(problems, [[], ['stands_out_more', 'chain_starts_in_a_collider'], ['lies_deeper_under_the_surface'], ['other_colliders_than_the_base']])
        self.assertAlmostEqual(rows[1]['sway']['problems'][0]['now'], .06, delta=.003)
        with self.assertRaises(CompareRefused):
            self.run_it(states=[{'name': 's', 'morphs': {'press': 1}}], sway={})

    # ---- refusals and limits

    def test_a_file_with_other_points_is_reported_and_the_rest_goes_on(self):
        text = self.file('x.obj', b'v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n')
        reply = self.run_it(states=[dict(text, name='x'), {'name': 'ok', 'morphs': {'press': .1}}], expressions={'press': True}, crossings=[BEAD])
        self.assertIn('points, the base', reply['rows'][1]['cannot_compare'])
        self.assertEqual([r['state'] for r in reply['rows']], ['base', 'x', 'ok', 'ok'])

    def test_refusals_name_the_field(self):
        state = [{'name': 's', 'morphs': {'press': 1}}]
        for path, args in (('states[0].morphs', {'states': [{'name': 's', 'morphs': {}}], 'crossings': [BEAD]}), ('', {'states': state}),
                           ('expressions.smile', {'expressions': {'smile': True}, 'crossings': [BEAD]}), ('crossings[0].a.meshes', {'crossings': [dict(BEAD, a={'meshes': ['no']})]}),
                           ('crossings[0].a.faces', {'crossings': [dict(BEAD, a={'faces': [[0, 3]]})]}), ('crossings[0]', {'crossings': [dict(BEAD, b=BEAD['a'])]}),
                           ('states[1].name', {'states': state * 2, 'crossings': [BEAD]}), ('attachments[0]', {'states': state, 'attachments': [
                               {'name': 'far', 'part': {'meshes': ['bead']}, 'on': {'meshes': ['body']}, 'reach': 1e-4}]})):
            with self.subTest(path=path), self.assertRaises(CompareRefused) as refused:
                self.run_it(**args)
            self.assertEqual(refused.exception.path, path)

    def test_a_missing_morph_in_a_state_fails_that_row(self):
        P, T = ball((0, 0, 0), .1)
        base, state = (self.file(n, glb_io.write_glb({'joints': [{'name': 'root', 'parent': None, 'world': glb_io.IDENTITY}], 'meshes': [mesh('body', P, T, t)]}))
                       for n, t in (('one.glb', [('smile', moved(len(P), (0., .01, 0.)))]), ('two.glb', [])))
        reply = self.run_it(base=base, states=[dict(state, name='two')], expressions={'smile': True}, crossings=[{'name': 'self', 'a': {'meshes': ['body']}}])
        self.assertEqual([r.get('missing_morphs') for r in reply['rows']], [None, None, ['smile']])

    def test_time_runs_out_and_says_so(self):
        with mock.patch.object(vc, 'SECONDS', -1):
            reply = self.run_it(states=[{'name': 's', 'morphs': {'press': 1}}], crossings=[BEAD])
        self.assertEqual((reply['ok'], reply['not_done'], reply['rows']), (False, ['s'], []))


if __name__ == '__main__':
    unittest.main()
