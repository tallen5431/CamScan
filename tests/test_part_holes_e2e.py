"""Browser end-to-end test: the holes traced inside an outline go into the 3D part.

Only the outer outline used to go into the part: a dish rack traced with all its slots
came out a solid block. Now:
  - a trace that finds holes (two slots and a round hole) and is used as the Top carries
    them: the view lists 3 holes;
  - the preview cuts all three straight through ("holes_cut", and the volume drops by
    their area times the depth);
  - the row's "Cut its 3 holes through" switch leaves them out of the request;
  - a hole deleted on the photo leaves the view too.

    .venv/bin/python tests/test_part_holes_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available — unless
CAMSCAN_E2E_REQUIRE=1, as CI sets it.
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
PORT = os.getenv("CAMSCAN_E2E_PORT", "8225")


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
SLAB = [[220, 230], [580, 230], [580, 370], [220, 370]]


def _photo():
    img = np.full((600, 800, 3), 195, np.uint8)
    cv2.rectangle(img, (200, 200), (600, 400), (55, 55, 60), -1)          # the part
    cv2.rectangle(img, (250, 250), (330, 350), (195, 195, 195), -1)       # a slot
    cv2.rectangle(img, (400, 260), (440, 340), (195, 195, 195), -1)       # another
    cv2.circle(img, (520, 300), 30, (195, 195, 195), -1, lineType=cv2.LINE_AA)   # a round hole
    path = os.path.join(tempfile.gettempdir(), "holes-e2e-part.jpg")
    cv2.imwrite(path, img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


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
            pg.wait_for_function("window.CalibJob && window.CalibPart3D && document.querySelector('.landing-card')", timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.simplemode','0');window.CalibJob.clearStored()")
            pg.reload(wait_until="networkidle")
            pg.set_input_files("#uploader input[type=file]", _photo())
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&"
                                 "v.__overlay.img&&v.__overlay.img.naturalWidth>0;})()", timeout=20000)
            chooser = '.cal-coach-card[aria-label="Set the scale"]'
            pg.wait_for_selector(chooser, state="visible", timeout=8000)
            pg.locator(".cal-coach").click(position={"x": 4, "y": 4})
            pg.wait_for_selector(chooser, state="detached", timeout=5000)
            pg.evaluate(f"{OV}.setManualScaleFromPixels(400, 200, [[200,450],[600,450]])")     # 0.5 mm/px

            # 1. Trace: the outline and its three holes.
            # (The marker detector reads this dark rectangle as an unconfirmed "dark square": the
            # trace must not exclude it — it is the part.)
            pg.evaluate(f"(()=>{{const o={OV};o.setMode('outline');o.autoOutline([225,385]);}})()")
            pg.wait_for_function(f"{OV}.ann.items.filter(a=>(a.type==='polyline'&&a.closed)||a.type==='circle').length>=4", timeout=20000)
            # Select the outer outline: the closed polyline with the largest area.
            pg.evaluate(f"(()=>{{const o={OV};let best=null,ba=0;o.ann.items.filter(a=>a.type==='polyline'&&a.closed).forEach(a=>{{"
                        "let s=0;for(let i=0;i<a.pts.length;i++){const p=a.pts[i],q=a.pts[(i+1)%a.pts.length];s+=p[0]*q[1]-q[0]*p[1];}"
                        "if(Math.abs(s)>ba){ba=Math.abs(s);best=a;}});o.ann.selectedId=best.id;})()")
            pg.evaluate("window.CalibPart3D.assign('top', true)")
            pg.wait_for_function("!!window.CalibJob.part().views.top", timeout=5000)
            n = pg.evaluate("(window.CalibJob.part().views.top.holes||[]).length")
            assert n == 3, f"the Top view carries {n} holes (want 3)"

            # 2. The preview cuts them: volume = (plate - holes) x depth.
            pg.evaluate("(()=>{const p=window.CalibJob.part();p.opts=Object.assign(p.opts||{}, {depth:10});window.CalibJob.savePart();})()")
            with pg.expect_response(lambda r: "/api/export/part" in r.url, timeout=20000) as resp:
                pg.evaluate("window.CalibPart3D.open()")
            j = resp.value.json()
            info = j.get("info") or {}
            body = json.loads(resp.value.request.post_data)
            want = (200 * 100 - (40 * 50 + 20 * 40 + 3.14159 * 15 * 15)) * 10
            assert (info.get("holes_cut") or {}).get("top") == 3, f"holes_cut: {info.get('holes_cut')}"
            assert len(body["views"]["top"].get("holes", [])) == 3, "request without the holes"
            assert abs(info["volume_mm3"] - want) / want < 0.04, f"volume {info['volume_mm3']:.0f} (want ~{want:.0f})"

            # 3. The row's switch leaves them out.
            btn = pg.locator('#cal-part-row-top button[data-act="holes"]')
            assert "Cut its 3 holes" in btn.inner_text(), btn.inner_text()
            with pg.expect_request(lambda q: "/api/export/part" in q.url, timeout=20000) as rq:
                btn.click()
            assert "holes" not in json.loads(rq.value.post_data)["views"]["top"], "holes sent with the switch off"
            pg.locator('#cal-part-row-top button[data-act="holes"]').click()
            pg.click("#cal-part-panel button[aria-label='Close']")

            # 4. A hole deleted on the photo leaves the view.
            pg.evaluate(f"(()=>{{const o={OV};const c=o.ann.items.find(a=>a.type==='circle');"
                        "o.ann.items=o.ann.items.filter(a=>a!==c);o.requestDraw();})()")
            pg.wait_for_function("(window.CalibJob.part().views.top.holes||[]).length===2", timeout=8000)

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (traced holes ride with the Top view; preview cuts all three, volume exact; the row's "
              "switch leaves them out; a hole deleted on the photo leaves the view)")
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
