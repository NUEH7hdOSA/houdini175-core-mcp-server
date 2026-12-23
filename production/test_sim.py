import json
import unittest

from production_adapter import input_schema
from schema import validate_sop_request
from sim_spec import has_simulation, inner_nodes, verified_simulations


def job(params=None, collider=False, rows=4, cols=4):
    nodes = [{'id': 'src', 'type': 'grid', 'params': {'rows': rows, 'cols': cols}},
             {'id': 'sim', 'type': 'sim_cloth', 'params': params or {}}]
    links = [{'src': 'src', 'dst': 'sim', 'input': 0}]
    if collider:
        nodes.insert(1, {'id': 'ball', 'type': 'sphere', 'params': {}})
        links.append({'src': 'ball', 'dst': 'sim', 'input': 1})
    return {'nodes': nodes, 'connections': links, 'output': 'sim'}


def summary(frame=48):
    return {'id': 'sim', 'type': 'sim_cloth', 'frame': frame, 'points': 16,
            'bounds_min': [-1, 0, -1], 'bounds_max': [1, 0.5, 1]}


def cloth_summary(frame=48):
    """A sim_cloth or sim_solver summary with an empty but valid cloth report."""
    from cloth_report import CONTACT_KEYS, edges, motion, pins, seams
    points = [(0., 0., 0.), (1., 0., 0.), (0., 0., 1.)]
    contacts = dict(dict.fromkeys(CONTACT_KEYS), ground_points=0)
    report = {'pins': pins([0.] * 3, points, points), 'edges': edges([[0, 1, 2]], points, points),
              'motion': motion([(frame - 1, points), (frame, points)]), 'contacts': contacts,
              'seams': seams([0] * 3, points, points, .001, .01), 'proxy': None, 'warnings': []}
    return dict(summary(frame), cloth=report, seconds={'setup': .1, 'solve': 1.5, 'reload': 2.}, reload_difference=0.)


def body_summary(frame=48, struts=None):
    """A sim_softbody summary of a small cube that did not move, without its contact keys."""
    import body_report
    from cloth_report import CONTACT_KEYS, edges, motion, pins
    from test_softbody_pins import CUBE, CUBE_FACES
    body = {'pins': pins([0.] * 8, CUBE, CUBE), 'edges': edges(CUBE_FACES, CUBE, CUBE),
            'motion': motion([(frame - 1, CUBE), (frame, CUBE)]), 'contacts': dict(dict.fromkeys(CONTACT_KEYS), ground_points=0),
            'struts': struts, 'volume': body_report.volume(CUBE_FACES, CUBE, CUBE, [0] * 8),
            'faces': body_report.face_changes(CUBE_FACES, CUBE, CUBE, [0] * 8),
            'self_intersections': body_report.self_intersections(CUBE_FACES, CUBE, CUBE)}
    body['warnings'] = body_report.warnings(body)
    return dict(summary(frame), type='sim_softbody', body=body, seconds={'setup': .1, 'solve': 1.5, 'reload': 2.},
                reload_difference=0.)


def chain(count):
    value = job()
    for index in range(2, count + 1):
        value['nodes'].append({'id': 's%d' % index, 'type': 'sim_cloth', 'params': {}})
        value['connections'].append({'src': value['output'], 'dst': 's%d' % index, 'input': 0})
        value['output'] = 's%d' % index
    return value


class SimRequestTests(unittest.TestCase):
    def test_defaults_and_cost(self):
        graph, _ = validate_sop_request(job())
        self.assertEqual(graph['nodes'][1]['params']['frame'], 48)
        self.assertEqual(graph['node_points']['sim'], 16)

    def test_collider_is_optional_input_one(self):
        graph, _ = validate_sop_request(job(collider=True))
        self.assertEqual(graph['node_points']['sim'], 16)
        validate_sop_request(chain(2))

    def test_refusals(self):
        missing_source = job()
        missing_source['connections'] = [{'src': 'src', 'dst': 'sim', 'input': 1}]
        bad_slot = job()
        bad_slot['connections'].append({'src': 'src', 'dst': 'sim', 'input': 2})
        cases = [job({'frame': 121}), job({'frame': 1}), job({'thickness': 0}), job({'solver': 'x'}),
                 job({'frame': 2}, rows=64, cols=64), job({'frame': 120}, rows=40, cols=40),
                 missing_source, bad_slot, chain(3)]
        for value in cases:
            with self.subTest(value=json.dumps(value)[:120]), self.assertRaises(ValueError):
                validate_sop_request(value)

    def test_schema_lists_sim_nodes(self):
        kinds = [alt['properties']['type']['enum'][0] for alt in input_schema()['properties']['nodes']['items']['oneOf']]
        self.assertIn('sim_cloth', kinds)
        self.assertIn('sim_rigid', kinds)
        self.assertNotIn('sim_rbd', kinds)

    def test_long_timeout_only_for_simulations(self):
        self.assertTrue(has_simulation(job()))
        self.assertFalse(has_simulation({'nodes': [{'type': 'box'}]}))
        self.assertFalse(has_simulation(None))


class InnerNetworkTests(unittest.TestCase):
    def test_cloth_network_and_frame(self):
        item = validate_sop_request(job({'frame': 30}, collider=True))[0]['nodes'][2]
        nodes = dict((n[0], n) for n in inner_nodes(item, True))
        self.assertEqual([n[0] for n in inner_nodes(item, True)], ['cloth', 'solver', 'at_frame', 'lower', 'end_check', 'clean',
                                                                   'output0'])
        self.assertEqual(nodes['solver'][3], [(0, 'cloth', 0), (1, 'cloth', 1), (2, 'IN', 1)])
        self.assertIn(('frame', 'scalar', 30.0), nodes['at_frame'][2])
        self.assertIn(('constrainttype', 'menu', 'cloth'), nodes['cloth'][2])
        self.assertEqual(dict((n[0], n) for n in inner_nodes(item, False))['solver'][3], [(0, 'cloth', 0), (1, 'cloth', 1)])


def kind_job(kind, params=None):
    value = job(params)
    value['nodes'][0] = {'id': 'src', 'type': 'sphere', 'params': {}}
    value['nodes'][1]['type'] = kind
    return value


class SoftbodyAndGrainTests(unittest.TestCase):
    def test_softbody_adds_pressure_after_the_skin(self):
        item = validate_sop_request(kind_job('sim_softbody', {'pressure': 1.5}))[0]['nodes'][1]
        nodes = dict((n[0], n) for n in inner_nodes(item, False))
        self.assertEqual([n[0] for n in inner_nodes(item, False)], ['cloth', 'pressure', 'solver', 'at_frame', 'clean', 'output0'])
        self.assertIn(('stretchrestscale', 'scalar', 1.5), nodes['pressure'][2])
        self.assertEqual(nodes['solver'][3], [(0, 'pressure', 0), (1, 'pressure', 1)])

    def test_struts_fill_the_body_instead_of_pressure(self):
        item = validate_sop_request(kind_job('sim_softbody', {'interior': 'struts', 'strut_stiffness': 100,
                                                              'struts_per_point': 3}))[0]['nodes'][1]
        nodes = dict((n[0], n) for n in inner_nodes(item, True))
        self.assertEqual([n[0] for n in inner_nodes(item, True)], ['cloth', 'struts', 'solver', 'at_frame', 'contact',
                                                                   'collider_tris', 'end_check', 'lower', 'body_check', 'clean',
                                                                   'output0'])
        self.assertEqual(nodes['contact'][3], [(0, 'solver', 0), (1, 'IN', 1)])
        self.assertEqual(nodes['end_check'][3], [(0, 'at_frame', 0), (1, 'collider_tris', 0)])
        self.assertEqual(nodes['clean'][3], [(0, 'at_frame', 0)])
        self.assertEqual(nodes['struts'][2], [('constrainttype', 'menu', 'struts'), ('strut_constraintsperpt', 'scalar', 3),
                                              ('stretchstiffness', 'scalar', 100.), ('stretchdampingratio', 'scalar', .1)])
        self.assertEqual(nodes['struts'][3], [(0, 'cloth', 0), (1, 'cloth', 1)])
        self.assertEqual(nodes['solver'][3], [(0, 'struts', 0), (1, 'struts', 1), (2, 'IN', 1)])

    def test_pressure_stays_the_default_interior(self):
        item = validate_sop_request(kind_job('sim_softbody'))[0]['nodes'][1]
        self.assertEqual(item['params']['interior'], 'pressure')
        self.assertIn('pressure', [n[0] for n in inner_nodes(item, False)])

    def test_grains_become_octahedra(self):
        graph, _ = validate_sop_request(kind_job('sim_grains', {'grain_size': .05}))
        self.assertEqual(graph['node_points']['sim'], 12000)
        item = graph['nodes'][1]
        names = [n[0] for n in inner_nodes(item, True)]
        self.assertEqual(names, ['grains', 'solver', 'at_frame', 'shape', 'copy', 'clean', 'output0'])
        copy = dict((n[0], n) for n in inner_nodes(item, True))['copy']
        self.assertEqual(copy[3], [(0, 'shape', 0), (1, 'at_frame', 0)])

    def test_refusals(self):
        for value in (kind_job('sim_grains', {'grain_size': .01}), kind_job('sim_grains', {'thickness': .1}),
                      kind_job('sim_softbody', {'pressure': 4}), kind_job('sim_softbody', {'self_collisions': 2}),
                      kind_job('sim_softbody', {'interior': 'jelly'}),
                      kind_job('sim_softbody', {'interior': 'struts', 'pressure': 1.5}),
                      kind_job('sim_softbody', {'strut_stiffness': 100}),
                      kind_job('sim_softbody', {'interior': 'struts', 'struts_per_point': 5}),
                      kind_job('sim_softbody', {'interior': 'struts', 'strut_stiffness': .5}),
                      kind_job('sim_softbody', {'interior': 'struts', 'strut_damping': 2})):
            with self.subTest(value=value['nodes'][1]), self.assertRaises(ValueError):
                validate_sop_request(value)

    def test_grain_summary_limit(self):
        request = json.dumps(kind_job('sim_grains'))
        self.assertTrue(verified_simulations(request, {'simulations': [dict(summary(), type='sim_grains', points=12000)]}))
        with self.assertRaises(ValueError):
            verified_simulations(request, {'simulations': [dict(summary(), type='sim_grains', points=12006)]})


class SolverTests(unittest.TestCase):
    def solver_job(self, params=None):
        return kind_job('sim_solver', params)

    def test_steps_inside_the_solver(self):
        from sim_spec import solver_steps
        item = validate_sop_request(self.solver_job({'translate': [0, .1, 0], 'smooth': 1}))[0]
        item = [n for n in item['nodes'] if n['id'] == 'sim'][0]
        self.assertEqual([n[0] for n in inner_nodes(item, False)], ['solver', 'at_frame', 'clean', 'output0'])
        steps = solver_steps(item)
        self.assertEqual([s[0] for s in steps], ['step', 'relax', 'push'])
        self.assertEqual(steps[0][3], [(0, 'Prev_Frame', 0)])
        self.assertIn(('ty', 'scalar', .1), steps[0][2])

    def test_refusals(self):
        for value in (self.solver_job({'scale': 2}), self.solver_job({'translate': [0, 3, 0]}),
                      self.solver_job({'ground': 1})):
            with self.subTest(value=value['nodes'][-1]), self.assertRaises(ValueError):
                validate_sop_request(value)


def rigid_job(params=None, collider=False, group=False):
    nodes = [{'id': 'a', 'type': 'box', 'params': {'center': [0, 1, 0]}},
             {'id': 'b', 'type': 'sphere', 'params': {'center': [0.2, 2.5, 0], 'radius': 0.4}},
             {'id': 'all', 'type': 'merge', 'params': {}}]
    links = [{'src': 'a', 'dst': 'all', 'input': 0}, {'src': 'b', 'dst': 'all', 'input': 1}]
    source = 'all'
    if group:
        nodes.append({'id': 'round', 'type': 'group_box', 'params': {'center': [0.2, 2.5, 0], 'size': [1, 1, 1]}})
        links.append({'src': 'all', 'dst': 'round', 'input': 0})
        source = 'round'
    nodes.append({'id': 'sim', 'type': 'sim_rigid', 'params': params or {}})
    links.append({'src': source, 'dst': 'sim', 'input': 0})
    if collider:
        nodes.insert(0, {'id': 'floor', 'type': 'box', 'params': {'size': [4, 0.2, 4]}})
        links.append({'src': 'floor', 'dst': 'sim', 'input': 1})
    return {'nodes': nodes, 'connections': links, 'output': 'sim'}


def rigid_item(value):
    return [n for n in validate_sop_request(value)[0]['nodes'] if n['id'] == 'sim'][0]


class RigidTests(unittest.TestCase):
    def test_defaults_and_network(self):
        graph, _ = validate_sop_request(rigid_job())
        item = [n for n in graph['nodes'] if n['id'] == 'sim'][0]
        self.assertEqual((item['params']['frame'], item['params']['substeps'], item['params']['pieces']), (48, 4, 'connected'))
        self.assertEqual(graph['node_points']['sim'], graph['node_points']['all'])
        names = [n[0] for n in inner_nodes(item, False)]
        self.assertEqual(names, ['piece_ids', 'mark', 'shape', 'pack', 'setup', 'solver', 'at_frame', 'unpack',
                                 'drop_name', 'piece_name', 'end_check', 'clean', 'output0'])
        nodes = dict((n[0], n) for n in inner_nodes(item, False))
        self.assertIn(('nameattribute', 'text', 'rb_piece'), nodes['pack'][2])
        self.assertIn(('transfer_attributes', 'text', 'rb_piece rb_sphere rb_static rb_frame rb_half rb_boxcenter'),
                      nodes['pack'][2])
        self.assertIn(('snippet', 'text', 's@name = s@rb_piece;\n'), nodes['piece_name'][2])
        self.assertIn(('primdel', 'text', '* ^name'), nodes['clean'][2])
        self.assertEqual(nodes['solver'][3], [(0, 'setup', 0)])

    def test_name_pieces_skip_connectivity(self):
        item = rigid_item(rigid_job({'pieces': 'name'}))
        nodes = dict((n[0], n) for n in inner_nodes(item, False))
        self.assertNotIn('piece_ids', nodes)
        self.assertEqual(nodes['end_check'][3], [(0, 'piece_name', 0)])
        self.assertEqual(nodes['end_check'][1], 'attribwrangle')
        self.assertIn(('class', 'menu', 'detail'), nodes['end_check'][2])
        self.assertEqual(nodes['mark'][3], [(0, 'IN', 0)])
        self.assertIn('attribtype(0, "prim", "name") == 2', dict((c[0], c[2]) for c in nodes['mark'][2])['snippet'])

    def test_collider_feeds_the_step(self):
        from sim_spec import solver_steps
        item = rigid_item(rigid_job(collider=True))
        nodes = dict((n[0], n) for n in inner_nodes(item, True))
        self.assertEqual(nodes['solver'][3], [(0, 'setup', 0), (1, 'IN', 1)])
        self.assertEqual(nodes['end_check'][3], [(0, 'piece_name', 0), (1, 'IN', 1)])
        steps = solver_steps(item, True)
        self.assertEqual([s[0] for s in steps], ['rigid'])
        self.assertEqual(steps[0][3], [(0, 'Prev_Frame', 0), (1, 'Input_2', 0)])
        self.assertEqual(solver_steps(item, False)[0][3], [(0, 'Prev_Frame', 0)])

    def test_code_takes_only_validated_literals(self):
        from rigid_vex import end_check_code, mark_code, setup_code, step_code
        item = rigid_item(rigid_job({'substeps': 6, 'bounce': .5, 'friction': 1.2, 'gravity': 3, 'density': 500,
                                     'initial_velocity': [1, 0, -2], 'sphere_group': 'round', 'ground': 0}, group=True))
        step, setup, mark = step_code(item['params']), setup_code(item['params']), mark_code(item['params'])
        check = end_check_code(item['params'])
        for code in (step, setup, mark, check):
            self.assertNotIn('$', code)
        self.assertIn('float dt = 1.0 / 24.0 / 6;', step)
        self.assertIn('float margin = report ? 0.01 : 0.0;', step)
        self.assertIn('setpointattrib(0, "contacts", i, touching);', step)
        self.assertIn('-0.5 * vn', step)
        self.assertIn('1.2 * total', step)
        self.assertIn('if (0 && p.y - r < margin)', step)
        self.assertIn('set(1.0, 0.0, -2.0)', setup)
        self.assertIn('member("round", @primnum)', mark)
        self.assertIn('member("", @primnum)', mark)
        self.assertIn('if (0 && s.y < 0)', check)
        self.assertIn('if (depths[c] > 0.005) count++;', check)
        self.assertIn('len(pts) <= 400000;', check)
        self.assertIn('if (1 && s.y < 0)', end_check_code(rigid_item(rigid_job())['params']))

    def test_refusals(self):
        bad_group = rigid_job({'static_group': 'all'})
        missing_group = rigid_job({'sphere_group': 'nothere'})
        third_input = rigid_job(collider=True)
        third_input['connections'].append({'src': 'a', 'dst': 'sim', 'input': 2})
        for value in (rigid_job({'substeps': 11}), rigid_job({'bounce': 2}), rigid_job({'pieces': 'class'}),
                      rigid_job({'frame': 121}), rigid_job({'density': 0}), rigid_job({'initial_velocity': [0, 30, 0]}),
                      rigid_job({'pin_group': 'round'}), bad_group, missing_group, third_input):
            with self.subTest(value=value['nodes'][-1]['params']), self.assertRaises(ValueError):
                validate_sop_request(value)

    def test_summary_counts_pieces(self):
        request = json.dumps(rigid_job())
        good = dict(summary(), type='sim_rigid', pieces=2, moving=1, contact_count=2,
                    contacts=[['ground', 'piece0'], ['piece0', 'piece1']], contacts_truncated=False,
                    first_contact_frames=[9, 30], end_intersections=4, max_penetration=0.2)
        self.assertEqual(verified_simulations(request, {'simulations': [good]}), [good])
        resting = dict(good, end_intersections=0, max_penetration=0.001)
        self.assertEqual(verified_simulations(request, {'simulations': [resting]}), [resting])
        for claimed in (dict(summary(), type='sim_rigid'), dict(good, pieces=0), dict(good, pieces=201),
                        dict(good, moving=3), dict(good, moving=-1), dict(good, pieces=2.0),
                        dict(good, contact_count=3), dict(good, contacts=[['piece0', 'ground'], ['piece0', 'piece1']]),
                        dict(good, contacts=[['piece0', 'piece1'], ['ground', 'piece0']]),
                        dict(good, contacts=[['piece0', 'piece0'], ['piece0', 'piece1']]),
                        dict(good, contacts_truncated=True), dict(good, contacts=[['', 'a'], ['a', 'b']]),
                        dict(good, contacts=[['a', 'b' * 65], ['a', 'c']]), dict(good, first_contact_frames=[9]),
                        dict(good, first_contact_frames=[0, 30]), dict(good, first_contact_frames=[9, 49]),
                        dict(good, end_intersections=-1), dict(good, end_intersections=1.0),
                        dict((k, v) for k, v in good.items() if k != 'end_intersections'),
                        dict(good, max_penetration=-0.1), dict(good, max_penetration=1), dict(good, max_penetration=None),
                        dict(good, max_penetration=float('nan')), dict(good, max_penetration=float('inf')),
                        dict(good, max_penetration=0.004),
                        dict((k, v) for k, v in good.items() if k != 'max_penetration')):
            with self.subTest(claimed=claimed), self.assertRaises(ValueError):
                verified_simulations(request, {'simulations': [claimed]})
        with self.assertRaises(ValueError):
            verified_simulations(json.dumps(job()), {'simulations': [dict(summary(), pieces=2, moving=0)]})

    def test_contact_pairs(self):
        from sim_spec import MAX_CONTACTS, rigid_contact_pairs, valid_contacts
        result = rigid_contact_pairs(['b', 'a', ''], [(0, 3, 12), (0, 1, 20), (1, 0, 7), (2, 4, 30), (1, 1, 5)])
        self.assertEqual(result, {'contact_count': 3, 'contacts': [['(unnamed)', 'collider'], ['a', 'b'], ['b', 'ground']],
                                  'contacts_truncated': False, 'first_contact_frames': [30, 7, 12]})
        self.assertTrue(valid_contacts(dict(result, end_intersections=0), 48))
        self.assertFalse(valid_contacts(dict(result, end_intersections=0), 20))
        names = ['p%04d' % i for i in range(MAX_CONTACTS + 3)]
        many = rigid_contact_pairs(names, [(i, len(names), 2) for i in range(len(names))])
        self.assertEqual((many['contact_count'], len(many['contacts']), many['contacts_truncated']),
                         (MAX_CONTACTS + 3, MAX_CONTACTS, True))
        self.assertTrue(valid_contacts(dict(many, end_intersections=0), 48))
        self.assertFalse(valid_contacts(dict(many, end_intersections=0, contacts_truncated=False), 48))
        self.assertTrue(valid_contacts(dict(result, end_intersections=0), 48, body=None))


class VerifiedSimulationTests(unittest.TestCase):
    def test_accepts_matching_summary(self):
        self.assertEqual(verified_simulations(json.dumps(job()), {'simulations': [cloth_summary()]}), [cloth_summary()])
        self.assertIsNone(verified_simulations(json.dumps({'nodes': [{'id': 'b', 'type': 'box'}]}), {}))

    def test_softbody_contacts(self):
        from sim_spec import contact_pairs
        request = json.dumps(kind_job('sim_softbody'))
        contacts = contact_pairs('sim', {'step': 7, 'ground': 26, 'ball': 22})
        self.assertEqual(contacts['contacts'], [['ball', 'sim'], ['ground', 'sim'], ['sim', 'step']])
        self.assertEqual(contacts['first_contact_frames'], [22, 26, 7])
        good = dict(body_summary(), end_intersections=0, **contacts)
        self.assertTrue(verified_simulations(request, {'simulations': [good]}))
        many = contact_pairs('sim', dict(('p%03d' % i, 1) for i in range(501)))
        self.assertEqual((many['contact_count'], len(many['contacts']), many['contacts_truncated']), (501, 500, True))
        self.assertTrue(verified_simulations(request, {'simulations': [dict(good, **many)]}))
        for bad in (dict(good, contacts=[['ball', 'x'], ['ground', 'sim'], ['sim', 'step']]),
                    dict(good, first_contact_frames=[22, 26, 49]), dict(good, contacts_truncated=True),
                    dict(good, end_intersections=-1), dict(good, contacts=list(reversed(good['contacts']))),
                    dict(summary(), type='sim_softbody')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                verified_simulations(request, {'simulations': [bad]})

    def test_refuses_mismatch(self):
        request = json.dumps(job())
        for claimed in (None, [], [cloth_summary(frame=10)], [dict(cloth_summary(), type='box')],
                        [dict(cloth_summary(), points=0)], [dict(cloth_summary(), bounds_min=[float('nan'), 0, 0])],
                        [dict(cloth_summary(), extra=1)], [summary()]):
            with self.subTest(claimed=claimed), self.assertRaises(ValueError):
                verified_simulations(request, {'simulations': claimed})
        with self.assertRaises(ValueError):
            verified_simulations(json.dumps({'nodes': []}), {'simulations': []})


if __name__ == '__main__':
    unittest.main()
