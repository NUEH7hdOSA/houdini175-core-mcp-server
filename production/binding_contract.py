from material_pack import validate_material

def validate_binding(value):
 if type(value) is not dict or set(value)!=set(('shape','material')) or type(value['shape']) not in (str,type(u'')) or value['shape'] not in ('box','ground'):raise ValueError('Only fixed box/ground and typed material permitted')
 return {'shape':value['shape'],'material':validate_material(value['material'])}
def references():return {'basecolor':'$HIP/basecolor.png','roughness':'$HIP/roughness.png','normal':'$HIP/normal.png'}

def shader_values():return {'basecolor_useTexture': 1, 'basecolor_usePointColor': 0, 'basecolor_textureIntensity': 1.0, 'basecolor_textureWrap': 'repeat', 'basecolor_textureColorSpace': 'auto', 'rough': 1.0, 'rough_useTexture': 1, 'rough_textureWrap': 'repeat', 'rough_textureColorSpace': 'linear', 'baseBumpAndNormal_enable': 1, 'baseBumpAndNormal_type': 'normal', 'baseNormal_useTexture': 1, 'baseNormal_colorspace': 'linear', 'baseNormal_vectorSpace': 'uvtangent', 'baseNormal_space': 0, 'baseNormal_flipX': 0, 'baseNormal_flipY': 0, 'baseNormal_scale': 1.0}
