"""hair_locks fit, second step: the locks are changed one after the other until the hair covers what is drawn as hair, in all pictures at once.

Every lock is drawn alone, as a mask per picture (behind the head it does not count), so trying a change costs one lock and not the
whole hair.  A change is a shift of the tip or the middle, more or less length, or more or less width; it stays when the masks of all
pictures together agree better.  With the colour of the hair given, fringes in front of the face count too; without it only
the outline does.  Python 3 (parent), no numpy.
"""
import math

import look_mesh as lm
import picture_views as pv
from picture_compare import _thick

ROWS = 170
FIRST = .05              # first shift, as a share of the height of the hair
WIDER = 1.18
WIDTHS = .5, 2.
HOLD = .004              # price of a shift as long as the hair is high
BEND = 40.               # degrees from step to step: a change must not leave a sharper kink
LISTED = 5
MAX_ROUNDS = 6


def near(colours, tolerance):
    """A test whether a picture colour (0-255) is that of the hair, in light or shade: hue and saturation count more than brightness."""
    def flat(c):
        middle = sum(c) / 3.
        return [(v - middle) / 255. for v in c], middle / 255.
    known = [flat(c) for c in colours]

    def test(colour):
        way, light = flat(colour)
        return any(math.sqrt(sum((a - b) ** 2 for a, b in zip(way, other)) + (.35 * (light - bright)) ** 2) < tolerance for other, bright in known)
    return test


class Sheet(object):
    """One picture: what it draws as hair, and how near the head is to the viewer, on one grid."""

    def __init__(self, fit, low, high, head, test):
        """low, high: a box around the hair; head: (points, triangles) or None; test: near() or None."""
        self.view, self.name, self.fit = fit.view, fit.figure.name, fit
        corners = [fit.view.flat([(low, high)[i >> k & 1][k] for k in range(3)]) for i in range(8)]
        left, right = min([p[0] for p in corners] + [fit.x]), max([p[0] for p in corners] + [fit.x + fit.figure.width * fit.scale])
        top, bottom = max(p[1] for p in corners), min(p[1] for p in corners)
        self.step = step = max(top - bottom, 1e-9) / ROWS
        # what the picture draws just beside the hair counts as well
        self.left, self.top = left - 2 * step, top + .08 * (top - bottom)
        self.width, self.height = int((right - self.left) / step) + 3, int((self.top - bottom) / step) + 1 + int(.08 * ROWS)
        self.head = None
        solid = [0] * self.height
        if head:
            drawing = lm.Drawing(lm.Model(*head), self.view, self.left, self.top, step, self.width, self.height)
            self.head, solid = drawing.near, pv._bits(drawing.face, self.width, self.height)
        if test:
            self.base, self.drawn = [0] * self.height, []
            for r in range(self.height):
                y, row = self.top - (r + .5) * step, 0
                for c in range(self.width):
                    x = self.left + (c + .5) * step
                    colour = fit.colour(x, y) if fit.shows(x, y) else None
                    row = row << 1 | bool(colour and test(colour))
                self.drawn.append(row)
        else:
            self.base = solid
            self.drawn = fit.figure.bits(step / fit.scale, ((fit.x - self.left) / step, (self.top - fit.y) / step), self.width, self.height)

    def mask(self, points, triangles):
        """(first row, rows as whole numbers) of a lock."""
        flat = self.view.flat_all(points)
        left, top, step = self.left, self.top, self.step
        c0, c1 = max(0, int((min(p[0] for p in flat) - left) / step)), min(self.width - 1, int((max(p[0] for p in flat) - left) / step) + 1)
        r0, r1 = max(0, int((top - max(p[1] for p in flat)) / step)), min(self.height - 1, int((top - min(p[1] for p in flat)) / step) + 1)
        if c0 > c1 or r0 > r1:
            return 0, []
        wide, out = c1 - c0 + 1, []
        face, close = lm._fill(flat, triangles, left + c0 * step, top - r0 * step, step, wide, r1 - r0 + 1)
        for r in range(r1 - r0 + 1):
            row, at, behind = 0, r * wide, (r0 + r) * self.width + c0
            for c in range(wide):
                row = row << 1 | (face[at + c] >= 0 and (self.head is None or close[at + c] > self.head[behind + c]))
            out.append(row << (self.width - 1 - c1))
        return r0, out

    def score(self, rows):
        both = either = 0
        for a, b in zip(rows, self.drawn):
            both += (a & b).bit_count()
            either += (a | b).bit_count()
        return both / either if either else 1.


def _with(rows, mask):
    first, own = mask
    out = list(rows)
    for k, row in enumerate(own):
        out[first + k] |= row
    return out


def changed(lock, kind, size, spaced):
    """The lock after one change."""
    path = lock['path']
    if kind == 'width':
        return dict(lock, width=lock['width'] * size)
    if kind == 'length':
        length = [0.]
        for p, q in zip(path, path[1:]):
            length.append(length[-1] + math.dist(p, q))
        if size < 0:
            goal, kept = length[-1] + size, []
            for k, p in enumerate(path):
                if length[k] >= goal:
                    t = (goal - length[k - 1]) / max(length[k] - length[k - 1], 1e-9)
                    kept.append(tuple(a + t * (b - a) for a, b in zip(path[k - 1], p)))
                    break
                kept.append(p)
            return dict(lock, path=spaced(kept, len(path)))
        way = [a - b for a, b in zip(path[-1], path[-2])]
        far = math.sqrt(sum(v * v for v in way)) or 1.
        return dict(lock, path=spaced(list(path) + [tuple(a + size * v / far for a, v in zip(path[-1], way))], len(path)))
    where, axis = kind
    last, out = len(path) - 1., []
    for k, p in enumerate(path):
        t = k / last
        share = t * t if where == 'tip' else 4 * t * t * (1 - t) if t < .5 else 4 * t * (1 - t) * .75 + .25 * (1 - t)
        out.append(tuple(v + (share * size if n == axis else 0.) for n, v in enumerate(p)))
    return dict(lock, path=out)


def bent(path):
    """The sharpest turn of a path, in degrees."""
    ways = [[b - a for a, b in zip(p, q)] for p, q in zip(path, path[1:])]
    turns = [sum(a * b for a, b in zip(u, v)) / (math.hypot(*u) * math.hypot(*v) or 1.) for u, v in zip(ways, ways[1:])]
    return max([0.] + [math.degrees(math.acos(max(-1., min(1., t)))) for t in turns])


def run(locks, mesh_of, sheets, keep, rounds, tall, spaced, smooth):
    """(locks, [score of every sheet before], [after], rounds used).  mesh_of(lock) -> (points, triangles)."""
    locks = [lock if len(lock['path']) >= 5 else dict(lock, path=smooth(lock['path'], 6)) for lock in locks]
    masks = [[sheet.mask(*mesh) for sheet in sheets] for mesh in (mesh_of(lock) for lock in locks)]

    def whole():
        out = []
        for s, sheet in enumerate(sheets):
            rows = list(sheet.base)
            for mask in masks:
                rows = _with(rows, mask[s])
            out.append(rows)
        return out
    before = [sheet.score(rows) for sheet, rows in zip(sheets, whole())]
    kinds = [('tip', 0), ('tip', 2), ('tip', 1), 'length', ('middle', 0), ('middle', 2), 'width']
    size, used, start = FIRST * tall, 0, [lock['width'] for lock in locks]
    for turn in range(rounds):
        gained = False
        # what the locks after this one cover, once per round; what those before it cover grows on the way
        after = [[list(sheet.base) for sheet in sheets]]
        for mask in reversed(masks[1:]):
            after.append([_with(rows, m) for rows, m in zip(after[-1], mask)])
        after.reverse()
        ahead = [[0] * sheet.height for sheet in sheets]
        for n, lock in enumerate(locks):
            rest = [[a | b for a, b in zip(one, two)] for one, two in zip(ahead, after[n])]
            if lock['name'] not in keep:
                value = lambda mask: sum(sheet.score(_with(rows, m)) for sheet, rows, m in zip(sheets, rest, mask))
                now = value(masks[n])
                for kind in kinds:
                    for sign in (1, -1):
                        step = sign * size if kind != 'width' else (WIDER if sign > 0 else 1 / WIDER)
                        if kind == 'width' and not WIDTHS[0] <= lock['width'] * step / start[n] <= WIDTHS[1]:
                            continue
                        if kind == 'length' and sign < 0 and sum(math.dist(p, q) for p, q in zip(lock['path'], lock['path'][1:])) < 3 * size:
                            continue
                        new = changed(lock, kind, step, spaced)
                        if bent(new['path']) > max(BEND, bent(lock['path'])):
                            continue
                        mask = [sheet.mask(*mesh) for sheet, mesh in zip(sheets, [mesh_of(new)] * len(sheets))]
                        found = value(mask)
                        if found > now + HOLD * size / tall:
                            lock, masks[n], now, gained = new, mask, found, True
                            break
                locks[n] = lock
            ahead = [_with(rows, m) for rows, m in zip(ahead, masks[n])]
        used = turn + 1
        if not gained:
            if turn >= rounds - 1 or size < .008 * tall:
                break
        size *= .6
    return locks, before, [sheet.score(rows) for sheet, rows in zip(sheets, whole())], used


def left_over(sheet, rows):
    """The thickest places where drawn and made hair still differ: [{'view', 'only_in', 'thickness', 'at'}]."""
    out = []
    for only_in, bits in (('picture', [p & ~m for p, m in zip(sheet.drawn, rows)]), ('model', [m & ~p for p, m in zip(sheet.drawn, rows)])):
        for thickness, area, (row, column) in _thick(bits, sheet.width)[:3]:
            if thickness >= 4:
                x, y = sheet.left + (column + .5) * sheet.step, sheet.top - (row + .5) * sheet.step
                near_ = sheet.head[row * sheet.width + column] if sheet.head else 0.
                out.append({'view': sheet.name, 'only_in': only_in, 'thickness': round(thickness * sheet.step, 4), 'at': [round(v, 4) + 0. for v in sheet.view.place(x, y, near_ if near_ > -1e29 else 0.)]})
    return out
