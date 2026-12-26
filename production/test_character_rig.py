"""character_rig on a round-limbed figure made here: joints near the true ones, weights that bend it, parts joined and read back."""
import hashlib
import json
import math
import os
import shutil
import struct
import tempfile
import unittest

import body_joints
import body_weights
import character_rig
import glb_io
import picture_compare
from clothes_check import run as clothes_check
from compare_skinned import CompareRefused, read_skinned, source_bytes

TRUE = {'hips': (0, .95, 0), 'head': (0, 1.55, 0)}
for _s, _x in (('l', 1), ('r', -1)):
    TRUE.update({'thigh_' + _s: (_x * .09, .9, 0), 'shin_' + _s: (_x * .095, .5, .005), 'foot_' + _s: (_x * .1, .08, -.01)})
ARMS = {'a': ((.17, 1.4, 0), (.36, 1.22, 0), (.53, 1.06, .02), (.61, .98, .03)), 't': ((.17, 1.4, 0), (.42, 1.4, 0), (.66, 1.4, .01), (.77, 1.4, .02))}


def capsules(pose):
    """[(from, to, radius there, radius here)] of the figure."""
    out = [((-.05, .95, 0), (.05, .95, 0), .115, .115), ((0, 1., 0), (0, 1.2, 0), .115, .12), ((-.06, 1.3, 0), (.06, 1.3, 0), .115, .115),
           ((0, 1.42, 0), (0, 1.55, 0), .05, .05), ((0, 1.62, .01), (0, 1.68, .01), .095, .1)]
    for x in (1, -1):
        side = lambda p: (x * p[0], p[1], p[2])
        hip, knee, ankle = (side(TRUE[n + '_l']) for n in ('thigh', 'shin', 'foot'))
        arm = [side(p) for p in ARMS[pose]]
        out += [(hip, knee, .085, .055), (knee, ankle, .055, .038), (ankle, (ankle[0], ankle[1] - .04, ankle[2] + .14), .035, .03),
                (arm[0], arm[1], .05, .038), (arm[1], arm[2], .038, .027), (arm[2], arm[3], .028, .02)]
    return out


def figure(pose, h=.022, grow=0.):
    """Points and triangles of the surface around the capsules (one point per grid cell it passes)."""
    shapes, values = capsules(pose), {}
    low, high = (-.85, -.05, -.2), (.85, 1.85, .22)
    size = [int((b - a) / h) + 1 for a, b in zip(low, high)]
    for a, b, ra, rb in shapes:
        reach = max(ra, rb) + grow + 3 * h
        spans = [range(max(0, int((min(a[k], b[k]) - reach - low[k]) / h)), min(size[k], int((max(a[k], b[k]) + reach - low[k]) / h) + 2)) for k in range(3)]
        d = [q - p for p, q in zip(a, b)]
        dd = sum(v * v for v in d)
        for i in spans[0]:
            for j in spans[1]:
                for k in spans[2]:
                    p = [low[0] + i * h - a[0], low[1] + j * h - a[1], low[2] + k * h - a[2]]
                    t = min(1., max(0., (p[0] * d[0] + p[1] * d[1] + p[2] * d[2]) / dd))
                    away = math.sqrt(sum((p[m] - t * d[m]) ** 2 for m in range(3))) - ra - t * (rb - ra) - grow
                    if away < values.get((i, j, k), 1.):
                        values[i, j, k] = away
    corners = [(i, j, k) for i in (0, 1) for j in (0, 1) for k in (0, 1)]
    edges = [(a, b) for a in corners for b in corners if sum(b) - sum(a) == 1 and all(p <= q for p, q in zip(a, b))]
    points, index, triangles = [], {}, []
    for cell in values:
        v = dict((c, values.get(tuple(p + q for p, q in zip(cell, c)), 1.)) for c in corners)
        if not 0 < sum(x < 0 for x in v.values()) < 8:
            continue
        hits = []
        for a, b in edges:
            if (v[a] < 0) != (v[b] < 0):
                t = v[a] / (v[a] - v[b])
                hits.append([a[k] + t * (b[k] - a[k]) for k in range(3)])
        index[cell] = len(points)
        points.append(tuple(low[k] + h * (cell[k] + sum(p[k] for p in hits) / len(hits)) for k in range(3)))
    for cell, value in values.items():
        for axis in range(3):
            step = [int(k == axis) for k in range(3)]
            other = values.get(tuple(p + q for p, q in zip(cell, step)), 1.)
            if (value < 0) == (other < 0):
                continue
            u, w = [int(k == (axis + 1) % 3) for k in range(3)], [int(k == (axis + 2) % 3) for k in range(3)]
            quad = [tuple(c - m * p - n * q for c, p, q in zip(cell, u, w)) for m, n in ((0, 0), (1, 0), (1, 1), (0, 1))]
            a, b, c, d = (index[q] for q in (quad if value < 0 else quad[::-1]))
            triangles += [(a, b, c), (a, c, d)]
    return points, triangles


def tube(rows, seg=16):
    points = [(r * math.cos(2 * math.pi * s / seg), y, r * math.sin(2 * math.pi * s / seg)) for y, r in rows for s in range(seg)]
    triangles = []
    for k in range(len(rows) - 1):
        for s in range(seg):
            a, b = k * seg + s, k * seg + (s + 1) % seg
            triangles += [(a, b, b + seg), (a, b + seg, a + seg)]
    return points, triangles


def cut(points, triangles, test):
    kept = [t for t in triangles if all(test(points[v]) for v in t)]
    used = sorted(set(v for t in kept for v in t))
    new = dict((v, k) for k, v in enumerate(used))
    return [points[v] for v in used], [tuple(new[v] for v in t) for t in kept]


def glb(parts, uv=True):
    meshes = [{'name': name, 'world': None, 'skinned': False, 'positions': [c for p in points for c in p], 'normals': None,
               'uvs': [v for p in points for v in (p[0] % 1, p[1] % 1)] if uv else None, 'indices': [v for t in triangles for v in t],
               'joints': None, 'weights': None, 'targets': []} for name, (points, triangles) in parts.items()]
    return glb_io.write_glb({'joints': [], 'meshes': meshes, 'materials': [], 'images': []})


class Shapes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = figure('a')

    def near(self, places, name, truth, within):
        self.assertLess(math.dist(places[name], truth), within, '%s %s' % (name, places[name]))


class JointTests(Shapes):
    def check(self, pose, shape):
        places, how, _ = body_joints.find(body_joints.Body(*shape))
        for name, truth in TRUE.items():
            self.near(places, name, truth, .06)
        for s, x in (('l', 1), ('r', -1)):
            for name, truth in zip(('upper_arm_', 'forearm_', 'hand_'), ARMS[pose]):
                self.near(places, name + s, (x * truth[0], truth[1], truth[2]), .06)
        self.assertLess(places['shin_l'][1], places['thigh_l'][1])
        return places

    def test_arms_hanging_away_from_the_body(self):
        places = self.check('a', self.a)
        for name in body_joints.JOINTS:
            if name.endswith('_l'):
                x, y, z = places[name]
                self.assertLess(math.dist(places[name[:-1] + 'r'], (-x, y, z)), .02, name)

    def test_arms_straight_out(self):
        self.check('t', figure('t'))

    def test_a_small_garment_needs_no_200_points(self):
        ring = [(math.cos(t / 40. * math.tau) * .14, math.sin(t / 40. * math.tau) * .1) for t in range(40)]
        points = [(x, y, z) for y in (1.0, 1.02, 1.04) for x, z in ring] * 2          # split corners: 240 points, 120 places
        triangles = [t for r in (0, 40) for k in range(40) for m in ((k + 1) % 40,) for t in ((r + k, r + 40 + k, r + m), (r + m, r + 40 + k, r + 40 + m))]
        self.assertEqual(len(body_joints.Body(points, triangles, least=0).points), 120)
        with self.assertRaisesRegex(body_joints.BodyError, 'at least 200'):
            body_joints.Body(points, triangles)

    def test_what_is_no_body_is_refused(self):
        with self.assertRaises(body_joints.BodyError):
            body_joints.find(body_joints.Body(*tube([(0., .1), (.5, .2), (1., .1)])))

    def test_weights_are_whole_and_follow_the_limbs(self):
        body = body_joints.Body(*self.a)
        rows = body_weights.body_weights(body, body_joints.find(body)[0])
        for p, row in zip(body.points, rows):
            self.assertAlmostEqual(sum(row.values()), 1., places=6)
            self.assertLessEqual(len(row), 4)
            if p[1] < .7 and p[0] > 0:
                self.assertFalse([j for j in row if j.endswith('_r')], p)
            if .3 < p[1] < .4:
                self.assertGreater(max(row.get('shin_l', 0), row.get('shin_r', 0)), .8)


class RigTests(Shapes):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.folder, self.runs = os.path.join(self.root, 'in'), os.path.join(self.root, 'runs')
        os.makedirs(self.folder)
        os.makedirs(self.runs)
        shorts = cut(*figure('a', grow=.012), lambda p: .55 < p[1] < 1.02 and abs(p[0]) < .24)
        skirt = tube([(1. - .05 * k, .15 + .02 * k) for k in range(10)])
        self.source = self.put('parts.glb', glb({'body': self.a, 'shorts': shorts, 'skirt': skirt, 'button': tube([(1.3, .01), (1.32, .01)], 4)}))
        self.body = dict(self.source, name='body', meshes=['body'], bind='body')

    def put(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)
        return {'file': name, 'sha256': hashlib.sha256(data).hexdigest()}

    def rig(self, parts, **extra):
        return character_rig.run(json.loads(json.dumps(dict(parts=parts, **extra))), self.runs, self.folder)

    def refused(self, path, parts, **extra):
        with self.assertRaises(CompareRefused) as caught:
            self.rig(parts, **extra)
        self.assertEqual(caught.exception.path, path)

    def test_only_the_joints(self):
        reply = self.rig([self.body], write=False, joints={'shin_l': [.1, .52, .01]})
        self.assertFalse(reply['written'])
        self.assertNotIn('job', reply)
        self.assertEqual(reply['joints']['shin_l'], {'at': [.1, .52, .01], 'how': 'given'})
        self.assertEqual(reply['joints']['shin_r']['at'], [-.1, .52, .01])
        self.assertEqual(reply['_picture'][:8], glb_io.PNG_SIGNATURE)
        self.assertEqual(len(reply['rig_bones']), len(body_joints.JOINTS))

    def test_all_parts_in_one_file(self):
        chains = [{'name': 'swing%d' % k, 'bone': 'hips', 'points': [[.16 * c, 1., .16 * s], [.24 * c, .78, .24 * s], [.33 * c, .55, .33 * s]]}
                  for k, (c, s) in enumerate((math.cos(math.pi * q / 3), math.sin(math.pi * q / 3)) for q in range(6))]
        picture = dict(self.put('skin.png', picture_compare.encode(4, [bytes((200, 150, 120)) * 4] * 4)))
        reply = self.rig([dict(self.body, material={'base_color_texture': picture, 'normal_texture': picture, 'orm_texture': picture}),
                          dict(self.source, name='shorts', meshes=['shorts'], bind='follow', material={'base_color': [.1, .1, .5]}),
                          dict(self.source, name='skirt', meshes=['skirt'], bind='chains', chains=chains),
                          dict(self.source, name='button', meshes=['button'], bind='rigid', bone='chest')], naming='mixamo', name='hero')
        self.assertEqual((reply['file'], reply['bones']), ('hero.glb', len(body_joints.JOINTS) + 12))
        self.assertLess(reply['largest_move_at_rest'], 1e-5)
        self.assertLess(reply['poses'][0]['edges_over_double'], .05)
        data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)
        read = read_skinned(data, triangles=True)
        self.assertEqual(list(read['meshes']), ['body', 'shorts', 'skirt', 'button'])
        material = read['document']['materials'][0]
        self.assertTrue({'normalTexture', 'occlusionTexture'} <= set(material))
        self.assertEqual(len(read['document']['images']), 1)
        checked = clothes_check({'skin': {'job': reply['job'], 'sha256': reply['sha256']}, 'body': ['body'], 'clothes': ['shorts'], 'motions': ['walk'], 'fps': 6}, self.runs)
        self.assertEqual(checked['clothes'][0]['mesh'], 'shorts')
        import review_store
        found, kind, _ = review_store.model_bytes({'job': reply['job'], 'sha256': reply['sha256']}, self.runs)
        self.assertEqual((found, kind), (data, 'glb'))
        with self.assertRaises(review_store.ReviewError):
            review_store.model_bytes({'job': reply['job'], 'sha256': '0' * 64}, self.runs)

    def test_names_of_bones(self):
        for naming, hips in (('plain', 'hips'), ('mixamo', None), ('unreal', 'pelvis'), ('vrm', 'hips')):
            reply = self.rig([self.body], naming=naming)
            data, _ = source_bytes({'job': reply['job'], 'sha256': reply['sha256']}, 'x', self.runs, None)
            names = [n.get('name') for n in glb_document(data)['nodes']]
            self.assertIn(hips or character_rig.named('hips', 'mixamo'), names)

    def test_refusals(self):
        self.refused('parts', [dict(self.source, name='a', bind='follow')])
        self.refused('parts[0].meshes', [dict(self.body, meshes=['hat'])])
        self.refused('parts[1].bone', [self.body, dict(self.source, name='button', bind='rigid')])
        self.refused('parts[1].chains', [self.body, dict(self.source, name='skirt', bind='follow', chains=[])])
        self.refused('joints', [self.body], joints={'tail': [0, 0, 0]})
        plain = self.put('plain.glb', glb({'body': self.a}, uv=False))
        texture = self.put('skin.png', picture_compare.encode(1, [b'\0\0\0']))
        self.refused('parts[0].material', [dict(plain, name='body', bind='body', material={'base_color_texture': texture})])


def glb_document(data):
    return json.loads(data[20:20 + struct.unpack('<I', data[12:16])[0]])


if __name__ == '__main__':
    unittest.main()
