"""Where the time still goes, from the job log.

Reads one or more downloaded diagnostics files (Settings -> 🧾 Download diagnostics, made by
assets/calib.log.js: { kind: 'camscan.diagnostics', page_events: [...], server_events: [...] })
and/or the server's own log (logs/camscan-events.jsonl, event_log.py), and prints, per job type:

  * jobs                     how many 'job_done' events (the last one per job_id counts)
  * median Fusion minutes    the minutes still spent in Fusion after CamScan
  * test parts sent          the mean, and how many jobs sent 0, 1 or 2+
  * first-fit rate           of the jobs with a 'fit_outcome', the share where every interface
                             fitted the first time it was reported (none tight, loose or reprinted)
  * still needed by hand     the most common items ticked (holes, bosses, fillets, ...)

and the Real size (truth) error summary: each '✓ Real size' check ('truth', a length or a hole
against calipers or a tape) grouped by how its photo was scaled (line, rect, squared, marker),
and the built part against the real one ('truth_part').

The same events often come twice (the page's own copy and the server's copy of it, or two
downloads in a row); each is counted once.

    python tools/job_report.py camscan-diagnostics-*.json [logs/camscan-events.jsonl] [--json]
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from typing import Any, Dict, Iterable, List, Optional

FIT_RESULTS = ("fits", "tight", "loose", "reprinted")


def _events_of(doc: Any) -> List[Dict[str, Any]]:
    """The page's events out of one parsed file: a diagnostics file, a list of events, or a
    single event. Server records of page events (src 'page') keep the page's time in page_t."""
    out: List[Dict[str, Any]] = []
    if isinstance(doc, dict) and (doc.get("kind") == "camscan.diagnostics" or "page_events" in doc):
        for e in doc.get("page_events") or []:
            if isinstance(e, dict):
                out.append(dict(e, _src="page"))
        se = doc.get("server_events")
        if isinstance(se, list):
            out.extend(_events_of(se))
        return out
    if isinstance(doc, list):
        for e in doc:
            if isinstance(e, dict) and isinstance(e.get("kind"), str):
                if e.get("src") == "page":
                    out.append(dict(e, t=e.get("page_t") or e.get("t"), _src="page"))
                else:
                    out.append(dict(e, _src=e.get("src") or "server"))
        return out
    if isinstance(doc, dict) and isinstance(doc.get("kind"), str):
        return _events_of([doc])
    return out


def load_events(paths: Iterable[str], warn=None) -> List[Dict[str, Any]]:
    """Every event in the files, once each, oldest first."""
    evs: List[Dict[str, Any]] = []
    for p in paths:
        try:
            with open(p, "r", encoding="utf-8") as f:
                txt = f.read()
        except OSError as e:
            if warn:
                warn(f"skipped {p}: {e}")
            continue
        try:
            evs.extend(_events_of(json.loads(txt)))
            continue
        except ValueError:
            pass
        lines = []                                   # a .jsonl log: one event per line
        for ln in txt.splitlines():
            try:
                lines.append(json.loads(ln))
            except ValueError:
                continue
        if not lines and warn:
            warn(f"skipped {p}: not a diagnostics file or an event log")
        evs.extend(_events_of(lines))
    return dedupe(evs)


def _key(e: Dict[str, Any]):
    return (str(e.get("t") or ""), e.get("kind"), e.get("job_id"), e.get("interface"), e.get("what"),
            json.dumps(e.get("measured_mm")), json.dumps(e.get("built_mm")))


def dedupe(evs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen, out = set(), []
    for e in evs:
        k = _key(e)
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    out.sort(key=lambda e: str(e.get("t") or ""))
    return out


def _num(v, lo=None, hi=None) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float("inf"), float("-inf")) or (lo is not None and f < lo) or (hi is not None and f > hi):
        return None
    return f


def _median(xs: List[float]) -> Optional[float]:
    return round(statistics.median(xs), 2) if xs else None


def report(evs: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The summary as a dict (see the module docstring)."""
    jobs: Dict[str, Dict[str, Any]] = {}
    for e in evs:
        if e.get("kind") != "job_done":
            continue
        jid = e.get("job_id") or ("no-id@" + str(e.get("t")))
        jobs[jid] = e                                 # oldest first: the last one wins
    fits: Dict[str, Dict[str, List[str]]] = defaultdict(lambda: defaultdict(list))
    for e in evs:
        if e.get("kind") == "fit_outcome" and e.get("result") in FIT_RESULTS and e.get("job_id"):
            iface = str(e.get("interface") or "part").strip().lower() or "part"
            fits[e["job_id"]][iface].append(e["result"])

    def first_fit(jid: str) -> Optional[bool]:
        f = fits.get(jid)
        if not f:
            return None
        return all(rs[0] == "fits" for rs in f.values()) and not any("reprinted" in rs for rs in f.values())

    groups: Dict[str, List[str]] = defaultdict(list)
    for jid, e in jobs.items():
        jt = str(e.get("job_type") or "other").strip().lower()[:40] or "other"
        groups[jt].append(jid)
    rows = []
    for jt, ids in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])) + [("ALL", list(jobs))]:
        if not ids:
            continue
        mins = [m for m in (_num(jobs[j].get("fusion_min"), 0, 1440) for j in ids) if m is not None]
        tps = [int(t) for t in (_num(jobs[j].get("test_parts"), 0, 99) for j in ids) if t is not None]
        ff = [r for r in (first_fit(j) for j in ids) if r is not None]
        need = Counter(n[:40] for j in ids for n in (jobs[j].get("still_needed") if isinstance(jobs[j].get("still_needed"), list) else [])
                       if isinstance(n, str) and n)
        rows.append({"job_type": jt, "jobs": len(ids), "median_fusion_min": _median(mins), "fusion_n": len(mins),
                     "test_parts_mean": round(sum(min(t, 2) for t in tps) / len(tps), 2) if tps else None,
                     "test_parts": {"0": sum(1 for t in tps if t == 0), "1": sum(1 for t in tps if t == 1),
                                    "2+": sum(1 for t in tps if t >= 2)},
                     "first_fit_rate": round(sum(ff) / len(ff), 3) if ff else None, "fit_reported": len(ff),
                     "still_needed": need.most_common(4)})

    by_scale: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for e in evs:
        if e.get("kind") == "truth" and _num(e.get("err_pct")) is not None:
            by_scale[str(e.get("scale") or "unknown")].append(e)
    truth = []
    for sc, es in sorted(by_scale.items()):
        errs = [_num(x.get("err_pct")) for x in es]
        within = [x.get("within") for x in es if isinstance(x.get("within"), bool)]
        truth.append({"scale": sc, "n": len(es), "median_abs_err_pct": _median([abs(v) for v in errs]),
                      "mean_err_pct": round(sum(errs) / len(errs), 2), "max_abs_err_pct": round(max(abs(v) for v in errs), 2),
                      "within_pm_rate": round(sum(within) / len(within), 3) if within else None})
    part_errs = [abs(v) for e in evs if e.get("kind") == "truth_part"
                 for v in (_num(x) for x in (e.get("err_pct") or []) if x is not None) if v is not None]
    n_part = sum(1 for e in evs if e.get("kind") == "truth_part")
    return {"jobs": len(jobs), "by_type": rows, "truth_by_scale": truth,
            "truth_part": {"n": n_part, "axes": len(part_errs), "median_abs_err_pct": _median(part_errs),
                           "max_abs_err_pct": round(max(part_errs), 2) if part_errs else None},
            "events": len(evs)}


def _f(v, unit="") -> str:
    return "-" if v is None else f"{v:g}{unit}"


def format_report(r: Dict[str, Any]) -> str:
    out = [f"Job log: {r['jobs']} job(s) from {r['events']} event(s)", ""]
    if r["by_type"]:
        out.append(f"{'job type':<14}{'jobs':>5}{'Fusion min':>12}{'test parts':>12}  {'0/1/2+':<9}{'first fit':>10}  still needed by hand")
        for w in r["by_type"]:
            tp = w["test_parts"]
            ff = "-" if w["first_fit_rate"] is None else f"{round(100 * w['first_fit_rate'])}% of {w['fit_reported']}"
            need = ", ".join(f"{n} ({c})" for n, c in w["still_needed"]) or "-"
            out.append(f"{w['job_type'][:13]:<14}{w['jobs']:>5}{_f(w['median_fusion_min']):>12}{_f(w['test_parts_mean']):>12}  "
                       f"{tp['0']}/{tp['1']}/{tp['2+']:<5}{ff:>10}  {need}")
    else:
        out.append("No 'job_done' events yet: press ✅ Job done in the 3D part when a job is finished.")
    out += ["", "Real size checks (error against calipers or a tape), by how the photo was scaled:"]
    if r["truth_by_scale"]:
        out.append(f"{'scale':<10}{'n':>4}{'median |err|':>14}{'mean err':>10}{'max |err|':>11}{'inside ±':>10}")
        for t in r["truth_by_scale"]:
            wr = "-" if t["within_pm_rate"] is None else f"{round(100 * t['within_pm_rate'])}%"
            out.append(f"{t['scale'][:9]:<10}{t['n']:>4}{_f(t['median_abs_err_pct'], '%'):>14}{_f(t['mean_err_pct'], '%'):>10}"
                       f"{_f(t['max_abs_err_pct'], '%'):>11}{wr:>10}")
    else:
        out.append("  none")
    tp = r["truth_part"]
    if tp["n"]:
        out.append(f"Built part against the real one: {tp['n']} check(s), {tp['axes']} size(s), median |err| "
                   f"{_f(tp['median_abs_err_pct'], '%')}, worst {_f(tp['max_abs_err_pct'], '%')}")
    return "\n".join(out)


def main(argv: List[str]) -> int:
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__.strip())
        return 2
    evs = load_events(paths, warn=lambda m: print(m, file=sys.stderr))
    r = report(evs)
    if "--json" in argv:
        print(json.dumps(r, indent=1))
    else:
        print(format_report(r))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
