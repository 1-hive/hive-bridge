"""floor.py's sample_time: the trim of samples.jsonl keeps a line by its time, and a line that isn't a sample (a
write cut short, a stray fragment) counts as old and is dropped, rather than failing the trim every minute while the
file grows (proto-hive: one bad line stopped it from 2026-11-22, 60 MB by 12-05).

    python tests/sample_trim_test.py
"""
import ast
import json
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "floor.py"
tree = ast.parse(SRC.read_text())
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "sample_time")
ns = {"json": json}
exec(compile(ast.Module(body=[fn], type_ignores=[]), str(SRC), "exec"), ns)
t = ns["sample_time"]

assert t('{"a": "worker.x", "t": 1795377648.5, "req": false}') == 1795377648.5
assert t('{"t": 1795377700, "up": 1}') == 1795377700
assert t('{"a": "worker.protocosmopopos", "t": 17953776') == 0     # cut short
assert t('{"a": "x", "t": 1795377648.5}{"a": "y"') == 0              # two writes run together
assert t("") == 0 and t("[1, 2]") == 0 and t('{"t": null}') == 0 and t('{"a": "x"}') == 0
lines = ['{"t": 100}', '{"t": 2', '{"t": 300, "up": 1}', "garbage"]
assert [l for l in lines if t(l) >= 200] == ['{"t": 300, "up": 1}']
# the trim's own line uses it, so the file can't stop shrinking again
assert "if sample_time(l) >= since" in SRC.read_text()
print("ok")
