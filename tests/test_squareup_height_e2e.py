"""Browser end-to-end: Square up and the face height together, in either order.

The customer's step-pad cover: a ruler on the cover's top face, the outline traced round its
bottom edge 45 mm lower, the photo taken 20° off square from 1.1 m. A rendered photo (the
same as tests/unit_square_up_height.py) goes into a job with a ruler-line scale, the lens
from EXIF and that outline, and the real server (no stubs) answers:
  (a) face height -45 on the line, then Square up from the ruler: the outline reads its true
      320 x 800 mm within 1%, the message keeps the face, the chip names it;
  (b) after a reload, Square up first and the face height after: the same sizes within 0.01 mm;
  (c) re-applying -45 changes nothing; 0 gives back the ruler's own plane (H_ruler);
  (d) a downscaled save (getRestoreState(1200)) reopened: still -45, the same sizes and ±;
  (e) the Square up toast's Undo, even after a height change: back to the line scale, still at
      -45 (mm/px = base (Z+45)/Z), and the "not tilt-corrected" chip;
  (f) "Use the part's sides instead" keeps -45;
  (g) the ± is larger at -45 than at 0, and larger again with no lens data;
  (h) a new scale line set while a height change is in flight: the late reply is discarded;
  (i) a paper rectangle: refused, with the reason for the UI (_planeReason).

Not part of the fast smoke test (needs Chromium + a running server). Run directly:
    .venv/bin/python tests/test_squareup_height_e2e.py      (CAMSCAN_E2E_PORT, default 8251)
Skips cleanly (exit 0) where Playwright / a browser isn't available.
"""
import base64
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
sys.path.insert(0, str(ROOT / "tests"))
PORT = os.getenv("CAMSCAN_E2E_PORT", "8251")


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
    import unit_square_up_height as U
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


def _bundles():
    img, line, corners, _ = U.render_photo()
    H, W = img.shape[:2]
    raw = "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()).decode()
    ring = U.ring_from(corners, 20)
    base = U.LINE_MM / float(np.hypot(line[1][0] - line[0][0], line[1][1] - line[0][1]))
    paths = []
    for tag in ("a", "b"):
        b = {"kind": "camscan.job", "version": 1, "id": f"squareup-height-e2e-{tag}", "createdAt": "2026-01-01T00:00:00Z",
             "brief": {"part": "step pad cover"},
             "views": [{"label": "Top", "image": raw, "units": "mm",
                        "scale": {"calibrated": True, "source": "manual line"}, "measurements": [],
                        "restore": {"v": 1, "w": W, "h": H, "raw": raw,
                                    "calib": {"markers": [], "image_size": {"width": W, "height": H}, "marker_size_mm": None,
                                              "camera": {"focal_px": U.RF, "focal_source": "exif"}},
                                    "ann": [{"id": 7, "type": "polyline", "pts": ring, "closed": True, "mm_per_px": base,
                                             "units": "mm", "markerId": None}],
                                    "units": "mm",
                                    "manual": {"mmPerPx": base, "homography": None, "ref": None,
                                               "line": {"a": line[0], "b": line[1], "mm": U.LINE_MM}, "extentPx": 1.0 / base * U.LINE_MM}}}]}
        p = os.path.join(tempfile.gettempdir(), f"squareup-height-e2e-{tag}.camscan.json")
        json.dump(b, open(p, "w"))
        paths.append(p)
    return paths, base


def _wait_server(timeout=40):
    for _ in range(timeout * 2):
        try:
            if urllib.request.urlopen(f"http://127.0.0.1:{PORT}/", timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def _open(pg, path):
    pg.goto(f"http://127.0.0.1:{PORT}/", wait_until="networkidle")
    pg.wait_for_function("window.CalibJob && document.querySelector('.landing-card')", timeout=15000)
    with pg.expect_file_chooser() as fc:
        pg.click("#cal-landing-load button")
    fc.value.set_files(path)
    pg.wait_for_selector("#cal-job-panel", timeout=8000)
    pg.locator("#cal-job-panel").get_by_role("button", name="Open").first.click()
    pg.wait_for_function(
        "(()=>{var v=document.querySelector('.cal-view');return v&&v.__overlay&&v.__overlay.img&&v.__overlay.img.naturalWidth>0"
        "&&v.__overlay.ann.items.some(a=>a.id===7);})()", timeout=15000)
    pg.evaluate(f"(()=>{{const o={O};o.setMode('select');o.ann.selectedId=7;o.requestDraw();}})()")


def _size(pg):
    return pg.evaluate(f"{O}.partProfile(7).size_mm")


def _toast(pg):
    return pg.evaluate("window.__calLastToast ? window.__calLastToast.innerText : ''")


def _H(pg):
    return np.array(pg.evaluate(f"{O}.opts.manualHomography"), float)


# The outline's long side, for the ±: its pixel length and millimetres under the scale in force.
PM = f"""(()=>{{const o={O};const a=o.ann.items.find(x=>x.id===7);const p=a.pts;
  const n=p.length, i=0, j=Math.floor(n/4);
  const px=Math.hypot(p[j][0]-p[i][0], p[j][1]-p[i][1]);
  const mm=window.CalibMeasure.length(o._measureCtx(a), p[i][0], p[i][1], p[j][0], p[j][1]);
  const u=o.lengthPm(px, mm); const b=o.scaleBasis();
  return {{rel:u.relPct, pm:u.pm, extra:b.extraRel||0, text:b.text, mm:mm}};}})()"""


def main():
    (path_a, path_b), base = _bundles()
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
            pg = browser.new_page(viewport={"width": 1280, "height": 900})
            errors = []
            pg.on("pageerror", lambda e: errors.append(str(e)))
            replies = []
            pg.on("response", lambda r: replies.append(r) if "api/square_up" in r.url else None)

            # (a) The face height on the line first, then Square up from the ruler.
            _open(pg, path_a)
            assert pg.evaluate(f"{O}.setFeatureHeight(-45)") is True, "the line scale refused -45"
            size_line = _size(pg)
            assert pg.evaluate(f"{O}.squareUp('ruler')") is True, f"Square up failed: {_toast(pg)}"
            j_a = replies[-1].json()
            size_a = _size(pg)
            text = _toast(pg)
            chip = pg.evaluate("document.body.innerText")
            check("(a) height then Square up: 320 x 800 within 1%, the message and chip name the face",
                  abs(size_a[0] / 320 - 1) < 0.01 and abs(size_a[1] / 800 - 1) < 0.01
                  and "45 mm below the ruler" in text and pg.evaluate(f"{O}.featureHeightMM()") == -45
                  and "face 45 mm below the ruler" in chip,
                  f"line+height {size_line[0]:.1f} x {size_line[1]:.1f}, both {size_a[0]:.2f} x {size_a[1]:.2f} mm; "
                  f"applied {j_a.get('applied_height_mm')}, D {j_a.get('plane_distance_mm')}; toast …{text[-160:]!r}")
            H_a = _H(pg)
            Hr = np.array(j_a["H_ruler"], float)
            # (f) is checked from this state later; first (c): re-apply, and 0.
            assert pg.evaluate(f"{O}.setFeatureHeight(-45)") is True
            H_c = _H(pg)
            rel_c = float(np.abs(H_c - H_a).max() / np.abs(H_a).max())
            assert pg.evaluate(f"{O}.setFeatureHeight(0)") is True
            H_0 = _H(pg)
            rel_0 = float(np.abs(H_0 - Hr).max() / np.abs(Hr).max())
            check("(c) re-applying -45 is a no-op; 0 gives back H_ruler", rel_c < 1e-12 and rel_0 < 1e-12
                  and pg.evaluate(f"{O}.featureHeightMM()") == 0, f"{rel_c:.1e}, {rel_0:.1e}")
            # (g) the ± at 0, at -45, and at -45 with no lens data.
            pm0 = pg.evaluate(PM)
            assert pg.evaluate(f"{O}.setFeatureHeight(-45)") is True
            pm45 = pg.evaluate(PM)
            pmA = pg.evaluate(f"(()=>{{const o={O};const r=o._manualRef;o._manualRef=Object.assign({{}},r,{{focal_source:'assumed'}});"
                              f"const v={PM};o._manualRef=r;return v;}})()")
            check("(g) the ± grows with the face height, and more with no lens data",
                  pm45["rel"] > pm0["rel"] and pmA["rel"] > pm45["rel"] and pm45["extra"] > 0
                  and "moved to a face 45 mm below the ruler" in pm45["text"],
                  f"±{pm0['rel']:.3f}% at 0, ±{pm45['rel']:.3f}% at -45 (exif), ±{pmA['rel']:.3f}% (assumed); {pm45['text']!r}")
            # (d) A downscaled save, reopened onto this overlay: the same face, sizes and ±.
            full = pg.evaluate(f"{O}.getRestoreState(4000)")
            d = pg.evaluate(f"""(()=>{{const o={O};const s=o.getRestoreState(1200);
                o.opts.manualMmPerPx=null;o.opts.manualHomography=null;o._manualRef=null;o._scaleLine=null;
                o._applyRestore(s);o.ann.selectedId=7;
                return {{h:o.featureHeightMM(), size:o.partProfile(7).size_mm, basis:o.scaleBasis()}};}})()""")
            check("(d) getRestoreState(1200) → _applyRestore: still -45, sizes within 0.05 mm, the same ± terms",
                  d["h"] == -45 and abs(d["size"][0] - size_a[0]) < 0.05 and abs(d["size"][1] - size_a[1]) < 0.05
                  and abs(d["basis"]["extraRel"] - pm45["extra"]) < 1e-12 and d["basis"]["text"] == pm45["text"],
                  f"h {d['h']}, {d['size'][0]:.3f} x {d['size'][1]:.3f} vs {size_a[0]:.3f} x {size_a[1]:.3f}")
            # Re-applying after the reopen is still a no-op.
            assert pg.evaluate(f"{O}.setFeatureHeight(-45)") is True
            d2 = pg.evaluate(f"{O}.partProfile(7).size_mm")
            check("(d) re-applying -45 after the reopen changes nothing",
                  abs(d2[0] - d["size"][0]) < 1e-6 and abs(d2[1] - d["size"][1]) < 1e-6, f"{d2}")
            pg.evaluate(f"(()=>{{const o={O};o._applyRestore({json.dumps(full)});o.ann.selectedId=7;}})()")

            # (f) Switch to the part's sides: re-run from the ruler result's toast state.
            assert pg.evaluate(f"{O}.squareUp('ruler')") is True
            pg.locator(".cal-toast-action", has_text="Use the part's sides instead").click()
            pg.wait_for_function(f"{O}._manualRef && {O}._manualRef.reference==='part'", timeout=20000)
            size_f = _size(pg)
            check("(f) 'Use the part's sides instead' keeps -45",
                  pg.evaluate(f"{O}.featureHeightMM()") == -45 and abs(size_f[0] / 320 - 1) < 0.01 and abs(size_f[1] / 800 - 1) < 0.01,
                  f"{size_f[0]:.2f} x {size_f[1]:.2f} mm, h {pg.evaluate(f'{O}.featureHeightMM()')}")

            # (b) A reload, then the other order: Square up at 0, the height after.
            _open(pg, path_b)
            assert pg.evaluate(f"{O}.featureHeightMM()") == 0
            assert pg.evaluate(f"{O}.squareUp('ruler')") is True, f"Square up failed: {_toast(pg)}"
            # Keep the Square up toast's Undo: the height change's own message replaces the toast.
            pg.evaluate("window.__undoBtn=[...window.__calLastToast.querySelectorAll('.cal-toast-action')].find(b=>b.textContent==='Undo')")
            assert pg.evaluate(f"{O}.setFeatureHeight(-45)") is True
            size_b = _size(pg)
            text = _toast(pg)
            check("(b) Square up then height: the same sizes as (a) within 0.01 mm",
                  abs(size_b[0] - size_a[0]) < 0.01 and abs(size_b[1] - size_a[1]) < 0.01
                  and "Scale moved to a face 45 mm below the ruler" in text,
                  f"{size_b[0]:.4f} x {size_b[1]:.4f} vs {size_a[0]:.4f} x {size_a[1]:.4f}; {text[:90]!r}")
            # (e) The Undo, after the height change: the line scale at -45, uniform.
            pg.evaluate("window.__undoBtn.click()")
            pg.wait_for_function(f"!{O}.opts.manualHomography", timeout=5000)
            try:   # the status strip redraws on the next frame
                pg.wait_for_function("(document.getElementById('cal-kpi')||{innerText:''}).innerText.includes('not tilt-corrected')", timeout=3000)
            except Exception:
                pass
            e = pg.evaluate(f"""(()=>{{const o={O};const pl=o._lineScalePlane();
                return {{h:o.featureHeightMM(), mm:o.opts.manualMmPerPx, base:pl.base, Z:pl.Z,
                         chip:(document.getElementById('cal-kpi')||{{innerText:''}}).innerText.includes('not tilt-corrected'),
                         face:document.body.innerText.includes('face 45 mm below the ruler')}};}})()""")
            want = e["base"] * (e["Z"] + 45) / e["Z"]
            check("(e) Undo after a height change: line scale, still -45 (base·(Z+45)/Z), uniform chip",
                  e["h"] == -45 and abs(e["mm"] - want) < 1e-12 and abs(e["base"] - base) < 1e-12 and e["chip"] and e["face"],
                  f"mm/px {e['mm']:.6f} (want {want:.6f}), Z {e['Z']:.0f} mm, chip {e['chip']}, face {e['face']}")

            # (h) A new scale line while a height change is in flight: its reply is dropped.
            assert pg.evaluate(f"{O}.setFeatureHeight(0)") is True
            assert pg.evaluate(f"{O}.squareUp('ruler')") is True
            h = pg.evaluate(f"""(async()=>{{const o={O};const p=o.setFeatureHeight(-30);
                const L=o._scaleLine; o.setManualScaleFromPixels(Math.hypot(L.b[0]-L.a[0],L.b[1]-L.a[1]), L.mm, [L.a, L.b]);
                const r=await p; return {{r:r, H:o.opts.manualHomography, h:o.featureHeightMM(), mm:o.opts.manualMmPerPx}};}})()""")
            check("(h) a new scale line during a height change: the late reply is discarded",
                  h["r"] is False and h["H"] is None and h["h"] == 0 and abs(h["mm"] - base) < 1e-12, str(h))

            # (i) A paper rectangle: refused, with a reason the UI shows.
            i = pg.evaluate(f"""(async()=>{{const o={O};
                o.setManualRectScale([[0.5,0,0],[0,0.5,0],[0,0,1]], 0.5, {{w:297, h:210}}, 600);
                const r=await o.setFeatureHeight(-45); return {{r:r, why:o._planeReason, h:o.featureHeightMM()}};}})()""")
            check("(i) paper rectangle: false, with _planeReason", i["r"] is False and "paper rectangle" in (i["why"] or "")
                  and i["h"] == 0, repr(i["why"]))

            check("no page errors", not errors, str(errors[:3]))
            browser.close()
        ok = all(RESULTS)
        print(f"E2E_RESULT: {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1
    except AssertionError as e:
        print(f"E2E_RESULT: FAIL ({e})")
        return 1
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            srv.kill()


if __name__ == "__main__":
    sys.exit(main())
