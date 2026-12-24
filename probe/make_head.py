# python make_head.py <production folder> <out.glb>: a generic skinned ball with two bones. Its polygons differ from the
# sculpted ball (rings along X, triangles), its uv seam and poles have several vertices in one place, as any GLB has.
import math, sys
sys.path.insert(0, sys.argv[1])
import glb_io
RINGS, SIDES, R = 36, 44, .5
at = lambda y: (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., y, 0., 1.)
pos, nor, uvs, joints, weights, index = [], [], [], [], [], []
for i in range(RINGS + 1):
    for k in range(SIDES + 1):
        a, b = math.pi * i / RINGS, 2 * math.pi * (k % SIDES) / SIDES
        n = (math.cos(a), math.sin(a) * math.cos(b), math.sin(a) * math.sin(b))
        n = tuple(0. if abs(v) < 1e-15 else v for v in n)
        pos += [R * v for v in n]; nor += n; uvs += [k / float(SIDES), i / float(RINGS)]
        t = min(1., max(0., (R * n[1] + .25) / .5)); t = t * t * (3 - 2 * t)
        joints += [0, 1, 0, 0]; weights += [1 - t, t, 0., 0.]
        if i < RINGS and k < SIDES:
            p, q = i * (SIDES + 1) + k, (i + 1) * (SIDES + 1) + k
            index += ([] if i == 0 else [p, q + 1, p + 1]) + ([] if i == RINGS - 1 else [p, q, q + 1])
mesh = {'name': 'head', 'world': None, 'skinned': True, 'positions': pos, 'normals': nor, 'uvs': uvs, 'indices': index,
        'joints': joints, 'weights': weights, 'targets': []}
scene = {'joints': [{'name': 'base', 'parent': None, 'world': at(-.5)}, {'name': 'upper', 'parent': 0, 'world': at(0.)}], 'meshes': [mesh]}
with open(sys.argv[2], 'wb') as f: f.write(glb_io.write_glb(scene))
a, b, c = [pos[3 * v:3 * v + 3] for v in index[3000:3003]]
u, v = [b[i] - a[i] for i in range(3)], [c[i] - a[i] for i in range(3)]
cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
print(len(pos) // 3, len(index) // 3, 'outward' if sum(cross[i] * a[i] for i in range(3)) > 0 else 'INWARD')
