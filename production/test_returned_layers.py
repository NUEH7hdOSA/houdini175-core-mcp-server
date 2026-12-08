import unittest

from returned_layers import compare_layer


class ReturnedCornerLayers(unittest.TestCase):
    def setUp(self):
        self.mesh = (((0.,0.,0.),(1.,0.,0.),(0.,1.,0.)), ((0,1,2),))

    def test_w_and_owner_after_vertex_renumbering(self):
        coords, _ = self.mesh
        mesh = ((coords[1],coords[2],coords[0]), ((1,2,0),))
        uv = [[0.,0.,.25], [1.,0.,-.5], [0.,1.,.75]]
        result = compare_layer('uv',(uv,[[0,1,2]]),self.mesh,mesh,[1,2,0],'vertex',[[uv[2],uv[0],uv[1]]])
        self.assertEqual(result['status'],'match')
        self.assertEqual(result['explicit_w_pairs'],3)
        rows = [[uv[2][:2],uv[0],uv[1]]]
        self.assertEqual(compare_layer('uv',(uv,[[0,1,2]]),self.mesh,mesh,[1,2,0],'vertex',rows)['status'],'returned_w_missing')

    def test_attribute_values_follow_the_corner_index(self):
        ns = [[1.,0.,0.],[0.,1.,0.],[0.,0.,1.]]
        table = (ns, [[2,0,1]])
        result = compare_layer('normals',table,self.mesh,self.mesh,[0,1,2],'point',[[ns[2],ns[0],ns[1]]])
        self.assertEqual(result['status'],'match')
        result = compare_layer('normals',table,self.mesh,self.mesh,[0,1,2],'vertex',[ns])
        self.assertEqual((result['status'],result['corners_outside_tolerance']),('changed',3))

    def test_shared_point_has_one_value_in_a_point_layer(self):
        coords = ((0.,0.,0.), (1.,0.,0.), (0.,1.,0.), (0.,0.,1.))
        faces = ((0,1,2), (0,2,3))
        mesh = (coords, faces)
        refs = [[0,1,2], [3,2,4]]
        values = [[0.,0.,1.], [1.,0.,0.], [0.,1.,0.], [0.,0.,-1.], [1.,1.,0.]]
        rows = [[values[i] for i in face] for face in refs]
        for layer in ('uv', 'normals'):
            with self.subTest(layer=layer):
                args = (layer, (values,refs), mesh, mesh, range(4))
                result = compare_layer(*args, 'point', rows)
                self.assertEqual(result['status'], 'inconsistent_point_values')
                self.assertEqual(result['point_index'], 0)
                self.assertEqual(compare_layer(*args, 'vertex', rows)['status'], 'match')

    def test_distinct_coincident_points_may_have_different_values(self):
        coords = ((0.,0.,0.), (1.,0.,0.), (0.,1.,0.), (0.,0.,0.), (0.,0.,1.))
        faces = ((0,1,2), (3,2,4))
        mesh = (coords, faces)
        values = [[0.,0.,1.], [1.,0.,0.], [0.,1.,0.], [0.,0.,-1.], [1.,1.,0.]]
        rows = [[values[i] for i in face] for face in faces]
        for layer in ('uv', 'normals'):
            with self.subTest(layer=layer):
                result = compare_layer(layer, (values,faces), mesh, mesh, range(5), 'point', rows)
                self.assertEqual(result['status'], 'match')

    def test_missing_face_references_never_match(self):
        result = compare_layer('normals',([[0.,1.,0.]],[[0,None,0]]),self.mesh,self.mesh,[0,1,2],'vertex',[])
        self.assertEqual(result['status'],'missing_file_references')
