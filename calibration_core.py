import os, cv2, json, time, tempfile, uuid
import numpy as np
from typing import Dict, Any, Tuple, List, Optional

# External helpers (already in your project)
from detect_squares import detect_dark_squares, detect_dark_squares_robust, MIN_AREA_DEFAULT
from edge_finder import find_main_edges

# ----------------------------
# Tunables / Defaults
# ----------------------------
EDGE_MM_DEFAULT: float = 40.0   # default marker edge in mm — matches the recommended printed marker
PADDING_PX: int = 80            # crop padding around candidate square
DOWNSCALE_FACTOR: float = 1.0   # speed-up for edge finder (1.0 = off)
MAX_EDGES: int = 50             # contours to analyze inside edge_finder (increased for inner squares)
LINE_THICKNESS: int = 3         # overlay poly thickness

# Above this perspective foreshortening (degrees the marker's corners deviate from
# 90°) a single mm/px scale is no longer reliable, so we mark the result low
# confidence and prompt the user to verify. ~2.5° corresponds to ≳8% scale error on
# a tilted square in testing.
PERSPECTIVE_MAX_DEG: float = 2.5
# The same limit when a rectifying homography WAS produced. Linear measurements are then
# corrected onto the marker's plane, so a lot more tilt is tolerable — but the scalar
# mm_per_px (the KPI readout, 2-point circles, the CSV/DXF fallback) is still taken from
# the foreshortened edge and is not corrected by anything. Past this the scalar is wrong
# enough that the user should be told to verify rather than shown a confident number.
PERSPECTIVE_MAX_DEG_CORRECTED: float = 25.0
# Limit on the REAL camera tilt (angle between the optical axis and the marker's normal),
# recovered from the pose rather than inferred from corner angles. Generous on purpose: an
# in-plane length still measures within ~1% at 40 deg, so this is not about scale accuracy —
# it flags a shot steep enough that the whole reference deserves a second look.
TRUE_TILT_MAX_DEG: float = 45.0
# Extra slack when the focal length was GUESSED rather than read from EXIF. The recovered
# angle scales as tan(tilt_recovered) = (f_true/f_assumed) * tan(tilt_true), so a lens guess
# good to only ~+/-25% turns a genuinely flat 30 deg shot into a 37.5 deg reading and a 40 deg
# shot into 48.1 deg. Downgrading a good photo on the strength of a guess is the wrong error
# to make, so the gate is widened until the angle is actually measured.
TILT_GUESS_SLACK_DEG: float = 10.0

# Photo-quality thresholds (on an image downscaled so its long side is ~1000 px, to make
# the numbers resolution-independent). Conservative on purpose — we only NUDGE, never
# block, and a false "blurry" on a low-texture part is more annoying than a missed one.
BLUR_MIN_VAR: float = float(os.getenv("BLUR_MIN_VAR", 35))   # Laplacian variance; below = soft
DARK_MEAN_MAX: float = float(os.getenv("DARK_MEAN_MAX", 45)) # mean 0-255 brightness; below = dark


def _image_quality(img_bgr: np.ndarray) -> Dict[str, Any]:
    """Cheap capture-quality signals so the client can nudge before the user measures a
    photo that will measure poorly. Blur via Laplacian variance (sharp photos have strong
    edge energy; a soft/out-of-focus one does not), brightness via the mean. Best-effort:
    any failure returns 'unknown' rather than breaking the upload."""
    try:
        gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY) if img_bgr.ndim == 3 else img_bgr
        h, w = gray.shape[:2]
        long_side = max(h, w)
        if long_side > 1000:
            s = 1000.0 / long_side
            gray = cv2.resize(gray, (max(1, int(w * s)), max(1, int(h * s))), interpolation=cv2.INTER_AREA)
        blur = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        mean = float(np.mean(gray))
        return {
            "blur_score": round(blur, 1),
            "blurry": blur < BLUR_MIN_VAR,
            "brightness": round(mean, 1),
            "dark": mean < DARK_MEAN_MAX,
        }
    except Exception:
        return {"blur_score": None, "blurry": False, "brightness": None, "dark": False}

# Artifacts policy
SAVE_OVERLAY_IMAGE: bool = False    # keep False to avoid writing overlay jpgs
# Debug images are written into the web-served uploads/ dir under a FIXED name, so leaving
# this on in production means every user's photo is copied to a constant, world-readable URL
# (and concurrent uploads race on the one filename). Off by default; opt in for local
# debugging with CAMSCAN_DEBUG_IMAGES=1.
SAVE_DEBUG_IMAGES: bool = os.getenv("CAMSCAN_DEBUG_IMAGES", "0").strip().lower() in ("1", "true", "yes", "on")

# Known upload image extensions (used to locate the original raw upload for the viewer).
# Retention/cleanup of old uploads lives in the app-level reaper (app.py), not here.
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp")


# ----------------------------
# Small helpers
# ----------------------------
def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax+aw, bx+bw), min(ay+ah, by+bh)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    inter = (x2-x1)*(y2-y1)
    union = aw*ah + bw*bh - inter
    return inter/union if union > 0 else 0.0

def _dedup_rects(rects: List[Tuple[int,int,int,int]], iou_thresh: float=0.6):
    """Remove duplicate detections using IoU threshold (increased from 0.45 to 0.6)."""
    out: List[Tuple[int,int,int,int]] = []
    for r in rects:
        if all(_iou(r, s) < iou_thresh for s in out):
            out.append(r)
    return out

def _pattern_score(rlist: List[Tuple[int,int,int,int]]):
    """Rank a strategy's candidate rects against the ideal 5-square calibration pattern
    (1 outer + 4 pads). Higher is better. Used so a stricter fallback strategy that
    returns FEWER/worse squares never silently replaces a better earlier detection.
    Returns a tuple compared lexicographically:
      (reached_five, closeness_to_five, count)."""
    n = len(rlist)
    if n == 0:
        return (0, -99, 0)
    # Reaching the full 5-pattern beats anything short of it; among sets that did, the
    # one closest to exactly 5 wins; ties break toward more squares.
    return (1 if n >= 5 else 0, -abs(n - 5), n)

def _crop_region(img, x, y, w, h, pad: int):
    H, W = img.shape[:2]
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(W, x + w + pad)
    y1 = min(H, y + h + pad)
    return img[y0:y1, x0:x1], x0, y0

def _avg_side_len(pts: List[Tuple[float,float]]) -> float:
    if len(pts) < 4:
        return 0.0
    p = np.array(pts, dtype=np.float32)
    d = 0.0
    for i in range(4):
        a, b = p[i], p[(i+1) % 4]
        d += float(np.linalg.norm(a-b))
    return d / 4.0


def _marker_confidence(source: str, distortion_deg: float = 0.0,
                       has_homography: bool = False) -> str:
    """Trust level ("high"/"low") for a calibration marker, from how it was measured.

    - "refined": precise edge_finder quad — trustworthy up to a tilt limit.
    - "bbox":    rough rotated-bounding-box fallback used when edge refinement
                 failed (low-contrast/dark backgrounds); can be ~10%+ off → "low".
    - "plain":   a solid square found on the full frame as a last resort. Accurate
                 on a real target, but we are less certain the object we latched
                 onto IS the calibration square → "low" (nudge the user to verify).

    A rectifying homography RAISES the tolerated tilt, it does not remove the limit.
    This used to read ``has_homography or distortion_deg <= PERSPECTIVE_MAX_DEG``, and
    every refined marker carries a homography, so PERSPECTIVE_MAX_DEG gated nothing at
    all — a marker at any distortion reported "high". The homography does rectify linear
    measurements, but the scalar ``mm_per_px`` derived from the foreshortened edge does
    not get corrected, and that scalar is what the KPI readout, 2-point circles and the
    CSV/DXF fallback all use. Past PERSPECTIVE_MAX_DEG_CORRECTED it is too wrong to
    present as "high" without asking the user to verify.
    """
    if source == "refined":
        limit = PERSPECTIVE_MAX_DEG_CORRECTED if has_homography else PERSPECTIVE_MAX_DEG
        if distortion_deg <= limit:
            return "high"
    return "low"


def _pattern_verified(outer_rect, inner_rects) -> bool:
    """True when the detected rects really look like the CamScan target: an outer square
    with four smaller pads, one in each quadrant, all inside it.

    detect_dark_squares falls through to its raw score-sorted candidate list when
    _find_4pad_pattern finds nothing, and says so only in a debug print. calibrate_image
    then treats rects[0] as "outer" and rects[1:] as "pads" purely by area order, so four
    unrelated dark objects in one photo became a verified marker and calibrated the image
    off whichever happened to be biggest — reported as "high" confidence with no warning.
    Check the geometry the pattern actually implies instead of trusting the ordering.
    """
    if not outer_rect or len(inner_rects) != 4:
        return False
    ox, oy, ow, oh = outer_rect
    if ow <= 0 or oh <= 0:
        return False
    ocx, ocy = ox + ow / 2.0, oy + oh / 2.0
    outer_area = float(ow * oh)
    quadrants = set()
    for (ix, iy, iw, ih) in inner_rects:
        if iw <= 0 or ih <= 0:
            return False
        icx, icy = ix + iw / 2.0, iy + ih / 2.0
        # Each pad's centre must sit inside the outer square...
        if not (ox <= icx <= ox + ow and oy <= icy <= oy + oh):
            return False
        # ...and a pad is a fraction of it, never a comparable slab.
        if (iw * ih) > 0.25 * outer_area:
            return False
        # ...nor a speck. A pad is 26.7% of the edge, about 7% of the square's area (and
        # stays near that under tilt). On a customer's paper rubbing four of the five dark
        # 8.4 mm holes (0.04% of a 2150 x 1252 px "outer" — the rubbed area) passed as pads,
        # one per quadrant, and a hole then calibrated the photo at 2.00 mm/px, 5.3x wrong.
        if (iw * ih) < PAD_MIN_AREA_FRAC * outer_area:
            return False
        quadrants.add((icx >= ocx, icy >= ocy))
    return len(quadrants) == 4      # one pad per quadrant — a real 2x2 layout


# A pad's area as a fraction of the outer square's, below which it is not the marker's pad
# (the real one is ~7%; see _pattern_verified).
PAD_MIN_AREA_FRAC: float = 0.015
# A detected marker smaller than this fraction of the photo's long side is not trusted
# without the user saying so: at 1.5% of a 2400 px photo (36 px) a dark hole, a screw head
# or a sticker is as likely as the card, and a wrong guess there scales everything by 5x.
SMALL_MARKER_FRAC: float = 0.015
# Circularity (4*pi*A/P^2) of a filled square is pi/4 = 0.785 and of a disc 1.0. Above this
# the "square" is round: the rubbing's dark 8.4 mm hole refined to a 30 px "marker".
ROUND_CIRCULARITY: float = 0.85


def _marker_shape(img_bgr: np.ndarray, quad) -> Dict[str, Any]:
    """How square the dark blob under a refined marker quad really is.

    The edge finder fits four lines to whatever dark blob it is given, so a filled round hole
    comes back as a clean "square" with corners on its rim. Measured on the blob itself: its
    circularity (pi/4 for a square, 1 for a disc), how much of the fitted quad it fills (1 for
    the marker, pi/4 for a disc inside its own square) and whether its outline simplifies to
    four corners. Returns {"round": bool, "circularity", "fill", "corners"}; "round" is False
    when it cannot be judged (better to keep a real marker than to drop it on a bad crop).
    """
    out: Dict[str, Any] = {"round": False, "circularity": None, "fill": None, "corners": None}
    try:
        q = np.array(quad, dtype=np.float32).reshape(-1, 2)
        if q.shape[0] != 4:
            return out
        H, W = img_bgr.shape[:2]
        x0, y0 = np.floor(q.min(axis=0)).astype(int)
        x1, y1 = np.ceil(q.max(axis=0)).astype(int)
        side = max(x1 - x0, y1 - y0, 4)
        pad = int(max(6, 0.35 * side))
        cx0, cy0 = max(0, x0 - pad), max(0, y0 - pad)
        cx1, cy1 = min(W, x1 + pad + 1), min(H, y1 + pad + 1)
        crop = img_bgr[cy0:cy1, cx0:cx1]
        if crop.size == 0:
            return out
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
        _t, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        cnts, _h = cv2.findContours(bw, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not cnts:
            return out
        c = (q.mean(axis=0) - [cx0, cy0]).astype(float)
        best = None
        for k in cnts:
            if cv2.pointPolygonTest(k, (float(c[0]), float(c[1])), False) >= 0:
                if best is None or cv2.contourArea(k) > cv2.contourArea(best):
                    best = k
        if best is None:
            return out
        area = float(cv2.contourArea(best))
        per = float(cv2.arcLength(best, True))
        qa = float(abs(cv2.contourArea(q)))
        if area <= 0 or per <= 0 or qa <= 0:
            return out
        # A blob much bigger than the quad is the background or the part, not the marker.
        if area > 2.0 * qa:
            return out
        circ = 4.0 * np.pi * area / (per * per)
        fill = area / qa
        approx = cv2.approxPolyDP(best, 0.04 * per, True)
        n = int(len(approx))
        out.update(circularity=round(float(circ), 3), fill=round(float(fill), 3), corners=n)
        out["round"] = bool(circ > ROUND_CIRCULARITY or (0.70 <= fill <= 0.84 and n != 4))
    except Exception as e:      # a judgement, never a reason to lose the calibration
        print(f"     (marker shape check skipped: {e})")
    return out


def _pads_inside(quad, inner_rects) -> int:
    """How many detected pad centres lie inside the refined marker quad."""
    try:
        q = np.array(quad, dtype=np.float32).reshape(-1, 1, 2)
        n = 0
        for (ix, iy, iw, ih) in inner_rects:
            if cv2.pointPolygonTest(q, (ix + iw / 2.0, iy + ih / 2.0), False) >= 0:
                n += 1
        return n
    except Exception:
        return 0


def _record_marker(overlay: np.ndarray,
                   mapped: List[Tuple[float, float]],
                   edge_len_mm: float,
                   source: str,
                   distortion_deg: float,
                   line_thickness: int,
                   homography_corners: Optional[List[Tuple[int, int]]] = None) -> Optional[Dict[str, Any]]:
    """Draw a calibration marker on the overlay and build its data dict.

    Shared by the refined-outer-square and plain-square-fallback paths so both
    always emit the same schema (incl. ``distortion_deg``) and identical overlay
    styling. Returns None when the corners don't yield a positive edge length.

    ``homography_corners`` are the marker's TRUE projected corners (the trapezoid
    from the raw contour, ordered TL,TR,BR,BL), used to build the rectifying
    homography. ``mapped`` (minAreaRect) is still used for the drawn overlay,
    edge_px and stored corners so existing measurements are unchanged.
    """
    px_edge = _avg_side_len(mapped)
    if px_edge <= 0:
        return None
    mm_per_px = float(edge_len_mm) / float(px_edge)

    # Draw the square in YELLOW (0,255,255) with black-outlined corner dots.
    drawn = [(int(round(gx)), int(round(gy))) for (gx, gy) in mapped]
    cv2.polylines(overlay, [np.array(drawn, np.int32)], True, (0, 255, 255), line_thickness)
    for (gx, gy) in drawn:
        cv2.circle(overlay, (gx, gy), 10, (0, 0, 0), -1)
        cv2.circle(overlay, (gx, gy), 7, (0, 255, 255), -1)

    # Perspective homography: image px -> UNIT square (the marker's TRUE corners
    # map to the unit square). Multiplying its output by the real edge_mm gives
    # plane coordinates in mm, so a tilted shot can be measured without
    # foreshortening error, and changing the cube size later needs no recompute.
    # Built from the trapezoidal contour corners; minAreaRect corners would hide
    # the perspective and give a wrong transform.
    homography = _unit_homography(homography_corners) if homography_corners else None

    marker: Dict[str, Any] = {
        "edge_mm": float(edge_len_mm),
        "edge_px": float(px_edge),
        "mm_per_px": float(mm_per_px),
        "source": source,
        "confidence": _marker_confidence(source, distortion_deg, homography is not None),
        "distortion_deg": round(float(distortion_deg), 1),
        "corners": [{"x": round(float(a), 2), "y": round(float(b), 2)} for (a, b) in mapped],
    }
    if homography is not None:
        marker["homography"] = homography

    return marker


def _unit_homography(mapped: List[Tuple[int, int]]) -> Optional[List[List[float]]]:
    """3x3 transform mapping the 4 image-space corners (TL,TR,BR,BL) to the unit
    square [(0,0),(1,0),(1,1),(0,1)]. Returns a nested list, or None on failure."""
    if len(mapped) != 4:
        return None
    src = np.array(mapped, dtype=np.float32)
    dst = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float32)
    try:
        H = cv2.getPerspectiveTransform(src, dst)
    except cv2.error:
        return None
    if not np.all(np.isfinite(H)):
        return None
    return [[float(v) for v in row] for row in H]


def _fallback_square_corners(crop_bgr: np.ndarray, rect_local, polarity: str = "dark"):
    """Best-effort 4 corners for a square when precise edge refinement fails.

    Thresholds the square's own bounding box (``rect_local`` = (x, y, w, h) in crop
    coordinates, from the detector) for the given polarity, takes the largest contour
    and returns its rotated bounding box corners (minAreaRect). Restricting to the
    detected box avoids latching onto neighbouring dark/bright objects in the padded
    crop. Less exact than edge_finder.find_main_edges, but keeps calibration working
    (non-zero scale) instead of giving up. Returns corners in crop coords, or None.
    """
    if crop_bgr is None or crop_bgr.size == 0:
        return None
    H, W = crop_bgr.shape[:2]
    rx, ry, rw, rh = rect_local
    # Expand the detected box slightly to include the full (possibly soft) edge.
    m = max(4, int(0.04 * max(rw, rh)))
    x0 = max(0, int(rx) - m); y0 = max(0, int(ry) - m)
    x1 = min(W, int(rx + rw) + m); y1 = min(H, int(ry + rh) + m)
    if x1 - x0 < 8 or y1 - y0 < 8:
        return None
    sub = crop_bgr[y0:y1, x0:x1]
    gray = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    if polarity == "bright":
        _t, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    else:
        _t, mask = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    c = max(contours, key=cv2.contourArea)
    if cv2.contourArea(c) < 25:
        return None
    box = cv2.boxPoints(cv2.minAreaRect(c))  # 4 (x, y) points, in `sub` coords
    return [(float(px) + x0, float(py) + y0) for (px, py) in box]


# ----------------------------
# Main entry point (used by app)
# ----------------------------
def calibrate_image(img_bgr: np.ndarray,
                    edge_mm: Optional[float] = None,
                    thresholds: Tuple[int,int,int] = (60, 80, 100),
                    use_robust_detection: bool = True,
                    line_thickness: int = LINE_THICKNESS,
                    focal_px: Optional[float] = None
                    ) -> Tuple[Dict[str, Any], np.ndarray]:
    """
    Detect near-square dark regions -> refine with edge_finder -> compute mm/px.
    Returns (calibration_dict, overlay_image_bgr).

    ``focal_px`` is the camera's focal length in pixels, read from the photo's EXIF by the
    caller when it is there. It buys the working DISTANCE, which is what turns the marker's
    plane into a usable 3D reference: see the "camera" block of the returned dict and
    camera_geometry for why out-of-plane error, not tilt, dominates this app's accuracy.
    When it is None a typical phone field of view is assumed and labelled as such.
    """
    start_time = time.time()

    if img_bgr is None or not hasattr(img_bgr, "shape"):
        raise ValueError("calibrate_image: expected a BGR ndarray")

    H, W = img_bgr.shape[:2]
    overlay = img_bgr.copy()

    # pick runtime edge length (argument wins over module default)
    edge_len_mm = float(edge_mm) if edge_mm is not None else float(EDGE_MM_DEFAULT)
    print(f"[Calibration] Using edge length: {edge_len_mm} mm  (module default={EDGE_MM_DEFAULT})")

    # 1) Enhanced multi-threshold detection with fallback strategies
    rects: List[Tuple[int,int,int,int]] = []
    # True when the ONLY detections came from Strategy 4 (last-resort square detection with NO
    # calibration-pattern check). Such a marker might be an unrelated square object rather than
    # the real target, so we never report it as "high" confidence — even if it refines cleanly.
    no_pattern_fallback = False

    if use_robust_detection:
        # Strategy 1: IMPROVED calibration pattern detection
        # Uses enhanced detect_squares.py with CLAHE, adaptive thresholds, relaxed matching
        print("[Calibration] Strategy 1: IMPROVED 4-pad pattern detection")
        dets = detect_dark_squares_robust(
            img_bgr,
            edge_mm=edge_len_mm,
            polarity="bright",                    # Bright regions (works on dark backgrounds)
            enforce_calibration_pattern=True,     # Find 4-pad pattern + outer square
            calibration_outer_only=False,         # Return ALL: outer + 4 pads
            min_area=30,                          # VERY LOW for tiny squares at distance
            max_area_ratio=0.5,
            max_aspect=2.0,                       # More permissive for angled shots
            # Leverages improved defaults from detect_squares.py:
            # - MIN_AREA_DEFAULT: 150 → 50
            # - CLAHE preprocessing for better contrast
            # - Adaptive percentile-based brightness thresholds
            # - Relaxed 4-pad pattern matching (size_ratio_max: 2.0 → 2.5)
            border_margin_frac=0.01,
            debug=True,
        )
        print(f"[Calibration] Strategy 1 found {len(dets)} detections")
        for (_score, x, y, w, h, _mean) in dets:
            rects.append((x, y, w, h))

        # Strategies 2/3 re-run detection with different/stricter params when Strategy 1
        # fell short of the full 5-square pattern. They must NOT blindly overwrite a better
        # earlier result: a stricter pass can return fewer or wrong squares, and rects[0]
        # becomes the sole scale reference reported at high confidence. So we keep the best
        # candidate set seen so far and only adopt a new one when it scores strictly higher.
        best_rects = list(rects)

        # Strategy 2: Try "both" polarity if the best so far is short of the 5-pattern
        if len(best_rects) < 5:
            print(f"[Calibration] Strategy 2: Both polarities (best so far {len(best_rects)}, need 5)")
            dets = detect_dark_squares_robust(
                img_bgr,
                edge_mm=edge_len_mm,
                polarity="both",                  # Both dark and bright
                enforce_calibration_pattern=True,
                calibration_outer_only=False,
                min_area=100,
                max_area_ratio=0.6,
                max_aspect=1.5,
                min_fill_ratio=0.5,
                min_hull_ratio=0.8,
                min_compactness=0.4,
                border_margin_frac=0.01,
                debug=True,
            )
            print(f"[Calibration] Strategy 2 found {len(dets)} detections")
            cand = [(x, y, w, h) for (_score, x, y, w, h, _mean) in dets]
            if _pattern_score(cand) > _pattern_score(best_rects):
                best_rects = cand

        # Strategy 3: Very relaxed for distant/angled shots
        if len(best_rects) < 5:
            print(f"[Calibration] Strategy 3: Very relaxed (best so far {len(best_rects)}, need 5)")
            dets = detect_dark_squares_robust(
                img_bgr,
                edge_mm=edge_len_mm,
                polarity="both",
                enforce_calibration_pattern=True,
                calibration_outer_only=False,
                min_area=50,                      # Very low for distant shots
                max_area_ratio=0.7,
                max_aspect=2.0,                   # Very permissive for angles
                min_fill_ratio=0.4,
                min_hull_ratio=0.75,
                min_compactness=0.3,
                # (no clahe_clip here: detect_dark_squares has no such parameter, so the
                # robust wrapper's kwargs filter dropped it silently — it never did anything.
                # CLAHE is applied unconditionally in _prepare_gray.)
                debug=True,
            )
            print(f"[Calibration] Strategy 3 found {len(dets)} detections")
            cand = [(x, y, w, h) for (_score, x, y, w, h, _mean) in dets]
            if _pattern_score(cand) > _pattern_score(best_rects):
                best_rects = cand

        # Adopt the best candidate set the strategies produced.
        rects[:] = best_rects

        # Strategy 4: Last resort - general square detection without pattern enforcement
        if len(rects) == 0:
            print("[Calibration] Strategy 4: General square detection (no pattern enforcement)")
            dets = detect_dark_squares_robust(
                img_bgr,
                edge_mm=edge_len_mm,
                polarity="both",
                enforce_calibration_pattern=False,  # Disable pattern requirement
                min_area=200,
                max_area_ratio=0.6,
                max_aspect=1.5,
            )
            for (_score, x, y, w, h, _mean) in dets:
                rects.append((x, y, w, h))
            if rects:
                no_pattern_fallback = True   # nothing pattern-verified — cap confidence below
    else:
        # Original multi-threshold approach
        for t in thresholds:
            dets = detect_dark_squares(img_bgr, brightness_thresh=t)
            for (_score, x, y, w, h, _mean) in dets:
                rects.append((x, y, w, h))
    
    # Store pre-dedup count for logging
    pre_dedup_count = len(rects)
    rects = _dedup_rects(rects, iou_thresh=0.6)
    rects = sorted(rects, key=lambda r: r[2]*r[3], reverse=True)

    # Enhanced debug logging
    print("[Calibration] Detection summary:")
    print(f"  - Image size: {W}x{H} ({W*H:,} pixels)")
    print(f"  - Min area threshold: {MIN_AREA_DEFAULT} px² ({MIN_AREA_DEFAULT/(W*H)*100:.3f}%)")
    print(f"  - Candidates before dedup: {pre_dedup_count}")
    print(f"  - Candidates after dedup: {len(rects)}")
    if len(rects) > 0:
        for i, (x, y, w, h) in enumerate(rects[:5], 1):
            print(f"  - Candidate #{i}: pos=({x},{y}) size={w}x{h} area={w*h:,}px² ({w*h/(W*H)*100:.2f}%)")
    else:
        print("  ⚠️  No candidates found - try lowering min_area or adjusting lighting")


    markers: List[Dict[str, Any]] = []
    refinement_failures = 0

    # Separate outer square (largest, first) from inner squares (rest)
    # When calibration_outer_only=False with successful pattern matching:
    #   - rects[0] = outer square (black square)
    #   - rects[1:5] = 4 inner white squares
    # If pattern matching failed, rects might contain unorganized squares

    outer_rect = rects[0] if len(rects) > 0 else None
    inner_rects = rects[1:] if len(rects) > 1 else []

    print("[Calibration] Square separation:")
    print(f"  - Total rects: {len(rects)}")
    print(f"  - Outer square: {'Found' if outer_rect else 'Not found'}")
    print(f"  - Inner squares: {len(inner_rects)} detected")

    if len(rects) == 5:
        print("  ✅ Full calibration pattern detected (1 outer + 4 inner)")
    elif len(rects) > 0:
        print(f"  ⚠️  Incomplete pattern (expected 5, got {len(rects)}) - pattern matching may have failed")
    else:
        print("  ❌ No squares detected")

    # Save debug image showing detected rectangles BEFORE edge refinement.
    # Written OUTSIDE the web-served uploads/ dir, under a unique name, so enabling debug
    # never exposes a user's photo at a public URL and concurrent uploads don't collide.
    if SAVE_DEBUG_IMAGES and len(rects) > 0:
        debug_img = img_bgr.copy()
        for idx, (x, y, w, h) in enumerate(rects):
            color = (0, 255, 255) if idx == 0 else (255, 255, 0)  # Yellow for outer, cyan for inner
            cv2.rectangle(debug_img, (x, y), (x+w, y+h), color, 3)
            cv2.putText(debug_img, f"#{idx}", (x+5, y+25),
                       cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
        debug_dir = os.path.join(os.path.dirname(__file__), "debug_out")
        os.makedirs(debug_dir, exist_ok=True)
        debug_path = os.path.join(debug_dir, f"debug_detected_rects_{uuid.uuid4().hex[:8]}.jpg")
        cv2.imwrite(debug_path, debug_img)
        print(f"  💾 Debug image saved: {debug_path}")

    # Process outer black square for calibration measurement
    print("\n[Calibration] Processing squares for overlay:")
    if outer_rect is not None:
        x, y, w, h = outer_rect
        print(f"  📦 Outer square: pos=({x},{y}) size={w}x{h} area={w*h:,}px²")

        # Crop + optional downscale
        crop, ox, oy = _crop_region(img_bgr, x, y, w, h, PADDING_PX)
        print(f"     Cropped region: {crop.shape[1]}x{crop.shape[0]}px at offset=({ox},{oy})")

        crop_ds = (cv2.resize(
            crop,
            (max(1, int(crop.shape[1]*DOWNSCALE_FACTOR)),
             max(1, int(crop.shape[0]*DOWNSCALE_FACTOR))),
            interpolation=cv2.INTER_AREA
        ) if DOWNSCALE_FACTOR < 1.0 else crop)

        # Find principal quad and corners (using dark polarity for black square)
        print(f"     Finding edges with polarity='dark', max_edges={MAX_EDGES}")
        edge_metrics: Dict[str, Any] = {}
        edge_vis, _n_edges, warped, corners_local = find_main_edges(
            crop_ds, MAX_EDGES, warp=True, polarity="dark", metrics=edge_metrics
        )
        print(f"     Edge detection found {_n_edges} contours, corners={'found' if corners_local else 'NOT FOUND'}")

        corner_source = "refined"
        if not corners_local:
            # Precise refinement failed — fall back to a rotated bounding box so we still
            # produce a (slightly less exact) scale instead of leaving the image uncalibrated.
            # The detected square sits at (x-ox, y-oy) within the crop; scale by DOWNSCALE.
            sc = DOWNSCALE_FACTOR if DOWNSCALE_FACTOR > 0 else 1.0
            rect_local = ((x - ox) * sc, (y - oy) * sc, w * sc, h * sc)
            corners_local = _fallback_square_corners(crop_ds, rect_local, polarity="dark")
            corner_source = "bbox"
            if corners_local:
                print("     ↩︎ Using minAreaRect fallback for outer square corners")

        if corners_local:
            # Map corners back to full image coords
            denom = (DOWNSCALE_FACTOR if DOWNSCALE_FACTOR > 0 else 1.0)
            # Sub-pixel: the corners come from edge fits, and cutting them to whole pixels
            # cost the scale and the tilt correction up to ~1% on an 80 px marker. They are
            # rounded only where they are drawn.
            mapped: List[Tuple[float, float]] = [
                (ox + float(cx) / denom, oy + float(cy) / denom)
                for (cx, cy) in corners_local
            ]

            # A precisely-refined but strongly-foreshortened (tilted) marker still
            # yields a clean rectangle from minAreaRect, so its scale can be off
            # without the corners looking wrong; the distortion drives confidence.
            distortion = float(edge_metrics.get("distortion_deg", 0.0))
            # Map the TRUE trapezoid corners (crop coords) to the full frame for the
            # rectifying homography — same offset/downscale mapping as `mapped`.
            quad_crop = edge_metrics.get("quad")
            # Only when the quad was actually MEASURED. An un-refined minAreaRect box is a
            # rectangle by construction: its 0.0 distortion is an artefact, and a homography
            # built from it rectifies nothing while telling the client the measurement is
            # tilt-corrected. See edge_finder._contour_quad_and_distortion.
            quad_measured = bool(edge_metrics.get("quad_measured", True))
            homography_corners = (
                [(ox + float(qx) / denom, oy + float(qy) / denom) for (qx, qy) in quad_crop]
                if (quad_crop and quad_measured) else None
            )
            if quad_crop and not quad_measured:
                print("     ⚠️  Edge refinement failed — the quad is a bounding rectangle, so its "
                      "0.0° distortion is not a measurement; no homography, confidence capped to low")
            # Prefer the edge-fit trapezoid for the DRAWN quad, stored corners and edge
            # length as well: under tilt it hugs the true edges, whereas the minAreaRect
            # rectangle (mapped) visibly drifts off them and slightly mis-scales. Fall
            # back to minAreaRect only when edge refinement produced no quad.
            draw_corners = homography_corners if homography_corners else mapped
            marker = _record_marker(overlay, draw_corners, edge_len_mm, corner_source, distortion, line_thickness, homography_corners)
            if marker is not None:
                # "high" confidence requires the calibration PATTERN (the outer square AND its
                # inner pads), not just one cleanly-refined square — a lone square could be any
                # square object (a tile, a phone), and trusting it silently yields a wrong scale.
                # Cap to "low" when the pattern isn't sufficiently present: the no-pattern
                # Strategy-4 fallback, or fewer than 3 of the 4 inner pads found.
                # Verify the pads really form the target's 2x2 layout inside the outer square.
                # Counting them was not enough: detect_dark_squares quietly falls through to its
                # raw candidate list when _find_4pad_pattern fails, so four unrelated dark
                # objects passed the `>= 3` test and calibrated the photo off whichever was
                # biggest — at "high" confidence, with no warning anywhere in the UI.
                pattern_ok = _pattern_verified(outer_rect, inner_rects)
                # The pads must be inside the square that was measured, not just inside the
                # rough "outer" candidate: on the rubbing the outer was the whole rubbed area
                # and the edge finder then measured one hole inside it.
                if pattern_ok and _pads_inside(draw_corners, inner_rects) < 3:
                    pattern_ok = False
                    marker["unverified_reason"] = "pattern"
                # A round blob is a hole, a washer or a screw head, never the printed square.
                shape = _marker_shape(img_bgr, draw_corners)
                marker["shape"] = shape
                if shape.get("round"):
                    pattern_ok = False
                    marker["unverified_reason"] = "round"
                elif marker["edge_px"] < SMALL_MARKER_FRAC * max(W, H):
                    pattern_ok = False
                    marker["unverified_reason"] = "small"
                elif not pattern_ok:
                    marker.setdefault("unverified_reason", "pattern")
                # UNVERIFIED means "a square-ish dark thing", not "the CamScan marker". Run on
                # six real customer photos of one part, none of which contained a marker at
                # all, the detector latched onto a shadow or a tyre in every single one and
                # produced scales spanning 6.6x — the same feature would have read 60 mm in
                # one shot and 396 mm in another, shown as millimetres and flagged merely
                # "Approximate". Low confidence was not enough; the client must not apply
                # this as a scale until a human confirms what it is.
                marker["unverified"] = bool(no_pattern_fallback or not pattern_ok
                                            or not quad_measured)
                if marker["confidence"] == "high" and marker["unverified"]:
                    marker["confidence"] = "low"
                    print(f"     ⚠️  Capping confidence to low (pads={len(inner_rects)}, "
                          f"pattern_ok={pattern_ok}, quad_measured={quad_measured}, "
                          f"strat4={no_pattern_fallback})")
                markers.append(marker)
                if marker["confidence"] == "low" and corner_source == "refined":
                    print(f"     ⚠️  Perspective distortion {distortion:.1f}° > {PERSPECTIVE_MAX_DEG}° — flagging low confidence")
                print(f"  ✅ Outer square calibrated ({corner_source}): {marker['edge_px']:.1f}px = {edge_len_mm}mm → {marker['mm_per_px']:.4f} mm/px")
        else:
            refinement_failures += 1
            print("  ⚠️  Outer square failed corner refinement (no fallback contour)")

    # Process inner white squares for visualization only (no calibration measurement)
    print(f"\n  🔲 Processing {len(inner_rects)} inner white squares:")
    for idx, (x, y, w, h) in enumerate(inner_rects, 1):
        print(f"     Inner square #{idx}: pos=({x},{y}) size={w}x{h} area={w*h:,}px²")

        # Crop + optional downscale
        crop, ox, oy = _crop_region(img_bgr, x, y, w, h, PADDING_PX)
        print(f"       Cropped: {crop.shape[1]}x{crop.shape[0]}px at offset=({ox},{oy})")

        crop_ds = (cv2.resize(
            crop,
            (max(1, int(crop.shape[1]*DOWNSCALE_FACTOR)),
             max(1, int(crop.shape[0]*DOWNSCALE_FACTOR))),
            interpolation=cv2.INTER_AREA
        ) if DOWNSCALE_FACTOR < 1.0 else crop)

        # Find principal quad and corners (using bright polarity for white squares)
        print(f"       Finding edges with polarity='bright', max_edges={MAX_EDGES}")
        edge_vis, _n_edges, warped, corners_local = find_main_edges(
            crop_ds, MAX_EDGES, warp=True, polarity="bright"
        )
        print(f"       Edge detection found {_n_edges} contours, corners={'found' if corners_local else 'NOT FOUND'}")

        if corners_local:
            # Map corners back to full image coords
            denom = (DOWNSCALE_FACTOR if DOWNSCALE_FACTOR > 0 else 1.0)
            mapped: List[Tuple[int,int]] = [
                (ox + int(cx / denom), oy + int(cy / denom))
                for (cx, cy) in corners_local
            ]

            # Draw inner square in CYAN (255,255,0)
            cv2.polylines(overlay, [np.array(mapped, np.int32)], True, (255,255,0), line_thickness)
            for (gx, gy) in mapped:
                cv2.circle(overlay, (gx, gy), 8, (0,0,0), -1)
                cv2.circle(overlay, (gx, gy), 5, (255,255,0), -1)

            print(f"  ✅ Inner square #{idx} visualized")
        else:
            refinement_failures += 1
            print(f"  ⚠️  Inner square #{idx} failed corner refinement")

    # Last-resort fallback: no bright-pad pattern yielded a usable scale. Try to
    # detect a plain (unpadded) solid dark square directly on the full frame. This
    # matches the documented target ("a solid black square, optionally with 4 white
    # inner pads") so calibration still works when the pads are absent or unreadable.
    if len(markers) == 0:
        print("\n[Calibration] Fallback: plain dark-square detection on full frame")
        plain_metrics: Dict[str, Any] = {}
        _v, _n, _w, corners_plain = find_main_edges(
            img_bgr, MAX_EDGES, warp=True, polarity="dark", metrics=plain_metrics,
            allow_border=True,  # a full-frame square legitimately touches the edge
        )
        if corners_plain:
            mapped = [(float(cx), float(cy)) for (cx, cy) in corners_plain]
            # Full-frame detection → no crop offset/downscale, so the true corners
            # map with identity.
            quad_plain = plain_metrics.get("quad")
            homography_corners = [(float(qx), float(qy)) for (qx, qy) in quad_plain] if quad_plain else None
            plain_distortion = float(plain_metrics.get("distortion_deg", 0.0))
            marker = _record_marker(overlay, mapped, edge_len_mm, "plain", plain_distortion, line_thickness, homography_corners)
            if marker is not None:
                # A bare square found on the full frame is a guess about what the object IS,
                # so it is never applied as a scale without confirmation.
                marker["unverified"] = True
                shape = _marker_shape(img_bgr, homography_corners or mapped)
                marker["shape"] = shape
                marker["unverified_reason"] = ("round" if shape.get("round") else
                                               "small" if marker["edge_px"] < SMALL_MARKER_FRAC * max(W, H)
                                               else "plain")
                markers.append(marker)
                print(f"  ✅ Plain square calibrated: {marker['edge_px']:.1f}px = {edge_len_mm}mm → {marker['mm_per_px']:.4f} mm/px (verify)")
        else:
            print("  ⚠️  No plain square found either — image will be uncalibrated")

    elapsed = time.time() - start_time
    print("[Calibration] Processing complete:")
    print(f"  - Successfully calibrated: {len(markers)} marker(s)")
    print(f"  - Failed corner refinement: {refinement_failures}")
    print(f"  - Total processing time: {elapsed:.3f}s")
    if len(markers) > 0:
        print(f"  - Time per marker: {elapsed/len(markers):.3f}s")
    if len(markers) == 0 and len(rects) > 0:
        print("  ⚠️  All candidates failed corner refinement - check image quality and marker clarity")
    # Global averages. Only VERIFIED markers set the usable scale: averaging in a shadow the
    # detector mistook for a marker is how a photo with no reference at all ends up quoting
    # millimetres.
    verified = [m for m in markers if not m.get("unverified")]
    mm_per_px_vals = [m["mm_per_px"] for m in (verified or markers)] or [0.0]
    mm_per_px_avg = float(np.mean(mm_per_px_vals))
    px_per_mm_avg = (1.0 / mm_per_px_avg) if mm_per_px_avg > 0 else 0.0

    # Overall confidence: "high" only if a precisely-refined marker was found;
    # "low" if we had to fall back (bbox/plain) — the UI warns and suggests Set Scale.
    if markers:
        calibration_confidence = "high" if any(m.get("confidence") == "high" for m in markers) else "low"
    else:
        calibration_confidence = "none"

    # Primary perspective homography (image px -> unit square) for the viewer to
    # rectify measurements. Uses the first marker that carries one.
    homography = next((m["homography"] for m in markers if m.get("homography")), None)

    # No RELIABLE calibration square? Look for a sheet of paper as a fallback reference.
    # We run whenever confidence isn't "high" — including the trap case where the detector
    # greedily latched onto a big bright rectangle (e.g. the sheet itself, or the part) as
    # a low-confidence "square" and produced a bogus 30 mm scale. The paper detector's
    # aspect filter rejects a real ~square, so it only fires on a genuinely paper-shaped
    # quad. We return only its corners; the client confirms the real size (A4/Letter) —
    # four corners yield a perspective homography, so a tilted photo still measures true
    # (see detect_paper). Never auto-applied.
    detected_rectangle = None
    if calibration_confidence != "high":
        try:
            from detect_paper import detect_paper_sheet
            detected_rectangle = detect_paper_sheet(img_bgr)
            if detected_rectangle:
                print(f"[Calibration] No square found; detected a paper sheet "
                      f"(guess={detected_rectangle.get('guess')}, "
                      f"aspect={detected_rectangle.get('aspect'):.2f}) — offering it as scale")
        except Exception as e:
            print(f"[Calibration] Paper-sheet detection skipped: {e}")

    # --- Camera geometry: what it takes to reason about features OFF the marker's plane ---
    # The homography rectifies the marker's plane and nothing else. A feature h mm above it
    # reads d/(d-h) too large — +5.3% for a part merely 20 mm thick at a 400 mm working
    # distance, and that error is INDEPENDENT of camera tilt: it is just as large in a
    # perfectly square-on shot. It dwarfs everything else here (corner noise costs ~1-2%),
    # so the numbers below exist to let the client warn about it and offer to correct it.
    camera: Dict[str, Any] = {"focal_px": None, "focal_source": "none", "distance_mm": None,
                              "tilt_deg": None, "parallax_pct_per_mm": None}
    try:
        from camera_geometry import (default_focal_px, working_distance_mm,
                                     pose_from_homography, parallax_error_pct)
        f_px, f_src = (float(focal_px), "exif") if (focal_px and focal_px > 0) else \
                      (default_focal_px(W, H), "assumed")
        camera["focal_px"] = round(f_px, 1)
        camera["focal_source"] = f_src
        edge_px = next((m.get("edge_px") for m in markers if m.get("edge_px")), None)
        # Line-of-sight distance is only the fallback. Parallax depends on the PERPENDICULAR
        # distance to the marker's plane, because a raised feature rises along the plane
        # normal — and under tilt the two diverge sharply in opposite directions (see
        # camera_geometry.pose_from_homography). Prefer the pose's perpendicular distance.
        dist = working_distance_mm(edge_px, edge_len_mm, f_px) if edge_px else None
        if homography:
            pose = pose_from_homography(homography, edge_len_mm, f_px, W / 2.0, H / 2.0)
            if pose:
                camera["tilt_deg"] = round(pose["tilt_deg"], 1)
                if pose.get("plane_distance_mm"):
                    dist = pose["plane_distance_mm"]
        # distortion_deg (edge_finder's max corner deviation from 90 deg) is a WEAK proxy for
        # tilt: at one fixed true tilt it swings with nothing but how the card happens to be
        # rotated on the table — measured over a full azimuth sweep, 2.4 to 17.5 deg at a true
        # 40 deg, a 7x spread. Now that a real angle exists, gate on it. The limit is generous
        # because an in-plane length still measures within ~1% at 40 deg (tilt is genuinely
        # handled); this only catches shots steep enough that the whole reference is suspect.
        tilt_limit = TRUE_TILT_MAX_DEG + (0.0 if f_src == "exif" else TILT_GUESS_SLACK_DEG)
        if camera["tilt_deg"] is not None and camera["tilt_deg"] > tilt_limit:
            if calibration_confidence == "high":
                calibration_confidence = "low"
                print(f"     ⚠️  Camera {camera['tilt_deg']:.0f}° off perpendicular "
                      f"(> {tilt_limit:.0f}°, lens {f_src}) — capping confidence to low")
            for _m in markers:
                if _m.get("confidence") == "high":
                    _m["confidence"] = "low"

        if dist:
            camera["distance_mm"] = round(dist, 1)
            # The headline number: percent of error per millimetre of feature height. A
            # client can multiply it by a part thickness and state the consequence plainly.
            per_mm = parallax_error_pct(1.0, dist)
            camera["parallax_pct_per_mm"] = round(per_mm, 4) if per_mm is not None else None
    except Exception as e:
        print(f"[Calibration] camera geometry unavailable: {e}")

    cal_data: Dict[str, Any] = {
        "image": None,  # filled in save_outputs() if original file exists
        "image_size": {"width": int(W), "height": int(H)},
        "marker_size_mm": float(edge_len_mm),   # <-- always the runtime value
        "mm_per_px": mm_per_px_avg,
        "pixels_per_mm": px_per_mm_avg,
        "calibration_confidence": calibration_confidence,
        "homography": homography,
        "detected_rectangle": detected_rectangle,  # fallback paper corners (client confirms size)
        "quality": _image_quality(img_bgr),        # blur/brightness nudges for the client
        "camera": camera,                          # focal/distance/tilt + out-of-plane error
        # False when nothing in the frame was confirmed to BE the calibration target. The
        # client then measures in pixels and asks for a scale, instead of quoting millimetres
        # derived from whatever happened to be the darkest square-ish blob.
        "calibration_usable": bool(verified),
        "markers": markers
    }

    return cal_data, overlay


# ----------------------------
# Output helper (used by app)
# ----------------------------

def save_outputs(image_name: str,
                 cal_data: Dict[str, Any],
                 overlay_img: np.ndarray,
                 out_dir: str) -> Tuple[str, Optional[str]]:
    """
    Persist artifacts required by the single-page viewer.

    Returns (json_path, overlay_path or None)

    - Writes ONLY the JSON (tiny), so the viewer can fetch it.
    - Overlay JPG remains disabled by default.
    - Keeps the current raw upload (so the browser can fetch it).
    Retention of old uploads is handled by the app-level reaper (app.py), not here.
    """
    os.makedirs(out_dir, exist_ok=True)

    base = os.path.splitext(os.path.basename(image_name))[0]
    json_path = os.path.join(out_dir, f"{base}.calibration.json")
    overlay_path = os.path.join(out_dir, f"{base}_overlay.jpg")

    # Include the original image filename if it still exists
    orig_any = None
    for ext in IMAGE_EXTS:
        p = os.path.join(out_dir, base + ext)
        if os.path.exists(p):
            orig_any = os.path.basename(p)
            break

    # Prepare JSON (ensure correct top-level fields)
    cal = dict(cal_data)
    # Always enforce runtime marker size (do not keep stale values)
    if "marker_size_mm" not in cal or cal["marker_size_mm"] is None:
        # If upstream forgot, fall back to default
        cal["marker_size_mm"] = float(EDGE_MM_DEFAULT)
    else:
        cal["marker_size_mm"] = float(cal["marker_size_mm"])

    cal["image"] = orig_any  # viewer can load the current file, or ignore if None

    # Write JSON atomically. Dot-prefix the temp so the uploads reaper (which skips
    # dot-prefixed in-flight files) can't unlink a concurrent request's temp before its
    # os.replace — the visible ".calibration.<rand>.json" name otherwise matched its
    # reapable .json suffix.
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=f".{base}.calibration.", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(cal, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, json_path)
    except Exception:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise

    # Optionally save overlay
    if SAVE_OVERLAY_IMAGE and overlay_img is not None:
        try:
            fd2, tmp_over = tempfile.mkstemp(dir=out_dir, prefix=f".{base}_overlay.", suffix=".jpg")
            os.close(fd2)
            cv2.imwrite(tmp_over, overlay_img)
            os.replace(tmp_over, overlay_path)
        except Exception:
            overlay_path = None
    else:
        overlay_path = None

    return json_path, overlay_path
