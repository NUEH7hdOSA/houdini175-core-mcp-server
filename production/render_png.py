"""Minimal PNG reader for the worker's own Mantra render (Python 2.7 and 3, no Houdini imports)."""
import struct
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _unfilter(data, width, height, bpp):
    stride = width * bpp
    rows, previous, offset = [], bytearray(stride), 0
    for _ in range(height):
        kind = data[offset]
        row = bytearray(data[offset + 1:offset + 1 + stride])
        offset += 1 + stride
        if len(row) != stride or kind > 4:
            raise ValueError('Invalid PNG scanline')
        for i in range(stride):
            left = row[i - bpp] if i >= bpp else 0
            up = previous[i]
            corner = previous[i - bpp] if i >= bpp else 0
            predictor = (0, left, up, (left + up) // 2, _paeth(left, up, corner))[kind]
            row[i] = (row[i] + predictor) & 255
        rows.append(row)
        previous = row
    return rows


def read_png(blob):
    """Return size, layout, mean/max of the colour channels (0..1) and the share of pixels with alpha."""
    blob = bytearray(blob)
    if bytes(blob[:8]) != SIGNATURE:
        raise ValueError('Render is not a PNG')
    offset, header, idat = 8, None, bytearray()
    while offset < len(blob):
        length = struct.unpack('>I', bytes(blob[offset:offset + 4]))[0]
        tag = bytes(blob[offset + 4:offset + 8])
        data = blob[offset + 8:offset + 8 + length]
        crc = struct.unpack('>I', bytes(blob[offset + 8 + length:offset + 12 + length]))[0]
        if zlib.crc32(bytes(blob[offset + 4:offset + 8 + length])) & 0xffffffff != crc:
            raise ValueError('Invalid PNG checksum')
        if tag == b'IHDR':
            header = struct.unpack('>IIBBBBB', bytes(data))
        elif tag == b'IDAT':
            idat += data
        elif tag == b'IEND':
            break
        offset += 12 + length
    if header is None:
        raise ValueError('PNG header missing')
    width, height, depth, colour, _, _, interlace = header
    if depth not in (8, 16) or colour not in CHANNELS or interlace:
        raise ValueError('Unsupported PNG layout')
    channels = CHANNELS[colour]
    size = depth // 8
    rows = _unfilter(bytearray(zlib.decompress(bytes(idat))), width, height, channels * size)
    colour_channels = 1 if colour in (0, 4) else 3
    scale, total, peak, covered = float(2 ** depth - 1), 0.0, 0.0, 0
    alpha = channels - 1 if colour in (4, 6) else None
    for row in rows:
        for x in range(width):
            if alpha is not None and any(row[(x * channels + alpha) * size + i] for i in range(size)):
                covered += 1
            for c in range(colour_channels):
                start = (x * channels + c) * size
                value = row[start] if size == 1 else (row[start] << 8) | row[start + 1]
                total += value
                peak = max(peak, value)
    count = width * height * colour_channels
    return {'width': width, 'height': height, 'channels': channels, 'bit_depth': depth,
            'mean': total / scale / count, 'max': peak / scale,
            'coverage': covered / float(width * height) if alpha is not None else None}
