// CamScan — typed holes, hole spacing and the hole pattern, in 🧩 Build 3D part.
//
// Fit is where a custom part's time goes, and holes are most of fit: a traced hole is only a
// shape, while the part needs an M4 countersink, a heat-set insert, a slot with 3 mm of play,
// or a trim clip. Each traced hole of a view can be given a type and size here, and typed
// centre-to-centre distances ("pins", from calipers or a tape) move the traced centres onto
// the numbers on the server (hole_features.py).
//
// Everything is stored on the part's view object (CalibJob.part().views[role]), keyed by the
// hole's annotation id, so a hole keeps its size when the outline is traced again or the holes
// come back in another order:
//   v.hole_spec = { <ann id>: { type, size, d_mm, depth_mm, from, slot, boss, c: [x, y] } }
//   v.pins      = [ { a: <ann id>, b: <ann id>, mm, src } ]
// `c` is the hole's centre in the outline's own units, used to find the hole again when a
// re-trace gives it a new id. viewSpec (calib.part3d.js) turns both into the index-aligned
// hole_specs / pins lists the server takes (specsFor, pinsFor).
//
// window.CalibHoles = { TYPES, loadTable, table, ids, measure, nearest, specsFor, pinsFor,
//                       rekey, section, refresh, parseLen, AXES_UV }
(function(){
  'use strict';
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function apiUrl(path){
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path;
  }
  function log(kind, f){ try{ if(window.CalibLog) window.CalibLog.add(kind, f); }catch(e){} }

  // [type, what the dialog calls it]. '' = no spec: the hole is cut as traced, as it always was.
  var TYPES = [
    ['', 'As traced'],
    ['plain', 'Plain'],
    ['clearance', 'Screw clearance'],
    ['countersink', 'Countersunk'],
    ['counterbore', 'Counterbore'],
    ['insert', 'Heat-set insert'],
    ['nut', 'Nut trap'],
    ['pilot', 'Pilot for self-tapping screw'],
    ['trim', 'Trim clip / push-pin']
  ];
  var TYPE_LABEL = {}; TYPES.forEach(function(t){ TYPE_LABEL[t[0]] = t[1]; });
  var SIZED = { clearance: 1, countersink: 1, counterbore: 1, insert: 1, nut: 1, pilot: 1, trim: 1 };
  var TYPED_D = { plain: 1, trim: 1 };                 // a typed (calipers) diameter means something
  // A view's own axes (u across, v up), as part_builder's AXES: a slot runs along one of them.
  var AXES_UV = { top: ['length', 'width'], side: ['length', 'height'], end: ['width', 'height'] };
  var PIN_SRC = [['calipers', 'Calipers'], ['tape', 'Tape'], ['typed', 'From a drawing']];
  var MAX_PINS = 64;
  var REKEY_MM = 2.0;                                  // a re-traced hole within this of the old centre is the same hole
  // The server's ranges (hole_features.D_RANGE, DEPTH_RANGE, TRAVEL_MAX_MM, PIN_RANGE): a value
  // outside them is refused here, in words, instead of failing every preview after it.
  var RANGE = { d_mm: [0.3, 100, 'A calipers ⌀'], depth_mm: [0.1, 1000, 'A depth'], travel: [0.1, 200, 'Slot travel'],
                pin: [0.1, 10000, 'A spacing'] };
  function inRange(key, x){ var r = RANGE[key]; return x != null && isFinite(x) && x >= r[0] && x <= r[1]; }
  function rangeMsg(key){ var r = RANGE[key]; return r[2] + ' must be between ' + r[0] + ' and ' + r[1] + ' mm.'; }

  // ---- the size table (GET /api/holes/table) -----------------------------------------------
  var _table = null, _loading = null;
  function loadTable(){
    if(_table) return Promise.resolve(_table);
    if(_loading) return _loading;
    _loading = fetch(apiUrl('api/holes/table')).then(function(r){ return r.json(); }).then(function(j){
      if(j && j.ok && j.types) _table = j;
      _loading = null;
      return _table;
    }, function(){ _loading = null; return null; });
    return _loading;
  }
  function rows(type){ return (_table && _table.types && _table.types[type]) || []; }

  // The size nearest a measured diameter, by the server's rule (holes_table.suggest): the hole,
  // or for a countersink / counterbore the head too, since a photo of the face shows the head.
  // Ties go to the size listed first (metric). {size, d, diff, match} or null.
  function nearest(type, d){
    if(!(d > 0)) return null;
    var best = null;
    rows(type).forEach(function(row){
      var c = [['hole', row.d]];
      if(type === 'countersink' || type === 'counterbore') c.push(['head', row.head_d]);
      c.forEach(function(x){
        if(!(x[1] > 0)) return;
        var diff = d - x[1];
        if(!best || Math.abs(diff) < Math.abs(best.diff) - 1e-9) best = { size: row.size, d: x[1], diff: diff, match: x[0] };
      });
    });
    return best;
  }

  // ---- holes of a view --------------------------------------------------------------------
  // Each hole's key: its annotation id, or its place for a view stored before ids were kept.
  function ids(v){
    var n = (v && Array.isArray(v.holes)) ? v.holes.length : 0, hid = (v && Array.isArray(v.hole_ids)) ? v.hole_ids : null;
    var out = [];
    for(var k = 0; k < n; k++) out.push(hid && hid.length === n && hid[k] != null ? String(hid[k]) : '#' + k);
    return out;
  }
  // A ring's area centroid and equal-area diameter, in its own units (hole_features.ring_measure).
  function ringMeasure(ring){
    if(!Array.isArray(ring) || ring.length < 3) return null;
    var a = 0, cx = 0, cy = 0;
    for(var i = 0; i < ring.length; i++){
      var p = ring[i], q = ring[(i + 1) % ring.length], cr = p[0] * q[1] - q[0] * p[1];
      a += cr; cx += (p[0] + q[0]) * cr; cy += (p[1] + q[1]) * cr;
    }
    a /= 2;
    if(Math.abs(a) < 1e-12) return null;
    return { c: [cx / (6 * a), cy / (6 * a)], d: 2 * Math.sqrt(Math.abs(a) / Math.PI) };
  }
  // mm per unit of the view's outline (and holes): the photo's scale times a Match factor.
  function unitMM(v){ var k = Number(v && v.scale) > 0 ? Number(v.scale) : 1; return (Number(v && v.mm_per_px) || 1) * k; }
  // The server's own report of hole k (info.features), when the last preview had one.
  function feature(info, role, src, k){
    var fs = (info && info.features) || [];
    for(var i = 0; i < fs.length; i++) if(fs[i].role === role && fs[i].src === src && fs[i].i === k) return fs[i];
    return null;
  }
  // Hole k's measured diameter in mm: the server's (after the views' fits) or the photo's.
  function measure(v, k, info, role, src){
    var f = feature(info, role, src, k);
    if(f && f.d_measured > 0) return Number(f.d_measured);
    var m = ringMeasure((v.holes || [])[k]);
    return m ? m.d * unitMM(v) : null;
  }
  function centre(v, k){ var m = ringMeasure((v.holes || [])[k]); return m ? m.c : null; }

  // A spec as the server takes it (hole_features.normalize_specs), every field checked here too.
  function clean(s){
    if(!s || !TYPE_LABEL[s.type] || !s.type) return null;
    // Out of the server's range (a job saved before the checks): left out, not sent.
    function pos(x, key){ x = Number(x); return (isFinite(x) && x > 0 && inRange(key, x)) ? x : null; }
    var out = { type: s.type, size: (SIZED[s.type] && typeof s.size === 'string' && s.size) ? s.size : null,
                d_mm: TYPED_D[s.type] ? pos(s.d_mm, 'd_mm') : null, depth_mm: pos(s.depth_mm, 'depth_mm'),
                from: s.from === 'far' ? 'far' : 'near', slot: null,
                boss: s.boss === true ? true : s.boss === false ? false : null };
    if(s.slot && (s.slot.dir === 'u' || s.slot.dir === 'v') && pos(s.slot.travel_mm, 'travel')) out.slot = { dir: s.slot.dir, travel_mm: pos(s.slot.travel_mm, 'travel') };
    return out;
  }
  // The index-aligned hole_specs list for the request, or null when no hole has a type.
  function specsFor(v){
    var store = (v && v.hole_spec) || {}, any = false;
    var out = ids(v).map(function(id){ var s = clean(store[id]); if(s) any = true; return s; });
    return any ? out : null;
  }
  // The pins as indices into the holes sent; a pin to a hole that is gone is left out.
  function pinsFor(v){
    var at = {}, out = [];
    ids(v).forEach(function(id, k){ at[id] = k; });
    ((v && v.pins) || []).forEach(function(p){
      var mm = Number(p && p.mm);
      if(!p || at[p.a] == null || at[p.b] == null || at[p.a] === at[p.b] || !inRange('pin', mm)) return;
      out.push({ a: at[p.a], b: at[p.b], mm: mm, src: p.src || 'typed' });
    });
    return out.length ? out.slice(0, MAX_PINS) : null;
  }
  // A hole traced again comes back with a new id, or (a re-trace with the same count) with an
  // old id handed out by position, or a deleted hole's id is given out again to a new hole.
  // So an id alone is not trusted: every size and every pin end carries the centre it was set
  // on (spec.c, pin.ca / pin.cb), and an entry whose hole is no longer at that centre is
  // taken off it and given to the hole that is, or dropped. "At that centre": within
  // REKEY_MM, or half the hole's own diameter for a hole nudged by hand (two holes that do not
  // overlap are always further apart than that). Returns true when anything moved.
  function rekey(v){
    if(!v || !v.hole_spec && !(v.pins && v.pins.length)) return false;
    var store = v.hole_spec || {}, now = ids(v), live = {}, changed = false;
    var base = REKEY_MM / unitMM(v), cen = {}, thr = {};
    now.forEach(function(id, k){
      live[id] = 1;
      var m = ringMeasure((v.holes || [])[k]);
      if(m){ cen[id] = m.c; thr[id] = Math.max(base, m.d / 2); }
    });
    function near(id, c){ return !!(cen[id] && Array.isArray(c) && Math.hypot(c[0] - cen[id][0], c[1] - cen[id][1]) <= thr[id]); }
    // The hole nearest c that `free` allows, or null.
    function nearestHole(c, free){
      var best = null, bd = Infinity;
      now.forEach(function(id){
        if(!cen[id] || !free(id)) return;
        var d = Math.hypot(c[0] - cen[id][0], c[1] - cen[id][1]);
        if(d <= thr[id] && d < bd){ bd = d; best = id; }
      });
      return best;
    }
    // 1. Sizes: an entry stays on its id only when that hole is still where it was set.
    var pool = [], moved = {};
    Object.keys(store).forEach(function(id){
      var e = store[id];
      if(!e || !Array.isArray(e.c)) return;              // a size from before centres were kept
      if(live[id] && near(id, e.c)){ e.c = cen[id].slice(); return; }
      if(live[id] && !cen[id]) return;                    // not a ring now: nothing to compare
      pool.push({ id: id, e: e }); delete store[id];
      if(live[id]) changed = true;
    });
    // Closest pairs first, so two swapped holes each get their own size back.
    var pairs = [];
    pool.forEach(function(o, oi){
      now.forEach(function(id){
        if(store[id] || !cen[id]) return;
        var d = Math.hypot(o.e.c[0] - cen[id][0], o.e.c[1] - cen[id][1]);
        if(d <= thr[id]) pairs.push({ oi: oi, id: id, d: d });
      });
    });
    pairs.sort(function(a, b){ return a.d - b.d; });
    var used = {};
    pairs.forEach(function(q){
      if(used[q.oi] || store[q.id]) return;
      var o = pool[q.oi]; used[q.oi] = 1;
      o.e.c = cen[q.id].slice(); store[q.id] = o.e;
      if(q.id !== o.id){ moved[o.id] = q.id; changed = true; }
    });
    // A size whose hole is gone is kept under its old id only while that id is free, so a
    // later re-trace can still claim it; a reused id never inherits it.
    pool.forEach(function(o, oi){
      if(used[oi]) return;
      if(!live[o.id]) store[o.id] = o.e;
      else changed = true;
    });
    // 2. Pins: each end by its own stored centre; the sizes' moves for pins without one.
    (v.pins || []).forEach(function(p){
      ['a', 'b'].forEach(function(e){
        var id = p[e], cc = p['c' + e];
        if(!Array.isArray(cc)){
          if(moved[id] != null){ p[e] = moved[id]; changed = true; }
          return;
        }
        if(live[id] && near(id, cc)){ p['c' + e] = cen[id].slice(); return; }
        if(live[id] && !cen[id]) return;
        var other = p[e === 'a' ? 'b' : 'a'];
        var best = nearestHole(cc, function(h){ return h !== other; });
        if(best != null){
          if(best !== id){ p[e] = best; changed = true; }
          p['c' + e] = cen[best].slice();
        }else if(live[id]){
          p[e] = 'gone:' + id; changed = true;             // its hole is not there: not used
        }
      });
    });
    // Old sizes of holes deleted for good are not kept for ever.
    var keys = Object.keys(store);
    if(keys.length > 128) keys.filter(function(id){ return !live[id]; }).slice(0, keys.length - 128).forEach(function(id){ delete store[id]; });
    v.hole_spec = store;
    return changed;
  }

  // "52.1", "52,1 mm", "5.2 cm", "2.05in" -> mm, as calib.check.js reads a typed size. A bare
  // number is millimetres, whatever the overlay's units: the field says "(mm)", and a value
  // typed with a unit is shown back in mm before it is added.
  function parseLen(txt){
    if(window.CalibCheck && typeof window.CalibCheck._parseLen === 'function'){
      return window.CalibCheck._parseLen(txt, { toMM: function(v){ return v; } });
    }
    var m = String(txt || '').trim().replace(',', '.').match(/^(-?\d*\.?\d+)\s*(mm|cm|in|"|inch|inches)?$/i);
    if(!m) return null;
    var v = parseFloat(m[1]); if(!(v > 0) || !isFinite(v)) return null;
    var u = (m[2] || '').toLowerCase();
    return u === 'cm' ? v * 10 : (u === 'in' || u === '"' || u === 'inch' || u === 'inches') ? v * 25.4 : v;
  }
  function f1(x){ return (Math.round(x * 10) / 10).toFixed(1); }
  function f2(x){ return (Math.round(x * 100) / 100).toFixed(2); }
  function signed(x){ return (x >= 0 ? '+' : '−') + f2(Math.abs(x)); }

  // ---- the "🔩 Holes (n)" section ---------------------------------------------------------
  // ctx = { role, v, src: 'view'|'pattern', featRole (the view its holes land on), name (as the
  //         server names it in warnings: 'Top view', 'hole pattern'), save(), preview(), info() }
  var CTL = 'min-height:40px;padding:4px 6px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;' +
            'font:13px Segoe UI,system-ui,sans-serif;max-width:100%;box-sizing:border-box;';
  var BTN = 'min-height:40px;padding:4px 10px;border-radius:8px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;' +
            'font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;';
  var openState = {}, lastEdited = {}, sections = {}, logTimers = {}, pinDraft = {};

  function select(opts, value, attrs){
    var el = document.createElement('select');
    opts.forEach(function(op){ var o = document.createElement('option'); o.value = op[0]; o.textContent = op[1]; el.appendChild(o); });
    el.value = value == null ? '' : String(value);
    el.style.cssText = CTL;
    Object.keys(attrs || {}).forEach(function(k){ el.setAttribute(k, attrs[k]); });
    return el;
  }
  function numIn(value, ph, attrs){
    var el = document.createElement('input'); el.type = 'number'; el.step = '0.1'; el.min = '0'; el.inputMode = 'decimal';
    el.value = (value == null || value === '') ? '' : String(value);
    el.placeholder = ph || '';
    el.style.cssText = CTL + 'width:86px;';
    Object.keys(attrs || {}).forEach(function(k){ el.setAttribute(k, attrs[k]); });
    return el;
  }
  function labelled(text, el){
    var w = document.createElement('label');
    w.style.cssText = 'display:flex;flex-direction:column;gap:2px;font-size:11.5px;color:#9fb2bb;min-width:0;max-width:100%;';
    w.appendChild(document.createTextNode(text)); w.appendChild(el);
    return w;
  }
  function pos(x){ x = parseFloat(x); return (isFinite(x) && x > 0) ? x : null; }

  function logHoles(ctx){
    var r = ctx.role;
    if(logTimers[r]) clearTimeout(logTimers[r]);
    logTimers[r] = setTimeout(function(){
      logTimers[r] = null;
      var s = specsFor(ctx.v) || [], types = {};
      s.forEach(function(x){ if(x) types[x.type] = (types[x.type] || 0) + 1; });
      log('holes_set', { role: r, n: (ctx.v.holes || []).length, types: types });
    }, 1200);
  }

  // What the server made of hole k: "cut 4.7 mm · M4 countersunk · moved 0.3 mm".
  function resultText(ctx, k){
    var f = feature(ctx.info(), ctx.featRole, ctx.src, k);
    if(!f) return '';
    var bits = [];
    if(f.type && f.label) bits.push(f.label + (f.suggested ? ' (size picked for you)' : ''));
    if(f.d_cut > 0 && f.type) bits.push('cut ⌀ ' + f2(f.d_cut) + ' mm');
    if(f.boss) bits.push('with a boss');
    if(f.moved_mm >= 0.05) bits.push('moved ' + f1(f.moved_mm) + ' mm by the spacing');
    if(f.cut === false) bits.push('outside the part — not cut');
    return bits.join(' · ');
  }

  function holeRow(ctx, k, id, n){
    var v = ctx.v, store = v.hole_spec || {}, s = store[id] || null, info = ctx.info();
    var row = document.createElement('div');
    row.setAttribute('data-hole', String(k)); row.setAttribute('data-hole-id', id);
    row.style.cssText = 'border-top:1px solid #1d2a32;padding:6px 0 4px;' + (lastEdited[ctx.role] === id && n > 1 ? 'background:rgba(0,212,255,.04);' : '');
    var d = measure(v, k, info, ctx.featRole, ctx.src);
    var head = document.createElement('div');
    head.style.cssText = 'font-size:12.5px;color:#cde;margin-bottom:4px;display:flex;flex-wrap:wrap;gap:4px 10px;align-items:baseline;';
    head.innerHTML = '<b style="display:inline-block;min-width:22px;text-align:center;border-radius:11px;background:#1b3440;color:#9fe6c2;">' +
      (ctx.src === 'pattern' ? 'P' : '') + (k + 1) + '</b>' +
      '<span data-meas="' + k + '">' + (d ? '⌀ ' + f2(d) + ' mm traced' : 'not a closed ring') + '</span>' +
      '<span data-result="' + k + '" style="color:#9fd3ff;font-size:12px;">' + esc(resultText(ctx, k)) + '</span>';
    row.appendChild(head);
    var ctl = document.createElement('div'); ctl.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:flex-end;';
    row.appendChild(ctl);
    var fmsg = document.createElement('div'); fmsg.setAttribute('data-hole-msg', String(k));
    fmsg.style.cssText = 'font-size:12px;color:#f0b9a6;';
    // A number field's value, or false (and a message, the field put back) when out of range.
    function checked(el, key, old){
      var x = pos(el.value);
      if(x != null && !inRange(key, x)){ fmsg.textContent = rangeMsg(key); el.value = old == null ? '' : String(old); return false; }
      fmsg.textContent = '';
      return x;
    }
    var type = (s && s.type) || '';
    var tSel = select(TYPES, type, { 'data-f': 'type', 'aria-label': 'Hole ' + (k + 1) + ' type' });
    ctl.appendChild(labelled('Type', tSel));
    function commit(rerender){
      lastEdited[ctx.role] = id;
      ctx.save(); ctx.preview(); logHoles(ctx);
      if(rerender) rerenderSection(ctx.role);
    }
    tSel.onchange = function(){
      var t = tSel.value;
      if(!t){ delete store[id]; v.hole_spec = store; commit(true); return; }
      var old = store[id] || {};
      var ns = { type: t, size: null, d_mm: TYPED_D[t] ? (old.d_mm || null) : null, depth_mm: old.depth_mm || null,
                 from: old.from || 'near', slot: old.slot || null, boss: old.boss == null ? null : old.boss, c: centre(v, k) };
      if(SIZED[t]){ var nb = nearest(t, d); if(nb) ns.size = nb.size; }
      store[id] = ns; v.hole_spec = store;
      commit(true);
    };
    if(!type) return row;
    // Size: the table's sizes for the type, nearest the traced hole first marked.
    if(SIZED[type]){
      var nb = nearest(type, d), opts = [['', _table ? 'Pick a size' : 'Loading sizes…']];
      rows(type).forEach(function(r){
        var txt = r.size + ' (⌀ ' + f2(r.d) + (r.head_d ? ', head ' + f2(r.head_d) : '') + ')';
        if(nb && nb.size === r.size) txt += ' · nearest, ' + signed(nb.diff) + ' mm' + (nb.match === 'head' ? ' on the head' : '');
        opts.push([r.size, txt]);
      });
      if(s.size && !rows(type).some(function(r){ return r.size === s.size; })) opts.push([s.size, s.size]);
      var zSel = select(opts, s.size || '', { 'data-f': 'size', 'aria-label': 'Hole ' + (k + 1) + ' size' });
      zSel.style.maxWidth = '260px';
      zSel.onchange = function(){ s.size = zSel.value || null; commit(true); };
      ctl.appendChild(labelled('Size', zSel));
    }
    if(TYPED_D[type]){
      var dIn = numIn(s.d_mm, d ? f2(d) : 'traced', { 'data-f': 'd_mm', 'aria-label': 'Hole ' + (k + 1) + ' diameter from calipers (mm)' });
      dIn.onchange = function(){ var x = checked(dIn, 'd_mm', s.d_mm); if(x === false) return; s.d_mm = x; commit(false); };
      ctl.appendChild(labelled('⌀ calipers (mm)', dIn));
    }
    var depIn = numIn(s.depth_mm, 'through', { 'data-f': 'depth_mm', 'aria-label': 'Hole ' + (k + 1) + ' depth (mm)' });
    depIn.onchange = function(){ var x = checked(depIn, 'depth_mm', s.depth_mm); if(x === false) return; s.depth_mm = x; commit(false); };
    ctl.appendChild(labelled('Depth (mm)', depIn));
    var frSel = select([['near', 'this face'], ['far', 'far face']], s.from || 'near', { 'data-f': 'from', 'aria-label': 'Hole ' + (k + 1) + ' starts from' });
    frSel.title = 'This face: the face the photo looked at';
    frSel.onchange = function(){ s.from = frSel.value; commit(false); };
    ctl.appendChild(labelled('From', frSel));
    var ax = AXES_UV[ctx.featRole] || ['across', 'up'];
    var slSel = select([['', 'no slot'], ['u', 'along the ' + ax[0]], ['v', 'along the ' + ax[1]]], s.slot ? s.slot.dir : '',
                       { 'data-f': 'slot', 'aria-label': 'Hole ' + (k + 1) + ' slot' });
    slSel.onchange = function(){
      if(!slSel.value) s.slot = null;
      else s.slot = { dir: slSel.value, travel_mm: (s.slot && s.slot.travel_mm) || 2 };
      commit(true);
    };
    ctl.appendChild(labelled('Slot', slSel));
    if(s.slot){
      var trIn = numIn(s.slot.travel_mm, '2', { 'data-f': 'travel', 'aria-label': 'Hole ' + (k + 1) + ' slot travel (mm)' });
      trIn.onchange = function(){ var t = checked(trIn, 'travel', s.slot.travel_mm); if(t === false) return; if(t) s.slot.travel_mm = t; else s.slot = null; commit(!t); };
      ctl.appendChild(labelled('Travel (mm)', trIn));
    }
    var bSel = select([['', 'auto'], ['on', 'on'], ['off', 'off']], s.boss === true ? 'on' : s.boss === false ? 'off' : '',
                      { 'data-f': 'boss', 'aria-label': 'Hole ' + (k + 1) + ' boss' });
    bSel.title = 'A thicker ring of plastic round the hole. Auto: on a hollow part, for screws, inserts and nut traps';
    bSel.onchange = function(){ s.boss = bSel.value === 'on' ? true : bSel.value === 'off' ? false : null; commit(false); };
    ctl.appendChild(labelled('Boss', bSel));
    row.appendChild(fmsg);
    return row;
  }

  function pinBlock(ctx, keys){
    var v = ctx.v, info = ctx.info();
    var box = document.createElement('div'); box.setAttribute('data-pins', ctx.role);
    box.style.cssText = 'border-top:1px solid #1d2a32;padding:7px 0 2px;';
    var t = document.createElement('div'); t.textContent = '📏 Hole spacing';
    t.style.cssText = 'font-weight:600;font-size:12.5px;color:#cde;';
    box.appendChild(t);
    var hint = document.createElement('div');
    hint.style.cssText = 'font-size:11.5px;color:#7f9aa5;margin:2px 0 4px;';
    hint.textContent = 'Type a centre-to-centre distance you measured: the holes move to match it.';
    box.appendChild(hint);
    var at = {}; keys.forEach(function(id, k){ at[id] = k; });
    var pre = ctx.src === 'pattern' ? 'P' : '';
    (v.pins || []).forEach(function(p, pi){
      var line = document.createElement('div'); line.setAttribute('data-pin', String(pi));
      line.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;font-size:12.5px;color:#cde;padding:2px 0;';
      var a = at[p.a], b = at[p.b], txt;
      if(a == null || b == null){
        txt = 'A hole of this distance is gone (' + f1(p.mm) + ' mm) — not used';
      }else{
        var ca = centre(v, a), cb = centre(v, b), traced = (ca && cb) ? Math.hypot(ca[0] - cb[0], ca[1] - cb[1]) * unitMM(v) : null;
        txt = 'Holes ' + pre + (a + 1) + ' ↔ ' + pre + (b + 1) + ': ' + f2(p.mm) + ' mm (' + (p.src || 'typed') + ')' +
              (traced ? ' · traced ' + f2(traced) + ' mm' : '');
      }
      var sp = document.createElement('span'); sp.textContent = txt; line.appendChild(sp);
      var res = document.createElement('span'); res.setAttribute('data-pin-after', String(pi));
      if(a != null && b != null){ res.setAttribute('data-a', String(a)); res.setAttribute('data-b', String(b)); }
      res.style.cssText = 'color:#9fd3ff;';
      res.textContent = pinResult(ctx, a, b, info);
      line.appendChild(res);
      var x = document.createElement('button'); x.type = 'button'; x.textContent = '✕';
      x.setAttribute('aria-label', 'Remove this distance'); x.style.cssText = BTN + 'min-width:40px;padding:2px 8px;';
      x.onclick = function(){ v.pins.splice(pi, 1); ctx.save(); ctx.preview(); rerenderSection(ctx.role); };
      line.appendChild(x);
      box.appendChild(line);
    });
    if(keys.length < 2){
      var few = document.createElement('div'); few.style.cssText = 'font-size:12px;color:#7f8f98;';
      few.textContent = 'Trace two holes or more to type a spacing.';
      box.appendChild(few);
      return box;
    }
    var add = document.createElement('div'); add.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:flex-end;margin-top:4px;';
    var holeOpts = keys.map(function(id, k){ return [String(k), pre + (k + 1)]; });
    // What is being typed survives the section being rebuilt (another hole changed meanwhile).
    var dr = pinDraft[ctx.role] || (pinDraft[ctx.role] = { a: '0', b: '1', mm: '', src: 'calipers' });
    if(+dr.a >= keys.length) dr.a = '0';
    if(+dr.b >= keys.length) dr.b = '1';
    var aSel = select(holeOpts, dr.a, { 'data-pin-f': 'a', 'aria-label': 'First hole' });
    var bSel = select(holeOpts, dr.b, { 'data-pin-f': 'b', 'aria-label': 'Second hole' });
    var mmIn = document.createElement('input'); mmIn.type = 'text'; mmIn.inputMode = 'decimal'; mmIn.value = dr.mm || '';
    mmIn.placeholder = '52.4 or 2.06 in'; mmIn.setAttribute('data-pin-f', 'mm'); mmIn.setAttribute('aria-label', 'Distance between the hole centres in mm');
    mmIn.style.cssText = CTL + 'width:120px;';
    var sSel = select(PIN_SRC, dr.src || 'calipers', { 'data-pin-f': 'src', 'aria-label': 'Measured with' });
    aSel.addEventListener('change', function(){ dr.a = aSel.value; });
    bSel.addEventListener('change', function(){ dr.b = bSel.value; });
    sSel.addEventListener('change', function(){ dr.src = sSel.value; });
    // Typed with a unit: shown back in mm, so "2.06 in" is seen to be 52.32 mm before Add.
    function echo(){
      var t = String(mmIn.value || '').trim(), mm = parseLen(t);
      msg.textContent = (mm > 0 && /[a-z"]\s*$/i.test(t) && !/mm\s*$/i.test(t)) ? '= ' + f2(mm) + ' mm' : '';
    }
    mmIn.addEventListener('input', function(){ dr.mm = mmIn.value; echo(); });
    var go = document.createElement('button'); go.type = 'button'; go.textContent = 'Add'; go.setAttribute('data-pin-f', 'add');
    go.style.cssText = BTN;
    var msg = document.createElement('div'); msg.style.cssText = 'font-size:12px;color:#f0b9a6;flex-basis:100%;';
    function addPin(){
      var a = +aSel.value, b = +bSel.value, mm = parseLen(mmIn.value);
      if(a === b){ msg.textContent = 'Pick two different holes.'; return; }
      if(!(mm > 0)){ msg.textContent = 'Type the distance as a number, like 52.4, 5.24 cm or 2.06 in.'; return; }
      if(!inRange('pin', mm)){ msg.textContent = rangeMsg('pin'); return; }
      var ka = keys[a], kb = keys[b], src = sSel.value;
      v.pins = (v.pins || []).filter(function(p){ return !((p.a === ka && p.b === kb) || (p.a === kb && p.b === ka)); });
      if(v.pins.length >= MAX_PINS){ msg.textContent = 'That is the most distances one view can take.'; return; }
      v.pins.push({ a: ka, b: kb, mm: Math.round(mm * 1000) / 1000, src: src, ca: centre(v, a), cb: centre(v, b) });
      log('pin_set', { role: ctx.role, mm: Math.round(mm * 1000) / 1000, src: src });
      dr.mm = '';
      ctx.save(); ctx.preview(); rerenderSection(ctx.role);
    }
    go.onclick = addPin;
    mmIn.addEventListener('keydown', function(e){ if(e.key === 'Enter'){ e.preventDefault(); addPin(); } });
    add.append(labelled('Hole', aSel), labelled('to hole', bSel), labelled('Distance (mm)', mmIn), labelled('Measured with', sSel), go, msg);
    box.appendChild(add);
    echo();
    return box;
  }
  function pinResult(ctx, a, b, info){
    if(a == null || b == null) return '';
    var ps = (info && info.pins) || [];
    for(var i = 0; i < ps.length; i++){
      var p = ps[i];
      if(p.role !== ctx.featRole || (p.src || 'view') !== ctx.src) continue;
      if((p.a === a && p.b === b) || (p.a === b && p.b === a)){
        return '→ before ' + f2(p.before_mm) + ', after ' + f2(p.after_mm) + ' mm' + (Math.abs(p.after_mm - p.mm) > 0.3 ? ' ⚠' : ' ✓');
      }
    }
    return '';
  }
  // The server's warnings about this view's holes ("The Top view's hole 2 …").
  function warnText(ctx){
    var ws = ((ctx.info() || {}).warnings || []).filter(function(w){ return String(w).indexOf('The ' + ctx.name + "'s") === 0; });
    return ws.map(function(w){ return '⚠️ ' + w; }).join('\n');
  }

  function section(ctx){
    var v = ctx.v, keys = ids(v), n = keys.length, role = ctx.role;
    if(!_table && !_loading) loadTable().then(function(t){ if(t) Object.keys(sections).forEach(rerenderSection); });
    var det = document.createElement('details'); det.id = 'cal-part-holes-' + role; det.setAttribute('data-holes-role', role);
    det.style.cssText = 'margin:-2px 0 8px 10px;padding:4px 9px;border:1px solid #1d2a32;border-radius:9px;font-size:12.5px;color:#9fb2bb;max-width:100%;box-sizing:border-box;';
    if(openState[role]) det.open = true;
    det.addEventListener('toggle', function(){ openState[role] = det.open; });
    var sum = document.createElement('summary');
    var typed = (specsFor(v) || []).filter(Boolean).length, np = (pinsFor(v) || []).length;
    sum.textContent = '🔩 Holes (' + n + ')' + (typed ? ' · ' + typed + ' sized' : '') + (np ? ' · ' + np + ' spacing' + (np === 1 ? '' : 's') : '');
    sum.style.cssText = 'cursor:pointer;min-height:36px;line-height:36px;color:#cde;font-weight:600;';
    det.appendChild(sum);
    sections[role] = { el: det, ctx: ctx };
    if(!n){
      var none = document.createElement('div'); none.style.cssText = 'padding:4px 0 6px;';
      none.textContent = 'No holes traced inside this outline. Trace them on its photo (circle tool, or trace them as outlines).';
      det.appendChild(none);
      return det;
    }
    if(v.no_holes){
      var off = document.createElement('div'); off.style.cssText = 'padding:4px 0 6px;';
      off.textContent = 'Holes are switched off for this view (Cut its holes through).';
      det.appendChild(off);
      return det;
    }
    keys.forEach(function(id, k){ det.appendChild(holeRow(ctx, k, id, n)); });
    // Apply one hole's settings to every hole: four M4 countersinks are set once.
    if(n > 1){
      var store = v.hole_spec || {}, srcId = (lastEdited[role] && store[lastEdited[role]] && keys.indexOf(lastEdited[role]) >= 0) ? lastEdited[role]
        : keys.filter(function(id){ return store[id]; })[0];
      var all = document.createElement('button'); all.type = 'button'; all.setAttribute('data-act', 'holes-all');
      all.style.cssText = BTN + 'margin:6px 0 2px;';
      if(srcId){
        var kk = keys.indexOf(srcId);
        all.textContent = 'Apply to all holes in this view (as hole ' + (ctx.src === 'pattern' ? 'P' : '') + (kk + 1) + ')';
        all.onclick = function(){
          var base = store[srcId];
          keys.forEach(function(id, k){
            if(id === srcId) return;
            var c = JSON.parse(JSON.stringify(base)); c.c = centre(v, k);
            store[id] = c;
          });
          v.hole_spec = store; lastEdited[role] = srcId;
          ctx.save(); ctx.preview(); logHoles(ctx); rerenderSection(role);
        };
      }else{
        all.textContent = 'Apply to all holes in this view';
        all.disabled = true; all.style.opacity = '0.45'; all.title = 'Give one hole a type first';
      }
      det.appendChild(all);
    }
    det.appendChild(pinBlock(ctx, keys));
    var w = document.createElement('div'); w.setAttribute('data-holes-warn', role);
    w.style.cssText = 'white-space:pre-line;font-size:12px;color:#f3c969;padding:2px 0 4px;';
    w.textContent = warnText(ctx);
    det.appendChild(w);
    return det;
  }
  function rerenderSection(role){
    var s = sections[role];
    if(!s || !s.el || !s.el.parentNode) return;
    var fresh = section(s.ctx);
    s.el.parentNode.replaceChild(fresh, s.el);
  }
  // A new preview: what the server made of each hole. Only the result text changes, so a
  // field being typed in is never rebuilt under the finger.
  function refresh(){
    Object.keys(sections).forEach(function(role){
      var s = sections[role];
      if(!s.el || !document.body.contains(s.el)){ delete sections[role]; return; }
      var info = s.ctx.info();
      s.el.querySelectorAll('[data-pin-after]').forEach(function(sp){
        var a = sp.getAttribute('data-a'), b = sp.getAttribute('data-b');
        sp.textContent = (a == null || b == null) ? '' : pinResult(s.ctx, +a, +b, info);
      });
      s.el.querySelectorAll('[data-result]').forEach(function(sp){ sp.textContent = resultText(s.ctx, +sp.getAttribute('data-result')); });
      s.el.querySelectorAll('[data-meas]').forEach(function(sp){
        var d = measure(s.ctx.v, +sp.getAttribute('data-meas'), info, s.ctx.featRole, s.ctx.src);
        if(d) sp.textContent = '⌀ ' + f2(d) + ' mm traced';
      });
      var w = s.el.querySelector('[data-holes-warn]'); if(w) w.textContent = warnText(s.ctx);
    });
  }

  window.CalibHoles = { TYPES: TYPES, AXES_UV: AXES_UV, loadTable: loadTable, table: function(){ return _table; },
                        ids: ids, measure: measure, ringMeasure: ringMeasure, nearest: nearest, specsFor: specsFor,
                        pinsFor: pinsFor, rekey: rekey, section: section, refresh: refresh, parseLen: parseLen };
})();
