"""Posts on a Top-only cover, the bed-side chamfer, and pin holes sized from the fit coupon.

Fit first time is the whole job on a custom car part, and three things got in its way:
  - a Top-only cover with one typed hole went through the general builder, and its plain
    traced holes lost the posts build_shell gives a hole near the wall: the wall's inside face
    cut across the screw hole. They get the same post now (unless boss: false);
  - the first layer squashes onto the bed and spreads, so an outline or a hole that has to fit
    is tight right where it first meets the mating part. The printed file (STL only) gets a 45°
    chamfer on its bed edges and holes, from the fit profile or the request;
  - a hole for a pin, shaft or peg is cut pin + the slip / snug / press fit measured on the
    coupon, with no hole compensation on top.
Every check builds a synthetic part and slices it:
  - posts: the slice through a cover's wall band has a ring of material round the plain hole
    near the wall, the same cavity area as build_shell gives (within 0.2%), none round a hole
    over the middle, none with boss: false; a typed plain or pin hole there gets one too;
  - chamfer: at z 0.1 the outline is inset (c - 0.1) per side and each hole that opens on the
    bed is 2(c - 0.1) wider; at z 1 both are as designed; covers (both builders), solids, the
    endpoint's STL; nothing on STEP / OBJ (for_print false) or in the preview mesh; the bed
    contact check unchanged; a rim thinner than two chamfers gets a smaller one and a warning;
    the request's 0 turns the profile's off; junk is a 400;
  - pins: d_cut = d + fit for each fit, compensation not added, the Default's fits when the
    request has none, sizes from the table or typed, info.features fit / d_cut, the fit check's
    label, GET /api/holes/table's pin rows and fits, junk is a 400;
  - fit profiles: bed_chamfer_mm (Default 0.4, 0 to 1.5) round-trips; out of range is a 400.

    python tests/unit_part_fit.py
"""
import json
import math
import os
import pathlib
import sys
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
TMP = tempfile.mkdtemp(prefix="camscan_partfit_")
os.environ["CAMSCAN_FIT_PROFILES"] = os.path.join(TMP, "fit_profiles.json")
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def main():
    from unit_hole_features import as_man, circ, hole_at, rect, rings_at
    from part_builder import PartError, build_part
    from solid_export import mesh_report
    from unit_fitcheck import read_stl
    import app as appmod
    import fitcheck
    import hole_features as hf
    cli = appmod.server.test_client()
    TOP = {"points": rect(100, 60)}

    def near(rings, c, tol=0.3):
        return [x for x in rings if math.hypot(x[1][0] - c[0], x[1][1] - c[1]) < tol]

    # --- 1. posts round the plain holes of a Top-only cover -------------------------------------
    # Hole A (x 4) touches the cavity's edge (the wall runs 0-2 mm): build_shell runs it the full
    # depth inside a post. Hole B (x 50) is over the middle: plate only. C is a typed M4, which
    # sends the cover through the general builder.
    A, B, C = circ(4, 30, 2), circ(50, 30, 2), circ(80, 30, 2.2)
    plain = build_part({"top": dict(TOP, holes=[A, B])}, depth_mm=20, wall_mm=2, for_print=False)
    mixed = build_part({"top": dict(TOP, holes=[A, B, C],
                                    hole_specs=[None, None, {"type": "clearance", "size": "M4"}])},
                       depth_mm=20, wall_mm=2, for_print=False)
    mp, mm = as_man(plain["tris"]), as_man(mixed["tris"])
    cav_p = [x for x in rings_at(mp, 10) if x[0] < -1000]
    cav_m = [x for x in rings_at(mm, 10) if x[0] < -1000]
    post_a = near([x for x in rings_at(mm, 10) if x[0] < 0], (4, 30))
    check("a plain hole near the wall keeps its post when a typed hole sends the cover through the "
          "general builder (slice at z 10: the hole runs through solid material)",
          len(post_a) == 1 and abs(post_a[0][2] - 4.0) < 0.05 and mixed["info"]["features"][0]["boss"] is True,
          str([(round(x[0], 1), x[1].round(2).tolist()) for x in rings_at(mm, 10)]))
    check("... the same post build_shell gives it: the cavity's area matches within 0.2%",
          len(cav_p) == 1 and len(cav_m) == 1 and abs(cav_m[0][0] - cav_p[0][0]) < 0.002 * abs(cav_p[0][0]),
          f"{cav_p[0][0] if cav_p else None} {cav_m[0][0] if cav_m else None}")
    check("... the hole over the middle pierces the plate only, as in build_shell (no post, no boss)",
          not near([x for x in rings_at(mm, 10) if abs(x[0]) < 200], (50, 30), 1.0)
          and hole_at(mm, 19, (50, 30)) is not None
          and mixed["info"]["features"][1]["boss"] is False)
    check("... and the note says so", "post" in (mixed["info"].get("note") or ""), mixed["info"].get("note"))
    nob = build_part({"top": dict(TOP, holes=[A, B, C],
                                  hole_specs=[{"type": "plain", "boss": False}, None,
                                              {"type": "clearance", "size": "M4"}])},
                     depth_mm=20, wall_mm=2, for_print=False)
    mn = as_man(nob["tris"])
    check("boss: false on that hole: no post (slice at z 10 has no ring round it)",
          not near(rings_at(mn, 10), (4, 30), 1.0) and nob["info"]["features"][0]["boss"] is False,
          str([(round(x[0], 1), x[1].round(2).tolist()) for x in rings_at(mn, 10)]))
    for t, spec in (("plain", {"type": "plain", "d_mm": 4.0}), ("pin", {"type": "pin", "d_mm": 3.8})):
        r = build_part({"top": dict(TOP, holes=[A, C], hole_specs=[spec, {"type": "clearance", "size": "M4"}])},
                       depth_mm=20, wall_mm=2, for_print=False)
        m = as_man(r["tris"])
        h = near([x for x in rings_at(m, 10) if x[0] < 0], (4, 30))
        check(f"a typed {t} hole near the wall, boss left automatic, gets build_shell's post too",
              len(h) == 1 and abs(h[0][2] - r["info"]["features"][0]["d_cut"]) < 0.05
              and r["info"]["features"][0]["boss"] is True, str(r["info"]["features"][0]))
    # A 2 mm wall, so the post is the hole grown by 2 mm all round: OD = d + 4.
    import manifold3d as mf
    sec = mm.slice(10)
    probe = mf.CrossSection.circle(2.0 + 2.0 - 0.05, 96).translate([4, 30]) - mf.CrossSection.circle(2.1, 96).translate([4, 30])
    outside = (mf.CrossSection.circle(2.0 + 2.0 + 0.3, 96).translate([4, 30]) ^ mf.CrossSection.square([3, 60]).translate([5, 0])) - sec
    check("... the post is the hole grown by one wall: material all round to r + wall, and not much further",
          (probe - sec).area() < 0.05 and outside.area() > 0.3, f"{(probe - sec).area():.3f} {outside.area():.3f}")

    # --- 2. the bed chamfer ---------------------------------------------------------------------
    solid_views = {"top": dict(TOP, holes=[circ(30, 30, 3)])}
    r = build_part(solid_views, depth_mm=10, for_print=True, bed_chamfer_mm=0.5)
    m = as_man(r["tris"])
    o01 = [x for x in rings_at(m, 0.1) if x[0] > 0]
    o1 = [x for x in rings_at(m, 1.0) if x[0] > 0]
    h01, h1 = hole_at(m, 0.1, (30, 30)), hole_at(m, 1.0, (30, 30))
    rep = mesh_report(r["tris"])
    check("a solid part's STL, chamfer 0.5: at z 0.1 the outline is 0.4 mm in all round, the hole 0.8 mm wider",
          len(o01) == 1 and np.allclose(o01[0][3], [99.2, 59.2], atol=0.01) and h01 is not None
          and abs(h01[1] - 6.8) < 0.03 and rep["watertight"] and rep["oriented"],
          f"{o01[0][3] if o01 else None} {h01 and round(h01[1], 3)}")
    check("... and at z 1 both are as designed (100 x 60, 6.0 mm)",
          len(o1) == 1 and np.allclose(o1[0][3], [100, 60], atol=0.01) and h1 is not None and abs(h1[1] - 6.0) < 0.03)
    check("... info.bed_chamfer_mm and a note say so",
          r["info"].get("bed_chamfer_mm") == 0.5 and "chamfer" in (r["info"].get("note") or ""))
    for what, kw in (("STEP / OBJ (for_print false)", dict(for_print=False)),
                     ("the request's 0 over the profile's 0.4", dict(for_print=True, bed_chamfer_mm=0))):
        rr = build_part(solid_views, depth_mm=10, fit_profile={"bed_chamfer_mm": 0.4}, **kw)
        mo = as_man(rr["tris"])
        oo = [x for x in rings_at(mo, 0.1) if x[0] > 0]
        check(f"no chamfer on {what}", len(oo) == 1 and np.allclose(oo[0][3], [100, 60], atol=0.01)
              and not rr["info"].get("bed_chamfer_mm"), str(rr["info"].get("bed_chamfer_mm")))
    rr = build_part(solid_views, depth_mm=10, fit_profile={"hole_comp_mm": 0.2}, for_print=True)
    check("no chamfer when nothing asks for one (a profile without the field, no override)",
          "bed_chamfer_mm" not in rr["info"])

    cover = {"top": dict(TOP, holes=[A, B, C], hole_specs=[None, None, {"type": "clearance", "size": "M4"}])}
    cover_plain = {"top": dict(TOP, holes=[A, B])}
    for name, views in (("general builder", cover), ("build_shell", cover_plain)):
        r0 = build_part(views, depth_mm=20, wall_mm=2, for_print=True)
        rc = build_part(views, depth_mm=20, wall_mm=2, for_print=True, fit_profile={"bed_chamfer_mm": 0.4})
        m = as_man(rc["tris"])
        o01 = [x for x in rings_at(m, 0.1) if x[0] > 0]
        o1 = [x for x in rings_at(m, 1.0) if x[0] > 0]
        # Plate-down turns the cover half round about X: y -> 60 - y, the holes sit on y = 30.
        ha01, ha1 = hole_at(m, 0.1, (4, 30)), hole_at(m, 1.0, (4, 30))
        rep = mesh_report(rc["tris"])
        check(f"a plate-down cover ({name}), profile chamfer 0.4: z 0.1 inset 0.3, its holes +0.6 mm; z 1 as designed",
              len(o01) == 1 and np.allclose(o01[0][3], [99.4, 59.4], atol=0.01) and len(o1) == 1
              and np.allclose(o1[0][3], [100, 60], atol=0.01) and ha01 is not None and ha1 is not None
              and abs(ha01[1] - ha1[1] - 0.6) < 0.03 and rep["watertight"] and rep["oriented"],
              f"{o01[0][3] if o01 else None} {ha01 and round(ha01[1], 3)} {ha1 and round(ha1[1], 3)}")
        check(f"... ({name}) the bed contact check and the orientation are as without it",
              rc["info"].get("bed_contact") == r0["info"].get("bed_contact")
              and rc["info"].get("orientation") == r0["info"].get("orientation")
              and rc["info"].get("plate_down") is True and rc["info"].get("bed_chamfer_mm") == 0.4,
              f"{rc['info'].get('bed_contact')} {r0['info'].get('bed_contact')}")
        p0 = build_part(views, depth_mm=20, wall_mm=2, preview=True)
        pc = build_part(views, depth_mm=20, wall_mm=2, preview=True, fit_profile={"bed_chamfer_mm": 0.4})
        check(f"... ({name}) the preview reports the 0.4 mm the STL gets, and draws the part as designed",
              pc["info"].get("bed_chamfer_mm") == 0.4 and pc["preview"]["mesh"] == p0["preview"]["mesh"]
              and "chamfer" in (pc["info"].get("note") or ""))
    # A cover downloaded open side down (turned back over) stands on its 1.2 mm rim: a full 0.4 mm
    # chamfer from both sides would leave 0.4 mm, under two nozzle lines (0.8 mm).
    rim = build_part(cover_plain, depth_mm=20, wall_mm=1.2, for_print=True, upside_down=True,
                     fit_profile={"bed_chamfer_mm": 0.4})
    mr = as_man(rim["tris"])
    c_used = rim["info"].get("bed_chamfer_mm")
    check("a 1.2 mm rim: the chamfer is cut back to 0.2 mm (0.8 mm left on the bed), warned, the rim stays on the bed",
          c_used is not None and 0 < c_used <= 0.2 + 1e-9 and any("narrower than" in w and "chamfer" in w
                                                                for w in rim["info"]["warnings"])
          and mr.slice(mr.bounding_box()[2] + 0.02).area() > 0.3 * mr.slice(mr.bounding_box()[2] + 1.0).area(),
          f"{c_used} {rim['info']['warnings']}")
    thin = build_part(cover_plain, depth_mm=20, wall_mm=0.6, for_print=True, upside_down=True,
                      fit_profile={"bed_chamfer_mm": 0.4})
    check("a 0.6 mm rim (under two nozzle lines already) gets no bed chamfer, and says so",
          not thin["info"].get("bed_chamfer_mm") and any("too narrow for a bed chamfer" in w for w in thin["info"]["warnings"]),
          f"{thin['info'].get('bed_chamfer_mm')} {thin['info']['warnings']}")
    try:
        build_part(solid_views, depth_mm=10, bed_chamfer_mm=3)
        check("build_part refuses a 3 mm bed chamfer", False, "built")
    except PartError as e:
        check("build_part refuses a 3 mm bed chamfer", "between 0 and 1.5" in str(e), str(e))

    def post(views, **kw):
        return cli.post("/api/export/part", json=dict({"views": views, "depth_mm": 10}, **kw))
    r = post(solid_views, format="stl", fit_profile={"bed_chamfer_mm": 0.4})
    ms = as_man(read_stl(r.data)) if r.status_code == 200 else None
    oo = [x for x in rings_at(ms, 0.1) if x[0] > 0] if ms else []
    check("POST /api/export/part STL with the profile's 0.4: the file is chamfered (99.4 x 59.4 at z 0.1)",
          len(oo) == 1 and np.allclose(oo[0][3], [99.4, 59.4], atol=0.01) and "chamfer" in (r.headers.get("X-CamScan-Info") or ""),
          f"{r.status_code} {oo[0][3] if oo else None}")
    r = post(solid_views, format="obj", fit_profile={"bed_chamfer_mm": 0.4})
    vs = [list(map(float, ln.split()[1:4])) for ln in r.data.decode().splitlines() if ln.startswith("v ")] if r.status_code == 200 else []
    zs = sorted({round(v[2], 3) for v in vs})
    check("... the OBJ for CAD stays sharp (only its two faces' heights)", zs == [0.0, 10.0], str(zs[:6]))
    r = post(solid_views, preview=True, bed_chamfer_mm=0.6)
    check("... a preview with bed_chamfer_mm 0.6 reports it", r.status_code == 200
          and (r.get_json() or {}).get("info", {}).get("bed_chamfer_mm") == 0.6)
    codes = {k: post(solid_views, preview=True, **kw).status_code for k, kw in {
        "too big": {"bed_chamfer_mm": 2}, "negative": {"bed_chamfer_mm": -0.1}, "text": {"bed_chamfer_mm": "lots"},
        "bool": {"bed_chamfer_mm": True}, "list": {"bed_chamfer_mm": [0.4]},
        "profile too big": {"fit_profile": {"bed_chamfer_mm": 1.6}},
        "profile text": {"fit_profile": {"bed_chamfer_mm": "x"}}}.items()}
    codes["NaN"] = cli.post("/api/export/part", data='{"views":{"top":{"points":[[0,0],[100,0],[100,60],[0,60]]}},'
                            '"depth_mm":10,"preview":true,"bed_chamfer_mm":NaN}', content_type="application/json").status_code
    check("junk bed chamfers are a 400, never a 500", all(c == 400 for c in codes.values()),
          str({k: c for k, c in codes.items() if c != 400}))

    # --- 3. pin holes -----------------------------------------------------------------------------
    prof = {"hole_comp_mm": 0.3, "slip_mm": 0.5, "snug_mm": 0.25, "press_mm": 0.05}
    holes = [circ(20, 30, 3.1), circ(45, 30, 3.1), circ(70, 30, 3.1), circ(88, 15, 2.6)]
    specs = [{"type": "pin", "d_mm": 6}, {"type": "pin", "size": "6", "fit": "slip"},
             {"type": "pin", "d_mm": 6, "fit": "press"}, {"type": "pin"}]
    r = build_part({"top": dict(TOP, holes=holes, hole_specs=specs)}, depth_mm=10, for_print=False, fit_profile=prof)
    m = as_man(r["tris"])
    got = [hole_at(m, 5, c) for c in ((20, 30), (45, 30), (70, 30), (88, 15))]
    want = [6.25, 6.5, 6.05, 5.25]
    check("pin holes cut pin + the profile's fit: 6 snug / slip / press = 6.25 / 6.5 / 6.05 (no hole comp on top)",
          all(g is not None for g in got) and all(abs(g[1] - w) < 0.02 for g, w in zip(got, want)),
          str([g and round(g[1], 3) for g in got]))
    f = r["info"]["features"]
    check("... info.features carry fit and d_cut, and the label says it plainly",
          [x["fit"] for x in f] == ["snug", "slip", "press", "snug"] and [x["d_cut"] for x in f] == want
          and f[0]["label"] == "6 mm pin, snug fit" and f[1]["size"] == "6", str([x["label"] for x in f]))
    check("... with no size, the nearest stock pin to the trace (5 mm), marked suggested",
          f[3]["size"] == "5" and f[3]["d_nominal"] == 5.0 and f[3].get("suggested") is True, str(f[3]))
    r = build_part({"top": dict(TOP, holes=holes, hole_specs=specs)}, depth_mm=10, for_print=False)
    check("no profile in the request: the built-in Default's fits (slip 0.4, snug 0.2, press 0)",
          [x["d_cut"] for x in r["info"]["features"]] == [6.2, 6.4, 6.0, 5.2], str([x["d_cut"] for x in r["info"]["features"]]))
    r = build_part({"top": dict(TOP, holes=holes[:1], hole_specs=[{"type": "pin", "size": "6.35"}])},
                   depth_mm=10, for_print=False, fit_profile={"hole_comp_mm": 0.3})
    check("a pin size not in the table is its diameter (6.35 + the Default's snug 0.2)",
          abs(r["info"]["features"][0]["d_cut"] - 6.55) < 1e-9, str(r["info"]["features"][0]))
    norm = hf.normalize_specs([{"type": "pin", "d_mm": 6, "fit": "press"}, {"type": "clearance", "size": "M4", "fit": "press"}], 2, "Top view")
    check("normalize_specs: a pin keeps its fit, any other type drops it; normalising twice changes nothing",
          norm[0]["fit"] == "press" and norm[1]["fit"] is None and hf.normalize_specs(norm, 2, "Top view") == norm)
    import holes_table as HT
    check("the table has stock pins (2-20 mm, 1/8-1/2 in) and suggest() finds the nearest",
          {"3", "6", "8", "10", '1/4"'} <= set(HT.sizes("pin")) and HT.suggest(6.1, "pin")["size"] == "6"
          and HT.suggest(6.3, "pin")["size"] == '1/4"')
    j = cli.get("/api/holes/table").get_json() or {}
    pin = (j.get("fits") or {}).get("pin") or {}
    check("GET /api/holes/table: pin rows, and fits.pin {fits, default snug, field, words, rule}",
          bool((j.get("types") or {}).get("pin")) and pin.get("fits") == ["slip", "snug", "press"]
          and pin.get("default") == "snug" and pin.get("field", {}).get("press") == "press_mm"
          and all(pin.get("words", {}).get(k) for k in ("slip", "snug", "press")) and "compensation" in pin.get("rule", ""))
    hv = dict(TOP, holes=[circ(30, 30, 3), circ(70, 30, 3)])
    codes = {k: post({"top": dict(hv, hole_specs=s)}, preview=True).status_code for k, s in {
        "bad fit": [{"type": "pin", "d_mm": 6, "fit": "tight"}, None],
        "fit a list": [{"type": "pin", "d_mm": 6, "fit": ["snug"]}, None],
        "pin size junk": [{"type": "pin", "size": "fat"}, None],
        "pin d junk": [{"type": "pin", "d_mm": "x"}, None]}.items()}
    codes["slip out of range"] = post({"top": dict(hv, hole_specs=[{"type": "pin", "d_mm": 6}, None])}, preview=True,
                                      fit_profile={"snug_mm": 2}).status_code
    check("junk pin specs and fits are a 400", all(c == 400 for c in codes.values()), str(codes))
    r = cli.post("/api/fitcheck", json={"views": {"top": dict(hv, hole_specs=[{"type": "pin", "d_mm": 6}, None])},
                                        "depth_mm": 10, "fitcheck": {"view": "top", "kind": "svg"}})
    check("the fit check labels it '6 mm pin, snug fit (cut 6.2)'",
          r.status_code == 200 and b"6 mm pin, snug fit (cut 6.2)" in r.data, r.data[:200] if r.status_code != 200 else "")
    pat = fitcheck.pattern_for_view({"features": [{"role": "top", "u": 0, "v": 0, "d_cut": 8.2, "d_nominal": 8,
                                                   "type": "pin", "label": "8 mm pin, snug fit"}]}, "top")
    check("... pattern_for_view keeps the label and the cut size", pat["holes"][0]["size_text"] == "8 mm pin, snug fit (cut 8.2)")

    # --- 4. the profile's bed chamfer ------------------------------------------------------------
    g = cli.get("/api/fit/profiles").get_json() or {}
    check("the built-in Default profile has a 0.4 mm bed chamfer",
          (g.get("profiles") or {}).get("Default", {}).get("bed_chamfer_mm") == 0.4, json.dumps(g)[:200])
    s = cli.post("/api/fit/profiles", json={"name": "ASA", "profile": {"bed_chamfer_mm": 0.6}, "active": True}).get_json() or {}
    s2 = cli.post("/api/fit/profiles", json={"name": "ASA", "profile": {"bed_chamfer_mm": 0}}).get_json() or {}
    bad = [cli.post("/api/fit/profiles", json={"name": "ASA", "profile": {"bed_chamfer_mm": v}}).status_code
           for v in (1.6, -0.1, "x", None, True)]
    check("a profile saves its bed chamfer (0.6, then 0 to turn it off); out of range or not a number is a 400",
          s.get("profiles", {}).get("ASA", {}).get("bed_chamfer_mm") == 0.6
          and s2.get("profiles", {}).get("ASA", {}).get("bed_chamfer_mm") == 0.0 and all(c == 400 for c in bad),
          f"{bad}")
    with open(os.environ["CAMSCAN_FIT_PROFILES"], "w", encoding="utf-8") as fh:
        json.dump({"active": "Old", "profiles": {"Old": {"hole_comp_mm": 0.1}}}, fh)
    g = cli.get("/api/fit/profiles").get_json() or {}
    check("a profile saved before the field existed reads back with the Default's 0.4",
          g.get("profiles", {}).get("Old", {}).get("bed_chamfer_mm") == 0.4)

    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    return 0 if not _failures else 1


if __name__ == "__main__":
    sys.exit(main())
