"""Minimal PNG reader for the worker's own Mantra render (Python 2.7 and 3, no Houdini imports)."""
import struct
import zlib

SIGNATURE = b'\x89PNG\r\n\x1a\n'
CHANNELS = {0: 1, 2: 3, 4: 2, 6: 4}


def _unfilter(data, width, height, bpp):
    stride = width * bpp
    rows, previous, offset = [], bytearray(stride), 0
    for _ in range(height):
        kind = data[offset]
        row = bytearray(data[offset + 1:offset + 1 + stride])
        offset += 1 + stride
        if len(row) != stride or kind > 4:
            raise ValueError('Invalid PNG scanline')
        if kind == 2:
            row = bytearray([(a + b) & 255 for a, b in zip(row, previous)])
        elif kind == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 255
        elif kind == 3:
            for i in range(stride):
                row[i] = (row[i] + ((row[i - bpp] if i >= bpp else 0) + previous[i]) // 2) & 255
        elif kind == 4:
            for i in range(min(bpp, stride)):          # nothing lies to the left: the one above is nearest
                row[i] = (row[i] + previous[i]) & 255
            for i in range(bpp, stride):
                a, b, c = row[i - bpp], previous[i], previous[i - bpp]
                pa, pb = abs(b - c), abs(a - c)
                pc = abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append(row)
        previous = row
    return rows


def read_png(blob, statistics=False):
    """Return size, layout, mean/max of the colour channels (0..1) and the share of pixels with alpha.

    statistics=True (8-bit RGBA only) adds has_srgb_chunk, min_alpha (0..255 as stored) and mean_rgba (0..1 as stored,
    an sRGB-encoded image is not decoded)."""
    blob = bytearray(blob)
    if bytes(blob[:8]) != SIGNATURE:
        raise ValueError('Render is not a PNG')
    offset, header, idat, tags = 8, None, bytearray(), set()
    while offset < len(blob):
        length = struct.unpack('>I', bytes(blob[offset:offset + 4]))[0]
        tag = bytes(blob[offset + 4:offset + 8])
        data = blob[offset + 8:offset + 8 + length]
        crc = struct.unpack('>I', bytes(blob[offset + 8 + length:offset + 12 + length]))[0]
        if zlib.crc32(bytes(blob[offset + 4:offset + 8 + length])) & 0xffffffff != crc:
            raise ValueError('Invalid PNG checksum')
        tags.add(tag)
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
    result = {'width': width, 'height': height, 'channels': channels, 'bit_depth': depth,
              'mean': total / scale / count, 'max': peak / scale,
              'coverage': covered / float(width * height) if alpha is not None else None}
    if statistics:
        if channels != 4 or depth != 8:
            raise ValueError('PNG statistics need 8-bit RGBA')
        result.update(has_srgb_chunk=b'sRGB' in tags, min_alpha=min(min(row[3::4]) for row in rows),
                      mean_rgba=[sum(sum(row[c::4]) for row in rows) / scale / (width * height) for c in range(4)])
    return result
