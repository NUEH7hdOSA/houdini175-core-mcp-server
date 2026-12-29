import sys
import types
import unittest
from unittest import mock

import assembly_glb
import character_rig as cr
import compare_skinned as cs
import glb_io
from assembly_fbx import validate_export
from input_errors import InputError

RED = [1., 0., 0., 1., 0., 1., 0., .5, 0., 0., 1., 1.]


def scene(colors=RED, second=False):
    mesh = {'name': 'a', 'world': None, 'skinned': False, 'positions': [0., 0., 0., 1., 0., 0., 0., 1., 0.], 'normals': [0., 0., 1.] * 3, 'uvs': None,
            'colors': colors, 'indices': [0, 1, 2], 'targets': []}
    return glb_io.write_glb({'joints': [], 'meshes': [mesh] + ([dict(mesh, name='b', colors=None)] if second else []), 'materials': [], 'images': []})


class Attribute(object):
    def __init__(self, width):
        self.width = width

    def size(self):
        return self.width

    def dataType(self):
        return 'float'


class Vertex(object):
    def __init__(self, point, corner):
        self.p, self.c = point, corner

    def point(self):
        return self

    def number(self):
        return self.p

    def linearNumber(self):
        return self.c


class Prim(object):
    def __init__(self, vertices):
        self.v = vertices

    def type(self):
        return 'poly'

    def isClosed(self):
        return True

    def vertices(self):
        return self.v


class Geo(object):
    """Two triangles over four points; attributes {name: (owner, width, values)}."""

    def __init__(self, **attributes):
        self.a = dict(attributes, P=('point', 3, [0., 0., 0., 1., 0., 0., 1., 1., 0., 0., 1., 0.]))

    def prims(self):
        return [Prim([Vertex(p, c) for p, c in ((0, 0), (1, 1), (2, 2))]), Prim([Vertex(p, c) for p, c in ((0, 3), (2, 4), (3, 5))])]

    def _find(self, owner, name):
        return Attribute(self.a[name][1]) if name in self.a and self.a[name][0] == owner else None

    def findVertexAttrib(self, name):
        return self._find('vertex', name)

    def findPointAttrib(self, name):
        return self._find('point', name)

    def vertexFloatAttribValues(self, name):
        return self.a[name][2]

    pointFloatAttribValues = vertexFloatAttribValues


class VertexColors(unittest.TestCase):
    def setUp(self):
        hou = types.SimpleNamespace(primType=types.SimpleNamespace(Polygon='poly'), attribData=types.SimpleNamespace(Float='float', String='string'))
        patch = mock.patch.dict(sys.modules, hou=hou)
        patch.start()
        self.addCleanup(patch.stop)

    def export(self, geo, colors=True):
        mesh, info = assembly_glb.mesh_data(geo, 'm', None, [], None, None, colors)
        read = glb_io.read_glb(glb_io.write_glb({'joints': [], 'meshes': [mesh], 'materials': [], 'images': []}))['meshes']['m']
        info['world'] = None
        return read, assembly_glb.compare(read, mesh, info)

    def test_written_and_read_by_both_readers(self):
        read = glb_io.read_glb(scene())['meshes']['a']['COLOR_0']
        self.assertEqual(read, RED)
        self.assertEqual(cs.read_skinned(scene())['meshes']['a']['colours'], RED)
        self.assertNotIn('colours', cs.read_skinned(scene(None))['meshes']['a'])
        with self.assertRaisesRegex(ValueError, '4 colour values'):
            scene(RED[:9])

    def test_three_values_become_four(self):
        self.assertEqual(glb_io.rgba([.1, .2, .3, .4, .5, .6], 2), [.1, .2, .3, 1., .4, .5, .6, 1.])
        with self.assertRaises(ValueError):
            glb_io.rgba([1.] * 5, 2)

    def test_point_colours_of_a_houdini_mesh(self):
        geo = Geo(Cd=('point', 3, [1., 0., 0., 0., 1., 0., 0., 0., 1., 2., -1., .5]), Alpha=('point', 1, [1., .5, 1., 1.]))
        read, report = self.export(geo)
        self.assertTrue(report['vertex_colors'])
        self.assertEqual(sorted(tuple(read['COLOR_0'][k:k + 4]) for k in range(0, 16, 4)),
                         [(0., 0., 1., 1.), (0., 1., 0., .5), (1., 0., 0., 1.), (1., 0., .5, 1.)])     # kept inside 0 to 1

    def test_vertex_colours_split_points_and_stay_with_their_corner(self):
        tint = [c for face in ((1., 0., 0.), (0., 0., 1.)) for _ in range(3) for c in face]
        read, _ = self.export(Geo(Cd=('vertex', 3, tint)))
        self.assertEqual(len(read['POSITION']) // 3, 6)
        for k, want in ((0, [1., 0., 0., 1.]), (3, [0., 0., 1., 1.])):
            for i in read['indices'][k:k + 3]:
                self.assertEqual(read['COLOR_0'][4 * i:4 * i + 4], want)

    def test_not_asked_for_is_said(self):
        read, report = self.export(Geo(Cd=('point', 3, [1.] * 12)), False)
        self.assertNotIn('COLOR_0', read)
        self.assertIn('vertex_colors true', report['vertex_colors_left_out'])
        self.assertNotIn('vertex_colors_left_out', self.export(Geo(), False)[1])

    def test_joining_parts_keeps_colours_and_whitens_the_rest(self):
        data = scene(second=True)
        part = {'name': 'p', 'source': {}, 'meshes': None, 'material': None}
        with mock.patch('measurement_report._file_bytes', return_value=(data, 'x')):
            read, _ = cr._read_part(part, 'parts[0]', cr.Images(), None, None)
        self.assertEqual(read['colours'], RED + [1.] * 12)

    def test_the_request(self):
        self.assertTrue(validate_export({'format': 'glb', 'vertex_colors': True}, ['a'], None, [], [])['vertex_colors'])
        self.assertNotIn('vertex_colors', validate_export({'format': 'glb'}, ['a'], None, [], []))
        for value in ({'format': 'fbx', 'vertex_colors': True}, {'format': 'glb', 'vertex_colors': 1}):
            with self.assertRaises(InputError):
                validate_export(value, ['a'], None, [], [])


if __name__ == '__main__':
    unittest.main()
