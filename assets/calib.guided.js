/* Guided build: from the photos in the part to a 3D part, one card, one photo at a time.
 *
 * Without it, each photo is opened, scaled, traced, its outline selected and "🧩 Use in 3D
 * part → Top" chosen, and the next photo opened from Sides — and the views then turned by
 * hand until they line up. Here a card walks the photos in order (Top, Side, End by default,
 * any role or Skip on a chip): it says whether the photo has a scale, has ✨ Trace ready for
 * one tap or box, and one button uses the outline as that view and opens the next photo.
 * After the last it opens Build 3D part and runs ✨ Line up.
 *
 * Entry: "🪄 Make the part" when several photos have been added at once, the Build dialog
 * (with photos but under two views), or window.CalibGuided.start().
 */
(function(){
  'use strict';
  var ORDER = ['top', 'side', 'end'];
  var LABEL = { top: 'Top', side: 'Side', end: 'End', skip: 'Skip' };
  var st = null, panel = null, sig = null, armedFor = null;

  function view(){ return document.querySelector('.cal-view'); }
  function overlay(){ var v = view(); return v && v.__overlay; }
  function J(){ return window.CalibJob; }
  function isOn(){ return document.body.classList.contains('camscan-guided'); }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
  function log(kind, f){ try{ if(window.CalibLog) window.CalibLog.add(kind, f); }catch(e){} }

  var CSS =
    'body.camscan-guided #cal-simple, body.camscan-guided #cal-simple-toggle{display:none !important;}' +
    '#cal-guided{position:fixed;z-index:85;right:10px;top:64px;width:min(340px,calc(100vw - 20px));display:flex;flex-direction:column;' +
    'background:#0f1418;border:1px solid #29414c;border-radius:12px;box-shadow:0 10px 30px rgba(0,0,0,.55);' +
    'font:13px/1.45 Segoe UI,system-ui,sans-serif;color:#dfe9ee;}' +
    '#cal-guided .g-hd{display:flex;align-items:center;gap:6px;padding:8px 8px 6px 12px;border-bottom:1px solid #1e2a31;}' +
    '#cal-guided .g-title{font-weight:700;font-size:14px;flex:1;}' +
    '#cal-guided button{min-height:40px;min-width:40px;border-radius:9px;border:1px solid #29414c;background:#151c21;color:#cfe6ee;' +
    'font:600 13px Segoe UI,system-ui,sans-serif;cursor:pointer;padding:6px 10px;}' +
    '#cal-guided button.prim{background:#00d4ff;color:#000;border-color:#00d4ff;}' +
    '#cal-guided button.on{background:#10323b;border-color:#00d4ff;color:#bff3ff;}' +
    '#cal-guided button:disabled{opacity:.45;cursor:default;}' +
    '#cal-guided .g-roles{display:flex;gap:6px;flex-wrap:wrap;padding:8px 12px 2px;align-items:center;}' +
    '#cal-guided .g-step{padding:6px 12px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;}' +
    '#cal-guided .g-step .ok{color:#9fe6c2;} #cal-guided .g-step .no{color:#f3c969;}' +
    '#cal-guided .g-acts{display:flex;gap:6px;padding:8px;border-top:1px solid #1e2a31;}' +
    '#cal-guided .g-acts .grow{flex:1;}' +
    '@media (max-width:600px){#cal-guided{left:8px;right:8px;width:auto;top:auto;bottom:calc(8px + env(safe-area-inset-bottom, 0px));}}';

  function ensureCss(){
    if(document.getElementById('cal-guided-css')) return;
    var s = document.createElement('style'); s.id = 'cal-guided-css'; s.textContent = CSS; document.head.appendChild(s);
  }
  function closedOutlines(o){ return ((o && o.ann && o.ann.items) || []).filter(function(a){ return a.type === 'polyline' && a.closed && (a.pts || []).length >= 3; }); }
  function areaOf(a){ var s = 0, p = a.pts; for(var i = 0; i < p.length; i++){ var q = p[(i + 1) % p.length]; s += p[i][0] * q[1] - q[0] * p[i][1]; } return Math.abs(s) / 2; }
  // The outline to use: the one selected, else the biggest (a trace adds its holes too).
  function outlineFor(o){
    var all = closedOutlines(o);
    var sel = all.find(function(a){ return a.id === o.ann.selectedId; });
    if(sel) return sel;
    return all.sort(function(a, b){ return areaOf(b) - areaOf(a); })[0] || null;
  }

  function start(){
    var job = J();
    if(!job || !job.photos){ return false; }
    var o = overlay();
    // The photo on screen joins the part first, so it is one of the photos walked through.
    if(o && o.img && job.openIndex && job.openIndex() == null && job.captureCurrent){ try{ job.captureCurrent(null, true); }catch(e){} }
    var list = job.photos();
    if(!list.length){
      if(o && o._toast) o._toast('Add your photos first — tap 📷 Add photo and pick several at once.', { autoMs: 5000 });
      return false;
    }
    // In the order they were taken, when every photo says (a pick comes in any order).
    if(list.length > 1 && list.every(function(p){ return p.taken; })){
      list = list.slice().sort(function(a, b){ return a.taken < b.taken ? -1 : a.taken > b.taken ? 1 : a.i - b.i; });
    }
    var roles = {}, taken = {};
    list.forEach(function(p){ if(p.roles && p.roles.length && ORDER.indexOf(p.roles[0]) >= 0){ roles[p.i] = p.roles[0]; taken[p.roles[0]] = true; } });
    // Then which way the phone pointed, where the photo says: down is a Top, across a Side
    // (or, with a Side already, an End).
    list.forEach(function(p){
      if(roles[p.i] || !p.role_hint) return;
      var want = p.role_hint === 'top' ? ['top'] : p.role_hint === 'end' ? ['end', 'side'] : ['side', 'end'];
      var r = want.find(function(x){ return !taken[x]; });
      if(r){ roles[p.i] = r; taken[r] = true; }
    });
    list.forEach(function(p){
      if(roles[p.i]) return;
      var r = ORDER.find(function(x){ return !taken[x]; });
      roles[p.i] = r || 'skip'; if(r) taken[r] = true;
    });
    st = { list: list, k: 0, roles: roles, used: {} };
    log('guided', { step: 'start', photos: list.length });
    ensureCss();
    document.body.classList.add('camscan-guided');
    window.__camscanReturnToSimple = null;
    go(0);
    return true;
  }
  function stop(){
    document.body.classList.remove('camscan-guided');
    if(panel){ panel.remove(); panel = null; }
    st = null; sig = null; armedFor = null;
  }
  function go(k){
    if(!st) return;
    st.k = Math.max(0, Math.min(st.list.length - 1, k));
    var item = st.list[st.k], job = J();
    if(job.openIndex() !== item.i) job.openView(item.i);
    sig = null; armedFor = null;
    render();
  }
  function current(){ return st ? st.list[st.k] : null; }
  function onPhoto(){ var job = J(), it = current(); return !!(it && job && job.openIndex() === it.i); }

  function use(){
    var o = overlay(), it = current();
    if(!o || !it || !onPhoto()) return;
    var role = st.roles[it.i];
    if(role !== 'skip'){
      var a = outlineFor(o);
      if(!a){ if(o._toast) o._toast('Trace the part first: drag a box round it, or tap it.', { autoMs: 3500 }); return; }
      o.ann.selectedId = a.id; if(o.requestDraw) o.requestDraw();
      var P = window.CalibPart3D;
      if(!P || P.assign(role, true) === false) return;      // it says why (no scale, say)
      st.used[it.i] = role;
    }
    log('guided', { step: 'use', role: role, k: st.k + 1, of: st.list.length });
    if(st.k + 1 < st.list.length) go(st.k + 1); else finish();
  }
  function finish(){
    var used = st ? Object.keys(st.used).length : 0;
    log('guided', { step: 'finish', views: used });
    stop();
    var P = window.CalibPart3D;
    if(!P) return;
    P.open();
    if(used >= 2){
      // Once the dialog is up: line the views up straight away.
      var t0 = Date.now();
      (function wait(){
        if(document.getElementById('cal-part-lineup')) return P.lineUp();
        if(Date.now() - t0 < 6000) setTimeout(wait, 200);
      })();
    }
  }

  function build(){
    if(panel) return;
    ensureCss();
    panel = document.createElement('div'); panel.id = 'cal-guided';
    panel.setAttribute('role', 'region'); panel.setAttribute('aria-label', 'Guided build');
    panel.addEventListener('click', function(e){
      var b = e.target.closest('button'); if(!b || b.disabled) return;
      var g = b.getAttribute('data-g'), o = overlay(), it = current();
      if(g === 'close'){ log('guided', { step: 'exit', k: st ? st.k + 1 : 0 }); return stop(); }
      if(g === 'role' && it){ st.roles[it.i] = b.getAttribute('data-role'); sig = null; return render(); }
      if(g === 'scale'){ var s = document.getElementById('cal-tb-scale'); if(s) s.click(); return; }
      if(g === 'square' && o && o.squareUp){ o.squareUp('phone'); return; }
      if(g === 'trace' && o && o.armAutoOutline){ o.armAutoOutline(); return; }
      if(g === 'back') return go(st.k - 1);
      if(g === 'use') return use();
    });
    document.body.appendChild(panel);
  }

  function render(){
    if(!st){ return; }
    build();
    var o = overlay(), it = current(), here = onPhoto() && o && o.img;
    var role = st.roles[it.i], cal = !!(here && o.isCalibrated && o.isCalibrated());
    var basis = cal && o.scaleBasis ? o.scaleBasis() : null;
    var out = here ? outlineFor(o) : null, holes = 0;
    if(out && o._holesInside) holes = o._holesInside(out, []).length;
    var last = st.k + 1 >= st.list.length;
    // What the phone said about this photo: a lens to avoid, a slow shutter, and its tilt —
    // which squares the photo up once the scale line is down (Square up → the phone's tilt).
    var ph = (here && o.data && o.data.photo) || {}, lvl = ph.level_deg;
    var squared = !!(here && o._manualRef && o._manualRef.kind === 'squared');
    var canSquare = !!(here && cal && o._scaleLine && Array.isArray(ph.gravity) && !squared &&
                       ((role === 'top' && lvl > 3) || ((role === 'side' || role === 'end') && lvl < 85)));
    var notes = (ph.warnings || []).filter(function(w){ return w.code !== 'tilted'; }).map(function(w){ return w.text; });
    var s = JSON.stringify([st.k, role, !!here, cal, basis && basis.source, out && out.id, out && out.pts.length, holes, last, notes, canSquare, squared, lvl]);
    if(s === sig) return;
    sig = s;
    var useTxt = role === 'skip' ? (last ? 'Skip — Build ▸' : 'Skip this photo ▸')
               : ('Use as ' + LABEL[role] + (last ? ' — Build ▸' : ' ▸'));
    panel.innerHTML =
      '<div class="g-hd"><span class="g-title">🪄 Guided build · photo ' + (st.k + 1) + ' of ' + st.list.length + '</span>' +
      '<button type="button" data-g="close" aria-label="Close the guided build">✕</button></div>' +
      '<div class="g-roles"><span style="color:#9fb2bb;font-size:12px;">This photo is the</span>' +
      ['top', 'side', 'end', 'skip'].map(function(r){
        return '<button type="button" data-g="role" data-role="' + r + '" class="' + (r === role ? 'on' : '') + '" aria-pressed="' + (r === role) + '">' + LABEL[r] + '</button>';
      }).join('') + '</div>' +
      (role === 'skip' ? '<div class="g-step" style="color:#9fb2bb;">Not used in the part.</div>' :
      '<div class="g-step">' + (!here ? '<span class="no">Opening the photo…</span>'
        : cal ? '<span class="ok">✓ Scale: ' + esc(basis ? basis.text.split(' — ')[0] : 'set') + '</span>'
        : '<span class="no">✗ No scale yet</span><button type="button" data-g="scale">📐 Set scale</button>') + '</div>' +
      (here && lvl != null ? '<div class="g-step g-phone"><span style="color:#9fb2bb;">📱 Phone ' +
        (lvl <= 35 ? lvl.toFixed(0) + '° off straight down' : (90 - lvl).toFixed(0) + '° off level') +
        (ph.role_hint ? ' — looks like a ' + (ph.role_hint === 'top' ? 'Top' : 'Side or End') + ' view' : '') +
        (squared ? '; squared up ✓' : '') + '</span>' +
        (canSquare ? '<button type="button" data-g="square">⊞ Square up from it</button>' : '') + '</div>' : '') +
      notes.map(function(t){ return '<div class="g-step"><span class="no">📷 ' + esc(t) + '</span></div>'; }).join('') +
      '<div class="g-step">' + (!here || !cal ? '<span style="color:#9fb2bb;">Then trace the part.</span>'
        : out ? '<span class="ok">✓ Outline' + (holes ? ' with ' + holes + ' hole' + (holes === 1 ? '' : 's') : '') +
                ' — check it (drag dots, ✨ Tidy) then use it.</span><button type="button" data-g="trace">↻ Trace again</button>'
        : '<span class="no">Drag a box round the part, or tap it.</span><button type="button" data-g="trace">✨ Trace</button>') + '</div>') +
      '<div class="g-acts"><button type="button" data-g="back"' + (st.k ? '' : ' disabled') + '>◂ Back</button><span class="grow"></span>' +
      '<button type="button" data-g="use" class="prim"' + ((role === 'skip' || (here && cal && out)) ? '' : ' disabled') + '>' + esc(useTxt) + '</button></div>';
  }

  function tick(){
    if(!st || !isOn()) return;
    var o = overlay(), it = current();
    // Trace in hand once the photo has a scale and nothing is traced on it yet.
    if(onPhoto() && o && o.img && o.isCalibrated && o.isCalibrated() && st.roles[it.i] !== 'skip' &&
       !closedOutlines(o).length && armedFor !== it.i && !document.querySelector('.cal-coach')){
      var m = o.opts && o.opts.mode;
      if(m === 'select' || m === 'pan'){ armedFor = it.i; try{ o.armAutoOutline(); }catch(e){} }
    }
    render();
  }

  window.CalibGuided = { start: start, stop: stop, isOn: isOn };
  setInterval(tick, 400);
})();
