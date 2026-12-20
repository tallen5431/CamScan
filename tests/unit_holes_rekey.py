"""A hole's type, size and typed spacings stay on the hole they were set on (calib.holes.js).

They are stored by the hole's annotation id, and ids are not a safe key on their own:
  - a deleted hole's id is given out again after a reload (the id counter restarts past the
    ids still there), so a new hole traced anywhere would take over the old one's size;
  - a re-trace with the same number of holes hands the old ids out by position, and the
    tracer orders holes by area, so two holes of one size can swap ids.
Every size and pin end carries the centre it was set on; rekey() moves an entry to the hole
that is at that centre, or drops it. Also: values outside the server's ranges are not sent.

Runs calib.holes.js in node with a stub window (no browser).

    python tests/unit_holes_rekey.py
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


HARNESS = r"""
const fs = require('fs');
global.window = {};
global.document = { getElementById: () => null };
eval(fs.readFileSync(process.argv[2], 'utf8'));
const H = window.CalibHoles;
function circ(cx, cy, r){ const p = []; for(let k = 0; k < 36; k++){ const a = 2 * Math.PI * k / 36; p.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]); } return p; }
function cen(v, id){ const k = v.hole_ids.indexOf(id); return H.ringMeasure(v.holes[k]).c; }
const out = {};

// 1. A deleted hole's id given out again.
let v = { mm_per_px: 0.1, holes: [circ(100, 100, 20), circ(300, 100, 20), circ(500, 100, 20)], hole_ids: [2, 3, 4] };
v.hole_spec = { '4': { type: 'countersink', size: 'M5', from: 'near', c: cen(v, 4) } };
v.pins = [{ a: '3', b: '4', mm: 52, src: 'calipers', ca: cen(v, 3), cb: cen(v, 4) }];
out.before = { specs: H.specsFor(v), pins: H.pinsFor(v) };
v.holes = v.holes.slice(0, 2); v.hole_ids = [2, 3];
H.rekey(v);
out.deleted = { specs: H.specsFor(v), pins: H.pinsFor(v) };
v.holes.push(circ(900, 100, 10)); v.hole_ids = [2, 3, 4];
H.rekey(v);
out.reused = { specs: H.specsFor(v), pins: H.pinsFor(v) };

// 2. A re-trace with the same count, the holes back in another order (ids by position).
v = { mm_per_px: 0.1, holes: [circ(100, 100, 20), circ(300, 100, 30)], hole_ids: [7, 8] };
v.hole_spec = { '7': { type: 'clearance', size: 'M3', c: cen(v, 7) }, '8': { type: 'clearance', size: 'M5', c: cen(v, 8) } };
v.holes = [circ(300.5, 100, 30), circ(100.4, 100, 20)]; v.hole_ids = [7, 8];
H.rekey(v);
out.swapped = (H.specsFor(v) || []).map(s => s && s.size);

// 3. Four holes; a pin 1<->2 set; the re-trace hands the ids out rotated.
const P = [[100, 100], [300, 100], [300, 300], [100, 300]];
v = { mm_per_px: 0.1, holes: P.map(p => circ(p[0], p[1], 15)), hole_ids: [11, 12, 13, 14] };
v.pins = [{ a: '11', b: '12', mm: 20.1, src: 'calipers', ca: cen(v, 11), cb: cen(v, 12) }];
v.holes = [P[1], P[2], P[3], P[0]].map(p => circ(p[0] + 0.3, p[1], 15)); v.hole_ids = [11, 12, 13, 14];
H.rekey(v);
out.pinRot = H.pinsFor(v);

// 4. A re-trace with new ids: sizes and pins follow by centre.
v = { mm_per_px: 0.1, holes: [circ(100, 100, 20), circ(300, 100, 20)], hole_ids: [21, 22] };
v.hole_spec = { '22': { type: 'insert', size: 'M3', c: cen(v, 22) } };
v.pins = [{ a: '21', b: '22', mm: 20.5, ca: cen(v, 21), cb: cen(v, 22) }];
v.holes = [circ(300.8, 100, 20), circ(100.8, 100, 20)]; v.hole_ids = [31, 32];
H.rekey(v);
out.newIds = { specs: (H.specsFor(v) || []).map(s => s && s.size), pins: H.pinsFor(v), ca: v.pins[0].ca };

// 5. Nudged by hand by less than half its diameter: keeps its size, and the centre follows.
v = { mm_per_px: 0.1, holes: [circ(100, 100, 40)], hole_ids: [41] };
v.hole_spec = { '41': { type: 'clearance', size: 'M4', c: cen(v, 41) } };
v.holes = [circ(130, 100, 40)];
H.rekey(v);
out.nudged = { specs: (H.specsFor(v) || []).map(s => s && s.size), c: v.hole_spec['41'].c };

// 6. Out-of-range values (a job saved before the checks) are not sent.
v = { mm_per_px: 0.1, holes: [circ(100, 100, 20), circ(300, 100, 20)], hole_ids: [51, 52] };
v.hole_spec = { '51': { type: 'plain', d_mm: 0.2, depth_mm: 5000, slot: { dir: 'u', travel_mm: 250 }, c: cen(v, 51) } };
v.pins = [{ a: '51', b: '52', mm: 0.05 }];
out.range = { specs: H.specsFor(v), pins: H.pinsFor(v) };
out.parse = [H.parseLen('52.4'), H.parseLen('2.06 in'), H.parseLen('5.24 cm')];
console.log(JSON.stringify(out));
"""


def main():
    node = shutil.which("node")
    if not node:
        check("node is installed", False, "node not found")
        return
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="holes_rekey_"))
    js = tmp / "harness.js"
    js.write_text(HARNESS, encoding="utf-8")
    try:
        p = subprocess.run([node, str(js), str(ROOT / "assets" / "calib.holes.js")], capture_output=True,
                           text=True, timeout=60)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if p.returncode != 0:
        check("the harness ran", False, p.stderr[-800:])
        return
    o = json.loads(p.stdout.strip().splitlines()[-1])
    check("set up: hole 3 is a countersunk M5, 52 mm from hole 2",
          o["before"]["specs"][2]["size"] == "M5" and o["before"]["pins"] == [{"a": 1, "b": 2, "mm": 52, "src": "calipers"}],
          json.dumps(o["before"]))
    check("the hole deleted: its size and spacing are not used", o["deleted"] == {"specs": None, "pins": None},
          json.dumps(o["deleted"]))
    check("its id given to a new hole far away: the new hole takes over neither",
          o["reused"] == {"specs": None, "pins": None}, json.dumps(o["reused"]))
    check("a re-trace that swaps two ids: each size stays on its own hole (M5 on the hole at 300)",
          o["swapped"] == ["M5", "M3"], str(o["swapped"]))
    pr = o["pinRot"] or []
    check("a spacing between holes 1 and 2 stays on those holes when the ids rotate",
          len(pr) == 1 and sorted([pr[0]["a"], pr[0]["b"]]) == [0, 3], json.dumps(pr))
    ni = o["newIds"]
    check("a re-trace with new ids: the size and the spacing follow the holes by centre",
          ni["specs"] == ["M3", None] and ni["pins"] and sorted([ni["pins"][0]["a"], ni["pins"][0]["b"]]) == [0, 1]
          and abs(ni["ca"][0] - 100.8) < 0.01, json.dumps(ni))
    check("a hole nudged by hand keeps its size, and its stored centre follows",
          o["nudged"]["specs"] == ["M4"] and abs(o["nudged"]["c"][0] - 130) < 0.01, json.dumps(o["nudged"]))
    rs = o["range"]
    s0 = (rs["specs"] or [None])[0] or {}
    check("values outside the server's ranges are not sent (0.2 mm calipers, 5000 mm depth, 250 mm travel, 0.05 mm spacing)",
          s0.get("d_mm") is None and s0.get("depth_mm") is None and s0.get("slot") is None and rs["pins"] is None,
          json.dumps(rs))
    check("a bare spacing is millimetres; with a unit it is converted",
          o["parse"][0] == 52.4 and abs(o["parse"][1] - 52.324) < 1e-9 and abs(o["parse"][2] - 52.4) < 1e-9, str(o["parse"]))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # pragma: no cover
        check("unit_holes_rekey ran to the end", False, repr(e))
    print()
    print("UNIT_RESULT:", "PASS" if not _failures else "FAIL")
    sys.exit(1 if _failures else 0)
