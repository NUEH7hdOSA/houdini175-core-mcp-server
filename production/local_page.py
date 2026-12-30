"""Pages for the person at this PC, served by this server process on 127.0.0.1 only.

Some tools give the person a page to click in (a model review, for example).  The page talks to this process and to
nothing else:

  - the socket listens on 127.0.0.1, on a port the system picks, and only once a tool has opened a page;
  - every page has its own random 256-bit key in its address; without it every request gets the same 404;
  - the Host header must be this address (no DNS rebinding) and a POST must come from the page itself (Origin);
  - the page may load nothing from elsewhere (Content-Security-Policy), and is never stored by the browser;
  - BOUNDED_MCP_LOCAL_PAGES=0 at server start turns pages off.

A page is an object with
  html(nonce)       the HTML text; its script and style elements carry nonce="..."
  get(name)         (content type, bytes) for <page address>/<name>, or None
  post(name, data)  a JSON object for a JSON object sent to <page address>/<name>, or None; ValueError is shown to the person

Addresses end with the server process: a tool that opens the same thing again gives a new one.  Python 3 (parent).
"""
import json
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SETTING = 'BOUNDED_MCP_LOCAL_PAGES'
MAX_BODY = 12 * 1024 * 1024
MAX_PAGES = 64
MAX_DROPPED = 1024 * 1024   # of a refused request's body, read and thrown away
_lock = threading.Lock()
_server = None
_pages = {}   # key -> page
_names = {}   # name -> key


class PagesOff(ValueError):
    pass


def enabled(environ=None):
    return (os.environ if environ is None else environ).get(SETTING, '').strip() != '0'


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = 'local', '', 'HTTP/1.1'
    timeout = 30
    unread = 0   # bytes of the request's body not read yet

    def log_message(self, *args):  # stdout and stderr belong to the MCP connection
        pass

    def _reply(self, status, kind, data, policy="default-src 'none'"):
        self.send_response(status)
        for name, value in (('Content-Type', kind), ('Content-Length', str(len(data))), ('Cache-Control', 'no-store'),
                            ('X-Content-Type-Options', 'nosniff'), ('Referrer-Policy', 'no-referrer'),
                            ('Cross-Origin-Resource-Policy', 'same-origin'), ('X-Frame-Options', 'DENY'),
                            ('Content-Security-Policy', policy + "; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")):
            self.send_header(name, value)
        if status >= 400:
            self.close_connection = True
            self.send_header('Connection', 'close')
        self.end_headers()
        self.wfile.write(data)
        if self.close_connection and self.unread:
            self._drop()

    def _drop(self):
        """Read the rest of a refused body: closing with bytes unread resets the connection, and the reply can be lost."""
        left, self.unread = min(self.unread, MAX_DROPPED), 0
        try:
            self.connection.settimeout(2)
            while left > 0:
                part = self.rfile.read1(min(left, 65536))
                if not part:
                    return
                left -= len(part)
        except OSError:
            pass

    def _json(self, value, status=200):
        self._reply(status, 'application/json; charset=utf-8', json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8'))

    def _page(self):
        """(page, name) of the request, or None after a 404."""
        parts = self.path.split('?')[0].split('/')
        page = _pages.get(parts[1]) if len(parts) == 3 and self.headers.get('Host') == '127.0.0.1:%d' % self.server.server_port else None
        if page is None:
            self._reply(404, 'text/plain; charset=utf-8', b'This page is not open any more. Ask the AI to open it again.\n')
            return None
        return page, parts[2]

    def do_GET(self):
        found = self._page()
        if not found:
            return
        page, name = found
        if name == '':
            nonce = secrets.token_urlsafe(16)
            self._reply(200, 'text/html; charset=utf-8', page.html(nonce).encode('utf-8'),
                        "default-src 'none'; script-src 'nonce-%s'; style-src 'nonce-%s'; connect-src 'self'; img-src 'self' data: blob:"
                        % (nonce, nonce))
            return
        try:
            value = page.get(name)
        except (ValueError, OSError) as refused:
            self._json({'error': str(refused)}, 409)
            return
        if value is None:
            self._reply(404, 'text/plain; charset=utf-8', b'Nothing here.\n')
        else:
            self._reply(200, value[0], value[1])

    def do_POST(self):
        size = self.headers.get('Content-Length', '')
        self.unread = int(size) if size.isdigit() else 0
        found = self._page()
        if not found:
            return
        page, name = found
        if self.headers.get('Origin') != 'http://127.0.0.1:%d' % self.server.server_port \
                or self.headers.get('Content-Type', '').split(';')[0] != 'application/json' or not size.isdigit():
            self._json({'error': 'refused'}, 403)
            return
        if int(size) > MAX_BODY:
            self._json({'error': 'too large'}, 413)
            return
        try:
            body, self.unread = self.rfile.read(int(size)), 0
            data = json.loads(body.decode('utf-8'))
            if not isinstance(data, dict):
                raise ValueError('needs a JSON object')
            value = page.post(name, data)
        except (ValueError, OSError, RecursionError) as refused:
            self._json({'error': str(refused)}, 409)
            return
        self._json(value if value is not None else {'error': 'unknown'}, 200 if value is not None else 404)


def open_page(page, name):
    """The address of a page.  The same name keeps its address while this process runs."""
    global _server
    if not enabled():
        raise PagesOff('pages are turned off by the user (%s=0)' % SETTING)
    with _lock:
        if _server is None:
            _server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            _server.daemon_threads = True
            threading.Thread(target=_server.serve_forever, daemon=True).start()
        key = _names.get(name)
        if key is None:
            while len(_names) >= MAX_PAGES:
                _pages.pop(_names.pop(next(iter(_names))))
            key = _names[name] = secrets.token_hex(32)
        _pages[key] = page
        return 'http://127.0.0.1:%d/%s/' % (_server.server_port, key)


def close_all():
    """For tests: stop listening and forget every page."""
    global _server
    with _lock:
        if _server is not None:
            _server.shutdown()
            _server.server_close()
        _server = None
        _pages.clear()
        _names.clear()
