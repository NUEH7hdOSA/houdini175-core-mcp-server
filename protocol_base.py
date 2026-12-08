"""Local protocol validation base, isolated from all Houdini launchers."""
import json
PROTOCOL="2025-03-26"
NAMES=()

def query_houdini(name):
    raise RuntimeError("No direct backend in protocol base")


class Server:
    def __init__(self, runner=query_houdini):
        self.runner = runner
        self.initialized = False
        self.ready = False

    def handle(self, message):
        request_id = message.get('id') if isinstance(message, dict) else None
        def error(code, text):
            return {'jsonrpc': '2.0', 'id': request_id, 'error': {'code': code, 'message': text}}
        def ok(value):
            return {'jsonrpc': '2.0', 'id': request_id, 'result': value}
        if not isinstance(message, dict) or message.get('jsonrpc') != '2.0' or not isinstance(message.get('method'), str):
            return error(-32600, 'Invalid request')
        method = message['method']
        params = message.get('params', {})
        if not isinstance(params, dict):
            return error(-32602, 'Invalid parameters')
        if params.get('_meta') is not None and not isinstance(params['_meta'], dict):
            return error(-32602, 'Invalid protocol metadata')
        if 'id' not in message:
            if method == 'notifications/initialized' and self.initialized:
                self.ready = True
            return None
        if request_id is None or isinstance(request_id, (dict, list, bool)):
            return error(-32600, 'Invalid request id')
        if method == 'initialize':
            if self.initialized or not isinstance(params.get('protocolVersion'), str):
                return error(-32602, 'Invalid initialization')
            self.initialized = True
            return ok({'protocolVersion': PROTOCOL, 'capabilities': {'tools': {}},
                       'serverInfo': {'name': 'houdini175-readonly-spike', 'version': '0.1.0'}})
        if method == 'ping':
            return ok({})
        if not self.ready:
            return error(-32000, 'Initialize first')
        if method == 'tools/list':
            if set(params) - {'cursor', '_meta'} or params.get('cursor') is not None:
                return error(-32602, 'Unsupported list parameters')
            return ok({'tools': [{'name': name,
                                  'description': 'Read only from a NEW isolated empty Houdini session; not the existing GUI scene.',
                                  'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
                                  'annotations': {'readOnlyHint': True, 'destructiveHint': False, 'openWorldHint': False}}
                                 for name in NAMES]})
        if method == 'tools/call':
            arguments = params.get('arguments', {})
            if set(params) - {'name', 'arguments', '_meta'} or params.get('name') not in NAMES or not isinstance(arguments, dict) or arguments:
                return error(-32602, 'Only the fixed argument-free read tools are allowed')
            try:
                value = self.runner(params['name'])
                return ok({'content': [{'type': 'text', 'text': json.dumps(value, sort_keys=True)}], 'isError': False})
            except Exception:
                return ok({'content': [{'type': 'text', 'text': 'Isolated Houdini read failed.'}], 'isError': True})
        return error(-32601, 'Method not found')
