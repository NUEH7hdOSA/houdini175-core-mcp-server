/* The page of water_job: light on the floor of water, or a dripping liquid.  WebGL 2, no libraries, nothing loaded. */
(function () {
  'use strict';
  var D = pageData('water'), light = D.kind === 'light', ja = /^ja/.test(navigator.language || '');
  var T = ja ? {hint: 'ドラッグで回転、ホイールで拡大', speed: '速さ', play: '再生', stop: '止める', tint: '液体の色', computed: '計算した光', imitated: '計算しない模様', still: '光の網なし', picture: '画像だけ',
    clear: '透明', amber: 'はちみつ色', green: '緑', red: '赤', loops: 'つなぎ目なしで繰り返します', once: '1回だけの動きです', frames: 'コマ', noGL: 'このブラウザーでは3D表示（WebGL 2）が使えません。',
    light: function () { return '1枚が床の ' + D.tile + ' m 四方、水深 ' + D.depth + ' m。'; }, drip: function () { return '出口の半径 ' + +(D.outlet * 1000).toFixed(2) + ' mm。'; }}
    : {hint: 'Drag to turn, wheel to zoom', speed: 'Speed', play: 'Play', stop: 'Stop', tint: 'Colour of the liquid', computed: 'Computed light', imitated: 'Pattern, not computed', still: 'No net of light', picture: 'Picture only',
    clear: 'Clear', amber: 'Amber', green: 'Green', red: 'Red', loops: 'Repeats without a seam.', once: 'Plays once.', frames: 'frames', noGL: 'This browser cannot show 3D (WebGL 2).',
    light: function () { return 'One picture is ' + D.tile + ' m of floor under ' + D.depth + ' m of water. '; }, drip: function () { return 'Outlet radius ' + +(D.outlet * 1000).toFixed(2) + ' mm. '; }};
  var $ = function (id) { return document.getElementById(id); }, canvas = $('scene');
  document.documentElement.lang = ja ? 'ja' : 'en';
  [].forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = T[e.dataset.text]; });
  $('title').textContent = D.title;
  $('state').textContent = (light ? T.light() : T.drip()) + (D.loops ? T.loops : T.once);
  $('time').max = D.frames - 1;
  $('time').setAttribute('aria-label', T.frames);
  var gl = canvas.getContext('webgl2', {antialias: true, alpha: false});
  if (!gl) { $('state').textContent = T.noGL; return; }

  var COMMON = '#version 300 es\nprecision highp float; precision highp sampler2DArray;\n';
  function program(vertex, fragment) {
    var p = gl.createProgram();
    [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]].forEach(function (part) {
      var s = gl.createShader(part[0]);
      gl.shaderSource(s, COMMON + part[1]); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    });
    gl.linkProgram(p);
    return p;
  }
  var FULL = 'out vec2 s; void main() { s = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.); gl_Position = vec4(s, .9999, 1.); }';
  var EYE = 'in vec2 s; out vec4 o; uniform vec3 eye, right, up, ahead; uniform vec2 lens; vec3 ray() { return normalize(ahead + right * s.x * lens.x + up * s.y * lens.y); }\n';

  var LIGHT = EYE + 'uniform sampler2DArray net; uniform float frame, frames, tile, deep, white, clock; uniform int look; uniform vec3 toSun;\n' +
    'vec2 hash(vec2 p) { p = mod(p, 8.); return fract(sin(vec2(dot(p, vec2(127.1, 311.7)), dot(p, vec2(269.5, 183.3)))) * 43758.5); }\n' +
    'float cells(vec2 p, float t) { vec2 i = floor(p), f = fract(p); float a = 9., b = 9.; for (int y = -1; y < 2; y++) for (int x = -1; x < 2; x++) { vec2 g = vec2(x, y); vec2 h = hash(i + g); float d = length(g + .5 + .4 * sin(t + 6.28 * h) - f); if (d < a) { b = a; a = d; } else b = min(b, d); } return b - a; }\n' +
    'float shine(vec2 p) { if (look == 2) return 1.; vec2 q = p / tile; if (look == 1) { float e = cells(q * 7., clock * 1.5); return .45 + 3.2 * exp(-e * 11.); }\n' +
    ' float f = floor(frame), g = mod(f + 1., frames); vec2 dx = dFdx(q), dy = dFdy(q); float c = mix(textureGrad(net, vec3(q, f), dx, dy).r, textureGrad(net, vec3(q, g), dx, dy).r, frame - f); return white * c * c; }\n' +
    'float ball(vec3 e, vec3 d, vec3 c, float r) { vec3 m = e - c; float b = dot(m, d), h = b * b - dot(m, m) + r * r; return h < 0. ? 1e9 : -b - sqrt(h); }\n' +
    'void main() { if (look == 3) { vec2 q = s * vec2(lens.x / lens.y, 1.) * 1.02; float c = texture(net, vec3(q * .5 + .5, floor(frame))).r; o = vec4(max(abs(q.x), abs(q.y)) > 1. ? vec3(.105, .114, .133) : vec3(c), 1.); return; }\n' +
    ' vec3 d = ray(), n = vec3(0, 1, 0), base; float t = (-deep - eye.y) / d.y; if (t < 0.) t = 1e9; int hit = 0;\n' +
    ' vec4 b[3]; b[0] = vec4(.25, -.75, .1, .28); b[1] = vec4(-.42, -.86, .3, .16); b[2] = vec4(-.1, -.89, -.5, .13);\n' +
    ' for (int i = 0; i < 3; i++) { float k = min(deep, tile * .5), r = b[i].w * k; float u = ball(eye, d, vec3(b[i].xz * k, 0).xzy + vec3(0, r * .8 - deep, 0), r); if (u > 0. && u < t) { t = u; hit = i + 1; } }\n' +
    ' vec3 p = eye + d * min(t, 1e3); float shade = 1.;\n' +
    ' if (hit > 0) { vec4 c = b[hit - 1]; float k = min(deep, tile * .5), r = c.w * k; n = normalize(p - (vec3(c.xz * k, 0).xzy + vec3(0, r * .8 - deep, 0))); base = vec3(.52, .50, .46); }\n' +
    ' else { vec2 g = p.xz / (tile / 8.), w = fwidth(g); vec2 l = smoothstep(vec2(.03) + w, vec2(.03), abs(fract(g + .5) - .5)); base = mix(vec3(.55, .74, .76), vec3(.33, .47, .50), max(l.x, l.y) * clamp(1. - max(w.x, w.y) * 2., 0., 1.)); }\n' +
    ' vec2 at = p.xz - toSun.xz / toSun.y * (p.y + deep); float c = shine(at); float a = max(dot(n, toSun), 0.);\n' +
    ' for (int i = 0; i < 3; i++) if (i + 1 != hit) { float k = min(deep, tile * .5), r = b[i].w * k; if (ball(p + n * .002, toSun, vec3(b[i].xz * k, 0).xzy + vec3(0, r * .8 - deep, 0), r) < 1e8) shade = 0.; }\n' +
    ' if (hit > 0 && a <= 0.) shade = 0.; vec3 col = base * (vec3(.20, .30, .34) + vec3(1., .96, .86) * .62 * a * shade * c);\n' +
    ' float far = min(t, 1e3) / tile; col = mix(vec3(.05, .25, .31), col, exp(-far * vec3(.34, .13, .11))); col = col / (1. + col * .35); o = vec4(pow(col * 1.25, vec3(1. / 2.2)), 1.); }';

  var ROOM = 'vec3 room(vec3 d) { float h = .5 + .5 * d.y; vec3 c = mix(vec3(.03, .035, .045), vec3(.62, .72, .80), smoothstep(.25, .85, h)); float a = atan(d.x, -d.z);\n' +
    ' c *= 1. - .55 * smoothstep(.55, .75, abs(sin(a * 5. + .8))) * smoothstep(.8, .4, abs(d.y)); c += vec3(1.9, 1.85, 1.75) * smoothstep(.86, .93, dot(d, normalize(vec3(-.55, .55, .5)))); c += vec3(.8, .9, 1.) * smoothstep(.93, .97, dot(d, normalize(vec3(.75, .35, .35)))); return c; }\n';
  var BACK = EYE + ROOM + 'void main() { vec3 c = room(ray()) * .6; o = vec4(pow(c, vec3(1. / 2.2)), 1.); }';
  var DROP = 'uniform highp sampler2D line; uniform int frame, sides; uniform mat4 matrix; out vec3 P, N; out float thick; void main() { int ring = gl_VertexID / 2 + 0, side = gl_InstanceID + (gl_VertexID & 1);\n' +
    ' vec4 v = texelFetch(line, ivec2(ring, frame), 0); float a = 6.2831853 * float(side) / float(sides); P = vec3(v.x * cos(a), v.y, v.x * sin(a)); N = vec3(v.z * cos(a), v.w, v.z * sin(a)); thick = v.x; gl_Position = matrix * vec4(P, 1.); }';
  var CLEAR = 'in vec3 P, N; in float thick; out vec4 o; uniform vec3 eye, tint; uniform float scale;\n' + ROOM +
    'void main() { vec3 n = normalize(N), d = normalize(P - eye); if (dot(n, d) > 0.) n = -n; float c = -dot(n, d), f = .02 + .98 * pow(1. - c, 5.); vec3 a = refract(d, n, 1. / 1.333);\n' +
    ' float l = 2. * thick * max(dot(-n, a), 0.); vec3 m = normalize(N - 2. * dot(N, a) * a); vec3 q = a, e = refract(a, normalize(reflect(n, a)) * -sign(dot(normalize(reflect(n, a)), a)), 1.333); if (dot(e, e) > 0.) q = e;\n' +
    ' vec3 col = room(q) * exp(-tint * l / scale) * (1. - f) + room(reflect(d, n)) * f; o = vec4(pow(col, vec3(1. / 2.2)), 1.); }';
  var SOLID = 'uniform mat4 matrix; uniform vec3 at, size; out vec3 N, P; void main() { int k = gl_VertexID, part = k / 6; float a = 6.2831853 * float(gl_InstanceID + ((k % 6 == 1 || k % 6 == 2 || k % 6 == 4) ? 1 : 0)) / 48.;\n' +
    ' int c = k % 6; float far = (c == 2 || c == 4 || c == 5) ? 1. : 0.; vec3 r = vec3(cos(a), 0, sin(a)); if (part == 0) { N = r; P = at + vec3(r.x * size.x, (far - .5) * size.y, r.z * size.x); } else { float y = part == 1 ? .5 : -.5; N = vec3(0, 2. * y, 0); P = at + vec3(r.x * size.x * far, y * size.y, r.z * size.x * far); } gl_Position = matrix * vec4(P, 1.); }';
  var GREY = 'in vec3 N, P; out vec4 o; uniform vec3 eye; void main() { vec3 n = normalize(N); if (dot(n, eye - P) < 0.) n = -n; float l = .16 + .5 * max(dot(n, normalize(vec3(-.55, .7, .5))), 0.); o = vec4(pow(vec3(.62, .64, .68) * l, vec3(1. / 2.2)), 1.); }';

  var camera = light ? {yaw: .55, pitch: .75, distance: 1.25 * D.tile, target: [0, -D.depth, 0]} : null, look = 0, frame = 0, playing = true, last = 0, clock = 0, tint = [0, 0, 0], programs, box;
  function uniform(p, name) { return gl.getUniformLocation(p, name); }
  function basis() {
    var c = Math.cos(camera.pitch), a = [-c * Math.sin(camera.yaw), -Math.sin(camera.pitch), -c * Math.cos(camera.yaw)], r = [Math.cos(camera.yaw), 0, -Math.sin(camera.yaw)];
    var u = [r[1] * a[2] - r[2] * a[1], r[2] * a[0] - r[0] * a[2], r[0] * a[1] - r[1] * a[0]];
    return {ahead: a, right: r, up: u, eye: camera.target.map(function (v, i) { return v - a[i] * camera.distance; })};
  }
  function view(b, wide, high, near, far) {
    var dot = function (x, y) { return x[0] * y[0] + x[1] * y[1] + x[2] * y[2]; }, m = [], r = b.right, u = b.up, a = b.ahead, e = b.eye, k = (far + near) / (far - near), q = -2 * far * near / (far - near);
    for (var i = 0; i < 3; i++) m.push(r[i] / wide, u[i] / high, a[i] * k, a[i]);
    m.push(-dot(r, e) / wide, -dot(u, e) / high, -dot(a, e) * k + q, -dot(a, e));
    return new Float32Array(m);
  }
  function eyeOf(p, b, wide, high) {
    gl.useProgram(p);
    gl.uniform3fv(uniform(p, 'eye'), b.eye); gl.uniform3fv(uniform(p, 'right'), b.right); gl.uniform3fv(uniform(p, 'up'), b.up); gl.uniform3fv(uniform(p, 'ahead'), b.ahead); gl.uniform2f(uniform(p, 'lens'), wide, high);
  }
  function solid(m, b, at, size) {
    var p = programs.solid;
    gl.useProgram(p); gl.uniformMatrix4fv(uniform(p, 'matrix'), false, m); gl.uniform3fv(uniform(p, 'eye'), b.eye); gl.uniform3fv(uniform(p, 'at'), at); gl.uniform3f(uniform(p, 'size'), size[0], size[1], 0);
    gl.drawArraysInstanced(gl.TRIANGLES, 0, 18, 48);
  }
  function draw() {
    if (!programs) return;
    var ratio = Math.min(devicePixelRatio || 1, 2), w = Math.round(canvas.clientWidth * ratio), h = Math.round(canvas.clientHeight * ratio);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    var high = Math.tan(light ? .4 : .2), wide = high * w / h, b = basis(), p;
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (light) {
      p = programs.light; eyeOf(p, b, wide, high);
      gl.uniform1f(uniform(p, 'frame'), frame); gl.uniform1f(uniform(p, 'frames'), D.frames); gl.uniform1f(uniform(p, 'tile'), D.tile); gl.uniform1f(uniform(p, 'deep'), D.depth);
      gl.uniform1f(uniform(p, 'white'), D.white); gl.uniform1f(uniform(p, 'clock'), clock); gl.uniform1i(uniform(p, 'look'), look); gl.uniform3f(uniform(p, 'toSun'), .243, .960, .140);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    } else {
      gl.disable(gl.DEPTH_TEST); eyeOf(programs.back, b, wide, high); gl.drawArrays(gl.TRIANGLES, 0, 3); gl.enable(gl.DEPTH_TEST);
      var m = view(b, wide, high, camera.distance * .02, camera.distance * 8), f = Math.min(D.frames - 1, Math.floor(frame)), r = D.outlet;
      solid(m, b, [0, 2 * r, 0], [r, 4 * r]);
      if (D.gap.length) solid(m, b, [0, -D.gap[f] - 2 * D.lower, 0], [D.lower, 4 * D.lower]); else solid(m, b, [0, -D.fall - r, 0], [D.fall * .28, 2 * r]);
      p = programs.drop; gl.useProgram(p);
      gl.uniformMatrix4fv(uniform(p, 'matrix'), false, m); gl.uniform3fv(uniform(p, 'eye'), b.eye); gl.uniform3fv(uniform(p, 'tint'), tint); gl.uniform1f(uniform(p, 'scale'), r); gl.uniform1i(uniform(p, 'frame'), f); gl.uniform1i(uniform(p, 'sides'), 48);
      gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * D.rings, 48);
    }
    var n = Math.min(D.frames - 1, Math.floor(frame));
    $('time').value = n; $('now').textContent = (n + 1) + ' / ' + D.frames + '  (' + (n / D.fps).toFixed(2) + ' s)';
  }
  function tick(now) {
    var step = last ? Math.min(.1, (now - last) / 1000) * +$('speed').value : 0;
    last = now;
    if (playing) { clock += step; frame = (frame + step * D.fps) % (D.loops ? D.frames : D.frames + D.fps * .7); draw(); }
    requestAnimationFrame(tick);
  }
  function run(on) { playing = on; $('play').textContent = on ? T.stop : T.play; }
  function start() {
    gl.bindVertexArray(gl.createVertexArray());
    var made = light ? {light: program(FULL, LIGHT)} : {back: program(FULL, BACK), drop: program(DROP, CLEAR), solid: program(SOLID, GREY)};
    var t = gl.createTexture();
    if (light) {
      var picture = new Image();
      picture.onload = function () {
        var c = document.createElement('canvas'), k = c.getContext('2d', {willReadFrequently: true}), n = D.size;
        c.width = c.height = n;
        gl.bindTexture(gl.TEXTURE_2D_ARRAY, t);
        gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texStorage3D(gl.TEXTURE_2D_ARRAY, Math.floor(Math.log2(n)) + 1, gl.R8, n, n, D.frames);
        for (var f = 0; f < D.frames; f++) {
          k.drawImage(picture, f % D.columns * n, Math.floor(f / D.columns) * n, n, n, 0, 0, n, n);
          var rgba = k.getImageData(0, 0, n, n).data, one = new Uint8Array(n * n);
          for (var i = 0; i < one.length; i++) one[i] = rgba[4 * i];
          gl.texSubImage3D(gl.TEXTURE_2D_ARRAY, 0, 0, 0, f, n, n, 1, gl.RED, gl.UNSIGNED_BYTE, one);
        }
        gl.generateMipmap(gl.TEXTURE_2D_ARRAY);
        gl.texParameteri(gl.TEXTURE_2D_ARRAY, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
        programs = made; draw();
      };
      picture.src = D.sheet;
    } else {
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, D.rings, D.frames, 0, gl.RGBA, gl.FLOAT, unpackArray(D.line));
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      programs = made; draw();
    }
  }
  var tall = 0;
  if (!light) {
    tall = D.gap.length ? Math.max.apply(null, D.gap) : Math.min(D.fall, 16 * D.outlet);
    camera = {yaw: .3, pitch: .06, distance: tall * 3.1, target: [0, -tall * .42, 0]};
    [['clear', [0, 0, 0]], ['amber', [.05, .35, 1.6]], ['green', [1.3, .12, .9]], ['red', [.15, 2.2, 2.0]]].forEach(function (c) { var o = document.createElement('option'); o.textContent = T[c[0]]; o.value = c[1].join(); $('tint').appendChild(o); });
    $('tint').onchange = function () { tint = this.value.split(',').map(Number); draw(); };
  } else {
    $('tintBox').hidden = true;
    ['computed', 'imitated', 'still', 'picture'].forEach(function (name, i) {
      var e = document.createElement('button');
      e.type = 'button'; e.textContent = T[name]; e.setAttribute('aria-pressed', i === 0);
      e.onclick = function () { look = i; [].forEach.call($('looks').children, function (o) { o.setAttribute('aria-pressed', o === e); }); draw(); };
      $('looks').appendChild(e);
    });
  }
  var held = {};
  canvas.onpointerdown = function (e) { held[e.pointerId] = [e.clientX, e.clientY]; canvas.setPointerCapture(e.pointerId); };
  canvas.onpointerup = canvas.onpointercancel = function (e) { delete held[e.pointerId]; };
  function zoom(k) { var far = light ? D.tile : tall; camera.distance = Math.max(far * .2, Math.min(far * 8, camera.distance * k)); draw(); }
  function turn(x, y) { camera.yaw -= x; camera.pitch = Math.max(light ? .12 : -1.4, Math.min(1.5, camera.pitch + y)); draw(); }
  canvas.onpointermove = function (e) {
    var was = held[e.pointerId], ids = Object.keys(held);
    if (!was) return;
    if (ids.length === 2) {
      var o = held[ids[0] === String(e.pointerId) ? ids[1] : ids[0]];
      zoom(Math.hypot(was[0] - o[0], was[1] - o[1]) / Math.max(1, Math.hypot(e.clientX - o[0], e.clientY - o[1])));
    } else turn((e.clientX - was[0]) * .006, (e.clientY - was[1]) * .006);
    held[e.pointerId] = [e.clientX, e.clientY];
  };
  canvas.addEventListener('wheel', function (e) { e.preventDefault(); zoom(Math.exp(e.deltaY * .001)); }, {passive: false});
  canvas.onkeydown = function (e) {
    var k = {ArrowLeft: [-.1, 0], ArrowRight: [.1, 0], ArrowUp: [0, .08], ArrowDown: [0, -.08]}[e.key];
    if (k) { turn(k[0], k[1]); e.preventDefault(); } else if (e.key === '+') zoom(.9); else if (e.key === '-') zoom(1.1);
  };
  canvas.addEventListener('webglcontextlost', function (e) { e.preventDefault(); programs = null; });
  canvas.addEventListener('webglcontextrestored', start);
  $('play').onclick = function () { run(!playing); };
  $('time').oninput = function () { run(false); frame = +this.value; draw(); };
  addEventListener('resize', draw);
  run(!(window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches));
  start();
  requestAnimationFrame(tick);
  window.waterView = {show: function (f, l) { run(false); frame = f; if (l !== undefined) look = l; draw(); }, camera: function (c) { for (var k in c) camera[k] = c[k]; draw(); }, ready: function () { return !!programs; }};
}());
