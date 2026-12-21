"""Fit checks: the hole pattern of one view, to try against the mating part before the part.

WHY THIS EXISTS
---------------
The hardest fit on a custom car part is a hole pattern on a part the shop never sees (the
customer's steel step). On the last job a whole test part went to the customer just to check
that the holes lined up. A sheet of paper or a 2 mm plate does the same job for a fraction of
the time and postage:

    pdf(pattern, paper, mirror, ...)   a 1:1 PDF, written by hand (no extra package): the
                                       outline, every hole as a circle at its cut size with a
                                       centre cross, its number and size, a 100 mm and a 1-inch
                                       check bar on every page. Bigger than the paper, it is
                                       tiled with 10 mm overlap, registration marks, page
                                       labels (A1, A2, B1 ...) and a small page map.
    svg(pattern, mirror, ...)          the same drawing on one sheet, in millimetres.
    plate(pattern, plate_mm, mirror, numbers)
                                       an STL hole plate: a ring round each hole (8 mm over
                                       the hole) joined by 6 mm bars along a minimum spanning
                                       tree, with an arrow tab on hole 1 pointing along +u
                                       (its one barb on its left, so the arrow reads wrong way
                                       round when the plate is face down), and each hole's
                                       number raised on a tab beside its ring. Mirrored like
                                       the PDF: the unmirrored plate, numbers up, is the face
                                       the photo saw; mirror=True is the plate for the back
                                       face.

pattern_for_view(info, view) picks the holes out of part_builder's feature report
(info.features, info.feature_outlines: build_part(..., features=True)). Coordinates are the
view's (u, v) in mm, u to the right and v up, the same frame as the preview outline. For a
mirrored twin (info.mirrored) the Top and Side holes are flipped to where the download has
them (u -> info.mirror_u_mm - u); pattern["twin"] says so.
`mirror` flips u, for holding the sheet against the back face; text stays readable. A view the
user flipped once (info.view_mirror) was photographed from the other face, so its drawing is
flipped once more: the unmirrored sheet is always the face the photo saw.
"""
import datetime
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

PT = 72.0 / 25.4                    # PDF points per mm
PAPERS = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}
MARGIN = 10.0                       # unprintable edge kept clear
HEAD = 20.0                         # title band at the top of the page
FOOT = 24.0                         # check bars and page map at the bottom
OVERLAP = 10.0                      # tiles share this much
PAD = 6.0                           # room round the drawing for labels
RING_MM = 4.0                       # plate ring: OD = d_cut + 2 * RING_MM
BAR_W = 6.0                         # plate bars
PLATE_RANGE = (1.2, 5.0)
MAX_PAGES = 60                      # a PDF that needs more sheets than this is refused
ROUND_TOL = 1.08                    # a traced hole this far out of round is drawn as traced
_K = 0.5522847498                   # Bezier circle constant


class FitCheckError(ValueError):
    """The fit check cannot be made: a 422 with this message."""


# ---------------------------------------------------------------------------------------
# The pattern
# ---------------------------------------------------------------------------------------
def pattern_for_view(info: Dict[str, Any], view: str) -> Dict[str, Any]:
    """{view, holes: [{n, u, v, d, label, size_text, slot, ring, src, i, type, size}],
    outline, pattern_outline, skipped, photo_mirror, twin} for one view, from build_part's
    feature report. Raises FitCheckError when the view has no holes."""
    feats = [f for f in (info.get("features") or []) if f.get("role") == view]
    # A mirrored twin: the download has its Top/Side holes at M - u (the End's u is Y).
    flip_m = None
    if info.get("mirrored") and view in ("top", "side"):
        try:
            flip_m = float(info.get("mirror_u_mm"))
        except (TypeError, ValueError):
            flip_m = None
        if flip_m is not None and not math.isfinite(flip_m):
            flip_m = None

    def fu(p):
        if p is None or flip_m is None:
            return p
        p = np.asarray(p, float).reshape(-1, 2).copy()
        p[:, 0] = flip_m - p[:, 0]
        return p
    skipped = sum(1 for f in feats if f.get("cut") is False)
    holes = []
    for f in feats:
        if f.get("cut") is False:
            continue
        try:
            u, v, d = float(f["u"]), float(f["v"]), float(f.get("d_cut") or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(u) and math.isfinite(v) and d > 0 and math.isfinite(d)):
            continue
        if flip_m is not None:
            u = flip_m - u
        ring = None
        if f.get("type") is None and isinstance(f.get("ring"), list) and len(f["ring"]) >= 3:
            r = fu(np.asarray(f["ring"], float).reshape(-1, 2))
            if np.isfinite(r).all() and np.hypot(r[:, 0] - u, r[:, 1] - v).max() > ROUND_TOL * d / 2.0:
                ring = r
        slot = f.get("slot") if isinstance(f.get("slot"), dict) else None
        if slot and not (slot.get("dir") in ("u", "v") and float(slot.get("travel_mm") or 0) > 0):
            slot = None
        label = str(f.get("label") or "hole")
        if f.get("type") is None:
            text = "traced {} mm".format(_mm(d))
        elif f.get("d_nominal") is not None and abs(float(f["d_nominal"]) - d) > 0.005:
            text = "{} (cut {})".format(label, _mm(d))
        else:
            text = label
        # A hole-pattern hole keeps the P number the Build dialog shows it by (P1, P2…): the
        # sheet printed them as 5-9 after the view's own holes, which matched nothing on screen.
        src_i = f.get("i")
        n = ("P{}".format(int(src_i) + 1) if f.get("src") == "pattern" and isinstance(src_i, int) and src_i >= 0
             else len([h for h in holes if h.get("src") != "pattern"]) + 1)
        holes.append({"n": n, "u": u, "v": v, "d": d, "label": label, "size_text": text,
                      "slot": slot, "ring": ring, "src": f.get("src"), "i": f.get("i"),
                      "type": f.get("type"), "size": f.get("size")})
    name = view.capitalize()
    if not holes:
        if skipped:
            raise FitCheckError(f"The {name} view's holes are all outside the part, so there is nothing to check.")
        raise FitCheckError(f"The {name} view has no holes to check. Trace the holes, or place a "
                            "hole pattern on it, first.")
    outs = info.get("feature_outlines") or {}
    outline = outs.get(view)
    pat = outs.get("pattern") if any(h["src"] == "pattern" for h in holes) else None
    return {"view": view, "holes": holes, "skipped": skipped,
            "outline": fu(np.asarray(outline, float).reshape(-1, 2)) if outline else None,
            "pattern_outline": fu(np.asarray(pat, float).reshape(-1, 2)) if pat else None,
            "photo_mirror": bool((info.get("view_mirror") or {}).get(view)),
            "twin": flip_m is not None}


def _side_text(pat: Dict[str, Any], mirror: bool) -> str:
    """Which face the sheet shows, in words."""
    side = ("Mirrored: hold it against the back face." if mirror
            else "Shown the way the camera saw it (top face up).")
    if pat.get("twin"):
        side = "The mirrored part. " + side
    return side


def _check_pages(pat: Dict[str, Any], paper: str, mirror: bool = False) -> Dict[str, Any]:
    """The tile plan, or FitCheckError when the drawing needs more than MAX_PAGES sheets."""
    dr = _drawing(pat, mirror != bool(pat.get("photo_mirror")))
    w, h = float(dr["hi"][0] - dr["lo"][0]), float(dr["hi"][1] - dr["lo"][1])
    plan = tile_plan(w, h, paper)
    n = plan["cols"] * plan["rows"]
    if n > MAX_PAGES:
        raise FitCheckError("Too big to print on paper ({} pages, at most {}). Use the SVG, or the hole "
                            "plate.".format(n, MAX_PAGES))
    return plan


def _mm(x: float) -> str:
    return ("%.2f" % x).rstrip("0").rstrip(".")


def _ascii(s: str, n: int = 90) -> str:
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in str(s or ""))[:n]


def _slot_len(h) -> Tuple[float, float]:
    """(extent along u, extent along v) of a hole's shape."""
    d = h["d"]
    s = h.get("slot")
    if not s:
        return d, d
    t = float(s["travel_mm"])
    return (d + t, d) if s["dir"] == "u" else (d, d + t)


def _drawing(pat: Dict[str, Any], mirror: bool) -> Dict[str, Any]:
    """Everything in drawing coordinates (mm, x right, y up), mirrored when asked, and the
    bounding box with room for labels."""
    sx = -1.0 if mirror else 1.0
    holes = []
    for h in pat["holes"]:
        hh = dict(h, x=sx * h["u"], y=h["v"])
        if h.get("ring") is not None:
            hh["ring_xy"] = np.asarray(h["ring"], float) * [sx, 1.0]
        holes.append(hh)
    outline = pat["outline"] * [sx, 1.0] if pat.get("outline") is not None else None
    pout = pat["pattern_outline"] * [sx, 1.0] if pat.get("pattern_outline") is not None else None
    pts = []
    for o in (outline, pout):
        if o is not None and len(o):
            pts.append(o)
    for h in holes:
        eu, ev = _slot_len(h)
        pts.append(np.array([[h["x"] - eu / 2 - 2, h["y"] - ev / 2 - 2],
                             [h["x"] + eu / 2 + 2, h["y"] + ev / 2 + 2]]))
        if h.get("ring_xy") is not None:
            pts.append(h["ring_xy"])
    allp = np.concatenate(pts)
    lo, hi = allp.min(axis=0) - PAD, allp.max(axis=0) + PAD
    return {"holes": holes, "outline": outline, "pattern_outline": pout, "lo": lo, "hi": hi}


# ---------------------------------------------------------------------------------------
# Tiling
# ---------------------------------------------------------------------------------------
def _count(content: float, area: float) -> int:
    if content <= area:
        return 1
    return int(math.ceil((content - area) / (area - OVERLAP) - 1e-9)) + 1


def tile_plan(w: float, h: float, paper: str = "a4") -> Dict[str, Any]:
    """How a drawing of w x h mm goes onto sheets: the orientation with the fewest pages
    (portrait on a tie). {page_w, page_h, area_w, area_h, cols, rows, landscape}."""
    pw, ph = PAPERS[paper]
    best = None
    for land in (False, True):
        W, H = (ph, pw) if land else (pw, ph)
        aw, ah = W - 2 * MARGIN, H - 2 * MARGIN - HEAD - FOOT
        cols, rows = _count(w, aw), _count(h, ah)
        cand = {"page_w": W, "page_h": H, "area_w": aw, "area_h": ah, "cols": cols, "rows": rows,
                "landscape": land}
        if best is None or cols * rows < best["cols"] * best["rows"]:
            best = cand
    return best


def _label(r: int, c: int) -> str:
    letters = ""
    r += 1
    while r:
        r, rem = divmod(r - 1, 26)
        letters = chr(65 + rem) + letters
    return f"{letters}{c + 1}"


# ---------------------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------------------
def _f(x: float) -> str:
    s = "%.3f" % x
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _pdf_text(s: str) -> str:
    return _ascii(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class _Page:
    """A PDF content stream in page points (y up)."""

    def __init__(self):
        self.ops: List[str] = []

    def add(self, s: str):
        self.ops.append(s)

    def line(self, x0, y0, x1, y1):
        self.add(f"{_f(x0)} {_f(y0)} m {_f(x1)} {_f(y1)} l S")

    def circle(self, cx, cy, r, op="S"):
        k = _K * r
        self.add(f"{_f(cx + r)} {_f(cy)} m")
        self.add(f"{_f(cx + r)} {_f(cy + k)} {_f(cx + k)} {_f(cy + r)} {_f(cx)} {_f(cy + r)} c")
        self.add(f"{_f(cx - k)} {_f(cy + r)} {_f(cx - r)} {_f(cy + k)} {_f(cx - r)} {_f(cy)} c")
        self.add(f"{_f(cx - r)} {_f(cy - k)} {_f(cx - k)} {_f(cy - r)} {_f(cx)} {_f(cy - r)} c")
        self.add(f"{_f(cx + k)} {_f(cy - r)} {_f(cx + r)} {_f(cy - k)} {_f(cx + r)} {_f(cy)} c {op}")

    def poly(self, pts, close=True, op="S"):
        p = list(pts)
        if len(p) < 2:
            return
        out = [f"{_f(p[0][0])} {_f(p[0][1])} m"] + [f"{_f(x)} {_f(y)} l" for x, y in p[1:]]
        self.add(" ".join(out) + (" h " if close else " ") + op)

    def text(self, x, y, s, size=8.0, bold=False):
        self.add(f"BT /{'F2' if bold else 'F1'} {_f(size)} Tf {_f(x)} {_f(y)} Td ({_pdf_text(s)}) Tj ET")


def _stadium_pts(cx, cy, eu, ev, n=24) -> List[Tuple[float, float]]:
    """A slot's outline (a rounded rectangle with semicircular ends) as points."""
    r = min(eu, ev) / 2.0
    if eu >= ev:
        a = (eu - ev) / 2.0
        c1, c2, start = (cx + a, cy), (cx - a, cy), -math.pi / 2
    else:
        a = (ev - eu) / 2.0
        c1, c2, start = (cx, cy + a), (cx, cy - a), 0.0
    out = []
    for c, s0 in ((c1, start), (c2, start + math.pi)):
        for k in range(n + 1):
            t = s0 + math.pi * k / n
            out.append((c[0] + r * math.cos(t), c[1] + r * math.sin(t)))
    return out


def _check_bars(pg: _Page, x0: float, y0: float):
    """The 100 mm and 1-inch bars (positions in mm on the page)."""
    pg.add("0 G 0.6 w")
    L = 100.0
    pg.add(f"{_f(x0 * PT)} {_f(y0 * PT)} {_f(L * PT)} {_f(4.0 * PT)} re S")
    for k in range(0, 11):
        tick = 4.0 if k % 5 == 0 else 2.0
        x = (x0 + 10.0 * k) * PT
        pg.line(x, y0 * PT, x, (y0 + tick) * PT)
    pg.text(x0 * PT, (y0 + 5.2) * PT, "100 mm", 7.5, bold=True)
    xi = x0 + L + 8.0
    pg.add(f"{_f(xi * PT)} {_f(y0 * PT)} {_f(25.4 * PT)} {_f(4.0 * PT)} re S")
    for k in range(0, 5):
        x = (xi + 25.4 * k / 4.0) * PT
        pg.line(x, y0 * PT, x, (y0 + (4.0 if k in (0, 4) else 2.0)) * PT)
    pg.text(xi * PT, (y0 + 5.2) * PT, "1 inch", 7.5, bold=True)
    return xi + 25.4


def _reg_mark(pg: _Page, x: float, y: float):
    pg.circle(x, y, 2.5 * PT)
    pg.line(x - 4.0 * PT, y, x + 4.0 * PT, y)
    pg.line(x, y - 4.0 * PT, x, y + 4.0 * PT)


LABEL_REACH = 45.0                  # a hole's number and size text stay this close to it


def _draw_geometry(pg: _Page, dr: Dict[str, Any], to_pt, box=None):
    """The outline, the pattern outline and every hole, mapped by to_pt(x, y) -> (px, py).
    box = (x0, y0, x1, y1) in drawing mm: holes (and their labels) wholly off it are left out,
    so a tiled page carries only what can show on it."""
    if dr["outline"] is not None:
        pg.add("0 G 0.8 w [] 0 d")
        pg.poly([to_pt(x, y) for x, y in dr["outline"]])
    if dr["pattern_outline"] is not None:
        pg.add("0.45 G 0.6 w [4 3] 0 d")
        pg.poly([to_pt(x, y) for x, y in dr["pattern_outline"]])
        pg.add("[] 0 d")
    for h in dr["holes"]:
        eu, ev = _slot_len(h)
        if box is not None:
            reach = max(eu, ev) / 2.0 + LABEL_REACH
            if (h["x"] + reach < box[0] or h["x"] - reach > box[2] or h["y"] + reach < box[1]
                    or h["y"] - reach > box[3]):
                continue
        cx, cy = to_pt(h["x"], h["y"])
        r = h["d"] / 2.0 * PT
        pg.add("0.88 g 0 G 0.6 w")
        if h.get("ring_xy") is not None:
            pg.poly([to_pt(x, y) for x, y in h["ring_xy"]], op="B")
        elif h.get("slot"):
            pg.poly([to_pt(x, y) for x, y in _stadium_pts(h["x"], h["y"], eu, ev)], op="B")
        else:
            pg.circle(cx, cy, r, op="B")
        arm = (max(eu, ev) / 2.0 + 2.0) * PT
        pg.add("0 G 0.35 w")
        pg.line(cx - arm, cy, cx + arm, cy)
        pg.line(cx, cy - arm, cx, cy + arm)
        pg.add("0 g")
        lx, ly = cx + (eu / 2.0 * 0.72 + 1.0) * PT, cy + (ev / 2.0 * 0.72 + 1.0) * PT
        pg.text(lx, ly, str(h["n"]), 9.0, bold=True)
        pg.text(lx, ly - 7.5, h["size_text"], 6.0)


def pdf(pat: Dict[str, Any], paper: str = "a4", mirror: bool = False, title: str = "",
        job: str = "", date: Optional[str] = None) -> Tuple[bytes, Dict[str, Any]]:
    """(the PDF, meta {pages, labels, cols, rows, landscape, paper, size_mm, holes})."""
    if paper not in PAPERS:
        raise ValueError("paper must be a4 or letter")
    plan = _check_pages(pat, paper, mirror)
    # Flipped once more for a view photographed from the other face (see pattern_for_view).
    dr = _drawing(pat, mirror != bool(pat.get("photo_mirror")))
    lo, hi = dr["lo"], dr["hi"]
    w, h = float(hi[0] - lo[0]), float(hi[1] - lo[1])
    W, H, aw, ah, cols, rows = (plan[k] for k in ("page_w", "page_h", "area_w", "area_h", "cols", "rows"))
    # Each tile's left (x) and top (y) edge in drawing coordinates. One tile across: centred.
    if cols == 1:
        xs = [float(lo[0] + hi[0]) / 2.0 - aw / 2.0]
    else:
        xs = [float(lo[0]) + c * (aw - OVERLAP) for c in range(cols)]
    if rows == 1:
        ys = [float(lo[1] + hi[1]) / 2.0 + ah / 2.0]
    else:
        ys = [float(hi[1]) - r * (ah - OVERLAP) for r in range(rows)]
    # Registration marks in the middle of every overlap strip, so they print on both pages.
    regs = []
    for c in range(1, cols):
        x = xs[c] + OVERLAP / 2.0
        for r in range(rows):
            regs += [(x, ys[r] - ah * 0.25), (x, ys[r] - ah * 0.75)]
    for r in range(1, rows):
        y = ys[r] - OVERLAP / 2.0
        for c in range(cols):
            regs += [(xs[c] + aw * 0.25, y), (xs[c] + aw * 0.75, y)]
    ax, ay = MARGIN, MARGIN + FOOT                       # the drawing area's corner, mm on the page
    date = date or datetime.date.today().isoformat()
    head = " - ".join(s for s in (_ascii(title, 60) or "Hole check", _ascii(job, 40), date) if s)
    view = pat["view"].capitalize() + " view"
    n_holes = len(dr["holes"])
    pages, labels = [], []
    for r in range(rows):
        for c in range(cols):
            pg = _Page()
            lab = _label(r, c)
            labels.append(lab)
            x0, ytop = xs[c], ys[r]

            def to_pt(x, y, x0=x0, ytop=ytop):
                return (ax + (x - x0)) * PT, (ay + ah - (ytop - y)) * PT

            # The drawing, clipped to the area.
            pg.add("q")
            pg.add(f"{_f(ax * PT)} {_f(ay * PT)} {_f(aw * PT)} {_f(ah * PT)} re W n")
            pg.add("1 J 1 j")
            box = (x0, ytop - ah, x0 + aw, ytop)
            _draw_geometry(pg, dr, to_pt, box)
            pg.add("0 G 0.5 w [] 0 d")
            for x, y in regs:
                if box[0] - 5 <= x <= box[2] + 5 and box[1] - 5 <= y <= box[3] + 5:
                    _reg_mark(pg, *to_pt(x, y))
            if cols > 1 or rows > 1:
                # Dashed lines where the neighbouring pages' drawings begin: trim one page on
                # the line and lay it over the other, registration marks on top of each other.
                pg.add("0.3 G 0.5 w [2 2] 0 d")
                if c + 1 < cols:
                    X = (ax + aw - OVERLAP) * PT
                    pg.line(X, ay * PT, X, (ay + ah) * PT)
                if c > 0:
                    X = (ax + OVERLAP) * PT
                    pg.line(X, ay * PT, X, (ay + ah) * PT)
                if r + 1 < rows:
                    Y = (ay + OVERLAP) * PT
                    pg.line(ax * PT, Y, (ax + aw) * PT, Y)
                if r > 0:
                    Y = (ay + ah - OVERLAP) * PT
                    pg.line(ax * PT, Y, (ax + aw) * PT, Y)
                pg.add("[] 0 d")
            pg.add("Q")
            # Crop marks at the area's corners, outside it.
            pg.add("0 G 0.4 w")
            for cx_, cy_, dx, dy in ((ax, ay, -1, -1), (ax + aw, ay, 1, -1), (ax, ay + ah, -1, 1),
                                     (ax + aw, ay + ah, 1, 1)):
                pg.line((cx_ + dx * 1.0) * PT, cy_ * PT, (cx_ + dx * 5.0) * PT, cy_ * PT)
                pg.line(cx_ * PT, (cy_ + dy * 1.0) * PT, cx_ * PT, (cy_ + dy * 5.0) * PT)
            # Title band.
            pg.add("0 g")
            ty = H - MARGIN - 4.0
            pg.text(MARGIN * PT, ty * PT, head, 10.0, bold=True)
            pg.text(MARGIN * PT, (ty - 5.5) * PT, "Print at 100% (Actual size). The bar must measure 100 mm.", 9.0)
            side = _side_text(pat, mirror)
            pg.text(MARGIN * PT, (ty - 9.5) * PT, "{}, {} hole{}. {}".format(
                view, n_holes, "" if n_holes == 1 else "s", side), 7.5)
            pg.text((W - MARGIN - 34.0) * PT, ty * PT, "Page {} ({} of {})".format(
                lab, len(labels), cols * rows), 9.0, bold=True)
            # Check bars and the page map.
            end = _check_bars(pg, MARGIN, MARGIN + 4.0)
            if cols > 1 or rows > 1:
                mx0 = end + 8.0
                room_w, room_h = W - MARGIN - mx0, FOOT - 6.0
                cell = max(1.5, min(6.0, room_w / cols, room_h / rows))
                my_top = MARGIN + 4.0 + rows * cell
                pg.add("0 G 0.4 w")
                for rr in range(rows):
                    for cc in range(cols):
                        x = (mx0 + cc * cell) * PT
                        y = (my_top - (rr + 1) * cell) * PT
                        fill = "0.4 g" if (rr, cc) == (r, c) else "1 g"
                        pg.add(f"{fill} {_f(x)} {_f(y)} {_f(cell * PT)} {_f(cell * PT)} re B")
                pg.add("0 g")
                pg.text(mx0 * PT, (my_top + 1.0) * PT, "Page map", 6.0)
            pages.append("\n".join(pg.ops))
    data = _pdf_file(pages, W * PT, H * PT, head)
    meta = {"pages": len(pages), "labels": labels, "cols": cols, "rows": rows,
            "landscape": plan["landscape"], "paper": paper, "mirror": bool(mirror),
            "photo_mirror": bool(pat.get("photo_mirror")), "twin": bool(pat.get("twin")),
            "size_mm": [round(w, 1), round(h, 1)], "holes": n_holes}
    return data, meta


def _pdf_file(pages: Sequence[str], w: float, h: float, title: str) -> bytes:
    """A minimal PDF 1.4: catalog, pages, Helvetica and Helvetica-Bold, one uncompressed content
    stream per page."""
    objs: List[bytes] = []
    n = len(pages)
    kids = " ".join(f"{5 + 2 * i} 0 R" for i in range(n))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    for i, content in enumerate(pages):
        body = content.encode("latin-1", "replace")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_f(w)} {_f(h)}] "
                    f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {6 + 2 * i} 0 R >>".encode())
        objs.append(b"<< /Length " + str(len(body)).encode() + b" >>\nstream\n" + body + b"\nendstream")
    objs.append(f"<< /Title ({_pdf_text(title)}) /Producer (CamScan) >>".encode())
    info_no = len(objs)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for k, o in enumerate(objs):
        offsets.append(len(out))
        out += f"{k + 1} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n".encode() + b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {info_no} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


# ---------------------------------------------------------------------------------------
# SVG
# ---------------------------------------------------------------------------------------
def _xml(s: str) -> str:
    return (_ascii(s, 120).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def svg(pat: Dict[str, Any], mirror: bool = False, title: str = "", job: str = "",
        date: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
    """(an SVG in mm, meta). One sheet: the drawing, a title above, the check bars below.
    SVG's y runs down, so y_svg = top - y."""
    dr = _drawing(pat, mirror != bool(pat.get("photo_mirror")))
    lo, hi = dr["lo"], dr["hi"]
    w = max(float(hi[0] - lo[0]), 150.0) + 2 * MARGIN
    dh = float(hi[1] - lo[1])
    H = dh + 2 * MARGIN + HEAD + FOOT
    x_off = MARGIN + (w - 2 * MARGIN - float(hi[0] - lo[0])) / 2.0 - float(lo[0])
    top = MARGIN + HEAD + float(hi[1])

    def P(x, y):
        return x + x_off, top - y

    def f(v):
        return _f(v)

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{f(w)}mm" height="{f(H)}mm" '
           f'viewBox="0 0 {f(w)} {f(H)}">',
           f'<rect x="0" y="0" width="{f(w)}" height="{f(H)}" fill="#ffffff"/>']
    date = date or datetime.date.today().isoformat()
    head = " - ".join(s for s in (_ascii(title, 60) or "Hole check", _ascii(job, 40), date) if s)
    out.append(f'<text x="{f(MARGIN)}" y="{f(MARGIN + 4)}" font-family="Helvetica, Arial, sans-serif" '
               f'font-size="4" font-weight="bold">{_xml(head)}</text>')
    out.append(f'<text x="{f(MARGIN)}" y="{f(MARGIN + 9)}" font-family="Helvetica, Arial, sans-serif" '
               f'font-size="3.2">Print at 100% (Actual size). The bar must measure 100 mm.</text>')
    side = _side_text(pat, mirror)
    out.append(f'<text x="{f(MARGIN)}" y="{f(MARGIN + 13)}" font-family="Helvetica, Arial, sans-serif" '
               f'font-size="2.6">{_xml(pat["view"].capitalize() + " view. " + side)}</text>')
    if dr["outline"] is not None:
        pts = " ".join("{},{}".format(*map(f, P(x, y))) for x, y in dr["outline"])
        out.append(f'<polygon class="outline" points="{pts}" fill="none" stroke="#000" stroke-width="0.3"/>')
    if dr["pattern_outline"] is not None:
        pts = " ".join("{},{}".format(*map(f, P(x, y))) for x, y in dr["pattern_outline"])
        out.append(f'<polygon class="pattern-outline" points="{pts}" fill="none" stroke="#777" '
                   'stroke-width="0.25" stroke-dasharray="1.5 1"/>')
    for h in dr["holes"]:
        cx, cy = P(h["x"], h["y"])
        eu, ev = _slot_len(h)
        attrs = f'class="hole" data-n="{h["n"]}" data-d="{f(h["d"])}" fill="#e0e0e0" stroke="#000" stroke-width="0.2"'
        if h.get("ring_xy") is not None:
            pts = " ".join("{},{}".format(*map(f, P(x, y))) for x, y in h["ring_xy"])
            out.append(f'<polygon {attrs} points="{pts}"/>')
        elif h.get("slot"):
            r = min(eu, ev) / 2.0
            out.append(f'<rect {attrs} x="{f(cx - eu / 2)}" y="{f(cy - ev / 2)}" width="{f(eu)}" '
                       f'height="{f(ev)}" rx="{f(r)}" ry="{f(r)}"/>')
        else:
            out.append(f'<circle {attrs} cx="{f(cx)}" cy="{f(cy)}" r="{f(h["d"] / 2)}"/>')
        arm = max(eu, ev) / 2.0 + 2.0
        out.append(f'<path d="M{f(cx - arm)} {f(cy)}H{f(cx + arm)}M{f(cx)} {f(cy - arm)}V{f(cy + arm)}" '
                   'stroke="#000" stroke-width="0.12"/>')
        lx, ly = cx + eu / 2 * 0.72 + 1.0, cy - ev / 2 * 0.72 - 1.0
        out.append(f'<text x="{f(lx)}" y="{f(ly)}" font-family="Helvetica, Arial, sans-serif" '
                   f'font-size="3.2" font-weight="bold">{h["n"]}</text>')
        out.append(f'<text x="{f(lx)}" y="{f(ly + 2.6)}" font-family="Helvetica, Arial, sans-serif" '
                   f'font-size="2.1">{_xml(h["size_text"])}</text>')
    by = H - MARGIN - 8.0
    out.append(f'<g class="check-bar"><rect x="{f(MARGIN)}" y="{f(by)}" width="100" height="4" fill="none" '
               'stroke="#000" stroke-width="0.2"/>')
    for k in range(11):
        t = 4.0 if k % 5 == 0 else 2.0
        out.append(f'<path d="M{f(MARGIN + 10 * k)} {f(by + 4)}V{f(by + 4 - t)}" stroke="#000" stroke-width="0.2"/>')
    out.append(f'<text x="{f(MARGIN)}" y="{f(by - 1)}" font-family="Helvetica, Arial, sans-serif" '
               'font-size="2.6" font-weight="bold">100 mm</text></g>')
    xi = MARGIN + 108.0
    out.append(f'<g class="inch-bar"><rect x="{f(xi)}" y="{f(by)}" width="25.4" height="4" fill="none" '
               'stroke="#000" stroke-width="0.2"/>')
    out.append(f'<text x="{f(xi)}" y="{f(by - 1)}" font-family="Helvetica, Arial, sans-serif" '
               'font-size="2.6" font-weight="bold">1 inch</text></g>')
    out.append("</svg>")
    meta = {"size_mm": [round(w, 1), round(H, 1)], "holes": len(dr["holes"]), "mirror": bool(mirror),
            "photo_mirror": bool(pat.get("photo_mirror")), "twin": bool(pat.get("twin")),
            "origin_mm": [round(x_off, 4), round(top, 4)]}
    return "\n".join(out) + "\n", meta


# ---------------------------------------------------------------------------------------
# STL hole plate
# ---------------------------------------------------------------------------------------
def _mst(pts: np.ndarray) -> List[Tuple[int, int]]:
    """Prim's minimum spanning tree over points (Euclidean): the bars that join the rings."""
    n = len(pts)
    if n < 2:
        return []
    inside = np.zeros(n, bool)
    inside[0] = True
    best = np.hypot(*(pts - pts[0]).T)
    parent = np.zeros(n, int)
    edges = []
    for _ in range(n - 1):
        d = np.where(inside, np.inf, best)
        j = int(np.argmin(d))
        edges.append((int(parent[j]), j))
        inside[j] = True
        dj = np.hypot(*(pts - pts[j]).T)
        closer = dj < best
        best = np.where(closer, dj, best)
        parent = np.where(closer, j, parent)
    return edges


def _circle(d: float) -> np.ndarray:
    from fit_profile import _circle as c
    return c(d)


def _stadium(cx, cy, eu, ev) -> np.ndarray:
    """A slot shape as an equal-area-ish polygon: two semicircles of radius min/2."""
    r = min(eu, ev) / 2.0
    n = max(16, len(_circle(2 * r)) // 2)
    return np.asarray(_stadium_pts(cx, cy, eu, ev, n=n), float)


# Raised hole numbers on the plate. A customer holding a 700 mm plate against the truck's
# step has to say "hole 3 is 2 mm off", and the paper's numbers are not on the plate. Seven-
# segment digits from straight strokes print cleanly at a 0.4 mm nozzle: each stroke is two
# extrusion widths, the gaps inside an 8 are 1.3 mm or more, and they stand 0.6 mm (three 0.2 mm
# layers) proud of the plate's top face, so they read only from the face that is up.
DIGIT_H = 5.0
DIGIT_W = 3.2
DIGIT_STROKE = 0.8
DIGIT_GAP = 1.2
DIGIT_RAISE = 0.6
TAB_MARGIN = 1.0               # tab edge to the digits
TAB_OVERLAP = 0.8              # the tab runs this far into its ring, so it is one piece with it
DIGIT_SUPPORT = 0.4            # digits stay this far inside the plate's edge (no overhang)
_SEGMENTS = {"0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd",
             "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg", "P": "abefg"}
_TAB_DIRS = [(1.0, 1.0), (1.0, 0.0), (0.0, 1.0), (-1.0, 1.0), (-1.0, 0.0), (1.0, -1.0), (0.0, -1.0),
             (-1.0, -1.0)]
FACE_UP = ("Right face up: the numbers read the right way round, and the arrow's one side "
           "spike is on its left as you look the way the arrow points.")


def _char_w(ch: str) -> float:
    # A seven-segment 1 is one stroke: drawn in a full cell, "11" read as "1 1".
    return DIGIT_STROKE if ch == "1" else DIGIT_W


def _digit_strokes(text: str, x0: float, y0: float) -> List[np.ndarray]:
    """Rectangles (as point rings) for `text` in seven-segment digits, its bottom-left at
    (x0, y0). Each stroke runs half a stroke past its end points, so strokes meet solidly."""
    s = DIGIT_STROKE
    out = []
    ox = x0
    for ch in text:
        if ch == "1":
            xc = ox + s / 2.0
            out.append(np.array([[xc - s / 2.0, y0], [xc + s / 2.0, y0], [xc + s / 2.0, y0 + DIGIT_H],
                                 [xc - s / 2.0, y0 + DIGIT_H]], float))
            ox += _char_w(ch) + DIGIT_GAP
            continue
        xa, xb = ox + s / 2.0, ox + DIGIT_W - s / 2.0
        ox += _char_w(ch) + DIGIT_GAP
        ya, ym, yb = y0 + s / 2.0, y0 + DIGIT_H / 2.0, y0 + DIGIT_H - s / 2.0
        seg = {"a": ((xa, yb), (xb, yb)), "b": ((xb, ym), (xb, yb)), "c": ((xb, ya), (xb, ym)),
               "d": ((xa, ya), (xb, ya)), "e": ((xa, ya), (xa, ym)), "f": ((xa, ym), (xa, yb)),
               "g": ((xa, ym), (xb, ym))}
        for name in _SEGMENTS.get(ch, ""):
            (px, py), (qx, qy) = seg[name]
            lo_x, hi_x = min(px, qx) - s / 2.0, max(px, qx) + s / 2.0
            lo_y, hi_y = min(py, qy) - s / 2.0, max(py, qy) + s / 2.0
            out.append(np.array([[lo_x, lo_y], [hi_x, lo_y], [hi_x, hi_y], [lo_x, hi_y]], float))
    return out


def _text_size(text: str) -> Tuple[float, float]:
    n = len(text)
    return sum(_char_w(ch) for ch in text) + max(0, n - 1) * DIGIT_GAP, DIGIT_H


def _rect_gap(a, b) -> float:
    """Clear distance between two axis-aligned boxes (cx, cy, half w, half h); negative when
    they overlap (by the smaller overlap)."""
    dx = abs(a[0] - b[0]) - (a[2] + b[2])
    dy = abs(a[1] - b[1]) - (a[3] + b[3])
    if dx < 0 and dy < 0:
        return max(dx, dy)
    return float(math.hypot(max(dx, 0.0), max(dy, 0.0)))


def plate(pat: Dict[str, Any], plate_mm: float = 2.0, bed_mm: Optional[Sequence[float]] = None,
          shrink: Optional[Tuple[float, float]] = None, mirror: bool = False, numbers: bool = True,
          bed_chamfer_mm: float = 0.0) -> Tuple[np.ndarray, Dict[str, Any]]:
    """(triangles, meta {size_mm, holes, bars, warnings, mirror, numbers, ...}) of the hole
    plate, in the drawing's (x, y) — the view's (u, v), x = -u when mirrored as the PDF is —
    with z 0..plate_mm (the numbers stand DIGIT_RAISE above that). shrink = (xy factor, z
    factor) scales the printed file; bed_chamfer_mm chamfers its bottom edges and holes as the
    part's STL is (solid_export.bed_chamfer), so the plate checks the holes the part will have."""
    import manifold3d as mf
    from solid_export import bed_chamfer, bed_chamfer_plan, manifold_tris, mesh_report

    t = float(plate_mm)
    if not (PLATE_RANGE[0] <= t <= PLATE_RANGE[1]):
        raise ValueError("plate_mm must be between 1.2 and 5")
    # Mirrored as the PDF is (see pattern_for_view): flipped once more for a view photographed
    # from the other face, so the plate laid numbers-up on the face is always that face.
    flip = bool(mirror) != bool(pat.get("photo_mirror"))
    sx = -1.0 if flip else 1.0
    holes = []
    for h in pat["holes"]:
        hh = dict(h, u=sx * float(h["u"]))
        if h.get("ring") is not None:
            hh["ring"] = np.asarray(h["ring"], float) * [sx, 1.0]
        holes.append(hh)

    def cs(p):
        p = np.asarray(p, float)
        x, y = p[:, 0], p[:, 1]
        if (x * np.roll(y, -1) - np.roll(x, -1) * y).sum() < 0:
            p = p[::-1]
        return mf.CrossSection([p.tolist()])

    rings, cuts, reach = [], [], []
    for h in holes:
        cu, cv, d = h["u"], h["v"], h["d"]
        eu, ev = _slot_len(h)
        if h.get("ring") is not None:
            hole = cs(h["ring"])
            rings.append(hole.offset(RING_MM, mf.JoinType.Round, 2.0, 64))
            r = np.asarray(h["ring"], float)
            reach.append(float(np.abs(r[:, 1] - cv).max()) + RING_MM)
        elif h.get("slot"):
            hole = cs(_stadium(cu, cv, eu, ev))
            rings.append(cs(_stadium(cu, cv, eu + 2 * RING_MM, ev + 2 * RING_MM)))
            reach.append(ev / 2.0 + RING_MM)
        else:
            hole = cs(_circle(d) + [cu, cv])
            rings.append(cs(_circle(d + 2 * RING_MM) + [cu, cv]))
            reach.append(d / 2.0 + RING_MM)
        cuts.append(hole)
    centres = np.array([[h["u"], h["v"]] for h in holes], float)
    bars = []
    for a, b in _mst(centres):
        p, q = centres[a], centres[b]
        L = float(np.hypot(*(q - p)))
        if L < 1e-6:
            continue
        dvec = (q - p) / L
        nrm = np.array([-dvec[1], dvec[0]]) * (BAR_W / 2.0)
        bars.append(cs([p - nrm, q - nrm, q + nrm, p + nrm]))
    # The arrow tab on hole 1, pointing along the view's +u (-x on a mirrored plate), on whichever
    # side (+v or -v) is clearer. It has one barb, on its left as you look along it: a plate
    # turned face down shows it on the right. A mirrored plate's arrow is the same tab turned
    # half round (a turn, not a flip), so the rule holds for both.
    h1 = holes[0]
    best = None
    for s in (1.0, -1.0):
        # The barb points +y (-y once turned half round): when that is towards the hole, the
        # arrow stands off further, or the ring would swallow the barb and with it the tell.
        ay = h1["v"] + s * (reach[0] + 2.5 + (5.0 if s * sx < 0 else 0.0))
        clear = min([float(np.hypot(h["u"] - h1["u"], h["v"] - ay)) - _slot_len(h)[1] / 2.0
                     for h in holes[1:]] or [1e9])
        if best is None or clear > best[0]:
            best = (clear, s, ay)
    _, s, ay = best
    ax = h1["u"]

    def turn(pts):
        return [[ax + sx * (x - ax), ay + sx * (y - ay)] for x, y in pts]
    arrow = cs(turn([[ax - 5, ay - 1.5], [ax + 8, ay - 1.5], [ax + 2, ay + 3.5], [ax + 2, ay + 1.5],
                     [ax - 5, ay + 1.5]]))
    # The neck fills the whole shaft width down to the hole's centre, so no pocket is left
    # between the shaft, the head and the ring.
    nx0, nx1 = sorted((ax + sx * -5.0, ax + sx * 2.0))
    neck = cs([[nx0, h1["v"]], [nx1, h1["v"]], [nx1, ay], [nx0, ay]])
    # Each hole's number on a tab beside its ring, on the side clearest of the other holes, of
    # the tabs placed already and of the arrow; the tab is part of the plate, the digits sit on it.
    tabs, labels = [], []
    if numbers:
        occupied = [((ax + sx * 1.5), (min(h1["v"], ay - 3.5) + max(h1["v"], ay + 3.5)) / 2.0, 6.5,
                     (max(h1["v"], ay + 3.5) - min(h1["v"], ay - 3.5)) / 2.0)]
        ring_pts = []
        for rg in rings:
            pp = [np.asarray(p, float) for p in rg.to_polygons()]
            ring_pts.append(np.concatenate(pp) if pp else np.zeros((1, 2)))
        for k, h in enumerate(holes):
            text = str(h.get("n") or k + 1)
            tw, th = _text_size(text)
            hw, hh = tw / 2.0 + TAB_MARGIN, th / 2.0 + TAB_MARGIN
            c = np.array([h["u"], h["v"]], float)
            best = None
            for dx, dy in _TAB_DIRS:
                dvec = np.array([dx, dy]) / math.hypot(dx, dy)
                reach = float(((ring_pts[k] - c) @ dvec).max())
                pc = c + dvec * (reach + abs(dvec[0]) * hw + abs(dvec[1]) * hh - TAB_OVERLAP)
                box = (pc[0], pc[1], hw, hh)
                gap = min([_rect_gap(box, (o["u"], o["v"], _slot_len(o)[0] / 2.0, _slot_len(o)[1] / 2.0))
                           for j, o in enumerate(holes) if j != k] + [_rect_gap(box, b) for b in occupied]
                          + [1e9])
                score = min(gap, 6.0)                 # past 6 mm clear, the first direction wins
                if best is None or score > best[0] + 1e-9:
                    best = (score, box)
            gap, box = best
            occupied.append(box)
            tabs.append(cs([[box[0] - box[2], box[1] - box[3]], [box[0] + box[2], box[1] - box[3]],
                            [box[0] + box[2], box[1] + box[3]], [box[0] - box[2], box[1] + box[3]]]))
            labels.append({"n": text, "x0": box[0] - tw / 2.0, "y0": box[1] - th / 2.0, "clear": gap})
    body = mf.CrossSection.batch_boolean(rings + bars + [arrow, neck] + tabs, mf.OpType.Add)
    # Fill any pocket the rings, bars and arrow close off between them: the plate's only holes
    # are the ones being checked.
    outer = []
    for c in body.to_polygons():
        c = np.asarray(c, float)
        if len(c) >= 3 and (c[:, 0] * np.roll(c[:, 1], -1) - np.roll(c[:, 0], -1) * c[:, 1]).sum() > 0:
            outer.append(mf.CrossSection([c.tolist()]))
    if outer:
        body = mf.CrossSection.batch_boolean(outer, mf.OpType.Add)
    body = body - mf.CrossSection.batch_boolean(cuts, mf.OpType.Add)
    solid = body.extrude(t)
    if solid.is_empty():
        raise FitCheckError("The hole plate came out empty.")
    warnings = []
    pieces = len(solid.decompose())
    if pieces > 1:
        warnings.append("The plate comes out in {} pieces: a hole cuts through a bar. Print them "
                        "and lay them out by the numbers on the paper check.".format(pieces))
    if labels:
        strokes = []
        for lab in labels:
            strokes += [cs(r) for r in _digit_strokes(lab["n"], lab["x0"], lab["y0"])]
        digits = mf.CrossSection.batch_boolean(strokes, mf.OpType.Add)
        # Only where the plate is under them: a number crowded onto a neighbour's hole loses
        # the strokes over it rather than printing them in the air.
        digits = digits ^ body.offset(-DIGIT_SUPPORT, mf.JoinType.Miter)
        if not digits.is_empty():
            solid = solid + digits.extrude(DIGIT_RAISE + 0.01).translate([0.0, 0.0, t - 0.01])
        crowded = [lab["n"] for lab in labels if lab["clear"] < 0]
        if crowded:
            warnings.append("Hole {}'s number is crowded onto another hole; read it off the paper check."
                            .format(", ".join(crowded)))
    chamfer = 0.0
    if bed_chamfer_mm and bed_chamfer_mm > 0:
        # No more than half the plate, so the chamfer never reaches the numbers on top.
        chamfer, cw = bed_chamfer_plan(solid, min(float(bed_chamfer_mm), t / 2.0))
        if cw:
            warnings.append(cw)
        if chamfer > 0:
            solid = bed_chamfer(solid, chamfer)
    tris = manifold_tris(solid)
    if shrink:
        tris = np.asarray(tris, float) * [shrink[0], shrink[0], shrink[1]]
    rep = mesh_report(tris)
    if not (rep.get("watertight") and rep.get("oriented")):
        raise FitCheckError("Could not build a watertight hole plate for these holes.")
    v = tris.reshape(-1, 3)
    size = (v.max(axis=0) - v.min(axis=0)).tolist()
    if bed_mm:
        bx, by = float(bed_mm[0]), float(bed_mm[1])
        if not ((size[0] <= bx and size[1] <= by) or (size[0] <= by and size[1] <= bx)):
            warnings.append("The plate is {} x {} mm, bigger than the printer's {} x {} mm bed. Use "
                            "the paper check, or print it in parts.".format(
                                _mm(size[0]), _mm(size[1]), _mm(bx), _mm(by)))
    meta = {"size_mm": [round(x, 2) for x in size], "holes": len(holes), "bars": len(bars),
            "pieces": pieces, "arrow_side": "+v" if s > 0 else "-v", "arrow_x": int(sx), "warnings": warnings,
            "triangles": rep["triangles"], "volume_mm3": round(rep["volume_mm3"], 1),
            "mirror": bool(mirror), "photo_mirror": bool(pat.get("photo_mirror")),
            "twin": bool(pat.get("twin")), "plate_mm": t, "numbers": bool(labels),
            "number_h_mm": DIGIT_H if labels else None, "number_raise_mm": DIGIT_RAISE if labels else None,
            "face_up": FACE_UP, "side": _side_text(pat, mirror), "bed_chamfer_mm": chamfer}
    return tris, meta
