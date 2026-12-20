"""Intake: the customer photo guide, emailed-photo triage, and the job log's report.

  - photo_info 'downsized': a photo with no camera data at all (no make, model, date, lens,
    focal length) and 2048 px or less on its long side is a copy squeezed by email or
    messages; the upload status says so and asks for the original. A photo with its EXIF, a
    full-size one, and one from CamScan's own camera are not called out. 'provenance'
    (exif: full | partial | none, long_side_px) is in the photo info and the upload log.
  - GET /guide: a 200, self-contained HTML page with the key sections (ruler flat on the
    face, straight on, hole close-ups, the rubbing method, what to measure, send originals,
    the printable markers), print styles, and no outside files.
  - tools/job_report.py on a synthetic diagnostics file: per job type, jobs, median Fusion
    minutes, test parts, first-fit rate, still-needed items; the Real size error by scale
    method; the page's and the server's copy of one event count once.

    python tests/unit_intake.py
"""
import base64
import json
import os
import pathlib
import re
import struct
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
_failures = []


def check(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


# ---- synthetic JPEGs, with or without EXIF ---------------------------------------------
def _exif_app1(ifd0):
    """A big-endian TIFF with one IFD of ASCII tags: [(tag, str)]."""
    n = len(ifd0)
    data_at = 8 + 2 + 12 * n + 4
    entries, blob = b"", b""
    for tag, val in sorted(ifd0):
        raw = val.encode() + b"\x00"
        if len(raw) <= 4:
            entries += struct.pack(">HHI", tag, 2, len(raw)) + raw.ljust(4, b"\x00")
        else:
            entries += struct.pack(">HHII", tag, 2, len(raw), data_at + len(blob))
            blob += raw
    tiff = b"MM\x00*" + struct.pack(">I", 8) + struct.pack(">H", n) + entries + b"\x00\x00\x00\x00" + blob
    payload = b"Exif\x00\x00" + tiff
    return b"\xFF\xE1" + struct.pack(">H", len(payload) + 2) + payload


def _jpeg(segments=()):
    import cv2
    import numpy as np
    ok, enc = cv2.imencode(".jpg", np.full((16, 16, 3), 180, np.uint8))
    b = enc.tobytes()
    return b[:2] + b"".join(segments) + b[2:]


def _comment(obj):
    p = b"camscan:" + json.dumps(obj).encode()
    return b"\xFF\xFE" + struct.pack(">H", len(p) + 2) + p


def test_downsized():
    import photo_info as pi
    # "full": make, model and DateTimeOriginal (0x9003, written straight into IFD0 here; the
    # reader takes IFD0 and the Exif IFD alike).
    full = [(0x010F, "Apple"), (0x0110, "iPhone 15"), (0x9003, "2026:11:20 14:03:07")]

    def codes(info):
        return [w["code"] for w in info["warnings"]]

    bare = pi.photo_info(_jpeg(), 1600, 1200)
    check("no EXIF, 1600 px long side: downsized, provenance none",
          "downsized" in codes(bare) and bare["provenance"] == {"exif": "none", "long_side_px": 1600},
          f"{codes(bare)} {bare['provenance']}")
    txt = next((w["text"] for w in bare["warnings"] if w["code"] == "downsized"), "")
    check("the downsized text says why and asks for the original",
          "original" in txt and "1600 px" in txt and "Actual size" in txt, txt)
    check("exactly 2048 px counts; 2049 px does not",
          "downsized" in codes(pi.photo_info(_jpeg(), 2048, 1536))
          and "downsized" not in codes(pi.photo_info(_jpeg(), 2049, 1536)))
    big = pi.photo_info(_jpeg(), 4032, 3024)
    check("no EXIF but full size (4032 px): not downsized", "downsized" not in codes(big)
          and big["provenance"]["exif"] == "none" and big["provenance"]["long_side_px"] == 4032, str(big["provenance"]))
    portrait = pi.photo_info(_jpeg(), 900, 1600)
    check("the long side is the longer of the two (portrait)", portrait["provenance"]["long_side_px"] == 1600
          and "downsized" in codes(portrait))
    withexif = pi.photo_info(_jpeg([_exif_app1(full)]), 1600, 1200)
    check("make, model and date present: provenance full, not downsized",
          withexif["provenance"]["exif"] == "full" and "downsized" not in codes(withexif),
          f"{withexif['provenance']} {codes(withexif)} taken={withexif['taken']}")
    make_only = pi.photo_info(_jpeg([_exif_app1([(0x010F, "Google")])]), 1600, 1200)
    check("make only: provenance partial, not downsized",
          make_only["provenance"]["exif"] == "partial" and "downsized" not in codes(make_only), str(make_only["provenance"]))
    software_only = pi.photo_info(_jpeg([_exif_app1([(0x0131, "Some Editor")])]), 1600, 1200)
    check("an editor's name alone is not camera data: still downsized",
          "downsized" in codes(software_only) and software_only["provenance"]["exif"] == "none")
    cam = pi.photo_info(_jpeg([_comment({"v": 1, "g": [0, 0, 1], "t": "2026-12-01T10:00:00Z"})]), 1920, 1440)
    check("CamScan's own camera (no EXIF, a comment): not downsized", "downsized" not in codes(cam), str(codes(cam)))
    png = pi.photo_info(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40, 1200, 900)
    check("a small PNG (a screenshot) counts as a squeezed copy too", "downsized" in codes(png))
    nodims = pi.photo_info(_jpeg(), 0, 0)
    check("unknown size: no warning, long side None", "downsized" not in codes(nodims)
          and nodims["provenance"]["long_side_px"] is None)
    junk = [pi.photo_info(j, w, h) for j, w, h in ((b"", 10, 10), (b"\xFF\xD8", 3000, 10), (None, 5, 5), (b"x" * 99, "a", None))]
    check("junk never raises and always has provenance", all(isinstance(o, dict) and "provenance" in o for o in junk))
    s = pi.summary(bare)
    check("the log summary carries provenance and the warning codes",
          s.get("provenance") == {"exif": "none", "long_side_px": 1600} and "downsized" in s.get("warn", []), str(s))


def test_upload_status():
    import cv2
    import numpy as np
    import app as _app
    import event_log
    d = tempfile.mkdtemp(prefix="intake-")
    old_up, old_dir, old_file = _app.UPLOAD_DIR, event_log.LOG_DIR, event_log.LOG_FILE
    _app.UPLOAD_DIR = os.path.join(d, "uploads")
    event_log.LOG_DIR, event_log.LOG_FILE = d, os.path.join(d, "events.jsonl")
    try:
        img = np.full((600, 800, 3), 200, np.uint8)
        cv2.rectangle(img, (250, 200), (550, 400), (60, 60, 60), -1)
        ok, enc = cv2.imencode(".jpg", img)
        url = "data:image/jpeg;base64," + base64.b64encode(enc.tobytes()).decode()
        with _app.server.test_request_context("/"):
            r = _app.on_upload(url, "emailed.jpg")
        status, banner = str(r[0]), str(r[4])
        check("the upload status says the photo is a squeezed copy and asks for the original",
              "squeezed copy" in status and "original" in status and "squeezed copy" in banner, status[:300])
        check("…and does not also say 'no camera data' twice", "chat apps strip it" not in status)
        lines = [json.loads(x) for x in open(event_log.LOG_FILE, encoding="utf-8") if x.strip()]
        up = [x for x in lines if x.get("kind") == "upload"]
        check("the upload log has provenance", bool(up) and up[-1].get("provenance") == {"exif": "none", "long_side_px": 800}
              and "downsized" in ((up[-1].get("photo") or {}).get("warn") or []), json.dumps(up[-1] if up else None)[:300])
        big = cv2.resize(img, (2400, 1800))
        ok, enc = cv2.imencode(".jpg", big)
        with _app.server.test_request_context("/"):
            r2 = _app.on_upload("data:image/jpeg;base64," + base64.b64encode(enc.tobytes()).decode(), "big.jpg")
        check("a full-size photo without EXIF is not called squeezed", "squeezed copy" not in str(r2[0]), str(r2[0])[:200])
    finally:
        _app.UPLOAD_DIR = old_up
        event_log.LOG_DIR, event_log.LOG_FILE = old_dir, old_file


def test_guide():
    import app as _app
    cli = _app.server.test_client()
    r = cli.get("/guide")
    body = r.get_data(as_text=True)
    check("/guide is a 200 HTML page", r.status_code == 200 and r.mimetype == "text/html" and body.lstrip().startswith("<!doctype html>"),
          f"{r.status_code} {r.mimetype}")
    want = {"flat": "FLAT against the face", "straight": "parallel to the face", "holes": "each mounting hole",
            "rubbing": "pencil", "measure": "centre to centre", "originals": "Actual Size", "markers": "100% / actual size"}
    missing = [k for k, w in want.items() if f'id="{k}"' not in body or w.lower() not in body.lower()]
    check("the guide has every key section", not missing, f"missing {missing}")
    check("the guide has print styles and a phone viewport", "@media print" in body and 'name="viewport"' in body)
    check("the guide has inline sketches", body.count("<svg") >= 5)
    ext = re.findall(r'(?:src|href)\s*=\s*"(?:https?:)?//', body) + re.findall(r"<link\b|<script\s+src|@import|url\(", body)
    check("the guide loads no outside files", not ext, str(ext[:3]))
    marks = re.findall(r'href="markers/([^"]+)"', body)
    check("the guide links the printable marker sheets, and they exist",
          len(marks) >= 2 and all((ROOT / "markers" / m).is_file() for m in marks), str(marks))
    check("…and they are served", all(cli.get("/markers/" + m).status_code == 200 for m in marks))
    check("no app or model names in the guide", "camscan" not in re.sub(r'markers/camscan-[a-z0-9-]+\.svg', "", body).lower())


def _diag():
    """A synthetic diagnostics file: 4 jobs, fit outcomes, truth checks, with the server's
    copy of the page events too (as Download diagnostics saves them)."""
    page = [
        {"t": "2026-12-01T10:00:00.000Z", "kind": "photo", "job_id": "job-a"},
        {"t": "2026-12-01T10:05:00.000Z", "kind": "truth", "job_id": "job-a", "scale": "line", "err_pct": 1.0, "within": True,
         "measured_mm": 50.5, "what": "length"},
        {"t": "2026-12-01T10:06:00.000Z", "kind": "truth", "job_id": "job-a", "scale": "line", "err_pct": -3.0, "within": False,
         "measured_mm": 48.5, "what": "length"},
        {"t": "2026-12-01T10:07:00.000Z", "kind": "truth", "job_id": "job-a", "scale": "marker", "err_pct": 0.5, "within": True,
         "measured_mm": 30.1, "what": "diameter"},
        {"t": "2026-12-01T10:08:00.000Z", "kind": "truth_part", "job_id": "job-a", "err_pct": [1.0, -2.0, None], "built_mm": [101, 49, 20]},
        {"t": "2026-12-01T11:00:00.000Z", "kind": "job_done", "job_id": "job-a", "job_type": "Bracket", "fusion_min": 10,
         "test_parts": 0, "still_needed": ["fillets"], "note": None},
        {"t": "2026-12-01T11:01:00.000Z", "kind": "fit_outcome", "job_id": "job-a", "interface": "mounting holes", "result": "fits"},
        {"t": "2026-12-02T11:00:00.000Z", "kind": "job_done", "job_id": "job-b", "job_type": "bracket", "fusion_min": 30,
         "test_parts": 2, "still_needed": ["holes", "fillets"], "note": "x"},
        {"t": "2026-12-02T11:02:00.000Z", "kind": "fit_outcome", "job_id": "job-b", "interface": "mounting holes", "result": "tight"},
        {"t": "2026-12-02T11:03:00.000Z", "kind": "fit_outcome", "job_id": "job-b", "interface": "mounting holes", "result": "fits"},
        {"t": "2026-12-03T11:00:00.000Z", "kind": "job_done", "job_id": "job-c", "job_type": "cover", "fusion_min": 5,
         "test_parts": 1, "still_needed": [], "note": None},
        # job-a logged again later (a correction): the last one counts
        {"t": "2026-12-04T09:00:00.000Z", "kind": "job_done", "job_id": "job-a", "job_type": "bracket", "fusion_min": 12,
         "test_parts": 0, "still_needed": ["fillets", "bosses"], "note": None},
        {"t": "2026-12-04T09:30:00.000Z", "kind": "job_done", "job_id": "job-d", "job_type": "bracket", "fusion_min": None,
         "test_parts": None, "still_needed": "junk", "note": None},
    ]
    server = [dict({k: v for k, v in e.items() if k != "t"}, t="2026-12-04T10:00:00", src="page", page_t=e["t"]) for e in page]
    server.append({"t": "2026-12-04T10:00:01", "src": "server", "kind": "upload", "provenance": {"exif": "none"}})
    return {"kind": "camscan.diagnostics", "version": 1, "page_events": page, "server_events": server}


def test_job_report():
    import job_report as jr
    d = tempfile.mkdtemp(prefix="intake-rep-")
    p1 = os.path.join(d, "diag1.json")
    json.dump(_diag(), open(p1, "w"))
    p2 = os.path.join(d, "diag2.json")                 # the same run downloaded twice
    json.dump(_diag(), open(p2, "w"))
    p3 = os.path.join(d, "events.jsonl")               # and the server's own log
    with open(p3, "w") as f:
        for e in _diag()["server_events"]:
            f.write(json.dumps(e) + "\n")
        f.write("not json\n")
    p4 = os.path.join(d, "junk.json")
    open(p4, "w").write("{]")
    warns = []
    evs = jr.load_events([p1, p2, p3, p4, os.path.join(d, "missing.json")], warn=warns.append)
    r = jr.report(evs)
    rows = {w["job_type"]: w for w in r["by_type"]}
    br = rows.get("bracket") or {}
    check("job_report: each event once, the last job_done per job counts", r["jobs"] == 4 and br.get("jobs") == 3,
          f"jobs={r['jobs']} bracket={br.get('jobs')} events={r['events']}")
    check("job_report: median Fusion minutes and test parts", br.get("median_fusion_min") == 21 and br.get("fusion_n") == 2
          and br.get("test_parts") == {"0": 1, "1": 0, "2+": 1} and br.get("test_parts_mean") == 1.0, json.dumps(br))
    check("job_report: first-fit rate (job-b was tight first)", br.get("first_fit_rate") == 0.5 and br.get("fit_reported") == 2,
          str(br.get("first_fit_rate")))
    check("job_report: most common still-needed items", br.get("still_needed", [])[:1] == [("fillets", 2)]
          and ("bosses", 1) in br.get("still_needed", []) and ("holes", 1) in br.get("still_needed", [])
          and len(br.get("still_needed", [])) == 3, str(br.get("still_needed")))
    check("job_report: an ALL row", rows.get("ALL", {}).get("jobs") == 4 and rows.get("cover", {}).get("jobs") == 1)
    ts = {t["scale"]: t for t in r["truth_by_scale"]}
    check("job_report: Real size error by scale method", ts.get("line", {}).get("n") == 2
          and ts["line"]["median_abs_err_pct"] == 2.0 and ts["line"]["mean_err_pct"] == -1.0
          and ts["line"]["within_pm_rate"] == 0.5 and ts.get("marker", {}).get("n") == 1, json.dumps(r["truth_by_scale"]))
    check("job_report: the built part against the real one", r["truth_part"]["n"] == 1 and r["truth_part"]["axes"] == 2
          and r["truth_part"]["median_abs_err_pct"] == 1.5, json.dumps(r["truth_part"]))
    check("job_report: unreadable files are skipped with a word", len(warns) == 2, str(warns))
    txt = jr.format_report(r)
    check("job_report: prints a table", "bracket" in txt and "first fit" in txt and "line" in txt, txt[:200])
    empty = jr.format_report(jr.report([]))
    check("job_report: an empty log says what to do", "Job done" in empty, empty)


def main():
    for t in (test_downsized, test_guide, test_job_report, test_upload_status):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(t.__name__ + " ran", False, repr(e))
    print()
    print("UNIT_RESULT: " + ("PASS" if not _failures else f"FAIL ({len(_failures)}: {', '.join(_failures)})"))
    return 0 if not _failures else 1


if __name__ == "__main__":
    sys.exit(main())
