"""Worker side of the simulation SOPs (Python 2.7, inside hython 17.5): build, check and cook the subnet."""
import time

import hou

import body_report
import cloth_report
from cloth_vex import HOLD
from sim_spec import (MAX_RELOAD_DIFFERENCE, REPORT_KINDS, TIMED_KINDS, COLLIDER_PART, CONTACT_REACH, GRAIN_SHAPE_POINTS, MAX_COLLIDER_POINTS, MAX_GRAINS, MAX_RIGID_PIECES, MAX_RIGID_WORK,
                      MAX_PROXY_INPUT, MAX_SIM_POINTS, RIGID_MOVING_SPEED, SOLVER_DEFAULTS, has_post, inner_nodes, output_points,
                      rigid_contact_pairs, contact_pairs, solver_steps)

STRING = (str, type(u''))


def _set(node, controls):
    for name, mode, value in controls:
        parm = node.parm(name)
        if parm is None:
            raise ValueError('Simulation control missing: %s/%s' % (node.name(), name))
        try:
            if parm.keyframes():
                parm.deleteAllKeyframes()
            if mode == 'menu' and not isinstance(parm.eval(), STRING):
                value = parm.parmTemplate().menuItems().index(value)
            parm.set(value)
        except hou.Error as error:
            raise ValueError('Simulation control %s/%s could not be set: %s' % (node.path(), name, error))


def build_sim(subnet, item, collider, rest=False):
    """Create the fixed inner network of one simulation subnet."""
    indirect = subnet.indirectInputs()
    for name, kind, controls, links in inner_nodes(item, collider, rest):
        node = subnet.createNode(kind, name)
        if node.type().name() != kind:
            raise ValueError('Unexpected simulation node type: ' + node.type().name())
        _set(node, controls)
        for slot, source, output in links:
            if source == 'IN':
                node.setInput(slot, indirect[output])
            else:
                node.setInput(slot, subnet.node(source), output)
    if item['type'] in ('sim_solver', 'sim_rigid'):
        _build_steps(subnet.node('solver'), item, collider)
    subnet.node('output0').setDisplayFlag(True)
    return subnet


def _build_steps(solver, item, collider):
    inner = solver.node('d/s')
    if inner is None:
        raise ValueError('Solver SOP has no d/s network')
    for name, kind, controls, links in solver_steps(item, collider):
        node = inner.createNode(kind, name)
        if node.type().name() != kind:
            raise ValueError('Unexpected solver step type: ' + node.type().name())
        _set(node, controls)
        for slot, source, output in links:
            node.setInput(slot, inner.node(source), output)
    node.setDisplayFlag(True)


def _observe_steps(solver, item, collider):
    steps = solver_steps(item, collider)
    for path, defaults in SOLVER_DEFAULTS.items():
        net = solver.node(path) if path else solver
        names = set(defaults) | (set(s[0] for s in steps) if path == 'd/s' else set())
        if net is None or set(n.name() for n in net.children()) != names:
            raise ValueError('Saved %s solver network changed' % item['id'])
        if path and any(n.isBypassed() for n in net.children()):
            raise ValueError('Saved %s solver node bypassed' % item['id'])
    inner = solver.node('d/s')
    for name, kind, controls, links in steps:
        node = inner.node(name)
        if node.type().name() != kind or node.isHardLocked() or node.isSoftLocked():
            raise ValueError('Saved %s solver step changed: %s' % (item['id'], name))
        for parm_name, mode, expected in controls:
            parm = node.parm(parm_name)
            if parm.isLocked() or parm.keyframes() or not _same(_value(parm, mode), expected):
                raise ValueError('Saved %s solver control changed: %s/%s' % (item['id'], name, parm_name))
        if _wiring(node, []) != sorted(links):
            raise ValueError('Saved %s solver wiring changed: %s' % (item['id'], name))
    if inner.displayNode() is None or inner.displayNode().name() != steps[-1][0]:
        raise ValueError('Saved %s solver output changed' % item['id'])


def _value(parm, mode):
    if mode == 'menu' and not isinstance(parm.eval(), STRING):
        return parm.parmTemplate().menuItems()[parm.evalAsInt()]
    if mode in ('text', 'menu'):
        return parm.unexpandedString()
    value = parm.eval()
    return int(value) if isinstance(value, bool) else value


def _same(actual, expected):
    if isinstance(expected, float) or isinstance(actual, float):
        return abs(float(actual) - float(expected)) <= 1e-6 * max(1.0, abs(float(expected)))
    return actual == expected


def _wiring(node, indirect):
    wired = []
    for wire in node.inputConnections():
        source = wire.inputItem()
        if source in indirect:
            wired.append((wire.inputIndex(), 'IN', indirect.index(source)))
        else:
            wired.append((wire.inputIndex(), wire.inputNode().name(), wire.outputIndex()))
    return sorted(wired)


def observe_sim(subnet, item, collider, rest=False):
    """The reopened subnet holds exactly the fixed network, unlocked, with the requested values and wires."""
    specs = inner_nodes(item, collider, rest)
    children = dict((n.name(), n) for n in subnet.children())
    indirect = list(subnet.indirectInputs())
    if set(children) != set(s[0] for s in specs):
        raise ValueError('Saved %s nodes differ from the request' % item['id'])
    for name, kind, controls, links in specs:
        node = children[name]
        if node.type().name() != kind or node.isBypassed() or node.isHardLocked() or node.isSoftLocked():
            raise ValueError('Saved %s node changed: %s' % (item['id'], name))
        for parm_name, mode, expected in controls:
            parm = node.parm(parm_name)
            if parm.isLocked() or parm.keyframes() or not _same(_value(parm, mode), expected):
                raise ValueError('Saved %s control changed: %s/%s' % (item['id'], name, parm_name))
        if _wiring(node, indirect) != sorted(links):
            raise ValueError('Saved %s wiring changed: %s' % (item['id'], name))
    if subnet.displayNode() is None or subnet.displayNode().name() != 'output0':
        raise ValueError('Saved %s output changed' % item['id'])
    if item['type'] in ('sim_solver', 'sim_rigid'):
        _observe_steps(children['solver'], item, collider)


def checked_sim(item, subnet, collider_node, rest_node=None):
    """check_sim_cook, with every refusal in the one-line form sim_spec.worker_sim_error() hands to the reply."""
    try:
        return check_sim_cook(item, subnet, collider_node, rest_node)
    except ValueError as error:
        raise ValueError('simulation node %s: %s' % (item['id'], ' '.join(str(error).split())))


def check_sim_cook(item, subnet, collider_node, rest_node=None):
    """Cook to the requested frame within the point limits; report what came out."""
    began = time.time()
    source = subnet.inputs()[0].geometry()
    p = item['params']
    limit = MAX_PROXY_INPUT if p.get('proxy_points') else MAX_SIM_POINTS[item['type']]
    if len(source.points()) > limit:
        raise ValueError('%s input has %d points, more than %d' % (item['id'], len(source.points()), limit))
    if collider_node is not None and len(collider_node.geometry().points()) > MAX_COLLIDER_POINTS:
        raise ValueError('%s collider has more than %d points' % (item['id'], MAX_COLLIDER_POINTS))
    expected = len(source.points())
    if item['type'] == 'sim_grains':
        # Count the grains before any frame is solved, so a fine grain size never reaches the solver.
        grains = subnet.node('grains')
        grains.cook(force=True)
        count = len(grains.geometry().points())
        if not 0 < count <= MAX_GRAINS:
            raise ValueError('%s makes %d grains; it needs 1 to %d (raise grain_size or shrink the input)'
                             % (item['id'], count, MAX_GRAINS))
        expected = count * GRAIN_SHAPE_POINTS
    if rest_node is not None and _faces(rest_node.geometry()) != _faces(source):
        raise ValueError('%s rest shape on input 2 needs the same points and faces, in the same order, as input 0' % item['id'])
    if p.get('pin_strength'):
        given = source.findPointAttrib(p['pin_strength'])
        if given is None or given.size() != 1 or given.dataType() == hou.attribData.String:
            raise ValueError('%s pin_strength %s is not a number attribute on the points of input 0 (it has %s)'
                             % (item['id'], p['pin_strength'], ', '.join(a.name() for a in source.pointAttribs())[:300]))
    if p.get('proxy_points'):
        _check_proxy(item, subnet, source)
    if item['type'] == 'sim_rigid':
        pieces = _rigid_pieces(item, subnet)
    if item['params'].get('interior') == 'struts':
        # Struts are cast inward along N; an open surface, loose points or outward-facing normals give none, silently.
        _check_added(item, subnet, 'cloth', 'struts',
                     'found no interior struts: interior struts need a closed surface with outward normals')
    names = [n[0] for n in inner_nodes(item, collider_node is not None, rest_node is not None)]
    if 'attach' in names:
        # Vellum makes no attach constraint, silently, when the group is empty or holds no points.
        _check_added(item, subnet, 'cloth', 'attach', 'attached no points to the collider: attach_group %s holds no points'
                     % item['params']['attach_group'])
    if 'stitch' in names:
        _check_added(item, subnet, names[names.index('stitch') - 1], 'stitch',
                     'stitched no points: stitch_group %s or stitch_target %s holds no points'
                     % (item['params']['stitch_group'], item['params']['stitch_target']))
    if p.get('pin_group'):
        pin = _cooked(item, subnet.node('hold' if 'hold' in names else 'pin'))
        pinned = sum(1 for point in pin.geometry().points() if point.attribValue('stopped'))
        if not pinned:
            raise ValueError('%s pin_group %s holds no points' % (item['id'], item['params']['pin_group']))
    ready = time.time()
    subnet.cook(force=True)
    for node in subnet.allSubChildren():
        if node.errors():
            raise ValueError('Simulation node %s/%s failed: %s' % (item['id'], node.name(), node.errors()[0][:200]))
    geo = subnet.geometry()
    if item['type'] == 'sim_cloth' and has_post(item['params']):
        # Post-Process subdivision and thickening add points; the schema projected the upper bound.
        bound = output_points('sim_cloth', expected, item['params'])
        if not expected <= len(geo.points()) <= bound or not geo.prims():
            raise ValueError('%s returned %d points, expected %d to %d' % (item['id'], len(geo.points()), expected, bound))
    elif len(geo.points()) != expected or not geo.prims():
        raise ValueError('%s returned %d points, expected %d' % (item['id'], len(geo.points()), expected))
    box = geo.boundingBox()
    info = {'id': item['id'], 'type': item['type'], 'frame': item['params']['frame'], 'points': len(geo.points()),
            'bounds_min': list(box.minvec()), 'bounds_max': list(box.maxvec())}
    if item['type'] == 'sim_rigid':
        bodies = subnet.node('at_frame').geometry()
        if len(bodies.points()) != pieces:
            raise ValueError('%s ended with %d pieces, expected %d' % (item['id'], len(bodies.points()), pieces))
        info.update(pieces=pieces, moving=sum(1 for point in bodies.points()
                                              if hou.Vector3(point.attribValue('v')).length() > RIGID_MOVING_SPEED))
        names = [prim.attribValue('rb_piece') for prim in bodies.prims()]
        keys = bodies.intListAttribValue('rb_touch_keys') if bodies.findGlobalAttrib('rb_touch_keys') else ()
        firsts = bodies.intListAttribValue('rb_touch_first') if keys else ()
        span = pieces + 2
        info.update(rigid_contact_pairs(names, [(key // span, key % span, first) for key, first in zip(keys, firsts)]))
        check = _cooked(item, subnet.node('end_check')).geometry()
        info['end_intersections'] = int(check.intAttribValue('rb_penetrating'))
        info['max_penetration'] = round(float(check.floatAttribValue('rb_max_penetration')), 6)
    if item['type'] in REPORT_KINDS:
        info['cloth'] = _cloth_report(item, subnet, source, names)
    if item['type'] == 'sim_softbody':
        info.update(_softbody_contacts(item, subnet, collider_node is not None))
        info['body'] = _body_report(item, subnet, source, names)
    if item['type'] in TIMED_KINDS:
        info['seconds'] = {'setup': round(ready - began, 3), 'solve': round(time.time() - ready, 3), 'reload': 0.}
    return info


def _faces(geo):
    return [[v.point().number() for v in prim.vertices()] for prim in geo.prims()]


def _points(geo):
    return cloth_report.triples(geo.pointFloatAttribValues('P'))


def _check_proxy(item, subnet, source):
    """The proxy holds points of the input at their own places, some of every part, within the solver's limit."""
    light = _cooked(item, subnet.node('split')).geometry()
    limit, count = item['params']['proxy_points'], len(light.points())
    if not 0 < count <= limit:
        raise ValueError('%s proxy could only be reduced to %d points, more than proxy_points %d: raise it, or fuse loose '
                         'points first' % (item['id'], count, limit))
    ids, places, full = light.pointIntAttribValues('cloth_id'), _points(light), _points(source)
    lost = sum(1 for i in ids if i < 0)
    apart = max([cloth_report._far(full[i], p) for i, p in zip(ids, places) if i >= 0] or [0])
    if lost or apart > 1e-5 or len(set(ids)) != count:
        raise ValueError('%s proxy points are not points of the input: %d of %d without one, %d share one, up to %g m apart'
                         % (item['id'], lost, count, count - len(set(ids)), apart))
    parts = cloth_report.part_of_points(len(full), _faces(source))
    missing = set(range(max(parts) + 1)) - set(parts[i] for i in ids)
    if missing:
        raise ValueError('%s proxy lost %d of the %d connected parts: raise proxy_points'
                         % (item['id'], len(missing), max(parts) + 1))


def _strengths(subnet, names, count):
    """How strongly each input point is held, 0-1."""
    if 'hold' in names:
        return subnet.node('hold').geometry().pointFloatAttribValues(HOLD)
    if 'pin' in names:
        return [float(v) for v in subnet.node('pin').geometry().pointIntAttribValues('stopped')]
    return [0.] * count


def _contact_counts(item, subnet, end, thickness, check_name):
    contacts = dict.fromkeys(cloth_report.CONTACT_KEYS)
    contacts['ground_points'] = sum(1 for q in end if q[1] <= CONTACT_REACH * thickness) if item['params'].get('ground') else 0
    if check_name:
        check = _cooked(item, subnet.node(check_name)).geometry()
        contacts.update(collider_points=int(check.intAttribValue('ck_touching')), points_inside=int(check.intAttribValue('ck_inside')),
                        crossings=int(check.intAttribValue('ck_crossing')), min_gap=round(float(check.floatAttribValue('ck_gap')), 6))
    return contacts


def _motion(p, solver, strengths):
    """Speeds over the last frames of the points that are not fixed."""
    frames = range(max(1, p['frame'] - 2), p['frame'] + 1)
    return cloth_report.motion([(f, _points(solver.geometryAtFrame(f))) for f in frames], strengths)


def _body_report(item, subnet, source, names):
    """The end shape of a sim_softbody against its start."""
    p = item['params']
    start, end, faces = _points(source), _points(subnet.node('at_frame').geometry()), _faces(source)
    strengths = _strengths(subnet, names, len(start))
    parts = cloth_report.part_of_points(len(start), faces)
    report = {'pins': cloth_report.pins(strengths, start, end), 'edges': cloth_report.edges(faces, start, end),
              'motion': _motion(p, subnet.node('solver'), strengths),
              'contacts': _contact_counts(item, subnet, end, p['thickness'], 'body_check' if 'body_check' in names else None),
              'struts': _constraints(item, subnet, 'struts') - _constraints(item, subnet, 'cloth') if 'struts' in names else None,
              'volume': body_report.volume(faces, start, end, parts),
              'faces': body_report.face_changes(faces, start, end, parts),
              'self_intersections': body_report.self_intersections(faces, start, end)}
    return dict(report, warnings=body_report.warnings(report))


def _constraints(item, subnet, name):
    return len(_cooked(item, subnet.node(name)).geometry(1).prims())


def end_positions(subnet):
    return _points(subnet.geometry())


def check_reload(info, before, subnet):
    """The saved HIP, opened again and solved a second time, against the shape that was checked."""
    after = end_positions(subnet)
    apart = max([cloth_report._far(a, b) for a, b in zip(before, after)] or [0]) if len(before) == len(after) else None
    if apart is None or not apart <= MAX_RELOAD_DIFFERENCE:
        raise ValueError('simulation node %s: the saved HIP does not solve to the same shape again (%s)' % (
            info['id'], 'other point count' if apart is None else 'points up to %.6g m apart' % apart))
    info['reload_difference'] = round(apart, 9)


def _cloth_report(item, subnet, source, names):
    """The end shape against the start and the rest shape, before Post-Process."""
    p = item['params']
    solver = subnet.node('solver')
    end_geo = subnet.node('spread' if 'spread' in names else 'at_frame').geometry()
    start, end, faces = _points(source), _points(end_geo), _faces(source)
    strengths = _strengths(subnet, names, len(start))
    rest = _points(subnet.inputs()[2].geometry()) if len(subnet.inputs()) > 2 and subnet.inputs()[2] is not None else start
    solved_strengths = [] if 'spread' in names else strengths
    if 'spread' in names and (p.get('pin_group') or p.get('pin_strength')):
        # The input's held points are put back in place whatever the proxy did, so the proxy's own are checked here.
        light, solved = subnet.node('split').geometry(), subnet.node('at_frame').geometry()
        solved_strengths = [float(v) for v in light.pointIntAttribValues('stopped')]
        held = [i for i, v in enumerate(solved_strengths) if v]
        before, after = _points(light), _points(solved)
        if any(s >= 1 for s in strengths) and not held:
            raise ValueError('%s proxy kept none of the fixed points: raise proxy_points' % item['id'])
        if held and max(cloth_report._far(before[i], after[i]) for i in held) > .001:
            raise ValueError('%s fixed proxy points moved while solving' % item['id'])
    thickness = p.get('thickness', p.get('collide_gap'))
    contacts = _contact_counts(item, subnet, end, thickness, 'end_check' if 'end_check' in names else None)
    parts = cloth_report.part_of_points(len(start), faces)
    light = None
    if 'spread' in names:
        if any(end_geo.pointIntAttribValues('cloth_lost')):
            raise ValueError('%s proxy has no triangle for some input points: raise proxy_points' % item['id'])
        light = cloth_report.proxy(parts, subnet.node('split').geometry().pointIntAttribValues('cloth_id'),
                                   end_geo.pointFloatAttribValues('cloth_offset'))
    report = {'pins': cloth_report.pins(strengths, start, end), 'edges': cloth_report.edges(faces, rest, end),
              'motion': _motion(p, solver, solved_strengths), 'contacts': contacts,
              'seams': cloth_report.seams(parts, start, end, p.get('seam_distance', .0005), 2 * thickness), 'proxy': light}
    return dict(report, warnings=cloth_report.warnings(report))


def _check_added(item, subnet, before, after, problem):
    """The constraint output of node after holds more constraints than that of node before."""
    counts = [_constraints(item, subnet, name) for name in (before, after)]
    if counts[1] <= counts[0]:
        raise ValueError('%s %s' % (item['id'], problem))


def _float_values(geo, name):
    return geo.pointFloatAttribValues(name) if geo.findPointAttrib(name) is not None else None


def _softbody_contacts(item, subnet, collider):
    """Frame by frame from 1 to the end frame: the ground counts when Vellum reports a hit (hitnum, which in Core
    17.5.460 only the ground sets) on a point at most CONTACT_REACH x thickness above y=0; a collider part counts when
    a point is at most CONTACT_REACH x thickness from its nearest face (the contact Ray SOP's dist and name)."""
    p = item['params']
    reach = CONTACT_REACH * p['thickness']
    solver, probe = subnet.node('solver'), subnet.node('contact')
    touched = {}
    for frame in range(1, p['frame'] + 1):
        if p['ground'] and 'ground' not in touched:
            geo = solver.geometryAtFrame(frame)
            hits = geo.findPointAttrib('hitnum')
            heights = geo.pointFloatAttribValues('P')[1::3]
            if hits is None:
                hitnum = None
            elif hits.dataType() == hou.attribData.Int:
                hitnum = geo.pointIntAttribValues('hitnum')
            else:
                hitnum = geo.pointFloatAttribValues('hitnum')
            if hitnum is not None and any(h > 0 and y <= reach for h, y in zip(hitnum, heights)):
                touched['ground'] = frame
        if collider:
            geo = probe.geometryAtFrame(frame)
            dist = _float_values(geo, 'dist')
            if dist is None:
                raise ValueError('%s contact probe gave no distances' % item['id'])
            names = geo.pointStringAttribValues('name') if geo.findPointAttrib('name') is not None else None
            for index, value in enumerate(dist):
                if value <= reach:
                    touched.setdefault((names[index] if names else '') or COLLIDER_PART, frame)
    summary = contact_pairs(item['id'], touched)
    summary['end_intersections'] = len(_cooked(item, subnet.node('end_check')).geometry().points()) if collider else 0
    return summary


def _cooked(item, node):
    try:
        node.cook(force=True)
    except hou.Error:
        pass
    if node.errors():
        raise ValueError('Simulation node %s/%s failed: %s' % (item['id'], node.name(), node.errors()[0][:300]))
    return node


def _rigid_pieces(item, subnet):
    """Count the packed pieces before any frame is solved, so the cost bound holds before the solver runs."""
    mark = _cooked(item, subnet.node('mark'))
    names = mark.geometry().findPrimAttrib('name')
    if item['params']['pieces'] == 'name' and (names is None or names.dataType() == hou.attribData.Float):
        raise ValueError('%s pieces name needs a primitive string or integer attribute name on input 0 (assemble, '
                         'voronoifracture and name give one), or use pieces connected' % item['id'])
    setup = _cooked(item, subnet.node('setup'))
    count = len(setup.geometry().points())
    work = count * item['params']['frame'] * item['params']['substeps']
    if not 0 < count <= MAX_RIGID_PIECES:
        raise ValueError('%s makes %d pieces; it needs 1 to %d' % (item['id'], count, MAX_RIGID_PIECES))
    if work > MAX_RIGID_WORK:
        raise ValueError('%s pieces x frame x substeps must stay within %d (%d x %d x %d asked)'
                         % (item['id'], MAX_RIGID_WORK, count, item['params']['frame'], item['params']['substeps']))
    return count
