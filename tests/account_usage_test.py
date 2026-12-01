#!/usr/bin/env python3
"""Model accounts on the Floor (hive-runtime claude-usage.py's readings): each window's percent used and reset, a
warning at 90 %, extra usage and a refused login as bad, an old reading as old; "Needs you" items, the pinned status
line, and the operators told once per window (not again for the same window, again for the next one).

    uv run --project ~/repos/hive-record python tests/account_usage_test.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
_cfg = Path(tempfile.mkdtemp())
os.environ.update(HIVE_WORK_DIR=tempfile.mkdtemp(), HIVE_CONFIG_DIR=str(_cfg), FLOOR_KEY_FILE=str(_cfg / "floor.key"))
from hiverecord.keys import SigningKey  # noqa: E402
SigningKey.generate().to_file(_cfg / "floor.key")
import floor        # noqa: E402
import floor_bots as fb  # noqa: E402

NOW = 1796151000.0
USERS = ["chief of staff", "reviewer.claude", "protocosmo"]


def reading(id_, five, week, over=False, error=None, read_age=60, five_reset=NOW + 3600, week_reset=NOW + 4 * 86400):
    r = {"id": id_, "name": f"{id_.capitalize()}'s Claude", "used_by": USERS, "checked_at": NOW - 60}
    if five is not None:
        r.update(read_at=NOW - read_age, using_overage=over, windows={
            "five_hour": {"utilization": five, "resets_at": five_reset, "status": "rejected" if five >= 1 else "allowed"},
            "seven_day": {"utilization": week, "resets_at": week_reset, "status": "allowed"}})
    if error:
        r["error"] = error
    return r


def view_and_needs():
    v = {a["id"]: a for a in fb.account_view([
        reading("hive", 1.0, 0.72, over=True), reading("andy", 0.04, 0.11), reading("warm", 0.3, 0.93),
        reading("dead", None, None, error="Failed to authenticate. API Error: 401 OAuth access token has been revoked."),
        reading("slow", 0.2, 0.95, read_age=3 * 3600),
        {**reading("hitch", 0.5, 0.5), "error": "the probe took over 120 s"}], NOW)}
    assert v["hive"]["level"] == "bad" and v["hive"]["over"] and v["hive"]["windows"][0] == {
        "key": "five_hour", "name": "5-hour", "used": 100, "resets_at": NOW + 3600,
        "resets": time.strftime("%H:%M UTC", time.gmtime(NOW + 3600)) + " (in 1h 00m)", "full": True}, v["hive"]
    assert v["hive"]["summary"] == "5-hour 100% · weekly 72% · on extra usage", v["hive"]["summary"]
    assert v["andy"]["level"] == "ok" and v["andy"]["summary"] == "5-hour 4% · weekly 11%"
    assert v["warm"]["level"] == "warn"
    assert v["dead"]["level"] == "bad" and v["dead"]["summary"].startswith("login refused: Failed to authenticate")
    assert v["slow"]["level"] == "ok" and v["slow"]["stale"] and v["slow"]["summary"].endswith("no reading for 3h 00m")
    assert v["hitch"]["level"] == "ok" and not v["hitch"]["error"] and "last probe failed" in v["hitch"]["summary"]

    items = {n["short"]: n for n in fb.account_needs(list(v.values()))}
    assert set(items) == {"Hive's Claude is past its 5-hour limit (extra usage)", "Warm's Claude at 93% of its weekly limit",
                          "Dead's Claude's login is refused"}, list(items)
    hot = items["Hive's Claude is past its 5-hour limit (extra usage)"]
    assert hot["tone"] == "bad" and hot["group"] == "fix" and "used by chief of staff, reviewer.claude, protocosmo" in hot["text"]
    assert hot["steps"][0].startswith("Its agents' calls are charged as extra usage")
    assert items["Warm's Claude at 93% of its weekly limit"]["tone"] == "warn"
    print("PASSED: accounts' levels and summaries; Needs-you items for 90 %, past the limit, extra usage, refused login")


def status_line():
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=[reading("hive", 1.0, 0.72, over=True), reading("andy", 0.04, 0.11)])
    needs = fb.needs(f, [], [], [])
    assert [n["short"] for n in needs] == ["Hive's Claude is past its 5-hour limit (extra usage)"], needs
    st = fb.status(f, [], needs)
    line = next(l for l in st["text"].splitlines() if l.startswith("🔋"))
    assert line == ("🔋 🔴<b>Hive's Claude</b> 5-hour 100% · weekly 72% · on extra usage │ "
                    "<b>Andy's Claude</b> 5-hour 4% · weekly 11%"), line
    assert "1 for you" in st["head"] and "❗ <b>Fix:</b> Hive's Claude is past its 5-hour limit" in st["text"]
    f0 = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                  floor_up=[], now=NOW)
    assert "🔋" not in fb.status(f0, [], [])["text"], "no readings: no line"
    print("PASSED: the pinned status shows each account's windows; an account past its limit is under Fix")


def told_once():
    told: dict = {}
    w = lambda accs, now=NOW: floor.watch_accounts(fb.account_view(accs, now), now, told)
    m = w([reading("hive", 0.91, 0.5), reading("andy", 0.04, 0.11)])
    assert len(m) == 1 and m[0].startswith("⚠️ Hive's Claude has used 91% of its 5-hour limit") and "It runs chief of staff" in m[0], m
    assert w([reading("hive", 0.95, 0.5), reading("andy", 0.04, 0.11)]) == [], "same window: not again"
    m = w([reading("hive", 1.0, 0.5, over=True)])
    assert len(m) == 1 and m[0].startswith("💸 Hive's Claude is past its 5-hour limit and its calls are charged as extra "
                                           "usage until"), m
    assert w([reading("hive", 1.0, 0.5, over=True)]) == []
    m = w([reading("hive", 0.92, 0.5, five_reset=NOW + 6 * 3600)])
    assert len(m) == 1 and "92% of its 5-hour" in m[0], "the next window warns again"
    assert w([reading("hive", 0.2, 0.97, read_age=2 * 3600)]) == [], "an old reading tells nobody"
    m = w([reading("andy", None, None, error="401 OAuth access token has been revoked")])
    assert len(m) == 1 and m[0].startswith("⛔ Andy's Claude's login is refused: 401") and "It needs a new token" in m[0], m
    assert w([reading("andy", None, None, error="401 OAuth access token has been revoked")]) == []
    assert w([reading("andy", 0.05, 0.1)]) == [] and "andy:refused" not in told, "reads fine: cleared"
    assert len(w([reading("andy", None, None, error="401 revoked")])) == 1, "refused again later: told again"
    assert w([{**reading("andy", 0.05, 0.1), "error": "the probe took over 120 s"}]) == [], "a probe hitch isn't news"
    old = dict(told)
    w([], NOW + 9 * 86400)
    assert all(k.endswith(":refused") for k in told) and len(told) < len(old), "old window keys pruned"
    print("PASSED: the operators hear of 90 %, extra usage and a refused login once each per window")


if __name__ == "__main__":
    view_and_needs()
    status_line()
    told_once()
