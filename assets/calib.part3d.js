// CamScan — build a 3D part from several traced views.
//
// One traced outline pushed through a depth is the whole part only when the shape is the same
// all the way along. A part like a running-board step pad is not: its toe is chamfered (seen
// from the side), its end is rounded (seen from the end), and its inside must fit what it
// covers. So outlines are assigned to views — Top, Side, End, and the Cavity — from whichever
// photos show them best, and the server (part_builder.py) keeps only what every view agrees is
// material, then cuts the cavity out with a fit clearance.
//
// The views live in the job (CalibJob.part()), so they survive the reload between photos.
// Nothing here measures: each outline arrives exactly as the DXF/STL exports produce it.
(function(){
  'use strict';
  function overlay(){ var el = document.querySelector('.cal-view'); return el && el.__overlay; }
  function J(){ return window.CalibJob; }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function apiUrl(path){
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path;
  }
  // `action` is one {label, fn} or a list of them (the first is highlighted).
  function toast(msg, ms, action){
    var o = overlay();
    if(!o || !o._toast) return null;
    return o._toast(msg, Array.isArray(action) ? { autoMs: ms || 4000, actions: action } : { autoMs: ms || 4000, action: action });
  }
  // A finger, not a mouse: the 3D view's gestures and hints differ (a one-finger vertical
  // swipe has to scroll the dialog on a phone, not tip the part over).
  function coarse(){ try{ return window.matchMedia('(pointer: coarse)').matches; }catch(e){ return false; } }
  // Roles that already hold an outline, in order.
  function assigned(){
    var job = J(); if(!job || !job.part) return [];
    var p = job.part();
    return ['top', 'side', 'end', 'cavity', 'pattern'].filter(function(r){ return p.views[r]; });
  }

  // [role, name, what it measures, how to take its photo]. The tip is there because none of
  // one customer's six extra photos was a usable Side view — all oblique — and nothing said
  // what one looks like until the build refused it.
  var ROLES = [
    ['top',    'Top',    'outline from above — length × width', 'Camera straight down over the middle, ruler lying on the part.'],
    ['side',   'Side',   'profile from the side — length × height', 'Camera level with the part and square to its length, ruler against the side face.'],
    ['end',    'End',    'cross-section from the end — width × height', 'Camera level, looking straight along the part, ruler against the end face (not below it).'],
    ['cavity', 'Cavity', 'the inside — what it fits over', 'Straight on to the opening, ruler in the same plane as its edge.'],
    // Not a view of this part: the holes of the part it bolts to (calib.holes.js).
    ['pattern', 'Hole pattern', 'the mounting holes of the part this bolts to',
     'Straight on to its mounting face, ruler flat on it — or a pencil rubbing of it on paper, ruler drawn on.'],
  ];
  var LABEL = { top:'Top', side:'Side', end:'End', cavity:'Cavity', pattern:'Hole pattern' };
  var PATTERN_NOTE = 'The mounting holes, traced on a photo of the part this bolts to (or a pencil rubbing of it), placed on the target view.';
  var ALL_ROLES = ['top', 'side', 'end', 'cavity', 'pattern'];
  function H(){ return window.CalibHoles; }
  // Which of the part's sizes each view shows, in its own (across, up) order — as part_builder's AXES.
  var AXES = { top: ['length', 'width'], side: ['length', 'height'], end: ['width', 'height'] };
  // An outline this far off the sizes the other views already set is more likely the wrong
  // photo (an oblique top shot assigned as Side measured 76% short) than a scale slip, which
  // runs to about 12% for a ruler held below the face.
  var ASSIGN_TOLERANCE = 0.25;
  // Past this, the dialog's Match buttons are not offered: rescaling a photo by a third hides
  // a wrong photo rather than fixing a scale.
  var MATCH_LIMIT = 0.30;
  var UNSCALED = 'this photo has no scale right now — using the last scaled copy';

  // A view's two sizes along its role's AXES, as the server will lay it out: a Top or Side of a
  // long part is laid along its length unless turned, a quarter turn swaps them, and a Match
  // scale multiplies both.
  function viewSize(v, role){
    if(!v || !v.size_mm) return null;
    var s = Number(v.scale) > 0 ? Number(v.scale) : 1, a = v.size_mm[0] * s, b = v.size_mm[1] * s;
    var turns = ((role === 'top' || role === 'side') && b > a ? 1 : 0) + (v.rot || 0);
    return (turns % 2) ? [b, a] : [a, b];
  }
  // The worst disagreement between sizes `sz` for `role` and the views already set — the
  // same comparison the build makes, at assign time while the photo is still on screen.
  function sizeCheck(role, sz, views){
    var worst = null;
    ['top', 'side', 'end'].forEach(function(r){
      if(r === role || !views[r] || !AXES[role]) return;
      var o = viewSize(views[r], r); if(!o) return;
      AXES[role].forEach(function(ax, k){
        var j = AXES[r].indexOf(ax); if(j < 0 || !(o[j] > 0)) return;
        var off = sz[k] / o[j] - 1;
        if(!worst || Math.abs(off) > Math.abs(worst.off)) worst = { axis: ax, have: sz[k], want: o[j], other: r, off: off };
      });
    });
    return worst;
  }
  function within(w){ return !w || Math.abs(w.off) <= ASSIGN_TOLERANCE; }
  function an(word){ return (/^[aeiou]/i.test(word) ? 'an ' : 'a ') + word; }   // "an end view"
  // Why an outline does not fit as `role`, with what it probably is instead; null when it fits.
  function assignWarning(role, prof, views){
    if(!AXES[role] || !prof.size_mm) return null;
    var sz = viewSize({ size_mm: prof.size_mm }, role), w = sizeCheck(role, sz, views);
    if(within(w)) return null;
    var msg = 'This outline’s ' + w.axis + ' (' + w.have.toFixed(0) + ' mm) is ' + Math.round(Math.abs(w.off) * 100) + '% ' +
      (w.off > 0 ? 'longer' : 'shorter') + ' than the ' + LABEL[w.other] + ' view’s (' + w.want.toFixed(0) + ' mm). ';
    // The same size as a view already set, both ways: most likely another photo of that face.
    var same = null;
    ['top', 'side', 'end'].some(function(c){
      var cur = views[c], vc = cur && viewSize(cur, c);
      if(c === role || !vc) return false;
      var szc = viewSize({ size_mm: prof.size_mm }, c);
      if(Math.max(Math.abs(szc[0] / vc[0] - 1), Math.abs(szc[1] / vc[1] - 1)) <= ASSIGN_TOLERANCE) same = c;
      return !!same;
    });
    if(same) return msg + 'It is the size of your ' + LABEL[same] + ' view — this looks like ' + an(same) + ' view, not ' + an(role) + ' view.';
    if(within(sizeCheck(role, [sz[1], sz[0]], views))){
      return msg + 'It matches turned a quarter: save it, then press ⟲ on its row in Build 3D part.';
    }
    // An empty role it would fit without complaint.
    var better = null;
    ['top', 'side', 'end'].some(function(c){
      if(c === role || views[c]) return false;
      var wc = sizeCheck(c, viewSize({ size_mm: prof.size_mm }, c), views);
      if(wc && within(wc)) better = 'It fits as the ' + LABEL[c] + ' view instead.';
      return !!better;
    });
    // A photo scaled from a misread marker read a 900 mm Side as 230 mm, and this used to blame
    // only the camera angle: the photo's own scale is as likely, and has a fix (re-scale it).
    return msg + (better || ('It may not be a straight-on ' + role + ' view (taken at an angle, or a different face), ' +
                             'or this photo’s scale is wrong.'));
  }
  // What the part still needs, by size: a Top alone has no height, and saying which photo
  // gives it is the next step.
  function missingNote(views){
    var by = { length: ['top', 'side'], width: ['top', 'end'], height: ['side', 'end'] }, out = [];
    ['length', 'width', 'height'].forEach(function(ax){
      var src = by[ax];
      if(views[src[0]] || views[src[1]]) return;
      out.push('Add a ' + LABEL[src[0]] + ' or ' + LABEL[src[1]] + ' photo for the ' + ax +
               (ax === 'height' ? ', or type the height in Build 3D part' : ''));
    });
    return out.length ? out.join('; ') + '.' : 'Length, width and height all come from your photos.';
  }

  // The photo an outline came from goes into the job too: a view whose photo is not stored
  // cannot be opened to fix after a reload — or after a phone drops the tab while the camera
  // is open, which is when the next photo gets taken.
  function storePhoto(role){
    var job = J(); if(!job) return;
    try{
      if(typeof job.captureCurrent === 'function'){ job.captureCurrent(LABEL[role]); return; }
      if(job.isCurrentStored && job.isCurrentStored()){ if(job.syncOpen) job.syncOpen(); return; }
      if(!job.addView) return;
      // Already stored from an earlier role (a cavity on the End photo): keep that label.
      var label = LABEL[role];
      if(job.hasCurrent && job.hasCurrent() && job.photoId){
        var here = job.photoId(), views = job.part().views;
        ['top', 'side', 'end'].some(function(r){
          if(r !== role && views[r] && views[r].source === here){ label = LABEL[r]; return true; }
          return false;
        });
      }
      job.addView(label);
    }catch(e){ /* best effort: the view itself is saved either way */ }
  }

  // How the open photo got its scale, kept on the view: a ruler line (not markers or a squared
  // reference) with no raised-face offset is the case where a hollow cover's Top reads short,
  // since from above its outline is the lower edge while the ruler lay on the deck.
  function scaleFacts(o){
    var out = {};
    try{
      // A squared-up scale still comes from the ruler, at the ruler's height (scaleSource()).
      var src = (o && typeof o.scaleSource === 'function') ? o.scaleSource() : null;
      out.ruler = src ? (src === 'line' || src === 'squared') : !!(o && o.opts && o.opts.manualMmPerPx > 0 && !o.opts.manualHomography);
      out.plane_mm = (o && typeof o.featureHeightMM === 'function') ? (Number(o.featureHeightMM()) || 0) : 0;
    }catch(e){}
    return out;
  }

  // How sure the view's scale is, kept on the view: its outline's long side's ± (as the photo
  // labels show it) relative to that length, and why, in words. The Build dialog lets the
  // surer view set a size two views show: the walkthrough's Top read 817.8 ± 16.9 mm (an
  // angled shot, lens estimated) and its Side 798.4 ± 3.4 (square-on), and the Top set the
  // length, the true one being 800.
  function scaleDoubt(o, sizeMm){
    var out = {};
    try{
      var b = o && o.scaleBasis ? o.scaleBasis() : null, s = o && o.getScale ? o.getScale() : 0;
      if(!b || !(s > 0) || !sizeMm) return out;
      var L = Math.max(Number(sizeMm[0]) || 0, Number(sizeMm[1]) || 0);
      var u = (L > 0 && o.lengthPm) ? o.lengthPm(L / s, L) : null;
      if(!u || !(u.pm > 0)) return out;
      out.pm_rel = Math.round(u.pm / L * 1e5) / 1e5;
      var est = !(o.data && o.data.camera && o.data.camera.focal_source === 'exif');
      out.pm_why = b.source === 'squared' ? 'squared up from an angled photo' + (est ? ', lens estimated' : '')
                 : b.source === 'line' ? 'ruler, shot square-on'
                 : b.source === 'marker' ? 'printed marker' : b.source === 'rect' ? 'measured rectangle' : '';
    }catch(e){}
    return out;
  }
  // Which view sets a size two views show, when the user has not chosen: the one whose ± is
  // clearly smaller (under 0.6 of the other's); otherwise the usual one (part_builder's order).
  var USUAL = { length: 'top', width: 'top', height: 'side' }, OTHER = { length: 'side', width: 'end', height: 'end' };
  function autoSource(p, o){
    var out = {};
    ['length', 'width', 'height'].forEach(function(ax){
      if(o.axis_source && o.axis_source[ax]) return;
      var a = p.views[USUAL[ax]], b = p.views[OTHER[ax]];
      if(!a || !b) return;
      var pa = Number(a.pm_rel), pb = Number(b.pm_rel);
      if(pa > 0 && pb > 0 && pb < 0.6 * pa) out[ax] = OTHER[ax];
    });
    return out;
  }

  // The outlines other views (or the cavity) of this photo follow: never a hole of this one.
  function otherIds(p, here, role){
    return ALL_ROLES.filter(function(r){ return r !== role; }).map(function(r){
      var w = p.views[r]; return (w && w.source === here && w.ann_id != null) ? w.ann_id : null;
    }).filter(function(id){ return id != null; });
  }

  // ---- assigning the selected outline to a view -----------------------------------------
  // `forced`: the user saw the size warning and chose Save anyway. From the toast it holds the
  // outline and photo that warning was about, since the toast stays up 30 s and the selection
  // can move meanwhile; a plain `true` (window.CalibPart3D.assign) saves the current selection.
  function assign(role, forced){
    var o = overlay(), job = J();
    if(!o || !job) return false;
    if(!forced && o._confirmUncalibrated && !o._confirmUncalibrated()) return false;
    var here = job.photoId ? job.photoId() : null, kept = forced && forced.prof ? forced : null;
    if(kept && kept.photo !== here){
      toast('That outline’s photo is no longer open. Open it again, then choose the outline’s view.');
      return false;
    }
    var prof = kept ? kept.prof : (o.partProfile && o.partProfile(null, { exclude: otherIds(job.part(), here, role) }));
    if(!prof){
      toast(o.isCalibrated && !o.isCalibrated() ? 'Set this photo’s scale first, then choose the outline’s view.'
                                                : 'Select a closed outline first, then choose its view.');
      return false;
    }
    var p = job.part();
    if(!forced){
      var warn = assignWarning(role, prof, p.views), held = { prof: prof, photo: here };
      if(warn){
        // Two ways out besides Save anyway: set this photo's scale again (the photo is open),
        // or save it scaled to the size the other view already has ("Known overall length"
        // could not do that: it rescaled the part, not this photo, and the refusal came back).
        var acts = [{ label: 'Save anyway', fn: function(){ assign(role, held); } }];
        if(o._openScalePanel) acts.push({ label: '📐 Re-scale this photo', fn: function(){ o._openScalePanel(true); } });
        var w0 = sizeCheck(role, viewSize({ size_mm: prof.size_mm }, role), p.views);
        if(w0 && w0.have > 0 && w0.want > 0){
          var f0 = w0.want / w0.have;
          acts.push({ label: 'Scale it to the ' + LABEL[w0.other] + '’s ' + w0.want.toFixed(0) + ' mm ' + w0.axis,
                      fn: function(){ if(assign(role, held)) matchScale(role, f0, 'scaled to the ' + LABEL[w0.other] + '’s ' + w0.axis + ' (its photo’s scale was off)'); } });
        }
        acts.push({ label: 'Cancel', fn: function(){} });
        toast(warn, 30000, acts);
        return false;
      }
    }
    storePhoto(role);
    var was = p.views[role];
    job.setPartView(role, prof);
    p = job.part();
    keepHoleSettings(was, p.views[role], prof);
    if(role === 'pattern' && p.views.pattern && !p.views.pattern.target){
      p.views.pattern.target = ['top', 'side', 'end'].filter(function(r){ return p.views[r]; })[0] || 'top';
    }
    // A Match factor belongs to the photo, not the outline: a view traced again on a photo
    // already matched (its cavity still carries the factor) takes the same factor, or the
    // cavity and the outline around it would come out at different scales.
    var nv = p.views[role];
    if(nv && nv.scale == null && nv.source){
      ALL_ROLES.some(function(r){
        var w = p.views[r];
        if(r === role || !w || w.source !== nv.source || !(Number(w.scale) > 0)) return false;
        nv.scale = w.scale;
        if(w.scale_note) nv.scale_note = w.scale_note;
        if(w.scale_undo != null) nv.scale_undo = w.scale_undo;
        return true;
      });
    }
    if(role === 'cavity' && !p.opts.cavity_view) p.opts.cavity_view = 'end';
    if(nv && !kept) Object.assign(nv, scaleFacts(o));
    if(nv) Object.assign(nv, scaleDoubt(o, prof.size_mm));
    job.savePart();
    // The trace's Detail bar stayed open through the assignment, over the very end of the
    // outline the "Saved as…" message asks the user to check.
    try{ if(o._dismissTraceDetail) o._dismissTraceDetail(); }catch(e){}
    // Larger first, whichever way the photo was held: "160 × 134", never "134 × 160".
    var s = prof.size_mm ? prof.size_mm.slice().sort(function(a, b){ return b - a; }) : null;
    var have = ALL_ROLES.filter(function(r){ return p.views[r]; }).map(function(r){ return LABEL[r]; });
    // A hole pattern is its holes, not its sheet of paper: "Saved as the Hole pattern view
    // (540.3 × 400.3 mm)" gave the rubbing's size and not the 5 holes it was for.
    if(role === 'pattern'){
      var nh = (nv && Array.isArray(nv.holes)) ? nv.holes.length : 0;
      var tgt = LABEL[(nv && nv.target) || 'top'] || 'Top';
      toast('Hole pattern: ' + nh + ' hole' + (nh === 1 ? '' : 's') + ', placed on the ' + tgt + '. ' +
            '3D part views: ' + have.join(', ') + '. ' + missingNote(p.views), 8000, { label: '🧩 Build 3D part', fn: open });
    }else{
      toast('Saved as the ' + LABEL[role] + ' view (' + (s ? s[0].toFixed(1) + ' × ' + s[1].toFixed(1) : '?') + ' mm). ' +
            '3D part views: ' + have.join(', ') + '. ' + missingNote(p.views),
            8000, { label: '🧩 Build 3D part', fn: open });
    }
    var panel = document.getElementById('cal-part-panel');
    if(panel) render();
    return true;
  }

  // An outline assigned again from the same photo (a re-trace) keeps its holes' sizes and
  // spacings, its rounded corners and, for a hole pattern, where it goes: they belong to the
  // part, not to one trace. setPartView keeps only the outline, so carry the rest over; the
  // holes are found again by id, or by their centres (CalibHoles.rekey).
  function keepHoleSettings(old, nv, prof){
    if(!nv) return;
    if(prof && Array.isArray(prof.hole_ids)) nv.hole_ids = prof.hole_ids.slice();
    if(!old || old === nv || old.source !== nv.source) return;
    ['hole_spec', 'pins', 'round_mm', 'fillet_mm', 'target', 'dx_mm', 'dy_mm'].forEach(function(k){
      if(old[k] != null && nv[k] == null) nv[k] = old[k];
    });
    if(H()) H().rekey(nv);
  }

  function pick(anchor){
    var prev = document.getElementById('cal-part-pick'); if(prev){ prev.remove(); return; }
    var box = document.createElement('div'); box.id = 'cal-part-pick';
    // On a phone a full-width bottom sheet: centred, it was a 195 px column whose text wrapped
    // line after line, with Cancel below the screen.
    var sheet = (window.innerWidth || 1000) < 600;
    box.style.cssText = sheet
      ? 'position:fixed;z-index:42;left:0;right:0;bottom:0;max-height:88vh;overflow:auto;background:#0e0e0e;box-sizing:border-box;' +
        'border-top:2px solid #00d4ff;border-radius:14px 14px 0 0;padding:12px 14px calc(12px + env(safe-area-inset-bottom,0px));' +
        'box-shadow:0 -8px 24px rgba(0,0,0,.6);font:14px Segoe UI,system-ui,sans-serif;color:#eee;'
      : 'position:fixed;z-index:42;left:50%;top:16%;transform:translateX(-50%);background:#0e0e0e;' +
        'border:2px solid #00d4ff;border-radius:10px;padding:12px 14px;box-shadow:0 8px 24px rgba(0,0,0,.6);' +
        'font:14px Segoe UI,system-ui,sans-serif;color:#eee;width:min(460px,calc(100vw - 16px));max-height:80vh;overflow:auto;box-sizing:border-box;';
    var h = document.createElement('div'); h.textContent = 'This outline is the part’s…';
    h.style.cssText = 'font-weight:700;margin-bottom:8px;';
    box.appendChild(h);
    // Say which roles are already filled, and from where: the views live in the job, so ones
    // assigned on another photo — or in an earlier session — are easy to forget, and picking
    // that role again silently replaces them.
    var p = J() && J().part ? J().part() : { views: {} };
    var here = J() && J().photoId ? J().photoId() : null;
    ROLES.forEach(function(r){
      if(r[0] === 'pattern'){
        var sep = document.createElement('div'); sep.textContent = 'Or not this part at all:';
        sep.style.cssText = 'font-size:12px;color:#9aa;margin:10px 0 2px;';
        box.appendChild(sep);
      }
      var b = document.createElement('button'); b.type = 'button'; b.setAttribute('data-role', r[0]);
      var cur = p.views[r[0]], note = '';
      if(cur){
        var sz = cur.size_mm ? cur.size_mm[0].toFixed(0) + ' × ' + cur.size_mm[1].toFixed(0) + ' mm' : 'set';
        note = '<br><span style="color:#f3c969;font-size:12px;">✓ already set (' + esc(sz) + ', ' +
          (here && cur.source === here ? 'this photo' : 'another photo') + ') — choosing it replaces that</span>';
      }
      b.innerHTML = '<b>' + esc(r[1]) + '</b> <span style="color:#9aa;font-size:12px;">— ' + esc(r[2]) + '</span>' +
        '<br><span class="' + (r[0] === 'pattern' ? 'cal-part-tip-pattern' : 'cal-part-tip') + '" style="color:#7f9aa5;font-size:11.5px;">📷 ' + esc(r[3]) + '</span>' + note;
      b.style.cssText = 'display:block;width:100%;text-align:left;min-height:48px;margin:4px 0;padding:8px 10px;' +
        'border-radius:8px;background:#151515;color:#eee;border:1px solid #2a3540;cursor:pointer;';
      b.onclick = function(){ box.remove(); assign(r[0]); };
      box.appendChild(b);
    });
    var x = document.createElement('button'); x.type = 'button'; x.textContent = 'Cancel';
    x.style.cssText = 'margin-top:6px;min-height:48px;padding:6px 12px;border-radius:8px;background:none;color:#9aa;border:1px solid #2a3540;cursor:pointer;' +
      (sheet ? 'width:100%;' : '');
    x.onclick = function(){ box.remove(); };
    box.appendChild(x);
    box.addEventListener('keydown', function(e){ if(e.key === 'Escape'){ e.stopPropagation(); box.remove(); } });
    document.body.appendChild(box);
  }

  // ---- views follow their outlines -------------------------------------------------------
  // A view used to be a copy taken when it was assigned, so Refine, Square up, a dragged dot or
  // a new scale on its photo afterwards never reached the part unless the outline was assigned
  // again — easy to forget, and nothing said so. Now each view remembers its outline; whenever
  // that outline's photo is open, the view is brought up to date from it. If the outline was
  // deleted, the view keeps its last copy and says so.
  function sync(){
    var o = overlay(), job = J();
    if(!o || !o.partProfile || !job || !job.part || !job.photoId) return 0;
    var p = job.part(), here = job.photoId(), n = 0;
    // A photo whose scale was cleared (to set it again, say) measures in pixels: copying that
    // over its view turned a 200 mm Top into 400 mm about a second after Clear, with nothing
    // said. Keep the last scaled copy and flag it until the photo has a scale again.
    // isCalibrated, as assign's check uses: a photo with no target still carries the server's
    // rough data.mm_per_px (0.16 on a plain test photo), which is not a scale anyone set.
    var noScale = !!(o.isCalibrated && !o.isCalibrated());
    var dropped = [];
    ALL_ROLES.forEach(function(r){
      var v = p.views[r];
      if(!v || v.ann_id == null || v.source !== here || v.photo_removed) return;
      var alive = (o.ann && o.ann.items || []).some(function(a){ return a.id === v.ann_id && a.type === 'polyline' && a.closed; });
      if(!alive){ if(!v.orphan){ v.orphan = true; n++; } return; }
      var prof = noScale ? null : o.partProfile(v.ann_id, { exclude: otherIds(p, here, r) });
      if(!prof){
        if(noScale && v.unscaled !== UNSCALED){ v.unscaled = UNSCALED; n++; }
        return;
      }
      // The holes inside it follow too: a hole traced, dragged or deleted after assigning.
      if(JSON.stringify(prof.holes || []) !== JSON.stringify(v.holes || []) ||
         (Array.isArray(prof.hole_ids) && JSON.stringify(prof.hole_ids) !== JSON.stringify(v.hole_ids || null))){
        v.holes = prof.holes || [];
        if(Array.isArray(prof.hole_ids)) v.hole_ids = prof.hole_ids.slice();
        if(H()) H().rekey(v);              // a hole traced again keeps its size
        v.updated = new Date().toISOString(); n++;
      }
      if(JSON.stringify([prof.points, prof.mm_per_px, prof.image_height]) !== JSON.stringify([v.points, v.mm_per_px, v.image_height])){
        // The photo's own scale moved under a Match factor (a raised-face offset, a new ruler
        // line, Square up): both correct the same error, and kept together they compounded —
        // Match ×1.106 then a −45 mm offset sent the Top out at 815 mm for a 700 mm part. Only
        // the mm/px ratio counts, so Refine or a dragged dot leaves the factor alone.
        var old = Number(v.mm_per_px), now = Number(prof.mm_per_px), k = Number(v.scale);
        if(k > 0 && Math.abs(k - 1) > 1e-6 && old > 0 && now > 0 && Math.abs(now / old - 1) > 0.002){
          dropped.push({ role: r, scale: k });
          ALL_ROLES.forEach(function(q){
            var w = p.views[q];
            if(!w || (w !== v && !(v.source && w.source === v.source))) return;
            delete w.scale; delete w.scale_undo; delete w.scale_note;
          });
        }
        v.points = prof.points; v.mm_per_px = prof.mm_per_px; v.image_height = prof.image_height;
        v.size_mm = prof.size_mm; v.updated = new Date().toISOString(); n++;
      }
      var sf = scaleFacts(o);
      // A face height moved on a squared scale changes the homography, not always the mm/px
      // the check above compares, so a Match factor would count the same error twice.
      if(Number(v.scale) > 0 && Math.abs(Number(v.scale) - 1) > 1e-6 && isFinite(Number(v.plane_mm)) &&
         Math.abs((Number(sf.plane_mm) || 0) - Number(v.plane_mm)) > 0.5 && !dropped.some(function(d){ return d.role === r; })){
        dropped.push({ role: r, scale: Number(v.scale) });
        ALL_ROLES.forEach(function(q){
          var w = p.views[q];
          if(!w || (w !== v && !(v.source && w.source === v.source))) return;
          delete w.scale; delete w.scale_undo; delete w.scale_note;
        });
      }
      if(sf.ruler !== v.ruler || sf.plane_mm !== v.plane_mm){ v.ruler = sf.ruler; v.plane_mm = sf.plane_mm; n++; }
      var sd = scaleDoubt(o, prof.size_mm);
      if(sd.pm_rel && (Math.abs((Number(v.pm_rel) || 0) - sd.pm_rel) > 1e-4 || v.pm_why !== sd.pm_why)){ v.pm_rel = sd.pm_rel; v.pm_why = sd.pm_why; n++; }
      if(v.orphan){ delete v.orphan; n++; }
      if(v.unscaled){ delete v.unscaled; n++; }
    });
    if(n){
      job.savePart();
      if(document.getElementById('cal-part-panel')) render();
    }
    if(dropped.length){
      toast(dropped.map(function(d){ return LABEL[d.role]; }).join(', ') + '’s photo scale changed (a raised-face offset, ' +
            'a new ruler line or Square up), so its earlier Match ×' + dropped[0].scale.toFixed(3) + ' was removed — ' +
            'both correct the same error and would count it twice. Check the fit again in 🧩 Build 3D part.', 9000);
    }
    return n;
  }
  var syncTimer = null;
  function syncSoon(){ if(syncTimer) clearTimeout(syncTimer); syncTimer = setTimeout(function(){ syncTimer = null; sync(); }, 600); }

  // ---- the request ---------------------------------------------------------------------
  function viewSpec(v, role){
    // A Match scale goes into the photo's mm per pixel: one photo has one scale, and the
    // server then reads the outline exactly as if the photo had been scaled that way — the
    // same thing a `scale` factor does on a server that takes one, and on one that does not.
    var k = Number(v.scale) > 0 ? Number(v.scale) : 1;
    var s = { points: v.points, mm_per_px: (Number(v.mm_per_px) || 1) * k, image_height: v.image_height,
              rot: v.rot || 0, flip_h: !!v.flip_h, flip_v: !!v.flip_v, source: v.source || '' };
    if(role === 'side' && (v.covers === 'start' || v.covers === 'end')) s.covers = v.covers;
    // The holes traced inside the outline, cut straight through (unless switched off on its row).
    if(role !== 'cavity' && !v.no_holes && Array.isArray(v.holes) && v.holes.length){
      s.holes = v.holes;
      // Typed holes and spacings (calib.holes.js), one per hole in the same order.
      var hs = H() ? H().specsFor(v) : null, pins = H() ? H().pinsFor(v) : null;
      if(hs) s.hole_specs = hs;
      if(pins) s.pins = pins;
    }
    // Rounded outside / inside corners of the view's outline.
    if(AXES[role]){
      if(Number(v.round_mm) > 0) s.round_mm = Number(v.round_mm);
      if(Number(v.fillet_mm) > 0) s.fillet_mm = Number(v.fillet_mm);
    }
    return s;
  }
  // Why the hole pattern is left out of the build, or null when it goes in.
  function patternProblem(p){
    var v = p.views.pattern; if(!v) return null;
    var t = v.target || 'top';
    if(!p.views[t]) return 'Its target, the ' + LABEL[t] + ' view, is not set — add it, or pick another target.';
    if(v.no_holes) return 'Its holes are switched off.';
    if(!Array.isArray(v.holes) || !v.holes.length) return 'No holes traced inside it yet — trace them on its photo.';
    return null;
  }
  // The fit profile the printer uses (calib.fit.js, when present): hole compensation, shrink,
  // the pin fits (slip / snug / press: a pin hole is the pin plus one of them) and the
  // first-layer chamfer. Without the last four the server cut pins with the Default's fits and
  // no chamfer, whatever the coupon had measured.
  function fitProfile(){
    var F = window.CalibFit;
    if(!F || typeof F.active !== 'function') return null;
    var a = null;
    try{ a = F.active(); }catch(e){ return null; }
    if(a && a.profile && typeof a.profile === 'object') a = a.profile;
    if(!a || typeof a !== 'object') return null;
    var out = {}, any = false;
    ['hole_comp_mm', 'shrink_xy_pct', 'shrink_z_pct', 'slip_mm', 'snug_mm', 'press_mm', 'bed_chamfer_mm'].forEach(function(k){
      var x = Number(a[k]);
      if(a[k] != null && a[k] !== '' && isFinite(x)){ out[k] = x; any = true; }
    });
    return any ? out : null;
  }
  // Give an outline a different role — it was assigned as End and is really the Side — without
  // going back to its photo. Whatever held the target role takes this one's place. Turns and
  // flips meant something in the old role only, so they start again.
  function move(from, to){
    var job = J(); if(!job) return;
    var p = job.part(), a = p.views[from], b = p.views[to];
    if(!a || from === to) return;
    [a, b].forEach(function(v){ if(v){ v.rot = 0; v.flip_h = false; v.flip_v = false; delete v.covers; } });
    p.views[to] = a;
    if(b) p.views[from] = b; else delete p.views[from];
    if(to === 'cavity' && !p.opts.cavity_view) p.opts.cavity_view = 'end';
    job.savePart();
    render();
    try{ document.dispatchEvent(new CustomEvent('camscan-job-changed')); }catch(e){}   // top-bar 🧩 count
  }
  // ---- ✨ Line up views (part_builder.auto_align) ------------------------------------------
  // The server builds every way the Side and End can lie against the Top and returns the
  // arrangements that fill every outline, likeliest first. Often several do — a Side flipped
  // end for end is another valid part, which no silhouette can rule out — so a second press
  // steps to the next of them, to compare with the photos in the 3D view.
  var _arr = null, _lineMsg = null;
  function viewsSig(p){
    return JSON.stringify(['top', 'side', 'end'].map(function(r){ var v = p.views[r]; return v ? [r, (v.points || []).length, v.size_mm, v.ann_id] : null; }));
  }
  function applyArr(p, views){
    Object.keys(views || {}).forEach(function(r){
      var v = p.views[r]; if(!v) return;
      v.rot = views[r].rot || 0; v.flip_h = !!views[r].flip_h; v.flip_v = !!views[r].flip_v;
    });
  }
  // A response as {ok, error, ...}: the server answers malformed input (a field out of range)
  // with a plain-text 400 "Invalid input: <reason>", which is shown in words, not as a
  // generic failure.
  function readJson(r, fallback){
    return r.text().then(function(t){
      try{ return JSON.parse(t); }catch(e){}
      var reason = String(t || '').replace(/^Invalid input:\s*/, '').trim();
      if(reason.length > 300 || /^\s*</.test(reason)) reason = '';
      return { ok: false, error: reason || fallback || ('The server said ' + r.status + '.') };
    }, function(){ return { ok: false, error: fallback || ('The server said ' + r.status + '.') }; });
  }
  function lineUp(btn){
    var job = J(); if(!job) return;
    var p = job.part();
    if(['top', 'side', 'end'].filter(function(r){ return p.views[r]; }).length < 2){
      setStatus('Line up needs two views or more (Top with a Side or End).', true); return;
    }
    var sig = viewsSig(p);
    if(_arr && _arr.sig === sig && _arr.n > 1){
      _arr.i = (_arr.i + 1) % _arr.n;
      applyArr(p, _arr.list[_arr.i].views);
      _lineMsg = 'Arrangement ' + (_arr.i + 1) + ' of ' + _arr.n + ': they all fit the outlines — compare the 3D view with ' +
                 'your photos (which end is which). ✨ Line up again for the next.';
      job.savePart(); render();
      if(window.CalibLog) window.CalibLog.add('align_step', { i: _arr.i + 1, of: _arr.n });
      return;
    }
    if(btn){ btn.disabled = true; btn.textContent = '✨ Lining up…'; }
    var b = body(false); b.align = true;
    fetch(apiUrl('api/export/part'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) })
      .then(function(r){ return readJson(r, 'Could not line the views up.'); })
      .then(function(j){
        if(!j || !j.ok){ setStatus((j && j.error) || 'Could not line the views up.', true); return; }
        var likely = (j.arrangements || []).filter(function(a){ return a.likely; });
        var list = likely.length ? likely : (j.arrangements || []);
        var at = list.findIndex(function(a){ return JSON.stringify(a.views) === JSON.stringify(j.aligned); });
        _arr = { sig: sig, list: list, n: Math.max(1, list.length), i: Math.max(0, at) };
        applyArr(p, j.aligned);
        var changed = (j.changed || []).map(function(r){ return LABEL[r]; });
        _lineMsg = (changed.length ? 'Lined up: turned the ' + changed.join(' and ') + '.' : 'The views already line up.') +
                   (_arr.n > 1 ? ' They fit together ' + _arr.n + ' ways — ✨ Line up again to step through them and keep the one ' +
                                 'that matches your photos.' : '');
        if(window.CalibLog) window.CalibLog.add('align', { changed: j.changed, ways: _arr.n, score: j.score, before: j.before });
        job.savePart(); render();
      }, function(){ setStatus('Line up needs the server — try again.', true); })
      .then(function(){ if(btn){ btn.disabled = false; btn.textContent = '✨ Line up'; } });
  }

  function body(preview){
    sync();
    var p = J().part(), o = p.opts, views = {};
    ['top', 'side', 'end'].forEach(function(r){ if(p.views[r]) views[r] = viewSpec(p.views[r], r); });
    if(p.views.cavity){
      views.cavity = Object.assign(viewSpec(p.views.cavity, 'cavity'), {
        view: o.cavity_view || 'end', align: o.cavity_align || 'bottom',
        open: o.cavity_open || 'through', depth_mm: o.cavity_depth || null });
    }
    // The hole pattern (traced on the mating part) goes on its target view.
    if(p.views.pattern && !patternProblem(p)){
      var pt = p.views.pattern;
      views.pattern = Object.assign(viewSpec(pt, 'pattern'), { target: pt.target || 'top',
        dx_mm: Number(pt.dx_mm) || 0, dy_mm: Number(pt.dy_mm) || 0 });
    }
    var out = { views: views, depth_mm: o.depth || null,
                clearance_mm: (o.clearance != null && o.clearance !== '') ? o.clearance : 0.4,
                wall_mm: o.wall || null, mirror: !!o.mirror, upside_down: !!o.upside_down, preview: !!preview,
                features: true };
    var fp = fitProfile();
    if(fp) out.fit_profile = fp;
    // The Build dialog's switch turns the profile's first-layer chamfer off for this part
    // (a part that must sit dead flat, say); on, the profile's value applies.
    if(o.no_chamfer) out.bed_chamfer_mm = 0;
    if(o.wall && o.open_side === 'top') out.open_side = 'top';
    // Sizes measured on the part itself, which the views are scaled to.
    var known = {};
    ['length', 'width', 'height'].forEach(function(ax){ var x = o.known && Number(o.known[ax]); if(x > 0) known[ax] = x; });
    if(Object.keys(known).length) out.known_mm = known;
    // Which view the user trusts for a size, where views disagree.
    var src = {};
    Object.keys(o.axis_source || {}).forEach(function(ax){
      var r = o.axis_source[ax];
      if(p.views[r] && AXES[r] && AXES[r].indexOf(ax) >= 0) src[ax] = r;
    });
    var auto = autoSource(p, o);
    Object.keys(auto).forEach(function(ax){ src[ax] = auto[ax]; });
    if(Object.keys(src).length) out.axis_source = src;
    // The ends' slope and edge radius stand in for a Side view; a traced one shapes them itself.
    if(!p.views.side && o.ends && (o.ends.slope_deg > 0 || o.ends.radius_mm > 0)){
      out.ends = { slope_deg: o.ends.slope_deg || 0, radius_mm: o.ends.radius_mm || 0 };
    }
    // Likewise the cross-section's edge radius and side draft stand in for an End view.
    if(!p.views.end && o.section && (o.section.radius_mm > 0 || o.section.draft_deg > 0)){
      out.section = { radius_mm: o.section.radius_mm || 0, draft_deg: o.section.draft_deg || 0 };
    }
    // ✂ Split (calib.split.js): sent on every build with the bed, so the server's piece count
    // (info.split_plan) is the one the ZIP is cut by.
    if(window.CalibSplit) out.split = window.CalibSplit.request(o, bed());
    return out;
  }

  // "Use End" on a fit line: that view sets the size from now on.
  function useView(axis, role){
    var job = J(); if(!job) return;
    var o = job.part().opts;
    o.axis_source = Object.assign({}, o.axis_source || {});
    o.axis_source[axis] = role;
    job.savePart(); schedulePreview();
  }
  // "Scale End to match Top": the End photo's scale was off (a ruler held below the face reads
  // 5-12% large), so rescale every view from that photo — its cavity too — by `f`, keeping the
  // factor it had before for Undo.
  function matchScale(role, f, note){
    var job = J(); if(!job || !(f > 0)) return;
    var p = job.part(), v = p.views[role]; if(!v) return;
    // The hole pattern too: traced on the same photo, it has the same scale error.
    ALL_ROLES.forEach(function(r){
      var w = p.views[r];
      if(!w || (w !== v && !(v.source && w.source === v.source))) return;
      var cur = Number(w.scale) > 0 ? Number(w.scale) : 1;
      w.scale_undo = cur;
      w.scale = Math.round(cur * f * 1e5) / 1e5;
      w.scale_note = note;
    });
    job.savePart(); render();
  }
  function undoScale(role){
    var job = J(); if(!job) return;
    var p = job.part(), v = p.views[role]; if(!v) return;
    ALL_ROLES.forEach(function(r){
      var w = p.views[r];
      if(!w || (w !== v && !(v.source && w.source === v.source)) || w.scale == null) return;
      var back = Number(w.scale_undo) > 0 ? Number(w.scale_undo) : 1;
      delete w.scale_undo;
      if(Math.abs(back - 1) < 1e-6){ delete w.scale; delete w.scale_note; } else w.scale = back;
    });
    job.savePart(); render();
  }

  // ---- the dialog ----------------------------------------------------------------------
  var seq = 0, timer = null;
  function schedulePreview(){ if(timer) clearTimeout(timer); timer = setTimeout(runPreview, 350); }

  function open(){
    var prev = document.getElementById('cal-part-panel'); if(prev) prev.remove();
    solidOk = false;                          // ask again about a heavy solid each time
    sync();                                   // views from this photo: bring them up to date first
    // The trace's Detail slider and the last message sit above everything; with the dialog
    // open they only cover it.
    var ov = overlay();
    if(ov){
      if(ov._dismissTraceDetail) ov._dismissTraceDetail();
    }
    var CT = window.CalibToast;
    if(CT && typeof CT.dismiss === 'function'){ try{ CT.dismiss(); }catch(e){} }
    else{
      var lt = window.__calLastToast;
      if(lt && lt.parentNode) lt.parentNode.removeChild(lt);
    }
    var back = document.createElement('div'); back.id = 'cal-part-panel';
    back.style.cssText = 'position:fixed;inset:0;z-index:40;background:rgba(0,0,0,.6);display:flex;' +
      'align-items:flex-start;justify-content:center;overflow:auto;padding:clamp(6px,3vw,18px);box-sizing:border-box;';
    back.addEventListener('click', function(e){ if(e.target === back) close(); });
    var card = document.createElement('div'); card.id = 'cal-part-card'; card.tabIndex = -1;
    card.setAttribute('role', 'dialog'); card.setAttribute('aria-label', 'Build a 3D part from views');
    card.style.cssText = 'width:min(640px,100%);background:#11161a;border:1px solid #26323b;border-radius:14px;outline:none;' +
      'box-shadow:0 20px 60px rgba(0,0,0,.6);padding:16px 16px 0;color:#e8eef2;font:14px Segoe UI,system-ui,sans-serif;';
    back.appendChild(card);
    document.body.appendChild(back);
    // Escape closes it straight away: focus stayed on the top-bar button that opened it,
    // outside the dialog, so a listener on the dialog never heard the key.
    if(onKey) document.removeEventListener('keydown', onKey, true);
    onKey = function(e){
      if(e.key !== 'Escape' || !document.getElementById('cal-part-panel')) return;
      if(document.getElementById('cal-part-pick')) return;      // the role picker closes first
      e.stopPropagation(); close();
    };
    document.addEventListener('keydown', onKey, true);
    render();
    // One view: straight to the size it is missing. Otherwise the card, so keys reach it.
    var need = document.getElementById('cal-part-onenote');
    var dep = need && document.getElementById('cal-part-depth');
    // Not on a touch screen: focusing the field opens the keyboard over a dialog whose sticky
    // footer already takes a quarter of the phone; the note and the field are scrolled to.
    try{
      if(need) need.scrollIntoView({ block: 'nearest' });
      (coarse() ? card : (dep || card)).focus({ preventScroll: true });
    }catch(e){}
  }
  var onKey = null;
  function close(){
    var p = document.getElementById('cal-part-panel'); if(p) p.remove();
    if(onKey){ document.removeEventListener('keydown', onKey, true); onKey = null; }
  }

  function field(label, id, value, attrs){
    var wrap = document.createElement('label');
    wrap.style.cssText = 'display:flex;flex-direction:column;gap:3px;font-size:12px;color:#9fb2bb;flex:1 1 120px;';
    wrap.appendChild(document.createTextNode(label));
    var el;
    if(attrs && attrs.options){
      el = document.createElement('select');
      attrs.options.forEach(function(op){ var o = document.createElement('option'); o.value = op[0]; o.textContent = op[1]; el.appendChild(o); });
      el.value = value;
    }else{
      el = document.createElement('input'); el.type = 'number'; el.step = '0.1'; el.min = '0'; el.inputMode = 'decimal';
      el.value = (value == null) ? '' : String(value);
      if(attrs && attrs.placeholder) el.placeholder = attrs.placeholder;
    }
    el.id = id;
    el.style.cssText = 'min-height:38px;padding:6px 8px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;font:14px Segoe UI,system-ui,sans-serif;';
    wrap.appendChild(el);
    // One grey line of what the field does, on screen (a phone never shows a title).
    if(attrs && attrs.hint){
      var h = document.createElement('span'); h.className = 'cal-part-hint'; h.textContent = attrs.hint;
      h.style.cssText = 'font-size:11.5px;color:#7f9aa5;line-height:1.35;';
      wrap.appendChild(h);
    }
    return { wrap: wrap, el: el };
  }
  function check(label, id, on){
    var wrap = document.createElement('label');
    // The whole row is the target, 44 px tall: a bare checkbox is 13 px under a finger.
    wrap.style.cssText = 'display:flex;gap:8px;align-items:center;font-size:13px;color:#cde;min-height:44px;cursor:pointer;';
    var el = document.createElement('input'); el.type = 'checkbox'; el.id = id; el.checked = !!on;
    el.style.cssText = 'width:20px;height:20px;margin:0;flex:none;';
    var text = document.createElement('span'); text.textContent = label;
    wrap.appendChild(el); wrap.appendChild(text);
    return { wrap: wrap, el: el, text: text };
  }

  // A small signed number field (a nudge can go either way).
  function smallNum(id, value, ph, label, signed){
    var w = document.createElement('label');
    w.style.cssText = 'display:flex;align-items:center;gap:5px;font-size:12px;color:#9fb2bb;';
    w.appendChild(document.createTextNode(label));
    var el = document.createElement('input'); el.type = 'number'; el.step = '0.1'; el.inputMode = 'decimal'; el.id = id;
    if(!signed) el.min = '0';
    el.value = (value == null || value === '' || (!signed && !(Number(value) > 0))) ? '' : String(value);
    el.placeholder = ph || '';
    el.style.cssText = 'width:74px;min-height:38px;padding:4px 6px;background:#0b1013;border:1px solid #29414c;border-radius:8px;color:#eef;font:13px Segoe UI,system-ui,sans-serif;';
    w.appendChild(el);
    return { wrap: w, el: el };
  }
  function o3(){ var job = J(); return (job && job.part && job.part().opts) || {}; }
  // The move (du, dv) that lays the pattern's holes over the target view's own: each pattern
  // hole paired with the nearest view hole once the groups' centres agree, then the mean
  // offset of those pairs. null when either group has no holes.
  function patternShift(info, target){
    var fs = (info && info.features) || [];
    var P = fs.filter(function(f){ return f.src === 'pattern' && f.role === target && isFinite(f.u); });
    var V = fs.filter(function(f){ return f.src === 'view' && f.role === target && isFinite(f.u); });
    if(!P.length || !V.length) return null;
    function mean(a){ return [a.reduce(function(s, f){ return s + f.u; }, 0) / a.length, a.reduce(function(s, f){ return s + f.v; }, 0) / a.length]; }
    var mp = mean(P), mv = mean(V), d = [mv[0] - mp[0], mv[1] - mp[1]];
    for(var it = 0; it < 3; it++){
      var su = 0, sv = 0;
      P.forEach(function(pf){
        var best = null, bd = Infinity;
        V.forEach(function(vf){ var dd = Math.hypot(pf.u + d[0] - vf.u, pf.v + d[1] - vf.v); if(dd < bd){ bd = dd; best = vf; } });
        su += best.u - pf.u; sv += best.v - pf.v;
      });
      d = [su / P.length, sv / P.length];
    }
    return Math.hypot(d[0], d[1]) < 0.05 ? null : d;
  }
  // "Pattern holes: P1 70 mm from the left end, 50 mm from the upper edge" from the last preview.
  function patternWhere(){
    var el = document.getElementById('cal-part-pattern-where'), lu = document.getElementById('cal-part-pattern-lineup');
    var job = J(); if(!el || !job) return;
    var pt = job.part().views.pattern, t = (pt && pt.target) || 'top', info = lastInfo || {}, z = info.size_mm;
    var fs = (info.features || []).filter(function(f){ return f.src === 'pattern' && isFinite(f.u); });
    var ps = z ? (t === 'top' ? [z[0], z[1]] : t === 'side' ? [z[0], z[2]] : [z[1], z[2]]) : null;
    el.textContent = (fs.length && ps) ? 'Pattern holes now: ' + fs.slice(0, 4).map(function(f){
      return 'P' + (f.i + 1) + ' ' + f.u.toFixed(0) + ' mm from the left end, ' + (ps[1] - f.v).toFixed(0) + ' mm from the upper edge' +
        (f.cut === false ? ' (off the part)' : '');
    }).join('; ') + (fs.length > 4 ? '; …' : '') + '.' : '';
    if(lu){
      var d = patternShift(info, t), nv = (info.features || []).filter(function(f){ return f.src === 'view' && f.role === t; }).length;
      lu.style.display = d ? '' : 'none';
      if(d) lu.textContent = '⌖ Line up with the ' + LABEL[t] + '’s own ' + nv + ' hole' + (nv === 1 ? '' : 's') + ' (moves ' + Math.hypot(d[0], d[1]).toFixed(1) + ' mm)';
    }
  }
  // The hole pattern's row: which view it goes on, and a nudge along that view's axes (it is
  // centred on the view's outline, turned and flipped by the row's ⟲ ⇋ ⇵).
  function patternRow(p, v){
    var job = J(), box = document.createElement('div'); box.id = 'cal-part-pattern';
    box.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin:-2px 0 8px 10px;font-size:12.5px;color:#9fb2bb;';
    var note = document.createElement('div'); note.style.cssText = 'flex-basis:100%;font-size:12px;color:#7f9aa5;';
    note.textContent = PATTERN_NOTE;
    box.appendChild(note);
    var tl = document.createElement('label'); tl.style.cssText = 'display:flex;align-items:center;gap:6px;';
    tl.appendChild(document.createTextNode('Goes on the'));
    var ts = document.createElement('select'); ts.id = 'cal-part-pattern-target';
    ts.style.cssText = 'min-height:40px;border-radius:8px;background:#0b1013;color:#eef;border:1px solid #29414c;';
    ['top', 'side', 'end'].forEach(function(r){
      var op = document.createElement('option'); op.value = r; op.textContent = LABEL[r] + (p.views[r] ? '' : ' (not set)'); ts.appendChild(op);
    });
    ts.value = v.target || 'top';
    ts.onchange = function(){ v.target = ts.value; job.savePart(); render(); };
    tl.appendChild(ts); tl.appendChild(document.createTextNode('view'));
    box.appendChild(tl);
    // Which way is +: the drawing below lays the view out with u to the right and v up, and so
    // does the server (part_builder._feature_plan adds dx along u, dy along v).
    var fx = smallNum('cal-part-pattern-dx', v.dx_mm, '0', 'Move → towards the right end (+ mm)', true);
    var fy = smallNum('cal-part-pattern-dy', v.dy_mm, '0', '↑ towards the upper edge as drawn (+ mm)', true);
    [fx, fy].forEach(function(f, i){
      f.el.addEventListener('change', function(){
        var x = parseFloat(f.el.value), key = i ? 'dy_mm' : 'dx_mm';
        if(isFinite(x) && x !== 0) v[key] = x; else delete v[key];
        job.savePart(); schedulePreview();
      });
      box.appendChild(f.wrap);
    });
    // Where the pattern's holes are now, in the part's terms, and a one-tap line-up with the
    // target view's own holes: the pattern is centred by the box round whatever paper the
    // customer happened to rub, not by any edge or hole of the part.
    var where = document.createElement('div'); where.id = 'cal-part-pattern-where';
    where.style.cssText = 'flex-basis:100%;font-size:12px;color:#c9b8f0;';
    box.appendChild(where);
    var lu = document.createElement('button'); lu.type = 'button'; lu.id = 'cal-part-pattern-lineup';
    lu.style.cssText = 'display:none;min-height:40px;padding:4px 12px;border-radius:8px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;';
    lu.onclick = function(){
      var d = patternShift(lastInfo, v.target || 'top');
      if(!d) return;
      var sg = (o3().wall && o3().open_side === 'top' && (v.target || 'top') !== 'top') ? -1 : 1;   // an open tray's Side/End are shown flipped
      v.dx_mm = Math.round(((Number(v.dx_mm) || 0) + d[0]) * 100) / 100;
      v.dy_mm = Math.round(((Number(v.dy_mm) || 0) + sg * d[1]) * 100) / 100;
      fx.el.value = String(v.dx_mm); fy.el.value = String(v.dy_mm);
      if(window.CalibLog) window.CalibLog.add('pattern_lineup', { dx: d[0], dy: d[1] });
      job.savePart(); schedulePreview();
    };
    box.appendChild(lu);
    patternWhere();
    var bad = patternProblem(p);
    if(bad){
      var w = document.createElement('div'); w.setAttribute('data-pattern-problem', '1');
      w.style.cssText = 'flex-basis:100%;font-size:12px;color:#f3c969;';
      w.textContent = '⚠ Not used yet: ' + bad;
      box.appendChild(w);
    }
    return box;
  }
  // Round a view's outside corners and fillet its inside ones (part_builder._round_view): a
  // small ◠ in the view's row, opening to two fields — closed, it takes no line of its own, so
  // the 3D view stays in sight under the rows.
  var cornersOpen = {}, viewsOpen = null;
  // The views folded into one line, for a phone: "Top 900 × 160 ✓ · Side 900 × 25 ✓ · End —
  // · 🔩 4 holes". A view that is not following its outline gets ⚠ instead of ✓.
  function viewsLine(p){
    var bits = [], holes = 0;
    ['top', 'side', 'end', 'cavity', 'pattern'].forEach(function(r){
      var v = p.views[r];
      if(!v){ if(AXES[r]) bits.push('<span style="color:#7f8f98;">' + LABEL[r] + ' —</span>'); return; }
      var sz = AXES[r] ? viewSize(v, r) : (v.size_mm || null), bad = v.orphan || v.unscaled || v.photo_removed;
      if(r !== 'cavity' && Array.isArray(v.holes) && !v.no_holes) holes += v.holes.length;
      bits.push('<b>' + esc(LABEL[r]) + '</b> ' + (sz ? sz[0].toFixed(0) + ' × ' + sz[1].toFixed(0) : '') +
                (bad ? ' <span style="color:#f3c969;">⚠</span>' : ' <span style="color:#9fe6c2;">✓</span>'));
    });
    if(holes) bits.push('🔩 ' + holes + ' hole' + (holes === 1 ? '' : 's'));
    return bits.join(' · ');
  }
  function cornerToggle(role, v){
    var job = J(), det = document.createElement('details'); det.id = 'cal-part-corners-' + role;
    var set = Number(v.round_mm) > 0 || Number(v.fillet_mm) > 0;
    function shape(){ det.style.cssText = 'font-size:12px;color:#9fb2bb;' + (det.open ? 'flex-basis:100%;' : ''); }
    det.open = !!cornersOpen[role]; shape();
    det.addEventListener('toggle', function(){ cornersOpen[role] = det.open; shape(); });
    var sum = document.createElement('summary');
    // Words on the button, not in a title: a phone never shows a title.
    sum.textContent = '◠ ' + (set ? 'Corners r ' + (Number(v.round_mm) || 0) + ' / ' + (Number(v.fillet_mm) || 0) : 'Round corners');
    sum.setAttribute('aria-label', 'Round corners (' + LABEL[role] + ')');
    sum.style.cssText = 'list-style:none;cursor:pointer;min-width:44px;min-height:44px;box-sizing:border-box;display:inline-flex;align-items:center;' +
      'justify-content:center;padding:0 8px;border-radius:8px;background:#151515;color:' + (set ? '#9fe6c2' : '#cde') + ';border:1px solid #2a3540;';
    det.appendChild(sum);
    var box = document.createElement('div');
    box.style.cssText = 'display:flex;flex-wrap:wrap;gap:6px 12px;align-items:center;margin-top:6px;';
    box.appendChild(document.createTextNode('Round corners:'));
    var fo = smallNum('cal-part-round-' + role, v.round_mm, 'sharp', 'outside r (mm)', false);
    var fi = smallNum('cal-part-fillet-' + role, v.fillet_mm, 'sharp', 'inside r (mm)', false);
    [[fo, 'round_mm'], [fi, 'fillet_mm']].forEach(function(f){
      f[0].el.addEventListener('change', function(){
        var x = parseFloat(f[0].el.value);
        if(isFinite(x) && x > 0) v[f[1]] = x; else delete v[f[1]];
        var on = Number(v.round_mm) > 0 || Number(v.fillet_mm) > 0;
        sum.textContent = '◠ ' + (on ? 'Corners r ' + (Number(v.round_mm) || 0) + ' / ' + (Number(v.fillet_mm) || 0) : 'Round corners');
        job.savePart(); schedulePreview();
      });
      box.appendChild(f[0].wrap);
    });
    det.appendChild(box);
    return det;
  }

  // The size a lone view cannot show, which the "depth" field then stands in for.
  function missingAxis(views){
    var have = {};
    ['top', 'side', 'end'].forEach(function(r){ if(views[r]) AXES[r].forEach(function(a){ have[a] = true; }); });
    return ['height', 'width', 'length'].filter(function(a){ return !have[a]; })[0] || null;
  }
  var DEPTH_LABEL = { height: 'Height / thickness if no view shows it (mm)', width: 'Width if no view shows it (mm)',
                      length: 'Length if no view shows it (mm)' };
  var ASK_FOR = { height: 'Side/End', width: 'Top/End', length: 'Top/Side' };
  // One view and nothing standing in for the size it cannot show: the axis it lacks, else
  // null. The note above the field and the preview both ask this, so they cannot drift: the
  // preview used to send the request anyway and show the server's 422 in red under the note.
  function needsDepth(views, o){
    var n = ['top', 'side', 'end'].filter(function(r){ return views[r]; }).length;
    var lack = missingAxis(views);
    return (n === 1 && lack && !(o && o.depth) && !(o && o.known && Number(o.known[lack]) > 0)) ? lack : null;
  }

  // ---- hollow by default ----------------------------------------------------------------
  // A cover is what nearly every long, flat job is: the step pad (Top 818 × 321, Side 90 high)
  // printed solid is 28 kg; with 3 mm walls 1.6 kg. A hole pattern means it bolts onto
  // something, so it is a cover too. Only when no wall was ever typed (0 = solid on purpose),
  // only once per part (clearing the box later is the user's choice), and only when the part
  // is tall enough to hollow at all.
  var AUTO_WALL = 3;
  function wantsShell(views, o){
    if(o.wall != null || o.wall_auto_done) return false;
    var t = viewSize(views.top, 'top'); if(!t) return false;
    var s = viewSize(views.side, 'side'), e = viewSize(views.end, 'end');
    var h = s ? s[1] : e ? e[1] : (Number(o.depth) > 0 ? Number(o.depth) : null);
    if(!(h >= 4 * AUTO_WALL)) return false;
    o.wall_auto_done = true;
    var flat = t[1] >= 2 * h;                                       // Top area ≥ 2 × Side's length × height
    var heavy = t[0] * t[1] * h / 1000 * 1.2 > SOLID_ASK_G;        // grams if the box printed solid
    return !!views.pattern || (flat && heavy);
  }
  function wallHint(o){
    if(o.wall_auto && Number(o.wall) === AUTO_WALL) return 'Hollow cover, 3 mm walls (type 0 for solid).';
    if(o.wall === 0) return 'Solid block (you typed 0). Type e.g. 3 for a hollow cover.';
    return 'A cover or shell: e.g. 3. Type 0 for a solid block.';
  }
  function focusWall(){
    var w = document.getElementById('cal-part-wall'); if(!w) return;
    try{ w.scrollIntoView({ block: 'center', behavior: 'smooth' }); w.focus({ preventScroll: true }); }catch(e){}
    w.style.borderColor = '#ff8a7a'; w.style.boxShadow = '0 0 0 2px rgba(255,138,122,.4)';
  }
  // The main button and the red line above it follow the last preview: a heavy part with the
  // wall box empty gets "Set wall thickness" instead of a 28 kg download one tap away.
  function wallGate(){
    var b = document.getElementById('cal-part-build'), ww = document.getElementById('cal-part-wall-warn');
    if(!b) return;
    var o = o3(), i = lastInfo;
    var g = (i && i.volume_mm3 > 0 && i.kind !== 'shell' && !i.wall_mm) ? i.volume_mm3 / 1000 * 1.2 : 0;
    var need = g > SOLID_ASK_G && o.wall == null && !solidOk;
    if(need){
      b.setAttribute('data-needs-wall', '1'); b.textContent = '✏️ Set wall thickness';
      b.title = 'Type a wall thickness first (e.g. 3), or 0 to print it solid';
    }else{
      var split = window.CalibSplit && document.getElementById('cal-part-build-zip') &&
                  document.getElementById('cal-part-build-zip').style.display !== 'none';
      b.removeAttribute('data-needs-wall'); b.textContent = split ? '🧊 Whole part STL' : '🧊 Download STL';
      b.title = b.getAttribute('data-tip') || 'An STL for the printer';
    }
    if(ww){
      ww.style.display = need ? '' : 'none';
      ww.textContent = need ? 'This would print solid: ' + (g / 1000).toFixed(1) + ' kg of plastic. Type a wall thickness ' +
                              '(e.g. 3) in “Make it a shell”, or 0 to print it solid.' : '';
    }
  }

  function render(){
    var card = document.getElementById('cal-part-card'); if(!card) return;
    var job = J(); if(!job) return;
    var p = job.part(), o = p.opts, touch = coarse();
    var nViews = ['top', 'side', 'end'].filter(function(r){ return p.views[r]; }).length;
    card.innerHTML = '';
    // Layout. On a 390 px phone the first screen used to be all view rows, the part itself a
    // scroll away; now the part comes first and the views fold into one line ("Top 900 × 160 ✓
    // · Side 900 × 25 ✓ · End —  Edit views ▸"). At 1100 px and wider the controls and the
    // part sit side by side, instead of a 670 px column with the preview under the footer.
    var narrow = touch || (window.innerWidth || 1000) < 700, wide = !touch && (window.innerWidth || 0) >= 1100;
    card.style.width = wide ? 'min(1180px,100%)' : 'min(640px,100%)';
    var L = card, Rc = card;
    if(wide){
      var grid = document.createElement('div'); grid.id = 'cal-part-cols';
      grid.style.cssText = 'display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.1fr);gap:16px;align-items:start;';
      L = document.createElement('div'); L.id = 'cal-part-col-l'; L.style.minWidth = '0';
      Rc = document.createElement('div'); Rc.id = 'cal-part-col-r'; Rc.style.cssText = 'min-width:0;position:sticky;top:0;';
      grid.append(L, Rc);
    }
    var hd = document.createElement('div'); hd.style.cssText = 'display:flex;align-items:center;gap:10px;margin-bottom:6px;';
    var t = document.createElement('div'); t.textContent = 'Build a 3D part from views'; t.style.cssText = 'font-weight:700;font-size:16px;flex:1;';
    var x = document.createElement('button'); x.type = 'button'; x.textContent = '✕'; x.setAttribute('aria-label', 'Close');
    x.style.cssText = 'min-width:44px;min-height:44px;border-radius:8px;background:none;color:#9aa;border:1px solid #2a3540;cursor:pointer;';
    x.onclick = close;
    hd.append(t, x); card.appendChild(hd);
    if(wide) card.appendChild(grid);
    var viewsHost = L, viewsDet = null;
    if(narrow && nViews){
      viewsDet = document.createElement('details'); viewsDet.id = 'cal-part-views';
      viewsDet.style.cssText = 'margin:0 0 8px;border:1px solid #22303a;border-radius:9px;padding:0 9px;';
      var vsum = document.createElement('summary'); vsum.id = 'cal-part-views-sum';
      vsum.style.cssText = 'list-style:none;cursor:pointer;min-height:44px;display:flex;align-items:center;gap:8px;font-size:12.5px;color:#cde;';
      var vtx = document.createElement('span'); vtx.style.cssText = 'flex:1;min-width:0;line-height:1.35;padding:6px 0;';
      vtx.innerHTML = viewsLine(p);
      var vgo = document.createElement('span'); vgo.style.cssText = 'flex:none;color:#7fd8ef;font-weight:600;';
      vsum.append(vtx, vgo);
      viewsDet.appendChild(vsum);
      var anyFlag = ALL_ROLES.some(function(r){ var w = p.views[r]; return w && (w.orphan || w.unscaled || w.photo_removed); });
      viewsDet.open = viewsOpen != null ? viewsOpen : anyFlag;
      vgo.textContent = viewsDet.open ? 'Hide ▾' : 'Edit views ▸';
      viewsDet.addEventListener('toggle', function(){ viewsOpen = viewsDet.open; vgo.textContent = viewsDet.open ? 'Hide ▾' : 'Edit views ▸'; });
      viewsHost = viewsDet;
    }
    var sub = document.createElement('div'); sub.id = 'cal-part-intro';
    sub.style.cssText = 'font-size:12.5px;color:#9fb2bb;margin-bottom:10px;line-height:1.45;';
    // Lining views up means nothing until there are two of them.
    sub.textContent = 'Each view is a traced outline, from whichever photo shows it best (select an outline, then 🧩 Use in 3D part). ' +
      (nViews >= 2 ? 'The part keeps only what every view agrees is material. ✨ Line up turns the views to agree (or use ⟲ Turn / ⇋ Flip ends / ⇵ Flip over).' : '');
    viewsHost.appendChild(sub);
    // Photos in the part but under two views: the guided build walks them, Top, Side, End.
    var nPhotos = (job.photos ? job.photos().length : 0);
    if(nViews < 2 && nPhotos >= 2 && window.CalibGuided){
      var gb = document.createElement('button'); gb.type = 'button'; gb.id = 'cal-part-guided';
      gb.textContent = '🪄 Guided build — use my ' + nPhotos + ' photos as Top, Side, End';
      gb.style.cssText = 'min-height:44px;width:100%;margin:0 0 8px;border-radius:10px;cursor:pointer;background:#00d4ff;color:#000;border:none;font:700 14px Segoe UI,system-ui,sans-serif;';
      gb.onclick = function(){ close(); window.CalibGuided.start(); };
      L.appendChild(gb);
    }
    if(viewsDet) L.appendChild(viewsDet);

    ROLES.forEach(function(r){
      var v = p.views[r[0]];
      if(r[0] === 'pattern' && !v) return;        // said below the part instead (patternHint)
      var row = document.createElement('div'); row.id = 'cal-part-row-' + r[0];
      row.style.cssText = 'display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:7px 9px;border:1px solid #22303a;border-radius:9px;margin-bottom:6px;';
      var meta = document.createElement('div'); meta.style.cssText = 'flex:1 1 150px;min-width:0;';
      // A view that is not following a live, scaled outline says why, in amber — "follows its
      // outline" under a view whose photo was removed, or has no scale, was simply untrue.
      var flag = !v ? null
        : v.photo_removed ? (typeof v.photo_removed === 'string' ? v.photo_removed : 'its photo was removed — using the last copy (it can’t be edited)')
        : v.orphan ? 'its outline was deleted — using the last copy'
        : v.unscaled ? (typeof v.unscaled === 'string' ? v.unscaled : UNSCALED) : null;
      var scaled = v && Number(v.scale) > 0 && Math.abs(Number(v.scale) - 1) > 1e-6;
      // One flip of the Top is a reflection (two make a half turn): the part comes out the
      // other hand from the photo. Right only for a photo of the underside — a user who
      // flipped the Top to make a turned-over STL "look right" in CAD got a mirrored part.
      var mirrorTop = v && r[0] === 'top' && (!!v.flip_h !== !!v.flip_v);
      var nHoles = (v && r[0] !== 'cavity' && Array.isArray(v.holes)) ? v.holes.length : 0;
      meta.innerHTML = '<b>' + esc(r[1]) + '</b> <span style="font-size:12px;color:' + (v ? '#9fe6c2' : '#7f8f98') + ';">' +
        (v ? ((v.size_mm ? v.size_mm[0].toFixed(1) + ' × ' + v.size_mm[1].toFixed(1) + ' mm' : 'set') +
              ((v.rot || v.flip_h || v.flip_v) ? ' · turned' : '')) : 'not set — ' + esc(r[0] === 'pattern' ? PATTERN_NOTE : r[2])) + '</span>' +
        (scaled ? '<br><span data-scaled="' + r[0] + '" style="font-size:12px;color:#9fd3ff;">scaled ×' + Number(v.scale).toFixed(3) +
                  (v.scale_note ? ' — ' + esc(v.scale_note) : '') + '</span>' : '') +
        (flag ? '<br><span data-flag="' + r[0] + '" style="font-size:12px;color:#f3c969;">⚠ ' + esc(flag) + '</span>'
         : (v && v.ann_id != null ? '<br><span style="font-size:11.5px;color:#7f9aa5;">follows its outline' +
            (v.updated ? ' · updated ' + esc(new Date(v.updated).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'})) : '') + '</span>' : '')) +
        (nHoles ? '<br><button type="button" data-act="holes" data-role="' + r[0] + '" aria-pressed="' + (!v.no_holes) + '" ' +
                  'style="min-height:44px;margin-top:3px;padding:3px 10px;border-radius:8px;cursor:pointer;font-size:12.5px;' +
                  (v.no_holes ? 'background:#151515;color:#9fb2bb;border:1px solid #2a3540;' : 'background:#10262e;color:#9fe6c2;border:1px solid #2b5560;') + '">' +
                  (v.no_holes ? '☐ ' : '☑ ') + 'Cut its ' + nHoles + ' hole' + (nHoles === 1 ? '' : 's') + ' through</button>' : '') +
        (mirrorTop ? '<br><span data-mirror-top="1" style="font-size:12px;color:#f3c969;">⚠ flipped: the part is now a mirror image of the photo — ' +
                     'right only if the photo shows its underside. Use ⟲ to turn it instead.</span>' : '');
      row.appendChild(meta);
      var hb = meta.querySelector('button[data-act="holes"]');
      if(hb) hb.onclick = function(){ v.no_holes = !v.no_holes; job.savePart(); render(); };
      if(v){
        // The icons alone (⟲ ⇋ ⇵) meant nothing on a phone, where their titles never show.
        var acts = [['rot', '⟲ Turn', 'Turn a quarter turn'], ['fliph', '⇋ Flip ends', 'Flip end for end'], ['flipv', '⇵ Flip over', 'Flip upside down'],
                    ['clear', '✕ Remove', 'Remove this view']];
        if(scaled) acts.unshift(['unscale', '↶ Undo match', 'Undo the scale match']);
        acts.forEach(function(b){
          var btn = document.createElement('button'); btn.type = 'button'; btn.textContent = b[1]; btn.title = b[2];
          btn.setAttribute('data-act', b[0]); btn.setAttribute('aria-label', b[2] + ' (' + r[1] + ')');
          btn.style.cssText = 'min-width:44px;min-height:44px;padding:0 9px;border-radius:8px;background:#151515;color:#cde;border:1px solid #2a3540;cursor:pointer;font:12.5px Segoe UI,system-ui,sans-serif;';
          btn.onclick = function(){
            if(b[0] === 'clear'){ job.clearPartView(r[0]); render(); return; }
            if(b[0] === 'unscale'){ undoScale(r[0]); return; }
            if(b[0] === 'rot') v.rot = ((v.rot || 0) + 1) % 4;
            if(b[0] === 'fliph') v.flip_h = !v.flip_h;
            if(b[0] === 'flipv') v.flip_v = !v.flip_v;
            job.savePart(); render();
          };
          row.appendChild(btn);
        });
        var mv = document.createElement('select'); mv.setAttribute('data-act', 'move');
        mv.setAttribute('aria-label', 'Move the ' + r[1] + ' outline to another view');
        mv.title = 'Wrong view? Move this outline to another one';
        mv.style.cssText = 'min-height:44px;max-width:110px;border-radius:8px;background:#151515;color:#cde;border:1px solid #2a3540;';
        var o0 = document.createElement('option'); o0.value = ''; o0.textContent = 'Move to…'; mv.appendChild(o0);
        ROLES.forEach(function(q){
          if(q[0] === r[0]) return;
          var oo = document.createElement('option'); oo.value = q[0];
          oo.textContent = q[1] + (p.views[q[0]] ? ' (swap)' : ''); mv.appendChild(oo);
        });
        mv.onchange = function(){ if(mv.value) move(r[0], mv.value); };
        row.appendChild(mv);
        if(AXES[r[0]]) row.appendChild(cornerToggle(r[0], v));
      }
      viewsHost.appendChild(row);
      if(v && r[0] === 'side'){
        // A side profile traced of one end only (the toe, photographed close) shapes that end;
        // the rest of the length continues at the height of its cut edge.
        var cv = document.createElement('label');
        cv.style.cssText = 'display:flex;gap:8px;align-items:center;font-size:12.5px;color:#9fb2bb;margin:-2px 0 8px 10px;';
        cv.appendChild(document.createTextNode('This side profile covers'));
        var sel = document.createElement('select'); sel.id = 'cal-part-sidecovers';
        sel.style.cssText = 'min-height:40px;border-radius:8px;background:#0b1013;color:#eef;border:1px solid #29414c;';
        [['all', 'the whole length'], ['start', 'only the left end (as drawn below)'], ['end', 'only the right end (as drawn below)']]
          .forEach(function(op){ var o = document.createElement('option'); o.value = op[0]; o.textContent = op[1]; sel.appendChild(o); });
        sel.value = v.covers || 'all';
        sel.onchange = function(){ if(sel.value === 'all') delete v.covers; else v.covers = sel.value; job.savePart(); schedulePreview(); };
        cv.appendChild(sel);
        viewsHost.appendChild(cv);
      }
      if(v && r[0] === 'pattern') viewsHost.appendChild(patternRow(p, v));
      // 🔩 Holes (n): types, sizes and spacings of the holes traced in this outline.
      if(v && r[0] !== 'cavity' && H() && (r[0] === 'pattern' || (Array.isArray(v.holes) && v.holes.length))){
        var isPat = r[0] === 'pattern';
        var fr = isPat ? (v.target || 'top') : r[0];
        // At the top level, not inside the folded "Edit views ▸": setting what each hole is
        // is the main fit-first-time step, and it took 3+ taps and a scroll to reach.
        (viewsDet ? L : viewsHost).appendChild(H().section({ role: r[0], v: v, src: isPat ? 'pattern' : 'view',
          featRole: fr, name: isPat ? 'hole pattern' : LABEL[r[0]] + ' view',
          save: function(){ job.savePart(); }, preview: schedulePreview, info: function(){ return lastInfo; },
          // The small map of the holes (the preview's outline of that view), and whether the part
          // is a cover open underneath (an insert then goes in from the underside).
          shape: function(){ return lastPv && lastPv.views ? lastPv.views[fr] : null; },
          hollow: function(){ var oo = J().part().opts; return !!oo.wall && oo.open_side !== 'top'; } }));
      }
    });

    // The part itself, turnable — a flipped view or a wrong chamfer shows here at a glance,
    // where the three flat silhouettes below make you work it out.
    var v3 = document.createElement('div'); v3.id = 'cal-part-3d-wrap';
    v3.style.cssText = 'position:relative;background:#0b1013;border:1px solid #22303a;border-radius:10px;margin-bottom:8px;';
    var cv3 = document.createElement('canvas'); cv3.id = 'cal-part-3d';
    // On a phone a one-finger vertical swipe scrolls the dialog (pan-y): with touch-action
    // none, a swipe that started on the canvas tipped the part over and the downloads below
    // could not be reached from there.
    cv3.style.cssText = 'display:block;width:100%;height:' + (touch ? 'min(300px,40vh)' : 'min(440px,55vh)') + ';' +
      'touch-action:' + (touch ? 'pan-y' : 'none') + ';cursor:grab;border-radius:10px;';
    var hintTxt = touch ? 'drag sideways to turn · pinch to zoom · double-tap to reset'
                        : 'drag to turn · scroll to zoom · double-click to reset';
    cv3.setAttribute('aria-label', 'The part in 3D — ' + hintTxt);
    v3.appendChild(cv3);
    var bar3 = document.createElement('div');
    bar3.style.cssText = 'position:absolute;left:8px;top:8px;display:flex;gap:6px;flex-wrap:wrap;';
    [['iso', 'Iso'], ['top', 'Top'], ['side', 'Side'], ['end', 'End'], ['under', 'Under']].forEach(function(b){
      var bt = document.createElement('button'); bt.type = 'button'; bt.textContent = b[1]; bt.setAttribute('data-view3d', b[0]);
      bt.style.cssText = 'min-height:40px;min-width:40px;padding:3px 10px;border-radius:7px;background:rgba(21,26,31,.85);color:#cfe6ee;border:1px solid #29414c;font-size:12px;cursor:pointer;';
      bt.onclick = function(){ setView3d(b[0]); };
      bar3.appendChild(bt);
    });
    if(nViews >= 2){
      var lu = document.createElement('button'); lu.type = 'button'; lu.id = 'cal-part-lineup'; lu.textContent = '✨ Line up';
      lu.title = 'Turn and flip the Side and End to agree with the Top';
      lu.style.cssText = 'min-height:40px;padding:3px 12px;border-radius:7px;background:#00d4ff;color:#000;border:none;font-weight:700;font-size:12px;cursor:pointer;';
      lu.onclick = function(){ lineUp(lu); };
      bar3.appendChild(lu);
    }
    // The built size against the real part's (calib.check.js), into the diagnostics log.
    if(window.CalibCheck){
      var ck = document.createElement('button'); ck.type = 'button'; ck.id = 'cal-part-truth'; ck.textContent = '✓ Real size';
      ck.title = 'Type the real part\'s length, width and height — the difference goes in the diagnostics log';
      ck.style.cssText = 'min-height:40px;padding:3px 10px;border-radius:7px;background:rgba(21,26,31,.85);color:#cfe6ee;border:1px solid #29414c;font-size:12px;cursor:pointer;';
      ck.onclick = function(){ window.CalibCheck.part(); };
      bar3.appendChild(ck);
    }
    v3.appendChild(bar3);
    // Line up's word on the arrangement shown, while the views are still the ones it lined up.
    if(_lineMsg && _arr && _arr.sig === viewsSig(p)){
      var ln = document.createElement('div'); ln.id = 'cal-part-lineup-note'; ln.textContent = _lineMsg;
      ln.style.cssText = 'position:absolute;left:10px;right:10px;top:52px;font-size:12px;line-height:1.4;color:#9fe6c2;' +
        'background:rgba(11,16,19,.85);border:1px solid #23414a;border-radius:8px;padding:5px 8px;pointer-events:none;';
      v3.appendChild(ln);
    }
    var hint3 = document.createElement('div'); hint3.id = 'cal-part-3d-hint';
    hint3.style.cssText = 'position:absolute;right:10px;bottom:6px;font-size:11px;color:#6f8791;pointer-events:none;';
    hint3.textContent = hintTxt;
    v3.appendChild(hint3);
    // A refused preview says why over the empty 3D area, with its buttons: a blank box with the
    // reason only in the footer read as "nothing happened".
    var msg3 = document.createElement('div'); msg3.id = 'cal-part-3d-msg';
    msg3.style.cssText = 'display:none;position:absolute;left:8px;right:8px;top:56px;max-height:calc(100% - 64px);overflow:auto;' +
      'font-size:12.5px;line-height:1.45;color:#f0d3c6;background:rgba(17,22,26,.94);border:1px solid #5d3a2c;border-radius:9px;padding:8px 10px;';
    msg3.addEventListener('click', statusClick);
    v3.appendChild(msg3);
    hook3d(cv3);

    // One view and nothing standing in for the size it cannot show: the preview stays empty,
    // and the only instruction used to be under it, below the fold. Say it here, on the field.
    var lack = missingAxis(p.views);
    var note = null;
    if(needsDepth(p.views, o)){
      note = document.createElement('div'); note.id = 'cal-part-onenote';
      note.style.cssText = 'margin:10px 0 0;padding:8px 10px;border-radius:9px;background:#2a2416;border:1px solid #5d4a22;color:#e8cf9a;font-size:12.5px;line-height:1.45;';
      note.textContent = 'One view so far. Type the part’s ' + lack + ' to preview it, or add a ' + ASK_FOR[lack] + ' view.';
    }
    // Normally the part comes straight under its views, in sight while they are turned and
    // flipped. With one view it is empty until that size is typed, so the field comes first.
    if(note) L.appendChild(note);
    else if(wide) Rc.appendChild(v3);
    else if(viewsDet) L.insertBefore(v3, viewsDet);
    else L.appendChild(v3);
    var opts = document.createElement('div'); opts.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px;margin:10px 0 4px;';
    var fDepth = field(DEPTH_LABEL[lack] || DEPTH_LABEL.height, 'cal-part-depth', o.depth, { placeholder: 'from views' });
    if(note){
      fDepth.el.style.borderColor = '#f3c969'; fDepth.el.style.boxShadow = '0 0 0 2px rgba(243,201,105,.35)';
    }
    // "Hollow — wall" did not read as "cover" to a non-CAD user, and the 900 mm step-pad cover
    // came out a solid 3.6-litre block (about 4.5 kg of ASA) with nothing pointing at the cost.
    // In the final walkthrough a Top + Side cover still opened solid ("23370 cm³ ≈ 28.0 kg of
    // plastic") with 🧊 Download STL the bright button: a long, flat part, or one carrying a
    // hole pattern, now starts hollow with 3 mm walls, and says how to make it solid.
    var autoWall = wantsShell(p.views, o);
    if(autoWall){ o.wall = AUTO_WALL; o.wall_auto = true; job.savePart(); }
    var fWall = field('Make it a shell: wall thickness (mm)', 'cal-part-wall', o.wall,
                      { placeholder: 'e.g. 3 (0 = solid)', hint: wallHint(o) });
    fWall.el.addEventListener('input', function(){ delete o.wall_auto; });
    opts.append(fDepth.wrap, fWall.wrap);
    var cav = null;
    if(p.views.cavity){
      cav = {
        view: field('Cavity traced in', 'cal-part-cavview', o.cavity_view || 'end', { options: [['end', 'End view'], ['side', 'Side view'], ['top', 'Top view']] }),
        clr: field('Fit clearance (mm)', 'cal-part-clearance', (o.clearance != null && o.clearance !== '') ? o.clearance : 0.4, { hint: 'Gap all round, so it slips over.' }),
        open: field('Cavity runs', 'cal-part-cavopen', o.cavity_open || 'through', { options: [['through', 'all the way through'], ['min', 'in from the start'], ['max', 'in from the far end']] }),
        dep: field('…this far (mm)', 'cal-part-cavdepth', o.cavity_depth, { placeholder: 'all the way' }),
        align: field('If from another photo, sit it', 'cal-part-cavalign', o.cavity_align || 'bottom', { options: [['bottom', 'at the bottom'], ['center', 'centred'], ['top', 'at the top']] }),
      };
      opts.append(cav.view.wrap, cav.clr.wrap, cav.open.wrap, cav.dep.wrap, cav.align.wrap);
    }
    L.appendChild(opts);

    // Sizes already measured on the part: a tape on the real cover beats any photo's scale.
    var kn = o.known || {};
    var known = document.createElement('div'); known.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 4px;';
    var fKnown = ['length', 'width', 'height'].map(function(ax){
      return field('Exact ' + ax + ' if you measured it (mm)', 'cal-part-known-' + ax, kn[ax],
                   { placeholder: 'optional', hint: 'Resizes the part to it.' });
    });
    fKnown.forEach(function(f){ known.appendChild(f.wrap); });
    L.appendChild(known);
    // With no Side view the ends come out square; a sloped, rounded toe can be typed instead.
    var fSlope = null, fRad = null;
    if(!p.views.side){
      var en = o.ends || {};
      var ends = document.createElement('div'); ends.id = 'cal-part-ends';
      ends.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 4px;';
      fSlope = field('Slope the ends (°, 0 = square)', 'cal-part-end-slope', en.slope_deg,
                     { placeholder: 'square', hint: 'No Side photo: the toe’s angle.' });
      fRad = field('Round the ends’ top edge (mm)', 'cal-part-end-radius', en.radius_mm, { placeholder: 'sharp', hint: 'Its radius; empty = sharp.' });
      ends.append(fSlope.wrap, fRad.wrap);
      L.appendChild(ends);
    }
    // With no End view the long edges come out square. An End photo taken at an angle traces
    // as a skewed, wavy profile (on a customer's step pad, 2% of the deck reached the bed);
    // removing that view (✕) and typing the cross-section gives the clean cover instead.
    var fSecRad = null, fDraft = null;
    if(!p.views.end){
      var sc = o.section || {};
      var sec = document.createElement('div'); sec.id = 'cal-part-section';
      sec.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 4px;';
      fSecRad = field('Round the long top edges (mm)', 'cal-part-sec-radius', sc.radius_mm,
                      { placeholder: 'sharp', hint: 'No End photo: their radius; empty = sharp.' });
      fDraft = field('Taper the sides (°, 0 = straight up)', 'cal-part-sec-draft', sc.draft_deg,
                     { placeholder: 'upright', hint: 'Leans the long sides in towards the top.' });
      sec.append(fSecRad.wrap, fDraft.wrap);
      L.appendChild(sec);
    }

    var flags = document.createElement('div'); flags.style.cssText = 'display:flex;flex-wrap:wrap;gap:0 16px;margin:4px 0 8px;';
    var cMirror = check('Mirror — the matching part for the other side', 'cal-part-mirror', o.mirror);
    var cUpside = check('Upside down for printing', 'cal-part-upside', o.upside_down);
    // Hollow: open underneath (a cover over something) or on top (a tray, a basket, a bin).
    var cOpenTop = check('Open on top — a tray, basket or bin (not a cover)', 'cal-part-opentop', o.open_side === 'top');
    // A cover already downloads plate-down, open side up — ready to print. Ticking a box
    // called "Upside down for printing" turned it open side down over a deck that then needed
    // supports; with a wall, say what ticking it really does.
    function upsideLabel(){
      var walled = !!num(fWall.el);
      cUpside.text.textContent = walled ? (cOpenTop.el.checked ? 'Turn over: base up (needs supports)' : 'Turn over: open side down (needs supports)')
                                        : 'Upside down for printing';
      cOpenTop.wrap.style.display = walled ? 'flex' : 'none';
    }
    flags.append(cMirror.wrap, cOpenTop.wrap, cUpside.wrap);
    L.appendChild(flags);
    // The hole pattern of the mating part, until there is one.
    if(!p.views.pattern && nViews){
      var ph = document.createElement('div'); ph.id = 'cal-part-pattern-hint';
      ph.style.cssText = 'font-size:12px;color:#7f9aa5;line-height:1.45;margin:0 0 8px;';
      ph.textContent = '🔩 Hole pattern (optional): ' + PATTERN_NOTE + ' Select its outline on that photo, then 🧩 Use in 3D part → Hole pattern.';
      L.appendChild(ph);
    }
    if(note) (wide ? Rc : L).appendChild(v3);

    function num(el){ var v = parseFloat(el.value); return (isFinite(v) && v > 0) ? v : null; }
    upsideLabel();
    function sync(){
      // 0 is kept: "solid, on purpose" (no more nagging); empty is "not decided yet".
      var wv = parseFloat(fWall.el.value);
      o.depth = num(fDepth.el); o.wall = (isFinite(wv) && wv > 0) ? wv : (fWall.el.value.trim() !== '' && wv === 0 ? 0 : null);
      var wh = fWall.wrap.querySelector('.cal-part-hint'); if(wh) wh.textContent = wallHint(o);
      o.mirror = cMirror.el.checked; o.upside_down = cUpside.el.checked;
      if(cOpenTop.el.checked) o.open_side = 'top'; else delete o.open_side;
      var k = {};
      fKnown.forEach(function(f, i){ var v = num(f.el); if(v) k[['length', 'width', 'height'][i]] = v; });
      if(Object.keys(k).length) o.known = k; else delete o.known;
      if(fSlope){
        var sd = num(fSlope.el), rd = num(fRad.el);
        if(sd || rd) o.ends = { slope_deg: sd || 0, radius_mm: rd || 0 }; else delete o.ends;
      }
      if(fSecRad){
        var sr = num(fSecRad.el), dr = num(fDraft.el);
        if(sr || dr) o.section = { radius_mm: sr || 0, draft_deg: dr || 0 }; else delete o.section;
      }
      if(cav){
        o.cavity_view = cav.view.el.value; o.cavity_open = cav.open.el.value; o.cavity_align = cav.align.el.value;
        var c = parseFloat(cav.clr.el.value); o.clearance = (isFinite(c) && c >= 0) ? c : 0.4;
        o.cavity_depth = num(cav.dep.el);
      }
      upsideLabel(); wallGate();
      job.savePart(); schedulePreview();
    }
    [fDepth.el, fWall.el, cMirror.el, cUpside.el, cOpenTop.el].concat(fKnown.map(function(f){ return f.el; }))
      .concat(fSlope ? [fSlope.el, fRad.el] : [])
      .concat(fSecRad ? [fSecRad.el, fDraft.el] : [])
      .concat(cav ? [cav.view.el, cav.clr.el, cav.open.el, cav.dep.el, cav.align.el] : [])
      .forEach(function(el){ el.addEventListener('change', sync); el.addEventListener('input', sync); });

    var pv = document.createElement('div'); pv.id = 'cal-part-preview';
    pv.style.cssText = 'background:#0b1013;border:1px solid #22303a;border-radius:10px;min-height:120px;padding:6px;';
    (wide ? Rc : card).appendChild(pv);
    // On a phone the sticky footer holds only the one-line summary and the downloads: with the
    // fit, bed and hollow notes in it too it was 259 px of an 844 px screen, scrolling inside
    // itself, with the preview and the Known fields behind it. The notes scroll with the page.
    split = touch || (window.innerWidth || 1000) < 700;
    var notesBox = document.createElement('div'); notesBox.id = 'cal-part-notes';
    notesBox.style.cssText = 'display:none;font-size:12.5px;line-height:1.45;color:#9fb2bb;margin:8px 0 0;padding:6px 9px;' +
      'border:1px solid #22303a;border-radius:9px;';
    notesBox.addEventListener('click', statusClick);
    card.appendChild(notesBox);

    // Print bed: kept per viewer, not in the job — it is the printer's, not the part's.
    card.appendChild(bedRowEl());
    // ✂ Split into pieces that fit the bed (calib.split.js): shown when the part is too big.
    if(window.CalibSplit){
      card.appendChild(window.CalibSplit.section({ opts: function(){ return J().part().opts; }, save: function(){ job.savePart(); },
        preview: schedulePreview, info: function(){ return lastInfo; }, bed: bed, touch: touch,
        buildOk: function(){ var b = document.getElementById('cal-part-build'); return !!b && !b.disabled; } }));
    }
    // 📄 The holes on paper or a thin plate first (calib.fit.js).
    if(window.CalibFit && typeof window.CalibFit.checkSection === 'function'){
      var fcs = window.CalibFit.checkSection(); if(fcs) card.appendChild(fcs);
    }

    // ✅ Job done comes after printing, so it sits under everything, by the downloads — not in
    // the 3D bar beside Line up and Real size, before anything was downloaded.
    if(window.CalibJobDone){
      var jdr = document.createElement('div'); jdr.id = 'cal-part-after';
      jdr.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;margin:10px 0 0;font-size:12.5px;color:#9fb2bb;';
      jdr.appendChild(document.createTextNode('After printing:'));
      var jd = document.createElement('button'); jd.type = 'button'; jd.id = 'cal-part-jobdone'; jd.textContent = '✅ Job done — how did it go?';
      jd.style.cssText = 'min-height:44px;padding:4px 12px;border-radius:8px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;';
      jd.onclick = function(){ window.CalibJobDone.open(); };
      jdr.appendChild(jd);
      card.appendChild(jdr);
    }
    // Status and downloads stay in sight at the bottom: on a phone the dialog is three
    // screens tall, and a refused build used to say why only at the very end of it.
    var foot = document.createElement('div'); foot.id = 'cal-part-foot';
    // bottom: minus the dialog's own padding, so it sits on the screen's edge, not above it.
    foot.style.cssText = 'position:sticky;bottom:calc(-1 * clamp(6px,3vw,18px));z-index:2;background:#11161a;margin:10px -16px 0;' +
      'padding:6px 16px 12px;border-top:1px solid #22303a;border-radius:0 0 14px 14px;';
    var st = document.createElement('div'); st.id = 'cal-part-status';
    // On a phone the footer is one line plus the downloads (a refusal is also shown over the
    // empty 3D view): 110-250 px of footer left little of an 844 px screen to scroll in.
    st.style.cssText = 'font-size:12.5px;line-height:1.45;color:#9fb2bb;min-height:18px;overflow:auto;max-height:' + (narrow ? '4.4em' : '30vh') + ';';
    st.addEventListener('click', statusClick);
    foot.appendChild(st);
    var acts = document.createElement('div'); acts.style.cssText = 'display:flex;gap:9px;margin-top:8px;flex-wrap:wrap;';
    var build = document.createElement('button'); build.type = 'button'; build.id = 'cal-part-build';
    build.textContent = '🧊 Download STL';
    build.style.cssText = 'min-height:46px;padding:10px 20px;border-radius:10px;background:#00d4ff;color:#000;border:none;font-weight:700;font-size:15px;cursor:pointer;';
    build.title = 'An STL for the printer'; build.setAttribute('data-tip', build.title);
    build.onclick = function(){
      if(build.getAttribute('data-needs-wall')){ focusWall(); return; }
      download('stl');
    };
    // Red, right above the button, while a heavy part would print solid and no wall was chosen.
    var wallWarn = document.createElement('div'); wallWarn.id = 'cal-part-wall-warn';
    wallWarn.style.cssText = 'display:none;margin-top:6px;font-size:12.5px;line-height:1.4;color:#ff8a7a;font-weight:600;';
    foot.appendChild(wallWarn);
    acts.appendChild(build);
    // For CAD: a real solid with one face per flat side, which Fusion can edit — an STL comes
    // in as a mesh whose every triangle becomes its own face.
    [['step', touch ? '📐 STEP' : '📐 STEP (edit in CAD)', 'A solid body for Fusion / CAD: one face per flat side, ready to edit'],
     ['obj', 'OBJ', 'A mesh with one polygon per flat side, for programs that take meshes']].forEach(function(f){
      var bb = document.createElement('button'); bb.type = 'button'; bb.id = 'cal-part-build-' + f[0];
      bb.textContent = f[1]; bb.title = f[2]; bb.setAttribute('data-tip', f[2]);
      bb.style.cssText = 'min-height:46px;padding:10px ' + (touch ? '12px' : '16px') + ';border-radius:10px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;font-weight:600;font-size:14px;cursor:pointer;';
      bb.onclick = function(){ download(f[0]); };
      acts.appendChild(bb);
    });
    if(window.CalibSplit) acts.appendChild(window.CalibSplit.zipButton(function(){ download('zip'); }));
    foot.appendChild(acts);
    card.appendChild(foot);
    schedulePreview();
  }

  // ---- print bed ---------------------------------------------------------------------------
  // A 700 mm cover fits no common bed (220-360 mm, and a 350 mm bed's diagonal is 495 mm),
  // and nothing said so until the slicer did. Every slicer can cut a part; this says how many
  // pieces and where, before the download.
  var BED_KEY = 'camscan.printBed';
  // A saved printer profile (🎯 Printer fit, calib.fit.js) knows its bed; the built-in Default,
  // never saved, leaves it to the fields here.
  function profileBed(){
    var F = window.CalibFit, a = null;
    if(!F || typeof F.active !== 'function') return null;
    try{ a = F.active(); }catch(e){ return null; }
    if(!a || !a.updated || !Array.isArray(a.bed_mm) || !(Number(a.bed_mm[0]) > 0) || !(Number(a.bed_mm[1]) > 0)) return null;
    return { bed: [Number(a.bed_mm[0]), Number(a.bed_mm[1])], name: a.name || '' };
  }
  // A bed typed in the Build dialog before it moved to 🎯 Printer fit (kept in this browser).
  function storedBed(){
    try{
      var b = JSON.parse(localStorage.getItem(BED_KEY));
      if(Array.isArray(b) && Number(b[0]) > 0 && Number(b[1]) > 0) return [Number(b[0]), Number(b[1])];
    }catch(e){}
    return null;
  }
  function bed(){
    var pb = profileBed(); if(pb) return pb.bed;
    var sb = storedBed(); if(sb) return sb;
    // The built-in Default's bed, as 🎯 Printer fit shows it.
    try{
      var a = window.CalibFit && window.CalibFit.active ? window.CalibFit.active() : null;
      if(a && Array.isArray(a.bed_mm) && Number(a.bed_mm[0]) > 0 && Number(a.bed_mm[1]) > 0) return [Number(a.bed_mm[0]), Number(a.bed_mm[1])];
    }catch(e){}
    return [256, 256];
  }
  function setBed(b){ try{ localStorage.setItem(BED_KEY, JSON.stringify(b)); }catch(e){} }
  // The bed row: the printer profile's bed and a link to 🎯 Printer fit, or the two fields.
  // The bed row: one line of text and a link to 🎯 Printer fit, the one place the bed is set.
  // It used to be editable here too, and which of the two a build used was anyone's guess.
  // Under it, the first-layer chamfer the STL gets, with a switch to leave it off this part.
  function bedRowEl(){
    var row = document.createElement('div'); row.id = 'cal-part-bedrow';
    row.style.cssText = 'display:flex;flex-direction:column;gap:2px;margin:8px 0 0;';
    var F = window.CalibFit, pb = profileBed(), b = bed(), a = null;
    try{ a = (F && typeof F.active === 'function') ? F.active() : null; }catch(e){}
    var line = document.createElement('div'); line.style.cssText = 'display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;';
    var t = document.createElement('div'); t.id = 'cal-part-bed-profile';
    t.style.cssText = 'flex:1 1 200px;font-size:12.5px;color:#9fb2bb;line-height:1.45;';
    var from = pb ? '🎯 Printer fit: “' + pb.name + '”' : storedBed() ? 'set in this browser earlier' : '🎯 Printer fit: ' + ((a && a.name) || 'built-in Default');
    t.textContent = 'Print bed ' + b[0].toFixed(0) + ' × ' + b[1].toFixed(0) + ' mm (' + from + ')';
    line.appendChild(t);
    if(F && typeof F.open === 'function'){
      var ob = document.createElement('button'); ob.type = 'button'; ob.id = 'cal-part-fit-open'; ob.textContent = '🎯 Change printer fit';
      ob.style.cssText = 'min-height:40px;padding:4px 12px;border-radius:8px;background:#151a1f;color:#cfe6ee;border:1px solid #29414c;' +
        'font:600 12.5px Segoe UI,system-ui,sans-serif;cursor:pointer;';
      ob.onclick = function(){ F.open(); };
      line.appendChild(ob);
    }
    row.appendChild(line);
    // The first-layer chamfer (fit_profile bed_chamfer_mm): the profile's size, off per part.
    var c = a && a.bed_chamfer_mm != null && isFinite(Number(a.bed_chamfer_mm)) ? Number(a.bed_chamfer_mm)
          : (F && F.DEFAULTS ? F.DEFAULTS.bed_chamfer_mm : 0.4);
    var job = J(), o = job ? job.part().opts : {};
    var ch = document.createElement('label'); ch.id = 'cal-part-chamfer';
    ch.style.cssText = 'display:flex;gap:8px;align-items:center;font-size:12.5px;color:#cde;min-height:44px;cursor:pointer;';
    var cb = document.createElement('input'); cb.type = 'checkbox'; cb.id = 'cal-part-chamfer-on';
    cb.style.cssText = 'width:20px;height:20px;margin:0;flex:none;';
    var ct = document.createElement('span'); ct.id = 'cal-part-chamfer-text';
    if(c > 0){
      cb.checked = !o.no_chamfer;
      cb.onchange = function(){ if(cb.checked) delete o.no_chamfer; else o.no_chamfer = true; job.savePart(); chamferLine(); schedulePreview(); };
      ch.append(cb, ct);
    }else{
      ch.appendChild(ct);
    }
    ch.setAttribute('data-chamfer-mm', String(c));
    row.appendChild(ch);
    var hint = document.createElement('div'); hint.style.cssText = 'font-size:11.5px;color:#7f9aa5;line-height:1.4;margin:-4px 0 0 28px;';
    hint.textContent = 'A small 45° edge where the STL touches the bed: the squashed first layer then leaves holes and edges true. The size is set in 🎯 Printer fit.';
    row.appendChild(hint);
    setTimeout(chamferLine, 0);
    return row;
  }
  // The chamfer line's words: the profile's size, and what the last preview says it can cut
  // (thin parts get less: solid_export.bed_chamfer_plan cuts it back in 0.1 mm steps).
  function chamferLine(){
    var ch = document.getElementById('cal-part-chamfer'), ct = document.getElementById('cal-part-chamfer-text'); if(!ch || !ct) return;
    var c = Number(ch.getAttribute('data-chamfer-mm')) || 0, cb = document.getElementById('cal-part-chamfer-on');
    if(!(c > 0)){ ct.textContent = 'First-layer chamfer: off (set it in 🎯 Printer fit)'; return; }
    var on = !cb || cb.checked, got = lastInfo && lastInfo.bed_chamfer_mm != null ? Number(lastInfo.bed_chamfer_mm) : null;
    ct.textContent = on ? 'First-layer chamfer ' + c.toFixed(1) + ' mm on the STL' +
                          (got != null && got < c - 0.01 ? ' — cut at ' + got.toFixed(1) + ' mm: the part is thin at the bed' : '')
                        : 'First-layer chamfer: off for this part';
  }
  // A printer profile saved or chosen while the dialog is open: its bed, and a new preview
  // (body() sends its hole compensation and shrink).
  document.addEventListener('camscan-fit-changed', function(){
    var old = document.getElementById('cal-part-bedrow'); if(!old) return;
    old.parentNode.replaceChild(bedRowEl(), old);
    if(lastInfo) showInfo(lastInfo, lastBad);
    schedulePreview();
  });
  // Does an L × W footprint lie on a bed, square to it or turned towards the diagonal?
  function fitsBed(L, W, b){
    for(var d = 0; d <= 90; d += 0.5){
      var t = d * Math.PI / 180, c = Math.cos(t), s = Math.sin(t);
      if(L * c + W * s <= b[0] + 1e-6 && L * s + W * c <= b[1] + 1e-6) return true;
    }
    return false;
  }
  function bedLine(size){
    if(!size || !(size[0] > 0) || !(size[1] > 0)) return '';
    var b = bed(), L = Math.max(size[0], size[1]), W = Math.min(size[0], size[1]);
    if(fitsBed(L, W, b)) return '';
    var name = b[0] === b[1] ? b[0].toFixed(0) + ' mm' : b[0].toFixed(0) + ' × ' + b[1].toFixed(0) + ' mm';
    // Wider than the bed itself: pieces cut across the length would each need the diagonal.
    if(W > Math.max(b[0], b[1]) + 1e-6) return '⚠ Wider than your ' + name + ' bed, even cut into pieces along its length.';
    // The longest piece of this width that still fits, then that many even pieces.
    var lo = 1, hi = L;
    for(var i = 0; i < 40; i++){ var mid = (lo + hi) / 2; if(fitsBed(mid, W, b)) lo = mid; else hi = mid; }
    var n = Math.max(2, Math.ceil(L / lo - 1e-9)), cuts = [];
    for(i = 1; i < n; i++) cuts.push((L * i / n).toFixed(0));
    return '⚠ Larger than your ' + name + ' bed — needs about ' + n + ' pieces along its length (cuts near ' +
      cuts.join(' / ') + ' mm). Use your slicer’s Cut tool, or split the STEP in Fusion.';
  }

  var lastInfo = null, lastBad = false, split = false;
  // `notes`: on a phone, everything but the summary line, shown in the scrolling body (see
  // render). Anything else — a refusal and its buttons, "Building…" — clears them.
  function setStatus(html, bad, notes){
    var st = document.getElementById('cal-part-status'); if(!st) return;
    st.innerHTML = html; st.style.color = bad ? '#f0b9a6' : '#9fb2bb';
    var nb = document.getElementById('cal-part-notes');
    if(nb){ nb.innerHTML = notes || ''; nb.style.display = notes ? '' : 'none'; nb.style.color = bad ? '#f0b9a6' : '#9fb2bb'; }
  }
  // A build's result: all in the footer on a desktop, or summary there and notes below on a
  // phone, with a link to them.
  // Notes that need doing something (⚠) go first, then what is only for information. On a
  // desktop they sat in the footer one after another, about 200 px of it for good: the footer
  // now shows two lines of them and "Details (n) ▾" opens the rest (still in the page, so a
  // search or a screen reader finds them).
  // The notes in two groups. They were one block — "Hollow… Flattened the face… Cut 2 sized
  // holes… Added a boss…" and then an amber note about the STL reading as a mirror image —
  // about 290 of a 900 px desktop once opened. Now "To check" holds only what may need doing
  // (⚠, the bed, a solid block, a raised face), always in sight; "What was done" is a short
  // list, folded.
  // Two views disagreeing on a size ("Width: Top 164.6, End 175.7 mm — Use End") is a choice
  // to make, so it is in sight too.
  function toCheck(t){ return t.indexOf('⚠') >= 0 || /data-(bed|solid-hint|raised|pinned|use-axis)=/.test(t); }
  function sortNotes(notes){
    return notes.filter(toCheck).concat(notes.filter(function(t){ return !toCheck(t); }));
  }
  var LI = 'margin:0 0 2px 1.1em;padding:0;';
  function notesHtml(notes){
    var chk = notes.filter(toCheck), done = notes.filter(function(t){ return !toCheck(t); });
    var h = '';
    if(chk.length){
      h += '<div data-notes-check="1" style="margin:4px 0 2px;"><b style="color:#f3c969;">To check</b>' +
           '<ul style="margin:2px 0 0;padding:0;">' + chk.map(function(t){ return '<li style="' + LI + '">' + t + '</li>'; }).join('') + '</ul></div>';
    }
    if(done.length){
      h += '<button type="button" data-more-notes="1" aria-expanded="' + (notesOpen ? 'true' : 'false') + '" style="background:none;border:none;padding:6px 0;min-height:32px;' +
           'color:#9fd3ff;font:600 12.5px Segoe UI,system-ui,sans-serif;text-decoration:underline;cursor:pointer;">' +
           'What was done (' + done.length + ') ' + (notesOpen ? '▴' : '▾') + '</button>' +
           '<div id="cal-part-notes-wrap" style="' + (notesOpen ? '' : 'max-height:0;overflow:hidden;') + '">' +
           '<ul style="margin:0;padding:0;">' + done.map(function(t){ return '<li style="' + LI + '">' + t + '</li>'; }).join('') + '</ul></div>';
    }
    return h;
  }
  var notesOpen = false;
  function showInfo(info, bad, prefix){
    var d = describeParts(info), pre = prefix || '';
    d.notes = sortNotes(d.notes);
    if(!split || !d.notes.length){ setStatus(pre + d.summary.join('<br>') + notesHtml(d.notes), bad); return; }
    var nchk = d.notes.filter(toCheck).length;
    setStatus(pre + d.summary.join('<br>') + ' · <button type="button" data-notes="1" style="background:none;border:none;padding:10px 4px;min-height:44px;' +
              'color:#9fd3ff;font:600 12.5px Segoe UI,system-ui,sans-serif;text-decoration:underline;cursor:pointer;">' +
              (nchk ? '⚠ ' + nchk + ' to check ▾' : d.notes.length + ' note' + (d.notes.length === 1 ? '' : 's') + ' ▾') + '</button>',
              bad, notesHtml(d.notes));
  }
  // The status, and the notes block below the preview, share one set of buttons.
  function statusClick(e){
    var b = e.target && e.target.closest ? e.target.closest('button') : null; if(!b) return;
    if(b.hasAttribute('data-more-notes')){
      notesOpen = !notesOpen;
      var w = b.parentNode && b.parentNode.querySelector('#cal-part-notes-wrap');
      if(w){ w.style.maxHeight = notesOpen ? '' : '0'; w.style.overflow = notesOpen ? '' : 'hidden'; }
      b.textContent = b.textContent.replace(/[▾▴]$/, notesOpen ? '▴' : '▾');
      b.setAttribute('aria-expanded', notesOpen ? 'true' : 'false');
    }
    else if(b.hasAttribute('data-notes')){
      var nb = document.getElementById('cal-part-notes');
      try{ if(nb) nb.scrollIntoView({ block: 'start', behavior: 'smooth' }); }catch(err){}
    }
    else if(b.hasAttribute('data-use-axis')) useView(b.getAttribute('data-use-axis'), b.getAttribute('data-role'));
    else if(b.hasAttribute('data-split') && window.CalibSplit) window.CalibSplit.action(b.getAttribute('data-split'));
    else if(b.hasAttribute('data-match')) matchScale(b.getAttribute('data-match'), parseFloat(b.getAttribute('data-f')), b.getAttribute('data-note') || '');
    else if(b.hasAttribute('data-fit-photo')) matchScale(b.getAttribute('data-fit-photo'), parseFloat(b.getAttribute('data-f')), b.getAttribute('data-note') || '');
    else if(b.hasAttribute('data-rescale')) rescalePhoto(b.getAttribute('data-rescale'));
    else if(b.hasAttribute('data-solid')){
      var how = b.getAttribute('data-solid');
      if(how === 'hollow'){
        var w = document.getElementById('cal-part-wall');
        if(w){ w.value = '3'; w.dispatchEvent(new Event('input', { bubbles: true })); w.dispatchEvent(new Event('change', { bubbles: true })); }
        setStatus('Made it a hollow cover with 3 mm walls, open underneath — the preview is updating.');
      }else if(how === 'anyway'){
        solidOk = true; wallGate(); download(b.getAttribute('data-fmt') || 'stl');
      }
    }
  }
  // A solid part over about 1 kg is almost never what a cover job wants: a Top + Side cover
  // came out a 14.6 kg block with Download STL as the bright button, a multi-week print. The
  // first download of one asks, with the fix one tap away; "Download solid anyway" goes on.
  var SOLID_ASK_G = 1000, solidOk = false;
  function solidAsk(fmt){
    var i = lastInfo;
    if(solidOk || o3().wall === 0 || !i || !(i.volume_mm3 > 0) || i.kind === 'shell' || i.wall_mm) return false;
    var g = i.volume_mm3 / 1000 * 1.2;
    if(g <= SOLID_ASK_G) return false;
    var days = Math.max(1, Math.round(g / 12 / 24));          // ~12 g an hour, printed solid
    setStatus('<b>This prints solid: ' + (g / 1000).toFixed(1) + ' kg of plastic, about ' + days + ' day' + (days === 1 ? '' : 's') +
      ' on the printer.</b> A cover only needs a 3 mm shell.<br>' +
      '<button type="button" data-solid="hollow" style="' + SBTN + 'background:#00d4ff;color:#000;border:none;">Make it a hollow cover (3 mm wall)</button>' +
      '<button type="button" data-solid="anyway" data-fmt="' + esc(fmt) + '" style="' + SBTN + '">Download it solid anyway</button>', true);
    return true;
  }
  // While the part cannot be built every download is off, and looks it: STEP and OBJ stayed
  // live on a refused build (a click flashed "Building…" and put the same text back), and the
  // disabled STL kept opacity 1 and a pointer, so it looked as live as before.
  function setDownloads(on){
    ['cal-part-build', 'cal-part-build-step', 'cal-part-build-obj', 'cal-part-build-zip'].forEach(function(id){
      var b = document.getElementById(id); if(!b) return;
      b.disabled = !on;
      b.style.opacity = on ? '' : '0.45';
      b.style.cursor = on ? 'pointer' : 'not-allowed';
      b.title = on ? (b.getAttribute('data-tip') || b.title) : 'Fix the problem above first — this part cannot be built yet';
    });
  }
  var CAP = { length: 'Length', width: 'Width', height: 'Height' };
  var SBTN = 'min-height:40px;margin:4px 6px 2px 0;padding:6px 12px;border-radius:8px;background:#1b2229;color:#e8eef2;' +
             'border:1px solid #2f4a57;font:600 13px Segoe UI,system-ui,sans-serif;cursor:pointer;';
  var NOTE = 'font-size:12px;color:#c9b98f;';
  // One fit, both readings and who won: "Width: Top 164.6 mm, End 175.7 mm (6.7% apart) —
  // using Top · [Use End's width]". "The end view was stretched 6.7% in width" gave neither
  // number and no way to say the other photo was the one to trust.
  function fitLine(f){
    var views = (J() && J().part) ? J().part().views : {};
    var from = LABEL[f.setter] || (f.setter === 'known' ? 'typed' : f.setter === 'depth' ? 'depth' : String(f.setter));
    // Which to trust, said: "using Side (±3 mm, ruler, shot square-on); Top is ±17 mm (squared
    // up from an angled photo, lens estimated)". Only where both views carry their ±.
    var sv = views[f.setter], ov = views[f.view], why = '';
    if(sv && ov && Number(sv.pm_rel) > 0 && Number(ov.pm_rel) > 0){
      why = ' (±' + Math.max(0.1, sv.pm_rel * f.want_mm).toFixed(1) + ' mm' + (sv.pm_why ? ', ' + esc(sv.pm_why) : '') + '); ' +
            esc(LABEL[f.view] || f.view) + ' is ±' + Math.max(0.1, ov.pm_rel * f.have_mm).toFixed(1) + ' mm' +
            (ov.pm_why ? ' (' + esc(ov.pm_why) + ')' : '');
    }
    var auto = (J() && J().part) ? autoSource(J().part(), J().part().opts) : {};
    var line = esc(CAP[f.axis] || f.axis) + ': ' + esc(from) + ' ' + Number(f.want_mm).toFixed(1) + ' mm, ' +
      esc(LABEL[f.view] || f.view) + ' ' + Number(f.have_mm).toFixed(1) + ' mm (' + Math.abs(f.pct).toFixed(1) + '% apart) — using ' +
      (f.setter === 'known' ? 'your number' : esc(from)) + why +
      // The views can still trim a typed size where they meet (30° ends: 698.7 for 700).
      (f.setter === 'known' && f.final_mm != null ? '; the views trim it to ' + Number(f.final_mm).toFixed(1) + ' mm' : '') +
      (f.kind === 'rescale' ? ' (the ' + esc(LABEL[f.view] || f.view) + ' view was rescaled as a whole)' : '');
    if(f.warning) line += ' ⚠️ Check that photo’s reference.';
    if(LABEL[f.setter] && views[f.view] && AXES[f.view] && AXES[f.view].indexOf(f.axis) >= 0){
      // Say what the choice does: it moves only this size — the other view is stretched on
      // it, its own other size stays where its ruler put it. The whole effect in the label
      // wrapped the footer onto the 3D view, so the label names the size and the tip the rest.
      var other = (AXES[f.setter] || []).filter(function(a){ return a !== f.axis; })[0];
      var tip = 'Use ' + LABEL[f.view] + '’s ' + f.axis + ': ' + LABEL[f.setter] + ' is stretched to ' + Number(f.have_mm).toFixed(1) +
        ' mm in ' + f.axis + (other ? ', its ' + other + ' stays as measured' : '');
      line += ' · <button type="button" data-use-axis="' + esc(f.axis) + '" data-role="' + esc(f.view) + '" title="' + esc(tip) +
        '" aria-label="' + esc(tip) + '" style="' + SBTN + '">' +
        (auto[f.axis] === f.setter ? 'Use ' + esc(LABEL[f.view]) + ' instead' : 'Use ' + esc(LABEL[f.view]) + '’s ' + esc(f.axis)) + '</button>';
    }
    return line;
  }
  // The deck does not sit on the bed: never call the file ready to print. The server says so
  // itself now; an older one wrote "ready to print" next to "Only 2% of the deck lies on the bed".
  function bedBad(info){
    if(info.bed_contact != null && Number(info.bed_contact) < 0.5) return true;
    return (info.warnings || []).some(function(w){ return /of the deck lies on the bed/.test(w); });
  }
  // A hollow cover's Top from above is its LOWER outer edge; with the ruler on the deck it
  // reads short (README: 45 mm below the ruler reads 7.4% small), and nothing in the flow said
  // so — the app's own prompts say to lay the ruler on the part.
  function raisedFaceNote(info){
    var views = (J() && J().part) ? J().part().views : {}, t = views.top;
    if(!t || !(info.kind === 'shell' || info.wall_mm) || t.ruler === false || Number(t.plane_mm)) return '';
    var h = info.size_mm && info.size_mm[2] > 0 ? Number(info.size_mm[2]).toFixed(0) : null;
    return '📐 Hollow cover: from above, the Top outline is its lower edge. If the ruler lay on the deck, the Top reads short — ' +
      'open the Top photo, 📐 → “Measuring a face above or below the ruler?” → ' + (h ? '−' + h + ' mm' : 'minus the height') +
      '; this view follows it.';
  }
  // How much plastic, as a weight anyone can judge: "3600 cm³ ≈ 4.3 kg if printed solid".
  // ~1.2 g/cm³ sits between ASA (1.07) and PETG/PLA (1.24-1.27); a slicer's infill prints less.
  function plastic(mm3){
    var cm3 = mm3 / 1000, g = cm3 * 1.2;
    return cm3.toFixed(cm3 < 100 ? 1 : 0) + ' cm³ ≈ ' + (g >= 1000 ? (g / 1000).toFixed(1) + ' kg' : g.toFixed(0) + ' g') + ' of plastic';
  }
  // The result in words, as {summary, notes}: the Part line, then everything else.
  function describeParts(info){
    var head = [], lines = [];
    if(info.size_mm){
      head.push('Part: <b>' + info.size_mm.map(function(v){ return v.toFixed(1); }).join(' × ') + ' mm</b>' +
        (info.volume_mm3 ? ' · ' + plastic(info.volume_mm3) : ''));
      // The server's own plan where it has one for this bed (calib.split.js), else the estimate.
      var sb = window.CalibSplit ? window.CalibSplit.bedLine(info, bed()) : null;
      var bl = sb != null ? sb : bedLine(info.size_mm);
      var chip = window.CalibSplit ? window.CalibSplit.headChip(info, bed()) : '';
      if(chip) head[head.length - 1] += ' · ' + chip;
      if(bl) lines.push('<span data-bed="1" style="color:#f3c969;">' + esc(bl) + '</span>');
    }
    // A fit over 3% also comes back as a warning in prose; its line already says it once.
    var fitWarn = {};
    (info.fits || []).forEach(function(f){
      if(Math.abs(f.pct) < 0.05) return;
      if(f.warning) fitWarn[f.warning] = 1;
      if(f.have_mm != null && f.want_mm != null && f.setter) lines.push(fitLine(f));
      else lines.push('The ' + esc(f.view) + ' view was stretched ' + Math.abs(f.pct).toFixed(1) + '% in ' + esc(f.axis) + ' to match.');
    });
    (info.deskew || []).forEach(function(d){
      if(Math.abs(d.deg) >= 0.05) lines.push(esc(LABEL[d.view] || d.view) + ' view turned ' + Math.abs(d.deg).toFixed(1) + '° to square it.');
    });
    // The server's note names the typed ends itself; both printed it twice.
    if(info.ends && (info.ends.slope_deg > 0 || info.ends.radius_mm > 0) && !(info.note && info.note.indexOf('Ends:') >= 0)){
      lines.push('Ends: ' + [info.ends.slope_deg > 0 ? Number(info.ends.slope_deg).toFixed(0) + '° slope' : '',
                              info.ends.radius_mm > 0 ? Number(info.ends.radius_mm).toFixed(0) + ' mm edge radius' : '']
        .filter(Boolean).join(', ') + ' (typed — no Side view).');
    }
    (info.warnings || []).forEach(function(w){ if(!fitWarn[w]) lines.push('⚠️ ' + esc(w)); });
    // A rubbing's hole on one of the view's own holes: both are cut (calib.holes.js says how to fix it).
    if(H() && typeof H().overlaps === 'function') H().overlaps(info).forEach(function(ov){ lines.push('⚠️ ' + esc(ov.text)); });
    if(info.warnings_more) lines.push('⚠️ And ' + Number(info.warnings_more) + ' more: see the preview.');
    var flat = !bedBad(info);
    if(info.note){
      // The server joins its notes into one string; each is its own line in "What was done".
      var nt = flat ? info.note : info.note.replace(/ — ready to print \(no supports\)/g, ' — not ready to print (the deck is not flat)');
      nt.split(/(?<=[.!])\s+(?=[A-Z📐⚠])/).forEach(function(x){ if(x.trim()) lines.push(esc(x.trim())); });
    }
    // A solid block of half a litre or more is almost never what a cover job wants.
    if(info.volume_mm3 > 500000 && !info.wall_mm && info.kind !== 'shell'){
      lines.push('<span data-solid-hint="1" style="' + NOTE + '">A cover or shell? Type a wall thickness in “Make it a shell”, e.g. 3 mm — ' +
                 'printed solid this is ' + esc(plastic(info.volume_mm3)) + '.</span>');
    }
    var rf = raisedFaceNote(info);
    if(rf) lines.push('<span data-raised="1" style="' + NOTE + '">' + esc(rf) + '</span>');
    if(info.mirrored) lines.push('Downloads <b>mirrored</b> — the part for the other side. The preview shows it as traced.');
    // Which way up the file comes. The server says it in words where it can; an older one
    // reported a cover's automatic plate-down turn as "upside down", which with the box
    // unticked read as the opposite of the checkbox.
    if(info.orientation){
      var said = info.note && info.note.indexOf(info.orientation) >= 0;
      if(!said && !(!flat && /ready to print/.test(info.orientation) && !/not ready/.test(info.orientation))){
        lines.push('Downloads ' + esc(info.orientation) + '.');
      }
    }else if(info.kind === 'shell' || info.wall_mm){
      lines.push(info.upside_down ? (flat ? 'Downloads plate-down, open side up — ready to print.'
                                          : 'Downloads plate-down, open side up — but the deck is not flat on the bed, not ready to print.')
                                  : 'Downloads open side down — the deck needs supports.');
    }else if(info.upside_down) lines.push('Downloads upside down for printing.');
    if(info.plate_down){
      // Seen from above, a part turned deck-down shows its underside, which reads as a mirror
      // image of the Top — and a user "fixed" that with the flip buttons, mirroring the part.
      lines.push('<span data-stl-turned="1">STL turned deck-down for the printer (from above it shows its underside; same part). ' +
                 '📐 STEP and OBJ come Z up, as the preview shows; use STEP in Fusion.</span>');
    }
    return { summary: head, notes: lines };
  }
  function describe(info){
    var d = describeParts(info);
    return d.summary.concat(d.notes).join('<br>');
  }
  // A refused build that names two views that disagree: {view, axis, have_mm, want_mm, setter},
  // from the server's own `detail` or, from one that sends only the text, read out of it.
  function mismatchOf(j){
    var d = j && j.detail;
    if(d && d.view && d.axis && d.have_mm > 0 && d.want_mm > 0) return d;
    var m = /The (top|side|end) view's (length|width|height) is \d+% (?:longer|shorter) than the (top|side|end) view's \(([\d.]+) vs ([\d.]+) mm\)/
      .exec((j && j.error) || '');
    return m ? { view: m[1], axis: m[2], setter: m[3], have_mm: parseFloat(m[4]), want_mm: parseFloat(m[5]) } : null;
  }
  // A view's other size once scaled by f: "its length too, 700 → 742 mm". `meas` is the
  // server's measured_mm (after the deskew); without it, the row's own size.
  function alsoMoves(role, axis, f, meas){
    var ax = AXES[role]; if(!ax) return '';
    var k = ax[0] === axis ? 1 : 0, cur = null;
    if(meas && meas[role] && meas[role][k] > 0) cur = Number(meas[role][k]);
    else{ var vs = viewSize((J().part().views || {})[role], role); if(vs) cur = vs[k]; }
    return cur ? ' — its ' + ax[k] + ' too, ' + cur.toFixed(0) + ' → ' + (cur * f).toFixed(0) + ' mm' : '';
  }
  // "Scale End to match Top ×0.893" and the other way round: which photo to trust is the
  // user's call (the one whose ruler lay on the face). Not past MATCH_LIMIT, where the
  // likelier cause is the wrong photo, and the message says so. Not the setter when a typed
  // size pins its scale: that button stored ×0.888 on the Top, the typed number rescaled it
  // straight back, and the same refusal came back with the same two buttons.
  function matchButtons(d, meas){
    if(!d) return '';
    var views = J().part().views, off = Math.abs(d.have_mm / d.want_mm - 1);
    if(!views[d.view] || !(off > 0) || off >= MATCH_LIMIT) return '';
    var f = d.want_mm / d.have_mm, V = LABEL[d.view] || d.view, S = LABEL[d.setter];
    var out = '<br><button type="button" data-match="' + esc(d.view) + '" data-f="' + f.toFixed(5) + '" data-note="matched to ' +
      esc(S ? S + ' ' + d.axis : 'the typed ' + d.axis) + '" style="' + SBTN + '">Scale ' + esc(V) + ' to match ' +
      esc(S || 'your ' + d.axis) + ' ×' + f.toFixed(3) + esc(alsoMoves(d.view, d.axis, f, meas)) + '</button>';
    if(d.setter_pinned){
      var pv = LABEL[d.setter_view] || d.setter_view;
      if(pv) out += '<br><span data-pinned="1" style="' + NOTE + '">' + esc(pv) + ' is set by the size you typed — change that number, or scale ' + esc(V) + '.</span>';
    }else if(S && views[d.setter]){
      out += '<button type="button" data-match="' + esc(d.setter) + '" data-f="' + (1 / f).toFixed(5) + '" data-note="matched to ' +
        esc(V + ' ' + d.axis) + '" style="' + SBTN + '">Scale ' + esc(S) + ' to match ' + esc(V) + ' ×' + (1 / f).toFixed(3) +
        esc(alsoMoves(d.setter, d.axis, 1 / f, meas)) + '</button>';
    }
    // A ruler on a different face from the traced outline is not a scale slip, and matching
    // one whole photo to the other moves the size that ruler measured right.
    if(off > 0.05){
      out += '<br><span data-raised="1" style="' + NOTE + '">Ruler on a different face from the outline (on the deck of a cover traced at its ' +
        'base)? Instead of matching, open that photo and use 📐 → “Measuring a face above or below the ruler?”.</span>';
    }
    return out;
  }
  // A refusal between two views can be the photo's scale, not the photo (a misread marker read
  // a 900 mm Side as 230 mm): open that photo to set its scale again, or — past MATCH_LIMIT,
  // where no Match button is offered — scale that photo to the other view's size outright,
  // saying that this is what it does.
  function photoButtons(d){
    if(!d || !d.view) return '';
    var views = (J() && J().part) ? J().part().views : {}, v = views[d.view];
    if(!v) return '';
    var V = LABEL[d.view] || d.view, out = '<br><button type="button" data-rescale="' + esc(d.view) + '" style="' + SBTN + '">📐 Re-scale the ' +
      esc(V) + ' photo</button>';
    var off = d.have_mm > 0 && d.want_mm > 0 ? Math.abs(d.have_mm / d.want_mm - 1) : 0;
    if(off >= MATCH_LIMIT && !d.setter_pinned){
      var f = d.want_mm / d.have_mm, S = LABEL[d.setter];
      out += '<button type="button" data-fit-photo="' + esc(d.view) + '" data-f="' + f.toFixed(5) + '" data-note="' +
        esc('scaled to ' + (S ? 'the ' + S + '’s ' : 'the typed ') + d.axis + ' (its photo’s scale was off)') + '" style="' + SBTN + '">Scale the ' +
        esc(V) + ' photo to ' + esc(S ? 'the ' + S + '’s ' : 'your ') + Number(d.want_mm).toFixed(0) + ' mm ' + esc(d.axis) + '</button>';
    }
    return out;
  }
  function rescalePhoto(role){
    var job = J(), v = job && job.part().views[role]; if(!v) return;
    var here = job.photoId ? job.photoId() : null;
    function go(){
      var o = overlay(); if(o && o._openScalePanel) o._openScalePanel(true);
      toast('Set the ' + LABEL[role] + ' photo’s scale again (a ruler or tape along the part), then 🧩 Build 3D part.', 8000);
    }
    if(v.source && v.source === here){ close(); go(); return; }
    var ph = (job.photos ? job.photos() : []).filter(function(x){ return (x.roles || []).indexOf(role) >= 0; })[0];
    if(!ph || !job.openView){ setStatus('The ' + LABEL[role] + ' view’s photo is not in this job any more — open it and set its scale, then use it as the ' + LABEL[role] + ' again.', true); return; }
    close(); job.openView(ph.i);
    var t0 = Date.now();
    (function wait(){
      var o = overlay();
      if(J().photoId && J().photoId() === v.source && o && o.img && o.img.naturalWidth > 0){ setTimeout(go, 400); return; }
      if(Date.now() - t0 < 10000) setTimeout(wait, 200); else go();
    })();
  }
  // A refusal quotes the sizes as the builder measured them, after squaring each view; a view
  // that was turned reads differently from its row (181.4 mm on the row, refused at 185.2).
  function measuredLine(j){
    var out = [];
    (j && j.deskew || []).forEach(function(d){
      var m = j.measured_mm && j.measured_mm[d.view];
      if(m && Math.abs(d.deg) >= 0.05){
        out.push(esc(LABEL[d.view] || d.view) + ' as measured: ' + Number(m[0]).toFixed(1) + ' × ' + Number(m[1]).toFixed(1) +
                 ' mm, after turning it ' + Math.abs(d.deg).toFixed(1) + '° to square it (its row shows the photo before the turn).');
      }
    });
    return out.length ? '<br><span style="' + NOTE + '">' + out.join('<br>') + '</span>' : '';
  }

  // The refusal over the empty 3D view ('' hides it).
  function msg3d(html){
    var m = document.getElementById('cal-part-3d-msg'); if(!m) return;
    m.innerHTML = html || ''; m.style.display = html ? '' : 'none';
  }
  var lastPv = null, pvAbort = null;
  function splitFailed(msg){ if(window.CalibSplit && window.CalibSplit.failed) window.CalibSplit.failed(msg); }
  function runPreview(){
    var pv = document.getElementById('cal-part-preview'); if(!pv) return;
    var my = ++seq;
    var b = body(true);
    // A newer preview replaces the one in flight: each − / + on a split cut used to queue a
    // full build behind the last (20 s each on a long cover), so the server fell behind.
    if(pvAbort){ try{ pvAbort.abort(); }catch(e){} pvAbort = null; }
    if(!Object.keys(b.views).length){ pv.innerHTML = ''; lastInfo = null; setDownloads(false); setStatus('Assign at least one outline to a view first.'); splitFailed('Assign an outline to a view first — no pieces yet.'); return; }
    // One view and no size for what it cannot show: the server can only refuse, so don't ask.
    var p = J().part(), lack = needsDepth(p.views, p.opts);
    if(lack){
      pv.innerHTML = ''; lastInfo = null; lastPv = null; mesh3d = null; draw3d(); setDownloads(false); msg3d('');
      setStatus('Type the part’s ' + esc(lack) + ' (or add a ' + esc(ASK_FOR[lack]) + ' view) to see it.', false);
      splitFailed('Type the part’s ' + lack + ' first — then the pieces are worked out.');
      return;
    }
    var ac = (typeof AbortController === 'function') ? new AbortController() : null;
    pvAbort = ac;
    fetch(apiUrl('api/export/part'), { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(b), signal: ac ? ac.signal : undefined })
      .then(function(r){ return readJson(r, 'The server could not build a preview.'); })
      .then(function(j){
        if(my !== seq) return;                      // a newer preview is on its way
        if(!j || !j.ok){
          pv.innerHTML = ''; lastInfo = null; lastPv = null;
          mesh3d = null; draw3d();                  // the last part is not what would download
          var refused = esc((j && j.error) || 'Could not build the part.') + measuredLine(j) +
                        matchButtons(mismatchOf(j), j && j.measured_mm) + photoButtons(mismatchOf(j));
          setStatus(refused, true);
          msg3d(refused);
          setDownloads(false);
          if(H()) H().refresh();
          if(window.CalibSplit) window.CalibSplit.refresh(null);
          return;
        }
        setDownloads(true);
        msg3d('');
        lastInfo = j.info || {}; lastBad = !!(lastInfo.warnings && lastInfo.warnings.length);
        lastPv = j.preview || null;
        drawPreview(pv, j.preview, lastInfo);
        // With ✂ Split on, the pieces pulled apart in alternating colours (calib.split.js).
        mesh3d = (window.CalibSplit && window.CalibSplit.mesh(j.preview, lastInfo)) || (j.preview && j.preview.mesh) || null;
        view3d.fit = null;                          // a new part: fit the view to it again
        draw3d();
        showInfo(lastInfo, lastBad);
        wallGate();
        if(H()) H().refresh();                      // each hole's cut size, the spacings' after
        if(window.CalibSplit) window.CalibSplit.refresh(lastInfo);
        patternWhere(); chamferLine();
      })
      .catch(function(e){
        if(my !== seq || (e && e.name === 'AbortError')) return;
        setDownloads(false); setStatus('Preview needs the server (' + esc(e.message) + ').', true);
        splitFailed('Could not reach the server — the pieces were not updated.');
      });
  }

  // ---- the 3D view: a small canvas renderer, no library ------------------------------------
  // Flat-shaded triangles, back faces dropped, drawn far to near. A few thousand triangles
  // turn smoothly; nothing to download, so it works wherever the app does.
  var mesh3d = null;
  var VIEWS3D = { iso: [-0.65, 0.55], top: [0, Math.PI / 2], side: [0, 0], end: [-Math.PI / 2, 0],
                  under: [-0.65, -0.75] };                     // a hollow cover's inside
  // `preset`: the button last pressed, until the part is turned by hand. `fit`: the part's
  // projected width and height in that preset, so a straight-on view fills the canvas — the
  // bounding sphere of a 679 mm part left its 165 × 80 mm end as a 64 px speck. Kept while
  // turning by hand, so the part does not jump in size under the finger, but capped by what
  // the turned part needs: End's fit drew the 679 mm length 2200 px wide once turned sideways.
  var view3d = { yaw: VIEWS3D.iso[0], pitch: VIEWS3D.iso[1], zoom: 1, preset: 'iso', fit: null };
  var FIT_PRESETS = { top: 1, side: 1, end: 1 };
  function setView3d(name){
    var v = VIEWS3D[name] || VIEWS3D.iso;
    view3d.yaw = v[0]; view3d.pitch = v[1]; view3d.zoom = 1;
    view3d.preset = VIEWS3D[name] ? name : 'iso'; view3d.fit = null;
    draw3d();
  }
  function draw3d(){
    var cv = document.getElementById('cal-part-3d'); if(!cv) return;
    var dpr = window.devicePixelRatio || 1, W = cv.clientWidth || 300, H = cv.clientHeight || 200;
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
    var g = cv.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = '#0b1013'; g.fillRect(0, 0, W, H);
    var m = mesh3d;
    if(!m || !m.v || !m.v.length || !m.f || !m.f.length){ cv.removeAttribute('data-faces'); return; }
    var V = m.v, F = m.f, lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
    for(var i = 0; i < V.length; i++) for(var k = 0; k < 3; k++){ if(V[i][k] < lo[k]) lo[k] = V[i][k]; if(V[i][k] > hi[k]) hi[k] = V[i][k]; }
    var c = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
    var R = Math.max(1e-6, Math.hypot(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) / 2);
    var cy = Math.cos(view3d.yaw), sy = Math.sin(view3d.yaw), cp = Math.cos(view3d.pitch), sp = Math.sin(view3d.pitch);
    // Camera space: X right, Y up, D into the screen (larger = farther).
    var P = new Array(V.length), plo = [Infinity, Infinity], phi = [-Infinity, -Infinity];
    for(i = 0; i < V.length; i++){
      var x = V[i][0] - c[0], y = V[i][1] - c[1], z = V[i][2] - c[2];
      var xr = x * cy - y * sy, yr = x * sy + y * cy;
      P[i] = [xr, z * cp + yr * sp, yr * cp - z * sp];
      for(k = 0; k < 2; k++){ if(P[i][k] < plo[k]) plo[k] = P[i][k]; if(P[i][k] > phi[k]) phi[k] = P[i][k]; }
    }
    // Straight on, the bounding box's centre lands on the canvas centre, so fitting the
    // projected box needs no shift.
    if(!view3d.fit && FIT_PRESETS[view3d.preset]) view3d.fit = [Math.max(1e-6, phi[0] - plo[0]), Math.max(1e-6, phi[1] - plo[1])];
    // The cap measures from the centre both ways, since off-axis the mesh need not sit
    // evenly about it; straight on it equals the preset's fit, so a preset is unchanged.
    var sc = view3d.fit ? view3d.zoom * 0.9 * Math.min(W / view3d.fit[0], H / view3d.fit[1],
                                                       W / (2 * Math.max(-plo[0], phi[0], 1e-6)),
                                                       H / (2 * Math.max(-plo[1], phi[1], 1e-6)))
                        : view3d.zoom * 0.46 * Math.min(W, H) / R;
    var L = [-0.45, 0.6, -0.66], Ln = Math.hypot(L[0], L[1], L[2]); L = [L[0] / Ln, L[1] / Ln, L[2] / Ln];
    var list = [], tag = null;                                // tag: a split piece's face colour
    for(i = 0; i < F.length; i++){
      tag = m.fp ? m.fp[i] : null;
      var a = P[F[i][0]], b = P[F[i][1]], d = P[F[i][2]];
      var e1 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], e2 = [d[0] - a[0], d[1] - a[1], d[2] - a[2]];
      var n = [e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0]];
      var nl = Math.hypot(n[0], n[1], n[2]); if(nl === 0) continue;
      n = [n[0] / nl, n[1] / nl, n[2] / nl];
      if(n[2] > 0) continue;                                   // facing away
      var lit = 0.12 + 0.88 * Math.pow(Math.max(0, n[0] * L[0] + n[1] * L[1] + n[2] * L[2]), 1.4);
      push(a, b, d, lit, 0);
    }
    // Faces are drawn far to near by their centres. A flat deck is two or four huge triangles
    // whose centre sits mid-part, so the cavity's inner walls nearer the eye were drawn over
    // it and showed through as a dark groove that is not in the part (measured on the
    // customer's 692 mm cover: a 4-triangle deck). Drawing big faces as smaller pieces of the
    // same plane keeps the order right; the downloads are untouched.
    function push(a, b, d, lit, depth){
      var big = Math.max(Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]),
                         Math.hypot(d[0] - b[0], d[1] - b[1], d[2] - b[2]),
                         Math.hypot(a[0] - d[0], a[1] - d[1], a[2] - d[2]));
      if(depth < 4 && big > 0.2 * R){
        var ab = mid(a, b), bd = mid(b, d), da = mid(d, a);
        push(a, ab, da, lit, depth + 1); push(ab, b, bd, lit, depth + 1);
        push(da, bd, d, lit, depth + 1); push(ab, bd, da, lit, depth + 1);
        return;
      }
      list.push([(a[2] + b[2] + d[2]) / 3, a, b, d, lit, tag]);
    }
    function mid(p, q){ return [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2]; }
    list.sort(function(p, q){ return q[0] - p[0]; });
    for(i = 0; i < list.length; i++){
      var t = list[i], col = (t[5] != null && window.CalibSplit) ? window.CalibSplit.faceRGB(t[5], t[4])
        : 'rgb(' + Math.round(25 + 110 * t[4]) + ',' + Math.round(55 + 170 * t[4]) + ',' + Math.round(70 + 175 * t[4]) + ')';
      g.beginPath();
      g.moveTo(W / 2 + t[1][0] * sc, H / 2 - t[1][1] * sc);
      g.lineTo(W / 2 + t[2][0] * sc, H / 2 - t[2][1] * sc);
      g.lineTo(W / 2 + t[3][0] * sc, H / 2 - t[3][1] * sc);
      g.closePath(); g.fillStyle = col; g.fill(); g.strokeStyle = col; g.lineWidth = 0.6; g.stroke();
    }
    // Which way X / Y / Z point, as in CAD's view cube (the files use the same axes; X is
    // the length, Z up): so a view in Fusion can be matched to this one.
    var ox = 26, oy = H - 24, al = 16;
    [['X', [cy, sy * sp], '#ff6b6b'], ['Y', [-sy, cy * sp], '#7ee081'], ['Z', [0, cp], '#6fb6ff']].forEach(function(ax){
      var ex = ax[1][0] * al, ey = ax[1][1] * al;
      g.beginPath(); g.moveTo(ox, oy); g.lineTo(ox + ex, oy - ey);
      g.strokeStyle = ax[2]; g.lineWidth = 2; g.stroke();
      if(Math.hypot(ex, ey) > 4){
        g.fillStyle = ax[2]; g.font = '700 10px system-ui,sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle';
        g.fillText(ax[0], ox + ex * 1.45, oy - ey * 1.45);
      }
    });
    cv.setAttribute('data-faces', String(list.length));       // for tests: how many faces were drawn
  }
  function hook3d(cv){
    var drag = null, pts = {}, lastTap = 0;
    function pinchDist(){ var k = Object.keys(pts); return k.length === 2 ? Math.hypot(pts[k[0]][0] - pts[k[1]][0], pts[k[0]][1] - pts[k[1]][1]) : 0; }
    function midY(){ var k = Object.keys(pts); return k.length === 2 ? (pts[k[0]][1] + pts[k[1]][1]) / 2 : 0; }
    // Start (or restart, when a finger is added or lifted) from where the fingers are now, so
    // the part does not jump.
    function begin(e){
      var k = Object.keys(pts), p0 = pts[k[0]] || [e.clientX, e.clientY];
      drag = { x: p0[0], y: p0[1], yaw: view3d.yaw, pitch: view3d.pitch, zoom: view3d.zoom,
               pinch: k.length === 2 ? pinchDist() : 0, mid: midY(), moved: drag ? drag.moved : false };
    }
    cv.addEventListener('pointerdown', function(e){
      pts[e.pointerId] = [e.clientX, e.clientY];
      if(Object.keys(pts).length === 1) drag = null;
      begin(e);
      try{ cv.setPointerCapture(e.pointerId); }catch(err){}
      cv.style.cursor = 'grabbing';
    });
    cv.addEventListener('pointermove', function(e){
      if(!drag || !pts[e.pointerId]) return;
      pts[e.pointerId] = [e.clientX, e.clientY];
      var finger = e.pointerType === 'touch';
      if(Object.keys(pts).length === 2 && drag.pinch){
        // Two fingers: pinch zooms; on a phone, moving both up or down tips the part.
        view3d.zoom = Math.min(8, Math.max(0.3, drag.zoom * pinchDist() / drag.pinch));
        if(finger) view3d.pitch = Math.min(1.55, Math.max(-1.55, drag.pitch + (midY() - drag.mid) * 0.01));
      }else{
        var k0 = Object.keys(pts)[0], p0 = pts[k0];
        view3d.yaw = drag.yaw + (p0[0] - drag.x) * 0.01;
        // One finger turns the part only sideways: its vertical swipe belongs to the page.
        if(!finger) view3d.pitch = Math.min(1.55, Math.max(-1.55, drag.pitch + (p0[1] - drag.y) * 0.01));
        if(Math.abs(p0[0] - drag.x) + Math.abs(p0[1] - drag.y) > 8) drag.moved = true;
      }
      if(Object.keys(pts).length === 2) drag.moved = true;
      view3d.preset = null;
      draw3d();
    });
    function end(e){
      var was = drag, tap = e.type === 'pointerup' && e.pointerType === 'touch' && was && !was.moved && Object.keys(pts).length === 1;
      delete pts[e.pointerId];
      if(!Object.keys(pts).length){ drag = null; cv.style.cursor = 'grab'; }
      else begin(e);
      // Double-tap resets: a phone sends no dblclick once the canvas handles its own touches.
      if(tap){
        var now = Date.now();
        if(now - lastTap < 300){ lastTap = 0; setView3d('iso'); } else lastTap = now;
      }
    }
    cv.addEventListener('pointerup', end); cv.addEventListener('pointercancel', end);
    cv.addEventListener('wheel', function(e){
      e.preventDefault();
      view3d.zoom = Math.min(8, Math.max(0.3, view3d.zoom * Math.exp(-e.deltaY * 0.0015)));
      draw3d();
    }, { passive: false });
    cv.addEventListener('dblclick', function(){ setView3d('iso'); });
    if(!hook3d.resize){ hook3d.resize = true; window.addEventListener('resize', draw3d); }
  }

  // Three-view drawing, laid out like an engineering drawing: Top above Side (sharing the
  // length axis), End beside Side (sharing the height axis). Filled = the part that will be
  // built; blue line = the traced outline; dashed orange = the cavity.
  // `info`: the build's report — each hole is numbered where it lands (as in 🔩 Holes), and a
  // hole pattern's outline is drawn dashed where it was placed.
  function drawPreview(host, pv, info){
    var vws = (pv && pv.views) || {};
    function bbox(polys){
      var lo = [Infinity, Infinity], hi = [-Infinity, -Infinity];
      (polys || []).forEach(function(poly){ (poly || []).forEach(function(q){
        lo[0] = Math.min(lo[0], q[0]); lo[1] = Math.min(lo[1], q[1]); hi[0] = Math.max(hi[0], q[0]); hi[1] = Math.max(hi[1], q[1]); }); });
      return isFinite(lo[0]) ? [lo, hi] : null;
    }
    var size = pv.size_mm;
    if(!size){
      var bt = bbox((vws.top || {}).result), bs = bbox((vws.side || {}).result);
      size = [bt ? bt[1][0] : 1, bt ? bt[1][1] : 1, bs ? bs[1][1] : 1];
    }
    var X = size[0] || 1, Y = size[1] || 1, Z = size[2] || 1, gap = 0.12 * Math.max(X, Y, Z);
    var panels = { top: [0, 0, X, Y], side: [0, Y + gap, X, Z], end: [X + gap, Y + gap, Y, Z] };
    var W = X + gap + Y, H = Y + gap + Z, pad = 18;
    var k = Math.min((host.clientWidth || 600) - 2 * pad, 600) / W;
    k = Math.min(k, 380 / H);
    var svgW = W * k + 2 * pad, svgH = H * k + 2 * pad + 14;
    function path(poly, pnl){
      return (poly || []).map(function(q, i){
        var sx = pad + (pnl[0] + q[0]) * k, sy = pad + 14 + (pnl[1] + pnl[3] - q[1]) * k;
        return (i ? 'L' : 'M') + sx.toFixed(1) + ' ' + sy.toFixed(1);
      }).join(' ') + ' Z';
    }
    var out = ['<svg xmlns="http://www.w3.org/2000/svg" width="' + svgW.toFixed(0) + '" height="' + svgH.toFixed(0) + '" viewBox="0 0 ' + svgW.toFixed(0) + ' ' + svgH.toFixed(0) + '" style="max-width:100%;height:auto;display:block;margin:auto;">'];
    ['top', 'side', 'end'].forEach(function(r){
      var pnl = panels[r], v = vws[r] || {};
      out.push('<text x="' + (pad + pnl[0] * k).toFixed(1) + '" y="' + (pad + 10 + pnl[1] * k).toFixed(1) + '" fill="#7f8f98" font-size="11" font-family="Segoe UI,system-ui,sans-serif">' +
        LABEL[r] + (v.outline ? '' : ' (not traced)') + '</text>');
      if(v.result && v.result.length){
        out.push('<path data-view="' + r + '" d="' + v.result.map(function(poly){ return path(poly, pnl); }).join(' ') +
          '" fill="#3a5563" fill-rule="evenodd" stroke="#6e8c99" stroke-width="1"/>');
      }
      if(v.outline) out.push('<path d="' + path(v.outline, pnl) + '" fill="none" stroke="#00d4ff" stroke-width="1.5"/>');
    });
    if(pv.cavity && pv.cavity.outline && panels[pv.cavity.view]){
      var pc = panels[pv.cavity.view];
      out.push('<path d="' + pv.cavity.outline.map(function(poly){ return path(poly, pc); }).join(' ') +
        '" fill="none" stroke="#ff9f43" stroke-width="1.5" stroke-dasharray="5 3"/>');
    }
    var fo = info && info.feature_outlines, fs = (info && info.features) || [];
    var tgt = fs.filter(function(f){ return f.src === 'pattern'; }).map(function(f){ return f.role; })[0];
    if(fo && fo.pattern && tgt && panels[tgt]){
      out.push('<path data-pattern-outline="' + tgt + '" d="' + path(fo.pattern, panels[tgt]) +
        '" fill="none" stroke="#c39bff" stroke-width="1.2" stroke-dasharray="4 3"/>');
    }
    // Labels of holes at (nearly) the same spot — a rubbing's P1 on the Top's hole 1 — were
    // drawn on top of each other: each label takes the first corner round its hole that no
    // label already holds.
    var taken = [];
    function free(x, y, w){ return !taken.some(function(r){ return x < r[0] + r[2] && x + w > r[0] && y < r[1] + 13 && y + 13 > r[1]; }); }
    fs.forEach(function(f){
      var pn = panels[f.role];
      if(!pn || !isFinite(f.u) || !isFinite(f.v)) return;
      var sx = pad + (pn[0] + f.u) * k, sy = pad + 14 + (pn[1] + pn[3] - f.v) * k;
      var pat = f.src === 'pattern', txt = (pat ? 'P' : '') + (f.i + 1), w = 7 + 4 * txt.length;
      var spots = [[sx + 3, sy - 15], [sx + 3, sy + 2], [sx - 3 - w, sy - 15], [sx - 3 - w, sy + 2]];
      var at = spots.filter(function(q){ return free(q[0], q[1], w); })[0] || spots[0];
      taken.push([at[0], at[1], w]);
      out.push('<g data-hole-num="' + f.role + ':' + (pat ? 'pattern' : 'view') + ':' + f.i + '">' +
        '<rect x="' + at[0].toFixed(1) + '" y="' + at[1].toFixed(1) + '" width="' + w + '" height="13" rx="6" fill="' +
        (pat ? '#3b2a57' : '#10303a') + '" stroke="' + (pat ? '#c39bff' : '#9fe6c2') + '" stroke-width="0.8" opacity="0.92"/>' +
        '<text x="' + (at[0] + w / 2).toFixed(1) + '" y="' + (at[1] + 10).toFixed(1) + '" fill="' + (pat ? '#e2d2ff' : '#9fe6c2') +
        '" font-size="10" font-weight="700" text-anchor="middle" font-family="Segoe UI,system-ui,sans-serif">' + esc(txt) + '</text>' +
        '<circle cx="' + sx.toFixed(1) + '" cy="' + sy.toFixed(1) + '" r="1.6" fill="' + (pat ? '#c39bff' : '#9fe6c2') + '"/></g>');
    });
    // ✂ Where the part is cut (calib.split.js).
    if(window.CalibSplit) out.push(window.CalibSplit.svgCuts(info, vws, panels, k, pad));
    out.push('</svg>');
    host.innerHTML = out.join('');
  }

  function download(fmt){
    var btn = document.getElementById(fmt === 'stl' ? 'cal-part-build' : 'cal-part-build-' + fmt);
    if(btn && btn.disabled) return;
    if((fmt === 'stl' || fmt === 'zip') && solidAsk(fmt)) return;
    var b = body(false);
    if(fmt === 'step' || fmt === 'obj' || fmt === 'zip') b.format = fmt;
    if(!Object.keys(b.views).length){ setStatus('Assign at least one outline to a view first.', true); return; }
    setStatus('Building…');
    fetch(apiUrl('api/export/part'), { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(b) })
      .then(function(r){
        if(!r.ok) return r.text().then(function(t){
          var err = new Error(t || ('HTTP ' + r.status));
          // The download's refusal carries the same data as the preview's, in a header.
          try{ err.detail = JSON.parse(r.headers.get('X-CamScan-Detail') || 'null'); }catch(e){}
          throw err;
        });
        var info = {};
        try{ info = JSON.parse(r.headers.get('X-CamScan-Info') || '{}'); }catch(e){}
        info.volume_mm3 = Number(r.headers.get('X-CamScan-Volume-MM3')) || null;
        var cd = r.headers.get('Content-Disposition') || '', m = /filename=([^;]+)/.exec(cd);
        var name = m ? m[1].trim() : 'part.stl';
        return r.blob().then(function(blob){
          var a = document.createElement('a'); a.download = name; a.href = URL.createObjectURL(blob); a.click();
          setTimeout(function(){ URL.revokeObjectURL(a.href); }, 1000);
          var tip = fmt === 'step' ? '<br>Open it in Fusion (or any CAD program) as a solid body — each flat side is one face you can press-pull or fillet.'
                  : fmt === 'obj' ? '<br>In Fusion: Insert Mesh, then Convert Mesh — each flat side comes in as one face. STEP needs no converting.'
                  : fmt === 'zip' ? '<br>Unzip it: one STL per piece (each laid on the bed), the joints, and ASSEMBLY.txt — the order and how to glue them.' : '';
          showInfo(info, false, '✓ Saved ' + esc(name) + tip + '<br>');
        });
      })
      // Worded apart from the preview's status, so the click visibly got an answer.
      .catch(function(e){
        var mm = mismatchOf({ error: e.message, detail: e.detail });
        setStatus('<b>Download refused</b> — ' + esc(e.message) + matchButtons(mm) + photoButtons(mm), true);
      });
  }

  window.CalibPart3D = { open: open, pick: pick, assign: assign, body: body, assigned: assigned, move: move,
                         sync: sync, syncSoon: syncSoon,
                         lastInfo: function(){ return lastInfo; },
                         // ✨ Line up (the dialog open); the guided build calls it at the end.
                         lineUp: function(){ lineUp(document.getElementById('cal-part-lineup')); },
                         // The dialog's pure rules, for tests/unit_p2_build_dialog.py.
                         _rules: { bedLine: bedLine, fitsBed: fitsBed, assignWarning: assignWarning, mismatchOf: mismatchOf,
                                   viewSize: viewSize, missingNote: missingNote, describe: describe,
                                   describeParts: describeParts, matchButtons: matchButtons, needsDepth: needsDepth,
                                   measuredLine: measuredLine, photoButtons: photoButtons, plastic: plastic,
                                   viewsLine: viewsLine, patternShift: patternShift, wantsShell: wantsShell,
                                   wallHint: wallHint, autoSource: autoSource, notesHtml: notesHtml } };
})();
