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
        "resets": time.strftime("%H:%M UTC", time.gmtime(NOW + 3600)) + " (in 1h 00m)",
        "resets_short": time.strftime("%H:%M", time.gmtime(NOW + 3600)) + " (in 1h 00m)", "full": True}, v["hive"]
    assert v["hive"]["windows"][1]["resets"] == time.strftime("%a %d %b %H:%M UTC", time.gmtime(NOW + 4 * 86400)), \
        "more than a day away: the day and date"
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


def switched():
    accs = [reading("hive", 0.96, 0.72), reading("andy", 0.06, 0.11)]
    away = {"on": "andy", "primary": "hive", "fallback": "andy", "at": 95, "back_under": 90, "since": NOW - 600,
            "reason": "Hive's Claude at 96% of its 5-hour limit", "until": NOW + 3600, "applied": True,
            "detail": "on andy: …"}
    sv = fb.switch_view(away, accs, NOW)
    assert sv["away"] and sv["on_name"] == "Andy's Claude" and sv["line"].startswith(
        "The hive runs on Andy's Claude since " + time.strftime("%H:%M", time.gmtime(NOW - 600)) + " UTC (Hive's Claude at 96%"), sv
    assert "back to Hive's Claude when it has room (its window resets " in sv["line"]
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=accs, switch=away)
    needs = fb.needs(f, [], [], [])
    assert needs == [], f"the hive moved off it: no Fix item for the primary's limit ({needs})"
    text = fb.status(f, [], needs)["text"]
    assert "🔋 💤<b>Hive's Claude</b> 5-hour 96% · weekly 72% │ <b>Andy's Claude</b> 5-hour 6% · weekly 11% ◀ in use" in text, text
    assert "🔀 The hive runs on Andy's Claude since" in text
    f.switch = {**away, "applied": False, "detail": "on andy: protocosmo/main: FAILED to set anthropic:andy anthropic:hive"}
    assert [n["short"] for n in fb.needs(f, [], [], [])] == ["Moving the hive to Andy's Claude didn't fully apply"]
    home = {**away, "on": "hive", "reason": "Hive's Claude is under 90% again", "until": None}
    f.switch = home
    assert "🔀" not in fb.status(f, [], [])["text"] and fb.needs(f, [], [], [])[0]["short"].startswith("Hive's Claude at 96%"), \
        "on the primary again: its limit is news again"

    told: dict = {}
    w = lambda s: floor.watch_switch(fb.switch_view(s, accs, NOW), NOW, told)
    assert w(home) == [] and told["switch:on"] == "hive", "first sight, on the primary: silent"
    m = w(away)
    assert len(m) == 1 and m[0].startswith("🔀 The hive moved to Andy's Claude: Hive's Claude at 96% of its 5-hour limit. ") \
        and "returns to Hive's Claude when that is under 90% again (its window resets" in m[0], m
    assert w(away) == [], "once"
    bad = {**away, "applied": False, "detail": "protocosmo/main: FAILED"}
    m = w(bad)
    assert len(m) == 1 and m[0].startswith("⚠️ Moving the hive to Andy's Claude didn't fully apply: protocosmo/main: FAILED"), m
    assert w(bad) == []
    m = w(home)
    assert m == ["🔙 The hive is back on Hive's Claude: Hive's Claude is under 90% again."], m
    told2: dict = {}
    assert len(floor.watch_switch(fb.switch_view(away, accs, NOW), NOW, told2)) == 1, "first sight, away: told"
    quiet = floor.watch_accounts(fb.account_view(accs, NOW), NOW, {}, fb.switch_view(away, accs, NOW))
    assert quiet == [], f"the resting primary's 96 % isn't news ({quiet})"
    print("PASSED: the Floor shows which account the hive runs on; the operators hear of each move and return once")


def paused_floor():
    accs = [reading("hive", 0.2, 1.0, over=True), reading("andy", 1.0, 0.5, over=True)]
    for a in accs:
        a["windows"]["seven_day"]["status"] = "rejected" if a["windows"]["seven_day"]["utilization"] >= 1 else "allowed"
    why = ("both Claude accounts are at their limits: Hive's Claude at 100% of its weekly limit (extra usage); "
           "Andy's Claude at 100% of its 5-hour limit (extra usage)")
    p = {"on": "andy", "primary": "hive", "fallback": "andy", "at": 95, "since": NOW - 7200, "reason": "x", "until": None,
         "paused": True, "paused_since": NOW - 300, "pause_reason": why, "resume_at": NOW + 3600, "applied": True,
         "detail": "paused (auto): froze 26 processes"}
    sv = fb.switch_view(p, accs, NOW)
    assert sv["paused"] and sv["line"] == (
        f"The hive is paused since {time.strftime('%H:%M', time.gmtime(NOW - 300))} UTC ({why}); it resumes by itself "
        f"when an account has room ({fb.when(NOW, NOW + 3600)}). Messages to the chief of staff are held until then"), sv["line"]
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=accs, switch=p)
    assert fb.needs(f, [], [], []) == [], "paused: the accounts' limits aren't Fix items"
    text = fb.status(f, [], [])["text"]
    assert "⏸ The hive is paused since" in text and "◀ in use" not in text and "🔀" not in text, text
    f.switch = {**p, "applied": False, "detail": "kill: no such process"}
    assert [n["short"] for n in fb.needs(f, [], [], [])] == ["Pausing the hive didn't fully apply"]

    told: dict = {"switch:on": "andy"}
    w = lambda s: floor.watch_switch(fb.switch_view(s, accs, NOW), NOW, told)
    m = w(p)
    assert len(m) == 1 and m[0].startswith(f"⏸ The hive is paused: {why}. The chief of staff, reviewer.claude and the "
                                           "OpenClaw bots are stopped") and "It resumes by itself when an account has room (" in m[0], m
    assert w(p) == [], "once"
    m = w({**p, "applied": False, "detail": "kill: no such process"})
    assert len(m) == 1 and m[0].startswith("⚠️ Pausing the hive didn't fully apply: kill: no such process"), m
    back = {**p, "paused": False, "paused_since": None, "on": "hive", "reason": "Andy's Claude is near its limit too",
            "pause_reason": "Hive's Claude has room again (3% of its weekly limit)", "resume_at": None, "since": NOW}
    m = w(back)
    assert m == ["▶️ The hive resumed on Hive's Claude: Hive's Claude has room again (3% of its weekly limit). Held "
                 "messages to the chief of staff are answered now."], m
    assert w(back) == [] and told["switch:on"] == "hive", "the resume says where it runs: no separate move message"
    told2: dict = {}
    assert len(floor.watch_switch(fb.switch_view(p, accs, NOW), NOW, told2)) == 1, "first sight, paused: told"
    assert floor.watch_accounts(fb.account_view(accs, NOW), NOW, {}, sv) == [], "paused: no limit news"
    assert "vm2" not in m[0] if (m := floor.watch_switch(fb.switch_view(p, accs, NOW), NOW, {})) else False, \
        "the pause message is for everyone: no operator instructions"
    floor.ALERTS.clear()
    for msg in [m[0], "🔀 The hive moved to Andy's Claude: x.", "▶️ The hive resumed on Hive's Claude."]:
        floor.say(msg, everyone=msg.startswith(floor.EVERYONE))
    assert [a.get("everyone", False) for a in floor.ALERTS] == [True, False, True], floor.ALERTS
    print("PASSED: the Floor shows the pause (no Fix items for the full accounts); the operators hear of the pause "
          "and the resume once each")


def three_switched():
    """On the third account: both earlier ones rest (no Fix items, 💤), the third is in use."""
    accs = [reading("hive", 1.0, 1.0, over=True), reading("andy", 0.97, 0.6), reading("andy-personal-claude", 0.1, 0.2)]
    sw = {"on": "andy-personal-claude", "primary": "hive", "fallback": "andy",
          "order": ["hive", "andy", "andy-personal-claude"], "at": 95, "back_under": 90, "since": NOW - 600,
          "reason": "Andy's Claude at 97% of its 5-hour limit", "until": NOW + 3600, "applied": True, "detail": ""}
    sv = fb.switch_view(sw, accs, NOW)
    assert sv["away"] and sv["resting"] == ["hive", "andy"], sv
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=accs, switch=sw)
    needs = fb.needs(f, [], [], [])
    assert needs == [], f"the hive moved off both: no Fix items ({needs})"
    text = fb.status(f, [], needs)["text"]
    assert text.count("💤") == 2 and "◀ in use" in text, text
    assert floor.watch_accounts(fb.account_view(accs, NOW), NOW, {}, sv) == [], "resting accounts aren't news"
    assert "back to Hive's Claude or Andy's Claude when it has room" in sv["line"], sv["line"]
    m = floor.watch_switch(sv, NOW, {"switch:on": "andy"})
    assert len(m) == 1 and "it returns to Hive's Claude or Andy's Claude when one of them is under 90% again (room again by " in m[0], m
    sv2 = fb.switch_view({**sw, "on": "andy"}, accs, NOW)
    assert sv2["resting"] == ["hive"], "on the second: only the first rests"
    assert fb.switch_view({k: v for k, v in sw.items() if k != "order"} | {"on": "andy"}, accs, NOW)["resting"] == ["hive"]
    waiting = {"id": "andy-personal-claude", "name": "Andy's personal Claude", "used_by": [], "checked_at": NOW,
               "unmeasured": "no token stored yet"}
    view = fb.account_view(accs[:2] + [waiting], NOW)
    assert view[2]["waiting"] and view[2]["level"] == "ok" and view[2]["summary"] == "not set up: no token stored yet"
    f2 = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                  floor_up=[], now=NOW, accounts=accs[:2] + [waiting], switch={**sw, "on": "andy"})
    assert not [n for n in fb.needs(f2, [], [], []) if "personal" in n["title"]], "not set up isn't a Fix item"
    assert "⏳<b>Andy's personal Claude</b> not set up" in fb.status(f2, [], fb.needs(f2, [], [], []))["text"]
    told = {}
    assert not any("personal" in x for x in floor.watch_accounts(view, NOW, told, None)), "nothing to say yet"
    assert "andy-personal-claude:waiting" in told
    m = floor.watch_accounts(fb.account_view([accs[2]] , NOW), NOW, told, None)
    assert len(m) == 1 and m[0].startswith("🔑 Andy-personal-claude's Claude is set up"), m
    assert "andy-personal-claude:waiting" not in told
    print("PASSED: three accounts: the ones before the account in use rest; one not set up waits quietly (⏳), "
          "and the operators hear once when it is set up")


def gpt_logins():
    """The Codex reviewers' ChatGPT logins, from their beacons (hive-runtime v0.5.91 "usage"): one account for
    reviewers on the same login's account, its windows and resets, out of usage as bad with the reviewers' own steps."""
    def b(used5, usedw, reached=None, err=None, plan="team", week=NOW + 5 * 86400, at=NOW - 30):
        u = {"read_at": at, "error": err} if err else {
            "read_at": at, "plan": plan, "reached": reached, "spend_control": False,
            "credits": {"has": False, "unlimited": False, "balance": None},
            "windows": [{"mins": 300, "used": used5, "resets_at": NOW + 7200},
                        {"mins": 10080, "used": usedw, "resets_at": week}]}
        return {"body": {"kind": "reviewer", "usage": u}, "received": NOW}
    bs = {"reviewer.astra": b(5, 40, at=NOW - 300), "reviewer.sol": b(6, 41, week=NOW + 5 * 86400 + 1),
          "reviewer.claude": {"body": {"kind": "reviewer"}, "received": NOW}}
    accs = fb.beacon_accounts(bs, NOW)
    assert len(accs) == 1 and accs[0]["name"] == "GPT (Astra, Sol)" and accs[0]["provider"] == "openai", accs
    v = fb.account_view(accs, NOW)[0]
    assert v["summary"] == "5-hour 6% · weekly 41%" and v["level"] == "ok", v   # the newest reading (Sol's)
    assert v["windows"][1]["resets_short"] == time.strftime("%a %d %b %H:%M", time.gmtime(NOW + 5 * 86400 + 1)), v
    # out of its weekly window: bad, with a note and the reviewers' steps (not a Claude token's)
    bs["reviewer.sol"] = b(6, 100, reached="secondary")
    bs["reviewer.astra"] = b(6, 100, reached="secondary")
    v = fb.account_view(fb.beacon_accounts(bs, NOW), NOW)[0]
    assert v["level"] == "bad" and v["note"] == "no credits" and "no credits" in v["summary"], v
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=fb.beacon_accounts(bs, NOW), switch={})
    n = fb.needs(f, [], [], [])
    assert len(n) == 1 and n[0]["short"] == "GPT (Astra, Sol) is past its weekly limit" \
        and "reviewer.claude" in n[0]["steps"][0], n
    # a login the probe can't read is that reviewer's own account, shown as refused
    bs["reviewer.sol"] = b(0, 0, err="codex account authentication required to read rate limits")
    names = sorted(a["name"] for a in fb.beacon_accounts(bs, NOW))
    assert names == ["GPT (Astra)", "GPT (Sol)"], names
    sol = next(a for a in fb.account_view(fb.beacon_accounts(bs, NOW), NOW) if a["name"] == "GPT (Sol)")
    assert sol["error"] and sol["level"] == "bad", sol
    print("PASSED: the Codex reviewers' ChatGPT logins from their beacons: one account per login account, resets "
          "with dates, out of usage as bad with the reviewers' own steps, an unreadable login as refused")


def idle_full_after():
    """claude-usage.py "rank": "soonest_reset": a full account can come after the one in use (the hive's at 95%
    weekly, behind Andy's personal one): it rests (no Fix item, no alert, 💤), and nothing says the hive is away."""
    accs = [reading("andy-personal-claude", 0.03, 0.49), reading("hive", 0.0, 0.95), reading("andy", 0.14, 0.40)]
    sw = {"on": "andy-personal-claude", "primary": "andy-personal-claude", "order": ["andy-personal-claude", "hive", "andy"],
          "full": ["hive"], "rank": "soonest_reset", "at": 95, "since": NOW - 600, "reason": "x", "until": None,
          "applied": True}
    sv = fb.switch_view(sw, accs, NOW)
    assert not sv["away"] and sv["idle"] == ["hive"] and sv["resting"] == [], sv
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={}, conf={},
                 floor_up=[], now=NOW, accounts=accs, switch=sw)
    assert fb.needs(f, [], [], []) == [], "a full account nothing runs on isn't a Fix item"
    assert "💤<b>Hive" in fb.status(f, [], [])["text"], fb.status(f, [], [])["text"]
    assert floor.watch_accounts(fb.account_view(accs, NOW), NOW, {}, sv) == [], "and the operators hear nothing"
    print("PASSED: a full account after the one in use rests: no Fix item, no alert, 💤")


if __name__ == "__main__":
    view_and_needs()
    status_line()
    told_once()
    switched()
    paused_floor()
    three_switched()
    gpt_logins()
    idle_full_after()
