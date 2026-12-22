"""Does small geometry survive the scale it is delivered at?

Small pieces are often modelled at a working scale (for example 100 times too large, so that the parameters stay inside
their limits) and scaled down afterwards. sop_graph_job final_check {"scale", "min_size"} names that later scale:
sop_graph_estimate works out the smallest face edge the generator nodes leave at the final size, and the job measures
the cooked output there, with its coordinates rounded to the 32-bit floats a game file stores. assembly_job measures
every part whose own scale is not 1 the same way. The geometry itself is not changed.

A triangle's thickness is its height over its longest edge. Counted are the triangles that are sound at the working
scale but, at the final one, are thinner than min_size or turned by more than TURN degrees by the rounding, and the
separate positions that fall on one another. Python 2.7 and 3, no Houdini imports.
"""
import math
import struct

KEYS = set(('scale', 'min_size'))
MIN_SIZE = 1e-5
SCALE_RANGE = (1e-5, 1e4)
SIZE_RANGE = (1e-9, 1.)
TURN = 5.
EPSILON = 2. ** -23
PLACES = 8
PASS = ('copyxform', 'mirror', 'normal', 'color', 'texture', 'uvunwrap', 'noise_material', 'name', 'merge')
REPORT_KEYS = set(('scale', 'min_size', 'ok', 'final_size', 'triangles', 'thinnest', 'too_small', 'turned', 'collapsed_points',
                   'degenerate_before', 'places'))


def validate_final(value, where='final_check'):
    from input_errors import InputError
    if not isinstance(value, dict) or 'scale' not in value or set(value) - KEYS:
        raise InputError(where, 'takes scale (the uniform scale applied to the result later) and optional min_size (metres)')
    out = {'scale': value['scale'], 'min_size': value.get('min_size', MIN_SIZE)}
    for key, (lo, hi) in (('scale', SCALE_RANGE), ('min_size', SIZE_RANGE)):
        if type(out[key]) not in (int, float) or not lo <= out[key] <= hi:
            raise InputError('%s.%s' % (where, key), 'needs a number from %g to %g' % (lo, hi), allowed_min=lo, allowed_max=hi)
        out[key] = float(out[key])
    return out


def _chord(radius, count):
    return 2. * radius * math.sin(math.pi / count)


def generator_edge(kind, p):
    """The shortest face edge a generator node makes from its parameters, or None when it is not known."""
    if kind == 'box':
        return min(p['size'])
    if kind == 'grid':
        return min(p['size'][0] / (p['cols'] - 1.), p['size'][1] / (p['rows'] - 1.))
    if kind == 'sphere':
        return p['radius'] * min(p['scale']) * min(_chord(math.sin(math.pi / (p['rows'] - 1.)), p['cols']),
                                                   _chord(1., 2. * (p['rows'] - 1.)))
    if kind == 'tube':
        return min(_chord(min(p['radius']), p['cols']), p['height'] / (p['rows'] - 1.))
    if kind == 'torus':
        ring, section = p['radius']
        around = [_chord(ring - section, p['cols'])] if ring > section else []
        return min([_chord(section, p['rows'])] + around)
    return None


def estimate(graph):
    """For sop_graph_estimate: the smallest edge at the final size, and hints where it is below min_size."""
    final = graph['final_check']
    incoming = {}
    for link in graph['connections']:
        incoming.setdefault(link['dst'], []).append(link['src'])
    edges, unknown = {}, []
    for index, node in enumerate(graph['nodes']):
        name, kind, p = node['id'], node['type'], node['params']
        above = [edges[s] for s in incoming.get(name, []) if edges[s] is not None]
        found = min(above) if above else None
        if name not in incoming:
            size = generator_edge(kind, p)
            found = None if size is None else (size, index)
        elif kind == 'xform':
            found = None if found is None else (found[0] * min(p['scale']), found[1])
        elif kind == 'subdivide':
            found = None if found is None else (found[0] / 2. ** p['iterations'], found[1])
        elif kind not in PASS:
            found = None
        if found is None and (name not in incoming or above):
            unknown.append(name)
        edges[name] = found
    found = edges[graph['output']]
    value = dict(final, smallest_edge=None, from_node=None, fits=None, not_estimated=unknown,
                 note='smallest_edge is the shortest face edge of the known generator nodes at the final size, in metres; the '
                      'job measures triangle heights, which can be 0.71 of it, so fits asks for that much more; '
                      'nodes in not_estimated change or make edges in a way that is only measured by the job (final_check '
                      'in its reply).')
    hints = []
    if found is not None:
        value.update(smallest_edge=found[0] * final['scale'], from_node=graph['nodes'][found[1]]['id'],
                     fits=found[0] * final['scale'] * math.sqrt(.5) >= final['min_size'])
        if not value['fits']:
            hints.append({'path': 'nodes[%d].params' % found[1],
                          'hint': 'at the final scale %g the shortest edge of %s is about %.3g m, so its triangles can be thinner than min_size %g: use '
                                  'fewer rows and cols or a larger size' % (final['scale'], value['from_node'],
                                                                           value['smallest_edge'], final['min_size'])})
    return value, hints


def _rounded(values):
    packed = '<%df' % len(values)
    return struct.unpack(packed, struct.pack(packed, *values))


def _triangle(P, a, b, c):
    """(thickness, normal) of the triangle of three point numbers; the normal is not unit length."""
    a, b, c = P[3 * a:3 * a + 3], P[3 * b:3 * b + 3], P[3 * c:3 * c + 3]
    u, v = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    longest = max(sum(x * x for x in u), sum(x * x for x in v), sum((b[k] - c[k]) ** 2 for k in range(3)))
    return (math.sqrt(sum(x * x for x in n)) / math.sqrt(longest) if longest else 0.), n


def measure(polygons, P, final):
    """The report for polygons (lists of point numbers) with flat positions P, scaled about the origin."""
    scale, limit = final['scale'], final['min_size']
    small = _rounded([v * scale for v in P])
    sound = 4. * EPSILON * max([abs(v) for v in P] or [0.])
    turn = math.cos(math.radians(TURN))
    count = degenerate = thin = turned = 0
    thinnest, places, used = None, [], set()
    for number, polygon in enumerate(polygons):
        used.update(polygon)
        for i in range(1, len(polygon) - 1):
            corners = (polygon[0], polygon[i], polygon[i + 1])
            count += 1
            before, n = _triangle(P, *corners)
            if before <= sound:
                degenerate += 1
                continue
            after, m = _triangle(small, *corners)
            thinnest = after if thinnest is None else min(thinnest, after)
            length = math.sqrt(sum(x * x for x in n)) * math.sqrt(sum(x * x for x in m))
            bad = after < limit
            swung = length > 0. and sum(x * y for x, y in zip(n, m)) / length < turn
            thin += bad
            turned += swung
            if (bad or swung) and len(places) < PLACES:
                places.append({'primitive': number, 'thickness': after, 'position': [small[3 * corners[0] + k] for k in range(3)]})
    first = dict((tuple(P[3 * p:3 * p + 3]), p) for p in used)
    collapsed = len(first) - len(set(tuple(small[3 * p:3 * p + 3]) for p in first.values()))
    size = [max(small[3 * p + k] for p in used) - min(small[3 * p + k] for p in used) for k in range(3)] if used else [0.] * 3
    return {'scale': scale, 'min_size': limit, 'ok': not (thin or turned or collapsed), 'final_size': size, 'triangles': count,
            'thinnest': thinnest, 'too_small': int(thin), 'turned': int(turned), 'collapsed_points': collapsed,
            'degenerate_before': degenerate, 'places': places}


def measure_geometry(geo, final):
    """measure() for a cooked hou.Geometry; only closed polygons have faces to lose."""
    polygons = []
    for prim in geo.prims():
        if prim.type().name() == 'Polygon' and prim.isClosed():
            polygons.append([v.point().number() for v in prim.vertices()])
        else:
            polygons.append([])
    return measure(polygons, geo.pointFloatAttribValues('P'), final)


def check_claim(claimed, final):
    """Parent: the worker's report belongs to this request and does not contradict itself."""
    if not isinstance(claimed, dict) or set(claimed) != REPORT_KEYS or claimed['scale'] != final['scale'] \
            or claimed['min_size'] != final['min_size'] \
            or claimed['ok'] is not (not (claimed['too_small'] or claimed['turned'] or claimed['collapsed_points'])) \
            or (claimed['thinnest'] is not None and (claimed['thinnest'] < final['min_size']) != bool(claimed['too_small'])):
        raise ValueError('The final scale check differs from the request')
    return claimed


def verified_final(request, report):
    """Parent: the final_check of a sop_graph_job report, or None when none was asked for."""
    import json
    wanted, claimed = json.loads(request).get('final_check'), report.get('final_check')
    if wanted is None:
        if claimed is not None:
            raise ValueError('Final scale check without a request for it')
        return None
    return check_claim(claimed, validate_final(wanted))


def final_schema():
    return {'type': 'object', 'required': ['scale'], 'additionalProperties': False,
            'description': 'for small pieces modelled at a larger working scale: the uniform scale the result gets later. The '
                           'estimate gives the smallest edge at that size; the job measures the output there in 32-bit floats '
                           '(reply final_check: ok, thinnest, too_small, turned, collapsed_points). The files keep the '
                           'working scale',
            'properties': {'scale': {'type': 'number', 'minimum': SCALE_RANGE[0], 'maximum': SCALE_RANGE[1]},
                           'min_size': {'type': 'number', 'minimum': SIZE_RANGE[0], 'maximum': SIZE_RANGE[1], 'default': MIN_SIZE,
                                        'description': 'metres: a face thinner than this at the final size counts as lost'}}}
