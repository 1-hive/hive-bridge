#!/usr/bin/env python3
"""Liveness the outside can check (v0.5.61; README, "Liveness"), and state files one bad line can't stop.

- liveness.read_jsonl skips a line that isn't a JSON object (and counts it), reads a file's tail, and gives [] when
  there's no file; write_json writes atomically, with the usual umask (the Floor reads the bridge's files).
- The bridge's heartbeat (HIVE_WORK_DIR/.telegram/heartbeat.json): at, pid, version, each loop step's last_ok,
  last_error, last_error_at, consecutive_failures (every_s), and the digest's last_sent_at and next_due_at.
- A step that fails counts up, its error kept; one that works again resets the count, keeping the last error.
- The digest with the record unreachable is a failed step (tried again in 10 minutes, shown in the heartbeat).
- The sweeper log's bad line no longer fails every digest; prs.json unreadable fails auto-merge (it used to merge
  nothing, quietly), one bad entry in it doesn't stop the others; state.json unreadable is kept aside and said.
- The Floor's heartbeat (FLOOR_STATE_DIR/heartbeat.json): record and http steps from heartbeat_loop; its
  cos_turns skips a bad line instead of dropping every turn after it.

    python3 tests/liveness_test.py
"""
from __future__ import annotations

import ast
import datetime as dt
import http.server
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import liveness as lv  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def iso_age(s: str) -> float:
    return time.time() - dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def test_reader_writer() -> None:
    f = TMP / "log.jsonl"
    assert lv.read_jsonl(f) == [] and "log.jsonl" not in lv.BAD_LINES, "no file: nothing, not an error"
    f.write_text('{"a": 1}\n{"a": 2\n\n[1, 2]\n"x"\n{"a": 3}{"a": 4}\n{"a": 5}\n')
    assert lv.read_jsonl(f) == [{"a": 1}, {"a": 5}]
    assert lv.BAD_LINES["log.jsonl"] == 4, lv.BAD_LINES
    f.write_text('{"a": 1}\n')
    assert lv.read_jsonl(f) == [{"a": 1}] and "log.jsonl" not in lv.BAD_LINES, "a clean read clears the count"
    f.write_text("".join(json.dumps({"i": i, "pad": "x" * 50}) + "\n" for i in range(100)))
    tail = lv.read_jsonl(f, tail_bytes=300)
    assert tail and tail[-1]["i"] == 99 and all(isinstance(r, dict) for r in tail), tail
    assert "log.jsonl" not in lv.BAD_LINES, "the tail's cut-off first line isn't counted as bad"
    j = TMP / "sub" / "x.json"
    old = os.umask(0o022)
    try:
        lv.write_json(j, {"a": 1})
    finally:
        os.umask(old)
    assert json.loads(j.read_text()) == {"a": 1} and (j.stat().st_mode & 0o777) == 0o644, oct(j.stat().st_mode)
    lv.write_json(j, {"a": 2})
    assert json.loads(j.read_text()) == {"a": 2} and [p.name for p in j.parent.iterdir()] == ["x.json"], "no temp left"
    try:
        lv.write_json(j, {"bad": object()})
    except TypeError:
        pass
    assert json.loads(j.read_text()) == {"a": 2} and [p.name for p in j.parent.iterdir()] == ["x.json"], \
        "a failed write leaves the old file whole and no temp file"
    assert lv.iso(0) is None and lv.iso(1_800_000_000) == "2027-01-15T08:00:00Z"
    assert lv.version().startswith("v"), "this checkout's tag: " + lv.version()


def load_bridge():
    cfg, work = TMP / "cfg", TMP / "work"
    cfg.mkdir()
    work.mkdir()
    (cfg / "telegram-token").write_text("TEST")
    (cfg / "telegram.json").write_text(json.dumps({"chat_id": 1, "user_id": 1}))
    os.environ.update(HIVE_CONFIG_DIR=str(cfg), HIVE_WORK_DIR=str(work), HIVE_MERGE_PY="",
                      HIVE_AUTO_MERGE_REPOS="*", HIVE_PR_MERGE_CMD="true")
    sys.modules.pop("hive_paths", None)
    spec = importlib.util.spec_from_file_location("bridge_liveness", HERE / "telegram-bridge.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    b.log = lambda m: None
    return b, work


def test_bridge_heartbeat(b, work: Path) -> None:
    hb = work / ".telegram" / "heartbeat.json"
    assert b.HEARTBEAT.path == hb, "beside state.json, in HIVE_WORK_DIR/.telegram"
    assert b.step("inbox", lambda: None, every=60)
    assert not b.step("auto-merge", lambda: {}["x"], every=60)
    assert not b.step("auto-merge", lambda: {}["x"], every=60)
    st = {"digest_at": time.time() - 3600}
    assert b.write_heartbeat(st, digest_retry=time.time() + 600) is None
    d = json.loads(hb.read_text())
    assert d["schema"] == 1 and d["process"] == "telegram-bridge" and d["hive"] == b.hp.HIVE_ID
    assert d["pid"] == os.getpid() and d["version"] and iso_age(d["at"]) < 60 and iso_age(d["started_at"]) < 600
    i = d["steps"]["inbox"]
    assert i["consecutive_failures"] == 0 and i["last_error"] is None and iso_age(i["last_ok"]) < 60 and i["every_s"] == 60
    m = d["steps"]["auto-merge"]
    assert m["consecutive_failures"] == 2 and m["last_ok"] is None and m["last_error"].startswith("KeyError: 'x'"), m
    assert "liveness_test.py:" in m["last_error"] and iso_age(m["last_error_at"]) < 60, "where it failed"
    assert set(i) == {"last_ok", "last_error", "last_error_at", "consecutive_failures", "every_s"}, i
    dg = d["digest"]
    assert abs(iso_age(dg["last_sent_at"]) - 3600) < 60, dg
    assert dg["next_due_at"] == lv.iso(b.next_digest(st["digest_at"]).timestamp()) and iso_age(dg["next_due_at"]) < 0
    assert dg["retry_at"] and iso_age(dg["retry_at"]) < 0
    assert b.step("auto-merge", lambda: None, every=60)
    b.write_heartbeat(st)
    m = json.loads(hb.read_text())["steps"]["auto-merge"]
    assert m["consecutive_failures"] == 0 and m["last_error"].startswith("KeyError") and m["last_ok"], \
        "working again: count back to 0, the last error kept for the record"
    b.write_heartbeat({})
    dg = json.loads(hb.read_text())["digest"]
    assert dg["last_sent_at"] is None and dg["next_due_at"] == lv.iso(b.HEARTBEAT.started) and dg["retry_at"] is None, \
        "never sent: due since the bridge started"


def test_digest_unreachable(b) -> None:
    b.hive = lambda *a: (False, "connection refused")
    assert not b.step("digest", b.send_digest, {}), "record unreachable: a failed digest, tried again in 10 min"
    assert "record unreachable" in b.HEARTBEAT.steps["digest"]["last_error"]


def test_sweeps(b, work: Path) -> None:
    f = work / ".sweeper" / "log.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text('{"at": "2026-12-01T00:00:00Z", "bytes": 1000}\n{"at": "2026-12-0\nnot json\n'
                 '{"bytes": 5}\n{"at": "2026-12-02T00:00:00Z", "bytes": 2000}\n{"at": "2026-11-01T00:00:00Z", "bytes": 9}\n')
    since = dt.datetime(2026, 11, 15, tzinfo=dt.timezone.utc).timestamp()
    assert b.sweeps_since(since) == (2, 3000), b.sweeps_since(since)
    assert lv.BAD_LINES.get("log.jsonl") == 2


def test_prs(b, work: Path) -> None:
    prs = work / ".telegram" / "prs.json"
    ran = []
    b.run_pr_merge = lambda pr: ran.append(pr["url"]) or {"ok": True, "base": "main", "merged_sha": "abc"}
    b.pr_merged = lambda *a, **k: None
    b.save_state = lambda st: None
    b.CHAT_CMD = None
    prs.write_text('{"k1": {"url": "https://github.com/o/r/pull/1", "sh')
    assert not b.step("auto-merge", b.auto_merge_prs, {}), "prs.json unreadable: a failing step, not a quiet one"
    prs.write_text(json.dumps({"bad": "not a pr", "worse": {"at": "yesterday"},
                               "k1": {"url": "https://github.com/o/r/pull/1", "sha": "s1", "at": time.time()}}))
    assert b.step("auto-merge", b.auto_merge_prs, {}) and ran == ["https://github.com/o/r/pull/1"], ran
    prs.unlink()
    assert b.step("auto-merge", b.auto_merge_prs, {}), "no prs.json yet: nothing to do"


def test_state(b, work: Path) -> None:
    b.STATE.write_text('{"offset": 12, "notif')
    st = b.load_state()
    assert st["offset"] == 0 and st["notified"] == [], st
    kept = list(b.STATE.parent.glob("state.bad-*.json"))
    assert len(kept) == 1 and kept[0].read_text() == '{"offset": 12, "notif', "the bad copy is kept to look at"
    assert "unreadable" in b.HEARTBEAT.steps["state"]["last_error"]
    spec = importlib.util.spec_from_file_location("bridge_liveness_save", HERE / "telegram-bridge.py")
    b2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b2)
    b2.save_state({"offset": 5, "notified": list(range(600))})
    st = b2.load_state()
    assert st["offset"] == 5 and len(st["notified"]) == 500 and st["pending_reason"] == {}, "saved atomically, read back"


def floor_fns(*names: str, ns: dict) -> dict:
    src = HERE / "floor.py"
    tree = ast.parse(src.read_text())
    fns = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=fns, type_ignores=[]), str(src), "exec"), ns)
    return ns


def test_floor() -> None:
    import urllib.request
    tg = TMP / "floor-tg"
    tg.mkdir()
    (tg / "cos-turns.jsonl").write_text('{"start": 1, "end": 2}\n{"start": 3, "e\n{"start": 5, "end": 6}\n')
    ns = floor_fns("cos_turns", ns={"lv": lv, "TG_DIR": tg, "time": time, "json": json})
    out = ns["cos_turns"]()
    assert out["turns"] == [(1, 2), (5, 6)] and out["last"] == 6, out

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/healthz" else 404)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    class Client:
        def health(self):
            raise ConnectionError("record down")

    class Stop(Exception):
        pass

    def sleep(s):
        raise Stop
    hb = lv.Heartbeat(TMP / "floor-state" / "heartbeat.json", "floor", "test-hive")
    hb.ok("sample log", 60)
    fake_time = type("T", (), {"sleep": staticmethod(sleep), "time": staticmethod(time.time)})
    ns = floor_fns("heartbeat_loop", ns={"client": Client(), "HEARTBEAT": hb, "HEARTBEAT_EVERY": 30, "time": fake_time,
                                         "urllib": urllib, "print": lambda *a, **k: None})
    try:
        ns["heartbeat_loop"](srv.server_address[1], "0.0.0.0")
    except Stop:
        pass
    d = json.loads((TMP / "floor-state" / "heartbeat.json").read_text())
    assert d["process"] == "floor" and d["steps"]["http"]["consecutive_failures"] == 0 and d["steps"]["http"]["every_s"] == 30
    assert d["steps"]["record"]["consecutive_failures"] == 1 and "record down" in d["steps"]["record"]["last_error"]
    assert d["steps"]["sample log"]["last_ok"] and "digest" not in d, d
    srv.shutdown()
    floor_src = (HERE / "floor.py").read_text()
    assert 'lv.Heartbeat(FLOOR_DIR / "heartbeat.json", "floor"' in floor_src, "beside its samples, FLOOR_STATE_DIR"
    assert "target=heartbeat_loop" in floor_src and 'HEARTBEAT.ok("sample log"' in floor_src \
        and 'HEARTBEAT.ok("accounts watch"' in floor_src


def main() -> None:
    test_reader_writer()
    b, work = load_bridge()
    test_bridge_heartbeat(b, work)
    test_digest_unreachable(b)
    test_sweeps(b, work)
    test_prs(b, work)
    test_state(b, work)
    test_floor()
    print("PASSED: heartbeats (bridge and Floor) with each step's last ok, last error and failures in a row, and the "
          "digest's due time; JSONL read past bad lines and counted; state written atomically; prs.json and "
          "state.json trouble shown, not swallowed")


if __name__ == "__main__":
    main()
