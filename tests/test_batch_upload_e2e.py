"""Browser end-to-end test: several photos at once — picked on a phone, dropped on a computer.

A phone cannot drag files onto a page, and the upload box sent it straight to the camera
(capture=environment), so photos went in one at a time. Now:
  - the upload box takes several images and no longer forces the camera;
  - picking three opens the first and stores the other two in the job (each calibrated on
    the server: a photo with the wallet card in it keeps its marker and scale), and says so;
  - a stored photo opens from the photo list already scaled;
  - on a computer, dropping two images on the upload box does the same.

    .venv/bin/python tests/test_batch_upload_e2e.py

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
PORT = os.getenv("CAMSCAN_E2E_PORT", "8223")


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
    cv2.rectangle(img, (220, 230), (580, 370), (55, 55, 55), -1)
    path = os.path.join(tempfile.gettempdir(), "quick-e2e-part.jpg")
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


def _photos():
    sys.path.insert(0, str(ROOT / "tests"))
    from unit_batch_upload import card_photo
    d = tempfile.mkdtemp(prefix="batch-e2e-")
    a = np.full((900, 1200, 3), 175, np.uint8)
    cv2.rectangle(a, (300, 300), (900, 600), (60, 62, 66), -1)
    b = card_photo()                                           # the wallet card at 12 px/mm
    c = np.full((800, 1000, 3), 150, np.uint8)
    cv2.circle(c, (500, 400), 200, (40, 40, 40), -1)
    paths = [os.path.join(d, "a-part.jpg"), os.path.join(d, "b-card.jpg"), os.path.join(d, "c-round.png")]
    for pth, im in zip(paths, (a, b, c)):
        cv2.imwrite(pth, im)
    return paths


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
            errors = []

            # ---- a phone: pick three photos at once --------------------------------------
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1')")
            pg.reload(wait_until="networkidle")
            pg.wait_for_function("(()=>{const i=document.querySelector('#uploader input[type=file]');return i&&i.multiple;})()",
                                 timeout=10000)
            attrs = pg.evaluate("(()=>{const i=document.querySelector('#uploader input[type=file]');"
                                "return [i.multiple, i.hasAttribute('capture'), i.getAttribute('accept')];})()")
            assert attrs == [True, False, "image/*"], f"upload input: multiple/capture/accept = {attrs}"

            pg.set_input_files("#uploader input[type=file]", _photos())
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&"
                                 "v.__overlay.img&&v.__overlay.img.naturalWidth===1200;})()", timeout=20000)
            pg.wait_for_function("window.CalibJob.count()===3", timeout=60000)
            pg.wait_for_function("(()=>{const t=window.__calLastToast;return t&&t.innerText.includes('2 more photos added');})()",
                                 timeout=10000)
            views = pg.evaluate("window.CalibJob.persisted().then(j=>(j&&j.views||[]).map(v=>({label:v.label,"
                                "w:v.restore.w,h:v.restore.h,m:(v.restore.calib.markers||[]).length,cal:v.scale&&v.scale.calibrated,"
                                "mpp:v.scale&&v.scale.mm_per_px})))")
            assert len(views) == 3, f"stored: {views}"
            # (The plain photos may hold an unconfirmed dark-square detection: never a scale.)
            card = [v for v in views if v["cal"]]
            want = (1 / 12.0) / (1600 / 2000)                       # stored at 1600 px wide
            assert len(card) == 1 and card[0]["w"] == 1600 and card[0]["m"] == 1 and abs(card[0]["mpp"] - want) / want < 0.02, \
                f"card photo stored: {card} (want mm/px {want:.4f})"
            assert [v["label"] for v in views] == ["View 1", "View 2", "View 3"], [v["label"] for v in views]

            # ---- the card photo opens from the photo list, already scaled --------------------
            idx = [i for i, v in enumerate(views) if v["cal"]][0]
            pg.evaluate("window.CalibJob.open()")
            pg.wait_for_selector("#cal-job-panel", timeout=5000)
            pg.locator("#cal-job-panel").get_by_role("button", name="Open").nth(idx).click()
            pg.wait_for_function(f"(()=>{{const v=document.querySelector('.cal-view');return v&&v.getAttribute('data-view-index')==='{idx}'&&"
                                 "v.__overlay&&v.__overlay.img&&v.__overlay.img.naturalWidth===1600&&v.__overlay.isCalibrated();})()",
                                 timeout=20000)
            got = pg.evaluate("document.querySelector('.cal-view').__overlay.getScale()")
            assert abs(got - want) / want < 0.02, f"opened card photo scale {got} (want {want:.4f})"
            ctx.close()

            # ---- a computer: drop two images on the upload box -------------------------------
            ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && document.querySelector('#uploader')", timeout=15000)
            pg.evaluate("""async ()=>{
                const mk = (w,h,col,name)=>new Promise(res=>{const c=document.createElement('canvas');c.width=w;c.height=h;
                  const g=c.getContext('2d');g.fillStyle='#aaa';g.fillRect(0,0,w,h);g.fillStyle=col;g.fillRect(w/4,h/4,w/2,h/2);
                  c.toBlob(b=>res(new File([b], name, {type:'image/jpeg'})), 'image/jpeg', 0.9);});
                const dt = new DataTransfer();
                dt.items.add(await mk(800,600,'#333','one.jpg')); dt.items.add(await mk(700,500,'#522','two.jpg'));
                const host = document.querySelector('#uploader > div') || document.getElementById('uploader');
                host.dispatchEvent(new DragEvent('drop', {dataTransfer: dt, bubbles: true, cancelable: true}));
            }""")
            pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&"
                                 "v.__overlay.img&&v.__overlay.img.naturalWidth===800;})()", timeout=20000)
            pg.wait_for_function("window.CalibJob.count()===2", timeout=40000)
            ctx.close()

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (upload box takes several images, no forced camera; three picked on a phone: the first "
              "opens, two stored, the card photo keeps its scale and opens scaled; two dropped on a computer: both in)")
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
