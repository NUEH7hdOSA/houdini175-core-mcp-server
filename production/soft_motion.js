/* The page of soft_motion: the same character twice, stiff and with its soft places swinging live, with sliders (soft_motion.py writes its data). */
(function () {
  'use strict';
  var JA = /^ja/i.test(navigator.language || '');
  var TEXT = JA ? {
    about: '左は揺れなし、右は揺れありです。揺れはこのページがその場で計算しています。', motion: '動き', still: '揺れなし', swinging: '揺れあり', which: '調整する場所', all: '全部', amount: '揺れの大きさ', hertz: 'かたさ', settle: '収まるまでの時間',
    softer: 'やわらかい', firmer: 'かたい', quick: 'すぐ収まる', long: '長く揺れる', poke: 'つつく', reset: '初めの値に戻す', heat: '動いた量を色で見る', now: '今の動き', give: 'この設定をAIに渡す', speed: '速さ', play: '▶ 再生', stop: '■ 停止', seconds: '秒', times: '回/秒', close: '閉じる',
    copy: 'コピー', copied: 'コピーしました', tellTitle: 'AIに渡す文', tellText: '次の文をAIに渡すと、この設定でモデルを作り直せます。', ask: '肌の揺れを次の設定で作り直してください（soft_motion）。', hint: 'ドラッグで回転、右ドラッグで移動、ホイールで拡大。体をクリックすると、そこをつつきます', no3d: 'このブラウザーでは3D表示を使えません。', mixed: '場所ごとに違います',
    ready: {jump: '跳んで着地', walk: '歩く', run: '走る', twist: 'ひねって止まる'}, places: {belly: 'お腹', thigh: '太もも', calf: 'ふくらはぎ', arm: '二の腕', cheek: '頬', cheeks: '頬'}, sides: {l: '左', r: '右'}
  } : {
    about: 'Left: stiff. Right: with the soft places swinging. This page works the swinging out as it plays.', motion: 'Motion', still: 'Stiff', swinging: 'Swinging', which: 'Place to adjust', all: 'All', amount: 'Amount', hertz: 'Firmness', settle: 'Time to settle',
    softer: 'softer', firmer: 'firmer', quick: 'quickly', long: 'swings on', poke: 'Poke', reset: 'First values', heat: 'Colour by movement', now: 'Movement now', give: 'Give these values to the AI', speed: 'Speed', play: '▶ Play', stop: '■ Stop', seconds: ' s', times: '', close: 'Close',
    copy: 'Copy', copied: 'Copied', tellTitle: 'Text for the AI', tellText: 'With this text the AI can make the model again with these values.', ask: 'Please make the swinging again with these values (soft_motion).', hint: 'Drag to turn, right-drag to move, wheel to zoom. Click the body to poke it', no3d: 'This browser cannot show 3D.', mixed: 'differs',
    ready: {jump: 'Jump and land', walk: 'Walk', run: 'Run', twist: 'Twist and stop'}, places: {}, sides: {l: 'left', r: 'right'}
  };
  var SKIN = [214, 176, 154], OTHER = [[104, 136, 176], [118, 158, 134], [150, 130, 178], [170, 136, 160]], G = 9.81;
  var data = pageData('soft'), $ = function (id) { return document.getElementById(id); };
  document.documentElement.lang = JA ? 'ja' : 'en';
  Array.prototype.forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = TEXT[e.getAttribute('data-text')]; });
  document.title = $('title').textContent = data.title;

  var matrices = unpackArray(data.matrices), row = data.joints * 12, now = new Float32Array(row), view = null;
  var parts = data.parts.map(function (raw, i) {
    var p = {points: unpackArray(raw.points), held: unpackArray(raw.held), joints: unpackArray(raw.joints), shares: unpackArray(raw.shares), triangles: unpackArray(raw.triangles), colour: i ? OTHER[(i - 1) % OTHER.length] : SKIN};
    p.soft = new Float32Array(p.points.length); p.moved = new Float32Array(p.points.length / 3);
    p.posed = [new Float32Array(p.points.length), new Float32Array(p.points.length)];
    p.normals = [new Float32Array(p.points.length), new Float32Array(p.points.length)];
    return p;
  });
  var places = data.places.map(function (raw) {
    var k = raw.omega.length;
    var p = {raw: raw, k: k, group: raw.name.replace(/_[lr]$/, ''), x: new Float64Array(k), v: new Float64Array(k), values: new Float64Array(k), last: null, speed: null,
             amount: raw.amount, hertz: raw.hertz, settle: raw.settle, moves: raw.moves.map(function (m) { return {part: m.part, vertices: unpackArray(m.vertices), values: unpackArray(m.values)}; })};
    p.owns = {};
    p.moves.forEach(function (m) { Array.prototype.forEach.call(m.vertices, function (v) { p.owns[m.part + ' ' + v] = true; }); });
    return p;
  });
  var first = 0, motions = data.motions.map(function (m) { var out = {name: m.ready && TEXT.ready[m.name] || m.name, first: first, times: m.times, loop: m.loop, long: m.times[m.times.length - 1] - m.times[0]}; first += m.times.length; return out; });
  var motion = motions[0], clock = 0, playing = true, wait = 0;

  // ---- springs: the same steps as soft_shapes.drive and soft_motion.gd ----------------------------------------
  function step(p, dt) {
    var m = 12 * p.raw.at, a = p.raw.anchor, T = now, at = [0, 1, 2].map(function (r) { return T[m + r] * a[0] + T[m + 3 + r] * a[1] + T[m + 6 + r] * a[2] + T[m + 9 + r]; });
    var turn = [0, 1, 2].map(function (c) { var q = [T[m + 3 * c], T[m + 3 * c + 1], T[m + 3 * c + 2]], l = Math.hypot(q[0], q[1], q[2]) || 1; return q.map(function (v) { return v / l; }); });
    var speed = p.last ? at.map(function (v, r) { return (v - p.last[r]) / dt; }) : null, before = p.speed || speed;
    var blow = [0, 1, 2].map(function (c) {
      var lean = -G * turn[c][1] - G * p.raw.down[c];
      return lean * dt - (speed ? (speed[0] - before[0]) * turn[c][0] + (speed[1] - before[1]) * turn[c][1] + (speed[2] - before[2]) * turn[c][2] : 0);
    });
    p.last = at; p.speed = speed;
    var scale = p.hertz / p.raw.hertz, decay = Math.min(3 / p.settle, .999 * p.raw.omega[0] * scale);
    for (var i = 0; i < p.k; i++) {
      var o = p.raw.omega[i] * scale, w = Math.sqrt(Math.max(o * o - decay * decay, 1e-9)), e = Math.exp(-decay * dt), c = Math.cos(w * dt), s = Math.sin(w * dt) / w;
      var x = p.x[i], v = p.v[i] + p.amount * (p.raw.push[i][0] * blow[0] + p.raw.push[i][1] * blow[1] + p.raw.push[i][2] * blow[2]);
      p.x[i] = e * (x * (c + decay * s) + v * s);
      p.v[i] = e * (v * (c - decay * s) - o * o * x * s);
    }
    var r = 0;
    for (i = 0; i < p.k; i++) { p.values[i] = p.x[i] * p.raw.size[i] / p.raw.limit; r += p.values[i] * p.values[i]; }
    r = Math.sqrt(r);
    p.size = Math.tanh(r) * p.raw.limit;
    if (r > 1e-9) for (i = 0; i < p.k; i++) p.values[i] *= Math.tanh(r) / r;
  }
  function calm(p) { p.x.fill(0); p.v.fill(0); p.last = p.speed = null; }
  function parted() { places.forEach(function (p) { p.last = p.speed = null; }); }        // the pose jumps: no blow from it

  // ---- poses --------------------------------------------------------------------------------------------------
  function mix(t) {
    var T = motion.times, a = 0, b = T.length - 1;
    while (b - a > 1) { var m = (a + b) >> 1; if (T[m] <= t) a = m; else b = m; }
    var s = T.length > 1 ? Math.max(0, Math.min(1, (t - T[a]) / (T[b] - T[a]))) : 0, i = (motion.first + a) * row, j = (motion.first + b) * row;
    for (var k = 0; k < row; k++) now[k] = matrices[i + k] * (1 - s) + matrices[j + k] * s;
  }
  function bend() {
    parts.forEach(function (p) { p.soft.set(p.points); p.moved.fill(0); });
    places.forEach(function (p) {
      p.moves.forEach(function (m) {
        var part = parts[m.part], S = part.soft, V = m.values, k = p.k, n = 0;
        for (var i = 0; i < m.vertices.length; i++) {
          var v = m.vertices[i], x = 0, y = 0, z = 0;
          for (var q = 0; q < k; q++, n += 3) { x += p.values[q] * V[n]; y += p.values[q] * V[n + 1]; z += p.values[q] * V[n + 2]; }
          S[3 * v] += x; S[3 * v + 1] += y; S[3 * v + 2] += z;
          part.moved[v] = Math.max(part.moved[v], Math.sqrt(x * x + y * y + z * z));
        }
      });
    });
  }
  function skin(p, P, out, shift) {
    for (var v = 0, at = 0, m = now; v < p.held.length; v++) {
      var x = P[3 * v], y = P[3 * v + 1], z = P[3 * v + 2], X = shift, Y = 0, Z = 0;
      for (var k = 0; k < p.held[v]; k++, at++) {
        var j = 12 * p.joints[at], w = p.shares[at];
        X += w * (m[j] * x + m[j + 3] * y + m[j + 6] * z + m[j + 9]);
        Y += w * (m[j + 1] * x + m[j + 4] * y + m[j + 7] * z + m[j + 10]);
        Z += w * (m[j + 2] * x + m[j + 5] * y + m[j + 8] * z + m[j + 11]);
      }
      out[3 * v] = X; out[3 * v + 1] = Y; out[3 * v + 2] = Z;
    }
  }
  function shade(P, N, T) {
    N.fill(0);
    for (var t = 0; t < T.length; t += 3) {
      var a = 3 * T[t], b = 3 * T[t + 1], c = 3 * T[t + 2];
      var ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2], vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
      var x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
      N[a] += x; N[a + 1] += y; N[a + 2] += z; N[b] += x; N[b + 1] += y; N[b + 2] += z; N[c] += x; N[c + 1] += y; N[c + 2] += z;
    }
  }
  var corners = parts.reduce(function (n, p) { return n + p.triangles.length; }, 0), flatP = new Float32Array(6 * corners), flatN = new Float32Array(6 * corners);
  function spread(name, out) {
    var at = 0;
    [0, 1].forEach(function (twin) { parts.forEach(function (p) {
      for (var i = 0, A = p[name][twin], T = p.triangles; i < T.length; i++) { var v = 3 * T[i]; out[at++] = A[v]; out[at++] = A[v + 1]; out[at++] = A[v + 2]; }
    }); });
    return out;
  }
  function colours() {
    var out = new Uint8Array(8 * corners / 3), at = 0, heat = $('heat').checked, top = .03 * data.tall / 1.7;
    [0, 1].forEach(function (twin) { parts.forEach(function (p) {
      for (var i = 0, T = p.triangles; i < T.length; i += 3) {
        var s = twin && heat ? Math.min(1, (p.moved[T[i]] + p.moved[T[i + 1]] + p.moved[T[i + 2]]) / 3 / top) : 0, c = p.colour;
        out[at++] = c[0] + (230 - c[0]) * s; out[at++] = c[1] + (50 - c[1]) * s; out[at++] = c[2] + (30 - c[2]) * s; out[at++] = 255;
      }
    }); });
    return out;
  }
  var apart = .5 * Math.max(data.wide * .8, .55 * data.tall);
  function pose() {
    bend();
    parts.forEach(function (p) {
      skin(p, p.points, p.posed[0], -apart); skin(p, p.soft, p.posed[1], apart);
      shade(p.posed[0], p.normals[0], p.triangles); shade(p.posed[1], p.normals[1], p.triangles);
    });
  }
  var coloured = false;
  function show() {
    pose();
    if (view) {
      view.setPose(spread('posed', flatP), spread('normals', flatN));
      if ($('heat').checked || coloured) { view.setColors(colours()); coloured = $('heat').checked; }
    }
    $('time').value = motion.long ? clock / motion.long : 0;
    $('clock').textContent = clock.toFixed(2) + TEXT.seconds;
    places.forEach(function (p) { p.bar.style.transform = 'scaleX(' + Math.min(1, (p.size || 0) / p.raw.limit).toFixed(3) + ')'; p.number.textContent = (1000 * (p.size || 0)).toFixed(0) + ' mm'; });
  }

  // ---- time ---------------------------------------------------------------------------------------------------
  var then = 0;
  function frame(stamp) {
    var dt = Math.min(.05, (stamp - then) / 1000 || .016) * Number($('speed').value);
    then = stamp;
    if (!document.hidden && dt > 0) { advance(dt); show(); }
    requestAnimationFrame(frame);
  }
  function advance(dt) {
    var parts = Math.max(1, Math.ceil(dt / .017)), h = dt / parts;
    while (parts--) {
      if (playing && motion.long > 0) {
        clock += h;
        if (clock > motion.long) {
          if (motion.loop) clock %= motion.long;
          else { clock = 0; parted(); }
        }
      }
      mix(motion.times[0] + clock);
      places.forEach(function (p) { step(p, h); });
    }
  }
  function choose(m) {
    motion = m; clock = 0; parted();
    Array.prototype.forEach.call($('motions').querySelectorAll('button'), function (b) { b.setAttribute('aria-pressed', String(b.motion === m)); });
  }
  function run(on) { playing = on; $('play').textContent = on ? TEXT.stop : TEXT.play; }

  // ---- sliders ------------------------------------------------------------------------------------------------
  function element(tag, text, className) { var e = document.createElement(tag); if (text) e.textContent = text; if (className) e.className = className; return e; }
  function groupName(g) { return TEXT.places[g] || g; }
  function called(p) { var side = p.raw.name.slice(p.group.length + 1); return JA ? (TEXT.sides[side] || '') + groupName(p.group) : groupName(p.group) + (side ? ' ' + TEXT.sides[side] : ''); }
  function picked() { var g = $('which').value; return places.filter(function (p) { return g === '*' || p.group === g; }); }
  var WORD = {amount: function (v) { return v.toFixed(2) + 'x'; }, hertz: function (v) { return v.toFixed(1) + (TEXT.times ? ' ' + TEXT.times : ' Hz'); }, settle: function (v) { return v.toFixed(2) + TEXT.seconds; }};
  function read() {
    var some = picked();
    ['amount', 'hertz', 'settle'].forEach(function (key) {
      var v = some[0][key], same = some.every(function (p) { return Math.abs(p[key] - v) < 1e-9; });
      $(key).value = same ? v : some.reduce(function (s, p) { return s + p[key]; }, 0) / some.length;
      $(key + 'Out').textContent = same ? WORD[key](v) : TEXT.mixed;
    });
  }
  ['amount', 'hertz', 'settle'].forEach(function (key) {
    $(key).addEventListener('input', function () {
      var value = Number(this.value);
      picked().forEach(function (p) { p[key] = value; });
      $(key + 'Out').textContent = WORD[key](value);
    });
  });
  function push(p, way) { for (var i = 0; i < p.k; i++) p.v[i] += p.raw.push[i][0] * way[0] + p.raw.push[i][1] * way[1] + p.raw.push[i][2] * way[2]; }
  /* A blow in the world, turned into the axes of the joint. */
  function poke(p, way) {
    var m = 12 * p.raw.at;
    push(p, [0, 1, 2].map(function (c) { var q = [now[m + 3 * c], now[m + 3 * c + 1], now[m + 3 * c + 2]], l = Math.hypot(q[0], q[1], q[2]) || 1; return (q[0] * way[0] + q[1] * way[1] + q[2] * way[2]) / l; }));
  }
  function clicked(hit) {
    if (!hit) return;
    var t = hit.triangle, eye = view.getCamera(), d = eye.target.map(function (v, i) { return v - eye.eye[i]; }), l = Math.hypot(d[0], d[1], d[2]), all = corners / 3;
    t %= all;
    parts.some(function (part, n) {
      if (t >= part.triangles.length / 3) { t -= part.triangles.length / 3; return false; }
      places.forEach(function (p) { if (p.owns[n + ' ' + part.triangles[3 * t]]) poke(p, d.map(function (v) { return 1.2 * v / l; })); });
      return true;
    });
  }
  $('which').appendChild(new Option(TEXT.all, '*'));
  places.forEach(function (p, i) {
    if (!places.slice(0, i).some(function (q) { return q.group === p.group; })) $('which').appendChild(new Option(groupName(p.group), p.group));
    var li = $('moves').appendChild(element('li'));
    li.appendChild(element('span', called(p)));
    p.number = li.appendChild(element('span'));
    p.bar = li.appendChild(element('i'));
  });
  $('which').addEventListener('change', read);
  $('poke').addEventListener('click', function () { picked().forEach(function (p) { poke(p, [0, -.9, -.6]); }); });
  $('reset').addEventListener('click', function () { places.forEach(function (p) { p.amount = p.raw.amount; p.hertz = p.raw.hertz; p.settle = p.raw.settle; }); read(); });
  $('play').addEventListener('click', function () { run(!playing); });
  $('time').addEventListener('input', function () { run(false); clock = Number(this.value) * motion.long; parted(); });
  $('give').addEventListener('click', function () {
    var seen = {}, lines = [];
    places.forEach(function (p) {
      if (seen['g ' + p.group]) return;
      seen['g ' + p.group] = true;
      lines.push(p.group + ': amount ' + Number(p.amount.toFixed(3)) + ', hertz ' + Number(p.hertz.toFixed(2)) + ', settle ' + Number(p.settle.toFixed(3)));
    });
    $('tellAsk').value = [TEXT.ask, data.title].concat(lines).join('\n');
    $('copy').textContent = TEXT.copy;
    $('tell').showModal();
    $('tellAsk').select();
  });
  $('close').addEventListener('click', function () { $('tell').close(); });
  $('copy').addEventListener('click', function () {
    $('tellAsk').select();
    var done = function () { $('copy').textContent = TEXT.copied; };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText($('tellAsk').value).then(done, function () { if (document.execCommand('copy')) done(); });
    else if (document.execCommand('copy')) done();
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== ' ' || $('tell').open || /^(BUTTON|SELECT|TEXTAREA|INPUT)$/.test(e.target.tagName)) return;
    e.preventDefault(); run(!playing);
  });

  // ---- start --------------------------------------------------------------------------------------------------
  motions.forEach(function (m) { var b = element('button', m.name); b.type = 'button'; b.motion = m; b.addEventListener('click', function () { choose(m); run(true); }); $('motions').appendChild(b); });
  /* the names stand over the two figures */
  function names() {
    [['nameStill', -apart], ['nameSoft', apart]].forEach(function (n) { var at = view.project([n[1], .5 * data.tall, 0]); $(n[0]).hidden = !(at && at.visible); if (at) $(n[0]).style.left = at.x + 'px'; });
  }
  choose(motions[0]); run(true); read(); mix(motion.times[0]); pose();
  try {
    view = createView3D($('model'), {positions: spread('posed', flatP), normals: spread('normals', flatN)}, {onPick: clicked, onDraw: function () { if (view) names(); }});
    view.setColors(colours());
    view.setRoom({center: [0, .55 * data.tall, 0], radius: 1.6 * data.tall});
    view.setCamera({eye: [.86 * data.tall, .82 * data.tall, 2 * data.tall], target: [0, .58 * data.tall, 0]});
    var ground = [], wide = .3 * data.tall;           // the floor, so that a landing is seen as one
    [-apart, apart].forEach(function (x) { for (var i = -2; i <= 2; i++) { var s = i * wide / 2; ground.push(x - wide, data.floor, s, x + wide, data.floor, s, x + s, data.floor, -wide, x + s, data.floor, wide); } });
    view.setLines(new Float32Array(ground), [.36, .39, .45], 1.5);
  } catch (e) { $('hint').textContent = TEXT.no3d; }
  window.softMotion = {advance: advance, show: show, places: places, choose: function (i) { choose(motions[i]); }, calm: function () { places.forEach(calm); }, run: run};      // for tests
  requestAnimationFrame(frame);
})();
