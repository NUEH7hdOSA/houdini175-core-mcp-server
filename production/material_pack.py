"""Own fixed dry-soil mapping. Standard library; no Houdini/vendor imports."""
import math,struct,zlib
NAMES=('basecolor','height','normal','roughness','albedo_height','normal_roughness')
DEFAULTS={'seed':17,'frequency':10.,'color_low':[.025,.014,.006],'color_high':[.14,.073,.027],'normal_strength':1.5,'roughness':.86}
def validate_material(arguments):
 import copy
 if type(arguments) is not dict or not set(('recipe','size')).issubset(arguments) or set(arguments)-set(('recipe','size'))-set(DEFAULTS) or arguments['recipe']!='dry_soil_v1' or type(arguments['size']) is not int or arguments['size']!=128:raise ValueError('Only bounded dry_soil_v1 at 128 square')
 result={'recipe':'dry_soil_v1','size':128}
 for key,(lo,hi,integer) in {'seed':(0,65535,True),'frequency':(1,20,False),'normal_strength':(0,3,False),'roughness':(.5,.92,False)}.items():
  value=arguments.get(key,DEFAULTS[key])
  if type(value) not in ((int,) if integer else (int,float)) or not lo<=value<=hi:raise ValueError('Bounded finite literal parameter required')
  result[key]=int(value) if integer else float(value)
 for key in ('color_low','color_high'):
  value=arguments.get(key,copy.deepcopy(DEFAULTS[key]))
  if type(value) is not list or len(value)!=3 or any(type(c) not in (int,float) or not 0<=c<=1 for c in value):raise ValueError('Linear RGB three finite channels required')
  result[key]=[float(c) for c in value]
 if any(a>b for a,b in zip(result['color_low'],result['color_high'])) or result['color_low']==result['color_high']:raise ValueError('Ordered nonconstant palette required')
 return result
def validate_job(arguments):return validate_material(arguments)['size']
def parse_request(raw):
 import json
 if len(raw)>32768:raise ValueError('Input size limit')
 return validate_material(json.loads(raw))
def maps_from_source(source,settings):
 settings=validate_material(settings);size=settings['size']
 if len(source)!=size*size or any(type(v) not in (int,float) or math.isnan(v) or math.isinf(v) for v in source):raise ValueError('Finite native source samples required')
 lo=min(source);hi=max(source)
 if not hi>lo:raise ValueError('Nonconstant source required')
 half=size//2;idx=list(range(half))+list(reversed(range(half)))
 height=[.08+.84*(source[idx[y]*size+idx[x]]-lo)/(hi-lo) for y in range(size) for x in range(size)]
 return height,build_maps(height,size,settings)

def quantize(v):return int(max(0.,min(1.,v))*255.+0.5)
def srgb(v):return 12.92*v if v<=0.0031308 else 1.055*v**(1./2.4)-0.055
def build_maps(height,size,settings=None):
 settings=validate_material(settings if settings is not None else {'recipe':'dry_soil_v1','size':128})
 if type(size) is not int or not 4<=size<=128 or len(height)!=size*size or any(type(v) not in (int,float) or not 0<=v<=1 for v in height):raise ValueError('Bounded finite height samples required')
 maps=dict((name,[]) for name in NAMES)
 for y in range(size):
  for x in range(size):
   i=y*size+x;h=height[i]
   # Bottom-up samples: +V is up. Tangent-space surface normal is (-dh/du,-dh/dv,+1).
   dx=0. if x in (0,size-1) else (height[i+1]-height[i-1])*settings['normal_strength']
   dy=0. if y in (0,size-1) else (height[i+size]-height[i-size])*settings['normal_strength']
   length=math.sqrt(dx*dx+dy*dy+1.)
   normal=[quantize((-dx/length+1)*.5),quantize((-dy/length+1)*.5),quantize((1./length+1)*.5),255]
   color=[quantize(srgb(a+(b-a)*h)) for a,b in zip(settings['color_low'],settings['color_high'])]+[255]
   grey=[quantize(h)]*3+[255];rough=[quantize(.78+.16*(1-h)+(settings['roughness']-.86))]*3+[255]
   for name,value in (('basecolor',color),('height',grey),('normal',normal),('roughness',rough),('albedo_height',color[:3]+[grey[0]]),('normal_roughness',normal[:3]+[rough[0]])):maps[name].extend(value)
 return maps
def png_scanlines(rgba,size):
 if len(rgba)!=size*size*4:raise ValueError('RGBA shape mismatch')
 if isinstance(rgba,bytearray):  # already bytes: whole rows at once
  return b''.join(b'\x00'+bytes(rgba[y*size*4:(y+1)*size*4]) for y in reversed(range(size)))
 rows=[]
 # COP/HOM are bottom-up; PNG row zero is top. Reverse rows, not the normal green channel.
 for y in reversed(range(size)):rows.append(b'\x00'+struct.pack('%dB'%(size*4),*rgba[y*size*4:(y+1)*size*4]))
 return b''.join(rows)

def write_png(path,rgba,size,color=False):
 def chunk(name,data):return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data)&0xffffffff)
 raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',size,size,8,6,0,0,0))
 if color:raw+=chunk(b'sRGB',b'\x00')
 raw+=chunk(b'IDAT',zlib.compress(png_scanlines(rgba,size),9))+chunk(b'IEND',b'')
 # New exclusive file only, Python 2 compatible.
 import os
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw)


def record_material_report(job, tool, report):
    import hashlib
    import json
    import os
    payload = json.dumps(report, indent=2, allow_nan=False).encode('ascii')
    receipt = {'job': os.path.basename(job), 'worker_pid': os.getpid(), 'tool': tool,
               'report_sha256': hashlib.sha256(payload).hexdigest()}
    for relative, data in [(os.path.join('artifacts', 'RESULT.json'), payload),
                           ('material-result-' + tool + '.json', json.dumps(receipt).encode('ascii'))]:
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0)
        with os.fdopen(os.open(os.path.join(job, relative), flags, 0o600), 'wb') as stream:
            stream.write(data)
