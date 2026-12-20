"""What the phone wrote into the photo besides the picture — and what it is good for.

A phone photo carries far more than FocalLengthIn35mmFilm (camera_geometry reads that one for
the working distance). This reads the rest of what helps measure, without any new dependency
and without ever failing an upload:

  * Which LENS took it. Phones carry two to four cameras and switch between them on their
    own; the ultra-wide (0.5x, about 13-16 mm equivalent) is the one that matters here: it
    bends straight lines near the frame's edges by a few percent, and an iPhone Pro picks it
    by itself for close-ups (macro). Measuring is best on the main (1x) or 2x lens.
  * The phone's TILT when the shutter fired, where the photo carries it: CamScan's own
    camera (calib.capture.js) writes the gravity direction into a JPEG comment, and an
    iPhone writes its accelerometer into the Apple maker note. Gravity says how far the
    phone was from straight down — enough to square up a photo of a part on a level table
    with no ruler edges or parallel sides at all (square_up.square_up_from_gravity), to
    suggest whether a photo is a Top or a Side view, and to warn about a steep shot.
  * WHEN it was taken (to put several photos in the order they were taken), the exposure
    (a long one blurs edges) and the phone's make and model (for the diagnostics log).

  * Whether it is the ORIGINAL. A photo sent by email or a messaging app is often squeezed
    on the way: the camera data is stripped and the picture shrunk to 2048 px or less on its
    long side, which loses the fine detail a hole edge needs. `provenance` says how much
    camera data survived (exif: full | partial | none) and the long side in px, and a
    'downsized' warning asks for the original (Mail's "Actual size", or sent as a file).

Never read: location (the GPS block is never followed), serial numbers, owner names.

    photo_info(jpeg_bytes, display_w, display_h) -> dict (see _empty())
"""
from typing import Any, Dict, List, Optional, Tuple
import json
import math
import struct

_TAG_MAKE, _TAG_MODEL, _TAG_ORIENT, _TAG_SOFTWARE = 0x010F, 0x0110, 0x0112, 0x0131
_TAG_EXIF_IFD = 0x8769
_TAG_EXPOSURE, _TAG_ISO = 0x829A, 0x8827
_TAG_DT_ORIG, _TAG_OFFSET_ORIG, _TAG_SUBSEC_ORIG = 0x9003, 0x9011, 0x9291
_TAG_FOCAL, _TAG_MAKERNOTE = 0x920A, 0x927C
_TAG_DZOOM, _TAG_FOCAL_35MM = 0xA404, 0xA405
_TAG_LENS_MAKE, _TAG_LENS_MODEL = 0xA433, 0xA434
_APPLE_ACCEL = 0x0008                      # Apple maker note: AccelerationVector (3 x SRATIONAL)
_COM_PREFIX = b"camscan:"                  # CamScan's own camera: JSON in a JPEG comment

_SIZES = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 8: 2, 9: 4, 10: 8}

ULTRAWIDE_MAX_35MM = 20.0                  # 0.5x lenses are 13-16 mm equivalent; mains 23-28
TELE_MIN_35MM = 40.0                       # 2x is about 48, 3x 77, 5x 120
LONG_EXPOSURE_S = 1.0 / 15.0               # handheld, slower than this smears an edge
TOP_MAX_DEG = 35.0                         # optical axis within this of straight down: a Top view
SIDE_MIN_DEG = 55.0                        # within 35 deg of horizontal: a Side or End view
STEEP_TOP_DEG = 8.0                        # a Top view further off than this is worth a word
DOWNSIZED_MAX_PX = 2048                    # email / messages squeeze a photo to this or less


def _empty() -> Dict[str, Any]:
    return {"make": None, "model": None, "lens": None, "software": None,
            "focal_mm": None, "focal_35mm": None, "lens_kind": None, "digital_zoom": None,
            "taken": None, "exposure_s": None, "iso": None, "orientation": None,
            "gravity": None, "gravity_source": None, "level_deg": None, "role_hint": None,
            "capture": None, "provenance": None, "warnings": []}


def _ifd(buf: bytes, base: int, off: int, le: bool, follow: bool) -> Dict[int, Any]:
    """Every entry of one IFD (and the Exif sub-IFD when `follow`). Offsets are relative to
    `base`. ASCII -> str, SHORT/LONG -> int, (S)RATIONAL -> float or a list of floats,
    UNDEFINED -> (absolute offset, length)."""
    out: Dict[int, Any] = {}
    fmt = "<" if le else ">"
    o = base + off
    if off <= 0 or o + 2 > len(buf):
        return out
    (count,) = struct.unpack_from(fmt + "H", buf, o)
    o += 2
    for _ in range(min(count, 400)):
        if o + 12 > len(buf):
            break
        tag, typ, n = struct.unpack_from(fmt + "HHI", buf, o)
        size = _SIZES.get(typ, 0) * n
        if size and size <= 4:
            p = o + 8
        else:
            (ptr,) = struct.unpack_from(fmt + "I", buf, o + 8)
            p = base + ptr
        o += 12
        if not size or p < 0 or p + size > len(buf):
            continue
        try:
            if typ == 2:
                out[tag] = buf[p:p + min(n, 120)].split(b"\x00")[0].decode("utf-8", "replace").strip()
            elif typ in (3, 8):
                c = "H" if typ == 3 else "h"
                out[tag] = struct.unpack_from(fmt + c, buf, p)[0]
            elif typ in (4, 9):
                c = "I" if typ == 4 else "i"
                out[tag] = struct.unpack_from(fmt + c, buf, p)[0]
            elif typ in (5, 10):
                c = "II" if typ == 5 else "ii"
                vals = []
                for k in range(min(n, 4)):
                    num, den = struct.unpack_from(fmt + c, buf, p + 8 * k)
                    vals.append(num / den if den else None)
                out[tag] = vals[0] if n == 1 else vals
            elif typ == 7:
                out[tag] = (p, n)
        except struct.error:
            continue
        if follow and tag == _TAG_EXIF_IFD and typ == 4:
            for t, v in _ifd(buf, base, out[tag], le, False).items():
                out.setdefault(t, v)
    return out


def _segments(data: bytes):
    """(marker, payload start, payload end) for each JPEG segment before the image data."""
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
            i += 1 if marker == 0xFF else 2
            continue
        if marker == 0xDA:
            return
        (seglen,) = struct.unpack_from(">H", data, i + 2)
        if seglen < 2:
            return
        yield marker, i + 4, min(len(data), i + 2 + seglen)
        i += 2 + seglen


def _apple_accel(buf: bytes, tags: Dict[int, Any]) -> Optional[List[float]]:
    mn = tags.get(_TAG_MAKERNOTE)
    if not (isinstance(mn, tuple) and len(mn) == 2):
        return None
    p, n = mn
    if n < 16 or buf[p:p + 10] != b"Apple iOS\x00":
        return None
    le = buf[p + 12:p + 14] == b"II"
    v = _ifd(buf, p, 14, le, False).get(_APPLE_ACCEL)
    if isinstance(v, list) and len(v) == 3 and all(isinstance(x, float) and math.isfinite(x) for x in v):
        return v
    return None


# EXIF orientation -> how a vector in the stored (sensor) frame turns into the upright frame.
# Image axes: x right, y down. Only the turns a phone writes; mirrored ones are refused.
def _turn(o: int, x: float, y: float) -> Optional[Tuple[float, float]]:
    if o == 1:
        return x, y
    if o == 6:                     # shown turned 90 deg clockwise
        return -y, x
    if o == 3:
        return -x, -y
    if o == 8:                     # 90 deg anticlockwise
        return y, -x
    return None


def _apple_gravity(acc: List[float], orient: Optional[int], w: int, h: int) -> Optional[List[float]]:
    """Apple's AccelerationVector, in the phone's own frame (seen from the screen: +X to the
    left, +Y to the bottom, +Z into the screen), as a direction in the upright photo's camera
    frame (x right, y down, z out of the back lens). Its overall sign does not matter to
    anything built from it — a plane's normal either way is the same plane."""
    X, Y, Z = acc
    if math.hypot(X, Y, Z) < 0.2:
        return None                # in free fall, or junk
    # The phone held upright (portrait) is the frame the sensor's EXIF turn 6 shows as is.
    gx, gy, gz = -X, Y, Z
    o = orient if orient in (1, 3, 6, 8) else 1
    # A photo whose pixels were turned upright on the way (a share sheet, an editor) but kept
    # turn 1: a portrait picture from a landscape sensor can only have been held upright.
    if o in (1, 3) and h > w * 1.05:
        o = 6
    # portrait -> sensor (undo turn 6), then sensor -> upright (this photo's own turn)
    sx, sy = gy, -gx
    t = _turn(o, sx, sy)
    if t is None:
        return None
    return [t[0], t[1], gz]


def _camscan_comment(data: bytes, a: int, b: int) -> Optional[Dict[str, Any]]:
    seg = data[a:b]
    if not seg.startswith(_COM_PREFIX) or len(seg) > 4096:
        return None
    try:
        j = json.loads(seg[len(_COM_PREFIX):].decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return j if isinstance(j, dict) else None


def _num(v, lo=None, hi=None) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(f) or (lo is not None and f < lo) or (hi is not None and f > hi):
        return None
    return f


def gravity_level(g) -> Optional[Dict[str, Any]]:
    """{level_deg, role_hint} from a gravity direction in camera axes. level_deg is the
    optical axis's angle from straight down (0 = looking straight down, 90 = level)."""
    try:
        x, y, z = (float(v) for v in g)
    except (TypeError, ValueError):
        return None
    n = math.sqrt(x * x + y * y + z * z)
    if not (math.isfinite(n) and n > 1e-6):
        return None
    lvl = math.degrees(math.acos(min(1.0, abs(z) / n)))
    role = "top" if lvl <= TOP_MAX_DEG else ("side" if lvl >= SIDE_MIN_DEG else None)
    return {"level_deg": round(lvl, 1), "role_hint": role}


def photo_info(data: bytes, display_w: int = 0, display_h: int = 0) -> Dict[str, Any]:
    """What the photo says about how it was taken. Never raises; unknown fields are None."""
    info = _read(data, display_w, display_h)
    exif_date = bool(info.pop("_exif_date", False))
    try:
        prov = provenance(info, display_w, display_h, exif_date)
        info["provenance"] = prov
        if is_downsized(info, prov):
            info["warnings"] = list(info.get("warnings") or []) + [{"code": "downsized", "text":
                f"This looks like a squeezed copy (no camera data, {prov['long_side_px']} px on the "
                "long side) — email and messages shrink photos and fine detail is lost. Ask for the "
                "original photo: Mail's 'Actual size', or sent as a file."}]
    except Exception:
        pass
    return info


_CAMERA_FIELDS = ("make", "model", "lens", "focal_mm", "focal_35mm", "exposure_s", "iso")


def provenance(info: Dict[str, Any], display_w: int = 0, display_h: int = 0,
               exif_date: bool = False) -> Dict[str, Any]:
    """How much camera data survived, and the photo's long side in px.
    exif: 'full' = make, model and the time it was taken; 'none' = no camera data at all
    (no make, model, date, lens, focal length or exposure); 'partial' = anything between."""
    try:
        long_side = int(max(int(display_w or 0), int(display_h or 0)))
    except (TypeError, ValueError):
        long_side = 0
    has_date = bool(exif_date)
    any_cam = has_date or any(info.get(k) not in (None, "") for k in _CAMERA_FIELDS)
    full = bool(info.get("make") and info.get("model") and has_date)
    return {"exif": "full" if full else ("partial" if any_cam else "none"),
            "long_side_px": long_side if long_side > 0 else None}


def is_downsized(info: Dict[str, Any], prov: Dict[str, Any]) -> bool:
    """A copy squeezed by email or messages: no camera data at all and a long side of
    DOWNSIZED_MAX_PX or less. CamScan's own camera writes no EXIF, so its photos never count."""
    ls = prov.get("long_side_px") or 0
    return (prov.get("exif") == "none" and info.get("capture") != "camscan"
            and 0 < ls <= DOWNSIZED_MAX_PX)


def _read(data: bytes, display_w: int = 0, display_h: int = 0) -> Dict[str, Any]:
    info = _empty()
    try:
        if not data or len(data) < 4 or data[0] != 0xFF or data[1] != 0xD8:
            return info
        tags: Dict[int, Any] = {}
        buf = data
        comment = None
        for marker, a, b in _segments(data):
            if marker == 0xE1 and data[a:a + 6] == b"Exif\x00\x00" and not tags:
                base = a + 6
                le = data[base:base + 2] == b"II"
                if b - base >= 8:
                    (ifd0,) = struct.unpack_from(("<" if le else ">") + "I", data, base + 4)
                    tags = _ifd(buf, base, ifd0, le, True)
            elif marker == 0xFE and comment is None:
                comment = _camscan_comment(data, a, b)
        txt = lambda t: (tags.get(t) if isinstance(tags.get(t), str) and tags.get(t) else None)  # noqa: E731
        info["make"], info["model"], info["software"] = txt(_TAG_MAKE), txt(_TAG_MODEL), txt(_TAG_SOFTWARE)
        info["lens"] = txt(_TAG_LENS_MODEL)
        info["focal_mm"] = _num(tags.get(_TAG_FOCAL), 0.5, 2000)
        info["focal_35mm"] = _num(tags.get(_TAG_FOCAL_35MM), 5, 2000)
        dz = _num(tags.get(_TAG_DZOOM), 0, 100)
        info["digital_zoom"] = round(dz, 2) if dz and dz > 0 else None
        ex = _num(tags.get(_TAG_EXPOSURE), 0, 120)
        info["exposure_s"] = ex
        iso = tags.get(_TAG_ISO)
        info["iso"] = int(iso) if isinstance(iso, int) and 0 < iso < 1_000_000 else None
        o = tags.get(_TAG_ORIENT)
        info["orientation"] = o if isinstance(o, int) and 1 <= o <= 8 else None
        dt = txt(_TAG_DT_ORIG)
        if dt and len(dt) >= 19 and dt[4] == ":" and dt[10] == " ":
            iso_t = dt[:10].replace(":", "-") + "T" + dt[11:19]
            sub = txt(_TAG_SUBSEC_ORIG)
            if sub and sub.isdigit():
                iso_t += "." + sub[:3]
            off = txt(_TAG_OFFSET_ORIG)
            if off and len(off) == 6 and off[0] in "+-" and off[3] == ":":
                iso_t += off
            info["taken"] = iso_t
            info["_exif_date"] = True
        f35 = info["focal_35mm"]
        if f35:
            info["lens_kind"] = ("ultrawide" if f35 < ULTRAWIDE_MAX_35MM else
                                 "tele" if f35 >= TELE_MIN_35MM else "main")
        lens_txt = (info["lens"] or "").lower()
        if "front" in lens_txt:
            info["lens_kind"] = "front"

        acc = _apple_accel(buf, tags)
        if acc is not None:
            g = _apple_gravity(acc, info["orientation"], display_w, display_h)
            if g is not None:
                info["gravity"], info["gravity_source"] = [round(v, 4) for v in g], "apple"
        if comment is not None:
            info["capture"] = "camscan"
            g = comment.get("g")
            if isinstance(g, list) and len(g) == 3 and all(_num(v, -20, 20) is not None for v in g) \
                    and math.sqrt(sum(float(v) ** 2 for v in g)) > 0.2:
                info["gravity"], info["gravity_source"] = [round(float(v), 4) for v in g], "camscan"
            if not info["taken"] and isinstance(comment.get("t"), str):
                info["taken"] = comment["t"][:32]
        if info["gravity"]:
            lv = gravity_level(info["gravity"])
            if lv:
                info.update(lv)
        if comment is not None and comment.get("role") in ("top", "side", "end"):
            info["role_hint"] = comment["role"]
        info["warnings"] = _warnings(info)
    except Exception:                                   # a photo's metadata never fails a call
        keep = _empty()
        keep.update({k: v for k, v in info.items() if k in ("make", "model", "lens", "focal_35mm")})
        return keep
    return info


def _warnings(info: Dict[str, Any]) -> List[Dict[str, str]]:
    out = []
    if info["lens_kind"] == "ultrawide":
        out.append({"code": "ultrawide", "text":
                    "Taken with the ultra-wide (0.5×) lens — it bends straight edges near the sides "
                    "of the photo by a few %. Phones switch to it on their own for close-ups: step "
                    "back to 25–40 cm and zoom to 1× or 2× instead."})
    elif info["lens_kind"] == "front":
        out.append({"code": "front", "text": "Taken with the front (selfie) camera — the back "
                    "camera is sharper and measures better."})
    if info["exposure_s"] and info["exposure_s"] > LONG_EXPOSURE_S:
        out.append({"code": "long_exposure", "text":
                    f"A slow shutter (1/{max(1, round(1 / info['exposure_s']))} s) — check the "
                    "edges are sharp; more light helps."})
    lvl, role = info["level_deg"], info["role_hint"]
    if lvl is not None and role == "top" and lvl > STEEP_TOP_DEG:
        out.append({"code": "tilted", "text":
                    f"The phone was {lvl:.0f}° off straight down — ✨ Tidy → Square up can "
                    "correct that from the phone's own tilt (with your scale line)."})
    return out


def summary(info: Dict[str, Any]) -> Dict[str, Any]:
    """The fields worth a line in the diagnostics log (no warnings text, no times)."""
    out = {k: info.get(k) for k in ("make", "model", "focal_35mm", "lens_kind", "digital_zoom",
                                    "exposure_s", "iso", "gravity_source", "level_deg",
                                    "role_hint", "capture", "provenance")}
    out["warn"] = [w.get("code") for w in (info.get("warnings") or []) if isinstance(w, dict)]
    return out
