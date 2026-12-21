"""Typed holes, hole patterns, typed distances, fit profile and rounded corners in the 3D part.

Fit is where the time goes on a custom car part: a test part went to the customer to check
that the holes met the mounting points on the truck's steel step. So a hole can be typed
(an M4 clearance, a countersink, an insert, a nut trap, a trim clip, slotted, blind), its
centre can be pinned to calipered distances, and a pattern traced on the MATING part can be
placed on the part. Every check here builds a synthetic part, slices the solid and measures
the hole it cut:
  - clearance / plain / trim / pilot holes fit back to their table diameter;
  - a countersink's head diameter at the face it starts from, near or far;
  - a counterbore's head diameter and depth; an insert's blind depth; a nut trap's
    across-flats and height; a slot's length;
  - bosses round the holes of a hollow cover (and none when turned off);
  - typed distances move the centres to the numbers, and conflicting ones are reported;
  - a hole pattern lands centred on the target view, moved by dx/dy, turned by rot;
  - the fit profile's hole compensation widens the cut; shrink is applied to the print only;
  - 'near' means the face the photo saw: a Side hole, and the Top of an open-top tray;
  - round_mm / fillet_mm remove the right area, and too large a radius is refused;
  - junk specs are a 400, never a 500; untyped holes build exactly as before;
  - GET /api/holes/table and holes_table.suggest (pin holes, posts and the bed chamfer are in
    unit_part_fit.py).

    python tests/unit_hole_features.py
"""
import json
import math
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def circ(cx, cy, r, n=72):
    return [[cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)] for k in range(n)]


def rect(w, h, x=0.0, y=0.0):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def as_man(tris):
    import manifold3d as mf
    m = mf.Mesh(vert_properties=np.asarray(tris, np.float32).reshape(-1, 3),
                tri_verts=np.arange(len(tris) * 3, dtype=np.uint32).reshape(-1, 3))
    merged = m.merge()
    return mf.Manifold(merged if isinstance(merged, mf.Mesh) else m)


# Slices are taken with the chosen axis turned to Z: (x, y, z) -> (other1, other2, axis).
_PERM = {2: (0, 1, 2), 1: (0, 2, 1), 0: (1, 2, 0)}


def rings_at(man, at, axis=2):
    """[(signed area, centroid, equal-area d, extent)] of every ring in a slice."""
    a, b, c = _PERM[axis]
    M = np.zeros((3, 4))
    M[0, a] = M[1, b] = M[2, c] = 1.0
    out = []
    for poly in man.transform(M).slice(at).to_polygons():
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


def _smallest(man, at, near, axis, sign, tol):
    best = None
    for ar, cen, d, ext in rings_at(man, at, axis):
        if ar * sign > 0 and np.hypot(*(cen - np.asarray(near))) < tol and (best is None or d < best[1]):
            best = (cen, d, ext)
    return best


def hole_at(man, at, near, axis=2, tol=2.0):
    """The smallest hole ring (clockwise) in a slice centred within tol of `near`, or None."""
    return _smallest(man, at, near, axis, -1, tol)


def solid_ring_at(man, at, near, axis=2, tol=2.0):
    """The smallest outer (counter-clockwise) ring centred near `near`: a boss in a slice."""
    return _smallest(man, at, near, axis, 1, tol)


def main():
    from part_builder import build_part, PartError
    import holes_table as HT
    import app as appmod
    cli = appmod.server.test_client()

    TOP = {"points": rect(100, 60)}

    def part(holes, specs, depth=10.0, **kw):
        views = kw.pop("views", None) or {"top": dict(TOP, holes=holes, hole_specs=specs)}
        r = build_part(views, depth_mm=depth, for_print=kw.pop("for_print", False), **kw)
        return as_man(r["tris"]), r["info"]

    # --- 1. clearance, plain, trim, pilot: the slice fits back to the table diameter ----
    m, info = part([circ(20, 30, 2.3), circ(45, 30, 2.6), circ(70, 30, 3.0), circ(85, 15, 1.3)],
                   [{"type": "clearance", "size": "M4"}, {"type": "plain", "d_mm": 5.0},
                    {"type": "trim", "size": "6.3"}, {"type": "pilot", "size": "M3"}])
    got = [hole_at(m, 5.0, c) for c in ((20, 30), (45, 30), (70, 30), (85, 15))]
    want = [4.5, 5.0, 6.3, 2.5]
    check("clearance M4 / plain 5 / trim 6.3 / pilot M3 fit back to 4.5 / 5.0 / 6.3 / 2.5 mm",
          all(g is not None for g in got) and all(abs(g[1] - w) < 0.02 for g, w in zip(got, want)),
          str([round(g[1], 3) if g else None for g in got]))
    check("each hole is centred on its traced centre",
          all(g is not None and np.hypot(*(g[0] - c)) < 0.02 for g, c in zip(got, ((20, 30), (45, 30), (70, 30), (85, 15)))))
    f0 = (info.get("features") or [{}])[0]
    check("info.features reports the hole: role, u, v, measured / nominal / cut, label",
          f0.get("role") == "top" and f0.get("src") == "view" and abs(f0.get("u", 0) - 20) < 1e-6
          and abs(f0.get("v", 0) - 30) < 1e-6 and abs(f0.get("d_measured", 0) - 4.6) < 0.01
          and f0.get("d_nominal") == 4.5 and f0.get("d_cut") == 4.5 and f0.get("size") == "M4"
          and "M4" in f0.get("label", "") and f0.get("from") == "near" and f0.get("moved_mm") == 0,
          json.dumps(f0))
    check("the note says what was cut", "Cut 4 sized holes" in (info.get("note") or ""), info.get("note"))
    cs = info["features"][2]
    import hole_features as hf
    errs = [r * (1 - math.cos(math.pi / hf.segments(r))) for r in (0.5, 1.25, 3.15, 6.0, 13.5, 40.0)]
    check("chord error under 0.02 mm at every size: the segment count follows the radius",
          max(errs) < 0.02 and hf.segments(13.5) > hf.segments(1.25), f"{[round(e, 4) for e in errs]} {cs['label']}")

    # --- 2. countersink: head diameter at the face, near and far ---------------------
    row = HT.lookup("countersink", "M4")
    m, _ = part([circ(30, 30, 2.3), circ(70, 30, 2.3)],
                [{"type": "countersink", "size": "M4"}, {"type": "countersink", "size": "M4", "from": "far"}])
    top_near = hole_at(m, 10 - 0.01, (30, 30))
    mid_near = hole_at(m, 5.0, (30, 30))
    bot_far = hole_at(m, 0.01, (70, 30))
    top_far = hole_at(m, 10 - 0.01, (70, 30))
    check("countersink from near: head diameter {} at the Top face, 4.5 below".format(row["head_d"]),
          top_near and mid_near and abs(top_near[1] - (row["head_d"] - 0.02)) < 0.03 and abs(mid_near[1] - 4.5) < 0.02,
          f"{top_near and round(top_near[1], 3)} {mid_near and round(mid_near[1], 3)}")
    check("countersink from far: the head is at the bottom face instead",
          bot_far and top_far and abs(bot_far[1] - (row["head_d"] - 0.02)) < 0.03 and abs(top_far[1] - 4.5) < 0.02,
          f"{bot_far and round(bot_far[1], 3)} {top_far and round(top_far[1], 3)}")

    # --- 3. counterbore: head diameter and depth -------------------------------------
    row = HT.lookup("counterbore", "M3")
    m, _ = part([circ(50, 30, 1.8)], [{"type": "counterbore", "size": "M3"}])
    hd, hh = row["head_d"], row["head_h"]
    a = hole_at(m, 10 - hh + 0.05, (50, 30))
    b = hole_at(m, 10 - hh - 0.05, (50, 30))
    check(f"counterbore M3: {hd} mm head, {hh} mm deep, then the 3.4 mm hole",
          a and b and abs(a[1] - hd) < 0.02 and abs(b[1] - 3.4) < 0.02,
          f"{a and round(a[1], 3)} {b and round(b[1], 3)}")

    # --- 4. insert: blind to the table depth (or the typed depth) ----------------------
    m, info = part([circ(30, 30, 2.0), circ(70, 30, 2.0)],
                   [{"type": "insert", "size": "M3"}, {"type": "insert", "size": "M3", "depth_mm": 4}])
    a, b = hole_at(m, 10 - 5.9, (30, 30)), hole_at(m, 10 - 6.1, (30, 30))
    c, d = hole_at(m, 10 - 3.9, (70, 30)), hole_at(m, 10 - 4.1, (70, 30))
    check("insert M3: a 4.0 mm hole 6 mm deep from the near face, solid below",
          a is not None and abs(a[1] - 4.0) < 0.02 and b is None, f"{a} {b}")
    check("insert with a typed depth of 4 mm stops at 4 mm", c is not None and d is None, f"{c} {d}")
    check("info reports the insert's depth", info["features"][0]["depth_mm"] == 6.0 and info["features"][1]["depth_mm"] == 4.0)

    # --- 5. nut trap: hex from the far face, across flats and height --------------------
    row = HT.lookup("nut", "M3")
    af, h = row["af"] + HT.NUT_FIT_MM, row["h"] + HT.NUT_FIT_MM
    m, _ = part([circ(50, 30, 1.8)], [{"type": "nut", "size": "M3"}])
    a = hole_at(m, h - 0.05, (50, 30))
    b = hole_at(m, h + 0.05, (50, 30))
    check(f"nut trap M3: {af:.1f} mm across flats, {h:.1f} mm deep from the far face, then the clearance hole",
          a and b and abs(a[2][1] - af) < 0.01 and abs(b[1] - 3.4) < 0.02,
          f"{a and np.round(a[2], 3)} {b and round(b[1], 3)}")

    # --- 6. slot: d + travel along u -----------------------------------------------------
    m, info = part([circ(50, 30, 2.3), circ(20, 30, 2.3)],
                   [{"type": "clearance", "size": "M4", "slot": {"dir": "u", "travel_mm": 6}},
                    {"type": "clearance", "size": "M4", "slot": {"dir": "v", "travel_mm": 3}}])
    a, b = hole_at(m, 5, (50, 30)), hole_at(m, 5, (20, 30))
    check("slot along u: 4.5 + 6 = 10.5 mm long, 4.5 wide; along v: 7.5 mm",
          a and b and abs(a[2][0] - 10.5) < 0.03 and abs(a[2][1] - 4.5) < 0.03 and abs(b[2][1] - 7.5) < 0.03,
          f"{a and np.round(a[2], 3)} {b and np.round(b[2], 3)}")
    check("the slot is in the report", info["features"][0]["slot"] == {"dir": "u", "travel_mm": 6.0})

    # --- 7. bosses in a cover --------------------------------------------------------------
    cover = {"top": dict(TOP, holes=[circ(20, 30, 2.3), circ(80, 30, 2.3)],
                         hole_specs=[{"type": "clearance", "size": "M4"}, {"type": "clearance", "size": "M4", "boss": False}])}
    r = build_part(cover, depth_mm=20, wall_mm=2, for_print=False)
    m, info = as_man(r["tris"]), r["info"]
    boss = solid_ring_at(m, 10, (20, 30))
    hole = hole_at(m, 10, (20, 30))
    od = max(4.5 + 2 * 2.0, 4.5 + 4)
    check("a cover's typed hole gets a post: solid round it halfway down the cavity",
          boss is not None and hole is not None and abs(boss[1] - od) < 0.05 and abs(hole[1] - 4.5) < 0.02,
          f"{boss and round(boss[1], 3)} {hole and round(hole[1], 3)}")
    check("boss: false leaves the hole in the deck only", solid_ring_at(m, 10, (80, 30)) is None
          and hole_at(m, 19, (80, 30)) is not None)
    check("the cover went through the general path (bosses built) and says so",
          info.get("kind") == "shell" and info["features"][0]["boss"] is True and info["features"][1]["boss"] is False
          and "boss" in (info.get("note") or ""), info.get("note"))
    check("the cover still downloads plate-down for print",
          build_part(cover, depth_mm=20, wall_mm=2, preview=True)["info"].get("plate_down") is True)

    # A boss never grows into a cavity: the room left for what the part fits over.
    r = build_part({"top": dict(TOP, holes=[circ(50, 30, 2)], hole_specs=[{"type": "insert", "size": "M3", "boss": True}])},
                   depth_mm=20, cavity={"view": "top", "points": rect(80, 40), "open": "min", "depth_mm": 15},
                   for_print=False)
    m = as_man(r["tris"])
    areas = [sum(abs(a) for a in [ra[0] for ra in rings_at(m, z)]) for z in (13.0, 14.9)]
    check("a boss asked for over a 15 mm cavity stays out of it (slices at z 13 and 14.9: just the 6000 - 3200 walls)",
          all(abs(sum(ra[0] for ra in rings_at(m, z)) - 2800) < 1 for z in (13.0, 14.9)),
          f"{[round(a, 1) for a in areas]}")
    check("... the 4 mm insert in the 5 mm deck is warned about, and no boss is claimed",
          any("insert" in w and "no room for a boss" in w for w in r["info"]["warnings"])
          and "boss" not in (r["info"].get("note") or ""), f"{r['info']['warnings']} {r['info'].get('note')}")
    # A nut trap deeper than the plate it is cut into is warned about (cut from the far face).
    r = build_part({"top": dict(TOP, holes=[circ(30, 30, 1.7), circ(70, 30, 1.7)],
                                hole_specs=[{"type": "nut", "size": "M3"}, {"type": "counterbore", "size": "M3"}])},
                   depth_mm=2, for_print=False)
    w = r["info"]["warnings"]
    check("a nut trap through a 2 mm plate is warned about, like the counterbore",
          any("hole 1" in x and "nut trap" in x and "needs" in x for x in w) and any("hole 2" in x and "needs" in x for x in w), str(w))

    # Side-view holes on a cover get collars, not a bar through the inside.
    side = {"points": rect(100, 20)}
    r = build_part({"top": TOP, "side": dict(side, holes=[circ(50, 10, 2.3)],
                                             hole_specs=[{"type": "clearance", "size": "M4"}])},
                   wall_mm=2, for_print=False)
    m = as_man(r["tris"])
    mid = solid_ring_at(m, 30, (50, 10), axis=1)
    check("a Side hole in a cover: collars at the walls, nothing across the inside",
          mid is None and hole_at(m, 1.0, (50, 10), axis=1) is not None
          and solid_ring_at(m, 3.0, (50, 10), axis=1) is not None, f"{mid}")

    # --- 8. typed distances (pins) ---------------------------------------------------------
    m, info = part([circ(20, 30, 2.3), circ(80, 30, 2.3)],
                   [{"type": "clearance", "size": "M4"}, None],
                   views={"top": dict(TOP, holes=[circ(20, 30, 2.3), circ(80, 30, 2.3)],
                                      hole_specs=[{"type": "clearance", "size": "M4"}, None],
                                      pins=[{"a": 0, "b": 1, "mm": 61.0, "src": "calipers"}])})
    a, b = hole_at(m, 5, (19.5, 30)), hole_at(m, 5, (80.5, 30))
    pin = (info.get("pins") or [{}])[0]
    check("a typed 61 mm moves both centres 0.5 mm apart (least movement)",
          a and b and abs(np.hypot(*(a[0] - b[0])) - 61.0) < 0.01 and abs(a[0][0] - 19.5) < 0.01,
          f"{a and np.round(a[0], 3)} {b and np.round(b[0], 3)}")
    check("info.pins reports before and after", pin.get("before_mm") == 60.0 and pin.get("after_mm") == 61.0
          and pin.get("role") == "top" and pin.get("a") == 0 and pin.get("b") == 1, json.dumps(pin))
    check("an untyped hole is moved too, and the move is reported",
          info["features"][1]["type"] is None and info["features"][1]["moved_mm"] == 0.5)
    tri = [circ(10, 30, 2), circ(50, 30, 2), circ(90, 30, 2)]
    r = build_part({"top": dict(TOP, holes=tri, pins=[{"a": 0, "b": 1, "mm": 40}, {"a": 1, "b": 2, "mm": 40},
                                                      {"a": 0, "b": 2, "mm": 85}])}, depth_mm=10, preview=True)
    check("typed distances that disagree are reported, not hidden",
          any("disagree" in w for w in r["info"]["warnings"]), str(r["info"]["warnings"]))
    new, reps = hf.adjust_pins({0: np.array([0.0, 0.0]), 1: np.array([10.0, 0.0]), 2: np.array([0.0, 10.0])},
                               [{"a": 0, "b": 1, "mm": 12}, {"a": 0, "b": 2, "mm": 9}])
    check("least squares meets two consistent pins exactly",
          all(abs(rp["after_mm"] - rp["mm"]) < 1e-6 for rp in reps), str(reps))
    # Five typed distances, each a few mm off the trace and in conflict: the fit settles
    # (no oscillation), stays near the trace, and does not jump when the input is rounded.
    c4 = {0: np.array([38.96, 172.14]), 1: np.array([133.60, 178.92]), 2: np.array([194.89, 164.12]),
          3: np.array([68.42, 197.23])}
    p5 = [{"a": 1, "b": 2, "mm": 55.44}, {"a": 1, "b": 3, "mm": 74.07}, {"a": 0, "b": 3, "mm": 38.24},
          {"a": 0, "b": 1, "mm": 100.35}, {"a": 0, "b": 2, "mm": 156.63}]
    new, reps = hf.adjust_pins(c4, p5)
    new2, _ = hf.adjust_pins({i: np.round(v + 0.0004, 3) for i, v in c4.items()}, p5)
    mv = max(float(np.hypot(*(new[i] - c4[i]))) for i in c4)
    jump = max(float(np.hypot(*(new[i] - new2[i]))) for i in c4)
    check("conflicting typed distances converge near the trace, and rounding the input changes little",
          not any(rp["kept"] for rp in reps) and mv < 15 and jump < 0.01
          and all(abs(rp["after_mm"] - rp["mm"]) < 1.0 for rp in reps), f"moved {mv:.2f}, jump {jump:.4f}")
    rng = np.random.default_rng(3)
    far = 0
    for _ in range(300):
        n = int(rng.integers(3, 7))
        pts = rng.uniform(0, 200, (n, 2))
        tr = {i: pts[i] + rng.normal(0, 1.0, 2) for i in range(n)}
        pp = [{"a": a, "b": b, "mm": float(np.hypot(*(pts[a] - pts[b]))) + (rng.normal(0, 2) if rng.random() < 1 / 3 else 0)}
              for a in range(n) for b in range(a + 1, n) if np.hypot(*(pts[a] - pts[b])) > 20]
        nw, _ = hf.adjust_pins(tr, pp)
        far += max(float(np.hypot(*(nw[i] - tr[i]))) for i in tr) > 30
    check("300 random pin sets with typos: no hole thrown far from its trace", far == 0, f"{far} moved > 30 mm")
    r = build_part({"top": dict(TOP, holes=tri[:2], pins=[{"a": 0, "b": 1, "mm": 50}])}, depth_mm=10, preview=True)
    check("a centre moved more than 3 mm is a warning", any("moved 5.0 mm" in w for w in r["info"]["warnings"]),
          str(r["info"]["warnings"]))

    # --- 9. hole pattern from the mating part ------------------------------------------------
    pat = {"points": rect(40, 20), "holes": [circ(5, 10, 2.3), circ(35, 10, 2.3)],
           "hole_specs": [{"type": "clearance", "size": "M4"}] * 2, "target": "top", "dx_mm": 5}
    r = build_part({"top": TOP, "pattern": pat}, depth_mm=10, for_print=False, features=True)
    m, info = as_man(r["tris"]), r["info"]
    a, b = hole_at(m, 5, (40, 30)), hole_at(m, 5, (70, 30))
    check("pattern: centred on the Top, moved 5 mm along u: holes at (40, 30) and (70, 30)",
          a and b and np.hypot(*(a[0] - [40, 30])) < 0.02 and np.hypot(*(b[0] - [70, 30])) < 0.02 and abs(a[1] - 4.5) < 0.02,
          f"{a and np.round(a[0], 3)} {b and np.round(b[0], 3)}")
    check("pattern holes are reported with src 'pattern' on the Top's frame",
          [(f["role"], f["src"], f["i"]) for f in info["features"]] == [("top", "pattern", 0), ("top", "pattern", 1)]
          and abs(info["features"][0]["u"] - 40) < 1e-6)
    check("features: true returns the outlines, the pattern's placed too",
          "top" in info.get("feature_outlines", {}) and
          np.allclose(np.asarray(info["feature_outlines"]["pattern"]).min(axis=0), [35, 20]))
    r = build_part({"top": TOP, "pattern": dict(pat, rot=1, dx_mm=0, pins=[{"a": 0, "b": 1, "mm": 32}])},
                   depth_mm=10, for_print=False)
    m = as_man(r["tris"])
    a, b = hole_at(m, 5, (50, 14)), hole_at(m, 5, (50, 46))
    check("pattern turned a quarter and pinned to 32 mm: holes at (50, 14) and (50, 46)",
          a and b and abs(a[0][1] - 14) < 0.02 and abs(b[0][1] - 46) < 0.02,
          f"{a and np.round(a[0], 3)} {b and np.round(b[0], 3)}")
    try:
        build_part({"top": TOP, "pattern": dict(pat, target="end")}, depth_mm=10, preview=True)
        ok = False
    except PartError as e:
        ok = "no End view" in str(e)
    check("a pattern for a view that is not there is refused in words", ok)

    # --- 10. hole compensation ---------------------------------------------------------------
    m, info = part([circ(30, 30, 2.3), circ(70, 30, 2.3)], [{"type": "clearance", "size": "M4"}, None],
                   fit_profile={"hole_comp_mm": 0.2})
    a, b = hole_at(m, 5, (30, 30)), hole_at(m, 5, (70, 30))
    check("hole_comp 0.2 widens the typed hole to 4.7 mm, and leaves the traced one",
          a and b and abs(a[1] - 4.7) < 0.02 and abs(b[1] - 4.6) < 0.02 and info["features"][0]["d_cut"] == 4.7,
          f"{a and round(a[1], 3)} {b and round(b[1], 3)}")

    # --- 11. shrink: the printed file only -----------------------------------------------------
    fp = {"shrink_xy_pct": 1.0, "shrink_z_pct": 0.5}
    pr = build_part({"top": TOP}, depth_mm=10, fit_profile=fp, for_print=True)
    cad = build_part({"top": TOP}, depth_mm=10, fit_profile=fp, for_print=False)
    pv = build_part({"top": TOP}, depth_mm=10, fit_profile=fp, preview=True)
    ep = np.ptp(np.asarray(pr["tris"]).reshape(-1, 3), axis=0)
    ec = np.ptp(np.asarray(cad["tris"]).reshape(-1, 3), axis=0)
    epv = np.ptp(np.asarray(pv["preview"]["mesh"]["v"]), axis=0)
    check("shrink scales the print 101 x 60.6 x 10.05; CAD and the preview stay 100 x 60 x 10",
          np.allclose(ep, [101, 60.6, 10.05], atol=1e-4) and np.allclose(ec, [100, 60, 10], atol=1e-4)
          and np.allclose(epv, [100, 60, 10], atol=0.01) and pr["info"].get("shrink") and "shrink" not in cad["info"],
          f"{ep} {ec} {epv}")
    sh = build_part({"top": TOP}, depth_mm=20, wall_mm=2, fit_profile={"shrink_xy_pct": 1.0}, for_print=True)
    check("shrink applies to a Top-only cover's print too",
          sh["info"].get("kind") == "shell" and
          np.allclose(np.ptp(np.asarray(sh["tris"]).reshape(-1, 3), axis=0), [101, 60.6, 20], atol=1e-4))

    # --- 12. 'near' is the face the photo saw ----------------------------------------------------
    r = build_part({"top": TOP, "side": dict(side, holes=[circ(50, 10, 2.3)],
                                             hole_specs=[{"type": "countersink", "size": "M4"}])},
                   for_print=False)
    m = as_man(r["tris"])
    hd = HT.lookup("countersink", "M4")["head_d"]
    a, b = hole_at(m, 0.01, (50, 10), axis=1), hole_at(m, 59.99, (50, 10), axis=1)
    check("a Side view's near face is Y = 0 (the camera's side): the countersink is there",
          a and b and abs(a[1] - (hd - 0.02)) < 0.03 and abs(b[1] - 4.5) < 0.02,
          f"{a and round(a[1], 3)} {b and round(b[1], 3)}")
    r = build_part({"top": TOP, "side": dict(side, flip_h=True, holes=[circ(50, 10, 2.3)],
                                             hole_specs=[{"type": "countersink", "size": "M4"}])},
                   for_print=False)
    m = as_man(r["tris"])
    b = hole_at(m, 59.99, (50, 10), axis=1)
    check("a Side view flipped end for end was shot from the other side: the countersink moves to Y = 60",
          b is not None and abs(b[1] - (hd - 0.02)) < 0.03, f"{b and round(b[1], 3)}")
    tray = {"top": dict(TOP, holes=[circ(50, 30, 2.3)], hole_specs=[{"type": "countersink", "size": "M4"}])}
    r = build_part(tray, depth_mm=20, wall_mm=2, open_side="top", for_print=False)
    m, info = as_man(r["tris"]), r["info"]
    a = hole_at(m, 3.99, (50, 30))
    check("open-top tray: the Top photo looks in, so the countersink opens on the inside of the floor "
          "(on its boss), not under the tray",
          a is not None and abs(a[1] - (hd - 0.02)) < 0.03 and hole_at(m, 0.01, (50, 30)) is not None
          and hole_at(m, 0.01, (50, 30))[1] < 4.6 and info.get("open_side") == "top",
          f"{a and round(a[1], 3)} {hole_at(m, 0.01, (50, 30))}")
    r = build_part({"top": TOP, "end": {"points": rect(60, 20), "holes": [circ(30, 10, 2.3)],
                                        "hole_specs": [{"type": "countersink", "size": "M4"}]}},
                   depth_mm=None, for_print=False, known_mm={"length": 100})
    m = as_man(r["tris"])
    a, b = hole_at(m, 99.99, (30, 10), axis=0), hole_at(m, 0.01, (30, 10), axis=0)
    check("an End view's near face is X = max: the countersink is there",
          a and b and abs(a[1] - (hd - 0.02)) < 0.03 and abs(b[1] - 4.5) < 0.02,
          f"{a and round(a[1], 3)} {b and round(b[1], 3)}")

    # --- 13. mirror carries the holes ---------------------------------------------------------------
    r = build_part({"top": dict(TOP, holes=[circ(20, 30, 2.3)], hole_specs=[{"type": "clearance", "size": "M4"}])},
                   depth_mm=10, mirror=True, for_print=False)
    check("the mirrored twin has its hole mirrored too (X 20 -> 80)", hole_at(as_man(r["tris"]), 5, (80, 30)) is not None)

    # --- 14. rounded corners ----------------------------------------------------------------------
    r = build_part({"top": dict(TOP, round_mm=5)}, depth_mm=10, preview=True)
    want = (6000 - 25 * (4 - math.pi)) * 10
    check("round_mm 5 removes r^2(4 - pi) from a rectangle", abs(r["info"]["volume_mm3"] - want) < 0.002 * want,
          f"{r['info']['volume_mm3']} want {want:.1f}")
    L = {"points": [[0, 0], [100, 0], [100, 30], [50, 30], [50, 60], [0, 60]]}
    r = build_part({"top": dict(L, fillet_mm=5)}, depth_mm=10, preview=True)
    want = (100 * 30 + 50 * 30 + 25 * (1 - math.pi / 4)) * 10
    check("fillet_mm 5 fills the inside corner with r^2(1 - pi/4)", abs(r["info"]["volume_mm3"] - want) < 0.002 * want,
          f"{r['info']['volume_mm3']} want {want:.1f}")
    c = cli.post("/api/export/part", json={"views": {"top": dict(TOP, round_mm=25)}, "depth_mm": 10, "preview": True})
    check("a radius that changes the area over 8% is refused with a reason",
          c.status_code == 422 and "8%" in (c.get_json() or {}).get("error", ""), str(c.get_json()))

    # --- 15. untyped holes exactly as before ----------------------------------------------------
    H3 = [rect(40, 60, 20, 20), rect(20, 20, 100, 40), rect(30, 50, 150, 25)]
    big = {"points": rect(200, 100)}
    r0 = build_part({"top": dict(big, holes=H3)}, depth_mm=10, preview=True)
    r1 = build_part({"top": dict(big, holes=H3, hole_specs=[None, None, None])}, depth_mm=10, preview=True)
    want = (200 * 100 - (40 * 60 + 20 * 20 + 30 * 50)) * 10
    check("untyped holes: (plate - holes) x depth, the same with hole_specs all null",
          abs(r0["info"]["volume_mm3"] - want) < 1 and r1["info"]["volume_mm3"] == r0["info"]["volume_mm3"]
          and r1["info"].get("holes_cut") == {"top": 3} and "features" not in r1["info"])
    s0 = build_part({"top": dict(big, holes=H3)}, depth_mm=20, wall_mm=2)
    s1 = build_part({"top": dict(big, holes=H3, hole_specs=[None] * 3)}, depth_mm=20, wall_mm=2)
    check("a Top-only cover with untyped holes still uses the measured shell builder, unchanged",
          s0["info"].get("kind") == "shell" and np.array_equal(np.asarray(s0["tris"]), np.asarray(s1["tris"])))

    # --- 16. the endpoint: junk is a 400, the download carries the features ---------------------
    def post(views, **kw):
        return cli.post("/api/export/part", json=dict({"views": views, "depth_mm": 10, "preview": True}, **kw))

    hv = dict(TOP, holes=[circ(30, 30, 2.3), circ(70, 30, 2.3)])
    junk = {
        "unknown type": {"top": dict(hv, hole_specs=[{"type": "rivet"}, None])},
        "size not in the table": {"top": dict(hv, hole_specs=[{"type": "clearance", "size": "M7"}, None])},
        "length mismatch": {"top": dict(hv, hole_specs=[None])},
        "not a list": {"top": dict(hv, hole_specs="M4")},
        "spec not an object": {"top": dict(hv, hole_specs=[5, None])},
        "d_mm not finite": {"top": dict(hv, hole_specs=[{"type": "plain", "d_mm": "nan"}, None])},
        "d_mm a bool": {"top": dict(hv, hole_specs=[{"type": "plain", "d_mm": True}, None])},
        "depth out of range": {"top": dict(hv, hole_specs=[{"type": "plain", "depth_mm": -3}, None])},
        "bad from": {"top": dict(hv, hole_specs=[{"type": "plain", "from": "top"}, None])},
        "bad slot dir": {"top": dict(hv, hole_specs=[{"type": "plain", "slot": {"dir": "x", "travel_mm": 3}}, None])},
        "slot travel junk": {"top": dict(hv, hole_specs=[{"type": "plain", "slot": {"dir": "u", "travel_mm": "far"}}, None])},
        "boss junk": {"top": dict(hv, hole_specs=[{"type": "plain", "boss": "yes"}, None])},
        "pin to itself": {"top": dict(hv, pins=[{"a": 0, "b": 0, "mm": 5}])},
        "pin out of range": {"top": dict(hv, pins=[{"a": 0, "b": 7, "mm": 5}])},
        "pin mm missing": {"top": dict(hv, pins=[{"a": 0, "b": 1}])},
        "pin index float": {"top": dict(hv, pins=[{"a": 0.5, "b": 1, "mm": 5}])},
        "too many pins": {"top": dict(hv, pins=[{"a": 0, "b": 1, "mm": 5}] * 65)},
        "pattern target": {"top": TOP, "pattern": dict(pat, target="roof")},
        "pattern not object": {"top": TOP, "pattern": [1, 2]},
        "pattern dx junk": {"top": TOP, "pattern": dict(pat, dx_mm="left")},
        "round junk": {"top": dict(TOP, round_mm="big")},
    }
    codes = {k: post(v).status_code for k, v in junk.items()}
    codes["fit_profile junk"] = post({"top": hv}, fit_profile={"hole_comp_mm": "abc"}).status_code
    codes["fit_profile range"] = post({"top": hv}, fit_profile={"shrink_xy_pct": 99}).status_code
    codes["fit_profile not object"] = post({"top": hv}, fit_profile=[0.2]).status_code
    check("junk hole specs, pins, patterns and fit profiles are a 400", all(c == 400 for c in codes.values()),
          str({k: c for k, c in codes.items() if c != 400}))
    c = post({"top": dict(hv, holes=[hv["holes"][0], [[1, 1], [2, 2]], hv["holes"][1]],
                          hole_specs=[None, {"type": "clearance", "size": "M4"}, {"type": "clearance", "size": "M3"}],
                          pins=[{"a": 0, "b": 2, "mm": 41}])})
    j = c.get_json() or {}
    feats = (j.get("info") or {}).get("features") or []
    check("a ring that cannot be read takes its size with it; the pins follow the kept holes",
          c.status_code == 200 and [f["size"] for f in feats] == [None, "M3"]
          and (j["info"].get("pins") or [{}])[0].get("after_mm") == 41.0, f"{c.status_code} {json.dumps(feats)[:300]}")
    c = cli.post("/api/export/part", json={"views": {"top": dict(hv, hole_specs=[{"type": "insert", "size": "M3"}, None])},
                                           "depth_mm": 10, "format": "stl", "fit_profile": {"hole_comp_mm": 0.1}})
    hdr = json.loads(c.headers.get("X-CamScan-Info") or "{}")
    check("the STL download's X-CamScan-Info carries the features",
          c.status_code == 200 and (hdr.get("features") or [{}])[0].get("size") == "M3"
          and abs(hdr["features"][0]["d_cut"] - 4.1) < 1e-9, json.dumps(hdr.get("features")))
    many = dict(TOP, holes=[circ(5 + 1.5 * k, 30, 0.5) for k in range(60)],
                hole_specs=[{"type": "plain", "d_mm": 1.0}] * 60)
    c = cli.post("/api/export/part", json={"views": {"top": many}, "depth_mm": 10, "format": "stl"})
    hdr = c.headers.get("X-CamScan-Info") or ""
    check("the header stays small with many holes (features cut short, the rest counted)",
          c.status_code == 200 and len(hdr) < 7000 and json.loads(hdr).get("features_more", 0) > 0, f"{c.status_code} {len(hdr)}")
    chain = {"points": rect(2000, 60), "holes": [circ(20 + 15 * k, 30, 1.7) for k in range(64)],
             "hole_specs": [{"type": "clearance", "size": "M3"}] * 64}
    big = {r_: dict(chain) for r_ in ("top",)}
    big["top"]["pins"] = [{"a": k, "b": k + 1, "mm": 30.0} for k in range(63)]
    c = cli.post("/api/export/part", json={"views": big, "depth_mm": 10, "format": "stl"})
    hdr = c.headers.get("X-CamScan-Info") or ""
    hj = json.loads(hdr) if hdr else {}
    check("the whole header is bounded: 64 moved holes give at most 8 warnings and a count of the rest, under 6000 characters",
          c.status_code == 200 and len(hdr) <= 6000 and len(hj.get("warnings") or []) <= 8 and hj.get("warnings_more", 0) > 0,
          f"{c.status_code} {len(hdr)} {len(hj.get('warnings') or [])} more {hj.get('warnings_more')}")
    c = cli.post("/api/export/part", data='{"views":{"top":{"points":[[0,0],[9,0],[9,9]],"holes":[[[1,1],[2,1],[2,2]]],'
                                          '"hole_specs":[{"type":"plain","d_mm":Infinity}]}},"depth_mm":5}',
                 content_type="application/json")
    check("JSON Infinity in a spec is a 4xx, not a 500", 400 <= c.status_code < 500, str(c.status_code))

    # --- 17. the table and the suggestion ------------------------------------------------------
    j = cli.get("/api/holes/table").get_json() or {}
    t = j.get("types") or {}
    shape = {"clearance": {"size", "d"}, "countersink": {"size", "d", "head_d", "angle"},
             "counterbore": {"size", "d", "head_d", "head_h"}, "insert": {"size", "d", "depth"},
             "nut": {"size", "d", "af", "h"}, "pilot": {"size", "d"}, "trim": {"size", "d"},
             "pin": {"size", "d"}}
    check("GET /api/holes/table: every type with its fields, and the suggestion rule",
          j.get("ok") is True and isinstance(j.get("suggest"), str) and set(t) == set(shape)
          and all(t[k] and all(set(r) == shape[k] for r in t[k]) for k in shape))
    sizes = {k: [r["size"] for r in t[k]] for k in t}
    check("the table covers M2-M12, #4-#10 and 1/4-3/8 clearance, inserts M2-M5, clips 6-10 mm",
          {"M2", "M12", "#4", "#10", '1/4"', '5/16"', '3/8"'} <= set(sizes["clearance"])
          and {"M2", "M2.5", "M3", "M4", "M5"} <= set(sizes["insert"])
          and {"6.0", "6.3", "6.5", "7", "8", "9", "10"} <= set(sizes["trim"])
          and {"M2.5", "M5", "#4", "#10"} <= set(sizes["pilot"]))
    s1, s2 = HT.suggest(4.6, "clearance"), HT.suggest(8.9, "countersink")
    check("suggest: 4.6 mm is an M4 clearance (+0.1, metric first on a tie); 8.9 mm matches the M4 countersink head",
          s1["size"] == "M4" and abs(s1["diff_mm"] - 0.1) < 1e-9 and s2["size"] == "M4" and s2["match"] == "head",
          f"{s1} {s2}")
    m, info = part([circ(30, 30, 2.3)], [{"type": "clearance"}])
    check("a typed hole with no size gets the nearest size, marked suggested",
          info["features"][0]["size"] == "M4" and info["features"][0].get("suggested") is True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_hole_features ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
