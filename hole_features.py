"""Typed holes: the specs the dialog sends, and the solids that cut them.

WHY THIS EXISTS
---------------
A traced hole is cut as the traced ring, straight through. That is right for a dish rack's
slots, and wrong for nearly every hole a custom car part is bolted on with: those have to
take a given screw, insert, nut or push-pin clip, often from one face only, and they have to
line up with mounting points on a part the shop never sees (the truck's steel step). So a
hole can carry a spec (holes_table.py gives the sizes):

    { type: plain|clearance|countersink|counterbore|insert|nut|pilot|trim|pin,
      size, d_mm, depth_mm, from: near|far, slot: {dir: u|v, travel_mm}, boss,
      fit: slip|snug|press (pin only) }

A pin hole takes a pin, shaft or peg of d_mm: it is cut d_mm + the printer profile's slip /
snug / press fit, the extra diameter over the peg measured on the fit coupon. Those offsets were
measured on this printer already, so the hole compensation is not added on top.

and a view can carry pins: typed centre-to-centre distances that move the traced centres by
least squares, so the pattern matches the calipers, not the photo.

Everything here is in a view's own (u, v) plane, with the hole's axis along the view's
normal. A cutter is built in a LOCAL frame — z = 0 on the face the hole starts from, +z into
the material — and mapped into the part with one affine transform (a reflection when the
hole runs the other way, which manifold3d rewinds).

Round cutters use equal-area polygons with enough sides that the chord error is under
CHORD_MM, so a slice of the part fits back to the nominal diameter.
"""
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

try:
    import manifold3d as mf
except ImportError:  # pragma: no cover - part_builder reports it
    mf = None

import holes_table as HT

HOLE_TYPES = ("plain", "clearance", "countersink", "counterbore", "insert", "nut", "pilot", "trim", "pin")
BOSS_TYPES = ("clearance", "countersink", "counterbore", "insert", "pilot", "nut")
PIN_SOURCES = ("calipers", "tape", "typed")
MAX_PINS = 64
MAX_SIZE_LEN = 16
CHORD_MM = 0.02
MIN_SEG, MAX_SEG = 16, 720
BOSS_MIN_WALL_MM = 1.6
BOSS_MIN_EXTRA_MM = 4.0
PIN_WARN_MM = 0.3
MOVE_WARN_MM = 3.0
D_RANGE = (0.3, 100.0)
DEPTH_RANGE = (0.1, 1000.0)
TRAVEL_MAX_MM = 200.0
PIN_RANGE = (0.1, 10000.0)
HOLE_COMP_RANGE = (-1.0, 2.0)
SHRINK_RANGE = (-2.0, 5.0)
FIT_RANGE = (0.0, 1.5)       # slip / snug / press, as fit_profile.RANGES
BED_CHAMFER_RANGE = (0.0, 1.5)
MARGIN = 1.0                 # cutters overshoot the faces so no face is shared with the part


class SpecError(ValueError):
    """A hole spec, pin or fit profile that is not usable, worded for the user."""


# ---------------------------------------------------------------------------------------
# Validation (shared by app.py, for a 400, and part_builder, for a 422)
# ---------------------------------------------------------------------------------------
def _fnum(value, what: str, lo: float, hi: float, required: bool = False) -> Optional[float]:
    if value is None or value == "":
        if required:
            raise SpecError(f"{what} is missing.")
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise SpecError(f"{what} must be a number.")
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError):
        raise SpecError(f"{what} must be a number.")
    if not math.isfinite(f):
        raise SpecError(f"{what} must be a number.")
    if not (lo <= f <= hi):
        raise SpecError(f"{what} must be between {lo:g} and {hi:g}.")
    return f


def _int(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SpecError(f"{what} must be a hole number.")
    if isinstance(value, float) and not (math.isfinite(value) and value.is_integer()):
        raise SpecError(f"{what} must be a hole number.")
    return int(value)


def normalize_specs(raw, n: int, what: str) -> List[Optional[Dict[str, Any]]]:
    """A view's hole_specs, checked: a list as long as its holes, each None or a spec with
    every field present (None where not given). Raises SpecError."""
    if raw is None or raw == "":
        return [None] * n
    if not isinstance(raw, list):
        raise SpecError(f"The {what} hole sizes must be a list.")
    if len(raw) != n:
        raise SpecError(f"The {what} has {len(raw)} hole sizes for {n} holes.")
    out: List[Optional[Dict[str, Any]]] = []
    for k, s in enumerate(raw):
        if s is None:
            out.append(None)
            continue
        h = f"The {what}'s hole {k + 1}"
        if not isinstance(s, dict):
            raise SpecError(f"{h} has a size that is not readable.")
        t = s.get("type")
        if t not in HOLE_TYPES:
            raise SpecError(f"{h} has an unknown hole type.")
        size = s.get("size")
        if size is None or size == "":
            size = None
        elif not isinstance(size, str) or len(size) > MAX_SIZE_LEN:
            raise SpecError(f"{h} has a size that is not readable.")
        else:
            size = size.strip()
        d_mm = _fnum(s.get("d_mm"), f"{h}'s diameter", *D_RANGE)
        if t == "plain":
            size = None
        elif size is not None and HT.lookup(t, size) is None:
            if t in ("trim", "pin"):
                # A clip or pin size not in the table is its diameter typed as the size ("6.2").
                what_size = "clip size" if t == "trim" else "pin size"
                d_try = _fnum(size.replace("mm", "").strip(), f"{h}'s {what_size}", *D_RANGE)
                d_mm = d_mm if d_mm is not None else d_try
            else:
                raise SpecError(f"{h}: {size} is not one of the {t} sizes.")
        fit = s.get("fit")
        if t == "pin":
            if fit in (None, ""):
                fit = HT.PIN_FIT_DEFAULT
            if fit not in HT.PIN_FITS:
                raise SpecError(f"{h}'s fit must be slip, snug or press.")
        else:
            fit = None                    # only a pin hole has a fit; anything else is ignored
        depth = _fnum(s.get("depth_mm"), f"{h}'s depth", *DEPTH_RANGE)
        frm = s.get("from")
        if frm in (None, ""):
            frm = "near"
        if frm not in ("near", "far"):
            raise SpecError(f"{h} must start from the near or far face.")
        slot = s.get("slot")
        if slot in (None, "", False):
            slot = None
        else:
            if not isinstance(slot, dict) or slot.get("dir") not in ("u", "v"):
                raise SpecError(f"{h}'s slot needs a direction (u or v) and a travel.")
            travel = _fnum(slot.get("travel_mm"), f"{h}'s slot travel", 0.0, TRAVEL_MAX_MM, required=True)
            slot = {"dir": slot["dir"], "travel_mm": travel} if travel > 0 else None
        boss = s.get("boss")
        if boss is not None and not isinstance(boss, bool):
            raise SpecError(f"{h}'s boss must be yes, no or automatic.")
        out.append({"type": t, "size": size, "d_mm": d_mm, "depth_mm": depth, "from": frm,
                    "slot": slot, "boss": boss, "fit": fit})
    return out


def normalize_pins(raw, n: int, what: str) -> List[Dict[str, Any]]:
    """A view's pins, checked: [{a, b, mm, src}] with a != b both holes of the view."""
    if raw is None or raw == "":
        return []
    if not isinstance(raw, list):
        raise SpecError(f"The {what} distances between holes must be a list.")
    if len(raw) > MAX_PINS:
        raise SpecError(f"The {what} has too many typed distances ({len(raw)}; at most {MAX_PINS}).")
    out = []
    for k, p in enumerate(raw):
        h = f"The {what}'s typed distance {k + 1}"
        if not isinstance(p, dict):
            raise SpecError(f"{h} is not readable.")
        a, b = _int(p.get("a"), f"{h}'s first hole"), _int(p.get("b"), f"{h}'s second hole")
        if not (0 <= a < n and 0 <= b < n):
            raise SpecError(f"{h} names a hole the {what} does not have.")
        if a == b:
            raise SpecError(f"{h} runs from a hole to itself.")
        mm = _fnum(p.get("mm"), f"{h}", *PIN_RANGE, required=True)
        src = p.get("src") or "typed"
        if src not in PIN_SOURCES:
            raise SpecError(f"{h} must come from calipers, a tape or be typed.")
        out.append({"a": a, "b": b, "mm": mm, "src": src})
    return out


def default_fits() -> Dict[str, float]:
    """The built-in Default profile's slip / snug / press (fit_profile.DEFAULT_PROFILE): what a
    pin hole gets when the request carries no profile, or one without them."""
    import fit_profile
    return {k: float(fit_profile.DEFAULT_PROFILE[k]) for k in ("slip_mm", "snug_mm", "press_mm")}


def normalize_fit_profile(raw) -> Optional[Dict[str, Any]]:
    """{hole_comp_mm, shrink_xy_pct, shrink_z_pct, slip_mm, snug_mm, press_mm, bed_chamfer_mm},
    or None. Missing hole compensation and shrink are 0; missing slip / snug / press are the
    built-in Default's (a snug fit of 0 would be a press fit); a missing bed chamfer is None (no
    chamfer: the dialog sends the active profile's, which always has one)."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, dict):
        raise SpecError("The fit profile must be an object.")
    dflt = default_fits()
    out = {"hole_comp_mm": _fnum(raw.get("hole_comp_mm"), "The hole compensation", *HOLE_COMP_RANGE) or 0.0,
           "shrink_xy_pct": _fnum(raw.get("shrink_xy_pct"), "The XY shrink", *SHRINK_RANGE) or 0.0,
           "shrink_z_pct": _fnum(raw.get("shrink_z_pct"), "The Z shrink", *SHRINK_RANGE) or 0.0}
    for k, what in (("slip_mm", "The slip fit"), ("snug_mm", "The snug fit"), ("press_mm", "The press fit")):
        v = _fnum(raw.get(k), what, *FIT_RANGE)
        out[k] = dflt[k] if v is None else v
    out["bed_chamfer_mm"] = _fnum(raw.get("bed_chamfer_mm"), "The bed chamfer", *BED_CHAMFER_RANGE)
    return out


# ---------------------------------------------------------------------------------------
# What to cut
# ---------------------------------------------------------------------------------------
def _mm(x: float) -> str:
    return ("%.2f" % x).rstrip("0").rstrip(".")


_KIND_WORDS = {"plain": "hole", "clearance": "clearance", "countersink": "countersunk",
               "counterbore": "counterbored", "insert": "insert", "nut": "nut trap",
               "pilot": "pilot", "trim": "trim clip", "pin": "pin"}


def resolve(spec: Dict[str, Any], d_measured: float, comp: float = 0.0,
            fits: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """Turn a checked spec and the traced hole's diameter into the sizes to cut. A missing size
    for a table type is the size nearest the trace (`suggested`). comp (the fit profile's hole
    compensation) is added to every cut diameter: hole, head and nut — except a pin hole's,
    which is the pin plus fits[slip_mm|snug_mm|press_mm] (the profile's, else the Default's):
    the coupon measured those offsets on this printer, compensation and all."""
    t = spec["type"]
    size = spec.get("size")
    d_mm = spec.get("d_mm")
    f: Dict[str, Any] = {"type": t, "size": size, "d_measured": float(d_measured),
                         "from": spec.get("from") or "near", "slot": spec.get("slot"),
                         "boss": spec.get("boss"), "depth_mm": spec.get("depth_mm"),
                         "suggested": False, "fit": None}
    row = None
    if t == "plain":
        dn = d_mm if d_mm is not None else float(d_measured)
    elif t in ("trim", "pin"):
        row = HT.lookup(t, size) if size else None
        if d_mm is not None:
            dn = d_mm
        elif row is not None:
            dn = row["d"]
        else:
            # The trace is the hole, not the pin; the nearest stock pin is a guess, so it is
            # marked suggested for the dialog to show.
            sug = HT.suggest(d_measured, t)
            if sug is None:
                raise SpecError("No trim clip size fits that hole." if t == "trim" else "No pin size fits that hole.")
            row, size, dn, f["suggested"] = sug["row"], sug["size"], sug["d"], True
    else:
        row = HT.lookup(t, size) if size else None
        if size and row is None:
            raise SpecError(f"{size} is not one of the {t} sizes.")
        if row is None:
            sug = HT.suggest(d_mm if d_mm is not None else d_measured, t)
            if sug is None:
                raise SpecError(f"No {t} size fits that hole.")
            row, f["suggested"] = sug["row"], True
            size = row["size"]
        dn = row["d"]
    f["size"] = size
    f["d_nominal"] = float(dn)
    if t == "pin":
        f["fit"] = spec.get("fit") or HT.PIN_FIT_DEFAULT
        fv = dict(default_fits(), **{k: v for k, v in (fits or {}).items() if v is not None})
        f["fit_mm"] = float(fv[HT.PIN_FIT_FIELD[f["fit"]]])
        f["d_cut"] = float(dn) + f["fit_mm"]
    else:
        f["d_cut"] = float(dn) + comp
    if t == "countersink":
        f["head_d_cut"] = row["head_d"] + comp
        f["angle"] = row["angle"]
    elif t == "counterbore":
        f["head_d_cut"] = row["head_d"] + comp
        f["head_h"] = row["head_h"]
    elif t == "insert":
        if f["depth_mm"] is None:
            f["depth_mm"] = row["depth"]
    elif t == "nut":
        f["af_cut"] = row["af"] + HT.NUT_FIT_MM + comp
        f["nut_h"] = row["h"] + HT.NUT_FIT_MM
    if not f["d_cut"] > 0.2:
        raise SpecError("A hole is too small to cut once the hole compensation is applied.")
    if f.get("head_d_cut") is not None and f["head_d_cut"] <= f["d_cut"]:
        f["head_d_cut"] = f["d_cut"] + 0.1
    words = _KIND_WORDS[t]
    if t == "plain":
        label = f"{_mm(dn)} mm hole"
    elif t == "pin":
        label = f"{_mm(dn)} mm pin, {f['fit']} fit"
    elif t == "trim":
        label = f"{_mm(dn)} mm trim clip"
    else:
        label = f"{size} {words} {_mm(dn)} mm"
    if f["slot"]:
        label += f", slotted {_mm(f['slot']['travel_mm'])} mm"
    if t not in ("insert",) and f["depth_mm"] is not None:
        label += f", {_mm(f['depth_mm'])} mm deep"
    f["label"] = label
    return f


def segments(r: float) -> int:
    """Sides for a circle of radius r so the chord error is under CHORD_MM (a multiple of 4)."""
    if not (r > CHORD_MM):
        return MIN_SEG
    n = math.ceil(math.pi / math.acos(1.0 - CHORD_MM / r))
    n = int(min(MAX_SEG, max(MIN_SEG, n)))
    return n + (-n) % 4


def _equal_area(r: float, n: int) -> float:
    """The circumradius of an n-gon with the area of a circle of radius r."""
    return r * math.sqrt(2.0 * math.pi / (n * math.sin(2.0 * math.pi / n)))


def hole_outline(f: Dict[str, Any]) -> np.ndarray:
    """A resolved hole's cut shape in its view's (u, v) plane, as a ring: an equal-area circle
    of d_cut at (cu, cv), stretched into a slot when it has one. Used where a typed plain or
    pin hole is treated as a traced one (the automatic posts of a Top-only cover)."""
    r = f["d_cut"] / 2.0
    n = segments(r)
    R = _equal_area(r, n)
    a = np.linspace(0.0, 2.0 * math.pi, n, endpoint=False)
    ring = np.stack([R * np.cos(a), R * np.sin(a)], axis=1)
    slot = f.get("slot")
    if slot and slot.get("travel_mm") and mf is not None:
        t = float(slot["travel_mm"]) / 2.0
        d = np.array([t, 0.0]) if slot["dir"] == "u" else np.array([0.0, t])
        hull = mf.CrossSection.batch_hull([mf.CrossSection([(ring - d).tolist()]),
                                           mf.CrossSection([(ring + d).tolist()])])
        polys = hull.to_polygons()
        if polys:
            ring = np.asarray(polys[0], float)
    return ring + [float(f["cu"]), float(f["cv"])]


def ring_measure(ring) -> Tuple[np.ndarray, float]:
    """(area centroid, equal-area diameter) of a closed ring."""
    p = np.asarray(ring, float).reshape(-1, 2)
    x, y = p[:, 0], p[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    cr = x * y2 - x2 * y
    a = cr.sum() / 2.0
    if abs(a) < 1e-12:
        return p.mean(axis=0), 0.0
    c = np.array([((x + x2) * cr).sum() / (6.0 * a), ((y + y2) * cr).sum() / (6.0 * a)])
    return c, 2.0 * math.sqrt(abs(a) / math.pi)


# ---------------------------------------------------------------------------------------
# Pins: typed centre-to-centre distances
# ---------------------------------------------------------------------------------------
PIN_WEIGHT = 1.0e6           # a typed distance counts this much more than a hole's move (mm^2)
PIN_ITER_MAX = 200


def _pin_cost(x, x0, use, col, w, derivs=True):
    """F = |x - x0|^2 + w * sum (|c_a - c_b| - mm)^2, halved, with its gradient and its exact
    Hessian (the curvature of each distance included, so a fit whose typed distances disagree
    still converges fast)."""
    dx0 = x - x0
    f = 0.5 * float(dx0 @ dx0)
    if not derivs:
        for p in use:
            ia, ib = 2 * col[p["a"]], 2 * col[p["b"]]
            g = float(np.hypot(*(x[ia:ia + 2] - x[ib:ib + 2]))) - p["mm"]
            f += 0.5 * w * g * g
        return f, None, None
    n = len(x)
    grad = dx0.copy()
    H = np.eye(n)
    for p in use:
        ia, ib = 2 * col[p["a"]], 2 * col[p["b"]]
        d = x[ia:ia + 2] - x[ib:ib + 2]
        L = float(np.hypot(*d))
        if L < 1e-9:
            d, L = np.array([1.0, 0.0]), 1e-9
        u = d / L
        g = L - p["mm"]
        f += 0.5 * w * g * g
        # d/dd of g is u; d2/dd2 of g is (I - u u^T) / L.
        blk = w * (np.outer(u, u) + g * (np.eye(2) - np.outer(u, u)) / L)
        grad[ia:ia + 2] += w * g * u
        grad[ib:ib + 2] -= w * g * u
        H[ia:ia + 2, ia:ia + 2] += blk
        H[ib:ib + 2, ib:ib + 2] += blk
        H[ia:ia + 2, ib:ib + 2] -= blk
        H[ib:ib + 2, ia:ia + 2] -= blk
    return f, grad, H


def _pin_gaps(x, use, col):
    """(|c_a - c_b| - mm for each pin, the Jacobian of those gaps)."""
    g = np.zeros(len(use))
    J = np.zeros((len(use), len(x)))
    for k, p in enumerate(use):
        ia, ib = 2 * col[p["a"]], 2 * col[p["b"]]
        d = x[ia:ia + 2] - x[ib:ib + 2]
        L = float(np.hypot(*d))
        if L < 1e-9:
            d, L = np.array([1.0, 0.0]), 1e-9
        g[k] = L - p["mm"]
        J[k, ia:ia + 2] = d / L
        J[k, ib:ib + 2] = -d / L
    return g, J


def _polish(x, use, col, tol=0.01):
    """When the typed distances agree (every gap already under tol mm after the penalty fit),
    close the last micron with a few minimum-norm Newton steps on the gaps, each kept only
    when it shrinks the largest gap."""
    g, J = _pin_gaps(x, use, col)
    worst = float(np.max(np.abs(g)))
    if not worst < tol:
        return x
    for _ in range(5):
        if worst < 1e-12:
            break
        xt = x - np.linalg.pinv(J, rcond=1e-10) @ g
        gt, Jt = _pin_gaps(xt, use, col)
        wt = float(np.max(np.abs(gt)))
        if not (np.all(np.isfinite(xt)) and wt < worst):
            break
        x, g, J, worst = xt, gt, Jt, wt
    return x


def adjust_pins(centres: Dict[int, np.ndarray], pins: Sequence[Dict[str, Any]]):
    """Move hole centres as little as possible so every typed distance holds.

    Minimises sum |c_i - c0_i|^2 + PIN_WEIGHT * sum (|c_a - c_b| - mm)^2 by a damped Newton
    method (Levenberg damping, exact Hessian) with a step-acceptance test, so every accepted
    step lowers that cost. When the typed distances agree they hold exactly (_polish); when
    they disagree, the least-squares compromise nearest the trace is kept. The old projection
    (pinv of the constraints linearised at each iterate) was not a descent method: with
    conflicting distances it oscillated and could throw a hole 100+ mm. If it does not settle within PIN_ITER_MAX steps
    the traced centres are kept as they are and every report says so ("kept": True).
    Returns (new centres, [{a, b, mm, src, before_mm, after_mm, kept}])."""
    use = [p for p in pins if p["a"] in centres and p["b"] in centres]
    ids = sorted({i for p in use for i in (p["a"], p["b"])})
    new = {i: np.asarray(c, float).copy() for i, c in centres.items()}
    reps = []
    kept = False
    if use:
        col = {i: k for k, i in enumerate(ids)}
        x0 = np.concatenate([np.asarray(centres[i], float) for i in ids])
        w = PIN_WEIGHT
        x = x0.copy()
        cost, grad, H = _pin_cost(x, x0, use, col, w)
        lam = 1e-6 * w
        eye = np.eye(len(x))
        converged = False
        for _ in range(PIN_ITER_MAX):
            if float(np.max(np.abs(grad))) < 1e-7 * max(1.0, math.sqrt(cost)):
                converged = True
                break
            step = None
            while lam < 1e20:
                try:
                    Lc = np.linalg.cholesky(H + lam * eye)       # fails unless positive definite
                    dx = -np.linalg.solve(Lc.T, np.linalg.solve(Lc, grad))
                except np.linalg.LinAlgError:
                    lam = max(lam * 10.0, 1e-6)
                    continue
                ct = _pin_cost(x + dx, x0, use, col, w, derivs=False)[0]
                if math.isfinite(ct) and ct <= cost:
                    step = (x + dx, dx)
                    break
                lam = max(lam * 4.0, 1e-6)
            if step is None:
                converged = True          # no step lowers the cost: a minimum
                break
            x, dx = step
            lam = max(lam / 5.0, 1e-12)
            c_old = cost
            cost, grad, H = _pin_cost(x, x0, use, col, w)
            if float(np.max(np.abs(dx))) < 1e-10 or c_old - cost <= 1e-15 * max(1.0, c_old):
                converged = True
                break
        if converged:
            x = _polish(x, use, col)
        if converged and np.all(np.isfinite(x)):
            for i in ids:
                new[i] = x[2 * col[i]:2 * col[i] + 2].copy()
        else:
            kept = True
    for p in pins:
        if p["a"] not in centres or p["b"] not in centres:
            continue
        reps.append({"a": p["a"], "b": p["b"], "mm": p["mm"], "src": p.get("src", "typed"),
                     "before_mm": float(np.linalg.norm(centres[p["a"]] - centres[p["b"]])),
                     "after_mm": float(np.linalg.norm(new[p["a"]] - new[p["b"]])), "kept": kept})
    return new, reps


# ---------------------------------------------------------------------------------------
# Solids
# ---------------------------------------------------------------------------------------
def _hex_cs(af: float):
    R = af / math.sqrt(3.0)                       # circumradius; flats parallel to u
    pts = [[R * math.cos(math.radians(60 * k)), R * math.sin(math.radians(60 * k))] for k in range(6)]
    return mf.CrossSection([pts])


def _primitive(piece: Dict[str, Any]):
    z0, z1 = float(piece["z0"]), float(piece["z1"])
    h = z1 - z0
    if piece["shape"] == "circle":
        r = float(piece["r0"])
        n = segments(r)
        m = mf.Manifold.cylinder(h, _equal_area(r, n), -1.0, n)
    elif piece["shape"] == "cone":
        r0, r1 = float(piece["r0"]), float(piece["r1"])
        n = segments(max(r0, r1))
        m = mf.Manifold.cylinder(h, _equal_area(r0, n), _equal_area(r1, n), n)
    else:
        m = mf.Manifold.extrude(_hex_cs(float(piece["af"])), h)
    return m.translate([0.0, 0.0, z0])


def _slotted(m, slot: Optional[Dict[str, Any]]):
    """A convex piece stretched into a slot centred on the hole: the hull of the piece at
    -travel/2 and +travel/2 along the view's u or v."""
    if not slot or not slot.get("travel_mm"):
        return m
    t = float(slot["travel_mm"]) / 2.0
    d = [t, 0.0, 0.0] if slot["dir"] == "u" else [0.0, t, 0.0]
    return mf.Manifold.batch_hull([m.translate([-d[0], -d[1], 0.0]), m.translate(d)])


def _to_world(m, axes: Tuple[int, int, int], cu: float, cv: float, face: float, s: float):
    """Local (x, y, z) -> the part: x along the view's u, y along v, z along its normal from
    `face`, into the material when s is the sign pointing inward."""
    u, v, n = axes
    M = np.zeros((3, 4))
    M[u, 0] = 1.0
    M[u, 3] = cu
    M[v, 1] = 1.0
    M[v, 3] = cv
    M[n, 2] = float(s)
    M[n, 3] = face
    return m.transform(M)


def cut_pieces(f: Dict[str, Any], span: float) -> List[Dict[str, Any]]:
    """The convex pieces of one hole's cutter in its local frame. side 'from' starts at the
    face the hole is drilled from; 'opp' at the opposite face (a nut trap)."""
    r = f["d_cut"] / 2.0
    through = span + 2.0 * MARGIN
    depth = f.get("depth_mm")
    z_end = min(float(depth), through) if depth else through
    pieces = [{"side": "from", "shape": "circle", "r0": r, "z0": -MARGIN, "z1": z_end}]
    t = f["type"]
    if t == "countersink":
        hr = f["head_d_cut"] / 2.0
        tn = math.tan(math.radians(f["angle"] / 2.0))
        h = (hr - r) / tn
        pieces.append({"side": "from", "shape": "cone", "r0": hr + MARGIN * tn, "r1": r,
                       "z0": -MARGIN, "z1": h})
        f["csk_depth_mm"] = h
    elif t == "counterbore":
        pieces.append({"side": "from", "shape": "circle", "r0": f["head_d_cut"] / 2.0,
                       "z0": -MARGIN, "z1": f["head_h"]})
    elif t == "nut":
        pieces.append({"side": "opp", "shape": "hex", "af": f["af_cut"], "z0": -MARGIN,
                       "z1": f["nut_h"]})
    return pieces


def feature_len(f: Dict[str, Any]) -> float:
    """How far into the material the deepest part of the hole's head, insert or trap goes."""
    t = f["type"]
    if t == "countersink":
        hr, r = f["head_d_cut"] / 2.0, f["d_cut"] / 2.0
        return (hr - r) / math.tan(math.radians(f["angle"] / 2.0))
    if t == "counterbore":
        return f["head_h"]
    if t == "nut":
        return f["nut_h"]
    if f.get("depth_mm"):
        return float(f["depth_mm"])
    return 0.0


def cutter(f: Dict[str, Any], axes, cu: float, cv: float, face_from: float, s_from: float,
           face_opp: float, s_opp: float, span: float):
    parts = []
    for p in cut_pieces(f, span):
        face, s = (face_from, s_from) if p["side"] == "from" else (face_opp, s_opp)
        parts.append(_to_world(_slotted(_primitive(p), f.get("slot")), axes, cu, cv, face, s))
    return mf.Manifold.batch_boolean(parts, mf.OpType.Add) if len(parts) > 1 else parts[0]


def boss_od(f: Dict[str, Any], wall: float) -> float:
    big = max(f["d_cut"], f.get("head_d_cut") or 0.0,
              (f["af_cut"] * 2.0 / math.sqrt(3.0)) if f.get("af_cut") else 0.0)
    return max(big + 2.0 * max(wall, BOSS_MIN_WALL_MM), f["d_cut"] + BOSS_MIN_EXTRA_MM)


def boss(f: Dict[str, Any], axes, cu: float, cv: float, wall: float, span: float,
         column: bool, intervals: Sequence[Tuple[float, float]]):
    """The boss round one hole, before it is clipped to the outer solid: a post the whole
    way along the axis (`column`: a screw post in a cover), or a collar thickening each
    stretch of wall the axis crosses until it is deep enough for the hole's head, insert or
    trap (plus BOSS_MIN_WALL_MM) — or two walls, whichever is more."""
    R = boss_od(f, wall) / 2.0
    if column:
        ranges = [(-span - 2 * MARGIN, 2 * span + 2 * MARGIN)]
    else:
        need = max(feature_len(f) + BOSS_MIN_WALL_MM, 2.0 * max(wall, BOSS_MIN_WALL_MM))
        ranges = []
        for a, b in intervals:
            e = max(0.0, need - (b - a))
            ranges.append((a - e, b + e))
    parts = []
    for a, b in ranges:
        if b - a <= 1e-6:
            continue
        p = {"shape": "circle", "r0": R, "z0": a, "z1": b}
        parts.append(_to_world(_slotted(_primitive(p), f.get("slot")), axes, cu, cv, 0.0, 1.0))
    if not parts:
        return None
    return mf.Manifold.batch_boolean(parts, mf.OpType.Add) if len(parts) > 1 else parts[0]


def axis_intervals(solid, axes, cu: float, cv: float, span: float, r: float = 0.05):
    """The stretches of material along a hole's axis, as sorted (lo, hi) along the normal."""
    u, v, n = axes
    col = mf.Manifold.cube([2 * r, 2 * r, span + 4 * MARGIN]).translate([-r, -r, -2 * MARGIN])
    hit = solid ^ _to_world(col, axes, cu, cv, 0.0, 1.0)
    if hit.is_empty():
        return []
    iv = []
    for piece in hit.decompose():
        bb = piece.bounding_box()
        iv.append((float(bb[n]), float(bb[3 + n])))
    iv.sort()
    merged: List[List[float]] = []
    for a, b in iv:
        if merged and a <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]
