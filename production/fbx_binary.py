"""Read a binary FBX (version 7.x) into the same {'objects', 'children'} layout fbx_ascii.parse gives, so
fbx_ascii.meshes and fbx_ascii.bones read both. Plain Python 2.7 and 3, no Houdini.

Only the node tree is decoded: each node is {'name', 'props', 'nodes'}; arrays (f, d, i, l, b) are unpacked, zlib
compressed ones too. Objects are the Model, Geometry and Deformer nodes under Objects; children come from the "OO"
connections, as in the ASCII reader.
"""
import struct
import zlib

MAGIC = b'Kaydara FBX Binary  \x00'
ARRAY = {b'f': ('f', 4), b'd': ('d', 8), b'i': ('i', 4), b'l': ('q', 8), b'b': ('?', 1)}
SCALAR = {b'Y': ('<h', 2), b'C': ('<?', 1), b'I': ('<i', 4), b'F': ('<f', 4), b'D': ('<d', 8), b'L': ('<q', 8)}
MAX_ARRAY = 64 * 1024 * 1024


def is_binary(data):
    return bytes(data[:len(MAGIC)]) == MAGIC


def _props(data, pos, count):
    out = []
    for _ in range(count):
        code = data[pos:pos + 1]
        pos += 1
        if code in SCALAR:
            fmt, size = SCALAR[code]
            out.append(struct.unpack_from(fmt, data, pos)[0])
            pos += size
        elif code in ARRAY:
            length, encoding, compressed = struct.unpack_from('<III', data, pos)
            pos += 12
            raw = bytes(data[pos:pos + compressed])
            pos += compressed
            if encoding == 1:
                raw = zlib.decompress(raw)
            elif encoding != 0:
                raise ValueError('FBX array with unknown encoding %d' % encoding)
            fmt, size = ARRAY[code]
            if length * size != len(raw) or length * size > MAX_ARRAY:
                raise ValueError('FBX array does not match its length')
            out.append(list(struct.unpack('<%d%s' % (length, fmt), raw)))
        elif code in (b'S', b'R'):
            length = struct.unpack_from('<I', data, pos)[0]
            pos += 4
            raw = bytes(data[pos:pos + length])
            pos += length
            out.append(raw.decode('utf-8', 'replace') if code == b'S' else raw)
        else:
            raise ValueError('FBX property of unknown type %r' % code)
    return out, pos


def _node(data, pos, wide):
    head = '<QQQB' if wide else '<IIIB'
    end, count, _, length = struct.unpack_from(head, data, pos)
    pos += struct.calcsize(head)
    if end == 0:
        return None, pos
    if end > len(data) or end <= pos:
        raise ValueError('FBX node record lies outside the file')
    name = bytes(data[pos:pos + length]).decode('ascii', 'replace')
    pos += length
    props, pos = _props(data, pos, count)
    nodes = []
    while pos < end:
        child, pos = _node(data, pos, wide)
        if child is None:
            break
        nodes.append(child)
    return {'name': name, 'props': props, 'nodes': nodes}, end


def tree(data):
    """Top-level nodes of a binary FBX."""
    if not is_binary(data) or len(data) < 27:
        raise ValueError('not a binary FBX')
    version = struct.unpack_from('<I', data, 23)[0]
    wide = version >= 7500
    pos, nodes = 27, []
    while pos < len(data):
        node, pos = _node(data, pos, wide)
        if node is None:
            break
        nodes.append(node)
    return nodes, version


def child(node, name):
    for item in node['nodes']:
        if item['name'] == name:
            return item
    return None


def _label(text):
    """"b0\\x00\\x01Model" -> "b0"."""
    return text.split('\x00\x01', 1)[0]


def parse(data):
    """{'objects': {id: (kind, name, type, node)}, 'children': {parent id: [child ids]}} like fbx_ascii.parse."""
    nodes, _ = tree(data)
    top = dict((n['name'], n) for n in nodes)
    objects, children = {}, {}
    for item in (top.get('Objects') or {'nodes': []})['nodes']:
        if item['name'] in ('Model', 'Geometry', 'Deformer') and len(item['props']) >= 3:
            objects[str(item['props'][0])] = (item['name'], _label(item['props'][1]), item['props'][2], item)
    for item in (top.get('Connections') or {'nodes': []})['nodes']:
        if item['name'] == 'C' and item['props'] and item['props'][0] == 'OO':
            children.setdefault(str(item['props'][2]), []).append(str(item['props'][1]))
    return {'objects': objects, 'children': children}


def array(node, key):
    """Numbers of the child array `key` of an object node ([] when absent)."""
    item = child(node, key)
    if item is None or not item['props']:
        return []
    value = item['props'][0]
    return [float(v) for v in value] if isinstance(value, list) else [float(value)]
