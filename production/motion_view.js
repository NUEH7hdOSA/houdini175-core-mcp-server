/* The motion page: plays the poses, colours what goes through, jumps to the worst moments (motion_view.py writes its data). */
(function () {
  'use strict';
  var JA = /^ja/i.test(navigator.language || '');
  var TEXT = JA ? {
    worst: '一番深い突き抜け', show: '表示', toWorst: '一番ひどい瞬間へ', places: '突き抜け', times_strip: '調べた時点', notes: '注釈', give: 'AIに渡す文', save: 'ファイルに保存', read: 'ファイルを読む', write: '＋ 注釈を付ける', add: '追加', cancel: 'やめる', remove: '削除', removeSure: '本当に削除',
    noNotes: '「＋ 注釈を付ける」を押してから、モデルの気になる所をクリックしてください。注釈は、その動きと時刻も覚えます。', newNote: 'この場所への注釈', hintWrite: '注釈を付けたい所をクリック（ドラッグで回転もできます）',
    saved: '保存しました。このファイルをAIのいるPCに渡し、「注釈を読み込んで」と頼んでください。', readBad: 'このファイルは読めません：', readOther: '別のモデルの注釈です', readOk: function (n) { return n + '件を読み込みました。'; }, unsaved: '（未保存）', askNotes: '次の注釈に対応してください。', before: '前の突き抜け', after: '次の突き抜け',
    play: '▶ 再生', stop: '■ 停止', speed: '速さ', close: '閉じる', copy: 'コピー', copied: 'コピーしました', shallow: '浅い', none: 'なし',
    hint: 'ドラッグで回転、右ドラッグで移動、ホイールで拡大', body: '体', tellTitle: 'AIに渡す文', tellText: '次の文をAIに渡してください。直す場所、そのままでよい場所、注釈が伝わります。',
    fix: '直す', fine: '問題なし', inside: '服が体の中', showing: '体が服の外', through: '手足が布の外', atLeast: '以上', how: '深い順です。選ぶと、その瞬間と場所へ移ります。', seconds: '秒', at: ' 付近',
    clear: '調べた時点では、突き抜けは見つかりませんでした。', no3d: 'このブラウザーでは3D表示を使えません。', clean: 'この時点は突き抜けなし', deep: '深さ ',
    ready: {walk: '歩く', run: '走る', jump: '跳ぶ', squat: 'しゃがむ', raise_arms: '腕を上げる', bend: '体を曲げる'},
    unjudged: {mostly_not_judged: '服の半分以上を判定できていません。「突き抜けなし」とは言えません。', under_the_body_at_rest: '動く前から体の中にある所は、判定していません。',
      clothes_with_own_bones: '揺れ用の骨に付いた所は、ゲームの中と動きが違うことがあります。'},
    state: function (p, n, all) { return p + 'か所で突き抜け。調べた' + all + '時点のうち' + n + '時点。'; }, more: function (n) { return 'ほかに浅い' + n + 'か所は一覧にありません。'; },
    times: function (n) { return n + '時点'; }, count: function (f, o, r, n) { return '直す ' + f + '・問題なし ' + o + '・未判断 ' + r + '・注釈 ' + n; },
    askFix: '次の突き抜けを直してください。', askFine: '次の場所は、このままで問題ありません。', askRest: function (n) { return 'まだ判断していない場所が' + n + 'か所あります。'; },
    askEnd: '直したら、同じ動きを motion_view でもう一度見せてください。', askNone: '直す場所はありません。', model: 'モデル：', rest: '静止時の位置 '
  } : {
    worst: 'Deepest place', show: 'Show', toWorst: 'Go to the worst moment', places: 'Going through', times_strip: 'Times looked at', notes: 'Notes', give: 'Text for AI', save: 'Save file', read: 'Read file', write: '+ Add a note', add: 'Add', cancel: 'Cancel', remove: 'Delete', removeSure: 'Really delete',
    noNotes: 'Press "+ Add a note", then click the place on the model. A note remembers the motion and the time too.', newNote: 'Note for this place', hintWrite: 'Click the place for the note (dragging still turns)',
    saved: 'Saved. Take this file to the computer with the AI and ask it to read the notes.', readBad: 'This file cannot be read: ', readOther: 'it belongs to another model', readOk: function (n) { return n + ' entries read.'; }, unsaved: ' (not saved)', askNotes: 'Please act on these notes.', before: 'Previous place', after: 'Next place',
    play: '▶ Play', stop: '■ Stop', speed: 'Speed', close: 'Close', copy: 'Copy', copied: 'Copied', shallow: 'shallow', none: 'none',
    hint: 'Drag to turn, right-drag to move, wheel to zoom', body: 'Body', tellTitle: 'Text for the AI', tellText: 'Give this text to the AI. It says what to repair, what may stay, and your notes.',
    fix: 'Repair', fine: 'Fine', inside: 'clothes in the body', showing: 'body in front of clothes', through: 'a limb out through the cloth', atLeast: ' or more', how: 'Deepest first. Choose one to go to its moment and place.', seconds: ' s', at: '',
    clear: 'Nothing goes through at the times looked at.', no3d: 'This browser cannot show 3D.', clean: 'nothing goes through here', deep: 'depth ',
    ready: {walk: 'walk', run: 'run', jump: 'jump', squat: 'squat', raise_arms: 'raise arms', bend: 'bend'},
    unjudged: {mostly_not_judged: 'More than half of a garment could not be judged, so this is no all-clear.', under_the_body_at_rest: 'What lies in the body before any motion is not judged.',
      clothes_with_own_bones: 'What hangs on swinging bones may move differently in the game.'},
    state: function (p, n, all) { return p + (p === 1 ? ' place goes' : ' places go') + ' through, at ' + n + ' of ' + all + ' times looked at.'; }, more: function (n) { return n + ' shallower places are not listed.'; },
    times: function (n) { return n + (n === 1 ? ' time' : ' times'); }, count: function (f, o, r, n) { return 'repair ' + f + ' · fine ' + o + ' · open ' + r + ' · notes ' + n; },
    askFix: 'Please repair these places where clothes and body go through each other.', askFine: 'These places may stay as they are.', askRest: function (n) { return n + ' places are not decided yet.'; },
    askEnd: 'Then show me the same motions again with motion_view.', askNone: 'Nothing has to be repaired.', model: 'Model: ', rest: 'at rest '
  };
  var BODY = [188, 180, 172], CLOTHES = [[104, 136, 176], [118, 158, 134], [150, 130, 178], [96, 152, 164], [138, 146, 160], [170, 136, 160], [128, 150, 110], [120, 124, 180]];
  var RAMP = [[255, 214, 80], [255, 140, 40], [230, 40, 30]];
  var data = pageData('motion'), $ = function (id) { return document.getElementById(id); };
  document.documentElement.lang = JA ? 'ja' : 'en';
  Array.prototype.forEach.call(document.querySelectorAll('[data-text]'), function (e) { e.textContent = TEXT[e.getAttribute('data-text')]; });

  var matrices = unpackArray(data.matrices), times = data.times, places = data.places, view = null;
  var deepest = places.length ? places[0].depth : 0, chosen = null, playing = false, started = 0, clock = 0, sample = 0, from = 0;
  var motions = [], motionOf = [];
  data.motions.forEach(function (m) {
    var first = motionOf.length;
    for (var i = 0; i < m.count; i++) motionOf.push(motions.length);
    motions.push({name: m.ready && TEXT.ready[m.name] || m.name, first: first, last: first + m.count - 1});
  });
  var byName = {};
  data.motions.forEach(function (m, i) { byName['m ' + m.name] = i; });
  var parts = data.parts.map(function (raw, i) {
    var p = {name: raw.name, garment: i - 1, colour: i ? CLOTHES[(i - 1) % CLOTHES.length] : BODY, shown: true, points: unpackArray(raw.points), held: unpackArray(raw.held),
             joints: unpackArray(raw.joints), shares: unpackArray(raw.shares), triangles: unpackArray(raw.triangles),
             starts: unpackArray(raw.found.starts), found: unpackArray(raw.found.triangles), depths: unpackArray(raw.found.depths)};
    p.posed = new Float32Array(p.points.length);
    p.normals = new Float32Array(p.points.length);
    p.marks = new Float32Array(p.triangles.length / 3);
    return p;
  });

  // ---- poses --------------------------------------------------------------------------------------------------
  var row = data.joints * 12, mixed = new Float32Array(row);
  /* The matrices between two looked-at times: a straight way from one to the next, only while playing. */
  function mix(a, b, s) { for (var i = 0; i < row; i++) mixed[i] = matrices[a * row + i] * (1 - s) + matrices[b * row + i] * s; }
  function skin(p) {
    var P = p.points, out = p.posed, at = 0, m = mixed;
    for (var v = 0; v < p.held.length; v++) {
      var x = P[3 * v], y = P[3 * v + 1], z = P[3 * v + 2], X = 0, Y = 0, Z = 0;
      for (var k = 0; k < p.held[v]; k++, at++) {
        var j = 12 * p.joints[at], w = p.shares[at];
        X += w * (m[j] * x + m[j + 3] * y + m[j + 6] * z + m[j + 9]);
        Y += w * (m[j + 1] * x + m[j + 4] * y + m[j + 7] * z + m[j + 10]);
        Z += w * (m[j + 2] * x + m[j + 5] * y + m[j + 8] * z + m[j + 11]);
      }
      out[3 * v] = X; out[3 * v + 1] = Y; out[3 * v + 2] = Z;
    }
  }
  function shade(p) {
    var P = p.posed, N = p.normals, T = p.triangles;
    N.fill(0);
    for (var t = 0; t < T.length; t += 3) {
      var a = 3 * T[t], b = 3 * T[t + 1], c = 3 * T[t + 2];
      var ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2], vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
      var x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx;
      N[a] += x; N[a + 1] += y; N[a + 2] += z; N[b] += x; N[b + 1] += y; N[b + 2] += z; N[c] += x; N[c + 1] += y; N[c + 2] += z;
    }
  }
  function spread(name) {
    var visible = parts.filter(function (p) { return p.shown; }), size = visible.reduce(function (n, p) { return n + p.triangles.length; }, 0);
    var out = new Float32Array(3 * size), at = 0;
    visible.forEach(function (p) {
      for (var i = 0; i < p.triangles.length; i++) { var v = 3 * p.triangles[i]; out[at++] = p[name][v]; out[at++] = p[name][v + 1]; out[at++] = p[name][v + 2]; }
    });
    return out;
  }
  function colours() {
    var visible = parts.filter(function (p) { return p.shown; }), out = new Uint8Array(4 * visible.reduce(function (n, p) { return n + p.marks.length; }, 0)), at = 0;
    visible.forEach(function (p) {
      for (var t = 0; t < p.marks.length; t++) {
        var c = p.marks[t] ? ramp(p.marks[t]) : p.colour;
        out[at++] = c[0]; out[at++] = c[1]; out[at++] = c[2]; out[at++] = 255;
      }
    });
    return out;
  }
  function ramp(depth) {
    var s = 2 * Math.sqrt(Math.min(1, depth / (deepest || 1))), k = Math.min(1, Math.floor(s));
    return RAMP[k].map(function (v, i) { return Math.round(v + (RAMP[k + 1][i] - v) * (s - k)); });
  }
  function mark(n) { parts.forEach(function (p) { p.marks.fill(0); for (var i = p.starts[n]; i < p.starts[n + 1]; i++) p.marks[p.found[i]] = p.depths[i]; }); }
  /* What each time shows of the garments that are visible. */
  function depthAt(n) {
    var top = 0;
    parts.forEach(function (p) { if (p.shown) for (var i = p.starts[n]; i < p.starts[n + 1]; i++) top = Math.max(top, p.depths[i]); });
    return top;
  }
  var line = [];
  function measure() { line = times.map(function (_, n) { return depthAt(n); }); }

  /* A sphere around all poses, and whether the character walks away: then the camera goes along. */
  var walks = false, middle = null;
  function room() {
    var low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity], way = [Infinity, -Infinity, Infinity, -Infinity];
    times.forEach(function (_, n) {
      mix(n, n, 0);
      parts.forEach(function (p) {
        skin(p);
        for (var i = 0; i < p.posed.length; i++) { low[i % 3] = Math.min(low[i % 3], p.posed[i]); high[i % 3] = Math.max(high[i % 3], p.posed[i]); }
      });
      var c = centre();
      way = [Math.min(way[0], c[0]), Math.max(way[1], c[0]), Math.min(way[2], c[2]), Math.max(way[3], c[2])];
    });
    walks = Math.max(way[1] - way[0], way[3] - way[2]) > .5 * data.tall;
    return {center: low.map(function (v, k) { return (v + high[k]) / 2; }), radius: Math.max(1e-6, Math.hypot(high[0] - low[0], high[1] - low[1], high[2] - low[2]) / 2)};
  }
  function centre() {
    var P = parts[0].posed, out = [0, 0, 0];
    for (var i = 0; i < P.length; i++) out[i % 3] += 3 * P[i] / P.length;
    return out;
  }
  function pose(a, b, s, whole) {
    sample = s < .5 ? a : b;
    mix(a, b, s);
    parts.forEach(function (p) { if (p.shown || p.garment < 0) { skin(p); if (p.shown) shade(p); } });
    mark(sample);
    if (view) {
      if (whole) view.setMesh({positions: spread('posed'), normals: spread('normals')});
      else view.setPose(spread('posed'), spread('normals'));
      view.setColors(colours());
      var next = centre();
      if (walks && middle) {
        var eye = view.getCamera(), dx = next[0] - middle[0], dz = next[2] - middle[2];
        view.setCamera({eye: [eye.eye[0] + dx, eye.eye[1], eye.eye[2] + dz], target: [eye.target[0] + dx, eye.target[1], eye.target[2] + dz]});
      }
      middle = next;
    }
    chart(a + (b - a) * s);
    say();
  }
  function stand(n, whole) { pose(n, n, 0, whole); }

  // ---- notes --------------------------------------------------------------------------------------------------
  var notes = [], noting = false, draft = null, tab = 'places', unsaved = false, sure = null, note = null;
  function corner(p, name, triangle, weights) {
    return [0, 1, 2].map(function (k) { return weights.reduce(function (s, w, c) { return s + w * p[name][3 * p.triangles[3 * triangle + c] + k]; }, 0); });
  }
  function facing(p, name, triangle) {
    var q = [0, 1, 2].map(function (c) { var v = 3 * p.triangles[3 * triangle + c]; return [p[name][v], p[name][v + 1], p[name][v + 2]]; });
    var u = q[1].map(function (v, k) { return v - q[0][k]; }), w = q[2].map(function (v, k) { return v - q[0][k]; });
    var n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], l = Math.hypot(n[0], n[1], n[2]) || 1;
    return n.map(function (v) { return v / l; });
  }
  function spot(n) { return corner(parts[n.mark.part], 'posed', n.mark.triangle, n.mark.weights); }
  function circle(at, n) {
    var a = Math.abs(n[0]) < .7 ? [1, 0, 0] : [0, 1, 0], r = .02 * data.tall, S = [], last = null;
    var u = [n[1] * a[2] - n[2] * a[1], n[2] * a[0] - n[0] * a[2], n[0] * a[1] - n[1] * a[0]], l = Math.hypot(u[0], u[1], u[2]);
    u = u.map(function (v) { return v / l; });
    var w = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]];
    for (var i = 0; i <= 24; i++) {
      var q = [0, 1, 2].map(function (k) { return at[k] + .3 * r * n[k] + r * (u[k] * Math.cos(i * Math.PI / 12) + w[k] * Math.sin(i * Math.PI / 12)); });
      if (last) S.push.apply(S, last.concat(q));
      last = q;
    }
    return new Float32Array(S);
  }
  function clicked(hit) {
    if (!noting || !hit) return;
    halt();
    var t = hit.triangle, at = 0;
    parts.some(function (p, i) {
      if (!p.shown) return false;
      if (t < p.marks.length) { at = i; return true; }
      t -= p.marks.length;
      return false;
    });
    draft = {mark: {part: at, triangle: t, weights: hit.barycentric}, sample: sample};
    view.setLines(circle(spot(draft), facing(parts[at], 'posed', t)), [1, .75, .1], 4);
    draft.picture = view.snapshot(900);
    open('notes');
    $('composer').hidden = false;
    $('composerTitle').textContent = TEXT.newNote + '（' + about(draft) + '）';
    $('words').focus();
  }
  function about(n) { return (n.mark.part ? parts[n.mark.part].name : TEXT.body) + '・' + motions[motionOf[n.sample]].name + ' ' + times[n.sample].toFixed(2) + TEXT.seconds; }
  function discard() { draft = null; $('composer').hidden = true; $('words').value = ''; if (view) view.setLines(new Float32Array(0)); }
  function write(on) {
    noting = on;
    $('write').setAttribute('aria-pressed', String(on));
    document.querySelector('.motion .pane').classList.toggle('noting', on);
    $('hint').textContent = on ? TEXT.hintWrite : TEXT.hint;
  }
  function pins() {
    var box = $('pins');
    while (box.children.length > notes.length) box.removeChild(box.lastChild);
    notes.forEach(function (n, i) {
      var b = box.children[i];
      if (!b) { b = box.appendChild(element('button', String(i + 1))); b.type = 'button'; b.addEventListener('click', function () { open('notes'); visit(notes[i]); }); }
      var p = parts[n.mark.part], at = p.shown && view ? view.project(spot(n)) : null;
      b.title = n.text;
      b.setAttribute('aria-label', (i + 1) + ' ' + n.text);
      b.hidden = !(at && at.visible);
      b.classList.toggle('on', n === note);
      b.classList.toggle('behind', !!(at && at.hidden));
      if (at) { b.style.left = at.x + 'px'; b.style.top = at.y + 'px'; }
    });
  }
  function visit(n) {
    playing = false;
    $('play').textContent = TEXT.play;
    choose(null);
    note = n;
    stand(n.sample);
    if (view) look({at: spot(n), normal: facing(parts[n.mark.part], 'posed', n.mark.triangle)});
    listNotes();
  }
  function listNotes() {
    var all = $('notes');
    all.textContent = '';
    notes.forEach(function (n, i) {
      var li = element('li', '', n === note ? 'chosen' : ''), button = element('button', '', 'go'), row = element('div', '', 'verdict'), drop = element('button', sure === n ? TEXT.removeSure : TEXT.remove);
      button.type = drop.type = 'button';
      button.appendChild(element('span', (i + 1) + '. ' + n.text, 'words'));
      button.appendChild(element('small', about(n)));
      button.addEventListener('click', function () { visit(n); });
      drop.addEventListener('click', function () {
        if (sure !== n) { sure = n; listNotes(); return; }
        notes.splice(notes.indexOf(n), 1);
        note = sure = null;
        touched(); listNotes(); pins();
      });
      row.appendChild(drop); li.appendChild(button); li.appendChild(row); all.appendChild(li);
    });
    $('noNotes').hidden = notes.length > 0;
    count();
  }
  function touched() { unsaved = true; count(); }
  function open(name) {
    tab = name;
    ['Places', 'Notes'].forEach(function (n) { var on = n.toLowerCase() === name; $('pane' + n).hidden = !on; $('tab' + n).setAttribute('aria-selected', String(on)); });
  }
  /* The same format as a model review (review_store.py): places at rest, with the moment they are about. */
  function saved() {
    var round = function (v) { return v.map(function (c) { return Number(c.toFixed(6)); }); }, room = 6000000;
    var rows = places.filter(function (p) { return p.verdict; }).map(function (p) {
      return {kind: 'point', status: p.verdict === 'fix' ? 'open' : 'closed', text: TEXT[p.verdict] + ': ' + where(p) + ' / ' + TEXT[p.kind] + ' ' + depthOf(p), by: 'person (file)', created: new Date().toISOString(), at: p.at_rest,
              moment: {motion: p.motion, time: p.time, at: p.at}, place: {mesh: p.mesh, joint: p.joint, verdict: p.verdict}, replies: []};
    }).concat(notes.map(function (n) {
      var p = parts[n.mark.part], row = {kind: 'point', status: 'open', text: n.text, by: 'person (file)', created: n.created, at: round(corner(p, 'rest', n.mark.triangle, n.mark.weights)), normal: round(facing(p, 'rest', n.mark.triangle)),
        moment: {motion: data.motions[motionOf[n.sample]].name, time: times[n.sample], at: round(n.at)}, mark: n.mark, replies: []};
      if (n.picture && (room -= n.picture.length) > 0) row.picture = n.picture;
      return row;
    }));
    return {format: 'model-review/1', about: data.about, title: data.title.slice(0, 64), model: {label: data.title, sha256: data.source.sha256, source: data.source}, parts: [], notes: rows};
  }
  function where(p) { return p.mesh + (p.joint ? ' / ' + p.joint : ''); }
  function sampleAt(moment) {
    var m = moment && byName['m ' + moment.motion];
    if (m === undefined) return -1;
    for (var n = motions[m].first; n <= motions[m].last; n++) if (Math.abs(times[n] - moment.time) < 1e-3) return n;
    return -1;
  }
  function take(text) {
    var value = JSON.parse(text), taken = 0;
    if (!value || value.format !== 'model-review/1' || !Array.isArray(value.notes)) throw new Error('model-review/1');
    if (!value.model || value.model.sha256 !== data.source.sha256) throw new Error(TEXT.readOther);
    value.notes.forEach(function (row) {
      var n = sampleAt(row.moment), m = row.mark;
      if (row.place) {
        places.forEach(function (p) { if (p.mesh === row.place.mesh && p.joint === row.place.joint && p.motion === row.moment.motion && (row.place.verdict === 'fix' || row.place.verdict === 'fine')) { p.verdict = row.place.verdict; taken++; } });
      } else if (n >= 0 && m && parts[m.part] && m.triangle >= 0 && m.triangle < parts[m.part].marks.length && Array.isArray(m.weights) && m.weights.length === 3 && m.weights.every(Number.isFinite) && typeof row.text === 'string'
                 && !notes.some(function (o) { return o.text === row.text && o.created === row.created; })) {
        var picture = typeof row.picture === 'string' ? row.picture : null;
        notes.push({mark: {part: m.part, triangle: m.triangle, weights: m.weights}, sample: n, text: row.text.slice(0, 2000), created: String(row.created), at: row.moment.at, picture: picture});
        taken++;
      }
    });
    return taken;
  }

  // ---- time ---------------------------------------------------------------------------------------------------
  function millimetres(v) { return (1000 * v).toFixed(v < .01 ? 1 : 0) + ' mm'; }
  function say() {
    var m = motions[motionOf[sample]], text = m.name + '　' + times[sample].toFixed(2) + TEXT.seconds + '　' + (line[sample] ? TEXT.deep + millimetres(line[sample]) : TEXT.clean);
    $('now').textContent = text;
    $('time').value = sample;
    $('time').setAttribute('aria-valuetext', text);
    Array.prototype.forEach.call($('places').children, function (li) { li.classList.toggle('chosen', li.place === chosen); });
  }
  function play(on) {
    playing = on;
    $('play').textContent = on ? TEXT.stop : TEXT.play;
    if (!on) { stand(sample); return; }
    choose(null);
    note = null;
    var m = motions[motionOf[sample]];
    if (sample === m.last) sample = m.first;
    from = times[sample]; started = 0;
    requestAnimationFrame(step);
  }
  function step(now) {
    if (!playing) return;
    if (!started) { started = now; clock = now; }
    var m = motions[motionOf[sample]], length = times[m.last] - times[m.first];
    from += (now - clock) / 1000 * Number($('speed').value);
    clock = now;
    if (length > 0 && from > times[m.last]) from = times[m.first] + (from - times[m.first]) % length;
    var a = m.first;
    while (a < m.last - 1 && times[a + 1] <= from) a++;
    var b = Math.min(m.last, a + 1), gap = times[b] - times[a];
    pose(a, b, gap > 0 ? Math.min(1, Math.max(0, (from - times[a]) / gap)) : 0);
    requestAnimationFrame(step);
  }
  function halt() { if (playing) play(false); }
  function choose(place) { chosen = place; if (place) note = null; ring(); }

  function chart(position) {
    var canvas = $('chart'), ratio = window.devicePixelRatio || 1, w = canvas.clientWidth, h = canvas.clientHeight, ink = canvas.getContext('2d');
    if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) { canvas.width = Math.round(w * ratio); canvas.height = Math.round(h * ratio); }
    ink.setTransform(ratio, 0, 0, ratio, 0, 0);
    ink.clearRect(0, 0, w, h);
    var gap = (w - 2) / Math.max(1, times.length - 1), x = function (n) { return 1 + n * gap; }, floor = h - 6, room = h - 32;
    line.forEach(function (depth, n) {
      var high = depth ? Math.max(4, room * Math.sqrt(depth / (deepest || 1))) : 2;
      ink.fillStyle = depth ? 'rgb(' + ramp(depth).join(',') + ')' : '#4a505c';
      ink.fillRect(x(n) - Math.max(1, gap * .7) / 2, floor - high, Math.max(1, gap * .7), high);
    });
    ink.font = '12px system-ui, sans-serif';
    motions.forEach(function (m, i) {
      if (i) { ink.fillStyle = '#5b6270'; ink.fillRect(x(m.first) - gap / 2, 0, 1, h); }
      ink.save();
      ink.beginPath(); ink.rect(x(m.first) - gap / 2, 0, (m.last - m.first + 1) * gap, 22); ink.clip();
      ink.fillStyle = '#c4c9d3';
      ink.fillText(m.name, x(m.first) - (i ? gap / 2 : 0) + 6, 15);
      ink.restore();
    });
    ink.fillStyle = '#fff';
    ink.fillRect(x(position) - 1, 0, 2, h);
  }

  // ---- places -------------------------------------------------------------------------------------------------
  function listed() { return places.filter(function (p) { return parts[p.garment + 1].shown; }); }
  function short(joint) { return joint.replace(/^.*[:|]/, ''); }
  function depthOf(p) { return millimetres(p.depth) + (p.kind === 'through' && p.depth > .999 * data.reach ? TEXT.atLeast : ''); }
  function ring() {
    var e = $('ring'), here = null;
    if (view && chosen && !playing && sample === chosen.sample) here = view.project(chosen.at);
    e.hidden = !(here && here.visible);
    if (here) { e.style.left = here.x + 'px'; e.style.top = here.y + 'px'; }
    pins();
  }
  function look(place) {
    // from outside onto the place; tilted when a limb or the chin is in the way
    var n = place.normal, size = .6 * data.tall, best = null;
    if (place.kind === 'through') {
      // the limb is in front of the cloth it went through: that is the picture to show, from outside
      var c = centre(), out = [place.at[0] - c[0], 0, place.at[2] - c[2]];
      if (n[0] * out[0] + n[2] * out[2] < 0) n = n.map(function (v) { return -v; });
      size = .8 * data.tall;
    }
    var flat = Math.atan2(n[0], n[2]), up = Math.asin(Math.max(-1, Math.min(1, n[1]))), lifted = place.at.map(function (v, k) { return v + n[k] * .004 * data.tall; });
    [[0, 0], [.6, 0], [-.6, 0], [0, .6], [0, -.6], [1.1, 0], [-1.1, 0], [1.1, .5], [-1.1, .5], [1.1, -.5], [-1.1, -.5], [Math.PI, 0], [2.3, 0], [-2.3, 0], [0, 1.2]].some(function (o) {
      var a = flat + o[0], b = Math.max(-1.3, Math.min(1.3, up + o[1]));
      var camera = {target: place.at, eye: [place.at[0] + size * Math.sin(a) * Math.cos(b), place.at[1] + size * Math.sin(b), place.at[2] + size * Math.cos(a) * Math.cos(b)]};
      best = best || camera;
      view.setCamera(camera);
      if (place.kind !== 'through' && view.project(lifted).hidden) return false;
      best = camera;
      return true;
    });
    view.setCamera(best);
  }
  function go(place) {
    if (!place) return;
    playing = false;
    $('play').textContent = TEXT.play;
    chosen = place;
    stand(place.sample);
    if (view) look(place);
    ring();
    Array.prototype.forEach.call($('places').children, function (li) { if (li.place === place) li.scrollIntoView({block: 'nearest'}); });
  }
  function beside(way) {
    var order = listed().sort(function (a, b) { return a.sample - b.sample || b.depth - a.depth; });
    if (!order.length) return;
    var at = order.indexOf(chosen);
    if (at < 0) {
      var next = order.filter(function (p) { return way > 0 ? p.sample > sample : p.sample < sample; });
      go(next.length ? next[way > 0 ? 0 : next.length - 1] : order[way > 0 ? 0 : order.length - 1]);
    } else go(order[(at + way + order.length) % order.length]);
  }
  function element(tag, text, className) { var e = document.createElement(tag); if (text) e.textContent = text; if (className) e.className = className; return e; }
  function motionName(p) { return motions[byName['m ' + p.motion]].name; }
  function list() {
    var all = $('places');
    all.textContent = '';
    listed().forEach(function (p) {
      var li = element('li'), button = element('button', '', 'go'), head = element('b'), verdict = element('div', '', 'verdict');
      li.place = p;
      button.type = 'button';
      head.appendChild(element('span', p.mesh + (p.joint ? ' / ' + short(p.joint) + TEXT.at : '')));
      head.appendChild(element('span', depthOf(p)));
      button.appendChild(head);
      button.appendChild(element('small', [motionName(p) + ' ' + p.time.toFixed(2) + TEXT.seconds, TEXT[p.kind], TEXT.times(p.times)].join(JA ? '・' : ' · ')));
      button.addEventListener('click', function () { go(p); });
      ['fix', 'fine'].forEach(function (kind) {
        var b = element('button', TEXT[kind]);
        b.type = 'button';
        b.setAttribute('aria-pressed', String(p.verdict === kind));
        b.addEventListener('click', function () {
          p.verdict = p.verdict === kind ? null : kind;
          Array.prototype.forEach.call(verdict.children, function (c, i) { c.setAttribute('aria-pressed', String(p.verdict === ['fix', 'fine'][i])); });
          touched();
        });
        verdict.appendChild(b);
      });
      li.appendChild(button); li.appendChild(verdict);
      all.appendChild(li);
    });
    var none = !listed().length;
    $('toWorst').disabled = $('before').disabled = $('after').disabled = none;
    count(); say();
  }
  function judged(kind) { return places.filter(function (p) { return p.verdict === kind; }); }
  function count() {
    var f = judged('fix').length, o = judged('fine').length;
    $('count').textContent = TEXT.count(f, o, places.length - f - o, notes.length) + (unsaved ? TEXT.unsaved : '');
    $('give').disabled = $('save').disabled = !(f + o + notes.length);
    $('tabPlaces').textContent = TEXT.places + ' ' + (places.length + data.more_places);
    $('tabNotes').textContent = TEXT.notes + ' ' + notes.length;
  }
  function sentence(p, i) {
    var rest = p.at_rest.map(function (v) { return v.toFixed(3); }).join(', ');
    return (i + 1) + '. ' + where(p) + ' / ' + p.motion + ' ' + p.time.toFixed(2) + ' s / ' + TEXT[p.kind] + ' ' + depthOf(p) + ' / ' + TEXT.rest + '(' + rest + ')';
  }
  $('give').addEventListener('click', function () {
    var f = judged('fix'), o = judged('fine'), rest = places.length - f.length - o.length;
    var lines = [TEXT.model + data.title + ' (sha256 ' + data.source.sha256 + ')'].concat(f.length ? [TEXT.askFix].concat(f.map(sentence)) : o.length ? [TEXT.askNone] : [], o.length ? [TEXT.askFine].concat(o.map(sentence)) : []);
    if (notes.length) lines = lines.concat([TEXT.askNotes], saved().notes.slice(-notes.length).map(function (n, i) {
      return (i + 1) + '. ' + n.text + ' / ' + parts[n.mark.part].name + ' / ' + n.moment.motion + ' ' + n.moment.time.toFixed(2) + ' s / ' + TEXT.rest + '(' + n.at.map(function (v) { return v.toFixed(3); }).join(', ') + ')';
    }));
    if (rest && f.length + o.length) lines.push(TEXT.askRest(rest));
    if (f.length + notes.length) lines.push(TEXT.askEnd);
    $('tellAsk').value = lines.join('\n');
    $('copy').textContent = TEXT.copy;
    $('tell').showModal();
  });
  $('close').addEventListener('click', function () { $('tell').close(); });
  $('copy').addEventListener('click', function () {
    $('tellAsk').select();
    var done = function () { $('copy').textContent = TEXT.copied; };
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText($('tellAsk').value).then(done, function () { if (document.execCommand('copy')) done(); });
    else if (document.execCommand('copy')) done();
  });
  $('toWorst').addEventListener('click', function () { go(listed()[0]); });
  $('before').addEventListener('click', function () { beside(-1); });
  $('after').addEventListener('click', function () { beside(1); });
  $('play').addEventListener('click', function () { play(!playing); });
  $('time').addEventListener('input', function () { var n = Number(this.value); playing = false; $('play').textContent = TEXT.play; choose(null); note = null; stand(n); });
  $('write').addEventListener('click', function () { if (playing) play(false); write(!noting); });
  $('cancel').addEventListener('click', discard);
  $('composer').addEventListener('submit', function (e) {
    e.preventDefault();
    var text = $('words').value.trim();
    if (!text || !draft) return;
    draft.text = text;
    draft.created = new Date().toISOString();
    // the place in the pose the note is about, also when the time was moved while writing
    stand(draft.sample);
    draft.at = spot(draft);
    notes.push(draft);
    choose(null);
    note = draft;
    discard(); write(false); touched(); listNotes(); pins();
  });
  $('tabPlaces').addEventListener('click', function () { open('places'); });
  $('tabNotes').addEventListener('click', function () { open('notes'); });
  $('save').addEventListener('click', function () {
    var link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(saved(), null, 1)], {type: 'application/json'}));
    link.download = 'motion-notes-' + data.source.sha256.slice(0, 8) + '.json';
    link.click();
    setTimeout(function () { URL.revokeObjectURL(link.href); }, 10000);
    unsaved = false;
    count();
    $('count').textContent = TEXT.saved;
  });
  $('read').addEventListener('click', function () { $('file').click(); });
  $('file').addEventListener('change', function () {
    var file = this.files[0];
    this.value = '';
    if (!file) return;
    file.text().then(function (text) {
      var n = take(text);
      list(); listNotes(); pins();
      $('count').textContent = TEXT.readOk(n);
    }).catch(function (e) { $('count').textContent = TEXT.readBad + e.message; });
  });
  window.addEventListener('beforeunload', function (e) { if (unsaved || (draft && $('words').value.trim())) e.preventDefault(); });
  document.addEventListener('keydown', function (e) {
    if (e.key !== ' ' || $('tell').open || /^(BUTTON|SELECT|TEXTAREA)$/.test(e.target.tagName) || e.target.type === 'checkbox') return;
    e.preventDefault();
    play(!playing);
  });

  // ---- start --------------------------------------------------------------------------------------------------
  document.title = data.title;
  $('title').textContent = data.title;
  $('worst').textContent = deepest ? millimetres(deepest) : TEXT.none;
  $('deepest').textContent = deepest ? millimetres(deepest) : '';
  $('deepest').parentNode.hidden = !deepest;
  $('time').max = times.length - 1;
  $('time').setAttribute('aria-label', TEXT.times_strip);
  $('play').textContent = TEXT.play;
  measure();
  $('state').textContent = places.length ? TEXT.state(places.length + data.more_places, line.filter(Boolean).length, times.length) : TEXT.clear;
  $('how').textContent = places.length ? TEXT.how + (data.more_places ? ' ' + TEXT.more(data.more_places) : '') : TEXT.clear;
  if (data.unjudged.length) { $('unjudged').hidden = false; $('unjudged').textContent = data.unjudged.map(function (u) { return TEXT.unjudged[u]; }).join(' '); }
  parts.forEach(function (p, i) {
    var label = element('label'), box = element('input'), swatch = element('i', '', 'swatch');
    box.type = 'checkbox'; box.checked = true;
    swatch.style.background = 'rgb(' + p.colour.join(',') + ')';
    box.addEventListener('change', function () {
      p.shown = box.checked;
      measure();
      if (chosen && !parts[chosen.garment + 1].shown) choose(null);
      if (playing) play(false);
      stand(sample, true);
      list();
    });
    label.appendChild(box); label.appendChild(swatch); label.appendChild(element('span', i ? p.name : TEXT.body));
    $('shown').appendChild(label);
  });
  var space = room();
  mix(times.length, times.length, 0);       // the last row is the pose at rest
  parts.forEach(function (p) { skin(p); p.rest = p.posed.slice(); });
  mix(0, 0, 0);
  parts.forEach(function (p) { skin(p); shade(p); });
  try {
    view = createView3D($('model'), {positions: spread('posed'), normals: spread('normals')}, {onDraw: ring, onPick: clicked});
    view.setRoom(space);
  } catch (e) { $('hint').textContent = TEXT.no3d; }
  open('places');
  stand(0);
  list();
  listNotes();
  new ResizeObserver(function () { if (!playing) chart(sample); }).observe($('chart'));
})();
