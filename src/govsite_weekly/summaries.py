"""What each of the busiest GitHub organizations worked on in the week: one sentence written by Claude from
the week's pull request titles and commit messages (github.GitHubWeek.items), then checked by code.

Claude sees only those titles and messages, each with an id, and the repositories' own GitHub descriptions. It must
cite, for every sentence, the ids of the items the sentence is about. A sentence is kept only if:
- it cites at least one id, and every id it cites is one of that organization's items this week;
- every number in it appears in one of the titles it cites (no counts or versions of Claude's own);
- every repository it names in backticks is one of the organization's repositories this week;
- it is at most MAX_WORDS words, and has none of BANNED (hype and guesses about motive).
An organization whose sentences all fail the checks gets no summary; its repository lines still show.
The email's footer says Claude helped write it when any summary is shown.

Needs ANTHROPIC_API_KEY. A missing key, or a call that still fails after its retries, sets
GitHubWeek.summary_error, and run.py then holds a send (draft saved, run fails) instead of sending without them.
"""
from __future__ import annotations

import json
import os
import re
import sys
from typing import Callable

from pydantic import BaseModel, Field

MODEL = "anthropic/claude-sonnet-5-5"
MAX_ITEMS = 150        # titles sent per organization: pull requests first, then commits
MAX_WORDS = 38
TRIES = 2           # a failed sentence is asked for once more, with the reason
MAX_SENTENCES = 1
NUMBER_WORDS = re.compile(r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozens?|hundreds?|"
                          r"several|many|most|few)\b", re.I)
BANNED = re.compile(r"\b(?:significant|major|key|crucial|robust|seamless|cutting-edge|innovative|exciting|"
                    r"notabl[ey]|likely|probably|appears to|seems|suggests?|aims? to|in order to|strategic)\b", re.I)


class Sentence(BaseModel):
    text: str = Field(description="One plain sentence about what the work was. Name repositories in `backticks`.")
    item_ids: list[str] = Field(description="The ids (like P12 or C3) of every item this sentence describes")


class OrgSummary(BaseModel):
    sentences: list[Sentence] = Field(description=f"At most {MAX_SENTENCES} sentences")


PROMPT = """These are the pull requests (P ids) and commits (C ids) made in the public GitHub repositories of {org}
({agency}) between {start} and {end}. Write ONE plain sentence, at most {words} words, for a newsletter reader who
doesn't write code, about the work that most of these items share. Say first what that project is for, in everyday
words (use the repository description; if it has none, say nothing about that), then at most three kinds of change, without technical jargon or product
names a non-programmer wouldn't know. Use only what the titles and descriptions say. Don't count anything (no
numbers or words like "several" or "many"), don't guess at reasons, don't praise, and don't list other repositories.
Put the repository's name in `backticks`. List the ids of the items the sentence describes.

Repository descriptions (from GitHub):
{repos}

Items:
{items}"""


def _call(prompt: str) -> OrgSummary | None:
    import litellm
    schema = json.dumps(OrgSummary.model_json_schema())
    for attempt in range(3):
        try:
            r = litellm.completion(model=MODEL, timeout=90, messages=[   # Sonnet 5.5 takes no temperature
                {"role": "system", "content": "Respond only with JSON matching this schema:\n" + schema},
                {"role": "user", "content": prompt}])
            text = r.choices[0].message.content.strip()
            text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
            return OrgSummary(**json.loads(text))
        except Exception as exc:
            print(f"summary call failed ({attempt + 1}/3): {exc!r}"[:300], file=sys.stderr)
    return None


def listing(items: list[dict]) -> tuple[str, dict[str, dict]]:
    """('P1 [repo] title' lines, id -> item), pull requests first, repeated titles once."""
    seen, ids, lines = set(), {}, []
    ordered = [i for i in items if i["kind"] == "pr"] + [i for i in items if i["kind"] == "commit"]
    for it in ordered:
        key = (it["repo"], it["title"].strip().lower())
        if key in seen or not it["title"].strip():
            continue
        seen.add(key)
        sid = f"{'P' if it['kind'] == 'pr' else 'C'}{len(ids) + 1}"
        ids[sid] = it
        lines.append(f"{sid} [{it['repo']}] {it['title'].strip()}")
        if len(ids) >= MAX_ITEMS:
            break
    return "\n".join(lines), ids


def check(s: Sentence, ids: dict[str, dict], repos: set[str]) -> str | None:
    """Why the sentence fails, or None when it passes."""
    if not s.item_ids:
        return "cites nothing"
    bad = [i for i in s.item_ids if i not in ids]
    if bad:
        return f"cites ids not in the list: {bad}"
    if len(s.text.split()) > MAX_WORDS:
        return "too long"
    if BANNED.search(s.text):
        return f"banned word: {BANNED.search(s.text).group(0)}"
    titles = " ".join(ids[i]["title"] for i in s.item_ids)
    m = NUMBER_WORDS.search(s.text)
    if m and m.group(0).lower() not in titles.lower():
        return f"counting word not in the cited titles: {m.group(0)}"
    for num in re.findall(r"\d[\d.,]*", s.text):
        if num.strip(".,") not in titles:
            return f"number not in the cited titles: {num}"
    named = set(re.findall(r"`([^`]+)`", s.text))
    if named - repos:
        return f"names repositories not in the week: {sorted(named - repos)}"
    return None


def summarize_org(org: str, agency: str, items: list[dict], descriptions: dict[str, str], start: str, end: str,
                  call: Callable = _call) -> tuple[list[dict], list[str]]:
    """(kept sentences as {"text", "items": [urls]}, reasons for any dropped)."""
    text, ids = listing(items)
    if not ids:
        return [], []
    repos = {i["repo"] for i in items}
    descs = "\n".join(f"- {r}: {descriptions[u]}" for r, u in sorted({(i['repo'], i['url'].split('/commit/')[0]
                      .split('/pull/')[0]) for i in items}) if u in descriptions) or "(none)"
    prompt = PROMPT.format(org=org, agency=agency, start=start, end=end, words=MAX_WORDS, repos=descs, items=text)
    dropped = []
    for _ in range(TRIES):
        out = call(prompt)
        if out is None:
            return [], dropped + ["call failed"]
        if not out.sentences:
            dropped.append("no sentence")
            continue
        s = out.sentences[0]
        why = check(s, ids, repos)
        if not why:
            return [{"text": s.text, "items": [ids[i]["url"] for i in s.item_ids]}], dropped
        dropped.append(f"{s.text!r}: {why}")
        prompt += f"\n\nYour sentence {s.text!r} was rejected ({why}). Write it again within the rules."
    return [], dropped


def build(g, orgs: int, start: str, end: str, call: Callable | None = None) -> dict[str, list[str]]:
    """Fills g.summaries for the `orgs` busiest organizations; returns {org: [dropped reasons]} for the run's JSON."""
    if call is None and not os.environ.get("ANTHROPIC_API_KEY"):
        g.summary_error = "no ANTHROPIC_API_KEY"
        print(f"{g.summary_error}: no GitHub summaries", file=sys.stderr)
        return {}
    problems = {}
    for o in g.orgs[:orgs]:
        mine = [i for i in g.items if i["org"] == o.org]
        kept, dropped = summarize_org(o.org, o.agency, mine, g.descriptions, start, end, **({"call": call} if call else {}))
        if kept:
            g.summaries[o.org] = kept
        if dropped:
            problems[o.org] = dropped
    failed = sorted(o for o, why in problems.items() if "call failed" in why)
    if failed:
        g.summary_error = f"the summary API call failed for {len(failed)} organization(s): {', '.join(failed)}"
    return problems
