/* The review page as one file on any computer: what model_review.py answers on the PC of the server is answered here.

   model_review.offline_page puts the review, the model and the pictures into the file; review_page.js asks localReview
   instead of the server.  Changes live in this page until "Save JSON"; review_import takes that file back.  New notes are
   saved without id, so that they cannot be taken for a note somebody else added meanwhile. */
var localReview = (function () {
  'use strict';
  var given = document.getElementById('review-state');
  if (!given) return null;
  var state = JSON.parse(given.textContent), about = state.about, added = {}, mesh = null, near = null;
  var BY = 'person (file)', PALETTE = JSON.parse(document.getElementById('review-colors').textContent), copy = function (v) { return JSON.parse(JSON.stringify(v)); };
  delete state.about;
  function bytes() {
    var s = atob(document.getElementById('review-mesh').textContent.trim()), out = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out.buffer;
  }
  function read() {
    if (mesh) return mesh;
    var data = bytes(), size = new DataView(data).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, size))), at = 4 + size;
    var P = new Float32Array(data, at, head.points * 3), T = new Uint32Array(data, at += head.points * 12, head.triangles * 3);
    var F = new Uint32Array(data, at += head.triangles * 12, head.triangles), W = new Uint32Array(data, at + head.triangles * 4, head.points);
    var N = new Float64Array(3 * head.faces), C = new Float64Array(3 * head.faces), many = new Uint32Array(head.faces);
    for (var t = 0; t < head.triangles; t++) {
      var q = corners(P, T, t), n = cross(sub(q[1], q[0]), sub(q[2], q[0])), f = F[t];
      for (var k = 0; k < 3; k++) { N[3 * f + k] += n[k]; C[3 * f + k] += (q[0][k] + q[1][k] + q[2][k]) / 3; }
      many[f]++;
    }
    for (f = 0; f < head.faces; f++) {
      var l = Math.hypot(N[3 * f], N[3 * f + 1], N[3 * f + 2]) || 1;
      for (k = 0; k < 3; k++) { N[3 * f + k] /= l; C[3 * f + k] /= many[f] || 1; }
    }
    return (mesh = {P: P, T: T, F: F, W: W, N: N, C: C, faces: head.faces});
  }
  function corners(P, T, t) { return [0, 1, 2].map(function (c) { var v = 3 * T[3 * t + c]; return [P[v], P[v + 1], P[v + 2]]; }); }
  function sub(a, b) { return [a[0] - b[0], a[1] - b[1], a[2] - b[2]]; }
  function dot(a, b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }
  function cross(a, b) { return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; }
  function row(A, f) { return [A[3 * f], A[3 * f + 1], A[3 * f + 2]]; }

  /* The faces on the other side of every edge.  Lines inside a polygon belong to one face only. */
  function around() {
    if (near) return near;
    var m = read(), edges = new Map();
    near = [];
    for (var f = 0; f < m.faces; f++) near.push([]);
    for (var t = 0; t < m.F.length; t++) for (var c = 0; c < 3; c++) {
      var a = m.W[m.T[3 * t + c]], b = m.W[m.T[3 * t + (c + 1) % 3]], key = Math.min(a, b) * 8388608 + Math.max(a, b);   // a review has at most 400,000 points
      if (a === b) continue;
      if (!edges.has(key)) edges.set(key, []);
      if (edges.get(key).indexOf(m.F[t]) < 0) edges.get(key).push(m.F[t]);
    }
    edges.forEach(function (users) { if (users.length <= 8) users.forEach(function (f) { users.forEach(function (o) { if (o !== f) near[f].push(o); }); }); });
    return near;
  }
  function closest(p, q) {
    var a = q[0], ab = sub(q[1], a), ac = sub(q[2], a), n = cross(ab, ac), area = dot(n, n), ap = sub(p, a), best = null;
    if (area > 0) {
      var v = dot(cross(ap, ac), n) / area, w = dot(cross(ab, ap), n) / area;
      if (v >= 0 && w >= 0 && v + w <= 1) best = [0, 1, 2].map(function (k) { return a[k] + v * ab[k] + w * ac[k]; });
    }
    if (!best) [[0, 1], [1, 2], [2, 0]].forEach(function (e) {
      var d = sub(q[e[1]], q[e[0]]), s = Math.max(0, Math.min(1, dot(sub(p, q[e[0]]), d) / (dot(d, d) || 1))), r = [0, 1, 2].map(function (k) { return q[e[0]][k] + s * d[k]; });
      if (!best || dot(sub(r, p), sub(r, p)) < dot(sub(best, p), sub(best, p))) best = r;
    });
    return best;
  }
  function put(p) {
    var m = read(), best = Infinity, found = null;
    for (var t = 0; t < m.F.length; t++) {
      var at = closest(p, corners(m.P, m.T, t)), d = sub(at, p), far = dot(d, d);
      if (far < best) { best = far; found = {face: m.F[t], at: at}; }
    }
    return {face: found.face, at: found.at.map(short), normal: row(m.N, found.face).map(short)};
  }
  function short(v) { return Number(v.toFixed(6)); }
  function ranges(faces) {
    var out = [], last = null;
    Array.from(faces).sort(function (a, b) { return a - b; }).forEach(function (n) { if (last && last[0] + last[1] === n) last[1]++; else out.push(last = [n, 1]); });
    return out;
  }
  function members(list) {
    var out = new Set(), most = read().faces;
    if (!Array.isArray(list)) throw new Error('faces');
    list.forEach(function (r) { if (!(r[0] >= 0 && r[1] > 0 && r[0] + r[1] <= most)) throw new Error('faces'); for (var i = r[0]; i < r[0] + r[1]; i++) out.add(i); });
    return out;
  }
  function flood(face, passes) {
    var next = around(), seen = new Set([face]), todo = [face];
    while (todo.length) { var here = todo.pop(); next[here].forEach(function (n) { if (!seen.has(n) && passes(here, n)) { seen.add(n); todo.push(n); } }); }
    return seen;
  }
  function pick(where) {
    var m = read();
    if (where.faces) return members(where.faces);
    if (where.piece_at) return flood(put(where.piece_at).face, function () { return true; });
    var limit = Math.cos(where.angle * Math.PI / 180) - 1e-9;
    return flood(put(where.smooth_at).face, function (a, b) { return dot(row(m.N, a), row(m.N, b)) >= limit; });
  }

  // ---- parts: one label for every face, as in review_store.Work ------------------------------------------------
  function labelled(work) {
    var out = new Array(read().faces).fill(null);
    work.parts.forEach(function (p) { p.faces.forEach(function (r) { out.fill(p.key, r[0], r[0] + r[1]); }); });
    return out;
  }
  function settle(work, labels) {
    var faces = {};
    work.parts.forEach(function (p) { faces[p.key] = []; });
    labels.forEach(function (key, n) { if (key !== null && faces[key]) faces[key].push(n); });
    work.parts.forEach(function (p) { p.faces = ranges(faces[p.key]); });
  }
  /* Every face goes to the marker closest along the surface; crossing a fold costs more (review_mesh.spread). */
  function spread(seeds, free) {
    var m = read(), next = around(), out = new Map(), heap = [];
    var less = function (a, b) { return a[0] < b[0] || (a[0] === b[0] && (a[1] < b[1] || (a[1] === b[1] && a[2] < b[2]))); };
    function push(v) { var i = heap.push(v) - 1; while (i) { var up = (i - 1) >> 1; if (!less(heap[i], heap[up])) return; var h = heap[i]; heap[i] = heap[up]; heap[up] = h; i = up; } }
    function pop() {
      var top = heap[0], last = heap.pop(), i = 0;
      if (heap.length) {
        heap[0] = last;
        for (;;) {
          var c = 2 * i + 1;
          if (c >= heap.length) break;
          if (c + 1 < heap.length && less(heap[c + 1], heap[c])) c++;
          if (!less(heap[c], heap[i])) break;
          var h = heap[i]; heap[i] = heap[c]; heap[c] = h; i = c;
        }
      }
      return top;
    }
    seeds.forEach(function (s, i) { push([0, i, put(s.at).face, s.part]); });
    while (heap.length) {
      var v = pop(), face = v[2];
      if (out.has(face)) continue;
      out.set(face, v[3]);
      next[face].forEach(function (n) {
        if (out.has(n) || !free(n)) return;
        var step = sub(row(m.C, n), row(m.C, face)), own = row(m.N, face), bend = 1 - dot(own, row(m.N, n));
        push([v[0] + Math.sqrt(dot(step, step)) * (1 + (dot(step, own) > 0 ? 24 : 6) * bend) + 1e-12, v[1], n, v[3]]);
      });
    }
    return out;
  }
  function partOf(work, key) {
    var p = work.parts.find(function (p) { return p.key === key; });
    if (!p) throw new Error('part ' + key);
    return p;
  }
  function rightKey(work, key) {
    if (!/^(?!pl_)[A-Za-z_][A-Za-z0-9_]{0,31}$/.test(key) || work.parts.some(function (p) { return p.key === key; })) throw new Error('key: ' + key);
    return key;
  }
  var DO = {
    part_add: function (work, op) {
      var used = work.parts.map(function (p) { return p.key; }), key = op.key;
      if (work.parts.length >= 64) throw new Error('64 parts');
      if (key === undefined) {
        key = /^[\x00-\x7f]*$/.test(op.name) ? op.name.replace(/[^A-Za-z0-9_]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 28) : '';
        if (!/^(?!pl_)[A-Za-z_][A-Za-z0-9_]{0,31}$/.test(key)) key = 'part_1';
        for (var stem = key.replace(/_\d+$/, ''), n = 2; used.indexOf(key) >= 0; n++) key = stem + '_' + n;
      }
      rightKey(work, key);
      var colors = work.parts.map(function (p) { return p.color; });
      work.parts.push({key: key, name: op.name || key, color: op.color || PALETTE.find(function (c) { return colors.indexOf(c) < 0; }) || PALETTE[work.parts.length % PALETTE.length], faces: []});
      return {part: key};
    },
    part_edit: function (work, op) {
      var p = partOf(work, op.part);
      if (op.name) p.name = op.name;
      if (op.color) p.color = op.color;
      if (op.key && op.key !== p.key) p.key = rightKey(work, op.key);
      return {part: p.key};
    },
    part_delete: function (work, op) { work.parts.splice(work.parts.indexOf(partOf(work, op.part)), 1); return {part: op.part}; },
    assign: function (work, op) {
      var labels = labelled(work), faces = pick(op.where);
      if (op.part !== null) partOf(work, op.part);
      faces.forEach(function (n) { labels[n] = op.part; });
      settle(work, labels);
      return {part: op.part, faces: faces.size};
    },
    spread: function (work, op) {
      var labels = labelled(work), before = labels.slice();
      spread(op.seeds, function (n) { return op.overwrite || before[n] === null; }).forEach(function (key, n) { labels[n] = key; });
      settle(work, labels);
      return {};
    },
    note_add: function (work, op) {
      if (work.notes.length >= 300) throw new Error('300 notes');
      var id = work.notes.reduce(function (m, n) { return Math.max(m, n.id); }, 0) + 1, place, note = {id: id, kind: 'point', status: 'open', text: op.text.trim(), by: BY, created: new Date().toISOString(), position: 'ok', replies: []};
      if (op.path) { note.kind = 'line'; note.path = op.path.map(function (p) { return p.map(short); }); place = put(op.path[0]); }
      else if (op.where) { note.kind = 'area'; note.faces = ranges(pick(op.where)); place = middle(pick(op.where)); }
      else place = put(op.at);
      note.at = place.at; note.normal = place.normal; note.face = place.face;
      if (op.view) note.view = op.view;
      note.picture = op.picture || false;
      work.notes.push(note);
      work.added[id] = true;
      return {note: id};
    },
    note_edit: function (work, op) {
      var note = work.notes.find(function (n) { return n.id === op.note; });
      if (!note) throw new Error('note ' + op.note);
      if (op.text) note.text = op.text;
      if (op.at) { var place = put(op.at); note.kind = 'point'; note.at = place.at; note.normal = place.normal; note.face = place.face; note.position = 'ok'; }
      if (op.status) note.status = op.status;
      if (op.position) note.position = op.position;
      if (op.reply) note.replies.push({by: BY, created: new Date().toISOString(), text: op.reply.trim()});
      return {note: note.id, status: note.status};
    },
    note_delete: function (work, op) { work.notes = work.notes.filter(function (n) { return n.id !== op.note; }); return {note: op.note}; }
  };
  function middle(faces) {
    var m = read(), c = [0, 0, 0], best = Infinity, found = 0;
    faces.forEach(function (n) { for (var k = 0; k < 3; k++) c[k] += m.C[3 * n + k] / faces.size; });
    faces.forEach(function (n) { var d = sub(row(m.C, n), c), far = dot(d, d); if (far < best) { best = far; found = n; } });
    return {face: found, at: row(m.C, found).map(short), normal: row(m.N, found).map(short)};
  }
  function named(work) {
    var labels = labelled(work);
    work.notes.forEach(function (n) {
      if (n.face === undefined) n.face = put(n.at).face;
      var p = work.parts.find(function (p) { return p.key === labels[n.face]; });
      n.part_name = p ? p.name : null;
    });
  }
  function begin() { return {parts: copy(state.parts), notes: copy(state.notes), added: copy(added)}; }
  function finish(work) {
    named(work);
    state = Object.assign({}, state, {parts: work.parts, notes: work.notes, revision: state.revision + 1});
    added = work.added;
    api.unsaved = true;
    return copy(state);
  }

  // ---- the file -------------------------------------------------------------------------------------------------
  function file() {
    var room = 6000000, out = {format: state.format, about: about, review: state.review, revision: base, title: state.title, model: state.model, parts: state.parts, notes: state.notes.map(function (n) {
      var row = copy(n);
      ['face', 'part_name', 'picture'].forEach(function (k) { delete row[k]; });
      if (added[n.id]) {
        delete row.id;
        if (typeof n.picture === 'string' && (room -= n.picture.length) > 0) row.picture = n.picture;
      }
      return row;
    })};
    return {name: 'review-' + state.review.slice(0, 8) + '-notes.json', text: JSON.stringify(out, null, 1)};
  }
  function take(text) {
    var value = JSON.parse(text), work = begin(), report = {added: 0, changed: 0, missing_in_file_kept: 0, conflicts: []};
    if (!value || value.format !== state.format || !Array.isArray(value.notes) || !Array.isArray(value.parts)) throw new Error('needs a file of format ' + state.format);
    if (!value.model || value.model.sha256 !== state.model.sha256) throw new Error('the file is about another model');
    value.parts.forEach(function (row) {
      var p = work.parts.find(function (p) { return p.key === row.key; });
      if (!p) { DO.part_add(work, {key: String(row.key), name: String(row.name || row.key)}); p = partOf(work, row.key); report.added++; }
      else if (JSON.stringify([p.name, p.color, p.faces]) !== JSON.stringify([row.name, row.color, row.faces])) report.changed++;
      if (typeof row.name === 'string') p.name = row.name;
      if (/^#[0-9a-f]{6}$/i.test(row.color)) p.color = row.color;
      var labels = labelled(work), faces = members(row.faces || []);
      labels.forEach(function (key, n) { if (key === p.key && !faces.has(n)) labels[n] = null; });
      faces.forEach(function (n) { labels[n] = p.key; });
      settle(work, labels);
    });
    value.notes.forEach(function (row) {
      if (typeof row.text !== 'string' || !row.text.trim()) throw new Error('a note without text');
      var n = work.notes.find(function (n) { return row.id !== undefined ? n.id === row.id : n.text === row.text && n.created === row.created; });
      if (!n) {
        DO.note_add(work, {text: row.text, at: row.at, path: row.path, where: row.faces && {faces: row.faces}, view: row.view, picture: typeof row.picture === 'string' && /^data:image\/(png|jpeg);base64,/.test(row.picture) ? row.picture : null});
        n = work.notes[work.notes.length - 1];
        if (row.by) n.by = String(row.by);
        if (row.created) n.created = String(row.created);
        report.added++;
      } else if (n.text !== row.text || n.status !== row.status || n.replies.length < (row.replies || []).length) report.changed++;
      n.text = row.text;
      if (['open', 'fixed', 'closed'].indexOf(row.status) >= 0) n.status = row.status;
      (row.replies || []).forEach(function (r) { if (!n.replies.some(function (o) { return o.text === r.text && o.by === r.by; })) n.replies.push({by: String(r.by), created: r.created || n.created, text: String(r.text)}); });
    });
    return {state: finish(work), report: report};
  }
  var base = state.revision;
  function answer(name, body) {
    if (name === 'state') { var work = begin(); named(work); state.notes = work.notes; return copy(state); }
    if (name === 'revision') return {revision: state.revision};
    if (name === 'mesh') return bytes();
    if (name === 'file') { api.unsaved = false; return file(); }
    if (name === 'import') return take(body.text);
    var next = begin(), results = body.ops.map(function (op) { return Object.assign(DO[op.op](next, op), {op: op.op}); });
    return {state: finish(next), results: results};
  }
  var api = {unsaved: false, ask: function (name, body) { return new Promise(function (done, failed) { try { done(answer(name, body)); } catch (e) { failed({message: e.message}); } }); }};
  return api;
}());
