"""Aligning the capture region tables of skinned parts (no Houdini; generic bone names)."""
import unittest

from assembly_regions import aligned_table, region_stride, remap, union_names


def table(names, base=0.):
    """(paths, data, names) with 20 floats per region that identify the region by its first float."""
    data = []
    for k, _ in enumerate(names):
        data.extend([base + k] + [0.] * 19)
    return ['%s/cregion 0' % n for n in names], data, names


class UnionNamesTest(unittest.TestCase):
    def test_keeps_the_first_order_and_appends_new_names_in_part_order(self):
        names = union_names([['root', 'arm', 'hand'], ['hand'], ['head', 'root'], ['tip']])
        self.assertEqual(names, ['root', 'arm', 'hand', 'head', 'tip'])

    def test_first_part_numbers_never_change(self):
        first = ['b', 'a', 'c']
        names = union_names([first, ['z', 'a']])
        self.assertEqual(remap(first, names), [0, 1, 2])

    def test_identical_tables_give_the_same_list(self):
        self.assertEqual(union_names([['a', 'b'], ['a', 'b']]), ['a', 'b'])


class RemapTest(unittest.TestCase):
    def test_moves_each_region_to_its_name(self):
        names = ['root', 'arm', 'hand', 'head']
        self.assertEqual(remap(['head'], names), [3])
        self.assertEqual(remap(['hand', 'root'], names), [2, 0])


class AlignedTableTest(unittest.TestCase):
    def test_takes_each_region_from_the_first_part_that_has_it(self):
        body = table(['root', 'arm'], base=0.)
        gear = table(['arm', 'tip'], base=100.)
        paths, data = aligned_table(['root', 'arm', 'tip'], [body, gear])
        self.assertEqual(paths, ['root/cregion 0', 'arm/cregion 0', 'tip/cregion 0'])
        self.assertEqual(len(data), 60)
        self.assertEqual([data[0], data[20], data[40]], [0., 1., 101.])

    def test_refuses_data_that_does_not_fit_the_regions(self):
        with self.assertRaises(ValueError):
            region_stride(['a/cregion 0', 'b/cregion 0'], [0.] * 31)

    def test_refuses_parts_with_different_strides(self):
        body = table(['root'])
        odd = (['tip/cregion 0'], [0.] * 16, ['tip'])
        with self.assertRaises(ValueError):
            aligned_table(['root', 'tip'], [body, odd])


if __name__ == '__main__':
    unittest.main()
