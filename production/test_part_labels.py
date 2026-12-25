import json
import os
import unittest

import part_labels as pl
import review_mesh as rm
import review_store as rs
from input_errors import InputError
from schema import validate_graph
from test_review_store import StoreCase, two_cubes
from test_review_mesh import cube, grid


def graph(kind='part_group', **params):
    params = dict({'review': 'a' * 32, 'sha256': 'b' * 64}, **params)
    if kind == 'part_group':
        params.setdefault('part', 'left')
    return {'nodes': [{'id': 'base', 'type': 'box', 'params': {}}, {'id': 'pick', 'type': kind, 'params': params}],
            'connections': [{'src': 'base', 'dst': 'pick', 'input': 0}], 'output': 'pick'}


class RequestTests(unittest.TestCase):
    def test_accepted_by_the_graph_schema(self):
        for kind in pl.KINDS:
            validate_graph(graph(kind))

    def test_refused_values(self):
        for bad in ({'part': 'pl_x'}, {'part': 'a b'}, {'sha256': 'x'}, {'review': '../x'}, {'reach': -1}, {'group_name': 'a"b'}):
            with self.assertRaises(ValueError, msg=str(bad)):
                validate_graph(graph(**bad))

    def test_nodes_and_files(self):
        item = {'id': 'pick', 'type': 'part_group', 'params': {'review': 'a' * 32, 'sha256': 'b' * 64, 'part': 'left', 'group_name': '', 'reach': 0.}}
        names = [n[0] for n in pl.inner_nodes(item)]
        self.assertEqual(names, ['marked', 'sides', 'same', 'pick', 'clean', 'output0'])
        code = dict((v[0], v[2]) for v in pl.inner_nodes(item)[3][2])['snippet']
        self.assertIn('inprimgroup(1, "left", from)', code)
        self.assertIn('setprimgroup(0, "pick"', code)
        self.assertEqual(pl.files([item, item]), ['review_%s.obj' % ('b' * 64)])
        self.assertTrue(pl.COPY.match(pl.files([item])[0]))


class SourceTests(StoreCase):
    def test_check_sources(self):
        review = self.start()
        state, _ = self.edit(review, {'op': 'part_add', 'key': 'left', 'where': {'piece_at': [0, 0, 0]}}, {'op': 'part_add', 'key': 'empty'})
        sha = rs.write_parts(state, self.root)['sha256']
        good = {'review': review, 'sha256': sha}
        pl.check_sources(graph(part='left', **good), self.base)
        pl.check_sources(graph('part_names', **good), self.base)
        for field, bad in (('part', dict(good, part='empty')), ('sha256', dict(good, sha256='c' * 64)), ('sha256', dict(good, review='d' * 32))):
            with self.assertRaises(InputError) as caught:
                pl.check_sources(graph(**bad), self.base)
            self.assertEqual(caught.exception.path, 'nodes[1].params.' + field)
        with open(pl.source_path(self.base, dict(good)), 'ab') as handle:
            handle.write(b'\n')
        with self.assertRaises(InputError):
            pl.check_sources(graph(part='left', **good), self.base)


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.marked = rm.Mesh(*grid(6))
        self.labels = ['a' if c[0] < 3 else 'b' for c in self.marked.centres]

    def test_same_mesh_by_number_wherever_the_points_are(self):
        moved = rm.Mesh([(x + 90, y, z) for x, y, z in self.marked.points], self.marked.faces)
        self.assertTrue(pl.compare(moved, self.marked, self.labels, list(self.labels), 0))
        wrong = ['b'] + self.labels[1:]
        with self.assertRaises(ValueError):
            pl.compare(moved, self.marked, self.labels, wrong, 0)

    def test_other_mesh_by_surface(self):
        fine = grid(12)
        fine = rm.Mesh([(x / 2., y / 2., z / 2.) for x, y, z in fine[0]], fine[1])
        got = ['a' if c[0] < 3 else 'b' for c in fine.centres]
        self.assertFalse(pl.compare(fine, self.marked, self.labels, got, 0))
        with self.assertRaises(ValueError):
            pl.compare(fine, self.marked, self.labels, ['b' if g == 'a' else 'a' for g in got], 0)

    def test_far_faces_have_no_part(self):
        fine = grid(3)
        far = rm.Mesh([(x, y + 50, z) for x, y, z in fine[0]], fine[1])
        self.assertFalse(pl.compare(far, self.marked, self.labels, [None] * len(far.faces), 0))


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.request = json.dumps(graph(part='left'))
        self.info = {'id': 'pick', 'type': 'part_group', 'faces': 6, 'matched_by': 'number', 'parts': {'left': 2}, 'without_part': 4,
                     'max_distance': 0., 'warnings': []}

    def test_verified(self):
        self.assertEqual(pl.verified_labels(self.request, {'part_labels': [self.info]}), [self.info])
        for bad in ({'without_part': 3}, {'id': 'x'}, {'matched_by': 'luck'}, {'parts': {'other': 2}}, {'warnings': ['x']}, {'max_distance': float('nan')}):
            with self.assertRaises(ValueError, msg=str(bad)):
                pl.verified_labels(self.request, {'part_labels': [dict(self.info, **bad)]})
        for report in ({}, {'part_labels': []}):
            with self.assertRaises(ValueError):
                pl.verified_labels(self.request, report)
        self.assertIsNone(pl.verified_labels('{"nodes": []}', {}))

    def test_error_line(self):
        self.assertEqual(pl.worker_label_error('x\nValueError: part_group node pick: no face\n'), 'part_group node pick: no face')
        self.assertIsNone(pl.worker_label_error('ValueError: other'))


if __name__ == '__main__':
    unittest.main()
