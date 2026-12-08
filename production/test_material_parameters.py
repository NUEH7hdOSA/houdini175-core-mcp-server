import unittest,copy,hashlib,json
import material_pack as pack
from schema import validate_call
BASE={'recipe':'dry_soil_v1','size':128}
DEFAULT_HASHES={'basecolor': 'e6d166e3d2cf58dbc9a5b4bbed64db8fe212a946c4a90ea628825c0c6cde3a59', 'height': '62fe494e9bf6647ce052369a5bd695907e13d2ef4d134d6c95d4710fce7a0f21', 'normal': '54c27033a23caf03740b29ab0d52a0705f920bbfe39277311122bb53a4016cbe', 'roughness': '7825a5bae633be5def7f0ad79c4ce3f10e6a465a04f23dd1fa3f825507bbced5', 'albedo_height': '042f90d33a60f460f6afd26596de2194c30309350c3f8bbc78f3a143c3e75df2', 'normal_roughness': '7e304f751444897c88b0549de815eca7642a7e7c1080d746f4a6280a5f26eafe'}
def settings(**extra):
 value=dict(BASE);value.update(extra);return pack.validate_material(value)
class Tests(unittest.TestCase):
 def test_normalized_defaults_and_no_input_mutation(self):
  raw=dict(BASE);s=pack.validate_material(raw);self.assertEqual(raw,BASE);self.assertEqual(s['seed'],17);self.assertEqual(s['frequency'],10.);self.assertEqual(s['normal_strength'],1.5);self.assertEqual(s['roughness'],.86)
  s['color_low'][0]=1.;self.assertEqual(settings()['color_low'][0],.025)
 def test_exact_parameter_bounds(self):
  self.assertEqual(settings(seed=0,frequency=1,normal_strength=0,roughness=.5)['seed'],0)
  self.assertEqual(settings(seed=65535,frequency=20,normal_strength=3,roughness=.92)['seed'],65535)
 def test_reject_bad_scalar_values(self):
  bad={'seed':[True,1.0,-1,65536,'$F'],'frequency':[True,0,20.1,'sin($F)',float('nan'),float('inf')],'normal_strength':[-.1,3.1,False],'roughness':[.49,.93,float('-inf')]}
  for key,values in bad.items():
   for value in values:
    with self.assertRaises(ValueError):settings(**{key:value})
 def test_palette_rejection(self):
  for low,high in (([0,0],[1,1,1]),([0,0,0,0],[1,1,1]),([True,0,0],[1,1,1]),([0,0,0],[1.1,1,1]),([.5,0,0],[.4,1,1]),([0,0,0],[0,0,0]),([float('nan'),0,0],[1,1,1])):
   with self.assertRaises(ValueError):settings(color_low=low,color_high=high)
 def test_unknown_code_and_path_refused_by_shared_schema(self):
  for key in ('path','code','node','expression','cop_path'):
   args=dict(BASE);args[key]='x'
   with self.assertRaises(ValueError):validate_call('cop2_soil_job',args)
  self.assertEqual(validate_call('cop2_soil_job',dict(BASE,seed=18))['seed'],18)
 def test_defaults_preserve_original_map_bytes(self):
  height=[(x+2*y)/12. for y in range(4) for x in range(4)];maps=pack.build_maps(height,4,settings())
  self.assertEqual({k:hashlib.sha256(bytes(v)).hexdigest() for k,v in maps.items()},DEFAULT_HASHES)
 def test_palette_change_affects_only_color_channels(self):
  h=[(x+y)/6. for y in range(4) for x in range(4)];a=pack.build_maps(h,4,settings());b=pack.build_maps(h,4,settings(color_low=[.01,.03,.01],color_high=[.1,.3,.1]))
  self.assertNotEqual(a['basecolor'],b['basecolor'])
  for name in ('height','normal','roughness','normal_roughness'):self.assertEqual(a[name],b[name])
 def test_roughness_parameter_does_not_recolor_or_change_shape(self):
  h=[.5]*16;a=pack.build_maps(h,4,settings());b=pack.build_maps(h,4,settings(roughness=.5))
  self.assertNotEqual(a['roughness'],b['roughness'])
  for name in ('basecolor','height','normal'):self.assertEqual(a[name],b[name])
 def test_zero_normal_strength_is_flat(self):
  h=[(x+y)/6. for y in range(4) for x in range(4)];maps=pack.build_maps(h,4,settings(normal_strength=0));self.assertEqual(maps['normal'],[128,128,255,255]*16)
 def test_mcp_schema_lists_typed_parameters(self):
  from production_adapter import tools
  schema=next(t['inputSchema'] for t in tools() if t['name']=='cop2_soil_job');self.assertEqual(schema['properties']['seed']['maximum'],65535);self.assertEqual(schema['properties']['color_low']['maxItems'],3);self.assertFalse(schema['additionalProperties'])
 def test_request_size_and_replay_helper(self):
  with self.assertRaises(ValueError):pack.parse_request(' '*32769)
  with self.assertRaises(ValueError):pack.parse_request('{}')
  self.assertEqual(pack.parse_request(json.dumps(BASE))['seed'],17)
  raw=[float((x*7+y*3)%101) for y in range(128) for x in range(128)];a=pack.maps_from_source(raw,settings());b=pack.maps_from_source(raw,settings());self.assertEqual(a,b)


class MaterialStartupVerification(unittest.TestCase):
    def test_worker_receipt_required_before_checking_material_artifacts(self):
        import hashlib
        import json
        from pathlib import Path
        from unittest.mock import patch

        from material_results import BOUND, COP, verify

        job = Path.cwd() / 'isolated-material-job'
        for tool, args in ((COP, {}), (BOUND, {'shape': 'box', 'material': {}})):
            pinned = {'pid': 17, 'cwd': str(job), 'stage': 'before_geometry',
                      'stdin_sha256': hashlib.sha256(json.dumps(args).encode('ascii')).hexdigest(),
                      'effective_temp': {'status': 'match'},
                      'effective_preferences': {'status': 'match'},
                      'python_and_core_match': True}
            for changes, expected in (
                ({}, 'artifact inspection entered'),
                ({'effective_preferences': None}, 'Material worker runtime or isolation not verified'),
                ({'stage': 'after_geometry'}, 'Material worker input evidence differs'),
                ({'pid': 18}, 'Material worker input evidence differs'),
                ({'stdin_sha256': '0' * 64}, 'Material worker input evidence differs'),
            ):
                payload = json.dumps(dict(pinned, **changes)).encode('ascii')
                with self.subTest(tool=tool, changed=changes), \
                        patch('written_obj.read_private', return_value=payload), \
                        patch('material_results.read_private',
                              side_effect=ValueError('artifact inspection entered')) as artifact:
                    with self.assertRaisesRegex(ValueError, expected):
                        verify(job, tool, args, 17)
                    self.assertEqual(artifact.call_count, int(not changes))

if __name__ == "__main__":
    unittest.main()
