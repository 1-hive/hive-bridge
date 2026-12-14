"""Liveness the outside can check, and state files one bad line can't stop (v0.5.61).

- Heartbeat: a long-running process (the bridge, the Floor) rewrites one JSON file, atomically, every pass of its
  loop: when, which process and version, and per step when it last worked and how it last failed. A watchdog that
  reads it alarms on a file gone stale (the process is stuck or dead) or a step failing on end. Format: README,
  "Liveness". Past silent outages: a digest exception froze the bridge's loop for 38 hours (2026-11-20), one bad line
  failed the Floor's sample trim every minute for two weeks (2026-11-22 to 12-05); nobody was told.
- read_jsonl: a log's rows, skipping a line that isn't a JSON object (a write cut short, two run together) instead of
  failing the step that reads it every time; the skips are counted (BAD_LINES, in the heartbeat).
- write_json: a temp file in the same folder, flushed, then renamed over the file: a reader sees the old file or the
  new one, never half of one, and two writers never share a temp file.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = 1
BAD_LINES: dict[str, int] = {}   # a log's file name -> lines skipped on its last read (only logs with any)


def iso(t: float | None) -> str | None:
    """Epoch seconds as UTC ISO 8601 ("2026-12-09T08:00:00Z"); None stays None."""
    if not t:
        return None
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def write_json(path: Path | str, obj, indent: int | None = None) -> None:
    """Write JSON atomically. The temp file is created with the usual umask, so the file's readers (the Floor reads
    the bridge's files as another user) keep reading it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o666)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f, indent=indent)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def read_jsonl(path: Path | str, tail_bytes: int | None = None) -> list[dict]:
    """The JSON objects of a JSONL file, in order; [] when there's no file. A line that isn't a JSON object is
    skipped and counted in BAD_LINES[file name]. With tail_bytes, only the file's last that many bytes (the first,
    likely partial, line dropped). Other errors reading the file (permissions) raise, so they show."""
    path = Path(path)
    try:
        with path.open("rb") as f:
            size = f.seek(0, os.SEEK_END)
            start = max(0, size - tail_bytes) if tail_bytes else 0
            f.seek(start)
            lines = f.read().decode(errors="replace").splitlines()
    except FileNotFoundError:
        BAD_LINES.pop(path.name, None)
        return []
    if start:
        lines = lines[1:]
    rows, bad = [], 0
    for line in lines:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            r = None
        if isinstance(r, dict):
            rows.append(r)
        else:
            bad += 1
    if bad:
        BAD_LINES[path.name] = bad
    else:
        BAD_LINES.pop(path.name, None)
    return rows


def version(where: Path = HERE) -> str:
    """The checkout's tag ("v0.5.61"; "v0.5.61-2-gabc1234" past it), "unknown" when git can't say. Deployments run
    from a clean checkout at their pinned tag (1-hive deploy/lib.sh, proto-hive deploy/up.sh)."""
    try:
        r = subprocess.run(["git", "-c", f"safe.directory={where}", "-C", str(where), "describe", "--tags", "--always"],
                           capture_output=True, text=True, timeout=10)
        out = r.stdout.strip() if r.returncode == 0 else ""
        return out or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


class Heartbeat:
    """A process's heartbeat file. Steps report ok() or fail(); write() rewrites the file. Thread-safe."""

    def __init__(self, path: Path | str, process: str, hive: str):
        self.path, self.process, self.hive = Path(path), process, hive
        self.started = time.time()
        self.version = version()
        self.steps: dict[str, dict] = {}
        self.lock = threading.Lock()

    def _step(self, name: str, every: float | None) -> dict:
        s = self.steps.setdefault(name, {"last_ok": None, "last_error": None, "last_error_at": None,
                                         "consecutive_failures": 0, "every_s": None})
        if every is not None:
            s["every_s"] = int(every)
        return s

    def ok(self, name: str, every: float | None = None) -> None:
        with self.lock:
            s = self._step(name, every)
            s["last_ok"], s["consecutive_failures"] = iso(time.time()), 0

    def fail(self, name: str, error: str, every: float | None = None) -> None:
        with self.lock:
            s = self._step(name, every)
            s["last_error"], s["last_error_at"] = str(error)[:500], iso(time.time())
            s["consecutive_failures"] += 1

    def doc(self, **extra) -> dict:
        with self.lock:
            steps = {k: dict(v) for k, v in self.steps.items()}
        return {"schema": SCHEMA, "process": self.process, "hive": self.hive, "at": iso(time.time()),
                "started_at": iso(self.started), "pid": os.getpid(), "version": self.version, "steps": steps,
                "bad_lines": dict(BAD_LINES), **extra}

    def write(self, **extra) -> str | None:
        """Rewrite the file; the error as text if it couldn't be (never raises: the loop goes on)."""
        try:
            write_json(self.path, self.doc(**extra), indent=1)
            return None
        except Exception as e:
            return f"{type(e).__name__}: {e}"
