"""Slanted pictures of a head laid on its front and side view: the same eyes, brows, nose and mouth are found in all of them.

An image AI turns a head by about, not exactly, the angle it was asked for (32 degrees instead of 45 is common), and nothing in the
picture says where its middle is.  Three things together settle that.  The dome of the skull has the same middle in every view: that
gives the offset.  The outline of the far cheek shows how round the face is half way between front and side, which neither of those
views can tell.  And the lines drawn in the front and the side view, carried over that form, must fall on the lines of the
slanted picture: that gives the angle, and then small offsets for every height.  Python 2.7 and 3 with numpy (worker).
"""
import numpy as np

from turnaround_solve import blurred, shrink

TURNS = np.arange(22., 66., 2.)      # degrees a slanted view may really show
BAND = .07                           # features this high (share of the head) move together
LOOSE = .035                         # and by no more than this
DEEPER = .11                         # how far a place of the face may lie before or behind the plain form
SURE = .3                            # pictures whose lines agree less than this do not show the same face
SHAPES = np.arange(1.5, 3.61, .1)    # how square a cross section may be (2: an ellipse)
DOME = (.12, .4)                     # rows of the skull above brows and ears


def drawn_edges(view, inside, times=10):
    """How much the drawn normals differ from their surroundings: high on lids, brows, lips, folds."""
    cover = np.maximum(blurred(inside.astype(float), times), 1e-6)
    normals = np.where(inside[:, :, None], view.n, 0)
    calm = np.stack([blurred(normals[:, :, k], times) / cover for k in range(3)], 2)
    calm /= np.maximum(np.sqrt((calm ** 2).sum(axis=2)), 1e-9)[:, :, None]
    edges = np.where(shrink(inside, 4), np.sqrt(((view.n - calm) ** 2).sum(axis=2)), 0)
    return np.minimum(edges, .8)


def at(picture, rows, columns):
    """Values of a picture at places (rows and columns of one shape), linear, 0 outside."""
    good = (rows >= 0) & (rows < picture.shape[0] - 1) & (columns >= 0) & (columns < picture.shape[1] - 1)
    r, c = np.where(good, rows, 0), np.where(good, columns, 0)
    y, x = r.astype(int), c.astype(int)
    down, right = r - y, c - x
    return good * ((picture[y, x] * (1 - right) + picture[y, x + 1] * right) * (1 - down)
                   + (picture[y + 1, x] * (1 - right) + picture[y + 1, x + 1] * right) * down)


def alike(a, b, weight):
    """Correlation of two sets of values."""
    total = max(weight.sum(), 1e-9)
    a, b = a - (a * weight).sum() / total, b - (b * weight).sum() / total
    return float((a * b * weight).sum() / max(np.sqrt((a * a * weight).sum() * (b * b * weight).sum()), 1e-9))


class Lines(object):
    """The lines drawn in one view at the places of the head they lie on: rows, x (to the left of the character), z (forward)."""

    def __init__(self, edges, x, z, weight):
        there = weight > .01
        self.rows, self.x, self.z = np.nonzero(there)[0].astype(float), x[there], z[there]
        self.values, self.soft, self.weight = edges[there], blurred(edges, 6)[there], weight[there]


class Slanted(object):
    """A picture of the head from the left (sign 1) or right (-1) of the character, and how it lies on the head:
    column = x cos(turn) - sign z sin(turn) + half its width + the offset of the row."""

    def __init__(self, view, sign, ys):
        self.view, self.sign, self.top, self.tall = view, sign, ys[0], len(ys)
        self.edges = drawn_edges(view, view.inside)
        self.soft = blurred(self.edges, 6)
        self.turn, self.match = 45., 0.
        self.offset, self.lift = np.zeros(self.tall), np.zeros(self.tall)
        inside = view.inside[ys]
        there = np.nonzero(inside.any(axis=1))[0]
        half = view.inside.shape[1] / 2.
        low = np.interp(np.arange(self.tall), there, [np.nonzero(inside[y])[0][0] - half for y in there])
        high = np.interp(np.arange(self.tall), there, [np.nonzero(inside[y])[0][-1] + 1 - half for y in there])
        self.far, self.near = (-low, high) if sign > 0 else (high, -low)     # how far the outline reaches, both counted outwards

    def outline(self, turn, half, middle, deep):
        """The offset of the picture (from the dome) and how square the front of every row is (from the far cheek) at a turn."""
        cos, sin = np.cos(np.radians(turn)), np.sin(np.radians(turn))
        rows = slice(int(DOME[0] * self.tall), int(DOME[1] * self.tall))
        # the dome reaches as far in front as behind: its middle is the middle of the head
        off = float(np.median(((self.near - self.far) / 2 + middle * sin)[rows]))
        s = np.linspace(0, 1, 80)[None]
        reach = np.stack([(half[:, None] * s * cos + deep[:, None] * (1 - s ** p) ** (1 / p) * sin).max(axis=1) for p in SHAPES], 1)
        drawn = self.far + off - middle * sin
        shape = np.array([np.interp(d, line, SHAPES) for d, line in zip(drawn, reach)])
        return self.sign * off, shape

    def columns(self, x, z, turn):
        angle = np.radians(turn)
        return x * np.cos(angle) - self.sign * z * np.sin(angle) + self.view.inside.shape[1] / 2. - .5

    def agreement(self, lines, turn, off):
        return alike(at(self.soft, lines.rows, self.columns(lines.x, lines.z, turn) + off), lines.soft, lines.weight)

    def by_height(self, lines, turn, off):
        """Offsets (columns, rows) for every row of the head that lay this picture on lines, beyond off."""
        loose = max(2, int(LOOSE * self.tall))
        middles, found = np.arange(.5 * BAND * self.tall, self.tall, .5 * BAND * self.tall), []
        columns, height = self.columns(lines.x, lines.z, turn) + off, lines.rows - self.top
        for middle in middles:
            here = np.abs(height - middle) < BAND * self.tall
            if here.sum() < 20:
                found.append((0, 0, 0))
                continue
            near = lines.weight[here] * np.exp(-.5 * ((height[here] - middle) / (.5 * BAND * self.tall)) ** 2)
            values = lines.values[here]
            best = (-9, 0, 0)
            for step in (3, 1):                      # first roughly
                reach = range(-loose, loose + 1, step) if step > 1 else (-2, -1, 0, 1, 2)
                best = max((alike(at(self.edges, lines.rows[here] + dy, columns[here] + dx), values, near)
                            - .15 * (dx * dx + dy * dy) / float(loose * loose), dx, dy)
                           for dx in [best[1] + d for d in reach] for dy in [best[2] + d for d in reach])
            found.append((best[1], best[2], max(best[0], 0) ** 2 * float((near * values ** 2).sum())))
        found = np.array(found)
        # heights without a feature follow their neighbours
        spread = np.exp(-.5 * ((np.arange(self.tall)[:, None] - middles[None]) / (.6 * BAND * self.tall)) ** 2) * found[None, :, 2]
        total = spread.sum(axis=1) + max(.05 * found[:, 2].max(), 1e-9)
        return (spread * found[None, :, 0]).sum(axis=1) / total, (spread * found[None, :, 1]).sum(axis=1) / total

    def read(self, picture, rows, x, z):
        """The values a picture of this view shows at places of the head."""
        height, line = np.clip(rows - self.top, 0, self.tall - 1), np.arange(self.tall)
        return at(picture, rows + np.interp(height, line, self.lift), self.columns(x, z, self.turn) + np.interp(height, line, self.offset))

    def straight(self, picture):
        """A picture of this view with the offsets of its rows taken out."""
        rows, columns = np.mgrid[:picture.shape[0], :picture.shape[1]].astype(float)
        height, line = np.clip(rows - self.top, 0, self.tall - 1), np.arange(self.tall)
        return at(picture, rows + np.interp(height, line, self.lift), columns + np.interp(height, line, self.offset))


class Places(object):
    """Places of the face, by height and distance from its middle, whose lines are looked for together.  Left and right count as one:
    what a wrong turn does to them is opposite, what a wrong depth does is the same, so the two can be told apart."""

    def __init__(self, lines, top, tall, half):
        self.lines, self.top, self.tall, self.half = lines, top, tall, half
        height = lines.rows - top
        aside = np.abs(lines.x) / np.interp(height, np.arange(tall), half)
        self.spots = [(y, x) for y in np.arange(.2 * tall, tall, .04 * tall) for x in (.05, .25, .45, .65, .85)]
        self.near = np.stack([np.exp(-.5 * ((height - y) / (.035 * tall)) ** 2 - .5 * ((aside - x) / .12) ** 2) for y, x in self.spots]) * lines.weight
        self.near = np.where(self.near > .02, self.near, 0)
        self.total = np.maximum(self.near.sum(axis=1), 1e-9)
        mean = self.near.dot(lines.values) / self.total
        self.power = np.maximum(self.near.dot(lines.values ** 2) - mean ** 2 * self.total, 1e-12)
        self.mean = mean

    def compared(self, found):
        """Correlation of found, one value per point, with the lines at every place."""
        mean = self.near.dot(found) / self.total
        power = np.maximum(self.near.dot(found ** 2) - mean ** 2 * self.total, 1e-12)
        return (self.near.dot(found * self.lines.values) - mean * self.mean * self.total) / np.sqrt(power * self.power)

    def depths(self, view, turn, off, lift):
        """(agreement, forward shift of every place) that lay the lines on the slanted view turned by turn."""
        lines, sin = self.lines, np.sin(np.radians(turn))
        most = DEEPER * self.tall
        steps = np.linspace(-most, most, 25)
        columns = view.columns(lines.x, lines.z, turn) + off
        rows = lines.rows + np.interp(lines.rows - self.top, np.arange(self.tall), lift)
        scores = np.array([self.compared(at(view.edges, rows, columns - view.sign * step * sin)) - .2 * (step / most) ** 2 for step in steps])
        best = scores.argmax(axis=0)
        sure = self.power * np.clip(scores.max(axis=0), 0, 1) ** 2
        return float((self.power * scores.max(axis=0)).sum() / self.power.sum()), steps[best], sure

    def field(self, shifts, sure, height, aside):
        """The shifts between the places, 0 where nothing is drawn; height: rows (n), aside: share of the half width (n x m)."""
        base = .02 * sure.max()
        above, below = np.zeros(aside.shape), np.full(aside.shape, base)
        for (y, x), shift, weight in zip(self.spots, shifts, sure):
            near = weight * np.exp(-.5 * ((height[:, None] - y) / (.03 * self.tall)) ** 2 - .5 * ((aside - x) / .12) ** 2)
            above += near * shift
            below += near
        return above / below


def lay(front_lines, side_lines, views, half, middle, deep):
    """Lays the slanted pictures (list of Slanted) on the head.  front_lines(shape, dent) and side_lines(shape, sign, dent) give the lines of
    the two views over a head whose rows are as square as shape says; half, middle, deep: half width, middle and half depth of the rows.
    Returns the views that show this face, the shape of the rows, dent(height, aside): how far places of the face lie behind that
    form, and columns and rows by which the side view is off (side pixel = place + those)."""
    kept, shapes, dents = [], [], []
    top, tall = views[0].top, views[0].tall
    for view in views:
        tries = []
        for turn in TURNS:
            off, shape = view.outline(turn, half, middle, deep)
            shape = calm_shape(shape)
            tries.append((view.agreement(front_lines(shape), turn, off), turn, off, shape))
        _, turn, off, shape = max(tries, key=lambda t: t[0])
        lines = front_lines(shape)
        lift = view.by_height(lines, turn, off)[1]
        tries = []
        for turn in np.arange(max(TURNS[0], turn - 8), min(TURNS[-1], turn + 14) + .1, 2.):
            off, shape = view.outline(turn, half, middle, deep)
            shape = calm_shape(shape)
            places = Places(front_lines(shape), top, tall, half)
            tries.append(places.depths(view, turn, off, lift) + (turn, off, shape, places))
        view.match, shifts, sure, view.turn, off, shape, places = max(tries, key=lambda t: t[0])
        view.offset[:], view.lift = off, lift
        if view.match >= SURE:
            kept.append(view)
            shapes.append(shape)
            dents.append((places, shifts, sure))
    if not kept:
        return kept, None, None, None

    def dent(height, aside):
        return np.mean([places.field(shifts, sure, height, aside) for places, shifts, sure in dents], axis=0)
    shape, moves = np.mean(shapes, axis=0), []
    for view in kept:
        dx, dy = view.by_height(front_lines(shape, dent), view.turn, view.offset[0])
        view.offset, view.lift = view.offset + dx, dy
        level = Slanted.__new__(Slanted)
        level.__dict__.update(view.__dict__)
        level.edges = view.straight(view.edges)
        dx, dy = level.by_height(side_lines(shape, view.sign, dent), view.turn, 0.)
        moves.append((view.sign * dx / np.sin(np.radians(view.turn)), -dy))
    return kept, shape, dent, np.mean(moves, axis=0)


def calm_shape(shape):
    """Shapes of the rows without the steps of single pixels and without lashes that stand out of the cheek."""
    tall = len(shape)
    reach = max(1, int(.02 * tall))
    held = np.pad(shape, reach, 'edge')
    calm = np.median([held[k:k + tall] for k in range(2 * reach + 1)], axis=0)
    kernel = np.exp(-.5 * (np.arange(-4 * reach, 4 * reach + 1) / float(1.5 * reach)) ** 2)
    return np.convolve(np.pad(calm, 4 * reach, 'edge'), kernel / kernel.sum(), 'valid')
