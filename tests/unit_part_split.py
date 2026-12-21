"""Split for the bed: a long part cut into pieces that fit, with joints (part_split.py).

The running-board step-pad cover is 700-900 mm long and the bed is 256 mm. Every case here
is synthetic (exact outlines in mm):

  * the 800 x 170 cover (3 mm walls, 86 deep) splits into 4 pieces that each close, lie
    deck-down at z = 0 and fit the bed, and add up to the whole;
  * its joints are splice strips inside, clear of the walls by the glue gap, as thick as
    designed (measured by slicing);
  * a cut never goes through a boss; a typed one that does is refused with the clear places;
  * a solid bar gets teardrop pin holes, measured by slicing, depth and all;
  * a short bar lies diagonally instead of being cut; shrink scales the cut, not the pins;
  * a mirrored twin is cut at the same places, numbered from the same end;
  * the seam relief, the ZIP's files, ASSEMBLY.txt, junk input.

    python tests/unit_part_split.py

Prints one [PASS]/[FAIL] line per check and UNIT_RESULT: PASS|FAIL; exits non-zero on failure.
"""
import io
import json
import math
import pathlib
import struct
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def rrect(w, h, r, n=8):
    pts = []
    for cx, cy, a0 in ((w - r, r, -90), (w - r, h - r, 0), (r, h - r, 90), (r, r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90 * k / n)
            pts.append([cx + r * math.cos(a), cy + r * math.sin(a)])
    return pts


def rect(w, h):
    return [[0, 0], [w, 0], [w, h], [0, h]]


def circle(cx, cy, d, n=48):
    return [[cx + d / 2 * math.cos(2 * math.pi * k / n), cy + d / 2 * math.sin(2 * math.pi * k / n)] for k in range(n)]


def view(points, holes=None, specs=None):
    # mm_per_px 1 with the image height = the outline's: the pixel -> mm flip leaves it in place.
    h = max(p[1] for p in points)
    v = {"points": points, "mm_per_px": 1.0, "image_height": h}
    if holes:
        v["holes"] = holes
    if specs:
        v["hole_specs"] = specs
    return v


COVER = {"views": {"top": view(rrect(800, 170, 20))}, "depth_mm": 86, "wall_mm": 3}
BAR = {"views": {"top": view(rect(400, 40))}, "depth_mm": 20}
BED = [256, 256, 256]


def split(**kw):
    d = {"enabled": True, "bed_mm": BED}
    d.update(kw)
    return d


def stl_tris(data):
    n = struct.unpack("<I", data[80:84])[0]
    rec = np.frombuffer(data[84:84 + 50 * n], dtype=np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)),
                                                             ("a", "<u2")]))
    return n, rec["v"].astype(np.float64)


def main():
    import manifold3d as mf
    import app as appmod
    import part_split as ps
    from part_builder import build_part
    from solid_export import mesh_report
    cli = appmod.server.test_client()

    def post(body):
        r = cli.post("/api/export/part", json=body)
        return r

    def preview(body):
        r = post(dict(body, preview=True))
        return r.status_code, (r.get_json(silent=True) or {})

    def as_man(tris):
        t = np.asarray(tris, np.float32).reshape(-1, 3)
        mesh = mf.Mesh(vert_properties=t, tri_verts=np.arange(len(t), dtype=np.uint32).reshape(-1, 3))
        return mf.Manifold(mesh.merge())

    def direct(body, sreq, fit=None):
        """build_part + plan + apply, as the download does, returning the file-frame solids."""
        req = appmod._part_request(dict(body, features=True))
        res = build_part(preview=False, for_print=True, **req)
        s = ps.normalize(sreq)
        man = ps._manifold(res["tris"])
        p = ps.plan(ps.footprint_from_tris(man, res["info"]), res["info"], s)
        out = ps.apply(man, res["info"], s, p, fit or req.get("fit_profile"))
        return res, man, p, out

    # 1. The cover, joint none --------------------------------------------------------------
    c, j = preview(dict(COVER, split=split(joint="none", seam_relief_mm=0)))
    si = (j.get("info") or {}).get("split") or {}
    whole_vol = (j.get("info") or {}).get("volume_mm3") or 0
    check("cover: 800 mm on a 256 bed splits into 4 pieces", c == 200 and si.get("ok") and len(si.get("pieces") or []) == 4,
          f"{c} ok={si.get('ok')} n={len(si.get('pieces') or [])} cuts={[x.get('at_mm') for x in si.get('cuts') or []]} {si.get('error')}")
    vs = sum(p["volume_mm3"] for p in si.get("pieces") or [])
    check("cover: the pieces add up to the whole (1e-6)", whole_vol > 0 and abs(vs - whole_vol) / whole_vol < 1e-6,
          f"{vs:.1f} vs {whole_vol:.1f}")
    r = post(dict(COVER, format="zip", split=split(joint="none", seam_relief_mm=0)))
    ok_all, det = r.status_code == 200, []
    if r.status_code == 200:
        z = zipfile.ZipFile(io.BytesIO(r.data))
        for name in sorted(n for n in z.namelist() if n.startswith("piece_")):
            n, t = stl_tris(z.read(name))
            rep = mesh_report(t)
            m = as_man(t)
            bb = m.bounding_box()
            fits = (bb[3] - bb[0]) <= 250 + 1e-3 and (bb[4] - bb[1]) <= 250 + 1e-3
            good = rep["watertight"] and rep["oriented"] and len(m.decompose()) == 1 and abs(bb[2]) < 1e-4 and fits
            ok_all &= good
            det.append(f"{name}:{'ok' if good else 'BAD'} {bb[3]-bb[0]:.0f}x{bb[4]-bb[1]:.0f} z0={bb[2]:.3g}")
    check("cover: each piece closes, is one body, deck at z = 0, inside the usable bed", ok_all, "; ".join(det) or str(r.status_code))
    plan_ = (j.get("info") or {}).get("split_plan") or {}
    check("cover: info.split_plan says 4 pieces, needed", plan_.get("needed") is True and plan_.get("pieces_n") == 4, str(plan_))

    # 2. Splice strips ------------------------------------------------------------------------
    res, man, p, out = direct(COVER, split(joint="splice"))
    raw = out["raw"]
    check("splice: 3 cuts give 3 splice strips, each closed", len(raw["joiners"]) == 3 and all(
        mesh_report(t["tris"])["oriented"] for t in out["joiners"]), f"{len(raw['joiners'])}")
    union = mf.Manifold.batch_boolean(raw["pieces"], mf.OpType.Add)
    over = max((sp ^ union).volume() for sp in raw["joiners"]) if raw["joiners"] else -1
    check("splice: no strip overlaps a piece", 0 <= over < 1e-6, f"{over:.3g} mm^3")
    if raw["joiners"]:
        sp = raw["joiners"][0]
        x_f = p["x_cuts"][0]
        S = ps._section(man, "x", x_f)
        a = ps._section(sp, "x", x_f).area()
        inner = (170 - 6) + 2 * (86 - 3 - 1)                  # deck inside + both walls up to the rim gap
        check("splice: its section is the inner U x 2.4 mm (5%)", abs(a - inner * 2.4) / (inner * 2.4) < 0.05,
              f"{a:.1f} vs {inner * 2.4:.1f} mm^2")
        gap = (ps._section(sp, "x", x_f) ^ S.offset(0.2 - 0.02, mf.JoinType.Miter)).area()
        check("splice: the glue gap is kept (0.2 mm)", gap < 1e-6, f"{gap:.3g}")
        n, t = 0, out["joiners"][0]["tris"]
        zz = np.asarray(t)[:, :, 2]
        check("splice: printed deck strip down (z min 0), under the rim by 1 mm", abs(zz.min()) < 1e-6 and zz.max() <= 85 - 3 + 1e-6,
              f"z {zz.min():.3f}..{zz.max():.2f}")
    cut0 = out["info"]["cuts"][0]
    check("splice: info says splice, 2.4 mm thick on 3 mm walls", cut0.get("joint") == "splice"
          and (cut0.get("splice") or {}).get("t_mm") == 2.4, str(cut0.get("splice")))

    # 3. A cut keeps clear of a boss ---------------------------------------------------------
    holed = {"views": {"top": view(rrect(800, 170, 20), [circle(400, 85, 6.6)],
                                   [{"type": "clearance", "size": "M6", "boss": True}])},
             "depth_mm": 86, "wall_mm": 3}
    c, j = preview(dict(holed, split=split(bed_mm=[450, 450, 256])))
    si = (j.get("info") or {}).get("split") or {}
    ko = [k for k in si.get("keep_out") or [] if "Top hole 1" in k.get("why", "")]
    cuts = [x["at_mm"] for x in si.get("cuts") or []]
    clear = bool(ko) and all(not (ko[0]["from_mm"] < x < ko[0]["to_mm"]) for x in cuts)
    check("holes: the auto cut keeps clear of the M6 boss and the splice's reach", c == 200 and si.get("ok") and len(cuts) == 1
          and clear and abs(cuts[0] - 400) >= 6.4 + 25, f"cuts {cuts} keep-out {ko[:1]}")
    c, j = preview(dict(holed, split=split(bed_mm=[450, 450, 256], auto=False, cuts=[{"axis": "x", "at_mm": 400}])))
    si = (j.get("info") or {}).get("split") or {}
    sug = si.get("suggest_mm") or []
    check("holes: a typed cut through it is refused in the preview, with a clear place each side",
          c == 200 and si.get("ok") is False and "Top hole 1" in (si.get("error") or "") and len(sug) == 2
          and sug[0] < 400 < sug[1] and "split" not in (j.get("preview") or {}), f"{si.get('error')} {sug}")
    r = post(dict(holed, format="zip", split=split(bed_mm=[450, 450, 256], auto=False, cuts=[{"axis": "x", "at_mm": 400}])))
    det = json.loads(r.headers.get("X-CamScan-Detail") or "{}")
    check("holes: and a 422 for the ZIP, the clear places in X-CamScan-Detail",
          r.status_code == 422 and len(((det.get("split") or {}).get("suggest_mm") or [])) == 2,
          f"{r.status_code} {r.get_data(as_text=True)[:120]} {det}")

    # 4. Pins in a solid bar -----------------------------------------------------------------
    res, man, p, out = direct(BAR, split(joint="pins"))
    raw = out["raw"]
    cut = out["info"]["cuts"][0] if out["info"]["cuts"] else {}
    check("pins: a 400 mm bar makes 2 pieces with 2 filament pins", len(raw["pieces"]) == 2 and len(cut.get("pins") or []) == 2,
          f"{len(raw['pieces'])} {cut.get('pins')}")
    hd = cut.get("hole_d_mm") or 0
    check("pins: hole = 1.75 + the Default's 0.4 slip fit (as a typed pin hole)", abs(hd - 2.15) < 1e-9, str(hd))
    x_f = p["x_cuts"][0] if p["x_cuts"] else 200.0
    S = ps._section(man, "x", x_f)
    want = ps.teardrop_area(hd / 2)
    good = True
    det = []
    for k, (piece, off) in enumerate(zip(raw["pieces"], (-1.0, 1.0))):
        s1 = ps._section(piece, "x", x_f + off)
        holes = (S.area() - s1.area()) / 2
        nc = len(s1.to_polygons())
        good &= nc == 3 and abs(holes - want) / want < 0.03
        det.append(f"piece {k + 1}: {nc} contours, hole {holes:.3f} vs {want:.3f} mm^2")
    check("pins: 1 mm into each piece, 2 teardrop holes of the right area (3%)", good, "; ".join(det))
    D = cut.get("pin_depth_mm") or 0
    a_in = S.area() - ps._section(raw["pieces"][1], "x", x_f + D - 0.3).area()
    a_out = S.area() - ps._section(raw["pieces"][1], "x", x_f + D + 0.3).area()
    check("pins: 6.5 mm deep (present at depth - 0.3, gone at + 0.3)", abs(D - 6.5) < 1e-9 and a_in > 1 and abs(a_out) < 1e-3,
          f"D={D} {a_in:.2f} {a_out:.4f}")
    vol = sum(m.volume() for m in raw["pieces"]) + 4 * want * D
    check("pins: pieces + 4 half-holes = the whole (0.1%)", abs(vol - man.volume()) / man.volume() < 1e-3,
          f"{vol:.0f} vs {man.volume():.0f}")
    res2, man2, p2, out2 = direct(BAR, split(joint="pins", pin={"kind": "printed", "d_mm": 4, "len_mm": 16}))
    check("pins: printed pins come as a pins.stl body, one per pin", out2["pin_bodies"] is not None
          and len(as_man(out2["pin_bodies"]).decompose()) == len(out2["info"]["cuts"][0].get("pins") or []),
          f"{out2['info']['pins']}")

    # 5. Turned instead of cut -----------------------------------------------------------------
    c, j = preview({"views": {"top": view(rect(300, 50))}, "depth_mm": 10, "split": split()})
    i = j.get("info") or {}
    sp_ = i.get("split_plan") or {}
    pc = ((i.get("split") or {}).get("pieces") or [{}])[0]
    check("rotation: 300 x 50 on a 256 bed lies diagonally, no cuts", sp_.get("needed") is False and sp_.get("pieces_n") == 1
          and abs((sp_.get("rotate_deg_whole") or 0) - 45) < 1 and not sp_.get("cuts") and pc.get("fits_bed"),
          f"{sp_} piece {pc.get('rotate_deg')}")
    c, j = preview({"views": {"top": view(rect(260, 100))}, "depth_mm": 10, "split": split(bed_mm=[200, 300, 256])})
    sp_ = (j.get("info") or {}).get("split_plan") or {}
    check("rotation: 260 x 100 on a 200 x 300 bed is turned 90°", sp_.get("pieces_n") == 1 and sp_.get("rotate_deg_whole") == 90,
          str(sp_))

    # 6. Shrink: the cut scales, the pins do not -----------------------------------------------
    long_bar = {"views": {"top": view(rect(800, 40))}, "depth_mm": 20,
                "fit_profile": {"hole_comp_mm": 0.2, "shrink_xy_pct": 0.8, "shrink_z_pct": 0}}
    res, man, p, out = direct(long_bar, split(auto=False, cuts=[{"axis": "x", "at_mm": 300}], joint="pins",
                                              bed_mm=[600, 600, 256]))
    bb1 = out["raw"]["pieces"][0].bounding_box()
    lens = [m.bounding_box()[3] - m.bounding_box()[0] for m in out["raw"]["pieces"]]
    check("shrink: a cut at 300 mm lands at 302.4 mm in the 0.8% file", abs(bb1[3] - 302.4) < 1e-3, f"{bb1[3]:.4f}")
    check("shrink: the pin hole is not scaled (2.15 mm)", abs((out["info"]["cuts"][0].get("hole_d_mm") or 0) - 2.15) < 1e-9,
          str(out["info"]["cuts"][0].get("hole_d_mm")))
    check("shrink: the pieces' lengths add up to 806.4 mm", abs(sum(lens) - 806.4) < 1e-3, f"{lens}")

    # 7. Mirror twin ---------------------------------------------------------------------------
    trap = [[0, 0], [800, 0], [800, 110], [0, 170]]
    twin = {"views": {"top": view(trap, [circle(60, 60, 8)])}, "depth_mm": 20}
    _r, _m, pa, oa = direct(twin, split(joint="none"))
    _r, _m, pb, ob = direct(dict(twin, mirror=True), split(joint="none"))
    ca = [c["at_mm"] for c in oa["info"]["cuts"]]
    cb = [c["at_mm"] for c in ob["info"]["cuts"]]
    va = [x["volume_mm3"] for x in oa["info"]["pieces"]]
    vb = [x["volume_mm3"] for x in ob["info"]["pieces"]]
    la = [x["size_mm"][0] for x in oa["info"]["pieces"]]
    lb = [x["size_mm"][0] for x in ob["info"]["pieces"]]
    check("mirror: the twin is cut at the same places (as traced)", ca == cb and len(ca) >= 2, f"{ca} vs {cb}")
    check("mirror: piece i of the twin matches piece i of the original", len(va) == len(vb) and all(
        abs(x - y) < 1e-6 * max(1, x) + 0.2 for x, y in zip(va, vb)) and la == lb, f"{va} vs {vb}; {la} vs {lb}")
    _r, mmir, _p, _o = direct(dict(twin, mirror=True), split(joint="none"))
    big_end = max(ob["raw"]["pieces"][0].bounding_box()[4] - ob["raw"]["pieces"][0].bounding_box()[1], 0)
    check("mirror: the twin's piece 1 is the wide end (numbered from the same end of the part)",
          abs(big_end - (oa["raw"]["pieces"][0].bounding_box()[4] - oa["raw"]["pieces"][0].bounding_box()[1])) < 0.01,
          f"{big_end:.1f}")

    # 8. Seam relief ---------------------------------------------------------------------------
    res, man, p, out = direct(BAR, split(joint="none"))
    p1 = out["raw"]["pieces"][0]
    x_f = p["x_cuts"][0]
    at01 = p1.slice(0.1).bounds()[2]
    at06 = p1.slice(0.6).bounds()[2]
    check("relief: 0.1 mm up the cut face stops 0.2 mm short; 0.6 mm up it is flush",
          abs((x_f - at01) - 0.2) < 0.01 and abs(x_f - at06) < 1e-6, f"short by {x_f - at01:.3f} / {x_f - at06:.4f}")

    # 9. The ZIP -------------------------------------------------------------------------------
    body = dict(COVER, split=split(joint="auto", material="ASA"))
    c, jp = preview(body)
    r = post(dict(body, format="zip"))
    ok = r.status_code == 200 and r.mimetype == "application/zip"
    names = []
    det = []
    if ok:
        z = zipfile.ZipFile(io.BytesIO(r.data))
        names = sorted(z.namelist())
        for nm in names:
            if not nm.endswith(".stl"):
                continue
            data = z.read(nm)
            n, t = stl_tris(data)
            bb = t.reshape(-1, 3)
            cx, cy = (bb[:, 0].min() + bb[:, 0].max()) / 2, (bb[:, 1].min() + bb[:, 1].max()) / 2
            good = len(data) == 84 + 50 * n and abs(cx - 128) < 0.01 and abs(cy - 128) < 0.01 and abs(bb[:, 2].min()) < 1e-4
            if not good:
                det.append(f"{nm}: {len(data)} vs {84 + 50 * n}, centre {cx:.3f},{cy:.3f}, z0 {bb[:, 2].min():.4f}")
        asm = z.read("ASSEMBLY.txt")
        try:
            asm.decode("ascii")
            ascii_ok = b"\r\n" in asm and b"Cut 1 at" in asm and b"Glue tab 1 into the slots of pieces 1 and 2" in asm and b"solvent-weld" in asm
        except UnicodeDecodeError:
            ascii_ok = False
        check("zip: piece_01-04, tab_01-03 and ASSEMBLY.txt (ASCII, CRLF, joints and ASA glue)",
              names == ["ASSEMBLY.txt"] + [f"piece_0{k}.stl" for k in range(1, 5)] + [f"tab_0{k}.stl" for k in range(1, 4)]
              and ascii_ok, str(names))
    check("zip: each STL's size matches its count; centred on the bed; z min 0", ok and not det,
          "; ".join(det) or f"{r.status_code} {r.headers.get('Content-Disposition')}")
    hinfo = json.loads(r.headers.get("X-CamScan-Info") or "{}")
    pv_cuts = [[x["axis"], x["at_mm"]] for x in ((jp.get("info") or {}).get("split") or {}).get("cuts") or []]
    check("zip: the preview's cuts are the download's", pv_cuts and pv_cuts == (hinfo.get("split") or {}).get("cuts"),
          f"{pv_cuts} vs {(hinfo.get('split') or {}).get('cuts')}")
    check("zip: named part-pieces.zip; the volume is the pieces'", "part-pieces.zip" in (r.headers.get("Content-Disposition") or "")
          and abs(float(r.headers.get("X-CamScan-Volume-MM3") or 0) - sum(
              x["volume_mm3"] for x in ((jp.get("info") or {}).get("split") or {}).get("pieces") or [])) < 1.0,
          f"{r.headers.get('Content-Disposition')} {r.headers.get('X-CamScan-Volume-MM3')}")
    r2 = post(dict(body, format="step"))
    check("zip: STEP with Split on is still the whole part", r2.status_code == 200 and r2.mimetype == "model/step"
          and "whole part" in (json.loads(r2.headers.get("X-CamScan-Info") or "{}").get("note") or ""),
          f"{r2.status_code} {r2.mimetype}")
    r3 = post(dict(COVER, mirror=True, format="zip", split=split()))
    z3 = zipfile.ZipFile(io.BytesIO(r3.data)) if r3.status_code == 200 else None
    check("zip: a mirrored twin is part-mirrored-pieces.zip, headers say (mirrored)",
          z3 is not None and "part-mirrored-pieces.zip" in r3.headers.get("Content-Disposition", "")
          and b"(mirrored)" in z3.read("piece_01.stl")[:80], f"{r3.status_code}")

    # 10. Limits -------------------------------------------------------------------------------
    def code(sp, fmt=None, base=BAR):
        b = dict(base, split=sp)
        if fmt:
            b["format"] = fmt
        else:
            b["preview"] = True
        return post(b).status_code
    bad = {
        "12 cuts": split(auto=False, cuts=[{"axis": "x", "at_mm": 30 * k} for k in range(1, 13)]),
        "non-finite cut": split(auto=False, cuts=[{"axis": "x", "at_mm": "nan"}]),
        "bed 20 mm": split(bed_mm=[20, 256, 256]),
        "joint glue": split(joint="glue"),
        "pin d 50": split(pin={"kind": "steel", "d_mm": 50}),
        "filament not 1.75": split(pin={"kind": "filament", "d_mm": 3}),
        "split not a dict": "yes",
        "no bed": {"enabled": True},
        "axis z": split(auto=False, cuts=[{"axis": "z", "at_mm": 100}]),
        "enabled not a bool": split(enabled="yes"),
    }
    codes = {k: code(v) for k, v in bad.items()}
    check("limits: malformed split is a 400", all(v == 400 for v in codes.values()), str(codes))
    check("limits: format zip without Split on is a 400", code(split(enabled=False), "zip") == 400
          and code(None, "zip") == 400)
    r = post({"views": {"top": view(rect(5000, 200))}, "depth_mm": 10, "format": "zip", "split": split(bed_mm=[50, 50, 50])})
    check("limits: a 5 m part is a 422 'splitting takes parts up to 3000 mm' (bounded work)",
          r.status_code == 422 and "up to 3000 mm" in r.get_data(as_text=True), f"{r.status_code} {r.get_data(as_text=True)[:120]}")
    r = post({"views": {"top": view(rect(2900, 200))}, "depth_mm": 10, "format": "zip", "split": split(bed_mm=[50, 50, 50])})
    check("limits: 2.9 m on a 50 mm bed is a 422 'would need N pieces; at most 12'",
          r.status_code == 422 and "at most 12" in r.get_data(as_text=True), r.get_data(as_text=True)[:160])
    c, j = preview(dict(BAR, split=split(auto=False, cuts=[{"axis": "x", "at_mm": 10}])))
    si = (j.get("info") or {}).get("split") or {}
    check("limits: a cut 10 mm from the end is refused as a sliver", c == 200 and si.get("ok") is False
          and "sliver" in (si.get("error") or ""), str(si.get("error")))
    s = ps.normalize(split(auto=False, cuts=[{"axis": "x", "at_mm": 100}, {"axis": "x", "at_mm": 100.5}]))
    check("limits: cuts closer than 1 mm are merged", len(s["cuts"]) == 1, str(s["cuts"]))

    # 11. Open-top tray, thin plate, wider than the bed ---------------------------------------
    tray = {"views": {"top": view(rect(400, 150))}, "depth_mm": 60, "wall_mm": 3, "open_side": "top"}
    _r, _m, _p, out = direct(tray, split())
    cs_ = out["info"]["cuts"]
    check("tray: an open-top tray cut once gets a splice strip", len(cs_) == 1 and cs_[0].get("joint") == "splice"
          and len(out["joiners"]) == 1, f"{[c.get('joint') for c in cs_]}")
    plate = {"views": {"top": view(rect(900, 40))}, "depth_mm": 3}
    _r, _m, _p, out = direct(plate, split())
    check("thin plate: 900 x 40 x 3 is glued flat, with the reason", out["info"]["cuts"] and all(
        c.get("joint") == "none" for c in out["info"]["cuts"]) and any("too thin" in w for w in out["info"]["warnings"]),
        f"{[c.get('joint') for c in out['info']['cuts']]} {out['info']['warnings'][:1]}")
    wide = {"views": {"top": view(rect(600, 400))}, "depth_mm": 20}
    _r, _m, pw, out = direct(wide, split())
    pcs = out["info"]["pieces"]
    check("wide: 600 x 400 on 256 is cut along Y too, every piece fits and closes",
          pw["y_cuts"] and len(pcs) == 6 and all(x["fits_bed"] for x in pcs)
          and all(mesh_report(x["tris"])["oriented"] for x in out["pieces"]),
          f"x {pw['x_cuts']} y {pw['y_cuts']} n {len(pcs)}")
    check("wide: the lengthwise joints get pins too", any(c["axis"] == "y" and c.get("joint") == "pins" for c in out["info"]["cuts"]),
          str([(c["axis"], c.get("joint")) for c in out["info"]["cuts"]]))

    # Preview mesh contract
    c, j = preview(dict(COVER, split=split()))
    pm = ((j.get("preview") or {}).get("split") or {}).get("mesh") or {}
    fp = pm.get("fp") or []
    check("preview: split mesh with a piece tag per face (pieces 1-4, splices 101-103)",
          len(fp) == len(pm.get("f") or []) and set(fp) == {1, 2, 3, 4, 101, 102, 103} and len(fp) <= ps.MAX_PREVIEW_TRIS,
          f"{sorted(set(fp))} {len(fp)} faces")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_part_split ran to the end", False, repr(e))
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(0 if not _failures else 1)
