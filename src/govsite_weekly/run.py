"""Build (and optionally send) the weekly email (topic name and wording: text.yaml).

    govsite-weekly --mode dry-run --out out
    govsite-weekly --week 2026-11-23 --mode draft --example --preview-to you@example.com

The week is Monday to Sunday by snapshot date (default: the last full week before today, UTC). Run from the repo
root: it reads snapshots/, state.json and config/watchlist.json.

--mode dry-run (default) writes out/<week>.md (subject line, then the body), out/<week>.json and
out/<week>-list.md, and touches nothing else. draft saves a checked Buttondown draft; send sends, then writes
posts/govsite/<week>.md and lists/<week>.md for the workflow to commit. A week with nothing new sends nothing.

A send goes ahead only if the daily check (check.yml) succeeded at least MIN_DAILY_RUNS times (4 of 7 days) during
the week, counted from the GitHub API with GITHUB_TOKEN, and crt.sh answered at least once in the week for all but
MAX_UNCHECKED_SHARE (10%) of the watched domains, and the GitHub section's data covers the whole week (github.py: the tracker's file was
read and its days reach the week's Sunday), and the summaries' API calls worked (summaries.py: a key is set and no
call failed after its retries; a sentence dropped by the checks doesn't count), and GitHub answered every lookup
(github.lookup_failures: each organization's repository list and each repository's agent signatures, after
github._get_json's retries; a repository GitHub says is gone is listed in the email and doesn't hold). Otherwise a draft is saved (if there's anything to draft) and the run
exits 3 (topic_mail.HELD_EXIT), so the run goes red and the notify job opens an issue: an empty week is only
"nothing new" if someone looked.

A week is quiet, and nothing is sent, only when there is nothing new in the web addresses and no GitHub activity or
new repository either.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from urllib.request import Request, urlopen

from topic_mail import HELD_EXIT, posts

from . import certs, digest, github, registry, sites, summaries, week
from .text import TOPIC, t

CHECK_WORKFLOW = "check.yml"
# A send needs at least this many successful daily checks in the week (of 7; a check fails when crt.sh didn't answer
# for more than a quarter of the domains, ct_snapshot.py), and crt.sh must have answered at least once during the week
# for all but MAX_UNCHECKED_SHARE of the watched domains (week.not_checked).
MIN_DAILY_RUNS = 4
MAX_UNCHECKED_SHARE = 0.10


def default_week(today: dt.date) -> dt.date:
    """The Monday of the last full Monday-to-Sunday week before `today`."""
    return today - dt.timedelta(days=today.weekday() + 7)


def daily_runs(start: dt.date, end: dt.date) -> int | None:
    """Successful check.yml runs created in the week (UTC dates), or None when there's no token or repo to ask."""
    token, repo = os.environ.get("GITHUB_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if not token or not repo:
        return None
    url = (f"https://api.github.com/repos/{repo}/actions/workflows/{CHECK_WORKFLOW}/runs"
           f"?status=success&per_page=1&created={start.isoformat()}..{end.isoformat()}")
    req = Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "govsite-watch"})
    try:
        with urlopen(req, timeout=30) as r:
            return json.loads(r.read())["total_count"]
    except Exception as exc:   # an unanswered question is reported as unknown, which holds a send
        print(f"could not count daily runs: {exc!r}", file=sys.stderr)
        return None


def build(root: Path, start: dt.date, lookup=True, get=None, get_registry=None, get_github=None,
          fetch_site=None) -> dict:
    """get_github: github.build's fetcher (tests). Offline (lookup False), the GitHub section is left out and the
    email says nothing about GitHub."""
    watch = json.loads((root / "config" / "watchlist.json").read_text())
    w = week.build(root, start, watch)
    names = [x.name for x in w.new_domains] + [h.name for h in w.new_hosts]
    found, sources = None, {}   # found None: lookup skipped, so the email says nothing about certificates
    if lookup:
        found, sources = certs.first_certs(names, **({"get": get} if get else {})) if names else ({}, {})
    now = None   # the current registry, only needed when something left the watched organizations
    if lookup and w.dropped_domains:
        now = registry.current(**({"get": get_registry} if get_registry else {}))
    gh = None
    if lookup:
        gh = github.build(start, w.end, describe_top=(digest.ORG_CAP, digest.REPOS_SHOWN),
                          **({"get": get_github} if get_github else {}))
    dropped_summaries = {}
    if gh is not None:
        dropped_summaries = summaries.build(gh, digest.ORG_CAP, start.isoformat(), w.end.isoformat())
    seen, checked = None, ""   # what each address showed (sites.py); None: not checked, so the email says nothing
    if lookup:
        checked = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")
        names = [x.name for x in w.new_domains + w.dropped_domains] + [h.name for h in w.new_hosts]
        seen = sites.peek_all(names, **({"fetch": fetch_site} if fetch_site else {}))
    ed = start.isoformat()
    quiet = w.quiet and (not lookup or gh is None or gh.empty)
    meta = {"topic": TOPIC, "edition": ed, "start": ed, "end": w.end.isoformat(), "quiet": quiet,
            "week": asdict(w) | {"start": ed, "end": w.end.isoformat()}, "first_certs": found, "cert_sources": sources,
            "cert_lookup": bool(lookup),
            "now_listed": {x.name: (now or {}).get(x.name) for x in w.dropped_domains} if now is not None else None,
            "github": asdict(gh) if gh is not None else None, "github_lookup": bool(lookup),
            "sites": seen, "sites_checked": checked, "summaries_dropped": dropped_summaries}
    if quiet:
        return {"meta": meta, "week": w, "gh": gh, "quiet": True, "subject": None, "body": None, "list": None}
    return {"meta": meta, "week": w, "gh": gh, "quiet": False, "subject": digest.subject(w),
            "body": digest.body(w, found, now, watch, digest.list_url(ed), gh, github_on=lookup, sites=seen,
                                checked=checked),
            "list": digest.full_list(w, found, now, watch, gh, github_on=lookup, sites=seen, checked=checked)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="govsite-weekly")
    ap.add_argument("--week", help="Monday the week starts (default: the last full week)")
    ap.add_argument("--mode", choices=["dry-run", "draft", "send"], default="dry-run")
    ap.add_argument("--out", type=Path, default=Path("out"))
    ap.add_argument("--root", type=Path, default=Path("."))
    ap.add_argument("--offline", action="store_true", help="skip crt.sh and the live registry file (dry runs and drafts)")
    ap.add_argument("--preview-to", action="append", default=[],
                    help="with --mode draft: also email a test copy of the draft to this address (repeatable)")
    ap.add_argument("--example", action="store_true",
                    help="label the draft an example (subject and edition), so it never counts as that week's edition")
    a = ap.parse_args(argv)
    if a.preview_to and a.mode != "draft":
        ap.error("--preview-to needs --mode draft (a test copy of a draft, never a send)")
    today = dt.datetime.now(dt.timezone.utc).date()
    start = dt.date.fromisoformat(a.week) if a.week else default_week(today)
    if start.weekday() != 0:
        ap.error(f"--week {start} is not a Monday")
    end = start + dt.timedelta(days=6)
    if end >= today:
        if a.mode != "dry-run":
            ap.error(f"the week {start} to {end} isn't over yet; only a dry run can preview it")
        print(f"WARNING: the week {start} to {end} isn't over; this preview has only the snapshots so far",
              file=sys.stderr)
    if a.offline and a.mode == "send":
        ap.error("--offline is for dry runs and drafts")

    e = build(a.root, start, lookup=not a.offline)
    runs = daily_runs(start, end)
    e["meta"]["daily_runs_succeeded"] = runs
    a.out.mkdir(parents=True, exist_ok=True)
    stem = a.out / start.isoformat()
    stem.with_suffix(".json").write_text(json.dumps(e["meta"], indent=2, default=str))
    w, gh, quiet = e["week"], e["gh"], e["quiet"]
    gh_ok = gh is not None and gh.complete
    summary_error = gh.summary_error if gh is not None else None
    lookup_failures = gh.lookup_failures if gh is not None else []
    summary = {"edition": start.isoformat(), "quiet": quiet, "new_domains": len(w.new_domains),
               "dropped": len(w.dropped_domains), "brief": len(w.brief_added) + len(w.brief_dropped),
               "new_hosts": len(w.new_hosts), "not_checked": len(w.not_checked), "daily_runs_succeeded": runs,
               "github_file": gh.file_day if gh else None, "github_complete": gh_ok,
               "github_orgs": len(gh.orgs) if gh else None,
               "new_repos": len(gh.new_repos) if gh and gh.new_repos is not None else None,
               "summary_error": summary_error, "github_lookup_failures": len(lookup_failures)}
    too_few_runs = not runs or runs < MIN_DAILY_RUNS
    unchecked_over = bool(w.watched) and len(w.not_checked) > MAX_UNCHECKED_SHARE * w.watched
    held = a.mode == "send" and (too_few_runs or unchecked_over or not gh_ok or summary_error is not None
                                 or bool(lookup_failures))
    if not quiet:
        stem.with_suffix(".md").write_text(e["subject"] + "\n\n" + e["body"] + "\n")
        (a.out / f"{start.isoformat()}-list.md").write_text(e["list"])
        summary["file"] = str(stem.with_suffix(".md"))
    print(json.dumps(summary))
    if held:
        if too_few_runs:
            print(f"NOT SENDING: {runs!r} successful daily checks counted for {start} to {end}; "
                  f"at least {MIN_DAILY_RUNS} are needed", file=sys.stderr)
        if unchecked_over:
            print(f"NOT SENDING: crt.sh didn't answer all week for {len(w.not_checked)} of {w.watched} watched "
                  f"domains (more than {MAX_UNCHECKED_SHARE:.0%}): " + ", ".join(sorted(w.not_checked)[:10]),
                  file=sys.stderr)
        if not gh_ok:
            print(f"NOT SENDING: the GitHub tracker's data doesn't cover {start} to {end} "
                  f"(file {gh.file_day if gh else None})", file=sys.stderr)
        if summary_error:
            print(f"NOT SENDING: GitHub summaries didn't work ({summary_error})", file=sys.stderr)
        if lookup_failures:
            print(f"NOT SENDING: GitHub didn't answer for {len(lookup_failures)} lookups after retries: "
                  + ", ".join(lookup_failures[:10]), file=sys.stderr)
        a.mode = "draft"
    if not quiet and a.mode != "dry-run":
        from topic_mail import send
        subj = (t("example_prefix") if a.example else "") + e["subject"]
        ed = start.isoformat() + ("-example" if a.example else "")
        r = send(TOPIC, subj[:250], e["body"], edition=ed, mode=a.mode, preview_to=a.preview_to or None)
        print(json.dumps({"topic": TOPIC, **{x: r.get(x) for x in ("action", "id", "status", "tag_id")}}))
        if a.mode == "send" and not a.example and posts.was_sent(r):
            subj_sent, body_sent, when = posts.sent_copy(r, e["subject"], e["body"])
            p = posts.write_post(a.root, TOPIC, digest.SLUG, start.isoformat(), subj_sent, body_sent, sent_at=when)
            lst = a.root / "lists" / f"{start.isoformat()}.md"
            lst.parent.mkdir(parents=True, exist_ok=True)
            if not lst.exists():   # a rerun leaves what readers were sent
                lst.write_text(e["list"])
            print(json.dumps({"post": str(p), "list": str(lst)}))
    if held:
        print("HELD: failing the run so someone looks at the daily check, the GitHub tracker or the summaries' API key",
              file=sys.stderr)
        return HELD_EXIT
    return 0


if __name__ == "__main__":
    sys.exit(main())
