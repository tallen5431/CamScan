"""Square up and the face-height correction together: either order, the same answer.

The customer's step-pad cover: the ruler lies on the cover's top face and the outline traced
is its bottom edge, 45 mm lower. Square up makes the photo exact on the RULER's plane; a face
45 mm farther from the camera then reads about h/(D-h) off (-4% at a metre). Square up's
plane_distance_mm (D, the camera's perpendicular distance to the ruler's plane) is what moves
the scale to that face: H_h = diag(k, k, 1) H_ruler with k = (D-h)/D.

Standalone: python tests/unit_square_up_height.py. Prints one [PASS]/[FAIL] line per check
and UNIT_RESULT: PASS / FAIL; exits non-zero on a failure. Every photo here is synthetic: an
exact pinhole projection (tests/synthetic_camera.py), and one rendered, supersampled photo
put through /api/square_up as the page sends it.
"""
import base64
import math
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from synthetic_camera import camera, project  # noqa: E402
from square_up import square_up, square_up_from_gravity  # noqa: E402
from camera_geometry import (default_focal_px, homography_at_height,  # noqa: E402
                             homography_mm_at_height, plane_distance_from_homography_mm)

RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append(bool(ok))
    print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")


BOARD_W, BOARD_L = 320.0, 800.0       # the cover's bottom edge, mm
RULER_W, RULER_L = 30.0, 500.0        # a steel rule lying on the cover's top face (z = 0)
LINE_MM = 400.0                       # the scale line drawn down the ruler's middle


def to_mm(H, p):
    q = np.asarray(H, float) @ np.array([p[0], p[1], 1.0])
    return q[:2] / q[2]


def board_sizes(H, corners_px):
    """Width at each end and the length (mean of the two long sides), in mm, of the board's
    four image corners [near-left, near-right, far-right, far-left]."""
    q = [to_mm(H, p) for p in corners_px]
    w0 = float(np.linalg.norm(q[1] - q[0]))
    w1 = float(np.linalg.norm(q[2] - q[3]))
    L = 0.5 * (float(np.linalg.norm(q[3] - q[0])) + float(np.linalg.norm(q[2] - q[1])))
    return w0, w1, L


def board_corners(h):
    return np.array([[-BOARD_W / 2, -BOARD_L / 2, h], [BOARD_W / 2, -BOARD_L / 2, h],
                     [BOARD_W / 2, BOARD_L / 2, h], [-BOARD_W / 2, BOARD_L / 2, h]])


def pct(v, true):
    return 100.0 * (v / true - 1.0)


def scene(f, W, Hh, tilt, dist, h):
    """Exact image positions: ruler edges, scale line, board corners at z = h, gravity."""
    K, R, t = camera(f, W, Hh, tilt, dist)
    e1 = project(K, R, t, np.array([[-RULER_W / 2, -RULER_L / 2, 0.0], [-RULER_W / 2, RULER_L / 2, 0.0]]))
    e2 = project(K, R, t, np.array([[RULER_W / 2, -RULER_L / 2, 0.0], [RULER_W / 2, RULER_L / 2, 0.0]]))
    line = project(K, R, t, np.array([[0.0, -LINE_MM / 2, 0.0], [0.0, LINE_MM / 2, 0.0]]))
    corners = project(K, R, t, board_corners(h))
    perp = float((-R.T @ t)[2])                    # the camera's height over z = 0
    g = R @ np.array([0.0, 0.0, -1.0])             # gravity in the camera's axes
    return e1.tolist(), e2.tolist(), line.tolist(), corners, perp, g.tolist()


def ring_from(corners, n=12):
    out = []
    for i in range(4):
        a, b = np.asarray(corners[i], float), np.asarray(corners[(i + 1) % 4], float)
        out += [(a + (b - a) * s).tolist() for s in np.linspace(0, 1, n, endpoint=False)]
    return out


def main():
    W, Hh, F = 1500, 2000, 1444.0

    # 1) Exact projection, every reference, a grid of tilts, distances and heights.
    worst_D = worst_after = 0.0
    lines = []
    for tilt in (0, 10, 25, 35):
        for dist in (600, 900):
            for h in (-45.0, 30.0):
                e1, e2, line, corners, perp, g = scene(F, W, Hh, tilt, dist, h)
                from square_up import long_sides
                sides = long_sides(ring_from(corners))
                refs = {"ruler": square_up(e1, e2, line, LINE_MM, W, Hh, F, min_converge_deg=0.0),
                        "part": square_up(sides[0], sides[1], line, LINE_MM, W, Hh, F),
                        "phone": square_up_from_gravity(g, line, LINE_MM, W, Hh, F, surface="level")}
                for name, res in refs.items():
                    D = res["plane_distance_mm"]
                    worst_D = max(worst_D, abs(D / perp - 1.0))
                    before = board_sizes(res["H"], corners)
                    after = board_sizes(homography_mm_at_height(res["H"], D, h), corners)
                    errs = [abs(pct(after[0], BOARD_W)), abs(pct(after[1], BOARD_W)), abs(pct(after[2], BOARD_L))]
                    worst_after = max(worst_after, max(errs))
                    expect = 100.0 * h / (D - h)
                    if name == "ruler" and dist == 900:
                        lines.append(f"{tilt}°/{dist}mm/h{h:+.0f}: L {pct(before[2], BOARD_L):+.2f}% "
                                     f"(h/(D-h) {expect:+.2f}%) -> {pct(after[2], BOARD_L):+.4f}%")
                    if abs(pct(before[2], BOARD_L) - expect) > 0.05:
                        worst_after = max(worst_after, 99.0)
    check("exact projection: plane_distance_mm is the true perpendicular distance (0-35°, 600/900 mm, "
          "ruler / part / phone)", worst_D < 5e-4, f"worst {100 * worst_D:.4f}%")
    check("exact projection: the ruler-plane error is h/(D-h); corrected, both widths and the length "
          "within 0.05%", worst_after < 0.05, f"worst after {worst_after:.5f}%; " + "; ".join(lines))

    # 2) D from Square up matches the pose's; the mm form matches homography_at_height.
    e1, e2, line, corners, perp, g = scene(F, W, Hh, 25, 900, -45.0)
    res = square_up(e1, e2, line, LINE_MM, W, Hh, F, min_converge_deg=0.0)
    D = res["plane_distance_mm"]
    Dp = plane_distance_from_homography_mm(res["H"], F, W / 2, Hh / 2)
    Ha = homography_mm_at_height(res["H"], D, -45.0)
    Hb = homography_at_height(res["H"], 1.0, F, W / 2, Hh / 2, -45.0)
    la, lb = board_sizes(Ha, corners), board_sizes(Hb, corners)
    rel = max(abs(x / y - 1.0) for x, y in zip(la, lb))
    check("plane_distance_mm == plane_distance_from_homography_mm (f, centre)",
          abs(Dp / D - 1.0) < 1e-6, f"D {D:.3f} mm, pose {Dp:.3f} mm")
    check("homography_mm_at_height agrees with homography_at_height on lengths", rel < 1e-6, f"worst {rel:.2e}")

    # 3) The algebra: composes, re-applying is a no-op, 0 is the ruler's plane.
    H0 = np.array(res["H"])
    a1 = np.array(homography_mm_at_height(homography_mm_at_height(H0, D, -20.0), D, -45.0, from_height_mm=-20.0))
    a2 = np.array(homography_mm_at_height(H0, D, -45.0))
    a3 = np.array(homography_mm_at_height(a2, D, -45.0, from_height_mm=-45.0))
    a4 = np.array(homography_mm_at_height(a2, D, 0.0, from_height_mm=-45.0))
    nrm = np.abs(a2).max()
    check("at(at(H,0→-20),-20→-45) == at(H,0→-45); h→h is a no-op; back to 0 is H",
          np.abs(a1 - a2).max() / nrm < 1e-12 and np.abs(a3 - a2).max() / nrm < 1e-12
          and np.abs(a4 - H0 / H0[2, 2]).max() / nrm < 1e-12,
          f"{np.abs(a1 - a2).max() / nrm:.1e}, {np.abs(a3 - a2).max() / nrm:.1e}, {np.abs(a4 - H0).max() / nrm:.1e}")
    errs = []
    for bad in ([[1, 0], [0, 1]], [[float("nan"), 0, 0], [0, 1, 0], [0, 0, 1]], [[0] * 3] * 3):
        try:
            homography_mm_at_height(bad, 800.0, 10.0)
            errs.append("accepted")
        except ValueError:
            pass
    for D_, h_, h0_ in ((0.5, 1.0, 0.0), (float("inf"), 1.0, 0.0), (800.0, 600.0, 0.0), (800.0, 270.0, 0.0),
                        (800.0, -10.0, float("nan")), (800.0, -267.0, 0.0)):
        try:
            homography_mm_at_height(H0, D_, h_, from_height_mm=h0_)
            errs.append(f"accepted D={D_} h={h_} h0={h0_}")
        except ValueError:
            pass
    check("homography_mm_at_height refuses junk with a ValueError", not errs, ", ".join(errs) or "all refused")

    # 4) The focal length: assumed (68° view) and 25% off.
    e1, e2, line, corners, perp, g = scene(F, W, Hh, 25, 900, -45.0)
    fd = default_focal_px(W, Hh)
    ra = square_up(e1, e2, line, LINE_MM, W, Hh, None, min_converge_deg=0.0)
    sa = board_sizes(homography_mm_at_height(ra["H"], ra["plane_distance_mm"], -45.0), corners)
    ea = [pct(sa[0], BOARD_W), pct(sa[1], BOARD_W), pct(sa[2], BOARD_L)]
    check("no lens data (assumed f, %.1f%% off a 26 mm lens): each size within 1%%" % (100 * (fd / F - 1)),
          max(abs(v) for v in ea) < 1.0, "widths %+.2f%% %+.2f%%, length %+.2f%%" % tuple(ea))
    rw = square_up(e1, e2, line, LINE_MM, W, Hh, F * 1.25, min_converge_deg=0.0)
    sw = board_sizes(homography_mm_at_height(rw["H"], rw["plane_distance_mm"], -45.0), corners)
    ew = [pct(sw[0], BOARD_W), pct(sw[1], BOARD_W), pct(sw[2], BOARD_L)]
    check("f 25% long: the length still within 1% (the widths' error is Square up's own tilt error)",
          abs(ew[2]) < 1.0, "widths %+.2f%% %+.2f%%, length %+.2f%%" % tuple(ew))

    # 5) A rendered photo through /api/square_up, cropped as the page crops it.
    import app as appmod
    cli = appmod.server.test_client()
    img, line, corners, tick_info = render_photo()
    body = page_body(img, line, ring_from(corners, 20))
    j0 = cli.post("/api/square_up", json=dict(body, reference="ruler", height_mm=0)).get_json()
    j1 = cli.post("/api/square_up", json=dict(body, reference="ruler", height_mm=-45)).get_json()
    jp = cli.post("/api/square_up", json=dict(body, reference="part", height_mm=-45)).get_json()
    ok = all(j and j.get("ok") for j in (j0, j1, jp))
    if not ok:
        check("rendered photo: /api/square_up answered", False, f"{j0}, {j1}, {jp}")
    else:
        b0 = board_sizes(j0["H"], corners)
        b1 = board_sizes(j1["H"], corners)
        bp = board_sizes(jp["H"], corners)
        e_b = [pct(b0[0], BOARD_W), pct(b0[1], BOARD_W), pct(b0[2], BOARD_L)]
        e_1 = [pct(b1[0], BOARD_W), pct(b1[1], BOARD_W), pct(b1[2], BOARD_L)]
        e_p = [pct(bp[0], BOARD_W), pct(bp[1], BOARD_W), pct(bp[2], BOARD_L)]
        mean_w1 = pct((b1[0] + b1[1]) / 2, BOARD_W)
        # Each correction alone, then both: the page's plain line scale (uniform), the line
        # scale moved to the face (calibrationOverlay._lineScalePlane: Z = f * mm/px), Square
        # up alone (the ruler's plane), and Square up at the face.
        base = LINE_MM / math.hypot(line[1][0] - line[0][0], line[1][1] - line[0][1])
        Z = RF * base
        uni = np.diag([base, base, 1.0])
        lin = np.diag([base * (Z + 45.0) / Z, base * (Z + 45.0) / Z, 1.0])
        table = []
        for name, Hx in (("line only", uni), ("line + height", lin), ("Square up only", np.array(j0["H"])),
                         ("both", np.array(j1["H"]))):
            sx = board_sizes(Hx, corners)
            table.append((name, pct(sx[0], BOARD_W), pct(sx[1], BOARD_W), pct(sx[2], BOARD_L)))
        both = table[-1]
        check("rendered photo, 20° tilt, outline 45 mm below the ruler: both corrections together well under 1%",
              max(abs(v) for v in both[1:]) < 1.0,
              "; ".join("%s: W %+.2f%%/%+.2f%%, L %+.2f%%" % t for t in table))
        check("rendered photo, at the ruler's plane: the bottom edge's length reads about -4%",
              -5.0 < e_b[2] < -3.3, "widths %+.2f%% %+.2f%%, length %+.2f%% (D %.0f mm)" % (*e_b, j0["plane_distance_mm"]))
        check("rendered photo, ruler reference at -45 mm: L within 0.3%, mean W within 0.6%, each end within 1.2%",
              abs(e_1[2]) < 0.3 and abs(mean_w1) < 0.6 and max(abs(e_1[0]), abs(e_1[1])) < 1.2,
              "widths %+.2f%% %+.2f%% (mean %+.2f%%), length %+.2f%%; applied %s, change %s%%" % (
                  e_1[0], e_1[1], mean_w1, e_1[2], j1.get("applied_height_mm"), j1.get("height_change_pct")))
        check("rendered photo, part reference at -45 mm: every size within 0.1%",
              max(abs(v) for v in e_p) < 0.1, "widths %+.3f%% %+.3f%%, length %+.3f%%" % tuple(e_p))
        rc = (j1.get("ruler_check") or {}).get("width_mm") or [0, 0]
        check("rendered photo: the ruler check is read at the ruler's own plane (about 30 mm), unchanged by the height",
              all(abs(v - RULER_W) < 0.6 for v in rc) and rc == (j0.get("ruler_check") or {}).get("width_mm"),
              f"ruler {rc} mm at -45, {(j0.get('ruler_check') or {}).get('width_mm')} at 0")
        Hr = np.array(j1["H_ruler"])
        check("rendered photo: H_ruler at -45 is H at 0; height_reason null; the fields are there",
              np.abs(Hr - np.array(j0["H"])).max() < 1e-12 and j1.get("height_reason") is None
              and j1.get("applied_height_mm") == -45 and j0.get("applied_height_mm") == 0
              and isinstance(j1.get("plane_distance_mm"), float),
              f"D {j1.get('plane_distance_mm')} mm, change {j1.get('height_change_pct')}%")
        # Order independence through the endpoints: Square up at -45, or at 0 then /api/plane.
        pl = cli.post("/api/plane", json={"homography": j0["H"], "homography_maps": "px_to_mm",
                                          "height_mm": -45, "from_height_mm": 0,
                                          "plane_distance_mm": j0["plane_distance_mm"]}).get_json()
        Hpl = np.array(pl.get("homography") or np.zeros((3, 3)))
        Hs = np.array(j1["H"])
        relm = np.abs(Hpl - Hs).max() / np.abs(Hs).max()
        check("square_up(height -45) == /api/plane(square_up(0), 0→-45)", pl.get("ok") and relm < 1e-12,
              f"max rel diff {relm:.1e}, change {pl.get('height_change_pct')}%")
        pl0 = cli.post("/api/plane", json={"homography": j1["H"], "homography_maps": "px_to_mm",
                                           "height_mm": 0, "from_height_mm": -45,
                                           "plane_distance_mm": j1["plane_distance_mm"]}).get_json()
        rel0 = np.abs(np.array(pl0["homography"]) - np.array(j0["H"])).max() / np.abs(np.array(j0["H"])).max()
        plN = cli.post("/api/plane", json={"homography": j0["H"], "homography_maps": "px_to_mm",
                                           "height_mm": -45, "plane_distance_mm": None, "focal_px": 1444.0,
                                           "image_size": {"width": 1500, "height": 2000}}).get_json()
        relN = np.abs(np.array(plN["homography"]) - Hs).max() / np.abs(Hs).max() if plN.get("ok") else 1.0
        check("/api/plane: -45 → 0 is H_ruler again; with D null (an old save) the pose gives the same H",
              rel0 < 1e-12 and relN < 1e-5, f"{rel0:.1e}, D from pose {plN.get('plane_distance_mm')} vs "
              f"{j0['plane_distance_mm']} ({relN:.1e})")
        # Too far: kept at the ruler's plane, with the reason.
        jf = cli.post("/api/square_up", json=dict(body, reference="ruler", height_mm=-400)).get_json()
        check("|h| ≥ D/3: still squared up, at the ruler's plane, with the reason",
              jf.get("ok") and jf.get("applied_height_mm") == 0 and "third of the way" in (jf.get("height_reason") or "")
              and np.abs(np.array(jf["H"]) - np.array(j0["H"])).max() < 1e-12, repr(jf.get("height_reason")))

    # 6) Junk.
    codes = {}
    for v in ("x", "nan", 1e6, [1], True, {"a": 1}, "inf", -501):
        r = cli.post("/api/square_up", json=dict(body, height_mm=v))
        jj = r.get_json() or {}
        codes[repr(v)] = (r.status_code, bool(jj.get("reason")))
    check("/api/square_up: a bad height_mm is a 400 with a reason",
          all(c == (400, True) for c in codes.values()), str(codes))
    rs = cli.post("/api/square_up", json=dict(body, reference="part", height_mm="-45")).get_json()
    check("/api/square_up: a numeric string height is taken", rs.get("ok") and rs.get("applied_height_mm") == -45,
          f"applied {rs.get('applied_height_mm')}")

    Hg = [[0.5, 0.01, 3.0], [0.0, 0.52, 4.0], [1e-6, 2e-5, 1.0]]
    good = {"homography": Hg, "homography_maps": "px_to_mm", "height_mm": -45, "from_height_mm": 0,
            "plane_distance_mm": 900.0}
    bad = {
        "maps": dict(good, homography_maps="px_to_inches"),
        "maps_num": dict(good, homography_maps=3),
        "D0": dict(good, plane_distance_mm=0),
        "Dneg": dict(good, plane_distance_mm=-5),
        "Dnan": dict(good, plane_distance_mm=float("nan")),
        "Dhuge": dict(good, plane_distance_mm=1e9),
        "Dstr": dict(good, plane_distance_mm="x"),
        "Dbool": dict(good, plane_distance_mm=True),
        "h1_far": dict(good, height_mm=900),
        "h1_nan": dict(good, height_mm=float("nan")),
        "h1_str": dict(good, height_mm="x"),
        "h1_missing": {k: v for k, v in good.items() if k != "height_mm"},
        "h0_far": dict(good, from_height_mm=-600),
        "h0_list": dict(good, from_height_mm=[1]),
        "third": dict(good, height_mm=-300),
        "third_h0": dict(good, from_height_mm=300),
        "noD_nosize": dict(good, plane_distance_mm=None),
        "noD_badsize": dict(good, plane_distance_mm=None, image_size={"width": -1, "height": 10}),
        "degenerate": dict(good, homography=[[1, 2, 3], [2, 4, 6], [0, 0, 1]]),
        "zero_h22": dict(good, homography=[[1, 0, 0], [0, 1, 0], [0, 0, 0]]),
        "ragged": dict(good, homography=[[1, 0], [0, 1]]),
        "bigint": dict(good, plane_distance_mm=10 ** 400),
    }
    got = {}
    for k, b in bad.items():
        r = cli.post("/api/plane", json=b)
        got[k] = (r.status_code, (r.get_json() or {}).get("error"), bool((r.get_json() or {}).get("reason")))
    okp = cli.post("/api/plane", json=good).get_json()
    check("/api/plane px_to_mm: good body answers; every bad one is a 400 with a code and a reason",
          okp.get("ok") and all(v[0] == 400 and v[1] and v[2] for v in got.values()),
          f"good change {okp.get('height_change_pct')}%; " + ", ".join(f"{k}:{v[0]}/{v[1]}" for k, v in got.items()))
    rng = random.Random(7)
    pool = [None, True, 0, -1, 1e308, float("nan"), "x", "px_to_mm", [], [1, 2, 3], {}, {"width": 5},
            [[1, 0, 0], [0, 1, 0], [0, 0, 1]], [[0] * 3] * 3, 10 ** 30, -45, 400, "-45", [[1, "a", 0]] * 3]
    keys = ["homography", "homography_maps", "height_mm", "from_height_mm", "plane_distance_mm", "focal_px",
            "image_size", "marker_size_mm", "edge_px"]
    fives = []
    for i in range(60):
        b = {k: rng.choice(pool) for k in keys if rng.random() < 0.7}
        if rng.random() < 0.5:
            b["homography_maps"] = "px_to_mm"
        r = cli.post("/api/plane", json=b)
        if r.status_code >= 500:
            fives.append(b)
        b2 = dict(body, height_mm=rng.choice(pool), reference=rng.choice(["ruler", "part", "auto", 5, None]))
        if i < 12:     # Square up does real work: a dozen is enough to show it never 500s
            r2 = cli.post("/api/square_up", json=b2)
            if r2.status_code >= 500:
                fives.append({"square_up": b2.get("height_mm"), "reference": b2.get("reference")})
    check("about 70 random bodies (seeded): never a 500", not fives, str(fives[:3]))

    ok = all(RESULTS)
    print(f"UNIT_RESULT: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------
# The rendered photo: the cover on a light ground, its dark skirt down to the bottom edge 45 mm
# below the top, the top face, and a bright steel rule with ticks lying on the top.
RW, RH, RF, RTILT, RDIST, SS = 1500, 2000, 1444.0, 20.0, 1100.0, 4


def render_photo():
    K, R, t = camera(RF, RW, RH, RTILT, RDIST)
    big = np.full((RH * SS, RW * SS), 175, np.uint8)
    shift = 8

    def poly(P3, grey):
        uv = project(K, R, t, np.asarray(P3, float))
        pts = np.round((uv * SS + (SS - 1) / 2.0) * (1 << shift)).astype(np.int32)    # pixel centres
        cv2.fillPoly(big, [pts], int(grey), lineType=cv2.LINE_AA, shift=shift)

    h = -45.0
    bottom = board_corners(h)
    # The skirt: the cover's sloped sides, from the bottom edge up to a top face 15 mm in.
    poly(bottom, 48)
    inset = 15.0
    top = np.array([[-BOARD_W / 2 + inset, -BOARD_L / 2 + inset, 0.0], [BOARD_W / 2 - inset, -BOARD_L / 2 + inset, 0.0],
                    [BOARD_W / 2 - inset, BOARD_L / 2 - inset, 0.0], [-BOARD_W / 2 + inset, BOARD_L / 2 - inset, 0.0]])
    poly(top, 72)
    x0, x1 = -RULER_W / 2, RULER_W / 2
    poly([[x0, -RULER_L / 2, 0], [x1, -RULER_L / 2, 0], [x1, RULER_L / 2, 0], [x0, RULER_L / 2, 0]], 215)
    # Ticks along the left edge every 2 mm, longer every 10 mm: what a real rule shows.
    for i in range(int(RULER_L / 2) - 2):
        y = -RULER_L / 2 + 4 + 2 * i
        ln = 9.0 if i % 5 == 0 else 5.0
        poly([[x0, y - 0.25, 0], [x0 + ln, y - 0.25, 0], [x0 + ln, y + 0.25, 0], [x0, y + 0.25, 0]], 60)
    small = cv2.resize(big, (RW, RH), interpolation=cv2.INTER_AREA)
    img = cv2.cvtColor(small, cv2.COLOR_GRAY2BGR)
    line = project(K, R, t, np.array([[0.0, -LINE_MM / 2, 0.0], [0.0, LINE_MM / 2, 0.0]])).tolist()
    corners = project(K, R, t, bottom)
    return img, line, corners, None


def page_body(img, line, outline):
    """The request the page sends (calibrationOverlay.squareUp): the photo round the scale
    line, cropped with a margin of 0.3 L + 20 px and capped at 2400 px."""
    Hh, W = img.shape[:2]
    (ax, ay), (bx, by) = line
    L = math.hypot(bx - ax, by - ay)
    m = 0.3 * L + 20
    x0, y0 = max(0, math.floor(min(ax, bx) - m)), max(0, math.floor(min(ay, by) - m))
    x1, y1 = min(W, math.ceil(max(ax, bx) + m)), min(Hh, math.ceil(max(ay, by) + m))
    k = min(1.0, 2400.0 / max(1, x1 - x0, y1 - y0))
    crop = img[y0:y1, x0:x1]
    if k != 1.0:
        crop = cv2.resize(crop, (max(1, round((x1 - x0) * k)), max(1, round((y1 - y0) * k))), interpolation=cv2.INTER_AREA)
    ok, enc = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 92])
    durl = "data:image/jpeg;base64," + base64.b64encode(enc.tobytes()).decode()
    return {"outline": outline, "ruler": line, "ruler_mm": LINE_MM, "image_w": W, "image_h": Hh,
            "focal_px": RF, "ruler_image": durl, "ruler_box": [x0, y0, k]}


if __name__ == "__main__":
    sys.exit(main())
