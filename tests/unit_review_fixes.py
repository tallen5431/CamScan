"""Review fixes to the split, the tray, the bed chamfer and the part request.

Every case is synthetic (exact outlines in mm, mm_per_px 1):

  * a Top-only open-top tray keeps the traced part's hand with or without a typed hole (it
    came out mirrored in Y through build_shell);
  * the automatic split tries lengthwise bands as well as crosswise cuts and keeps the
    fewest pieces: the 818 x 321 step pad with holes is split instead of refused, a 600 x 300
    bar is 6 straight pieces (it was 12 diagonal slices);
  * cuts are rounded to 0.1 mm with slack, so no planned piece "does not fit" in the ZIP;
  * joint pin holes use the profile's slip / snug fit, as typed pin holes do;
  * a tab blocked by a cross wall says so; refusals name cuts the way the dialog does and
    carry the refused cut's axis; the Lengthwise cut 1 is called that;
  * bad bed_chamfer_mm / split.pin.kind are a 400 in plain words; the work is bounded.

    python tests/unit_review_fixes.py

Prints one [PASS]/[FAIL] line per check and UNIT_RESULT: PASS|FAIL; exits non-zero on failure.
"""
import io
import math
import os
import pathlib
import sys
import tempfile
import time
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["CAMSCAN_FIT_PROFILES"] = os.path.join(tempfile.mkdtemp(prefix="camscan-rf-"), "fit_profiles.json")

_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def rect(w, h):
    return [[0, 0], [w, 0], [w, h], [0, h]]


def rrect(w, h, r, n=8):
    pts = []
    for cx, cy, a0 in ((w - r, r, -90), (w - r, h - r, 0), (r, h - r, 90), (r, r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def circle(cx, cy, d, n=48):
    return [[cx + d / 2 * math.cos(2 * math.pi * k / n), cy + d / 2 * math.sin(2 * math.pi * k / n)] for k in range(n)]


def view(points, holes=None, specs=None, h=None):
    v = {"points": points, "mm_per_px": 1.0, "image_height": h or max(p[1] for p in points)}
    if holes:
        v["holes"] = holes
    if specs:
        v["hole_specs"] = specs
    return v


def split(**kw):
    d = {"enabled": True, "bed_mm": [256, 256, 256]}
    d.update(kw)
    return d


def main():
    import app as appmod
    cli = appmod.server.test_client()

    def preview(body):
        r = cli.post("/api/export/part", json=dict(body, preview=True))
        return r.status_code, (r.get_json(silent=True) or {})

    # 1. The open-top tray keeps its hand -------------------------------------------------------
    trap = [[0, 0], [600, 0], [600, 200], [0, 380]]
    spans = {}
    for name, specs in (("plain", None), ("typed", [{"type": "clearance", "size": "M6"}])):
        b = {"views": {"top": view(trap, [circle(100, 200, 8)], specs, 380)}, "depth_mm": 40, "wall_mm": 3,
             "open_side": "top", "features": True}
        c, j = preview(b)
        res = ((j.get("preview") or {}).get("views") or {}).get("top", {}).get("result") or []
        ys = [p[1] for poly in res for p in poly if p[0] > 590]
        spans[name] = (min(ys), max(ys)) if ys else None
    ok = spans["plain"] and spans["typed"] and abs(spans["plain"][0] - spans["typed"][0]) < 3 and \
        abs(spans["plain"][1] - spans["typed"][1]) < 1 and spans["plain"][1] > 370
    check("tray: a Top-only open-top tray has the traced hand with or without a typed hole", bool(ok), str(spans))

    # 2. The automatic split: fewest pieces over crosswise and lengthwise plans --------------
    pad = {"views": {"top": view(rrect(818, 321, 20), [circle(x, 80, 8) for x in (97, 250, 409, 560, 720)])},
           "depth_mm": 40, "wall_mm": 3}
    c, j = preview(dict(pad, split=split()))
    si = (j.get("info") or {}).get("split") or {}
    ps = si.get("pieces") or []
    check("split: the 818 x 321 step pad with 5 holes on a 256 bed is split, every piece fits",
          c == 200 and si.get("ok") is True and 2 <= len(ps) <= 8 and all(p["fits_bed"] for p in ps),
          f"{c} ok={si.get('ok')} n={len(ps)} {si.get('error')}")
    labels = [x.get("label") for x in si.get("cuts") or []]
    check("split: cuts are named as the dialog shows them (Cut k / Lengthwise cut k)",
          all(lb and (lb.startswith("Cut ") or lb.startswith("Lengthwise cut ")) for lb in labels), str(labels))
    for w, h, want in ((600, 300, 6), (700, 280, 6)):
        c, j = preview({"views": {"top": view(rect(w, h))}, "depth_mm": 10, "split": split()})
        si = (j.get("info") or {}).get("split") or {}
        ps = si.get("pieces") or []
        straight = all(p.get("rotate_deg") in (0, 0.0, 90, 90.0) for p in ps)
        check(f"split: a {w} x {h} bar is {want} straight pieces (not a row of diagonal slices)",
              si.get("ok") is True and len(ps) == want and straight and all(p["fits_bed"] for p in ps),
              f"n={len(ps)} turns={[p.get('rotate_deg') for p in ps]}")

    # 3. Rounded cuts with slack; the ZIP agrees the pieces fit --------------------------------
    ring = {"views": {"top": view(rect(500, 200), [rect(400, 100)])}, "depth_mm": 20}
    c, j = preview(dict(ring, split=split()))
    si = (j.get("info") or {}).get("split") or {}
    cuts = [x["at_mm"] for x in si.get("cuts") or []]
    check("split: automatic cuts are whole tenths of a mm",
          cuts and all(abs(x * 10 - round(x * 10)) < 1e-6 for x in cuts), str(cuts))
    r = cli.post("/api/export/part", json=dict(ring, format="zip", split=split()))
    info = {}
    if r.status_code == 200:
        import json as _json
        info = (_json.loads(r.headers.get("X-CamScan-Info") or "{}").get("split") or {})
    bad = [w for w in info.get("warnings") or [] if "does not fit" in w]
    check("split: no planned piece is reported 'does not fit the bed' in the ZIP",
          r.status_code == 200 and not bad and all(p[4] for p in info.get("pieces") or []),
          f"{r.status_code} {bad} {info.get('pieces')}")
    Lpart = {"views": {"top": view([[0, 0], [700, 0], [700, 80], [80, 80], [80, 300], [0, 300]])}, "depth_mm": 20}
    c, j = preview(dict(Lpart, split=split()))
    si = (j.get("info") or {}).get("split") or {}
    cuts = [x["at_mm"] for x in si.get("cuts") or []]
    check("split: an L-shaped part's cuts are rounded too", si.get("ok") and cuts and
          all(abs(x * 10 - round(x * 10)) < 1e-6 for x in cuts), f"{cuts} {si.get('error')}")
    if r.status_code == 200:
        z = zipfile.ZipFile(io.BytesIO(r.data))
        asm = z.read("ASSEMBLY.txt").decode("ascii")
        long_nums = [t for t in asm.replace(",", " ").split() if "." in t and len(t.split(".")[-1].rstrip(").:;")) > 1
                     and t.replace(".", "").rstrip(").:;").isdigit() and t != "1.75"]
        check("ASSEMBLY.txt: sizes to 0.1 mm", not long_nums, str(long_nums[:5]))

    # 4. Joint pin holes from the profile's fits ------------------------------------------------
    prof = {"hole_comp_mm": 0.5, "slip_mm": 0.25, "snug_mm": 0.1}
    bar = {"views": {"top": view(rect(400, 40))}, "depth_mm": 20, "fit_profile": prof}
    c, j = preview(dict(bar, split=split(joint="pins", pin={"kind": "steel", "d_mm": 4})))
    hd = (((j.get("info") or {}).get("split") or {}).get("pins") or {}).get("hole_d_mm")
    check("pins: a 4 mm steel dowel's joint hole is 4 + the profile's snug fit (4.1), no hole comp",
          hd is not None and abs(hd - 4.1) < 1e-6, str(hd))
    c, j = preview(dict(bar, split=split(joint="pins")))
    hd = (((j.get("info") or {}).get("split") or {}).get("pins") or {}).get("hole_d_mm")
    check("pins: a filament pin's joint hole is 1.75 + the profile's slip fit (2.0)",
          hd is not None and abs(hd - 2.0) < 1e-6, str(hd))

    # 5. A tab blocked by a cross wall says so ----------------------------------------------------
    Lcover = {"views": {"top": view([[0, 0], [700, 0], [700, 80], [80, 80], [80, 300], [0, 300]])},
              "depth_mm": 40, "wall_mm": 3}
    c, j = preview(dict(Lcover, split=split(auto=False, cuts=[{"axis": "x", "at_mm": 55}, {"axis": "x", "at_mm": 300},
                                                              {"axis": "x", "at_mm": 520}])))
    ws = ((j.get("info") or {}).get("split") or {}).get("warnings") or []
    check("split: a cut whose tab runs into a cross wall says 'cross wall' (not 'too thin')",
          any("cross wall" in w for w in ws) and not any("too thin" in w for w in ws), str(ws[:3]))

    # 6. Refusals name the cut as the dialog does, and carry its axis ------------------------
    cover = {"views": {"top": view(rect(800, 170), [circle(400, 85, 13.2)])}, "depth_mm": 86, "wall_mm": 3}
    cuts = [{"axis": "x", "at_mm": 85.5}, {"axis": "x", "at_mm": 300}, {"axis": "x", "at_mm": 600},
            {"axis": "y", "at_mm": 87}]
    c, j = preview(dict(cover, split=split(auto=False, cuts=cuts)))
    si = (j.get("info") or {}).get("split") or {}
    rf = si.get("refused") or {}
    check("split: a lengthwise cut through a hole is refused as 'Lengthwise cut 1', axis y, at 87",
          si.get("ok") is False and (si.get("error") or "").startswith("Lengthwise cut 1 at 87 mm")
          and rf.get("axis") == "y" and rf.get("at_mm") == 87, f"{si.get('error')} {rf}")

    # 7. Bad input is a 400 in plain words --------------------------------------------------------
    base = {"views": {"top": view(rect(100, 40))}, "depth_mm": 10, "format": "stl"}
    nan_body = ('{"views": {"top": {"points": [[0,0],[100,0],[100,40],[0,40]], "mm_per_px": 1, '
                '"image_height": 40}}, "depth_mm": 10, "format": "stl", "bed_chamfer_mm": NaN}')
    for what in ("a list", "NaN", "text"):
        if what == "NaN":
            r = cli.post("/api/export/part", data=nan_body, content_type="application/json")
        else:
            r = cli.post("/api/export/part", json=dict(base, bed_chamfer_mm=[1] if what == "a list" else "abc"))
        txt = r.get_data(as_text=True)
        check(f"request: bed_chamfer_mm {what} is a 400 in plain words",
              r.status_code == 400 and "bed_chamfer_mm must be a number of mm" in txt, f"{r.status_code} {txt[:120]}")
    for k, v in (("pin kind a list", {"pin": {"kind": ["steel"]}}), ("joint a list", {"joint": ["pins"]})):
        r = cli.post("/api/export/part", json=dict(base, preview=True, split=split(**v)))
        txt = r.get_data(as_text=True)
        check(f"request: split {k} is a 400 in plain words", r.status_code == 400 and "unhashable" not in txt
              and "split." in txt, f"{r.status_code} {txt[:120]}")

    # 8. The work is bounded ------------------------------------------------------------------------
    t0 = time.time()
    c, j = preview({"views": {"top": view(rrect(4000, 2000, 50))}, "depth_mm": 86, "wall_mm": 3,
                    "split": split(auto=False, bed_mm=[1000, 1000, 1000],
                                   cuts=[{"axis": "y", "at_mm": y} for y in (400, 800, 1200, 1600)] +
                                   [{"axis": "x", "at_mm": 2000}])})
    dt = time.time() - t0
    si = (j.get("info") or {}).get("split") or {}
    check("bounds: a 4 x 2 m split is refused in plain words, quickly", c == 200 and si.get("ok") is False
          and "splitting takes parts up to" in (si.get("error") or "") and dt < 20, f"{dt:.1f}s {si.get('error')}")
    t0 = time.time()
    c, j = preview({"views": {"top": view(rrect(2400, 170, 20))}, "depth_mm": 86, "wall_mm": 3,
                    "split": split(auto=False, cuts=[{"axis": "y", "at_mm": 56}, {"axis": "y", "at_mm": 113}] +
                                   [{"axis": "x", "at_mm": x} for x in (600, 1200, 1800)])})
    dt = time.time() - t0
    check("bounds: a 2.4 m cover with 2 lengthwise + 3 cross cuts previews in under 12 s",
          c == 200 and dt < 12, f"{c} {dt:.1f}s")

    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    if _failures:
        print("Failed: " + ", ".join(_failures))
        sys.exit(1)


if __name__ == "__main__":
    main()
