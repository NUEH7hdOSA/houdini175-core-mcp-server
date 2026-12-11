import json
import os
import shutil
import tempfile
import unittest

import hip_edit
from hip_edit import allowed_range, target_values, validate_edit


def E(node='/obj/geo1/box1', parm='sizex', value=1.):
    return {'node': node, 'parm': parm, 'value': value}


class Kind(object):
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name


class Template(object):
    def __init__(self, kind, lo=0., hi=10., strict=(False, False), items=()):
        self.kind, self.lo, self.hi, self.strict, self.items = kind, lo, hi, strict, items

    def type(self):
        return Kind(self.kind)

    def minValue(self):
        return self.lo

    def maxValue(self):
        return self.hi

    def minIsStrict(self):
        return self.strict[0]

    def maxIsStrict(self):
        return self.strict[1]

    def menuItems(self):
        return self.items


class ValidateTests(unittest.TestCase):
    def test_accepts_literal_edits_and_render(self):
        args = {'file': 'shot.hip', 'edits': [E(), E(parm='t', value=[1, 2, 3]), E(parm='type', value='poly')],
                'render': {'camera': '/obj/cam1'}}
        checked = validate_edit(args)
        self.assertEqual(checked['render'], {'camera': '/obj/cam1', 'resolution': [320, 240], 'samples': 3, 'frame': 1.})
        self.assertEqual(len(checked['edits']), 3)

    def test_refusals(self):
        edits = [[], [E()] * 2, [E(node='geo1')], [E(node='/obj/../x')], [E(parm='a b')],
                 [E(value='`system(1)`')], [E(value=[1])], [E(value=float('nan'))], [E(value=True)]]
        bad = [{'file': 'shot.hip'}, {'file': '../shot.hip', 'edits': [E()]}, {'file': 'shot.hip', 'edits': [E()], 'x': 1}]
        bad += [{'file': 'shot.hip', 'edits': e} for e in edits]
        for args in bad:
            with self.assertRaises(ValueError):
                validate_edit(args)
        renders = [{}, {'camera': 'cam1'}, {'camera': '/obj/cam1', 'resolution': [641, 100]},
                   {'camera': '/obj/cam1', 'samples': 5}, {'camera': '/obj/cam1', 'frame': 'now'},
                   {'camera': '/obj/cam1', 'engine': 'pbr'}]
        for render in renders:
            with self.assertRaises(ValueError):
                validate_edit({'file': 'shot.hip', 'edits': [E()], 'render': render})


class ValueTests(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual(allowed_range('Float', 0., 10., False, False), (-1000., 1010.))
        self.assertEqual(allowed_range('Float', 0., 10., True, False), (0., 1010.))
        self.assertEqual(allowed_range('Int', 1, 50, True, False), (1, 148))

    def test_numbers(self):
        self.assertEqual(target_values(Template('Float'), [1, 2, 3], 3), [1., 2., 3.])
        self.assertEqual(target_values(Template('Int', 1, 50, (True, False)), 12, 1), [12])
        self.assertEqual(target_values(Template('Toggle'), 1, 1), [1])

    def test_menus(self):
        menu = Template('Menu', items=('poly', 'polymesh', 'nurbs'))
        self.assertEqual(target_values(menu, 'nurbs', 1), [2])
        with self.assertRaises(ValueError):
            target_values(menu, 'bezier', 1)
        with self.assertRaises(ValueError):
            target_values(menu, 1, 1)

    def test_refused_values(self):
        strict = Template('Float', strict=(True, True))
        cases = [(Template('String'), 'x', 1), (Template('Float'), [1, 2], 3), (Template('Float'), 2000., 1),
                 (strict, -0.5, 1), (Template('Int', 1, 50), 2.5, 1), (Template('Toggle'), 2, 1)]
        for template, value, count in cases:
            with self.assertRaises(ValueError):
                target_values(template, value, count)


class FinishTests(unittest.TestCase):
    def setUp(self):
        self.run = tempfile.mkdtemp()
        os.mkdir(os.path.join(self.run, 'artifacts'))
        os.mkdir(os.path.join(self.run, 'hip'))
        for path, data in (('hip/source.hip', b'source'), ('artifacts/edited.hip', b'edited')):
            with open(os.path.join(self.run, path), 'wb') as handle:
                handle.write(data)
        self.args = validate_edit({'file': 'shot.hip', 'edits': [E()]})

    def tearDown(self):
        shutil.rmtree(self.run)

    def report(self, **fields):
        report = {'version': 1, 'file': 'shot.hip', 'sha256': hip_edit._sha(os.path.join(self.run, 'hip', 'source.hip'))}
        report.update(fields)
        with open(os.path.join(self.run, 'artifacts', 'hip_edit.json'), 'w') as handle:
            json.dump(report, handle)

    def test_refusal_reaches_the_caller(self):
        self.report(refused='Value outside [0, 1] for this parm')
        with self.assertRaises(ValueError) as caught:
            hip_edit.finish_edit(self.run, self.args)
        self.assertIn('Value outside', str(caught.exception))

    def test_saved_file_must_match(self):
        edited = hip_edit._sha(os.path.join(self.run, 'artifacts', 'edited.hip'))
        records = [{'node': '/obj/geo1/box1', 'parm': 'sizex'}]
        self.report(edits=records, saved={'file': 'edited.hip', 'sha256': edited})
        self.assertIn('note', hip_edit.finish_edit(self.run, self.args))
        self.report(edits=records, saved={'file': 'edited.hip', 'sha256': '0' * 64})
        with self.assertRaises(ValueError):
            hip_edit.finish_edit(self.run, self.args)


if __name__ == '__main__':
    unittest.main()
