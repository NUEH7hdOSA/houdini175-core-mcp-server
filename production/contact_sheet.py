"""Turntable views of the job render and their contact sheet (Python 2.7 and 3, no Houdini imports).

The worker renders each view to turntable/view_NN.png and tiles them into contact_sheet.png with
make_sheet(); the parent decodes the same files again and checks every tile against its view.
"""
import hashlib
import math
import struct
import zlib

from render_png import CHANNELS, SIGNATURE, _unfilter

FOLDER = 'turntable'
SHEET = 'contact_sheet.png'
MAX_VIEWS = 12
MAX_PIXELS = 12 * 320 * 240
MAX_BYTES = 8000000


def view_name(index):
    return 'view_%02d.png' % index


def orbit(camera, views):
    """[(position, look_at)] for views evenly spaced around look_at, keeping the camera's height and distance."""
    look = camera['look_at']
    dx, dz = camera['position'][0] - look[0], camera['position'][2] - look[2]
    radius = math.sqrt(dx * dx + dz * dz)
    if radius < 1e-6:
        raise ValueError('A turntable needs the camera away from the look_at point horizontally')
    start = math.atan2(dx, dz)
    result = []
    for i in range(views):
        angle = start + 2 * math.pi * i / views
        position = [look[0] + radius * math.sin(angle), camera['position'][1], look[2] + radius * math.cos(angle)]
        result.append(([round(v, 6) for v in position], list(look)))
    return result


def _chunks(blob):
    blob = bytearray(blob)
    if bytes(blob[:8]) != SIGNATURE:
        raise ValueError('Not a PNG')
    offset, header, idat = 8, None, bytearray()
    while offset < len(blob):
        length = struct.unpack('>I', bytes(blob[offset:offset + 4]))[0]
        tag = bytes(blob[offset + 4:offset + 8])
        data = blob[offset + 8:offset + 8 + length]
        if tag == b'IHDR':
            header = struct.unpack('>IIBBBBB', bytes(data))
        elif tag == b'IDAT':
            idat += data
        elif tag == b'IEND':
            break
        offset += 12 + length
    if header is None:
        raise ValueError('PNG header missing')
    return header, idat


def decode_rgba(blob):
    """(width, height, [bytearray row of 8-bit RGBA]) of an 8-bit RGB or RGBA PNG."""
    header, idat = _chunks(blob)
    width, height, depth, colour, _, _, interlace = header
    if depth != 8 or colour not in (2, 6) or interlace:
        raise ValueError('Turntable views must be 8-bit RGB or RGBA PNGs')
    channels = CHANNELS[colour]
    rows = _unfilter(bytearray(zlib.decompress(bytes(idat))), width, height, channels)
    if channels == 3:
        rows = [bytearray(b''.join(bytes(row[x * 3:x * 3 + 3]) + b'\xff' for x in range(width))) for row in rows]
    return width, height, rows


def grid(views):
    columns = int(math.ceil(math.sqrt(views)))
    return columns, int(math.ceil(views / float(columns)))


def encode_rgba(width, height, rows):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    raw = b''.join(b'\x00' + bytes(row) for row in rows)
    header = struct.pack('>IIBBBBB', width, height, 8, 6, 0, 0, 0)
    return SIGNATURE + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b'')


def make_sheet(blobs):
    """Tile decoded views left to right, top to bottom, on opaque black."""
    decoded = [decode_rgba(blob) for blob in blobs]
    width, height = decoded[0][0], decoded[0][1]
    if any((w, h) != (width, height) for w, h, _ in decoded):
        raise ValueError('Turntable views differ in size')
    columns, lines = grid(len(decoded))
    rows = [bytearray(b'\x00\x00\x00\xff' * (width * columns)) for _ in range(height * lines)]
    for index, (_, _, view) in enumerate(decoded):
        left, top = (index % columns) * width * 4, (index // columns) * height
        for y in range(height):
            rows[top + y][left:left + width * 4] = view[y]
    return encode_rgba(width * columns, height * lines, rows)


def sha256(blob):
    return hashlib.sha256(blob).hexdigest()


def check_sheet(sheet, blobs):
    """Parent: every tile of the sheet equals its decoded view; returns the sheet layout."""
    width, height, rows = decode_rgba(sheet)
    expected = make_sheet(blobs)
    if decode_rgba(expected)[2] != rows:
        raise ValueError('Contact sheet tiles differ from the turntable views')
    columns, lines = grid(len(blobs))
    return {'width': width, 'height': height, 'columns': columns, 'rows': lines}
