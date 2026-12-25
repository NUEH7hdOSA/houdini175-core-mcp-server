import copy
import json
import struct
import unittest

from glb_proof import compare, decode


def mesh(indices=(0,2,1,0,3,2)):
    points = ((0.,0.,0.),(1.,0.,0.),(1.,1.,0.),(0.,1.,0.))
    uv = [(p[0],p[1]) for p in points]
    normals = [(0.,0.,-1.)] * 4
    face = [[p,t,n] for p,t,n in zip(points,uv,normals)]
    blob = b''.join(struct.pack('<3f',*p) for p in points)
    blob += b''.join(struct.pack('<2f',*t) for t in uv)
    blob += b''.join(struct.pack('<3f',*n) for n in normals)
    blob += struct.pack('<6H',*indices)
    views = [{'buffer':0,'byteOffset':off,'byteLength':length} for off,length in ((0,48),(48,32),(80,48),(128,12))]
    acc = [{'bufferView':i,'type':kind,'count':n,'componentType':ct} for i,(kind,n,ct) in
           enumerate((('VEC3',4,5126),('VEC2',4,5126),('VEC3',4,5126),('SCALAR',6,5123)))]
    doc = {'asset':{'version':'2.0'},'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'mesh':0}],
           'meshes':[{'primitives':[{'attributes':{'POSITION':0,'TEXCOORD_0':1,'NORMAL':2},'indices':3}]}],
           'buffers':[{'byteLength':len(blob)}],'bufferViews':views,'accessors':acc}
    acc[0].update(min=[0,0,0], max=[1,1,0])
    return [face],doc,blob


def encoded(doc,blob):
    meta = json.dumps(doc).encode()
    meta += b' ' * ((-len(meta))%4)
    return struct.pack('<4sIII4s',b'glTF',2,28+len(meta)+len(blob),len(meta),b'JSON') + meta + struct.pack('<I4s',len(blob),b'BIN\0') + blob


class GlbGeometry(unittest.TestCase):
    def test_both_quad_diagonals_and_order(self):
        for ids in ((0,2,1,0,3,2),(1,3,2,3,1,0)):
            faces,doc,blob=mesh(ids)
            result=compare(faces,*decode(encoded(doc,blob)))
            self.assertEqual((result['triangles'],result['source_uv_corners'],result['source_normal_corners']),(2,4,4))

    def test_changed_winding_and_retained_uv_seam(self):
        faces,doc,blob=mesh((0,1,2,0,3,2))
        with self.assertRaises(ValueError):
            compare(faces,*decode(encoded(doc,blob)))
        for attr,value in ((0,(0.25,0,0)),(1,(0.5,0.75)),(2,(0,0,1))):
            faces,doc,blob=mesh()
            faces[0][1][attr]=value
            with self.assertRaises(ValueError):
                compare(faces,*decode(encoded(doc,blob)))

    def test_ngon_cap_fan_from_any_root(self):
        points = [(float(i), float(i * i % 5), 0.) for i in range(5)]
        face = [[p, None, None] for p in points]
        blob = b''.join(struct.pack('<3f', *p) for p in points)
        for root in range(5):
            ids = [k for i in range(1, 4) for k in (root, (root+i+1) % 5, (root+i) % 5)]
            data = blob + struct.pack('<9H', *ids) + b'\0\0'
            doc = {'asset':{'version':'2.0'},'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'mesh':0}],
                   'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1}]}],
                   'buffers':[{'byteLength':len(data)}],
                   'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':60},{'buffer':0,'byteOffset':60,'byteLength':18}],
                   'accessors':[{'bufferView':0,'type':'VEC3','count':5,'componentType':5126,
                                 'min':[0,0,0],'max':[4,4,0]},
                                {'bufferView':1,'type':'SCALAR','count':9,'componentType':5123}]}
            self.assertEqual(compare(copy.deepcopy([face]), *decode(encoded(doc, data)))['triangles'], 3)
        # Strip (non-fan) triangulation as written by the 17.5 glTF driver for tube caps.
        for ids, ok in (((0,4,1, 1,4,3, 1,3,2), True), ((0,4,1, 1,4,3, 0,4,1), False)):
            data = blob + struct.pack('<9H', *ids) + b'\0\0'
            doc['buffers'][0]['byteLength'] = len(data)
            if ok:
                self.assertEqual(compare(copy.deepcopy([face]), *decode(encoded(doc, data)))['triangles'], 3)
            else:
                with self.assertRaises(ValueError):
                    compare(copy.deepcopy([face]), *decode(encoded(doc, data)))

    def test_vertex_colors_are_compared(self):
        faces, doc, blob = mesh()
        colors = [(.2, .3, .4)] * 4
        doc['bufferViews'].append({'buffer': 0, 'byteOffset': len(blob), 'byteLength': 48})
        doc['accessors'].append({'bufferView': 4, 'type': 'VEC3', 'count': 4, 'componentType': 5126})
        doc['meshes'][0]['primitives'][0]['attributes']['COLOR_0'] = 4
        blob += b''.join(struct.pack('<3f', *c) for c in colors)
        doc['buffers'][0]['byteLength'] = len(blob)
        for corner in faces[0]:
            corner.append(list(struct.unpack('<3f', struct.pack('<3f', .2, .3, .4))))
        result = compare(copy.deepcopy(faces), *decode(encoded(doc, blob)))
        self.assertEqual(result['source_color_corners'], 4)
        faces[0][2][3] = [.9, .3, .4]
        with self.assertRaises(ValueError):
            compare(faces, *decode(encoded(doc, blob)))

    def test_duplicated_triangle_and_extra_node(self):
        faces,doc,blob=mesh((0,2,1,0,2,1))
        with self.assertRaises(ValueError):
            compare(faces,*decode(encoded(doc,blob)))
        doc['nodes'].append({'mesh':0})
        with self.assertRaises(ValueError):
            decode(encoded(doc,blob))

    def test_generated_normals_must_be_unit_when_present(self):
        faces, doc, blob = mesh()
        for corner in faces[0]:
            corner[2] = None
        for normal in ((0., 0., 0.), (0., 0., -2.)):
            corrupt = bytearray(blob)
            struct.pack_into('<3f', corrupt, 80, *normal)
            with self.subTest(normal=normal), self.assertRaisesRegex(ValueError, 'non-unit NORMAL'):
                decode(encoded(doc, corrupt))

        unit = bytearray(blob)
        struct.pack_into('<3f', unit, 80, 0.6, 0., -0.8)
        self.assertTrue(compare(faces, *decode(encoded(doc, unit)))['verified'])

        del doc['meshes'][0]['primitives'][0]['attributes']['NORMAL']
        self.assertTrue(compare(faces, *decode(encoded(doc, blob)))['verified'])

    def test_container_and_ranges(self):
        faces,doc,blob=mesh()
        for change in ('uri','range','xform','external_image','nan','index'):
            case=copy.deepcopy(doc)
            data=bytearray(blob)
            if change=='uri':case['buffers'][0]['uri']='elsewhere.bin'
            if change=='range':case['accessors'][2]['count']=10000
            if change=='xform':case['nodes'][0]['translation']=[1,0,0]
            if change=='external_image':case['images']=[{'uri':'external.png'}]
            if change=='nan':struct.pack_into('<f',data,0,float('nan'))
            if change=='index':struct.pack_into('<H',data,128,999)
            with self.subTest(change=change), self.assertRaises(ValueError):
                decode(encoded(case,data))

    def test_position_min_and_max_match_binary_values(self):
        faces, doc, blob = mesh()
        for key, value in (('min', [-1,0,0]), ('max', [1,1,1]), ('min', [0,0]),
                           ('min', [False,0,0]), ('max', [1e100,1,0])):
            case = copy.deepcopy(doc)
            case['accessors'][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                decode(encoded(case, blob))
        for missing in ('min','max'):
            case = copy.deepcopy(doc)
            del case['accessors'][0][missing]
            with self.assertRaises(ValueError):
                decode(encoded(case, blob))

    def test_bounds_use_float32_and_include_optional_metadata(self):
        faces, doc, blob = mesh()
        # This tiny change has the same binary32 representation as 1.0.
        doc['accessors'][0]['max'][0] = 1.00000001
        doc['accessors'][1]['min'] = [0,0]
        doc['accessors'][2]['max'] = [0,0,-1]
        doc['accessors'][3].update(min=[0], max=[3])
        self.assertTrue(compare(faces, *decode(encoded(doc, blob)))['verified'])
        for index, key, value in ((0,'max',[1.00000012,1,0]), (1,'min',[-1,0]),
                                  (2,'max',[0,0,1]), (3,'max',[4])):
            case = copy.deepcopy(doc)
            case['accessors'][index][key] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                decode(encoded(case, blob))

    def test_materialless_delivery(self):
        faces, doc, blob = mesh()
        for attached, defined in ((True,True),(True,False),(False,True)):
            case = copy.deepcopy(doc)
            if attached:
                case['meshes'][0]['primitives'][0]['material'] = 0
            if defined:
                case['materials'] = [{'alphaMode':'BLEND','pbrMetallicRoughness':{'baseColorFactor':[1,1,1,0]}}]
            with self.subTest(attached=attached, defined=defined), self.assertRaises(ValueError):
                decode(encoded(case, blob))

    def test_accessor_offsets_and_stride_are_aligned(self):
        faces, original, blob = mesh()
        original_view = original['bufferViews'][0]
        position = blob[:48]
        for placement in ('relative', 'absolute', 'stride', 'stride_limit'):
            with self.subTest(placement=placement):
                doc = copy.deepcopy(original)
                view = doc['bufferViews'][0]
                if placement == 'relative':
                    doc['accessors'][0]['byteOffset'] = 1
                    data = blob + b'\0' + position + b'\0' * 3
                    view.update(byteOffset=len(blob), byteLength=49)
                elif placement == 'absolute':
                    data = blob + b'\0' + position + b'\0' * 3
                    view.update(byteOffset=len(blob) + 1, byteLength=48)
                else:
                    stride = 13 if placement == 'stride' else 256
                    packed = b''.join(position[i:i+12] + b'\0' * (stride-12) for i in range(0,48,12))
                    data = blob + packed
                    view.update(byteOffset=len(blob), byteLength=len(packed), byteStride=stride)
                doc['buffers'][0]['byteLength'] = len(data)
                with self.assertRaisesRegex(ValueError, 'alignment|stride'):
                    decode(encoded(doc, data))
        self.assertEqual(original_view['byteLength'], 48)

    def test_indices_must_be_tightly_packed(self):
        faces, doc, blob = mesh()
        indices = b''.join(blob[i:i+2] + b'\0' * 2 for i in range(128,140,2))
        data = blob[:128] + indices
        doc['bufferViews'][3].update(byteLength=len(indices), byteStride=4)
        doc['buffers'][0]['byteLength'] = len(data)
        with self.assertRaisesRegex(ValueError, 'index stride'):
            decode(encoded(doc, data))

    def test_shared_vertex_view_requires_explicit_stride(self):
        faces, doc, blob = mesh()
        doc['bufferViews'][0]['byteLength'] = 80
        doc['accessors'][1].update(bufferView=0, byteOffset=48)
        with self.assertRaisesRegex(ValueError, 'shared vertex view'):
            decode(encoded(doc, blob))

    def test_index_and_vertex_accessors_use_separate_views(self):
        faces, doc, blob = mesh()
        doc['bufferViews'][0]['byteLength'] = len(blob)
        doc['accessors'][3].update(bufferView=0, byteOffset=128)
        with self.assertRaisesRegex(ValueError, 'mixed index and vertex view'):
            decode(encoded(doc, blob))

    def test_accepts_valid_interleaved_vertices(self):
        faces, doc, blob = mesh()
        packed = b''.join(blob[12*i:12*(i+1)] + blob[48+8*i:48+8*(i+1)] for i in range(4))
        doc['bufferViews'][0].update(byteLength=len(packed), byteStride=20)
        doc['accessors'][1].update(bufferView=0, byteOffset=12)
        data = packed + blob[80:]
        self.assertTrue(compare(faces, *decode(encoded(doc, data)))['verified'])


class UnitNormalTests(unittest.TestCase):
    """The GLB reference keeps the direction of N: the glTF ROP writes unit normals (PolyReduce leaves N at 0.7-2.1)."""

    def test_reference_normals_are_unit_length(self):
        from native_glb import unit_normal
        self.assertEqual(unit_normal([0., 2., 0.]), [0., 1., 0.])
        self.assertAlmostEqual(sum(c * c for c in unit_normal([0.3, 0.4, 0.5])), 1.0, places=12)
        self.assertIsNone(unit_normal(None))
        self.assertEqual(unit_normal([0., 0., 0.]), [0., 0., 0.])
