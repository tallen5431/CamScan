// CamScan — ✂ Split a long part into pieces that fit the print bed, in 🧩 Build 3D part.
//
// The running-board step-pad cover is 700-900 mm long and the owner's bed is 256 mm: the part
// was cut in the slicer by eye and the pieces glued with nothing to line them up. The server
// (part_split.py) now plans the cuts away from holes and bosses, adds the joint (a glue-in tab
// inside a hollow cover, pin holes in a solid part, or a flat cut) and downloads the pieces as
// one ZIP. This module is the dialog's side of it, in plain words:
//
//   * a part that does not fit the bed says so, with "✂ Split to fit the bed" (one tap);
//   * with Split on: how many pieces, the joint and why, each cut as a number (mm from the
//     left end) with − / + nudges, Add / Remove a cut, Back to automatic; a cut that lands on
//     a hole names the hole and offers the clear places the server found;
//   * the pieces in alternating colours in the 3D view, the cut lines on the drawing;
//   * "⬇ Download pieces (ZIP)" as the main download while Split is on (STL / STEP / OBJ stay
//     the whole part).
//
// The settings live on the part (CalibJob.part().opts.split), so they are saved with the job
// and come back with Load job like every other Build setting:
//   opts.split = { enabled, auto, cuts: [{axis: 'x'|'y', at_mm}], joint: auto|splice|pins|none,
//                  pin: {kind: filament|steel|printed, d_mm} }
// A job file is untrusted, so everything read back goes through settings() first.
//
// window.CalibSplit = { settings, request, section, refresh, failed, mesh, faceRGB, svgCuts, bedLine,
//                       headChip, action, zipButton, PIN_KINDS }
(function(){
  'use strict';
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function log(kind, f){ try{ if(window.CalibLog) window.CalibLog.add(kind, f); }catch(e){} }
  function num(v){ var x = Number(v); return (v !== null && v !== '' && isFinite(x)) ? x : null; }
  function r1(x){ return Math.round(x * 10) / 10; }
  function fmt(x){ return String(r1(x)); }

  // The server's limits (part_split.normalize): more is a 400, so they are kept here too.
  var MAX_CUTS = 11, MIN_PIECE_MM = 30, NUDGE_MM = 5, MARGIN_MM = 3;
  var BED_LO = 50, BED_HI = 1000;
  var JOINTS = ['auto', 'splice', 'pins', 'none'];
  // [kind, label, lo, hi, default d]. Filament pins are the 1.75 mm the owner already has on
  // the spool; steel dowels and printed pins come in sizes.
  var PIN_KINDS = {
    filament: { label: '1.75 mm filament (cut from your spool)', lo: 1.75, hi: 1.75, d: 1.75 },
    steel: { label: 'Steel dowel pins', lo: 2, hi: 8, d: 3 },
    printed: { label: 'Printed pins (come in the ZIP)', lo: 3, hi: 10, d: 5 }
  };
  // The three joints as the owner would say them, with what each one is for.
  var JOINT_UI = [
    ['splice', 'Joining tab inside', 'A thin tab, printed separately, glued inside across each joint — for hollow covers.'],
    ['pins', 'Pins', 'Short pins in holes on both cut faces line the pieces up — for solid parts.'],
    ['none', 'None — glue flat', 'Plain cut faces, glued edge to edge. Weakest; nothing lines them up.']
  ];
  var JOINT_NAME = { splice: 'Joining tab inside', pins: 'Pins', none: 'None — glue flat' };

  // ---- settings -----------------------------------------------------------------------------
  // opts.split, cleaned: a loaded job file or an older one may carry anything.
  function settings(opts){
    var s = (opts && opts.split && typeof opts.split === 'object' && !Array.isArray(opts.split)) ? opts.split : {};
    var cuts = [];
    if(Array.isArray(s.cuts)){
      s.cuts.slice(0, MAX_CUTS).forEach(function(c){
        if(!c || typeof c !== 'object') return;
        var at = num(c.at_mm);
        if(at == null || Math.abs(at) > 100000) return;
        cuts.push({ axis: c.axis === 'y' ? 'y' : 'x', at_mm: r1(at) });
      });
    }
    var pin = (s.pin && typeof s.pin === 'object') ? s.pin : {};
    var kind = PIN_KINDS[pin.kind] ? pin.kind : 'filament', pk = PIN_KINDS[kind];
    var d = num(pin.d_mm);
    if(kind === 'filament' || d == null || d < pk.lo || d > pk.hi) d = pk.d;
    return { enabled: s.enabled === true, auto: s.auto !== false, cuts: cuts,
             joint: JOINTS.indexOf(s.joint) >= 0 ? s.joint : 'auto', pin: { kind: kind, d_mm: d } };
  }
  function store(st){
    var c = ctx && ctx.opts && ctx.opts(); if(!c) return;
    c.split = { enabled: !!st.enabled, auto: !!st.auto, cuts: st.cuts.map(function(k){ return { axis: k.axis, at_mm: k.at_mm }; }),
                joint: st.joint, pin: { kind: st.pin.kind, d_mm: st.pin.d_mm } };
  }

  // The printer's height and plastic, from 🎯 Printer fit where a profile has them. The height
  // only refuses a piece taller than the printer; 250 mm is what common printers reach.
  function printer(){
    var F = window.CalibFit, a = null;
    try{ a = F && typeof F.active === 'function' ? F.active() : null; }catch(e){ a = null; }
    var z = a && Array.isArray(a.bed_mm) ? num(a.bed_mm[2]) : null;
    return { z: (z != null && z >= BED_LO && z <= BED_HI) ? z : 250, material: (a && typeof a.material === 'string') ? a.material.slice(0, 40) : '' };
  }
  function clampBed(x){ x = num(x); return x == null ? 256 : Math.min(BED_HI, Math.max(BED_LO, x)); }

  // body.split for /api/export/part. Sent on every preview, Split on or off: the server's
  // info.split_plan then says how many pieces the part needs on this bed, by the same rule
  // the ZIP is cut with (the dialog's own estimate ignored holes and the bed margin).
  function request(opts, bed){
    var st = settings(opts), pr = printer();
    var out = { enabled: st.enabled, auto: st.auto, joint: st.joint,
                bed_mm: [clampBed(bed && bed[0]), clampBed(bed && bed[1]), pr.z] };
    if(!st.auto) out.cuts = st.cuts;
    out.pin = st.pin.kind === 'filament' ? { kind: 'filament' } : { kind: st.pin.kind, d_mm: st.pin.d_mm };
    if(pr.material) out.material = pr.material;
    return out;
  }

  // ---- words --------------------------------------------------------------------------------
  function bedName(b){
    return (Math.abs(b[0] - b[1]) < 0.5 ? Math.round(b[0]) + ' mm' : Math.round(b[0]) + ' × ' + Math.round(b[1]) + ' mm');
  }
  // The server's plan, only while it was made for the bed in the fields now: a bed typed since
  // has a new preview on its way, and until then the dialog's own estimate says it.
  // A download's info (X-CamScan-Info) carries no plan: the last preview's stands for it.
  function withPlan(info){
    if(info && info.split_plan) return info;
    var li = ctx && ctx.info ? ctx.info() : null;
    return (li && li.split_plan) ? li : info;
  }
  function planFor(info, bed){
    var sp = info && info.split_plan;
    if(!sp || !bed) return null;
    if(sp.ok === false) return sp;
    var u = sp.usable_mm;
    if(!Array.isArray(u) || Math.abs(u[0] - (clampBed(bed[0]) - 2 * MARGIN_MM)) > 0.6 ||
       Math.abs(u[1] - (clampBed(bed[1]) - 2 * MARGIN_MM)) > 0.6) return null;
    return sp;
  }
  // The bed line in the build's notes, from the server's plan: '' when it fits, null when there
  // is no plan for this bed (calib.part3d.js then uses its own estimate).
  function bedLine(info, bed){
    info = withPlan(info);
    var sp = planFor(info, bed); if(!sp) return null;
    var st = settings(ctx && ctx.opts ? ctx.opts() : null), si = info.split;
    if(st.enabled && si && si.ok && si.pieces && si.pieces.length > 1){
      return '✂ Cut into ' + si.pieces.length + ' pieces for your ' + bedName(bed) + ' bed — ⬇ Download pieces (ZIP) gets them.';
    }
    // Split is already on: "Split to fit cuts them for you" would read as if it were off.
    if(st.enabled && si && si.ok === false) return '⚠ ✂ Split is on, but these cuts cannot be made — see the Split section: ' + (si.error || '');
    if(sp.ok === false) return '⚠ ' + (sp.error || 'Too large for your bed.');
    if(!sp.needed) return '';
    var cuts = (sp.cuts || []).filter(function(c){ return c.axis === 'x'; }).map(function(c){ return fmt(c.at_mm); });
    return '⚠ Larger than your ' + bedName(bed) + ' bed — needs ' + sp.pieces_n + ' pieces' +
      (cuts.length ? ' (cuts at ' + cuts.join(' / ') + ' mm)' : '') + '. ✂ Split to fit the bed cuts them for you, joints and all.';
  }
  // A few words after the Part line in the always-visible footer, so a phone user sees it
  // without scrolling: a button that turns Split on, or the piece count once it is.
  function headChip(info, bed){
    info = withPlan(info);
    var sp = planFor(info, bed); if(!sp) return '';
    var st = settings(ctx && ctx.opts ? ctx.opts() : null), si = info.split;
    if(st.enabled && si && si.ok && si.pieces) return '✂ ' + si.pieces.length + ' piece' + (si.pieces.length === 1 ? '' : 's');
    if(st.enabled || !sp.needed || sp.ok === false) return '';
    return '<button type="button" data-split="on" style="min-height:40px;margin:2px 0;padding:4px 10px;border-radius:8px;' +
      'background:#3a2f12;color:#ffe2a0;border:1px solid #8a6a22;font:700 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;">' +
      '✂ Too big — split to fit</button>';
  }
  function jointWhy(si, info){
    var cuts = (si && si.cuts) || [], kinds = {};
    cuts.forEach(function(c){ kinds[c.joint || 'none'] = (kinds[c.joint || 'none'] || 0) + 1; });
    var ks = Object.keys(kinds);
    if(!ks.length) return '';
    var shell = info && (info.kind === 'shell' || info.wall_mm);
    function one(k){
      if(k === 'splice'){
        var sp = (cuts.filter(function(c){ return c.splice; })[0] || {}).splice || {};
        return 'Joining tab inside — ' + (shell ? 'hollow cover' : 'this part') + ': a glue-in tab inside each joint' +
          (sp.t_mm ? ' (' + fmt(sp.t_mm) + ' mm thick, ' + fmt(sp.len_mm) + ' mm long)' : '') + '.';
      }
      if(k === 'pins'){
        var pn = (si && si.pins) || {}, per = cuts.filter(function(c){ return c.joint === 'pins'; })[0];
        var n = per && per.pins ? per.pins.length : 0;
        var what = pn.kind === 'steel' ? fmt(pn.d_mm) + ' mm steel dowel' : pn.kind === 'printed' ? fmt(pn.d_mm) + ' mm printed pin' : '1.75 mm filament pin';
        return 'Pins — ' + (shell ? 'this part' : 'solid part') + ': ' + (n ? n + ' × ' : '') + what + (n === 1 ? '' : 's') +
          ' per cut line the pieces up' + (pn.depth_mm ? ' (holes ' + fmt(pn.depth_mm) + ' mm deep each side)' : '') + '.';
      }
      return 'None — the cut faces are glued flat.';
    }
    if(ks.length === 1) return one(ks[0]);
    return ks.map(function(k){ return kinds[k] + ' × ' + JOINT_NAME[k]; }).join(', ') + ' (some cuts had no room for the other kind).';
  }

  // ---- the section in the Build dialog ------------------------------------------------------
  // ctx = { opts(): the part's opts, save(), preview(), info(): the last build's info,
  //         bed(): [x, y], touch }
  var ctx = null, pending = false;
  var BTN = 'min-height:44px;min-width:44px;padding:6px 10px;border-radius:9px;background:#151a1f;color:#e8eef2;' +
            'border:1px solid #2f4a57;font:600 13px Segoe UI,system-ui,sans-serif;cursor:pointer;box-sizing:border-box;';
  var HINT = 'font-size:12px;color:#8fa6b0;line-height:1.4;';

  function section(c){
    ctx = c || ctx;
    var box = document.createElement('div'); box.id = 'cal-split';
    box.style.cssText = 'display:none;margin:10px 0 0;padding:10px;border-radius:10px;border:1px solid #22303a;' +
      'background:#0e1418;font-size:13px;color:#cfe0e7;line-height:1.45;max-width:100%;box-sizing:border-box;overflow-wrap:anywhere;';
    setTimeout(function(){ draw(ctx && ctx.info ? ctx.info() : null); }, 0);
    return box;
  }
  function changed(st, what, f){
    store(st);
    pending = true;
    if(ctx && ctx.save) ctx.save();
    if(ctx && ctx.preview) ctx.preview();
    log('split_ui', Object.assign({ what: what, enabled: st.enabled, auto: st.auto, n_cuts: st.cuts.length, joint: st.joint }, f || {}));
    draw(ctx && ctx.info ? ctx.info() : null);
  }
  // The cuts on screen: the owner's own once typed (with what the server said of each, where
  // it still matches), else the automatic plan's — the full build's, or the bare plan's.
  function shownCuts(st, si){
    var srv = (si && Array.isArray(si.cuts)) ? si.cuts : [];
    if(!st.auto){
      return st.cuts.map(function(c){
        var m = srv.filter(function(q){ return q.axis === c.axis && Math.abs(Number(q.at_mm) - c.at_mm) < 0.05; })[0];
        return { axis: c.axis, at_mm: c.at_mm, info: m };
      });
    }
    if(si && si.ok && srv.length){
      return srv.map(function(c){ return { axis: c.axis === 'y' ? 'y' : 'x', at_mm: r1(Number(c.at_mm)), info: c }; })
        .filter(function(c){ return isFinite(c.at_mm); });
    }
    // The automatic plan gave up (no cut misses the holes): the server's evenly spaced
    // starting cuts, so the owner has rows to move instead of a dead end.
    var sp = ctx && ctx.info && ctx.info() && ctx.info().split_plan;
    var tc = (si && si.ok === false && Array.isArray(si.try_cuts)) ? si.try_cuts : (sp && Array.isArray(sp.try_cuts) ? sp.try_cuts : null);
    if(tc && tc.length){
      return tc.map(function(c){ return { axis: c.axis === 'y' ? 'y' : 'x', at_mm: r1(Number(c.at_mm)) }; })
        .filter(function(c){ return isFinite(c.at_mm); });
    }
    return ((sp && sp.cuts) || []).map(function(c){ return { axis: c.axis === 'y' ? 'y' : 'x', at_mm: r1(Number(c.at_mm)) }; })
      .filter(function(c){ return isFinite(c.at_mm); });
  }
  function sortCuts(cuts){ return cuts.slice().sort(function(a, b){ return a.axis === b.axis ? a.at_mm - b.at_mm : (a.axis < b.axis ? -1 : 1); }); }
  function partLen(info, axis){
    var si = info && info.split, sp = info && info.split_plan;
    if(axis === 'y') return (si && si.width_mm) || (info && info.size_mm && info.size_mm[1]) || 0;
    return (si && si.axis_len_mm) || (sp && sp.axis_len_mm) || (info && info.size_mm && info.size_mm[0]) || 0;
  }
  // Typing, a nudge, Add or Remove: from then on the cuts are the owner's (auto off), starting
  // from the ones on screen so nothing jumps.
  function manual(st, info){
    var cuts = shownCuts(st, info && info.split).map(function(c){ return { axis: c.axis, at_mm: c.at_mm }; });
    st.auto = false; st.cuts = sortCuts(cuts);
    return st;
  }

  // After every preview (calib.part3d.js): the answer is in, so nothing is pending.
  var failMsg = '';
  function refresh(info){ pending = false; failMsg = ''; draw(info); }
  // A preview that failed or never ran (Tailscale dropped on the phone, no depth typed yet):
  // "Working out the pieces…" would otherwise stay up for good and contradict the status line.
  function failed(msg){
    pending = false;
    failMsg = msg || 'Could not reach the server — the pieces were not updated.';
    draw(ctx && ctx.info ? ctx.info() : null);
  }
  function draw(info){
    var box = document.getElementById('cal-split');
    zipState(info);
    if(!box || !ctx) return;
    var opts = ctx.opts ? ctx.opts() : null, st = settings(opts), bed = ctx.bed ? ctx.bed() : [256, 256];
    var sp = planFor(info, bed), si = info && info.split;
    box.innerHTML = '';
    // Split off and the part fits (or no plan from the server yet): nothing to say.
    if(!st.enabled && !(sp && (sp.needed || sp.ok === false))){ box.style.display = 'none'; return; }
    box.style.display = '';
    var hd = document.createElement('div'); hd.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:6px;';
    var t = document.createElement('div'); t.style.cssText = 'flex:1 1 200px;font-weight:700;font-size:14px;color:#e8eef2;';
    t.textContent = '✂ Split into pieces that fit the bed';
    hd.appendChild(t);
    box.appendChild(hd);

    if(!st.enabled){
      // The offer: plain words, the piece count, one tap.
      box.style.borderColor = '#5d4a22'; box.style.background = '#1f1a10';
      var say = document.createElement('div'); say.id = 'cal-split-offer'; say.style.cssText = 'color:#f0dca8;margin-bottom:8px;';
      var L = partLen(info, 'x');
      if(sp.ok === false){
        say.textContent = 'This part does not fit your ' + bedName(bed) + ' print bed. ' + (sp.error || '');
        box.appendChild(say);
        // Not a dead end: with starting cuts to move (no cut missed the holes), Split opens
        // with them as the owner's own cuts.
        if(Array.isArray(sp.try_cuts) && sp.try_cuts.length){
          var hb = document.createElement('button'); hb.type = 'button'; hb.id = 'cal-split-on';
          hb.textContent = '✂ Split — I’ll place the cuts';
          hb.style.cssText = BTN + 'width:100%;background:#00d4ff;color:#000;border:none;font-weight:700;font-size:14px;';
          hb.onclick = function(){
            var s2 = settings(ctx.opts()); s2.enabled = true; s2.auto = false;
            s2.cuts = sortCuts(sp.try_cuts.map(function(c){ return { axis: c.axis === 'y' ? 'y' : 'x', at_mm: r1(Number(c.at_mm)) }; }));
            changed(s2, 'on_manual');
          };
          box.appendChild(hb);
        }
        return;
      }
      say.textContent = 'This part is ' + (L ? Math.round(L) + ' mm long — ' : '') + 'too big for your ' + bedName(bed) + ' print bed. ' +
        'CamScan can cut it into ' + sp.pieces_n + ' pieces, each fits your bed, with a joint to glue them by.';
      box.appendChild(say);
      var on = document.createElement('button'); on.type = 'button'; on.id = 'cal-split-on';
      on.textContent = '✂ Split to fit the bed';
      on.style.cssText = BTN + 'width:100%;background:#00d4ff;color:#000;border:none;font-weight:700;font-size:14px;';
      on.onclick = function(){ action('on'); };
      box.appendChild(on);
      var h = document.createElement('div'); h.style.cssText = HINT + 'margin-top:6px;';
      h.textContent = 'You can move the cuts and choose the joint after. The normal STL / STEP stay the whole part.';
      box.appendChild(h);
      return;
    }

    box.style.borderColor = '#23414a'; box.style.background = '#0e1418';
    var off = document.createElement('button'); off.type = 'button'; off.id = 'cal-split-off';
    off.textContent = 'Turn off'; off.title = 'Stop splitting: no ZIP of pieces';
    off.style.cssText = BTN + 'min-height:40px;padding:4px 12px;font-size:12.5px;';
    off.onclick = function(){ action('off'); };
    hd.appendChild(off);

    // The result in one line: how many pieces, and do they fit.
    var sum = document.createElement('div'); sum.id = 'cal-split-summary'; sum.style.cssText = 'font-size:13.5px;margin-bottom:4px;';
    if(failMsg && !pending){
      sum.textContent = '⚠ ' + failMsg; sum.style.color = '#f0b9a6';
    }else if(!info && !pending){
      sum.textContent = 'The part itself cannot be built yet — see the message at the bottom.'; sum.style.color = '#f0b9a6';
    }else if(pending || !si){
      sum.textContent = 'Working out the pieces…'; sum.style.color = '#9fb2bb';
    }else if(si.ok === false){
      sum.style.color = '#f0b9a6';
      sum.textContent = '⚠ ' + (si.error || 'These cuts cannot be made.');
    }else{
      var ps = si.pieces || [], bad = ps.filter(function(p){ return !p.fits_bed; });
      if(ps.length <= 1){
        sum.textContent = 'It fits your ' + bedName(bed) + ' bed in one piece — nothing to cut.';
      }else if(!bad.length){
        sum.innerHTML = '<b>' + ps.length + ' pieces</b>, each fits your ' + esc(bedName(bed)) + ' bed.';
        sum.style.color = '#9fe6c2';
      }else{
        sum.style.color = '#f3c969';
        sum.innerHTML = '<b>' + ps.length + ' pieces</b> — ⚠ piece ' + bad.map(function(p){ return p.i; }).join(', ') +
          ' does not fit your ' + esc(bedName(bed)) + ' bed. Move a cut, add one, or go back to automatic.';
      }
    }
    box.appendChild(sum);
    // Where the server refused a cut through a hole: the clear places, one tap each.
    if(si && si.ok === false && Array.isArray(si.suggest_mm) && si.suggest_mm.length && !st.auto){
      var sg = document.createElement('div'); sg.id = 'cal-split-suggest'; sg.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 6px;';
      var mean = si.suggest_mm.reduce(function(a, b){ return a + b; }, 0) / si.suggest_mm.length;
      // The cut to move: the one the server refused (its axis and place), else the nearest of
      // that axis. By distance alone a lengthwise cut's suggestion moved a crosswise cut.
      var rf = (si.refused && typeof si.refused === 'object') ? si.refused : null;
      var rAxis = rf && (rf.axis === 'y' || rf.axis === 'x') ? rf.axis : null, rAt = rf ? num(rf.at_mm) : null;
      var which = -1, bestD = Infinity;
      st.cuts.forEach(function(c, k){
        if(rAxis && c.axis !== rAxis) return;
        var dd = Math.abs(c.at_mm - (rAt != null ? rAt : mean));
        if(dd < bestD){ bestD = dd; which = k; }
      });
      si.suggest_mm.forEach(function(mm){
        var b = document.createElement('button'); b.type = 'button'; b.setAttribute('data-suggest', String(mm));
        b.textContent = 'Move it to ' + fmt(mm) + ' mm';
        b.style.cssText = BTN + 'background:#10262e;color:#9fe6c2;border-color:#2b5560;';
        b.onclick = function(){
          if(which < 0) return;
          st.cuts[which].at_mm = r1(mm); st.cuts = sortCuts(st.cuts);
          changed(st, 'suggest', { at_mm: r1(mm) });
        };
        sg.appendChild(b);
      });
      box.appendChild(sg);
    }
    // The joint, and why that one.
    var why = si && si.ok ? jointWhy(si, info) : '';
    if(why){
      var jw = document.createElement('div'); jw.id = 'cal-split-why'; jw.style.cssText = 'margin:2px 0 8px;color:#cfe0e7;';
      jw.innerHTML = '<span style="color:#8fa6b0;">Joint:</span> ' + esc(why);
      box.appendChild(jw);
    }

    // The cuts: one row each, mm from the left end, − / + and ✕.
    var cuts = shownCuts(st, si);
    var cap = document.createElement('div'); cap.style.cssText = HINT + 'margin:6px 0 4px;';
    var anyY = cuts.some(function(c){ return c.axis === 'y'; });
    cap.textContent = 'Where to cut — mm from the left end of the part (as in the Top view)' +
      (anyY ? '; a lengthwise cut is mm from its lower edge' : '') + (st.auto ? '. Chosen for you, clear of the holes:' : ':');
    box.appendChild(cap);
    var list = document.createElement('div'); list.id = 'cal-split-cuts'; list.style.cssText = 'display:flex;flex-direction:column;gap:6px;';
    var nX = 0, nY = 0;
    cuts.forEach(function(c, k){
      var row = document.createElement('div'); row.className = 'cal-split-cut'; row.setAttribute('data-cut', String(k));
      row.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:5px;';
      var lab = document.createElement('span'); lab.style.cssText = 'min-width:44px;font-weight:600;font-size:13px;';
      lab.textContent = c.axis === 'y' ? 'Lengthwise cut ' + (++nY) : 'Cut ' + (++nX);
      // On a phone "Lengthwise cut 1" pushed the row's ✕ onto a line of its own.
      if(c.axis === 'y' && ctx.touch){ lab.title = lab.textContent; lab.textContent = 'Along ' + nY; }
      var minus = document.createElement('button'); minus.type = 'button'; minus.textContent = '−';
      minus.setAttribute('aria-label', lab.textContent + ': ' + NUDGE_MM + ' mm towards the ' + (c.axis === 'y' ? 'lower edge' : 'left end'));
      minus.setAttribute('data-nudge', '-1'); minus.style.cssText = BTN + 'font-size:18px;padding:0;';
      var inp = document.createElement('input'); inp.type = 'number'; inp.step = '1'; inp.inputMode = 'decimal';
      inp.className = 'cal-split-at'; inp.value = fmt(c.at_mm);
      inp.setAttribute('aria-label', lab.textContent + ' — mm from the ' + (c.axis === 'y' ? 'lower edge' : 'left end'));
      inp.style.cssText = 'width:72px;min-height:44px;padding:4px 8px;background:#0b1013;border:1px solid #29414c;border-radius:8px;' +
        'color:#eef;font:15px Segoe UI,system-ui,sans-serif;box-sizing:border-box;';
      var plus = document.createElement('button'); plus.type = 'button'; plus.textContent = '+';
      plus.setAttribute('aria-label', lab.textContent + ': ' + NUDGE_MM + ' mm towards the ' + (c.axis === 'y' ? 'upper edge' : 'right end'));
      plus.setAttribute('data-nudge', '1'); plus.style.cssText = BTN + 'font-size:18px;padding:0;';
      var mm = document.createElement('span'); mm.textContent = 'mm'; mm.style.cssText = 'font-size:12px;color:#8fa6b0;';
      var rm = document.createElement('button'); rm.type = 'button'; rm.textContent = '✕'; rm.title = 'Remove this cut';
      rm.setAttribute('aria-label', 'Remove ' + lab.textContent.toLowerCase()); rm.setAttribute('data-remove', '1');
      rm.style.cssText = BTN + 'color:#f0b9a6;padding:0;';
      function setAt(v){
        var s2 = manual(settings(ctx.opts()), info);
        var idx = -1;
        s2.cuts.forEach(function(q, j){ if(idx < 0 && q.axis === c.axis && Math.abs(q.at_mm - c.at_mm) < 0.05) idx = j; });
        if(idx < 0) return;
        var len = partLen(info, c.axis);
        if(len > 0) v = Math.min(len - 1, Math.max(1, v));
        s2.cuts[idx].at_mm = r1(v); s2.cuts = sortCuts(s2.cuts);
        changed(s2, 'move', { at_mm: r1(v) });
      }
      minus.onclick = function(){ setAt(c.at_mm - NUDGE_MM); };
      plus.onclick = function(){ setAt(c.at_mm + NUDGE_MM); };
      inp.addEventListener('change', function(){ var v = num(inp.value); if(v != null) setAt(v); else inp.value = fmt(c.at_mm); });
      inp.addEventListener('keydown', function(e){ if(e.key === 'Enter'){ e.preventDefault(); inp.blur(); } });
      rm.onclick = function(){
        var s2 = manual(settings(ctx.opts()), info);
        s2.cuts = s2.cuts.filter(function(q){ return !(q.axis === c.axis && Math.abs(q.at_mm - c.at_mm) < 0.05); });
        changed(s2, 'remove', { at_mm: c.at_mm });
      };
      row.append(lab, minus, inp, plus, mm, rm);
      // A cut near a hole says so: the joint reaches past the cut.
      var ci = c.info;
      if(ci && ci.nearest_hole && ci.nearest_hole_mm != null && ci.nearest_hole_mm < 40){
        var nh = document.createElement('div'); nh.style.cssText = HINT + 'flex-basis:100%;padding-left:2px;';
        nh.textContent = fmt(ci.nearest_hole_mm) + ' mm from ' + ci.nearest_hole;
        row.appendChild(nh);
      }
      list.appendChild(row);
    });
    if(cuts.length && st.auto && si && si.ok === false){
      var tch = document.createElement('div'); tch.style.cssText = HINT + 'margin-top:2px;';
      tch.textContent = 'Starting places — move a cut with − / + or type mm, and CamScan checks it against the holes.';
      list.appendChild(tch);
    }
    if(!cuts.length){
      var none = document.createElement('div'); none.style.cssText = HINT; none.textContent = 'No cuts — one piece.';
      list.appendChild(none);
    }
    box.appendChild(list);

    var acts = document.createElement('div'); acts.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 2px;';
    var add = document.createElement('button'); add.type = 'button'; add.id = 'cal-split-add'; add.textContent = '+ Add a cut';
    add.title = 'A new cut in the middle of the longest piece';
    add.style.cssText = BTN;
    add.disabled = cuts.length >= MAX_CUTS;
    add.onclick = function(){
      var s2 = manual(settings(ctx.opts()), info), L = partLen(info, 'x');
      if(!(L > 0) || s2.cuts.length >= MAX_CUTS) return;
      var xs = [0].concat(s2.cuts.filter(function(q){ return q.axis === 'x'; }).map(function(q){ return q.at_mm; })).concat([L]);
      var best = 0;
      for(var j = 1; j < xs.length - 1; j++) if(xs[j + 1] - xs[j] > xs[best + 1] - xs[best]) best = j;
      if(xs[best + 1] - xs[best] < 2 * MIN_PIECE_MM) return;
      var at = Math.round((xs[best] + xs[best + 1]) / 2);
      s2.cuts.push({ axis: 'x', at_mm: at }); s2.cuts = sortCuts(s2.cuts);
      changed(s2, 'add', { at_mm: at });
    };
    acts.appendChild(add);
    if(!st.auto || st.joint !== 'auto'){
      var rs = document.createElement('button'); rs.type = 'button'; rs.id = 'cal-split-reset'; rs.textContent = '↺ Back to automatic';
      rs.title = 'CamScan picks where to cut, and the joint, again';
      rs.style.cssText = BTN;
      rs.onclick = function(){ var s2 = settings(ctx.opts()); s2.auto = true; s2.cuts = []; s2.joint = 'auto'; changed(s2, 'reset'); };
      acts.appendChild(rs);
    }
    box.appendChild(acts);
    if(!st.auto){
      var mh = document.createElement('div'); mh.style.cssText = HINT;
      mh.textContent = 'Your own cuts: keep them ' + MIN_PIECE_MM + ' mm from the ends and from each other.';
      box.appendChild(mh);
    }

    // The joint: three plain choices, each with what it is for.
    var jh = document.createElement('div'); jh.style.cssText = 'font-weight:600;margin:10px 0 4px;'; jh.textContent = 'How the pieces join';
    box.appendChild(jh);
    var eff = st.joint;
    if(eff === 'auto' && si && si.ok && si.cuts && si.cuts.length) eff = si.cuts[0].joint || 'none';
    var jl = document.createElement('div'); jl.id = 'cal-split-joints'; jl.setAttribute('role', 'radiogroup');
    jl.setAttribute('aria-label', 'How the pieces join'); jl.style.cssText = 'display:flex;flex-direction:column;gap:6px;';
    JOINT_UI.forEach(function(j){
      var b = document.createElement('button'); b.type = 'button'; b.setAttribute('role', 'radio'); b.setAttribute('data-joint', j[0]);
      var on = eff === j[0];
      b.setAttribute('aria-checked', on ? 'true' : 'false');
      b.style.cssText = BTN + 'display:block;width:100%;text-align:left;padding:7px 10px;font-weight:400;' +
        (on ? 'background:#10262e;border-color:#3d8a9a;' : '');
      b.innerHTML = '<span style="font-weight:700;color:' + (on ? '#9fe6c2' : '#e8eef2') + ';">' + (on ? '● ' : '○ ') + esc(j[1]) + '</span>' +
        (on && st.joint === 'auto' ? ' <span style="font-size:11.5px;color:#8fa6b0;">(chosen for you)</span>' : '') +
        '<br><span style="' + HINT + '">' + esc(j[2]) + '</span>';
      b.onclick = function(){ var s2 = settings(ctx.opts()); s2.joint = j[0]; changed(s2, 'joint', { joint: j[0] }); };
      jl.appendChild(b);
    });
    box.appendChild(jl);
    // Pins: which pins. Only for Pins — the other joints have nothing to choose.
    if(eff === 'pins'){
      var pr = document.createElement('div'); pr.id = 'cal-split-pin'; pr.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 0;align-items:flex-end;';
      var kl = document.createElement('label'); kl.style.cssText = 'display:flex;flex-direction:column;gap:3px;font-size:12px;color:#9fb2bb;flex:1 1 200px;min-width:0;';
      kl.appendChild(document.createTextNode('Pins'));
      var ks = document.createElement('select'); ks.id = 'cal-split-pin-kind';
      ks.style.cssText = 'min-height:44px;padding:4px 8px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;font:14px Segoe UI,system-ui,sans-serif;width:100%;max-width:100%;min-width:0;';
      // A long option label sized the select past a 390 px screen on CI's fonts: let it shrink.
      Object.keys(PIN_KINDS).forEach(function(k){ var o = document.createElement('option'); o.value = k; o.textContent = PIN_KINDS[k].label; ks.appendChild(o); });
      ks.value = st.pin.kind;
      ks.onchange = function(){ var s2 = settings(ctx.opts()); s2.pin = { kind: ks.value, d_mm: PIN_KINDS[ks.value].d }; changed(s2, 'pin_kind', { kind: ks.value }); };
      kl.appendChild(ks); pr.appendChild(kl);
      if(st.pin.kind !== 'filament'){
        var pk = PIN_KINDS[st.pin.kind];
        var dl = document.createElement('label'); dl.style.cssText = 'display:flex;flex-direction:column;gap:3px;font-size:12px;color:#9fb2bb;flex:0 1 130px;';
        dl.appendChild(document.createTextNode('Pin diameter (mm)'));
        var di = document.createElement('input'); di.type = 'number'; di.id = 'cal-split-pin-d'; di.step = '0.5'; di.inputMode = 'decimal';
        di.min = String(pk.lo); di.max = String(pk.hi); di.value = fmt(st.pin.d_mm);
        di.style.cssText = 'min-height:44px;padding:4px 8px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;font:14px Segoe UI,system-ui,sans-serif;width:100%;box-sizing:border-box;';
        di.addEventListener('change', function(){
          var v = num(di.value), s2 = settings(ctx.opts());
          if(v == null || v < pk.lo || v > pk.hi){ di.value = fmt(st.pin.d_mm); return; }
          s2.pin = { kind: st.pin.kind, d_mm: r1(v) }; changed(s2, 'pin_d', { d_mm: r1(v) });
        });
        dl.appendChild(di); pr.appendChild(dl);
      }
      var ph = document.createElement('div'); ph.style.cssText = HINT + 'flex-basis:100%;';
      var pn = si && si.pins;
      ph.textContent = (pn && pn.hole_d_mm ? 'Holes print ' + fmt(pn.hole_d_mm) + ' mm for a ' + fmt(pn.d_mm) + ' mm pin (your printer’s hole compensation plus a glue gap). ' : '') +
        (st.pin.kind === 'steel' ? 'Too tight? Run a drill of the dowel’s size through the holes.' :
         st.pin.kind === 'printed' ? 'The pins come in the ZIP as pins.stl.' : 'Cut the filament ' + 12 + ' mm long.');
      pr.appendChild(ph);
      box.appendChild(pr);
    }

    // Warnings and notes from the server, in its own words.
    var ws = (si && si.ok !== false && si.warnings) || [];
    if(ws.length){
      var wb = document.createElement('div'); wb.id = 'cal-split-warnings'; wb.style.cssText = 'margin-top:8px;font-size:12.5px;color:#f3c969;';
      wb.innerHTML = ws.slice(0, 6).map(function(w){ return '⚠ ' + esc(w); }).join('<br>');
      box.appendChild(wb);
    }
    var foot = document.createElement('div'); foot.style.cssText = HINT + 'margin-top:8px;';
    foot.textContent = '⬇ Download pieces (ZIP), below: one STL per piece' + (eff === 'splice' ? ', the joining tabs' : '') +
      ' and ASSEMBLY.txt (the order and how to glue). STL, STEP and OBJ stay the whole part.';
    box.appendChild(foot);
  }

  // The footer's "✂ Too big — split to fit", and the section's own buttons.
  function action(what){
    if(!ctx || !ctx.opts) return;
    var st = settings(ctx.opts());
    if(what === 'on'){
      st.enabled = true;
      changed(st, 'on');
      var box = document.getElementById('cal-split');
      try{ if(box) box.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }catch(e){}
    }else if(what === 'off'){
      st.enabled = false; changed(st, 'off');
    }
  }

  // ---- downloads ----------------------------------------------------------------------------
  function zipButton(onclick){
    var b = document.createElement('button'); b.type = 'button'; b.id = 'cal-part-build-zip';
    b.textContent = '⬇ Download pieces (ZIP)';
    b.title = 'One STL per piece, the joining tabs and ASSEMBLY.txt, ready for the bed';
    b.setAttribute('data-tip', b.title);
    b.style.cssText = 'display:none;min-height:46px;padding:10px 14px;border-radius:10px;background:#1f2a12;color:#d8f5a8;' +
      'border:1px solid #4f6d2a;font-weight:700;font-size:14px;cursor:pointer;';
    b.onclick = onclick;
    setTimeout(function(){ zipState(ctx && ctx.info ? ctx.info() : null); }, 0);
    return b;
  }
  // Shown with Split on; live only when the server says the pieces can be made.
  function zipState(info){
    var b = document.getElementById('cal-part-build-zip'); if(!b) return;
    var st = settings(ctx && ctx.opts ? ctx.opts() : null), si = info && info.split;
    b.style.display = st.enabled ? '' : 'none';
    var n = si && si.ok && si.pieces ? si.pieces.length : 0;
    b.textContent = '⬇ Download pieces (ZIP)' + (n ? ' · ' + n : '');
    // Split on means the part does not fit the bed: the ZIP is what gets printed, so it is the
    // main (bright) button and the whole-part STL steps back, and the reverse with Split off.
    var stl = document.getElementById('cal-part-build');
    var PRIMARY = 'background:#00d4ff;color:#000;border:none;', SECOND = 'background:#151a1f;color:#cfe6ee;border:1px solid #29414c;';
    b.style.cssText = 'min-height:46px;padding:10px 16px;border-radius:10px;font-weight:700;font-size:15px;cursor:pointer;' +
      (st.enabled ? PRIMARY : SECOND) + (st.enabled ? '' : 'display:none;');
    if(stl){
      stl.style.background = st.enabled ? '#151a1f' : '#00d4ff';
      stl.style.color = st.enabled ? '#cfe6ee' : '#000';
      stl.style.border = st.enabled ? '1px solid #29414c' : 'none';
      stl.style.fontWeight = st.enabled ? '600' : '700';
      // The Build dialog's wall gate ('✏️ Set wall thickness' on a part that would print as a
      // solid block) owns the label while it is on: this put 'Download STL' back over it.
      if(!stl.hasAttribute('data-needs-wall')) stl.textContent = st.enabled ? '🧊 Whole part STL' : '🧊 Download STL';
    }
    var ok = !!(si && si.ok && n) && !pending && (!ctx || !ctx.buildOk || ctx.buildOk());
    b.disabled = !ok;
    b.style.opacity = ok ? '' : '0.45';
    b.style.cursor = ok ? 'pointer' : 'not-allowed';
    b.title = ok ? (b.getAttribute('data-tip') || '') : (pending ? 'Working out the pieces…' : 'The pieces cannot be made yet — see ✂ Split above');
    var step = document.getElementById('cal-part-build-step');
    if(step){
      var tip = step.getAttribute('data-tip') || '';
      var whole = ' — the whole part; the pieces come in the ZIP';
      if(st.enabled && tip.indexOf(whole) < 0) step.title = tip + whole;
      else if(!st.enabled) step.title = tip;
    }
  }

  // ---- the 3D view --------------------------------------------------------------------------
  // With Split on, the 3D view shows the pieces, pulled apart along the cuts, in two
  // alternating colours, with the tabs in green: where each cut falls is seen at a glance.
  function mesh(preview, info){
    var st = settings(ctx && ctx.opts ? ctx.opts() : null);
    var m = preview && preview.split && preview.split.mesh;
    if(!st.enabled || !m || !Array.isArray(m.v) || !Array.isArray(m.f) || !m.f.length) return null;
    if(info && info.split && info.split.ok === false) return null;
    return { v: m.v, f: m.f, fp: Array.isArray(m.fp) && m.fp.length === m.f.length ? m.fp : null };
  }
  // A face's colour by its tag (piece i = i, splice strip k = 100 + k) and its lighting 0..1.
  function faceRGB(tag, lit){
    var a, b;
    if(tag >= 100 && tag < 200){ a = [30, 70, 35]; b = [90, 175, 95]; }          // the tabs: green
    else if(tag % 2 === 0){ a = [70, 48, 22]; b = [175, 135, 80]; }            // even pieces: amber
    else{ a = [25, 55, 70]; b = [110, 170, 175]; }                              // odd pieces: the part's teal
    return 'rgb(' + Math.round(a[0] + b[0] * lit) + ',' + Math.round(a[1] + b[1] * lit) + ',' + Math.round(a[2] + b[2] * lit) + ')';
  }

  // ---- the drawing --------------------------------------------------------------------------
  // The cut lines (and, with Split on, the pieces tinted alternately and the places kept clear
  // of holes) on the three-view drawing. `at` = SVG x / y of a point in a panel's mm.
  function svgCuts(info, vws, panels, k, pad){
    if(!info || !panels || !panels.top || !(k > 0)) return '';
    var st = settings(ctx && ctx.opts ? ctx.opts() : null), si = info.split, sp = info.split_plan;
    var cuts = st.enabled && si && Array.isArray(si.cuts) ? si.cuts
             : (!st.enabled && sp && sp.needed && Array.isArray(sp.cuts) ? sp.cuts : null);
    if(!cuts || !cuts.length) return '';
    var lo = [Infinity, Infinity];
    (((vws || {}).top || {}).result || []).forEach(function(poly){ (poly || []).forEach(function(q){
      lo[0] = Math.min(lo[0], q[0]); lo[1] = Math.min(lo[1], q[1]); }); });
    if(!isFinite(lo[0])) lo = [0, 0];
    function sx(pn, u){ return pad + (pn[0] + u) * k; }
    function sy(pn, v){ return pad + 14 + (pn[1] + pn[3] - v) * k; }
    var T = panels.top, S = panels.side, E = panels.end, out = [], dash = st.enabled && si && si.ok ? '' : ' stroke-dasharray="5 3"';
    var col = st.enabled ? (si && si.ok === false ? '#ff7a6b' : '#ffd166') : '#f3c969';
    if(st.enabled && si && si.ok && Array.isArray(si.pieces)){
      si.pieces.forEach(function(p){
        var x0 = sx(T, lo[0] + p.from_mm), x1 = sx(T, lo[0] + p.to_mm);
        var yb = p.y_from_mm != null ? p.y_from_mm : 0, yt = p.y_to_mm != null ? p.y_to_mm : T[3] - lo[1];
        var y0 = sy(T, lo[1] + yt), y1 = sy(T, lo[1] + yb);
        out.push('<rect data-split-piece="' + p.i + '" x="' + x0.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + Math.max(0, x1 - x0).toFixed(1) +
          '" height="' + Math.max(0, y1 - y0).toFixed(1) + '" fill="' + (p.i % 2 ? '#6ec6d0' : '#e0a75a') + '" opacity="0.22"/>');
        out.push('<text x="' + ((x0 + x1) / 2).toFixed(1) + '" y="' + ((y0 + y1) / 2 + 4).toFixed(1) + '" fill="#e8eef2" font-size="11" font-weight="700" ' +
          'text-anchor="middle" font-family="Segoe UI,system-ui,sans-serif">' + p.i + '</text>');
      });
    }
    if(st.enabled && si && Array.isArray(si.keep_out)){
      si.keep_out.forEach(function(z){
        if(z.axis !== 'x' || !(z.to_mm > z.from_mm)) return;
        var x0 = sx(T, lo[0] + z.from_mm), x1 = sx(T, lo[0] + z.to_mm);
        out.push('<rect data-split-keep="1" x="' + x0.toFixed(1) + '" y="' + (pad + 14 + T[1] * k).toFixed(1) + '" width="' + (x1 - x0).toFixed(1) +
          '" height="' + (T[3] * k).toFixed(1) + '" fill="#ff7a6b" opacity="0.13"><title>' + esc('Kept clear: ' + z.why) + '</title></rect>');
      });
    }
    var nX = 0;
    cuts.forEach(function(c){
      var at = Number(c.at_mm); if(!isFinite(at)) return;
      if(c.axis === 'y'){
        var y = sy(T, lo[1] + at);
        out.push('<line data-split-cut="y" x1="' + sx(T, 0).toFixed(1) + '" y1="' + y.toFixed(1) + '" x2="' + sx(T, T[2]).toFixed(1) + '" y2="' + y.toFixed(1) +
          '" stroke="' + col + '" stroke-width="1.6"' + dash + '/>');
        if(E){
          var ex = sx(E, at);
          out.push('<line data-split-cut="y" x1="' + ex.toFixed(1) + '" y1="' + sy(E, E[3]).toFixed(1) + '" x2="' + ex.toFixed(1) + '" y2="' + sy(E, 0).toFixed(1) +
            '" stroke="' + col + '" stroke-width="1.6"' + dash + '/>');
        }
        return;
      }
      var x = sx(T, lo[0] + at), yTop = pad + 14 + T[1] * k, yBot = S ? sy(S, 0) : sy(T, 0);
      out.push('<line data-split-cut="x" x1="' + x.toFixed(1) + '" y1="' + (yTop - 2).toFixed(1) + '" x2="' + x.toFixed(1) + '" y2="' + yBot.toFixed(1) +
        '" stroke="' + col + '" stroke-width="1.6"' + dash + '/>');
      out.push('<text x="' + (x + 3).toFixed(1) + '" y="' + (yTop + 10).toFixed(1) + '" fill="' + col + '" font-size="10" font-weight="700" ' +
        'font-family="Segoe UI,system-ui,sans-serif">✂' + (++nX) + ' ' + esc(fmt(at)) + '</text>');
    });
    return out.join('');
  }

  window.CalibSplit = { settings: settings, request: request, section: section, refresh: refresh, failed: failed, mesh: mesh, faceRGB: faceRGB,
                        svgCuts: svgCuts, bedLine: bedLine, headChip: headChip, action: action, zipButton: zipButton,
                        PIN_KINDS: PIN_KINDS, MAX_CUTS: MAX_CUTS };
})();
