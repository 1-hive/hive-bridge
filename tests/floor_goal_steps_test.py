#!/usr/bin/env python3
"""The Floor's "Needs you" steps for goal items point at the operator's own actions (Approve / Abandon, Accept /
Reopen on the card, or op on the host), not at the chief of staff, which the policy doesn't let decide them: a
proposed goal the chief of staff had replaced stayed "pending" (stage4-stronger, 2026-12-06).

    python3 tests/floor_goal_steps_test.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import floor_bots as fb  # noqa: E402


def main():
    f = fb.Facts(state={"tasks": {}, "actors": {}}, events=[], beacons={}, samples={}, dialogue=[], groups={},
                 conf={}, floor_up=[], now=time.time(), questions={}, requests=[])
    inbox = [{"kind": "goal_proposed", "entity": "goal", "id": "g-new", "title": "New goal"},
             {"kind": "goal_completed", "entity": "goal", "id": "g-done", "title": "Done goal"},
             {"kind": "goal_abandoned_open_tasks", "entity": "goal", "id": "g-old", "title": "Old goal"},
             {"kind": "escalation_open", "entity": "task", "id": "t-1", "title": "repeated_failure: t-1"}]
    out = {n["text"].rsplit(" ", 1)[1]: n["steps"] for n in fb.needs(f, inbox, [], [])}
    assert "Abandon" in out["g-new"][0] and "op abandon g-new" in out["g-new"][0], out["g-new"]
    assert "chief of staff can't" in out["g-new"][1], out["g-new"]
    assert "Accept" in out["g-done"][0] and "op reopen g-done" in out["g-done"][0], out["g-done"]
    assert "cancel the open tasks of g-old" in out["g-old"][0], out["g-old"]
    assert out["t-1"][0].startswith("Tell the chief of staff") and "records your decision" in out["t-1"][0], out["t-1"]
    print("ok")


if __name__ == "__main__":
    main()
