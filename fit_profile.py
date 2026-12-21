"""Printer fit profiles, and the test coupon that measures one.

WHY THIS EXISTS
---------------
Fit is where the time goes on a custom car part. A hole drawn 5.0 mm prints 4.7-4.9 mm on
most FDM printers, and ASA/ABS shrinks 0.5-0.8% as it cools (4-7 mm over a 900 mm step pad).
Both are properties of one printer with one plastic, so they are measured once, on a coupon,
and kept as a named profile:

    { printer, material, hole_comp_mm, slip_mm, snug_mm, press_mm,
      shrink_xy_pct, shrink_z_pct, bed_chamfer_mm, bed_mm: [x, y, z], updated }

  hole_comp_mm   added to every typed hole's cut diameter (hole_features.resolve), except a
                 pin hole's
  slip/snug/press the extra DIAMETER a hole needs over the peg for it to slide, push, or press
                 in: the offset of the coupon's peg hole it did that in (no notch = +0.0,
                 each notch +0.1). A pin hole is cut pin + this, with no hole compensation on
                 top: the coupon's holes were drawn uncompensated, so the offset already
                 carries this printer's error
  shrink_*_pct   the printed file is scaled up by this much (part_builder._shrink)
  bed_chamfer_mm a 45 deg chamfer on the edges and holes that touch the bed, in the printed
                 file only, for the first layer's squash (elephant's foot): 0 turns it off
  bed_mm         the printer's build volume, for "this will not fit on the bed" warnings

The profiles live in data/fit_profiles.json (or the path in CAMSCAN_FIT_PROFILES), written
atomically. A built-in 'Default' profile always exists; saving one named 'Default' keeps the
user's numbers over the built-in ones.

THE COUPON (coupon()): one STL, flat on the bed, fits a 180 x 180 bed:
  - a bar exactly 100.0 mm long, 10.0 mm wide and 10.0 mm tall, joined to the plate by one
    thin bridge in the middle so both ends are free for the calipers: XY and Z shrink;
  - a row of holes pin_mm + 0.0 ... +0.5 mm (0.1 steps), marked by notches in the plate's
    front edge (no notch = +0.0, one notch = +0.1, ...): the first hole a steel pin or drill
    bit of pin_mm goes through snugly gives hole_comp_mm;
  - a row of holes peg_mm + 0.0 ... +0.6 mm, marked by notches in the back edge, and a loose
    peg of peg_mm: the holes it slides, pushes and presses into give slip, snug and press.
"""
import datetime
import json
import math
import os
import re
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

MAX_PROFILES = 20
MAX_NAME_LEN = 40
MAX_TEXT_LEN = 60
DEFAULT_NAME = "Default"

RANGES = {
    "hole_comp_mm": (-0.5, 1.5),
    "slip_mm": (0.0, 1.5),
    "snug_mm": (0.0, 1.5),
    "press_mm": (0.0, 1.5),
    "shrink_xy_pct": (-2.0, 3.0),   # inside hole_features.SHRINK_RANGE
    "shrink_z_pct": (-2.0, 3.0),
    "bed_chamfer_mm": (0.0, 1.5),   # as hole_features.BED_CHAMFER_RANGE
}
BED_RANGE = (50.0, 1000.0)

DEFAULT_PROFILE: Dict[str, Any] = {
    "printer": "", "material": "", "hole_comp_mm": 0.2, "slip_mm": 0.4, "snug_mm": 0.2,
    # 0.4 mm: about the first layer's squash on a 0.4 mm nozzle at a 0.2 mm first layer.
    "press_mm": 0.0, "shrink_xy_pct": 0.0, "shrink_z_pct": 0.0, "bed_chamfer_mm": 0.4,
    "bed_mm": [256.0, 256.0, 256.0],
    "updated": None,
}

_LOCK = threading.Lock()


class ProfileError(ValueError):
    """Bad input: a 400 with this message."""


class TooManyProfiles(ProfileError):
    """A new profile past MAX_PROFILES: a 422 with this message."""


# ---------------------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------------------
def path() -> str:
    env = os.environ.get("CAMSCAN_FIT_PROFILES")
    if env:
        return env
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fit_profiles.json")


def _num(value, what: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or value is None or value == "":
        raise ProfileError(f"{what} must be a number.")
    try:
        v = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ProfileError(f"{what} must be a number.")
    if not math.isfinite(v):
        raise ProfileError(f"{what} must be a number.")
    if not (lo <= v <= hi):
        raise ProfileError(f"{what} must be between {lo:g} and {hi:g}.")
    return round(v, 4)


def _text(value, what: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ProfileError(f"{what} must be text.")
    v = re.sub(r"[\x00-\x1f\x7f]", "", value).strip()
    if len(v) > MAX_TEXT_LEN:
        raise ProfileError(f"{what} is too long (at most {MAX_TEXT_LEN} characters).")
    return v


_WORDS = {"hole_comp_mm": "Hole compensation", "slip_mm": "Slip fit", "snug_mm": "Snug fit",
          "press_mm": "Press fit", "shrink_xy_pct": "Shrink across", "shrink_z_pct": "Shrink in height",
          "bed_chamfer_mm": "Bed chamfer"}


def normalize_name(raw) -> str:
    if not isinstance(raw, str):
        raise ProfileError("The profile needs a name.")
    v = re.sub(r"[\x00-\x1f\x7f]", "", raw).strip()
    if not v:
        raise ProfileError("The profile needs a name.")
    if len(v) > MAX_NAME_LEN:
        raise ProfileError(f"The profile name is too long (at most {MAX_NAME_LEN} characters).")
    return v


def normalize_profile(raw, base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A checked profile. Fields left out keep `base`'s values (the profile being edited, or
    Default). Raises ProfileError for anything out of range."""
    if not isinstance(raw, dict):
        raise ProfileError("The profile must be an object.")
    out = dict(base or DEFAULT_PROFILE)
    out["bed_mm"] = list(out.get("bed_mm") or DEFAULT_PROFILE["bed_mm"])
    for k in ("printer", "material"):
        if k in raw:
            out[k] = _text(raw[k], k.capitalize())
    for k, (lo, hi) in RANGES.items():
        if k in raw:
            out[k] = _num(raw[k], _WORDS[k], lo, hi)
    if "bed_mm" in raw:
        b = raw["bed_mm"]
        if not isinstance(b, (list, tuple)) or len(b) != 3:
            raise ProfileError("The bed size must be three numbers: x, y, z in mm.")
        out["bed_mm"] = [_num(x, "The bed size", *BED_RANGE) for x in b]
    return {k: out.get(k) for k in DEFAULT_PROFILE}


def _clean_stored(state) -> Dict[str, Any]:
    """The stored file as {active, profiles}, with anything unreadable dropped: a bad file
    must never stop the app."""
    profiles: Dict[str, Dict[str, Any]] = {}
    active = DEFAULT_NAME
    if isinstance(state, dict):
        raw = state.get("profiles")
        if isinstance(raw, dict):
            for name, p in list(raw.items())[:MAX_PROFILES + 1]:
                try:
                    n = normalize_name(name)
                    prof = normalize_profile(p)
                    if isinstance(p, dict) and isinstance(p.get("updated"), str):
                        prof["updated"] = p["updated"][:40]
                    profiles[n] = prof
                except ProfileError:
                    continue
        if isinstance(state.get("active"), str):
            active = state["active"]
    if DEFAULT_NAME not in profiles:
        profiles = dict({DEFAULT_NAME: dict(DEFAULT_PROFILE, bed_mm=list(DEFAULT_PROFILE["bed_mm"]))},
                        **profiles)
    if active not in profiles:
        active = DEFAULT_NAME
    return {"active": active, "profiles": profiles}


def load() -> Dict[str, Any]:
    """{active, profiles: {name: profile}}; 'Default' is always there."""
    try:
        with open(path(), "r", encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = None
    return _clean_stored(state)


def _write(state: Dict[str, Any]) -> None:
    p = path()
    d = os.path.dirname(p) or "."
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".fit_profiles.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=1, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(name, profile=None, active=None, delete: bool = False) -> Dict[str, Any]:
    """Create or update a profile (fields left out keep their values), optionally make it the
    active one, or delete it. Returns the new {active, profiles}. Raises ProfileError (400) or
    TooManyProfiles (422)."""
    n = normalize_name(name)
    if active is not None and not isinstance(active, bool):
        raise ProfileError("active must be true or false.")
    with _LOCK:
        state = load()
        profs = state["profiles"]
        if delete:
            if n not in profs:
                raise ProfileError(f"There is no profile called {n}.")
            del profs[n]
            if n == state["active"]:
                state["active"] = DEFAULT_NAME
            state = _clean_stored(state)
            _write(state)
            return state
        if profile is None:
            if n not in profs:
                raise ProfileError(f"There is no profile called {n}.")
        else:
            prof = normalize_profile(profile, base=profs.get(n))
            if n not in profs and len(profs) >= MAX_PROFILES:
                raise TooManyProfiles(f"There are already {MAX_PROFILES} printer profiles. "
                                      "Delete one before adding another.")
            prof["updated"] = datetime.datetime.now().replace(microsecond=0).isoformat()
            profs[n] = prof
        if active:
            state["active"] = n
        elif active is False and state["active"] == n:
            state["active"] = DEFAULT_NAME
        _write(state)
        return state


def active_profile() -> Tuple[str, Dict[str, Any]]:
    s = load()
    return s["active"], s["profiles"][s["active"]]


# ---------------------------------------------------------------------------------------
# The test coupon
# ---------------------------------------------------------------------------------------
PIN_RANGE = (3.0, 12.0)
PEG_RANGE = (3.0, 16.0)
PIN_OFFSETS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]
PEG_OFFSETS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
BAR_MM = 100.0
BAR_W = 10.0
BAR_H = 10.0
PLATE_T = 5.0                  # the holes' depth: enough for a pin to sit straight
PEG_H = 15.0
GAP = 4.0                      # bar to plate, crossed by one bridge
BRIDGE_W = 6.0
BRIDGE_T = 2.0
NOTCH_W = 1.0
NOTCH_GAP = 0.8
NOTCH_D = 2.0
EDGE = 3.0                     # hole edge to the notched plate edge (past the notch)
COUPON_BED = 180.0
CHORD_MM = 0.01


def _circle(d: float) -> np.ndarray:
    """An equal-area polygon for a circle of diameter d, chord error under CHORD_MM: a slicer
    prints the polygon, so its area is the circle's."""
    r = d / 2.0
    n = max(32, int(math.ceil(math.pi / math.acos(1.0 - CHORD_MM / r))))
    n += (-n) % 4
    R = r * math.sqrt(2.0 * math.pi / (n * math.sin(2.0 * math.pi / n)))
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    return np.stack([R * np.cos(a), R * np.sin(a)], axis=1)


def _notches(cx: float, edge_y: float, k: int, into: float) -> List[np.ndarray]:
    """k rectangular notches centred on cx, cut NOTCH_D into the plate from the edge at
    edge_y (into = +1 when the plate lies above the edge, -1 below)."""
    out = []
    span = k * NOTCH_W + max(0, k - 1) * NOTCH_GAP
    x0 = cx - span / 2.0
    for j in range(k):
        a = x0 + j * (NOTCH_W + NOTCH_GAP)
        y0, y1 = edge_y - into * 1.0, edge_y + into * NOTCH_D
        lo, hi = min(y0, y1), max(y0, y1)
        out.append(np.array([[a, lo], [a + NOTCH_W, lo], [a + NOTCH_W, hi], [a, hi]], float))
    return out


def coupon(pin_mm: float = 5.0, peg_mm: float = 8.0) -> Tuple[np.ndarray, Dict[str, Any]]:
    """(triangles in mm, legend) for the fit coupon. Raises ProfileError for sizes out of range.
    The bar runs x 0..100, y 0..10, z 0..10; the plate and the peg lie behind it (+y)."""
    import manifold3d as mf
    from solid_export import manifold_tris, mesh_report

    pin = _num(pin_mm, "The pin size", *PIN_RANGE)
    peg = _num(peg_mm, "The peg size", *PEG_RANGE)

    def poly(p):
        return mf.CrossSection([np.asarray(p, float).tolist()])

    def rect(x0, y0, x1, y1):
        return poly([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])

    d1 = [round(pin + o, 3) for o in PIN_OFFSETS]
    d2 = [round(peg + o, 3) for o in PEG_OFFSETS]
    pitch1 = max(max(d1) + 6.0, 12.0)
    pitch2 = max(max(d2) + 6.0, 12.0)
    cx = BAR_MM / 2.0
    xs1 = [cx + pitch1 * (k - (len(d1) - 1) / 2.0) for k in range(len(d1))]
    xs2 = [cx + pitch2 * (k - (len(d2) - 1) / 2.0) for k in range(len(d2))]
    half_w = max(pitch1 * len(d1), pitch2 * len(d2)) / 2.0
    py0 = BAR_W + GAP                                     # the plate's front edge
    y1 = py0 + NOTCH_D + EDGE + max(d1) / 2.0            # pin-hole row
    y2 = y1 + max(d1) / 2.0 + 5.0 + max(d2) / 2.0         # peg-hole row
    py1 = y2 + max(d2) / 2.0 + EDGE + NOTCH_D             # the plate's back edge
    plate = rect(cx - half_w, py0, cx + half_w, py1)
    cuts = []
    for k, (x, d) in enumerate(zip(xs1, d1)):
        cuts.append(poly(_circle(d) + [x, y1]))
        cuts += [poly(n) for n in _notches(x, py0, k, +1)]
    for k, (x, d) in enumerate(zip(xs2, d2)):
        cuts.append(poly(_circle(d) + [x, y2]))
        cuts += [poly(n) for n in _notches(x, py1, k, -1)]
    plate = plate - mf.CrossSection.batch_boolean(cuts, mf.OpType.Add)
    body = plate.extrude(PLATE_T)
    bar = rect(0.0, 0.0, BAR_MM, BAR_W).extrude(BAR_H)
    # The bridge overlaps both bodies a little, so the union shares no face.
    bridge = rect(cx - BRIDGE_W / 2.0, BAR_W - 0.5, cx + BRIDGE_W / 2.0, py0 + 0.5).extrude(BRIDGE_T)
    peg_r = peg / 2.0
    peg_xy = [cx, py1 + 5.0 + peg_r]
    peg_body = poly(_circle(peg)).extrude(PEG_H - 0.6)
    # A 0.5 mm lead-in on top, so it starts into a tight hole straight.
    tip = poly(_circle(peg)).extrude(0.6, scale_top=[(peg_r - 0.5) / peg_r] * 2).translate([0, 0, PEG_H - 0.6])
    pegm = (peg_body + tip).translate([peg_xy[0], peg_xy[1], 0.0])
    solid = mf.Manifold.batch_boolean([bar, bridge, body, pegm], mf.OpType.Add)
    tris = manifold_tris(solid)
    rep = mesh_report(tris)
    lo, hi = tris.reshape(-1, 3).min(axis=0), tris.reshape(-1, 3).max(axis=0)
    size = [float(hi[0] - lo[0]), float(hi[1] - lo[1]), float(hi[2] - lo[2])]
    if size[0] > COUPON_BED or size[1] > COUPON_BED:
        raise ProfileError("That coupon would not fit a 180 mm bed. Use a smaller pin or peg.")
    legend = {
        "size_mm": [round(s, 2) for s in size],
        "bar": {"length_mm": BAR_MM, "width_mm": BAR_W, "height_mm": BAR_H,
                "how": "Measure the bar's length and height with calipers. Shrink across (%) = "
                       "(100 / length - 1) x 100; shrink in height (%) = (10 / height - 1) x 100."},
        "pin_holes": {"pin_mm": pin, "edge": "front (next to the bar)",
                      "holes": [{"notches": k, "offset_mm": o, "d_mm": d}
                                for k, (o, d) in enumerate(zip(PIN_OFFSETS, d1))],
                      "how": "Push a steel pin or drill bit of {:g} mm into each hole. The first one "
                             "it goes into snugly: its offset is the hole compensation.".format(pin)},
        "peg_holes": {"peg_mm": peg, "edge": "back",
                      "holes": [{"notches": k, "offset_mm": o, "d_mm": d}
                                for k, (o, d) in enumerate(zip(PEG_OFFSETS, d2))],
                      "how": "Try the printed peg in each hole: the offset where it presses in is the "
                             "press fit, where it pushes in by hand the snug fit, where it slides "
                             "freely the slip fit."},
        "notches": "No notch = +0.0 mm, one notch = +0.1 mm, two = +0.2 mm, and so on.",
        "watertight": bool(rep.get("watertight") and rep.get("oriented")),
        "triangles": rep.get("triangles"),
    }
    return tris, legend
