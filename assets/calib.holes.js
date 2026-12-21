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
//   v.hole_spec = { <ann id>: { type, size, d_mm, depth_mm, from, slot, boss, fit, c: [x, y] } }
//                 (fit: slip | snug | press, a pin hole's only)
//   v.pins      = [ { a: <ann id>, b: <ann id>, mm, src } ]
// `c` is the hole's centre in the outline's own units, used to find the hole again when a
// re-trace gives it a new id. viewSpec (calib.part3d.js) turns both into the index-aligned
// hole_specs / pins lists the server takes (specsFor, pinsFor).
//
// window.CalibHoles = { TYPES, loadTable, table, ids, measure, nearest, specsFor, pinsFor,
//                       rekey, section, refresh, parseLen, AXES_UV, overlaps }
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
    ['trim', 'Trim clip / push-pin'],
    // The coupon's back row measures slip / snug / press fits; this is the hole that uses them.
    ['pin', 'Pin / peg (slides, pushes or presses in)']
  ];
  var TYPE_LABEL = {}; TYPES.forEach(function(t){ TYPE_LABEL[t[0]] = t[1]; });
  var SIZED = { clearance: 1, countersink: 1, counterbore: 1, insert: 1, nut: 1, pilot: 1, trim: 1, pin: 1 };
  var TYPED_D = { plain: 1, trim: 1, pin: 1 };         // a typed (calipers) diameter means something
  // Types whose size can be read off the traced hole. An insert, nut or pilot hole is not the
  // screw's size: a 9 mm hole (it clears an M8) "matched" the M5 insert, the biggest in the
  // table, at +2.58 mm. Those start on "Pick the screw size" and are cut as traced until then.
  var GUESS = { clearance: 1, countersink: 1, counterbore: 1, trim: 1, pin: 1 };
  // A pin's fit, as the fit coupon's back row measured it (fit_profile slip_mm / snug_mm / press_mm).
  var FITS = [['slip', 'Slip — slides in freely'], ['snug', 'Snug — pushes in by hand'], ['press', 'Press — pressed or tapped in']];
  var FIT_FIELD = { slip: 'slip_mm', snug: 'snug_mm', press: 'press_mm' };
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
  // The overlay is set to inches: imperial screws are then the ones to offer first.
  function inchJob(){
    var el = document.querySelector('.cal-view'), o = el && el.__overlay;
    return !!(o && o.opts && o.opts.units === 'in');
  }
  var METRIC_PREFER_MM = 1.0;   // holes_table.METRIC_PREFER_MM: a traced 8.41 mm hole is M8, not 5/16"
  function isMetric(size){ return /^M/.test(String(size || '')); }
  function nearest(type, d){
    var best = nearestIn(type, d, null);
    if(!best || !(type === 'clearance' || type === 'countersink' || type === 'counterbore')) return best;
    var inch = inchJob(), mine = nearestIn(type, d, function(r){ return isMetric(r.size) !== inch; });
    return mine && Math.abs(mine.diff) <= Math.abs(best.diff) + METRIC_PREFER_MM ? mine : best;
  }
  function nearestIn(type, d, keep){
    if(!(d > 0)) return null;
    var best = null;
    rows(type).forEach(function(row){
      if(keep && !keep(row)) return;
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
    // An insert, nut or pilot hole with no size yet is not sent: the server would pick the size
    // nearest the trace, which for these is a guess (see GUESS). It is cut as traced meanwhile.
    if(SIZED[s.type] && !GUESS[s.type] && !(typeof s.size === 'string' && s.size)) return null;
    var out = { type: s.type, size: (SIZED[s.type] && typeof s.size === 'string' && s.size) ? s.size : null,
                d_mm: TYPED_D[s.type] ? pos(s.d_mm, 'd_mm') : null, depth_mm: pos(s.depth_mm, 'depth_mm'),
                from: s.from === 'far' ? 'far' : 'near', slot: null,
                boss: s.boss === true ? true : s.boss === false ? false : null };
    if(s.slot && (s.slot.dir === 'u' || s.slot.dir === 'v') && pos(s.slot.travel_mm, 'travel')) out.slot = { dir: s.slot.dir, travel_mm: pos(s.slot.travel_mm, 'travel') };
    if(s.type === 'pin') out.fit = FIT_FIELD[s.fit] ? s.fit : 'snug';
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

  // ---- the "🔩 Holes (n)" section ---------------------------------------------------------
  // ctx = { role, v, src: 'view'|'pattern', featRole (the view its holes land on), name (as the
  //         server names it in warnings: 'Top view', 'hole pattern'), save(), preview(), info(),
  //         shape() (the preview's outline of featRole, for the small map), hollow() (a cover
  //         open underneath: inserts go in from its underside) }
  var CTL = 'min-height:40px;padding:4px 6px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;' +
            'font:13px Segoe UI,system-ui,sans-serif;max-width:100%;box-sizing:border-box;';
  var BTN = 'min-height:40px;padding:4px 10px;border-radius:8px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;' +
            'font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;';
  var HINT = 'font-size:11.5px;color:#7f9aa5;line-height:1.4;';
  var openState = {}, lastEdited = {}, sections = {}, logTimers = {}, pinDraft = {}, mapHi = {};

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

  // Which physical face "near" and "far" are, in words. "From: this face / far face" said
  // nothing about which face that is, and on a cover an insert almost always goes in from the
  // underside while the old default was the photo's face (the top).
  function faces(featRole){
    return featRole === 'top' ? { near: 'top', far: 'underside', nearLong: 'top (the face in the photo)', farLong: 'underside' }
                              : { near: 'photo face', far: 'far side', nearLong: 'the face in the photo', farLong: 'the far side' };
  }
  function fromWords(ctx, s){
    if(!s || !s.type || s.type === 'plain' || s.type === 'trim' || s.type === 'pin') return '';
    var fw = faces(ctx.featRole), far = s.from === 'far';
    // A nut trap is cut on the face opposite the one the screw goes in from (hole_features).
    if(s.type === 'nut') return 'nut trap on the ' + (far ? fw.near : fw.far);
    return 'from the ' + (far ? fw.far : fw.near);
  }

  // Where hole k is on its view, from the server's report (u along, v up, as the drawing below
  // shows it): "left end, upper — 60 mm from the left end, 40 mm from the upper edge". Four
  // rows of "⌀ 8.98 mm traced" never said which hole was which.
  function panelSize(info, role){
    var z = info && info.size_mm; if(!z) return null;
    return role === 'top' ? [z[0], z[1]] : role === 'side' ? [z[0], z[2]] : role === 'end' ? [z[1], z[2]] : null;
  }
  function whereText(ctx, k){
    var info = ctx.info(), f = feature(info, ctx.featRole, ctx.src, k), ps = panelSize(info, ctx.featRole);
    if(!f || !ps || !isFinite(f.u) || !isFinite(f.v)) return '';
    var ax = AXES_UV[ctx.featRole] || ['length', 'width'];
    var lr = f.u < ps[0] / 3 ? 'left' : f.u > 2 * ps[0] / 3 ? 'right' : 'middle';
    var ud = f.v > ps[1] * 0.6 ? 'upper' : f.v < ps[1] * 0.4 ? 'lower' : 'centre';
    var fromL = lr === 'right' ? 'from the right end' : 'from the left end', du = lr === 'right' ? ps[0] - f.u : f.u;
    var fromE = ud === 'lower' ? 'from the lower edge' : 'from the upper edge', dv = ud === 'lower' ? f.v : ps[1] - f.v;
    return (lr === 'middle' ? 'middle of the ' + ax[0] : lr + ' end') + ', ' + ud + ' — ' +
      f1(du) + ' mm ' + fromL + ', ' + f1(dv) + ' mm ' + fromE;
  }

  // What the server made of hole k: "M4 countersunk · cut ⌀ 4.7 mm · from the top · moved 0.3 mm".
  function resultText(ctx, k, id){
    var s = id != null ? (ctx.v.hole_spec || {})[id] : null;
    if(s && SIZED[s.type] && !GUESS[s.type] && !s.size) return 'pick the screw size — cut as traced until then';
    var f = feature(ctx.info(), ctx.featRole, ctx.src, k);
    if(!f) return '';
    var bits = [];
    if(f.type && f.label) bits.push(f.label + (f.suggested ? ' (size picked for you)' : ''));
    if(f.d_cut > 0 && f.type) bits.push('cut ⌀ ' + f2(f.d_cut) + ' mm');
    var fw = fromWords(ctx, s && s.type === f.type ? s : f);
    if(fw && f.type) bits.push(fw);
    if(f.boss) bits.push('with a boss');
    if(f.moved_mm >= 0.05) bits.push('moved ' + f1(f.moved_mm) + ' mm by the spacing');
    if(f.cut === false) bits.push('outside the part — not cut');
    return bits.join(' · ');
  }

  // The size nearest the trace, in plain words: "the traced hole is 2.6 mm bigger than this one".
  function diffWords(d, row, type){
    if(!(d > 0) || !row) return '';
    var c = [['hole', row.d]];
    if((type === 'countersink' || type === 'counterbore') && row.head_d > 0) c.push(['head', row.head_d]);
    var best = null;
    c.forEach(function(x){ if(!best || Math.abs(d - x[1]) < Math.abs(d - best[1])) best = x; });
    var diff = d - best[1], what = type === 'pin' ? 'this pin' : best[0] === 'head' ? 'this size\'s head (' + f1(best[1]) + ' mm)' : 'this size\'s hole (' + f1(best[1]) + ' mm)';
    if(Math.abs(diff) < 0.1) return 'the traced hole matches ' + what;
    return 'the traced hole is ' + f1(Math.abs(diff)) + ' mm ' + (diff > 0 ? 'bigger' : 'smaller') + ' than ' + what;
  }
  // "Traced hole is 8.4 mm (fits M8)": the biggest screw that passes through the trace. A metric
  // screw's thread is its M number, so 0.2 mm under the trace is enough to go through (8.4 mm is
  // ISO 273's fine clearance for M8). The old rule (clearance hole <= trace) called 8.41 mm a
  // 5/16" hole on a metric car part. Imperial sizes only when the job is in inches.
  function screwFor(d){
    if(!(d > 0)) return null;
    var best = null, inch = inchJob();
    rows('clearance').forEach(function(r){
      var m = String(r.size).match(/^M([\d.]+)$/);
      if(inch ? m : !m) return;
      var ok = m ? parseFloat(m[1]) <= d - 0.2 : r.d <= d + 0.2;
      if(ok && (!best || r.d > best.d)) best = r;
    });
    return best;
  }
  function sizeText(type, r){
    var name = type === 'pin' && /^[\d.]+$/.test(r.size) ? r.size + ' mm' : r.size;
    return name + ' · ⌀' + f1(r.d) + (r.head_d ? ' · head ' + f1(r.head_d) : '');
  }

  function holeRow(ctx, k, id, n){
    var v = ctx.v, store = v.hole_spec || {}, s = store[id] || null, info = ctx.info();
    var row = document.createElement('div');
    row.setAttribute('data-hole', String(k)); row.setAttribute('data-hole-id', id);
    row.style.cssText = 'border-top:1px solid #1d2a32;padding:6px 0 4px;' + (lastEdited[ctx.role] === id && n > 1 ? 'background:rgba(0,212,255,.04);' : '');
    // While a row is being edited its hole lights up on the small map above.
    row.addEventListener('focusin', function(){ if(mapHi[ctx.role] !== k){ mapHi[ctx.role] = k; drawMap(ctx.role); } });
    var d = measure(v, k, info, ctx.featRole, ctx.src);
    var head = document.createElement('div');
    head.style.cssText = 'font-size:12.5px;color:#cde;margin-bottom:4px;display:flex;flex-wrap:wrap;gap:2px 10px;align-items:baseline;';
    head.innerHTML = '<b style="display:inline-block;min-width:22px;text-align:center;border-radius:11px;background:#1b3440;color:#9fe6c2;">' +
      (ctx.src === 'pattern' ? 'P' : '') + (k + 1) + '</b>' +
      '<span data-meas="' + k + '">' + (d ? '⌀ ' + f2(d) + ' mm traced' : 'not a closed ring') + '</span>' +
      '<span data-where="' + k + '" style="color:#9fb2bb;font-size:12px;">' + esc(whereText(ctx, k)) + '</span>' +
      '<span data-result="' + k + '" style="color:#9fd3ff;font-size:12px;flex-basis:100%;">' + esc(resultText(ctx, k, id)) + '</span>';
    row.appendChild(head);
    var ctl = document.createElement('div'); ctl.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;align-items:flex-end;';
    row.appendChild(ctl);
    // The size and fit notes go on lines of their own under the boxes, not inside a box's
    // label: hanging under one box they pushed it up, so on a 1366 px screen 'Pin size' sat
    // above 'Type' and the boxes of a row did not line up.
    var notes = document.createElement('div'); notes.setAttribute('data-hole-notes', String(k));
    notes.style.cssText = 'display:flex;flex-direction:column;gap:2px;margin-top:3px;';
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
      // An insert goes in from a cover's underside (the top is the show face); everything else
      // starts on the photo's face as before. A nut keeps 'near': its trap is then underneath.
      var hollowTop = ctx.featRole === 'top' && typeof ctx.hollow === 'function' && ctx.hollow();
      var from = old.type ? (old.from || 'near') : (t === 'insert' && hollowTop ? 'far' : 'near');
      var ns = { type: t, size: null, d_mm: TYPED_D[t] ? (old.d_mm || null) : null, depth_mm: old.depth_mm || null,
                 from: from, slot: old.slot || null, boss: old.boss == null ? null : old.boss, c: centre(v, k) };
      if(t === 'pin') ns.fit = old.fit || 'snug';
      if(GUESS[t]){ var nb = nearest(t, d); if(nb) ns.size = nb.size; }
      store[id] = ns; v.hole_spec = store;
      commit(true);
    };
    if(!type){ row.appendChild(fmsg); return row; }
    row.appendChild(notes);
    // Size: the table's sizes for the type, short enough for a 390 px screen; how the trace
    // compares goes on a line of its own under it.
    if(SIZED[type]){
      var ph = !_table ? 'Loading sizes…' : GUESS[type] ? 'Pick a size' : 'Pick the screw size';
      var opts = [['', ph]];
      rows(type).forEach(function(r){ opts.push([r.size, sizeText(type, r)]); });
      if(s.size && !rows(type).some(function(r){ return r.size === s.size; })) opts.push([s.size, s.size]);
      var zSel = select(opts, s.size || '', { 'data-f': 'size', 'aria-label': 'Hole ' + (k + 1) + ' size' });
      zSel.style.width = '210px';
      zSel.onchange = function(){ s.size = zSel.value || null; commit(true); };
      var zl = labelled(type === 'pin' ? 'Pin size' : type === 'trim' ? 'Clip size' : 'Size', zSel);
      var cur = rows(type).filter(function(r){ return r.size === s.size; })[0];
      var note = document.createElement('span'); note.setAttribute('data-size-note', String(k)); note.style.cssText = HINT + 'max-width:240px;';
      if(GUESS[type]){
        // nearest() prefers the job's own system within 1 mm, so for a traced 8.67 mm hole it
        // offers M8 ⌀9.0 though 5/16" ⌀8.4 is nearer. Say so instead of calling M8 "nearest".
        var nb = nearest(type, d), any = nearestIn(type, d, null);
        var own = nb && any && nb.size !== any.size;
        var lead = nb && cur && nb.size === cur.size
          ? (own ? (inchJob() ? 'inch' : 'metric') + ' size closest to the traced ' : 'nearest to the traced ') + f2(d) + ' mm: ' : '';
        var also = own && cur && nb.size === cur.size ? ' (nearest of all: ' + any.size + ' ⌀' + f1(any.d) + ')' : '';
        note.textContent = d ? lead + (cur ? diffWords(d, cur, type) : '') + also : '';
      }else{
        var sc = screwFor(d);
        var made = cur && d && cur.d < d - 0.1 ? 'smaller' : cur && d && cur.d > d + 0.1 ? 'bigger' : '';
        note.textContent = d ? 'Traced hole is ' + f1(d) + ' mm' + (sc ? ' (fits ' + sc.size + ')' : '') +
          (cur && sc && cur.size !== sc.size ? '; you chose ' + cur.size + (made ? ' — the hole will be made ' + made : '') : '') : '';
      }
      if(note.textContent) notes.appendChild(note);
      ctl.appendChild(zl);
    }
    if(TYPED_D[type]){
      var dl = type === 'pin' ? 'Pin ⌀ from calipers (mm)' : '⌀ calipers (mm)';
      var dIn = numIn(s.d_mm, type === 'pin' ? 'from size' : d ? f2(d) : 'traced', { 'data-f': 'd_mm', 'aria-label': 'Hole ' + (k + 1) + ' ' + dl });
      dIn.onchange = function(){ var x = checked(dIn, 'd_mm', s.d_mm); if(x === false) return; s.d_mm = x; commit(false); };
      ctl.appendChild(labelled(dl, dIn));
    }
    if(type === 'pin') ctl.appendChild(fitField(ctx, k, s, commit, notes));
    // An insert is never cut through: the server stops it at the table's depth (the insert's
    // length and a little more), so the empty field says that instead of "through".
    var insRow = type === 'insert' ? rows('insert').filter(function(r){ return r.size === s.size; })[0] : null;
    var depPh = type === 'insert' ? (insRow && insRow.depth ? f1(insRow.depth) + ' blind' : 'blind') : 'through';
    var depIn = numIn(s.depth_mm, depPh, { 'data-f': 'depth_mm', 'aria-label': 'Hole ' + (k + 1) + ' depth (mm)' });
    depIn.onchange = function(){ var x = checked(depIn, 'depth_mm', s.depth_mm); if(x === false) return; s.depth_mm = x; commit(false); };
    ctl.appendChild(labelled('Depth (mm)', depIn));
    var ax = AXES_UV[ctx.featRole] || ['across', 'up'];
    // A slot lets a screw slide to line up; an insert or a pin has to sit exactly where it is.
    if(type !== 'insert' && type !== 'pin'){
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
      ctl.appendChild(labelled('Slot travel, total (mm)', trIn));
    }
    }
    // Starts on and Boss after Depth and Slot: short pairs that share a line on a 390 px phone
    // (the legend above the list says what each means).
    if(type !== 'plain' && type !== 'trim' && type !== 'pin'){
      var fw = faces(ctx.featRole);
      var frSel = select([['near', fw.nearLong], ['far', fw.farLong]], s.from || 'near',
                         { 'data-f': 'from', 'aria-label': 'Hole ' + (k + 1) + (type === 'nut' ? ' screw goes in from' : ' starts on') });
      frSel.onchange = function(){ s.from = frSel.value; commit(true); };
      ctl.appendChild(labelled(type === 'nut' ? 'Screw goes in from' : 'Starts on', frSel));
    }
    var bSel = select([['', 'auto'], ['on', 'yes'], ['off', 'no']], s.boss === true ? 'on' : s.boss === false ? 'off' : '',
                      { 'data-f': 'boss', 'aria-label': 'Hole ' + (k + 1) + ' boss: a thick ring of plastic round the hole' });
    bSel.onchange = function(){ s.boss = bSel.value === 'on' ? true : bSel.value === 'off' ? false : null; commit(false); };
    ctl.appendChild(labelled('Boss (ring round it)', bSel));
    row.appendChild(fmsg);
    return row;
  }

  // A pin hole's fit: the hole is the pin plus the printer's slip / snug / press offset. The
  // numbers are the active profile's, or the built-in Default's guess, and the row says which.
  function fitField(ctx, k, s, commit, notes){
    var F = window.CalibFit, fits = (F && F.pinFits) ? F.pinFits() : { slip_mm: 0.4, snug_mm: 0.2, press_mm: 0 };
    var measured = !!(F && F.measured && F.measured());
    var words = (_table && _table.fits && _table.fits.pin && _table.fits.pin.words) || {};
    var fit = FIT_FIELD[s.fit] ? s.fit : 'snug';
    var fSel = select(FITS, fit, { 'data-f': 'fit', 'aria-label': 'Hole ' + (k + 1) + ' pin fit' });
    var wrap = labelled('How it goes in', fSel);
    // No profile at all (no server): nothing to cut a fit with, so the choice is off.
    if(!F){ fSel.disabled = true; fSel.style.opacity = '0.5'; }
    fSel.onchange = function(){ s.fit = fSel.value; commit(true); };
    var h = document.createElement('span'); h.setAttribute('data-fit-note', String(k)); h.style.cssText = HINT + 'max-width:260px;';
    h.textContent = (words[fit] ? 'It ' + words[fit] + '. ' : '') + 'Hole = pin + ' + f2(fits[FIT_FIELD[fit]]) + ' mm.';
    (notes || wrap).appendChild(h);
    if(!measured){
      var m = document.createElement('span'); m.setAttribute('data-fit-default', String(k)); m.style.cssText = HINT + 'color:#e6c98a;max-width:260px;';
      m.textContent = 'Using the built-in Default fits (slip ' + f2(fits.slip_mm) + ', snug ' + f2(fits.snug_mm) + ', press ' +
        f2(fits.press_mm) + ' mm), not your printer\'s. ';
      if(F && typeof F.open === 'function'){
        var a = document.createElement('button'); a.type = 'button'; a.setAttribute('data-act', 'fit-setup');
        a.textContent = '🎯 Measure your printer';
        a.style.cssText = 'background:none;border:none;padding:10px 0;min-height:40px;color:#7fd8ef;text-decoration:underline;cursor:pointer;font:600 12px Segoe UI,system-ui,sans-serif;';
        a.onclick = function(e){ e.preventDefault(); F.open('coupon'); };
        m.appendChild(a);
      }
      (notes || wrap).appendChild(m);
    }
    return wrap;
  }

  // The view's outline and its numbered holes, small, at the top of the section: the full
  // drawing is screens further down and, on a 900 mm part, its numbers cover the holes.
  function drawMap(role){
    var sct = sections[role]; if(!sct || !sct.el) return;
    var host = sct.el.querySelector('[data-holes-map]'); if(!host) return;
    var ctx = sct.ctx, info = ctx.info(), shp = typeof ctx.shape === 'function' ? ctx.shape() : null;
    var ps = panelSize(info, ctx.featRole);
    var fs = ((info && info.features) || []).filter(function(f){ return f.role === ctx.featRole && isFinite(f.u) && isFinite(f.v); });
    if(!ps || !fs.length){ host.innerHTML = ''; host.style.display = 'none'; return; }
    host.style.display = '';
    var W = Math.max(1, ps[0]), Hh = Math.max(1, ps[1]), pad = 0.04 * Math.max(W, Hh);
    var vb = [-pad, -pad, W + 2 * pad, Hh + 2 * pad];
    var px = 340 / vb[2], r0 = 5 / px, fsz = 11 / px;           // label sizes in screen px, whatever the part's size
    var out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + vb.map(function(x){ return x.toFixed(2); }).join(' ') +
      '" style="display:block;width:100%;max-height:150px;" preserveAspectRatio="xMidYMid meet">'];
    var polys = (shp && shp.result) || (shp && shp.outline ? [shp.outline] : []);
    if(polys.length){
      out.push('<path d="' + polys.map(function(poly){
        return (poly || []).map(function(q, i){ return (i ? 'L' : 'M') + q[0].toFixed(2) + ' ' + (Hh - q[1]).toFixed(2); }).join(' ') + ' Z';
      }).join(' ') + '" fill="#23353f" fill-rule="evenodd" stroke="#6e8c99" stroke-width="' + (1 / px).toFixed(3) + '"/>');
    }else{
      out.push('<rect x="0" y="0" width="' + W.toFixed(2) + '" height="' + Hh.toFixed(2) + '" fill="#23353f" stroke="#6e8c99" stroke-width="' + (1 / px).toFixed(3) + '"/>');
    }
    fs.forEach(function(f){
      var mine = f.src === ctx.src, hi = mine && mapHi[role] === f.i;
      var x = f.u, y = Hh - f.v, r = Math.max(r0 * 0.5, (Number(f.d_cut) || 0) / 2);
      var col = f.src === 'pattern' ? '#c39bff' : '#9fe6c2';
      out.push('<g data-map-hole="' + f.src + ':' + f.i + '"' + (hi ? ' data-hi="1"' : '') + ' opacity="' + (mine ? 1 : 0.45) + '">' +
        '<circle cx="' + x.toFixed(2) + '" cy="' + y.toFixed(2) + '" r="' + (hi ? Math.max(r, r0 * 1.6) : r).toFixed(2) + '" fill="' +
        (hi ? '#00d4ff' : '#0b1013') + '" stroke="' + (hi ? '#00d4ff' : col) + '" stroke-width="' + (1.4 / px).toFixed(3) + '"/>' +
        '<text x="' + (x + r + 2 / px).toFixed(2) + '" y="' + (y - r - 1 / px).toFixed(2) + '" fill="' + (hi ? '#00d4ff' : col) +
        '" font-size="' + fsz.toFixed(2) + '" font-weight="700" font-family="Segoe UI,system-ui,sans-serif">' +
        (f.src === 'pattern' ? 'P' : '') + (f.i + 1) + '</text></g>');
    });
    out.push('</svg>');
    host.innerHTML = out.join('');
  }

  // Hole spacing ------------------------------------------------------------------------------
  // The photo's distance between holes a and b, in mm: the server's (after the views' fits),
  // else the trace's.
  function photoDist(ctx, a, b){
    var info = ctx.info(), fa = feature(info, ctx.featRole, ctx.src, a), fb = feature(info, ctx.featRole, ctx.src, b);
    if(fa && fb && isFinite(fa.u) && isFinite(fb.u) && !(fa.moved_mm > 0.01) && !(fb.moved_mm > 0.01)) return Math.hypot(fa.u - fb.u, fa.v - fb.v);
    var ca = centre(ctx.v, a), cb = centre(ctx.v, b);
    return (ca && cb) ? Math.hypot(ca[0] - cb[0], ca[1] - cb[1]) * unitMM(ctx.v) : null;
  }
  // A typed spacing this far off the photo is more likely a typo than a measurement: 5000 for
  // a 780 mm pair moved the holes 2110 mm, off the part, and nothing was cut.
  function typo(mm, photo){ return photo > 0 && (Math.abs(mm - photo) > 20 || Math.abs(mm / photo - 1) > 0.15); }

  function pinBlock(ctx, keys){
    var v = ctx.v, info = ctx.info();
    var box = document.createElement('div'); box.setAttribute('data-pins', ctx.role);
    box.style.cssText = 'border-top:1px solid #1d2a32;padding:7px 0 2px;';
    var t = document.createElement('div'); t.textContent = '📏 Hole spacing';
    t.style.cssText = 'font-weight:600;font-size:12.5px;color:#cde;';
    box.appendChild(t);
    var hint = document.createElement('div');
    hint.style.cssText = HINT + 'margin:2px 0 4px;';
    hint.textContent = 'Type a centre-to-centre distance you measured: the holes move to match it.';
    box.appendChild(hint);
    var at = {}; keys.forEach(function(id, k){ at[id] = k; });
    var pre = ctx.src === 'pattern' ? 'P' : '';
    (v.pins || []).forEach(function(p, pi){
      var line = document.createElement('div'); line.setAttribute('data-pin', String(pi));
      line.style.cssText = 'display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center;font-size:12.5px;color:#cde;padding:2px 0;';
      var a = at[p.a], b = at[p.b], txt;
      if(a == null || b == null) txt = 'A hole of this distance is gone (' + f1(p.mm) + ' mm) — not used';
      else txt = 'Holes ' + pre + (a + 1) + ' ↔ ' + pre + (b + 1) + ' (' + (p.src || 'typed') + '):';
      var sp = document.createElement('span'); sp.textContent = txt; line.appendChild(sp);
      var res = document.createElement('span'); res.setAttribute('data-pin-after', String(pi));
      if(a != null && b != null){ res.setAttribute('data-a', String(a)); res.setAttribute('data-b', String(b)); res.setAttribute('data-mm', String(p.mm)); }
      var pr = pinResult(ctx, a, b, info, p.mm);
      res.style.cssText = 'color:' + (pr.bad ? '#f3c969' : '#9fd3ff') + ';';
      res.textContent = pr.text;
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
    mmIn.placeholder = 'mm'; mmIn.setAttribute('data-pin-f', 'mm'); mmIn.setAttribute('aria-label', 'Distance between the hole centres in mm');
    mmIn.style.cssText = CTL + 'width:120px;';
    var sSel = select(PIN_SRC, dr.src || 'calipers', { 'data-pin-f': 'src', 'aria-label': 'Measured with' });
    var asked = null;                                    // the typed value the typo question was answered for
    function photoNow(){ var a = +aSel.value, b = +bSel.value; return a === b ? null : photoDist(ctx, a, b); }
    // The placeholder is the pair's spacing on the photo now ("52.1 now"), so it is plain what
    // to measure and what the number will replace; a fixed "52.4" example never changed.
    function echoPhoto(){
      var ph = photoNow();
      phl.textContent = ph ? 'The photo shows ' + f1(ph) + ' mm between these holes.' : '';
      mmIn.placeholder = ph ? f1(ph) + ' now' : 'mm';
    }
    aSel.addEventListener('change', function(){ dr.a = aSel.value; asked = null; echoPhoto(); });
    bSel.addEventListener('change', function(){ dr.b = bSel.value; asked = null; echoPhoto(); });
    sSel.addEventListener('change', function(){ dr.src = sSel.value; });
    // Typed with a unit: shown back in mm, so "2.06 in" is seen to be 52.32 mm before Add.
    function echo(){
      var t = String(mmIn.value || '').trim(), mm = parseLen(t);
      msg.textContent = (mm > 0 && /[a-z"]\s*$/i.test(t) && !/mm\s*$/i.test(t)) ? '= ' + f2(mm) + ' mm' : '';
    }
    mmIn.addEventListener('input', function(){ dr.mm = mmIn.value; asked = null; echo(); });
    var go = document.createElement('button'); go.type = 'button'; go.textContent = 'Add'; go.setAttribute('data-pin-f', 'add');
    go.style.cssText = BTN;
    var msg = document.createElement('div'); msg.style.cssText = 'font-size:12px;color:#f0b9a6;flex-basis:100%;';
    var phl = document.createElement('div'); phl.setAttribute('data-pin-photo', ctx.role); phl.style.cssText = HINT + 'flex-basis:100%;';
    function addPin(force){
      var a = +aSel.value, b = +bSel.value, mm = parseLen(mmIn.value);
      if(a === b){ msg.textContent = 'Pick two different holes.'; return; }
      if(!(mm > 0)){ msg.textContent = 'Type the distance as a number, like 52.4, 5.24 cm or 2.06 in.'; return; }
      if(!inRange('pin', mm)){ msg.textContent = rangeMsg('pin'); return; }
      var ph = photoDist(ctx, a, b);
      if(!force && asked !== mm && typo(mm, ph)){
        // Asked before the holes move, in the same place as the number.
        msg.innerHTML = '';
        msg.setAttribute('data-pin-typo', '1');
        msg.appendChild(document.createTextNode('You typed ' + f1(mm) + ' mm; the photo shows ' + f1(ph) + ' mm between holes ' +
          pre + (a + 1) + ' and ' + pre + (b + 1) + '. A typo? '));
        var fix = document.createElement('button'); fix.type = 'button'; fix.textContent = 'Fix it'; fix.setAttribute('data-pin-f', 'fix');
        fix.style.cssText = BTN + 'margin:2px 6px 2px 0;';
        fix.onclick = function(){ msg.textContent = ''; msg.removeAttribute('data-pin-typo'); try{ mmIn.focus(); mmIn.select(); }catch(e){} };
        var use = document.createElement('button'); use.type = 'button'; use.textContent = 'Use ' + f1(mm) + ' mm'; use.setAttribute('data-pin-f', 'use');
        use.style.cssText = BTN;
        use.onclick = function(){ asked = mm; addPin(true); };
        msg.append(fix, use);
        return;
      }
      msg.removeAttribute('data-pin-typo');
      var ka = keys[a], kb = keys[b], src = sSel.value;
      v.pins = (v.pins || []).filter(function(p){ return !((p.a === ka && p.b === kb) || (p.a === kb && p.b === ka)); });
      if(v.pins.length >= MAX_PINS){ msg.textContent = 'That is the most distances one view can take.'; return; }
      v.pins.push({ a: ka, b: kb, mm: Math.round(mm * 1000) / 1000, src: src, ca: centre(v, a), cb: centre(v, b) });
      log('pin_set', { role: ctx.role, mm: Math.round(mm * 1000) / 1000, src: src, photo_mm: ph ? Math.round(ph * 10) / 10 : null, forced: !!force });
      dr.mm = '';
      // On to the next pair (1→2 then 2→3): typing the next spacing used to re-set the same pair.
      if(keys.length > 2){ dr.a = String(b); dr.b = String((b + 1) % keys.length); if(dr.b === dr.a) dr.b = String((b + 2) % keys.length); }
      ctx.save(); ctx.preview(); rerenderSection(ctx.role);
    }
    go.onclick = function(){ addPin(false); };
    mmIn.addEventListener('keydown', function(e){ if(e.key === 'Enter'){ e.preventDefault(); addPin(false); } });
    add.append(labelled('Hole', aSel), labelled('to hole', bSel), labelled('Distance (mm)', mmIn), labelled('Measured with', sSel), go, phl, msg);
    box.appendChild(add);
    echo(); echoPhoto();
    return box;
  }
  // One number for the photo and one for the result, and ⚠ (not ✓) with the reason on the
  // same line when a hole moved far or left the part: "Photo 779.6 mm → 780.0 mm (holes
  // moved 0.2 mm) ✓". Returns {text, bad}.
  function pinResult(ctx, a, b, info, mmTyped){
    if(a == null || b == null) return { text: '', bad: false };
    var ps = (info && info.pins) || [], pre = ctx.src === 'pattern' ? 'P' : '';
    for(var i = 0; i < ps.length; i++){
      var p = ps[i];
      if(p.role !== ctx.featRole || (p.src || 'view') !== ctx.src) continue;
      if(!((p.a === a && p.b === b) || (p.a === b && p.b === a))) continue;
      var fa = feature(info, ctx.featRole, ctx.src, a), fb = feature(info, ctx.featRole, ctx.src, b);
      var mv = Math.max(fa ? Number(fa.moved_mm) || 0 : 0, fb ? Number(fb.moved_mm) || 0 : 0);
      var off = [[fa, a], [fb, b]].filter(function(x){ return x[0] && x[0].cut === false; }).map(function(x){ return pre + (x[1] + 1); });
      var txt = 'photo ' + f1(p.before_mm) + ' mm → ' + f1(p.after_mm) + ' mm' + (mv >= 0.05 ? ' (holes moved ' + f1(mv) + ' mm)' : '');
      var want = mmTyped != null ? Number(mmTyped) : Number(p.mm);
      if(off.length) return { text: txt + ' ⚠ ' + (off.length > 1 ? 'holes ' + off.join(' and ') + ' are' : 'hole ' + off[0] + ' is') +
        ' now off the part, so ' + (off.length > 1 ? 'they are' : 'it is') + ' not cut — check the number', bad: true };
      if(mv > 2) return { text: txt + ' ⚠ a hole moved ' + f1(mv) + ' mm — check the number and the trace', bad: true };
      if(Math.abs(p.after_mm - want) > 0.3) return { text: txt + ' ⚠ ' + f1(want) + ' mm could not be met: the distances disagree', bad: true };
      return { text: txt + ' ✓', bad: false };
    }
    return { text: '', bad: false };
  }
  // The server's warnings about this view's holes ("The Top view's hole 2 …").
  function warnText(ctx){
    var ws = ((ctx.info() || {}).warnings || []).filter(function(w){ return String(w).indexOf('The ' + ctx.name + "'s") === 0; });
    var out = ws.map(function(w){ return '⚠️ ' + w; });
    if(ctx.src === 'pattern') overlaps(ctx.info()).forEach(function(o){ out.push('⚠️ ' + o.text); });
    return out.join('\n');
  }
  // Hole pattern holes that land on one of the target view's own holes. Both are cut, and the
  // pattern's (usually plain, ~10 mm) cut wipes out the view hole's insert or countersink at the
  // same spot, which nothing said. [{p: pattern hole index, h: view hole index, mm, text}]
  function overlaps(info){
    var fs = (info && info.features) || [], out = [];
    fs.forEach(function(pf){
      if(pf.src !== 'pattern' || !isFinite(pf.u)) return;
      var best = null;
      fs.forEach(function(vf){
        if(vf.src !== 'view' || vf.role !== pf.role || !isFinite(vf.u)) return;
        var dd = Math.hypot(pf.u - vf.u, pf.v - vf.v);
        var lim = Math.max(3, (Number(vf.d_cut) || 0) / 2, (Number(pf.d_cut) || 0) / 2);
        if(dd <= lim && (!best || dd < best.mm)) best = { p: pf.i, h: vf.i, mm: dd, pf: pf, vf: vf };
      });
      if(!best) return;
      var vt = best.vf.type ? best.vf.label : 'a traced hole', pt = best.pf.type ? best.pf.label : 'a plain ⌀ ' + f1(best.pf.d_cut) + ' mm hole';
      best.text = 'P' + (best.p + 1) + ' lands on the ' + (best.pf.role.charAt(0).toUpperCase() + best.pf.role.slice(1)) + '\'s hole ' + (best.h + 1) +
        ' (' + f1(best.mm) + ' mm apart): both are cut, so ' + pt + ' is cut over ' + vt + '. Give P' + (best.p + 1) +
        ' the same type, or switch one view\'s holes off.';
      out.push(best);
    });
    return out;
  }

  function section(ctx){
    var v = ctx.v, keys = ids(v), n = keys.length, role = ctx.role;
    if(!_table && !_loading) loadTable().then(function(t){ if(t) Object.keys(sections).forEach(rerenderSection); });
    var det = document.createElement('details'); det.id = 'cal-part-holes-' + role; det.setAttribute('data-holes-role', role);
    det.style.cssText = 'margin:-2px 0 8px 10px;padding:4px 9px;border:1px solid #1d2a32;border-radius:9px;font-size:12.5px;color:#9fb2bb;max-width:100%;box-sizing:border-box;';
    var typed = (specsFor(v) || []).filter(Boolean).length, np = (pinsFor(v) || []).length;
    var unset = v.no_holes ? 0 : Math.max(0, n - typed);
    // Open by itself while a hole has no type yet: that is the step that makes it fit.
    if(openState[role] || (openState[role] == null && unset > 0)) det.open = true;
    det.addEventListener('toggle', function(){ openState[role] = det.open; if(det.open) drawMap(role); });
    var sum = document.createElement('summary');
    sum.textContent = '🔩 Holes (' + n + ')' + (unset ? ' — ' + unset + ' not set' : '') + (typed ? ' · ' + typed + ' sized' : '') +
      (np ? ' · ' + np + ' spacing' + (np === 1 ? '' : 's') : '');
    sum.style.cssText = 'cursor:pointer;min-height:44px;line-height:44px;color:#cde;font-weight:600;';
    det.appendChild(sum);
    sections[role] = { el: det, ctx: ctx };
    if(!n){
      var none = document.createElement('div'); none.style.cssText = 'padding:4px 0 6px;';
      none.textContent = 'No holes traced inside this outline. On its photo, tap ⭕ Circle, then a hole\'s centre, then its edge.';
      det.appendChild(none);
      return det;
    }
    if(v.no_holes){
      var off = document.createElement('div'); off.style.cssText = 'padding:4px 0 6px;';
      off.textContent = 'Holes are switched off for this view (Cut its holes through).';
      det.appendChild(off);
      return det;
    }
    var map = document.createElement('div'); map.setAttribute('data-holes-map', role);
    map.style.cssText = 'margin:2px 0 4px;background:#0b1013;border:1px solid #1d2a32;border-radius:8px;padding:4px;display:none;';
    det.appendChild(map);
    // What the fields mean, once, on screen: the titles they had never show on a phone.
    var legend = document.createElement('div'); legend.setAttribute('data-holes-legend', role);
    legend.style.cssText = HINT + 'margin:0 0 4px;';
    legend.textContent = 'Starts on: the face the hole is drilled from. Boss: a thick ring of plastic round the hole, for screws ' +
      'and inserts (auto: on a hollow part). Slot: lets the screw slide, for holes measured to ±1–2 mm.';
    det.appendChild(legend);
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
        all.disabled = true; all.style.opacity = '0.45';
        var why = document.createElement('div'); why.style.cssText = HINT; why.textContent = 'Give one hole a type first.';
        det.appendChild(all); det.appendChild(why); all = null;
      }
      if(all) det.appendChild(all);
    }
    // A pattern hole on a view hole: copy that hole's type onto it (one tap) so the pattern's
    // plain cut no longer wipes out the insert or countersink there.
    if(ctx.src === 'pattern') det.appendChild(copyTypesButton(ctx, keys));
    det.appendChild(pinBlock(ctx, keys));
    var w = document.createElement('div'); w.setAttribute('data-holes-warn', role);
    w.style.cssText = 'white-space:pre-line;font-size:12px;color:#f3c969;padding:2px 0 4px;';
    w.textContent = warnText(ctx);
    det.appendChild(w);
    if(det.open) setTimeout(function(){ drawMap(role); }, 0);
    return det;
  }
  function copyTypesButton(ctx, keys){
    var b = document.createElement('button'); b.type = 'button'; b.setAttribute('data-act', 'pattern-copy-types');
    b.style.cssText = BTN + 'margin:6px 0 2px;display:none;';
    function update(){
      var ov = overlaps(ctx.info()).filter(function(o){ return o.vf.type; });
      b.style.display = ov.length ? '' : 'none';
      b.textContent = 'Give ' + ov.map(function(o){ return 'P' + (o.p + 1); }).join(', ') + ' the type of the hole ' + (ov.length === 1 ? 'it lands' : 'each lands') + ' on';
    }
    b.onclick = function(){
      var J = window.CalibJob, part = J && J.part ? J.part() : null;
      var host = part && part.views[ctx.featRole], hs = host ? (host.hole_spec || {}) : {}, hk = host ? ids(host) : [];
      var store = ctx.v.hole_spec || {};
      overlaps(ctx.info()).forEach(function(o){
        var src = hs[hk[o.h]]; if(!src || keys[o.p] == null) return;
        var c = JSON.parse(JSON.stringify(src)); c.c = centre(ctx.v, o.p);
        store[keys[o.p]] = c;
      });
      ctx.v.hole_spec = store;
      ctx.save(); ctx.preview(); logHoles(ctx); rerenderSection(ctx.role);
    };
    b._update = update;
    update();
    return b;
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
        var pr = (a == null || b == null) ? { text: '', bad: false } : pinResult(s.ctx, +a, +b, info, sp.getAttribute('data-mm'));
        sp.textContent = pr.text; sp.style.color = pr.bad ? '#f3c969' : '#9fd3ff';
      });
      s.el.querySelectorAll('[data-result]').forEach(function(sp){
        var row = sp.closest('[data-hole-id]');
        sp.textContent = resultText(s.ctx, +sp.getAttribute('data-result'), row ? row.getAttribute('data-hole-id') : null);
      });
      s.el.querySelectorAll('[data-where]').forEach(function(sp){ sp.textContent = whereText(s.ctx, +sp.getAttribute('data-where')); });
      s.el.querySelectorAll('[data-meas]').forEach(function(sp){
        var d = measure(s.ctx.v, +sp.getAttribute('data-meas'), info, s.ctx.featRole, s.ctx.src);
        if(d) sp.textContent = '⌀ ' + f2(d) + ' mm traced';
      });
      var cb = s.el.querySelector('[data-act="pattern-copy-types"]'); if(cb && cb._update) cb._update();
      var w = s.el.querySelector('[data-holes-warn]'); if(w) w.textContent = warnText(s.ctx);
      if(s.el.open) drawMap(role);
    });
  }

  window.CalibHoles = { TYPES: TYPES, AXES_UV: AXES_UV, loadTable: loadTable, table: function(){ return _table; },
                        ids: ids, measure: measure, ringMeasure: ringMeasure, nearest: nearest, specsFor: specsFor,
                        pinsFor: pinsFor, rekey: rekey, section: section, refresh: refresh, parseLen: parseLen,
                        overlaps: overlaps, _typo: typo, _pinResult: pinResult };
})();
