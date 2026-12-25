/* The uv page: the 2D map and the 3D model side by side, tied by island and face (uv_view.py writes its data). */
(function () {
  'use strict';
  var JA = /^ja/i.test(navigator.language || '');
  var TEXT = JA ? {
    use: 'テクスチャ使用率', islands: 'アイランド', overlap: '重なり', stretched: '伸びの大きい面', seam: 'シームの長さ', none: 'なし',
    again: '再試行', take: 'この案を使う', byIsland: 'アイランドの色', byStretch: '伸び', checker: 'チェッカー', show: '表示',
    hint2: 'クリックで選択、ドラッグで移動、ホイールで拡大', hint3: 'クリックで選択、ドラッグで回転、右ドラッグで移動、ホイールで拡大',
    pick: 'アイランドか面をクリックすると、両方の画面で同じ場所が光ります。', island: 'アイランド ', faces: '面', ofUse: 'テクスチャの', stretch: '最大の伸び ', times: '倍', face: '選んだ面 ',
    best: '自動の選択', why: '自動の選択は、使用率の高さ、伸びと重なりの少なさ、シームの短さを合わせた点数で決めています。', pattern: '案 ', close: '閉じる', copy: 'コピー', copied: 'コピーしました', part: '対象',
    moreTitle: 'ほかの案を作る', moreText: '用意された案はすべて表示しました。次の文をAIに渡すと、別の案を作ります。',
    takeTitle: 'この案を使う', takeText: '次の文をAIに渡すと、このレイアウトで仕上げます。',
    ask: function (n, s) { return 'uv_auto ノード「' + n + '」を ' + JSON.stringify(s) + ' にして、ジョブを作り直してください。'; },
    no3d: 'このブラウザーでは3D表示を使えません。', bad: '重なりか、面積のない面があります。', scale: '4倍以上', tile: 'UVが0〜1の外まで広がっています。'
  } : {
    use: 'Texture use', islands: 'Islands', overlap: 'Overlap', stretched: 'Strongly stretched', seam: 'Seam length', none: 'none',
    again: 'Reroll', take: 'Use this layout', byIsland: 'Island colours', byStretch: 'Stretch', checker: 'Checker', show: 'Show',
    hint2: 'Click to select, drag to move, wheel to zoom', hint3: 'Click to select, drag to turn, right-drag to move, wheel to zoom',
    pick: 'Click an island or a face: the same place lights up in both views.', island: 'Island ', faces: ' faces', ofUse: 'of the texture: ', stretch: 'largest stretch ', times: 'x', face: 'selected face ',
    best: 'picked', why: 'The picked layout has the best score: high texture use, little stretch and overlap, short seams.', pattern: 'Layout ', close: 'Close', copy: 'Copy', copied: 'Copied', part: 'Part',
    moreTitle: 'Make other layouts', moreText: 'You have seen every layout made so far. Give this text to the AI for new ones.',
    takeTitle: 'Use this layout', takeText: 'Give this text to the AI to finish with this layout.',
    ask: function (n, s) { return 'Set the uv_auto node "' + n + '" to ' + JSON.stringify(s) + ' and run the job again.'; },
    no3d: 'This browser cannot show 3D.', bad: 'There is overlap, or a face without area.', scale: '4x or more', tile: 'The uv reaches beyond the 0-1 square.'
  };
  var data = pageData('uv'), $ = function (id) { return document.getElementById(id); };
  document.documentElement.lang = JA ? 'ja' : 'en';
  Array.prototype.forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = TEXT[e.getAttribute('data-text')]; });

  var part, pattern, mode = 'island', picked = null, hovered = null, view3d = null, seen = {};
  var map = $('map'), ink = map.getContext('2d'), eye = {x: 0, y: 0, size: 100}, waiting = 0;

  function open(raw) {
    if (raw.ready) return raw;
    var sizes = unpackArray(raw.sizes), corners = unpackArray(raw.corners), points = unpackArray(raw.points);
    var start = new Uint32Array(sizes.length + 1), triangles = 0;
    for (var f = 0; f < sizes.length; f++) { start[f + 1] = start[f] + sizes[f]; triangles += sizes[f] - 2; }
    var positions = new Float32Array(triangles * 9), triFace = new Uint32Array(triangles), triCorner = new Uint32Array(triangles * 3), t = 0;
    for (f = 0; f < sizes.length; f++) for (var k = 1; k < sizes[f] - 1; k++, t++) {
      triFace[t] = f;
      [start[f], start[f] + k, start[f] + k + 1].forEach(function (c, n) {
        triCorner[3 * t + n] = c;
        for (var a = 0; a < 3; a++) positions[9 * t + 3 * n + a] = points[3 * corners[c] + a];
      });
    }
    return Object.assign(raw, {ready: true, start: start, corners: corners, points: points, positions: positions, triFace: triFace, triCorner: triCorner});
  }
  function unfold(shape, p) {
    if (p.ready) return p;
    var raw = unpackArray(p.uv), uv = new Float32Array(raw.length), whole = p.uv.type === 'H';
    for (var i = 0; i < raw.length; i++) uv[i] = whole ? raw[i] / 65535 : raw[i];
    p.uvs = uv;
    p.island = unpackArray(p.islands);
    p.stretch = unpackArray(p.stretch);
    p.edges = unpackArray(p.borders);
    var number = 0, f, k;
    for (f = 0; f < p.island.length; f++) number = Math.max(number, p.island[f] + 1);
    p.fills = []; p.outlines = []; p.count = new Uint32Array(number); p.area = new Float64Array(number); p.worst = new Float32Array(number);
    for (k = 0; k < number; k++) { p.fills.push(new Path2D()); p.outlines.push(new Path2D()); }
    p.wires = new Path2D();
    for (f = 0; f < p.island.length; f++) {
      var a = shape.start[f], b = shape.start[f + 1], n = p.island[f], sum = 0;
      for (k = a; k < b; k++) {
        var j = k + 1 < b ? k + 1 : a;
        sum += uv[2 * k] * uv[2 * j + 1] - uv[2 * k + 1] * uv[2 * j];
      }
      facePath(p.fills[n], shape, uv, f);
      facePath(p.wires, shape, uv, f);
      p.count[n]++; p.area[n] += Math.abs(sum) / 2; p.worst[n] = Math.max(p.worst[n], p.stretch[f]);
    }
    var lines = new Float32Array(p.edges.length / 2 * 6);
    for (var e = 0; e < p.edges.length; e += 2) {
      f = p.edges[e];
      var c = shape.start[f] + p.edges[e + 1], d = c + 1 < shape.start[f + 1] ? c + 1 : shape.start[f];
      p.outlines[p.island[f]].moveTo(uv[2 * c], uv[2 * c + 1]);
      p.outlines[p.island[f]].lineTo(uv[2 * d], uv[2 * d + 1]);
      for (k = 0; k < 3; k++) { lines[3 * e + k] = shape.points[3 * shape.corners[c] + k]; lines[3 * e + 3 + k] = shape.points[3 * shape.corners[d] + k]; }
    }
    p.lines = lines;
    var spread = new Float32Array(shape.triCorner.length * 2);
    for (k = 0; k < shape.triCorner.length; k++) { spread[2 * k] = uv[2 * shape.triCorner[k]]; spread[2 * k + 1] = uv[2 * shape.triCorner[k] + 1]; }
    p.spread = spread;
    p.ready = true;
    return p;
  }
  function facePath(path, shape, uv, f) {
    for (var k = shape.start[f]; k < shape.start[f + 1]; k++) path[k === shape.start[f] ? 'moveTo' : 'lineTo'](uv[2 * k], uv[2 * k + 1]);
    path.closePath();
  }

  // ---- colours ------------------------------------------------------------------------------------------------
  function hue(n) { return (n * 137.508 + 205) % 360; }
  function rgb(h, s, l) {
    var f = function (n) { var k = (n + h / 30) % 12, a = s * Math.min(l, 1 - l); return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1)))); };
    return [f(0), f(8), f(4)];
  }
  function heat(s) {
    var t = Math.min(1, Math.max(0, Math.log(s) / Math.log(4))), low = [92, 108, 130], high = [255, 112, 67];
    return low.map(function (v, i) { return Math.round(v + (high[i] - v) * t); });
  }
  function colour(f) {
    var n = pattern.island[f], lit = picked && picked.island === n, over = hovered && hovered.island === n;
    if (picked && picked.face === f) return [255, 255, 255];
    if (lit) return [255, 197, 61];
    var c = mode === 'stretch' ? heat(pattern.stretch[f]) : mode === 'checker' ? [215, 220, 228] : rgb(hue(n), .5, .6);
    if (over) return c.map(function (v) { return Math.round(v + (255 - v) * .5); });
    return picked ? c.map(function (v) { return Math.round(v * .5 + 22); }) : c;
  }
  function css(c) { return 'rgb(' + c.join(',') + ')'; }

  // ---- drawing ------------------------------------------------------------------------------------------------
  function paint() { if (!waiting) waiting = requestAnimationFrame(function () { waiting = 0; drawMap(); drawModel(); }); }
  function drawModel() {
    if (!view3d) return;
    var out = new Uint8Array(part.triFace.length * 4), last = -1, c;
    for (var t = 0; t < part.triFace.length; t++) {
      if (part.triFace[t] !== last) { last = part.triFace[t]; c = colour(last); }
      out[4 * t] = c[0]; out[4 * t + 1] = c[1]; out[4 * t + 2] = c[2]; out[4 * t + 3] = 255;
    }
    view3d.setColors(out);
    view3d.setPattern(mode === 'checker' ? 'checker' : 'none', 24);
  }
  function layout(target, p, side, left, top) {
    // uv (0,0) is at the lower left
    target.setTransform(side, 0, 0, -side, left, top + side);
  }
  function drawMap() {
    var ratio = window.devicePixelRatio || 1, w = Math.round(map.clientWidth * ratio), h = Math.round(map.clientHeight * ratio);
    if (map.width !== w || map.height !== h) { map.width = w; map.height = h; }
    ink.setTransform(1, 0, 0, 1, 0, 0);
    ink.clearRect(0, 0, w, h);
    layout(ink, pattern, eye.size * ratio, eye.x * ratio, eye.y * ratio);
    var px = 1 / eye.size;
    ink.fillStyle = '#14161a';
    ink.fillRect(0, 0, 1, 1);
    ink.strokeStyle = '#2c313a';
    ink.lineWidth = px;
    ink.beginPath();
    for (var i = 0; i <= 8; i++) { ink.moveTo(i / 8, 0); ink.lineTo(i / 8, 1); ink.moveTo(0, i / 8); ink.lineTo(1, i / 8); }
    ink.stroke();
    if (mode === 'stretch') for (var f = 0; f < pattern.island.length; f++) oneFace(f);
    else pattern.fills.forEach(function (path, n) {
      ink.fillStyle = css(colour(pattern.first[n]));
      ink.fill(path, 'evenodd');
    });
    if (mode === 'checker') squares();
    if (picked && picked.face !== null) oneFace(picked.face);
    ink.strokeStyle = 'rgba(0,0,0,.35)';
    ink.lineWidth = .6 * px;
    ink.stroke(pattern.wires);
    pattern.outlines.forEach(function (path, n) {
      var lit = picked && picked.island === n;
      ink.strokeStyle = lit ? '#ffc53d' : 'rgba(10,11,13,.9)';
      ink.lineWidth = (lit ? 3 : 1.6) * px;
      ink.stroke(path);
    });
  }
  function squares() {
    ink.save();
    ink.beginPath();
    var all = new Path2D();
    pattern.fills.forEach(function (p) { all.addPath(p); });
    ink.clip(all, 'nonzero');
    ink.fillStyle = 'rgba(20,22,28,.5)';
    for (var y = 0; y < 24; y++) for (var x = 0; x < 24; x++) if ((x + y) % 2) ink.fillRect(x / 24, y / 24, 1 / 24, 1 / 24);
    ink.restore();
  }
  function oneFace(f) {
    var path = new Path2D();
    facePath(path, part, pattern.uvs, f);
    ink.fillStyle = css(colour(f));
    ink.fill(path);
  }
  function thumbnail(canvas, p) {
    var side = 196, c = canvas.getContext('2d');
    canvas.width = canvas.height = side;
    layout(c, p, side, 0, 0);
    p.fills.forEach(function (path, n) { c.fillStyle = css(rgb(hue(n), .5, .6)); c.fill(path, 'evenodd'); });
  }

  // ---- selection ----------------------------------------------------------------------------------------------
  function faceAt(clientX, clientY) {
    var area = map.getBoundingClientRect(), u = (clientX - area.left - eye.x) / eye.size, v = 1 - (clientY - area.top - eye.y) / eye.size, uv = pattern.uvs;
    for (var f = pattern.island.length - 1; f >= 0; f--) {
      var inside = false;
      for (var i = part.start[f], j = part.start[f + 1] - 1; i < part.start[f + 1]; j = i++) {
        var ay = uv[2 * i + 1], by = uv[2 * j + 1];
        if ((ay > v) !== (by > v) && u < (uv[2 * j] - uv[2 * i]) * (v - ay) / (by - ay) + uv[2 * i]) inside = !inside;
      }
      if (inside) return f;
    }
    return null;
  }
  function place(f) { return f === null ? null : {face: f, island: pattern.island[f]}; }
  function choose(f) { picked = place(f); say(); paint(); }
  function hover(f) {
    var next = place(f);
    if ((next && next.island) === (hovered && hovered.island)) return;
    hovered = next;
    paint();
  }
  function percent(v) { return (100 * v).toFixed(1) + '%'; }
  function say() {
    if (!picked) { $('chosen').textContent = TEXT.pick; return; }
    var n = picked.island;
    $('chosen').textContent = [TEXT.island + (n + 1), pattern.count[n] + TEXT.faces, TEXT.ofUse + percent(pattern.area[n]),
      TEXT.stretch + pattern.worst[n].toFixed(2) + TEXT.times, TEXT.face + picked.face].join(JA ? '　' : ' · ');
  }

  // ---- numbers and layouts ------------------------------------------------------------------------------------
  function numbers() {
    var m = pattern.measure;
    $('use').textContent = percent(m.usage);
    $('bar').style.width = percent(Math.min(1, m.usage));
    $('islands').textContent = m.islands;
    $('overlap').textContent = m.overlap ? percent(m.overlap) : TEXT.none;
    $('overlap').className = m.overlap > .001 ? 'bad' : '';
    $('stretched').textContent = m.stretched ? percent(m.stretched) : TEXT.none;
    $('seam').textContent = m.seam_length.toFixed(2) + ' m';
    $('warn').textContent = m.overlap > .001 || m.empty_faces ? TEXT.bad : m.outside ? TEXT.tile : '';
  }
  function select(index) {
    pattern = unfold(part, part.patterns[index]);
    pattern.index = index;
    if (!pattern.first) {
      pattern.first = [];
      for (var f = pattern.island.length - 1; f >= 0; f--) pattern.first[pattern.island[f]] = f;
    }
    seen[index] = true;
    picked = place(picked ? picked.face : null);
    hovered = null;
    if (view3d) { view3d.setUVs(pattern.spread); view3d.setLines(pattern.lines, [.04, .045, .055], 2.2); }
    Array.prototype.forEach.call($('patterns').children, function (b, i) { b.setAttribute('aria-pressed', String(i === index)); });
    numbers(); say(); paint();
  }
  function setPart(index) {
    part = open(data.parts[index]);
    seen = {}; picked = hovered = null;
    var strip = $('patterns');
    strip.textContent = '';
    if (part.patterns.length > 1) part.patterns.forEach(function (raw, i) {
      var p = unfold(part, raw), b = document.createElement('button'), c = document.createElement('canvas');
      var share = document.createElement('b'), note = document.createElement('small');
      b.type = 'button';
      thumbnail(c, p);
      share.textContent = percent(p.measure.usage);
      note.textContent = TEXT.pattern + p.seed + (i === part.chosen ? ' · ' + TEXT.best : '');
      b.appendChild(c); b.appendChild(share); b.appendChild(note);
      b.addEventListener('click', function () { select(i); });
      strip.appendChild(b);
    });
    $('why').hidden = part.patterns.length < 2;
    $('again').hidden = $('take').hidden = !part.node;
    if (view3d) view3d.setMesh({positions: part.positions});
    else if (view3d === null) {
      try {
        view3d = createView3D($('model'), {positions: part.positions}, {
          onPick: function (hit) { choose(hit ? part.triFace[hit.triangle] : null); },
          onHover: function (hit) { hover(hit ? part.triFace[hit.triangle] : null); }
        });
      } catch (e) { view3d = false; $('hint3').textContent = TEXT.no3d; }
    }
    if (view3d) view3d.fit();
    fitMap();
    select(part.chosen);
  }
  function fitMap() {
    eye.size = Math.max(40, Math.min(map.clientWidth, map.clientHeight) - 56);
    eye.x = (map.clientWidth - eye.size) / 2;
    eye.y = (map.clientHeight - eye.size) / 2 - 6;
  }
  function tell(title, text, settings) {
    $('tellTitle').textContent = title;
    $('tellText').textContent = text;
    $('tellAsk').value = TEXT.ask(part.node, settings);
    $('copy').textContent = TEXT.copy;
    $('tell').showModal();
  }

  $('again').addEventListener('click', function () {
    for (var i = 1; i <= part.patterns.length; i++) {
      var next = (pattern.index + i) % part.patterns.length;
      if (!seen[next]) { select(next); $('patterns').children[next].scrollIntoView({block: 'nearest', inline: 'nearest'}); return; }
    }
    var top = Math.max.apply(null, part.patterns.map(function (p) { return p.seed; }));
    tell(TEXT.moreTitle, TEXT.moreText, Object.assign({}, part.settings, {seed: top + 1, tries: Math.max(4, part.patterns.length)}));
  });
  $('take').addEventListener('click', function () { tell(TEXT.takeTitle, TEXT.takeText, Object.assign({}, part.settings, {seed: pattern.seed, tries: 1})); });
  $('close').addEventListener('click', function () { $('tell').close(); });
  $('copy').addEventListener('click', function () {
    $('tellAsk').select();
    var done = function () { $('copy').textContent = TEXT.copied; };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText($('tellAsk').value).then(done, function () { if (document.execCommand('copy')) done(); });
    else if (document.execCommand('copy')) done();
  });
  $('mode').addEventListener('change', function () { mode = this.value; $('scale').hidden = mode !== 'stretch'; paint(); });

  var drag = null;
  map.style.touchAction = 'none';
  map.addEventListener('pointerdown', function (e) { drag = {x: e.clientX, y: e.clientY, startX: e.clientX, startY: e.clientY, far: false}; map.setPointerCapture(e.pointerId); });
  map.addEventListener('pointermove', function (e) {
    if (!drag) { hover(faceAt(e.clientX, e.clientY)); return; }
    drag.far = drag.far || Math.hypot(e.clientX - drag.startX, e.clientY - drag.startY) > 5;
    if (drag.far) { eye.x += e.clientX - drag.x; eye.y += e.clientY - drag.y; paint(); }
    drag.x = e.clientX; drag.y = e.clientY;
  });
  map.addEventListener('pointerup', function (e) { var d = drag; drag = null; if (d && !d.far && e.button === 0) choose(faceAt(e.clientX, e.clientY)); });
  map.addEventListener('pointercancel', function () { drag = null; });
  map.addEventListener('pointerleave', function () { if (!drag) hover(null); });
  map.addEventListener('wheel', function (e) {
    e.preventDefault();
    var area = map.getBoundingClientRect(), x = e.clientX - area.left, y = e.clientY - area.top;
    var size = Math.max(40, Math.min(40000, eye.size * Math.exp(-Math.max(-80, Math.min(80, e.deltaY * (e.deltaMode === 1 ? 30 : 1))) * .002)));
    eye.x = x - (x - eye.x) * size / eye.size; eye.y = y - (y - eye.y) * size / eye.size; eye.size = size;
    paint();
  }, {passive: false});
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !$('tell').open && picked) choose(null); });
  new ResizeObserver(function () { if (part) { fitMap(); paint(); } }).observe(map);

  document.title = data.title;
  $('title').textContent = data.title;
  data.parts.forEach(function (p, i) { var o = document.createElement('option'); o.value = i; o.textContent = p.name; $('part').appendChild(o); });
  $('part').parentNode.hidden = data.parts.length < 2;
  $('part').addEventListener('change', function () { setPart(Number(this.value)); });
  setPart(0);
})();
