"""Python 2.7-compatible bounded session core. No transport or auto-start."""
import hmac
import json
import math
import re
import threading
try:
    strings=(basestring,)
    numbers=(int,long,float)
except NameError:
    strings=(str,)
    numbers=(int,float)

def is_hex(value,length):
    return isinstance(value,strings) and len(value)==length and re.match(r'^[0-9a-f]+\Z',value) is not None

def dimensions(args):
    if not isinstance(args,dict) or set(args)!={'width','height','depth'}:raise ValueError('Invalid dimensions')
    values=tuple(args[k] for k in ('width','height','depth'))
    for value in values:
        if isinstance(value,bool) or not isinstance(value,numbers) or value<.1 or value>10:raise ValueError('Invalid dimension')
        if math.isnan(float(value)) or math.isinf(float(value)):raise ValueError('Nonfinite dimension')
    return tuple(float(v) for v in values)


class Session(object):
    def __init__(self,session_id,capability,backend):
        if not is_hex(session_id,32) or not is_hex(capability,64):raise ValueError('Invalid session setup')
        self.session_id=session_id
        self.capability=capability.encode('ascii')
        self.backend=backend
        self.owner=threading.current_thread().ident
        self.cache={}
        self.created=0
        self.active=True

    def stop(self):
        self.active=False

    def dispatch(self,request):
        def error(text):return {'error':text}
        if threading.current_thread().ident!=self.owner:return error('Owner thread required')
        if not self.active:return error('Session stopped')
        if not isinstance(request,dict) or set(request)!={'session','capability','id','operation','arguments'}:return error('Invalid request')
        if not is_hex(request['id'],32) or request['session']!=self.session_id or not is_hex(request['capability'],64):return error('Unauthorized request')
        if not hmac.compare_digest(request['capability'].encode('ascii'),self.capability):return error('Unauthorized request')
        op,args=request['operation'],request['arguments']
        if op not in ('status','create_preview_box','stop') or not isinstance(args,dict):return error('Operation not allowed')
        try:
            encoded=json.dumps([op,args],sort_keys=True,allow_nan=False)
            if len(encoded)>1024:return error('Request too large')
            if op=='create_preview_box':dims=dimensions(args)
            elif args:return error('No arguments allowed')
        except (ValueError,TypeError,OverflowError):return error('Invalid arguments')
        key=request['id']
        if key in self.cache:
            fingerprint,response=self.cache[key]
            return response if fingerprint==encoded else error('Request id conflict')
        if len(self.cache)>=64 and op!='stop':return error('Session request limit reached')
        if op=='create_preview_box' and self.created>=8:return error('Preview box limit reached')
        try:
            if op=='status':value=self.backend.status()
            elif op=='create_preview_box':
                value=self.backend.create_box(dims)
                self.created+=1
            else:
                self.stop();value={'stopped':True,'geometry_retained':True}
            response={'result':value}
        except Exception:
            self.stop()
            response=error('Backend failed; session stopped without retry')
        self.cache[key]=(encoded,response)
        return response

def install_callback(ui,session,receive,emit):
    """Explicit future GUI boundary. Tests inject fake UI only."""
    if threading.current_thread().ident!=session.owner:raise RuntimeError('Owner thread required')
    registered=[False]
    def stop():
        if threading.current_thread().ident!=session.owner:raise RuntimeError('Owner thread required')
        session.stop()
        if registered[0]:
            ui.removeEventLoopCallback(tick)
            registered[0]=False
    def tick():
        if not session.active:
            stop();return
        try:
            request=receive()  # future bounded nonblocking transport, not implemented here
            if request is not None:emit(session.dispatch(request))
        except Exception:
            stop();return
        if not session.active:stop()
    ui.addEventLoopCallback(tick)
    registered[0]=True
    return stop
