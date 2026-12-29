"""One Houdini start: an ASCII and a binary STL through parts_check and its planned job; then the lights of the look template."""
import re, sys
source = open(sys.argv[0].replace('verify_stl', 'verify_driver'), encoding='utf-8').read()
source = source.split('for name, work in ((')[0]
exec(compile(source, 'verify_driver.py', 'exec'))
def text_stl():
    P, T = egg()
    rows = ''.join('facet normal 0 0 0\nouter loop\n' + ''.join('vertex %.6f %.6f %.6f\n' % P[v] for v in t) + 'endloop\nendfacet\n' for t in T)
    put('t_ball.stl', ('solid ball\n' + rows + 'endsolid ball\n').encode())
    put('b_box.stl', box_stl((1, 1, 0)))
    r = call('parts_check', {'requests': True}); plan = r['jobs'][0]
    done = call('sop_graph_job', plan['request'])
    if DRY: return
    kept['boxes'] = geometry(done); expect(done['points'] == plan['points'], '%s points, planned %s' % (done['points'], plan['points']))
    return {'points': done['points'], 'planned': plan['points']}
step('1 loft', loft); step('2 loft in Houdini', loft_in_houdini); step('3 text STL', text_stl); step('4 look', look)
print('Houdini starts:', starts[0])
