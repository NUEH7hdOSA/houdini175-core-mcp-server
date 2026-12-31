/* The look page: one model twice, in its colours and as clay, turned together (model_look.py writes its data). */
(function () {
  'use strict';
  var JA = /^ja/i.test(navigator.language || '');
  var TEXT = JA ? {
    how: 'ドラッグで回転、右ドラッグで移動、ホイールで拡大。左右は一緒に動きます。気になる場所をクリックすると印が付きます。',
    light: '光の向き', meshes: '表示する部品', marks: '気になる場所', noMarks: 'モデルをクリックすると、ここに並びます。粘土でもおかしければ形、色の絵だけおかしければ色の問題です。',
    give: 'AIに渡す文を作る', tellTitle: 'AIに渡す文', tellText: '次の文をコピーして、AIに渡してください。', close: '閉じる', copy: 'コピー', copied: 'コピーしました',
    form: '形が変', colour: '色が変', remove: '消す', note: 'どう変か（任意）', no3d: 'このブラウザーでは3D表示を使えません。', badImage: '読めないテクスチャがあります。',
    looks: {colour: '色だけ', lit: '色と光', clay: '粘土', facets: '粘土（面の角）'}, views: {front: '前', turn45: '斜め', left: '左', back: '後ろ', right: '右', top: '上'},
    first: function (name) { return 'モデル ' + name + ' の次の場所を直してください。座標は元の姿勢でのメートルです。'; }, unsure: '形か色か不明'
  } : {
    how: 'Drag to turn, right-drag to move, wheel to zoom. Both sides move together. Click a place that looks wrong to mark it.',
    light: 'Light from', meshes: 'Parts shown', marks: 'Marked places', noMarks: 'Click the model and the place is listed here. Wrong in the clay too: the form. Wrong only in colour: the colours.',
    give: 'Make the text for the AI', tellTitle: 'Text for the AI', tellText: 'Copy this text and give it to the AI.', close: 'Close', copy: 'Copy', copied: 'Copied',
    form: 'Form is wrong', colour: 'Colour is wrong', remove: 'Remove', note: 'What is wrong (optional)', no3d: 'This browser cannot show 3D.', badImage: 'A texture cannot be read.',
    looks: {colour: 'Colour only', lit: 'Colour and light', clay: 'Clay', facets: 'Clay, flat faces'}, views: {front: 'Front', turn45: 'Slanted', left: 'Left', back: 'Back', right: 'Right', top: 'Top'},
    first: function (name) { return 'Please repair these places of the model ' + name + '. Coordinates are metres in the rest pose.'; }, unsure: 'form or colour not said'
  };
  var data = pageData('look'), $ = function (id) { return document.getElementById(id); };
  document.documentElement.lang = JA ? 'ja' : 'en';
  Array.prototype.forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = TEXT[e.getAttribute('data-text')]; });
  $('title').textContent = data.title;
  $('copy').textContent = TEXT.copy;

  function make(tag, text, kind) {
    var e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (kind) e.className = kind;
    if (tag === 'button') e.type = 'button';
    return e;
  }
  function spread(packed, width, Kind) {      // one entry per corner
    if (!packed) return null;
    var from = unpackArray(packed), out = new Kind(corners.length * (width === 3 && Kind === Uint8Array ? 4 : width)), step = out.length / corners.length;
    if (step > width) out.fill(255);
    for (var i = 0; i < corners.length; i++) for (var k = 0; k < width; k++) out[step * i + k] = from[width * corners[i] + k];
    return out;
  }
  var corners = unpackArray(data.triangles), positions = spread(data.points, 3, Float32Array), normals = spread(data.normals, 3, Float32Array);
  if (normals) for (var i = 0; i < normals.length; i += 9) for (var c = 0; c < 9; c += 3) {     // a corner without a normal takes that of its face
    if (normals[i + c] || normals[i + c + 1] || normals[i + c + 2]) continue;
    var P = positions, a = [P[i + 3] - P[i], P[i + 4] - P[i + 1], P[i + 5] - P[i + 2]], b = [P[i + 6] - P[i], P[i + 7] - P[i + 1], P[i + 8] - P[i + 2]];
    normals[i + c] = a[1] * b[2] - a[2] * b[1]; normals[i + c + 1] = a[2] * b[0] - a[0] * b[2]; normals[i + c + 2] = a[0] * b[1] - a[1] * b[0];
    var l = Math.hypot(normals[i + c], normals[i + c + 1], normals[i + c + 2]) || 1;
    for (var k = 0; k < 3; k++) normals[i + c + k] /= l;
  }
  var mesh = {positions: positions, normals: normals, uvs: spread(data.uv, 2, Float32Array), tints: spread(data.colours, 3, Uint8Array), groups: data.groups};
  var middle = data.low.map(function (v, k) { return (v + data.high[k]) / 2; });

  Promise.all(data.images.map(function (url) {
    return new Promise(function (done) {
      var image = new Image();
      image.onload = function () { done(image); };
      image.onerror = function () { $('under').textContent = TEXT.badImage; done(null); };
      image.src = url;
    });
  })).then(function (images) {
    data.groups.forEach(function (g) { g.image = g.image === null ? null : images[g.image]; });
    try { start(); } catch (error) { $('under').textContent = TEXT.no3d; throw error; }
  });

  function start() {
    var panes = [['one', 'lookOne', 'colour'], ['two', 'lookTwo', 'clay']], lead = 0, marks = [], hit = null, angle = Math.atan2(data.light[0], data.light[1]) * 180 / Math.PI;
    var clay = data.clay.map(function (v) { return v / 255; }), views = [];
    function nameOf(triangle) {
      for (var n = 0; n < data.groups.length; n++) if (triangle < data.groups[n].start + data.groups[n].count) return data.names[data.groups[n].mesh];
    }
    function place(e, view, point) {
      var at = view.project(point);
      e.style.left = at.x + 'px'; e.style.top = at.y + 'px';
      e.hidden = !at.visible;
      return at;
    }
    function overlay(n) {
      var box = $(panes[n][0]).parentNode, ring = box.querySelector('.ring'), pins = box.querySelector('.pins');
      if (hit) place(ring, views[n], hit.point); else ring.hidden = true;
      while (pins.children.length > marks.length) pins.removeChild(pins.lastChild);
      marks.forEach(function (m, k) {
        var pin = pins.children[k] || pins.appendChild(make('i'));
        pin.textContent = k + 1;
        pin.className = place(pin, views[n], m.at).hidden ? 'behind' : '';
      });
    }
    function rings() { overlay(0); overlay(1); }
    function both(run) { views.forEach(run); }
    panes.forEach(function (p, n) {
      var canvas = $(p[0]), select = $(p[1]);
      ['pointerdown', 'wheel', 'keydown', 'focus'].forEach(function (kind) { canvas.addEventListener(kind, function () { lead = n; }, {capture: true, passive: true}); });
      views.push(createView3D(canvas, mesh, {
        onDraw: function (view) {
          if (views.length < 2) return;
          if (n === lead) { views[1 - n].setCamera(view.getCamera()); }
          overlay(n);
        },
        onHover: function (found) {
          hit = found;
          $('under').textContent = found ? nameOf(found.triangle) + '  ' + found.point.map(function (v) { return v.toFixed(3); }).join(', ') : '';
          rings();
        },
        onPick: function (found) {
          if (!found) return;
          marks.push({at: found.point, mesh: nameOf(found.triangle), kind: null, text: ''});
          list();
        }
      }));
      Object.keys(TEXT.looks).forEach(function (k) { var o = make('option', TEXT.looks[k]); o.value = k; select.appendChild(o); });
      select.value = p[2];
      select.setAttribute('aria-label', TEXT.looks[p[2]]);
      select.addEventListener('change', light);
    });
    function light() {
      var up = Math.hypot(data.light[0], data.light[1]), turn = +$('light').value * Math.PI / 180;
      both(function (v, n) { v.setLook($(panes[n][1]).value, [up * Math.sin(turn), up * Math.cos(turn), data.light[2]], clay); });
    }
    $('light').value = Math.round(angle / 5) * 5;
    $('light').addEventListener('input', light);
    light();

    function from(name) {
      var way = {front: [0, 0], turn45: [45, 0], left: [90, 0], back: [180, 0], right: [270, 0], top: [0, 88]}[name].map(function (v) { return v * Math.PI / 180; });
      var canvas = $('one'), ratio = canvas.clientWidth / Math.max(1, canvas.clientHeight), f = 1 / Math.tan(35 * Math.PI / 360), flat = Math.cos(way[1]);
      var round = Math.hypot(data.high[0] - data.low[0], data.high[2] - data.low[2]) / 2, tall = Math.max((data.high[1] - data.low[1]) / 2, name === 'top' ? round : 0);
      var far = round + 1.12 * Math.max(round * (ratio < 1 ? f : f / ratio), tall * (ratio < 1 ? f * ratio : f));     // the whole model, as large as the pane allows
      lead = 0;
      views[0].setCamera({target: middle, eye: [middle[0] + far * Math.sin(way[0]) * flat, middle[1] + far * Math.sin(way[1]), middle[2] + far * Math.cos(way[0]) * flat]});
    }
    Object.keys(TEXT.views).forEach(function (name) {
      var b = $('sides').appendChild(make('button', TEXT.views[name]));
      b.addEventListener('click', function () { from(name); });
    });
    from('front');

    var shown = [];
    data.groups.forEach(function (g) { if (shown.indexOf(g.mesh) < 0) shown.push(g.mesh); });
    $('meshBox').hidden = shown.length < 2;
    shown.forEach(function (m) {
      var label = $('meshes').appendChild(make('label')), box = label.appendChild(make('input'));
      box.type = 'checkbox'; box.checked = true;
      label.appendChild(make('span', data.names[m]));
      box.addEventListener('change', function () {
        data.groups.forEach(function (g) { if (g.mesh === m) g.hidden = !box.checked; });
        hit = null;
        both(function (v) { v.redraw(); });
      });
    });

    function list() {
      var ol = $('marks');
      ol.textContent = '';
      marks.forEach(function (m, n) {
        var li = ol.appendChild(make('li')), top = li.appendChild(make('div', undefined, 'top')), kinds = make('div', undefined, 'kind'), words = make('input');
        top.appendChild(make('b', (n + 1) + '. ' + m.mesh));
        top.appendChild(make('button', TEXT.remove)).addEventListener('click', function () { marks.splice(n, 1); list(); });
        li.appendChild(kinds);
        ['form', 'colour'].forEach(function (kind) {
          var b = kinds.appendChild(make('button', TEXT[kind]));
          b.setAttribute('aria-pressed', m.kind === kind);
          b.addEventListener('click', function () { m.kind = m.kind === kind ? null : kind; list(); });
        });
        words.placeholder = TEXT.note; words.maxLength = 500; words.value = m.text;
        words.setAttribute('aria-label', TEXT.note);
        words.addEventListener('input', function () { m.text = words.value; });
        li.appendChild(words);
      });
      $('noMarks').hidden = marks.length > 0;
      $('give').disabled = !marks.length;
      rings();
    }
    $('give').addEventListener('click', function () {
      $('tellAsk').value = [TEXT.first(data.title)].concat(marks.map(function (m, n) {
        return (n + 1) + '. ' + m.mesh + ' [' + m.at.map(function (v) { return v.toFixed(4); }).join(', ') + '] ' + (m.kind ? TEXT[m.kind] : TEXT.unsure) + (m.text ? ': ' + m.text : '');
      })).concat(['model_look ' + JSON.stringify({model: data.source}) + ' (close_up: {center, size})']).join('\n');
      $('copy').textContent = TEXT.copy;
      $('tell').showModal();
    });
    $('close').addEventListener('click', function () { $('tell').close(); });
    $('copy').addEventListener('click', function () {
      $('tellAsk').select();
      var done = function () { $('copy').textContent = TEXT.copied; };
      if (navigator.clipboard) navigator.clipboard.writeText($('tellAsk').value).then(done, function () { if (document.execCommand('copy')) done(); });
      else if (document.execCommand('copy')) done();
    });
  }
}());
