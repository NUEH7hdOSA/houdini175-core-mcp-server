/* The sound page: makes the sound of the hits in the browser with the same sums as sound_tone.py, and changes it by sliders. */
(function () {
  'use strict';
  var JA = /^ja/i.test(navigator.language || '');
  var TEXT = JA ? {
    play: '▶ 鳴らす', stop: '■ 止める', wav: 'WAVを保存', give: 'AIに渡す文', which: '変えるもの', start: 'お手本から選ぶ', volume: '音量', even: '弱い音を持ち上げる', body: '何でできているか', material: '素材', shape: '形', tap: 'たたいて試す',
    tapHow: '左ほど大きくて低い音です。下のほうを押すほど強く鳴ります。', tellText: '次の文をAIに渡すと、この音で作り直せます。', close: '閉じる', copy: 'コピー', copied: 'コピーしました', high: '音の高さ：約 ', silent: '（聞こえない高さです）', nohits: '当たる音がありません', bad: '音を出せませんでした：',
    ask: '次の設定で motion_sound をもう一度実行してください。even は ', state: function (n, s) { return n + '回の音・' + s + '秒'; },
    size: '大きさ', thickness: '厚み', pitch: '高さの調整', ring: '響きの長さ', beat: 'うなり', bright: '明るさ', hard: '当たる物の硬さ', unit: {size: ' mm', thickness: ' mm', pitch: ' 倍', ring: ' 倍', beat: ' 回/秒'},
    materials: {steel: '鉄', brass: '真鍮', bronze: '青銅', silver: '銀', glass: 'ガラス', clay: '土', wood: '木', bamboo: '竹'}, shapes: {bar: '細長い板', plate: '丸い板', bell: '鈴'},
    presets: {clear_bell: '澄んだ鈴', gamelan: 'ガムラン', wood_tag: '木札', clappers: '拍子木', glass_chime: '風鈴', clay_bell: '土鈴', metal_charm: '金具'}, motions: {walk: '歩く', run: '走る', jump: '跳ぶ', squat: 'しゃがむ', raise_arms: '腕を上げる', bend: '体を曲げる'}
  } : {
    play: '▶ Play', stop: '■ Stop', wav: 'Save WAV', give: 'Text for AI', which: 'Change', start: 'Start from', volume: 'Volume', even: 'Raise soft hits', body: 'What it is made of', material: 'Material', shape: 'Shape', tap: 'Strike it',
    tapHow: 'Larger and lower to the left. Press lower down to strike harder.', tellText: 'Give this text to the AI to make the sound again with these settings.', close: 'Close', copy: 'Copy', copied: 'Copied', high: 'Pitch: about ', silent: ' (nobody hears that)', nohits: 'nothing strikes', bad: 'No sound came out: ',
    ask: 'Please run motion_sound again with these sounds. even is ', state: function (n, s) { return n + ' hits in ' + s + ' s'; },
    size: 'Size', thickness: 'Thickness', pitch: 'Tuning', ring: 'Ringing', beat: 'Beating', bright: 'Brightness', hard: 'Hardness of striker', unit: {size: ' mm', thickness: ' mm', pitch: 'x', ring: 'x', beat: ' /s'},
    materials: {}, shapes: {}, presets: {clear_bell: 'clear bell', wood_tag: 'wooden tag', glass_chime: 'glass chime', clay_bell: 'clay bell', metal_charm: 'metal charm'}, motions: {raise_arms: 'raise arms'}
  };
  var LOG = {size: 1, thickness: 1, pitch: 1, ring: 1}, FIELDS = ['size', 'thickness', 'pitch', 'ring', 'beat', 'bright', 'hard'], SCALE = [1, 1.15, 1.32, 1.52, 1.74];
  var COLOUR = {steel: '#aab4bf', brass: '#e6bd48', bronze: '#c98a35', silver: '#dfe4ea', glass: '#92ccd6', clay: '#bb6d44', wood: '#cfa069', bamboo: '#b4b85c'}, LINES = ['#ffc53d', '#7cc4ff', '#8fe0a0', '#ff9f8a', '#c9a7ff', '#f0e58a', '#7fe3dc', '#ffb0dc'];
  var data = pageData('sound'), $ = function (id) { return document.getElementById(id); }, RATE = data.rate;
  var items = data.items, even = data.even, chosen = 0, track = 0, audio = null, playing = null, started = 0;
  document.documentElement.lang = JA ? 'ja' : 'en';
  Array.prototype.forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = TEXT[e.getAttribute('data-text')]; });
  $('title').textContent = data.title;

  function pitch(s) { return data.shapes[s.shape][0] * data.materials[s.material][0] * (s.thickness / 1e3) / Math.pow(s.size / 1e3, 2) * s.pitch; }
  function tone(s, times) {
    var low = pitch(s) * (times || 1), modes = [];
    data.shapes[s.shape][1].forEach(function (r) {
      (s.beat ? [[low * r, 1], [low * r + s.beat, .8]] : [[low * r, 1]]).forEach(function (m) {
        if (m[0] >= 20 && m[0] <= 20000) modes.push([m[0], Math.min(12, Math.max(.005, 2.2 * data.materials[s.material][1] * s.ring / m[0])), m[1] * Math.pow(r, 2 * s.bright - 2)]);
      });
    });
    return {modes: modes, contact: 3e-3 * Math.pow(60, -s.hard)};
  }
  function ring(made, hits, volume, count) {
    var push = new Float64Array(count), out = new Float64Array(count), level = volume / Math.sqrt(made.modes.reduce(function (a, m) { return a + m[2] * m[2]; }, 0));
    hits.forEach(function (h) {
      var strength = level * Math.pow(h[1], 1 - even), start = h[0] * RATE, length = Math.min(.02, made.contact * Math.pow(Math.max(h[1], .02), -.2)) * RATE, first = Math.ceil(start), shape = [];
      for (var k = first; k < start + length; k++) shape.push(Math.pow(Math.max(0, Math.cos(((k - start) / length - .5) * Math.PI)), 1.5));
      var whole = shape.reduce(function (a, b) { return a + b; }, 0);
      if (!whole) { shape = [1]; whole = 1; }
      shape.forEach(function (v, n) { if (first + n < count) push[first + n] += strength * v / whole; });
    });
    made.modes.forEach(function (m) {
      var fall = Math.pow(10, -3 / m[1] / RATE), turn = 2 * Math.PI * m[0] / RATE, a = 2 * fall * Math.cos(turn), b = fall * fall, gain = m[2] * fall * Math.sin(turn), now = 0, before = 0, next;
      for (var k = 0; k < count; k++) {
        out[k] += now;
        next = a * now - b * before + gain * push[k];
        before = now;
        now = Math.abs(next) < 1e-30 ? 0 : next;
      }
    });
    return out;
  }
  function mix(t) {
    var count = Math.round(t.seconds * RATE), sides = [new Float64Array(count), new Float64Array(count)], top = 1e-30, end = Math.min(count, Math.floor(RATE / 5));
    items.forEach(function (item, n) {
      var made = tone(item.sound), hits = t.hits[n].filter(function (h) { return h[0] < t.seconds; }), angle = (item.pan + 1) * Math.PI / 4;
      if (!hits.length || !item.volume || !made.modes.length) return;
      var got = ring(made, hits, item.volume, count), a = Math.cos(angle), b = Math.sin(angle);
      for (var k = 0; k < count; k++) { sides[0][k] += a * got[k]; sides[1][k] += b * got[k]; }
    });
    sides.forEach(function (s) { for (var k = 0; k < count; k++) { if (count - 1 - k < end) s[k] *= (count - 1 - k) / end; top = Math.max(top, Math.abs(s[k])); } });
    return sides.map(function (s) { return Float32Array.from(s, function (v) { return v * data.peak / top; }); });
  }
  window.soundPage = {mix: mix, tracks: data.tracks};

  function open() { audio = audio || new (window.AudioContext || window.webkitAudioContext)(); audio.resume(); return audio; }
  function source(sides) {
    var a = open(), buffer = a.createBuffer(sides.length, sides[0].length, RATE), node = a.createBufferSource();
    sides.forEach(function (s, n) { buffer.getChannelData(n).set(s); });
    node.buffer = buffer;
    node.connect(a.destination);
    return node;
  }
  function stop() { var old = playing; playing = null; if (old) old.stop(); $('play').textContent = TEXT.play; draw(); }
  function play() {
    stop();
    try {
      var node = playing = source(mix(data.tracks[track]));
      node.onended = function () { if (playing === node) stop(); };
      started = audio.currentTime;
      node.start();
      $('play').textContent = TEXT.stop;
      requestAnimationFrame(tick);
    } catch (error) { playing = null; $('state').textContent = TEXT.bad + error.message; }
  }
  function tick() { if (playing) { draw(); requestAnimationFrame(tick); } }
  function strike(times, speed) {
    var made = tone(items[chosen].sound, times);
    if (!made.modes.length) return;
    var longest = Math.max.apply(null, made.modes.map(function (m) { return m[1]; })), got = ring(made, [[.002, speed]], 1, Math.round(Math.min(6, longest + .1) * RATE)), n = got.length;
    source([Float32Array.from(got, function (v, k) { return Math.tanh(v * .8) * Math.min(1, (n - k) / 2400); })]).start();
  }

  function draw() {
    var c = $('chart'), wide = c.clientWidth, row = 34, high = row * items.length + 20, dense = window.devicePixelRatio || 1, t = data.tracks[track], left = 110, g;
    if (!wide) return;
    g = c.getContext('2d');
    if (c.width !== Math.round(wide * dense) || c.height !== Math.round(high * dense)) { c.width = Math.round(wide * dense); c.height = Math.round(high * dense); c.style.height = high + 'px'; }
    g.setTransform(dense, 0, 0, dense, 0, 0);
    g.clearRect(0, 0, wide, high);
    var x = function (s) { return left + s / t.seconds * (wide - left - 8); };
    g.font = '13px system-ui, "Yu Gothic UI", sans-serif';
    items.forEach(function (item, n) {
      var base = row * (n + 1) - 4;
      g.fillStyle = n === chosen ? '#e8eaee' : '#a3a9b5';
      g.fillText(item.name, 0, base - 8, left - 10);
      g.fillStyle = '#3a3f49';
      g.fillRect(left, base, wide - left - 8, 1);
      g.fillStyle = LINES[n % LINES.length];
      t.hits[n].forEach(function (h) { var tall = Math.max(2, Math.min(1, Math.sqrt(h[1])) * (row - 8)); g.fillRect(x(h[0]), base - tall, 1.5, tall); });
    });
    g.fillStyle = '#a3a9b5';
    for (var s = 0; s <= t.seconds; s += t.seconds > 12 ? 5 : 1) g.fillText(String(s), x(s) - 3, high - 2);
    if (playing) { g.fillStyle = '#fff'; g.fillRect(x(Math.max(0, audio.currentTime - started)), 0, 2, high - 16); }
  }

  function buttons(id, names, on, click) {
    var box = $(id);
    box.textContent = '';
    names.forEach(function (name, n) {
      var b = document.createElement('button');
      b.type = 'button';
      b.textContent = name;
      b.setAttribute('aria-pressed', on(n));
      b.addEventListener('click', function () { click(n); });
      box.appendChild(b);
    });
  }
  function place(key, v) { var l = data.limits[key]; return LOG[key] ? Math.log(v / l[0]) / Math.log(l[1] / l[0]) : (v - l[0]) / (l[1] - l[0]); }
  function value(key, p) { var l = data.limits[key]; return Math.min(l[1], Math.max(l[0], +(LOG[key] ? l[0] * Math.pow(l[1] / l[0], p) : l[0] + (l[1] - l[0]) * p).toPrecision(3))); }
  var presets = Object.keys(data.presets);
  function full(name) { return Object.assign({}, data.default, data.presets[name]); }
  function shown() {
    var item = items[chosen], s = item.sound, t = data.tracks[track], hz = pitch(s), all = t.hits.reduce(function (a, h) { return a + h.length; }, 0);
    $('state').textContent = all ? TEXT.state(all, t.seconds) : TEXT.nohits;
    buttons('tracks', data.tracks.length > 1 ? data.tracks.map(function (m) { return TEXT.motions[m.name] || m.name; }) : [], function (n) { return n === track; }, function (n) { track = n; stop(); shown(); });
    buttons('items', items.map(function (i) { return i.name; }), function (n) { return n === chosen; }, function (n) { chosen = n; shown(); });
    buttons('presets', presets.map(function (p) { return TEXT.presets[p] || p; }), function (n) { var f = full(presets[n]); return Object.keys(f).every(function (k) { return f[k] === s[k]; }); },
      function (n) { item.sound = full(presets[n]); shown(); strike(1, .5); });
    FIELDS.forEach(function (key) { $(key).value = place(key, s[key]); $('o_' + key).textContent = TEXT.unit[key] ? s[key] + TEXT.unit[key] : Math.round(100 * s[key]) + '%'; });
    $('material').value = s.material;
    $('shape').value = s.shape;
    $('volume').value = item.volume;
    $('o_volume').textContent = Math.round(100 * item.volume) + '%';
    $('even').value = even;
    $('o_even').textContent = Math.round(100 * even) + '%';
    $('hz').textContent = TEXT.high + Math.round(hz) + ' Hz' + (hz < 20 || hz > 20000 ? TEXT.silent : '');
    Array.prototype.forEach.call($('pads').children, function (b) { b.style.background = COLOUR[s.material]; var round = s.shape !== 'bar'; b.style.borderRadius = round ? '50%' : '8px'; b.style.aspectRatio = round ? '1' : 'auto'; b.style.height = round ? 'auto' : b.dataset.high; b.style.width = round ? b.dataset.high : '100%'; });
    draw();
  }

  [['material', data.materials, TEXT.materials], ['shape', data.shapes, TEXT.shapes]].forEach(function (menu) {
    Object.keys(menu[1]).forEach(function (key) { var o = document.createElement('option'); o.value = key; o.textContent = menu[2][key] || key; $(menu[0]).appendChild(o); });
    $(menu[0]).addEventListener('change', function () { items[chosen].sound[menu[0]] = this.value; shown(); strike(1, .5); });
  });
  FIELDS.forEach(function (key) {
    var label = document.createElement('label'), name = document.createElement('span'), input = document.createElement('input'), out = document.createElement('output');
    label.htmlFor = input.id = key;
    name.textContent = TEXT[key];
    input.type = 'range'; input.min = 0; input.max = 1; input.step = .002;
    out.id = 'o_' + key;
    label.appendChild(name); label.appendChild(input); label.appendChild(out);
    $('sliders').appendChild(label);
    input.addEventListener('input', function () { items[chosen].sound[key] = value(key, +input.value); shown(); });
    input.addEventListener('change', function () { strike(1, .5); });
  });
  $('volume').addEventListener('input', function () { items[chosen].volume = +this.value; shown(); });
  $('even').addEventListener('input', function () { even = +this.value; shown(); });
  SCALE.forEach(function (r, n) {
    var b = document.createElement('button');
    b.type = 'button';
    b.setAttribute('aria-label', TEXT.tap + ' ' + (n + 1));
    b.dataset.high = Math.round(100 / Math.sqrt(r)) + '%';
    b.addEventListener('pointerdown', function (e) { var box = b.getBoundingClientRect(); strike(r, .05 + 1.2 * Math.min(1, Math.max(0, (e.clientY - box.top) / box.height))); });
    b.addEventListener('keydown', function (e) { if ((e.key === 'Enter' || e.key === ' ') && !e.repeat) { e.preventDefault(); strike(r, .5); } });
    $('pads').appendChild(b);
  });
  $('play').addEventListener('click', function () { if (playing) stop(); else play(); });
  $('wav').addEventListener('click', function () {
    var sides = mix(data.tracks[track]), n = sides[0].length, view = new DataView(new ArrayBuffer(44 + 4 * n)), word = function (at, s) { for (var i = 0; i < 4; i++) view.setUint8(at + i, s.charCodeAt(i)); };
    word(0, 'RIFF'); view.setUint32(4, 36 + 4 * n, true); word(8, 'WAVE'); word(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 2, true);
    view.setUint32(24, RATE, true); view.setUint32(28, 4 * RATE, true); view.setUint16(32, 4, true); view.setUint16(34, 16, true); word(36, 'data'); view.setUint32(40, 4 * n, true);
    for (var k = 0; k < n; k++) { view.setInt16(44 + 4 * k, Math.round(32767 * sides[0][k]), true); view.setInt16(46 + 4 * k, Math.round(32767 * sides[1][k]), true); }
    var link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([view.buffer], {type: 'audio/wav'}));
    link.download = 'sound_' + data.tracks[track].name.replace(/[^A-Za-z0-9_-]+/g, '_') + '.wav';
    link.click();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 10000);
  });
  $('give').addEventListener('click', function () {
    $('ask').value = TEXT.ask + even + '\n' + JSON.stringify(items.map(function (i) { return {name: i.name, sound: i.sound, volume: i.volume, pan: i.pan}; }));
    $('copy').textContent = TEXT.copy;
    $('tell').showModal();
  });
  $('close').addEventListener('click', function () { $('tell').close(); });
  $('copy').addEventListener('click', function () {
    var done = function () { $('copy').textContent = TEXT.copied; };
    $('ask').select();
    if (navigator.clipboard) navigator.clipboard.writeText($('ask').value).then(done, function () { if (document.execCommand('copy')) done(); });
    else if (document.execCommand('copy')) done();
  });
  window.addEventListener('resize', draw);
  $('play').textContent = TEXT.play;
  shown();
}());
