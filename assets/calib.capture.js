/* 📷 Camera + level: take the photos in the page, with a bubble level, and keep the phone's
 * tilt with each one.
 *
 * The phone's own camera app writes the lens into a photo but (on most phones) not which way
 * the phone was pointing. Taken here, each photo carries the direction of gravity in the
 * camera's axes, written into a JPEG comment ("camscan:{...}") that the server reads
 * (photo_info.py). That gives:
 *   - a live level while aiming: a bullseye for a Top view (looking down), a horizon for a
 *     Side or End view (looking across) — square-on photos measure best;
 *   - a Top / Side hint for each photo, which the guided build uses to order the views;
 *   - Square up from the phone's tilt (square_up.square_up_from_gravity), which needs no
 *     ruler edges and no parallel sides.
 * Taken photos go in like a multi-photo pick: the first opens, the rest join the part.
 *
 * Needs a secure page (https, or localhost): browsers give a camera and the motion sensors to
 * nothing else. Over plain http (a Tailscale address, say) the button explains how to serve
 * CamScan over https instead. iPhones ask once for permission to use motion.
 *
 * Also: ⏱ Auto takes the photo once the level holds; 🔦 where the phone has a torch; the screen
 * stays on; a full-resolution still where the browser takes one (Android Chrome), else a
 * frame of the video.
 *
 * window.CalibCapture = { open, close, isOpen, gravityFrom }
 */
(function(){
  'use strict';
  var st = null;                                 // the open camera: { stream, root, g, shots, ... }
  var TOP_DEG = 35, SIDE_DEG = 55, LEVEL_OK = 2;

  function overlay(){ var el = document.querySelector('.cal-view'); return el && el.__overlay; }
  function log(kind, f){ try{ if(window.CalibLog) window.CalibLog.add(kind, f); }catch(e){} }

  // Gravity ("down") in the camera's axes of the picture as shown — x right, y down, z out of
  // the back lens — from the DeviceOrientation angles (degrees) and the screen's turn.
  // The phone's own frame (x right, y up the screen, z out of the screen): down is
  // (sin g cos b, -sin b, -cos g cos b). The screen turned by `angle` (anticlockwise, as
  // screen.orientation.angle) turns the picture with it.
  function gravityFrom(beta, gamma, angle){
    var r = Math.PI / 180, b = (+beta || 0) * r, g = (+gamma || 0) * r, a = (+angle || 0) * r;
    var dx = Math.sin(g) * Math.cos(b), dy = -Math.sin(b), dz = -Math.cos(g) * Math.cos(b);
    var sx = Math.cos(a) * dx - Math.sin(a) * dy, sy = Math.sin(a) * dx + Math.cos(a) * dy;
    return [sx, -sy, -dz];
  }
  function levelOf(g){
    var n = Math.hypot(g[0], g[1], g[2]) || 1;
    var down = Math.acos(Math.min(1, Math.abs(g[2]) / n)) * 180 / Math.PI;      // 0 = straight down
    return { down: down, role: down <= TOP_DEG ? 'top' : (down >= SIDE_DEG ? 'side' : null),
             pitch: 90 - down,                                                 // looking across: off level
             roll: Math.atan2(g[0], g[1]) * 180 / Math.PI };                   // picture turned off upright
  }
  function screenAngle(){
    try{ if(screen.orientation && typeof screen.orientation.angle === 'number') return screen.orientation.angle; }catch(e){}
    return typeof window.orientation === 'number' ? window.orientation : 0;
  }

  var CSS =
    '#cal-cam{position:fixed;inset:0;z-index:120;background:#000;color:#e8f4f8;display:flex;flex-direction:column;' +
    'font:14px/1.4 Segoe UI,system-ui,sans-serif;}' +
    '#cal-cam .cc-stage{position:relative;flex:1;min-height:0;display:flex;align-items:center;justify-content:center;overflow:hidden;}' +
    '#cal-cam video{max-width:100%;max-height:100%;width:100%;height:100%;object-fit:contain;background:#000;}' +
    '#cal-cam .cc-lvl{position:absolute;left:50%;top:50%;width:132px;height:132px;margin:-66px 0 0 -66px;border-radius:50%;' +
    'border:2px solid rgba(255,255,255,.75);box-shadow:0 0 0 1px rgba(0,0,0,.5);pointer-events:none;}' +
    '#cal-cam .cc-lvl:after{content:"";position:absolute;left:50%;top:50%;width:30px;height:30px;margin:-15px 0 0 -15px;border-radius:50%;border:1px dashed rgba(255,255,255,.8);}' +
    '#cal-cam .cc-bub{position:absolute;left:50%;top:50%;width:24px;height:24px;margin:-12px 0 0 -12px;border-radius:50%;background:#f3c969;box-shadow:0 0 6px #000;}' +
    '#cal-cam .cc-hz{position:absolute;left:10%;right:10%;top:50%;height:0;border-top:3px solid #f3c969;box-shadow:0 0 4px #000;pointer-events:none;}' +
    '#cal-cam .cc-hz0{position:absolute;left:30%;right:30%;top:50%;height:0;border-top:1px dashed rgba(255,255,255,.8);pointer-events:none;}' +
    '#cal-cam.ok .cc-bub{background:#34d399;} #cal-cam.ok .cc-hz{border-color:#34d399;}' +
    '#cal-cam .cc-read{position:absolute;left:0;right:0;top:calc(10px + env(safe-area-inset-top, 0px));text-align:center;pointer-events:none;' +
    'text-shadow:0 1px 3px #000;font-weight:600;}' +
    '#cal-cam .cc-bar{display:flex;flex-direction:column;gap:8px;padding:8px 12px calc(10px + env(safe-area-inset-bottom, 0px));background:#0b1013;}' +
    '#cal-cam .cc-roles{display:flex;gap:6px;justify-content:center;align-items:center;}' +
    '#cal-cam .cc-roles .cc-lbl{color:#9fb2bb;font-size:12px;}' +
    '#cal-cam .cc-row{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:8px;}' +
    '#cal-cam .cc-left{display:flex;gap:6px;align-items:center;} #cal-cam .cc-right{display:flex;justify-content:flex-end;}' +
    '#cal-cam button{min-height:44px;min-width:44px;border-radius:10px;border:1px solid #29414c;background:#151c21;color:#cfe6ee;' +
    'font:600 14px Segoe UI,system-ui,sans-serif;cursor:pointer;padding:6px 12px;}' +
    '#cal-cam button.on{background:#10323b;border-color:#00d4ff;color:#bff3ff;}' +
    '#cal-cam button.shut{width:68px;height:68px;border-radius:50%;background:#fff;border:4px solid #00d4ff;padding:0;}' +
    '#cal-cam button.done{background:#00d4ff;color:#000;border-color:#00d4ff;}' +
    '#cal-cam button:disabled{opacity:.45;cursor:default;}' +
    '#cal-cam .cc-thumbs{display:flex;gap:4px;}' +
    '#cal-cam .cc-thumbs img{width:40px;height:40px;object-fit:cover;border-radius:6px;border:1px solid #29414c;}' +
    '#cal-cam .cc-msg{padding:16px;max-width:560px;margin:auto;}' +
    '#cal-cam .cc-tools{position:absolute;right:10px;top:calc(40px + env(safe-area-inset-top, 0px));display:flex;flex-direction:column;gap:8px;}' +
    '#cal-cam .cc-tool{background:rgba(11,16,19,.75);font-size:13px;}' +
    '#cal-cam .cc-msg code{background:#151c21;padding:2px 6px;border-radius:5px;}';

  function ensureCss(){
    if(document.getElementById('cal-cam-css')) return;
    var s = document.createElement('style'); s.id = 'cal-cam-css'; s.textContent = CSS; document.head.appendChild(s);
  }

  // Not a secure page: no camera, no sensors. Say how to get one.
  function explainInsecure(){
    ensureCss();
    var root = document.createElement('div'); root.id = 'cal-cam';
    var host = location.hostname;
    var ts = /\.ts\.net$/.test(host);
    root.innerHTML = '<div class="cc-msg"><h3 style="margin:0 0 8px;">📷 Camera + level needs a secure (https) address</h3>' +
      '<p>Browsers only give a page the camera and the tilt sensor over <b>https</b>. This page is <code>' + location.protocol + '//' + host + '</code>.</p>' +
      (ts ? '<p>You\'re on Tailscale: on the computer running CamScan, run<br><code>tailscale serve --bg ' + (location.port || '80') + '</code><br>' +
            'then open <code>https://' + host + '</code> (no port) on your phone.</p>'
          : '<p>Serve CamScan over https (e.g. <code>tailscale serve</code>, or a reverse proxy with a certificate), or open it as <code>http://localhost</code> on the computer running it.</p>') +
      '<p style="color:#9fb2bb;">Meanwhile, 📷 Add photo with your phone\'s own camera works as always — an iPhone still records its tilt in the photo.</p>' +
      '<button type="button" data-c="close">OK</button></div>';
    root.addEventListener('click', function(e){ if(e.target.closest('[data-c=close]')) root.remove(); });
    document.body.appendChild(root);
    log('camera', { step: 'insecure', ts: ts });
  }

  function open(){
    if(st) return true;
    if(!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia){ explainInsecure(); return false; }
    // iPhone: motion needs a yes, asked from this tap. Asked first, before the camera prompt.
    var perm = Promise.resolve('granted');
    try{
      if(window.DeviceOrientationEvent && typeof DeviceOrientationEvent.requestPermission === 'function')
        perm = DeviceOrientationEvent.requestPermission().catch(function(){ return 'denied'; });
    }catch(e){}
    ensureCss();
    var auto = false; try{ auto = localStorage.getItem('camscan.autoShutter') === '1'; }catch(e){}
    st = { stream: null, root: null, g: null, seen: false, shots: [], role: null, raf: 0, motion: 'pending',
           auto: auto, armed: true, okSince: null, shooting: false, torch: false, wake: null, ic: null };
    build();
    perm.then(function(p){ if(st) st.motion = p; });
    window.addEventListener('deviceorientation', onTilt);
    navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' },
                                                                 width: { ideal: 4032 }, height: { ideal: 3024 } } })
      .then(function(stream){
        if(!st){ stream.getTracks().forEach(function(t){ t.stop(); }); return; }
        st.stream = stream;
        var v = st.root.querySelector('video'); v.srcObject = stream;
        var p = v.play(); if(p && p.catch) p.catch(function(){});
        var track = stream.getVideoTracks()[0], caps = {};
        try{ caps = track.getCapabilities ? track.getCapabilities() : {}; }catch(e){}
        if(caps.torch) st.root.querySelector('[data-c=torch]').hidden = false;
        // The full-resolution still (Android Chrome); a frame of the video otherwise.
        try{ if(window.ImageCapture) st.ic = new ImageCapture(track); }catch(e){ st.ic = null; }
        // Keep the screen on while aiming.
        try{ if(navigator.wakeLock) navigator.wakeLock.request('screen').then(function(w){ if(st) st.wake = w; else w.release(); }, function(){}); }catch(e){}
        log('camera', { step: 'open', track: trackInfo(stream), torch: !!caps.torch, stills: !!st.ic, zero: !!(window.CalibCheck && window.CalibCheck.zero()) });
      }, function(err){
        if(!st) return;
        st.root.querySelector('.cc-read').textContent = '';
        st.root.querySelector('.cc-stage').innerHTML = '<div class="cc-msg">Could not open the camera (' +
          String((err && (err.name || err.message)) || 'refused') + '). Allow the camera for this site and try again, or use 📷 Add photo.</div>';
        log('camera', { step: 'refused', error: String(err && err.name) });
      });
    setTimeout(function(){ if(st && !st.seen) render(); }, 1500);
    return true;
  }
  function trackInfo(stream){
    try{ var s = stream.getVideoTracks()[0].getSettings(); return { w: s.width, h: s.height, facing: s.facingMode || null }; }catch(e){ return null; }
  }
  function close(){
    if(!st) return;
    window.removeEventListener('deviceorientation', onTilt);
    if(st.stream) st.stream.getTracks().forEach(function(t){ t.stop(); });
    if(st.wake){ try{ st.wake.release(); }catch(e){} }
    if(st.raf) cancelAnimationFrame(st.raf);
    if(st.root) st.root.remove();
    st = null;
  }
  function isOpen(){ return !!st; }

  function onTilt(e){
    if(!st || e.beta == null || e.gamma == null) return;
    // Less the sensor's own offset, where 📱 Phone check measured it (flat, both ways round).
    var z = (window.CalibCheck && window.CalibCheck.zero) ? window.CalibCheck.zero() : null;
    var g = gravityFrom(e.beta - (z ? z.beta : 0), e.gamma - (z ? z.gamma : 0), screenAngle());
    // Smoothed: a hand shakes, and the photo keeps the steady value.
    st.g = st.g ? st.g.map(function(v, i){ return 0.75 * v + 0.25 * g[i]; }) : g;
    st.seen = true;
    if(!st.raf) st.raf = requestAnimationFrame(function(){ if(st){ st.raf = 0; render(); } });
  }

  function build(){
    var root = document.createElement('div'); root.id = 'cal-cam';
    root.setAttribute('role', 'dialog'); root.setAttribute('aria-label', 'Camera with a level');
    root.innerHTML =
      '<div class="cc-stage"><video playsinline muted autoplay></video>' +
      '<div class="cc-lvl" hidden><div class="cc-bub"></div></div><div class="cc-hz0" hidden></div><div class="cc-hz" hidden></div>' +
      '<div class="cc-read">Opening the camera…</div>' +
      '<div class="cc-tools"><button type="button" class="cc-tool" data-c="auto" title="Take the photo by itself once the level holds steady">⏱ Auto</button>' +
      '<button type="button" class="cc-tool" data-c="torch" hidden title="Torch">🔦</button></div></div>' +
      '<div class="cc-bar">' +
      '<div class="cc-roles"><span class="cc-lbl">View:</span>' + ['auto', 'top', 'side', 'end'].map(function(r){
        return '<button type="button" data-c="role" data-role="' + r + '">' + ({ auto: 'Auto', top: 'Top', side: 'Side', end: 'End' })[r] + '</button>';
      }).join('') + '</div>' +
      '<div class="cc-row"><div class="cc-left"><button type="button" data-c="close" aria-label="Close the camera">✕</button>' +
      '<span class="cc-thumbs"></span></div>' +
      '<button type="button" class="shut" data-c="shoot" aria-label="Take the photo"></button>' +
      '<div class="cc-right"><button type="button" class="done" data-c="done" disabled>Done</button></div></div></div>';
    root.addEventListener('click', function(e){
      var b = e.target.closest('button'); if(!b || b.disabled || !st) return;
      var c = b.getAttribute('data-c');
      if(c === 'close'){ if(st.shots.length && !confirm('Discard the ' + st.shots.length + ' photo(s) taken?')) return; log('camera', { step: 'close', shots: st.shots.length }); close(); }
      else if(c === 'role'){ var r = b.getAttribute('data-role'); st.role = r === 'auto' ? null : r; render(); }
      else if(c === 'shoot') shoot(false);
      else if(c === 'auto'){ st.auto = !st.auto; st.armed = true; st.okSince = null; try{ localStorage.setItem('camscan.autoShutter', st.auto ? '1' : '0'); }catch(x){} render(); }
      else if(c === 'torch') torch(!st.torch);
      else if(c === 'done') done();
    });
    document.body.appendChild(root);
    st.root = root;
    render();
  }

  function render(){
    if(!st || !st.root) return;
    var root = st.root, read = root.querySelector('.cc-read');
    var lvlEl = root.querySelector('.cc-lvl'), bub = root.querySelector('.cc-bub');
    var hz = root.querySelector('.cc-hz'), hz0 = root.querySelector('.cc-hz0');
    root.querySelectorAll('[data-c=role]').forEach(function(b){
      var on = (b.getAttribute('data-role') === 'auto' && !st.role) || b.getAttribute('data-role') === st.role;
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    var ab = root.querySelector('[data-c=auto]');
    ab.classList.toggle('on', !!st.auto); ab.setAttribute('aria-pressed', st.auto ? 'true' : 'false');
    root.querySelector('[data-c=torch]').classList.toggle('on', !!st.torch);
    var done = root.querySelector('[data-c=done]');
    done.disabled = !st.shots.length; done.textContent = st.shots.length ? 'Done (' + st.shots.length + ') ▸' : 'Done';
    if(!st.g){
      lvlEl.hidden = hz.hidden = hz0.hidden = true; root.classList.remove('ok');
      if(st.stream) read.textContent = st.motion === 'denied' ? 'Motion access was refused — photos are taken without the level.'
                                     : (st.seen ? '' : 'No tilt reading on this device — photos are taken without the level.');
      return;
    }
    var L = levelOf(st.g), role = st.role || L.role, ok = false;
    if(role === 'top'){
      // Bullseye: the bubble floats to the high side; centre it.
      lvlEl.hidden = false; hz.hidden = hz0.hidden = true;
      var n = Math.hypot(st.g[0], st.g[1], st.g[2]) || 1, k = 54 / Math.sin(15 * Math.PI / 180);
      var bx = Math.max(-54, Math.min(54, -st.g[0] / n * k)), by = Math.max(-54, Math.min(54, -st.g[1] / n * k));
      bub.style.transform = 'translate(' + bx.toFixed(1) + 'px,' + by.toFixed(1) + 'px)';
      ok = L.down <= LEVEL_OK;
      read.textContent = 'Top view · ' + L.down.toFixed(1) + '° off straight down' + (ok ? ' ✓' : ' — centre the bubble');
    } else if(role === 'side' || role === 'end'){
      // An artificial horizon — it rises as the phone tips down, and turns against a roll:
      // level it and centre it.
      lvlEl.hidden = true; hz.hidden = hz0.hidden = false;
      var roll = L.roll, pitch = L.pitch;
      hz.style.transform = 'translateY(' + Math.max(-120, Math.min(120, -pitch * 6)).toFixed(1) + 'px) rotate(' + (-roll).toFixed(1) + 'deg)';
      ok = Math.abs(roll) <= LEVEL_OK && Math.abs(pitch) <= LEVEL_OK + 1;
      read.textContent = (role === 'end' ? 'End' : 'Side') + ' view · tilted ' + Math.abs(pitch).toFixed(1) + '°, turned ' + Math.abs(roll).toFixed(1) + '°' +
                         (ok ? ' ✓' : ' — level the line');
    } else {
      lvlEl.hidden = hz.hidden = hz0.hidden = true;
      read.textContent = L.down.toFixed(0) + '° off straight down — point straight down for a Top view, or straight across for a Side.';
    }
    root.classList.toggle('ok', ok);
    // ⏱ Auto: the photo takes itself once the level has held for 0.6 s; it waits for the
    // phone to move off level before the next one.
    if(st.auto && st.stream){
      if(!ok){ st.okSince = null; st.armed = true; }
      else if(st.armed && !st.shooting){
        if(!st.okSince) st.okSince = Date.now();
        if(Date.now() - st.okSince >= 600){ st.armed = false; shoot(true); }
        else read.textContent += ' — hold still…';
      }
      else if(!st.armed) read.textContent += ' · taken — move to the next view';
    }
  }

  // A JPEG comment right after the start marker: "camscan:" + JSON (photo_info.py reads it).
  function withComment(buf, obj){
    var txt = new TextEncoder().encode('camscan:' + JSON.stringify(obj));
    var src = new Uint8Array(buf);
    if(src[0] !== 0xFF || src[1] !== 0xD8 || txt.length > 4000) return buf;
    var out = new Uint8Array(src.length + 4 + txt.length);
    out[0] = 0xFF; out[1] = 0xD8; out[2] = 0xFF; out[3] = 0xFE;
    var len = txt.length + 2; out[4] = len >> 8; out[5] = len & 255;
    out.set(txt, 6); out.set(src.subarray(2), 6 + txt.length);
    return out.buffer;
  }

  function torch(on){
    var tr = st && st.stream && st.stream.getVideoTracks()[0];
    if(!tr) return;
    tr.applyConstraints({ advanced: [{ torch: !!on }] }).then(function(){ if(st){ st.torch = !!on; render(); } }, function(){});
  }

  // A small grey copy, mean 0 and length 1, of `src` turned by `rot` quarter turns and cut to
  // the aspect `asp` (w/h) — to tell which way up a still came back, against the video frame.
  function sig(src, sw, sh, rot, asp){
    var W = 32, H = Math.max(8, Math.round(32 / asp)), c = document.createElement('canvas'); c.width = W; c.height = H;
    var x = c.getContext('2d'), rw = rot % 2 ? sh : sw, rh = rot % 2 ? sw : sh;
    var cw = Math.min(rw, rh * asp), ch = cw / asp, k = W / cw;
    x.translate(W / 2, H / 2); x.rotate(rot * Math.PI / 2); x.scale(k, k);
    x.drawImage(src, -sw / 2, -sh / 2, sw, sh);
    var d = x.getImageData(0, 0, W, H).data, v = [], m = 0, n = 0;
    for(var i = 0; i < d.length; i += 4){ var g = 0.3 * d[i] + 0.59 * d[i + 1] + 0.11 * d[i + 2]; v.push(g); m += g; }
    m /= v.length; v = v.map(function(g){ return g - m; });
    v.forEach(function(g){ n += g * g; }); n = Math.sqrt(n) || 1;
    return v.map(function(g){ return g / n; });
  }
  // The still the browser takes at full resolution, turned to match the picture as shown —
  // which way up it came back is read off the video frame, since the tilt is in the shown
  // picture's axes. Anything doubtful falls back to the video frame itself.
  function grabStill(v){
    var vc = document.createElement('canvas'); vc.width = v.videoWidth; vc.height = v.videoHeight;
    vc.getContext('2d').drawImage(v, 0, 0);
    var fallback = { cnv: vc, path: 'video' };
    if(!st.ic || !window.createImageBitmap) return Promise.resolve(fallback);
    var asp = vc.width / vc.height;
    var timeout = new Promise(function(res){ setTimeout(function(){ res(null); }, 4000); });
    return Promise.race([st.ic.takePhoto().then(function(b){ return createImageBitmap(b); }), timeout]).then(function(bm){
      if(!bm || !(Math.max(bm.width, bm.height) > Math.max(vc.width, vc.height))) return fallback;   // no better than the video
      var ref = sig(vc, vc.width, vc.height, 0, asp), best = -2, second = -2, rot = 0;
      [0, 1, 2, 3].forEach(function(r){
        var s2 = sig(bm, bm.width, bm.height, r, asp), c = 0;
        for(var i = 0; i < ref.length && i < s2.length; i++) c += ref[i] * s2[i];
        if(c > best){ second = best; best = c; rot = r; } else if(c > second) second = c;
      });
      if(best < 0.6 || best - second < 0.05) return Object.assign(fallback, { why: 'orientation unsure ' + best.toFixed(2) });
      var rw = rot % 2 ? bm.height : bm.width, rh = rot % 2 ? bm.width : bm.height;
      var k = Math.min(1, 4032 / Math.max(rw, rh));           // a size the upload takes
      var c = document.createElement('canvas'); c.width = Math.round(rw * k); c.height = Math.round(rh * k);
      var x = c.getContext('2d'); x.translate(c.width / 2, c.height / 2); x.rotate(rot * Math.PI / 2); x.scale(k, k);
      x.drawImage(bm, -bm.width / 2, -bm.height / 2);
      return { cnv: c, path: 'photo', rot: rot, match: Math.round(best * 100) / 100 };
    }, function(){ return fallback; });
  }

  function shoot(auto){
    var v = st && st.root.querySelector('video');
    if(!v || !(v.videoWidth > 0) || st.shooting){ return; }
    var g = st.g ? st.g.slice() : null, L = g ? levelOf(g) : null, role = st.role, k = st.shots.length + 1;
    var flash = st.root.querySelector('.cc-stage'); flash.style.opacity = '0.4'; setTimeout(function(){ flash.style.opacity = ''; }, 120);
    st.shooting = true;
    grabStill(v).then(function(got){
      var cnv = got.cnv;
      cnv.toBlob(function(blob){
        if(!st){ return; }
        st.shooting = false;
        if(!blob) return;
        blob.arrayBuffer().then(function(ab){
          if(!st) return;
          var meta = { v: 1, t: new Date().toISOString(), screen: screenAngle(), src: got.path };
          if(g) meta.g = g.map(function(x){ return Math.round(x * 10000) / 10000; });
          if(role) meta.role = role;
          var name = 'camscan-' + new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19) + '-' + k + '.jpg';
          var file = new File([withComment(ab, meta)], name, { type: 'image/jpeg' });
          st.shots.push(file);
          var th = document.createElement('img'); th.src = URL.createObjectURL(blob); th.alt = 'photo ' + k;
          var box = st.root.querySelector('.cc-thumbs'); box.appendChild(th);
          while(box.children.length > 2) box.removeChild(box.firstChild);
          log('camera', { step: 'shot', k: k, w: cnv.width, h: cnv.height, src: got.path, rot: got.rot, match: got.match, why: got.why || null,
                          auto: !!auto, down: L ? Math.round(L.down * 10) / 10 : null, role: role || (L && L.role) || null });
          render();
        });
      }, 'image/jpeg', 0.92);
    }, function(){ if(st) st.shooting = false; });
  }

  // Hand the photos over as a pick: with a photo open they all join the part (calib.batch.js);
  // on the landing page the first opens and the rest join it.
  function done(){
    var files = st.shots.slice();
    log('camera', { step: 'done', shots: files.length });
    close();
    if(!files.length) return;
    var o = overlay();
    if(o && o.img && window.CalibBatch){ window.CalibBatch.add(files); return; }
    var inp = document.querySelector('#uploader input[type=file]');
    if(!inp) return;
    try{
      var dt = new DataTransfer(); files.forEach(function(f){ dt.items.add(f); });
      inp.files = dt.files;
      inp.dispatchEvent(new Event('change', { bubbles: true }));
    }catch(e){
      if(o && o._toast) o._toast('This browser could not hand the photos over — use 📷 Add photo instead.', { autoMs: 5000 });
    }
  }

  // Entry: "📷 Camera + level" under the upload box on the landing page.
  function ensureLanding(){
    var host = document.querySelector('.landing-card');
    if(!host || document.getElementById('cal-landing-camera')) return;
    var anchor = document.getElementById('cal-landing-quick') || document.getElementById('uploader');
    if(!anchor) return;
    var b = document.createElement('button'); b.type = 'button'; b.id = 'cal-landing-camera';
    b.textContent = '📷 Camera + level — square-on photos, tilt recorded';
    b.style.cssText = 'margin-top:8px;min-height:44px;width:100%;padding:9px 14px;border-radius:10px;cursor:pointer;background:#151c21;color:#cfe6ee;' +
                      'border:1px solid #29414c;font:600 14px Segoe UI,system-ui,sans-serif;';
    b.onclick = function(){ open(); };
    anchor.parentNode.insertBefore(b, anchor.nextSibling);
  }

  window.CalibCapture = { open: open, close: close, isOpen: isOpen, gravityFrom: gravityFrom, levelOf: levelOf };
  function boot(){ ensureLanding(); setInterval(ensureLanding, 600); }
  if(document.readyState !== 'loading') boot(); else document.addEventListener('DOMContentLoaded', boot);
})();
