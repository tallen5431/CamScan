"""Browser end-to-end: the final walkthrough's phone and Build dialog fixes, on a 390 x 844 phone.

A synthetic photo (a dark board on grey), a ruler-line scale and a traced outline, then:
  (a) the top bar fits a 390 px screen once 🧩 appears: ⛶ is fully on screen, the scale chip
      is the one that shrinks ('📐✓');
  (b) ⊞ Square up stays in the context bar while the photo is ruler-scaled, and no context
      button is clipped ('🗑 Delet', '✓ Real siz');
  (c) the ⬇ menu: 💾 Save job first, the flat STL renamed and folded under More formats, and
      the menu above the photos strip;
  (d) Square up's "Set height →": a small sheet, its box focused ('e.g. −45'); an empty Apply
      does nothing (it used to mean 0);
  (e) the photo keeps its place when the context bar and status line change;
  (f) opening a photo from the job keeps simple mode (it used to switch it off for good);
  (g) the Build dialog: the 818 x 321 x 90 step pad is a 3 mm hollow cover by default; with
      the wall cleared the main button is "Set wall thickness", not a 28 kg download.

Not part of the fast smoke test. Run directly:
    .venv/bin/python tests/test_walkthrough_e2e.py      (CAMSCAN_E2E_PORT, default 8263)
Skips cleanly (exit 0) where Playwright / a browser isn't available.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = os.getenv("CAMSCAN_E2E_PORT", "8263")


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

O = "document.querySelector('.cal-view').__overlay"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")


def _photo():
    img = np.full((600, 800, 3), 195, np.uint8)
    cv2.rectangle(img, (216, 228), (584, 372), (55, 55, 55), -1)
    p = os.path.join(tempfile.gettempdir(), f"walkthrough-e2e-{PORT}.jpg")
    cv2.imwrite(p, img)
    cv2.rectangle(img, (216, 228), (584, 372), (195, 195, 195), -1)
    cv2.rectangle(img, (250, 220), (550, 380), (60, 60, 60), -1)
    cv2.imwrite(p.replace(".jpg", "-b.jpg"), img)
    return p


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _page(browser, simple):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=1, has_touch=True, is_mobile=True)
    pg = ctx.new_page()
    errors = []
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("dialog", lambda d: d.dismiss())
    pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
    pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
    pg.evaluate("(s)=>{localStorage.setItem('camscan.simplemode', s); localStorage.setItem('calib.coachSeen','1');}", simple)
    pg.reload(wait_until="networkidle")
    pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
    return ctx, pg, errors


def _upload_trace(pg, path):
    pg.set_input_files("#uploader input[type=file]", path)
    pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img"
                         "&&v.__overlay.img.naturalWidth>0&&document.getElementById('cal-tb-scale');})()", timeout=20000)
    pg.evaluate("document.querySelector('.cal-coach') && document.querySelector('.cal-coach').click()")
    pg.evaluate(f"{O}.setManualScaleFromPixels(360,180,[[220,400],[580,400]])")
    pg.evaluate(f"(()=>{{const o={O};o.setMode('outline');o.autoOutline([400,300]);}})()")
    pg.wait_for_function(f"{O}.ann.items.some(a=>a.type==='polyline'&&a.closed)", timeout=20000)
    pg.evaluate(f"""(()=>{{const o={O};const a=o.ann.items.find(a=>a.type==='polyline'&&a.closed);
        o.setMode('select');o.ann.selectedId=a.id;o.requestDraw();
        if(o._emitSelection) o._emitSelection(); o.canvas.dispatchEvent(new Event('cal-selection'));}})()""")
    pg.wait_for_timeout(600)


def _img_top(pg):
    return pg.evaluate(f"(()=>{{const o={O};const c=o.canvas.getBoundingClientRect();return Math.round(c.top+o.vp.panY/o.vp.dpr);}})()")


def _full_mode(browser, photo):
    ctx, pg, errors = _page(browser, "0")
    top0 = None
    try:
        pg.set_input_files("#uploader input[type=file]", photo)
        pg.wait_for_function("(()=>{const v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img"
                             "&&v.__overlay.img.naturalWidth>0;})()", timeout=20000)
        pg.wait_for_timeout(500)
        top0 = _img_top(pg)
        pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
        pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
        _upload_trace(pg, photo)

        # (e) the photo did not move down as the status line and context bar came.
        top1 = _img_top(pg)
        check("(e) the photo keeps its place on the phone", top0 is not None and abs(top1 - top0) <= 4,
              f"photo top {top0} -> {top1} css px after scale + trace")

        # (b) ⊞ Square up shown, not folded; nothing clipped.
        sq = pg.evaluate("""(()=>{const b=document.getElementById('cal-ctx-squarenow');
            return b ? {show:b.classList.contains('show'), folded:b.classList.contains('cal-ctx-folded'),
                        vis:getComputedStyle(b).display!=='none'} : null;})()""")
        check("(b) ⊞ Square up is in the context bar while ruler-scaled", bool(sq) and sq["show"] and not sq["folded"] and sq["vis"],
              str(sq))
        clip = pg.evaluate("""[...document.querySelectorAll('.cal-context button.show')]
            .filter(b=>getComputedStyle(b).display!=='none')
            .map(b=>[b.id||b.className, b.innerText.trim(), b.scrollWidth, b.clientWidth])""")
        cut = [c for c in clip if c[2] > c[3] + 1]
        check("(b) no context button is cut off", clip and not cut, f"{len(clip)} buttons; clipped {cut}")

        # (a) top bar fits once 🧩 shows.
        pg.evaluate(f"window.CalibJob.setPartView('top', {O}.partProfile())")
        pg.wait_for_timeout(800)
        bar = pg.evaluate("""(()=>{const t=document.querySelector('.cal-topbar');
            const bs=[...t.querySelectorAll('button')].filter(b=>b.offsetParent&&getComputedStyle(b).visibility!=='hidden');
            const s=document.getElementById('cal-tb-scale');
            return {right:Math.max(...bs.map(b=>b.getBoundingClientRect().right)), n:bs.length,
                    short:s&&s.hasAttribute('data-short'), sw:document.documentElement.scrollWidth};})()""")
        check("(a) every top bar button is on a 390 px screen", bar["right"] <= 390.5 and bar["sw"] <= 390 and bar["short"],
              f"rightmost edge {bar['right']:.0f} px of {bar['n']} buttons, page width {bar['sw']}, chip short={bar['short']}")

        # (c) ⬇ menu.
        pg.click("button[aria-label='Export']")
        pg.wait_for_selector("#cal-save-menu.active", timeout=4000)
        m = pg.evaluate("""(()=>{const m=document.getElementById('cal-save-menu');
            const items=[...m.children].filter(e=>e.tagName==='BUTTON'&&e.offsetParent).map(e=>e.innerText.trim());
            const more=document.getElementById('cal-save-more');
            const r=m.querySelector('button').getBoundingClientRect();
            const hit=document.elementFromPoint(r.left+r.width/2, r.top+r.height/2);
            return {items, moreHidden:getComputedStyle(more).display==='none', flat:more.innerText.includes('Flat extrusion of this outline (not the 3D part)'),
                    onTop:!!(hit&&m.contains(hit))};})()""")
        check("(c) ⬇ menu: Save job first, Build next, the formats folded, nothing over it",
              m["items"][:1] and "Save job" in m["items"][0] and "Build the 3D part" in m["items"][1] and m["moreHidden"]
              and m["flat"] and m["onTop"], str(m))
        pg.keyboard.press("Escape")
        pg.mouse.click(200, 400)

        # (d) the height sheet.
        pg.evaluate(f"{O}.openFaceHeight()")
        pg.wait_for_selector("#cal-height-sheet #cal-height-input", timeout=4000)
        pg.wait_for_timeout(100)
        d = pg.evaluate("""(()=>{const i=document.getElementById('cal-height-input');
            return {focused:document.activeElement===i, ph:i.placeholder,
                    chooser:[...document.querySelectorAll('.cal-coach')].filter(e=>e.id!=='cal-height-sheet').length};})()""")
        pg.click("#cal-height-apply")
        pg.wait_for_timeout(300)
        after = pg.evaluate(f"({{open:!!document.getElementById('cal-height-sheet'), h:{O}.featureHeightMM(), "
                            f"msg:(document.getElementById('cal-height-msg')||{{}}).textContent}})")
        check("(d) Set height: a small sheet, box focused, an empty Apply does nothing",
              d["focused"] and "45" in d["ph"] and d["chooser"] == 0 and after["open"] and after["h"] == 0,
              f"{d}, after empty Apply {after}")
        pg.keyboard.press("Escape")
        check("(full mode) no page errors", not errors, str(errors[:3]))
    finally:
        ctx.close()


def _simple_mode(browser, photo):
    ctx, pg, errors = _page(browser, "1")
    try:
        back = "document.body.classList.contains('camscan-simple')"
        _upload_trace(pg, photo)
        # (f) two photos in the job, then the first opened from it: simple mode stays. Tracing
        # leaves simple mode for the tool and comes back once the outline closes; wait for that.
        pg.wait_for_function(back, timeout=8000)
        pg.evaluate("window.CalibJob.captureCurrent()")
        pg.wait_for_timeout(600)
        pg.evaluate("window.CalibJob.beforeReload ? window.CalibJob.beforeReload() : null")
        pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
        pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
        _upload_trace(pg, photo.replace(".jpg", "-b.jpg"))
        pg.wait_for_function(back, timeout=8000)
        pg.evaluate("window.CalibJob.captureCurrent()")
        pg.wait_for_timeout(600)
        ph = pg.evaluate("window.CalibJob.photos().map(p=>p.i)")
        if ph:
            pg.evaluate("(i)=>window.CalibJob.openView(i)", ph[0])   # what Job → Open and the Sides switcher call
            pg.wait_for_timeout(1500)
        f = pg.evaluate("({ls:localStorage.getItem('camscan.simplemode'), body:document.body.classList.contains('camscan-simple'),"
                        "card:!!document.getElementById('cal-simple'), at:window.CalibJob.openIndex()})")
        check("(f) opening a photo from the job keeps simple mode", len(ph) >= 2 and f["ls"] != "0" and f["body"] and f["card"]
              and f["at"] == ph[0], f"photos {ph}, views {pg.evaluate('window.CalibJob.count && window.CalibJob.count()')}, {f}")
        check("(simple mode) no page errors", not errors, str(errors[:3]))
    finally:
        ctx.close()


def _build(browser):
    ctx, pg, errors = _page(browser, "0")
    try:
        mm = 0.5

        def rv(w, h, src):
            return {"points": [[100, 100], [100 + w / mm, 100], [100 + w / mm, 100 + h / mm], [100, 100 + h / mm]],
                    "mm_per_px": mm, "image_height": 2000, "size_mm": [w, h], "source": src, "ann_id": None,
                    "rot": 0, "flip_h": False, "flip_v": False}
        pg.evaluate("""(v)=>{const p=window.CalibJob.part(); p.views={}; p.opts={}; Object.assign(p.views, v);
                        window.CalibJob.savePart();}""", {"top": rv(817.8, 321.3, "photo-top"), "side": rv(798.4, 89.6, "photo-side")})
        with pg.expect_response(lambda r: "/api/export/part" in r.url, timeout=30000):
            pg.evaluate("window.CalibPart3D.open()")
        pg.wait_for_selector("#cal-part-wall", timeout=8000)
        g = pg.evaluate("""(()=>({wall:document.getElementById('cal-part-wall').value,
                         card:document.getElementById('cal-part-card').innerText}))()""")
        check("(g) the step pad is a 3 mm hollow cover by default", g["wall"] == "3" and "Hollow cover, 3 mm walls" in g["card"],
              f"wall box {g['wall']!r}")
        with pg.expect_response(lambda r: "/api/export/part" in r.url, timeout=30000):
            pg.fill("#cal-part-wall", "")
        pg.wait_for_function("document.getElementById('cal-part-build').hasAttribute('data-needs-wall')", timeout=8000)
        b = pg.evaluate("""(()=>{const w=document.getElementById('cal-part-wall-warn');
            return {btn:document.getElementById('cal-part-build').innerText, warn:w&&getComputedStyle(w).display!=='none'?w.innerText:''};})()""")
        check("(g) wall cleared: the main button asks for a wall, a red line says the weight",
              "Set wall thickness" in b["btn"] and "kg" in b["warn"], str(b))
        check("(build) no page errors", not errors, str(errors[:3]))
    finally:
        ctx.close()


def main():
    photo = _photo()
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
            for part in (_full_mode, _simple_mode):
                try:
                    part(browser, photo)
                except Exception as e:
                    check(part.__name__, False, f"{type(e).__name__}: {str(e)[:300]}")
            try:
                _build(browser)
            except Exception as e:
                check("_build", False, f"{type(e).__name__}: {str(e)[:300]}")
            browser.close()
        ok = all(RESULTS) and RESULTS
        print(f"E2E_RESULT: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    sys.exit(main())
