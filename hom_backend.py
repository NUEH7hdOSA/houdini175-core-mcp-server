"""Fixed HOM adapter. Import is inert; no hou import or callback installation."""
import re
class NoUndo(object):
    def __enter__(self):return self
    def __exit__(self,*args):return False


class PreviewBackend(object):
    def __init__(self,hou_module,session_id,use_undo=False):
        if len(session_id)!=32 or re.match(r'^[0-9a-f]+\Z',session_id) is None:raise ValueError('Invalid scope identifier')
        self.hou=hou_module
        self.session_id=session_id
        self.name='mcp_preview_'+session_id[:12]
        self.root=None
        self.count=0
        self.use_undo=use_undo

    def status(self):
        return {'version':self.hou.applicationVersionString(),'preview_count':self.count}

    def create_box(self,values):
        expected='/obj/'+self.name
        if self.root is None and self.hou.node(expected) is not None:raise RuntimeError('Existing path is protected')
        if self.root is not None:
            if self.root.path()!=expected or self.root.userData('mcp_session')!=self.session_id:raise RuntimeError('Ownership changed')
        undo=self.hou.undos.group('MCP bounded preview box') if self.use_undo else NoUndo()
        with undo:
            if self.root is None:
                self.root=self.hou.node('/obj').createNode('subnet',self.name,run_init_scripts=False)
                self.root.setUserData('mcp_session',self.session_id)
            name='preview_box_%02d'%(self.count+1)
            if self.root.node(name) is not None:raise RuntimeError('Existing preview path protected')
            geo=self.root.createNode('geo',name,run_init_scripts=False)
            box=geo.createNode('box','box1',run_init_scripts=False)
            box.parmTuple('size').set(values)
            box.setDisplayFlag(True);box.setRenderFlag(True);box.cook(force=True)
            geometry=box.geometry()
            self.count+=1
            return {'created_name':name,'scope_name':self.name,'points':len(geometry.points()),'primitives':len(geometry.prims()),'bounds':list(geometry.boundingBox().sizevec())}
