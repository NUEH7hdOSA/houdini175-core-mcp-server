"""turnaround_body with form head: pictures drawn here from an egg with a nose and two ears (no Houdini)."""
import unittest

try:
    import numpy as np
except ImportError:
    np = None
if np is not None:
    import head_solve
    import quad_mesh
    import turnaround_solve as solve

HIGH, WIDE, DEEP = 120., 90., 105.            # half sizes of the egg in pixels
EAR_Y, EAR_Z, EAR_HIGH, EAR_LONG, EAR_OUT = 10., -15., 32., 20., 22.


def egg(across, up, half):
    """(inside, normals) of an ellipse half x HIGH seen along its short axis."""
    a, b = across / half, up / HIGH
    inside = a * a + b * b < 1
    n = np.stack([a / half, b / HIGH, np.sqrt(np.maximum(1 - a * a - b * b, 0)) / DEEP], 2)
    return inside, solve.unit(n + 1e-9)


def pictures():
    """rgb and mask of front and side (facing right), 300 x 300."""
    row, column = np.mgrid[:300, :300]
    up, across = 149.5 - row, column - 149.5
    mask, n = egg(across, up, WIDE)
    lobes = ((np.abs(across) - WIDE + 4) / (EAR_OUT + 4)) ** 2 + ((up - EAR_Y) / EAR_HIGH) ** 2 < 1
    n = np.where((lobes & ~mask)[:, :, None], np.array([0, 0, 1.]), n)
    front = mask | lobes
    out = {'front': (n * .5 + .5, front)}
    mask, n = egg(across, up, DEEP)
    nose = (np.abs(up + 25) < 12) & (across > 0) & (across < DEEP + 14 - np.abs(up + 25))
    reach = np.sqrt(((across - EAR_Z) / EAR_LONG) ** 2 + ((up - EAR_Y) / EAR_HIGH) ** 2)
    ridge = np.where((reach > .6) & (reach < 1), np.where(reach < .8, -1., 1.), 0)               # a rim that rises and falls
    way = np.stack([(across - EAR_Z) / EAR_LONG ** 2, (up - EAR_Y) / EAR_HIGH ** 2, np.zeros(up.shape)], 2)
    n = solve.unit(np.where((nose & ~mask)[:, :, None], np.array([.3, 0, 1.]), n) + ridge[:, :, None] * solve.unit(way + 1e-9))
    out['side'] = n * .5 + .5, mask | nose
    return out


def face(turn):
    """The egg seen from turn degrees to its left, with rings around the eyes and a mouth line drawn in."""
    row, column = np.mgrid[:300, :300]
    v, u = 149.5 - row, column - 149.5
    cos, sin = np.cos(np.radians(turn)), np.sin(np.radians(turn))
    # x = u cos + t sin, z = -u sin + t cos on the egg: a quadratic in the depth t
    a = (sin / WIDE) ** 2 + (cos / DEEP) ** 2
    b = u * cos * sin * (1 / WIDE ** 2 - 1 / DEEP ** 2)
    c = (u * cos / WIDE) ** 2 + (u * sin / DEEP) ** 2 + (v / HIGH) ** 2 - 1
    mask = b * b - a * c > 0
    t = (-b + np.sqrt(np.maximum(b * b - a * c, 0))) / a
    x, z = u * cos + t * sin, -u * sin + t * cos
    n = np.stack([x / WIDE ** 2 * cos - z / DEEP ** 2 * sin, v / HIGH ** 2, x / WIDE ** 2 * sin + z / DEEP ** 2 * cos], 2)
    rings = np.sqrt(((np.abs(x) - 38) / 22) ** 2 + ((v - 12) / 16) ** 2)
    drawn = np.where((rings > .8) & (rings < 1) & (z > 0), 1., 0) + ((np.abs(v + 55) < 3) & (np.abs(x) < 25) & (z > 0))
    n = solve.unit(solve.unit(n + 1e-9) + drawn[:, :, None] * np.array([0, .8, 0]))
    return (n * .5 + .5) * mask[:, :, None], mask


@unittest.skipIf(np is None, 'needs numpy, which hython has')
class SlantedTests(unittest.TestCase):
    def test_the_angle_of_slanted_pictures_is_found_from_eyes_and_mouth(self):
        shown = {'front': face(0), 'side': face(270), 'frontleft': face(33), 'frontright': face(-33)}
        views = dict((name, solve.View(name, rgb, mask, flips=(1, 1, 1), lines=True)) for name, (rgb, mask) in shown.items())
        found = head_solve.solve_head(views['front'], views['side'], [views['frontleft'], views['frontright']])[3]
        self.assertEqual(set(found), {'frontleft', 'frontright'})
        self.assertLess(abs(found['frontleft'] - 33), 5)
        self.assertLess(abs(found['frontright'] - 327), 5)

    def test_a_slanted_picture_of_another_head_is_left_out(self):
        shown = {'front': face(0), 'side': face(270), 'frontleft': face(140)}
        views = dict((name, solve.View(name, rgb, mask, flips=(1, 1, 1), lines=True)) for name, (rgb, mask) in shown.items())
        self.assertEqual(head_solve.solve_head(views['front'], views['side'], [views['frontleft']])[3], {})


@unittest.skipIf(np is None, 'needs numpy, which hython has')
class HeadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.views = dict((name, solve.View(name, rgb * mask[:, :, None], mask, flips=(1, 1, 1), lines=True)) for name, (rgb, mask) in pictures().items())
        front, side = cls.views['front'], cls.views['side']
        cls.pixel = 240. / np.nonzero(front.inside.any(axis=1))[0].size          # drawn pixels per solved row
        cls.ear = head_solve.drawn_ear(side, *cls.ear_rows(front))
        ahead, behind, finish, _ = head_solve.solve_head(front, side)
        cell = 2.
        field, corner = solve.field_of(*solve.sheets(front, ahead, behind), cell=cell)
        field = finish(field, corner, cell)
        points, faces, cls.parts = quad_mesh.dense_mesh(field)
        points = points * cell
        cls.points = np.stack([points[:, 0] - front.inside.shape[1] / 2. + .5, points[:, 1], points[:, 2] + corner[2]], 1) * cls.pixel
        cls.points[:, 1] -= (cls.points[:, 1].max() + cls.points[:, 1].min()) / 2

    @classmethod
    def ear_rows(cls, front):
        top = np.nonzero(front.inside.any(axis=1))[0][0]
        return int(top + (HIGH - EAR_Y - EAR_HIGH) / cls.pixel), int(top + (HIGH - EAR_Y + EAR_HIGH) / cls.pixel)

    def test_the_ear_is_found_in_the_side_view(self):
        rows, columns = np.nonzero(self.ear)
        off = self.ear.shape[1] / 2.
        self.assertLess(abs((columns.mean() - off) * self.pixel - EAR_Z + 7), 8)     # the nose makes the picture 14 pixels longer
        self.assertLess(abs(np.ptp(rows) * self.pixel - 2 * EAR_HIGH), 12)
        self.assertLess(abs(np.ptp(columns) * self.pixel - 2 * EAR_LONG), 12)

    def test_the_ears_stand_where_both_views_show_them(self):
        P = self.points
        for sign in (-1, 1):
            ear = P[sign * P[:, 0] > WIDE + 3]
            self.assertGreater(len(ear), 50)
            self.assertLess(abs((sign * ear[:, 0]).max() - WIDE - EAR_OUT), 6)
            self.assertLess(np.ptp(ear[:, 1]), 2 * EAR_HIGH + 8)
            self.assertLess(np.ptp(ear[:, 2]), 2 * EAR_LONG + 8)
            self.assertGreater(np.ptp(ear[:, 2]), EAR_LONG)

    def test_the_size_and_the_nose(self):
        P = self.points
        self.assertEqual(self.parts, 1)
        self.assertLess(abs(np.ptp(P[:, 1]) - 2 * HIGH), 8)
        tip = P[P[:, 2].argmax()]
        self.assertLess(abs(tip[0]), 8)
        self.assertLess(abs(tip[1] + 25), 10)
        self.assertLess(abs(np.ptp(P[:, 2]) - 2 * DEEP - 14), 10)

    def test_without_an_ear_in_the_side_view_nothing_is_invented(self):
        side = self.views['side']
        plain = solve.View.__new__(solve.View)
        plain.__dict__.update(side.__dict__)
        across = (np.arange(side.inside.shape[1]) + .5 - side.inside.shape[1] / 2.) / (side.inside.shape[1] / 2.)
        plain.n = solve.unit(np.dstack([np.tile(across, (side.inside.shape[0], 1)), np.zeros(side.inside.shape), np.ones(side.inside.shape)]))
        self.assertIsNone(head_solve.drawn_ear(plain, *self.ear_rows(self.views['front'])))

    def test_hull(self):
        mask = np.zeros((12, 12), bool)
        mask[2, 2:9] = mask[2:9, 2] = True
        full = head_solve.hull(mask)
        self.assertTrue(full[4, 4] and full[2, 8] and not full[8, 8])


if __name__ == '__main__':
    unittest.main()
