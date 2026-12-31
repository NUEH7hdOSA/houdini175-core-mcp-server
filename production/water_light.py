"""The net of light that waves throw on the floor of clear water (caustics), as frames that repeat without a seam in space and time.

The water is a sum of waves that fit a square tile and a loop a whole number of times.  Beams of sunlight start on a fine lattice, are
refracted once at the surface (Snell, Fresnel), run to a level floor and are counted there; since everything repeats, a beam that
leaves the tile comes in on the other side.  1 is the light below still water.  That beams are followed from the sun and compared
with still water, as symplect3d does (MIT, see LICENSE-NOTICE.md), is its idea; the code here is a new one.
Limits: one refraction, a level floor, nothing in the water, no scattering.  Python 2.7 (worker) and 3 with numpy.
"""
import math
import struct
import zlib

import numpy as np

IOR, GRAVITY, CAPILLARY = 1.333, 9.81, 7.2e-5
SUN = .00465            # radius of the sun as an angle
LONGEST, SHORTEST = 2, 12       # waves per tile
BRIGHTEST = 8.          # light that white means in the pictures: light = BRIGHTEST * value ** 2
BEAMS = 4               # per pixel and side


def waves(tile, depth, strength, seconds, seed):
    """[(m, n, turns per loop, height, phase)]: m, n waves per tile along x and z; strength is the usual slope of the surface."""
    rng = np.random.RandomState(seed)
    out, total = [], 0.
    for m in range(-SHORTEST, SHORTEST + 1):
        for n in range(-SHORTEST, SHORTEST + 1):
            keep, phase, size = rng.rand(3)
            length = math.hypot(m, n)
            if not LONGEST <= length <= SHORTEST or keep > .33:
                continue
            k = 2 * math.pi * length / tile
            speed = math.sqrt((GRAVITY * k + CAPILLARY * k ** 3) * math.tanh(k * depth))
            turns = max(1, int(round(speed * seconds / (2 * math.pi))))
            height = (.5 + size) * (.675 + .325 * m / length) * length ** -2.2
            total += .5 * (height * k) ** 2
            out.append((m, n, turns, height, 2 * math.pi * phase))
    scale = strength / math.sqrt(total)
    return [(m, n, turns, height * scale, phase) for m, n, turns, height, phase in out]


def surface(listed, tile, part, count):
    """Height and slopes along x and z on count x count places at the time part (0 to 1) of the loop; row = z, column = x."""
    spectrum = np.zeros((count, count), complex)
    for m, n, turns, height, phase in listed:
        spectrum[n % count, m % count] += height * np.exp(1j * (phase - 2 * math.pi * turns * part))
    k = 2 * math.pi / tile * np.fft.fftfreq(count, 1. / count)
    height = np.fft.ifft2(spectrum).real * count * count
    along = np.fft.ifft2(spectrum * 1j * k[None, :]).real * count * count
    across = np.fft.ifft2(spectrum * 1j * k[:, None]).real * count * count
    return height, along, across


def sun(height, turn):
    """Direction to the sun: height in degrees above the water, turn in degrees from +x towards +z."""
    a, b = math.radians(height), math.radians(turn)
    return np.array([math.cos(a) * math.cos(b), math.sin(a), math.cos(a) * math.sin(b)])


class Floor(object):
    """Counts the beams of one tile."""

    def __init__(self, tile, depth, direction, size, seed=0):
        self.tile, self.depth, self.size, self.count = tile, depth, size, size * BEAMS
        rng = np.random.RandomState(seed + 1)
        shape = (self.count, self.count)
        side = np.cross(direction, [0., 1., 0.])
        side = side / np.linalg.norm(side) if np.linalg.norm(side) > 1e-6 else np.array([1., 0., 0.])
        up = np.cross(side, direction)
        r, q = SUN * np.sqrt(rng.rand(*shape)), 2 * math.pi * rng.rand(*shape)
        self.beam = [-(direction[i] + side[i] * r * np.cos(q) + up[i] * r * np.sin(q)) for i in range(3)]
        length = np.sqrt(sum(b * b for b in self.beam))
        self.beam = [b / length for b in self.beam]
        place = (np.arange(self.count) + .5) * size / self.count
        self.x, self.z = place[None, :], place[:, None]
        still = np.zeros(shape)
        self.still = self._count(still, still, still).mean()

    def _count(self, height, along, across):
        bx, by, bz = self.beam
        tall = np.sqrt(along * along + across * across + 1.)
        cos = np.maximum((bx * along - by + bz * across) / tall, 0.)
        k = 1. / IOR
        inside = np.sqrt(1. - k * k * (1. - cos * cos))
        bend = (k * cos - inside) / tall
        dx, dy, dz = k * bx - bend * along, k * by + bend, k * bz - bend * across
        s, p = (cos - IOR * inside) / (cos + IOR * inside), (IOR * cos - inside) / (IOR * cos + inside)
        light = cos * tall * (1. - .5 * (s * s + p * p))
        run = (self.depth + height) / -dy * self.size / self.tile
        x, z = self.x + dx * run, self.z + dz * run
        # every beam lights 3 x 3 pixels with soft weights
        ix, iz = np.floor(x).astype(int), np.floor(z).astype(int)
        fx, fz = x - ix, z - iz
        wx = (.5 * (1. - fx) ** 2, .75 - (fx - .5) ** 2, .5 * fx ** 2)
        wz = (.5 * (1. - fz) ** 2, .75 - (fz - .5) ** 2, .5 * fz ** 2)
        total, size = np.zeros(self.size * self.size), self.size
        for j in range(3):
            row, part = ((iz + j - 1) % size) * size, light * wz[j]
            for i in range(3):
                total += np.bincount((row + (ix + i - 1) % size).ravel(), (part * wx[i]).ravel(), size * size)
        return total.reshape(size, size)

    def light(self, height, along, across):
        return self._count(height, along, across) / self.still


def png(values):
    """An 8-bit PNG of an array (rows, columns) or (rows, columns, 3) of bytes."""
    values = np.ascontiguousarray(values, np.uint8)
    rows, columns = values.shape[:2]
    lines = np.zeros((rows, 1 + columns * (3 if values.ndim == 3 else 1)), np.uint8)
    lines[:, 1:] = values.reshape(rows, -1)

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', columns, rows, 8, 2 if values.ndim == 3 else 0, 0, 0, 0)) \
        + chunk(b'IDAT', zlib.compress(lines.tobytes(), 6)) + chunk(b'IEND', b'')


def coded(light):
    return np.rint(np.sqrt(np.clip(light / BRIGHTEST, 0., 1.)) * 255.).astype(np.uint8)


def normal_picture(along, across):
    """Tangent space normal map of the water seen from above: red +x to the right, green up in the picture (OpenGL), rows along +z."""
    tall = np.sqrt(along * along + across * across + 1.)
    n = np.stack([-along / tall, across / tall, 1. / tall], -1)
    return np.rint((n * .5 + .5) * 255.).astype(np.uint8)


def sheet_shape(frames):
    """(columns, rows) of the picture that holds all frames."""
    columns = int(math.ceil(math.sqrt(frames)))
    return columns, int(math.ceil(frames / float(columns)))


def make(spec, save, late=lambda: False):
    """Compute the loop.  save(name, bytes) takes every picture; returns the facts for the report."""
    listed = waves(spec['tile'], spec['depth'], spec['strength'], spec['seconds'], spec['seed'])
    floor = Floor(spec['tile'], spec['depth'], sun(spec['sun_height'], spec['sun_turn']), spec['size'], spec['seed'])
    frames, size = spec['frames'], spec['size']
    columns, rows = sheet_shape(frames)
    sheet = np.zeros((rows * size, columns * size), np.uint8)
    top, dark, means, past = 0., 9e9, [], 0
    for f in range(frames):
        if late():
            raise ValueError('the time ran out at frame %d of %d: use a smaller size, fewer seconds or a lower fps' % (f, frames))
        height, along, across = surface(listed, spec['tile'], f / float(frames), floor.count)
        light = floor.light(height, along, across)
        top, dark = max(top, float(light.max())), min(dark, float(light.min()))
        means.append(float(light.mean()))
        past += int((light > BRIGHTEST).sum())
        picture = coded(light)
        save('light_%03d.png' % f, png(picture))
        r, c = divmod(f, columns)
        sheet[r * size:(r + 1) * size, c * size:(c + 1) * size] = picture
        if spec['normals']:
            step = BEAMS
            save('normal_%03d.png' % f, png(normal_picture(along[step // 2::step, step // 2::step], across[step // 2::step, step // 2::step])))
    save('light_sheet.png', png(sheet))
    if not (np.isfinite(means).all() and max(abs(m - 1.) for m in means) < .02):
        raise ValueError('the light on the floor is not kept')
    return {'waves': [[m, n, turns, round(h, 9), round(p, 6)] for m, n, turns, h, p in listed], 'columns': columns, 'rows': rows,
            'brightest': round(top, 3), 'darkest': round(dark, 3), 'mean': round(float(np.mean(means)), 5), 'pixels_over_white': past}
