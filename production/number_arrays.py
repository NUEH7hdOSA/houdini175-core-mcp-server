"""Number arrays as short text inside JSON: {'type', 'base64'}, little-endian.  Python 2.7 (worker) and 3 (parent)."""
import array
import base64
import sys

SIZES = {'f': 4, 'I': 4, 'H': 2, 'B': 1}   # float32, uint32, uint16, uint8


def packed(kind, values):
    out = array.array(kind, values)
    if out.itemsize != SIZES[kind]:
        raise ValueError('this Python stores %s in %d bytes' % (kind, out.itemsize))
    if sys.byteorder == 'big':
        out.byteswap()
    raw = out.tobytes() if hasattr(out, 'tobytes') else out.tostring()
    return {'type': kind, 'base64': base64.b64encode(raw).decode('ascii')}


def unpacked(value, kind):
    """The numbers of packed(); ValueError when it is anything else."""
    if not isinstance(value, dict) or set(value) != set(('type', 'base64')) or value['type'] != kind:
        raise ValueError('not a packed array of type ' + kind)
    raw, out = base64.b64decode(value['base64']), array.array(kind)
    if len(raw) % SIZES[kind]:
        raise ValueError('a packed array is cut short')
    if hasattr(out, 'frombytes'):
        out.frombytes(raw)
    else:
        out.fromstring(raw)
    if sys.byteorder == 'big':
        out.byteswap()
    return out.tolist()
