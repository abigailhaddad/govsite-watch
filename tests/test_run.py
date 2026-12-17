"""The command: files written, weeks refused, held sends, and posts only after a real send."""
import datetime as dt
import json

import pytest
from topic_mail import HELD_EXIT

import govsite_weekly.run as run
from conftest import DHS, EOP


def small(repo):
    repo.dotgov("2026-11-16", {"a.gov": (DHS, ""), "moved.gov": (EOP, "")})
    repo.dotgov("2026-11-24", {"a.gov": (DHS, ""), "new.gov": (EOP, "")})
    repo.ct("2026-11-16", {"a.gov": ["a.gov"]})
    repo.ct("2026-11-25", {"a.gov": ["a.gov", "fresh.a.gov"]})
    repo.state({"a.gov": "2026-11-29", "new.gov": "2026-11-29", "usps.com": "2026-11-29"})


def test_default_week_is_the_last_full_one():
    assert run.default_week(dt.date(2026, 12, 7)) == dt.date(2026, 11, 30)    # a Monday
    assert run.default_week(dt.date(2026, 12, 5)) == dt.date(2026, 11, 23)    # a Saturday


def test_build_uses_lookups(repo, monkeypatch):
    small(repo)
    monkeypatch.setattr(run.certs, "PACE_SECONDS", 0)
    csv_bytes = b"Domain name,Organization name,Suborganization name\nmoved.gov,Office of Personnel Management,\n"
    e = run.build(repo.root, dt.date(2026, 11, 23), get=lambda u: [{"not_before": "2026-11-20T00:00:00"}],
                  get_registry=lambda u: csv_bytes)
    assert "moved by Nov 24, now listed under Office of Personnel Management" in e["body"]
    assert "first certificate logged Nov 20, 2026" in e["body"]
    assert e["meta"]["now_listed"]["moved.gov"]["Organization name"] == "Office of Personnel Management"
    assert e["meta"]["first_certs"] == {"new.gov": "2026-11-20", "fresh.a.gov": "2026-11-20"}


def test_dry_run_writes_files(repo, tmp_path, monkeypatch, capsys):
    small(repo)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    out = tmp_path / "out"
    assert run.main(["--week", "2026-11-23", "--offline", "--root", str(repo.root), "--out", str(out)]) == 0
    md = (out / "2026-11-23.md").read_text()
    assert md.startswith("Federal web and code: week of Nov 23\n\n")
    assert (out / "2026-11-23-list.md").exists()
    meta = json.loads((out / "2026-11-23.json").read_text())
    assert meta["daily_runs_succeeded"] is None and meta["cert_lookup"] is False
    assert not (repo.root / "posts").exists() and not (repo.root / "lists").exists()


def test_refuses_non_monday_and_unfinished_week(repo):
    small(repo)
    with pytest.raises(SystemExit):
        run.main(["--week", "2026-11-24", "--root", str(repo.root)])
    with pytest.raises(SystemExit):
        run.main(["--week", "2099-01-05", "--mode", "send", "--root", str(repo.root)])
    with pytest.raises(SystemExit):
        run.main(["--week", "2026-11-23", "--mode", "send", "--offline", "--root", str(repo.root)])


class FakeSend:
    def __init__(self, status):
        self.calls, self.status = [], status

    def __call__(self, topic, subject, body, edition, mode, preview_to=None):
        self.calls.append({"topic": topic, "subject": subject, "edition": edition, "mode": mode})
        return {"action": "created", "id": "e1", "status": self.status if mode == "send" else "draft",
                "tag_id": "t1"}


def _send(repo, tmp_path, monkeypatch, runs, status="sent", extra=(), state=None):
    small(repo)
    if state:
        repo.state(state)
    fake = FakeSend(status)
    monkeypatch.setattr("topic_mail.send", fake)
    monkeypatch.setattr(run, "daily_runs", lambda s, e: runs)
    monkeypatch.setattr(run.certs, "first_certs", lambda names, **k: ({n: "2026-11-20" for n in names}, {}))
    monkeypatch.setattr(run.registry, "current", lambda **k: {})
    code = run.main(["--week", "2026-11-23", "--mode", "send", "--root", str(repo.root),
                     "--out", str(tmp_path / "out"), *extra])
    return code, fake


def test_send_writes_post_and_list(repo, tmp_path, monkeypatch):
    code, fake = _send(repo, tmp_path, monkeypatch, runs=6)
    assert code == 0 and fake.calls[0]["mode"] == "send" and fake.calls[0]["edition"] == "2026-11-23"
    assert fake.calls[0]["topic"] == "Federal web and code"
    post = (repo.root / "posts" / "govsite" / "2026-11-23.md").read_text()
    assert 'topic: "Federal web and code"' in post and "slug: govsite" in post
    assert (repo.root / "lists" / "2026-11-23.md").exists()
    from topic_mail import checks
    assert not checks.post_problems(repo.root, {"govsite": "Federal web and code"})   # the hub's checks


@pytest.mark.parametrize("runs", [0, None])
def test_send_held_without_a_daily_check(repo, tmp_path, monkeypatch, runs):
    code, fake = _send(repo, tmp_path, monkeypatch, runs=runs)
    assert code == HELD_EXIT
    assert [c["mode"] for c in fake.calls] == ["draft"]
    assert not (repo.root / "posts").exists()


def test_send_held_without_a_working_summary_key(repo, tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    code, fake = _send(repo, tmp_path, monkeypatch, runs=6)
    assert code == HELD_EXIT
    assert [c["mode"] for c in fake.calls] == ["draft"]
    assert not (repo.root / "posts").exists()


def test_send_held_when_a_summary_call_fails(repo, tmp_path, monkeypatch):
    from conftest import gh_week
    g = gh_week(orgs=[run.github.OrgWeek("NASA", "nasa", 1, 1)],
                items=[{"org": "nasa", "repo": "cpr", "kind": "pr", "title": "Fix login", "url": "https://github.com/nasa/cpr/pull/1"}])
    monkeypatch.setattr(run.github, "build", lambda start, end, **k: g)
    monkeypatch.setattr(run.summaries, "summarize_org", lambda *a, **k: ([], ["call failed"]))
    code, fake = _send(repo, tmp_path, monkeypatch, runs=6)
    assert code == HELD_EXIT
    assert [c["mode"] for c in fake.calls] == ["draft"]


def test_send_held_when_github_lookups_fail(repo, tmp_path, monkeypatch):
    from conftest import gh_week
    g = gh_week(repos_failed=["fema"], orgs_listed=38)
    monkeypatch.setattr(run.github, "build", lambda start, end, **k: g)
    code, fake = _send(repo, tmp_path, monkeypatch, runs=6)
    assert code == HELD_EXIT and [c["mode"] for c in fake.calls] == ["draft"]


def test_gone_repo_alone_does_not_hold(repo, tmp_path, monkeypatch):
    from conftest import gh_week
    g = gh_week(agents={"commits": 0, "prs": 0, "agent_commits": 0, "agent_prs": 0, "by_agent": {}, "by_org": {},
                        "by_org_agent": {}, "unchecked": [], "gone": ["o/gone"], "examples": []})
    monkeypatch.setattr(run.github, "build", lambda start, end, **k: g)
    code, fake = _send(repo, tmp_path, monkeypatch, runs=6)
    assert code == 0 and fake.calls[0]["mode"] == "send"


def test_example_draft_never_posts(repo, tmp_path, monkeypatch):
    small(repo)
    fake = FakeSend("sent")
    monkeypatch.setattr("topic_mail.send", fake)
    monkeypatch.setattr(run, "daily_runs", lambda s, e: 6)
    assert run.main(["--week", "2026-11-23", "--mode", "draft", "--example", "--offline", "--root",
                     str(repo.root), "--out", str(tmp_path / "out")]) == 0
    assert fake.calls[0]["edition"] == "2026-11-23-example"
    assert fake.calls[0]["subject"].startswith("[Example] ")
    assert not (repo.root / "posts").exists()


def test_quiet_week_sends_nothing(repo, tmp_path, monkeypatch):
    repo.dotgov("2026-11-16", {"a.gov": (DHS, "")})
    repo.ct("2026-11-16", {"a.gov": ["a.gov"]})
    repo.state({"a.gov": "2026-11-29", "usps.com": "2026-11-29"})
    fake = FakeSend("sent")
    monkeypatch.setattr("topic_mail.send", fake)
    monkeypatch.setattr(run, "daily_runs", lambda s, e: 7)
    assert run.main(["--week", "2026-11-23", "--mode", "send", "--root", str(repo.root),
                     "--out", str(tmp_path / "out")]) == 0
    assert fake.calls == []


@pytest.mark.parametrize("runs,held", [(3, True), (4, False), (7, False)])
def test_send_needs_more_than_one_good_daily_check(repo, tmp_path, monkeypatch, runs, held):
    code, fake = _send(repo, tmp_path, monkeypatch, runs=runs)
    assert (code == HELD_EXIT) is held
    assert [c["mode"] for c in fake.calls] == (["draft"] if held else ["send"])


def test_send_held_when_crtsh_never_answered_for_a_tenth_of_the_domains(repo, tmp_path, monkeypatch, capsys):
    stale = {"a.gov": "2026-11-29", "new.gov": "2026-11-10", "usps.com": "2026-11-10"}   # two of three unchecked all week
    code, fake = _send(repo, tmp_path, monkeypatch, runs=7, state=stale)
    assert code == HELD_EXIT and [c["mode"] for c in fake.calls] == ["draft"]
    assert "didn't answer all week" in capsys.readouterr().err
