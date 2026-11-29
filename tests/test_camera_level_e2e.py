"""Browser end-to-end test: 📷 Camera + level — photos taken in the page keep the phone's tilt.

Chromium's fake camera stands in for the phone's, and the tilt sensor is played by
deviceorientation events. Checked:
  - the landing page has the button; it opens a camera with a live level: a bullseye for a
    Top view (pointing down), green once within 2°, a horizon for a Side (pointing across);
  - the tilt maths: flat, upright and landscape-upright all put gravity where it belongs;
  - two photos (one down, one across) go in like a multi-photo pick — the first opens, the
    second joins the part — and each carries its tilt (photo_info.py reads the JPEG comment):
    a Top hint 10° off straight down and a Side hint, which the photo list hands the guided
    build;
  - the first photo, with a scale line, squares up from the phone's tilt (no outline, no edges);
  - on a page that is not secure, the button explains how to serve it over https instead.

    .venv/bin/python tests/test_camera_level_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available — unless
CAMSCAN_E2E_REQUIRE=1, as CI sets it.
"""
import os
import sys
import time
import subprocess
import urllib.request
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8228")


def _skip(msg):
    if os.getenv("CAMSCAN_E2E_REQUIRE") == "1":
        print(f"E2E_RESULT: FAIL (required but skipped: {msg})")
        sys.exit(3)
    print(f"E2E_RESULT: SKIP ({msg})")
    sys.exit(0)


try:
    from playwright.sync_api import sync_playwright
except Exception as e:  # pragma: no cover - environment without deps
    _skip(f"missing dependency: {e}")

_CHROMIUM = None
for cand in (os.getenv("PLAYWRIGHT_CHROMIUM"), "/opt/pw-browsers/chromium"):
    if cand and os.path.exists(cand):
        _CHROMIUM = cand
        break

OV = "document.querySelector('.cal-view').__overlay"


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def tilt(pg, beta, gamma=0, n=40):
    """The phone held at (beta, gamma) long enough for the smoothed level to settle."""
    pg.evaluate(f"""(()=>{{for(let i=0;i<{n};i++) window.dispatchEvent(Object.assign(new Event('deviceorientation'),
                    {{alpha:0, beta:{beta}, gamma:{gamma}}}));}})()""")
    pg.wait_for_timeout(120)


def main():
    env = dict(os.environ, PORT=PORT, HOST="127.0.0.1")
    srv = subprocess.Popen([sys.executable, "app.py"], cwd=str(ROOT), env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not _wait_server():
            print("E2E_RESULT: FAIL (server did not start)")
            return 1
        with sync_playwright() as p:
            try:
                launch = {"args": ["--no-proxy-server", "--no-sandbox", "--use-fake-device-for-media-stream",
                                   "--use-fake-ui-for-media-stream"]}
                if _CHROMIUM:
                    launch["executable_path"] = _CHROMIUM
                browser = p.chromium.launch(**launch)
            except Exception as e:
                _skip(f"cannot launch chromium: {e}")
            errors = []
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                                      permissions=["camera"])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibCapture && document.querySelector('.landing-card')", timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.autoTidy','0')")
            pg.reload(wait_until="networkidle")
            pg.wait_for_selector("#cal-landing-camera", timeout=10000)

            # ---- the tilt maths ----------------------------------------------------------
            g = pg.evaluate("[CalibCapture.gravityFrom(0,0,0), CalibCapture.gravityFrom(90,0,0), CalibCapture.gravityFrom(0,-90,90),"
                            " CalibCapture.gravityFrom(0,90,270)]")
            want = [[0, 0, 1], [0, 1, 0], [0, 1, 0], [0, 1, 0]]
            assert all(abs(a - b) < 1e-9 for gv, wv in zip(g, want) for a, b in zip(gv, wv)), f"gravity: {g}"

            # ---- the camera and its level --------------------------------------------------
            pg.click("#cal-landing-camera")
            pg.wait_for_function("(()=>{const v=document.querySelector('#cal-cam video');return v&&v.videoWidth>0;})()", timeout=15000)
            tilt(pg, 1)
            read = pg.inner_text("#cal-cam .cc-read")
            assert "Top view" in read and "✓" in read and pg.evaluate("document.getElementById('cal-cam').classList.contains('ok')"), read
            assert pg.is_visible("#cal-cam .cc-lvl") and not pg.is_visible("#cal-cam .cc-hz"), "bullseye for a Top view"
            tilt(pg, 10)
            read = pg.inner_text("#cal-cam .cc-read")
            assert "10.0° off straight down" in read and "centre the bubble" in read, read
            pg.click("#cal-cam [data-c=shoot]")
            pg.wait_for_function("document.querySelectorAll('#cal-cam .cc-thumbs img').length===1", timeout=8000)
            tilt(pg, 88)
            read = pg.inner_text("#cal-cam .cc-read")
            assert read.startswith("Side view") and pg.is_visible("#cal-cam .cc-hz"), read
            pg.click("#cal-cam [data-c=shoot]")
            pg.wait_for_function("document.querySelectorAll('#cal-cam .cc-thumbs img').length===2", timeout=8000)
            assert pg.inner_text("#cal-cam [data-c=done]").startswith("Done (2)")
            pg.click("#cal-cam [data-c=done]")
            assert not pg.query_selector("#cal-cam"), "the camera closes"

            # ---- the photos go in, with their tilt ------------------------------------------
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img&&"
                                 "v.__overlay.img.naturalWidth>0&&v.__overlay.data;})()", timeout=20000)
            ph = pg.evaluate(f"{OV}.data.photo")
            assert ph and ph["capture"] == "camscan" and ph["role_hint"] == "top" and abs(ph["level_deg"] - 10) < 0.6, f"first photo: {ph}"
            pg.wait_for_function("window.CalibJob.count()===2", timeout=40000)
            hints = pg.evaluate("window.CalibJob.photos().map(p=>p.role_hint)")
            assert sorted(hints) == ["side", "top"], f"photo hints: {hints}"
            taken = pg.evaluate("window.CalibJob.photos().map(p=>p.taken)")
            assert all(taken), f"taken: {taken}"

            # ---- Square up from the phone's tilt ---------------------------------------------
            W = pg.evaluate(f"{OV}.img.naturalWidth")
            pg.evaluate(f"(()=>{{const o={OV};const W=o.img.naturalWidth,H=o.img.naturalHeight;"
                        f"o.setManualScaleFromPixels(W*0.5, 100, [[W*0.25,H*0.5],[W*0.75,H*0.5]]);}})()")
            ok = pg.evaluate(f"{OV}.squareUp('phone')")
            ref = pg.evaluate(f"{OV}._manualRef")
            assert ok and ref and ref["kind"] == "squared" and ref["reference"] == "phone" and abs(ref["tilt_deg"] - 10) < 0.6, \
                f"square up from the phone: {ok} {ref}"
            msg = pg.evaluate("window.__calLastToast && window.__calLastToast.innerText")
            assert "phone's tilt" in (msg or "") and "level table" in msg, msg
            assert W > 0

            # ---- the guided build takes its roles from the phone ------------------------------
            pg.evaluate("window.CalibGuided.start()")
            pg.wait_for_selector("#cal-guided .g-phone", timeout=8000)
            on = pg.inner_text("#cal-guided .g-roles button.on")
            line = pg.inner_text("#cal-guided .g-phone")
            assert on == "Top" and "off straight down" in line and "Top view" in line and "squared up" in line, f"{on} | {line}"
            pg.evaluate("window.CalibGuided.stop()")
            ctx.close()

            # ---- not a secure page: say how to get one ------------------------------------------
            ctx = browser.new_context(viewport={"width": 390, "height": 844})
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.add_init_script("Object.defineProperty(window, 'isSecureContext', {value: false});")
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_selector("#cal-landing-camera", timeout=15000)
            pg.click("#cal-landing-camera")
            pg.wait_for_selector("#cal-cam .cc-msg", timeout=5000)
            txt = pg.inner_text("#cal-cam")
            assert "https" in txt and "Add photo" in txt and not pg.query_selector("#cal-cam video"), txt
            ctx.close()

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (camera + level: bullseye for Top, green when level, horizon for Side; gravity maths; two photos in "
              "like a pick, each with its tilt and a Top/Side hint; squared up from the phone's tilt; guided build takes Top from it; insecure page explained)")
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
