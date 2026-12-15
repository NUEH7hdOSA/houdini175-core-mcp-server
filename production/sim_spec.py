"""Bounded simulation SOPs for sop_graph_job: sim_cloth (Vellum cloth).

Python 2.7 and 3, no Houdini imports.  Each request node becomes one SOP subnet whose fixed inner network is
listed by inner_nodes(); the worker builds it from that list and checks the reopened HIP against the same list.
Input 0 is the geometry to simulate, optional input 1 a static collider.  A Time Shift at the end of the subnet
cooks the simulation to `frame`, so the job output is the simulated shape at that frame.

Houdini Core 17.5 refuses every edit of a DOP Network (Bullet rigid bodies and Pyro smoke need one), while the
Vellum SOPs run there, so only Vellum-based simulations are offered.
"""
import json
import math

SIM_KINDS = ('sim_cloth',)
PARAMS = {
    'sim_cloth': {'frame': ('int', 2, 120, 48), 'bend_stiffness': ('float', .0001, 100, .1),
                  'thickness': ('float', .001, .2, .01), 'ground': ('int', 0, 1, 1), 'substeps': ('int', 1, 5, 2),
                  'self_collisions': ('int', 0, 1, 1)},
}
MAX_SIM_POINTS = {'sim_cloth': 4000}
# Cost grows with points x frames; 900 points x 48 frames over a sphere took about 7 s in Core 17.5.460.
MAX_WORK = 150000
MAX_COLLIDER_POINTS = 5000
MAX_SIMS = 2
KEEP_POINT = '* ^N ^uv ^Cd'
KEEP_VERTEX = '* ^N ^uv ^Cd'
SUMMARY_KEYS = ('id', 'type', 'frame', 'points', 'bounds_min', 'bounds_max')


def has_simulation(args):
    """Raw request check used to give simulation jobs the long worker timeout."""
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') in SIM_KINDS for n in nodes)


def check_sim(kind, params, points):
    """Schema side: points is the projected input point count."""
    if points > MAX_SIM_POINTS[kind]:
        raise ValueError('%s simulates at most %d points; its input projects %d' % (kind, MAX_SIM_POINTS[kind], points))
    if points * params['frame'] > MAX_WORK:
        raise ValueError('%s points x frame must stay within %d (%d x %d asked)' % (kind, MAX_WORK, points, params['frame']))


def _finite_box(box):
    return (isinstance(box, list) and len(box) == 3
            and all(type(v) in (int, float) and not math.isnan(v) and not math.isinf(v) and abs(v) <= 1e6 for v in box))


def verified_simulations(request, report):
    """The worker's per-simulation summary must name exactly the requested simulation nodes."""
    wanted = [n for n in json.loads(request).get('nodes', []) if n.get('type') in SIM_KINDS]
    claimed = report.get('simulations')
    if not wanted:
        if claimed is not None:
            raise ValueError('Simulation summary without a simulation node')
        return None
    if not isinstance(claimed, list) or len(claimed) != len(wanted):
        raise ValueError('Missing simulation summary')
    for node, info in zip(wanted, claimed):
        frame = node.get('params', {}).get('frame', PARAMS[node['type']]['frame'][3])
        if (not isinstance(info, dict) or set(info) != set(SUMMARY_KEYS) or info['id'] != node['id']
                or info['type'] != node['type'] or info['frame'] != frame or type(info['points']) is not int
                or not 0 < info['points'] <= MAX_SIM_POINTS[node['type']]
                or not _finite_box(info['bounds_min']) or not _finite_box(info['bounds_max'])):
            raise ValueError('Simulation summary differs from the request: ' + str(node.get('id')))
    return claimed


def _cloth(p, collider):
    solver_inputs = [(0, 'cloth', 0), (1, 'cloth', 1)] + ([(2, 'IN', 1)] if collider else [])
    return [('cloth', 'vellumconstraints', [('constrainttype', 'menu', 'cloth'), ('dothickness', 'scalar', 1),
                                            ('thickness', 'scalar', p['thickness']),
                                            ('bendstiffness', 'scalar', p['bend_stiffness'])], [(0, 'IN', 0)]),
            ('solver', 'vellumsolver', [('substeps', 'scalar', p['substeps']), ('useground', 'scalar', p['ground']),
                                        ('doselfcollisions', 'scalar', p['self_collisions'])], solver_inputs)], 'solver'


def inner_nodes(item, collider):
    """[(name, Houdini type, [(parm, mode, value)], [(input, source, output)])] in build order.
    Source 'IN' is the subnet's own indirect input."""
    p = item['params']
    nodes, last = _cloth(p, collider)
    return nodes + [('at_frame', 'timeshift', [('method', 'menu', 'byframe'), ('frame', 'scalar', float(p['frame'])),
                                               ('integerframe', 'scalar', 1), ('rangeclamp', 'menu', 'none')],
                     [(0, last, 0)]),
                    # Solver state (v, mass, pscale, rest data...) is dropped so every delivery, GLB included,
                    # carries plain geometry: P plus any N, uv and Cd.
                    ('clean', 'attribdelete', [('ptdel', 'text', KEEP_POINT), ('vtxdel', 'text', KEEP_VERTEX),
                                               ('primdel', 'text', '*'), ('dtldel', 'text', '*')], [(0, 'at_frame', 0)]),
                    ('output0', 'output', [], [(0, 'clean', 0)])]
