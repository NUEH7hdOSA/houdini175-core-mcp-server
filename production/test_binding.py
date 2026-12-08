import unittest,copy
from binding_contract import validate_binding,references
from schema import validate_call
class Tests(unittest.TestCase):
 def test_normal_space_is_integer_contract(self):
  from binding_contract import shader_values
  self.assertIs(type(shader_values()['baseNormal_space']),int);self.assertEqual(shader_values()['baseNormal_space'],0)
 def test_default_and_typed_material(self):
  v={'shape':'box','material':{'recipe':'dry_soil_v1','size':128,'seed':18}};before=copy.deepcopy(v);out=validate_binding(v);self.assertEqual(v,before);self.assertEqual(out['material']['normal_strength'],1.5);self.assertEqual(out['material']['seed'],18)
 def test_paths_code_and_unapproved_shape_rejected(self):
  for extra in ('path','shader','geometry','job_id','python'):
   v={'shape':'box','material':{'recipe':'dry_soil_v1','size':128},extra:'x'}
   with self.assertRaises(ValueError):validate_binding(v)
  for shape in ('../box','sphere',True):
   with self.assertRaises(ValueError):validate_binding({'shape':shape,'material':{'recipe':'dry_soil_v1','size':128}})
 def test_only_generated_basename_references(self):
  self.assertEqual(references(),{'basecolor':'$HIP/basecolor.png','roughness':'$HIP/roughness.png','normal':'$HIP/normal.png'})
 def test_valid_tool_dispatch_and_rejection_has_no_extra_calls(self):
  from production_adapter import ProductionServer
  calls=[]
  def runner(name,args):calls.append((name,args));return {'verified':True}
  server=ProductionServer(runner);server.handle({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'protocolVersion':'2025-03-26'}});server.handle({'jsonrpc':'2.0','method':'notifications/initialized'})
  args={'shape':'box','material':{'recipe':'dry_soil_v1','size':128}}
  def invoke(v):return server.handle({'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'textured_soil_job','arguments':v}})
  self.assertFalse(invoke(args)['result']['isError']);self.assertEqual(len(calls),1)
  bad=dict(args,path='arbitrary');self.assertIn('error',invoke(bad));self.assertEqual(len(calls),1)
 def test_mcp_schema_and_dispatch(self):
  from production_adapter import ProductionServer,tools
  self.assertIn('textured_soil_job',{v['name'] for v in tools()})
  self.assertEqual(validate_call('textured_soil_job',{'shape':'ground','material':{'recipe':'dry_soil_v1','size':128}})['shape'],'ground')
if __name__=='__main__':unittest.main()
