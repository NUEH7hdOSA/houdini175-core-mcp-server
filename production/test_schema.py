import unittest,copy
from schema import validate_graph

def sample():return {'nodes':[{'id':'b','type':'box','params':{}}],'connections':[],'output':'b'}
class Tests(unittest.TestCase):
 def test_valid_and_nonmutating(self):
  v=sample();before=copy.deepcopy(v);n=validate_graph(v);self.assertEqual(v,before);self.assertEqual(n['projected_points'],8);self.assertEqual(n['nodes'][0]['params']['size'],[1.,1.,1.])
 def test_disallowed_types_and_parameter_names(self):
  for kind in ('python','file','attribwrangle','hda','/obj/box'):
   v=sample();v['nodes'][0]['type']=kind
   with self.assertRaises(ValueError):validate_graph(v)
  v=sample();v['nodes'][0]['params']={'script':'x'}
  with self.assertRaises(ValueError):validate_graph(v)
 def test_nonfinite_bool_expression_and_range(self):
  for val in ([True,1,1],[float('nan'),1,1],['sin($F)',1,1],[float('inf'),1,1],[0,1,1],[21,1,1],[1,1]):
   v=sample();v['nodes'][0]['params']={'size':val}
   with self.assertRaises(ValueError):validate_graph(v)
 def test_duplicate_and_foreign_ids(self):
  for id in ('../b','/obj/b','b;quit','b\n'):
   v=sample();v['nodes'][0]['id']=id
   with self.assertRaises(ValueError):validate_graph(v)
  v=sample();v['nodes'].append(copy.deepcopy(v['nodes'][0]))
  with self.assertRaises(ValueError):validate_graph(v)
 def test_topology_and_unknown_fields(self):
  v=sample();v['path']='other'
  with self.assertRaises(ValueError):validate_graph(v)
  for c in ({'src':'foreign','dst':'b','input':0},{'src':'b','dst':'b','input':0}):
   v=sample();v['connections']=[c]
   with self.assertRaises(ValueError):validate_graph(v)
 def test_counts_inputs_and_explosion(self):
  v=sample();v['nodes']=v['nodes']*17
  with self.assertRaises(ValueError):validate_graph(v)
  v={'nodes':[{'id':'g','type':'grid','params':{'rows':64,'cols':64}},{'id':'m','type':'merge','params':{}}],'connections':[{'src':'g','dst':'m','input':i} for i in range(8)],'output':'m'}
  with self.assertRaises(ValueError):validate_graph(v)
 def test_required_input_and_disconnected_nodes(self):
  v=sample();v['nodes'].append({'id':'n','type':'normal','params':{}});v['output']='n'
  with self.assertRaises(ValueError):validate_graph(v)
  v['output']='b'
  with self.assertRaises(ValueError):validate_graph(v)
 def test_valid_composition(self):
  v=sample();v['nodes'] += [{'id':'s','type':'sphere','params':{'radius':.5}},{'id':'m','type':'merge','params':{}},{'id':'n','type':'normal','params':{}}];v['connections']=[{'src':'b','dst':'m','input':0},{'src':'s','dst':'m','input':1},{'src':'m','dst':'n','input':0}];v['output']='n';self.assertEqual(validate_graph(v)['projected_points'],296)
if __name__=='__main__':unittest.main()

class CopyTransformTests(unittest.TestCase):
    @staticmethod
    def request(count=3, step=None):
        return {'nodes': [
            {'id': 'tile', 'type': 'box', 'params': {}},
            {'id': 'row', 'type': 'copyxform', 'params': {
                'count': count, 'translate': [1, 0, 0] if step is None else step}}],
            'connections': [{'src': 'tile', 'dst': 'row', 'input': 0}], 'output': 'row'}

    def test_total_includes_original_and_repeated_copies_multiply(self):
        graph = self.request(1)
        self.assertEqual(validate_graph(graph)['projected_points'], 8)
        graph['nodes'][1]['params']['count'] = 64
        self.assertEqual(validate_graph(graph)['projected_points'], 512)
        graph['nodes'].append({'id': 'rows', 'type': 'copyxform', 'params': {'count': 40}})
        graph['connections'].append({'src': 'row', 'dst': 'rows', 'input': 0})
        graph['output'] = 'rows'
        with self.assertRaisesRegex(ValueError, 'point budget'):
            validate_graph(graph)

    def test_copy_count_step_and_upstream_are_checked(self):
        for count in (0, 65, 1.5, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                validate_graph(self.request(count))
        for step in ([1, 2], [0, 51, 0], [0, float('nan'), 0], ['1', 0, 0]):
            with self.subTest(step=step), self.assertRaises(ValueError):
                validate_graph(self.request(step=step))
        for connections in ([], [{'src': 'tile', 'dst': 'row', 'input': 1}]):
            request = self.request()
            request['connections'] = connections
            with self.assertRaises(ValueError):
                validate_graph(request)

    def test_rotation_and_pivot_are_optional_bounded_vectors(self):
        from sop_controls import settings
        defaults = validate_graph(self.request())['nodes'][1]
        controls = {key:value for key, _, value in settings(defaults)}
        self.assertEqual(controls['r'], [0.0, 0.0, 0.0])
        self.assertEqual(controls['p'], [0.0, 0.0, 0.0])
        self.assertEqual(controls['t'], [1.0, 0.0, 0.0])
        for field, limit in [('rotate', 180), ('pivot', 50)]:
            for value in ([limit, -limit, 0], [0, 0, 0]):
                graph = self.request()
                graph['nodes'][1]['params'][field] = value
                normalized = validate_graph(graph)['nodes'][1]
                self.assertEqual(normalized['params'][field], value)
            for invalid in ([limit + .01, 0, 0], [0, True, 0], [0, 0], [0, float('inf'), 0]):
                with self.subTest(field=field, value=invalid), self.assertRaises(ValueError):
                    graph = self.request()
                    graph['nodes'][1]['params'][field] = invalid
                    validate_graph(graph)

    def test_saved_copy_must_keep_the_requested_rotation_and_pivot(self):
        from sop_controls import require_matches, settings
        graph = self.request(12, [0, 0, 0])
        graph['nodes'][1]['params'].update(rotate=[30, 0, 0], pivot=[-.625, .398, .075])
        validated = validate_graph(graph)
        observed = {'nodes': {}, 'links': [['row', 0, 'tile']], 'display': 'row', 'render': 'row',
                    'literal_controls_unlocked': True, 'active_sops_unlocked': True}
        for node in validated['nodes']:
            observed['nodes'][node['id']] = {
                'type':node['type'], 'controls':{k:v for k, _, v in settings(node)}}
        require_matches(validated, observed)
        for key in ('r', 'p'):
            corrupted = copy.deepcopy(observed)
            corrupted['nodes']['row']['controls'][key] = [0, 0, 0]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'control differs'):
                require_matches(validated, corrupted)
