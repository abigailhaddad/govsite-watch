"""The committed snapshots, for weeks that are over (their files don't change). Each case was checked by hand against
the snapshots and the daily issues on 2026-12-05."""
import datetime as dt
import json
from pathlib import Path

from govsite_weekly import week

ROOT = Path(__file__).resolve().parents[1]
WATCH = json.loads((ROOT / "config" / "watchlist.json").read_text())


def build(monday):
    return week.build(ROOT, dt.date.fromisoformat(monday), WATCH)


def test_electionintel_is_new_once():
    """electionintel.eac.gov first appeared Oct 22, then dropped out of crt.sh's answers and came back about ten
    times; the daily issues listed it as new each time (the last on Dec 3). It is new in one week only."""
    assert "electionintel.eac.gov" in {h.name for h in build("2026-10-19").new_hosts}
    for monday in ("2026-10-26", "2026-11-02", "2026-11-09", "2026-11-16", "2026-11-23"):
        assert build(monday).new_hosts == [], monday


def test_week_of_nov_23():
    w = build("2026-11-23")
    assert [(x.name, x.org, x.suborg) for x in w.new_domains] == [
        ("design.gov", "Executive Office of the President", "White House Office")]
    assert [(x.name, x.gone_by) for x in w.dropped_domains] == [("realfood.gov", "2026-11-24")]
    assert not (w.brief_added or w.brief_dropped)


def test_week_of_oct_19_hostnames():
    assert sorted(h.name for h in build("2026-10-19").new_hosts) == [
        "acprod.fams.tsa.gov", "electionintel.eac.gov", "forge.ndstudio.gov", "riders.ndstudio.gov", "uat.omb.gov"]
