"""One self-contained HTML file from scripts, styles and data: no network, no other files, opened from disk.

Data goes in as JSON that cannot end its script element, numbers as base64 arrays; the page has no way to load anything.
Python 3 (parent).
"""
import array
import base64
import html
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
POLICY = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
          "base-uri 'none'; form-action 'none'")
CODES = {'f': 4, 'I': 4, 'H': 2, 'B': 1}
# reads what packed() wrote
UNPACK = """function unpackArray(a) {
  var s = atob(a.base64), b = new Uint8Array(s.length);
  for (var i = 0; i < s.length; i++) b[i] = s.charCodeAt(i);
  return new {f: Float32Array, I: Uint32Array, H: Uint16Array, B: Uint8Array}[a.type](b.buffer);
}
function pageData(id) { return JSON.parse(document.getElementById(id).textContent); }
"""


def packed(kind, values):
    """A little-endian number array as {'type', 'base64'}: f float32, I uint32, H uint16, B uint8."""
    out = array.array(kind, values)
    if out.itemsize != CODES[kind]:
        raise ValueError('this Python stores %s in %d bytes' % (kind, out.itemsize))
    if sys.byteorder == 'big':
        out.byteswap()
    return {'type': kind, 'base64': base64.b64encode(out.tobytes()).decode('ascii')}


def script_text(value):
    """JSON that is safe inside a script element, whatever names the data holds."""
    text = json.dumps(value, allow_nan=False, separators=(',', ':'))
    for sign in '<>&\u2028\u2029':
        text = text.replace(sign, '\\u%04x' % ord(sign))
    return text


def read_asset(name):
    with open(os.path.join(BASE, name), encoding='utf-8') as stream:
        return stream.read()


def page(title, body, scripts, style='', data=None, lang='en'):
    """The whole document.  body, scripts and style are this server's own text; title and data may hold anything."""
    if any('</script' in s.lower() for s in scripts) or '</style' in style.lower():
        raise ValueError('a script or style would end its own element')
    blocks = ['<script type="application/json" id="%s">%s</script>' % (html.escape(k, True), script_text(v))
              for k, v in sorted((data or {}).items())]
    return '\n'.join(['<!DOCTYPE html>', '<html lang="%s">' % html.escape(lang, True), '<head>', '<meta charset="utf-8">',
                      '<meta http-equiv="Content-Security-Policy" content="%s">' % POLICY,
                      '<meta name="viewport" content="width=device-width, initial-scale=1">',
                      '<title>%s</title>' % html.escape(title), '<style>%s</style>' % style, '</head>', '<body>', body]
                     + blocks + ['<script>%s</script>' % s for s in [UNPACK] + list(scripts)] + ['</body>', '</html>', ''])
