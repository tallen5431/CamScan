"""The holes traced inside a view's outline are cut through the 3D part.

A dish rack traced with all its slots came out of Build 3D part a solid block: only each
view's outer outline was used. A hole in a silhouette is a line of sight through the part,
so each is now cut straight through along its view's direction. Checked on /api/export/part:
  - three holes in a Top: the volume is exactly (plate - holes) x depth, with a typed depth,
    with a Side view, and they are cut in a hollow cover too;
  - each hole keeps its place when the view is rescaled to a typed length;
  - a hole that is the outline itself is refused in words; junk holes are dropped or refused,
    never a 500.

    python tests/unit_part_holes.py
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


TOP = {"points": [[0, 0], [400, 0], [400, 200], [0, 200]], "mm_per_px": 0.5, "image_height": 200,
       "holes": [[[40, 40], [120, 40], [120, 160], [40, 160]],
                 [[200, 80], [240, 80], [240, 120], [200, 120]],
                 [[300, 50], [360, 50], [360, 150], [300, 150]]]}
HOLES_MM2 = 40 * 60 + 20 * 20 + 30 * 50


def main():
    import app as appmod
    cli = appmod.server.test_client()

    def build(views, **kw):
        r = cli.post("/api/export/part", json=dict({"views": views, "preview": True}, **kw))
        return r.status_code, (r.get_json() or {})

    want = (200 * 100 - HOLES_MM2) * 10
    c, j = build({"top": TOP}, depth_mm=10)
    i = j.get("info") or {}
    check("three holes in a Top are cut through: (plate - holes) x depth", c == 200 and i.get("holes_cut") == {"top": 3}
          and abs(i.get("volume_mm3", 0) - want) < 1, f"{c} {i.get('holes_cut')} {i.get('volume_mm3')} want {want}")
    check("the message says so", "3 holes traced inside the Top outline" in (i.get("note") or ""), i.get("note"))

    side = {"points": [[0, 0], [400, 0], [400, 20], [0, 20]], "mm_per_px": 0.5, "image_height": 20}
    c, j = build({"top": TOP, "side": side})
    check("with a Side view too", c == 200 and abs((j.get("info") or {}).get("volume_mm3", 0) - want) < 1,
          str((j.get("info") or {}).get("volume_mm3")))

    c, j = build({"top": TOP}, depth_mm=20, wall_mm=2)
    check("in a hollow cover too", c == 200 and (j.get("info") or {}).get("holes_cut") == {"top": 3}
          and (j.get("info") or {}).get("kind") == "shell", str(j.get("info", {}).get("holes_cut")))

    # Typed length 220 mm: the whole Top is rescaled x1.1, holes and all.
    c, j = build({"top": TOP}, depth_mm=10, known_mm={"length": 220})
    w2 = (220 * 110 - HOLES_MM2 * 1.21) * 10
    check("the holes keep their place through a rescale", c == 200 and abs((j.get("info") or {}).get("volume_mm3", 0) - w2) < 2,
          f"{(j.get('info') or {}).get('volume_mm3')} want {w2}")

    c, j = build({"top": dict(TOP, holes=[TOP["points"]])}, depth_mm=10)
    check("a hole that is the outline itself is refused in words",
          c == 422 and "remove the whole part" in (j.get("error") or ""), f"{c} {j.get('error')}")

    c1, _ = build({"top": dict(TOP, holes=[[[1, 1], [2, 2]], "junk", [[0, 0], [5, "x"], [9, 9]]])}, depth_mm=10)
    c2 = cli.post("/api/export/part", json={"views": {"top": dict(TOP, holes="nope")}, "depth_mm": 10, "preview": True}).status_code
    c3 = cli.post("/api/export/part", json={"views": {"top": dict(TOP, holes=[TOP["holes"][0]] * 65)}, "depth_mm": 10,
                                            "preview": True}).status_code
    check("junk holes: bad rings dropped (the part still builds), a non-list or too many refused",
          c1 == 200 and c2 == 400 and c3 == 400, f"{c1} {c2} {c3}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:                      # a crash is a failure, not a skip
        import traceback
        traceback.print_exc()
        check("unit_part_holes ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else "FAIL"))
    sys.exit(1 if _failures else 0)
