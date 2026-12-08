"""Validate one small polygon BGEO from the installed 17.5 converter before HOM sees it."""
import hashlib
import __builtin__
import io
import math
import os
import types

from obj_shape import compare
from obj_snapshot import obj_corner_snapshot

PUBLIC = r'C:\Program Files\Side Effects Software\Houdini 17.5.460\houdini\public\binary_json'
PINS = (('fpreal16', '4630d6c24350c7ba815704b31fa229aa8a98b9afcf53adce6927827f7fe3992c'),
        ('binary_json', 'c66c9d8b1bc1cc6fe7611d1b6d337684692c19a04ef82ee9f59fdae291202ea7'))
MAX_BYTES = 8192


def installed_parser():
    """Load exact source bytes in private modules, including the reader's local dependency."""
    private = {}
    imports = vars(__builtin__).copy()
    def bundled_import(name, *args, **kwargs):
        if name == 'fpreal16':
            return private[name]
        return __builtin__.__import__(name, *args, **kwargs)
    imports['__import__'] = bundled_import
    for name, digest in PINS:
        path = os.path.join(PUBLIC, name + '.py')
        with open(path, 'rb') as stream:
            source = stream.read()
        if hashlib.sha256(source).hexdigest() != digest:
            raise IOError('Installed reader differs from reference')
        module = types.ModuleType(name)
        module.__file__ = path
        module.__dict__['__builtins__'] = imports
        eval(compile(source, path, 'exec'), module.__dict__)
        private[name] = module
    return private['binary_json']


class Tree(object):
    """Collect events from the vendor reader; the accepted file is at most 8 KiB."""
    def __init__(self):
        self.stack = []
        self.root = None
        self.key = None
        self.count = 0

    def add(self, value):
        self.count += 1
        if self.count > 16384 or len(self.stack) > 64:
            raise ValueError('Document too large for this trial')
        if not self.stack:
            self.root = value
        elif isinstance(self.stack[-1], list):
            self.stack[-1].append(value)
        else:
            if self.key is None or self.key in self.stack[-1]:
                raise ValueError('Invalid map key')
            self.stack[-1][self.key] = value
            self.key = None
        return True

    def jsonKey(self, parser, key):
        self.key = key
        return True

    def jsonInt(self, parser, value):
        return self.add(value)

    jsonBool = jsonReal = jsonString = jsonInt

    def jsonNull(self, parser):
        return self.add(None)

    def begin(self, value):
        self.add(value)
        self.stack.append(value)
        return True

    def jsonBeginArray(self, parser):
        return self.begin([])

    def jsonBeginMap(self, parser):
        return self.begin({})

    def jsonEndArray(self, parser):
        self.stack.pop()
        return True

    jsonEndMap = jsonEndArray


def fields(items):
    if not isinstance(items,list) or len(items)%2:
        raise ValueError('Expected paired fields')
    result = dict(zip(items[::2],items[1::2]))
    if len(result)*2 != len(items) or any(not isinstance(k,basestring) for k in result):
        raise ValueError('Invalid field names')
    return result


def count(value, low, high):
    if type(value) not in (int,long) or not low <= value <= high:
        raise ValueError('Invalid count or index')
    return value


def geometry(tree):
    data = fields(tree)
    if data['fileversion'] != '17.5.460':
        raise ValueError('Unexpected geometry version')
    np = count(data['pointcount'],1,256)
    nf = count(data['primitivecount'],1,16)
    nc = count(data['vertexcount'],3,8*nf)
    attrs = fields(data['attributes'])['pointattributes']
    pos = [fields(body) for header,body in attrs if fields(header).get('name')=='P']
    if len(pos)!=1 or pos[0]['size']!=3 or pos[0]['storage']!='fpreal32':
        raise ValueError('Unsupported position layout')
    values = fields(pos[0]['values'])
    if values['size']!=3 or values['storage']!='fpreal32' or values['pagesize']<np or set(values)-set(('size','storage','pagesize','rawpagedata')):
        raise ValueError('Unsupported position packing')
    xyz = values['rawpagedata']
    if len(xyz)!=np*3 or any(type(v) not in (int,long,float) or math.isnan(v) or math.isinf(v) for v in xyz):
        raise ValueError('Invalid point array')
    ids = fields(fields(data['topology'])['pointref'])['indices']
    if len(ids)!=nc:
        raise ValueError('Incomplete vertex references')
    for i in ids:
        count(i,0,np-1)
    rings = []
    offset = 0
    for header,body in data['primitives']:
        record = fields(body)
        if fields(header) != {'type':'p_r'} or record['s_v'] != offset:
            raise ValueError('Unsupported polygon run')
        faces = count(record['n_p'],1,nf-len(rings))
        if set(record)==set(('s_v','n_p','n_v')):
            sizes=record['n_v']
        elif set(record)==set(('s_v','n_p','r_v')):
            runs=record['r_v']
            if len(runs)%2:
                raise ValueError('Incomplete polygon size runs')
            sizes=[]
            for width,repetitions in zip(runs[::2],runs[1::2]):
                sizes.extend([count(width,3,8)]*count(repetitions,1,faces-len(sizes)))
        else:
            raise ValueError('Unsupported polygon size encoding')
        if len(sizes)!=faces:
            raise ValueError('Invalid face count')
        for width in sizes:
            width=count(width,3,8)
            if offset+width>nc:raise ValueError('Incomplete polygon')
            rings.append(tuple(ids[offset:offset+width]))
            offset+=width
    if len(rings)!=nf or offset!=nc:
        raise ValueError('Polygon counts do not match')
    return tuple(tuple(xyz[i:i+3]) for i in range(0,len(xyz),3)),tuple(rings)


def source_shape(obj):
    # Validate the fixed diagnostic OBJ vocabulary before retaining its shared point IDs.
    obj_corner_snapshot(obj)
    points,faces=[],[]
    for line in obj.splitlines():
        tokens=line.partition('#')[0].split()
        if not tokens:continue
        if tokens[0]=='v':points.append(tuple(map(float,tokens[1:])))
        elif tokens[0]=='f':
            indices=[int(t.split('/')[0]) for t in tokens[1:]]
            faces.append(tuple(i-1 if i>0 else len(points)+i for i in reversed(indices)))
    return tuple(points),tuple(faces)


def inspect_output(payload, obj):
    receipt={'bytes':len(payload),'consumed':0,'state':'invalid_header_or_length'}
    if not 5<len(payload)<=MAX_BYTES or not payload.startswith(b'\x7fNSJb'):
        return receipt
    try:
        reader=installed_parser()
    except (ImportError,IOError,OSError):
        receipt['state']='parser_unavailable'
        return receipt
    class Handler(Tree,reader.Handle):
        pass
    tree=Handler()
    stream=io.BytesIO(payload)
    parser=reader.Parser()
    try:
        ok=parser.parse(stream,tree)
    except (ValueError, TypeError, IndexError, KeyError, OverflowError, RuntimeError):
        ok=False
    receipt['consumed']=stream.tell()
    if not ok or parser.Errors or tree.stack:
        receipt['state']='incomplete_or_invalid_document'
    elif stream.tell()!=len(payload):
        receipt['state']='trailing_bytes'
    else:
        try:
            shape=geometry(tree.root)
        except (ValueError,TypeError,KeyError,IndexError,OverflowError):
            receipt['state']='unsupported_geometry'
            return receipt
        try:
            matched=compare(source_shape(obj),shape)
        except (ValueError,TypeError,IndexError,OverflowError):
            receipt['state']='source_geometry_unverified'
            return receipt
        receipt.update(state='verified_polygon_document',points=matched['points'],
                       polygons=matched['polygons'],corners=matched['corners'],
                       max_position_error=matched['max_position_error'])
    return receipt
