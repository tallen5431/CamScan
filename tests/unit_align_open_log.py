"""✨ Line up views, hollow parts open on top, and the diagnostics log.

  - Line up: an End traced a quarter turn off (a portrait photo) is turned right; a Side and
    End upside down are stood back on their bases; arrangements that build the same shape
    count once (a box has one); the views already right are left alone; junk is refused.
  - Open on top (a tray, a basket): the base is a solid floor and the top is open, the part
    keeps its hand, it prints as it sits, and the preview shows the views as they sit; open
    underneath is unchanged.
  - The log: one line per call of the endpoints that matter, never the photo; the page's own
    events go in it too; it can be read back (or not, CAMSCAN_LOG_READ=0); it is capped.

    python tests/unit_align_open_log.py
"""
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["CAMSCAN_LOG_DIR"] = tempfile.mkdtemp(prefix="camscan-log-")
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def V(pts, **k):
    return dict({"points": pts, "mm_per_px": 1}, **k)


TOP = V([[0, 0], [200, 0], [200, 50], [170, 80], [0, 80]])          # a corner cut off
SIDE = V([[0, 0], [200, 0], [200, 40], [30, 40], [0, 10]])          # a sloped toe
END = V([[0, 0], [80, 0], [80, 25], [65, 40], [0, 40]])             # a chamfer


def main():
    import numpy as np
    import manifold3d as mf
    import app as appmod
    import part_builder as pb
    cli = appmod.server.test_client()

    def align(views):
        r = cli.post("/api/export/part", json={"views": views, "align": True})
        return r.status_code, r.get_json() or {}

    c, j = align({"top": TOP, "side": SIDE, "end": END})
    check("views already right are left alone (and the choices are counted)",
          c == 200 and j["changed"] == [] and j["score"] >= 0.99 and j["ties"] >= 1, f"{j.get('changed')} ties {j.get('ties')}")
    c, j = align({"top": TOP, "side": SIDE, "end": V([[0, 0], [40, 0], [40, 80], [0, 80]])})
    check("an End a quarter turn off is turned right", c == 200 and j["aligned"]["end"]["rot"] in (1, 3) and j["changed"] == ["end"],
          str(j.get("aligned")))
    c, j = align({"top": TOP, "side": dict(SIDE, flip_v=True), "end": dict(END, rot=2)})
    stood = [pb._flat_bottom(pb.View(r, v["points"], j["aligned"][r]["rot"], j["aligned"][r]["flip_h"], False)) for r, v in (("side", SIDE), ("end", END))]
    check("a Side and End upside down are stood back on their flat bases", c == 200 and min(stood) > 0.6, f"flat bottoms {stood}")
    box = {"top": V([[0, 0], [200, 0], [200, 80], [0, 80]]), "side": V([[0, 0], [200, 0], [200, 40], [0, 40]]),
           "end": V([[0, 0], [80, 0], [80, 40], [0, 40]])}
    c, j = align(box)
    check("arrangements that build the same shape count once: a box has one", c == 200 and len(j["arrangements"]) == 1, str(len(j.get("arrangements", []))))
    c, j = align({"top": TOP})
    check("one view: nothing to line up, said in words", c == 422 and "Side or End" in (j.get("error") or ""), str(j))

    # ---- open on top ---------------------------------------------------------------
    tray = {"top": {"points": [[0, 0], [200, 0], [200, 100], [0, 100]]},
            "side": {"points": [[20, 0], [180, 0], [200, 50], [0, 50]]},            # flared: narrow base
            "end": {"points": [[10, 0], [90, 0], [100, 50], [0, 50]]}}

    def slices(res):
        t = res["tris"]
        mesh = mf.Mesh(vert_properties=np.asarray(t, np.float32).reshape(-1, 3), tri_verts=np.arange(len(t) * 3, dtype=np.uint32).reshape(-1, 3))
        merged = mesh.merge()   # manifold3d 4 returns the merged copy; 3.x merged in place
        m = mf.Manifold(merged if isinstance(merged, mf.Mesh) else mesh)
        z = t[:, :, 2]
        return m.slice(float(z.min()) + 1).area(), m.slice(float(z.max()) - 1).area()
    top_print = pb.build_part(tray, wall_mm=3, open_side="top", for_print=True)
    top_cad = pb.build_part(tray, wall_mm=3, open_side="top", for_print=False)
    below = pb.build_part(tray, wall_mm=3, for_print=False)
    bp, tp = slices(top_print)
    check("open on top: a solid floor at the base (160 x 80), only the walls at the top",
          abs(bp - 160 * 80) < 0.03 * 160 * 80 and tp < 0.2 * bp, f"base {bp:.0f}, top {tp:.0f}")
    check("it prints as it sits — print and CAD files the same way up, and said so",
          abs(slices(top_cad)[0] - bp) < 1 and "base down, open side up" in top_print["info"]["orientation"]
          and top_print["info"]["open_side"] == "top" and not top_print["info"].get("plate_down"), top_print["info"]["orientation"])
    bb, bt = slices(below)
    check("open underneath is as before: the top is the deck, the base open",
          bt > 0.9 * 200 * 100 and bb < 0.2 * bt and below["info"]["open_side"] == "below", f"base {bb:.0f}, top {bt:.0f}")
    pv = pb.build_part(tray, wall_mm=3, open_side="top", preview=True)["preview"]["views"]["side"]["outline"]
    yb = min(p[1] for p in pv)
    base = sorted(p[0] for p in pv if abs(p[1] - yb) < 0.5)
    check("the preview shows the Side as it sits (narrow edge at the bottom)", base and base[-1] - base[0] < 170, str(base))
    try:
        pb.build_part(tray, wall_mm=3, open_side="sideways")
        refused = False
    except pb.PartError:
        refused = True
    check("an open side that is neither underneath nor on top is refused", refused)

    # ---- the log ------------------------------------------------------------------
    import event_log
    log_path = event_log.LOG_FILE
    cli.post("/api/trace", json={"image": "nope", "seed": [1, 2], "fg": [[1, 1]]})
    cli.post("/api/export/part", json={"views": {"top": V([[0, 0], [100, 0], [100, 50], [0, 50]])}, "depth_mm": 5, "preview": True})
    cli.post("/api/log", json={"events": [{"kind": "scale", "source": "line", "t": "x"}, "junk", {"no": "kind"}]})
    evs = cli.get("/api/log/recent?n=50").get_json()["events"]
    kinds = [e["kind"] for e in evs]
    tr = next((e for e in evs if e["kind"] == "trace"), {})
    pt = next((e for e in reversed(evs) if e["kind"] == "part" and (e.get("info") or {}).get("volume_mm3")), {})
    raw = open(log_path, encoding="utf-8").read()
    check("one line per call: trace (refused, with its taps counted) and part (its volume)",
          tr.get("status") == 400 and tr.get("fg") == 1 and pt.get("info", {}).get("volume_mm3") == 25000.0, f"{tr} | {pt.get('info')}")
    check("the page's events join it; junk ones are skipped", "scale" in kinds and any(e.get("src") == "page" for e in evs), str(kinds[-5:]))
    check("never the photo", "data:image" not in raw and "nope" not in raw, "")
    os.environ["CAMSCAN_LOG_READ"] = "0"
    hidden = cli.get("/api/log/recent").status_code
    os.environ.pop("CAMSCAN_LOG_READ")
    check("reading it back can be turned off (a public deployment)", hidden == 403, str(hidden))
    old = event_log.MAX_BYTES
    event_log.MAX_BYTES = 2000
    for i in range(60):
        event_log.log_event("fill", i=i, pad="x" * 50)
    event_log.MAX_BYTES = old
    check("it is capped: past the size it moves to .1 and starts again",
          os.path.exists(log_path + ".1") and os.path.getsize(log_path) < 4000, f"{os.path.getsize(log_path)} bytes")
    e = event_log._clean({"nan": float("nan"), "long": "y" * 1000, "list": list(range(200)), "obj": object()})
    check("values are kept small and JSON-safe", e["nan"] is None and len(e["long"]) == 400 and len(e["list"]) == 60
          and isinstance(e["obj"], str) and json.dumps(e), "")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_align_open_log ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
