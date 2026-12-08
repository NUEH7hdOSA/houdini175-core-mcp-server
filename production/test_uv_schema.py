import unittest
from schema import validate_graph

def job(kind,params=None,rows=2):return {'nodes':[{'id':'g','type':'grid','params':{'rows':rows,'cols':rows}},{'id':'u','type':kind,'params':params or {}}],'connections':[{'src':'g','dst':'u','input':0}],'output':'u'}
class Tests(unittest.TestCase):
 def test_valid_projection_and_unwrap(self):
  for kind in ('texture','uvunwrap'):
   value=validate_graph(job(kind));self.assertEqual(value['projected_points'],4)
  self.assertEqual(validate_graph(job('texture',{'scale':[2,3],'offset':[.25,-.5]}))['nodes'][1]['params']['scale'],[2.,3.])
 def test_uv_values_and_unapproved_parameters_rejected(self):
  for params in ({'scale':[0,1]},{'scale':[True,1]},{'scale':['$F',1]},{'scale':[1,float('inf')]},{'offset':[9,0]},{'offset':[0]},{'camera':'/obj/cam'},{'uvattrib':'other'},{'group':'*'}):
   with self.assertRaises(ValueError):validate_graph(job('texture',params))
  for params in ({'spacing':0},{'spacing':.101},{'spacing':False},{'spacing':'$F'},{'planes':'custom'},{'script':'x'}):
   with self.assertRaises(ValueError):validate_graph(job('uvunwrap',params))
 def test_unwrap_work_budget_and_second_input(self):
  self.assertEqual(validate_graph(job('uvunwrap',rows=45))['projected_points'],2025)
  with self.assertRaises(ValueError):validate_graph(job('uvunwrap',rows=46))
  v=job('uvunwrap');v['connections'].append({'src':'g','dst':'u','input':1})
  with self.assertRaises(ValueError):validate_graph(v)
 def test_input_required(self):
  for kind in ('texture','uvunwrap'):
   v=job(kind);v['connections']=[]
   with self.assertRaises(ValueError):validate_graph(v)
 def test_uv_nodes_exposed_in_mcp_schema(self):
  from production_adapter import input_schema
  names={item['properties']['type']['enum'][0] for item in input_schema()['properties']['nodes']['items']['oneOf']};self.assertTrue({'texture','uvunwrap'}.issubset(names))
if __name__=='__main__':unittest.main()
