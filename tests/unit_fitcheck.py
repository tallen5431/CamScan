"""Fit profiles, the fit coupon, fit checks (PDF / SVG / hole plate) and STEP/OBJ from Extrude.

Fit is where the time goes on a custom car part: a test part went to the customer only to check
that the holes met the truck's steel step. So the hole pattern of a view can be printed 1:1 on
paper (tiled when it is bigger than the sheet) or as a thin plate, and each printer keeps a fit
profile measured on a test coupon. Every check here uses synthetic parts:
  - profiles: round-trip through the file, partial updates, delete, a corrupt file, junk is a
    400, the 21st profile is a 422;
  - the coupon: watertight, its bar exactly 100.0 mm long and 10.0 mm tall, 6 + 7 holes at
    pin + 0.0..0.5 and peg + 0.0..0.6 mm, on a 180 mm bed; junk sizes are a 400;
  - the PDF: parses (xref offsets point at their objects), hole circles at the right place and
    size in points (read back from its own content stream), the 100 mm bar on every page,
    mirror flips it, a 700 mm pattern tiles onto 3 A4 pages, a big one onto A1 A2 B1 B2;
  - the SVG: width and height in mm, holes at their coordinates, slots as slots;
  - the hole plate: watertight, plate_mm thick, one hole per feature at d_cut and its centre,
    a bed warning, shrink; a raised number beside each hole (0.8 mm strokes, 0.6 mm proud, never
    over a hole), the one-barbed arrow on hole 1; mirror: the back face's plate (x = -u, its
    arrow turned half round, its numbers still readable), named -mirrored; numbers: false; the
    body's bed chamfer; a Side flipped end for end gives the face the photo saw, as the PDF;
  - /api/fitcheck: 422 when the view has no holes or the part cannot be built, 400 for junk;
  - /api/export/stl format step / obj parse, and a cover comes Z up for CAD.

    python tests/unit_fitcheck.py
"""
import json
import math
import os
import pathlib
import re
import struct
import sys
import tempfile
import xml.etree.ElementTree as ET

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_failures = []
TMP = tempfile.mkdtemp(prefix="camscan_fit_")
os.environ["CAMSCAN_FIT_PROFILES"] = os.path.join(TMP, "data", "fit_profiles.json")
PT = 72.0 / 25.4


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def circ(cx, cy, r, n=72):
    return [[cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)] for k in range(n)]


def rect(w, h, x=0.0, y=0.0):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def read_stl(data: bytes) -> np.ndarray:
    n = struct.unpack("<I", data[80:84])[0]
    assert len(data) == 84 + 50 * n, "STL length"
    out = np.empty((n, 3, 3), np.float64)
    for i in range(n):
        v = struct.unpack("<12f", data[84 + 50 * i: 84 + 50 * i + 48])
        out[i] = np.asarray(v[3:], float).reshape(3, 3)
    return out


def as_man(tris):
    import manifold3d as mf
    m = mf.Mesh(vert_properties=np.asarray(tris, np.float32).reshape(-1, 3),
                tri_verts=np.arange(len(tris) * 3, dtype=np.uint32).reshape(-1, 3))
    merged = m.merge()
    return mf.Manifold(merged if isinstance(merged, mf.Mesh) else m)


def rings_at(man, z):
    """[(signed area, centroid, equal-area d, extent)] of every ring in the slice at z."""
    out = []
    for poly in man.slice(z).to_polygons():
        p = np.asarray(poly, float)
        x, y = p[:, 0], p[:, 1]
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        cr = x * y2 - x2 * y
        ar = cr.sum() / 2.0
        if abs(ar) < 1e-9:
            continue
        cen = np.array([((x + x2) * cr).sum() / (6 * ar), ((y + y2) * cr).sum() / (6 * ar)])
        out.append((ar, cen, 2 * math.sqrt(abs(ar) / math.pi), np.ptp(p, axis=0)))
    return out


# --- PDF reading: just enough to check our own files ------------------------------------------
def pdf_pages(data: bytes):
    """The uncompressed content stream of each page, in page order, after checking the xref."""
    text = data.decode("latin-1")
    m = re.search(r"startxref\s+(\d+)\s+%%EOF", text)
    assert m, "no startxref"
    xref = int(m.group(1))
    assert text[xref:xref + 4] == "xref", "startxref does not point at the xref"
    lines = text[xref:].split("\n")
    count = int(lines[1].split()[1])
    offsets = {}
    for k in range(1, count):
        off, _gen, flag = lines[2 + k].split()[:3]
        if flag == "n":
            offsets[k] = int(off)
            assert text[int(off):].startswith(f"{k} 0 obj"), f"xref entry {k} is off"

    def obj(k):
        s = text[offsets[k]:]
        return s[:s.index("endobj")]

    kids = re.search(r"/Kids \[([^\]]*)\]", obj(2)).group(1)
    pages = []
    for ref in re.findall(r"(\d+) 0 R", kids):
        page = obj(int(ref))
        content = int(re.search(r"/Contents (\d+) 0 R", page).group(1))
        s = obj(content)
        n = int(re.search(r"/Length (\d+)", s).group(1))
        start = s.index("stream\n") + len("stream\n")
        pages.append(s[start:start + n])
    return pages


def pdf_circles(stream: str):
    """(cx, cy, r) of every circle drawn as 'x y m' and four Bezier 'c's."""
    toks = stream.split("\n")
    out = []
    for i, t in enumerate(toks):
        p = t.split()
        if len(p) == 3 and p[2] == "m" and i + 4 < len(toks) and all(
                toks[i + j].split()[6:7] == ["c"] for j in range(1, 5)):
            x0, y0 = float(p[0]), float(p[1])
            top = [float(v) for v in toks[i + 1].split()[4:6]]
            r = top[1] - y0
            out.append((x0 - r, y0, r))
    return out


def pdf_rects(stream: str):
    return [tuple(float(v) for v in m.groups()) for m in
            re.finditer(r"(-?[\d.]+) (-?[\d.]+) (-?[\d.]+) (-?[\d.]+) re S", stream)]


def main():
    import app as appmod
    import fit_profile as FP
    import fitcheck as FC
    from solid_export import mesh_report
    cli = appmod.server.test_client()

    # --- 1. profiles -----------------------------------------------------------------------------
    j = cli.get("/api/fit/profiles").get_json() or {}
    d = (j.get("profiles") or {}).get("Default") or {}
    check("GET /api/fit/profiles: a built-in Default (0.2 comp, slip 0.4, snug 0.2, press 0, bed 256) is active",
          j.get("ok") is True and j.get("active") == "Default" and d.get("hole_comp_mm") == 0.2
          and d.get("slip_mm") == 0.4 and d.get("snug_mm") == 0.2 and d.get("press_mm") == 0.0
          and d.get("shrink_xy_pct") == 0.0 and d.get("bed_mm") == [256.0, 256.0, 256.0], json.dumps(j)[:300])
    prof = {"printer": "Test printer", "material": "ASA", "hole_comp_mm": 0.25, "slip_mm": 0.45,
            "snug_mm": 0.25, "press_mm": 0.05, "shrink_xy_pct": 0.7, "shrink_z_pct": 0.4,
            "bed_mm": [220, 220, 250]}
    r = cli.post("/api/fit/profiles", json={"name": "ASA box", "profile": prof, "active": True})
    j = r.get_json() or {}
    got = (j.get("profiles") or {}).get("ASA box") or {}
    check("POST saves a profile and makes it active",
          r.status_code == 200 and j.get("active") == "ASA box"
          and all(got.get(k) == (v if k != "bed_mm" else [220.0, 220.0, 250.0]) for k, v in prof.items())
          and isinstance(got.get("updated"), str), json.dumps(j)[:400])
    disk = json.load(open(os.environ["CAMSCAN_FIT_PROFILES"]))
    check("it is on disk in data/fit_profiles.json (data/ created), with no temp files left over",
          disk.get("active") == "ASA box" and "ASA box" in disk.get("profiles", {})
          and os.listdir(os.path.dirname(os.environ["CAMSCAN_FIT_PROFILES"])) == ["fit_profiles.json"])
    j2 = cli.get("/api/fit/profiles").get_json()
    check("GET round-trips it", j2["profiles"]["ASA box"] == got and j2["active"] == "ASA box")
    r = cli.post("/api/fit/profiles", json={"name": "ASA box", "profile": {"hole_comp_mm": 0.3}})
    g = r.get_json()["profiles"]["ASA box"]
    check("a partial update keeps the other fields and the active choice",
          r.status_code == 200 and g["hole_comp_mm"] == 0.3 and g["material"] == "ASA"
          and g["bed_mm"] == [220.0, 220.0, 250.0] and r.get_json()["active"] == "ASA box")
    check("active_profile() reads the active one", FP.active_profile()[0] == "ASA box")
    junk = {
        "no name": {"profile": prof},
        "name not text": {"name": 5, "profile": prof},
        "blank name": {"name": "  ", "profile": prof},
        "name too long": {"name": "x" * 41, "profile": prof},
        "profile not object": {"name": "a", "profile": [1]},
        "comp too big": {"name": "a", "profile": {"hole_comp_mm": 1.6}},
        "comp too small": {"name": "a", "profile": {"hole_comp_mm": -0.6}},
        "comp text": {"name": "a", "profile": {"hole_comp_mm": "abc"}},
        "comp bool": {"name": "a", "profile": {"hole_comp_mm": True}},
        "slip negative": {"name": "a", "profile": {"slip_mm": -0.1}},
        "press too big": {"name": "a", "profile": {"press_mm": 2}},
        "shrink too big": {"name": "a", "profile": {"shrink_xy_pct": 3.5}},
        "shrink z junk": {"name": "a", "profile": {"shrink_z_pct": None}},
        "bed short": {"name": "a", "profile": {"bed_mm": [200, 200]}},
        "bed tiny": {"name": "a", "profile": {"bed_mm": [20, 200, 200]}},
        "bed huge": {"name": "a", "profile": {"bed_mm": [200, 200, 2000]}},
        "printer not text": {"name": "a", "profile": {"printer": 7}},
        "printer too long": {"name": "a", "profile": {"printer": "p" * 61}},
        "active junk": {"name": "a", "profile": prof, "active": "yes"},
        "unknown, no profile": {"name": "nobody", "active": True},
        "delete unknown": {"name": "nobody", "delete": True},
    }
    codes = {k: cli.post("/api/fit/profiles", json=v).status_code for k, v in junk.items()}
    codes["NaN"] = cli.post("/api/fit/profiles", data='{"name":"a","profile":{"hole_comp_mm":NaN}}',
                            content_type="application/json").status_code
    codes["Infinity"] = cli.post("/api/fit/profiles", data='{"name":"a","profile":{"bed_mm":[Infinity,1,1]}}',
                                 content_type="application/json").status_code
    codes["not json"] = cli.post("/api/fit/profiles", data="hello", content_type="text/plain").status_code
    check("junk profiles are a 400 with nothing saved", all(c == 400 for c in codes.values())
          and "a" not in cli.get("/api/fit/profiles").get_json()["profiles"],
          str({k: c for k, c in codes.items() if c != 400}))
    for k in range(18):
        r = cli.post("/api/fit/profiles", json={"name": f"P{k}", "profile": {"hole_comp_mm": 0.1}})
    n = len(cli.get("/api/fit/profiles").get_json()["profiles"])
    r21 = cli.post("/api/fit/profiles", json={"name": "one too many", "profile": {}})
    r_upd = cli.post("/api/fit/profiles", json={"name": "P3", "profile": {"slip_mm": 0.5}})
    check("20 profiles at most: the 21st is a 422 with a reason, an update still works",
          n == 20 and r21.status_code == 422 and "20" in (r21.get_json() or {}).get("error", "")
          and r_upd.status_code == 200, f"{n} {r21.status_code} {r_upd.status_code}")
    r = cli.post("/api/fit/profiles", json={"name": "ASA box", "delete": True})
    j = r.get_json()
    check("deleting the active profile makes Default active again",
          r.status_code == 200 and j["active"] == "Default" and "ASA box" not in j["profiles"])
    cli.post("/api/fit/profiles", json={"name": "P4", "active": True})
    check("an existing profile can be made active by name alone",
          cli.get("/api/fit/profiles").get_json()["active"] == "P4")
    with open(os.environ["CAMSCAN_FIT_PROFILES"], "w") as f:
        f.write("{not json")
    j = cli.get("/api/fit/profiles")
    check("a corrupt file reads as just the Default, never a 500",
          j.status_code == 200 and list(j.get_json()["profiles"]) == ["Default"])
    with open(os.environ["CAMSCAN_FIT_PROFILES"], "w") as f:
        json.dump({"active": "Bad", "profiles": {"Bad": {"hole_comp_mm": 99}, "Good": {"slip_mm": 0.3}}}, f)
    j = cli.get("/api/fit/profiles").get_json()
    check("a stored profile out of range is dropped, the rest kept",
          set(j["profiles"]) == {"Default", "Good"} and j["active"] == "Default")

    # --- 2. the coupon ---------------------------------------------------------------------------
    r = cli.post("/api/fit/coupon", json={})
    tris = read_stl(r.data) if r.status_code == 200 else np.zeros((0, 3, 3))
    rep = mesh_report(tris)
    check("POST /api/fit/coupon: a watertight STL", r.status_code == 200 and rep["watertight"] and rep["oriented"]
          and rep["volume_mm3"] > 0, f"{r.status_code} {rep}")
    v = tris.reshape(-1, 3)
    bar = v[v[:, 1] <= 10.0 + 1e-6]
    check("the bar is exactly 100.0 mm long and 10.0 mm tall",
          len(bar) and abs(bar[:, 0].min() - 0.0) < 1e-4 and abs(bar[:, 0].max() - 100.0) < 1e-4
          and abs(bar[:, 2].max() - 10.0) < 1e-4 and abs(bar[:, 1].min()) < 1e-4,
          f"{bar[:, 0].min()} {bar[:, 0].max()} {bar[:, 2].max()}")
    m = as_man(tris)
    holes = sorted([x for x in rings_at(m, 2.5) if x[0] < 0], key=lambda x: (round(x[1][1]), x[1][0]))
    want = [5.0 + 0.1 * k for k in range(6)] + [8.0 + 0.1 * k for k in range(7)]
    check("13 holes: 5.0..5.5 mm in one row, 8.0..8.6 mm in the other, each to 0.01 mm",
          len(holes) == 13 and all(abs(h[2] - w) < 0.01 for h, w in zip(holes, want)),
          str([round(h[2], 3) for h in holes]))
    lo, hi = v.min(axis=0), v.max(axis=0)
    check("it fits a 180 x 180 bed, flat on it", hi[0] - lo[0] <= 180 and hi[1] - lo[1] <= 180 and abs(lo[2]) < 1e-6,
          str((hi - lo).round(2).tolist()))
    leg = json.loads(r.headers.get("X-CamScan-Legend") or "{}")
    check("the legend header says what each notch means",
          [h["notches"] for h in leg.get("pin_holes", {}).get("holes", [])] == list(range(6))
          and [h["offset_mm"] for h in leg["peg_holes"]["holes"]] == [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
          and leg["bar"]["length_mm"] == 100.0 and "notch" in leg.get("notches", ""), json.dumps(leg)[:300])
    pieces = len(m.decompose())
    check("two bodies: the coupon and the loose peg", pieces == 2, str(pieces))
    peg = v[v[:, 2] > 5.0 + 1e-6]
    peg = peg[peg[:, 1] > 20]
    check("the peg is 8 mm across and 15 mm tall",
          abs(np.ptp(peg[:, 0]) - 8.0) < 0.05 and abs(peg[:, 2].max() - 15.0) < 1e-4, f"{np.ptp(peg[:, 0])}")
    r = cli.post("/api/fit/coupon", json={"pin_mm": 12, "peg_mm": 16})
    t2 = read_stl(r.data) if r.status_code == 200 else np.zeros((0, 3, 3))
    ext = np.ptp(t2.reshape(-1, 3), axis=0) if len(t2) else [999, 999, 999]
    check("the largest coupon (pin 12, peg 16) still fits 180 x 180 and is watertight",
          r.status_code == 200 and ext[0] <= 180 and ext[1] <= 180 and mesh_report(t2)["watertight"], str(ext))
    codes = {k: cli.post("/api/fit/coupon", json=b).status_code for k, b in {
        "pin small": {"pin_mm": 2.9}, "pin big": {"pin_mm": 12.5}, "pin text": {"pin_mm": "five"},
        "peg big": {"peg_mm": 20}, "peg list": {"peg_mm": [8]}, "pin bool": {"pin_mm": True}}.items()}
    codes["Infinity"] = cli.post("/api/fit/coupon", data='{"pin_mm":Infinity}', content_type="application/json").status_code
    check("junk coupon sizes are a 400", all(c == 400 for c in codes.values()), str(codes))

    # --- 3. fit checks: the request -----------------------------------------------------------
    os.unlink(os.environ["CAMSCAN_FIT_PROFILES"])
    TOP = {"points": rect(100, 60)}
    hv = dict(TOP, holes=[circ(20, 30, 2.3), circ(70, 30, 2.6), circ(50, 12, 2.0)],
              hole_specs=[{"type": "clearance", "size": "M4"},
                          {"type": "plain", "d_mm": 5.0, "slot": {"dir": "u", "travel_mm": 4}},
                          None])

    def fit(views, fc, **kw):
        return cli.post("/api/fitcheck", json=dict({"views": views, "depth_mm": 10, "fitcheck": fc}, **kw))

    r = fit({"top": hv}, {"view": "top", "kind": "pdf"})
    check("POST /api/fitcheck kind pdf: a PDF file", r.status_code == 200 and r.data.startswith(b"%PDF-1.")
          and r.data.rstrip().endswith(b"%%EOF") and r.mimetype == "application/pdf", f"{r.status_code} {r.data[:80]}")
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    pages = pdf_pages(r.data)
    check("it parses: the xref points at every object, one page", len(pages) == 1 and info.get("pages") == 1)
    cs = pdf_circles(pages[0])
    # Expected: hole 1 M4 4.5 mm at (20, 30); hole 2 slot (drawn as a polygon, not a circle);
    # hole 3 traced, 4.0 mm (equal-area of the 72-gon) at (50, 12).
    d3 = 2 * math.sqrt(72 * 0.5 * 2.0 ** 2 * math.sin(2 * math.pi / 72) / math.pi)
    c1 = [c for c in cs if abs(c[2] - 2.25 * PT) < 0.01]
    c3 = [c for c in cs if abs(c[2] - d3 / 2 * PT) < 0.01]
    ok = len(c1) == 1 and len(c3) == 1
    if ok:
        dx, dy = c3[0][0] - c1[0][0], c3[0][1] - c1[0][1]
        ok = abs(dx - 30 * PT) < 0.01 and abs(dy - (-18) * PT) < 0.01
    check("hole circles at d_cut, 30 mm and -18 mm apart in points (u right, v up)", ok, str(cs))
    bars = [rr for rr in pdf_rects(pages[0]) if abs(rr[2] - 100 * PT) < 0.002 and abs(rr[3] - 4 * PT) < 0.002]
    inch = [rr for rr in pdf_rects(pages[0]) if abs(rr[2] - 25.4 * PT) < 0.002]
    check("a 100 mm check bar (283.465 pt) and a 1-inch bar", len(bars) == 1 and len(inch) == 1)
    check("the page says how to print it, and labels each hole",
          "(Print at 100% \\(Actual size\\). The bar must measure 100 mm.) Tj" in pages[0]
          and "(M4 clearance 4.5 mm) Tj" in pages[0] and "(5 mm hole, slotted 4 mm) Tj" in pages[0]
          and "(1) Tj" in pages[0] and "(3) Tj" in pages[0])
    mb = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", r.data)
    check("A4 portrait page (595.276 x 841.89 pt)", mb and abs(float(mb.group(1)) - 595.276) < 0.01
          and abs(float(mb.group(2)) - 841.89) < 0.01)
    r = fit({"top": hv}, {"view": "top", "kind": "pdf", "mirror": True, "paper": "letter", "title": "Step pad (left)",
                          "job": "J-42"})
    pm = pdf_pages(r.data)[0]
    cm = pdf_circles(pm)
    m1 = [c for c in cm if abs(c[2] - 2.25 * PT) < 0.01]
    m3 = [c for c in cm if abs(c[2] - d3 / 2 * PT) < 0.01]
    check("mirror flips u: hole 3 is now 30 mm to the LEFT of hole 1; Letter size; title with brackets escaped",
          r.status_code == 200 and len(m1) == 1 and len(m3) == 1 and abs((m3[0][0] - m1[0][0]) + 30 * PT) < 0.01
          and abs((m3[0][1] - m1[0][1]) + 18 * PT) < 0.01 and b"/MediaBox [0 0 612 792]" in r.data
          and "Step pad \\(left\\) - J-42" in pm and "Mirrored" in pm)

    # --- 4. tiling ---------------------------------------------------------------------------------
    long_v = {"points": rect(700, 60), "holes": [circ(20, 30, 3), circ(350, 30, 3), circ(680, 30, 3)]}
    r = fit({"top": long_v}, {"view": "top", "kind": "pdf", "paper": "a4"})
    pg = pdf_pages(r.data) if r.status_code == 200 else []
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    # 712 x 72 mm with the label pad: landscape A4 has a 277 x 146 mm area, 267 mm a step after the
    # 10 mm overlap: ceil((712 - 277) / 267) + 1 = 3 pages (portrait would take 4).
    check("a 700 mm pattern tiles onto 3 landscape A4 pages, A1 A2 A3",
          len(pg) == 3 and info.get("labels") == ["A1", "A2", "A3"] and info.get("landscape") is True
          and b"/MediaBox [0 0 841.89 595.276]" in r.data, f"{r.status_code} {info}")
    check("every page has the 100 mm bar, the print note and its page label",
          all(len([rr for rr in pdf_rects(p) if abs(rr[2] - 100 * PT) < 0.002]) == 1
              and "The bar must measure 100 mm." in p and f"(Page A{k + 1} \\({k + 1} of 3\\)) Tj" in p
              for k, p in enumerate(pg)))
    holes_seen = [[c for c in pdf_circles(p) if abs(c[2] - 3.0 * PT) < 0.05] for p in pg]
    # Every hole on some page, at its place: page 1's area starts at the drawing's left edge
    # (u = -6, the pad) at 10 mm from the paper's edge.
    ok = sum(len(h) for h in holes_seen) >= 3 and len(holes_seen[0]) >= 1 \
        and abs(holes_seen[0][0][0] - (10 + 26) * PT) < 0.05
    if ok:
        # page 2 starts 267 mm further right: hole 2 at u = 350 is at 10 + 356 - 267 = 99 mm
        ok = any(abs(c[0] - 99 * PT) < 0.05 for c in holes_seen[1])
    check("each hole is on its page at the right place (pages step 267 mm: area less the 10 mm overlap)", ok,
          str([[round(c[0] / PT, 2) for c in h] for h in holes_seen]))
    regs = [[c for c in pdf_circles(p) if abs(c[2] - 2.5 * PT) < 0.01] for p in pg]
    check("registration marks in each overlap, printed on both pages of it",
          len(regs[0]) == 2 and len(regs[1]) == 4 and len(regs[2]) == 2, str([len(x) for x in regs]))
    check("a page map on tiled pages", all("(Page map) Tj" in p for p in pg))
    big = {"points": rect(300, 250), "holes": [circ(10, 10, 3), circ(290, 240, 3)]}
    r = fit({"top": big}, {"view": "top", "kind": "pdf"})
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    # 312 x 262: portrait 190 x 233 area -> 2 x 2 = 4; landscape 277 x 146 -> 2 x 2 = 4: portrait wins the tie.
    check("a 300 x 250 mm part: 4 portrait pages A1 A2 B1 B2",
          r.status_code == 200 and len(pdf_pages(r.data)) == 4 and info.get("labels") == ["A1", "A2", "B1", "B2"]
          and info.get("landscape") is False, str(info))
    check("tile_plan agrees: one A4 page holds a 190 x 233 mm drawing, not 191",
          FC.tile_plan(190, 233, "a4")["cols"] * FC.tile_plan(190, 233, "a4")["rows"] == 1
          and FC.tile_plan(191, 140, "a4")["landscape"] is True)

    # --- 5. SVG -----------------------------------------------------------------------------------
    r = fit({"top": hv}, {"view": "top", "kind": "svg"})
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    ok = r.status_code == 200 and r.mimetype == "image/svg+xml"
    root = ET.fromstring(r.data) if ok else None
    ns = "{http://www.w3.org/2000/svg}"
    if ok:
        w, h = root.get("width"), root.get("height")
        vb = [float(x) for x in root.get("viewBox").split()]
        ok = w.endswith("mm") and h.endswith("mm") and abs(float(w[:-2]) - vb[2]) < 1e-6 and abs(float(h[:-2]) - vb[3]) < 1e-6
    check("SVG: width and height in mm, a viewBox in mm", ok, f"{r.status_code} {root.attrib if root is not None else ''}")
    ox, top = info.get("origin_mm", [0, 0])
    circles = {c.get("data-n"): c for c in root.iter(ns + "circle")} if root is not None else {}
    rects = [e for e in root.iter(ns + "rect") if e.get("class") == "hole"] if root is not None else []
    ok = set(circles) == {"1", "3"} and len(rects) == 1
    if ok:
        c1, c3 = circles["1"], circles["3"]
        ok = (abs(float(c1.get("cx")) - ox - 20) < 1e-3 and abs(top - float(c1.get("cy")) - 30) < 1e-3
              and abs(float(c1.get("r")) - 2.25) < 1e-3 and abs(float(c3.get("cx")) - ox - 50) < 1e-3
              and abs(top - float(c3.get("cy")) - 12) < 1e-3)
        s = rects[0]
        ok = ok and abs(float(s.get("width")) - 9.0) < 1e-3 and abs(float(s.get("height")) - 5.0) < 1e-3 \
            and abs(float(s.get("x")) + 4.5 - ox - 70) < 1e-3
    check("SVG holes at their (u, v) in mm (y down), the slot as a 9 x 5 mm rounded rect", ok)
    bar = [e for e in root.iter(ns + "rect") if e.get("width") == "100"] if root is not None else []
    check("SVG has the 100 mm check bar", len(bar) == 1)

    # --- 6. the hole plate ----------------------------------------------------------------------
    r = fit({"top": hv}, {"view": "top", "kind": "plate", "plate_mm": 2.5})
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    tris = read_stl(r.data) if r.status_code == 200 else np.zeros((0, 3, 3))
    rep = mesh_report(tris)
    # 2.5 mm of plate, and the hole numbers standing 0.6 mm proud of it.
    check("kind plate: a watertight STL, 2.5 mm thick (+0.6 mm numbers), one piece",
          r.status_code == 200 and rep["watertight"] and rep["oriented"] and info.get("pieces") == 1
          and abs(tris.reshape(-1, 3)[:, 2].max() - 3.1) < 1e-4 and info.get("numbers") is True,
          f"{r.status_code} {rep} {info}")
    pm = as_man(tris)
    inner = [x for x in rings_at(pm, 1.2) if x[0] < 0]
    want = {(20.0, 30.0): 4.5, (70.0, 30.0): None, (50.0, 12.0): d3}
    ok = len(inner) == 3
    for (u, vv), dd in want.items():
        hit = [x for x in inner if np.hypot(x[1][0] - u, x[1][1] - vv) < 0.02]
        ok = ok and len(hit) == 1
        if ok and dd is not None:
            ok = abs(hit[0][2] - dd) < 0.03
        if ok and dd is None:
            ok = abs(hit[0][3][0] - 9.0) < 0.02 and abs(hit[0][3][1] - 5.0) < 0.02
    check("one hole per feature, at its centre and d_cut (the slot 9 x 5 mm)", ok,
          str([(x[1].round(2).tolist(), round(x[2], 3), x[3].round(2).tolist()) for x in inner]))
    outer = [x for x in rings_at(pm, 1.2) if x[0] > 0]
    check("the rings are joined into one outline (bars along a spanning tree)", len(outer) == 1 and info.get("bars") == 2)
    cli.post("/api/fit/profiles", json={"name": "Tiny bed", "profile": {"bed_mm": [50, 50, 50]}, "active": True})
    r = fit({"top": hv}, {"view": "top", "kind": "plate"})
    info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    check("a plate bigger than the active profile's bed is warned about in the header",
          r.status_code == 200 and any("bed" in w for w in info.get("warnings", [])), json.dumps(info)[:300])
    r = fit({"top": hv}, {"view": "top", "kind": "plate", "numbers": False},
            fit_profile={"shrink_xy_pct": 1.0, "shrink_z_pct": 0.5})
    ts = read_stl(r.data) if r.status_code == 200 else np.zeros((1, 3, 3))
    check("the body's fit_profile shrink scales the plate (z 2.0 -> 2.01)",
          abs(ts.reshape(-1, 3)[:, 2].max() - 2.01) < 1e-5, str(ts.reshape(-1, 3)[:, 2].max()))

    # --- 6b. the plate's numbers, which face is up, the mirrored plate, the bed chamfer ----------
    # A customer holding the plate against the truck's step has to say which hole is off, and
    # has to hold the plate the right way round; the back face's plate is the mirror image.
    import manifold3d as mf
    import fitcheck as FCm

    def plate_of(fc, **kw):
        rr = fit({"top": hv}, dict({"view": "top", "kind": "plate"}, **fc), **kw)
        inf = json.loads(rr.headers.get("X-CamScan-Info") or "{}")
        return rr, inf, (as_man(read_stl(rr.data)) if rr.status_code == 200 else None)

    def digit_pieces(man, top):
        return [mf.CrossSection([p]) for p in man.slice(top + FCm.DIGIT_RAISE / 2).to_polygons()]

    r, info, pm = plate_of({})
    dg = digit_pieces(pm, 2.0)
    one = min(dg, key=lambda c: c.area()) if dg else None
    ob = one.bounds() if one is not None else (0, 0, 0, 0)
    ocx, ocy = (ob[0] + ob[2]) / 2.0, (ob[1] + ob[3]) / 2.0
    check("the plate carries a raised number per hole: 3 digits 0.6 mm proud, the '1' a single 0.8 x 5 mm "
          "stroke next to hole 1",
          len(dg) == 3 and abs(one.area() - FCm.DIGIT_STROKE * FCm.DIGIT_H) < 0.01
          and abs((ob[2] - ob[0]) - 0.8) < 0.01 and abs((ob[3] - ob[1]) - 5.0) < 0.01
          and math.hypot(ocx - 20, ocy - 30) < 16 and info.get("number_h_mm") == 5.0,
          f"{len(dg)} {[round(c.area(), 2) for c in dg]} {ob}")
    check("... legible from a 0.4 mm nozzle: strokes two widths wide, gaps over a millimetre, 3 layers tall",
          FCm.DIGIT_STROKE >= 0.8 and FCm.DIGIT_GAP >= 1.0 and FCm.DIGIT_RAISE >= 0.6
          and (FCm.DIGIT_H - 3 * FCm.DIGIT_STROKE) / 2 >= 1.2 and FCm.DIGIT_W - 2 * FCm.DIGIT_STROKE >= 1.2)
    plate_holes = [x for x in rings_at(pm, 1.0) if x[0] < 0]
    clear = all(math.hypot(((c.bounds()[0] + c.bounds()[2]) / 2) - h[1][0],
                           ((c.bounds()[1] + c.bounds()[3]) / 2) - h[1][1]) > h[3].max() / 2 + 2.0
                for c in dg for h in plate_holes)
    check("... no number sits over a hole", clear and len(plate_holes) == 3)

    def has_vertex(man, z, pt, tol=0.05):
        return any(np.hypot(*(np.asarray(p, float) - pt).T).min() < tol for p in man.slice(z).to_polygons())

    def arrow_pts(inf, x1, v1, sx):
        side = 1 if inf.get("arrow_side") == "+v" else -1
        ay = v1 + side * (4.5 / 2 + FCm.RING_MM + 2.5 + (5.0 if side * sx < 0 else 0.0))
        return (x1 + 8 * sx, ay - 1.5 * sx), (x1 + 2 * sx, ay + 3.5 * sx)
    tip, barb = arrow_pts(info, 20.0, 30.0, 1)
    check("the arrow on hole 1 points along +u with its one barb on its left (face up shows it there)",
          info.get("arrow_x") == 1 and has_vertex(pm, 1.0, tip) and has_vertex(pm, 1.0, barb)
          and "spike" in (info.get("face_up") or ""), f"{info.get('arrow_side')} {tip} {barb}")

    rm, im, mm_ = plate_of({"mirror": True})
    inner_m = sorted((round(x[1][0], 2), round(x[1][1], 2)) for x in rings_at(mm_, 1.0) if x[0] < 0) if mm_ else []
    check("mirror: true gives the back face's plate: holes at x = -u, named -mirrored, and it says so",
          rm.status_code == 200 and inner_m == [(-70.0, 30.0), (-50.0, 12.0), (-20.0, 30.0)]
          and "hole-check-top-mirrored.stl" in (rm.headers.get("Content-Disposition") or "")
          and im.get("mirror") is True and "back face" in (im.get("side") or ""), f"{inner_m} {im}")
    tip, barb = arrow_pts(im, -20.0, 30.0, -1)
    check("... its arrow still points along +u (now -x), turned half round: the barb stays on its left",
          im.get("arrow_x") == -1 and has_vertex(mm_, 1.0, tip) and has_vertex(mm_, 1.0, barb), f"{tip} {barb}")
    two = [c for c in digit_pieces(mm_, 2.0) if abs(c.area() - FCm.DIGIT_STROKE * FCm.DIGIT_H) > 0.5]
    readable = False
    for c in two:
        b = c.bounds()
        if math.hypot((b[0] + b[2]) / 2 + 70, (b[1] + b[3]) / 2 - 30) > 16:
            continue                                     # hole 3's digit, not hole 2's
        ym, s_ = (b[1] + b[3]) / 2, FCm.DIGIT_STROKE
        upper_right = c ^ mf.CrossSection.square([s_ * 0.6, 0.8]).translate([b[2] - s_ * 0.8, ym + 0.8])
        upper_left = c ^ mf.CrossSection.square([s_ * 0.6, 0.8]).translate([b[0] + s_ * 0.2, ym + 0.8])
        readable = upper_right.area() > 0.3 and upper_left.area() < 1e-6
    check("... and its numbers still read the right way round (the 2's upper stroke on the right, not a 5)",
          readable, str([c.bounds() for c in two]))
    r0, i0, p0 = plate_of({"numbers": False})
    check("numbers: false leaves a flat plate, exactly plate_mm thick",
          r0.status_code == 200 and i0.get("numbers") is False and p0 is not None
          and abs(p0.bounding_box()[5] - 2.0) < 1e-5 and not digit_pieces(p0, 2.0), str(i0.get("numbers")))
    rc, ic, pc = plate_of({}, bed_chamfer_mm=0.4)
    h01 = [x for x in rings_at(pc, 0.1) if x[0] < 0 and math.hypot(x[1][0] - 20, x[1][1] - 30) < 0.1] if pc else []
    h1 = [x for x in rings_at(pc, 1.0) if x[0] < 0 and math.hypot(x[1][0] - 20, x[1][1] - 30) < 0.1] if pc else []
    check("the body's bed chamfer reaches the plate: hole 1 is 4.5 + 0.6 mm at z 0.1, 4.5 mm at z 1",
          ic.get("bed_chamfer_mm") == 0.4 and len(h01) == 1 and len(h1) == 1
          and abs(h01[0][2] - 5.1) < 0.03 and abs(h1[0][2] - 4.5) < 0.03,
          f"{ic.get('bed_chamfer_mm')} {[round(x[2], 3) for x in h01]} {[round(x[2], 3) for x in h1]}")
    side_v = {"points": rect(100, 20), "holes": [circ(30, 10, 2)], "hole_specs": [{"type": "clearance", "size": "M3"}],
              "flip_h": True}
    rs = cli.post("/api/fitcheck", json={"views": {"side": side_v}, "depth_mm": 60,
                                         "fitcheck": {"view": "side", "kind": "plate"}})
    ps = as_man(read_stl(rs.data)) if rs.status_code == 200 else None
    hs = [x[1][0] for x in rings_at(ps, 1.0) if x[0] < 0] if ps else []
    check("a Side flipped end for end: its unmirrored plate is the face the photo saw (x = -70), as the PDF",
          len(hs) == 1 and abs(hs[0] + 70.0) < 0.05, str(hs))

    # --- 7. refusals ---------------------------------------------------------------------------
    r = fit({"top": TOP}, {"view": "top", "kind": "pdf"})
    check("422 with a reason when the view has no holes",
          r.status_code == 422 and b"no holes" in r.data, f"{r.status_code} {r.data[:120]}")
    r = fit({"top": hv}, {"view": "side", "kind": "pdf"})
    check("422 when the view is not there", r.status_code == 422 and b"Side" in r.data, r.data[:120])
    pat = {"points": rect(40, 20), "holes": [circ(10, 10, 2), circ(30, 10, 2)], "target": "side"}
    r = fit({"top": hv, "pattern": pat}, {"view": "top", "kind": "pdf"})
    check("422 when the part cannot be built (a pattern on a missing view)", r.status_code == 422, f"{r.status_code} {r.data[:160]}")
    pat["target"] = "top"
    r = fit({"top": TOP, "pattern": pat}, {"view": "top", "kind": "svg"})
    ok = r.status_code == 200
    if ok:
        root = ET.fromstring(r.data)
        info = json.loads(r.headers.get("X-CamScan-Info") or "{}")
        cc = [(float(c.get("cx")) - info["origin_mm"][0], info["origin_mm"][1] - float(c.get("cy")))
              for c in root.iter(ns + "circle") if c.get("class") == "hole"]
        po = [e for e in root.iter(ns + "polygon") if e.get("class") == "pattern-outline"]
        # centred on the Top's box centre (50, 30): holes at (40, 30) and (60, 30).
        ok = len(cc) == 2 and len(po) == 1 and sorted((round(a, 2), round(b, 2)) for a, b in cc) == [(40.0, 30.0), (60.0, 30.0)]
    check("a hole pattern from the mating part is checked on its target view, with its outline", ok)
    junk = {
        "no fitcheck": None, "fitcheck a list": [1], "bad view": {"view": "roof"},
        "bad kind": {"view": "top", "kind": "png"}, "bad paper": {"view": "top", "paper": "a3"},
        "mirror text": {"view": "top", "mirror": "yes"}, "plate thin": {"view": "top", "kind": "plate", "plate_mm": 1.0},
        "plate thick": {"view": "top", "kind": "plate", "plate_mm": 6}, "plate text": {"view": "top", "plate_mm": "x"},
        "title not text": {"view": "top", "title": {"a": 1}},
        "numbers text": {"view": "top", "kind": "plate", "numbers": "yes"},
    }
    codes = {k: fit({"top": hv}, fc).status_code for k, fc in junk.items()}
    codes["views junk"] = cli.post("/api/fitcheck", json={"views": [1], "fitcheck": {"view": "top"}}).status_code
    codes["spec junk"] = fit({"top": dict(hv, hole_specs=[{"type": "rivet"}, None, None])}, {"view": "top"}).status_code
    codes["NaN plate"] = cli.post("/api/fitcheck", data='{"views":{"top":{"points":[[0,0],[9,0],[9,9]]}},'
                                  '"fitcheck":{"view":"top","plate_mm":NaN}}', content_type="application/json").status_code
    check("junk fit-check requests are a 400", all(c == 400 for c in codes.values()),
          str({k: c for k, c in codes.items() if c != 400}))
    codes = {k: fit({"top": hv}, fc).status_code for k, fc in {
        "paper a list": {"view": "top", "paper": ["a4"]}, "paper an object": {"view": "top", "paper": {"a": 4}},
        "view a list": {"view": ["top"]}, "kind an object": {"view": "top", "kind": {"a": 1}}}.items()}
    check("a list or object for paper, view or kind is a 400, never a 500", all(c == 400 for c in codes.values()),
          str(codes))

    # --- 7b. too big for paper; which face the sheet shows; the mirrored twin ------------------
    huge = {"points": rect(5000, 3000), "holes": [circ(100, 100, 5)]}
    r = cli.post("/api/fitcheck", json={"views": {"top": huge}, "depth_mm": 5, "fitcheck": {"view": "top", "kind": "pdf"}})
    check("a drawing that needs more than 60 sheets is a 422 that points at the SVG or the plate",
          r.status_code == 422 and b"Too big to print on paper" in r.data and b"SVG" in r.data, f"{r.status_code} {r.data[:120]}")
    import fitcheck as FC
    pat_big = FC.pattern_for_view({"features": [{"role": "top", "u": 10, "v": 10, "d_cut": 5, "type": "plain"}],
                                   "feature_outlines": {"top": rect(20000, 10000)}}, "top")
    try:
        FC.pdf(pat_big)
        check("pdf() refuses 5000 pages before building any", False, "built")
    except FC.FitCheckError as e:
        check("pdf() refuses 5000 pages before building any", "pages" in str(e), str(e))

    def svg_holes(resp):
        root = ET.fromstring(resp.data)
        inf = json.loads(resp.headers.get("X-CamScan-Info") or "{}")
        return inf, [round(float(c.get("cx")) - inf["origin_mm"][0], 2) for c in root.iter(ns + "circle")
                     if c.get("class") == "hole"], resp.data
    side = {"points": rect(100, 20), "holes": [circ(30, 10, 2)], "hole_specs": [{"type": "countersink", "size": "M3"}]}
    r0 = cli.post("/api/fitcheck", json={"views": {"side": side}, "depth_mm": 60,
                                         "fitcheck": {"view": "side", "kind": "svg"}})
    r1 = cli.post("/api/fitcheck", json={"views": {"side": dict(side, flip_h=True)}, "depth_mm": 60,
                                         "fitcheck": {"view": "side", "kind": "svg"}})
    i0, x0, _ = svg_holes(r0)
    i1, x1, d1 = svg_holes(r1)
    # Unflipped: the sheet shows the hole 30 mm from the left. Flipped end for end, the photo saw
    # the far face: the build has it at u = 70, and the drawing is flipped back to 30 from the left
    # of the drawing as seen in the photo (x = -70 in the drawing's own frame: 30 from its left edge).
    check("a Side flipped end for end: the unmirrored sheet is the face the photo saw (hole 30 mm from the left)",
          r0.status_code == 200 and r1.status_code == 200 and x0 == [30.0] and x1 == [-70.0]
          and not i0.get("photo_mirror") and i1.get("photo_mirror") is True, f"{x0} {x1} {i1}")
    po = [e.get("points") for e in ET.fromstring(d1).iter(ns + "polygon") if e.get("class") == "outline"]
    xs = sorted(float(p.split(",")[0]) for p in po[0].split()) if po else []
    check("... measured on the sheet: the hole is 30 mm from the outline's left edge",
          xs and abs((x1[0] + i1["origin_mm"][0]) - xs[0] - 30.0) < 0.01, f"{xs[:1]} {x1}")
    top20 = {"points": rect(100, 60), "holes": [circ(20, 30, 2)], "hole_specs": [{"type": "clearance", "size": "M3"}]}
    rt = cli.post("/api/fitcheck", json={"views": {"top": top20}, "depth_mm": 10, "mirror": True,
                                         "fitcheck": {"view": "top", "kind": "svg"}})
    it, xt, dt = svg_holes(rt)
    check("a mirrored twin's check has its holes where the download has them (u 20 -> 80), and says so",
          rt.status_code == 200 and xt == [80.0] and it.get("twin") is True and b"The mirrored part." in dt, f"{xt} {it}")
    rp = cli.post("/api/fitcheck", json={"views": {"top": top20}, "depth_mm": 10, "mirror": True,
                                         "fitcheck": {"view": "top", "kind": "plate"}})
    tp = read_stl(rp.data) if rp.status_code == 200 else None
    holes_p = rings_at(as_man(tp), 1.0) if tp is not None else []
    inner = [h for h in holes_p if h[0] < 0]
    check("... and so has its hole plate", len(inner) == 1 and abs(inner[0][1][0] - 80.0) < 0.05,
          str([(round(h[0], 1), np.round(h[1], 2).tolist()) for h in holes_p]))

    # --- 8. STEP / OBJ from the single-outline Extrude --------------------------------------
    geom = [{"type": "polyline", "closed": True, "points": rect(80, 40), "depth_mm": 12},
            {"type": "polyline", "closed": True, "points": circ(20, 20, 4)}]

    def stl_post(fmt, g=geom):
        return cli.post("/api/export/stl", json={"geometry": g, "mm_per_px": 1.0, "format": fmt})

    r = stl_post("step")
    txt = r.get_data(as_text=True) if r.status_code == 200 else ""
    ids = set(int(x) for x in re.findall(r"^#(\d+)=", txt, re.M))
    refs = set(int(x) for x in re.findall(r"#(\d+)", txt))
    check("format step: an ISO 10303-21 file, a closed B-rep, every #ref defined",
          r.status_code == 200 and txt.startswith("ISO-10303-21;") and txt.rstrip().endswith("END-ISO-10303-21;")
          and "MANIFOLD_SOLID_BREP" in txt and ids and refs <= ids
          and "filename=part.step" in r.headers.get("Content-Disposition", ""), f"{r.status_code} {txt[:14]}")
    faces = txt.count("ADVANCED_FACE(")
    check("the STEP has one face per flat face: 2 caps + 4 sides + the hole's facets", faces > 6 and faces < 6 + 200, str(faces))

    def read_obj(text):
        V = [list(map(float, ln.split()[1:4])) for ln in text.splitlines() if ln.startswith("v ")]
        F = [[int(t) - 1 for t in ln.split()[1:]] for ln in text.splitlines() if ln.startswith("f ")]
        return np.asarray(V), F

    def face_area(V, f):
        p = V[f]
        return 0.5 * np.linalg.norm(sum(np.cross(p[k], p[(k + 1) % len(p)]) for k in range(len(p))))

    r = stl_post("obj")
    V, F = read_obj(r.get_data(as_text=True)) if r.status_code == 200 else (np.zeros((0, 3)), [])
    ok = r.status_code == 200 and len(V) and F and all(0 <= i < len(V) for f in F for i in f)
    vol = 0.0
    if ok:
        for f in F:                        # fan-triangulate each polygon for the volume
            for k in range(1, len(f) - 1):
                a, b, c = V[f[0]], V[f[k]], V[f[k + 1]]
                vol += np.dot(a, np.cross(b, c)) / 6.0
    want_vol = (80 * 40 - math.pi * 16 * (72 * math.sin(2 * math.pi / 72) / (2 * math.pi))) * 12
    check("format obj: valid faces, closed and outward (volume of the extrusion)", ok and abs(vol - want_vol) < 1.0,
          f"{r.status_code} {vol:.1f} vs {want_vol:.1f}")
    shell = [dict(geom[0], wall_mm=2.0)]
    r = stl_post("obj", shell)
    V, F = read_obj(r.get_data(as_text=True)) if r.status_code == 200 else (np.zeros((1, 3)), [])
    zt = [face_area(V, f) for f in F if np.allclose(V[f][:, 2], 12.0)]
    zb = [face_area(V, f) for f in F if np.allclose(V[f][:, 2], 0.0)]
    check("a cover's OBJ comes as traced, Z up: the deck on top (z 12), the open wall rim at z 0",
          r.status_code == 200 and abs(sum(zt) - 3200) < 1.0 and sum(zb) < 0.3 * 3200 and r.headers.get("X-CamScan-Kind") == "shell",
          f"{r.status_code} top {sum(zt):.0f} bottom {sum(zb):.0f}")
    r = stl_post("stl")
    check("format stl (and no format) still give the STL", r.status_code == 200 and r.mimetype == "model/stl"
          and cli.post("/api/export/stl", json={"geometry": geom}).data == r.data)
    check("an unknown format is a 400", stl_post("dxf").status_code == 400 and stl_post(5).status_code == 400)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_fitcheck ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
