/* The light job log, and the customer photo guide's links.
 *
 * ✅ Job done (the 3D part's bar, calib.part3d.js) opens a small card: what kind of job it was,
 * the minutes still spent in Fusion, how many test parts went to the customer, what still had
 * to be added by hand, and a note -> one 'job_done' event in the diagnostics log. Its Fit
 * result part logs one 'fit_outcome' per interface (mounting holes, a clip, a bore...): fits,
 * tight, loose, or reprinted. Both carry job_id (CalibJob's id). After about ten real jobs,
 * tools/job_report.py reads the downloaded diagnostics and says where the time still goes.
 *
 *   job_done    { job_id, job_type, fusion_min, test_parts (0 | 1 | 2 = two or more),
 *                 still_needed: ['holes', 'bosses', ...], note }
 *   fit_outcome { job_id, interface, result: 'fits'|'tight'|'loose'|'reprinted', note }
 *
 * 📋 Customer photo guide: a link to /guide (served by app.py, photo_guide.py) and a Copy link
 * button that copies its absolute address, on the landing card and in Settings.
 */
(function(){
  'use strict';

  var JOB_TYPES = ['cover', 'bracket', 'clip', 'knob/cap', 'adapter', 'insert', 'trim', 'other'];
  var NEEDS = [['holes', 'holes'], ['bosses', 'bosses'], ['fillets', 'fillets'], ['fit', 'fit'],
               ['orientation', 'orientation'], ['split', 'split'], ['reshape', 'reshape'], ['other', 'other']];
  var INTERFACES = ['mounting holes', 'clip', 'bore', 'peg', 'outline', 'snap fit', 'thread'];
  var RESULTS = [['fits', 'Fits'], ['tight', 'Tight'], ['loose', 'Loose'], ['reprinted', 'Reprinted']];
  var LAST_TYPE = 'camscan.jobdone.type';

  function apiUrl(path){                                   // as calib.job.js: under Dash's path prefix
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path.replace(/^\//, '');
  }
  function jobId(){
    try{ var J = window.CalibJob; return (J && typeof J.id === 'function') ? (J.id() || null) : null; }catch(e){ return null; }
  }
  function log(kind, f){
    var L = window.CalibLog;
    if(!L || typeof L.add !== 'function') return null;
    var e = L.add(kind, f);
    try{ if(L.flush) L.flush(); }catch(x){}
    return e;
  }

  var toastTimer = null;
  function toast(msg){
    var t = document.getElementById('cal-jd-toast');
    if(!t){
      t = document.createElement('div'); t.id = 'cal-jd-toast'; t.setAttribute('role', 'status');
      t.style.cssText = 'position:fixed;left:50%;bottom:22px;transform:translateX(-50%);z-index:140;max-width:min(520px,calc(100vw - 24px));' +
        'padding:10px 14px;border-radius:10px;background:#12301f;border:1px solid #2f7a4f;color:#d7f5e3;' +
        'font:14px/1.4 Segoe UI,system-ui,sans-serif;box-shadow:0 10px 30px rgba(0,0,0,.5);text-align:center;';
      document.body.appendChild(t);
    }
    t.textContent = msg; t.style.display = 'block';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function(){ t.style.display = 'none'; }, 4500);
  }

  // ---- ✅ Job done ---------------------------------------------------------------------
  var CSS =
    '#cal-jobdone{position:fixed;inset:0;z-index:130;background:rgba(0,0,0,.6);display:flex;align-items:center;justify-content:center;}' +
    '#cal-jobdone .jd-card{width:min(460px,calc(100vw - 20px));max-height:calc(100vh - 20px);overflow:auto;background:#0f1418;box-sizing:border-box;' +
    'border:1px solid #29414c;border-radius:14px;padding:14px 16px;color:#dfe9ee;font:13.5px/1.45 Segoe UI,system-ui,sans-serif;}' +
    '#cal-jobdone h3{margin:0 0 4px;font-size:16px;}#cal-jobdone h4{margin:14px 0 6px;font-size:14px;}' +
    '#cal-jobdone .jd-sub{color:#8ea3ad;font-size:12.5px;margin:0 0 10px;}' +
    '#cal-jobdone label.jd-f{display:block;margin:8px 0 4px;color:#b8c9d1;font-size:12.5px;}' +
    '#cal-jobdone input[type=text],#cal-jobdone input[type=number]{width:100%;box-sizing:border-box;min-height:40px;padding:6px 10px;' +
    'border-radius:8px;background:#0b1013;color:#eef;border:1px solid #29414c;font:inherit;}' +
    '#cal-jobdone .jd-seg{display:flex;flex-wrap:wrap;gap:6px;}' +
    '#cal-jobdone .jd-seg button{min-height:40px;min-width:48px;padding:4px 12px;border-radius:8px;background:#151c21;color:#cfe6ee;' +
    'border:1px solid #29414c;cursor:pointer;font:inherit;}' +
    '#cal-jobdone .jd-seg button[aria-pressed=true]{background:#00d4ff;color:#000;border-color:#00d4ff;font-weight:700;}' +
    '#cal-jobdone .jd-checks{display:flex;flex-wrap:wrap;gap:4px 14px;}' +
    '#cal-jobdone .jd-checks label{display:inline-flex;align-items:center;gap:5px;min-height:32px;cursor:pointer;}' +
    '#cal-jobdone .jd-act{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end;margin-top:12px;}' +
    '#cal-jobdone .jd-act button{min-height:42px;padding:6px 14px;border-radius:9px;cursor:pointer;font:600 13.5px Segoe UI,system-ui,sans-serif;' +
    'background:#151c21;color:#cfe6ee;border:1px solid #29414c;}' +
    '#cal-jobdone .jd-act button.prim{background:#00d4ff;color:#000;border:none;}' +
    '#cal-jobdone hr{border:none;border-top:1px solid #22303a;margin:14px 0 0;}';

  function seg(id, items){
    var w = document.createElement('div'); w.className = 'jd-seg'; w.id = id; w.setAttribute('role', 'group');
    items.forEach(function(it){
      var b = document.createElement('button'); b.type = 'button'; b.textContent = it[1]; b.setAttribute('data-v', it[0]);
      b.setAttribute('aria-pressed', 'false');
      b.onclick = function(){
        var on = b.getAttribute('aria-pressed') !== 'true';
        Array.prototype.forEach.call(w.querySelectorAll('button'), function(x){ x.setAttribute('aria-pressed', 'false'); });
        if(on) b.setAttribute('aria-pressed', 'true');
      };
      w.appendChild(b);
    });
    return w;
  }
  function segVal(w){ var b = w && w.querySelector('button[aria-pressed=true]'); return b ? b.getAttribute('data-v') : null; }
  function segClear(w){ Array.prototype.forEach.call(w.querySelectorAll('button'), function(x){ x.setAttribute('aria-pressed', 'false'); }); }
  function datalist(id, items){
    var d = document.createElement('datalist'); d.id = id;
    items.forEach(function(v){ var o = document.createElement('option'); o.value = v; d.appendChild(o); });
    return d;
  }
  function text(id, ph, list, max){
    var i = document.createElement('input'); i.type = 'text'; i.id = id; i.placeholder = ph || ''; i.maxLength = max || 300;
    if(list) i.setAttribute('list', list);
    return i;
  }
  function flabel(txt, forId){ var l = document.createElement('label'); l.className = 'jd-f'; l.textContent = txt; if(forId) l.htmlFor = forId; return l; }
  function clean(s, n){ return String(s == null ? '' : s).replace(/\s+/g, ' ').trim().slice(0, n || 300); }

  // What the Fit result part holds, or null when nothing is chosen there; a string when it is
  // half filled (the reason, for the toast).
  function readFit(back){
    var res = segVal(back.querySelector('#cal-jd-fit')), iface = clean(back.querySelector('#cal-jd-iface').value, 60);
    var note = clean(back.querySelector('#cal-jd-fitnote').value);
    if(!res && !iface && !note) return null;
    if(!res) return 'Choose how it fitted: fits, tight, loose or reprinted.';
    return { job_id: jobId(), interface: iface || 'part', result: res, note: note || null };
  }
  function logFit(f){
    if(!f || RESULTS.every(function(r){ return r[0] !== f.result; })) return null;
    return log('fit_outcome', { job_id: f.job_id || jobId(), interface: clean(f.interface, 60) || 'part', result: f.result, note: f.note ? clean(f.note) : null });
  }
  function logDone(f){
    f = f || {};
    var mins = f.fusion_min == null || f.fusion_min === '' ? null : Number(f.fusion_min);
    if(mins != null && !(isFinite(mins) && mins >= 0 && mins <= 1440)) mins = null;
    var tp = f.test_parts == null || f.test_parts === '' ? null : Math.max(0, Math.min(2, Math.round(Number(f.test_parts))));
    if(tp != null && !isFinite(tp)) tp = null;
    var allowed = NEEDS.map(function(n){ return n[0]; });
    var needed = (Array.isArray(f.still_needed) ? f.still_needed : []).filter(function(n){ return allowed.indexOf(n) >= 0; });
    return log('job_done', { job_id: f.job_id || jobId(), job_type: clean(f.job_type, 40) || 'other',
                             fusion_min: mins == null ? null : Math.round(mins), test_parts: tp,
                             still_needed: needed, note: f.note ? clean(f.note) : null });
  }

  function close(){
    var b = document.getElementById('cal-jobdone');
    if(b && b.parentNode) b.parentNode.removeChild(b);
    document.removeEventListener('keydown', onKey, true);
  }
  function onKey(e){ if(e.key === 'Escape'){ e.stopPropagation(); close(); } }

  function open(){
    close();
    if(!document.getElementById('cal-jobdone-style')){
      var st = document.createElement('style'); st.id = 'cal-jobdone-style'; st.textContent = CSS; document.head.appendChild(st);
    }
    var back = document.createElement('div'); back.id = 'cal-jobdone';
    back.setAttribute('role', 'dialog'); back.setAttribute('aria-modal', 'true'); back.setAttribute('aria-label', 'Job done');
    back.addEventListener('click', function(e){ if(e.target === back) close(); });
    var card = document.createElement('div'); card.className = 'jd-card'; back.appendChild(card);

    var h = document.createElement('h3'); h.textContent = '✅ Job done';
    var sub = document.createElement('p'); sub.className = 'jd-sub';
    sub.textContent = 'How this job went, for your own records. It goes in 🧾 Download diagnostics.';
    card.append(h, sub, datalist('cal-jd-types', JOB_TYPES), datalist('cal-jd-ifaces', INTERFACES));

    var type = text('cal-jd-type', 'e.g. cover, bracket, clip', 'cal-jd-types', 40);
    try{ type.value = sessionStorage.getItem(LAST_TYPE) || ''; }catch(e){}
    card.append(flabel('What kind of job', 'cal-jd-type'), type);

    var mins = document.createElement('input'); mins.type = 'number'; mins.id = 'cal-jd-fusion'; mins.min = '0'; mins.max = '1440'; mins.step = '1';
    mins.inputMode = 'numeric'; mins.placeholder = 'minutes, 0 if none';
    card.append(flabel('Minutes still spent in Fusion', 'cal-jd-fusion'), mins);

    card.append(flabel('Test parts sent to the customer'), seg('cal-jd-tests', [['0', '0'], ['1', '1'], ['2', '2+']]));

    card.append(flabel('Still had to add by hand'));
    var checks = document.createElement('div'); checks.className = 'jd-checks'; checks.id = 'cal-jd-needs';
    NEEDS.forEach(function(n){
      var l = document.createElement('label'); var c = document.createElement('input'); c.type = 'checkbox'; c.value = n[0];
      c.setAttribute('data-need', n[0]); l.append(c, document.createTextNode(n[1])); checks.appendChild(l);
    });
    card.appendChild(checks);
    var note = text('cal-jd-note', 'anything worth remembering');
    card.append(flabel('Note', 'cal-jd-note'), note);

    card.appendChild(document.createElement('hr'));
    var h4 = document.createElement('h4'); h4.textContent = 'Fit result';
    var fsub = document.createElement('p'); fsub.className = 'jd-sub';
    fsub.textContent = 'Once the customer tried it: one line per thing that has to fit.';
    var iface = text('cal-jd-iface', 'e.g. mounting holes', 'cal-jd-ifaces', 60);
    card.append(h4, fsub, flabel('What has to fit', 'cal-jd-iface'), iface, flabel('How it fitted'), seg('cal-jd-fit', RESULTS),
                flabel('Note', 'cal-jd-fitnote'), text('cal-jd-fitnote', 'e.g. needed 1 mm more slot'));

    var act = document.createElement('div'); act.className = 'jd-act';
    var bFit = document.createElement('button'); bFit.type = 'button'; bFit.id = 'cal-jd-fitsave'; bFit.textContent = 'Save fit result';
    var bClose = document.createElement('button'); bClose.type = 'button'; bClose.id = 'cal-jd-close'; bClose.textContent = 'Close';
    var bSave = document.createElement('button'); bSave.type = 'button'; bSave.id = 'cal-jd-save'; bSave.className = 'prim'; bSave.textContent = 'Save job done';
    act.append(bFit, bClose, bSave);
    card.appendChild(act);

    bClose.onclick = close;
    bFit.onclick = function(){
      var f = readFit(back);
      if(!f){ toast('Type what has to fit and choose how it fitted.'); return; }
      if(typeof f === 'string'){ toast(f); return; }
      logFit(f);
      toast('Fit result saved: ' + f.interface + ' — ' + f.result + '.');
      iface.value = ''; back.querySelector('#cal-jd-fitnote').value = ''; segClear(back.querySelector('#cal-jd-fit'));
    };
    bSave.onclick = function(){
      var jt = clean(type.value, 40);
      if(!jt){ toast('Say what kind of job it was (cover, bracket, clip…).'); try{ type.focus(); }catch(e){} return; }
      var mv = String(mins.value).trim(), m = mv === '' ? null : Number(mv);
      if(m != null && !(isFinite(m) && m >= 0 && m <= 1440)){ toast('Minutes in Fusion: a number from 0 to 1440, or leave it empty.'); return; }
      var f = readFit(back);
      if(typeof f === 'string'){ toast(f); return; }
      var tp = segVal(back.querySelector('#cal-jd-tests'));
      logDone({ job_type: jt, fusion_min: m, test_parts: tp == null ? null : Number(tp),
                still_needed: Array.prototype.map.call(checks.querySelectorAll('input:checked'), function(c){ return c.value; }),
                note: note.value });
      if(f) logFit(f);
      try{ sessionStorage.setItem(LAST_TYPE, jt); }catch(e){}
      close();
      toast('Job logged' + (f ? ', with its fit result' : '') + ' — thanks. It goes in 🧾 Download diagnostics.');
    };

    document.body.appendChild(back);
    document.addEventListener('keydown', onKey, true);
    try{ type.focus(); }catch(e){}
    return back;
  }

  window.CalibJobDone = { open: open, close: close, logDone: logDone, logFit: logFit,
                          jobTypes: JOB_TYPES.slice(), needs: NEEDS.map(function(n){ return n[0]; }) };

  // ---- 📋 Customer photo guide ------------------------------------------------------------
  function guideUrl(){
    try{ return new URL(apiUrl('guide'), location.href).href; }catch(e){ return location.origin + '/guide'; }
  }
  function copyText(s){
    if(navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext){
      return navigator.clipboard.writeText(s).then(function(){ return true; }, function(){ return fallbackCopy(s); });
    }
    return Promise.resolve(fallbackCopy(s));
  }
  function fallbackCopy(s){
    try{
      var ta = document.createElement('textarea'); ta.value = s; ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
      document.body.appendChild(ta); ta.select();
      var ok = document.execCommand && document.execCommand('copy');
      document.body.removeChild(ta);
      return !!ok;
    }catch(e){ return false; }
  }
  // A link and a Copy link button. idp: the id prefix ('cal-landing-guide' or 'cal-set-guide').
  function guideRow(idp, dark){
    var row = document.createElement('div'); row.id = idp;
    row.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:8px;margin:6px 0;';
    var a = document.createElement('a'); a.id = idp + '-link'; a.href = apiUrl('guide'); a.target = '_blank'; a.rel = 'noopener';
    a.textContent = '📋 Customer photo guide';
    a.title = 'A page to send customers: how to photograph a part, the rubbing method, what to measure';
    a.style.cssText = 'font-size:13px;color:#7fd8ef;';
    var b = document.createElement('button'); b.type = 'button'; b.id = idp + '-copy'; b.textContent = 'Copy link';
    b.title = 'Copy the guide\'s address, to paste into a reply to a customer';
    b.style.cssText = 'min-height:36px;padding:4px 12px;border-radius:8px;cursor:pointer;background:' + (dark ? '#151c21' : 'transparent') +
      ';color:#cfe6ee;border:1px solid #29414c;font:600 12.5px Segoe UI,system-ui,sans-serif;';
    b.onclick = function(){
      var url = guideUrl();
      copyText(url).then(function(ok){
        if(ok){
          b.textContent = 'Copied ✓'; b.setAttribute('data-copied', url);
          setTimeout(function(){ b.textContent = 'Copy link'; }, 2200);
        } else {
          try{ window.prompt('Copy this link:', url); }catch(e){}
        }
      });
    };
    row.append(a, b);
    return row;
  }
  window.CalibGuide = { url: guideUrl, row: guideRow, copy: copyText };

  function ensureLanding(){
    var host = document.querySelector('.landing-card');
    if(!host || host.querySelector('#cal-landing-guide')) return;
    var status = document.getElementById('status');
    var row = guideRow('cal-landing-guide', false);
    if(status && status.parentNode === host) host.insertBefore(row, status); else host.appendChild(row);
  }
  function boot(){
    ensureLanding();
    setInterval(ensureLanding, 800);
  }
  if(document.readyState !== 'loading') boot(); else document.addEventListener('DOMContentLoaded', boot);
})();
