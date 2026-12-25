"""Bounded simulation SOPs for sop_graph_job: sim_cloth, sim_softbody (cloth skin plus pressure, or
plus interior struts for a filled, gummy-like body), sim_grains
(sand-like grains filling the input, delivered as small octahedra), sim_solver (a Solver SOP with fixed steps) and
sim_rigid (packed rigid bodies in a Solver SOP, see rigid_vex.py).

Python 2.7 and 3, no Houdini imports.  Each request node becomes one SOP subnet whose fixed inner network is
listed by inner_nodes(); the worker builds it from that list and checks the reopened HIP against the same list.
Input 0 is the geometry to simulate, optional input 1 a static collider.  A Time Shift at the end of the subnet
cooks the simulation to `frame`, so the job output is the simulated shape at that frame.

Houdini Core 17.5 refuses every edit of a DOP Network (Bullet rigid bodies and Pyro smoke need one), while the
Vellum SOPs and the Solver SOP run there.  Rigid bodies therefore stay in SOPs: the pieces go through a Pack SOP and
a Solver SOP moves each packed primitive with fixed, server-written VEX.
"""
import json
import math
import re

from cloth_vex import (FLIP, HOLD, IDS, LOWER, MARK_SOFT, PIN_STIFFNESS, SOFT_GROUP, SOFTEN, SOURCE, SPLIT, TURN,
                       WEIGHT, check_code, layer_code, rest_code, snap_code, spread_code, strength_code)
from body_report import valid_body
from cloth_report import valid_report, valid_seconds
from rigid_vex import NAME_PIECES, PENETRATION_TOLERANCE, SHAPE, end_check_code, mark_code, setup_code, step_code

from sculpt_spec import KINDS as SCULPT_KINDS
from shape_keys import KINDS as SHAPE_KINDS
from part_labels import KINDS as LABEL_KINDS
SIM_KINDS = ('sim_cloth', 'sim_softbody', 'sim_grains', 'sim_solver', 'sim_rigid')
from sop_catalog import GROUP_MAKERS as PIN_GROUP_MAKERS
KEEP_PATTERN = r'^([A-Za-z_][A-Za-z0-9_]{0,47}( [A-Za-z_][A-Za-z0-9_]{0,47}){0,7})?$'
PIN_ATTRIBUTE = 'stopped'
ATTRIBUTE_PATTERN = r'^([A-Za-z_][A-Za-z0-9_]{0,47})?$'
# How points are held, shared by sim_cloth and sim_solver: pin_strength names a point attribute 0-1 of input 0
# (1 never moves, 0 is free); pin_falloff fades the strength out over that distance around pin_group.
_HOLD = {'pin_group': ('groupref', PIN_GROUP_MAKERS, 'optional', ''), 'pin_strength': ('text', 48, ATTRIBUTE_PATTERN, ''),
         'pin_falloff': ('float', 0, 5, 0.), 'keep_attributes': ('text', 400, KEEP_PATTERN, '')}
INTERIORS = ('pressure', 'struts')
STRUT_KEYS = ('strut_stiffness', 'struts_per_point', 'strut_damping')
SUBDIVISIONS = ('none', 'catmull', 'loop')
# Post-Process growth bounds: one subdivision level makes at most about 6x the points (a closed triangle mesh:
# points + edges + faces), thickening at most 3x (two layers plus the border points of the side walls).
SUBDIVIDE_GROWTH = 6
THICKEN_GROWTH = 3
_COMMON = {'frame': ('int', 2, 120, 48), 'ground': ('int', 0, 1, 1), 'substeps': ('int', 1, 5, 2)}
PARAMS = {
    # pin_group: an upstream group_* node whose points (a primitive group gives its points) stay where they are;
    # keep_attributes: up to 8 more point attribute names carried through the solver (boneCapture, name...).
    # attach_group: points held to the nearest place on the collider (input 1) by Vellum attach constraints;
    # stitch_group / stitch_target: each stitch_group point is tied to the nearest stitch_target point, at
    # stitch_rest_scale x their starting distance (1 keeps the gap, 0 pulls the seam shut).
    # drape 1: Vellum Drape instead of the Vellum Solver, a slowed solve (time scale .2) that settles the cloth gently.
    # subdivide / subdivide_depth, smooth and thicken: Vellum Post-Process on the end frame (smooth: spatial blur,
    # thicken: extrude by thickness x thicken, 0 = off); vertex normals (cusp 60 degrees) are then rebuilt.
    # proxy_points: solve a light copy of the cloth with at most that many points, shared out over its connected parts,
    # and carry every input point along on the nearest light triangle of its part (0 = solve the input itself).
    # seam_distance: points of two parts this close at the start are a seam, whose gap at the end is reported.
    'sim_cloth': dict(_COMMON, proxy_points=('int', 0, 4000, 0), seam_distance=('float', .00001, .1, .0005),
                      bend_stiffness=('float', .0001, 100, .1), thickness=('float', .001, .2, .01),
                      self_collisions=('int', 0, 1, 1), pin_group=_HOLD['pin_group'],
                      pin_strength=_HOLD['pin_strength'], pin_falloff=_HOLD['pin_falloff'],
                      keep_attributes=_HOLD['keep_attributes'],
                      attach_group=('groupref', PIN_GROUP_MAKERS, 'optional', ''),
                      stitch_group=('groupref', PIN_GROUP_MAKERS, 'optional', ''),
                      stitch_target=('groupref', PIN_GROUP_MAKERS, 'optional', ''),
                      stitch_rest_scale=('float', 0, 1, 1.), drape=('int', 0, 1, 0),
                      subdivide=('enum', SUBDIVISIONS, None, 'none'), subdivide_depth=('int', 1, 2, 1),
                      smooth=('float', 0, 2, 0.), thicken=('float', 0, 4, 0.)),
    # interior 'pressure': a hollow skin whose rest volume pressure scales (1 keeps the shape, above 1 inflates it,
    # below 1 lets it sag), so it bounces like a ball of air.  interior 'struts': Vellum struts, distance constraints
    # cast inward from each point through the body, hold the inside like a filled gummy.  In Core 17.5.460 a
    # 642-point sphere dropped with strut_stiffness 30, 1 strut per point and damping .1 squashed about 11% on landing
    # and settled back to about 96% of its height; stiffness 1000 barely deforms, 1-10 stays squashed.
    # pin_group, pin_strength and pin_falloff hold part of the skin while it hangs or is pressed, as in sim_cloth.
    'sim_softbody': dict(_COMMON, bend_stiffness=('float', .0001, 100, 1.), pressure=('float', .5, 3, 1.),
                         thickness=('float', .001, .2, .01), interior=('enum', INTERIORS, None, 'pressure'),
                         strut_stiffness=('float', 1, 10000, 30.), struts_per_point=('int', 1, 4, 1),
                         strut_damping=('float', 0, 1, .1), self_collisions=('int', 0, 1, 1), **_HOLD),
    'sim_grains': dict(_COMMON, grain_size=('float', .02, .5, .1)),
    # Solver SOP: each frame applies the same fixed steps to the previous frame's shape (per-frame amounts).
    # Then, each frame: stretch_iterations rounds of edge-length correction towards the rest shape (input 2, else the
    # start) and of pushing points collide_gap out of the lower layer (input 1); points deeper than collide_depth stay.
    'sim_solver': dict(_HOLD, frame=('int', 2, 120, 48), translate=('v3', -1, 1, [0., 0., 0.]),
                       rotate=('v3', -30, 30, [0., 0., 0.]), scale=('float', .9, 1.1, 1.),
                       smooth=('float', 0, 5, 0.), push=('float', -.05, .05, 0.),
                       collide_gap=('float', .0001, .2, .002), collide_depth=('float', .001, 1, .05),
                       stretch_iterations=('int', 0, 50, 0), stretch_strength=('float', .01, 1, 1.)),
    # Packed rigid bodies: pieces are connected parts or name values; static_group pieces never move and
    # sphere_group pieces collide as bounding spheres (the rest as oriented bounding boxes).
    'sim_rigid': {'frame': ('int', 2, 120, 48), 'substeps': ('int', 1, 10, 4), 'ground': ('int', 0, 1, 1),
                  'gravity': ('float', 0, 20, 9.81), 'density': ('float', 1, 20000, 1000.),
                  'bounce': ('float', 0, 1, .2), 'friction': ('float', 0, 2, .6),
                  'initial_velocity': ('v3', -20, 20, [0., 0., 0.]),
                  'pieces': ('enum', ('connected', 'name'), None, 'connected'),
                  'static_group': ('groupref', PIN_GROUP_MAKERS, 'optional', ''),
                  'sphere_group': ('groupref', PIN_GROUP_MAKERS, 'optional', '')},
}
MAX_SIM_POINTS = {'sim_cloth': 4000, 'sim_softbody': 4000, 'sim_grains': 5000, 'sim_solver': 10000, 'sim_rigid': 20000}
# sim_rigid cost grows with pieces x frame x substeps (pairs are tested within a bounding-sphere distance):
# 200 Voronoi pieces x 48 frames x 4 substeps took about 12 s in Core 17.5.460, 200 x 120 x 10 about 64 s.
MAX_RIGID_PIECES = 200
MAX_RIGID_WORK = 120000
# Contact report, shared by every kind in CONTACT_KINDS: contacts are the pairs [a, b] (sorted within the pair and
# overall) that touched during the simulation, first_contact_frames the first frame of each in the same order, at most
# MAX_CONTACTS (contacts_truncated when contact_count is larger), end_intersections how much still interpenetrates at
# the end frame, 0 = nothing (sim_rigid: the pairs, ground and collider included, that cut deeper than
# rigid_vex.PENETRATION_TOLERANCE, touching faces do not count; sim_softbody: Intersection Analysis points against
# the collider).  Names are a piece name, 'ground' or COLLIDER_PART.
CONTACT_SUMMARY_KEYS = ('contact_count', 'contacts', 'contacts_truncated', 'first_contact_frames', 'end_intersections')
CONTACT_KINDS = ('sim_rigid', 'sim_softbody')
# sim_softbody: a body resting on a flat face is exactly thickness away; on edges and curved parts 1-2x thickness
# (Core 17.5.460), so a point within CONTACT_REACH x thickness of a collider face touches it.
CONTACT_REACH = 2.0
MAX_CONTACTS = 500
MAX_CONTACT_NAME = 64
COLLIDER_PART = 'collider'
# max_penetration: the deepest sample (m) of any piece inside another piece, below the ground or behind the collider
# at the end frame, also when it is within the tolerance.
RIGID_SUMMARY_KEYS = ('pieces', 'moving', 'max_penetration')
MAX_PENETRATION = 1e6
RIGID_MOVING_SPEED = 0.05  # m/s; a piece faster than this at the end frame counts as still moving
# Fixed children Houdini puts inside a Solver SOP, by path relative to it; sim_solver adds its steps to 'd/s' only.
SOLVER_DEFAULTS = {'': ('d', 'null1', 'null2', 'null3', 'null4'), 'd': ('emptyobject1', 'sopgeo1', 's'),
                   'd/s': ('Prev_Frame', 'Input_1', 'Input_2', 'Input_3', 'Input_4')}
MAX_SOLVER_WORK = 600000
# With a lower layer, edge correction or pins: points x frame x iterations of the fixed VEX step.
MAX_LAYER_WORK = 1500000
MAX_PROXY_INPUT = 20000  # points of the cloth a proxy stands in for
REPORT_KINDS = ('sim_cloth', 'sim_solver')  # their summary has 'cloth' (cloth_report.py), sim_softbody's has 'body' (body_report.py)
# These also give 'seconds' and 'reload_difference': how far (m) any point lay from its place when the saved HIP was opened
# again and solved a second time; beyond MAX_RELOAD_DIFFERENCE the job stops.
TIMED_KINDS = REPORT_KINDS + ('sim_softbody',)
MAX_RELOAD_DIFFERENCE = 1e-4
CLOTH_CHECK_DEPTH = .05  # m: a cloth point behind the collider's nearest face and closer than this is inside it
MAX_GRAINS = 2000
GRAIN_SHAPE_POINTS = 6  # one octahedron per grain
# Cost grows with points x frames; 900 points x 48 frames over a sphere took about 7 s in Core 17.5.460.
MAX_WORK = 150000
# 1109 grains x 48 frames took about 4 s; every frame up to 120 stays within this.
MAX_GRAIN_WORK = MAX_GRAINS * 120
MAX_COLLIDER_POINTS = 5000
MAX_SIMS = 2
KEEP_POINT = '* ^N ^uv ^Cd'
KEEP_VERTEX = '* ^N ^uv ^Cd'
SUMMARY_KEYS = ('id', 'type', 'frame', 'points', 'bounds_min', 'bounds_max')
RIGID_TRANSFER = 'rb_piece rb_sphere rb_static rb_frame rb_half rb_boxcenter'



def has_simulation(args):
    """Raw request check used to give simulation jobs the long worker timeout."""
    nodes = args.get('nodes') if isinstance(args, dict) else None
    return isinstance(nodes, list) and any(isinstance(n, dict) and n.get('type') in SIM_KINDS for n in nodes)


def has_post(params):
    """sim_cloth asks for Vellum Post-Process (subdivision, smoothing or thickening)."""
    return bool(params) and (params.get('subdivide', 'none') != 'none' or params.get('smooth', 0) > 0
                             or params.get('thicken', 0) > 0)


def holds(params):
    """Strengths between free and fixed are asked for."""
    return bool(params.get('pin_strength') or params.get('pin_falloff', 0) > 0)


def layered(params, collider):
    """sim_solver needs its fixed VEX step after the per-frame steps."""
    return bool(collider or params['stretch_iterations'] or params.get('pin_group') or params.get('pin_strength'))


def solved_points(params, points):
    """Points Vellum solves for a cloth input of that many points."""
    return min(points, params['proxy_points']) if params.get('proxy_points') else points


def output_points(kind, points, params=None):
    """Projected points (an upper bound with Post-Process) a simulation node delivers from its input's points."""
    if kind == 'sim_grains':
        return MAX_GRAINS * GRAIN_SHAPE_POINTS
    if kind == 'sim_cloth' and params:
        if params.get('subdivide', 'none') != 'none':
            points *= SUBDIVIDE_GROWTH ** params.get('subdivide_depth', 1)
        if params.get('thicken', 0) > 0:
            points *= THICKEN_GROWTH
    return points


def check_sim(kind, params, points, collider=False):
    """Schema side: points is the projected input point count."""
    if params.get('pin_falloff', 0) > 0 and not params.get('pin_group'):
        raise ValueError('pin_falloff fades out around pin_group: name an upstream group node there')
    if kind == 'sim_softbody':
        defaults = PARAMS[kind]
        if params['interior'] == 'struts' and params['pressure'] != defaults['pressure'][3]:
            raise ValueError("sim_softbody interior 'struts' fills the body without pressure; leave pressure at 1")
        if params['interior'] == 'pressure' and any(params[k] != defaults[k][3] for k in STRUT_KEYS):
            raise ValueError("strut_stiffness, struts_per_point and strut_damping need sim_softbody interior 'struts'")
    if kind in ('sim_cloth', 'sim_softbody') and (params.get('pin_group') or params.get('pin_strength')) and params['self_collisions']:
        # Core 17.5.460: pinned cloth with self collisions did not cook to the same shape again from the saved HIP, and a
        # pinned soft body that folded onto itself came back up to 7.9 mm apart.
        raise ValueError('%s with pin_group or pin_strength needs self_collisions 0 (pinned shapes with self collisions do not '
                         'solve the same again from the saved HIP)' % kind)
    if kind == 'sim_cloth':
        _check_cloth(params)
        if params['proxy_points']:
            if points > MAX_PROXY_INPUT:
                raise ValueError('sim_cloth proxy_points stands in for at most %d points; its input projects %d'
                                 % (MAX_PROXY_INPUT, points))
            points = solved_points(params, points)
    if points > MAX_SIM_POINTS[kind]:
        raise ValueError('%s simulates at most %d points; its input projects %d' % (kind, MAX_SIM_POINTS[kind], points))
    if kind == 'sim_rigid':
        return  # the piece count is only known when the pieces cook; the worker checks it before any frame is solved
    if kind == 'sim_solver':
        if points * params['frame'] > MAX_SOLVER_WORK:
            raise ValueError('sim_solver points x frame must stay within %d (%d x %d asked)'
                             % (MAX_SOLVER_WORK, points, params['frame']))
        rounds = max(1, params['stretch_iterations'])
        if layered(params, collider) and points * params['frame'] * rounds > MAX_LAYER_WORK:
            raise ValueError('sim_solver points x frame x stretch_iterations must stay within %d (%d x %d x %d asked)'
                             % (MAX_LAYER_WORK, points, params['frame'], rounds))
    elif kind == 'sim_grains':
        if MAX_GRAINS * params['frame'] > MAX_GRAIN_WORK:
            raise ValueError('sim_grains runs at most %d frames' % (MAX_GRAIN_WORK // MAX_GRAINS))
    elif points * params['frame'] > MAX_WORK:
        raise ValueError('%s points x frame must stay within %d (%d x %d asked)' % (kind, MAX_WORK, points, params['frame']))


def _check_cloth(params):
    defaults = PARAMS['sim_cloth']
    if bool(params.get('stitch_group')) != bool(params.get('stitch_target')):
        raise ValueError('sim_cloth stitch_group and stitch_target go together: name both upstream group nodes')
    if params.get('stitch_group') and params['stitch_group'] == params['stitch_target']:
        raise ValueError('sim_cloth stitch_group and stitch_target must be two different groups')
    if not params.get('stitch_group') and params['stitch_rest_scale'] != defaults['stitch_rest_scale'][3]:
        raise ValueError('stitch_rest_scale needs stitch_group and stitch_target')
    if params['subdivide'] == 'none' and params['subdivide_depth'] != defaults['subdivide_depth'][3]:
        raise ValueError("subdivide_depth needs subdivide 'catmull' or 'loop'")
    if params['proxy_points'] and has_post(params):
        raise ValueError('sim_cloth proxy_points delivers the input points in place; use subdivide, smooth and thicken on '
                         'nodes after it')
    if params['proxy_points'] and params['proxy_points'] < 50:
        raise ValueError('sim_cloth proxy_points is 0 (off) or 50 to 4000')


def _finite_box(box):
    return (isinstance(box, list) and len(box) == 3
            and all(type(v) in (int, float) and not math.isnan(v) and not math.isinf(v) and abs(v) <= 1e6 for v in box))


def _valid_depth(value):
    return type(value) is float and not math.isnan(value) and 0 <= value <= MAX_PENETRATION


def _label(name):
    return (name or '(unnamed)')[:MAX_CONTACT_NAME]


def rigid_contact_pairs(names, touched):
    """names: piece names by index; touched: [(index a, index b, first frame)] with len(names) for the ground and
    len(names) + 1 for the collider.  The summary's contact keys except end_intersections."""
    label = lambda i: 'ground' if i == len(names) else COLLIDER_PART if i == len(names) + 1 else _label(names[i])
    first = {}
    for a, b, frame in touched:
        pair = tuple(sorted((label(a), label(b))))
        if pair[0] != pair[1]:
            first[pair] = min(frame, first.get(pair, frame))
    pairs = sorted(first)
    kept = pairs[:MAX_CONTACTS]
    return {'contact_count': len(pairs), 'contacts': [list(p) for p in kept], 'contacts_truncated': len(pairs) > len(kept),
            'first_contact_frames': [first[p] for p in kept]}


def contact_pairs(body, touched):
    """sim_softbody. touched: {partner name: first frame}.  The summary's contact keys except end_intersections."""
    first = {}
    for name, frame in touched.items():
        pair = tuple(sorted((body, _label(name))))
        if pair[0] != pair[1]:
            first[pair] = min(frame, first.get(pair, frame))
    pairs = sorted(first)
    kept = pairs[:MAX_CONTACTS]
    return {'contact_count': len(pairs), 'contacts': [list(p) for p in kept], 'contacts_truncated': len(pairs) > len(kept),
            'first_contact_frames': [first[p] for p in kept]}


def valid_contacts(info, frame, body=None):
    """The contact keys of one summary; body, when given, must be in every pair."""
    pairs, frames = info['contacts'], info['first_contact_frames']
    if (type(info['contact_count']) is not int or type(info['contacts_truncated']) is not bool
            or type(info['end_intersections']) is not int or info['end_intersections'] < 0
            or not isinstance(pairs, list) or not isinstance(frames, list) or len(pairs) != len(frames)
            or len(pairs) > MAX_CONTACTS or info['contact_count'] < len(pairs)
            or info['contacts_truncated'] != (info['contact_count'] > len(pairs))):
        return False
    for pair, first in zip(pairs, frames):
        if (not isinstance(pair, list) or len(pair) != 2 or (body is not None and body not in pair)
                or not pair[0] < pair[1]
                or not all(isinstance(n, (str, type(u''))) and 0 < len(n) <= MAX_CONTACT_NAME for n in pair)
                or type(first) is not int or not 1 <= first <= frame):
            return False
    return pairs == sorted(pairs)


def worker_sim_error(stderr):
    """Parent: why the worker stopped at a simulation node (its last line), for the AI to correct the request; else None."""
    lines = [line.strip() for line in (stderr or '').splitlines() if line.strip()]
    match = re.match(r'^ValueError: (simulation node [a-z][a-z0-9_]{0,23}: .*)$', lines[-1]) if lines else None
    return ''.join(c for c in match.group(1) if ' ' <= c <= '~')[:900] if match else None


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
        rigid = node['type'] == 'sim_rigid'
        keys = (SUMMARY_KEYS + (CONTACT_SUMMARY_KEYS if node['type'] in CONTACT_KINDS else ())
                + (RIGID_SUMMARY_KEYS if rigid else ()) + (('cloth',) if node['type'] in REPORT_KINDS else ())
                + (('body',) if node['type'] == 'sim_softbody' else ())
                + (('seconds', 'reload_difference') if node['type'] in TIMED_KINDS else ()))
        if rigid and not (isinstance(info, dict) and set(info) == set(keys) and type(info['pieces']) is int
                          and type(info['moving']) is int and 0 < info['pieces'] <= MAX_RIGID_PIECES
                          and 0 <= info['moving'] <= info['pieces'] and _valid_depth(info['max_penetration'])
                          and (info['end_intersections'] == 0 or info['max_penetration'] > PENETRATION_TOLERANCE)):
            raise ValueError('Simulation summary differs from the request: ' + str(node.get('id')))
        if (not isinstance(info, dict) or set(info) != set(keys) or info['id'] != node['id']
                or info['type'] != node['type'] or info['frame'] != frame or type(info['points']) is not int
                or not 0 < info['points'] <= output_points(
                    node['type'], MAX_PROXY_INPUT if node.get('params', {}).get('proxy_points') else MAX_SIM_POINTS[node['type']],
                    node.get('params'))
                or not _finite_box(info['bounds_min']) or not _finite_box(info['bounds_max'])):
            raise ValueError('Simulation summary differs from the request: ' + str(node.get('id')))
        if node['type'] in REPORT_KINDS and not valid_report(info['cloth'], frame):
            raise ValueError('Simulation cloth report is not valid: ' + str(node.get('id')))
        if node['type'] == 'sim_softbody' and not valid_body(info['body'], frame, node.get('params', {}).get('interior') == 'struts'):
            raise ValueError('Simulation body report is not valid: ' + str(node.get('id')))
        if node['type'] in TIMED_KINDS and not (valid_seconds(info['seconds']) and _valid_depth(info['reload_difference'])
                                                and info['reload_difference'] <= MAX_RELOAD_DIFFERENCE):
            raise ValueError('Simulation timing or reload check is not valid: ' + str(node.get('id')))
        body = node['id'] if node['type'] == 'sim_softbody' else None
        if node['type'] in CONTACT_KINDS and not valid_contacts(info, frame, body):
            raise ValueError('Simulation contact summary is not valid: ' + str(node.get('id')))
    return claimed


def _solver(p, source, collider, self_collisions=1):
    inputs = [(0, source, 0), (1, source, 1)] + ([(2, 'IN', 1)] if collider else [])
    return ('solver', 'vellumdrape' if p.get('drape') else 'vellumsolver', [('substeps', 'scalar', p['substeps']), ('useground', 'scalar', p['ground']),
                                       ('doselfcollisions', 'scalar', self_collisions)], inputs)


def _skin(p, source='IN'):
    return ('cloth', 'vellumconstraints', [('constrainttype', 'menu', 'cloth'), ('dothickness', 'scalar', 1),
                                           ('thickness', 'scalar', p['thickness']),
                                           ('bendstiffness', 'scalar', p['bend_stiffness'])], [(0, source, 0)])


def _promote(name, group, source):
    """The group becomes a point group in place (a primitive group gives its points)."""
    return (name, 'grouppromote', [('fromtype1', 'menu', 'auto'), ('totype1', 'menu', 'points'), ('group1', 'text', group),
                                   ('newname1', 'text', ''), ('preserve1', 'scalar', 0)], [(0, source, 0)])


def _pins(group):
    """The group's points (promoted in place from primitives when needed) get stopped = 1, which Vellum holds still."""
    return [_promote('pin_points', group, 'IN'),
            ('pin', 'attribcreate::2.0', [('group', 'text', group), ('grouptype', 'menu', 'points'),
                                          ('name1', 'text', PIN_ATTRIBUTE), ('class1', 'menu', 'point'),
                                          ('type1', 'menu', 'int'), ('value1v1', 'scalar', 1.)], [(0, 'pin_points', 0)])]


def keep_pattern(p):
    """attribdelete pattern for points and vertices: N, uv, Cd and the requested names stay."""
    extra = [name for name in (p.get('keep_attributes') or '').split() if name != PIN_ATTRIBUTE]
    if p.get('proxy_points'):
        extra += [name for name in (SOURCE, WEIGHT) if name not in extra]
    return KEEP_POINT + ''.join(' ^' + name for name in extra)


def _wrangle(name, run_over, code, links):
    return (name, 'attribwrangle', [('class', 'menu', run_over), ('snippet', 'text', code)], links)


def _held(p):
    """[nodes that hold points], the last one's output being the geometry to go on with."""
    if not holds(p):
        return _pins(p['pin_group']) if p.get('pin_group') else []
    nodes = [_promote('pin_points', p['pin_group'], 'IN')] if p.get('pin_group') else []
    return nodes + [_wrangle('hold', 'point', strength_code(p), [(0, nodes[-1][0] if nodes else 'IN', 0)])]


def solver_steps(item, collider=False):
    """Nodes inside the Solver SOP's d/s network, after Prev_Frame; the last one is displayed.
    Every step keeps the point count.  Input_2 is the Solver SOP's input 1 (the sim_rigid collider)."""
    p = item['params']
    if item['type'] == 'sim_rigid':
        return [('rigid', 'attribwrangle', [('class', 'menu', 'detail'), ('snippet', 'text', step_code(p))],
                 [(0, 'Prev_Frame', 0)] + ([(1, 'Input_2', 0)] if collider else []))]
    return [('step', 'xform', [('tx', 'scalar', p['translate'][0]), ('ty', 'scalar', p['translate'][1]),
                               ('tz', 'scalar', p['translate'][2]), ('rx', 'scalar', p['rotate'][0]),
                               ('ry', 'scalar', p['rotate'][1]), ('rz', 'scalar', p['rotate'][2]),
                               ('scale', 'scalar', p['scale'])], [(0, 'Prev_Frame', 0)]),
            ('relax', 'smooth::2.0', [('strength', 'scalar', p['smooth'])], [(0, 'step', 0)]),
            ('push', 'peak', [('dist', 'scalar', p['push'])], [(0, 'relax', 0)])] + ([
                _wrangle('layer', 'detail', layer_code(p, collider),
                         [(0, 'push', 0), (1, 'Prev_Frame', 0)] + ([(2, 'Input_2', 0)] if collider else []))]
                if layered(p, collider) else [])


def _rigid(p, collider):
    """Pieces get a name and flags, one oriented box each, are packed by name and set up for the step."""
    pieces = [('piece_ids', 'connectivity', [('connecttype', 'menu', 'prim'), ('attribname', 'text', 'class')],
               [(0, 'IN', 0)])] if p['pieces'] == 'connected' else []
    wrangle = lambda name, run_over, code, source: (name, 'attribwrangle', [('class', 'menu', run_over),
                                                                           ('snippet', 'text', code)], [(0, source, 0)])
    return pieces + [
        wrangle('mark', 'primitive', mark_code(p), pieces[0][0] if pieces else 'IN'),
        wrangle('shape', 'detail', SHAPE, 'mark'),
        ('pack', 'pack', [('packbyname', 'scalar', 1), ('nameattribute', 'text', 'rb_piece'), ('pivot', 'menu', 'centroid'),
                          ('transfer_attributes', 'text', RIGID_TRANSFER), ('transfer_groups', 'text', '')],
         [(0, 'shape', 0)]),
        wrangle('setup', 'detail', setup_code(p), 'pack'),
        ('solver', 'solver', [('startframe', 'scalar', 1.), ('substep', 'scalar', 1)],
         [(0, 'setup', 0)] + ([(1, 'IN', 1)] if collider else []))]


def _cloth(p, collider):
    """[pins] -> [point groups for attach / stitch] -> [proxy] -> cloth -> [attach] -> [stitch] -> solver (or drape)."""
    nodes = _held(p)
    source = nodes[-1][0] if nodes else 'IN'
    for name, key in (('attach_points', 'attach_group'), ('stitch_points', 'stitch_group'),
                      ('stitch_target_points', 'stitch_target')):
        if p.get(key):
            nodes.append(_promote(name, p[key], source))
            source = name
    if p.get('proxy_points'):
        # The proxy keeps some of the input's own points (cloth_id says which), so each one stands for itself.
        nodes += [_wrangle('ids', 'point', IDS, [(0, source, 0)]),
                  ('parts', 'connectivity', [('connecttype', 'menu', 'prim'), ('attribname', 'text', 'cloth_part')], [(0, 'ids', 0)]),
                  ('triangles', 'divide', [('convex', 'scalar', 1), ('usemaxsides', 'scalar', 1), ('numsides', 'scalar', 3)],
                   [(0, 'parts', 0)]),
                  ('proxy', 'polyreduce::2.0', [('target', 'menu', 'pt_count'), ('finalcount', 'scalar', p['proxy_points']),
                                                ('originalpoints', 'scalar', 1), ('preservequads', 'scalar', 0),
                                                ('equalizelengths', 'scalar', .001)], [(0, 'triangles', 0)]),
                  _wrangle('snap', 'point', snap_code(p), [(0, 'proxy', 0), (1, 'parts', 0)]),
                  _wrangle('swap', 'detail', FLIP, [(0, 'snap', 0)]),
                  _wrangle('split', 'primitive', SPLIT, [(0, 'swap', 0)])]
        source = 'split'
    if holds(p):
        nodes.append(_wrangle('soft_points', 'point', MARK_SOFT, [(0, source, 0)]))
        source = 'soft_points'
    nodes.append(_skin(p, source))
    source = 'cloth'
    if p.get('attach_group') and collider:
        nodes.append(('attach', 'vellumconstraints', [('constrainttype', 'menu', 'attach'), ('grouptype', 'menu', 'points'),
                                                      ('group', 'text', p['attach_group'])],
                      [(0, source, 0), (1, source, 1), (2, 'IN', 1)]))
        source = 'attach'
    if p.get('stitch_group'):
        nodes.append(('stitch', 'vellumconstraints', [('constrainttype', 'menu', 'stitch'), ('grouptype', 'menu', 'points'),
                                                      ('group', 'text', p['stitch_group']),
                                                      ('targetgrouptype', 'menu', 'points'),
                                                      ('targetgroup', 'text', p['stitch_target']),
                                                      ('stretchrestscale', 'scalar', p['stitch_rest_scale'])],
                      [(0, source, 0), (1, source, 1)]))
        source = 'stitch'
    return nodes + _soft_pinned(p, source, _solver(p, source, collider, p['self_collisions']))


def _soft_pinned(p, source, solver):
    """The solver, after soft pins on the partly held points when there are any."""
    nodes = []
    if holds(p):
        nodes = [('soft_pins', 'vellumconstraints', [('constrainttype', 'menu', 'pin'), ('pintype', 'menu', 'soft'),
                                                      ('pinrotation', 'menu', 'none'),
                                                      ('grouptype', 'menu', 'points'), ('group', 'text', SOFT_GROUP),
                                                      ('stretchstiffness', 'scalar', PIN_STIFFNESS)],
                   [(0, source, 0), (1, source, 1)]),
                 _wrangle('soften', 'primitive', SOFTEN, [(0, 'soft_pins', 1), (1, 'soft_pins', 0)])]
        solver = solver[:3] + ([(0, 'soft_pins', 0), (1, 'soften', 0)] + solver[3][2:],)
    return nodes + [solver]


def _post(p):
    """Vellum Post-Process on the end-frame shape (input 0 only), then vertex normals for the new surface."""
    return [('post', 'vellumpostprocess', [('spatialblur', 'scalar', p['smooth']), ('subdivide', 'menu', p['subdivide']),
                                           ('depth', 'scalar', p['subdivide_depth']),
                                           ('doextrude', 'scalar', 1 if p['thicken'] > 0 else 0),
                                           ('extrude_scale', 'scalar', p['thicken'] if p['thicken'] > 0 else 1.)],
             [(0, 'at_frame', 0)]),
            ('post_normals', 'normal', [('type', 'menu', 'typevertex')], [(0, 'post', 0)])]


def _solver_sop(p, collider, rest):
    """sim_solver: [pins] -> [rest positions] -> Solver SOP, with the lower layer on its input 1."""
    nodes = _held(p)
    source = nodes[-1][0] if nodes else 'IN'
    if nodes and not holds(p):
        nodes.append(_wrangle('hold', 'point', 'f@%s = i@%s;\n' % (HOLD, PIN_ATTRIBUTE), [(0, source, 0)]))
        source = 'hold'
    if p['stretch_iterations']:
        nodes.append(_wrangle('rest', 'point', rest_code(not rest), [(0, source, 0)] + ([(1, 'IN', 2)] if rest else [])))
        source = 'rest'
    if collider:
        nodes.append(_wrangle('lower', 'point', LOWER, [(0, 'IN', 1)]))
    return nodes + [('solver', 'solver', [('startframe', 'scalar', 1.), ('substep', 'scalar', 1)],
                     [(0, source, 0)] + ([(1, 'lower', 0)] if collider else []))]


def _softbody(p, collider):
    """[pins] -> cloth skin -> pressure or struts -> [soft pins] -> solver."""
    nodes = _held(p)
    source = nodes[-1][0] if nodes else 'IN'
    if holds(p):
        nodes.append(_wrangle('soft_points', 'point', MARK_SOFT, [(0, source, 0)]))
        source = 'soft_points'
    nodes.append(_skin(p, source))
    if p['interior'] == 'struts':
        # Struts come out as distance constraints; dampingratio .1 lets the body settle instead of ringing.
        inside = ('struts', 'vellumconstraints', [('constrainttype', 'menu', 'struts'),
                                                  ('strut_constraintsperpt', 'scalar', p['struts_per_point']),
                                                  ('stretchstiffness', 'scalar', p['strut_stiffness']),
                                                  ('stretchdampingratio', 'scalar', p['strut_damping'])],
                  [(0, 'cloth', 0), (1, 'cloth', 1)])
    else:
        inside = ('pressure', 'vellumconstraints', [('constrainttype', 'menu', 'pressure'),
                                                    ('stretchrestscale', 'scalar', p['pressure'])],
                  [(0, 'cloth', 0), (1, 'cloth', 1)])
    return nodes + [inside] + _soft_pinned(p, inside[0], _solver(p, inside[0], collider, p['self_collisions']))


def _simulate(kind, p, collider, rest=False):
    if kind == 'sim_rigid':
        return _rigid(p, collider)
    if kind == 'sim_solver':
        return _solver_sop(p, collider, rest)
    if kind == 'sim_cloth':
        return _cloth(p, collider)
    if kind == 'sim_softbody':
        return _softbody(p, collider)
    grains = ('grains', 'vellumconstraints_grain', [('createpoints', 'scalar', 1), ('grainsize', 'scalar', p['grain_size'])],
              [(0, 'IN', 0)])
    return [grains, _solver(p, 'grains', collider)]


def inner_nodes(item, collider, rest=False):
    """[(name, Houdini type, [(parm, mode, value)], [(input, source, output)])] in build order.
    Source 'IN' is the subnet's own indirect input."""
    kind, p = item['type'], item['params']
    if kind == 'surface_fit':  # not a simulation, but the same kind of fixed subnet (built and observed by sim_build)
        from surface_fit import inner_nodes as fit_nodes
        return fit_nodes(item)
    if kind == 'shape_follow':
        from shape_follow import inner_nodes as follow_nodes
        return follow_nodes(item)
    if kind in SCULPT_KINDS:
        from sculpt_spec import inner_nodes as sculpt_nodes
        return sculpt_nodes(item)
    if kind == 'quad_reduce':
        from quad_reduce import inner_nodes as reduce_nodes
        return reduce_nodes(item)
    if kind in SHAPE_KINDS:
        from shape_keys import inner_nodes as shape_nodes
        return shape_nodes(item, collider)
    if kind in LABEL_KINDS:
        from part_labels import inner_nodes as label_nodes
        return label_nodes(item)
    nodes = _simulate(kind, p, collider, rest) + [
        ('at_frame', 'timeshift', [('method', 'menu', 'byframe'), ('frame', 'scalar', float(p['frame'])),
                                   ('integerframe', 'scalar', 1), ('rangeclamp', 'menu', 'none')], [(0, 'solver', 0)])]
    last = 'at_frame'
    if p.get('proxy_points'):
        nodes += [_wrangle('turn', 'point', TURN, [(0, 'at_frame', 0), (1, 'split', 0)]),
                  _wrangle('spread', 'point', spread_code(p.get('pin_group') or p.get('pin_strength')),
                           [(0, 'parts', 0), (1, 'split', 0), (2, 'turn', 0)])]
        last = 'spread'
    if kind in REPORT_KINDS and collider:
        # Side branch, not part of the output: contacts and crossings of the end shape with the collider.
        reach = CONTACT_REACH * (p['thickness'] if kind == 'sim_cloth' else p['collide_gap'])
        depth = CLOTH_CHECK_DEPTH if kind == 'sim_cloth' else p['collide_depth']
        if kind == 'sim_cloth':
            nodes.append(_wrangle('lower', 'point', LOWER, [(0, 'IN', 1)]))
        nodes.append(_wrangle('end_check', 'detail', check_code(reach, depth), [(0, last, 0), (1, 'lower', 0)]))
    if kind == 'sim_cloth' and has_post(p):
        nodes += _post(p)
        last = 'post_normals'
    if kind == 'sim_softbody' and collider:
        # Side branch, not part of the output: each body point gets dist to the nearest collider face and that
        # face's name; the collider is triangulated so Intersection Analysis can name the faces it cuts.
        nodes += [('contact', 'ray', [('method', 'menu', 'minimum'), ('entity', 'menu', 'point'), ('dotrans', 'scalar', 0),
                                      ('putdist', 'scalar', 1), ('getptattribs', 'scalar', 1),
                                      ('ptattribnames', 'text', ''), ('primitiveattribnames', 'text', 'name'),
                                      ('maxraydistcheck', 'scalar', 0)], [(0, 'solver', 0), (1, 'IN', 1)]),
                  ('collider_tris', 'divide', [], [(0, 'IN', 1)]),
                  ('end_check', 'intersectionanalysis', [], [(0, 'at_frame', 0), (1, 'collider_tris', 0)]),
                  _wrangle('lower', 'point', LOWER, [(0, 'IN', 1)]),
                  _wrangle('body_check', 'detail', check_code(CONTACT_REACH * p['thickness'], CLOTH_CHECK_DEPTH),
                           [(0, 'at_frame', 0), (1, 'lower', 0)])]
    if kind == 'sim_rigid':
        # The solver state lives on the packed points, so unpacking without transfers leaves plain pieces.
        # Every piece leaves with a string name (its rb_piece), also when the input name was an integer.
        nodes += [('unpack', 'unpack', [('transfer_attributes', 'text', ''), ('transfer_groups', 'text', '')],
                   [(0, 'at_frame', 0)]),
                  ('drop_name', 'attribdelete', [('ptdel', 'text', ''), ('vtxdel', 'text', ''), ('primdel', 'text', 'name'),
                                                 ('dtldel', 'text', '')], [(0, 'unpack', 0)]),
                  ('piece_name', 'attribwrangle', [('class', 'menu', 'primitive'), ('snippet', 'text', NAME_PIECES)],
                   [(0, 'drop_name', 0)])]
        last = 'piece_name'
        # Side branch, not part of the output: fixed VEX measures how deep pieces still cut into each other, the
        # ground and the collider (touching faces give ~0).
        nodes.append(('end_check', 'attribwrangle', [('class', 'menu', 'detail'), ('snippet', 'text', end_check_code(p))],
                      [(0, 'piece_name', 0)] + ([(1, 'IN', 1)] if collider else [])))
    if kind == 'sim_grains':
        # Grains are points; each becomes an octahedron of radius pscale so the job still returns polygons.
        nodes += [('shape', 'platonic', [('type', 'menu', '2'), ('radius', 'scalar', 1.)], []),
                  ('copy', 'copytopoints', [('pack', 'scalar', 0), ('doattr', 'scalar', 0)],
                   [(0, 'shape', 0), (1, 'at_frame', 0)])]
        last = 'copy'
    # Solver state (v, mass, pscale, rest data...) is dropped so every delivery, GLB included,
    # carries plain geometry: P plus any N, uv and Cd.
    return nodes + [('clean', 'attribdelete', [('ptdel', 'text', keep_pattern(p)), ('vtxdel', 'text', KEEP_VERTEX),
                                               ('primdel', 'text', '* ^name' if kind == 'sim_rigid' else '*'),
                                               ('dtldel', 'text', '*')], [(0, last, 0)]),
                    ('output0', 'output', [], [(0, 'clean', 0)])]
