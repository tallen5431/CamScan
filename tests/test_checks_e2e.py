"""Browser end-to-end test: checks against the real thing, the phone check, camera extras.

  - ✓ Real size: a length selected on a scaled photo is checked against what calipers say —
    the button shows only for a length or hole with a scale; the answer (in any unit) is kept
    on it, said with its error and whether it is inside the ±, and logged with how the
    scale was set; a hole works the same; Quick measure's rows carry the ✓ and the result;
    the built part's size against the real part's is logged axis by axis.
  - 📱 Phone check (fake camera, the tilt sensor played by deviceorientation events): it
    reads the camera, runs the level test flat both ways round — measuring the sensor's
    offset apart from the table's slope, and keeping it — upright and sideways (rotation
    locked: fine), and saves one event to the log. The camera's level then reads true with
    the offset taken off.
  - ⏱ Auto: the camera takes the photo itself once the level holds, once, and again after
    the phone moves off level and back. A full-resolution still, where taken, comes back the
    right way up.

    .venv/bin/python tests/test_checks_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available — unless
CAMSCAN_E2E_REQUIRE=1, as CI sets it.
"""
import os
import sys
import time
import tempfile
import subprocess
import urllib.request
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8229")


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


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _photo():
    img = np.full((600, 800, 3), 190, np.uint8)
    cv2.rectangle(img, (200, 200), (600, 400), (60, 60, 60), -1)
    path = os.path.join(tempfile.mkdtemp(prefix="checks-e2e-"), "part.jpg")
    cv2.imwrite(path, img)
    return path


def events(pg, kind):
    return pg.evaluate(f"window.CalibLog.events().filter(e=>e.kind==='{kind}')")


def hold(pg, beta, gamma, ms):
    """The phone held at (beta, gamma) for `ms`, as a stream of sensor readings."""
    pg.evaluate(f"""(()=>{{const t0=Date.now();const id=setInterval(()=>{{
        window.dispatchEvent(Object.assign(new Event('deviceorientation'),{{alpha:0,beta:{beta},gamma:{gamma}}}));
        if(Date.now()-t0>{ms}) clearInterval(id);}},25);}})()""")
    pg.wait_for_timeout(ms + 100)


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
            answers = []
            ctx = browser.new_context(viewport={"width": 1100, "height": 850}, permissions=["camera"])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.on("dialog", lambda d: d.accept(answers.pop(0) if answers else None))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibCheck && window.CalibLog", timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.autoTidy','0');"
                        "localStorage.removeItem('camscan.levelZero');window.CalibLog.clear()")
            pg.reload(wait_until="networkidle")

            # ---- ✓ Real size -----------------------------------------------------------
            pg.set_input_files("#uploader input[type=file]", _photo())
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img&&"
                                 "v.__overlay.img.naturalWidth===800;})()", timeout=20000)
            pg.evaluate("(()=>{const s=document.querySelector('#cal-scale-panel .cal-scale-close, #cal-scale-panel [data-close]');if(s)s.click();})()")
            pg.evaluate(f"(()=>{{const o={OV};window.CalibAnn.addSegment(o.ann,[200,500],[600,500],null,'mm',null);o.requestDraw();}})()")
            pg.wait_for_timeout(300)
            assert not pg.is_visible("#cal-ctx-truth"), "no ✓ Real size without a scale"
            pg.evaluate(f"(()=>{{const o={OV};o.setManualScaleFromPixels(400, 100, [[200,300],[600,300]]);"
                        f"o.ann.selectedId=o.ann.items[o.ann.items.length-1].id;o.requestDraw();}})()")
            pg.wait_for_selector("#cal-ctx-truth", state="visible", timeout=5000)
            answers.append("4.06 in")                                   # 103.12 mm; the photo reads 100
            pg.click("#cal-ctx-truth")
            pg.wait_for_timeout(400)
            t = events(pg, "truth")
            assert len(t) == 1 and abs(t[0]["true_mm"] - 103.12) < 0.01 and abs(t[0]["measured_mm"] - 100) < 0.01 \
                and abs(t[0]["err_pct"] - (-3.03)) < 0.02 and t[0]["scale"] == "line" and t[0]["within"] is False, f"truth event: {t}"
            kept = pg.evaluate(f"{OV}.ann.items.find(a=>a.type==='segment').truth_mm")
            msg = pg.evaluate("window.__calLastToast && window.__calLastToast.innerText") or ""
            assert abs(kept - 103.12) < 0.01 and "outside the ±" in msg and "−3.0%" in msg, f"{kept} | {msg}"
            # A hole, three taps round its rim.
            pg.evaluate(f"(()=>{{const o={OV};window.CalibAnn.addCircle3pt(o.ann,[[300,300],[340,260],[380,300]],o.getScale(),'mm',null);o.requestDraw();}})()")
            answers.append("20")
            pg.evaluate("window.CalibCheck.realSize()")
            t = events(pg, "truth")
            assert len(t) == 2 and t[1]["what"] == "diameter" and t[1]["pts"] == 3 and abs(t[1]["measured_mm"] - 20) < 0.05, f"hole: {t[-1]}"
            # Quick measure: the ✓ on each row, and the result under it.
            pg.evaluate("window.CalibQuick.enter()")
            pg.wait_for_selector("#cal-quick [data-q=truth]", timeout=5000)
            rows = pg.inner_text("#cal-quick")
            assert "✓ real 103.1 mm" in rows and "−3.1" in rows, rows
            pg.evaluate("window.CalibQuick.exit()")
            # The built part against the real one.
            pg.evaluate("window.CalibPart3D.lastInfo = () => ({ size_mm: [200, 80, 40], kind: 'solid' })")
            answers.append("201 x 80 x -")
            ret = pg.evaluate("window.CalibCheck.part()")
            tp = events(pg, "truth_part")
            assert tp, f"part check returned {ret}; toast: {pg.evaluate('window.__calLastToast && window.__calLastToast.innerText')}"
            assert tp and tp[0]["real_mm"] == [201, 80, None] and tp[0]["err_pct"][0] == -0.5 and tp[0]["err_pct"][1] == 0 \
                and tp[0]["err_pct"][2] is None, f"part: {tp}"
            parse = pg.evaluate("['52,4','2in','5.2 cm','x','-3'].map(t=>window.CalibCheck._parseLen(t, window.CalibUnits.get('mm')))")
            assert parse == [52.4, 50.8, 52, None, None], parse
            ctx.close()

            # ---- 📱 Phone check -------------------------------------------------------------
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, permissions=["camera"])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibCheck && window.CalibLog", timeout=15000)
            pg.evaluate("localStorage.removeItem('camscan.levelZero');window.CalibLog.clear()")
            pg.wait_for_selector("#cal-landing-phonecheck", timeout=10000)
            pg.click("#cal-landing-phonecheck")
            pg.click("#cal-phonecheck [data-p=start]")
            pg.wait_for_function("document.querySelector('#cal-phonecheck .pc-env').innerText.includes('✓ ') && "
                                 "/Camera\\s*✓/.test(document.querySelector('#cal-phonecheck .pc-env').innerText)", timeout=15000)
            bias, slope = (0.4, -0.3), (0.6, 0.2)
            for beta, gamma in ((bias[0] + slope[0], bias[1] + slope[1]), (bias[0] - slope[0], bias[1] - slope[1]),
                                (90 + bias[0], bias[1]), (bias[0], -90 + bias[1])):
                pg.evaluate("setTimeout(()=>document.querySelector('#cal-phonecheck [data-p=rec]').click(), 50)")
                hold(pg, beta, gamma, 1500)
            txt = pg.inner_text("#cal-phonecheck")
            assert "Sensor offset 0.50°" in txt and "kept" in txt and "table slopes 0.63°" in txt, txt
            assert "reads upright" in txt and "rotation lock" in txt and "Done" in txt, txt
            pg.click("#cal-phonecheck [data-p=save]")
            pc = events(pg, "phone_check")
            assert pc and abs(pc[0]["zero"]["beta"] - 0.4) < 0.01 and abs(pc[0]["zero"]["gamma"] + 0.3) < 0.01 \
                and pc[0]["camera"]["state"] == "ok" and pc[0]["steps"]["upright"]["g"][1] > 0.99, f"phone_check: {pc}"
            z = pg.evaluate("JSON.parse(localStorage.getItem('camscan.levelZero'))")
            assert abs(z["beta"] - 0.4) < 0.01, z

            # ---- the camera: the offset taken off, ⏱ Auto ----------------------------------------
            pg.click("#cal-landing-camera")
            pg.wait_for_function("(()=>{const v=document.querySelector('#cal-cam video');return v&&v.videoWidth>0;})()", timeout=15000)
            hold(pg, bias[0], bias[1], 300)
            read = pg.inner_text("#cal-cam .cc-read")
            assert "0.0° off straight down" in read, f"with the offset taken off: {read}"
            pg.click("#cal-cam [data-c=auto]")
            hold(pg, bias[0], bias[1], 1600)
            pg.wait_for_function("document.querySelectorAll('#cal-cam .cc-thumbs img').length===1", timeout=8000)
            hold(pg, bias[0], bias[1], 900)
            assert pg.evaluate("document.querySelectorAll('#cal-cam .cc-thumbs img').length") == 1, "only once while it stays level"
            assert "taken" in pg.inner_text("#cal-cam .cc-read")
            hold(pg, 20, 0, 300)                                         # off level, and back
            hold(pg, bias[0], bias[1], 1600)
            pg.wait_for_function("document.querySelectorAll('#cal-cam .cc-thumbs img').length===2", timeout=8000)
            shots = [e for e in events(pg, "camera") if e.get("step") == "shot"]
            assert len(shots) == 2 and all(s["auto"] for s in shots), shots
            assert all(s["src"] == "video" or s.get("rot") == 0 for s in shots), f"a still came back turned: {shots}"
            assert pg.evaluate("localStorage.getItem('camscan.autoShutter')") == "1"
            srcs = [(s["src"], s["w"], s["h"], s.get("why")) for s in shots]
            pg.evaluate("window.CalibCapture.close()")
            ctx.close()

            # ---- a full-resolution still that comes back turned is turned back -----------------
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, permissions=["camera"])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            # The browser's still: 1.5x the video, stored a quarter turn clockwise (as a sensor might).
            pg.add_init_script("""window.ImageCapture = class { constructor(t){ this.t = t; }
                takePhoto(){ const v = document.querySelector('#cal-cam video'), W = Math.round(v.videoWidth * 1.5), H = Math.round(v.videoHeight * 1.5);
                  const c = document.createElement('canvas'); c.width = H; c.height = W; const x = c.getContext('2d');
                  x.translate(H / 2, W / 2); x.rotate(Math.PI / 2); x.drawImage(v, -W / 2, -H / 2, W, H);
                  return new Promise(r => c.toBlob(r, 'image/jpeg', 0.9)); } };""")
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibCapture && window.CalibLog", timeout=15000)
            pg.evaluate("window.CalibLog.clear();localStorage.setItem('camscan.autoShutter','0')")
            pg.wait_for_selector("#cal-landing-camera", timeout=10000)
            pg.click("#cal-landing-camera")
            pg.wait_for_function("(()=>{const v=document.querySelector('#cal-cam video');return v&&v.videoWidth>0;})()", timeout=15000)
            hold(pg, 0, 0, 200)
            vw, vh = pg.evaluate("[document.querySelector('#cal-cam video').videoWidth, document.querySelector('#cal-cam video').videoHeight]")
            pg.click("#cal-cam [data-c=shoot]")
            pg.wait_for_function("document.querySelectorAll('#cal-cam .cc-thumbs img').length===1", timeout=10000)
            shot = [e for e in events(pg, "camera") if e.get("step") == "shot"][0]
            assert shot["src"] == "photo" and shot["rot"] == 3 and (shot["w"] > shot["h"]) == (vw > vh) \
                and max(shot["w"], shot["h"]) == min(4032, round(1.5 * max(vw, vh))) and shot["match"] > 0.8, f"still: {shot} (video {vw}x{vh})"
            pg.evaluate("window.CalibCapture.close()")
            ctx.close()

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (real size: length in inches and a 3-tap hole checked, kept, error and ± said and logged with the scale; "
              "Quick measure rows; part sizes axis by axis; phone check: camera, offset apart from table slope and kept, upright, "
              f"sideways; camera level reads true with it; Auto takes once per level, again after moving; stills the right way up {srcs}; a turned full-res still turned back)")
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
