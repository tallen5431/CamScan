/* Checks against the real thing: how far off CamScan's numbers are, and what the phone does.
 *
 * ✓ Real size — a length or a hole measured on the photo, against the same one measured with
 *   calipers or a tape. The diagnostics log gets both, the error, the ± the app claimed, and
 *   everything that went into the number: how the scale was set, whether and how the photo
 *   was squared up, the lens, the phone's tilt, the reference's size against the span. A
 *   handful of these say which way of working reads true on real photos. The same for the
 *   built 3D part: its size against the real part's.
 *
 * 📱 Phone check — what this phone and browser give CamScan: a secure page, the camera (and
 *   at what resolution), the tilt sensor, and a level test: flat on the table both ways round
 *   (which also measures the sensor's own offset, kept and taken off every tilt reading),
 *   upright, and sideways. Logged as one event, so Download diagnostics carries it.
 *
 * window.CalibCheck = { realSize(id), truthText(o, a), part(), phone() }
 */
(function(){
  'use strict';
  var ZERO_KEY = 'camscan.levelZero';

  function overlay(){ var el = document.querySelector('.cal-view'); return el && el.__overlay; }
  function log(kind, f){ try{ if(window.CalibLog) window.CalibLog.add(kind, f); }catch(e){} }
  function toast(msg, opts){ var o = overlay(); try{ return o && o._toast ? o._toast(msg, opts || {}) : (alert(msg), null); }catch(e){ return null; } }
  function U(o){ return (window.CalibUnits && window.CalibUnits.get) ? window.CalibUnits.get((o && o.opts && o.opts.units) || 'mm') : { label: 'mm', fromMM: function(v){ return v; }, toMM: function(v){ return v; } }; }
  function r2(v){ return Math.round(v * 100) / 100; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }

  // "52.1", "52,1", "52.1 mm", "2.05in", "5.2 cm" -> mm (a bare number is in `unit`).
  function parseLen(txt, unit){
    var m = String(txt || '').trim().replace(',', '.').match(/^(-?\d*\.?\d+)\s*(mm|cm|in|"|inch|inches)?$/i);
    if(!m) return null;
    var v = parseFloat(m[1]); if(!(v > 0) || !isFinite(v)) return null;
    var u = (m[2] || '').toLowerCase();
    if(u === 'mm') return v;
    if(u === 'cm') return v * 10;
    if(u === 'in' || u === '"' || u === 'inch' || u === 'inches') return v * 25.4;
    return unit.toMM(v);
  }

  // Everything that went into this photo's numbers, for the log.
  function context(o){
    var b = o.scaleBasis ? o.scaleBasis() : null, ref = o._manualRef || null, ph = (o.data && o.data.photo) || {};
    var cam = (o.data && o.data.camera) || {}, span = o.referenceSpanWarning ? o.referenceSpanWarning() : null;
    return { scale: b ? b.source : null, perspective: b ? !!b.perspective : null, ref_px: b ? r2(b.refPx || 0) : null,
             squared: ref && ref.kind === 'squared' ? { reference: ref.reference || null, tilt_deg: ref.tilt_deg, surface: ref.surface || null } : null,
             plane_mm: (o.featureHeightMM ? o.featureHeightMM() : o._featureHeightMM) || 0, marker_conf: (o.data && o.data.calibration_confidence) || null,
             focal: cam.focal_source || null, cam_tilt_deg: cam.tilt_deg != null ? cam.tilt_deg : null,
             span_ratio: span ? r2(span.ratio) : null,
             phone: { model: ph.model || null, lens: ph.lens_kind || null, f35: ph.focal_35mm || null, tilt: ph.gravity_source || null,
                      down_deg: ph.level_deg != null ? ph.level_deg : null, capture: ph.capture || null },
             img: o.img ? [o.img.naturalWidth, o.img.naturalHeight] : null,
             view: (window.CalibJob && window.CalibJob.currentLabel) ? window.CalibJob.currentLabel() : null };
  }

  // "✓ real 52.0 mm · 0.3 off (0.6%)" for a checked length or hole.
  function truthText(o, a){
    if(!a || !(a.truth_mm > 0) || !o || !o._readoutFor) return '';
    var rd = o._readoutFor(a); if(!rd || !(rd.mm > 0)) return '';
    var u = U(o), dp = u.label === 'mm' ? 1 : (u.label === 'cm' ? 2 : 3), d = rd.mm - a.truth_mm;
    return '✓ real ' + u.fromMM(a.truth_mm).toFixed(dp) + ' ' + u.label + ' · ' + (d >= 0 ? '+' : '−') + u.fromMM(Math.abs(d)).toFixed(dp) +
           ' (' + (d >= 0 ? '+' : '−') + Math.abs(100 * d / a.truth_mm).toFixed(1) + '%)';
  }

  function realSize(id){
    var o = overlay();
    if(!o || !o.ann) return false;
    var a = o.ann.items.find(function(x){ return id != null ? String(x.id) === String(id) : x.id === o.ann.selectedId; });
    if(!a || (a.type !== 'segment' && a.type !== 'circle')){
      toast('Select a length or a hole first (or measure one: two taps, or ⌀ round a hole).', { autoMs: 4000 }); return false;
    }
    var rd = o._readoutFor(a);
    if(!rd || !(rd.mm > 0)){ toast('Set the scale first — then this can be checked against the real size.', { autoMs: 4000 }); return false; }
    var u = U(o), dp = u.label === 'mm' ? 2 : 3, what = a.type === 'circle' ? 'diameter' : 'length';
    var ans = prompt('CamScan reads this ' + what + ' as ' + u.fromMM(rd.mm).toFixed(dp) + ' ' + u.label +
                     '.\nWhat is it really (calipers or a tape)? In ' + u.label + ' unless you type mm / cm / in:',
                     a.truth_mm > 0 ? u.fromMM(a.truth_mm).toFixed(dp) : '');
    if(ans == null) return false;
    var t = parseLen(ans, u);
    if(!t){ toast('Type a size, like 52.4 or 2.06 in.', { autoMs: 3000 }); return false; }
    if(t > rd.mm * 3 || t < rd.mm / 3){ if(!confirm('That is ' + (t > rd.mm ? 'over three times' : 'under a third of') + ' what the photo reads — use it anyway?')) return false; }
    a.truth_mm = t;
    var d = rd.mm - t, pct = 100 * d / t, pm = rd.pm || 0, within = pm > 0 ? Math.abs(d) <= pm : null;
    var px = a.type === 'segment' ? Math.hypot(a.b[0] - a.a[0], a.b[1] - a.a[1]) : 2 * a.radius;
    log('truth', Object.assign({ what: what, measured_mm: r2(rd.mm), true_mm: r2(t), err_mm: r2(d), err_pct: r2(pct),
                                 pm_mm: pm ? r2(pm) : null, within: within, px: r2(px), pts: a.type === 'circle' ? ((a.pts && a.pts.length >= 3) ? 3 : 2) : 2 },
                               context(o)));
    if(o.requestDraw) o.requestDraw();
    if(window.CalibJob && window.CalibJob.syncOpen) try{ window.CalibJob.syncOpen(); }catch(e){}
    var fmt = function(mm){ return u.fromMM(Math.abs(mm)).toFixed(dp); };
    toast('Real ' + fmt(t) + ' ' + u.label + ', CamScan read ' + fmt(rd.mm) + ': ' + (d >= 0 ? '+' : '−') + fmt(d) + ' ' + u.label +
          ' (' + (d >= 0 ? '+' : '−') + Math.abs(pct).toFixed(1) + '%)' +
          (within === true ? ' — inside the ± it gave (' + fmt(pm) + ').' : within === false ? ' — outside the ± it gave (' + fmt(pm) + '): worth sending the diagnostics.' : '.') +
          ' Kept in the diagnostics log.', { autoMs: 9000 });
    return { measured_mm: rd.mm, true_mm: t, err_pct: pct, within: within };
  }

  // The built part's size against the real part's, axis by axis.
  function part(){
    var P = window.CalibPart3D, info = P && P.lastInfo ? P.lastInfo() : null;
    var sz = info && info.size_mm;
    if(!sz){ toast('Build the part first (its preview), then check its size.', { autoMs: 3500 }); return false; }
    var shown = sz.map(function(v){ return Number(v).toFixed(1); }).join(' × ');
    var ans = prompt('The part comes out ' + shown + ' mm (length × width × height as built).\nThe real part, in the same order ' +
                     '(mm; leave a gap as - to skip one), e.g. 201 × 80 × -', '');
    if(ans == null) return false;
    var parts = String(ans).split(/[x×*,; ]+/).filter(function(s){ return s !== ''; });
    var real = [0, 1, 2].map(function(i){ var v = parseFloat(String(parts[i] || '').replace(',', '.')); return v > 0 && isFinite(v) ? v : null; });
    if(!real.some(function(v){ return v; })){ toast('Type the real sizes, like 201 × 80 × 41.', { autoMs: 3500 }); return false; }
    var errs = real.map(function(v, i){ return v ? r2(100 * (sz[i] - v) / v) : null; });
    var J = window.CalibJob, views = {};
    try{
      var pv = (J && J.part) ? J.part().views : {};
      Object.keys(pv).forEach(function(r){ var w = pv[r]; views[r] = { size_mm: w.size_mm, scale: w.scale || null, unscaled: !!w.unscaled }; });
    }catch(e){}
    log('truth_part', { built_mm: sz.map(r2), real_mm: real, err_pct: errs, part_kind: info.kind || null, wall_mm: info.wall_mm || null,
                        fits: (info.fits || []).map(function(f){ return { view: f.view, axis: f.axis, pct: f.pct }; }).slice(0, 6),
                        views: views, opts: (J && J.part) ? J.part().opts : null });
    var names = ['length', 'width', 'height'];
    toast('Against the real part: ' + errs.map(function(e, i){ return e == null ? null : names[i] + ' ' + (e >= 0 ? '+' : '−') + Math.abs(e).toFixed(1) + '%'; })
          .filter(Boolean).join(', ') + '. Kept in the diagnostics log.', { autoMs: 9000 });
    return { err_pct: errs };
  }

  // ---- 📱 Phone check ------------------------------------------------------------------
  var pc = null;
  var PCSS =
    '#cal-phonecheck{position:fixed;inset:0;z-index:125;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center;}' +
    '#cal-phonecheck .pc-card{width:min(440px,calc(100vw - 20px));max-height:calc(100vh - 20px);overflow:auto;background:#0f1418;' +
    'border:1px solid #29414c;border-radius:14px;padding:14px;color:#dfe9ee;font:13.5px/1.45 Segoe UI,system-ui,sans-serif;}' +
    '#cal-phonecheck h3{margin:0 0 8px;font-size:16px;}' +
    '#cal-phonecheck .pc-row{display:flex;gap:8px;align-items:flex-start;padding:5px 0;border-bottom:1px solid #1b262d;}' +
    '#cal-phonecheck .pc-row .k{flex:1;} #cal-phonecheck .ok{color:#9fe6c2;} #cal-phonecheck .no{color:#f3c969;} #cal-phonecheck .mut{color:#9fb2bb;font-size:12px;}' +
    '#cal-phonecheck button{min-height:42px;border-radius:9px;border:1px solid #29414c;background:#151c21;color:#cfe6ee;' +
    'font:600 13px Segoe UI,system-ui,sans-serif;cursor:pointer;padding:6px 12px;}' +
    '#cal-phonecheck button.prim{background:#00d4ff;color:#000;border-color:#00d4ff;}' +
    '#cal-phonecheck .pc-step{margin:10px 0;padding:10px;border:1px solid #23414a;border-radius:10px;background:#0b1013;}' +
    '#cal-phonecheck .pc-acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;}';

  var STEPS = [
    { key: 'flat1', text: 'Lay the phone flat on the table, screen up, and keep your hand off it.' },
    { key: 'flat2', text: 'Turn it round end for end (the top where the bottom was), still flat, on the same spot.' },
    { key: 'upright', text: 'Hold it upright in portrait, as for a photo of a part\'s side.' },
    { key: 'land', text: 'Turn it sideways (landscape), upright, as for a wide side photo. Let the screen turn if it does.' }
  ];

  function zero(){
    try{ var z = JSON.parse(localStorage.getItem(ZERO_KEY) || 'null'); if(z && isFinite(z.beta) && isFinite(z.gamma)) return z; }catch(e){}
    return null;
  }
  function screenAngle(){
    try{ if(screen.orientation && typeof screen.orientation.angle === 'number') return screen.orientation.angle; }catch(e){}
    return typeof window.orientation === 'number' ? window.orientation : 0;
  }
  function onOri(e){ if(pc && e.beta != null && e.gamma != null){ pc.last = { beta: +e.beta, gamma: +e.gamma, t: Date.now() }; if(pc.rec) pc.rec.push(pc.last); } }

  function phone(){
    if(pc) return;
    if(!document.getElementById('cal-phonecheck-css')){ var s = document.createElement('style'); s.id = 'cal-phonecheck-css'; s.textContent = PCSS; document.head.appendChild(s); }
    pc = { env: null, cam: null, steps: {}, k: 0, motion: 'unknown', last: null, rec: null, root: null };
    var root = document.createElement('div'); root.id = 'cal-phonecheck';
    root.innerHTML = '<div class="pc-card" role="dialog" aria-label="Phone check"><h3>📱 Phone check</h3><div class="pc-env"></div>' +
                     '<div class="pc-step"></div><div class="pc-photo"></div><div class="pc-acts">' +
                     '<button type="button" data-p="close">Close</button><span style="flex:1"></span>' +
                     '<button type="button" data-p="save" class="prim">Save to diagnostics</button></div></div>';
    root.addEventListener('click', onClick);
    document.body.appendChild(root);
    pc.root = root;
    var sec = !!window.isSecureContext, md = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    pc.env = { secure: sec, camera_api: md, orientation_api: typeof window.DeviceOrientationEvent !== 'undefined',
               ios_permission: !!(window.DeviceOrientationEvent && typeof DeviceOrientationEvent.requestPermission === 'function'),
               image_capture: typeof window.ImageCapture !== 'undefined', wake_lock: !!(navigator.wakeLock),
               screen_angle: screenAngle(), dpr: window.devicePixelRatio || 1, ua: navigator.userAgent.slice(0, 200),
               protocol: location.protocol };
    window.addEventListener('deviceorientation', onOri);
    render();
  }
  function close(){
    window.removeEventListener('deviceorientation', onOri);
    if(pc && pc.root) pc.root.remove();
    pc = null;
  }

  function start(){
    var perm = Promise.resolve('granted');
    try{ if(pc.env.ios_permission) perm = DeviceOrientationEvent.requestPermission().catch(function(){ return 'denied'; }); }catch(e){}
    perm.then(function(p){ if(!pc) return; pc.motion = p; render(); });
    if(pc.env.secure && pc.env.camera_api){
      pc.cam = { state: 'opening' }; render();
      navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 4032 }, height: { ideal: 3024 } } })
        .then(function(stream){
          var tr = stream.getVideoTracks()[0], st = {}, cap = {};
          try{ st = tr.getSettings(); }catch(e){}
          try{ cap = tr.getCapabilities ? tr.getCapabilities() : {}; }catch(e){}
          var done = function(photo){
            stream.getTracks().forEach(function(t){ t.stop(); });
            if(!pc) return;
            pc.cam = { state: 'ok', w: st.width || null, h: st.height || null, facing: st.facingMode || null,
                       max_w: cap.width && cap.width.max || null, max_h: cap.height && cap.height.max || null,
                       torch: !!cap.torch, zoom: cap.zoom ? [cap.zoom.min, cap.zoom.max] : null, photo: photo || null };
            render();
          };
          // The full-resolution still, where the browser has one (Android Chrome).
          if(window.ImageCapture){
            try{
              new ImageCapture(tr).getPhotoCapabilities().then(function(pcap){
                done({ max_w: pcap.imageWidth && pcap.imageWidth.max || null, max_h: pcap.imageHeight && pcap.imageHeight.max || null });
              }, function(){ done(null); });
            }catch(e){ done(null); }
          }else done(null);
        }, function(err){ if(pc){ pc.cam = { state: 'refused', error: String(err && (err.name || err.message)) }; render(); } });
    }
    pc.k = 0; render();
  }

  function record(){
    var step = STEPS[pc.k]; if(!step) return;
    pc.rec = []; pc.busy = true; render();
    setTimeout(function(){
      if(!pc) return;
      var rs = pc.rec || []; pc.rec = null; pc.busy = false;
      if(rs.length < 3){ pc.steps[step.key] = { none: true }; pc.k++; render(); return; }
      var mean = function(k){ return rs.reduce(function(s, r){ return s + r[k]; }, 0) / rs.length; };
      var sd = function(k, m){ return Math.sqrt(rs.reduce(function(s, r){ return s + (r[k] - m) * (r[k] - m); }, 0) / rs.length); };
      var b = mean('beta'), g = mean('gamma');
      var res = { beta: r2(b), gamma: r2(g), sd: r2(Math.max(sd('beta', b), sd('gamma', g))), n: rs.length, angle: screenAngle() };
      var C = window.CalibCapture;
      if(C && C.gravityFrom){
        var gv = C.gravityFrom(b - ((zero() && step.key !== 'flat1' && step.key !== 'flat2') ? zero().beta : 0),
                               g - ((zero() && step.key !== 'flat1' && step.key !== 'flat2') ? zero().gamma : 0), res.angle);
        res.g = gv.map(r2);
      }
      pc.steps[step.key] = res;
      if(step.key === 'flat2' && pc.steps.flat1 && !pc.steps.flat1.none){
        // Turned end for end, the table's slope changes sign and the sensor's offset does not.
        var f1 = pc.steps.flat1, zb = (f1.beta + res.beta) / 2, zg = (f1.gamma + res.gamma) / 2;
        pc.zero = { beta: r2(zb), gamma: r2(zg), slope: r2(Math.hypot((f1.beta - res.beta) / 2, (f1.gamma - res.gamma) / 2)) };
        if(Math.abs(zb) < 5 && Math.abs(zg) < 5){
          try{ localStorage.setItem(ZERO_KEY, JSON.stringify({ beta: zb, gamma: zg, t: new Date().toISOString() })); }catch(e){}
          pc.zero.saved = true;
        }
      }
      pc.k++; render();
    }, 1200);
  }

  function verdict(key, r){
    if(!r) return '';
    if(r.none) return '<span class="no">no tilt reading</span>';
    var g = r.g || [0, 0, 0], ok, txt;
    if(key === 'flat1' || key === 'flat2'){
      var off = Math.hypot(r.beta, r.gamma);
      ok = off < 4; txt = off.toFixed(1) + '° off flat';
    }else if(key === 'upright'){
      ok = Math.abs(g[1]) > 0.96; txt = ok ? 'reads upright' : 'reads ' + JSON.stringify(g);
    }else{
      ok = Math.abs(g[1]) > 0.96 || (r.angle === 0 && Math.abs(g[0]) > 0.96);
      txt = Math.abs(g[1]) > 0.96 ? 'reads upright (screen turned ' + r.angle + '°)'
          : (r.angle === 0 && Math.abs(g[0]) > 0.96) ? 'reads on its side, screen not turned (rotation lock) — fine'
          : 'reads ' + JSON.stringify(g) + ' at screen ' + r.angle + '° — the level is wrong sideways: please send the diagnostics';
    }
    return '<span class="' + (ok ? 'ok' : 'no') + '">' + (ok ? '✓ ' : '⚠ ') + esc(txt) + '</span>' + (r.sd > 1 ? ' <span class="mut">(it moved: ±' + r.sd + '°)</span>' : '');
  }

  function render(){
    if(!pc) return;
    var e = pc.env, row = function(k, v, ok){ return '<div class="pc-row"><span class="k">' + k + '</span><span class="' + (ok ? 'ok' : 'no') + '">' + v + '</span></div>'; };
    var cam = pc.cam;
    pc.root.querySelector('.pc-env').innerHTML =
      row('Secure page (https)', e.secure ? '✓ yes' : '✗ no — camera and level need https', e.secure) +
      row('Tilt sensor', pc.last ? '✓ reading' : !e.orientation_api ? '✗ none' : pc.motion === 'denied' ? '✗ refused' : (e.secure ? 'not reading yet' : '✗ needs https'), !!pc.last) +
      row('Camera', !cam ? (e.camera_api ? 'not opened yet' : '✗ not available here') : cam.state === 'opening' ? 'opening…' : cam.state === 'refused' ? '✗ refused (' + esc(cam.error) + ')'
          : '✓ ' + cam.w + '×' + cam.h + (cam.max_w ? ' (up to ' + cam.max_w + '×' + cam.max_h + ')' : '') + (cam.photo && cam.photo.max_w ? ' · stills ' + cam.photo.max_w + '×' + cam.photo.max_h : '') +
            (cam.torch ? ' · torch' : ''), cam && cam.state === 'ok') +
      (zero() ? row('Level offset kept', zero().beta.toFixed(2) + '°, ' + zero().gamma.toFixed(2) + '°', true) : '');
    var st = pc.root.querySelector('.pc-step');
    if(!pc.started){
      st.innerHTML = '<div>Checks the camera, then a level test in four steps (about a minute). ' + (e.secure ? '' : '<span class="no">This page is not https, so only part of it can run.</span>') +
                     '</div><div class="pc-acts"><button type="button" data-p="start" class="prim">Start</button></div>';
    }else{
      var done = STEPS.map(function(s, i){ var r = pc.steps[s.key]; return r ? '<div class="pc-row"><span class="k">' + (i + 1) + '. ' + esc(s.text.split(',')[0]) + '</span>' + verdict(s.key, r) + '</div>' : ''; }).join('');
      var zline = pc.zero ? '<div class="mut">Sensor offset ' + Math.hypot(pc.zero.beta, pc.zero.gamma).toFixed(2) + '°' + (pc.zero.saved ? ' — kept, and taken off every tilt from now on' : ' — too big to trust, not kept') +
                            '; your table slopes ' + pc.zero.slope.toFixed(2) + '°.</div>' : '';
      var cur = STEPS[pc.k];
      st.innerHTML = done + zline + (cur ? '<div style="margin-top:8px;"><b>Step ' + (pc.k + 1) + ' of 4.</b> ' + esc(cur.text) + '</div><div class="pc-acts">' +
                     '<button type="button" data-p="rec" class="prim"' + (pc.busy ? ' disabled' : '') + '>' + (pc.busy ? 'Hold still…' : 'Record') + '</button>' +
                     '<button type="button" data-p="skip">Skip</button></div>' : '<div class="ok" style="margin-top:8px;">Done — save it to the diagnostics.</div>');
    }
    var o = overlay(), ph = o && o.data && o.data.photo;
    pc.root.querySelector('.pc-photo').innerHTML = '<div class="pc-step"><b>The photo on screen</b><br>' + (!ph ? '<span class="mut">No photo open. Upload one straight from the camera roll, then run this again to see what it carries.</span>'
      : esc([ph.model || 'phone unknown', ph.lens_kind ? ph.lens_kind + ' lens' + (ph.focal_35mm ? ' (' + ph.focal_35mm + ' mm equiv.)' : '') : 'no lens data',
             ph.gravity_source ? 'tilt recorded (' + ph.gravity_source + ', ' + ph.level_deg + '° off straight down)' : 'no tilt recorded',
             (o.data.camera && o.data.camera.focal_source === 'exif') ? 'focal length from the photo' : 'focal length assumed'].join(' · '))) + '</div>';
  }

  function onClick(ev){
    var b = ev.target.closest('button'); if(!b || b.disabled || !pc) return;
    var p = b.getAttribute('data-p');
    if(p === 'close') return close();
    if(p === 'start'){ pc.started = true; return start(); }
    if(p === 'rec') return record();
    if(p === 'skip'){ pc.steps[STEPS[pc.k].key] = null; pc.k++; return render(); }
    if(p === 'save'){
      var o = overlay(), ph = o && o.data && o.data.photo;
      log('phone_check', { env: pc.env, motion: pc.motion, reading: !!pc.last, camera: pc.cam, steps: pc.steps, zero: pc.zero || null,
                           photo: ph ? { model: ph.model, lens: ph.lens_kind, f35: ph.focal_35mm, tilt: ph.gravity_source, down_deg: ph.level_deg,
                                         focal: o.data.camera ? o.data.camera.focal_source : null } : null });
      if(window.CalibLog && window.CalibLog.flush) window.CalibLog.flush();
      close();
      toast('Phone check saved — it goes in 🧾 Download diagnostics (Settings).', { autoMs: 5000 });
    }
  }

  // Entry on the landing page, beside 📷 Camera + level.
  function ensureLanding(){
    if(!document.querySelector('.landing-card') || document.getElementById('cal-landing-phonecheck')) return;
    var cam = document.getElementById('cal-landing-camera'); if(!cam) return;
    var a = document.createElement('button'); a.type = 'button'; a.id = 'cal-landing-phonecheck';
    a.textContent = '📱 Phone check — camera, level, what your photos carry';
    a.style.cssText = 'margin-top:6px;width:100%;min-height:40px;background:none;border:none;color:#7fd8ef;font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;text-decoration:underline;';
    a.onclick = phone;
    cam.parentNode.insertBefore(a, cam.nextSibling);
  }

  window.CalibCheck = { realSize: realSize, truthText: truthText, part: part, phone: phone, closePhone: close, zero: zero, _parseLen: parseLen };
  function boot(){ ensureLanding(); setInterval(ensureLanding, 700); }
  if(document.readyState !== 'loading') boot(); else document.addEventListener('DOMContentLoaded', boot);
})();
