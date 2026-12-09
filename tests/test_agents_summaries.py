"""AI coding agent signatures (agents.py) and Claude's checked summaries (summaries.py), and how they show."""
import datetime as dt

from topic_mail import checks, how_url

from govsite_weekly import agents, digest, github, summaries
from govsite_weekly.text import REPO_URL
from govsite_weekly.week import Week
from conftest import WATCH, gh_week


def test_agent_in():
    assert agents.agent_in("Fix it\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>") == "Claude"
    assert agents.agent_in("x\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)") == "Claude"
    assert agents.agent_in("Add tests", "copilot-swe-agent[bot]") == "GitHub Copilot"
    assert agents.agent_in("Task: https://chatgpt.com/codex/tasks/abc") == "Codex"
    assert agents.agent_in("co-authored-by: Cursor Agent <cursoragent@cursor.com>") == "Cursor"
    # a person named Claude in prose, or Copilot mentioned in a title, isn't a signature
    assert agents.agent_in("Thanks to Claude Shannon for the idea; works with Copilot now") is None
    assert agents.agent_in("Bump deps", "dependabot[bot]") is None
    assert github.is_bot("copilot-swe-agent[bot]") is False and github.is_bot("dependabot[bot]") is True


def test_scan_counts_only_the_tracker_items():
    commits = [{"sha": "aaaaaaa111", "html_url": "u1", "author": {"login": "pat"}, "committer": {"login": "web-flow"},
                "commit": {"message": "Add map\n\nCo-authored-by: Claude <noreply@anthropic.com>",
                           "author": {"name": "Pat"}}},
               {"sha": "bbbbbbb222", "html_url": "u2", "author": None, "committer": None,
                "commit": {"message": "Fix typo", "author": {"name": "Sam"}}},
               {"sha": "ccccccc333", "html_url": "u3", "author": None, "committer": None,      # not in the tracker
                "commit": {"message": "x\n\nCo-authored-by: Claude", "author": {"name": "Sam"}}}]
    pulls = [{"number": 7, "html_url": "p7", "title": "New page", "body": "", "user": {"login": "Copilot"},
              "created_at": "2026-11-24T00:00:00Z"}]

    def get(url, token):
        if "/pulls" in url:
            return pulls
        if "fails" in url:
            raise OSError("500")
        return commits
    a = agents.scan({("o", "r"): {"shas": {"aaaaaaa", "bbbbbbb"}, "prs": {7}},
                     ("o", "fails"): {"shas": {"ddddddd"}, "prs": set()}}, dt.date(2026, 11, 23), get, None)
    assert (a.commits, a.prs, a.agent_commits, a.agent_prs) == (2, 1, 1, 1)
    assert dict(a.by_agent) == {"Claude": 1, "GitHub Copilot": 1}
    assert a.by_org == {"o": [2, 3]} and a.unchecked == ["o/fails"]


ITEMS = [{"org": "nasa", "repo": "aegis", "kind": "pr", "id": 4, "title": "Add flood map layer for 2026 data",
          "url": "https://github.com/nasa/aegis/pull/4", "author": "a"},
         {"org": "nasa", "repo": "cpr", "kind": "commit", "id": "abc1234", "title": "Fix login timeout",
          "url": "https://github.com/nasa/cpr/commit/abc1234", "author": "b"}]


def fake(sentences):
    return lambda prompt: summaries.OrgSummary(sentences=[summaries.Sentence(text=t, item_ids=i) for t, i in sentences])


def test_summary_checks():
    kept, dropped = summaries.summarize_org("nasa", "NASA", ITEMS, {}, "2026-11-23", "2026-11-29", call=fake([
        ("Work on `aegis` added a flood map layer for 2026 data.", ["P1"]),
        ("A second sentence is ignored.", ["C2"])]))
    assert [k["text"] for k in kept] == ["Work on `aegis` added a flood map layer for 2026 data."] and not dropped
    assert kept[0]["items"] == ["https://github.com/nasa/aegis/pull/4"]
    _, dropped = summaries.summarize_org("nasa", "NASA", ITEMS, {}, "a", "b", call=fake([("`cpr` fixed 3 login bugs.", ["C2"])]))
    assert "number not in the cited titles: 3" in dropped[0] and len(dropped) == summaries.TRIES
    answers = iter([[("`cpr` fixed 3 login bugs.", ["C2"])], [("`cpr` fixed a login timeout.", ["C2"])]])
    prompts = []
    kept, dropped = summaries.summarize_org("nasa", "NASA", ITEMS, {}, "a", "b",
                                            call=lambda p: (prompts.append(p), fake(next(answers))(p))[1])
    assert kept[0]["text"] == "`cpr` fixed a login timeout." and len(dropped) == 1
    assert "was rejected (number not in the cited titles: 3)" in prompts[1]
    for text, ids, why in (("Fixed login.", ["C9"], "not in the list"), ("Fixed login.", [], "cites nothing"),
                           ("A major fix to `cpr`.", ["C2"], "banned word"),
                           ("Fixed `other-repo`.", ["C2"], "not in the week"),
                           ("Fixed several login bugs in `cpr`.", ["C2"], "counting word")):
        _, dropped = summaries.summarize_org("nasa", "NASA", ITEMS, {}, "a", "b", call=fake([(text, ids)]))
        assert why in dropped[0], (text, dropped)


def test_no_key_no_summaries(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 1, 1)], items=ITEMS)
    assert summaries.build(g, 10, "a", "b") == {} and g.summaries == {}
    assert g.summary_error == "no ANTHROPIC_API_KEY"


def test_failed_call_sets_error_but_dropped_sentence_does_not():
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 1, 1)], items=ITEMS)
    assert summaries.build(g, 10, "a", "b", call=lambda prompt: None) == {"nasa": ["call failed"]}
    assert g.summary_error and "nasa" in g.summary_error
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 1, 1)], items=ITEMS)
    summaries.build(g, 10, "a", "b", call=fake([("`cpr` fixed 3 login bugs.", ["C2"])]))   # fails the checks
    assert g.summary_error is None and g.summaries == {}


def test_rendering_summary_agents_and_footer():
    o = github.OrgWeek("NASA", "nasa", 1, 1, [("aegis", "https://github.com/nasa/aegis", 1),
                                             ("cpr", "https://github.com/nasa/cpr", 1)])
    g = gh_week(orgs=[o], commits=1, prs=1, items=ITEMS,
                summaries={"nasa": [{"text": "Work on `aegis` added a flood map layer.", "items": []}]},
                agents={"commits": 1, "prs": 1, "agent_commits": 0, "agent_prs": 1, "by_agent": {"Claude": 1},
                        "by_org": {"nasa": [1, 2], "cfpb": [0, 5]}, "by_org_agent": {"nasa": {"Claude": 1}}, "unchecked": [],
                        "examples": [{"org": "nasa", "repo": "aegis", "kind": "pr", "agent": "Claude",
                                      "url": "https://github.com/nasa/aegis/pull/4", "title": "Add flood map layer"}]})
    w = Week(dt.date(2026, 11, 23), dt.date(2026, 11, 29), first_ct_copy="2026-09-26", first_dotgov_copy="2026-09-25")
    b = digest.body(w, {}, {}, WATCH, digest.list_url("2026-11-23"), g)
    assert ("- **NASA** · [nasa](https://github.com/nasa) · 1 commit · 1 pull request · 1 say an AI agent helped"
            "  \n  Work on [aegis](https://github.com/nasa/aegis) added a flood map layer.  \n  [aegis](https://github.com/nasa/aegis) (1 commit or pull request)") in b
    assert ("1 of this week's 2 commits and pull requests say an AI coding agent helped make them (50%), all of them Claude. Many "
            "people use these tools without saying so, so the real share is higher.") in b
    assert "- [Add flood map layer](https://github.com/nasa/aegis/pull/4) · nasa/aegis · Claude" in b
    sec = b.split("## AI agents in agencies' code")[1].split("## ")[0]
    assert "- **NASA** · [nasa](https://github.com/nasa) · 1 of 2 (50%) · Claude 1" in sec
    assert "None said so in cfpb." in sec       # an org not in g.orgs is named by its login
    assert sec.index("50%") < sec.index("Examples:") < sec.index("Add flood map layer")
    # "Claude" in the agents section is data (an agent's name), which topic-mail's house check can't tell apart
    head, rest = b.split("## AI agents in agencies' code")
    assert not checks.footer_problems(head + "## " + rest.split("## ", 1)[1], how_url(digest.SLUG), REPO_URL,
                                      claude=True)
    assert not checks.list_problems(b)


def test_spread_takes_one_per_repository_in_turn():
    ex = [{"org": "c", "repo": "hub", "n": i} for i in range(5)] + [{"org": "n", "repo": "g", "n": 9}]
    assert [(x["repo"], x["n"]) for x in digest.spread(ex, 3)] == [("hub", 0), ("g", 9), ("hub", 1)]


def test_several_agents_are_listed_by_count():
    g = gh_week(orgs=[github.OrgWeek("NASA", "nasa", 5, 0)], commits=5,
                agents={"commits": 5, "prs": 0, "agent_commits": 3, "agent_prs": 0,
                        "by_agent": {"Claude": 2, "GitHub Copilot": 1}, "by_org": {"nasa": [3, 5]},
                        "by_org_agent": {"nasa": {"Claude": 2, "GitHub Copilot": 1}}, "unchecked": [], "examples": []})
    text = "\n\n".join(digest.agent_blocks(g))
    assert "3 of this week's 5 commits and pull requests say an AI coding agent helped make them (60%): Claude 2 and GitHub Copilot 1." in text
    assert "3 of 5 (60%) · Claude 2 and GitHub Copilot 1" in text
