"""How much of a mesh is quads, and how far a light copy is from the shape it came from.

sides() and summary() take plain lists.  POINTS, FACES and LOST are fixed VEX for the three wrangles that find, for every
point and face, the nearest place on the other mesh; summary() turns what they wrote into the report.  Distances go both
ways, so a horn that got lost counts as much as a new bump.  Python 2.7 and 3, no Houdini imports.
"""

DEVIATION = ('max', 'mean', 'max_percent')
SHIFT = ('p95', 'max')

# What a face belongs to besides its shape: material, name and primitive groups, named by geometry 'names'.
BELONGS = r'''function string belongs(int geo; int pr; int names) {
    string key = "";
    foreach (string name; {"shop_materialpath", "name", "path"})
        if (hasprimattrib(names, name)) { string value = prim(geo, name, pr); key += value + "|"; }
    string groups[] = detailintrinsic(names, "primitivegroups");
    foreach (string name; groups) key += inprimgroup(geo, name, pr) ? "1" : "0";
    return key;
}
'''
POINTS = r'''// fixed measuring: point wrangle; input 0 the light mesh, input 1 the shape it came from
f@qr_far = xyzdist(1, @P);
'''
FACES = '// fixed measuring: primitive wrangle; input 0 the light mesh, input 1 the shape it came from\n' + BELONGS + r'''
int corners[] = primvertices(0, @primnum), face = -1;
vector middle = 0, slide = 0, where = 0;
foreach (int corner; corners) { vector place = point(0, "P", vertexpoint(0, corner)); middle += place / len(corners); }
f@qr_far = xyzdist(1, middle, face, where);
i@qr_turned = dot(prim_normal(0, @primnum, {.5, .5, 0}), prim_normal(1, face, where)) < -0.2;
i@qr_other = belongs(0, @primnum, 1) != belongs(1, face, 1);
f@qr_slide = 0;
if (hasvertexattrib(0, "uv") && (hasvertexattrib(1, "uv") || haspointattrib(1, "uv"))) {
    foreach (int corner; corners) { vector uv = vertex(0, "uv", corner); slide += uv / len(corners); }
    vector uv = primuv(1, "uv", face, where);
    slide -= uv;
    slide.z = 0;
    f@qr_slide = length(slide);
}
'''
LOST = r'''// fixed measuring: point wrangle; input 0 the shape before, input 1 the light mesh
f@qr_far = xyzdist(1, @P);
'''


def _r(value):
    return round(float(value), 9)


def sides(faces):
    """{'quads', 'triangles', 'others', 'quad_share'}."""
    quads, triangles = sum(1 for f in faces if len(f) == 4), sum(1 for f in faces if len(f) == 3)
    return {'quads': quads, 'triangles': triangles, 'others': len(faces) - quads - triangles,
            'quad_share': _r(float(quads) / max(1, len(faces)))}


def open_edges(faces):
    """Edges with a face on one side only: holes, cracks and rims."""
    seen = {}
    for f in faces:
        for a, b in zip(f, f[1:] + f[:1]):
            key = (min(a, b), max(a, b))
            seen[key] = seen.get(key, 0) + 1
    return sum(1 for n in seen.values() if n == 1)


def size_of(points):
    """The longest side of the box around the points."""
    return max(max(p[k] for p in points) - min(p[k] for p in points) for k in range(3))


def share_value(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def summary(size, distances, turned, other, slides=None):
    """distances: of both directions, in metres; turned, other: one number per face, not 0 for a face that turned over or lies
    on another material, name or group than the surface under it; slides: uv distance per face, or None without uv."""
    return {'deviation': {'max': _r(max(distances)), 'mean': _r(sum(distances) / len(distances)),
                          'max_percent': _r(100. * max(distances) / size) if size else 0.},
            'flipped_faces': sum(1 for t in turned if t), 'border_mismatch': _r(sum(1 for o in other if o) / float(len(other))),
            'uv_shift': {'p95': _r(share_value(slides, .95)), 'max': _r(max(slides))} if slides else None}
