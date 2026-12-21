"""The final walkthrough's fixes that can be checked without a browser.

Synthetic images and sizes only, from the walkthrough's step-pad cover (800 x 320 mm, 90 high):

  * a rubbing photo with round, dark 8.4 mm holes and no printed marker: no hole may be taken
    for a 40 mm marker and applied as the scale (it was: high, usable, 5.3x too big);
  * the Top photo's 6.6-8.4 mm mounting holes on an 800 x 320 cover: traced, not filled in by
    the clean-up step; dark holes the trace cannot cut are counted as missed, not dropped;
  * ASSEMBLY.txt for a split with a lengthwise cut: every tab named once, with its own two
    pieces (it said "tab 2 into pieces 1 and 2 and 3 and 4" and never named tab 1);
  * the Build dialog: a long flat Top+Side cover is hollow (3 mm) by default, a small knob is
    not; the surer view (Side, square-on) sets the length over an angled Top; real warnings
    are listed apart from what was done.

    python tests/unit_walkthrough_fixes.py
"""
import contextlib
import io
import json
import pathlib
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")
    if not ok:
        _failures.append(name)


# ---- 1. a round hole is never a printed marker -------------------------------------------
def rubbing(seed, r_px, textured):
    """2400 x 1800 sheet, five dark filled holes of radius r_px, a ruler drawn along the bottom."""
    rng = np.random.default_rng(seed)
    H, W = 1800, 2400
    img = np.full((H, W), 235, np.uint8)
    if textured:
        tex = cv2.GaussianBlur(rng.normal(0, 18, (H, W)).astype(np.float32), (0, 0), 1.2)
        area = np.zeros((H, W), np.float32)
        cv2.rectangle(area, (200, 250), (2200, 1550), 1, -1)
        img = np.clip(img - area * (90 + tex), 0, 255).astype(np.uint8)
    for x, y in ((500, 500), (1900, 500), (500, 1300), (1900, 1300), (1200, 900)):
        cv2.circle(img, (x, y), int(round(r_px)), 20, -1, lineType=cv2.LINE_AA)
    cv2.rectangle(img, (300, 1650), (2100, 1700), 60, 3)
    for k in range(0, 1800, 27):
        cv2.line(img, (300 + k, 1650), (300 + k, 1665 if k % 270 else 1680), 60, 2)
    img = cv2.GaussianBlur(img, (3, 3), 0.8)
    ok, enc = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), [cv2.IMWRITE_JPEG_QUALITY, 85])
    return cv2.imdecode(enc, 1)


def test_round_marker():
    from calibration_core import calibrate_image
    bad = []
    for seed, r, tex in ((0, 16.5, False), (1, 16.5, True), (2, 11.2, False), (3, 11.2, True)):
        with contextlib.redirect_stdout(io.StringIO()):
            c, _ = calibrate_image(rubbing(seed, r, tex), edge_mm=40)
        ms = c.get("markers") or []
        if c.get("calibration_usable") or c.get("calibration_confidence") == "high":
            bad.append(f"r={r} tex={tex}: {c.get('calibration_confidence')} usable={c.get('calibration_usable')} "
                       f"{[(round(m['mm_per_px'], 3), m.get('unverified_reason')) for m in ms]}")
    check("a round dark hole is never a usable 40 mm marker", not bad,
          "; ".join(bad) or "4 rubbings (8.4 mm holes at 33 and 22 px): none usable, none high")


# ---- 2. small holes on the Top trace -------------------------------------------------------
def cover(part=60, bg=170, holebg=None, W=1600, H=1200, mmpp=0.6, seed=0):
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), bg, np.float32) + rng.normal(0, 6, (H, W, 1))
    L, Wd = int(800 / mmpp), int(320 / mmpp)
    x0, y0 = (W - L) // 2, (H - Wd) // 2
    cv2.rectangle(img, (x0, y0), (x0 + L, y0 + Wd), (part, part, part), -1)
    holes = [(0.1, 0.3, 6.6), (0.9, 0.3, 6.6), (0.1, 0.7, 8.4), (0.9, 0.7, 8.4), (0.5, 0.5, 7.0)]
    hv = bg if holebg is None else holebg
    for u, v, d in holes:
        cv2.circle(img, (int(x0 + u * L), int(y0 + v * Wd)), int(round(d / 2 / mmpp)), (hv, hv, hv), -1,
                   lineType=cv2.LINE_AA)
    return np.clip(img, 0, 255).astype(np.uint8), (x0, y0, L, Wd), holes


def test_small_holes():
    from auto_outline import auto_outline_full
    img, (x0, y0, L, Wd), holes = cover()
    r = auto_outline_full(img, seed=[x0 + L * 0.3, y0 + Wd * 0.5], min_hole_d_px=2.5 / 0.6)
    got = sorted(round(2 * h.get("r", 0) * 0.6, 2) for h in r["holes"] if h.get("shape") == "circle")
    want = sorted(2 * round(d / 2 / 0.6) * 0.6 for _, _, d in holes)   # as drawn: whole-pixel radii
    close = len(got) == len(want) and all(abs(a - b) < 0.4 for a, b in zip(got, want))
    check("5 mounting holes of 6.6-8.4 mm on an 800 x 320 cover are traced", close,
          f"traced ⌀ {got} mm, drawn {[round(w, 2) for w in want]}")
    img, (x0, y0, L, Wd), holes = cover(holebg=20)
    r = auto_outline_full(img, seed=[x0 + L * 0.3, y0 + Wd * 0.5], min_hole_d_px=2.5 / 0.6)
    n = len(r["holes"]) + len(r.get("holes_missed") or [])
    check("holes the trace cannot cut are counted, not lost", n >= 5,
          f"traced {len(r['holes'])}, missed {len(r.get('holes_missed') or [])} (5 drawn, dark on a dark part)")
    import app as appmod
    cli = appmod.server.test_client()
    bad = cli.post("/api/trace", json={"image": "not an image", "seed": [1, 2]})
    check("/api/trace still refuses junk with a 4xx", 400 <= bad.status_code < 500, f"status {bad.status_code}")


# ---- 3. ASSEMBLY.txt names every tab with its own pieces ------------------------------------
def rrect(w, h, r, n=8):
    import math
    pts = []
    for cx, cy, a0 in ((w - r, r, -90), (w - r, h - r, 0), (r, h - r, 90), (r, r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def test_assembly_tabs():
    import app as appmod
    cli = appmod.server.test_client()
    pts = rrect(800, 320, 20)
    body = {"views": {"top": {"points": pts, "mm_per_px": 1.0, "image_height": 320}}, "depth_mm": 90, "wall_mm": 3,
            "format": "zip", "split": {"enabled": True, "bed_mm": [256, 256, 256]}}
    r = cli.post("/api/export/part", json=body)
    if r.status_code != 200:
        check("split zip for an 800 x 320 cover on a 256 bed", False, f"status {r.status_code}: {r.data[:200]!r}")
        return
    z = zipfile.ZipFile(io.BytesIO(r.data))
    tabs = sorted(n for n in z.namelist() if n.startswith("tab_"))
    asm = z.read("ASSEMBLY.txt").decode("ascii")
    lines = [ln.strip() for ln in asm.splitlines() if ln.strip().startswith("Glue tab ")]
    named = [int(m.group(1)) for m in (re.match(r"Glue tab (\d+) into the slots of pieces (\d+) and (\d+)\b", ln)
                                        for ln in lines) if m]
    four = [ln for ln in lines if re.search(r"pieces \d+ and \d+ and", ln) or "either side" in ln]
    lengthwise = "lower half" in asm or "upper half" in asm or "strip" in asm
    check("ASSEMBLY.txt: one line per tab, each with two pieces", sorted(named) == list(range(1, len(tabs) + 1))
          and not four and len(tabs) >= 4,
          f"{len(tabs)} tab files, lines for tabs {sorted(named)}, bad lines {four[:2]}, lengthwise words={lengthwise}")


# ---- 4. the Build dialog's defaults (node) -------------------------------------------------
SCRIPT = r"""
require(process.argv[1]);
window.CalibJob = { part: () => ({ views: {}, opts: {} }) };
require(process.argv[2]);
const R = window.CalibPart3D._rules, out = {};
const pad = { top: { size_mm: [817.8, 321.3] }, side: { size_mm: [798.4, 89.6] } };
let o = {}; out.padShell = R.wantsShell(pad, o); o.wall = 3; o.wall_auto = true; out.padHint = R.wallHint(o);
o = {}; out.knob = R.wantsShell({ top: { size_mm: [60, 60] }, side: { size_mm: [60, 40] } }, o);
o = {}; out.pattern = R.wantsShell({ top: { size_mm: [200, 120] }, side: { size_mm: [200, 30] }, pattern: { size_mm: [540, 400] } }, o);
o = { wall: 0 }; out.typedSolid = R.wantsShell(pad, o); out.solidHint = R.wallHint(o);
o = {}; R.wantsShell(pad, o); out.second = R.wantsShell(pad, o);
out.src = R.autoSource({ views: { top: { size_mm: [817.8, 321.3], pm_rel: 0.0207 }, side: { size_mm: [798.4, 89.6], pm_rel: 0.0043 } } }, {});
out.srcChosen = R.autoSource({ views: { top: { pm_rel: 0.0207 }, side: { pm_rel: 0.0043 } } }, { axis_source: { length: 'top' } });
out.srcClose = R.autoSource({ views: { top: { pm_rel: 0.005 }, side: { pm_rel: 0.004 } } }, {});
out.notes = R.notesHtml(['Hollow, 3 mm walls.', '⚠ The deck is 2 mm off the bed.', 'Cut 3 holes from the Hole pattern.']);
console.log(JSON.stringify(out));
"""


def test_build_rules():
    node = shutil.which("node")
    if node is None:
        print("[PASS] build dialog defaults — skipped, no node")
        return
    r = subprocess.run([node, "-e", SCRIPT, str(ROOT / "tests" / "support" / "dom_stub.js"),
                        str(ROOT / "assets" / "calib.part3d.js")], capture_output=True, text=True, timeout=60)
    try:
        o = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        check("calib.part3d.js loads in node", False, (r.stderr or r.stdout)[-400:])
        return
    check("a long flat Top+Side cover is hollow by default, with a plain hint",
          o["padShell"] is True and "Hollow cover, 3 mm walls" in o["padHint"] and "0 for solid" in o["padHint"],
          f"shell={o['padShell']}, hint={o['padHint']!r}")
    check("a small knob stays solid; a hole pattern makes it a cover; a typed 0 is kept",
          o["knob"] is False and o["pattern"] is True and o["typedSolid"] is False and "Solid block" in o["solidHint"]
          and o["second"] is False,
          f"knob={o['knob']} pattern={o['pattern']} typed0={o['typedSolid']} once={not o['second']}")
    check("the surer view sets the length: Side ±0.4% over an angled Top ±2%, unless chosen",
          o["src"] == {"length": "side"} and o["srcChosen"] == {} and o["srcClose"] == {},
          f"auto={o['src']} chosen={o['srcChosen']} close={o['srcClose']}")
    n = o["notes"]
    check("Build notes: warnings under 'To check', the rest folded under 'What was done'",
          'data-notes-check' in n and "To check" in n and "What was done (2)" in n
          and n.index("deck is 2 mm") < n.index("What was done"), n[:160])


def main():
    for t in (test_round_marker, test_small_holes, test_assembly_tabs, test_build_rules):
        try:
            t()
        except Exception as e:  # a crash is a failure of that check, the others still run
            check(t.__name__, False, f"{type(e).__name__}: {e}")
    print(f"UNIT_RESULT: {'FAIL' if _failures else 'PASS'}")
    return 1 if _failures else 0


if __name__ == "__main__":
    sys.exit(main())
