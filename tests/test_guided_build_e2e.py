"""Browser end-to-end test: the guided build, Line up, open on top, and diagnostics.

  - three photos picked at once; "🪄 Make the part" starts the guided build on the first;
  - each photo: the card says it has no scale, then (scaled) has Trace ready; once traced,
    "Use as Top ▸" / "Use as Side ▸" / "Use as End — Build ▸" assigns it and opens the next;
  - after the last, Build 3D part opens with all three views and ✨ Line up has run (its
    note is on the 3D view);
  - with a wall, "Open on top" shows and sends open_side=top; the server says how it prints;
  - Download diagnostics holds the page's events (photos, scales, views, guided steps), the
    server's (traces, builds) and — asked for — the whole job with its photos.

    .venv/bin/python tests/test_guided_build_e2e.py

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
PORT = os.getenv("CAMSCAN_E2E_PORT", "8227")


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


def _photos():
    d = tempfile.mkdtemp(prefix="guided-e2e-")
    out = []
    for name, (w, h) in (("a-top.jpg", (400, 200)), ("b-side.jpg", (400, 100)), ("c-end.jpg", (200, 100))):
        img = np.full((600, 800, 3), 195, np.uint8)
        x0, y0 = (800 - w) // 2, (600 - h) // 2
        cv2.rectangle(img, (x0, y0), (x0 + w, y0 + h), (55, 55, 60), -1)
        img = np.clip(img + np.random.default_rng(len(out)).normal(0, 4, img.shape), 0, 255).astype(np.uint8)
        p_ = os.path.join(d, name)
        cv2.imwrite(p_, img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        out.append(p_)
    return out


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _card(pg):
    return pg.evaluate("(()=>{const c=document.getElementById('cal-guided');return c?c.innerText:'';})()")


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
            ctx = browser.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
            pg = ctx.new_page()
            pg.add_init_script("try{localStorage.setItem('camscan.autoTidy','0')}catch(e){}")
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
            pg.wait_for_function("window.CalibJob && window.CalibGuided && document.querySelector('.landing-card')", timeout=15000)
            pg.evaluate("localStorage.setItem('calib.coachSeen','1');localStorage.setItem('camscan.simplemode','0');"
                        "window.CalibJob.clearStored();window.CalibLog&&window.CalibLog.clear()")
            pg.reload(wait_until="networkidle")
            pg.set_input_files("#uploader input[type=file]", _photos())
            pg.wait_for_function("window.CalibJob.count()===3", timeout=60000)
            chooser = '.cal-coach-card[aria-label="Set the scale"]'
            if pg.query_selector(chooser):
                pg.locator(".cal-coach").click(position={"x": 4, "y": 4})
            mk = pg.locator(".cal-toast-action", has_text="Make the part")
            mk.wait_for(state="visible", timeout=10000)
            mk.click()
            pg.wait_for_selector("#cal-guided", timeout=5000)

            want = [("Top", 200, 100), ("Side", 200, 50), ("End", 100, 50)]
            sizes = {"Top": (400, 200), "Side": (400, 100), "End": (200, 100)}
            for k, (role, wmm, hmm) in enumerate(want):
                pg.wait_for_function(f"document.getElementById('cal-guided').innerText.includes('photo {k + 1} of 3')", timeout=8000)
                pg.wait_for_function(f"(()=>{{const v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img&&"
                                     f"v.__overlay.img.naturalWidth>0&&window.CalibJob.openIndex()==={k};}})()", timeout=15000)
                if pg.query_selector(chooser):
                    pg.locator(".cal-coach").click(position={"x": 4, "y": 4})
                    pg.wait_for_selector(chooser, state="detached", timeout=5000)
                pg.wait_for_function("document.getElementById('cal-guided').innerText.includes('No scale yet')", timeout=5000)
                assert role in pg.inner_text('#cal-guided button[aria-pressed="true"]'), f"photo {k + 1} role: {_card(pg)!r}"
                w, h = sizes[role]
                pg.evaluate(f"{OV}.setManualScaleFromPixels({w}, {w // 2}, [[{(800 - w) // 2},{(600 + h) // 2 + 20}],[{(800 + w) // 2},{(600 + h) // 2 + 20}]])")
                pg.wait_for_function(f"{OV}._autoOutlineArm===true", timeout=5000)        # Trace in hand
                pg.evaluate(f"(()=>{{const o={OV};o._autoOutlineArm=false;o.autoOutline([400,300]);}})()")
                pg.wait_for_function("document.getElementById('cal-guided').innerText.includes('✓ Outline')", timeout=20000)
                pg.click('#cal-guided button[data-g="use"]')
                pg.wait_for_function(f"!!window.CalibJob.part().views.{role.lower()}", timeout=5000)
                sz = pg.evaluate(f"window.CalibJob.part().views.{role.lower()}.size_mm")
                assert abs(sz[0] - wmm) < 4 and abs(sz[1] - hmm) < 4, f"{role} size {sz} (want {wmm}x{hmm})"

            # Build opens, lined up.
            pg.wait_for_selector("#cal-part-card", timeout=8000)
            assert not pg.query_selector("#cal-guided"), "the guided card stayed after the last photo"
            pg.wait_for_selector("#cal-part-lineup-note", timeout=20000)
            note = pg.inner_text("#cal-part-lineup-note")
            assert "line up" in note.lower() or "lined up" in note.lower(), f"line up note: {note!r}"

            # Open on top: shown with a wall, sent, and said.
            assert not pg.is_visible("#cal-part-opentop"), "Open on top shown without a wall"
            pg.fill("#cal-part-wall", "3")
            pg.wait_for_selector("#cal-part-opentop", state="visible", timeout=5000)
            with pg.expect_response(lambda r: "/api/export/part" in r.url and r.request.post_data and '"open_side": "top"' in r.request.post_data.replace('":"', '": "'),
                                    timeout=20000) as resp:
                pg.check("#cal-part-opentop")
            ji = resp.value.json()
            assert ji.get("ok") and (ji.get("info") or {}).get("open_side") == "top" and "open side up" in (ji["info"].get("orientation") or ""), \
                f"open top: {str(ji)[:300]}"

            # Diagnostics, with the photos.
            d = pg.evaluate("window.CalibLog.download({photos:true}).then(o=>({kinds:o.page_events.map(e=>e.kind),"
                            "server:Array.isArray(o.server_events)?o.server_events.map(e=>e.kind):o.server_events,"
                            "views:(o.job&&o.job.views||[]).length,bundle:!!(o.job_bundle&&o.job_bundle.views&&o.job_bundle.views.length===3),"
                            "part:Object.keys((o.job&&o.job.part3d&&o.job.part3d.views)||{})}))")
            for k_ in ("photo", "scale", "view", "guided", "align"):
                assert k_ in d["kinds"], f"page log lacks {k_}: {sorted(set(d['kinds']))}"
            assert isinstance(d["server"], list) and "trace" in d["server"] and "part" in d["server"], f"server log: {d['server']}"
            assert d["views"] == 3 and d["bundle"] and sorted(d["part"]) == ["end", "side", "top"], f"job in diagnostics: {d}"

            assert not errors, f"page errors: {errors}"
            browser.close()
        print("E2E_RESULT: PASS (three photos -> Make the part -> guided Top/Side/End with scale check and Trace in hand -> "
              "Build opens lined up; Open on top sent and said; diagnostics hold page + server events and the job)")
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
