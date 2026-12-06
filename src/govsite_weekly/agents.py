"""Which of the week's commits and pull requests carry an AI coding agent's signature.

The tracker keeps only the first 80 characters of a commit message and the author's name, and agents sign in the full
message ("Co-Authored-By: Claude", "Generated with [Claude Code]") or as their own account (copilot-swe-agent[bot]).
So for each repository with activity in the week, GitHub's API is asked for the full commits and pull requests, and
each item the tracker counted (matched by commit SHA or pull request number, so both count the same set) is checked.

A signature is one of:
- the item's account is an agent's (ACCOUNTS: the GitHub Copilot coding agent, Devin, Claude, Codex, Cursor, Jules,
  Amazon Q);
- a commit's Co-authored-by trailer names an agent (CO_AUTHORS);
- the text has a tool's own marker (MARKERS: "Generated with Claude Code", a Codex task link).

Only work that says so is found: an agent used without a trailer or marker leaves no trace, so the share is a floor.
A repository GitHub doesn't answer for is named, and its items count as unchecked, not unsigned.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable

from .github import GONE

COMMITS_URL = "https://api.github.com/repos/{org}/{name}/commits?since={since}&per_page=100&page={page}"
PULLS_URL = "https://api.github.com/repos/{org}/{name}/pulls?state=all&sort=created&direction=desc&per_page=100&page={page}"
MAX_PAGES = 10

# Agent accounts (login, lower case) -> the agent's name as the email writes it
ACCOUNTS = {
    "copilot-swe-agent[bot]": "GitHub Copilot", "copilot": "GitHub Copilot",
    "devin-ai-integration[bot]": "Devin", "claude[bot]": "Claude", "claude": "Claude",
    "chatgpt-codex-connector[bot]": "Codex", "openai-codex[bot]": "Codex",
    "cursor[bot]": "Cursor", "cursoragent": "Cursor", "google-labs-jules[bot]": "Jules",
    "amazon-q-developer[bot]": "Amazon Q",
}
# A Co-authored-by trailer naming one of these
CO_AUTHORS = [(re.compile(p, re.I), name) for p, name in (
    (r"^co-authored-by:.*\bclaude\b", "Claude"), (r"^co-authored-by:.*\bcopilot\b", "GitHub Copilot"),
    (r"^co-authored-by:.*\bcursor", "Cursor"), (r"^co-authored-by:.*\bcodex\b", "Codex"),
    (r"^co-authored-by:.*\bdevin\b", "Devin"), (r"^co-authored-by:.*\bgemini\b", "Gemini"),
    (r"^co-authored-by:.*\baider\b", "Aider"), (r"^co-authored-by:.*\bjules\b", "Jules"))]
MARKERS = [(re.compile(p, re.I), name) for p, name in (
    (r"generated with \[?claude code", "Claude"), (r"chatgpt\.com/codex", "Codex"),
    (r"app\.devin\.ai/sessions", "Devin"), (r"cursor\.com/agents", "Cursor"))]


def agent_in(text: str, *logins: str) -> str | None:
    """The agent that signed this item, or None."""
    for login in logins:
        if (login or "").strip().lower() in ACCOUNTS:
            return ACCOUNTS[login.strip().lower()]
    for line in (text or "").splitlines():
        for rx, name in CO_AUTHORS:
            if rx.search(line.strip()):
                return name
    for rx, name in MARKERS:
        if rx.search(text or ""):
            return name
    return None


@dataclass
class AgentWeek:
    commits: int = 0               # tracker items checked
    prs: int = 0
    agent_commits: int = 0
    agent_prs: int = 0
    by_agent: Counter = field(default_factory=Counter)        # agent -> items
    by_org: dict[str, list[int]] = field(default_factory=dict)  # org -> [agent items, items checked]
    by_org_agent: dict[str, Counter] = field(default_factory=dict)  # org -> agent -> items
    unchecked: list[str] = field(default_factory=list)         # org/repo GitHub didn't answer for (holds a send)
    gone: list[str] = field(default_factory=list)              # org/repo GitHub says is gone (404/410/451): listed only
    examples: list[dict] = field(default_factory=list)         # signed items: org, repo, kind, title, url, agent


def scan(items: dict, start: dt.date, get: Callable, token: str | None) -> AgentWeek:
    """items: {(org, repo): {"shas": {sha7}, "prs": {number}}} from the tracker's week."""
    a = AgentWeek()
    since = f"{start.isoformat()}T00:00:00Z"
    for (org, name), want in sorted(items.items()):
        try:
            commits = _pages(lambda p: COMMITS_URL.format(org=org, name=name, since=since, page=p), get, token,
                             stop=lambda rows: False) if want["shas"] else []
            pulls = _pages(lambda p: PULLS_URL.format(org=org, name=name, page=p), get, token,
                           stop=lambda rows: (rows[-1].get("created_at") or "") < since) if want["prs"] else []
        except Exception as exc:
            print(f"could not read {org}/{name} for agent signatures: {exc!r}", file=sys.stderr)
            gone = getattr(exc, "code", None) in GONE
            (a.gone if gone else a.unchecked).append(f"{org}/{name}")
            continue
        tally = a.by_org.setdefault(org, [0, 0])
        for c in commits:
            if c["sha"][:7] not in want["shas"]:
                continue
            a.commits += 1
            tally[1] += 1
            who = [(c.get("author") or {}).get("login") or "", (c.get("committer") or {}).get("login") or "",
                   c["commit"]["author"].get("name") or ""]
            ag = agent_in(c["commit"]["message"], *who)
            if ag:
                a.agent_commits += 1
                tally[0] += 1
                a.by_agent[ag] += 1
                a.by_org_agent.setdefault(org, Counter())[ag] += 1
                a.examples.append({"org": org, "repo": name, "kind": "commit", "agent": ag, "url": c["html_url"],
                                   "title": c["commit"]["message"].splitlines()[0][:120]})
        for p in pulls:
            if p["number"] not in want["prs"]:
                continue
            a.prs += 1
            tally[1] += 1
            ag = agent_in(p.get("body") or "", (p.get("user") or {}).get("login") or "")
            if ag:
                a.agent_prs += 1
                tally[0] += 1
                a.by_agent[ag] += 1
                a.by_org_agent.setdefault(org, Counter())[ag] += 1
                a.examples.append({"org": org, "repo": name, "kind": "pr", "agent": ag, "url": p["html_url"],
                                   "title": (p.get("title") or "")[:120]})
    return a


def _pages(url: Callable, get: Callable, token: str | None, stop: Callable) -> list:
    out = []
    for page in range(1, MAX_PAGES + 1):
        rows = get(url(page), token)
        out += rows
        if len(rows) < 100 or stop(rows):
            break
    return out
