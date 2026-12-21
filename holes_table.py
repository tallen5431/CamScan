"""Hole sizes for typed holes: what to cut for a given screw, insert, nut or clip.

WHY THIS EXISTS
---------------
A traced hole is only as good as the photo: 0.3-1 mm off, and printed 0.1-0.3 mm small on top
of that. A hole that has to take an M4 screw, a heat-set insert or a trim clip should be cut
to the size that part needs, not to whatever the trace happened to read. This module is that
table, plus a helper that names the nearest size to a measured hole so the dialog can suggest
one ("M4 clearance, 0.2 mm over the trace").

All sizes are millimetres. Imperial sizes are converted from inches. The numbers are the
usual published ones; a shop with its own fasteners can override any row by putting a JSON
file at data/holes_table.json (or the path in CAMSCAN_HOLES_TABLE) with the same shape as
TYPES below, e.g. {"insert": [{"size": "M3", "d": 4.2, "depth": 6}]}. Rows in that file
replace the built-in row of the same size, or add a new size; a file that cannot be read is
ignored and the built-in table is used.

  clearance   ISO 273 medium (normal) fit; imperial ASME B18.2.8 normal fit
  countersink metric 90 deg heads (ISO 10642; M2/M2.5 from ISO 7046), imperial 82 deg heads
              (ASME B18.6.3 flat head, max head diameter); `d` is the clearance hole
  counterbore socket-head cap screws (ISO 4762 / ASME B18.3) head diameter and height, each
              plus COUNTERBORE_EXTRA_MM so the head drops in and sits just below the face
  insert      heat-set threaded inserts (common short brass inserts): hole d and depth
  nut         hex nuts (ISO 4032; imperial ASME B18.2.2) across flats and height; `d` is the
              clearance hole. The trap is cut NUT_FIT_MM over both.
  pilot       self-tapping (thread-forming) screws into plastic
  trim        push-pin trim rivets and clips, by the hole they snap into
  pin         a hole for a pin, shaft or peg: `d` is the PIN's diameter (dowel pins, drill
              rod, common shafts). The hole is cut d + the printer profile's slip / snug /
              press fit (PIN_FITS), measured on the fit coupon, so these rows are the pins
              themselves, not holes.
"""
import copy
import json
import math
import os
from typing import Any, Dict, List, Optional

IN = 25.4
COUNTERBORE_EXTRA_MM = 0.5
NUT_FIT_MM = 0.2
COUNTERSINK_METRIC_DEG = 90.0
COUNTERSINK_IMPERIAL_DEG = 82.0


def _i(x: float) -> float:
    return round(x * IN, 2)


_METRIC_CLEAR = {"M2": 2.4, "M2.5": 2.9, "M3": 3.4, "M4": 4.5, "M5": 5.5, "M6": 6.6,
                 "M8": 9.0, "M10": 11.0, "M12": 13.5}
_IMP_CLEAR = {"#4": _i(0.1285), "#6": _i(0.1495), "#8": _i(0.1770), "#10": _i(0.2010),
              '1/4"': _i(0.2660), '5/16"': _i(0.3320), '3/8"': _i(0.3970)}
_CLEAR = dict(_METRIC_CLEAR, **_IMP_CLEAR)

_TYPES_DEFAULT: Dict[str, List[Dict[str, Any]]] = {
    "clearance": [{"size": s, "d": d} for s, d in _CLEAR.items()],
    "countersink": (
        [{"size": s, "d": _METRIC_CLEAR[s], "head_d": h, "angle": COUNTERSINK_METRIC_DEG}
         for s, h in (("M2", 3.8), ("M2.5", 4.7), ("M3", 6.72), ("M4", 8.96), ("M5", 11.2),
                      ("M6", 13.44), ("M8", 17.92), ("M10", 22.4), ("M12", 26.88))]
        + [{"size": s, "d": _IMP_CLEAR[s], "head_d": _i(h), "angle": COUNTERSINK_IMPERIAL_DEG}
           for s, h in (("#4", 0.255), ("#6", 0.307), ("#8", 0.359), ("#10", 0.411),
                        ('1/4"', 0.531), ('5/16"', 0.656), ('3/8"', 0.781))]),
    "counterbore": (
        [{"size": s, "d": _METRIC_CLEAR[s], "head_d": round(dk + COUNTERBORE_EXTRA_MM, 2),
          "head_h": round(k + COUNTERBORE_EXTRA_MM, 2)}
         for s, dk, k in (("M2", 3.8, 2.0), ("M2.5", 4.5, 2.5), ("M3", 5.5, 3.0), ("M4", 7.0, 4.0),
                          ("M5", 8.5, 5.0), ("M6", 10.0, 6.0), ("M8", 13.0, 8.0),
                          ("M10", 16.0, 10.0), ("M12", 18.0, 12.0))]
        + [{"size": s, "d": _IMP_CLEAR[s], "head_d": round(_i(dk) + COUNTERBORE_EXTRA_MM, 2),
            "head_h": round(_i(k) + COUNTERBORE_EXTRA_MM, 2)}
           for s, dk, k in (("#4", 0.183, 0.112), ("#6", 0.226, 0.138), ("#8", 0.270, 0.164),
                            ("#10", 0.312, 0.190), ('1/4"', 0.375, 0.250),
                            ('5/16"', 0.469, 0.312), ('3/8"', 0.562, 0.375))]),
    "insert": [{"size": s, "d": d, "depth": dep}
               for s, d, dep in (("M2", 3.2, 4.5), ("M2.5", 3.6, 5.0), ("M3", 4.0, 6.0),
                                 ("M4", 5.6, 8.5), ("M5", 6.4, 10.0))],
    "nut": (
        [{"size": s, "d": _METRIC_CLEAR[s], "af": af, "h": h}
         for s, af, h in (("M2", 4.0, 1.6), ("M2.5", 5.0, 2.0), ("M3", 5.5, 2.4), ("M4", 7.0, 3.2),
                          ("M5", 8.0, 4.7), ("M6", 10.0, 5.2), ("M8", 13.0, 6.8),
                          ("M10", 16.0, 8.4), ("M12", 18.0, 10.8))]
        + [{"size": s, "d": _IMP_CLEAR[s], "af": _i(af), "h": _i(h)}
           for s, af, h in (("#4", 1 / 4, 3 / 32), ("#6", 5 / 16, 7 / 64), ("#8", 11 / 32, 1 / 8),
                            ("#10", 3 / 8, 1 / 8), ('1/4"', 7 / 16, 7 / 32),
                            ('5/16"', 1 / 2, 17 / 64), ('3/8"', 9 / 16, 21 / 64))]),
    "pilot": [{"size": s, "d": d}
              for s, d in (("M2.5", 2.1), ("M3", 2.5), ("M3.5", 2.9), ("M4", 3.3), ("M5", 4.2),
                           ("#4", 2.3), ("#6", 2.8), ("#8", 3.3), ("#10", 3.9))],
    "trim": [{"size": s, "d": d}
             for s, d in (("6.0", 6.0), ("6.3", 6.3), ("6.5", 6.5), ("7", 7.0), ("8", 8.0),
                          ("9", 9.0), ("10", 10.0))],
    # Metric dowel pins (ISO 2338/8734) and the imperial ones and drill rod a US shop stocks.
    "pin": ([{"size": s, "d": d} for s, d in (("2", 2.0), ("2.5", 2.5), ("3", 3.0), ("4", 4.0),
                                              ("5", 5.0), ("6", 6.0), ("8", 8.0), ("10", 10.0),
                                              ("12", 12.0), ("16", 16.0), ("20", 20.0))]
            + [{"size": s, "d": _i(x)} for s, x in (('1/8"', 1 / 8), ('3/16"', 3 / 16), ('1/4"', 1 / 4),
                                                     ('5/16"', 5 / 16), ('3/8"', 3 / 8), ('1/2"', 1 / 2))]),
}

# Pin holes: how the pin should go in, and the fit-profile field that holds the extra diameter
# the hole needs over the pin for that (measured with the coupon's printed peg: the offset of
# the hole it slides / pushes / presses into). The default is the one a locating pin wants.
PIN_FITS = ("slip", "snug", "press")
PIN_FIT_DEFAULT = "snug"
PIN_FIT_FIELD = {"slip": "slip_mm", "snug": "snug_mm", "press": "press_mm"}
PIN_FIT_WORDS = {"slip": "slides in freely (it can turn and come out)",
                 "snug": "pushes in by hand and stays put",
                 "press": "has to be pressed or tapped in, and holds tight"}
PIN_RULE = ("A pin hole is cut to the pin's diameter plus the printer profile's slip, snug or "
            "press fit (measured on the fit coupon, so hole compensation is not added on top). "
            "Type the diameter of the pin, shaft or peg that goes in, not of the hole.")

# The numeric fields each type's rows carry, besides size.
FIELDS = {"clearance": ("d",), "countersink": ("d", "head_d", "angle"),
          "counterbore": ("d", "head_d", "head_h"), "insert": ("d", "depth"),
          "nut": ("d", "af", "h"), "pilot": ("d",), "trim": ("d",), "pin": ("d",)}
TABLE_TYPES = tuple(FIELDS)

SUGGEST_RULE = ("The suggested size is the one whose hole is closest to the measured hole "
                "(for countersinks and counterbores the head counts too, since a photo of "
                "the face shows the head). The difference is shown so you can tell a real "
                "match from a guess: within about 0.5 mm is a good match.")

_cache: Dict[str, Any] = {"key": None, "types": None}


def _override_path() -> str:
    env = os.environ.get("CAMSCAN_HOLES_TABLE")
    if env:
        return env
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "holes_table.json")


def _clean_row(kind: str, row: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(row, dict):
        return None
    size = row.get("size")
    if not isinstance(size, str) or not (0 < len(size.strip()) <= 16):
        return None
    out: Dict[str, Any] = {"size": size.strip()}
    for f in FIELDS[kind]:
        try:
            v = float(row.get(f))
        except (TypeError, ValueError):
            return None
        if not (math.isfinite(v) and 0 < v <= (179.0 if f == "angle" else 200.0)):
            return None
        out[f] = v
    return out


def table() -> Dict[str, List[Dict[str, Any]]]:
    """Every type's rows (a copy), with data/holes_table.json merged over the defaults."""
    path = _override_path()
    try:
        st = os.stat(path)
        key = (path, st.st_mtime, st.st_size)
    except OSError:
        key = (path, None, None)
    if _cache["key"] != key:
        types = copy.deepcopy(_TYPES_DEFAULT)
        if key[1] is not None:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    extra = json.load(f)
            except (OSError, ValueError):
                extra = None
            if isinstance(extra, dict):
                for kind, rows in extra.items():
                    if kind not in FIELDS or not isinstance(rows, list):
                        continue
                    for row in rows[:200]:
                        r = _clean_row(kind, row)
                        if r is None:
                            continue
                        lst = types[kind]
                        at = next((i for i, x in enumerate(lst) if x["size"] == r["size"]), None)
                        if at is None:
                            lst.append(r)
                        else:
                            lst[at] = r
        _cache.update(key=key, types=types)
    return copy.deepcopy(_cache["types"])


def lookup(kind: str, size: Optional[str]) -> Optional[Dict[str, Any]]:
    """The row for that type and size, or None."""
    if kind not in FIELDS or not isinstance(size, str):
        return None
    s = size.strip()
    for row in table()[kind]:
        if row["size"] == s:
            return row
    return None


def sizes(kind: str) -> List[str]:
    return [r["size"] for r in table().get(kind, [])]


# A screw hole read off a photo is good to a few tenths of a mm, so the nearest size can land on
# an imperial screw nobody uses here: a traced 8.41 mm hole picked 5/16" over M8. Screw sizes
# go to the nearest metric one unless an imperial size is clearly (1 mm) closer: an 8.4 mm hole
# is ISO 273 fine clearance for M8, 0.6 mm under its medium 9.0 mm. Pins are
# measured with calipers and imperial dowels are stocked, so they keep the plain nearest.
METRIC_PREFER_MM = 1.0
_SCREW_KINDS = ("clearance", "countersink", "counterbore")


def suggest(d_measured: float, kind: str, units: str = "mm") -> Optional[Dict[str, Any]]:
    """The table size nearest a measured diameter: {size, d, diff_mm, match, row}, where
    `match` says which diameter matched ('hole' or 'head') and diff_mm = measured - that
    diameter (positive: the trace reads bigger). None for an unknown type or bad number.
    For screw holes a metric size wins unless an imperial one is METRIC_PREFER_MM closer
    (the other way round when `units` is 'in')."""
    try:
        m = float(d_measured)
    except (TypeError, ValueError):
        return None
    if kind not in FIELDS or not (math.isfinite(m) and m > 0):
        return None
    def nearest(rows):
        best, best_err = None, None
        for row in rows:
            cands = [("hole", row["d"])]
            if kind in ("countersink", "counterbore"):
                cands.append(("head", row["head_d"]))
            for what, d in cands:
                diff = m - d
                # Ties (M4 and #8 are both 4.5 mm) go to the size listed first: metric.
                if best is None or abs(diff) < best_err - 1e-9:
                    best_err = abs(diff)
                    best = {"size": row["size"], "d": row["d"], "diff_mm": round(diff, 3),
                            "match": what, "row": dict(row)}
        return best

    rows = table()[kind]
    best = nearest(rows)
    if best is None or kind not in _SCREW_KINDS:
        return best
    inch = str(units or "").lower() in ("in", "inch")
    mine = nearest([r for r in rows if str(r["size"]).startswith("M") != inch])
    if mine is not None and abs(mine["diff_mm"]) <= abs(best["diff_mm"]) + METRIC_PREFER_MM:
        return mine
    return best


def api_table() -> Dict[str, Any]:
    """The body of GET /api/holes/table: {ok, types, suggest, fits}. fits.pin says how a pin
    hole is sized: {fits: [slip, snug, press], default, field: {fit: profile field},
    words: {fit: what it means}, rule}."""
    return {"ok": True, "types": table(), "suggest": SUGGEST_RULE,
            "fits": {"pin": {"fits": list(PIN_FITS), "default": PIN_FIT_DEFAULT,
                             "field": dict(PIN_FIT_FIELD), "words": dict(PIN_FIT_WORDS),
                             "rule": PIN_RULE}}}
