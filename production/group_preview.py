"""How many points an upstream group will hold, worked out without Houdini where the nodes are simple enough.

Used by sop_graph_estimate for the groups of simulation nodes. Only shapes and nodes whose points this module can place
exactly are followed; anything else gives the reason instead of a number, so a count is never a guess. Python 3.
"""
import math

EDGE = 1e-5       # m: a point this close to a face of the box may fall on either side in 32-bit floats
MAX_POINTS = 20000
SAME_POINTS = ('color', 'normal', 'texture', 'noise_material', 'uvunwrap', 'triangulate', 'attribcreate', 'name')


class Unknown(Exception):
    pass


def _grid(p):
    rows, cols = p['rows'], p['cols']
    return [((c / (cols - 1.) - .5) * p['size'][0], 0., (r / (rows - 1.) - .5) * p['size'][1])
            for r in range(rows) for c in range(cols)]


def _box(p):
    return [tuple(p['center'][a] + (.5 if i >> a & 1 else -.5) * p['size'][a] for a in range(3)) for i in range(8)]


def _xform(points, p):
    out = []
    turns = [(math.cos(math.radians(v)), math.sin(math.radians(v))) for v in p['rotate']]
    for x, y, z in points:
        x, y, z = x * p['scale'][0], y * p['scale'][1], z * p['scale'][2]
        (c, s) = turns[0]
        y, z = y * c - z * s, y * s + z * c
        (c, s) = turns[1]
        x, z = x * c + z * s, z * c - x * s
        (c, s) = turns[2]
        x, y = x * c - y * s, x * s + y * c
        out.append((x + p['translate'][0], y + p['translate'][1], z + p['translate'][2]))
    return out


class _Graph(object):
    def __init__(self, graph):
        self.nodes = dict((n['id'], n) for n in graph['nodes'])
        self.inputs = dict((n['id'], {}) for n in graph['nodes'])
        for link in graph['connections']:
            self.inputs[link['dst']][link['input']] = link['src']
        self.done = {}

    def at(self, name):
        """(points, {Houdini group name: (set of point numbers, points near the edge of the box)}) of a node."""
        if name not in self.done:
            self.done[name] = self._cook(self.nodes[name])
        return self.done[name]

    def _cook(self, node):
        kind, p, feed = node['type'], node['params'], self.inputs[node['id']]
        if kind in ('grid', 'box'):
            return (_grid if kind == 'grid' else _box)(p), {}
        if kind == 'merge':
            points, groups = [], {}
            for slot in sorted(feed):
                more, own = self.at(feed[slot])
                for name, (members, near) in own.items():
                    held = groups.get(name, (set(), 0))
                    groups[name] = (held[0] | set(i + len(points) for i in members), held[1] + near)
                points = points + more
            if len(points) > MAX_POINTS:
                raise Unknown('too many points to follow without Houdini')
            return points, groups
        if kind not in SAME_POINTS + ('xform', 'group_box', 'group_every', 'group_combine', 'group_rename'):
            raise Unknown('the points of %s (%s) are only known when Houdini cooks it' % (node['id'], kind))
        points, groups = self.at(feed[0])
        if kind == 'xform':
            return _xform(points, p), groups
        if kind in SAME_POINTS:
            return points, groups
        groups = dict(groups)
        made = p.get('group_name') or node['id']
        if kind == 'group_rename':
            groups[made] = groups.pop(self._known(groups, p['group']))
        elif kind == 'group_combine':
            (a, near_a), (b, near_b) = [groups[self._known(groups, p[k])] for k in ('a', 'b')]
            groups[made] = ({'or': a | b, 'and': a & b, 'xor': a ^ b, 'sub': a - b}[p['operation']], near_a + near_b)
        elif p['element'] not in ('point', 'points'):
            raise Unknown('%s groups primitives; their points are counted when Houdini cooks it (use element %s to '
                          'count here)' % (node['id'], 'point' if kind == 'group_box' else 'points'))
        elif kind == 'group_every':
            if p['offset']:
                raise Unknown('%s has an offset, which only Houdini applies' % node['id'])
            groups[made] = (set(i for i in range(len(points)) if i % p['every'] < p['take']), 0)
        else:
            inside, near = set(), 0
            for i, point in enumerate(points):
                over = max(abs(point[a] - p['center'][a]) - p['size'][a] / 2. for a in range(3))
                near += abs(over) <= EDGE
                if over <= 0:
                    inside.add(i)
            groups[made] = (inside, near)
        return points, groups

    @staticmethod
    def _known(groups, name):
        if name not in groups:
            raise Unknown('group %s is only known when Houdini cooks it' % name)
        return name


def count(graph, node, name):
    """{'points': n, 'of': m} for the group called name on input 0 of node, or {'points': None, 'reason': why}."""
    model = _Graph(graph)
    try:
        points, groups = model.at(model.inputs[node['id']][0])
        members, near = groups[model._known(groups, name)]
    except Unknown as why:
        return {'points': None, 'reason': str(why)}
    value = {'points': len(members), 'of': len(points)}
    if near:
        value['on_the_box_edge'] = near
        value['note'] = 'that many points lie exactly on a face of a group_box and may fall either way: enlarge the box'
    return value
