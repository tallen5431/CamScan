"""What the phone writes into a photo besides the picture, and what CamScan does with it.

  - photo_info reads the lens (and calls a 0.5x ultra-wide one out), the shutter (a slow one
    is said), when it was taken, the phone, and never the location; junk never raises.
  - The tilt: an iPhone's maker-note accelerometer and CamScan's own camera comment both
    give gravity in the upright photo's camera axes — which way the photo was turned on the
    sensor included — and a Top/Side hint from it.
  - Square up from that tilt is exact for a part on a level table and for an upright face
    seen from the side, whatever way the phone was pitched, rolled or turned; /api/square_up
    uses it with no outline ("phone"), after the ruler in "auto", offers it as the other
    choice after the part's sides, and refuses a photo without one in words.
  - /api/calibrate (the extra photos of a pick) carries the photo's info.

    python tests/unit_phone_data.py
"""
import base64
import json
import math
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


# ---- a tiny EXIF writer (TIFF IFDs), for synthetic photos ---------------------------------
def _ifd(entries, start, le):
    """entries: [(tag, type, value)] -> bytes of one IFD placed at `start` (offsets relative
    to the TIFF start), its out-of-line data after it."""
    f = "<" if le else ">"
    n = len(entries)
    head = struct.pack(f + "H", n)
    data = b""
    data_at = start + 2 + 12 * n + 4
    body = b""
    for tag, typ, val in sorted(entries, key=lambda e: e[0]):
        if typ == 2:
            raw = val.encode() + b"\x00"
            cnt = len(raw)
        elif typ == 3:
            raw, cnt = struct.pack(f + "H", val), 1
        elif typ == 4:
            raw, cnt = struct.pack(f + "I", val), 1
        elif typ in (5, 10):
            c = "II" if typ == 5 else "ii"
            raw = b"".join(struct.pack(f + c, *v) for v in val)
            cnt = len(val)
        elif typ == 7:
            raw, cnt = val, len(val)
        if len(raw) <= 4:
            body += struct.pack(f + "HHI", tag, typ, cnt) + raw.ljust(4, b"\x00")
        else:
            body += struct.pack(f + "HHI", tag, typ, cnt) + struct.pack(f + "I", data_at + len(data))
            data += raw + (b"\x00" if len(raw) % 2 else b"")
    return head + body + struct.pack(f + "I", 0) + data


def exif_app1(ifd0, exif, le=False):
    f = "<" if le else ">"
    hdr = (b"II" if le else b"MM") + struct.pack(f + "HI", 42, 8)
    probe = _ifd(ifd0 + [(0x8769, 4, 0)], 8, le)
    sub_at = 8 + len(probe)
    tiff = hdr + _ifd(ifd0 + [(0x8769, 4, sub_at)], 8, le) + _ifd(exif, sub_at, le)
    payload = b"Exif\x00\x00" + tiff
    return b"\xFF\xE1" + struct.pack(">H", len(payload) + 2) + payload


def apple_makernote(acc):
    rat = [(int(round(v * 100000)), 100000) for v in acc]
    return b"Apple iOS\x00" + b"\x00\x01" + b"MM" + _ifd([(0x0001, 4, 14), (0x0008, 10, rat)], 14, False)


def jpeg(w=400, h=300, segments=()):
    import cv2
    import numpy as np
    ok, enc = cv2.imencode(".jpg", np.full((h, w, 3), 128, np.uint8))
    b = enc.tobytes()
    return b[:2] + b"".join(segments) + b[2:]


def comment(obj):
    t = b"camscan:" + json.dumps(obj).encode()
    return b"\xFF\xFE" + struct.pack(">H", len(t) + 2) + t


# ---- a synthetic camera ---------------------------------------------------------------------
def Rx(a):
    c, s = math.cos(a), math.sin(a)
    return [[1, 0, 0], [0, c, -s], [0, s, c]]


def Ry(a):
    c, s = math.cos(a), math.sin(a)
    return [[c, 0, s], [0, 1, 0], [-s, 0, c]]


def Rz(a):
    c, s = math.cos(a), math.sin(a)
    return [[c, -s, 0], [s, c, 0], [0, 0, 1]]


def main():
    import numpy as np
    import photo_info as pi
    from square_up import SquareUpError, square_up_from_gravity
    import app as appmod
    cli = appmod.server.test_client()

    # ---- lens, shutter, time, phone ---------------------------------------------------
    ifd0 = [(0x010F, 2, "Apple"), (0x0110, 2, "iPhone 15 Pro"), (0x0112, 3, 6), (0x8825, 4, 999)]
    exif = [(0xA405, 3, 13), (0x920A, 5, [(222, 100)]), (0x829A, 5, [(1, 8)]), (0x8827, 3, 800),
            (0x9003, 2, "2026:11:20 14:03:07"), (0x9291, 2, "123"), (0x9011, 2, "-05:00"),
            (0xA434, 2, "iPhone 15 Pro back triple camera 2.22mm f/2.2"),
            (0x927C, 7, apple_makernote([0.0, 0.0, -1.0]))]
    for le in (False, True):
        b = jpeg(300, 400, [exif_app1(ifd0, exif, le)])
        info = pi.photo_info(b, 300, 400)
        codes = [w["code"] for w in info["warnings"]]
        check(f"the lens, shutter, time and phone are read ({'little' if le else 'big'}-endian)",
              info["model"] == "iPhone 15 Pro" and info["focal_35mm"] == 13 and info["lens_kind"] == "ultrawide"
              and abs(info["exposure_s"] - 0.125) < 1e-9 and info["iso"] == 800
              and info["taken"] == "2026-11-20T14:03:07.123-05:00" and abs(info["focal_mm"] - 2.22) < 1e-6,
              json.dumps({k: info[k] for k in ("model", "focal_35mm", "lens_kind", "exposure_s", "taken")}))
        check("the 0.5x lens and the slow shutter are called out", "ultrawide" in codes and "long_exposure" in codes, str(codes))
        check("never the location", "gps" not in json.dumps(info).lower() and "999" not in json.dumps(info))
    main_lens = pi.photo_info(jpeg(segments=[exif_app1([(0x010F, 2, "Google")], [(0xA405, 3, 25), (0x829A, 5, [(1, 120)])])]), 400, 300)
    check("a main-lens photo at a quick shutter: no warnings", main_lens["lens_kind"] == "main" and main_lens["warnings"] == [],
          str(main_lens["warnings"]))
    tele = pi.photo_info(jpeg(segments=[exif_app1([], [(0xA405, 3, 77)])]), 400, 300)
    check("a 3x lens is a tele, fine to measure with", tele["lens_kind"] == "tele" and not tele["warnings"])
    junk = [b"", b"\xFF\xD8", b"\xFF\xD8\xFF\xE1\x00\x10Exif\x00\x00MM\x00*\x00\x00\xff\xff", b"not a jpeg" * 50,
            jpeg(segments=[b"\xFF\xE1\x00\x08Exif\x00\x00"]), jpeg(segments=[b"\xFF\xFE\x00\x0Bcamscan:{"])]
    outs = [pi.photo_info(j, 10, 10) for j in junk]
    check("junk and truncated metadata never raise", all(isinstance(o, dict) and o["gravity"] is None for o in outs))

    # ---- the tilt -----------------------------------------------------------------------
    down = pi.photo_info(jpeg(300, 400, [exif_app1([(0x0112, 3, 6)], [(0x927C, 7, apple_makernote([0.01, -0.02, -0.999]))])]), 300, 400)
    up = pi.photo_info(jpeg(300, 400, [exif_app1([(0x0112, 3, 6)], [(0x927C, 7, apple_makernote([0.0, 0.98, -0.17]))])]), 300, 400)
    check("an iPhone pointed down is a Top view, held upright a Side",
          down["role_hint"] == "top" and down["level_deg"] < 3 and up["role_hint"] == "side" and up["level_deg"] > 75
          and down["gravity_source"] == "apple", f"down {down['level_deg']} {down['role_hint']}, up {up['level_deg']} {up['role_hint']}")
    # Held upright, gravity is down the picture whichever way the phone was turned.
    turns = {}
    for o, acc, size in ((6, [0, 1, 0], (300, 400)), (8, [0, -1, 0], (300, 400)), (1, [1, 0, 0], (400, 300)), (3, [-1, 0, 0], (400, 300))):
        g = pi.photo_info(jpeg(*size, [exif_app1([(0x0112, 3, o)], [(0x927C, 7, apple_makernote(acc))])]), *size)["gravity"]
        turns[o] = g
    check("gravity points down the upright picture for every turn of the phone",
          all(g and abs(abs(g[1]) - 1) < 1e-3 and abs(g[0]) < 1e-3 for g in turns.values())
          and len({math.copysign(1, g[1]) for g in turns.values()}) == 1, str(turns))
    baked = pi.photo_info(jpeg(300, 400, [exif_app1([(0x0112, 3, 1)], [(0x927C, 7, apple_makernote([0, 1, 0]))])]), 300, 400)["gravity"]
    check("a portrait photo turned upright on the way (turn 1) is read as held upright",
          baked and abs(abs(baked[1]) - 1) < 1e-3, str(baked))
    cs = pi.photo_info(jpeg(segments=[comment({"v": 1, "g": [0.1, 0.2, 0.97], "t": "2026-11-29T10:00:00Z", "role": "end"})]), 400, 300)
    check("CamScan's own camera: its gravity, time and the role chosen",
          cs["capture"] == "camscan" and cs["gravity_source"] == "camscan" and cs["role_hint"] == "end"
          and cs["taken"].startswith("2026-11-29") and 12 < cs["level_deg"] < 14, json.dumps({k: cs[k] for k in ("gravity", "level_deg", "role_hint")}))
    steep = pi.photo_info(jpeg(segments=[comment({"g": [0, 0.3, 0.95]})]), 400, 300)
    check("a Top view well off straight down suggests Square up from the tilt",
          any(w["code"] == "tilted" for w in steep["warnings"]), str(steep["warnings"]))

    # ---- Square up from the tilt: exact --------------------------------------------------
    W, H, f = 4000, 3000, 3000.0
    K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]])

    def run(Rw, C, ruler, pairs, **kw):
        Rw = np.asarray(Rw, float)

        def proj(P):
            pc = Rw.T @ (np.array(P, float) - C)
            q = K @ pc
            return q[:2] / q[2]
        g = (Rw.T @ np.array([0, 0, -1.0])).tolist()
        r = square_up_from_gravity(g, [proj(ruler[0]).tolist(), proj(ruler[1]).tolist()], math.dist(*ruler), W, H, f, **kw)
        Hm = np.array(r["H"])

        def m(p):
            q = Hm @ np.array([p[0], p[1], 1.0])
            return q[:2] / q[2]
        errs = [abs(np.linalg.norm(m(proj(a)) - m(proj(b))) / math.dist(a, b) - 1) for a, b in pairs]
        return max(errs), r, g
    R_down = np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1.0]])
    worst, worst_t = 0.0, 0.0
    for pitch in (0, 7, 15, 25, 35):
        for roll in (0, 5, -10):
            for yaw in (0, 40, 130):
                Rw = np.array(Rz(math.radians(yaw))) @ np.array(Rx(math.radians(pitch))) @ np.array(Ry(math.radians(roll))) @ R_down
                e, r, _g = run(Rw, np.array([20, -10, 380.0]), [[-50, 0, 0], [50, 0, 0]],
                               [([-70, -60, 0], [90, 50, 0]), ([0, -80, 0], [0, 80, 0])])
                worst, worst_t = max(worst, e), max(worst_t, r["tilt_deg"])
    check("a part on a level table: every length true however the phone was held (to 35°)",
          worst < 1e-9, f"worst error {worst:.1e} at up to {worst_t:.0f}°")
    R_side = np.column_stack([[1, 0, 0], [0, 0, -1], [0, 1, 0]]).astype(float)
    worst = 0.0
    for pitch in (-20, -6, 0, 9, 25):
        for roll in (0, 6, -8):
            Rw = R_side @ np.array(Rx(math.radians(pitch))) @ np.array(Rz(math.radians(roll)))
            e, r, _g = run(Rw, np.array([0, -400.0, 40]), [[-50, 0, 0], [50, 0, 0]],
                           [([-60, 0, -10], [80, 0, 90]), ([0, 0, 0], [0, 0, 100])])
            worst = max(worst, e)
    check("an upright face from the side: the phone's pitch and roll squared away", worst < 1e-9 and r["surface"] == "upright",
          f"worst error {worst:.1e}")
    try:
        square_up_from_gravity([0, 0, 1], [[0, 0], [100, 0]], 50, W, H, f, surface="upright")
        refused = False
    except SquareUpError:
        refused = True
    check("an upright face from a phone pointing straight down is refused", refused)

    # Round trip through the photo: an iPhone portrait shot's maker note squares it up.
    Rw = np.array(Rx(math.radians(18))) @ np.array(Ry(math.radians(-6))) @ R_down
    _e, _r, g = run(Rw, np.array([0, 0, 400.0]), [[-50, 0, 0], [50, 0, 0]], [([-1, 0, 0], [1, 0, 0])])
    acc = [-g[0], g[1], g[2]]                                   # display = portrait for turn 6
    ph = pi.photo_info(jpeg(300, 400, [exif_app1([(0x0112, 3, 6)], [(0x927C, 7, apple_makernote(acc))])]), 300, 400)
    gg = np.array(ph["gravity"]) / np.linalg.norm(ph["gravity"])
    check("the maker note's tilt comes back as the camera's own (sign aside)",
          abs(abs(float(gg @ np.array(g))) - 1) < 1e-6, f"{ph['gravity']} vs {g}")

    # ---- the endpoint ------------------------------------------------------------------------
    def sq(**body):
        r = cli.post("/api/square_up", json=dict({"ruler": [[1000, 1500], [3000, 1500]], "ruler_mm": 100, "image_w": W,
                                                  "image_h": H, "focal_px": f}, **body))
        return r.status_code, r.get_json() or {}
    box = [[900, 1000], [3100, 1000], [3100, 2000], [900, 2000]]
    c, j = sq(reference="phone", gravity=[0, 0.25, 0.97])
    check("'phone' squares up from the tilt alone, no outline needed",
          c == 200 and j.get("ok") and j["reference"] == "phone" and j["surface"] == "level" and 14 < j["tilt_deg"] < 15,
          str({k: j.get(k) for k in ("ok", "error", "reference", "tilt_deg")}))
    c, j = sq(outline=box, gravity=[0, 0.25, 0.97])
    check("'auto' with no ruler edges uses the phone's tilt before the part's sides, and offers them",
          c == 200 and j.get("reference") == "phone" and j.get("other") == "part", str({k: j.get(k) for k in ("reference", "other")}))
    c, j = sq(outline=box, gravity=[0, 0.25, 0.97], reference="part")
    check("the part's sides on request, with the phone offered back", c == 200 and j.get("reference") == "part" and j.get("other") == "phone",
          str({k: j.get(k) for k in ("reference", "other")}))
    c, j = sq(outline=box)
    check("without a tilt, auto is as before (the part's sides)", c == 200 and j.get("reference") == "part" and j.get("other") is None)
    c, j = sq(reference="phone")
    check("'phone' on a photo without a tilt is refused in words", c == 200 and not j.get("ok") and "tilt" in j.get("error", ""), j.get("error"))
    for bad in ([0, 0, float("nan")], [0, 0], "down", [0, 0, 0], [1e400, 0, 0]):
        try:
            c, j = sq(outline=box, gravity=bad)
        except (ValueError, OverflowError):
            c, j = 200, {"reference": "part"}
        if not (c == 200 and j.get("reference") == "part"):
            check("a junk tilt is ignored", False, f"{bad!r} -> {c} {j.get('reference')}")
            break
    else:
        check("a junk tilt is ignored", True)

    # ---- /api/calibrate carries it --------------------------------------------------------------
    b = jpeg(400, 300, [exif_app1([(0x0110, 2, "Pixel 9")], [(0xA405, 3, 14)]), comment({"g": [0, 0, 1]})])
    r = cli.post("/api/calibrate", json={"image": "data:image/jpeg;base64," + base64.b64encode(b).decode(), "filename": "a.jpg"})
    p = ((r.get_json() or {}).get("calib") or {}).get("photo") or {}
    check("/api/calibrate returns the photo's info with its calibration",
          r.status_code == 200 and p.get("model") == "Pixel 9" and p.get("lens_kind") == "ultrawide" and p.get("role_hint") == "top",
          str({k: p.get(k) for k in ("model", "lens_kind", "role_hint")}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_phone_data ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
