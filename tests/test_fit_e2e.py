"""Browser end-to-end test: 🎯 Printer fit and the fit check in Build 3D part.

Fit is where the time goes on a custom part, and the hole pattern on a part the shop never
sees (the customer's steel step) is the hardest fit. This drives calib.fit.js against the
real server, with the profiles in a temporary file (CAMSCAN_FIT_PROFILES):

  1. The profiles load (the built-in Default: hole compensation 0.2 mm) and CalibFit.active()
     returns it. ⚙️ Settings has 🎯 Printer fit…, which opens the panel.
  2. A new profile is made, edited and saved as the one in use: the server's file has it.
  3. Enter results: a pin in the hole with 2 notches, the 100 mm bar measured 99.4 mm and
     the 10 mm height 9.95 mm -> hole compensation 0.2 mm, shrink 0.60 % and 0.50 %; the
     pure CalibFit.results() refuses readings that make no sense. Saved, the file has them.
  4. Download test coupon gives a binary STL.
  5. Build 3D part, with a 100 x 50 mm Top carrying four holes and an End with none: the
     preview body carries fit_profile from the active profile; the bed row says the
     profile's bed; the fit check picks the Top (most holes) and A4 paper even for en-US (Letter only when chosen).
  6. 📄 1:1 hole template downloads a PDF (and mirrored, a -mirrored file); 🖨 Hole plate
     an STL; the End (no holes) shows the server's 422 reason in place.
  7. The job log has 'fitcheck' events, for the files and for the refusal.

    .venv/bin/python tests/test_fit_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available — unless
CAMSCAN_E2E_REQUIRE=1, as CI sets it. Synthetic data only.
"""
import json
import math
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8232")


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

MM_PER_PX = 0.25
SET_VIEWS = """(v)=>{const p=window.CalibJob.part(); p.views={}; p.opts={};
  Object.assign(p.views, v); window.CalibJob.savePart(); return Object.keys(p.views).length;}"""


def _ring(cx, cy, r, n=32):
    return [[cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)] for k in range(n)]


def _rect_view(w_mm, h_mm, source, holes=None):
    w, h = w_mm / MM_PER_PX, h_mm / MM_PER_PX
    v = {"points": [[100, 100], [100 + w, 100], [100 + w, 100 + h], [100, 100 + h]],
         "mm_per_px": MM_PER_PX, "image_height": 600, "size_mm": [w_mm, h_mm],
         "source": source, "ann_id": None, "rot": 0, "flip_h": False, "flip_v": False}
    if holes:
        v["holes"] = holes
    return v


# A 100 x 50 mm plate with four 4.5 mm holes, 10 mm in from each corner.
TOP_HOLES = [_ring(100 + x / MM_PER_PX, 100 + y / MM_PER_PX, 2.25 / MM_PER_PX)
             for x, y in ((10, 10), (90, 10), (10, 40), (90, 40))]


def _photo():
    img = np.full((600, 800, 3), 190, np.uint8)
    cv2.rectangle(img, (250, 200), (550, 400), (70, 70, 70), -1)
    path = os.path.join(tempfile.gettempdir(), "fit-e2e.png")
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


def _stl_ok(data):
    """A binary STL: 80-byte header, a triangle count, 50 bytes per triangle."""
    if len(data) < 84:
        return False
    n = struct.unpack("<I", data[80:84])[0]
    return n > 0 and len(data) == 84 + 50 * n


def _download(pg, click):
    with pg.expect_download(timeout=30000) as d:
        click()
    dl = d.value
    path = dl.path()
    with open(path, "rb") as f:
        return dl.suggested_filename, f.read()


def main():
    tmp = tempfile.mkdtemp(prefix="camscan-fit-e2e-")
    prof_path = os.path.join(tmp, "fit_profiles.json")
    env = dict(os.environ, PORT=PORT, HOST="127.0.0.1", CAMSCAN_FIT_PROFILES=prof_path)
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
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="en-US", accept_downloads=True)
            pg = ctx.new_page()
            pg.add_init_script("try{localStorage.setItem('camscan.autoTidy','0')}catch(e){}")
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibPart3D && window.CalibFit && document.querySelector('.landing-card')",
                                 timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.simplemode','0');"
                        "localStorage.removeItem('camscan.fitPaper');"
                        "window.CalibJob.clearStored();window.CalibLog&&window.CalibLog.clear()")
            pg.reload(wait_until="networkidle")

            # 1. The profiles load: the built-in Default.
            pg.wait_for_function("!!window.CalibFit.active()", timeout=10000)
            a = pg.evaluate("window.CalibFit.active()")
            assert a["name"] == "Default" and a["hole_comp_mm"] == 0.2 and a["bed_mm"] == [256, 256, 256], a
            assert not os.path.exists(prof_path), "the profiles file was written before anything was saved"
            assert pg.evaluate("window.CalibFit.defaultPaper('en-US')") == "letter"
            assert pg.evaluate("window.CalibFit.defaultPaper('en-GB')") == "a4"
            assert pg.evaluate("window.CalibFit.defaultPaper('de-DE')") == "a4"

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

            #    ⚙️ Settings -> 🎯 Printer fit…
            pg.evaluate("document.querySelector('.cal-sheet details').open = true")
            pg.wait_for_selector("#cal-set-fit", state="visible", timeout=5000)
            pg.click("#cal-set-fit")
            pg.wait_for_selector("#cal-fit", state="visible", timeout=5000)
            assert pg.eval_on_selector("#cal-fit-profile", "e=>e.value") == "Default"
            assert pg.input_value("#cal-fit-hole_comp_mm") == "0.2"
            # The first-layer chamfer: the Default's 0.4 mm, with its one-line hint in sight.
            assert pg.input_value("#cal-fit-bed_chamfer_mm") == "0.4", pg.input_value("#cal-fit-bed_chamfer_mm")
            chw = pg.evaluate("document.getElementById('cal-fit-bed_chamfer_mm').closest('label').innerText")
            assert "First-layer chamfer" in chw and "0 = off" in chw and "mm" in chw, chw
            print(f"[PASS] Printer fit has the first-layer chamfer field — {' '.join(chw.split())}")
            how = pg.inner_text("#cal-fit-how")
            assert "notch" in how and "100 mm bar" in how, how

            # 2. A new profile, edited and saved as the one in use.
            pg.select_option("#cal-fit-profile", "__new__")
            pg.wait_for_selector("#cal-fit-name", state="visible", timeout=3000)
            pg.fill("#cal-fit-name", "P1S ASA")
            pg.fill("#cal-fit-printer", "Test printer")
            pg.fill("#cal-fit-material", "ASA")
            pg.fill("#cal-fit-hole_comp_mm", "0.3")
            pg.fill("#cal-fit-slip_mm", "0.5")
            pg.fill("#cal-fit-bed_chamfer_mm", "0.3")
            pg.fill("#cal-fit-bed-x", "300")
            pg.fill("#cal-fit-bed-y", "250")
            pg.fill("#cal-fit-bed-z", "300")
            assert pg.is_checked("#cal-fit-active")
            #    Out of range: refused in place, nothing saved.
            pg.fill("#cal-fit-shrink_xy_pct", "7")
            pg.click("#cal-fit-save")
            pg.wait_for_function("document.getElementById('cal-fit-msg').innerText.includes('Shrink across')", timeout=3000)
            assert not os.path.exists(prof_path), "an out-of-range profile was saved"
            pg.fill("#cal-fit-shrink_xy_pct", "0")
            pg.click("#cal-fit-save")
            pg.wait_for_function("document.getElementById('cal-fit-msg').innerText.includes('Saved')", timeout=5000)
            st = json.load(open(prof_path))
            assert st["active"] == "P1S ASA", st
            pp = st["profiles"]["P1S ASA"]
            assert pp["hole_comp_mm"] == 0.3 and pp["slip_mm"] == 0.5 and pp["bed_mm"] == [300, 250, 300], pp
            assert pp["bed_chamfer_mm"] == 0.3, pp
            assert pp["printer"] == "Test printer" and pp["material"] == "ASA", pp
            assert pg.evaluate("window.CalibFit.active().name") == "P1S ASA"
            assert pg.eval_on_selector("#cal-fit-profile", "e=>e.value") == "P1S ASA"

            # 3. Enter results.
            res = pg.evaluate("window.CalibFit.results({pin: '2', bar: '99.4', z: '9,95', slip: 4, snug: 2, press: 1})")
            assert res["errors"] == [], res
            v = res["values"]
            assert v == {"hole_comp_mm": 0.2, "slip_mm": 0.4, "snug_mm": 0.2, "press_mm": 0.1,
                         "shrink_xy_pct": 0.6, "shrink_z_pct": 0.5}, v
            bad = pg.evaluate("window.CalibFit.results({pin: '2.5', bar: '80', z: 'x'})")
            assert len(bad["errors"]) == 3 and bad["values"] == {}, bad
            far = pg.evaluate("window.CalibFit.results({bar: '96.5'})")      # 3.63 %: past what the builder takes
            assert far["errors"] and "Measure it again" in far["errors"][0], far
            odd = pg.evaluate("window.CalibFit.results({slip: 1, snug: 3, press: 0})")
            assert any("slip ≥ snug" in x for x in odd["lines"]), odd
            pg.fill("#cal-fit-r-pin", "2")
            pg.fill("#cal-fit-r-bar", "99.4")
            pg.fill("#cal-fit-r-z", "9.95")
            pg.click("#cal-fit-r-apply")
            out = pg.inner_text("#cal-fit-r-out")
            assert "0.60 %" in out and "0.2 mm" in out, out
            # Save sits right under the results (on a phone the form's Save is ~700 px above).
            assert pg.locator("#cal-fit-r-save").is_visible(), "no Save under the results"
            assert "P1S ASA" in pg.inner_text("#cal-fit-r-save"), pg.inner_text("#cal-fit-r-save")
            assert pg.input_value("#cal-fit-hole_comp_mm") == "0.2"
            assert pg.input_value("#cal-fit-shrink_xy_pct") == "0.6"
            assert pg.input_value("#cal-fit-shrink_z_pct") == "0.5"
            pg.click("#cal-fit-r-save")
            pg.wait_for_function("window.CalibFit.active().shrink_xy_pct === 0.6", timeout=5000)
            pp = json.load(open(prof_path))["profiles"]["P1S ASA"]
            assert pp["hole_comp_mm"] == 0.2 and pp["shrink_xy_pct"] == 0.6 and pp["shrink_z_pct"] == 0.5, pp

            # 4. The test coupon.
            name, data = _download(pg, lambda: pg.click("#cal-fit-coupon"))
            assert name == "fit-coupon.stl", name
            assert _stl_ok(data), f"the coupon is not a binary STL ({len(data)} bytes)"
            pg.wait_for_function("document.getElementById('cal-fit-coupon-msg').innerText.includes('fit-coupon.stl')", timeout=5000)
            pg.fill("#cal-fit-pin", "20")
            pg.click("#cal-fit-coupon")
            pg.wait_for_function("document.getElementById('cal-fit-coupon-msg').innerText.includes('3 to 12')", timeout=3000)
            pg.click("#cal-fit-close")
            pg.wait_for_selector("#cal-fit", state="detached", timeout=3000)

            # 5. Build 3D part: the body carries the profile; the fit check is set up.
            pg.evaluate(SET_VIEWS, {"top": _rect_view(100, 50, "photo-top", TOP_HOLES),
                                    "end": _rect_view(50, 6, "photo-end")})
            with pg.expect_response(lambda r: "/api/export/part" in r.url and r.request.method == "POST",
                                    timeout=30000) as first:
                pg.evaluate("window.CalibPart3D.open()")
            body = json.loads(first.value.request.post_data)
            # All the profile's fit numbers: the pin fits and the chamfer too (the server falls
            # back to the Default's fits and no chamfer for keys it is not sent).
            assert body.get("fit_profile") == {"hole_comp_mm": 0.2, "shrink_xy_pct": 0.6, "shrink_z_pct": 0.5,
                                               "slip_mm": 0.5, "snug_mm": 0.2, "press_mm": 0.0, "bed_chamfer_mm": 0.3}, \
                body.get("fit_profile")
            assert "bed_chamfer_mm" not in body, "a top-level chamfer override sent with the switch on"
            assert first.value.status == 200 and first.value.json().get("ok"), first.value.text()[:300]
            assert first.value.json()["info"].get("shrink"), "the build did not report the shrink"
            bed = pg.inner_text("#cal-part-bed-profile")
            assert "300 × 250 mm" in bed and "P1S ASA" in bed, bed
            assert pg.query_selector("#cal-part-bed-x") is None, "bed fields shown with a profile's bed"
            assert pg.query_selector("#cal-part-fit-open"), "no Printer fit link in the Build panel"
            #    The chamfer: one line with an off switch; off sends bed_chamfer_mm 0 for this part only.
            cht = pg.inner_text("#cal-part-chamfer")
            assert "First-layer chamfer 0.3 mm" in cht and pg.is_checked("#cal-part-chamfer-on"), cht
            with pg.expect_request(lambda r: "/api/export/part" in r.url and r.method == "POST"
                                   and '"bed_chamfer_mm":0,' in (r.post_data or "").replace(" ", ""), timeout=15000) as off:
                pg.uncheck("#cal-part-chamfer-on")
            ob = json.loads(off.value.post_data)
            assert ob["bed_chamfer_mm"] == 0 and ob["fit_profile"]["bed_chamfer_mm"] == 0.3, ob.get("bed_chamfer_mm")
            assert "off for this part" in pg.inner_text("#cal-part-chamfer")
            assert pg.evaluate("window.CalibJob.part().opts.no_chamfer") is True
            with pg.expect_request(lambda r: "/api/export/part" in r.url and r.method == "POST", timeout=15000) as on:
                pg.check("#cal-part-chamfer-on")
            assert "bed_chamfer_mm" not in json.loads(on.value.post_data), "the switch back on still sends 0"
            print(f"[PASS] the Build dialog's chamfer line switches it off per part — {cht}")
            pg.wait_for_selector("#cal-fit-check", timeout=5000)
            assert pg.eval_on_selector("#cal-fit-check", "e=>e.open"), "the fit check is closed with holes to check"
            assert pg.input_value("#cal-fit-check-view") == "top", pg.input_value("#cal-fit-check-view")
            assert pg.input_value("#cal-fit-check-paper") == "a4", "the paper did not default to A4 (Letter only when chosen)"
            help_ = pg.inner_text("#cal-fit-check-help")
            assert "100%" in help_ and "customer" in help_, help_

            # 6. The files, and a refusal.
            with pg.expect_request(lambda r: "/api/fitcheck" in r.url, timeout=30000) as rq:
                name, data = _download(pg, lambda: pg.click("#cal-fit-check-pdf"))
            fb = json.loads(rq.value.post_data)
            fcb = {k: v for k, v in fb["fitcheck"].items() if k not in ("title", "job")}
            assert fcb == {"view": "top", "kind": "pdf", "paper": "a4", "mirror": False}, fb["fitcheck"]
            assert fb["fitcheck"].get("title"), "the fit check sends no part name for the sheet's header"
            assert fb.get("fit_profile") and fb["views"]["top"].get("holes"), "the fit check body is not the build's"
            assert name == "hole-check-top.pdf" and data[:5] == b"%PDF-", (name, data[:8])
            pg.wait_for_function("document.getElementById('cal-fit-check-status').innerText.includes('Saved')", timeout=5000)
            s = pg.inner_text("#cal-fit-check-status")
            assert "4 holes" in s and "100%" in s, s
            pg.check("#cal-fit-check-mirror")
            pg.select_option("#cal-fit-check-paper", "a4")
            name, data = _download(pg, lambda: pg.click("#cal-fit-check-pdf"))
            assert name == "hole-check-top-mirrored.pdf" and data[:5] == b"%PDF-", name
            assert pg.evaluate("localStorage.getItem('camscan.fitPaper')") == "a4"
            # The plate: numbered by default, mirrored with the PDF's switch, numbers off on request.
            assert pg.is_checked("#cal-fit-check-numbers"), "plate numbers are off by default"
            with pg.expect_request(lambda r: "/api/fitcheck" in r.url, timeout=30000) as rq:
                name, data = _download(pg, lambda: pg.click("#cal-fit-check-plate"))
            fc = json.loads(rq.value.post_data)["fitcheck"]
            assert fc["mirror"] is True and fc["numbers"] is True and fc["kind"] == "plate", fc
            assert name == "hole-check-top-mirrored.stl" and _stl_ok(data), (name, len(data))
            pg.wait_for_function("document.getElementById('cal-fit-check-status').innerText.includes('numbered')", timeout=5000)
            pg.uncheck("#cal-fit-check-mirror")
            pg.uncheck("#cal-fit-check-numbers")
            with pg.expect_request(lambda r: "/api/fitcheck" in r.url, timeout=30000) as rq:
                name, data = _download(pg, lambda: pg.click("#cal-fit-check-plate"))
            fc = json.loads(rq.value.post_data)["fitcheck"]
            assert fc["mirror"] is False and fc["numbers"] is False, fc
            assert name == "hole-check-top.stl" and _stl_ok(data), (name, len(data))
            print("[PASS] hole plate options reach /api/fitcheck — numbers on by default, Mirror names the file -mirrored")
            name, data = _download(pg, lambda: pg.click("#cal-fit-check-svg"))
            assert name == "hole-check-top.svg" and b"<svg" in data[:400], name
            # A view with no holes is not offered ('Side — 0 holes' was); the server's refusal
            # still stands behind it, so the option is put back by hand to check that.
            offered = pg.evaluate("[...document.querySelectorAll('#cal-fit-check-view option')].map(o=>o.value)")
            assert "end" not in offered and "top" in offered, f"view picker offers {offered}"
            print(f"[PASS] the hole check's view picker leaves out views with no holes — offered {offered}")
            pg.evaluate("(()=>{const s=document.getElementById('cal-fit-check-view');const o=document.createElement('option');"
                        "o.value='end';o.textContent='End';s.appendChild(o);})()")
            pg.select_option("#cal-fit-check-view", "end")
            with pg.expect_response(lambda r: "/api/fitcheck" in r.url, timeout=30000) as rr:
                pg.click("#cal-fit-check-pdf")
            assert rr.value.status == 422, rr.value.status
            pg.wait_for_function("document.getElementById('cal-fit-check-status').innerText.includes('no holes')", timeout=5000)
            s = pg.inner_text("#cal-fit-check-status")
            assert "End view has no holes" in s, s
            assert not pg.is_disabled("#cal-fit-check-pdf"), "buttons stay off after a refusal"

            # 7. The job log.
            pg.evaluate("window.CalibLog && window.CalibLog.flush && window.CalibLog.flush()")
            evs = pg.evaluate("window.CalibLog.events().filter(e=>e.kind==='fitcheck')")
            oks = [e for e in evs if e.get("ok")]
            refused = [e for e in evs if not e.get("ok")]
            assert len(oks) == 5 and {e["kind"] for e in evs} == {"fitcheck"}, evs
            assert any(e.get("view") == "top" and e.get("holes") == 4 and e.get("file") == "pdf" for e in oks), oks
            assert {e.get("file") for e in oks} == {"pdf", "plate", "svg"}, oks
            assert refused and refused[-1].get("status") == 422 and refused[-1].get("view") == "end", refused
            kinds = pg.evaluate("window.CalibLog.events().map(e=>e.kind)")
            assert "fit_profile_saved" in kinds and "fit_coupon" in kinds, kinds

            #    Choosing the built-in Default again (never saved) gives the bed back to the fields.
            pg.evaluate("window.CalibFit.save('P1S ASA', null, false)")
            pg.wait_for_function("window.CalibFit.activeName()==='Default' && "
                                 "(document.getElementById('cal-part-bed-profile')||{}).textContent.indexOf('256 × 256')>=0",
                                 timeout=5000)
            assert pg.query_selector("#cal-part-bed-x") is None, "bed size editable in two places"

            #    Results worked out on the unnamed Default: Save offers a name first, so an ASA
            #    job's shrink does not silently land in the profile a PETG job will use.
            pg.evaluate("window.CalibFit.open('coupon')")
            pg.wait_for_selector("#cal-fit", state="visible", timeout=5000)
            assert pg.eval_on_selector("#cal-fit-profile", "e=>e.value") == "Default"
            pg.fill("#cal-fit-r-bar", "99.5")
            pg.click("#cal-fit-r-apply")
            pg.wait_for_selector("#cal-fit-r-name", state="visible", timeout=3000)
            assert "e.g. P1S ASA" in pg.evaluate("document.getElementById('cal-fit-r-name').closest('label').innerText"), "no name example"
            assert pg.locator("#cal-fit-r-savedef").count() == 1 and pg.locator("#cal-fit-r-savenew").count() == 1
            pg.fill("#cal-fit-r-name", "Mk4 PETG")
            pg.click("#cal-fit-r-savenew")
            pg.wait_for_function("window.CalibFit.activeName()==='Mk4 PETG'", timeout=5000)
            st = json.load(open(prof_path))
            assert "Mk4 PETG" in st["profiles"] and st["profiles"]["Mk4 PETG"]["shrink_xy_pct"] == 0.5, st["profiles"].keys()
            assert "Default" not in st["profiles"] or st["profiles"]["Default"].get("shrink_xy_pct") != 0.5, "Default overwritten"
            print("[PASS] results on the Default are saved under a new name, not over Default")
            pg.click("#cal-fit-close")

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS")
        return 0
    except AssertionError as e:
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        print(f"E2E_RESULT: FAIL (line {where.lineno}: {e})")
        return 1
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:
            srv.kill()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
