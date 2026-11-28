"""Diagnostics log: one JSON line per event — a trace, a tidy, a 3D build, a calibration —
so a run on real photos can be read back afterwards: what was asked, what came out, how
long it took, and what was refused and why.

Never photos, file names or anything typed as a brief: sizes, counts, scores, timings and
the app's own messages. The page keeps its own log too (calib.log.js); its events are posted
here, and Settings → Download diagnostics saves both, with a summary of the job, as one file.

    logs/camscan-events.jsonl     (CAMSCAN_LOG_DIR to move it; CAMSCAN_LOG=0 to turn it off)

The file is capped (CAMSCAN_LOG_MAX_BYTES, default 5 MB): past that it moves to .1 and a
new one starts, so two files at most.
"""
import json
import os
import threading
import time
from typing import Any, Dict, List

LOG_DIR = os.getenv("CAMSCAN_LOG_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
LOG_FILE = os.path.join(LOG_DIR, "camscan-events.jsonl")
MAX_BYTES = int(os.getenv("CAMSCAN_LOG_MAX_BYTES", 5 * 1024 * 1024))
ENABLED = os.getenv("CAMSCAN_LOG", "1") != "0"
_lock = threading.Lock()

_MAX_STR = 400
_MAX_LIST = 60
_MAX_DEPTH = 5


def _clean(v: Any, depth: int = 0) -> Any:
    """JSON-safe, small: strings cut, lists capped, floats rounded, depth limited."""
    if depth > _MAX_DEPTH:
        return None
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return round(v, 4) if v == v and abs(v) != float("inf") else None
    if isinstance(v, str):
        return v[:_MAX_STR]
    if isinstance(v, dict):
        return {str(k)[:60]: _clean(x, depth + 1) for k, x in list(v.items())[:_MAX_LIST]}
    if isinstance(v, (list, tuple)):
        return [_clean(x, depth + 1) for x in list(v)[:_MAX_LIST]]
    try:                                      # numpy numbers and the like
        return _clean(v.item(), depth)
    except Exception:
        return str(v)[:_MAX_STR]


def log_event(kind: str, **fields: Any) -> None:
    """Append one event. Never raises: a log that cannot be written costs nothing."""
    if not ENABLED:
        return
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()), "src": fields.pop("src", "server"),
           "kind": str(kind)[:40]}
    rec.update(_clean(fields))
    try:
        line = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        with _lock:
            os.makedirs(LOG_DIR, exist_ok=True)
            try:
                if os.path.getsize(LOG_FILE) > MAX_BYTES:
                    os.replace(LOG_FILE, LOG_FILE + ".1")
            except OSError:
                pass
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def recent(n: int = 1000) -> List[Dict[str, Any]]:
    """The last n events (from the current file, then the rotated one if needed)."""
    out: List[Dict[str, Any]] = []
    for path in (LOG_FILE, LOG_FILE + ".1"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            continue
        chunk = []
        for ln in lines[-(n - len(out)):]:
            try:
                chunk.append(json.loads(ln))
            except ValueError:
                continue
        out = chunk + out
        if len(out) >= n:
            break
    return out[-n:]


class Timer:
    """ms since it was made: `t = Timer(); ...; log_event(..., ms=t.ms())`."""

    def __init__(self):
        self.t0 = time.perf_counter()

    def ms(self) -> int:
        return int(round((time.perf_counter() - self.t0) * 1000))
