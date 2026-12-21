/* Diagnostics: what the user did on each photo, and what came of it, for reading back a run on
 * real photos. The server logs what it was asked and what it answered (event_log.py); this
 * logs the user's side — the scale and how it was set, traces started, tidy steps, undo, dots
 * removed, views assigned, errors on the page — and posts it to the server's log too.
 *
 * Settings → 🧾 Download diagnostics saves one file: this log, the server's recent events,
 * a summary of the job (no photos), the page's settings, and — if ticked — the whole job with
 * its photos, so the run can be reproduced exactly.
 *
 * Never photos (unless asked for in the download), file names or the brief's text.
 *
 * Every event carries job_id (the current CalibJob's id, or null). The job log adds
 * 'job_done' and 'fit_outcome' (calib.jobdone.js); tools/job_report.py reads them back.
 */
(function(){
  'use strict';
  var KEY = 'camscan.log', MAX = 500, buf = [], sentTo = 0;
  try{ buf = JSON.parse(localStorage.getItem(KEY) || '[]') || []; }catch(e){ buf = []; }
  if(!Array.isArray(buf)) buf = [];
  sentTo = buf.length;                                     // what an earlier page posted is posted

  function apiUrl(path){                                   // as calib.job.js: under Dash's path prefix
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path.replace(/^\//, '');
  }
  function small(v, d){
    d = d || 0;
    if(v == null || typeof v === 'boolean') return v;
    if(typeof v === 'number') return isFinite(v) ? Math.round(v * 10000) / 10000 : null;
    if(typeof v === 'string') return v.slice(0, 300);
    if(d > 3) return null;
    if(Array.isArray(v)) return v.slice(0, 30).map(function(x){ return small(x, d + 1); });
    if(typeof v === 'object'){ var o = {}; Object.keys(v).slice(0, 30).forEach(function(k){ o[k] = small(v[k], d + 1); }); return o; }
    return String(v).slice(0, 100);
  }
  function save(){ try{ localStorage.setItem(KEY, JSON.stringify(buf)); }catch(e){} }
  // The job each event belongs to (CalibJob's id), so tools/job_report.py can put a job's
  // traces, checks, 'job_done' and 'fit_outcome' together. A caller's own job_id wins.
  function jobId(){
    try{ var J = window.CalibJob; return (J && typeof J.id === 'function') ? (J.id() || null) : null; }catch(e){ return null; }
  }
  function add(kind, fields){
    var e = Object.assign({ t: new Date().toISOString(), kind: String(kind).slice(0, 40), job_id: jobId() }, small(fields || {}) || {});
    buf.push(e);
    if(buf.length > MAX){ var cut = buf.length - MAX; buf = buf.slice(cut); sentTo = Math.max(0, sentTo - cut); }
    save();
    return e;
  }
  function flush(){
    if(sentTo >= buf.length) return;
    var evs = buf.slice(sentTo), upto = buf.length;
    try{
      fetch(apiUrl('api/log'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ events: evs }) })
        .then(function(r){ if(r.ok) sentTo = Math.max(sentTo, upto); }, function(){});
    }catch(e){}
  }

  // ---- the user's side, from the overlay's own methods ------------------------------------
  function overlay(){ var el = document.querySelector('.cal-view'); return el && el.__overlay; }
  function wrap(o, name, fn){
    var orig = o[name];
    if(typeof orig !== 'function' || orig.__logged) return;
    var w = function(){ try{ fn.apply(o, arguments); }catch(e){} return orig.apply(o, arguments); };
    w.__logged = true;
    o[name] = w;
  }
  var seen = null;
  function hook(o){
    if(!o || o === seen || !o.img || !(o.img.naturalWidth > 0)) return;
    // The photo can load before its calibration JSON: logging then recorded no phone data
    // (lens, tilt, 'downsized') and never logged the photo again. Wait for the JSON.
    if(!o.data) return;
    seen = o;
    var el = document.querySelector('.cal-view');
    add('photo', { w: o.img.naturalWidth, h: o.img.naturalHeight, reopened: !!(el && el.getAttribute('data-job-reopened')),
                   calibrated: !!(o.isCalibrated && o.isCalibrated()), markers: ((o.data && o.data.markers) || []).length,
                   marker_usable: !!(o.data && o.data.calibration_usable !== false && (o.data.markers || []).length),
                   focal: o.data && o.data.camera ? o.data.camera.focal_source : null,
                   phone: (function(p){ return p ? { model: p.model || null, lens: p.lens_kind || null, f35: p.focal_35mm || null,
                                                      tilt: p.gravity_source || null, down_deg: p.level_deg, hint: p.role_hint || null,
                                                      capture: p.capture || null, warn: (p.warnings || []).map(function(w){ return w.code; }),
                                                      prov: p.provenance || null } : null; })(o.data && o.data.photo) });
    wrap(o, 'setManualScaleFromPixels', function(px, mm){ add('scale', { source: 'line', px: px, mm: mm, mm_per_px: mm / px }); });
    wrap(o, 'setManualRectScale', function(H, mpp, ref){ add('scale', { source: (ref && ref.kind) || 'rect', mm_per_px: mpp, tilt_deg: ref && ref.tilt_deg }); });
    wrap(o, 'clearManualScale', function(){ add('scale', { source: 'cleared' }); });
    wrap(o, 'setMarkerSizeMM', function(mm, mem){ add('scale', { source: 'marker', marker_mm: mm, remembered: !!mem }); });
    wrap(o, 'confirmDetectedMarker', function(mm){ add('scale', { source: 'marker_confirmed', marker_mm: mm }); });
    wrap(o, 'autoOutline', function(){ add('trace', {}); });          // the server logs how it came out
    wrap(o, 'armBoxTrace', function(){ add('tool', { name: 'draw_a_box' }); });
    wrap(o, 'addBackgroundTap', function(){ add('tool', { name: 'not_the_part' }); });
    wrap(o, 'drawByHand', function(){ add('tool', { name: 'draw_by_hand' }); });
    wrap(o, 'armFixArea', function(){ add('tool', { name: 'fix_one_area' }); });
    wrap(o, 'straightenSelected', function(mode, box, opts){ add('tidy', { mode: mode || 'straighten', box: !!box, auto: !!(opts && opts.auto) }); });
    wrap(o, 'symmetrizeSelected', function(axis){ add('tidy', { mode: 'symmetric', axis: axis }); });
    wrap(o, 'squareUp', function(ref){ add('tidy', { mode: 'square_up', reference: ref || 'auto' }); });
    wrap(o, 'undo', function(){ add('edit', { name: 'undo' }); });
    wrap(o, 'redo', function(){ add('edit', { name: 'redo' }); });
    wrap(o, 'removeVertexAt', function(){ add('edit', { name: 'dot_removed' }); });
    wrap(o, 'deleteSelected', function(){
      var a = o.ann && o.ann.items.find(function(x){ return x.id === o.ann.selectedId; });
      add('edit', { name: 'deleted', type: a ? a.type : null });
    });
  }
  function hookPart(){
    var P = window.CalibPart3D;
    if(P && !P.__logged && typeof P.assign === 'function'){
      var orig = P.assign;
      P.assign = function(role){ add('view', { role: role }); return orig.apply(P, arguments); };
      P.__logged = true;
    }
  }

  window.addEventListener('error', function(e){
    add('page_error', { message: e.message, at: (e.filename || '').split('/').pop() + ':' + e.lineno });
  });
  window.addEventListener('unhandledrejection', function(e){
    add('page_error', { message: String(e.reason && (e.reason.message || e.reason)).slice(0, 300), at: 'promise' });
  });

  // ---- Download diagnostics ----------------------------------------------------------------
  function settings(){
    var o = {};
    try{ for(var i = 0; i < localStorage.length; i++){ var k = localStorage.key(i);
      if(/^(camscan|calib)\./.test(k) && k !== KEY && !/job/i.test(k)) o[k] = String(localStorage.getItem(k)).slice(0, 80); } }catch(e){}
    return o;
  }
  function download(opts){
    opts = opts || {};
    flush();
    var J = window.CalibJob;
    var serverP = fetch(apiUrl('api/log/recent?n=1500')).then(function(r){ return r.json(); })
      .then(function(j){ return (j && j.ok) ? j.events : { unavailable: (j && j.error) || 'not available' }; }, function(){ return { unavailable: 'server not reached' }; });
    return serverP.then(function(server){
      var o = overlay();
      var out = {
        kind: 'camscan.diagnostics', version: 1, created: new Date().toISOString(),
        page: { userAgent: navigator.userAgent, screen: [screen.width, screen.height, window.devicePixelRatio || 1],
                viewport: [window.innerWidth, window.innerHeight], url_path: location.pathname },
        settings: settings(),
        on_screen: o && o.img ? { w: o.img.naturalWidth, h: o.img.naturalHeight, scale: o.getScaleInfo ? o.getScaleInfo() : null,
                                  measurements: o.getMeasurements ? o.getMeasurements().slice(0, 60) : [] } : null,
        job: (J && J.summary) ? J.summary() : null,
        page_events: buf.slice(),
        server_events: server
      };
      if(opts.photos && J && J.bundle) out.job_bundle = J.bundle();
      var blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
      var a = document.createElement('a');
      a.download = 'camscan-diagnostics-' + new Date().toISOString().slice(0, 16).replace(/[:T]/g, '-') + '.json';
      a.href = URL.createObjectURL(blob); a.click();
      setTimeout(function(){ URL.revokeObjectURL(a.href); }, 2000);
      add('diagnostics', { photos: !!opts.photos, bytes: blob.size });
      return out;
    });
  }

  window.CalibLog = { add: add, events: function(){ return buf.slice(); }, flush: flush, download: download,
                      clear: function(){ buf = []; sentTo = 0; save(); } };
  setInterval(function(){ hook(overlay()); hookPart(); }, 500);
  setInterval(flush, 4000);
  window.addEventListener('pagehide', flush);
})();
