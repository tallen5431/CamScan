"""Browser end-to-end test for intake and the job log, in Chromium:

  1. The landing card's 📋 Customer photo guide link opens the guide, and Copy link copies
     its absolute address.
  2. "After printing: ✅ Job done", under the downloads, opens the card on its first step
     (How the job went); its one Save logs 'job_done' with the current job's id, and a toast
     says so. Every page event carries job_id.
  3. Opened again after the job was logged, the card starts on step 2 (Fit result); the same
     Save logs 'fit_outcome' for one interface (and refuses a half-filled one in words); both
     reach the server's log.
  4. A small photo with no camera data (as email squeezes them) says so in the upload status,
     and asks for the original; the photo's provenance is in the page's log; Settings has
     the guide's link too.

Not part of the fast smoke test (it needs Chromium + a running server). Run it directly:

    .venv/bin/python tests/test_intake_e2e.py

It SKIPS cleanly (exit 0) where Playwright or a browser isn't available, so it never breaks
an environment that can't run a browser — unless CAMSCAN_E2E_REQUIRE=1, as CI sets it.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8230")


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
except Exception as e:
    _skip(f"missing dependency: {e}")

_CHROMIUM = None
for cand in (os.getenv("PLAYWRIGHT_CHROMIUM"), "/opt/pw-browsers/chromium"):
    if cand and os.path.exists(cand):
        _CHROMIUM = cand
        break

MM_PER_PX = 0.5


def _rect_view(w_mm, h_mm, source):
    w, h = w_mm / MM_PER_PX, h_mm / MM_PER_PX
    return {"points": [[100, 100], [100 + w, 100], [100 + w, 100 + h], [100, 100 + h]],
            "mm_per_px": MM_PER_PX, "image_height": 600, "size_mm": [w_mm, h_mm],
            "source": source, "ann_id": None, "rot": 0, "flip_h": False, "flip_v": False}


SET_VIEWS = """(v)=>{const p=window.CalibJob.part(); p.views={}; p.opts={};
  Object.assign(p.views, v); window.CalibJob.savePart(); return Object.keys(p.views).length;}"""


def _small_photo():
    """An 800 x 600 JPEG with no EXIF at all: what an emailed copy looks like."""
    img = np.full((600, 800, 3), 190, np.uint8)
    cv2.rectangle(img, (250, 200), (550, 400), (70, 70, 70), -1)
    path = os.path.join(tempfile.gettempdir(), "intake-e2e-emailed.jpg")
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


def _server_events(kind):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/log/recent?n=500", timeout=5) as r:
        j = json.loads(r.read().decode())
    return [e for e in j.get("events", []) if e.get("kind") == kind]


def main():
    logdir = tempfile.mkdtemp(prefix="intake-e2e-log-")
    env = dict(os.environ, PORT=PORT, HOST="127.0.0.1", CAMSCAN_LOG_DIR=logdir)
    srv = subprocess.Popen([sys.executable, "app.py"], cwd=str(ROOT), env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{PORT}"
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
            ctx = browser.new_context(viewport={"width": 1280, "height": 900})
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
            pg = ctx.new_page()
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.on("dialog", lambda d: d.dismiss())
            pg.goto(base + "/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibPart3D && window.CalibJobDone && window.CalibLog"
                                 " && document.getElementById('cal-landing-guide-link')", timeout=15000)

            # 1. The guide link and Copy link.
            href = pg.evaluate("document.getElementById('cal-landing-guide-link').href")
            assert href == base + "/guide", f"guide link: {href}"
            with ctx.expect_page() as newp:
                pg.click("#cal-landing-guide-link")
            gp = newp.value
            gp.wait_for_load_state()
            assert gp.title() == "How to photograph your part", f"guide title: {gp.title()!r}"
            assert gp.is_visible("#rubbing") and "pencil" in gp.inner_text("#rubbing").lower(), "the rubbing section"
            gp.close()
            pg.click("#cal-landing-guide-copy")
            pg.wait_for_function("document.getElementById('cal-landing-guide-copy').getAttribute('data-copied')", timeout=5000)
            clip = pg.evaluate("navigator.clipboard.readText()")
            assert clip == base + "/guide", f"copied: {clip!r}"
            assert "Copied" in pg.inner_text("#cal-landing-guide-copy")

            # 2. ✅ Job done in the 3D bar.
            assert pg.evaluate(SET_VIEWS, {"top": _rect_view(200, 90, "photo-top"), "end": _rect_view(90, 25, "photo-end")}) == 2
            pg.evaluate("window.CalibPart3D.open()")
            pg.wait_for_selector("#cal-part-jobdone", state="visible", timeout=10000)
            jid = pg.evaluate("window.CalibJob.id()")
            assert jid and jid.startswith("job-"), f"job id: {jid!r}"
            # Under the downloads, not in the 3D bar beside Line up / Real size.
            assert pg.evaluate("!!document.getElementById('cal-part-jobdone').closest('#cal-part-after')"), "Job done is not under the downloads"
            assert "After printing" in pg.inner_text("#cal-part-after"), pg.inner_text("#cal-part-after")
            pg.click("#cal-part-jobdone")
            pg.wait_for_selector("#cal-jobdone", state="visible", timeout=5000)
            assert pg.is_visible("#cal-jd-p-job") and not pg.is_visible("#cal-jd-p-fit"), "a fresh job does not start on step 1"
            assert pg.locator("#cal-jd-fitsave").count() == 0 and pg.locator("#cal-jd-save").count() == 1, "more than one Save"
            assert pg.evaluate("document.activeElement && document.activeElement.id") == "cal-jd-type"
            pg.click("#cal-jd-save")                       # no job type: refused in words, nothing logged
            pg.wait_for_function("(document.getElementById('cal-jd-toast')||{}).textContent && "
                                 "document.getElementById('cal-jd-toast').textContent.includes('kind of job')", timeout=3000)
            assert not pg.evaluate("window.CalibLog.events().some(e=>e.kind==='job_done')"), "logged without a job type"
            pg.fill("#cal-jd-type", "bracket")
            pg.fill("#cal-jd-fusion", "15")
            pg.click('#cal-jd-tests button[data-v="1"]')
            pg.check('#cal-jd-needs input[data-need="holes"]')
            pg.check('#cal-jd-needs input[data-need="fillets"]')
            pg.fill("#cal-jd-note", "slots added by hand")
            pg.click("#cal-jd-save")
            pg.wait_for_selector("#cal-jobdone", state="detached", timeout=3000)
            ev = pg.evaluate("window.CalibLog.events().filter(e=>e.kind==='job_done').pop()")
            assert ev and ev["job_id"] == jid and ev["job_type"] == "bracket" and ev["fusion_min"] == 15 \
                and ev["test_parts"] == 1 and ev["still_needed"] == ["holes", "fillets"] \
                and ev["note"] == "slots added by hand", f"job_done: {ev}"
            assert "Job logged" in pg.inner_text("#cal-jd-toast"), pg.inner_text("#cal-jd-toast")
            # Every page event carries job_id (CalibLog adds it to all of them).
            assert pg.evaluate("window.CalibLog.add('probe', {}).job_id") == jid, "job_id on every event"

            # 3. Fit result.
            pg.click("#cal-part-jobdone")
            pg.wait_for_selector("#cal-jobdone", state="visible", timeout=5000)
            assert pg.is_visible("#cal-jd-p-fit") and not pg.is_visible("#cal-jd-p-job"), "coming back later does not open on Fit result"
            print("[PASS] the After-printing card has two steps and one Save — opens on Fit result once the job is logged")
            pg.fill("#cal-jd-iface", "mounting holes")
            pg.click("#cal-jd-save")                       # no result chosen: refused in words
            pg.wait_for_function("document.getElementById('cal-jd-toast').textContent.includes('how it fitted')", timeout=3000)
            assert not pg.evaluate("window.CalibLog.events().some(e=>e.kind==='fit_outcome')")
            pg.click('#cal-jd-fit button[data-v="tight"]')
            pg.fill("#cal-jd-fitnote", "needed 1 mm more")
            pg.click("#cal-jd-save")
            pg.wait_for_function("document.getElementById('cal-jd-toast').textContent.includes('Fit result saved')", timeout=3000)
            fo = pg.evaluate("window.CalibLog.events().filter(e=>e.kind==='fit_outcome').pop()")
            assert fo and fo["job_id"] == jid and fo["interface"] == "mounting holes" and fo["result"] == "tight" \
                and fo["note"] == "needed 1 mm more", f"fit_outcome: {fo}"
            assert pg.is_visible("#cal-jobdone") and pg.input_value("#cal-jd-iface") == "", "ready for the next interface"
            pg.keyboard.press("Escape")
            pg.wait_for_selector("#cal-jobdone", state="detached", timeout=3000)
            # ...and both reached the server's log.
            got = None
            for _ in range(20):
                jd, fz = _server_events("job_done"), _server_events("fit_outcome")
                if any(e.get("job_id") == jid for e in jd) and any(e.get("job_id") == jid for e in fz):
                    got = True
                    break
                pg.evaluate("window.CalibLog.flush()")
                time.sleep(0.5)
            assert got, "job_done / fit_outcome not in the server log"
            pg.evaluate("document.getElementById('cal-part-close') ? document.getElementById('cal-part-close').click() : null")
            pg.keyboard.press("Escape")

            # 4. A small photo with no camera data.
            pg.set_input_files("#uploader input[type=file]", _small_photo())
            pg.wait_for_function("document.getElementById('upload-error').innerText.includes('squeezed copy')", timeout=20000)
            banner = pg.inner_text("#upload-error")
            assert "original" in banner and "Actual size" in banner, f"banner: {banner!r}"
            status = pg.evaluate("document.getElementById('status').innerText")
            assert "squeezed copy" in status, f"status: {status!r}"
            pg.wait_for_function("window.CalibLog.events().some(e=>e.kind==='photo' && e.phone && e.phone.prov"
                                 " && e.phone.prov.exif==='none' && (e.phone.warn||[]).indexOf('downsized')>=0)", timeout=10000)
            pg.wait_for_function("document.getElementById('cal-set-guide-copy') && document.getElementById('cal-set-guide-link')"
                                 ".getAttribute('href').endsWith('guide')", timeout=10000)
            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS")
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
