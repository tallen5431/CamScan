"""Split a long part into bed-sized pieces, with joints, for printing.

The step-pad cover is 700-900 mm long and a typical bed is 256 mm: today the owner cuts it
in the slicer, by eye, and glues the pieces with nothing to line them up. This module cuts
the PRINT-ORIENTED part (build_part(for_print=True)'s triangles: shrunk, mirrored, turned
deck-down, bed face at z = 0) straight down, so every piece still prints face-down with no
supports, and adds what holds the joint:

  * splice  - a thin strip printed separately that lies inside a hollow cover across the
              joint, against the deck and both walls (a 3 mm wall has no room for pins);
  * pins    - teardrop holes in both cut faces for 1.75 mm filament, steel dowels or printed
              D-pins (solid parts);
  * none    - a plain cut, glued flat.

Frames. The user sees, and types cuts in, the AS-TRACED preview frame (X from the left end
of the Top view), in true mm from the part's X-min (Y cuts from its Y-min). Pieces are
numbered from that end, so a mirrored twin's piece_01 is the mirror image of the original's
piece_01: the same place on the vehicle, and the cuts dodge the same bolts. The file frame
is reached by the same affine maps build_part used: shrink s (about the origin), mirror in
X, the print turn (a 180 degree rotation about X, about the box centre).

    plan()   2-D only and cheap (runs on every preview): keep-outs round holes, auto or typed
             cuts, which way each piece lies on the bed.
    apply()  the 3-D cut, joints, seam relief, pieces placed on the bed.
    zip_bytes() / assembly_text()  the download.

Bad request shape raises SplitError (a 400); a split that cannot be made as asked raises
SplitRefused with .info (a 422 on download, info.split.ok = false on a preview).
"""
import io
import math
import zipfile
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    import manifold3d as mf
except Exception:                                  # pragma: no cover - checked by available()
    mf = None

import hole_features as hf
import holes_table as HT
from fit_profile import BED_RANGE
from solid_export import manifold_tris, mesh_report

MAX_CUTS = 11
MAX_PIECES = 12                 # (x cuts + 1) * (y cuts + 1)
MIN_PIECE_MM = 30.0             # no cut within this of an end or of another cut
KEEP_MARGIN_MM = 3.0            # kept clear round a hole besides the joint's own reach
MAX_PINS_PER_CUT = 4
PIN_WALL_MM = hf.BOSS_MIN_WALL_MM            # plastic round a pin hole, as round a screw
SPLICE_RIM_GAP_MM = 1.0         # the strip stops short of the open edge so it never shows
MAX_SPLIT_TRIS = 2_000_000
MAX_ZIP_BYTES = 64 * 1024 * 1024
MAX_PREVIEW_TRIS = 60000        # shared across the pieces of the preview mesh
ANGLE_STEP_DEG = 0.5
MERGE_CUTS_MM = 1.0             # typed cuts closer than this are one cut
SMALL_SECTION_MM = 15.0         # under this across, one pin is all that fits
BED_CONTACT_WARN = 0.1
BISECT_ITERS = 30
# An automatic cut stops this far short of the length where the piece just fits, rounded down
# to 0.1 mm: bisected to zero slack, the 3-D piece's float32 hull missed the bed by microns and
# was reported "does not fit at any turn" though it sat inside the usable area.
FIT_SLACK_MM = 0.5
FIT_TOL_MM = 1e-3               # the plan and the 3-D piece judge "fits" with the same tolerance
# The work one split may cause. A 4000 x 2000 mm part with lengthwise cuts took 452 s (13
# bevels of 34 s each) and blocked the server; a real 800 mm step pad is 1.2 s. Joiner length
# is the total length of every cut through the part (each one gets a strip or pins).
MAX_FOOTPRINT_MM = 3000.0       # longest side of the part, as traced
MAX_JOINER_MM = 6000.0          # total length of all cuts across the part
BEVEL_SIMPLIFY_MM = 0.05        # the strip's foot is simplified this much before it is offset

JOINTS = ("auto", "splice", "pins", "none")
# Pin hole = pin + the profile's measured fit, the same rule as a typed pin hole (no hole
# compensation: the coupon's slip / snug / press are measured over the peg): filament and
# printed pins slide in with glue (slip), a steel dowel wants to be snug. Before, a joint used
# hole comp + a fixed extra and came out 0.3 mm looser than the coupon's slip on the same
# printer. The coupon's pegs print upright; these holes lie sideways and print slightly small,
# which ASSEMBLY.txt covers (ream with a drill of the dowel's size).
PIN_KINDS = {
    "filament": {"lo": 1.75, "hi": 1.75, "d": 1.75, "fit": "slip"},
    "steel": {"lo": 2.0, "hi": 8.0, "d": 3.0, "fit": "snug"},
    "printed": {"lo": 3.0, "hi": 10.0, "d": 5.0, "fit": "slip"},
}
PRINTED_PIN_FLAT = 0.15         # a printed pin's flat (x d), so it lies on the bed
_YZX = [[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [1.0, 0.0, 0.0, 0.0]]     # x-section: (y, z)
_XZY = [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 0.0]]     # y-section: (x, z)
_BACK = {"x": [[0.0, 0.0, 1.0, 0.0], [1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]],   # (a,b,w)->(w,a,b)
         "y": [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 1.0, 0.0, 0.0]]}   # (a,b,w)->(a,w,b)
_ROLE_NAME = {"top": "Top", "side": "Side", "end": "End"}
_KIND_WORDS = {"plain": "hole", "clearance": "clearance", "countersink": "countersunk",
               "counterbore": "counterbored", "insert": "insert", "nut": "nut trap",
               "pilot": "pilot", "trim": "trim clip"}


class SplitError(ValueError):
    """The split request is malformed: a 400 with this message."""


class SplitRefused(ValueError):
    """The split cannot be made as asked (a cut through a hole, too many pieces): a 422 on a
    download, info.split.ok = false on a preview. .info is what was planned so far."""

    def __init__(self, message: str, info: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.info = info or {}


def available() -> bool:
    return mf is not None


# ---------------------------------------------------------------------------------------
# Request
# ---------------------------------------------------------------------------------------
def _num(value, what: str, lo: float, hi: float, default=None):
    if value is None or value == "":
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise SplitError(f"{what} must be a number.")
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        raise SplitError(f"{what} must be a number.")
    if not math.isfinite(f):
        raise SplitError(f"{what} must be a number.")
    if not (lo <= f <= hi):
        raise SplitError(f"{what} must be between {lo:g} and {hi:g}.")
    return f


def _flag(raw, key: str, default: bool) -> bool:
    v = raw.get(key)
    if v is None:
        return default
    if not isinstance(v, bool):
        raise SplitError(f"split.{key} must be true or false.")
    return v


def normalize(raw) -> Optional[Dict[str, Any]]:
    """The `split` field of /api/export/part, checked and with defaults filled in, or None
    when absent. Raises SplitError for anything malformed. What depends on the part (a cut
    outside it, through a hole, too many pieces) is not checked here: see plan()."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise SplitError("split must be an object.")
    cuts_raw = raw.get("cuts")
    if cuts_raw is None or cuts_raw == "":
        cuts_raw = []
    if not isinstance(cuts_raw, list):
        raise SplitError("split.cuts must be a list.")
    if len(cuts_raw) > MAX_CUTS:
        raise SplitError(f"At most {MAX_CUTS} cuts.")
    cuts = []
    for k, c in enumerate(cuts_raw):
        if not isinstance(c, dict):
            raise SplitError(f"Cut {k + 1} is not an object.")
        axis = c.get("axis", "x")
        if axis not in ("x", "y"):
            raise SplitError(f"Cut {k + 1}'s axis must be x or y.")
        at = _num(c.get("at_mm"), f"Cut {k + 1}'s place", -100000.0, 100000.0)
        if at is None:
            raise SplitError(f"Cut {k + 1} has no place (at_mm).")
        cuts.append({"axis": axis, "at_mm": at})
    # Two cuts within a millimetre are one cut: a double tap on "+ Add a cut", not a 1 mm slice.
    merged: List[Dict[str, Any]] = []
    for c in sorted(cuts, key=lambda c: (c["axis"], c["at_mm"])):
        if merged and merged[-1]["axis"] == c["axis"] and c["at_mm"] - merged[-1]["at_mm"] < MERGE_CUTS_MM:
            continue
        merged.append(c)
    joint = raw.get("joint", "auto") or "auto"
    if not isinstance(joint, str) or joint not in JOINTS:
        raise SplitError("split.joint must be auto, splice, pins or none.")
    pin_raw = raw.get("pin")
    if pin_raw is None or pin_raw == "":
        pin_raw = {}
    if not isinstance(pin_raw, dict):
        raise SplitError("split.pin must be an object.")
    kind = pin_raw.get("kind", "filament") or "filament"
    if not isinstance(kind, str) or kind not in PIN_KINDS:
        raise SplitError("split.pin.kind must be filament, steel or printed.")
    pk = PIN_KINDS[kind]
    if kind == "filament":
        d = _num(pin_raw.get("d_mm"), "The pin diameter", 0.0, 1000.0, 1.75)
        if abs(d - 1.75) > 1e-6:
            raise SplitError("Filament pins are 1.75 mm.")
    else:
        d = _num(pin_raw.get("d_mm"), f"The {kind} pin diameter", pk["lo"], pk["hi"], pk["d"])
    pin_len = _num(pin_raw.get("len_mm"), "The pin length", 6.0, 40.0, 12.0)
    ppc = _num(raw.get("pins_per_cut"), "Pins per cut", 0, MAX_PINS_PER_CUT, 0)
    if ppc != int(ppc):
        raise SplitError("Pins per cut must be a whole number.")
    bed = raw.get("bed_mm")
    if not isinstance(bed, (list, tuple)) or len(bed) != 3:
        raise SplitError("split.bed_mm must be [x, y, z] in mm.")
    bed = [_num(b, "The bed size", *BED_RANGE) for b in bed]
    if any(b is None for b in bed):
        raise SplitError("split.bed_mm must be [x, y, z] in mm.")
    margin = _num(raw.get("bed_margin_mm"), "The bed margin", 0.0, 20.0, 3.0)
    if min(bed[0], bed[1]) - 2 * margin < 10.0:
        raise SplitError("The bed margin leaves too little of the bed.")
    material = raw.get("material")
    material = material[:40] if isinstance(material, str) else ""
    return {
        "enabled": _flag(raw, "enabled", False),
        "auto": _flag(raw, "auto", True),
        "cuts": merged,
        "joint": joint,
        "pin": {"kind": kind, "d_mm": d, "len_mm": pin_len},
        "pins_per_cut": int(ppc),
        "splice_len_mm": _num(raw.get("splice_len_mm"), "The splice length", 20.0, 100.0, 50.0),
        "splice_t_mm": _num(raw.get("splice_t_mm"), "The splice thickness", 1.2, 5.0, None),
        "clearance_mm": _num(raw.get("clearance_mm"), "The splice gap", 0.0, 1.0, 0.2),
        "seam_relief_mm": _num(raw.get("seam_relief_mm"), "The seam relief", 0.0, 1.0, 0.3),
        "bed_mm": bed,
        "bed_margin_mm": margin,
        "material": material,
    }


# ---------------------------------------------------------------------------------------
# Frames
# ---------------------------------------------------------------------------------------
def _shrink(info) -> Tuple[float, float]:
    sh = info.get("shrink") if isinstance(info, dict) else None
    if not isinstance(sh, dict):
        return 1.0, 1.0
    try:
        return 1.0 + float(sh.get("xy_pct") or 0.0) / 100.0, 1.0 + float(sh.get("z_pct") or 0.0) / 100.0
    except (TypeError, ValueError):
        return 1.0, 1.0


def _turned(info) -> bool:
    """Whether build_part turned the part over for printing (y and z reflected about the box
    centre). part_builder's rule, copied: an explicit info['print_turned'] wins."""
    if "print_turned" in info:
        return bool(info["print_turned"])
    shell = info.get("kind") == "shell"
    up = bool(info.get("upside_down"))
    if info.get("open_side") == "top" and shell:
        return up
    return shell != up


class _Frame:
    """As-traced (true mm, measured from the part's min corner) <-> the print file. Exact in
    x and y; z is measured from the part's bottom as traced (within 0.4 mm: a noisy bottom
    edge leaves the traced part's lowest point that far up)."""

    def __init__(self, bbox, info):
        self.s, self.sz = _shrink(info)
        self.mirrored = bool(info.get("mirrored"))
        self.turned = _turned(info)
        self.x0, self.y0, self.z0, self.x1, self.y1, self.z1 = [float(b) for b in bbox]

    def xf(self, xr):
        return self.x1 - self.s * xr if self.mirrored else self.x0 + self.s * xr

    def yf(self, yr):
        return self.y1 - self.s * yr if self.turned else self.y0 + self.s * yr

    def zf(self, zr):
        return self.z1 - self.sz * zr if self.turned else self.z0 + self.sz * zr

    def xr(self, xf):
        return (self.x1 - xf) / self.s if self.mirrored else (xf - self.x0) / self.s

    def yr(self, yf):
        return (self.y1 - yf) / self.s if self.turned else (yf - self.y0) / self.s

    def zr(self, zf):
        return (self.z1 - zf) / self.sz if self.turned else (zf - self.z0) / self.sz

    def cut_f(self, axis, at):
        return self.xf(at) if axis == "x" else self.yf(at)

    def file_reversed(self, axis) -> bool:
        return self.mirrored if axis == "x" else self.turned


def _manifold(tris):
    t = np.asarray(tris, np.float64).reshape(-1, 3, 3)
    if len(t) == 0:
        raise SplitRefused("The part has no triangles to split.")
    if len(t) > MAX_SPLIT_TRIS:
        raise SplitRefused(f"The part has {len(t)} triangles; splitting takes at most {MAX_SPLIT_TRIS}.")
    if not np.all(np.isfinite(t)):
        raise SplitRefused("The part's mesh has bad coordinates.")
    mesh = mf.Mesh(vert_properties=t.astype(np.float32).reshape(-1, 3),
                   tri_verts=np.arange(len(t) * 3, dtype=np.uint32).reshape(-1, 3))
    merged = mesh.merge()
    # manifold3d 4 returns the merged copy; 3.x merged in place and returned a bool.
    man = mf.Manifold(merged if isinstance(merged, mf.Mesh) else mesh)
    if man.status() != mf.Error.NoError:
        raise SplitRefused("The part's mesh is not closed, so it cannot be cut into pieces.")
    if man.is_empty() or man.volume() <= 0:
        raise SplitRefused("The part's mesh is empty.")
    return man


# ---------------------------------------------------------------------------------------
# Footprint and bed fit (2-D)
# ---------------------------------------------------------------------------------------
def footprint_from_preview(preview) -> "mf.CrossSection":
    """The part's outline seen from the top, as-traced, from the preview's own silhouette
    (views.top.result): no extra build on every preview."""
    try:
        polys = preview["views"]["top"]["result"]
    except (KeyError, TypeError):
        raise SplitRefused("The preview has no Top silhouette to plan the split on.")
    rings = []
    for p in polys or []:
        a = np.asarray(p, float)
        if a.ndim == 2 and a.shape[0] >= 3 and a.shape[1] == 2 and np.all(np.isfinite(a)):
            rings.append(a)
    cs = mf.CrossSection(rings) if rings else mf.CrossSection()
    if cs.is_empty() or cs.area() <= 0:
        raise SplitRefused("The part has no outline from the top to plan the split on.")
    return cs


def footprint_from_tris(tris, info) -> "mf.CrossSection":
    """The same outline from the print file: projected, then mapped back to as-traced
    (unshrunk, unmirrored, unturned), so the download plans exactly what the preview did."""
    man = tris if (mf is not None and isinstance(tris, mf.Manifold)) else _manifold(tris)
    fr = _Frame(man.bounding_box(), info)
    # The as-traced X-min: a mirrored twin was reflected about mirror_u (x -> mirror_u - x).
    mu = info.get("mirror_u_mm")
    if fr.mirrored:
        ox = (float(mu) - fr.x1 / fr.s) if isinstance(mu, (int, float)) and math.isfinite(mu) else fr.x0 / fr.s
    else:
        ox = fr.x0 / fr.s
    oy = fr.y0 / fr.s                 # the turn reflects about the box centre: same Y-min
    sx = -1.0 / fr.s if fr.mirrored else 1.0 / fr.s
    tx = (fr.x1 / fr.s if fr.mirrored else -fr.x0 / fr.s) + ox
    sy = -1.0 / fr.s if fr.turned else 1.0 / fr.s
    ty = (fr.y1 / fr.s if fr.turned else -fr.y0 / fr.s) + oy
    return man.project().transform([[sx, 0.0, tx], [0.0, sy, ty]])


def _hull_pts(cs) -> np.ndarray:
    if cs.is_empty():
        return np.zeros((0, 2))
    polys = cs.hull().to_polygons()
    return np.vstack([np.asarray(p, float) for p in polys]) if polys else np.zeros((0, 2))


def _fit(pts: np.ndarray, usable: Tuple[float, float], tol: float = FIT_TOL_MM) -> Dict[str, Any]:
    """Whether a piece's outline (hull points, already in printed mm) fits the usable bed at
    some turn about Z, and the turn: 0 if it fits as it is, else 90, else the diagonal with
    the most room. Turning about Z keeps the bed face down, so it is always allowed."""
    if len(pts) == 0:
        return {"ok": True, "deg": 0.0, "ext": [0.0, 0.0]}
    ux, uy = usable
    angles = list(np.arange(0.0, 180.0, ANGLE_STEP_DEG))
    if len(pts) >= 2:
        e = np.roll(pts, -1, axis=0) - pts
        phi = np.degrees(np.arctan2(e[:, 1], e[:, 0]))
        angles += list((-phi) % 180.0) + list((90.0 - phi) % 180.0)
    A = np.radians(np.asarray(angles))
    c, s = np.cos(A), np.sin(A)
    X = pts[:, 0:1] * c - pts[:, 1:2] * s
    Y = pts[:, 0:1] * s + pts[:, 1:2] * c
    ex = X.max(axis=0) - X.min(axis=0)
    ey = Y.max(axis=0) - Y.min(axis=0)
    slack = np.minimum(ux - ex, uy - ey)
    ok = slack >= -tol
    if not ok.any():
        k = int(np.argmax(slack))
        return {"ok": False, "deg": round(float(angles[k]) % 180.0, 1), "ext": [float(ex[k]), float(ey[k])],
                "over_mm": float(-slack[k])}
    for want in (0.0, 90.0):
        k = int(np.argmin(np.abs(np.asarray(angles) - want)))
        if abs(angles[k] - want) < 1e-9 and ok[k]:
            return {"ok": True, "deg": want, "ext": [float(ex[k]), float(ey[k])]}
    k = int(np.argmax(np.where(ok, slack, -np.inf)))
    return {"ok": True, "deg": round(float(angles[k]) % 180.0, 1), "ext": [float(ex[k]), float(ey[k])]}


def _turn_words(deg: float) -> str:
    d = float(deg) % 180.0
    if d < 0.05 or d > 179.95:
        return ""
    if abs(d - 90.0) < 0.05:
        return "turned 90°"
    return "laid diagonally {:.0f}°".format(d if d <= 90 else 180.0 - d)


# ---------------------------------------------------------------------------------------
# Keep-outs: where a cut must not go
# ---------------------------------------------------------------------------------------
def _hole_name(f) -> str:
    src = "Hole pattern" if f.get("src") == "pattern" else _ROLE_NAME.get(f.get("role"), "?")
    i = f.get("i")
    n = (int(i) + 1) if isinstance(i, (int, float)) else "?"
    t, size = f.get("type"), f.get("size")
    if t and size and t not in ("plain",):
        what = f"{size} {_KIND_WORDS.get(t, t)}"
    else:
        d = f.get("d_nominal") or f.get("d_cut") or 0
        what = "{} mm hole".format(("%.1f" % float(d)).rstrip("0").rstrip("."))
    if f.get("boss"):
        what += ", boss"
    # The rest of the app calls the pattern's holes P1, P2…; "Hole pattern hole 5" was the
    # only place that did not.
    if f.get("src") == "pattern":
        return f"hole P{n} ({what})"
    return f"{src} hole {n} ({what})"


def _hole_radius(f, info) -> float:
    """How far a hole's material reaches round its centre, rebuilt from what info.features
    carries (d_cut, the table row, the boss flag): the head, the boss (hole_features.boss_od),
    or for a plain Top hole in a cover the boss build_shell may wrap round it."""
    d = float(f.get("d_cut") or 0.0)
    comp = d - float(f["d_nominal"]) if f.get("d_nominal") else 0.0
    t = f.get("type")
    row = HT.lookup(t, f.get("size")) if t else None
    fb = {"d_cut": d}
    if row:
        if t in ("countersink", "counterbore") and row.get("head_d"):
            fb["head_d_cut"] = float(row["head_d"]) + comp
        elif t == "nut" and row.get("af"):
            fb["af_cut"] = float(row["af"]) + HT.NUT_FIT_MM + comp
    big = max(d, fb.get("head_d_cut") or 0.0, (fb["af_cut"] * 2.0 / math.sqrt(3.0)) if fb.get("af_cut") else 0.0)
    wall = float(info.get("wall_mm") or 0.0)
    if f.get("boss"):
        R = hf.boss_od(fb, wall) / 2.0
    elif info.get("kind") == "shell" and not t and f.get("role") == "top":
        R = d / 2.0 + 2.0 * wall
    else:
        R = big / 2.0
    return R


def _blind(f) -> bool:
    return bool(f.get("depth_mm")) or f.get("type") in ("insert",)


def _keep_outs(info, ox, oy, L, W, reach) -> Dict[str, Any]:
    """1-D forbidden intervals along each cut axis, relative to the part's min corner."""
    out = {"x": [], "y": [], "par": {"x": [], "y": []}, "notes": []}
    feats = info.get("features") if isinstance(info.get("features"), list) else []
    for f in feats[:2000]:
        if not isinstance(f, dict) or f.get("cut") is False:
            continue
        try:
            u, v = float(f.get("u")), float(f.get("v"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(u) and math.isfinite(v)):
            continue
        role = f.get("role")
        name = _hole_name(f)
        R = _hole_radius(f, info)
        slot = f.get("slot") if isinstance(f.get("slot"), dict) else None
        travel = float(slot.get("travel_mm") or 0.0) if slot else 0.0
        sdir = slot.get("dir") if slot else None
        # axis -> (centre along it, the slot runs along it)
        along = {}
        if role == "top":
            along = {"x": (u - ox, sdir == "u"), "y": (v - oy, sdir == "v")}
            par = None
        elif role == "side":
            along = {"x": (u - ox, sdir == "u")}
            par = ("y", (u - ox, v))                 # its axis is Y: parallel to a Y cut's normal
        elif role == "end":
            along = {"y": (u - oy, sdir == "u")}
            par = ("x", (u - oy, v))                 # its axis is X
        else:
            continue
        for ax, (c, slotted) in along.items():
            r = R + (travel / 2.0 if slotted else 0.0)
            m = KEEP_MARGIN_MM + reach
            out[ax].append({"axis": ax, "c": c, "R": r, "from": c - r - m, "to": c + r + m, "why": name})
        if par:
            ax, (pa, pb) = par
            length = L if ax == "x" else W
            if _blind(f):
                dep = float(f.get("depth_mm") or 10.0) + KEEP_MARGIN_MM
                # Which end it is drilled from is the view's near face and its flips; both
                # ends are kept clear, at no cost when the depth is under MIN_PIECE_MM.
                for lo, hi in ((0.0, dep), (length - dep, length)):
                    out[ax].append({"axis": ax, "c": (lo + hi) / 2, "R": (hi - lo) / 2, "from": lo, "to": hi,
                                    "why": name + " (blind, from the end)"})
            else:
                out["par"][ax].append({"a": pa, "b": pb, "R": float(f.get("d_cut") or 0.0) / 2.0, "why": name})
                out["notes"].append(f"{name} runs along the cut direction; the joints keep clear of it.")
    return out


def _merged(intervals, length):
    """The forbidden set along one axis: the holes' intervals, plus MIN_PIECE_MM at each end."""
    iv = [(-1e9, MIN_PIECE_MM), (length - MIN_PIECE_MM, 1e9)]
    iv += [(k["from"], k["to"]) for k in intervals]
    iv.sort()
    out = []
    for a, b in iv:
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _allowed(x, merged) -> bool:
    return not any(a < x < b for a, b in merged)


def _nearest(x, merged) -> List[float]:
    """x if a cut may go there, else the clear places either side of it (nearest first)."""
    for a, b in merged:
        if a < x < b:
            c = [p for p in (a, b) if _allowed(p, merged) and -1e8 < p < 1e8]
            c.sort(key=lambda p: abs(p - x))
            return c
    return [x]


def _last_allowed_le(x, lo, merged) -> Optional[float]:
    """The largest place a cut may go that is <= x and >= lo."""
    if x < lo:
        return None
    for a, b in merged:
        if a < x < b:
            return a if a >= lo and _allowed(a, merged) else None
    return x


# ---------------------------------------------------------------------------------------
# Plan (2-D, cheap)
# ---------------------------------------------------------------------------------------
def _reach(req, info) -> float:
    """How far a joint reaches either side of its cut: a hole (or its boss) inside that would
    be covered by the splice strip or hit by a pin."""
    j = req["joint"]
    if j == "auto":
        j = "splice" if info.get("kind") == "shell" else "pins"
    if j == "pins":
        return req["pin"]["len_mm"] / 2.0 + 0.5
    if j == "splice":
        return req["splice_len_mm"] / 2.0
    return 0.0


def _r1(x):
    return round(float(x) + 0.0, 1)


def cut_label(axis: str, k: int) -> str:
    """A cut's name as the dialog shows it: crosswise cuts 'Cut 1..n' (from the left end),
    lengthwise ones 'Lengthwise cut 1..m'. One numbering over both read 'Cut 4' for the only
    lengthwise cut, which the owner could not find in the list."""
    return ("Lengthwise cut {}" if axis == "y" else "Cut {}").format(k)


def _label_cuts(cuts) -> None:
    """Give each cut its 'label' (cut_label) by its own axis, in order along it."""
    for ax in ("x", "y"):
        for k, c in enumerate(sorted((c for c in cuts if c["axis"] == ax), key=lambda c: c["at_mm"]), 1):
            c["label"] = cut_label(ax, k)


def plan(footprint, info, req) -> Dict[str, Any]:
    """Where to cut (2-D only): keep-outs round holes, auto (fewest pieces, then even) or the
    typed cuts, and each piece's turn on the bed. Raises SplitRefused with .info."""
    b = footprint.bounds()
    ox, oy = float(b[0]), float(b[1])
    L, W = float(b[2] - b[0]), float(b[3] - b[1])
    fp = footprint.translate([-ox, -oy])
    s, _sz = _shrink(info)
    bed = req["bed_mm"]
    m = req["bed_margin_mm"]
    usable = (bed[0] - 2 * m, bed[1] - 2 * m)
    ko = _keep_outs(info, ox, oy, L, W, _reach(req, info))
    mx, my = _merged(ko["x"], L), _merged(ko["y"], W)
    warnings: List[str] = []
    if max(L, W) * s > MAX_FOOTPRINT_MM:
        raise SplitRefused("This part is {:.0f} mm long; splitting takes parts up to {:.0f} mm.".format(
            max(L, W) * s, MAX_FOOTPRINT_MM), {"auto": bool(req["auto"]), "axis_len_mm": _r1(L), "width_mm": _r1(W),
                                               "needed": True})
    base = {"auto": bool(req["auto"]), "axis_len_mm": _r1(L), "width_mm": _r1(W), "origin": [ox, oy],
            "bed_mm": bed, "usable_mm": [_r1(usable[0]), _r1(usable[1])], "joint": req["joint"],
            "keep_out": [{"axis": k["axis"], "from_mm": _r1(max(0.0, k["from"])),
                          "to_mm": _r1(min(L if k["axis"] == "x" else W, k["to"])), "why": k["why"]}
                         for k in ko["x"] + ko["y"]],
            "notes": list(ko["notes"]), "warnings": warnings}
    cache: Dict[Tuple, Dict[str, Any]] = {}

    def cell(x0, x1, y0, y1):
        key = (round(x0, 6), round(x1, 6), round(y0, 6), round(y1, 6))
        if key not in cache:
            # The outer edges overshoot so the outline's own edge is never shaved off.
            xa, xb = (x0 - 1.0 if x0 <= 1e-9 else x0), (x1 + 1.0 if x1 >= L - 1e-9 else x1)
            ya, yb_ = (y0 - 1.0 if y0 <= 1e-9 else y0), (y1 + 1.0 if y1 >= W - 1e-9 else y1)
            clip = fp ^ _rect(xa, xb, ya, yb_)
            pts = _hull_pts(clip) * s
            r = _fit(pts, usable)
            r["area"] = clip.area()
            r["bodies"] = len(clip.decompose()) if not clip.is_empty() else 0
            cache[key] = r
        return cache[key]

    def bands(ycuts):
        e = [0.0] + list(ycuts) + [W]
        return list(zip(e[:-1], e[1:]))

    def slab_fits(a, bb, yb):
        return all(cell(a, bb, y0, y1)["ok"] or cell(a, bb, y0, y1)["area"] < 1.0 for y0, y1 in yb)

    whole = cell(0.0, L, 0.0, W)
    base["rotate_deg_whole"] = whole["deg"] if whole["ok"] else None
    base["needed"] = not whole["ok"]

    def too_many(n):
        nx = max(1, math.ceil(L * s / max(usable)))
        ny = max(1, math.ceil(W * s / max(usable))) if W * s > max(usable) * 1.42 else 1
        n = max(n, nx * ny, MAX_PIECES + 1)
        return SplitRefused("This part would need {} pieces on a {:g}x{:g} bed; at most {}. Use a bigger bed "
                            "in 🎯 Printer fit.".format(n, bed[0], bed[1], MAX_PIECES),
                            dict(base, pieces_n=n, needed=True))

    blocked: List[Dict[str, Any]] = []        # where an automatic plan found no clear place

    def greedy(yb, max_x):
        """Crosswise cuts from the left, each as far along as the bands still fit, or None
        when this way fails (too many pieces, or a hole sits where a cut must go): the caller
        then tries lengthwise cuts too. Raising here stopped the other plans being tried, so
        the 818 x 321 step pad on a 256 bed was refused outright."""
        cuts, a = [], 0.0
        while True:
            if slab_fits(a, L, yb):
                return cuts
            if len(cuts) + 1 >= max_x:
                return None
            if not slab_fits(a, min(L, a + MIN_PIECE_MM), yb):
                return None                              # even a thin slice is too wide: cut along Y too
            lo, hi = a + MIN_PIECE_MM, L
            for _ in range(BISECT_ITERS):
                mid = (lo + hi) / 2.0
                if slab_fits(a, mid, yb):
                    lo = mid
                else:
                    hi = mid
            lo = max(a + MIN_PIECE_MM, math.floor((lo - FIT_SLACK_MM) * 10.0) / 10.0)
            bpos = _last_allowed_le(lo, a + MIN_PIECE_MM, mx)
            if bpos is None or bpos <= a + 1e-6:
                k = next((k for k in ko["x"] if k["from"] < lo < k["to"]), None)
                blocked.append({"axis": "x", "from_mm": _r1(a), "to_mm": _r1(lo), "why": k["why"] if k else None,
                                "hole_mm": _r1(k["c"]) if k else None})
                return None
            cuts.append(bpos)
            a = bpos

    def balance(cuts, yb):
        n = len(cuts) + 1
        out, prev = [], 0.0
        for i in range(1, n):
            cand = _nearest(i * L / n, mx)
            pick = next((c for c in cand if c - prev >= MIN_PIECE_MM - 1e-6), None)
            if pick is None:
                return cuts
            out.append(pick)
            prev = pick
        if L - prev < MIN_PIECE_MM - 1e-6:
            return cuts
        e = [0.0] + out + [L]
        if all(slab_fits(e[k], e[k + 1], yb) for k in range(n)):
            return out
        return cuts

    def rounded(cuts, yb, merged):
        """Cuts to 0.1 mm (the nearest, else down, else up) where the pieces still fit and no
        cut lands in a keep-out; a cut that cannot be rounded keeps its place."""
        out = list(cuts)
        for i, c in enumerate(cuts):
            for r in (_r1(c), math.floor(c * 10.0) / 10.0, math.ceil(c * 10.0) / 10.0):
                trial = out[:i] + [r] + out[i + 1:]
                e = [0.0] + trial + [L]
                if _allowed(r, merged) and all(slab_fits(e[k], e[k + 1], yb) for k in range(len(trial) + 1)):
                    out = trial
                    break
        return out

    def count(xc, yc):
        return sum(1 for cx in range(len(xc) + 1) for cy in range(len(yc) + 1)
                   if cell(([0.0] + list(xc) + [L])[cx], ([0.0] + list(xc) + [L])[cx + 1],
                           ([0.0] + list(yc) + [W])[cy], ([0.0] + list(yc) + [W])[cy + 1])["area"] >= 1.0)

    def slanted(xc, yc):
        xe_, ye_ = [0.0] + list(xc) + [L], [0.0] + list(yc) + [W]
        return sum(1 for cx in range(len(xe_) - 1) for cy in range(len(ye_) - 1)
                   if cell(xe_[cx], xe_[cx + 1], ye_[cy], ye_[cy + 1])["deg"] not in (0.0, 90.0))

    ycuts: List[float] = []
    if req["auto"]:
        xcuts: Optional[List[float]] = []
        if base["needed"]:
            # Every way of banding the part lengthwise (none, 2 bands, 3 ...) gets a crosswise
            # plan; the one with the fewest pieces wins, then the one with the fewest pieces laid
            # diagonally. X cuts alone used to win whenever they worked: a 600 x 300 bar became
            # 12 diagonal 50 mm slices where 2 bands x 3 make 6 straight pieces.
            options = []
            xo = greedy(bands([]), MAX_PIECES)
            if xo is not None:
                options.append(([], xo))
            for k in range(1, MAX_PIECES):
                best_n = min((count(xc, yc) for yc, xc in options), default=MAX_PIECES + 1)
                if k + 1 >= best_n or k + 1 > MAX_PIECES // 1:
                    break
                yc = []
                for j in range(1, k + 1):
                    cand = _nearest(j * W / (k + 1), my)
                    if cand:
                        yc.append(cand[0])
                if len(yc) != k or any(b2 - a2 < MIN_PIECE_MM - 1e-6 for a2, b2 in zip([0.0] + yc, yc + [W])):
                    continue
                xc = greedy(bands(yc), MAX_PIECES // (k + 1))
                if xc is not None:
                    options.append((yc, xc))
            if not options:
                if blocked:
                    bk = blocked[0]
                    n_try = max(2, int(math.ceil(L * s / max(1.0, max(usable) - FIT_SLACK_MM))))
                    try_cuts = [_r1(L * i / n_try) for i in range(1, n_try)]
                    where = (" {} is in the way between {:g} and {:g} mm.".format(bk["why"], bk["from_mm"], bk["to_mm"])
                             if bk.get("why") else "")
                    raise SplitRefused("Couldn't find a cut that misses the holes." + where +
                                       " Move a cut by hand below, or print without splitting.",
                                       dict(base, blocked=bk, needed=True,
                                            try_cuts=[{"axis": "x", "at_mm": c} for c in try_cuts]))
                raise too_many(MAX_PIECES + 1)
            ycuts, xcuts = min(options, key=lambda o: (count(o[1], o[0]), slanted(o[1], o[0]), len(o[0])))
            yb = bands(ycuts)
            xcuts = rounded(balance(xcuts, yb), yb, mx)
            ycuts = [_r1(y) for y in ycuts]
        cuts = [{"axis": "x", "at_mm": c, "auto": True} for c in xcuts] + \
               [{"axis": "y", "at_mm": c, "auto": True} for c in ycuts]
    else:
        cuts = [dict(c, auto=False) for c in req["cuts"]]
        xcuts = sorted(c["at_mm"] for c in cuts if c["axis"] == "x")
        ycuts = sorted(c["at_mm"] for c in cuts if c["axis"] == "y")
        if (len(xcuts) + 1) * (len(ycuts) + 1) > MAX_PIECES:
            raise SplitRefused("Those cuts make {} pieces; at most {}.".format(
                (len(xcuts) + 1) * (len(ycuts) + 1), MAX_PIECES), dict(base, cuts=cuts))
        ordered = sorted(cuts, key=lambda c: (c["axis"], c["at_mm"]))
        _label_cuts(ordered)
        for c in ordered:
            ax, at = c["axis"], c["at_mm"]
            n = c["label"]
            refused = {"axis": ax, "at_mm": _r1(at), "label": n}
            length = L if ax == "x" else W
            same = [o["at_mm"] for o in ordered if o["axis"] == ax and o is not c]
            if not (0.0 < at < length):
                raise SplitRefused("{} at {:g} mm is outside the part ({:.0f} mm {}).".format(
                    n, _r1(at), length, "long" if ax == "x" else "wide"), dict(base, cuts=cuts, refused=refused))
            gaps = [at, length - at] + [abs(at - o) for o in same]
            sl = min(gaps)
            if sl < MIN_PIECE_MM:
                raise SplitRefused("{} at {:g} mm leaves a {:.0f} mm sliver; keep cuts {:.0f} mm from the ends and "
                                   "from each other.".format(n, _r1(at), max(0.0, sl), MIN_PIECE_MM),
                                   dict(base, cuts=cuts, refused=refused))
            merged = mx if ax == "x" else my
            for k in (ko["x"] if ax == "x" else ko["y"]):
                if abs(at - k["c"]) < k["R"]:
                    sug = [_r1(p) for p in _nearest(at, merged)]
                    sug_s = " or ".join("{:g} mm".format(p) for p in sorted(sug))
                    # The refused cut's axis and place go back with the clear places, so "Move it
                    # to N mm" moves that cut: picked by distance alone, it moved a crosswise
                    # cut when the lengthwise one was refused.
                    raise SplitRefused("{} at {:g} mm goes through {}.{}".format(
                        n, _r1(at), k["why"], (" Nearest clear places: " + sug_s + ".") if sug else
                        " There is no clear place near it."),
                        dict(base, cuts=cuts, suggest_mm=sorted(sug), refused=refused))
            for k in (ko["x"] if ax == "x" else ko["y"]):
                if k["from"] < at < k["to"]:
                    warnings.append("{} at {:g} mm is {:.0f} mm from {}; the joint may reach it.".format(
                        n, _r1(at), abs(at - k["c"]), k["why"]))
                    break
    # The 3-D cut and its joints grow with the length cut through (each joiner's foot is
    # offset and bevelled): bounded here, before any of that work, with a plain reason.
    joiner = len(xcuts) * W + len(ycuts) * L
    if joiner > MAX_JOINER_MM:
        raise SplitRefused("Those cuts run {:.0f} mm through the part in all; splitting takes at most {:.0f} mm. "
                           "Use fewer lengthwise cuts, or a bigger bed.".format(joiner, MAX_JOINER_MM),
                           dict(base, cuts=cuts))
    # Pieces, numbered from the as-traced X-min, then Y-min.
    xe = [0.0] + list(xcuts) + [L]
    ye = [0.0] + list(ycuts) + [W]
    pieces = []
    for cx in range(len(xe) - 1):
        for cy in range(len(ye) - 1):
            r = cell(xe[cx], xe[cx + 1], ye[cy], ye[cy + 1])
            if r["area"] < 1.0:
                continue
            p = {"i": len(pieces) + 1, "col": cx, "row": cy, "from_mm": _r1(xe[cx]), "to_mm": _r1(xe[cx + 1]),
                 "fits_bed": bool(r["ok"]), "rotate_deg": r["deg"], "bodies_2d": r["bodies"]}
            if ycuts:
                p.update(y_from_mm=_r1(ye[cy]), y_to_mm=_r1(ye[cy + 1]))
            pieces.append(p)
            if not r["ok"]:
                warnings.append("Piece {} does not fit the bed ({:.0f} x {:.0f} mm usable) at any turn.".format(
                    p["i"], usable[0], usable[1]))
    for i, c in enumerate(sorted(cuts, key=lambda c: (c["axis"], c["at_mm"])), 1):
        c["i"] = i
        near = [(abs(c["at_mm"] - k["c"]), k["why"]) for k in (ko["x"] if c["axis"] == "x" else ko["y"])
                if "blind" not in k["why"]]
        if near:
            dmin, why = min(near)
            c["nearest_hole_mm"], c["nearest_hole"] = _r1(dmin), why
    cuts.sort(key=lambda c: c["i"])
    _label_cuts(cuts)
    return dict(base, cuts=cuts, x_cuts=list(xcuts), y_cuts=list(ycuts), pieces=pieces, pieces_n=len(pieces),
                L=L, W=W, s=s, usable=usable, par=ko["par"], n_holes=len(info.get("features") or []))


def plan_summary(p: Dict[str, Any]) -> Dict[str, Any]:
    """info.split_plan: what the dialog's 'needs N pieces' line says, by the server's rule."""
    return {"needed": bool(p.get("needed")), "pieces_n": int(p.get("pieces_n") or 1),
            "cuts": [{"axis": c["axis"], "at_mm": c["at_mm"]} for c in p.get("cuts") or []],
            "rotate_deg_whole": p.get("rotate_deg_whole"), "usable_mm": p.get("usable_mm"),
            "axis_len_mm": p.get("axis_len_mm")}


# ---------------------------------------------------------------------------------------
# Joints (per cut, on the real section)
# ---------------------------------------------------------------------------------------
def _section(man, axis, at):
    """The part's cross-section in the plane of a cut: (y, z) for an X cut, (x, z) for Y."""
    return man.transform(_YZX if axis == "x" else _XZY).slice(float(at))


def _prism(cs, axis, lo, hi):
    """A section-plane shape extruded across the cut plane over [lo, hi] and put back."""
    return mf.Manifold.extrude(cs, float(hi - lo)).translate([0.0, 0.0, float(lo)]).transform(_BACK[axis])


def _teardrop(r: float, a: float, b: float):
    """A horizontal hole that prints without sagging: a circle with a 45° point toward +z
    (up in the print), the shape a slicer bridges cleanly."""
    n = hf.segments(r)
    t = np.linspace(math.radians(135.0), math.radians(405.0), max(8, int(n * 0.75)) + 1)
    pts = np.c_[r * np.cos(t), r * np.sin(t)]
    pts = np.vstack([pts, [[0.0, r * math.sqrt(2.0)]]])
    return mf.CrossSection([pts + [a, b]])


def teardrop_area(r: float) -> float:
    return 0.75 * math.pi * r * r + r * r


def _inside(cs, pts) -> np.ndarray:
    if len(pts) == 0 or cs.is_empty():
        return np.zeros(len(pts), bool)
    return np.asarray(cs.winding_number(np.asarray(pts, float)), int) != 0


def _centroid(cs) -> np.ndarray:
    tot, acc = 0.0, np.zeros(2)
    for p in cs.to_polygons():
        q = np.asarray(p, float)
        x, y = q[:, 0], q[:, 1]
        x1, y1 = np.roll(x, -1), np.roll(y, -1)
        cr = x * y1 - x1 * y
        a = cr.sum() / 2.0
        if abs(a) < 1e-12:
            continue
        acc += np.array([((x + x1) * cr).sum(), ((y + y1) * cr).sum()]) / 6.0
        tot += a
    if abs(tot) < 1e-12:
        b = cs.bounds()
        return np.array([(b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0])
    return acc / tot


def _place_pins(safe, n_want: int, d: float, small: bool) -> List[np.ndarray]:
    """Pins as far apart as the safe region allows (they stop the joint twisting), pulled 15%
    toward the middle when that is still safe, extra ones evenly between."""
    if safe.is_empty() or safe.area() <= 0:
        return []
    cands = [np.asarray(p, float) for p in safe.to_polygons()]
    pts = np.vstack(cands) if cands else np.zeros((0, 2))
    b = safe.bounds()
    gx, gy = np.meshgrid(np.linspace(b[0], b[2], 6), np.linspace(b[1], b[3], 4))
    grid = np.c_[gx.ravel(), gy.ravel()]
    pts = np.vstack([pts, grid[_inside(safe, grid)]]) if len(pts) else grid[_inside(safe, grid)]
    if len(pts) == 0:
        return []
    if len(pts) > 400:
        pts = pts[np.linspace(0, len(pts) - 1, 400).astype(int)]
    cen = _centroid(safe)
    if n_want <= 1 or len(pts) == 1:
        if not small:
            return []
        k = int(np.argmin(np.linalg.norm(pts - cen, axis=1)))
        c = cen if _inside(safe, cen[None, :])[0] else pts[k]
        return [c]
    D = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=2)
    i, j = np.unravel_index(int(np.argmax(D)), D.shape)
    if D[i, j] < 2.5 * d:
        if small:
            k = int(np.argmin(np.linalg.norm(pts - cen, axis=1)))
            return [cen if _inside(safe, cen[None, :])[0] else pts[k]]
        return []
    p1, p2 = pts[i].copy(), pts[j].copy()
    for p in (p1, p2):
        q = p + 0.15 * (cen - p)
        if _inside(safe, q[None, :])[0]:
            p[:] = q
    out = [p1, p2]
    for k in range(1, n_want - 1):
        q = p1 + (p2 - p1) * k / (n_want - 1)
        if not _inside(safe, q[None, :])[0]:
            far = [c for c in pts if min(np.linalg.norm(c - o) for o in out) >= 2.5 * d]
            if not far:
                continue
            q = min(far, key=lambda c: np.linalg.norm(c - q))
        if min(np.linalg.norm(q - o) for o in out) >= 2.5 * d:
            out.append(q)
    return out


def _largest(cs):
    if cs.is_empty():
        return cs
    parts = cs.decompose()
    return max(parts, key=lambda c: c.area()) if parts else cs


def _wall(S) -> float:
    """The section's wall: twice the largest r with S shrunk by r still non-empty."""
    if S.is_empty():
        return 0.0
    b = S.bounds()
    lo, hi = 0.0, max(b[2] - b[0], b[3] - b[1]) / 2.0 + 1.0
    for _ in range(24):
        mid = (lo + hi) / 2.0
        if S.offset(-mid, mf.JoinType.Miter).is_empty():
            hi = mid
        else:
            lo = mid
    return 2.0 * lo


def _rect(lo_a, hi_a, lo_b, hi_b):
    return mf.CrossSection.square([max(1e-6, hi_a - lo_a), max(1e-6, hi_b - lo_b)]).translate([lo_a, lo_b])


def pin_hole_d(pin, fit) -> float:
    """A joint's pin hole: the pin plus the profile's measured fit for that kind of pin (slip
    for filament and printed pins, snug for a steel dowel), as a typed pin hole is made, so
    a dowel in a joint and one in a typed pin hole get the same hole on the same printer."""
    field = HT.PIN_FIT_FIELD[PIN_KINDS[pin["kind"]]["fit"]]
    fits = hf.default_fits()
    v = fit.get(field) if isinstance(fit, dict) else None
    extra = float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else fits[field]
    return float(pin["d_mm"]) + extra


def _joint(man, axis, at_f, seg, req, fit, discs, idx, s=1.0) -> Dict[str, Any]:
    """The joint for one cut (one segment of it, between two Y cuts when there are any):
    pins, a splice strip, or a plain cut, with the cutters and the strip as solids. `idx` is
    the cut's name as the dialog shows it ('Cut 2', 'Lengthwise cut 1')."""
    # The whole section finds the inside and the walls; a segment (between two cuts along the
    # other axis) only clips what is placed, so a strip across the deck between two
    # lengthwise cuts still knows where the cavity is.
    S_full = _section(man, axis, at_f)
    S0 = S_full ^ seg["rect_full"] if seg is not None else S_full
    out: Dict[str, Any] = {"joint": "none", "cutters": [], "splice": None, "pins": [], "warn": None, "note": None}
    if S0.is_empty() or S0.area() <= 0:
        # One segment of a cut between two cuts along the other axis can miss the part (an
        # L-shaped cover's arm, beyond its leg): nothing to join there, nothing to say.
        if seg is None:
            out["warn"] = f"{idx} crosses no material."
        return out
    b = S0.bounds()
    across = max(b[2] - b[0], b[3] - b[1])
    want = req["joint"]
    pin = req["pin"]
    hole_d = pin_hole_d(pin, fit)
    r = hole_d / 2.0
    D = pin["len_mm"] / 2.0 + 0.5
    disc_cs = [mf.CrossSection.circle(dk["R"] + PIN_WALL_MM, 48).translate([dk["a"], dk["b"]]) for dk in discs]

    def sections(offs):
        return [S_full if o == 0.0 else _section(man, axis, at_f + o) for o in offs]

    pins: List[np.ndarray] = []
    if want in ("auto", "pins"):
        a = D + 1.2
        safe = None
        for S in sections((-a, -a / 2.0, 0.0, a / 2.0, a)):
            A = S.offset(-(r + PIN_WALL_MM), mf.JoinType.Round)
            # the teardrop's point reaches r*sqrt(2) up: keep the wall above it too
            A = A ^ A.translate([0.0, -(math.sqrt(2.0) - 1.0) * r])
            safe = A if safe is None else safe ^ A
        for dc in disc_cs:
            safe = safe - dc.offset(r, mf.JoinType.Round)
        if seg is not None:
            safe = safe ^ seg["rect_in"].offset(-(r + PIN_WALL_MM), mf.JoinType.Miter)
        sb = safe.bounds() if not safe.is_empty() else (0, 0, 0, 0)
        ext = max(sb[2] - sb[0], sb[3] - sb[1])
        n = 2 if ext < 80 else 3 if ext < 200 else 4
        if req["pins_per_cut"]:
            n = min(n, req["pins_per_cut"])
        pins = _place_pins(safe, n, hole_d, across < SMALL_SECTION_MM or req["pins_per_cut"] == 1)
        if pins and (len(pins) >= 2 or across < SMALL_SECTION_MM or req["pins_per_cut"] == 1 or want == "pins"):
            out.update(joint="pins", pins=pins, hole_d=hole_d, depth=D)
            for (pa, pb) in pins:
                out["cutters"].append(_prism(_teardrop(r, pa, pb), axis, at_f - D, at_f + D))
            if len(pins) == 1:
                out["note"] = "one pin lets it twist; glue it"
            return out
        if want == "pins":
            out["warn"] = (f"{idx}: there is no room for {pin['d_mm']:g} mm pin holes with "
                           f"{PIN_WALL_MM:g} mm of plastic round them; it is glued flat.")
            return out
    if want in ("auto", "splice"):
        c = req["clearance_mm"]
        # The wall as designed (the file is scaled for shrink; joint sizes are not), and the
        # strip to 0.1 mm: 3 mm walls give 2.4 mm, a sliding fit with the 0.2 mm glue gap.
        wall = _wall(S0) / s
        t = req["splice_t_mm"] or round(min(3.0, max(1.6, 0.8 * wall)), 1)
        h = min(req["splice_len_mm"] / 2.0, max(5.0, seg["reach"] if seg else req["splice_len_mm"] / 2.0))

        def band_of(S):
            if S.is_empty():
                return None, None
            hull = S.hull()
            cav = _largest(hull - S)
            if cav.is_empty():
                return None, None
            ring = S.offset(c + t, mf.JoinType.Miter) - S.offset(c, mf.JoinType.Miter)
            bnd = ring ^ cav ^ hull.offset(-SPLICE_RIM_GAP_MM, mf.JoinType.Miter)
            return bnd, cav
        ideal, _cav0 = band_of(S_full)
        band = None
        blocked_at = None              # the first offset where the cavity is gone: a cross wall
        if ideal is not None and not ideal.is_empty():
            band = ideal
            for o in (-h / 2.0, h / 2.0, -h, h):
                bk, _ = band_of(_section(man, axis, at_f + o))
                band = band ^ bk if bk is not None else mf.CrossSection()
                # Where the cavity under the tab stops (a cross wall, or another arm of the
                # outline): the reach at which most of the tab is lost.
                if blocked_at is None and (band.is_empty() or band.area() < 0.3 * ideal.area()):
                    blocked_at = abs(o)
            for dc in disc_cs:
                band = band - dc
            if seg is not None:
                inset = seg["rect_in"].offset(-SPLICE_RIM_GAP_MM, mf.JoinType.Miter)
                band = band ^ inset
                ideal = ideal ^ inset
            band = _largest(band)
        usable = (band is not None and not band.is_empty() and ideal.area() >= 20.0 * t
                  and band.area() >= 0.3 * ideal.area())
        if usable:
            body = _prism(band, axis, at_f - h, at_f + h)
            out.update(joint="splice", splice=body, t=t, half=h, wall=wall, band_area=band.area())
            return out
    if want == "none":
        return out
    if want in ("auto", "splice") and ideal is not None and not ideal.is_empty() and blocked_at is not None:
        # The section itself has room (a full U), but the tab's reach runs into a cross wall
        # or the end: on the L-shaped cover a cut 26 mm from the leg's inner wall was told it
        # was "too thin", which it is not, and given no way out.
        out["warn"] = (f"{idx} is within about {blocked_at:.0f} mm of a cross wall, so the joining tab can't reach "
                       f"across it; it is glued flat. Move the cut further from that wall.")
        out["cross_wall"] = True
        return out
    out["warn"] = f"{idx}: this joint is too thin for pins or a joining tab; it is glued flat."
    return out


def _relief(axis, at_f, e, bb):
    """A V along the cut line on the bed: each cut face loses a right-angled wedge with legs
    e at its bed edge. Without it the first layer's bulge (elephant's foot) stops the two
    faces meeting flush; the V left on the deck is filled with the seam."""
    x0, y0, z0, x1, y1, z1 = bb
    tri = mf.CrossSection([np.array([[at_f - e - 1.0, z0 - 1.0], [at_f + e + 1.0, z0 - 1.0], [at_f, z0 + e]])])
    if axis == "x":            # section-plane (x, z), extruded along y
        return _prism(tri, "y", y0 - 1.0, y1 + 1.0)
    return _prism(tri, "x", x0 - 1.0, x1 + 1.0)


def _bevel(body, e):
    """Break the bed edges of a joiner by about e (three 1/3 steps): it slides in past the
    piece's first-layer bulge and its own."""
    if e <= 0:
        return body
    bb = body.bounding_box()
    foot = body.slice(bb[2] + 0.01)
    if foot.is_empty():
        return body
    # The foot of a long lengthwise strip had thousands of vertices (4,700 for 570 mm) and each
    # offset grew faster than linearly: 34 s a strip on a 4 m part. 0.05 mm is far under what
    # a nozzle can print and keeps the bevel the same to the eye.
    foot = foot.simplify(BEVEL_SIMPLIFY_MM)
    big = _rect(bb[0] - 2, bb[3] + 2, bb[1] - 2, bb[4] + 2)
    cut = []
    for k in range(3):
        inset = e * (3 - k) / 3.0
        ring = big - foot.offset(-inset, mf.JoinType.Miter)
        zlo = bb[2] - 1.0 if k == 0 else bb[2] + e * k / 3.0
        zhi = bb[2] + e * (k + 1) / 3.0
        cut.append(mf.Manifold.extrude(ring, zhi - zlo).translate([0.0, 0.0, zlo]))
    out = body - mf.Manifold.batch_boolean(cut, mf.OpType.Add)
    return out if not out.is_empty() and out.volume() > 0.5 * body.volume() else body


def _place(man, bed, usable):
    """Turn a body about Z to its fit and centre it on the bed, min z = 0."""
    pts = _hull_pts(man.project())
    f = _fit(pts, usable)
    m = man.rotate([0.0, 0.0, float(f["deg"])]) if f["deg"] else man
    bb = m.bounding_box()
    m = m.translate([bed[0] / 2.0 - (bb[0] + bb[3]) / 2.0, bed[1] / 2.0 - (bb[1] + bb[4]) / 2.0, -bb[2]])
    return m, f


def _pin_bodies(n, d, length, bed):
    """Printed D-pins, flat side down, in rows, centred on the bed."""
    r = d / 2.0
    circ = mf.CrossSection.circle(r, hf.segments(r))
    flat = -r + PRINTED_PIN_FLAT * d
    dshape = circ ^ _rect(-r - 1, r + 1, flat, r + 1)
    one = _prism(dshape, "x", 0.0, length).translate([0.0, 0.0, -flat])
    pitch = d + 3.0
    per_row = max(1, int((bed[1] - 10) // pitch))
    bodies = []
    for k in range(n):
        row, col = k % per_row, k // per_row
        bodies.append(one.translate([col * (length + 4.0), row * pitch, 0.0]))
    m = mf.Manifold.batch_boolean(bodies, mf.OpType.Add) if len(bodies) > 1 else bodies[0]
    bb = m.bounding_box()
    return m.translate([bed[0] / 2.0 - (bb[0] + bb[3]) / 2.0, bed[1] / 2.0 - (bb[1] + bb[4]) / 2.0, -bb[2]])


# ---------------------------------------------------------------------------------------
# Apply (3-D)
# ---------------------------------------------------------------------------------------
def _closed_tris(man, what):
    t = manifold_tris(man)
    rep = mesh_report(t)
    if not (rep["watertight"] and rep["oriented"] and rep["volume_mm3"] > 0):
        raise SplitRefused(f"{what}'s mesh did not close.")
    return t, rep


def apply(tris, info, req, plan_, fit_profile=None, preview=False) -> Dict[str, Any]:
    """Cut the print-oriented part along the plan, add the joints, and lay each piece on the
    bed. Returns {"pieces": [{"name", "tris"}], "joiners": [...], "pin_bodies": tris|None,
    "info": split_info, "preview_mesh": {...} (preview only)}."""
    man = tris if isinstance(tris, mf.Manifold) else _manifold(tris)
    bb = man.bounding_box()
    fr = _Frame(bb, info)
    bed, usable = req["bed_mm"], plan_["usable"]
    ox, oy = plan_["origin"]
    warnings = list(plan_["warnings"])
    notes = list(plan_.get("notes") or [])
    xc, yc = list(plan_["x_cuts"]), list(plan_["y_cuts"])
    # Edges of the columns / rows in the FILE frame, ascending.
    xf_cuts = sorted(fr.xf(x) for x in xc)
    yf_cuts = sorted(fr.yf(y) for y in yc)
    xe_f = [bb[0] - 1.0] + xf_cuts + [bb[3] + 1.0]
    ye_f = [bb[1] - 1.0] + yf_cuts + [bb[4] + 1.0]
    relief = float(req["seam_relief_mm"])
    # The outline's own bed chamfer (build_part) is already in the triangles; the cut faces get
    # no more relief than it, so the seam's V never reads deeper than the outline's edge break.
    ch = info.get("bed_chamfer_mm")
    if isinstance(ch, (int, float)) and not isinstance(ch, bool) and math.isfinite(ch) and ch > 0:
        relief = min(relief, float(ch))
    piece_len_f = {}
    cut_infos, joiners_raw, cutters, total_pins = [], [], [], 0
    taken: Dict[float, float] = {}
    hole_d = depth = None
    for c in plan_["cuts"]:
        ax, at = c["axis"], c["at_mm"]
        at_f = fr.cut_f(ax, at)
        # The segments of this cut between cuts along the other axis (section coordinates).
        other = ye_f if ax == "x" else xe_f
        z_lo, z_hi = bb[2] - 1.0, bb[5] + 1.0
        own = xe_f if ax == "x" else ye_f
        k = own.index(min(own, key=lambda v: abs(v - at_f)))
        reach = min(at_f - own[k - 1], own[k + 1] - at_f) - 3.0 if 0 < k < len(own) - 1 else 50.0
        segs = []
        lo_end, hi_end = (bb[1], bb[4]) if ax == "x" else (bb[0], bb[3])
        for a0, a1 in zip(other[:-1], other[1:]):
            # Interior edges are cuts along the other axis: the joint stays off them, and off
            # the reach of that cut's own joint (an X cut's strip or pins near a crossing).
            lo = a0 + taken.get(round(a0, 6), 0.0) if a0 > lo_end else a0 - 10.0
            hi = a1 - taken.get(round(a1, 6), 0.0) if a1 < hi_end else a1 + 10.0
            segs.append({"rect_full": _rect(a0, a1, z_lo, z_hi), "rect_in": _rect(lo, hi, z_lo - 10, z_hi + 10),
                         "reach": reach})
        discs = []
        for dk in plan_["par"][ax]:
            a_f = fr.yf(dk["a"]) if ax == "x" else fr.xf(dk["a"])
            discs.append({"a": a_f, "b": fr.zf(dk["b"]), "R": dk["R"]})
        ci = dict(c)
        joints = []
        for seg in segs:
            j = _joint(man, ax, at_f, seg, req, fit_profile, discs, c.get("label") or cut_label(ax, c["i"]), fr.s)
            joints.append(j)
            cutters += j["cutters"]
            if j["warn"]:
                warnings.append(j["warn"])
            if j["note"]:
                notes.append(f"{c.get('label') or cut_label(ax, c['i'])}: {j['note']}.")
            if j["joint"] == "pins":
                total_pins += len(j["pins"])
                hole_d, depth = j["hole_d"], j["depth"]
            if j["joint"] == "splice":
                joiners_raw.append((c, j))
        kinds = [j["joint"] for j in joints if j["joint"]]
        ci["joint"] = max(set(kinds), key=kinds.count) if kinds else "none"
        pins_rep = []
        for j in joints:
            for (pa, pb) in j["pins"]:
                key = "y" if ax == "x" else "x"
                pins_rep.append({key: _r1(fr.yr(pa) if ax == "x" else fr.xr(pa)), "z": _r1(fr.zr(pb))})
        if pins_rep:
            ci.update(pins=pins_rep, pin_depth_mm=round(joints[0].get("depth") or depth or 0, 2),
                      hole_d_mm=round(hole_d or 0, 3))
        sp = next((j for j in joints if j["joint"] == "splice"), None)
        if sp:
            ci["splice"] = {"len_mm": round(2 * sp["half"], 1), "t_mm": round(sp["t"], 2),
                            "gap_mm": req["clearance_mm"], "wall_mm": round(sp["wall"], 2)}
        cut_infos.append(ci)
        if ax == "x":
            taken[round(at_f, 6)] = max([j.get("depth", 0.0) + 1.0 if j["joint"] == "pins" else
                                         j.get("half", 0.0) + req["clearance_mm"] + 1.0 if j["joint"] == "splice"
                                         else 0.0 for j in joints] + [0.0])
        if relief > 0:
            cutters.append(_relief(ax, at_f, relief, bb))
    whole = man
    if cutters:
        whole = man - mf.Manifold.batch_boolean(cutters, mf.OpType.Add)
    # Columns (file order), then rows.
    cols, cur = [], whole
    for x_f in xf_cuts:
        left, right = cur.split_by_plane([-1.0, 0.0, 0.0], -x_f)
        cols.append(left)
        cur = right
    cols.append(cur)
    grid = []
    for col in cols:
        rows, cur = [], col
        for y_f in yf_cuts:
            lo, hi = cur.split_by_plane([0.0, -1.0, 0.0], -y_f)
            rows.append(lo)
            cur = hi
        rows.append(cur)
        grid.append(rows)
    nx, ny = len(cols), len(grid[0])
    plan_pieces = {(p["col"], p["row"]): p for p in plan_["pieces"]}
    pieces, pinfo, raw_pieces = [], [], []
    mirrored = fr.mirrored
    for cx in range(nx):
        for cy in range(ny):
            fx = nx - 1 - cx if fr.mirrored else cx
            fy = ny - 1 - cy if fr.turned else cy
            p = grid[fx][fy]
            if p.is_empty() or p.volume() < 1.0:
                continue
            i = len(pieces) + 1
            name = "piece_%02d" % i
            pb = p.bounding_box()
            size = [pb[3] - pb[0], pb[4] - pb[1], pb[5] - pb[2]]
            bodies = len(p.decompose())
            foot = p.project().area()
            contact = p.slice(pb[2] + 0.2).area() / foot if foot > 0 else 0.0
            placed, f = _place(p, bed, usable)
            t, rep = _closed_tris(placed, "Piece {}".format(i))
            pl = plan_pieces.get((cx, cy), {})
            item = {"i": i, "name": name, "from_mm": pl.get("from_mm", _r1(fr.xr(pb[0] if not mirrored else pb[3]))),
                    "to_mm": pl.get("to_mm"), "size_mm": [round(v, 1) for v in size],
                    "rotate_deg": f["deg"], "fits_bed": bool(f["ok"]), "volume_mm3": round(rep["volume_mm3"], 1),
                    "triangles": rep["triangles"], "bodies": bodies, "bed_contact": round(contact, 3)}
            if "y_from_mm" in pl:
                item.update(y_from_mm=pl["y_from_mm"], y_to_mm=pl["y_to_mm"])
            if not f["ok"] and pl.get("fits_bed", True):
                warnings.append(f"Piece {i} is {size[0]:.0f} x {size[1]:.0f} mm and does not fit the "
                                f"{usable[0]:.0f} x {usable[1]:.0f} mm usable bed at any turn.")
            if bodies > 1:
                warnings.append(f"Piece {i} comes out as {bodies} separate bodies; move the cut next to it.")
            if contact < BED_CONTACT_WARN:
                warnings.append(f"Piece {i} touches the bed only a little; use a brim.")
            if size[2] > bed[2]:
                warnings.append(f"Piece {i} is taller than the build height ({size[2]:.0f} mm on a "
                                f"{bed[2]:.0f} mm printer); cutting straight down cannot fix that.")
            pieces.append({"name": name, "tris": t})
            pinfo.append(item)
            raw_pieces.append((p, cx, cy))
            piece_len_f[i] = size
    joiners, jinfo, raw_joiners = [], [], []
    for n, (c, j) in enumerate(joiners_raw, 1):
        body = j["splice"]
        jb = body.bounding_box()
        local = _bevel(body.translate([0.0, 0.0, -jb[2]]), 0.3)
        placed, f = _place(local, bed, usable)
        # "tab": the dialog calls this joint "Tab inside", so the ZIP and ASSEMBLY.txt say
        # "joining tab" too (they said "splice strip", a word the owner never saw).
        name = "tab_%02d" % n
        t, rep = _closed_tris(placed, "Joining tab {}".format(n))
        pb = placed.bounding_box()
        joiners.append({"name": name, "tris": t})
        # Which pieces this tab joins: those whose box overlaps the tab's, in the file frame.
        # With a lengthwise cut a cross cut has one tab per half, and ASSEMBLY.txt said "glue
        # tab 2 into pieces 1 and 2 and 3 and 4" and never named tabs 1, 3, 5, 7, 8 or 9.
        joins = []
        for k, (rp, _cx, _cy) in enumerate(raw_pieces):
            rb = rp.bounding_box()
            if all(min(jb[a + 3], rb[a + 3]) - max(jb[a], rb[a]) > 0.5 for a in range(3)):
                joins.append(pinfo[k]["i"])
        jinfo.append({"name": name, "cut": c["i"], "size_mm": [round(pb[3] - pb[0], 1), round(pb[4] - pb[1], 1),
                                                                round(pb[5] - pb[2], 1)],
                      "volume_mm3": round(rep["volume_mm3"], 1), "rotate_deg": f["deg"], "pieces": joins})
        raw_joiners.append((body, c))
    pin_tris = None
    pin = req["pin"]
    if pin["kind"] == "printed" and total_pins:
        pb_ = _pin_bodies(total_pins, pin["d_mm"], 2 * (pin["len_mm"] / 2.0 + 0.5) - 1.0, bed)
        pin_tris, _ = _closed_tris(pb_, "The pins")
    total = sum(len(p["tris"]) for p in pieces) + sum(len(j["tris"]) for j in joiners)
    if total > MAX_SPLIT_TRIS:
        raise SplitRefused(f"The pieces come to {total} triangles; at most {MAX_SPLIT_TRIS}.")
    joint_kinds = sorted({c["joint"] for c in cut_infos})
    n = len(pieces)
    xs = [c["at_mm"] for c in plan_["cuts"] if c["axis"] == "x"]
    ys = [c["at_mm"] for c in plan_["cuts"] if c["axis"] == "y"]
    if n <= 1:
        note = "Fits the bed in one piece{}.".format(
            " (" + _turn_words(pinfo[0]["rotate_deg"]) + ")" if pinfo and _turn_words(pinfo[0]["rotate_deg"]) else "")
    else:
        where = " / ".join("{:g}".format(x) for x in xs) + " mm" if xs else ""
        if ys:
            where += ("; " if where else "") + "lengthwise at " + " / ".join("{:g}".format(y) for y in ys) + " mm"
        nh = plan_.get("n_holes") or 0
        note = "Cut into {} pieces at {}{}; joints: {}.".format(
            n, where, ", away from the {} hole{}".format(nh, "" if nh == 1 else "s") if nh else "",
            ", ".join({"splice": "joining tabs inside", "pins": "pin holes", "none": "flat, glued"}[k]
                      for k in joint_kinds) or "none")
    sinfo = {"ok": True, "needed": plan_["needed"], "auto": plan_["auto"], "axis_len_mm": plan_["axis_len_mm"],
             "width_mm": plan_["width_mm"], "bed_mm": bed, "usable_mm": plan_["usable_mm"], "joint": req["joint"],
             "cuts": cut_infos, "pieces": pinfo, "joiners": jinfo,
             "pins": {"kind": pin["kind"], "d_mm": pin["d_mm"], "len_mm": pin["len_mm"], "count": total_pins,
                      "hole_d_mm": round(hole_d, 3) if hole_d else None,
                      "depth_mm": round(depth, 2) if depth else None, "printed_file": pin_tris is not None},
             "keep_out": plan_["keep_out"], "seam_relief_mm": relief, "warnings": warnings,
             "notes": notes, "note": note, "mirrored": bool(fr.mirrored), "shrink_xy": fr.s,
             "material": req.get("material") or ""}
    out = {"pieces": pieces, "joiners": joiners, "pin_bodies": pin_tris, "info": sinfo,
           # The solids in the file frame before they are laid on the bed (tests measure these).
           "raw": {"pieces": [p for p, _cx, _cy in raw_pieces], "joiners": [b for b, _c in raw_joiners]}}
    if preview:
        out["preview_mesh"] = _preview_mesh(raw_pieces, raw_joiners, fr, (ox, oy), plan_, nx, ny)
    return out


def _preview_mesh(raw_pieces, raw_joiners, fr, origin, plan_, nx, ny) -> Dict[str, Any]:
    """The pieces in the as-traced frame (where the dialog draws the part), each moved apart
    along its cut axis, faces tagged with their piece (joiners 100 + i)."""
    L = plan_["L"]
    E = max(15.0, 0.03 * L)
    items = []
    for k, (p, cx, cy) in enumerate(raw_pieces):
        items.append((manifold_tris(p), k + 1, cx * E, cy * E))
    for k, (body, c) in enumerate(raw_joiners):
        # Between the two pieces it joins: half the gap they were moved apart.
        n_before = sum(1 for x in plan_["x_cuts"] if x <= c["at_mm"] + 1e-9) if c["axis"] == "x" else 0
        m_before = sum(1 for y in plan_["y_cuts"] if y <= c["at_mm"] + 1e-9) if c["axis"] == "y" else 0
        dx = (n_before - 0.5) * E if c["axis"] == "x" else 0.0
        dy = (m_before - 0.5) * E if c["axis"] == "y" else 0.0
        items.append((manifold_tris(body), 100 + k + 1, dx, dy))
    total = sum(len(t) for t, *_ in items) or 1
    V, F, FP = [], [], []
    base = 0
    ox, oy = origin
    for t, tag, dx, dy in items:
        t = np.asarray(t, float)
        budget = max(12, int(MAX_PREVIEW_TRIS * len(t) / total))
        if len(t) > budget:
            t = t[np.linspace(0, len(t) - 1, budget).astype(int)]
        q = t.reshape(-1, 3)
        x = fr.xr(q[:, 0]) + ox + dx
        y = fr.yr(q[:, 1]) + oy + dy
        z = fr.zr(q[:, 2])
        key = np.round(np.c_[x, y, z] * 100).astype(np.int64)
        uniq, inv = np.unique(key, axis=0, return_inverse=True)
        f = inv.reshape(-1, 3) + base
        if fr.mirrored:
            f = f[:, ::-1]                  # a reflection: keep the faces wound outward
        V.append(uniq / 100.0)
        F.append(f)
        FP += [tag] * len(f)
        base += len(uniq)
    v = np.vstack(V) if V else np.zeros((0, 3))
    f = np.vstack(F) if F else np.zeros((0, 3), int)
    return {"v": v.round(2).tolist(), "f": f.astype(int).tolist(), "fp": FP, "explode_mm": round(E, 1),
            "frame": "as-traced"}


# ---------------------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------------------
_STL_DTYPE = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("attr", "<u2")])


def stl_bytes(tris, header: str = "CamScan") -> bytes:
    """Binary STL in one numpy write (50 bytes a triangle): 12 pieces of 50k triangles in well
    under a second, where a per-triangle struct.pack took several."""
    t = np.asarray(tris, np.float32).reshape(-1, 3, 3)
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, ln, out=np.zeros_like(n), where=ln > 0)
    rec = np.zeros(len(t), dtype=_STL_DTYPE)
    rec["n"] = n
    rec["v"] = t
    head = header.encode("ascii", "replace")[:80].ljust(80, b"\0")
    return head + np.uint32(len(t)).tobytes() + rec.tobytes()


def _glue(material: str) -> str:
    m = (material or "").upper()
    if "ABS" in m or "ASA" in m:
        return ("ABS/ASA: solvent-weld with acetone or ABS slurry (ABS scraps dissolved in acetone), "
                "or two-part epoxy.")
    if "PETG" in m or "PET" in m:
        return "PETG: two-part epoxy or CA (superglue). No solvent: it does not weld PETG."
    if "PLA" in m:
        return "PLA: CA (superglue) or two-part epoxy."
    return ("ABS/ASA: acetone or ABS slurry, or epoxy. PETG: epoxy or CA, no solvent. PLA: CA or epoxy.")


def _mm(x) -> str:
    """A length in ASSEMBLY.txt: to 0.1 mm, no trailing zeros (it read 53.553 mm)."""
    try:
        return ("%.1f" % float(x)).rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return "?"


def assembly_text(split_info, part_info) -> str:
    """ASSEMBLY.txt: which file is which, which faces meet, what goes in each joint, and the
    glue-up. Plain ASCII with CRLF, so Notepad on the PC shows it as written. Sizes to 0.1 mm
    and the joint words the dialog uses ("joining tab")."""
    si, pi = split_info, part_info or {}
    L = []
    size = pi.get("size_mm") or []
    kind = {"shell": "hollow cover", "solid": "solid part", "cavity": "part with a cavity"}.get(pi.get("kind"), "part")
    L.append("CamScan - how to put the pieces together")
    L.append("")
    if len(size) == 3:
        L.append("Part: {} x {} x {} mm ({}).".format(_mm(size[0]), _mm(size[1]), _mm(size[2]), kind))
    sh = pi.get("shrink")
    if isinstance(sh, dict) and (sh.get("xy_pct") or sh.get("z_pct")):
        L.append("Scaled {:+.2f}% across and {:+.2f}% in height for shrink; the sizes below are as "
                 "printed.".format(sh.get("xy_pct") or 0, sh.get("z_pct") or 0))
    b = si.get("bed_mm") or [0, 0, 0]
    L.append("Bed {} x {} x {} mm, keeping {} mm clear at each edge.".format(
        _mm(b[0]), _mm(b[1]), _mm(b[2]), _mm((b[0] - (si.get("usable_mm") or [b[0]])[0]) / 2.0)))
    mir = bool(si.get("mirrored"))
    L.append("Mirrored twin: yes." if mir else "Mirrored twin: no.")
    L.append("")
    L.append("PIECES from the LEFT end of the Top view (mirrored twin: from the right):")
    for p in si.get("pieces") or []:
        turn = _turn_words(p.get("rotate_deg") or 0)
        rng = "{} to {} mm".format(_mm(p.get("from_mm") or 0), _mm(p.get("to_mm") if p.get("to_mm") is not None
                                                                   else si.get("axis_len_mm") or 0))
        if p.get("y_from_mm") is not None:
            rng += ", across {} to {} mm".format(_mm(p["y_from_mm"]), _mm(p["y_to_mm"]))
        sz = p.get("size_mm") or [0, 0, 0]
        L.append("  {}.stl  {}  printed {:.0f} x {:.0f} x {:.0f} mm{}{}".format(
            p["name"], rng, sz[0], sz[1], sz[2], ("  " + turn + " on the bed") if turn else "",
            "" if p.get("fits_bed", True) else "  (TOO BIG FOR THE BED)"))
    cut_by_i = {c.get("i"): c for c in si.get("cuts") or []}
    for j in si.get("joiners") or []:
        c = cut_by_i.get(j["cut"]) or {}
        jp = j.get("pieces") or []
        L.append("  {}.stl  joining tab for {}{}".format(
            j["name"], (c.get("label") or "joint {}".format(j["cut"])).lower(),
            " (pieces {})".format(" and ".join(str(i) for i in jp)) if jp else ""))
    pins = si.get("pins") or {}
    if pins.get("printed_file"):
        L.append("  pins.stl  {} printed pins".format(pins.get("count")))
    L.append("")
    pieces = si.get("pieces") or []
    by_i = {p.get("i"): p for p in pieces}
    tabs_of: Dict[Any, List[Tuple[int, dict]]] = {}
    for k, j in enumerate(si.get("joiners") or [], 1):
        tabs_of.setdefault(j["cut"], []).append((k, j))
    ys = sorted({p["y_from_mm"] for p in pieces if p.get("y_from_mm") is not None})

    def _where(c, j):
        """Which stretch of a cut one of its several tabs sits in, from its pieces' places."""
        jp = [by_i[i] for i in (j.get("pieces") or []) if i in by_i]
        if c.get("axis") == "x" and len(ys) > 1 and jp and jp[0].get("y_from_mm") is not None:
            y0 = jp[0]["y_from_mm"]
            if len(ys) == 2:
                return ", lower half" if y0 == ys[0] else ", upper half"
            return ", strip {} of {} from the bottom edge".format(ys.index(y0) + 1, len(ys)) if y0 in ys else ""
        return ""
    for c in si.get("cuts") or []:
        name = c.get("label") or "Joint {}".format(c["i"])
        before = after = []
        if c["axis"] == "x":
            before = [p for p in pieces if p.get("to_mm") is not None and abs(p["to_mm"] - c["at_mm"]) < 0.06]
            after = [p for p in pieces if abs((p.get("from_mm") or 0) - c["at_mm"]) < 0.06]
            meet = "{}'s right end meets {}'s left end".format(
                " + ".join(p["name"] for p in before) or "the piece before",
                " + ".join(p["name"] for p in after) or "the next piece")
            L.append("{} at {} mm from the left end: {}.".format(name, _mm(c["at_mm"]), meet))
        else:
            L.append("{}, {} mm from the Top view's bottom edge.".format(name, _mm(c["at_mm"])))
        if c.get("joint") == "splice":
            sp = c.get("splice") or {}
            tabs = tabs_of.get(c["i"]) or []
            if not tabs:
                L.append("  No joining tab was made for this cut: glue it flat.")
            for k, j in tabs:
                jp = j.get("pieces") or []
                if len(jp) >= 2:
                    nums = " and ".join(str(i) for i in jp[:2])
                else:
                    near = [p["i"] for p in (before + after)]
                    nums = " and ".join(str(i) for i in near[:2]) if len(near) >= 2 else "either side"
                # A half of a cover split lengthwise has one long wall; a lengthwise tab lies on the deck.
                against = ("the deck and both walls" if c.get("axis") == "x" and len(tabs) == 1 else
                           "the deck and the wall" if c.get("axis") == "x" else "the deck")
                L.append("  Glue tab {} into the slots of pieces {}{}: it slides {} mm into each, against {} "
                         "({} mm thick; the {} mm gap is for glue).".format(
                             k, nums, _where(c, j), _mm((sp.get("len_mm") or 0) / 2.0), against, _mm(sp.get("t_mm") or 0),
                             _mm(sp.get("gap_mm") or 0)))
        elif c.get("joint") == "pins":
            n = len(c.get("pins") or [])
            what = {"filament": "pieces of 1.75 mm filament", "steel": "{} mm steel dowel pins".format(_mm(pins.get("d_mm") or 0)),
                    "printed": "printed pins (pins.stl)"}.get(pins.get("kind"), "pins")
            L.append("  {} hole{} each side ({} mm deep): push in {} mm {}.".format(
                n, "" if n == 1 else "s", _mm(c.get("pin_depth_mm") or 0), _mm(pins.get("len_mm") or 0), what))
            if pins.get("kind") == "steel":
                L.append("  Sideways holes print slightly small: if a dowel won't go in, run a {} mm drill "
                         "through the hole.".format(_mm(pins.get("d_mm") or 0)))
        else:
            L.append("  Flat: no pins or tab, just glue.")
        if c.get("nearest_hole"):
            L.append("  Nearest hole: {}, {} mm from this cut.".format(c["nearest_hole"], _mm(c["nearest_hole_mm"])))
    L.append("")
    L.append("STEPS")
    L.append("1. Dry-fit everything first, without glue.")
    relief = si.get("seam_relief_mm") or 0
    if relief:
        L.append("2. Sand the cut faces flat. The bottom edge of each cut face is trimmed {} mm so the "
                 "first layer's bulge doesn't hold the faces apart; that leaves a small groove on the "
                 "top face, filled at the end.".format(_mm(relief)))
    else:
        L.append("2. Sand the cut faces flat.")
    L.append("3. Glue. " + _glue(si.get("material") or ""))
    L.append("   For a car part outdoors (heat, sun, vibration) use two-part epoxy.")
    L.append("4. Clamp it deck-down on something flat, so the joint sets straight.")
    L.append("5. Fill and sand the seam.")
    for w in (si.get("warnings") or [])[:8]:
        L.append("Note: " + str(w))
    txt = "\r\n".join(L) + "\r\n"
    return txt.encode("ascii", "replace").decode("ascii")


def zip_bytes(result, part_info) -> bytes:
    """part-pieces.zip: piece_NN.stl, tab_NN.stl (joining tabs), pins.stl, ASSEMBLY.txt."""
    si = result["info"]
    mir = " (mirrored)" if si.get("mirrored") else ""
    buf = io.BytesIO()
    n = len(result["pieces"])
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, p in enumerate(result["pieces"], 1):
            z.writestr(p["name"] + ".stl", stl_bytes(p["tris"], "CamScan piece {}/{}{}".format(k, n, mir)))
        nj = len(result["joiners"])
        for k, j in enumerate(result["joiners"], 1):
            z.writestr(j["name"] + ".stl", stl_bytes(j["tris"], "CamScan joining tab {}/{}{}".format(k, nj, mir)))
        if result.get("pin_bodies") is not None:
            z.writestr("pins.stl", stl_bytes(result["pin_bodies"], "CamScan pins"))
        z.writestr("ASSEMBLY.txt", assembly_text(si, part_info).encode("ascii"))
    return buf.getvalue()


def header_summary(si) -> Dict[str, Any]:
    """The split's part of X-CamScan-Info: compact."""
    kinds = sorted({c.get("joint") for c in si.get("cuts") or [] if c.get("joint")})
    return {"n": len(si.get("pieces") or []), "joint": "/".join(kinds) or "none",
            "cuts": [[c.get("axis"), c.get("at_mm")] for c in si.get("cuts") or []],
            "pieces": [[p["size_mm"][0], p["size_mm"][1], p["size_mm"][2], p["rotate_deg"], bool(p["fits_bed"])]
                       for p in si.get("pieces") or []],
            "warnings": [str(w)[:200] for w in (si.get("warnings") or [])[:3]]}


def log_summary(si) -> Optional[Dict[str, Any]]:
    if not isinstance(si, dict):
        return None
    return {"ok": si.get("ok"), "n": len(si.get("pieces") or []) or si.get("pieces_n"),
            "joint": "/".join(sorted({c.get("joint") for c in si.get("cuts") or [] if c.get("joint")})) or None,
            "error": (str(si.get("error"))[:200] if si.get("error") else None)}


# ---------------------------------------------------------------------------------------
# What app.py calls
# ---------------------------------------------------------------------------------------
def _public(p: Dict[str, Any]) -> Dict[str, Any]:
    """A plan's or a refusal's info without the internals."""
    drop = ("L", "W", "s", "usable", "par", "x_cuts", "y_cuts", "origin", "n_holes")
    return {k: v for k, v in p.items() if k not in drop}


def for_preview(preview, info, sreq, tris_fn, fit_profile=None) -> Dict[str, Any]:
    """On a preview: info.split_plan always (the server's own rule, auto), and with Split on
    info.split and preview.split. tris_fn() gives the print triangles (a second build when
    build_part cannot keep them). Returns {"split_plan", "split", "preview"}."""
    out: Dict[str, Any] = {"split_plan": None, "split": None, "preview": None}
    fp = footprint_from_preview(preview)
    try:
        auto_plan = plan(fp, info, dict(sreq, auto=True))
        out["split_plan"] = plan_summary(auto_plan)
    except SplitRefused as e:
        auto_plan = None
        out["split_plan"] = {"needed": True, "pieces_n": e.info.get("pieces_n"), "ok": False, "error": str(e)}
        # Where the automatic plan gave up, the dialog still offers cuts to move by hand.
        for k in ("try_cuts", "blocked"):
            if k in e.info:
                out["split_plan"][k] = e.info[k]
    if not sreq["enabled"]:
        return out
    try:
        p = auto_plan if (sreq["auto"] and auto_plan is not None) else plan(fp, info, sreq)
        res = apply(tris_fn(), info, sreq, p, fit_profile, preview=True)
    except SplitRefused as e:
        out["split"] = dict(_public(e.info), ok=False, error=str(e))
        return out
    out["split"] = res["info"]
    mesh = res["preview_mesh"]
    out["preview"] = {"mesh": {"v": mesh["v"], "f": mesh["f"], "fp": mesh["fp"]},
                      "explode_mm": mesh["explode_mm"], "frame": "as-traced"}
    return out


def for_zip(tris, info, sreq, fit_profile=None) -> Tuple[bytes, Dict[str, Any]]:
    """The download: plan from the file itself, cut, zip. Raises SplitRefused."""
    man = _manifold(tris)
    p = plan(footprint_from_tris(man, info), info, sreq)
    res = apply(man, info, sreq, p, fit_profile)
    data = zip_bytes(res, info)
    if len(data) > MAX_ZIP_BYTES:
        raise SplitRefused("The pieces come to {:.0f} MB; at most {:.0f} MB.".format(
            len(data) / 1e6, MAX_ZIP_BYTES / 1e6), dict(res["info"], ok=False))
    return data, res["info"]
