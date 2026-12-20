/* 🎯 Printer fit, and the fit check of a part's holes.
 *
 * Fit is where the time goes on a custom car part: a 5.0 mm hole prints 4.7-4.9 mm, and
 * ASA/ABS shrinks 0.5-0.8% as it cools. Both belong to one printer with one plastic, so they
 * are measured once on a test coupon and kept as a named profile on the server
 * (fit_profile.py, GET/POST /api/fit/profiles). The active one is cached here:
 *
 *   CalibFit.active()    -> {name, printer, material, hole_comp_mm, slip_mm, snug_mm, press_mm,
 *                            shrink_xy_pct, shrink_z_pct, bed_mm: [x, y, z], updated} or null
 *                           (null until the profiles have loaded, or with no server). The
 *                           Build panel's body() sends its hole_comp_mm / shrink as fit_profile,
 *                           and its bed sets the "needs N pieces" line once the profile has been
 *                           saved (the built-in Default, never saved, leaves the bed to the
 *                           panel's own fields).
 *   CalibFit.profiles()  -> {name: profile} (a copy), CalibFit.activeName()
 *   CalibFit.load(force) -> Promise of {active, profiles}; fires 'camscan-fit-changed'.
 *   CalibFit.open()      -> the 🎯 Printer fit panel (Settings, and the Build panel's bed row).
 *   CalibFit.results(r)  -> the coupon's readings turned into profile values (pure):
 *                           r = {pin, slip, snug, press: notch counts, bar: the 100 mm bar as
 *                           measured, z: the 10 mm height as measured} ->
 *                           {values: {hole_comp_mm, slip_mm, snug_mm, press_mm, shrink_xy_pct,
 *                           shrink_z_pct} (only those given), lines: [..], errors: [..]}.
 *   CalibFit.checkSection() -> the Build panel's 📄 fit check block (POST /api/fitcheck with
 *                           the build's own body plus fitcheck {view, kind, paper, mirror}).
 *   CalibFit.fitcheck(kind, {view, paper, mirror}) -> Promise of {ok, name, info} or
 *                           {ok: false, status, reason}; downloads the file.
 *
 * Log events: 'fit_profile_saved' {name, active}, 'fit_coupon' {pin_mm, peg_mm, ok},
 * 'fit_results' {fields}, 'fitcheck' {view, file: 'pdf'|'plate'|'svg', paper, mirror, ok, status, holes, pages, reason}.
 */
(function(){
  'use strict';

  var FIELDS = [
    // [key, label, lo, hi, step, unit]
    ['hole_comp_mm', 'Hole compensation', -0.5, 1.5, 0.05, 'mm'],
    ['slip_mm', 'Slip fit — slides freely', 0, 1.5, 0.05, 'mm'],
    ['snug_mm', 'Snug fit — pushes in by hand', 0, 1.5, 0.05, 'mm'],
    ['press_mm', 'Press fit — needs pressing', 0, 1.5, 0.05, 'mm'],
    // Profiles take shrink from -2 to 3 %, inside the builder's -2 to 5 %.
    ['shrink_xy_pct', 'Shrink across (XY)', -2, 3, 0.05, '%'],
    ['shrink_z_pct', 'Shrink in height (Z)', -2, 3, 0.05, '%'],
  ];
  var BED = [50, 1000];
  var SHRINK_MIN = -2;                      // part_builder's lower limit (hole_features.SHRINK_RANGE)
  var PAPER_KEY = 'camscan.fitPaper';
  var LETTER_REGIONS = ['US', 'CA', 'MX', 'PH'];

  function apiUrl(path){                                   // as calib.job.js: under Dash's path prefix
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path.replace(/^\//, '');
  }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function log(kind, f){
    var L = window.CalibLog;
    if(!L || typeof L.add !== 'function') return null;
    try{ return L.add(kind, f); }catch(e){ return null; }
  }
  // "99,4", " 99.4 mm" -> 99.4; '' -> null; junk -> NaN.
  function num(s){
    if(s == null) return null;
    var t = String(s).trim().replace(',', '.').replace(/\s*(mm|%)$/i, '');
    if(t === '') return null;
    var v = Number(t);
    return isFinite(v) ? v : NaN;
  }
  function round(x, n){ var k = Math.pow(10, n); return Math.round(x * k) / k; }
  function copy(o){ return o == null ? o : JSON.parse(JSON.stringify(o)); }

  // ---- the profiles ----------------------------------------------------------------------
  var state = null, loading = null;
  function fire(){ try{ document.dispatchEvent(new CustomEvent('camscan-fit-changed')); }catch(e){} }
  function setState(j){
    if(j && j.profiles && typeof j.profiles === 'object'){
      var was = JSON.stringify(state);
      state = { active: j.active, profiles: j.profiles };
      if(JSON.stringify(state) !== was) fire();          // only a real change re-previews the part
    }
    return state;
  }
  function load(force){
    if(loading && !force) return loading;
    loading = fetch(apiUrl('api/fit/profiles'), { cache: 'no-store' })
      .then(function(r){ return r.ok ? r.json() : null; })
      .then(function(j){ return (j && j.ok) ? setState(j) : state; })
      .catch(function(){ return state; });
    return loading;
  }
  function activeName(){ return state && state.profiles[state.active] ? state.active : null; }
  function active(){
    var n = activeName(); if(!n) return null;
    var a = Object.assign({ name: n }, copy(state.profiles[n]));
    // A profile stored past what the builder takes (shrink below -2 %, possible through the
    // API) would turn every preview into a 400: send the builder's limit instead.
    ['shrink_xy_pct', 'shrink_z_pct'].forEach(function(k){ if(Number(a[k]) < SHRINK_MIN) a[k] = SHRINK_MIN; });
    return a;
  }
  function profiles(){ return state ? copy(state.profiles) : {}; }
  function post(payload){
    return fetch(apiUrl('api/fit/profiles'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
      .then(function(r){
        return r.json().catch(function(){ return { ok: false, error: 'The server could not save the profile (' + r.status + ').' }; });
      })
      .then(function(j){
        if(!j || !j.ok) throw new Error((j && j.error) || 'The server could not save the profile.');
        setState(j);
        return state;
      });
  }

  // ---- the coupon's readings -> profile values (pure) ------------------------------------
  function results(r){
    r = r || {};
    var values = {}, lines = [], errors = [];
    function notches(key, max, field, what, how){
      var n = num(r[key]);
      if(n == null) return;
      if(!(n >= 0 && n <= max && Math.round(n) === n)){
        errors.push(what + ': type how many notches the hole has, 0 to ' + max + '.'); return;
      }
      values[field] = round(n * 0.1, 2);
      lines.push(how + ' ' + values[field].toFixed(1) + ' mm (' + n + ' notch' + (n === 1 ? '' : 'es') + ' × 0.1 mm).');
    }
    notches('pin', 5, 'hole_comp_mm', 'The pin', 'Hole compensation');
    notches('slip', 6, 'slip_mm', 'Slides freely', 'Slip fit');
    notches('snug', 6, 'snug_mm', 'Pushes in', 'Snug fit');
    notches('press', 6, 'press_mm', 'Presses in', 'Press fit');
    if(values.slip_mm != null && values.snug_mm != null && values.press_mm != null &&
       !(values.slip_mm >= values.snug_mm && values.snug_mm >= values.press_mm)){
      lines.push('⚠ Usually slip ≥ snug ≥ press — try the peg in the holes again.');
    }
    function bar(key, nominal, lo, hi, field, what, word){
      var m = num(r[key]);
      if(m == null) return;
      if(!(m >= lo && m <= hi)){
        errors.push(what + ': type what the calipers read, close to ' + nominal + ' mm.'); return;
      }
      var pct = round((nominal / m - 1) * 100, 2);
      if(pct < SHRINK_MIN || pct > 3){
        errors.push(what + ' reads ' + m + ' mm, a shrink of ' + pct.toFixed(2) + ' % — more than this takes (' + SHRINK_MIN +
                    ' to 3 %). Measure it again.'); return;
      }
      values[field] = pct;
      lines.push(word + ' ' + pct.toFixed(2) + ' % (' + nominal + ' / ' + m + ').');
    }
    bar('bar', 100, 90, 110, 'shrink_xy_pct', 'The 100 mm bar', 'Shrink across');
    bar('z', 10, 9, 11, 'shrink_z_pct', 'The 10 mm height', 'Shrink in height');
    return { values: values, lines: lines, errors: errors };
  }

  // ---- 🎯 Printer fit panel ---------------------------------------------------------------
  var CSS =
    '#cal-fit{position:fixed;inset:0;z-index:130;background:rgba(0,0,0,.6);display:flex;align-items:flex-start;justify-content:center;' +
    'overflow:auto;padding:10px;box-sizing:border-box;}' +
    '#cal-fit .cf-card{width:min(520px,100%);background:#0f1418;box-sizing:border-box;border:1px solid #29414c;border-radius:14px;' +
    'padding:14px 16px;color:#dfe9ee;font:13.5px/1.45 Segoe UI,system-ui,sans-serif;}' +
    '#cal-fit h3{margin:0 0 4px;font-size:16px;}#cal-fit h4{margin:16px 0 4px;font-size:14px;}' +
    '#cal-fit .cf-sub{color:#8ea3ad;font-size:12.5px;margin:0 0 8px;}' +
    '#cal-fit .cf-row{display:flex;flex-wrap:wrap;gap:8px 10px;margin:6px 0;}' +
    '#cal-fit label.cf-f{display:flex;flex-direction:column;gap:3px;flex:1 1 140px;min-width:0;color:#b8c9d1;font-size:12.5px;}' +
    '#cal-fit input[type=text],#cal-fit input[type=number],#cal-fit select{width:100%;box-sizing:border-box;min-height:40px;padding:6px 10px;' +
    'border-radius:8px;background:#0b1013;color:#eef;border:1px solid #29414c;font:inherit;}' +
    '#cal-fit label.cf-c{display:flex;align-items:center;gap:6px;min-height:36px;cursor:pointer;}' +
    '#cal-fit button{min-height:42px;padding:6px 14px;border-radius:9px;cursor:pointer;font:600 13.5px Segoe UI,system-ui,sans-serif;' +
    'background:#151c21;color:#cfe6ee;border:1px solid #29414c;}' +
    '#cal-fit button.prim{background:#00d4ff;color:#000;border:none;}' +
    '#cal-fit ol{margin:4px 0;padding-left:20px;color:#b8c9d1;font-size:12.5px;}' +
    '#cal-fit .cf-msg{min-height:18px;font-size:12.5px;margin:6px 0 0;}' +
    '#cal-fit hr{border:none;border-top:1px solid #22303a;margin:14px 0 0;}';

  function el(tag, attrs, text){
    var e = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function(k){
      if(k === 'className') e.className = attrs[k]; else e.setAttribute(k, attrs[k]);
    });
    if(text != null) e.textContent = text;
    return e;
  }
  function field(label, id, type, attrs){
    var w = el('label', { className: 'cf-f' }, label);
    w.htmlFor = id;
    var i = el('input', Object.assign({ type: type || 'text', id: id }, attrs || {}));
    if(type !== 'text') i.setAttribute('inputmode', 'decimal');
    w.appendChild(i);
    return { wrap: w, el: i };
  }
  function msg(back, text, bad){
    var m = back.querySelector('#cal-fit-msg'); if(!m) return;
    m.textContent = text || ''; m.style.color = bad ? '#f0b9a6' : '#9fe6c2';
  }

  function close(){
    var b = document.getElementById('cal-fit');
    if(b && b.parentNode) b.parentNode.removeChild(b);
    document.removeEventListener('keydown', onKey, true);
  }
  function onKey(e){ if(e.key === 'Escape'){ e.stopPropagation(); close(); } }

  function open(){
    close();
    if(!document.getElementById('cal-fit-style')){
      var st = el('style', { id: 'cal-fit-style' }); st.textContent = CSS; document.head.appendChild(st);
    }
    var back = el('div', { id: 'cal-fit', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Printer fit' });
    back.addEventListener('click', function(e){ if(e.target === back) close(); });
    var card = el('div', { className: 'cf-card' }); back.appendChild(card);
    card.append(el('h3', null, '🎯 Printer fit'),
                el('p', { className: 'cf-sub' }, 'Each printer and plastic prints holes a little small and shrinks a little. ' +
                  'Measure it once with the test coupon below: typed holes are widened and the STL is scaled to suit.'));

    // Which profile, and whether builds use it.
    var top = el('div', { className: 'cf-row' });
    var pw = el('label', { className: 'cf-f' }, 'Printer profile'); pw.htmlFor = 'cal-fit-profile';
    var sel = el('select', { id: 'cal-fit-profile' }); pw.appendChild(sel);
    var fName = field('Name of the new profile', 'cal-fit-name', 'text', { maxlength: '40', placeholder: 'e.g. P1S ASA' });
    top.append(pw, fName.wrap);
    var useL = el('label', { className: 'cf-c' }); var use = el('input', { type: 'checkbox', id: 'cal-fit-active' });
    useL.append(use, document.createTextNode('Use this profile for builds'));
    card.append(top, useL);

    var row1 = el('div', { className: 'cf-row' });
    var fPrinter = field('Printer', 'cal-fit-printer', 'text', { maxlength: '60', placeholder: 'e.g. Bambu P1S' });
    var fMaterial = field('Plastic', 'cal-fit-material', 'text', { maxlength: '60', placeholder: 'e.g. ASA' });
    row1.append(fPrinter.wrap, fMaterial.wrap);
    card.appendChild(row1);
    var nums = {};
    var row2 = el('div', { className: 'cf-row' });
    FIELDS.forEach(function(f){
      var x = field(f[1] + ' (' + f[5] + ')', 'cal-fit-' + f[0], 'number', { step: String(f[4]), min: String(f[2]), max: String(f[3]) });
      nums[f[0]] = x.el; row2.appendChild(x.wrap);
    });
    card.appendChild(row2);
    var row3 = el('div', { className: 'cf-row' });
    var beds = ['x', 'y', 'z'].map(function(a, i){
      var x = field(['Bed width', 'Bed depth', 'Build height'][i] + ' (mm)', 'cal-fit-bed-' + a, 'number', { step: '1', min: '50', max: '1000' });
      row3.appendChild(x.wrap); return x.el;
    });
    card.appendChild(row3);
    var acts = el('div', { className: 'cf-row' });
    var bSave = el('button', { type: 'button', id: 'cal-fit-save', className: 'prim' }, 'Save');
    var bDel = el('button', { type: 'button', id: 'cal-fit-delete' }, 'Delete');
    var bClose = el('button', { type: 'button', id: 'cal-fit-close' }, 'Close');
    acts.append(bSave, bDel, bClose);
    card.append(acts, el('div', { id: 'cal-fit-msg', className: 'cf-msg', role: 'status' }));

    // The test coupon.
    card.appendChild(el('hr'));
    card.append(el('h4', null, 'Test coupon'));
    var crow = el('div', { className: 'cf-row' });
    var fPin = field('Steel pin or drill bit (mm)', 'cal-fit-pin', 'number', { step: '0.5', min: '3', max: '12', value: '5' });
    var fPeg = field('Peg (mm)', 'cal-fit-peg', 'number', { step: '0.5', min: '3', max: '16', value: '8' });
    crow.append(fPin.wrap, fPeg.wrap);
    var bCoupon = el('button', { type: 'button', id: 'cal-fit-coupon' }, '⬇ Download test coupon');
    card.append(crow, bCoupon);
    var how = el('ol', { id: 'cal-fit-how' });
    ['Print it with the printer and plastic of this profile.',
     'Push a steel pin or drill bit of that size into the front row of holes. The first hole it slides into is your hole ' +
     'compensation: count the notches beside it (no notch = 0, each notch = 0.1 mm).',
     'Try the printed peg in the back row: the holes it slides, pushes and presses into give the slip, snug and press fits.',
     'Caliper the 100 mm bar for the shrink across, and its 10 mm height for the shrink in height.'
    ].forEach(function(t){ how.appendChild(el('li', null, t)); });
    card.appendChild(how);

    // Enter results.
    card.append(el('h4', null, 'Enter results'));
    var rrow = el('div', { className: 'cf-row' });
    var R = {
      pin: field('Pin slides into the hole with … notches', 'cal-fit-r-pin', 'number', { step: '1', min: '0', max: '5' }),
      slip: field('Peg slides freely: notches', 'cal-fit-r-slip', 'number', { step: '1', min: '0', max: '6' }),
      snug: field('Peg pushes in by hand: notches', 'cal-fit-r-snug', 'number', { step: '1', min: '0', max: '6' }),
      press: field('Peg presses in: notches', 'cal-fit-r-press', 'number', { step: '1', min: '0', max: '6' }),
      bar: field('100 mm bar measured (mm)', 'cal-fit-r-bar', 'number', { step: '0.01', placeholder: 'e.g. 99.4' }),
      z: field('10 mm height measured (mm)', 'cal-fit-r-z', 'number', { step: '0.01', placeholder: 'e.g. 9.95' }),
    };
    Object.keys(R).forEach(function(k){ rrow.appendChild(R[k].wrap); });
    var bWork = el('button', { type: 'button', id: 'cal-fit-r-apply' }, 'Work it out');
    var rOut = el('div', { id: 'cal-fit-r-out', className: 'cf-msg' });
    card.append(rrow, bWork, rOut);

    var deleting = false;
    function fill(name){
      var all = state ? state.profiles : {};
      var p = all[name] || all.Default || {};
      fName.wrap.style.display = name === '__new__' ? '' : 'none';
      fPrinter.el.value = name === '__new__' ? '' : (p.printer || '');
      fMaterial.el.value = name === '__new__' ? '' : (p.material || '');
      FIELDS.forEach(function(f){ nums[f[0]].value = p[f[0]] != null ? String(p[f[0]]) : ''; });
      var b = Array.isArray(p.bed_mm) ? p.bed_mm : [256, 256, 256];
      beds.forEach(function(e, i){ e.value = b[i] != null ? String(b[i]) : ''; });
      use.checked = name === '__new__' ? true : (state && state.active === name);
      bDel.style.display = (name === '__new__' || name === 'Default') ? 'none' : '';
      deleting = false; bDel.textContent = 'Delete';
    }
    function options(pick){
      sel.innerHTML = '';
      var names = state ? Object.keys(state.profiles) : ['Default'];
      names.forEach(function(n){
        var o = el('option', { value: n }, n + (state && state.active === n ? ' — in use' : ''));
        sel.appendChild(o);
      });
      sel.appendChild(el('option', { value: '__new__' }, '+ New printer profile…'));
      sel.value = (pick && (pick === '__new__' || names.indexOf(pick) >= 0)) ? pick : (activeName() || names[0]);
      fill(sel.value);
    }
    sel.onchange = function(){ fill(sel.value); msg(back, ''); };
    bClose.onclick = close;

    function read(){
      var p = { printer: fPrinter.el.value.trim(), material: fMaterial.el.value.trim() }, bad = null;
      FIELDS.forEach(function(f){
        if(bad) return;
        var v = num(nums[f[0]].value);
        if(v == null || isNaN(v)){ bad = f[1] + ': type a number.'; return; }
        if(v < f[2] || v > f[3]){ bad = f[1] + ': from ' + f[2] + ' to ' + f[3] + ' ' + f[5] + '.'; return; }
        p[f[0]] = v;
      });
      if(bad) return bad;
      p.bed_mm = [];
      beds.forEach(function(e){
        if(bad) return;
        var v = num(e.value);
        if(v == null || isNaN(v) || v < BED[0] || v > BED[1]){ bad = 'Bed size: three numbers from ' + BED[0] + ' to ' + BED[1] + ' mm.'; return; }
        p.bed_mm.push(v);
      });
      return bad || p;
    }
    bSave.onclick = function(){
      var name = sel.value === '__new__' ? fName.el.value.trim() : sel.value;
      if(!name){ msg(back, 'Give the new profile a name.', true); try{ fName.el.focus(); }catch(e){} return; }
      var p = read();
      if(typeof p === 'string'){ msg(back, p, true); return; }
      bSave.disabled = true;
      post({ name: name, profile: p, active: !!use.checked })
        .then(function(){
          options(name);
          msg(back, 'Saved “' + name + '”.' + (state.active === name ? ' Builds use it now.' : ''));
          log('fit_profile_saved', { name: name, active: state.active === name });
        }, function(e){ msg(back, e.message, true); })
        .then(function(){ bSave.disabled = false; });
    };
    bDel.onclick = function(){
      var name = sel.value;
      if(name === '__new__' || name === 'Default') return;
      if(!deleting){ deleting = true; bDel.textContent = 'Delete “' + name + '”? Click again'; return; }
      post({ name: name, delete: true })
        .then(function(){ options(); msg(back, 'Deleted “' + name + '”.'); }, function(e){ msg(back, e.message, true); });
    };
    bCoupon.onclick = function(){
      var pin = num(fPin.el.value), peg = num(fPeg.el.value);
      if(pin == null) pin = 5;
      if(peg == null) peg = 8;
      if(isNaN(pin) || pin < 3 || pin > 12){ msg(back, 'Pin size: from 3 to 12 mm.', true); return; }
      if(isNaN(peg) || peg < 3 || peg > 16){ msg(back, 'Peg size: from 3 to 16 mm.', true); return; }
      bCoupon.disabled = true; msg(back, 'Making the coupon…');
      fetch(apiUrl('api/fit/coupon'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                        body: JSON.stringify({ pin_mm: pin, peg_mm: peg }) })
        .then(function(r){
          if(!r.ok) return r.text().then(function(t){ throw new Error(t || ('The server said ' + r.status + '.')); });
          return r.blob().then(function(blob){
            save(blob, 'fit-coupon.stl');
            msg(back, 'Saved fit-coupon.stl — for a ' + pin + ' mm pin and a ' + peg + ' mm peg.');
            log('fit_coupon', { pin_mm: pin, peg_mm: peg, ok: true });
          });
        })
        .catch(function(e){ msg(back, String(e.message || e).replace(/^Invalid input:\s*/, ''), true); log('fit_coupon', { pin_mm: pin, peg_mm: peg, ok: false }); })
        .then(function(){ bCoupon.disabled = false; });
    };
    bWork.onclick = function(){
      var input = {};
      Object.keys(R).forEach(function(k){ input[k] = R[k].el.value; });
      var res = results(input);
      if(res.errors.length){ rOut.style.color = '#f0b9a6'; rOut.textContent = res.errors.join(' '); return; }
      var keys = Object.keys(res.values);
      if(!keys.length){ rOut.style.color = '#f0b9a6'; rOut.textContent = 'Type at least one reading from the coupon.'; return; }
      keys.forEach(function(k){ if(nums[k]) nums[k].value = String(res.values[k]); });
      rOut.style.color = '#9fe6c2';
      rOut.textContent = res.lines.join(' ') + ' Filled in above — press Save to keep it.';
      log('fit_results', { fields: keys });
    };

    document.body.appendChild(back);
    document.addEventListener('keydown', onKey, true);
    options();
    // Fresh numbers from the server, unless the user has already started typing.
    var typed = false;
    card.addEventListener('input', function(){ typed = true; });
    load(true).then(function(){
      if(document.getElementById('cal-fit') === back && !typed) options(sel.value);
    });
    try{ sel.focus(); }catch(e){}
    return back;
  }

  function save(blob, name){
    var a = document.createElement('a'); a.download = name; a.href = URL.createObjectURL(blob);
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function(){ URL.revokeObjectURL(a.href); }, 1500);
  }

  // ---- 📄 fit check (the Build panel) ----------------------------------------------------
  function defaultPaper(lang){
    if(lang == null){                         // the last paper chosen here, else the browser's language
      try{ var s = localStorage.getItem(PAPER_KEY); if(s === 'a4' || s === 'letter') return s; }catch(e){}
    }
    var l = String(lang != null ? lang : (navigator.language || '')).replace('_', '-');
    var region = (l.split('-')[1] || '').toUpperCase();
    return LETTER_REGIONS.indexOf(region) >= 0 ? 'letter' : 'a4';
  }
  // Holes each of Top/Side/End would carry: its own, and the hole pattern's on its target.
  function holeCounts(views){
    var n = {};
    ['top', 'side', 'end'].forEach(function(r){
      var v = views[r]; if(!v) return;
      n[r] = (!v.no_holes && Array.isArray(v.holes)) ? v.holes.length : 0;
    });
    var pt = views.pattern;
    if(pt && !pt.no_holes && Array.isArray(pt.holes) && n[pt.target || 'top'] != null) n[pt.target || 'top'] += pt.holes.length;
    return n;
  }
  function pickView(views){
    var n = holeCounts(views || {}), best = null;
    ['top', 'side', 'end'].forEach(function(r){ if(n[r] != null && (best == null || n[r] > n[best])) best = r; });
    return best;
  }
  var NAME = { top: 'Top', side: 'Side', end: 'End' };
  var PAPER_NAME = { a4: 'A4', letter: 'Letter' };
  var KIND_NAME = { pdf: 'hole template', plate: 'hole plate', svg: 'SVG' };

  function fitcheck(kind, opts){
    opts = opts || {};
    var P = window.CalibPart3D;
    if(!P || typeof P.body !== 'function') return Promise.resolve({ ok: false, status: 0, reason: 'The Build panel is not loaded.' });
    var b;
    try{ b = P.body(false); }catch(e){ return Promise.resolve({ ok: false, status: 0, reason: 'Assign an outline to a view first.' }); }
    var fc = { view: opts.view || 'top', kind: kind, paper: opts.paper || defaultPaper(), mirror: !!opts.mirror };
    b.fitcheck = fc;
    var ev = { view: fc.view, file: kind, paper: fc.paper, mirror: fc.mirror };   // not 'kind': that is the event's own
    return fetch(apiUrl('api/fitcheck'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })
      .then(function(r){
        if(!r.ok){
          return r.text().then(function(t){
            var reason = String(t || '').replace(/^Invalid input:\s*/, '').trim() || ('The server said ' + r.status + '.');
            if(/^\s*</.test(reason)) reason = 'The server could not make the fit check (' + r.status + ').';
            log('fitcheck', Object.assign(ev, { ok: false, status: r.status, reason: reason.slice(0, 160) }));
            return { ok: false, status: r.status, reason: reason };
          });
        }
        var info = {};
        try{ info = JSON.parse(r.headers.get('X-CamScan-Info') || '{}'); }catch(e){}
        var cd = r.headers.get('Content-Disposition') || '', m = /filename=([^;]+)/.exec(cd);
        var name = m ? m[1].trim().replace(/"/g, '') : 'hole-check.' + (kind === 'plate' ? 'stl' : kind);
        return r.blob().then(function(blob){
          save(blob, name);
          log('fitcheck', Object.assign(ev, { ok: true, status: r.status, holes: info.holes != null ? (Array.isArray(info.holes) ? info.holes.length : info.holes) : null,
                                              pages: info.pages || null }));
          return { ok: true, name: name, info: info };
        });
      }, function(e){
        log('fitcheck', Object.assign(ev, { ok: false, status: 0, reason: 'no server' }));
        return { ok: false, status: 0, reason: 'The fit check needs the server (' + (e && e.message || e) + ').' };
      });
  }
  function doneText(kind, res){
    var i = res.info || {}, bits = [];
    var nh = Array.isArray(i.holes) ? i.holes.length : i.holes;
    if(nh != null) bits.push(nh + ' hole' + (nh === 1 ? '' : 's'));
    if(kind === 'pdf' && i.pages) bits.push(i.pages + ' page' + (i.pages === 1 ? '' : 's') +
      (i.pages > 1 && Array.isArray(i.labels) ? ' (' + i.labels.join(', ') + ') — line up the marks where they overlap' : ''));
    if(i.skipped) bits.push(i.skipped + ' outside the part, left out');
    var out = '✓ Saved ' + esc(res.name) + (bits.length ? ' — ' + esc(bits.join(', ')) : '') + '.';
    if(kind === 'pdf') out += ' Print it at 100% (actual size) and check the 100 mm bar.';
    if(kind === 'plate') out += ' Print it flat; it takes minutes.';
    (i.warnings || []).slice(0, 4).forEach(function(w){ out += '<br>⚠️ ' + esc(w); });
    return out;
  }

  function checkSection(){
    var J = window.CalibJob;
    if(!J || typeof J.part !== 'function' || !window.CalibPart3D) return null;
    var views = (J.part() || {}).views || {};
    var counts = holeCounts(views), roles = Object.keys(counts);
    if(!roles.length) return null;
    var total = roles.reduce(function(s, r){ return s + counts[r]; }, 0);
    var BTN = 'min-height:42px;padding:6px 12px;border-radius:9px;cursor:pointer;background:#151a1f;color:#cfe6ee;' +
              'border:1px solid #29414c;font:600 13px Segoe UI,system-ui,sans-serif;';
    var SEL = 'min-height:38px;padding:6px 8px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;' +
              'font:14px Segoe UI,system-ui,sans-serif;';
    var wrap = el('details', { id: 'cal-fit-check' });
    wrap.style.cssText = 'margin:8px 0 0;padding:6px 10px;border:1px solid #22303a;border-radius:9px;font-size:13px;color:#cfe6ee;';
    if(total) wrap.open = true;
    var sum = el('summary', null, '📄 Check the holes before printing' + (total ? ' (' + total + ')' : ''));
    sum.style.cssText = 'cursor:pointer;font-weight:600;min-height:28px;line-height:28px;';
    wrap.appendChild(sum);
    var help = el('div', { id: 'cal-fit-check-help' }, 'Print the template at 100% and hold it against the part it bolts to — ' +
                  'or send it to the customer — before printing the whole part.');
    help.style.cssText = 'font-size:12px;color:#8ea3ad;line-height:1.45;margin:2px 0 6px;';
    wrap.appendChild(help);

    var row = el('div'); row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;';
    var vSel = el('select', { id: 'cal-fit-check-view', 'aria-label': 'Which view' }); vSel.style.cssText = SEL;
    roles.forEach(function(r){
      vSel.appendChild(el('option', { value: r }, NAME[r] + ' — ' + counts[r] + ' hole' + (counts[r] === 1 ? '' : 's')));
    });
    vSel.value = pickView(views);
    var pSel = el('select', { id: 'cal-fit-check-paper', 'aria-label': 'Paper' }); pSel.style.cssText = SEL;
    ['a4', 'letter'].forEach(function(k){ pSel.appendChild(el('option', { value: k }, PAPER_NAME[k])); });
    pSel.value = defaultPaper();
    pSel.onchange = function(){ try{ localStorage.setItem(PAPER_KEY, pSel.value); }catch(e){} };
    var mL = el('label'); mL.style.cssText = 'display:inline-flex;align-items:center;gap:6px;min-height:44px;cursor:pointer;font-size:12.5px;';
    var mir = el('input', { type: 'checkbox', id: 'cal-fit-check-mirror' });
    mL.append(mir, document.createTextNode('Mirror — for holding against the back face'));
    row.append(vSel, pSel, mL);
    wrap.appendChild(row);

    var acts = el('div'); acts.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;margin:8px 0 2px;';
    var st = el('div', { id: 'cal-fit-check-status', role: 'status' });
    st.style.cssText = 'font-size:12.5px;line-height:1.45;min-height:16px;margin:4px 0 2px;color:#9fb2bb;';
    [['pdf', '📄 1:1 hole template (PDF)', 'Paper, at true size, to hold against the mating part'],
     ['plate', '🖨 Hole plate (STL)', 'A thin plate with the holes: minutes to print, cheap to post'],
     ['svg', 'SVG', 'The same drawing in millimetres, for a laser or a drawing program']].forEach(function(k){
      var b = el('button', { type: 'button', id: 'cal-fit-check-' + k[0], title: k[2] }, k[1]); b.style.cssText = BTN;
      b.onclick = function(){
        var all = acts.querySelectorAll('button');
        Array.prototype.forEach.call(all, function(x){ x.disabled = true; });
        st.style.color = '#9fb2bb'; st.textContent = 'Making the ' + KIND_NAME[k[0]] + '…';
        fitcheck(k[0], { view: vSel.value, paper: pSel.value, mirror: mir.checked }).then(function(res){
          if(res.ok){ st.style.color = '#9fe6c2'; st.innerHTML = doneText(k[0], res); }
          else{ st.style.color = '#f0b9a6'; st.textContent = res.reason; }
          Array.prototype.forEach.call(all, function(x){ x.disabled = false; });
        });
      };
      acts.appendChild(b);
    });
    wrap.append(acts, st);
    return wrap;
  }

  window.CalibFit = { active: active, activeName: activeName, profiles: profiles, load: load, open: open, close: close,
                      save: function(name, profile, act){ return post({ name: name, profile: profile, active: act }); },
                      results: results, checkSection: checkSection, fitcheck: fitcheck,
                      defaultPaper: defaultPaper, pickView: pickView, holeCounts: holeCounts };

  function boot(){ load(); }
  if(document.readyState !== 'loading') boot(); else document.addEventListener('DOMContentLoaded', boot);
})();
