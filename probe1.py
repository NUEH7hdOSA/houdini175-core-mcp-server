# hython 17.5 probe: hython probe1.py <new output folder>. Writes only there; saves no HIP.
import json, os, struct, sys, time, traceback, zlib
import hou
OUT = sys.argv[1]
LOG = open(os.path.join(OUT, 'probe1_log.txt'), 'w')
def log(*a):
    LOG.write(' '.join(str(x) for x in a) + '\n'); LOG.flush()
def section(f):
    log('=====', f.__name__)
    try: f()
    except: log('FAILED', traceback.format_exc())
def parms(node):
    r = {}
    for t in node.parmTuples():
        pt = t.parmTemplate(); e = {'n': len(t), 'type': pt.type().name()}
        try: e['menu'] = list(pt.menuItems())
        except: pass
        try: e['value'] = [str(x) for x in t.eval()]
        except: pass
        r[t.name()] = e
    return r
net = hou.node('/img').createNode('img', 'probe', run_init_scripts=False)
CAT = hou.nodeTypeCategories()['Cop2'].nodeTypes()
def types():
    log(sorted(CAT)); dump = {'img': parms(net)}
    for k in ('vopcop2gen', 'file', 'vopcop2filter', 'scale', 'reference', 'rop_comp'):
        if k in CAT:
            n = net.createNode(k, 'd_' + k, run_init_scripts=False)
            dump[k] = {'inputs': [CAT[k].minNumInputs(), CAT[k].maxNumInputs()], 'parms': parms(n)}
            n.destroy()
        else: log('no type', k)
    json.dump(dump, open(os.path.join(OUT, 'dump1.json'), 'w'), indent=1, sort_keys=True)
section(types)
CODE = '''function int w_(int a; int n) { return ((a % n) + n) % n; }
function float h_(int x; int y) { vector k = set(float(x) + 0.5, float(y) + 0.5, 3.5); return rand(k); }
int px = w_(int(IX) - 1, int(XRES));
float g[]; resize(g, 2); g[0] = float(px) / 8.0; g[1] = -2.5 + h_(px, int(IY));
R = g[0]; G = g[1]; B = lerp(0.25, 0.75, 0.5); A = 0.5;'''
S = 16
def vop(op, name, code):
    n = net.createNode(op, name, run_init_scripts=False)
    if op == 'vopcop2gen':
        n.parm('overridesize').set(1); n.parmTuple('size').set((S, S))
    log(op, 'children', [(c.name(), c.type().name()) for c in n.children()])
    g, o, s = [n.createNode(k, k + '_vop', run_init_scripts=False) for k in ('global', 'output', 'snippet')]
    log('global out', list(g.outputNames())); log('output in', list(o.inputNames()))
    names = [x for x in ('IX', 'IY', 'XRES', 'YRES', 'R', 'G', 'B', 'A') if x in g.outputNames()]
    for i, x in enumerate(names): s.setInput(i, g, list(g.outputNames()).index(x))
    s.parm('code').set(code)
    log('snippet in', list(s.inputNames()), 'out', list(s.outputNames()))
    for x in ('R', 'G', 'B', 'A'):
        if 'out' + x in s.outputNames(): o.setInput(list(o.inputNames()).index(x), s, list(s.outputNames()).index('out' + x))
    return n
def px(n, x, y, p='C'):
    v = n.allPixels(p); w = n.xRes(); k = len(v) // (w * n.yRes()); i = (y * w + x) * k
    return [round(q, 5) for q in v[i:i + k]]
def generator():
    n = vop('vopcop2gen', 'gen1', CODE); n.cook(force=True)
    log('errors', n.errors(), 'res', n.xRes(), n.yRes(), 'depth', n.depth('C'), n.planes())
    for x, y in ((0, 0), (3, 5), (12, 9)): log((x, y), px(n, x, y), px(n, x, y, 'A'))
section(generator)
def filt():
    n = vop('vopcop2filter', 'fil1', 'R = cinput(0, iplaneindex(0, "C"), 0, 1, int(IX), int(IY), 1);\nG = 2.0;\nB = -1.0;\nA = 3.0;')
    n.parm('maskinput').set(list(n.parm('maskinput').parmTemplate().menuItems()).index('off'))
    n.setInput(0, net.node('gen1')); n.cook(force=True)
    log('errors', n.errors(), 'depth', n.depth('C'), n.depth('A'), px(n, 3, 5), px(n, 3, 5, 'A'))
section(filt)
def png(path, srgb):
    row = b''.join(b'\x00' + b''.join(struct.pack('4B', x * 16, y * 16, 128, 255) for x in range(S)) for y in range(S))
    ch = lambda n, d: struct.pack('>I', len(d)) + n + d + struct.pack('>I', zlib.crc32(n + d) & 0xffffffff)
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', S, S, 8, 6, 0, 0, 0)) + (ch(b'sRGB', b'\x00') if srgb else b'')
                + ch(b'IDAT', zlib.compress(row)) + ch(b'IEND', b''))
def files():
    for srgb in (0, 1):
        p = os.path.join(OUT, 'in%d.png' % srgb).replace('\\', '/'); png(p, srgb)
        n = net.createNode('file', 'f%d' % srgb, run_init_scripts=False)
        names = [q.name() for q in n.parms()]
        log('file-like parms', [q for q in names if 'file' in q.lower() or 'linear' in q.lower() or 'gamma' in q.lower() or 'color' in q.lower() or 'size' in q.lower() or 'fit' in q.lower() or 'depth' in q.lower()])
        n.parm('filename1').set(p)
        for lin in (None, 0, 1):
            if lin is not None and n.parm('linearize') is not None: n.parm('linearize').set(lin)
            n.cook(force=True)
            log('srgb', srgb, 'linearize', lin, n.xRes(), n.yRes(), n.depth('C'), n.planes(), px(n, 8, 15), px(n, 8, 0), n.errors())
        for size in (32, 24):
            n.parm('overridesize').set(1); n.parmTuple('size').set((size, size)); n.cook(force=True)
            log('override', size, n.xRes(), n.yRes(), px(n, 8, size - 1), px(n, size - 1, 0), n.errors())
section(files)
def fast():
    n = net.node('gen1'); n.parmTuple('size').set((1024, 1024)); n.cook(force=True)
    t = time.time(); v = n.allPixels('C'); log('allPixels 1024', time.time() - t, len(v), type(v))
    log('string api', hasattr(n, 'allPixelsAsString'))
    t = time.time(); b = n.allPixelsAsString('C'); log('allPixelsAsString', time.time() - t, len(b), struct.unpack('3f', b[:12]), v[:3])
section(fast)
def menus():
    m = hou.node('/mat').createNode('principledshader::2.0')
    for k in ('basecolor_textureColorSpace', 'rough_textureColorSpace', 'baseNormal_colorspace', 'rough_monoChannel'):
        p = m.parm(k); log(k, p and p.eval(), p and list(p.menuItems()))
section(menus)
def np():
    import numpy; log('numpy', numpy.__version__)
section(np)
log('DONE')
