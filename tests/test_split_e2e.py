"""Browser end-to-end test: ✂ Split a long part into pieces that fit the bed (calib.split.js).

The running-board step-pad cover is 700-900 mm long and the owner's bed is 256 mm. This drives
the Build dialog, in Chromium against the real server, with a synthetic 800 x 170 mm cover
(3 mm walls, 86 deep) and one 6.6 mm hole at 400 mm:

  1. Every preview sends `split` with the bed; the server says 4 pieces, and the dialog offers
     "✂ Split to fit the bed" in plain words (and in the always-visible footer).
  2. One tap: "4 pieces, each fits your 256 mm bed", the joint and why (a tab inside, for a
     shell), the cuts on the drawing, the pieces in alternating colours in the 3D view.
  3. A cut nudged with + goes to the server as a typed cut; a cut typed onto the hole is
     refused with the hole named, and a tap on the suggested place fixes it.
  4. Joint: Pins shows the pin choice (and only then), steel shows the diameter; back to a
     tab inside.
  5. "⬇ Download pieces (ZIP) · 4" downloads part-pieces.zip with piece_01-04.stl, the tabs and
     ASSEMBLY.txt, cut where the preview showed; STEP still says it is the whole part.
  6. 💾 Save job writes the split settings; the saved file loaded in a fresh browser brings
     them back, and the next preview sends the same split.
  7. A 390 x 844 phone: the offer and the split section fit without sideways scrolling, every
     control is at least 40 px, none is covered, and screenshots are written for a look.

    .venv/bin/python tests/test_split_e2e.py

Screenshots go to $CAMSCAN_SPLIT_SHOTS (default: a temp folder). It SKIPS cleanly (exit 0)
where Playwright or a browser isn't available — unless CAMSCAN_E2E_REQUIRE=1, as CI sets it.
"""
import os
import sys
import json
import math
import time
import base64
import zipfile
import tempfile
import subprocess
import urllib.request
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8281")
SHOTS = os.getenv("CAMSCAN_SPLIT_SHOTS") or os.path.join(tempfile.gettempdir(), "camscan-ui-split")


def _skip(msg):
    if os.getenv("CAMSCAN_E2E_REQUIRE") == "1":
        print(f"E2E_RESULT: FAIL (required but skipped: {msg})")
        sys.exit(3)
    print(f"E2E_RESULT: SKIP ({msg})")
    sys.exit(0)


try:
    import cv2
    import numpy as np
    from playwright.sync_api import sync_playwright
except Exception as e:  # pragma: no cover - environment without deps
    _skip(f"missing dependency: {e}")

_CHROMIUM = None
for cand in (os.getenv("PLAYWRIGHT_CHROMIUM"), "/opt/pw-browsers/chromium"):
    if cand and os.path.exists(cand):
        _CHROMIUM = cand
        break

_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)
    return ok


# The cover: an 800 x 170 mm Top at 0.5 mm/px, a 6.6 mm hole at 400 mm, 86 deep, 3 mm walls.
MM_PER_PX = 0.5
HOLE = [[800 + 6.6 * math.cos(2 * math.pi * k / 32), 170 + 6.6 * math.sin(2 * math.pi * k / 32)] for k in range(32)]
PART = {"views": {"top": {"points": [[0, 0], [1600, 0], [1600, 340], [0, 340]], "mm_per_px": MM_PER_PX,
                          "image_height": 600, "size_mm": [800, 170], "holes": [HOLE], "source": "photo-a",
                          "ann_id": None, "rot": 0, "flip_h": False, "flip_v": False}},
        "opts": {"depth": 86, "wall": 3}}


def _bundle(path):
    """A job file with two plain photos and the cover as its 3D part (no split yet)."""
    img = np.full((300, 400, 3), 180, np.uint8)
    cv2.rectangle(img, (60, 60), (320, 240), (60, 62, 66), -1)
    raw = "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", img)[1].tobytes()).decode()

    def view(label, key):
        return {"label": label, "image": raw, "units": "mm", "scale": {"calibrated": True}, "measurements": [],
                "photoKey": key,
                "restore": {"v": 1, "w": 400, "h": 300, "raw": raw,
                            "calib": {"markers": [], "image_size": {"width": 400, "height": 300}},
                            "ann": [], "units": "mm", "manual": {"mmPerPx": 0.5, "homography": None, "ref": None}}}
    b = {"kind": "camscan.job", "version": 1, "id": "job-split", "createdAt": "2026-01-01T00:00:00Z",
         "brief": {"part": "step pad"}, "views": [view("Top", "photo-a"), view("End", "photo-b")], "part3d": PART}
    json.dump(b, open(path, "w"))
    return path


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _is_part(r):
    return "/api/export/part" in r.url


def _split_body(req):
    try:
        return (json.loads(req.post_data or "{}") or {}).get("split")
    except Exception:
        return None


def _land_and_load(pg, path):
    pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
    pg.wait_for_function("window.CalibJob && window.CalibPart3D && window.CalibSplit && document.querySelector('.landing-card')",
                         timeout=15000)
    pg.evaluate("localStorage.setItem('camscan.printBed', '[256,256]')")
    pg.wait_for_selector("#cal-landing-load", timeout=8000)
    with pg.expect_file_chooser() as fc:
        pg.click("#cal-landing-load button")
    fc.value.set_files(path)
    pg.wait_for_selector("#cal-job-panel", timeout=8000)
    pg.wait_for_function("!!window.CalibJob.part().views.top", timeout=8000)
    pg.evaluate("()=>{ var p=document.getElementById('cal-job-panel'); if(p) p.remove(); }")


def _open(pg):
    """Open the Build dialog and wait for its first preview's answer."""
    with pg.expect_response(lambda r: _is_part(r) and '"preview":true' in (r.request.post_data or ""), timeout=30000) as first:
        pg.evaluate("window.CalibPart3D.open()")
    return first.value


def _act(pg, action, want=None, timeout=30000):
    """Do something in the dialog and return (request split, response json) of the preview it causes."""
    with pg.expect_response(lambda r: _is_part(r) and (want is None or want(_split_body(r.request) or {})),
                            timeout=timeout) as resp:
        action()
    r = resp.value
    return _split_body(r.request), r.json()


def _desktop(browser, bundle, notes):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    _land_and_load(pg, bundle)

    # 1. The first preview sends split (off) with the bed; the server plans 4 pieces; the offer.
    first = _open(pg)
    sb = _split_body(first.request) or {}
    # The bed from the dialog's fields; the height from the built-in Default profile (256 mm).
    check("every preview sends split with the bed", sb.get("enabled") is False and sb.get("bed_mm") == [256, 256, 256],
          json.dumps(sb))
    fj = first.json()
    plan = (fj.get("info") or {}).get("split_plan") or {}
    check("the server plans 4 pieces on a 256 mm bed", plan.get("pieces_n") == 4 and plan.get("needed") is True, json.dumps(plan))
    pg.wait_for_selector("#cal-split-offer", timeout=8000)
    offer = pg.inner_text("#cal-split")
    check("the dialog says plainly it does not fit, and offers Split",
          "too big for your 256 mm print bed" in offer and "4 pieces" in offer and "Split to fit the bed" in offer, offer)
    check("the footer offers it too (seen without scrolling)",
          pg.locator('#cal-part-status button[data-split="on"]').count() == 1, pg.inner_text("#cal-part-status"))
    check("no ZIP button while Split is off", not pg.is_visible("#cal-part-build-zip"))
    notes_txt = pg.inner_text("#cal-part-panel")
    check("the bed note uses the server's cuts", "cuts at 200 / 362.7 / 600 mm" in notes_txt,
          [ln for ln in notes_txt.splitlines() if "bed" in ln][:3])

    # 2. One tap: 4 pieces, the joint and why, the drawing and the 3D colours.
    sb, j = _act(pg, lambda: pg.click("#cal-split-on"), lambda s: s.get("enabled") is True)
    si = j["info"].get("split") or {}
    check("Split on goes to the server and comes back with 4 pieces",
          si.get("ok") and len(si.get("pieces") or []) == 4 and "split" in j.get("preview", {}), json.dumps(sb))
    pg.wait_for_function("document.getElementById('cal-split-summary').innerText.includes('4 pieces')", timeout=8000)
    summ = pg.inner_text("#cal-split-summary")
    check("'4 pieces, each fits your 256 mm bed'", "4 pieces, each fits your 256 mm bed" in summ, summ)
    why = pg.inner_text("#cal-split-why")
    check("the joint and a one-line why", "Joining tab inside" in why and "hollow cover" in why and "glue-in tab" in why, why)
    check("the cuts as numbers, mm from the left", pg.eval_on_selector_all(".cal-split-at", "e=>e.map(x=>x.value)") == ["200", "362.7", "600"],
          str(pg.eval_on_selector_all(".cal-split-at", "e=>e.map(x=>x.value)")))
    check("the drawing shows 3 cut lines and 4 tinted pieces",
          pg.locator('#cal-part-preview line[data-split-cut="x"]').count() == 3 and
          pg.locator("#cal-part-preview rect[data-split-piece]").count() == 4)
    pg.locator("#cal-part-preview").screenshot(path=os.path.join(SHOTS, "0-desktop-drawing.png"))
    pg.wait_for_function("+document.getElementById('cal-part-3d').getAttribute('data-faces')>0", timeout=8000)
    amber = pg.evaluate("""(()=>{const c=document.getElementById('cal-part-3d'), d=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
      let a=0,t=0; for(let i=0;i<d.length;i+=16){ const r=d[i],g=d[i+1],b=d[i+2];
        if(r>b+50 && r>=g && g>b+20) a++; else if(b>r+30 && g>r+30) t++; } return [a,t];})()""")
    check("the 3D view shows the pieces in two colours", amber[0] > 50 and amber[1] > 50, str(amber))
    check("the ZIP button shows the piece count", pg.inner_text("#cal-part-build-zip").strip() == "⬇ Download pieces (ZIP) · 4"
          and not pg.is_disabled("#cal-part-build-zip"), pg.inner_text("#cal-part-build-zip"))
    check("STEP says it stays the whole part", "whole part" in (pg.get_attribute("#cal-part-build-step", "title") or ""))
    check("the saved settings say Split is on", pg.evaluate("window.CalibJob.part().opts.split.enabled") is True)

    # 3. A + nudge becomes a typed cut; a cut typed on the hole is refused, the suggestion fixes it.
    sb, j = _act(pg, lambda: pg.locator('.cal-split-cut[data-cut="0"] button[data-nudge="1"]').click(),
                 lambda s: s.get("auto") is False)
    check("+ moves cut 1 by 5 mm, sent as typed cuts", sb.get("cuts") == [{"axis": "x", "at_mm": 205}, {"axis": "x", "at_mm": 362.7},
                                                                          {"axis": "x", "at_mm": 600}], json.dumps(sb.get("cuts")))
    pc = [(p["from_mm"], p["to_mm"]) for p in (j["info"]["split"].get("pieces") or [])]
    check("the pieces follow the moved cut", pc[:1] == [(0.0, 205.0)], str(pc))
    pg.wait_for_selector("#cal-split-reset", timeout=5000)

    def type_400():
        pg.fill('.cal-split-cut[data-cut="1"] input', "400")
        pg.press('.cal-split-cut[data-cut="1"] input', "Enter")
    sb, j = _act(pg, type_400, lambda s: any(c.get("at_mm") == 400 for c in s.get("cuts") or []))
    pg.wait_for_selector("#cal-split-suggest button", timeout=8000)
    summ = pg.inner_text("#cal-split-summary")
    pg.locator("#cal-split").screenshot(path=os.path.join(SHOTS, "0-desktop-refused.png"))
    check("a cut on the hole is refused, naming the hole", "goes through Top hole 1" in summ and "362.7" in summ, summ)
    check("the ZIP is off while the cuts are refused", pg.is_disabled("#cal-part-build-zip"))
    sug = pg.eval_on_selector_all("#cal-split-suggest button", "e=>e.map(x=>x.innerText)")
    check("the clear places are offered as buttons", sug == ["Move it to 362.7 mm", "Move it to 437.3 mm"], str(sug))
    sb, j = _act(pg, lambda: pg.click('#cal-split-suggest button[data-suggest="437.3"]'),
                 lambda s: any(c.get("at_mm") == 437.3 for c in s.get("cuts") or []))
    check("a tap on the suggestion fixes it", (j["info"].get("split") or {}).get("ok") is True, json.dumps(sb.get("cuts")))

    # 4. Joint: Pins shows the pin choice, steel its diameter; then back to a tab inside.
    check("no pin choice for a tab inside", pg.locator("#cal-split-pin").count() == 0)
    sb, j = _act(pg, lambda: pg.click('#cal-split-joints [data-joint="pins"]'), lambda s: s.get("joint") == "pins")
    pg.wait_for_selector("#cal-split-pin-kind", timeout=5000)
    check("Pins shows the pin choice (filament, no diameter)", pg.locator("#cal-split-pin-d").count() == 0
          and pg.input_value("#cal-split-pin-kind") == "filament")
    sb, j = _act(pg, lambda: pg.select_option("#cal-split-pin-kind", "steel"),
                 lambda s: (s.get("pin") or {}).get("kind") == "steel")
    pg.wait_for_selector("#cal-split-pin-d", timeout=5000)
    sb, j = _act(pg, lambda: (pg.fill("#cal-split-pin-d", "4"), pg.press("#cal-split-pin-d", "Tab")),
                 lambda s: (s.get("pin") or {}).get("d_mm") == 4)
    check("steel dowels: a diameter, sent", sb.get("pin") == {"kind": "steel", "d_mm": 4}, json.dumps(sb.get("pin")))
    ws = pg.inner_text("#cal-split-warnings") if pg.locator("#cal-split-warnings").count() else ""
    check("a 3 mm wall has no room for pins: the server's warning is shown", "no room" in ws, ws[:200])
    sb, j = _act(pg, lambda: pg.click('#cal-split-joints [data-joint="splice"]'), lambda s: s.get("joint") == "splice")
    pg.wait_for_function("!document.getElementById('cal-split-pin')", timeout=5000)
    check("back to a tab inside: the pin choice goes", pg.locator("#cal-split-pin").count() == 0)
    last = j["info"]["split"]

    # 5. The ZIP: the files, cut where the preview showed.
    pg.wait_for_function("!document.getElementById('cal-part-build-zip').disabled", timeout=8000)
    with pg.expect_response(lambda r: _is_part(r) and '"zip"' in (r.request.post_data or ""), timeout=30000) as zr:
        with pg.expect_download(timeout=30000) as dl:
            pg.click("#cal-part-build-zip")
    zresp = zr.value
    path = dl.value.path()
    names = sorted(zipfile.ZipFile(path).namelist())
    check("ZIP: part-pieces.zip", dl.value.suggested_filename == "part-pieces.zip", dl.value.suggested_filename)
    check("ZIP: 4 pieces, 3 tabs, ASSEMBLY.txt",
          names == ["ASSEMBLY.txt", "piece_01.stl", "piece_02.stl", "piece_03.stl", "piece_04.stl",
                    "tab_01.stl", "tab_02.stl", "tab_03.stl"], str(names))
    hdr = json.loads(zresp.headers.get("x-camscan-info") or "{}").get("split") or {}
    check("ZIP is cut where the preview showed",
          hdr.get("cuts") == [[c["axis"], c["at_mm"]] for c in last["cuts"]] and hdr.get("n") == 4, json.dumps(hdr)[:300])
    pg.wait_for_function("document.getElementById('cal-part-status').innerText.includes('part-pieces.zip')", timeout=8000)
    check("the status says what came", "ASSEMBLY.txt" in pg.inner_text("#cal-part-status"))
    saved_split = pg.evaluate("JSON.parse(JSON.stringify(window.CalibJob.part().opts.split))")

    # 6. 💾 Save job writes the split settings.
    pg.click("#cal-part-panel button[aria-label='Close']")
    pg.evaluate("window.CalibJob.open()")
    pg.wait_for_selector("#cal-job-panel", timeout=8000)
    with pg.expect_download(timeout=15000) as jd:
        pg.locator("#cal-job-panel").get_by_role("button", name="💾 Save job").click()
    saved = json.load(open(jd.value.path()))
    ss = ((saved.get("part3d") or {}).get("opts") or {}).get("split")
    check("Save job writes the split settings", ss == saved_split and ss.get("auto") is False and ss.get("joint") == "splice",
          json.dumps(ss))
    out = os.path.join(SHOTS, "saved-split.camscan.json")
    json.dump(saved, open(out, "w"))
    check("no page errors (desktop)", not errors, "; ".join(errors)[:300])
    ctx.close()
    notes.append(f"zip {len(names)} files")
    return out, saved_split


def _reloaded(browser, saved_path, saved_split):
    # 6b. The saved file in a fresh browser: the settings come back, and the preview sends them.
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    _land_and_load(pg, saved_path)
    got = pg.evaluate("JSON.parse(JSON.stringify(window.CalibJob.part().opts.split || null))")
    check("Load job brings the split settings back", got == saved_split, json.dumps(got))
    first = _open(pg)
    sb = _split_body(first.request) or {}
    check("the reloaded job's preview sends the same cuts and joint",
          sb.get("enabled") is True and sb.get("auto") is False and sb.get("cuts") == saved_split["cuts"] and sb.get("joint") == "splice",
          json.dumps(sb))
    pg.wait_for_function("document.getElementById('cal-split-summary') && document.getElementById('cal-split-summary').innerText.includes('4 pieces')",
                         timeout=10000)
    vals = pg.eval_on_selector_all(".cal-split-at", "e=>e.map(x=>+x.value)")
    check("the cut fields show the saved cuts", vals == [c["at_mm"] for c in saved_split["cuts"]], str(vals))
    check("no page errors (reload)", not errors, "; ".join(errors)[:300])
    ctx.close()


def _phone_checks(pg, name):
    """No sideways scroll, every split control ≥ 40 px and not covered."""
    res = pg.evaluate("""(()=>{
      const out={overflow:[], small:[], covered:[]};
      const vw=document.documentElement.clientWidth;
      if(document.documentElement.scrollWidth>vw+1) out.overflow.push('page '+document.documentElement.scrollWidth);
      const panel=document.getElementById('cal-part-panel');
      if(panel && panel.scrollWidth>panel.clientWidth+1) out.overflow.push('panel '+panel.scrollWidth+'>'+panel.clientWidth);
      const card=document.getElementById('cal-part-card').getBoundingClientRect();
      const els=[...document.querySelectorAll('#cal-split button, #cal-split input, #cal-split select, #cal-part-build-zip')]
        .filter(e=>e.offsetParent!==null);
      for(const e of els){
        const r=e.getBoundingClientRect(), id=(e.id||e.getAttribute('aria-label')||e.innerText||e.tagName).slice(0,40);
        if(r.right>card.right+1 || r.left<card.left-1) out.overflow.push(id+' '+Math.round(r.left)+'..'+Math.round(r.right));
        if(r.height<40 || r.width<40) out.small.push(id+' '+Math.round(r.width)+'x'+Math.round(r.height));
      }
      return out;})()""")
    covered = []
    els = pg.locator("#cal-split button:visible, #cal-split input:visible, #cal-split select:visible, #cal-part-build-zip:visible")
    for i in range(els.count()):
        el = els.nth(i)
        el.evaluate("e=>e.scrollIntoView({block:'center'})")
        ok = el.evaluate("""e=>{const r=e.getBoundingClientRect(), x=r.left+r.width/2, y=r.top+r.height/2;
          const h=document.elementFromPoint(x,y); return !!h && (h===e || e.contains(h));}""")
        if not ok:
            covered.append(el.evaluate("e=>(e.id||e.getAttribute('aria-label')||e.innerText||e.tagName).slice(0,40)"))
    check(f"phone ({name}): no sideways scroll", not res["overflow"], str(res["overflow"]))
    check(f"phone ({name}): every control at least 40 px", not res["small"], str(res["small"]))
    check(f"phone ({name}): nothing covered", not covered, str(covered))


def _phone(browser, saved_path):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    _land_and_load(pg, saved_path)
    # Start from the offer: Split off.
    pg.evaluate("(()=>{const o=window.CalibJob.part().opts; o.split={enabled:false}; window.CalibJob.savePart();})()")
    _open(pg)
    pg.wait_for_selector("#cal-split-offer", timeout=10000)
    pg.wait_for_timeout(400)
    pg.screenshot(path=os.path.join(SHOTS, "1-dialog-top.png"))
    pg.locator("#cal-split").evaluate("e=>e.scrollIntoView({block:'center'})")
    pg.wait_for_timeout(200)
    pg.screenshot(path=os.path.join(SHOTS, "2-offer.png"))
    _phone_checks(pg, "offer")
    # One tap on the footer's button.
    _act(pg, lambda: pg.locator('#cal-part-status button[data-split="on"]').tap(), lambda s: s.get("enabled") is True)
    pg.wait_for_function("document.getElementById('cal-split-summary').innerText.includes('4 pieces')", timeout=10000)
    pg.wait_for_timeout(300)
    pg.locator("#cal-split").evaluate("e=>e.scrollIntoView({block:'start'})")
    pg.wait_for_timeout(200)
    pg.screenshot(path=os.path.join(SHOTS, "3-split-on.png"))
    pg.locator("#cal-split-joints").evaluate("e=>e.scrollIntoView({block:'center'})")
    pg.wait_for_timeout(200)
    pg.screenshot(path=os.path.join(SHOTS, "4-joints-and-zip.png"))
    pg.locator("#cal-split").screenshot(path=os.path.join(SHOTS, "5-split-section.png"))
    pg.locator("#cal-part-3d-wrap").evaluate("e=>e.scrollIntoView({block:'start'})")
    pg.wait_for_timeout(200)
    pg.screenshot(path=os.path.join(SHOTS, "6-preview-pieces.png"))
    _phone_checks(pg, "split on")
    zb = pg.locator("#cal-part-build-zip").bounding_box()
    check("phone: the ZIP button is on screen in the footer", zb is not None and zb["y"] + zb["height"] <= 844 and zb["y"] > 500,
          str(zb))
    # Pins, for the pin choice's layout.
    _act(pg, lambda: pg.locator('#cal-split-joints [data-joint="pins"]').tap(), lambda s: s.get("joint") == "pins")
    pg.wait_for_selector("#cal-split-pin-kind", timeout=5000)
    _act(pg, lambda: pg.select_option("#cal-split-pin-kind", "steel"), lambda s: (s.get("pin") or {}).get("kind") == "steel")
    pg.wait_for_selector("#cal-split-pin-d", timeout=8000)
    pg.locator("#cal-split-pin").evaluate("e=>e.scrollIntoView({block:'center'})")
    pg.wait_for_timeout(300)
    pg.screenshot(path=os.path.join(SHOTS, "7-pins.png"))
    _phone_checks(pg, "pins")
    check("no page errors (phone)", not errors, "; ".join(errors)[:300])
    ctx.close()


def main():
    os.makedirs(SHOTS, exist_ok=True)
    bundle = _bundle(os.path.join(SHOTS, "e2e-split.camscan.json"))
    # Printer profiles in a file of the test's own: a profile saved on this machine (its bed,
    # its shrink) must not change what the dialog says.
    env = dict(os.environ, PORT=PORT, HOST="127.0.0.1",
               CAMSCAN_FIT_PROFILES=os.path.join(tempfile.mkdtemp(prefix="camscan-split-"), "fit_profiles.json"))
    srv = subprocess.Popen([sys.executable, "app.py"], cwd=str(ROOT), env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    notes = []
    try:
        if not _wait_server():
            print("E2E_RESULT: FAIL (server did not start)")
            return 1
        with sync_playwright() as p:
            try:
                launch = {"args": ["--no-proxy-server", "--no-sandbox"]}
                if _CHROMIUM:
                    launch["executable_path"] = _CHROMIUM
                browser = p.chromium.launch(**launch)
            except Exception as e:
                _skip(f"cannot launch chromium: {e}")
            try:
                saved_path, saved_split = _desktop(browser, bundle, notes)
                _reloaded(browser, saved_path, saved_split)
                _phone(browser, saved_path)
            except Exception as e:      # a timeout or a missing element: a failure, said plainly
                check("the run finished", False, f"{type(e).__name__}: {str(e)[:300]}")
            browser.close()
        if _failures:
            print(f"E2E_RESULT: FAIL ({len(_failures)} failed: {', '.join(_failures)[:400]})")
            return 1
        print(f"E2E_RESULT: PASS (offer, split on, cuts moved, hole refused and fixed, joints, ZIP, job save/load, "
              f"phone layout; screenshots in {SHOTS}; {'; '.join(notes)})")
        return 0
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    sys.exit(main())
