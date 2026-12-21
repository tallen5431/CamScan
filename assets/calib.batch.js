/* Several photos at once: the extra photos of a multi-photo pick go into the job.
 *
 * A phone cannot drag files onto a page; its photo picker is the way in, and it can return
 * several photos at once. The page opens one photo at a time (the upload callback builds its
 * viewer), so the FIRST photo picked opens as usual and each of the others is calibrated on
 * the server (/api/calibrate: the same marker detection an upload gets) and stored in the
 * job as a view, ready to open from Sides or the job panel. On a computer, dropping several
 * images on the upload box does the same.
 *
 * The upload box's file input is made `multiple` by app.py; Dash's Upload takes one file, so
 * this trims the pick to its first photo before Dash sees it and queues the rest.
 */
(function(){
  'use strict';
  var queue = [], busy = false, total = 0, added = 0, failed = [], firstKept = false;

  function overlay(){ var el = document.querySelector('.cal-view'); return el && el.__overlay; }
  function uploaderInput(){ return document.querySelector('#uploader input[type=file]'); }
  function isImage(f){ return !!f && (/^image\//.test(f.type || '') || /\.(jpe?g|png|webp|bmp|tiff?)$/i.test(f.name || '')); }
  function toast(msg, opts){ var o = overlay(); try{ return (o && o._toast) ? o._toast(msg, opts || {}) : null; }catch(e){ return null; } }
  function apiUrl(path){                           // as calib.job.js: under Dash's path prefix
    var base = '/';
    try{ var cfg = JSON.parse(document.getElementById('_dash-config').textContent); base = cfg.requests_pathname_prefix || '/'; }catch(e){}
    if(base.charAt(base.length - 1) !== '/') base += '/';
    return base + path.replace(/^\//, '');
  }

  // Hand Dash only the first photo; returns false when the browser cannot trim the pick.
  function keepFirst(inp, first){
    try{ var dt = new DataTransfer(); dt.items.add(first); inp.files = dt.files; return true; }catch(e){ return false; }
  }
  function enqueue(files){
    if(!files.length) return;
    queue = queue.concat(files); total += files.length;
    pump();
  }

  // A pick from the photo picker: runs before Dash's own listener (capture phase, on the
  // document, above the page's root).
  document.addEventListener('change', function(e){
    var inp = e.target;
    if(!inp || inp !== uploaderInput()) return;
    var files = Array.prototype.slice.call(inp.files || []).filter(isImage);
    if(files.length < 2) return;
    if(!keepFirst(inp, files[0])) return;          // an old browser: Dash takes the pick as it is
    enqueue(files.slice(1));
  }, true);

  // Several images dropped on the upload box (a computer): the first goes in as a pick.
  document.addEventListener('drop', function(e){
    var host = document.getElementById('uploader');
    if(!host || !host.contains(e.target) || !e.dataTransfer) return;
    var files = Array.prototype.slice.call(e.dataTransfer.files || []).filter(isImage);
    if(files.length < 2) return;
    var inp = uploaderInput();
    if(!inp || !keepFirst(inp, files[0])) return;
    e.preventDefault(); e.stopPropagation();
    enqueue(files.slice(1));
    inp.dispatchEvent(new Event('change', { bubbles: true }));
  }, true);

  function readDataURL(file){
    return new Promise(function(res, rej){
      var r = new FileReader();
      r.onload = function(){ res(r.result); };
      r.onerror = function(){ rej(new Error('could not read the file')); };
      r.readAsDataURL(file);
    });
  }
  function loadImage(src){
    return new Promise(function(res, rej){
      var im = new Image();
      im.onload = function(){ res(im); };
      im.onerror = function(){ rej(new Error('not an image the browser can show')); };
      im.src = src;
    });
  }

  // One photo -> a stored view: calibrated at full size (marker detection wants every
  // pixel, and the EXIF lens), kept at 1600 px on its long side like any stored view, with
  // the calibration scaled to match (the overlay's own _scaleCalib).
  var STORE_PX = 1600;
  function makeRecord(file, o){
    var units = (o && o.opts && o.opts.units) || 'mm';
    return readDataURL(file).then(function(durl){
      return fetch(apiUrl('api/calibrate'), { method: 'POST', headers: { 'Content-Type': 'application/json' },
                                              body: JSON.stringify({ image: durl, filename: file.name || 'photo.jpg' }) })
        .then(function(r){ return r.json().catch(function(){ return { ok: false, error: 'server error ' + r.status }; }); })
        .then(function(j){
          if(!j || !j.ok) throw new Error((j && j.error) || 'could not be processed');
          return loadImage(durl).then(function(im){
            var W = im.naturalWidth, H = im.naturalHeight;
            var s = Math.min(1, STORE_PX / Math.max(W, H));
            var cw = Math.max(1, Math.round(W * s)), ch = Math.max(1, Math.round(H * s));
            var cnv = document.createElement('canvas'); cnv.width = cw; cnv.height = ch;
            cnv.getContext('2d').drawImage(im, 0, 0, cw, ch);
            var raw = cnv.toDataURL('image/jpeg', 0.85);
            var calib = j.calib || { markers: [] };
            // The browser and the server must agree on which way up the photo is (both apply
            // its EXIF turn); if not, its marker positions would be wrong: drop them.
            if(Math.abs(j.width - W) > 2 || Math.abs(j.height - H) > 2) calib = { markers: [], image_size: { width: W, height: H } };
            calib = (o && o._scaleCalib) ? o._scaleCalib(calib, s) : calib;
            var markers = (calib.markers || []).length, usable = markers > 0 && calib.calibration_usable !== false;
            return {
              // Kept smaller than the file: the job list says so on this photo, for as long as it
              // is in the job (the batch toast said it in jargon and was gone in seconds).
              reduced_from: s < 1 ? [W, H] : undefined,
              label: '', image: raw, measurements: [], units: units, capturedAt: new Date().toISOString(),
              sourceId: 'batch-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8),
              scale: { calibrated: usable, mm_per_px: usable ? (calib.mm_per_px || 0) : 0, unit: units,
                       perspective: usable && !!calib.homography,
                       source: usable ? ('printed square ' + (calib.marker_size_mm || '') + ' mm') : 'none',
                       confidence: calib.calibration_confidence || null },
              restore: { v: 1, w: cw, h: ch, raw: raw, calib: calib, ann: [], units: units,
                         manual: { mmPerPx: null, homography: null, ref: null, line: null, markerConfirmed: false, extentPx: null } }
            };
          });
        });
    });
  }

  // The first photo must be on screen first: its overlay scales the others' calibrations,
  // and it is stored too, so every photo picked is in the part and in Sides.
  function waitForFirst(){
    return new Promise(function(res){
      var t0 = Date.now();
      (function poll(){
        var o = overlay();
        if(o && o.img && o.img.naturalWidth > 0 && o.data) return res(o);
        if(Date.now() - t0 > 60000) return res(o || null);
        setTimeout(poll, 250);
      })();
    });
  }

  function pump(){
    if(busy) return;
    busy = true;
    waitForFirst().then(function(o){
      var J = window.CalibJob;
      if(!firstKept && J && J.captureCurrent){ try{ J.captureCurrent(null, true); }catch(e){} firstKept = true; }
      var t = toast('Adding your other photos to the part… 0 of ' + total, { autoMs: 0 });
      (function next(){
        if(!queue.length){
          busy = false;
          var msg = added + ' more photo' + (added === 1 ? '' : 's') + ' added to the part' +
                    (failed.length ? '; not added: ' + failed.join(', ') : '') +
                    '. Switch photos with Sides at the top, or the photo list.' +
                    // They are kept smaller than the photo on screen (the same size the trace
                    // works at); said, so a fine hole pattern is opened on its own instead.
                    (added ? ' Photos bigger than ' + STORE_PX + ' px are kept smaller; the photo list marks them.' : '');
          var acts = (J && J.open) ? [{ label: '🗂 Photos', fn: function(){ J.open(); } }] : [];
          // Several photos of one part: the guided build turns them into the part, one card.
          if(added && window.CalibGuided) acts.unshift({ label: '🪄 Make the part', fn: function(){ window.CalibGuided.start(); } });
          if(!acts.length) acts = null;
          if(t && t.update){ t.update(msg, failed.length ? 'warn' : 'ok', acts); setTimeout(t.dismiss, 9000); }
          else toast(msg, { autoMs: 9000 });
          if(window.CalibLog) window.CalibLog.add('batch', { added: added, failed: failed.length, total: total });
          total = 0; added = 0; failed = [];
          return;
        }
        var f = queue.shift();
        if(t && t.update) t.update('Adding your other photos to the part… ' + (added + failed.length + 1) + ' of ' + total);
        makeRecord(f, overlay() || o).then(function(rec){
          if(J && J.addRecords && J.addRecords([rec]) !== false) added++;
          else failed.push(f.name || 'a photo');
        }, function(err){
          failed.push((f.name || 'a photo') + ' (' + err.message + ')');
        }).then(next);
      })();
    });
  }

  // Leaving while photos are still being added would lose the rest.
  window.addEventListener('beforeunload', function(e){
    if(busy && queue.length){ e.preventDefault(); e.returnValue = ''; }
  });

  window.CalibBatch = { add: enqueue, busy: function(){ return busy; } };
})();
