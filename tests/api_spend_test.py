#!/usr/bin/env python3
"""API spend in the digest (record A9): a cost's `api` part is the share billed per token through an API key. The
digest says how much was paid that way since the last digest, against all tokens reported, which API tokens had no
price, and how many tokens came from reports that can't say; a goal's spend shows its API part.

    python3 tests/api_spend_test.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp())
cfg, work = tmp / "cfg", tmp / "work"
cfg.mkdir()
work.mkdir()
(cfg / "telegram-token").write_text("TEST")
(cfg / "telegram.json").write_text(json.dumps({"chat_id": 1, "user_id": 1}))
os.environ.update(HIVE_CONFIG_DIR=str(cfg), HIVE_WORK_DIR=str(work), HIVE_WORKSPACE_REPO=str(tmp / "ws.git"))
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("bridge_api_spend", HERE / "telegram-bridge.py")
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)


def ev(typ, cost, task="t1"):
    return {"type": typ, "task": task, "data": {"ext": {"cost": cost}}}


events = [
    ev("task.reported", {"tokens": 40_000_000, "api": {"tokens": 0}}),                                    # subscription
    ev("task.result_posted", {"tokens": 2_000_000, "api": {"tokens": 1_500_000, "usd_micros": 4_200_000}}),
    ev("review.recorded", {"tokens": 700_000, "api": {"tokens": 700_000}}),                              # no price set
    ev("task.reported", {"tokens": 3_000_000}),                                                          # can't say
    ev("task.created", {"tokens": 9}),                                                                   # not a cost
    {"type": "task.reported", "task": "t1", "data": {"kind": "progress"}},                               # no cost
]
a = b.api_spend(events)
assert a == {"tokens": 45_700_000, "api_tokens": 2_200_000, "api_usd_micros": 4_200_000, "unpriced": 700_000,
             "unknown": 3_000_000}, a
line = b.api_spend_text(a)
assert line == ("\n🔑 Paid per token (API keys) since the last digest: 2.2M tokens, $4.20 (700k of them with no price "
                "set), of 45.7M tokens reported; 3M from reports that can't say how they were billed. The rest ran on "
                "subscriptions."), line
none = b.api_spend_text(b.api_spend(events[:1]))
assert none == ("\n🔑 Paid per token (API keys) since the last digest: none, of 40M tokens reported. The rest ran on "
                "subscriptions."), none
assert b.api_spend_text(b.api_spend([])) == ""

g = b.spent_by_goal(events, {"t1": {"goal": "g1"}})["g1"]
assert g == {"tokens": 45_700_000, "usd_micros": 0, "api_tokens": 2_200_000, "api_usd_micros": 4_200_000}, g
assert b.spend_text(g) == "45.7M tokens (API: 2.2M tokens, $4.20)", b.spend_text(g)
assert b.spend_text({"tokens": 5, "usd_micros": 1_000_000}) == "5 tokens, $1.00"
print("PASSED: API spend in the digest and in a goal's spend")
