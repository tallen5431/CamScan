"""Several photos at once: /api/calibrate, which stores the extras of a multi-photo pick.

A phone cannot drag files onto a page, and the upload box sent it straight to the camera,
so photos went in one at a time. Now the picker returns several; the first opens as usual
and the others are calibrated here and stored in the job. Checked:
  - a photo with the wallet card in it comes back with its marker found and its scale,
    in the photo's own pixels, and the size it was decoded at;
  - a photo with no marker still comes back (ok, no marker);
  - junk is refused in words: no image, not an image, a file type the app does not take.

    python tests/unit_batch_upload.py
"""
import base64
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def card_photo(w=2000, h=1500, px_per_mm=12.0):
    """The wallet card's front, flat on a grey surface: its 30 mm marker is 360 px."""
    import cv2
    import numpy as np
    import make_wallet_card as wc
    sheet = wc.png(dpi=600)
    k = 600 / 25.4
    front = sheet[int(10.0 * k):int((10.0 + wc.CH) * k), int(8.0 * k):int((8.0 + wc.CW) * k)]
    sc = px_per_mm / k
    front = cv2.resize(front, (int(front.shape[1] * sc), int(front.shape[0] * sc)), interpolation=cv2.INTER_AREA)
    rng = np.random.default_rng(3)
    img = np.clip(np.full((h, w, 3), (120, 128, 135), float) + rng.normal(0, 5, (h, w, 3)), 0, 255).astype(np.uint8)
    y0, x0 = (h - front.shape[0]) // 2, (w - front.shape[1]) // 2
    img[y0:y0 + front.shape[0], x0:x0 + front.shape[1]] = front
    return cv2.GaussianBlur(img, (0, 0), 0.7)


def durl(img, ext=".jpg"):
    import cv2
    ok, enc = cv2.imencode(ext, img)
    mime = "image/jpeg" if ext == ".jpg" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(enc.tobytes()).decode()


def main():
    import numpy as np
    import app as appmod
    cli = appmod.server.test_client()

    r = cli.post("/api/calibrate", json={"image": durl(card_photo()), "filename": "IMG_0001.jpg"})
    j = r.get_json() or {}
    cal = j.get("calib") or {}
    ms = cal.get("markers") or []
    mpp = ms[0].get("mm_per_px") if ms else None
    check("a photo with the wallet card: its marker and scale come back, in the photo's pixels",
          r.status_code == 200 and j.get("ok") and len(ms) == 1 and mpp and abs(mpp - 1 / 12.0) / (1 / 12.0) < 0.02
          and j.get("width") == 2000 and j.get("height") == 1500 and cal.get("marker_size_mm"),
          f"status {r.status_code}, markers {len(ms)}, mm/px {mpp} (true {1 / 12.0:.4f}), size {j.get('width')}x{j.get('height')}")

    plain = np.full((900, 1200, 3), 170, np.uint8)
    r2 = cli.post("/api/calibrate", json={"image": durl(plain, ".png"), "filename": "part.png"})
    j2 = r2.get_json() or {}
    check("a photo with no marker still comes back, with none found",
          r2.status_code == 200 and j2.get("ok") and not (j2.get("calib") or {}).get("markers"), str(j2)[:120])

    bad = {
        "no image": cli.post("/api/calibrate", json={"filename": "a.jpg"}),
        "not an image": cli.post("/api/calibrate", json={"image": "data:image/jpeg;base64,AAAA", "filename": "a.jpg"}),
        "wrong type": cli.post("/api/calibrate", json={"image": durl(plain), "filename": "a.exe"}),
        "junk body": cli.post("/api/calibrate", data="nope", content_type="application/json"),
    }
    codes = {k: (v.status_code, (v.get_json() or {}).get("error")) for k, v in bad.items()}
    check("junk is refused in words, never a 500",
          all(c == 400 and isinstance(e, str) and e for c, e in codes.values()), str(codes))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_batch_upload ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
