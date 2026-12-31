/* A small WebGL mesh view without libraries, put into the HTML pages this server writes (view_page.py).

   var view = createView3D(canvas, mesh, handlers);

   mesh      {positions, normals?, uvs?}: Float32Arrays with three corners per triangle (9, 9 and 6 numbers each).
             Without normals the faces are flat shaded.  With groups the mesh carries its own look (setLook):
             groups: [{start, count (triangles), image: loaded Image or null, colour: [r, g, b], cut: alpha below which there is a hole, hidden}],
             tints: Uint8Array, 4 per corner.
   handlers  onPick(hit, event)   a click or tap that was not a drag; hit is null beside the mesh
             onHover(hit, event)  the pointer moved without a button; at most once per picture
             onDraw(view)         after every picture, to place labels with project()
   hit       {triangle, point: [x, y, z], barycentric: [a, b, c], distance}

   Methods: setMesh(mesh), setPose(positions, normals), setRoom({center, radius}), setColors(Uint8Array, 4 per triangle), setLines(Float32Array, 6 per line; [r, g, b]; pixels),
   setLook('colour' | 'lit' | 'clay' | 'facets', light [right, up, towards the viewer], clay [r, g, b]),
   setPattern('none' | 'checker', squares), setNavigation({left: 'rotate' | 'none'}), pick(clientX, clientY), fit(),
   getCamera(), setCamera({eye, target}), project([x, y, z]), snapshot(maxWidth, type), draw(), redraw(), dispose().

   Mouse: left drag turns, right drag moves (turns while left is 'none'), middle or Shift drag moves, wheel zooms.
   Touch: one finger turns, two fingers move and zoom.  Keys on the focused canvas: arrows turn, + and - zoom, F fits. */
function createView3D(canvas, mesh, handlers) {
  'use strict';
  handlers = handlers || {};
  var gl = canvas.getContext('webgl', {antialias: true, alpha: false}) || canvas.getContext('experimental-webgl');
  if (!gl) throw new Error('WebGL is not available');
  var FOV = 35 * Math.PI / 180, CLICK = 5;
  var data = null, buffers = {}, count = 0, lineCount = 0, lineColor = [0, 0, 0], lineWidth = 2;
  var look = null, sun = [0, 0, 1], clay = [.8, .8, .8], textures = [], pattern = 0, squares = 16, left = 'rotate', background = [.12, .13, .15], frame = 0, gone = false;
  var camera = {yaw: .6, pitch: .35, distance: 3, target: [0, 0, 0]}, box = {center: [0, 0, 0], radius: 1}, room = null;
  var pointers = {}, moved = 0, hover = null, listeners = [];

  function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function along(a, d, t) { return [a[0] + d[0] * t, a[1] + d[1] * t, a[2] + d[2] * t]; }
  function unit(a) { var l = Math.sqrt(dot(a, a)) || 1; return [a[0] / l, a[1] / l, a[2] / l]; }

  function program(vertex, fragment) {
    var p = gl.createProgram();
    [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]].forEach(function (part) {
      var s = gl.createShader(part[0]);
      gl.shaderSource(s, part[1]);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    });
    gl.linkProgram(p);
    return p;
  }
  var faces, lines, looks;
  function programs() {
    faces = program(
      'attribute vec3 position, normal; attribute vec2 uv; attribute vec4 color; uniform mat4 matrix;' +
      'varying vec3 n, p; varying vec2 t; varying vec4 c;' +
      'void main() { n = normal; p = position; t = uv; c = color; gl_Position = matrix * vec4(position, 1.); }',
      'precision highp float; uniform vec3 eye; uniform float checker, squares; varying vec3 n, p; varying vec2 t; varying vec4 c;' +
      'void main() { float l = abs(dot(normalize(n), normalize(eye - p))); vec3 k = c.rgb;' +
      'if (checker > .5) { vec2 s = floor(t * squares); k *= mod(s.x + s.y, 2.) < .5 ? 1. : .45; }' +
      'gl_FragColor = vec4(k * (.35 + .65 * l), 1.); }');
    // the same light as model_look.shades()
    looks = program(
      'attribute vec3 position, normal; attribute vec2 uv; attribute vec4 tint; uniform mat4 matrix;' +
      'varying vec3 n, p; varying vec2 t; varying vec4 c;' +
      'void main() { n = normal; p = position; t = uv; c = tint; gl_Position = matrix * vec4(position, 1.); }',
      'precision highp float; uniform vec3 eye, up, light, colour, clay; uniform float textured, cut, shaded, plain; uniform sampler2D image;' +
      'varying vec3 n, p; varying vec2 t; varying vec4 c;' +
      'void main() { vec4 k = textured > .5 ? texture2D(image, t) : vec4(1.); if (k.a < cut) discard;' +
      'vec3 m = normalize(n); if (dot(m, eye - p) < 0.) m = -m;' +
      'float l = shaded > .5 ? .34 + .1 * dot(m, up) + .62 * max(0., dot(m, light)) : 1.;' +
      'gl_FragColor = vec4((plain > .5 ? clay : k.rgb * colour * c.rgb) * l, 1.); }');
    lines = program(
      'attribute vec3 position, other; attribute float side; uniform mat4 matrix; uniform vec2 size; uniform float width;' +
      'void main() { vec4 a = matrix * vec4(position, 1.), b = matrix * vec4(other, 1.);' +
      'vec2 d = (b.xy / max(b.w, 1e-6) - a.xy / max(a.w, 1e-6)) * size; float l = length(d);' +
      'd = l > 1e-6 ? vec2(-d.y, d.x) / l : vec2(0.); a.xy += d * side * width / size * a.w; a.z -= .0006 * a.w; gl_Position = a; }',
      'precision mediump float; uniform vec3 color; void main() { gl_FragColor = vec4(color, 1.); }');
  }

  function store(name, values) {
    if (!buffers[name]) buffers[name] = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffers[name]);
    gl.bufferData(gl.ARRAY_BUFFER, values, gl.STATIC_DRAW);
  }
  function attribute(p, name, buffer, size, type, stride, offset) {
    var at = gl.getAttribLocation(p, name);
    if (at < 0) return;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffers[buffer]);
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type || gl.FLOAT, type === gl.UNSIGNED_BYTE, stride || 0, offset || 0);
  }

  function flat(P) {
    var N = new Float32Array(P.length);
    for (var i = 0; i < P.length; i += 9) {
      var a = [P[i], P[i + 1], P[i + 2]];
      var n = unit(cross(sub([P[i + 3], P[i + 4], P[i + 5]], a), sub([P[i + 6], P[i + 7], P[i + 8]], a)));
      for (var k = 0; k < 9; k++) N[i + k] = n[k % 3];
    }
    return N;
  }

  function setMesh(next) {
    if (!next.positions || next.positions.length % 9) throw new Error('positions need 9 numbers per triangle');
    data = {positions: next.positions, normals: next.normals || flat(next.positions), uvs: next.uvs, groups: next.groups, tints: next.tints, colors: null, lines: data && data.lines};
    count = next.positions.length / 3;
    var low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
    for (var i = 0; i < next.positions.length; i++) {
      var k = i % 3, v = next.positions[i];
      if (v < low[k]) low[k] = v;
      if (v > high[k]) high[k] = v;
    }
    if (count) {
      var d = sub(high, low);
      box = {center: along(low, d, .5), radius: Math.max(Math.sqrt(dot(d, d)) / 2, 1e-6)};
    }
    upload();
    redraw();
  }
  /* The same triangles in another pose: camera and bounds stay as they are.  Without normals the faces are flat shaded. */
  function setPose(positions, normals) {
    if (positions.length !== data.positions.length) throw new Error('a pose needs the triangles of the mesh');
    data.positions = positions;
    data.normals = normals || flat(positions);
    store('position', data.positions);
    store('normal', data.normals);
    redraw();
  }
  function upload() {
    store('position', data.positions);
    store('normal', data.normals);
    store('uv', data.uvs || new Float32Array(count * 2));
    if (data.groups) {
      var white = data.tints;
      if (!white) { white = new Uint8Array(count * 4); white.fill(255); }
      store('tint', white);
      data.even = false;
    } else spread();
    if (data.lines) ribbon();
  }
  function texture(image) {
    for (var i = 0; i < textures.length; i++) if (textures[i].image === image) return textures[i].texture;
    var made = gl.createTexture(), most = Math.min(4096, gl.getParameter(gl.MAX_TEXTURE_SIZE)), from = image;
    var size = function (n) { return Math.min(most, Math.pow(2, Math.round(Math.log(n) / Math.LN2))); };
    var w = size(image.naturalWidth), h = size(image.naturalHeight);
    if (w !== image.naturalWidth || h !== image.naturalHeight) {     // only sides of a power of two repeat and have smaller copies
      from = document.createElement('canvas');
      from.width = w; from.height = h;
      from.getContext('2d').drawImage(image, 0, 0, w, h);
    }
    gl.bindTexture(gl.TEXTURE_2D, made);
    gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL, gl.NONE);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, from);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    textures.push({image: image, texture: made});
    return made;
  }
  function drawLook(view, at) {
    var a = view.axes, l = unit(sun), light = along(along(along([0, 0, 0], a.right, l[0]), a.up, l[1]), a.back, l[2]);
    if (look === 'facets' && !data.even) { store('even', flat(data.positions)); data.even = true; }
    gl.useProgram(looks);
    gl.uniformMatrix4fv(at(looks, 'matrix'), false, view.m);
    gl.uniform3fv(at(looks, 'eye'), a.eye);
    gl.uniform3fv(at(looks, 'up'), a.up);
    gl.uniform3fv(at(looks, 'light'), light);
    gl.uniform3fv(at(looks, 'clay'), clay);
    gl.uniform1f(at(looks, 'shaded'), look === 'colour' ? 0 : 1);
    gl.uniform1f(at(looks, 'plain'), look === 'clay' || look === 'facets' ? 1 : 0);
    gl.uniform1i(at(looks, 'image'), 0);
    attribute(looks, 'position', 'position', 3);
    attribute(looks, 'normal', look === 'facets' ? 'even' : 'normal', 3);
    attribute(looks, 'uv', 'uv', 2);
    attribute(looks, 'tint', 'tint', 4, gl.UNSIGNED_BYTE);
    gl.activeTexture(gl.TEXTURE0);
    data.groups.forEach(function (g) {
      if (g.hidden) return;
      if (g.image) gl.bindTexture(gl.TEXTURE_2D, texture(g.image));
      gl.uniform1f(at(looks, 'textured'), g.image ? 1 : 0);
      gl.uniform1f(at(looks, 'cut'), g.image ? g.cut || 0 : 0);
      gl.uniform3fv(at(looks, 'colour'), g.colour);
      gl.drawArrays(gl.TRIANGLES, 3 * g.start, 3 * g.count);
    });
    off();
  }
  function setLook(name, light, rgb) { look = name; sun = light || sun; clay = rgb || clay; redraw(); }
  function setUVs(uvs) { data.uvs = uvs; store('uv', uvs); redraw(); }
  function setColors(rgba) { data.colors = rgba; spread(); redraw(); }
  function spread() {
    var out = new Uint8Array(count * 4), rgba = data.colors;
    for (var i = 0; i < count; i++) for (var k = 0; k < 4; k++) out[4 * i + k] = rgba ? rgba[4 * Math.floor(i / 3) + k] : 190;
    store('color', out);
  }
  function setLines(segments, color, width) {
    data.lines = segments;
    lineColor = color || lineColor;
    lineWidth = width || lineWidth;
    ribbon();
    redraw();
  }
  function ribbon() {
    // six corners per line: [own end, other end, side]
    var S = data.lines, out = new Float32Array(S.length / 6 * 42), at = 0;
    for (var i = 0; i < S.length; i += 6) {
      [[0, 1], [0, -1], [3, 1], [3, 1], [3, -1], [0, 1]].forEach(function (c) {
        for (var k = 0; k < 3; k++) { out[at + k] = S[i + c[0] + k]; out[at + 3 + k] = S[i + 3 - c[0] + k]; }
        out[at + 6] = c[1];
        at += 7;
      });
    }
    lineCount = out.length / 7;
    store('line', out);
  }

  // ---- camera -------------------------------------------------------------------------------------------------
  function axes() {
    var cp = Math.cos(camera.pitch), back = [Math.sin(camera.yaw) * cp, Math.sin(camera.pitch), Math.cos(camera.yaw) * cp];
    var right = [Math.cos(camera.yaw), 0, -Math.sin(camera.yaw)];
    return {eye: along(camera.target, back, camera.distance), back: back, right: right, up: cross(back, right)};
  }
  function matrix() {
    var a = axes(), f = 1 / Math.tan(FOV / 2), ratio = canvas.width / Math.max(1, canvas.height);
    var all = room || box, reach = Math.sqrt(dot(sub(a.eye, all.center), sub(a.eye, all.center))) + all.radius;
    var far = reach * 1.1, near = Math.max(far / 5000, (reach - 2 * all.radius) * .5);
    var wide = ratio < 1 ? f : f / ratio, high = ratio < 1 ? f * ratio : f;
    var r = a.right, u = a.up, b = a.back, m = [r[0], u[0], b[0], 0, r[1], u[1], b[1], 0, r[2], u[2], b[2], 0, -dot(r, a.eye), -dot(u, a.eye), -dot(b, a.eye), 1];
    var A = (far + near) / (near - far), B = 2 * far * near / (near - far), out = new Float32Array(16);
    for (var c = 0; c < 4; c++) {
      out[4 * c] = wide * m[4 * c];
      out[4 * c + 1] = high * m[4 * c + 1];
      out[4 * c + 2] = A * m[4 * c + 2] + B * m[4 * c + 3];
      out[4 * c + 3] = -m[4 * c + 2];
    }
    return {m: out, axes: a, wide: wide, high: high};
  }
  function fit() {
    camera.target = box.center.slice();
    camera.distance = box.radius / Math.sin(FOV / 2) * 1.02;
    redraw();
  }
  function getCamera() { return {eye: axes().eye, target: camera.target.slice()}; }
  function setCamera(next) {
    var d = sub(next.eye, next.target), l = Math.sqrt(dot(d, d));
    if (!(l > 0)) return;
    camera = {yaw: Math.atan2(d[0], d[2]), pitch: limit(Math.asin(Math.max(-1, Math.min(1, d[1] / l)))), distance: l, target: next.target.slice()};
    redraw();
  }
  function limit(pitch) { return Math.max(-1.55, Math.min(1.55, pitch)); }
  function turn(dx, dy) { camera.yaw -= dx * .008; camera.pitch = limit(camera.pitch + dy * .008); redraw(); }
  function move(dx, dy) {
    var a = axes(), s = 2 * camera.distance * Math.tan(FOV / 2) / Math.max(1, Math.min(canvas.clientHeight, canvas.clientWidth));
    camera.target = along(along(camera.target, a.right, -dx * s), a.up, dy * s);
    redraw();
  }
  function zoom(factor) { camera.distance = Math.max(box.radius * .02, Math.min(box.radius * 60, camera.distance * factor)); redraw(); }

  // ---- picking ------------------------------------------------------------------------------------------------
  function cast(origin, d, nearest, any) {
    var P = data.positions, found = -1, fu = 0, fv = 0, G = data.groups, g = 0;
    for (var i = 0; i < P.length; i += 9) {
      if (G) {
        while (g < G.length && i >= 9 * (G[g].start + G[g].count)) g++;
        if (g < G.length && G[g].hidden) { i = 9 * (G[g].start + G[g].count - 1); continue; }
      }
      var ax = P[i], ay = P[i + 1], az = P[i + 2];
      var ex = P[i + 3] - ax, ey = P[i + 4] - ay, ez = P[i + 5] - az, gx = P[i + 6] - ax, gy = P[i + 7] - ay, gz = P[i + 8] - az;
      var hx = d[1] * gz - d[2] * gy, hy = d[2] * gx - d[0] * gz, hz = d[0] * gy - d[1] * gx, det = ex * hx + ey * hy + ez * hz;
      if (det === 0) continue;
      var sx = origin[0] - ax, sy = origin[1] - ay, sz = origin[2] - az, u = (sx * hx + sy * hy + sz * hz) / det;
      if (u < 0 || u > 1) continue;
      var qx = sy * ez - sz * ey, qy = sz * ex - sx * ez, qz = sx * ey - sy * ex, v = (d[0] * qx + d[1] * qy + d[2] * qz) / det;
      if (v < 0 || u + v > 1) continue;
      var t = (gx * qx + gy * qy + gz * qz) / det;
      if (t > 0 && t < nearest) {
        nearest = t; found = i / 9; fu = u; fv = v;
        if (any) break;
      }
    }
    return found < 0 ? null : {triangle: found, point: along(origin, d, nearest), barycentric: [1 - fu - fv, fu, fv], distance: nearest};
  }
  function pick(clientX, clientY) {
    if (!count) return null;
    var area = canvas.getBoundingClientRect(), view = matrix(), a = view.axes;
    var x = ((clientX - area.left) / area.width * 2 - 1) / view.wide, y = (1 - (clientY - area.top) / area.height * 2) / view.high;
    return cast(a.eye, unit(along(along(along([0, 0, 0], a.right, x), a.up, y), a.back, -1)), Infinity, false);
  }
  /* {x, y} in CSS pixels from the corner of the canvas, visible: in front of the camera and inside the picture,
     hidden: a face of the mesh lies before the point. */
  function project(point) {
    var view = matrix(), m = view.m, w = m[3] * point[0] + m[7] * point[1] + m[11] * point[2] + m[15];
    var x = (m[0] * point[0] + m[4] * point[1] + m[8] * point[2] + m[12]) / w, y = (m[1] * point[0] + m[5] * point[1] + m[9] * point[2] + m[13]) / w;
    var d = sub(point, view.axes.eye), l = Math.sqrt(dot(d, d));
    return {x: (x + 1) / 2 * canvas.clientWidth, y: (1 - y) / 2 * canvas.clientHeight,
            visible: w > 0 && Math.abs(x) <= 1 && Math.abs(y) <= 1,
            hidden: !!(count && l > 0 && cast(view.axes.eye, unit(d), l - box.radius * .004, true))};
  }

  // ---- drawing ------------------------------------------------------------------------------------------------
  function draw() {
    if (frame) { cancelAnimationFrame(frame); frame = 0; }
    if (gone || gl.isContextLost()) return;
    var ratio = window.devicePixelRatio || 1, w = Math.max(1, Math.round(canvas.clientWidth * ratio)), h = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
    gl.viewport(0, 0, w, h);
    gl.clearColor(background[0], background[1], background[2], 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    var view = matrix(), at = function (p, name) { return gl.getUniformLocation(p, name); };
    if (count && data.groups) drawLook(view, at);
    else if (count) {
      gl.useProgram(faces);
      gl.uniformMatrix4fv(at(faces, 'matrix'), false, view.m);
      gl.uniform3fv(at(faces, 'eye'), view.axes.eye);
      gl.uniform1f(at(faces, 'checker'), pattern);
      gl.uniform1f(at(faces, 'squares'), squares);
      attribute(faces, 'position', 'position', 3);
      attribute(faces, 'normal', 'normal', 3);
      attribute(faces, 'uv', 'uv', 2);
      attribute(faces, 'color', 'color', 4, gl.UNSIGNED_BYTE);
      gl.drawArrays(gl.TRIANGLES, 0, count);
      off();
    }
    if (lineCount) {
      gl.useProgram(lines);
      gl.uniformMatrix4fv(at(lines, 'matrix'), false, view.m);
      gl.uniform2f(at(lines, 'size'), w, h);
      gl.uniform1f(at(lines, 'width'), lineWidth * ratio);
      gl.uniform3fv(at(lines, 'color'), lineColor);
      attribute(lines, 'position', 'line', 3, gl.FLOAT, 28, 0);
      attribute(lines, 'other', 'line', 3, gl.FLOAT, 28, 12);
      attribute(lines, 'side', 'line', 1, gl.FLOAT, 28, 24);
      gl.drawArrays(gl.TRIANGLES, 0, lineCount);
      off();
    }
    if (handlers.onDraw) handlers.onDraw(self);
  }
  function off() { for (var i = 0; i < 4; i++) gl.disableVertexAttribArray(i); }
  function redraw() { if (!frame && !gone) frame = requestAnimationFrame(function () { frame = 0; draw(); }); }
  /* The present picture as a data URL, at most maxWidth pixels wide; type 'image/jpeg' (default) or 'image/png'. */
  function snapshot(maxWidth, type) {
    draw();  // the picture is only readable in the same task as it was drawn
    var scale = Math.min(1, (maxWidth || canvas.width) / canvas.width), copy = document.createElement('canvas');
    copy.width = Math.max(1, Math.round(canvas.width * scale));
    copy.height = Math.max(1, Math.round(canvas.height * scale));
    copy.getContext('2d').drawImage(canvas, 0, 0, copy.width, copy.height);
    return copy.toDataURL(type || 'image/jpeg', .85);
  }

  // ---- pointer ------------------------------------------------------------------------------------------------
  function on(target, name, run, options) { target.addEventListener(name, run, options); listeners.push([target, name, run, options]); }
  function held() { return Object.keys(pointers).map(function (k) { return pointers[k]; }); }
  on(canvas, 'pointerdown', function (e) {
    if (!held().length) moved = 0;
    pointers[e.pointerId] = {x: e.clientX, y: e.clientY, startX: e.clientX, startY: e.clientY, button: e.button, shift: e.shiftKey};
    if (held().length > 1) moved = Infinity;
    try { canvas.setPointerCapture(e.pointerId); } catch (ignored) { /* the pointer is already gone */ }
    if (e.button === 1) e.preventDefault();
  });
  on(canvas, 'pointermove', function (e) {
    var p = pointers[e.pointerId], all = held();
    if (!p) {
      if (handlers.onHover && !hover) requestAnimationFrame(function () { var last = hover; hover = null; if (!gone && last) handlers.onHover(pick(last.clientX, last.clientY), last); });
      hover = e;
      return;
    }
    var dx = e.clientX - p.x, dy = e.clientY - p.y;
    moved = Math.max(moved, Math.abs(e.clientX - p.startX), Math.abs(e.clientY - p.startY));
    if (all.length === 2) {
      var o = all[0] === p ? all[1] : all[0], before = Math.hypot(p.x - o.x, p.y - o.y), after = Math.hypot(e.clientX - o.x, e.clientY - o.y);
      if (before > 0 && after > 0) zoom(before / after);
      move(dx / 2, dy / 2);
    } else if (moved > CLICK) {
      if (p.button === 0 && !p.shift) { if (left === 'rotate') turn(dx, dy); }
      else if (p.button === 2 && !p.shift && left === 'none') turn(dx, dy);
      else if (p.button !== 0 || left === 'rotate') move(dx, dy);
    }
    p.x = e.clientX; p.y = e.clientY;
  });
  on(canvas, 'pointerup', function (e) {
    var p = pointers[e.pointerId];
    delete pointers[e.pointerId];
    if (p && p.button === 0 && moved <= CLICK && handlers.onPick) handlers.onPick(pick(e.clientX, e.clientY), e);
  });
  on(canvas, 'pointercancel', function (e) { delete pointers[e.pointerId]; });
  on(canvas, 'pointerleave', function (e) { if (!pointers[e.pointerId] && handlers.onHover) { hover = null; handlers.onHover(null, e); } });
  on(canvas, 'contextmenu', function (e) { e.preventDefault(); });
  on(canvas, 'wheel', function (e) { e.preventDefault(); zoom(Math.exp(Math.max(-80, Math.min(80, e.deltaY * (e.deltaMode === 1 ? 30 : 1))) * .002)); }, {passive: false});
  on(canvas, 'keydown', function (e) {
    var step = {ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20]}[e.key];
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (step) turn(step[0], step[1]);
    else if (e.key === '+' || e.key === '=') zoom(.9);
    else if (e.key === '-') zoom(1.1);
    else if (e.key === 'f' || e.key === 'F') fit();
    else return;
    e.preventDefault();
  });
  on(canvas, 'webglcontextlost', function (e) { e.preventDefault(); });
  on(canvas, 'webglcontextrestored', function () { buffers = {}; textures = []; programs(); upload(); redraw(); });
  on(window, 'resize', redraw);
  var watcher = window.ResizeObserver ? new ResizeObserver(redraw) : null;
  if (watcher) watcher.observe(canvas);
  canvas.style.touchAction = 'none';
  if (!canvas.hasAttribute('tabindex')) canvas.tabIndex = 0;

  var self = {
    setMesh: setMesh, setPose: setPose, setUVs: setUVs, setColors: setColors, setLines: setLines, fit: fit, draw: draw, redraw: redraw, pick: pick, project: project,
    getCamera: getCamera, setCamera: setCamera, snapshot: snapshot, setLook: setLook,
    setPattern: function (name, n) { pattern = name === 'checker' ? 1 : 0; squares = n || squares; redraw(); },
    setNavigation: function (o) { left = o.left === 'none' ? 'none' : 'rotate'; },
    /* What every pose lies in, {center, radius}, so that nothing is cut off while the mesh moves. */
    setRoom: function (sphere) { room = sphere; redraw(); },
    setBackground: function (rgb) { background = rgb; redraw(); },
    dispose: function () {
      gone = true;
      if (frame) cancelAnimationFrame(frame);
      if (watcher) watcher.disconnect();
      listeners.forEach(function (l) { l[0].removeEventListener(l[1], l[2], l[3]); });
      Object.keys(buffers).forEach(function (k) { gl.deleteBuffer(buffers[k]); });
      textures.forEach(function (t) { gl.deleteTexture(t.texture); });
    }
  };
  programs();
  setMesh(mesh);
  fit();
  return self;
}
