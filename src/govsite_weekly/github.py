"""The GitHub section: activity in federal agencies' public GitHub organizations during the week, and the public
repositories they created in it.

Activity comes from the federal GitHub activity tracker (abigailhaddad/government_github), which saves each day's
data to the Hugging Face dataset abigailhaddad/federal-github-activity as daily/<date>.json. Each file has, per
organization, every commit (on each repository's default branch, dated by the commit's author date, UTC) and every
pull request (dated by when it was opened) from the 30 days up to the day it was made, with links. The tracker runs at
02:00 UTC, so the file dated the Monday after a week covers the whole week.

pick_file uses the first daily file dated after the week's Sunday whose 30 days still reach back to the week's
Monday: a rerun builds the same section. If there is none yet, it uses the newest file from inside the week and the
section says the data stops at that file's time (complete is False); the send is then held (run.py).

Activity by automated accounts is not counted; how much was left out is shown. An account is automated when its
name ends in "[bot]" (dependabot[bot], github-actions[bot]) or is in AUTOMATED: names in the 30 days to Dec 5, 2026
that are plainly machines but don't say "[bot]" ("syncbot" marks ncbi's nightly builds; "open-nasa-robot" commits
"automatic submission from Web App"). There is no looser pattern, because one would catch people ("zacharybottorff").
Other names that look automated (LOOKS_AUTOMATED) are still counted and listed in the run's JSON (possible_bots) so
the list can be extended. Counts are per organization; an organization is listed when it had any activity left.

New repositories come from GitHub's API when the email is built: each tracked organization's public repositories,
newest first, kept when created_at falls in the week (UTC). An organization whose list couldn't be read is named in
the email. A repository made public in the week but created earlier is not found this way.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DATASET = "abigailhaddad/federal-github-activity"
TREE_URL = f"https://huggingface.co/api/datasets/{DATASET}/tree/main/daily"
FILE_URL = f"https://huggingface.co/datasets/{DATASET}/resolve/main/daily/{{day}}.json"
REPO_URL = "https://api.github.com/repos/{org}/{name}"
REPOS_URL = "https://api.github.com/orgs/{org}/repos?type=public&sort=created&direction=desc&per_page=100&page={page}"
WINDOW_DAYS = 30    # days each daily file covers, its own day included (fetch_github_activity.py days_back)
MAX_PAGES = 5       # new-repository pages read per organization (100 a page, newest first)
BOT = re.compile(r"\[bot\]$", re.I)
AUTOMATED = {"automated", "cfpbot", "cmu-delphi-deploy-machine", "github action", "github-actions", "influcast-bot",
             "lestarch-autobot", "open-nasa-robot", "syncbot"}
LOOKS_AUTOMATED = re.compile(r"bot|automat|deploy|action|\bci\b", re.I)
UA = "govsite-watch (https://github.com/abigailhaddad/govsite-watch)"


@dataclass
class OrgWeek:
    agency: str                 # the tracker's name for the agency
    org: str                    # the GitHub organization
    commits: int
    prs: int
    repos: list[tuple[str, str, int]] = field(default_factory=list)   # (name, url, commits + PRs), busiest first

    @property
    def total(self) -> int:
        return self.commits + self.prs


@dataclass
class GitHubWeek:
    file_day: str               # the daily file used
    generated_at: str           # when the tracker made it (UTC)
    complete: bool              # its 30 days cover the whole week
    tracked: int                # organizations in the file
    orgs: list[OrgWeek] = field(default_factory=list)    # with activity left after bots, busiest first
    commits: int = 0
    prs: int = 0
    bot_commits: int = 0
    bot_prs: int = 0
    new_repos: list[dict] | None = None    # None: not looked up
    repos_failed: list[str] = field(default_factory=list)
    orgs_listed: int = 0              # organizations whose repository lists were asked for
    possible_bots: dict[str, int] = field(default_factory=dict)   # counted, but the name looks automated
    descriptions: dict[str, str] = field(default_factory=dict)    # repository URL -> its GitHub description
    items: list[dict] = field(default_factory=list)   # every counted commit and PR: org, repo, kind, id, title, url
    agents: dict | None = None        # agents.AgentWeek as a dict; None: not looked up
    summaries: dict[str, list] = field(default_factory=dict)      # org -> checked summary sentences (summaries.py)
    summary_error: str | None = None   # no API key, or a call that failed (summaries.py); holds a send (run.py)

    @property
    def lookup_failures(self) -> list[str]:
        """What GitHub didn't answer for, apart from repositories that are gone: a send is held on any (run.py)."""
        failed = [f"{o}'s repository list" for o in self.repos_failed]
        return failed + [f"{r} (agent signatures)" for r in (self.agents or {}).get("unchecked", [])]

    @property
    def empty(self) -> bool:
        return not (self.orgs or self.new_repos)


GONE = (404, 410, 451)   # a repository deleted, renamed away or made private: listed, never retried, doesn't hold
TRIES = 4
WAIT_BUDGET = [900.0]    # seconds the whole run may spend waiting out rate limits and errors


def _wait_for(exc: Exception, attempt: int) -> float | None:
    """Seconds to wait before retrying, or None when retrying won't help (a 404, a 401, a bad request)."""
    if isinstance(exc, HTTPError):
        h = exc.headers or {}
        limited = exc.code == 429 or (exc.code == 403 and (h.get("Retry-After") or h.get("X-RateLimit-Remaining") == "0"))
        if limited:
            if h.get("Retry-After"):
                return float(h["Retry-After"])
            if h.get("X-RateLimit-Reset"):
                return max(1.0, float(h["X-RateLimit-Reset"]) - time.time() + 2)
            return 60.0
        return 2.0 * 2 ** attempt if exc.code >= 500 else None
    return 2.0 * 2 ** attempt if isinstance(exc, (URLError, TimeoutError, ConnectionError)) else None


def _get_json(url: str, token: str | None = None, sleep: Callable = time.sleep):
    """GET a JSON URL. Rate limits (429, or 403 with no requests left), 5xx answers and network errors are retried,
    waiting as GitHub asks, within WAIT_BUDGET for the whole run; anything else, or a wait past the budget, raises."""
    headers = {"User-Agent": UA}
    if token:
        headers |= {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28"}
    for attempt in range(TRIES):
        try:
            with urlopen(Request(url, headers=headers), timeout=60) as r:
                return json.loads(r.read())
        except Exception as exc:
            wait = _wait_for(exc, attempt)
            if wait is None or attempt == TRIES - 1 or wait > WAIT_BUDGET[0]:
                raise
            WAIT_BUDGET[0] -= wait
            print(f"retrying in {wait:.0f}s after {exc!r}"[:200], file=sys.stderr)
            sleep(wait)


def is_bot(author: str) -> bool:
    """Automation that isn't counted. An AI coding agent's account (agents.ACCOUNTS: copilot-swe-agent[bot]) is
    counted as work, and shown as signed by the agent."""
    from .agents import ACCOUNTS
    a = author.strip().lower()
    return a not in ACCOUNTS and (bool(BOT.search(author)) or a in AUTOMATED)


def pick_file(days: list[str], start: dt.date, end: dt.date) -> tuple[str, bool] | None:
    """(day, complete) for the daily file to use, or None when no file covers any of the week."""
    last_ok = start + dt.timedelta(days=WINDOW_DAYS - 1)   # a later file's 30 days start after the Monday
    after = sorted(d for d in days if end < dt.date.fromisoformat(d) <= last_ok)
    if after:
        return after[0], True
    inside = sorted(d for d in days if start <= dt.date.fromisoformat(d) <= end)
    return (inside[-1], False) if inside else None


def summarize(data: dict, start: dt.date, end: dt.date, file_day: str, complete: bool) -> GitHubWeek:
    days = [(start + dt.timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    g = GitHubWeek(file_day=file_day, generated_at=data.get("generated_at", ""), complete=complete,
                   tracked=len(data["agencies"]))
    for agency, v in data["agencies"].items():
        commits = prs = 0
        per_repo: Counter = Counter()
        for day in days:
            x = (v.get("daily_activity") or {}).get(day) or {}
            for c in x.get("commit_links") or []:
                if is_bot(c.get("author") or ""):
                    g.bot_commits += 1
                    continue
                _watch(g, c.get("author") or "")
                g.items.append({"org": v.get("org_name") or "", "repo": c["repo_name"], "kind": "commit",
                                "id": c.get("sha") or "", "title": c.get("message") or "",
                                "url": c.get("html_url") or "", "author": c.get("author") or ""})
                commits += 1
                per_repo[(c["repo_name"], c["repo_url"])] += 1
            for p in x.get("pr_links") or []:
                if is_bot(p.get("author") or ""):
                    g.bot_prs += 1
                    continue
                _watch(g, p.get("author") or "")
                g.items.append({"org": v.get("org_name") or "", "repo": p["repo_name"], "kind": "pr",
                                "id": p.get("number"), "title": p.get("title") or "",
                                "url": p.get("html_url") or "", "author": p.get("author") or ""})
                prs += 1
                per_repo[(p["repo_name"], p["repo_url"])] += 1
        g.commits += commits
        g.prs += prs
        if commits or prs:
            repos = sorted(((n, u, k) for (n, u), k in per_repo.items()), key=lambda r: (-r[2], r[0].lower()))
            g.orgs.append(OrgWeek(agency, v.get("org_name") or "", commits, prs, repos))
    g.orgs.sort(key=lambda o: (-o.total, o.agency))
    return g


def _watch(g: GitHubWeek, author: str) -> None:
    if LOOKS_AUTOMATED.search(author):
        g.possible_bots[author] = g.possible_bots.get(author, 0) + 1


def created_in(org: str, start: dt.date, end: dt.date, get: Callable, token: str | None) -> list[dict]:
    """The organization's public repositories created in the week, oldest first. Raises when GitHub doesn't answer."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        rows = get(REPOS_URL.format(org=org, page=page), token)
        for r in rows:
            day = (r.get("created_at") or "")[:10]
            if day and start.isoformat() <= day <= end.isoformat():
                out.append({"name": r["full_name"], "url": r["html_url"], "created": day,
                            "description": r.get("description") or "", "fork": bool(r.get("fork")),
                            "org": org})
        if len(rows) < 100 or not rows or (rows[-1].get("created_at") or "")[:10] < start.isoformat():
            break
    return sorted(out, key=lambda r: (r["created"], r["name"].lower()))


def describe(g: GitHubWeek, orgs: int, repos: int, get: Callable, token: str | None) -> None:
    """GitHub's description of the `repos` most active repositories of the `orgs` busiest organizations (the ones
    the email names). A repository GitHub doesn't answer for, or with no description, is shown without one."""
    for o in g.orgs[:orgs]:
        for name, url, _ in o.repos[:repos]:
            try:
                d = get(REPO_URL.format(org=o.org, name=name), token).get("description") or ""
            except Exception as exc:
                print(f"could not read {o.org}/{name}: {exc!r}", file=sys.stderr)
                continue
            if d:
                g.descriptions[url] = d


def build(start: dt.date, end: dt.date, get: Callable = _get_json, lookup_repos: bool = True,
          describe_top: tuple[int, int] = (10, 3)) -> GitHubWeek | None:
    """The week's GitHub section, or None when the tracker's files couldn't be read or none covers the week.
    describe_top: (organizations, repositories each) whose descriptions are looked up (digest.ORG_CAP, REPOS_SHOWN)."""
    try:
        days = [p["path"][len("daily/"):-len(".json")] for p in get(TREE_URL, None)
                if p.get("path", "").startswith("daily/") and p["path"].endswith(".json")]
        picked = pick_file(days, start, end)
        if picked is None:
            print(f"no federal-github-activity file covers {start} to {end}", file=sys.stderr)
            return None
        data = get(FILE_URL.format(day=picked[0]), None)
    except Exception as exc:   # reported as "not available", which holds a send
        print(f"could not read federal-github-activity: {exc!r}", file=sys.stderr)
        return None
    g = summarize(data, start, end, *picked)
    if lookup_repos:
        token = os.environ.get("GITHUB_TOKEN")
        describe(g, *describe_top, get, token)
        from . import agents
        want: dict = {}
        for it in g.items:
            w = want.setdefault((it["org"], it["repo"]), {"shas": set(), "prs": set()})
            (w["shas"] if it["kind"] == "commit" else w["prs"]).add(it["id"])
        a = agents.scan(want, start, get, token)
        g.agents = {"commits": a.commits, "prs": a.prs, "agent_commits": a.agent_commits, "agent_prs": a.agent_prs,
                    "by_agent": dict(a.by_agent.most_common()), "by_org": a.by_org,
                    "by_org_agent": {o: dict(c.most_common()) for o, c in a.by_org_agent.items()}, "unchecked": a.unchecked, "gone": a.gone,
                    "examples": a.examples}
        g.new_repos = []
        for agency, v in data["agencies"].items():
            org = v.get("org_name")
            if not org or v.get("exists") is False:
                continue
            g.orgs_listed += 1
            try:
                g.new_repos += [r | {"agency": agency} for r in created_in(org, start, end, get, token)]
            except Exception as exc:   # held (lookup_failures), whatever the error: an organization doesn't vanish
                print(f"could not list {org}'s repositories: {exc!r}", file=sys.stderr)
                g.repos_failed.append(org)
        g.new_repos.sort(key=lambda r: (r["created"], r["name"].lower()))
    return g
