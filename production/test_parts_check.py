import hashlib
import os
import shutil
import struct
import tempfile
import unittest

import parts_check as pc
import section_loft
from schema import validate_sop_request

CUBE = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
SIDES = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def cube(at=0., size=1., faces=SIDES):
    return [tuple(at + size * c for c in p) for p in CUBE], list(faces)


def obj(*shapes, **more):
    lines, first = [], 1
    for k, (points, faces) in enumerate(shapes):
        if more.get('groups'):
            lines.append('g ' + more['groups'][k])
        lines += ['v %r %r %r' % p for p in points] + ['f ' + ' '.join(str(first + i) for i in f) for f in faces]
        first += len(points)
    return '\n'.join(lines).encode()


def grid(n):
    return [(x / 10., 0., z / 10.) for x in range(n) for z in range(n)], [(x * n + z, x * n + z + 1, x * n + n + z + 1, x * n + n + z) for x in range(n - 1) for z in range(n - 1)]


class PartsCheck(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.folder, self.runs = os.path.join(self.root, 'import'), os.path.join(self.root, 'runs')
        os.mkdir(self.folder)
        os.mkdir(self.runs)

    def write(self, name, data):
        with open(os.path.join(self.folder, name), 'wb') as out:
            out.write(data)

    def check(self, *names, **more):
        args = dict(more, parts=[{'file': n} for n in names]) if names else more
        return pc.run(args, self.runs, self.folder)

    def problems(self, reply, n=0):
        return [p['problem'] for p in reply['parts'][n].get('problems', [])]

    def test_good_and_inside_out(self):
        self.write('good.obj', obj(cube()))
        self.write('bad.obj', obj(cube(faces=[f[::-1] for f in SIDES])))
        reply = self.check('good.obj', 'bad.obj', requests=True)
        self.assertEqual(reply['with_problems'], ['bad'])
        self.assertEqual((reply['parts'][0]['points'], reply['parts'][0]['quads'], reply['parts'][0]['closed']), (8, 6, True))
        self.assertEqual(reply['parts'][1]['problems'], [{'problem': 'inside_out', 'shells': 1, 'whole_file': True, 'certain': True}])
        self.assertEqual(reply['jobs'][0]['reversed'], ['bad'])
        self.assertIn('bad_r', [n['id'] for n in reply['jobs'][0]['request']['nodes']])
        self.assertEqual(validate_sop_request(reply['jobs'][0]['request'])[0]['projected_points'], 16)

    def test_the_inner_wall_of_a_hollow_part_is_right(self):
        inner = cube(.2, .6, [f[::-1] for f in SIDES])
        self.write('hollow.obj', obj(cube(), inner))
        self.write('two.obj', obj(cube(), cube(3., 1., [f[::-1] for f in SIDES])))
        self.write('shell_out.obj', obj(cube(0, 1, [f[::-1] for f in SIDES]), cube(.2, .6)))
        reply = self.check('hollow.obj', 'two.obj', 'shell_out.obj')
        self.assertNotIn('problems', reply['parts'][0])
        self.assertEqual(reply['parts'][1]['problems'][0]['whole_file'], False)
        self.assertEqual(self.problems(reply, 2), ['inside_out'])

    def test_open_parts_and_single_turned_faces(self):
        self.write('sheet.obj', obj(grid(5)))
        self.write('box_open.obj', obj(cube(faces=SIDES[:5])))
        self.write('box_open_in.obj', obj(cube(faces=[f[::-1] for f in SIDES[:5]])))
        self.write('one_turned.obj', obj(cube(faces=[SIDES[0][::-1]] + SIDES[1:])))
        reply = self.check('sheet.obj', 'box_open.obj', 'box_open_in.obj', 'one_turned.obj')
        self.assertEqual([self.problems(reply, n) for n in range(4)], [[], [], ['inside_out'], ['faces_turned_against_neighbours']])
        self.assertFalse(reply['parts'][2]['problems'][0]['certain'])
        self.assertNotIn('reversed', reply['jobs'][0])      # not certain: named, but not turned by itself

    def test_all_problems_of_all_files_come_together(self):
        self.write('Hat.obj', obj(cube()))
        self.write('broken.obj', b'v 1 2\nf 1 2 3\n')
        self.write('copy.obj', obj(cube()))
        self.write('scene.fbx', b'x')
        reply = pc.run({'parts': [{'file': 'hat.OBJ'}, {'file': 'broken.obj'}, {'file': 'Hat.obj'}, {'file': 'copy.obj'}, {'file': 'scene.fbx'},
                                  {'file': 'Hat.obj', 'sha256': 'a' * 64, 'name': 'old'}, {'job': 'b' * 32, 'sha256': 'c' * 64}]}, self.runs, self.folder)
        found = [self.problems(reply, n) for n in range(7)]
        if not os.path.exists(os.path.join(self.folder, 'hat.OBJ')):       # some systems do not tell capitals apart
            self.assertEqual(found[0], ['not_in_the_import_folder'])
            self.assertEqual(reply['parts'][0]['problems'][0]['similar'], ['Hat.obj'])
            self.assertEqual(found[2:4], [[], ['same_file_as']])
        self.assertEqual([found[1], found[4], found[5], found[6]], [['not_readable'], ['not_measured'], ['another_sha256_than_given', 'same_file_as'], ['not_readable']])
        self.assertEqual(len(set(p['name'] for p in reply['parts'])), 7)

    def test_another_unit_is_named(self):
        for k, size in enumerate((1., 1.2, .8, 1000.)):
            self.write('p%d.obj' % k, obj(cube(0., size)))
        self.assertEqual(self.check()['with_problems'], ['p3'])

    def test_many_parts_are_split_into_jobs_the_server_takes(self):
        for k in range(40):
            self.write('part %02d.obj' % k, obj(cube(k)))
        self.write('zz_a.obj', obj(grid(120)))
        self.write('zz_b.obj', obj(grid(110)))
        reply = self.check(requests=True)
        self.assertGreater(len(reply['jobs']), 1)
        self.assertEqual(sorted(p for j in reply['jobs'] for p in j['parts']), sorted(p['name'] for p in reply['parts']))
        for job in reply['jobs']:
            self.assertLessEqual(job['points'], pc.MAX_NODE_POINTS)
            graph, _ = validate_sop_request(job['request'])
            self.assertEqual(graph['projected_points'], job['points'])
        self.assertIn('assembly_job', reply['then'])

    def test_a_large_file_is_split_along_its_groups(self):
        self.write('big.obj', obj(grid(120), grid(110), cube(), groups=['skirt', 'cape', 'pin']))
        reply = self.check('big.obj', requests=True)
        self.assertEqual([j['groups'] for j in reply['jobs']], [['skirt', 'pin'], ['cape']])
        self.assertEqual([j['points'] for j in reply['jobs']], [14408, 12100])
        self.write('lump.obj', obj(grid(150)))
        reply = self.check('lump.obj')
        self.assertEqual((reply['jobs'], reply['too_large'][0]['points']), ([], 22500))

    def test_stl_both_ways_and_an_earlier_section_loft(self):
        points, faces = cube()
        tri = [t for a, b, c, d in faces for t in ((a, b, c), (a, c, d))]
        self.write('b.stl', b'\0' * 80 + struct.pack('<I', 12) + b''.join(struct.pack('<12fH', 0, 0, 0, *[v for p in t for v in points[p]], 0) for t in tri))
        self.write('t.stl', ('solid x\n' + ''.join('facet normal 0 0 0\nouter loop\n' + ''.join('vertex %f %f %f\n' % points[p] for p in t) + 'endloop\nendfacet\n' for t in tri) + 'endsolid').encode())
        made = section_loft.run({'parts': [{'name': 'tube', 'sections': [{'at': [0, y, 0], 'width': .1, 'depth': .1} for y in (0, .3)]}]}, self.runs)
        reply = pc.run({'parts': [{'file': 'b.stl'}, {'file': 't.stl'}, {'job': made['job'], 'sha256': made['files'][1]['sha256'], 'name': 'tube'}], 'requests': True}, self.runs, self.folder)
        self.assertEqual(reply['with_problems'], [])
        self.assertTrue(all(p['closed'] for p in reply['parts']))
        self.assertEqual([p['points'] for p in reply['parts'][:2]], [8, 8])
        node = next(n for n in reply['jobs'][0]['request']['nodes'] if n['id'] == 'tube')
        self.assertEqual((node['type'], node['params']['format']), ('job_output', 'obj'))

    def test_refusals(self):
        for args, path in (({'parts': []}, 'parts'), ({'parts': [{'file': '../x.obj'}]}, 'parts[0].file'), ({'parts': [{'job': 'a' * 32}]}, 'parts[0]'),
                           ({'requests': 1}, 'requests'), ({}, 'parts')):
            with self.assertRaises(pc.CompareRefused) as caught:
                pc.run(args, self.runs, self.folder)
            self.assertEqual(caught.exception.path, path)


if __name__ == '__main__':
    unittest.main()
