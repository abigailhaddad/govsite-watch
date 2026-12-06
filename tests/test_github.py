"""The GitHub section: which tracker file, what is counted, new repositories, the lines, the casing of descriptions,
and the send held when the tracker's data doesn't cover the week."""
import datetime as dt
import re

import pytest
from topic_mail import HELD_EXIT, checks

import govsite_weekly.github as github
import govsite_weekly.run as run
from govsite_weekly import digest
from govsite_weekly.casing import calm
from govsite_weekly.week import Week
from conftest import DHS, EOP, WATCH, gh_week
from govsite_weekly.text import TEXT

TEXT_SHORT = TEXT["short_github"]

START, END = dt.date(2026, 11, 23), dt.date(2026, 11, 29)


def test_pick_file():
    days = ["2026-11-27", "2026-11-29", "2026-11-30", "2026-12-01"]
    assert github.pick_file(days, START, END) == ("2026-11-30", True)          # the first file after the Sunday
    assert github.pick_file(["2026-12-01"], START, END) == ("2026-12-01", True)  # Nov 30's missing: the next one
    # a file whose 30 days start after the Monday doesn't cover the week
    assert github.pick_file(["2026-12-22", "2026-12-23"], START, END) == ("2026-12-22", True)
    assert github.pick_file(["2026-12-23"], START, END) is None
    assert github.pick_file(["2026-11-27", "2026-11-29"], START, END) == ("2026-11-29", False)   # week not over
    assert github.pick_file(["2026-11-20"], START, END) is None


def day(commits=(), prs=()):
    return {"commit_links": [{"repo_name": r, "repo_url": f"https://github.com/o/{r}", "author": a}
                             for r, a in commits],
            "pr_links": [{"repo_name": r, "repo_url": f"https://github.com/o/{r}", "author": a} for r, a in prs]}


DATA = {"generated_at": "2026-11-30T02:14:09.123", "agencies": {
    "National Security Agency": {"org_name": "NationalSecurityAgency", "exists": True, "daily_activity": {
        "2026-11-22": day(commits=[("ghidra", "x")]),                     # the Sunday before: not counted
        "2026-11-23": day(commits=[("ghidra", "a"), ("ghidra", "b"), ("emissary", "c")],
                          prs=[("ghidra", "dependabot[bot]")]),
        "2026-11-29": day(commits=[("ghidra", "github-actions[bot]"), ("ghidra", "syncbot"), ("ghidra", "deploy-o")],
                          prs=[("emissary", "outsider")]),
        "2026-11-30": day(commits=[("ghidra", "a")])}},                    # the Monday after: not counted
    "Peace Corps": {"org_name": "peacecorps", "exists": True, "daily_activity": {"2026-11-24": day()}},
    "General Services Administration": {"org_name": "18f", "exists": True, "daily_activity": {
        "2026-11-25": day(commits=[("site", "z")])}},
}}


def test_summarize_counts_the_week_without_bots():
    g = github.summarize(DATA, START, END, "2026-11-30", True)
    assert (g.commits, g.prs, g.bot_commits, g.bot_prs, g.tracked) == (5, 1, 2, 1, 3)
    assert g.possible_bots == {"deploy-o": 1}         # counted, flagged for a look
    assert github.is_bot("Talbot") is False and github.is_bot("zacharybottorff") is False
    assert [o.org for o in g.orgs] == ["NationalSecurityAgency", "18f"]    # busiest first; no activity, not listed
    nsa = g.orgs[0]
    assert (nsa.commits, nsa.prs) == (4, 1)
    assert nsa.repos == [("ghidra", "https://github.com/o/ghidra", 3), ("emissary", "https://github.com/o/emissary", 2)]


def repo(name, created, **kw):
    return {"full_name": name, "html_url": f"https://github.com/{name}", "created_at": f"{created}T12:00:00Z", **kw}


def test_created_in_reads_pages_until_before_the_week():
    page1 = [repo(f"o/r{i}", "2026-11-28") for i in range(100)]
    page2 = [repo("o/new", "2026-11-23", description="D", fork=True), repo("o/old", "2026-11-22")]
    calls = []

    def get(url, token):
        calls.append(url)
        return {1: page1, 2: page2}[int(url.rsplit("=", 1)[1])]
    out = github.created_in("o", START, END, get, None)
    assert len(calls) == 2 and len(out) == 101
    assert out[0] == {"name": "o/new", "url": "https://github.com/o/new", "created": "2026-11-23", "description": "D",
                      "fork": True, "org": "o"}


def fake_get(tree, data, repos=None, fail=()):
    def get(url, token):
        if url == github.TREE_URL:
            return [{"path": f"daily/{d}.json"} for d in tree]
        if url.startswith("https://huggingface.co/datasets/"):
            return data
        org = re.search(r"/orgs/([^/]+)/repos", url).group(1)
        if org in fail:
            raise OSError("403")
        return (repos or {}).get(org, [])
    return get


def test_build(monkeypatch):
    monkeypatch.undo()   # the conftest stub replaced github.build; this test is about the real one
    real = github
    g = real.build(START, END, get=fake_get(["2026-11-30"], DATA, {"18f": [repo("18f/new-site", "2026-11-26")]},
                                            fail=("peacecorps",)))
    assert g.file_day == "2026-11-30" and g.complete and g.commits == 5
    assert [r["name"] for r in g.new_repos] == ["18f/new-site"] and g.new_repos[0]["agency"] == \
        "General Services Administration"
    assert g.repos_failed == ["peacecorps"]
    assert real.build(START, END, get=fake_get(["2026-11-01"], DATA)) is None       # no file covers the week

    def broken(url, token):
        raise OSError("down")
    assert real.build(START, END, get=broken) is None


def week():
    return Week(START, END, first_ct_copy="2026-09-26", first_dotgov_copy="2026-09-25")


def render(g):
    return digest.body(week(), {}, {}, WATCH, digest.list_url("2026-11-23"), g)


def test_section_lines():
    g = github.summarize(DATA, START, END, "2026-11-30", True)
    g.descriptions = {"https://github.com/o/ghidra": "Software reverse engineering"}
    g.new_repos = [{"name": "18f/new_site", "url": "https://github.com/18f/new_site", "created": "2026-11-26",
                    "description": "SAMPLE CODE FOR THE NASA API", "fork": False, "org": "18f",
                    "agency": "General Services Administration"},
                   {"name": "18f/copy", "url": "https://github.com/18f/copy", "created": "2026-11-27",
                    "description": "", "fork": True, "org": "18f", "agency": "General Services Administration"}]
    b = render(g)
    sec = b.split("## Agencies on GitHub")[1].split("## New public repositories")[0]
    assert ("in the 3 agency organizations that the [federal GitHub activity tracker]"
            "(https://federal-github-activity.abigailhaddad.com) follows: 5 commits and 1 pull request, in "
            "2 organizations. Another 3 by bots aren't counted.") in sec
    assert ("- **National Security Agency** · [NationalSecurityAgency](https://github.com/NationalSecurityAgency) · "
            "4 commits · 1 pull request  \n  [ghidra](https://github.com/o/ghidra) (3 commits and pull requests): "
            "Software reverse engineering  \n  [emissary](https://github.com/o/emissary) (2 commits and pull "
            "requests)\n") in sec
    assert "- **General Services Administration** · [18f](https://github.com/18f) · 1 commit  \n" in sec
    new = b.split("## New public repositories")[1].split("##")[0]
    assert ("- [18f/new\\_site](https://github.com/18f/new_site) · General Services Administration · created Nov 26"
            "  \n  Sample code for the NASA API") in new
    assert "- [18f/copy](https://github.com/18f/copy) · General Services Administration · created Nov 27 · " \
           "a copy of another repository\n" in new + "\n"
    assert not checks.list_problems(b)
    assert TEXT_SHORT in b                                         # the short note in the email
    full = digest.full_list(week(), {}, {}, WATCH, g)
    assert "main branch" in full and "people outside" in full   # the tracker's limits, in the full list


def test_caps_and_full_list():
    orgs = [github.OrgWeek(f"Agency {i:02d}", f"org{i}", 20 - i, 0,
                           [(f"r{j}", f"https://github.com/org{i}/r{j}", 1) for j in range(5)]) for i in range(12)]
    g = gh_week(orgs=orgs, commits=sum(o.commits for o in orgs))
    b = render(g)
    sec = b.split("## Agencies on GitHub")[1].split("##")[0]
    assert sec.count("\n- ") + sec.startswith("- ") == digest.ORG_CAP
    assert "Agency 09" in sec and "Agency 10" not in sec
    assert "Plus 2 more organizations in the [full list]" in sec
    assert "(1 commit or pull request)  \n  and 2 more repositories" in sec                                   # 3 repositories named, the rest counted
    full = digest.full_list(week(), {}, {}, WATCH, g)
    assert "Agency 11" in full and "and 2 more" not in full and "[r4](https://github.com/org0/r4)" in full
    assert "GitHub activity: the tracker's file for 2026-11-30, made 2026-11-30 02:14 UTC." in full


def test_unavailable_partial_and_failed_notes():
    b = render(None)
    assert "The federal GitHub activity tracker's data couldn't be read this week" in b
    assert "## New public repositories" not in b
    b = render(gh_week(complete=False, generated_at="2026-11-29T02:10:00", repos_failed=["fema", "usda"], orgs_listed=38))
    assert "The tracker's data stops at 2026-11-29 02:10 UTC" in b
    assert "No commits or pull requests in the 38 agency organizations" in b
    assert "No agency organization created" not in b
    assert "None of the 36 agency organizations GitHub listed created a public repository this week." in b
    assert "GitHub didn't list the repositories of fema and usda, so new ones there could be missed." in b


def test_calm():
    assert calm("SAMPLE CODE FOR THE NASA API") == "Sample code for the NASA API"
    assert calm("TOOLS FOR CIO.GOV AND S3 BUCKETS") == "Tools for CIO.GOV and S3 buckets"
    assert calm("Already Mixed Case Text") == "Already Mixed Case Text"
    assert calm("ASCD-CIO") == "ASCD-CIO"          # fewer than three words: left alone
    assert calm("") == ""


def small(repo):
    repo.dotgov("2026-11-16", {"a.gov": (DHS, "")})
    repo.dotgov("2026-11-24", {"a.gov": (DHS, ""), "new.gov": (EOP, "")})
    repo.ct("2026-11-16", {"a.gov": ["a.gov"]})
    repo.state({"a.gov": "2026-11-29", "new.gov": "2026-11-29", "usps.com": "2026-11-29"})


class FakeSend:
    def __init__(self):
        self.calls = []

    def __call__(self, topic, subject, body, edition, mode, preview_to=None):
        self.calls.append(mode)
        return {"action": "created", "id": "e1", "status": "sent" if mode == "send" else "draft", "tag_id": "t1"}


@pytest.mark.parametrize("gh", [None, gh_week(complete=False)])
def test_send_held_when_github_data_does_not_cover_the_week(repo, tmp_path, monkeypatch, gh):
    small(repo)
    fake = FakeSend()
    monkeypatch.setattr("topic_mail.send", fake)
    monkeypatch.setattr(run, "daily_runs", lambda s, e: 7)
    monkeypatch.setattr(run.certs, "first_certs", lambda names, **k: ({n: "2026-11-20" for n in names}, {}))
    monkeypatch.setattr(run.github, "build", lambda s, e, **k: gh)
    code = run.main(["--week", "2026-11-23", "--mode", "send", "--root", str(repo.root), "--out", str(tmp_path / "o")])
    assert code == HELD_EXIT and fake.calls == ["draft"] and not (repo.root / "posts").exists()


def test_github_activity_alone_is_not_a_quiet_week(repo, tmp_path, monkeypatch):
    repo.dotgov("2026-11-16", {"a.gov": (DHS, "")})
    repo.ct("2026-11-16", {"a.gov": ["a.gov"]})
    repo.state({"a.gov": "2026-11-29"})
    g = gh_week(orgs=[github.OrgWeek("National Security Agency", "NationalSecurityAgency", 3, 0)], commits=3)
    monkeypatch.setattr(run.github, "build", lambda s, e, **k: g)
    e = run.build(repo.root, START)
    assert not e["quiet"] and "no new or changed web addresses" in e["body"] and "NationalSecurityAgency" in e["body"]
    assert e["meta"]["github"]["commits"] == 3
    monkeypatch.setattr(run.github, "build", lambda s, e, **k: gh_week())
    assert run.build(repo.root, START)["quiet"]


def test_big_numbers_have_commas():
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 1039, 0)], commits=1039, bot_commits=1200)
    b = render(g)
    assert "1,039 commits" in b and "Another 1,200 by bots" in b and "1039" not in b


def test_describe_and_site_fields():
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 3, 0, [("a", "https://github.com/nasa/a", 2),
                                                            ("b", "https://github.com/nasa/b", 1)])])
    def get(url, token):
        if url.endswith("/b"):
            raise OSError("404")
        return {"description": "Thing A"}
    github.describe(g, 10, 3, get, None)
    assert g.descriptions == {"https://github.com/nasa/a": "Thing A"}
    from govsite_weekly import sites
    body = ('<html><head><title> Eat &amp; Real\n Food </title><meta property="og:description" content="OG">'
            '<meta content="Main desc" name="description"></head>')
    assert sites.page_fields(body) == ("Eat & Real Food", "Main desc")
    assert sites.peek("x.gov", lambda u: (200, "https://www.x.gov/", body))["status"] == "page"
    assert sites.peek("x.gov", lambda u: (200, "https://login.example.com/a", body))["host"] == "login.example.com"


def _http(code, headers=None):
    from email.message import Message
    from urllib.error import HTTPError
    m = Message()
    for k, v in (headers or {}).items():
        m[k] = v
    return HTTPError("https://api.github.com/x", code, "x", m, None)


def test_get_json_retries_rate_limits_and_errors(monkeypatch):
    import io
    answers = [_http(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "0"}), _http(429, {"Retry-After": "7"}),
               _http(502), io.BytesIO(b'{"ok": 1}')]
    def fake_urlopen(req, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        class R:
            def __enter__(self): return a
            def __exit__(self, *x): return False
        return R()
    monkeypatch.setattr(github, "urlopen", fake_urlopen)
    monkeypatch.setattr(github, "WAIT_BUDGET", [900.0])
    waits = []
    assert github._get_json("https://api.github.com/x", "tok", sleep=waits.append) == {"ok": 1}
    assert waits[1] == 7 and waits[2] == 8.0 and len(waits) == 3


def test_get_json_does_not_retry_gone_or_past_budget(monkeypatch):
    calls = []
    def fake_urlopen(req, timeout):
        calls.append(1)
        raise answers[0]
    monkeypatch.setattr(github, "urlopen", fake_urlopen)
    monkeypatch.setattr(github, "WAIT_BUDGET", [900.0])
    for answers in ([_http(404)], [_http(403)], [_http(429, {"Retry-After": "3600"})]):
        calls.clear()
        with pytest.raises(Exception):
            github._get_json("https://api.github.com/x", "tok", sleep=lambda s: None)
        assert len(calls) == 1


def test_gone_repo_listed_failed_repo_holds():
    from govsite_weekly import agents
    def get(url, token):
        if "/gone/" in url:
            raise _http(404)
        raise _http(500)
    import govsite_weekly.github as gh
    old = gh.TRIES
    gh.TRIES = 1
    try:
        a = agents.scan({("o", "gone"): {"shas": {"abc1234"}, "prs": set()},
                         ("o", "flaky"): {"shas": {"abc1234"}, "prs": set()}}, dt.date(2026, 11, 23), get, None)
    finally:
        gh.TRIES = old
    assert a.gone == ["o/gone"] and a.unchecked == ["o/flaky"]
    g = gh_week(agents={"unchecked": a.unchecked, "gone": a.gone}, repos_failed=["fema"])
    assert g.lookup_failures == ["fema's repository list", "o/flaky (agent signatures)"]
