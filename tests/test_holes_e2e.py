"""Browser end-to-end test: typed holes, hole spacing and the hole pattern in Build 3D part.

A traced hole is only a shape; the part needs an M4 countersink, a slot with play, or the
holes of the part it bolts to. This drives the 🔩 Holes section of the Build dialog:

  1. A plate (100 x 50 mm) with four round holes (4.5 mm) is put on a synthetic photo (the
     outline and the holes are injected as annotations, as a trace would leave them) and used
     as the Top. The view keeps the holes' annotation ids.
  2. 🔩 Holes (4): hole 1 set to Countersunk preselects M4 (the nearest size, with the
     difference shown); "Apply to all holes in this view" copies it; hole 2 gets a slot along
     the length with 3 mm travel; a 📏 spacing of "8.06 cm" (calipers) between holes 1 and 2.
  3. The preview request carries hole_specs index-aligned with holes, the pin as indices,
     and features: true; info.features comes back (4 x M4 countersunk); each hole's number is
     drawn on the Top drawing; the spacing shows its before/after from info.pins.
  4. Reordering the annotations, and tracing a hole again (deleted and drawn anew, so it gets
     a new id), keep each hole's settings: they are keyed by annotation id, and a re-traced
     hole is found by its centre.
  3b. ◠ in the Top's row rounds its outside corners (round_mm in the request).
  5. A Hole pattern (a mating plate with two holes, on the same photo) placed on the Top:
     its holes land centred on the Top's outline, and the dx nudge moves them along the length.
  6. The job log has 'holes_set' and 'pin_set'.

    .venv/bin/python tests/test_holes_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available — unless
CAMSCAN_E2E_REQUIRE=1, as CI sets it. Synthetic data only.
"""
import os
import json
import sys
import time
import tempfile
import subprocess
import urllib.request
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8231")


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

OV = "document.querySelector('.cal-view').__overlay"
MM_PER_PX = 0.25                                   # 400 px ruler = 100 mm
PLATE = [[200, 200], [600, 200], [600, 400], [200, 400]]          # 100 x 50 mm
HOLES = [[240, 240], [560, 240], [240, 360], [560, 360]]          # 80 mm / 30 mm apart
HOLE_R = 9                                                          # 4.5 mm
MATE = [[630, 430], [790, 430], [790, 570], [630, 570]]           # the mating part: 40 x 35 mm
MATE_HOLES = [[670, 500], [750, 500]]                              # 20 mm apart
MATE_R = 12                                                         # 6 mm


def _photo():
    img = np.full((600, 800, 3), 195, np.uint8)
    cv2.fillPoly(img, [np.array(PLATE, np.int32)], (55, 55, 60))
    for c in HOLES:
        cv2.circle(img, tuple(c), HOLE_R, (195, 195, 195), -1, lineType=cv2.LINE_AA)
    cv2.fillPoly(img, [np.array(MATE, np.int32)], (90, 90, 95))
    for c in MATE_HOLES:
        cv2.circle(img, tuple(c), MATE_R, (195, 195, 195), -1, lineType=cv2.LINE_AA)
    cv2.line(img, (200, 450), (600, 450), (20, 20, 20), 2)          # the ruler line
    path = os.path.join(tempfile.gettempdir(), "holes-e2e-part.png")
    cv2.imwrite(path, img)
    return path


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _add_outline(pg, pts):
    return pg.evaluate(f"""(()=>{{const o={OV};const s=o.getScale();
        window.CalibAnn.addPolyline(o.ann, {json.dumps(pts)}, s, 'mm', null, true);
        o.requestDraw(); return o.ann.selectedId;}})()""")


def _add_circle(pg, c, r):
    return pg.evaluate(f"""(()=>{{const o={OV};const s=o.getScale();const sel=o.ann.selectedId;
        window.CalibAnn.addCircle(o.ann, {json.dumps(c)}, [{c[0] + r}, {c[1]}], s, 'mm', null);
        const id=o.ann.selectedId; o.ann.selectedId=sel; o.requestDraw(); return id;}})()""")


def _preview(pg, action, need=None):
    """Run `action` (which changes something) and return (request body, response JSON) of the
    preview it sets off: the first whose request body contains `need` (an earlier change's
    preview can still be on its way)."""
    def ok(r):
        if "/api/export/part" not in r.url or r.request.method != "POST":
            return False
        d = (r.request.post_data or "").replace(" ", "")
        return '"preview":true' in d and (need is None or need in d)
    with pg.expect_response(ok, timeout=20000) as resp:
        action()
    return json.loads(resp.value.request.post_data), resp.value.json()


def main():
    # Printer profiles in a temporary file: a profile saved on this machine (data/fit_profiles.json)
    # would otherwise set the bed and the pin fits this test reads.
    env = dict(os.environ, PORT=PORT, HOST="127.0.0.1",
               CAMSCAN_FIT_PROFILES=os.path.join(tempfile.mkdtemp(prefix="camscan-e2e-"), "fit_profiles.json"))
    srv = subprocess.Popen([sys.executable, "app.py"], cwd=str(ROOT), env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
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
            pg = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
            pg.add_init_script("try{localStorage.setItem('camscan.autoTidy','0')}catch(e){}")
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibPart3D && window.CalibHoles && document.querySelector('.landing-card')",
                                 timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.simplemode','0');"
                        "window.CalibJob.clearStored();window.CalibLog&&window.CalibLog.clear()")
            pg.reload(wait_until="networkidle")
            pg.set_input_files("#uploader input[type=file]", _photo())
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&"
                                 "v.__overlay.img&&v.__overlay.img.naturalWidth>0;})()", timeout=20000)
            chooser = '.cal-coach-card[aria-label="Set the scale"]'
            try:
                pg.wait_for_selector(chooser, state="visible", timeout=8000)
                pg.locator(".cal-coach").click(position={"x": 4, "y": 4})
                pg.wait_for_selector(chooser, state="detached", timeout=5000)
            except Exception:
                pass
            pg.evaluate(f"{OV}.setManualScaleFromPixels(400, 100, [[200,450],[600,450]])")

            # 1. The plate and its four holes, used as the Top.
            hole_ids = [_add_circle(pg, c, HOLE_R) for c in HOLES]
            top_id = _add_outline(pg, PLATE)
            pg.evaluate(f"{OV}.ann.selectedId={top_id}")
            pg.evaluate("window.CalibPart3D.assign('top', true)")
            pg.wait_for_function("!!window.CalibJob.part().views.top", timeout=5000)
            top = pg.evaluate("window.CalibJob.part().views.top")
            assert len(top["holes"]) == 4, f"the Top carries {len(top['holes'])} holes"
            assert top.get("hole_ids") == hole_ids, f"hole ids {top.get('hole_ids')} (want {hole_ids})"
            pg.evaluate("(()=>{const p=window.CalibJob.part();p.opts=Object.assign(p.opts||{}, {depth:6});window.CalibJob.savePart();})()")

            # 2. The Holes section.
            body, j = _preview(pg, lambda: pg.evaluate("window.CalibPart3D.open()"))
            assert body.get("features") is True, "features: true not sent"
            assert "hole_specs" not in body["views"]["top"], "hole_specs sent before any hole was typed"
            sec = "#cal-part-holes-top"
            summ = pg.inner_text(f"{sec} summary")
            assert "Holes (4)" in summ and "4 not set" in summ, summ
            # Holes with no type yet: the section opens by itself (it is the fit-first-time step).
            assert pg.eval_on_selector(sec, "d=>d.open"), "the Holes section is closed with 4 holes not set"
            pg.wait_for_function("!!(window.CalibHoles.table())", timeout=8000)
            meas = pg.inner_text(f'{sec} [data-meas="0"]')
            assert "4.4" in meas or "4.5" in meas, f"hole 1 measured {meas!r}"
            pg.select_option(f'{sec} [data-hole="0"] select[data-f="type"]', "countersink")
            pg.wait_for_selector(f'{sec} [data-hole="0"] select[data-f="size"]', timeout=5000)
            size = pg.eval_on_selector(f'{sec} [data-hole="0"] select[data-f="size"]', "e=>e.value")
            label = pg.eval_on_selector(f'{sec} [data-hole="0"] select[data-f="size"]', "e=>e.options[e.selectedIndex].textContent")
            assert size == "M4", f"preselected size {size!r}"
            # Short option text that fits a 390 px card; how the trace compares is a line under it.
            assert label.startswith("M4 · ⌀") and "nearest" not in label, f"size option {label!r}"
            note = pg.inner_text(f'{sec} [data-size-note="0"]')
            assert ("nearest to the traced" in note or "closest to the traced" in note) and "mm" in note, f"size note {note!r} does not show the difference"
            # Where each hole is, in words, and a small numbered map at the top of the section.
            where = pg.inner_text(f'{sec} [data-where="0"]')
            assert "left end" in where and "from the left end" in where, f"hole 1 where: {where!r}"
            pg.wait_for_function(f"document.querySelectorAll('{sec} [data-holes-map] text').length>=4", timeout=5000)
            pg.click(f'{sec} button[data-act="holes-all"]')
            pg.wait_for_function(f"document.querySelectorAll('{sec} select[data-f=\"size\"]').length===4", timeout=5000)
            pg.select_option(f'{sec} [data-hole="1"] select[data-f="slot"]', "u")
            pg.fill(f'{sec} [data-hole="1"] input[data-f="travel"]', "3")
            pg.dispatch_event(f'{sec} [data-hole="1"] input[data-f="travel"]', "change")
            # Out of the server's range: refused in words, the field put back (not a dead preview).
            pg.fill(f'{sec} [data-hole="1"] input[data-f="travel"]', "250")
            pg.dispatch_event(f'{sec} [data-hole="1"] input[data-f="travel"]', "change")
            bad = pg.inner_text(f'{sec} [data-hole-msg="1"]')
            back = pg.eval_on_selector(f'{sec} [data-hole="1"] input[data-f="travel"]', "e=>e.value")
            assert "between 0.1 and 200 mm" in bad and back == "3", f"travel 250: {bad!r}, field {back!r}"
            pg.select_option(f'{sec} [data-pins] select[data-pin-f="a"]', index=0)   # (a value "1" also matches the label "1")
            pg.select_option(f'{sec} [data-pins] select[data-pin-f="b"]', index=1)
            pg.fill(f'{sec} [data-pins] input[data-pin-f="mm"]', "8.06 cm")
            echo = pg.inner_text(f"{sec} [data-pins]")
            assert "= 80.60 mm" in echo and "Distance (mm)" in echo, f"spacing not shown back in mm: {echo!r}"
            pg.select_option(f'{sec} [data-pins] select[data-pin-f="src"]', "calipers")

            # 3. The request and what comes back.
            body, j = _preview(pg, lambda: pg.click(f'{sec} [data-pins] button[data-pin-f="add"]'), need='"pins"')
            tv = body["views"]["top"]
            specs, pins = tv.get("hole_specs"), tv.get("pins")
            assert isinstance(specs, list) and len(specs) == len(tv["holes"]) == 4, f"hole_specs {specs}"
            assert all(s and s["type"] == "countersink" and s["size"] == "M4" for s in specs), f"specs {specs}"
            assert specs[1]["slot"] == {"dir": "u", "travel_mm": 3}, f"slot {specs[1]['slot']}"
            assert all(s["slot"] is None for k, s in enumerate(specs) if k != 1), "slot on the wrong hole"
            assert pins == [{"a": 0, "b": 1, "mm": 80.6, "src": "calipers"}], f"pins {pins}"
            assert j.get("ok"), f"preview refused: {j.get('error')}"
            info = j["info"]
            feats = [f for f in info.get("features", []) if f["role"] == "top" and f["src"] == "view"]
            assert len(feats) == 4 and all(f["type"] == "countersink" and f["size"] == "M4" for f in feats), f"features {feats}"
            assert any(p["a"] == 0 and p["b"] == 1 and abs(p["after_mm"] - 80.6) < 0.05 for p in info.get("pins", [])), info.get("pins")
            pg.wait_for_function("document.querySelectorAll('#cal-part-preview [data-hole-num^=\"top:view:\"]').length===4", timeout=5000)
            nums = pg.evaluate("[...document.querySelectorAll('#cal-part-preview [data-hole-num^=\"top:view:\"] text')].map(t=>t.textContent).sort()")
            assert nums == ["1", "2", "3", "4"], f"hole numbers drawn {nums}"
            pg.wait_for_function(f"(document.querySelector('{sec} [data-pin-after=\"0\"]')||{{}}).textContent&&"
                                 f"document.querySelector('{sec} [data-pin-after=\"0\"]').textContent.indexOf('→ 80.6 mm')>=0", timeout=8000)
            after = pg.inner_text(f'{sec} [data-pin-after="0"]')
            assert after.startswith("photo 80.0 mm → 80.6 mm") and after.endswith("✓"), f"spacing result {after!r}"

            # 3a. A typo in a spacing is asked about before anything moves, and a value that
            # pushes a hole off the part shows ⚠ with the reason, not ✓.
            pg.select_option(f'{sec} [data-pins] select[data-pin-f="a"]', index=0)
            pg.select_option(f'{sec} [data-pins] select[data-pin-f="b"]', index=3)
            photo_txt = pg.inner_text(f'{sec} [data-pin-photo]')
            assert "85.4 mm" in photo_txt, f"photo distance {photo_txt!r}"
            pg.fill(f'{sec} [data-pins] input[data-pin-f="mm"]', "854")
            npins = len(pg.evaluate("window.CalibJob.part().views.top.pins"))
            pg.click(f'{sec} [data-pins] button[data-pin-f="add"]')
            pg.wait_for_selector(f'{sec} [data-pin-typo]', timeout=5000)
            q = pg.inner_text(f'{sec} [data-pin-typo]')
            assert "You typed 854.0 mm; the photo shows 85.4 mm between holes 1 and 4. A typo?" in q, f"typo question {q!r}"
            assert len(pg.evaluate("window.CalibJob.part().views.top.pins")) == npins, "a typo was added before it was answered"
            pg.click(f'{sec} [data-pin-typo] button[data-pin-f="fix"]')
            assert pg.locator(f'{sec} [data-pin-typo]').count() == 0, "Fix it did not clear the question"
            pg.click(f'{sec} [data-pins] button[data-pin-f="add"]')
            pg.wait_for_selector(f'{sec} [data-pin-typo]', timeout=5000)
            body, j = _preview(pg, lambda: pg.click(f'{sec} [data-pin-typo] button[data-pin-f="use"]'), need='"mm":854')
            assert j.get("ok"), f"preview with the 854 mm spacing refused: {j.get('error')}"
            pg.wait_for_function(f"(document.querySelector('{sec} [data-pin-after=\"1\"]')||{{}}).textContent", timeout=8000)
            warn = pg.inner_text(f'{sec} [data-pin-after="1"]')
            assert "⚠" in warn and "✓" not in warn and ("off the part" in warn or "moved" in warn), f"854 mm result {warn!r}"
            print(f"[PASS] a typed spacing 10x the photo is questioned, then shown with ⚠ — {warn}")
            _preview(pg, lambda: pg.click(f'{sec} [data-pin="1"] button[aria-label="Remove this distance"]'))
            assert len(pg.evaluate("window.CalibJob.part().views.top.pins")) == npins, "the 854 mm spacing was not removed"
            assert "countersunk" in pg.inner_text(f'{sec} [data-result="0"]').lower(), pg.inner_text(f'{sec} [data-result="0"]')

            # 3b. Round the Top's outside corners (◠ in its row).
            assert "rubbing" in pg.inner_text("#cal-part-pattern-hint"), "no word on the hole pattern"
            pg.click("#cal-part-corners-top summary")
            pg.fill("#cal-part-round-top", "2")
            body, j = _preview(pg, lambda: pg.dispatch_event("#cal-part-round-top", "change"), need='"round_mm":2')
            assert body["views"]["top"]["round_mm"] == 2 and "fillet_mm" not in body["views"]["top"], body["views"]["top"].get("round_mm")
            assert j.get("ok") and "top" in (j["info"].get("rounded") or {}), f"not rounded: {j.get('error') or j['info'].get('rounded')}"

            # 4a. Reordered annotations: the slot stays on the hole it was given to.
            def slot_hole(tv):
                k = [i for i, s in enumerate(tv["hole_specs"]) if s and s.get("slot")]
                assert len(k) == 1, f"slots on {k}"
                return k[0]

            pg.evaluate(f"(()=>{{const o={OV};const it=o.ann.items;const i=it.findIndex(a=>a.id==={hole_ids[0]});"
                        "it.push(it.splice(i,1)[0]);o.requestDraw();window.CalibPart3D.sync();})()")
            top = pg.evaluate("window.CalibJob.part().views.top")
            assert top["hole_ids"][-1] == hole_ids[0], f"reordered ids {top['hole_ids']}"
            b2 = pg.evaluate("window.CalibPart3D.body(true)")
            k = slot_hole(b2["views"]["top"])
            assert top["hole_ids"][k] == hole_ids[1], f"after reordering the slot is on hole id {top['hole_ids'][k]}"
            assert b2["views"]["top"]["pins"][0] == {"a": top["hole_ids"].index(hole_ids[0]), "b": top["hole_ids"].index(hole_ids[1]),
                                                     "mm": 80.6, "src": "calipers"}, b2["views"]["top"]["pins"]
            # 4b. Hole 2 traced again: deleted and drawn anew (a new id) at the same place.
            pg.evaluate(f"(()=>{{const o={OV};o.ann.items=o.ann.items.filter(a=>a.id!=={hole_ids[1]});o.requestDraw();}})()")
            new_id = _add_circle(pg, HOLES[1], HOLE_R)
            pg.evaluate("window.CalibPart3D.sync()")
            top = pg.evaluate("window.CalibJob.part().views.top")
            assert new_id in top["hole_ids"] and hole_ids[1] not in top["hole_ids"], top["hole_ids"]
            b3 = pg.evaluate("window.CalibPart3D.body(true)")
            k = slot_hole(b3["views"]["top"])
            assert top["hole_ids"][k] == new_id, "the re-traced hole lost its slot"
            assert len(b3["views"]["top"].get("pins") or []) == 1, "the re-traced hole lost its spacing"

            # 5. The hole pattern of the mating part, placed on the Top.
            pg.click("#cal-part-panel button[aria-label='Close']")
            for c in MATE_HOLES:
                _add_circle(pg, c, MATE_R)
            mate_id = _add_outline(pg, MATE)
            pg.evaluate(f"{OV}.ann.selectedId={mate_id}")
            pg.evaluate("window.CalibPart3D.assign('pattern', true)")
            pat = pg.evaluate("window.CalibJob.part().views.pattern")
            assert pat and len(pat["holes"]) == 2 and pat["target"] == "top", f"pattern view {pat and {k: pat.get(k) for k in ('target', 'holes')}}"
            body, j = _preview(pg, lambda: pg.evaluate("window.CalibPart3D.open()"), need='"pattern"')
            vp = body["views"].get("pattern")
            assert vp and vp["target"] == "top" and len(vp["holes"]) == 2 and vp["dx_mm"] == 0, f"pattern request {vp and vp.get('target')}"
            assert j.get("ok"), f"preview with the pattern refused: {j.get('error')}"
            info = j["info"]
            pf = [f for f in info["features"] if f["src"] == "pattern"]
            assert len(pf) == 2 and all(f["role"] == "top" for f in pf), f"pattern features {pf}"
            to = np.asarray(info["feature_outlines"]["top"], float)
            ctr = (to.min(axis=0) + to.max(axis=0)) / 2
            pc = np.mean([[f["u"], f["v"]] for f in pf], axis=0)
            assert np.allclose(pc, ctr, atol=0.6), f"pattern holes centred at {pc} (Top centre {ctr})"
            assert abs(abs(pf[0]["u"] - pf[1]["u"]) - 20.0) < 0.6, f"pattern holes {pf[0]['u']} / {pf[1]['u']} not 20 mm apart"
            assert pg.locator("#cal-part-pattern").count() == 1, "no pattern row"
            assert "pencil rubbing" in pg.inner_text("#cal-part-pattern")
            assert pg.locator("#cal-part-holes-pattern").count() == 1, "no holes section for the pattern"
            pg.wait_for_function("document.querySelectorAll('#cal-part-preview [data-hole-num^=\"top:pattern:\"]').length===2", timeout=5000)
            assert pg.locator("#cal-part-preview [data-pattern-outline]").count() == 1, "pattern outline not drawn"
            pg.fill("#cal-part-pattern-dx", "5")
            body, j = _preview(pg, lambda: pg.dispatch_event("#cal-part-pattern-dx", "change"), need='"dx_mm":5')
            assert body["views"]["pattern"]["dx_mm"] == 5, body["views"]["pattern"].get("dx_mm")
            pf2 = [f for f in j["info"]["features"] if f["src"] == "pattern"]
            pc2 = np.mean([[f["u"], f["v"]] for f in pf2], axis=0)
            assert abs(pc2[0] - pc[0] - 5) < 0.3 and abs(pc2[1] - pc[1]) < 0.3, f"dx 5 moved the pattern {pc} -> {pc2}"
            where = pg.inner_text("#cal-part-pattern-where")
            assert where.startswith("Pattern holes now: P1 ") and "from the left end" in where, f"pattern where {where!r}"
            assert pg.locator("#cal-part-pattern-lineup").is_visible(), "no line-up button though the Top has holes"
            # 5b. Nudge the pattern so P1 lands on one of the Top's countersunk holes: both would be
            # cut, so the pattern's holes section says so and offers to copy the type over.
            vf = [f for f in j["info"]["features"] if f["src"] == "view" and f["role"] == "top"]
            p1 = [f for f in pf2 if f["i"] == 0][0]
            tgt = min(vf, key=lambda f: (f["u"] - p1["u"]) ** 2 + (f["v"] - p1["v"]) ** 2)
            dx, dy = round(5 + tgt["u"] - p1["u"], 2), round(tgt["v"] - p1["v"], 2)
            pg.fill("#cal-part-pattern-dx", str(dx))
            pg.dispatch_event("#cal-part-pattern-dx", "change")
            pg.fill("#cal-part-pattern-dy", str(dy))
            body, j = _preview(pg, lambda: pg.dispatch_event("#cal-part-pattern-dy", "change"), need='"dy_mm"')
            pg.wait_for_function("(document.querySelector('[data-holes-warn=\"pattern\"]')||{}).textContent&&"
                                 "document.querySelector('[data-holes-warn=\"pattern\"]').textContent.indexOf('P1 lands on the Top')>=0",
                                 timeout=8000)
            ov = pg.evaluate("document.querySelector('[data-holes-warn=\"pattern\"]').textContent")
            assert "both are cut" in ov and "countersunk" in ov.lower(), f"overlap warning {ov!r}"
            assert pg.locator('#cal-part-holes-pattern [data-act="pattern-copy-types"]').count() == 1, "no copy-the-type button"
            print(f"[PASS] a pattern hole on a typed Top hole is warned about — {ov.strip()[:120]}")

            # 6. The job log.
            pg.wait_for_timeout(1500)
            kinds = pg.evaluate("window.CalibLog ? window.CalibLog.events().map(e=>e.kind) : []")
            assert "holes_set" in kinds and "pin_set" in kinds, f"log kinds {sorted(set(kinds))}"
            ev = [e for e in pg.evaluate("window.CalibLog.events()") if e["kind"] == "holes_set"][-1]
            assert ev["role"] == "top" and ev["n"] == 4 and ev["types"].get("countersink") == 4, ev

            # 7. A pin hole: Slip / Snug / Press, with what each means and which numbers it uses.
            pg.evaluate("document.getElementById('cal-part-holes-top').open=true")
            pg.select_option(f'{sec} [data-hole="2"] select[data-f="type"]', "pin")
            pg.wait_for_selector(f'{sec} [data-hole="2"] select[data-f="fit"]', timeout=5000)
            fit = pg.eval_on_selector(f'{sec} [data-hole="2"] select[data-f="fit"]', "e=>[e.value,e.disabled,[...e.options].map(o=>o.value)]")
            assert fit[0] == "snug" and not fit[1] and fit[2] == ["slip", "snug", "press"], f"fit select {fit}"
            fnote = pg.inner_text(f'{sec} [data-fit-note="2"]')
            assert "Hole = pin +" in fnote and "mm" in fnote, f"fit note {fnote!r}"
            measured = pg.evaluate("!!(window.CalibFit && window.CalibFit.measured())")
            dflt = pg.locator(f'{sec} [data-fit-default="2"]')
            if measured:
                assert dflt.count() == 0, "says Default fits though the printer was measured"
            else:
                assert dflt.count() == 1 and "built-in Default fits" in dflt.inner_text(), "no word that the Default's fits are used"
                assert pg.locator(f'{sec} [data-fit-default="2"] button[data-act="fit-setup"]').count() == 1, "no link to Printer fit"
            assert pg.locator(f'{sec} [data-hole="2"] select[data-f="from"]').count() == 0, "a pin hole asks which face it starts on"
            body, j = _preview(pg, lambda: pg.select_option(f'{sec} [data-hole="2"] select[data-f="fit"]', "press"), need='"press"')
            spec = body["views"]["top"]["hole_specs"][2]
            assert spec["type"] == "pin" and spec["fit"] == "press", f"pin spec {spec}"
            assert all("fit" not in (s or {}) for k, s in enumerate(body["views"]["top"]["hole_specs"]) if k != 2), "fit sent on a non-pin hole"
            fp = body.get("fit_profile") or {}
            assert all(k in fp for k in ("slip_mm", "snug_mm", "press_mm", "bed_chamfer_mm")), f"fit_profile {fp}"
            assert j.get("ok"), f"pin preview refused: {j.get('error')}"
            pfeat = [f for f in j["info"]["features"] if f["src"] == "view" and f["role"] == "top" and f["type"] == "pin"]
            assert len(pfeat) == 1 and pfeat[0]["fit"] == "press" and "pin, press fit" in pfeat[0]["label"], f"pin feature {pfeat}"
            print(f"[PASS] a pin hole with a press fit reaches the server — {pfeat[0]['label']}, cut ⌀ {pfeat[0]['d_cut']}")

            if os.getenv("CAMSCAN_E2E_SHOT"):          # a picture of the dialog, to look at by eye
                pg.evaluate("document.querySelectorAll('#cal-part-card details').forEach(d=>d.open=true)")
                pg.evaluate("document.getElementById('cal-part-panel').scrollTop=0")
                pg.screenshot(path=os.getenv("CAMSCAN_E2E_SHOT"))
            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (typed holes: M4 countersink preselected, applied to all, slot on hole 2, a spacing "
              "from '8.06 cm'; hole_specs/pins index-aligned; features back, numbers drawn, spacing photo 80.0 → 80.6 ✓; "
              "a 10x typo questioned then ⚠; a pattern hole on a Top hole warned; a press-fit pin hole; "
              "settings survive reordering and a re-traced hole; the hole pattern lands centred on the Top and dx moves it; "
              "holes_set/pin_set logged)")
        return 0
    except AssertionError as e:
        print(f"E2E_RESULT: FAIL ({e})")
        return 1
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    sys.exit(main())
