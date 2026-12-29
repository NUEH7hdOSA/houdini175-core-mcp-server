"""A coloured head whose eyes and mouth sit elsewhere than those of the form is laid on it line by line."""
import unittest

try:
    import numpy as np
except ImportError:             # the parent process has no numpy
    np = None

SKIN, HAIR, DARK = (.99, .85, .75), (.75, .4, .28), (.15, .08, .06)
SIZE = 300                      # pixels of a radius; the head is an ellipsoid (.8, 1, .9)
EYES = ((-.3, .1), (.3, .1))    # on the form, in units of the height
MOUTH = (0., -.42)


def spots(x, y, move):
    """Eyes (rings) and mouth (a bar), drawn larger and higher or lower by move."""
    size, up = move
    lines = np.zeros(x.shape, bool)
    for cx, cy in EYES:
        far = np.sqrt(((x - cx * size) / 1.5) ** 2 + (y - cy * size - up) ** 2) / size
        lines |= (far < .1) & (far > .07)
    return lines | (abs(x) < .18 * size) & (abs(y - MOUTH[1] * size - up) < .018 * size)


def ball(half):
    ys, xs = np.mgrid[:2 * SIZE + 20, :2 * SIZE + 20]
    x, y = (xs - SIZE - 9.5) / SIZE, -(ys - SIZE - 9.5) / SIZE
    left = 1 - (x / half) ** 2 - y ** 2
    return x, y, np.sqrt(np.maximum(left, 0)), left > 0


def drawn():
    """Front, side and back as normals."""
    out = {}
    for view, half, deep in (('front', .8, .9), ('side', .9, .8), ('back', .8, .9)):
        x, y, z, inside = ball(half)
        n = np.stack([x / half ** 2, y, z / deep], 2)
        if view == 'front':
            n[spots(x, y, (1, 0)) & inside] += np.array([0, .8, 0])
        n /= np.maximum(np.sqrt((n ** 2).sum(axis=2)), 1e-9)[:, :, None]
        out[view] = np.where(inside[:, :, None], n * .5 + .5, 0), inside
    return out


def colored(move):
    out = {}
    for view, half in (('front', .8), ('side', .9), ('back', .8)):
        x, y, _, inside = ball(half)
        rgb = np.empty(x.shape + (3,))
        rgb[:] = SKIN
        if view == 'front':
            rgb[spots(x, y, move)] = DARK
            rgb[(y > .55) | (abs(x + .3) < .1) & (y > -.05)] = HAIR          # a strand across one eye
        else:
            rgb[(y > .55) | (view == 'back')] = HAIR
        rgb[~inside] = 1
        out[view] = rgb, inside
    return out


def head():
    """An ellipsoid with its uv: longitude and latitude."""
    across, up = 72, 36
    points, faces, uv = [], [], []
    for j in range(up + 1):
        for i in range(across):
            a, b = 2 * np.pi * i / across, np.pi * (j / float(up) - .5)
            points.append((.8 * np.sin(a) * np.cos(b), np.sin(b), .9 * np.cos(a) * np.cos(b)))
    for j in range(up):
        for i in range(across):
            k = (i + 1) % across
            faces.append([j * across + i, j * across + k, (j + 1) * across + k, (j + 1) * across + i])
            uv += [(i / float(across), j / float(up)), ((i + 1.) / across, j / float(up)), ((i + 1.) / across, (j + 1.) / up), (i / float(across), (j + 1.) / up)]
    points = np.array(points)
    middle = np.array([np.mean([points[p][1] for p in face]) for face in faces])
    caps = [(n, face) for n, face in enumerate(faces) if middle[n] > .55]        # hair: a cap a little larger than the head
    uv = np.array(uv)
    uv = np.concatenate([uv] + [uv[4 * n:4 * n + 4] for n, _ in caps])
    count = len(points)
    return np.concatenate([points, points * 1.03]), faces + [[p + count for p in face] for _, face in caps], uv, [True] * len(faces) + [False] * len(caps)


@unittest.skipIf(np is None, 'needs numpy')
class LineTests(unittest.TestCase):
    def test_eyes_and_mouth_land_on_the_drawn_ones(self):
        from paint_solve import paint
        points, faces, uv, face = head()
        image, facts = paint(points, faces, uv, colored((.85, .06)), 512, 0., 4, chosen=face, forms=drawn())
        self.assertGreater(facts['line_match']['front'], .35)

        def color(x, y):
            b = np.arcsin(y)
            a = np.arcsin(x / .8 / np.cos(b)) % (2 * np.pi)
            u, v = a / 2 / np.pi * 512, (b / np.pi + .5) * 512
            return image[int(v), int(u) % 512]
        for x, y in ((0, MOUTH[1]), (-.1, MOUTH[1]), (.3 + .085 * 1.5, .1), (.3, .1 + .085), (.3, .1 - .085),
                     (-.3, .1 + .085), (-.3 - .085 * 1.5, .1)):       # the eye under the strand comes from the other one
            self.assertLess(color(x, y).max(), .6, (x, y))
        for x, y in ((0, .2), (0, -.3), (.3, -.2), (-.3, .3), (-.3, .45)):             # skin, where the strand lay too
            self.assertLess(abs(color(x, y) - np.array(SKIN)).max(), .06, (x, y))

    def test_dark_lines_keep_their_colour_where_pictures_join(self):
        """The front shows light skin with dark strands, the sides dark hair only: no strand may turn into a red none of them has."""
        from paint_solve import paint
        points, faces, uv, face = head()
        count = sum(face)
        pictures = {}
        for view, half in (('front', .8), ('side', .9), ('back', .8)):
            x, y, _, inside = ball(half)
            rgb = np.empty(x.shape + (3,))
            rgb[:] = SKIN if view == 'front' else HAIR
            rgb[(view == 'front') & (abs(abs(x) - .45) < .05)] = (.42, .17, .12)
            rgb[~inside] = 1
            pictures[view] = rgb, inside
        image, _ = paint(points[:max(map(max, faces[:count])) + 1], faces[:count], uv[:4 * count], pictures, 256, 0., 4)
        self.assertLess(image[128, :, 1].min(), .25)
        self.assertGreater(image[60:200, :, 1].min(), .1)

    def test_a_lash_longer_than_the_eye_of_the_form_stays_whole(self):
        from paint_solve import paint
        points, faces, uv, face = head()
        pictures = colored((1, 0))
        x, y, _, inside = ball(.8)
        rgb = pictures['front'][0]
        rgb[inside & (y < .55)] = SKIN
        rgb[spots(x, y, (1, 0)) | (abs(x) > .4) & (abs(x) < .56) & (abs(y - .1) < .02)] = DARK
        image, _ = paint(points, faces, uv, pictures, 512, 0., 4, chosen=face, forms=drawn())

        def color(x, y):
            b = np.arcsin(y)
            return image[int((b / np.pi + .5) * 512), int(np.arcsin(x / .8 / np.cos(b)) % (2 * np.pi) / 2 / np.pi * 512) % 512]
        for side in (-1, 1):
            self.assertLess(color(side * .53, .1).max(), .6, side)
        self.assertLess(abs(color(.53, .2) - np.array(SKIN)).max(), .06)

    def test_a_part_of_the_head_is_refused(self):
        from paint_solve import paint
        points, faces, uv, face = head()
        low = [use and max(points[p][1] for p in one) < .5 for use, one in zip(face, faces)]
        try:
            paint(points, faces, uv, colored((.85, .06)), 256, 0., 4, chosen=low, forms=drawn())
        except ValueError as error:
            self.assertIn('whole head', str(error))
        else:
            self.fail('accepted')


if __name__ == '__main__':
    unittest.main()
