"""Coloured pictures laid line on line over the drawn normals a part was made from.

A coloured head wears hair and has eyes of its own size, so its outline says little about where the eyes, brows and mouth of the
form are.  Both pictures show the same lines, though: they are found in both, brought together first as a whole (size and place),
then one by one, and every place of the mesh reads its colour from the matching place of the coloured picture.  What belongs to
other parts (a strand across a brow, the outline of the hair) is left out as whole regions, and what it hides of a face is taken
from the other half.  Python 2.7 and 3 with numpy (worker).
"""
import numpy as np

from head_views import at, drawn_edges
from turnaround_solve import View, blurred, grow, label, shrink

ROWS = 360                  # height the drawn normals are compared at
SIZES = np.arange(.7, 1.61, .06)        # how much larger the form may be than the coloured picture laid over the outline
SHIFT, SHIFT_STEP = .16, .02            # and how far off, in shares of the height of the part
PLAIN = .3                  # what a size other than that of the outline costs
FEATURE = .12               # lines at least this strong (share of the strongest) are a feature
LEAST_MATCH = .3            # features that agree less than this keep the place the whole picture gives them
LEAST_SEEN = .3             # or of which less is to be seen
WELL_SEEN = .5              # and at least one of a pair must be seen this much: half an ear is worse than none
HIDDEN = .5                 # how much hidden lines still count
FAR = .07                   # and they move by no more than this share of the height
TWINS = .03                 # left and right features mirror each other this closely
FAINT = .03                 # lines weaker than this (sRGB) are the grain of the picture
ALONE = .9                  # a feature seen this much finds its own place: no drawn face is quite even
EVEN = .025                 # and leaves that of its pair by this share of the height at most
MOSTLY = .6                 # a drawn stroke with this share inside the box of a feature belongs to it, tips and all
STEP = .03                  # how far the rows of a side view may lie off those of the front view
SQUARE = .5                 # a feature is taken from views it faces this much: ears from the side
PLAIN_SKIN = .05            # colours this far from the skin (sRGB) are neither light nor shade of it
LEAST_AREA = .0025          # share of the squared height a foreign area has at least
SURELY_OWN = .9             # and one that belongs more than this is the part's own even between foreign ones
DEEP = .16                  # a feature reaches this far in depth, share of the height
LINE_TONE = (.12, .3, .32)   # how much darker red, green and blue of a drawn line are than the skin
FOREIGN = .3                # a colour that belongs less than this to the part is foreign
OTHER_SHAPE = .15           # outline of the part and of the drawn normals: proportions may differ by this (log)
LEAST_LINES = .15           # normals that bend less than this anywhere show no lines
OTHER_HALF = .3             # weight of colours taken from the other half of the face
FRONT_FIRST = .3            # places the front view shows this squarely take their lines from it


def cosine(a, b, weight):
    """How well two pictures of lines agree; lines only one of them has count against it."""
    return float((a * b * weight).sum() / max(np.sqrt((a * a).sum() * (b * b * weight).sum()), 1e-9))


def regions(picture, belongs, closed=False):
    """What of a coloured picture belongs to the part: not whole areas in the colours of other parts and the line around them; thin
    lines inside the part, such as a brow in the colour of the hair, stay.  closed: lashes and lips inside a foreign area go too."""
    tall, wide = picture.mask.shape
    share = belongs(picture.values.reshape(-1, 3)).reshape(tall, wide)
    thick = max(2, int(round(picture.height / 180.)))
    bad = (share < FOREIGN) & picture.mask
    names, sizes = label(shrink(bad, thick))
    core = (sizes > LEAST_AREA * picture.height ** 2)[names] & (names > 0)          # a thick brow is no strand of hair
    if closed:
        far = 5 * thick
        room = np.pad(grow(core, thick), far, 'constant')
        core = shrink(grow(room, far), far)[far:-far, far:-far] & (share < SURELY_OWN) | core
        return ~grow(core, thick) & ~bad & shrink(picture.mask, thick)       # nor the line around the figure
    return ~grow(core, 2 * thick + 1) & shrink(picture.mask, thick + 1)


class Colored(object):
    """The lines of one coloured picture and what of it belongs to the part."""

    def __init__(self, picture, belongs):
        self.picture = picture
        self.clear = regions(picture, belongs)
        self.usable = self.clear.astype(float)

        times = max(6, int(round(picture.height / 60.)))
        cover = np.maximum(blurred(self.usable, times), 1e-6)
        rgb = np.sqrt(np.clip(picture.values, 0, 1))
        calm = np.stack([blurred(np.where(self.clear, rgb[:, :, k], 0), times) / cover for k in range(3)], 2)
        self.edges = np.where(shrink(self.clear, 2), np.sqrt(((rgb - calm) ** 2).sum(axis=2)), 0)


class LinesOn(object):
    """How the places of one direction (across, up in metres) lie on a coloured picture."""

    def __init__(self, colored, normals, inside, low, high, whole_low, whole_high):
        """normals, inside: the drawn lines and the outline, cut to the outline; low, high: the part in this direction; whole_low, whole_high: the mesh the picture is laid over."""
        self.colored, self.low, self.high = colored, low, high
        self.whole_low, self.size = whole_low, np.maximum(whole_high - whole_low, 1e-9)
        self.tall = high[1] - low[1]
        self.soft = [blurred(normals, k) for k in (8, 2)]
        self.soft_colors = [blurred(colored.edges, k) for k in (8, 2)]
        rows, columns = normals.shape
        ys, xs = np.nonzero(inside)
        self.x = low[0] + (xs + .5) / columns * (high[0] - low[0])
        self.y = high[1] - (ys + .5) / rows * self.tall
        self.at = ys, xs
        self.middle = np.array([(low[0] + high[0]) / 2, (low[1] + high[1]) / 2])
        self.whole = np.array([1., 1., 0., 0.])      # size across and up, shift across and up
        self.features, self.steps, self.strokes = [], None, None
        self.normals = normals

    def pixels(self, x, y):
        return self.colored.picture.pixels((x - self.whole_low[0]) / self.size[0], (y - self.whole_low[1]) / self.size[1])

    def moved(self, x, y, how, middle):
        return middle[0] + (x - middle[0]) / how[0] + how[2], middle[1] + (y - middle[1]) / how[1] + how[3]

    def score(self, x, y, wanted, level, shown_only=False):
        column, row = self.pixels(x, y)
        found, clear = at(self.soft_colors[level], row, column), at(self.colored.usable, row, column)
        agree = cosine(wanted * np.maximum(clear, HIDDEN) if shown_only else wanted, found, clear)
        power = (found * found * clear).sum()
        return agree * float(np.sqrt(power / (power + FAINT ** 2 * clear.sum() + 1e-12))), clear

    def bring_together(self, start=None):
        """Size and place of the whole picture, coarse to fine."""
        ys, xs = self.at
        best = (-1, self.whole)
        thin = slice(None, None, max(1, len(xs) // 5000))
        x, y, wanted = self.x[thin], self.y[thin], self.soft[0][ys, xs][thin]

        def attempt(how, level=0):
            px, py = self.moved(x, y, how, self.middle)
            return self.score(px, py, wanted, level)[0] - PLAIN * (np.log(how[0]) ** 2 + np.log(how[1]) ** 2 + 2 * np.log(how[0] / how[1]) ** 2)
        steps = np.arange(-SHIFT, SHIFT + 1e-6, SHIFT_STEP) * self.tall
        for size in (SIZES if start is None else [start[1]]):
            for up in (steps if start is None else start[3] + np.arange(-2, 3) * SHIFT_STEP * self.tall):
                for across in steps:
                    how = np.array([size, size, across, up])
                    value = attempt(how)
                    if value > best[0]:
                        best = value, how
        for level, scale in ((0, .5), (0, .25), (1, .15), (1, .07)):
            if level:
                wanted = self.soft[1][ys, xs][thin]
                best = attempt(best[1], 1), best[1]
            best = climb(lambda how: attempt(how, level), best, np.array([.06, .06, SHIFT_STEP * self.tall, SHIFT_STEP * self.tall]) * scale)
        self.whole, self.match = best[1], self.score(*(self.moved(x, y, best[1], self.middle) + (self.soft[1][ys, xs][thin], 1)))[0]
        return self

    def one_by_one(self, halves=False):
        """Every eye, brow, mouth: its own small shift and size.  halves: the left and the right one of a face move alike."""
        rows, columns = self.normals.shape
        names, sizes = label(grow(self.normals > FEATURE * self.normals.max(), max(2, rows // 90)))
        for k in [k for k in range(1, len(sizes)) if sizes[k] > rows * columns * .0008]:
            ys, xs = np.nonzero(grow(names == k, 3))
            x, y = self.low[0] + (xs + .5) / columns * (self.high[0] - self.low[0]), self.high[1] - (ys + .5) / rows * self.tall
            sx, sy = self.moved(x, y, self.whole, self.middle)
            self.features.append({'box': np.array([x.min(), x.max(), y.min(), y.max()]), 'at': (sx, sy), 'wanted': self.soft[1][ys, xs],
                                  'middle': np.array([(sx.min() + sx.max()) / 2, (sy.min() + sy.max()) / 2]), 'how': None, 'match': 0.})
        for one in self.features:
            if one['how'] is not None:
                continue
            pair, lone = [(one, 1.)], False
            if halves:
                left, right, bottom, top = one['box']
                twin = np.array([-right, -left, bottom, top]) + np.array([1, 1, 0, 0]) * 2 * self.middle[0]
                other = min(self.features, key=lambda f: np.abs(f['box'] - twin).max())
                if np.abs(other['box'] - twin).max() < TWINS * self.tall:
                    lone = other is one             # nose and mouth stay in the middle
                    pair = pair if lone else pair + [(other, -1.)]
            seen = [float((self.score(f['at'][0], f['at'][1], f['wanted'], 1)[1] * f['wanted']).sum() / max(f['wanted'].sum(), 1e-9)) for f, _ in pair]

            def attempt(how):
                if lone and how[2] or max(np.abs(np.log(how[:2]))) > .45 or max(np.abs(how[2:])) > FAR * self.tall:
                    return -1.
                total = 0.
                for (f, sign), clear in zip(pair, seen):
                    if clear > LEAST_SEEN:
                        px, py = self.moved(f['at'][0], f['at'][1], how * np.array([1, 1, sign, 1]), f['middle'])
                        total += clear * self.score(px, py, f['wanted'], 1, True)[0]
                away = np.append(np.log(how[:2]) / .5, how[2:] / (1.5 * FAR * self.tall))
                return total / max(sum(c for c in seen if c > LEAST_SEEN), 1e-9) - .3 * float(away.dot(away))
            how, value = np.array([1., 1., 0., 0.]), 0.
            if max(seen) > WELL_SEEN:
                steps = np.linspace(-FAR, FAR, 13) * self.tall
                tries = [np.array([size, size, a, b]) for size in (.8, 1., 1.25) for a in ([0.] if lone else steps) for b in steps]
                best = max(((attempt(t), t) for t in tries), key=lambda found: found[0])
                for scale in (1., .5, .25):
                    best = climb(attempt, best, np.array([.08, .08, .01 * self.tall, .01 * self.tall]) * scale)
                if best[0] > LEAST_MATCH:
                    value, how = best
            for (f, sign), clear in zip(pair, seen):
                f.update(how=how * np.array([1, 1, sign, 1]), match=value, seen=clear)
                if value and clear > ALONE and not lone:
                    f['how'] = self.on_its_own(f)
        return self

    def on_its_own(self, one):
        """The place of one of a pair, near the one both have."""
        start = one['how']

        def attempt(how):
            off = how[2:] - start[2:]
            if np.abs(off).max() > EVEN * self.tall or np.abs(np.log(how[:2] / start[:2])).max() > .05:
                return -1.
            px, py = self.moved(one['at'][0], one['at'][1], how, one['middle'])
            return self.score(px, py, one['wanted'], 1, True)[0] - .1 * float(off.dot(off)) / (EVEN * self.tall) ** 2
        best = attempt(start), start
        for scale in (1., .5, .25):
            best = climb(attempt, best, np.array([.02, .02, .008 * self.tall, .008 * self.tall]) * scale)
        return best[1]

    def form(self, flat):
        """(lines, across, up) of the drawn normals at places of the mesh."""
        x, y = flat[:, 0], flat[:, 1]
        if self.steps is not None:
            y = y + np.interp(y, *self.steps)
        rows, columns = self.normals.shape
        return at(self.soft[1], (self.high[1] - y) / self.tall * rows - .5, (x - self.low[0]) / (self.high[0] - self.low[0]) * columns - .5), x, y

    def agree_with(self, front, own, other):
        """own, other: the same places of the mesh as this and the front view see them.  The form was made by moving the rows of its side
        view until eyes and mouth met those of the front view; here the same is done again, band by band."""
        wanted, rows, moves = front.form(other)[0], [], []
        for one in sorted(self.features, key=lambda f: f['box'][2]):
            near = (own[:, 1] > one['box'][2]) & (own[:, 1] < one['box'][3])
            if near.sum() < 200 or wanted[near].max() < FEATURE / 2 * front.normals.max():
                continue
            tries = np.linspace(-STEP, STEP, 21) * self.tall
            values = [cosine(wanted[near], self.form(own[near] + np.array([0, t]))[0], np.ones(near.sum())) - .3 * (t / self.tall / STEP) ** 2 for t in tries]
            if max(values) > LEAST_MATCH:
                rows.append((one['box'][2] + one['box'][3]) / 2)
                moves.append(tries[int(np.argmax(values))])
        if rows:
            self.steps = np.array(rows), np.array(moves)

    def zone(self, flat):
        """1 on the features this view shows squarely, 0 away from them.  flat: across, up, towards the viewer."""
        _, x, y = self.form(flat)
        found = np.zeros(len(x))
        for one in self.features:
            if one['match'] and one['square'] > SQUARE:
                left, right, bottom, top = one['box']
                edge = .006 * self.tall             # a rounded box: its corners often hold tips of hair
                away = (np.abs(x - (left + right) / 2) / ((right - left) / 2 + edge)) ** 4 + (np.abs(y - (bottom + top) / 2) / ((top - bottom) / 2 + edge)) ** 4
                level = np.abs(flat[:, 2] - one['depth']) < DEEP * self.tall         # not what lies far behind an eye, before the ear
                found = np.maximum(found, np.clip((1.15 - away) / .3, 0, 1) * level)
        return found

    def take_strokes(self, skin):
        """Which feature every drawn stroke belongs to: lashes often reach beyond the eye of the form."""
        values = np.sqrt(np.clip(self.colored.picture.values, 0, 1))
        names, sizes = label((np.sqrt(((values - skin) ** 2).sum(axis=2)) > PLAIN_SKIN) & self.colored.clear)
        self.strokes = np.full(names.shape, -1)
        for k, one in enumerate(self.features):
            if one['match'] and one['square'] > SQUARE:
                left, right, bottom, top = one['box']
                across, up = np.meshgrid(np.linspace(left, right, 200), np.linspace(bottom, top, 200))
                column, row = self.pixels(*self.places(np.stack([across.ravel(), up.ravel()], 1), False))
                box = slice(max(int(row.min()), 0), int(row.max()) + 2), slice(max(int(column.min()), 0), int(column.max()) + 2)
                inside = np.bincount(names[box].ravel(), minlength=len(sizes))
                mine = inside > MOSTLY * np.maximum(sizes, 1)
                mine[0] = False
                self.strokes[mine[names]] = k

    def stroke(self, flat):
        """1 on the strokes of the features this view shows."""
        column, row = self.pixels(*self.places(flat))
        tall, wide = self.strokes.shape
        found = self.strokes[np.clip(np.round(row).astype(int), 0, tall - 1), np.clip(np.round(column).astype(int), 0, wide - 1)]
        depth = np.array([one.get('depth', 0.) for one in self.features] + [0.])[found]
        return ((found >= 0) & (np.abs(flat[:, 2] - depth) < DEEP * self.tall)).astype(float)

    def places(self, flat, mesh=True):
        """(across, up) in metres on the mesh, or on the form, -> the same in the coloured picture."""
        x, y = self.form(flat)[1:] if mesh else flat.T
        sx, sy = self.moved(x, y, self.whole, self.middle)
        total, dx, dy = np.full(len(x), .02), np.zeros(len(x)), np.zeros(len(x))
        for one in self.features:
            if not one['match']:
                continue
            left, right, bottom, top = one['box']
            away = np.sqrt(np.maximum(np.maximum(left - x, x - right), 0) ** 2 + np.maximum(np.maximum(bottom - y, y - top), 0) ** 2) / self.tall
            weight = np.exp(-(away / .03) ** 2) / (away + .004) * .004
            mx, my = self.moved(sx, sy, one['how'], one['middle'])
            total, dx, dy = total + weight, dx + weight * (mx - sx), dy + weight * (my - sy)
        return sx + dx / total, sy + dy / total


def cut(view, half_turn):
    """(lines, outline) of a picture of normals, cut to the outline; half_turn: mirrored."""
    view = view.mirrored() if half_turn else view
    ys, xs = np.nonzero(view.inside)
    box = slice(ys.min(), ys.max() + 1), slice(xs.min(), xs.max() + 1)
    return drawn_edges(view, view.inside)[box], view.inside[box]


def skin_of(colored):
    """The most common colour of the part in one picture, sRGB as its square root."""
    rgb = np.sqrt(np.clip(colored.picture.values[colored.clear], 0, 1))
    if not len(rgb):
        return None
    cells = (rgb * 15.99).astype(int).dot(np.array([256, 16, 1]))
    common = np.bincount(cells).argmax()
    return np.median(rgb[cells == common], axis=0)


def line_up(looks, forms, places, normals, turned, belongs):
    """Give the looks their lines.  forms: {view: (rgb, mask)} of the drawn normals, places, normals: samples of the part,
    turned(rgb, mask): 1 where the figure of a side view looks along +z to the right, else -1.  Returns {view: how well the lines agree}."""
    match, colored, sides = {}, {}, [k for k in ('side', 'left', 'right') if k in forms]
    for look in looks:
        name = look.picture.name
        if name not in colored:
            colored[name] = Colored(look.picture, belongs)
        look.clear, look.skin = colored[name].usable, skin_of(colored[name])
        look.hidden_by(places)
        flank = name in ('side', 'left', 'right')
        form = name if name in forms else sides[0] if flank and sides else None
        if form is None or look.shot is not None or name == 'back':
            continue
        view = View(form, forms[form][0], forms[form][1], ROWS)
        mirror = flank and turned(*forms[form]) * look.axes[0][2] < 0
        lines, inside = cut(view, mirror)
        flat, facing = places.dot(look.axes[:2].T), look.seen(places, normals)
        size = flat.max(axis=0) - flat.min(axis=0)
        if abs(np.log(size[0] / size[1] * lines.shape[0] / lines.shape[1])) > OTHER_SHAPE:
            raise ValueError('lines: the %s view of the painted faces is %.2f times as wide as high, the drawn one %.2f; group must hold the whole head '
                             'and nothing else' % (name, size[0] / size[1], lines.shape[1] / float(lines.shape[0])))
        if lines.max() < LEAST_LINES:
            continue
        found = LinesOn(colored[name], lines, inside, flat.min(axis=0), flat.max(axis=0), look.low, look.high).bring_together()
        match[name] = round(found.match, 3)
        if found.match > LEAST_MATCH:
            look.lines = found.one_by_one(name == 'front')
            for one in found.features:
                left, right, bottom, top = one['box']
                there = (facing > 0) & (flat[:, 0] > left) & (flat[:, 0] < right) & (flat[:, 1] > bottom) & (flat[:, 1] < top)
                one['square'] = float(facing[there].mean()) if there.any() else 0.
                one['depth'] = float(np.median(places[there].dot(look.axes[2]))) if there.any() else 0.
            found.take_strokes(look.skin)
    front = [look for look in looks if look.picture.name == 'front' and look.lines is not None]
    for look in looks:
        if front and look.picture.name in ('side', 'left', 'right') and look.lines is not None:
            both = (look.seen(places, normals) > .2) & (front[0].seen(places, normals) > .2)
            look.lines.agree_with(front[0].lines, places[both].dot(look.axes[:2].T), places[both].dot(front[0].axes[:2].T))
            same_colors(look, front[0], places, normals)
    return match


def same_colors(look, front, places, normals):
    """Move the features of a side view a little until, where both views show them, they bring the colours the front view brings."""
    seen = (look.seen(places, normals) > .15) & (front.seen(places, normals) > .15)
    places, normals = places[seen], normals[seen]
    wanted, weight = front.read(places, normals)
    flat = places.dot(look.axes[:2].T)
    for one in look.lines.features:
        left, right, bottom, top = one['box']
        near = (flat[:, 0] > left) & (flat[:, 0] < right) & (flat[:, 1] > bottom) & (flat[:, 1] < top) & (weight > .1)
        if not one['match'] or near.sum() < 100:
            continue
        spots, goal, start = flat[near], np.sqrt(np.clip(wanted[near], 0, 1)), one['how']
        if goal.std(axis=0).max() < .05:
            continue

        def attempt(how):
            if np.abs(how[2:] - start[2:]).max() > STEP * look.lines.tall or np.abs(np.log(how[:2] / start[:2])).max() > .1:
                return -9.
            one['how'] = how
            x, y = look.lines.pixels(*look.lines.places(spots))
            miss = np.abs(np.sqrt(np.clip(look.picture.at(x, y), 0, 1)) - goal).sum(axis=1)
            return -float(np.minimum(miss, .6).mean())
        steps = np.linspace(-STEP, STEP, 7) * look.lines.tall
        best = max(((attempt(t), t) for t in [start + np.array([0, 0, a, b]) for a in steps for b in steps]), key=lambda found: found[0])
        for scale in (1., .5, .25):
            best = climb(attempt, best, np.array([.02, .02, .005 * look.lines.tall, .005 * look.lines.tall]) * scale)
        one['how'] = best[1]


def drawn_instead(look, rgb, part, flat):
    """Features the coloured picture hides, such as an ear under hair: their drawn lines as a darker tone of the skin."""
    hidden = [one for one in look.lines.features if not one['match'] and one['square'] > SQUARE]
    if not hidden or look.skin is None:
        return rgb, part
    lines, x, y = look.lines.form(flat)
    for one in hidden:
        left, right, bottom, top = one['box']
        inside = (x > left) & (x < right) & (y > bottom) & (y < top)
        depth = np.clip(lines[inside] / (.5 * look.lines.normals.max()), 0, 1)[:, None]
        rgb[inside], part[inside] = (look.skin * (1 - depth * np.array(LINE_TONE))) ** 2, 1.
    return rgb, part


def shown(look, rgb, flat):
    """0-1: skin everywhere, other colours on the features only.  Tips of strands and the shade under them stay out."""
    if look.skin is None:
        return np.ones(len(rgb))
    away = np.sqrt(((np.sqrt(np.clip(rgb, 0, 1)) - look.skin) ** 2).sum(axis=1))
    plain = np.clip(2 - away / PLAIN_SKIN, 0, 1)
    if look.lines is None:
        return plain
    return np.maximum(plain, np.maximum(look.lines.zone(flat), look.lines.stroke(flat)))


def climb(attempt, best, steps):
    for _ in range(12):
        before = best[0]
        for k in range(4):
            for sign in (1, -1):
                how = best[1].copy()
                how[k] += sign * steps[k]
                value = attempt(how)
                if value > best[0]:
                    best = value, how
        if best[0] <= before + 1e-5:
            break
    return best
