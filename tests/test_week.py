"""week.build: what counts as new, dropped or undone in a Monday-to-Sunday week."""
import datetime as dt

import pytest

from govsite_weekly import week
from conftest import DHS, EOP, WATCH

MON = dt.date(2026, 11, 23)


def scenario(repo):
    base = {"a.gov": (DHS, "CISA"), "b.gov": (EOP, "White House Office"), "gone.gov": (EOP, ""),
            "re.gov": (EOP, "")}
    repo.dotgov("2026-11-16", base)
    repo.dotgov("2026-11-18", {k: v for k, v in base.items() if k != "re.gov"})          # re.gov dropped
    wk = {**{k: v for k, v in base.items() if k != "gone.gov"}, "new.gov": (EOP, "White House Office"),
          "brief.gov": (DHS, "")}                                                          # re.gov back
    repo.dotgov("2026-11-24", wk)
    repo.dotgov("2026-11-26", {k: v for k, v in wk.items() if k not in ("brief.gov", "a.gov")})
    repo.dotgov("2026-11-27", {k: v for k, v in wk.items() if k != "brief.gov"})          # a.gov back
    repo.dotgov("2026-11-30", {**wk, "later.gov": (DHS, "")})                              # after the week

    repo.ct("2026-11-16", {"a.gov": ["a.gov", "x.a.gov", "flicker.a.gov"], "usps.com": ["usps.com"]})
    repo.ct("2026-11-18", {"a.gov": ["a.gov", "x.a.gov"], "usps.com": ["usps.com"]})      # flicker drops out
    repo.ct("2026-11-25", {"a.gov": ["a.gov", "x.a.gov", "flicker.a.gov", "fresh.a.gov"],
                           "new.gov": ["new.gov", "www.new.gov"], "usps.com": ["usps.com", "cat.usps.com"]})
    repo.ct("2026-11-28", {"a.gov": ["a.gov", "x.a.gov", "fresh.a.gov"],                  # flicker out again
                           "new.gov": ["new.gov", "www.new.gov"], "usps.com": ["usps.com", "cat.usps.com"]})
    repo.ct("2026-11-30", {"a.gov": ["a.gov", "x.a.gov", "fresh.a.gov", "later.a.gov"]})
    repo.state({"a.gov": "2026-11-30", "b.gov": "2026-11-20", "new.gov": "2026-11-29", "re.gov": "2026-11-23",
                "usps.com": "", "gone.gov": "2026-11-01"})
    return week.build(repo.root, MON, WATCH)


def test_domains(repo):
    w = scenario(repo)
    assert [x.name for x in w.new_domains] == ["new.gov", "re.gov"]
    new, re_ = w.new_domains
    assert (new.org, new.suborg, new.readded) == (EOP, "White House Office", False)
    assert re_.readded and re_.gone_by == "2026-11-18"     # dropped by the Nov 18 copy
    assert [x.name for x in w.dropped_domains] == ["gone.gov"]
    assert w.dropped_domains[0].first_copy == "2026-11-16" and w.dropped_domains[0].gone_by == "2026-11-24"
    assert w.dotgov_copies == ["2026-11-18", "2026-11-24", "2026-11-26", "2026-11-27"]
    assert w.first_dotgov_copy == "2026-11-16"


def test_brief_changes_are_kept(repo):
    w = scenario(repo)
    assert [(x.name, x.first_copy, x.brief_until) for x in w.brief_added] == [("brief.gov", "2026-11-24",
                                                                               "2026-11-26")]
    assert [(x.name, x.missing_from, x.brief_until) for x in w.brief_dropped] == [("a.gov", "2026-11-26",
                                                                                   "2026-11-27")]


def test_hostnames_new_only_if_in_no_earlier_copy(repo):
    w = scenario(repo)
    got = {(h.name, h.domain, h.org, h.first_copy) for h in w.new_hosts}
    assert got == {("fresh.a.gov", "a.gov", DHS, "2026-11-25"),
                   ("new.gov", "new.gov", EOP, "2026-11-25"), ("www.new.gov", "new.gov", EOP, "2026-11-25"),
                   ("cat.usps.com", "usps.com", "United States Postal Service", "2026-11-25")}
    names = {h.name for h in w.new_hosts}
    assert "flicker.a.gov" not in names    # dropped out of crt.sh's answer and came back: not new
    assert "later.a.gov" not in names      # after the week
    assert w.ct_copies == ["2026-11-25", "2026-11-28"] and w.first_ct_copy == "2026-11-16"


def test_hostname_counted_once_in_its_first_copy(repo):
    w = scenario(repo)
    assert len([h for h in w.new_hosts if h.name == "fresh.a.gov"]) == 1


def test_not_checked_lists_watched_domains_without_an_answer_since_the_week_started(repo):
    w = scenario(repo)
    # b.gov last answered Nov 20, usps.com never; gone.gov isn't watched any more; re.gov answered Nov 23
    assert w.not_checked == {"b.gov": "2026-11-20", "usps.com": ""}


def test_quiet_week(repo):
    d = {"a.gov": (DHS, "")}
    repo.dotgov("2026-11-16", d)
    repo.ct("2026-11-16", {"a.gov": ["a.gov"]})
    repo.ct("2026-11-24", {"a.gov": []})        # an empty answer is not news
    w = week.build(repo.root, MON, WATCH)
    assert w.quiet and w.ct_copies == ["2026-11-24"]


def test_week_without_a_baseline_is_refused(repo):
    repo.dotgov("2026-11-24", {"a.gov": (DHS, "")})
    repo.ct("2026-11-24", {"a.gov": ["a.gov"]})
    with pytest.raises(week.NoBaseline):
        week.build(repo.root, MON, WATCH)
