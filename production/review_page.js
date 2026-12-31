/* The review page: notes and named parts on a 3D model (model_review.py serves it, view3d.js draws the model). */
(function () {
  'use strict';
  var WORDS = {
    ja: {
      save_file: 'JSONを書き出す', read_file: 'JSONを読み込む', give_page: '配るHTMLを保存', offline: '書き込みはこの画面の中だけにあります。閉じる前に「JSONを書き出す」で保存し、AIのいるPCに渡してください。', offline_saved: '保存しました。このファイルをAIのいるPCに渡し、「注釈を読み込んで」と頼んでください。', notes: '注釈', parts: 'パーツ', add: '追加', cancel: 'やめる', undo: '元に戻す',
      view: '3Dモデル', text: '指示や指摘', filter: '表示する注釈', part_name: '新しいパーツの名前（例：左そで）', spread: '目印から塗り分ける',
      overwrite: '塗ってある面も塗り直す', look: '見る', point: '点', line: '線', area: '範囲', brush: '筆', piece: 'つながった所', smooth: 'なめらかな所',
      seed: '目印', erase: '消す', size: '筆の大きさ', angle: '折れ目の角度', fit: '全体を表示',
      hint_look: '左ドラッグで回す、右ドラッグで動かす、ホイールで拡大', hint_tool: '右ドラッグで回す、Shift＋ドラッグで動かす、ホイールで拡大',
      hint_point: '指摘したい所をクリック', hint_line: '面の上をドラッグして線を引く', hint_area: '指摘したい範囲をドラッグで塗る',
      hint_brush: 'ドラッグで塗る', hint_piece: 'つながっている部分をまとめて塗る', hint_smooth: '折れ目までをまとめて塗る', hint_seed: 'パーツごとに目印を置き、「目印から塗り分ける」を押す',
      hint_erase: 'ドラッグでパーツから外す', need_part: '先にパーツを追加して選んでください', new_note: '新しい注釈', saved: '保存済み', saving: '保存中…',
      open: '未対応', fixed: '確認待ち', closed: '完了', all: 'すべて', person: '人', person_file: '人（ファイル）', reply: '返信', send: '送る', close: '完了にする', reopen: 'まだ直っていない', open_again: '未対応に戻す',
      remove: '削除', remove_sure: '本当に削除', show_view: '書いたときの視点', check: '形が変わったため、位置がずれているかもしれません。', lost: '形が大きく変わり、元の場所が見つかりません。', right_place: 'この位置でよい',
      move_here: '置き直す', hint_move: '正しい場所をクリック', no_notes: 'まだ注釈はありません。上の「点」「線」「範囲」を選び、モデルに書き込んでください。', no_match: 'この表示に当てはまる注釈はありません。',
      no_parts: 'まだパーツはありません。名前を付けて追加し、モデルを塗ってください。', faces: '面', unpainted: 'パーツのない面：', color: '色', choose: '選ぶ', chosen: '選択中', name: '名前', key: 'Houdiniでの名前（英数字）',
      gone: 'サーバーにつながりません。AIに「レビュー画面をもう一度開いて」と頼んでください。書きかけの文は、この画面に残っています。', missing_kept: 'ファイルにない項目は残しました。',
      read_ok: '読み込みました。追加 {0}、変更 {1}。', conflicts: '同時に変わっていた {0} か所は、ファイルの内容にしました。', no_webgl: 'このブラウザーでは3Dを表示できません（WebGLが必要です）。', edited_new_model: '新しい形に切り替わりました'
    },
    en: {
      save_file: 'Save JSON', read_file: 'Read JSON', give_page: 'Save page to share', offline: 'What you write is only in this page. Before closing it, press "Save JSON" and take the file to the computer with the AI.', offline_saved: 'Saved. Take this file to the computer with the AI and ask it to read the notes.', notes: 'Notes', parts: 'Parts', add: 'Add', cancel: 'Cancel', undo: 'Undo',
      view: '3D model', text: 'What should change', filter: 'Notes to show', part_name: 'Name of a new part (e.g. left sleeve)', spread: 'Fill from the markers',
      overwrite: 'Also repaint painted faces', look: 'Look', point: 'Point', line: 'Line', area: 'Area', brush: 'Brush', piece: 'Connected piece', smooth: 'Smooth area',
      seed: 'Marker', erase: 'Erase', size: 'Brush size', angle: 'Crease angle', fit: 'Show all',
      hint_look: 'Left drag turns, right drag moves, wheel zooms', hint_tool: 'Right drag turns, Shift+drag moves, wheel zooms',
      hint_point: 'Click the place', hint_line: 'Drag over the surface', hint_area: 'Paint the area by dragging',
      hint_brush: 'Drag to paint', hint_piece: 'Paints everything that hangs together', hint_smooth: 'Paints up to the next crease', hint_seed: 'Put a marker on each part, then press "Fill from the markers"',
      hint_erase: 'Drag to take faces out of their part', need_part: 'Add a part and select it first', new_note: 'New note', saved: 'Saved', saving: 'Saving…',
      open: 'Open', fixed: 'To be checked', closed: 'Done', all: 'All', person: 'Person', person_file: 'Person (file)', reply: 'Reply', send: 'Send', close: 'Mark as done', reopen: 'Not fixed yet', open_again: 'Open again',
      remove: 'Delete', remove_sure: 'Really delete', show_view: 'View when written', check: 'The shape changed, so the place may be off.', lost: 'The shape changed too much to find the place again.', right_place: 'The place is right',
      move_here: 'Place again', hint_move: 'Click the right place', no_notes: 'No notes yet. Choose Point, Line or Area above and mark the model.', no_match: 'No notes in this list.',
      no_parts: 'No parts yet. Add a name, then paint the model.', faces: 'faces', unpainted: 'Faces without a part: ', color: 'Colour', choose: 'Select', chosen: 'Selected', name: 'Name', key: 'Name in Houdini (letters, digits)',
      gone: 'The server does not answer. Ask the AI to open the review page again. Unsent text stays on this page.', missing_kept: 'Entries missing in the file were kept.',
      read_ok: 'File read. Added {0}, changed {1}.', conflicts: '{0} places had changed on both sides; the file won.', no_webgl: 'This browser cannot show 3D (WebGL is needed).', edited_new_model: 'Switched to the new shape'
    }
  };
  var lang = (navigator.language || '').toLowerCase().indexOf('ja') === 0 ? 'ja' : 'en', T = WORDS[lang];
  var $ = function (id) { return document.getElementById(id); };
  var state = null, view = null, mesh = null, labels = null, model = 0, selected = null, part = null, tab = 'notes', tool = 'look';
  var draft = null, stroke = null, seeds = [], undo = [], busy = 0, moving = null, highlight = null, brush = .04, angle = 30, sure = null;

  function make(tag, props, children) {
    var e = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) {
      if (k === 'on') Object.keys(props.on).forEach(function (n) { e.addEventListener(n, props.on[n]); });
      else if (k in e && k !== 'list') e[k] = props[k];
      else e.setAttribute(k, props[k]);
    });
    (children || []).forEach(function (c) { if (c) e.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
    return e;
  }
  function button(text, run, kind) { return make('button', {type: 'button', textContent: text, className: kind || '', on: {click: run}}); }
  function fill(text, values) { return text.replace(/\{(\d)\}/g, function (_, i) { return values[i]; }); }
  function say(text) { $('saved').textContent = text; }

  // ---- server -----------------------------------------------------------------------------------------------------
  function ask(name, body) {
    if (localReview) return localReview.ask(name, body);
    return fetch(name, body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {}).then(function (r) {
      if (r.status === 404) throw {gone: true};
      return r.headers.get('Content-Type').indexOf('json') < 0 ? r.arrayBuffer() : r.json().then(function (v) {
        if (!r.ok) throw {message: v.error};
        return v;
      });
    }, function () { throw {gone: true}; }).then(function (v) { $('lost').hidden = true; return v; }, function (e) {
      if (e.gone) { $('lost').textContent = T.gone; $('lost').hidden = false; say(''); }
      throw e;
    });
  }
  function change(ops) {
    var before = labels.slice();
    busy++;
    say(T.saving);
    return ask('ops', {ops: ops}).then(function (reply) {
      busy--;
      return take(reply.state).then(function () { say(localReview ? T.offline : T.saved); return {results: reply.results, before: before}; });
    }, function (e) {
      busy--;
      if (!e.gone) say(e.message);
      paint();
      throw e;
    });
  }
  function quiet() {}
  function download(v, type) {
    var link = make('a', {href: URL.createObjectURL(new Blob([v.text], {type: type})), download: v.name});
    link.click();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 10000);
  }
  function poll() {
    if (document.hidden || busy || stroke) return;
    ask('revision').then(function (v) { if (!busy && !stroke && v.revision !== state.revision) return ask('state').then(take); }).catch(quiet);
  }
  function take(next) {
    if (state && next.revision < state.revision) return Promise.resolve();
    state = next;
    if (model !== next.model.version) {
      return ask('mesh').then(function (data) {
        read(data);
        var again = model !== 0;
        model = next.model.version;
        undo = []; seeds = []; stroke = null; draft = null; moving = null;
        $('composer').hidden = true;
        if (again) say(T.edited_new_model);
        show();
      });
    }
    show();
    return Promise.resolve();
  }

  // ---- mesh -------------------------------------------------------------------------------------------------------
  function read(data) {
    var size = new DataView(data).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, size))), at = 4 + size;
    var points = new Float32Array(data, at, head.points * 3), tri = new Uint32Array(data, at += head.points * 12, head.triangles * 3);
    var face = new Uint32Array(data, at += head.triangles * 12, head.triangles), weld = new Uint32Array(data, at + head.triangles * 4, head.points);
    var n = head.triangles, P = new Float32Array(9 * n), F = new Float32Array(3 * n), centre = new Float32Array(3 * head.faces), many = new Uint16Array(head.faces), i, k, c;
    for (i = 0; i < n; i++) {
      for (k = 0; k < 9; k++) P[9 * i + k] = points[3 * tri[3 * i + (k / 3 | 0)] + k % 3];
      var a = 9 * i, ux = P[a + 3] - P[a], uy = P[a + 4] - P[a + 1], uz = P[a + 5] - P[a + 2], vx = P[a + 6] - P[a], vy = P[a + 7] - P[a + 1], vz = P[a + 8] - P[a + 2];
      F[3 * i] = uy * vz - uz * vy; F[3 * i + 1] = uz * vx - ux * vz; F[3 * i + 2] = ux * vy - uy * vx;
      for (k = 0; k < 9; k++) centre[3 * face[i] + k % 3] += P[a + k] / 3;
      many[face[i]]++;
    }
    for (i = 0; i < head.faces; i++) for (k = 0; k < 3; k++) centre[3 * i + k] /= many[i] || 1;
    // smooth shading, but not over edges sharper than 40 degrees
    var start = new Uint32Array(head.points + 1), users = new Uint32Array(3 * n), N = new Float32Array(9 * n), L = new Float32Array(n);
    for (i = 0; i < 3 * n; i++) start[weld[tri[i]] + 1]++;
    for (i = 0; i < head.points; i++) start[i + 1] += start[i];
    var next = start.slice();
    for (i = 0; i < 3 * n; i++) users[next[weld[tri[i]]]++] = i / 3 | 0;
    for (i = 0; i < n; i++) L[i] = Math.hypot(F[3 * i], F[3 * i + 1], F[3 * i + 2]) || 1;
    for (i = 0; i < n; i++) for (c = 0; c < 3; c++) {
      var w = weld[tri[3 * i + c]], x = 0, y = 0, z = 0;
      for (k = start[w]; k < start[w + 1] && k < start[w] + 64; k++) {
        var o = users[k];
        if ((F[3 * i] * F[3 * o] + F[3 * i + 1] * F[3 * o + 1] + F[3 * i + 2] * F[3 * o + 2]) >= .766 * L[i] * L[o]) { x += F[3 * o]; y += F[3 * o + 1]; z += F[3 * o + 2]; }
      }
      var l = Math.hypot(x, y, z);
      if (!l) { x = F[3 * i]; y = F[3 * i + 1]; z = F[3 * i + 2]; l = L[i]; }
      N[9 * i + 3 * c] = x / l; N[9 * i + 3 * c + 1] = y / l; N[9 * i + 3 * c + 2] = z / l;
    }
    var d = [0, 1, 2].map(function (k) { return head.high[k] - head.low[k]; });
    mesh = {positions: P, normals: N, face: face, flat: F, centre: centre, faces: head.faces, triangles: n, size: Math.hypot(d[0], d[1], d[2]) || 1};
    var old = view && view.getCamera();
    if (!view) {
      view = createView3D($('view'), {positions: P, normals: N}, {onPick: picked, onDraw: placePins});
    } else {
      view.setMesh({positions: P, normals: N});
      view.setCamera(old);
    }
  }
  function ranges(faces) {
    var out = [], last = null;
    Array.from(faces).sort(function (a, b) { return a - b; }).forEach(function (n) {
      if (last && last[0] + last[1] === n) last[1]++;
      else out.push(last = [n, 1]);
    });
    return out;
  }
  function each(list, run) { list.forEach(function (r) { for (var i = r[0]; i < r[0] + r[1]; i++) run(i); }); }
  function rgb(hex) { return [1, 3, 5].map(function (i) { return parseInt(hex.substr(i, 2), 16); }); }

  function paint() {
    labels = new Int16Array(mesh.faces).fill(-1);
    state.parts.forEach(function (p, i) { each(p.faces, function (n) { labels[n] = i; }); });
    var colors = state.parts.map(function (p) { return rgb(p.color); }), out = new Uint8Array(4 * mesh.triangles), grey = [196, 199, 205], mark = [255, 176, 32];
    var marked = new Uint8Array(mesh.faces), note = state.notes.find(function (n) { return n.id === selected; });
    if (tab === 'notes' && note && note.kind === 'area') each(note.faces, function (n) { marked[n] = 1; });
    if (draft && draft.faces) draft.faces.forEach(function (n) { marked[n] = 1; });
    if (stroke && stroke.faces && tab === 'notes') stroke.faces.forEach(function (n) { marked[n] = 1; });
    for (var i = 0; i < mesh.triangles; i++) {
      var n = mesh.face[i], label = labels[n];
      if (stroke && stroke.faces && tab === 'parts' && stroke.faces.has(n)) label = stroke.erase ? -1 : state.parts.findIndex(function (p) { return p.key === part; });
      var c = marked[n] ? mark : label < 0 ? grey : colors[label], dull = tab === 'notes' && !marked[n] && label >= 0 ? .55 : 0;
      for (var k = 0; k < 3; k++) out[4 * i + k] = c[k] * (1 - dull) + grey[k] * dull;
      out[4 * i + 3] = 255;
    }
    view.setColors(out);
    lines();
  }
  function lines() {
    var S = [], paths = tab === 'notes' ? visible().filter(function (n) { return n.kind === 'line'; }).map(function (n) { return n.path; }) : [];
    if (draft && draft.path) paths.push(draft.path);
    if (stroke && stroke.path) paths.push(stroke.path);
    if (draft && draft.ring) paths.push(draft.ring);
    paths.forEach(function (p) { for (var i = 1; i < p.length; i++) S.push.apply(S, p[i - 1].concat(p[i])); });
    view.setLines(new Float32Array(S), [1, .45, .1], 4);
  }

  // ---- pins -------------------------------------------------------------------------------------------------------
  function visible() {
    var f = $('filter').value;
    return state.notes.filter(function (n) { return f === 'all' || n.status === f || (f === 'todo' && n.status !== 'closed') || n.id === selected; });
  }
  var pins = [];
  function buildPins() {
    $('pins').textContent = '';
    pins = [];
    var put = function (e, at) { $('pins').appendChild(e); pins.push([e, at]); };
    if (tab === 'notes') visible().forEach(function (n) {
      put(make('button', {type: 'button', className: 'pin ' + n.status + (n.position !== 'ok' ? ' unsure' : '') + (n.id === selected ? ' on' : ''), textContent: n.id, title: n.text,
                          on: {click: function () { select(n.id, false); }}}), n.at);
    });
    if (draft && draft.at) put(make('span', {className: 'pin seed'}), draft.at);
    if (tab === 'parts') seeds.forEach(function (s) {
      var p = state.parts.find(function (p) { return p.key === s.part; }), e = make('span', {className: 'pin seed'});
      if (p) { e.style.background = p.color; put(e, s.at); }
    });
    placePins();
  }
  function placePins() {
    if (!view) return;
    pins.forEach(function (p) {
      var at = view.project(p[1]);
      p[0].style.transform = 'translate(' + at.x.toFixed(1) + 'px,' + at.y.toFixed(1) + 'px)';
      p[0].style.visibility = at.visible ? 'visible' : 'hidden';
      p[0].classList.toggle('behind', at.hidden);
    });
  }
  function select(id, look) {
    selected = id;
    show();
    var card = document.querySelector('[data-note="' + id + '"]'), note = state.notes.find(function (n) { return n.id === id; });
    if (card) card.scrollIntoView({block: 'nearest'});
    if (look && note) {
      var c = view.getCamera(), far = Math.hypot(c.eye[0] - c.target[0], c.eye[1] - c.target[1], c.eye[2] - c.target[2]);
      if (view.project(note.at).hidden || !view.project(note.at).visible) view.setCamera({target: note.at, eye: note.at.map(function (v, k) { return v + note.normal[k] * far * .7; })});
    }
  }

  // ---- tools ------------------------------------------------------------------------------------------------------
  var TOOLS = {notes: ['look', 'point', 'line', 'area'], parts: ['look', 'brush', 'piece', 'smooth', 'seed', 'erase']}, PAINT = ['brush', 'erase', 'area'];
  function toolbar() {
    var bar = $('tools');
    bar.textContent = '';
    TOOLS[tab].forEach(function (name) {
      bar.appendChild(make('button', {type: 'button', textContent: T[name], 'aria-pressed': String(tool === name), on: {click: function () { moving = null; use(name); }}}));
    });
    var slider = function (text, value, low, high, set) {
      return make('label', {className: 'dim'}, [text, make('input', {type: 'range', min: low, max: high, step: (high - low) / 100, value: value, on: {input: function (e) { set(+e.target.value); }}})]);
    };
    if (PAINT.indexOf(tool) >= 0) bar.appendChild(slider(T.size, brush, .005, .2, function (v) { brush = v; }));
    if (tool === 'smooth') bar.appendChild(slider(T.angle, angle, 1, 90, function (v) { angle = v; }));
    bar.appendChild(button(T.fit, function () { view.fit(); }));
    var need = tab === 'parts' && ['look', 'erase'].indexOf(tool) < 0 && !part;
    $('hint').textContent = moving ? T.hint_move : need ? T.need_part : tool === 'look' ? T.hint_look : T['hint_' + tool] + (lang === 'ja' ? '（' : ' (') + T.hint_tool + (lang === 'ja' ? '）' : ')');
    view.setNavigation({left: tool === 'look' && !moving ? 'rotate' : 'none'});
    $('view').style.cursor = tool === 'look' && !moving ? 'grab' : 'crosshair';
  }
  function use(name) { tool = name; toolbar(); }
  function open(name) {
    tab = name;
    tool = 'look';
    moving = null;
    ['notes', 'parts'].forEach(function (n) { $(n).hidden = n !== name; $('tab_' + n).setAttribute('aria-selected', String(n === name)); });
    show();
  }
  function compose(d) {
    draft = d;
    d.view = view.getCamera();
    // the picture shows the model as it was looked at, with the new mark
    paint();
    d.picture = view.snapshot(900);
    $('composer').hidden = false;
    $('composer_title').textContent = T.new_note + (lang === 'ja' ? '（' + T[d.kind] + '）' : ' (' + T[d.kind] + ')');
    buildPins();
    $('notes').scrollTop = 0;
    $('text').focus();
  }
  function ring(hit) {
    // a circle on the surface: the picture of a point note has no pins
    var n = Array.from(mesh.flat.subarray(3 * hit.triangle, 3 * hit.triangle + 3)), l = Math.hypot(n[0], n[1], n[2]) || 1, r = .02 * mesh.size, out = [];
    n = n.map(function (v) { return v / l; });
    var a = Math.abs(n[0]) < .7 ? [1, 0, 0] : [0, 1, 0], u = [n[1] * a[2] - n[2] * a[1], n[2] * a[0] - n[0] * a[2], n[0] * a[1] - n[1] * a[0]], m = Math.hypot(u[0], u[1], u[2]);
    u = u.map(function (v) { return v / m; });
    var w = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]];
    for (var i = 0; i <= 24; i++) out.push([0, 1, 2].map(function (k) { return hit.point[k] + n[k] * r * .3 + r * (u[k] * Math.cos(i * Math.PI / 12) + w[k] * Math.sin(i * Math.PI / 12)); }));
    return out;
  }
  function picked(hit) {
    if (!hit) return;
    var at = hit.point;
    if (moving) {
      var id = moving;
      moving = null;
      toolbar();
      change([{op: 'note_edit', note: id, at: at}]).catch(quiet);
      return;
    }
    if (tool === 'point') compose({kind: 'point', at: at, ring: ring(hit)});
    if (tab !== 'parts' || !part) return;
    if (tool === 'piece') painted([{op: 'assign', part: part, where: {piece_at: at}}]);
    if (tool === 'smooth') painted([{op: 'assign', part: part, where: {smooth_at: at, angle: angle}}]);
    if (tool === 'seed') { seeds.push({part: part, at: at}); buildPins(); showParts(); }
  }
  function painted(ops) {
    change(ops).then(function (done) {
      var back = {};
      for (var i = 0; i < labels.length; i++) if (labels[i] !== done.before[i]) (back[done.before[i]] = back[done.before[i]] || []).push(i);
      // parts keep their place in the list while only faces change
      var keys = state.parts.map(function (p) { return p.key; });
      if (Object.keys(back).length) undo.push(Object.keys(back).map(function (k) { return {part: +k < 0 ? null : keys[k], faces: ranges(back[k])}; }));
      if (undo.length > 30) undo.shift();
      showParts();
    }).catch(quiet);
  }
  function touch(hit) {
    // faces around the place that look the same way as the face under the pointer
    var f = mesh.face[hit.triangle], r = brush * mesh.size, q = hit.point, F = mesh.flat, h = 3 * hit.triangle, C = mesh.centre;
    stroke.faces.add(f);
    for (var i = 0; i < mesh.triangles; i++) {
      var n = 3 * mesh.face[i], x = C[n] - q[0], y = C[n + 1] - q[1], z = C[n + 2] - q[2];
      if (x * x + y * y + z * z <= r * r && F[3 * i] * F[h] + F[3 * i + 1] * F[h + 1] + F[3 * i + 2] * F[h + 2] > 0) stroke.faces.add(mesh.face[i]);
    }
  }
  function step(e) {
    var hit = view.pick(e.clientX, e.clientY);
    if (!hit) return;
    if (stroke.path) {
      var last = stroke.path[stroke.path.length - 1];
      if (!last || Math.hypot(hit.point[0] - last[0], hit.point[1] - last[1], hit.point[2] - last[2]) > .006 * mesh.size) { stroke.path.push(hit.point); lines(); }
    } else {
      var had = stroke.faces.size;
      touch(hit);
      if (stroke.faces.size !== had) paint();
    }
  }
  function bind() {
    var canvas = $('view');
    canvas.addEventListener('pointerdown', function (e) {
      if (stroke) { stroke = null; paint(); return; }  // a second finger: the person wants to move the view
      if (e.button || e.shiftKey || moving || (tool !== 'line' && PAINT.indexOf(tool) < 0) || (tool === 'brush' && !part) || busy) return;
      stroke = tool === 'line' ? {path: []} : {faces: new Set(tool === 'area' && draft && draft.faces ? draft.faces : []), erase: tool === 'erase'};
      stroke.pointer = e.pointerId;
      step(e);
    });
    canvas.addEventListener('pointermove', function (e) { if (stroke && e.pointerId === stroke.pointer) step(e); });
    canvas.addEventListener('pointercancel', function () { stroke = null; paint(); });
    canvas.addEventListener('pointerup', function (e) {
      if (!stroke || e.pointerId !== stroke.pointer) return;
      var s = stroke;
      if (s.path) {
        stroke = null;
        if (s.path.length > 1) compose({kind: 'line', path: thin(s.path), at: s.path[0]});
        else lines();
      } else if (!s.faces.size) {
        stroke = null;
      } else if (tab === 'notes') {
        stroke = null;
        compose({kind: 'area', faces: s.faces});
      } else {
        painted([{op: 'assign', part: s.erase ? null : part, where: {faces: ranges(s.faces)}}]);
        stroke = null;  // the colours stay until the reply
      }
    });
    window.addEventListener('beforeunload', function (e) { if ((draft && $('text').value.trim()) || (localReview && localReview.unsaved)) e.preventDefault(); });
    document.addEventListener('visibilitychange', poll);
  }
  function thin(path) {
    var most = 32, out = [];
    if (path.length <= most) return path;
    for (var i = 0; i < most; i++) out.push(path[Math.round(i * (path.length - 1) / (most - 1))]);
    return out;
  }

  // ---- panels -----------------------------------------------------------------------------------------------------
  function who(by) { return by === 'person' ? T.person : by === 'person (file)' ? T.person_file : by; }
  function when(at) { return new Date(at).toLocaleString(lang, {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'}); }
  function noteCard(n) {
    var on = n.id === selected, edit = function (o) { return function () { change([Object.assign({op: 'note_edit', note: n.id}, o)]).catch(quiet); }; };
    var card = make('article', {className: 'card' + (on ? ' on' : ''), 'data-note': n.id}, [
      make('div', {className: 'row'}, [button('#' + n.id, function () { select(n.id, true); }, 'number'), make('span', {className: 'dim', textContent: T[n.kind] + (n.part_name ? ' / ' + n.part_name : '') + (n.moment ? ' / ' + n.moment.motion + ' ' + n.moment.time.toFixed(2) + ' s' : '')}),
                                       make('span', {className: 'dim count', textContent: T[n.status]})]),
      make('p', {textContent: n.text}), make('span', {className: 'dim', textContent: who(n.by) + ' ' + when(n.created)})]);
    if (n.position !== 'ok') {
      card.appendChild(make('span', {className: 'warn', textContent: T[n.position]}));
      card.appendChild(make('div', {className: 'row'}, [button(T.right_place, edit({position: 'ok'})), n.kind === 'point' && button(T.move_here, function () { moving = n.id; toolbar(); })]));
    }
    n.replies.forEach(function (r) { card.appendChild(make('div', {className: 'reply'}, [make('p', {textContent: r.text}), make('span', {className: 'dim', textContent: who(r.by) + ' ' + when(r.created)})])); });
    var row = make('div', {className: 'row'});
    if (n.status === 'open') row.appendChild(button(T.close, edit({status: 'closed'})));
    if (n.status === 'fixed') { row.appendChild(button(T.close, edit({status: 'closed'}), 'main')); row.appendChild(button(T.reopen, edit({status: 'open'}))); }
    if (n.status === 'closed') row.appendChild(button(T.open_again, edit({status: 'open'})));
    if (on) {
      if (n.picture) card.appendChild(make('img', {src: typeof n.picture === 'string' ? n.picture : 'picture_' + n.id, alt: ''}));
      if (n.view) row.appendChild(button(T.show_view, function () { view.setCamera(n.view); }));
      var input = make('input', {type: 'text', maxLength: 2000, 'aria-label': T.reply, placeholder: T.reply, className: 'grow', 'data-keep': 'reply' + n.id});
      card.appendChild(make('form', {className: 'row', on: {submit: function (e) {
        e.preventDefault();
        if (!input.value.trim()) return;
        var text = input.value;
        input.value = '';
        change([{op: 'note_edit', note: n.id, reply: text}]).catch(function () { var now = document.querySelector('[data-keep="reply' + n.id + '"]'); if (now) now.value = text; });
      }}}, [input, make('button', {type: 'submit', textContent: T.send})]));
      row.appendChild(button(sure === n.id ? T.remove_sure : T.remove, function () {
        if (sure !== n.id) { sure = n.id; showNotes(); return; }
        sure = selected = null;
        change([{op: 'note_delete', note: n.id}]).catch(quiet);
      }, 'plain'));
    }
    card.appendChild(row);
    return card;
  }
  // a rebuilt list keeps the words somebody is typing
  function rebuild(box, children) {
    var kept = {}, active = document.activeElement, name = active && active.getAttribute('data-keep'), at = name ? active.selectionStart : 0;
    box.querySelectorAll('[data-keep]').forEach(function (e) { if (e.getAttribute('data-keep').indexOf('reply') === 0 || e === active) kept[e.getAttribute('data-keep')] = e.value; });
    box.textContent = '';
    children.forEach(function (c) { box.appendChild(c); });
    box.querySelectorAll('[data-keep]').forEach(function (e) {
      var k = e.getAttribute('data-keep');
      if (k in kept) e.value = kept[k];
      if (k === name) { e.focus(); try { e.setSelectionRange(at, at); } catch (ignored) { /* not a text field */ } }
    });
  }
  function showNotes() {
    var list = visible();
    rebuild($('note_list'), list.length ? list.map(function (n) { var c = noteCard(n); c.style.width = '100%'; return c; })
      : [make('p', {className: 'dim', textContent: state.notes.length ? T.no_match : T.no_notes})]);
  }
  function showParts() {
    if (part && !state.parts.some(function (p) { return p.key === part; })) part = null;
    if (!part && state.parts.length) part = state.parts[0].key;
    rebuild($('part_list'), state.parts.length ? state.parts.map(function (p) {
      var edit = function (o) { change([Object.assign({op: 'part_edit', part: p.key}, o)]).then(function () { if (o.key && part === p.key) { part = o.key; show(); } }).catch(function () { showParts(); }); };
      var field = function (name) { return make('input', {type: 'text', value: p[name], maxLength: name === 'key' ? 32 : 64, 'aria-label': T[name], title: T[name], className: 'grow', 'data-keep': name + ' ' + p.key,
                                                          on: {change: function (e) { if (e.target.value.trim() && e.target.value !== p[name]) { var o = {}; o[name] = e.target.value.trim(); e.target.removeAttribute('data-keep'); edit(o); } else e.target.value = p[name]; }}}); };
      var faces = p.faces.reduce(function (s, r) { return s + r[1]; }, 0), card = make('article', {className: 'card' + (p.key === part ? ' on' : '')}, [
        make('div', {className: 'row'}, [make('input', {type: 'color', className: 'swatch', value: p.color, 'aria-label': T.color, on: {change: function (e) { edit({color: e.target.value}); }}}), field('name'),
          make('button', {type: 'button', textContent: part === p.key ? T.chosen : T.choose, 'aria-pressed': String(part === p.key), 'aria-label': p.name + ' ' + (part === p.key ? T.chosen : T.choose), on: {click: function () { part = p.key; show(); }}})]),
        make('div', {className: 'row'}, [field('key'), make('span', {className: 'dim count', textContent: faces + ' ' + T.faces}),
          button(sure === p.key ? T.remove_sure : T.remove, function () {
            if (sure !== p.key) { sure = p.key; showParts(); return; }
            sure = null; undo = []; seeds = seeds.filter(function (s) { return s.part !== p.key; });
            change([{op: 'part_delete', part: p.key}]).catch(quiet);
          }, 'plain')])]);
      card.style.width = '100%';
      return card;
    }) : [make('p', {className: 'dim', textContent: T.no_parts})]);
    $('undo').disabled = !undo.length;
    $('spread').disabled = !seeds.length;
    $('unpainted').textContent = T.unpainted + (mesh.faces - state.parts.reduce(function (s, p) { return s + p.faces.reduce(function (t, r) { return t + r[1]; }, 0); }, 0));
  }
  function show() {
    $('title').textContent = document.title = state.title;
    $('model').textContent = state.model.label + (state.model.version > 1 ? ' v' + state.model.version : '');
    var f = $('filter'), was = f.value || 'todo', count = function (s) { return state.notes.filter(function (n) { return s === 'all' || (s === 'todo' ? n.status !== 'closed' : n.status === s); }).length; };
    f.textContent = '';
    [['todo', T.open + ' + ' + T.fixed], ['open', T.open], ['fixed', T.fixed], ['closed', T.closed], ['all', T.all]].forEach(function (o) { f.appendChild(make('option', {value: o[0], textContent: o[1] + ' (' + count(o[0]) + ')'})); });
    f.value = was;
    showNotes();
    showParts();
    toolbar();
    paint();
    buildPins();
  }

  // ---- start ------------------------------------------------------------------------------------------------------
  function start() {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-t]').forEach(function (e) { e.textContent = T[e.getAttribute('data-t')]; });
    document.querySelectorAll('[data-label]').forEach(function (e) { var t = T[e.getAttribute('data-label')]; e.setAttribute('aria-label', t); if ('placeholder' in e) e.placeholder = t; });
    $('tab_notes').addEventListener('click', function () { open('notes'); });
    $('tab_parts').addEventListener('click', function () { open('parts'); });
    $('filter').addEventListener('change', function () { selected = null; show(); });
    $('cancel').addEventListener('click', function () { draft = null; $('composer').hidden = true; $('text').value = ''; paint(); buildPins(); });
    $('composer').addEventListener('submit', function (e) {
      e.preventDefault();
      if (!$('text').value.trim() || !draft || busy) return;
      var op = {op: 'note_add', text: $('text').value, view: draft.view, picture: draft.picture};
      if (draft.kind === 'point') op.at = draft.at;
      if (draft.kind === 'line') op.path = draft.path;
      if (draft.kind === 'area') op.where = {faces: ranges(draft.faces)};
      change([op]).then(function (done) { draft = null; $('text').value = ''; $('composer').hidden = true; select(done.results[0].note, false); }).catch(quiet);
    });
    $('new_part').addEventListener('submit', function (e) {
      e.preventDefault();
      var name = $('part_name').value.trim();
      if (!name) return;
      change([{op: 'part_add', name: name}]).then(function (done) { part = done.results[0].part; $('part_name').value = ''; if (tool === 'look') tool = 'brush'; show(); }).catch(quiet);
    });
    $('undo').addEventListener('click', function () {
      var last = undo.pop();
      if (last) change(last.map(function (g) { return {op: 'assign', part: g.part, where: {faces: g.faces}}; })).catch(quiet);
    });
    $('spread').addEventListener('click', function () { painted([{op: 'spread', seeds: seeds, overwrite: $('overwrite').checked}]); seeds = []; });
    $('save_file').addEventListener('click', function () {
      ask('file').then(function (v) { download(v, 'application/json'); if (localReview) say(T.offline_saved); }).catch(quiet);
    });
    $('give_page').hidden = !!localReview;
    $('give_page').addEventListener('click', function () { ask('page').then(function (v) { download(v, 'text/html'); }).catch(function (e) { if (!e.gone) say(e.message); }); });
    $('read_file').addEventListener('click', function () { $('file').click(); });
    $('file').addEventListener('change', function () {
      var f = $('file').files[0];
      $('file').value = '';
      if (!f) return;
      f.text().then(function (text) { return ask('import', {text: text}); }).then(function (v) {
        undo = [];
        return take(v.state).then(function () {
          say(fill(T.read_ok, [v.report.added, v.report.changed]) + (v.report.conflicts.length ? ' ' + fill(T.conflicts, [v.report.conflicts.length]) : '') + (v.report.missing_in_file_kept ? ' ' + T.missing_kept : ''));
        });
      }).catch(function (e) { if (!e.gone) say(e.message || String(e)); });
    });
    bind();
    ask('state').then(take).then(function () { open('notes'); if (localReview) say(T.offline); else setInterval(poll, 2000); }).catch(function (e) {
      if (!e.gone) { $('lost').textContent = /WebGL/.test(e.message) ? T.no_webgl : e.message; $('lost').hidden = false; }
    });
  }
  start();
}());
