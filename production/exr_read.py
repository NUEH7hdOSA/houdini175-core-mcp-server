"""Minimal reader for the uncompressed scanline OpenEXR files the job render writes for its AOVs.

Python 2.7 and 3, no Houdini imports.  Reads the header (channels, compression, data window) and, for
uncompressed files, every pixel, returning per-channel minimum, maximum and the count of non-finite values.
"""
import math
import struct

MAGIC = b'\x76\x2f\x31\x01'
SIZES = {0: 4, 1: 2, 2: 4}
NONE = 0


def _half(bits):
    sign = -1.0 if bits & 0x8000 else 1.0
    exponent = (bits >> 10) & 0x1f
    fraction = bits & 0x3ff
    if exponent == 0:
        return sign * fraction * 2.0 ** -24
    if exponent == 31:
        return float('nan') if fraction else sign * float('inf')
    return sign * (1 + fraction / 1024.0) * 2.0 ** (exponent - 15)


def _cstring(blob, offset):
    end = blob.index(b'\x00', offset)
    return blob[offset:end].decode('ascii'), end + 1


def read_header(blob):
    if blob[:4] != MAGIC:
        raise ValueError('Not an OpenEXR file')
    version = struct.unpack('<I', blob[4:8])[0]
    if version & 0xff != 2 or version & 0x1e00:
        raise ValueError('Only single-part scanline OpenEXR files are read')
    offset, header = 8, {}
    while blob[offset:offset + 1] != b'\x00':
        name, offset = _cstring(blob, offset)
        kind, offset = _cstring(blob, offset)
        size = struct.unpack('<i', blob[offset:offset + 4])[0]
        offset += 4
        header[name] = (kind, blob[offset:offset + size])
        offset += size
    offset += 1
    channels, data = [], header['channels'][1]
    pos = 0
    while data[pos:pos + 1] != b'\x00':
        name, pos = _cstring(data, pos)
        pixel_type, _, xs, ys = struct.unpack('<iB3xii', data[pos:pos + 16])
        pos += 16
        if pixel_type not in SIZES or (xs, ys) != (1, 1):
            raise ValueError('Unsupported EXR channel layout')
        channels.append((name, pixel_type))
    # Mantra stores only the pixels the geometry covers: dataWindow sits inside the full-image displayWindow.
    x0, y0, x1, y1 = struct.unpack('<iiii', header['dataWindow'][1])
    d0, e0, d1, e1 = struct.unpack('<iiii', header['displayWindow'][1])
    if (d0, e0) != (0, 0) or not (0 <= x0 <= x1 + 1 and 0 <= y0 <= y1 + 1 and x1 <= d1 and y1 <= e1):
        raise ValueError('EXR data window lies outside its image')
    return {'channels': channels, 'compression': ord(header['compression'][1][:1]),
            'width': d1 + 1, 'height': e1 + 1, 'data_window': [x0, y0, x1, y1], 'pixels_at': offset}


def read_exr(blob):
    """Header plus, per channel, min/max over finite values and the number of non-finite values."""
    blob = bytes(blob)
    info = read_header(blob)
    if info['compression'] != NONE:
        raise ValueError('AOV images are written without compression')
    x0, y0, x1, y1 = info['data_window']
    width, height = x1 - x0 + 1, y1 - y0 + 1
    table = struct.unpack('<%dQ' % height, blob[info['pixels_at']:info['pixels_at'] + 8 * height])
    stats = dict((name, [float('inf'), float('-inf'), 0]) for name, _ in info['channels'])
    for start in table:
        y, size = struct.unpack('<ii', blob[start:start + 8])
        line = blob[start + 8:start + 8 + size]
        if not 0 <= y - y0 < height or len(line) != size:
            raise ValueError('Invalid EXR scanline')
        pos = 0
        for name, pixel_type in info['channels']:
            step = SIZES[pixel_type]
            chunk = line[pos:pos + width * step]
            pos += width * step
            if pixel_type == 1:
                values = [_half(v) for v in struct.unpack('<%dH' % width, chunk)]
            else:
                values = struct.unpack('<%d%s' % (width, 'f' if pixel_type == 2 else 'I'), chunk)
            entry = stats[name]
            for value in values:
                if math.isnan(value) or math.isinf(value):
                    entry[2] += 1
                else:
                    entry[0] = min(entry[0], value)
                    entry[1] = max(entry[1], value)
        if pos != size:
            raise ValueError('EXR scanline size does not match its channels')
    info['stats'] = dict((name, {'min': v[0] if v[2] < width * height else None,
                                 'max': v[1] if v[2] < width * height else None, 'non_finite': v[2]})
                         for name, v in stats.items())
    info['channels'] = [name for name, _ in info['channels']]
    del info['pixels_at']
    return info
