from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from museac.history import build_history  # noqa: E402


def row(fid: str, rule: str = "hp_over_cap", user: str = "u1",
        severity: str = "CRITICAL", score: int = 1) -> dict:
    return {"flag_id": fid, "rule": rule, "severity": severity,
            "user_id": user, "nickname": "p", "uid": "0-48", "difficulty": 1,
            "platform": "pc", "score": score}


def test_current_scan_marks_active_and_stamps():
    h = build_history([row("aaa")], stamp="20270101_120000", sources=[])
    (e,) = h["flags"]
    assert e["active"] is True
    assert e["first"] == e["last"] == "20270101_120000"
    assert h["updated_at"] == "20270101_120000"


def test_retracted_flag_survives_but_reads_inactive():
    # a flag only in the persisted history must survive the export (the
    # whole point of history) while current flags stay active
    old = {**row("old"), "first": "20261231_000000", "last": "20261231_000000"}
    h = build_history([row("new")], stamp="20270101_120000",
                      sources=[{"flags": [old]}])
    by_id = {e["flag_id"]: e for e in h["flags"]}
    assert by_id["new"]["active"] is True
    assert by_id["old"]["active"] is False
    assert by_id["old"]["first"] == "20261231_000000"


def test_current_row_wins_and_extends_span():
    stale = {**row("aaa"), "first": "20261231_000000",
             "last": "20261231_000000", "score": 999}
    h = build_history([row("aaa", score=1)], stamp="20270102_000000",
                      sources=[{"flags": [stale]}])
    (e,) = h["flags"]
    assert e["score"] == 1                      # current payload wins
    assert e["first"] == "20261231_000000"      # span covers both sightings
    assert e["last"] == "20270102_000000"
    assert e["active"] is True


def test_sorted_by_severity_first():
    h = build_history([row("low", severity="LOW"),
                       row("crit", severity="CRITICAL"),
                       row("high", severity="HIGH")],
                      stamp="20270101_120000", sources=[])
    assert [e["flag_id"] for e in h["flags"]] == ["crit", "high", "low"]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL {t.__name__}: {exc}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
