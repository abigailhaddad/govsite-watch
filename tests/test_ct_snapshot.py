"""ct_snapshot.py fails the daily run when crt.sh didn't answer for too much of the watchlist."""
import json

import pytest

import ct_snapshot


def _run(tmp_path, monkeypatch, answers):
    domains = sorted(answers)
    monkeypatch.setattr(ct_snapshot, "SNAPS", tmp_path / "ct")
    monkeypatch.setattr(ct_snapshot, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(ct_snapshot, "PACE_SECONDS", 0)
    monkeypatch.setattr(ct_snapshot, "watchlist", lambda: domains)
    monkeypatch.setattr(ct_snapshot.crtsh, "hostnames_under", lambda d: answers[d])
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    return ct_snapshot.main(), summary


def test_a_few_failures_stay_green_but_are_counted(tmp_path, monkeypatch, capsys):
    answers = {f"d{i}.gov": {f"d{i}.gov"} for i in range(8)} | {"bad.gov": None, "bad2.gov": None}   # 20%
    code, summary = _run(tmp_path, monkeypatch, answers)
    assert code == 0
    assert "did not answer for 2 of 10 domains (20%)" in capsys.readouterr().out
    assert "bad.gov" in summary.read_text()


def test_a_crtsh_outage_fails_the_run_after_saving_state(tmp_path, monkeypatch, capsys):
    answers = {"ok.gov": {"ok.gov"}, "a.gov": None, "b.gov": None, "c.gov": None}   # 75%
    code, _ = _run(tmp_path, monkeypatch, answers)
    assert code == 1
    assert "FAILED" in capsys.readouterr().err
    assert set(json.loads((tmp_path / "state.json").read_text())) == {"ok.gov"}   # what did answer is kept


def test_a_failed_domain_keeps_its_old_state(tmp_path, monkeypatch):
    (tmp_path / "state.json").write_text(json.dumps({"a.gov": {"hostnames": ["a.gov"], "sha256": "x", "count": 1,
                                                                "last_checked": "2026-11-01"}}))
    code, _ = _run(tmp_path, monkeypatch, {"a.gov": None, "b.gov": {"b.gov"}})   # 50% failed
    assert code == 1
    assert json.loads((tmp_path / "state.json").read_text())["a.gov"]["last_checked"] == "2026-11-01"
