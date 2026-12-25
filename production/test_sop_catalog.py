import copy
import json
import os
import unittest

from production_adapter import input_schema
from schema import PARAMS, validate_graph
from sop_catalog import CATALOG, GENERATORS, LABS_KINDS, is_ref
from sop_controls import houdini_type, require_matches, settings

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, 'sop_catalog_parms_175.json')) as fixture:
    HOUDINI = json.load(fixture)['types']


def source_for(kind):
    if kind in GENERATORS:
        return []
    return [{'id': 'src', 'type': 'grid', 'params': {'rows': 4, 'cols': 4}}]


def required_groups(kind):
    return sorted(key for key, spec in PARAMS[kind].items() if spec[0] == 'groupref' and spec[2] == 'required')


def needs_group(kind):
    return bool(required_groups(kind))


def loop_job(kind, params):
    """A grid run through a per-piece loop; the node under test is 'n'."""
    other = 'le' if kind == 'loop_begin' else 'lb'
    begin, end = ('n', other) if kind == 'loop_begin' else (other, 'n')
    nodes = [{'id': 'src', 'type': 'grid', 'params': {'rows': 4, 'cols': 4}},
             {'id': 'cn', 'type': 'connectivity', 'params': {}},
             {'id': begin, 'type': 'loop_begin', 'params': {'end': end}},
             {'id': end, 'type': 'loop_end', 'params': {'begin': begin}}]
    nodes[2 if kind == 'loop_begin' else 3]['params'].update(params)
    return {'nodes': nodes, 'connections': [{'src': 'src', 'dst': 'cn', 'input': 0}, {'src': 'cn', 'dst': begin, 'input': 0},
                                            {'src': begin, 'dst': end, 'input': 0}],
            'output': end}


def job(kind, params=None):
    params = dict(params or {})
    if kind in ('loop_begin', 'loop_end'):
        return loop_job(kind, params)
    nodes = source_for(kind)
    links = []
    feed = 'src'
    if kind in ('detangle', 'detangle_collider'):
        # Detangle reads prevpos, copied here from the same (collision-free) shape.
        nodes.append({'id': 'pp', 'type': 'attribcopy', 'params': {'attribute': 'P', 'new_name': 'prevpos'}})
        links += [{'src': 'src', 'dst': 'pp', 'input': 0}, {'src': 'src', 'dst': 'pp', 'input': 1}]
        feed = 'pp'
    for number, key in enumerate(required_groups(kind)):
        gid = 'sel' + (str(number + 1) if number else '')
        nodes.append({'id': gid, 'type': 'group_box', 'params': {}})
        links.append({'src': feed, 'dst': gid, 'input': 0})
        params.setdefault(key, gid)
        feed = gid
    if any(spec[0] == 'vex' for spec in CATALOG.get(kind, {}).get('params', {}).values()):
        params.setdefault('code', '@P.y += 0.1;')
    nodes.append({'id': 'n', 'type': kind, 'params': params})
    if kind not in GENERATORS:
        links.append({'src': feed, 'dst': 'n', 'input': 0})
    if CATALOG.get(kind, {}).get('inputs') in (2, 3):
        nodes.insert(1, {'id': 'b', 'type': 'box', 'params': {}})
        links.append({'src': 'b', 'dst': 'n', 'input': 1})
    if CATALOG.get(kind, {}).get('inputs') == 3:
        links.append({'src': 'b', 'dst': 'n', 'input': 2})
    if kind == 'group_transfer':
        # Group Transfer copies a group of input 1 onto input 0.
        for link in links:
            if link['dst'] == 'n':
                link['input'] = 1 - link['input']
    takes = CATALOG.get(kind, {}).get('takes', 'mesh')
    for link in [l for l in links if l['dst'] == 'n']:
        slot_class = takes[link['input']] if isinstance(takes, tuple) else takes
        if slot_class in ('heightfield', 'meta', 'nurbs'):
            # Heightfields and metaballs start from their own generator; drop the mesh source if nothing else reads it.
            hid = 'h%d' % link['input']
            nodes.insert(0, {'id': hid, 'type': {'heightfield': 'hf_create', 'meta': 'metaball', 'nurbs': 'nurbs_sphere'}[slot_class], 'params': {}})
            old, link['src'] = link['src'], hid
            if not any(l['src'] == old for l in links):
                nodes[:] = [x for x in nodes if x['id'] != old]
        elif slot_class != 'mesh':
            # Volume and packed SOPs: put the matching producer in front of every input.
            maker = {'volume': 'vdb_from_mesh', 'packed': 'pack', 'tet': 'tetrahedralize'}[slot_class]
            vid = 'v' + link['src']
            nodes.insert(nodes.index([x for x in nodes if x['id'] == link['src']][0]) + 1,
                         {'id': vid, 'type': maker, 'params': {}})
            links.append({'src': link['src'], 'dst': vid, 'input': 0})
            link['src'] = vid
    output = 'n'
    yields = CATALOG.get(kind, {}).get('yields', 'mesh')
    if yields != 'mesh':
        nodes.append({'id': 'back', 'type': {'volume': 'vdb_to_mesh', 'packed': 'unpack', 'heightfield': 'hf_to_mesh', 'meta': 'meta_to_mesh', 'nurbs': 'nurbs_to_mesh', 'tet': 'tet_surface'}[yields],
                      'params': {}})
        links.append({'src': 'n', 'dst': 'back', 'input': 0})
        output = 'back'
    return {'nodes': nodes, 'connections': links, 'output': output}


def node_n(graph):
    return [item for item in graph['nodes'] if item['id'] == 'n'][0]


class CatalogMatchesHoudiniTests(unittest.TestCase):
    """Every control the catalog sets exists in Houdini 17.5.460 with the right shape."""

    def test_every_control_names_a_real_parameter_of_the_pinned_operator(self):
        for kind, entry in sorted(CATALOG.items()):
            node = node_n(validate_graph(job(kind)))
            parms = HOUDINI[entry['op']]['parms']
            for name, mode, value in settings(node):
                with self.subTest(kind=kind, parm=name):
                    self.assertIn(name, parms)
                    parm = parms[name]
                    if mode == 'menu':
                        self.assertEqual(parm['type'], 'Menu')
                        self.assertIn(value, parm['menu'])
                    elif mode == 'text':
                        self.assertEqual(parm['type'], 'String')
                        if 'menu' in parm:
                            self.assertIn(value, parm['menu'])
                    elif mode == 'tuple':
                        self.assertEqual(parm['n'], len(value))
                        self.assertIn(parm['type'], ('Float', 'Int'))
                    else:
                        self.assertEqual(parm['n'], 1)
                        expected = {'Float': float, 'Int': int, 'Toggle': int}[parm['type']]
                        self.assertIs(type(value), expected)

    def test_every_enum_token_is_a_houdini_menu_token(self):
        for kind, entry in sorted(CATALOG.items()):
            parms = HOUDINI[entry['op']]['parms']
            for name, mode, value in entry['controls']:
                if (is_ref(value) and value[2] is None and value[1] in entry['params']
                        and entry['params'][value[1]][0] == 'enum' and mode == 'menu'):
                    with self.subTest(kind=kind, parm=name):
                        self.assertTrue(set(entry['params'][value[1]][1]) <= set(parms[name]['menu']))

    def test_input_count_fits_the_operator(self):
        for kind, entry in sorted(CATALOG.items()):
            low, high = HOUDINI[entry['op']]['inputs']
            with self.subTest(kind=kind):
                self.assertTrue(low <= entry['inputs'] <= high or (entry['inputs'] == 1 and high >= 1 and low == 0))

    def test_houdini_type_is_the_pinned_operator(self):
        self.assertEqual(houdini_type('polybevel'), 'polybevel::2.0')
        self.assertEqual(houdini_type('boolean'), 'boolean::2.0')
        self.assertEqual(houdini_type('triangulate'), 'divide')
        self.assertEqual(houdini_type('labs_thicken'), 'gamedev::sop_thicken')
        self.assertEqual(houdini_type('box'), 'box')


class CatalogValidationTests(unittest.TestCase):
    def test_catalog_kinds_are_registered_without_collisions(self):
        for kind in CATALOG:
            self.assertIs(PARAMS[kind], CATALOG[kind]['params'])
        self.assertIn('labs_thicken', LABS_KINDS)
        self.assertNotIn('bend', LABS_KINDS)

    def test_defaults_validate_for_every_catalog_sop(self):
        for kind in sorted(CATALOG):
            with self.subTest(kind=kind):
                graph = validate_graph(job(kind))
                self.assertGreater(graph['projected_points'], 0)

    def test_menu_tokens_must_be_approved_strings(self):
        for params in ({'operation': 'shatter'}, {'operation': 'custom'}, {'operation': 1}, {'operation': ['union']}):
            with self.subTest(params=params), self.assertRaisesRegex(ValueError, 'menu token'):
                validate_graph(job('boolean', params))
        self.assertEqual(validate_graph(job('boolean', {'operation': 'subtract'}))['nodes'][-1]['params'],
                         {'operation': 'subtract'})

    def test_free_text_groups_paths_and_unknown_parameters_are_refused(self):
        for kind, params in (('bend', {'group': '0-3'}), ('boolean', {'agroup': '*'}), ('clip', {'group': '@P.y>0'}),
                             ('scatter', {'densityattrib': 'x'}), ('labs_thicken', {'reduction_percentage': 10.})):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'Unapproved parameter'):
                validate_graph(job(kind, params))

    def test_bounds_and_directions_are_enforced(self):
        for kind, params in (('torus', {'rows': 65}), ('polybevel', {'divisions': 7}), ('scatter', {'count': 4097}),
                             ('line', {'dir': [0., 0., 0.]}), ('clip', {'dir': [0., 0., 0.]}),
                             ('labs_disc', {'inner_radius': 2., 'outer_radius': 1.}),
                             ('labs_sphere', {'subdivisions': 6}), ('smooth', {'strength': float('nan')})):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                validate_graph(job(kind, params))

    def test_three_input_sops_need_all_inputs(self):
        graph = job('point_deform')
        self.assertEqual(sorted(l['input'] for l in graph['connections'] if l['dst'] == 'n'), [0, 1, 2])
        validate_graph(graph)
        graph['connections'].pop()
        with self.assertRaisesRegex(ValueError, 'three inputs'):
            validate_graph(graph)
        graph = job('point_deform')
        graph['connections'].append({'src': 'src', 'dst': 'n', 'input': 3})
        with self.assertRaises(ValueError):
            validate_graph(graph)

    def test_two_input_sops_need_both_inputs(self):
        graph = job('boolean')
        graph['connections'].pop()
        with self.assertRaisesRegex(ValueError, 'two inputs'):
            validate_graph(graph)
        graph = job('bend')
        graph['connections'].append({'src': 'src', 'dst': 'n', 'input': 1})
        with self.assertRaises(ValueError):
            validate_graph(graph)

    def test_generators_refuse_inputs(self):
        graph = job('torus')
        graph['nodes'].insert(0, {'id': 'g', 'type': 'grid', 'params': {}})
        graph['connections'].append({'src': 'g', 'dst': 'n', 'input': 0})
        with self.assertRaises(ValueError):
            validate_graph(graph)


class ProjectedPointTests(unittest.TestCase):
    def test_generators_and_multipliers(self):
        self.assertEqual(validate_graph(job('torus', {'rows': 10, 'cols': 20}))['projected_points'], 200)
        self.assertEqual(validate_graph(job('labs_sphere', {'subdivisions': 2}))['projected_points'], 162)
        self.assertEqual(validate_graph(job('labs_disc', {'u_segments': 4, 'v_segments': 2}))['projected_points'], 15)
        self.assertEqual(validate_graph(job('polybevel', {'divisions': 1}))['projected_points'], 16 * 12)
        self.assertEqual(validate_graph(job('revolve', {'divisions': 4}))['projected_points'], 16 * 5)
        self.assertEqual(validate_graph(job('boolean'))['projected_points'], (16 + 8) * 3)
        self.assertEqual(validate_graph(job('copytopoints'))['projected_points'], 16 * 8)

    def test_budget_is_enforced_for_expanding_sops(self):
        for kind, params in (('polywire', {'sides': 16, 'segments': 8}), ('resample', {'max_segments': 256}),
                             ('polybevel', {'divisions': 6})):
            graph = job(kind, params)
            graph['nodes'][0]['params'] = {'rows': 32, 'cols': 32}
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'point budget'):
                validate_graph(graph)


class CatalogControlTests(unittest.TestCase):
    def test_literals_map_to_houdini_values(self):
        node = validate_graph(job('platonic', {'solid': 'icosahedron'}))['nodes'][-1]
        self.assertIn(('type', 'scalar', 3), settings(node))
        node = validate_graph(job('revolve', {'sweep': 90.}))['nodes'][-1]
        self.assertIn(('angle', 'tuple', [0., 90.]), settings(node))
        node = validate_graph(job('scatter', {'seed': 7}))['nodes'][-1]
        self.assertIn(('seed', 'scalar', 7.), settings(node))

    def test_polyreduce_targets_counts_and_stiffening(self):
        node = validate_graph(job('polyreduce', {'target': 'pt_count', 'count': 300, 'preserve_quads': 1,
                                                 'boundary_weight': 10., 'seam_weight': 20., 'seam_attributes': 'uv',
                                                 'original_points': 1}))['nodes'][-1]
        controls = dict((name, value) for name, _, value in settings(node))
        self.assertEqual((controls['target'], controls['finalcount'], controls['preservequads']), ('pt_count', 300, 1))
        self.assertEqual((controls['boundaryweight'], controls['vattribseamweight'], controls['seamattribs']), (10., 20., 'uv'))
        self.assertEqual(controls['originalpoints'], 1)
        self.assertEqual(controls['hardfeaturepoints'], '')
        default = dict((name, value) for name, _, value in settings(validate_graph(job('polyreduce'))['nodes'][-1]))
        self.assertEqual((default['target'], default['percentage'], default['seamattribs']), ('poly_percent', 50., '* ^N'))
        for params in ({'count': 3}, {'count': 20001}, {'boundary_weight': 0.}, {'seam_weight': 101.},
                       {'target': 'percent'}, {'seam_attributes': 'Cd'}, {'retainattrib': 'retention'}):
            with self.subTest(params=params), self.assertRaises(ValueError):
                validate_graph(job('polyreduce', params))

    def test_detangle_reads_prevpos_copied_from_the_collision_free_shape(self):
        graph_request = {'nodes': [{'id': 'rest', 'type': 'grid', 'params': {'rows': 8, 'cols': 8}},
                                          {'id': 'moved', 'type': 'xform', 'params': {'translate': [0., -.5, 0.]}},
                                          {'id': 'prev', 'type': 'attribcopy', 'params': {'attribute': 'P', 'new_name': 'prevpos'}},
                                          {'id': 'body', 'type': 'box', 'params': {}},
                                          {'id': 'fix', 'type': 'detangle_collider', 'params': {'thickness': .01, 'cap_displacement': 1}}],
                                'connections': [{'src': 'rest', 'dst': 'moved', 'input': 0}, {'src': 'moved', 'dst': 'prev', 'input': 0},
                                                {'src': 'rest', 'dst': 'prev', 'input': 1}, {'src': 'prev', 'dst': 'fix', 'input': 0},
                                                {'src': 'body', 'dst': 'fix', 'input': 1}], 'output': 'fix'}
        graph = validate_graph(copy.deepcopy(graph_request))
        nodes = dict((n['id'], n) for n in graph['nodes'])
        copy_controls = dict((name, value) for name, _, value in settings(nodes['prev']))
        self.assertEqual((copy_controls['attribname'], copy_controls['usenewname'], copy_controls['newname']), ('P', 1, 'prevpos'))
        fix = dict((name, value) for name, _, value in settings(nodes['fix']))
        self.assertEqual((fix['prevpos'], fix['doresolve'], fix['thickness'], fix['capdisplace']), ('prevpos', 1, .01, 1))
        self.assertEqual(copy_controls['copyp'], 1)
        plain = dict((name, value) for name, _, value in settings(validate_graph(job('attribcopy'))['nodes'][-1]))
        self.assertEqual((plain['usenewname'], plain['newname'], plain['copyp']), (0, '', 0))
        missing = {'nodes': [{'id': 'g', 'type': 'grid', 'params': {}}, {'id': 'c', 'type': 'attribcopy', 'params': {'attribute': 'P'}},
                             {'id': 'fix', 'type': 'detangle', 'params': {}}],
                   'connections': [{'src': 'g', 'dst': 'c', 'input': 0}, {'src': 'g', 'dst': 'c', 'input': 1},
                                   {'src': 'c', 'dst': 'fix', 'input': 0}], 'output': 'fix'}
        with self.assertRaisesRegex(ValueError, 'needs the point attribute prevpos'):
            validate_graph(missing)
        side = copy.deepcopy(graph_request)
        side['connections'] = [l for l in side['connections'] if l['dst'] != 'fix'] + [
            {'src': 'moved', 'dst': 'fix', 'input': 0}, {'src': 'prev', 'dst': 'fix', 'input': 1}]
        with self.assertRaisesRegex(ValueError, 'needs the point attribute prevpos'):
            validate_graph(side)
        for kind, params in (('detangle', {'thickness': 0.}), ('detangle', {'prevpos': 'rest'}),
                             ('detangle', {'resolve_all_passes': 11}), ('attribcopy', {'new_name': 'custom'})):
            with self.subTest(kind=kind, params=params), self.assertRaises(ValueError):
                validate_graph(job(kind, params))

    def test_hand_written_modeling_controls_are_real_parameters(self):
        for kind, params in (('normal', {'weighting': 'uniform'}), ('mirror', {'keep_original': 0}),
                             ('subdivide', {'algorithm': 'osdbilinear', 'boundary': 'edge', 'uv_interpolation': 'bilinear'})):
            node = {'id': 'n', 'type': kind, 'params': validate_graph(
                {'nodes': [{'id': 'src', 'type': 'grid', 'params': {}}, {'id': 'n', 'type': kind, 'params': params}],
                 'connections': [{'src': 'src', 'dst': 'n', 'input': 0}], 'output': 'n'})['nodes'][1]['params']}
            parms = HOUDINI[kind]['parms']
            for name, mode, value in settings(node):
                with self.subTest(kind=kind, parm=name):
                    self.assertIn(name, parms)
                    if mode == 'menu':
                        self.assertIn(value, parms[name]['menu'])

    def test_saved_hip_must_keep_requested_catalog_controls(self):
        graph = validate_graph(job('boolean', {'operation': 'subtract'}))
        observed = {'nodes': {n['id']: {'type': n['type'], 'controls': {k: v for k, _, v in settings(n)}}
                              for n in graph['nodes']},
                    'links': sorted([l['dst'], l['input'], l['src']] for l in graph['connections']),
                    'display': 'n', 'render': 'n', 'literal_controls_unlocked': True, 'active_sops_unlocked': True}
        require_matches(graph, observed)
        changed = copy.deepcopy(observed)
        changed['nodes']['n']['controls']['booleanop'] = 'union'
        with self.assertRaisesRegex(ValueError, 'control differs'):
            require_matches(graph, changed)

    def test_mcp_schema_lists_catalog_kinds_and_menus(self):
        schema = input_schema()
        kinds = {alt['properties']['type']['enum'][0]: alt for alt in schema['properties']['nodes']['items']['oneOf']}
        self.assertTrue(set(CATALOG) <= set(kinds))
        self.assertEqual(kinds['boolean']['properties']['params']['properties']['operation'],
                         {'type': 'string', 'enum': ['union', 'intersect', 'subtract'], 'default': 'union'})


class GroupReferenceTests(unittest.TestCase):
    def test_group_nodes_are_named_after_their_own_id(self):
        graph = validate_graph(job('blast'))
        maker = [n for n in graph['nodes'] if n['id'] == 'sel'][0]
        self.assertIn(('groupname', 'text', 'sel'), settings(maker))
        self.assertIn(('group', 'text', 'sel'), settings(graph['nodes'][-1]))

    def test_optional_group_defaults_to_whole_input(self):
        self.assertIn(('group', 'text', ''), settings(validate_graph(job('smooth'))['nodes'][-1]))

    def test_group_must_be_an_upstream_group_node(self):
        for ref in ('', 'src', 'nosuch', 'n', '0-3', '*', '@P.y>0', 'Sel'):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, 'Group reference'):
                validate_graph(job('blast', {'group': ref}))

    def test_group_from_a_parallel_branch_is_refused(self):
        graph = {'nodes': [{'id': 'a', 'type': 'grid', 'params': {}},
                           {'id': 'sel', 'type': 'group_box', 'params': {}},
                           {'id': 'b', 'type': 'box', 'params': {}},
                           {'id': 'cut', 'type': 'blast', 'params': {'group': 'sel'}},
                           {'id': 'm', 'type': 'merge', 'params': {}}],
                 'connections': [{'src': 'a', 'dst': 'sel', 'input': 0}, {'src': 'b', 'dst': 'cut', 'input': 0},
                                 {'src': 'sel', 'dst': 'm', 'input': 0}, {'src': 'cut', 'dst': 'm', 'input': 1}],
                 'output': 'm'}
        with self.assertRaisesRegex(ValueError, 'Group reference'):
            validate_graph(graph)

    def test_group_through_intermediate_nodes_is_accepted(self):
        graph = {'nodes': [{'id': 'a', 'type': 'grid', 'params': {}},
                           {'id': 'top', 'type': 'group_normal', 'params': {'dir': [0., 1., 0.]}},
                           {'id': 'pk', 'type': 'peak', 'params': {'distance': .1}},
                           {'id': 'ex', 'type': 'extrude_faces', 'params': {'group': 'top', 'distance': .5}}],
                 'connections': [{'src': 'a', 'dst': 'top', 'input': 0}, {'src': 'top', 'dst': 'pk', 'input': 0},
                                 {'src': 'pk', 'dst': 'ex', 'input': 0}],
                 'output': 'ex'}
        self.assertEqual(validate_graph(graph)['projected_points'], 256 * 3)

    def test_mcp_schema_describes_group_references(self):
        kinds = {alt['properties']['type']['enum'][0]: alt
                 for alt in input_schema()['properties']['nodes']['items']['oneOf']}
        group = kinds['blast']['properties']['params']['properties']['group']
        self.assertEqual(group['pattern'], '^[a-z][a-z0-9_]{0,23}$')


class VolumeFlowTests(unittest.TestCase):
    def sdf_job(self, output='mesh', extra=None):
        nodes = [{'id': 'a', 'type': 'box', 'params': {}}, {'id': 'b', 'type': 'sphere', 'params': {}},
                 {'id': 'va', 'type': 'vdb_from_mesh', 'params': {'voxel_size': .05}},
                 {'id': 'vb', 'type': 'vdb_from_mesh', 'params': {'voxel_size': .05}},
                 {'id': 'cut', 'type': 'vdb_combine', 'params': {'operation': 'sdfdifference'}},
                 {'id': 'sm', 'type': 'vdb_smooth_sdf', 'params': {}},
                 {'id': 'mesh', 'type': 'vdb_to_mesh', 'params': {'adaptivity': .2}}]
        links = [{'src': 'a', 'dst': 'va', 'input': 0}, {'src': 'b', 'dst': 'vb', 'input': 0},
                 {'src': 'va', 'dst': 'cut', 'input': 0}, {'src': 'vb', 'dst': 'cut', 'input': 1},
                 {'src': 'cut', 'dst': 'sm', 'input': 0}, {'src': 'sm', 'dst': 'mesh', 'input': 0}]
        for node, link in extra or ():
            nodes.append(node)
            links.append(link)
        return {'nodes': nodes, 'connections': links, 'output': output}

    def test_sdf_chain_back_to_polygons_is_accepted(self):
        graph = validate_graph(self.sdf_job())
        self.assertEqual(graph['projected_points'], 20000)
        self.assertIn(('operation', 'menu', 'sdfdifference'), settings(graph['nodes'][4]))

    def test_volume_output_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'end volumes with vdb_to_mesh'):
            validate_graph(self.sdf_job(output='sm'))

    def test_mesh_sop_on_a_volume_is_refused(self):
        bad = ({'id': 'x', 'type': 'smooth', 'params': {}}, {'src': 'sm', 'dst': 'x', 'input': 0})
        with self.assertRaisesRegex(ValueError, 'cannot be mixed'):
            validate_graph(self.sdf_job(extra=[bad]))

    def test_volume_sop_on_polygons_is_refused(self):
        bad = ({'id': 'x', 'type': 'vdb_to_mesh', 'params': {}}, {'src': 'a', 'dst': 'x', 'input': 0})
        with self.assertRaisesRegex(ValueError, 'cannot be mixed'):
            validate_graph(self.sdf_job(extra=[bad]))

    def test_voxel_limit_is_declared_for_every_volume_source(self):
        import sop_catalog
        sources = [k for k, v in CATALOG.items() if v.get('takes', 'mesh') == 'mesh' and v.get('yields') == 'volume']
        self.assertEqual(sorted(k for k, v in CATALOG.items() if v.get('yields') == 'packed'), ['pack'])
        self.assertEqual(sources, ['vdb_from_mesh', 'vdb_from_particles', 'cloud'])
        self.assertEqual(CATALOG['vdb_from_mesh']['voxel_size'], 'voxel_size')
        self.assertEqual(sop_catalog.VOXEL_LIMIT, 100)


class TextParameterTests(unittest.TestCase):
    def test_plain_text_reaches_the_font_sop_unchanged(self):
        node = node_n(validate_graph(job('font', {'text': 'Hello, MCP 17.5!'})))
        self.assertIn(('text', 'text', 'Hello, MCP 17.5!'), settings(node))

    def test_houdini_expansion_characters_are_refused(self):
        for text in ('$HIP', '`system("x")`', 'a\\nb', '', 'x' * 33, 'caf\u00e9', 'tab\there', '"q"', "it's"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'Text must be'):
                validate_graph(job('font', {'text': text}))

    def test_font_budget_follows_text_length(self):
        self.assertEqual(validate_graph(job('font', {'text': 'abcd'}))['projected_points'], 1600)

    def test_bridge_needs_two_different_groups(self):
        graph = job('polybridge')
        graph['nodes'][-1]['params']['target'] = graph['nodes'][-1]['params']['source']
        with self.assertRaisesRegex(ValueError, 'must differ'):
            validate_graph(graph)


class Batch5Tests(unittest.TestCase):
    def test_combined_and_ranged_groups_are_group_sources(self):
        graph = {'nodes': [{'id': 'g', 'type': 'grid', 'params': {}},
                           {'id': 'a', 'type': 'group_box', 'params': {'center': [-1., 0., 0.]}},
                           {'id': 'b', 'type': 'group_every', 'params': {'every': 3}},
                           {'id': 'ab', 'type': 'group_combine', 'params': {'a': 'a', 'b': 'b', 'operation': 'and'}},
                           {'id': 'cut', 'type': 'blast', 'params': {'group': 'ab'}}],
                 'connections': [{'src': 'g', 'dst': 'a', 'input': 0}, {'src': 'a', 'dst': 'b', 'input': 0},
                                 {'src': 'b', 'dst': 'ab', 'input': 0}, {'src': 'ab', 'dst': 'cut', 'input': 0}],
                 'output': 'cut'}
        nodes = validate_graph(graph)['nodes']
        self.assertIn(('group1', 'text', 'ab'), settings(nodes[3]))
        self.assertIn(('groupname1', 'text', 'b'), settings(nodes[2]))

    def test_packed_output_is_refused(self):
        graph = job('unpack')
        graph['output'] = 'vsrc'
        graph['connections'] = [l for l in graph['connections'] if l['src'] != 'vsrc']
        graph['nodes'] = [n for n in graph['nodes'] if n['id'] not in ('n', 'back')]
        with self.assertRaisesRegex(ValueError, 'packed pieces with unpack'):
            validate_graph(graph)

    def test_invalid_combinations_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'fewer than every'):
            validate_graph(job('group_every', {'take': 2, 'every': 2}))
        with self.assertRaisesRegex(ValueError, 'two different classes'):
            validate_graph(job('attribpromote', {'from': 'point', 'to': 'point'}))


class LabsLibraryTests(unittest.TestCase):
    def test_only_graphs_with_labs_sops_need_the_library(self):
        import labs_library
        self.assertEqual(labs_library.labs_kinds(validate_graph(job('bend'))), [])
        self.assertEqual(labs_library.labs_kinds(validate_graph(job('labs_thicken'))), ['labs_thicken'])
        self.assertIsNone(labs_library.install_labs(None, validate_graph(job('bend')), HERE))

    def test_unpinned_library_bytes_are_refused(self):
        import tempfile
        import labs_library
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, 'fake.hda')
            with open(source, 'wb') as out:
                out.write(b'not the pinned release')
            with self.assertRaisesRegex(ValueError, 'pinned'):
                labs_library.copy_verified(source, os.path.join(folder, 'copy.hda'))

    def test_runner_refuses_labs_jobs_without_a_configured_library(self):
        import job_runner
        from labs_library import LABS_ENV
        saved = os.environ.pop(LABS_ENV, None)
        try:
            with self.assertRaisesRegex(ValueError, LABS_ENV):
                job_runner.run_job('sop_graph_job', job('labs_thicken'))
        finally:
            if saved is not None:
                os.environ[LABS_ENV] = saved



def loop(body, mode='piece', extra=None, begin=None, end=None, connectivity=True):
    """src -> (connectivity) -> lb -> body chain -> le; body is a list of (id, type, params)."""
    nodes = [{'id': 'src', 'type': 'grid', 'params': {'rows': 4, 'cols': 4}}]
    links, feed = [], 'src'
    if connectivity:
        nodes.append({'id': 'cn', 'type': 'connectivity', 'params': {}})
        links.append({'src': 'src', 'dst': 'cn', 'input': 0})
        feed = 'cn'
    nodes.append({'id': 'lb', 'type': 'loop_begin', 'params': dict({'end': 'le', 'mode': mode}, **(begin or {}))})
    links.append({'src': feed, 'dst': 'lb', 'input': 0})
    feed = 'lb'
    for nid, kind, params in body:
        nodes.append({'id': nid, 'type': kind, 'params': params})
        links.append({'src': feed, 'dst': nid, 'input': 0})
        feed = nid
    nodes.append({'id': 'le', 'type': 'loop_end', 'params': dict({'begin': 'lb', 'mode': mode}, **(end or {}))})
    links.append({'src': feed, 'dst': 'le', 'input': 0})
    for node, link in extra or ():
        nodes.insert(-1, node)
        links.append(link)
    return {'nodes': nodes, 'connections': links, 'output': 'le'}


class LoopTests(unittest.TestCase):
    def test_piece_loop_keeps_the_input_projection(self):
        graph = validate_graph(loop([('x', 'xform', {}), ('s', 'smooth', {})]))
        self.assertEqual(graph['projected_points'], graph['node_points']['src'])

    def test_feedback_loop_with_steady_body(self):
        validate_graph(loop([('x', 'xform', {}), ('s', 'smooth', {})], mode='feedback', connectivity=False,
                            end={'iterations': 10}))

    def test_feedback_refuses_growing_body(self):
        with self.assertRaisesRegex(ValueError, 'Feedback loop bodies'):
            validate_graph(loop([('d', 'subdivide', {})], mode='feedback'))

    def test_piece_refuses_nonlinear_body(self):
        with self.assertRaisesRegex(ValueError, 'size follows their input'):
            validate_graph(loop([('sc', 'scatter', {})]))

    def test_piece_loop_needs_connectivity(self):
        with self.assertRaisesRegex(ValueError, 'connectivity'):
            validate_graph(loop([('x', 'xform', {})], connectivity=False))

    def test_ends_must_name_each_other_and_match_mode(self):
        with self.assertRaisesRegex(ValueError, 'name each other'):
            validate_graph(loop([], begin={'end': 'src'}))
        with self.assertRaisesRegex(ValueError, 'same mode'):
            validate_graph(loop([], end={'mode': 'feedback'}))

    def test_body_cannot_read_outside_geometry(self):
        graph = loop([('m', 'merge', {})])
        graph['nodes'].insert(1, {'id': 'b', 'type': 'box', 'params': {}})
        graph['connections'].append({'src': 'b', 'dst': 'm', 'input': 1})
        with self.assertRaisesRegex(ValueError, 'only read and feed'):
            validate_graph(graph)

    def test_body_cannot_leak_out_of_the_loop(self):
        graph = loop([('x', 'xform', {})])
        graph['nodes'].append({'id': 'out', 'type': 'merge', 'params': {}})
        graph['connections'] += [{'src': 'le', 'dst': 'out', 'input': 0}, {'src': 'x', 'dst': 'out', 'input': 1}]
        graph['output'] = 'out'
        with self.assertRaisesRegex(ValueError, 'only read and feed'):
            validate_graph(graph)

    def test_nested_loops_are_refused(self):
        inner = [({'id': 'ib', 'type': 'loop_begin', 'params': {'end': 'ie'}}, {'src': 'x', 'dst': 'ib', 'input': 0}),
                 ({'id': 'ie', 'type': 'loop_end', 'params': {'begin': 'ib'}}, {'src': 'ib', 'dst': 'ie', 'input': 0})]
        graph = loop([('x', 'xform', {})], extra=inner)
        graph['connections'] = [l for l in graph['connections'] if not (l['src'] == 'x' and l['dst'] == 'le')]
        graph['connections'].append({'src': 'ie', 'dst': 'le', 'input': 0})
        with self.assertRaises(ValueError):
            validate_graph(graph)

if __name__ == '__main__':
    unittest.main()


class HeightfieldTests(unittest.TestCase):
    def terrain(self, extra=None, output='m', **create):
        nodes = [{'id': 'h', 'type': 'hf_create', 'params': create}, {'id': 'n', 'type': 'hf_noise', 'params': {}},
                 {'id': 'm', 'type': 'hf_to_mesh', 'params': {}}]
        links = [{'src': 'h', 'dst': 'n', 'input': 0}, {'src': 'n', 'dst': 'm', 'input': 0}]
        for node, link in extra or ():
            nodes.append(node)
            links.append(link)
        return {'nodes': nodes, 'connections': links, 'output': output}

    def test_voxels_are_the_projected_points(self):
        self.assertEqual(validate_graph(self.terrain())['projected_points'], 10000)
        self.assertEqual(validate_graph(self.terrain(size=[10., 5.], grid_spacing=.3))['projected_points'], 34 * 17)
        with self.assertRaisesRegex(ValueError, 'point budget'):
            validate_graph(self.terrain(size=[200., 200.], grid_spacing=.5))

    def test_heightfields_stay_between_hf_nodes(self):
        with self.assertRaisesRegex(ValueError, 'end volumes with vdb_to_mesh, heightfields with hf_to_mesh'):
            validate_graph(self.terrain(output='n'))
        smooth = ({'id': 'x', 'type': 'smooth', 'params': {}}, {'src': 'n', 'dst': 'x', 'input': 0})
        with self.assertRaisesRegex(ValueError, 'cannot be mixed'):
            validate_graph(self.terrain(extra=[smooth], output='x'))

    def test_project_takes_a_heightfield_and_a_mesh(self):
        graph = {'nodes': [{'id': 'h', 'type': 'hf_create', 'params': {}}, {'id': 's', 'type': 'sphere', 'params': {}},
                           {'id': 'p', 'type': 'hf_project', 'params': {}}, {'id': 'm', 'type': 'hf_to_mesh', 'params': {}}],
                 'connections': [{'src': 'h', 'dst': 'p', 'input': 0}, {'src': 's', 'dst': 'p', 'input': 1},
                                 {'src': 'p', 'dst': 'm', 'input': 0}], 'output': 'm'}
        self.assertTrue(validate_graph(graph))
        graph['connections'][:2] = [{'src': 's', 'dst': 'p', 'input': 0}, {'src': 'h', 'dst': 'p', 'input': 1}]
        with self.assertRaisesRegex(ValueError, 'cannot be mixed'):
            validate_graph(graph)

    def test_xform_splits_the_translate_vector(self):
        job = self.terrain()
        job['nodes'].insert(2, {'id': 'x', 'type': 'hf_xform', 'params': {'translate': [3., -4.]}})
        job['connections'][1:] = [{'src': 'n', 'dst': 'x', 'input': 0}, {'src': 'x', 'dst': 'm', 'input': 0}]
        graph = validate_graph(job)
        controls = dict((name, value) for name, mode, value in settings(node_x(graph)))
        self.assertEqual((controls['tx'], controls['tz']), (3., -4.))


def node_x(graph):
    return [item for item in graph['nodes'] if item['id'] == 'x'][0]


class FractureUvTests(unittest.TestCase):
    def chain(self, *nodes):
        ids = [n['id'] for n in nodes]
        return {'nodes': list(nodes), 'connections': [{'src': a, 'dst': b, 'input': 0} for a, b in zip(ids, ids[1:])],
                'output': ids[-1]}

    def test_flatten_seams_must_come_from_an_upstream_autoseam(self):
        sphere = {'id': 's', 'type': 'sphere', 'params': {}}
        good = self.chain(sphere, {'id': 'seam', 'type': 'uv_autoseam', 'params': {}},
                          {'id': 'f', 'type': 'uvflatten', 'params': {'seams': 'seam'}})
        flatten = validate_graph(good)['nodes'][-1]
        self.assertIn(('seamgroup', 'text', 'seam'), settings(flatten))
        autoseam = validate_graph(good)['nodes'][1]
        self.assertIn(('seamsgroupname', 'text', 'seam'), settings(autoseam))
        wrong = self.chain(sphere, {'id': 'seam', 'type': 'group_box', 'params': {}},
                           {'id': 'f', 'type': 'uvflatten', 'params': {'seams': 'seam'}})
        with self.assertRaisesRegex(ValueError, 'upstream group'):
            validate_graph(wrong)

    def test_costs(self):
        grid = {'id': 'g', 'type': 'grid', 'params': {'rows': 10, 'cols': 10}}
        self.assertEqual(validate_graph(self.chain(grid, {'id': 'f', 'type': 'fractal', 'params': {'divisions': 3}}))
                         ['projected_points'], 100 * 64)
        box = {'id': 'b', 'type': 'box', 'params': {}}
        self.assertEqual(validate_graph(self.chain(box, {'id': 'r', 'type': 'rbd_fracture', 'params': {'pieces': 30}}))
                         ['projected_points'], (8 + 120 * 30) * 2)
        with self.assertRaisesRegex(ValueError, 'point budget'):
            validate_graph(self.chain(grid, {'id': 'f', 'type': 'fractal', 'params': {'divisions': 4}},
                                      {'id': 'r', 'type': 'rbd_fracture', 'params': {}}))

    def test_projection_names_map_to_houdini_tokens(self):
        graph = validate_graph(self.chain({'id': 'b', 'type': 'box', 'params': {}},
                                          {'id': 'p', 'type': 'uv_project', 'params': {'projection': 'cylindrical'}}))
        self.assertIn(('projtype', 'menu', 'cylin'), settings(graph['nodes'][-1]))
